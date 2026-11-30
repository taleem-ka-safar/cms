"""Export format builders (pure functions over plain dicts)."""

from __future__ import annotations

import csv
import html
import io
import json
import re
from typing import Any

LETTERS = "ABCDEF"


def to_json(data: Any) -> bytes:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str).encode("utf-8")


def _csv(rows: list[list[Any]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, quoting=csv.QUOTE_MINIMAL)
    for row in rows:
        writer.writerow(["" if v is None else _csv_safe(v) for v in row])
    # UTF-8 BOM so Excel opens Urdu text and symbols correctly.
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")


def _csv_safe(value: Any) -> str:
    text = str(value)
    # Prevent spreadsheet formula injection from generated text.
    if text[:1] in {"=", "+", "-", "@"} and not re.fullmatch(r"[-+]?\d+(\.\d+)?", text):
        return "'" + text
    return text


# --------------------------------------------------------------------- MCQs

MCQ_COLUMNS = [
    "id", "question", "option_a", "option_b", "option_c", "option_d", "option_e", "option_f",
    "correct_answer", "explanation", "difficulty", "question_type", "cognitive_level", "subject",
    "chapter", "topic", "subtopic", "source_pages", "status", "quality_score", "source_quote",
]  # fmt: skip


def mcq_row(m: dict[str, Any]) -> list[Any]:
    options = list(m.get("options") or []) + [""] * 6
    return [
        m.get("id"), m.get("question"), *options[:6], LETTERS[int(m.get("correct_index", 0))],
        m.get("explanation"), m.get("difficulty"), m.get("question_type"), m.get("cognitive_level"),
        m.get("subject"), m.get("chapter"), m.get("topic"), m.get("subtopic"),
        ", ".join(str(p) for p in m.get("source_pages") or []), m.get("status"), m.get("quality_score"),
        m.get("source_quote"),
    ]  # fmt: skip


def mcqs_csv(mcqs: list[dict[str, Any]]) -> bytes:
    return _csv([MCQ_COLUMNS] + [mcq_row(m) for m in mcqs])


def mcqs_xlsx(mcqs: list[dict[str, Any]]) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.title = "MCQs"
    sheet.append(MCQ_COLUMNS)
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for m in mcqs:
        sheet.append([_csv_safe(v) if isinstance(v, str) else v for v in mcq_row(m)])
    widths = {"B": 60, "C": 28, "D": 28, "E": 28, "F": 28, "J": 60, "U": 50}
    for column, width in widths.items():
        sheet.column_dimensions[column].width = width
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    sheet.freeze_panes = "A2"
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def mcqs_markdown(mcqs: list[dict[str, Any]], title: str, *, answer_key: bool = True) -> str:
    lines = [f"# {title}", ""]
    for i, m in enumerate(mcqs, start=1):
        lines.append(f"**{i}. {m['question']}**")
        lines.append("")
        for j, option in enumerate(m.get("options") or []):
            lines.append(f"- ({LETTERS[j]}) {option}")
        meta = f"{m.get('difficulty', '')} · {m.get('question_type', '')}".strip(" ·")
        if meta:
            lines += [
                "",
                f"_{meta}; source pages: {', '.join(str(p) for p in m.get('source_pages') or []) or 'n/a'}_",
            ]
        lines.append("")
    if answer_key:
        lines += ["## Answer key", ""]
        for i, m in enumerate(mcqs, start=1):
            lines.append(
                f"{i}. **{LETTERS[int(m.get('correct_index', 0))]}**: {m.get('explanation', '')}"
            )
    return "\n".join(lines).strip() + "\n"


# -------------------------------------------------------------- flashcards


def flashcards_csv(cards: list[dict[str, Any]]) -> bytes:
    rows: list[list[Any]] = [
        ["id", "front", "back", "topic", "difficulty", "source_pages", "status"]
    ]
    for c in cards:
        rows.append(
            [c.get("id"), c.get("front"), c.get("back"), c.get("topic"), c.get("difficulty"),
             ", ".join(str(p) for p in c.get("source_pages") or []), c.get("status")]
        )  # fmt: skip
    return _csv(rows)


# ------------------------------------------------------------------- text


def text_plain(pages: list[dict[str, Any]], field: str = "text") -> str:
    parts = []
    for page in pages:
        parts.append(f"===== {page.get('unit', 'page').title()} {page['page_number']} =====")
        parts.append(page.get(field) or "")
        parts.append("")
    return "\n".join(parts)


def text_markdown(title: str, pages: list[dict[str, Any]]) -> str:
    lines = [f"# {title}", ""]
    for page in pages:
        lines += [
            f"## {page.get('unit', 'page').title()} {page['page_number']}",
            "",
            page.get("text") or "_(no text)_",
            "",
        ]
    return "\n".join(lines)


# ------------------------------------------------------- markdown -> HTML

_INLINE = [
    (re.compile(r"\*\*(.+?)\*\*"), r"<b>\1</b>"),
    (re.compile(r"(?<![\w*])_(.+?)_(?![\w*])"), r"<i>\1</i>"),
    (re.compile(r"`(.+?)`"), r"<code>\1</code>"),
]


def _inline(text: str) -> str:
    out = html.escape(text)
    for pattern, replacement in _INLINE:
        out = pattern.sub(replacement, out)
    return out


def markdown_to_html(markdown: str) -> str:
    """Small converter for the markdown produced by this application (headings, lists,
    checklists, tables, paragraphs). Math stays as LaTeX text in PDFs."""
    out: list[str] = []
    list_type: str | None = None
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            out.append("<p>" + _inline(" ".join(paragraph)) + "</p>")
            paragraph.clear()

    def close_list() -> None:
        nonlocal list_type
        if list_type:
            out.append(f"</{list_type}>")
            list_type = None

    for raw in markdown.splitlines():
        line = raw.rstrip()
        heading = re.match(r"^(#{1,4})\s+(.*)$", line)
        bullet = re.match(r"^\s*[-*]\s+(?:\[[ x]\]\s+)?(.*)$", line)
        numbered = re.match(r"^\s*\d+[.)]\s+(.*)$", line)
        if heading:
            flush_paragraph()
            close_list()
            level = len(heading.group(1))
            out.append(f"<h{level}>{_inline(heading.group(2))}</h{level}>")
        elif bullet or numbered:
            flush_paragraph()
            wanted = "ul" if bullet else "ol"
            if list_type != wanted:
                close_list()
                out.append(f"<{wanted}>")
                list_type = wanted
            item = (bullet or numbered).group(1)  # type: ignore[union-attr]
            out.append(f"<li>{_inline(item)}</li>")
        elif line.startswith("|") and line.endswith("|"):
            flush_paragraph()
            close_list()
            if re.fullmatch(r"\|[\s\-:|]+\|", line):
                continue
            cells = [c.strip() for c in line.strip("|").split("|")]
            out.append(
                "<table><tr>" + "".join(f"<td>{_inline(c)}</td>" for c in cells) + "</tr></table>"
            )
        elif not line.strip():
            flush_paragraph()
            close_list()
        else:
            close_list()
            paragraph.append(line.strip())
    flush_paragraph()
    close_list()
    return "\n".join(out)


PDF_CSS = """
body { font-family: sans-serif; font-size: 10pt; line-height: 1.4; color: #111; }
h1 { font-size: 17pt; margin: 0 0 8pt 0; }
h2 { font-size: 13pt; margin: 12pt 0 4pt 0; }
h3 { font-size: 11pt; margin: 10pt 0 3pt 0; }
p { margin: 0 0 6pt 0; }
li { margin: 0 0 2pt 0; }
td { border: 0.5pt solid #999; padding: 2pt 4pt; font-size: 9pt; }
.meta { color: #555; font-size: 8.5pt; }
.question { margin: 8pt 0 2pt 0; font-weight: bold; }
"""


def html_to_pdf(body_html: str, *, title: str) -> bytes:
    """Lay out HTML into an A4 PDF using PyMuPDF's Story engine."""
    import pymupdf

    from app.processing.pdf.engine import PDF_LOCK

    document_html = f"<html><body><h1>{html.escape(title)}</h1>{body_html}</body></html>"
    buffer = io.BytesIO()
    with PDF_LOCK:
        story = pymupdf.Story(html=document_html, user_css=PDF_CSS)
        writer = pymupdf.DocumentWriter(buffer)
        mediabox = pymupdf.paper_rect("a4")
        where = pymupdf.Rect(mediabox.x0 + 48, mediabox.y0 + 56, mediabox.x1 - 48, mediabox.y1 - 56)
        more = True
        pages = 0
        while more and pages < 2000:
            device = writer.begin_page(mediabox)
            more, _filled = story.place(where)
            story.draw(device)
            writer.end_page()
            pages += 1
        writer.close()
    return buffer.getvalue()


def mcqs_pdf(mcqs: list[dict[str, Any]], title: str) -> bytes:
    parts: list[str] = []
    for i, m in enumerate(mcqs, start=1):
        parts.append(f"<p class='question'>{i}. {html.escape(m['question'])}</p><ol type='A'>")
        parts += [f"<li>{html.escape(o)}</li>" for o in m.get("options") or []]
        parts.append("</ol>")
    parts.append("<h2>Answer key</h2><ol>")
    for m in mcqs:
        letter = LETTERS[int(m.get("correct_index", 0))]
        parts.append(f"<li><b>{letter}</b>: {html.escape(m.get('explanation') or '')}</li>")
    parts.append("</ol>")
    return html_to_pdf("".join(parts), title=title)


def content_pdf(items: list[dict[str, Any]], title: str) -> bytes:
    body = []
    for item in items:
        body.append(markdown_to_html(item.get("body_markdown") or ""))
        pages = ", ".join(str(p) for p in item.get("source_pages") or [])
        body.append(
            f"<p class='meta'>Status: {html.escape(str(item.get('status')))}; source pages: {pages or 'n/a'}</p>"
        )
    return html_to_pdf("".join(body), title=title)
