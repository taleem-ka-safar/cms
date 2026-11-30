from __future__ import annotations

import platform
import shutil
import sys
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import case, func, select

from app import __version__
from app.ai.registry import ai_status, get_ai_client
from app.api.deps import DB, AppSettings
from app.core.errors import ValidationFailed
from app.core.timeutil import utcnow
from app.db.enums import FileRole
from app.db.models import AIUsage, StoredFile, WorkerHeartbeat
from app.schemas.settings import AISettings, PipelineSettings, ProcessingSettings
from app.services.settings_store import (
    ai_settings,
    pipeline_settings,
    processing_settings,
    save_settings,
)
from app.storage import get_storage

router = APIRouter(prefix="/api", tags=["settings"])


@router.get("/settings/processing")
def get_processing(db: DB) -> dict[str, Any]:
    from app.processing.image.optimize import PROFILES as IMAGE_PROFILES
    from app.processing.image.optimize import avif_supported
    from app.processing.pdf.optimize import PROFILES as PDF_PROFILES

    return {
        "settings": processing_settings(db).model_dump(),
        "pdf_profiles": {k: v.__dict__ for k, v in PDF_PROFILES.items()},
        "image_profiles": {k: v.__dict__ for k, v in IMAGE_PROFILES.items()},
        "avif_supported": avif_supported(),
    }


@router.put("/settings/processing")
def put_processing(body: ProcessingSettings, db: DB) -> dict[str, Any]:
    return {"settings": save_settings(db, "processing", body).model_dump()}


@router.get("/settings/pipeline")
def get_pipeline(db: DB) -> dict[str, Any]:
    return {"settings": pipeline_settings(db).model_dump()}


@router.put("/settings/pipeline")
def put_pipeline(body: PipelineSettings, db: DB) -> dict[str, Any]:
    return {"settings": save_settings(db, "pipeline", body).model_dump()}


@router.get("/settings/ai")
def get_ai(db: DB) -> dict[str, Any]:
    from app.ai.generation import TASK_LABELS

    return {"settings": ai_settings(db).model_dump(), "status": ai_status(), "tasks": TASK_LABELS}


@router.put("/settings/ai")
def put_ai(body: AISettings, db: DB) -> dict[str, Any]:
    return {"settings": save_settings(db, "ai", body).model_dump(), "status": ai_status()}


class PingOutput(BaseModel):
    ok: bool
    message: str


@router.post("/settings/ai/test")
def test_ai(db: DB) -> dict[str, Any]:
    from app.ai.generation import usage_sink

    client = get_ai_client(usage_sink(None, None))
    if client is None:
        raise ValidationFailed(
            "AI is not configured: " + " ".join(ai_status()["problems"]), code="ai_not_configured"
        )
    result = client.generate(
        task="connection_test",
        system="You are a connectivity check. Reply with the requested JSON only.",
        prompt='Return {"ok": true, "message": "ready"}.',
        output=PingOutput,
        max_output_tokens=256,
    )
    return {"ok": True, "model": result.model, "provider": result.provider, "latency_ms": result.usage.latency_ms,
            "input_tokens": result.usage.input_tokens, "output_tokens": result.usage.output_tokens}  # fmt: skip


@router.get("/ai/usage")
def ai_usage(db: DB, days: int = Query(30, ge=1, le=365)) -> dict[str, Any]:
    since = utcnow() - timedelta(days=days)
    rows = db.execute(
        select(
            AIUsage.task, AIUsage.model, func.count(), func.sum(AIUsage.input_tokens), func.sum(AIUsage.output_tokens),
            func.sum(AIUsage.cost_usd), func.sum(case((AIUsage.success.is_(True), 1), else_=0)),
        )
        .where(AIUsage.created_at >= since)
        .group_by(AIUsage.task, AIUsage.model)
    ).all()  # fmt: skip
    recent = db.scalars(select(AIUsage).order_by(AIUsage.created_at.desc()).limit(25)).all()
    return {
        "days": days,
        "by_task": [
            {
                "task": r[0],
                "model": r[1],
                "calls": int(r[2]),
                "input_tokens": int(r[3] or 0),
                "output_tokens": int(r[4] or 0),
                "cost_usd": float(r[5]) if r[5] is not None else None,
                "succeeded": int(r[6] or 0),
            }
            for r in rows
        ],
        "recent": [
            {
                "id": u.id,
                "task": u.task,
                "provider": u.provider,
                "model": u.model,
                "input_tokens": u.input_tokens,
                "output_tokens": u.output_tokens,
                "cost_usd": u.cost_usd,
                "latency_ms": u.latency_ms,
                "success": u.success,
                "error_message": u.error_message,
                "attempts": u.attempts,
                "created_at": u.created_at.isoformat(),
            }
            for u in recent
        ],
    }


@router.get("/settings/storage")
def storage_usage(db: DB, settings: AppSettings) -> dict[str, Any]:
    storage = get_storage()
    by_role = {
        str(role): {"files": int(count), "bytes": int(total or 0)}
        for role, count, total in db.execute(
            select(StoredFile.role, func.count(), func.sum(StoredFile.size_bytes)).group_by(
                StoredFile.role
            )
        ).all()
    }
    unique_originals = db.execute(
        select(func.count(func.distinct(StoredFile.sha256))).where(
            StoredFile.role == FileRole.ORIGINAL
        )
    ).scalar()
    root = settings.storage_local_root
    disk = shutil.disk_usage(root) if root and root.exists() else None
    return {
        "backend": storage.name,
        "root": str(root) if root else None,
        "by_role": by_role,
        "unique_originals": int(unique_originals or 0),
        "on_disk": {
            "originals": storage.usage_bytes("originals"),
            "derived": storage.usage_bytes("derived"),
            "exports": storage.usage_bytes("exports"),
        },
        "disk": {"total": disk.total, "used": disk.used, "free": disk.free} if disk else None,
        "database": {
            "dialect": "sqlite"
            if settings.is_sqlite
            else (settings.database_url or "").split(":", 1)[0],
            "path": str(settings.sqlite_path) if settings.sqlite_path else None,
            "size_bytes": settings.sqlite_path.stat().st_size
            if settings.sqlite_path and settings.sqlite_path.exists()
            else None,
        },
    }


@router.get("/system/info")
def system_info(db: DB, settings: AppSettings) -> dict[str, Any]:
    from app.processing.image.optimize import avif_supported
    from app.processing.ocr.service import get_engine
    from app.processing.office.convert import libreoffice_binary

    engine = get_engine(settings.tesseract_cmd, settings.ocr_timeout_seconds)
    pdf_version = None
    try:
        from app.processing.pdf.engine import mupdf_version

        pdf_version = mupdf_version()
    except Exception:
        pdf_version = None
    import PIL

    cutoff = utcnow() - timedelta(seconds=45)
    workers = db.scalars(
        select(WorkerHeartbeat).where(WorkerHeartbeat.heartbeat_at >= cutoff)
    ).all()
    online = [w for w in workers if w.status in {"idle", "busy"}]
    return {
        "version": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "environment": settings.env,
        "pdf_engine": pdf_version,
        "pillow": PIL.__version__,
        "avif_supported": avif_supported(),
        "ocr": {
            "engine": engine.name,
            "available": engine.available(),
            "version": engine.version(),
            "languages": engine.languages(),
            "configured_languages": settings.ocr_languages,
        },
        "libreoffice": {
            "configured": bool(settings.libreoffice_cmd),
            "available": libreoffice_binary(settings.libreoffice_cmd) is not None,
        },
        "ai": ai_status(),
        "workers": {
            "online": len(online),
            "busy": sum(1 for w in online if w.status == "busy"),
            "concurrency": settings.worker_concurrency,
        },
        "network": {
            "backend_host": settings.backend_host,
            "network_access": settings.binds_to_network,
            "allowed_origins": settings.allowed_origins,
        },
        "limits": {
            "max_upload_mb": settings.max_upload_size_mb,
            "chunk_mb": settings.upload_chunk_size_mb,
        },
    }
