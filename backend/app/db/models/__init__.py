"""Import every model so Alembic autogenerate and metadata.create_all see all tables."""

from app.db.models.content import (
    MCQ,
    ContentRevision,
    Flashcard,
    GeneratedContent,
    KnowledgeItem,
)
from app.db.models.documents import (
    DocumentAnalysis,
    DocumentPage,
    DocumentSection,
    OptimizationRun,
    PageExtraction,
)
from app.db.models.jobs import Job, JobStage, WorkerHeartbeat
from app.db.models.resources import (
    Batch,
    Resource,
    StoredFile,
    UploadSession,
    resource_tags,
    resource_topics,
)
from app.db.models.system import ActivityEvent, AIUsage, AppSetting, Export
from app.db.models.taxonomy import (
    Chapter,
    ClassLevel,
    EducationLevel,
    ResourceType,
    Subject,
    Tag,
    Topic,
)

__all__ = [
    "MCQ",
    "AIUsage",
    "ActivityEvent",
    "AppSetting",
    "Batch",
    "Chapter",
    "ClassLevel",
    "ContentRevision",
    "DocumentAnalysis",
    "DocumentPage",
    "DocumentSection",
    "EducationLevel",
    "Export",
    "Flashcard",
    "GeneratedContent",
    "Job",
    "JobStage",
    "KnowledgeItem",
    "OptimizationRun",
    "PageExtraction",
    "Resource",
    "ResourceType",
    "StoredFile",
    "Subject",
    "Tag",
    "Topic",
    "UploadSession",
    "WorkerHeartbeat",
    "resource_tags",
    "resource_topics",
]
