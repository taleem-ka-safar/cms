from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.api.deps import DB, AppSettings
from app.api.serializers import batch_dict, resource_summary, upload_dict
from app.core.errors import NotFoundError, ValidationFailed
from app.db.enums import DuplicateAction, JobStatus, ProcessingStatus
from app.db.models import Batch, Job, Resource, UploadSession
from app.services import ingestion

router = APIRouter(prefix="/api", tags=["uploads"])


class BatchCreate(BaseModel):
    name: str | None = Field(default=None, max_length=300)
    expected_files: int = Field(default=0, ge=0, le=10_000)
    options: dict[str, Any] = Field(default_factory=dict)


class UploadCreate(BaseModel):
    filename: str = Field(min_length=1, max_length=500)
    size_bytes: int = Field(ge=0)
    relative_path: str | None = Field(default=None, max_length=1000)
    batch_id: str | None = None
    mime_type: str | None = Field(default=None, max_length=120)
    options: dict[str, Any] = Field(default_factory=dict)


class UploadComplete(BaseModel):
    duplicate_action: DuplicateAction = DuplicateAction.ASK
    replace_resource_id: str | None = None
    confirm_replace: bool = False


def batch_stats(db: Any, batch_id: str) -> dict[str, Any]:
    by_status = dict(
        db.execute(
            select(Resource.processing_status, func.count())
            .where(Resource.batch_id == batch_id)
            .group_by(Resource.processing_status)
        ).all()
    )
    uploads = dict(
        db.execute(
            select(UploadSession.status, func.count())
            .where(UploadSession.batch_id == batch_id)
            .group_by(UploadSession.status)
        ).all()
    )
    jobs = dict(
        db.execute(
            select(Job.status, func.count()).where(Job.batch_id == batch_id).group_by(Job.status)
        ).all()
    )
    total = sum(by_status.values())
    done = sum(by_status.get(s, 0) for s in (ProcessingStatus.PROCESSED, ProcessingStatus.PARTIAL))
    failed = by_status.get(ProcessingStatus.FAILED, 0)
    return {
        "resources": total,
        "resources_by_status": by_status,
        "uploads_by_status": uploads,
        "jobs_by_status": jobs,
        "completed": done,
        "failed": failed,
        "active": jobs.get(JobStatus.QUEUED, 0) + jobs.get(JobStatus.RUNNING, 0),
        "progress": round((done + failed) / total, 3) if total else 0.0,
    }


@router.post("/batches", status_code=201)
def create_batch(body: BatchCreate, db: DB) -> dict[str, Any]:
    batch = ingestion.create_batch(db, body.name, body.expected_files, body.options)
    return batch_dict(batch, batch_stats(db, batch.id))


@router.get("/batches")
def list_batches(
    db: DB, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)
) -> dict[str, Any]:
    total = db.scalar(select(func.count()).select_from(Batch)) or 0
    batches = db.scalars(
        select(Batch).order_by(Batch.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return {"items": [batch_dict(b, batch_stats(db, b.id)) for b in batches], "total": total}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: str, db: DB) -> dict[str, Any]:
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise NotFoundError("Batch not found.")
    resources = db.scalars(
        select(Resource).where(Resource.batch_id == batch_id).order_by(Resource.created_at)
    ).all()
    uploads = db.scalars(
        select(UploadSession)
        .where(UploadSession.batch_id == batch_id)
        .order_by(UploadSession.created_at)
    ).all()
    return {
        **batch_dict(batch, batch_stats(db, batch_id)),
        "resources": [resource_summary(r) for r in resources],
        "uploads": [upload_dict(u) for u in uploads],
    }


@router.post("/uploads", status_code=201)
def create_upload(body: UploadCreate, db: DB) -> dict[str, Any]:
    upload = ingestion.create_upload(
        db,
        filename=body.filename,
        size_bytes=body.size_bytes,
        relative_path=body.relative_path,
        batch_id=body.batch_id,
        declared_mime=body.mime_type,
        options=body.options,
    )
    return upload_dict(upload)


@router.get("/uploads/{upload_id}")
def get_upload(upload_id: str, db: DB) -> dict[str, Any]:
    return upload_dict(ingestion.get_upload(db, upload_id))


@router.put("/uploads/{upload_id}/chunks/{index}")
async def put_chunk(
    upload_id: str, index: int, request: Request, settings: AppSettings
) -> dict[str, Any]:
    data = bytearray()
    limit = settings.upload_chunk_bytes
    async for part in request.stream():
        data.extend(part)
        if len(data) > limit:
            raise ValidationFailed(
                "Chunk is larger than the configured chunk size.", code="chunk_too_large"
            )
    from starlette.concurrency import run_in_threadpool

    from app.db.session import session_scope

    def write() -> dict[str, Any]:
        with session_scope() as db:
            upload = ingestion.write_chunk(db, upload_id, index, bytes(data))
            return {
                "id": upload.id,
                "received_chunks": len(upload.received_chunks or []),
                "total_chunks": upload.total_chunks,
                "bytes_received": upload.bytes_received,
                "status": upload.status,
            }

    return await run_in_threadpool(write)


@router.post("/uploads/{upload_id}/complete")
def complete_upload(upload_id: str, body: UploadComplete, db: DB) -> dict[str, Any]:
    result = ingestion.complete_upload(
        db,
        upload_id,
        duplicate_action=body.duplicate_action,
        replace_resource_id=body.replace_resource_id,
        confirm_replace=body.confirm_replace,
    )
    response: dict[str, Any] = {
        "outcome": result["outcome"],
        "upload": upload_dict(result["upload"]),
        "resource_id": result["resource_id"],
    }
    if result.get("duplicate") is not None:
        response["duplicate"] = resource_summary(result["duplicate"])
    if result["resource_id"]:
        resource = db.get(Resource, result["resource_id"])
        if resource is not None:
            response["resource"] = resource_summary(resource)
    return response


@router.post("/uploads/{upload_id}/resolve")
def resolve_duplicate(upload_id: str, body: UploadComplete, db: DB) -> dict[str, Any]:
    if body.duplicate_action == DuplicateAction.ASK:
        raise ValidationFailed("Choose how to handle the duplicate.")
    return complete_upload(upload_id, body, db)


@router.delete("/uploads/{upload_id}")
def cancel_upload(upload_id: str, db: DB) -> dict[str, Any]:
    return upload_dict(ingestion.cancel_upload(db, upload_id))
