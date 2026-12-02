// Approvals queue: proposed good samples and new models (P1 Task 8b, backend api/approvals.py).
// Nothing changes the model or the thresholds without the owner. Owner: P2 (shell), P1 (content).
import { useEffect, useState } from "react";
import { api, notAvailable, request } from "../lib/api";
import { heatmapObjectUrl } from "../operator/api";
import { ActionButton, ErrorNote, Note, useAsync } from "../shared/ui";

interface Pin { model_version: string; threshold_pass: string; threshold_unsure: string; status: string }
interface Approval {
  approval_id: string;
  kind: "add_sample" | "new_model";
  status: string;
  product_id: string;
  title: string;
  detail: string;
  created_at: string;
  payload: {
    before?: Pin | null;
    after?: (Pin & { n_samples: number; heldout_max: string; warning: string | null }) | null;
  };
}

const enc = encodeURIComponent;

function Photo({ approvalId }: { approvalId: string }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let made: string | null = null;
    let live = true;
    void heatmapObjectUrl(`/approvals/${enc(approvalId)}/image`).then((u) => { made = u; if (live) setSrc(u); });
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [approvalId]);
  return src ? <img className="approval-photo" src={src} alt="Proposed good sample" style={{ maxWidth: "min(100%, 320px)" }} /> : null;
}

function Thresholds({ label, pin }: { label: string; pin: Pin | null | undefined }) {
  if (!pin) return <p><strong>{label}:</strong> none</p>;
  return (
    <p><strong>{label}:</strong> <span className="mono">{pin.model_version}</span>, PASS ≤ {pin.threshold_pass},
      UNSURE ≤ {pin.threshold_unsure} ({pin.status})</p>
  );
}

function Item({ a, onChanged }: { a: Approval; onChanged: () => Promise<void> }) {
  const [item, setItem] = useState(a);
  const act = (what: "approve" | "reject" | "preview") => async () => {
    const r = await request<Approval>(`/approvals/${enc(item.approval_id)}/${what}`, { method: "POST" });
    if (what === "preview") setItem(r);
    else await onChanged();
  };
  return (
    <section className="card">
      <h2>{item.title}</h2>
      <p>{item.detail}</p>
      {item.kind === "add_sample" && <Photo approvalId={item.approval_id} />}
      {item.kind === "new_model" && (
        <>
          <Thresholds label="Now" pin={item.payload.before} />
          {item.payload.after
            ? <>
                <Thresholds label="After" pin={item.payload.after} />
                {item.payload.after.warning && <p className="warning">{item.payload.after.warning}</p>}
              </>
            : <ActionButton kind="secondary" busyText="Building the candidate…" onAction={act("preview")}>Preview the new thresholds</ActionButton>}
          <Note>Running batches keep the model they started with; new batches use the approved one.</Note>
        </>
      )}
      <div className="row wrap actions">
        <ActionButton onAction={act("approve")} busyText="Applying…">Approve</ActionButton>
        <ActionButton kind="danger" onAction={act("reject")}>Reject</ActionButton>
      </div>
    </section>
  );
}

export function Approvals() {
  const approvals = useAsync(() => api.approvals() as Promise<Approval[]>, []);
  return (
    <>
      <h1>Approvals</h1>
      <Note>Nothing changes the model or the thresholds without your approval.</Note>
      {notAvailable(approvals.error) && (
        <Note>The approval queue comes from the vision service (P1). It appears here once it is running.</Note>
      )}
      {!notAvailable(approvals.error) && <ErrorNote error={approvals.error} />}
      {approvals.data && (approvals.data.length
        ? approvals.data.map((a) => <Item key={a.approval_id} a={a} onChanged={approvals.reload} />)
        : <Note>Nothing waiting for approval.</Note>)}
    </>
  );
}
