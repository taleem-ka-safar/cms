"""Structured output schemas for AI tasks.

Rules shared by every schema:
* `evidence` is a short verbatim quote from the source supporting the item. It is
  located in the source text to verify grounding and to derive the real page numbers.
* `pages` are the pages the model believes it used; they are only accepted when they
  agree with the evidence (see app.ai.quality.grounding).
* Unknown information must be null / empty, never invented.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Difficulty = Literal["easy", "medium", "hard"]
QuestionTypeLit = Literal[
    "conceptual", "recall", "numerical", "application", "analytical", "assertion_reason"
]
Bloom = Literal["remember", "understand", "apply", "analyze", "evaluate", "create"]


class Out(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Evidence(Out):
    evidence: str | None = Field(
        default=None, description="Verbatim quote (max ~40 words) from the source."
    )
    pages: list[int] = Field(
        default_factory=list, description="Source page numbers ([Page N] markers)."
    )


# ------------------------------------------------------------ analysis


class NamedStatement(Evidence):
    name: str = Field(min_length=1, max_length=300)
    statement: str = Field(min_length=1, max_length=2000)


class DefinitionItem(Evidence):
    term: str = Field(min_length=1, max_length=300)
    definition: str = Field(min_length=3, max_length=2000)


class FormulaVariable(Out):
    symbol: str = Field(min_length=1, max_length=40)
    meaning: str = Field(min_length=1, max_length=300)
    unit: str | None = Field(default=None, max_length=60)


class FormulaItem(Evidence):
    name: str = Field(min_length=1, max_length=300)
    expression_latex: str = Field(min_length=1, max_length=500)
    expression_plain: str = Field(min_length=1, max_length=500)
    variables: list[FormulaVariable] = Field(default_factory=list)
    units: str | None = Field(default=None, max_length=200)
    conditions: str | None = Field(default=None, max_length=1000)
    example_application: str | None = Field(default=None, max_length=2000)


class DocumentAnalysis(Out):
    title: str | None = None
    subject: str | None = None
    subject_confidence: float = Field(default=0.0, ge=0, le=1)
    class_level: str | None = Field(
        default=None, description="e.g. 'Grade 11', or null if not stated"
    )
    class_confidence: float = Field(default=0.0, ge=0, le=1)
    chapter: str | None = None
    chapter_number: str | None = None
    topics: list[str] = Field(default_factory=list)
    subtopics: list[str] = Field(default_factory=list)
    learning_objectives: list[str] = Field(default_factory=list)
    key_concepts: list[str] = Field(default_factory=list)
    definitions: list[DefinitionItem] = Field(default_factory=list)
    formulas: list[FormulaItem] = Field(default_factory=list)
    laws_and_principles: list[NamedStatement] = Field(default_factory=list)
    examples: list[str] = Field(default_factory=list)
    common_misconceptions: list[str] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    difficulty: Difficulty | None = None
    key_terms: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(
        default_factory=list, description="What could not be determined and why"
    )


class StructureSection(Out):
    title: str = Field(min_length=1, max_length=300)
    kind: Literal["chapter", "section", "subsection", "topic"]
    level: int = Field(ge=1, le=4)
    start_page: int = Field(ge=1)
    number: str | None = Field(default=None, max_length=32)


class StructureOutput(Out):
    sections: list[StructureSection] = Field(default_factory=list)


# ------------------------------------------------------------ learning content


class KeyConcept(Evidence):
    concept: str = Field(min_length=1, max_length=300)
    explanation: str = Field(min_length=1, max_length=2000)


class KeyPoint(Evidence):
    point: str = Field(min_length=1, max_length=1500)


class SummaryOutput(Out):
    overview: str = Field(min_length=20, max_length=2500)
    detailed_summary: str = Field(min_length=40, max_length=12000)
    key_concepts: list[KeyConcept] = Field(default_factory=list)
    important_points: list[KeyPoint] = Field(default_factory=list)


class NotesSection(Evidence):
    heading: str = Field(min_length=1, max_length=300)
    content_markdown: str = Field(min_length=1, max_length=12000)
    key_points: list[str] = Field(default_factory=list)


class NotesOutput(Out):
    title: str = Field(min_length=1, max_length=300)
    sections: list[NotesSection] = Field(min_length=1)


class TopicExplanationOutput(Evidence):
    topic: str = Field(min_length=1, max_length=300)
    what_it_is: str = Field(min_length=10, max_length=3000)
    why_it_matters: str = Field(min_length=10, max_length=3000)
    explanation: str = Field(min_length=20, max_length=8000)
    example: str | None = Field(default=None, max_length=3000)
    example_source: Literal["source", "illustrative"] | None = None
    important_points: list[str] = Field(default_factory=list)
    common_mistakes: list[str] = Field(default_factory=list)


class Objective(Out):
    objective: str = Field(min_length=5, max_length=500)
    bloom_level: Bloom
    verb: str = Field(min_length=2, max_length=40)


class ObjectivesOutput(Out):
    objectives: list[Objective] = Field(min_length=1)


class DefinitionsOutput(Out):
    definitions: list[DefinitionItem] = Field(default_factory=list)


class FormulasOutput(Out):
    formulas: list[FormulaItem] = Field(default_factory=list)


class ConceptItem(Evidence):
    kind: Literal["concept", "law", "principle", "key_term", "example", "misconception"]
    name: str = Field(min_length=1, max_length=300)
    content: str = Field(min_length=1, max_length=3000)


class ConceptsOutput(Out):
    items: list[ConceptItem] = Field(default_factory=list)


class RevisionOutput(Out):
    quick_notes: list[str] = Field(default_factory=list)
    key_facts: list[KeyPoint] = Field(default_factory=list)
    checklist: list[str] = Field(default_factory=list)
    revision_sheet_markdown: str = Field(min_length=20, max_length=12000)


class FlashcardItem(Evidence):
    front: str = Field(min_length=3, max_length=1000)
    back: str = Field(min_length=1, max_length=2000)
    difficulty: Difficulty = "medium"
    topic: str | None = Field(default=None, max_length=300)


class FlashcardsOutput(Out):
    cards: list[FlashcardItem] = Field(default_factory=list)


# ------------------------------------------------------------------ MCQs


class MCQItem(Evidence):
    question: str = Field(min_length=10, max_length=2000)
    options: list[str] = Field(min_length=2, max_length=6)
    correct_option: str = Field(description="Letter of the single correct option, e.g. 'B'")
    explanation: str = Field(min_length=10, max_length=3000)
    difficulty: Difficulty
    question_type: QuestionTypeLit
    cognitive_level: Bloom
    topic: str | None = Field(default=None, max_length=300)
    subtopic: str | None = Field(default=None, max_length=300)
    calculation: str | None = Field(
        default=None,
        description="Numerical questions only: arithmetic expression producing the answer, e.g. 'sqrt(3**2+4**2)'",
    )
    answer_value: float | None = None
    answer_unit: str | None = Field(default=None, max_length=60)

    @field_validator("correct_option")
    @classmethod
    def _letter(cls, value: str) -> str:
        letter = value.strip().strip("().").upper()[:1]
        if letter not in "ABCDEF" or not letter:
            raise ValueError("correct_option must be a letter A-F")
        return letter

    @property
    def correct_index(self) -> int:
        return ord(self.correct_option) - ord("A")


class MCQOutput(Out):
    questions: list[MCQItem] = Field(default_factory=list)
    insufficient_source: bool = Field(
        default=False, description="True when the source does not support more good questions"
    )


class MCQReview(Out):
    index: int = Field(ge=0)
    answer_is_correct: bool
    single_correct_answer: bool
    ambiguous: bool
    supported_by_source: bool
    issues: list[str] = Field(default_factory=list)


class MCQReviewOutput(Out):
    reviews: list[MCQReview] = Field(default_factory=list)
