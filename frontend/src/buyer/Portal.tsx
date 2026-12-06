// Buyer portal: one page for the batch the buyer's link names. Owner: P3 (Task 10), C-062.
// Every figure is from the signed report (what the supplier signed). Buttons: view or download
// the report, download the bundle, accept or reject with notes, re-scan, quality history,
// report a problem.
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import { fractionToPercent, groupFingerprint } from "../lib/format";
import type { BuyerDecision, BuyerPortal } from "../lib/types";
import { ActionButton, ErrorNote, Note, Status, useAsync } from "../shared/ui";

const DECISION = { ready: "READY TO DISPATCH", hold: "HOLD", re_inspect: "RE-INSPECT" } as const;
const RESCAN = {
  consistent: "consistent with the signed report",
  inconsistent: "not consistent with the signed report",
  inconclusive: "no conclusion",
} as const;

function Summary({ p }: { p: BuyerPortal }) {
  const f = p.figures;
  return (
    <>
      <h1>Batch {p.batch_id} <Status value={p.status} /></h1>
      {p.seeded && <p className="seeded">SEEDED demo batch: not real inspections.</p>}
      <p className="note">Lot {p.lot_id}{p.product_id ? ` · product ${p.product_id}` : ""} · signed {p.signed_at}</p>
      {p.decision && (
        <section className={`card decision decision-${p.decision}`} aria-label="Supplier's dispatch decision">
          <h2>Supplier's decision: {DECISION[p.decision]}</h2>
          {p.reasons.length ? <ul>{p.reasons.map((r) => <li key={r}>{r}</li>)}</ul> : <p>Within all buyer limits.</p>}
        </section>
      )}
      <div className="tiles">
        <div className="tile"><span>Inspected</span><strong>{f.scanned ?? "–"} / {f.batch_size ?? "–"}</strong></div>
        <div className="tile"><span>Coverage</span><strong>{fractionToPercent(f.coverage)}</strong></div>
        <div className="tile"><span>Passed</span><strong>{f.passed ?? "–"}</strong></div>
        <div className="tile"><span>Failed</span><strong>{f.failed ?? "–"}</strong></div>
        <div className="tile"><span>Defect rate</span><strong>{fractionToPercent(f.defect_rate)}</strong></div>
      </div>
    </>
  );
}

function Files({ p }: { p: BuyerPortal }) {
  return (
    <section className="card">
      <h2>Report and records</h2>
      <div className="row wrap actions">
        <Link className="button primary" to="/buyer/report">View report</Link>
        <ActionButton kind="secondary" busyText="Preparing…" onAction={() => api.downloadReport(p.batch_id, "buyer")}>
          Download PDF
        </ActionButton>
        <ActionButton kind="secondary" onAction={() => api.downloadBundle(p.batch_id, false, "buyer")}>
          Download bundle.json
        </ActionButton>
      </div>
      <p>Root hash <span className="mono wrap-all">{p.root}</span></p>
      <p>Key fingerprint <strong className="mono">{groupFingerprint(p.key_fingerprint)}</strong></p>
      <Note>
        Compare these two values with the sign-off message the supplier sent you. To check the records yourself,
        open the bundle in the verifier (the link and QR code are in the report): it works offline and shows Records
        Intact only if nothing was changed after signing.
      </Note>
    </section>
  );
}

function DecisionBox({ p, onSaved }: { p: BuyerPortal; onSaved: () => Promise<void> }) {
  const mine = p.my_outcome;
  const [editing, setEditing] = useState(!mine);
  const [notes, setNotes] = useState("");
  useEffect(() => setEditing(!mine), [mine]);

  async function save(decision: BuyerDecision) {
    await api.recordOutcome(p.batch_id, decision, notes);
    setNotes("");
    await onSaved();
  }

  return (
    <section className="card" aria-label="Your decision">
      <h2>Your decision</h2>
      {mine && !editing ? (
        <>
          <p>
            You <strong>{mine.decision === "accepted" ? "accepted" : "rejected"}</strong> this batch on {mine.created_at.slice(0, 10)}.
            {mine.notes && <> Notes: “{mine.notes}”</>}
          </p>
          <button type="button" className="secondary" onClick={() => setEditing(true)}>Change decision</button>
        </>
      ) : (
        <>
          <Note>Tell the supplier whether you accept the goods. Your notes go to the supplier with your decision.</Note>
          <label htmlFor="outcome-notes">Notes (optional)</label>
          <textarea id="outcome-notes" rows={3} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} />
          <div className="row wrap actions">
            <ActionButton onAction={() => save("accepted")}>Accept batch</ActionButton>
            <ActionButton kind="danger" onAction={() => save("rejected")}>Reject batch</ActionButton>
            {mine && <button type="button" className="secondary" onClick={() => setEditing(false)}>Cancel</button>}
          </div>
        </>
      )}
    </section>
  );
}

function Problems({ batchId }: { batchId: string }) {
  const list = useAsync(() => api.disputes(batchId, "buyer"), [batchId]);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [serial, setSerial] = useState("");
  return (
    <section className="card" aria-label="Problems you reported">
      <h2>Problems you reported</h2>
      {list.data && list.data.length > 0 ? (
        <ul>
          {list.data.map((d) => (
            <li key={d.id}>
              <Status value={d.status} /> {d.serial_id ? <span className="mono">{d.serial_id}</span> : "whole batch"}: {d.description}
              <span className="note"> ({d.created_at.slice(0, 10)})</span>
            </li>
          ))}
        </ul>
      ) : <Note>None yet.</Note>}
      <ErrorNote error={list.error} />
      {open ? (
        <div className="stack">
          <label htmlFor="problem-text">What is wrong?</label>
          <textarea id="problem-text" rows={3} maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
          <label htmlFor="problem-serial">Item serial number (optional, from the report)</label>
          <input id="problem-serial" value={serial} onChange={(e) => setSerial(e.target.value)} placeholder={`${batchId}-0001`} />
          <div className="row wrap actions">
            <ActionButton disabled={text.trim().length < 3} onAction={async () => {
              await api.openDispute(batchId, text.trim(), serial.trim() || null, "buyer");
              setText("");
              setSerial("");
              setOpen(false);
              await list.reload();
            }}>Send to the supplier</ActionButton>
            <button type="button" className="secondary" onClick={() => setOpen(false)}>Cancel</button>
          </div>
        </div>
      ) : (
        <button type="button" className="secondary" onClick={() => setOpen(true)}>Report a problem</button>
      )}
    </section>
  );
}

export function Portal({ p, reload }: { p: BuyerPortal; reload: () => Promise<void> }) {
  useEffect(() => { void reload(); }, [reload]); // fresh figures each time the buyer comes back here
  return (
    <>
      <Summary p={p} />
      <Files p={p} />
      <DecisionBox p={p} onSaved={reload} />
      <div className="grid2-cards">
        <section className="card">
          <h2>Re-scan received items</h2>
          <p>Scan 5 to 10 items from the delivery with your camera. The supplier's server compares them with the signed
            report. This is a small-sample check, not an inspection of the lot.</p>
          {p.latest_rescan
            ? <p>Your latest re-scan: <strong>{RESCAN[p.latest_rescan]}</strong> ({p.rescans} in total).</p>
            : <Note>You have not re-scanned this batch.</Note>}
          <Link className="button secondary" to="/buyer/rescan">Re-scan received items</Link>
        </section>
        <section className="card">
          <h2>Quality history</h2>
          <p>How this product's defect rate has moved over the supplier's signed batches.</p>
          <Link className="button secondary" to="/buyer/history">Quality history</Link>
        </section>
      </div>
      <Problems batchId={p.batch_id} />
    </>
  );
}
