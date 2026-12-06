// Buyer rules: versions, per-rule confirmation, activation, limit samples. Owner: P2.
import { useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../lib/api";
import { DEFECT_TYPE, shortHash, toSixDecimals } from "../lib/format";
import type { RuleAction, RuleDraft, RuleIn, RuleSet } from "../lib/types";
import { ActionButton, ErrorNote, Note, Status, useAsync } from "../shared/ui";
import { ProductPicker } from "./Setup";

interface Row { defect_type: string; action: RuleAction; area: string; count: string; source: RuleIn["source"] }

const fromRule = (r: RuleIn): Row => ({
  defect_type: r.defect_type, action: r.action, area: r.max_area_pct ?? "", count: r.max_count?.toString() ?? "", source: r.source,
});

/** Validate the editable rows; returns the API rules or a list of problems. */
export function rowsToRules(rows: Row[]): { rules: RuleIn[]; problems: string[] } {
  const problems: string[] = [];
  const seen = new Set<string>();
  const rules = rows.map((r, i) => {
    const n = i + 1;
    if (!DEFECT_TYPE.test(r.defect_type)) problems.push(`Rule ${n}: defect type must be lower-case letters, digits or _ (e.g. stain).`);
    if (seen.has(r.defect_type)) problems.push(`Rule ${n}: ${r.defect_type} appears twice.`);
    seen.add(r.defect_type);
    const area = r.area.trim() ? toSixDecimals(r.area) : null;
    if (r.area.trim() && area === null) problems.push(`Rule ${n}: area limit must be a number like 2 or 2.5 (percent of the region).`);
    const count = r.count.trim() ? Number(r.count) : null;
    if (count !== null && !(Number.isInteger(count) && count >= 1)) problems.push(`Rule ${n}: count limit must be a whole number of at least 1.`);
    return { defect_type: r.defect_type, action: r.action, max_area_pct: area, max_count: count, source: r.source };
  });
  if (!rows.length) problems.push("Add at least one rule.");
  return { rules, problems };
}

const SOURCE_LABEL = { lyzr: "the rule drafting agent", cached: "a recorded agent reply (demo mode)", template: "the built-in text reader" };

/** Paste the buyer's text, get a checked draft, then copy the ready rules into the editor. Saves nothing. */
export function DraftFromText({ productId, onUse }: { productId: string; onUse: (rules: RuleIn[], text: string) => void }) {
  const [text, setText] = useState("");
  const [draft, setDraft] = useState<RuleDraft | null>(null);
  const [draftedText, setDraftedText] = useState("");
  const mustEnter = draft?.rules.filter((r) => r.status === "owner_must_enter") ?? [];
  return (
    <section className="card" aria-label="Draft rules from the buyer's text">
      <h2>Draft from the buyer's text</h2>
      <Note>Paste the buyer's quality specification. You get a draft to check: nothing is saved until you save a new
        version below and confirm each rule.</Note>
      <label htmlFor="draft-text">Buyer specification</label>
      <textarea id="draft-text" rows={4} maxLength={8000} value={text} onChange={(e) => setText(e.target.value)} />
      <ActionButton disabled={text.trim().length < 3} busyText="Drafting…" onAction={async () => {
        setDraft(await api.ruleDraft(productId, text));
        setDraftedText(text);
      }}>Draft rules</ActionButton>
      {draft && (
        <>
          <p className="note">Drafted by {SOURCE_LABEL[draft.source]}. Every number was checked against the sentence it came from.</p>
          {draft.rules.length > 0 && (
            <table className="table">
              <thead><tr><th>Defect type</th><th>Action</th><th>Max area</th><th>Max count</th><th>From the text</th><th>Status</th></tr></thead>
              <tbody>
                {draft.rules.map((r, i) => (
                  <tr key={`${r.defect_type}-${i}`}>
                    <td>{r.defect_type}</td><td>{r.action ?? "–"}</td>
                    <td>{r.max_area_pct ? `${r.max_area_pct}%` : "–"}</td><td>{r.max_count ?? "–"}</td>
                    <td>{r.quote ? `“${r.quote}”` : "–"}</td>
                    <td>{r.status === "ready" ? "✓ ready" : (
                      <span className="error">You must enter this rule:<ul>{r.problems.map((p) => <li key={p}>{p}</li>)}</ul></span>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {draft.notes.length > 0 && <ul className="note">{draft.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
          <div className="row wrap actions">
            <button type="button" className="primary" disabled={draft.ready_rules.length === 0}
                    onClick={() => onUse(draft.ready_rules, draftedText)}>
              Use the {draft.ready_rules.length} ready rule(s)
            </button>
          </div>
          {mustEnter.length > 0 && (
            <p className="warning">{mustEnter.length} rule(s) need you: add them in the table below yourself, with the
              values the buyer wrote.</p>
          )}
        </>
      )}
    </section>
  );
}

function NewVersion({ productId, base, onCreated }: { productId: string; base: RuleSet | null; onCreated: (r: RuleSet) => void }) {
  const [rows, setRows] = useState<Row[]>(base?.rules.map(fromRule) ?? [{ defect_type: "", action: "reject", area: "", count: "", source: "buyer" }]);
  const [provenance, setProvenance] = useState<"buyer" | "unit">(base?.provenance ?? "buyer");
  const [source, setSource] = useState("");
  const { rules, problems } = useMemo(() => rowsToRules(rows), [rows]);
  const set = (i: number, patch: Partial<Row>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));

  return (
    <>
    <DraftFromText productId={productId} onUse={(drafted, text) => {
      setRows(drafted.map((r) => fromRule({ ...r, max_area_pct: r.max_area_pct ? String(Number(r.max_area_pct)) : null })));
      setProvenance("buyer");
      setSource(text); // the same text: the saved version records the hash of what the rules came from
    }} />
    <section className="card">
      <h2>New version</h2>
      <Note>A rule set is never edited: saving creates a new version with a new hash, which every report shows. Each rule must then be confirmed.</Note>
      <table className="table">
        <thead><tr><th>Defect type</th><th>Action</th><th>Max area (% of region)</th><th>Max count</th><th>Source</th><th /></tr></thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              <td><input aria-label={`Defect type ${i + 1}`} value={r.defect_type} onChange={(e) => set(i, { defect_type: e.target.value.trim().toLowerCase() })} /></td>
              <td>
                <select aria-label={`Action ${i + 1}`} value={r.action} onChange={(e) => set(i, { action: e.target.value as RuleAction })}>
                  <option value="reject">reject</option><option value="flag">flag</option><option value="accept">accept</option>
                </select>
              </td>
              <td><input aria-label={`Max area ${i + 1}`} value={r.area} placeholder="no limit" onChange={(e) => set(i, { area: e.target.value })} /></td>
              <td><input aria-label={`Max count ${i + 1}`} value={r.count} placeholder="no limit" onChange={(e) => set(i, { count: e.target.value })} /></td>
              <td>
                <select aria-label={`Source ${i + 1}`} value={r.source} onChange={(e) => set(i, { source: e.target.value as Row["source"] })}>
                  <option value="buyer">buyer</option><option value="owner_confirmed">owner confirmed</option>
                </select>
              </td>
              <td><button type="button" className="secondary small" onClick={() => setRows(rows.filter((_, j) => j !== i))}>Remove</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" className="secondary small" onClick={() => setRows([...rows, { defect_type: "", action: "reject", area: "", count: "", source: "buyer" }])}>Add rule</button>
      <Note>A rule with no limits always applies its action (e.g. "tear: always reject").</Note>
      <label htmlFor="prov">Rules come from</label>
      <select id="prov" value={provenance} onChange={(e) => setProvenance(e.target.value as "buyer" | "unit")}>
        <option value="buyer">the buyer</option><option value="unit">our unit</option>
      </select>
      <label htmlFor="source">Buyer specification text (its hash is recorded)</label>
      <textarea id="source" rows={3} value={source} onChange={(e) => setSource(e.target.value)} />
      {problems.length > 0 && <ul className="error">{problems.map((p) => <li key={p}>{p}</li>)}</ul>}
      <ActionButton disabled={problems.length > 0 || !source.trim()}
                    onAction={async () => onCreated(await api.createRuleSet(productId, { provenance, source_text: source, rules }))}>
        Save as new version
      </ActionButton>
    </section>
    </>
  );
}

function VersionDetail({ rs, onChange }: { rs: RuleSet; onChange: () => Promise<void> }) {
  return (
    <section className="card">
      <h2>Version {rs.version} <Status value={rs.status} /></h2>
      <p className="mono">rule-set hash {shortHash(rs.sha256, 16)} · spec hash {shortHash(rs.source_sha256, 16)} · from {rs.provenance}</p>
      <table className="table">
        <thead><tr><th>Rule</th><th>Action</th><th>Max area</th><th>Max count</th><th>Source</th><th>Confirmed</th></tr></thead>
        <tbody>
          {rs.rules.map((r) => (
            <tr key={r.rule_id}>
              <td>{r.defect_type}</td><td>{r.action}</td><td>{r.max_area_pct ? `${r.max_area_pct}%` : "–"}</td>
              <td>{r.max_count ?? "–"}</td><td>{r.source}</td>
              <td>{r.confirmed ? "✓ confirmed" : rs.status === "draft"
                ? <ActionButton kind="secondary" onAction={async () => { await api.confirmRule(rs.rule_set_id, r.defect_type); await onChange(); }}>Confirm</ActionButton>
                : "–"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {rs.status === "draft" && (
        <ActionButton disabled={!rs.all_confirmed} onAction={async () => { await api.activateRuleSet(rs.rule_set_id); await onChange(); }}>
          Activate (new batches use it; running batches keep theirs)
        </ActionButton>
      )}
    </section>
  );
}

function LimitSamples({ productId }: { productId: string }) {
  const samples = useAsync(() => api.limitSamples(productId), [productId]);
  const [defect, setDefect] = useState("");
  const [kind, setKind] = useState<"worst_acceptable" | "least_unacceptable">("worst_acceptable");
  const [file, setFile] = useState<File | null>(null);
  return (
    <section className="card">
      <h2>Limit samples</h2>
      <Note>For each defect type: the worst item the buyer still accepts and the least bad item they reject. The photo is scored by the detector.</Note>
      <table className="table">
        <thead><tr><th>Type</th><th>Kind</th><th>Area</th><th>Score</th><th>Matches rule</th><th>Model</th></tr></thead>
        <tbody>
          {(samples.data ?? []).map((s) => (
            <tr key={s.limit_id}>
              <td>{s.defect_type}</td><td>{s.kind.replace("_", " ")}</td><td>{s.area_pct}%</td><td>{s.score}</td>
              <td>{s.agrees_with_rule === null ? "–" : s.agrees_with_rule ? "✓ yes" : "✗ contradicts the rule"}</td>
              <td>{s.model_version}{s.stale ? " (stale: rescore)" : ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="row wrap">
        <input aria-label="Limit sample defect type" placeholder="defect type" value={defect} onChange={(e) => setDefect(e.target.value.trim().toLowerCase())} />
        <select aria-label="Limit sample kind" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
          <option value="worst_acceptable">worst acceptable</option><option value="least_unacceptable">least unacceptable</option>
        </select>
        <input type="file" accept="image/*" aria-label="Limit sample photo" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        <ActionButton disabled={!file || !DEFECT_TYPE.test(defect)} onAction={async () => {
          const form = new FormData();
          form.append("defect_type", defect);
          form.append("kind", kind);
          form.append("image", file!);
          await api.uploadLimitSample(productId, form);
          await samples.reload();
        }}>Upload and score</ActionButton>
      </div>
      <ErrorNote error={samples.error} />
    </section>
  );
}

export function Rules() {
  const [params, setParams] = useSearchParams();
  const productId = params.get("product") ?? "";
  const versions = useAsync(() => (productId ? api.ruleSets(productId) : Promise.resolve([])), [productId]);
  const [selected, setSelected] = useState<string>("");
  const list = versions.data ?? [];
  const current = list.find((v) => v.rule_set_id === selected) ?? list.find((v) => v.status === "draft") ?? list.find((v) => v.status === "active") ?? null;
  const base = list.find((v) => v.status === "active") ?? list[list.length - 1] ?? null;

  return (
    <>
      <h1>Buyer rules</h1>
      <section className="card"><ProductPicker value={productId} onChange={(id) => setParams(id ? { product: id } : {})} /></section>
      {productId && (
        <>
          <section className="card">
            <h2>Versions</h2>
            {list.length === 0 && <Note>No rule set yet. Create the first version below.</Note>}
            <ul className="plain">
              {list.map((v) => (
                <li key={v.rule_set_id}>
                  <button type="button" className={`link${current?.rule_set_id === v.rule_set_id ? " active" : ""}`} onClick={() => setSelected(v.rule_set_id)}>
                    {v.version}
                  </button>{" "}<Status value={v.status} /> {v.rules.length} rule(s) · hash {shortHash(v.sha256)}
                </li>
              ))}
            </ul>
            <ErrorNote error={versions.error} />
          </section>
          {current && <VersionDetail rs={current} onChange={versions.reload} />}
          <NewVersion key={`${productId}-${base?.rule_set_id ?? "none"}`} productId={productId} base={base}
                      onCreated={async (r) => { await versions.reload(); setSelected(r.rule_set_id); }} />
          <LimitSamples productId={productId} />
        </>
      )}
    </>
  );
}
