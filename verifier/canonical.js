// Canonical JSON for the Inspect Chain verifier. Owner: P2.
//
// Must produce exactly the same bytes as backend/app/services/trust/canonical.py.
// tests/p2/golden_vectors.json pins this down; run: node verifier/tests/golden_vectors.test.mjs
//
// Rules: keys sorted, no spaces, UTF-8; only objects (ASCII keys), arrays, strings, safe
// integers, booleans and null; strings in NFC with no lone surrogates. No floats ever:
// scores are six-decimal strings.
//
// Works in browsers and in Node 20+ (both have globalThis.crypto.subtle and TextEncoder).

export class CanonicalError extends Error {
  constructor(message, path) {
    super(`${path || "<root>"}: ${message}`);
    this.name = "CanonicalError";
    this.path = path || "<root>";
  }
}

const ASCII = /^[\x00-\x7f]*$/;
const LONE_SURROGATE = /[\ud800-\udbff](?![\udc00-\udfff])|(?:^|[^\ud800-\udbff])[\udc00-\udfff]/;

function checkString(s, path) {
  const wellFormed = typeof s.isWellFormed === "function" ? s.isWellFormed() : !LONE_SURROGATE.test(s);
  if (!wellFormed) throw new CanonicalError("lone surrogate in string", path);
  if (s.normalize("NFC") !== s) throw new CanonicalError("string is not in Unicode NFC form", path);
}

function enc(value, path) {
  if (value === null || typeof value === "boolean") return JSON.stringify(value);
  if (typeof value === "number") {
    // Rejects floats, NaN, Infinity and integers beyond 2^53 - 1. (1.0 parses as 1 and passes:
    // the Python side refuses it, and a changed value changes the hash anyway.)
    if (!Number.isSafeInteger(value)) throw new CanonicalError("only safe integers are allowed; use a six-decimal string", path);
    return JSON.stringify(value); // -0 prints as "0", same as Python
  }
  if (typeof value === "string") {
    checkString(value, path);
    return JSON.stringify(value);
  }
  if (Array.isArray(value)) {
    return "[" + value.map((v, i) => enc(v, `${path}[${i}]`)).join(",") + "]";
  }
  if (typeof value === "object") {
    const keys = Object.keys(value);
    for (const k of keys) {
      if (!ASCII.test(k)) throw new CanonicalError(`non-ASCII key ${JSON.stringify(k)}`, path);
    }
    // Default sort compares UTF-16 code units; for ASCII keys that equals Python's order.
    // Sorting also undoes JavaScript's "integer-like keys first" property order.
    keys.sort();
    return "{" + keys.map((k) => JSON.stringify(k) + ":" + enc(value[k], path ? `${path}.${k}` : k)).join(",") + "}";
  }
  throw new CanonicalError(`type ${typeof value} is not allowed in hashed data`, path);
}

/** Canonical JSON text of a parsed JSON value. Throws CanonicalError. */
export function canonical(value) {
  return enc(value, "");
}

/** Canonical UTF-8 bytes. */
export function canonicalBytes(value) {
  return new TextEncoder().encode(canonical(value));
}

/** Lower-case hex SHA-256 of a string (UTF-8) or of bytes. */
export async function sha256Hex(data) {
  const bytes = typeof data === "string" ? new TextEncoder().encode(data) : data;
  const digest = await globalThis.crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** sha256 hex of canonical(value): record hashes, rule-set and manifest hashes. */
export async function canonicalSha256(value) {
  return sha256Hex(canonicalBytes(value));
}
