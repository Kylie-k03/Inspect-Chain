"""P1 Tasks 7 and 8a: scan and decision routes write correct evidence records."""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from sqlalchemy import select

from backend.app.config import get_settings
from backend.app.db.models_core import Scan
from backend.app.db.session import SessionLocal
from backend.app.services.trust.impl import verify_chain
from backend.app.services.vision import impl
from tests.p1.synth import jpeg, make_product, make_scene
from tests.p2.conftest import clock, world  # noqa: F401  (fixtures)

CAMERA = json.dumps({"label": "rear", "width": 960, "height": 720})
CHECKS = json.dumps({"sharpness": 140.0, "steady_ms": 600})


def _key() -> str:
    return uuid.uuid4().hex


def scan(w, batch_id, frames, who="A_operator", key=None, guess=None, source="live_camera"):
    data = {"batch_id": batch_id, "client_checks": CHECKS, "camera": CAMERA,
            "idem_key": key or _key(), "capture_source": source}
    if guess:
        data["operator_guess"] = guess
    files = [("frames", (f"f{i}.jpg", f, "image/jpeg")) for i, f in enumerate(frames)]
    return w.client.post("/scans", data=data, files=files, headers=w.auth(who))


def decide(w, serial, who="A_operator", **body):
    body.setdefault("idem_key", _key())
    return w.client.post(f"/scans/{serial}/decision", json=body, headers=w.auth(who))


def records(batch_id):
    with SessionLocal() as s:
        rows = s.scalars(select(Scan).where(Scan.batch_id == batch_id).order_by(Scan.seq))
        return [json.loads(r.record_json) for r in rows]


@pytest.fixture
def real(monkeypatch, world):  # noqa: F811
    """Real vision, rules and trust; unit A's product trained on synthetic photos; an open batch."""
    s = get_settings()
    for flag in ("USE_STUBS_VISION", "USE_STUBS_RULES", "USE_STUBS_TRUST"):
        monkeypatch.setattr(s, flag, False)
    make_product("P-A", unit_id="U-A", input_size=128)
    for i in range(10):
        impl.add_sample("U-A", "P-A", jpeg(make_scene(seed=600 + i)), "u-a-owner")
    with SessionLocal() as db:
        from backend.app.db.models_vision import SetupSample
        db.query(SetupSample).filter(SetupSample.sample_id == "S-A").delete()
        db.commit()
    impl.train("P-A")
    r = world.client.post("/batches", json={"product_id": "P-A", "lot_id": "LOT-9", "size": 50},
                          headers=world.auth("A_owner"))
    assert r.status_code == 201, r.text
    world.ids["scan_batch"] = r.json()["batch_id"]
    return world


@pytest.fixture
def stubbed(monkeypatch, world):  # noqa: F811
    """Stub vision (scores from the frame hash), real rules and trust: fast decision-logic tests."""
    s = get_settings()
    for flag in ("USE_STUBS_RULES", "USE_STUBS_TRUST"):
        monkeypatch.setattr(s, flag, False)
    make_product("P-A", unit_id="U-A")  # sets the ROI (P-A already has scans, so the API refuses)
    r = world.client.post("/batches", json={"product_id": "P-A", "lot_id": "LOT-8", "size": 50},
                          headers=world.auth("A_owner"))
    assert r.status_code == 201, r.text
    world.ids["scan_batch"] = r.json()["batch_id"]
    return world


def stub_frame(band: str) -> bytes:
    """A JPEG-signed byte string whose stub score lands in the wanted band (0.41 / 0.55)."""
    lo, hi = {"pass": (0, 371), "unsure": (372, 571), "fail": (572, 999)}[band]
    for i in range(10_000):
        f = b"\xff\xd8\xff\xe0" + f"frame-{band}-{i}".encode()
        if lo <= int(hashlib.sha256(f).hexdigest()[:8], 16) % 1000 <= hi:
            return f
    raise AssertionError("no frame found")


# ---- real detector, end to end --------------------------------------------------------------

def test_good_item_is_recorded_at_once(real):
    w, b = real, real.ids["scan_batch"]
    frame = jpeg(make_scene(seed=777))
    r = scan(w, b, [frame], guess="pass")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] == "pass" and body["next"] == "none" and body["threshold"]["pass"]
    [rec] = records(b)
    assert rec["serial_id"] == body["serial_id"] and rec["final_verdict"] == "pass"
    assert rec["image_sha256_full"] == hashlib.sha256(frame).hexdigest()  # bytes as sent
    assert rec["second_opinion"] == "pass" and rec["operator_id"] == "u-a-op"
    full = get_settings().DATA_DIR / "fullres" / "U-A" / f"{rec['image_sha256_full']}.jpg"
    assert full.read_bytes() == frame
    assert w.client.get(f"/batches/{b}/pending-scans", headers=w.auth("A_owner")).json() == []
    assert verify_chain(records(b)).ok


def test_defect_waits_for_the_defect_type_and_blocks_completion(real):
    w, b = real, real.ids["scan_batch"]
    r = scan(w, b, [jpeg(make_scene(seed=778, defect="stain", defect_size=70))])
    body = r.json()
    assert body["verdict"] == "fail" and body["next"] == "choose_defect_type"
    serial = body["serial_id"]
    assert [p["serial_id"] for p in w.client.get(f"/batches/{b}/pending-scans", headers=w.auth("A_owner")).json()] == [serial]
    r = w.client.post(f"/batches/{b}/complete", headers=w.auth("A_owner"))
    assert r.status_code == 409 and r.json()["error"]["code"] == "PENDING_SCANS"

    heat = w.client.get(body["heatmap_url"], headers=w.auth("A_owner"))
    assert heat.status_code == 200 and heat.content[:4] == b"\x89PNG"

    r = decide(w, serial, defect_type="stain", idem_key="decision-key-1")
    assert r.status_code == 200, r.text
    assert r.json()["rule_result"]["action"] == "reject"
    [rec] = records(b)
    assert rec["defect_type"] == "stain" and rec["rule_result"] == "reject" and rec["final_verdict"] == "fail"
    assert float(rec["severity_pct"]) > 2.0 and rec["human_override"] is None
    assert w.client.post(f"/batches/{b}/complete", headers=w.auth("A_owner")).status_code == 200


def test_rejected_frame_is_not_recorded(real):
    w, b = real, real.ids["scan_batch"]
    body = scan(w, b, [jpeg(make_scene(seed=5, blur=21))]).json()
    assert body["verdict"] == "rejected_frame" and body["serial_id"] is None and body["messages"]
    assert records(b) == []


def test_lot_card_is_read_and_recorded(real):
    w, b = real, real.ids["scan_batch"]  # the batch's lot is LOT-9
    ok = scan(w, b, [jpeg(make_scene(seed=777, lot="LOT-9"))]).json()
    wrong = scan(w, b, [jpeg(make_scene(seed=779, lot="LOT-5"))]).json()
    none = scan(w, b, [jpeg(make_scene(seed=780))]).json()
    assert ok["messages"] == [] and none["messages"] == []
    assert wrong["messages"] and "LOT-5" in wrong["messages"][0]
    by_serial = {r["serial_id"]: r["lot_card_match"] for r in records(b)}
    assert by_serial == {ok["serial_id"]: True, wrong["serial_id"]: False, none["serial_id"]: None}
    flags = w.client.get(f"/batches/{b}/scan-flags", headers=w.auth("A_owner")).json()
    assert [(f["serial_id"], f["kind"]) for f in flags] == [(wrong["serial_id"], "lot_card_mismatch")]


def test_a_photo_sent_again_for_another_item_is_flagged(real):
    w, b = real, real.ids["scan_batch"]
    photo = jpeg(make_scene(seed=781))
    first = scan(w, b, [photo]).json()
    other = scan(w, b, [jpeg(make_scene(seed=782))]).json()
    again = scan(w, b, [photo]).json()  # a new idem_key: not a retry, a second "item"
    assert other["messages"] == [] and again["serial_id"] != first["serial_id"]
    assert again["messages"] and first["serial_id"] in again["messages"][0]
    state = w.client.get(f"/scans/{again['serial_id']}", headers=w.auth("A_owner")).json()
    assert state["duplicate_of"] == first["serial_id"]
    flags = w.client.get(f"/batches/{b}/scan-flags", headers=w.auth("A_owner")).json()
    assert [f["kind"] for f in flags] == ["duplicate_photo"]


# ---- decision rules (stub detector) ----------------------------------------------------------

def test_scan_retry_returns_the_same_answer(stubbed):
    w, b = stubbed, stubbed.ids["scan_batch"]
    f = stub_frame("fail")
    first = scan(w, b, [f], key="scan-key-0001").json()
    again = scan(w, b, [f], key="scan-key-0001").json()
    assert first == again and first["serial_id"].endswith("-0001")
    assert scan(w, b, [stub_frame("pass")]).json()["serial_id"].endswith("-0002")


def test_unsure_needs_a_decision_and_a_reason(stubbed):
    w, b = stubbed, stubbed.ids["scan_batch"]
    serial = scan(w, b, [stub_frame("unsure")], guess="fail").json()["serial_id"]
    assert decide(w, serial).json()["error"]["code"] == "BAD_SHAPE"
    assert decide(w, serial, decision="fail", defect_type="stain").status_code == 422  # no reason
    assert decide(w, serial, decision="fail", reason="dark mark").status_code == 422  # no type
    r = decide(w, serial, decision="pass", reason="just a shadow", idem_key="unsure-key-1")
    assert r.status_code == 200 and r.json()["rule_result"] is None
    [rec] = records(b)
    assert rec["ai_verdict"] == "unsure" and rec["final_verdict"] == "pass"
    assert rec["human_override"] == {"operator_id": "u-a-op", "decision": "pass", "reason": "just a shadow"}
    assert rec["second_opinion"] == "fail"  # saved with the scan, before the verdict was shown


def test_overriding_a_fail_needs_a_reason_and_is_recorded(stubbed):
    w, b = stubbed, stubbed.ids["scan_batch"]
    serial = scan(w, b, [stub_frame("fail")]).json()["serial_id"]
    assert decide(w, serial, decision="pass").status_code == 422
    assert decide(w, serial, decision="pass", defect_type="stain", reason="x").status_code == 422
    assert decide(w, serial, decision="pass", reason="lint on the lens").status_code == 200
    [rec] = records(b)
    assert rec["ai_verdict"] == "fail" and rec["final_verdict"] == "pass" and rec["defect_type"] is None
    assert rec["human_override"]["reason"] == "lint on the lens"


def test_unknown_defect_type_is_flagged_and_the_operator_decision_stands(stubbed):
    w, b = stubbed, stubbed.ids["scan_batch"]
    serial = scan(w, b, [stub_frame("fail")]).json()["serial_id"]
    r = decide(w, serial, defect_type="scratch")  # the batch's rule set only covers stain
    assert r.json()["rule_result"]["action"] == "flag"
    [rec] = records(b)
    assert rec["rule_result"] == "flag" and rec["final_verdict"] == "fail"


def test_decision_retries_are_idempotent(stubbed):
    w, b = stubbed, stubbed.ids["scan_batch"]
    serial = scan(w, b, [stub_frame("fail")]).json()["serial_id"]
    a = decide(w, serial, defect_type="stain", idem_key="same-decision-key")
    again = decide(w, serial, defect_type="stain", idem_key="same-decision-key")
    assert a.status_code == again.status_code == 200 and a.json() == again.json()
    other = decide(w, serial, defect_type="scratch", idem_key="same-decision-key")
    assert other.status_code == 409 and other.json()["error"]["code"] == "DUPLICATE_REQUEST"
    second = decide(w, serial, defect_type="stain", idem_key="another-decision-key")
    assert second.status_code == 409
    assert len(records(b)) == 1


def test_pass_items_have_nothing_to_decide(stubbed):
    w, b = stubbed, stubbed.ids["scan_batch"]
    serial = scan(w, b, [stub_frame("pass")]).json()["serial_id"]
    assert decide(w, serial, defect_type="stain").json()["error"]["code"] == "BAD_TRANSITION"


def test_only_live_camera_frames_and_open_batches(stubbed):
    w, b = stubbed, stubbed.ids["scan_batch"]
    r = scan(w, b, [stub_frame("pass")], source="upload")
    assert r.status_code == 422 and r.json()["error"]["code"] == "BAD_SHAPE"
    r = scan(w, "B-A", [stub_frame("pass")])  # signed batch
    assert r.status_code == 409 and r.json()["error"]["code"] == "BATCH_LOCKED"
    assert scan(w, b, [stub_frame("pass")], who="A_owner").status_code == 403


def test_other_units_cannot_scan_into_or_decide_on_a_batch(stubbed):
    w, b = stubbed, stubbed.ids["scan_batch"]
    assert scan(w, b, [stub_frame("pass")], who="B_operator").status_code == 404
    serial = scan(w, b, [stub_frame("fail")]).json()["serial_id"]
    assert decide(w, serial, who="B_operator", defect_type="stain").status_code == 404
    assert w.client.get(f"/scans/{serial}", headers=w.auth("B_owner")).status_code == 404
    assert w.client.get(f"/scans/{serial}", headers=w.auth("A_owner")).json()["status"] == "pending"
