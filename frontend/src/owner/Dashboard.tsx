// Live batch dashboard. Owner: P2.
// Buttons come from the server's allowed_actions for this batch and role, so a signed batch
// never offers "Complete". The server still refuses anything not allowed.
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, notAvailable } from "../lib/api";
import { fractionToPercent, groupFingerprint, shortHash } from "../lib/format";
import type { BatchReviewSummary, Dashboard as DashboardData, Dispatch } from "../lib/types";
import { ActionButton, ErrorNote, Note, Status, useAsync } from "../shared/ui";

const DECISION = { ready: "READY", hold: "HOLD", re_inspect: "RE-INSPECT" } as const;

export function DispatchBox({ dispatch }: { dispatch: Dispatch }) {
  return (
    <section className={`card decision decision-${dispatch.decision}`} aria-label="Dispatch decision">
      <h2>Dispatch: {DECISION[dispatch.decision]}</h2>
      {dispatch.reasons.length ? <ul>{dispatch.reasons.map((r) => <li key={r}>{r}</li>)}</ul> : <p>Within all buyer limits.</p>}
      {dispatch.limits && (
        <p className="note">Buyer limits: defect rate at most {fractionToPercent(dispatch.limits.max_defect_rate)},
          coverage at least {fractionToPercent(dispatch.limits.min_coverage)}.</p>
      )}
      <p className="note">AQL: {dispatch.aql.message}</p>
    </section>
  );
}

function Tiles({ d }: { d: DashboardData }) {
  const f = d.figures;
  const tiles: [string, string][] = [
    ["Scanned", `${f.scanned} / ${f.batch_size} (${fractionToPercent(f.coverage)})`],
    ["Yield", fractionToPercent(d.yield_rate)],
    ["Defect rate", fractionToPercent(f.defect_rate)],
    ["Override rate", fractionToPercent(d.override_rate)],
    ["UNSURE items", String(d.unsure_count)],
    ["Flagged by rules", String(f.flagged)],
  ];
  return (
    <div className="tiles">
      {tiles.map(([k, v]) => <div key={k} className="tile"><span>{k}</span><strong>{v}</strong></div>)}
    </div>
  );
}

function Alerts({ batchId }: { batchId: string }) {
  const alerts = useAsync(() => api.alerts(batchId), [batchId], 10000);
  if (notAvailable(alerts.error)) return <Note>Mid-shift alerts appear here once the alert service (P3) is running.</Note>;
  if (alerts.error) return <ErrorNote error={alerts.error} />;
  const list = alerts.data ?? [];
  return list.length ? <ul>{list.map((a, i) => <li key={i}><code>{JSON.stringify(a)}</code></li>)}</ul> : <Note>No alerts.</Note>;
}

function BatchReview({ batchId }: { batchId: string }) {
  const [review, setReview] = useState<BatchReviewSummary | null>(null);
  return (
    <section className="card" aria-label="Batch review">
      <ActionButton kind="secondary" busyText="Reviewing…" onAction={async () => {
        setReview(await api.reviewBatch(batchId));
      }}>Run batch review</ActionButton>
      <div aria-live="polite">
        {review && <>
          <p>{review.summary}</p>
          <p className="note">Source: <strong>{review.source === "lyzr" ? "Lyzr" : review.source}</strong></p>
        </>}
      </div>
    </section>
  );
}

function SignedSummary({ batchId }: { batchId: string }) {
  const sig = useAsync(() => api.signature(batchId), [batchId]);
  if (!sig.data) return <ErrorNote error={sig.error} />;
  const n = sig.data.notification;
  return (
    <section className="card">
      <h2>Signature</h2>
      <p>Root hash <span className="mono">{sig.data.signature.covers.root}</span></p>
      <p>Key fingerprint <strong className="mono">{groupFingerprint(sig.data.signature.fingerprint)}</strong> · signed {sig.data.signature.signed_at}</p>
      {n && (
        <p>Buyer message: <Status value={n.status} /> {n.to_address ?? "no recipient"}{" "}
          {n.status !== "sent" && (
            <ActionButton kind="secondary" onAction={async () => { await api.notify(batchId); await sig.reload(); }}>Send again</ActionButton>
          )}
        </p>
      )}
    </section>
  );
}

/** The buyer's accept / reject decisions and the problems they reported (C-062). */
function BuyerSection({ batchId }: { batchId: string }) {
  const outcomes = useAsync(() => api.outcomes(batchId), [batchId], 15000);
  const disputes = useAsync(() => api.disputes(batchId), [batchId], 15000);
  const latest = outcomes.data?.[outcomes.data.length - 1];
  return (
    <section className="card" aria-label="Buyer">
      <h2>Buyer</h2>
      {latest ? (
        <p>Current decision: <strong>{latest.decision === "accepted" ? "ACCEPTED" : "REJECTED"}</strong> on {latest.created_at.slice(0, 10)}
          {latest.notes && <> · “{latest.notes}”</>}</p>
      ) : <Note>The buyer has not accepted or rejected this batch yet.</Note>}
      {outcomes.data && outcomes.data.length > 1 && (
        <details>
          <summary>Earlier decisions ({outcomes.data.length - 1})</summary>
          <ul>{outcomes.data.slice(0, -1).map((o) => <li key={o.id}>{o.created_at.slice(0, 10)}: {o.decision}{o.notes ? ` · “${o.notes}”` : ""}</li>)}</ul>
        </details>
      )}
      <h3>Problems reported</h3>
      {disputes.data && disputes.data.length > 0 ? (
        <table className="table">
          <thead><tr><th>Status</th><th>Item</th><th>Problem</th><th>From</th><th>Date</th><th /></tr></thead>
          <tbody>
            {disputes.data.map((d) => (
              <tr key={d.id}>
                <td><Status value={d.status} /></td>
                <td className="mono">{d.serial_id ?? "whole batch"}</td>
                <td>{d.description}</td>
                <td>{d.opened_by}</td>
                <td>{d.created_at.slice(0, 10)}</td>
                <td>{d.status === "open" && (
                  <ActionButton kind="secondary" onAction={async () => { await api.closeDispute(batchId, d.id); await disputes.reload(); }}>
                    Close
                  </ActionButton>
                )}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <Note>No problems reported.</Note>}
      <Note>To see an item's scan, search its serial number in <Link to="/owner/lookup">Lookup</Link>.</Note>
      <ErrorNote error={outcomes.error ?? disputes.error} />
    </section>
  );
}

function Amend({ batchId, onDone }: { batchId: string; onDone: () => Promise<void> }) {
  const [kind, setKind] = useState("correction");
  const [reason, setReason] = useState("");
  const [password, setPassword] = useState("");
  return (
    <section className="card">
      <h2>Add an amendment</h2>
      <Note>Signed records are never edited. An amendment is a separate, signed note linked to the batch.</Note>
      <div className="grid2">
        <label htmlFor="am-kind">Kind</label>
        <select id="am-kind" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="correction">correction</option><option value="note">note</option>
          <option value="dispute">dispute</option><option value="rescan_result">re-scan result</option>
        </select>
        <label htmlFor="am-reason">Reason</label>
        <textarea id="am-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
        <label htmlFor="am-pw">Your password</label>
        <input id="am-pw" type="password" value={password} onChange={(e) => setPassword(e.target.value)} />
      </div>
      <ActionButton disabled={reason.trim().length < 3 || !password} onAction={async () => {
        await api.amend(batchId, { password, kind, reason: reason.trim(), details: {} });
        setReason("");
        setPassword("");
        await onDone();
      }}>Sign amendment</ActionButton>
    </section>
  );
}

export function Dashboard() {
  const { batchId = "" } = useParams();
  const dash = useAsync(() => api.dashboard(batchId), [batchId], 5000);
  const d = dash.data;
  if (!d) return <>{dash.loading ? <p>Loading…</p> : <ErrorNote error={dash.error} />}</>;
  const b = d.batch;
  const can = (a: string) => b.allowed_actions.includes(a as never);

  return (
    <>
      <h1>Batch {b.batch_id} <Status value={b.status} /></h1>
      {b.seeded && <p className="seeded">SEEDED demo batch: not real inspections.</p>}
      <p className="note">Lot {b.lot_id} · product {b.product_id} · model {b.model_version ?? "–"} (PASS ≤ {b.threshold_pass ?? "–"},
        UNSURE ≤ {b.threshold_unsure ?? "–"}, {b.threshold_status ?? "–"}) · rules {b.rule_set_version ?? "–"} {shortHash(b.rules_sha256)}</p>
      {b.threshold_label && <p className="note">Thresholds: {b.threshold_label}</p>}

      <div className="row wrap actions" aria-label="Batch actions">
        {can("complete") && <ActionButton onAction={async () => { await api.complete(b.batch_id); await dash.reload(); }}>Mark complete</ActionButton>}
        {can("reopen") && <ActionButton kind="secondary" onAction={async () => { await api.reopen(b.batch_id); await dash.reload(); }}>Reopen</ActionButton>}
        {can("sign") && <Link className="button primary" to={`/owner/batches/${b.batch_id}/sign`}>Review and sign</Link>}
        {can("download") && (
          <>
            <Link className="button primary" to={`/owner/batches/${b.batch_id}/report`}>View report</Link>
            <ActionButton kind="secondary" busyText="Preparing…" onAction={() => api.downloadReport(b.batch_id)}>Download report PDF</ActionButton>
            <ActionButton kind="secondary" onAction={() => api.downloadBundle(b.batch_id)}>Download bundle.json</ActionButton>
            <ActionButton kind="secondary" onAction={() => api.downloadBundle(b.batch_id, true)}>Download bundle.zip</ActionButton>
          </>
        )}
        <Link className="button secondary" to={`/owner/history/${b.product_id}`}>Product history</Link>
      </div>

      <Tiles d={d} />
      {d.dispatch ? <DispatchBox dispatch={d.dispatch} /> : null}
      {b.batch_id === batchId && b.status !== "open" && <BatchReview key={batchId} batchId={batchId} />}
      {d.figures.blocking_flags.length > 0 && (
        <section className="card"><h2>Integrity flags</h2><ul>{d.figures.blocking_flags.map((f) => <li key={f}>{f}</li>)}</ul></section>
      )}

      <section className="card">
        <h2>Operators</h2>
        <table className="table">
          <thead><tr><th>Operator</th><th>Scans</th><th>AI FAIL calls</th><th>FAIL changed to pass</th><th>Rate</th></tr></thead>
          <tbody>
            {d.operators.map((o) => (
              <tr key={o.operator_id}>
                <td>{o.operator_id}</td><td>{o.scans}</td><td>{o.ai_fail_calls}</td><td>{o.fail_overridden_to_pass}</td>
                <td>{fractionToPercent(o.fail_override_rate)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <p className="note">Second opinion: {d.second_opinion.compared} compared, AI flagged {d.second_opinion.ai_failed_operator_passed} item(s) the operator had passed.</p>
      </section>

      <section className="card"><h2>Alerts</h2><Alerts batchId={b.batch_id} /></section>
      {(b.status === "signed" || b.status === "amended") && <SignedSummary batchId={b.batch_id} />}
      {(b.status === "signed" || b.status === "amended") && <BuyerSection batchId={b.batch_id} />}
      {can("amend") && <Amend batchId={b.batch_id} onDone={dash.reload} />}
      {d.notes.length > 0 && <ul className="note">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
      <ErrorNote error={dash.error} />
    </>
  );
}
