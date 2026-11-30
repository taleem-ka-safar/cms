"""Deterministic MCQ quality validation.

These rules never trust the model. Each MCQ gets a list of issues (error / warning /
info) and a 0-100 score. Errors flag the item for attention; nothing is approved
automatically regardless of score.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

from app.ai.quality.numeric import parse_quantity, values_close, verify_numeric_answer

SEVERITY_PENALTY = {"error": 35, "warning": 10, "info": 2}
WEAK_OPTIONS = {
    "all of the above",
    "none of the above",
    "both a and b",
    "all of these",
    "none of these",
}


@dataclass
class Issue:
    code: str
    severity: str
    message: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "severity": self.severity, "message": self.message}


@dataclass
class QualityReport:
    issues: list[Issue] = field(default_factory=list)
    checks: dict[str, object] = field(default_factory=dict)

    def add(self, code: str, severity: str, message: str) -> None:
        self.issues.append(Issue(code, severity, message))

    @property
    def score(self) -> float:
        penalty = sum(SEVERITY_PENALTY[i.severity] for i in self.issues)
        return float(max(0, 100 - penalty))

    @property
    def has_errors(self) -> bool:
        return any(i.severity == "error" for i in self.issues)

    def as_dict(self) -> dict[str, object]:
        return {
            "score": self.score,
            "has_errors": self.has_errors,
            "issues": [i.as_dict() for i in self.issues],
            "checks": self.checks,
        }


@dataclass
class MCQDraft:
    question: str
    options: list[str]
    correct_index: int
    explanation: str
    question_type: str = "conceptual"
    difficulty: str = "medium"
    calculation: str | None = None
    answer_value: float | None = None
    answer_unit: str | None = None
    grounding_status: str | None = None
    grounding_score: float | None = None


def normalize_option(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    text = re.sub(r"^\s*(?:\(?[a-f]\)|[a-f][.)])\s*", "", text)  # strip "(A) " prefixes
    text = re.sub(r"[\s.,;:!?'\"`]+", " ", text).strip()
    return text


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


def jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def check_mcq(draft: MCQDraft, *, expected_options: int | None = 4) -> QualityReport:
    report = QualityReport()
    question = draft.question.strip()
    options = [o.strip() for o in draft.options]

    # --- structure
    if len(question) < 12:
        report.add(
            "question_too_short", "error", "The question stem is too short to be meaningful."
        )
    if len(question) > 900:
        report.add("question_too_long", "warning", "The question stem is very long.")
    if not (2 <= len(options) <= 6):
        report.add("option_count", "error", f"Expected 2-6 options, got {len(options)}.")
    elif expected_options and len(options) != expected_options:
        report.add(
            "option_count_mismatch",
            "warning",
            f"Requested {expected_options} options, got {len(options)}.",
        )
    if any(not o for o in options):
        report.add("empty_option", "error", "One or more options are empty.")
    if not (0 <= draft.correct_index < len(options)):
        report.add("invalid_answer", "error", "The correct answer does not point to an option.")
        return report
    if len(draft.explanation.strip()) < 20:
        report.add("weak_explanation", "warning", "The explanation is missing or too short.")

    # --- duplicate / equivalent options
    normalized = [normalize_option(o) for o in options]
    seen: dict[str, int] = {}
    for i, value in enumerate(normalized):
        if value in seen:
            report.add(
                "duplicate_options",
                "error",
                f"Options {chr(65 + seen[value])} and {chr(65 + i)} are identical.",
            )
        seen.setdefault(value, i)
    quantities = [parse_quantity(o) for o in options]
    numeric_options = [q for q in quantities if q is not None]
    if len(numeric_options) == len(options) and len(options) >= 2:
        for i in range(len(options)):
            for j in range(i + 1, len(options)):
                qi, qj = quantities[i], quantities[j]
                if (
                    qi
                    and qj
                    and normalized[i] != normalized[j]
                    and qi.unit == qj.unit
                    and values_close(qi.value, qj.value, rel_tol=1e-6)
                ):
                    report.add(
                        "equivalent_options",
                        "error",
                        f"Options {chr(65 + i)} and {chr(65 + j)} have the same value.",
                    )
        units = {q.unit for q in numeric_options if q.unit}
        report.checks["option_units"] = sorted(units)

    # --- answer cues
    weak = [i for i, v in enumerate(normalized) if v in WEAK_OPTIONS]
    if weak:
        severity = "warning" if draft.correct_index in weak else "info"
        report.add("weak_option", severity, "Uses 'all/none of the above' style options.")
    lengths = [len(o) for o in options]
    correct_len = lengths[draft.correct_index]
    others = [length for i, length in enumerate(lengths) if i != draft.correct_index]
    if others and correct_len > 1.8 * max(others) and correct_len - max(others) > 25:
        report.add(
            "length_cue", "warning", "The correct option is much longer than the distractors."
        )
    stem_tokens = _tokens(question)
    correct_tokens = _tokens(options[draft.correct_index]) - {"the", "a", "an", "of", "is"}
    if correct_tokens and len(correct_tokens) >= 3 and correct_tokens <= stem_tokens:
        report.add(
            "answer_in_stem", "warning", "The correct option is fully repeated in the question."
        )
    for i, option in enumerate(options):
        if (
            i != draft.correct_index
            and jaccard(option, options[draft.correct_index]) > 0.9
            and len(option) > 15
        ):
            report.add(
                "near_duplicate_distractor",
                "warning",
                f"Option {chr(65 + i)} nearly repeats the answer.",
            )

    # --- wording
    if re.search(r"\b(not|except)\b", question) and not re.search(r"\b(NOT|EXCEPT)\b", question):
        report.add("negative_stem", "info", "Negative wording should be emphasized (NOT / EXCEPT).")
    if re.search(r"\b(always|never)\b", " ".join(options), re.I):
        report.add(
            "absolute_terms", "info", "Options use absolute terms (always/never), a common cue."
        )

    # --- type-specific
    if draft.question_type == "numerical":
        check = verify_numeric_answer(
            draft.calculation, options[draft.correct_index], draft.answer_value
        )
        report.checks["numeric"] = {
            "status": check.status,
            "computed": check.computed,
            "option_value": check.option_value,
            "message": check.message,
        }
        if check.status == "mismatch":
            report.add("numeric_mismatch", "error", check.message)
        elif check.status == "unverifiable":
            report.add("numeric_unverified", "warning", check.message)
        else:
            correct_q = quantities[draft.correct_index]
            for i, q in enumerate(quantities):
                if (
                    i != draft.correct_index
                    and q
                    and correct_q
                    and check.computed is not None
                    and q.unit == correct_q.unit
                    and values_close(q.value, check.computed)
                ):
                    report.add(
                        "distractor_also_correct",
                        "error",
                        f"Option {chr(65 + i)} also matches the computed answer.",
                    )
        correct_quantity = quantities[draft.correct_index]
        if draft.answer_unit and correct_quantity is not None:
            option_unit = correct_quantity.unit
            answer_unit = parse_quantity(f"1 {draft.answer_unit}")
            if option_unit and answer_unit and answer_unit.unit != option_unit:
                report.add(
                    "unit_mismatch",
                    "warning",
                    f"Answer unit '{draft.answer_unit}' differs from option unit '{option_unit}'.",
                )
    if draft.question_type == "assertion_reason" and not (
        re.search(r"assertion", question, re.I) and re.search(r"reason", question, re.I)
    ):
        report.add(
            "assertion_format",
            "error",
            "Assertion/reason questions must state both an Assertion and a Reason.",
        )

    # --- grounding
    if draft.grounding_status is not None:
        report.checks["grounding"] = {
            "status": draft.grounding_status,
            "score": draft.grounding_score,
        }
        if draft.grounding_status in {"ungrounded", "missing"}:
            report.add(
                "ungrounded",
                "error",
                "The supporting evidence could not be found in the source text.",
            )
        elif draft.grounding_status == "partial":
            report.add(
                "partially_grounded",
                "warning",
                "The evidence only partially matches the source text.",
            )
    return report


def find_duplicate_questions(
    questions: list[str], threshold: float = 0.8
) -> list[tuple[int, int, float]]:
    """Pairs of near-duplicate question stems (by token Jaccard similarity)."""
    pairs: list[tuple[int, int, float]] = []
    for i in range(len(questions)):
        for j in range(i + 1, len(questions)):
            score = jaccard(questions[i], questions[j])
            if score >= threshold:
                pairs.append((i, j, round(score, 3)))
    return pairs
