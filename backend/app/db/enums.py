"""String enums persisted as plain VARCHAR columns (portable, migration-friendly)."""

from __future__ import annotations

from enum import StrEnum


class FileKind(StrEnum):
    PDF = "pdf"
    IMAGE = "image"
    DOCX = "docx"
    PPTX = "pptx"


class ProcessingStatus(StrEnum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    PROCESSING = "processing"
    PROCESSED = "processed"
    PARTIAL = "partial"  # finished, but some non-critical stages failed
    FAILED = "failed"
    CANCELLED = "cancelled"


class TextStatus(StrEnum):
    PENDING = "pending"
    EXTRACTED = "extracted"
    PARTIAL = "partial"
    NO_TEXT = "no_text"
    FAILED = "failed"


class OcrStatus(StrEnum):
    NOT_NEEDED = "not_needed"
    PENDING = "pending"
    COMPLETED = "completed"
    LOW_CONFIDENCE = "low_confidence"
    PARTIAL = "partial"
    FAILED = "failed"
    SKIPPED = "skipped"  # OCR needed but disabled or engine unavailable


class AiStatus(StrEnum):
    NOT_STARTED = "not_started"
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class JobKind(StrEnum):
    PIPELINE = "pipeline"
    OCR = "ocr"
    GENERATION = "generation"
    ANALYSIS = "analysis"
    EXPORT = "export"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_JOB_STATUSES = (JobStatus.QUEUED, JobStatus.RUNNING)


class StageStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    SKIPPED = "skipped"
    FAILED = "failed"
    CANCELLED = "cancelled"


class FileRole(StrEnum):
    ORIGINAL = "original"
    OPTIMIZED = "optimized"
    VARIANT = "variant"  # e.g. AVIF/WebP alternates of an optimized image
    THUMBNAIL = "thumbnail"
    PAGE_PREVIEW = "page_preview"
    PREVIEW_PDF = "preview_pdf"  # DOCX/PPTX rendered to PDF by LibreOffice
    OCR_DATA = "ocr_data"
    LAYOUT_DATA = "layout_data"
    EXPORT = "export"


class OptimizationStatus(StrEnum):
    SUCCEEDED = "succeeded"
    NO_GAIN = "no_gain"  # output was not smaller; original retained for delivery
    FAILED_VERIFICATION = "failed_verification"
    FAILED = "failed"
    SKIPPED = "skipped"


class PageClassification(StrEnum):
    TEXT = "text"
    SCANNED = "scanned"
    MIXED = "mixed"
    BLANK = "blank"
    IMAGE = "image"  # standalone image resource
    UNUSABLE_TEXT = "unusable_text"  # text layer exists but is garbled


class ExtractionMethod(StrEnum):
    TEXT_LAYER = "text_layer"
    OCR = "ocr"
    DOCX = "docx"
    PPTX = "pptx"
    MANUAL = "manual"
    NONE = "none"


class SectionSource(StrEnum):
    PDF_OUTLINE = "pdf_outline"
    HEURISTIC = "heuristic"
    DOCUMENT_STYLES = "document_styles"
    AI = "ai"
    MANUAL = "manual"


class SectionKind(StrEnum):
    PART = "part"
    CHAPTER = "chapter"
    SECTION = "section"
    SUBSECTION = "subsection"
    TOPIC = "topic"


class ReviewStatus(StrEnum):
    DRAFT = "draft"
    GENERATED = "generated"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPORTED = "exported"
    SUPERSEDED = "superseded"


REVIEWABLE_STATUSES = (ReviewStatus.GENERATED, ReviewStatus.NEEDS_REVIEW)
APPROVED_STATUSES = (ReviewStatus.APPROVED, ReviewStatus.EXPORTED)


class ContentType(StrEnum):
    CHAPTER_SUMMARY = "chapter_summary"
    STUDY_NOTES = "study_notes"
    TOPIC_EXPLANATION = "topic_explanation"
    LEARNING_OBJECTIVES = "learning_objectives"
    REVISION_NOTES = "revision_notes"


class KnowledgeKind(StrEnum):
    DEFINITION = "definition"
    FORMULA = "formula"
    CONCEPT = "concept"
    LAW = "law"
    PRINCIPLE = "principle"
    KEY_TERM = "key_term"
    EXAMPLE = "example"
    MISCONCEPTION = "misconception"


class Difficulty(StrEnum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"


class QuestionType(StrEnum):
    CONCEPTUAL = "conceptual"
    RECALL = "recall"
    NUMERICAL = "numerical"
    APPLICATION = "application"
    ANALYTICAL = "analytical"
    ASSERTION_REASON = "assertion_reason"


class CognitiveLevel(StrEnum):
    REMEMBER = "remember"
    UNDERSTAND = "understand"
    APPLY = "apply"
    ANALYZE = "analyze"
    EVALUATE = "evaluate"
    CREATE = "create"


class GenerationTask(StrEnum):
    """Units of AI work selectable in the Content Studio."""

    CHAPTER_SUMMARY = "chapter_summary"
    STUDY_NOTES = "study_notes"
    TOPIC_EXPLANATION = "topic_explanation"
    LEARNING_OBJECTIVES = "learning_objectives"
    DEFINITIONS = "definitions"
    FORMULAS = "formulas"
    CONCEPTS = "concepts"
    REVISION_NOTES = "revision_notes"
    FLASHCARDS = "flashcards"
    MCQS = "mcqs"


class ExportStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class UploadStatus(StrEnum):
    PENDING = "pending"
    UPLOADING = "uploading"
    COMPLETED = "completed"
    DUPLICATE_PENDING = "duplicate_pending"
    SKIPPED = "skipped"
    LINKED = "linked"
    CANCELLED = "cancelled"
    FAILED = "failed"
    EXPIRED = "expired"


class DuplicateAction(StrEnum):
    ASK = "ask"
    SKIP = "skip"
    KEEP_BOTH = "keep_both"
    LINK = "link"
    REPLACE = "replace"
