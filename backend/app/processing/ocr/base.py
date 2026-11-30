"""OCR engine interface. Engines are replaceable (Tesseract today; PaddleOCR/RapidOCR or a
math-aware engine can be added by implementing `OcrEngine`)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from PIL import Image

LOW_WORD_CONFIDENCE = 60.0


@dataclass
class OcrWord:
    text: str
    confidence: float
    left: int
    top: int
    width: int
    height: int
    block: int
    paragraph: int
    line: int


@dataclass
class OcrResult:
    text: str
    words: list[OcrWord]
    image_width: int
    image_height: int
    engine: str
    engine_version: str | None
    languages: str
    psm: int
    notes: list[str] = field(default_factory=list)

    @property
    def word_count(self) -> int:
        return len(self.words)

    @property
    def mean_confidence(self) -> float | None:
        weighted = [(w.confidence, len(w.text)) for w in self.words if w.confidence >= 0]
        total = sum(length for _, length in weighted)
        if not total:
            return None
        return round(sum(conf * length for conf, length in weighted) / total, 2)

    @property
    def low_confidence_words(self) -> int:
        return sum(1 for w in self.words if 0 <= w.confidence < LOW_WORD_CONFIDENCE)

    def words_payload(self) -> dict[str, object]:
        return {
            "image_width": self.image_width,
            "image_height": self.image_height,
            "words": [
                [
                    w.text,
                    round(w.confidence, 1),
                    w.left,
                    w.top,
                    w.width,
                    w.height,
                    w.block,
                    w.paragraph,
                    w.line,
                ]
                for w in self.words
            ],
        }


@dataclass(frozen=True)
class OrientationResult:
    rotate_clockwise: int
    confidence: float
    script: str | None


class OcrUnavailable(Exception):
    pass


class OcrEngine(ABC):
    name: str

    @abstractmethod
    def available(self) -> bool: ...

    @abstractmethod
    def version(self) -> str | None: ...

    @abstractmethod
    def languages(self) -> list[str]: ...

    @abstractmethod
    def recognize(self, image: Image.Image, *, languages: str, psm: int, dpi: int) -> OcrResult: ...

    @abstractmethod
    def detect_orientation(self, image: Image.Image, *, dpi: int) -> OrientationResult | None: ...
