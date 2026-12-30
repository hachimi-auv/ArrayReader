// Canonical curve points, Python-compatible digest and measured coverage.
// ZH: 规范化曲线点、与 Python 逐字节一致的摘要，以及实测覆盖范围。
//     摘要算法：按电导 G=1/R 升序（R 降序）排序并校验后，将点 [float(R), float(P)]
//     以 Python json.dumps(..., separators=(",", ":")) 的浮点文本拼成紧凑 JSON，
//     前置 "arrayreader.sensor.points.v1\n"，再做 SHA-256（纯 TS 实现）并加 "sha256:"。
// EN: Canonical points + Python-byte-identical digest. Sort by conductance G=1/R ascending,
//     validate duplicates/monotonicity, format floats with Python repr, compact JSON, prefix
//     "arrayreader.sensor.points.v1\n", SHA-256 (pure TS), prefix "sha256:".

import { SensorValidationError } from './errors';
import { pythonFloatRepr } from './json';
import { sha256Hex } from './sha256';
import { MAX_POINTS_PER_REVISION, type Point, type UsableRange } from './types';
import { resolveUnit } from './units';

export const POINTS_DIGEST_PREFIX = 'arrayreader.sensor.points.v1\n';

function num(value: unknown, path: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new SensorValidationError('point_not_number', 'Point coordinate must be a finite number', path);
  }
  return value;
}

/**
 * ZH: 校验并规范化点（对应桌面 sensor_library._parse_points）。接受 [R,P] 数组；R>0，
 *     有限数；按 G=1/R 升序排序；拒绝重复电阻（相对容差 1e-12）、重复压力与非单调压力。
 * EN: Validate and normalize points (desktop _parse_points). Accepts [R,P]; R>0 and finite;
 *     sorts by G=1/R ascending; rejects duplicate R (1e-12 relative), repeated P and non-monotone P.
 */
export function normalizePoints(raw: unknown, path = 'points'): Point[] {
  if (!Array.isArray(raw)) throw new SensorValidationError('points_not_list', 'points must be an array', path);
  if (raw.length > MAX_POINTS_PER_REVISION) {
    throw new SensorValidationError('too_many_points', 'Too many points: ' + raw.length + ' > ' + MAX_POINTS_PER_REVISION, path);
  }
  if (raw.length < 2) throw new SensorValidationError('too_few_points', 'At least 2 points are required, got ' + raw.length, path);
  const pts: Point[] = [];
  for (let i = 0; i < raw.length; i++) {
    const item = raw[i];
    const itemPath = path + '[' + i + ']';
    if (!Array.isArray(item) || item.length !== 2) {
      throw new SensorValidationError('bad_point_row', 'Point row must be [resistance_ohm, pressure_kpa]', itemPath);
    }
    const r = num(item[0], itemPath + '[0]');
    let p = num(item[1], itemPath + '[1]');
    if (r <= 0) throw new SensorValidationError('point_bad_resistance', 'Resistance must be > 0, got ' + r, itemPath + '[0]');
    if (p === 0) p = 0.0; // ZH: 归一 -0 为 0.0（与 Python p == 0 处理一致）。 EN: normalize -0 to 0.0 like Python.
    pts.push([r, p]);
  }
  // Python: pts.sort(key=lambda pair: 1.0 / pair[0]) | ZH: 与桌面一致按 1/R 排序。
  pts.sort((a, b) => 1.0 / a[0] - 1.0 / b[0]);
  for (let i = 1; i < pts.length; i++) {
    const prev = pts[i - 1]!;
    const cur = pts[i]!;
    if (Math.abs(cur[0] - prev[0]) <= 1e-12 * Math.max(1.0, Math.abs(cur[0]), Math.abs(prev[0]))) {
      throw new SensorValidationError('duplicate_resistance', 'Duplicate resistance near ' + cur[0], path);
    }
  }
  for (let i = 1; i < pts.length; i++) {
    if (pts[i]![1] === pts[i - 1]![1]) throw new SensorValidationError('pressure_repeated', 'Repeated pressure at sorted index ' + i, path);
  }
  let increasing = true;
  let decreasing = true;
  for (let i = 1; i < pts.length; i++) {
    if (!(pts[i]![1] > pts[i - 1]![1])) increasing = false;
    if (!(pts[i]![1] < pts[i - 1]![1])) decreasing = false;
  }
  if (!increasing && !decreasing) throw new SensorValidationError('pressure_not_monotonic', 'Pressure must be strictly monotone after sorting by G=1/R', path);
  return pts;
}

/**
 * ZH: 规范化点的 SHA-256 摘要（与名称/时间/单位标签无关，只覆盖规范化点）。
 * EN: SHA-256 digest of normalized points (independent of name/time/unit metadata).
 */
export function pointsDigest(points: unknown): string {
  const pts = normalizePoints(points);
  // ZH: 只含数字、逗号、方括号，ensure_ascii 无影响；每个 float 用 Python repr 文本。 EN: numbers only; each float uses Python repr text.
  let payload = '[';
  for (let i = 0; i < pts.length; i++) {
    const p = pts[i]!;
    if (i > 0) payload += ',';
    payload += '[' + pythonFloatRepr(p[0]) + ',' + pythonFloatRepr(p[1]) + ']';
  }
  payload += ']';
  return 'sha256:' + sha256Hex(POINTS_DIGEST_PREFIX + payload);
}

/** ZH: 规范化点的实测范围。 EN: Measured range of normalized points. */
export function usableRangeFor(points: readonly Point[]): UsableRange {
  let rmin = Infinity;
  let rmax = -Infinity;
  let pmin = Infinity;
  let pmax = -Infinity;
  for (const [r, p] of points) {
    if (r < rmin) rmin = r;
    if (r > rmax) rmax = r;
    if (p < pmin) pmin = p;
    if (p > pmax) pmax = p;
  }
  return {
    resistance_ohm: [rmin, rmax],
    pressure_kpa: [pmin, pmax],
  };
}

/** ZH: 与桌面 _ranges_equal 一致的宽松数值比较（相对容差 1e-9，允许额外键）。 EN: Same tolerant range comparison as desktop _ranges_equal (1e-9 relative tolerance, extra keys allowed). */
export function rangesEqual(given: unknown, expected: UsableRange): boolean {
  try {
    if (given === null || typeof given !== 'object' || Array.isArray(given)) return false;
    const g = given as Record<string, unknown>;
    const pairs: Array<[unknown, [number, number]]> = [
      [g['resistance_ohm'], expected.resistance_ohm],
      [g['pressure_kpa'], expected.pressure_kpa],
    ];
    for (const [a, b] of pairs) {
      if (!Array.isArray(a) || a.length !== 2) return false;
      for (let i = 0; i < 2; i++) {
        const x = a[i];
        const y = b[i]!;
        if (typeof x !== 'number' || !Number.isFinite(x)) return false;
        if (!Number.isFinite(y)) return false;
        if (Math.abs(x - y) > 1e-9 * Math.max(1.0, Math.abs(x), Math.abs(y))) return false;
      }
    }
    return Object.keys(g).length >= 2 && 'resistance_ohm' in g && 'pressure_kpa' in g;
  } catch {
    return false;
  }
}

export interface CoverageSummary {
  measured_resistance_ohm: [number, number];
  measured_pressure_kpa: [number, number];
  nominal_pressure_kpa: [number, number];
  covered_pressure_kpa: [number, number] | null;
  uncovered_pressure_kpa: Array<[number, number]>;
}

/**
 * ZH: 覆盖摘要：实测范围与标称 0–1000 kPa 下覆盖/未覆盖区间；不补造低压点或 1 MPa 固定阻值。
 * EN: Coverage summary: measured range plus covered/uncovered intervals within nominal 0–1000 kPa; never invents points or extrapolates.
 */
export function coverageSummary(pointsOrCurve: readonly Point[] | { points: readonly Point[] }, nominalKpa: readonly [number, number] = [0.0, 1000.0]): CoverageSummary {
  const points = Array.isArray(pointsOrCurve) ? pointsOrCurve : (pointsOrCurve as { points: readonly Point[] }).points;
  let loN = 0.0;
  let hiN = 1000.0;
  if (Array.isArray(nominalKpa) && nominalKpa.length >= 2) {
    const a = nominalKpa[0];
    const b = nominalKpa[1];
    if (typeof a === 'number' && typeof b === 'number' && Number.isFinite(a) && Number.isFinite(b)) {
      loN = a;
      hiN = b;
    }
  }
  const { resistance_ohm: [rmin, rmax], pressure_kpa: [pmin, pmax] } = usableRangeFor(points);
  const cLo = Math.max(loN, pmin);
  const cHi = Math.min(hiN, pmax);
  const covered: [number, number] | null = cLo <= cHi ? [cLo, cHi] : null;
  const uncovered: Array<[number, number]> = [];
  if (pmin > loN) uncovered.push([loN, Math.min(pmin, hiN)]);
  if (pmax < hiN) uncovered.push([Math.max(pmax, loN), hiN]);
  return {
    measured_resistance_ohm: [rmin, rmax],
    measured_pressure_kpa: [pmin, pmax],
    nominal_pressure_kpa: [loN, hiN],
    covered_pressure_kpa: covered,
    uncovered_pressure_kpa: uncovered,
  };
}

/**
 * ZH: 按输入单位换算原始点并规范化（歧义/不支持单位抛 UnitError）。
 * EN: Convert raw points from input units to Ω/kPa and normalize (ambiguous/unsupported units throw UnitError).
 */
export function convertPointsFromUnits(
  raw: unknown,
  resistanceUnit: string,
  pressureUnit: string,
  path = 'points',
): Point[] {
  if (!Array.isArray(raw)) throw new SensorValidationError('points_not_list', 'points must be an array', path);
  const rs = resolveUnit(resistanceUnit, 'resistance');
  const ps = resolveUnit(pressureUnit, 'pressure');
  const converted: unknown[] = [];
  for (let i = 0; i < raw.length; i++) {
    const item = raw[i];
    if (!Array.isArray(item) || item.length !== 2) continue; // let normalizePoints report the row error
    const r = item[0];
    const p = item[1];
    if (typeof r !== 'number' || typeof p !== 'number' || !Number.isFinite(r) || !Number.isFinite(p)) continue;
    converted.push([r * rs.scale, p * ps.scale]);
  }
  if (converted.length !== raw.length) return normalizePoints(raw, path);
  return normalizePoints(converted, path);
}

