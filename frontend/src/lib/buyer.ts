// The buyer's magic-link token. Owner: P3 (buyer screens), R-32.
//
// A buyer arrives at /buyer#token=<token> from the supplier's message. The token is read once,
// kept for this browser tab only (sessionStorage, its own key: never mixed with a staff
// session), and removed from the address bar at once so it does not stay in the history or get
// copied with the address. Closing the tab forgets it; the buyer opens the email link again.
// A 401 on a buyer request clears it and fires BUYER_EXPIRED (lib/api.ts).

const KEY = "inspect-chain.buyer-token";
export const BUYER_EXPIRED = "inspect-chain:buyer-expired";

function store(): Storage | null {
  try {
    return sessionStorage;
  } catch {
    return null; // storage blocked: the token lives only as long as the page
  }
}

// Used only when the browser refuses storage, so a cleared tab never brings back an old token.
let memory: string | null = null;

/** Take the token from "#token=..." if present (and clean the address), else the stored one. */
export function captureBuyerToken(): string | null {
  const hash = typeof window === "undefined" ? "" : window.location.hash.replace(/^#/, "");
  const fromHash = new URLSearchParams(hash).get("token");
  if (fromHash) {
    memory = null;
    try {
      const s = store();
      if (s) s.setItem(KEY, fromHash);
      else memory = fromHash;
    } catch {
      memory = fromHash; // storage refused: keep it for this page only
    }
    window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
    return fromHash;
  }
  return getBuyerToken();
}

export function getBuyerToken(): string | null {
  if (memory) return memory;
  try {
    return store()?.getItem(KEY) ?? null;
  } catch {
    return null;
  }
}

export function clearBuyerToken(): void {
  memory = null;
  try { store()?.removeItem(KEY); } catch { /* nothing stored */ }
}
