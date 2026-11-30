"""Generic job runner: executes a job's persisted stages in order.

Failure policy
* RetryableError (timeouts, rate limits, locked database): the job is requeued with
  exponential backoff and resumes at the failed stage, up to `max_attempts`.
* Any other error in a critical stage fails the job (stack trace kept in error_details).
* A failing non-critical stage (optimization, previews, indexing, AI) is recorded as
  failed and the job continues; the job completes with warnings.
* Cancellation is cooperative: stages call `ctx.check_cancelled()` between units of work.
"""

from __future__ import annotations

import logging
import shutil
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.core.errors import JobCancelled, RetryableError
from app.core.timeutil import utcnow
from app.db.enums import JobStatus, StageStatus
from app.db.models import Job, JobStage
from app.db.session import session_scope
from app.jobs.queue import backoff_seconds, mark_cancelled
from app.pipeline.context import StageContext, StageResult

logger = logging.getLogger(__name__)

StageFn = Callable[[StageContext], StageResult]


@dataclass
class JobHandler:
    stages: dict[str, StageFn]
    on_start: Callable[[Job], None] | None = None
    on_finish: Callable[[Job, str], None] | None = None  # (job, final status)
    extra: dict[str, Any] = field(default_factory=dict)


HANDLERS: dict[str, JobHandler] = {}


def register(kind: str, handler: JobHandler) -> None:
    HANDLERS[kind] = handler


def _ms(start: Any, end: Any) -> int | None:
    if start is None or end is None:
        return None
    return int((end - start).total_seconds() * 1000)


def _finish_job(job_id: str, status: str, handler: JobHandler, **fields: Any) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        now = utcnow()
        if status == JobStatus.CANCELLED:
            mark_cancelled(job)
        else:
            job.status = status
            job.finished_at = now
            job.locked_by = None
            job.lease_expires_at = None
        for key, value in fields.items():
            setattr(job, key, value)
        job.duration_ms = _ms(job.started_at, now)
        if status == JobStatus.COMPLETED:
            job.progress = 1.0
            job.progress_message = (
                "Completed" if not job.warnings_count else "Completed with warnings"
            )
        if handler.on_finish is not None:
            try:
                handler.on_finish(job, status)
            except Exception:
                logger.exception("on_finish hook failed for job %s", job_id)


def run_job(job_id: str, worker_id: str, cancel_event: threading.Event) -> str:
    """Run (or resume) a claimed job. Returns the final or intermediate job status."""
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None:
            return "missing"
        handler = HANDLERS.get(job.kind)
        stage_rows = [(s.id, s.name, s.status, s.critical) for s in job.stages]
        resource_id, payload, kind = job.resource_id, dict(job.payload or {}), job.kind
        if handler is None:
            job.status = JobStatus.FAILED
            job.error_message = f"No handler registered for job kind '{kind}'."
            job.finished_at = utcnow()
            return JobStatus.FAILED
        if handler.on_start is not None:
            handler.on_start(job)

    work_dir = get_settings().tmp_dir / "jobs" / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    total = len(stage_rows)
    try:
        for index, (stage_id, name, status, critical) in enumerate(stage_rows):
            if status in {StageStatus.COMPLETED, StageStatus.SKIPPED}:
                continue
            if cancel_event.is_set():
                raise JobCancelled()
            fn = handler.stages.get(name)
            with session_scope() as db:
                stage = db.get(JobStage, stage_id)
                job = db.get(Job, job_id)
                assert stage is not None and job is not None
                stage.status = StageStatus.RUNNING
                stage.started_at = utcnow()
                stage.attempts += 1
                stage.error_message = None
                job.current_stage = name
                job.progress = round(index / max(1, total), 4)
                job.progress_message = stage.label
            ctx = StageContext(
                job_id=job_id,
                stage_id=stage_id,
                stage_name=name,
                stage_index=index,
                stage_total=total,
                resource_id=resource_id,
                payload=payload,
                work_dir=work_dir,
                cancel_event=cancel_event,
            )
            try:
                if fn is None:
                    result = StageResult.skipped(
                        f"Stage '{name}' is not available in this version."
                    )
                else:
                    result = fn(ctx)
            except JobCancelled:
                raise
            except (RetryableError, OperationalError) as exc:
                message = getattr(exc, "message", None) or str(exc)
                with session_scope() as db:
                    job = db.get(Job, job_id)
                    stage = db.get(JobStage, stage_id)
                    assert job is not None and stage is not None
                    if job.attempts < job.max_attempts:
                        delay = backoff_seconds(job.attempts)
                        stage.status = StageStatus.PENDING
                        stage.message = f"Temporary failure, retrying in {delay}s: {message}"[:1000]
                        stage.error_message = message
                        job.status = JobStatus.QUEUED
                        job.run_after = utcnow() + timedelta(seconds=delay)
                        job.locked_by = None
                        job.lease_expires_at = None
                        job.progress_message = f"Retrying in {delay}s"
                        logger.warning(
                            "job %s stage %s retryable failure: %s", job_id, name, message
                        )
                        return JobStatus.QUEUED
                _fail_stage(stage_id, message)
                if critical:
                    _finish_job(
                        job_id, JobStatus.FAILED, handler, error_type=type(exc).__name__,
                        error_message=message, error_details=traceback.format_exc()[-8000:],
                    )  # fmt: skip
                    return JobStatus.FAILED
                _add_warning(job_id)
                continue
            except Exception as exc:
                message = getattr(exc, "message", None) or str(exc) or type(exc).__name__
                logger.exception("job %s stage %s failed", job_id, name)
                _fail_stage(stage_id, message)
                if critical:
                    _finish_job(
                        job_id, JobStatus.FAILED, handler, error_type=type(exc).__name__,
                        error_message=message, error_details=traceback.format_exc()[-8000:],
                    )  # fmt: skip
                    return JobStatus.FAILED
                _add_warning(job_id)
                continue

            with session_scope() as db:
                stage = db.get(JobStage, stage_id)
                job = db.get(Job, job_id)
                assert stage is not None and job is not None
                now = utcnow()
                stage.status = (
                    StageStatus.SKIPPED if result.status == "skipped" else StageStatus.COMPLETED
                )
                stage.progress = 1.0
                stage.message = (result.message or "")[:1000] or None
                stage.details = result.details
                stage.finished_at = now
                stage.duration_ms = _ms(stage.started_at, now)
                job.progress = round((index + 1) / max(1, total), 4)
                job.warnings_count += result.warnings
        _finish_job(job_id, JobStatus.COMPLETED, handler)
        return JobStatus.COMPLETED
    except JobCancelled:
        _finish_job(job_id, JobStatus.CANCELLED, handler)
        return JobStatus.CANCELLED
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _fail_stage(stage_id: str, message: str) -> None:
    with session_scope() as db:
        stage = db.get(JobStage, stage_id)
        if stage is None:
            return
        now = utcnow()
        stage.status = StageStatus.FAILED
        stage.error_message = message[:4000]
        stage.message = message[:1000]
        stage.finished_at = now
        stage.duration_ms = _ms(stage.started_at, now)


def _add_warning(job_id: str) -> None:
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is not None:
            job.warnings_count += 1
