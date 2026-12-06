// Password recovery: identifier -> code -> new password. Owner: P2.
// The first answer is the same whether or not the account exists.
import { useState, type FormEvent } from "react";
import { Link, Navigate, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import type { OtpChallenge, OtpChannel, ResetGrant } from "../lib/types";
import {
  Alert, AuthShell, clearFlow, DevDeliveryNote, loadFlow, messageOf, OtpInput, PasswordField,
  passwordProblems, ResendRow, saveFlow, StrengthHint,
} from "./parts";

export function ForgotPage() {
  const navigate = useNavigate();
  const [identifier, setIdentifier] = useState("");
  const [channel, setChannel] = useState<OtpChannel>("email");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      saveFlow<OtpChallenge>("reset", await api.forgotPassword(identifier.trim(), channel));
      clearFlow("grant");
      navigate("/forgot-password/verify");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Reset your password"
               lede="Enter your username or email. If it belongs to an account, we send a code to the email or mobile number registered with it.">
      <form className="auth-form" onSubmit={submit}>
        <div className="auth-field">
          <label htmlFor="forgot-identifier">Username or email</label>
          <input id="forgot-identifier" value={identifier} onChange={(e) => setIdentifier(e.target.value)}
                 autoComplete="username" required />
        </div>
        <fieldset className="auth-choice">
          <legend>Send the code by</legend>
          <label className="inline" htmlFor="ch-email">
            <input id="ch-email" type="radio" name="channel" checked={channel === "email"} onChange={() => setChannel("email")} /> Email
          </label>
          <label className="inline" htmlFor="ch-sms">
            <input id="ch-sms" type="radio" name="channel" checked={channel === "sms"} onChange={() => setChannel("sms")} /> SMS
          </label>
        </fieldset>
        <button type="submit" className="primary block" disabled={busy || !identifier.trim()} aria-busy={busy}>
          {busy ? "Sending…" : "Send code"}
        </button>
        {error ? <Alert>{messageOf(error)}</Alert> : null}
      </form>
      <p className="auth-foot"><Link to="/login">Back to sign in</Link></p>
    </AuthShell>
  );
}

export function ForgotVerifyPage() {
  const navigate = useNavigate();
  const [challenge, setChallenge] = useState<OtpChallenge | null>(loadFlow<OtpChallenge>("reset"));
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  if (!challenge) return <Navigate to="/forgot-password" replace />;

  async function verify(value = code) {
    if (!challenge || value.length !== 6 || busy) return;
    setBusy(true);
    setError(null);
    try {
      saveFlow<ResetGrant>("grant", await api.verifyOtp<ResetGrant>(challenge.challenge_id, value));
      navigate("/reset-password");
    } catch (err) {
      setError(err);
      setCode("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Enter the reset code" lede={<>If the account exists, a 6-digit code went to <strong>{challenge.destination}</strong>.</>}>
      <form className="auth-form" onSubmit={(e) => { e.preventDefault(); void verify(); }}>
        <OtpInput value={code} onChange={setCode} onComplete={(v) => void verify(v)} disabled={busy} label="Reset code" />
        <DevDeliveryNote challenge={challenge} />
        <button type="submit" className="primary block" disabled={busy || code.length !== 6} aria-busy={busy}>
          {busy ? "Verifying…" : "Continue"}
        </button>
        {error ? <Alert>{messageOf(error)}</Alert> : null}
        <ResendRow challenge={challenge} onResent={(c) => { setChallenge(c); saveFlow("reset", c); }} />
      </form>
      <p className="auth-foot"><Link to="/forgot-password">Start again</Link></p>
    </AuthShell>
  );
}

export function ResetPasswordPage() {
  const navigate = useNavigate();
  const [grant] = useState(() => loadFlow<ResetGrant>("grant")); // read once: saving clears it
  const [pw, setPw] = useState("");
  const [confirm, setConfirm] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  if (!grant) return <Navigate to="/forgot-password" replace />;

  const problems = passwordProblems(pw);
  const mismatch = confirm.length > 0 && confirm !== pw;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const r = await api.resetPassword(grant!.reset_token, pw, confirm);
      clearFlow("grant");
      clearFlow("reset");
      navigate("/login", { replace: true, state: { notice: r.message } });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthShell title="Choose a new password" lede="Signing in with the new password ends every other session of this account.">
      <form className="auth-form" onSubmit={submit} noValidate>
        <PasswordField id="new-password" label="New password" value={pw} onChange={setPw} autoComplete="new-password"
                       describedBy="new-password-hint" invalid={pw.length > 0 && problems.length > 0} />
        <StrengthHint id="new-password-hint" password={pw} avoid={[]} />
        <PasswordField id="confirm-password" label="Confirm new password" value={confirm} onChange={setConfirm}
                       autoComplete="new-password" invalid={mismatch} />
        {mismatch && <p className="field-error">The two passwords do not match.</p>}
        <button type="submit" className="primary block" disabled={busy || problems.length > 0 || confirm !== pw} aria-busy={busy}>
          {busy ? "Saving…" : "Save new password"}
        </button>
        {error ? <Alert>{messageOf(error)}</Alert> : null}
      </form>
    </AuthShell>
  );
}
