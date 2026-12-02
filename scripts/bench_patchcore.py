"""Benchmark the detector on this laptop (P1 Task 2). Owner: P1.

    python scripts/bench_patchcore.py                         # synthetic rig photos
    python scripts/bench_patchcore.py --backbone wide_resnet50_2
    python scripts/bench_patchcore.py --data data/samples      # real photos (metadata.csv)

Reports: fit time, per-scan latency (median and 95th percentile, one frame and three frames),
memory-bank size, held-out thresholds, and how well good and defective test items separate
(AUROC, and the share of each landing in PASS / UNSURE / FAIL). Paste the output into
docs/bench.md with the machine it ran on.

Real data: setup photos (split=setup, label=good) build the bank; test photos are scored once.
"""

from __future__ import annotations

import argparse
import csv
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def auroc(good: list[float], bad: list[float]) -> float:
    """Probability a random defective item scores above a random good one (ties count half)."""
    if not good or not bad:
        return float("nan")
    wins = sum((b > g) + 0.5 * (b == g) for b in bad for g in good)
    return wins / (len(good) * len(bad))


def synthetic(n_setup: int, n_good: int, n_bad: int):
    from backend.app.services.vision.testing import jpeg, make_scene

    setup = [jpeg(make_scene(seed=1000 + i)) for i in range(n_setup)]
    good = [jpeg(make_scene(seed=5000 + i)) for i in range(n_good)]
    bad = [jpeg(make_scene(seed=9000 + i, defect="stain" if i % 2 else "tear", defect_size=25 + (i % 4) * 10))
           for i in range(n_bad)]
    return setup, good, bad


def real(folder: Path):
    rows = list(csv.DictReader((folder / "metadata.csv").open(encoding="utf-8")))
    read = lambda r: (folder / r["file"]).read_bytes()  # noqa: E731
    setup = [read(r) for r in rows if r["split"] == "setup" and r["label"] == "good"]
    good = [read(r) for r in rows if r["split"] == "test" and r["label"] == "good"]
    bad = [read(r) for r in rows if r["split"] == "test" and r["label"] == "defect"]
    return setup, good, bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backbone", default="resnet18")
    ap.add_argument("--input-size", type=int, default=224)
    ap.add_argument("--data", type=Path, help="folder with metadata.csv (default: synthetic photos)")
    ap.add_argument("--setup", type=int, default=20)
    ap.add_argument("--good", type=int, default=20)
    ap.add_argument("--bad", type=int, default=20)
    args = ap.parse_args()

    os.environ["DATA_DIR"] = tempfile.mkdtemp(prefix="bench_")
    os.environ["VISION_BACKBONE"] = args.backbone
    os.environ.setdefault("APP_ENV", "test")

    import torch

    from backend.app.services.vision import calibration, impl
    from backend.app.services.vision.testing import ROI, make_product

    setup, good, bad = real(args.data) if args.data else synthetic(args.setup, args.good, args.bad)
    product = "P-BENCH"
    make_product(product, input_size=args.input_size)
    if args.data:  # real photos: the rig's capture.json (card box + ROI), else card search + full frame
        import json

        from backend.app.db.models_core import Product
        from backend.app.db.session import WriteSession

        cap_file = args.data / "capture.json"
        cap = json.loads(cap_file.read_text(encoding="utf-8")) if cap_file.exists() else {}
        with WriteSession.begin() as s:
            p = s.get(Product, product)
            cfg = {"input_size": args.input_size, **({"card_box": cap["card_box"]} if cap.get("card_box") else {})}
            p.capture_config_json = json.dumps(cfg)
            p.roi_json = json.dumps(cap["roi"]) if cap.get("roi") else None
    for f in setup:
        impl.add_sample("U-TEST", product, f, "bench")

    t0 = time.perf_counter()
    t = impl.train(product)
    fit_s = time.perf_counter() - t0
    row = impl._current_row(product)
    from backend.app.services.vision import store

    m = store.load(row.path)

    impl.detect([good[0]], product)  # warm-up
    lat1, lat3, gs, bs, skipped = [], [], [], [], 0
    for f in good + bad:
        s0 = time.perf_counter()
        r = impl.detect([f], product)
        lat1.append(time.perf_counter() - s0)
        if not r.ok:
            skipped += 1
            continue
        (gs if f in good else bs).append(float(r.score))
    for f in good[:5]:
        s0 = time.perf_counter()
        impl.detect([f, f, f], product)
        lat3.append(time.perf_counter() - s0)

    def bands(xs):
        b = [calibration.band(f"{x:.6f}", t.threshold_pass, t.threshold_unsure) for x in xs]
        return {k: f"{100 * b.count(k) / max(len(b), 1):.0f}%" for k in ("pass", "unsure", "fail")}

    p95 = lambda xs: sorted(xs)[max(0, int(round(0.95 * len(xs))) - 1)]  # noqa: E731
    print(f"machine            : {os.cpu_count()} CPU threads, torch {torch.__version__}, {torch.get_num_threads()} intra-op threads")
    print(f"data               : {'real ' + str(args.data) if args.data else 'synthetic'}; setup {len(setup)}, test good {len(good)}, test defect {len(bad)}")
    print(f"backbone / input   : {args.backbone} / {args.input_size}px; ROI {ROI.w}x{ROI.h} (synthetic)")
    print(f"fit + calibration  : {fit_s:.1f} s")
    print(f"memory bank        : {m.bank.memory.shape[0]} x {m.bank.memory.shape[1]} ({m.bank.memory.nbytes / 1e6:.1f} MB)")
    print(f"thresholds         : pass {t.threshold_pass}, unsure {t.threshold_unsure} (held-out max {t.heldout_max}, median {t.heldout_median})")
    print(f"scan latency 1 frame : median {statistics.median(lat1) * 1000:.0f} ms, p95 {p95(lat1) * 1000:.0f} ms")
    print(f"scan latency 3 frames: median {statistics.median(lat3) * 1000:.0f} ms")
    print(f"AUROC good vs defect : {auroc(gs, bs):.3f}")
    print(f"good items  -> {bands(gs)}")
    print(f"defects     -> {bands(bs)}")
    print(f"not scored (gate)    : {skipped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
