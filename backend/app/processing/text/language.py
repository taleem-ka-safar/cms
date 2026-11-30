"""Lightweight script-based language detection (no model download needed).

Distinguishes English, Urdu, Arabic-script text without Urdu letters, and mixed
Urdu/English. Good enough to route OCR language packs and to label content; a statistical
detector can replace it behind the same function later.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

URDU_SPECIFIC = set("ٹڈڑںےہھۓ")
ENGLISH_STOPWORDS = {
    "the", "of", "and", "to", "in", "is", "a", "that", "for", "it", "as", "with", "are",
    "on", "be", "by", "this", "which", "or", "from", "an", "at", "its", "can", "has",
    "we", "was", "these", "their", "when", "what", "into", "also", "between",
}  # fmt: skip


@dataclass(frozen=True)
class LanguageGuess:
    code: str  # en | ur | ar | mixed | und
    confidence: float
    latin_ratio: float
    arabic_ratio: float


def _is_arabic_script(ch: str) -> bool:
    code = ord(ch)
    return (
        0x0600 <= code <= 0x06FF
        or 0x0750 <= code <= 0x077F
        or 0x08A0 <= code <= 0x08FF
        or 0xFB50 <= code <= 0xFDFF
        or 0xFE70 <= code <= 0xFEFF
    )


def detect_language(text: str) -> LanguageGuess:
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 20:
        return LanguageGuess("und", 0.0, 0.0, 0.0)
    arabic = sum(1 for c in letters if _is_arabic_script(c))
    latin = sum(1 for c in letters if c.isascii())
    total = len(letters)
    latin_ratio, arabic_ratio = latin / total, arabic / total

    if latin_ratio >= 0.15 and arabic_ratio >= 0.15:
        return LanguageGuess(
            "mixed", round(min(latin_ratio, arabic_ratio) * 2, 2), latin_ratio, arabic_ratio
        )
    if arabic_ratio >= 0.6:
        has_urdu = any(c in URDU_SPECIFIC for c in letters)
        code = "ur" if has_urdu else "ar"
        return LanguageGuess(
            code, round(arabic_ratio * (0.95 if has_urdu else 0.6), 2), latin_ratio, arabic_ratio
        )
    if latin_ratio >= 0.6:
        tokens = re.findall(r"[a-z]+", text.lower())
        if not tokens:
            return LanguageGuess("und", 0.0, latin_ratio, arabic_ratio)
        stop = sum(1 for t in tokens if t in ENGLISH_STOPWORDS) / len(tokens)
        if stop >= 0.08:
            return LanguageGuess("en", round(min(0.99, 0.6 + stop), 2), latin_ratio, arabic_ratio)
        # Technical English (formulas, lists) has fewer stopwords; still likely English.
        return LanguageGuess("en", 0.5, latin_ratio, arabic_ratio)
    return LanguageGuess("und", 0.2, latin_ratio, arabic_ratio)


def tesseract_languages_for(code: str, available: list[str]) -> str:
    """Map a detected language to installed Tesseract packs (fallback: eng)."""
    wanted = {"en": ["eng"], "ur": ["urd", "eng"], "mixed": ["eng", "urd"], "ar": ["ara", "eng"]}
    chosen = [lang for lang in wanted.get(code, ["eng"]) if lang in available]
    return "+".join(chosen or (["eng"] if "eng" in available else available[:1]))
