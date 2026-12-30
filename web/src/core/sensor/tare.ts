// Temporary tare (zeroing) — pressure offsets only, never touches raw resistance/curve/line R/R0.
// ZH: 临时调零——只做压力偏移，绝不改原始电阻/曲线/线阻/R0，也不写设备。
//     移植自桌面 sensor_profiles.py 的 tare_inactive/normalize_tare/_tare_offset_for：
//     启用的 tare 必须显式确认无压力（explicit_no_pressure），策略字段不可绕过；
//     CSV/录制使用原曲线压力（apply_tare=false），界面显示才应用偏移。

import { SensorValidationError } from './errors';
import { resolveNow, type CoreOptions } from './ids';
import { isFiniteNumber, isPlainObject, pickExtras } from './types';
import {
  TARE_APPLIED_TO,
  TARE_SCHEMA,
  type ExtraFields,
  type TemporaryTare,
} from './types';

export type TarePoint = string | readonly [number, number] | { sensor_row?: number; sensor_col?: number; row?: number; col?: number } | null | undefined;

/** ZH: 传感器坐标/键归一为 R1C1 形式（对应桌面 _point_key）。 EN: Normalize a point key to R1C1 form (desktop _point_key). */
export function tarePointKey(point: TarePoint): string {
  if (point === null || point === undefined) return '';
  if (typeof point === 'string') return point.trim().toUpperCase();
  if (Array.isArray(point)) {
    if (point.length < 2) return '';
    return 'R' + String(Math.trunc(Number(point[0]))) + 'C' + String(Math.trunc(Number(point[1])));
  }
  if (typeof point === 'object') {
    const p = point as { sensor_row?: number; sensor_col?: number; row?: number; col?: number };
    const row = p.sensor_row ?? p.row;
    const col = p.sensor_col ?? p.col;
    if (row === undefined || col === undefined) return '';
    return 'R' + String(Math.trunc(Number(row))) + 'C' + String(Math.trunc(Number(col)));
  }
  return '';
}

/** ZH: 未启用临时调零的规范快照（对应桌面 tare_inactive）；绝不等于把 R0 当串联相减。 EN: Canonical inactive tare (desktop tare_inactive); never treats R0 as series subtraction. */
export function temporaryTareInactive(): TemporaryTare {
  return {
    schema: TARE_SCHEMA,
    active: false,
    scope: 'board_session',
    applied_to: TARE_APPLIED_TO,
    raw_resistance_unmodified: true,
    writes_device: false,
    line_resistance_subtracted: false,
    zero_load_touched: false,
    explicit_no_pressure: true,
    mode: 'none',
    source: '',
    pressure_offset_kpa: null,
    point_offsets_kpa: {},
    baseline_ohm: {},
    captured_utc: '',
    label: '',
    point_count: 0,
    invalid_count: 0,
    median_pressure_offset_kpa: null,
    note: '',
  };
}

function finiteOrNull(value: unknown): number | null {
  if (value === null || value === undefined || typeof value === 'boolean') return null;
  if (typeof value === 'number') return Number.isFinite(value) ? value : null;
  if (typeof value === 'string' && value.trim() !== '') {
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function median(values: number[]): number {
  const sorted = [...values].sort((a, b) => a - b);
  const n = sorted.length;
  if (n === 0) return 0;
  if (n % 2 === 1) return sorted[(n - 1) / 2]!;
  return (sorted[n / 2 - 1]! + sorted[n / 2]!) / 2;
}

/**
 * ZH: 规范化临时调零文档（桌面 normalize_tare）。启用时必须显式确认无压力；只允许压力偏移
 *     （全局或逐点），不扣线阻、不写设备、不写 R0；违反策略直接抛错。
 * EN: Normalise a temporary tare document (desktop normalize_tare). Active tare requires explicit no-pressure
 *     confirmation; only pressure offsets allowed; never subtracts line R, writes the device or R0.
 */
export function normalizeTemporaryTare(raw: unknown, options: CoreOptions = {}): TemporaryTare {
  const base = temporaryTareInactive();
  if (!isPlainObject(raw)) return base;
  if (!raw['active']) return base;
  if (raw['explicit_no_pressure'] !== true) {
    throw new SensorValidationError('explicit_required', 'Temporary tare requires explicit_no_pressure=true', 'tare.explicit_no_pressure');
  }
  if (raw['writes_device'] === true || raw['line_resistance_subtracted'] === true || raw['zero_load_touched'] === true) {
    throw new SensorValidationError('tare_policy_invalid', 'Temporary tare must not write the device, subtract line resistance or touch R0', 'tare');
  }
  if (raw['raw_resistance_unmodified'] === false || String(raw['applied_to'] ?? TARE_APPLIED_TO) !== TARE_APPLIED_TO) {
    throw new SensorValidationError('tare_policy_invalid', 'Temporary tare may only be applied to derived pressure', 'tare');
  }
  let mode: 'manual' | 'current_frame' = String(raw['mode'] ?? 'manual').trim() === 'current_frame' ? 'current_frame' : 'manual';
  const offsetRaw = raw['pressure_offset_kpa'];
  let offset = 0.0;
  if (offsetRaw !== null && offsetRaw !== undefined) {
    const f = finiteOrNull(offsetRaw);
    if (f === null) throw new SensorValidationError('number_invalid', 'pressure_offset_kpa must be finite', 'tare.pressure_offset_kpa');
    offset = f;
  }
  const pointsIn = raw['point_offsets_kpa'] === null || raw['point_offsets_kpa'] === undefined || (isPlainObject(raw['point_offsets_kpa']) && Object.keys(raw['point_offsets_kpa'] as object).length === 0)
    ? {}
    : raw['point_offsets_kpa'];
  if (!isPlainObject(pointsIn)) throw new SensorValidationError('tare_invalid', 'point_offsets_kpa must be an object', 'tare.point_offsets_kpa');
  const points: Record<string, number> = {};
  for (const key of Object.keys(pointsIn)) {
    const k = tarePointKey(String(key));
    if (!k || !k.startsWith('R') || !k.includes('C')) throw new SensorValidationError('tare_invalid', 'Invalid point key: ' + String(key), 'tare.point_offsets_kpa');
    const num = finiteOrNull(pointsIn[key]);
    if (num === null) throw new SensorValidationError('tare_invalid', 'Invalid point offset for ' + k, 'tare.point_offsets_kpa');
    points[k] = num;
  }
  const baseIn = raw['baseline_ohm'] === null || raw['baseline_ohm'] === undefined || (isPlainObject(raw['baseline_ohm']) && Object.keys(raw['baseline_ohm'] as object).length === 0)
    ? {}
    : raw['baseline_ohm'];
  if (!isPlainObject(baseIn)) throw new SensorValidationError('tare_invalid', 'baseline_ohm must be an object', 'tare.baseline_ohm');
  const baseline: Record<string, number> = {};
  for (const key of Object.keys(baseIn)) {
    const k = tarePointKey(String(key));
    const num = finiteOrNull(baseIn[key]);
    if (!k || num === null || num < 0) throw new SensorValidationError('tare_invalid', 'Invalid baseline_ohm entry', 'tare.baseline_ohm');
    baseline[k] = num;
  }
  if (mode === 'current_frame' && Object.keys(points).length === 0) {
    throw new SensorValidationError('tare_invalid', 'current_frame tare requires per-point offsets', 'tare.point_offsets_kpa');
  }
  const values = Object.values(points);
  let medianOffset: number | null;
  if (values.length > 0) medianOffset = median(values);
  else medianOffset = offset;
  const stamp = String(raw['captured_utc'] ?? '').trim() || resolveNow(options);
  const source = String(raw['source'] ?? '').trim() || (mode === 'current_frame' ? 'current_frame_capture' : 'manual_entry');
  const invalidCountRaw = finiteOrNull(raw['invalid_count']);
  const invalidCount = Math.max(0, Math.trunc(invalidCountRaw ?? 0));
  const out: TemporaryTare = {
    schema: TARE_SCHEMA,
    active: true,
    scope: 'board_session',
    applied_to: TARE_APPLIED_TO,
    raw_resistance_unmodified: true,
    writes_device: false,
    line_resistance_subtracted: false,
    zero_load_touched: false,
    explicit_no_pressure: true,
    mode,
    source,
    pressure_offset_kpa: offset,
    point_offsets_kpa: points,
    baseline_ohm: baseline,
    captured_utc: stamp,
    label: String(raw['label'] ?? ''),
    point_count: values.length,
    invalid_count: invalidCount,
    median_pressure_offset_kpa: medianOffset,
    note: String(raw['note'] ?? ''),
  };
  void (pickExtras(raw, []) as ExtraFields);
  return out;
}

/** ZH: 取某测点的压力偏移（逐点优先，全局兜底；未启用/未命中返回 0）。 EN: Pressure offset for a point (per-point first, global fallback; 0 if inactive/no hit). */
export function tareOffsetFor(tare: TemporaryTare | null | undefined, point?: TarePoint): number {
  if (!tare || !tare.active) return 0.0;
  const key = point === null || point === undefined ? '' : tarePointKey(point);
  if (key && Object.prototype.hasOwnProperty.call(tare.point_offsets_kpa, key)) {
    const num = finiteOrNull(tare.point_offsets_kpa[key]);
    return num === null ? 0.0 : num;
  }
  const num = finiteOrNull(tare.pressure_offset_kpa);
  return num === null ? 0.0 : num;
}

/** ZH: 只对派生压力应用临时调零偏移；无压力（null/undefined）保持无压力，不捏造。 EN: Apply tare offset to derived pressure only; null pressure stays null (never fabricated). */
export function applyTareToPressure(rawPressureKpa: number | null | undefined, tare: TemporaryTare | null | undefined, point?: TarePoint): number | null {
  if (rawPressureKpa === null || rawPressureKpa === undefined || !isFiniteNumber(rawPressureKpa)) return null;
  const offset = tareOffsetFor(tare, point);
  return offset ? rawPressureKpa - offset : rawPressureKpa;
}

/** ZH: 校验冻结快照中的 tare 段（对应桌面 _tare_problem），返回错误码列表。 EN: Validate a tare section in a frozen snapshot (desktop _tare_problem); returns error codes. */
export function tareProblems(tare: unknown): string[] {
  const errs: string[] = [];
  if (tare === null || tare === undefined) return errs;
  if (!isPlainObject(tare)) return ['tare'];
  if (!tare['active']) return errs;
  if (tare['explicit_no_pressure'] !== true) errs.push('tare.explicit_no_pressure');
  if (tare['raw_resistance_unmodified'] !== true) errs.push('tare.raw_resistance_unmodified');
  if (String(tare['applied_to'] ?? '') !== TARE_APPLIED_TO) errs.push('tare.applied_to');
  if (tare['writes_device'] || tare['line_resistance_subtracted'] || tare['zero_load_touched']) errs.push('tare.policy');
  if (finiteOrNull(tare['pressure_offset_kpa'] ?? 0.0) === null) errs.push('tare.offset');
  const pts = tare['point_offsets_kpa'] ?? {};
  if (!isPlainObject(pts)) errs.push('tare.points');
  else {
    for (const v of Object.values(pts)) {
      if (finiteOrNull(v) === null) { errs.push('tare.points'); break; }
    }
  }
  const base = tare['baseline_ohm'] ?? {};
  if (!isPlainObject(base)) errs.push('tare.baseline');
  else {
    for (const v of Object.values(base)) {
      const n = finiteOrNull(v);
      if (n === null || n < 0) { errs.push('tare.baseline'); break; }
    }
  }
  return errs;
}
