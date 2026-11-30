from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Float,
    ForeignKey,
    Integer,
    String,
    Table,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, IdMixin, TimestampMixin
from app.db.enums import AiStatus, OcrStatus, ProcessingStatus, TextStatus, UploadStatus
from app.db.types import JSONType, UTCDateTime

resource_topics = Table(
    "resource_topics",
    Base.metadata,
    Column("resource_id", ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True),
    Column("topic_id", ForeignKey("topics.id", ondelete="CASCADE"), primary_key=True),
)

resource_tags = Table(
    "resource_tags",
    Base.metadata,
    Column("resource_id", ForeignKey("resources.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True),
)


class Batch(IdMixin, TimestampMixin, Base):
    """A group of uploads submitted together (multi-file or folder upload)."""

    __tablename__ = "batches"

    name: Mapped[str] = mapped_column(String(300), nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="upload", nullable=False)
    expected_files: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    options: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text)


class Resource(IdMixin, TimestampMixin, Base):
    __tablename__ = "resources"

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    original_filename: Mapped[str] = mapped_column(String(500), nullable=False)
    relative_path: Mapped[str | None] = mapped_column(String(1000))
    file_kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    extension: Mapped[str] = mapped_column(String(16), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    file_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    original_file_id: Mapped[str | None] = mapped_column(
        ForeignKey("stored_files.id", ondelete="SET NULL", use_alter=True)
    )
    optimized_file_id: Mapped[str | None] = mapped_column(
        ForeignKey("stored_files.id", ondelete="SET NULL", use_alter=True)
    )
    thumbnail_file_id: Mapped[str | None] = mapped_column(
        ForeignKey("stored_files.id", ondelete="SET NULL", use_alter=True)
    )
    preview_pdf_file_id: Mapped[str | None] = mapped_column(
        ForeignKey("stored_files.id", ondelete="SET NULL", use_alter=True)
    )

    page_count: Mapped[int | None] = mapped_column(Integer)
    width: Mapped[float | None] = mapped_column(Float)
    height: Mapped[float | None] = mapped_column(Float)
    language: Mapped[str | None] = mapped_column(String(16))
    language_confidence: Mapped[float | None] = mapped_column(Float)
    word_count: Mapped[int | None] = mapped_column(Integer)

    # Raw technical metadata (PDF info dict, fonts, encryption, EXIF summary, docx props).
    doc_metadata: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    # Page classification summary, scanned page counts, text layer quality.
    inspection: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    # Heuristic / AI classification suggestions awaiting admin confirmation.
    suggestions: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    # Options chosen at upload time (profiles, OCR mode, language).
    processing_options: Mapped[dict[str, Any]] = mapped_column(
        JSONType, default=dict, nullable=False
    )

    processing_status: Mapped[str] = mapped_column(
        String(24), default=ProcessingStatus.UPLOADED, nullable=False, index=True
    )
    text_status: Mapped[str] = mapped_column(
        String(24), default=TextStatus.PENDING, nullable=False, index=True
    )
    ocr_status: Mapped[str] = mapped_column(
        String(24), default=OcrStatus.PENDING, nullable=False, index=True
    )
    ai_status: Mapped[str] = mapped_column(
        String(24), default=AiStatus.NOT_STARTED, nullable=False, index=True
    )
    last_error: Mapped[str | None] = mapped_column(Text)
    processed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    class_id: Mapped[str | None] = mapped_column(
        ForeignKey("classes.id", ondelete="SET NULL"), index=True
    )
    subject_id: Mapped[str | None] = mapped_column(
        ForeignKey("subjects.id", ondelete="SET NULL"), index=True
    )
    chapter_id: Mapped[str | None] = mapped_column(
        ForeignKey("chapters.id", ondelete="SET NULL"), index=True
    )
    resource_type_id: Mapped[str | None] = mapped_column(
        ForeignKey("resource_types.id", ondelete="SET NULL"), index=True
    )
    batch_id: Mapped[str | None] = mapped_column(
        ForeignKey("batches.id", ondelete="SET NULL"), index=True
    )

    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    archived_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    topics = relationship("Topic", secondary=resource_topics, lazy="selectin")
    tags = relationship("Tag", secondary=resource_tags, lazy="selectin")
    class_level = relationship("ClassLevel", lazy="joined")
    subject = relationship("Subject", lazy="joined")
    chapter = relationship("Chapter", lazy="joined")
    resource_type = relationship("ResourceType", lazy="joined")
    batch = relationship("Batch", lazy="joined")


class StoredFile(IdMixin, TimestampMixin, Base):
    """Metadata for every object in storage. The bytes live in the storage backend."""

    __tablename__ = "stored_files"

    resource_id: Mapped[str | None] = mapped_column(
        ForeignKey("resources.id", ondelete="CASCADE"), index=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    backend: Mapped[str] = mapped_column(String(32), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(600), nullable=False, index=True)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    page_number: Mapped[int | None] = mapped_column(Integer)
    variant: Mapped[str | None] = mapped_column(String(64))
    profile: Mapped[str | None] = mapped_column(String(32))
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    download_name: Mapped[str | None] = mapped_column(String(500))
    extra: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)


class UploadSession(IdMixin, TimestampMixin, Base):
    """Resumable chunked upload. Bytes are staged until the upload is completed."""

    __tablename__ = "upload_sessions"

    batch_id: Mapped[str | None] = mapped_column(
        ForeignKey("batches.id", ondelete="SET NULL"), index=True
    )
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    relative_path: Mapped[str | None] = mapped_column(String(1000))
    declared_mime: Mapped[str | None] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_size: Mapped[int] = mapped_column(Integer, nullable=False)
    total_chunks: Mapped[int] = mapped_column(Integer, nullable=False)
    received_chunks: Mapped[list[int]] = mapped_column(JSONType, default=list, nullable=False)
    bytes_received: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), default=UploadStatus.PENDING, nullable=False, index=True
    )
    staging_key: Mapped[str] = mapped_column(String(600), nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64))
    detected_kind: Mapped[str | None] = mapped_column(String(16))
    detected_mime: Mapped[str | None] = mapped_column(String(120))
    resource_id: Mapped[str | None] = mapped_column(
        ForeignKey("resources.id", ondelete="SET NULL"), index=True
    )
    duplicate_of_id: Mapped[str | None] = mapped_column(
        ForeignKey("resources.id", ondelete="SET NULL")
    )
    duplicate_kind: Mapped[str | None] = mapped_column(String(24))
    options: Mapped[dict[str, Any]] = mapped_column(JSONType, default=dict, nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
