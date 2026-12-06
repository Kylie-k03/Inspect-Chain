"""services/report/manifest_builder.py (P3 Task 1): the real report manifest.

Covers the Task 1 "Cases that break": UNSURE counted twice, division by zero, dashboard and
report disagreeing, unstable ordering, floats in the manifest. Plus the constraints from R-12:
read-only (two SELECTs), batch_id and flags present, equal to the seeded manifest for B-014.
"""

from __future__ import annotations

import importlib.util
import json
import random
from pathlib import Path

import pytest
from sqlalchemy import event, update

from backend.app.core.errors import DomainError
from backend.app.core.rbac import Principal, Role
from backend.app.db.models_core import Batch
from backend.app.db.session import WriteSession, engine, write_engine
from backend.app.schemas.report_manifest import ReportManifest
from backend.app.services.report import manifest_builder as rm
from backend.app.services.rules import dispatch
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record, records_for_batch
from backend.app.services.trust.bundle import shipped_score_summary
from backend.app.services.trust.bundle_verify import COUNT_FIELDS, recompute_counts
from backend.app.services.trust.canonical import canonical, canonical_sha256
from tests.fixtures import draft, sha

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "verifier" / "sample_bundle" / "bundle.json"  # kept fresh by tests/p2/test_seed_demo.py
UNIT = "U-RM"


@pytest.fixture(scope="module")
def b014(tmp_path_factory) -> str:
    """Seeded batch B-014 loaded into the test database by P2's seed script."""
    spec = importlib.util.spec_from_file_location("seed_demo_rm", ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(out_dir=tmp_path_factory.mktemp("seed"), load_db=True)
    return "B-014"


def _sample_manifest() -> dict:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))["report_manifest"]


def _batch(bid: str, records: list[dict], status: str = "complete", size: int = 10,
           limits: str | None = '{"max_defect_rate":"0.200000","min_coverage":"0.100000"}') -> str:
    """A small batch in unit U-RM with the given records appended through the real chain."""
    testing.make_open_batch(bid, unit_id=UNIT, product_id="P-RM", size=size)
    for i, r in enumerate(records):
        append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-{i:04d}",
                                 image_sha256_full=sha(f"{bid}-{i}"), model_version="pm-test",
                                 **r), f"idem-{bid}-{i}")
    with WriteSession.begin() as s:
        s.execute(update(Batch).where(Batch.batch_id == bid).values(status=status, buyer_limits_json=limits))
    return bid


PASS = {}
FAIL = {"ai_verdict": "fail", "final_verdict": "fail", "defect_type": "stain",
        "severity_pct": "3.000000", "rule_id": "R-stain-v1", "rule_result": "reject"}


# ---- the seeded batch -----------------------------------------------------------------------

def test_b014_equals_the_seeded_manifest_except_generator(b014):
    """Every field, value and type matches demo_manifest() (decision 1: generator excepted)."""
    mine, seeded = rm.manifest(b014), _sample_manifest()
    assert mine.pop("generator") == rm.GENERATOR and seeded.pop("generator") == "scripts/seed_demo.py"
    assert canonical(mine) == canonical(seeded)


def test_b014_count_fields_match_the_verifier_recount(b014):
    m, recount = rm.manifest(b014), recompute_counts(records_for_batch(b014))
    assert {f: m[f] for f in COUNT_FIELDS} == recount


def test_manifest_has_batch_id_and_a_flags_list(b014):
    m = rm.manifest(b014)
    assert m["batch_id"] == b014
    assert m["flags"] and all(set(f) == {"code", "count"} and type(f["count"]) is int for f in m["flags"])


def test_shipped_scores_come_from_p2s_summary(b014):
    assert rm.manifest(b014)["shipped_scores"] == shipped_score_summary(records_for_batch(b014))


def test_rescan_parameters_are_fixed_at_signing_from_the_settings(b014, monkeypatch):
    """R-31: p0 and alpha are signed with the manifest, so later setting changes cannot move them."""
    from backend.app.config import get_settings

    assert rm.manifest(b014)["rescan"] == {"p0": "0.030000", "alpha": "0.050000"}
    monkeypatch.setattr(get_settings(), "RESCAN_ALPHA", "0.010000")
    assert rm.manifest(b014)["rescan"]["alpha"] == "0.010000"  # a batch signed now gets the new value


def test_two_runs_give_the_same_hash(b014):
    assert canonical_sha256(rm.manifest(b014)) == canonical_sha256(rm.manifest(b014))


def test_record_order_does_not_change_the_manifest(b014, monkeypatch):
    expected = canonical(rm.manifest(b014))
    real = records_for_batch

    def shuffled(batch_id, session=None):
        recs = real(batch_id, session)
        random.Random(7).shuffle(recs)
        return recs

    monkeypatch.setattr(rm, "records_for_batch", shuffled)
    assert canonical(rm.manifest(b014)) == expected


def test_no_floats_and_valid_schema(b014):
    m = rm.manifest(b014)
    canonical(m)  # raises on floats
    ReportManifest.model_validate(m)


def test_only_two_selects_and_no_writes(b014):
    """It runs inside P2's write-locked signing transaction: read the batch and the records only."""
    statements: list[str] = []

    def log(conn, cursor, statement, *args):
        statements.append(statement.strip().split()[0].upper())

    for eng in (engine, write_engine):
        event.listen(eng, "before_cursor_execute", log)
    try:
        rm.manifest(b014)
    finally:
        for eng in (engine, write_engine):
            event.remove(eng, "before_cursor_execute", log)
    assert statements == ["SELECT", "SELECT"]


# ---- report and dashboard / dispatch cannot disagree -------------------------------------

def test_dispatch_block_equals_p2s_dispatch_for_batch(b014):
    owner = Principal(role=Role.OWNER, unit_id="U-01", user_id="seed-owner")
    out = dispatch.for_batch(owner, b014)
    m = rm.manifest(b014)
    assert m["dispatch"] == {"decision": out.decision, "reasons": out.reasons}
    f = out.figures
    assert (m["scanned"], m["pass"], m["fail"], m["coverage"], m["defect_rate"]) == \
        (f.scanned, f.final_pass, f.final_fail, f.coverage, f.defect_rate)


def test_no_buyer_limits_gives_the_same_hold_as_p2():
    bid = _batch("B-RM-NOLIM", [PASS, PASS], limits=None)
    out = dispatch.for_batch(Principal(role=Role.OWNER, unit_id=UNIT, user_id="o"), bid)
    m = rm.manifest(bid)
    assert m["dispatch"] == {"decision": out.decision, "reasons": out.reasons} \
        == {"decision": "hold", "reasons": [rm.NO_LIMITS_REASON]}
    assert "buyer_limits" not in m


# ---- Task 1 cases that break --------------------------------------------------------------

def test_unsure_items_are_counted_once_by_final_verdict():
    """An UNSURE item resolved to fail is one FAIL, not an UNSURE plus a FAIL; one resolved to
    pass is one PASS. An UNSURE record without an override still counts (C-043)."""
    unsure_fail = {"ai_verdict": "unsure", "final_verdict": "fail", "defect_type": "stain",
                   "human_override": {"operator_id": "op1", "decision": "fail", "reason": "seen"}}
    unsure_pass_no_override = {"ai_verdict": "unsure", "final_verdict": "pass"}
    bid = _batch("B-RM-UNSURE", [PASS, unsure_fail, unsure_pass_no_override])
    m = rm.manifest(bid)
    assert (m["scanned"], m["pass"], m["fail"], m["unsure_resolved"]) == (3, 2, 1, 2)
    assert m["pass"] + m["fail"] == m["scanned"]
    assert {f: m[f] for f in COUNT_FIELDS} == recompute_counts(records_for_batch(bid))


def test_overrides_count_ai_calls_changed_by_a_person():
    overridden = {"ai_verdict": "fail", "final_verdict": "pass",
                  "human_override": {"operator_id": "op3", "decision": "pass", "reason": "ok"}}
    m = rm.manifest(_batch("B-RM-OVR", [PASS, overridden, FAIL]))
    assert m["overrides"] == 1


def test_empty_batch_raises_empty_batch():
    with pytest.raises(DomainError) as e:
        rm.manifest(_batch("B-RM-EMPTY", []))
    assert e.value.code.value == "EMPTY_BATCH"


def test_zero_batch_size_raises_empty_batch():
    bid = _batch("B-RM-SIZE0", [PASS])
    with WriteSession.begin() as s:
        s.execute(update(Batch).where(Batch.batch_id == bid).values(size=0))
    with pytest.raises(DomainError) as e:
        rm.manifest(bid)
    assert e.value.code.value == "EMPTY_BATCH"


def test_rates_are_six_decimal_fractions_by_banker_rounding():
    m = rm.manifest(_batch("B-RM-RATE", [PASS, PASS, FAIL], size=7))
    assert (m["defect_rate"], m["coverage"]) == ("0.333333", "0.428571")


def test_floats_cannot_reach_the_manifest():
    with pytest.raises(Exception):
        ReportManifest.model_validate({"batch_id": "B", "generator": "g", "flags": [],
                                       "defect_rate": 0.1})


# ---- other refusals -----------------------------------------------------------------------

def test_open_batch_raises_bad_transition():
    with pytest.raises(DomainError) as e:
        rm.manifest(_batch("B-RM-OPEN", [PASS], status="open"))
    assert e.value.code.value == "BAD_TRANSITION"


@pytest.mark.parametrize("status", ["complete", "signed", "amended"])
def test_completed_batches_are_accepted(status):
    assert rm.manifest(_batch(f"B-RM-ST-{status}", [PASS], status=status))["scanned"] == 1


def test_final_fail_without_defect_type_raises_bad_shape():
    bid = _batch("B-RM-UNTYPED", [PASS, {**FAIL, "defect_type": None}])
    with pytest.raises(DomainError) as e:
        rm.manifest(bid)
    assert e.value.code.value == "BAD_SHAPE"
    assert e.value.details == {"serial_ids": [f"{bid}-0001"]}


def test_unknown_batch_raises_not_found():
    with pytest.raises(DomainError) as e:
        rm.manifest("B-NOPE")
    assert e.value.code.value == "NOT_FOUND"


def test_report_manifest_stays_a_function_after_the_builder_is_imported():
    """A submodule named report/manifest.py would replace P2's report.manifest() function with
    a module object as soon as it was imported, and signing would crash."""
    from backend.app.services import report

    assert callable(report.manifest) and callable(report.build)
    assert not (Path(report.__file__).parent / "manifest.py").exists()
    assert not (Path(report.__file__).parent / "build.py").exists()


def test_seeded_flag_follows_the_batch():
    assert rm.manifest(_batch("B-RM-REAL", [PASS]))["seeded"] is False
