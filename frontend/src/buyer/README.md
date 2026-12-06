# Buyer screens

Everything a buyer reaches from the supplier's sign-off message. Mounted at `/buyer/*` by
`BuyerApp.tsx` (R-32).

| Address | Page |
|---|---|
| `/buyer#token=<token>` | The link from the message. The token is kept for this tab (`lib/buyer.ts`, its own sessionStorage key, never mixed with a staff session) and removed from the address bar at once; the portal opens. |
| `/buyer` | `Portal.tsx`: the supplier's signed decision and figures, View report / Download PDF / Download bundle, root hash and key fingerprint, accept or reject with notes, re-scan, quality history, report a problem. |
| `/buyer/report` | The report on the page (`shared/ReportView.tsx`, sandboxed frame) with Download PDF. |
| `/buyer/rescan` | `Rescan.tsx`: 5 to 10 received items with the camera, small-sample check. |
| `/buyer/history` | `History.tsx`: the product's p-chart and rows. |

No token, or an expired or withdrawn link (any 401): "This link has expired or is not valid. Ask
the supplier to send you a new link." An unsigned batch: "Not ready yet".

API calls use `request(path, { as: "buyer" })` from `src/lib/api.ts`, which sends the buyer token.
A buyer token only sees its one batch; everything else is 404 on the server.
