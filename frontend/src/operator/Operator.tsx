// Operator scan screen (P1 Task 6). Owner: P1.
//
// Live camera -> checks every 150 ms with the product's own gate limits -> when every check has
// held for STEADY_MS, two full-resolution frames are captured automatically (busy lock: one item
// at a time) -> POST /scans -> verdict. FAIL / UNSURE wait for the operator's decision; scanning
// resumes when the operator selects Next item.
// Second-opinion mode asks for the operator's own call before the capture.
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, Navigate, Route, Routes, useParams } from "react-router-dom";
import { getSession } from "../lib/session";
import type { Batch } from "../lib/types";
import { DemoBanner, useFactory, useSignOut } from "../shared/Layout";
import { errorText, useAsync } from "../shared/ui";
import { newIdemKey, opApi, type PendingScan, type ScanResponse } from "./api";
import { analyse, CHECK_ORDER, frameDiff, StationVisit, STATION_PRESENT_DIFF, Steadiness, type Analysis, type CaptureSettings, type Pixels } from "./checks";
import { DecisionPanel, defectTypesFor, VerdictBanner } from "./Decision";
import { LANGS, serverKey, useLang, type Key, type Lang } from "./i18n";
import { useVoice } from "./voice";
import "./operator.css";

const CHECK_MS = 150;
const STEADY_MS = 600;
const ANALYSIS_WIDTH = 320;
const FRAMES = 2;
const FRAME_GAP_MS = 120;

type T = (k: Key) => string;

export function OperatorApp() {
  const session = getSession();
  const { lang, setLang, t } = useLang();
  const voice = useVoice(lang);
  const signOut = useSignOut();
  const factory = useFactory();
  if (!session) return <Navigate to="/login" replace />;
  if (session.role !== "operator") {
    return <main className="page"><p className="error">This screen is for operators (PIN login).</p></main>;
  }
  return (
    <div lang={lang}>
      <DemoBanner />
      <header className="topbar">
        <strong>Inspect Chain · {t("title")}</strong>
        <span className="row" role="group" aria-label={t("language")}>
          {LANGS.map((l) => (
            <button key={l.id} type="button" className={l.id === lang ? "primary small" : "secondary small"}
                    aria-pressed={l.id === lang} onClick={() => setLang(l.id)}>{l.label}</button>
          ))}
        </span>
        {voice.available && (
          <button type="button" className={voice.on ? "primary small" : "secondary small"} aria-pressed={voice.on}
                  onClick={voice.toggle}>{t("voice")}: {voice.on ? "on" : "off"}</button>
        )}
        <span className="who">
          {session.name} · {factory ? `${factory.factory_name} (${factory.factory_id})` : session.unit_id}
          <button type="button" className="secondary small" onClick={() => void signOut()}>
            {t("logout")}
          </button>
        </span>
      </header>
      <main className="page operator">
        <Routes>
          <Route index element={<BatchPicker t={t} />} />
          <Route path=":batchId" element={<ScanPage t={t} lang={lang} say={voice.say} />} />
        </Routes>
      </main>
    </div>
  );
}

export function BatchPicker({ t }: { t: T }) {
  const batches = useAsync(() => opApi.openBatches(), []);
  if (batches.error) return <p className="error">{errorText(batches.error)}</p>;
  if (!batches.data) return <p className="note">…</p>;
  const open = batches.data.filter((b) => b.allowed_actions.includes("scan"));
  return (
    <section>
      <h1>{t("chooseBatch")}</h1>
      {open.length === 0 ? <p className="note">{t("noBatches")}</p> : (
        <ul className="plain batch-list">
          {open.map((b) => (
            <li key={b.batch_id}>
              <Link className="button primary big" to={`/operator/${encodeURIComponent(b.batch_id)}`}>
                {b.batch_id} · {t("lot")} {b.lot_id} · {b.record_count}/{b.size} {t("scanned")}
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function ScanPage({ t, lang, say }: { t: T; lang: Lang; say?: (key: Key | null) => void }) {
  const { batchId = "" } = useParams();
  const batch = useAsync(() => opApi.batch(batchId), [batchId]);
  const [settings, setSettings] = useState<CaptureSettings | null>(null);
  const [settingsError, setSettingsError] = useState<unknown>(null);
  const pending = useAsync(() => opApi.pending(batchId), [batchId]);
  const [ruleTypes, setRuleTypes] = useState<string[]>([]);

  useEffect(() => {
    if (!batch.data) return;
    const b = batch.data;
    opApi.settings(b.product_id).then(setSettings, setSettingsError);
    opApi.ruleSets(b.product_id).then(
      (sets) => setRuleTypes(sets.find((s) => s.version === b.rule_set_version)?.rules.map((r) => r.defect_type) ?? []),
      () => setRuleTypes([]), // the common types are still offered
    );
  }, [batch.data]);

  if (batch.error) return <p className="error">{errorText(batch.error)}</p>;
  if (!batch.data || pending.loading) return <p className="note">…</p>;
  const b = batch.data;
  const header = (
    <div className="row wrap batch-head">
      <h1>{b.batch_id}</h1>
      <span>{t("lot")} {b.lot_id}</span>
      <span>{b.record_count}/{b.size} {t("scanned")}</span>
      <Link to="/operator">{t("changeBatch")}</Link>
    </div>
  );
  if (!b.allowed_actions.includes("scan")) return <>{header}<p className="warning">{t("batchClosed")}</p></>;
  if (settingsError) return <>{header}<p className="error">{errorText(settingsError)}</p></>;
  if (!settings) return <>{header}<p className="note">…</p></>;
  return (
    <>
      {header}
      <Scanner batch={b} settings={settings} t={t} lang={lang} initialPending={pending.data ?? []} say={say}
               defectTypes={defectTypesFor(ruleTypes)} onRecorded={() => void batch.reload()} />
    </>
  );
}

function grab(video: HTMLVideoElement, canvas: HTMLCanvasElement, width: number): Pixels | null {
  if (!video.videoWidth) return null;
  const h = Math.round((video.videoHeight / video.videoWidth) * width);
  canvas.width = width;
  canvas.height = h;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return null;
  ctx.drawImage(video, 0, 0, width, h);
  return ctx.getImageData(0, 0, width, h);
}

function fullFrame(video: HTMLVideoElement): Promise<Blob | null> {
  const c = document.createElement("canvas");
  c.width = video.videoWidth;
  c.height = video.videoHeight;
  c.getContext("2d")?.drawImage(video, 0, 0);
  return new Promise((resolve) => c.toBlob(resolve, "image/jpeg", 0.95));
}

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));

type Phase = "live" | "sending" | "wait_new_item" | "camera_error";

const VERDICT_KEY: Record<string, Key> = { pass: "verdict_pass", fail: "verdict_fail", unsure: "verdict_unsure" };

/** What to say for a scan result: the verdict, or for a rejected photo the first gate message. */
export function spokenKey(r: ScanResponse): Key | null {
  if (r.verdict === "rejected_frame") return serverKey(r.messages?.[0]) ?? "verdict_rejected";
  return VERDICT_KEY[r.verdict] ?? null;
}

export function Scanner({ batch, settings, t, lang, initialPending, onRecorded, defectTypes, say }: {
  batch: Batch;
  settings: CaptureSettings;
  t: T;
  lang: Lang;
  initialPending: PendingScan[];
  onRecorded: () => void;
  defectTypes?: string[];
  say?: (key: Key | null) => void;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [camera, setCamera] = useState<"starting" | "on" | "blocked">("starting");
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [phase, setPhase] = useState<Phase>(initialPending.length ? "wait_new_item" : "live");
  const [last, setLast] = useState<ScanResponse | null>(null);
  const [queue, setQueue] = useState<(ScanResponse & { serial_id: string })[]>(
    initialPending.filter((p): p is PendingScan & { serial_id: string } => !!p.serial_id));
  const [secondOpinion, setSecondOpinion] = useState(false);
  const [guess, setGuess] = useState<"pass" | "fail" | null>(null);
  const [sendError, setSendError] = useState<unknown>(null);
  const retryForm = useRef<FormData | null>(null);
  const posting = useRef(false);
  const [stationMode, setStationMode] = useState(false);
  const visit = useRef<StationVisit | null>(null);
  const [difference, setDifference] = useState<number | null>(null);
  const [missed, setMissed] = useState(0);
  const [selectedSerial, setSelectedSerial] = useState<string | null>(null);
  const [savingDecision, setSavingDecision] = useState(false);
  const [awaitingNext, setAwaitingNext] = useState(false);

  const metrics = useRef<Analysis["metrics"]>({});
  const prev = useRef<Pixels | null>(null);
  const latched = useRef(initialPending.length > 0);
  const steady = useRef(new Steadiness(STEADY_MS));
  const state = useRef({ phase, queue: queue.length, secondOpinion, guess });
  state.current = { phase, queue: queue.length, secondOpinion, guess };

  // camera
  useEffect(() => {
    let stream: MediaStream | null = null;
    let cancelled = false;
    if (!navigator.mediaDevices?.getUserMedia) {
      setCamera("blocked");
      return;
    }
    navigator.mediaDevices.getUserMedia({
      video: { facingMode: { ideal: "environment" }, width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false,
    }).then((s) => {
      if (cancelled) { s.getTracks().forEach((tr) => tr.stop()); return; }
      stream = s;
      if (videoRef.current) {
        videoRef.current.srcObject = s;
        void videoRef.current.play().catch(() => undefined);
      }
      setCamera("on");
    }, () => setCamera("blocked"));
    return () => { cancelled = true; stream?.getTracks().forEach((tr) => tr.stop()); };
  }, []);

  const post = useCallback(async (form: FormData) => {
    if (posting.current) return;
    posting.current = true;
    setPhase("sending");
    setSendError(null);
    try {
      const r = await opApi.scan(form);
      retryForm.current = null;
      setLast(r);
      setGuess(null);
      say?.(spokenKey(r));
      if (r.serial_id && r.verdict !== "pass" && r.verdict !== "rejected_frame") {
        setQueue((q) => [...q, r as ScanResponse & { serial_id: string }]);
      }
      if (r.verdict === "pass") onRecorded();
      if (stationMode) {
        latched.current = false; // release transport; the visit still owns the physical shutter
        setPhase("live");
      } else setPhase("wait_new_item");
    } catch (e) {
      retryForm.current = form; // same idem_key on retry: never a second record
      setSendError(e);
      setPhase("live");
    } finally {
      posting.current = false;
    }
  }, [onRecorded, say, stationMode]);

  // C-068: a photo FILE goes to the same POST /scans (same gate, crop, model, thresholds);
  // the server marks its record "source=file". Shown only when the server allows it.
  const upload = useCallback(async (file: File | undefined) => {
    if (!file || latched.current || (!stationMode && state.current.queue > 0)) return;
    latched.current = true;
    setPhase("sending");
    let width = 1, height = 1;
    try {
      const bmp = await createImageBitmap(file);
      width = bmp.width;
      height = bmp.height;
      bmp.close();
    } catch { /* the server's gate decides whether the file is readable */ }
    const form = new FormData();
    form.append("frames", file, file.name || "upload.jpg");
    form.append("batch_id", batch.batch_id);
    form.append("client_checks", JSON.stringify({}));
    form.append("camera", JSON.stringify({ label: `upload ${(file.name || "photo").slice(0, 60)}`, width, height }));
    form.append("idem_key", newIdemKey());
    form.append("capture_source", "file_upload");
    if (state.current.secondOpinion && state.current.guess) form.append("operator_guess", state.current.guess);
    await post(form);
  }, [batch.batch_id, post, stationMode]);

  const capture = useCallback(async () => {
    const video = videoRef.current;
    if (!video || latched.current || (!stationMode && state.current.queue > 0)) return;
    latched.current = true;
    const capturingVisit = visit.current;
    setPhase("sending");
    const blobs: Blob[] = [];
    try {
      for (let i = 0; i < FRAMES; i++) {
        const b = await fullFrame(video);
        if (b) blobs.push(b);
        if (i < FRAMES - 1) await wait(FRAME_GAP_MS);
      }
    } catch {
      if (capturingVisit) capturingVisit.captured = false;
      setPhase("camera_error");
      return;
    }
    if (!blobs.length) {
      if (capturingVisit) capturingVisit.captured = false;
      setPhase("camera_error");
      return;
    }
    const track = (video.srcObject as MediaStream | null)?.getVideoTracks()[0];
    const form = new FormData();
    blobs.forEach((b, i) => form.append("frames", b, `frame-${i}.jpg`));
    form.append("batch_id", batch.batch_id);
    form.append("client_checks", JSON.stringify({ ...metrics.current, steady_ms: STEADY_MS }));
    form.append("camera", JSON.stringify({ label: `source=live ${track?.label || "camera"}`, width: video.videoWidth, height: video.videoHeight }));
    form.append("idem_key", newIdemKey());
    form.append("capture_source", "live_camera");
    if (state.current.secondOpinion && state.current.guess) form.append("operator_guess", state.current.guess);
    await post(form);
  }, [batch.batch_id, post]);

  // live checks loop
  useEffect(() => {
    if (camera !== "on") return;
    const timer = setInterval(() => {
      const video = videoRef.current;
      const canvas = canvasRef.current;
      if (!video || !canvas) return;
      const px = grab(video, canvas, ANALYSIS_WIDTH);
      if (!px) return;
      const s = state.current;
      const now = performance.now();
      const station = visit.current;
      let aboveThreshold = false;
      if (stationMode) {
        if (!station) return;
        if (px.width !== station.reference.width || px.height !== station.reference.height) {
          visit.current = null;
          setDifference(null);
          steady.current.reset();
          return;
        }
        const diff = frameDiff(px, station.reference, null);
        setDifference(diff);
        aboveThreshold = diff > STATION_PRESENT_DIFF;
        if (station.observe(diff, now)) {
          setMissed(n => n + 1);
          if (s.phase === "camera_error") {
            latched.current = false;
            setPhase("live");
          }
        }
        if (!aboveThreshold) steady.current.reset();
      }
      if (s.phase === "live" && !latched.current) {
        const a = analyse(px, settings, prev.current);
        metrics.current = a.metrics;
        setAnalysis(a);
        const eligible = !stationMode || (aboveThreshold && !station?.captured);
        const ready = steady.current.update(eligible && a.ok, now);
        const blocked = !stationMode && (s.queue > 0 || (s.secondOpinion && !s.guess));
        if (ready && !blocked) {
          if (station) station.captured = true;
          void capture();
        }
      }
      prev.current = px;
    }, CHECK_MS);
    return () => clearInterval(timer);
  }, [camera, settings, capture, stationMode]);

  function rearm() {
    visit.current?.resetVisit();
    steady.current.reset();
    prev.current = null;
    latched.current = false;
    setLast(null);
    setAnalysis(null);
    setPhase("live");
  }

  function toggleStation(enabled: boolean) {
    visit.current = null;
    setDifference(null);
    setStationMode(enabled);
    setSecondOpinion(false);
    setGuess(null);
    const needNext = !enabled && (queue.length > 0 || !!last);
    rearm();
    if (needNext) {
      latched.current = true;
      setPhase("wait_new_item");
    }
  }

  function setEmpty() {
    if (!videoRef.current || !canvasRef.current) return;
    const px = grab(videoRef.current, canvasRef.current, ANALYSIS_WIDTH);
    if (!px) return;
    visit.current = new StationVisit(px);
    setDifference(0);
    rearm();
  }

  const current = stationMode ? queue.find(scan => scan.serial_id === selectedSerial) ?? queue[0] : queue[0];
  const canAdvance = stationMode
    ? (visit.current?.captured || phase === "camera_error") && phase !== "sending" && !retryForm.current
    : (phase === "wait_new_item" || phase === "camera_error") && !current;
  const status = phase === "sending" ? t("sending")
    : phase === "camera_error" ? t("frameError")
    : retryForm.current ? t("tryAgain")
    : stationMode && !visit.current ? t("setEmpty")
    : stationMode && !visit.current?.present ? t("stationEmpty")
    : stationMode && visit.current?.captured ? t("removeItem")
    : stationMode && !analysis?.ok ? t("stationPresent")
    : phase === "wait_new_item" ? t("capturedNext")
    : analysis?.ok ? t("holdStill") : t("ready");

  return (
    <div className={stationMode ? "scanner station" : "scanner"}>
      <div className="camera-box">
        {camera === "blocked" ? <p className="error">{t("cameraBlocked")}</p> : (
          <>
            <video ref={videoRef} playsInline muted aria-label="camera" />
            {camera === "starting" && <p className="note overlay">{t("cameraStarting")}</p>}
          </>
        )}
        <canvas ref={canvasRef} hidden />
      </div>

      <div className="guidance">
        <label className="inline"><input type="checkbox" checked={stationMode}
          disabled={phase === "sending" || !!retryForm.current || savingDecision || awaitingNext}
          onChange={e => toggleStation(e.target.checked)} />{t("stationMode")}</label>
        {stationMode && <div>
          <button type="button" disabled={camera !== "on" || phase === "sending" || !!retryForm.current}
            onClick={setEmpty}>{t(visit.current ? "resetEmpty" : "setEmpty")}</button>
          <p>{t("difference")} {difference?.toFixed(1) ?? "—"} / {t("threshold")} {STATION_PRESENT_DIFF}</p>
          <p className={missed ? "problem" : "note"} role="status">{t("missedItems")} {missed}
            {missed > 0 && <> · {t("missedWarning")}</>}</p>
        </div>}
        <p className="status-line" aria-live="polite">{status}</p>
        {analysis && phase === "live" && (!stationMode || (visit.current?.present && !visit.current.captured)) && (
          <>
            <ul className="row wrap plain checks">
              {CHECK_ORDER.filter((c) => analysis.checks[c] !== undefined).map((c) => (
                <li key={c} className={analysis.checks[c] ? "check ok" : "check bad"}>
                  {analysis.checks[c] ? "✓" : "✗"} {t(`check_${c}` as Key)}
                </li>
              ))}
            </ul>
            {analysis.problems.slice(0, 2).map((p) => <p key={p} className="problem">{t(p)}</p>)}
          </>
        )}
        <div className="row wrap">
          {!stationMode && <>
            <label className="inline">
              <input type="checkbox" checked={secondOpinion} onChange={(e) => { setSecondOpinion(e.target.checked); setGuess(null); }} />
              {t("secondOpinion")}
            </label>
            <button type="button" className="secondary" disabled={camera !== "on" || latched.current || phase !== "live" || queue.length > 0
                    || (secondOpinion && !guess)} onClick={() => void capture()}>{t("captureNow")}</button>
          </>}
          {canAdvance && (
            <button type="button" className="primary" onClick={rearm}>{t("nextItem")}</button>
          )}
          {settings.allow_file_scans && (
            <label className="inline upload">
              {t("uploadPhoto")}{" "}
              <input type="file" accept="image/jpeg,image/png" aria-label={t("uploadPhoto")}
                     disabled={latched.current || (!stationMode && queue.length > 0) || (secondOpinion && !guess)}
                     onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; void upload(f); }} />
            </label>
          )}
          {retryForm.current && phase === "live" && (
            <button type="button" className="primary" onClick={() => retryForm.current && void post(retryForm.current)}>
              {t("tryAgain")}
            </button>
          )}
        </div>
        {secondOpinion && phase === "live" && queue.length === 0 && (
          <div className="row wrap guess">
            <span>{t("yourCallFirst")}</span>
            <button type="button" className={guess === "pass" ? "primary" : "secondary"} aria-pressed={guess === "pass"}
                    onClick={() => setGuess("pass")}>{t("good")}</button>
            <button type="button" className={guess === "fail" ? "danger" : "secondary"} aria-pressed={guess === "fail"}
                    onClick={() => setGuess("fail")}>{t("bad")}</button>
          </div>
        )}
        {settings.allow_file_scans && <p className="note">{t("uploadNote")}</p>}
        {sendError ? <p className="error" role="alert">{errorText(sendError)}</p> : null}
      </div>

      {stationMode && <aside className="station-queue">
        <h2>{t("pending")} ({queue.length})</h2>
        <div className="row wrap">{queue.map(scan => <button key={scan.serial_id} type="button"
          disabled={savingDecision} aria-pressed={scan.serial_id === current?.serial_id} onClick={() => setSelectedSerial(scan.serial_id)}>
          {scan.serial_id} · {t(VERDICT_KEY[scan.verdict])}</button>)}</div>
        {current && <DecisionPanel key={current.serial_id} scan={current} t={t} lang={lang} defectTypes={defectTypes}
          stationMode onSaving={setSavingDecision} onDone={() => {
            setQueue(q => q.filter(scan => scan.serial_id !== current.serial_id));
            onRecorded();
          }} />}
      </aside>}
      {!stationMode && current ? (
        <>
          {queue.length > 1 && <p className="note">{t("pending")}: {queue.length}</p>}
          <DecisionPanel key={current.serial_id} scan={current} t={t} lang={lang} defectTypes={defectTypes}
                         onSaving={setSavingDecision} onSaved={() => setAwaitingNext(true)}
                         onDone={() => { setAwaitingNext(false); setQueue((q) => q.slice(1)); if (queue.length === 1) rearm(); onRecorded(); }} />
        </>
      ) : last ? <VerdictBanner scan={last} t={t} lang={lang} /> : null}
    </div>
  );
}
