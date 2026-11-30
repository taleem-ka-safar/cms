from __future__ import annotations

from typing import TypeVar, cast

from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.db.models import AppSetting
from app.schemas.settings import (
    SETTINGS_MODELS,
    AISettings,
    PipelineSettings,
    ProcessingSettings,
    StrictModel,
)

T = TypeVar("T", bound=StrictModel)


def load_settings(db: Session, key: str, model: type[T]) -> T:
    row = db.get(AppSetting, key)
    if row is None or not row.value:
        return model()
    try:
        return model.model_validate(row.value)
    except ValidationError:
        # Stored settings from an older version may no longer validate; fall back to
        # defaults merged with whatever fields are still valid.
        valid = {k: v for k, v in row.value.items() if k in model.model_fields}
        try:
            return model.model_validate(valid)
        except ValidationError:
            return model()


def save_settings(db: Session, key: str, value: StrictModel) -> StrictModel:
    expected = SETTINGS_MODELS[key]
    validated = expected.model_validate(value.model_dump())
    row = db.get(AppSetting, key)
    data = validated.model_dump(mode="json")
    if row is None:
        db.add(AppSetting(key=key, value=data))
    else:
        row.value = data
    db.flush()
    return validated


def processing_settings(db: Session) -> ProcessingSettings:
    return cast(ProcessingSettings, load_settings(db, "processing", ProcessingSettings))


def pipeline_settings(db: Session) -> PipelineSettings:
    return cast(PipelineSettings, load_settings(db, "pipeline", PipelineSettings))


def ai_settings(db: Session) -> AISettings:
    return cast(AISettings, load_settings(db, "ai", AISettings))
