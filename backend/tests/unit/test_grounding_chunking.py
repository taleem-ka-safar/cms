from app.ai.quality.grounding import locate_quote, reconcile_pages, term_in_source
from app.processing.text.chunking import build_chunks, estimate_tokens

PAGES = {
    12: "A vector is a physical quantity that has both magnitude and direction.\n\n"
    "Examples of vectors are displacement, velocity and force.",
    13: "The rectangular components of a vector A are Ax = A cos θ and Ay = A sin θ.\n\n"
    "The magnitude is A = √(Ax² + Ay²).",
    14: "Scalars have magnitude only. Mass, time and temperature are scalars.",
}


def test_single_chunk_with_page_markers() -> None:
    chunks = build_chunks(PAGES, 12, 14)
    assert len(chunks) == 1
    chunk = chunks[0]
    assert chunk.pages == [12, 13, 14]
    assert "[Page 12]" in chunk.text and "[Page 14]" in chunk.text
    assert chunk.page_at(0) == 12


def test_chunks_split_on_paragraphs_with_overlap() -> None:
    chunks = build_chunks(PAGES, 12, 14, max_tokens=60)
    assert len(chunks) >= 2
    assert all(c.total == len(chunks) for c in chunks)
    # Overlap: the last paragraph of chunk 0 starts chunk 1.
    assert chunks[1].pages[0] in chunks[0].pages


def test_empty_range_yields_no_chunks() -> None:
    assert build_chunks({1: "  "}, 1, 1) == []


def test_giant_paragraph_split_by_sentences() -> None:
    text = " ".join(f"Sentence number {i} explains a concept." for i in range(400))
    chunks = build_chunks({1: text}, 1, 1, max_tokens=300)
    assert len(chunks) > 1
    assert all(c.token_estimate <= 400 for c in chunks)


def test_quote_location_derives_true_pages() -> None:
    chunk = build_chunks(PAGES, 12, 14)[0]
    result = locate_quote("Ax = A cos θ and Ay = A sin θ", chunk)
    assert result.status == "grounded" and result.pages == [13]
    assert reconcile_pages([99], result, chunk) == [13]


def test_fuzzy_quote_tolerates_ocr_noise() -> None:
    chunk = build_chunks(PAGES, 12, 14)[0]
    result = locate_quote("mass, time, and temperature are scalar", chunk)
    assert result.status in {"grounded", "partial"}
    assert result.pages == [14]


def test_unsupported_claim_is_ungrounded() -> None:
    chunk = build_chunks(PAGES, 12, 14)[0]
    result = locate_quote("the speed of light in vacuum is constant for all observers", chunk)
    assert result.status == "ungrounded"
    assert reconcile_pages([13, 99], result, chunk) == [13]
    assert locate_quote(None, chunk).status == "missing"


def test_term_in_source() -> None:
    chunk = build_chunks(PAGES, 12, 14)[0]
    assert term_in_source("rectangular components", chunk)
    assert not term_in_source("momentum", chunk)


def test_token_estimate_monotonic() -> None:
    assert estimate_tokens("a b c") < estimate_tokens("a b c d e f g h")
