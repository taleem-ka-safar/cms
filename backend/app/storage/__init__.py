from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.storage.base import StorageBackend


@lru_cache(maxsize=1)
def get_storage() -> StorageBackend:
    # Imported lazily so the pure storage modules stay importable without settings.
    from app.core.config import get_settings
    from app.storage.local import LocalStorage

    settings = get_settings()
    if settings.storage_backend == "local":
        assert settings.storage_local_root is not None
        return LocalStorage(settings.storage_local_root)
    raise RuntimeError(f"unsupported storage backend: {settings.storage_backend}")


def reset_storage_cache() -> None:
    get_storage.cache_clear()


__all__ = ["get_storage", "reset_storage_cache"]
