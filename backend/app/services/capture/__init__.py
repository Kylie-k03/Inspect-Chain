"""Capture service interface (Section 3.3). Provider: P1. Switch: USE_STUBS_VISION.

This switch file is owned by P2; stub.py and impl.py are owned by P1.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from ...core.switch import resolve

if TYPE_CHECKING:
    from ...schemas.detection import GateResult


def quality_gate(frame: bytes, product_id: str) -> "GateResult":
    """Never raises on a bad image: returns ok=False with operator messages."""
    return resolve("capture", "quality_gate")(frame, product_id)
