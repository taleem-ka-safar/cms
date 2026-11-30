"""Keyword-based classification suggestions (subject, grade, resource type).

Results are *suggestions* with evidence and a confidence value; they are shown to the
admin with an "Apply" action and never change the resource's classification silently.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

SUBJECT_KEYWORDS: dict[str, list[str]] = {
    "Physics": [
        "velocity", "acceleration", "newton", "force", "momentum", "vector", "scalar", "kinematics",
        "displacement", "friction", "torque", "gravitation", "wavelength", "frequency", "refraction",
        "capacitor", "resistance", "ohm", "electric field", "magnetic flux", "thermodynamics", "joule",
        "projectile", "oscillation", "pendulum", "quantum", "photon", "inertia",
    ],
    "Chemistry": [
        "atom", "molecule", "mole", "molar", "electron configuration", "periodic table", "covalent",
        "ionic bond", "oxidation", "reduction", "acid", "base", "ph", "titration", "isotope",
        "valence", "hydrocarbon", "alkane", "alkene", "catalyst", "equilibrium constant", "enthalpy",
        "stoichiometry", "orbital", "electrolysis", "redox",
    ],
    "Biology": [
        "cell", "mitosis", "meiosis", "photosynthesis", "respiration", "enzyme", "chromosome", "dna",
        "rna", "protein synthesis", "tissue", "organism", "ecosystem", "evolution", "genetics",
        "hormone", "nervous system", "digestion", "chloroplast", "mitochondria", "bacteria", "virus",
        "kingdom", "species",
    ],
    "Mathematics": [
        "equation", "theorem", "proof", "polynomial", "quadratic", "matrix", "determinant", "logarithm",
        "derivative", "integral", "differentiation", "integration", "trigonometry", "sine", "cosine",
        "probability", "sequence", "series", "factorization", "inequality", "coordinate", "parabola",
        "set theory", "function",
    ],
    "Computer Science": [
        "algorithm", "flowchart", "programming", "variable", "loop", "array", "database", "network",
        "binary", "compiler", "operating system", "html", "python", "c++", "data type", "boolean",
        "logic gate", "memory", "processor", "software", "hardware",
    ],
    "English": [
        "grammar", "tense", "noun", "pronoun", "adjective", "adverb", "preposition", "essay",
        "comprehension", "poem", "stanza", "vocabulary", "paragraph writing", "letter writing",
        "active voice", "passive voice", "narration", "synonym", "antonym",
    ],
    "Pakistan Studies": [
        "pakistan movement", "quaid-e-azam", "two-nation theory", "constitution of pakistan",
        "lahore resolution", "allama iqbal", "partition", "indus", "province", "kashmir",
    ],
    "Islamiat": ["quran", "hadith", "sunnah", "prophet", "salah", "zakat", "hajj", "sawm", "tauheed", "seerah"],
}  # fmt: skip

URDU_SUBJECT_HINTS = {"Urdu": ["غزل", "نظم", "قواعد", "مضمون", "افسانہ", "شاعر"]}

GRADE_PATTERNS: list[tuple[int, re.Pattern[str]]] = [
    (9, re.compile(r"\b(?:grade|class)\s*(?:9|ix|nine)\b|\b9th\b|\bssc\s*(?:part)?\s*-?\s*(?:i|1)\b", re.I)),
    (10, re.compile(r"\b(?:grade|class)\s*(?:10|x|ten)\b|\b10th\b|\bssc\s*(?:part)?\s*-?\s*(?:ii|2)\b|\bmatric\b", re.I)),
    (11, re.compile(r"\b(?:grade|class)\s*(?:11|xi|eleven)\b|\b11th\b|\bfirst\s+year\b|\bhssc\s*(?:part)?\s*-?\s*(?:i|1)\b", re.I)),
    (12, re.compile(r"\b(?:grade|class)\s*(?:12|xii|twelve)\b|\b12th\b|\bsecond\s+year\b|\bhssc\s*(?:part)?\s*-?\s*(?:ii|2)\b", re.I)),
]  # fmt: skip

TYPE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Past Paper", re.compile(r"\b(past\s+paper|board\s+of\s+intermediate|annual\s+examination|time\s+allowed|marks\s*:\s*\d+)", re.I)),
    ("Question Bank", re.compile(r"\b(multiple\s+choice\s+questions|mcqs?|short\s+questions|long\s+questions)\b", re.I)),
    ("Worksheet", re.compile(r"\b(worksheet|activity\s+sheet|fill\s+in\s+the\s+blanks)\b", re.I)),
    ("Textbook", re.compile(r"\b(textbook\s+board|exercise\s+\d|chapter\s+\d+|unit\s+\d+|review\s+questions)\b", re.I)),
    ("Notes", re.compile(r"\b(notes|key\s+points|summary|important\s+questions)\b", re.I)),
]  # fmt: skip


@dataclass
class Suggestion:
    value: str
    confidence: float
    evidence: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, object]:
        return {
            "value": self.value,
            "confidence": round(self.confidence, 2),
            "evidence": self.evidence[:8],
        }


def _count_terms(text: str, terms: list[str]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for term in terms:
        pattern = r"\b" + re.escape(term) + r"s?\b" if term.isascii() else re.escape(term)
        found = len(re.findall(pattern, text, re.I))
        if found:
            counts[term] = found
    return counts


def suggest_subject(text: str) -> Suggestion | None:
    sample = text[:300_000]
    scores: dict[str, tuple[int, Counter[str]]] = {}
    for subject, terms in {**SUBJECT_KEYWORDS, **URDU_SUBJECT_HINTS}.items():
        counts = _count_terms(sample, terms)
        distinct = len(counts)
        if distinct:
            scores[subject] = (distinct * 3 + sum(counts.values()), counts)
    if not scores:
        return None
    ranked = sorted(scores.items(), key=lambda kv: kv[1][0], reverse=True)
    best, (score, counts) = ranked[0]
    runner_up = ranked[1][1][0] if len(ranked) > 1 else 0
    if len(counts) < 3:
        return None
    margin = (score - runner_up) / max(score, 1)
    confidence = min(0.95, 0.35 + 0.05 * len(counts) + 0.4 * margin)
    return Suggestion(best, confidence, [t for t, _ in counts.most_common(8)])


def suggest_grade(text: str, filename: str = "") -> Suggestion | None:
    haystack = f"{filename}\n{text[:20_000]}"
    hits: Counter[int] = Counter()
    evidence: dict[int, list[str]] = {}
    for grade, pattern in GRADE_PATTERNS:
        matches = pattern.findall(haystack)
        if matches:
            hits[grade] += len(matches)
            evidence[grade] = [m if isinstance(m, str) else str(m) for m in matches][:3]
    if not hits:
        return None
    grade, count = hits.most_common(1)[0]
    total = sum(hits.values())
    confidence = min(0.9, 0.4 + 0.1 * count) * (count / total)
    unique = list(dict.fromkeys(e.strip() for e in evidence.get(grade, []) if e.strip()))
    return Suggestion(f"Grade {grade}", confidence, unique)


def suggest_resource_type(text: str, file_kind: str) -> Suggestion | None:
    if file_kind == "pptx":
        return Suggestion("Slides", 0.8, ["presentation file"])
    if file_kind == "image" and len(text.strip()) < 200:
        return Suggestion("Image / Diagram", 0.6, ["image with little text"])
    sample = text[:100_000]
    best: Suggestion | None = None
    for name, pattern in TYPE_PATTERNS:
        matches = pattern.findall(sample)
        if matches:
            confidence = min(0.85, 0.3 + 0.08 * len(matches))
            if best is None or confidence > best.confidence:
                best = Suggestion(name, confidence, sorted({str(m).strip() for m in matches})[:5])
    return best


def suggest_all(text: str, filename: str, file_kind: str) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, suggestion in (
        ("subject", suggest_subject(text)),
        ("class", suggest_grade(text, filename)),
        ("resource_type", suggest_resource_type(text, file_kind)),
    ):
        if suggestion is not None:
            result[key] = suggestion.as_dict()
    return result
