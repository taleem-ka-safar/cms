"""Text-layer extraction with layout information.

For each page we produce:
* raw text: blocks separated by blank lines, lines by newlines, in reading order
  (two-column layouts are read column by column);
* layout lines (text, font size, bold, vertical position) for structure detection;
* tables (Markdown) detected from ruling lines, inserted in place of their text.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pymupdf

from app.processing.text.structure import LayoutLine

BOLD_FLAG = 16
TEXT_FLAGS = getattr(pymupdf, "TEXT_PRESERVE_WHITESPACE", 1) | getattr(
    pymupdf, "TEXT_MEDIABOX_CLIP", 64
)


@dataclass
class ExtractedPage:
    text: str
    lines: list[LayoutLine]
    tables: list[str] = field(default_factory=list)
    columns: int = 1


@dataclass
class _Block:
    bbox: tuple[float, float, float, float]
    lines: list[tuple[str, float, bool, float]]  # text, size, bold, y0
    table: str | None = None

    @property
    def x0(self) -> float:
        return self.bbox[0]

    @property
    def x1(self) -> float:
        return self.bbox[2]

    @property
    def y0(self) -> float:
        return self.bbox[1]


def _overlap_ratio(
    a: tuple[float, float, float, float], b: tuple[float, float, float, float]
) -> float:
    x0, y0 = max(a[0], b[0]), max(a[1], b[1])
    x1, y1 = min(a[2], b[2]), min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    area = (a[2] - a[0]) * (a[3] - a[1]) or 1.0
    return (x1 - x0) * (y1 - y0) / area


def _reading_order(blocks: list[_Block], page_width: float) -> tuple[list[_Block], int]:
    """Order blocks, reading two-column layouts left column first within each band."""
    if len(blocks) < 4:
        return sorted(blocks, key=lambda b: (round(b.y0, 1), b.x0)), 1
    mid = page_width / 2
    gutter = page_width * 0.04
    left = [b for b in blocks if b.x1 <= mid + gutter]
    right = [b for b in blocks if b.x0 >= mid - gutter]
    spanning = [b for b in blocks if b not in left and b not in right]
    two_columns = len(left) >= 2 and len(right) >= 2 and len(spanning) <= len(blocks) * 0.3
    if not two_columns:
        return sorted(blocks, key=lambda b: (round(b.y0, 1), b.x0)), 1
    ordered: list[_Block] = []
    band: list[_Block] = []
    for block in sorted(blocks, key=lambda b: b.y0):
        if block in spanning:
            ordered.extend(sorted((b for b in band if b in left), key=lambda b: b.y0))
            ordered.extend(sorted((b for b in band if b not in left), key=lambda b: b.y0))
            band = []
            ordered.append(block)
        else:
            band.append(block)
    ordered.extend(sorted((b for b in band if b in left), key=lambda b: b.y0))
    ordered.extend(sorted((b for b in band if b not in left), key=lambda b: b.y0))
    return ordered, 2


def _find_tables(page: Any) -> list[tuple[tuple[float, float, float, float], str]]:
    try:
        finder = page.find_tables()
    except Exception:
        return []
    tables: list[tuple[tuple[float, float, float, float], str]] = []
    for table in getattr(finder, "tables", []) or []:
        try:
            markdown = table.to_markdown(clean=False)
        except TypeError:
            markdown = table.to_markdown()
        except Exception:
            continue
        rows = getattr(table, "row_count", 0) or markdown.count("\n")
        cols = getattr(table, "col_count", 0) or 2
        if markdown and rows >= 2 and cols >= 2:
            tables.append((tuple(table.bbox), markdown.strip()))  # type: ignore[arg-type]
    return tables


def extract_page(page: Any, *, detect_tables: bool = True) -> ExtractedPage:
    data = page.get_text("dict", flags=TEXT_FLAGS)
    width = float(data.get("width") or page.rect.width or 1)
    height = float(data.get("height") or page.rect.height or 1)
    tables = _find_tables(page) if detect_tables else []

    blocks: list[_Block] = []
    for raw in data.get("blocks", []):
        if raw.get("type") != 0:
            continue
        bbox = tuple(raw.get("bbox", (0, 0, 0, 0)))
        if tables and any(_overlap_ratio(bbox, t_bbox) > 0.6 for t_bbox, _ in tables):  # type: ignore[arg-type]
            continue
        lines: list[tuple[str, float, bool, float]] = []
        for line in raw.get("lines", []):
            spans = line.get("spans", [])
            text = "".join(span.get("text", "") for span in spans)
            if not text.strip():
                continue
            weight = sum(len(span.get("text", "")) for span in spans) or 1
            size = (
                sum(float(span.get("size", 0)) * len(span.get("text", "")) for span in spans)
                / weight
            )
            bold_chars = sum(
                len(span.get("text", ""))
                for span in spans
                if int(span.get("flags", 0)) & BOLD_FLAG
                or "bold" in str(span.get("font", "")).lower()
            )
            lines.append(
                (text.rstrip(), round(size, 2), bold_chars / weight >= 0.6, float(line["bbox"][1]))
            )
        if lines:
            blocks.append(_Block(bbox=bbox, lines=lines))  # type: ignore[arg-type]
    for t_bbox, markdown in tables:
        blocks.append(_Block(bbox=t_bbox, lines=[], table=markdown))

    ordered, columns = _reading_order(blocks, width)
    text_parts: list[str] = []
    layout: list[LayoutLine] = []
    for block in ordered:
        if block.table is not None:
            text_parts.append(block.table)
            continue
        text_parts.append("\n".join(line[0] for line in block.lines))
        for text, size, bold, y0 in block.lines:
            layout.append(
                LayoutLine(text=text, size=size, bold=bold, y_ratio=round(y0 / height, 3))
            )
    return ExtractedPage(
        text="\n\n".join(part for part in text_parts if part.strip()),
        lines=layout,
        tables=[markdown for _, markdown in tables],
        columns=columns,
    )
