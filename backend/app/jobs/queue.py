"""Database-backed job queue.

* Enqueue happens in the caller's transaction, so a resource and its processing job are
  created atomically (no lost jobs, no orphan jobs).
* Workers claim jobs with a single atomic UPDATE ... RETURNING (SQLite takes the write
  lock first via BEGIN IMMEDIATE; PostgreSQL uses FOR UPDATE SKIP LOCKED).
* A claimed job carries a lease. Workers renew it with heartbeats; if a worker dies the
  lease expires and the job returns to the queue, resuming after its completed stages.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.ids import new_id
from app.core.timeutil import utcnow
from app.db.enums import JobStatus, StageStatus
from app.db.models import Job, JobStage
from app.db.session import get_engine, session_scope

RETRY_BASE_SECONDS = 20
RETRY_MAX_SECONDS = 15 * 60


@dataclass(frozen=True)
class StageSpec:
    name: str
    label: str
    critical: bool = True


def enqueue(
    db: Session,
    kind: str,
    *,
    stages: list[StageSpec],
    title: str | None = None,
    resource_id: str | None = None,
    batch_id: str | None = None,
    payload: dict[str, Any] | None = None,
    priority: int = 100,
    max_attempts: int | None = None,
) -> Job:
    job = Job(
        id=new_id(),
        kind=kind,
        status=JobStatus.QUEUED,
        title=title,
        resource_id=resource_id,
        batch_id=batch_id,
        payload=payload or {},
        priority=priority,
        max_attempts=max_attempts or get_settings().job_max_attempts,
        run_after=utcnow(),
    )
    job.stages = [
        JobStage(name=spec.name, label=spec.label, position=i, critical=spec.critical)
        for i, spec in enumerate(stages)
    ]
    db.add(job)
    db.flush()
    return job


def claim_next(worker_id: str, *, kinds: list[str] | None = None) -> str | None:
    """Atomically claim the next runnable job. Returns its id or None."""
    settings = get_settings()
    now = utcnow()
    lease = now + timedelta(seconds=settings.job_lease_seconds)
    candidate = (
        select(Job.id)
        .where(
            Job.status == JobStatus.QUEUED, Job.run_after <= now, Job.cancel_requested.is_(False)
        )
        .order_by(Job.priority.asc(), Job.created_at.asc())
        .limit(1)
    )
    if kinds:
        candidate = candidate.where(Job.kind.in_(kinds))
    engine = get_engine()
    if engine.dialect.name == "postgresql":
        candidate = candidate.with_for_update(skip_locked=True)
    statement = (
        update(Job)
        .where(Job.id == candidate.scalar_subquery(), Job.status == JobStatus.QUEUED)
        .values(
            status=JobStatus.RUNNING,
            locked_by=worker_id,
            lease_expires_at=lease,
            heartbeat_at=now,
            attempts=Job.attempts + 1,
            updated_at=now,
        )
        .returning(Job.id)
        .execution_options(synchronize_session=False)
    )
    with engine.begin() as conn:
        row = conn.execute(statement).first()
    if row is None:
        return None
    with session_scope() as db:
        job = db.get(Job, row[0])
        if job is not None and job.started_at is None:
            job.started_at = now
    return str(row[0])


def heartbeat(job_id: str, worker_id: str) -> tuple[bool, bool]:
    """Renew the lease. Returns (still_owned, cancel_requested)."""
    settings = get_settings()
    now = utcnow()
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None or job.locked_by != worker_id or job.status != JobStatus.RUNNING:
            return False, False
        job.heartbeat_at = now
        job.lease_expires_at = now + timedelta(seconds=settings.job_lease_seconds)
        return True, bool(job.cancel_requested)


def requeue_expired(db: Session) -> list[str]:
    """Return jobs whose worker vanished to the queue (or fail them if out of attempts)."""
    now = utcnow()
    expired = db.scalars(
        select(Job).where(Job.status == JobStatus.RUNNING, Job.lease_expires_at < now)
    ).all()
    ids: list[str] = []
    for job in expired:
        for stage in job.stages:
            if stage.status == StageStatus.RUNNING:
                stage.status = StageStatus.PENDING
                stage.message = "Interrupted (worker stopped); will resume."
        job.locked_by = None
        job.lease_expires_at = None
        if job.cancel_requested:
            mark_cancelled(job)
        elif job.attempts >= job.max_attempts:
            job.status = JobStatus.FAILED
            job.error_type = "WorkerLost"
            job.error_message = "The worker processing this job stopped repeatedly."
            job.finished_at = now
        else:
            job.status = JobStatus.QUEUED
            job.run_after = now
            job.progress_message = "Requeued after worker interruption"
        ids.append(job.id)
    return ids


def backoff_seconds(attempt: int) -> int:
    delay = min(RETRY_MAX_SECONDS, RETRY_BASE_SECONDS * (2 ** max(0, attempt - 1)))
    return int(delay * random.uniform(0.8, 1.2))  # noqa: S311 - jitter, not crypto


def mark_cancelled(job: Job) -> None:
    now = utcnow()
    job.status = JobStatus.CANCELLED
    job.finished_at = now
    job.locked_by = None
    job.lease_expires_at = None
    job.progress_message = "Cancelled"
    for stage in job.stages:
        if stage.status in {StageStatus.PENDING, StageStatus.RUNNING}:
            stage.status = StageStatus.CANCELLED


def request_cancel(db: Session, job: Job) -> Job:
    if job.status == JobStatus.QUEUED:
        job.cancel_requested = True
        mark_cancelled(job)
    elif job.status == JobStatus.RUNNING:
        job.cancel_requested = True
        job.progress_message = "Cancellation requested"
    return job


def reset_for_retry(job: Job, *, mode: str) -> Job:
    """mode: 'failed' resumes from the first failed stage; 'full' reruns every stage."""
    restart_from: int | None = None
    for stage in job.stages:
        if mode == "full":
            restart_from = 0
            break
        if stage.status in {StageStatus.FAILED, StageStatus.CANCELLED}:
            restart_from = stage.position
            break
    if restart_from is None:
        restart_from = next(
            (s.position for s in job.stages if s.status != StageStatus.COMPLETED),
            0,
        )
    for stage in job.stages:
        if stage.position >= restart_from:
            stage.status = StageStatus.PENDING
            stage.progress = 0.0
            stage.message = None
            stage.error_message = None
            stage.started_at = None
            stage.finished_at = None
            stage.duration_ms = None
    job.status = JobStatus.QUEUED
    job.cancel_requested = False
    job.attempts = 0
    job.retry_count += 1
    job.error_type = job.error_message = job.error_details = None
    job.finished_at = None
    job.run_after = utcnow()
    job.progress = sum(
        1 for s in job.stages if s.status in {StageStatus.COMPLETED, StageStatus.SKIPPED}
    ) / max(1, len(job.stages))
    job.progress_message = "Queued for retry"
    return job


def active_job_for_resource(
    db: Session, resource_id: str, kinds: list[str] | None = None
) -> Job | None:
    query = select(Job).where(
        Job.resource_id == resource_id,
        or_(Job.status == JobStatus.QUEUED, Job.status == JobStatus.RUNNING),
    )
    if kinds:
        query = query.where(Job.kind.in_(kinds))
    return db.scalars(query.order_by(Job.created_at.desc()).limit(1)).first()
