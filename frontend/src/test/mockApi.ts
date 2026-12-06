// Route-table fetch mock for component tests.
import { vi } from "vitest";
import { setSession } from "../lib/session";

type Handler = (body: unknown) => { status?: number; json?: unknown; text?: string };
export type Routes = Record<string, Handler | unknown>; // "GET /path" -> handler or JSON

export function mockApi(routes: Routes) {
  const calls: { method: string; path: string; body: unknown; auth: string | null }[] = [];
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const path = new URL(url).pathname;
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
    const auth = (init?.headers as Record<string, string> | undefined)?.Authorization ?? null;
    calls.push({ method, path, body, auth });
    const route = routes[`${method} ${path}`];
    if (route === undefined) {
      return new Response(JSON.stringify({ detail: "Not Found" }), { status: 404 });
    }
    const out = typeof route === "function" ? (route as Handler)(body) : { json: route };
    if (out.text !== undefined) {
      return new Response(out.text, { status: out.status ?? 200, headers: { "Content-Type": "text/html" } });
    }
    return new Response(JSON.stringify(out.json), {
      status: out.status ?? 200, headers: { "Content-Type": "application/json" },
    });
  }));
  return calls;
}

export function loginAsOwner() {
  setSession({ access_token: "t", expires_at: Math.floor(Date.now() / 1000) + 3600, role: "owner",
               unit_id: "U-01", user_id: "u-01-owner", name: "owner" });
}

export const BATCH = {
  batch_id: "B-001", product_id: "P-01", lot_id: "LOT-7", size: 4, status: "open", record_count: 4,
  chain_tip: "a".repeat(64), model_version: "pm-3", threshold_pass: "0.410000", threshold_unsure: "0.550000",
  threshold_status: "provisional", rule_set_version: "v1", rules_sha256: "b".repeat(64), roi: null,
  buyer_limits: { max_defect_rate: "0.050000", min_coverage: "1.000000" }, seeded: false,
  created_at: "2026-11-30T09:00:00.000Z", completed_at: null, signed_at: null, allowed_actions: ["complete"],
};

export const FIGURES = {
  batch_size: 4, scanned: 4, coverage: "1.000000", final_pass: 3, final_fail: 1, defect_rate: "0.250000",
  unresolved_unsure: 0, flagged: 0, blocking_flags: [],
};

export const DISPATCH = {
  batch_id: "B-001", decision: "hold", reasons: ["defect rate 25.0% (1 of 4) above limit 5.0%"],
  figures: FIGURES, limits: BATCH.buyer_limits,
  aql: { status: "not_configured", message: "AQL plan not configured: the buyer's plan has not been entered", meets: null },
};

export function dashboard(batch = BATCH) {
  return {
    batch, figures: FIGURES, yield_rate: "0.750000", unsure_count: 1, override_count: 1, override_rate: "0.333333",
    operators: [{ operator_id: "op3", scans: 4, ai_fail_calls: 2, fail_overridden_to_pass: 1, fail_override_rate: "0.500000" }],
    second_opinion: { compared: 2, ai_failed_operator_passed: 1, disagreements: 1 }, gate_failures: null,
    dispatch: DISPATCH, notes: [], generated_at: "2026-11-30T10:00:00.000Z",
  };
}
