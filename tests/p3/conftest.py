"""P3 test guard: no P3 test may reach Lyzr.

Settings read the repo's .env, which may hold a real LYZR_API_KEY, so a test that reaches
agents/lyzr_client.py with the real agents switched on could make a paid call. For every test
in tests/p3:
  * LYZR_API_KEY is blanked, so call_lyzr() stops at "not configured" before any request;
  * httpx's real network transport raises, so even a test that sets a key cannot send.
Tests that need a reply install a fake lyzr_chat, or route httpx to a MockTransport (which does
not use the real transport). The opt-in live test calls monkeypatch.undo() to lift both.
"""

from __future__ import annotations

import httpx
import pytest

from backend.app.config import get_settings


@pytest.fixture(autouse=True)
def _no_lyzr_network(monkeypatch):
    def blocked(self, request):
        raise AssertionError(f"a P3 test tried to send a real HTTP request to {request.url.host}")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)
    monkeypatch.setattr(get_settings(), "LYZR_API_KEY", "")
