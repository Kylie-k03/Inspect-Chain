// Exact decimal helpers. Hashed numbers are six-decimal strings; these never use floats.
// Owner: P2.

const PCT_INPUT = /^\d{1,3}(\.\d{1,4})?$/;
const SIX_INPUT = /^\d{1,3}(\.\d{1,6})?$/;
const SIX = /^\d+\.\d{6}$/;

/** "12.5" -> 12_500_000n (millionths). Callers validate the text first (max 6 decimals). */
function toMicro(text: string): bigint {
  const [whole, frac = ""] = text.split(".");
  return BigInt(whole) * 1_000_000n + BigInt((frac + "000000").slice(0, 6));
}

function microToSix(micro: bigint): string {
  const s = micro.toString().padStart(7, "0");
  return `${s.slice(0, -6)}.${s.slice(-6)}`;
}

/** "5" (percent typed by the owner) -> "0.050000" (fraction for the API). null if invalid. */
export function percentToFraction(text: string): string | null {
  const t = text.trim();
  if (!PCT_INPUT.test(t)) return null;
  const micro = toMicro(t); // percent in micro-units
  if (micro > 100_000_000n) return null; // above 100%
  return microToSix(micro / 100n); // exact: at most 4 decimals in, 6 out
}

/** "2" or "2.5" (percent of the ROI) -> "2.000000" / "2.500000". null if invalid. */
export function toSixDecimals(text: string): string | null {
  const t = text.trim();
  if (!SIX_INPUT.test(t)) return null;
  return microToSix(toMicro(t));
}

/** "0.066667" (fraction) -> "6.7%" for display, banker's rounding, exact. */
export function fractionToPercent(six: string | null | undefined): string {
  if (!six || !SIX.test(six)) return "–";
  const [whole, frac] = six.split(".");
  const micro = BigInt(whole) * 1_000_000n + BigInt(frac); // fraction in micro-units
  // percent with one decimal = micro / 1000, rounded half to even
  let q = micro / 1000n;
  const r2 = 2n * (micro % 1000n);
  if (r2 > 1000n || (r2 === 1000n && q % 2n === 1n)) q += 1n;
  const s = q.toString().padStart(2, "0");
  return `${s.slice(0, -1)}.${s.slice(-1)}%`;
}

/** "3F9A12C08B7D44E1" -> "3F9A 12C0 8B7D 44E1" */
export function groupFingerprint(fp: string | null | undefined): string {
  return (fp ?? "").replace(/(.{4})(?=.)/g, "$1 ");
}

export function shortHash(h: string | null | undefined, n = 12): string {
  return h ? `${h.slice(0, n)}…` : "–";
}

export const DEFECT_TYPE = /^[a-z][a-z0-9_]{1,31}$/;
