"""Registers every job kind with the runner. Import this module before running jobs."""

from __future__ import annotations

from app.db.enums import JobKind
from app.pipeline.resource_stages import (
    RESOURCE_STAGES,
    pipeline_on_finish,
    pipeline_on_start,
    stage_index,
    stage_normalize,
    stage_ocr,
    stage_structure,
)
from app.pipeline.runner import JobHandler, register

_registered = False


def register_all() -> None:
    global _registered
    if _registered:
        return
    from app.pipeline import ai_stages, export_stages

    register(
        JobKind.PIPELINE,
        JobHandler(
            stages={**RESOURCE_STAGES, "ai_analysis": ai_stages.stage_ai_analysis},
            on_start=pipeline_on_start,
            on_finish=pipeline_on_finish,
        ),
    )
    register(
        JobKind.OCR,
        JobHandler(
            stages={
                "ocr": stage_ocr,
                "normalize": stage_normalize,
                "structure": stage_structure,
                "index": stage_index,
            },
            on_finish=ai_stages.touch_resource_on_finish,
        ),
    )
    register(JobKind.ANALYSIS, ai_stages.ANALYSIS_HANDLER)
    register(JobKind.GENERATION, ai_stages.GENERATION_HANDLER)
    register(JobKind.EXPORT, export_stages.EXPORT_HANDLER)
    _registered = True
