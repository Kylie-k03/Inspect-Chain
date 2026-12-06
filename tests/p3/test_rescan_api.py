"""api/rescan.py + services/rescan/service.py (P3 Task 8): the buyer re-scan routes.

POST is buyer only; GET shows the owner every result and a buyer only their own. Another batch
or unit is 404, operators 403. Uses P2's `world`; vision.rescan_score is a fake that reads the
score from the frame bytes (b"S:0.300000"), or P1's stub where a test says so.
"""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import delete, func, select

from backend.app.core.errors import DomainError
from backend.app.db.models_buyer import Rescan
from backend.app.db.models_core import Batch, Scan, SignatureRow
from backend.app.db.session import SessionLocal, WriteSession
from backend.app.schemas.detection import DetectionResult, GateResult
from backend.app.schemas.rescan_result import RescanResult
from backend.app.services import vision
from backend.app.services.rescan import service as svc
from backend.app.services.trust.testing import ensure_tables
from tests.p2.conftest import clock, world  # noqa: F401  (P2's fixtures, used read-only)

BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
BID = "B-A"  # signed batch of unit A with one record (P2 world); A_buyer's link names it
POST, LIST = "/batches/{}/rescan", "/batches/{}/rescans"
MANIFEST = {"model_version": "pm-3", "shipped_scores": {"count": 1, "median": "0.312500", "p95": "0.400000"}}
CAMERA = {"label": "cam-laptop-1", "width": 1280, "height": 720}


@pytest.fixture(autouse=True)
def signed_b_a(world):  # noqa: F811
    """P2's world marks B-A signed without a signature row; add one with a signed manifest."""
    ensure_tables()
    with WriteSession.begin() as s:
        s.execute(delete(Rescan))
        s.merge(SignatureRow(batch_id=BID, unit_id="U-A", public_key="0" * 64, fingerprint="f" * 16,
                             value="0" * 128, covers_json="{}", manifest_json=json.dumps(MANIFEST),
                             signed_by="u-a-owner", signed_at="2026-11-26T10:00:00.000Z"))


def _det(score: str | None, model: str = "pm-3", lighting: str = "0.820000") -> DetectionResult:
    gate = GateResult(ok=score is not None, messages=[] if score else ["Too dark: add light"],
                      checks={"brightness": "pass" if score else "fail"}, lighting_score=lighting,
                      sharpness="0.500000")
    return DetectionResult(ok=score is not None, reason=None if score else "gate_failed", score=score,
                           anomaly_map_path=None, glare_masked_pct="0.000000", regions=[], model_version=model,
                           threshold_pass="0.410000", threshold_unsure="0.550000", gate=gate)


@pytest.fixture
def fake_vision(monkeypatch):
    calls = []

    def score(frames, model_ref):
        calls.append(model_ref)
        text = frames[0].decode()
        if text == "NO_MODEL":
            raise DomainError("NO_MODEL", f"unknown model {model_ref}")
        if text == "GATE":
            return _det(None)
        _, value, *rest = text.split(":")
        return _det(value, lighting=rest[0] if rest else "0.820000")

    monkeypatch.setattr(vision, "rescan_score", score)
    return calls


def _post(w, who, items, frames, batch_id=BID, camera=CAMERA):
    files = [("frames", (f"f{i}.jpg", f, "image/jpeg")) for i, f in enumerate(frames)]
    return w.client.post(POST.format(batch_id), headers=w.auth(who) if who else {},
                         data={"items": json.dumps(items), "camera": json.dumps(camera)}, files=files or None)


def _scan(scores: list[str], excluded: int = 0) -> tuple[list[dict], list[bytes]]:
    items = [{"frames": 1, "excluded": False} for _ in scores] + [{"frames": 0, "excluded": True}] * excluded
    return items, [f"S:{s}".encode() for s in scores]


def _rows() -> int:
    with SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(Rescan))


# ---- the buyer -----------------------------------------------------------------------------

def test_the_buyer_gets_a_consistent_result_and_it_is_stored(world, fake_vision):  # noqa: F811
    r = _post(world, "A_buyer", *_scan(["0.300000"] * 4 + ["0.700000"]))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["outcome"], body["label"], body["items_scanned"], body["fail_count"]) == \
        ("consistent", "small-sample check", 5, 1)
    assert body["p_fail"] == "0.141266" and body["alpha"] == "0.050000" and body["p0"] == "0.030000"
    assert body["shipped_p95"] == "0.400000" and body["bundle_model_version"] == "pm-3"
    assert fake_vision == ["pm-3"] * 5  # scored with the bundle's model
    with SessionLocal() as s:
        row = s.scalars(select(Rescan)).one()
    assert (row.outcome, row.reason, row.unit_id) == ("consistent", None, "U-A")
    assert row.created_by == f"buyer:{world.ids['jti']}" and json.loads(row.result_json) == body


def _sign_with(manifest: dict) -> None:
    with WriteSession.begin() as s:
        s.get(SignatureRow, BID).manifest_json = json.dumps(manifest)


def test_p0_and_alpha_signed_in_the_manifest_win_over_later_settings(world, fake_vision, monkeypatch):  # noqa: F811
    """R-31: changing the settings after signing cannot change a re-scan's outcome."""
    from backend.app.config import get_settings

    _sign_with({**MANIFEST, "rescan": {"p0": "0.030000", "alpha": "0.050000"}})
    monkeypatch.setattr(get_settings(), "RESCAN_ALPHA", "0.200000")
    monkeypatch.setattr(get_settings(), "RESCAN_P0", "0.100000")
    body = _post(world, "A_buyer", *_scan(["0.300000"] * 4 + ["0.700000"])).json()
    assert (body["alpha"], body["p0"], body["outcome"]) == ("0.050000", "0.030000", "consistent")


def test_a_batch_signed_without_the_parameters_uses_the_settings(world, fake_vision, monkeypatch):  # noqa: F811
    from backend.app.config import get_settings

    monkeypatch.setattr(get_settings(), "RESCAN_ALPHA", "0.200000")
    body = _post(world, "A_buyer", *_scan(["0.300000"] * 4 + ["0.700000"])).json()
    assert body["alpha"] == "0.200000" and body["outcome"] == "inconsistent"  # 0.141266 < 0.2


def test_two_fails_in_five_are_inconsistent(world, fake_vision):  # noqa: F811
    body = _post(world, "A_buyer", *_scan(["0.700000"] * 2 + ["0.300000"] * 3)).json()
    assert (body["outcome"], body["p_fail"]) == ("inconsistent", "0.008472")


def test_four_items_are_inconclusive(world, fake_vision):  # noqa: F811
    body = _post(world, "A_buyer", *_scan(["0.300000"] * 4)).json()
    assert (body["outcome"], body["reason"]) == ("inconclusive", "too_few_items")


def test_damaged_items_are_excluded(world, fake_vision):  # noqa: F811
    body = _post(world, "A_buyer", *_scan(["0.300000"] * 5, excluded=3)).json()
    assert (body["items_scanned"], body["items_excluded"], body["fail_count"], body["outcome"]) == \
        (5, 3, 0, "consistent")
    assert len(fake_vision) == 5  # damaged items are not scored


def test_a_failed_capture_gate_is_inconclusive(world, fake_vision):  # noqa: F811
    items, frames = _scan(["0.300000"] * 4)
    body = _post(world, "A_buyer", items + [{"frames": 1, "excluded": False}], frames + [b"GATE"]).json()
    assert (body["outcome"], body["reason"]) == ("inconclusive", "conditions_differ")


def test_a_model_missing_on_the_server_is_inconclusive(world, fake_vision):  # noqa: F811
    items = [{"frames": 1, "excluded": False}] * 5
    body = _post(world, "A_buyer", items, [b"NO_MODEL"] * 5).json()
    assert (body["outcome"], body["reason"], body["model_version"]) == \
        ("inconclusive", "model_mismatch", svc.MODEL_UNAVAILABLE)


def test_lighting_and_camera_mismatch_are_warnings_only(world, fake_vision):  # noqa: F811
    items, _ = _scan(["0.300000"] * 5)
    frames = [b"S:0.300000:0.400000"] * 2 + [b"S:0.300000"] * 3  # 2 dark items
    body = _post(world, "A_buyer", items, frames, camera={"label": "Phone back camera", "width": 4032,
                                                          "height": 3024}).json()
    assert body["outcome"] == "consistent"
    assert body["condition_warnings"] == [
        "Lighting on 2 of 5 item(s) is outside the recorded range (0.820000 to 0.820000).",
        "Buyer camera (Phone back camera 4032x3024) differs from the recorded camera(s): cam-laptop-1."]


def test_the_shift_check_uses_the_signed_p95(world, fake_vision):  # noqa: F811
    body = _post(world, "A_buyer", *_scan(["0.405000"] * 2 + ["0.300000"] * 3)).json()
    assert (body["shifted_count"], body["p_shift"], body["outcome"]) == (2, "0.022592", "inconsistent")  # exactly 0.0225925: banker's rounding


def test_the_signed_batch_is_never_edited(world, fake_vision):  # noqa: F811
    def snapshot():
        with SessionLocal() as s:
            b = s.get(Batch, BID)
            return (b.status, b.chain_tip, b.record_count, s.get(SignatureRow, BID).manifest_json,
                    [x.record_json for x in s.scalars(select(Scan).where(Scan.batch_id == BID))])
    before = snapshot()
    _post(world, "A_buyer", *_scan(["0.700000"] * 5))
    assert snapshot() == before


def test_the_real_vision_stub_runs_end_to_end(world):  # noqa: F811
    """P1's stub scores from the frame bytes; the full path runs without any fake."""
    frames = [b"\xff\xd8\xff" + bytes([i]) * 100 for i in range(6)]
    r = _post(world, "A_buyer", [{"frames": 1, "excluded": False}] * 6, frames)
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] in ("consistent", "inconsistent") and r.json()["items_scanned"] == 6
    assert vision.rescan_score.__module__.endswith("vision")  # the package function, not a fake


# ---- shape and size ------------------------------------------------------------------------

@pytest.mark.parametrize("items, frames", [
    ([{"frames": 1, "excluded": False}] * 5, [b"S:0.300000"] * 4),  # fewer frames than items say
    ([{"frames": 1, "excluded": True}] + [{"frames": 1, "excluded": False}] * 4, [b"S:0.300000"] * 5),
    ([{"frames": 0, "excluded": False}] * 5, []),
    ([{"frames": 4, "excluded": False}], [b"S:0.300000"] * 4),
    ([{"frames": 1, "excluded": False}] * 11, [b"S:0.300000"] * 11),
])
def test_a_malformed_request_is_refused_and_stores_nothing(world, fake_vision, items, frames):  # noqa: F811
    r = _post(world, "A_buyer", items, frames)
    assert r.status_code == 422 and r.json()["error"]["code"] == "BAD_SHAPE"
    assert _rows() == 0


def test_the_total_size_cap(world, fake_vision, monkeypatch):  # noqa: F811
    monkeypatch.setattr(svc, "MAX_REQUEST_BYTES", 40)
    r = _post(world, "A_buyer", *_scan(["0.300000"] * 5))  # 5 x 10 bytes = 50 > 40
    assert r.status_code == 422 and "larger than 40 bytes" in r.json()["error"]["message"]
    assert svc.MAX_REQUEST_BYTES == 40 and _rows() == 0


def test_the_default_size_cap_is_64_mib():
    assert svc.MAX_REQUEST_BYTES == 64 * 1024 * 1024 and svc.MAX_ITEMS * svc.MAX_FRAMES_PER_ITEM == 30


# ---- who may call ------------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["A_owner", "A_operator"])
def test_only_buyers_may_post(world, fake_vision, who):  # noqa: F811
    r = _post(world, who, *_scan(["0.300000"] * 5))
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN" and _rows() == 0


def test_a_buyer_cannot_rescan_another_batch(world, fake_vision):  # noqa: F811
    for batch_id in ("B-A2", "B-A-OPEN", "B-B"):  # same unit, other batches; other unit
        r = _post(world, "A_buyer", *_scan(["0.300000"] * 5), batch_id=batch_id)
        assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
    assert _post(world, "B_buyer", *_scan(["0.300000"] * 5)).status_code == 404
    assert _rows() == 0 and fake_vision == []


def test_an_unsigned_batch_is_refused(world, fake_vision):  # noqa: F811
    with WriteSession.begin() as s:
        s.get(Batch, BID).status = "complete"
    r = _post(world, "A_buyer", *_scan(["0.300000"] * 5))
    assert r.status_code == 409 and r.json()["error"]["code"] == "BAD_TRANSITION"


def test_no_token_gets_401(world):  # noqa: F811
    assert _post(world, None, *_scan(["0.300000"] * 5)).status_code == 401
    assert world.client.get(LIST.format(BID)).status_code == 401


def test_the_owner_sees_every_result_and_a_buyer_only_their_own(world, fake_vision):  # noqa: F811
    _post(world, "A_buyer", *_scan(["0.300000"] * 5))
    with WriteSession.begin() as s:  # a result from another buyer link of the same batch
        s.add(Rescan(unit_id="U-A", batch_id=BID, outcome="inconclusive", reason="too_few_items",
                     result_json=RescanResult.model_validate({**_post_body_inconclusive(), "batch_id": BID}).model_dump_json(),
                     created_by="buyer:other-link", created_at="2026-11-27T09:00:00.000Z"))
    owner = world.client.get(LIST.format(BID), headers=world.auth("A_owner")).json()
    buyer = world.client.get(LIST.format(BID), headers=world.auth("A_buyer")).json()
    assert len(owner) == 2 and len(buyer) == 1 and buyer[0]["result"]["outcome"] == "consistent"


def _post_body_inconclusive() -> dict:
    return {"label": "small-sample check", "outcome": "inconclusive", "reason": "too_few_items",
            "items_scanned": 2, "items_excluded": 0, "fail_count": 0, "shifted_count": None, "p_fail": None,
            "p_shift": None, "alpha": "0.050000", "p0": "0.030000", "shipped_p95": None,
            "model_version": "pm-3", "bundle_model_version": "pm-3", "condition_warnings": []}


def test_operators_get_403_on_the_list(world):  # noqa: F811
    r = world.client.get(LIST.format(BID), headers=world.auth("A_operator"))
    assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN"


@pytest.mark.parametrize("who", ["B_owner", "B_buyer", "A_buyer"])
def test_other_units_and_other_batches_get_404_on_the_list(world, who):  # noqa: F811
    batch_id = "B-A2" if who == "A_buyer" else BID
    r = world.client.get(LIST.format(batch_id), headers=world.auth(who))
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


# ---- response rules -------------------------------------------------------------------------

def test_responses_are_no_store_and_have_no_banned_words(world, fake_vision):  # noqa: F811
    r = _post(world, "A_buyer", *_scan(["0.300000"] * 5))
    lst = world.client.get(LIST.format(BID), headers=world.auth("A_owner"))
    for resp in (r, lst):
        assert resp.headers["cache-control"] == "no-store"
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert not BANNED.search(resp.text)
