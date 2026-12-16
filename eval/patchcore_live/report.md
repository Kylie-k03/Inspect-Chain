# Development, live rig, not independent: same physical cups across sets

Product P-03 "Paper cup (live rig)": PatchCore trained on frames from the live camera rig
(iPhone Safari, conveyor mode), compared with the P-02 photos model on the same test frames.
All numbers below come from the files in this folder. Small sets of the same physical cups:
these are development results, not an independent measurement.

## Data

Source: `dataset/live_*`, exported from the app's stored scan frames (one representative frame per
scored scan; gate-rejected scans have no record and are not included). Labels come from the batch
lot code only, never from verdicts. All 77 frames: `source=live Back Dual Wide Camera 1080x1920`.
Checked against `dataset/live_export_manifest.json`: every file's sha256 is in the manifest under
its own folder, no exact duplicates within or across sets, no exclusions (`test_exclusions.json`).

| Set | Lot code | Batch | Frames | Role |
|---|---|---|---|---|
| live_setup_good | LIVE-SETUP-GOOD | B-006 | 30 | memory bank (training) |
| live_calib_good | live-calib-good | B-007 | 15 | thresholds |
| live_calib_defect | live-calib-defect | B-008 | 12 | thresholds |
| live_test_good | live-test-good | B-009 | 10 | test, scored once |
| live_test_defect | live-test-defect | B-010 | 10 | test, scored once |

## Model

`pm-598d99bc8423` (`model.json`): ResNet-18 (layer2+layer3), 224 px, coreset 0.10, seed 0, same
capture settings as P-02 (cup crop on, gray card off, align off, min_shadow_ratio 0, min_sharpness 1),
ROI = the whole 1080x1920 frame. 30 setup frames, 0 refused by the quality gate; memory bank
2352 x 384; training 20.2 s on CPU (including held-out scoring).

## Score distributions

| Set | n | min | median | max |
|---|---|---|---|---|
| setup good, held-out (leave-one-out) | 30 | 1.8001 | 2.0725 | 2.9811 |
| calibration good | 15 | 1.7251 | 2.0992 | 2.5428 |
| calibration crushed | 12 | 2.8407 | 3.1199 | 3.7400 |
| test good, P-03 | 10 | 2.0863 | 2.1452 | 2.3896 |
| test crushed, P-03 | 10 | 2.8390 | 3.3877 | 3.6381 |
| test good, P-02 model | 10 | 2.1779 | 2.3695 | 2.6560 |
| test crushed, P-02 model | 10 | 2.8754 | 3.3572 | 3.5299 |

Plots: `calibration_scores.svg`, `test_scores.svg`. Raw scores: `calibration_scores.csv`,
`test_results.csv`, `compare_p02.csv`.

## Thresholds (P-03)

Method B, the same rule and code as P-02 (`thresholds.json`): PASS limit just below the lowest
calibration crushed score, UNSURE upper limit at the highest calibration good score.
Label: **provisional, development only, fitted on the calibration defects.**

- PASS <= **2.691781**, UNSURE <= **2.691782**, FAIL above.
- The calibration classes do not overlap (good max 2.5428 < crushed min 2.8407), so the rule puts
  both limits at the midpoint and the **UNSURE band is 0.000001 wide**: in practice every P-03 item
  is PASS or FAIL. P-02 has a real band (2.988784 / 3.402667, B2 2.700000 / 3.402667) because its
  calibration classes overlapped.
- Calibration counts (fitted, optimistic): 15/15 good PASS, 12/12 crushed FAIL; leave-one-out the same.
- 3 of the 30 setup frames score above the PASS limit when held out (2.7487, 2.7718, 2.9811), so
  good items scoring FAIL in use is plausible with no UNSURE band to catch them.

## Test (run 1, logged once, no tuning afterwards)

`test_runs.jsonl`: run 1 at 2026-12-16T16:37:17Z, model `pm-598d99bc8423`, 20 frames, 0 excluded.
The P-02 rows score the same 20 frames with the P-02 model `pm-456bc3f7416e` on a scratch copy of
its work folder (`compare_p02.json`); P-02's own files were not written.

| Model / thresholds | Good: PASS / UNSURE / FAIL | Crushed: PASS / UNSURE / FAIL |
|---|---|---|
| P-03, method B (2.691781 / 2.691782) | 10 / 0 / 0 | 0 / 0 / 10 |
| P-02, method B (2.988784 / 3.402667) | 10 / 0 / 0 | 2 / 4 / 4 |
| P-02, B2 (2.700000 / 3.402667, active in the app) | 10 / 0 / 0 | 0 / 6 / 4 |

- P-03 margins on the test: highest good 2.3896 is 0.302 below PASS; lowest crushed 2.8390 is 0.147 above it.
- P-02 on these live frames scored all 10 good cups PASS (highest 2.6560, below B2's 2.700000). The
  earlier observation of good live cups scored UNSURE by P-02 is not reproduced on these 10 frames.
- P-02 escapes under method B: B-010-0002 (2.8754) and B-010-0007 (2.9725); both are UNSURE under B2.

Median CPU time per image (scoring, single frame): P-03 159.3 ms (test), 160.4 ms (calibration);
P-02 164.2 ms (same test frames).

## Heatmaps

- P-03 had **no test errors and no UNSURE items**, so there is no errors/UNSURE sheet for P-03.
  All 20 test frames: `heatmaps_test_all.jpg`. Calibration: `heatmaps_calibration.jpg`.
- P-02 on the same test frames (including its 2 escapes and 4-6 UNSURE): `heatmaps_p02_test.jpg`.
- Peak position: on good frames the highest anomaly is often at the crop edge, i.e. on the background
  (P-03 test 7/10, calibration 13/15; P-02 5/10); on crushed frames it is on the cup (0/10, 0/12 at the edge).

## Limits

- Same physical cups across setup, calibration and test, one rig, one session: not independent.
- Small sets (10 + 10 test frames): one item changes a rate by 10 points.
- Thresholds fitted on the calibration defects; no UNSURE band (see above).
- Scored one representative frame per item; the app's scan route combines its 2 frames per scan.
- Not installed in the app yet: P-03 install waits for the owner's go (backend stopped).

## Slide table

| | P-03 (live rig) | P-02 (photos), B2 |
|---|---|---|
| Trained on | 30 live frames | phone photos |
| Test good: PASS / UNSURE / FAIL | 10 / 0 / 0 | 10 / 0 / 0 |
| Test crushed: PASS / UNSURE / FAIL | 0 / 0 / 10 | 0 / 6 / 4 |
| Median CPU ms per image | 159.3 | 164.2 |
| Caveat | same cups across sets; thresholds provisional, fitted on calibration defects | same test frames |
