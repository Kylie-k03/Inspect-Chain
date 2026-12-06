"""Defect-card images: the photo with its boxes, and a heatmap close-up. Owner: P3 (Task 2).

Pure functions over bytes (Pillow, imported inside functions so stub mode and app start-up
never need it). No database, no clock, no randomness: the same inputs give the same JPEG bytes.

Coordinate systems (P1, schemas/detection.py and services/vision/preprocess.py):
  * the product's ROI is stored in REFERENCE-photo pixels (RoiTemplate x, y, w, h, ref_width,
    ref_height); a scan photo of another size scales it (preprocess._scale_box)
  * the ROI crop is stretched to the model's square input, and the anomaly map (the stored
    heatmap PNG, already colour-mapped by P1) has that size
  * Region.box is (x, y, w, h) in HEATMAP pixels
So a region box goes back onto the photo as
    x_img = roi_x + x * roi_w / heatmap_w        y_img = roi_y + y * roi_h / heatmap_h
(roi_box_in_image + region_to_image below). When the item was aligned to a template before
scoring, the crop was warped first and the position on the photo is approximate; the card says so.
"""

from __future__ import annotations

import base64
import io
from dataclasses import dataclass
from typing import Any

MAX_SIDE = 900  # px: report images are downscaled; full size stays in the bundle / server
CLOSEUP_SIDE = 360
JPEG_QUALITY = 82
HEATMAP_ALPHA = 0.45  # share of the heatmap in the close-up blend
BOX_COLOUR = (255, 0, 170)  # magenta: visible on the JET colour map and on most products
ROI_COLOUR = (40, 160, 255)


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int

    def as_tuple(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.w, self.h


def roi_box_in_image(roi: dict[str, Any] | None, image_size: tuple[int, int]) -> Box:
    """The product ROI (reference-photo pixels) in this photo's pixels; the whole photo if none.
    Same rounding and clamping as P1's preprocess._scale_box, so the crop is the one scored."""
    w, h = image_size
    if not roi:
        return Box(0, 0, w, h)
    sx, sy = w / roi["ref_width"], h / roi["ref_height"]
    x0, y0 = int(round(roi["x"] * sx)), int(round(roi["y"] * sy))
    x1, y1 = int(round((roi["x"] + roi["w"]) * sx)), int(round((roi["y"] + roi["h"]) * sy))
    x0, y0 = max(0, min(x0, w - 1)), max(0, min(y0, h - 1))
    x1, y1 = max(x0 + 1, min(x1, w)), max(y0 + 1, min(y1, h))
    return Box(x0, y0, x1 - x0, y1 - y0)


def region_to_image(box: tuple[int, int, int, int], heatmap_size: tuple[int, int], roi: Box) -> Box:
    """A region box in heatmap pixels -> the same region in photo pixels (inverse transform)."""
    hw, hh = heatmap_size
    x, y, bw, bh = box
    sx, sy = roi.w / hw, roi.h / hh
    x0, y0 = roi.x + int(round(x * sx)), roi.y + int(round(y * sy))
    x1, y1 = roi.x + int(round((x + bw) * sx)), roi.y + int(round((y + bh) * sy))
    return Box(x0, y0, max(1, x1 - x0), max(1, y1 - y0))


def scale_box(b: Box, factor: float) -> Box:
    return Box(int(round(b.x * factor)), int(round(b.y * factor)),
               max(1, int(round(b.w * factor))), max(1, int(round(b.h * factor))))


def _open(data: bytes):
    from PIL import Image, ImageOps

    img = Image.open(io.BytesIO(data))
    img.load()
    return ImageOps.exif_transpose(img).convert("RGB")  # phones store rotation in EXIF


def image_size(data: bytes) -> tuple[int, int]:
    return _open(data).size


def _fit(img, side: int):
    from PIL import Image

    f = min(1.0, side / max(img.size))
    if f < 1.0:
        img = img.resize((max(1, round(img.width * f)), max(1, round(img.height * f))), Image.LANCZOS)
    return img, f


def _jpeg(img) -> bytes:
    out = io.BytesIO()
    img.save(out, format="JPEG", quality=JPEG_QUALITY, optimize=True)  # no EXIF: nothing personal
    return out.getvalue()


def _rect(draw, b: Box, colour, width: int) -> None:
    draw.rectangle([b.x, b.y, b.x + b.w - 1, b.y + b.h - 1], outline=colour, width=width)


def photo_with_boxes(photo: bytes, roi: dict[str, Any] | None, regions: list[tuple[int, int, int, int]],
                     heatmap_size: tuple[int, int] | None) -> bytes:
    """The photo, at most MAX_SIDE px, with the inspection region (blue) and every defect
    region (magenta) drawn on it. JPEG bytes."""
    from PIL import ImageDraw

    img = _open(photo)
    roi_box = roi_box_in_image(roi, img.size)
    small, f = _fit(img, MAX_SIDE)
    draw = ImageDraw.Draw(small)
    width = max(2, round(max(small.size) / 300))
    _rect(draw, scale_box(roi_box, f), ROI_COLOUR, width)
    if heatmap_size:
        for r in regions:
            _rect(draw, scale_box(region_to_image(r, heatmap_size, roi_box), f), BOX_COLOUR, width + 1)
    return _jpeg(small)


def heatmap_closeup(photo: bytes, roi: dict[str, Any] | None, heatmap_png: bytes,
                    regions: list[tuple[int, int, int, int]]) -> bytes:
    """The inspection region of the photo blended with P1's colour-mapped heatmap, region boxes
    on top. Both are stretched to the heatmap's square, exactly as the model saw the crop."""
    from PIL import Image, ImageDraw

    img = _open(photo)
    rb = roi_box_in_image(roi, img.size)
    heat = _open(heatmap_png)
    crop = img.crop((rb.x, rb.y, rb.x + rb.w, rb.y + rb.h)).resize(heat.size, Image.LANCZOS)
    blend = Image.blend(crop, heat, HEATMAP_ALPHA)
    side = CLOSEUP_SIDE
    f = side / max(heat.size)
    blend = blend.resize((max(1, round(heat.width * f)), max(1, round(heat.height * f))), Image.LANCZOS)
    draw = ImageDraw.Draw(blend)
    for r in regions:
        _rect(draw, scale_box(Box(*r), f), BOX_COLOUR, 3)
    return _jpeg(blend)


def thumbnail(photo: bytes, roi: dict[str, Any] | None, side: int = 220) -> bytes:
    """The inspection region only, small: for the gallery of passed items."""
    img = _open(photo)
    rb = roi_box_in_image(roi, img.size)
    crop, _ = _fit(img.crop((rb.x, rb.y, rb.x + rb.w, rb.y + rb.h)), side)
    return _jpeg(crop)


def data_uri(jpeg: bytes) -> str:
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
