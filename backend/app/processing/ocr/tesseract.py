"""Tesseract OCR via its CLI (no Python binding needed; easy to install offline).

Why Tesseract as the default engine: fully offline, CPU-friendly, packaged for every OS,
100+ language packs including Urdu (`urd`) and Arabic, per-word confidences, orientation
and script detection. PaddleOCR/EasyOCR can be more accurate on some scans but need
large ML runtimes (PaddlePaddle/PyTorch) and GPU-friendly hardware to be fast.
"""

from __future__ import annotations

import csv
import io
import re
import shutil
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path

from PIL import Image

from app.core.errors import PermanentError, RetryableError
from app.processing.ocr.base import OcrEngine, OcrResult, OcrUnavailable, OcrWord, OrientationResult

csv.field_size_limit(10_000_000)


class TesseractEngine(OcrEngine):
    name = "tesseract"

    def __init__(self, command: str = "tesseract", timeout: int = 180) -> None:
        self.command = command
        self.timeout = timeout

    # ---------------------------------------------------------------- probes
    def binary(self) -> str | None:
        return shutil.which(self.command) or (
            self.command if Path(self.command).is_file() else None
        )

    def available(self) -> bool:
        return self.binary() is not None

    def version(self) -> str | None:
        return _version(self.binary() or "")

    def languages(self) -> list[str]:
        return list(_languages(self.binary() or ""))

    # ----------------------------------------------------------------- run
    def _run(
        self, args: list[str], *, timeout: int | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        binary = self.binary()
        if binary is None:
            raise OcrUnavailable(f"Tesseract executable '{self.command}' was not found.")
        try:
            return subprocess.run(
                [binary, *args], capture_output=True, timeout=timeout or self.timeout, check=False
            )
        except subprocess.TimeoutExpired as exc:
            raise RetryableError("OCR timed out on this page.") from exc

    def recognize(self, image: Image.Image, *, languages: str, psm: int, dpi: int) -> OcrResult:
        installed = set(self.languages())
        missing = [lang for lang in languages.split("+") if lang not in installed]
        if missing:
            raise PermanentError(
                f"Tesseract language pack(s) not installed: {', '.join(missing)}. "
                f"Installed: {', '.join(sorted(installed)) or 'none'}."
            )
        with tempfile.TemporaryDirectory(prefix="ocr-") as tmp:
            path = Path(tmp) / "page.png"
            image.save(path, format="PNG")
            completed = self._run(
                [
                    str(path),
                    "stdout",
                    "-l",
                    languages,
                    "--oem",
                    "1",
                    "--psm",
                    str(psm),
                    "--dpi",
                    str(dpi),
                    "-c",
                    "preserve_interword_spaces=1",
                    "tsv",
                ]
            )
        if completed.returncode != 0:
            stderr = completed.stderr.decode("utf-8", "replace").strip()[-400:]
            raise RetryableError(f"Tesseract failed: {stderr or completed.returncode}")
        words = parse_tsv(completed.stdout.decode("utf-8", "replace"))
        return OcrResult(
            text=words_to_text(words),
            words=words,
            image_width=image.width,
            image_height=image.height,
            engine=self.name,
            engine_version=self.version(),
            languages=languages,
            psm=psm,
        )

    def detect_orientation(self, image: Image.Image, *, dpi: int) -> OrientationResult | None:
        if "osd" not in self.languages():
            return None
        with tempfile.TemporaryDirectory(prefix="osd-") as tmp:
            path = Path(tmp) / "page.png"
            image.save(path, format="PNG")
            completed = self._run(
                [str(path), "stdout", "--psm", "0", "--dpi", str(dpi)], timeout=60
            )
        if completed.returncode != 0:
            return None  # usually "too few characters"
        output = completed.stdout.decode("utf-8", "replace")
        rotate = re.search(r"Rotate:\s*(\d+)", output)
        confidence = re.search(r"Orientation confidence:\s*([\d.]+)", output)
        script = re.search(r"Script:\s*(\S+)", output)
        if not rotate:
            return None
        return OrientationResult(
            rotate_clockwise=int(rotate.group(1)) % 360,
            confidence=float(confidence.group(1)) if confidence else 0.0,
            script=script.group(1) if script else None,
        )


@lru_cache(maxsize=4)
def _version(binary: str) -> str | None:
    if not binary:
        return None
    try:
        completed = subprocess.run(
            [binary, "--version"], capture_output=True, timeout=20, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    output = (completed.stdout or completed.stderr).decode("utf-8", "replace")
    match = re.search(r"tesseract\s+v?([\d.]+\S*)", output, re.I)
    return match.group(1) if match else None


@lru_cache(maxsize=4)
def _languages(binary: str) -> tuple[str, ...]:
    if not binary:
        return ()
    try:
        completed = subprocess.run(
            [binary, "--list-langs"], capture_output=True, timeout=20, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ()
    output = (completed.stdout or completed.stderr).decode("utf-8", "replace")
    langs = [
        line.strip()
        for line in output.splitlines()[1:]
        if re.fullmatch(r"[A-Za-z_]+", line.strip())
    ]
    return tuple(sorted(set(langs)))


def parse_tsv(tsv: str) -> list[OcrWord]:
    words: list[OcrWord] = []
    reader = csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    for row in reader:
        try:
            if int(row.get("level") or 0) != 5:
                continue
            text = (row.get("text") or "").strip()
            if not text:
                continue
            words.append(
                OcrWord(
                    text=text,
                    confidence=float(row.get("conf") or -1),
                    left=int(row["left"]),
                    top=int(row["top"]),
                    width=int(row["width"]),
                    height=int(row["height"]),
                    block=int(row["block_num"]),
                    paragraph=int(row["par_num"]),
                    line=int(row["line_num"]),
                )
            )
        except (KeyError, ValueError):
            continue
    return words


def words_to_text(words: list[OcrWord]) -> str:
    """Rebuild text keeping Tesseract's block/paragraph/line structure."""
    paragraphs: list[list[str]] = []
    current_key: tuple[int, int] | None = None
    current_line: tuple[int, int, int] | None = None
    lines: list[str] = []
    buffer: list[str] = []
    for word in words:
        para_key = (word.block, word.paragraph)
        line_key = (word.block, word.paragraph, word.line)
        if line_key != current_line:
            if buffer:
                lines.append(" ".join(buffer))
                buffer = []
            current_line = line_key
        if para_key != current_key:
            if lines:
                paragraphs.append(lines)
                lines = []
            current_key = para_key
        buffer.append(word.text)
    if buffer:
        lines.append(" ".join(buffer))
    if lines:
        paragraphs.append(lines)
    return "\n\n".join("\n".join(p) for p in paragraphs)
