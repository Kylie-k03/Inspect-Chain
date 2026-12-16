import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi, type MockInstance } from "vitest";
import { setSession } from "../lib/session";
import { BATCH, mockApi } from "../test/mockApi";
import type { ScanResponse } from "./api";
import { opApi } from "./api";
import { analyse, Steadiness, type CaptureSettings, type Pixels } from "./checks";
import { DecisionPanel, defectTypesFor } from "./Decision";
import { TEXT, serverMessage, type Key } from "./i18n";
import { BatchPicker, Scanner } from "./Operator";

const t = (k: Key) => TEXT.en[k];

// ---- live checks on synthetic preview frames (rig 960x720 analysed at 320x240) -------------------

const SETTINGS: CaptureSettings = {
  product_id: "P-01",
  config: { card_box: [40, 40, 120, 120], card_target: 118, card_clip_level: 250, card_max_std: 12, min_sharpness: 60,
            min_light: 0.2, max_light: 0.9, max_cast: 0.1, min_shadow_ratio: 0.55, glare_lock_pct: 15, glare_v_min: 240,
            glare_s_max: 40 },
  roi: { x: 240, y: 120, w: 480, h: 480, ref_width: 960, ref_height: 720 },
  glare_baseline_pct: "0.000000",
};

function scene(opts: { brightness?: number; coverCard?: boolean; flat?: boolean; glare?: number; shift?: number } = {}): Pixels {
  const w = 320, h = 240;
  const data = new Uint8ClampedArray(w * h * 4);
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647) - 0.5;
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      let rgb = [48, 60, 70];
      if (x >= 13 && x < 53 && y >= 13 && y < 53) {
        rgb = opts.coverCard ? [180 + 60 * rnd(), 120 + 60 * rnd(), 90 + 60 * rnd()] : [118, 118, 118];
      } else if (x >= 80 && x < 240 && y >= 40 && y < 200) {
        const xx = x + (opts.shift ?? 0);
        const weave = opts.flat ? 0 : 18 * Math.sin(xx * 1.65) * Math.sin(y * 1.65) + 10 * Math.sin((xx + y) * 0.4);
        rgb = [205 + weave, 175 + weave, 150 + weave];
        const cx = 160, cy = 120, r = Math.sqrt(((opts.glare ?? 0) * 160 * 160) / Math.PI);
        if ((x - cx) ** 2 + (y - cy) ** 2 < r * r) rgb = [255, 255, 255];
      }
      const i = (y * w + x) * 4;
      const b = opts.brightness ?? 1;
      data[i] = rgb[0] * b; data[i + 1] = rgb[1] * b; data[i + 2] = rgb[2] * b; data[i + 3] = 255;
    }
  }
  return { data, width: w, height: h };
}

describe("live checks", () => {
  it("passes a good, steady frame", () => {
    const a = analyse(scene(), SETTINGS, scene());
    expect(a.problems).toEqual([]);
    expect(a.ok).toBe(true);
    expect(Object.keys(a.checks).sort()).toEqual(["card", "colour", "glare", "light", "shadow", "sharp", "steady"]);
  });

  it("needs a previous frame to call it steady", () => {
    const a = analyse(scene(), SETTINGS, null);
    expect(a.ok).toBe(false);
    expect(a.checks.steady).toBe(false);
  });

  it.each([
    [{ brightness: 0.15 }, "msg_dark"],
    [{ coverCard: true }, "msg_card"],
    [{ flat: true }, "msg_sharp"],
    [{ glare: 0.3 }, "msg_glare"],
  ])("reports %o as %s", (opts, problem) => {
    const a = analyse(scene(opts), SETTINGS, scene(opts));
    expect(a.ok).toBe(false);
    expect(a.problems).toContain(problem);
  });

  it("asks to hold still when the frame moves", () => {
    const a = analyse(scene({ shift: 2 }), SETTINGS, scene());
    expect(a.problems).toEqual(["msg_steady"]);
  });

  it("waits until the checks have held for the whole debounce", () => {
    const s = new Steadiness(600);
    expect(s.update(true, 0)).toBe(false);
    expect(s.update(true, 500)).toBe(false);
    expect(s.update(false, 550)).toBe(false);
    expect(s.update(true, 600)).toBe(false);
    expect(s.update(true, 1200)).toBe(true);
  });
});

// ---- language ---------------------------------------------------------------------------------

describe("languages", () => {
  it("has every line in Hindi and Kannada", () => {
    for (const lang of ["hi", "kn"] as const) {
      for (const k of Object.keys(TEXT.en) as Key[]) expect(TEXT[lang][k], `${lang}.${k}`).toBeTruthy();
    }
  });

  it("shows server gate messages in the operator's language", () => {
    expect(serverMessage("hi", "Glare over the item: tilt the item or the lamp")).toBe(TEXT.hi.msg_glare);
    expect(serverMessage("kn", "something new")).toBe("something new");
    expect(serverMessage("en", "Lot card shows LOT-5; this batch is LOT-9: check the item belongs to this lot"))
      .toBe("Lot card shows LOT-5; this batch is LOT-9: check the item belongs to this lot");
    expect(serverMessage("hi", "The same photo was already sent for item B-001-0003: capture this item again"))
      .toContain("B-001-0003");
  });
});

// ---- screens ----------------------------------------------------------------------------------

function loginAsOperator() {
  setSession({ access_token: "t", expires_at: Math.floor(Date.now() / 1000) + 3600, role: "operator",
               unit_id: "U-01", user_id: "u-01-op", name: "op" });
}

const FAIL: ScanResponse & { serial_id: string } = {
  serial_id: "B-001-0001", verdict: "fail", score: "0.700000",
  threshold: { pass: "0.410000", unsure: "0.550000", status: "provisional" },
  heatmap_url: null, messages: [], next: "choose_defect_type",
};
const UNSURE = { ...FAIL, serial_id: "B-001-0002", verdict: "unsure" as const, score: "0.500000", next: "decide_unsure" as const };

describe("batch picker", () => {
  it("lists only batches the operator may scan", async () => {
    loginAsOperator();
    mockApi({ "GET /batches": [{ ...BATCH, allowed_actions: ["scan"] },
                               { ...BATCH, batch_id: "B-002", status: "signed", allowed_actions: ["download"] }] });
    render(<MemoryRouter future={{ v7_startTransition: true, v7_relativeSplatPath: true }}><BatchPicker t={t} /></MemoryRouter>);
    expect(await screen.findByText(/B-001 · Lot LOT-7/)).toBeTruthy();
    expect(screen.queryByText(/B-002/)).toBeNull();
  });
});

describe("decisions", () => {
  it("records the defect type of a FAIL item and shows the buyer rule", async () => {
    loginAsOperator();
    const calls = mockApi({ "POST /scans/B-001-0001/decision": { record_hash: "a".repeat(64),
      rule_result: { rule_id: "R-stain-v1", action: "reject" } } });
    const done = vi.fn();
    render(<DecisionPanel scan={FAIL} t={t} lang="en" onDone={done} />);
    fireEvent.click(screen.getByRole("button", { name: "Stain" }));
    expect(await screen.findByText("Saved to the record")).toBeTruthy();
    expect(screen.getByText("reject")).toBeTruthy();
    const body = calls.find((c) => c.method === "POST")!.body as Record<string, string>;
    expect(body.defect_type).toBe("stain");
    expect(body.idem_key.length).toBeGreaterThanOrEqual(8);
    fireEvent.click(screen.getByRole("button", { name: "Next item" }));
    expect(done).toHaveBeenCalled();
  });

  it("needs a reason before an UNSURE item is passed", async () => {
    loginAsOperator();
    const calls = mockApi({ "POST /scans/B-001-0002/decision": { record_hash: "b".repeat(64), rule_result: null } });
    render(<DecisionPanel scan={UNSURE} t={t} lang="en" onDone={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Good: pass" }));
    const save = screen.getByRole("button", { name: "Save" }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.click(screen.getByLabelText("Only light or shadow"));
    fireEvent.click(save);
    await screen.findByText("Saved to the record");
    expect(calls.find((c) => c.method === "POST")!.body).toMatchObject({ decision: "pass", reason: "Only light or shadow" });
  });

  it("an UNSURE item judged defective asks for the defect type", async () => {
    loginAsOperator();
    const calls = mockApi({ "POST /scans/B-001-0002/decision": { record_hash: "b".repeat(64),
      rule_result: { rule_id: null, action: "flag" } } });
    render(<DecisionPanel scan={UNSURE} t={t} lang="en" onDone={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Defective: fail" }));
    fireEvent.click(screen.getByLabelText("Real defect"));
    fireEvent.click(screen.getByRole("button", { name: "Crease" }));
    expect(await screen.findByText(/flagged for the owner/)).toBeTruthy();
    expect(calls.find((c) => c.method === "POST")!.body).toMatchObject({ decision: "fail", reason: "Real defect", defect_type: "crease" });
  });

  it("retries the same answer with the same key", async () => {
    loginAsOperator();
    let n = 0;
    const calls = mockApi({ "POST /scans/B-001-0001/decision": () => (++n === 1
      ? { status: 503, json: { error: { code: "X", message: "busy", details: null } } }
      : { json: { record_hash: "c".repeat(64), rule_result: { rule_id: "R", action: "reject" } } }) });
    render(<DecisionPanel scan={FAIL} t={t} lang="en" onDone={() => undefined} />);
    fireEvent.click(screen.getByRole("button", { name: "Stain" }));
    await screen.findByRole("alert");
    fireEvent.click(screen.getByRole("button", { name: "Stain" }));
    await screen.findByText("Saved to the record");
    const keys = calls.filter((c) => c.method === "POST").map((c) => (c.body as { idem_key: string }).idem_key);
    expect(keys).toHaveLength(2);
    expect(keys[0]).toBe(keys[1]);
  });

  it("offers the batch's own rule types first, then the common ones", () => {
    render(<DecisionPanel scan={FAIL} t={t} lang="en" onDone={() => undefined}
                          defectTypes={defectTypesFor(["loose_thread", "stain"])} />);
    const names = screen.getAllByRole("button").map((b) => b.textContent);
    expect(names.slice(0, 5)).toEqual(["loose thread", "Stain", "Tear", "Scratch", "Crease"]);
  });

  it("speaks Hindi when chosen", () => {
    render(<DecisionPanel scan={FAIL} t={(k) => TEXT.hi[k]} lang="hi" onDone={() => undefined} />);
    expect(screen.getByText(TEXT.hi.verdict_fail)).toBeTruthy();
    expect(screen.getByRole("button", { name: TEXT.hi.defect_stain })).toBeTruthy();
  });
});

describe("scanner", () => {
  async function withCamera(run: (camera: {
    tick: (ms: number) => Promise<void>;
    show: (frame: Pixels) => void;
    scan: MockInstance<typeof opApi.scan>;
  }) => Promise<void>) {
    vi.useFakeTimers();
    const start = Date.now();
    vi.spyOn(performance, "now").mockImplementation(() => Date.now() - start);
    let frame = scene();
    const track = { label: "Test camera", stop: vi.fn() };
    const stream = { getVideoTracks: () => [track], getTracks: () => [track] };
    const oldDevices = Object.getOwnPropertyDescriptor(navigator, "mediaDevices");
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: async () => stream } });
    vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue({
      drawImage: vi.fn(), getImageData: () => frame,
    } as unknown as CanvasRenderingContext2D);
    vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation(cb => cb(new Blob(["frame"])));
    const scan = vi.spyOn(opApi, "scan").mockResolvedValue(FAIL);
    const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
    let unmount: (() => void) | undefined;
    try {
      loginAsOperator();
      mockApi({
        "POST /scans/B-001-0001/decision": { record_hash: "c".repeat(64), rule_result: null },
        "POST /scans/B-001-0002/decision": { record_hash: "d".repeat(64), rule_result: null },
      });
      const view = render(<Scanner batch={BATCH as never} settings={{ ...SETTINGS, allow_file_scans: true }}
        t={t} lang="en" initialPending={[]} onRecorded={() => undefined} />);
      unmount = view.unmount;
      const video = view.container.querySelector("video")!;
      Object.defineProperties(video, { videoWidth: { value: 960 }, videoHeight: { value: 720 } });
      await tick(0);
      await run({ tick, show: next => { frame = next; }, scan });
    } finally {
      unmount?.();
      vi.restoreAllMocks();
      vi.useRealTimers();
      if (oldDevices) Object.defineProperty(navigator, "mediaDevices", oldDevices);
      else Reflect.deleteProperty(navigator, "mediaDevices");
    }
  }

  it("captures once after 600 ms with upload enabled and re-arms only on Next item", () =>
    withCamera(async ({ tick, show, scan }) => {
      // At 150 ms there is no previous frame. The first steady pair is at 300 ms.
      await tick(899);
      expect(HTMLCanvasElement.prototype.toBlob).not.toHaveBeenCalled();
      await tick(1);
      expect(HTMLCanvasElement.prototype.toBlob).toHaveBeenCalledTimes(1);
      await tick(120);
      expect(scan).toHaveBeenCalledTimes(1);
      const form = scan.mock.calls[0][0];
      expect(form.get("capture_source")).toBe("live_camera");
      expect(JSON.parse(String(form.get("camera"))).label).toBe("source=live Test camera");
      expect((screen.getByRole("button", { name: "Next item" }) as HTMLButtonElement).disabled).toBe(true);
      await tick(1500);
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Stain" })); });
      show(scene({ brightness: 0.8 }));
      await tick(1500);
      expect(scan).toHaveBeenCalledTimes(1);
      fireEvent.click(screen.getByRole("button", { name: "Next item" }));
      await tick(1200);
      expect(scan).toHaveBeenCalledTimes(2);
    }));

  it("stations capture one burst per visit, re-arm after 300 ms empty and keep pending decisions independent", () =>
    withCamera(async ({ tick, show, scan }) => {
      const mode = screen.getByRole("checkbox", { name: "Station auto mode" });
      expect((mode as HTMLInputElement).checked).toBe(false);
      fireEvent.click(mode);
      await tick(1200);
      expect(scan).not.toHaveBeenCalled();
      const empty = scene({ brightness: 0.5 });
      show(empty);
      fireEvent.click(screen.getByRole("button", { name: "Set empty station" }));
      await tick(900);
      expect(screen.getByText("Station empty, waiting for item")).toBeTruthy();
      expect(scan).not.toHaveBeenCalled();
      scan.mockResolvedValueOnce(FAIL).mockResolvedValueOnce({ ...FAIL, serial_id: "B-001-0002" });
      show(scene());
      await tick(1500);
      expect(scan).toHaveBeenCalledTimes(1);
      expect(scan.mock.calls[0][0].getAll("frames")).toHaveLength(2);
      expect(scan.mock.calls[0][0].get("capture_source")).toBe("live_camera");
      show(empty);
      await tick(300); // two empty observations, only 150 ms apart
      show(scene());
      await tick(1500);
      expect(scan).toHaveBeenCalledTimes(1);
      show(empty);
      await tick(450);
      show(scene());
      await tick(1500);
      expect(scan).toHaveBeenCalledTimes(2);
      expect(screen.getByRole("heading", { name: "Waiting for your decision (2)" })).toBeTruthy();
      fireEvent.click(screen.getByRole("button", { name: /B-001-0002/ }));
      await act(async () => { fireEvent.click(screen.getByRole("button", { name: "Stain" })); });
      expect(screen.getByRole("button", { name: /B-001-0001/ })).toBeTruthy();
      expect(screen.queryByRole("button", { name: /B-001-0002/ })).toBeNull();
      await tick(1500);
      expect(scan).toHaveBeenCalledTimes(2);
      fireEvent.click(mode);
      show(empty);
      await tick(450);
      show(scene());
      await tick(1200);
      expect(scan).toHaveBeenCalledTimes(2);
      expect((screen.getByRole("button", { name: "Next item" }) as HTMLButtonElement).disabled).toBe(true);
    }));

  it("counts missed visits once and tracks empty intervals while a scan is in flight", () =>
    withCamera(async ({ tick, show, scan }) => {
      const empty = scene({ brightness: 0.5 });
      show(empty);
      fireEvent.click(screen.getByRole("checkbox", { name: "Station auto mode" }));
      fireEvent.click(screen.getByRole("button", { name: "Set empty station" }));
      show(scene({ flat: true }));
      await tick(1200);
      show(empty);
      await tick(900);
      expect(scan).not.toHaveBeenCalled();
      expect(screen.getByText(/not recorded\): 1/)).toBeTruthy();
      let finish!: (r: ScanResponse) => void;
      scan.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }))
        .mockResolvedValueOnce({ ...FAIL, serial_id: "B-001-0002" })
        .mockResolvedValueOnce({ ...FAIL, serial_id: "B-001-0003" });
      show(scene());
      await tick(1500);
      show(empty);
      await tick(450);
      show(scene());
      await tick(1500);
      expect(scan).toHaveBeenCalledTimes(1);
      await act(async () => { finish(FAIL); });
      await tick(1500);
      expect(scan).toHaveBeenCalledTimes(2);
      fireEvent.click(screen.getByRole("button", { name: "Next item" }));
      await tick(1500);
      expect(scan).toHaveBeenCalledTimes(3);
      show(empty);
      fireEvent.click(screen.getByRole("button", { name: "Reset empty station" }));
      await tick(1500);
      expect(screen.getByText(/not recorded\): 1/)).toBeTruthy();
      expect(scan).toHaveBeenCalledTimes(3);
    }));

  function startBelt(show: (px: Pixels) => void) {
    const empty = scene({ brightness: 0.5 });
    show(empty);
    fireEvent.click(screen.getByRole("checkbox", { name: "Conveyor mode" }));
    fireEvent.click(screen.getByRole("button", { name: "Set empty belt" }));
    return empty;
  }

  it("triggers only inside the band, sends the sharpest moving snapshot and queues decisions without Next item", () =>
    withCamera(async ({ tick, show, scan }) => {
      const empty = startBelt(show);
      const outside = scene({ brightness: 0.5 });
      for (let y = 0; y < outside.height; y++) {
        outside.data.fill(255, y * outside.width * 4, (y * outside.width + 100) * 4);
      }
      show(outside);
      await tick(600);
      expect(scan).not.toHaveBeenCalled();
      scan.mockResolvedValueOnce(FAIL).mockResolvedValueOnce(UNSURE);
      show(scene({ flat: true }));
      await tick(200);
      const sharp = scene();
      show(sharp);
      await tick(60);
      show(scene({ flat: true }));
      await tick(140);
      expect(scan).toHaveBeenCalledTimes(1);
      const form = scan.mock.calls[0][0];
      expect(form.getAll("frames")).toHaveLength(1);
      expect(form.get("capture_source")).toBe("live_camera");
      expect(JSON.parse(String(form.get("camera"))).label).toBe("source=live Test camera");
      const metrics = JSON.parse(String(form.get("client_checks")));
      expect(metrics.sharpness).toBe(analyse(sharp, SETTINGS, sharp).metrics.sharpness);
      expect(metrics.steady_ms).toBeUndefined();
      expect(screen.getByText("FAIL · To reject bin")).toBeTruthy();
      expect(screen.queryByRole("button", { name: "Next item" })).toBeNull();
      show(scene());
      await tick(1100);
      show(empty);
      await tick(300);
      show(scene());
      await tick(900);
      expect(scan).toHaveBeenCalledTimes(1);
      show(empty);
      await tick(450);
      show(scene());
      await tick(450);
      expect(scan).toHaveBeenCalledTimes(2);
      expect(screen.getByText("UNSURE · To review bin")).toBeTruthy();
      expect(screen.getByRole("heading", { name: "Review bin (2)" })).toBeTruthy();
      expect(screen.queryByRole("button", { name: "Next item" })).toBeNull();
    }));

  it("counts a client miss and a server rejection once each, clearing the previous packing result", () =>
    withCamera(async ({ tick, show, scan }) => {
      const empty = startBelt(show);
      scan.mockResolvedValueOnce({ ...FAIL, verdict: "pass", next: "none" })
        .mockResolvedValueOnce({ ...FAIL, verdict: "rejected_frame", serial_id: null, next: "none", score: null });
      show(scene());
      await tick(600);
      expect(screen.getByText("PASS · To packing")).toBeTruthy();
      show(empty);
      await tick(450);
      show(scene({ flat: true }));
      await tick(1200);
      expect(scan).toHaveBeenCalledTimes(1);
      expect(screen.getByText("Without inspection")).toBeTruthy();
      expect(screen.queryByText("PASS · To packing")).toBeNull();
      expect(screen.getByText(/not recorded\): 1/)).toBeTruthy();
      show(empty);
      await tick(450);
      show(scene());
      await tick(1200);
      show(empty);
      await tick(600);
      expect(scan).toHaveBeenCalledTimes(2);
      expect(screen.getByText(/not recorded\): 2/)).toBeTruthy();
      expect(screen.getByText("Without inspection")).toBeTruthy();
      expect(screen.queryByText("PASS")).toBeNull();
      expect(screen.queryByRole("button", { name: "Next item" })).toBeNull();
    }));

  it("serializes belt requests and keeps a newer missed crossing visible after a late PASS", () =>
    withCamera(async ({ tick, show, scan }) => {
      const empty = startBelt(show);
      let finish!: (result: ScanResponse) => void;
      scan.mockImplementationOnce(() => new Promise(resolve => { finish = resolve; }));
      show(scene());
      await tick(600);
      show(empty);
      await tick(600);
      show(scene());
      await tick(600);
      show(empty);
      await tick(600);
      expect(scan).toHaveBeenCalledTimes(1);
      await act(async () => { finish({ ...FAIL, verdict: "pass", next: "none" }); });
      expect(screen.getByText("Without inspection")).toBeTruthy();
      expect(screen.getByText(/not recorded\): 1/)).toBeTruthy();
      expect(screen.queryByText("PASS · To packing")).toBeNull();
      show(scene());
      await tick(600);
      expect(scan).toHaveBeenCalledTimes(2);
    }));

  it("explains a missing camera and still shows waiting decisions", async () => {
    loginAsOperator();
    mockApi({});
    const pending = [{ ...FAIL, status: "pending" as const, batch_id: "B-001", second_opinion: null }];
    render(<Scanner batch={{ ...BATCH, allowed_actions: ["scan"] } as never} settings={SETTINGS} t={t} lang="en"
                    initialPending={pending} onRecorded={() => undefined} />);
    await waitFor(() => expect(screen.getByText(TEXT.en.cameraBlocked)).toBeTruthy());
    expect(screen.getByText("What is the defect?")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Capture now" }) as HTMLButtonElement).disabled).toBe(true);
  });
});
