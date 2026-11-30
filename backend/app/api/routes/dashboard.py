from __future__ import annotations

from datetime import timedelta
from typing import Any

from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.deps import DB
from app.api.routes.uploads import batch_stats
from app.api.serializers import activity_dict, batch_dict, job_dict, resource_summary
from app.core.timeutil import utcnow
from app.db.enums import FileRole, JobStatus, ProcessingStatus, ReviewStatus
from app.db.models import (
    MCQ,
    ActivityEvent,
    AIUsage,
    Batch,
    Flashcard,
    GeneratedContent,
    Job,
    KnowledgeItem,
    Resource,
    StoredFile,
)
from app.services import review

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard(db: DB) -> dict[str, Any]:
    now = utcnow()
    active = Resource.is_archived.is_(False)
    by_status: dict[str, int] = {
        str(k): int(v)
        for k, v in db.execute(
            select(Resource.processing_status, func.count())
            .where(active)
            .group_by(Resource.processing_status)
        ).all()
    }
    total = sum(by_status.values())
    # Originals are content-addressed: count each unique file once for storage.
    original_bytes = (
        db.scalar(
            select(func.coalesce(func.sum(StoredFile.size_bytes), 0)).where(
                StoredFile.role == FileRole.ORIGINAL,
                StoredFile.id.in_(
                    select(func.min(StoredFile.id))
                    .where(StoredFile.role == FileRole.ORIGINAL)
                    .group_by(StoredFile.sha256)
                ),
            )
        )
        or 0
    )
    optimized_pairs = db.execute(
        select(Resource.size_bytes, StoredFile.size_bytes)
        .join(StoredFile, StoredFile.id == Resource.optimized_file_id)
        .where(active)
    ).all()
    optimized_bytes = sum(int(o) for _r, o in optimized_pairs)
    saved_bytes = sum(max(0, int(r) - int(o)) for r, o in optimized_pairs)
    derived_bytes = (
        db.scalar(
            select(func.coalesce(func.sum(StoredFile.size_bytes), 0)).where(
                StoredFile.role.notin_([FileRole.ORIGINAL, FileRole.EXPORT])
            )
        )
        or 0
    )
    job_counts: dict[str, int] = {
        str(k): int(v)
        for k, v in db.execute(select(Job.status, func.count()).group_by(Job.status)).all()
    }
    failed_recent = (
        db.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.status == JobStatus.FAILED, Job.finished_at >= now - timedelta(days=7))
        )
        or 0
    )
    review_counts = review.summary_counts(db)
    pending_review = sum(
        c.get(ReviewStatus.NEEDS_REVIEW, 0) + c.get(ReviewStatus.GENERATED, 0)
        for c in review_counts.values()
    )
    approved = sum(
        c.get(ReviewStatus.APPROVED, 0) + c.get(ReviewStatus.EXPORTED, 0)
        for c in review_counts.values()
    )
    usage = db.execute(
        select(
            func.count(),
            func.coalesce(func.sum(AIUsage.input_tokens), 0),
            func.coalesce(func.sum(AIUsage.output_tokens), 0),
            func.sum(AIUsage.cost_usd),
        ).where(AIUsage.created_at >= now - timedelta(days=30))
    ).one()

    recent_resources = db.scalars(
        select(Resource).where(active).order_by(Resource.created_at.desc()).limit(8)
    ).all()
    recent_jobs = db.scalars(select(Job).order_by(Job.updated_at.desc()).limit(8)).all()
    failed_jobs = db.scalars(
        select(Job).where(Job.status == JobStatus.FAILED).order_by(Job.finished_at.desc()).limit(5)
    ).all()
    resource_map = {
        r.id: r
        for r in db.scalars(
            select(Resource).where(
                Resource.id.in_(
                    {j.resource_id for j in [*recent_jobs, *failed_jobs] if j.resource_id}
                )
            )
        )
    }
    events = db.scalars(
        select(ActivityEvent).order_by(ActivityEvent.created_at.desc()).limit(15)
    ).all()
    batches = db.scalars(select(Batch).order_by(Batch.created_at.desc()).limit(5)).all()

    pending_items: list[dict[str, Any]] = []
    review_models: list[tuple[str, Any]] = [
        ("mcq", MCQ),
        ("content", GeneratedContent),
        ("flashcard", Flashcard),
        ("knowledge", KnowledgeItem),
    ]
    for name, model in review_models:
        for item in db.scalars(
            select(model)
            .where(model.status == ReviewStatus.NEEDS_REVIEW)
            .order_by(model.created_at.desc())
            .limit(5)
        ):
            label = (
                getattr(item, "question", None)
                or getattr(item, "title", None)
                or getattr(item, "front", None)
                or getattr(item, "term", "")
            )
            pending_items.append({"entity_type": name, "id": item.id, "label": str(label)[:160], "flagged": item.flagged,
                                  "resource_id": item.resource_id, "created_at": item.created_at.isoformat()})  # fmt: skip
    pending_items.sort(key=lambda i: i["created_at"], reverse=True)

    days = 14
    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    uploads_by_day = _by_day(
        db.scalars(select(Resource.created_at).where(Resource.created_at >= start)).all()
    )
    processed_by_day = _by_day(
        db.scalars(select(Resource.processed_at).where(Resource.processed_at >= start)).all()
    )
    failed_by_day = _by_day(
        db.scalars(
            select(Job.finished_at).where(Job.status == JobStatus.FAILED, Job.finished_at >= start)
        ).all()
    )
    activity_series = []
    for i in range(days):
        day = (start + timedelta(days=i)).date().isoformat()
        activity_series.append(
            {
                "date": day,
                "uploaded": uploads_by_day.get(day, 0),
                "processed": processed_by_day.get(day, 0),
                "failed": failed_by_day.get(day, 0),
            }
        )

    return {
        "resources": {
            "total": total,
            "processed": by_status.get(ProcessingStatus.PROCESSED, 0)
            + by_status.get(ProcessingStatus.PARTIAL, 0),
            "processing": by_status.get(ProcessingStatus.PROCESSING, 0)
            + by_status.get(ProcessingStatus.QUEUED, 0),
            "failed": by_status.get(ProcessingStatus.FAILED, 0),
            "partial": by_status.get(ProcessingStatus.PARTIAL, 0),
            "by_status": by_status,
            "archived": db.scalar(
                select(func.count()).select_from(Resource).where(Resource.is_archived.is_(True))
            )
            or 0,
        },
        "storage": {
            "original_bytes": int(original_bytes),
            "optimized_bytes": optimized_bytes,
            "saved_bytes": saved_bytes,
            "optimized_resources": len(optimized_pairs),
            "derived_bytes": int(derived_bytes),
        },
        "jobs": {
            "queued": job_counts.get(JobStatus.QUEUED, 0),
            "running": job_counts.get(JobStatus.RUNNING, 0),
            "failed": job_counts.get(JobStatus.FAILED, 0),
            "failed_last_7_days": failed_recent,
            "completed": job_counts.get(JobStatus.COMPLETED, 0),
        },
        "content": {
            "counts": review_counts,
            "pending_review": pending_review,
            "approved": approved,
            "mcqs_total": sum(
                v
                for k, v in review_counts["mcq"].items()
                if k not in {"flagged", ReviewStatus.SUPERSEDED}
            ),
            "mcqs_approved": review_counts["mcq"].get(ReviewStatus.APPROVED, 0)
            + review_counts["mcq"].get(ReviewStatus.EXPORTED, 0),
            "learning_content_total": sum(
                v
                for k, v in review_counts["content"].items()
                if k not in {"flagged", ReviewStatus.SUPERSEDED}
            ),
        },
        "ai_usage_30d": {
            "calls": int(usage[0] or 0),
            "input_tokens": int(usage[1] or 0),
            "output_tokens": int(usage[2] or 0),
            "cost_usd": float(usage[3]) if usage[3] is not None else None,
        },
        "recent_resources": [resource_summary(r) for r in recent_resources],
        "recent_jobs": [
            job_dict(j, resource=resource_map.get(j.resource_id or ""), include_stages=False)
            for j in recent_jobs
        ],
        "failed_jobs": [
            job_dict(j, resource=resource_map.get(j.resource_id or ""), include_stages=False)
            for j in failed_jobs
        ],
        "pending_review_items": pending_items[:8],
        "activity": [activity_dict(e) for e in events],
        "batches": [batch_dict(b, batch_stats(db, b.id)) for b in batches],
        "activity_series": activity_series,
    }


def _by_day(values: Any) -> dict[str, int]:
    counts: dict[str, int] = {}
    for value in values:
        if value is None:
            continue
        key = value.date().isoformat()
        counts[key] = counts.get(key, 0) + 1
    return counts
