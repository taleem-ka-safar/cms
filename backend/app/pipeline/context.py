from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.errors import JobCancelled
from app.core.timeutil import utcnow
from app.db.models import Job, JobStage
from app.db.session import session_scope

PROGRESS_INTERVAL = 1.0


@dataclass
class StageResult:
    status: str = "completed"  # completed | skipped
    message: str | None = None
    details: dict[str, Any] = field(default_factory=dict)
    warnings: int = 0

    @classmethod
    def skipped(cls, message: str, **details: Any) -> StageResult:
        return cls(status="skipped", message=message, details=details)


class StageContext:
    """What a stage function gets: identifiers, a work directory, progress reporting and
    cooperative cancellation. Progress written here is the job's real progress."""

    def __init__(
        self,
        *,
        job_id: str,
        stage_id: str,
        stage_name: str,
        stage_index: int,
        stage_total: int,
        resource_id: str | None,
        payload: dict[str, Any],
        work_dir: Path,
        cancel_event: threading.Event,
    ) -> None:
        self.job_id = job_id
        self.stage_id = stage_id
        self.stage_name = stage_name
        self.stage_index = stage_index
        self.stage_total = stage_total
        self.resource_id = resource_id
        self.payload = payload
        self.work_dir = work_dir
        self._cancel_event = cancel_event
        self._last_progress = 0.0

    @property
    def rid(self) -> str:
        if not self.resource_id:
            raise RuntimeError("this job has no resource")
        return self.resource_id

    @contextmanager
    def db(self) -> Iterator[Session]:
        with session_scope() as session:
            yield session

    def check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise JobCancelled()

    def progress(self, fraction: float, message: str | None = None, *, force: bool = False) -> None:
        self.check_cancelled()
        now = time.monotonic()
        if not force and now - self._last_progress < PROGRESS_INTERVAL:
            return
        self._last_progress = now
        fraction = max(0.0, min(1.0, fraction))
        with session_scope() as db:
            stage = db.get(JobStage, self.stage_id)
            job = db.get(Job, self.job_id)
            if stage is not None:
                stage.progress = fraction
                if message:
                    stage.message = message[:1000]
            if job is not None:
                job.progress = round((self.stage_index + fraction) / max(1, self.stage_total), 4)
                if message:
                    job.progress_message = message[:500]
                job.heartbeat_at = utcnow()
