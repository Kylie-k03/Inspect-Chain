# Demo dry run (not part of the test, used for nothing else)

Frozen model `pm-456bc3f7416e`, PASS <= 2.988784, UNSURE <= 3.402667 (provisional, development only, fitted on the calibration defects). Photos: `dataset/demo_dryrun/`. Heatmaps: `heatmaps.jpg` (same order as below, grouped by folder, sorted by score). No record was created: scored with the vision service only.

| Folder | File | Verdict | Score | Gate |
|---|---|---|---|---|
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM (4).jpeg | PASS | 2.039070 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM (3).jpeg | PASS | 2.136485 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM (5).jpeg | PASS | 2.150318 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM (2).jpeg | PASS | 2.152893 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM (6).jpeg | PASS | 2.207160 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM (1).jpeg | PASS | 2.215004 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM.jpeg | PASS | 2.286265 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM (9).jpeg | PASS | 2.308675 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM (7).jpeg | PASS | 2.330214 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.05 PM (8).jpeg | PASS | 2.333669 | ok |
| good | WhatsApp Image 2026-12-12 at 2.22.04 PM.jpeg | PASS | 2.371023 | ok |
| side | WhatsApp Image 2026-12-12 at 2.27.09 PM.jpeg | UNSURE | 3.254604 | ok |
| side | WhatsApp Image 2026-12-12 at 2.27.10 PM (2).jpeg | FAIL | 3.437174 | ok |
| side | WhatsApp Image 2026-12-12 at 2.27.10 PM.jpeg | FAIL | 3.666591 | ok |
| side | WhatsApp Image 2026-12-12 at 2.27.10 PM (1).jpeg | FAIL | 3.717364 | ok |
| side | WhatsApp Image 2026-12-12 at 2.27.09 PM (1).jpeg | FAIL | 3.790782 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (10).jpeg | PASS | 2.864501 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (1).jpeg | PASS | 2.882670 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM.jpeg | PASS | 2.924327 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (9).jpeg | UNSURE | 3.174904 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (4).jpeg | UNSURE | 3.215772 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (2).jpeg | UNSURE | 3.305257 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (8).jpeg | FAIL | 3.433976 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (3).jpeg | FAIL | 3.473515 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (6).jpeg | FAIL | 3.523495 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (7).jpeg | FAIL | 3.523495 | ok |
| defect | WhatsApp Image 2026-12-12 at 2.23.44 PM (5).jpeg | FAIL | 3.563541 | ok |

- good: PASS 11

- side: UNSURE 1, FAIL 4

- defect: PASS 3, UNSURE 3, FAIL 5

## Notes (by eye, from `heatmaps.jpg`)

- **Upright good cups:** all 11 PASS (2.04–2.37). Their maps are low everywhere; most peaks
  are at the crop edge, on the cloth.
- **`defect/`:** the 3 that PASS (2.86–2.92) have mildly warped rims rather than a collapsed
  cup. The 3 UNSURE are also milder; the 5 FAIL are clearly crushed, and their peaks sit on the
  fold. This is the same pattern as the test escapes.
- **`side/`** mixes cups lying down:
  - 2 look like good cups in profile: 3.255 is UNSURE and 3.791 is FAIL, so a good cup gets
    flagged. That is the known pose weakness.
  - 3 look crushed (3.437, 3.667, 3.717) and are FAIL.
- **`defect/…2.23.44 PM (6).jpeg` and `(7).jpeg` are the same file** (identical SHA-256). In
  one batch, uploading both puts the batch on HOLD ("scan(s) reuse the photo of another scan").
  Use only one of them.
