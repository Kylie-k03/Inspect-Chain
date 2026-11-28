// Runs tests/p2/golden_vectors.json against verifier/src/canonical.js.
// Usage: node verifier/tests/golden_vectors.test.mjs   (exit code 0 = all passed)
// Also run from pytest (tests/p2/test_chain.py) whenever Node is installed.

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { canonical, sha256Hex, CanonicalError } from "../src/canonical.js";

const vectorsPath = fileURLToPath(new URL("../../tests/p2/golden_vectors.json", import.meta.url));
const vectors = JSON.parse(readFileSync(vectorsPath, "utf8"));

const failures = [];
let passed = 0;

for (const v of vectors.accept) {
  let text;
  try {
    text = canonical(v.input);
  } catch (e) {
    failures.push(`accept/${v.name}: threw ${e.message}`);
    continue;
  }
  if (text !== v.canonical) {
    failures.push(`accept/${v.name}: canonical differs\n  js:     ${JSON.stringify(text)}\n  python: ${JSON.stringify(v.canonical)}`);
    continue;
  }
  const hash = await sha256Hex(text);
  if (hash !== v.sha256) {
    failures.push(`accept/${v.name}: sha256 ${hash} != ${v.sha256}`);
    continue;
  }
  passed++;
}

let skipped = 0;
for (const v of vectors.reject) {
  if (v.js_skip) {
    skipped++;
    continue;
  }
  let parsed;
  try {
    parsed = JSON.parse(v.json);
  } catch {
    passed++; // invalid JSON (e.g. NaN) is refused before canonical() runs
    continue;
  }
  try {
    canonical(parsed);
    failures.push(`reject/${v.name}: was accepted (${v.why})`);
  } catch (e) {
    if (e instanceof CanonicalError) passed++;
    else failures.push(`reject/${v.name}: unexpected error ${e}`);
  }
}

if (failures.length) {
  console.error(failures.join("\n"));
  console.error(`\n${failures.length} failed, ${passed} passed, ${skipped} skipped`);
  process.exit(1);
}
console.log(`golden vectors: ${passed} passed, ${skipped} skipped (JS cannot see 1.0 vs 1)`);
