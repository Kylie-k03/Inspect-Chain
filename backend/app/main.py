"""FastAPI app factory. Owner: P2.

Run: python -m uvicorn backend.app.main:app --reload   (from the repository root)
"""

from __future__ import annotations

import importlib
import logging
import pkgutil
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from . import __version__
from . import api as api_pkg
from .config import get_settings
from .core.errors import DomainError
from .db.base import init_db
from .db.session import engine

log = logging.getLogger("inspect_chain")


def discover_routers() -> list[tuple[str, APIRouter]]:
    """Import every module in app/api and return the ones that define `router`."""
    found = []
    for info in sorted(pkgutil.iter_modules(api_pkg.__path__), key=lambda m: m.name):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"{api_pkg.__name__}.{info.name}")
        router = getattr(module, "router", None)
        if isinstance(router, APIRouter):
            found.append((info.name, router))
    return found


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.using_dev_jwt_secret and settings.APP_ENV != "test":
        log.warning("JWT_SECRET is empty: using an insecure development secret")
    settings.DATA_DIR.mkdir(parents=True, exist_ok=True)
    loaded = init_db(engine)
    log.info("models loaded: %s", ", ".join(loaded) or "none")
    log.info("stubs: %s", settings.stub_flags())
    if not settings.use_stub("vision") and settings.APP_ENV != "test":
        # load the detector's network now, in the background, so the first scan is not slow
        import threading

        from .core.switch import resolve

        threading.Thread(target=resolve("vision", "warm_up"), name="vision-warm-up", daemon=True).start()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Inspect Chain", version=__version__, lifespan=lifespan)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,  # bearer tokens, no cookies
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Authorization", "Content-Type"],
        expose_headers=["Content-Disposition", "Retry-After", "X-Demo-Mode"],
    )

    @app.middleware("http")
    async def _hardening_headers(request: Request, call_next):
        response = await call_next(request)
        h = response.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("Referrer-Policy", "no-referrer")
        h.setdefault("X-Frame-Options", "DENY")
        # never let a browser or proxy show a stale batch status (e.g. after sign-off)
        h.setdefault("Cache-Control", "no-store")
        if settings.DEMO_MODE:
            h["X-Demo-Mode"] = "true"
        return response

    @app.exception_handler(DomainError)
    async def _domain_error(_: Request, exc: DomainError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content={"error": exc.to_dict()},
                            headers=exc.headers)

    for _name, router in discover_routers():
        app.include_router(router)

    return app


app = create_app()
