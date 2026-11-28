// Bundle verification for the static verifier. Owner: P2. P2 Task 9.
//
// Pure logic, no DOM: the same code runs in the page and in Node tests. Mirrors
// backend/app/services/trust/bundle_verify.py (tests/p2/test_verifier.py checks they agree).
//
// Every hash is RECOMPUTED here from the bundle content; no hash or "pass" flag shipped in the
// bundle is ever trusted. Five checks, plus amendments when present:
//   records    every record can be hashed (canonical JSON: no floats, NFC, safe integers)
//   chain      each record links to the previous one and the chain ends at the signed root
//   signature  Ed25519 over canonical(covers), key fingerprint, lot
//   manifest   report manifest and rule set match the signed hashes; counts recomputed
//   buyer      root and key fingerprint match the buyer's own copy (from the sign-off message)
// Wording: "Records Intact" with the audit flags listed (project wording rules apply).

import { canonical, canonicalBytes, sha256Hex } from "./canonical.js";
import { verifyAsync as nobleVerifyAsync } from "../vendor/noble-ed25519-2.3.0.js";

export const GENESIS = "0".repeat(64);
const HEX64 = /^[0-9a-f]{64}$/;
const HEX128 = /^[0-9a-f]{128}$/;
const COUNT_FIELDS = ["scanned", "pass", "fail", "unsure_resolved", "defect_rate"];

export function hexToBytes(hex) {
  if (typeof hex !== "string" || hex.length % 2 || /[^0-9a-f]/i.test(hex)) throw new Error("bad hex");
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(hex.substr(i * 2, 2), 16);
  return out;
}

/** Ed25519 check: native Web Crypto when the browser has it, else the vendored noble library. */
export async function verifyEd25519(publicKeyHex, message, signatureHex, engine = "auto") {
  const pub = hexToBytes(publicKeyHex);
  const sig = hexToBytes(signatureHex);
  if (engine !== "noble") {
    let key = null;
    try {
      key = await globalThis.crypto.subtle.importKey("raw", pub, { name: "Ed25519" }, false, ["verify"]);
    } catch (e) {
      if (engine === "webcrypto") throw e; // forced, and not supported here
    }
    if (key) return { ok: await globalThis.crypto.subtle.verify({ name: "Ed25519" }, key, sig, message), engine: "webcrypto" };
  }
  // strict RFC 8032 rules, like Python's cryptography package and native Web Crypto
  return { ok: await nobleVerifyAsync(sig, message, pub, { zip215: false }), engine: "noble" };
}

export async function fingerprintOf(publicKeyHex) {
  return (await sha256Hex(hexToBytes(publicKeyHex))).slice(0, 16).toUpperCase();
}

export function groupFingerprint(fp) {
  return (fp || "").replace(/(.{4})(?=.)/g, "$1 ");
}

/** num/den as a six-decimal string, banker's rounding, exact (BigInt). Same as Python fmt6. */
export function ratio6(num, den) {
  const n = BigInt(num) * 1000000n;
  const d = BigInt(den);
  let q = n / d;
  const r2 = 2n * (n % d);
  if (r2 > d || (r2 === d && q % 2n === 1n)) q += 1n;
  const s = q.toString().padStart(7, "0");
  return `${s.slice(0, -6)}.${s.slice(-6)}`;
}

/** Report-manifest fields recomputed from the records (contract C-013). */
export function recomputeCounts(records) {
  const fail = records.filter((r) => r.final_verdict === "fail").length;
  return {
    scanned: records.length,
    pass: records.filter((r) => r.final_verdict === "pass").length,
    fail,
    unsure_resolved: records.filter((r) => r.ai_verdict === "unsure").length,
    defect_rate: records.length ? ratio6(fail, records.length) : null,
  };
}

function label(records, i) {
  const s = records[i] && typeof records[i] === "object" ? records[i].serial_id : null;
  return `record ${i}${s ? ` (${s})` : ""}`;
}

const isObj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const yieldToUi = () => new Promise((res) => setTimeout(res, 0));

export async function verifyBundle(bundle, opts = {}) {
  const { buyerRoot = "", expectedFingerprint = "", onProgress = null, engine = "auto" } = opts;
  const checks = [];
  const add = (id, title, status, detail) => checks.push({ id, title, status, detail });
  const result = { ok: false, label: "Records NOT intact", checks, failedIndex: null,
                   failedSerial: null, tip: null, engine: null, flags: [], notes: [] };

  if (!isObj(bundle) || !Array.isArray(bundle.records) || !isObj(bundle.signature) || !isObj(bundle.signature.covers)) {
    add("bundle", "Bundle file", "fail", "This is not an Inspect Chain bundle (records or signature missing).");
    return result;
  }
  const records = bundle.records;
  const sig = bundle.signature;
  const covers = sig.covers;
  const meta = isObj(bundle.manifest) ? bundle.manifest : {};
  const fail = (i) => { result.failedIndex = i; result.failedSerial = isObj(records[i]) ? records[i].serial_id ?? null : null; };

  // 1. records: every record hashed here
  const hashes = [];
  let recordsOk = true;
  for (let i = 0; i < records.length; i++) {
    if (!isObj(records[i])) { recordsOk = false; fail(i); add("records", "Record hashes", "fail", `${label(records, i)} is not a JSON object.`); break; }
    try {
      hashes.push(await sha256Hex(canonical(records[i])));
    } catch (e) {
      recordsOk = false; fail(i);
      add("records", "Record hashes", "fail", `${label(records, i)} cannot be hashed: ${e.message}`);
      break;
    }
    if (onProgress && i % 250 === 0) { onProgress(i, records.length); await yieldToUi(); }
  }
  if (onProgress) onProgress(records.length, records.length);
  if (recordsOk) add("records", "Record hashes", "pass", `All ${records.length} record hashes recomputed in this browser.`);

  // 2. chain: links, and the chain ends at the signed root
  let tip = null;
  if (!recordsOk) {
    add("chain", "Hash chain", "skip", "Not checked: a record could not be hashed.");
  } else {
    let prev = GENESIS;
    let broken = null;
    for (let i = 0; i < records.length; i++) {
      if (records[i].prev_record_hash !== prev) {
        broken = i === 0 ? { i: 0, msg: `${label(records, 0)} does not start from the genesis hash.` }
          : { i: i - 1, msg: `${label(records, i - 1)} was altered: its hash no longer matches the link stored in ${label(records, i)}. Every later record is affected.` };
        break;
      }
      prev = hashes[i];
    }
    tip = records.length ? hashes[hashes.length - 1] : GENESIS;
    result.tip = tip;
    if (broken) { fail(broken.i); add("chain", "Hash chain", "fail", broken.msg); }
    else if (tip !== covers.root) {
      fail(records.length - 1);
      add("chain", "Hash chain", "fail", `The chain ends at ${tip.slice(0, 12)}…, but the owner signed root ${String(covers.root).slice(0, 12)}…: the last record was altered.`);
    } else add("chain", "Hash chain", "pass", `Chain intact from the genesis hash to the signed root ${tip.slice(0, 12)}…`);
  }

  // 3. signature
  const sigProblems = [];
  if (!HEX64.test(sig.public_key || "")) sigProblems.push("public key is malformed");
  if (!HEX128.test(sig.value || "")) sigProblems.push("signature value is malformed");
  for (const k of ["root", "rules", "manifest"]) if (!HEX64.test(covers[k] || "")) sigProblems.push(`covers.${k} is malformed`);
  if (typeof covers.lot !== "string") sigProblems.push("covers.lot is missing");
  if (!sigProblems.length) {
    const fp = await fingerprintOf(sig.public_key);
    if (fp !== sig.fingerprint) sigProblems.push("the key fingerprint does not belong to the public key");
    if (meta.key_fingerprint !== undefined && meta.key_fingerprint !== fp) sigProblems.push("manifest.json names a different key fingerprint");
    if (meta.lot_id !== undefined && meta.lot_id !== covers.lot) sigProblems.push("the signed lot differs from the bundle's lot");
    let v = { ok: false, engine: null };
    try {
      v = await verifyEd25519(sig.public_key, canonicalBytes(covers), sig.value, engine);
    } catch (e) {
      sigProblems.push(`signature could not be checked: ${e.message}`);
    }
    result.engine = v.engine;
    if (v.engine && !v.ok) sigProblems.push("the Ed25519 signature does not match the signed content");
  }
  if (sigProblems.length) add("signature", "Owner signature", "fail", sigProblems.join("; ") + ".");
  else add("signature", "Owner signature", "pass", `Ed25519 signature valid (${result.engine}). Key fingerprint ${groupFingerprint(sig.fingerprint)}, lot ${covers.lot}.`);

  // 4. report manifest and rules
  const manProblems = [];
  try {
    if (!isObj(bundle.report_manifest)) manProblems.push("the report manifest is missing");
    else if ((await sha256Hex(canonical(bundle.report_manifest))) !== covers.manifest) manProblems.push("the report manifest does not match the signed manifest hash");
    if (!isObj(bundle.rules) || (await sha256Hex(canonical(bundle.rules))) !== covers.rules) manProblems.push("the rule set does not match the signed rules hash");
  } catch (e) {
    manProblems.push(`cannot be hashed: ${e.message}`);
  }
  if (isObj(bundle.report_manifest) && recordsOk) {
    const counts = recomputeCounts(records);
    for (const f of COUNT_FIELDS) {
      if (f in bundle.report_manifest && bundle.report_manifest[f] !== counts[f]) {
        manProblems.push(`manifest ${f} is ${JSON.stringify(bundle.report_manifest[f])} but the records give ${JSON.stringify(counts[f])}`);
      }
    }
  }
  if (manProblems.length) add("manifest", "Report manifest", "fail", manProblems.join("; ") + ".");
  else add("manifest", "Report manifest", "pass", "Report numbers and rule set match the signature; counts recomputed from the records.");

  // 5. the buyer's own copy
  const wantRoot = (buyerRoot || "").trim().toLowerCase();
  const wantFp = (expectedFingerprint || "").replace(/\s+/g, "").toUpperCase();
  if (!wantRoot && !wantFp) {
    add("buyer", "Your copy of the root", "skip", "Not compared: enter the root hash (and key fingerprint) from the sign-off message.");
  } else {
    const p = [];
    if (wantRoot && wantRoot !== tip) p.push(`the bundle's root ${String(tip).slice(0, 12)}… differs from your copy ${wantRoot.slice(0, 12)}…`);
    if (wantRoot && wantRoot !== covers.root) p.push("the signed root differs from your copy");
    if (wantFp && wantFp !== sig.fingerprint) p.push(`signed with key ${groupFingerprint(sig.fingerprint)}, your copy says ${groupFingerprint(wantFp)}`);
    if (p.length) add("buyer", "Your copy of the root", "fail", p.join("; ") + ". The records were rebuilt or re-signed after sign-off.");
    else add("buyer", "Your copy of the root", "pass", "Root hash and key fingerprint match the copy you received at sign-off.");
  }

  // amendments (after sign-off), when present
  const amendments = Array.isArray(bundle.amendments) ? bundle.amendments : [];
  if (amendments.length) {
    let prev = covers.root;
    let problem = null;
    for (let i = 0; i < amendments.length && !problem; i++) {
      const a = amendments[i];
      try {
        const h = await sha256Hex(canonical(a.record));
        if (h !== a.record_hash) problem = `amendment ${i} does not match its hash`;
        else if (a.record.prev_hash !== prev || a.record.seq !== i) problem = `amendment ${i} is out of order`;
        else {
          const msg = canonicalBytes({ amendment: h, batch_root: covers.root, lot: covers.lot });
          const v = await verifyEd25519(sig.public_key, msg, a.signature, engine);
          if (!v.ok) problem = `amendment ${i} signature does not verify`;
        }
        prev = h;
      } catch (e) {
        problem = `amendment ${i} cannot be checked: ${e.message}`;
      }
    }
    if (problem) add("amendments", "Amendments", "fail", problem + ".");
    else add("amendments", "Amendments", "pass", `${amendments.length} signed amendment(s), chained from the signed root.`);
  }

  // notes and audit flags
  if (!meta.images_included) result.notes.push("Image files are not included in this bundle: image hashes were not checked.");
  if (bundle.review != null) result.notes.push("The review section is advisory and is not covered by the signature.");
  const flags = isObj(bundle.report_manifest) && Array.isArray(bundle.report_manifest.flags) ? bundle.report_manifest.flags : [];
  result.flags = flags.map((f) => (isObj(f) ? `${f.code}${f.count !== undefined ? `: ${f.count}` : ""}` : String(f)));

  result.ok = checks.every((c) => c.status !== "fail");
  result.label = result.ok ? "Records Intact" : "Records NOT intact";
  return result;
}
