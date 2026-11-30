"""Access gate middleware (pure ASGI).

Order of checks for every request:
1. Host header must be an allowed host (blocks DNS-rebinding attacks on localhost).
2. /api/* (except health and the auth endpoints) requires authentication: a valid
   session cookie, or `Authorization: Bearer <ADMIN_ACCESS_SECRET>` for scripts.
3. Unsafe methods authenticated by cookie must send `X-Studio-Request: 1` (CSRF), and a
   present Origin header must be in ALLOWED_ORIGINS.
4. Request bodies are size-limited before they are read.
Responses get conservative security headers.
"""

from __future__ import annotations

import ipaddress
import json
import re
from collections.abc import Awaitable, Callable, MutableMapping
from http.cookies import SimpleCookie
from typing import Any

from app.core.config import Settings
from app.core.security import (
    CSRF_HEADER,
    SESSION_COOKIE,
    LoginRateLimiter,
    constant_time_equals,
    derive_key,
    host_allowed,
    origin_allowed,
    verify_session_token,
)

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

PUBLIC_PATHS = {"/api/health", "/api/auth/login", "/api/auth/session", "/api/auth/logout"}
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CHUNK_PATH = re.compile(r"^/api/uploads/[^/]+/chunks/\d+$")
JSON_BODY_LIMIT = 4 * 1024 * 1024

SECURITY_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"SAMEORIGIN"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
]


def session_key(settings: Settings) -> bytes:
    secret = settings.session_secret or settings.admin_access_secret
    assert secret is not None, "ADMIN_ACCESS_SECRET must be configured"
    return derive_key(secret.get_secret_value(), "session")


def _headers(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}


def client_ip(scope: Scope, settings: Settings) -> str:
    client = scope.get("client")
    peer = client[0] if client else "unknown"
    trusted = set(settings.trusted_proxies)
    forwarded = _headers(scope).get("x-forwarded-for")
    if forwarded and peer in trusted:
        for hop in reversed([h.strip() for h in forwarded.split(",") if h.strip()]):
            if hop not in trusted:
                try:
                    ipaddress.ip_address(hop)
                    return hop
                except ValueError:
                    break
    return peer


def is_authenticated(scope: Scope, settings: Settings) -> tuple[bool, str | None]:
    """Returns (authenticated, method) where method is 'cookie' or 'bearer'."""
    headers = _headers(scope)
    authorization = headers.get("authorization", "")
    if authorization.lower().startswith("bearer ") and settings.admin_access_secret is not None:
        token = authorization[7:].strip()
        if token and constant_time_equals(token, settings.admin_access_secret.get_secret_value()):
            return True, "bearer"
    cookie_header = headers.get("cookie")
    if cookie_header:
        cookie: SimpleCookie = SimpleCookie()
        try:
            cookie.load(cookie_header)
        except Exception:
            return False, None
        morsel = cookie.get(SESSION_COOKIE)
        if (
            morsel is not None
            and verify_session_token(session_key(settings), morsel.value) is not None
        ):
            return True, "cookie"
    return False, None


class SecurityMiddleware:
    def __init__(self, app: ASGIApp, settings: Settings, rate_limiter: LoginRateLimiter) -> None:
        self.app = app
        self.settings = settings
        self.rate_limiter = rate_limiter

    async def _reject(self, send: Send, status: int, code: str, message: str) -> None:
        body = json.dumps({"error": {"code": code, "message": message}}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"cache-control", b"no-store"),
                    *SECURITY_HEADERS,
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = _headers(scope)
        if not host_allowed(headers.get("host"), self.settings.allowed_hosts):
            await self._reject(
                send, 400, "invalid_host", "Requests for this host name are not accepted."
            )
            return
        path: str = scope.get("path", "")
        method: str = scope.get("method", "GET")

        if path.startswith("/api/"):
            length = headers.get("content-length")
            limit = (
                self.settings.upload_chunk_bytes + 65536
                if CHUNK_PATH.match(path)
                else JSON_BODY_LIMIT
            )
            if length and length.isdigit() and int(length) > limit:
                await self._reject(send, 413, "payload_too_large", "The request body is too large.")
                return
            if method in UNSAFE_METHODS or path == "/api/auth/login":
                origin = headers.get("origin")
                if not origin_allowed(origin, self.settings.allowed_origins):
                    await self._reject(
                        send, 403, "origin_not_allowed",
                        f"Origin {origin} is not allowed. Add it to ALLOWED_ORIGINS if this is your admin URL.",
                    )  # fmt: skip
                    return
            if path not in PUBLIC_PATHS:
                authenticated, mechanism = is_authenticated(scope, self.settings)
                if not authenticated:
                    await self._reject(
                        send, 401, "unauthorized", "Sign in to the studio to continue."
                    )
                    return
                if (
                    method in UNSAFE_METHODS
                    and mechanism == "cookie"
                    and headers.get(CSRF_HEADER) != "1"
                ):
                    await self._reject(send, 403, "csrf_failed", "Missing X-Studio-Request header.")
                    return
            elif method in UNSAFE_METHODS and headers.get(CSRF_HEADER) != "1":
                await self._reject(send, 403, "csrf_failed", "Missing X-Studio-Request header.")
                return
            scope.setdefault("state", {})["client_ip"] = client_ip(scope, self.settings)

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                extra = [(k, v) for k, v in SECURITY_HEADERS if k not in existing]
                if b"cache-control" not in existing:
                    extra.append((b"cache-control", b"no-store"))
                message["headers"] = [*message.get("headers", []), *extra]
            await send(message)

        await self.app(scope, receive, send_with_headers)
