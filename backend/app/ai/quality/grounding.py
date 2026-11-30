"""Source grounding checks for generated content.

Models are asked for a short verbatim evidence quote for every claim. Here we locate that
quote in the source chunk (exactly, or by fuzzy token overlap to tolerate OCR noise and
whitespace) and derive the source page from where it was found. Page numbers claimed by
the model are only accepted when they agree with the evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.processing.text.chunking import SourceChunk

_TOKEN = re.compile(r"\w+", re.UNICODE)
GROUNDED = 0.85
PARTIAL = 0.6


@dataclass(frozen=True)
class GroundingResult:
    score: float
    status: str  # grounded | partial | ungrounded | missing
    pages: list[int]
    matched_text: str | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "score": round(self.score, 3),
            "status": self.status,
            "pages": self.pages,
            "matched_text": self.matched_text,
        }


def _tokens_with_offsets(text: str) -> list[tuple[str, int, int]]:
    return [(m.group(0).casefold(), m.start(), m.end()) for m in _TOKEN.finditer(text)]


def locate_quote(quote: str | None, chunk: SourceChunk) -> GroundingResult:
    if not quote or not quote.strip():
        return GroundingResult(0.0, "missing", [])
    quote_tokens = [t for t, _, _ in _tokens_with_offsets(quote)]
    if not quote_tokens:
        return GroundingResult(0.0, "missing", [])
    source_tokens = _tokens_with_offsets(chunk.text)
    # Ignore the [Page N] markers themselves.
    marker_spans = [(m.start(), m.end()) for m in re.finditer(r"\[Page \d+\]", chunk.text)]

    def in_marker(pos: int) -> bool:
        return any(a <= pos < b for a, b in marker_spans)

    source_tokens = [tok for tok in source_tokens if not in_marker(tok[1])]
    if not source_tokens:
        return GroundingResult(0.0, "ungrounded", [])

    n = len(quote_tokens)
    words = [t for t, _, _ in source_tokens]
    quote_set_counts: dict[str, int] = {}
    for t in quote_tokens:
        quote_set_counts[t] = quote_set_counts.get(t, 0) + 1

    best_score, best_start, best_end = 0.0, 0, 0
    window = max(n, 1)
    # Candidate starts: positions where the window could contain the quote's first tokens.
    anchors = {i for i, w in enumerate(words) if w in quote_set_counts}
    for anchor in anchors:
        for start in (anchor, max(0, anchor - n // 2)):
            end = min(len(words), start + window + max(2, n // 5))
            counts: dict[str, int] = {}
            for w in words[start:end]:
                counts[w] = counts.get(w, 0) + 1
            overlap = sum(min(c, counts.get(t, 0)) for t, c in quote_set_counts.items())
            score = overlap / n
            if score > best_score:
                best_score, best_start, best_end = score, start, end
                if score >= 0.999:
                    break
        if best_score >= 0.999:
            break

    if best_score <= 0:
        return GroundingResult(0.0, "ungrounded", [])
    char_start = source_tokens[best_start][1]
    char_end = source_tokens[min(best_end, len(source_tokens)) - 1][2]
    pages = sorted({chunk.page_at(char_start), chunk.page_at(char_end)})
    status = (
        "grounded"
        if best_score >= GROUNDED
        else "partial"
        if best_score >= PARTIAL
        else "ungrounded"
    )
    return GroundingResult(best_score, status, pages, chunk.text[char_start:char_end][:500])


def term_in_source(term: str, chunk: SourceChunk) -> bool:
    normalized = " ".join(t for t, _, _ in _tokens_with_offsets(term))
    if not normalized:
        return False
    source = " ".join(t for t, _, _ in _tokens_with_offsets(chunk.text))
    return normalized in source


def reconcile_pages(
    claimed: list[int] | None, evidence: GroundingResult, chunk: SourceChunk
) -> list[int]:
    """Accept model-claimed pages only if they lie in the chunk; prefer evidence pages."""
    if evidence.pages and evidence.status in {"grounded", "partial"}:
        return evidence.pages
    valid = sorted({p for p in (claimed or []) if p in chunk.pages})
    return valid or list(chunk.pages)
