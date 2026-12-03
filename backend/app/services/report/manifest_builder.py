"""Report manifest: every number printed in the audit report, computed from the records.
Owner: P3. P3 Task 1 (the spec's services/report/manifest.py).

manifest(batch_id) -> dict          contract 3.3, called by P2 inside the signing transaction

Not named manifest.py on purpose: services/report/__init__.py (P2) defines a function
`manifest`, and importing a submodule of the same name replaces that function with the module,
which breaks report.manifest(batch_id) for every caller.

Called while P2 holds the SQLite write lock (R-12, C-039), so it is:
  * read-only: one session, exactly two SELECTs (the batch row and its records), no writes,
    no principal, no other service calls that touch the database
  * deterministic: records sorted by serial_id, defect_mix sorted, flags in a fixed order,
    and the result goes through ReportManifest, so no float can get in
Counts come from final verdicts through P2's own functions (stats_from_records,
dispatch_decision, ratio6, shipped_score_summary), so the report, the dashboard, the dispatch
decision and the verifier cannot disagree (R-11). unsure_resolved counts every record whose
ai_verdict is "unsure" (C-043). Field names follow scripts/seed_demo.py demo_manifest().
"""

from __future__ import annotations

from collections import Counter
from typing import Any

from ...core.errors import DomainError
from ...db.models_core import Batch
from ...db.session import SessionLocal
from ...schemas.report_manifest import ReportManifest, manifest_dict
from ...schemas.rule_set import BuyerLimits
from ..rules.dispatch import dispatch_decision, stats_from_records
from ..trust.append import records_for_batch
from ..trust.bundle import shipped_score_summary
from ..trust.bundle_verify import ratio6

GENERATOR = "services/report/manifest_builder.py"
MANIFEST_STATUSES = ("complete", "signed", "amended")  # an open batch may still have pending scans
NO_LIMITS_REASON = "buyer dispatch limits are not set on this batch"  # same text as dispatch.for_batch


def is_override(record: dict[str, Any]) -> bool:
    """A person changed a definite AI call (PASS or FAIL). Deciding an UNSURE item is not an
    override: those are counted as unsure_resolved. Shared with the review tools."""
    o = record["human_override"]
    return record["ai_verdict"] != "unsure" and bool(o) and o["decision"] != record["ai_verdict"]


def _flags(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Audit flags in a fixed order; only the ones that occurred."""
    image_counts = Counter(r["image_sha256_full"] for r in records)
    flags = [
        {"code": "DUPLICATE_IMAGE", "count": sum(c - 1 for c in image_counts.values() if c > 1)},
        {"code": "LOT_CARD_UNREADABLE", "count": sum(r["lot_card_match"] is None for r in records)},
        {"code": "LOT_CARD_MISMATCH", "count": sum(r["lot_card_match"] is False for r in records)},
        {"code": "ALIGNMENT_FAILED",
         "count": sum(r["gate_results"].get("alignment") == "fail" for r in records)},
        {"code": "RULE_FLAG", "count": sum(r["rule_result"] == "flag" for r in records)},
    ]
    return [f for f in flags if f["count"]]


def _defect_mix(records: list[dict[str, Any]]) -> dict[str, int]:
    fails = [r for r in records if r["final_verdict"] == "fail"]
    untyped = [r["serial_id"] for r in fails if not r["defect_type"]]
    if untyped:
        raise DomainError("BAD_SHAPE", f"{len(untyped)} FAIL record(s) have no defect type; every "
                          "final FAIL needs one before the batch can be reported",
                          {"serial_ids": untyped})
    return dict(sorted(Counter(r["defect_type"] for r in fails).items()))


def _dispatch(batch: Batch, records: list[dict[str, Any]]) -> dict[str, Any]:
    stats, _ = stats_from_records(
        records, batch.size, pending=0,  # complete batches have no pending scans (C-030)
        pinned_model_version=batch.model_version,
        pinned_thresholds=(batch.threshold_pass, batch.threshold_unsure) if batch.threshold_pass else None)
    if not batch.buyer_limits_json:
        return {"decision": "hold", "reasons": [NO_LIMITS_REASON]}
    decision, reasons = dispatch_decision(stats, BuyerLimits.model_validate_json(batch.buyer_limits_json))
    return {"decision": decision, "reasons": reasons}


def build_manifest(batch: Batch, records: list[dict[str, Any]]) -> dict[str, Any]:
    """Pure function: the manifest of `batch` from its records (no database access)."""
    if batch.status not in MANIFEST_STATUSES:
        raise DomainError("BAD_TRANSITION", f"batch {batch.batch_id} is {batch.status}: the report "
                          "manifest is built only for a completed batch", {"status": batch.status})
    n = len(records)
    if n == 0 or not batch.size:
        raise DomainError("EMPTY_BATCH", f"batch {batch.batch_id} has {n} record(s) and size "
                          f"{batch.size}: rates cannot be computed")

    recs = sorted(records, key=lambda r: r["serial_id"])
    final = Counter(r["final_verdict"] for r in recs)
    overrides = sum(1 for r in recs if is_override(r))

    fields: dict[str, Any] = {
        "seeded": bool(batch.seeded),
        "generator": GENERATOR,
        "batch_id": batch.batch_id,
        "lot_id": batch.lot_id,
        "product_id": batch.product_id,
        "batch_size": batch.size,
        "scanned": n,
        "coverage": ratio6(n, batch.size),
        "pass": final["pass"],
        "fail": final["fail"],
        "unsure_resolved": sum(r["ai_verdict"] == "unsure" for r in recs),
        "overrides": overrides,
        "defect_rate": ratio6(final["fail"], n),
        "defect_mix": _defect_mix(recs),
        "threshold_pass": batch.threshold_pass,
        "threshold_unsure": batch.threshold_unsure,
        "threshold_status": batch.threshold_status,
        "model_version": batch.model_version,
        "rule_set_version": batch.rule_set_version,
        "rules_sha256": batch.rules_sha256,
        "buyer_limits": BuyerLimits.model_validate_json(batch.buyer_limits_json).model_dump()
        if batch.buyer_limits_json else None,
        "dispatch": _dispatch(batch, recs),
        "flags": _flags(recs),
        "shipped_scores": shipped_score_summary(recs),  # C-012
    }
    # a value the batch does not have is left out, never written as null
    m = ReportManifest.model_validate({k: v for k, v in fields.items() if v is not None})
    return manifest_dict(m)


def manifest(batch_id: str) -> dict[str, Any]:
    """The report manifest of a completed batch. Read-only: two SELECTs, no writes."""
    with SessionLocal() as s:
        batch = s.get(Batch, batch_id)
        if batch is None:
            raise DomainError("NOT_FOUND", f"batch {batch_id} not found")
        records = records_for_batch(batch_id, s)
        return build_manifest(batch, records)
