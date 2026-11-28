// Reads [{bundle, buyerRoot, expectedFingerprint}, ...] as JSON on stdin and prints the
// verifier's verdict for each: {ok, label, failedIndex, checks: {id: status}}.
// Used by tests/p2/test_verifier.py to compare the JS and Python verifiers.

import { verifyBundle } from "../src/verify.js";

let input = "";
process.stdin.setEncoding("utf8");
for await (const chunk of process.stdin) input += chunk;

const out = [];
for (const c of JSON.parse(input)) {
  const r = await verifyBundle(c.bundle, { buyerRoot: c.buyerRoot || "", expectedFingerprint: c.expectedFingerprint || "" });
  out.push({ ok: r.ok, label: r.label, failedIndex: r.failedIndex,
             checks: Object.fromEntries(r.checks.map((x) => [x.id, x.status])) });
}
process.stdout.write(JSON.stringify(out));
