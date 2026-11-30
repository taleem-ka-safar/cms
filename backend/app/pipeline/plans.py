"""Stage plans: which stages a job runs, chosen per file kind and settings."""

from __future__ import annotations

from app.db.enums import FileKind
from app.jobs.queue import StageSpec
from app.schemas.settings import PipelineSettings

VALIDATE = StageSpec("validate", "Validate file")
INSPECT = StageSpec("inspect", "Extract metadata")
PREVIEWS = StageSpec("previews", "Generate previews", critical=False)
OPTIMIZE = StageSpec("optimize", "Optimize file", critical=False)
EXTRACT = StageSpec("extract_text", "Extract text")
OCR = StageSpec("ocr", "OCR", critical=False)
NORMALIZE = StageSpec("normalize", "Clean text")
STRUCTURE = StageSpec("structure", "Detect chapters & topics", critical=False)
CLASSIFY = StageSpec("classify", "Classify document", critical=False)
INDEX = StageSpec("index", "Update search index", critical=False)
AI_ANALYSIS = StageSpec("ai_analysis", "AI document analysis", critical=False)


def pipeline_plan(
    file_kind: str,
    settings: PipelineSettings,
    *,
    optimize: bool = True,
    ocr_enabled: bool = True,
    libreoffice: bool = False,
    ai_available: bool = False,
    run_ai_analysis: bool | None = None,
) -> list[StageSpec]:
    stages = [VALIDATE, INSPECT]
    if file_kind in {FileKind.PDF, FileKind.IMAGE} or libreoffice:
        stages.append(PREVIEWS)
    if file_kind in {FileKind.PDF, FileKind.IMAGE} and settings.run_optimization and optimize:
        stages.append(OPTIMIZE)
    if file_kind != FileKind.IMAGE:
        stages.append(EXTRACT)
    if file_kind in {FileKind.PDF, FileKind.IMAGE} and settings.run_ocr and ocr_enabled:
        stages.append(OCR)
    stages.append(NORMALIZE)
    if file_kind != FileKind.IMAGE and settings.run_structure_detection:
        stages.append(STRUCTURE)
    stages += [CLASSIFY, INDEX]
    wants_ai = settings.auto_ai_analysis if run_ai_analysis is None else run_ai_analysis
    if wants_ai and ai_available:
        stages.append(AI_ANALYSIS)
    return stages


def ocr_plan(*, restructure: bool) -> list[StageSpec]:
    stages = [StageSpec("ocr", "OCR"), NORMALIZE]
    if restructure:
        stages.append(STRUCTURE)
    stages.append(INDEX)
    return stages


def structure_plan() -> list[StageSpec]:
    return [StageSpec("structure", "Detect chapters & topics"), INDEX]
