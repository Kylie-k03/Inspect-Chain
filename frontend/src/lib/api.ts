// API client shared by every screen. Owner: P2. P1 and P3 may add their own call helpers in
// their folders using `request` from here.
//
// * Base URL: VITE_API_BASE (default http://localhost:8000).
// * Errors arrive as {"error": {code, message, details}} and are thrown as ApiError.
// * A 401 clears the session and fires SESSION_EXPIRED, so the shell returns to the login.
// * `as: "buyer"` sends the buyer's magic-link token (lib/buyer.ts) instead of the staff
//   session; a 401 then clears that token and fires BUYER_EXPIRED instead.

import { BUYER_EXPIRED, clearBuyerToken, getBuyerToken } from "./buyer";
import { clearSession, getSession, SESSION_EXPIRED } from "./session";
import type {
  Amendment, Batch, BatchReviewSummary, BuyerLimits, BuyerOutcome, BuyerPortal, Dashboard, Dispatch, Dispute, Health, LimitSample,
  LoginResponse, LoginResult, LookupResult, Me, Notification, OtpChallenge, OtpChannel, Product, RegisterBody, RegisterResponse,
  RegistrationStatus, ResetGrant, Roi, RuleDraft, RuleIn, RuleSet, SignatureView, SignOff, SigningKey,
} from "./types";

export const API_BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details?: unknown) {
    super(message);
    this.name = "ApiError";
  }
}

/** Who is calling: the staff session (default) or the buyer's magic link. */
export type Caller = "staff" | "buyer";

interface Options {
  method?: "GET" | "POST" | "PUT";
  body?: unknown;
  form?: FormData;
  auth?: boolean;
  as?: Caller;
}

async function send(path: string, opts: Options): Promise<Response> {
  const headers: Record<string, string> = {};
  const buyer = opts.as === "buyer";
  const token = buyer ? getBuyerToken() : getSession()?.access_token;
  if (opts.auth !== false && token) headers.Authorization = `Bearer ${token}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { method: opts.method ?? "GET", headers, body });
  } catch {
    throw new ApiError(0, "NETWORK", "The server cannot be reached. Is the backend running?");
  }
  if (!res.ok) {
    let code = `HTTP_${res.status}`;
    let message = res.statusText || "Request failed";
    let details: unknown;
    try {
      const data = await res.json();
      if (data?.error) ({ code, message, details } = data.error);
      else if (Array.isArray(data?.detail)) {
        code = "VALIDATION";
        message = data.detail.map((d: { msg?: string }) => d.msg).filter(Boolean).join("; ") || message;
      }
    } catch {
      /* not JSON */
    }
    if (res.status === 401 && opts.auth !== false) {
      if (buyer) clearBuyerToken();
      else clearSession();
      window.dispatchEvent(new Event(buyer ? BUYER_EXPIRED : SESSION_EXPIRED));
    }
    throw new ApiError(res.status, code, message, details);
  }
  return res;
}

export async function request<T>(path: string, opts: Options = {}): Promise<T> {
  return (await send(path, opts)).json() as Promise<T>;
}

/** The response body as text (e.g. the HTML report). */
export async function requestText(path: string, opts: Options = {}): Promise<string> {
  return (await send(path, opts)).text();
}

/** Download an authenticated file and hand it to the browser as a save. */
export async function download(path: string, fallbackName: string, as: Caller = "staff"): Promise<void> {
  const res = await send(path, { as });
  const blob = await res.blob();
  const match = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "");
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] ?? fallbackName;
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/** true when a teammate's endpoint is not available yet (route missing or not implemented). */
export function notAvailable(e: unknown): boolean {
  return e instanceof ApiError && (e.status === 404 || e.status === 501) && e.code !== "NOT_FOUND";
}

const enc = encodeURIComponent;

export const api = {
  health: () => request<Health>("/health", { auth: false }),
  login: (unit_id: string, name: string, secret: string) =>
    request<LoginResult>("/auth/login", { method: "POST", body: { unit_id, name, secret }, auth: false }),

  // factory accounts (C-059)
  loginAccount: (identifier: string, password: string, remember_me: boolean, channel: OtpChannel = "email") =>
    request<LoginResult>("/auth/login", { method: "POST", body: { identifier, password, remember_me, channel }, auth: false }),
  verifyOtp: <T = LoginResponse | ResetGrant>(challenge_id: string, code: string) =>
    request<T>("/auth/verify-otp", { method: "POST", body: { challenge_id, code }, auth: false }),
  resendOtp: (challenge_id: string, channel?: OtpChannel) =>
    request<OtpChallenge>("/auth/resend-otp", { method: "POST", body: channel ? { challenge_id, channel } : { challenge_id }, auth: false }),
  register: (body: RegisterBody) => request<RegisterResponse>("/auth/register", { method: "POST", body, auth: false }),
  verifyContact: (which: "email" | "mobile", registration_id: string, code: string) =>
    request<RegistrationStatus>(`/auth/verify-${which}`, { method: "POST", body: { registration_id, code }, auth: false }),
  forgotPassword: (identifier: string, channel: OtpChannel = "email") =>
    request<OtpChallenge>("/auth/forgot-password", { method: "POST", body: { identifier, channel }, auth: false }),
  resetPassword: (reset_token: string, new_password: string, confirm_password: string) =>
    request<{ ok: true; message: string }>("/auth/reset-password", { method: "POST", body: { reset_token, new_password, confirm_password }, auth: false }),
  logout: () => request<{ ok: true; message: string }>("/auth/logout", { method: "POST" }),
  me: () => request<Me>("/auth/me"),

  products: () => request<Product[]>("/products"),
  product: (id: string) => request<Product>(`/products/${enc(id)}`),
  createProduct: (name: string) => request<Product>("/products", { method: "POST", body: { name } }),
  setRoi: (id: string, roi: Roi) => request<Product>(`/products/${enc(id)}/roi`, { method: "PUT", body: roi }),
  lockRoi: (id: string) => request<Product>(`/products/${enc(id)}/roi/lock`, { method: "POST" }),

  ruleSets: (productId: string) => request<RuleSet[]>(`/products/${enc(productId)}/rule-sets`),
  createRuleSet: (productId: string, body: { provenance: "buyer" | "unit"; source_text: string; rules: RuleIn[] }) =>
    request<RuleSet>(`/products/${enc(productId)}/rule-sets`, { method: "POST", body }),
  confirmRule: (ruleSetId: string, defectType: string) =>
    request<RuleSet>(`/rule-sets/${enc(ruleSetId)}/rules/${enc(defectType)}/confirm`, { method: "POST" }),
  activateRuleSet: (ruleSetId: string) => request<RuleSet>(`/rule-sets/${enc(ruleSetId)}/activate`, { method: "POST" }),
  ruleDraft: (productId: string, source_text: string) =>
    request<RuleDraft>(`/products/${enc(productId)}/rule-draft`, { method: "POST", body: { source_text } }),
  limitSamples: (productId: string) => request<LimitSample[]>(`/products/${enc(productId)}/limit-samples`),
  uploadLimitSample: (productId: string, form: FormData) =>
    request<LimitSample>(`/products/${enc(productId)}/limit-samples`, { method: "POST", form }),

  batches: () => request<Batch[]>("/batches"),
  batch: (id: string) => request<Batch>(`/batches/${enc(id)}`),
  createBatch: (body: { product_id: string; lot_id: string; size: number; buyer_limits: BuyerLimits | null }) =>
    request<Batch>("/batches", { method: "POST", body }),
  dashboard: (id: string) => request<Dashboard>(`/batches/${enc(id)}/dashboard`),
  reviewBatch: (id: string) => request<BatchReviewSummary>(`/batches/${enc(id)}/review`, { method: "POST" }),
  dispatch: (id: string) => request<Dispatch>(`/batches/${enc(id)}/dispatch`),
  complete: (id: string) => request<Batch>(`/batches/${enc(id)}/complete`, { method: "POST" }),
  reopen: (id: string) => request<Batch>(`/batches/${enc(id)}/reopen`, { method: "POST" }),

  signingKey: () => request<SigningKey>("/signoff/key"),
  createSigningKey: (password: string) => request<SigningKey>("/signoff/key", { method: "POST", body: { password } }),
  sign: (id: string, body: { password: string; buyer_email?: string; buyer_label?: string }) =>
    request<SignOff>(`/batches/${enc(id)}/sign`, { method: "POST", body }),
  signature: (id: string) => request<SignatureView>(`/batches/${enc(id)}/signature`),
  notify: (id: string, buyer_email?: string) =>
    request<Notification>(`/batches/${enc(id)}/notify`, { method: "POST", body: buyer_email ? { buyer_email } : {} }),
  amendments: (id: string) => request<Amendment[]>(`/batches/${enc(id)}/amendments`),
  amend: (id: string, body: { password: string; kind: string; reason: string; details: Record<string, string> }) =>
    request<Amendment>(`/batches/${enc(id)}/amendments`, { method: "POST", body }),

  downloadBundle: (id: string, zip = false, as: Caller = "staff") =>
    download(`/batches/${enc(id)}/bundle${zip ? ".zip" : ""}`, `${id}-bundle.${zip ? "zip" : "json"}`, as),

  // audit report (C-061): the PDF when one was printed, else the HTML; ?format=html for the page view
  reportHtml: (id: string, as: Caller = "staff") => requestText(`/batches/${enc(id)}/report?format=html`, { as }),
  downloadReport: (id: string, as: Caller = "staff") => download(`/batches/${enc(id)}/report`, `report-${id}.pdf`, as),

  // buyer portal (C-062)
  buyerPortal: () => request<BuyerPortal>("/buyer/portal", { as: "buyer" }),
  recordOutcome: (id: string, decision: "accepted" | "rejected", notes: string) =>
    request<BuyerOutcome>(`/batches/${enc(id)}/outcome`, { method: "POST", body: { decision, notes: notes.trim() || null }, as: "buyer" }),
  outcomes: (id: string, as: Caller = "staff") => request<BuyerOutcome[]>(`/batches/${enc(id)}/outcomes`, { as }),
  disputes: (id: string, as: Caller = "staff") => request<Dispute[]>(`/batches/${enc(id)}/disputes`, { as }),
  openDispute: (id: string, description: string, serial_id: string | null, as: Caller = "staff") =>
    request<Dispute>(`/batches/${enc(id)}/disputes`, { method: "POST", body: { description, serial_id }, as }),
  closeDispute: (id: string, dispute_id: number) =>
    request<Dispute>(`/batches/${enc(id)}/disputes/close`, { method: "POST", body: { dispute_id } }),
  lookupScans: (by: "serial" | "lot", value: string) =>
    request<LookupResult>(`/lookup/scans?${by}=${enc(value)}`),
  downloadHistoryCsv: (path: string, name: string, as: Caller = "staff") => download(path, name, as),

  // Endpoints owned by teammates; screens show "not available yet" until they exist.
  alerts: (id: string) => request<unknown[]>(`/batches/${enc(id)}/alerts`), // P3
  approvals: () => request<unknown[]>("/approvals"), // P1
};
