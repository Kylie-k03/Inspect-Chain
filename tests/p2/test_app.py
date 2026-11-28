"""App factory, /health, DomainError mapping and configuration safety."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient

from backend.app.config import REPO_ROOT, Settings
from backend.app.core.errors import HTTP_STATUS, DomainError, ErrorCode
from backend.app.main import app, create_app


def test_health_answers_and_reports_stubs():
    with TestClient(app) as client:
        r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert set(body["stubs"]) == {"vision", "trust", "rules", "report", "agents"}


def test_domain_error_is_mapped_to_http():
    test_app = create_app()
    router = APIRouter()

    @router.get("/boom")
    def boom():
        raise DomainError("BATCH_LOCKED", "batch B-014 is signed", details={"batch": "B-014"})

    test_app.include_router(router)
    with TestClient(test_app) as client:
        r = client.get("/boom")
    assert r.status_code == 409
    assert r.json() == {"error": {"code": "BATCH_LOCKED", "message": "batch B-014 is signed",
                                  "details": {"batch": "B-014"}}}


def test_every_error_code_has_an_http_status():
    assert set(HTTP_STATUS) == set(ErrorCode)


def test_unknown_error_code_is_refused():
    with pytest.raises(ValueError):
        DomainError("MADE_UP_CODE")


def test_prod_requires_jwt_secret():
    with pytest.raises(ValueError, match="JWT_SECRET"):
        Settings(_env_file=None, APP_ENV="prod", JWT_SECRET="")


def test_dev_defaults_work_without_env_file():
    s = Settings(_env_file=None, APP_ENV="test", JWT_SECRET="", DATA_DIR=Path("./data"),
                 DATABASE_URL="")
    assert s.DATA_DIR == (REPO_ROOT / "data").resolve()
    assert s.DATABASE_URL.startswith("sqlite:///") and s.DATABASE_URL.endswith("inspect_chain.db")
    assert s.JWT_SECRET  # an insecure dev secret is filled in


def test_rescan_defaults_are_strings_not_floats():
    s = Settings(_env_file=None, APP_ENV="test")
    assert s.RESCAN_P0 == "0.030000" and s.RESCAN_ALPHA == "0.050000"
