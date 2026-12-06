// The logged-in session. Owner: P2.
// Default: sessionStorage (ends when the tab closes). "Remember me": localStorage, and the
// server issues a longer-lived token that still ends on logout or a password change.
import type { LoginResponse } from "./types";

const KEY = "inspect-chain.session";
export const SESSION_EXPIRED = "inspect-chain:session-expired";

export type Session = Pick<LoginResponse, "access_token" | "expires_at" | "role" | "unit_id" | "user_id" | "name">;

function stores(): Storage[] {
  const out: Storage[] = [];
  try { out.push(sessionStorage); } catch { /* unavailable */ }
  try { out.push(localStorage); } catch { /* unavailable */ }
  return out;
}

export function getSession(): Session | null {
  for (const store of stores()) {
    try {
      const raw = store.getItem(KEY);
      if (!raw) continue;
      const s = JSON.parse(raw) as Session;
      if (!s.access_token || s.expires_at * 1000 <= Date.now()) {
        store.removeItem(KEY);
        continue;
      }
      return s;
    } catch {
      /* unreadable entry: ignore */
    }
  }
  return null;
}

export function setSession(s: Session, remember = false): void {
  clearSession();
  try {
    (remember ? localStorage : sessionStorage).setItem(KEY, JSON.stringify(s));
  } catch {
    /* storage unavailable: the user will simply log in again */
  }
}

export function clearSession(): void {
  for (const store of stores()) {
    try { store.removeItem(KEY); } catch { /* ignore */ }
  }
}
