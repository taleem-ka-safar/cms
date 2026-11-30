from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.db.session import get_db

DB = Annotated[Session, Depends(get_db)]


def settings_dep() -> Settings:
    return get_settings()


AppSettings = Annotated[Settings, Depends(settings_dep)]


def client_ip(request: Request) -> str:
    state = request.scope.get("state") or {}
    return str(state.get("client_ip") or (request.client.host if request.client else "unknown"))
