"""Setup-sample and model API shapes (owner screens). Owner: P1."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from .common import UtcTimestamp
from .detection import Thresholds


class SampleOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sample_id: str
    product_id: str
    image_sha256: str
    status: Literal["active", "removed"]
    kept: bool  # the owner reviewed a flag on it and chose to keep it
    note: str | None
    created_at: UtcTimestamp


class SampleDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Literal["keep", "remove", "restore"]
    note: str | None = None


class ModelInfo(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_version: str
    created_at: UtcTimestamp
    is_current: bool
    n_samples: int
    settings: dict
    calibrations: list[Thresholds]  # oldest first: before/after for every recalibration
