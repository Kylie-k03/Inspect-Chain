"""Report service interface (Section 3.3). Provider: P3. Switch: USE_STUBS_REPORT.

This switch file is owned by P2; stub.py and impl.py are owned by P3.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ...core.switch import resolve


def manifest(batch_id: str) -> dict[str, Any]:
    """Every number printed in the report, as strings. Built BEFORE signing; its hash is signed."""
    return resolve("report", "manifest")(batch_id)


def build(batch_id: str) -> Path:
    """Render the audit report PDF for a signed batch and return its path."""
    return resolve("report", "build")(batch_id)
