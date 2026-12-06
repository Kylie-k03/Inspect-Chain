// Buyer re-scan screen. Owner: P3 (P3 Task 8).
//
// The buyer scans 5-10 received items with the camera, can mark items damaged in transit, and
// sends them in one request: POST /batches/{id}/rescan. The supplier's server scores them with
// the bundle's model and answers consistent, inconsistent or inconclusive, with the numbers.
// Every outcome is shown as a "small-sample check", never as proof.
//
// Not wired into App.tsx yet (P2's file): request R-32 asks P2 to mount the /buyer routes and to
// let request() send a buyer token. Until then this screen reads the magic-link token from
// "#token=..." and sends it itself. Live capture checks (P1's checks.ts) wait for R-33.

import { useEffect, useRef, useState } from "react";
import { API_BASE, ApiError } from "../lib/api";

const MIN_ITEMS = 5;
const MAX_ITEMS = 10;
const MAX_FRAMES_PER_ITEM = 3;

type Outcome = "consistent" | "inconsistent" | "inconclusive";
type Reason = "too_few_items" | "model_mismatch" | "conditions_differ";

export interface RescanResult {
  batch_id: string;
  label: "small-sample check";
  outcome: Outcome;
  reason: Reason | null;
  items_scanned: number;
  items_excluded: number;
  fail_count: number;
  shifted_count: number | null;
  p_fail: string | null;
  p_shift: string | null;
  alpha: string;
  p0: string;
  shipped_p95: string | null;
  model_version: string;
  bundle_model_version: string;
  condition_warnings: string[];
}

interface Item {
  frames: Blob[];
  excluded: boolean;
}

interface Camera {
  label: string;
  width: number;
  height: number;
}

export function buyerToken(): string | null {
  const fromHash = new URLSearchParams(window.location.hash.replace(/^#/, "")).get("token");
  if (fromHash) {
    sessionStorage.setItem("buyer_token", fromHash);
    window.history.replaceState(null, "", window.location.pathname + window.location.search);
    return fromHash;
  }
  return sessionStorage.getItem("buyer_token");
}

async function sendRescan(batchId: string, items: Item[], camera: Camera): Promise<RescanResult> {
  const token = buyerToken();
  const form = new FormData();
  form.append("items", JSON.stringify(items.map((i) => ({ frames: i.frames.length, excluded: i.excluded }))));
  form.append("camera", JSON.stringify(camera));
  items.forEach((item, n) => item.frames.forEach((f, k) => form.append("frames", f, `item${n + 1}-${k + 1}.jpg`)));
  const res = await fetch(`${API_BASE}/batches/${encodeURIComponent(batchId)}/rescan`, {
    method: "POST",
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    body: form,
  });
  if (!res.ok) {
    let code = "UNKNOWN";
    let message = `Request failed (${res.status})`;
    let details: unknown = undefined;
    try {
      const body = await res.json();
      code = body?.error?.code ?? code;
      message = body?.error?.message ?? message;
      details = body?.error?.details;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, code, message, details);
  }
  return (await res.json()) as RescanResult;
}

function pct(six: string): string {
  return `${(Number(six) * 100).toFixed(1)}%`; // display only: the stored values stay six-decimal strings
}

export function outcomeText(r: RescanResult): { title: string; body: string } {
  const counts = `${r.fail_count} of ${r.items_scanned} item(s) failed`;
  if (r.outcome === "consistent") {
    return {
      title: "Small-sample check: consistent with the signed report.",
      body: `${counts}; p = ${r.p_fail}, above ${r.alpha}. A small sample cannot show that the whole lot is free of defects.`,
    };
  }
  if (r.outcome === "inconsistent") {
    return {
      title: "Small-sample check: not consistent with the signed report.",
      body: `${counts}. A result like this would happen less than ${pct(r.alpha)} of the time if the shipped goods were as reported. Talk to the supplier; this is not proof on its own.`,
    };
  }
  const why: Record<Reason, string> = {
    too_few_items: `Scan at least ${MIN_ITEMS} undamaged items.`,
    model_mismatch: "The model on the supplier's server differs from the model in the bundle.",
    conditions_differ: "The capture conditions differ from the recorded ones: check the light and retake the photos.",
  };
  return { title: "Small-sample check: no conclusion.", body: why[r.reason ?? "too_few_items"] };
}

function ResultView({ r }: { r: RescanResult }) {
  const t = outcomeText(r);
  return (
    <section className={`card rescan-${r.outcome}`} aria-live="polite">
      <h2>{t.title}</h2>
      <p>{t.body}</p>
      {r.condition_warnings.length > 0 && (
        <ul className="warnings">{r.condition_warnings.map((w) => <li key={w}>{w}</li>)}</ul>
      )}
      <table>
        <tbody>
          <tr><th>Items counted</th><td>{r.items_scanned}</td></tr>
          <tr><th>Marked damaged (not counted)</th><td>{r.items_excluded}</td></tr>
          <tr><th>FAIL count (k)</th><td>{r.fail_count}</td></tr>
          <tr><th>Tail probability, FAIL count</th><td>{r.p_fail ?? "not computed"}</td></tr>
          <tr><th>Scores above the shipped 95th percentile (m)</th><td>{r.shifted_count ?? "not available"}</td></tr>
          <tr><th>Tail probability, score shift</th><td>{r.p_shift ?? "not computed"}</td></tr>
          <tr><th>Shipped 95th percentile (final-PASS scores)</th><td>{r.shipped_p95 ?? "not available"}</td></tr>
          <tr><th>alpha / p0</th><td>{r.alpha} / {r.p0}</td></tr>
          <tr><th>Model used / model in the bundle</th><td>{r.model_version} / {r.bundle_model_version}</td></tr>
        </tbody>
      </table>
      <p className="note">This is a {r.label} of a few items. It is not an inspection of the lot.</p>
    </section>
  );
}

export function Rescan({ batchId }: { batchId: string }) {
  const video = useRef<HTMLVideoElement>(null);
  const [camera, setCamera] = useState<"starting" | "on" | "blocked">("starting");
  const [items, setItems] = useState<Item[]>([]);
  const [current, setCurrent] = useState<Blob[]>([]);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<RescanResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let stream: MediaStream | null = null;
    if (!navigator.mediaDevices?.getUserMedia) {
      setCamera("blocked");
      return;
    }
    navigator.mediaDevices
      .getUserMedia({ video: { facingMode: "environment" }, audio: false })
      .then((s) => {
        stream = s;
        if (video.current) video.current.srcObject = s;
        setCamera("on");
      })
      .catch(() => setCamera("blocked"));
    return () => stream?.getTracks().forEach((t) => t.stop());
  }, []);

  function cameraInfo(): Camera {
    const v = video.current;
    const track = (v?.srcObject as MediaStream | null)?.getVideoTracks()[0];
    return { label: track?.label || "camera", width: v?.videoWidth || 1, height: v?.videoHeight || 1 };
  }

  async function takePhoto() {
    const v = video.current;
    if (!v || current.length >= MAX_FRAMES_PER_ITEM) return;
    const canvas = document.createElement("canvas");
    canvas.width = v.videoWidth;
    canvas.height = v.videoHeight;
    canvas.getContext("2d")?.drawImage(v, 0, 0);
    const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, "image/jpeg", 0.92));
    if (blob) setCurrent((c) => [...c, blob]);
  }

  function nextItem(excluded: boolean) {
    if (items.length >= MAX_ITEMS) return;
    if (!excluded && current.length === 0) return;
    setItems((list) => [...list, { frames: excluded ? [] : current, excluded }]);
    setCurrent([]);
  }

  async function submit() {
    setBusy(true);
    setError(null);
    try {
      setResult(await sendRescan(batchId, items, cameraInfo()));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const counted = items.filter((i) => !i.excluded).length;
  const damaged = items.length - counted;
  if (result) return <ResultView r={result} />;

  return (
    <section className="card">
      <h2>Re-scan received items</h2>
      <p>
        Scan {MIN_ITEMS} to {MAX_ITEMS} items from the delivery, one at a time, under good light. Mark an item damaged in
        transit instead of scanning it: it is not counted. The result is a small-sample check.
      </p>
      {camera === "blocked" && <p className="error">The camera is not available: allow camera access and reload.</p>}
      <video ref={video} autoPlay playsInline muted className="camera-box" />
      <p className="count" aria-live="polite">
        Items scanned: {counted} · marked damaged: {damaged} · photos of this item: {current.length}/{MAX_FRAMES_PER_ITEM}
      </p>
      <div className="actions">
        <button disabled={camera !== "on" || current.length >= MAX_FRAMES_PER_ITEM || items.length >= MAX_ITEMS} onClick={takePhoto}>
          Take photo
        </button>
        <button disabled={current.length === 0 || items.length >= MAX_ITEMS} onClick={() => nextItem(false)}>
          Next item
        </button>
        <button disabled={current.length > 0 || items.length >= MAX_ITEMS} onClick={() => nextItem(true)}>
          Mark damaged in transit
        </button>
        <button disabled={busy || counted < MIN_ITEMS || current.length > 0} onClick={submit}>
          {busy ? "Checking..." : "Get result"}
        </button>
      </div>
      {counted < MIN_ITEMS && <p className="note">Scan at least {MIN_ITEMS} undamaged items to get a result.</p>}
      {error && <p className="error">{error}</p>}
    </section>
  );
}

export default Rescan;
