# CONTEXT.md: Inspect Chain team notes

Shared notes, cross-person requests, status and the **contract log**. Owner: P2.
Everyone may add lines to **Requests** and **Status**; contract changes follow the rule at the bottom.

Specs: *Team Task Split (P1/P2/P3) v1.0* wins over *Complete Blueprint v3.0* where they disagree.

---

## 1. Setup (same on all three laptops)

| Item | Pinned |
|---|---|
| Python | **3.11.x** (`py -3.11` on Windows) |
| Node | 20 or newer (verifier tests, frontend) |
| Backend | FastAPI, Pydantic v2, SQLAlchemy 2.0, SQLite (WAL) |
| Frontend | Vite + React + TypeScript + Tailwind (`frontend/src/{operator,owner,buyer,lib}`) |

```
# Windows (no make needed)              # macOS / Linux / Git Bash with make
.\make.ps1 install                       make install
.\make.ps1 test                          make test
.\make.ps1 test tests/p2                 make test ARGS=tests/p2
.\make.ps1 dev                           make dev        -> http://localhost:8000/health
```

Extras: P1 also runs `install-vision` (torch, anomalib); P3 also runs `install-report` (playwright...).
Copy `.env.example` to `.env` only if you need to change a default. Nothing requires it in dev.

## 2. How the code fits together

- **Stub switch.** Every service area has `stub.py` (deterministic fake in exact contract shapes) and
  `impl.py` (real code, or a facade re-exporting it). Callers import the package
  (`from backend.app.services import trust; trust.append_record(...)`), never `stub` or `impl`.
  `USE_STUBS_<AREA>=true|false` picks one at call time. A module that has not shipped yet raises
  `DomainError NOT_IMPLEMENTED` with the owner's name, it does not crash startup.

  | Area | Package | Flag | Owner of stub/impl |
  |---|---|---|---|
  | vision | `services/vision` | `USE_STUBS_VISION` | P1 |
  | capture | `services/capture` | `USE_STUBS_VISION` | P1 |
  | trust | `services/trust` | `USE_STUBS_TRUST` | P2 |
  | rules | `services/rules` | `USE_STUBS_RULES` | P2 |
  | report | `services/report` | `USE_STUBS_REPORT` | P3 |
  | agents | `agents` | `USE_STUBS_AGENTS` | P3 |

- **Heavy imports stay lazy.** Import torch / anomalib / playwright inside `impl.py` (or deeper), never in
  `__init__.py`, so stub mode runs without them. `tests/p2/test_switch.py` checks this.
- **Routers are auto-mounted.** Any module in `backend/app/api/` that defines `router = APIRouter()` is
  included by `main.py`. You never need to edit `main.py`.
- **Models.** `db/models_core.py` (P2), `db/models_vision.py` (P1), `db/models_buyer.py` (P3), all
  importing `Base` from `db/base.py`. `create_all` at startup, no migrations. **Hashed numbers are TEXT columns.**
  `create_all` never alters an existing table: after anyone adds a column, delete `data/inspect_chain.db`
  and run `python scripts/seed_demo.py` again.
- **Two engines** (`db/session.py`): `SessionLocal` for normal work; `WriteSession` starts every transaction
  with `BEGIN IMMEDIATE` (SQLite write lock up front). Use `WriteSession` for read-then-write on shared
  state (chain appends, batch transitions, signing).
- **Real trust append** (`USE_STUBS_TRUST=false`): needs a batch row with status `open`. Until P2 Task 5
  ships the batches API, create one in tests with `services/trust/testing.make_open_batch("B-xxx")`.
  `sign_batch` and `export_bundle` still come from the stub (Tasks 8-9).
- **Auth in your routers** (P2 Task 4). Every non-public route takes a principal and reads tenant data
  only through `scoped()` / `get_or_404()` (`core/rbac.py`):
  ```python
  from ..deps import DbSession, OwnerP, StaffP, OperatorP, BuyerP, AnyP
  from ..core.rbac import get_or_404, scoped

  @router.get("/batches/{batch_id}/alerts")
  def alerts(batch_id: str, db: DbSession, who: StaffP):
      batch = get_or_404(db, Batch, batch_id, who)          # another unit's id -> 404
      rows = db.scalars(scoped(Alert, who).where(Alert.batch_id == batch_id))
  ```
  Every table you add needs a `unit_id` column (and `batch_id` if buyers may see it).
  `tests/p2/test_tenancy.py` probes **every** route with another unit's ids; if it fails on your new route
  with "add path parameter ...", add your parameter there. Records use `operator_id = who.user_id`.
- **Logins.** `POST /auth/login {unit_id, name, secret}` (owner: password, operator: PIN) returns a bearer
  token. Buyers get a magic link from `POST /auth/buyer-links` (signed batches only). First owner:
  `python -m backend.app.db.seed --unit U-01 --unit-name "..." --owner owner --password "..."`.
  **Demo logins** (seeded unit U-01, after `python scripts/seed_demo.py`): owner `owner` / `demo-owner-pass`;
  operators `op1`, `op2`, `op3` / PIN `1234`. Demo only.
- **Errors.** Services raise `DomainError("CODE", "message", details)`; the app returns
  `{"error": {"code", "message", "details"}}` with the status from `core/errors.py`.
- **Contract tests** live in `tests/contract/` and run the same tests against `stub` and `impl`
  (impl is skipped until it exists). Implementations expose test hooks
  `contract_reset()`, `contract_open_batch(id)`, `contract_lock_batch(id)`.
- **Shared test data:** `tests/fixtures.py` (`draft()`, `drafts(n)`) gives records in exact contract shape.
- **Hashing:** always `services/trust/canonical.py` (`canonical`, `canonical_sha256`). Its JavaScript twin is
  `verifier/canonical.js`. Both must pass `tests/p2/golden_vectors.json` (`node verifier/tests/golden_vectors.test.mjs`,
  also run by pytest when Node is installed). Need a new edge case? Add it to `tests/p2/make_golden_vectors.py`.
- **Seeded demo batch:** `python scripts/seed_demo.py` writes `verifier/sample_bundle/` (SEEDED, deterministic).
- **Verifier page:** open `verifier/index.html` straight from disk and drop a `bundle.json` on it. It is GENERATED:
  edit `verifier/src/*` and run `python scripts/build_verifier.py` (a test fails if the page is stale).
  Node tests: `node verifier/tests/verify.test.mjs`. Export a signed batch: `python scripts/export_bundle.py --batch B-014`.
- **Frontend** (`frontend/`, Vite + React + TS, Node 20+): `.\make.ps1 web-install` once, then `.\make.ps1 dev` (API)
  and `.\make.ps1 web-dev` (console on http://localhost:5173, log in as the demo owner). `web-test` runs the
  type-check and vitest; `e2e` runs the whole owner flow in headless Edge/Chrome against a throwaway backend
  (`tests/e2e/serve_backend.py`, which fakes P1/P3 functions; test-only).
  Folders: `src/owner`, `src/lib` (incl. `api.ts`), `src/shared`, `App.tsx` = P2; `src/operator` = P1; `src/buyer` = P3.
  Use `request()` / `ApiError` from `src/lib/api.ts`; never put floats in anything that is hashed
  (`src/lib/format.ts` converts typed percentages exactly).
- **Batch buttons:** every batch response has `allowed_actions` for the caller's role (`complete`, `reopen`, `sign`,
  `amend`, `download`, `scan`). Show only those; the server refuses everything else anyway.
- **DEMO_MODE=true:** every API response carries `X-Demo-Mode: true` and `/health` says `demo_mode: true`; the
  console shows a permanent DEMO MODE banner. P3's agents should replay cached replies in this mode.
- **Signing:** only `api/signoff.py` may import `services/trust/signing.py`. Use `services/trust/keys.py`
  for fingerprints and signature verification.

## 3. Rules that never change

1. Code computes facts, the LLM explains. No LLM verdicts, signatures or unchecked numbers.
2. No floats in hashed data. Six-decimal strings (`"0.312500"`), TEXT columns, `fmt6()` in `schemas/common.py`.
   `_pct` fields are percentages of the ROI; rates (defect rate, coverage) are fractions.
3. Humans decide UNSURE items, model updates (owner approval) and signing. Agents only recommend.
4. Never write "verified", "certified", "immutable", "defect-free" or "solves lighting". Use
   "Records Intact", "tamper-evident", "no defects detected within scope".
5. Images never go to an external service. Only computed facts go to Lyzr.
6. Timestamps: server time, ISO 8601 UTC with milliseconds and `Z` (`utc_now_ms()`).

## 4. Branches and merging

- One branch prefix per person: `p1/...`, `p2/...`, `p3/...`. Merge to `main` at least daily, only when
  `make test` is green.
- Only the owner edits a folder. Need a change elsewhere? Add a line under **Requests**.
- `main` must always: start (`make dev`), pass `make test`, and open the verifier with the sample bundle.

---

## 5. Requests (cross-folder asks)

| # | Date | From → To | Request | Status |
|---|---|---|---|---|
| R-1 | 2026-11-29 | P2 → P1 | Review `schemas/detection.py` (drafted by P2 from §3.2) and take ownership. Add `Thresholds` (returned by `calibrate`) and `SampleFlag` (returned by `health_check`). | open |
| R-2 | 2026-11-29 | P2 → P1 | Ship `services/vision/stub.py` (`detect`, `calibrate`, `health_check`, `rescan_score`, and `current_model` / `pending_scans` if C-009/C-010 are approved) and `services/capture/stub.py` (`quality_gate`). Same shapes as the schemas, six-decimal strings. | open |
| R-3 | 2026-11-29 | P2 → P3 | Ship `services/report/stub.py` (`manifest(batch_id) -> dict`, `build(batch_id) -> Path`) and `agents/stub.py` (`review(batch_id)`). P2 signing calls `report.manifest()`. | open |
| R-4 | 2026-11-29 | P2 → P3 | Decide C-012 and C-013 with P2 (manifest contents the signature and verifier depend on). | open |
| R-5 | 2026-11-29 | P2 → P1, P3 | Pin your extras in `requirements-vision.txt` / `requirements-report.txt` once they run. | open |
| R-7 | 2026-11-29 | P2 → P1, P3 | Use the auth dependencies and `scoped()` / `get_or_404()` in every route you add (see section 2), put `unit_id` on every table (C-026), and keep `tests/p2/test_tenancy.py` green: add your new path parameters to its `PATH_VALUES`. | open |
| R-6 | 2026-11-29 | P2 → P3 | **seed_demo is ready.** `python scripts/seed_demo.py` writes `verifier/sample_bundle/` and loads batch B-014 (unit U-01, product P01, status signed, `seeded=true`) into the database: 100 chained, signed records with the planted issues listed at the top of the script. Read records with `services/trust/append.records_for_batch("B-014")` (exactly as hashed), not from the query columns. | open |
| R-8 | 2026-11-29 | P2 → P1 | The scan route must take thresholds, model version and ROI from the batch (`GET /batches/{id}`: `threshold_pass`, `threshold_unsure`, `model_version`, `roi`), never live values. Severity = defect area / pinned ROI area. `vision.current_model()` must return the `ModelPin` shape in `schemas/batch.py` (C-027); batch creation answers 501 until it exists. | open |
| R-9 | 2026-11-29 | P2 → P1 | Decision route: `rs = rules.pinned_rule_set(batch_id)` then `rules.apply(rs, defect_type, severity_pct, item_defects)`; store `rule_id` and `rule_result.action` in the record. The defect-type buttons on the operator screen should list the types of the batch's pinned rule set (names match `^[a-z][a-z0-9_]{1,31}$`). | open |
| R-10 | 2026-11-29 | P2 → P3 | Rule Drafting Agent output goes in as a normal draft: `POST /products/{id}/rule-sets {provenance, source_text, rules}`; the owner confirms each rule, then activates. Nothing from the agent becomes active without that. The report prints the batch's `rule_set_version` and `rules_sha256`. | open |
| R-11 | 2026-11-29 | P2 → P3 | Report and dashboard: take the dispatch block from `services/rules/dispatch.for_batch(who, batch_id)` (or `GET /batches/{id}/dispatch`): `decision`, `reasons`, `figures`, `limits`, `aql`. For counts in the manifest, `stats_from_records()` in the same module gives final-verdict counts, so report, dashboard and dispatch cannot disagree. Seeded manifests already use it. AQL format: `docs/aql_plan.md`. | open |
| R-12 | 2026-11-29 | P2 → P3 | `report.manifest(batch_id)` runs **inside the signing transaction** (write lock held): it must be read-only and quick, return a JSON object with `batch_id`, and contain no floats (it is hashed and signed). `report.build(batch_id)` is called after commit and should return the PDF path; a failure there never undoes the signature. The signed manifest is stored verbatim and shipped in the bundle. | open |
| R-14 | 2026-11-29 | P2 → P3 | History importer: use `services/trust/bundle_verify.verify_bundle(bundle)` (all five checks, same as the page), not just `verify_chain`, and refuse any bundle with `ok == False`. Report QR code: point it at `verifier/index.html#root=<root hex>&fp=<16-char fingerprint>` (the page pre-fills the buyer's copy). Put an audit `flags` list (`[{code, count}]`) in the report manifest: the page shows "Audit: N flags" from it. | open |
| R-15 | 2026-11-29 | P2 → P1 | To include images in bundles later, store full-resolution frames by hash (e.g. `data/fullres/<unit>/<sha256>.<ext>`) and tell P2 the path. Until then bundles say `images_included: false` and the page reports "image hashes not checked". | open |
| R-16 | 2026-12-01 | P2 → P1, P3 | Frontend shell is in: replace the placeholders for `/operator/*` (P1) and `/buyer/*` (P3) in `frontend/src/App.tsx` with your screens (send me the one-line change, or edit it with a note here). See `src/operator/README.md` and `src/buyer/README.md`. Operator capture should be enabled only when the batch's `allowed_actions` contains `"scan"`. | open |
| R-17 | 2026-12-01 | P2 → P3 | Alerts on the owner dashboard call `GET /batches/{id}/alerts` (shows "not available yet" until it exists). In DEMO_MODE, replay cached agent replies; the UI is already labelled. | open |
| R-13 | 2026-11-29 | P2 → P1, P3 | Never import `services/trust/signing.py` or `signoff.py`, and never call `sign_batch` / `add_amendment`: `tests/p2/test_import_guard.py` scans all app code, agents included. | open |
| R-18 | 2026-12-01 | P1 → P2 | Answer to R-15: full-resolution frames are stored as received at `data/fullres/<unit>/<sha256>.<jpg\|png\|bin>`. The record's `image_sha256_full` is the representative (median-score) frame; every frame's hash is in `scored_scans.frames_json`. | open |
| R-19 | 2026-12-01 | P1 → P2 | Done in P2 files, please review: `/operator/*` in `App.tsx` renders `OperatorApp`; Setup steps reordered (3 inspection region, 4 good samples + model, since samples are cropped to the region), step 4 is `owner/Samples.tsx` (P1); e2e heading updated; `trust/testing.wipe()` clears P1/P3 tables first; `test_switch` heavy-import check runs in a fresh interpreter; tenancy `PATH_VALUES`/`BODY_VALUES` gained `sample_id`, `action`, `idem_key`; world fixture has setup sample `S-A`; `main.py` starts a vision warm-up thread when vision is real. | open |
| R-20 | 2026-12-01 | P1 → P3 | Report/dashboard: heatmaps at `GET /scans/{serial}/heatmap` (staff, PNG); each record's `second_opinion` is the operator's own call saved before the verdict; `GET /batches/{id}/pending-scans` lists scans waiting for a decision. | open |
| R-21 | 2026-12-02 | P1 → P2 | Dispatch/dashboard: consider `GET /batches/{id}/scan-flags` (`duplicate_photo`) as a Hold reason next to the lot-card mismatch you already read from records. Owner Setup: the detection limit from `scripts/eval.py` ("Capability") is what goes into the product's `detection_limit_pct`. | open |
| R-22 | 2026-12-02 | P3 → P2 | P3's Day 1 stub (`report/stub.py`, branch `p3/day1-stubs`) made two P2 tests fail, because they assumed no report code existed. Done by P2: both tests now switch `USE_STUBS_REPORT` off themselves, so they pass with or without the stub (`test_sign_locks_the_batch_and_the_signature_verifies`, `test_failures_leave_no_half_signed_batch[manifest_missing]`). Also done: `demo_manifest()` counts every UNSURE record in `unsure_resolved` (C-043, same as both verifiers); a test signs and exports a batch with a stub-style manifest (no counts). | done |
| R-23 | 2026-12-03 | P3 → P2 | Pin `jinja2==3.1.6` and `segno==1.6.6` (used by `report/builder.py`, imported inside functions) in `requirements-report.txt`: signing calls `report.build()`, so a machine without them signs but gets "report not built: ModuleNotFoundError". Everyone runs `pip install -r requirements.txt -r requirements-report.txt`. | done |
| R-24 | 2026-12-03 | P3 → P2 | New setting `VERIFIER_URL` (where the report's QR code points, C-044 link format). | open |
| R-25 | 2026-12-03 | P3 → P2 | `dispatch.decide` usable without a principal (the report manifest runs inside the signing transaction with no caller). | open |
| R-26 | 2026-12-03 | P3 → P2 | Optional: `scripts/seed_demo.py` `demo_manifest()` calls P3's `build_manifest`, so the seeded and real manifests cannot drift apart. | open |
| R-27 | 2026-12-03 | P3 → P2 | P3's real `report/impl.py` broke the R-22 fixes (they assumed it would never exist). Done by P2: `test_sign_locks_the_batch_and_the_signature_verifies` replaces `report.build` with one raising NOT_IMPLEMENTED; `test_failures_leave_no_half_signed_batch[manifest_missing]` points the report area at a module that does not exist (`switch.module_name`). Both pass on main and on `p3/day1-stubs`, whatever report code exists. | done |
| R-28 | 2026-12-03 | P3 → P2 | Lyzr budget settings for the agents (P3 branch `p3/lyzr-client`): add them to `config.py` and `.env.example` when that branch is merged. | open |
| R-29 | 2026-12-03 | P3 → P1 | Answered. (1) No P1 threshold on `lighting_score` (closeness of the gray card to `card_target`); the brightness gate is card mean / 255 within `min_light` 0.20 – `max_light` 0.90 (per product), about 0.432 (dark) / 0.055 (bright) in `lighting_score` terms; every recorded scan passed it. P3 keeps `LOW_LIGHTING = "0.700000"` as a review heuristic. (2) No perceptual near-duplicate check (measured unreliable); exact repeated photos (any frame hash) are in `GET /batches/{id}/scan-flags` (`duplicate_photo`, `other_serial_id`) and `GET /scans/{serial}` (`duplicate_of`), not in the record. (3) Every record key is always present; `second_opinion` is null unless second-opinion mode; `gate_results` has 8 keys (decode, gray_card, clipped, brightness, colour_cast, sharpness, shadow, glare), all "pass"; no `alignment` key and no sharpness number in the record. Open: should records carry alignment (affects P3's ALIGNMENT_FAILED flag)? | answered |
| R-30 | 2026-12-03 | P3 → P2 | Replace the unused `ALERT_MIN_SCANS` and `ALERT_COOLDOWN_SECONDS` settings with `ALERT_WINDOW_SCANS: int = 30` (the alert worker replays the last 30 scans). Logged by P2 at the P3 handover. | open |
| R-31 | 2026-12-05 | P3 → P2 | Put `alpha` in the bundle's `rescan_config.json` next to `p0`; consider pinning `p0` and `alpha` on the batch at signing, so a later settings change cannot change a buyer's re-scan outcome. Logged by P2 at the P3 handover. | open |
| R-32 | 2026-12-05 | P3 → P2 | Buyer-token hook in the `request()` client and routes in `App.tsx`: `/buyer/rescan/:batchId` (`buyer/Rescan.tsx`), `/buyer/history/:batchId` and owner `/history/:productId` (`buyer/History.tsx`). Until then both screens read `#token=...` from the URL themselves and cannot be reached from the app. Logged by P2 at the P3 handover. | open |
| R-33 | 2026-12-05 | P3 → P1 | May a buyer token read the product's capture settings, so the re-scan can reuse the live capture checks? Logged by P2 at the P3 handover. | open |
| R-34 | 2026-12-06 | P2 → P1, P3 | Factory accounts are in (C-059). Factory isolation is unchanged: `unit_id` always comes from the signed-in user's database row, so keep using `scoped()` / `get_or_404()` and never take a unit from a request body. New public auth routes are listed in `tests/p2/test_tenancy.py` `PUBLIC`. The sign-in page now has two tabs ("Owner account" and "Operator login" for unit code + PIN); log out through `useSignOut()` in `shared/Layout.tsx` so the server also ends the session. | open |

## 6. Status

| Person | Done | Next | Blocked by |
|---|---|---|---|
| P1 | Vision + capture stubs, vision contract tests (stub and impl). Task 1 tooling (`scripts/check_split.py`, metadata template, `docs/capture_protocol.md`). Task 2 own PatchCore (ResNet-18 layer2+3, coreset, glare-masked score, deterministic, versioned bank refused if changed on disk), `scripts/bench_patchcore.py`, `docs/bench.md`, startup warm-up. Task 3 quality gate, card normalisation, glare mask, alignment. Task 4 held-out calibration, bands, threshold history. Task 5 sample health (outlier / duplicate / quality), keep/remove. Task 6 operator screen (live checks with the server's limits, auto-capture, busy lock, decisions, second opinion, EN/HI/KN). Task 7 + 8a `POST /scans`, decisions, pending scans, heatmaps, full-res storage. Owner setup step for samples + model. Task 8b approvals (proposed samples, new-model preview/approve) + owner Approvals screen. Task 10 `scripts/synth_defects.py`, `scripts/eval.py` (escapes / false rejects with 95% intervals, by type / size / lighting, severity error, limit pairs, human baseline, test-split run log); severity measured from pixel colour (C-054). Task 9 lot card QR check, repeated-photo flag, capability (detection limit) in eval, drift endpoint + owner note (C-055) | Real-photo evaluation and tuning; rehearsal | Real rig photos (Task 1), human baseline, Hindi/Kannada review, real-camera test on the demo laptop |
| P2 | Task 1 skeleton, schemas, stub switch, stubs. Task 2 canonical JSON (Python + JS), hash chain, golden vectors, seed_demo + sample bundles. Task 3 core tables, concurrency-safe idempotent append (real `trust.append_record`), seed loads the DB. Task 4 logins (password / PIN / buyer magic link), role guards, lockout, `scoped()`, cross-unit test over every route. Task 5 products API, ROI lock, batches pinning rules/model/thresholds/ROI/limits, status machine, completion blocked by pending scans. Task 6 rules engine (`rules.apply`, Decimal), versioned hashed rule sets with per-rule owner confirmation, `rules.pinned_rule_set`, limit samples. Task 7 dispatch decision (`rules.dispatch_decision`, `GET /batches/{id}/dispatch`), integrity flags, AQL block from a buyer plan file. Task 8 unit signing key (encrypted), sign-off (manifest first, one locked transaction), batch lock, buyer message outbox + magic link, signed amendments, import guard. Task 9 bundle export (json + deterministic zip, verified before export), single-file static verifier (`verifier/index.html`, works from disk), Python mirror `verify_bundle`, JS/Python parity tests, checked in headless Edge. Task 10 owner console (setup with ROI drawing, rules, batches, live dashboard, sign-off, approvals) in `frontend/`, `allowed_actions` + dashboard API, DEMO MODE banner and header, no-store and security headers, hardening tests, browser end-to-end test | Integration with P1/P3 code, rehearsal, bug fixes | P1 `current_model` / `pending_scans` / `detect` (batch creation, completion and limit-sample upload answer 501 until then); P3 `report.manifest` stub (signing answers 501 until then); contract review (C-001..C-046) |
| P3 | Handed over on 2026-12-06 (P3 is no longer available). Done on branch `p3/history` (contains all earlier P3 branches): Day 1 schemas, tables and stubs (C-056); Task 1 report manifest and page-1 HTML report (C-057); Task 4 number guard and Lyzr client; Task 5 Batch Review Agent with template fallback and DEMO_MODE cache; Task 7 mid-shift alerts; Task 8 buyer re-scan; Task 9 quality history (C-058). **There is no P3 owner now: whoever takes a P3 task may edit the P3 files for it.** Proposed split: P2 merges the P3 work, answers R-24, R-25, R-28, R-30, R-31 and R-32, and takes Task 3 (clean-batch evidence, gallery, PDF, alerts section of the report) and the Task 10 buyer portal. P1 takes Task 2 (defect cards, heatmap overlays, charts), the Task 10 voice clips and the demo assets. Task 6 (rule drafting agent, experiment advisor) is stretch work for whoever has time. Agree the split at the daily sync. | Merge `p3/history` into main; Tasks 2, 3 and 10 | Lyzr organisation invitation or a new agent and key (live reviews only); P1 agreement to the split |

---

## 7. Contract log

Any change to `backend/app/schemas/` or to a §3.3 function signature needs: a PR tagged **contract**,
approval from both other people, and a line here. **A change without a log line is a bug.**

Status: `proposed` → `approved` (both others agreed) or `rejected`.

| ID | Date | Change | Asked by | Approved by | Status |
|---|---|---|---|---|---|
| C-001 | 2026-11-29 | Initial contracts from Task Split §03 written as Pydantic schemas: `common`, `scan_record`, `scan_request`, `scan_response`, `rule_set`, `bundle` (P2) and a `detection` draft for P1. | P2 | | proposed |
| C-002 | 2026-11-29 | Signature is Ed25519 over `canonical(covers)` (the same bytes verify.js rebuilds), never plain `json.dumps`. `covers = {root, rules, manifest, lot}`. Public key and signature are raw bytes as lower-case hex. Fixes a mismatch in blueprint §24 `signing.py`. | P2 | | proposed |
| C-003 | 2026-11-29 | Error codes added: `EMPTY_BATCH`, `BAD_SHAPE`, `BAD_SCORE`, `NOT_APPROVED` (used in task pseudocode but missing from §3.5) and `NOT_IMPLEMENTED` (stub switch). | P2 | | proposed |
| C-004 | 2026-11-29 | Key fingerprint = first **16** hex chars (upper case) of sha256(raw public key), shown grouped `3F9A 12C0 8B7D 44E1`. Blueprint used 8 chars (32 bits), too weak for buyers to compare. | P2 | | proposed |
| C-005 | 2026-11-29 | Split record shapes: `ScanRecordDraft` (what P1 passes to `trust.append_record`) and `ScanRecord` (stored). `append_record` sets `timestamp` (server time) and `prev_record_hash` inside its transaction. | P2 | | proposed |
| C-006 | 2026-11-29 | `ScanRequest.capture_source: "live_camera"` is the "flag in the request" of P1 Task 7 step 7. Anything else is refused. | P2 | | proposed |
| C-007 | 2026-11-29 | `DecisionRequest.idem_key` (client-generated per decision) is what the decision route passes to `append_record`. Same key + same record returns the same hash; same key + different record raises `DUPLICATE_REQUEST`. | P2 | | proposed |
| C-008 | 2026-11-29 | `rules.dispatch_decision(stats: DispatchStats, limits: BuyerLimits) -> (decision, reasons)`. Counts from final verdicts; `unresolved_unsure` includes pending scans; `flagged` counts `rule_result == "flag"`. Rates are fractions. | P2 | | proposed |
| C-009 | 2026-11-29 | New P1 function `vision.current_model(product_id) -> {model_version, threshold_pass, threshold_unsure, status}`. P2 batch creation pins this (a copy, not a reference). | P2 | | proposed |
| C-010 | 2026-11-29 | New P1 function `vision.pending_scans(batch_id) -> list[serial_id]`. P2 blocks batch completion while it is non-empty. | P2 | | proposed |
| C-011 | 2026-11-29 | `final_verdict` vs rule action: `reject` → `fail`; `accept` → `pass`; `flag` → the operator's decision stands, the record counts as flagged, and dispatch treats open flags as a Hold reason. **Needs a team decision.** | P2 | | proposed |
| C-012 | 2026-11-29 | The buyer re-scan reference (count, median and 95th percentile of final-PASS scores, p0) goes **inside the report manifest**, which is signed. `rescan_config.json` alone is not covered by the signature and could be edited. | P2 | | proposed |
| C-013 | 2026-11-29 | Agree the exact list of report-manifest fields the verifier recomputes from `records` (proposal: `scanned`, `pass`, `fail`, `unsure_resolved`, `defect_rate`). The verifier checks only these. | P2 | | proposed |
| C-014 | 2026-11-29 | LLM provider is **Lyzr** (Task Split), not Gemini/Ollama (blueprint). `.env` keys: `LYZR_API_KEY`, `LYZR_BASE_URL`, `LYZR_AGENT_ID_REVIEW`, `LYZR_AGENT_ID_RULE_DRAFTING`, `LYZR_AGENT_ID_ADVISOR`. | P2 | | proposed |
| C-015 | 2026-11-29 | Login, approval and sign-off events are **not** appended to the scan chain (blueprint §18). They go to a separate `audit_events` table, so chain records stay scan-only and manifest counts stay simple. | P2 | | proposed |
| C-016 | 2026-11-29 | `human_override` shape: `{operator_id, decision: "pass"|"fail", reason}` or null. `second_opinion`: `"pass"|"fail"` or null. `lot_card_match`: true / false / null (null = unreadable). | P2 | | proposed |
| C-017 | 2026-11-29 | The verifier loads a single `bundle.json` (manifest, records, signature, rules, report_manifest, review, rescan_config). `records` are raw dicts hashed exactly as shipped. `bundle.zip` also contains it. `review` is advisory and not signed. | P2 | | proposed |
| C-018 | 2026-11-29 | Stub switch convention: `stub.py` / `impl.py` per area, resolved at call time; contract-test hooks `contract_reset`, `contract_open_batch`, `contract_lock_batch`. | P2 | | proposed |
| C-019 | 2026-11-29 | Integers in hashed data are limited to **±(2^53 − 1)** (JS `Number.MAX_SAFE_INTEGER`), not 2^53 as §3.1 says: after `JSON.parse`, JavaScript cannot tell 2^53 from 2^53 + 1. Also: dict keys must be ASCII (Python and JS sort non-ASCII keys differently). Pinned by `tests/p2/golden_vectors.json`. | P2 | | proposed |
| C-020 | 2026-11-29 | `VerifyResult.failed_index` names the **altered record** (a naive edit of record i is detected through the link in record i+1, and reported as i). An edit to the last record cannot be seen by the chain; it shows as a root mismatch against the signature and the buyer-held root. | P2 | | proposed |
| C-021 | 2026-11-29 | A rule with neither `max_area_pct` nor `max_count` triggers its action whenever that defect type is tapped ("tear: always reject"). The Task 6 pseudocode would return accept in that case. | P2 | | proposed |
| C-022 | 2026-11-29 | New error code `NOT_FOUND` (HTTP 404): unknown batch or other row, and any row of another unit (never 403, so ids do not leak). `append_record` also raises `BAD_SHAPE` when `record.batch_id` differs from the `batch_id` argument, and `DUPLICATE_REQUEST` when a serial is already recorded in the batch under another key. A retry with the original key still returns the original hash after the batch is locked. | P2 | | proposed |
| C-023 | 2026-11-29 | Auth failures use the normal error shape with new codes `UNAUTHENTICATED` (401, `WWW-Authenticate: Bearer`), `FORBIDDEN` (403, wrong role) and `TOO_MANY_ATTEMPTS` (429, `Retry-After`). Every bad login gets the same message. Lockout: 5 failures in 5 minutes per unit+name and per client address. | P2 | | proposed |
| C-024 | 2026-11-29 | Login is `POST /auth/login {unit_id, name, secret}` for both roles (names are unique per unit, not globally). Session tokens carry `typ=session, sub=user_id, unit, role`; the role is re-checked against the user row on every request. Records set `operator_id` to the logged-in operator's `user_id`. | P2 | | proposed |
| C-025 | 2026-11-29 | Buyer magic links: bound to one batch, issued only for `signed`/`amended` batches, default 14 days (max 30), revocable (`buyer_links` table). A buyer sees only rows of that batch; tables without `batch_id` are invisible to buyers. The token is shown once. | P2 | | proposed |
| C-026 | 2026-11-29 | Every tenant table must have `unit_id` (and `batch_id` when buyers may read it) so `scoped()` can filter it. Applies to `models_vision.py` (P1) and `models_buyer.py` (P3). | P2 | | proposed |
| C-027 | 2026-11-29 | `vision.current_model(product_id)` returns `ModelPin` (`schemas/batch.py`): `{model_version, threshold_pass, threshold_unsure, status}`, six-decimal strings with 0 < pass < unsure. Anything else makes batch creation answer `BAD_SHAPE`. Details C-009. | P2 | | proposed |
| C-028 | 2026-11-29 | Product and batch ids are generated by the server (`P-01`, `B-001`, unique across all units). Clients never choose them, so a "taken" answer can never reveal another unit's id. The owner's own code goes in `lot_id`. | P2 | | proposed |
| C-029 | 2026-11-29 | ROI = `RoiTemplate {x, y, w, h, ref_width, ref_height}` in pixels of the reference capture. Editable until the product's first scan or an explicit lock; an edit before any scan re-pins the product's open batches. After that, edits answer `BAD_TRANSITION`. | P2 | | proposed |
| C-030 | 2026-11-29 | A batch can be opened only when the product has an ROI and an active rule set (`RULESET_MISSING` otherwise). It pins copies of: rule set id/version/sha256, model pin, ROI, buyer limits. States: open ⇄ complete → signed → amended; completion is refused while `vision.pending_scans()` is non-empty (`PENDING_SCANS` with the list). | P2 | | proposed |
| C-031 | 2026-11-29 | New rules function `rules.pinned_rule_set(batch_id) -> RuleSet | None`: the rule set the batch pinned, re-hashed on load (`VERIFY_FAILED` if a stored row was altered). | P2 | | proposed |
| C-032 | 2026-11-29 | `rules.apply()` semantics: `rule_id = "R-{defect_type}-{version}"`; severity exactly at `max_area_pct` is within the limit; count limit counts this defect plus earlier ones of the same type on the item; a triggered rule with action `accept` still accepts. `reason` ∈ `NO_RULE_FOR_TYPE`, `NO_LIMITS`, `AREA_OVER_LIMIT`, `COUNT_OVER_LIMIT`, both joined with `+`, `WITHIN_LIMITS`. | P2 | | proposed |
| C-033 | 2026-11-29 | Defect-type names are lower-case identifiers `^[a-z][a-z0-9_]{1,31}$` (`stain`, `edge_tear`) everywhere: rules, operator taps, limit samples, reports. | P2 | | proposed |
| C-034 | 2026-11-29 | Rule sets are never edited: each change is a new version `v1, v2, ...` (new sha256, which covers the version too). Every rule starts unconfirmed; only a draft with all rules confirmed by the owner can be activated, which retires the previous active version. Confirmations are workflow state, not part of the hash. `source_sha256` = sha256 of the buyer's spec text (NFC, UTF-8) or supplied directly. | P2 | | proposed |
| C-035 | 2026-11-29 | Limit samples: one per (product, defect type, kind ∈ worst_acceptable / least_unacceptable), a new upload replaces it. Area = sum of `regions[].area_pct_of_roi` from `vision.detect`. `stale` when the product's current model differs; `agrees_with_rule` checks area ≤ limit (worst acceptable) or > limit (least unacceptable). | P2 | | proposed |
| C-036 | 2026-11-29 | Dispatch: all reasons are returned, the most serious decision wins. Re-inspect: nothing scanned, or coverage < minimum. Hold: defect rate > limit, unresolved UNSURE / pending scans, items flagged by a rule, more scans than items, blocking integrity flags (a lot-card mismatch; a record scored with a model or thresholds other than the batch's pinned ones). Equal to a limit is within it. No buyer limits on the batch → Hold. Counts use final verdicts only. Reasons carry numbers: "defect rate 10.0% (10 of 100) above limit 5.0%". | P2 | | proposed |
| C-037 | 2026-11-29 | AQL block reads only `data/aql_plan.json` (format in `docs/aql_plan.md`; values from the buyer or a licensed ISO 2859-1 copy, never typed from memory). Status `ok` / `not_configured` / `invalid_plan` / `lot_not_covered`. `meets` is null while any FAIL item's defect type is unclassified; a 100% inspection is labelled an optional comparison. | P2 | | proposed |
| C-038 | 2026-11-29 | Signing key: one Ed25519 key per unit (stable fingerprint across batches), created by an owner (`POST /signoff/key`), stored as `data/keys/<unit>.pem` encrypted with that owner's password; public half in `signing_keys`. New codes `REAUTH_FAILED` (403, password re-entry failed; counts towards lockout) and `SIGNING_KEY_MISSING` (409). | P2 | | proposed |
| C-039 | 2026-11-29 | Sign-off (`POST /batches/{id}/sign {password, buyer_email?}`): access check, password, then one write-locked transaction: status complete, no pending scans, chain re-verified (tip = batch tip), `report.manifest()` built first, covers `{root, rules, manifest, lot}` signed, signature + exact manifest stored, status signed, buyer message queued. Any failure leaves the batch unsigned. After commit: message sent (statuses `sent`/`failed`/`not_configured`/`no_recipient`, retry `POST /batches/{id}/notify`), `report.build()` best effort. With `buyer_email`, a 14-day buyer link is created and put in the message. | P2 | | proposed |
| C-040 | 2026-11-29 | Amendments: only on signed/amended batches, owner + password. Record `{amendment_id, batch_id, seq, lot_id, kind ∈ correction/note/dispute/rescan_result, reason, details, created_by, created_at, prev_hash}` (first `prev_hash` = batch root), hash = sha256(canonical(record)), signature over `canonical({amendment, batch_root, lot})`. First amendment moves the batch to `amended`; signed data is never edited. | P2 | | proposed |
| C-041 | 2026-11-29 | Only `api/signoff.py` may sign; only `trust/signoff.py` may import `trust/signing.py`. Enforced by an AST test over all app code. | P2 | | proposed |
| C-042 | 2026-11-29 | Bundle: `bundle.json` = `{manifest, records, signature, rules, report_manifest, review, rescan_config, amendments}`; `bundle.zip` = bundle.json + the separate files + README (fixed timestamps, deterministic). Exported only for signed/amended batches and only if it passes `verify_bundle` first. `rescan_config = {model_version, threshold_pass, threshold_unsure, rule_set_version, p0, shipped_scores {count, median, p95}}` (p95 nearest rank over final-PASS scores). Images not included yet. Download: `GET /batches/{id}/bundle` and `/bundle.zip` (staff, or the buyer of that batch). | P2 | | proposed |
| C-043 | 2026-11-29 | Verifier checks (page and `verify_bundle`): `records`, `chain` (links + ends at signed root), `signature` (Ed25519 over canonical(covers), fingerprint, lot), `manifest` (manifest and rules hashes + recomputed counts), `buyer` (root / fingerprint vs the buyer's copy; `skip` if none entered), `amendments` when present. Recomputed manifest fields (settles C-013): `scanned`, `pass`, `fail` (final verdicts), `unsure_resolved` (= records with `ai_verdict` unsure), `defect_rate` (= fail/scanned, six decimals, banker's rounding); only fields present in the manifest are compared. Label "Records Intact" / "Records NOT intact". | P2 | | proposed |
| C-044 | 2026-11-29 | Verifier link format: `index.html#root=<64 hex>&fp=<16 hex>` pre-fills the buyer's copy (for the report's QR code). The page is one self-contained file built by `scripts/build_verifier.py` from `verifier/src/` + vendored noble-ed25519 2.3.0 (MIT) as the fallback when the browser lacks Web Crypto Ed25519. | P2 | | proposed |
| C-045 | 2026-12-01 | Batch responses carry `allowed_actions` for the caller's role. Owner: open → complete; complete → reopen, sign; signed/amended → amend, download. Operator: open → scan; signed/amended → download. Buyer: signed/amended → download. `GET /batches/{id}/dashboard` (staff): figures (same `stats_from_records`), yield, override rate, per-operator FAIL-override rate, second-opinion counts, dispatch (null with a note when P1's pending scans are unavailable). | P2 | | proposed |
| C-046 | 2026-12-01 | Every API response: `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, plus `X-Demo-Mode: true` in demo mode. CORS: configured origins only, methods GET/POST/PUT, headers Authorization/Content-Type, no cookies. | P2 | | proposed |
| C-047 | 2026-12-01 | `schemas/detection.py`: `GateResult` gains `glare_pct` (SixDec, default "0.000000") and `aligned` (bool or null = not attempted). New `Thresholds` (returned by `calibrate`) and `SampleFlag` (returned by `health_check`, reason outlier / near_duplicate / quality). | P1 | | proposed |
| C-048 | 2026-12-01 | New vision function `score_for_scan(frames, model_ref, threshold_pass) -> (DetectionResult, representative frame index, sha256 of its network input)`: scores with the batch's pinned model, regions measured at the batch's pinned PASS threshold. Used by the scan route only. The stub's `pending_scans` reads the real `scored_scans` table, so completion is blocked in stub mode too. | P1 | | proposed |
| C-049 | 2026-12-01 | Scan flow: serial = `<batch_id>-NNNN`. PASS is appended at scan time (idem_key = the scan's). FAIL waits for a defect type; UNSURE waits for pass/fail + reason (+ type if fail). Overriding a FAIL to pass needs a reason; a passed item has no defect type. `human_override` is set for every UNSURE decision and for an overridden FAIL. Final verdict uses `rules.engine.final_verdict` (C-011). `camera_id` = "label WxH"; `lot_card_match` null until Task 9. 1–3 frames accepted. | P1 | | proposed |
| C-050 | 2026-12-01 | `severity_pct` = summed area of the anomaly-map regions above the batch's pinned PASS threshold, % of the ROI (map at model input size, glare excluded); "0.000000" for PASS. | P1 | | proposed |
| C-051 | 2026-12-01 | `model_version` = `pm-` + 12 hex of sha256(settings: backbone, input size, ROI, CLAHE, card target, coreset ratio + bank bytes + grid). Calibration: each sample scored without its own bank rows; PASS = held-out max + max(5% spread, 2% of max); UNSURE = PASS + max(50% spread, 10% of max); at least 10 samples; equality goes to the better band. A changed ROI means NO_MODEL until rebuilt. | P1 | | proposed |
| C-052 | 2026-12-01 | P1 routes: `GET/POST /products/{id}/samples`, `GET /products/{id}/samples/health`, `POST /products/{id}/samples/{sample_id}/decision`, `GET/POST /products/{id}/model`, `GET /products/{id}/capture-settings`, `POST /scans`, `POST /scans/{serial}/decision`, `GET /scans/{serial}`, `GET /scans/{serial}/heatmap`, `GET /batches/{id}/pending-scans`. Tables `setup_samples`, `vision_models`, `scored_scans`. Setting `VISION_BACKBONE` (resnet18 / wide_resnet50_2 / tiny-random for tests). | P1 | | proposed |
| C-053 | 2026-12-02 | Approvals (Task 8b): table `approvals` (kind `add_sample` / `new_model`, status pending / approved / rejected). When an operator passes an item the detector called UNSURE or FAIL, its photo is proposed as a good sample (one per scan). Approving adds it (through the quality gate); after 5 approved new samples a `new_model` is proposed. `POST /approvals/{id}/preview` builds the candidate (not current) and shows before/after thresholds; approve makes it current; running batches keep their pinned model. Routes `GET /approvals`, `GET /approvals/{id}/image`, `POST /approvals/{id}/preview\|approve\|reject` (owner). New vision functions `activate_model`, `samples_since_current`; `train(product_id, make_current=True)`. | P1 | | proposed |
| C-054 | 2026-12-02 | Changes C-050: the anomaly map only LOCATES a defect (above the batch's PASS threshold and 50% of the item's peak); the area is the count of input pixels inside that spot whose colour is outside the good samples' range (any channel more than 3.5 std from the mean, stored with the model), falling back to the spot's own area when nothing stands out (texture-only defects). On synthetic data the error fell from +17 to +0.1 percentage points. `scripts/eval.py` reports this error on the real test split. | P1 | | proposed |
| C-055 | 2026-12-02 | Task 9. **Lot card**: a QR code `LOT:<code>` (print with `scripts/lot_card.py`) is read from the scan's frame outside the ROI; the record's `lot_card_match` = code == batch `lot_id`, **null** when no card is readable (never a guessed false). New vision function `read_lot_card(frame, roi) -> str \| None` (stub: None). **Repeated photo**: a scan whose full-resolution frame hash was already sent for another serial in the batch gets `duplicate_of` (identical-looking items cannot be told apart reliably from appearance, measured on synthetic data, so only repeated photos are flagged). Both add an operator warning to `ScanResponse.messages` (now also used for scored scans) and appear in `GET /batches/{id}/scan-flags` (`duplicate_photo`, `lot_card_mismatch`). **Capability**: `scripts/eval.py` reports the detection limit (smallest labelled area from which every defect was caught, at least 5 such). **Drift**: `GET /products/{id}/drift` (staff): median score of the last 50 detector-passed scans vs the held-out median, as a position towards the PASS limit (ok < 0.35, watch < 0.70, drift). | P1 | | proposed |
| C-056 | 2026-12-02 | New P3 contract schemas: `report_manifest`, `batch_stats`, `rescan_result`, `batch_review`. Field names follow `demo_manifest()`; counts are integers, rates and scores six-decimal strings. Only `batch_id`, `generator` and `flags` are required; the stub manifest has no count fields (the verifiers check a count only when it is present). | P3 | | proposed |
| C-057 | 2026-12-03 | Real report service (P3). The manifest lives in `services/report/manifest_builder.py`, not `manifest.py`: `report/__init__.py` defines a function `manifest`, and a submodule of the same name would replace it. `manifest()` refuses open batches (`BAD_TRANSITION`) and empty ones (`EMPTY_BATCH`); it includes `shipped_scores` (the C-012 decision). `build()` returns an HTML file path until the PDF step (Task 3). `db/models_buyer.py` has 8 tables (batch_stats, history_imports, rescans, alerts, review_traces, reports, buyer_outcomes, disputes) with `unit_id` on every row and no foreign keys. **create_all never adds columns to existing tables: after anyone adds a column (P1, P2 or P3 models), everyone deletes `data/inspect_chain.db` and runs `python scripts/seed_demo.py` again.** | P3 | | proposed |
| C-058 | 2026-12-05 | Quality history importer (P3, Task 9): `history.import_bundle(path, *, unit_id, created_by, buyer_root, expected_fingerprint)`. `buyer_root` and `expected_fingerprint` are required and never read from the bundle (otherwise a re-signed bundle would pass). P2's `verify_bundle` runs first; a refused bundle writes a committed `refused` row in `history_imports` and no `batch_stats` row. Idempotent on (unit, batch, bundle hash). `import_signed_batch(batch_id, who)` uses `Batch.chain_tip` and the stored fingerprint. Logged by P2 at the P3 handover. | P3 | | proposed |
| C-059 | 2026-12-06 | **Factory accounts.** New public routes `POST /auth/register`, `/auth/verify-email`, `/auth/verify-mobile`, `/auth/verify-otp`, `/auth/resend-otp`, `/auth/forgot-password`, `/auth/reset-password`; `POST /auth/logout` (any role; buyers: no-op). `POST /auth/login` also accepts `{identifier (username or email), password, remember_me, channel}`; the unit form is unchanged. Any user with an account row (verified email + mobile) gets `OtpChallengeOut` instead of a token, whichever form they use; operators and seeded owners still get a token directly. A sign-up creates nothing until both codes are confirmed; then one write transaction creates unit `UNIT-nnn` (the factory ID), `factory_profiles`, the owner `users` row and `user_accounts`. Codes: 6 digits, HMAC-SHA256 only, 10 min, 5 wrong attempts, 30 s resend cooldown, 5 sends per request, 10 sends per address per hour; wrong login codes count towards the account lockout. Session tokens gain `ver` (must equal `user_accounts.token_version`; a password reset bumps it, ending every session) and are refused after logout (`revoked_tokens`); "remember me" = REMEMBER_ME_DAYS. Reset tokens (`typ: reset`) are single use and never accepted as sessions. Password policy for accounts: 10+ characters, three of lower/upper/digit/symbol, not containing the username or email name. Forgot-password answers the same for unknown accounts. `GET /auth/me` adds `factory` for staff (email/mobile for owners only; buyers' answer unchanged). New error codes `OTP_INVALID` (422), `OTP_EXPIRED` (422), `OTP_DELIVERY_FAILED` (503). New tables only (`factory_profiles`, `user_accounts`, `pending_registrations`, `otp_challenges`, `revoked_tokens`, `auth_events`), so existing databases need no re-seed. Delivery: SMTP (existing settings) and SMS via Twilio or a webhook; without a provider codes go to the server log, never when APP_ENV=prod. | P2 | | proposed |