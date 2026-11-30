"""Admin access gate primitives (stdlib only).

* The admin signs in with ADMIN_ACCESS_SECRET (compared in constant time).
* The server issues an HMAC-SHA256 signed session token in an HttpOnly, SameSite=Strict
  cookie. The signing key is derived from SESSION_SECRET or ADMIN_ACCESS_SECRET, so
  rotating the admin secret invalidates every session.
* Unsafe requests must carry the `X-Studio-Request` header. Browsers cannot attach custom
  headers to cross-site requests without a CORS preflight, which this API never grants.
* Failed logins are rate limited per client address.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import deque
from dataclasses import dataclass

SESSION_COOKIE = "studio_session"
CSRF_HEADER = "x-studio-request"
TOKEN_VERSION = 1


def generate_secret(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def derive_key(secret: str, purpose: str) -> bytes:
    return hmac.new(
        secret.encode("utf-8"), f"taleem-studio:{purpose}".encode(), hashlib.sha256
    ).digest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(data: str) -> bytes:
    padding = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + padding)


@dataclass(frozen=True)
class SessionClaims:
    issued_at: int
    expires_at: int
    nonce: str


def issue_session_token(key: bytes, ttl_seconds: int, *, now: float | None = None) -> str:
    issued = int(now if now is not None else time.time())
    payload = {
        "v": TOKEN_VERSION,
        "iat": issued,
        "exp": issued + ttl_seconds,
        "n": secrets.token_urlsafe(12),
    }
    body = _b64(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    signature = _b64(hmac.new(key, body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{signature}"


def verify_session_token(
    key: bytes, token: str, *, now: float | None = None
) -> SessionClaims | None:
    if not token or token.count(".") != 1 or len(token) > 512:
        return None
    body, signature = token.split(".", 1)
    expected = _b64(hmac.new(key, body.encode("ascii"), hashlib.sha256).digest())
    if not hmac.compare_digest(expected, signature):
        return None
    try:
        payload = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(payload, dict) or payload.get("v") != TOKEN_VERSION:
        return None
    current = int(now if now is not None else time.time())
    try:
        issued, expires, nonce = int(payload["iat"]), int(payload["exp"]), str(payload["n"])
    except (KeyError, TypeError, ValueError):
        return None
    if expires <= current or issued > current + 60:
        return None
    return SessionClaims(issued_at=issued, expires_at=expires, nonce=nonce)


class LoginRateLimiter:
    """Sliding-window limiter for failed sign-in attempts, keyed by client address."""

    def __init__(self, max_attempts: int, window_seconds: int) -> None:
        self.max_attempts = max_attempts
        self.window_seconds = window_seconds
        self._failures: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        bucket = self._failures.setdefault(key, deque())
        while bucket and now - bucket[0] > self.window_seconds:
            bucket.popleft()
        return bucket

    def retry_after(self, key: str, *, now: float | None = None) -> int:
        """Seconds until another attempt is allowed (0 when allowed)."""
        current = now if now is not None else time.monotonic()
        with self._lock:
            bucket = self._prune(key, current)
            if len(bucket) < self.max_attempts:
                return 0
            return max(1, int(self.window_seconds - (current - bucket[0])) + 1)

    def record_failure(self, key: str, *, now: float | None = None) -> None:
        current = now if now is not None else time.monotonic()
        with self._lock:
            self._prune(key, current).append(current)

    def reset(self, key: str) -> None:
        with self._lock:
            self._failures.pop(key, None)


def origin_allowed(origin: str | None, allowed: list[str]) -> bool:
    """Requests without an Origin header (non-browser clients) are allowed here; they
    still need a valid session or bearer secret."""
    if not origin:
        return True
    if origin == "null":
        return False
    return origin.rstrip("/") in allowed


def host_allowed(host_header: str | None, allowed_hosts: list[str]) -> bool:
    if not host_header:
        return False
    host = host_header.strip().lower()
    if host.startswith("["):
        name = host.split("]", 1)[0] + "]"
    else:
        name = host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    allowed = {h.strip().lower() for h in allowed_hosts}
    return "*" in allowed or name in allowed or host in allowed
