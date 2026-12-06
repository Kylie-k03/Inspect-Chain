// Shared pieces of the sign-in and sign-up screens. Owner: P2.
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { api, ApiError } from "../lib/api";
import type { OtpChallenge } from "../lib/types";
import { DemoBanner } from "../shared/Layout";
import "./auth.css";

// ---- page shell -------------------------------------------------------------------------------

export function AuthShell({ title, lede, steps, step, children, wide }: {
  title: string;
  lede?: ReactNode;
  steps?: string[];
  step?: number; // 0-based index into steps
  children: ReactNode;
  wide?: boolean;
}) {
  return (
    <>
      <DemoBanner />
      <div className="auth">
        <aside className="auth-brand" aria-label="About Inspect Chain">
          <Link to="/login" className="auth-logo">Inspect Chain</Link>
          <p>Inspection records for small factories: every item photographed, scored and signed,
            so a buyer can check the batch without taking your word for it.</p>
          <ul className="auth-points">
            <li>Each factory has its own private workspace</li>
            <li>Sign-in needs your password and a one-time code</li>
            <li>Signed batches can be checked offline by the buyer</li>
          </ul>
        </aside>
        <main className={wide ? "auth-main wide" : "auth-main"}>
          {steps && step !== undefined && (
            <ol className="auth-steps" aria-label="Sign-up steps">
              {steps.map((s, i) => (
                <li key={s} className={i < step ? "done" : i === step ? "current" : ""} aria-current={i === step ? "step" : undefined}>
                  <span>{i + 1}</span>{s}
                </li>
              ))}
            </ol>
          )}
          <h1>{title}</h1>
          {lede && <p className="auth-lede">{lede}</p>}
          {children}
        </main>
      </div>
    </>
  );
}

export const SIGNUP_STEPS = ["Factory details", "Email code", "Mobile code", "Done"];

// ---- messages ---------------------------------------------------------------------------------

export function messageOf(e: unknown): string {
  if (e instanceof ApiError) {
    if (e.status === 0) return e.message;
    return e.message.charAt(0).toUpperCase() + e.message.slice(1);
  }
  return e instanceof Error ? e.message : String(e);
}

export function fieldOf(e: unknown): string | null {
  if (e instanceof ApiError && e.details && typeof e.details === "object" && "field" in e.details) {
    return String((e.details as { field: unknown }).field);
  }
  return null;
}

export function Alert({ kind = "error", children }: { kind?: "error" | "ok" | "info"; children: ReactNode }) {
  if (!children) return null;
  return <p className={`auth-alert ${kind}`} role={kind === "error" ? "alert" : "status"}>{children}</p>;
}

// ---- password --------------------------------------------------------------------------------

/** The same rules as the server (core/security.validate_strong_password). */
export function passwordProblems(pw: string, avoid: string[] = []): string[] {
  const out: string[] = [];
  if (pw.length < 10) out.push("at least 10 characters");
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((r) => r.test(pw)).length;
  if (classes < 3) out.push("three of: lower-case, capital, digit, symbol");
  if (avoid.some((a) => a.length >= 3 && pw.toLowerCase().includes(a.toLowerCase()))) out.push("not your username or email name");
  return out;
}

export function PasswordField({ id, label, value, onChange, autoComplete, invalid, describedBy, required = true }: {
  id: string;
  label: string;
  value: string;
  onChange: (v: string) => void;
  autoComplete: string;
  invalid?: boolean;
  describedBy?: string;
  required?: boolean;
}) {
  const [shown, setShown] = useState(false);
  return (
    <div className="auth-field">
      <label htmlFor={id}>{label}</label>
      <div className="pw">
        <input id={id} type={shown ? "text" : "password"} value={value} onChange={(e) => onChange(e.target.value)}
               autoComplete={autoComplete} required={required} aria-invalid={invalid || undefined}
               aria-describedby={describedBy} />
        <button type="button" className="pw-toggle" aria-pressed={shown} aria-controls={id}
                onClick={() => setShown((s) => !s)}>{shown ? "Hide" : "Show"}</button>
      </div>
    </div>
  );
}

export function StrengthHint({ id, password, avoid }: { id: string; password: string; avoid: string[] }) {
  const problems = passwordProblems(password, avoid);
  if (!password) return <p id={id} className="auth-hint">10+ characters with three of: lower-case, capital, digit, symbol.</p>;
  return problems.length
    ? <p id={id} className="auth-hint weak">Needs {problems.join("; ")}.</p>
    : <p id={id} className="auth-hint strong">Strong enough.</p>;
}

// ---- one-time code ---------------------------------------------------------------------------

const DIGITS = 6;

export function OtpInput({ value, onChange, onComplete, disabled, label = "Verification code" }: {
  value: string;
  onChange: (v: string) => void;
  onComplete?: (v: string) => void;
  disabled?: boolean;
  label?: string;
}) {
  const refs = useRef<(HTMLInputElement | null)[]>([]);
  const digits = Array.from({ length: DIGITS }, (_, i) => value[i] ?? "");

  useEffect(() => { refs.current[0]?.focus(); }, []);

  function set(next: string) {
    const clean = next.replace(/\D/g, "").slice(0, DIGITS);
    onChange(clean);
    if (clean.length === DIGITS) onComplete?.(clean);
    refs.current[Math.min(clean.length, DIGITS - 1)]?.focus();
  }

  return (
    <div className="otp" role="group" aria-label={label}>
      {digits.map((d, i) => (
        <input key={i} ref={(el) => { refs.current[i] = el; }} className="otp-box" value={d} disabled={disabled}
               inputMode="numeric" autoComplete={i === 0 ? "one-time-code" : "off"} maxLength={DIGITS}
               aria-label={`Digit ${i + 1} of ${DIGITS}`}
               onChange={(e) => {
                 let typed = e.target.value.replace(/\D/g, "");
                 if (typed.length === 2 && digits[i]) {
                   typed = typed[0] === digits[i] ? typed[1] : typed[0]; // typed over a filled box
                 } else if (typed.length > 1) {
                   set(value.slice(0, i) + typed); // paste or one-time-code autofill
                   return;
                 }
                 const chars = digits.slice();
                 chars[i] = typed;
                 const joined = chars.join("");
                 onChange(joined);
                 if (typed && i < DIGITS - 1) refs.current[i + 1]?.focus();
                 if (typed && joined.length === DIGITS) onComplete?.(joined);
               }}
               onKeyDown={(e) => {
                 if (e.key === "Backspace" && !digits[i] && i > 0) {
                   refs.current[i - 1]?.focus();
                   onChange(value.slice(0, i - 1));
                   e.preventDefault();
                 } else if (e.key === "ArrowLeft" && i > 0) refs.current[i - 1]?.focus();
                 else if (e.key === "ArrowRight" && i < DIGITS - 1) refs.current[i + 1]?.focus();
               }}
               onPaste={(e) => { e.preventDefault(); set(e.clipboardData.getData("text")); }} />
      ))}
    </div>
  );
}

/** Seconds until an epoch time, ticking once a second. */
export function useCountdown(until: number): number {
  const [left, setLeft] = useState(() => Math.max(0, Math.ceil(until - Date.now() / 1000)));
  useEffect(() => {
    const tick = () => setLeft(Math.max(0, Math.ceil(until - Date.now() / 1000)));
    tick();
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, [until]);
  return left;
}

export function mmss(s: number): string {
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function ResendRow({ challenge, onResent, allowSwitch }: {
  challenge: OtpChallenge;
  onResent: (c: OtpChallenge) => void;
  allowSwitch?: boolean;
}) {
  const wait = useCountdown(challenge.resend_after);
  const expires = useCountdown(challenge.expires_at);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [sent, setSent] = useState(false);

  async function resend(channel?: "email" | "sms") {
    setBusy(true);
    setError(null);
    setSent(false);
    try {
      onResent(await api.resendOtp(challenge.challenge_id, channel));
      setSent(true);
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
    }
  }

  const other = challenge.other_channel;
  return (
    <div className="resend">
      <p className="auth-hint">{expires > 0 ? `The code expires in ${mmss(expires)}.` : "The code has expired: ask for a new one."}</p>
      <div className="row wrap">
        <button type="button" className="link" disabled={busy || wait > 0} onClick={() => void resend()}>
          {wait > 0 ? `Send a new code in ${wait}s` : "Send a new code"}
        </button>
        {allowSwitch && other && (
          <button type="button" className="link" disabled={busy || wait > 0} onClick={() => void resend(other)}>
            Send it by {other === "sms" ? "SMS" : "email"} instead
          </button>
        )}
      </div>
      {sent && <Alert kind="ok">A new code is on its way.</Alert>}
      {error ? <Alert>{messageOf(error)}</Alert> : null}
    </div>
  );
}

export function DevDeliveryNote({ challenge }: { challenge: OtpChallenge }) {
  if (!challenge.dev_delivery) return null;
  return (
    <Alert kind="info">
      Development setup: no {challenge.channel === "sms" ? "SMS" : "email"} provider is configured, so the code was
      written to the server log instead of being sent.
    </Alert>
  );
}

// ---- state carried between the steps (this tab only) --------------------------------------------

const FLOW = "inspect-chain.auth-flow";

export function saveFlow<T>(key: string, value: T): void {
  try {
    const all = JSON.parse(sessionStorage.getItem(FLOW) ?? "{}");
    all[key] = value;
    sessionStorage.setItem(FLOW, JSON.stringify(all));
  } catch { /* storage unavailable: the step will ask to start again */ }
}

export function loadFlow<T>(key: string): T | null {
  try {
    return (JSON.parse(sessionStorage.getItem(FLOW) ?? "{}")[key] as T) ?? null;
  } catch {
    return null;
  }
}

export function clearFlow(key?: string): void {
  try {
    if (!key) return sessionStorage.removeItem(FLOW);
    const all = JSON.parse(sessionStorage.getItem(FLOW) ?? "{}");
    delete all[key];
    sessionStorage.setItem(FLOW, JSON.stringify(all));
  } catch { /* ignore */ }
}
