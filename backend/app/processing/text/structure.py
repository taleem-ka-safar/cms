"""Document structure detection: chapters, sections, subsections with page ranges.

Signals, strongest first:
1. Explicit structure: PDF outline (bookmarks), DOCX heading styles, PPTX slide titles.
2. Typography: font size relative to body text, bold, position near the top of a page.
3. Text patterns: "Chapter 3", "Unit IV", numbered headings "3.2 Vector Addition".

Table-of-contents pages are excluded from heading detection. Running headers that repeat
across pages are ignored. Every section keeps a page range so generated content can be
traced to source pages.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

from app.processing.text.lines import (
    RE_CHAPTER,
    RE_NUMBERED_HEADING,
    RE_TOC_ENTRY,
    margin_signature,
)


@dataclass
class LayoutLine:
    text: str
    size: float | None = None
    bold: bool = False
    y_ratio: float | None = None  # 0 = top of page, 1 = bottom
    style_level: int | None = None  # explicit heading level (DOCX/PPTX)


@dataclass
class PageLayout:
    page_number: int
    lines: list[LayoutLine]


@dataclass
class OutlineEntry:
    level: int
    title: str
    page: int


@dataclass
class DetectedSection:
    title: str
    level: int
    kind: str
    start_page: int
    end_page: int
    source: str
    confidence: float
    number: str | None = None
    parent_index: int | None = None
    detection: dict[str, object] = field(default_factory=dict)


@dataclass
class _Heading:
    page: int
    title: str
    level: int
    number: str | None
    score: float
    y_ratio: float | None
    size: float | None
    reasons: list[str]


def _clean_title(text: str) -> str:
    text = re.sub(r"\s+", " ", text).strip(" .:-–—\t")
    return text[:300]


def _kind_for_level(level: int, *, has_chapters: bool) -> str:
    if level <= 1:
        return "chapter" if has_chapters else "section"
    if level == 2:
        return "section"
    return "subsection"


def _assign_end_pages(headings: list[_Heading], last_page: int) -> list[int]:
    ends: list[int] = []
    for i, heading in enumerate(headings):
        end = last_page
        for later in headings[i + 1 :]:
            if later.level <= heading.level:
                starts_at_top = later.y_ratio is None or later.y_ratio <= 0.15
                end = later.page - 1 if starts_at_top and later.page > heading.page else later.page
                break
        ends.append(max(heading.page, end))
    return ends


def _parents(levels: list[int]) -> list[int | None]:
    parents: list[int | None] = []
    stack: list[tuple[int, int]] = []  # (level, index)
    for index, level in enumerate(levels):
        while stack and stack[-1][0] >= level:
            stack.pop()
        parents.append(stack[-1][1] if stack else None)
        stack.append((level, index))
    return parents


# ---------------------------------------------------------------- outline


def sections_from_outline(entries: list[OutlineEntry], page_count: int) -> list[DetectedSection]:
    valid = [e for e in entries if e.title.strip() and 1 <= e.page <= page_count and e.level >= 1]
    if len(valid) < 2:
        return []
    min_level = min(e.level for e in valid)
    headings = [
        _Heading(
            page=e.page,
            title=_clean_title(e.title),
            level=min(e.level - min_level + 1, 4),
            number=None,
            score=1.0,
            y_ratio=None,
            size=None,
            reasons=["pdf_outline"],
        )
        for e in valid
    ]
    has_chapters = (
        any(RE_CHAPTER.match(h.title) for h in headings)
        or sum(1 for h in headings if h.level == 1) >= 2
    )
    ends = _assign_end_pages(headings, page_count)
    parents = _parents([h.level for h in headings])
    return [
        DetectedSection(
            title=h.title,
            level=h.level,
            kind=_kind_for_level(h.level, has_chapters=has_chapters),
            start_page=h.page,
            end_page=end,
            source="pdf_outline",
            confidence=0.95,
            parent_index=parent,
            detection={"reasons": h.reasons},
        )
        for h, end, parent in zip(headings, ends, parents, strict=True)
    ]


# --------------------------------------------------------------- heuristic


def _body_size(pages: list[PageLayout]) -> float | None:
    weights: Counter[float] = Counter()
    for page in pages:
        for line in page.lines:
            if line.size:
                weights[round(line.size * 2) / 2] += len(line.text.strip())
    if not weights:
        return None
    return weights.most_common(1)[0][0]


def is_toc_page(page: PageLayout) -> bool:
    lines = [ln.text.strip() for ln in page.lines if ln.text.strip()]
    if len(lines) < 5:
        return False
    if any(re.search(r"\b(contents|table of contents|فہرست)\b", ln, re.I) for ln in lines[:4]):
        return True
    toc_like = sum(1 for ln in lines if RE_TOC_ENTRY.match(ln) and not ln.strip().isdigit())
    return toc_like / len(lines) >= 0.5


def _repeated_signatures(pages: list[PageLayout]) -> set[str]:
    counts: Counter[str] = Counter()
    for page in pages:
        seen = {margin_signature(ln.text) for ln in page.lines[:3] + page.lines[-3:]}
        counts.update(sig for sig in seen if sig)
    threshold = max(3, int(len(pages) * 0.3))
    return {sig for sig, n in counts.items() if n >= threshold}


def _heading_candidate(line: LayoutLine, body: float | None) -> _Heading | None:
    text = _clean_title(line.text)
    if len(text) < 2 or len(text) > 150:
        return None
    words = text.split()
    letters = sum(1 for c in text if c.isalpha())
    if letters < 2 or letters / max(1, len(text.replace(" ", ""))) < 0.45:
        return None
    reasons: list[str] = []
    score = 0.0
    level: int | None = None
    number: str | None = None

    if line.style_level is not None:
        return _Heading(
            0, text, max(1, min(line.style_level, 4)), None, 1.0, line.y_ratio, line.size, ["style"]
        )

    chapter = RE_CHAPTER.match(text)
    numbered = RE_NUMBERED_HEADING.match(text)
    ratio = (line.size / body) if (line.size and body) else 1.0

    if chapter:
        level, score = 1, score + 0.6
        reasons.append("chapter_pattern")
        number_match = re.search(r"(\d+|[ivxlc]+)\b", text[chapter.start() :], re.I)
        number = number_match.group(1) if number_match else None
    elif numbered:
        number = numbered.group(1)
        level = min(number.count(".") + 1, 4)
        score += 0.4
        reasons.append("numbered_heading")

    if ratio >= 1.6:
        score += 0.5
        reasons.append("large_font")
    elif ratio >= 1.25:
        score += 0.35
        reasons.append("larger_font")
    elif ratio >= 1.08 and line.bold:
        score += 0.25
        reasons.append("bold_larger")
    elif line.bold and len(words) <= 8:
        score += 0.15
        reasons.append("bold")

    ends_like_sentence = text.endswith((".", ",", ";")) and not numbered
    if ends_like_sentence or len(words) > 14:
        score -= 0.4
    if line.y_ratio is not None and line.y_ratio <= 0.25 and score > 0:
        score += 0.1
        reasons.append("top_of_page")

    # Without typography, plain text needs a structural pattern to count as heading.
    threshold = 0.45 if body else 0.4
    if score < threshold:
        return None
    return _Heading(
        0, text, level or 0, number, round(min(score, 1.0), 2), line.y_ratio, line.size, reasons
    )


def detect_sections(
    pages: list[PageLayout],
    *,
    outline: list[OutlineEntry] | None = None,
    page_count: int | None = None,
    fallback_title: str = "Full document",
) -> list[DetectedSection]:
    total = page_count or (max((p.page_number for p in pages), default=0))
    if total <= 0:
        return []

    if outline:
        from_outline = sections_from_outline(outline, total)
        if from_outline:
            return from_outline

    body = _body_size(pages)
    repeated = _repeated_signatures(pages) if len(pages) >= 4 else set()
    headings: list[_Heading] = []
    for page in pages:
        if is_toc_page(page):
            continue
        lines = page.lines
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.style_level is None and margin_signature(line.text) in repeated:
                i += 1
                continue
            candidate = _heading_candidate(line, body)
            if candidate is None:
                i += 1
                continue
            candidate.page = page.page_number
            # "Chapter 3" followed by a same-size title line -> "Chapter 3: Vectors"
            if i + 1 < len(lines) and "chapter_pattern" in candidate.reasons:
                nxt = lines[i + 1]
                nxt_text = _clean_title(nxt.text)
                same_size = (
                    nxt.size is not None
                    and candidate.size is not None
                    and abs(nxt.size - candidate.size) <= max(1.0, candidate.size * 0.25)
                )
                if (
                    nxt_text
                    and len(nxt_text.split()) <= 10
                    and (same_size or nxt.style_level)
                    and re.fullmatch(
                        r"(?i)(chapter|unit|lesson|part|module)\s+\S+", candidate.title
                    )
                ):
                    candidate.title = f"{candidate.title}: {nxt_text}"
                    i += 1
            headings.append(candidate)
            i += 1

    # Drop consecutive duplicates (same title on adjacent pages).
    deduped: list[_Heading] = []
    for h in headings:
        if (
            deduped
            and deduped[-1].title.lower() == h.title.lower()
            and h.page - deduped[-1].page <= 1
        ):
            continue
        deduped.append(h)
    headings = deduped

    if not headings:
        return [
            DetectedSection(
                title=fallback_title,
                level=1,
                kind="chapter",
                start_page=1,
                end_page=total,
                source="heuristic",
                confidence=0.2,
                detection={"fallback": True, "reason": "no headings detected"},
            )
        ]

    # Level assignment for headings without a pattern-derived level: rank by font size.
    has_chapter_patterns = any("chapter_pattern" in h.reasons for h in headings)
    unlevelled = [h for h in headings if h.level == 0]
    if unlevelled:
        sizes = sorted({round((h.size or 0) * 2) / 2 for h in unlevelled}, reverse=True)
        chapter_sizes = [h.size for h in headings if "chapter_pattern" in h.reasons and h.size]
        chapter_size = min(chapter_sizes) if chapter_sizes else None
        for h in unlevelled:
            rank = sizes.index(round((h.size or 0) * 2) / 2)
            if has_chapter_patterns:
                if chapter_size and h.size and h.size >= chapter_size * 0.95:
                    h.level = 1
                else:
                    h.level = min(2 + rank, 4)
            else:
                h.level = min(1 + rank, 4)

    # Numbered headings under chapters: "3.2" is level 2 whether or not chapters exist.
    levels_present = sorted({h.level for h in headings})
    remap = {lvl: i + 1 for i, lvl in enumerate(levels_present)}
    for h in headings:
        h.level = remap[h.level]

    ends = _assign_end_pages(headings, total)
    parents = _parents([h.level for h in headings])
    has_chapters = has_chapter_patterns or sum(1 for h in headings if h.level == 1) >= 2
    source = "document_styles" if all("style" in h.reasons for h in headings) else "heuristic"
    return [
        DetectedSection(
            title=h.title,
            level=h.level,
            kind=_kind_for_level(h.level, has_chapters=has_chapters),
            start_page=h.page,
            end_page=end,
            source=source,
            confidence=h.score if source == "heuristic" else 0.9,
            number=h.number,
            parent_index=parent,
            detection={"reasons": h.reasons, "font_size": h.size, "body_size": body},
        )
        for h, end, parent in zip(headings, ends, parents, strict=True)
    ]


def layout_from_plain_text(page_number: int, text: str) -> PageLayout:
    """Build a typography-free layout from text (OCR output without line sizes)."""
    lines = [ln for ln in text.split("\n") if ln.strip()]
    total = max(1, len(lines))
    return PageLayout(
        page_number=page_number,
        lines=[LayoutLine(text=ln, y_ratio=i / total) for i, ln in enumerate(lines)],
    )
