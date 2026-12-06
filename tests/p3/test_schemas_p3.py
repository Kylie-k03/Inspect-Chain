"""P3 contract schemas: report_manifest, batch_stats, rescan_result, batch_review.

Number rules: counts are ints, scores / rates / percentages are six-decimal strings, floats are
refused everywhere. Manifest field names must match the seeded manifest and the verifier.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.app.schemas.batch_review import BatchReview
from backend.app.schemas.batch_stats import BatchStats
from backend.app.schemas.report_manifest import ReportManifest, manifest_dict
from backend.app.schemas.rescan_result import RescanResult
from backend.app.services.trust.bundle_verify import COUNT_FIELDS, recompute_counts
from backend.app.services.trust.canonical import canonical

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = ROOT / "verifier" / "sample_bundle" / "bundle.json"  # kept fresh by tests/p2/test_seed_demo.py
H = "a" * 64


@pytest.fixture(scope="module")
def bundle() -> dict:
    return json.loads(SAMPLE.read_text(encoding="utf-8"))


@pytest.fixture
def seeded_manifest(bundle) -> dict:
    return json.loads(json.dumps(bundle["report_manifest"]))  # deep copy


def _minimal(**extra) -> dict:
    return {"batch_id": "B-001", "generator": "test", "flags": [], **extra}


def _walk_floats(o, path="") -> list[str]:
    if isinstance(o, float):
        return [path]
    if isinstance(o, dict):
        return [p for k, v in o.items() for p in _walk_floats(v, f"{path}.{k}")]
    if isinstance(o, list):
        return [p for i, v in enumerate(o) for p in _walk_floats(v, f"{path}[{i}]")]
    return []


# ---- report manifest: field names ----------------------------------------------------------

def test_seeded_manifest_validates_and_round_trips_exactly(seeded_manifest):
    """Every field name and shape of demo_manifest() is accepted, and nothing is renamed."""
    m = ReportManifest.model_validate(seeded_manifest)
    assert manifest_dict(m) == seeded_manifest


def test_every_verifier_count_field_is_a_manifest_field():
    wire_names = {f.alias or name for name, f in ReportManifest.model_fields.items()}
    assert set(COUNT_FIELDS) <= wire_names


def test_count_fields_have_the_types_the_verifier_compares(bundle, seeded_manifest):
    """The verifier compares with ==: ints must stay ints and defect_rate a six-decimal string."""
    recount = recompute_counts(bundle["records"])
    d = manifest_dict(ReportManifest.model_validate(seeded_manifest))
    for f in COUNT_FIELDS:
        assert type(d[f]) is type(recount[f]), f
        assert d[f] == recount[f], f


def test_unset_fields_are_left_out_not_written_as_null():
    """The verifier compares every count field that is PRESENT: an absent field must stay absent."""
    d = manifest_dict(ReportManifest.model_validate(_minimal()))
    assert d == {"batch_id": "B-001", "generator": "test", "flags": []}
    assert not set(COUNT_FIELDS) & set(d)


def test_pass_uses_its_wire_name():
    d = manifest_dict(ReportManifest.model_validate(_minimal(**{"pass": 3})))
    assert d["pass"] == 3 and "pass_" not in d


# ---- report manifest: number rules ---------------------------------------------------------

@pytest.mark.parametrize("field, value", [
    ("scanned", 100.0), ("pass", 90.0), ("fail", 10.0), ("unsure_resolved", 2.0),
    ("defect_rate", 0.1), ("coverage", 1.0), ("threshold_pass", 0.41),
])
def test_floats_are_refused(field, value):
    with pytest.raises(ValidationError):
        ReportManifest.model_validate(_minimal(**{field: value}))


@pytest.mark.parametrize("field", ["scanned", "pass", "fail", "unsure_resolved", "batch_size"])
def test_counts_must_be_ints_not_strings_or_bools(field):
    for bad in ("100", True, -1):
        with pytest.raises(ValidationError):
            ReportManifest.model_validate(_minimal(**{field: bad}))


@pytest.mark.parametrize("bad", ["0.1", "0.10000", "0.1000000", "1e-1", "-0.100000", 0])
def test_rates_must_be_six_decimal_strings(bad):
    with pytest.raises(ValidationError):
        ReportManifest.model_validate(_minimal(defect_rate=bad))


def test_floats_inside_nested_blocks_are_refused():
    for extra in ({"shipped_scores": {"count": 1, "median": 0.3, "p95": "0.300000"}},
                  {"defect_mix": {"stain": 2.0}},
                  {"flags": [{"code": "RULE_FLAG", "count": 1.0}]},
                  {"buyer_limits": {"max_defect_rate": 0.05, "min_coverage": "1.000000"}}):
        with pytest.raises(ValidationError):
            ReportManifest.model_validate(_minimal(**extra))


def test_dump_has_no_floats_and_is_canonical_hashable(seeded_manifest):
    d = manifest_dict(ReportManifest.model_validate(seeded_manifest))
    assert _walk_floats(d) == []
    assert canonical(d)  # raises CanonicalError on floats or other unhashable values


# ---- report manifest: required parts and flags ---------------------------------------------

@pytest.mark.parametrize("missing", ["batch_id", "generator", "flags"])
def test_identity_and_flags_are_required(missing):
    data = _minimal()
    del data[missing]
    with pytest.raises(ValidationError):
        ReportManifest.model_validate(data)


@pytest.mark.parametrize("flag", [
    {"code": "DUPLICATE_IMAGE"},                          # count missing
    {"code": "duplicate_image", "count": 1},              # not an upper-case code
    {"code": "DUPLICATE_IMAGE", "count": "1"},            # count as text
    {"code": "DUPLICATE_IMAGE", "count": -1},
    {"code": "DUPLICATE_IMAGE", "count": 1, "extra": 1},  # unknown key
    "DUPLICATE_IMAGE: 1",                                 # not an object
])
def test_flag_shape_is_code_and_count(flag):
    with pytest.raises(ValidationError):
        ReportManifest.model_validate(_minimal(flags=[flag]))


def test_unknown_manifest_fields_are_refused():
    with pytest.raises(ValidationError):
        ReportManifest.model_validate(_minimal(scaned=100))  # a typo must not slip into a signed manifest


def test_shipped_scores_is_optional_until_c012_is_decided(seeded_manifest):
    seeded_manifest.pop("shipped_scores")
    assert "shipped_scores" not in manifest_dict(ReportManifest.model_validate(seeded_manifest))
    empty = {"count": 0, "median": None, "p95": None}  # no final-PASS items
    d = manifest_dict(ReportManifest.model_validate(_minimal(shipped_scores=empty)))
    assert d["shipped_scores"] == empty


# ---- batch_stats ---------------------------------------------------------------------------

def _stats(**over) -> dict:
    base = {"batch_id": "B-014", "lot_id": "LOT-1", "product_id": "P01", "bundle_sha256": H,
            "root": H, "key_fingerprint": "3F9A12C08B7D44E1", "signed_at": "2026-11-26T17:30:00.000Z",
            "scanned": 100, "pass": 90, "fail": 10, "unsure_resolved": 7, "defect_rate": "0.100000",
            "defect_mix": {"stain": 5}, "model_version": "pm-3", "rule_set_version": "v3",
            "rules_sha256": H, "seeded": True}
    base.update(over)
    return base


def test_batch_stats_accepts_a_valid_row():
    s = BatchStats.model_validate(_stats())
    assert s.model_dump(mode="json", by_alias=True)["pass"] == 90


def test_batch_stats_requires_the_seeded_flag():
    data = _stats()
    del data["seeded"]
    with pytest.raises(ValidationError):
        BatchStats.model_validate(data)


@pytest.mark.parametrize("over", [{"defect_rate": 0.1}, {"scanned": 100.0}, {"fail": "10"},
                                  {"defect_rate": "0.1"}, {"seeded": "yes"}, {"defect_mix": {"stain": 5.0}}])
def test_batch_stats_number_rules(over):
    with pytest.raises(ValidationError):
        BatchStats.model_validate(_stats(**over))


# ---- rescan_result -------------------------------------------------------------------------

def _rescan(**over) -> dict:
    base = {"batch_id": "B-014", "outcome": "consistent", "reason": None, "items_scanned": 8,
            "items_excluded": 1, "fail_count": 0, "shifted_count": None, "p_fail": "1.000000",
            "p_shift": None, "alpha": "0.050000", "p0": "0.030000", "shipped_p95": "0.390000",
            "model_version": "pm-3", "bundle_model_version": "pm-3", "condition_warnings": []}
    base.update(over)
    return base


def test_rescan_result_always_says_small_sample_check():
    assert RescanResult.model_validate(_rescan()).label == "small-sample check"
    with pytest.raises(ValidationError):
        RescanResult.model_validate(_rescan(label="proof"))


def test_inconclusive_needs_a_reason_and_only_inconclusive_has_one():
    ok = RescanResult.model_validate(_rescan(outcome="inconclusive", reason="too_few_items",
                                             p_fail=None))
    assert ok.reason == "too_few_items"
    with pytest.raises(ValidationError):
        RescanResult.model_validate(_rescan(outcome="inconclusive", reason=None))
    with pytest.raises(ValidationError):
        RescanResult.model_validate(_rescan(outcome="consistent", reason="model_mismatch"))


@pytest.mark.parametrize("over", [{"p_fail": 1.0}, {"p_fail": "1"}, {"alpha": 0.05},
                                  {"items_scanned": 8.0}, {"fail_count": 9},
                                  {"shifted_count": 9}, {"outcome": "proven"}])
def test_rescan_number_and_value_rules(over):
    with pytest.raises(ValidationError):
        RescanResult.model_validate(_rescan(**over))


# ---- batch_review --------------------------------------------------------------------------

def _review(**over) -> dict:
    base = {"batch_id": "B-014", "source": "template", "summary": "s",
            "findings": [{"code": "HIGH_OVERRIDE_RATE", "detail": "d", "tool": "override_stats"}],
            "agent_recommendation": None, "dispatch_decision": "hold", "recommendation": "hold"}
    base.update(over)
    return base


def test_batch_review_accepts_a_valid_review():
    assert BatchReview.model_validate(_review()).recommendation == "hold"


def test_dispatch_decision_wins_over_the_agent():
    """The agent may suggest Ready while dispatch says Hold: both are kept, Hold is shown."""
    r = BatchReview.model_validate(_review(source="lyzr", agent_recommendation="ready"))
    assert (r.agent_recommendation, r.recommendation) == ("ready", "hold")
    with pytest.raises(ValidationError):
        BatchReview.model_validate(_review(recommendation="ready"))


@pytest.mark.parametrize("over", [{"source": "gemini"}, {"recommendation": "ship"},
                                  {"findings": [{"code": "x", "detail": "d", "tool": None}]},
                                  {"verdict": "pass"}])
def test_batch_review_value_rules(over):
    with pytest.raises(ValidationError):
        BatchReview.model_validate(_review(**over))
