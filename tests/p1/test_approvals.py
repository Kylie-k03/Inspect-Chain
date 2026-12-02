"""P1 Task 8b: items judged good against the detector become sample proposals; nothing changes
the model until the owner approves."""

from __future__ import annotations

import pytest

from backend.app.services import approvals as svc
from backend.app.services.vision import impl
from tests.p1.synth import jpeg, make_scene
from tests.p1.test_scans import decide, real, scan  # noqa: F401  (fixtures and helpers)
from tests.p2.conftest import clock, world  # noqa: F401


def _override(w, batch, seed):
    """A FAIL item the operator passes ("not a defect"): returns (serial, frame bytes)."""
    frame = jpeg(make_scene(seed=seed, defect="stain", defect_size=70))
    body = scan(w, batch, [frame]).json()
    assert body["verdict"] == "fail", body
    r = decide(w, body["serial_id"], decision="pass", reason="Part of the print or pattern")
    assert r.status_code == 200, r.text
    return body["serial_id"], frame


def _pending(w, who="A_owner"):
    r = w.client.get("/approvals", headers=w.auth(who))
    assert r.status_code == 200, r.text
    return [a for a in r.json() if a["approval_id"] != "AP-A"]  # AP-A: the tenancy fixture's row


def test_an_overridden_fail_is_proposed_and_approval_adds_the_sample(real, monkeypatch):
    w, b = real, real.ids["scan_batch"]
    monkeypatch.setattr(svc, "RETRAIN_AFTER", 99)
    serial, frame = _override(w, b, 801)
    [ap] = _pending(w)
    assert ap["kind"] == "add_sample" and ap["payload"]["serial_id"] == serial
    assert "Part of the print" in ap["detail"]
    img = w.client.get(f"/approvals/{ap['approval_id']}/image", headers=w.auth("A_owner"))
    assert img.status_code == 200 and img.content == frame

    before = len(impl.list_samples("P-A"))
    r = w.client.post(f"/approvals/{ap['approval_id']}/approve", headers=w.auth("A_owner"))
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["decided_by"] == "u-a-owner"
    assert len(impl.list_samples("P-A")) == before + 1
    again = w.client.post(f"/approvals/{ap['approval_id']}/approve", headers=w.auth("A_owner"))
    assert again.status_code == 409 and again.json()["error"]["code"] == "BAD_TRANSITION"


def test_rejecting_changes_nothing(real):
    w, b = real, real.ids["scan_batch"]
    _override(w, b, 802)
    [ap] = _pending(w)
    before = len(impl.list_samples("P-A"))
    r = w.client.post(f"/approvals/{ap['approval_id']}/reject", json={"note": "real stain"}, headers=w.auth("A_owner"))
    assert r.json()["status"] == "rejected" and r.json()["note"] == "real stain"
    assert len(impl.list_samples("P-A")) == before
    assert _pending(w) == []


def test_a_new_model_is_proposed_previewed_and_only_used_after_approval(real, monkeypatch):
    w, b = real, real.ids["scan_batch"]
    monkeypatch.setattr(svc, "RETRAIN_AFTER", 1)
    old = impl.current_model("P-A")["model_version"]
    _override(w, b, 803)
    [ap] = _pending(w)
    w.client.post(f"/approvals/{ap['approval_id']}/approve", headers=w.auth("A_owner"))
    [nm] = _pending(w)
    assert nm["kind"] == "new_model" and nm["payload"]["before"]["model_version"] == old

    p = w.client.post(f"/approvals/{nm['approval_id']}/preview", headers=w.auth("A_owner")).json()
    new = p["payload"]["after"]["model_version"]
    assert new != old and p["payload"]["after"]["n_samples"] == 11
    assert impl.current_model("P-A")["model_version"] == old  # a preview changes nothing

    r = w.client.post(f"/approvals/{nm['approval_id']}/approve", headers=w.auth("A_owner"))
    assert r.status_code == 200
    assert impl.current_model("P-A")["model_version"] == new
    batch = w.client.get(f"/batches/{b}", headers=w.auth("A_owner")).json()
    assert batch["model_version"] == old  # the running batch keeps its pinned model
    assert scan(w, b, [jpeg(make_scene(seed=901))]).json()["verdict"] in ("pass", "unsure", "fail")


def test_a_passed_item_is_not_proposed_and_others_cannot_see_the_queue(real):
    w, b = real, real.ids["scan_batch"]
    assert scan(w, b, [jpeg(make_scene(seed=777))]).json()["verdict"] == "pass"
    _override(w, b, 804)
    assert len(_pending(w)) == 1
    assert w.client.get("/approvals", headers=w.auth("B_owner")).json() == []
    assert w.client.get("/approvals", headers=w.auth("A_operator")).status_code == 403
    ap = _pending(w)[0]["approval_id"]
    assert w.client.post(f"/approvals/{ap}/approve", headers=w.auth("B_owner")).status_code == 404


@pytest.mark.parametrize("status", ["approved", "all"])
def test_history_filter(real, status):
    r = real.client.get(f"/approvals?status={status}", headers=real.auth("A_owner"))
    assert r.status_code == 200
