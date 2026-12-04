"""One quality-history row from a VERIFIED bundle. Owner: P3. P3 Task 9.

build_stats(bundle, bundle_sha256) -> BatchStats       pure; the caller has verified the bundle

Counts are recomputed from the signed records, never read from the manifest's numbers: P2's
bundle_verify.recompute_counts() (the same function both verifiers use: final verdicts, and
unsure_resolved = every record whose ai_verdict is "unsure", C-043) and the report's own
defect-mix counter. Descriptors come from parts the signature covers:
  * model_version: the records (chain-covered); a batch whose records name two models is refused
  * rule_set_version: the rule set (covers.rules hashes it); rules_sha256 and root: covers
  * product_id and seeded: the report manifest (covers.manifest hashes it)
signed_at is NOT covered by the signature; the importer checks it is not before the last record.
"""

from __future__ import annotations

import json
from typing import Any

from ...core.errors import DomainError
from ...db.models_buyer import BatchStatsRow
from ...schemas.batch_stats import BatchStats
from ..report.manifest_builder import _defect_mix
from ..trust.bundle_verify import recompute_counts


def build_stats(bundle: dict[str, Any], bundle_sha256: str) -> BatchStats:
    records = bundle["records"]
    manifest = bundle["report_manifest"]
    sig = bundle["signature"]
    models = sorted({r["model_version"] for r in records})
    if len(models) > 1:
        raise DomainError("BAD_SHAPE", "the batch's records name more than one model version",
                          {"model_versions": models})
    counts = recompute_counts(records)
    return BatchStats.model_validate({
        "batch_id": bundle["manifest"]["batch_id"],
        "lot_id": bundle["manifest"]["lot_id"],
        "product_id": manifest.get("product_id"),
        "bundle_sha256": bundle_sha256,
        "root": sig["covers"]["root"],
        "key_fingerprint": sig["fingerprint"],
        "signed_at": sig["signed_at"],
        "scanned": counts["scanned"],
        "pass": counts["pass"],
        "fail": counts["fail"],
        "unsure_resolved": counts["unsure_resolved"],
        "defect_rate": counts["defect_rate"],
        "defect_mix": _defect_mix(records),
        "model_version": models[0] if models else manifest.get("model_version", ""),
        "rule_set_version": bundle["rules"].get("version"),
        "rules_sha256": sig["covers"]["rules"],
        "seeded": manifest.get("seeded") is True,
    })


def to_row(stats: BatchStats, unit_id: str, imported_at: str) -> BatchStatsRow:
    return BatchStatsRow(
        unit_id=unit_id, batch_id=stats.batch_id, product_id=stats.product_id, lot_id=stats.lot_id,
        bundle_sha256=stats.bundle_sha256, root=stats.root, key_fingerprint=stats.key_fingerprint,
        signed_at=stats.signed_at, scanned=stats.scanned, pass_count=stats.pass_, fail_count=stats.fail,
        unsure_resolved=stats.unsure_resolved, defect_rate=stats.defect_rate,
        defect_mix_json=json.dumps(stats.defect_mix, sort_keys=True), model_version=stats.model_version,
        rule_set_version=stats.rule_set_version, rules_sha256=stats.rules_sha256, seeded=stats.seeded,
        imported_at=imported_at)


def from_row(row: BatchStatsRow) -> BatchStats:
    return BatchStats.model_validate({
        "batch_id": row.batch_id, "lot_id": row.lot_id, "product_id": row.product_id,
        "bundle_sha256": row.bundle_sha256, "root": row.root, "key_fingerprint": row.key_fingerprint,
        "signed_at": row.signed_at, "scanned": row.scanned, "pass": row.pass_count, "fail": row.fail_count,
        "unsure_resolved": row.unsure_resolved, "defect_rate": row.defect_rate,
        "defect_mix": json.loads(row.defect_mix_json), "model_version": row.model_version,
        "rule_set_version": row.rule_set_version, "rules_sha256": row.rules_sha256, "seeded": row.seeded,
    })
