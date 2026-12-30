// Recording-time calibration pressure model, ported from desktop csv_export.PressureModel.
// 仅使用录制清单中保存的标定快照与插值方法（G=1/R 的 PCHIP 或线性）；越界/无标定/无效/0 Ω 留空。
// Never consults the current sensor library and never subtracts line/path resistance.

import { CsvExportError } from './errors';
import { formatPressure, sanitizeFreeText } from './format';
import { decodeOhms, R16_MAX_CODE } from './r16';

export interface CalibrationSnapshotLike {
  method?: unknown;
  sensor_id?: unknown;
  version?: unknown;
  direction?: unknown;
  unit_p?: unknown;
  points?: unknown;
  [key: string]: unknown;
}

export interface CalibrationPoint {
  r: number;
  p: number;
}

/** Public calibration summary (mirrors desktop _calibration_summary; no local paths/notes). */
export function calibrationSummary(snapshot: unknown): Record<string, unknown> {
  if (!snapshot || typeof snapshot !== 'object' || Object.keys(snapshot as object).length === 0) {
    return { present: false, method: null, point_count: 0, reason: 'no_calibration' };
  }
  const snap = snapshot as CalibrationSnapshotLike;
  const pts: CalibrationPoint[] = [];
  if (Array.isArray(snap.points)) {
    for (const item of snap.points) {
      if (Array.isArray(item) && item.length >= 2) {
        const r = Number(item[0]);
        const p = Number(item[1]);
        if (Number.isFinite(r) && Number.isFinite(p)) pts.push({ r, p });
      }
    }
  }
  const rawMethod = String(snap.method ?? '');
  const method = rawMethod.trim().toLowerCase() === 'linear' ? 'linear' : 'pchip';
  const out: Record<string, unknown> = {
    present: pts.length >= 2,
    sensor_id: sanitizeFreeText(snap.sensor_id ?? '', { limit: 120 }),
    version: sanitizeFreeText(snap.version ?? '', { limit: 80 }),
    method,
    method_raw: sanitizeFreeText(snap.method ?? '', { limit: 40 }),
    direction: sanitizeFreeText(snap.direction ?? '', { limit: 60 }),
    unit_p: sanitizeFreeText(snap.unit_p ?? 'kPa', { limit: 20 }),
    point_count: pts.length,
  };
  if (pts.length > 0) {
    const rs = pts.map((p) => p.r);
    const ps = pts.map((p) => p.p);
    out.resistance_range_ohm = [Math.min(...rs), Math.max(...rs)];
    out.pressure_range_kPa = [Math.min(...ps), Math.max(...ps)];
  }
  if (pts.length < 2) out.reason = snapshot ? 'invalid_calibration' : 'no_calibration';
  return out;
}

function normalizeMethod(value: unknown): 'linear' | 'pchip' {
  return String(value ?? '').trim().toLowerCase() === 'linear' ? 'linear' : 'pchip';
}

/** Monotone cubic Hermite slopes; exact port of desktop calibration._pchip_slopes. */
export function pchipSlopes(x: number[], y: number[]): number[] {
  const n = x.length;
  if (n < 2) throw new CsvExportError('invalid_calibration', 'pchip needs at least 2 points');
  const h: number[] = [];
  for (let i = 0; i < n - 1; i++) h.push((x[i + 1] ?? 0) - (x[i] ?? 0));
  for (const v of h) if (!(v > 0)) throw new CsvExportError('invalid_calibration', 'pchip x must be strictly increasing');
  const d: number[] = [];
  for (let i = 0; i < n - 1; i++) d.push(((y[i + 1] ?? 0) - (y[i] ?? 0)) / (h[i] ?? 1));
  const m = new Array<number>(n).fill(0);
  if (n === 2) {
    m[0] = d[0] ?? 0;
    m[1] = d[0] ?? 0;
    return m;
  }
  for (let i = 1; i < n - 1; i++) {
    const dm = d[i - 1] ?? 0;
    const dp = d[i] ?? 0;
    if (dm * dp <= 0) {
      m[i] = 0;
    } else {
      const h0 = h[i - 1] ?? 0;
      const h1 = h[i] ?? 0;
      const w1 = 2 * h1 + h0;
      const w2 = h1 + 2 * h0;
      m[i] = (w1 + w2) / (w1 / dm + w2 / dp);
    }
  }
  const end = (h0: number, h1: number, d0: number, d1: number): number => {
    const mm = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1);
    if (mm * d0 <= 0) return 0;
    if (d0 * d1 <= 0 && Math.abs(mm) > 3 * Math.abs(d0)) return 3 * d0;
    return mm;
  };
  m[0] = end(h[0] ?? 0, h[1] ?? 0, d[0] ?? 0, d[1] ?? 0);
  m[n - 1] = end(h[n - 2] ?? 0, h[n - 3] ?? 0, d[n - 2] ?? 0, d[n - 3] ?? 0);
  return m;
}

/**
 * Builds the 65536-entry pressure text LUT strictly from the recording-time calibration snapshot.
 * Blank rules: no calibration / <2 valid points, non-valid R16 code, 0 ohm, resistance outside the
 * recorded range (with 1e-12 tolerance in conductance space) -> blank.
 */
export class PressureModel {
  readonly summary: Record<string, unknown>;
  present = false;
  method: 'linear' | 'pchip' = 'pchip';
  reason = 'no_calibration';
  readonly text: string[] = new Array<string>(65536).fill('');

  constructor(snapshot: unknown, options: { method?: string | null } = {}) {
    this.summary = calibrationSummary(snapshot);
    this.method = normalizeMethod(options.method ?? 'pchip');
    this.build(snapshot, options.method);
  }

  private build(snapshot: unknown, methodOverride: string | null | undefined): void {
    if (!snapshot || typeof snapshot !== 'object' || Object.keys(snapshot as object).length === 0) return;
    const snap = snapshot as CalibrationSnapshotLike;
    const rawPts: CalibrationPoint[] = [];
    if (Array.isArray(snap.points)) {
      for (const item of snap.points) {
        if (Array.isArray(item) && item.length >= 2) {
          const r = Number(item[0]);
          const p = Number(item[1]);
          if (Number.isFinite(r) && Number.isFinite(p) && r > 0) rawPts.push({ r, p });
        }
      }
    }
    if (rawPts.length < 2) {
      this.reason = 'invalid_calibration';
      return;
    }
    const method = normalizeMethod(methodOverride !== undefined && methodOverride !== null ? methodOverride : snap.method);
    let xs: number[];
    let ys: number[];
    let slopes: number[] | null = null;
    try {
      rawPts.sort((a, b) => 1 / a.r - 1 / b.r);
      xs = rawPts.map((p) => 1 / p.r);
      ys = rawPts.map((p) => p.p);
      for (let i = 0; i < xs.length - 1; i++) {
        if (!((xs[i + 1] ?? 0) > (xs[i] ?? 0))) throw new CsvExportError('invalid_calibration', 'duplicate conductance');
      }
      if (method === 'pchip') slopes = pchipSlopes(xs, ys);
    } catch {
      this.reason = 'invalid_calibration';
      return;
    }
    this.method = method;
    this.present = true;
    this.reason = '';
    const x0 = xs[0] ?? 0;
    const xLast = xs[xs.length - 1] ?? 0;
    const last = xs.length - 2;
    for (let code = 0; code <= R16_MAX_CODE; code++) {
      const ohm = decodeOhms(code);
      if (!(ohm > 0)) continue;
      const g = 1 / ohm;
      if (g < x0 * (1 - 1e-12) || g > xLast * (1 + 1e-12)) continue;
      let v = Number.NaN;
      if (method === 'linear') {
        // np.interp semantics: clamp at endpoints, linear interpolation between bracketing nodes.
        if (g <= x0) v = ys[0] ?? Number.NaN;
        else if (g >= xLast) v = ys[ys.length - 1] ?? Number.NaN;
        else {
          let lo = 0;
          let hi = xs.length - 1;
          while (hi - lo > 1) {
            const mid = (lo + hi) >> 1;
            if ((xs[mid] ?? 0) <= g) lo = mid; else hi = mid;
          }
          const xLo = xs[lo] ?? 0;
          const xHi = xs[lo + 1] ?? 0;
          const yLo = ys[lo] ?? 0;
          const yHi = ys[lo + 1] ?? 0;
          v = (yHi - yLo) / (xHi - xLo) * (g - xLo) + yLo;
        }
      } else {
        let i = upperBound(xs, g) - 1;
        i = Math.max(0, Math.min(i, last));
        const xi = xs[i] ?? 0;
        const xi1 = xs[i + 1] ?? 0;
        const h = xi1 - xi;
        const t = (g - xi) / h;
        const t2 = t * t;
        const t3 = t2 * t;
        const h00 = 2 * t3 - 3 * t2 + 1;
        const h10 = t3 - 2 * t2 + t;
        const h01 = -2 * t3 + 3 * t2;
        const h11 = t3 - t2;
        v = h00 * (ys[i] ?? 0) + h10 * h * (slopes?.[i] ?? 0) + h01 * (ys[i + 1] ?? 0) + h11 * h * (slopes?.[i + 1] ?? 0);
      }
      if (Number.isFinite(v)) this.text[code] = formatPressure(v);
    }
  }

  metadata(): Record<string, unknown> {
    return {
      calibration_present: this.present,
      sensor_id: this.summary.sensor_id ?? '',
      version: this.summary.version ?? '',
      method: this.method,
      unit: 'kPa',
      decimals: 6,
      source: 'recording-time calibration snapshot in the source manifest; never the current library',
      blank_rules: [
        'no calibration snapshot or fewer than 2 valid points -> blank',
        'invalid/reserved/saturated/over-range R16 code -> blank',
        'decoded resistance outside the recorded calibration resistance range (or 0 ohm) -> blank',
      ],
      reason: this.reason,
    };
  }
}

/** Upper bound index: first position with xs[i] > value (desktop np.searchsorted(side="right")). */
function upperBound(xs: number[], value: number): number {
  let lo = 0;
  let hi = xs.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if ((xs[mid] ?? 0) <= value) lo = mid + 1; else hi = mid;
  }
  return lo;
}
