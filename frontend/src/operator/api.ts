// Operator API calls (P1 routes: backend/app/api/scans.py, capture.py). Owner: P1.
import { API_BASE, request } from "../lib/api";
import { getSession } from "../lib/session";
import type { Batch, RuleSet } from "../lib/types";
import type { CaptureSettings } from "./checks";

export type Verdict = "pass" | "unsure" | "fail" | "rejected_frame";

export interface ScanResponse {
  serial_id: string | null;
  verdict: Verdict;
  score: string | null;
  threshold: { pass: string; unsure: string; status: string } | null;
  heatmap_url: string | null;
  messages: string[];
  next: "none" | "choose_defect_type" | "decide_unsure";
}

export interface PendingScan extends ScanResponse {
  status: "pending" | "recorded";
  batch_id: string;
  second_opinion: "pass" | "fail" | null;
}

export interface DecisionBody {
  defect_type?: string | null;
  decision?: "pass" | "fail" | null;
  reason?: string | null;
  idem_key: string;
}

export interface DecisionResponse {
  record_hash: string;
  rule_result: { rule_id: string | null; action: "reject" | "flag" | "accept" } | null;
}

const enc = encodeURIComponent;

export const opApi = {
  openBatches: () => request<Batch[]>("/batches?status=open"),
  batch: (id: string) => request<Batch>(`/batches/${enc(id)}`),
  ruleSets: (productId: string) => request<RuleSet[]>(`/products/${enc(productId)}/rule-sets`),
  settings: (productId: string) => request<CaptureSettings>(`/products/${enc(productId)}/capture-settings`),
  pending: (batchId: string) => request<PendingScan[]>(`/batches/${enc(batchId)}/pending-scans`),
  scan: (form: FormData) => request<ScanResponse>("/scans", { method: "POST", form }),
  decide: (serial: string, body: DecisionBody) =>
    request<DecisionResponse>(`/scans/${enc(serial)}/decision`, { method: "POST", body }),
};

/** The heatmap needs the bearer token, so it is fetched and shown as an object URL. */
export async function heatmapObjectUrl(path: string): Promise<string | null> {
  const s = getSession();
  try {
    const res = await fetch(`${API_BASE}${path}`, { headers: s ? { Authorization: `Bearer ${s.access_token}` } : {} });
    if (!res.ok) return null;
    return URL.createObjectURL(await res.blob());
  } catch {
    return null;
  }
}

export function newIdemKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `k-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`;
}
