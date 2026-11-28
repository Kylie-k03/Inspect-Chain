"""GET /health. Owner: P2."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from .. import __version__
from ..deps import AppSettings, DbSession

router = APIRouter(tags=["health"])


@router.get("/health")
def health(settings: AppSettings, db: DbSession) -> dict:
    db.execute(text("SELECT 1"))
    return {
        "status": "ok",
        "version": __version__,
        "env": settings.APP_ENV,
        "demo_mode": settings.DEMO_MODE,
        "stubs": settings.stub_flags(),
    }
