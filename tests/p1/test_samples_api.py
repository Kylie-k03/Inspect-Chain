"""P1 setup-sample and model routes, with the real vision service switched on."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.app.config import get_settings
from backend.app.main import app
from backend.app.services.vision import impl
from tests.p1.synth import jpeg, make_product, make_scene
from tests.p2.conftest import clock, world  # noqa: F401  (fixtures)


@pytest.fixture
def real_vision(monkeypatch, world):  # noqa: F811
    monkeypatch.setattr(get_settings(), "USE_STUBS_VISION", False)
    make_product("P-A", unit_id="U-A", input_size=128)  # unit A's product, synthetic rig settings
    return world


def _upload(client: TestClient, headers, product: str, img: bytes):
    return client.post(f"/products/{product}/samples", headers=headers,
                       files={"image": ("s.jpg", img, "image/jpeg")})


def test_owner_builds_a_model_from_samples(real_vision):
    w = real_vision
    h = w.auth("A_owner")
    for i in range(10):
        r = _upload(w.client, h, "P-A", jpeg(make_scene(seed=400 + i)))
        assert r.status_code == 201, r.text
    assert len([s for s in w.client.get("/products/P-A/samples", headers=h).json() if s["status"] == "active"]) == 11

    # the fixture's placeholder sample has no photo file: the build reports it, the owner removes it
    r = w.client.post("/products/P-A/model", headers=h)
    assert r.status_code == 422 and r.json()["error"]["code"] == "GATE_FAILED"
    assert w.client.post("/products/P-A/samples/S-A/decision", json={"action": "remove"}, headers=h).status_code == 200

    r = w.client.post("/products/P-A/model", headers=h)
    assert r.status_code == 200, r.text
    t = r.json()
    assert t["status"] == "provisional" and t["n_samples"] == 10
    models = w.client.get("/products/P-A/model", headers=w.auth("A_operator")).json()
    assert [m["model_version"] for m in models if m["is_current"]] == [t["model_version"]]
    assert impl.current_model("P-A")["model_version"] == t["model_version"]


def test_a_bad_sample_photo_gets_the_gate_message(real_vision):
    w = real_vision
    r = _upload(w.client, w.auth("A_owner"), "P-A", jpeg(make_scene(seed=1, hide_card=True)))
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "GATE_FAILED" and "Gray card" in err["details"]["messages"][0]


def test_other_units_and_operators_cannot_add_samples(real_vision):
    w = real_vision
    img = jpeg(make_scene(seed=2))
    assert _upload(w.client, w.auth("B_owner"), "P-A", img).status_code == 404
    assert _upload(w.client, w.auth("A_operator"), "P-A", img).status_code == 403


def test_with_the_stub_setup_routes_say_not_implemented(world):  # noqa: F811
    r = world.client.get("/products/P-A/samples", headers=world.auth("A_owner"))
    assert r.status_code == 501 and r.json()["error"]["code"] == "NOT_IMPLEMENTED"
    r = world.client.get("/products/P-A/samples/health", headers=world.auth("A_owner"))
    assert r.status_code == 200 and r.json() == []
