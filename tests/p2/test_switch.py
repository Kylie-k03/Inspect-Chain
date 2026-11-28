"""The stub switch picks stub or real code per area and fails clearly when code is missing."""

from __future__ import annotations

import pytest

from backend.app import services
from backend.app.config import get_settings
from backend.app.core.errors import DomainError
from backend.app.core.switch import module_name, resolve
from backend.app.services import rules, trust


def test_flag_selects_module(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "USE_STUBS_TRUST", True)
    assert module_name("trust") == "backend.app.services.trust.stub"
    monkeypatch.setattr(s, "USE_STUBS_TRUST", False)
    assert module_name("trust") == "backend.app.services.trust.impl"


def test_capture_follows_the_vision_flag(monkeypatch):
    monkeypatch.setattr(get_settings(), "USE_STUBS_VISION", False)
    assert module_name("capture") == "backend.app.services.capture.impl"


def test_missing_module_gives_not_implemented(monkeypatch):
    # P1's vision stub has not shipped yet on Day 1: the call must fail clearly, not crash.
    with pytest.raises(DomainError) as e:
        resolve("vision", "no_such_function_anywhere", use_stub=False)
    assert e.value.code.value == "NOT_IMPLEMENTED"


def test_missing_function_gives_not_implemented():
    with pytest.raises(DomainError) as e:
        resolve("trust", "no_such_function", use_stub=True)
    assert e.value.code.value == "NOT_IMPLEMENTED"


def test_interface_routes_to_stub():
    from backend.app.schemas.rule_set import RuleSet
    from backend.app.services.trust import stub
    from tests.fixtures import draft, sha

    stub.contract_reset()
    assert len(trust.append_record("B-014", draft(), "idem-switch-1")) == 64
    empty = RuleSet(version="v1", provenance="buyer", source_sha256=sha("x"), rules=[])
    assert rules.apply(empty, "unknown", "0.000000", []).action == "flag"
    stub.contract_reset()


def test_switch_packages_import_without_heavy_dependencies():
    # Importing the interfaces must never pull in torch, anomalib or playwright.
    import sys

    for pkg in ("vision", "capture", "report"):
        __import__(f"backend.app.services.{pkg}")
    __import__("backend.app.agents")
    assert services is not None
    assert not {"torch", "anomalib", "playwright"} & set(sys.modules)
