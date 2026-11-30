from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

HAS_STACK = all(
    importlib.util.find_spec(name) for name in ("fastapi", "sqlalchemy", "pymupdf", "PIL", "httpx")
)

# Pure-Python unit tests run anywhere; integration tests need the full dependency stack.
collect_ignore_glob = [] if HAS_STACK else ["integration/*"]


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]
