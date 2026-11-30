"""PDF optimization with verification.

Optimization never touches the original. The optimized copy is verified before it is
accepted:
  * same page count;
  * text layer unchanged on sampled pages;
  * rendered pages visually equivalent (pixel diff at low resolution).
If verification fails, safer settings are tried (no font subsetting, then lossless only).
If the result is not smaller than the original, it is discarded and reported as
`no_gain` - a bigger or equal file is never presented as "optimized".

Images are only re-encoded when it is safe: 8-bit gray/RGB images in Device or ICC
colour spaces. Bitonal scans (CCITT/JBIG2), image masks, indexed/CMYK/spot colour images
and images with Decode arrays are left untouched. Line-art and diagrams stay lossless.
"""

from __future__ import annotations

import contextlib
import difflib
import io
import math
import re
import shutil
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageChops, ImageStat

from app.processing.image.analysis import is_graphic_image
from app.processing.pdf.engine import PDF_LOCK, collect_warnings, open_pdf
from app.processing.pdf.render import page_to_image
from app.schemas.settings import PdfCustomProfile

MIN_IMAGE_BYTES = 16 * 1024
MIN_IMAGE_SIDE = 64
VERIFY_SAMPLE_PAGES = 12
VERIFY_DPI = 36
SIGNIFICANT_DIFF = 64


@dataclass(frozen=True)
class PdfProfile:
    name: str
    dpi_threshold: int | None
    dpi_target: int
    jpeg_quality: int
    recompress_lossless: bool
    subset_fonts: bool
    strip_metadata: bool
    grayscale: bool
    garbage: int
    max_mean_diff: float
    max_changed_ratio: float


PROFILES: dict[str, PdfProfile] = {
    "balanced": PdfProfile("balanced", 225, 150, 80, False, False, False, False, 4, 10.0, 0.02),
    "web": PdfProfile("web", 165, 120, 70, True, True, True, False, 4, 14.0, 0.03),
    "high_quality": PdfProfile(
        "high_quality", 450, 300, 92, False, False, False, False, 3, 6.0, 0.01
    ),
}


def profile_from_custom(custom: PdfCustomProfile) -> PdfProfile:
    return PdfProfile(
        name="custom",
        dpi_threshold=custom.dpi_threshold,
        dpi_target=custom.dpi_target,
        jpeg_quality=custom.jpeg_quality,
        recompress_lossless=custom.recompress_lossless_images,
        subset_fonts=custom.subset_fonts,
        strip_metadata=custom.strip_metadata,
        grayscale=custom.convert_to_grayscale,
        garbage=4,
        max_mean_diff=16.0 if custom.convert_to_grayscale else 12.0,
        max_changed_ratio=0.03,
    )


@dataclass
class PdfOptimizationResult:
    status: str
    output_path: Path | None
    original_size: int
    output_size: int | None
    duration_ms: int
    profile: str
    settings: dict[str, Any]
    stats: dict[str, Any] = field(default_factory=dict)
    verification: dict[str, Any] = field(default_factory=dict)
    message: str = ""


# ------------------------------------------------------------------ images


def _key(doc: Any, xref: int, name: str) -> str:
    try:
        kind, value = doc.xref_get_key(xref, name)
    except Exception:
        return ""
    return "" if kind == "null" else str(value)


def _effective_dpi(doc: Any) -> dict[int, float]:
    """Lowest effective DPI of each image xref across all its placements."""
    dpi: dict[int, float] = {}
    for page in doc:
        try:
            infos = page.get_image_info(xrefs=True)
        except Exception:
            continue
        for info in infos:
            xref = int(info.get("xref") or 0)
            if xref <= 0:
                continue
            a, b, c, d = (info.get("transform") or (0, 0, 0, 0, 0, 0))[:4]
            shown_w_pt = math.hypot(a, b)
            shown_h_pt = math.hypot(c, d)
            if shown_w_pt <= 0 or shown_h_pt <= 0:
                continue
            px_w, px_h = int(info.get("width") or 0), int(info.get("height") or 0)
            value = min(px_w / (shown_w_pt / 72), px_h / (shown_h_pt / 72))
            dpi[xref] = min(dpi.get(xref, value), value)
    return dpi


def _colorspace_ok(doc: Any, xref: int, channels: int) -> bool:
    cs = _key(doc, xref, "ColorSpace")
    if cs in {"/DeviceRGB", "/DeviceGray", "/CalRGB", "/CalGray"}:
        return True
    if cs.endswith(" R"):  # indirect: ICCBased stream?
        try:
            obj = doc.xref_object(int(cs.split()[0]), compressed=False)
        except Exception:
            return False
        return "/ICCBased" in obj and channels in (1, 3)
    return cs.startswith("[/ICCBased") and channels in (1, 3)


def _recompress_images(doc: Any, profile: PdfProfile) -> dict[str, Any]:
    stats: dict[str, Any] = {
        "images_examined": 0,
        "images_downsampled": 0,
        "images_recompressed": 0,
        "images_skipped_unsafe": 0,
        "image_bytes_before": 0,
        "image_bytes_after": 0,
    }
    dpi_map = _effective_dpi(doc)
    for xref, dpi in dpi_map.items():
        stats["images_examined"] += 1
        try:
            if _key(doc, xref, "ImageMask") == "true" or _key(doc, xref, "Decode"):
                stats["images_skipped_unsafe"] += 1
                continue
            filters = _key(doc, xref, "Filter")
            if any(f in filters for f in ("JBIG2Decode", "CCITTFaxDecode", "JPXDecode")):
                stats["images_skipped_unsafe"] += 1
                continue
            bpc = _key(doc, xref, "BitsPerComponent")
            if bpc and bpc != "8":
                stats["images_skipped_unsafe"] += 1
                continue
            raw = doc.xref_stream_raw(xref)
            if raw is None or len(raw) < MIN_IMAGE_BYTES:
                continue
            info = doc.extract_image(xref)
            if not info or not info.get("image"):
                continue
            channels = int(info.get("colorspace") or 0)
            if channels not in (1, 3) or not _colorspace_ok(doc, xref, channels):
                stats["images_skipped_unsafe"] += 1
                continue
            image: Image.Image = Image.open(io.BytesIO(info["image"]))
            image.load()
            if min(image.size) < MIN_IMAGE_SIDE:
                continue
            image = image.convert("L" if channels == 1 else "RGB")

            is_lossy = "DCTDecode" in filters
            graphic = is_graphic_image(image)
            needs_downsample = profile.dpi_threshold is not None and dpi > profile.dpi_threshold
            if needs_downsample:
                scale = profile.dpi_target / dpi
                new_size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
                image = image.resize(new_size, Image.Resampling.LANCZOS)

            to_jpeg = is_lossy or (profile.recompress_lossless and not graphic)
            if not needs_downsample and not to_jpeg:
                continue
            gray = profile.grayscale and image.mode == "RGB"
            if gray:
                image = image.convert("L")

            if to_jpeg:
                buffer = io.BytesIO()
                image.save(
                    buffer,
                    format="JPEG",
                    quality=profile.jpeg_quality,
                    optimize=True,
                    subsampling=0 if profile.jpeg_quality >= 90 else 2,
                )
                data, pdf_filter, compress = buffer.getvalue(), "/DCTDecode", False
            else:
                data, pdf_filter, compress = image.tobytes(), "/FlateDecode", True

            # Only accept clear gains when nothing was downsampled.
            if not needs_downsample and len(data) > len(raw) * 0.85:
                continue
            if needs_downsample and to_jpeg and len(data) >= len(raw):
                continue

            doc.update_stream(xref, data, compress=compress)
            if not compress:
                doc.xref_set_key(xref, "Filter", pdf_filter)
            doc.xref_set_key(xref, "DecodeParms", "null")
            doc.xref_set_key(xref, "Width", str(image.width))
            doc.xref_set_key(xref, "Height", str(image.height))
            doc.xref_set_key(xref, "BitsPerComponent", "8")
            if gray:
                doc.xref_set_key(xref, "ColorSpace", "/DeviceGray")
            new_raw = doc.xref_stream_raw(xref) or b""
            stats["image_bytes_before"] += len(raw)
            stats["image_bytes_after"] += len(new_raw)
            stats["images_downsampled" if needs_downsample else "images_recompressed"] += 1
        except Exception as exc:  # keep going: one bad image must not abort optimization
            stats.setdefault("image_errors", []).append(f"xref {xref}: {exc}"[:200])
    return stats


# -------------------------------------------------------------- metadata


def _strip_metadata(doc: Any) -> None:
    current = doc.metadata or {}
    # Keep attribution: title, author and subject are retained; tool metadata is removed.
    keep = {k: current.get(k) or "" for k in ("title", "author", "subject")}
    doc.set_metadata(keep)
    with contextlib.suppress(Exception):  # no XMP present
        doc.del_xml_metadata()


def _save(doc: Any, path: Path, garbage: int) -> None:
    options: dict[str, Any] = {
        "garbage": garbage,
        "deflate": True,
        "deflate_images": True,
        "deflate_fonts": True,
    }
    try:
        doc.save(path, use_objstms=1, **options)
    except TypeError:
        doc.save(path, **options)


# ----------------------------------------------------------- verification


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _sample_pages(count: int) -> list[int]:
    if count <= VERIFY_SAMPLE_PAGES:
        return list(range(count))
    step = (count - 1) / (VERIFY_SAMPLE_PAGES - 1)
    return sorted({round(i * step) for i in range(VERIFY_SAMPLE_PAGES)})


def verify_pdf(original: Path, optimized: Path, profile: PdfProfile) -> dict[str, Any]:
    result: dict[str, Any] = {"passed": False, "pages_checked": [], "problems": []}
    a = open_pdf(original)
    b = open_pdf(optimized)
    try:
        result["page_count_original"] = a.page_count
        result["page_count_optimized"] = b.page_count
        if a.page_count != b.page_count:
            result["problems"].append("page count changed")
            return result
        worst_text, worst_mean, worst_changed = 1.0, 0.0, 0.0
        for index in _sample_pages(a.page_count):
            pa, pb = a.load_page(index), b.load_page(index)
            ta, tb = _normalize_text(pa.get_text("text")), _normalize_text(pb.get_text("text"))
            if ta != tb:
                ratio = difflib.SequenceMatcher(None, ta[:6000], tb[:6000], autojunk=False).ratio()
            else:
                ratio = 1.0
            ia = page_to_image(pa, dpi=VERIFY_DPI, gray=True)
            ib = page_to_image(pb, dpi=VERIFY_DPI, gray=True)
            if ia.size != ib.size:
                result["problems"].append(f"page {index + 1} size changed")
                return result
            diff = ImageChops.difference(ia, ib)
            mean = float(ImageStat.Stat(diff).mean[0])
            histogram = diff.histogram()
            changed = sum(histogram[SIGNIFICANT_DIFF:]) / max(1, sum(histogram))
            worst_text = min(worst_text, ratio)
            worst_mean = max(worst_mean, mean)
            worst_changed = max(worst_changed, changed)
            result["pages_checked"].append(index + 1)
        result.update(
            {
                "text_similarity_min": round(worst_text, 4),
                "visual_mean_diff_max": round(worst_mean, 3),
                "visual_changed_ratio_max": round(worst_changed, 4),
            }
        )
        if worst_text < 0.98:
            result["problems"].append("text layer changed")
        if worst_mean > profile.max_mean_diff or worst_changed > profile.max_changed_ratio:
            result["problems"].append("rendered pages differ beyond tolerance")
        result["passed"] = not result["problems"]
        return result
    finally:
        a.close()
        b.close()


# ------------------------------------------------------------------ main


def _attempt(
    src: Path, dst: Path, profile: PdfProfile, *, images: bool, subset: bool
) -> dict[str, Any]:
    doc = open_pdf(src)
    try:
        stats: dict[str, Any] = {"images": images, "subset_fonts": subset}
        if images:
            stats.update(_recompress_images(doc, profile))
        if subset:
            try:
                doc.subset_fonts()
                stats["fonts_subset"] = True
            except Exception as exc:
                stats["fonts_subset"] = False
                stats["subset_error"] = str(exc)[:200]
        if profile.strip_metadata:
            _strip_metadata(doc)
            stats["metadata_stripped"] = True
        _save(doc, dst, profile.garbage)
        return stats
    finally:
        doc.close()


def optimize_pdf(
    src: Path, work_dir: Path, profile: PdfProfile, *, verify: bool = True
) -> PdfOptimizationResult:
    started = time.monotonic()
    original_size = src.stat().st_size
    settings = asdict(profile)
    plans = [(True, profile.subset_fonts)]
    if profile.subset_fonts:
        plans.append((True, False))
    plans.append((False, False))  # lossless structural optimization only

    attempts: list[dict[str, Any]] = []
    with PDF_LOCK:
        collect_warnings()
        for number, (images, subset) in enumerate(plans, start=1):
            dst = work_dir / f"optimized-{number}.pdf"
            try:
                stats = _attempt(src, dst, profile, images=images, subset=subset)
            except Exception as exc:
                attempts.append({"attempt": number, "error": str(exc)[:300]})
                continue
            stats["output_size"] = dst.stat().st_size
            verification = (
                verify_pdf(src, dst, profile) if verify else {"passed": True, "skipped": True}
            )
            stats["verification"] = verification
            attempts.append({"attempt": number, **stats})
            if not verification.get("passed"):
                dst.unlink(missing_ok=True)
                continue
            duration = int((time.monotonic() - started) * 1000)
            output_size = dst.stat().st_size
            final_stats = {"attempts": attempts, "warnings": collect_warnings(), **stats}
            if output_size >= original_size:
                dst.unlink(missing_ok=True)
                return PdfOptimizationResult(
                    status="no_gain",
                    output_path=None,
                    original_size=original_size,
                    output_size=output_size,
                    duration_ms=duration,
                    profile=profile.name,
                    settings=settings,
                    stats=final_stats,
                    verification=verification,
                    message="The optimized file was not smaller; the original is used for delivery.",
                )
            final = work_dir / "optimized.pdf"
            shutil.move(str(dst), final)
            saved = original_size - output_size
            return PdfOptimizationResult(
                status="succeeded",
                output_path=final,
                original_size=original_size,
                output_size=output_size,
                duration_ms=duration,
                profile=profile.name,
                settings=settings,
                stats=final_stats,
                verification=verification,
                message=f"Saved {saved / max(original_size, 1):.1%} after verification.",
            )
    duration = int((time.monotonic() - started) * 1000)
    errors = [a.get("error") for a in attempts if a.get("error")]
    status = "failed" if errors and len(errors) == len(attempts) else "failed_verification"
    return PdfOptimizationResult(
        status=status,
        output_path=None,
        original_size=original_size,
        output_size=None,
        duration_ms=duration,
        profile=profile.name,
        settings=settings,
        stats={"attempts": attempts},
        verification=attempts[-1].get("verification", {}) if attempts else {},
        message=(
            "Optimization failed; the original is preserved."
            if status == "failed"
            else "No optimized version passed verification; the original is preserved."
        ),
    )


def pymupdf_available() -> bool:
    return hasattr(pymupdf, "open")
