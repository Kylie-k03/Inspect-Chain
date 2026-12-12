"""Scan API request shapes (Section 3.4). P1 owns the route, P2 owns these schemas.

POST /scans is multipart: `frames[]` (2-3 full-resolution images) are file parts; the
fields below arrive as form fields (client_checks and camera as JSON strings).
Client checks are measurements from the browser preview. They are never hashed, so floats
are allowed here.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .common import FinalVerdict


class ClientChecks(BaseModel):
    model_config = ConfigDict(extra="allow")

    distance_ratio: float | None = None
    sharpness: float | None = None
    brightness: float | None = None
    glare_pct: float | None = None
    steady_ms: int | None = None


class CameraInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    width: int = Field(gt=0)
    height: int = Field(gt=0)


class ScanRequest(BaseModel):
    """Form fields of POST /scans (the frames are separate file parts)."""

    model_config = ConfigDict(extra="forbid")

    batch_id: str
    client_checks: ClientChecks
    camera: CameraInfo
    operator_guess: FinalVerdict | None = None  # second-opinion mode only
    idem_key: str = Field(min_length=8, max_length=128)
    # Frames from the live-camera client (P1 Task 7 step 7, C-006). "file_upload" (C-068) is
    # accepted only when the server's ALLOW_FILE_SCANS is on, and is marked in the record.
    capture_source: Literal["live_camera", "file_upload"]


class DecisionRequest(BaseModel):
    """Body of POST /scans/{serial_id}/decision."""

    model_config = ConfigDict(extra="forbid")

    defect_type: str | None = None
    decision: FinalVerdict | None = None
    reason: str | None = None
    # Passed to trust.append_record(). Same key + same record = same hash; same key +
    # different record = DUPLICATE_REQUEST. PROPOSED, see contract log C-007.
    idem_key: str = Field(min_length=8, max_length=128)
