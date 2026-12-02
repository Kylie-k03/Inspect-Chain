"""Synthetic rig photos and test helpers for the vision service. Owner: P1.

Used by tests (tests/p1, the contract hooks in impl.py) and by scripts/synth_defects.py.
Not called by the app.

A 960 x 720 scene like the capture rig: a coloured matte background, a neutral gray card in the
top-left corner, and a textured "cloth" item filling the locked ROI. Options reproduce each
problem the quality gate must catch, and planted defects for the detector.
"""

from __future__ import annotations

import json

import cv2
import numpy as np

from ...schemas.batch import RoiTemplate
from ..capture.config import CaptureConfig, ProductCapture

W, H = 960, 720
CARD = (40, 40, 120, 120)
ROI = RoiTemplate(x=240, y=120, w=480, h=480, ref_width=W, ref_height=H)


def cloth(h: int, w: int, rng: np.random.Generator, shift: tuple[int, int] = (0, 0)) -> np.ndarray:
    """A woven-looking texture (BGR uint8) with mild random variation between items."""
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    xx += shift[0]
    yy += shift[1]
    weave = 18 * np.sin(xx * 0.55) * np.sin(yy * 0.55) + 10 * np.sin((xx + yy) * 0.13)
    base = np.array([150, 175, 205], np.float32)  # beige
    img = base + weave[..., None] + rng.normal(0, 6, (h, w, 1)).astype(np.float32)
    return np.clip(img, 0, 255).astype(np.uint8)


def make_scene(seed: int = 0, *, brightness: float = 1.0, cast: tuple[float, float, float] | None = None,
               blur: int = 0, glare_frac: float = 0.0, shadow: bool = False, hide_card: bool = False,
               defect: str | None = None, defect_size: int = 40, item_shift: tuple[int, int] = (0, 0),
               printed: bool = False, lot: str | None = None) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.empty((H, W, 3), np.float32)
    img[:] = (70, 60, 48)  # slate-blue mat: clearly coloured, never mistaken for the card
    img += rng.normal(0, 8, (H, W, 1))
    x, y, w, h = CARD
    img[y:y + h, x:x + w] = 118 + rng.normal(0, 1.0, (h, w, 1))  # neutral 18% gray card
    r = ROI
    item = cloth(r.h, r.w, rng, item_shift).astype(np.float32)
    if printed:  # non-repeating print (like a carton), moving with the item
        marks = np.random.default_rng(1234)
        for _ in range(40):
            px, py = int(marks.integers(20, r.w - 60)) - item_shift[0], int(marks.integers(20, r.h - 60)) - item_shift[1]
            colour = tuple(float(c) for c in marks.integers(20, 120, 3))
            if marks.random() < 0.5:
                cv2.rectangle(item, (px, py), (px + int(marks.integers(8, 40)), py + int(marks.integers(8, 40))), colour, -1)
            else:
                cv2.circle(item, (px, py), int(marks.integers(5, 20)), colour, 2)
    if defect == "stain":
        cy, cx = r.h // 2 + rng.integers(-60, 60), r.w // 2 + rng.integers(-60, 60)
        mask = np.zeros((r.h, r.w), np.uint8)
        cv2.ellipse(mask, (int(cx), int(cy)), (defect_size, int(defect_size * 0.7)), 20, 0, 360, 1, -1)
        item[mask.astype(bool)] *= 0.45
    elif defect == "tear":
        cy = r.h // 2 + rng.integers(-60, 60)
        cv2.line(item, (r.w // 4, int(cy)), (r.w // 4 + defect_size * 3, int(cy) + 10), (20, 20, 20), 5)
    if shadow:
        item[:, r.w // 2:] *= 0.4
    img[r.y:r.y + r.h, r.x:r.x + r.w] = item
    if glare_frac > 0:
        rad = int(np.sqrt(glare_frac * r.w * r.h / np.pi))
        cv2.circle(img, (r.x + r.w // 2, r.y + r.h // 2), rad, (255, 255, 255), -1)
    if lot is not None:  # the lot card, on the mat to the right of the item
        from .lotcard import card_image

        lc = card_image(lot, size=160).astype(np.float32)
        img[420:420 + lc.shape[0], 780:780 + lc.shape[1]] = lc
    if hide_card:  # a hand over the card
        img[y - 10:y + h + 10, x - 10:x + w + 10] = (90, 120, 180) + rng.normal(0, 25, (h + 20, w + 20, 1))
    img *= brightness
    if cast:
        img *= np.array(cast, np.float32)
    img = np.clip(img, 0, 255).astype(np.uint8)
    if blur:
        img = cv2.GaussianBlur(img, (blur | 1, blur | 1), 0)
    return img


def jpeg(img: np.ndarray, quality: int = 95) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    assert ok
    return buf.tobytes()


def product(card_box: bool = True, **cfg) -> ProductCapture:
    config = CaptureConfig(card_box=CARD if card_box else None, **cfg)
    return ProductCapture(product_id="P-SYN", config=config, roi=ROI)


def make_product(product_id: str, unit_id: str = "U-TEST", **cfg) -> None:
    """Unit + product rows with the synthetic rig's ROI and card box. Idempotent."""
    from ...db.models_core import Product, Unit
    from ...db.session import WriteSession
    from ...schemas.common import utc_now_ms
    from ..trust.testing import ensure_tables

    ensure_tables()
    config = {"card_box": list(CARD), **cfg}
    with WriteSession.begin() as s:
        if s.get(Unit, unit_id) is None:
            s.add(Unit(unit_id=unit_id, name=f"Unit {unit_id}", created_at=utc_now_ms()))
            s.flush()
        p = s.get(Product, product_id)
        if p is None:
            p = Product(product_id=product_id, unit_id=unit_id, name=f"Product {product_id}",
                        created_at=utc_now_ms())
            s.add(p)
        p.roi_json = ROI.model_dump_json()
        p.capture_config_json = json.dumps(config, sort_keys=True)
