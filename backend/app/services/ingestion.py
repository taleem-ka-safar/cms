"""Upload ingestion: chunked uploads -> validation -> duplicate handling -> resource + job.

Duplicates
* exact: same SHA-256 as an existing resource. Options: skip, keep both (new resource
  sharing the same immutable original), link (record the upload against the existing
  resource, no new resource).
* same_name: same filename and folder but different content (likely a new version).
  Options: keep both, or replace (explicit confirmation required). Replace never deletes
  anything: the previous original stays in storage as an older version.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import (
    ConflictError,
    NotFoundError,
    PayloadTooLarge,
    UnsupportedFileError,
    ValidationFailed,
)
from app.core.ids import new_id
from app.core.timeutil import utcnow
from app.db.enums import (
    AiStatus,
    DuplicateAction,
    FileRole,
    JobKind,
    OcrStatus,
    ProcessingStatus,
    TextStatus,
    UploadStatus,
)
from app.db.models import (
    Batch,
    Chapter,
    ClassLevel,
    Resource,
    ResourceType,
    StoredFile,
    Subject,
    Tag,
    UploadSession,
)
from app.jobs.queue import enqueue
from app.pipeline.plans import pipeline_plan
from app.processing.detect import (
    SUPPORTED_EXTENSIONS,
    DetectedType,
    DetectionError,
    detect_file,
    extension_of,
)
from app.services import activity
from app.services.files import record_file
from app.services.settings_store import pipeline_settings
from app.storage import get_storage, keys

UPLOAD_OPTION_KEYS = {
    "pdf_profile", "image_profile", "ocr_mode", "ocr_languages", "class_id", "subject_id", "chapter_id",
    "resource_type_id", "tag_ids", "run_ai_analysis", "auto_process",
}  # fmt: skip
PROCESSING_OPTION_KEYS = {"pdf_profile", "image_profile", "ocr_mode", "ocr_languages"}


def staging_dir() -> Path:
    path = get_settings().data_dir / "staging"
    path.mkdir(parents=True, exist_ok=True)
    return path


def staging_path(upload: UploadSession) -> Path:
    return staging_dir() / f"{upload.id}.part"


def title_from_filename(filename: str) -> str:
    stem = filename.replace("\\", "/").rsplit("/", 1)[-1]
    stem = stem.rsplit(".", 1)[0] if "." in stem else stem
    title = re.sub(r"[_]+|\s*-{1,}\s*", " ", stem)
    title = re.sub(r"\s+", " ", title).strip()
    return (title[:1].upper() + title[1:])[:300] if title else "Untitled resource"


def clean_relative_path(value: str | None) -> str | None:
    """Folder path from a folder upload, normalized and stripped of traversal parts."""
    if not value:
        return None
    parts = [p for p in value.replace("\\", "/").split("/") if p not in {"", ".", ".."}]
    folder = "/".join(parts[:-1])  # drop the filename itself
    return folder[:1000] or None


def sanitize_options(options: dict[str, Any] | None) -> dict[str, Any]:
    if not options:
        return {}
    clean = {
        k: v for k, v in options.items() if k in UPLOAD_OPTION_KEYS and v not in (None, "", [])
    }
    if "pdf_profile" in clean and clean["pdf_profile"] not in {
        "original",
        "balanced",
        "web",
        "high_quality",
        "custom",
    }:
        raise ValidationFailed("Unknown PDF profile.")
    if "image_profile" in clean and clean["image_profile"] not in {
        "original",
        "balanced",
        "web",
        "high_quality",
        "custom",
    }:
        raise ValidationFailed("Unknown image profile.")
    if "ocr_mode" in clean and clean["ocr_mode"] not in {"auto", "force", "off"}:
        raise ValidationFailed("Unknown OCR mode.")
    if "ocr_languages" in clean and not re.fullmatch(
        r"[a-z_]{3,8}(\+[a-z_]{3,8})*", str(clean["ocr_languages"])
    ):
        raise ValidationFailed("OCR languages must look like 'eng' or 'eng+urd'.")
    if "tag_ids" in clean and not isinstance(clean["tag_ids"], list):
        raise ValidationFailed("tag_ids must be a list.")
    return clean


# ------------------------------------------------------------------ batches


def create_batch(
    db: Session, name: str | None, expected_files: int, options: dict[str, Any] | None
) -> Batch:
    batch = Batch(
        id=new_id(),
        name=(name or f"Upload {utcnow().strftime('%Y-%m-%d %H:%M')}")[:300],
        source="upload",
        expected_files=max(0, expected_files),
        options=sanitize_options(options),
    )
    db.add(batch)
    db.flush()
    return batch


# ------------------------------------------------------------------ sessions


def create_upload(
    db: Session,
    *,
    filename: str,
    size_bytes: int,
    relative_path: str | None,
    batch_id: str | None,
    declared_mime: str | None,
    options: dict[str, Any] | None,
) -> UploadSession:
    settings = get_settings()
    name = filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name:
        raise ValidationFailed("The file name is empty.")
    ext = extension_of(name)
    if ext not in SUPPORTED_EXTENSIONS:
        shown = f".{ext}" if ext else "(no extension)"
        raise UnsupportedFileError(
            f"{name}: file type {shown} is not supported. Supported: PDF, DOCX, PPTX, PNG, JPG, JPEG, WebP.",
            code="unsupported_type",
        )
    if size_bytes <= 0:
        raise ValidationFailed(f"{name}: the file is empty.", code="empty_file")
    if size_bytes > settings.max_upload_bytes:
        raise PayloadTooLarge(
            f"{name}: {size_bytes / 1024 / 1024:.1f} MB exceeds the {settings.max_upload_size_mb} MB upload limit."
        )
    if batch_id and db.get(Batch, batch_id) is None:
        raise NotFoundError("Batch not found.")
    chunk = settings.upload_chunk_bytes
    upload = UploadSession(
        id=new_id(),
        batch_id=batch_id,
        filename=name[:500],
        relative_path=(relative_path or "").replace("\\", "/")[:1000] or None,
        declared_mime=(declared_mime or "")[:120] or None,
        size_bytes=size_bytes,
        chunk_size=chunk,
        total_chunks=math.ceil(size_bytes / chunk),
        received_chunks=[],
        bytes_received=0,
        status=UploadStatus.PENDING,
        staging_key="",
        options=sanitize_options(options),
        expires_at=utcnow() + timedelta(hours=settings.upload_session_ttl_hours),
    )
    upload.staging_key = f"staging/{upload.id}.part"
    db.add(upload)
    db.flush()
    return upload


def get_upload(db: Session, upload_id: str, *, lock: bool = False) -> UploadSession:
    upload = db.get(UploadSession, upload_id, with_for_update=lock)
    if upload is None:
        raise NotFoundError("Upload session not found.")
    return upload


def write_chunk(db: Session, upload_id: str, index: int, data: bytes) -> UploadSession:
    # Row lock (PostgreSQL) / write transaction (SQLite) serializes concurrent chunks.
    upload = get_upload(db, upload_id, lock=True)
    if upload.status not in {UploadStatus.PENDING, UploadStatus.UPLOADING}:
        raise ConflictError(f"This upload is {upload.status}; no more data is accepted.")
    if not 0 <= index < upload.total_chunks:
        raise ValidationFailed(
            f"Chunk index {index} is out of range (0-{upload.total_chunks - 1})."
        )
    expected = (
        upload.chunk_size
        if index < upload.total_chunks - 1
        else upload.size_bytes - upload.chunk_size * index
    )
    if len(data) != expected:
        raise ValidationFailed(f"Chunk {index} has {len(data)} bytes; expected {expected}.")
    path = staging_path(upload)
    # O_CREAT without O_TRUNC: concurrent chunks never truncate each other's data.
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "r+b") as handle:
        handle.seek(index * upload.chunk_size)
        handle.write(data)
    received = set(upload.received_chunks or [])
    if index not in received:
        received.add(index)
        upload.bytes_received += len(data)
    upload.received_chunks = sorted(received)
    upload.status = UploadStatus.UPLOADING
    return upload


def cancel_upload(db: Session, upload_id: str) -> UploadSession:
    upload = get_upload(db, upload_id)
    if upload.status in {
        UploadStatus.PENDING,
        UploadStatus.UPLOADING,
        UploadStatus.DUPLICATE_PENDING,
    }:
        staging_path(upload).unlink(missing_ok=True)
        upload.status = UploadStatus.CANCELLED
    return upload


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


def _fail(upload: UploadSession, code: str, message: str) -> None:
    staging_path(upload).unlink(missing_ok=True)
    upload.status = UploadStatus.FAILED
    upload.error_code = code
    upload.error_message = message


def _merged_options(db: Session, upload: UploadSession) -> dict[str, Any]:
    batch_options = {}
    if upload.batch_id:
        batch = db.get(Batch, upload.batch_id)
        batch_options = dict(batch.options or {}) if batch else {}
    return {**batch_options, **(upload.options or {})}


def find_duplicates(
    db: Session, upload: UploadSession, sha256: str
) -> tuple[str | None, Resource | None]:
    exact = db.scalars(
        select(Resource)
        .where(Resource.sha256 == sha256)
        .order_by(Resource.is_archived, Resource.created_at)
        .limit(1)
    ).first()
    if exact is not None:
        return "exact", exact
    folder = clean_relative_path(upload.relative_path)
    query = select(Resource).where(
        func.lower(Resource.original_filename) == upload.filename.lower(),
        Resource.is_archived.is_(False),
    )
    query = query.where(
        Resource.relative_path.is_(None) if folder is None else Resource.relative_path == folder
    )
    same_name = db.scalars(query.order_by(Resource.created_at.desc()).limit(1)).first()
    if same_name is not None:
        return "same_name", same_name
    return None, None


def complete_upload(
    db: Session,
    upload_id: str,
    *,
    duplicate_action: str = DuplicateAction.ASK,
    replace_resource_id: str | None = None,
    confirm_replace: bool = False,
) -> dict[str, Any]:
    upload = get_upload(db, upload_id)
    if upload.status == UploadStatus.COMPLETED and upload.resource_id:
        return {"upload": upload, "resource_id": upload.resource_id, "outcome": "created"}
    if upload.status not in {
        UploadStatus.UPLOADING,
        UploadStatus.PENDING,
        UploadStatus.DUPLICATE_PENDING,
    }:
        raise ConflictError(f"This upload is {upload.status}.")
    path = staging_path(upload)
    if upload.status != UploadStatus.DUPLICATE_PENDING:
        missing = sorted(set(range(upload.total_chunks)) - set(upload.received_chunks or []))
        if missing:
            raise ValidationFailed(
                f"{len(missing)} chunk(s) have not been received.",
                code="incomplete_upload",
                details={"missing": missing[:50]},
            )
        if not path.is_file() or path.stat().st_size != upload.size_bytes:
            _fail(
                upload, "size_mismatch", "The received data does not match the declared file size."
            )
            raise ValidationFailed(upload.error_message or "size mismatch", code="size_mismatch")
        try:
            detected = detect_file(path, upload.filename)
        except DetectionError as exc:
            _fail(upload, exc.code, exc.message)
            raise UnsupportedFileError(f"{upload.filename}: {exc.message}", code=exc.code) from exc
        upload.sha256 = _sha256(path)
        upload.detected_kind = detected.kind
        upload.detected_mime = detected.mime
    else:
        if not path.is_file():
            _fail(upload, "staging_missing", "The staged file expired; upload it again.")
            raise ConflictError("The staged file is no longer available; upload it again.")
        detected = detect_file(path, upload.filename)
    assert upload.sha256 is not None

    action = DuplicateAction(duplicate_action)
    kind, existing = find_duplicates(db, upload, upload.sha256)

    if action == DuplicateAction.REPLACE:
        target_id = replace_resource_id or (existing.id if existing is not None else None)
        target = db.get(Resource, target_id) if target_id else None
        if target is None:
            raise ValidationFailed("Choose the resource to replace.", code="replace_target_missing")
        if not confirm_replace:
            raise ValidationFailed(
                "Replacing a resource needs explicit confirmation.", code="confirmation_required"
            )
        if target.sha256 == upload.sha256:
            raise ConflictError(
                "The new file is identical to the current version; nothing to replace."
            )
        resource = replace_resource_file(db, target, upload, detected)
        return {"upload": upload, "resource_id": resource.id, "outcome": "replaced"}

    if kind is not None and existing is not None:
        upload.duplicate_of_id = existing.id
        upload.duplicate_kind = kind
        if action == DuplicateAction.ASK:
            upload.status = UploadStatus.DUPLICATE_PENDING
            return {
                "upload": upload,
                "resource_id": None,
                "outcome": "duplicate",
                "duplicate": existing,
            }
        if action == DuplicateAction.SKIP:
            path.unlink(missing_ok=True)
            upload.status = UploadStatus.SKIPPED
            return {"upload": upload, "resource_id": existing.id, "outcome": "skipped"}
        if action == DuplicateAction.LINK:
            if kind != "exact":
                raise ValidationFailed(
                    "Only identical files can be linked to an existing resource."
                )
            path.unlink(missing_ok=True)
            upload.status = UploadStatus.LINKED
            upload.resource_id = existing.id
            activity.record(
                db, "upload.linked", f"{upload.filename} linked to existing resource {existing.title}",
                resource_id=existing.id, entity_type="upload", entity_id=upload.id,
            )  # fmt: skip
            return {"upload": upload, "resource_id": existing.id, "outcome": "linked"}
    resource = create_resource(db, upload, detected)
    return {"upload": upload, "resource_id": resource.id, "outcome": "created"}


# ----------------------------------------------------------------- creation


def _store_original(
    db: Session, upload: UploadSession, detected: DetectedType, resource_id: str, version: int
) -> StoredFile:
    assert upload.sha256 is not None
    storage = get_storage()
    key = keys.original_key(upload.sha256, detected.extension)
    path = staging_path(upload)
    if not storage.exists(key):
        storage.put_file(key, path, immutable=True)
    path.unlink(missing_ok=True)
    return record_file(
        db,
        key=key,
        role=FileRole.ORIGINAL,
        mime_type=detected.mime,
        size=upload.size_bytes,
        sha256=upload.sha256,
        resource_id=resource_id,
        version=version,
        download_name=upload.filename,
        make_current=True,
    )


def _apply_taxonomy(db: Session, resource: Resource, options: dict[str, Any]) -> None:
    lookups = {
        "class_id": ClassLevel,
        "subject_id": Subject,
        "chapter_id": Chapter,
        "resource_type_id": ResourceType,
    }
    for key, model in lookups.items():
        value = options.get(key)
        if value and db.get(model, value) is not None:
            setattr(resource, key, value)
    tag_ids = options.get("tag_ids") or []
    if tag_ids:
        resource.tags = list(db.scalars(select(Tag).where(Tag.id.in_(tag_ids))))


def enqueue_pipeline(
    db: Session,
    resource: Resource,
    *,
    options: dict[str, Any] | None = None,
    reset_pages: bool = False,
    reason: str = "upload",
    profile: str | None = None,
) -> Any:
    from app.ai.registry import ai_available
    from app.processing.office.convert import libreoffice_binary

    settings = get_settings()
    pipeline = pipeline_settings(db)
    opts = options or {}
    stages = pipeline_plan(
        resource.file_kind,
        pipeline,
        optimize=True,
        ocr_enabled=True,
        libreoffice=libreoffice_binary(settings.libreoffice_cmd) is not None,
        ai_available=ai_available(),
        run_ai_analysis=opts.get("run_ai_analysis"),
    )
    resource.processing_status = ProcessingStatus.QUEUED
    payload: dict[str, Any] = {"reason": reason}
    if reset_pages:
        payload["reset_pages"] = True
    if profile:
        payload["profile"] = profile
    return enqueue(
        db,
        JobKind.PIPELINE,
        stages=stages,
        title=f"Process {resource.title}",
        resource_id=resource.id,
        batch_id=resource.batch_id,
        payload=payload,
        max_attempts=pipeline.max_job_attempts,
    )


def create_resource(db: Session, upload: UploadSession, detected: DetectedType) -> Resource:
    options = _merged_options(db, upload)
    resource = Resource(
        id=new_id(),
        title=title_from_filename(upload.filename),
        original_filename=upload.filename,
        relative_path=clean_relative_path(upload.relative_path),
        file_kind=detected.kind,
        mime_type=detected.mime,
        extension=detected.extension,
        size_bytes=upload.size_bytes,
        sha256=upload.sha256 or "",
        batch_id=upload.batch_id,
        processing_options={k: v for k, v in options.items() if k in PROCESSING_OPTION_KEYS},
        processing_status=ProcessingStatus.UPLOADED,
        text_status=TextStatus.PENDING,
        ocr_status=OcrStatus.PENDING,
        ai_status=AiStatus.NOT_STARTED,
        doc_metadata={},
        inspection={},
        suggestions={},
    )
    db.add(resource)
    db.flush()
    original = _store_original(db, upload, detected, resource.id, version=1)
    resource.original_file_id = original.id
    _apply_taxonomy(db, resource, options)
    upload.status = UploadStatus.COMPLETED
    upload.resource_id = resource.id
    activity.record(
        db, "resource.uploaded", f"Uploaded {upload.filename}", resource_id=resource.id,
        entity_type="upload", entity_id=upload.id, data={"size": upload.size_bytes, "kind": detected.kind},
    )  # fmt: skip
    if options.get("auto_process", pipeline_settings(db).auto_process_uploads):
        enqueue_pipeline(db, resource, options=options)
    from app.services import search

    search.index_resource(db, resource)
    return resource


def replace_resource_file(
    db: Session, resource: Resource, upload: UploadSession, detected: DetectedType
) -> Resource:
    if detected.kind != resource.file_kind:
        raise ValidationFailed(
            f"A {resource.file_kind.upper()} resource can only be replaced by another {resource.file_kind.upper()} file."
        )
    from app.jobs.queue import active_job_for_resource

    if active_job_for_resource(db, resource.id) is not None:
        raise ConflictError(
            "This resource is being processed. Wait for the job to finish or cancel it first."
        )
    for stored in db.scalars(
        select(StoredFile).where(
            StoredFile.resource_id == resource.id, StoredFile.role == FileRole.ORIGINAL
        )
    ):
        stored.is_current = False
    new_version = resource.file_version + 1
    original = _store_original(db, upload, detected, resource.id, version=new_version)
    previous_sha = resource.sha256
    resource.original_file_id = original.id
    resource.file_version = new_version
    resource.sha256 = upload.sha256 or ""
    resource.size_bytes = upload.size_bytes
    resource.mime_type = detected.mime
    resource.extension = detected.extension
    resource.original_filename = upload.filename
    resource.optimized_file_id = None
    resource.thumbnail_file_id = None
    resource.preview_pdf_file_id = None
    resource.text_status = TextStatus.PENDING
    resource.ocr_status = OcrStatus.PENDING
    upload.status = UploadStatus.COMPLETED
    upload.resource_id = resource.id
    activity.record(
        db, "resource.replaced", f"{resource.title}: file replaced with version {new_version}",
        resource_id=resource.id, data={"previous_sha256": previous_sha, "version": new_version},
    )  # fmt: skip
    enqueue_pipeline(
        db, resource, options=_merged_options(db, upload), reset_pages=True, reason="replace"
    )
    return resource
