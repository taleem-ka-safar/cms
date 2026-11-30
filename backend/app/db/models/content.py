"""AI-generated (or manually authored) educational content.

Every item carries:
* review state (status, flag, reviewer note) - nothing is published automatically;
* traceability (resource, section, source pages, evidence quote, model, prompt version,
  generation job, source text hash);
* versioning (parent_id / superseded_by_id) so regeneration never silently replaces
  approved content.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, declared_attr, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin
from app.db.enums import ReviewStatus
from app.db.types import JSONType, UTCDateTime


class ReviewableMixin:
    status: Mapped[str] = mapped_column(
        String(24), default=ReviewStatus.NEEDS_REVIEW, nullable=False, index=True
    )
    flagged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    flag_reason: Mapped[str | None] = mapped_column(Text)
    review_note: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    edited: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    quality: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class TraceableMixin:
    @declared_attr
    def resource_id(cls) -> Mapped[str]:  # noqa: N805
        return mapped_column(
            ForeignKey("resources.id", ondelete="CASCADE"), nullable=False, index=True
        )

    @declared_attr
    def section_id(cls) -> Mapped[str | None]:  # noqa: N805
        return mapped_column(ForeignKey("document_sections.id", ondelete="SET NULL"), index=True)

    @declared_attr
    def generation_job_id(cls) -> Mapped[str | None]:  # noqa: N805
        return mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"), index=True)

    source_pages: Mapped[list[int]] = mapped_column(JSONType, default=list, nullable=False)
    source_quote: Mapped[str | None] = mapped_column(Text)
    grounding: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    source_text_hash: Mapped[str | None] = mapped_column(String(64))
    provider: Mapped[str | None] = mapped_column(String(32))
    model: Mapped[str | None] = mapped_column(String(120))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    origin: Mapped[str] = mapped_column(String(16), default="ai", nullable=False)  # ai | manual


class GeneratedContent(IdMixin, TimestampMixin, ReviewableMixin, TraceableMixin, Base):
    """Summaries, study notes, topic explanations, learning objectives, revision notes."""

    __tablename__ = "generated_content"

    content_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    body: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    body_markdown: Mapped[str] = mapped_column(Text, default="", nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("generated_content.id", ondelete="SET NULL")
    )
    superseded_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("generated_content.id", ondelete="SET NULL")
    )


class MCQ(IdMixin, TimestampMixin, ReviewableMixin, TraceableMixin, Base):
    __tablename__ = "mcqs"

    question: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[str]] = mapped_column(JSONType, nullable=False)
    correct_index: Mapped[int] = mapped_column(Integer, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, default="", nullable=False)
    difficulty: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    question_type: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    cognitive_level: Mapped[str | None] = mapped_column(String(24))
    subject_name: Mapped[str | None] = mapped_column(String(200))
    chapter_name: Mapped[str | None] = mapped_column(String(300))
    topic_name: Mapped[str | None] = mapped_column(String(300))
    subtopic_name: Mapped[str | None] = mapped_column(String(300))
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    solution: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    quality_score: Mapped[float | None] = mapped_column(Float, index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("mcqs.id", ondelete="SET NULL"))
    superseded_by_id: Mapped[str | None] = mapped_column(ForeignKey("mcqs.id", ondelete="SET NULL"))

    @property
    def correct_letter(self) -> str:
        return chr(ord("A") + self.correct_index)


class Flashcard(IdMixin, TimestampMixin, ReviewableMixin, TraceableMixin, Base):
    __tablename__ = "flashcards"

    front: Mapped[str] = mapped_column(Text, nullable=False)
    back: Mapped[str] = mapped_column(Text, nullable=False)
    topic_name: Mapped[str | None] = mapped_column(String(300))
    difficulty: Mapped[str] = mapped_column(String(16), default="medium", nullable=False)
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("flashcards.id", ondelete="SET NULL"))
    superseded_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("flashcards.id", ondelete="SET NULL")
    )


class KnowledgeItem(IdMixin, TimestampMixin, ReviewableMixin, TraceableMixin, Base):
    """Definitions, formulas, concepts, laws, principles, key terms, misconceptions."""

    __tablename__ = "knowledge_items"

    kind: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    term: Mapped[str] = mapped_column(String(500), nullable=False)
    content: Mapped[str] = mapped_column(Text, default="", nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    subject_name: Mapped[str | None] = mapped_column(String(200))
    topic_name: Mapped[str | None] = mapped_column(String(300))
    language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_items.id", ondelete="SET NULL")
    )
    superseded_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("knowledge_items.id", ondelete="SET NULL")
    )


class ContentRevision(IdMixin, TimestampMixin, Base):
    """Append-only history of every change to reviewable content."""

    __tablename__ = "content_revisions"

    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str | None] = mapped_column(String(24))
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
