"""api/report.py (P3 Task 1): GET /batches/{batch_id}/report.

Staff of the batch's unit and the buyer bound to that batch may read it; everyone else gets
404 (never 403). Only signed or amended batches. Uses P2's `world` (units A and B, tokens for
every role) and signs its own batch through the real /sign route with the real report code.
"""

from __future__ import annotations

import re

import pytest

from backend.app.config import get_settings
from backend.app.db.models_core import Batch, RuleSetRow
from backend.app.db.session import WriteSession
from backend.app.services import vision
from backend.app.services.report.builder import report_path
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record
from tests.fixtures import draft, sha
from tests.p2.conftest import OWNER_PW, clock, world  # noqa: F401  (P2's fixtures, used read-only)

BID = "B-P3-API"
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
FAIL = {"ai_verdict": "fail", "final_verdict": "fail", "defect_type": "stain",
        "severity_pct": "3.000000", "rule_id": "R-stain-v1", "rule_result": "reject"}


@pytest.fixture
def signed(world, monkeypatch):  # noqa: F811
    """World plus batch B-P3-API in unit A, signed for real, and a buyer token bound to it."""
    monkeypatch.setattr(get_settings(), "USE_STUBS_REPORT", False)
    monkeypatch.setattr(vision, "pending_scans", lambda batch_id: [])
    testing.make_open_batch(BID, unit_id="U-A", product_id="P-A", size=3, lot_id="LOT-P3-API")
    with WriteSession.begin() as s:
        rs = s.get(RuleSetRow, world.ids["rule_set_id"])
        b = s.get(Batch, BID)
        b.rule_set_id, b.rule_set_version, b.rules_sha256 = rs.rule_set_id, rs.version, rs.sha256
        b.buyer_limits_json = '{"max_defect_rate":"0.500000","min_coverage":"1.000000"}'
    for i, extra in enumerate([{}, {}, FAIL]):
        append_record(BID, draft(batch_id=BID, serial_id=f"{BID}-{i:04d}", model_version="pm-test",
                                 image_sha256_full=sha(f"{BID}-{i}"), **extra), f"idem-api-{i}")
    testing.set_batch_status(BID, "complete")
    H = world.auth("A_owner")
    assert world.client.post("/signoff/key", json={"password": OWNER_PW["U-A"]}, headers=H).status_code == 201
    r = world.client.post(f"/batches/{BID}/sign", json={"password": OWNER_PW["U-A"]}, headers=H)
    assert r.status_code == 200 and r.json()["report"].startswith("built"), r.text
    link = world.client.post("/auth/buyer-links", json={"batch_id": BID, "buyer_label": "QA"}, headers=H)
    assert link.status_code == 201, link.text
    world.tokens["A_buyer_api"] = link.json()["token"]
    return world


def _get(w, who: str, batch_id: str = BID):
    return w.client.get(f"/batches/{batch_id}/report", headers=w.auth(who))


@pytest.mark.parametrize("who", ["A_owner", "A_operator", "A_buyer_api"])
def test_staff_and_the_batchs_buyer_get_the_page(signed, who):
    r = _get(signed, who)
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/html")
    assert "Inspection report" in r.text and BID in r.text and "1 of 3" not in r.text
    assert r.content == report_path("U-A", BID).read_bytes()


def test_buyer_of_another_batch_gets_404(signed):
    r = _get(signed, "A_buyer")  # same unit, link bound to B-A
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"


@pytest.mark.parametrize("who", ["B_owner", "B_operator", "B_buyer"])
def test_other_unit_gets_404_never_403(signed, who):
    r = _get(signed, who)
    assert r.status_code == 404 and r.json()["error"]["code"] == "NOT_FOUND"
    assert BID not in r.text or "not found" in r.text


def test_unknown_batch_gets_404(signed):
    assert _get(signed, "A_owner", "B-NOPE").status_code == 404


@pytest.mark.parametrize("status", ["open", "complete"])
def test_unsigned_batch_is_refused(signed, status):
    testing.set_batch_status("B-A-OPEN", status)
    r = _get(signed, "A_owner", "B-A-OPEN")
    assert r.status_code == 409 and r.json()["error"]["code"] == "BAD_TRANSITION"


def test_no_token_is_refused(signed):
    """All three roles may read their own batch's report, so the role check left is: a caller
    must have a valid token (and, for a buyer, one bound to this batch: see the 404 test)."""
    r = signed.client.get(f"/batches/{BID}/report")
    assert r.status_code == 401
    r = signed.client.get(f"/batches/{BID}/report", headers={"Authorization": "Bearer not-a-token"})
    assert r.status_code == 401


def test_a_revoked_buyer_link_is_refused(signed):
    jti = signed.client.get("/auth/buyer-links", headers=signed.auth("A_owner")).json()
    jti = next(l["jti"] for l in jti if l["batch_id"] == BID)
    assert signed.client.post(f"/auth/buyer-links/{jti}/revoke", headers=signed.auth("A_owner")).status_code < 300
    assert _get(signed, "A_buyer_api").status_code == 401


def test_response_is_no_store(signed):
    r = _get(signed, "A_owner")
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert _get(signed, "B_owner").headers["cache-control"] == "no-store"


def test_no_banned_words_in_the_page(signed):
    assert not BANNED.search(_get(signed, "A_owner").text)


def test_missing_file_is_built_on_request_with_the_same_bytes(signed):
    path = report_path("U-A", BID)
    first = path.read_bytes()
    path.unlink()
    r = _get(signed, "A_buyer_api")
    assert r.status_code == 200 and path.exists()
    assert r.content == first == _get(signed, "A_owner").content


def test_amended_batch_still_serves_its_report(signed):
    testing.set_batch_status(BID, "amended")
    assert _get(signed, "A_owner").status_code == 200
