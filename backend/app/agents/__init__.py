"""Agents interface (Section 3.3). Provider: P3. Switch: USE_STUBS_AGENTS.

This switch file is owned by P2; everything else in agents/ is owned by P3.
"""

from __future__ import annotations

from typing import Any

from ..core.switch import resolve


def review(batch_id: str) -> Any:
    """Batch Review Agent. Returns BatchReview (P3). Template fallback if Lyzr fails."""
    return resolve("agents", "review")(batch_id)
