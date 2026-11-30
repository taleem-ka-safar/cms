"""Integration contract: the resource payload a destination platform receives.

Versioned (`schema_version`) and independent of internal table layout, so the Taleem Ka
Safar student platform (or any LMS/CDN) can consume exports without coupling to this
database. The JSON Schema is published at GET /api/integration/payload-schema.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

SCHEMA_VERSION = "1.0"


class FileRef(BaseModel):
    role: Literal["original", "optimized", "variant", "preview_pdf"]
    path: str = Field(description="Path inside the export package")
    mime_type: str
    size_bytes: int
    sha256: str | None = None
    width: int | None = None
    height: int | None = None


class Taxonomy(BaseModel):
    class_name: str | None = None
    subject: str | None = None
    chapter: str | None = None
    chapter_number: str | None = None
    topics: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    resource_type: str | None = None


class SourceRef(BaseModel):
    pages: list[int] = Field(default_factory=list)
    quote: str | None = None
    section: str | None = None
    grounding: str | None = None


class Provenance(BaseModel):
    origin: Literal["ai", "manual"] = "ai"
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    generated_at: str | None = None


class SectionPayload(BaseModel):
    id: str
    title: str
    kind: str
    level: int
    start_page: int
    end_page: int
    parent_id: str | None = None


class LearningContentPayload(BaseModel):
    id: str
    type: str
    title: str
    markdown: str
    structured: dict[str, object] = Field(default_factory=dict)
    section_id: str | None = None
    review_status: str
    source: SourceRef
    provenance: Provenance


class KnowledgePayload(BaseModel):
    id: str
    kind: str
    term: str
    content: str
    data: dict[str, object] = Field(default_factory=dict)
    section_id: str | None = None
    review_status: str
    source: SourceRef
    provenance: Provenance


class MCQPayload(BaseModel):
    id: str
    question: str
    options: list[str]
    correct_answer: str = Field(description="Letter, e.g. 'B'")
    correct_index: int
    explanation: str
    difficulty: str
    question_type: str
    cognitive_level: str | None = None
    subject: str | None = None
    chapter: str | None = None
    topic: str | None = None
    subtopic: str | None = None
    language: str = "en"
    section_id: str | None = None
    review_status: str
    source: SourceRef
    provenance: Provenance


class FlashcardPayload(BaseModel):
    id: str
    front: str
    back: str
    topic: str | None = None
    difficulty: str
    section_id: str | None = None
    review_status: str
    source: SourceRef
    provenance: Provenance


class ResourcePayloadV1(BaseModel):
    schema_version: str = SCHEMA_VERSION
    resource_id: str
    title: str
    description: str | None = None
    language: str | None = None
    page_count: int | None = None
    file_kind: str
    taxonomy: Taxonomy
    files: list[FileRef] = Field(default_factory=list)
    text_path: str | None = Field(
        default=None, description="Path of per-page text JSON in the package"
    )
    sections: list[SectionPayload] = Field(default_factory=list)
    learning_content: list[LearningContentPayload] = Field(default_factory=list)
    knowledge: list[KnowledgePayload] = Field(default_factory=list)
    mcqs: list[MCQPayload] = Field(default_factory=list)
    flashcards: list[FlashcardPayload] = Field(default_factory=list)
    attribution: list[str] = Field(default_factory=list)
    review_filter: str = Field(description="Which review statuses were included")
    exported_at: str
