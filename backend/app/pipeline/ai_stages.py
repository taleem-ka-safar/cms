"""AI job stages: document analysis and content generation."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import object_session

from app.ai.generation import (
    GENERATORS,
    TASK_LABELS,
    MCQConfig,
    Replacement,
    Target,
    analyze_document,
    build_context,
    gen_flashcards,
    gen_mcqs,
    usage_sink,
)
from app.ai.registry import get_ai_client
from app.core.errors import PermanentError, RetryableError
from app.core.ids import new_id
from app.db.enums import AiStatus, ContentType, GenerationTask, JobStatus, StageStatus
from app.db.models import (
    MCQ,
    DocumentAnalysis,
    Flashcard,
    GeneratedContent,
    Job,
    KnowledgeItem,
    Resource,
)
from app.pipeline.context import StageContext, StageResult
from app.pipeline.runner import JobHandler
from app.services import activity
from app.services.settings_store import ai_settings
from app.services.taxonomy_match import match_suggestions

AI_DISABLED = (
    "AI is not configured (set AI_PROVIDER, AI_MODEL and AI_API_KEY). Nothing was generated."
)

CONTENT_TYPES: dict[str, str] = {
    GenerationTask.CHAPTER_SUMMARY: ContentType.CHAPTER_SUMMARY,
    GenerationTask.STUDY_NOTES: ContentType.STUDY_NOTES,
    GenerationTask.TOPIC_EXPLANATION: ContentType.TOPIC_EXPLANATION,
    GenerationTask.LEARNING_OBJECTIVES: ContentType.LEARNING_OBJECTIVES,
    GenerationTask.REVISION_NOTES: ContentType.REVISION_NOTES,
}
KNOWLEDGE_KINDS: dict[str, list[str]] = {
    GenerationTask.DEFINITIONS: ["definition"],
    GenerationTask.FORMULAS: ["formula"],
    GenerationTask.CONCEPTS: [
        "concept",
        "law",
        "principle",
        "key_term",
        "example",
        "misconception",
    ],
}


# ---------------------------------------------------------------- analysis


def stage_ai_analysis(ctx: StageContext) -> StageResult:
    client = get_ai_client(usage_sink(ctx.resource_id, ctx.job_id))
    if client is None:
        return StageResult.skipped(AI_DISABLED)
    with ctx.db() as db:
        settings = ai_settings(db)
        res = db.get(Resource, ctx.rid)
        if res is not None:
            res.ai_status = AiStatus.RUNNING
    ctx.progress(0.1, "Analysing document with AI", force=True)
    try:
        output = analyze_document(client, ctx.rid, settings, ctx.job_id)
    except Exception:
        with ctx.db() as db:
            res = db.get(Resource, ctx.rid)
            if res is not None:
                res.ai_status = AiStatus.FAILED
        raise
    result = output["result"]
    with ctx.db() as db:
        db.execute(
            update(DocumentAnalysis)
            .where(DocumentAnalysis.resource_id == ctx.rid)
            .values(is_current=False)
        )
        db.add(
            DocumentAnalysis(
                id=new_id(),
                resource_id=ctx.rid,
                job_id=ctx.job_id,
                result=result,
                provider=output["provider"],
                model=output["model"],
                prompt_version=output["prompt_version"],
                source_pages=output["source_pages"],
                is_current=True,
            )
        )
        res = db.get(Resource, ctx.rid)
        assert res is not None
        raw: dict[str, Any] = {}
        if result.get("subject"):
            raw["subject"] = {
                "value": result["subject"],
                "confidence": result.get("subject_confidence", 0),
                "evidence": [],
            }
        if result.get("class_level"):
            raw["class"] = {
                "value": result["class_level"],
                "confidence": result.get("class_confidence", 0),
                "evidence": [],
            }
        suggestions = dict(res.suggestions or {})
        ai_part = match_suggestions(db, raw)
        if result.get("title"):
            ai_part["title"] = {"value": result["title"]}
        if result.get("chapter"):
            ai_part["chapter"] = {
                "value": result["chapter"],
                "number": result.get("chapter_number"),
            }
        suggestions["ai"] = ai_part
        res.suggestions = suggestions
        res.ai_status = AiStatus.COMPLETED
        activity.record(
            db, "resource.analyzed", f"AI analysis completed for {res.title}", resource_id=res.id
        )
    return StageResult(
        message=f"Analysis complete: subject {result.get('subject') or 'unknown'}, "
        f"{len(result.get('topics') or [])} topics, {len(result.get('definitions') or [])} definitions",
        details={"model": output["model"]},
    )


def _analysis_on_finish(job: Job, status: str) -> None:
    db = object_session(job)
    if db is None or not job.resource_id:
        return
    res = db.get(Resource, job.resource_id)
    if (
        res is not None
        and status in {JobStatus.FAILED, JobStatus.CANCELLED}
        and res.ai_status == AiStatus.RUNNING
    ):
        res.ai_status = AiStatus.FAILED if status == JobStatus.FAILED else AiStatus.NOT_STARTED


ANALYSIS_HANDLER = JobHandler(stages={"analyze": stage_ai_analysis}, on_finish=_analysis_on_finish)


# -------------------------------------------------------------- generation


def _already_done(ctx: StageContext, task: str, target: Target) -> bool:
    with ctx.db() as db:
        if task in CONTENT_TYPES:
            query = (
                select(func.count())
                .select_from(GeneratedContent)
                .where(
                    GeneratedContent.generation_job_id == ctx.job_id,
                    GeneratedContent.content_type == CONTENT_TYPES[task],
                )
            )
            query = query.where(
                GeneratedContent.section_id.is_(None)
                if target.section_id is None
                else GeneratedContent.section_id == target.section_id
            )
            return bool(db.scalar(query))
        if task in KNOWLEDGE_KINDS:
            query = (
                select(func.count())
                .select_from(KnowledgeItem)
                .where(
                    KnowledgeItem.generation_job_id == ctx.job_id,
                    KnowledgeItem.kind.in_(KNOWLEDGE_KINDS[task]),
                )
            )
            query = query.where(
                KnowledgeItem.section_id.is_(None)
                if target.section_id is None
                else KnowledgeItem.section_id == target.section_id
            )
            return bool(db.scalar(query))
    return False


def _remaining_mcqs(ctx: StageContext, target: Target, config: MCQConfig) -> MCQConfig:
    with ctx.db() as db:
        query = select(MCQ.difficulty).where(MCQ.generation_job_id == ctx.job_id)
        query = query.where(
            MCQ.section_id.is_(None)
            if target.section_id is None
            else MCQ.section_id == target.section_id
        )
        made = Counter(db.scalars(query))
    remaining = {k: max(0, v - made.get(k, 0)) for k, v in config.difficulty_counts.items()}
    return MCQConfig(**{**config.__dict__, "difficulty_counts": remaining})


def _remaining_flashcards(ctx: StageContext, target: Target, count: int) -> int:
    with ctx.db() as db:
        query = (
            select(func.count())
            .select_from(Flashcard)
            .where(Flashcard.generation_job_id == ctx.job_id)
        )
        query = query.where(
            Flashcard.section_id.is_(None)
            if target.section_id is None
            else Flashcard.section_id == target.section_id
        )
        return max(0, count - int(db.scalar(query) or 0))


def _progress_reporter(ctx: StageContext, base: float, label: str) -> Callable[[str], None]:
    def report(message: str) -> None:
        ctx.progress(base, f"{label}: {message}")

    return report


def make_generation_stage(task: str) -> Callable[[StageContext], StageResult]:
    label = TASK_LABELS.get(task, task)

    def stage(ctx: StageContext) -> StageResult:
        client = get_ai_client(usage_sink(ctx.resource_id, ctx.job_id))
        if client is None:
            raise PermanentError(AI_DISABLED)
        with ctx.db() as db:
            settings = ai_settings(db)
        targets = [Target.from_payload(t) for t in ctx.payload.get("targets") or []]
        if not targets:
            raise PermanentError("No sections or page ranges were selected.")
        regenerate = ctx.payload.get("regenerate")
        replacement = (
            Replacement(regenerate["entity_type"], regenerate["entity_id"]) if regenerate else None
        )
        language = ctx.payload.get("language")
        saved = 0
        failures: list[str] = []
        skipped = 0
        for index, target in enumerate(targets):
            base = index / len(targets)
            ctx.progress(base, f"{label}: {target.title}", force=True)
            if replacement is None and _already_done(ctx, task, target):
                skipped += 1
                continue
            with ctx.db() as db:
                try:
                    gctx = build_context(
                        db, client, ctx.rid, target, settings, job_id=ctx.job_id, language=language
                    )
                except PermanentError as exc:
                    failures.append(exc.message)
                    continue
            gctx.progress = _progress_reporter(ctx, base, label)
            try:
                if task == GenerationTask.MCQS:
                    config = MCQConfig.from_payload(ctx.payload.get("mcq") or {}, settings)
                    if replacement is None:
                        config = _remaining_mcqs(ctx, target, config)
                    saved += gen_mcqs(gctx, config, replacement)
                elif task == GenerationTask.FLASHCARDS:
                    count = int((ctx.payload.get("flashcards") or {}).get("count") or 12)
                    if replacement is None:
                        count = _remaining_flashcards(ctx, target, count)
                    saved += gen_flashcards(gctx, count, replacement) if count else 0
                else:
                    saved += GENERATORS[task](gctx, replacement)
            except RetryableError:
                raise
            except PermanentError as exc:
                failures.append(f"{target.title}: {exc.message}")
        if failures and not saved and not skipped:
            raise PermanentError("; ".join(failures)[:2000])
        message = f"{label}: created {saved} item(s) for {len(targets)} target(s)"
        if failures:
            message += f"; {len(failures)} failed"
        return StageResult(
            message=message,
            details={"created": saved, "failures": failures[:20]},
            warnings=len(failures),
        )

    return stage


def _generation_on_finish(job: Job, status: str) -> None:
    db = object_session(job)
    if db is None:
        return
    if (
        status == JobStatus.COMPLETED
        and job.stages
        and all(s.status == StageStatus.FAILED for s in job.stages)
    ):
        job.status = JobStatus.FAILED
        job.error_message = job.stages[-1].error_message or "All generation tasks failed."
    if job.resource_id:
        res = db.get(Resource, job.resource_id)
        title = res.title if res else job.resource_id
        activity.record(
            db,
            "content.generated" if job.status == JobStatus.COMPLETED else "job.failed",
            f"Content generation {'finished' if job.status == JobStatus.COMPLETED else 'failed'} for {title}",
            resource_id=job.resource_id,
            entity_type="job",
            entity_id=job.id,
        )


GENERATION_HANDLER = JobHandler(
    stages={f"gen_{task.value}": make_generation_stage(task.value) for task in GenerationTask},
    on_finish=_generation_on_finish,
)


def touch_resource_on_finish(job: Job, status: str) -> None:
    db = object_session(job)
    if db is None or not job.resource_id:
        return
    res = db.get(Resource, job.resource_id)
    if res is not None and status == JobStatus.COMPLETED:
        activity.record(
            db, "resource.reprocessed", f"OCR re-run finished for {res.title}", resource_id=res.id
        )
