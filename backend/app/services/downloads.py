from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote


def ascii_fallback(filename: str) -> str:
    normalized = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode("ascii")
    normalized = re.sub(r"[^A-Za-z0-9._ -]+", "_", normalized).strip(" ._") or "download"
    return normalized[:150]


def content_disposition(filename: str, *, inline: bool = False) -> str:
    """RFC 6266 / 5987 header: ASCII fallback plus UTF-8 name (Urdu file names survive)."""
    name = filename.replace("\r", "").replace("\n", "").replace('"', "")
    kind = "inline" if inline else "attachment"
    return f"{kind}; filename=\"{ascii_fallback(name)}\"; filename*=UTF-8''{quote(name, safe='')}"


def attachment_headers(filename: str) -> dict[str, str]:
    return {"Content-Disposition": content_disposition(filename)}
