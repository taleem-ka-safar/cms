"""Editable product settings (stored in `app_settings`, edited from the Settings pages).

Secrets and infrastructure (API keys, hosts, paths) are environment-only and are never
part of these models.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PdfProfileName = Literal["original", "balanced", "web", "high_quality", "custom"]
ImageProfileName = Literal["original", "balanced", "web", "high_quality", "custom"]
OcrMode = Literal["auto", "force", "off"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PdfCustomProfile(StrictModel):
    dpi_threshold: int = Field(default=200, ge=72, le=1200)
    dpi_target: int = Field(default=150, ge=50, le=600)
    jpeg_quality: int = Field(default=80, ge=30, le=100)
    recompress_lossless_images: bool = False
    subset_fonts: bool = False
    strip_metadata: bool = False
    convert_to_grayscale: bool = False

    @model_validator(mode="after")
    def _check_dpi(self) -> PdfCustomProfile:
        if self.dpi_target >= self.dpi_threshold:
            raise ValueError("dpi_target must be lower than dpi_threshold")
        return self


class ImageCustomProfile(StrictModel):
    max_dimension: int = Field(default=2400, ge=256, le=12000)
    format: Literal["webp", "jpeg", "png", "avif"] = "webp"
    quality: int = Field(default=82, ge=30, le=100)
    lossless: bool = False
    strip_metadata: bool = True
    generate_avif: bool = False


class OcrSettings(StrictModel):
    mode: OcrMode = "auto"
    languages: str = Field(default="eng", pattern=r"^[a-z_]{3,8}(\+[a-z_]{3,8})*$")
    dpi: int = Field(default=300, ge=150, le=600)
    page_segmentation_mode: int = Field(default=3, ge=0, le=13)
    detect_orientation: bool = True
    deskew: bool = True
    adaptive_retry: bool = True
    low_confidence_threshold: float = Field(default=70.0, ge=0, le=100)
    ocr_images: bool = True
    min_text_chars_for_text_layer: int = Field(default=40, ge=0, le=2000)


class ProcessingSettings(StrictModel):
    default_pdf_profile: PdfProfileName = "balanced"
    default_image_profile: ImageProfileName = "balanced"
    pdf_custom: PdfCustomProfile = Field(default_factory=PdfCustomProfile)
    image_custom: ImageCustomProfile = Field(default_factory=ImageCustomProfile)
    ocr: OcrSettings = Field(default_factory=OcrSettings)
    thumbnail_width: int = Field(default=480, ge=120, le=1600)
    detect_tables: bool = True
    verify_optimized_output: bool = True


class PipelineSettings(StrictModel):
    auto_process_uploads: bool = True
    run_optimization: bool = True
    run_ocr: bool = True
    run_structure_detection: bool = True
    auto_ai_analysis: bool = False
    max_job_attempts: int = Field(default=3, ge=1, le=10)


class AITaskSettings(StrictModel):
    model: str | None = Field(default=None, max_length=120)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_output_tokens: int | None = Field(default=None, ge=256, le=64_000)


class AISettings(StrictModel):
    """Non-secret AI options. Provider, key and base URL come from the environment."""

    default_temperature: float | None = Field(default=None, ge=0, le=2)
    default_max_output_tokens: int | None = Field(default=None, ge=256, le=64_000)
    max_chunk_tokens: int = Field(default=6000, ge=1000, le=60_000)
    mcq_batch_size: int = Field(default=8, ge=1, le=20)
    ai_cross_check: bool = False
    content_language: Literal["en", "ur"] = "en"
    tasks: dict[str, AITaskSettings] = Field(default_factory=dict)


SETTINGS_MODELS: dict[str, type[StrictModel]] = {
    "processing": ProcessingSettings,
    "pipeline": PipelineSettings,
    "ai": AISettings,
}
