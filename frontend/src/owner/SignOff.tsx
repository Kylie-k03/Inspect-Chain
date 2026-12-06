// Sign-off: what the signature covers, password re-entry, lock warning, buyer message. Owner: P2.
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router-dom";
import { api, notAvailable } from "../lib/api";
import { groupFingerprint, shortHash } from "../lib/format";
import type { SignOff } from "../lib/types";
import { ActionButton, ErrorNote, Note, Status, useAsync } from "../shared/ui";
import { DispatchBox } from "./Dashboard";

function Done({ res }: { res: SignOff }) {
  const [copied, setCopied] = useState(false);
  const [linkCopied, setLinkCopied] = useState(false);
  const n = res.notification;
  const link = res.buyer_link?.token ? `${window.location.origin}/buyer#token=${res.buyer_link.token}` : null;
  return (
    <section className="card done" role="status">
      <h2>✓ Batch {res.batch_id} is signed and read-only</h2>
      <p>Root hash <span className="mono" data-testid="root">{res.signature.covers.root}</span></p>
      <p>Key fingerprint <strong className="mono">{groupFingerprint(res.signature.fingerprint)}</strong> · signed {res.signature.signed_at}</p>
      <p>Buyer message: <Status value={n.status} /> {n.to_address ?? "no recipient: copy the text below and send it yourself"}
        {n.last_error && <span className="error"> ({n.last_error})</span>}</p>
      <pre className="message">{n.body}</pre>
      <button type="button" className="secondary small" onClick={async () => {
        try { await navigator.clipboard.writeText(n.body); setCopied(true); } catch { setCopied(false); }
      }}>{copied ? "Copied" : "Copy message"}</button>
      {link && (
        <p>Buyer link (shown once, works for this batch only): <span className="mono wrap-all">{link}</span>{" "}
          <button type="button" className="secondary small" onClick={async () => {
            try { await navigator.clipboard.writeText(link); setLinkCopied(true); } catch { setLinkCopied(false); }
          }}>{linkCopied ? "Link copied" : "Copy buyer link"}</button>
        </p>
      )}
      <p className="note">Report: {res.report}</p>
      <div className="row wrap">
        <Link className="button primary" to={`/owner/batches/${res.batch_id}/report`}>View report</Link>
        <ActionButton kind="secondary" onAction={() => api.downloadBundle(res.batch_id)}>Download bundle.json</ActionButton>
        <Link className="button secondary" to={`/owner/batches/${res.batch_id}`}>Back to the batch</Link>
      </div>
    </section>
  );
}

export function SignOffPage() {
  const { batchId = "" } = useParams();
  const batch = useAsync(() => api.batch(batchId), [batchId]);
  const dispatch = useAsync(() => api.dispatch(batchId), [batchId]);
  const key = useAsync(api.signingKey, []);
  const [password, setPassword] = useState("");
  const [email, setEmail] = useState("");
  const [ack, setAck] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<SignOff | null>(null);

  if (result) return <Done res={result} />;
  const b = batch.data;
  if (!b) return <>{batch.loading ? <p>Loading…</p> : <ErrorNote error={batch.error} />}</>;
  if (!b.allowed_actions.includes("sign")) {
    return (
      <section className="card">
        <h1>Sign batch {b.batch_id}</h1>
        <p>This batch is <Status value={b.status} />. Only a completed batch can be signed.</p>
        <Link to={`/owner/batches/${b.batch_id}`}>Back to the batch</Link>
      </section>
    );
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResult(await api.sign(batchId, { password, ...(email.trim() ? { buyer_email: email.trim() } : {}) }));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  const risky = dispatch.data && dispatch.data.decision !== "ready";
  return (
    <>
      <h1>Sign batch {b.batch_id}</h1>
      <section className="card">
        <h2>Your signature will cover</h2>
        <ul>
          <li>The batch root hash <span className="mono">{shortHash(b.chain_tip, 16)}</span>: all {b.record_count} scan records of {b.size} items</li>
          <li>The buyer rule set {b.rule_set_version} <span className="mono">{shortHash(b.rules_sha256, 16)}</span></li>
          <li>The report numbers (built from the records at the moment you sign)</li>
          <li>The lot code <strong>{b.lot_id}</strong>, so this report cannot be reused for another consignment</li>
        </ul>
        {key.data
          ? <p>Signed with your unit key <strong className="mono">{key.data.fingerprint_display}</strong>.</p>
          : <p className="error">No signing key yet: create it in <Link to="/owner/setup">Setup</Link> first.</p>}
      </section>
      {dispatch.data && <DispatchBox dispatch={dispatch.data} />}
      {notAvailable(dispatch.error) && <Note>The dispatch decision is unavailable until the vision service reports pending scans.</Note>}
      {risky && <p className="warning" role="alert">The dispatch decision is not READY. You can still sign; the decision and its reasons stay on the record the buyer sees.</p>}

      <form className="card" onSubmit={submit}>
        <label htmlFor="pw">Re-enter your password</label>
        <input id="pw" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
        <label htmlFor="email">Buyer email (optional: receives the root hash, key fingerprint and a link)</label>
        <input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <label className="inline">
          <input type="checkbox" checked={ack} onChange={(e) => setAck(e.target.checked)} />
          I understand that after signing this batch is locked: no new scans, no edits. Later changes are signed amendments.
        </label>
        <button type="submit" className="primary" disabled={!password || !ack || busy || !key.data}>
          {busy ? "Signing…" : "Sign and lock batch"}
        </button>
        <ErrorNote error={error} />
      </form>
    </>
  );
}
