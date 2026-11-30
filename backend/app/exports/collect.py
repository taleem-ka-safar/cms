"""Collect a resource's data as plain dicts for export packages and direct downloads."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.enums import APPROVED_STATUSES, REVIEWABLE_STATUSES, FileRole, ReviewStatus
from app.db.models import (
    MCQ,
    DocumentPage,
    DocumentSection,
    Flashcard,
    GeneratedContent,
    KnowledgeItem,
    Resource,
    StoredFile,
)

STATUS_FILTERS: dict[str, list[str]] = {
    "approved": [str(s) for s in APPROVED_STATUSES],
    "reviewable": [str(s) for s in (*APPROVED_STATUSES, *REVIEWABLE_STATUSES, ReviewStatus.DRAFT)],
    "all": [s.value for s in ReviewStatus if s != ReviewStatus.SUPERSEDED],
}


def statuses_for(name: str) -> list[str]:
    return list(STATUS_FILTERS.get(name, STATUS_FILTERS["approved"]))


def _source(item: Any, sections: dict[str, str]) -> dict[str, Any]:
    grounding = item.grounding or {}
    return {
        "pages": list(item.source_pages or []),
        "quote": getattr(item, "source_quote", None),
        "section": sections.get(item.section_id) if item.section_id else None,
        "grounding": grounding.get("status") if isinstance(grounding, dict) else None,
    }


def _provenance(item: Any) -> dict[str, Any]:
    return {
        "origin": item.origin,
        "provider": item.provider,
        "model": item.model,
        "prompt_version": item.prompt_version,
        "generated_at": item.created_at.isoformat() if item.created_at else None,
    }


def mcq_dict(m: MCQ, sections: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "id": m.id,
        "question": m.question,
        "options": list(m.options),
        "correct_index": m.correct_index,
        "correct_answer": m.correct_letter,
        "explanation": m.explanation,
        "difficulty": m.difficulty,
        "question_type": m.question_type,
        "cognitive_level": m.cognitive_level,
        "subject": m.subject_name,
        "chapter": m.chapter_name,
        "topic": m.topic_name,
        "subtopic": m.subtopic_name,
        "language": m.language,
        "section_id": m.section_id,
        "source_pages": list(m.source_pages or []),
        "source_quote": m.source_quote,
        "status": m.status,
        "review_status": m.status,
        "quality_score": m.quality_score,
        "source": _source(m, sections or {}),
        "provenance": _provenance(m),
    }


def flashcard_dict(c: Flashcard, sections: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "id": c.id,
        "front": c.front,
        "back": c.back,
        "topic": c.topic_name,
        "difficulty": c.difficulty,
        "section_id": c.section_id,
        "source_pages": list(c.source_pages or []),
        "status": c.status,
        "review_status": c.status,
        "source": _source(c, sections or {}),
        "provenance": _provenance(c),
    }


def content_dict(g: GeneratedContent, sections: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "id": g.id,
        "type": g.content_type,
        "title": g.title,
        "markdown": g.body_markdown,
        "body_markdown": g.body_markdown,
        "structured": g.body,
        "section_id": g.section_id,
        "source_pages": list(g.source_pages or []),
        "status": g.status,
        "review_status": g.status,
        "edited": g.edited,
        "source": _source(g, sections or {}),
        "provenance": _provenance(g),
    }


def knowledge_dict(k: KnowledgeItem, sections: dict[str, str] | None = None) -> dict[str, Any]:
    return {
        "id": k.id,
        "kind": k.kind,
        "term": k.term,
        "content": k.content,
        "data": k.data,
        "section_id": k.section_id,
        "source_pages": list(k.source_pages or []),
        "status": k.status,
        "review_status": k.status,
        "source": _source(k, sections or {}),
        "provenance": _provenance(k),
    }


@dataclass
class ResourceBundle:
    resource: Resource
    files: list[StoredFile]
    pages: list[DocumentPage]
    sections: list[DocumentSection]
    content: list[GeneratedContent] = field(default_factory=list)
    knowledge: list[KnowledgeItem] = field(default_factory=list)
    mcqs: list[MCQ] = field(default_factory=list)
    flashcards: list[Flashcard] = field(default_factory=list)

    @property
    def section_titles(self) -> dict[str, str]:
        return {s.id: s.title for s in self.sections}


def collect(
    db: Session,
    resource_id: str,
    *,
    status_filter: str = "approved",
    section_ids: list[str] | None = None,
) -> ResourceBundle:
    resource = db.get(Resource, resource_id)
    if resource is None:
        raise ValueError(f"resource {resource_id} not found")
    statuses = statuses_for(status_filter)
    files = list(
        db.scalars(
            select(StoredFile).where(
                StoredFile.resource_id == resource_id,
                StoredFile.role.in_(
                    [FileRole.ORIGINAL, FileRole.OPTIMIZED, FileRole.VARIANT, FileRole.PREVIEW_PDF]
                ),
                StoredFile.is_current.is_(True),
            )
        )
    )
    pages = list(
        db.scalars(
            select(DocumentPage)
            .where(DocumentPage.resource_id == resource_id)
            .order_by(DocumentPage.page_number)
        )
    )
    sections = list(
        db.scalars(
            select(DocumentSection)
            .where(DocumentSection.resource_id == resource_id, DocumentSection.is_active.is_(True))
            .order_by(DocumentSection.position)
        )
    )

    def scoped(model: Any) -> Any:
        query = select(model).where(model.resource_id == resource_id, model.status.in_(statuses))
        if section_ids:
            query = query.where(model.section_id.in_(section_ids))
        return query.order_by(model.created_at)

    return ResourceBundle(
        resource=resource,
        files=files,
        pages=pages,
        sections=sections,
        content=list(db.scalars(scoped(GeneratedContent))),
        knowledge=list(db.scalars(scoped(KnowledgeItem))),
        mcqs=list(db.scalars(scoped(MCQ))),
        flashcards=list(db.scalars(scoped(Flashcard))),
    )


def page_dicts(pages: list[DocumentPage]) -> list[dict[str, Any]]:
    return [
        {
            "page_number": p.page_number,
            "label": p.page_label,
            "unit": p.unit,
            "extraction_method": p.extraction_method,
            "ocr_confidence": p.ocr_confidence,
            "language": p.language,
            "text": p.best_text,
            "raw_text": p.raw_text,
            "cleaned_text": p.cleaned_text,
            "corrected_text": p.corrected_text,
        }
        for p in pages
    ]
