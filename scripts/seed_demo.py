"""Seeded demo batch and signed bundles. Owner: P2. SEEDED DATA, NOT REAL SCANS.

    python scripts/seed_demo.py                 # writes verifier/sample_bundle/ and loads the DB
    python scripts/seed_demo.py --no-db         # files only
    python scripts/seed_demo.py --out some/dir

Writes (byte-for-byte identical on every run: fixed random seed, fixed clock, deterministic
Ed25519 demo keys):
    bundle.json           100 chained records for batch B-014, signed by the demo owner key
    bundle_tampered.json  one record edited by hand (naive edit): the chain breaks at it
    bundle_resigned.json  same edit, chain rebuilt and re-signed with a different key: the
                          bundle is internally consistent, but its root and key fingerprint
                          no longer match what the buyer received at sign-off
    expected.json         what a verifier must report for each file

Planted for P3 (review agent, alerts, report) and the demo:
    * op3 overrides 2 of 5 FAIL calls (40%); op1 and op2 override none
    * 3 duplicate image hashes (op3 re-scanning the same items)
    * a stretch of 8 scans with poor lighting (serials B014-0071..0078)
    * 3 unreadable lot cards (null) and 1 lot-card mismatch (false)
    * op1 runs second-opinion mode and passed 2 items the AI failed
    * defect rate 10% against a buyer limit of 5%, so dispatch is HOLD

The report manifest here is a seeded stand-in built in this script. P3's report.manifest()
replaces it for real batches. Its count fields follow proposal C-013 and its shipped-score
summary follows C-012.
"""

from __future__ import annotations

import argparse
import copy
import json
import random
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.schemas.bundle import Bundle, BundleManifest, SignatureCovers  # noqa: E402
from backend.app.schemas.common import fmt6  # noqa: E402
from backend.app.schemas.rule_set import BuyerLimits, Rule, RuleSet  # noqa: E402
from backend.app.services.rules.dispatch import dispatch_decision, stats_from_records  # noqa: E402
from backend.app.services.trust.bundle import shipped_score_summary  # noqa: E402
from backend.app.schemas.scan_record import ScanRecord  # noqa: E402
from backend.app.services.trust.canonical import canonical_sha256, sha256_hex  # noqa: E402
from backend.app.services.trust.hashchain import build_chain, verify  # noqa: E402
from backend.app.services.trust.signing import demo_private_key, sign_covers  # noqa: E402

SEED = 42
BATCH_ID = "B-014"
LOT_ID = "LOT-2026-11-014"
PRODUCT_ID = "P01"
BATCH_SIZE = 100
MODEL_VERSION = "pm-3"
T_PASS = "0.410000"
T_UNSURE = "0.550000"
CAMERA_ID = "cam-laptop-1"
START = datetime(2026, 11, 26, 9, 0, 0, tzinfo=timezone.utc)
SIGNED_AT = "2026-11-26T17:30:00.000Z"
OWNER_KEY_LABEL = "inspect-chain/seeded-demo/owner-unit-01"
ATTACKER_KEY_LABEL = "inspect-chain/seeded-demo/attacker"
BUYER_LIMITS = {"max_defect_rate": "0.050000", "min_coverage": "1.000000"}
RESCAN_P0 = "0.030000"
RESCAN_ALPHA = "0.050000"
DEFAULT_OUT = REPO_ROOT / "verifier" / "sample_bundle"

GATES_OK = {"alignment": "pass", "brightness": "pass", "colour_cast": "pass",
            "glare": "pass", "sharpness": "pass"}

RULE_SET = RuleSet(
    version="v3",
    provenance="buyer",
    source_sha256=sha256_hex(b"Buyer QA spec ACME-PKG-07 rev 3 (seeded demo)"),
    rules=[
        Rule(defect_type="stain", action="reject", max_area_pct="2.000000", max_count=None,
             source="buyer"),
        Rule(defect_type="tear", action="reject", max_area_pct=None, max_count=None,
             source="buyer"),
        Rule(defect_type="scratch", action="flag", max_area_pct="1.000000", max_count=None,
             source="buyer"),
        Rule(defect_type="crease", action="reject", max_area_pct="5.000000", max_count=None,
             source="owner_confirmed"),
    ],
)

# Items per operator and kind. op3 overrides 2 of their 5 FAIL calls (40%).
PLANS: dict[str, dict[str, int]] = {
    "op1": {"pass": 27, "unsure_pass": 2, "unsure_fail": 1, "fail": 4},
    "op2": {"pass": 27, "unsure_pass": 2, "unsure_fail": 1, "fail": 3},
    "op3": {"pass": 26, "unsure_pass": 1, "unsure_fail": 1, "fail": 3, "fail_overridden": 2},
}

# Defect type and severity (% of ROI) tapped on FAIL items, in serial order. Chosen so every
# rule outcome appears: reject, accept (under the limit) and flag.
FAIL_DEFECTS = [
    ("stain", "3.100000"), ("stain", "1.200000"), ("stain", "2.600000"), ("tear", "0.800000"),
    ("tear", "1.500000"), ("scratch", "1.400000"), ("scratch", "0.600000"),
    ("crease", "6.200000"), ("crease", "2.000000"), ("stain", "4.400000"),
]
UNSURE_FAIL_DEFECTS = [("stain", "2.200000"), ("scratch", "1.100000"), ("tear", "0.400000")]

POOR_LIGHTING = range(70, 78)  # indices -> serials B014-0071..0078
LOT_CARD_UNREADABLE = {12, 47, 83}
LOT_CARD_MISMATCH = {58}
ALIGNMENT_FAILED = {30, 64}


def micro(rng: random.Random, lo: int, hi: int) -> str:
    """Random six-decimal string between lo and hi micro-units. No floats involved."""
    return fmt6(Decimal(rng.randint(lo, hi)) / Decimal(1_000_000))


def apply_rule(defect_type: str, severity_pct: str) -> tuple[str, str]:
    """Seed-local rule check: a limit exceeded, or a rule with no limits, triggers the action."""
    rule = RULE_SET.get(defect_type)
    rule_id = f"R-{defect_type}-{RULE_SET.version}"
    if rule is None:
        return "flag", rule_id
    no_limits = rule.max_area_pct is None and rule.max_count is None
    over = rule.max_area_pct is not None and Decimal(severity_pct) > Decimal(rule.max_area_pct)
    return (rule.action if (no_limits or over) else "accept"), rule_id


def final_from_rule(action: str, operator_decision: str) -> str:
    """Proposal C-011: reject -> fail, accept -> pass, flag -> the operator's decision stands."""
    return {"reject": "fail", "accept": "pass"}.get(action, operator_decision)


def ts(t: datetime) -> str:
    return t.strftime("%Y-%m-%dT%H:%M:%S.") + f"{t.microsecond // 1000:03d}Z"


def build_records(rng: random.Random) -> list[dict[str, Any]]:
    # 1. Each operator's queue of kinds, shuffled, then interleaved round-robin (3 stations).
    queues = {}
    for op, plan in PLANS.items():
        kinds = [k for k, n in plan.items() for _ in range(n)]
        rng.shuffle(kinds)
        queues[op] = kinds
    order: list[tuple[str, str]] = []
    while any(queues.values()):
        for op in PLANS:
            if queues[op]:
                order.append((op, queues[op].pop()))
    assert len(order) == BATCH_SIZE

    fail_defects = iter(FAIL_DEFECTS)
    unsure_defects = iter(UNSURE_FAIL_DEFECTS)
    op1_fails_seen = 0
    clock = START
    records = []

    for i, (op, kind) in enumerate(order):
        serial = f"B014-{i + 1:04d}"
        clock += timedelta(seconds=rng.randint(25, 55), milliseconds=rng.randint(0, 999))
        override = None
        defect_type = None
        severity = "0.000000"
        rule_id = rule_result = None

        if kind == "pass":
            score, ai, final = micro(rng, 180000, 395000), "pass", "pass"
        elif kind == "unsure_pass":
            score, ai, final = micro(rng, 415000, 545000), "unsure", "pass"
            severity = micro(rng, 100000, 600000)
            override = {"operator_id": op, "decision": "pass",
                        "reason": "UNSURE resolved: no defect visible"}
        elif kind == "unsure_fail":
            score, ai = micro(rng, 415000, 545000), "unsure"
            defect_type, severity = next(unsure_defects)
            override = {"operator_id": op, "decision": "fail",
                        "reason": "UNSURE resolved: defect confirmed"}
            rule_result, rule_id = apply_rule(defect_type, severity)
            final = final_from_rule(rule_result, "fail")
        elif kind == "fail":
            score, ai = micro(rng, 560000, 880000), "fail"
            defect_type, severity = next(fail_defects)
            rule_result, rule_id = apply_rule(defect_type, severity)
            final = final_from_rule(rule_result, "fail")
        elif kind == "fail_overridden":
            score, ai, final = micro(rng, 560000, 700000), "fail", "pass"
            severity = micro(rng, 1000000, 3000000)
            override = {"operator_id": op, "decision": "pass",
                        "reason": "Operator judged the item acceptable"}
        else:  # pragma: no cover
            raise ValueError(kind)

        second_opinion = None
        if op == "op1":  # op1 works in second-opinion mode
            if ai == "fail":
                op1_fails_seen += 1
                second_opinion = "pass" if op1_fails_seen <= 2 else "fail"
            else:
                second_opinion = "pass"

        gates = dict(GATES_OK)
        if i in ALIGNMENT_FAILED:
            gates["alignment"] = "fail"
        lighting = micro(rng, 550000, 620000) if i in POOR_LIGHTING else micro(rng, 780000, 880000)
        lot_card = None if i in LOT_CARD_UNREADABLE else (i not in LOT_CARD_MISMATCH)

        records.append({
            "serial_id": serial,
            "batch_id": BATCH_ID,
            "operator_id": op,
            "timestamp": ts(clock),
            "image_sha256_full": sha256_hex(f"seeded-full-{serial}".encode()),
            "image_sha256_inference_input": sha256_hex(f"seeded-input-{serial}".encode()),
            "detector_score": score,
            "threshold_pass": T_PASS,
            "threshold_unsure": T_UNSURE,
            "model_version": MODEL_VERSION,
            "ai_verdict": ai,
            "human_override": override,
            "second_opinion": second_opinion,
            "defect_type": defect_type,
            "severity_pct": severity,
            "rule_id": rule_id,
            "rule_result": rule_result,
            "lighting_score": lighting,
            "glare_masked_pct": micro(rng, 0, 2500000),
            "gate_results": gates,
            "lot_card_match": lot_card,
            "camera_id": CAMERA_ID,
            "final_verdict": final,
        })

    # 2. Duplicates: op3's last three passing scans reuse the images of their first three.
    op3_pass = [r for r in records if r["operator_id"] == "op3" and r["ai_verdict"] == "pass"]
    for src, dup in zip(op3_pass[:3], op3_pass[-3:]):
        dup["image_sha256_full"] = src["image_sha256_full"]
        dup["image_sha256_inference_input"] = src["image_sha256_inference_input"]
    return records


def demo_manifest(records: list[dict[str, Any]], rules_sha: str) -> dict[str, Any]:
    """Seeded stand-in for P3's report.manifest(). Every number is computed from the records."""
    n = len(records)
    final = Counter(r["final_verdict"] for r in records)
    # every UNSURE record ends with a human decision, so all of them count (same meaning as
    # bundle_verify.recompute_counts and verify.js; C-043)
    unsure_resolved = sum(1 for r in records if r["ai_verdict"] == "unsure")
    overrides = [r for r in records if r["ai_verdict"] != "unsure" and r["human_override"]
                 and r["human_override"]["decision"] != r["ai_verdict"]]
    defect_rate = Decimal(final["fail"]) / Decimal(n)
    coverage = Decimal(n) / Decimal(BATCH_SIZE)

    image_counts = Counter(r["image_sha256_full"] for r in records)
    flags = [
        {"code": "DUPLICATE_IMAGE", "count": sum(c - 1 for c in image_counts.values() if c > 1)},
        {"code": "LOT_CARD_UNREADABLE", "count": sum(r["lot_card_match"] is None for r in records)},
        {"code": "LOT_CARD_MISMATCH", "count": sum(r["lot_card_match"] is False for r in records)},
        {"code": "ALIGNMENT_FAILED",
         "count": sum(r["gate_results"].get("alignment") == "fail" for r in records)},
        {"code": "RULE_FLAG", "count": sum(r["rule_result"] == "flag" for r in records)},
    ]
    flags = [f for f in flags if f["count"]]

    # the app's own dispatch logic, so the seeded manifest can never disagree with it
    stats, _ = stats_from_records(records, BATCH_SIZE, pending=0,
                                  pinned_model_version=MODEL_VERSION,
                                  pinned_thresholds=(T_PASS, T_UNSURE))
    decision, reasons = dispatch_decision(stats, BuyerLimits(**BUYER_LIMITS))

    return {
        "seeded": True,
        "generator": "scripts/seed_demo.py",
        "batch_id": BATCH_ID,
        "lot_id": LOT_ID,
        "product_id": PRODUCT_ID,
        "batch_size": BATCH_SIZE,
        "scanned": n,
        "coverage": fmt6(coverage),
        "pass": final["pass"],
        "fail": final["fail"],
        "unsure_resolved": unsure_resolved,
        "overrides": len(overrides),
        "defect_rate": fmt6(defect_rate),
        "defect_mix": dict(sorted(Counter(
            r["defect_type"] for r in records if r["final_verdict"] == "fail").items())),
        "threshold_pass": T_PASS,
        "threshold_unsure": T_UNSURE,
        "threshold_status": "provisional",
        "model_version": MODEL_VERSION,
        "rule_set_version": RULE_SET.version,
        "rules_sha256": rules_sha,
        "buyer_limits": BUYER_LIMITS,
        "dispatch": {"decision": decision, "reasons": reasons},
        "flags": flags,
        "shipped_scores": shipped_score_summary(records),
        "rescan": {"p0": RESCAN_P0, "alpha": RESCAN_ALPHA},  # fixed at signing (R-31)
    }


def make_bundle(records: list[dict[str, Any]], key_label: str) -> dict[str, Any]:
    linked, tip = build_chain(records)
    for r in linked:
        ScanRecord.model_validate(r)  # every record must match the contract exactly
    rules_sha = canonical_sha256(RULE_SET.model_dump(mode="json"))
    manifest = demo_manifest(linked, rules_sha)
    covers = SignatureCovers(root=tip, rules=rules_sha, manifest=canonical_sha256(manifest),
                             lot=LOT_ID)
    signature = sign_covers(demo_private_key(key_label), covers, SIGNED_AT)
    bundle = Bundle(
        manifest=BundleManifest(batch_id=BATCH_ID, lot_id=LOT_ID, record_count=len(linked),
                                key_fingerprint=signature.fingerprint, images_included=False),
        records=linked,
        signature=signature,
        rules=RULE_SET,
        report_manifest=manifest,
        review=None,
        rescan_config={
            "seeded": True,
            "model_version": MODEL_VERSION,
            "threshold_pass": T_PASS,
            "threshold_unsure": T_UNSURE,
            "p0": RESCAN_P0,
            "alpha": RESCAN_ALPHA,
            "shipped_scores": manifest["shipped_scores"],
        },
    )
    return bundle.model_dump(mode="json")


def build_all() -> dict[str, dict[str, Any]]:
    rng = random.Random(SEED)
    original = make_bundle(build_records(rng), OWNER_KEY_LABEL)
    root = original["signature"]["covers"]["root"]

    # Naive edit: flip the first FAIL at or after index 40 to PASS. Signature left untouched.
    idx = next(i for i, r in enumerate(original["records"])
               if i >= 40 and r["final_verdict"] == "fail")
    tampered = copy.deepcopy(original)
    tampered["records"][idx]["final_verdict"] = "pass"

    # Same edit, then rebuild the chain and manifest and re-sign with another key.
    edited = copy.deepcopy(original["records"])
    edited[idx]["final_verdict"] = "pass"
    resigned = make_bundle(edited, ATTACKER_KEY_LABEL)

    expected = {
        "seeded": True,
        "buyer_held_root": root,
        "owner_fingerprint": original["signature"]["fingerprint"],
        "bundle.json": {"expect": "all checks pass", "root": root},
        "bundle_tampered.json": {
            "expect": "chain check fails at the edited record",
            "failed_check": "chain",
            "failed_index": idx,
            "serial_id": original["records"][idx]["serial_id"],
            "edit": "final_verdict fail -> pass",
        },
        "bundle_resigned.json": {
            "expect": "hashes, chain and signature pass, but root and key fingerprint differ "
                      "from the buyer-held copy",
            "root": resigned["signature"]["covers"]["root"],
            "fingerprint": resigned["signature"]["fingerprint"],
        },
    }
    return {"bundle.json": original, "bundle_tampered.json": tampered,
            "bundle_resigned.json": resigned, "expected.json": expected}


def write_json(path: Path, obj: Any) -> None:
    text = json.dumps(obj, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")


SEED_UNIT = "U-01"
SEED_RULE_SET_ID = f"RS-{PRODUCT_ID}-{RULE_SET.version}"
SEED_ROI_JSON = '{"h":920,"ref_height":1080,"ref_width":1920,"w":1680,"x":120,"y":80}'
# DEMO CREDENTIALS for the seeded unit only. Never reuse them for a real unit.
DEMO_OWNER_NAME = "owner"
DEMO_OWNER_PASSWORD = "demo-owner-pass"
DEMO_OPERATOR_PIN = "1234"


def load_into_db(bundle: dict[str, Any]) -> None:
    """Insert the seeded batch and its records into the app database (idempotent).

    Records are stored exactly as hashed, as a signed batch. The batch is marked seeded.
    """
    from sqlalchemy import delete

    from backend.app.db.base import init_db
    from backend.app.db.models_core import (
        Amendment,
        Batch,
        BuyerLink,
        OutboxMessage,
        Product,
        RuleSetRow,
        Scan,
        SignatureRow,
        SigningKey,
        Unit,
    )
    from backend.app.db.seed import get_or_create_user
    from backend.app.db.session import WriteSession, engine
    from backend.app.services.trust.canonical import canonical
    from backend.app.services.trust.signing import key_path, store_key

    init_db(engine)
    sig = bundle["signature"]
    m = bundle["report_manifest"]
    rules_json = canonical(RULE_SET.model_dump(mode="json")).decode("utf-8")
    if not key_path(SEED_UNIT).exists():  # the demo key, so new U-01 batches share the fingerprint
        store_key(SEED_UNIT, demo_private_key(OWNER_KEY_LABEL), DEMO_OWNER_PASSWORD)
    with WriteSession.begin() as s:
        for model in (BuyerLink, Amendment, OutboxMessage, SignatureRow):
            s.execute(delete(model).where(model.batch_id == BATCH_ID))
        s.execute(delete(Scan).where(Scan.batch_id == BATCH_ID))
        s.execute(delete(Batch).where(Batch.batch_id == BATCH_ID))
        s.execute(delete(RuleSetRow).where(RuleSetRow.rule_set_id == SEED_RULE_SET_ID))
        unit = s.get(Unit, SEED_UNIT)
        if unit is None:
            s.add(Unit(unit_id=SEED_UNIT, name="Seeded demo unit",
                       owner_key_fingerprint=sig["fingerprint"], created_at=ts(START)))
            s.flush()
        if s.get(Product, PRODUCT_ID) is None:
            s.add(Product(product_id=PRODUCT_ID, unit_id=SEED_UNIT,
                          name="Printed carton (seeded demo)", roi_json=SEED_ROI_JSON,
                          roi_locked=True, glare_baseline_pct="0.800000",
                          detection_limit_pct="1.000000", created_at=ts(START)))
            s.flush()
        s.add(RuleSetRow(rule_set_id=SEED_RULE_SET_ID, unit_id=SEED_UNIT, product_id=PRODUCT_ID,
                         version=RULE_SET.version, status="active", rule_set_json=rules_json,
                         sha256=m["rules_sha256"],
                         confirmed_json=json.dumps(sorted(r.defect_type for r in RULE_SET.rules)),
                         created_at=ts(START), activated_at=ts(START)))
        s.flush()
        # Demo logins. Operator user ids match the operator_id values in the records.
        owner = get_or_create_user(s, SEED_UNIT, "owner", DEMO_OWNER_NAME, DEMO_OWNER_PASSWORD)
        for op in PLANS:
            get_or_create_user(s, SEED_UNIT, "operator", op, DEMO_OPERATOR_PIN, user_id=op)
        if s.get(SigningKey, SEED_UNIT) is None:
            s.add(SigningKey(unit_id=SEED_UNIT, owner_user_id=owner.user_id,
                             public_key=sig["public_key"], fingerprint=sig["fingerprint"],
                             created_at=ts(START)))
        s.add(Batch(
            batch_id=BATCH_ID, unit_id=SEED_UNIT, product_id=PRODUCT_ID, lot_id=LOT_ID,
            size=BATCH_SIZE, status="signed", chain_tip=sig["covers"]["root"],
            record_count=len(bundle["records"]), model_version=MODEL_VERSION,
            threshold_pass=T_PASS, threshold_unsure=T_UNSURE, threshold_status="provisional",
            rule_set_id=SEED_RULE_SET_ID, rule_set_version=RULE_SET.version,
            rules_sha256=m["rules_sha256"], roi_json=SEED_ROI_JSON,
            buyer_limits_json=canonical(BUYER_LIMITS).decode("utf-8"), seeded=True,
            created_at=ts(START), completed_at=SIGNED_AT, signed_at=SIGNED_AT,
        ))
        s.flush()
        s.add(SignatureRow(batch_id=BATCH_ID, unit_id=SEED_UNIT, public_key=sig["public_key"],
                           fingerprint=sig["fingerprint"], value=sig["value"],
                           covers_json=canonical(sig["covers"]).decode("utf-8"),
                           manifest_json=canonical(m).decode("utf-8"), signed_by=owner.user_id,
                           signed_at=sig["signed_at"]))
        for seq, r in enumerate(bundle["records"]):
            text = canonical(r)
            draft = {k: v for k, v in r.items() if k not in ("timestamp", "prev_record_hash")}
            s.add(Scan(
                unit_id=SEED_UNIT, batch_id=BATCH_ID, seq=seq, record_hash=sha256_hex(text),
                prev_record_hash=r["prev_record_hash"], record_json=text.decode("utf-8"),
                idem_key=f"seed-{r['serial_id']}", draft_sha256=canonical_sha256(draft),
                serial_id=r["serial_id"], operator_id=r["operator_id"],
                timestamp=r["timestamp"], ai_verdict=r["ai_verdict"],
                final_verdict=r["final_verdict"],
            ))


def main(out_dir: Path = DEFAULT_OUT, load_db: bool = False) -> dict[str, dict[str, Any]]:
    files = build_all()
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, obj in files.items():
        write_json(out_dir / name, obj)
    if load_db:
        load_into_db(files["bundle.json"])
    return files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="output directory")
    parser.add_argument("--no-db", action="store_true",
                        help="only write the bundle files, do not load batch B-014 into the database")
    args = parser.parse_args()
    files = main(args.out, load_db=not args.no_db)

    b = files["bundle.json"]
    m = b["report_manifest"]
    check = verify(b["records"])
    print(f"SEEDED demo batch {BATCH_ID} -> {args.out}")
    print(f"  records {len(b['records'])}  pass {m['pass']}  fail {m['fail']}  "
          f"defect rate {m['defect_rate']}  dispatch {m['dispatch']['decision']}")
    print(f"  chain {'ok' if check.ok else 'BROKEN'}  root {b['signature']['covers']['root']}")
    print(f"  owner key fingerprint {b['signature']['fingerprint']}")
    print(f"  tampered: expect failure at record "
          f"{files['expected.json']['bundle_tampered.json']['failed_index']}")
    if not args.no_db:
        from backend.app.config import get_settings
        print(f"  loaded into {get_settings().DATABASE_URL} (unit {SEED_UNIT}, status signed, seeded)")
        print(f"  DEMO logins (unit {SEED_UNIT}): owner {DEMO_OWNER_NAME!r} / {DEMO_OWNER_PASSWORD!r}, "
              f"operators {', '.join(PLANS)} / PIN {DEMO_OPERATOR_PIN}")
