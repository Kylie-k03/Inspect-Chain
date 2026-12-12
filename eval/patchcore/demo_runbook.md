# Demo runbook: paper cup, real vision, photo upload

Product **P-02 "Paper cup (black ripple wall)"** in unit **U-01**, model `pm-456bc3f7416e`.
Run every command from the repository folder in PowerShell.

## Which thresholds are active

Two threshold sets exist for this model. A batch pins the active set when it is opened and
keeps it, so switching changes only batches opened afterwards.

| Set | PASS ≤ | UNSURE ≤ | Label on the owner's batch page | Use |
|---|---|---|---|---|
| **B2 (active since 2026-12-12)** | 2.700000 | 3.402667 | "B2: stricter, post-hoc (chosen after the development test), not independently measured" | new demo batches |
| Method B (frozen) | 2.988784 | 3.402667 | "provisional, development only, fitted on the calibration defects" | the official development-test results; batch B-002 |

- **B2 only lowers the PASS limit.** The FAIL limit is the same, so B2 never makes anything
  FAIL that B would not. It sends more borderline items to a person (UNSURE).
- **B2 is post-hoc:** chosen after seeing the development test and the dry run, so it is not
  an independent measurement. Details are in `eval/patchcore/thresholds_b2.json`.

**Switch back to method B** (for new batches):

```
.\.venv\Scripts\python scripts\patchcore_cups.py restore-b
```

**Switch to B2 again:**

```
.\.venv\Scripts\python scripts\patchcore_cups.py apply-b2
```

Open a new batch afterwards: an open batch keeps its thresholds.

## 0. Before recording: get back to a clean state

The backup is at `C:\Users\khand\ic-demo-backup`. A backup taken before B2 was
applied holds method B: after restoring it, run `apply-b2` (above) to get B2 back.

**Restore it.** First stop the backend (Ctrl+C in terminal 1). The frontend can keep running.

```
Remove-Item -Recurse -Force .\data
Copy-Item -Recurse "$HOME\ic-demo-backup" .\data
```

Then start the backend again (step 1) and log out and back in, in the browser.

**Take a new backup** (also with the backend stopped):

```
Remove-Item -Recurse -Force "$HOME\ic-demo-backup" -ErrorAction SilentlyContinue
Copy-Item -Recurse .\data "$HOME\ic-demo-backup"
```

The restore was tested on 2026-12-12: a restored copy opened in real-vision mode, showed P-02
with its frozen model, and scored a photo with it.

## 1. Start

Terminal 1, the backend in real-vision mode with photo upload:

```
$env:USE_STUBS_VISION="false"; $env:USE_STUBS_TRUST="false"; $env:USE_STUBS_RULES="false"; $env:USE_STUBS_REPORT="false"; $env:ALLOW_FILE_SCANS="true"
.\make.ps1 dev
```

Check http://localhost:8000/health: the `stubs` list must show `vision: false`.

Terminal 2, the frontend:

```
.\make.ps1 web-dev
```

Open http://localhost:5173.

## 2. Logins

Both logins use the **"Operator login"** tab, which has the fields "Unit code", "Name" and
"Password or PIN".

| Who | Unit code | Name | Password or PIN |
|---|---|---|---|
| Owner | U-01 | owner | demo-owner-pass |
| Operator | U-01 | op1 | 1234 |

Using two browser windows (one normal, one private) saves logging in and out.

## 3. Click order

**Owner: open a batch**

1. Log in as the owner, then go to **Batches** → **Open a batch**.
2. Fill in the form:
   - Product: *Paper cup (black ripple wall)*
   - Lot / consignment code: e.g. `LOT-CUP-01`
   - Items in the batch: the number of photos you will upload, e.g. `6`
   - Buyer's maximum defect rate: e.g. `50`
   - Buyer's minimum coverage: `100`
3. Click **Open batch**.

Dispatch shows HOLD when the defect rate is above the buyer's limit. That is correct
behaviour, and signing is still allowed.

**Operator: scan**

4. Log in as op1 and choose the batch.
5. Click **Upload a photo instead** and pick one photo. The screen shows the verdict, the
   score and the heatmap.
   - **PASS:** recorded at once.
   - **UNSURE:** choose **Good: pass** or **Defective: fail**, pick a reason, and choose the
     defect type **deformed** for a fail. Then save.
   - **FAIL:** choose the defect type **deformed**. Or choose "Not a defect? Pass it" and
     give a reason.
6. Repeat step 5 for each photo. **Use a different photo for every item.**

Suggested photos, from `dataset/demo_dryrun/` (dry-run results in
`eval/patchcore/demo_dryrun/README.md`):

| Purpose | Photos |
|---|---|
| PASS | any of `good/` (all 11 still PASS with B2; the highest scores 2.371) |
| FAIL | `defect/…(8)`, `(3)`, `(5)`, `(6)` |
| UNSURE (shows human review) | `defect/…(9)`, `(4)`, `(2)`; with B2 also the mildly warped `defect/…(10)`, `(1)` and the file without a number |

**Owner: complete, sign and verify**

7. Log in as the owner, open **Batches**, then the batch. Check the dashboard: figures,
   operators, dispatch.
8. Click **Mark complete**. This is refused while any scan still waits for a decision.
9. Click **Review and sign**, re-enter `demo-owner-pass`, tick the box, and click **Sign and
   lock batch**.
10. Click **Download bundle.json**. The report is under **View report** or **Download report
    PDF**.
11. Open `verifier\index.html` straight from disk (double-click it) and drop the downloaded
    `bundle.json` on it. It shows **Records Intact**.

## 4. What NOT to press

- **Setup → "Build model and calibrate" for P-02.** It would replace the frozen thresholds
  with the default rule, which passes every crushed cup. While `ALLOW_FILE_SCANS=true` the
  server refuses it with a message.
- **Approvals: approving a "new model" for P-02.** Same reason; also refused while uploads are
  on.
  - Approving an "add sample" proposal is harmless.
  - Rejecting any proposal is harmless.
- **Setup: changing the inspection region or the capture settings of P-02.** A changed region
  means NO_MODEL until the model is rebuilt.
- **Uploading the same photo twice in one batch.** `defect/…(6)` and `(7)` are the same file.
  A repeated photo puts the batch on HOLD.
- **Photos lying on their side as "good" examples.** The model has seen few of them, and they
  go to UNSURE or FAIL.
- **Mildly warped cups as "the model catches defects" examples.** `defect/…(10)`, `(1)` and the
  file without a number go to UNSURE with B2 but PASS with method B. Either way it is the
  person who catches them, not the model, and B2 was chosen after seeing these photos.
- **`python scripts/seed_demo.py`** during the demo. If the database is ever reset, run it,
  then `.\.venv\Scripts\python scripts\patchcore_cups.py install` (method B), then `apply-b2`,
  or restore the backup.

## 5. If something goes wrong

| What you see | Cause and fix |
|---|---|
| `NO_MODEL` (503) on a scan | The model files are missing or changed. Restore the backup (step 0). |
| "photo uploads are switched off" | `ALLOW_FILE_SCANS` wasn't set in terminal 1. Stop it and run step 1 again. |
| "Capture again" with "Item not found" | The cup wasn't found in the photo. Use another photo. It is never counted as PASS. |
| PDF missing, only an HTML report | Edge didn't print. The HTML report has the same content. |
| A new batch shows PASS ≤ 2.988784 instead of 2.700000 | Method B was active when it was opened. Run `apply-b2` and open a new batch. |
| `apply-b2` / `restore-b` says NO_MODEL | P-02's current model is not `pm-456bc3f7416e`. Nothing was changed. Restore the backup (step 0). |
