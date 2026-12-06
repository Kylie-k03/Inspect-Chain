"""Seed the quality history: 11 months of signed SEEDED bundles for product P01, plus B-014.
Owner: P3. P3 Task 9.

    .venv\\Scripts\\python.exe scripts\\seed_history.py            build, sign, verify and import

The plan, records, chain and manifest come from backend/app/services/history/seed.py. The
signature is made HERE, outside backend/app, with the demo owner key of scripts/seed_demo.py:
inside the app only the sign-off route may use trust/signing.py (tests/p2/test_import_guard.py).
P2's helpers (sign_covers, demo_private_key, Bundle) are called, never edited.

Writes the bundles under DATA_DIR/history_seed/ (never into the repo) and imports each one with
history.import_bundle() into unit U-01, the unit scripts/seed_demo.py creates. Run seed_demo.py
first. Idempotent: running it again imports nothing new. Every row is labelled seeded; the
numbers are illustration values.
"""

from __future__ import annotations

import importlib.util
import json
import random
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.app.config import get_settings  # noqa: E402
from backend.app.schemas.batch_stats import BatchStats  # noqa: E402
from backend.app.schemas.bundle import Bundle, BundleManifest  # noqa: E402
from backend.app.services.history import seed  # noqa: E402
from backend.app.services.history.seed import SeedBundle  # noqa: E402
from backend.app.services.history.stats import build_stats  # noqa: E402
from backend.app.services.trust.bundle_verify import verify_bundle  # noqa: E402
from backend.app.services.trust.canonical import sha256_hex  # noqa: E402
from backend.app.services.trust.keys import fingerprint  # noqa: E402
from backend.app.services.trust.signing import demo_private_key, public_key_raw, sign_covers  # noqa: E402


def _seed_demo():
    spec = importlib.util.spec_from_file_location("seed_demo_for_history", REPO_ROOT / "scripts" / "seed_demo.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SEED_DEMO = _seed_demo()


def _owner_key():
    return demo_private_key(SEED_DEMO.OWNER_KEY_LABEL)


def demo_key_fingerprint() -> str:
    """The fingerprint of scripts/seed_demo.py's own owner key (never hard-coded)."""
    return fingerprint(public_key_raw(_owner_key()))


def _write(path: Path, bundle: dict[str, Any]) -> None:
    path.write_text(json.dumps(bundle, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                    encoding="utf-8", newline="\n")


def build_bundles(out_dir: Path) -> list[SeedBundle]:
    """Write every seeded history bundle, then B-014, to out_dir. Byte-identical on every run."""
    out_dir.mkdir(parents=True, exist_ok=True)
    rng, key, out = random.Random(seed.SEED + 1), _owner_key(), []
    for b in seed.plan():
        parts = seed.unsigned_parts(b, rng)
        signature = sign_covers(key, parts.covers, parts.signed_at)
        bundle = Bundle(manifest=BundleManifest(batch_id=b.batch_id, lot_id=b.lot_id, record_count=len(parts.records),
                                                key_fingerprint=signature.fingerprint, images_included=False),
                        records=parts.records, signature=signature, rules=b.rules,
                        report_manifest=parts.report_manifest, review=None, rescan_config=None)
        path = out_dir / f"{b.batch_id}.json"
        _write(path, bundle.model_dump(mode="json"))
        out.append(SeedBundle(b.batch_id, path, parts.root))
    demo = SEED_DEMO.build_all()
    path = out_dir / f"{seed.DEMO_BATCH}.json"
    _write(path, demo["bundle.json"])
    out.append(SeedBundle(seed.DEMO_BATCH, path, demo["expected.json"]["buyer_held_root"]))
    return out


def seed_rows(out_dir: Path) -> list[BatchStats]:
    """Verify every seeded bundle and build its row, without a database (eval/history)."""
    fp, rows = demo_key_fingerprint(), []
    for sb in build_bundles(out_dir):
        raw = sb.path.read_bytes()
        bundle = json.loads(raw)
        if not verify_bundle(bundle, buyer_root=sb.root, expected_fingerprint=fp).ok:
            raise RuntimeError(f"seeded bundle {sb.batch_id} does not verify")
        rows.append(build_stats(bundle, sha256_hex(raw)))
    return rows


def seed_history(unit_id: str = "U-01", created_by: str = "seed_history",
                 bundles: list[SeedBundle] | None = None) -> list[BatchStats]:
    """Build under DATA_DIR/history_seed/ (unless given) and import every bundle. Idempotent."""
    if bundles is None:
        bundles = build_bundles(get_settings().DATA_DIR / "history_seed")
    return seed.import_seeded(bundles, expected_fingerprint=demo_key_fingerprint(), unit_id=unit_id,
                              created_by=created_by)


def main() -> None:
    from backend.app.db.base import init_db
    from backend.app.db.session import engine

    init_db(engine)
    rows = seed_history()
    print(f"SEEDED quality history: {len(rows)} batch(es) imported or already present, "
          f"{sum(r.seeded for r in rows)} labelled seeded")
    print(f"  {rows[0].batch_id} .. {rows[-2].batch_id}, then {rows[-1].batch_id}")


if __name__ == "__main__":
    main()
