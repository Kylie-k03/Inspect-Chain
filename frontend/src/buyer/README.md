# Buyer screens: owned by P3

Report view, re-scan screen, quality history, buyer portal.

- Route: `/buyer/*` in `src/App.tsx` currently shows a placeholder. Buyer magic links arrive as
  `/buyer#token=<token>`: read the token from `location.hash`, keep it in memory or sessionStorage,
  and send it as `Authorization: Bearer <token>`.
- Use `request()` from `src/lib/api.ts`. A buyer token only sees its one batch
  (`GET /batches/{id}`, `/signature`, `/bundle`, `/amendments`).
- The verifier lives at `verifier/index.html`; link to it with `#root=<root>&fp=<fingerprint>`.
