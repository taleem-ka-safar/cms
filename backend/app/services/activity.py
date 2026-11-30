from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.ids import new_id
from app.db.models import ActivityEvent


def record(
    db: Session,
    event_type: str,
    message: str,
    *,
    resource_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    db.add(
        ActivityEvent(
            id=new_id(),
            event_type=event_type,
            message=message[:1000],
            resource_id=resource_id,
            entity_type=entity_type,
            entity_id=entity_id,
            data=data or {},
        )
    )
