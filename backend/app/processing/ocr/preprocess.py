"""OCR preprocessing on a working copy (originals are never modified).

Strategies are applied adaptively: a light pass first (grayscale + contrast stretch,
deskew); stronger passes (denoise + Otsu binarization, upscaling of small text) only when
confidence is low, and the best result wins. Nothing destructive is applied blindly.
"""

from __future__ import annotations

from PIL import Image, ImageFilter, ImageOps

DESKEW_MAX_ANGLE = 5.0


def to_gray(image: Image.Image) -> Image.Image:
    if image.mode in {"RGBA", "LA", "PA"}:
        background = Image.new("RGB", image.size, "white")
        background.paste(image.convert("RGBA"), mask=image.convert("RGBA").split()[-1])
        image = background
    return image.convert("L")


def light(image: Image.Image) -> Image.Image:
    return ImageOps.autocontrast(to_gray(image), cutoff=1)


def otsu_threshold(gray: Image.Image) -> int:
    histogram = gray.histogram()[:256]
    total = sum(histogram)
    if total == 0:
        return 128
    sum_total = sum(i * h for i, h in enumerate(histogram))
    sum_bg, weight_bg, best, threshold = 0.0, 0, -1.0, 128
    for i, count in enumerate(histogram):
        weight_bg += count
        if weight_bg == 0:
            continue
        weight_fg = total - weight_bg
        if weight_fg == 0:
            break
        sum_bg += i * count
        mean_bg = sum_bg / weight_bg
        mean_fg = (sum_total - sum_bg) / weight_fg
        between = weight_bg * weight_fg * (mean_bg - mean_fg) ** 2
        if between > best:
            best, threshold = between, i
    return threshold


def binarize(image: Image.Image) -> Image.Image:
    gray = light(image).filter(ImageFilter.MedianFilter(3))
    threshold = otsu_threshold(gray)
    return gray.point(lambda p: 255 if p > threshold else 0, mode="L")


def upscale(image: Image.Image, factor: float = 1.6) -> Image.Image:
    size = (int(image.width * factor), int(image.height * factor))
    return image.resize(size, Image.Resampling.LANCZOS)


def _profile_score(image: Image.Image) -> float:
    """Sharpness of the horizontal projection profile: high when text lines are level."""
    rows = image.resize((1, image.height), Image.Resampling.BOX)
    values = list(rows.getdata())
    return float(sum((values[i] - values[i - 1]) ** 2 for i in range(1, len(values))))


def estimate_skew(image: Image.Image) -> float:
    """Skew angle in degrees (counter-clockwise positive), via projection profiles."""
    gray = to_gray(image)
    scale = 900 / max(gray.size)
    if scale < 1:
        gray = gray.resize((max(1, int(gray.width * scale)), max(1, int(gray.height * scale))))
    inverted = ImageOps.invert(ImageOps.autocontrast(gray))

    def score(angle: float) -> float:
        rotated = inverted.rotate(angle, resample=Image.Resampling.BILINEAR, fillcolor=0)
        return _profile_score(rotated)

    best_angle, best_score = 0.0, score(0.0)
    angle = -DESKEW_MAX_ANGLE
    while angle <= DESKEW_MAX_ANGLE + 1e-9:
        if abs(angle) > 1e-9:
            value = score(angle)
            if value > best_score:
                best_angle, best_score = angle, value
        angle += 0.5
    fine = best_angle - 0.4
    while fine <= best_angle + 0.4 + 1e-9:
        value = score(fine)
        if value > best_score:
            best_angle, best_score = fine, value
        fine += 0.1
    return round(best_angle, 2)


def deskew(image: Image.Image, *, min_angle: float = 0.3) -> tuple[Image.Image, float]:
    angle = estimate_skew(image)
    if abs(angle) < min_angle:
        return image, 0.0
    fill = 255 if image.mode == "L" else (255, 255, 255)
    rotated = image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=fill)
    return rotated, angle
