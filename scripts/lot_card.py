"""Print lot cards (P1 Task 9). Owner: P1.

    python scripts/lot_card.py LOT-77 LOT-78 --out data/lot_cards

One PNG per lot: a QR code ("LOT:<code>") plus the code in large letters. Print it about
5 x 6 cm and keep it in the frame next to the item, outside the inspection region: each scan
then records whether the card matches the batch's lot (lot_card_match).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("lots", nargs="+")
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "lot_cards")
    args = ap.parse_args()

    import cv2

    from backend.app.services.vision.lotcard import card_image

    args.out.mkdir(parents=True, exist_ok=True)
    for lot in args.lots:
        path = args.out / f"{lot}.png"
        cv2.imwrite(str(path), card_image(lot))
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
