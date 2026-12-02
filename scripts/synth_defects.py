"""Write a synthetic dataset in the real dataset's layout (P1 Task 10). Owner: P1.

    python scripts/synth_defects.py --out data/synth            # synthetic rig scenes
    python scripts/check_split.py --metadata data/synth/metadata.csv   # passes the same checker
    python scripts/eval.py --data data/synth                     # rehearse the evaluation

For rehearsing the pipeline before the real photos exist, and for sanity checks. Numbers from
synthetic photos are NEVER reported as accuracy: real accuracy comes from the real test split.

Writes <out>/setup/, <out>/test/, <out>/limit/, metadata.csv (docs/metadata_template.csv columns)
and capture.json (the rig's gray-card box and ROI, read by eval.py and bench_patchcore.py).
Defects: stains and tears in three sizes; defect_area_pct_roi is computed from the drawn shape.
Lighting B is the same items 15% darker.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

COLS = ["item_id", "file", "product", "label", "defect_type", "defect_area_pct_roi", "lighting", "camera",
        "captured_at", "split", "limit_kind", "annotator1", "annotator2", "notes"]
SIZES = {"small": 18, "medium": 32, "large": 55}


def defect_area_pct(kind: str, size: int, roi_w: int, roi_h: int) -> float:
    if kind == "stain":  # ellipse with axes size and 0.7 * size
        area = math.pi * size * 0.7 * size
    else:  # tear: a 5 px line, 3 * size long, 10 px drop
        area = math.hypot(3 * size, 10) * 5
    return 100.0 * area / (roi_w * roi_h)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "synth")
    ap.add_argument("--setup", type=int, default=20)
    ap.add_argument("--good", type=int, default=30)
    ap.add_argument("--bad", type=int, default=24)
    ap.add_argument("--lighting-b", action="store_true", help="also write every test item under lighting B")
    args = ap.parse_args()

    import cv2

    from backend.app.services.vision.testing import CARD, ROI, make_scene

    out: Path = args.out
    rows: list[dict] = []
    n = 0

    def write(split: str, label: str, img, lighting: str, seed: int, **extra) -> None:
        nonlocal n
        n += 1
        code = "G" if label == "good" else "D"
        rel = f"{split}/P01-{code}-{lighting}-{n:03d}.jpg"
        (out / split).mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(out / rel), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        row = dict.fromkeys(COLS, "")
        row.update(item_id=extra.pop("item_id", f"P01-{seed:05d}"), file=rel, product="P01", label=label,
                   lighting=lighting, camera="synthetic-960x720", captured_at="2026-12-01T00:00:00Z",
                   split=split, annotator1="synthetic", annotator2="synthetic", notes="synthetic scene")
        row.update(extra)
        rows.append(row)

    for i in range(args.setup):
        write("setup", "good", make_scene(seed=10_000 + i), "A", 10_000 + i)
    lights = ["A", "B"] if args.lighting_b else ["A"]
    for i in range(args.good):
        for light in lights:
            seed = 20_000 + i
            write("test", "good", make_scene(seed=seed, brightness=1.0 if light == "A" else 0.85), light, seed,
                  item_id=f"P01-{seed:05d}")
    kinds = ["stain", "tear"]
    for i in range(args.bad):
        kind = kinds[i % 2]
        size_name = list(SIZES)[(i // 2) % 3]
        size = SIZES[size_name]
        seed = 30_000 + i
        for light in lights:
            img = make_scene(seed=seed, defect=kind, defect_size=size, brightness=1.0 if light == "A" else 0.85)
            write("test", "defect", img, light, seed, item_id=f"P01-{seed:05d}", defect_type=kind,
                  defect_area_pct_roi=f"{defect_area_pct(kind, size, ROI.w, ROI.h):.3f}", notes=f"synthetic {size_name}")
    for j, (kind, size, limit) in enumerate([("stain", 24, "worst_acceptable"), ("stain", 30, "least_unacceptable"),
                                             ("tear", 14, "worst_acceptable"), ("tear", 20, "least_unacceptable")]):
        seed = 40_000 + j
        write("limit", "defect", make_scene(seed=seed, defect=kind, defect_size=size), "A", seed,
              defect_type=kind, defect_area_pct_roi=f"{defect_area_pct(kind, size, ROI.w, ROI.h):.3f}", limit_kind=limit)

    with (out / "metadata.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    (out / "capture.json").write_text(json.dumps({"card_box": list(CARD), "roi": ROI.model_dump()}, indent=2),
                                      encoding="utf-8")
    counts = {s: sum(r["split"] == s for r in rows) for s in ("setup", "test", "limit")}
    print(f"wrote {len(rows)} photos to {out} ({counts}); metadata.csv and capture.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
