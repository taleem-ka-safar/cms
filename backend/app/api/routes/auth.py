from __future__ import annotations

from datetime import UTC, datetime
from http.cookies import SimpleCookie

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app import __version__
from app.api.deps import AppSettings, client_ip
from app.api.security import session_key
from app.core.errors import AuthError, RateLimitedError
from app.core.security import (
    SESSION_COOKIE,
    constant_time_equals,
    issue_session_token,
    verify_session_token,
)

router = APIRouter(prefix="/api", tags=["auth"])


class LoginRequest(BaseModel):
    secret: str = Field(min_length=1, max_length=512)


def _secure(request: Request, setting: str) -> bool:
    if setting == "true":
        return True
    if setting == "false":
        return False
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    return proto == "https"


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "version": __version__}


@router.post("/auth/login")
def login(
    body: LoginRequest, request: Request, response: Response, settings: AppSettings
) -> dict[str, object]:
    limiter = request.app.state.login_limiter
    ip = client_ip(request)
    wait = limiter.retry_after(ip)
    if wait:
        raise RateLimitedError(
            f"Too many failed sign-in attempts. Try again in {wait} seconds.",
            details={"retry_after": wait},
        )
    assert settings.admin_access_secret is not None
    if not constant_time_equals(body.secret, settings.admin_access_secret.get_secret_value()):
        limiter.record_failure(ip)
        raise AuthError("The access secret is not correct.", code="invalid_secret")
    limiter.reset(ip)
    ttl = settings.session_ttl_hours * 3600
    token = issue_session_token(session_key(settings), ttl)
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=ttl,
        httponly=True,
        samesite="strict",
        secure=_secure(request, settings.cookie_secure),
        path="/",
    )
    claims = verify_session_token(session_key(settings), token)
    assert claims is not None
    return {
        "authenticated": True,
        "expires_at": datetime.fromtimestamp(claims.expires_at, UTC).isoformat(),
    }


@router.post("/auth/logout")
def logout(request: Request, response: Response, settings: AppSettings) -> dict[str, bool]:
    response.delete_cookie(
        SESSION_COOKIE,
        path="/",
        httponly=True,
        samesite="strict",
        secure=_secure(request, settings.cookie_secure),
    )
    return {"authenticated": False}


@router.get("/auth/session")
def session(request: Request, settings: AppSettings) -> dict[str, object]:
    cookie: SimpleCookie = SimpleCookie()
    raw = request.headers.get("cookie")
    if raw:
        try:
            cookie.load(raw)
        except Exception:
            cookie = SimpleCookie()
    morsel = cookie.get(SESSION_COOKIE)
    claims = verify_session_token(session_key(settings), morsel.value) if morsel else None
    if claims is None:
        return {"authenticated": False}
    return {
        "authenticated": True,
        "expires_at": datetime.fromtimestamp(claims.expires_at, UTC).isoformat(),
    }
