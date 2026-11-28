"""Contract schemas: shapes, the no-float rule, and strictness."""

from __future__ import annotations

import importlib
import pkgutil
from decimal import Decimal

import pytest
from pydantic import ValidationError

import backend.app.schemas as schemas_pkg
from backend.app.schemas.bundle import SignatureCovers
from backend.app.schemas.common import fmt6
from backend.app.schemas.rule_set import Rule, RuleSet
from backend.app.schemas.scan_record import ScanRecord, ScanRecordDraft
from backend.app.schemas.scan_response import ScanResponse, ThresholdInfo
from tests.fixtures import draft, sha


def test_every_schema_module_imports():
    names = [m.name for m in pkgutil.iter_modules(schemas_pkg.__path__)]
    assert {"common", "scan_record", "scan_request", "scan_response", "rule_set", "bundle",
            "detection"} <= set(names)
    for name in names:
        importlib.import_module(f"{schemas_pkg.__name__}.{name}")


def test_example_draft_is_valid():
    ScanRecordDraft.model_validate(draft())


@pytest.mark.parametrize("bad", [0.3125, 0.3, "0.3125", "0.31250000", "-0.312500", "1e-3", "NaN"])
def test_scores_must_be_six_decimal_strings(bad):
    with pytest.raises(ValidationError):
        ScanRecordDraft.model_validate(draft(detector_score=bad))


def test_extra_fields_are_rejected():
    with pytest.raises(ValidationError):
        ScanRecordDraft.model_validate(draft(sneaky="x"))


def test_strict_bool_rejects_strings():
    with pytest.raises(ValidationError):
        ScanRecordDraft.model_validate(draft(lot_card_match="true"))


def test_unreadable_lot_card_is_null_not_false():
    assert ScanRecordDraft.model_validate(draft(lot_card_match=None)).lot_card_match is None


def test_draft_cannot_carry_timestamp_or_link():
    with pytest.raises(ValidationError):
        ScanRecordDraft.model_validate(draft(timestamp="2026-11-26T09:14:03.120Z"))


@pytest.mark.parametrize("ts", ["2026-11-26T09:14:03Z", "2026-11-26T09:14:03.120+05:30",
                                "2026-11-26 09:14:03.120Z"])
def test_timestamp_format_is_strict(ts):
    with pytest.raises(ValidationError):
        ScanRecord.model_validate(draft(timestamp=ts, prev_record_hash="0" * 64))


def test_dump_keeps_nulls_for_hashing():
    dumped = ScanRecordDraft.model_validate(draft()).model_dump(mode="json")
    assert "defect_type" in dumped and dumped["defect_type"] is None


def test_fmt6():
    assert fmt6(Decimal("0.3125")) == "0.312500"
    assert fmt6(1) == "1.000000"
    assert fmt6("2.0000005") == "2.000000"  # banker's rounding, deterministic
    with pytest.raises(TypeError):
        fmt6(0.3125)


def test_rule_refuses_float_area_and_negative_count():
    with pytest.raises(ValidationError):
        Rule(defect_type="stain", action="reject", max_area_pct=2.0, max_count=None,
             source="buyer")
    with pytest.raises(ValidationError):
        Rule(defect_type="stain", action="reject", max_area_pct=None, max_count=-1,
             source="buyer")


def test_rule_set_has_one_rule_per_type():
    r = Rule(defect_type="stain", action="reject", max_area_pct="2.000000", max_count=None,
             source="buyer")
    with pytest.raises(ValidationError):
        RuleSet(version="v1", provenance="buyer", source_sha256=sha("x"), rules=[r, r])


def test_threshold_info_serialises_as_pass():
    t = ThresholdInfo(pass_="0.410000", unsure="0.550000", status="provisional")
    assert t.model_dump(by_alias=True) == {"pass": "0.410000", "unsure": "0.550000",
                                           "status": "provisional"}
    assert ThresholdInfo.model_validate({"pass": "0.410000", "unsure": "0.550000",
                                         "status": "provisional"}).pass_ == "0.410000"


def test_rejected_frame_response_has_no_serial():
    ScanResponse(serial_id=None, verdict="rejected_frame", score=None, threshold=None,
                 heatmap_url=None, messages=["Hold still"], next="none")


def test_signature_covers_needs_real_hashes():
    with pytest.raises(ValidationError):
        SignatureCovers(root="abc", rules=sha("r"), manifest=sha("m"), lot="L1")
