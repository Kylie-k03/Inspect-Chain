# Inspect Chain: submission overview

Tech4Bharat Hackathon, Problem 4.2 (Applied AI Systems).

## 1. Problem

Small factories inspect their products by eye. Defects are often found only at the buyer's end,
and the factory has no record that shows what it checked. It cannot prove its quality, so it
loses contracts.

## 2. What Inspect Chain does

Code computes every fact and decides every verdict and the dispatch decision. People decide
every UNSURE and FAIL item, every model change and every signature.

**Inspect.** The operator photographs each item.

1. **Capture quality gate.** The photo is checked before it is scored. If no cup is found
   ("Item not found"), the photo is sent back and never counted as PASS.
2. **Automatic cup crop** (`services/vision/cupcrop.py`).
3. **PatchCore** with a ResNet18 backbone, on CPU, gives an anomaly score and a heatmap.
4. **PASS / UNSURE / FAIL** from the calibrated thresholds, which the batch pins when it is
   opened.
5. **A person decides every UNSURE and FAIL:** pass or fail with a reason, and the defect type
   for a fail. The model's verdict (`ai_verdict`) and the person's decision (`human_override`)
   are stored separately.

**Learn.** When an operator passes an item the model flagged, its photo is proposed as a new
good sample. A new model or new thresholds become current only after the owner approves them,
and open batches keep the model they pinned. While photo uploads are on, building or
approving a new model for the frozen cup product is refused, so the frozen model can't be
replaced during the demo.

**Prove.**

- Every scan becomes a record in a hash chain.
- The owner signs the batch with the unit's Ed25519 key. Signing locks the batch, and a
  locked batch refuses new scans.
- The buyer gets a bundle. The verifier is one static page that works offline from disk. It
  shows "Records Intact", or names the altered record. An edit to the last record shows as a
  mismatch with the signed root.
- A PDF audit report carries a QR code. It opens the verifier with the signed root and the key
  fingerprint already filled in.

**Batch reviewer (Lyzr).**

- On a completed batch, the reviewer explains the batch from computed facts only. No images
  are sent.
- Every number and identifier in its text must appear in those facts (number guard), and
  banned words are refused. If either check fails, or Lyzr is unavailable, a template written
  from the rule checks is used instead.
- The dispatch decision (READY / HOLD / RE-INSPECT) is computed in code. The agent's own
  recommendation is only shown beside it.

## 3. What is built and checked

Who built what: **A** = detection, capture, operator screen. **B** = proof-layer checks,
report, dashboard reviewer, Lyzr setup.

| Feature | By | Status | Evidence |
|---|---|---|---|
| Real model in the scan route | A | Built and tested | `tests/p1/test_patchcore_cups.py`: `test_real_cup_model_scan_review_record_and_verify` |
| Photo upload; records marked `source=file` | A | Built and tested. Off by default (`ALLOW_FILE_SCANS`) | `test_file_upload_is_refused_unless_switched_on`; uploads listed in the report (`services/report/builder.py`) |
| `NO_MODEL` error, never a stub fallback | A | Built and tested | `test_no_model_when_model_files_or_thresholds_do_not_match`, `test_stub_switch_picks_stub_or_real_and_never_falls_back` |
| Frozen model can't be replaced while uploads are on | A | Built and tested | `test_build_model_is_blocked_for_frozen_thresholds_while_uploads_are_on` |
| Review queue: UNSURE and FAIL wait for a person; a batch can't be completed while any wait | A | Built and tested | `tests/p1/test_scans.py`: `test_unsure_needs_a_decision_and_a_reason`; `tests/p2/test_batches.py`: `test_complete_blocked_by_pending_scans_then_allowed` |
| Sign and lock; a locked batch refuses new scans | B | Built and tested | `tests/p2/test_signoff.py`: `test_sign_locks_the_batch_and_the_signature_verifies`; `tests/p1/test_scans.py`: `test_only_live_camera_frames_and_open_batches` (`BATCH_LOCKED`) |
| Bundle, offline verifier, tamper check | B | Built and tested | `tests/p2/test_verifier.py`: `test_edited_copy_fails_at_the_right_record`, `test_a_tampered_database_is_never_exported`; `verifier/tests/verify.test.mjs` |
| PDF audit report with QR code | B | Built and tested | `tests/p3/test_report_sections.py`: `test_pdf_is_printed_by_the_local_browser_and_served`; `tests/p3/test_report_builder.py`: `test_qr_link_follows_c044_with_the_signed_root_and_fingerprint` |
| Batch reviewer on the owner dashboard | B | Built | `frontend/src/owner/Dashboard.tsx` ("Run batch review"), `frontend/src/owner/owner.test.tsx` |
| Reviewer number guard and template fallback | B | Built and tested against a fake Lyzr | `tests/p3/test_batch_review.py`: `test_an_invented_number_gives_the_template`, `test_a_banned_word_gives_the_template` |
| Live Lyzr review | B | Not measured: no log of a live run is in the repo | `backend/app/agents/batch_review.py` |
| Test suites | A, B | Backend: 1,527 passed, 1 skipped, 0 failed. Frontend: 98 of 98 passed | `.\make.ps1 test`, `.\make.ps1 web-test` |

Test counts were taken on 2026-12-12 on branch `patchcore-real-data`, before B's latest commit
(the dashboard reviewer) was merged. The backend run used the default Lyzr settings. With a
filled-in `.env`, two tests in `tests/p3/test_lyzr_client.py` fail, because they check the
default budget settings and a test agent ID.

## 4. Results

**Development test, not independent: same 2 physical cups.** Both cups appear in the training,
calibration and test photos. Counts are by photo. Sources: `eval/patchcore/test_report.md` and
`eval/patchcore/calibration_report.md`.

**Thresholds.** Method B, "zero escapes on calibration": PASS ≤ 2.988784, UNSURE ≤ 3.402667,
model `pm-456bc3f7416e`. It is **provisional, development only, fitted on the calibration
defects**.

- On the calibration photos it gives 0 escapes out of 28 and 0 false rejects out of 26. This is
  optimistic, because the thresholds were fitted on those same photos.
- Leaving one image out at a time gives 1 of 28 escapes (95% interval 0.6–17.7%) and 1 of 26
  false rejects (0.7–18.9%). Even this is optimistic: leaving out one image is not leaving out
  one cup.
- The default good-only rule would have passed all 28 crushed calibration cups.

| Calibration | n | Median score | Range |
|---|---|---|---|
| Good | 26 | 2.489 | 1.840–3.399 |
| Crushed | 28 | 3.493 | 3.103–3.897 |

**Test run 1.** Run once with the frozen model and thresholds; nothing was changed afterwards.
One of the 15 crushed-cup photos was excluded as a near-duplicate, under a rule fixed before
scoring.

| | PASS | UNSURE | FAIL | Not inspected |
|---|---|---|---|---|
| Good (13) | 10 | 0 | 2 | 1 |
| Crushed (14) | 3 | 6 | 5 | 0 |

- **11 of 14 crushed cups stopped:** 5 FAIL, plus 6 sent to human review.
- **3 missed:** upright cups with milder damage than anything in calibration (scores 2.74,
  2.83 and 2.84).
- **2 good cups lying on their side were rejected** (3.80 and 3.86). Only 3 setup photos show
  that pose.
- **1 good photo was not inspected:** the crop found no cup, so the photo goes back to the
  operator and is never passed.
- ROC-AUC 0.833 and PR-AUC 0.772 from the score alone. The calibration AUROC was 0.964.
- Median time per photo is 162 ms on a laptop CPU, including the gate, crop, network and
  heatmap.
- Human baseline: not measured.

## 5. How to run

You need Python 3.11 and Node 20 or newer. Run these in PowerShell from the repository folder.

```
.\make.ps1 install
.\make.ps1 install-vision
.\make.ps1 install-report
.\make.ps1 web-install
```

**Model files are not in git** (`bank.npz` and `samples.npz` are ignored); the photos in
`dataset/` are. On a fresh database:

```
python scripts/seed_demo.py                                  # demo unit U-01 and its logins
.\.venv\Scripts\python scripts\patchcore_cups.py install     # rebuilds pm-456bc3f7416e and installs the paper cup (P-02)
python scripts/patchcore_cups.py train --force               # optional: the copy the reports in eval/patchcore/ use
```

`install` refuses to activate a model unless it rebuilds exactly the frozen version.

**Backend, terminal 1.** This runs real vision with photo upload and the live agent:

```
$env:USE_STUBS_VISION="false"; $env:USE_STUBS_TRUST="false"; $env:USE_STUBS_RULES="false"; $env:USE_STUBS_REPORT="false"; $env:USE_STUBS_AGENTS="false"; $env:ALLOW_FILE_SCANS="true"
.\make.ps1 dev
```

Check http://localhost:8000/health: the `stubs` list must show `vision: false`.

**Lyzr keys go in `.env` only.** Copy `.env.example` to `.env` and fill in `LYZR_API_KEY`,
`LYZR_BASE_URL` and `LYZR_AGENT_ID_REVIEW`. Keep `DEMO_MODE=false` for live calls. Without the
keys, the reviewer uses the template.

**Frontend, terminal 2:** run `.\make.ps1 web-dev`, then open http://localhost:5173.

**Logins** (demo only): use the **Operator login** tab with unit code `U-01`. The owner is
`owner` / `demo-owner-pass`; the operator is `op1` / `1234`.

**More detail:**

- [eval/patchcore/demo_runbook.md](eval/patchcore/demo_runbook.md): the click order, what
  not to press, and backup and restore
- `docs/lyzr_setup.md`: Lyzr setup, from B

## 6. Honest limits

- **One defect type:** heavy crush. Stains, tears and small creases aren't covered.
- **Only 2 physical cups** in every set, so all results are development figures.
- **One camera view:** damage on the far side or the base can't be seen.
- **No gray card**, and the sharpness and shadow checks are effectively off for the cup.
- **Mixed backgrounds and poses:** good cups lying on their side score close to crushed cups.
- **Photo upload instead of a live conveyor.** Uploaded records are marked `source=file`.
- **The dashboard doesn't count rejected photos.** A photo the gate rejects isn't shown there
  as "not inspected".
- **The records show that the data is unchanged since signing, not that the owner was
  honest** when the data was captured.

## 7. Roadmap

- Retake the photos:
  - 6–10 cups, each cup in one set only
  - faint defects
  - a fixed stand and background
- Collect a human baseline from a person who hasn't seen the labels.
- Live phone capture.
- Conveyor simulation (not built).
- Two camera views.
- Compare with AnomalyDINO.
- Speed up inference with OpenVINO.
- Add a "not inspected" count to the dashboard.
