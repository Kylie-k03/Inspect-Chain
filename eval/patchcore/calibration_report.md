# PatchCore on the paper-cup photos: Stage 2 (training and calibration)

**Development numbers, not independent.** Only 2 physical cups were photographed, one good and
one crushed, and both appear in every folder. All counts below are by image, not by cup.
There is one defect class, "deformed (heavy crush)", taken from the folder names. Stains,
tears and small creases are not represented, so nothing here says anything about them.

Files in `eval/patchcore/`:

- `model.json`: the model's settings and training images
- `calibration_scores.csv`: one row per image
- `calibration.json`: all figures on this page
- `calibration_scores.svg`: score strip chart
- `heatmaps_calibration.jpg`: heatmap sheet
- `crops_*.jpg`: what the network sees
- `tags.csv`: background, pose and exposure of each image, tagged by eye; exposure is computed
- `test_exclusions.json`: fixed before any test scoring

## Preprocessing (identical for training, calibration, test and live scans)

The steps run in this order, all through the app's own quality gate and `prepare()`:

1. Decode the photo; cv2 turns any EXIF rotation upright (none of these photos has an
   EXIF rotation).
2. Gray card off: no white-balance normalisation.
3. Crop the ROI, which is the whole 960 × 1280 frame.
4. Item crop (`cupcrop.py`, padding 10%, square).
5. No alignment, because the poses differ.
6. Mark glare: V ≥ 240 and S ≤ 40, in blobs of at least 0.05% of the crop.
7. No CLAHE.
8. Resize to 224 × 224 with INTER_AREA.
9. Convert to RGB float32 in [0, 1].
10. ImageNet normalisation, once, inside `to_tensor()`.

These settings are part of the model version. The gate limits for this product were set on
setup and calibration photos only:

- **Shadow check off** (`min_shadow_ratio` 0). It compares the darkest and brightest quarters
  of the crop, and a black cup with a white rim fails that by design: it failed 21 of 27 setup
  photos.
- **Sharpness limit 1** (the default is 60). The default rejected about half the photos,
  including correctly focused dark ones. The check is therefore effectively off for this
  product.

The crop found the cup in every setup and calibration photo: 0 of 27 setup, 0 of 30
calib_good and 0 of 28 calib_defect were rejected. Crushed cups were not rejected more often
than good ones.

## Training

| | |
|---|---|
| Images | 27 from `setup_good`. None was refused by the gate. The burst of near-identical shots is kept |
| Backbone | ResNet18 (ImageNet), layer2 + layer3, 3 × 3 average pooling, 28 × 28 patch grid |
| Input | 224 × 224 |
| Coreset | 0.10, seed 0, giving 2,117 rows × 384 dimensions (from 21,168 patches) |
| Training time | 8–12 s on CPU, including leave-one-out scoring |
| Model | `pm-456bc3f7416e`. Rebuilding gave the same version, so training is deterministic |
| Files | `data/patchcore_cups/memory_bank/CUP-01/pm-456bc3f7416e/`: `bank.npz` 3.3 MB, `samples.npz` 33.9 MB, `meta.json`. Gitignored; rebuild with `python scripts/patchcore_cups.py train --force` |

**Leave-one-out:** it is supported. `samples.npz` keeps every sample's full features, and
`calibration.heldout_scores` scores each sample against the bank minus its own rows. It is an
approximation, because the coreset is not rebuilt without that sample.

## Calibration scores

The 4 calib_good files that are byte-identical to setup photos are excluded. That leaves
26 good and 28 defect images, all of them inspected. Mean time per image is 92 ms on CPU,
including the gate, crop, network and heatmap file.

| | n | min | median | max |
|---|---|---|---|---|
| good | 26 | 1.840 | 2.489 | 3.399 |
| defect | 28 | 3.103 | 3.493 | 3.897 |

Overall AUROC is 0.964.

### By condition

| Group | n | median | max |
|---|---|---|---|
| good, upright (all on paper) | 19 | 2.330 | 3.134 |
| good, on its side (all on cloth) | 7 | 3.190 | 3.399 |
| defect, upright | 22 | 3.493 | 3.897 |
| defect, on its side | 6 | 3.514 | 3.635 |
| defect, dark exposure | 8 | 3.278 | 3.413 |
| defect, normal exposure | 20 | 3.602 | 3.897 |

- **The condition shift is about as big as the defect gap.** A good cup lying on its side
  scores +0.86 above an upright good cup. The gap between upright good cups and defects is
  1.16. Between side-lying good cups and defects it is only 0.32.
- **Within one pose the defects separate well:** AUROC 0.998 upright, 0.881 on its side.
- **Background and pose can't be separated for the good calibration cups.** Every one on cloth
  is lying on its side, and every one on paper is upright.
- **Dark photos of crushed cups score lowest.** They are the defects closest to the PASS limit.

### Heatmaps (`heatmaps_calibration.jpg`, fixed scale 1.5–4.0)

- On crushed cups, 26 of 28 peaks are away from the crop edge and, by eye, sit on the crush (folded rim, collapsed wall) in
  those images. Only 2 peaks are at the edge of the crop.
- On upright good cups the maps are low everywhere. 12 of 26 good cups have their peak at the
  crop edge, on the background or backdrop, at low values.
- On good cups lying on their side, the whole ribbed wall is warm: the pose is unfamiliar
  (setup_good has only 3 such cups). These are the highest-scoring good cups, and the ones
  that overlap the defects.
- Glare masking covered a median of 0.76% of the crop for both good and defect images, so it
  isn't hiding the defects.

## Threshold methods

How the scores map to outcomes: score ≤ PASS gives PASS; PASS < score ≤ UNSURE gives
UNSURE (a person decides); score > UNSURE gives FAIL.

| Method | PASS ≤ | UNSURE ≤ | Escapes (defect PASS) | Defect UNSURE / FAIL | False rejects (good FAIL) | Good UNSURE | UNSURE total |
|---|---|---|---|---|---|---|---|
| A. Existing rule (C-051, setup held-out max + margin) | 4.290 | 5.500 | **28 / 28** | 0 / 0 | 0 / 26 | 0 | 0 |
| B. Zero escapes on calibration (**optimistic**) | 2.989 | 3.403 | 0 / 28 | 9 / 19 | 0 / 26 | 6 | 15 |
| C. 95th percentile of good scores | 3.363 | 3.403 | 6 / 28 | 3 / 19 | 0 / 26 | 1 | 4 |

Leave-one-image-out estimates (refit without the image, then classify that image; 95%
Wilson intervals):

| Method | Escapes | False rejects | Defect UNSURE | Good UNSURE |
|---|---|---|---|---|
| B | 1 / 28 (0.6–17.7%) | 1 / 26 (0.7–18.9%) | 8 | 5 |
| C | 6 / 28 (10.2–39.5%) | 1 / 26 (0.7–18.9%) | 3 | 1 |

Notes:

- **A is unusable here.** One setup photo is the only cup lying in profile in setup_good.
  Scored without itself, it gets 4.17, and the max-based rule puts PASS above every defect.
- **B** is fitted on the same 28 defect images it is counted on, so its "0 escapes" is
  optimistic. Its leave-one-out estimate is 1 escape in 28, and both the escape and the false
  reject come from the overlap between side-lying good cups and dark crushed cups. Because only
  2 physical cups exist, leaving out one image is not leaving out one cup, so even this
  estimate is optimistic.
- **C** uses only good images, so its 6 escapes are not fitted to the defects. All 6 are dark
  or side-lying crushed cups.
- B and C both put UNSURE at the highest good calibration score, so no good calibration image
  is FAIL by construction.
- Both B and C sit inside a small, leaky dataset. Any choice should be confirmed on new photos
  of different cups.

## Frozen (Stage 3)

**Method B is frozen, labelled "provisional, development only, fitted on the calibration
defects."**

- Thresholds: PASS ≤ 2.988784, UNSURE ≤ 3.402667, model `pm-456bc3f7416e`.
- The file is `eval/patchcore/thresholds.json`. `freeze` refuses to run a second time.
- No tuning after this point. The test split is scored once with these values, and every run
  is logged in `test_runs.jsonl`.

## B2: stricter PASS limit for demo batches (post-hoc)

**Post-hoc, chosen after seeing development test and dry-run results; not an independent
measurement.** The official development-test results remain method B (`thresholds.json`,
`test_report.md`); nothing in them was changed or scored again.

- **Thresholds:** PASS ≤ 2.700000, UNSURE ≤ 3.402667. This is the same model, `pm-456bc3f7416e`,
  with the same preprocessing and crop. The file is `eval/patchcore/thresholds_b2.json`, and
  the label is "B2: stricter, post-hoc (chosen after the development test), not independently
  measured".
- **Method:** the PASS limit is set below every crushed-cup score seen in calibration, test and
  dry run (the lowest is 2.735), and was chosen after seeing those results. The UNSURE limit is
  method B's.
- **Cost on the stored scores:** UNSURE 19/54 calibration, 11/26 test and 7/27 dry run (method
  B: 15, 6 and 4). FAIL counts and false rejects are unchanged.
- **It says nothing about new cups:** a milder dent scoring below 2.70 would still pass.
- **Scope:** B2 supersedes B for new demo batches only. Batches already opened keep the
  thresholds they pinned.
