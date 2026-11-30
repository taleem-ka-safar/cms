from __future__ import annotations

import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

SECRET = "test-access-secret-0123456789"


def _reset_caches() -> None:
    from app.ai import registry
    from app.core.config import reset_settings_cache
    from app.db.session import reset_engine
    from app.storage import reset_storage_cache

    reset_settings_cache()
    reset_engine()
    reset_storage_cache()
    registry._limiter = None
    registry.set_provider_override(None)


def _base_env(monkeypatch: pytest.MonkeyPatch, data_dir: Path) -> None:
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("ADMIN_ACCESS_SECRET", SECRET)
    monkeypatch.setenv("STUDIO_ENV", "test")
    monkeypatch.setenv("WORKER_CONCURRENCY", "1")
    monkeypatch.setenv("AI_PROVIDER", "none")
    monkeypatch.setenv("AI_REQUESTS_PER_MINUTE", "100000")
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    for name in (
        "DATABASE_URL",
        "AI_API_KEY",
        "AI_MODEL",
        "AI_BASE_URL",
        "LIBREOFFICE_CMD",
        "STORAGE_LOCAL_ROOT",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(scope="session")
def template_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    data_dir = tmp_path_factory.mktemp("template")
    mp = pytest.MonkeyPatch()
    try:
        _base_env(mp, data_dir)
        _reset_caches()
        from app.db.migrate import upgrade_to_head

        upgrade_to_head()
        _reset_caches()
    finally:
        mp.undo()
    return data_dir / "db" / "studio.db"


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, template_db: Path) -> Iterator[Any]:
    data_dir = tmp_path / "data"
    (data_dir / "db").mkdir(parents=True)
    shutil.copy(template_db, data_dir / "db" / "studio.db")
    _base_env(monkeypatch, data_dir)
    _reset_caches()
    from app.core.config import get_settings

    yield get_settings()
    _reset_caches()


@pytest.fixture()
def app(env: Any) -> Any:
    from app.main import create_app

    return create_app()


@pytest.fixture()
def anon(app: Any) -> Iterator[Any]:
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="http://localhost", headers={"X-Studio-Request": "1"}) as client:
        yield client


@pytest.fixture()
def client(anon: Any) -> Any:
    response = anon.post("/api/auth/login", json={"secret": SECRET})
    assert response.status_code == 200, response.text
    return anon


@pytest.fixture()
def docs(tmp_path: Path) -> Any:
    from tests.integration import documents

    class Docs:
        def __getattr__(self, name: str) -> Any:
            builder = getattr(documents, name)
            return lambda *a, **kw: builder(tmp_path / "fixtures", *a, **kw)

    (tmp_path / "fixtures").mkdir(exist_ok=True)
    return Docs()


def upload_file(client: Any, path: Path, *, batch_id: str | None = None, options: dict[str, Any] | None = None,
                duplicate_action: str = "ask", relative_path: str | None = None, chunk_size: int | None = None) -> dict[str, Any]:  # fmt: skip
    """Drive the chunked upload protocol exactly like the browser does."""
    data = path.read_bytes()
    created = client.post(
        "/api/uploads",
        json={"filename": path.name, "size_bytes": len(data), "batch_id": batch_id, "options": options or {},
              "relative_path": relative_path},
    )  # fmt: skip
    assert created.status_code == 201, created.text
    upload = created.json()
    size = chunk_size or upload["chunk_size"]
    assert size == upload["chunk_size"]
    for index in range(upload["total_chunks"]):
        part = data[index * size : (index + 1) * size]
        response = client.put(
            f"/api/uploads/{upload['id']}/chunks/{index}",
            content=part,
            headers={"Content-Type": "application/octet-stream"},
        )
        assert response.status_code == 200, response.text
    completed = client.post(
        f"/api/uploads/{upload['id']}/complete", json={"duplicate_action": duplicate_action}
    )
    return {"status_code": completed.status_code, **completed.json()}


def run_jobs() -> int:
    from app.worker.main import run_until_empty

    return run_until_empty("test-worker")
