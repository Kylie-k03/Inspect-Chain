"""Deterministic stub of the capture quality gate. Owner: P1.

Like the real gate it never raises on a bad image: bytes that are not a JPEG or PNG give
ok=False with an operator message. Anything else passes.
"""

from __future__ import annotations

from ...schemas.detection import GateResult

_MAGIC = (b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")


def quality_gate(frame: bytes, product_id: str) -> GateResult:
    if not frame or not frame.startswith(_MAGIC):
        return GateResult(ok=False, messages=["The photo could not be read: capture again"],
                          checks={"decode": "fail"}, lighting_score="0.000000", sharpness="0.000000")
    return GateResult(ok=True, messages=[], lighting_score="0.820000", sharpness="140.000000",
                      checks={"decode": "pass", "gray_card": "pass", "sharpness": "pass",
                              "brightness": "pass", "colour_cast": "pass", "glare": "pass"},
                      glare_pct="0.000000", aligned=True)
