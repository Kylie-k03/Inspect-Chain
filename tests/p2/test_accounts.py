"""Factory accounts (C-059): registration with email + SMS codes, two-factor login, recovery,
sessions, and isolation between two independently registered factories."""

from __future__ import annotations

import logging
import time

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.app.config import get_settings
from backend.app.core import security
from backend.app.db.models_core import OtpChallenge, PendingRegistration, Unit, UserAccount
from backend.app.db.session import SessionLocal
from backend.app.main import app
from backend.app.services.auth import delivery
from backend.app.services.trust import testing

PW = "Steel-Press-42"


class Clock:
    def __init__(self) -> None:
        self.t = time.time()

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(security, "_clock", c)
    return c


@pytest.fixture
def client(clock):
    testing.wipe()
    delivery.DEV_OUTBOX.clear()
    with TestClient(app) as c:
        yield c
    testing.wipe()
    delivery.DEV_OUTBOX.clear()


def form(n: int = 1, **over) -> dict:
    base = {"factory_name": f"Factory {n}", "owner_full_name": f"Owner Number {n}", "username": f"owner{n}",
            "email": f"owner{n}@factory{n}.example", "mobile": f"+91 98765 4321{n}", "password": PW,
            "confirm_password": PW, "address": f"Plot {n}, Industrial Area, Peenya, Bengaluru",
            "category": "textiles_garments"}
    return {**base, **over}


def last_code(destination: str) -> str:
    return [m for m in delivery.DEV_OUTBOX if m.destination == destination][-1].code


def err(r) -> tuple[int, str]:
    return r.status_code, r.json()["error"]["code"]


def register_factory(c: TestClient, n: int = 1, **over) -> dict:
    """Full sign-up; returns the activation status."""
    f = form(n, **over)
    r = c.post("/auth/register", json=f)
    assert r.status_code == 201, r.text
    rid = r.json()["registration_id"]
    email = f["email"].lower()
    mobile = "+" + "".join(ch for ch in f["mobile"] if ch.isdigit())
    assert c.post("/auth/verify-email", json={"registration_id": rid, "code": last_code(email)}).status_code == 200
    r = c.post("/auth/verify-mobile", json={"registration_id": rid, "code": last_code(mobile)})
    assert r.status_code == 200, r.text
    return r.json()


def log_in(c: TestClient, identifier: str, password: str = PW, **extra) -> dict:
    r = c.post("/auth/login", json={"identifier": identifier, "password": password, **extra})
    assert r.status_code == 200, r.text
    ch = r.json()
    assert ch["otp_required"] is True
    with SessionLocal() as s:
        dest = s.get(OtpChallenge, ch["challenge_id"]).destination
    r = c.post("/auth/verify-otp", json={"challenge_id": ch["challenge_id"], "code": last_code(dest)})
    assert r.status_code == 200, r.text
    return r.json()


def auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---- registration ------------------------------------------------------------------------

def test_a_factory_exists_only_after_both_codes(client):
    f = form(1)
    r = client.post("/auth/register", json=f)
    assert r.status_code == 201
    body = r.json()
    assert body["email"]["destination"] == "o••••1@factory1.example"
    assert body["mobile"]["destination"] == "+91 ••••••3211" and body["email"]["dev_delivery"] is True
    rid = body["registration_id"]
    with SessionLocal() as s:
        assert s.scalar(select(Unit).where(Unit.unit_id.like("UNIT-%"))) is None  # nothing yet
    r = client.post("/auth/verify-email", json={"registration_id": rid, "code": last_code("owner1@factory1.example")})
    assert r.json() == {"registration_id": rid, "email_verified": True, "mobile_verified": False, "activated": False,
                        "factory_id": None, "factory_name": "Factory 1", "username": "owner1"}
    # no login before activation
    assert client.post("/auth/login", json={"identifier": "owner1", "password": PW}).status_code == 401
    r = client.post("/auth/verify-mobile", json={"registration_id": rid, "code": last_code("+919876543211")})
    assert r.json()["activated"] is True and r.json()["factory_id"] == "UNIT-001"


def test_each_factory_gets_its_own_id(client):
    assert register_factory(client, 1)["factory_id"] == "UNIT-001"
    assert register_factory(client, 2)["factory_id"] == "UNIT-002"


@pytest.mark.parametrize("over, field", [
    ({"username": "OWNER1"}, "username"),
    ({"email": "Owner1@Factory1.Example"}, "email"),
    ({"mobile": "+91-9876543211"}, "mobile"),
])
def test_duplicate_username_email_and_mobile_are_refused(client, over, field):
    register_factory(client, 1)
    r = client.post("/auth/register", json=form(2, **over))
    assert err(r) == (409, "DUPLICATE_REQUEST") and r.json()["error"]["details"]["field"] == field


def test_an_unverified_sign_up_holds_no_claim(client):
    first = client.post("/auth/register", json=form(1)).json()["registration_id"]
    second = client.post("/auth/register", json=form(1, factory_name="Second try")).json()["registration_id"]
    with SessionLocal() as s:
        assert s.get(PendingRegistration, first) is None and s.get(PendingRegistration, second) is not None


@pytest.mark.parametrize("over, field", [
    ({"email": "not-an-email"}, "email"),
    ({"mobile": "9876543210"}, "mobile"),  # no country code
    ({"username": "a"}, None),  # pydantic length
    ({"username": "bad name!"}, "username"),
    ({"password": "short1A", "confirm_password": "short1A"}, "password"),
    ({"password": "alllowercaseletters", "confirm_password": "alllowercaseletters"}, "password"),
    ({"password": "Owner1-Factory-9", "confirm_password": "Owner1-Factory-9"}, "password"),  # contains username
    ({"confirm_password": "Something-Else-1"}, "confirm_password"),
    ({"category": "spaceships"}, None),
    ({"address": "x"}, None),
])
def test_fields_are_validated(client, over, field):
    r = client.post("/auth/register", json=form(1, **over))
    assert r.status_code == 422, r.text
    if field:
        assert r.json()["error"]["details"]["field"] == field


# ---- codes -------------------------------------------------------------------------------

def test_wrong_codes_count_and_end_the_request(client):
    rid = client.post("/auth/register", json=form(1)).json()["registration_id"]
    right = last_code("owner1@factory1.example")
    wrong = "000000" if right != "000000" else "111111"
    for left in (4, 3, 2, 1):
        r = client.post("/auth/verify-email", json={"registration_id": rid, "code": wrong})
        assert err(r) == (422, "OTP_INVALID") and r.json()["error"]["details"]["attempts_left"] == left
    assert err(client.post("/auth/verify-email", json={"registration_id": rid, "code": wrong})) == (429, "TOO_MANY_ATTEMPTS")
    assert err(client.post("/auth/verify-email", json={"registration_id": rid, "code": right})) == (429, "TOO_MANY_ATTEMPTS")


def test_codes_expire_and_resend_has_a_cooldown(client, clock):
    body = client.post("/auth/register", json=form(1)).json()
    rid, ch = body["registration_id"], body["email"]["challenge_id"]
    old = last_code("owner1@factory1.example")
    r = client.post("/auth/resend-otp", json={"challenge_id": ch})
    assert err(r) == (429, "TOO_MANY_ATTEMPTS") and int(r.headers["Retry-After"]) > 0
    clock.advance(get_settings().OTP_TTL_SECONDS + 1)
    assert err(client.post("/auth/verify-email", json={"registration_id": rid, "code": old})) == (422, "OTP_EXPIRED")
    r = client.post("/auth/resend-otp", json={"challenge_id": ch})
    assert r.status_code == 200 and r.json()["resend_after"] > r.json()["expires_at"] - 600
    new = last_code("owner1@factory1.example")
    if new != old:
        assert err(client.post("/auth/verify-email", json={"registration_id": rid, "code": old})) == (422, "OTP_INVALID")
    assert client.post("/auth/verify-email", json={"registration_id": rid, "code": new}).json()["email_verified"]


def test_resends_are_capped(client, clock):
    ch = client.post("/auth/register", json=form(1)).json()["email"]["challenge_id"]
    for _ in range(get_settings().OTP_MAX_SENDS - 1):
        clock.advance(31)
        assert client.post("/auth/resend-otp", json={"challenge_id": ch}).status_code == 200
    clock.advance(31)
    assert err(client.post("/auth/resend-otp", json={"challenge_id": ch})) == (429, "TOO_MANY_ATTEMPTS")


def test_codes_are_stored_only_as_hashes(client):
    client.post("/auth/register", json=form(1))
    code = last_code("owner1@factory1.example")
    with SessionLocal() as s:
        rows = s.scalars(select(OtpChallenge)).all()
        pending = s.scalars(select(PendingRegistration)).one()
    assert rows and all(code not in r.code_hash and len(r.code_hash) == 64 for r in rows)
    assert PW not in pending.password_hash and pending.password_hash.startswith("$argon2")


# ---- login -------------------------------------------------------------------------------

def test_login_is_password_then_code_and_shows_the_factory(client):
    register_factory(client, 1)
    r = client.post("/auth/login", json={"identifier": "owner1", "password": "Wrong-Password-1"})
    assert err(r) == (401, "UNAUTHENTICATED")
    r = client.post("/auth/login", json={"identifier": "OWNER1@factory1.example", "password": PW})
    ch = r.json()
    assert ch["purpose"] == "login" and ch["channel"] == "email" and ch["other_channel"] == "sms"
    right = last_code("owner1@factory1.example")
    wrong = "999999" if right != "999999" else "888888"
    assert err(client.post("/auth/verify-otp", json={"challenge_id": ch["challenge_id"], "code": wrong})) == (422, "OTP_INVALID")
    tok = log_in(client, "owner1")
    assert tok["role"] == "owner" and tok["unit_id"] == "UNIT-001"
    me = client.get("/auth/me", headers=auth(tok["access_token"])).json()
    assert me["factory"] == {"factory_id": "UNIT-001", "factory_name": "Factory 1", "category": "textiles_garments",
                             "address": "Plot 1, Industrial Area, Peenya, Bengaluru", "owner_name": "Owner Number 1",
                             "username": "owner1", "email": "owner1@factory1.example", "mobile": "+919876543211"}


def test_the_code_can_go_by_sms_or_switch_channel(client, clock):
    register_factory(client, 1)
    ch = client.post("/auth/login", json={"identifier": "owner1", "password": PW, "channel": "sms"}).json()
    assert ch["channel"] == "sms" and ch["other_channel"] == "email"
    clock.advance(31)
    r = client.post("/auth/resend-otp", json={"challenge_id": ch["challenge_id"], "channel": "email"})
    assert r.json()["channel"] == "email"
    r = client.post("/auth/verify-otp", json={"challenge_id": ch["challenge_id"], "code": last_code("owner1@factory1.example")})
    assert r.status_code == 200 and r.json()["access_token"]


def test_the_unit_form_cannot_skip_the_code(client):
    register_factory(client, 1)
    r = client.post("/auth/login", json={"unit_id": "UNIT-001", "name": "owner1", "secret": PW})
    assert r.status_code == 200 and r.json()["otp_required"] is True and "access_token" not in r.json()


def test_remember_me_lasts_longer(client):
    register_factory(client, 1)
    short = log_in(client, "owner1")
    long = log_in(client, "owner1", remember_me=True)
    s = get_settings()
    assert short["expires_at"] - security.now() <= s.JWT_EXPIRE_MINUTES * 60
    assert long["expires_at"] - security.now() >= s.REMEMBER_ME_DAYS * 86400 - 5


def test_lockout_after_wrong_passwords_and_wrong_codes(client, clock):
    register_factory(client, 1)
    for _ in range(5):
        client.post("/auth/login", json={"identifier": "owner1", "password": "Wrong-Password-1"})
    r = client.post("/auth/login", json={"identifier": "owner1@factory1.example", "password": PW})  # email form too
    assert err(r) == (429, "TOO_MANY_ATTEMPTS")
    clock.advance(security.LOCKOUT_WINDOW_S + 1)
    # wrong codes count as well
    for _ in range(5):
        ch = client.post("/auth/login", json={"identifier": "owner1", "password": PW}).json()
        client.post("/auth/verify-otp", json={"challenge_id": ch["challenge_id"], "code": "000000"})
    assert err(client.post("/auth/login", json={"identifier": "owner1", "password": PW})) == (429, "TOO_MANY_ATTEMPTS")


def test_logout_ends_only_that_session(client):
    register_factory(client, 1)
    a, b = log_in(client, "owner1")["access_token"], log_in(client, "owner1")["access_token"]
    assert client.post("/auth/logout", headers=auth(a)).status_code == 200
    assert err(client.get("/auth/me", headers=auth(a))) == (401, "UNAUTHENTICATED")
    assert client.get("/auth/me", headers=auth(b)).status_code == 200


# ---- password recovery -------------------------------------------------------------------

def test_password_recovery_ends_every_session(client):
    register_factory(client, 1)
    old_session = log_in(client, "owner1")["access_token"]
    ch = client.post("/auth/forgot-password", json={"identifier": "owner1"}).json()
    assert ch["purpose"] == "reset" and ch["destination"] == "your registered email"
    grant = client.post("/auth/verify-otp", json={"challenge_id": ch["challenge_id"],
                                                   "code": last_code("owner1@factory1.example")}).json()
    token = grant["reset_token"]
    assert err(client.get("/auth/me", headers=auth(token))) == (401, "UNAUTHENTICATED")  # never a session
    weak = client.post("/auth/reset-password", json={"reset_token": token, "new_password": "weak", "confirm_password": "weak"})
    assert err(weak) == (422, "BAD_SHAPE")
    same = client.post("/auth/reset-password", json={"reset_token": token, "new_password": PW, "confirm_password": PW})
    assert err(same) == (422, "BAD_SHAPE")
    new = "Loom-Shuttle-77"
    r = client.post("/auth/reset-password", json={"reset_token": token, "new_password": new, "confirm_password": new})
    assert r.status_code == 200
    again = client.post("/auth/reset-password", json={"reset_token": token, "new_password": "Other-Pass-88", "confirm_password": "Other-Pass-88"})
    assert err(again) == (422, "OTP_EXPIRED")  # single use
    assert err(client.get("/auth/me", headers=auth(old_session))) == (401, "UNAUTHENTICATED")
    assert err(client.post("/auth/login", json={"identifier": "owner1", "password": PW})) == (401, "UNAUTHENTICATED")
    assert log_in(client, "owner1", password=new)["unit_id"] == "UNIT-001"


def test_recovery_answers_the_same_for_an_unknown_account(client):
    register_factory(client, 1)
    known = client.post("/auth/forgot-password", json={"identifier": "owner1"}).json()
    unknown = client.post("/auth/forgot-password", json={"identifier": "nobody@nowhere.example"}).json()
    assert set(known) == set(unknown)
    assert {k: v for k, v in known.items() if k not in ("challenge_id", "expires_at", "resend_after")} == \
           {k: v for k, v in unknown.items() if k not in ("challenge_id", "expires_at", "resend_after")}
    r = client.post("/auth/verify-otp", json={"challenge_id": unknown["challenge_id"], "code": "123456"})
    assert err(r) == (422, "OTP_INVALID")
    assert not [m for m in delivery.DEV_OUTBOX if "nowhere" in m.destination]


def test_recovery_requests_are_rate_limited(client):
    for _ in range(5):
        client.post("/auth/forgot-password", json={"identifier": "someone"})
    assert err(client.post("/auth/forgot-password", json={"identifier": "someone"})) == (429, "TOO_MANY_ATTEMPTS")


# ---- delivery ----------------------------------------------------------------------------

def test_production_never_falls_back_or_logs_a_code(client, monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "APP_ENV", "prod")
    caplog.set_level(logging.DEBUG)
    r = client.post("/auth/register", json=form(1))
    assert err(r) == (503, "OTP_DELIVERY_FAILED")
    assert delivery.DEV_OUTBOX == []
    with SessionLocal() as s:
        assert s.scalar(select(PendingRegistration)) is None  # nothing stored
    assert "DEV ONLY" not in caplog.text


def test_real_providers_get_the_code_and_the_log_does_not(client, monkeypatch, caplog):
    sent = {}
    monkeypatch.setattr(get_settings(), "SMTP_URL", "smtp://mail.example:587")
    monkeypatch.setattr(get_settings(), "SMS_PROVIDER", "webhook")
    monkeypatch.setattr(get_settings(), "SMS_WEBHOOK_URL", "https://sms.example/send")
    monkeypatch.setattr(delivery, "_send_email", lambda msg: sent.setdefault("email", msg))
    monkeypatch.setattr(delivery, "_send_webhook", lambda to, text: sent.setdefault("sms", (to, text)))
    caplog.set_level(logging.DEBUG)
    r = client.post("/auth/register", json=form(1))
    assert r.status_code == 201 and r.json()["email"]["dev_delivery"] is False
    msg = sent["email"]
    html = msg.get_body(("html",)).get_content()
    code = msg["Subject"].split()[-1]
    assert len(code) == 6 and " ".join(code) in html and "expires in 10 minutes" in html
    assert sent["sms"][0] == "+919876543211" and "Inspect Chain code" in sent["sms"][1]
    assert code not in caplog.text and delivery.DEV_OUTBOX == []


def test_a_failed_send_reports_without_the_code(client, monkeypatch, caplog):
    monkeypatch.setattr(get_settings(), "SMTP_URL", "smtp://mail.example:587")

    def down(msg):
        raise OSError("connection refused")
    monkeypatch.setattr(delivery, "_send_email", down)
    r = client.post("/auth/register", json=form(1))
    assert err(r) == (503, "OTP_DELIVERY_FAILED")


# ---- isolation between two registered factories --------------------------------------------

@pytest.fixture
def two_factories(client):
    register_factory(client, 1)
    register_factory(client, 2)
    a = log_in(client, "owner1")["access_token"]
    b = log_in(client, "owner2")["access_token"]
    pid = client.post("/products", json={"name": "Cotton towel"}, headers=auth(a)).json()["product_id"]
    return client, a, b, pid


def test_factory_b_cannot_see_or_change_factory_a(two_factories):
    c, a, b, pid = two_factories
    assert [p["product_id"] for p in c.get("/products", headers=auth(a)).json()] == [pid]
    assert c.get("/products", headers=auth(b)).json() == []
    assert err(c.get(f"/products/{pid}", headers=auth(b))) == (404, "NOT_FOUND")
    roi = {"x": 1, "y": 1, "w": 10, "h": 10, "ref_width": 100, "ref_height": 100}
    assert err(c.put(f"/products/{pid}/roi", json=roi, headers=auth(b))) == (404, "NOT_FOUND")
    assert err(c.post(f"/products/{pid}/roi/lock", headers=auth(b))) == (404, "NOT_FOUND")
    assert err(c.get(f"/products/{pid}/rule-sets", headers=auth(b))) == (404, "NOT_FOUND")
    assert err(c.post("/batches", json={"product_id": pid, "lot_id": "L", "size": 5}, headers=auth(b)))[0] == 404
    assert c.get("/auth/me", headers=auth(b)).json()["factory"]["factory_id"] == "UNIT-002"


def test_unit_id_cannot_be_chosen_by_the_client(two_factories):
    c, a, b, pid = two_factories
    r = c.post("/products", json={"name": "Sneaky", "unit_id": "UNIT-001"}, headers=auth(b))
    assert r.status_code == 422  # unknown fields are refused, never trusted
    mine = c.post("/products", json={"name": "Own"}, headers=auth(b)).json()["product_id"]
    assert err(c.get(f"/products/{mine}", headers=auth(a))) == (404, "NOT_FOUND")


def test_a_token_naming_another_factory_is_refused(two_factories):
    c, a, b, pid = two_factories
    claims = jwt.decode(b, options={"verify_signature": False})
    for forged in ({**claims, "unit": "UNIT-001"}, {**claims, "sub": "unit-001-owner"}, {**claims, "role": "buyer"}):
        tok = jwt.encode(forged, get_settings().JWT_SECRET, algorithm="HS256")  # even with the real key
        assert c.get(f"/products/{pid}", headers=auth(tok)).status_code in (401, 404)
        assert c.get("/products", headers=auth(tok)).status_code in (200, 401)
        if c.get("/products", headers=auth(tok)).status_code == 200:
            assert pid not in str(c.get("/products", headers=auth(tok)).json())
    other_key = jwt.encode({**claims, "unit": "UNIT-001"}, "not-the-key", algorithm="HS256")
    assert c.get("/products", headers=auth(other_key)).status_code == 401


def test_operators_of_a_registered_factory_stay_in_their_role(two_factories):
    c, a, b, pid = two_factories
    assert c.post("/auth/operators", json={"name": "ravi", "pin": "4321"}, headers=auth(a)).status_code == 201
    op = c.post("/auth/login", json={"unit_id": "UNIT-001", "name": "ravi", "secret": "4321"}).json()
    assert op["role"] == "operator"  # operators keep the PIN login, no code
    tok = op["access_token"]
    assert c.get(f"/products/{pid}", headers=auth(tok)).status_code == 200
    assert err(c.post("/products", json={"name": "x"}, headers=auth(tok))) == (403, "FORBIDDEN")
    assert err(c.post("/auth/operators", json={"name": "x", "pin": "1234"}, headers=auth(tok))) == (403, "FORBIDDEN")
    factory = c.get("/auth/me", headers=auth(tok)).json()["factory"]
    assert factory["factory_id"] == "UNIT-001" and factory["email"] is None and factory["mobile"] is None
    assert err(c.post("/auth/login", json={"unit_id": "UNIT-002", "name": "ravi", "secret": "4321"})) == (401, "UNAUTHENTICATED")
