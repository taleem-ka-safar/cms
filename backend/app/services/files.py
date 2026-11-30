"""Helpers that write to storage and record `StoredFile` metadata together."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.db.enums import FileRole
from app.db.models import StoredFile
from app.storage import get_storage


def record_file(
    db: Session,
    *,
    key: str,
    role: str,
    mime_type: str,
    size: int,
    sha256: str | None,
    resource_id: str | None,
    width: int | None = None,
    height: int | None = None,
    page_number: int | None = None,
    variant: str | None = None,
    profile: str | None = None,
    version: int = 1,
    download_name: str | None = None,
    extra: dict[str, Any] | None = None,
    make_current: bool = True,
) -> StoredFile:
    if (
        make_current
        and resource_id
        and role in {FileRole.OPTIMIZED, FileRole.THUMBNAIL, FileRole.PREVIEW_PDF}
    ):
        db.execute(
            update(StoredFile)
            .where(
                StoredFile.resource_id == resource_id,
                StoredFile.role == role,
                StoredFile.variant.is_(None) if variant is None else StoredFile.variant == variant,
            )
            .values(is_current=False)
        )
    stored = StoredFile(
        id=new_id(),
        resource_id=resource_id,
        role=role,
        backend=get_storage().name,
        storage_key=key,
        mime_type=mime_type,
        size_bytes=size,
        sha256=sha256,
        width=width,
        height=height,
        page_number=page_number,
        variant=variant,
        profile=profile,
        version=version,
        is_current=make_current,
        download_name=download_name,
        extra=extra or {},
    )
    db.add(stored)
    db.flush()
    return stored


def store_bytes(db: Session, key: str, data: bytes, **kwargs: Any) -> StoredFile:
    obj = get_storage().put_bytes(key, data)
    return record_file(db, key=key, size=obj.size, sha256=obj.sha256, **kwargs)


def store_path(db: Session, key: str, path: Path, **kwargs: Any) -> StoredFile:
    obj = get_storage().put_file(key, path)
    return record_file(db, key=key, size=obj.size, sha256=obj.sha256, **kwargs)


def current_file(
    db: Session, resource_id: str, role: str, variant: str | None = None
) -> StoredFile | None:
    query = select(StoredFile).where(
        StoredFile.resource_id == resource_id,
        StoredFile.role == role,
        StoredFile.is_current.is_(True),
    )
    query = query.where(
        StoredFile.variant.is_(None) if variant is None else StoredFile.variant == variant
    )
    return db.scalars(query.order_by(StoredFile.created_at.desc()).limit(1)).first()
