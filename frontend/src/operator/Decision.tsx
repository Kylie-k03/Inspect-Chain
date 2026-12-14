// Verdict banner and the operator's decision on a FAIL or UNSURE item (P1 Tasks 6, 8a). Owner: P1.
import { useEffect, useRef, useState } from "react";
import { ApiError } from "../lib/api";
import { errorText } from "../shared/ui";
import { heatmapObjectUrl, newIdemKey, opApi, type DecisionBody, type DecisionResponse, type ScanResponse } from "./api";
import { serverMessage, type Key, type Lang } from "./i18n";

export const DEFECT_TYPES = ["stain", "tear", "scratch", "crease"];

/** The batch's pinned rule types first (R-9), then the common ones not already listed. */
export function defectTypesFor(ruleTypes: string[]): string[] {
  return [...ruleTypes, ...DEFECT_TYPES.filter((d) => !ruleTypes.includes(d))];
}
const REASONS: Key[] = ["reason_shadow", "reason_dust", "reason_print", "reason_real"];

type T = (k: Key) => string;

export function VerdictBanner({ scan, t, lang }: { scan: ScanResponse; t: T; lang: Lang }) {
  const label = { pass: t("verdict_pass"), fail: t("verdict_fail"), unsure: t("verdict_unsure"),
                  rejected_frame: t("verdict_rejected") }[scan.verdict];
  return (
    <div className={`verdict verdict-${scan.verdict}`} role="status" aria-live="assertive">
      <strong>{label}</strong>
      {scan.score && <span className="score">{t("score")} {scan.score}{scan.threshold ? ` / ${scan.threshold.pass}` : ""}</span>}
      {scan.serial_id && <span className="mono">{scan.serial_id}</span>}
      {scan.messages.length > 0 && (
        <ul className="plain">{scan.messages.map((m) => <li key={m}>{serverMessage(lang, m)}</li>)}</ul>
      )}
    </div>
  );
}

function Heatmap({ url }: { url: string | null }) {
  const [src, setSrc] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    let made: string | null = null;
    if (url) void heatmapObjectUrl(url).then((u) => { made = u; if (live) setSrc(u); });
    return () => { live = false; if (made) URL.revokeObjectURL(made); };
  }, [url]);
  return src ? <img className="heatmap" src={src} alt="Where the item differs from good samples" /> : null;
}

/** One idempotency key per distinct answer: a double tap or a retry of the same answer can
 *  never create a second record; a different answer after an error gets its own key. */
function useAnswerKeys(serial: string) {
  const keys = useRef(new Map<string, string>());
  useEffect(() => { keys.current = new Map(); }, [serial]);
  return (body: Omit<DecisionBody, "idem_key">): DecisionBody => {
    const id = JSON.stringify(body);
    if (!keys.current.has(id)) keys.current.set(id, newIdemKey());
    return { ...body, idem_key: keys.current.get(id)! };
  };
}

export function DecisionPanel({ scan, t, lang, onDone, stationMode = false, onSaving, onSaved, defectTypes = DEFECT_TYPES }: {
  scan: ScanResponse & { serial_id: string };
  t: T;
  lang: Lang;
  onDone: (r: DecisionResponse) => void;
  stationMode?: boolean;
  onSaving?: (busy: boolean) => void;
  onSaved?: () => void;
  defectTypes?: string[];
}) {
  const [choice, setChoice] = useState<"pass" | "fail" | null>(null);
  const [reason, setReason] = useState<Key | null>(null);
  const [overriding, setOverriding] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [done, setDone] = useState<DecisionResponse | null>(null);
  const withKey = useAnswerKeys(scan.serial_id);

  const send = async (body: Omit<DecisionBody, "idem_key">) => {
    setBusy(true);
    onSaving?.(true);
    setError(null);
    try {
      const result = await opApi.decide(scan.serial_id, withKey(body));
      if (stationMode) onDone(result);
      else { setDone(result); onSaved?.(); }
    } catch (e) {
      setError(e);
    } finally {
      setBusy(false);
      onSaving?.(false);
    }
  };
  const reasonText = reason ? t(reason) : null;

  if (done) {
    const action = done.rule_result?.action;
    return (
      <div className="card decision-panel">
        <VerdictBanner scan={scan} t={t} lang={lang} />
        <p className="saved" role="status">{t("saved")}</p>
        {action && <p>{t("ruleSays")}: <strong>{t(`rule_${action}` as Key)}</strong></p>}
        <button type="button" className="primary big" onClick={() => onDone(done)}>{t("nextItem")}</button>
      </div>
    );
  }

  const defectButtons = (extra: Omit<DecisionBody, "idem_key" | "defect_type">) => (
    <div className="row wrap defects">
      {defectTypes.map((d) => (
        <button key={d} type="button" className="secondary big" disabled={busy}
                onClick={() => void send({ ...extra, defect_type: d })}>
          {t(`defect_${d}` as Key) ?? d.replace(/_/g, " ")}
        </button>
      ))}
    </div>
  );
  const reasonPicker = (
    <fieldset className="reasons">
      <legend>{t("reason")}</legend>
      {REASONS.map((r) => (
        <label key={r} className="inline">
          <input type="radio" name={`reason-${scan.serial_id}`} checked={reason === r} onChange={() => setReason(r)} />
          {t(r)}
        </label>
      ))}
    </fieldset>
  );

  return (
    <div className="card decision-panel">
      <VerdictBanner scan={scan} t={t} lang={lang} />
      <Heatmap url={scan.heatmap_url} />
      {scan.next === "choose_defect_type" && !overriding && (
        <>
          <h2>{t("chooseDefect")}</h2>
          {defectButtons({})}
          <button type="button" className="link" onClick={() => setOverriding(true)}>{t("notADefect")}</button>
        </>
      )}
      {scan.next === "choose_defect_type" && overriding && (
        <>
          {reasonPicker}
          <button type="button" className="primary big" disabled={busy || !reasonText}
                  onClick={() => void send({ decision: "pass", reason: reasonText })}>{t("good")}</button>
        </>
      )}
      {scan.next === "decide_unsure" && (
        <>
          <h2>{t("unsureAsk")}</h2>
          <div className="row wrap">
            <button type="button" className={choice === "pass" ? "primary big" : "secondary big"} aria-pressed={choice === "pass"}
                    onClick={() => setChoice("pass")}>{t("good")}</button>
            <button type="button" className={choice === "fail" ? "danger big" : "secondary big"} aria-pressed={choice === "fail"}
                    onClick={() => setChoice("fail")}>{t("bad")}</button>
          </div>
          {choice && reasonPicker}
          {choice === "pass" && (
            <button type="button" className="primary big" disabled={busy || !reasonText}
                    onClick={() => void send({ decision: "pass", reason: reasonText })}>{t("save")}</button>
          )}
          {choice === "fail" && reasonText && (
            <>
              <h2>{t("chooseDefect")}</h2>
              {defectButtons({ decision: "fail", reason: reasonText })}
            </>
          )}
        </>
      )}
      {!stationMode && <button type="button" className="secondary" disabled>{t("nextItem")}</button>}
      {error ? (
        <p className="error" role="alert">
          {error instanceof ApiError && error.status === 0 ? t("tryAgain") + ": " : ""}{errorText(error)}
        </p>
      ) : null}
    </div>
  );
}
