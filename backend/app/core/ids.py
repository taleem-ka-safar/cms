"""Identifier generation.

IDs are UUIDv7 strings: time-ordered (good index locality, natural creation ordering)
and globally unique, so records can later be synced to other systems without collisions.
"""

from __future__ import annotations

import secrets
import time
import uuid


def new_id() -> str:
    timestamp_ms = time.time_ns() // 1_000_000
    raw = bytearray(timestamp_ms.to_bytes(6, "big") + secrets.token_bytes(10))
    raw[6] = (raw[6] & 0x0F) | 0x70  # version 7
    raw[8] = (raw[8] & 0x3F) | 0x80  # RFC 4122 variant
    return str(uuid.UUID(bytes=bytes(raw)))


def short_id(value: str, length: int = 8) -> str:
    """Compact, human-friendly suffix (uses the random tail of a UUIDv7)."""
    return value.replace("-", "")[-length:]
