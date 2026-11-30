"""Optional DOCX/PPTX -> PDF conversion with LibreOffice for visual previews.

LibreOffice is large, so it is optional. When `LIBREOFFICE_CMD` is unset (or the binary
is missing), Office documents are still fully processed (metadata, text, structure, AI);
only page images are unavailable, and the UI says so.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from app.core.errors import RetryableError

CONVERT_TIMEOUT = 240


def libreoffice_binary(configured: str | None) -> str | None:
    if not configured:
        return None
    return shutil.which(configured) or (configured if Path(configured).is_file() else None)


def convert_to_pdf(binary: str, source: Path, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="lo-profile-") as profile:
        command = [
            binary,
            f"-env:UserInstallation=file://{profile}",
            "--headless",
            "--norestore",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(source),
        ]
        try:
            completed = subprocess.run(
                command, capture_output=True, timeout=CONVERT_TIMEOUT, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise RetryableError("LibreOffice conversion timed out.") from exc
    produced = out_dir / f"{source.stem}.pdf"
    if completed.returncode != 0 or not produced.is_file():
        stderr = completed.stderr.decode("utf-8", "replace")[-500:]
        raise RetryableError(f"LibreOffice conversion failed: {stderr or completed.returncode}")
    return produced
