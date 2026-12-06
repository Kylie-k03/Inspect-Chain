// Scan lookup: find scans by serial number or lot code, e.g. when a buyer reports a problem.
// Owner only; the server searches this unit only. Thumbnails are shown only when the stored photo
// still matches the signed record's hash. Owner: P3 (Task 10), C-062.
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api } from "../lib/api";
import type { LookupResult } from "../lib/types";
import { ErrorNote, Note, Status } from "../shared/ui";

export function Lookup() {
  const [by, setBy] = useState<"serial" | "lot">("serial");
  const [value, setValue] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<LookupResult | null>(null);

  async function search(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setResult(await api.lookupScans(by, value.trim()));
    } catch (err) {
      setError(err);
      setResult(null);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <h1>Lookup</h1>
      <form className="card" onSubmit={search} aria-label="Find scans">
        <fieldset className="row wrap">
          <legend>Search by</legend>
          <label className="inline" htmlFor="by-serial">
            <input id="by-serial" type="radio" name="by" checked={by === "serial"} onChange={() => setBy("serial")} /> Serial number
          </label>
          <label className="inline" htmlFor="by-lot">
            <input id="by-lot" type="radio" name="by" checked={by === "lot"} onChange={() => setBy("lot")} /> Lot code
          </label>
        </fieldset>
        <label htmlFor="lookup-value">{by === "serial" ? "Serial number" : "Lot code"}</label>
        <div className="row wrap">
          <input id="lookup-value" value={value} onChange={(e) => setValue(e.target.value)}
                 placeholder={by === "serial" ? "B-001-0007" : "LOT-2026-11-014"} />
          <button type="submit" className="primary" disabled={busy || !value.trim()}>{busy ? "Searching…" : "Search"}</button>
        </div>
        <ErrorNote error={error} />
      </form>
      {result && (
        <section className="card" aria-label="Lookup results">
          <h2>{result.results.length} scan(s) for “{result.query}”</h2>
          {result.truncated && <Note>Only the first {result.results.length} are shown: search by serial number to narrow it down.</Note>}
          {result.results.length === 0 ? <Note>No scan of this unit matches.</Note> : (
            <table className="table">
              <thead><tr><th>Photo</th><th>Serial</th><th>Batch</th><th>Lot</th><th>Final</th><th>AI</th><th>Score</th><th>Defect</th><th>Operator</th><th>Scanned</th><th /></tr></thead>
              <tbody>
                {result.results.map((h) => (
                  <tr key={`${h.batch_id}-${h.serial_id}`}>
                    <td>{h.thumbnail ? <img className="thumb" src={h.thumbnail} alt={`Inspection region of ${h.serial_id}`} /> : <span className="note">no photo</span>}</td>
                    <td className="mono">{h.serial_id}</td>
                    <td>{h.batch_id} <Status value={h.batch_status} /></td>
                    <td>{h.lot_id}</td>
                    <td><strong>{h.final_verdict.toUpperCase()}</strong></td>
                    <td>{h.ai_verdict.toUpperCase()}</td>
                    <td>{h.detector_score}</td>
                    <td>{h.defect_type ? `${h.defect_type} (${h.severity_pct}%)` : "–"}</td>
                    <td>{h.operator_id}</td>
                    <td>{h.timestamp.slice(0, 16).replace("T", " ")}</td>
                    <td><Link to={`/owner/batches/${h.batch_id}`}>Open batch</Link></td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      )}
    </>
  );
}
