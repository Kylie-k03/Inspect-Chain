"""P2 test fixtures: a two-unit world for auth and tenancy tests."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from fastapi.testclient import TestClient

from backend.app.core import security
from backend.app.db.models_core import LimitSample
from backend.app.db.models_vision import Approval, SetupSample
from backend.app.db.seed import create_user
from backend.app.db.session import WriteSession
from backend.app.main import app
from backend.app.services.trust import testing
from backend.app.services.trust.append import append_record
from tests.fixtures import draft

OWNER_PW = {"U-A": "owner-pass-aaaa", "U-B": "owner-pass-bbbb"}
OP_PIN = {"U-A": "1111", "U-B": "2222"}


@dataclass
class World:
    client: TestClient
    tokens: dict[str, str] = field(default_factory=dict)  # "A_owner", "B_operator", "A_buyer"...
    ids: dict[str, str] = field(default_factory=dict)  # unit A's identifiers, by kind

    def auth(self, who: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.tokens[who]}"}


class Clock:
    def __init__(self, start: float = 1_800_000_000.0) -> None:
        self.t = start

    def __call__(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(security, "_clock", c)
    return c


def _login(client: TestClient, unit: str, name: str, secret: str) -> str:
    r = client.post("/auth/login", json={"unit_id": unit, "name": name, "secret": secret})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


@pytest.fixture
def world(clock) -> World:
    testing.wipe()
    # Unit A: signed batch B-A (with a record), signed batch B-A2, open batch B-A-OPEN.
    # Unit B: signed batch B-B.
    for unit, product, batches in (("U-A", "P-A", ("B-A", "B-A2", "B-A-OPEN")),
                                   ("U-B", "P-B", ("B-B",))):
        for b in batches:
            testing.make_open_batch(b, unit_id=unit, product_id=product)
        with WriteSession.begin() as s:
            create_user(s, unit, "owner", "owner", OWNER_PW[unit])
            create_user(s, unit, "operator", "op", OP_PIN[unit])
    append_record("B-A", draft(batch_id="B-A", serial_id="BA-0001"), "idem-world-a")
    rule_set_a = testing.make_active_rule_set("P-A", unit_id="U-A")
    with WriteSession.begin() as s:
        s.add(LimitSample(limit_id="LS-A", unit_id="U-A", product_id="P-A", defect_type="stain",
                          kind="worst_acceptable", image_sha256="a" * 64, score="0.500000",
                          area_pct="1.500000", model_version="pm-3",
                          created_at="2026-11-26T09:00:00.000Z"))
        s.add(SetupSample(sample_id="S-A", unit_id="U-A", product_id="P-A", image_sha256="b" * 64,
                          path="setup_samples/U-A/P-A/missing", status="active", kept=False,
                          created_by="u-a-owner", created_at="2026-11-26T09:00:00.000Z"))
        s.add(Approval(approval_id="AP-A", unit_id="U-A", product_id="P-A", kind="add_sample", status="pending",
                       source="scan:BA-0001", created_at="2026-11-26T09:00:00.000Z",
                       payload_json='{"ai_verdict": "unsure", "path": "fullres/U-A/missing.jpg", "score": "0.500000", '
                                    '"serial_id": "BA-0001"}'))
    for b in ("B-A", "B-A2", "B-B"):
        testing.set_batch_status(b, "signed")

    with TestClient(app) as client:
        w = World(client=client)
        for unit in ("U-A", "U-B"):
            u = unit[-1]
            w.tokens[f"{u}_owner"] = _login(client, unit, "owner", OWNER_PW[unit])
            w.tokens[f"{u}_operator"] = _login(client, unit, "op", OP_PIN[unit])
            batch = "B-A" if u == "A" else "B-B"
            r = client.post("/auth/buyer-links", json={"batch_id": batch, "buyer_label": "QA"},
                            headers=w.auth(f"{u}_owner"))
            assert r.status_code == 201, r.text
            w.tokens[f"{u}_buyer"] = r.json()["token"]
            if u == "A":
                w.ids["jti"] = r.json()["jti"]
        w.ids.update({
            "unit_id": "U-A", "product_id": "P-A", "batch_id": "B-A", "serial_id": "BA-0001",
            "user_id": "u-a-op", "owner_user_id": "u-a-owner",
            "rule_set_id": rule_set_a, "defect_type": "stain", "limit_id": "LS-A", "sample_id": "S-A", "approval_id": "AP-A",
        })
        yield w
    testing.wipe()
