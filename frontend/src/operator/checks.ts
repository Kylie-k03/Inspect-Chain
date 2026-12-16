// Live checks on the camera preview, every ~150 ms. Owner: P1.
//
// Same formulas and the SAME per-product config as the server's quality gate
// (backend/app/services/capture/quality_gate.py, served by GET /products/{id}/capture-settings):
// gray card (fixed box) -> brightness, colour cast, normalise to the card -> on the ROI:
// sharpness (variance of the 4-neighbour Laplacian), shadow (darkest / brightest quadrant),
// glare (bright AND colourless pixels, minus the product baseline). Plus "steady": the preview
// barely changes between two checks.
//
// The preview is analysed small (about 320 px wide), so sharpness here is a guide; the server's
// gate on the full-resolution photo decides. Without a configured card box the card, light and
// colour checks are left to the server.
import type { Key } from "./i18n";

export interface CaptureConfig {
  card_box: [number, number, number, number] | null;
  card_target: number;
  card_clip_level: number;
  card_max_std: number;
  min_sharpness: number;
  min_light: number;
  max_light: number;
  max_cast: number;
  min_shadow_ratio: number;
  glare_lock_pct: number;
  glare_v_min: number;
  glare_s_max: number;
}

export interface RoiBox { x: number; y: number; w: number; h: number; ref_width: number; ref_height: number }

export interface CaptureSettings {
  product_id: string;
  config: CaptureConfig;
  roi: RoiBox | null;
  glare_baseline_pct: string;
  allow_file_scans?: boolean; // C-068: the server accepts photo files (same gate, crop, model)
}

/** RGBA pixels, like ImageData. */
export interface Pixels { data: Uint8ClampedArray; width: number; height: number }

export type CheckName = "card" | "light" | "colour" | "sharp" | "shadow" | "glare" | "steady";
export const CHECK_ORDER: CheckName[] = ["card", "light", "colour", "sharp", "shadow", "glare", "steady"];

export interface Analysis {
  ok: boolean;
  checks: Partial<Record<CheckName, boolean>>; // absent: not checked here
  problems: Key[]; // operator instructions, in order
  metrics: { light?: number; cast?: number; sharpness?: number; shadow?: number; glare_pct?: number; diff?: number };
}

export const STEADY_DIFF = 3.0; // mean gray-level change between two checks
export const STATION_PRESENT_DIFF = 10; // whole-frame gray levels (0–255); independent of product limits
export const BELT_TRIGGER_DIFF = 10;
export const STRIP_PERCENT = 12;
export const TRIGGER_STRIP: RoiBox = {
  x: (100 - STRIP_PERCENT) / 2, y: 0, w: STRIP_PERCENT, h: 100, ref_width: 100, ref_height: 100,
};
const STATION_EMPTY_MS = 300;

/** Track a physical visit even while a previous scan request is in flight. */
export class StationVisit {
  present = false;
  captured = false;
  private emptySince: number | null = null;

  constructor(readonly reference: Pixels, readonly threshold = STATION_PRESENT_DIFF) {}

  resetVisit() {
    this.present = false;
    this.captured = false;
    this.emptySince = null;
  }

  observe(difference: number, now: number) {
    if (difference > this.threshold) {
      this.present = true;
      this.emptySince = null;
    } else if (this.present) {
      this.emptySince ??= now;
      if (now - this.emptySince >= STATION_EMPTY_MS) {
        const missed = !this.captured;
        this.resetVisit();
        return missed;
      }
    }
    return false;
  }
}

type Box = [number, number, number, number];

export function scaleBox(box: Box, ref: [number, number], w: number, h: number): Box {
  const sx = w / ref[0];
  const sy = h / ref[1];
  const x0 = Math.max(0, Math.min(Math.round(box[0] * sx), w - 1));
  const y0 = Math.max(0, Math.min(Math.round(box[1] * sy), h - 1));
  const x1 = Math.max(x0 + 1, Math.min(Math.round((box[0] + box[2]) * sx), w));
  const y1 = Math.max(y0 + 1, Math.min(Math.round((box[1] + box[3]) * sy), h));
  return [x0, y0, x1 - x0, y1 - y0];
}

function roiBox(px: Pixels, roi: RoiBox | null): Box {
  return roi ? scaleBox([roi.x, roi.y, roi.w, roi.h], [roi.ref_width, roi.ref_height], px.width, px.height)
    : [0, 0, px.width, px.height];
}

const gray = (r: number, g: number, b: number) => 0.299 * r + 0.587 * g + 0.114 * b;

interface CardStats { mean: [number, number, number]; std: number; clipped: boolean }

function cardStats(px: Pixels, box: Box, clipLevel: number): CardStats {
  const [bx, by, bw, bh] = box;
  const inset = Math.min(bw, bh) >= 12;
  const x0 = bx + (inset ? Math.floor(bw / 6) : 0);
  const y0 = by + (inset ? Math.floor(bh / 6) : 0);
  const x1 = bx + bw - (inset ? Math.floor(bw / 6) : 0);
  const y1 = by + bh - (inset ? Math.floor(bh / 6) : 0);
  let r = 0, g = 0, b = 0, s = 0, s2 = 0, n = 0;
  for (let y = y0; y < y1; y++) {
    for (let x = x0; x < x1; x++) {
      const i = (y * px.width + x) * 4;
      const R = px.data[i], G = px.data[i + 1], B = px.data[i + 2];
      r += R; g += G; b += B;
      const v = gray(R, G, B);
      s += v; s2 += v * v; n++;
    }
  }
  n = Math.max(n, 1);
  const mean: [number, number, number] = [r / n, g / n, b / n];
  const m = s / n;
  return { mean, std: Math.sqrt(Math.max(s2 / n - m * m, 0)), clipped: Math.max(...mean) >= clipLevel };
}

/** Gray levels of the ROI after normalising to the card (gains 1 when there is no card). */
function roiGray(px: Pixels, box: Box, gains: [number, number, number]) {
  const [bx, by, bw, bh] = box;
  const out = new Float32Array(bw * bh);
  const rgb = new Uint8ClampedArray(bw * bh * 3);
  for (let y = 0; y < bh; y++) {
    for (let x = 0; x < bw; x++) {
      const i = ((by + y) * px.width + bx + x) * 4;
      const R = Math.min(255, px.data[i] * gains[0]);
      const G = Math.min(255, px.data[i + 1] * gains[1]);
      const B = Math.min(255, px.data[i + 2] * gains[2]);
      const j = y * bw + x;
      out[j] = gray(R, G, B);
      rgb[j * 3] = R; rgb[j * 3 + 1] = G; rgb[j * 3 + 2] = B;
    }
  }
  return { g: out, rgb, w: bw, h: bh };
}

export function laplacianVariance(g: Float32Array, w: number, h: number): number {
  if (w < 3 || h < 3) return 0;
  let s = 0, s2 = 0, n = 0;
  for (let y = 1; y < h - 1; y++) {
    for (let x = 1; x < w - 1; x++) {
      const i = y * w + x;
      const v = g[i - w] + g[i + w] + g[i - 1] + g[i + 1] - 4 * g[i];
      s += v; s2 += v * v; n++;
    }
  }
  const m = s / n;
  return s2 / n - m * m;
}

function shadowRatio(g: Float32Array, w: number, h: number): number {
  const sums = [0, 0, 0, 0];
  const counts = [0, 0, 0, 0];
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const q = (y < h / 2 ? 0 : 2) + (x < w / 2 ? 0 : 1);
      sums[q] += g[y * w + x];
      counts[q]++;
    }
  }
  const means = sums.map((s, i) => (counts[i] ? s / counts[i] : 0)).filter((_, i) => counts[i]);
  return means.length ? Math.min(...means) / Math.max(Math.max(...means), 1) : 1;
}

function glarePct(rgb: Uint8ClampedArray, cfg: CaptureConfig): number {
  const n = rgb.length / 3;
  let hit = 0;
  for (let j = 0; j < n; j++) {
    const R = rgb[j * 3], G = rgb[j * 3 + 1], B = rgb[j * 3 + 2];
    const v = Math.max(R, G, B);
    const s = v === 0 ? 0 : ((v - Math.min(R, G, B)) / v) * 255;
    if (v >= cfg.glare_v_min && s <= cfg.glare_s_max) hit++;
  }
  return n ? (100 * hit) / n : 0;
}

/** Mean absolute gray difference over the ROI, sampled for the steady check. */
export function frameDiff(a: Pixels, b: Pixels, roi: RoiBox | null): number {
  if (a.width !== b.width || a.height !== b.height) return Infinity;
  const [bx, by, bw, bh] = roiBox(a, roi);
  let s = 0, n = 0;
  for (let y = by; y < by + bh; y += 3) {
    for (let x = bx; x < bx + bw; x += 3) {
      const i = (y * a.width + x) * 4;
      s += Math.abs(gray(a.data[i], a.data[i + 1], a.data[i + 2]) - gray(b.data[i], b.data[i + 1], b.data[i + 2]));
      n++;
    }
  }
  return n ? s / n : 0;
}

export function analyse(px: Pixels, settings: CaptureSettings, prev?: Pixels | null, mode: "steady" | "moving" = "steady"): Analysis {
  const cfg = settings.config;
  const checks: Analysis["checks"] = {};
  const problems: Key[] = [];
  const metrics: Analysis["metrics"] = {};
  let gains: [number, number, number] = [1, 1, 1];

  if (cfg.card_box) {
    const ref: [number, number] = settings.roi ? [settings.roi.ref_width, settings.roi.ref_height] : [px.width, px.height];
    const card = cardStats(px, scaleBox(cfg.card_box, ref, px.width, px.height), cfg.card_clip_level);
    const spread = Math.max(...card.mean) - Math.min(...card.mean);
    if (card.std > cfg.card_max_std || (spread > 60 && !card.clipped)) {
      return { ok: false, checks: { card: false }, problems: ["msg_card"], metrics };
    }
    if (card.clipped) return { ok: false, checks: { card: false }, problems: ["msg_clipped"], metrics };
    checks.card = true;
    const level = (card.mean[0] + card.mean[1] + card.mean[2]) / 3;
    metrics.light = level / 255;
    checks.light = metrics.light >= cfg.min_light && metrics.light <= cfg.max_light;
    if (!checks.light) problems.push(metrics.light < cfg.min_light ? "msg_dark" : "msg_bright");
    metrics.cast = spread / Math.max(level, 1);
    checks.colour = metrics.cast <= cfg.max_cast;
    if (!checks.colour) problems.push("msg_colour");
    gains = card.mean.map((c) => cfg.card_target / Math.max(c, 1)) as [number, number, number];
  }

  const roi = roiGray(px, roiBox(px, settings.roi), gains);
  metrics.sharpness = laplacianVariance(roi.g, roi.w, roi.h);
  checks.sharp = metrics.sharpness >= cfg.min_sharpness;
  if (!checks.sharp) problems.push("msg_sharp");
  metrics.shadow = shadowRatio(roi.g, roi.w, roi.h);
  checks.shadow = metrics.shadow >= cfg.min_shadow_ratio;
  if (!checks.shadow) problems.push("msg_shadow");
  metrics.glare_pct = Math.max(0, glarePct(roi.rgb, cfg) - Number(settings.glare_baseline_pct || 0));
  checks.glare = metrics.glare_pct <= cfg.glare_lock_pct;
  if (!checks.glare) problems.push("msg_glare");

  if (mode === "moving") return { ok: Object.values(checks).every(Boolean), checks, problems, metrics };
  if (prev) {
    metrics.diff = frameDiff(px, prev, settings.roi);
    checks.steady = metrics.diff <= STEADY_DIFF;
    if (!checks.steady) problems.push("msg_steady");
  } else {
    checks.steady = false;
  }
  return { ok: Object.values(checks).every(Boolean), checks, problems, metrics };
}

/** Hold-steady debounce: true once every check has passed continuously for `ms`. */
export class Steadiness {
  private since: number | null = null;
  constructor(private readonly ms: number) {}
  update(ok: boolean, now: number): boolean {
    if (!ok) {
      this.since = null;
      return false;
    }
    if (this.since === null) this.since = now;
    return now - this.since >= this.ms;
  }
  reset(): void {
    this.since = null;
  }
}
