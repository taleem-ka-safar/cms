from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import func, select

from app.api.deps import DB
from app.api.serializers import job_dict, section_dict
from app.core.errors import NotFoundError, ValidationFailed
from app.core.ids import new_id
from app.db.enums import SectionSource
from app.db.models import (
    MCQ,
    Chapter,
    DocumentSection,
    Flashcard,
    GeneratedContent,
    KnowledgeItem,
    Topic,
)
from app.services import resources as resource_service

router = APIRouter(prefix="/api/resources/{resource_id}/sections", tags=["sections"])


class SectionCreate(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    kind: Literal["chapter", "section", "subsection", "topic", "part"] = "section"
    level: int = Field(default=1, ge=1, le=4)
    start_page: int = Field(ge=1)
    end_page: int = Field(ge=1)
    parent_id: str | None = None
    number: str | None = Field(default=None, max_length=32)

    @model_validator(mode="after")
    def _range(self) -> SectionCreate:
        if self.end_page < self.start_page:
            raise ValueError("end_page must be greater than or equal to start_page")
        return self


class SectionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    kind: Literal["chapter", "section", "subsection", "topic", "part"] | None = None
    level: int | None = Field(default=None, ge=1, le=4)
    start_page: int | None = Field(default=None, ge=1)
    end_page: int | None = Field(default=None, ge=1)
    number: str | None = Field(default=None, max_length=32)
    taxonomy_chapter_id: str | None = None
    taxonomy_topic_id: str | None = None


class DetectRequest(BaseModel):
    replace_manual: bool = False


def section_counts(db: Any, resource_id: str) -> dict[str, dict[str, int]]:
    counts: dict[str, dict[str, int]] = {}
    for name, model in (
        ("content", GeneratedContent),
        ("mcqs", MCQ),
        ("flashcards", Flashcard),
        ("knowledge", KnowledgeItem),
    ):
        rows = db.execute(
            select(model.section_id, func.count())
            .where(
                model.resource_id == resource_id, model.status.notin_(["superseded", "rejected"])
            )
            .group_by(model.section_id)
        ).all()
        for section_id, count in rows:
            counts.setdefault(str(section_id), {})[name] = int(count)
    return counts


@router.get("")
def list_sections(resource_id: str, db: DB, include_inactive: bool = False) -> dict[str, Any]:
    resource = resource_service.get_resource(db, resource_id)
    query = select(DocumentSection).where(DocumentSection.resource_id == resource_id)
    if not include_inactive:
        query = query.where(DocumentSection.is_active.is_(True))
    sections = db.scalars(
        query.order_by(DocumentSection.position, DocumentSection.start_page)
    ).all()
    counts = section_counts(db, resource_id)
    return {
        "items": [section_dict(s, counts.get(s.id)) for s in sections],
        "page_count": resource.page_count,
        "unassigned_counts": counts.get("None", {}),
    }


def _validate_range(start: int, end: int, page_count: int | None) -> None:
    if end < start:
        raise ValidationFailed("The end page must not be before the start page.")
    if page_count and end > page_count:
        raise ValidationFailed(f"The document has {page_count} pages.")


@router.post("", status_code=201)
def create_section(resource_id: str, body: SectionCreate, db: DB) -> dict[str, Any]:
    resource = resource_service.get_resource(db, resource_id)
    _validate_range(body.start_page, body.end_page, resource.page_count)
    position = (
        db.scalar(
            select(func.max(DocumentSection.position)).where(
                DocumentSection.resource_id == resource_id
            )
        )
        or 0
    ) + 1
    section = DocumentSection(
        id=new_id(),
        resource_id=resource_id,
        parent_id=body.parent_id,
        kind=body.kind,
        title=body.title.strip(),
        number=body.number,
        level=body.level,
        position=position,
        start_page=body.start_page,
        end_page=body.end_page,
        source=SectionSource.MANUAL,
        confidence=1.0,
        is_active=True,
    )
    db.add(section)
    db.flush()
    _reorder(db, resource_id)
    return section_dict(section)


def _reorder(db: Any, resource_id: str) -> None:
    sections = db.scalars(
        select(DocumentSection)
        .where(DocumentSection.resource_id == resource_id, DocumentSection.is_active.is_(True))
        .order_by(DocumentSection.start_page, DocumentSection.level, DocumentSection.position)
    ).all()
    for index, section in enumerate(sections):
        section.position = index


@router.patch("/{section_id}")
def update_section(
    resource_id: str, section_id: str, body: SectionUpdate, db: DB
) -> dict[str, Any]:
    resource = resource_service.get_resource(db, resource_id)
    section = db.get(DocumentSection, section_id)
    if section is None or section.resource_id != resource_id:
        raise NotFoundError("Section not found.")
    changes = body.model_dump(exclude_unset=True)
    if (
        changes.get("taxonomy_chapter_id")
        and db.get(Chapter, changes["taxonomy_chapter_id"]) is None
    ):
        raise ValidationFailed("Unknown curriculum chapter.")
    if changes.get("taxonomy_topic_id") and db.get(Topic, changes["taxonomy_topic_id"]) is None:
        raise ValidationFailed("Unknown curriculum topic.")
    structural = {"title", "kind", "level", "start_page", "end_page", "number"}
    for key, value in changes.items():
        setattr(section, key, value)
    _validate_range(section.start_page, section.end_page, resource.page_count)
    if structural & set(changes):
        section.source = SectionSource.MANUAL  # edited sections are preserved on re-detection
    db.flush()
    _reorder(db, resource_id)
    return section_dict(section)


@router.delete("/{section_id}")
def delete_section(resource_id: str, section_id: str, db: DB) -> dict[str, Any]:
    section = db.get(DocumentSection, section_id)
    if section is None or section.resource_id != resource_id:
        raise NotFoundError("Section not found.")
    # Deactivate rather than delete: generated content keeps a valid source reference.
    section.is_active = False
    for child in db.scalars(select(DocumentSection).where(DocumentSection.parent_id == section_id)):
        child.parent_id = section.parent_id
    return {"id": section_id, "deleted": True}


@router.post("/detect", status_code=202)
def detect(resource_id: str, body: DetectRequest, db: DB) -> dict[str, Any]:
    resource = resource_service.get_resource(db, resource_id)
    job = resource_service.reprocess(
        db, resource, "structure", ocr={"replace_manual": body.replace_manual}
    )
    return job_dict(job, resource=resource)
