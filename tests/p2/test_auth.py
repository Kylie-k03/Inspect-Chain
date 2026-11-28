"""Logins, tokens, role guards, lockout and buyer magic links. P2 Task 4."""

from __future__ import annotations

import jwt
import pytest

from backend.app.core import security
from backend.app.core.rbac import Principal, Role, get_or_404, scoped
from backend.app.core.errors import DomainError
from backend.app.db.models_core import Batch, Product, Scan
from backend.app.db.session import SessionLocal
from tests.p2.conftest import OP_PIN, OWNER_PW


def _code(r) -> str:
    return r.json()["error"]["code"]


def _login(w, unit, name, secret, ip_headers=None):
    return w.client.post("/auth/login", json={"unit_id": unit, "name": name, "secret": secret},
                         headers=ip_headers or {})


# ---- logins -------------------------------------------------------------------------------

def test_owner_password_and_operator_pin_logins(world):
    for who, role in (("A_owner", "owner"), ("A_operator", "operator")):
        me = world.client.get("/auth/me", headers=world.auth(who)).json()
        assert me["role"] == role and me["unit_id"] == "U-A" and me["batch_id"] is None


def test_bad_credentials_all_look_the_same(world):
    msgs = set()
    for unit, name, secret in (("U-A", "owner", "wrong-password"), ("U-A", "nobody", "x"),
                               ("U-X", "owner", OWNER_PW["U-A"]), ("U-B", "op", OP_PIN["U-A"])):
        r = _login(world, unit, name, secret)
        assert r.status_code == 401 and _code(r) == "UNAUTHENTICATED"
        assert r.headers["WWW-Authenticate"] == "Bearer"
        msgs.add(r.json()["error"]["message"])
    assert len(msgs) == 1  # no hint which part was wrong


def test_owner_cannot_log_in_with_a_pin_style_secret_of_operator(world):
    assert _login(world, "U-A", "owner", OP_PIN["U-A"]).status_code == 401


def test_deactivated_user_cannot_log_in_and_old_token_stops_working(world):
    r = world.client.post(f"/auth/users/{world.ids['user_id']}/deactivate",
                          headers=world.auth("A_owner"))
    assert r.status_code == 200 and r.json()["active"] is False
    assert _login(world, "U-A", "op", OP_PIN["U-A"]).status_code == 401
    assert world.client.get("/auth/me", headers=world.auth("A_operator")).status_code == 401


def test_owner_cannot_deactivate_themselves(world):
    r = world.client.post(f"/auth/users/{world.ids['owner_user_id']}/deactivate",
                          headers=world.auth("A_owner"))
    assert r.status_code == 409


# ---- lockout ------------------------------------------------------------------------------

def test_lockout_after_five_failures_even_with_right_secret(world, clock):
    for _ in range(security.LOCKOUT_MAX_FAILURES):
        assert _login(world, "U-A", "owner", "wrong-password").status_code == 401
    r = _login(world, "U-A", "owner", OWNER_PW["U-A"])
    assert r.status_code == 429 and _code(r) == "TOO_MANY_ATTEMPTS"
    assert int(r.headers["Retry-After"]) > 0
    clock.advance(security.LOCKOUT_WINDOW_S + 1)
    assert _login(world, "U-A", "owner", OWNER_PW["U-A"]).status_code == 200


def test_lockout_by_address_across_names(world):
    for i in range(security.LOCKOUT_MAX_FAILURES):
        _login(world, "U-A", f"guess-{i}", "1234")  # PIN spraying over many names
    assert _login(world, "U-B", "op", OP_PIN["U-B"]).status_code == 429


def test_lockout_is_per_name(world, monkeypatch):
    # failures on one name from another address do not lock a different name
    from backend.app.api import auth as auth_api
    monkeypatch.setattr(auth_api, "_client_ip", lambda request: "10.0.0.9")
    for _ in range(security.LOCKOUT_MAX_FAILURES):
        _login(world, "U-A", "owner", "wrong-password")
    monkeypatch.setattr(auth_api, "_client_ip", lambda request: "10.0.0.10")
    assert _login(world, "U-A", "op", OP_PIN["U-A"]).status_code == 200
    assert _login(world, "U-A", "owner", OWNER_PW["U-A"]).status_code == 429


# ---- tokens -------------------------------------------------------------------------------

@pytest.mark.parametrize("header", [None, "Bearer", "Bearer   ", "Basic abc", "Bearer not.a.jwt"])
def test_missing_or_malformed_token_is_401(world, header):
    headers = {"Authorization": header} if header is not None else {}
    r = world.client.get("/auth/me", headers=headers)
    assert r.status_code == 401 and _code(r) == "UNAUTHENTICATED"


def test_expired_session_token_is_401(world, clock):
    clock.advance(security.get_settings().JWT_EXPIRE_MINUTES * 60 + 1)
    assert world.client.get("/auth/me", headers=world.auth("A_owner")).status_code == 401


def test_token_signed_with_another_secret_is_401(world):
    claims = jwt.decode(world.tokens["A_owner"], options={"verify_signature": False})
    forged = jwt.encode(claims, "some-other-secret", algorithm="HS256")
    assert world.client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_role_claim_must_match_the_user_row(world):
    # A validly signed token that claims operator op is an owner is refused.
    token, _ = security.create_session_token("u-a-op", "U-A", "owner")
    assert world.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_session_token_cannot_claim_buyer_role(world):
    token, _ = security.create_session_token("u-a-op", "U-A", "buyer")
    assert world.client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_alg_none_is_refused(world):
    claims = jwt.decode(world.tokens["A_owner"], options={"verify_signature": False})
    unsigned = jwt.encode(claims, key=None, algorithm="none")
    assert world.client.get("/auth/me", headers={"Authorization": f"Bearer {unsigned}"}).status_code == 401


# ---- role guards --------------------------------------------------------------------------

@pytest.mark.parametrize("who", ["A_operator", "A_buyer"])
def test_owner_only_routes_refuse_other_roles(world, who):
    r = world.client.post("/auth/operators", json={"name": "new-op", "pin": "4444"},
                          headers=world.auth(who))
    assert r.status_code == 403 and _code(r) == "FORBIDDEN"


def test_owner_adds_operator_who_can_log_in(world):
    r = world.client.post("/auth/operators", json={"name": "new-op", "pin": "4444"},
                          headers=world.auth("A_owner"))
    assert r.status_code == 201 and r.json()["role"] == "operator"
    assert _login(world, "U-A", "new-op", "4444").status_code == 200


@pytest.mark.parametrize("pin", ["12", "abcd", "123456789", "١٢٣٤"])
def test_bad_pins_are_refused(world, pin):
    r = world.client.post("/auth/operators", json={"name": "x", "pin": pin},
                          headers=world.auth("A_owner"))
    assert r.status_code == 422


def test_duplicate_operator_name_in_a_unit_is_refused(world):
    r = world.client.post("/auth/operators", json={"name": "op", "pin": "4444"},
                          headers=world.auth("A_owner"))
    assert r.status_code == 409


def test_same_name_is_fine_in_another_unit(world):
    r = world.client.post("/auth/operators", json={"name": "only-in-b", "pin": "4444"},
                          headers=world.auth("B_owner"))
    assert r.status_code == 201


# ---- buyer links --------------------------------------------------------------------------

def test_buyer_link_is_bound_to_one_batch(world):
    me = world.client.get("/auth/me", headers=world.auth("A_buyer")).json()
    assert me == {"role": "buyer", "unit_id": "U-A", "user_id": None, "name": None,
                  "batch_id": "B-A"}


def test_buyer_link_only_for_signed_batches(world):
    r = world.client.post("/auth/buyer-links", json={"batch_id": "B-A-OPEN"},
                          headers=world.auth("A_owner"))
    assert r.status_code == 409 and _code(r) == "BAD_TRANSITION"


def test_buyer_link_for_another_units_batch_is_404(world):
    r = world.client.post("/auth/buyer-links", json={"batch_id": "B-A"},
                          headers=world.auth("B_owner"))
    assert r.status_code == 404 and _code(r) == "NOT_FOUND"


def test_revoked_link_stops_working(world):
    r = world.client.post(f"/auth/buyer-links/{world.ids['jti']}/revoke",
                          headers=world.auth("A_owner"))
    assert r.status_code == 200 and r.json()["revoked"] is True
    assert world.client.get("/auth/me", headers=world.auth("A_buyer")).status_code == 401


def test_expired_link_stops_working(world, clock):
    clock.advance(security.BUYER_LINK_DEFAULT_HOURS * 3600 + 1)
    assert world.client.get("/auth/me", headers=world.auth("A_buyer")).status_code == 401


def test_link_ttl_is_capped(world):
    r = world.client.post("/auth/buyer-links", json={"batch_id": "B-A", "ttl_hours": 24 * 31},
                          headers=world.auth("A_owner"))
    assert r.status_code == 422


def test_buyer_token_with_a_different_batch_claim_is_refused(world):
    claims = jwt.decode(world.tokens["A_buyer"], options={"verify_signature": False})
    claims["batch"] = "B-A2"
    forged = security._encode(claims)  # even correctly signed, it must match the link row
    assert world.client.get("/auth/me", headers={"Authorization": f"Bearer {forged}"}).status_code == 401


def test_link_list_shows_only_own_unit(world):
    a = world.client.get("/auth/buyer-links", headers=world.auth("A_owner")).json()
    b = world.client.get("/auth/buyer-links", headers=world.auth("B_owner")).json()
    assert {l["batch_id"] for l in a} == {"B-A"} and {l["batch_id"] for l in b} == {"B-B"}
    assert all(l["token"] is None for l in a)  # tokens are shown once, at creation


# ---- scoped() / get_or_404() --------------------------------------------------------------

def test_scoped_limits_staff_to_their_unit(world):
    owner_b = Principal(role=Role.OWNER, unit_id="U-B", user_id="u-b-owner")
    with SessionLocal() as s:
        assert {b.batch_id for b in s.scalars(scoped(Batch, owner_b))} == {"B-B"}
        with pytest.raises(DomainError) as e:
            get_or_404(s, Batch, "B-A", owner_b)
        assert e.value.code.value == "NOT_FOUND"


def test_scoped_limits_buyer_to_their_batch(world):
    buyer = Principal(role=Role.BUYER, unit_id="U-A", batch_id="B-A", jti="x")
    with SessionLocal() as s:
        assert [b.batch_id for b in s.scalars(scoped(Batch, buyer))] == ["B-A"]
        assert [r.serial_id for r in s.scalars(scoped(Scan, buyer))] == ["BA-0001"]
        assert list(s.scalars(scoped(Product, buyer))) == []  # unit-wide data is hidden
        with pytest.raises(DomainError):
            get_or_404(s, Batch, "B-A2", buyer)  # same unit, other batch


def test_scoped_refuses_tables_without_unit_id():
    class NotTenantData:
        pass

    with pytest.raises(TypeError):
        scoped(NotTenantData, Principal(role=Role.OWNER, unit_id="U-A"))
