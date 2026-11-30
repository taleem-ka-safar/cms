"""Deterministic test-only AI provider. It is never registered by the application; tests
install it with `registry.set_provider_override`. It builds schema-valid answers whose
evidence quotes come verbatim from the source text it is given."""

from __future__ import annotations

import json
import re
from typing import Any

from app.ai.providers.base import AIProvider, AIRequest, AIResponse


def _source(prompt: str) -> str:
    match = re.search(r"<source>\n(.*)\n</source>", prompt, re.S)
    return match.group(1) if match else ""


def _sentences(source: str) -> list[tuple[str, int]]:
    out: list[tuple[str, int]] = []
    page = 1
    for block in source.split("\n"):
        marker = re.match(r"\[Page (\d+)\]", block.strip())
        if marker:
            page = int(marker.group(1))
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", block):
            sentence = sentence.strip()
            if len(sentence.split()) >= 6:
                out.append((sentence, page))
    return out or [("The source text is short.", page)]


class ScriptedProvider(AIProvider):
    name = "scripted"

    def __init__(self) -> None:
        super().__init__(api_key=None, base_url=None, timeout=5)
        self.calls: list[AIRequest] = []

    def generate(self, request: AIRequest) -> AIResponse:
        self.calls.append(request)
        sentences = _sentences(_source(request.prompt))
        data = getattr(self, f"_{request.task}")(request, sentences)
        return AIResponse(text=json.dumps(data), data=data, model="scripted-model", input_tokens=100, output_tokens=50,
                          finish_reason="stop", latency_ms=1)  # fmt: skip

    @staticmethod
    def _ev(sentence: tuple[str, int]) -> dict[str, Any]:
        words = sentence[0].split()
        return {"evidence": " ".join(words[: min(14, len(words))]), "pages": [sentence[1]]}

    STEMS = (
        "Which statement about this passage is supported by the textbook",
        "Identify the claim that a careful student would accept as correct here",
        "Select the conclusion that follows directly from the explanation given",
        "Choose the description that matches the definition provided in class notes",
        "Pick the option a teacher would mark correct for this short revision prompt",
        "Determine which alternative correctly restates the principle being discussed",
        "Decide which answer reflects the property highlighted in the reading",
        "Find the response consistent with the worked example shown earlier",
    )

    def _mcq(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        count = int(re.search(r"Write (\d+) high-quality", request.prompt).group(1))  # type: ignore[union-attr]
        distribution = re.search(r"Distribution: ([^.\n]+)\.", request.prompt).group(1)  # type: ignore[union-attr]
        difficulties: list[str] = []
        for amount, level in re.findall(r"(\d+) (easy|medium|hard)", distribution):
            difficulties += [level] * int(amount)
        questions = []
        # Like a real model following "do not repeat these existing questions".
        fresh = [s for s in self.STEMS if s not in request.prompt] or list(self.STEMS)
        for i in range(count):
            sentence = sentences[i % len(sentences)]
            difficulty = difficulties[i] if i < len(difficulties) else "medium"
            stem = fresh[i % len(fresh)]
            if "3 N and 4 N" in sentence[0] and "numerical" in request.prompt:
                questions.append({
                    "question": "Two perpendicular force components are 3 N and 4 N. What is the magnitude of the resultant force?",
                    "options": ["1 N", "5 N", "7 N", "12 N"], "correct_option": "B",
                    "explanation": "The magnitude is sqrt(3^2 + 4^2) = 5 N, using the rule for rectangular components.",
                    "difficulty": difficulty, "question_type": "numerical", "cognitive_level": "apply",
                    "calculation": "sqrt(3**2 + 4**2)", "answer_value": 5, "answer_unit": "N", **self._ev(sentence),
                })  # fmt: skip
                continue
            questions.append({
                "question": f"{stem} (variant {i + 1})?",
                "options": [f"Statement {i}-a is accurate", f"Statement {i}-b is accurate", f"Statement {i}-c is accurate", f"Statement {i}-d is accurate"],
                "correct_option": "A", "explanation": f"The source states: {sentence[0][:120]}",
                "difficulty": difficulty, "question_type": "conceptual", "cognitive_level": "understand",
                "topic": "Vectors", **self._ev(sentence),
            })  # fmt: skip
        return {"questions": questions, "insufficient_source": False}

    def _mcq_review(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        return {"reviews": [{"index": 0, "answer_is_correct": True, "single_correct_answer": True, "ambiguous": False, "supported_by_source": True, "issues": []}]}  # fmt: skip

    def _summary(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        first = sentences[0]
        return {
            "overview": "This section introduces scalars, vectors and how vectors are added.",
            "detailed_summary": " ".join(s for s, _ in sentences[:4]),
            "key_concepts": [
                {
                    "concept": "Vector",
                    "explanation": "A quantity with magnitude and direction.",
                    **self._ev(first),
                }
            ],
            "important_points": [{"point": s, **self._ev((s, p))} for s, p in sentences[:3]],
        }

    def _notes(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        return {
            "title": "Vectors",
            "sections": [{"heading": "Scalars and vectors", "content_markdown": "A **vector** has magnitude and direction.",
                          "key_points": ["Velocity is a vector."], **self._ev(sentences[0])}],
        }  # fmt: skip

    def _topic_explanation(
        self, request: AIRequest, sentences: list[tuple[str, int]]
    ) -> dict[str, Any]:
        return {
            "topic": "Vectors", "what_it_is": "A vector is a quantity with magnitude and direction.",
            "why_it_matters": "Forces and velocities are vectors, so mechanics depends on them.",
            "explanation": "Vectors are drawn as arrows and added head to tail to find a resultant.",
            "example": "Components of 3 N and 4 N give a 5 N resultant.", "example_source": "source",
            "important_points": ["Direction matters."], "common_mistakes": ["Adding magnitudes directly."],
            **self._ev(sentences[0]),
        }  # fmt: skip

    def _learning_objectives(
        self, request: AIRequest, sentences: list[tuple[str, int]]
    ) -> dict[str, Any]:
        return {"objectives": [{"objective": "Distinguish between scalar and vector quantities.", "bloom_level": "understand", "verb": "distinguish"},
                               {"objective": "Calculate the magnitude of a vector from its components.", "bloom_level": "apply", "verb": "calculate"}]}  # fmt: skip

    def _definitions(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        target = next((s for s in sentences if "vector is" in s[0].lower()), sentences[0])
        return {"definitions": [
            {"term": "vector", "definition": "A physical quantity that has both magnitude and direction.", **self._ev(target)},
            {"term": "flux capacitor", "definition": "Not in the source.", "evidence": "a device for time travel", "pages": [99]},
        ]}  # fmt: skip

    def _formulas(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        target = next((s for s in sentences if "sqrt" in s[0]), sentences[0])
        return {"formulas": [{"name": "Magnitude of a vector", "expression_latex": "A = \\sqrt{A_x^2 + A_y^2}",
                              "expression_plain": "A = sqrt(Ax^2 + Ay^2)",
                              "variables": [{"symbol": "A_x", "meaning": "x-component", "unit": "N"}],
                              "units": "same as components", "conditions": None, "example_application": None, **self._ev(target)}]}  # fmt: skip

    def _concepts(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        return {
            "items": [
                {
                    "kind": "concept",
                    "name": "Resultant",
                    "content": "Single vector with the same effect.",
                    **self._ev(sentences[-1]),
                }
            ]
        }

    def _revision(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        return {"quick_notes": ["Vectors have direction."], "key_facts": [{"point": sentences[0][0], **self._ev(sentences[0])}],
                "checklist": ["I can add vectors head to tail."], "revision_sheet_markdown": "## Vectors\n\n- Magnitude and direction"}  # fmt: skip

    def _flashcards(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        count = int(re.search(r"Create (\d+) flashcards", request.prompt).group(1))  # type: ignore[union-attr]
        return {"cards": [{"front": f"Card {i}: what does the text say here?", "back": s[:120], "difficulty": "easy", **self._ev((s, p))}
                          for i, (s, p) in enumerate((sentences * 5)[:count])]}  # fmt: skip

    def _analysis(self, request: AIRequest, sentences: list[tuple[str, int]]) -> dict[str, Any]:
        return {"title": "Physics Grade 11", "subject": "Physics", "subject_confidence": 0.9, "class_level": "Grade 11",
                "class_confidence": 0.7, "chapter": "Vectors", "topics": ["Scalars", "Vectors"], "difficulty": "medium",
                "definitions": [{"term": "vector", "definition": "magnitude and direction", **self._ev(sentences[0])}]}  # fmt: skip

    def _connection_test(
        self, request: AIRequest, sentences: list[tuple[str, int]]
    ) -> dict[str, Any]:
        return {"ok": True, "message": "ready"}
