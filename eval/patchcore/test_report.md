# Development test, not independent: same 2 physical cups, wood background unseen in training.

**Run 1** (2026-12-12 08:29 UTC, logged in `test_runs.jsonl`). It used the frozen model
`pm-456bc3f7416e` and the frozen thresholds: PASS ≤ 2.988784, UNSURE ≤ 3.402667, method B,
"provisional, development only, fitted on the calibration defects". Nothing was changed after
this run.

The test images are the 13 files in `test_good` and 15 in `test_defect`. One defect image,
`12.51.40 AM (4)`, was excluded as a near-duplicate under the rule fixed before scoring, which
leaves 14 defect images. Per-image results are in `test_results.csv`, the figures in
`test_results.json`, and the score chart in `test_scores.svg`. The heatmap sheets are
`heatmaps_test_errors_unsure.jpg` (every escape, false reject and UNSURE) and
`heatmaps_test_all.jpg`.

## Outcomes

| | PASS | UNSURE | FAIL | Not inspected (gate) |
|---|---|---|---|---|
| good (13) | 10 | 0 | **2** | 1 (`item_found`: cup not found) |
| defect (14) | **3** | 6 | 5 | 0 |

- 3 crushed cups were marked PASS (escapes): 21%, 95% CI 8–48%.
- 2 good cups were marked FAIL (false rejects): 17%, 95% CI 5–45%.
- 6 images went to UNSURE.
- The gate rejected no crushed cup, so the crop is not an escape route in this test.

## Binary metrics

A crushed cup is a "positive". The one image the gate rejected is not counted, because it was
never inspected.

| | UNSURE counted as caught | UNSURE counted as missed |
|---|---|---|
| TP / FN / FP / TN | 11 / 3 / 2 / 10 | 5 / 9 / 2 / 10 |
| Accuracy | 0.808 | 0.577 |
| Precision | 0.846 | 0.714 |
| Recall (defect detection rate) | 0.786 | 0.357 |
| F1 | 0.815 | 0.476 |
| Specificity | 0.833 | 0.833 |
| False acceptance rate | 0.214 | 0.643 |
| False rejection rate | 0.167 | 0.167 |

The score alone gives ROC-AUC 0.833 and PR-AUC (average precision) 0.772. On calibration,
ROC-AUC was 0.964.

Inference time per image on a laptop CPU, including the gate, crop, network and heatmap file:
median 162 ms, mean 356 ms. The mean includes the first call's warm-up.

## By condition (from `tags.csv`)

| Group | good PASS / UNSURE / FAIL | defect PASS / UNSURE / FAIL |
|---|---|---|
| wood background (not in training) | 8 / 0 / 1 | 3 / 4 / 5 |
| cloth background | 2 / 0 / 1 | 0 / 2 / 0 |
| upright | 10 / 0 / 0 | 3 / 4 / 3 |
| lying on its side | 0 / 0 / 2 | 0 / 2 / 2 |
| dark exposure | 3 / 0 / 0 | 1 / 3 / 0 |

## What the errors are

- **Both false rejects are good cups lying on their side**, one on wood and one on cloth. The
  whole ribbed wall is hot (score 3.80 and 3.86). This is the pose shift already seen in
  calibration: setup_good has only 3 side-lying cups.
- **All 3 escapes are upright crushed cups with milder damage** than the calibration set
  (scores 2.74, 2.83 and 2.84): a dented or bent rim, not a collapsed cup. For two of them the
  peak is at the edge of the crop rather than on the dent.
- The test defects are therefore milder than the calibration defects. The calibration defects
  were all heavy crushes, so the thresholds were never fitted to damage this light.
- **The wood background was not the main problem.** Upright good cups on wood all passed
  (8 of 8 inspected).
- **The photo the gate rejected** is a good cup on wood (`12.51.40 AM (6)`): the crop found no
  cup. It would be sent back for a new photo, never passed.

## Limits

- Only 2 physical cups, which appear in every folder. These numbers are development figures,
  not an independent measurement.
- 27 test images, so the intervals are wide.
- One defect type, a crush. There are no stains, tears or small creases.
- The model sees one view per cup. Damage on the far side or the base can't be seen.
- No human baseline was collected, so nothing here compares the model with people.
