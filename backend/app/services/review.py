"""Human review workflow for generated content.

Statuses: draft -> generated -> needs_review -> approved | rejected -> exported.
* Nothing is approved automatically.
* Editing an approved/exported item returns it to needs_review (re-approval required).
* Approving a regenerated replacement supersedes the item it replaces; until then the
  previously approved item stays approved and in use.
* Every change is written to `content_revisions`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.generation import add_revision
from app.ai.quality.mcq_checks import MCQDraft, check_mcq
from app.api import serializers
from app.core.errors import ConflictError, NotFoundError, ValidationFailed
from app.core.ids import new_id
from app.core.timeutil import utcnow
from app.db.enums import APPROVED_STATUSES, GenerationTask, JobKind, ReviewStatus
from app.db.models import (
    MCQ,
    ContentRevision,
    DocumentSection,
    Flashcard,
    GeneratedContent,
    KnowledgeItem,
    Resource,
)
from app.jobs.queue import StageSpec, enqueue

MODELS: dict[str, Any] = {
    "content": GeneratedContent,
    "mcq": MCQ,
    "flashcard": Flashcard,
    "knowledge": KnowledgeItem,
}
SERIALIZERS: dict[str, Callable[[Any], dict[str, Any]]] = {
    "content": serializers.content_api,
    "mcq": serializers.mcq_api,
    "flashcard": serializers.flashcard_api,
    "knowledge": serializers.knowledge_api,
}
EDITABLE: dict[str, set[str]] = {
    "content": {"title", "body_markdown"},
    "mcq": {"question", "options", "correct_index", "explanation", "difficulty", "question_type", "cognitive_level", "topic_name", "subtopic_name"},
    "flashcard": {"front", "back", "topic_name", "difficulty"},
    "knowledge": {"term", "content", "data", "topic_name"},
}  # fmt: skip
SETTABLE_STATUSES = {
    ReviewStatus.APPROVED,
    ReviewStatus.REJECTED,
    ReviewStatus.NEEDS_REVIEW,
    ReviewStatus.DRAFT,
}
CONTENT_TASKS = {
    "chapter_summary": GenerationTask.CHAPTER_SUMMARY,
    "study_notes": GenerationTask.STUDY_NOTES,
    "topic_explanation": GenerationTask.TOPIC_EXPLANATION,
    "learning_objectives": GenerationTask.LEARNING_OBJECTIVES,
    "revision_notes": GenerationTask.REVISION_NOTES,
}


def model_for(entity_type: str) -> Any:
    model = MODELS.get(entity_type)
    if model is None:
        raise NotFoundError(f"Unknown item type '{entity_type}'.")
    return model


def get_item(db: Session, entity_type: str, item_id: str) -> Any:
    item = db.get(model_for(entity_type), item_id)
    if item is None:
        raise NotFoundError("Item not found.")
    return item


def serialize(entity_type: str, item: Any) -> dict[str, Any]:
    return SERIALIZERS[entity_type](item)


def _requality_mcq(item: MCQ) -> None:
    grounding = item.grounding or {}
    solution = item.solution or {}
    report = check_mcq(
        MCQDraft(
            question=item.question,
            options=list(item.options),
            correct_index=item.correct_index,
            explanation=item.explanation,
            question_type=item.question_type,
            difficulty=item.difficulty,
            calculation=solution.get("calculation"),
            answer_value=solution.get("answer_value"),
            answer_unit=solution.get("answer_unit"),
            grounding_status=grounding.get("status"),
            grounding_score=grounding.get("score"),
        ),
        expected_options=None,
    )
    previous_review = (item.quality or {}).get("checks", {}).get("ai_review")
    data = report.as_dict()
    if previous_review:
        data["checks"]["ai_review_before_edit"] = previous_review  # type: ignore[index]
    item.quality = data
    item.quality_score = report.score


def validate_mcq_fields(options: list[str], correct_index: int) -> None:
    if not 2 <= len(options) <= 6:
        raise ValidationFailed("An MCQ needs between 2 and 6 options.")
    if any(not str(o).strip() for o in options):
        raise ValidationFailed("Options cannot be empty.")
    if not 0 <= correct_index < len(options):
        raise ValidationFailed("The correct answer must be one of the options.")


def edit_item(
    db: Session, entity_type: str, item: Any, changes: dict[str, Any], note: str | None = None
) -> Any:
    allowed = EDITABLE[entity_type]
    unknown = set(changes) - allowed
    if unknown:
        raise ValidationFailed(f"These fields cannot be edited: {', '.join(sorted(unknown))}.")
    if item.status == ReviewStatus.SUPERSEDED:
        raise ConflictError(
            "This item was replaced by a newer version and can no longer be edited."
        )
    if entity_type == "mcq":
        options = [str(o).strip() for o in changes.get("options", item.options)]
        correct = int(changes.get("correct_index", item.correct_index))
        validate_mcq_fields(options, correct)
        changes["options"] = options
        changes["correct_index"] = correct
    for key, value in changes.items():
        if isinstance(value, str):
            value = value.strip()
            if not value and key in {"title", "body_markdown", "question", "front", "back", "term"}:
                raise ValidationFailed(f"{key.replace('_', ' ').capitalize()} cannot be empty.")
        setattr(item, key, value)
    item.edited = True
    if item.status in APPROVED_STATUSES:
        item.status = ReviewStatus.NEEDS_REVIEW
        note = (note + " · " if note else "") + "Edited after approval; returned to review."
    if entity_type == "mcq":
        _requality_mcq(item)
    item.updated_at = utcnow()
    db.flush()
    add_revision(db, entity_type, item, "edited", note=note)
    return item


def set_status(
    db: Session, entity_type: str, item: Any, status: str, note: str | None = None
) -> Any:
    if status not in SETTABLE_STATUSES:
        raise ValidationFailed(f"Status '{status}' cannot be set manually.")
    if item.status == ReviewStatus.SUPERSEDED:
        raise ConflictError("This item was replaced by a newer version.")
    if status == ReviewStatus.APPROVED and entity_type == "mcq":
        validate_mcq_fields(list(item.options), item.correct_index)
    model = model_for(entity_type)
    item.status = status
    item.review_note = note or item.review_note
    item.reviewed_at = utcnow()
    if status == ReviewStatus.APPROVED and item.flagged:
        item.flagged = False
        item.flag_reason = None
        note = (note + " · " if note else "") + "Flag cleared on approval."
    if status == ReviewStatus.APPROVED and item.parent_id:
        parent = db.get(model, item.parent_id)
        if parent is not None and parent.status != ReviewStatus.SUPERSEDED:
            parent.status = ReviewStatus.SUPERSEDED
            parent.superseded_by_id = item.id
            add_revision(
                db, entity_type, parent, "superseded", note=f"Replaced by approved item {item.id}"
            )
    db.flush()
    add_revision(db, entity_type, item, "status_changed", note=note)
    return item


def set_flag(db: Session, entity_type: str, item: Any, flagged: bool, reason: str | None) -> Any:
    item.flagged = flagged
    item.flag_reason = (reason or "").strip() or ("Flagged by reviewer" if flagged else None)
    if flagged and item.status in APPROVED_STATUSES:
        item.status = ReviewStatus.NEEDS_REVIEW
    db.flush()
    add_revision(
        db, entity_type, item, "flagged" if flagged else "unflagged", note=item.flag_reason
    )
    return item


def revisions(db: Session, entity_type: str, item_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(ContentRevision)
        .where(ContentRevision.entity_type == entity_type, ContentRevision.entity_id == item_id)
        .order_by(ContentRevision.revision.desc())
    )
    return [
        {
            "id": r.id,
            "revision": r.revision,
            "action": r.action,
            "status": r.status,
            "note": r.note,
            "snapshot": r.snapshot,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


def target_for_item(db: Session, item: Any) -> dict[str, Any]:
    if item.section_id:
        section = db.get(DocumentSection, item.section_id)
        if section is not None:
            return {
                "section_id": section.id,
                "title": section.title,
                "start_page": section.start_page,
                "end_page": section.end_page,
            }
    pages = sorted(item.source_pages or [])
    if not pages:
        resource = db.get(Resource, item.resource_id)
        pages = [1, (resource.page_count or 1) if resource else 1]
    return {
        "section_id": None,
        "title": f"Pages {pages[0]}-{pages[-1]}",
        "start_page": pages[0],
        "end_page": pages[-1],
    }


def regenerate(db: Session, entity_type: str, item: Any) -> Any:
    from app.ai.generation import TASK_LABELS
    from app.ai.registry import ai_available

    if not ai_available():
        raise ValidationFailed(
            "AI is not configured; regeneration is unavailable.", code="ai_not_configured"
        )
    if item.status == ReviewStatus.SUPERSEDED:
        raise ConflictError("This item was already replaced.")
    payload: dict[str, Any] = {
        "targets": [target_for_item(db, item)],
        "regenerate": {"entity_type": entity_type, "entity_id": item.id},
        "language": getattr(item, "language", None),
    }
    if entity_type == "mcq":
        task = GenerationTask.MCQS
        payload["mcq"] = {
            "difficulty_counts": {item.difficulty: 1},
            "types": [item.question_type],
            "options": len(item.options),
        }
    elif entity_type == "flashcard":
        task = GenerationTask.FLASHCARDS
        payload["flashcards"] = {"count": 1}
    elif entity_type == "content":
        task = CONTENT_TASKS[item.content_type]
    else:
        task = {"definition": GenerationTask.DEFINITIONS, "formula": GenerationTask.FORMULAS}.get(
            item.kind, GenerationTask.CONCEPTS
        )
    payload["tasks"] = [task.value]
    return enqueue(
        db,
        JobKind.GENERATION,
        stages=[
            StageSpec(
                f"gen_{task.value}", f"Regenerate {TASK_LABELS[task.value].lower()}", critical=True
            )
        ],
        title=f"Regenerate {entity_type}",
        resource_id=item.resource_id,
        payload=payload,
        priority=50,
    )


def summary_counts(db: Session, resource_id: str | None = None) -> dict[str, dict[str, int]]:
    result: dict[str, dict[str, int]] = {}
    for name, model in MODELS.items():
        query = select(model.status, func.count()).group_by(model.status)
        if resource_id:
            query = query.where(model.resource_id == resource_id)
        result[name] = {str(s): int(c) for s, c in db.execute(query).all()}
        flagged = (
            select(func.count())
            .select_from(model)
            .where(
                model.flagged.is_(True),
                model.status.in_([ReviewStatus.NEEDS_REVIEW, ReviewStatus.GENERATED]),
            )
        )
        if resource_id:
            flagged = flagged.where(model.resource_id == resource_id)
        result[name]["flagged"] = int(db.scalar(flagged) or 0)
    return result


def create_manual(db: Session, entity_type: str, data: dict[str, Any]) -> Any:
    resource = db.get(Resource, data.get("resource_id"))
    if resource is None:
        raise ValidationFailed("Choose the resource this item belongs to.")
    common = {
        "id": new_id(),
        "resource_id": resource.id,
        "section_id": data.get("section_id"),
        "source_pages": [int(p) for p in data.get("source_pages") or []],
        "source_quote": data.get("source_quote"),
        "origin": "manual",
        "status": ReviewStatus.NEEDS_REVIEW,
    }
    if entity_type == "mcq":
        options = [str(o).strip() for o in data.get("options") or []]
        correct = int(data.get("correct_index", 0))
        validate_mcq_fields(options, correct)
        item: Any = MCQ(
            **common, question=str(data.get("question") or "").strip(), options=options, correct_index=correct,
            explanation=str(data.get("explanation") or "").strip(), difficulty=data.get("difficulty") or "medium",
            question_type=data.get("question_type") or "conceptual", cognitive_level=data.get("cognitive_level"),
            topic_name=data.get("topic_name"), subject_name=resource.subject.name if resource.subject else None,
        )  # fmt: skip
        if len(item.question) < 5:
            raise ValidationFailed("The question is too short.")
        _requality_mcq(item)
    elif entity_type == "flashcard":
        item = Flashcard(
            **common, front=str(data.get("front") or "").strip(), back=str(data.get("back") or "").strip(),
            topic_name=data.get("topic_name"), difficulty=data.get("difficulty") or "medium",
        )  # fmt: skip
        if not item.front or not item.back:
            raise ValidationFailed("Both sides of the flashcard are required.")
    else:
        raise ValidationFailed("Manual creation is available for MCQs and flashcards.")
    db.add(item)
    db.flush()
    add_revision(db, entity_type, item, "created", note="Created manually")
    return item
