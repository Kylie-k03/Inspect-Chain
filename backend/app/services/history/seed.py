"""Seeded quality history: the plan, records and unsigned parts of 11 months of bundles. Owner: P3.
P3 Task 9.

plan() -> list[SeedBatch]                   the 44 seeded history batches, deterministic
unsigned_parts(batch, rng) -> SeedParts      linked records, chain root, rules, manifest, covers
import_seeded(bundles, *, expected_fingerprint, unit_id, created_by) -> list[BatchStats]

Every number here is an ILLUSTRATION value chosen for the demo, not a measurement:
  * product P01, 11 months (Dec 2025 - Oct 2026), 4 batches a month, 80-200 items a batch
  * FAIL rate about 3% with model pm-2, about 2% with pm-3
  * planted events: rule set v2 -> v3 in month 4, model pm-2 -> pm-3 in month 6, a short rise in
    "stain" over 3 batches in month 8, exactly one out-of-limit batch in month 11 (H-202610-2), after the 20-batch pm-3
    baseline window (months 6-10), so it does not move the pm-3 centre

SIGNING IS NOT HERE. Inside backend/app only the sign-off route may import trust/signing.py
(P2's tests/p2/test_import_guard.py), so scripts/seed_history.py signs these covers with the
demo owner key of scripts/seed_demo.py, writes the bundles under DATA_DIR/history_seed/, adds
B-014 and calls import_seeded(). The importer is given each bundle's root as built here and the
fingerprint of seed_demo's key: never values read back from the bundle. A fixed random seed and
a fixed clock: byte-identical output. Every row is seeded (the manifest says seeded: true).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from ...db.models_core import Batch
from ...schemas.batch_stats import BatchStats
from ...schemas.bundle import SignatureCovers
from ...schemas.rule_set import Rule, RuleSet
from ...schemas.scan_record import ScanRecord
from ..report.manifest_builder import build_manifest
from ..trust.canonical import canonical_sha256, sha256_hex
from ..trust.hashchain import build_chain
from .importer import import_bundle

SEED = 20251201
PRODUCT_ID = "P01"
T_PASS, T_UNSURE = "0.410000", "0.550000"
CAMERA_ID = "cam-laptop-1 1280x720"
GATES_OK = {"alignment": "pass", "brightness": "pass", "colour_cast": "pass", "glare": "pass", "sharpness": "pass"}
FIRST_MONTH = (2025, 12)
MONTHS = 11
BATCHES_PER_MONTH = 4
SIZE_RANGE = (80, 200)
RATE_PM2, RATE_PM3 = Decimal("0.030000"), Decimal("0.020000")  # illustration values
RULES_V3_FROM_MONTH, MODEL_PM3_FROM_MONTH = 4, 6
STAIN_RISE_MONTH, STAIN_RISE_BATCHES, STAIN_RISE_EXTRA = 8, (0, 1, 2), 3
OUT_OF_LIMIT_MONTH, OUT_OF_LIMIT_BATCH, OUT_OF_LIMIT_RATE = 11, 1, Decimal("0.090000")
UNSURE_RATE = Decimal("0.030000")
DEFECTS = ("stain", "tear", "scratch", "crease")
DEMO_BATCH = "B-014"


def _rules(version: str) -> RuleSet:
    stain_limit = "1.500000" if version == "v2" else "2.000000"
    return RuleSet(
        version=version, provenance="buyer",
        source_sha256=sha256_hex(f"Buyer QA spec ACME-PKG-07 {version} (seeded history)".encode()),
        rules=[Rule(defect_type="stain", action="reject", max_area_pct=stain_limit, max_count=None, source="buyer"),
               Rule(defect_type="tear", action="reject", max_area_pct=None, max_count=None, source="buyer"),
               Rule(defect_type="scratch", action="flag", max_area_pct="1.000000", max_count=None, source="buyer"),
               Rule(defect_type="crease", action="reject", max_area_pct="5.000000", max_count=None,
                    source="owner_confirmed")])


@dataclass(frozen=True)
class SeedBatch:
    month: int  # 1..11
    index: int  # 0..3 within the month
    batch_id: str
    lot_id: str
    day: datetime
    size: int
    fails: list[str]  # defect type of every FAIL item
    model_version: str
    rules: RuleSet


@dataclass(frozen=True)
class SeedBundle:
    batch_id: str
    path: Path
    root: str  # the chain tip this script built: what the importer is told to expect


def plan() -> list[SeedBatch]:
    """The 44 seeded batches, deterministic."""
    rng = random.Random(SEED)
    out = []
    for m in range(1, MONTHS + 1):
        year, month = divmod(FIRST_MONTH[0] * 12 + FIRST_MONTH[1] - 1 + (m - 1), 12)
        month += 1
        model = "pm-3" if m >= MODEL_PM3_FROM_MONTH else "pm-2"
        rate = RATE_PM3 if model == "pm-3" else RATE_PM2
        rules = _rules("v3" if m >= RULES_V3_FROM_MONTH else "v2")
        for j in range(BATCHES_PER_MONTH):
            size = rng.randint(*SIZE_RANGE)
            n_fail = max(0, int((rate * size).to_integral_value()) + rng.choice((-1, 0, 0, 1)))
            fails = [rng.choice(DEFECTS) for _ in range(n_fail)]
            if m == STAIN_RISE_MONTH and j in STAIN_RISE_BATCHES:
                fails += ["stain"] * STAIN_RISE_EXTRA
            if m == OUT_OF_LIMIT_MONTH and j == OUT_OF_LIMIT_BATCH:
                fails = [rng.choice(DEFECTS) for _ in range(int((OUT_OF_LIMIT_RATE * size).to_integral_value()))]
            bid = f"H-{year}{month:02d}-{j + 1}"
            out.append(SeedBatch(m, j, bid, f"LOT-{bid}", datetime(year, month, 3 + 7 * j, 9, 0, tzinfo=timezone.utc),
                                 size, fails, model, rules))
    return out


def _ts(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def _records(b: SeedBatch, rng: random.Random) -> list[dict[str, Any]]:
    kinds = ["fail"] * len(b.fails) + ["unsure"] * int((UNSURE_RATE * b.size).to_integral_value())
    kinds += ["pass"] * (b.size - len(kinds))
    rng.shuffle(kinds)
    fails = iter(b.fails)
    clock, out = b.day, []
    for i, kind in enumerate(kinds):
        clock += timedelta(seconds=rng.randint(25, 55))
        serial = f"{b.batch_id.replace('-', '')}-{i + 1:04d}"
        rec: dict[str, Any] = {
            "serial_id": serial, "batch_id": b.batch_id, "operator_id": f"op{i % 3 + 1}", "timestamp": _ts(clock),
            "image_sha256_full": sha256_hex(f"seeded-history-full-{serial}".encode()),
            "image_sha256_inference_input": sha256_hex(f"seeded-history-input-{serial}".encode()),
            "threshold_pass": T_PASS, "threshold_unsure": T_UNSURE, "model_version": b.model_version,
            "human_override": None, "second_opinion": None, "defect_type": None, "severity_pct": "0.000000",
            "rule_id": None, "rule_result": None,
            "lighting_score": f"0.{rng.randint(780000, 880000):06d}", "glare_masked_pct": "0.500000",
            "gate_results": dict(GATES_OK), "lot_card_match": True, "camera_id": CAMERA_ID,
        }
        if kind == "pass":
            rec.update(detector_score=f"0.{rng.randint(180000, 395000):06d}", ai_verdict="pass", final_verdict="pass")
        elif kind == "unsure":
            rec.update(detector_score=f"0.{rng.randint(415000, 545000):06d}", ai_verdict="unsure", final_verdict="pass",
                       human_override={"operator_id": rec["operator_id"], "decision": "pass",
                                       "reason": "UNSURE resolved: no defect visible"})
        else:
            dtype = next(fails)
            rec.update(detector_score=f"0.{rng.randint(560000, 900000):06d}", ai_verdict="fail", final_verdict="fail",
                       defect_type=dtype, severity_pct=f"{rng.randint(1, 4)}.{rng.randint(0, 999999):06d}",
                       rule_id=f"R-{dtype}-{b.rules.version}", rule_result="reject")
        out.append(rec)
    return out


@dataclass(frozen=True)
class SeedParts:
    batch: SeedBatch
    records: list[dict[str, Any]]  # linked
    root: str  # chain tip as built here
    report_manifest: dict[str, Any]
    covers: SignatureCovers
    signed_at: str


def unsigned_parts(b: SeedBatch, rng: random.Random) -> SeedParts:
    """Everything of one seeded bundle except the signature."""
    linked, tip = build_chain(_records(b, rng))
    for r in linked:
        ScanRecord.model_validate(r)
    rules_sha = canonical_sha256(b.rules.model_dump(mode="json"))
    batch = Batch(batch_id=b.batch_id, unit_id="U-01", product_id=PRODUCT_ID, lot_id=b.lot_id, size=b.size,
                  status="signed", seeded=True, threshold_pass=T_PASS, threshold_unsure=T_UNSURE,
                  threshold_status="confirmed", model_version=b.model_version, rule_set_version=b.rules.version,
                  rules_sha256=rules_sha, buyer_limits_json=None)
    manifest = build_manifest(batch, linked)
    covers = SignatureCovers(root=tip, rules=rules_sha, manifest=canonical_sha256(manifest), lot=b.lot_id)
    return SeedParts(b, linked, tip, manifest, covers, _ts(b.day.replace(hour=17, minute=30)))


def import_seeded(bundles: list[SeedBundle], *, expected_fingerprint: str, unit_id: str = "U-01",
                  created_by: str = "seed_history") -> list[BatchStats]:
    """Import every seeded bundle with its built root and the given fingerprint. Idempotent."""
    return [import_bundle(sb.path, unit_id=unit_id, created_by=created_by, buyer_root=sb.root,
                          expected_fingerprint=expected_fingerprint) for sb in bundles]
