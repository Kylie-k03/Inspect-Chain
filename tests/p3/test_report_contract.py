"""Report contract (Section 3.3, R-12, R-14): the SAME tests for the stub and the real code.

Calls go through the package (`services.report`) with USE_STUBS_REPORT flipped, so the switch is
tested too. The real run is skipped until services/report/impl.py exists. It then runs on the
seeded batch B-014, loaded into the test database by scripts/seed_demo.py.
"""

from __future__ import annotations

import importlib
import importlib.util
import re
from pathlib import Path

import pytest

from backend.app.config import get_settings
from backend.app.core.switch import module_name
from backend.app.schemas.report_manifest import ReportManifest, manifest_dict
from backend.app.services import report
from backend.app.services.trust.append import records_for_batch
from backend.app.services.trust.bundle_verify import COUNT_FIELDS, recompute_counts
from backend.app.services.trust.canonical import canonical, canonical_sha256

ROOT = Path(__file__).resolve().parents[2]
SEEDED_BATCH = "B-014"
SIX = re.compile(r"^\d+\.\d{6}$")
RATE_FIELDS = ("coverage", "defect_rate", "threshold_pass", "threshold_unsure")
INT_FIELDS = ("batch_size", "scanned", "pass", "fail", "unsure_resolved", "overrides")


def _require(area: str, use_stub: bool) -> None:
    name = module_name(area, use_stub)
    try:
        importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name == name:
            pytest.skip(f"{name} has not shipped yet")
        raise


def _load_seeded_batch(tmp_path: Path) -> None:
    spec = importlib.util.spec_from_file_location("seed_demo_p3", ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.main(out_dir=tmp_path, load_db=True)  # test database only (tests/conftest.py)


@pytest.fixture(params=["stub", "real"])
def impl(request, monkeypatch, tmp_path) -> str:
    use_stub = request.param == "stub"
    _require("report", use_stub)
    monkeypatch.setattr(get_settings(), "USE_STUBS_REPORT", use_stub)
    if not use_stub:
        _load_seeded_batch(tmp_path)
    return request.param


def _floats(o) -> list:
    if isinstance(o, float):
        return [o]
    if isinstance(o, dict):
        return [f for v in o.values() for f in _floats(v)]
    if isinstance(o, list):
        return [f for v in o for f in _floats(v)]
    return []


def test_manifest_is_a_json_object_for_the_requested_batch(impl):
    m = report.manifest(SEEDED_BATCH)
    assert isinstance(m, dict) and m["batch_id"] == SEEDED_BATCH


def test_manifest_has_a_flags_list_of_code_and_count(impl):
    flags = report.manifest(SEEDED_BATCH)["flags"]
    assert isinstance(flags, list)
    for f in flags:
        assert set(f) == {"code", "count"}
        assert isinstance(f["code"], str) and re.fullmatch(r"[A-Z][A-Z0-9_]*", f["code"])
        assert type(f["count"]) is int and f["count"] >= 0


def test_manifest_has_no_floats_anywhere(impl):
    m = report.manifest(SEEDED_BATCH)
    assert _floats(m) == []
    canonical(m)  # P2 hashes it: must not raise


def test_rates_are_six_decimal_strings_and_counts_are_ints(impl):
    m = report.manifest(SEEDED_BATCH)
    for f in RATE_FIELDS:
        if f in m:
            assert isinstance(m[f], str) and SIX.match(m[f]), f
    for f in INT_FIELDS:
        if f in m:
            assert type(m[f]) is int, f


def test_manifest_matches_the_schema_exactly(impl):
    m = report.manifest(SEEDED_BATCH)
    assert manifest_dict(ReportManifest.model_validate(m)) == m  # no unknown, renamed or null-filled fields


def test_manifest_is_deterministic(impl):
    assert canonical_sha256(report.manifest(SEEDED_BATCH)) == canonical_sha256(report.manifest(SEEDED_BATCH))


def test_count_fields_present_agree_with_the_verifier(impl):
    """The verifier recounts these from the records (C-043): a mismatch fails the buyer's check."""
    m = report.manifest(SEEDED_BATCH)
    present = [f for f in COUNT_FIELDS if f in m]
    if impl == "stub":
        assert present == []  # the stub claims no numbers
        return
    recount = recompute_counts(records_for_batch(SEEDED_BATCH))
    for f in present:
        assert m[f] == recount[f], f


def test_build_returns_an_existing_file(impl):
    path = report.build(SEEDED_BATCH)
    assert isinstance(path, Path) and path.exists() and path.stat().st_size > 0
