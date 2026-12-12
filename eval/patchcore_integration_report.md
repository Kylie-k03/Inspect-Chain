# PatchCore on the real paper-cup photos: integration report

This is a short summary. The details are in `eval/patchcore/`: `calibration_report.md`,
`test_report.md`, the CSV and JSON files, and the image sheets. Every number below is a
**development** figure: only 2 physical cups were used, and both appear in every folder.

## A. Data

| Folder | Images | Used | Notes |
|---|---|---|---|
| setup_good | 27 | 27 for training | Includes a burst of 6 near-identical shots, kept as is |
| calib_good | 30 | 26 | 4 excluded: byte-identical to setup photos |
| calib_defect | 28 | 28 | |
| test_good | 13 | 13 | 1 rejected by the gate (cup not found), so 12 inspected |
| test_defect | 15 | 14 | 1 near-duplicate excluded under the rule fixed before scoring |

- All photos are 960 × 1280 RGB JPEG with no EXIF rotation and no invalid files.
- There is no gray card in any photo.
- The background differs between folders: yellow cloth, brown paper, and a wooden table that
  appears only in the test folders.
- There is one defect class, "deformed (heavy crush)". Stains, tears and small creases are not
  represented.
- **Known leakage:** the same 2 cups appear in every folder.

## B. Model

- ResNet-18 (ImageNet weights) layer2 + layer3, input 224 × 224, coreset 0.10, seed 0.
- Memory bank of 2,117 × 384, trained in 8–12 s on CPU.
- Model `pm-456bc3f7416e`. Rebuilding gives the same version, so training is deterministic.
- The memory-bank files (`bank.npz`, `samples.npz`) are not in git. Rebuild them with
  `python scripts/patchcore_cups.py train --force`.
- Preprocessing (C-066) is the same for training, calibration, test and live scans:
  1. gray card off
  2. automatic cup crop, padding 10%, square
  3. no alignment
  4. glare mask
  5. resize to 224
  6. RGB float in [0, 1]
  7. ImageNet normalisation, once

## C. Calibration and thresholds

| | median score | range |
|---|---|---|
| Good (26) | 2.49 | 1.84–3.40 |
| Crushed (28) | 3.49 | 3.10–3.90 |

Calibration AUROC is 0.964.

- **Method B is frozen:** PASS ≤ 2.988784, UNSURE ≤ 3.402667.
- It is labelled **"provisional, development only, fitted on the calibration defects"**.
- On the calibration images it gives 0 escapes and 0 false rejects. This is optimistic,
  because the thresholds were fitted on these same images. Leaving one image out at a time
  gives 1 of 28 escapes and 1 of 26 false rejects.
- **The existing good-only rule (C-051) would pass every crushed cup here.**

## D. Test (run 1, once, nothing changed afterwards)

Title of the test report: **Development test, not independent: same 2 physical cups, wood
background unseen in training.**

| | PASS | UNSURE | FAIL | Not inspected |
|---|---|---|---|---|
| good (13) | 10 | 0 | 2 | 1 |
| crushed (14) | **3** | 6 | 5 | 0 |

| | UNSURE counted as caught | UNSURE counted as missed |
|---|---|---|
| Recall (defect detection rate) | 0.786 | 0.357 |
| Specificity | 0.833 | 0.833 |
| Precision | 0.846 | 0.714 |
| F1 | 0.815 | 0.476 |
| Accuracy | 0.808 | 0.577 |
| False acceptance rate | 0.214 | 0.643 |
| False rejection rate | 0.167 | 0.167 |

- ROC-AUC 0.833, PR-AUC 0.772. Median time per image is 162 ms on a laptop CPU.
- **Escapes (3):** upright cups with milder damage than anything in calibration.
- **False rejects (2):** good cups lying on their side. Only 3 setup photos show this pose.
- The wood background did not cause errors on upright cups.

**Limits:**

- One view per cup. Damage on the far side or the base can't be seen.
- No human baseline was collected.
- Do not read these numbers as the model's real-world accuracy.

## E. Integration

**How it connects.** The app's own vision service does the scoring (`USE_STUBS_VISION=false`).
Each batch pins its model and thresholds when it is opened. A scan then goes through the steps
below, all reused unchanged:

1. `POST /scans` runs the gate, the crop and the pinned model, and saves the heatmap.
2. The score is banded with the batch's pinned thresholds:
   - PASS is recorded at once.
   - UNSURE and FAIL wait for a person: pass or fail with a reason (UNSURE), or the defect
     type (FAIL).
3. The rule "deformed → reject" is applied.
4. The record goes into the hash chain with `trust.append_record`.
5. The owner completes and signs the batch.
6. The buyer's bundle is checked by the verifier ("Records Intact").

The model's verdict (`ai_verdict`) and the person's decision (`human_override`) are stored
separately in each record.

**Files changed.**

- Stage 2 and 3, commit `eb344da`:
  - `capture/config.py`, `capture/quality_gate.py`
  - `vision/cupcrop.py` (new), `vision/patchcore.py`, `vision/impl.py` (`apply_thresholds`)
  - `schemas/detection.py`
  - `scripts/patchcore_cups.py`
  - `CONTEXT.md` C-066 and C-067
- Stage 4:
  - `config.py` (`ALLOW_FILE_SCANS`)
  - `schemas/scan_request.py`, `services/scans.py`, `api/capture.py`
  - `vision/impl.py` (thresholds for another model → NO_MODEL)
  - `vision/store.py` (a corrupted bank → NO_MODEL, was a 500)
  - `frontend/src/operator/Operator.tsx`, `checks.ts`, `i18n.ts`
  - `scripts/patchcore_cups.py` (`install`, `dryrun`)
  - `tests/p1/test_patchcore_cups.py`
  - `.env.example`
  - `CONTEXT.md` C-068

**Operator screen.**

- The live checks already skip the card checks when the product has no card box.
- The new **"Upload a photo instead"** input (C-068) sends the file through exactly the same
  route. It appears only when `ALLOW_FILE_SCANS=true`.
- A record from an uploaded file has a `camera_id` starting with `source=file`, so the signed
  record shows it was not a live-camera frame.
- No record or bundle field was added, so the verifier and the proof layer are unchanged.
- While uploads are on, the screen doesn't capture automatically from the camera.
- The Hindi and Kannada screens show the new upload text in English for now.

**NO_MODEL, never a stub fallback.** The app answers `NO_MODEL` (HTTP 503) in each of these
cases:

- the model is missing
- its files are missing, changed, truncated or corrupted
- its thresholds belong to another model
- the install would rebuild a different model version (in that case nothing is activated)

## F. Tests

- **New** (`tests/p1/test_patchcore_cups.py`), 4 tests, all passing:
  1. The real cup model through the scan route: PASS, UNSURE and FAIL; the person's decisions
     are recorded; the chain checks out; sign; the bundle reports "Records Intact" (about 21 s)
  2. The stub switch picks the stub or the real code, and never falls back to the stub
  3. NO_MODEL on mismatched thresholds and on a corrupted bank
  4. Photo upload is refused unless switched on
- **Backend:** 1,527 tests, all passing except `test_pdf_is_printed_by_the_local_browser_and_served`.
  That test already failed before this work: no headless browser produced a PDF on this machine.
- **Frontend:** type check clean, 98 of 98 vitest tests pass.
- **Not run:** the browser end-to-end test (`make.ps1 e2e`), and any click-through of the UI.
  The full flow was exercised through the real HTTP API in test 1.

## G. Reproduce

```
pip install -r requirements.txt -r requirements-vision.txt
python scripts/patchcore_cups.py train --force     # setup_good only
python scripts/patchcore_cups.py calibrate         # calib_* only
python scripts/patchcore_cups.py test --again      # run 1 is the reported one; later runs are logged
python scripts/patchcore_cups.py install           # cup product + frozen model into unit U-01
```

Do not run `freeze` again. The thresholds are fixed in `eval/patchcore/thresholds.json`.

## H. B2: stricter PASS limit for demo batches (post-hoc)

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
- **Switching:** `python scripts/patchcore_cups.py apply-b2` installs B2 for the app's cup
  product, and `restore-b` switches back to method B. Both go through `apply_thresholds`, which
  answers NO_MODEL for another model's thresholds. The owner's batch page shows the label of the
  batch's pinned thresholds (C-070, display only, not signed).
