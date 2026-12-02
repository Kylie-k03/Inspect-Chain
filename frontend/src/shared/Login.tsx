// Login for owners (password) and operators (PIN). Owner: P2 (shell).
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { setSession } from "../lib/session";
import { ErrorNote } from "./ui";

export function Login() {
  const navigate = useNavigate();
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
      const r = await api.login(unit.trim(), name.trim(), secret);
      setSession({ access_token: r.access_token, expires_at: r.expires_at, role: r.role,
                   unit_id: r.unit_id, user_id: r.user_id, name: r.name });
      navigate(r.role === "owner" ? "/owner/batches" : "/operator", { replace: true });
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <h1>Inspect Chain</h1>
      <form onSubmit={submit} className="card">
        <label htmlFor="unit">Unit code</label>
        <input id="unit" value={unit} onChange={(e) => setUnit(e.target.value)} autoComplete="organization" required />
        <label htmlFor="name">Name</label>
        <input id="name" value={name} onChange={(e) => setName(e.target.value)} autoComplete="username" required />
        <label htmlFor="secret">Password or PIN</label>
        <input id="secret" type="password" value={secret} onChange={(e) => setSecret(e.target.value)}
               autoComplete="current-password" required />
        <button type="submit" className="primary" disabled={busy}>{busy ? "Signing in…" : "Log in"}</button>
        <ErrorNote error={error} />
      </form>
    </main>
  );
}
