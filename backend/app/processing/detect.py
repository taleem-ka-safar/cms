"""File type detection from content (magic bytes), never from the filename alone.

The declared extension must agree with the detected content; mismatches are rejected with
an explanation instead of being silently accepted or ignored.
"""

from __future__ import annotations

import zipfile
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_EXTENSIONS: dict[str, str] = {
    "pdf": "pdf",
    "docx": "docx",
    "pptx": "pptx",
    "png": "image",
    "jpg": "image",
    "jpeg": "image",
    "webp": "image",
}

MIME_BY_FORMAT: dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "png": "image/png",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}

EXTENSION_FORMATS: dict[str, str] = {
    "pdf": "pdf",
    "docx": "docx",
    "pptx": "pptx",
    "png": "png",
    "jpg": "jpeg",
    "jpeg": "jpeg",
    "webp": "webp",
}

# Limits protecting against zip bombs in OOXML containers.
MAX_OOXML_UNCOMPRESSED = 1024 * 1024 * 1024  # 1 GiB
MAX_OOXML_RATIO = 200
MAX_OOXML_ENTRIES = 20_000


class DetectionError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class DetectedType:
    format: str  # pdf | docx | pptx | png | jpeg | webp
    kind: str  # pdf | docx | pptx | image
    mime: str
    extension: str  # canonical extension used for storage


def extension_of(filename: str) -> str:
    name = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return name.rsplit(".", 1)[-1].lower() if "." in name else ""


def sniff_format(head: bytes) -> str | None:
    """Identify the container format from the first bytes (>= 16 bytes recommended)."""
    if head.startswith(b"%PDF-"):
        return "pdf"
    # Some PDFs carry junk before the header; the spec allows it within the first 1 KiB.
    if b"%PDF-" in head[:1024]:
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head.startswith(b"\xff\xd8\xff"):
        return "jpeg"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "webp"
    if head.startswith(b"PK\x03\x04"):
        return "zip"
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole2"  # legacy .doc / .ppt / .xls
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if head.startswith((b"II*\x00", b"MM\x00*")):
        return "tiff"
    if head.startswith(b"BM"):
        return "bmp"
    if (
        len(head) >= 12
        and head[4:8] == b"ftyp"
        and head[8:12] in {b"avif", b"avis", b"heic", b"heix", b"mif1"}
    ):
        return "heif"
    stripped = head.lstrip()[:64].lower()
    if stripped.startswith((b"<svg", b"<?xml")) and b"<svg" in head[:2048].lower():
        return "svg"
    if stripped.startswith((b"<!doctype html", b"<html")):
        return "html"
    return None


def _inspect_ooxml(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) > MAX_OOXML_ENTRIES:
                raise DetectionError("suspicious_archive", "The document contains too many parts.")
            total_uncompressed = sum(info.file_size for info in infos)
            total_compressed = sum(info.compress_size for info in infos) or 1
            if total_uncompressed > MAX_OOXML_UNCOMPRESSED or (
                total_uncompressed > 50 * 1024 * 1024
                and total_uncompressed / total_compressed > MAX_OOXML_RATIO
            ):
                raise DetectionError(
                    "suspicious_archive",
                    "The document expands to an unsafe size and was rejected.",
                )
            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names:
                raise DetectionError("unsupported_type", "ZIP archives are not supported.")
            content_types = archive.read("[Content_Types].xml")[:200_000]
    except zipfile.BadZipFile as exc:
        raise DetectionError("corrupted_file", "The document archive is corrupted.") from exc
    if b"wordprocessingml.document.main" in content_types or "word/document.xml" in names:
        return "docx"
    if b"presentationml.presentation.main" in content_types or "ppt/presentation.xml" in names:
        return "pptx"
    if b"spreadsheetml" in content_types:
        raise DetectionError(
            "unsupported_type", "Excel workbooks are not supported. Upload PDF, DOCX or PPTX."
        )
    raise DetectionError("unsupported_type", "Unrecognized Office document type.")


UNSUPPORTED_MESSAGES = {
    "ole2": "Legacy Office formats (.doc, .ppt) are not supported. Save the file as DOCX/PPTX or PDF.",
    "gif": "GIF images are not supported. Use PNG, JPEG or WebP.",
    "tiff": "TIFF images are not supported. Convert to PNG or PDF.",
    "bmp": "BMP images are not supported. Convert to PNG.",
    "heif": "HEIC/AVIF uploads are not supported. Convert to JPEG or PNG.",
    "svg": "SVG files are not accepted (they can contain scripts). Convert to PNG.",
    "html": "HTML files are not supported.",
}


def detect_file(path: Path, filename: str) -> DetectedType:
    """Validate a staged upload. Raises DetectionError with a user-facing message."""
    size = path.stat().st_size
    if size == 0:
        raise DetectionError("empty_file", "The file is empty.")
    ext = extension_of(filename)
    if ext not in SUPPORTED_EXTENSIONS:
        shown = f".{ext}" if ext else "(no extension)"
        raise DetectionError(
            "unsupported_type",
            f"File type {shown} is not supported. Supported: PDF, DOCX, PPTX, PNG, JPG, JPEG, WebP.",
        )
    with path.open("rb") as handle:
        head = handle.read(2048)
    fmt = sniff_format(head)
    if fmt == "zip":
        fmt = _inspect_ooxml(path)
    if fmt in UNSUPPORTED_MESSAGES:
        raise DetectionError("unsupported_type", UNSUPPORTED_MESSAGES[fmt])
    if fmt is None:
        raise DetectionError(
            "unrecognized_content",
            f"The content of this .{ext} file could not be recognized. It may be corrupted.",
        )
    expected = EXTENSION_FORMATS[ext]
    if fmt != expected:
        raise DetectionError(
            "extension_mismatch",
            f"The file is named .{ext} but its content is {fmt.upper()}. Rename it or re-export it.",
        )
    kind = SUPPORTED_EXTENSIONS[ext]
    canonical_ext = "jpg" if fmt == "jpeg" else fmt
    return DetectedType(format=fmt, kind=kind, mime=MIME_BY_FORMAT[fmt], extension=canonical_ext)
