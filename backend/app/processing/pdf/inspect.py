"""PDF inspection: metadata, fonts, outline, and per-page classification.

Each page is classified so OCR only runs where it is needed:
  text           usable text layer
  mixed          usable text layer plus large images (figures)
  scanned        no usable text, page is covered by images -> OCR
  unusable_text  a text layer exists but is garbled (broken font encoding) -> OCR
  blank          nothing printed on the page
Pages with no text and no images can still carry text drawn as vector outlines; those are
detected by rendering a tiny preview and measuring ink coverage.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageStat

from app.processing.pdf.engine import PDF_LOCK, collect_warnings, open_pdf
from app.processing.text.normalize import text_layer_quality

QUALITY_THRESHOLD = 0.6


@dataclass
class PageInfo:
    page_number: int
    label: str | None
    width: float
    height: float
    rotation: int
    text_chars: int
    text_quality: float
    image_count: int
    image_coverage: float
    ink_coverage: float | None
    classification: str
    needs_ocr: bool


@dataclass
class FontInfo:
    name: str
    type: str
    embedded: bool
    subset: bool


@dataclass
class PdfInspection:
    page_count: int
    pdf_version: str | None
    encrypted: bool
    metadata: dict[str, Any]
    fonts: list[FontInfo]
    outline: list[tuple[int, str, int]]
    pages: list[PageInfo]
    has_xml_metadata: bool
    embedded_files: int
    is_linearized: bool
    warnings: list[str] = field(default_factory=list)

    @property
    def counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for page in self.pages:
            result[page.classification] = result.get(page.classification, 0) + 1
        return result

    @property
    def ocr_pages(self) -> list[int]:
        return [p.page_number for p in self.pages if p.needs_ocr]

    @property
    def document_type(self) -> str:
        needing = len(self.ocr_pages)
        if needing == 0:
            return "text"
        if needing >= max(1, int(self.page_count * 0.9)):
            return "scanned"
        return "mixed"

    def summary(self) -> dict[str, Any]:
        widths = {round(p.width) for p in self.pages}
        heights = {round(p.height) for p in self.pages}
        orientations = {"portrait" if p.height >= p.width else "landscape" for p in self.pages}
        return {
            "document_type": self.document_type,
            "page_classification": self.counts,
            "ocr_pages": self.ocr_pages,
            "pdf_version": self.pdf_version,
            "encrypted": self.encrypted,
            "fonts_total": len(self.fonts),
            "fonts_embedded": sum(1 for f in self.fonts if f.embedded),
            "fonts_not_embedded": sorted({f.name for f in self.fonts if not f.embedded})[:50],
            "has_outline": bool(self.outline),
            "outline_entries": len(self.outline),
            "uniform_page_size": len(widths) == 1 and len(heights) == 1,
            "orientation": sorted(orientations),
            "images_total": sum(p.image_count for p in self.pages),
            "embedded_files": self.embedded_files,
            "is_linearized": self.is_linearized,
            "warnings": self.warnings,
        }

    def as_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["summary"] = self.summary()
        return data


def _image_coverage(page: Any) -> tuple[int, float]:
    try:
        infos = page.get_image_info()
    except Exception:
        return 0, 0.0
    area = abs(page.rect.width * page.rect.height) or 1.0
    covered = 0.0
    for info in infos:
        bbox = pymupdf.Rect(info.get("bbox", (0, 0, 0, 0))) & page.rect
        if not bbox.is_empty:
            covered += abs(bbox.width * bbox.height)
    return len(infos), min(1.0, covered / area)


def _ink_coverage(page: Any) -> float:
    pix = page.get_pixmap(dpi=24, colorspace=pymupdf.csGRAY, alpha=False)
    image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    # fraction of pixels noticeably darker than white
    histogram = image.histogram()
    dark = sum(histogram[:230])
    total = sum(histogram) or 1
    del image
    return dark / total


def classify_page(
    text_chars: int, quality: float, coverage: float, ink: float | None, min_chars: int
) -> tuple[str, bool]:
    if text_chars >= min_chars and quality >= QUALITY_THRESHOLD:
        return ("mixed" if coverage >= 0.5 else "text"), False
    if text_chars >= min_chars and quality < QUALITY_THRESHOLD:
        return "unusable_text", True
    if coverage >= 0.3:
        return "scanned", True
    if text_chars > 0:
        return "text", False
    if ink is not None and ink > 0.01:
        return "scanned", True  # vector-outlined text or drawings with text
    return "blank", False


def inspect_pdf(path: Path, *, min_text_chars: int = 40) -> PdfInspection:
    with PDF_LOCK:
        collect_warnings()
        doc = open_pdf(path)
        try:
            metadata = {k: v for k, v in (doc.metadata or {}).items() if v}
            fonts: dict[tuple[str, str], FontInfo] = {}
            pages: list[PageInfo] = []
            for index in range(doc.page_count):
                page = doc.load_page(index)
                text = page.get_text("text") or ""
                chars = len("".join(text.split()))
                quality = text_layer_quality(text) if chars else 0.0
                image_count, coverage = _image_coverage(page)
                ink = _ink_coverage(page) if chars == 0 and image_count == 0 else None
                classification, needs_ocr = classify_page(
                    chars, quality, coverage, ink, min_text_chars
                )
                try:
                    label = page.get_label() or None
                except Exception:
                    label = None
                pages.append(
                    PageInfo(
                        page_number=index + 1,
                        label=label,
                        width=round(page.rect.width, 2),
                        height=round(page.rect.height, 2),
                        rotation=int(page.rotation or 0),
                        text_chars=chars,
                        text_quality=quality,
                        image_count=image_count,
                        image_coverage=round(coverage, 3),
                        ink_coverage=round(ink, 4) if ink is not None else None,
                        classification=classification,
                        needs_ocr=needs_ocr,
                    )
                )
                try:
                    for font in doc.get_page_fonts(index):
                        # (xref, ext, type, basefont, name, encoding, ...)
                        ext, ftype, basefont = font[1], font[2], font[3] or font[4] or "unknown"
                        key = (basefont, ftype)
                        if key not in fonts:
                            fonts[key] = FontInfo(
                                name=basefont,
                                type=ftype,
                                embedded=ext not in {"n/a", ""},
                                subset="+" in basefont[:8],
                            )
                except Exception:
                    pass
            try:
                outline = [(int(e[0]), str(e[1]), int(e[2])) for e in doc.get_toc(simple=True)]
            except Exception:
                outline = []
            try:
                has_xml = bool(doc.get_xml_metadata())
            except Exception:
                has_xml = False
            try:
                embedded_files = int(doc.embfile_count())
            except Exception:
                embedded_files = 0
            version = None
            fmt = metadata.get("format")
            if isinstance(fmt, str) and fmt.upper().startswith("PDF"):
                version = fmt.split(" ", 1)[-1]
            return PdfInspection(
                page_count=doc.page_count,
                pdf_version=version,
                encrypted=bool(doc.is_encrypted) or bool(metadata.get("encryption")),
                metadata=metadata,
                fonts=list(fonts.values()),
                outline=outline,
                pages=pages,
                has_xml_metadata=has_xml,
                embedded_files=embedded_files,
                is_linearized=bool(getattr(doc, "is_fast_webaccess", False)),
                warnings=collect_warnings(),
            )
        finally:
            doc.close()


def average_brightness(image: Image.Image) -> float:
    return float(ImageStat.Stat(image.convert("L")).mean[0])
