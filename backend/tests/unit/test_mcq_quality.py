import pytest

from app.ai.quality.mcq_checks import MCQDraft, check_mcq, find_duplicate_questions
from app.ai.quality.numeric import (
    UnsafeExpression,
    parse_quantity,
    safe_eval,
    verify_numeric_answer,
)


def _codes(draft: MCQDraft) -> set[str]:
    return {i.code for i in check_mcq(draft).issues}


def good_conceptual(**overrides: object) -> MCQDraft:
    data: dict[str, object] = {
        "question": "Which of the following physical quantities is a vector?",
        "options": ["Mass", "Velocity", "Temperature", "Time"],
        "correct_index": 1,
        "explanation": "Velocity has both magnitude and direction, so it is a vector quantity.",
        "grounding_status": "grounded",
        "grounding_score": 1.0,
    }
    data.update(overrides)
    return MCQDraft(**data)  # type: ignore[arg-type]


def test_clean_question_scores_full() -> None:
    report = check_mcq(good_conceptual())
    assert report.issues == []
    assert report.score == 100


def test_duplicate_options_detected_case_and_prefix_insensitive() -> None:
    codes = _codes(good_conceptual(options=["Mass", "(B) velocity", "Velocity.", "Time"]))
    assert "duplicate_options" in codes


def test_invalid_answer_index() -> None:
    assert "invalid_answer" in _codes(good_conceptual(correct_index=7))


def test_ungrounded_is_error() -> None:
    report = check_mcq(good_conceptual(grounding_status="ungrounded", grounding_score=0.2))
    assert report.has_errors


def test_length_cue_and_weak_options() -> None:
    codes = _codes(
        good_conceptual(
            options=[
                "Mass",
                "A quantity with both magnitude and direction such as velocity",
                "Time",
                "All of the above",
            ],
        )
    )
    assert "length_cue" in codes and "weak_option" in codes


def test_numeric_verified_and_equivalent_distractor() -> None:
    draft = MCQDraft(
        question="A force has components 3 N and 4 N. What is the magnitude of the resultant force?",
        options=["1 N", "5 N", "7 N", "5.0 N"],
        correct_index=1,
        explanation="By Pythagoras, the magnitude is sqrt(9 + 16) = 5 N.",
        question_type="numerical",
        calculation="sqrt(3**2 + 4**2)",
        answer_unit="N",
    )
    report = check_mcq(draft)
    codes = {i.code for i in report.issues}
    assert report.checks["numeric"]["status"] == "verified"  # type: ignore[index]
    assert "equivalent_options" in codes
    assert "distractor_also_correct" in codes


def test_numeric_mismatch_is_error() -> None:
    draft = MCQDraft(
        question="A car travels 100 m in 20 s. What is its average speed in metres per second?",
        options=["2 m/s", "4 m/s", "5 m/s", "20 m/s"],
        correct_index=1,
        explanation="Speed is distance divided by time which equals 5 m/s.",
        question_type="numerical",
        calculation="100/20",
    )
    assert "numeric_mismatch" in _codes(draft)


def test_unit_mismatch_case_sensitive() -> None:
    draft = MCQDraft(
        question="What force accelerates a 2 kg mass at 3 m/s^2 in a straight line?",
        options=["6 N", "5 N", "1.5 N", "9 N"],
        correct_index=0,
        explanation="Newton's second law gives F = ma = 2 x 3 = 6 N.",
        question_type="numerical",
        calculation="2*3",
        answer_unit="n",
    )
    assert "unit_mismatch" in _codes(draft)


def test_assertion_reason_format() -> None:
    draft = good_conceptual(
        question_type="assertion_reason", question="Velocity is a vector quantity?"
    )
    assert "assertion_format" in _codes(draft)


def test_find_duplicate_questions() -> None:
    pairs = find_duplicate_questions(
        ["What is a vector quantity?", "What is a vector quantity", "Define a scalar."]
    )
    assert pairs == [(0, 1, 1.0)]


@pytest.mark.parametrize(
    ("expr", "expected"),
    [
        ("sqrt(3^2 + 4**2)", 5.0),
        ("2*pi", 6.283185307),
        ("sind(30)", 0.5),
        ("100/20", 5.0),
        ("√16", 4.0),
    ],
)
def test_safe_eval(expr: str, expected: float) -> None:
    assert safe_eval(expr) == pytest.approx(expected, rel=1e-6)


@pytest.mark.parametrize(
    "expr", ["__import__('os')", "().__class__", "9**9**9", "open('x')", "a+b", "1/0", "x" * 400]
)
def test_safe_eval_blocks_unsafe(expr: str) -> None:
    with pytest.raises(UnsafeExpression):
        safe_eval(expr)


@pytest.mark.parametrize(
    ("text", "value", "unit"),
    [
        ("5 m/s", 5.0, "m/s"),
        ("3 × 10^8 m s^-1", 3e8, "m s-1"),
        ("1.2e3 N", 1200.0, "N"),
        ("50%", 50.0, "%"),
        ("−4.9 m/s²", -4.9, "m/s2"),
        ("1/2", 0.5, ""),
        ("2.5 × 10⁻³ kg", 0.0025, "kg"),
    ],
)
def test_parse_quantity(text: str, value: float, unit: str) -> None:
    parsed = parse_quantity(text)
    assert parsed is not None
    assert parsed.value == pytest.approx(value)
    assert parsed.unit == unit


def test_parse_quantity_non_numeric() -> None:
    assert parse_quantity("Velocity") is None


def test_verify_numeric_answer_states() -> None:
    assert verify_numeric_answer("sqrt(9+16)", "5 N").status == "verified"
    assert verify_numeric_answer("sqrt(9+16)", "7 N").status == "mismatch"
    assert verify_numeric_answer(None, "7 N").status == "unverifiable"
    assert verify_numeric_answer("1+1", "Velocity").status == "unverifiable"
