from __future__ import annotations

import hashlib
import os
import shutil
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import BinaryIO

from app.storage.base import (
    ImmutableObjectError,
    InvalidKeyError,
    StorageBackend,
    StorageError,
    StoredObject,
    validate_key,
)

PROTECTED_PREFIXES = ("originals/",)
_COPY_BUFFER = 1024 * 1024


class LocalStorage(StorageBackend):
    name = "local"

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    # ----------------------------------------------------------------- paths
    def _path(self, key: str) -> Path:
        validate_key(key)
        path = (self.root / key).resolve()
        if path != self.root and self.root not in path.parents:
            raise InvalidKeyError(f"key escapes storage root: {key!r}")
        return path

    def filesystem_path(self, key: str) -> Path | None:
        path = self._path(key)
        return path if path.is_file() else None

    # ----------------------------------------------------------------- write
    def _finalize(self, tmp_path: Path, target: Path, *, immutable: bool) -> None:
        if immutable:
            # Atomic "create if absent": link() fails if the target already exists,
            # so an immutable object can never be overwritten, even by a race.
            try:
                os.link(tmp_path, target)
            except FileExistsError as exc:
                raise ImmutableObjectError(f"object already exists: {target.name}") from exc
            finally:
                tmp_path.unlink(missing_ok=True)
            target.chmod(stat.S_IRUSR | stat.S_IRGRP)
        else:
            tmp_path.replace(target)

    def put_file(self, key: str, source: Path, *, immutable: bool = False) -> StoredObject:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as out, source.open("rb") as src:
                while chunk := src.read(_COPY_BUFFER):
                    digest.update(chunk)
                    size += len(chunk)
                    out.write(chunk)
                out.flush()
                os.fsync(out.fileno())
            self._finalize(tmp_path, target, immutable=immutable)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
        return StoredObject(key=key, size=size, sha256=digest.hexdigest())

    def put_bytes(self, key: str, data: bytes, *, immutable: bool = False) -> StoredObject:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".tmp-")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as out:
                out.write(data)
                out.flush()
                os.fsync(out.fileno())
            self._finalize(tmp_path, target, immutable=immutable)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
        return StoredObject(key=key, size=len(data), sha256=hashlib.sha256(data).hexdigest())

    # ------------------------------------------------------------------ read
    def open(self, key: str) -> BinaryIO:
        path = self._path(key)
        if not path.is_file():
            raise StorageError(f"object not found: {key}")
        return path.open("rb")

    def read_bytes(self, key: str) -> bytes:
        with self.open(key) as handle:
            return handle.read()

    def exists(self, key: str) -> bool:
        return self._path(key).is_file()

    def size(self, key: str) -> int:
        path = self._path(key)
        if not path.is_file():
            raise StorageError(f"object not found: {key}")
        return path.stat().st_size

    @contextmanager
    def local_path(self, key: str) -> Iterator[Path]:
        path = self._path(key)
        if not path.is_file():
            raise StorageError(f"object not found: {key}")
        yield path

    # ---------------------------------------------------------------- delete
    def delete(self, key: str) -> None:
        if key.startswith(PROTECTED_PREFIXES):
            raise ImmutableObjectError("original files are never deleted by the application")
        path = self._path(key)
        with suppress(FileNotFoundError):
            path.unlink()

    def delete_tree(self, prefix: str) -> None:
        """Remove a derived prefix (e.g. regenerated previews). Originals are protected."""
        if prefix.startswith(PROTECTED_PREFIXES) or not prefix.strip("/"):
            raise ImmutableObjectError("refusing to delete protected prefix")
        path = self._path(prefix.rstrip("/"))
        if path.is_dir():
            shutil.rmtree(path)

    # ------------------------------------------------------------- listing
    def iter_keys(self, prefix: str) -> Iterator[str]:
        base = self._path(prefix.rstrip("/")) if prefix.strip("/") else self.root
        if base.is_file():
            yield prefix
            return
        if not base.is_dir():
            return
        for path in base.rglob("*"):
            if path.is_file() and not path.name.startswith(".tmp-"):
                yield path.relative_to(self.root).as_posix()

    def usage_bytes(self, prefix: str) -> int:
        base = self._path(prefix.rstrip("/")) if prefix.strip("/") else self.root
        if base.is_file():
            return base.stat().st_size
        if not base.is_dir():
            return 0
        total = 0
        for path in base.rglob("*"):
            if path.is_file():
                with suppress(OSError):
                    total += path.stat().st_size
        return total

    def free_bytes(self) -> int:
        return shutil.disk_usage(self.root).free
