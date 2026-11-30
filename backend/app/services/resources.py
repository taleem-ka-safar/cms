"""Resource queries and commands used by the API."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Select, and_, exists, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.core.timeutil import utcnow
from app.db.enums import FileRole, JobKind, OcrStatus, ReviewStatus
from app.db.models import (
    MCQ,
    Chapter,
    ClassLevel,
    DocumentPage,
    Flashcard,
    GeneratedContent,
    Job,
    KnowledgeItem,
    Resource,
    ResourceType,
    StoredFile,
    Subject,
    Tag,
    Topic,
    resource_tags,
    resource_topics,
)
from app.jobs.queue import active_job_for_resource, enqueue
from app.pipeline import plans
from app.services import activity, search
from app.services.ingestion import enqueue_pipeline

SORTS = {
    "newest": Resource.created_at.desc(),
    "oldest": Resource.created_at.asc(),
    "title": func.lower(Resource.title).asc(),
    "size": Resource.size_bytes.desc(),
    "pages": Resource.page_count.desc(),
    "updated": Resource.updated_at.desc(),
}
REVIEW_MODELS = (GeneratedContent, MCQ, Flashcard, KnowledgeItem)


def get_resource(db: Session, resource_id: str) -> Resource:
    resource = db.get(Resource, resource_id)
    if resource is None:
        raise NotFoundError("Resource not found.")
    return resource


def _review_exists(status_values: list[str]) -> Any:
    clauses = [
        exists().where(model.resource_id == Resource.id, model.status.in_(status_values))
        for model in REVIEW_MODELS
    ]
    return or_(*clauses)


def build_query(filters: dict[str, Any]) -> Select[tuple[Resource]]:
    query = select(Resource)
    archived = filters.get("archived", "false")
    if archived == "false":
        query = query.where(Resource.is_archived.is_(False))
    elif archived == "true":
        query = query.where(Resource.is_archived.is_(True))
    simple = {
        "class_id": Resource.class_id,
        "subject_id": Resource.subject_id,
        "chapter_id": Resource.chapter_id,
        "resource_type_id": Resource.resource_type_id,
        "batch_id": Resource.batch_id,
        "file_kind": Resource.file_kind,
        "processing_status": Resource.processing_status,
        "text_status": Resource.text_status,
        "ocr_status": Resource.ocr_status,
        "ai_status": Resource.ai_status,
        "language": Resource.language,
    }
    for key, column in simple.items():
        value = filters.get(key)
        if value == "__none__":
            query = query.where(column.is_(None))
        elif value:
            values = [v for v in str(value).split(",") if v]
            query = query.where(column.in_(values))
    if filters.get("unclassified"):
        query = query.where(
            and_(
                Resource.class_id.is_(None),
                Resource.subject_id.is_(None),
                Resource.chapter_id.is_(None),
            )
        )
    if filters.get("tag_id"):
        query = query.where(
            exists().where(
                resource_tags.c.resource_id == Resource.id,
                resource_tags.c.tag_id == filters["tag_id"],
            )
        )
    if filters.get("topic_id"):
        query = query.where(
            exists().where(
                resource_topics.c.resource_id == Resource.id,
                resource_topics.c.topic_id == filters["topic_id"],
            )
        )
    review = filters.get("review")
    if review == "needs_review":
        query = query.where(_review_exists([ReviewStatus.NEEDS_REVIEW, ReviewStatus.GENERATED]))
    elif review == "approved":
        query = query.where(_review_exists([ReviewStatus.APPROVED, ReviewStatus.EXPORTED]))
    elif review == "none":
        query = query.where(~_review_exists([s.value for s in ReviewStatus]))
    if filters.get("date_from"):
        query = query.where(Resource.created_at >= filters["date_from"])
    if filters.get("date_to"):
        query = query.where(Resource.created_at <= filters["date_to"])
    return query


def list_resources(
    db: Session, filters: dict[str, Any], *, page: int, page_size: int, sort: str
) -> dict[str, Any]:
    query = build_query(filters)
    q = (filters.get("q") or "").strip()
    ranks: dict[str, float] = {}
    if q:
        hits = search.search_resource_ids(db, q)
        ranks = {h.resource_id: h.rank for h in hits}
        title_like = f"%{q}%"
        query = query.where(
            or_(
                Resource.id.in_(list(ranks)),
                Resource.title.ilike(title_like),
                Resource.original_filename.ilike(title_like),
            )
        )
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    if q and (sort == "relevance" or not sort):
        items = list(db.scalars(query))
        items.sort(key=lambda r: (ranks.get(r.id, 0.0), -r.created_at.timestamp()))
        items = items[(page - 1) * page_size : page * page_size]
    else:
        order = SORTS.get(sort, SORTS["newest"])
        items = list(
            db.scalars(
                query.order_by(order, Resource.id).limit(page_size).offset((page - 1) * page_size)
            )
        )
    snippets = search.page_snippets(db, q, [r.id for r in items]) if q else {}
    optimized = {
        f.resource_id: f.size_bytes
        for f in db.scalars(
            select(StoredFile).where(
                StoredFile.id.in_([r.optimized_file_id for r in items if r.optimized_file_id])
            )
        )
    }
    return {"items": items, "total": total, "snippets": snippets, "optimized_sizes": optimized}


def update_resource(db: Session, resource: Resource, changes: dict[str, Any]) -> Resource:
    lookups: dict[str, type[Any]] = {
        "class_id": ClassLevel,
        "subject_id": Subject,
        "chapter_id": Chapter,
        "resource_type_id": ResourceType,
    }
    for key, model in lookups.items():
        if key in changes:
            value = changes[key]
            if value and db.get(model, value) is None:
                raise ValidationFailed(f"Unknown {key.removesuffix('_id').replace('_', ' ')}.")
            setattr(resource, key, value or None)
    if "title" in changes:
        title = (changes["title"] or "").strip()
        if not title:
            raise ValidationFailed("Title cannot be empty.")
        resource.title = title[:500]
    if "description" in changes:
        resource.description = (changes["description"] or "").strip() or None
    if "tag_ids" in changes:
        resource.tags = list(db.scalars(select(Tag).where(Tag.id.in_(changes["tag_ids"] or []))))
    if "topic_ids" in changes:
        resource.topics = list(
            db.scalars(select(Topic).where(Topic.id.in_(changes["topic_ids"] or [])))
        )
    if "processing_options" in changes:
        from app.services.ingestion import PROCESSING_OPTION_KEYS, sanitize_options

        options = sanitize_options(changes["processing_options"] or {})
        resource.processing_options = {
            k: v for k, v in options.items() if k in PROCESSING_OPTION_KEYS
        }
    resource.updated_at = utcnow()
    db.flush()
    # Foreign keys changed above; reload the related objects so responses are not stale.
    db.expire(resource, ["class_level", "subject", "chapter", "resource_type"])
    search.index_resource(db, resource)
    return resource


def set_archived(db: Session, resource: Resource, archived: bool) -> None:
    if resource.is_archived == archived:
        return
    resource.is_archived = archived
    resource.archived_at = utcnow() if archived else None
    activity.record(
        db, "resource.archived" if archived else "resource.restored",
        f"{resource.title} {'archived' if archived else 'restored'}", resource_id=resource.id,
    )  # fmt: skip


def ensure_idle(db: Session, resource: Resource) -> None:
    if active_job_for_resource(db, resource.id, kinds=[JobKind.PIPELINE, JobKind.OCR]) is not None:
        raise ConflictError("This resource already has a processing job queued or running.")


def reprocess(
    db: Session,
    resource: Resource,
    mode: str,
    *,
    profile: str | None = None,
    ocr: dict[str, Any] | None = None,
    pages: list[int] | None = None,
) -> Job:
    ensure_idle(db, resource)
    if mode == "full":
        return enqueue_pipeline(db, resource, reason="reprocess", profile=profile)
    if mode == "optimize":
        if resource.file_kind not in {"pdf", "image"}:
            raise ValidationFailed("Only PDFs and images can be optimized.")
        job = enqueue(
            db, JobKind.PIPELINE, stages=[plans.OPTIMIZE], title=f"Optimize {resource.title}",
            resource_id=resource.id, payload={"profile": profile, "reason": "optimize"},
        )  # fmt: skip
        return job
    if mode == "ocr":
        if resource.file_kind not in {"pdf", "image"}:
            raise ValidationFailed("OCR applies to PDFs and images.")
        query = select(DocumentPage).where(DocumentPage.resource_id == resource.id)
        if pages:
            query = query.where(DocumentPage.page_number.in_(pages))
        selected = list(db.scalars(query))
        if not selected:
            raise ValidationFailed("No pages selected for OCR.")
        for page in selected:
            page.needs_ocr = True
            page.ocr_status = OcrStatus.PENDING
        return enqueue(
            db, JobKind.OCR, stages=plans.ocr_plan(restructure=not pages), title=f"OCR {resource.title}",
            resource_id=resource.id,
            payload={"pages": [p.page_number for p in selected] if pages else [], "ocr": ocr or {}, "reason": "ocr"},
        )  # fmt: skip
    if mode == "structure":
        return enqueue(
            db, JobKind.OCR, stages=plans.structure_plan(), title=f"Detect structure: {resource.title}",
            resource_id=resource.id, payload={"replace_manual": bool(ocr and ocr.get("replace_manual"))},
        )  # fmt: skip
    if mode == "analyze":
        from app.ai.registry import ai_available

        if not ai_available():
            raise ValidationFailed("AI is not configured.", code="ai_not_configured")
        if active_job_for_resource(db, resource.id, kinds=[JobKind.ANALYSIS]) is not None:
            raise ConflictError("An analysis job is already running for this resource.")
        from app.db.enums import AiStatus
        from app.jobs.queue import StageSpec

        resource.ai_status = AiStatus.QUEUED
        return enqueue(
            db, JobKind.ANALYSIS, stages=[StageSpec("analyze", "AI document analysis")],
            title=f"Analyze {resource.title}", resource_id=resource.id,
        )  # fmt: skip
    raise ValidationFailed(f"Unknown reprocess mode '{mode}'.")


def content_counts(db: Session, resource_id: str) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for name, model in (
        ("content", GeneratedContent),
        ("mcqs", MCQ),
        ("flashcards", Flashcard),
        ("knowledge", KnowledgeItem),
    ):
        rows = db.execute(
            select(model.status, func.count())
            .where(model.resource_id == resource_id)
            .group_by(model.status)
        ).all()
        result[name] = {str(status): int(count) for status, count in rows}
    return result


def file_versions(db: Session, resource_id: str) -> list[StoredFile]:
    return list(
        db.scalars(
            select(StoredFile)
            .where(
                StoredFile.resource_id == resource_id,
                StoredFile.role.in_(
                    [FileRole.ORIGINAL, FileRole.OPTIMIZED, FileRole.VARIANT, FileRole.PREVIEW_PDF]
                ),
            )
            .order_by(StoredFile.created_at.desc())
        )
    )


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationFailed(f"Invalid date: {value}") from exc
