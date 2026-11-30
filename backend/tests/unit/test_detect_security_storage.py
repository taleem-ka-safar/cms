import io
import zipfile
from pathlib import Path

import pytest

from app.core.security import (
    LoginRateLimiter,
    derive_key,
    host_allowed,
    issue_session_token,
    origin_allowed,
    verify_session_token,
)
from app.processing.detect import DetectionError, detect_file, sniff_format
from app.processing.text.language import detect_language
from app.storage import keys
from app.storage.base import ImmutableObjectError, InvalidKeyError
from app.storage.local import LocalStorage

# --------------------------------------------------------------- detection

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 32
PDF = b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n"


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _ooxml(main: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", f'<Types><Override ContentType="{main}"/></Types>')
        archive.writestr("word/document.xml" if "word" in main else "ppt/presentation.xml", "<x/>")
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("name", "data", "kind"),
    [
        ("a.pdf", PDF, "pdf"),
        ("a.png", PNG, "image"),
        ("a.jpg", JPEG, "image"),
        ("a.jpeg", JPEG, "image"),
        ("a.webp", WEBP, "image"),
        (
            "a.docx",
            _ooxml(
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
            ),
            "docx",
        ),
        (
            "a.pptx",
            _ooxml(
                "application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"
            ),
            "pptx",
        ),
    ],
)
def test_detect_supported(tmp_path: Path, name: str, data: bytes, kind: str) -> None:
    assert detect_file(_write(tmp_path, name, data), name).kind == kind


@pytest.mark.parametrize(
    ("name", "data", "code"),
    [
        ("empty.pdf", b"", "empty_file"),
        ("a.txt", b"hello", "unsupported_type"),
        ("noext", b"hello", "unsupported_type"),
        ("a.pdf", PNG, "extension_mismatch"),
        ("a.png", b"not an image at all", "unrecognized_content"),
        ("a.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 20, "unsupported_type"),
        ("a.docx", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 20, "unsupported_type"),
        ("a.docx", b"PK\x03\x04garbage", "corrupted_file"),
    ],
)
def test_detect_rejections(tmp_path: Path, name: str, data: bytes, code: str) -> None:
    with pytest.raises(DetectionError) as exc:
        detect_file(_write(tmp_path, name, data), name)
    assert exc.value.code == code
    assert exc.value.message


def test_svg_disguised_as_png_rejected(tmp_path: Path) -> None:
    with pytest.raises(DetectionError) as exc:
        detect_file(_write(tmp_path, "a.png", b"<svg onload='alert(1)'></svg>"), "a.png")
    assert exc.value.code == "unsupported_type"


def test_sniff_pdf_with_leading_junk() -> None:
    assert sniff_format(b"\x00\x00junk%PDF-1.4") == "pdf"


# ---------------------------------------------------------------- security


def test_session_token_roundtrip_and_tamper() -> None:
    key = derive_key("x" * 32, "session")
    token = issue_session_token(key, 60, now=1000)
    assert verify_session_token(key, token, now=1010) is not None
    assert verify_session_token(key, token, now=1061) is None
    assert verify_session_token(derive_key("y" * 32, "session"), token, now=1010) is None
    body, sig = token.split(".")
    assert verify_session_token(key, f"{body}.{sig[:-2]}AA", now=1010) is None
    assert verify_session_token(key, "garbage", now=1010) is None


def test_rate_limiter_window() -> None:
    limiter = LoginRateLimiter(3, 60)
    for i in range(3):
        assert limiter.retry_after("ip", now=i) == 0
        limiter.record_failure("ip", now=i)
    assert limiter.retry_after("ip", now=3) > 0
    assert limiter.retry_after("ip", now=100) == 0
    assert limiter.retry_after("other", now=3) == 0


def test_host_and_origin_checks() -> None:
    assert host_allowed("localhost:8000", ["localhost"])
    assert host_allowed("[::1]:8000", ["[::1]"])
    assert host_allowed("127.0.0.1", ["127.0.0.1"])
    assert not host_allowed("evil.example:8000", ["localhost", "127.0.0.1"])
    assert not host_allowed(None, ["localhost"])
    assert origin_allowed("http://localhost:3000/", ["http://localhost:3000"])
    assert not origin_allowed("http://evil.example", ["http://localhost:3000"])
    assert not origin_allowed("null", ["http://localhost:3000"])
    assert origin_allowed(None, [])


# ----------------------------------------------------------------- storage


def test_local_storage_immutability_and_traversal(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "store")
    key = keys.original_key("a" * 64, "pdf")
    storage.put_bytes(key, b"original", immutable=True)
    with pytest.raises(ImmutableObjectError):
        storage.put_bytes(key, b"overwrite", immutable=True)
    with pytest.raises(ImmutableObjectError):
        storage.delete(key)
    assert storage.read_bytes(key) == b"original"
    for bad in ["../etc/passwd", "originals/../../x", "/abs", "a//b", "UPPER", ""]:
        with pytest.raises(InvalidKeyError):
            storage.exists(bad)


def test_local_storage_derived_lifecycle(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "store")
    key = keys.thumbnail_key("res-1", "Cover Page")
    obj = storage.put_bytes(key, b"thumb")
    assert obj.size == 5 and obj.sha256
    assert storage.exists(key)
    assert list(storage.iter_keys("derived")) == [key]
    storage.delete(key)
    assert not storage.exists(key)


def test_put_file_hashes_content(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path / "store")
    src = tmp_path / "src.bin"
    src.write_bytes(b"x" * 3_000_000)
    obj = storage.put_file("derived/r/optimized/run.pdf", src)
    assert obj.size == 3_000_000
    assert storage.size("derived/r/optimized/run.pdf") == 3_000_000


def test_key_builders_reject_unsafe_extension() -> None:
    with pytest.raises(ValueError):
        keys.original_key("a" * 64, "../x")
    with pytest.raises(ValueError):
        keys.original_key("nothex", "pdf")


# ---------------------------------------------------------------- language


def test_language_detection() -> None:
    assert (
        detect_language("The resultant of two vectors is found by the head to tail rule.").code
        == "en"
    )
    assert (
        detect_language("سمتیہ ایک ایسی مقدار ہے جس کی مقدار اور سمت دونوں ہوتی ہیں۔").code == "ur"
    )
    assert (
        detect_language("Vector سمتیہ ایک ایسی مقدار ہے displacement and velocity are vectors").code
        == "mixed"
    )
    assert detect_language("12 34").code == "und"
