from __future__ import annotations

import io
import json
from typing import Any, Literal

from fastapi import APIRouter, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB
from app.api.serializers import (
    activity_dict,
    file_dict,
    job_dict,
    optimization_dict,
    page_detail,
    page_summary,
    resource_summary,
)
from app.core.errors import NotFoundError, ValidationFailed
from app.core.timeutil import isoformat, utcnow
from app.db.enums import FileRole
from app.db.models import (
    ActivityEvent,
    DocumentAnalysis,
    DocumentPage,
    Job,
    OptimizationRun,
    PageExtraction,
    StoredFile,
)
from app.exports import formats
from app.exports.collect import page_dicts
from app.services import resources as service
from app.services import search
from app.services.downloads import attachment_headers
from app.services.taxonomy_match import match_class, match_resource_type, match_subject

router = APIRouter(prefix="/api/resources", tags=["resources"])


class ResourcePatch(BaseModel):
    title: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=5000)
    class_id: str | None = None
    subject_id: str | None = None
    chapter_id: str | None = None
    resource_type_id: str | None = None
    tag_ids: list[str] | None = None
    topic_ids: list[str] | None = None
    processing_options: dict[str, Any] | None = None


class BulkAction(BaseModel):
    resource_ids: list[str] = Field(min_length=1, max_length=1000)
    action: Literal[
        "add_tags",
        "remove_tags",
        "classify",
        "archive",
        "restore",
        "reprocess",
        "optimize",
        "analyze",
    ]
    tag_ids: list[str] = Field(default_factory=list)
    class_id: str | None = None
    subject_id: str | None = None
    chapter_id: str | None = None
    resource_type_id: str | None = None
    profile: str | None = None


class ReprocessRequest(BaseModel):
    mode: Literal["full", "optimize", "ocr", "structure", "analyze"] = "full"
    profile: Literal["original", "balanced", "web", "high_quality", "custom"] | None = None
    pages: list[int] | None = None
    ocr: dict[str, Any] | None = None


class PageTextUpdate(BaseModel):
    corrected_text: str | None = Field(default=None, max_length=500_000)


class SelectExtraction(BaseModel):
    extraction_id: str


class ApplySuggestion(BaseModel):
    field: Literal["subject", "class", "resource_type", "title"]
    source: Literal["heuristic", "ai"] = "heuristic"


@router.get("")
def list_resources(
    db: DB,
    q: str | None = Query(None, max_length=200),
    class_id: str | None = None,
    subject_id: str | None = None,
    chapter_id: str | None = None,
    topic_id: str | None = None,
    tag_id: str | None = None,
    resource_type_id: str | None = None,
    batch_id: str | None = None,
    file_kind: str | None = None,
    processing_status: str | None = None,
    text_status: str | None = None,
    ocr_status: str | None = None,
    ai_status: str | None = None,
    review: str | None = None,
    language: str | None = None,
    unclassified: bool = False,
    archived: Literal["false", "true", "all"] = "false",
    date_from: str | None = None,
    date_to: str | None = None,
    sort: str = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
) -> dict[str, Any]:
    filters = {
        "q": q, "class_id": class_id, "subject_id": subject_id, "chapter_id": chapter_id, "topic_id": topic_id,
        "tag_id": tag_id, "resource_type_id": resource_type_id, "batch_id": batch_id, "file_kind": file_kind,
        "processing_status": processing_status, "text_status": text_status, "ocr_status": ocr_status,
        "ai_status": ai_status, "review": review, "language": language, "unclassified": unclassified,
        "archived": archived, "date_from": service.parse_date(date_from), "date_to": service.parse_date(date_to),
    }  # fmt: skip
    result = service.list_resources(db, filters, page=page, page_size=page_size, sort=sort)
    items = []
    for r in result["items"]:
        data = resource_summary(r, optimized_size=result["optimized_sizes"].get(r.id))
        data["matches"] = result["snippets"].get(r.id, [])
        items.append(data)
    return {"items": items, "total": result["total"], "page": page, "page_size": page_size}


@router.post("/bulk")
def bulk(body: BulkAction, db: DB) -> dict[str, Any]:
    from app.db.models import Tag

    done, errors = 0, []
    tags = list(db.scalars(select(Tag).where(Tag.id.in_(body.tag_ids)))) if body.tag_ids else []
    for rid in body.resource_ids:
        try:
            resource = service.get_resource(db, rid)
            if body.action == "add_tags":
                existing = {t.id for t in resource.tags}
                resource.tags = resource.tags + [t for t in tags if t.id not in existing]
                search.index_resource(db, resource)
            elif body.action == "remove_tags":
                remove = {t.id for t in tags}
                resource.tags = [t for t in resource.tags if t.id not in remove]
                search.index_resource(db, resource)
            elif body.action == "classify":
                changes = {
                    k: v
                    for k, v in body.model_dump(
                        include={"class_id", "subject_id", "chapter_id", "resource_type_id"}
                    ).items()
                    if v is not None
                }
                service.update_resource(db, resource, changes)
            elif body.action in {"archive", "restore"}:
                service.set_archived(db, resource, body.action == "archive")
            elif body.action == "reprocess":
                service.reprocess(db, resource, "full", profile=body.profile)
            elif body.action == "optimize":
                service.reprocess(db, resource, "optimize", profile=body.profile)
            elif body.action == "analyze":
                service.reprocess(db, resource, "analyze")
            done += 1
        except Exception as exc:
            errors.append({"resource_id": rid, "message": getattr(exc, "message", str(exc))})
    return {"updated": done, "errors": errors}


@router.get("/{resource_id}")
def get_resource(resource_id: str, db: DB) -> dict[str, Any]:
    resource = service.get_resource(db, resource_id)
    files = {
        f.id: f for f in db.scalars(select(StoredFile).where(StoredFile.resource_id == resource_id))
    }
    optimized = files.get(resource.optimized_file_id or "")
    runs = db.scalars(
        select(OptimizationRun)
        .where(OptimizationRun.resource_id == resource_id)
        .order_by(OptimizationRun.created_at.desc())
        .limit(10)
    ).all()
    jobs = db.scalars(
        select(Job).where(Job.resource_id == resource_id).order_by(Job.created_at.desc()).limit(5)
    ).all()
    analysis = db.scalars(
        select(DocumentAnalysis)
        .where(DocumentAnalysis.resource_id == resource_id, DocumentAnalysis.is_current.is_(True))
        .limit(1)
    ).first()
    data = resource_summary(resource, optimized_size=optimized.size_bytes if optimized else None)
    data.update(
        {
            "description": resource.description,
            "extension": resource.extension,
            "sha256": resource.sha256,
            "file_version": resource.file_version,
            "width": resource.width,
            "height": resource.height,
            "language_confidence": resource.language_confidence,
            "doc_metadata": resource.doc_metadata,
            "inspection": {k: v for k, v in (resource.inspection or {}).items() if k != "outline"},
            "outline_entries": len((resource.inspection or {}).get("outline") or []),
            "suggestions": resource.suggestions,
            "processing_options": resource.processing_options,
            "files": {
                "original": file_dict(files.get(resource.original_file_id or "")),
                "optimized": file_dict(optimized),
                "thumbnail": file_dict(files.get(resource.thumbnail_file_id or "")),
                "preview_pdf": file_dict(files.get(resource.preview_pdf_file_id or "")),
                "variants": [
                    file_dict(f)
                    for f in files.values()
                    if f.role == FileRole.VARIANT and f.is_current
                ],
            },
            "optimization_runs": [optimization_dict(r) for r in runs],
            "jobs": [job_dict(j, include_stages=True) for j in jobs],
            "content_counts": service.content_counts(db, resource_id),
            "analysis": {
                "result": analysis.result,
                "model": analysis.model,
                "provider": analysis.provider,
                "prompt_version": analysis.prompt_version,
                "source_pages": analysis.source_pages,
                "created_at": isoformat(analysis.created_at),
            }
            if analysis
            else None,
            "attribution": (resource.inspection or {}).get("attribution") or [],
            "archived_at": isoformat(resource.archived_at),
        }
    )
    return data


@router.patch("/{resource_id}")
def patch_resource(resource_id: str, body: ResourcePatch, db: DB) -> dict[str, Any]:
    resource = service.get_resource(db, resource_id)
    service.update_resource(db, resource, body.model_dump(exclude_unset=True))
    return resource_summary(resource)


@router.post("/{resource_id}/archive")
def archive(resource_id: str, db: DB) -> dict[str, Any]:
    resource = service.get_resource(db, resource_id)
    service.set_archived(db, resource, True)
    return resource_summary(resource)


@router.post("/{resource_id}/restore")
def restore(resource_id: str, db: DB) -> dict[str, Any]:
    resource = service.get_resource(db, resource_id)
    service.set_archived(db, resource, False)
    return resource_summary(resource)


@router.post("/{resource_id}/reprocess", status_code=202)
def reprocess(resource_id: str, body: ReprocessRequest, db: DB) -> dict[str, Any]:
    resource = service.get_resource(db, resource_id)
    job = service.reprocess(
        db, resource, body.mode, profile=body.profile, ocr=body.ocr, pages=body.pages
    )
    return job_dict(job, resource=resource)


@router.post("/{resource_id}/apply-suggestion")
def apply_suggestion(resource_id: str, body: ApplySuggestion, db: DB) -> dict[str, Any]:
    resource = service.get_resource(db, resource_id)
    suggestion = ((resource.suggestions or {}).get(body.source) or {}).get(body.field)
    if not suggestion:
        raise ValidationFailed("There is no such suggestion for this resource.")
    value = str(suggestion.get("value") or "")
    if body.field == "title":
        service.update_resource(db, resource, {"title": value})
        return resource_summary(resource)
    matcher = {
        "subject": match_subject,
        "class": match_class,
        "resource_type": match_resource_type,
    }[body.field]
    record = matcher(db, value)
    if record is None:
        raise ValidationFailed(
            f"No {body.field.replace('_', ' ')} named '{value}' exists in the taxonomy. Create it first."
        )
    key = {"subject": "subject_id", "class": "class_id", "resource_type": "resource_type_id"}[
        body.field
    ]
    service.update_resource(db, resource, {key: record.id})
    return resource_summary(resource)


@router.get("/{resource_id}/history")
def history(resource_id: str, db: DB) -> dict[str, Any]:
    service.get_resource(db, resource_id)
    jobs = db.scalars(
        select(Job).where(Job.resource_id == resource_id).order_by(Job.created_at.desc()).limit(30)
    ).all()
    events = db.scalars(
        select(ActivityEvent)
        .where(ActivityEvent.resource_id == resource_id)
        .order_by(ActivityEvent.created_at.desc())
        .limit(100)
    ).all()
    runs = db.scalars(
        select(OptimizationRun)
        .where(OptimizationRun.resource_id == resource_id)
        .order_by(OptimizationRun.created_at.desc())
    ).all()
    return {
        "jobs": [job_dict(j) for j in jobs],
        "activity": [activity_dict(e) for e in events],
        "optimization_runs": [optimization_dict(r) for r in runs],
        "files": [file_dict(f) for f in service.file_versions(db, resource_id)],
    }


# -------------------------------------------------------------------- pages


def _page(db: Any, resource_id: str, number: int) -> DocumentPage:
    page = db.scalars(
        select(DocumentPage).where(
            DocumentPage.resource_id == resource_id, DocumentPage.page_number == number
        )
    ).first()
    if page is None:
        raise NotFoundError("Page not found.")
    return page


@router.get("/{resource_id}/pages")
def list_pages(resource_id: str, db: DB) -> dict[str, Any]:
    service.get_resource(db, resource_id)
    pages = db.scalars(
        select(DocumentPage)
        .where(DocumentPage.resource_id == resource_id)
        .order_by(DocumentPage.page_number)
    ).all()
    return {"items": [page_summary(p) for p in pages]}


@router.get("/{resource_id}/pages/{number}")
def get_page(resource_id: str, number: int, db: DB) -> dict[str, Any]:
    page = _page(db, resource_id, number)
    extractions = db.scalars(
        select(PageExtraction)
        .where(PageExtraction.page_id == page.id)
        .order_by(PageExtraction.created_at.desc())
    ).all()
    return page_detail(page, list(extractions))


@router.put("/{resource_id}/pages/{number}/text")
def update_page_text(resource_id: str, number: int, body: PageTextUpdate, db: DB) -> dict[str, Any]:
    from app.processing.text.normalize import word_count

    resource = service.get_resource(db, resource_id)
    page = _page(db, resource_id, number)
    text = body.corrected_text
    page.corrected_text = text if text and text.strip() else None
    page.corrected_at = utcnow() if page.corrected_text else None
    page.word_count = word_count(page.best_text)
    db.flush()
    pages = list(db.scalars(select(DocumentPage).where(DocumentPage.resource_id == resource_id)))
    search.index_pages(db, resource_id, pages)
    from app.services import activity

    activity.record(
        db, "page.corrected" if page.corrected_text else "page.correction_cleared",
        f"{resource.title}: page {number} text {'corrected' if page.corrected_text else 'correction removed'}",
        resource_id=resource_id,
    )  # fmt: skip
    return page_detail(page, [])


@router.post("/{resource_id}/pages/{number}/select-extraction")
def select_extraction(
    resource_id: str, number: int, body: SelectExtraction, db: DB
) -> dict[str, Any]:
    from app.processing.text.normalize import clean_document, word_count

    page = _page(db, resource_id, number)
    extraction = db.get(PageExtraction, body.extraction_id)
    if extraction is None or extraction.page_id != page.id:
        raise NotFoundError("Extraction not found for this page.")
    for other in db.scalars(select(PageExtraction).where(PageExtraction.page_id == page.id)):
        other.is_selected = other.id == extraction.id
    page.raw_text = extraction.text
    page.extraction_method = extraction.method
    pages = list(
        db.scalars(
            select(DocumentPage)
            .where(DocumentPage.resource_id == resource_id)
            .order_by(DocumentPage.page_number)
        )
    )
    cleaned = clean_document([p.raw_text or "" for p in pages])
    for p, (text, report) in zip(pages, cleaned, strict=True):
        if p.id == page.id:
            p.cleaned_text = text
            p.cleaning_report = report.as_dict()
            p.word_count = word_count(p.best_text)
    db.flush()
    search.index_pages(db, resource_id, pages)
    return page_detail(
        page, list(db.scalars(select(PageExtraction).where(PageExtraction.page_id == page.id)))
    )


@router.get("/{resource_id}/pages/{number}/image")
def page_image(
    resource_id: str,
    number: int,
    db: DB,
    source: Literal["original", "optimized"] = "original",
    width: int = Query(1000, ge=100, le=2400),
) -> Response:
    from app.services.rendering import render_page_cached

    data, media_type = render_page_cached(db, resource_id, number, source=source, width=width)
    return Response(
        content=data, media_type=media_type, headers={"Cache-Control": "private, max-age=3600"}
    )


@router.get("/{resource_id}/pages/{number}/ocr-words")
def ocr_words(
    resource_id: str, number: int, db: DB, extraction_id: str | None = None
) -> dict[str, Any]:
    from app.storage import get_storage

    page = _page(db, resource_id, number)
    query = select(PageExtraction).where(
        PageExtraction.page_id == page.id, PageExtraction.data_file_id.is_not(None)
    )
    query = (
        query.where(PageExtraction.id == extraction_id)
        if extraction_id
        else query.where(PageExtraction.is_selected.is_(True))
    )
    extraction = db.scalars(query.order_by(PageExtraction.created_at.desc()).limit(1)).first()
    if extraction is None:
        extraction = db.scalars(
            select(PageExtraction)
            .where(PageExtraction.page_id == page.id, PageExtraction.data_file_id.is_not(None))
            .order_by(PageExtraction.created_at.desc())
            .limit(1)
        ).first()
    if extraction is None or extraction.data_file_id is None:
        return {"available": False, "words": []}
    stored = db.get(StoredFile, extraction.data_file_id)
    if stored is None:
        return {"available": False, "words": []}
    payload = json.loads(get_storage().read_bytes(stored.storage_key))
    return {
        "available": True,
        "extraction_id": extraction.id,
        "confidence": extraction.confidence,
        **payload,
    }


@router.get("/{resource_id}/search")
def search_in_resource(
    resource_id: str, db: DB, q: str = Query(..., min_length=1, max_length=200)
) -> dict[str, Any]:
    service.get_resource(db, resource_id)
    return {"items": search.search_within_resource(db, resource_id, q)}


@router.get("/{resource_id}/text")
def download_text(
    resource_id: str,
    db: DB,
    format: Literal["txt", "md", "json"] = "txt",
    layer: Literal["best", "raw", "cleaned"] = "best",
) -> Response:
    resource = service.get_resource(db, resource_id)
    pages = page_dicts(
        list(
            db.scalars(
                select(DocumentPage)
                .where(DocumentPage.resource_id == resource_id)
                .order_by(DocumentPage.page_number)
            )
        )
    )
    field = {"best": "text", "raw": "raw_text", "cleaned": "cleaned_text"}[layer]
    stem = f"{resource.title[:80]}-{layer}-text"
    if format == "json":
        data = formats.to_json(
            {"resource_id": resource.id, "title": resource.title, "layer": layer, "pages": pages}
        )
        return Response(
            data, media_type="application/json", headers=attachment_headers(f"{stem}.json")
        )
    if format == "md":
        rows = [{**p, "text": p.get(field)} for p in pages]
        body = formats.text_markdown(resource.title, rows).encode("utf-8")
        return Response(
            body,
            media_type="text/markdown; charset=utf-8",
            headers=attachment_headers(f"{stem}.md"),
        )
    body = formats.text_plain(pages, field).encode("utf-8")
    return Response(
        io.BytesIO(body).getvalue(),
        media_type="text/plain; charset=utf-8",
        headers=attachment_headers(f"{stem}.txt"),
    )
