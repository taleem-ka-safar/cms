from app.processing.text.normalize import (
    clean_document,
    clean_page_text,
    normalize_characters,
    text_layer_quality,
)


def _book(pages: int = 6) -> list[str]:
    return [
        "PHYSICS GRADE 11\nVectors and Equilibrium\n\n"
        f"Body text for page {n} about the resolu-\ntion of vectors into components.\n\n"
        "© Punjab Curriculum and Textbook Board\n"
        f"{n}"
        for n in range(1, pages + 1)
    ]


def test_running_headers_removed_after_first_occurrence() -> None:
    cleaned = clean_document(_book())
    first_text, _ = cleaned[0]
    second_text, second_report = cleaned[1]
    assert "Vectors and Equilibrium" in first_text  # first occurrence kept
    assert "PHYSICS GRADE 11" not in second_text
    assert "Vectors and Equilibrium" in second_report.removed_headers


def test_attribution_reported_not_lost() -> None:
    cleaned = clean_document(_book())
    _, report = cleaned[2]
    assert any("Textbook Board" in line for line in report.attribution)


def test_page_numbers_and_hyphenation() -> None:
    cleaned = clean_document(_book())
    text, report = cleaned[3]
    assert "resolution of vectors" in text
    assert report.page_numbers_removed == 1
    assert report.hyphenations_joined == 1
    assert not text.rstrip().endswith("4")


def test_math_and_units_preserved() -> None:
    raw = (
        "The resultant is R = √(Ax² + Ay²) and θ = tan⁻¹(Ay/Ax).\n\n"
        "F = ma\n\n"
        "H₂SO₄ reacts with 2 mol of NaOH at 25 °C; g = 9.8 m s⁻²."
    )
    text, _ = clean_page_text(raw)
    for fragment in ["√(Ax² + Ay²)", "tan⁻¹", "F = ma", "H₂SO₄", "25 °C", "m s⁻²"]:
        assert fragment in text


def test_options_and_numbered_questions_not_joined() -> None:
    raw = "1. Which of the following is a vector?\n(A) Mass\n(B) Velocity\n(C) Time\n(D) Energy"
    text, _ = clean_page_text(raw)
    lines = text.split("\n")
    assert lines[0] == "1. Which of the following is a vector?"
    assert lines[1:] == ["(A) Mass", "(B) Velocity", "(C) Time", "(D) Energy"]


def test_tables_keep_column_spacing() -> None:
    raw = "Quantity    Unit    Symbol\nForce    newton    N\nPower    watt    W"
    text, _ = clean_page_text(raw)
    assert "Quantity    Unit    Symbol" in text
    assert "Force    newton    N" in text


def test_prose_wraps_joined() -> None:
    raw = "A vector is a quantity that has both\nmagnitude and direction. It is shown\nby an arrow."
    text, report = clean_page_text(raw)
    assert (
        text
        == "A vector is a quantity that has both magnitude and direction. It is shown by an arrow."
    )
    assert report.lines_joined == 2


def test_headings_not_joined_with_body() -> None:
    raw = "Scalars and Vectors\nA scalar has magnitude only."
    text, _ = clean_page_text(raw)
    assert text.split("\n") == ["Scalars and Vectors", "A scalar has magnitude only."]


def test_noise_lines_removed() -> None:
    raw = "Real content here.\n.........\n~~~~\nMore content."
    text, report = clean_page_text(raw)
    assert "....." not in text and "~~~~" not in text
    assert report.noise_lines_removed == 2


def test_character_normalization_keeps_superscripts_and_zwnj() -> None:
    text, changed = normalize_characters("e\ufb03cient x² a\u00a0b \u200b z\u200cw")
    assert text == "efficient x² a b  z\u200cw"
    assert changed == 3


def test_text_layer_quality_detects_garbage() -> None:
    assert text_layer_quality("A vector has magnitude and direction. Velocity is a vector.") > 0.9
    assert text_layer_quality("ÛÜÝÞßàáâãäåæçèéêëìíîïðñòóôõö" * 3) < 0.5
    assert text_layer_quality("\ue000\ue001\ue002\ue003 ab") < 0.7
    assert text_layer_quality("") == 0.0


def test_short_documents_skip_margin_detection() -> None:
    pages = ["Header\nBody one", "Header\nBody two"]
    cleaned = clean_document(pages)
    assert all("Header" in text for text, _ in cleaned)
