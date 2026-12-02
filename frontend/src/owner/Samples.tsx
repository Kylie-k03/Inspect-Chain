// Setup step: good samples, health check, build the model (P1 Tasks 2, 4, 5). Owner: P1.
// Backend: backend/app/api/samples.py. Flags are advice: the owner keeps or removes each sample.
import { useState } from "react";
import { ApiError, notAvailable, request } from "../lib/api";
import { ActionButton, ErrorNote, Note, useAsync } from "../shared/ui";

interface Sample { sample_id: string; image_sha256: string; status: "active" | "removed"; kept: boolean; created_at: string }
interface Flag { sample_id: string; reason: "outlier" | "near_duplicate" | "quality"; detail: string;
                 heldout_score: string | null; robust_z: string | null; duplicate_of: string | null }
interface Thresholds { model_version: string; threshold_pass: string; threshold_unsure: string; status: string;
                       n_samples: number; heldout_max: string; heldout_median: string; margin: string; band: string;
                       computed_at: string; warning: string | null }
interface ModelInfo { model_version: string; created_at: string; is_current: boolean; n_samples: number; calibrations: Thresholds[] }

interface Drift { status: "not_enough" | "ok" | "watch" | "drift"; message: string; recent_passed: number;
                  recent_median: string | null; heldout_median: string; threshold_pass: string }

/** Task 9: are good items drifting towards the PASS limit since setup? */
function DriftNote({ productId, version }: { productId: string; version: string }) {
  const drift = useAsync(() => request<Drift>(`/products/${enc(productId)}/drift`), [productId, version]);
  if (!drift.data) return null;
  const d = drift.data;
  const cls = d.status === "drift" ? "error" : d.status === "watch" ? "warning" : "note";
  return (
    <p className={cls} aria-label="Model health">
      Model health: {d.message}
      {d.recent_median && ` (recent good items median ${d.recent_median}, at setup ${d.heldout_median}, PASS limit ${d.threshold_pass})`}
    </p>
  );
}

const MIN_SAMPLES = 10;
const REASON = { outlier: "Looks different", near_duplicate: "Duplicate", quality: "Photo quality" };
const enc = encodeURIComponent;

export function SamplesStep({ productId, roiSet }: { productId: string; roiSet: boolean }) {
  const base = `/products/${enc(productId)}`;
  const samples = useAsync(() => request<Sample[]>(`${base}/samples`), [productId]);
  const health = useAsync(() => request<Flag[]>(`${base}/samples/health`), [productId]);
  const models = useAsync(() => request<ModelInfo[]>(`${base}/model`), [productId]);
  const [uploadErrors, setUploadErrors] = useState<string[]>([]);
  const [built, setBuilt] = useState<Thresholds | null>(null);

  if (notAvailable(samples.error)) {
    return <Note>Good-sample capture and the sample health check come from the vision service (P1). They appear here once it is running.</Note>;
  }
  if (!roiSet) return <Note>Save the inspection region first: samples are cropped to it.</Note>;

  const active = (samples.data ?? []).filter((s) => s.status === "active");
  const current = (models.data ?? []).find((m) => m.is_current);
  const latest = built ?? current?.calibrations.at(-1) ?? null;
  const flags = health.data ?? [];

  const upload = async (files: FileList) => {
    const errors: string[] = [];
    for (const f of Array.from(files)) {
      const form = new FormData();
      form.append("image", f, f.name);
      try {
        await request(`${base}/samples`, { method: "POST", form });
      } catch (e) {
        const msgs = e instanceof ApiError && Array.isArray((e.details as { messages?: string[] })?.messages)
          ? (e.details as { messages: string[] }).messages.join("; ") : e instanceof Error ? e.message : String(e);
        errors.push(`${f.name}: ${msgs}`);
      }
    }
    setUploadErrors(errors);
    await Promise.all([samples.reload(), health.reload()]);
  };

  const decide = async (sampleId: string, action: "keep" | "remove" | "restore") => {
    await request(`${base}/samples/${enc(sampleId)}/decision`, { method: "POST", body: { action } });
    await Promise.all([samples.reload(), health.reload()]);
  };

  return (
    <div>
      <Note>
        Photograph {MIN_SAMPLES}–30 different GOOD items on the rig (gray card in its corner, item inside the outline).
        Each photo is checked like a scan; a photo that fails the check is not kept.
      </Note>
      <input type="file" accept="image/jpeg,image/png" multiple aria-label="Good sample photos"
             onChange={(e) => { if (e.target.files?.length) void upload(e.target.files); e.target.value = ""; }} />
      {uploadErrors.length > 0 && (
        <ul className="error" aria-label="Photos not added">{uploadErrors.map((m) => <li key={m}>{m}</li>)}</ul>
      )}
      <p><strong>{active.length}</strong> good samples{active.length < MIN_SAMPLES ? ` (at least ${MIN_SAMPLES} needed)` : ""}.</p>

      {flags.length > 0 && (
        <table className="table" aria-label="Flagged samples">
          <thead><tr><th>Sample</th><th>Why</th><th>Details</th><th /></tr></thead>
          <tbody>
            {flags.map((f) => (
              <tr key={`${f.sample_id}-${f.reason}`}>
                <td className="mono">{f.sample_id}</td>
                <td>{REASON[f.reason]}</td>
                <td>{f.detail}{f.duplicate_of ? ` (same as ${f.duplicate_of})` : ""}</td>
                <td className="row">
                  <ActionButton kind="secondary" onAction={() => decide(f.sample_id, "keep")}>Keep</ActionButton>
                  <ActionButton kind="danger" onAction={() => decide(f.sample_id, "remove")}>Remove</ActionButton>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {flags.length === 0 && active.length >= 3 && !health.loading && <Note>No sample was flagged.</Note>}
      <ErrorNote error={health.error && !notAvailable(health.error) ? health.error : null} />

      <div className="actions">
        <ActionButton disabled={active.length < MIN_SAMPLES} busyText="Building the model…" onAction={async () => {
          setBuilt(await request<Thresholds>(`${base}/model`, { method: "POST" }));
          await models.reload();
        }}>Build model and calibrate</ActionButton>
      </div>
      {latest && (
        <div className="card done" aria-label="Current model">
          <p>Model <span className="mono">{latest.model_version}</span> from {latest.n_samples} samples
            ({latest.status}, calibrated {latest.computed_at}).</p>
          <p>PASS up to <strong>{latest.threshold_pass}</strong>, UNSURE up to <strong>{latest.threshold_unsure}</strong>,
            above that FAIL. Held-out good samples scored up to {latest.heldout_max} (median {latest.heldout_median}).</p>
          {latest.warning && <p className="warning">{latest.warning}</p>}
          <Note>New batches use this model and these thresholds; existing batches keep the ones they were created with.</Note>
          <DriftNote productId={productId} version={latest.model_version} />
        </div>
      )}
      <ErrorNote error={samples.error} />
    </div>
  );
}
