"""Shared example data in exact contract shapes. Use these in any test (P1, P2, P3)."""

from __future__ import annotations

import copy
import hashlib
from typing import Any


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


EXAMPLE_DRAFT: dict[str, Any] = {
    "serial_id": "B014-0057",
    "batch_id": "B-014",
    "operator_id": "op3",
    "image_sha256_full": sha("full-0057"),
    "image_sha256_inference_input": sha("input-0057"),
    "detector_score": "0.312500",
    "threshold_pass": "0.410000",
    "threshold_unsure": "0.550000",
    "model_version": "pm-3",
    "ai_verdict": "pass",
    "human_override": None,
    "second_opinion": None,
    "defect_type": None,
    "severity_pct": "0.000000",
    "rule_id": None,
    "rule_result": None,
    "lighting_score": "0.820000",
    "glare_masked_pct": "1.400000",
    "gate_results": {"sharpness": "pass"},
    "lot_card_match": True,
    "camera_id": "cam-laptop-1",
    "final_verdict": "pass",
}


def draft(**overrides: Any) -> dict[str, Any]:
    d = copy.deepcopy(EXAMPLE_DRAFT)
    d.update(overrides)
    return d


def drafts(n: int, batch_id: str = "B-014") -> list[dict[str, Any]]:
    prefix = batch_id.replace("-", "")
    return [
        draft(
            serial_id=f"{prefix}-{i:04d}",
            batch_id=batch_id,
            image_sha256_full=sha(f"full-{batch_id}-{i}"),
            image_sha256_inference_input=sha(f"input-{batch_id}-{i}"),
        )
        for i in range(1, n + 1)
    ]
