// Pressure conversion on G = 1/R with monotone PCHIP / piecewise linear interpolation.
// ZH: 基于 G=1/R 的压力换算：单调 PCHIP 与分段线性，算法/端点行为与桌面 calibration.py 一致。
//     - 曲线点存储单位 Ω/kPa；支持 Ω/MΩ/mΩ 输入与 kPa/MPa/mPa 显示换算（歧义单位拒绝）；
//     - 只对质量码 ok 的有效测点给出压力；越界/超范围/未知质量/无效电阻保留原始电阻与质量，不捏造压力；
//     - 记录实测覆盖范围与 0–1 MPa 覆盖/未覆盖区间；
//     - 无载基线、线阻、路径参数只记录不参与换算（未验证线阻绝不扣减）；临时调零只作用于派生压力；
//     - FWD/REV 是帧扫描方向，load/unload 是曲线方向：两者与换算互相独立，绝不据此换向/重排。

import { SensorValidationError } from './errors';
import { coverageSummary, normalizePoints, type CoverageSummary } from './points';
import { applyTareToPressure, tareOffsetFor, type TarePoint } from './tare';
import {
  BASIS_LEGACY,
  QUALITY_CODES as R16_QUALITY_CODES,
  type CurveDirection,
  type ExternalPath,
  type FrameDirection,
  type PathStatus,
  type Point,
  type ResistanceBasis,
  type SensorDevice,
  type SensorRevision,
  type TemporaryTare,
} from './types';
import { resolveUnit } from './units';

export type PressureReason = 'ok' | 'invalid_resistance' | 'out_of_range' | 'not_covered' | 'invalid_curve' | 'no_curve' | 'resistance_only';
export type PressureQualityCode = (typeof R16_QUALITY_CODES)[number];
export const PRESSURE_QUALITY_CODES = R16_QUALITY_CODES;

export interface PressureCurve {
  points: Point[];
  method: 'pchip' | 'linear';
}

export type PressureCurveInput =
  | SensorRevision
  | { points: readonly Point[]; method?: string }
  | readonly Point[]
  | null
  | undefined;

export interface PreparedPressureCurve {
  points: Point[];
  method: 'pchip' | 'linear';
  xs: number[];
  ys: number[];
  slopes: number[] | null;
}

export interface PressureOptions {
  method?: string;
  /** ZH: 测量电阻单位（默认 Ω；支持 Ω/kΩ/MΩ/mΩ 等，歧义/不支持抛 UnitError）。 EN: Measured resistance unit (default Ω; Ω/kΩ/MΩ/mΩ etc.; ambiguity throws UnitError). */
  resistanceUnit?: string;
  /** ZH: 帧扫描方向；仅校验并记录，绝不改变换算。 EN: Frame scan direction; validated but never changes conversion. */
  frameDirection?: FrameDirection | string | number | null;
  frame_direction?: FrameDirection | string | number | null;
  /** ZH: 临时调零（仅 applyTare=true 时作用于派生压力）。 EN: Temporary tare (applied to derived pressure only when applyTare=true). */
  tare?: TemporaryTare | null;
  applyTare?: boolean;
  apply_tare?: boolean;
  point?: TarePoint;
}

export interface PressureResult {
  pressure_kpa: number | null;
  raw_curve_pressure_kpa: number | null;
  reason: PressureReason;
  tare_applied: boolean;
  tare_offset_kpa: number;
  correction_applied: false;
}

/** ZH: FWD/REV 帧方向（与 load/unload 曲线方向分离）；与 wiring_gesture.direction_code 相同：REV/2/REVERSE -> REV，其余 FWD。 EN: Frame direction (separate from load/unload); same normalization as wiring_gesture.direction_code. */
export function frameDirectionCode(value: unknown): 1 | 2 {
  if (typeof value === 'string') {
    const text = value.trim().toUpperCase();
    if (text === 'REV' || text === '2' || text === 'REVERSE') return 2;
    return 1;
  }
  const n = Number(value);
  return Number.isFinite(n) && Math.trunc(n) === 2 ? 2 : 1;
}

export function normalizeFrameDirection(value: unknown): FrameDirection {
  return frameDirectionCode(value) === 2 ? 'REV' : 'FWD';
}

function normalizeCurveMethod(method: unknown): 'pchip' | 'linear' {
  if (method === null || method === undefined || method === '') return 'pchip';
  const text = String(method).trim().toLowerCase();
  if (text === 'pchip' || text === 'linear') return text;
  throw new SensorValidationError('unknown_method', 'Unknown interpolation method: ' + String(method));
}

/**
 * ZH: 由修订/曲线输入（或裸点数组）准备 xs=1/R、ys=P 与 PCHIP 斜率（非法曲线抛错）。
 * EN: Prepare xs=1/R, ys=P and PCHIP slopes from a revision/curve input or a raw point array (invalid curve throws).
 */
export function preparePressureCurve(input: PressureCurveInput, methodOverride?: string): PreparedPressureCurve {
  if (input === null || input === undefined) throw new SensorValidationError('invalid_curve', 'No curve supplied');
  const rawPoints: unknown = Array.isArray(input) ? input : (input as { points?: unknown }).points;
  const rawMethod: unknown = methodOverride !== undefined ? methodOverride : (Array.isArray(input) ? undefined : (input as { method?: unknown }).method);
  const points = normalizePoints(rawPoints, 'curve.points');
  const method = normalizeCurveMethod(rawMethod);
  const xs: number[] = [];
  const ys: number[] = [];
  for (const [r, p] of points) {
    xs.push(1.0 / r);
    ys.push(p);
  }
  const slopes = method === 'pchip' ? pchipSlopes(xs, ys) : null;
  return { points, method, xs, ys, slopes };
}

/**
 * ZH: PCHIP 斜率（逐行对应桌面 _pchip_slopes：加权调和平均内部斜率 + Fritsch-Carlson 端点限制）。
 * EN: PCHIP slopes (line-for-line port of desktop _pchip_slopes: weighted harmonic mean interior + Fritsch-Carlson end limiting).
 */
export function pchipSlopes(xs: readonly number[], ys: readonly number[]): number[] {
  const n = xs.length;
  if (n < 2 || ys.length !== n) throw new SensorValidationError('invalid_curve', 'PCHIP requires at least 2 points');
  const h: number[] = [];
  for (let i = 0; i < n - 1; i++) {
    const hi = xs[i + 1]! - xs[i]!;
    if (!(hi > 0)) throw new SensorValidationError('invalid_curve', 'Curve nodes must be strictly increasing');
    h.push(hi);
  }
  const d: number[] = [];
  for (let i = 0; i < n - 1; i++) d.push((ys[i + 1]! - ys[i]!) / h[i]!);
  const m = new Array<number>(n).fill(0);
  if (n === 2) {
    m[0] = d[0]!;
    m[1] = d[0]!;
    return m;
  }
  for (let i = 1; i < n - 1; i++) {
    if (d[i - 1]! * d[i]! <= 0) {
      m[i] = 0.0;
    } else {
      const w1 = 2 * h[i]! + h[i - 1]!;
      const w2 = h[i]! + 2 * h[i - 1]!;
      m[i] = (w1 + w2) / (w1 / d[i - 1]! + w2 / d[i]!);
    }
  }
  const end = (h0: number, h1: number, d0: number, d1: number): number => {
    const mm = ((2 * h0 + h1) * d0 - h0 * d1) / (h0 + h1);
    if (mm * d0 <= 0) return 0.0;
    if (d0 * d1 <= 0 && Math.abs(mm) > 3 * Math.abs(d0)) return 3 * d0;
    return mm;
  };
  m[0] = end(h[0]!, h[1]!, d[0]!, d[1]!);
  m[n - 1] = end(h[n - 2]!, h[n - 3]!, d[n - 2]!, d[n - 3]!);
  return m;
}

function upperBound(xs: readonly number[], q: number): number {
  // ZH: 对应 np.searchsorted(xs, q, side="right")。 EN: Equivalent to np.searchsorted(xs, q, side="right").
  let lo = 0;
  let hi = xs.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (xs[mid]! <= q) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

function pchipEvalPrepared(xs: readonly number[], ys: readonly number[], m: readonly number[], q: number): number | null {
  if (q < xs[0]! || q > xs[xs.length - 1]!) return null;
  let i = upperBound(xs, q) - 1;
  i = Math.max(0, Math.min(i, xs.length - 2));
  const h = xs[i + 1]! - xs[i]!;
  const t = (q - xs[i]!) / h;
  const t2 = Math.pow(t, 2);
  const t3 = Math.pow(t, 3);
  const h00 = 2 * t3 - 3 * t2 + 1;
  const h10 = t3 - 2 * t2 + t;
  const h01 = -2 * t3 + 3 * t2;
  const h11 = t3 - t2;
  return h00 * ys[i]! + h10 * h * m[i]! + h01 * ys[i + 1]! + h11 * h * m[i + 1]!;
}

/** ZH: 标量单调三次 Hermite 插值（对应桌面 pchip_value）；超范围返回 null。 EN: Scalar monotone cubic Hermite interpolation (desktop pchip_value); null outside range. */
export function pchipValue(xs: readonly number[], ys: readonly number[], q: number): number | null {
  const m = pchipSlopes(xs, ys);
  return pchipEvalPrepared(xs, ys, m, q);
}

/** ZH: 分段线性插值（对应桌面 linear_value / np.interp）；超范围返回 null。 EN: Piecewise linear interpolation (desktop linear_value / np.interp); null outside range. */
export function linearValue(xs: readonly number[], ys: readonly number[], q: number): number | null {
  if (xs.length < 2 || xs.length !== ys.length) throw new SensorValidationError('invalid_curve', 'Linear interpolation requires at least 2 points');
  if (q < xs[0]! || q > xs[xs.length - 1]!) return null;
  if (q === xs[xs.length - 1]!) return ys[ys.length - 1]!;
  if (q === xs[0]!) return ys[0]!;
  let i = upperBound(xs, q) - 1;
  i = Math.max(0, Math.min(i, xs.length - 2));
  const slope = (ys[i + 1]! - ys[i]!) / (xs[i + 1]! - xs[i]!);
  return slope * (q - xs[i]!) + ys[i]!;
}

interface EvalResult { value: number | null; reason: PressureReason }

function evaluatePrepared(prep: PreparedPressureCurve, g: number): EvalResult {
  const xs = prep.xs;
  const last = xs.length - 1;
  // ZH: 与桌面 pressure_for_resistance 相同的 1e-12 相对端点容差；容差内但插值仍越界时返回 not_covered。 EN: same 1e-12 relative endpoint tolerance as desktop; interpolation may still return null -> not_covered.
  if (g < xs[0]! * (1 - 1e-12) || g > xs[last]! * (1 + 1e-12)) return { value: null, reason: 'out_of_range' };
  let value: number | null;
  if (prep.method === 'linear') value = linearValue(xs, prep.ys, g);
  else value = pchipEvalPrepared(xs, prep.ys, prep.slopes!, g);
  if (value === null) return { value: null, reason: 'not_covered' };
  if (!Number.isFinite(value)) return { value: null, reason: 'invalid_curve' };
  return { value, reason: 'ok' };
}

function unavailablePressure(reason: PressureReason): PressureResult {
  return { pressure_kpa: null, raw_curve_pressure_kpa: null, reason, tare_applied: false, tare_offset_kpa: 0, correction_applied: false };
}

/**
 * ZH: 单电阻 -> 压力（kPa），使用 G=1/R 的 PCHIP 或 linear；越界/无效返回 null 与原因，绝不外推。
 *     返回 raw_curve_pressure_kpa 为原始曲线压力（CSV/录制口径）；applyTare=true 时 pressure_kpa 才减去临时调零偏移。
 * EN: Convert one resistance to pressure (kPa) using G=1/R PCHIP or linear; out-of-range/invalid returns null with reason,
 *     never extrapolates. raw_curve_pressure_kpa is the raw curve pressure (CSV/recording); pressure_kpa only applies tare when applyTare=true.
 */
export function pressureForResistance(curve: PressureCurveInput, resistance: number, options: PressureOptions = {}): PressureResult {
  // ZH: 先校验单位/帧方向（配置错误直接抛错），不依赖测点是否合格。 EN: Validate unit/frame direction first (config errors throw), independent of data quality.
  const rDet = resolveUnit(options.resistanceUnit ?? 'Ω', 'resistance');
  if (options.frameDirection !== undefined || options.frame_direction !== undefined) {
    normalizeFrameDirection(options.frameDirection ?? options.frame_direction);
  }
  if (curve === null || curve === undefined) return unavailablePressure('no_curve');
  const prep = preparePressureCurve(curve, options.method);
  if (typeof resistance !== 'number' || !Number.isFinite(resistance) || resistance <= 0) return unavailablePressure('invalid_resistance');
  const rOhm = resistance * rDet.scale;
  if (!(rOhm > 0) || !Number.isFinite(rOhm)) return unavailablePressure('invalid_resistance');
  const g = 1.0 / rOhm;
  const evalRes = evaluatePrepared(prep, g);
  if (evalRes.value === null) return unavailablePressure(evalRes.reason);
  const rawPressure = evalRes.value;
  let pressure = rawPressure;
  let tareOffset = 0;
  let tareApplied = false;
  const applyTare = options.applyTare === true || options.apply_tare === true;
  if (applyTare && options.tare) {
    tareOffset = tareOffsetFor(options.tare, options.point);
    if (tareOffset) {
      pressure = rawPressure - tareOffset;
      tareApplied = true;
    }
  }
  return {
    pressure_kpa: pressure,
    raw_curve_pressure_kpa: rawPressure,
    reason: 'ok',
    tare_applied: tareApplied,
    tare_offset_kpa: tareApplied ? tareOffset : 0,
    correction_applied: false,
  };
}

export interface DeviceCurveLookup {
  curve: SensorRevision | null;
  reason: 'ok' | 'resistance_only' | 'revision_not_found';
  revision_id: string;
}

/** ZH: 按器件/修订引用查找精确修订（不替换成最新版）；仅电阻器件返回 resistance_only，无压力。 EN: Resolve an exact revision reference (never substitutes the latest); resistance-only devices return resistance_only and no pressure. */
export function curveForDevice(device: SensorDevice, revisionId?: string | null): DeviceCurveLookup {
  if (device.revisions.length === 0) return { curve: null, reason: 'resistance_only', revision_id: '' };
  if (revisionId !== undefined && revisionId !== null && revisionId !== '') {
    const rev = device.revisions.find((r) => r.revision_id === revisionId);
    if (!rev) return { curve: null, reason: 'revision_not_found', revision_id: String(revisionId) };
    return { curve: rev, reason: 'ok', revision_id: rev.revision_id };
  }
  const rev = device.revisions.find((r) => r.revision_id === device.default_revision_id) ?? device.revisions[0]!;
  return { curve: rev, reason: 'ok', revision_id: rev.revision_id };
}

/** ZH: 器件/修订单点预估（对应桌面 estimate_pressure）；精确修订引用，找不到抛错，仅电阻返回 resistance_only。 EN: Single-point estimate for a device/revision (desktop estimate_pressure); exact revision reference, throws when missing, resistance-only returns resistance_only. */
export function estimatePressure(
  device: SensorDevice,
  revisionIdOrRevision: string | SensorRevision | null | undefined,
  resistance: number,
  options: PressureOptions = {},
): PressureResult {
  if (revisionIdOrRevision !== null && revisionIdOrRevision !== undefined && typeof revisionIdOrRevision === 'object') {
    return pressureForResistance(revisionIdOrRevision, resistance, options);
  }
  const lookup = curveForDevice(device, revisionIdOrRevision ?? undefined);
  if (lookup.curve === null) {
    if (lookup.reason === 'revision_not_found') {
      throw new SensorValidationError('revision_not_found', 'Revision not found: ' + lookup.revision_id);
    }
    return unavailablePressure('resistance_only');
  }
  return pressureForResistance(lookup.curve, resistance, options);
}

// ---------------------------------------------------------------------------
// Measurements with quality codes | ZH: 带质量码的测点批量换算
// ---------------------------------------------------------------------------
export interface MeasurementInput {
  resistance_ohm?: number | null;
  quality?: string | null;
  point?: TarePoint;
}

export type MeasurementStatus = 'ok' | 'excluded_quality' | 'invalid_resistance' | 'out_of_range' | 'not_covered' | 'invalid_curve' | 'no_curve';

export interface PressureMeasurementResult {
  index: number;
  /** ZH: 原始电阻（保留输入值，按输入单位；默认 Ω）。 EN: Raw resistance preserved (in input unit; default Ω). */
  resistance_ohm: number | null;
  /** ZH: 换算为 Ω 的值（仅当原始电阻有限）。 EN: Resistance converted to Ω when raw resistance is finite. */
  resistance_converted_ohm: number | null;
  quality: string;
  quality_valid: boolean;
  pressure_kpa: number | null;
  raw_curve_pressure_kpa: number | null;
  status: MeasurementStatus;
  reason: PressureReason | 'excluded_quality' | 'unknown_quality';
  tare_applied: boolean;
  tare_offset_kpa: number;
  correction_applied: false;
}

export interface BatchPressureOptions extends Omit<PressureOptions, 'point'> {
  nominalKpa?: [number, number];
}

export interface BatchPressureResult {
  results: PressureMeasurementResult[];
  total: number;
  produced: number;
  quality_ok: number;
  excluded_quality: number;
  unknown_quality: number;
  invalid_resistance: number;
  out_of_range: number;
  not_covered: number;
  invalid_curve: number;
  no_curve: number;
  measured_pressure_kpa: [number, number] | null;
  nominal_pressure_kpa: [number, number];
  covered_pressure_kpa: [number, number] | null;
  uncovered_pressure_kpa: Array<[number, number]>;
  /** ZH: 曲线本身相对标称范围的静态覆盖（不是本批测点实测）；仅当曲线可用。 EN: Static curve coverage vs nominal range (not the batch's measured coverage); only when curve available. */
  curve_coverage: CoverageSummary | null;
}

function isKnownQuality(code: string): code is PressureQualityCode {
  return (PRESSURE_QUALITY_CODES as readonly string[]).includes(code);
}

function rangeCoverage(pmin: number, pmax: number, nominal: [number, number]): { covered: [number, number] | null; uncovered: Array<[number, number]> } {
  const [loN, hiN] = nominal;
  const cLo = Math.max(loN, pmin);
  const cHi = Math.min(hiN, pmax);
  const covered: [number, number] | null = cLo <= cHi ? [cLo, cHi] : null;
  const uncovered: Array<[number, number]> = [];
  if (pmin > loN) uncovered.push([loN, Math.min(pmin, hiN)]);
  if (pmax < hiN) uncovered.push([Math.max(pmax, loN), hiN]);
  return { covered, uncovered };
}

/**
 * ZH: 批量把带质量码的测点转换为压力：仅 ok 质量参与；reserved/saturated/over_range/invalid 与未知/缺失质量码
 *     一律排除并保留原始电阻与质量；越界/未覆盖返回空压力与原因；统计实测压力覆盖。无载/线阻/路径不参与换算。
 * EN: Batch-convert measurements with quality codes. Only quality 'ok' is converted; reserved/saturated/over_range/invalid
 *     and unknown/missing codes are excluded with raw resistance/quality preserved; out-of-range/uncovered yield no pressure
 *     and a reason; tracks measured pressure coverage. Baseline/line R/path are never applied here.
 */
export function convertMeasurements(
  curve: PressureCurveInput,
  measurements: readonly MeasurementInput[],
  options: BatchPressureOptions = {},
): BatchPressureResult {
  const rDet = resolveUnit(options.resistanceUnit ?? 'Ω', 'resistance');
  if (options.frameDirection !== undefined || options.frame_direction !== undefined) {
    normalizeFrameDirection(options.frameDirection ?? options.frame_direction);
  }
  const prep = curve === null || curve === undefined ? null : preparePressureCurve(curve, options.method);
  const nominal: [number, number] = options.nominalKpa !== undefined && options.nominalKpa.length === 2 && options.nominalKpa.every((x) => typeof x === 'number' && Number.isFinite(x))
    ? [options.nominalKpa[0], options.nominalKpa[1]]
    : [0, 1000];
  const applyTare = options.applyTare === true || options.apply_tare === true;
  const results: PressureMeasurementResult[] = [];
  const counts = { produced: 0, quality_ok: 0, excluded_quality: 0, unknown_quality: 0, invalid_resistance: 0, out_of_range: 0, not_covered: 0, invalid_curve: 0, no_curve: 0 };
  let pmin = Infinity;
  let pmax = -Infinity;
  for (let index = 0; index < measurements.length; index++) {
    const m = measurements[index] ?? {};
    const qualityRaw = m.quality;
    const quality = typeof qualityRaw === 'string' ? qualityRaw : qualityRaw === null || qualityRaw === undefined ? '' : String(qualityRaw);
    const qualityOk = quality === 'ok';
    const qualityValid = isKnownQuality(quality);
    const rawR = typeof m.resistance_ohm === 'number' && Number.isFinite(m.resistance_ohm) ? m.resistance_ohm : null;
    const convertedR = rawR === null ? null : rawR * rDet.scale;
    const base: Omit<PressureMeasurementResult, 'pressure_kpa' | 'raw_curve_pressure_kpa' | 'status' | 'reason' | 'tare_applied' | 'tare_offset_kpa'> = {
      index,
      resistance_ohm: rawR,
      resistance_converted_ohm: convertedR,
      quality,
      quality_valid: qualityValid,
      correction_applied: false,
    };
    const push = (pressure: number | null, rawPressure: number | null, status: MeasurementStatus, reason: PressureMeasurementResult['reason'], tareApplied = false, tareOffset = 0): void => {
      results.push({ ...base, pressure_kpa: pressure, raw_curve_pressure_kpa: rawPressure, status, reason, tare_applied: tareApplied, tare_offset_kpa: tareOffset });
    };
    if (!qualityOk) {
      if (qualityValid) counts.excluded_quality++;
      else counts.unknown_quality++;
      push(null, null, 'excluded_quality', qualityValid ? 'excluded_quality' : 'unknown_quality');
      continue;
    }
    counts.quality_ok++;
    if (convertedR === null || convertedR <= 0) {
      counts.invalid_resistance++;
      push(null, null, 'invalid_resistance', 'invalid_resistance');
      continue;
    }
    if (prep === null) {
      counts.no_curve++;
      push(null, null, 'no_curve', 'no_curve');
      continue;
    }
    const evalRes = evaluatePrepared(prep, 1.0 / convertedR);
    if (evalRes.value === null) {
      if (evalRes.reason === 'out_of_range') counts.out_of_range++;
      else if (evalRes.reason === 'not_covered') counts.not_covered++;
      else counts.invalid_curve++;
      const status: MeasurementStatus = evalRes.reason === 'invalid_curve' ? 'invalid_curve' : evalRes.reason === 'out_of_range' ? 'out_of_range' : 'not_covered';
      push(null, null, status, evalRes.reason);
      continue;
    }
    const rawPressure = evalRes.value;
    let pressure = rawPressure;
    let tareOffset = 0;
    let tareApplied = false;
    if (applyTare && options.tare) {
      tareOffset = tareOffsetFor(options.tare, m.point);
      if (tareOffset) {
        pressure = rawPressure - tareOffset;
        tareApplied = true;
      }
    }
    counts.produced++;
    if (pressure < pmin) pmin = pressure;
    if (pressure > pmax) pmax = pressure;
    push(pressure, rawPressure, 'ok', 'ok', tareApplied, tareApplied ? tareOffset : 0);
  }
  const measuredRange: [number, number] | null = counts.produced > 0 ? [pmin, pmax] : null;
  const cover = measuredRange === null ? { covered: null, uncovered: [] as Array<[number, number]> } : rangeCoverage(measuredRange[0], measuredRange[1], nominal);
  return {
    results,
    total: measurements.length,
    produced: counts.produced,
    quality_ok: counts.quality_ok,
    excluded_quality: counts.excluded_quality,
    unknown_quality: counts.unknown_quality,
    invalid_resistance: counts.invalid_resistance,
    out_of_range: counts.out_of_range,
    not_covered: counts.not_covered,
    invalid_curve: counts.invalid_curve,
    no_curve: counts.no_curve,
    measured_pressure_kpa: measuredRange,
    nominal_pressure_kpa: nominal,
    covered_pressure_kpa: cover.covered,
    uncovered_pressure_kpa: cover.uncovered,
    curve_coverage: prep === null ? null : coverageSummary(prep.points, nominal),
  };
}

// ---------------------------------------------------------------------------
// Correction data visibility (record only; never subtracted) | ZH: 校正资料仅展示
// ---------------------------------------------------------------------------
export interface CorrectionState {
  raw_resistance_unmodified: true;
  line_resistance_subtracted: false;
  zero_load_subtracted: false;
  compensation_enabled: boolean;
  zero_load_recorded: boolean;
  zero_load_active_version_id: string;
  line_resistance_recorded: boolean;
  line_resistance_row_count: number;
  line_resistance_col_count: number;
  path_status: PathStatus | null;
  path_equivalent_series_ohm: number | null;
  curve_basis: ResistanceBasis | null;
  combo_id: string | null;
  note: string;
}

/**
 * ZH: 汇总无载 R0、行列线阻、外部路径与补偿开关的记录状态；明确它们都未参与压力换算（未验证的线阻模型不启用）。
 * EN: Summarize recorded R0, line resistances, external path and compensation; states explicitly that none are applied to pressure conversion.
 */
export function describeCorrectionState(device: SensorDevice, comboId?: string | null): CorrectionState {
  const combo = comboId ? device.combos.find((c) => c.combo_id === comboId) ?? null : device.combos[0] ?? null;
  const path: ExternalPath | null = combo ? combo.path : null;
  return {
    raw_resistance_unmodified: true,
    line_resistance_subtracted: false,
    zero_load_subtracted: false,
    compensation_enabled: combo ? combo.compensation.enabled : false,
    zero_load_recorded: Boolean(device.zero_load && device.zero_load.versions.length > 0),
    zero_load_active_version_id: device.zero_load?.active_version_id ?? '',
    line_resistance_recorded: device.line_resistances !== null,
    line_resistance_row_count: device.line_resistances?.rows.length ?? 0,
    line_resistance_col_count: device.line_resistances?.cols.length ?? 0,
    path_status: path ? path.status : null,
    path_equivalent_series_ohm: path ? path.equivalent_series_ohm : null,
    curve_basis: combo ? combo.curve_basis : null,
    combo_id: combo ? combo.combo_id : null,
    note: 'R0 baseline, line resistances and external path are recorded only; pressure uses raw resistance and the frozen curve. Temporary tare affects derived pressure only.',
  };
}

/** ZH: 便捷：当前曲线方向（load/unload）与帧方向（FWD/REV）是不同概念；此函数仅返回稳定枚举，不影响换算。 EN: Curve direction helper; distinct from frame direction and never affects conversion. */
export function curveDirectionOf(curve: { direction_code?: CurveDirection } | null | undefined): CurveDirection {
  return curve?.direction_code ?? 'unspecified';
}
