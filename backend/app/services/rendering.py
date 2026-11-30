"""On-demand page rendering for the document viewer, cached in storage.

Widths snap to a small set of sizes so the cache cannot grow without bound.
"""

from __future__ import annotations

import io

from PIL import Image
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError, ValidationFailed
from app.db.enums import FileKind
from app.db.models import Resource, StoredFile
from app.storage import get_storage, keys

WIDTHS = (160, 320, 640, 1000, 1400, 2000)


def snap_width(width: int) -> int:
    return min(WIDTHS, key=lambda w: (abs(w - width), w))


def _source_file(db: Session, resource: Resource, source: str) -> StoredFile:
    if source == "optimized":
        if not resource.optimized_file_id:
            raise NotFoundError("This resource has no optimized version.")
        stored = db.get(StoredFile, resource.optimized_file_id)
    elif resource.file_kind in {FileKind.DOCX, FileKind.PPTX}:
        if not resource.preview_pdf_file_id:
            raise NotFoundError(
                "Page images for Office documents need LibreOffice (LIBREOFFICE_CMD). Extracted text is available."
            )
        stored = db.get(StoredFile, resource.preview_pdf_file_id)
    else:
        stored = (
            db.get(StoredFile, resource.original_file_id) if resource.original_file_id else None
        )
    if stored is None:
        raise NotFoundError("Source file not found.")
    return stored


def render_page_cached(
    db: Session, resource_id: str, page: int, *, source: str, width: int
) -> tuple[bytes, str]:
    resource = db.get(Resource, resource_id)
    if resource is None:
        raise NotFoundError("Resource not found.")
    stored = _source_file(db, resource, source)
    width = snap_width(width)
    storage = get_storage()
    cache_key = keys.page_render_key(resource_id, stored.id, page, width)
    if storage.exists(cache_key):
        return storage.read_bytes(cache_key), "image/webp"

    if stored.mime_type == "application/pdf":
        from app.processing.pdf.render import render_page_webp

        with storage.local_path(stored.storage_key) as path:
            try:
                data, _w, _h = render_page_webp(path, page, width)
            except ValueError as exc:
                raise ValidationFailed(str(exc)) from exc
    else:
        if page != 1:
            raise NotFoundError("Images have a single page.")
        from app.processing.image.optimize import load_upright

        with storage.local_path(stored.storage_key) as path:
            image = load_upright(path)
        if image.width > width:
            image.thumbnail((width, width * 4), Image.Resampling.LANCZOS)
        if image.mode not in {"RGB", "RGBA", "L"}:
            image = image.convert("RGB")
        buffer = io.BytesIO()
        image.save(buffer, format="WEBP", quality=85, method=4)
        data = buffer.getvalue()
    storage.put_bytes(cache_key, data)
    return data, "image/webp"
