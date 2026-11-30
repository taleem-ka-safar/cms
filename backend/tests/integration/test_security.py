from __future__ import annotations

from typing import Any

import pytest

from tests.integration.conftest import SECRET


def test_health_is_public(anon: Any) -> None:
    response = anon.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_api_requires_authentication(anon: Any) -> None:
    response = anon.get("/api/resources")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_login_wrong_secret_and_rate_limit(anon: Any) -> None:
    for _ in range(5):
        response = anon.post("/api/auth/login", json={"secret": "wrong-secret-value"})
        assert response.status_code == 401
    response = anon.post("/api/auth/login", json={"secret": SECRET})
    assert response.status_code == 429
    assert "Too many" in response.json()["error"]["message"]


def test_login_sets_httponly_strict_cookie(anon: Any) -> None:
    response = anon.post("/api/auth/login", json={"secret": SECRET})
    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert anon.get("/api/auth/session").json()["authenticated"] is True
    assert anon.get("/api/resources").status_code == 200
    anon.post("/api/auth/logout")
    anon.cookies.clear()
    assert anon.get("/api/resources").status_code == 401


def test_csrf_header_required_for_cookie_sessions(client: Any) -> None:
    response = client.post(
        "/api/taxonomy/tags", json={"name": "Board: FBISE"}, headers={"X-Studio-Request": ""}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "csrf_failed"
    assert client.post("/api/taxonomy/tags", json={"name": "Board: FBISE"}).status_code == 201


def test_foreign_origin_rejected(client: Any) -> None:
    response = client.post(
        "/api/taxonomy/tags", json={"name": "x"}, headers={"Origin": "https://evil.example"}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "origin_not_allowed"


def test_unknown_host_rejected(app: Any) -> None:
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="http://evil.example") as client:
        response = client.get("/api/health")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_host"


def test_bearer_secret_for_scripts(app: Any) -> None:
    from fastapi.testclient import TestClient

    with TestClient(app, base_url="http://localhost") as client:
        assert (
            client.get("/api/resources", headers={"Authorization": f"Bearer {SECRET}"}).status_code
            == 200
        )
        assert (
            client.get("/api/resources", headers={"Authorization": "Bearer nope"}).status_code
            == 401
        )


def test_security_headers_present(anon: Any) -> None:
    response = anon.get("/api/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"


def test_ai_settings_never_expose_keys(client: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    body = client.get("/api/settings/ai").json()
    text = str(body)
    assert "api_key_configured" in text
    assert SECRET not in text


def test_startup_refuses_missing_or_short_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import Settings

    monkeypatch.delenv("ADMIN_ACCESS_SECRET", raising=False)
    assert any(
        "ADMIN_ACCESS_SECRET" in p for p in Settings(ADMIN_ACCESS_SECRET=None).security_problems()
    )  # type: ignore[call-arg]
    assert any("at least" in p for p in Settings(ADMIN_ACCESS_SECRET="short").security_problems())  # type: ignore[call-arg]


def test_network_bind_requires_explicit_opt_in() -> None:
    from app.core.config import Settings

    settings = Settings(ADMIN_ACCESS_SECRET=SECRET, BACKEND_HOST="0.0.0.0")  # type: ignore[call-arg]
    assert any("ALLOW_NETWORK_ACCESS" in p for p in settings.security_problems())
    allowed = Settings(
        ADMIN_ACCESS_SECRET=SECRET, BACKEND_HOST="0.0.0.0", ALLOW_NETWORK_ACCESS=True
    )  # type: ignore[call-arg]
    assert allowed.security_problems() == []


def test_oversized_body_rejected_before_reading(client: Any) -> None:
    response = client.post(
        "/api/taxonomy/tags",
        content=b"{}",
        headers={"Content-Length": str(50 * 1024 * 1024), "Content-Type": "application/json"},
    )
    assert response.status_code == 413
