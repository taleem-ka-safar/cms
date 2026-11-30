from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image

from app.processing.pdf.engine import PDF_LOCK, open_pdf

MAX_RENDER_PIXELS = 60_000_000


def page_to_image(
    page: Any, *, dpi: int | None = None, width: int | None = None, gray: bool = False
) -> Image.Image:
    """Render a page (rotation applied) into a Pillow image."""
    rect = page.rect
    if width:
        zoom = width / max(rect.width, 1)
    else:
        zoom = (dpi or 72) / 72
    # Guard against absurd page sizes (posters) exhausting memory.
    pixels = rect.width * zoom * rect.height * zoom
    if pixels > MAX_RENDER_PIXELS:
        zoom *= (MAX_RENDER_PIXELS / pixels) ** 0.5
    colorspace = pymupdf.csGRAY if gray else pymupdf.csRGB
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=colorspace, alpha=False)
    mode = "L" if gray else "RGB"
    return Image.frombytes(mode, (pix.width, pix.height), pix.samples)


def encode_webp(image: Image.Image, *, quality: int = 80) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=quality, method=4)
    return buffer.getvalue()


def render_page_webp(
    path: Path, page_number: int, width: int, *, quality: int = 80
) -> tuple[bytes, int, int]:
    with PDF_LOCK:
        doc = open_pdf(path)
        try:
            if not 1 <= page_number <= doc.page_count:
                raise ValueError(f"page {page_number} out of range 1..{doc.page_count}")
            image = page_to_image(doc.load_page(page_number - 1), width=width)
        finally:
            doc.close()
    return encode_webp(image, quality=quality), image.width, image.height


def render_thumbnail(path: Path, width: int, page_number: int = 1) -> tuple[bytes, int, int]:
    return render_page_webp(path, page_number, width, quality=75)
