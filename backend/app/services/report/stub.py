"""Deterministic stub of the report service. Owner: P3. Selected by USE_STUBS_REPORT=true.

Call it through the package (`from backend.app.services import report`), never directly.

manifest(batch_id) runs inside P2's signing transaction (R-12), so it is read-only, quick,
deterministic and float-free. It touches no database and computes no numbers, so it claims
none: no count fields at all. The verifier compares only the count fields that are present
(C-043), so a batch signed with this stub still exports and its bundle still checks out.

build(batch_id) writes a plain-text placeholder that says no report was produced. It is not
a PDF and must never be sent to a buyer as a report.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ...config import get_settings
from ...core.errors import DomainError
from ...schemas.report_manifest import ReportManifest, manifest_dict

GENERATOR = "services/report/stub.py (STUB: no report numbers computed)"
_BATCH_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def _check_batch_id(batch_id: Any) -> str:
    if not isinstance(batch_id, str) or not _BATCH_ID.match(batch_id):
        raise DomainError("BAD_SHAPE", "batch_id must be 1-64 letters, digits, '-' or '_'")
    return batch_id


def manifest(batch_id: str) -> dict[str, Any]:
    """Fixed stub manifest: batch_id, a generator that names the stub, and no flags."""
    m = ReportManifest(batch_id=_check_batch_id(batch_id), generator=GENERATOR, flags=[])
    return manifest_dict(m)


def build(batch_id: str) -> Path:
    """Write a placeholder text file (not a report) and return its path."""
    _check_batch_id(batch_id)
    out_dir = get_settings().DATA_DIR / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"stub-{batch_id}.txt"
    path.write_text(
        f"STUB - NO REPORT PRODUCED for batch {batch_id}.\n"
        "The report builder is not available yet (USE_STUBS_REPORT=true).\n"
        "This file contains no inspection numbers and must not be sent to a buyer.\n",
        encoding="utf-8", newline="\n")
    return path
