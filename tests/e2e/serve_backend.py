"""Backend for the browser end-to-end test (frontend/e2e/owner-flow.mjs). TEST ONLY. Owner: P2.

    python tests/e2e/serve_backend.py --port 8790 --data-dir <tmp> --origin http://localhost:4173

Runs the real app on a throwaway data folder, with:
  * fakes for vision.current_model / pending_scans (no camera or trained model here); the real
    report service builds the manifest at signing and the HTML report after it
  * test-only routes: POST /__e2e__/scans (stands in for the scan route) and GET /__e2e__/codes
    (the one-time codes the development fallback wrote instead of sending)
  * DEMO_MODE on, so the console's banner can be checked
  * a unit U-E2E with owner "owner" / "owner-pass-e2e"
Never import this from the app.
"""

# No `from __future__ import annotations` here: FastAPI must see the real class of the request
# model defined inside main(), not a string it cannot resolve.
import argparse
import os
import struct
import sys
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def write_png(path: Path, w: int, h: int) -> None:
    """A plain grey reference photo with a darker 'item' in the middle (no image library)."""
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            inside = w // 4 <= x < 3 * w // 4 and h // 4 <= y < 3 * h // 4
            v = 110 if inside else 200
            rows += bytes((v, v, v))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(bytes(rows), 9)) + chunk(b"IEND", b"")
    path.write_bytes(png)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8790)
    p.add_argument("--data-dir", required=True)
    p.add_argument("--origin", default="http://localhost:4173")
    args = p.parse_args()

    data = Path(args.data_dir)
    data.mkdir(parents=True, exist_ok=True)
    os.environ.update({"APP_ENV": "dev", "DATA_DIR": str(data), "DATABASE_URL": "",
                       "JWT_SECRET": "e2e-only-secret", "DEMO_MODE": "true",
                       "CORS_ORIGINS": args.origin,
                       # the real report (manifest at signing, HTML after it); no PDF printing here
                       "USE_STUBS_REPORT": "false", "REPORT_PDF": "false", "SMTP_URL": ""})
    sys.path.insert(0, str(ROOT))
    write_png(data / "reference.png", 800, 600)

    import uvicorn
    from fastapi import APIRouter
    from pydantic import BaseModel

    from backend.app.db.base import init_db
    from backend.app.db.seed import create_user, get_or_create_unit
    from backend.app.db.session import WriteSession, engine
    from backend.app.main import create_app
    from backend.app.services import vision
    from backend.app.services.trust.append import append_record
    from tests.fixtures import draft, sha

    # ---- fakes for the vision service (no camera, no trained model in this test) ----
    vision.current_model = lambda product_id: {"model_version": "pm-e2e", "threshold_pass": "0.410000",
                                               "threshold_unsure": "0.550000", "status": "provisional"}
    vision.pending_scans = lambda batch_id: []

    init_db(engine)
    with WriteSession.begin() as s:
        get_or_create_unit(s, "U-E2E", "End-to-end unit")
        create_user(s, "U-E2E", "owner", "owner", "owner-pass-e2e")

    app = create_app()
    test_router = APIRouter()

    class Scans(BaseModel):
        batch_id: str
        finals: list[str]

    @test_router.post("/__e2e__/scans")
    def add_scans(body: Scans) -> dict:
        for i, final in enumerate(body.finals):
            # like a real scan: the batch's pinned model, one photo per item, a typed FAIL
            fail = final == "fail"
            append_record(body.batch_id, draft(
                batch_id=body.batch_id, serial_id=f"{body.batch_id}-{i:04d}", operator_id="e2e-op",
                model_version="pm-e2e", image_sha256_full=sha(f"photo-{body.batch_id}-{i}"),
                ai_verdict=final, final_verdict=final, detector_score="0.720000" if fail else "0.300000",
                defect_type="stain" if fail else None, severity_pct="3.000000" if fail else "0.000000",
                rule_id="R-stain-v1" if fail else None, rule_result="reject" if fail else None),
                f"e2e-{body.batch_id}-{i}")
        return {"appended": len(body.finals)}

    @test_router.get("/__e2e__/codes")
    def codes() -> list:
        """The one-time codes the dev fallback 'sent' (APP_ENV=dev, no SMTP / SMS provider)."""
        from backend.app.services.auth.delivery import DEV_OUTBOX
        return [{"channel": m.channel, "destination": m.destination, "purpose": m.purpose, "code": m.code}
                for m in DEV_OUTBOX]

    app.include_router(test_router)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
