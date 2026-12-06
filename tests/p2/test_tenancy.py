"""Cross-unit isolation over EVERY route in the app, including routes P1 and P3 add later.

For each route and method, unit B's owner, operator and buyer call it with unit A's ids:
  * a route with path parameters must answer 404 (or 403 for a role the route does not allow,
    or 422), never 2xx: another unit's id must look exactly like an id that does not exist
  * a 2xx answer must not contain any of unit A's identifiers
  * nothing may answer 500
Every non-public route must also answer 401 without a token.

Adding a route with a new path parameter or a new required body field? The test fails and
names the parameter: add unit A's value for it to PATH_VALUES / BODY_VALUES below.
"""

from __future__ import annotations

import re

import pytest
from fastapi.routing import APIRoute
from pydantic import BaseModel

from backend.app.main import app

PUBLIC = {("GET", "/health"), ("POST", "/auth/login"),
          # factory accounts (C-059): sign-up, codes and recovery happen before a session exists
          ("POST", "/auth/register"), ("POST", "/auth/verify-email"), ("POST", "/auth/verify-mobile"),
          ("POST", "/auth/verify-otp"), ("POST", "/auth/resend-otp"), ("POST", "/auth/forgot-password"),
          ("POST", "/auth/reset-password")}

# unit A's identifiers, filled from the `world` fixture (tests/p2/conftest.py)
PATH_VALUES = {
    "batch_id": "batch_id", "serial_id": "serial_id", "jti": "jti", "user_id": "user_id",
    "product_id": "product_id", "unit_id": "unit_id", "rule_set_id": "rule_set_id",
    "defect_type": "defect_type", "limit_id": "limit_id", "sample_id": "sample_id",
    "approval_id": "approval_id",
}
# body fields: unit A's ids for id fields, harmless values for everything else
BODY_VALUES = {
    "batch_id": ("id", "batch_id"), "product_id": ("id", "product_id"),
    "serial_id": ("id", "serial_id"), "user_id": ("id", "user_id"), "unit_id": ("id", "unit_id"),
    "name": ("value", "tenancy-probe"), "pin": ("value", "9876"),
    "buyer_label": ("value", "probe"), "ttl_hours": ("value", 1),
    "reason": ("value", "tenancy probe"), "secret": ("value", "probe-secret"),
    "lot_id": ("value", "LOT-PROBE"), "size": ("value", 10),
    "x": ("value", 0), "y": ("value", 0), "w": ("value", 10), "h": ("value", 10),
    "ref_width": ("value", 100), "ref_height": ("value", 100),
    "password": ("value", "probe-password"), "buyer_email": ("value", "probe@example.com"),
    "kind": ("value", "note"), "details": ("value", {}), "action": ("value", "keep"),
    "idem_key": ("value", "tenancy-probe-key"),
    "provenance": ("value", "buyer"), "source_text": ("value", "probe spec"),
    "rules": ("value", [{"defect_type": "stain", "action": "reject",
                         "max_area_pct": "2.000000"}]),
    "decision": ("value", "accepted"),  # buyer portal outcome
    "description": ("value", "tenancy probe dispute"), "dispute_id": ("value", 1),
}
CALLERS = ["B_owner", "B_operator", "B_buyer"]
PARAM = re.compile(r"{(\w+)(?::[^}]*)?}")


def _routes() -> list[tuple[str, APIRoute]]:
    out = []
    for r in app.routes:
        if isinstance(r, APIRoute):
            for m in sorted(r.methods - {"HEAD"}):
                if (m, r.path) not in PUBLIC:
                    out.append((m, r))
    return out


ROUTES = _routes()
IDS = [f"{m} {r.path}" for m, r in ROUTES]


def _fill_path(route: APIRoute, ids: dict[str, str]) -> str:
    def repl(match: re.Match) -> str:
        name = match.group(1)
        if name not in PATH_VALUES:
            pytest.fail(f"{route.path}: add path parameter '{name}' to PATH_VALUES in "
                        f"tests/p2/test_tenancy.py")
        return ids[PATH_VALUES[name]]
    return PARAM.sub(repl, route.path)


def _body(route: APIRoute, ids: dict[str, str]) -> dict | None:
    params = route.dependant.body_params
    if len(params) != 1:
        return None  # no body, or form/multipart fields: probed without a body
    model = params[0].type_
    if not (isinstance(model, type) and issubclass(model, BaseModel)):
        return None
    body = {}
    for fname, field in model.model_fields.items():
        key = field.alias or fname
        if key in BODY_VALUES:
            kind, value = BODY_VALUES[key]
            body[key] = ids[value] if kind == "id" else value
        elif field.is_required():
            pytest.fail(f"{route.path}: add body field '{key}' to BODY_VALUES in "
                        f"tests/p2/test_tenancy.py")
    return body


def _a_markers(ids: dict[str, str]) -> list[str]:
    return [ids[k] for k in ("batch_id", "serial_id", "jti", "user_id", "owner_user_id",
                             "product_id", "unit_id", "rule_set_id", "limit_id")]


def test_the_route_list_is_not_empty():
    assert any(PARAM.search(r.path) for _, r in ROUTES), "no route with path parameters probed"


@pytest.mark.parametrize("method, route", ROUTES, ids=IDS)
def test_other_units_ids_never_leak(world, method, route):
    path = _fill_path(route, world.ids)
    body = _body(route, world.ids)
    has_params = bool(PARAM.search(route.path))
    markers = _a_markers(world.ids)

    for caller in CALLERS:
        r = world.client.request(method, path, json=body, headers=world.auth(caller))
        where = f"{caller} {method} {path} -> {r.status_code} {r.text[:200]}"
        assert r.status_code < 500, where
        assert r.status_code != 401, where  # the token itself is valid
        if has_params:
            assert r.status_code in (403, 404, 422), where
        if r.status_code == 403:  # wrong role, or a wrong re-entered password: neither reveals data
            assert r.json()["error"]["code"] in ("FORBIDDEN", "REAUTH_FAILED"), where
        if 200 <= r.status_code < 300:
            leaked = [m for m in markers if m in r.text]
            assert not leaked, f"{where}\nleaked unit A identifiers: {leaked}"


@pytest.mark.parametrize("method, route", ROUTES, ids=IDS)
def test_every_non_public_route_needs_a_token(world, method, route):
    r = world.client.request(method, _fill_path(route, world.ids), json=_body(route, world.ids))
    assert r.status_code == 401, f"{method} {route.path} -> {r.status_code}: missing auth?"
