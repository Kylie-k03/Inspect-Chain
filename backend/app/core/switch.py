"""Stub switch: chooses the stub or the real implementation of a service area at call time.

Owner: P2. Convention (see CONTEXT.md):
  * every switched package has `stub.py` (deterministic fake, exact contract shapes)
  * and `impl.py` (the real code, or a facade that re-exports it from other modules).

Resolution happens on every call, not at import time, so:
  * tests can flip a USE_STUBS_* flag with monkeypatch,
  * heavy imports (torch, anomalib, playwright) are only loaded when the real code is used,
  * a teammate's missing module gives a clear NOT_IMPLEMENTED error instead of an ImportError
    when the app starts.
"""

from __future__ import annotations

import importlib
from typing import Any, Callable

from ..config import StubArea, get_settings
from .errors import DomainError

# Area name -> (package path, owner). capture shares the vision flag.
AREAS: dict[str, tuple[str, StubArea, str]] = {
    "vision": ("backend.app.services.vision", "vision", "P1"),
    "capture": ("backend.app.services.capture", "vision", "P1"),
    "trust": ("backend.app.services.trust", "trust", "P2"),
    "rules": ("backend.app.services.rules", "rules", "P2"),
    "report": ("backend.app.services.report", "report", "P3"),
    "agents": ("backend.app.agents", "agents", "P3"),
}


def module_name(area: str, use_stub: bool | None = None) -> str:
    package, flag, _ = AREAS[area]
    if use_stub is None:
        use_stub = get_settings().use_stub(flag)
    return f"{package}.{'stub' if use_stub else 'impl'}"


def resolve(area: str, attr: str, use_stub: bool | None = None) -> Callable[..., Any]:
    """Return the function `attr` from the stub or real module of `area`."""
    name = module_name(area, use_stub)
    owner = AREAS[area][2]
    try:
        module = importlib.import_module(name)
    except ModuleNotFoundError as exc:
        if exc.name != name:  # a dependency inside the module is missing: surface it
            raise
        raise DomainError(
            "NOT_IMPLEMENTED",
            f"{name} has not shipped yet (owner {owner}). "
            f"Flip USE_STUBS_{AREAS[area][1].upper()} or wait for the module.",
        ) from exc
    try:
        return getattr(module, attr)
    except AttributeError as exc:
        raise DomainError(
            "NOT_IMPLEMENTED", f"{name}.{attr} is missing (owner {owner})."
        ) from exc
