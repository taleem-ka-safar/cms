"""PyMuPDF access layer.

PyMuPDF is not thread-safe, so every call in the (multi-threaded) API process goes
through `PDF_LOCK`. Worker processes are single-threaded and also take the lock, which is
cheap when uncontended.

Licensing: PyMuPDF is AGPL-3.0 (commercial licences available from Artifex). It is used
here in an internal, non-distributed admin tool. All PyMuPDF usage is confined to
`app.processing.pdf`, so it can be replaced (e.g. pypdfium2 + pikepdf) without touching
the rest of the system. See ARCHITECTURE.md.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any

import pymupdf

from app.core.errors import PermanentError

PDF_LOCK = threading.RLock()

with suppress(Exception):  # keep MuPDF from writing to stderr; we collect warnings instead
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)


class PdfOpenError(PermanentError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message, details={"code": code})
        self.code = code


def mupdf_version() -> str:
    return f"PyMuPDF {pymupdf.VersionBind} (MuPDF {pymupdf.VersionFitz})"


def collect_warnings() -> list[str]:
    try:
        text = pymupdf.TOOLS.mupdf_warnings(reset=True)
    except Exception:  # pragma: no cover
        return []
    return [line for line in (text or "").splitlines() if line.strip()][:50]


def open_pdf(path: Path, *, password: str | None = None) -> Any:
    """Open a PDF, raising PdfOpenError with a user-facing reason on failure."""
    try:
        doc = pymupdf.open(path)
    except Exception as exc:  # FileDataError, EmptyFileError, RuntimeError...
        name = type(exc).__name__
        if "Empty" in name:
            raise PdfOpenError("empty_file", "The PDF file is empty.") from exc
        raise PdfOpenError(
            "corrupted_pdf", f"The PDF could not be opened; it appears to be corrupted ({exc})."
        ) from exc
    if not doc.is_pdf:
        doc.close()
        raise PdfOpenError("not_pdf", "The file is not a PDF document.")
    # Owner-password-only PDFs (printing/copy restrictions) open with an empty password.
    if doc.needs_pass and not doc.authenticate(password or ""):
        doc.close()
        raise PdfOpenError(
            "encrypted_pdf",
            "The PDF is password-protected. Remove the password and upload it again.",
        )
    if doc.page_count == 0:
        doc.close()
        raise PdfOpenError("no_pages", "The PDF has no pages.")
    return doc


@contextmanager
def pdf_document(path: Path) -> Iterator[Any]:
    with PDF_LOCK:
        doc = open_pdf(path)
        try:
            yield doc
        finally:
            doc.close()
