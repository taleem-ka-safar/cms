"""Image optimization (non-destructive: the original is never modified).

Pipeline: decode and validate -> apply EXIF orientation -> analyse content -> resize
(never upscale; legibility floor for graphics/documents) -> encode (WebP by default,
lossless for graphics) -> optional AVIF variant -> verify -> keep only if smaller.
EXIF (camera, GPS) is removed when metadata stripping is on; ICC colour profiles are kept.
"""

from __future__ import annotations

import io
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageOps, ImageStat, UnidentifiedImageError, features

from app.core.errors import PermanentError
from app.processing.image.analysis import analyze_image_content
from app.schemas.settings import ImageCustomProfile

Image.MAX_IMAGE_PIXELS = 200_000_000  # decompression-bomb guard (raises beyond 2x this)
THUMB_QUALITY = 75


@dataclass(frozen=True)
class ImageProfile:
    name: str
    max_dimension: int
    format: str  # webp | jpeg | png | avif
    quality: int
    lossless_graphics: bool
    strip_metadata: bool
    generate_avif: bool
    graphic_min_dimension: int
    max_mean_diff: float


PROFILES: dict[str, ImageProfile] = {
    "balanced": ImageProfile("balanced", 2400, "webp", 82, True, True, False, 2000, 6.0),
    "web": ImageProfile("web", 1600, "webp", 75, False, True, True, 1600, 9.0),
    "high_quality": ImageProfile("high_quality", 4096, "webp", 92, True, True, False, 3000, 4.0),
}


def profile_from_custom(custom: ImageCustomProfile) -> ImageProfile:
    return ImageProfile(
        name="custom",
        max_dimension=custom.max_dimension,
        format=custom.format,
        quality=custom.quality,
        lossless_graphics=custom.lossless,
        strip_metadata=custom.strip_metadata,
        generate_avif=custom.generate_avif,
        graphic_min_dimension=min(custom.max_dimension, 2000),
        max_mean_diff=10.0,
    )


def avif_supported() -> bool:
    try:
        return bool(features.check("avif"))
    except Exception:
        return False


@dataclass
class ImageInfo:
    width: int
    height: int
    mode: str
    format: str | None
    has_alpha: bool
    dpi: tuple[float, float] | None
    exif_orientation: int | None
    has_exif: bool
    has_icc: bool
    animated: bool

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def open_image(path: Path) -> Image.Image:
    try:
        with Image.open(path) as probe:
            probe.verify()
        image = Image.open(path)
        image.load()
    except Image.DecompressionBombError as exc:
        raise PermanentError("The image is too large to process safely.") from exc
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError) as exc:
        raise PermanentError(
            f"The image could not be decoded; it may be corrupted ({exc})."
        ) from exc
    return image


def inspect_image(path: Path) -> ImageInfo:
    image = open_image(path)
    try:
        exif = image.getexif()
        orientation = exif.get(0x0112) if exif else None
        dpi = image.info.get("dpi")
        return ImageInfo(
            width=image.width,
            height=image.height,
            mode=image.mode,
            format=image.format,
            has_alpha=image.mode in {"RGBA", "LA", "PA"} or "transparency" in image.info,
            dpi=(float(dpi[0]), float(dpi[1])) if dpi else None,
            exif_orientation=int(orientation) if orientation else None,
            has_exif=bool(exif),
            has_icc=bool(image.info.get("icc_profile")),
            animated=bool(getattr(image, "is_animated", False)),
        )
    finally:
        image.close()


def load_upright(path: Path) -> Image.Image:
    """Decode, apply EXIF orientation, and normalize the pixel mode."""
    image = open_image(path)
    upright = ImageOps.exif_transpose(image) or image
    if upright.mode in {"P", "PA"}:
        upright = upright.convert(
            "RGBA" if "transparency" in image.info or upright.mode == "PA" else "RGB"
        )
    elif upright.mode == "CMYK":
        upright = upright.convert("RGB")
    elif upright.mode in {"I", "I;16", "I;16B", "F"}:
        upright = ImageOps.autocontrast(upright.convert("L"))
    elif upright.mode == "1":
        upright = upright.convert("L")
    elif upright.mode not in {"L", "LA", "RGB", "RGBA"}:
        upright = upright.convert("RGB")
    upright.info["icc_profile"] = image.info.get("icc_profile")
    return upright


def _encode(
    image: Image.Image,
    fmt: str,
    quality: int,
    *,
    lossless: bool,
    icc: bytes | None,
    exif: bytes | None = None,
) -> bytes:
    buffer = io.BytesIO()
    extra: dict[str, Any] = {}
    if icc:
        extra["icc_profile"] = icc
    if exif and fmt in {"webp", "jpeg", "png"}:
        extra["exif"] = exif
    if fmt == "webp":
        if lossless:
            image.save(buffer, format="WEBP", lossless=True, quality=100, method=6, **extra)
        else:
            image.save(buffer, format="WEBP", quality=quality, method=6, **extra)
    elif fmt == "jpeg":
        rgb = image.convert("RGB") if image.mode != "L" else image
        rgb.save(
            buffer,
            format="JPEG",
            quality=quality,
            optimize=True,
            progressive=True,
            subsampling=0 if lossless or quality >= 90 else 2,
            **extra,
        )
    elif fmt == "png":
        image.save(buffer, format="PNG", optimize=True, **extra)
    elif fmt == "avif":
        if not avif_supported():
            raise PermanentError("AVIF encoding is not supported by this Pillow build.")
        image.save(buffer, format="AVIF", quality=quality if not lossless else 95, **extra)
    else:  # pragma: no cover - validated by settings schema
        raise ValueError(f"unknown format {fmt}")
    return buffer.getvalue()


MIME = {"webp": "image/webp", "jpeg": "image/jpeg", "png": "image/png", "avif": "image/avif"}
EXT = {"webp": "webp", "jpeg": "jpg", "png": "png", "avif": "avif"}


@dataclass
class EncodedImage:
    data: bytes
    format: str
    width: int
    height: int
    lossless: bool
    quality: int | None

    @property
    def mime(self) -> str:
        return MIME[self.format]

    @property
    def ext(self) -> str:
        return EXT[self.format]


@dataclass
class ImageOptimizationResult:
    status: str
    original_size: int
    output: EncodedImage | None
    variants: list[EncodedImage]
    duration_ms: int
    profile: str
    settings: dict[str, Any]
    stats: dict[str, Any] = field(default_factory=dict)
    verification: dict[str, Any] = field(default_factory=dict)
    message: str = ""


def _visual_diff(reference: Image.Image, candidate_bytes: bytes) -> float:
    with Image.open(io.BytesIO(candidate_bytes)) as candidate:
        cand = candidate.convert("L")
        ref = reference.convert("L")
        if ref.size != cand.size:
            ref = ref.resize(cand.size, Image.Resampling.LANCZOS)
        ref.thumbnail((800, 800))
        cand.thumbnail((800, 800))
        return float(ImageStat.Stat(ImageChops.difference(ref, cand)).mean[0])


def optimize_image(path: Path, profile: ImageProfile) -> ImageOptimizationResult:
    started = time.monotonic()
    original_size = path.stat().st_size
    image = load_upright(path)
    icc = image.info.get("icc_profile")
    exif: bytes | None = None
    if not profile.strip_metadata:
        exif_data = image.getexif()
        exif_data.pop(0x0112, None)  # orientation was already applied to the pixels
        exif = exif_data.tobytes() if len(exif_data) else None
    content = analyze_image_content(image)
    keep_lossless = profile.lossless_graphics and content.kind in {"graphic", "document"}

    limit = profile.max_dimension
    if content.kind in {"graphic", "document"}:
        limit = max(limit, profile.graphic_min_dimension)
    resized = image
    if max(image.size) > limit:
        resized = image.copy()
        resized.thumbnail((limit, limit), Image.Resampling.LANCZOS)

    quality = profile.quality
    if content.kind in {"graphic", "document"} and not keep_lossless:
        quality = max(quality, 88)  # near-lossless for text and line art
    fmt = profile.format
    main = EncodedImage(
        data=_encode(
            resized,
            fmt,
            quality,
            lossless=keep_lossless and fmt in {"webp", "png"},
            icc=icc,
            exif=exif,
        ),
        format=fmt,
        width=resized.width,
        height=resized.height,
        lossless=keep_lossless and fmt in {"webp", "png"},
        quality=None if keep_lossless and fmt in {"webp", "png"} else quality,
    )
    variants: list[EncodedImage] = []
    if profile.generate_avif and fmt != "avif" and avif_supported():
        variants.append(
            EncodedImage(
                data=_encode(resized, "avif", min(quality, 70), lossless=False, icc=icc),
                format="avif",
                width=resized.width,
                height=resized.height,
                lossless=False,
                quality=min(quality, 70),
            )
        )

    diff = 0.0 if main.lossless else _visual_diff(resized, main.data)
    verification = {
        "decodable": True,
        "visual_mean_diff": round(diff, 3),
        "max_allowed": profile.max_mean_diff,
        "passed": diff <= profile.max_mean_diff,
    }
    stats = {
        "content": content.as_dict(),
        "original_dimensions": [image.width, image.height],
        "output_dimensions": [resized.width, resized.height],
        "resized": resized is not image,
        "avif_supported": avif_supported(),
        "metadata_stripped": profile.strip_metadata,
        "icc_profile_kept": bool(icc),
    }
    duration = int((time.monotonic() - started) * 1000)
    settings = asdict(profile)
    if not verification["passed"]:
        return ImageOptimizationResult(
            "failed_verification", original_size, None, [], duration, profile.name, settings, stats, verification,
            "The optimized image differed too much from the original; the original is preserved.",
        )  # fmt: skip
    if len(main.data) >= original_size:
        return ImageOptimizationResult(
            "no_gain", original_size, None, [], duration, profile.name, settings, stats, verification,
            "The optimized image was not smaller; the original is used for delivery.",
        )  # fmt: skip
    saved = 1 - len(main.data) / max(original_size, 1)
    return ImageOptimizationResult(
        "succeeded", original_size, main, variants, duration, profile.name, settings, stats, verification,
        f"Saved {saved:.1%} ({content.kind} content, {'lossless' if main.lossless else f'quality {quality}'}).",
    )  # fmt: skip


def make_thumbnail(path: Path, width: int) -> tuple[bytes, int, int]:
    image = load_upright(path)
    image.thumbnail((width, width * 2), Image.Resampling.LANCZOS)
    if image.mode not in {"RGB", "RGBA", "L"}:
        image = image.convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", quality=THUMB_QUALITY, method=4)
    return buffer.getvalue(), image.width, image.height
