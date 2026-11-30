"""Background worker.

`python -m app.worker` starts a supervisor that spawns WORKER_CONCURRENCY single-threaded
worker processes (PyMuPDF is not thread-safe, and processes give real CPU parallelism for
OCR and rendering). The supervisor restarts crashed workers and runs maintenance:
requeueing jobs whose lease expired and expiring abandoned upload sessions.

On SIGTERM/SIGINT a worker stops at the next safe point and hands its job back to the
queue; completed stages (and OCR'd pages) are kept, so the job resumes where it stopped.
"""

from __future__ import annotations

import contextlib
import logging
import multiprocessing as mp
import os
import random
import shutil
import signal
import socket
import threading
import time
from datetime import timedelta
from types import FrameType

from sqlalchemy import select

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.timeutil import utcnow
from app.db.enums import JobStatus, StageStatus, UploadStatus
from app.db.models import Job, UploadSession, WorkerHeartbeat
from app.db.session import reset_engine, session_scope
from app.jobs import queue

logger = logging.getLogger("app.worker")
MAINTENANCE_INTERVAL = 30
HEARTBEAT_ROW_INTERVAL = 10


class WorkerShutdown(BaseException):
    """Raised in the worker's main thread when it must stop immediately."""


# ------------------------------------------------------------ maintenance


def run_maintenance() -> dict[str, int]:
    settings = get_settings()
    now = utcnow()
    with session_scope() as db:
        requeued = queue.requeue_expired(db)
        expired = list(
            db.scalars(
                select(UploadSession).where(
                    UploadSession.status.in_(
                        [
                            UploadStatus.PENDING,
                            UploadStatus.UPLOADING,
                            UploadStatus.DUPLICATE_PENDING,
                        ]
                    ),
                    UploadSession.expires_at < now,
                )
            )
        )
        from app.services.ingestion import staging_path

        for session in expired:
            try:
                staging_path(session).unlink(missing_ok=True)
            except OSError:
                logger.warning("could not delete staging file for upload %s", session.id)
            session.status = UploadStatus.EXPIRED
        stale = now - timedelta(seconds=settings.job_lease_seconds * 10)
        for row in db.scalars(select(WorkerHeartbeat).where(WorkerHeartbeat.heartbeat_at < stale)):
            row.status = "offline"
    tmp_jobs = settings.tmp_dir / "jobs"
    if tmp_jobs.is_dir():
        cutoff = time.time() - 24 * 3600
        for child in tmp_jobs.iterdir():
            try:
                if child.stat().st_mtime < cutoff:
                    shutil.rmtree(child, ignore_errors=True)
            except OSError:
                continue
    if requeued:
        logger.info("requeued %d job(s) with expired leases", len(requeued))
    return {"requeued": len(requeued), "expired_uploads": len(expired)}


# ---------------------------------------------------------------- worker


def _upsert_heartbeat(worker_id: str, status: str, job_id: str | None) -> None:
    capabilities: dict[str, object] = {}
    with session_scope() as db:
        row = db.get(WorkerHeartbeat, worker_id)
        now = utcnow()
        if row is None:
            row = WorkerHeartbeat(
                id=worker_id,
                hostname=socket.gethostname(),
                pid=os.getpid(),
                started_at=now,
                heartbeat_at=now,
                capabilities=capabilities,
            )
            db.add(row)
        row.heartbeat_at = now
        row.status = status
        row.current_job_id = job_id
        row.pid = os.getpid()


def _release_job(job_id: str, worker_id: str) -> None:
    """Hand an interrupted job back to the queue without consuming an attempt."""
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is None or job.locked_by != worker_id or job.status != JobStatus.RUNNING:
            return
        for stage in job.stages:
            if stage.status == StageStatus.RUNNING:
                stage.status = StageStatus.PENDING
                stage.message = "Interrupted by worker shutdown; will resume."
        job.status = JobStatus.QUEUED
        job.locked_by = None
        job.lease_expires_at = None
        job.attempts = max(0, job.attempts - 1)
        job.progress_message = "Requeued (worker restarted)"


class _Heartbeat(threading.Thread):
    def __init__(self, job_id: str, worker_id: str, cancel: threading.Event) -> None:
        super().__init__(daemon=True, name=f"heartbeat-{job_id[:8]}")
        self.job_id = job_id
        self.worker_id = worker_id
        self.cancel = cancel
        self.stopped = threading.Event()
        self.interval = max(5.0, get_settings().job_lease_seconds / 3)

    def run(self) -> None:
        while not self.stopped.wait(self.interval):
            try:
                owned, cancel_requested = queue.heartbeat(self.job_id, self.worker_id)
                if cancel_requested or not owned:
                    self.cancel.set()
                _upsert_heartbeat(self.worker_id, "busy", self.job_id)
            except Exception:
                logger.exception("heartbeat failed for job %s", self.job_id)


def process_one(worker_id: str, kinds: list[str] | None = None) -> str | None:
    """Claim and run a single job. Returns the job id, or None if the queue was empty."""
    from app.pipeline.registry import register_all
    from app.pipeline.runner import run_job

    register_all()
    job_id = queue.claim_next(worker_id, kinds=kinds)
    if job_id is None:
        return None
    cancel = threading.Event()
    with session_scope() as db:
        job = db.get(Job, job_id)
        if job is not None and job.cancel_requested:
            cancel.set()
    beat = _Heartbeat(job_id, worker_id, cancel)
    beat.start()
    try:
        status = run_job(job_id, worker_id, cancel)
        logger.info("job %s finished with status %s", job_id, status)
    except WorkerShutdown:
        _release_job(job_id, worker_id)
        raise
    finally:
        beat.stopped.set()
    return job_id


def run_until_empty(worker_id: str = "inline", *, max_jobs: int = 1000) -> int:
    """Process queued jobs in this process (tests, CLI). Returns jobs processed."""
    processed = 0
    while processed < max_jobs and process_one(worker_id) is not None:
        processed += 1
    return processed


def worker_loop(index: int) -> None:
    settings = get_settings()
    configure_logging(settings.log_level, component=f"worker-{index}")
    reset_engine()  # never share connections across processes
    worker_id = f"{socket.gethostname()}:{os.getpid()}:{index}"
    stopping = threading.Event()

    def handle(signum: int, _frame: FrameType | None) -> None:
        if stopping.is_set():
            return
        stopping.set()
        logger.info("worker %s received signal %s; stopping", worker_id, signum)
        raise WorkerShutdown()

    signal.signal(signal.SIGTERM, handle)
    signal.signal(signal.SIGINT, handle)
    _upsert_heartbeat(worker_id, "idle", None)
    last_row = time.monotonic()
    logger.info("worker %s started", worker_id)
    try:
        while not stopping.is_set():
            job_id = process_one(worker_id)
            if job_id is None:
                if time.monotonic() - last_row > HEARTBEAT_ROW_INTERVAL:
                    _upsert_heartbeat(worker_id, "idle", None)
                    last_row = time.monotonic()
                time.sleep(settings.worker_poll_interval * random.uniform(0.8, 1.2))  # noqa: S311
            else:
                _upsert_heartbeat(worker_id, "idle", None)
                last_row = time.monotonic()
    except WorkerShutdown:
        pass
    finally:
        with contextlib.suppress(BaseException):  # best effort during shutdown
            _upsert_heartbeat(worker_id, "stopped", None)
        logger.info("worker %s stopped", worker_id)


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, component="worker")
    problems = [p for p in settings.security_problems() if "BACKEND_HOST" not in p]
    if problems:
        for problem in problems:
            logger.error(problem)
        raise SystemExit(2)
    from app.db.migrate import current_revision, ensure_database_current, head_revision

    # The API applies migrations on start; give it a moment when both start together.
    deadline = time.monotonic() + 90
    while time.monotonic() < deadline:
        try:
            if current_revision() == head_revision():
                break
        except Exception:
            logger.info("waiting for the database to become available")
        time.sleep(2)
    ensure_database_current()
    count = settings.worker_concurrency
    ctx = mp.get_context("spawn")
    processes: dict[int, mp.process.BaseProcess] = {}
    stopping = threading.Event()

    def start(index: int) -> None:
        proc = ctx.Process(target=worker_loop, args=(index,), name=f"worker-{index}", daemon=False)
        proc.start()
        processes[index] = proc

    def handle(signum: int, _frame: FrameType | None) -> None:
        stopping.set()

    signal.signal(signal.SIGTERM, handle)
    signal.signal(signal.SIGINT, handle)
    for index in range(count):
        start(index)
    logger.info("supervisor started %d worker process(es)", count)
    last_maintenance = 0.0
    try:
        while not stopping.is_set():
            if time.monotonic() - last_maintenance > MAINTENANCE_INTERVAL:
                try:
                    run_maintenance()
                except Exception:
                    logger.exception("maintenance failed")
                last_maintenance = time.monotonic()
            for index, proc in list(processes.items()):
                if not proc.is_alive() and not stopping.is_set():
                    logger.warning(
                        "worker %d exited with code %s; restarting", index, proc.exitcode
                    )
                    start(index)
            stopping.wait(2)
    finally:
        for proc in processes.values():
            if proc.is_alive() and proc.pid is not None:
                os.kill(proc.pid, signal.SIGTERM)
        deadline = time.monotonic() + 30
        for proc in processes.values():
            proc.join(timeout=max(0.1, deadline - time.monotonic()))
            if proc.is_alive():
                proc.kill()
        logger.info("supervisor stopped")


if __name__ == "__main__":
    main()
