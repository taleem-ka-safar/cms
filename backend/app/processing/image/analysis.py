"""Image content analysis used to protect educational detail.

* graphic  - few distinct colours: diagrams, charts, screenshots, rendered equations
* document - low saturation, mostly light background with dark strokes: scanned pages,
             handwritten notes, whiteboard photos
* photo    - everything else

Graphic and document images are encoded losslessly (or at near-lossless quality) and are
never downscaled below a legibility floor; photos can take ordinary lossy compression.
"""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image, ImageStat

ANALYSIS_SIZE = 384


@dataclass(frozen=True)
class ImageContent:
    kind: str  # graphic | document | photo
    unique_colors: int | None
    light_ratio: float
    dark_ratio: float
    saturation: float

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "unique_colors": self.unique_colors,
            "light_ratio": round(self.light_ratio, 3),
            "dark_ratio": round(self.dark_ratio, 3),
            "saturation": round(self.saturation, 1),
        }


def analyze_image_content(image: Image.Image) -> ImageContent:
    sample = image.convert("RGB")
    sample.thumbnail((ANALYSIS_SIZE, ANALYSIS_SIZE), Image.Resampling.NEAREST)
    colors = sample.getcolors(maxcolors=4096)
    unique = len(colors) if colors is not None else None

    gray = sample.convert("L")
    histogram = gray.histogram()
    total = sum(histogram) or 1
    light = sum(histogram[200:]) / total
    dark = sum(histogram[:110]) / total
    saturation = float(ImageStat.Stat(sample.convert("HSV")).mean[1])

    if unique is not None and unique <= 256:
        kind = "graphic"
    elif saturation < 40 and light >= 0.5 and dark >= 0.01:
        kind = "document"
    elif unique is not None and unique <= 1500 and light >= 0.4:
        kind = "graphic"
    else:
        kind = "photo"
    return ImageContent(kind, unique, light, dark, saturation)


def is_graphic_image(image: Image.Image) -> bool:
    return analyze_image_content(image).kind in {"graphic", "document"}
