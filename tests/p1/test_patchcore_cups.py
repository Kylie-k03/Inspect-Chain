"""The real paper-cup detector inside the app (Stage 4): scan route, stub switch, NO_MODEL,
human review -> audit record. Uses dataset/ photos and the frozen eval/patchcore/thresholds.json.

The end-to-end test trains the real ResNet-18 model (about 15 s on a laptop CPU); it is skipped
when the ResNet-18 weights are not in the torch cache or the dataset folder is missing.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select

from backend.app.config import get_settings
from backend.app.core import switch
from backend.app.core.errors import DomainError
from backend.app.db.models_core import Scan
from backend.app.db.models_vision import VisionModel
from backend.app.db.session import SessionLocal, WriteSession
from backend.app.services.trust import testing
from backend.app.services.trust.bundle_verify import verify_bundle
from backend.app.services.trust.impl import verify_chain
from backend.app.services.vision import impl, store
from tests.p1.synth import jpeg, make_product, make_scene
from tests.p2.conftest import OWNER_PW, world  # noqa: F401  (fixture)
from tests.p2.conftest import clock  # noqa: F401  (fixture)

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "dataset"
CAMERA = json.dumps({"label": "upload test.jpg", "width": 960, "height": 1280})


def _cups():
    spec = importlib.util.spec_from_file_location("patchcore_cups", ROOT / "scripts" / "patchcore_cups.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _resnet_cached() -> bool:
    import torch

    ckpt = Path(torch.hub.get_dir()) / "checkpoints"
    return any(ckpt.glob("resnet18-*.pth"))


def _scan(w, batch_id, frame: bytes, source: str = "file_upload", who: str = "A_operator"):
    data = {"batch_id": batch_id, "client_checks": "{}", "camera": CAMERA, "idem_key": uuid.uuid4().hex,
            "capture_source": source}
    return w.client.post("/scans", data=data, files=[("frames", ("f.jpg", frame, "image/jpeg"))], headers=w.auth(who))


def _decide(w, serial, **body):
    body.setdefault("idem_key", uuid.uuid4().hex)
    return w.client.post(f"/scans/{serial}/decision", json=body, headers=w.auth("A_operator"))


def _calibration_photo(label: str, lo: float, hi: float) -> bytes:
    """A calibration photo whose frozen-model score lies in (lo, hi]."""
    with (ROOT / "eval" / "patchcore" / "calibration_scores.csv").open(encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["label"] == label and r["score"] and lo < float(r["score"]) <= hi:
                return (DATASET / r["split"] / r["file"]).read_bytes()
    raise AssertionError(f"no {label} calibration photo scored in ({lo}, {hi}]")


def _real(monkeypatch, *, files: bool = True) -> None:
    s = get_settings()
    for flag in ("USE_STUBS_VISION", "USE_STUBS_RULES", "USE_STUBS_TRUST", "USE_STUBS_REPORT"):
        monkeypatch.setattr(s, flag, False)
    monkeypatch.setattr(s, "ALLOW_FILE_SCANS", files)


# 1 + 4: scan route with the real model; human review -> audit record; sign; buyer verifies ----

@pytest.mark.skipif(not (DATASET / "setup_good").is_dir(), reason="dataset/ not present")
def test_real_cup_model_scan_review_record_and_verify(world, monkeypatch):  # noqa: F811
    if not _resnet_cached():
        pytest.skip("ResNet-18 weights are not in the torch cache (no download in tests)")
    _real(monkeypatch)
    monkeypatch.setattr(get_settings(), "VISION_BACKBONE", "resnet18")
    cups = _cups()
    frozen, _ = cups.load_frozen()
    c, H = world.client, world.auth("A_owner")

    pid = cups.install_product(c, H, log=lambda *_: None)  # rebuilds the SAME model version or stops
    assert impl.current_model(pid) == {"model_version": frozen.model_version, "threshold_pass": "2.988784",
                                       "threshold_unsure": "3.402667", "status": "provisional"}
    key = c.post("/signoff/key", json={"password": OWNER_PW["U-A"]}, headers=H).json()
    b = c.post("/batches", headers=H, json={"product_id": pid, "lot_id": "LOT-CUP", "size": 3,
                                             "buyer_limits": {"max_defect_rate": "1.000000", "min_coverage": "1.000000"}})
    assert b.status_code == 201, b.text
    bid = b.json()["batch_id"]
    assert b.json()["model_version"] == frozen.model_version

    good = _scan(world, bid, _calibration_photo("good", 0, 2.2)).json()
    assert good["verdict"] == "pass" and good["next"] == "none" and good["heatmap_url"]
    unsure = _scan(world, bid, _calibration_photo("defect", 2.988784, 3.402667)).json()
    assert unsure["verdict"] == "unsure" and unsure["next"] == "decide_unsure"
    fail = _scan(world, bid, _calibration_photo("defect", 3.6, 99)).json()
    assert fail["verdict"] == "fail" and fail["next"] == "choose_defect_type"
    assert c.get(f"/scans/{fail['serial_id']}/heatmap", headers=H).headers["content-type"] == "image/png"
    # a person decides; the model's verdict is kept next to the human decision
    r = _decide(world, unsure["serial_id"], decision="fail", defect_type="deformed", reason="rim crushed")
    assert r.status_code == 200, r.text
    assert _decide(world, fail["serial_id"], defect_type="deformed").status_code == 200

    with SessionLocal() as s:
        recs = [json.loads(x.record_json) for x in s.scalars(select(Scan).where(Scan.batch_id == bid).order_by(Scan.seq))]
    assert [x["final_verdict"] for x in recs] == ["pass", "fail", "fail"]
    assert [x["ai_verdict"] for x in recs] == ["pass", "unsure", "fail"]
    assert recs[1]["human_override"]["decision"] == "fail" and recs[1]["human_override"]["reason"] == "rim crushed"
    assert all(x["model_version"] == frozen.model_version and x["camera_id"].startswith("source=file") for x in recs)
    assert "item_found" in recs[0]["gate_results"] and "gray_card" not in recs[0]["gate_results"]
    from backend.app.services.trust.append import records_for_batch
    assert verify_chain(records_for_batch(bid)).ok

    assert c.post(f"/batches/{bid}/complete", headers=H).status_code == 200
    signed = c.post(f"/batches/{bid}/sign", headers=H, json={"password": OWNER_PW["U-A"], "buyer_email": "qa@buyer.example"})
    assert signed.status_code == 200, signed.text
    signed = signed.json()
    buyer = {"Authorization": f"Bearer {signed['buyer_link']['token']}"}
    bundle = c.get(f"/batches/{bid}/bundle", headers=buyer).json()
    rep = verify_bundle(bundle, buyer_root=signed["signature"]["covers"]["root"], expected_fingerprint=key["fingerprint"])
    assert rep.ok and rep.label == "Records Intact"


# 2: stub switch ----------------------------------------------------------------------------------

def test_stub_switch_picks_stub_or_real_and_never_falls_back(world, monkeypatch):  # noqa: F811
    s = get_settings()
    monkeypatch.setattr(s, "USE_STUBS_VISION", True)
    assert switch.resolve("vision", "score_for_scan").__module__.endswith("vision.stub")
    assert switch.resolve("capture", "quality_gate").__module__.endswith("capture.stub")
    monkeypatch.setattr(s, "USE_STUBS_VISION", False)
    assert switch.resolve("vision", "score_for_scan").__module__.endswith("vision.impl")
    # real mode with no model: a clear NO_MODEL, never the stub's made-up score
    with pytest.raises(DomainError) as e:
        switch.resolve("vision", "current_model")("P-NOTHING")
    assert e.value.code == "NO_MODEL"


# 3: NO_MODEL when the model or its thresholds do not match ---------------------------------------

def test_no_model_when_model_files_or_thresholds_do_not_match(world, monkeypatch):  # noqa: F811
    _real(monkeypatch)
    make_product("P-NM", unit_id="U-A", input_size=128)
    testing.make_active_rule_set("P-NM", unit_id="U-A")
    for i in range(10):
        impl.add_sample("U-A", "P-NM", jpeg(make_scene(seed=700 + i)), "u-a-owner")
    t = impl.train("P-NM")
    # thresholds for another model are refused, and nothing changes
    with pytest.raises(DomainError) as e:
        impl.apply_thresholds("P-NM", t.model_copy(update={"model_version": "pm-000000000000"}))
    assert e.value.code == "NO_MODEL"
    assert impl.current_model("P-NM")["threshold_pass"] == t.threshold_pass
    # a stored calibration that names another model: NO_MODEL, not a score
    with WriteSession.begin() as s:
        row = s.get(VisionModel, t.model_version)
        good_json = row.thresholds_json
        row.thresholds_json = t.model_copy(update={"model_version": "pm-000000000000"}).model_dump_json()
    with pytest.raises(DomainError) as e:
        impl.current_model("P-NM")
    assert e.value.code == "NO_MODEL"
    with WriteSession.begin() as s:
        s.get(VisionModel, t.model_version).thresholds_json = good_json
    # memory bank changed on disk: the scan route answers 503 NO_MODEL
    b = world.client.post("/batches", json={"product_id": "P-NM", "lot_id": "LOT-NM", "size": 5},
                          headers=world.auth("A_owner"))
    assert b.status_code == 201, b.text
    row = impl.model_row(t.model_version)
    bank = store.data_dir() / row.path / "bank.npz"
    bank.write_bytes(bank.read_bytes()[:-64] + b"\0" * 64)
    store.load.cache_clear()
    r = _scan(world, b.json()["batch_id"], jpeg(make_scene(seed=799)), source="live_camera")
    assert r.status_code == 503 and r.json()["error"]["code"] == "NO_MODEL"


# upload photo: off unless the server allows it ---------------------------------------------------

def test_file_upload_is_refused_unless_switched_on(world, monkeypatch):  # noqa: F811
    _real(monkeypatch, files=False)
    r = _scan(world, "B-A-OPEN", b"\xff\xd8\xff\xe0not-a-photo")
    assert r.status_code == 422 and "ALLOW_FILE_SCANS" in r.json()["error"]["message"]
    assert world.client.get("/products/P-A/capture-settings", headers=world.auth("A_owner")).json()["allow_file_scans"] is False


# C-069: frozen thresholds cannot be replaced from the owner console during the demo set-up -----

def test_build_model_is_blocked_for_frozen_thresholds_while_uploads_are_on(world, monkeypatch):  # noqa: F811
    _real(monkeypatch, files=True)
    make_product("P-FZ", unit_id="U-A", input_size=128)
    for i in range(10):
        impl.add_sample("U-A", "P-FZ", jpeg(make_scene(seed=800 + i)), "u-a-owner")
    t = impl.train("P-FZ")
    impl.apply_thresholds("P-FZ", t.model_copy(update={"method": "labelled_zero_escape", "n_defect": 3}))
    H = world.auth("A_owner")
    r = world.client.post("/products/P-FZ/model", headers=H)
    assert r.status_code == 409 and r.json()["error"]["code"] == "BAD_TRANSITION"
    assert "frozen thresholds" in r.json()["error"]["message"]
    assert impl.current_model("P-FZ")["threshold_pass"] == t.threshold_pass  # untouched
    monkeypatch.setattr(get_settings(), "ALLOW_FILE_SCANS", False)
    assert world.client.post("/products/P-FZ/model", headers=H).status_code == 200
