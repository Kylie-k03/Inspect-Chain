# Manual test checklist: paper cup, B2 thresholds, phone capture (this laptop)

For the manual test on 2026-12-13 and the recording that follows. Product **P-02 "Paper cup
(black ripple wall)"**, unit **U-01**, model `pm-456bc3f7416e`, active thresholds **B2**
(PASS ≤ 2.700000, UNSURE ≤ 3.402667). Run every command from the repository folder in
PowerShell. Background: `eval/patchcore/demo_runbook.md`, `docs/phone_capture.md` (in a9d1760),
`docs/lyzr_setup.md`.

**Phone capture needs commit a9d1760** (on `origin/b-final-check`, not yet in this branch):
it adds `.\make.ps1 web-dev-lan`, `frontend/vite.lan.config.mjs`, `docs/phone_capture.md` and
the `source=live` camera label. Merge it before part B (the merge has no conflicts):

```
git fetch origin
git log --oneline HEAD..origin/b-final-check     # expect only a9d1760
git merge origin/b-final-check
.\make.ps1 web-test
```

## A. Start

**Terminal 1, backend.** Real vision, trust, rules, report and agents, photo upload on, live
Lyzr calls with caps. The Lyzr key, origin and agent ID come from `.env`.

```
$env:USE_STUBS_VISION='false'; $env:USE_STUBS_TRUST='false'; $env:USE_STUBS_RULES='false'; $env:USE_STUBS_REPORT='false'; $env:USE_STUBS_AGENTS='false'
$env:ALLOW_FILE_SCANS='true'; $env:DEMO_MODE='false'
$env:LYZR_MAX_CALLS_PER_RUN='4'; $env:LYZR_MAX_CALLS_PER_DAY='6'; $env:LYZR_TIMEOUT_SECONDS='30'
.\make.ps1 dev
```

**Terminal 2, frontend: pick one** (both use port 5173, so only one at a time).

| Mode | Command | Owner opens | Operator opens |
|---|---|---|---|
| Laptop only | `.\make.ps1 web-dev` | http://localhost:5173 | same |
| Phone | `.\make.ps1 web-dev-lan` (after part B) | https://localhost:5173 | iPhone: https://20.10.1.77:5173/operator |

**Health check:** http://localhost:8000/health (phone mode also
https://localhost:5173/api/health). Expected: `"status": "ok"`, `"demo_mode": false`, and
`"stubs": {"vision": false, "trust": false, "rules": false, "report": false, "agents": false}`.

## B. Phone setup (iPhone Safari)

Laptop Wi-Fi IPv4 on 2026-12-13: **20.10.1.77** (network "RVCEGH", Windows profile **Public**).
A campus network on the Public profile may block or isolate the phone: if step 6 fails, use
a hotspot (end of this part).

1. **Install mkcert** (the binary is missing; this laptop's mkcert CA already exists in
   `%LOCALAPPDATA%\mkcert` and is trusted by Windows, so it is reused). Administrator
   PowerShell:
   ```
   choco install mkcert -y
   ```
   Then open a **new, normal** PowerShell window and run `mkcert -install` (no change if the CA
   is already trusted).
2. **Laptop certificate** for this IP and localhost. Vite reads it from
   `%LOCALAPPDATA%\InspectChain\tls\`:
   ```
   $tlsDir = Join-Path $env:LOCALAPPDATA 'InspectChain\tls'
   New-Item -ItemType Directory -Force -Path $tlsDir | Out-Null
   mkcert -cert-file "$tlsDir\lan.pem" -key-file "$tlsDir\lan-key.pem" 20.10.1.77 localhost 127.0.0.1 ::1
   ```
3. **Firewall** (administrator PowerShell, once). The rule only applies on a **Private**
   network:
   ```
   New-NetFirewallRule -DisplayName 'Inspect Chain phone capture' -Direction Inbound -Action Allow -Protocol TCP -LocalPort 5173 -RemoteAddress LocalSubnet -Profile Private
   ```
   Make a trusted network Private: `Set-NetConnectionProfile -InterfaceAlias 'Wi-Fi' -NetworkCategory Private`
   (administrator). Don't do this on campus Wi-Fi; use a hotspot instead. Remove the rule after the
   demo: `Remove-NetFirewallRule -DisplayName 'Inspect Chain phone capture'`.
4. **CA to the iPhone: public file only.** Copy it to the Desktop, then email it to yourself:
   ```
   Copy-Item "$env:LOCALAPPDATA\mkcert\rootCA.pem" "$HOME\Desktop\inspect-chain-rootCA.pem"
   ```
   **Never copy or send `rootCA-key.pem` or `lan-key.pem`.** On the iPhone, open the attachment
   in the Mail app ("Profile Downloaded").
5. **Install and trust:** Settings → **Profile Downloaded** (or General → VPN & Device
   Management) → the mkcert profile → Install. Then Settings → General → About → **Certificate
   Trust Settings** → turn on full trust for the mkcert root.
6. **Open** (with `web-dev-lan` running) **https://20.10.1.77:5173/operator** in Safari.
   No certificate warning should appear. Allow the camera, then log in as the operator (part C).
7. **Portrait:** turn on Portrait Orientation Lock in Control Centre and hold the phone upright,
   with the rear camera facing an upright cup, the whole cup in frame, and a steady, well-lit
   background.
8. **Screen recording:** Settings → Control Centre → add Screen Recording. After logging in,
   swipe down from the top right, tap Record, and go back to Safari. Stop it with the red
   indicator.

**If the IP changes (hotspot).** Connect the laptop to the hotspot, then:
- Run `ipconfig` and read the Wi-Fi IPv4. An iPhone hotspot usually gives 172.20.10.x.
- Set that network to Private (step 3).
- Stop Vite and regenerate the certificate with the new IP (step 2, with the new IP instead of
  20.10.1.77).
- Start `web-dev-lan` again and open `https://<new IP>:5173/operator`.

The CA on the phone stays valid. If the capturing iPhone hosts the hotspot itself and still
can't connect, let a second phone host it.

**If the phone can't connect:**
1. Open https://localhost:5173 on the laptop first.
2. Check that the URL's IP matches `ipconfig` and the certificate.
3. Check that the network profile is Private and the firewall rule exists:
   `Get-NetFirewallRule -DisplayName 'Inspect Chain phone capture'`.
4. If it still fails, switch to the hotspot.

## C. Logins (tab "Operator login")

| Who | Unit code | Name | Password or PIN |
|---|---|---|---|
| Owner | U-01 | owner | demo-owner-pass |
| Operator | U-01 | op1 | 1234 |

Use one normal and one private browser window on the laptop, or the phone for the operator.

## D. Test batches

| | Batch 1 (uploads, laptop) | Batch 2 (phone capture) |
|---|---|---|
| Product | Paper cup (black ripple wall) | same |
| Lot / consignment code | `LOT-CUP-TEST-01` | `LOT-CUP-PHONE-01` |
| Items in the batch | `8` | `3` |
| Buyer's maximum defect rate (%) | `70` | `50` |
| Buyer's minimum coverage (%) | `100` | `100` |

The next batch ID is expected to be B-003 (B-002 and B-014 exist); use the one the page shows.
Serials are `<batch>-0001`, `-0002` and so on, in scan order. A 70% limit keeps the defect rate
(5 of 8 = 62.5%) under the limit, so batch 1's HOLD comes only from the repeated photo.

## E. Photo plan for batch 1 (expected under B2)

Folder `dataset\demo_dryrun\`. Scores are from `eval/patchcore/demo_dryrun/results.csv`. Uploads
give the same score: batch B-002 reproduced dry-run scores to 6 decimals. Upload in this order.

| # | File | Score | AI verdict | Operator action |
|---|---|---|---|---|
| 1 | `good\WhatsApp Image 2026-12-12 at 2.22.05 PM (4).jpeg` | 2.039070 | PASS | recorded at once |
| 2 | `good\WhatsApp Image 2026-12-12 at 2.22.05 PM (3).jpeg` | 2.136485 | PASS | recorded at once |
| 3 | `good\WhatsApp Image 2026-12-12 at 2.22.05 PM (2).jpeg` | 2.152893 | PASS | recorded at once |
| 4 | `defect\WhatsApp Image 2026-12-12 at 2.23.44 PM (5).jpeg` | 3.563541 | FAIL (clear, highest defect score) | defect type deformed |
| 5 | `defect\WhatsApp Image 2026-12-12 at 2.23.44 PM (10).jpeg` | 2.864501 | UNSURE (mildly warped; would PASS under method B) | **wait: Mark complete test (F4)**, then Defective: fail, a reason, deformed |
| 6 | `defect\WhatsApp Image 2026-12-12 at 2.23.44 PM (2).jpeg` | 3.305257 | UNSURE | Defective: fail, a reason, deformed |
| 7 | `defect\WhatsApp Image 2026-12-12 at 2.23.44 PM (6).jpeg` | 3.523495 | FAIL | deformed |
| 8 | `defect\WhatsApp Image 2026-12-12 at 2.23.44 PM (7).jpeg` | 3.523495 | FAIL | deformed (**HOLD test**: same bytes as #7) |

Not uploaded to batch 1: `good\…2.22.05 PM (6).jpeg` (2.207160) for the locked-batch test (F6),
and `good\…2.22.05 PM (5).jpeg` (2.150318) as the upload in batch 2. Mild-warp UNSURE is the
person's catch, not the model's; B2 was chosen after seeing these photos.

## F. Checklist

| # | Step | Expected |
|---|---|---|
| 1 | Health URL (part A) | status ok, demo_mode false, all five stubs false |
| 2 | Owner: Batches → Open a batch with batch 1's values | Batch opens. Dashboard note: "Thresholds: B2: stricter, post-hoc (chosen after the development test), not independently measured" |
| 3 | Operator: choose batch 1, **Upload a photo instead**, photos 1–4 | Verdict, score and heatmap for each, as in part E |
| 4 | Photo 5 shows UNSURE: leave it undecided. Owner: **Mark complete** | Refused: "1 scan(s) still wait for an operator decision". Then the operator decides photo 5 |
| 5 | Photos 6–8, then the owner's dashboard | Scanned 8 of 8, coverage 100%, pass 3, fail 5, defect rate 62.5%. Dispatch **HOLD**, reason "blocking: 1 scan(s) reuse the photo of another scan". Before photo 8 the dispatch shows RE-INSPECT (coverage under 100%) |
| 6 | Owner: Mark complete → Review and sign (re-enter `demo-owner-pass`, tick, **Sign and lock batch**). Operator, still on batch 1: upload `good\…(6).jpeg` | Batch status signed. Upload refused: "batch B-003 is signed: scanning is closed" (BATCH_LOCKED); nothing recorded |
| 7 | Owner: **Run batch review** once, after signing | Source **Lyzr**, a 2–4 sentence summary. No lot-card finding. The computed dispatch (HOLD) is shown beside the agent's recommendation. Uses 2 calls (plan and report). A second click on the same signed batch reuses the stored review |
| 8 | **Download bundle.json**. Open `verifier\index.html` from disk and drop the bundle on it | **Records Intact** |
| 9 | Tamper: copy to `bundle-tampered.json`. In `"records"`, in the record with `"serial_id": "B-003-0004"`, change `"detector_score": "3.563541"` to `"2.563541"`. Drop the copy on the verifier | **Records NOT intact**. Hash chain: "record 3 (B-003-0004) was altered: its hash no longer matches the link stored in record 4 (B-003-0005)" |
| 10 | **Download report PDF** | Batch, lot, P-02, signed time. 8 of 8 inspected, Passed 3, Failed 5, defect rate 62.5%, UNSURE decided by a person 2. "Thresholds: pass up to 2.700000, unsure up to 3.402667 (provisional), model pm-456bc3f7416e". Dispatch HOLD with the repeated-photo reason. Audit flags: "Repeated photo …" 1, "Lot card could not be read" 8 (expected: the cup has no lot card). FAIL cards with heatmaps. "Photo uploads (source=file)" lists all 8 serials. QR code and link `http://localhost:5173/verifier/index.html#root=…&fp=…` match the root hash and key fingerprint printed on the page. The B2 label is not in the PDF (owner page only) |
| 11 | QR link: open it in a laptop browser while `web-dev` runs | Verifier opens with root and fingerprint filled in. In phone mode the server is HTTPS, so change the link to `https://` |
| 12 | Build-model guard: Setup → P-02 → **Build model and calibrate** | Refused (409): "Product P-02 uses frozen thresholds (labelled_post_hoc_b2, model pm-456bc3f7416e). Building or approving a new model is blocked while photo uploads are on …". If it is not refused, stop and restore (part G) |
| 13 | Phone (part B): owner opens batch 2 at https://localhost:5173. Operator on the iPhone: **Capture now** with a physical good cup, then a physical crushed cup (resolve each decision before the next). Laptop operator window: upload `good\…2.22.05 PM (5).jpeg` (2.150318, PASS) | Live verdicts: write down what you see. Live scores are not from the dry run, and lighting and framing change them. "Capture again" means retake |
| 14 | Complete and sign batch 2; download its bundle and PDF | Bundle: the 2 live records have `camera_id` starting `source=live ` (e.g. `source=live Back Camera 1080x1920`); the upload starts `source=file `. PDF: "Photo uploads (source=file)" lists only the upload's serial |

## G. Reset before recording

The backup `$HOME\ic-demo-backup` equals today's `data\` (same database hash, B2 active,
batches B-002 and B-014 only). Stop the backend first (Ctrl+C in terminal 1).

```
Remove-Item -Recurse -Force .\data
Copy-Item -Recurse "$HOME\ic-demo-backup" .\data
(Get-FileHash .\data\inspect_chain.db).Hash -eq (Get-FileHash "$HOME\ic-demo-backup\inspect_chain.db").Hash
```

**Confirm the reset:**
1. The last line prints `True`. Compare before starting the backend: it writes to the database
   as soon as it runs.
2. Start the backend (part A) and log out and back in.
3. **Batches** lists only B-002 and B-014.
4. A new batch shows the B2 label.

The restore also removes the local Lyzr call counter (`data\lyzr\`), so the daily cap counts
from 0 again; calls already made are still spent.

**Take a new backup** (only after a deliberate change you want to keep, backend stopped):

```
Remove-Item -Recurse -Force "$HOME\ic-demo-backup" -ErrorAction SilentlyContinue
Copy-Item -Recurse .\data "$HOME\ic-demo-backup"
```

## H. Troubleshooting

| What you see | Cause and fix |
|---|---|
| `NO_MODEL` (503) on a scan | Model files missing or changed, or P-02's region changed. Restore (part G). |
| "photo uploads are switched off" / no "Upload a photo instead" | `ALLOW_FILE_SCANS` not set in terminal 1. Stop the backend and run part A again. |
| "Capture again" with "Item not found" | The crop found no cup. Retake (live) or use another photo. Never counted as PASS. |
| PDF missing, only HTML report | Edge did not print (the backend waits up to 90 s). The HTML report has the same content; try Download report PDF again. |
| Review shows source "template" | No Lyzr call succeeded. Check `USE_STUBS_AGENTS=false` and `DEMO_MODE=false` in terminal 1, the three Lyzr values in `.env`, and that the day's cap (6) isn't spent. The owner-only traces at `GET /batches/{id}/review/traces` give the reason. |
| Review shows source "stub" | `USE_STUBS_AGENTS` is still true. Restart the backend with part A. |
| New batch shows PASS ≤ 2.988784 | Method B is active. `.\.venv\Scripts\python scripts\patchcore_cups.py apply-b2`, then open a new batch. |
| Safari: certificate not trusted | URL IP ≠ certificate IP (regenerate, part B step 2, restart Vite), or full trust is not on (step 5). |
| Camera blocked or preview empty | Safari aA → Website Settings → Camera → Allow, then reload. Close other apps using the camera. The page must be HTTPS. |
| Vite: missing PEM file | Certificates not generated under this Windows user (part B step 2). |
| Phone page loads but login fails | Backend not running, or Vite not started with `web-dev-lan`. Check https://20.10.1.77:5173/api/health. |
