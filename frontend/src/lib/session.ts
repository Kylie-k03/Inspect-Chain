// The logged-in session, kept in sessionStorage (cleared when the tab closes). Owner: P2.
import type { LoginResponse } from "./types";

const KEY = "inspect-chain.session";
export const SESSION_EXPIRED = "inspect-chain:session-expired";

export type Session = Pick<LoginResponse, "access_token" | "expires_at" | "role" | "unit_id" | "user_id" | "name">;

export function getSession(): Session | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    if (!raw) return null;
    const s = JSON.parse(raw) as Session;
    if (!s.access_token || s.expires_at * 1000 <= Date.now()) {
      sessionStorage.removeItem(KEY);
      return null;
    }
    return s;
  } catch {
    return null;
  }
}

export function setSession(s: Session): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(s));
  } catch {
    /* storage unavailable: the user will simply log in again */
  }
}

export function clearSession(): void {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
}
