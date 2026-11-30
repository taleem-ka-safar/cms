"""Operational commands.

python -m app.cli generate-secret     print a new random ADMIN_ACCESS_SECRET
python -m app.cli migrate             upgrade the database schema
python -m app.cli doctor              check system dependencies and configuration
python -m app.cli process-queue       process queued jobs in this process (no worker)
"""

from __future__ import annotations

import argparse
import shutil
import sys


def cmd_generate_secret(_args: argparse.Namespace) -> int:
    from app.core.security import generate_secret

    print(generate_secret())
    return 0


def cmd_migrate(_args: argparse.Namespace) -> int:
    from app.db.migrate import current_revision, upgrade_to_head

    upgrade_to_head()
    print(f"database at revision {current_revision()}")
    return 0


def cmd_doctor(_args: argparse.Namespace) -> int:
    from app.ai.registry import ai_status
    from app.core.config import get_settings

    settings = get_settings()
    ok = True

    def line(status: str, label: str, detail: str = "") -> None:
        print(f"[{status:^5}] {label}{': ' + detail if detail else ''}")

    for problem in settings.security_problems():
        ok = False
        line("FAIL", "security", problem)
    if not settings.security_problems():
        line(
            "ok",
            "security",
            f"API bound to {settings.backend_host}:{settings.backend_port}, access secret set",
        )
    line("ok", "data directory", str(settings.data_dir))
    line("ok", "database", settings.database_url or "")
    try:
        import pymupdf

        line("ok", "PDF engine", f"PyMuPDF {pymupdf.VersionBind}")
    except Exception as exc:
        ok = False
        line("FAIL", "PDF engine", str(exc))
    from app.processing.image.optimize import avif_supported

    line("ok", "images", f"Pillow, AVIF {'supported' if avif_supported() else 'not supported'}")
    from app.processing.ocr.service import get_engine

    engine = get_engine(settings.tesseract_cmd, settings.ocr_timeout_seconds)
    if engine.available():
        langs = engine.languages()
        missing = [lang for lang in settings.ocr_language_list if lang not in langs]
        status = "warn" if missing else "ok"
        line(
            status,
            "OCR",
            f"Tesseract {engine.version()} languages={','.join(langs)}"
            + (f" missing={','.join(missing)}" if missing else ""),
        )
    else:
        line(
            "warn", "OCR", f"'{settings.tesseract_cmd}' not found; scanned pages will not be OCR'd"
        )
    office = settings.libreoffice_cmd and shutil.which(settings.libreoffice_cmd)
    line(
        "ok" if office else "info",
        "LibreOffice",
        office or "not configured (Office previews disabled)",
    )
    status = ai_status(settings)
    line(
        "ok" if status["configured"] else "info",
        "AI",
        f"{status['provider']} {status['model'] or ''}".strip()
        if status["configured"]
        else " ".join(status["problems"]),
    )
    return 0 if ok else 1


def cmd_process_queue(args: argparse.Namespace) -> int:
    from app.worker.main import run_until_empty

    count = run_until_empty("cli", max_jobs=args.max_jobs)
    print(f"processed {count} job(s)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("generate-secret").set_defaults(func=cmd_generate_secret)
    sub.add_parser("migrate").set_defaults(func=cmd_migrate)
    sub.add_parser("doctor").set_defaults(func=cmd_doctor)
    queue = sub.add_parser("process-queue")
    queue.add_argument("--max-jobs", type=int, default=100)
    queue.set_defaults(func=cmd_process_queue)
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
