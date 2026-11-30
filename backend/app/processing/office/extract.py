"""DOCX and PPTX text extraction.

DOCX has no fixed pages. Page boundaries are taken from explicit page breaks and from the
`lastRenderedPageBreak` markers Word writes when it last laid out the document; these
units are labelled "page" when such markers exist and "segment" otherwise. Headings come
from paragraph styles (Title, Heading 1..9). Tables are converted to Markdown.

PPTX: one unit per slide, with the slide title as a heading, all text frames (including
grouped shapes), tables, and speaker notes.
"""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from app.core.errors import PermanentError
from app.processing.text.structure import LayoutLine

W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
SEGMENT_TARGET_CHARS = 3500


@dataclass
class OfficeUnit:
    number: int
    text: str
    lines: list[LayoutLine]
    title: str | None = None


@dataclass
class OfficeExtraction:
    unit: str  # page | segment | slide
    units: list[OfficeUnit]
    metadata: dict[str, Any] = field(default_factory=dict)
    image_count: int = 0
    table_count: int = 0
    notes: list[str] = field(default_factory=list)


def _app_properties(path: Path) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(path) as archive:
            if "docProps/app.xml" not in archive.namelist():
                return {}
            root = ElementTree.fromstring(archive.read("docProps/app.xml"))  # noqa: S314 - size-checked OOXML
    except (zipfile.BadZipFile, ElementTree.ParseError, KeyError):
        return {}
    result: dict[str, Any] = {}
    for child in root:
        tag = child.tag.split("}", 1)[-1]
        if tag in {"Pages", "Words", "Characters", "Slides", "Notes", "Application", "AppVersion"}:
            value = (child.text or "").strip()
            result[tag.lower()] = int(value) if value.isdigit() else value
    return result


def _core_properties(core: Any) -> dict[str, Any]:
    fields = ["title", "author", "subject", "keywords", "category", "last_modified_by", "revision"]
    data: dict[str, Any] = {}
    for name in fields:
        value = getattr(core, name, None)
        if value not in (None, ""):
            data[name] = value
    for name in ("created", "modified"):
        value = getattr(core, name, None)
        if value is not None:
            data[name] = value.isoformat()
    return data


def _table_markdown(rows: list[list[str]]) -> str:
    rows = [
        [re.sub(r"\s+", " ", cell).strip() for cell in row]
        for row in rows
        if any(c.strip() for c in row)
    ]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    rows = [r + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(rows[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in rows[1:]]
    return "\n".join(lines)


def _heading_level(style_name: str) -> int | None:
    name = style_name.lower()
    if name == "title":
        return 1
    match = re.match(r"heading\s*(\d)", name)
    return min(int(match.group(1)), 6) if match else None


def extract_docx(path: Path) -> OfficeExtraction:
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:  # pragma: no cover
        raise PermanentError("python-docx is not installed") from exc
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise PermanentError(f"The DOCX file could not be read ({exc}).") from exc

    units: list[list[tuple[str, int | None]]] = [[]]
    saw_page_markers = False
    table_count = 0
    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.split("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            xml = child.xml if hasattr(child, "xml") else ""
            breaks_before = 'w:type="page"' in xml or "lastRenderedPageBreak" in xml
            if breaks_before and units[-1]:
                saw_page_markers = True
                units.append([])
            text = paragraph.text.strip()
            if not text:
                continue
            style = paragraph.style.name if paragraph.style is not None else ""
            units[-1].append((text, _heading_level(style)))
        elif tag == "tbl":
            table = Table(child, document)
            table_count += 1
            rows = [[cell.text for cell in row.cells] for row in table.rows]
            markdown = _table_markdown(rows)
            if markdown:
                units[-1].append((markdown, None))

    # Without layout markers, group content into readable segments at headings.
    if not saw_page_markers:
        flat = [item for unit in units for item in unit]
        units = [[]]
        size = 0
        for text, level in flat:
            if units[-1] and (size >= SEGMENT_TARGET_CHARS or (level == 1 and size > 400)):
                units.append([])
                size = 0
            units[-1].append((text, level))
            size += len(text)

    result_units: list[OfficeUnit] = []
    for index, items in enumerate((u for u in units if u), start=1):
        lines = [
            LayoutLine(text=text, style_level=level, y_ratio=i / max(1, len(items)))
            for i, (text, level) in enumerate(items)
        ]
        text = "\n\n".join(text for text, _ in items)
        result_units.append(OfficeUnit(number=index, text=text, lines=lines))
    if not result_units:
        result_units = [OfficeUnit(number=1, text="", lines=[])]

    metadata = {"core": _core_properties(document.core_properties), "app": _app_properties(path)}
    notes = []
    if not saw_page_markers:
        notes.append(
            "No page layout markers found; text is split into segments, not printed pages."
        )
    return OfficeExtraction(
        unit="page" if saw_page_markers else "segment",
        units=result_units,
        metadata=metadata,
        image_count=len(document.inline_shapes),
        table_count=table_count,
        notes=notes,
    )


def _shape_texts(shape: Any, out: list[str], counters: dict[str, int]) -> None:
    if getattr(shape, "shape_type", None) == 6 and hasattr(shape, "shapes"):  # group
        for child in shape.shapes:
            _shape_texts(child, out, counters)
        return
    if getattr(shape, "has_table", False) and shape.has_table:
        counters["tables"] += 1
        rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
        markdown = _table_markdown(rows)
        if markdown:
            out.append(markdown)
        return
    if getattr(shape, "shape_type", None) == 13:  # picture
        counters["images"] += 1
    if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
        lines = [p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip()]
        if lines:
            out.append("\n".join(lines))


def extract_pptx(path: Path) -> OfficeExtraction:
    try:
        from pptx import Presentation
    except ImportError as exc:  # pragma: no cover
        raise PermanentError("python-pptx is not installed") from exc
    try:
        presentation = Presentation(str(path))
    except Exception as exc:
        raise PermanentError(f"The PPTX file could not be read ({exc}).") from exc

    counters = {"tables": 0, "images": 0}
    units: list[OfficeUnit] = []
    for index, slide in enumerate(presentation.slides, start=1):
        title_shape = slide.shapes.title
        title = (
            title_shape.text.strip()
            if title_shape is not None and title_shape.has_text_frame
            else None
        )
        blocks: list[str] = []
        for shape in slide.shapes:
            if title_shape is not None and shape.shape_id == title_shape.shape_id:
                continue
            _shape_texts(shape, blocks, counters)
        notes = ""
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None:
            notes = slide.notes_slide.notes_text_frame.text.strip()
        parts = (
            ([title] if title else []) + blocks + ([f"Speaker notes:\n{notes}"] if notes else [])
        )
        lines: list[LayoutLine] = []
        if title:
            lines.append(LayoutLine(text=title, style_level=1 if index == 1 else 2, y_ratio=0.05))
        for block in blocks:
            for i, line in enumerate(block.split("\n")):
                lines.append(LayoutLine(text=line, y_ratio=0.2 + 0.6 * i / max(1, len(block))))
        units.append(OfficeUnit(number=index, text="\n\n".join(parts), lines=lines, title=title))
    if not units:
        raise PermanentError("The presentation has no slides.")
    metadata: dict[str, Any] = {
        "core": _core_properties(presentation.core_properties),
        "app": _app_properties(path),
    }
    width = presentation.slide_width
    height = presentation.slide_height
    if width and height:
        metadata["slide_size_pt"] = [round(width / 12700, 1), round(height / 12700, 1)]
    return OfficeExtraction(
        unit="slide",
        units=units,
        metadata=metadata,
        image_count=counters["images"],
        table_count=counters["tables"],
    )
