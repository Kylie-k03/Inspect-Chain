"""Disputes and scan lookup (P3 Task 10, stretch). Uses P2's `world`: B-A has record BA-0001."""

from __future__ import annotations

import hashlib
import io
import json

import pytest
from PIL import Image
from sqlalchemy import delete, select, update

from backend.app.config import get_settings
from backend.app.db.models_buyer import Dispute
from backend.app.db.models_core import Batch, Scan
from backend.app.db.session import SessionLocal, WriteSession
from backend.app.services.trust.testing import ensure_tables
from tests.p2.conftest import clock, world  # noqa: F401  (P2's fixtures, used read-only)


@pytest.fixture(autouse=True)
def clean(world):  # noqa: F811
    ensure_tables()
    with WriteSession.begin() as s:
        s.execute(delete(Dispute))


def _lot() -> str:
    with SessionLocal() as s:
        return s.get(Batch, "B-A").lot_id


def test_owner_finds_a_scan_by_serial_with_the_signed_facts(world):  # noqa: F811
    r = world.client.get("/lookup/scans", params={"serial": "BA-0001"}, headers=world.auth("A_owner"))
    assert r.status_code == 200, r.text
    [hit] = r.json()["results"]
    assert (hit["serial_id"], hit["batch_id"], hit["final_verdict"]) == ("BA-0001", "B-A", "pass")
    assert hit["thumbnail"] is None  # no photo stored for the fixture record


def test_owner_finds_scans_by_lot_and_never_another_units(world):  # noqa: F811
    r = world.client.get("/lookup/scans", params={"lot": _lot()}, headers=world.auth("A_owner"))
    assert [h["serial_id"] for h in r.json()["results"]] == ["BA-0001"]
    r = world.client.get("/lookup/scans", params={"serial": "BA-0001"}, headers=world.auth("B_owner"))
    assert r.status_code == 200 and r.json()["results"] == []


def test_a_stored_photo_that_matches_the_record_gives_a_thumbnail(world):  # noqa: F811
    out = io.BytesIO()
    Image.new("RGB", (400, 300), (120, 130, 140)).save(out, format="PNG")
    data = out.getvalue()
    sha = hashlib.sha256(data).hexdigest()
    folder = get_settings().DATA_DIR / "fullres" / "U-A"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{sha}.png").write_bytes(data)
    with WriteSession.begin() as s:  # point the query copy at the photo (record_json is what is read)
        row = s.scalars(select(Scan).where(Scan.serial_id == "BA-0001")).one()
        rec = json.loads(row.record_json)
        original = row.record_json
        rec["image_sha256_full"] = sha
        s.execute(update(Scan).where(Scan.id == row.id).values(record_json=json.dumps(rec)))
    try:
        hit = world.client.get("/lookup/scans", params={"serial": "BA-0001"},
                               headers=world.auth("A_owner")).json()["results"][0]
        assert hit["thumbnail"].startswith("data:image/jpeg;base64,")
    finally:
        with WriteSession.begin() as s:
            s.execute(update(Scan).where(Scan.serial_id == "BA-0001").values(record_json=original))


@pytest.mark.parametrize("params", [{}, {"serial": "BA-0001", "lot": "x"}, {"serial": "bad value!"}])
def test_lookup_needs_exactly_one_clean_search_term(world, params):  # noqa: F811
    assert world.client.get("/lookup/scans", params=params, headers=world.auth("A_owner")).status_code == 422


@pytest.mark.parametrize("who", ["A_operator", "A_buyer"])
def test_only_the_owner_can_search(world, who):  # noqa: F811
    assert world.client.get("/lookup/scans", params={"serial": "BA-0001"}, headers=world.auth(who)).status_code == 403


def test_buyer_opens_a_dispute_and_the_owner_closes_it(world):  # noqa: F811
    r = world.client.post("/batches/B-A/disputes", json={"description": "carton crushed", "serial_id": "BA-0001"},
                          headers=world.auth("A_buyer"))
    assert r.status_code == 201, r.text
    d = r.json()
    assert (d["status"], d["opened_by"], d["serial_id"]) == ("open", "buyer", "BA-0001")
    r = world.client.post("/batches/B-A/disputes/close", json={"dispute_id": d["id"]}, headers=world.auth("A_owner"))
    assert r.status_code == 200 and r.json()["status"] == "closed"
    mine = world.client.get("/batches/B-A/disputes", headers=world.auth("A_buyer")).json()
    assert [x["status"] for x in mine] == ["closed"]


def test_a_dispute_on_an_item_outside_the_batch_is_404(world):  # noqa: F811
    r = world.client.post("/batches/B-A/disputes", json={"description": "wrong item", "serial_id": "BB-0001"},
                          headers=world.auth("A_buyer"))
    assert r.status_code == 404


def test_other_batches_units_and_roles_are_refused(world):  # noqa: F811
    body = {"description": "probe"}
    assert world.client.post("/batches/B-B/disputes", json=body, headers=world.auth("A_buyer")).status_code == 404
    assert world.client.post("/batches/B-A2/disputes", json=body, headers=world.auth("A_buyer")).status_code == 404
    assert world.client.post("/batches/B-A/disputes", json=body, headers=world.auth("A_operator")).status_code == 403
    world.client.post("/batches/B-A/disputes", json=body, headers=world.auth("A_buyer"))
    assert world.client.get("/batches/B-A/disputes", headers=world.auth("B_owner")).status_code == 404
    r = world.client.post("/batches/B-A/disputes/close", json={"dispute_id": 1}, headers=world.auth("A_buyer"))
    assert r.status_code == 403


def test_closing_another_units_dispute_is_404(world):  # noqa: F811
    d = world.client.post("/batches/B-A/disputes", json={"description": "probe"}, headers=world.auth("A_buyer")).json()
    r = world.client.post("/batches/B-B/disputes/close", json={"dispute_id": d["id"]}, headers=world.auth("B_owner"))
    assert r.status_code == 404
