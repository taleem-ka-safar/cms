from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, or_, select

from app.ai.generation import TASK_LABELS
from app.ai.registry import ai_status
from app.api.deps import DB
from app.api.routes.sections import section_counts
from app.api.serializers import job_dict, section_dict
from app.core.errors import ValidationFailed
from app.db.enums import GenerationTask, JobKind, ReviewStatus
from app.db.models import DocumentSection, Job, Resource
from app.jobs.queue import StageSpec, enqueue
from app.services import resources as resource_service
from app.services import review

router = APIRouter(prefix="/api", tags=["content"])
EntityType = Literal["content", "mcq", "flashcard", "knowledge"]


class MCQRequest(BaseModel):
    count: int | None = Field(default=None, ge=1, le=200)
    difficulty_counts: dict[Literal["easy", "medium", "hard"], int] | None = None
    types: (
        list[
            Literal[
                "conceptual", "recall", "numerical", "application", "analytical", "assertion_reason"
            ]
        ]
        | None
    ) = None
    cognitive_levels: (
        list[Literal["remember", "understand", "apply", "analyze", "evaluate", "create"]] | None
    ) = None
    options: int = Field(default=4, ge=2, le=6)
    language: Literal["en", "ur"] = "en"
    cross_check: bool | None = None

    @model_validator(mode="after")
    def _counts(self) -> MCQRequest:
        if self.difficulty_counts is not None:
            if any(v < 0 for v in self.difficulty_counts.values()):
                raise ValueError("difficulty counts must be non-negative")
            if sum(self.difficulty_counts.values()) == 0:
                raise ValueError("request at least one MCQ")
            if sum(self.difficulty_counts.values()) > 200:
                raise ValueError("at most 200 MCQs per request")
        return self


class TargetIn(BaseModel):
    section_id: str | None = None
    start_page: int | None = Field(default=None, ge=1)
    end_page: int | None = Field(default=None, ge=1)


class GenerationRequest(BaseModel):
    resource_id: str
    targets: list[TargetIn] = Field(min_length=1, max_length=100)
    tasks: list[GenerationTask] = Field(min_length=1)
    mcq: MCQRequest | None = None
    flashcards_count: int = Field(default=12, ge=1, le=100)
    language: Literal["en", "ur"] | None = None


class EditRequest(BaseModel):
    changes: dict[str, Any]
    note: str | None = Field(default=None, max_length=2000)


class StatusRequest(BaseModel):
    status: Literal["approved", "rejected", "needs_review", "draft"]
    note: str | None = Field(default=None, max_length=2000)


class FlagRequest(BaseModel):
    flagged: bool = True
    reason: str | None = Field(default=None, max_length=2000)


class BulkReview(BaseModel):
    items: list[dict[str, str]] = Field(min_length=1, max_length=500)
    status: Literal["approved", "rejected", "needs_review"]
    note: str | None = Field(default=None, max_length=2000)


class ManualCreate(BaseModel):
    data: dict[str, Any]


@router.get("/studio/{resource_id}")
def studio(resource_id: str, db: DB) -> dict[str, Any]:
    resource = resource_service.get_resource(db, resource_id)
    sections = db.scalars(
        select(DocumentSection)
        .where(DocumentSection.resource_id == resource_id, DocumentSection.is_active.is_(True))
        .order_by(DocumentSection.position)
    ).all()
    counts = section_counts(db, resource_id)
    jobs = db.scalars(
        select(Job)
        .where(Job.resource_id == resource_id, Job.kind == JobKind.GENERATION)
        .order_by(Job.created_at.desc())
        .limit(10)
    ).all()
    return {
        "resource": {
            "id": resource.id,
            "title": resource.title,
            "file_kind": resource.file_kind,
            "page_count": resource.page_count,
            "processing_status": resource.processing_status,
            "text_status": resource.text_status,
            "subject": resource.subject.name if resource.subject else None,
            "class_level": resource.class_level.name if resource.class_level else None,
            "language": resource.language,
        },
        "sections": [section_dict(s, counts.get(s.id)) for s in sections],
        "unassigned_counts": counts.get("None", {}),
        "counts": review.summary_counts(db, resource_id),
        "ai": ai_status(),
        "tasks": [{"value": t.value, "label": TASK_LABELS[t.value]} for t in GenerationTask],
        "jobs": [job_dict(j) for j in jobs],
    }


@router.post("/generation", status_code=202)
def create_generation(body: GenerationRequest, db: DB) -> dict[str, Any]:
    from app.ai.registry import ai_available

    if not ai_available():
        raise ValidationFailed(
            "AI is not configured. Set AI_PROVIDER, AI_MODEL and AI_API_KEY in the backend environment.",
            code="ai_not_configured",
        )
    resource = resource_service.get_resource(db, body.resource_id)
    if resource.text_status not in {"extracted", "partial"}:
        raise ValidationFailed(
            "This resource has no extracted text yet. Wait for processing to finish."
        )
    targets: list[dict[str, Any]] = []
    for target in body.targets:
        if target.section_id:
            section = db.get(DocumentSection, target.section_id)
            if section is None or section.resource_id != resource.id:
                raise ValidationFailed("A selected section does not belong to this resource.")
            targets.append(
                {
                    "section_id": section.id,
                    "title": section.title,
                    "start_page": section.start_page,
                    "end_page": section.end_page,
                }
            )
        elif target.start_page and target.end_page:
            if target.end_page < target.start_page or (
                resource.page_count and target.end_page > resource.page_count
            ):
                raise ValidationFailed("The page range is outside the document.")
            targets.append(
                {
                    "section_id": None,
                    "title": f"Pages {target.start_page}-{target.end_page}",
                    "start_page": target.start_page,
                    "end_page": target.end_page,
                }
            )
        else:
            raise ValidationFailed("Each target needs a section or a page range.")
    payload: dict[str, Any] = {
        "targets": targets,
        "tasks": [t.value for t in body.tasks],
        "language": body.language,
    }
    if GenerationTask.MCQS in body.tasks:
        mcq = body.mcq or MCQRequest(count=10)
        payload["mcq"] = mcq.model_dump(exclude_none=True)
    if GenerationTask.FLASHCARDS in body.tasks:
        payload["flashcards"] = {"count": body.flashcards_count}
    stages = [
        StageSpec(f"gen_{t.value}", TASK_LABELS[t.value], critical=False)
        for t in dict.fromkeys(body.tasks)
    ]
    label = ", ".join(TASK_LABELS[t.value] for t in dict.fromkeys(body.tasks))
    job = enqueue(
        db, JobKind.GENERATION, stages=stages, title=f"Generate {label}"[:480], resource_id=resource.id, payload=payload,
        priority=80,
    )  # fmt: skip
    return job_dict(job, resource=resource)


@router.get("/items/{entity_type}")
def list_items(
    entity_type: EntityType,
    db: DB,
    resource_id: str | None = None,
    section_id: str | None = None,
    status: str | None = None,
    flagged: bool | None = None,
    content_type: str | None = None,
    kind: str | None = None,
    difficulty: str | None = None,
    question_type: str | None = None,
    q: str | None = Query(None, max_length=200),
    include_superseded: bool = False,
    sort: Literal["newest", "oldest", "quality"] = "newest",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    model = review.model_for(entity_type)
    query = select(model)
    if resource_id:
        query = query.where(model.resource_id == resource_id)
    if section_id:
        query = query.where(
            model.section_id.is_(None) if section_id == "none" else model.section_id == section_id
        )
    if status:
        query = query.where(model.status.in_(status.split(",")))
    elif not include_superseded:
        query = query.where(model.status != ReviewStatus.SUPERSEDED)
    if flagged is not None:
        query = query.where(model.flagged.is_(flagged))
    if content_type and entity_type == "content":
        query = query.where(model.content_type.in_(content_type.split(",")))
    if kind and entity_type == "knowledge":
        query = query.where(model.kind.in_(kind.split(",")))
    if difficulty and entity_type in {"mcq", "flashcard"}:
        query = query.where(model.difficulty.in_(difficulty.split(",")))
    if question_type and entity_type == "mcq":
        query = query.where(model.question_type.in_(question_type.split(",")))
    if q:
        like = f"%{q}%"
        columns = {
            "content": [model.title, model.body_markdown],
            "mcq": [model.question, model.explanation],
            "flashcard": [model.front, model.back],
            "knowledge": [model.term, model.content],
        }[entity_type]
        query = query.where(or_(*[c.ilike(like) for c in columns]))
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    if sort == "quality" and entity_type == "mcq":
        order = [model.quality_score.asc(), model.created_at.desc()]
    elif sort == "oldest":
        order = [model.created_at.asc()]
    else:
        order = [model.created_at.desc()]
    items = db.scalars(
        query.order_by(*order, model.id).limit(page_size).offset((page - 1) * page_size)
    ).all()
    titles = {
        r.id: r.title
        for r in db.scalars(select(Resource).where(Resource.id.in_({i.resource_id for i in items})))
    }
    return {
        "items": [
            {**review.serialize(entity_type, i), "resource_title": titles.get(i.resource_id)}
            for i in items
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.post("/items/{entity_type}", status_code=201)
def create_item(entity_type: EntityType, body: ManualCreate, db: DB) -> dict[str, Any]:
    return review.serialize(entity_type, review.create_manual(db, entity_type, body.data))


@router.get("/items/{entity_type}/{item_id}")
def get_item(entity_type: EntityType, item_id: str, db: DB) -> dict[str, Any]:
    item = review.get_item(db, entity_type, item_id)
    data = review.serialize(entity_type, item)
    model = review.model_for(entity_type)
    replacements = db.scalars(
        select(model).where(model.parent_id == item_id).order_by(model.created_at.desc())
    ).all()
    data["replacements"] = [review.serialize(entity_type, r) for r in replacements]
    data["parent"] = (
        review.serialize(entity_type, db.get(model, item.parent_id)) if item.parent_id else None
    )
    resource = db.get(Resource, item.resource_id)
    data["resource_title"] = resource.title if resource else None
    section = db.get(DocumentSection, item.section_id) if item.section_id else None
    data["section"] = section_dict(section) if section else None
    return data


@router.patch("/items/{entity_type}/{item_id}")
def edit_item(entity_type: EntityType, item_id: str, body: EditRequest, db: DB) -> dict[str, Any]:
    item = review.get_item(db, entity_type, item_id)
    return review.serialize(
        entity_type, review.edit_item(db, entity_type, item, body.changes, body.note)
    )


@router.post("/items/{entity_type}/{item_id}/status")
def set_status(
    entity_type: EntityType, item_id: str, body: StatusRequest, db: DB
) -> dict[str, Any]:
    item = review.get_item(db, entity_type, item_id)
    return review.serialize(
        entity_type, review.set_status(db, entity_type, item, body.status, body.note)
    )


@router.post("/items/{entity_type}/{item_id}/flag")
def flag(entity_type: EntityType, item_id: str, body: FlagRequest, db: DB) -> dict[str, Any]:
    item = review.get_item(db, entity_type, item_id)
    return review.serialize(
        entity_type, review.set_flag(db, entity_type, item, body.flagged, body.reason)
    )


@router.post("/items/{entity_type}/{item_id}/regenerate", status_code=202)
def regenerate(entity_type: EntityType, item_id: str, db: DB) -> dict[str, Any]:
    item = review.get_item(db, entity_type, item_id)
    return job_dict(review.regenerate(db, entity_type, item))


@router.get("/items/{entity_type}/{item_id}/revisions")
def revisions(entity_type: EntityType, item_id: str, db: DB) -> dict[str, Any]:
    review.get_item(db, entity_type, item_id)
    return {"items": review.revisions(db, entity_type, item_id)}


@router.get("/review/summary")
def review_summary(db: DB, resource_id: str | None = None) -> dict[str, Any]:
    return review.summary_counts(db, resource_id)


@router.post("/review/bulk")
def bulk_review(body: BulkReview, db: DB) -> dict[str, Any]:
    updated, errors = 0, []
    for entry in body.items:
        try:
            entity_type, item_id = entry["entity_type"], entry["id"]
            item = review.get_item(db, entity_type, item_id)
            review.set_status(db, entity_type, item, body.status, body.note)
            updated += 1
        except Exception as exc:
            errors.append({"item": entry, "message": getattr(exc, "message", str(exc))})
    return {"updated": updated, "errors": errors}
