from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from fastapi.responses import FileResponse, Response

from app.api.deps import DB
from app.api.serializers import file_dict
from app.core.errors import NotFoundError
from app.db.models import StoredFile
from app.services.downloads import content_disposition
from app.storage import get_storage

router = APIRouter(prefix="/api/files", tags=["files"])

INLINE_TYPES = {
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/avif",
    "application/json",
}


def _get(db: Any, file_id: str) -> StoredFile:
    stored = db.get(StoredFile, file_id)
    if stored is None:
        raise NotFoundError("File not found.")
    return stored


@router.get("/{file_id}")
def get_file(file_id: str, db: DB) -> dict[str, Any]:
    return file_dict(_get(db, file_id)) or {}


@router.get("/{file_id}/content")
def file_content(
    file_id: str, db: DB, disposition: Literal["inline", "attachment"] = "inline"
) -> Response:
    stored = _get(db, file_id)
    key, mime, name = (
        stored.storage_key,
        stored.mime_type,
        stored.download_name or stored.storage_key.rsplit("/", 1)[-1],
    )
    db.close()  # release the database before streaming a potentially large file
    inline = disposition == "inline" and mime in INLINE_TYPES
    headers = {
        "Content-Disposition": content_disposition(name, inline=inline),
        "Cache-Control": "private, max-age=600",
        # Uploaded content is served as data only: no script execution, no sniffing.
        "Content-Security-Policy": "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox",
    }
    if mime == "application/pdf":
        headers.pop("Content-Security-Policy")  # browser PDF viewers break under sandbox CSP
    storage = get_storage()
    path = storage.filesystem_path(key)
    if path is not None:
        return FileResponse(path, media_type=mime, headers=headers)
    return Response(storage.read_bytes(key), media_type=mime, headers=headers)
