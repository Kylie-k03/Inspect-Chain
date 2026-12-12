// Response shapes of the P2 API. They mirror backend/app/schemas/*.py; numbers that are hashed
// arrive as six-decimal STRINGS ("0.050000"), never as floats. Owner: P2.

export type Role = "owner" | "operator" | "buyer";
export type BatchStatus = "open" | "complete" | "signed" | "amended";
export type Action = "complete" | "reopen" | "sign" | "amend" | "download" | "scan";

export interface LoginResponse {
  access_token: string;
  token_type: "bearer";
  expires_at: number;
  role: "owner" | "operator";
  unit_id: string;
  user_id: string;
  name: string;
}

// ---- factory accounts (C-059) ----------------------------------------------------------------

export type OtpChannel = "email" | "sms";

export interface OtpChallenge {
  otp_required: true;
  challenge_id: string;
  purpose: "register_email" | "register_mobile" | "login" | "reset";
  channel: OtpChannel;
  destination: string; // masked
  expires_at: number;
  resend_after: number;
  other_channel: OtpChannel | null;
  dev_delivery: boolean;
}

export type LoginResult = LoginResponse | OtpChallenge;

export interface RegisterBody {
  factory_name: string;
  owner_full_name: string;
  username: string;
  email: string;
  mobile: string;
  password: string;
  confirm_password: string;
  address: string;
  category: string;
}

export interface RegisterResponse {
  registration_id: string;
  expires_at: number;
  email: OtpChallenge;
  mobile: OtpChallenge;
}

export interface RegistrationStatus {
  registration_id: string;
  email_verified: boolean;
  mobile_verified: boolean;
  activated: boolean;
  factory_id: string | null;
  factory_name: string;
  username: string;
}

export interface ResetGrant {
  reset_token: string;
  expires_at: number;
}

export interface FactoryInfo {
  factory_id: string;
  factory_name: string;
  category: string | null;
  address: string | null;
  owner_name: string | null;
  username: string | null;
  email: string | null;
  mobile: string | null;
}

export interface Me {
  role: "owner" | "operator" | "buyer";
  unit_id: string;
  user_id: string | null;
  name: string | null;
  batch_id: string | null;
  factory?: FactoryInfo;
}

export interface Health {
  status: string;
  version: string;
  env: string;
  demo_mode: boolean;
  stubs: Record<string, boolean>;
}

export interface Roi {
  x: number;
  y: number;
  w: number;
  h: number;
  ref_width: number;
  ref_height: number;
}

export interface Product {
  product_id: string;
  name: string;
  roi: Roi | null;
  roi_locked: boolean;
  glare_baseline_pct: string | null;
  detection_limit_pct: string | null;
  capture_config: Record<string, unknown> | null;
  camera_profile: Record<string, unknown> | null;
  active_rule_set_version: string | null;
}

export interface BuyerLimits {
  max_defect_rate: string;
  min_coverage: string;
}

export interface Batch {
  batch_id: string;
  product_id: string;
  lot_id: string;
  size: number;
  status: BatchStatus;
  record_count: number;
  chain_tip: string | null;
  model_version: string | null;
  threshold_pass: string | null;
  threshold_unsure: string | null;
  threshold_status: string | null;
  threshold_label?: string | null; // display only (C-070): the label of labelled thresholds
  rule_set_version: string | null;
  rules_sha256: string | null;
  roi: Roi | null;
  buyer_limits: BuyerLimits | null;
  seeded: boolean;
  created_at: string;
  completed_at: string | null;
  signed_at: string | null;
  allowed_actions: Action[];
}

export type RuleAction = "reject" | "flag" | "accept";

export interface RuleIn {
  defect_type: string;
  action: RuleAction;
  max_area_pct: string | null;
  max_count: number | null;
  source: "buyer" | "owner_confirmed";
}

export interface RuleOut extends RuleIn {
  rule_id: string;
  confirmed: boolean;
}

export interface RuleSet {
  rule_set_id: string;
  product_id: string;
  version: string;
  status: "draft" | "active" | "retired";
  provenance: "buyer" | "unit";
  source_sha256: string;
  sha256: string;
  rules: RuleOut[];
  all_confirmed: boolean;
  created_at: string;
  activated_at: string | null;
}

export interface LimitSample {
  limit_id: string;
  product_id: string;
  defect_type: string;
  kind: "worst_acceptable" | "least_unacceptable";
  image_sha256: string;
  score: string;
  area_pct: string;
  model_version: string;
  created_at: string;
  stale: boolean | null;
  agrees_with_rule: boolean | null;
}

export interface BatchFigures {
  batch_size: number;
  scanned: number;
  coverage: string;
  final_pass: number;
  final_fail: number;
  defect_rate: string | null;
  unresolved_unsure: number;
  flagged: number;
  blocking_flags: string[];
}

export interface AqlOut {
  status: "ok" | "not_configured" | "invalid_plan" | "lot_not_covered";
  message: string;
  meets: boolean | null;
}

export interface Dispatch {
  batch_id: string;
  decision: "ready" | "hold" | "re_inspect";
  reasons: string[];
  figures: BatchFigures;
  limits: BuyerLimits | null;
  aql: AqlOut;
}

export interface OperatorStats {
  operator_id: string;
  scans: number;
  ai_fail_calls: number;
  fail_overridden_to_pass: number;
  fail_override_rate: string | null;
}

export interface BatchReviewSummary {
  source: "lyzr" | "cached" | "template" | "stub";
  summary: string;
}

export interface Dashboard {
  batch: Batch;
  figures: BatchFigures;
  yield_rate: string | null;
  unsure_count: number;
  override_count: number;
  override_rate: string | null;
  operators: OperatorStats[];
  second_opinion: { compared: number; ai_failed_operator_passed: number; disagreements: number };
  gate_failures: number | null;
  dispatch: Dispatch | null;
  notes: string[];
  generated_at: string;
}

export interface SigningKey {
  unit_id: string;
  owner_user_id: string;
  public_key: string;
  fingerprint: string;
  fingerprint_display: string;
  created_at: string;
}

export interface Signature {
  algorithm: "ed25519";
  public_key: string;
  fingerprint: string;
  value: string;
  covers: { root: string; rules: string; manifest: string; lot: string };
  signed_at: string;
}

export interface Notification {
  message_id: string;
  status: "queued" | "sent" | "failed" | "not_configured" | "no_recipient";
  to_address: string | null;
  subject: string;
  body: string;
  attempts: number;
  last_error: string | null;
  sent_at: string | null;
}

export interface BuyerLink {
  jti: string;
  batch_id: string;
  buyer_label: string | null;
  expires_at: number;
  revoked: boolean;
  token: string | null;
}

export interface SignOff {
  batch_id: string;
  status: "signed";
  signature: Signature;
  notification: Notification;
  buyer_link: BuyerLink | null;
  report: string;
}

export interface SignatureView {
  batch_id: string;
  signature: Signature;
  report_manifest: Record<string, unknown>;
  notification: Notification | null;
}

export interface Amendment {
  amendment_id: string;
  batch_id: string;
  seq: number;
  record: Record<string, unknown>;
  record_hash: string;
  signature: string;
  fingerprint: string;
  created_at: string;
}

// ---- rule drafting (C-063) ----------------------------------------------------------------------

export interface DraftRule {
  defect_type: string;
  action: RuleAction | null;
  max_area_pct: string | null;
  max_count: number | null;
  quote: string | null;
  status: "ready" | "owner_must_enter";
  problems: string[];
}

export interface RuleDraft {
  source: "lyzr" | "cached" | "template";
  source_sha256: string;
  allowed_defect_types: string[];
  rules: DraftRule[];
  ready_rules: RuleIn[];
  notes: string[];
  draft_only: true;
}

// ---- buyer portal and disputes (C-062) -------------------------------------------------------

export type BuyerDecision = "accepted" | "rejected";
export type DispatchDecision = "ready" | "hold" | "re_inspect";

export interface BuyerOutcome {
  id: number;
  batch_id: string;
  decision: BuyerDecision;
  notes: string | null;
  by: "buyer";
  created_at: string;
}

export interface BuyerPortal {
  batch_id: string;
  lot_id: string;
  product_id: string | null;
  status: string;
  seeded: boolean;
  signed_at: string;
  key_fingerprint: string;
  root: string;
  decision: DispatchDecision | null;
  reasons: string[];
  figures: {
    batch_size: number | null;
    scanned: number | null;
    passed: number | null;
    failed: number | null;
    defect_rate: string | null;
    coverage: string | null;
  };
  rescans: number;
  latest_rescan: "consistent" | "inconsistent" | "inconclusive" | null;
  my_outcome: BuyerOutcome | null;
  links: { report_pdf: string; report_html: string; bundle: string; rescans: string; rescan: string; history: string };
}

export interface ScanHit {
  serial_id: string;
  batch_id: string;
  lot_id: string;
  batch_status: string;
  timestamp: string;
  operator_id: string;
  ai_verdict: string;
  final_verdict: string;
  detector_score: string;
  defect_type: string | null;
  severity_pct: string;
  thumbnail: string | null; // data: URI, hash-checked on the server
}

export interface LookupResult {
  query: string;
  results: ScanHit[];
  truncated: boolean;
}

export interface Dispute {
  id: number;
  batch_id: string;
  serial_id: string | null;
  description: string;
  status: "open" | "closed";
  opened_by: "buyer" | "owner";
  created_at: string;
}
