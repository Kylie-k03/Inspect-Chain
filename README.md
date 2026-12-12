# Inspect Chain

**Submission overview: [SUBMISSION.md](SUBMISSION.md)**

Affordable AI inspection for small manufacturing units, and an audit trail a big buyer can check
for themselves. Tech4Bharat Hackathon, Problem 4.2 (Applied AI Systems).

An operator photographs each item; a few-shot anomaly detector (PatchCore) answers PASS, UNSURE
or FAIL; UNSURE goes to a human. Every scan becomes a record in a hash chain. The owner signs the
batch, and the buyer gets an audit report plus a signed bundle that a static web page can check
with no account and no server.

## Quick start

```
# Windows
.\make.ps1 install
.\make.ps1 test
.\make.ps1 dev            # http://localhost:8000/health

# macOS / Linux
make install && make test && make dev
```

Requires Python 3.11 and Node 20+. Team notes, conventions, requests and the contract log are in
[CONTEXT.md](CONTEXT.md).

Owner console (second terminal, after `.\make.ps1 dev`):

```
.\make.ps1 web-install        # once
python scripts/seed_demo.py   # demo unit U-01, owner "owner" / "demo-owner-pass"
.\make.ps1 web-dev            # http://localhost:5173
```

Verifier: open `verifier/index.html` in a browser and drop `verifier/sample_bundle/bundle.json` on it.

## Layout

```
backend/app/    FastAPI app: api/ routers, services/ (vision, capture, trust, rules, report,
                rescan, history), agents/, schemas/ (shared contracts), db/, core/
frontend/       operator, owner and buyer screens (Vite + React)
verifier/       static verifier page (works with the backend stopped)
scripts/        seed_demo, seed_history, export_bundle, voice clips
eval/           detection, lighting, human baseline, agent and buyer-side evaluations
tests/          contract/ (shared), p1/, p2/, p3/
data/           runtime data, models and keys (gitignored)
```
