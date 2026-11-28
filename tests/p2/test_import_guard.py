"""Only the sign-off route may sign (P2 Task 8). Reads the source, so it also covers P1 and P3 code.

* `services/trust/signing.py` (the private key) may be imported only by trust/signoff.py.
* `services/trust/signoff.py` may be imported only by api/signoff.py and trust/impl.py.
* No other app module may call sign_batch / add_amendment / load_key / sign_covers.
scripts/ (seed_demo uses the demo key) and tests/ are outside the app and not checked.
"""

from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[2] / "backend" / "app"
TRUST = APP / "services" / "trust"

SIGNING_IMPORTERS = {TRUST / "signoff.py"}
SIGNOFF_IMPORTERS = {APP / "api" / "signoff.py", TRUST / "impl.py"}
SENSITIVE_CALLS = {"sign_batch", "add_amendment", "load_key", "sign_covers", "sign_bytes",
                   "generate_key"}
CALLERS_ALLOWED = {APP / "api" / "signoff.py", TRUST / "signoff.py", TRUST / "signing.py",
                   TRUST / "impl.py", TRUST / "stub.py", TRUST / "__init__.py"}


def _imports(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            names.add(mod)
            names.update(f"{mod}.{a.name}" if mod else a.name for a in node.names)
    return names


def _calls(tree: ast.AST) -> set[str]:
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            out.add(f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
    return out


def _sources():
    for path in APP.rglob("*.py"):
        yield path, ast.parse(path.read_text(encoding="utf-8"))


def test_private_key_module_is_imported_only_by_signoff():
    offenders = [p for p, tree in _sources() if p not in SIGNING_IMPORTERS and p != TRUST / "signing.py"
                 and any(n.endswith("signing") or ".signing." in n for n in _imports(tree))]
    assert not offenders, f"only trust/signoff.py may import trust/signing.py: {offenders}"


def test_signoff_module_is_imported_only_by_the_route():
    offenders = [p for p, tree in _sources() if p not in SIGNOFF_IMPORTERS and p != TRUST / "signoff.py"
                 and any(n.endswith("signoff") and "api" not in n for n in _imports(tree))]
    assert not offenders, f"only api/signoff.py may import trust/signoff.py: {offenders}"


def test_nobody_else_calls_signing_functions():
    offenders = {str(p.relative_to(APP)): sorted(_calls(tree) & SENSITIVE_CALLS)
                 for p, tree in _sources() if p not in CALLERS_ALLOWED and _calls(tree) & SENSITIVE_CALLS}
    assert not offenders, f"signing functions called outside the sign-off route: {offenders}"


def test_the_guard_sees_the_agents_folder():
    assert (APP / "agents" / "__init__.py") in {p for p, _ in _sources()}
