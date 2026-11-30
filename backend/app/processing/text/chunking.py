"""Section-aligned chunking for AI generation.

Chunks follow document structure (a section's page range) and are split only at paragraph
boundaries when a section exceeds the token budget. Each chunk embeds `[Page N]` markers
and keeps a char-offset -> page map so evidence quotes can be traced back to the exact
source page instead of trusting page numbers claimed by a model.
"""

from __future__ import annotations

import hashlib
import re
from bisect import bisect_right
from dataclasses import dataclass, field


def estimate_tokens(text: str) -> int:
    words = len(re.findall(r"\S+", text))
    return max(int(len(text) / 4), int(words * 1.35))


@dataclass
class SourceChunk:
    text: str
    pages: list[int]
    page_offsets: list[tuple[int, int]] = field(default_factory=list)  # (char_offset, page)
    index: int = 0
    total: int = 1

    @property
    def token_estimate(self) -> int:
        return estimate_tokens(self.text)

    @property
    def text_hash(self) -> str:
        return hashlib.sha256(self.text.encode("utf-8")).hexdigest()

    def page_at(self, offset: int) -> int:
        if not self.page_offsets:
            return self.pages[0] if self.pages else 0
        starts = [o for o, _ in self.page_offsets]
        idx = max(0, bisect_right(starts, offset) - 1)
        return self.page_offsets[idx][1]


def _paragraphs(page: int, text: str) -> list[tuple[int, str]]:
    return [(page, p.strip()) for p in re.split(r"\n\s*\n", text) if p.strip()]


def build_chunks(
    page_texts: dict[int, str],
    start_page: int,
    end_page: int,
    *,
    max_tokens: int = 6000,
    overlap_paragraphs: int = 1,
) -> list[SourceChunk]:
    """Build one or more chunks covering pages [start_page, end_page]."""
    paragraphs: list[tuple[int, str]] = []
    for page in range(start_page, end_page + 1):
        text = page_texts.get(page, "")
        if text.strip():
            paragraphs.extend(_paragraphs(page, text))
    if not paragraphs:
        return []

    groups: list[list[tuple[int, str]]] = []
    current: list[tuple[int, str]] = []
    current_tokens = 0
    for para in paragraphs:
        tokens = estimate_tokens(para[1])
        if current and current_tokens + tokens > max_tokens:
            groups.append(current)
            current = current[-overlap_paragraphs:] if overlap_paragraphs else []
            current_tokens = sum(estimate_tokens(p[1]) for p in current)
        if tokens > max_tokens:
            # A single giant paragraph (bad OCR, no blank lines): split by sentences.
            sentences = re.split(r"(?<=[.!?۔])\s+", para[1])
            buf = ""
            for sentence in sentences:
                if buf and estimate_tokens(buf + " " + sentence) > max_tokens:
                    current.append((para[0], buf))
                    groups.append(current)
                    current, buf = [], ""
                buf = f"{buf} {sentence}".strip()
            if buf:
                current.append((para[0], buf))
            current_tokens = sum(estimate_tokens(p[1]) for p in current)
            continue
        current.append(para)
        current_tokens += tokens
    if current:
        groups.append(current)

    chunks: list[SourceChunk] = []
    for group in groups:
        parts: list[str] = []
        offsets: list[tuple[int, int]] = []
        last_page: int | None = None
        cursor = 0
        for page, para_text in group:
            if page != last_page:
                marker = f"[Page {page}]\n"
                parts.append(marker)
                offsets.append((cursor, page))
                cursor += len(marker)
                last_page = page
            parts.append(para_text + "\n\n")
            cursor += len(para_text) + 2
        text = "".join(parts).strip()
        pages = sorted({p for p, _ in group})
        chunks.append(SourceChunk(text=text, pages=pages, page_offsets=offsets))
    for i, chunk in enumerate(chunks):
        chunk.index, chunk.total = i, len(chunks)
    return chunks


def strip_page_markers(text: str) -> str:
    return re.sub(r"\[Page \d+\]\n?", "", text)
