"""Validate the self-collected dataset (P1 Task 1). Owner: P1.

    python scripts/check_split.py                          # data/samples/metadata.csv
    python scripts/check_split.py --metadata path/to/metadata.csv

Checks (errors fail the run, warnings are printed):
  * no item appears in both the setup set and the test set (LEAKAGE)
  * every file exists and opens as an image
  * labels are good/defect; splits are setup/test/limit/public/synthetic
  * defective items have a defect type and an area (% of the ROI); good items have neither
  * counts: setup good >= 20, test good >= 30, test defect >= 20 (Task 1 "done when")
  * each of setup and test uses ONE camera and ONE resolution (else calibration drifts)
  * warnings: file names not like P01-G-A-001.jpg, defect types without both limit samples,
    test rows without two annotators

CSV columns (see docs/metadata_template.csv):
  item_id, file, product, label, defect_type, defect_area_pct_roi, lighting, camera,
  captured_at, split, limit_kind, annotator1, annotator2, notes
`file` is relative to the CSV's folder.
"""

from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[1]
SPLITS = {"setup", "test", "limit", "public", "synthetic"}
LIMIT_KINDS = {"worst_acceptable", "least_unacceptable"}
NAME = re.compile(r"^P\d{2}-[GD]-[A-Z]-\d{3}\.(jpe?g|png)$", re.I)
DEFECT_TYPE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def check(metadata: Path, min_setup_good: int = 20, min_test_good: int = 30,
          min_test_defect: int = 20) -> Report:
    rep = Report()
    if not metadata.exists():
        rep.errors.append(f"{metadata} not found (copy docs/metadata_template.csv)")
        return rep
    with metadata.open(newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    base = metadata.parent
    ids_by_split: dict[str, set[str]] = defaultdict(set)
    cameras: dict[str, set[tuple[str, str]]] = defaultdict(set)
    limits: dict[str, set[str]] = defaultdict(set)
    defect_types: set[str] = set()

    for n, r in enumerate(rows, start=2):  # line numbers as in a spreadsheet
        where = f"line {n} ({r.get('file') or r.get('item_id') or '?'})"
        split, label = (r.get("split") or "").strip(), (r.get("label") or "").strip()
        if split not in SPLITS:
            rep.errors.append(f"{where}: split must be one of {sorted(SPLITS)}, got {split!r}")
            continue
        if label not in ("good", "defect"):
            rep.errors.append(f"{where}: label must be good or defect, got {label!r}")
        item = (r.get("item_id") or "").strip()
        if not item:
            rep.errors.append(f"{where}: item_id is empty")
        ids_by_split[split].add(item)

        dtype, area = (r.get("defect_type") or "").strip(), (r.get("defect_area_pct_roi") or "").strip()
        if label == "defect":
            if not DEFECT_TYPE.match(dtype):
                rep.errors.append(f"{where}: defect without a valid defect_type (lower-case, e.g. stain)")
            try:
                if not Decimal("0") < Decimal(area) <= Decimal("100"):
                    raise InvalidOperation
            except InvalidOperation:
                rep.errors.append(f"{where}: defect without a size: defect_area_pct_roi must be 0-100")
            defect_types.add(dtype)
        elif label == "good" and (dtype or area):
            rep.errors.append(f"{where}: a good item must not have a defect type or area")

        if split == "limit":
            kind = (r.get("limit_kind") or "").strip()
            if kind not in LIMIT_KINDS:
                rep.errors.append(f"{where}: limit samples need limit_kind {sorted(LIMIT_KINDS)}")
            limits[dtype].add(kind)

        rel = (r.get("file") or "").strip()
        path = base / rel
        img = cv2.imread(str(path)) if rel and path.is_file() else None
        if img is None:
            rep.errors.append(f"{where}: missing or unreadable image {rel!r}")
        else:
            cameras[split].add(((r.get("camera") or "?").strip(), f"{img.shape[1]}x{img.shape[0]}"))
        if rel and not NAME.match(Path(rel).name):
            rep.warnings.append(f"{where}: file name not like P01-G-A-001.jpg")
        if split == "test" and not ((r.get("annotator1") or "").strip() and (r.get("annotator2") or "").strip()):
            rep.warnings.append(f"{where}: test label should be agreed by two annotators")

    leak = (ids_by_split["setup"] & ids_by_split["test"]) - {""}
    if leak:
        rep.errors.append(f"LEAKAGE: item(s) in both setup and test: {sorted(leak)[:10]}")
    for split in ("setup", "test"):
        if len(cameras[split]) > 1:
            rep.errors.append(f"{split} mixes cameras or resolutions {sorted(cameras[split])}: "
                              "calibration will drift")
    for dtype in sorted(defect_types):
        missing = LIMIT_KINDS - limits.get(dtype, set())
        if missing:
            rep.warnings.append(f"defect type {dtype}: no limit sample for {sorted(missing)}")

    n = Counter(((r.get("split") or "").strip(), (r.get("label") or "").strip()) for r in rows)
    rep.counts = {"setup good": n[("setup", "good")], "test good": n[("test", "good")],
                  "test defect": n[("test", "defect")], "limit": sum(v for (s, _), v in n.items() if s == "limit")}
    for (key, need) in (("setup good", min_setup_good), ("test good", min_test_good),
                        ("test defect", min_test_defect)):
        if rep.counts[key] < need:
            rep.errors.append(f"only {rep.counts[key]} {key} photos (need at least {need})")
    return rep


def main() -> int:
    p = argparse.ArgumentParser(description="Validate the inspection dataset.")
    p.add_argument("--metadata", type=Path, default=ROOT / "data" / "samples" / "metadata.csv")
    args = p.parse_args()
    rep = check(args.metadata)
    print("counts:", ", ".join(f"{k} {v}" for k, v in rep.counts.items()) or "-")
    for w in rep.warnings:
        print("warning:", w)
    for e in rep.errors:
        print("ERROR:", e)
    print("dataset OK" if rep.ok else f"dataset NOT OK ({len(rep.errors)} error(s))")
    return 0 if rep.ok else 1


if __name__ == "__main__":
    sys.exit(main())
