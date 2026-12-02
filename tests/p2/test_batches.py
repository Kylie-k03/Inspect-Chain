"""Products, ROI lock, batches with pinned versions, and the state machine. P2 Task 5."""

from __future__ import annotations

import re

import pytest

from backend.app.core.errors import DomainError
from backend.app.db.models_core import Batch
from backend.app.services import batches as svc
from backend.app.services import vision
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record
from tests.fixtures import draft

ROI = {"x": 100, "y": 50, "w": 800, "h": 600, "ref_width": 1920, "ref_height": 1080}
PIN_V1 = {"model_version": "pm-3", "threshold_pass": "0.410000",
          "threshold_unsure": "0.550000", "status": "provisional"}
PIN_V2 = {"model_version": "pm-4", "threshold_pass": "0.380000",
          "threshold_unsure": "0.500000", "status": "provisional"}


class FakeVision:
    def __init__(self) -> None:
        self.pin = dict(PIN_V1)
        self.pending: dict[str, list[str]] = {}

    def current_model(self, product_id):
        return dict(self.pin)

    def pending_scans(self, batch_id):
        return list(self.pending.get(batch_id, []))


@pytest.fixture
def fake_vision(monkeypatch) -> FakeVision:
    fv = FakeVision()
    monkeypatch.setattr(vision, "current_model", fv.current_model)
    monkeypatch.setattr(vision, "pending_scans", fv.pending_scans)
    return fv


def _code(r) -> str:
    return r.json()["error"]["code"]


def _post(w, who, path, json=None):
    return w.client.post(path, json=json, headers=w.auth(who))


def _ready_product(w, who="A_owner", unit="U-A", name="Carton") -> str:
    """Create a product with an ROI and an active rule set. Returns its id."""
    r = _post(w, who, "/products", {"name": name})
    assert r.status_code == 201, r.text
    pid = r.json()["product_id"]
    assert w.client.put(f"/products/{pid}/roi", json=ROI, headers=w.auth(who)).status_code == 200
    testing.make_active_rule_set(pid, unit_id=unit)
    return pid


def _new_batch(w, pid, who="A_owner", **extra):
    body = {"product_id": pid, "lot_id": "LOT-77", "size": 120, **extra}
    return _post(w, who, "/batches", body)


# ---- products -----------------------------------------------------------------------------

def test_product_ids_are_generated_and_unique_across_units(world):
    a = _post(world, "A_owner", "/products", {"name": "Carton"}).json()["product_id"]
    b = _post(world, "B_owner", "/products", {"name": "Carton"}).json()["product_id"]
    assert re.fullmatch(r"P-\d{2,}", a) and re.fullmatch(r"P-\d{2,}", b) and a != b


def test_only_owner_creates_products_staff_can_read(world):
    assert _post(world, "A_operator", "/products", {"name": "x"}).status_code == 403
    r = world.client.get("/products", headers=world.auth("A_operator"))
    assert r.status_code == 200 and {p["product_id"] for p in r.json()} == {"P-A"}
    assert world.client.get("/products", headers=world.auth("A_buyer")).status_code == 403


@pytest.mark.parametrize("bad", [
    {**ROI, "x": 1500},                # runs past the right edge
    {**ROI, "w": 0},
    {**ROI, "y": -1},
    {**ROI, "w": 800.5},               # strict ints
    {k: v for k, v in ROI.items() if k != "h"},
])
def test_invalid_roi_is_refused(world, bad):
    pid = _post(world, "A_owner", "/products", {"name": "x"}).json()["product_id"]
    assert world.client.put(f"/products/{pid}/roi", json=bad,
                            headers=world.auth("A_owner")).status_code == 422


def test_explicit_lock_blocks_roi_edits(world):
    pid = _post(world, "A_owner", "/products", {"name": "x"}).json()["product_id"]
    r = _post(world, "A_owner", f"/products/{pid}/roi/lock")
    assert r.status_code == 409  # nothing to lock yet
    world.client.put(f"/products/{pid}/roi", json=ROI, headers=world.auth("A_owner"))
    r = _post(world, "A_owner", f"/products/{pid}/roi/lock")
    assert r.status_code == 200 and r.json()["roi_locked"] is True
    r = world.client.put(f"/products/{pid}/roi", json={**ROI, "x": 0},
                         headers=world.auth("A_owner"))
    assert r.status_code == 409 and _code(r) == "BAD_TRANSITION"


def test_roi_edit_before_first_scan_repins_open_batches_then_locks(world, fake_vision):
    pid = _ready_product(world)
    bid = _new_batch(world, pid).json()["batch_id"]
    moved = {**ROI, "x": 0}
    r = world.client.put(f"/products/{pid}/roi", json=moved, headers=world.auth("A_owner"))
    assert r.status_code == 200
    assert world.client.get(f"/batches/{bid}", headers=world.auth("A_owner")).json()["roi"] == moved

    append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-0001"), "idem-roi-1")
    r = world.client.put(f"/products/{pid}/roi", json=ROI, headers=world.auth("A_owner"))
    assert r.status_code == 409  # a scan exists: severity meaning is fixed now
    assert world.client.get(f"/products/{pid}", headers=world.auth("A_owner")).json()["roi_locked"]
    assert world.client.get(f"/batches/{bid}", headers=world.auth("A_owner")).json()["roi"] == moved


def test_capture_config_partial_update(world):
    pid = _post(world, "A_owner", "/products", {"name": "x"}).json()["product_id"]
    r = world.client.put(f"/products/{pid}/capture-config",
                         json={"glare_baseline_pct": "1.200000",
                               "capture_config": {"min_sharpness": 120}},
                         headers=world.auth("A_owner"))
    assert r.status_code == 200
    r = world.client.put(f"/products/{pid}/capture-config", json={"detection_limit_pct": "1.000000"},
                         headers=world.auth("A_owner")).json()
    assert r["glare_baseline_pct"] == "1.200000" and r["capture_config"] == {"min_sharpness": 120}
    assert r["detection_limit_pct"] == "1.000000"
    bad = world.client.put(f"/products/{pid}/capture-config", json={"glare_baseline_pct": 1.2},
                           headers=world.auth("A_owner"))
    assert bad.status_code == 422  # six-decimal strings, never floats


# ---- batch creation and pinning -----------------------------------------------------------

def test_batch_pins_model_rules_roi_and_limits(world, fake_vision):
    pid = _ready_product(world)
    limits = {"max_defect_rate": "0.050000", "min_coverage": "1.000000"}
    r = _new_batch(world, pid, buyer_limits=limits)
    assert r.status_code == 201, r.text
    b = r.json()
    assert b["status"] == "open" and b["record_count"] == 0 and b["chain_tip"] is None
    assert (b["model_version"], b["threshold_pass"], b["threshold_unsure"], b["threshold_status"]) \
        == ("pm-3", "0.410000", "0.550000", "provisional")
    assert b["rule_set_version"] == "v1" and len(b["rules_sha256"]) == 64
    assert b["roi"] == ROI and b["buyer_limits"] == limits and b["seeded"] is False


def test_recalibration_does_not_change_a_running_batch(world, fake_vision):
    pid = _ready_product(world)
    old = _new_batch(world, pid).json()["batch_id"]
    fake_vision.pin = dict(PIN_V2)  # P1 recalibrates
    testing.make_active_rule_set(pid, unit_id="U-A",
                                 rules=testing.DEFAULT_RULES.model_copy(update={"version": "v2"}))
    still = world.client.get(f"/batches/{old}", headers=world.auth("A_owner")).json()
    assert (still["model_version"], still["threshold_pass"], still["rule_set_version"]) \
        == ("pm-3", "0.410000", "v1")
    new = _new_batch(world, pid).json()
    assert (new["model_version"], new["threshold_pass"], new["rule_set_version"]) \
        == ("pm-4", "0.380000", "v2")


def test_batch_needs_roi_then_rules(world, fake_vision):
    pid = _post(world, "A_owner", "/products", {"name": "x"}).json()["product_id"]
    r = _new_batch(world, pid)
    assert r.status_code == 409 and _code(r) == "BAD_TRANSITION"
    world.client.put(f"/products/{pid}/roi", json=ROI, headers=world.auth("A_owner"))
    r = _new_batch(world, pid)
    assert r.status_code == 409 and _code(r) == "RULESET_MISSING"


def test_batch_creation_when_vision_is_unavailable_creates_nothing(world, monkeypatch):
    from backend.app.config import get_settings
    pid = _ready_product(world)
    monkeypatch.setattr(get_settings(), "USE_STUBS_VISION", False)  # real module not available
    monkeypatch.setattr("backend.app.core.switch.module_name",
                        lambda area, use_stub=None: f"backend.app.services.{area}.not_shipped")
    r = _new_batch(world, pid)
    assert r.status_code == 501 and _code(r) == "NOT_IMPLEMENTED"
    assert world.client.get("/batches?status=open", headers=world.auth("A_owner")).json()[0]["batch_id"] == "B-A-OPEN"


def test_batch_creation_with_the_vision_stub(world):
    pid = _ready_product(world)  # USE_STUBS_VISION=true: P1's stub pins its model
    r = _new_batch(world, pid)
    assert r.status_code == 201 and r.json()["model_version"] == "stub-pm-1"


@pytest.mark.parametrize("pin", [
    {**PIN_V1, "threshold_pass": 0.41},                       # float
    {**PIN_V1, "threshold_pass": "0.600000"},                 # pass above unsure
    {**PIN_V1, "model_version": ""},
    {**PIN_V1, "status": "final"},
    {k: v for k, v in PIN_V1.items() if k != "status"},
])
def test_bad_model_pin_from_vision_is_refused(world, fake_vision, pin):
    pid = _ready_product(world)
    fake_vision.pin = pin
    r = _new_batch(world, pid)
    assert r.status_code == 422 and _code(r) == "BAD_SHAPE"


def test_batch_ids_are_unique_across_units(world, fake_vision):
    a, b = _ready_product(world), _ready_product(world, "B_owner", "U-B")
    ids = [_new_batch(world, a).json()["batch_id"], _new_batch(world, b, "B_owner").json()["batch_id"],
           _new_batch(world, a).json()["batch_id"]]
    assert len(set(ids)) == 3 and all(re.fullmatch(r"B-\d{3,}", i) for i in ids)


@pytest.mark.parametrize("size", [0, -5])
def test_batch_size_must_be_positive(world, fake_vision, size):
    pid = _ready_product(world)
    assert _new_batch(world, pid, size=size).status_code == 422


def test_operator_cannot_open_a_batch(world, fake_vision):
    pid = _ready_product(world)
    assert _new_batch(world, pid, who="A_operator").status_code == 403


# ---- state machine ------------------------------------------------------------------------

ALL = ["open", "complete", "signed", "amended"]


@pytest.mark.parametrize("src", ALL)
@pytest.mark.parametrize("dst", ALL)
def test_transition_table(src, dst):
    allowed = {("open", "complete"), ("complete", "open"), ("complete", "signed"),
               ("signed", "amended")}
    b = Batch(status=src)
    if (src, dst) in allowed:
        svc.transition(b, dst)
    else:
        with pytest.raises(DomainError) as e:
            svc.transition(b, dst)
        assert e.value.code.value == "BAD_TRANSITION"


def test_complete_blocked_by_pending_scans_then_allowed(world, fake_vision):
    pid = _ready_product(world)
    bid = _new_batch(world, pid).json()["batch_id"]
    fake_vision.pending[bid] = [f"{bid}-0002", f"{bid}-0003"]
    r = _post(world, "A_owner", f"/batches/{bid}/complete")
    assert r.status_code == 409 and _code(r) == "PENDING_SCANS"
    assert r.json()["error"]["details"]["pending"] == [f"{bid}-0002", f"{bid}-0003"]
    pend = world.client.get(f"/batches/{bid}/pending", headers=world.auth("A_operator")).json()
    assert pend["pending"] == [f"{bid}-0002", f"{bid}-0003"]

    fake_vision.pending[bid] = []
    r = _post(world, "A_owner", f"/batches/{bid}/complete")
    assert r.status_code == 200 and r.json()["status"] == "complete" and r.json()["completed_at"]


def test_complete_locks_the_chain_and_reopen_unlocks_it(world, fake_vision):
    pid = _ready_product(world)
    bid = _new_batch(world, pid).json()["batch_id"]
    append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-0001"), "idem-sm-1")
    assert _post(world, "A_owner", f"/batches/{bid}/complete").status_code == 200
    with pytest.raises(DomainError) as e:
        append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-0002"), "idem-sm-2")
    assert e.value.code.value == "BATCH_LOCKED"

    r = _post(world, "A_owner", f"/batches/{bid}/reopen")
    assert r.status_code == 200 and r.json()["status"] == "open" and r.json()["completed_at"] is None
    append_record(bid, draft(batch_id=bid, serial_id=f"{bid}-0002"), "idem-sm-2")
    assert world.client.get(f"/batches/{bid}", headers=world.auth("A_owner")).json()["record_count"] == 2


def test_signed_batch_cannot_be_reopened_or_completed(world):
    for action in ("complete", "reopen"):
        r = _post(world, "A_owner", f"/batches/B-A/{action}")
        assert r.status_code == 409 and _code(r) == "BAD_TRANSITION"
        assert r.json()["error"]["details"]["from"] == "signed"


def test_operator_cannot_complete(world, fake_vision):
    assert _post(world, "A_operator", "/batches/B-A-OPEN/complete").status_code == 403


# ---- reading ------------------------------------------------------------------------------

def test_buyer_sees_only_their_batch(world):
    r = world.client.get("/batches", headers=world.auth("A_buyer"))
    assert r.status_code == 200 and [b["batch_id"] for b in r.json()] == ["B-A"]
    assert world.client.get("/batches/B-A2", headers=world.auth("A_buyer")).status_code == 404
    assert world.client.get("/batches/B-A/pending", headers=world.auth("A_buyer")).status_code == 403


def test_staff_list_with_status_filter(world):
    r = world.client.get("/batches?status=open", headers=world.auth("A_operator"))
    assert [b["batch_id"] for b in r.json()] == ["B-A-OPEN"]
