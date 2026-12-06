"""Signing, lock, buyer message, amendments. P2 Task 8."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from backend.app.config import get_settings
from backend.app.core import switch
from backend.app.core.errors import DomainError
from backend.app.core.rbac import Principal, Role
from backend.app.db.models_core import Batch, RuleSetRow, Scan, SignatureRow
from backend.app.db.session import SessionLocal, WriteSession
from backend.app.services import report, vision
from backend.app.services.trust import notify, signing, signoff, testing
from backend.app.services.trust.append import append_record
from backend.app.services.trust.canonical import canonical_sha256
from backend.app.services.trust.keys import verify_amendments, verify_signature
from tests.fixtures import draft
from tests.p2.conftest import OWNER_PW

OWNER_A = Principal(role=Role.OWNER, unit_id="U-A", user_id="u-a-owner", name="owner")
BANNED = ("verified", "certified", "immutable", "defect-free")


@pytest.fixture
def env(world, monkeypatch):
    """A completed, signable batch B-S in unit A, a unit key, and fakes for P1/P3 functions."""
    state = {"manifest_calls": [], "built": []}

    def manifest(batch_id):
        with SessionLocal() as s:
            state["manifest_calls"].append(s.get(Batch, batch_id).status)
        return env_manifest(batch_id)

    monkeypatch.setattr(report, "manifest", manifest)
    monkeypatch.setattr(vision, "pending_scans", lambda batch_id: [])

    testing.make_open_batch("B-S", unit_id="U-A", product_id="P-A", size=3, lot_id="LOT-S")
    with WriteSession.begin() as s:
        rs = s.get(RuleSetRow, world.ids["rule_set_id"])
        b = s.get(Batch, "B-S")
        b.rule_set_id, b.rule_set_version, b.rules_sha256 = rs.rule_set_id, rs.version, rs.sha256
    for i in range(3):
        append_record("B-S", draft(batch_id="B-S", serial_id=f"BS-{i:04d}"), f"idem-bs-{i}")
    testing.set_batch_status("B-S", "complete")

    r = world.client.post("/signoff/key", json={"password": OWNER_PW["U-A"]},
                          headers=world.auth("A_owner"))
    assert r.status_code == 201, r.text
    state["key"] = r.json()
    return state


def env_manifest(bid):
    return {"batch_id": bid, "scanned": 3, "fail": 0, "defect_rate": "0.000000"}


def _sign(w, bid="B-S", password=OWNER_PW["U-A"], who="A_owner", **extra):
    return w.client.post(f"/batches/{bid}/sign", json={"password": password, **extra},
                         headers=w.auth(who))


def _status(bid="B-S") -> str:
    with SessionLocal() as s:
        return s.get(Batch, bid).status


def _code(r):
    return r.json()["error"]["code"]


# ---- the unit key -------------------------------------------------------------------------

def test_key_is_created_once_and_stored_encrypted(world, env):
    key = env["key"]
    assert len(key["fingerprint"]) == 16 and key["fingerprint_display"].count(" ") == 3
    pem = signing.key_path("U-A").read_text()
    assert "ENCRYPTED PRIVATE KEY" in pem
    r = world.client.post("/signoff/key", json={"password": OWNER_PW["U-A"]},
                          headers=world.auth("A_owner"))
    assert r.status_code == 409
    assert world.client.get("/signoff/key", headers=world.auth("A_operator")).json()["fingerprint"] \
        == key["fingerprint"]


def test_key_needs_owner_and_the_right_password(world):
    assert world.client.post("/signoff/key", json={"password": OWNER_PW["U-A"]},
                             headers=world.auth("A_operator")).status_code == 403
    r = world.client.post("/signoff/key", json={"password": "wrong-password"},
                          headers=world.auth("A_owner"))
    assert r.status_code == 403 and _code(r) == "REAUTH_FAILED"
    assert not signing.key_path("U-A").exists()


def test_key_cannot_be_unlocked_with_another_password(world, env):
    with pytest.raises(DomainError) as e:
        signing.load_key("U-A", "not-the-password")
    assert e.value.code.value == "SIGNING_KEY_MISSING"


# ---- signing ------------------------------------------------------------------------------

def test_sign_locks_the_batch_and_the_signature_verifies(world, env, monkeypatch):
    def no_builder(batch_id):  # the "no report builder" path, whatever P3 has shipped
        raise DomainError("NOT_IMPLEMENTED", "report builder not shipped")
    monkeypatch.setattr(report, "build", no_builder)
    r = _sign(world)
    assert r.status_code == 200, r.text
    out = r.json()
    sig = out["signature"]
    with SessionLocal() as s:
        b = s.get(Batch, "B-S")
        row = s.get(SignatureRow, "B-S")
    assert b.status == "signed" and b.signed_at == sig["signed_at"]
    assert sig["covers"] == {"root": b.chain_tip, "rules": b.rules_sha256,
                             "manifest": canonical_sha256(env_manifest("B-S")), "lot": "LOT-S"}
    assert verify_signature(sig["public_key"], sig["covers"], sig["value"])  # Python check
    assert sig["fingerprint"] == env["key"]["fingerprint"]
    assert row.manifest_json == '{"batch_id":"B-S","defect_rate":"0.000000","fail":0,"scanned":3}'
    assert out["report"] == "report builder not available yet"


def test_manifest_is_built_before_signing(world, env):
    _sign(world)
    assert env["manifest_calls"] == ["complete"]


def test_second_attempt_is_bad_transition(world, env):
    assert _sign(world).status_code == 200
    r = _sign(world)
    assert r.status_code == 409 and _code(r) == "BAD_TRANSITION"


def test_signed_batch_is_read_only(world, env):
    _sign(world)
    with pytest.raises(DomainError) as e:
        append_record("B-S", draft(batch_id="B-S", serial_id="BS-9999"), "idem-late")
    assert e.value.code.value == "BATCH_LOCKED"
    assert world.client.post("/batches/B-S/reopen", headers=world.auth("A_owner")).status_code == 409


@pytest.mark.parametrize("setup, code, status", [
    ("open", "BAD_TRANSITION", 409),
    ("wrong_password", "REAUTH_FAILED", 403),
    ("no_key", "SIGNING_KEY_MISSING", 409),
    ("pending", "PENDING_SCANS", 409),
    ("broken_chain", "VERIFY_FAILED", 422),
    ("float_manifest", "BAD_SHAPE", 422),
    ("manifest_missing", "NOT_IMPLEMENTED", 501),
    ("manifest_crash", None, None),
])
def test_failures_leave_no_half_signed_batch(world, env, monkeypatch, setup, code, status):
    kwargs = {}
    if setup == "open":
        testing.set_batch_status("B-S", "open")
    elif setup == "wrong_password":
        kwargs["password"] = "wrong-password"
    elif setup == "no_key":
        signing.key_path("U-A").unlink()
    elif setup == "pending":
        monkeypatch.setattr(vision, "pending_scans", lambda b: ["BS-0007"])
    elif setup == "broken_chain":
        with WriteSession.begin() as s:
            row = s.query(Scan).filter(Scan.batch_id == "B-S", Scan.seq == 1).one()
            row.record_json = row.record_json.replace('"pass"', '"fail"', 1)
    elif setup == "float_manifest":
        monkeypatch.setattr(report, "manifest", lambda b: {"batch_id": b, "defect_rate": 0.1})
    elif setup == "manifest_missing":
        monkeypatch.undo()  # back to the real switch...
        monkeypatch.setattr(vision, "pending_scans", lambda b: [])
        real = switch.module_name  # ...with the report area pointing at a module that does not exist
        monkeypatch.setattr(switch, "module_name", lambda area, use_stub=None:
                            "backend.app.services.report.not_shipped" if area == "report" else real(area, use_stub))
    elif setup == "manifest_crash":
        def crash(b):
            raise RuntimeError("report bug")
        monkeypatch.setattr(report, "manifest", crash)

    before = _status()
    if code is None:
        with pytest.raises(RuntimeError):
            signoff.sign_batch("B-S", OWNER_A, OWNER_PW["U-A"])
    else:
        r = _sign(world, **kwargs)
        assert (r.status_code, _code(r)) == (status, code), r.text
    assert _status() == before
    with SessionLocal() as s:
        assert s.get(SignatureRow, "B-S") is None


def test_operator_and_buyer_cannot_sign(world, env):
    assert _sign(world, who="A_operator").status_code == 403
    assert _sign(world, who="A_buyer").status_code == 403


def test_two_simultaneous_sign_requests_sign_once(world, env):
    start = threading.Barrier(2)

    def attempt(_):
        start.wait()
        try:
            signoff.sign_batch("B-S", OWNER_A, OWNER_PW["U-A"])
            return "signed"
        except DomainError as e:
            return e.code.value

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = sorted(pool.map(attempt, range(2)))
    assert results == ["BAD_TRANSITION", "signed"]


# ---- the buyer message --------------------------------------------------------------------

def test_message_without_smtp_is_kept_for_copy_and_paste(world, env):
    note = _sign(world).json()["notification"]
    assert note["status"] == "no_recipient"
    with SessionLocal() as s:
        root = s.get(Batch, "B-S").chain_tip
    fp = env["key"]["fingerprint_display"]
    assert root in note["body"] and fp in note["body"]
    assert not any(word in note["body"].lower() for word in BANNED)


def test_buyer_email_gets_a_link_and_smtp_is_tried_after_commit(world, env, monkeypatch):
    sent = []
    monkeypatch.setattr(get_settings(), "SMTP_URL", "smtp://mail.example:587")

    def fake_send(url, sender, to, subject, body):
        assert _status() == "signed"  # the signature is committed before any email is sent
        sent.append((to, body))

    monkeypatch.setattr(notify, "_send_smtp", fake_send)
    out = _sign(world, buyer_email="qa@buyer.example", buyer_label="ACME QA").json()
    assert out["notification"]["status"] == "sent" and sent[0][0] == "qa@buyer.example"
    token = out["buyer_link"]["token"]
    assert f"#token={token}" in sent[0][1]
    me = world.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["batch_id"] == "B-S"
    buyer_view = world.client.get("/batches/B-S/signature",
                                  headers={"Authorization": f"Bearer {token}"}).json()
    assert buyer_view["notification"] is None and buyer_view["signature"]["covers"]["lot"] == "LOT-S"


def test_failed_email_never_undoes_the_signature_and_can_be_retried(world, env, monkeypatch):
    monkeypatch.setattr(get_settings(), "SMTP_URL", "smtp://mail.example:587")

    def down(*a):
        raise ConnectionRefusedError("mail server down")

    monkeypatch.setattr(notify, "_send_smtp", down)
    out = _sign(world, buyer_email="qa@buyer.example")
    assert out.status_code == 200 and _status() == "signed"
    note = out.json()["notification"]
    assert note["status"] == "failed" and "mail server down" in note["last_error"]

    monkeypatch.setattr(notify, "_send_smtp", lambda *a: None)
    r = world.client.post("/batches/B-S/notify", json={}, headers=world.auth("A_owner")).json()
    assert r["status"] == "sent" and r["attempts"] == 2


def test_report_is_built_after_signing_when_available(world, env, monkeypatch):
    monkeypatch.setattr(report, "build", lambda b: f"data/reports/{b}.pdf")
    assert _sign(world).json()["report"] == "built: B-S.pdf"  # the file name only, never a server path


# ---- amendments ---------------------------------------------------------------------------

def _amend(w, bid="B-S", password=OWNER_PW["U-A"], **extra):
    body = {"password": password, "kind": "correction", "reason": "Lot card misread on BS-0001",
            "details": {"serial_id": "BS-0001"}, **extra}
    return w.client.post(f"/batches/{bid}/amendments", json=body, headers=w.auth("A_owner"))


def test_amendments_chain_from_the_root_and_are_signed(world, env):
    sig = _sign(world).json()["signature"]
    a1, a2 = _amend(world), _amend(world, kind="note", reason="Buyer asked for photos")
    assert a1.status_code == 201 and a2.status_code == 201
    assert _status() == "amended"
    staff =world.client.get("/batches/B-S/amendments", headers=world.auth("A_operator")).json()
    ok, why = verify_amendments(sig["covers"]["root"], "LOT-S", sig["public_key"], staff)
    assert ok, why
    assert staff[0]["record"]["prev_hash"] == sig["covers"]["root"]
    assert staff[1]["record"]["prev_hash"] == staff[0]["record_hash"]
    # the signed batch itself is untouched
    again = world.client.get("/batches/B-S/signature", headers=world.auth("A_owner")).json()
    assert again["signature"] == sig


def test_amendment_chain_detects_edits(world, env):
    sig = _sign(world).json()["signature"]
    _amend(world)
    am = world.client.get("/batches/B-S/amendments", headers=world.auth("A_owner")).json()
    am[0]["record"]["reason"] = "something else"
    ok, why = verify_amendments(sig["covers"]["root"], "LOT-S", sig["public_key"], am)
    assert not ok and "hash" in why


def test_amendments_only_after_signing(world, env):
    r = _amend(world)
    assert r.status_code == 409 and _code(r) == "BAD_TRANSITION"


def test_amendment_needs_password_and_hashable_details(world, env):
    _sign(world)
    assert _amend(world, password="wrong-password").status_code == 403
    assert _amend(world, details={"score": 0.5}).status_code == 422


def test_buyer_link_for_another_batch_sees_nothing_here(world, env):
    _sign(world)
    assert world.client.get("/batches/B-S/signature", headers=world.auth("A_buyer")).status_code == 404
    assert world.client.get("/batches/B-S/amendments", headers=world.auth("A_buyer")).status_code == 404
