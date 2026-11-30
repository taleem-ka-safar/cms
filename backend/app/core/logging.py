from __future__ import annotations

import logging
import sys

_CONFIGURED = False

# Never log these keys even if they end up in structured log extras.
REDACTED_KEYS = {"authorization", "cookie", "api_key", "secret", "password", "token"}


class RedactingFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        for key in list(record.__dict__):
            if any(marker in key.lower() for marker in REDACTED_KEYS):
                record.__dict__[key] = "[redacted]"
        return True


def configure_logging(level: str = "INFO", *, component: str = "api") -> None:
    global _CONFIGURED
    if _CONFIGURED:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(
        logging.Formatter(
            f"%(asctime)s %(levelname)-7s [{component}] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    handler.addFilter(RedactingFilter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    # Third-party libraries are noisy at INFO.
    for noisy in ("httpx", "httpcore", "multipart", "PIL"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    _CONFIGURED = True
