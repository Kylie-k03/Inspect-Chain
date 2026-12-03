"""services/report/stub.py, reached through the package with USE_STUBS_REPORT=true (R-3).

The stub manifest is signed by P2 (R-12), so it must be: reachable through the switch, read-only
(no database), deterministic, float-free, carry batch_id and a flags list, and claim no numbers
it did not compute. The last test signs a real batch with it and checks the exported bundle.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from sqlalchemy import event

from backend.app.config import get_settings
from backend.app.core.errors import DomainError
from backend.app.db.models_core import Batch, RuleSetRow
from backend.app.db.session import WriteSession, engine, write_engine
from backend.app.schemas.report_manifest import ReportManifest
from backend.app.services import report, vision
from backend.app.services.report import stub
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record
from backend.app.services.trust.bundle_verify import COUNT_FIELDS, verify_bundle
from backend.app.services.trust.canonical import canonical, canonical_sha256
from tests.fixtures import draft
from tests.p2.conftest import OWNER_PW, clock, world  # noqa: F401  (P2's fixtures, used read-only)

BANNED = ("verified", "certified", "immutable", "defect-free", "guaranteed", "fraud-proof")


@pytest.fixture(autouse=True)
def use_report_stub(monkeypatch):
    monkeypatch.setattr(get_settings(), "USE_STUBS_REPORT", True)


def _scalars(o) -> list:
    if isinstance(o, dict):
        return [x for v in o.values() for x in _scalars(v)]
    if isinstance(o, list):
        return [x for v in o for x in _scalars(v)]
    return [o]


# ---- the switch ----------------------------------------------------------------------------

def test_reachable_through_the_package():
    m = report.manifest("B-014")
    assert m["batch_id"] == "B-014" and "STUB" in m["generator"]


def test_the_flag_switches_between_stub_and_real(monkeypatch):
    from backend.app.core.switch import module_name

    assert module_name("report") == "backend.app.services.report.stub"
    monkeypatch.setattr(get_settings(), "USE_STUBS_REPORT", False)
    assert module_name("report") == "backend.app.services.report.impl"
    with pytest.raises(DomainError) as e:  # the real code reads the database: unknown batch
        report.manifest("B-NOT-THERE")
    assert e.value.code.value == "NOT_FOUND"


# ---- manifest ------------------------------------------------------------------------------

def test_manifest_has_batch_id_generator_and_empty_flags():
    assert report.manifest("B-001") == {"batch_id": "B-001", "generator": stub.GENERATOR, "flags": []}


def test_manifest_echoes_the_requested_batch():
    """P2 refuses a manifest whose batch_id differs from the batch being signed."""
    assert report.manifest("B-777")["batch_id"] == "B-777"


def test_manifest_claims_no_numbers():
    m = report.manifest("B-001")
    assert not set(COUNT_FIELDS) & set(m)
    assert not [v for v in _scalars(m) if isinstance(v, (int, float)) and not isinstance(v, bool)]


def test_manifest_has_no_floats_and_is_canonical_hashable():
    m = report.manifest("B-001")
    assert not [v for v in _scalars(m) if isinstance(v, float)]
    canonical(m)


def test_manifest_matches_the_p3_schema():
    ReportManifest.model_validate(report.manifest("B-001"))


def test_manifest_is_deterministic():
    assert canonical_sha256(report.manifest("B-001")) == canonical_sha256(report.manifest("B-001"))


def test_manifest_returns_a_fresh_object_each_call():
    """The caller stores and hashes it; changing one result must not change the next."""
    first = report.manifest("B-001")
    first["flags"].append({"code": "X", "count": 1})
    assert report.manifest("B-001")["flags"] == []


def test_manifest_does_not_touch_the_database():
    """It runs inside P2's write-locked signing transaction: no queries at all."""
    queries: list[str] = []

    def count(conn, cursor, statement, *args):
        queries.append(statement)

    for eng in (engine, write_engine):
        event.listen(eng, "before_cursor_execute", count)
    try:
        report.manifest("B-001")
    finally:
        for eng in (engine, write_engine):
            event.remove(eng, "before_cursor_execute", count)
    assert queries == []


def test_stub_imports_no_database_or_signing_code():
    tree = ast.parse(Path(stub.__file__).read_text(encoding="utf-8"))
    mods = {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not [m for m in mods if "db" in m.split(".") or "signing" in m or "signoff" in m]


@pytest.mark.parametrize("bad", ["", "../etc", "B 014", "B-014/..", "x" * 65, None, 14])
def test_bad_batch_ids_are_refused(bad):
    for fn in (report.manifest, report.build):
        with pytest.raises(DomainError) as e:
            fn(bad)
        assert e.value.code.value == "BAD_SHAPE"


# ---- build ---------------------------------------------------------------------------------

def test_build_writes_a_labelled_placeholder_inside_data_dir():
    path = report.build("B-001")
    reports = (get_settings().DATA_DIR / "reports").resolve()
    assert path.resolve().parent == reports and path.suffix == ".txt"
    text = path.read_text(encoding="utf-8")
    assert text.startswith("STUB - NO REPORT PRODUCED") and "B-001" in text
    assert not [w for w in BANNED if w in text.lower()]


def test_build_is_deterministic():
    a = report.build("B-001").read_bytes()
    assert report.build("B-001").read_bytes() == a


# ---- with P2's real sign-off ---------------------------------------------------------------

def test_a_batch_signed_with_the_stub_manifest_exports_and_checks_out(world, monkeypatch):  # noqa: F811
    """Unblocks P2: sign through the real route with the real stub (no monkeypatch of
    report.manifest), then the exported bundle passes all verifier checks."""
    monkeypatch.setattr(vision, "pending_scans", lambda batch_id: [])  # P1 stub not shipped yet
    testing.make_open_batch("B-P3", unit_id="U-A", product_id="P-A", size=3, lot_id="LOT-P3")
    with WriteSession.begin() as s:
        rs = s.get(RuleSetRow, world.ids["rule_set_id"])
        b = s.get(Batch, "B-P3")
        b.rule_set_id, b.rule_set_version, b.rules_sha256 = rs.rule_set_id, rs.version, rs.sha256
    for i in range(3):
        append_record("B-P3", draft(batch_id="B-P3", serial_id=f"BP3-{i:04d}"), f"idem-p3-{i}")
    testing.set_batch_status("B-P3", "complete")

    H = world.auth("A_owner")
    key = world.client.post("/signoff/key", json={"password": OWNER_PW["U-A"]}, headers=H)
    assert key.status_code == 201, key.text
    signed = world.client.post("/batches/B-P3/sign", json={"password": OWNER_PW["U-A"]}, headers=H)
    assert signed.status_code == 200, signed.text

    bundle = world.client.get("/batches/B-P3/bundle", headers=H)
    assert bundle.status_code == 200, bundle.text
    bundle = bundle.json()
    assert bundle["report_manifest"] == report.manifest("B-P3")
    rep = verify_bundle(bundle, buyer_root=signed.json()["signature"]["covers"]["root"],
                        expected_fingerprint=key.json()["fingerprint"])
    assert rep.ok and rep.label == "Records Intact", [c for c in rep.checks if c.status == "fail"]
    assert rep.flags == []
