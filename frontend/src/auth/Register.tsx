// Factory sign-up: details -> email code -> mobile code -> factory ID. Owner: P2.
// The server re-checks every field; the checks here only give earlier, field-level hints.
import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import type { OtpChallenge, RegisterBody, RegisterResponse, RegistrationStatus } from "../lib/types";
import {
  Alert, AuthShell, clearFlow, DevDeliveryNote, fieldOf, loadFlow, messageOf, OtpInput, PasswordField,
  passwordProblems, ResendRow, saveFlow, SIGNUP_STEPS, StrengthHint,
} from "./parts";

export const CATEGORIES: [string, string][] = [
  ["textiles_garments", "Textiles and garments"],
  ["packaging", "Packaging (cartons, boxes)"],
  ["leather_goods", "Leather goods"],
  ["ceramics_tiles", "Ceramics and tiles"],
  ["electronics_assembly", "Electronics assembly"],
  ["metal_parts", "Metal parts"],
  ["plastics_moulding", "Plastics and moulding"],
  ["printing", "Printing"],
  ["food_processing", "Food processing"],
  ["other", "Other"],
];

interface RegFlow {
  response: RegisterResponse;
  status: RegistrationStatus | null;
}

const EMPTY: RegisterBody = {
  factory_name: "", owner_full_name: "", username: "", email: "", mobile: "", password: "", confirm_password: "",
  address: "", category: "",
};

type Errors = Partial<Record<keyof RegisterBody, string>>;

export function validate(f: RegisterBody): Errors {
  const e: Errors = {};
  if (f.factory_name.trim().length < 2) e.factory_name = "Enter the factory or company name.";
  if (f.owner_full_name.trim().length < 2) e.owner_full_name = "Enter your full name.";
  if (!/^[a-z0-9](?:[a-z0-9._-]{1,30})[a-z0-9]$/.test(f.username.trim().toLowerCase()))
    e.username = "3–32 letters, digits, '.', '_' or '-', starting and ending with a letter or digit.";
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(f.email.trim())) e.email = "Enter a valid email address.";
  const mobile = f.mobile.replace(/[\s().-]/g, "").replace(/^00/, "+");
  if (!/^\+[1-9]\d{7,14}$/.test(mobile)) e.mobile = "Include the country code, e.g. +91 98765 43210.";
  const problems = passwordProblems(f.password, [f.username.trim(), f.email.split("@")[0]]);
  if (problems.length) e.password = `Password needs ${problems.join("; ")}.`;
  if (f.confirm_password !== f.password) e.confirm_password = "The two passwords do not match.";
  if (f.address.trim().length < 5) e.address = "Enter the factory address.";
  if (!f.category) e.category = "Choose a manufacturing category.";
  return e;
}

export function RegisterPage() {
  const navigate = useNavigate();
  const [f, setF] = useState<RegisterBody>(EMPTY);
  const [errors, setErrors] = useState<Errors>({});
  const [touched, setTouched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const set = (k: keyof RegisterBody) => (v: string) => {
    const next = { ...f, [k]: v };
    setF(next);
    if (touched) setErrors(validate(next));
  };

  async function submit(e: FormEvent) {
    e.preventDefault();
    setTouched(true);
    const found = validate(f);
    setErrors(found);
    if (Object.keys(found).length) return;
    setBusy(true);
    setError(null);
    try {
      const response = await api.register({ ...f, username: f.username.trim().toLowerCase(), email: f.email.trim() });
      saveFlow<RegFlow>("registration", { response, status: null });
      navigate("/register/verify-email");
    } catch (err) {
      const field = fieldOf(err) as keyof RegisterBody | null;
      if (field && field in EMPTY) setErrors({ [field]: messageOf(err) });
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const field = (k: keyof RegisterBody, label: string, props: { type?: string; autoComplete?: string; placeholder?: string } = {}) => (
    <div className="auth-field">
      <label htmlFor={`reg-${k}`}>{label}</label>
      <input id={`reg-${k}`} value={f[k]} onChange={(e) => set(k)(e.target.value)} required
             aria-invalid={errors[k] ? true : undefined} aria-describedby={errors[k] ? `reg-${k}-err` : undefined} {...props} />
      {errors[k] && <p id={`reg-${k}-err`} className="field-error">{errors[k]}</p>}
    </div>
  );

  return (
    <AuthShell title="Create a factory account" steps={SIGNUP_STEPS} step={0} wide
               lede="Your factory gets its own private workspace and ID. We confirm your email and mobile number with a code each.">
      <form className="auth-form" onSubmit={submit} noValidate>
        <fieldset>
          <legend>Factory</legend>
          <div className="auth-grid">
            {field("factory_name", "Factory / company name", { autoComplete: "organization" })}
            <div className="auth-field">
              <label htmlFor="reg-category">Manufacturing category</label>
              <select id="reg-category" value={f.category} onChange={(e) => set("category")(e.target.value)} required
                      aria-invalid={errors.category ? true : undefined}>
                <option value="">Choose…</option>
                {CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
              {errors.category && <p className="field-error">{errors.category}</p>}
            </div>
          </div>
          <div className="auth-field">
            <label htmlFor="reg-address">Factory address</label>
            <textarea id="reg-address" rows={2} value={f.address} onChange={(e) => set("address")(e.target.value)} required
                      autoComplete="street-address" aria-invalid={errors.address ? true : undefined} />
            {errors.address && <p className="field-error">{errors.address}</p>}
          </div>
        </fieldset>
        <fieldset>
          <legend>Owner</legend>
          <div className="auth-grid">
            {field("owner_full_name", "Your full name", { autoComplete: "name" })}
            {field("username", "Username", { autoComplete: "username" })}
            {field("email", "Email address", { type: "email", autoComplete: "email" })}
            {field("mobile", "Mobile number with country code", { type: "tel", autoComplete: "tel", placeholder: "+91 98765 43210" })}
          </div>
        </fieldset>
        <fieldset>
          <legend>Password</legend>
          <div className="auth-grid">
            <div>
              <PasswordField id="reg-password" label="Password" value={f.password} onChange={set("password")}
                             autoComplete="new-password" invalid={!!errors.password} describedBy="reg-password-hint" />
              <StrengthHint id="reg-password-hint" password={f.password} avoid={[f.username, f.email.split("@")[0]]} />
              {errors.password && <p className="field-error">{errors.password}</p>}
            </div>
            <div>
              <PasswordField id="reg-confirm" label="Confirm password" value={f.confirm_password}
                             onChange={set("confirm_password")} autoComplete="new-password" invalid={!!errors.confirm_password} />
              {errors.confirm_password && <p className="field-error">{errors.confirm_password}</p>}
            </div>
          </div>
        </fieldset>
        {touched && Object.keys(errors).length > 0 && <Alert>Check the highlighted fields.</Alert>}
        {error && !fieldOf(error) ? <Alert>{messageOf(error)}</Alert> : null}
        <button type="submit" className="primary block" disabled={busy} aria-busy={busy}>
          {busy ? "Sending codes…" : "Create account and send codes"}
        </button>
      </form>
      <p className="auth-foot">Already registered? <Link to="/login">Sign in</Link></p>
    </AuthShell>
  );
}

/** One instance per step: the email and mobile pages must not share state. */
export function VerifyContactPage({ which }: { which: "email" | "mobile" }) {
  return <VerifyContact key={which} which={which} />;
}

function VerifyContact({ which }: { which: "email" | "mobile" }) {
  const navigate = useNavigate();
  const [flow] = useState(() => loadFlow<RegFlow>("registration"));
  const [challenge, setChallenge] = useState<OtpChallenge | null>(
    flow ? (which === "email" ? flow.response.email : flow.response.mobile) : null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  if (!flow || !challenge) return <Navigate to="/register" replace />;
  const already = which === "email" ? flow.status?.email_verified : flow.status?.mobile_verified;
  if (already) return <Navigate to={which === "email" ? "/register/verify-mobile" : "/register/success"} replace />;

  async function verify(value = code) {
    if (value.length !== 6 || busy) return;
    setBusy(true);
    setError(null);
    try {
      const status = await api.verifyContact(which, flow!.response.registration_id, value);
      saveFlow<RegFlow>("registration", { ...flow!, status });
      if (status.activated) navigate("/register/success");
      else navigate(status.email_verified ? "/register/verify-mobile" : "/register/verify-email");
    } catch (err) {
      setError(err);
      setCode("");
    } finally {
      setBusy(false);
    }
  }

  const what = which === "email" ? "email address" : "mobile number";
  return (
    <AuthShell title={`Confirm your ${what}`} steps={SIGNUP_STEPS} step={which === "email" ? 1 : 2}
               lede={<>Enter the 6-digit code we sent to <strong>{challenge.destination}</strong>.</>}>
      <form className="auth-form" onSubmit={(e) => { e.preventDefault(); void verify(); }}>
        <OtpInput value={code} onChange={setCode} onComplete={(v) => void verify(v)} disabled={busy}
                  label={which === "email" ? "Email code" : "Mobile code"} />
        <DevDeliveryNote challenge={challenge} />
        <button type="submit" className="primary block" disabled={busy || code.length !== 6} aria-busy={busy}>
          {busy ? "Verifying…" : `Confirm ${what}`}
        </button>
        {error ? <Alert>{messageOf(error)}</Alert> : null}
        <ResendRow challenge={challenge} onResent={(c) => {
          setChallenge(c);
          const response = { ...flow.response, [which]: c };
          saveFlow<RegFlow>("registration", { ...flow, response });
        }} />
      </form>
      <p className="auth-foot">Wrong details? <Link to="/register" onClick={() => clearFlow("registration")}>Start again</Link></p>
    </AuthShell>
  );
}

export function RegisterSuccessPage() {
  const [flow] = useState(() => loadFlow<RegFlow>("registration"));
  const status = flow?.status;
  if (!status?.activated) return <Navigate to="/register" replace />;
  return (
    <AuthShell title="Your factory account is ready" steps={SIGNUP_STEPS} step={3}>
      <dl className="auth-facts">
        <dt>Factory ID</dt><dd className="mono">{status.factory_id}</dd>
        <dt>Factory</dt><dd>{status.factory_name}</dd>
        <dt>Username</dt><dd className="mono">{status.username}</dd>
      </dl>
      <p className="auth-lede">Keep the factory ID: your operators sign in with it and their PIN once you add them.
        Your own sign-in always asks for your password and a one-time code.</p>
      <Link className="button primary block" to="/login" onClick={() => clearFlow("registration")}>Sign in</Link>
    </AuthShell>
  );
}
