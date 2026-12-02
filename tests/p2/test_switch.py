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
    # Importing the interfaces (and the whole app) must never pull in torch, anomalib or
    # playwright. Checked in a fresh interpreter: other tests in this session load torch.
    import subprocess
    import sys
    from pathlib import Path

    code = ("import sys\n"
            "for pkg in ('vision', 'capture', 'report'):\n"
            "    __import__(f'backend.app.services.{pkg}')\n"
            "__import__('backend.app.agents')\n"
            "__import__('backend.app.main')\n"
            "print(sorted({'torch', 'torchvision', 'anomalib', 'playwright'} & set(sys.modules)))\n")
    root = Path(__file__).resolve().parents[2]
    out = subprocess.run([sys.executable, "-c", code], cwd=root, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip().splitlines()[-1] == "[]"
    assert services is not None
