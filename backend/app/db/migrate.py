"""Programmatic Alembic helpers (used by the CLI, the API entrypoint and tests)."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from app.db.session import get_engine

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def alembic_config() -> Config:
    config = Config(str(BACKEND_ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_ROOT / "app" / "migrations"))
    config.attributes["configure_logger"] = False
    return config


def upgrade_to_head() -> None:
    config = alembic_config()
    with get_engine().begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def current_revision() -> str | None:
    with get_engine().connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def head_revision() -> str | None:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def ensure_database_current() -> None:
    current, head = current_revision(), head_revision()
    if current != head:
        raise SystemExit(
            f"Database schema is at revision {current or 'none'}, expected {head}. "
            "Run `uv run alembic upgrade head` (or `python -m app.cli migrate`)."
        )
