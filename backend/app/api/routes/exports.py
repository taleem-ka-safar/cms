from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from app.api.deps import DB
from app.api.serializers import export_dict
from app.core.errors import NotFoundError, ValidationFailed
from app.core.ids import new_id
from app.db.enums import ExportStatus, JobKind
from app.db.models import Batch, Chapter, Export, Resource, StoredFile
from app.exports import formats
from app.exports.collect import collect, content_dict, flashcard_dict, knowledge_dict, mcq_dict
from app.exports.package import DEFAULT_INCLUDE, slugify
from app.jobs.queue import StageSpec, enqueue
from app.services.downloads import attachment_headers, content_disposition
from app.storage import get_storage

router = APIRouter(prefix="/api", tags=["exports"])

Include = Literal[
    "original",
    "optimized",
    "text",
    "ocr",
    "structure",
    "content",
    "knowledge",
    "mcqs",
    "flashcards",
]


class ExportCreate(BaseModel):
    name: str | None = Field(default=None, max_length=300)
    scope: Literal["resources", "batch", "chapter"]
    resource_ids: list[str] = Field(default_factory=list, max_length=2000)
    batch_id: str | None = None
    chapter_id: str | None = None
    include: list[Include] = Field(default_factory=lambda: list(DEFAULT_INCLUDE))  # type: ignore[arg-type]
    statuses: Literal["approved", "reviewable", "all"] = "approved"
    mcq_formats: list[Literal["json", "csv", "xlsx", "md", "pdf"]] = Field(
        default_factory=lambda: ["json", "csv", "xlsx", "md"]
    )  # type: ignore[arg-type]
    content_formats: list[Literal["md", "pdf"]] = Field(default_factory=lambda: ["md"])  # type: ignore[arg-type]
    mark_exported: bool = False

    @model_validator(mode="after")
    def _scope(self) -> ExportCreate:
        if self.scope == "resources" and not self.resource_ids:
            raise ValueError("select at least one resource")
        if self.scope == "batch" and not self.batch_id:
            raise ValueError("batch_id is required")
        if self.scope == "chapter" and not self.chapter_id:
            raise ValueError("chapter_id is required")
        if not self.include:
            raise ValueError("choose at least one component to include")
        return self


@router.post("/exports", status_code=202)
def create_export(body: ExportCreate, db: DB) -> dict[str, Any]:
    if body.scope == "resources":
        found = (
            db.scalar(
                select(func.count()).select_from(Resource).where(Resource.id.in_(body.resource_ids))
            )
            or 0
        )
        if found != len(set(body.resource_ids)):
            raise ValidationFailed("Some selected resources no longer exist.")
        default_name = (
            db.get(Resource, body.resource_ids[0]).title  # type: ignore[union-attr]
            if len(body.resource_ids) == 1
            else f"{len(body.resource_ids)} resources"
        )
        scope_ref: dict[str, Any] = {"resource_ids": body.resource_ids}
    elif body.scope == "batch":
        batch = db.get(Batch, body.batch_id)
        if batch is None:
            raise NotFoundError("Batch not found.")
        default_name, scope_ref = f"Batch {batch.name}", {"batch_id": batch.id}
    else:
        chapter = db.get(Chapter, body.chapter_id)
        if chapter is None:
            raise NotFoundError("Chapter not found.")
        default_name, scope_ref = (
            f"Chapter {chapter.number or ''} {chapter.title}".replace("  ", " "),
            {"chapter_id": chapter.id},
        )
    export = Export(
        id=new_id(),
        name=(body.name or default_name)[:300],
        scope=body.scope,
        scope_ref=scope_ref,
        options=body.model_dump(
            include={"include", "statuses", "mcq_formats", "content_formats", "mark_exported"}
        ),
        destination="local",
        status=ExportStatus.QUEUED,
    )
    db.add(export)
    db.flush()
    job = enqueue(
        db, JobKind.EXPORT, stages=[StageSpec("package", "Build export package")], title=f"Export {export.name}"[:480],
        payload={"export_id": export.id}, priority=60,
    )  # fmt: skip
    export.job_id = job.id
    return export_dict(export)


@router.get("/exports")
def list_exports(
    db: DB, page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100)
) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(Export)) or 0
    rows = db.scalars(
        select(Export)
        .order_by(Export.created_at.desc())
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()
    return {
        "items": [export_dict(e) for e in rows],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/exports/{export_id}")
def get_export(export_id: str, db: DB) -> dict[str, Any]:
    export = db.get(Export, export_id)
    if export is None:
        raise NotFoundError("Export not found.")
    return export_dict(export)


@router.get("/exports/{export_id}/download")
def download_export(export_id: str, db: DB) -> Response:
    export = db.get(Export, export_id)
    if export is None or not export.file_id:
        raise NotFoundError("This export has no package yet.")
    stored = db.get(StoredFile, export.file_id)
    if stored is None:
        raise NotFoundError("The package file is missing.")
    key, name = stored.storage_key, stored.download_name or "export.zip"
    db.close()
    path = get_storage().filesystem_path(key)
    headers = {"Content-Disposition": content_disposition(name)}
    if path is not None:
        return FileResponse(path, media_type="application/zip", headers=headers)
    return Response(get_storage().read_bytes(key), media_type="application/zip", headers=headers)


@router.get("/resources/{resource_id}/export/mcqs")
def export_mcqs(
    resource_id: str,
    db: DB,
    format: Literal["json", "csv", "xlsx", "md", "pdf"] = "csv",
    statuses: Literal["approved", "reviewable", "all"] = "approved",
    section_id: str | None = None,
) -> Response:
    bundle = collect(
        db, resource_id, status_filter=statuses, section_ids=[section_id] if section_id else None
    )
    mcqs = [mcq_dict(m, bundle.section_titles) for m in bundle.mcqs]
    if not mcqs:
        raise NotFoundError(f"No MCQs with status '{statuses}' to export.")
    stem = f"{slugify(bundle.resource.title, 60)}-mcqs"
    if format == "json":
        return Response(
            formats.to_json(mcqs),
            media_type="application/json",
            headers=attachment_headers(f"{stem}.json"),
        )
    if format == "csv":
        return Response(
            formats.mcqs_csv(mcqs),
            media_type="text/csv; charset=utf-8",
            headers=attachment_headers(f"{stem}.csv"),
        )
    if format == "xlsx":
        return Response(
            formats.mcqs_xlsx(mcqs),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers=attachment_headers(f"{stem}.xlsx"),
        )
    if format == "md":
        body = formats.mcqs_markdown(mcqs, f"{bundle.resource.title}: MCQs").encode("utf-8")
        return Response(
            body,
            media_type="text/markdown; charset=utf-8",
            headers=attachment_headers(f"{stem}.md"),
        )
    return Response(
        formats.mcqs_pdf(mcqs, f"{bundle.resource.title}: MCQs"),
        media_type="application/pdf",
        headers=attachment_headers(f"{stem}.pdf"),
    )


@router.get("/resources/{resource_id}/export/content")
def export_content(
    resource_id: str,
    db: DB,
    format: Literal["json", "md", "pdf"] = "md",
    statuses: Literal["approved", "reviewable", "all"] = "approved",
    section_id: str | None = None,
) -> Response:
    bundle = collect(
        db, resource_id, status_filter=statuses, section_ids=[section_id] if section_id else None
    )
    titles = bundle.section_titles
    content = [content_dict(g, titles) for g in bundle.content]
    knowledge = [knowledge_dict(k, titles) for k in bundle.knowledge]
    cards = [flashcard_dict(c, titles) for c in bundle.flashcards]
    if not (content or knowledge or cards):
        raise NotFoundError(f"No learning content with status '{statuses}' to export.")
    stem = f"{slugify(bundle.resource.title, 60)}-learning-content"
    if format == "json":
        data = {
            "resource_id": resource_id,
            "title": bundle.resource.title,
            "learning_content": content,
            "knowledge": knowledge,
            "flashcards": cards,
        }
        return Response(
            formats.to_json(data),
            media_type="application/json",
            headers=attachment_headers(f"{stem}.json"),
        )
    if format == "pdf":
        return Response(
            formats.content_pdf(content, bundle.resource.title),
            media_type="application/pdf",
            headers=attachment_headers(f"{stem}.pdf"),
        )
    parts = [f"# {bundle.resource.title}", ""]
    for item in content:
        parts += [item["markdown"], ""]
    if knowledge:
        parts += ["## Definitions, formulas and concepts", ""]
        parts += [f"- **{k['term']}** ({k['kind']}): {k['content']}" for k in knowledge]
    return Response(
        "\n".join(parts).encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers=attachment_headers(f"{stem}.md"),
    )
