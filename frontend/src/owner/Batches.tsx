// Batch list and "open a batch". Owner: P2.
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../lib/api";
import { percentToFraction } from "../lib/format";
import { ErrorNote, Note, Status, useAsync } from "../shared/ui";

function OpenBatch() {
  const navigate = useNavigate();
  const products = useAsync(api.products, []);
  const [form, setForm] = useState({ product: "", lot: "", size: "", maxRate: "5", minCov: "100" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const maxRate = percentToFraction(form.maxRate);
  const minCov = percentToFraction(form.minCov);
  const size = Number(form.size);
  const valid = form.product && form.lot.trim() && Number.isInteger(size) && size >= 1 && maxRate && minCov;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const b = await api.createBatch({ product_id: form.product, lot_id: form.lot.trim(), size,
        buyer_limits: { max_defect_rate: maxRate!, min_coverage: minCov! } });
      navigate(`/owner/batches/${b.batch_id}`);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="card" onSubmit={submit}>
      <h2>Open a batch</h2>
      <Note>The batch keeps the current rule set, model, thresholds and region for its whole life.</Note>
      <div className="grid2">
        <label htmlFor="b-product">Product</label>
        <select id="b-product" value={form.product} onChange={(e) => setForm({ ...form, product: e.target.value })}>
          <option value="">Choose…</option>
          {(products.data ?? []).map((p) => <option key={p.product_id} value={p.product_id}>{p.product_id} · {p.name}</option>)}
        </select>
        <label htmlFor="b-lot">Lot / consignment code</label>
        <input id="b-lot" value={form.lot} onChange={(e) => setForm({ ...form, lot: e.target.value })} />
        <label htmlFor="b-size">Items in the batch</label>
        <input id="b-size" inputMode="numeric" value={form.size} onChange={(e) => setForm({ ...form, size: e.target.value })} />
        <label htmlFor="b-rate">Buyer's maximum defect rate (%)</label>
        <input id="b-rate" inputMode="decimal" value={form.maxRate} onChange={(e) => setForm({ ...form, maxRate: e.target.value })}
               aria-invalid={!maxRate} />
        <label htmlFor="b-cov">Buyer's minimum coverage (%)</label>
        <input id="b-cov" inputMode="decimal" value={form.minCov} onChange={(e) => setForm({ ...form, minCov: e.target.value })}
               aria-invalid={!minCov} />
      </div>
      <button type="submit" className="primary" disabled={!valid || busy}>{busy ? "Opening…" : "Open batch"}</button>
      <ErrorNote error={error} />
    </form>
  );
}

export function Batches() {
  const batches = useAsync(api.batches, [], 10000);
  return (
    <>
      <h1>Batches</h1>
      {(batches.data?.length ?? 0) > 0 && (
      <table className="table card">
        <thead><tr><th>Batch</th><th>Lot</th><th>Product</th><th>Status</th><th>Scanned</th><th /></tr></thead>
        <tbody>
          {(batches.data ?? []).map((b) => (
            <tr key={b.batch_id}>
              <td><Link to={`/owner/batches/${b.batch_id}`}>{b.batch_id}</Link></td>
              <td>{b.lot_id}</td><td>{b.product_id}</td><td><Status value={b.status} /></td>
              <td>{b.record_count} / {b.size}</td><td>{b.seeded && <span className="chip chip-seeded">seeded demo</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      )}
      {batches.data?.length === 0 && <Note>No batches yet.</Note>}
      <ErrorNote error={batches.error} />
      <OpenBatch />
    </>
  );
}
