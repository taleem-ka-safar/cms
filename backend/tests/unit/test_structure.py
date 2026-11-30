from app.processing.text.structure import (
    LayoutLine,
    OutlineEntry,
    PageLayout,
    detect_sections,
    is_toc_page,
    layout_from_plain_text,
)


def line(text: str, size: float = 11, bold: bool = False, y: float = 0.5) -> LayoutLine:
    return LayoutLine(text=text, size=size, bold=bold, y_ratio=y)


BODY = [
    line("This is body text that explains the concept in detail for students."),
    line("More body text continues here with examples and details."),
]


def _textbook() -> list[PageLayout]:
    header = line("PHYSICS 11", 9, y=0.02)
    return [
        PageLayout(1, [line("Contents", 16, True, 0.05), line("Chapter 1 Measurements ........ 3"),
                       line("Chapter 2 Vectors ........ 6"), line("2.1 Scalars ........ 7"),
                       line("2.2 Vector Addition ........ 8"), line("Chapter 3 Motion ........ 9")]),
        PageLayout(2, [header, *BODY]),
        PageLayout(3, [header, line("Chapter 1", 22, True, 0.08), line("Measurements", 22, True, 0.12), *BODY]),
        PageLayout(4, [header, line("1.1 Physical Quantities", 14, True, 0.3), *BODY]),
        PageLayout(5, [header, *BODY, line("1.2 Units and Dimensions", 14, True, 0.6)]),
        PageLayout(6, [header, line("Chapter 2: Vectors", 22, True, 0.08), *BODY]),
        PageLayout(7, [header, line("2.1 Scalars and Vectors", 14, True, 0.1), *BODY]),
        PageLayout(8, [header, line("2.2 Vector Addition", 14, True, 0.1), *BODY]),
    ]  # fmt: skip


def test_detects_chapters_and_sections_with_page_ranges() -> None:
    sections = detect_sections(_textbook(), page_count=8)
    titles = [(s.level, s.kind, s.title, s.start_page, s.end_page) for s in sections]
    assert titles == [
        (1, "chapter", "Chapter 1: Measurements", 3, 5),
        (2, "section", "1.1 Physical Quantities", 4, 5),
        (2, "section", "1.2 Units and Dimensions", 5, 5),
        (1, "chapter", "Chapter 2: Vectors", 6, 8),
        (2, "section", "2.1 Scalars and Vectors", 7, 7),
        (2, "section", "2.2 Vector Addition", 8, 8),
    ]
    assert sections[1].parent_index == 0
    assert sections[4].parent_index == 3


def test_toc_page_and_running_header_excluded() -> None:
    pages = _textbook()
    assert is_toc_page(pages[0])
    sections = detect_sections(pages, page_count=8)
    assert all(s.start_page != 1 for s in sections)
    assert all("PHYSICS 11" not in s.title for s in sections)


def test_outline_preferred_when_available() -> None:
    outline = [
        OutlineEntry(1, "Chapter 1 Measurements", 3),
        OutlineEntry(2, "1.1 Quantities", 4),
        OutlineEntry(1, "Chapter 2 Vectors", 6),
    ]
    sections = detect_sections(_textbook(), outline=outline, page_count=8)
    assert [s.source for s in sections] == ["pdf_outline"] * 3
    assert [(s.start_page, s.end_page) for s in sections] == [(3, 5), (4, 5), (6, 8)]


def test_invalid_outline_entries_ignored() -> None:
    outline = [OutlineEntry(1, "Bad", 99), OutlineEntry(1, "", 2)]
    sections = detect_sections(_textbook(), outline=outline, page_count=8)
    assert sections[0].source == "heuristic"


def test_fallback_section_when_no_headings() -> None:
    sections = detect_sections(
        [PageLayout(1, [line("just a sentence of body text here.")])], page_count=3
    )
    assert len(sections) == 1
    assert sections[0].detection.get("fallback") is True
    assert (sections[0].start_page, sections[0].end_page) == (1, 3)


def test_style_levels_from_documents() -> None:
    pages = [
        PageLayout(1, [LayoutLine("Atomic Structure", style_level=1), LayoutLine("Body")]),
        PageLayout(2, [LayoutLine("Electron Configuration", style_level=2), LayoutLine("Body")]),
    ]
    sections = detect_sections(pages, page_count=2)
    assert [(s.title, s.level, s.source) for s in sections] == [
        ("Atomic Structure", 1, "document_styles"),
        ("Electron Configuration", 2, "document_styles"),
    ]


def test_plain_text_numbered_headings() -> None:
    pages = [
        layout_from_plain_text(
            1, "Chapter 4 Work and Energy\nWork is done when a force moves a body."
        ),
        layout_from_plain_text(2, "4.1 Work\nWork equals force times displacement."),
        layout_from_plain_text(3, "4.2 Power\nPower is the rate of doing work."),
    ]
    sections = detect_sections(pages, page_count=3)
    assert [s.title for s in sections] == ["Chapter 4 Work and Energy", "4.1 Work", "4.2 Power"]
    assert [s.level for s in sections] == [1, 2, 2]
