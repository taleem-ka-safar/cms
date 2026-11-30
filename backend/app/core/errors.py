"""Domain errors.

API handlers translate `AppError` subclasses into structured JSON responses:
`{"error": {"code": ..., "message": ..., "details": ...}}`.

Processing code distinguishes between failures worth retrying (`RetryableError`, e.g. a
rate-limited AI provider) and permanent failures (`PermanentError`, e.g. a corrupted PDF),
so the job queue never burns retries on errors that cannot succeed.
"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    status_code = 400
    code = "bad_request"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: Any = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code
        self.details = details


class NotFoundError(AppError):
    status_code = 404
    code = "not_found"


class ConflictError(AppError):
    status_code = 409
    code = "conflict"


class ValidationFailed(AppError):
    status_code = 422
    code = "validation_failed"


class UnsupportedFileError(ValidationFailed):
    code = "unsupported_file"


class PayloadTooLarge(AppError):
    status_code = 413
    code = "payload_too_large"


class AuthError(AppError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(AppError):
    status_code = 403
    code = "forbidden"


class RateLimitedError(AppError):
    status_code = 429
    code = "rate_limited"


class ServiceUnavailable(AppError):
    status_code = 503
    code = "service_unavailable"


# ---------------------------------------------------------------- processing


class ProcessingError(Exception):
    """Base class for pipeline failures."""

    retryable = False

    def __init__(self, message: str, *, details: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details


class RetryableError(ProcessingError):
    retryable = True


class PermanentError(ProcessingError):
    retryable = False


class JobCancelled(Exception):
    """Raised inside a running job when cancellation was requested."""
