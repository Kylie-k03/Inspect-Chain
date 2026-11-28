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
| R-13 | 2026-11-29 | P2 → P1, P3 | Never import `services/trust/signing.py` or `signoff.py`, and never call `sign_batch` / `add_amendment`: `tests/p2/test_import_guard.py` scans all app code, agents included. | open |

## 6. Status

| Person | Done | Next | Blocked by |
|---|---|---|---|
| P1 | | Task 1 rig, Task 2 PatchCore + **vision stub (Day 1)** | |
| P2 | Task 1 skeleton, schemas, stub switch, stubs. Task 2 canonical JSON (Python + JS), hash chain, golden vectors, seed_demo + sample bundles. Task 3 core tables, concurrency-safe idempotent append (real `trust.append_record`), seed loads the DB. Task 4 logins (password / PIN / buyer magic link), role guards, lockout, `scoped()`, cross-unit test over every route. Task 5 products API, ROI lock, batches pinning rules/model/thresholds/ROI/limits, status machine, completion blocked by pending scans. Task 6 rules engine (`rules.apply`, Decimal), versioned hashed rule sets with per-rule owner confirmation, `rules.pinned_rule_set`, limit samples. Task 7 dispatch decision (`rules.dispatch_decision`, `GET /batches/{id}/dispatch`), integrity flags, AQL block from a buyer plan file. Task 8 unit signing key (encrypted), sign-off (manifest first, one locked transaction), batch lock, buyer message outbox + magic link, signed amendments, import guard. Task 9 bundle export (json + deterministic zip, verified before export), single-file static verifier (`verifier/index.html`, works from disk), Python mirror `verify_bundle`, JS/Python parity tests, checked in headless Edge | Task 10 owner console, demo mode, hardening | P1 `current_model` / `pending_scans` / `detect` (batch creation, completion and limit-sample upload answer 501 until then); P3 `report.manifest` stub (signing answers 501 until then); contract review (C-001..C-044) |
| P3 | | Task 1 manifest schema + **report stub (Day 1)**, Lyzr agents | |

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