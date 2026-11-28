// Verifier tests: source modules AND the built single-file page, both Ed25519 engines.
// Usage: node verifier/tests/verify.test.mjs     (exit code 0 = all passed)
// Also run by pytest (tests/p2/test_verifier.py).

import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import vm from "node:vm";
import { verifyBundle, ratio6 } from "../src/verify.js";

const here = (p) => fileURLToPath(new URL(p, import.meta.url));
const load = (name) => JSON.parse(readFileSync(here(`../sample_bundle/${name}`), "utf8"));
const expected = load("expected.json");
const clone = (x) => JSON.parse(JSON.stringify(x));

// the built page, run in this realm without a DOM
vm.runInThisContext(readFileSync(here("../index.html"), "utf8").split("<script>")[1].split("</script>")[0]);
const built = globalThis.InspectChainVerifier;

const failures = [];
let passed = 0;
const status = (res) => Object.fromEntries(res.checks.map((c) => [c.id, c.status]));
function check(name, cond, info) {
  if (cond) passed++;
  else failures.push(`${name}${info ? `: ${JSON.stringify(info)}` : ""}`);
}

const buyer = { buyerRoot: expected.buyer_held_root, expectedFingerprint: expected.owner_fingerprint };
const tamperedAt = expected["bundle_tampered.json"].failed_index;

for (const [impl, verify] of [["src", verifyBundle], ["built", built.verifyBundle]]) {
  for (const engine of ["webcrypto", "noble"]) {
    const tag = `${impl}/${engine}`;

    let r = await verify(load("bundle.json"), { ...buyer, engine });
    check(`${tag} original intact`, r.ok && r.label === "Records Intact", status(r));
    check(`${tag} five checks pass`, ["records", "chain", "signature", "manifest", "buyer"].every((id) => status(r)[id] === "pass"), status(r));
    check(`${tag} engine used`, r.engine === engine, r.engine);
    check(`${tag} flags listed`, r.flags.length === 5 && r.flags.includes("LOT_CARD_MISMATCH: 1"), r.flags);
    check(`${tag} images note`, r.notes.some((n) => n.includes("image hashes were not checked")));

    r = await verify(load("bundle_tampered.json"), { ...buyer, engine });
    check(`${tag} tampered fails at the edited record`, !r.ok && status(r).chain === "fail" && r.failedIndex === tamperedAt, { st: status(r), i: r.failedIndex });
    check(`${tag} tampered serial`, r.failedSerial === expected["bundle_tampered.json"].serial_id, r.failedSerial);

    r = await verify(load("bundle_resigned.json"), { engine });
    check(`${tag} re-signed looks intact without the buyer copy`, r.ok, status(r));
    r = await verify(load("bundle_resigned.json"), { ...buyer, engine });
    check(`${tag} re-signed fails against the buyer copy`, !r.ok && status(r).buyer === "fail" && status(r).signature === "pass", status(r));
    r = await verify(load("bundle_resigned.json"), { buyerRoot: expected.buyer_held_root, engine });
    check(`${tag} re-signed: root alone catches it`, !r.ok && status(r).buyer === "fail");

    // more tampering
    let b = load("bundle.json");
    b.signature.value = b.signature.value.replace(/^./, (c) => (c === "0" ? "1" : "0"));
    r = await verify(b, { engine });
    check(`${tag} bad signature`, !r.ok && status(r).signature === "fail", status(r));

    b = load("bundle.json");
    b.signature.covers.lot = "LOT-OTHER";
    r = await verify(b, { engine });
    check(`${tag} report reused for another lot`, !r.ok && status(r).signature === "fail", status(r));

    b = load("bundle.json");
    b.report_manifest.fail = 3;
    r = await verify(b, { engine });
    check(`${tag} edited manifest`, !r.ok && status(r).manifest === "fail", status(r));

    b = load("bundle.json");
    b.rules.rules[0].max_area_pct = "9.000000";
    r = await verify(b, { engine });
    check(`${tag} loosened rules`, !r.ok && status(r).manifest === "fail", status(r));

    b = load("bundle.json");
    b.records[99].detector_score = "0.999999";
    r = await verify(b, { engine });
    check(`${tag} last record edited`, !r.ok && status(r).chain === "fail" && r.failedIndex === 99, { st: status(r), i: r.failedIndex });

    b = load("bundle.json");
    b.records[5].detector_score = 0.3125;
    r = await verify(b, { engine });
    check(`${tag} float smuggled in`, !r.ok && status(r).records === "fail" && r.failedIndex === 5, status(r));

    b = load("bundle.json");
    b.records.splice(10, 1);
    r = await verify(b, { engine });
    check(`${tag} deleted record`, !r.ok && status(r).chain === "fail", status(r));

    r = await verify({ hello: "world" }, { engine });
    check(`${tag} not a bundle`, !r.ok && status(r).bundle === "fail", status(r));
  }
}

check("ratio6 rounding", ratio6(1, 3) === "0.333333" && ratio6(2, 3) === "0.666667" && ratio6(10, 100) === "0.100000" && ratio6(1, 8000000) === "0.000000" && ratio6(3, 2000000) === "0.000002", null);

if (failures.length) {
  console.error(failures.join("\n"));
  console.error(`\n${failures.length} failed, ${passed} passed`);
  process.exit(1);
}
console.log(`verifier: ${passed} checks passed (source + built page, webcrypto + noble)`);
