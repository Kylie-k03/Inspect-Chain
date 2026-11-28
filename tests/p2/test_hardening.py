"""Hardening checks over the whole app (P2 Task 10). They cover P1 and P3 routes too.

* every role-guarded route refuses every role it does not allow (403), found from the routes'
  own dependencies, so new routes are covered without editing this file
* the UI's action table matches what the server actually allows
* responses are never cached, carry basic security headers, and show demo mode
* no user-facing string uses the banned wording
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute

from backend.app import deps
from backend.app.config import get_settings
from backend.app.core.errors import DomainError
from backend.app.db.models_core import Batch
from backend.app.main import app
from backend.app.services import batches as batch_svc
from backend.app.services.trust import testing
from tests.p2.test_tenancy import PATH_VALUES, _body, _fill_path

ROOT = Path(__file__).resolve().parents[2]
BANNED = re.compile(r"\b(verified|certified|immutable|defect-free|guaranteed|fraud-proof)\b", re.I)


def _guard(annotated) -> object:
    return annotated.__metadata__[0].dependency


GUARDS = {
    _guard(deps.OwnerP): {"owner"},
    _guard(deps.OperatorP): {"operator"},
    _guard(deps.StaffP): {"owner", "operator"},
    _guard(deps.BuyerP): {"buyer"},
}


def _allowed_roles(route: APIRoute) -> set[str] | None:
    """Roles a route admits, from its dependency tree (None: any authenticated caller)."""
    found: list[set[str]] = []

    def walk(dep) -> None:
        for d in dep.dependencies:
            if d.call in GUARDS:
                found.append(GUARDS[d.call])
            walk(d)

    walk(route.dependant)
    return set.intersection(*found) if found else None


GUARDED = [(m, r) for r in app.routes if isinstance(r, APIRoute)
           for m in sorted(r.methods - {"HEAD"}) if _allowed_roles(r) is not None]


def test_role_guards_are_found():
    assert len(GUARDED) >= 20


@pytest.mark.parametrize("method, route", GUARDED, ids=[f"{m} {r.path}" for m, r in GUARDED])
def test_every_guarded_route_refuses_other_roles(world, method, route):
    path, body = _fill_path(route, world.ids), _body(route, world.ids)
    for role in {"owner", "operator", "buyer"} - _allowed_roles(route):
        r = world.client.request(method, path, json=body, headers=world.auth(f"A_{role}"))
        assert r.status_code == 403 and r.json()["error"]["code"] == "FORBIDDEN", \
            f"A_{role} {method} {path} -> {r.status_code}"


# ---- UI action table == server rules ------------------------------------------------------

TRANSITION_OF = {"complete": "complete", "reopen": "open", "sign": "signed"}


@pytest.mark.parametrize("status", ["open", "complete", "signed", "amended"])
def test_owner_actions_match_server_transitions(status):
    shown = set(batch_svc.allowed_actions(status, "owner"))
    for action, target in TRANSITION_OF.items():
        try:
            batch_svc.transition(Batch(status=status), target)
            server_allows = True
        except DomainError:
            server_allows = False
        assert (action in shown) == server_allows, (status, action)
    assert ("amend" in shown) == ("download" in shown) == (status in ("signed", "amended"))


@pytest.mark.parametrize("status", ["complete", "signed", "amended"])
def test_scanning_is_only_offered_on_open_batches(status):
    assert "scan" in batch_svc.allowed_actions("open", "operator")
    assert "scan" not in batch_svc.allowed_actions(status, "operator")


def test_batch_responses_carry_actions_for_the_callers_role(world):
    def actions(who):
        return world.client.get("/batches/B-A-OPEN", headers=world.auth(who)).json()["allowed_actions"]

    assert actions("A_owner") == ["complete"] and actions("A_operator") == ["scan"]
    testing.set_batch_status("B-A-OPEN", "complete")
    assert actions("A_owner") == ["reopen", "sign"] and actions("A_operator") == []


def test_ui_hidden_actions_are_still_refused_by_the_server(world):
    """The UI hides 'complete' on a signed batch; calling it anyway must fail."""
    for action in ("complete", "reopen"):
        r = world.client.post(f"/batches/B-A/{action}", headers=world.auth("A_owner"))
        assert r.status_code == 409


# ---- headers ------------------------------------------------------------------------------

def test_no_caching_and_security_headers_on_success_and_error(world):
    for r in (world.client.get("/batches/B-A", headers=world.auth("A_owner")),
              world.client.get("/batches/NOPE", headers=world.auth("A_owner")),
              world.client.get("/auth/me")):
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert "x-demo-mode" not in r.headers


def test_demo_mode_labels_every_response(world, monkeypatch):
    monkeypatch.setattr(get_settings(), "DEMO_MODE", True)
    r = world.client.get("/health")
    assert r.json()["demo_mode"] is True and r.headers["x-demo-mode"] == "true"
    assert world.client.get("/auth/me").headers["x-demo-mode"] == "true"


def test_cors_only_for_the_configured_frontend(world):
    ok = world.client.get("/health", headers={"Origin": "http://localhost:5173"})
    bad = world.client.get("/health", headers={"Origin": "https://evil.example"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert "access-control-allow-origin" not in bad.headers


# ---- wording ------------------------------------------------------------------------------

def _user_facing_python_strings(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                  and n.body and isinstance(n.body[0], ast.Expr)
                  and isinstance(getattr(n.body[0], "value", None), ast.Constant)}
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings]


def test_no_banned_wording_in_backend_messages():
    hits = {str(p.relative_to(ROOT)): s for p in (ROOT / "backend" / "app").rglob("*.py")
            for s in _user_facing_python_strings(p) if BANNED.search(s)}
    assert not hits, hits


def test_no_banned_wording_in_frontend_or_verifier():
    files = [p for d in ("frontend/src", "verifier/src") for p in (ROOT / d).rglob("*")
             if p.suffix in (".ts", ".tsx", ".js", ".html", ".css")]
    hits = {}
    for p in files:
        text = p.read_text(encoding="utf-8")
        # comments in code may explain the rule itself; strings and markup may not
        text = re.sub(r"//[^\n]*|/\*.*?\*/", "", text, flags=re.S)
        if m := BANNED.search(text):
            hits[str(p.relative_to(ROOT))] = m.group(0)
    assert not hits, hits
