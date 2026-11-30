"""JSON shapes returned by the API (mirrored by frontend/src/lib/api/types.ts)."""

from __future__ import annotations

from typing import Any

from app.core.timeutil import isoformat
from app.db.models import (
    MCQ,
    ActivityEvent,
    Batch,
    Chapter,
    ClassLevel,
    DocumentPage,
    DocumentSection,
    EducationLevel,
    Export,
    Flashcard,
    GeneratedContent,
    Job,
    KnowledgeItem,
    OptimizationRun,
    PageExtraction,
    Resource,
    ResourceType,
    StoredFile,
    Subject,
    Tag,
    Topic,
    UploadSession,
)


def ref(obj: Any, label: str = "name") -> dict[str, Any] | None:
    if obj is None:
        return None
    return {"id": obj.id, "name": getattr(obj, label)}


def file_dict(f: StoredFile | None) -> dict[str, Any] | None:
    if f is None:
        return None
    return {
        "id": f.id,
        "role": f.role,
        "mime_type": f.mime_type,
        "size_bytes": f.size_bytes,
        "sha256": f.sha256,
        "width": f.width,
        "height": f.height,
        "page_number": f.page_number,
        "variant": f.variant,
        "profile": f.profile,
        "version": f.version,
        "is_current": f.is_current,
        "download_name": f.download_name,
        "created_at": isoformat(f.created_at),
        "url": f"/api/files/{f.id}/content",
    }


def resource_summary(r: Resource, *, optimized_size: int | None = None) -> dict[str, Any]:
    return {
        "id": r.id,
        "title": r.title,
        "original_filename": r.original_filename,
        "relative_path": r.relative_path,
        "file_kind": r.file_kind,
        "mime_type": r.mime_type,
        "size_bytes": r.size_bytes,
        "optimized_size_bytes": optimized_size,
        "page_count": r.page_count,
        "language": r.language,
        "word_count": r.word_count,
        "processing_status": r.processing_status,
        "text_status": r.text_status,
        "ocr_status": r.ocr_status,
        "ai_status": r.ai_status,
        "is_archived": r.is_archived,
        "class_level": ref(r.class_level),
        "subject": ref(r.subject),
        "chapter": ref(r.chapter, "title"),
        "resource_type": ref(r.resource_type),
        "tags": [{"id": t.id, "name": t.name, "color": t.color} for t in r.tags],
        "topics": [{"id": t.id, "name": t.title} for t in r.topics],
        "batch": ref(r.batch),
        "thumbnail_url": f"/api/files/{r.thumbnail_file_id}/content"
        if r.thumbnail_file_id
        else None,
        "has_optimized": r.optimized_file_id is not None,
        "created_at": isoformat(r.created_at),
        "updated_at": isoformat(r.updated_at),
        "processed_at": isoformat(r.processed_at),
        "last_error": r.last_error,
    }


def optimization_dict(run: OptimizationRun) -> dict[str, Any]:
    saved = run.saved_bytes
    return {
        "id": run.id,
        "kind": run.kind,
        "profile": run.profile,
        "status": run.status,
        "original_size": run.original_size,
        "output_size": run.output_size,
        "saved_bytes": saved,
        "saved_percent": round(saved / run.original_size * 100, 1)
        if run.original_size and run.output_size
        else 0.0,
        "duration_ms": run.duration_ms,
        "message": run.message,
        "settings": run.settings,
        "verification": run.verification,
        "stats": run.stats,
        "output_file_id": run.output_file_id,
        "created_at": isoformat(run.created_at),
    }


def page_summary(p: DocumentPage) -> dict[str, Any]:
    return {
        "id": p.id,
        "page_number": p.page_number,
        "label": p.page_label,
        "unit": p.unit,
        "classification": p.classification,
        "extraction_method": p.extraction_method,
        "has_text_layer": p.has_text_layer,
        "needs_ocr": p.needs_ocr,
        "ocr_status": p.ocr_status,
        "ocr_confidence": p.ocr_confidence,
        "word_count": p.word_count,
        "language": p.language,
        "flags": p.flags,
        "corrected": p.corrected_text is not None,
        "width": p.width,
        "height": p.height,
    }


def extraction_dict(e: PageExtraction) -> dict[str, Any]:
    return {
        "id": e.id,
        "method": e.method,
        "engine": e.engine,
        "engine_version": e.engine_version,
        "settings": e.settings,
        "confidence": e.confidence,
        "word_count": e.word_count,
        "low_confidence_words": e.low_confidence_words,
        "duration_ms": e.duration_ms,
        "is_selected": e.is_selected,
        "has_word_data": e.data_file_id is not None,
        "notes": e.notes,
        "created_at": isoformat(e.created_at),
        "text": e.text,
    }


def page_detail(p: DocumentPage, extractions: list[PageExtraction]) -> dict[str, Any]:
    return {
        **page_summary(p),
        "raw_text": p.raw_text,
        "cleaned_text": p.cleaned_text,
        "corrected_text": p.corrected_text,
        "corrected_at": isoformat(p.corrected_at),
        "best_text": p.best_text,
        "cleaning_report": p.cleaning_report,
        "tables": [
            b.get("markdown")
            for b in (p.blocks or [])
            if isinstance(b, dict) and b.get("type") == "table"
        ],
        "text_layer_quality": p.text_layer_quality,
        "image_coverage": p.image_coverage,
        "extractions": [extraction_dict(e) for e in extractions],
    }


def section_dict(s: DocumentSection, counts: dict[str, int] | None = None) -> dict[str, Any]:
    return {
        "id": s.id,
        "parent_id": s.parent_id,
        "kind": s.kind,
        "title": s.title,
        "number": s.number,
        "level": s.level,
        "position": s.position,
        "start_page": s.start_page,
        "end_page": s.end_page,
        "source": s.source,
        "confidence": s.confidence,
        "taxonomy_chapter_id": s.taxonomy_chapter_id,
        "taxonomy_topic_id": s.taxonomy_topic_id,
        "counts": counts or {},
    }


def stage_dict(s: Any) -> dict[str, Any]:
    return {
        "id": s.id,
        "name": s.name,
        "label": s.label,
        "position": s.position,
        "status": s.status,
        "progress": s.progress,
        "message": s.message,
        "critical": s.critical,
        "attempts": s.attempts,
        "error_message": s.error_message,
        "details": s.details,
        "started_at": isoformat(s.started_at),
        "finished_at": isoformat(s.finished_at),
        "duration_ms": s.duration_ms,
    }


def job_dict(
    j: Job,
    *,
    resource: Resource | None = None,
    include_stages: bool = True,
    include_details: bool = False,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": j.id,
        "kind": j.kind,
        "status": j.status,
        "title": j.title,
        "resource_id": j.resource_id,
        "resource": {"id": resource.id, "title": resource.title, "file_kind": resource.file_kind}
        if resource
        else None,
        "batch_id": j.batch_id,
        "current_stage": j.current_stage,
        "progress": j.progress,
        "progress_message": j.progress_message,
        "attempts": j.attempts,
        "max_attempts": j.max_attempts,
        "retry_count": j.retry_count,
        "warnings_count": j.warnings_count,
        "error_type": j.error_type,
        "error_message": j.error_message,
        "cancel_requested": j.cancel_requested,
        "created_at": isoformat(j.created_at),
        "started_at": isoformat(j.started_at),
        "finished_at": isoformat(j.finished_at),
        "run_after": isoformat(j.run_after),
        "duration_ms": j.duration_ms,
        "payload": {
            k: v
            for k, v in (j.payload or {}).items()
            if k in {"profile", "tasks", "pages", "reason"}
        },
    }
    if include_stages:
        data["stages"] = [stage_dict(s) for s in j.stages]
    if include_details:
        data["error_details"] = j.error_details
        data["result"] = j.result
    return data


def batch_dict(b: Batch, stats: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": b.id,
        "name": b.name,
        "source": b.source,
        "expected_files": b.expected_files,
        "options": b.options,
        "created_at": isoformat(b.created_at),
        "stats": stats or {},
    }


def upload_dict(u: UploadSession) -> dict[str, Any]:
    return {
        "id": u.id,
        "batch_id": u.batch_id,
        "filename": u.filename,
        "relative_path": u.relative_path,
        "size_bytes": u.size_bytes,
        "chunk_size": u.chunk_size,
        "total_chunks": u.total_chunks,
        "received_chunks": sorted(u.received_chunks or []),
        "bytes_received": u.bytes_received,
        "status": u.status,
        "resource_id": u.resource_id,
        "duplicate_of_id": u.duplicate_of_id,
        "duplicate_kind": u.duplicate_kind,
        "error_code": u.error_code,
        "error_message": u.error_message,
        "expires_at": isoformat(u.expires_at),
    }


def level_dict(level: EducationLevel) -> dict[str, Any]:
    return {
        "id": level.id,
        "name": level.name,
        "slug": level.slug,
        "description": level.description,
        "sort_order": level.sort_order,
    }


def class_dict(c: ClassLevel) -> dict[str, Any]:
    return {
        "id": c.id,
        "name": c.name,
        "slug": c.slug,
        "grade_number": c.grade_number,
        "description": c.description,
        "sort_order": c.sort_order,
        "is_active": c.is_active,
        "education_level_id": c.education_level_id,
        "education_level": ref(c.education_level),
    }


def subject_dict(s: Subject) -> dict[str, Any]:
    return {
        "id": s.id,
        "name": s.name,
        "slug": s.slug,
        "code": s.code,
        "description": s.description,
        "sort_order": s.sort_order,
        "is_active": s.is_active,
    }


def chapter_dict(c: Chapter, *, topic_count: int | None = None) -> dict[str, Any]:
    return {
        "id": c.id,
        "class_id": c.class_id,
        "subject_id": c.subject_id,
        "class_level": ref(c.class_level),
        "subject": ref(c.subject),
        "number": c.number,
        "title": c.title,
        "slug": c.slug,
        "description": c.description,
        "sort_order": c.sort_order,
        "topic_count": topic_count,
    }


def topic_dict(t: Topic) -> dict[str, Any]:
    return {
        "id": t.id,
        "chapter_id": t.chapter_id,
        "parent_id": t.parent_id,
        "title": t.title,
        "slug": t.slug,
        "description": t.description,
        "sort_order": t.sort_order,
    }


def resource_type_dict(t: ResourceType) -> dict[str, Any]:
    return {
        "id": t.id,
        "name": t.name,
        "slug": t.slug,
        "description": t.description,
        "sort_order": t.sort_order,
    }


def tag_dict(t: Tag) -> dict[str, Any]:
    return {"id": t.id, "name": t.name, "slug": t.slug, "color": t.color}


def _review_fields(item: Any) -> dict[str, Any]:
    return {
        "status": item.status,
        "flagged": item.flagged,
        "flag_reason": item.flag_reason,
        "review_note": item.review_note,
        "reviewed_at": isoformat(item.reviewed_at),
        "edited": item.edited,
        "version": item.version,
        "parent_id": item.parent_id,
        "superseded_by_id": item.superseded_by_id,
        "quality": item.quality,
        "resource_id": item.resource_id,
        "section_id": item.section_id,
        "generation_job_id": item.generation_job_id,
        "source_pages": list(item.source_pages or []),
        "source_quote": item.source_quote,
        "grounding": item.grounding,
        "provider": item.provider,
        "model": item.model,
        "prompt_version": item.prompt_version,
        "origin": item.origin,
        "created_at": isoformat(item.created_at),
        "updated_at": isoformat(item.updated_at),
    }


def mcq_api(m: MCQ) -> dict[str, Any]:
    return {
        "id": m.id,
        "entity_type": "mcq",
        "question": m.question,
        "options": list(m.options),
        "correct_index": m.correct_index,
        "explanation": m.explanation,
        "difficulty": m.difficulty,
        "question_type": m.question_type,
        "cognitive_level": m.cognitive_level,
        "subject_name": m.subject_name,
        "chapter_name": m.chapter_name,
        "topic_name": m.topic_name,
        "subtopic_name": m.subtopic_name,
        "language": m.language,
        "solution": m.solution,
        "quality_score": m.quality_score,
        **_review_fields(m),
    }


def flashcard_api(c: Flashcard) -> dict[str, Any]:
    return {
        "id": c.id,
        "entity_type": "flashcard",
        "front": c.front,
        "back": c.back,
        "topic_name": c.topic_name,
        "difficulty": c.difficulty,
        "language": c.language,
        **_review_fields(c),
    }


def content_api(g: GeneratedContent) -> dict[str, Any]:
    return {
        "id": g.id,
        "entity_type": "content",
        "content_type": g.content_type,
        "title": g.title,
        "body": g.body,
        "body_markdown": g.body_markdown,
        "language": g.language,
        **_review_fields(g),
    }


def knowledge_api(k: KnowledgeItem) -> dict[str, Any]:
    return {
        "id": k.id,
        "entity_type": "knowledge",
        "kind": k.kind,
        "term": k.term,
        "content": k.content,
        "data": k.data,
        "subject_name": k.subject_name,
        "topic_name": k.topic_name,
        "language": k.language,
        **_review_fields(k),
    }


def export_dict(e: Export) -> dict[str, Any]:
    return {
        "id": e.id,
        "name": e.name,
        "scope": e.scope,
        "scope_ref": e.scope_ref,
        "options": e.options,
        "destination": e.destination,
        "status": e.status,
        "job_id": e.job_id,
        "file_id": e.file_id,
        "download_url": f"/api/exports/{e.id}/download" if e.file_id else None,
        "size_bytes": e.size_bytes,
        "item_counts": e.item_counts,
        "error_message": e.error_message,
        "created_at": isoformat(e.created_at),
        "completed_at": isoformat(e.completed_at),
    }


def activity_dict(a: ActivityEvent) -> dict[str, Any]:
    return {
        "id": a.id,
        "event_type": a.event_type,
        "message": a.message,
        "resource_id": a.resource_id,
        "entity_type": a.entity_type,
        "entity_id": a.entity_id,
        "data": a.data,
        "created_at": isoformat(a.created_at),
    }
