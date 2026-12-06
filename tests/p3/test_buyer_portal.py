"""Buyer portal (P3 Task 10): the buyer's summary, accept / reject with notes, the owner's view.
Uses P2's `world`: unit A's buyer link names B-A; unit B's names B-B."""

from __future__ import annotations

import json
import re

import pytest
from sqlalchemy import delete

from backend.app.db.models_buyer import BuyerOutcome
from backend.app.db.models_core import SignatureRow
from backend.app.db.session import WriteSession
from backend.app.services.trust.testing import ensure_tables
from tests.p2.conftest import clock, world  # noqa: F401  (P2's fixtures, used read-only)

BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)
MANIFEST = {"batch_id": "B-A", "seeded": False, "batch_size": 1, "scanned": 1, "pass": 1, "fail": 0,
            "defect_rate": "0.000000", "coverage": "1.000000",
            "dispatch": {"decision": "ready", "reasons": []}}


@pytest.fixture(autouse=True)
def signed(world):  # noqa: F811
    """P2's world marks B-A and B-B signed without signature rows; add them."""
    ensure_tables()
    with WriteSession.begin() as s:
        s.execute(delete(BuyerOutcome))
        for bid, unit in (("B-A", "U-A"), ("B-B", "U-B")):
            s.merge(SignatureRow(batch_id=bid, unit_id=unit, public_key="0" * 64, fingerprint="F" * 16,
                                 value="0" * 128, covers_json=json.dumps({"root": "a" * 64}),
                                 manifest_json=json.dumps({**MANIFEST, "batch_id": bid}),
                                 signed_by="owner", signed_at="2026-12-01T10:00:00.000Z"))


def test_the_portal_shows_the_signed_summary_and_links(world):  # noqa: F811
    r = world.client.get("/buyer/portal", headers=world.auth("A_buyer"))
    assert r.status_code == 200, r.text
    p = r.json()
    assert (p["batch_id"], p["decision"], p["root"], p["key_fingerprint"]) == ("B-A", "ready", "a" * 64, "F" * 16)
    assert p["figures"] == {"batch_size": 1, "scanned": 1, "passed": 1, "failed": 0,
                            "defect_rate": "0.000000", "coverage": "1.000000"}
    assert p["links"]["report_pdf"] == "/batches/B-A/report" and p["links"]["history"] == "/batches/B-A/history"
    assert p["rescans"] == 0 and p["my_outcome"] is None and not BANNED.search(r.text)


@pytest.mark.parametrize("who", ["A_owner", "A_operator"])
def test_staff_cannot_open_the_buyer_portal(world, who):  # noqa: F811
    assert world.client.get("/buyer/portal", headers=world.auth(who)).status_code == 403


def test_the_buyer_records_a_decision_and_sees_it_on_the_portal(world):  # noqa: F811
    r = world.client.post("/batches/B-A/outcome", json={"decision": "rejected", "notes": "  3 cartons wet  "},
                          headers=world.auth("A_buyer"))
    assert r.status_code == 201, r.text
    assert (r.json()["decision"], r.json()["notes"]) == ("rejected", "3 cartons wet")
    world.client.post("/batches/B-A/outcome", json={"decision": "accepted"}, headers=world.auth("A_buyer"))
    mine = world.client.get("/buyer/portal", headers=world.auth("A_buyer")).json()["my_outcome"]
    assert mine["decision"] == "accepted" and mine["notes"] is None  # the newest decision counts


def test_the_owner_sees_every_decision_in_order(world):  # noqa: F811
    for d in ("rejected", "accepted"):
        world.client.post("/batches/B-A/outcome", json={"decision": d}, headers=world.auth("A_buyer"))
    r = world.client.get("/batches/B-A/outcomes", headers=world.auth("A_owner"))
    assert r.status_code == 200 and [o["decision"] for o in r.json()] == ["rejected", "accepted"]
    assert world.client.get("/batches/B-A/outcomes", headers=world.auth("A_operator")).status_code == 403


@pytest.mark.parametrize("batch", ["B-A2", "B-B", "B-NOPE"])
def test_another_batch_or_unit_is_404(world, batch):  # noqa: F811
    r = world.client.post(f"/batches/{batch}/outcome", json={"decision": "accepted"}, headers=world.auth("A_buyer"))
    assert r.status_code == 404
    assert world.client.get(f"/batches/{batch}/outcomes", headers=world.auth("A_buyer")).status_code == 404


def test_unit_b_owner_cannot_read_unit_a_decisions(world):  # noqa: F811
    world.client.post("/batches/B-A/outcome", json={"decision": "accepted"}, headers=world.auth("A_buyer"))
    assert world.client.get("/batches/B-A/outcomes", headers=world.auth("B_owner")).status_code == 404


@pytest.mark.parametrize("body", [{"decision": "maybe"}, {"decision": "accepted", "notes": "x" * 2001},
                                  {"decision": "accepted", "unit_id": "U-B"}, {}])
def test_bad_bodies_are_refused(world, body):  # noqa: F811
    r = world.client.post("/batches/B-A/outcome", json=body, headers=world.auth("A_buyer"))
    assert r.status_code == 422


@pytest.mark.parametrize("who", ["A_buyer", "A_owner", "A_operator"])
def test_capture_settings_through_the_batch_for_the_buyer_and_staff(world, who):  # noqa: F811
    """R-33: the buyer's re-scan screen runs the same live checks as the operator's."""
    r = world.client.get("/batches/B-A/capture-settings", headers=world.auth(who))
    assert r.status_code == 200, r.text
    assert r.json()["product_id"] == "P-A" and "config" in r.json()
    assert r.json() == world.client.get("/products/P-A/capture-settings", headers=world.auth("A_owner")).json()


def test_capture_settings_of_another_batch_or_unit_are_404_and_products_stay_hidden(world):  # noqa: F811
    for batch in ("B-A2", "B-B"):
        assert world.client.get(f"/batches/{batch}/capture-settings", headers=world.auth("A_buyer")).status_code == 404
    assert world.client.get("/products/P-A/capture-settings", headers=world.auth("A_buyer")).status_code == 403


def test_an_unsigned_batch_has_no_portal_decision(world):  # noqa: F811
    from backend.app.services.trust import testing
    testing.set_batch_status("B-A", "complete")
    try:
        r = world.client.post("/batches/B-A/outcome", json={"decision": "accepted"}, headers=world.auth("A_buyer"))
        assert r.status_code == 409
    finally:
        testing.set_batch_status("B-A", "signed")
