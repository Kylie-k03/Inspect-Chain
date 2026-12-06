// Quality-history screen. Owner: P3 (P3 Task 9).
//
// One product's signed batches over time, as a p-chart: defect rate per batch, a centre line per
// model version, the upper control limit as a step line (it moves with batch size), and dashed
// lines where the model or the rule set changed. Below it, the same rows as a table.
//
//   <History batchId="B-014" />    buyer of that batch: GET /batches/{id}/history (magic-link token)
//   <History productId="P01" />    owner: GET /products/{id}/history (P2's session)
//
// Every number shown comes from the API's six-decimal strings. The server decides which points
// are out of limits (exact fractions); this screen only draws them. Number() is used for pixel
// positions and axis ticks, never to decide anything. Seeded rows are drawn hollow and labelled
// SEEDED. Mounted at /buyer/history (buyer) and /owner/history/:productId (owner).

import { useState } from "react";
import { API_BASE, api, ApiError, request } from "../lib/api";
import { fractionToPercent } from "../lib/format";
import { ActionButton, ErrorNote, useAsync } from "../shared/ui";
import { buyerToken } from "./Rescan";

export interface Point {
  batch_id: string;
  signed_at: string;
  scanned: number;
  fail: number;
  p: string;
  ucl: string;
  lcl: string;
  signal: boolean;
  seeded: boolean;
  model_version: string;
  rule_set_version: string | null;
  segment: number;
}

export interface Segment {
  model_version: string;
  centre: string;
  provisional: boolean;
  baseline_batches: number;
  from_batch: string;
  to_batch: string;
}

export interface Annotation {
  after_batch_id: string;
  at_batch_id: string;
  kind: "model" | "rules";
  from_version: string | null;
  to_version: string | null;
}

export interface HistoryRow {
  batch_id: string;
  signed_at: string;
  scanned: number;
  pass: number;
  fail: number;
  unsure_resolved: number;
  defect_rate: string | null;
  defect_mix: Record<string, number>;
  model_version: string;
  rule_set_version: string | null;
  seeded: boolean;
}

export interface HistoryOut {
  product_id: string;
  label: string | null;
  seeded_rows: number;
  real_rows: number;
  baseline_n: number;
  sigmas: number;
  date_from: string | null;
  date_to: string | null;
  segments: Segment[];
  points: Point[];
  annotations: Annotation[];
  rows: HistoryRow[];
  defect_mix_total: Record<string, number>; // FAIL items by defect type over the rows shown
}

interface Props {
  batchId?: string;
  productId?: string;
}

async function buyerGet<T>(path: string, token: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, { headers: { Authorization: `Bearer ${token}` } });
  } catch {
    throw new ApiError(0, "NETWORK", "The server cannot be reached.");
  }
  if (!res.ok) {
    let code = `HTTP_${res.status}`;
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      code = body?.error?.code ?? code;
      message = body?.error?.message ?? message;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, code, message);
  }
  return (await res.json()) as T;
}

export function historyPath(props: Props, from: string, to: string): string | null {
  const q = new URLSearchParams();
  if (from) q.set("from", from);
  if (to) q.set("to", to);
  const qs = q.toString() ? `?${q.toString()}` : "";
  if (props.batchId) return `/batches/${encodeURIComponent(props.batchId)}/history${qs}`;
  if (props.productId) return `/products/${encodeURIComponent(props.productId)}/history${qs}`;
  return null;
}

async function loadHistory(props: Props, from: string, to: string): Promise<HistoryOut | null> {
  const path = historyPath(props, from, to);
  if (!path) return null;
  const token = props.batchId ? buyerToken() : null;
  return token ? buyerGet<HistoryOut>(path, token) : request<HistoryOut>(path);
}

export function annotationText(a: Annotation): string {
  return `${a.kind === "model" ? "Model" : "Rules"} ${a.from_version ?? "none"} to ${a.to_version ?? "none"}`;
}

function SeededBadge({ label }: { label: string | null }) {
  if (!label) return null;
  return (
    <span className="chip chip-seeded" title={label}>
      SEEDED
    </span>
  );
}

// ---- chart geometry (pixels only) ----------------------------------------------------------

const W = 760;
const H = 300;
const M = { left: 48, right: 16, top: 28, bottom: 40 };

function Chart({ data }: { data: HistoryOut }) {
  const pts = data.points;
  const n = pts.length;
  const plotW = W - M.left - M.right;
  const plotH = H - M.top - M.bottom;
  const step = plotW / Math.max(n, 1);
  const x = (i: number) => M.left + step * (i + 0.5);
  const top = Math.max(0.05, ...pts.map((p) => Number(p.p)), ...pts.map((p) => Number(p.ucl))) * 1.1;
  const y = (six: string | number) => M.top + plotH * (1 - Number(six) / top);
  const index = new Map(pts.map((p, i) => [p.batch_id, i]));

  const ticksY = [0, 0.25, 0.5, 0.75, 1].map((f) => f * top);
  const months: { i: number; label: string }[] = [];
  pts.forEach((p, i) => {
    const m = p.signed_at.slice(0, 7);
    if (i === 0 || m !== pts[i - 1].signed_at.slice(0, 7)) months.push({ i, label: m });
  });

  const uclPath = pts.map((p, i) => `${i === 0 ? "M" : "L"}${x(i) - step / 2},${y(p.ucl)} H${x(i) + step / 2}`).join(" ");
  const lclPath = pts.some((p) => p.lcl !== "0.000000")
    ? pts.map((p, i) => `${i === 0 ? "M" : "L"}${x(i) - step / 2},${y(p.lcl)} H${x(i) + step / 2}`).join(" ")
    : null;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-label={`Defect rate per batch for ${data.product_id}`}>
      <rect x={M.left} y={M.top} width={plotW} height={plotH} fill="none" stroke="currentColor" strokeOpacity={0.2} />
      {ticksY.map((t) => (
        <g key={t}>
          <line x1={M.left} x2={W - M.right} y1={y(t)} y2={y(t)} stroke="currentColor" strokeOpacity={0.08} />
          <text x={M.left - 6} y={y(t) + 4} fontSize={10} textAnchor="end">{(t * 100).toFixed(1)}%</text>
        </g>
      ))}
      <text x={12} y={M.top + plotH / 2} fontSize={11} transform={`rotate(-90 12 ${M.top + plotH / 2})`} textAnchor="middle">
        Defect rate (%)
      </text>
      {months.map((m) => (
        <g key={m.label}>
          <line x1={x(m.i) - step / 2} x2={x(m.i) - step / 2} y1={H - M.bottom} y2={H - M.bottom + 5} stroke="currentColor" />
          <text x={x(m.i) - step / 2 + 2} y={H - M.bottom + 16} fontSize={10}>{m.label}</text>
        </g>
      ))}
      <text x={M.left + plotW / 2} y={H - 6} fontSize={11} textAnchor="middle">Batches in signing order</text>

      {data.segments.map((s, k) => {
        const own = pts.map((p, i) => ({ p, i })).filter(({ p }) => p.segment === k);
        if (own.length === 0) return null;
        const x1 = x(own[0].i) - step / 2;
        const x2 = x(own[own.length - 1].i) + step / 2;
        return (
          <g key={`seg-${k}`}>
            <line x1={x1} x2={x2} y1={y(s.centre)} y2={y(s.centre)} stroke="var(--accent, #1f5fbf)" strokeWidth={1.5}>
              <title>{`Centre ${s.model_version}: ${fractionToPercent(s.centre)} (${s.centre})`}</title>
            </line>
            <text x={x1 + 4} y={M.top - 8} fontSize={10}>
              {s.model_version}: centre {fractionToPercent(s.centre)}
              {s.provisional ? " · Provisional limits" : ""}
            </text>
          </g>
        );
      })}

      <path d={uclPath} fill="none" stroke="var(--bad, #b3261e)" strokeWidth={1.2}>
        <title>Upper control limit (changes with batch size)</title>
      </path>
      {lclPath && <path d={lclPath} fill="none" stroke="var(--bad, #b3261e)" strokeOpacity={0.5} strokeWidth={1} />}

      {data.annotations.map((a) => {
        const i = index.get(a.at_batch_id);
        if (i === undefined) return null;
        const ax = x(i) - step / 2;
        return (
          <g key={`${a.kind}-${a.at_batch_id}`}>
            <line x1={ax} x2={ax} y1={M.top} y2={H - M.bottom} stroke="currentColor" strokeDasharray="4 3" strokeOpacity={0.6} />
            <text x={ax + 3} y={M.top + 12 + (a.kind === "rules" ? 12 : 0)} fontSize={10}>{annotationText(a)}</text>
          </g>
        );
      })}

      {pts.map((p, i) => {
        const colour = p.signal ? "var(--bad, #b3261e)" : "currentColor";
        return (
          <circle key={p.batch_id} cx={x(i)} cy={y(p.p)} r={p.signal ? 4.5 : 3.5}
            fill={p.seeded ? "var(--card, #fff)" : colour} stroke={colour} strokeWidth={1.5}>
            <title>
              {`${p.batch_id}${p.seeded ? " (SEEDED)" : ""}: ${p.fail} of ${p.scanned} failed, ${fractionToPercent(p.p)} ` +
                `(${p.p}); upper limit ${fractionToPercent(p.ucl)} (${p.ucl})${p.signal ? "; out of limits" : ""}`}
            </title>
          </circle>
        );
      })}
    </svg>
  );
}

function Legend() {
  return (
    <p className="note">
      Filled dot: real batch. Hollow dot: SEEDED batch. Red: above the upper control limit. Blue line: centre for that
      model version. Red step line: upper control limit. Dashed line: model or rule-set change.
    </p>
  );
}

/** FAIL items by defect type over the rows shown (the server's sum), as horizontal bars. */
function DefectMix({ data }: { data: HistoryOut }) {
  const items = Object.entries(data.defect_mix_total ?? {}).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  if (items.length === 0) return <p className="note">No FAIL items in these batches.</p>;
  const top = Math.max(...items.map(([, n]) => n));
  const rowH = 24;
  const labelW = 110;
  const barW = 420;
  return (
    <svg viewBox={`0 0 ${labelW + barW + 60} ${items.length * rowH + 8}`} width="100%" style={{ maxWidth: 620 }}
         role="img" aria-label="FAIL items by defect type">
      {items.map(([t, n], i) => {
        const w = Math.max(2, (barW * n) / top);
        const y = 4 + i * rowH;
        return (
          <g key={t}>
            <text x={labelW - 8} y={y + 15} fontSize={12} textAnchor="end">{t}</text>
            <rect x={labelW} y={y + 4} width={w} height={rowH - 10} fill="var(--bad, #b3261e)" fillOpacity={0.8} />
            <text x={labelW + w + 6} y={y + 15} fontSize={12}>{n}</text>
          </g>
        );
      })}
    </svg>
  );
}

function csvName(props: Props): string {
  return `history-${props.productId ?? props.batchId ?? "product"}.csv`;
}

function mixText(mix: Record<string, number>): string {
  const parts = Object.entries(mix).filter(([, c]) => c > 0).map(([t, c]) => `${t} ${c}`);
  return parts.length ? parts.join(", ") : "–";
}

function Table({ data }: { data: HistoryOut }) {
  const signal = new Map(data.points.map((p) => [p.batch_id, p.signal]));
  return (
    <section className="card">
      <h3>
        Batches <SeededBadge label={data.label} />
      </h3>
      <p className="count">
        {data.seeded_rows} seeded row(s), {data.real_rows} real row(s).
      </p>
      <table className="table">
        <thead>
          <tr>
            <th>Batch</th><th>Signed</th><th>Model</th><th>Rules</th><th>Scanned</th><th>Pass</th><th>Fail</th>
            <th>Unsure resolved</th><th>Defect rate</th><th>Defect mix</th><th>Limits</th><th>Data</th>
          </tr>
        </thead>
        <tbody>
          {data.rows.map((r) => (
            <tr key={r.batch_id}>
              <td>{r.batch_id}</td>
              <td>{r.signed_at.slice(0, 10)}</td>
              <td>{r.model_version}</td>
              <td>{r.rule_set_version ?? "–"}</td>
              <td>{r.scanned}</td>
              <td>{r.pass}</td>
              <td>{r.fail}</td>
              <td>{r.unsure_resolved}</td>
              <td title={r.defect_rate ?? ""}>{fractionToPercent(r.defect_rate)}</td>
              <td>{mixText(r.defect_mix)}</td>
              <td className={signal.get(r.batch_id) ? "error" : undefined}>
                {r.scanned === 0 ? "not charted" : signal.get(r.batch_id) ? "out of limits" : "inside"}
              </td>
              <td>{r.seeded ? <span className="seeded">SEEDED</span> : "real"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function History(props: Props) {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [applied, setApplied] = useState({ from: "", to: "" });
  const { data, error, loading } = useAsync(
    () => loadHistory(props, applied.from, applied.to),
    [props.batchId, props.productId, applied.from, applied.to],
  );

  const filter = (
    <form className="actions" onSubmit={(e) => { e.preventDefault(); setApplied({ from, to }); }}>
      <label>From <input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></label>{" "}
      <label>To <input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>{" "}
      <button type="submit">Show</button>{" "}
      {(applied.from || applied.to) && (
        <button type="button" onClick={() => { setFrom(""); setTo(""); setApplied({ from: "", to: "" }); }}>All dates</button>
      )}
    </form>
  );

  if (!props.batchId && !props.productId) {
    return <section className="card"><p className="note">Choose a product or a batch to see its quality history.</p></section>;
  }
  if (error) {
    return (
      <section className="card">
        <h2>Quality history</h2>
        {filter}
        <p className="error">The quality history could not be loaded.</p>
        <ErrorNote error={error} />
      </section>
    );
  }
  if (loading && !data) {
    return <section className="card"><p className="note">Loading the quality history…</p></section>;
  }
  if (!data || data.rows.length === 0) {
    return (
      <section className="card">
        <h2>Quality history</h2>
        {filter}
        <p className="note">
          No signed batches in this history{applied.from || applied.to ? " for these dates" : " yet"}. A batch appears
          here once it is signed and added to the history.
        </p>
      </section>
    );
  }

  return (
    <>
      <section className="card">
        <h2>
          Quality history: {data.product_id} <SeededBadge label={data.label} />
        </h2>
        {data.label && <p className="seeded">{data.label}: hollow dots and rows marked SEEDED are demo data.</p>}
        <p className="count">
          {data.seeded_rows} seeded row(s), {data.real_rows} real row(s). p-chart, {data.sigmas} sigma; each model
          version gets its own centre from its first {data.baseline_n} batches.
        </p>
        {data.segments.some((s) => s.provisional) && (
          <p className="note">
            Provisional limits: {data.segments.filter((s) => s.provisional).map((s) => s.model_version).join(", ")} has
            fewer than {data.baseline_n} batches, so its limits will move as batches are added.
          </p>
        )}
        {filter}
        {data.points.length > 0 ? <Chart data={data} /> : <p className="note">No batch in this range has scanned items to chart.</p>}
        <Legend />
        <ActionButton kind="secondary" onAction={() => {
          const path = historyPath(props, applied.from, applied.to)!.replace("/history", "/history.csv");
          return api.downloadHistoryCsv(path, csvName(props), props.batchId ? "buyer" : "staff");
        }}>Download CSV</ActionButton>
      </section>
      <section className="card">
        <h3>FAIL items by defect type <SeededBadge label={data.label} /></h3>
        <DefectMix data={data} />
      </section>
      <Table data={data} />
    </>
  );
}

export default History;
