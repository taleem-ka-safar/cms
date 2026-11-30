"""Export destinations.

Only `LocalDestination` exists today: the package is written to storage and offered as a
download. Future destinations (Taleem Ka Safar platform API, S3/R2 bucket, LMS, webhook)
implement the same interface and receive the same package / `ResourcePayloadV1` payloads,
so nothing upstream changes when they are added.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from app.storage import get_storage, keys


@dataclass(frozen=True)
class DeliveryResult:
    destination: str
    location: str
    size_bytes: int
    sha256: str | None


class ExportDestination(ABC):
    name: str

    @abstractmethod
    def deliver(self, export_id: str, package: Path, filename: str) -> DeliveryResult: ...


class LocalDestination(ExportDestination):
    name = "local"

    def deliver(self, export_id: str, package: Path, filename: str) -> DeliveryResult:
        key = keys.export_key(export_id, filename)
        obj = get_storage().put_file(key, package)
        return DeliveryResult(self.name, key, obj.size, obj.sha256)


DESTINATIONS: dict[str, type[ExportDestination]] = {"local": LocalDestination}


def get_destination(name: str) -> ExportDestination:
    if name not in DESTINATIONS:
        raise ValueError(f"export destination '{name}' is not available")
    return DESTINATIONS[name]()
