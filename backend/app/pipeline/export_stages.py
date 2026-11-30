"""Export job: build a ZIP package for one or more resources and deliver it."""

from __future__ import annotations

import zipfile
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import object_session

from app.core.errors import PermanentError
from app.core.timeutil import utcnow
from app.db.enums import ExportStatus, FileRole, JobStatus, ReviewStatus
from app.db.models import (
    MCQ,
    DocumentSection,
    Export,
    Flashcard,
    GeneratedContent,
    Job,
    KnowledgeItem,
    Resource,
)
from app.exports.collect import collect
from app.exports.destinations import get_destination
from app.exports.package import (
    DEFAULT_INCLUDE,
    PackageWriter,
    finish_manifest,
    package_root,
    slugify,
    write_resource,
)
from app.pipeline.context import StageContext, StageResult
from app.pipeline.runner import JobHandler
from app.services import activity
from app.services.files import record_file


def resolve_scope(
    db: Any, scope: str, ref: dict[str, Any]
) -> tuple[list[str], dict[str, list[str]]]:
    """Return (resource ids, section filter per resource)."""
    section_filter: dict[str, list[str]] = {}
    if scope == "resources":
        ids = [str(i) for i in ref.get("resource_ids") or []]
    elif scope == "batch":
        ids = list(db.scalars(select(Resource.id).where(Resource.batch_id == ref.get("batch_id"))))
    elif scope == "chapter":
        chapter_id = ref.get("chapter_id")
        direct: set[str] = set(
            db.scalars(select(Resource.id).where(Resource.chapter_id == chapter_id))
        )
        for section in db.scalars(
            select(DocumentSection).where(
                DocumentSection.taxonomy_chapter_id == chapter_id,
                DocumentSection.is_active.is_(True),
            )
        ):
            if section.resource_id not in direct:
                section_filter.setdefault(section.resource_id, []).append(section.id)
        ids = sorted(direct | set(section_filter))
    else:
        raise PermanentError(f"Unknown export scope '{scope}'.")
    return ids, section_filter


def stage_package(ctx: StageContext) -> StageResult:
    export_id = str(ctx.payload["export_id"])
    with ctx.db() as db:
        export = db.get(Export, export_id)
        if export is None:
            raise PermanentError("The export record no longer exists.")
        export.status = ExportStatus.RUNNING
        options = dict(export.options or {})
        resource_ids, section_filter = resolve_scope(db, export.scope, export.scope_ref or {})
        name = export.name
        destination = export.destination
    if not resource_ids:
        raise PermanentError("The export scope contains no resources.")
    include = list(options.get("include") or DEFAULT_INCLUDE)
    status_filter = str(options.get("statuses") or "approved")
    mcq_formats = list(options.get("mcq_formats") or ["json", "csv", "xlsx", "md"])
    content_formats = list(options.get("content_formats") or ["md"])

    path = ctx.work_dir / "package.zip"
    totals: dict[str, int] = {"resources": 0}
    exported_ids: dict[str, list[str]] = {
        "content": [],
        "knowledge": [],
        "mcq": [],
        "flashcard": [],
    }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        single = len(resource_ids) == 1
        outer = None if single else f"taleem-export-{slugify(name, 40)}"
        for index, rid in enumerate(resource_ids):
            ctx.progress(
                index / len(resource_ids), f"Packaging resource {index + 1} of {len(resource_ids)}"
            )
            with ctx.db() as db:
                bundle = collect(
                    db, rid, status_filter=status_filter, section_ids=section_filter.get(rid)
                )
                root = package_root(bundle.resource.title, rid)
                writer = PackageWriter(archive=archive, root=f"{outer}/{root}" if outer else root)
                counts = write_resource(
                    writer, bundle, include=include, status_filter=status_filter,
                    mcq_formats=mcq_formats, content_formats=content_formats,
                )  # fmt: skip
                finish_manifest(
                    writer, {"resource_id": rid, "title": bundle.resource.title, "counts": counts}
                )
                exported_ids["content"] += [g.id for g in bundle.content]
                exported_ids["knowledge"] += [k.id for k in bundle.knowledge]
                exported_ids["mcq"] += [m.id for m in bundle.mcqs]
                exported_ids["flashcard"] += [c.id for c in bundle.flashcards]
            totals["resources"] += 1
            for key, value in counts.items():
                totals[key] = totals.get(key, 0) + value
    filename = f"{slugify(name, 60)}.zip"
    delivered = get_destination(destination).deliver(export_id, path, filename)
    with ctx.db() as db:
        export = db.get(Export, export_id)
        assert export is not None
        stored = record_file(
            db,
            key=delivered.location,
            role=FileRole.EXPORT,
            mime_type="application/zip",
            size=delivered.size_bytes,
            sha256=delivered.sha256,
            resource_id=None,
            download_name=filename,
            make_current=False,
        )
        export.file_id = stored.id
        export.size_bytes = delivered.size_bytes
        export.item_counts = totals
        export.status = ExportStatus.COMPLETED
        export.completed_at = utcnow()
        if options.get("mark_exported"):
            models: dict[str, Any] = {
                "content": GeneratedContent,
                "knowledge": KnowledgeItem,
                "mcq": MCQ,
                "flashcard": Flashcard,
            }
            from app.ai.generation import add_revision

            for kind, ids in exported_ids.items():
                for item_id in ids:
                    item = db.get(models[kind], item_id)
                    if item is not None and item.status == ReviewStatus.APPROVED:
                        item.status = ReviewStatus.EXPORTED
                        add_revision(db, kind, item, "exported", note=f"Export {export_id}")
        activity.record(
            db, "export.completed", f"Export '{export.name}' is ready ({totals['resources']} resource(s))",
            entity_type="export", entity_id=export_id,
        )  # fmt: skip
    return StageResult(message=f"Package ready: {filename}", details=totals)


def _on_finish(job: Job, status: str) -> None:
    db = object_session(job)
    if db is None or status == JobStatus.COMPLETED:
        return
    export = db.get(Export, (job.payload or {}).get("export_id"))
    if export is not None and export.status != ExportStatus.COMPLETED:
        export.status = ExportStatus.FAILED
        export.error_message = job.error_message or (
            "Cancelled" if status == JobStatus.CANCELLED else "Failed"
        )


EXPORT_HANDLER = JobHandler(stages={"package": stage_package}, on_finish=_on_finish)
