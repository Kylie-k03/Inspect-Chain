"""Lot card check (P1 Task 9). Owner: P1.

Every lot card carries a QR code with the lot code (print them with scripts/lot_card.py). The
scan's full-resolution frame is searched for it, outside the inspection region:

    read_lot_card(frame, roi) -> "LOT-77" | None      None: no card visible or unreadable

The scan route then records lot_card_match = (code == batch.lot_id), or null when unread. Never
guess False: an unreadable card is null, and P2's dispatch only blocks on an actual mismatch.
QR payloads "LOT:<code>" and plain "<code>" are both accepted.
"""

from __future__ import annotations

import cv2
import numpy as np

from ...schemas.batch import RoiTemplate
from .preprocess import decode, roi_box

PREFIX = "LOT:"
MAX_SIDE = 1600  # QR search on a reduced copy: fast, and a printed card stays readable


def parse(payload: str) -> str | None:
    text = (payload or "").strip()
    if text.upper().startswith(PREFIX):
        text = text[len(PREFIX):].strip()
    return text or None


def read_lot_card(frame: bytes, roi: RoiTemplate | None = None) -> str | None:
    img = decode(frame)
    if img is None:
        return None
    if roi is not None:  # the item's own print must never be mistaken for the card
        x, y, w, h = roi_box(img, roi)
        img = img.copy()
        img[y:y + h, x:x + w] = 255
    f = min(1.0, MAX_SIDE / max(img.shape[:2]))
    if f < 1.0:
        img = cv2.resize(img, (int(img.shape[1] * f), int(img.shape[0] * f)), interpolation=cv2.INTER_AREA)
    try:
        text, points, _ = cv2.QRCodeDetector().detectAndDecode(img)
    except cv2.error:
        return None
    if points is None or not text:
        return None
    return parse(text)


def card_image(lot_id: str, size: int = 600) -> np.ndarray:
    """A printable lot card: QR code with "LOT:<code>" and the code in large letters."""
    qr = cv2.QRCodeEncoder.create().encode(f"{PREFIX}{lot_id}")
    side = int(size * 0.75)
    qr = cv2.resize(qr, (side, side), interpolation=cv2.INTER_NEAREST)
    card = np.full((size + 120, size), 255, np.uint8)
    off = (size - side) // 2
    card[off:off + side, off:off + side] = qr
    cv2.putText(card, lot_id, (off, size + 70), cv2.FONT_HERSHEY_SIMPLEX, 2.0, 0, 4, cv2.LINE_AA)
    return cv2.cvtColor(card, cv2.COLOR_GRAY2BGR)
