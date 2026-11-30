"""Storage backend interface.

Application code never builds filesystem paths. It asks `app.storage.keys` for an object
key and a `StorageBackend` for the bytes. Swapping local storage for S3/R2 means adding a
new backend class; nothing else changes.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

KEY_PATTERN = re.compile(r"^[a-z0-9][a-z0-9/_.\-]{0,590}$")


class StorageError(Exception):
    pass


class InvalidKeyError(StorageError):
    pass


class ImmutableObjectError(StorageError):
    pass


def validate_key(key: str) -> str:
    if not KEY_PATTERN.match(key):
        raise InvalidKeyError(f"invalid storage key: {key!r}")
    parts = key.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise InvalidKeyError(f"invalid storage key: {key!r}")
    return key


@dataclass(frozen=True)
class StoredObject:
    key: str
    size: int
    sha256: str | None = None


class StorageBackend(ABC):
    name: str

    @abstractmethod
    def put_file(self, key: str, source: Path, *, immutable: bool = False) -> StoredObject:
        """Copy a local file into storage."""

    @abstractmethod
    def put_bytes(self, key: str, data: bytes, *, immutable: bool = False) -> StoredObject:
        """Store bytes."""

    @abstractmethod
    def open(self, key: str) -> BinaryIO:
        """Open an object for binary reading."""

    @abstractmethod
    def read_bytes(self, key: str) -> bytes: ...

    @abstractmethod
    def exists(self, key: str) -> bool: ...

    @abstractmethod
    def size(self, key: str) -> int: ...

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete a derived object. Originals are protected and cannot be deleted."""

    @abstractmethod
    def iter_keys(self, prefix: str) -> Iterator[str]: ...

    @abstractmethod
    def usage_bytes(self, prefix: str) -> int: ...

    @contextmanager
    def local_path(self, key: str) -> Iterator[Path]:
        """Yield a filesystem path to the object (processing libraries need paths).

        Remote backends download to a temporary file; the local backend yields the real
        path, which callers must treat as read-only.
        """
        raise NotImplementedError
        yield Path()  # pragma: no cover

    def filesystem_path(self, key: str) -> Path | None:
        """Direct path for efficient streaming responses, if the backend is local."""
        return None
