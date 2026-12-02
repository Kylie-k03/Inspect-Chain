"""Measurement -> six-decimal string, done once at the boundary. Owner: P1.

Image maths uses floats internally (NumPy/OpenCV). The moment a number leaves the vision code
for a record, it becomes a fixed six-decimal string, so nothing hashed ever holds a float.
"""

from __future__ import annotations

import math


def six(x: float, lo: float = 0.0) -> str:
    """Finite, non-negative float -> "0.312500". Values below `lo` are clamped to `lo`."""
    v = float(x)
    if not math.isfinite(v):
        raise ValueError("measurement is NaN or infinite")
    return f"{max(v, lo):.6f}"
