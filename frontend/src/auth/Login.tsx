// Sign in: owner account (username/email + password, then a code) or unit code (operators,
// demo users: unit + name + password/PIN). Then the one-time code screen. Owner: P2.
import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { getBuyerToken } from "../lib/buyer";
import { setSession } from "../lib/session";
import type { LoginResponse, LoginResult, OtpChallenge } from "../lib/types";
import {
  Alert, AuthShell, clearFlow, DevDeliveryNote, loadFlow, messageOf, OtpInput, PasswordField, ResendRow, saveFlow,
} from "./parts";

interface LoginFlow {
  challenge: OtpChallenge;
  remember: boolean;
}

function homeFor(r: LoginResponse): string {
  return r.role === "owner" ? "/owner/batches" : "/operator";
}

function useFinish() {
  const navigate = useNavigate();
  return (r: LoginResult, remember: boolean) => {
    if ("access_token" in r) {
      setSession({ access_token: r.access_token, expires_at: r.expires_at, role: r.role, unit_id: r.unit_id,
                   user_id: r.user_id, name: r.name }, remember);
      clearFlow("login");
      navigate(homeFor(r), { replace: true });
    } else {
      saveFlow<LoginFlow>("login", { challenge: r, remember });
      navigate("/login/verify");
    }
  };
}

export function LoginPage() {
  const location = useLocation();
  const notice = (location.state as { notice?: string } | null)?.notice;
  const [tab, setTab] = useState<"account" | "unit">("account");
  const hasBuyerLink = getBuyerToken() !== null; // this tab already opened a buyer link
  return (
    <AuthShell title="Sign in" lede="Factory owners sign in with their account. Operators use the unit code their owner gave them.">
      {/* tabs: owner account (username or email, password, then a code) | operator login (unit code + PIN) */}
      <div className="auth-tabs" role="tablist" aria-label="Sign-in method">
        <button type="button" role="tab" id="tab-account" aria-selected={tab === "account"} aria-controls="panel-account"
                onClick={() => setTab("account")}>Owner account</button>
        <button type="button" role="tab" id="tab-unit" aria-selected={tab === "unit"} aria-controls="panel-unit"
                onClick={() => setTab("unit")}>Operator login</button>
      </div>
      {notice && <Alert kind="ok">{notice}</Alert>}
      {tab === "account"
        ? <div role="tabpanel" id="panel-account" aria-labelledby="tab-account"><AccountForm /></div>
        : <div role="tabpanel" id="panel-unit" aria-labelledby="tab-unit"><UnitForm /></div>}
      <p className="auth-foot">New factory? <Link to="/register">Create a factory account</Link></p>
      <p className="auth-foot buyer-hint">
        Buying from a factory? You do not sign in here: open the link in the message your supplier sent you.
        {hasBuyerLink && <> <Link to="/buyer">Back to your batch</Link></>}
      </p>
    </AuthShell>
  );
}

function AccountForm() {
  const finish = useFinish();
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [remember, setRemember] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      finish(await api.loginAccount(identifier.trim(), password, remember), remember);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="auth-form" onSubmit={submit} noValidate>
      <div className="auth-field">
        <label htmlFor="identifier">Username or email</label>
        <input id="identifier" value={identifier} onChange={(e) => setIdentifier(e.target.value)}
               autoComplete="username" required />
      </div>
      <PasswordField id="password" label="Password" value={password} onChange={setPassword} autoComplete="current-password" />
      <div className="row wrap between">
        <label className="inline" htmlFor="remember">
          <input id="remember" type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          Remember me on this device for 30 days
        </label>
        <Link to="/forgot-password">Forgot password?</Link>
      </div>
      <button type="submit" className="primary block" disabled={busy || !identifier.trim() || !password} aria-busy={busy}>
        {busy ? "Checking…" : "Continue"}
      </button>
      {error ? <Alert>{messageOf(error)}</Alert> : null}
    </form>
  );
}

function UnitForm() {
  const finish = useFinish();
  const [unit, setUnit] = useState("");
  const [name, setName] = useState("");
  const [secret, setSecret] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      finish(await api.login(unit.trim(), name.trim(), secret), false);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="auth-form" onSubmit={submit}>
      <div className="auth-field">
        <label htmlFor="unit">Unit code</label>
        <input id="unit" value={unit} onChange={(e) => setUnit(e.target.value)} autoComplete="organization" required
               placeholder="UNIT-001" />
      </div>
      <div className="auth-field">
        <label htmlFor="name">Name</label>
        <input id="name" value={name} onChange={(e) => setName(e.target.value)} autoComplete="username" required />
      </div>
      <PasswordField id="secret" label="Password or PIN" value={secret} onChange={setSecret} autoComplete="current-password" />
      <button type="submit" className="primary block" disabled={busy} aria-busy={busy}>{busy ? "Signing in…" : "Log in"}</button>
      {error ? <Alert>{messageOf(error)}</Alert> : null}
    </form>
  );
}

export function LoginVerifyPage() {
  const [flow] = useState(() => loadFlow<LoginFlow>("login")); // read once: finishing clears it
  const finish = useFinish();
  const [challenge, setChallenge] = useState<OtpChallenge | null>(flow?.challenge ?? null);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  if (!flow || !challenge) return <Navigate to="/login" replace />;

  async function verify(value = code) {
    if (!challenge || value.length !== 6 || busy) return;
    setBusy(true);
    setError(null);
    try {
      finish(await api.verifyOtp<LoginResponse>(challenge.challenge_id, value), flow!.remember);
    } catch (err) {
      setError(err);
      setCode("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Enter your sign-in code"
               lede={<>We sent a 6-digit code to <strong>{challenge.destination}</strong>.</>}>
      <form className="auth-form" onSubmit={(e) => { e.preventDefault(); void verify(); }}>
        <OtpInput value={code} onChange={setCode} onComplete={(v) => void verify(v)} disabled={busy} label="Sign-in code" />
        <DevDeliveryNote challenge={challenge} />
        <button type="submit" className="primary block" disabled={busy || code.length !== 6} aria-busy={busy}>
          {busy ? "Verifying…" : "Sign in"}
        </button>
        {error ? <Alert>{messageOf(error)}</Alert> : null}
        <ResendRow challenge={challenge} allowSwitch onResent={(c) => {
          setChallenge(c);
          saveFlow<LoginFlow>("login", { challenge: c, remember: flow.remember });
        }} />
      </form>
      <p className="auth-foot"><Link to="/login">Back to sign in</Link></p>
    </AuthShell>
  );
}
