"""Document text normalization.

raw text  ->  cleaned text   (this module; raw text is never modified in place)

Removes: repeated running headers/footers, page-number lines, decorative noise lines,
soft hyphens and end-of-line hyphenation, broken line wraps inside prose paragraphs,
excess whitespace, zero-width characters and typographic ligatures.

Preserves: mathematical symbols, Greek letters, super/subscripts (no NFKC folding, so
x² stays x²), units, chemical formulas, equations, tables, numbered questions, answer
options, list items and ZWNJ/ZWJ (meaningful in Urdu). Attribution lines (copyright,
publisher) that repeat in margins are removed from page text but reported, so exports
can carry them at document level.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field

from app.processing.text.lines import (
    RE_ROMAN_PAGE,
    classify_line,
    is_heading_text,
    is_noise_line,
    is_page_number_line,
    margin_signature,
)

LIGATURES = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "st",
    "\ufb06": "st",
}
SPACE_LIKE = {"\u00a0", "\u2007", "\u202f", "\u2009", "\u200a", "\u2002", "\u2003", "\u3000"}
ZERO_WIDTH_REMOVE = {"\u200b", "\ufeff", "\u2060", "\u180e"}
ATTRIBUTION_MARKERS = (
    "©",
    "copyright",
    "all rights reserved",
    "published by",
    "publisher",
    "textbook board",
    "printed by",
)
MARGIN_LINES = 2
TERMINAL = ".!?:;"


@dataclass
class CleaningReport:
    removed_headers: list[str] = field(default_factory=list)
    removed_footers: list[str] = field(default_factory=list)
    attribution: list[str] = field(default_factory=list)
    page_numbers_removed: int = 0
    noise_lines_removed: int = 0
    hyphenations_joined: int = 0
    lines_joined: int = 0
    characters_normalized: int = 0

    def as_dict(self) -> dict[str, object]:
        return {
            "removed_headers": self.removed_headers,
            "removed_footers": self.removed_footers,
            "attribution": self.attribution,
            "page_numbers_removed": self.page_numbers_removed,
            "noise_lines_removed": self.noise_lines_removed,
            "hyphenations_joined": self.hyphenations_joined,
            "lines_joined": self.lines_joined,
            "characters_normalized": self.characters_normalized,
        }


def normalize_characters(text: str) -> tuple[str, int]:
    """NFC-normalize and fix typographic artifacts. Returns (text, changed_count)."""
    text = unicodedata.normalize("NFC", text)
    out: list[str] = []
    changed = 0
    for ch in text:
        if ch in LIGATURES:
            out.append(LIGATURES[ch])
            changed += 1
        elif ch in SPACE_LIKE:
            out.append(" ")
            changed += 1
        elif ch in ZERO_WIDTH_REMOVE or ch == "\u00ad":
            changed += 1
        elif ch in "\r\f\v":
            out.append("\n")
            changed += 1
        elif ch == "\t":
            out.append("\t")
        elif unicodedata.category(ch) == "Cc" and ch != "\n":
            changed += 1
        else:
            out.append(ch)
    return "".join(out), changed


def _content_lines(text: str) -> list[str]:
    return [line for line in text.split("\n") if line.strip()]


def detect_repeated_margins(pages: list[str]) -> tuple[set[str], set[str]]:
    """Find header/footer signatures that repeat across pages.

    A margin line is a running header/footer when its signature appears in the first or
    last lines of at least 3 pages and either on >= 40% of pages or densely within a
    window (chapter-specific running heads).
    """
    if len(pages) < 3:
        return set(), set()
    header_hits: dict[str, list[int]] = defaultdict(list)
    footer_hits: dict[str, list[int]] = defaultdict(list)
    for index, text in enumerate(pages):
        lines = _content_lines(text)
        for line in lines[:MARGIN_LINES]:
            sig = margin_signature(line)
            if sig and len(line.strip()) <= 120:
                header_hits[sig].append(index)
        for line in lines[-MARGIN_LINES:]:
            sig = margin_signature(line)
            if sig and len(line.strip()) <= 120:
                footer_hits[sig].append(index)

    def repeated(hits: dict[str, list[int]]) -> set[str]:
        result: set[str] = set()
        total = len(pages)
        for sig, indices in hits.items():
            unique = sorted(set(indices))
            if len(unique) < 3 or sig == "#":
                continue
            if len(unique) >= max(3, int(total * 0.4)):
                result.add(sig)
                continue
            # dense within any 8-page window
            for i in range(len(unique)):
                window = [p for p in unique[i:] if p - unique[i] < 8]
                if len(window) >= 4:
                    result.add(sig)
                    break
        return result

    return repeated(header_hits), repeated(footer_hits)


def _is_attribution(line: str) -> bool:
    lowered = line.lower()
    return any(marker in lowered for marker in ATTRIBUTION_MARKERS)


def _strip_margins(
    lines: list[str],
    header_sigs: set[str],
    footer_sigs: set[str],
    report: CleaningReport,
    seen: set[str],
) -> list[str]:
    """Remove running heads/feet and page numbers from the page margins.

    The first occurrence of each repeated margin line in the document is kept (it is often
    the real chapter heading, or the attribution notice); later repeats are removed.
    """
    content_idx = [i for i, line in enumerate(lines) if line.strip()]
    if not content_idx:
        return lines
    remove: set[int] = set()
    margins = [(i, "header") for i in content_idx[:MARGIN_LINES]] + [
        (i, "footer") for i in content_idx[-MARGIN_LINES:]
    ]
    for i, position in margins:
        if i in remove:
            continue
        line = lines[i]
        sig = margin_signature(line)
        sigs = header_sigs if position == "header" else footer_sigs
        if sig in sigs:
            if sig not in seen:
                seen.add(sig)
                continue
            remove.add(i)
            if _is_attribution(line):
                if line.strip() not in report.attribution:
                    report.attribution.append(line.strip())
            elif position == "header":
                report.removed_headers.append(line.strip())
            else:
                report.removed_footers.append(line.strip())
        elif is_page_number_line(line) or (RE_ROMAN_PAGE.match(line) and len(content_idx) > 3):
            remove.add(i)
            report.page_numbers_removed += 1
    return [line for i, line in enumerate(lines) if i not in remove]


_HYPHEN_BREAK = re.compile(r"([A-Za-z]{2,})-$")


def _join_paragraph(lines: list[str], report: CleaningReport) -> list[str]:
    """Join wrapped prose lines inside one paragraph block; keep structural lines."""
    out: list[str] = []
    for raw in lines:
        line = raw.rstrip()
        kind = classify_line(line)
        if kind == "table":
            out.append(line)
            continue
        line = re.sub(r"[ ]{2,}", " ", line.strip())
        if not out:
            out.append(line)
            continue
        prev = out[-1]
        prev_kind = classify_line(prev)
        can_join = (
            kind == "prose"
            and prev_kind in {"prose", "list"}
            and not prev.endswith(":")
            and not (prev_kind == "list" and prev[-1:] in TERMINAL)
            and not is_heading_text(prev)
            and not is_heading_text(line)
        )
        if can_join:
            match = _HYPHEN_BREAK.search(prev)
            if match and line[:1].islower():
                out[-1] = prev[:-1] + line
                report.hyphenations_joined += 1
            else:
                out[-1] = prev + " " + line
            report.lines_joined += 1
        else:
            out.append(line)
    return out


def clean_page_text(
    text: str,
    *,
    header_sigs: set[str] | None = None,
    footer_sigs: set[str] | None = None,
    seen_margins: set[str] | None = None,
) -> tuple[str, CleaningReport]:
    report = CleaningReport()
    text, changed = normalize_characters(text)
    report.characters_normalized = changed
    lines = text.split("\n")
    lines = _strip_margins(
        lines,
        header_sigs or set(),
        footer_sigs or set(),
        report,
        seen_margins if seen_margins is not None else set(),
    )

    kept: list[str] = []
    for line in lines:
        if is_noise_line(line):
            report.noise_lines_removed += 1
            continue
        kept.append(line)

    # Paragraph blocks are separated by blank lines in raw extraction output.
    blocks: list[list[str]] = []
    current: list[str] = []
    for line in kept:
        if line.strip():
            current.append(line)
        elif current:
            blocks.append(current)
            current = []
    if current:
        blocks.append(current)

    cleaned_blocks = ["\n".join(_join_paragraph(block, report)) for block in blocks]
    cleaned = "\n\n".join(block for block in cleaned_blocks if block.strip())
    return cleaned.strip(), report


def clean_document(pages: list[str]) -> list[tuple[str, CleaningReport]]:
    """Clean every page using document-wide header/footer detection."""
    normalized = [normalize_characters(p)[0] for p in pages]
    header_sigs, footer_sigs = detect_repeated_margins(normalized)
    seen: set[str] = set()
    return [
        clean_page_text(page, header_sigs=header_sigs, footer_sigs=footer_sigs, seen_margins=seen)
        for page in pages
    ]


# ------------------------------------------------------------- text quality


def text_layer_quality(text: str) -> float:
    """Estimate whether a PDF text layer is usable (1.0 good, 0.0 garbage).

    Garbled layers (broken font encodings, common in PDFs exported from InPage or with
    custom symbol fonts) show many replacement/private-use characters or implausible
    Latin-1 accented letter soup instead of words.
    """
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    bad = 0
    accented = 0
    letters = 0
    for c in chars:
        code = ord(c)
        if (
            c == "\ufffd"
            or 0xE000 <= code <= 0xF8FF
            or unicodedata.category(c) in {"Cc", "Co", "Cn"}
        ):
            bad += 1
        if c.isalpha():
            letters += 1
            if 0x00C0 <= code <= 0x024F:
                accented += 1
    score = 1.0 - bad / len(chars)
    if letters >= 20 and accented / letters > 0.3:
        score *= 0.3
    tokens = re.findall(r"\w+", text)
    if len(tokens) >= 10:
        latin_tokens = [t for t in tokens if re.fullmatch(r"[A-Za-z]+", t)]
        if len(latin_tokens) >= 10:
            vowelless = sum(
                1 for t in latin_tokens if len(t) > 3 and not re.search(r"[aeiouyAEIOUY]", t)
            )
            if vowelless / len(latin_tokens) > 0.4:
                score *= 0.5
    return round(max(0.0, min(1.0, score)), 3)


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))
