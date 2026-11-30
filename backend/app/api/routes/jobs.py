from __future__ import annotations

from datetime import timedelta
from typing import Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.deps import DB
from app.api.serializers import job_dict
from app.core.errors import ConflictError, NotFoundError
from app.core.timeutil import utcnow
from app.db.enums import JobStatus
from app.db.models import Job, Resource, WorkerHeartbeat
from app.jobs.queue import request_cancel, reset_for_retry

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class RetryRequest(BaseModel):
    mode: Literal["failed", "full"] = "failed"


def _resources(db: Any, jobs: list[Job]) -> dict[str, Resource]:
    ids = {j.resource_id for j in jobs if j.resource_id}
    if not ids:
        return {}
    return {r.id: r for r in db.scalars(select(Resource).where(Resource.id.in_(ids)))}


@router.get("")
def list_jobs(
    db: DB,
    status: str | None = None,
    kind: str | None = None,
    resource_id: str | None = None,
    batch_id: str | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    query = select(Job)
    if status:
        query = query.where(Job.status.in_(status.split(",")))
    if kind:
        query = query.where(Job.kind.in_(kind.split(",")))
    if resource_id:
        query = query.where(Job.resource_id == resource_id)
    if batch_id:
        query = query.where(Job.batch_id == batch_id)
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    order = (Job.created_at.desc(),)
    if status == JobStatus.QUEUED:
        order = (Job.priority.asc(), Job.created_at.asc())  # type: ignore[assignment]
    jobs = list(db.scalars(query.order_by(*order).limit(page_size).offset((page - 1) * page_size)))
    resources = _resources(db, jobs)
    counts: dict[str, int] = {
        str(s): int(c)
        for s, c in db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    }
    return {
        "items": [job_dict(j, resource=resources.get(j.resource_id or "")) for j in jobs],
        "total": total,
        "page": page,
        "page_size": page_size,
        "counts": {s.value: int(counts.get(s.value, 0)) for s in JobStatus},
    }


@router.get("/workers")
def workers(db: DB) -> dict[str, Any]:
    cutoff = utcnow() - timedelta(seconds=45)
    rows = db.scalars(
        select(WorkerHeartbeat).order_by(WorkerHeartbeat.heartbeat_at.desc()).limit(50)
    ).all()
    items = [
        {
            "id": w.id,
            "hostname": w.hostname,
            "pid": w.pid,
            "status": w.status if w.heartbeat_at >= cutoff else "offline",
            "current_job_id": w.current_job_id,
            "heartbeat_at": w.heartbeat_at.isoformat(),
            "started_at": w.started_at.isoformat(),
        }
        for w in rows
    ]
    online = [w for w in items if w["status"] in {"idle", "busy"}]
    return {
        "items": items,
        "online": len(online),
        "busy": sum(1 for w in online if w["status"] == "busy"),
    }


@router.get("/{job_id}")
def get_job(job_id: str, db: DB) -> dict[str, Any]:
    job = db.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found.")
    resource = db.get(Resource, job.resource_id) if job.resource_id else None
    return job_dict(job, resource=resource, include_details=True)


@router.post("/{job_id}/retry")
def retry_job(job_id: str, body: RetryRequest, db: DB) -> dict[str, Any]:
    job = db.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found.")
    if job.status not in {JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.COMPLETED}:
        raise ConflictError("Only finished, failed or cancelled jobs can be retried.")
    if (
        job.status == JobStatus.COMPLETED
        and body.mode == "failed"
        and not any(s.status == "failed" for s in job.stages)
    ):
        raise ConflictError(
            "This job has no failed stages. Use 'Retry entire pipeline' to run it again."
        )
    if job.resource_id:
        from app.jobs.queue import active_job_for_resource

        other = active_job_for_resource(db, job.resource_id, kinds=[job.kind])
        if other is not None and other.id != job.id:
            raise ConflictError("Another job for this resource is already queued or running.")
        resource = db.get(Resource, job.resource_id)
        if resource is not None and job.kind == "pipeline":
            resource.processing_status = "queued"
    reset_for_retry(job, mode=body.mode)
    return job_dict(job)


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str, db: DB) -> dict[str, Any]:
    job = db.get(Job, job_id)
    if job is None:
        raise NotFoundError("Job not found.")
    if job.status not in {JobStatus.QUEUED, JobStatus.RUNNING}:
        raise ConflictError(f"The job is already {job.status}.")
    request_cancel(db, job)
    if job.status == JobStatus.CANCELLED and job.resource_id and job.kind == "pipeline":
        resource = db.get(Resource, job.resource_id)
        if resource is not None:
            resource.processing_status = "cancelled"
    return job_dict(job)
