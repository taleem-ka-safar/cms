"""Storage key layout. The only place where object keys are constructed.

originals/sha256/ab/cd/<sha256>.<ext>      content-addressed, immutable, never deleted
derived/<resource_id>/optimized/<run_id>.<ext>
derived/<resource_id>/variants/<run_id>-<variant>.<ext>
derived/<resource_id>/thumbs/<name>.webp
derived/<resource_id>/pages/<file_id>/p<page>-w<width>.webp   (render cache)
derived/<resource_id>/ocr/p<page>-<extraction_id>.json
derived/<resource_id>/layout/<name>.json
derived/<resource_id>/preview/<name>.pdf
exports/<export_id>/<name>.zip
staging/uploads/<upload_id>.part
"""

from __future__ import annotations

import re

_SAFE_EXT = re.compile(r"^[a-z0-9]{1,8}$")


def _ext(ext: str) -> str:
    ext = ext.lower().lstrip(".")
    if not _SAFE_EXT.match(ext):
        raise ValueError(f"unsafe extension: {ext!r}")
    return ext


def original_key(sha256: str, ext: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{64}", sha256):
        raise ValueError("sha256 must be 64 lowercase hex characters")
    return f"originals/sha256/{sha256[:2]}/{sha256[2:4]}/{sha256}.{_ext(ext)}"


def optimized_key(resource_id: str, run_id: str, ext: str) -> str:
    return f"derived/{resource_id}/optimized/{run_id}.{_ext(ext)}"


def variant_key(resource_id: str, run_id: str, variant: str, ext: str) -> str:
    variant = re.sub(r"[^a-z0-9_-]", "-", variant.lower())
    return f"derived/{resource_id}/variants/{run_id}-{variant}.{_ext(ext)}"


def thumbnail_key(resource_id: str, name: str) -> str:
    name = re.sub(r"[^a-z0-9_-]", "-", name.lower())
    return f"derived/{resource_id}/thumbs/{name}.webp"


def page_render_key(resource_id: str, file_id: str, page: int, width: int) -> str:
    return f"derived/{resource_id}/pages/{file_id}/p{page:05d}-w{width}.webp"


def page_render_prefix(resource_id: str) -> str:
    return f"derived/{resource_id}/pages"


def ocr_data_key(resource_id: str, page: int, extraction_id: str) -> str:
    return f"derived/{resource_id}/ocr/p{page:05d}-{extraction_id}.json"


def layout_key(resource_id: str, name: str) -> str:
    name = re.sub(r"[^a-z0-9_-]", "-", name.lower())
    return f"derived/{resource_id}/layout/{name}.json"


def preview_pdf_key(resource_id: str, name: str) -> str:
    name = re.sub(r"[^a-z0-9_-]", "-", name.lower())
    return f"derived/{resource_id}/preview/{name}.pdf"


def export_key(export_id: str, name: str) -> str:
    name = re.sub(r"[^a-z0-9_.-]", "-", name.lower())
    return f"exports/{export_id}/{name}"


def staging_key(upload_id: str) -> str:
    return f"staging/uploads/{upload_id}.part"
