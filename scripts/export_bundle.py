"""Export the signed bundle of a batch. Owner: P2.

    python scripts/export_bundle.py --batch B-014
    python scripts/export_bundle.py --batch B-014 --out some/dir

Writes bundle.json (load it in verifier/index.html) and bundle.zip. The bundle is verified
before it is written; a batch that does not verify is never exported.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.app.core.errors import DomainError  # noqa: E402
from backend.app.services.trust.bundle import export_bundle  # noqa: E402
from backend.app.services.trust.keys import format_fingerprint  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Export a signed batch bundle.")
    parser.add_argument("--batch", required=True)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    try:
        folder = export_bundle(args.batch, args.out)
    except DomainError as exc:
        print(f"not exported: {exc.code.value}: {exc.message}", file=sys.stderr)
        return 1
    import json

    b = json.loads((folder / "bundle.json").read_text(encoding="utf-8"))
    print(f"exported {args.batch} -> {folder}")
    print(f"  records {len(b['records'])}  root {b['signature']['covers']['root']}")
    print(f"  key fingerprint {format_fingerprint(b['signature']['fingerprint'])}")
    print("  open verifier/index.html and drop bundle.json on it")
    return 0


if __name__ == "__main__":
    sys.exit(main())
