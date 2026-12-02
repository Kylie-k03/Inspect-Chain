# Detector benchmark (P1 Task 2)

Run: `python scripts/bench_patchcore.py` (synthetic rig photos) or
`python scripts/bench_patchcore.py --data data/samples` (real photos, once Task 1 is done).
Re-run on the **demo laptop** before the demo and replace the table below.

## How the detector works

| Step | Choice | Why |
|---|---|---|
| Features | ResNet-18 (ImageNet weights) layer2 + layer3, 3×3 average pooling, layer3 upsampled to the layer2 grid | Mid-level texture features, CPU friendly; `wide_resnet50_2` (PatchCore paper default) via `VISION_BACKBONE` |
| Memory bank | Greedy k-center coreset, 10% of all good-sample patches | Keeps the bank small and covering; every row remembers its sample (for held-out calibration) |
| Score | Distance of each patch to its nearest bank row → map, bilinear upsample, Gaussian σ=4 → max over pixels **not** under glare | Glare can neither hide nor create a defect; >50% masked locks the scan |
| Frames | 1–3 frames per item, **median** score; the median frame's map gives regions and the evidence hashes | One rule for scans and calibration |
| Determinism | One image per forward pass | Batched convolutions round differently: the same photo must score the same whatever was sent with it |
| Severity | Map locates the defect; area = off-colour pixels inside it (`severity.py`, C-054) | The map is too coarse to measure size: "above PASS" over-stated areas by 17 points |
| Version | `pm-` + 12 hex of sha256(settings incl. backbone, input size, ROI, preprocessing + bank bytes + grid) | A bank changed on disk is refused (NO_MODEL) |

## Results: synthetic rig photos (2026-12-01)

Development laptop, 14 CPU threads, torch 2.5.1+cpu, ResNet-18 at 224 px, ROI 480×480.
20 setup good, 20 test good, 20 test defective (stains and tears, 25–55 px).

| Measure | Value |
|---|---|
| Fit + held-out calibration | 5.7 s (first run also downloads 45 MB of weights once) |
| Memory bank | 1568 × 384 (2.4 MB) |
| Thresholds | PASS ≤ 0.925055, UNSURE ≤ 1.220750 (held-out max 0.895486, median 0.316611) |
| Scan latency, 1 frame | median 78 ms, 95th percentile 85 ms |
| Scan latency, 3 frames | median 222 ms |
| AUROC good vs defective | 1.000 |
| Good items | 100% PASS |
| Defective items | 100% FAIL |

**Synthetic photos are easy**: these numbers show the pipeline works end to end and is fast
enough, not how well it detects real defects. Real accuracy comes from Task 10 on the real test
split (touched once), with the human baseline next to it.
