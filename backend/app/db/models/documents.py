from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin
from app.db.enums import ExtractionMethod, OcrStatus
from app.db.types import JSONType, UTCDateTime


class DocumentPage(IdMixin, TimestampMixin, Base):
    """One page (PDF page, slide, image, or document segment) of a resource.

    Text is kept in three independent layers and is never overwritten across layers:
      raw_text       output of the text layer / OCR engine (selected extraction)
      cleaned_text   output of the normalization pipeline, derived from raw_text
      corrected_text human correction; when present it is the authoritative text
    """

    __tablename__ = "document_pages"
    __table_args__ = (
        UniqueConstraint("resource_id", "page_number", name="uq_pages_resource_page"),
    )

    resource_id: Mapped[str] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    page_label: Mapped[str | None] = mapped_column(String(32))
    unit: Mapped[str] = mapped_column(String(16), default="page", nullable=False)
    width: Mapped[float | None] = mapped_column(Float)
    height: Mapped[float | None] = mapped_column(Float)
    rotation: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    classification: Mapped[str | None] = mapped_column(String(24), index=True)
    has_text_layer: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    text_layer_chars: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    text_layer_quality: Mapped[float | None] = mapped_column(Float)
    image_coverage: Mapped[float | None] = mapped_column(Float)
    image_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    needs_ocr: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    extraction_method: Mapped[str] = mapped_column(
        String(24), default=ExtractionMethod.NONE, nullable=False
    )
    ocr_status: Mapped[str] = mapped_column(
        String(24), default=OcrStatus.NOT_NEEDED, nullable=False, index=True
    )
    ocr_confidence: Mapped[float | None] = mapped_column(Float)
    ocr_engine: Mapped[str | None] = mapped_column(String(64))

    raw_text: Mapped[str | None] = mapped_column(Text)
    cleaned_text: Mapped[str | None] = mapped_column(Text)
    structured_text: Mapped[str | None] = mapped_column(Text)
    corrected_text: Mapped[str | None] = mapped_column(Text)
    corrected_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    cleaning_report: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    blocks: Mapped[list[dict[str, Any]]] = mapped_column(JSONType, default=list, nullable=False)

    word_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    language: Mapped[str | None] = mapped_column(String(16))
    flags: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)

    @property
    def best_text(self) -> str:
        return self.corrected_text or self.cleaned_text or self.raw_text or ""


class PageExtraction(IdMixin, TimestampMixin, Base):
    """History of every extraction / OCR attempt for a page (never deleted)."""

    __tablename__ = "page_extractions"

    page_id: Mapped[str] = mapped_column(
        ForeignKey("document_pages.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resource_id: Mapped[str] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    method: Mapped[str] = mapped_column(String(24), nullable=False)
    engine: Mapped[str | None] = mapped_column(String(64))
    engine_version: Mapped[str | None] = mapped_column(String(64))
    settings: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    text: Mapped[str] = mapped_column(Text, default="", nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float)
    word_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    low_confidence_words: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    is_selected: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    data_file_id: Mapped[str | None] = mapped_column(
        ForeignKey("stored_files.id", ondelete="SET NULL")
    )
    notes: Mapped[list[str]] = mapped_column(JSONType, default=list, nullable=False)


class DocumentSection(IdMixin, TimestampMixin, Base):
    """Detected document structure (chapters/sections/topics) with page ranges.

    This is the *document's* structure, distinct from the curriculum taxonomy. A section
    can be linked to a taxonomy chapter/topic. Re-detection deactivates previous automatic
    sections instead of deleting them, so generated content keeps a valid reference.
    """

    __tablename__ = "document_sections"

    resource_id: Mapped[str] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    parent_id: Mapped[str | None] = mapped_column(
        ForeignKey("document_sections.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    number: Mapped[str | None] = mapped_column(String(32))
    level: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    position: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    start_page: Mapped[int] = mapped_column(Integer, nullable=False)
    end_page: Mapped[int] = mapped_column(Integer, nullable=False)
    source: Mapped[str] = mapped_column(String(24), nullable=False)
    confidence: Mapped[float | None] = mapped_column(Float)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    taxonomy_chapter_id: Mapped[str | None] = mapped_column(
        ForeignKey("chapters.id", ondelete="SET NULL")
    )
    taxonomy_topic_id: Mapped[str | None] = mapped_column(
        ForeignKey("topics.id", ondelete="SET NULL")
    )
    detection: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class OptimizationRun(IdMixin, TimestampMixin, Base):
    __tablename__ = "optimization_runs"

    resource_id: Mapped[str] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    source_file_id: Mapped[str | None] = mapped_column(
        ForeignKey("stored_files.id", ondelete="SET NULL")
    )
    output_file_id: Mapped[str | None] = mapped_column(
        ForeignKey("stored_files.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # pdf | image
    profile: Mapped[str] = mapped_column(String(32), nullable=False)
    settings: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    original_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    output_size: Mapped[int | None] = mapped_column(BigInteger)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    verification: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    stats: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    message: Mapped[str | None] = mapped_column(Text)

    @property
    def saved_bytes(self) -> int:
        if self.output_size is None:
            return 0
        return max(self.original_size - self.output_size, 0)


class DocumentAnalysis(IdMixin, TimestampMixin, Base):
    """AI document analysis output (validated), kept per run for traceability."""

    __tablename__ = "document_analyses"

    resource_id: Mapped[str] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    job_id: Mapped[str | None] = mapped_column(ForeignKey("jobs.id", ondelete="SET NULL"))
    result: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt_version: Mapped[str] = mapped_column(String(32), nullable=False)
    source_pages: Mapped[list[int]] = mapped_column(JSONType, default=list, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
