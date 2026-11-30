"""Adaptive OCR for a single page image."""

from __future__ import annotations

import math
import statistics
import time
from dataclasses import dataclass, field
from functools import lru_cache

from PIL import Image

from app.processing.ocr import preprocess
from app.processing.ocr.base import OcrEngine, OcrResult
from app.processing.ocr.tesseract import TesseractEngine
from app.schemas.settings import OcrSettings


@lru_cache(maxsize=4)
def get_engine(command: str = "tesseract", timeout: int = 180) -> OcrEngine:
    return TesseractEngine(command=command, timeout=timeout)


@dataclass
class OcrAttempt:
    strategy: str
    psm: int
    confidence: float | None
    words: int
    duration_ms: int


@dataclass
class OcrOutcome:
    result: OcrResult
    strategy: str
    confidence: float | None
    rotation_applied: int = 0
    skew_corrected: float = 0.0
    attempts: list[OcrAttempt] = field(default_factory=list)
    low_confidence: bool = False

    def settings_record(self, settings: OcrSettings) -> dict[str, object]:
        return {
            "languages": self.result.languages,
            "psm": self.result.psm,
            "dpi": settings.dpi,
            "strategy": self.strategy,
            "rotation_applied": self.rotation_applied,
            "skew_corrected": self.skew_corrected,
            "attempts": [a.__dict__ for a in self.attempts],
        }


def _score(result: OcrResult) -> float:
    conf = result.mean_confidence or 0.0
    return conf * math.log1p(result.word_count)


def run_ocr(
    engine: OcrEngine,
    image: Image.Image,
    settings: OcrSettings,
    *,
    languages: str | None = None,
    psm: int | None = None,
    dpi: int | None = None,
) -> OcrOutcome:
    langs = languages or settings.languages
    psm = psm if psm is not None else settings.page_segmentation_mode
    dpi = dpi or settings.dpi
    working = preprocess.light(image)
    rotation = 0
    if settings.detect_orientation:
        orientation = engine.detect_orientation(working, dpi=dpi)
        if (
            orientation
            and orientation.rotate_clockwise in {90, 180, 270}
            and orientation.confidence >= 1.5
        ):
            rotation = orientation.rotate_clockwise
            working = working.rotate(-rotation, expand=True)
    skew = 0.0
    if settings.deskew:
        working, skew = preprocess.deskew(working)

    attempts: list[OcrAttempt] = []

    def attempt(strategy: str, img: Image.Image, mode: int) -> OcrResult:
        started = time.monotonic()
        result = engine.recognize(img, languages=langs, psm=mode, dpi=dpi)
        attempts.append(
            OcrAttempt(
                strategy,
                mode,
                result.mean_confidence,
                result.word_count,
                int((time.monotonic() - started) * 1000),
            )
        )
        return result

    best = attempt("light", working, psm)
    best_strategy = "light"
    threshold = settings.low_confidence_threshold
    if settings.adaptive_retry and (best.mean_confidence or 0) < threshold:
        candidates: list[tuple[str, Image.Image, int]] = [
            ("binarized", preprocess.binarize(working), psm)
        ]
        heights = [w.height for w in best.words if w.confidence >= 0]
        if heights and statistics.median(heights) < 22 and max(working.size) < 7000:
            candidates.append(("upscaled", preprocess.upscale(working), psm))
        if psm != 6:
            candidates.append(("single_block", working, 6))
        for strategy, img, mode in candidates:
            result = attempt(strategy, img, mode)
            if _score(result) > _score(best) * 1.05:
                best, best_strategy = result, strategy
            if (best.mean_confidence or 0) >= threshold:
                break
    confidence = best.mean_confidence
    return OcrOutcome(
        result=best,
        strategy=best_strategy,
        confidence=confidence,
        rotation_applied=rotation,
        skew_corrected=skew,
        attempts=attempts,
        low_confidence=confidence is None or confidence < threshold,
    )
