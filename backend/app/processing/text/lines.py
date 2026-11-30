"""Line-level classification shared by normalization and structure detection."""

from __future__ import annotations

import re
import unicodedata

MINOR_WORDS = {
    "a",
    "an",
    "the",
    "and",
    "or",
    "of",
    "in",
    "on",
    "for",
    "to",
    "with",
    "by",
    "at",
    "as",
    "vs",
}
MATH_SYMBOLS = set("=+-−×÷*/^√∛∑∏∫∮∂∇∞≈≠≡≤≥<>±∓∝→←↔⇌⇒⇔∈∉⊂⊃∪∩∠⊥∥°′″%‰|·•∘⋅")
GREEK = {chr(c) for c in range(0x0391, 0x03CA)}
SUPERSUB = set("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿ₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓₙ")

RE_BULLET = re.compile(r"^\s*[•▪●○◦■□►▸‣⁃*–—-]\s+\S")
RE_NUMBERED = re.compile(r"^\s*(?:\(?\d{1,3}[.)]|\d{1,3}\.\d{1,3}[.)]?|\(\d{1,3}\))\s+\S")
RE_ROMAN_ITEM = re.compile(r"^\s*\(?(?:i|ii|iii|iv|v|vi|vii|viii|ix|x|xi|xii)[.)]\s+\S", re.I)
RE_OPTION = re.compile(r"^\s*(?:\([a-fA-F]\)|[a-fA-F][.)])\s+\S")
RE_QUESTION = re.compile(
    r"^\s*(?:Q(?:uestion)?\s*\.?\s*\d{1,3}\s*[.):-]?|\d{1,3}\s*[.)])\s+\S", re.I
)
RE_CHAPTER = re.compile(
    r"^\s*(?:chapter|unit|lesson|part|module)\s+(?:\d{1,3}|[ivxlc]{1,6}|one|two|three|four|five|"
    r"six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|"
    r"eighteen|nineteen|twenty)\b",
    re.I,
)
RE_NUMBERED_HEADING = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){1,3})\.?\s+([^\d\s].{1,150})$")
RE_TOC_ENTRY = re.compile(r"^(.{3,}?)(?:\s*\.{2,}\s*|\s{2,}|\t+|\s+)(\d{1,4})\s*$")
RE_PAGE_NUMBER = re.compile(
    r"^\s*(?:(?:page|pg\.?|p\.)\s*)?[-–—(\[]?\s*\d{1,4}\s*[-–—)\]]?\s*$"
    r"|^\s*(?:page\s+)?\d{1,4}\s*(?:of|/)\s*\d{1,4}\s*$",
    re.I,
)
RE_ROMAN_PAGE = re.compile(r"^\s*[ivxlcdm]{1,7}\s*$", re.I)


def is_blank(line: str) -> bool:
    return not line.strip()


def math_ratio(text: str) -> float:
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    mathy = sum(1 for c in chars if c in MATH_SYMBOLS or c in GREEK or c in SUPERSUB)
    return mathy / len(chars)


def looks_like_equation(line: str) -> bool:
    stripped = line.strip()
    if not stripped or len(stripped) > 160:
        return False
    words = re.findall(r"[A-Za-z]{4,}", stripped)
    has_relation = any(sym in stripped for sym in ("=", "≈", "≠", "≤", "≥", "∝", "⇌", "→"))
    if has_relation and len(words) <= 4 and len(stripped) <= 90:
        return True
    return math_ratio(stripped) >= 0.3 and len(words) <= 3


def looks_like_table_row(line: str) -> bool:
    if line.count("|") >= 2 or "\t" in line:
        return True
    cells = [c for c in re.split(r"\s{3,}", line.strip()) if c]
    return len(cells) >= 3 and all(len(c) <= 40 for c in cells)


def is_list_item(line: str) -> bool:
    return bool(
        RE_BULLET.match(line)
        or RE_NUMBERED.match(line)
        or RE_ROMAN_ITEM.match(line)
        or RE_QUESTION.match(line)
    )


def is_option_line(line: str) -> bool:
    return bool(RE_OPTION.match(line))


def is_page_number_line(line: str) -> bool:
    return bool(RE_PAGE_NUMBER.match(line))


def is_noise_line(line: str) -> bool:
    """Lines made only of punctuation/decoration (OCR debris, separators)."""
    stripped = line.strip()
    if not stripped:
        return False
    if any(c.isalnum() for c in stripped):
        return False
    meaningful = MATH_SYMBOLS - {"|", "·", "•", "-", "*"}
    return not any(c in meaningful or c in GREEK for c in stripped)


def is_heading_text(line: str) -> bool:
    """Text-only heading heuristic (used when font information is unavailable)."""
    stripped = line.strip()
    if not stripped or len(stripped) > 120:
        return False
    if RE_CHAPTER.match(stripped) or RE_NUMBERED_HEADING.match(stripped):
        return True
    words = stripped.split()
    if len(words) > 10 or stripped[-1] in ".,;:?!":
        return False
    letters = [c for c in stripped if c.isalpha()]
    if len(letters) < 3:
        return False
    if all(c.isupper() for c in letters):
        return True
    significant = [w for w in words if w.lower() not in MINOR_WORDS]
    if len(words) < 2 or not significant:
        return False
    capitalized = sum(1 for w in significant if w[:1].isupper())
    return capitalized / len(significant) >= 0.75


def classify_line(line: str) -> str:
    if is_blank(line):
        return "blank"
    if is_option_line(line):
        return "option"
    if is_list_item(line):
        return "list"
    if looks_like_table_row(line):
        return "table"
    if looks_like_equation(line):
        return "equation"
    return "prose"


def margin_signature(line: str) -> str:
    """Normalize a margin line so 'Page 12' and 'Page 13' compare equal."""
    text = unicodedata.normalize("NFKC", line).lower()
    text = re.sub(r"\d+", "#", text)
    text = re.sub(r"\b[ivxlcdm]{1,7}\b", "#", text)
    text = re.sub(r"\s+", " ", text).strip(" .-–—|")
    return text
