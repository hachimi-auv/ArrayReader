import { describe, expect, it } from 'vitest';
import { createHash } from 'node:crypto';
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as S from '../../src/core/sensor';
import type { JsonObject, SensorDevice, SensorRevision, WiringMapping } from '../../src/core/sensor';

const FIXTURE_DIR = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../fixtures/sensor');
const FIXED = '2026-06-05T00:00:00Z';
const KNOWN_DIGEST = 'sha256:fece735b268446544c326a298bf61679103e75be8aa3e0656ebc49fd3450a9b1';
const KNOWN_POINTS: [number, number][] = [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]];

function readText(...parts: string[]): string {
  return readFileSync(path.join(FIXTURE_DIR, ...parts), 'utf8');
}
function readJson<T = any>(...parts: string[]): T {
  return JSON.parse(readText(...parts)) as T;
}
function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}
function expectClose(actual: number, expected: number, tol = 1e-9): void {
  expect(Number.isFinite(actual)).toBe(true);
  expect(Math.abs(actual - expected)).toBeLessThanOrEqual(tol * Math.max(1, Math.abs(actual), Math.abs(expected)));
}
function errorCode(fn: () => unknown): string {
  try {
    fn();
  } catch (err) {
    return String((err as { code?: string }).code ?? 'NO_CODE');
  }
  return 'NO_ERROR';
}
function frozen<T>(value: T): T {
  if (value !== null && typeof value === 'object') {
    for (const key of Object.keys(value as object)) frozen((value as Record<string, unknown>)[key]);
    Object.freeze(value);
  }
  return value;
}
function sampleNames(): string[] {
  return readdirSync(path.join(FIXTURE_DIR, 'samples'), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).sort();
}
const SAMPLE_FILES = ['desktop_export.json', 'desktop_library_device.json', 'web_export.json', 'desktop_reexport.json', 'web_reimport_export.json'];
const SAMPLE_EXPECTED_IDS: Record<string, string> = {
  sample_a_curve: '11111111-1111-4111-8111-111111111111',
  sample_b_resistance_only: '22222222-2222-4222-8222-222222222222',
  sample_c_line_resistance_multi_revision: '33333333-3333-4333-8333-333333333333',
  sample_9x9_subset: '44444444-4444-4444-8444-444444444444',
  sample_2x3_asymmetric: '55555555-5555-4555-8555-555555555555',
  sample_32x32_interleaved: '66666666-6666-4666-8666-666666666666',
  sample_old_version: '77777777-7777-4777-8777-777777777777',
};

// ===========================================================================
describe('SHA-256 and Python-compatible float/JSON formatting', () => {
  it('pure TS SHA-256 matches standard vectors and Node crypto', () => {
    expect(S.sha256Hex('')).toBe('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855');
    expect(S.sha256Hex('abc')).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
    expect(S.sha256Hex('abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq')).toBe('248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1');
    for (const text of ['', 'a', 'arrayreader.sensor.points.v1\n[]', 'Ω/kPa 合成 数据', 'x'.repeat(1000), 'y'.repeat(100000)]) {
      expect(S.sha256Hex(text)).toBe(createHash('sha256').update(text, 'utf8').digest('hex'));
    }
    const bytes = new Uint8Array([0, 1, 2, 250, 251, 252, 253, 254, 255]);
    expect(S.sha256Hex(bytes)).toBe(createHash('sha256').update(Buffer.from(bytes)).digest('hex'));
  });

  it('pythonFloatRepr matches Python repr for edge values', () => {
    const edges: Array<[number, string]> = [
      [500.0, '500.0'], [50.0, '50.0'], [1000.0, '1000.0'], [1e-5, '1e-05'], [1e-4, '0.0001'],
      [1e16, '1e+16'], [1e15, '1000000000000000.0'], [1e20, '1e+20'], [1.5e-7, '1.5e-07'],
      [0.30000000000000004, '0.30000000000000004'], [-0.0, '-0.0'], [0.0, '0.0'],
      [5e-324, '5e-324'], [1.7976931348623157e308, '1.7976931348623157e+308'],
      [1.2345678901234568e20, '1.2345678901234568e+20'], [0.00012345678901234567, '0.00012345678901234567'],
      [1234567890123456.0, '1234567890123456.0'], [10000000000000002.0, '1.0000000000000002e+16'],
    ];
    for (const [value, expected] of edges) expect(S.pythonFloatRepr(value)).toBe(expected);
    expect(() => S.pythonFloatRepr(Number.NaN)).toThrow();
    expect(() => S.pythonFloatRepr(Number.POSITIVE_INFINITY)).toThrow();
  });

  it('pythonFloatRepr matches all Python-generated float vectors', () => {
    const vectors = readJson<Array<{ value: number; repr: string }>>('vectors', 'python_float_repr_vectors.json');
    expect(vectors.length).toBeGreaterThan(600);
    let checked = 0;
    for (const row of vectors) {
      expect(S.pythonFloatRepr(row.value)).toBe(row.repr);
      checked++;
    }
    expect(checked).toBe(vectors.length);
  });

  it('pythonJsonStringify matches Python json.dumps sizing for representative metadata', () => {
    const value = { b: [1, 2.5, 'x'], a: { z: true, y: null }, c: '合成 "quoted" \\ path\nline' };
    // Python: json.dumps(value, ensure_ascii=False, sort_keys=True) default separators
    const py = JSON.stringify(value); // shape sanity only
    expect(py.length).toBeGreaterThan(0);
    expect(S.pythonJsonStringify(value, { sortKeys: true, ensureAscii: false, separators: 'default' })).toBe('{"a": {"y": null, "z": true}, "b": [1, 2.5, "x"], "c": "合成 \\"quoted\\" \\\\ path\\nline"}');
    expect(S.utf8ByteLength('合成')).toBe(6);
  });
});

// ===========================================================================
describe('Canonical points and points_digest', () => {
  it('matches the documented known vector', () => {
    expect(S.pointsDigest(KNOWN_POINTS)).toBe(KNOWN_DIGEST);
  });

  it('matches every Python-generated digest vector', () => {
    const vectors = readJson<{ known_vector: { points: number[][]; digest: string }; unit_converted_vector: { raw_points: number[][]; points: number[][]; digest: string; resistance_unit: string; pressure_unit: string }; digest_vectors: Array<{ name: string; points: number[][]; digest: string }>; invalid_points: Record<string, number[][]> }>('vectors', 'python_points_vectors.json');
    expect(vectors.known_vector.digest).toBe(KNOWN_DIGEST);
    expect(S.pointsDigest(vectors.known_vector.points)).toBe(vectors.known_vector.digest);
    for (const row of vectors.digest_vectors) {
      expect(S.pointsDigest(row.points), row.name).toBe(row.digest);
    }
    expect(S.pointsDigest(vectors.unit_converted_vector.points)).toBe(vectors.unit_converted_vector.digest);
    const converted = S.convertPointsFromUnits(vectors.unit_converted_vector.raw_points, vectors.unit_converted_vector.resistance_unit, vectors.unit_converted_vector.pressure_unit);
    expect(converted).toEqual(vectors.unit_converted_vector.points);
    expect(S.pointsDigest(converted)).toBe(KNOWN_DIGEST);
  });

  it('sorts by conductance G=1/R, is order-independent, and normalizes -0', () => {
    const reordered = S.normalizePoints([[2000.0, 1000.0], [100000.0, 50.0], [10000.0, 500.0]]);
    expect(reordered).toEqual(KNOWN_POINTS);
    expect(S.pointsDigest(reordered)).toBe(KNOWN_DIGEST);
    expect(S.pointsDigest([[2000.0, 1000.0], [10000.0, 500.0], [100000.0, 50.0]])).toBe(KNOWN_DIGEST);
    const negZero = S.normalizePoints([[10000.0, -0.0], [2000.0, 5.0]]);
    expect(negZero[0]![1]).toBe(0);
    expect(Object.is(negZero[0]![1], 0)).toBe(true);
    expect(negZero[1]![1]).toBe(5);
    const input = [[2000.0, 1000.0], [10000.0, 500.0], [100000.0, 50.0]];
    const before = JSON.stringify(input);
    S.normalizePoints(input);
    expect(JSON.stringify(input)).toBe(before);
  });

  it('rejects invalid points with specific codes', () => {
    expect(errorCode(() => S.pointsDigest([[10000.0, 0.0]]))).toBe('too_few_points');
    expect(errorCode(() => S.pointsDigest([[10000.0, 0.0], [10000.0, 100.0]]))).toBe('duplicate_resistance');
    expect(errorCode(() => S.pointsDigest([[100000.0, 500.0], [10000.0, 500.0]]))).toBe('pressure_repeated');
    expect(errorCode(() => S.pointsDigest([[100000.0, 50.0], [10000.0, 500.0], [2000.0, 100.0]]))).toBe('pressure_not_monotonic');
    expect(errorCode(() => S.pointsDigest([[0.0, 50.0], [10000.0, 500.0]]))).toBe('point_bad_resistance');
    expect(errorCode(() => S.pointsDigest([[-1.0, 50.0], [10000.0, 500.0]]))).toBe('point_bad_resistance');
    expect(errorCode(() => S.pointsDigest([[100000.0, 50.0], [10000.0]]))).toBe('bad_point_row');
    expect(errorCode(() => S.pointsDigest([[100000.0, Number.NaN], [10000.0, 500.0]]))).toBe('point_not_number');
    expect(errorCode(() => S.pointsDigest([[100000.0, Number.POSITIVE_INFINITY], [10000.0, 500.0]]))).toBe('point_not_number');
    expect(errorCode(() => S.pointsDigest('nope'))).toBe('points_not_list');
    // duplicate R within 1e-12 relative tolerance is rejected; just outside is accepted.
    expect(errorCode(() => S.pointsDigest([[10000.0, 0.0], [10000.0 * (1 + 5e-13), 10.0]]))).toBe('duplicate_resistance');
    expect(S.normalizePoints([[10000.0, 0.0], [10000.0 * (1 + 5e-10), 10.0]]).length).toBe(2);
  });

  it('enforces the 20000-point limit before computing', () => {
    const points: number[][] = [];
    for (let i = 0; i < 20000; i++) points.push([100000 - i * 4, i]);
    expect(S.normalizePoints(points).length).toBe(20000);
    points.push([1000, 20000]);
    expect(errorCode(() => S.normalizePoints(points))).toBe('too_many_points');
  });

  it('coverageSummary matches Python desktop summaries', () => {
    const vectors = readJson<{ curves: Array<{ name: string; points: [number, number][]; coverage: Array<{ nominal_kpa: [number, number]; summary: S.CoverageSummary }> }> }>('vectors', 'python_pressure_vectors.json');
    for (const curve of vectors.curves) {
      for (const cov of curve.coverage) {
        const got = S.coverageSummary(curve.points, cov.nominal_kpa);
        expect(got.measured_resistance_ohm).toEqual(cov.summary.measured_resistance_ohm);
        expect(got.measured_pressure_kpa).toEqual(cov.summary.measured_pressure_kpa);
        expect(got.nominal_pressure_kpa).toEqual(cov.summary.nominal_pressure_kpa);
        expect(got.covered_pressure_kpa).toEqual(cov.summary.covered_pressure_kpa);
        expect(got.uncovered_pressure_kpa).toEqual(cov.summary.uncovered_pressure_kpa);
      }
    }
    const a = S.coverageSummary(KNOWN_POINTS);
    expect(a.covered_pressure_kpa).toEqual([50, 1000]);
    expect(a.uncovered_pressure_kpa).toEqual([[0, 50]]);
    const full = readJson<{ curves: Array<{ name: string; points: [number, number][] }> }>('vectors', 'python_pressure_vectors.json').curves.find((c) => c.name === 'E_6pt_uneven')!;
    const cov = S.coverageSummary(full.points);
    expect(cov.covered_pressure_kpa).toEqual([0, 1000]);
    expect(cov.uncovered_pressure_kpa).toEqual([]);
  });
});

// ===========================================================================
describe('Unit detection and conversion (desktop calibration.py parity)', () => {
  it('matches every Python detect_unit vector', () => {
    const vec = readJson<{ detections: Array<{ kind: 'resistance' | 'pressure'; text: string; problem: string | null; scale: number | null; unit: string | null; label: string }> }>('vectors', 'python_unit_vectors.json');
    expect(vec.detections.length).toBeGreaterThan(40);
    for (const row of vec.detections) {
      const got = S.detectUnit(row.text, row.kind);
      expect(got.problem, row.kind + ':' + row.text).toBe(row.problem);
      expect(got.unit, row.kind + ':' + row.text).toBe(row.unit);
      expect(got.label, row.kind + ':' + row.text).toBe(row.label);
      if (row.scale === null) expect(got.scale).toBeNull();
      else expectClose(got.scale!, row.scale, 1e-12);
    }
  });

  it('converts required Ω/MΩ/mΩ and kPa/MPa/mPa units and rejects ambiguity', () => {
    expect(S.resistanceToOhm(100, 'kΩ')).toBeCloseTo(100000, 9);
    expect(S.resistanceToOhm(2, 'MΩ')).toBeCloseTo(2000000, 9);
    expect(S.resistanceToOhm(500, 'mΩ')).toBeCloseTo(0.5, 12);
    expect(S.resistanceFromOhm(100000, 'kΩ')).toBeCloseTo(100, 9);
    expect(S.pressureToKpa(0.05, 'MPa')).toBeCloseTo(50, 12);
    expect(S.pressureToKpa(500, 'kPa')).toBeCloseTo(500, 12);
    expect(S.pressureToKpa(1000, 'mPa')).toBeCloseTo(0.001, 12);
    expect(S.pressureFromKpa(500, 'MPa')).toBeCloseTo(0.5, 12);
    expect(S.pressureFromKpa(500, 'mPa')).toBeCloseTo(500000000, 9);
    expect(S.pressureFromKpa(500, 'kPa')).toBeCloseTo(500, 12);
    for (const [fn, arg, code] of [
      [() => S.resistanceToOhm(1, 'mω'), 'mω', 'unit_ambiguous'],
      [() => S.resistanceToOhm(1, 'mohm'), 'mohm', 'unit_ambiguous'],
      [() => S.pressureToKpa(1, 'mpa'), 'mpa', 'unit_ambiguous'],
      [() => S.pressureToKpa(1, 'mbar'), 'mbar', 'unit_ambiguous'],
      [() => S.resistanceToOhm(1, 'GΩ'), 'GΩ', 'unit_unsupported'],
      [() => S.pressureToKpa(1, 'psi'), 'psi', 'unit_unsupported'],
      [() => S.resistanceToOhm(1, 'Ω/MΩ'), 'mixed', 'unit_ambiguous'],
      [() => S.pressureToKpa(1, 'MPa/mPa'), 'mixed', 'unit_ambiguous'],
    ] as Array<[() => unknown, string, string]>) {
      let caught: any = null;
      try { fn(); } catch (err) { caught = err; }
      expect(caught, 'expected UnitError for ' + arg).not.toBeNull();
      expect(caught.code).toBe(code);
      expect(caught.name).toBe('UnitError');
    }
    // Python-generated conversion vectors.
    const vec = readJson<{ resistance_conversions: Array<{ value: number; unit: string; ohm: number }>; pressure_conversions: Array<{ value: number; unit: string; kpa: number }>; pressure_displays: Array<{ kpa: number; unit: string; value: number }> }>('vectors', 'python_unit_vectors.json');
    for (const row of vec.resistance_conversions) expectClose(S.resistanceToOhm(row.value, row.unit), row.ohm, 1e-12);
    for (const row of vec.pressure_conversions) expectClose(S.pressureToKpa(row.value, row.unit), row.kpa, 1e-12);
    for (const row of vec.pressure_displays) expectClose(S.pressureFromKpa(row.kpa, row.unit), row.value, 1e-12);
  });

  it('convertPointsFromUnits converts kΩ/MPa to canonical Ω/kPa and rejects ambiguous units', () => {
    expect(S.convertPointsFromUnits([[100, 0.05], [10, 0.5], [2, 1]], 'kΩ', 'MPa')).toEqual(KNOWN_POINTS);
    expect(errorCode(() => S.convertPointsFromUnits([[100, 0.05], [10, 0.5]], 'mω', 'MPa'))).toBe('unit_ambiguous');
    expect(errorCode(() => S.convertPointsFromUnits([[100, 0.05], [10, 0.5]], 'kΩ', 'mpa'))).toBe('unit_ambiguous');
    expect(errorCode(() => S.convertPointsFromUnits([[100, 0.05], [10, 0.5]], 'GΩ', 'kPa'))).toBe('unit_unsupported');
  });
});

// ===========================================================================
describe('Pressure conversion: PCHIP/linear on G=1/R and desktop parity', () => {
  const pvec = readJson<{ curves: Array<{ name: string; points: [number, number][]; xs: number[]; ys: number[]; pchip_slopes: number[]; queries: Array<{ r_ohm: number; reason: string; pressure_kpa_pchip: number | null; pressure_kpa_linear: number | null }>; coverage: Array<{ nominal_kpa: [number, number]; summary: S.CoverageSummary }> }>; special: Record<string, number | null> }>('vectors', 'python_pressure_vectors.json');

  it('pchipSlopes matches desktop _pchip_slopes', () => {
    for (const curve of pvec.curves) {
      const slopes = S.pchipSlopes(curve.xs, curve.ys);
      expect(slopes.length).toBe(curve.pchip_slopes.length);
      for (let i = 0; i < slopes.length; i++) {
        expectClose(slopes[i]!, curve.pchip_slopes[i]!, 1e-12);
      }
    }
  });

  it('matches every desktop pressure query for pchip and linear (including boundary/reasons)', () => {
    let compared = 0;
    let maxAbsDiff = 0;
    for (const curve of pvec.curves) {
      for (const q of curve.queries) {
        for (const method of ['pchip', 'linear'] as const) {
          const expected = method === 'pchip' ? q.pressure_kpa_pchip : q.pressure_kpa_linear;
          const got = S.pressureForResistance(curve.points, q.r_ohm, { method });
          expect(got.reason, curve.name + ' r=' + q.r_ohm + ' ' + method).toBe(q.reason);
          expect(got.correction_applied).toBe(false);
          if (q.reason === 'ok') {
            expect(got.pressure_kpa).not.toBeNull();
            expect(got.raw_curve_pressure_kpa).toBe(got.pressure_kpa);
            const diff = Math.abs(got.pressure_kpa! - expected!);
            maxAbsDiff = Math.max(maxAbsDiff, diff);
            expectClose(got.pressure_kpa!, expected!, 1e-9);
            compared++;
          } else {
            expect(got.pressure_kpa).toBeNull();
            expect(got.raw_curve_pressure_kpa).toBeNull();
            expect(got.tare_applied).toBe(false);
          }
        }
      }
    }
    expect(compared).toBeGreaterThan(60);
    expect(maxAbsDiff).toBeLessThan(1e-6);
  });

  it('matches desktop special values and out-of-range behavior', () => {
    expect(S.pressureForResistance(KNOWN_POINTS, 10000.0, { method: 'pchip' }).pressure_kpa).toBe(500);
    expect(S.pressureForResistance(KNOWN_POINTS, 10000.0, { method: 'linear' }).pressure_kpa).toBe(500);
    expect(S.pressureForResistance(KNOWN_POINTS, 1000.0).pressure_kpa).toBeNull();
    expect(S.pressureForResistance(KNOWN_POINTS, 1000.0).reason).toBe('out_of_range');
    expect(S.pressureForResistance(KNOWN_POINTS, 200000.0).pressure_kpa).toBeNull();
    expect(S.pressureForResistance(KNOWN_POINTS, 200000.0).reason).toBe('out_of_range');
    expect(S.pressureForResistance(KNOWN_POINTS, 0).reason).toBe('invalid_resistance');
    expect(S.pressureForResistance(KNOWN_POINTS, -5).reason).toBe('invalid_resistance');
    expect(S.pressureForResistance(KNOWN_POINTS, Number.NaN).reason).toBe('invalid_resistance');
    for (const [key, expected] of Object.entries(pvec.special)) {
      const match = /^exact_(\d+)_ohm_(pchip|linear)$/.exec(key);
      if (match) {
        const got = S.pressureForResistance(KNOWN_POINTS, Number(match[1]), { method: match[2] as 'pchip' | 'linear' }).pressure_kpa;
        if (expected === null) expect(got).toBeNull(); else expectClose(got!, expected, 1e-9);
      }
    }
    const linearG = S.pressureForResistance(KNOWN_POINTS, 1.0 / 3e-4, { method: 'linear' }).pressure_kpa!;
    expectClose(linearG, 750, 1e-9);
    expectClose(pvec.special['g_midpoint_3e-4_linear'] as number, 750, 1e-9);
    expectClose(linearG, pvec.special['g_midpoint_3e-4_linear'] as number, 1e-9);
    expect(pvec.special['pchip_1000_ohm']).toBeNull();
    expect(pvec.special['pchip_200000_ohm']).toBeNull();
  });

  it('endpoints hit nodes exactly, is monotone, shart-sharp-free and 2-point PCHIP equals linear', () => {
    for (const curve of pvec.curves) {
      const pts = curve.points;
      for (const [r, p] of pts) {
        expectClose(S.pressureForResistance(pts, r, { method: 'pchip' }).pressure_kpa!, p, 1e-12);
        expectClose(S.pressureForResistance(pts, r, { method: 'linear' }).pressure_kpa!, p, 1e-12);
      }
      // Sample between node radii in G-space: monotonic output within [min P, max P].
      const minP = Math.min(...pts.map((x) => x[1]));
      const maxP = Math.max(...pts.map((x) => x[1]));
      let prev: number | null = null;
      const increasing = pts[pts.length - 1]![1] > pts[0]![1];
      for (let i = 0; i < 60; i++) {
        // pts is sorted by G ascending, so sweep G from the first node to the last node.
        const g = (1 / pts[0]![0]) + ((1 / pts[pts.length - 1]![0]) - (1 / pts[0]![0])) * (i / 59);
        const r = 1 / g;
        const p = S.pressureForResistance(pts, r, { method: 'pchip' }).pressure_kpa!;
        expect(p).toBeGreaterThanOrEqual(minP - 1e-9);
        expect(p).toBeLessThanOrEqual(maxP + 1e-9);
        if (prev !== null) {
          if (increasing) expect(p).toBeGreaterThanOrEqual(prev - 1e-9);
          else expect(p).toBeLessThanOrEqual(prev + 1e-9);
        }
        prev = p;
      }
      // Direct pchipValue/linearValue agree with pressureForResistance at a midpoint.
      const midG = (curve.xs[0]! + curve.xs[1]!) / 2;
      const rMid = 1 / midG;
      if (rMid >= pts[pts.length - 1]![0] && rMid <= pts[0]![0]) {
        expectClose(S.pchipValue(curve.xs, curve.ys, midG)!, S.pressureForResistance(pts, rMid, { method: 'pchip' }).pressure_kpa!, 1e-12);
        expectClose(S.linearValue(curve.xs, curve.ys, midG)!, S.pressureForResistance(pts, rMid, { method: 'linear' }).pressure_kpa!, 1e-12);
      }
    }
    const twoPts: [number, number][] = [[50000.0, 100.0], [5000.0, 900.0]];
    for (const r of [50000, 20000, 10000, 5000]) {
      expectClose(S.pressureForResistance(twoPts, r, { method: 'pchip' }).pressure_kpa!, S.pressureForResistance(twoPts, r, { method: 'linear' }).pressure_kpa!, 1e-12);
    }
    expect(S.pchipValue([1, 2], [0, 1], 0.999999)).toBeNull();
    expect(S.linearValue([1, 2], [0, 1], 2.000001)).toBeNull();
    expect(S.pchipValue([1, 2], [0, 1], 1)).toBe(0);
    expect(S.pchipValue([1, 2], [0, 1], 2)).toBe(1);
  });

  it('supports resistance input units and FWD/REV without changing the result', () => {
    expectClose(S.pressureForResistance(KNOWN_POINTS, 10, { resistanceUnit: 'kΩ' }).pressure_kpa!, 500, 1e-12);
    expectClose(S.pressureForResistance(KNOWN_POINTS, 10000, { resistanceUnit: 'Ω' }).pressure_kpa!, 500, 1e-12);
    expectClose(S.pressureForResistance(KNOWN_POINTS, 0.01, { resistanceUnit: 'MΩ' }).pressure_kpa!, 500, 1e-12);
    expectClose(S.pressureForResistance(KNOWN_POINTS, 10000000, { resistanceUnit: 'mΩ' }).pressure_kpa!, 500, 1e-12);
    expect(errorCode(() => S.pressureForResistance(KNOWN_POINTS, 10, { resistanceUnit: 'mω' }))).toBe('unit_ambiguous');
    const base = S.pressureForResistance(KNOWN_POINTS, 12345.67, { method: 'pchip' });
    const fwd = S.pressureForResistance(KNOWN_POINTS, 12345.67, { method: 'pchip', frameDirection: 'FWD' });
    const rev = S.pressureForResistance(KNOWN_POINTS, 12345.67, { method: 'pchip', frameDirection: 'REV' });
    expect(fwd.pressure_kpa).toBe(base.pressure_kpa);
    expect(rev.pressure_kpa).toBe(base.pressure_kpa);
    expect(S.normalizeFrameDirection(1)).toBe('FWD');
    expect(S.normalizeFrameDirection(2)).toBe('REV');
    expect(S.normalizeFrameDirection('REV')).toBe('REV');
    expect(S.normalizeFrameDirection('reverse')).toBe('REV');
    expect(S.normalizeFrameDirection('load')).toBe('FWD');
    expect(S.frameDirectionCode('FWD')).toBe(1);
    expect(S.frameDirectionCode('REV')).toBe(2);
    // Curve direction vocabulary is separate from FWD/REV.
    expect(S.normalizeDirection('加载')).toEqual(['load', '']);
    expect(S.normalizeDirection('unloading')).toEqual(['unload', '']);
    expect(S.normalizeDirection('升压')).toEqual(['load', '']);
    expect(S.normalizeDirection('FWD')).toEqual(['other', 'FWD']);
    expect(S.normalizeDirection('custom dir')).toEqual(['other', 'custom dir']);
    expect((S.CURVE_DIRECTIONS as readonly string[]).includes('FWD')).toBe(false);
    expect((S.FRAME_DIRECTIONS as readonly string[]).includes('load')).toBe(false);
  });

  it('load/unload curves with same points give identical pressure; direction is metadata', () => {
    const rev = S.createRevision({ points: KNOWN_POINTS, revisionId: 'rev-load', displayVersion: 'v1', direction: 'load', createdUtc: FIXED });
    const revUnload: SensorRevision = { ...rev, revision_id: 'rev-unload', direction_code: 'unload', direction_raw: '' };
    const dirs = ['load', 'unload', 'unspecified', 'other'] as const;
    const values = dirs.map((d) => S.pressureForResistance({ ...rev, direction_code: d }, 10000).pressure_kpa);
    expect(values).toEqual([500, 500, 500, 500]);
    expect(S.pressureForResistance(revUnload, 10000).pressure_kpa).toBe(500);
    expect(S.curveDirectionOf(rev)).toBe('load');
    expect(S.curveDirectionOf(revUnload)).toBe('unload');
  });
});

// ===========================================================================
describe('Measurements, quality codes, coverage tracking and correction data', () => {
  it('only converts quality=ok measurements; preserves resistance and quality for excluded/bad points', () => {
    const measurements: S.MeasurementInput[] = [
      { resistance_ohm: 10000, quality: 'ok' },
      { resistance_ohm: 4000, quality: 'ok' },
      { resistance_ohm: 1000, quality: 'ok' },
      { resistance_ohm: 100000, quality: 'over_range' },
      { resistance_ohm: 10000, quality: 'invalid' },
      { resistance_ohm: 10000, quality: 'reserved' },
      { resistance_ohm: 10000, quality: 'saturated' },
      { resistance_ohm: 10000, quality: 'mystery' },
      { resistance_ohm: 10000 },
      { resistance_ohm: -5, quality: 'ok' },
      { resistance_ohm: Number.NaN, quality: 'ok' },
      { resistance_ohm: null, quality: 'ok' },
    ];
    const batch = S.convertMeasurements(KNOWN_POINTS, measurements);
    expect(batch.total).toBe(12);
    expect(batch.results[0]!.status).toBe('ok');
    expect(batch.results[0]!.pressure_kpa).toBe(500);
    expect(batch.results[1]!.status).toBe('ok');
    expectClose(batch.results[1]!.pressure_kpa!, S.pressureForResistance(KNOWN_POINTS, 4000).pressure_kpa!, 1e-12);
    // out of range keeps raw resistance, no fabricated pressure
    expect(batch.results[2]!.status).toBe('out_of_range');
    expect(batch.results[2]!.pressure_kpa).toBeNull();
    expect(batch.results[2]!.resistance_ohm).toBe(1000);
    // non-ok known quality codes excluded, raw resistance and quality preserved (never 500 kPa!)
    for (const idx of [3, 4, 5, 6]) {
      expect(batch.results[idx]!.status).toBe('excluded_quality');
      expect(batch.results[idx]!.reason).toBe('excluded_quality');
      expect(batch.results[idx]!.pressure_kpa).toBeNull();
      expect(batch.results[idx]!.resistance_ohm).toBe(idx === 3 ? 100000 : 10000);
      expect(batch.results[idx]!.quality).toMatch(/^(over_range|invalid|reserved|saturated)$/);
      expect(batch.results[idx]!.quality_valid).toBe(true);
    }
    // unknown / missing quality codes are excluded with unknown_quality
    for (const idx of [7, 8]) {
      expect(batch.results[idx]!.status).toBe('excluded_quality');
      expect(batch.results[idx]!.reason).toBe('unknown_quality');
      expect(batch.results[idx]!.pressure_kpa).toBeNull();
      expect(batch.results[idx]!.quality_valid).toBe(false);
      expect(batch.results[idx]!.resistance_ohm).toBe(10000);
    }
    // invalid resistances
    for (const idx of [9, 10, 11]) {
      expect(batch.results[idx]!.status).toBe('invalid_resistance');
      expect(batch.results[idx]!.pressure_kpa).toBeNull();
    }
    expect(batch.results[9]!.resistance_ohm).toBe(-5);
    expect(batch.results[10]!.resistance_ohm).toBeNull();
    expect(batch.quality_ok).toBe(6);
    expect(batch.produced).toBe(2);
    expect(batch.excluded_quality).toBe(4);
    expect(batch.unknown_quality).toBe(2);
    expect(batch.out_of_range).toBe(1);
    expect(batch.invalid_resistance).toBe(3);
    expect(batch.not_covered).toBe(0);
    expect(batch.no_curve).toBe(0);
    expect(batch.measured_pressure_kpa).not.toBeNull();
    expect(batch.measured_pressure_kpa![0]).toBe(500);
    expect(batch.measured_pressure_kpa![1]).toBeGreaterThan(500);
    expect(batch.nominal_pressure_kpa).toEqual([0, 1000]);
    expect(batch.covered_pressure_kpa).toEqual(batch.measured_pressure_kpa);
    expect(batch.curve_coverage).toEqual(S.coverageSummary(KNOWN_POINTS));
    for (const r of batch.results) {
      expect(r.correction_applied).toBe(false);
      if (r.status !== 'ok') expect(r.pressure_kpa).toBeNull();
    }
  });

  it('handles no curve / resistance-only without fabricating pressure', () => {
    const batch = S.convertMeasurements(null, [{ resistance_ohm: 10000, quality: 'ok' }, { resistance_ohm: 10000, quality: 'invalid' }]);
    expect(batch.produced).toBe(0);
    expect(batch.no_curve).toBe(1);
    expect(batch.results[0]!.status).toBe('no_curve');
    expect(batch.results[0]!.pressure_kpa).toBeNull();
    expect(batch.results[1]!.status).toBe('excluded_quality');
    expect(batch.curve_coverage).toBeNull();
    expect(batch.measured_pressure_kpa).toBeNull();
  });

  it('tracks measured coverage within 0-1000 kPa honestly (no extrapolation)', () => {
    const batch = S.convertMeasurements(KNOWN_POINTS, [
      { resistance_ohm: 100000, quality: 'ok' },
      { resistance_ohm: 10000, quality: 'ok' },
    ]);
    expect(batch.produced).toBe(2);
    expect(batch.measured_pressure_kpa).toEqual([50, 500]);
    expect(batch.covered_pressure_kpa).toEqual([50, 500]);
    expect(batch.uncovered_pressure_kpa).toEqual([[0, 50], [500, 1000]]);
    expect(batch.curve_coverage!.covered_pressure_kpa).toEqual([50, 1000]);
    expect(batch.curve_coverage!.uncovered_pressure_kpa).toEqual([[0, 50]]);
  });

  it('batch supports input resistance units and temporary tare only on derived pressure', () => {
    const batch = S.convertMeasurements(KNOWN_POINTS, [{ resistance_ohm: 10, quality: 'ok', point: [1, 1] }], { resistanceUnit: 'kΩ' });
    expect(batch.results[0]!.resistance_ohm).toBe(10);
    expect(batch.results[0]!.resistance_converted_ohm).toBe(10000);
    expect(batch.results[0]!.pressure_kpa).toBe(500);
    const tare = S.normalizeTemporaryTare({ active: true, explicit_no_pressure: true, mode: 'manual', pressure_offset_kpa: 50, label: 'test tare' }, { now: FIXED });
    const rawCurve = S.pressureForResistance(KNOWN_POINTS, 10000, { tare, applyTare: false });
    expect(rawCurve.pressure_kpa).toBe(500);
    expect(rawCurve.raw_curve_pressure_kpa).toBe(500);
    expect(rawCurve.tare_applied).toBe(false);
    expect(rawCurve.tare_offset_kpa).toBe(0);
    const displayed = S.pressureForResistance(KNOWN_POINTS, 10000, { tare, applyTare: true });
    expect(displayed.pressure_kpa).toBe(450);
    expect(displayed.raw_curve_pressure_kpa).toBe(500);
    expect(displayed.tare_applied).toBe(true);
    expect(displayed.tare_offset_kpa).toBe(50);
    expect(displayed.correction_applied).toBe(false);
    const batchDisplayed = S.convertMeasurements(KNOWN_POINTS, [{ resistance_ohm: 10000, quality: 'ok' }], { tare, applyTare: true });
    expect(batchDisplayed.results[0]!.pressure_kpa).toBe(450);
    expect(batchDisplayed.results[0]!.raw_curve_pressure_kpa).toBe(500);
    const batchRaw = S.convertMeasurements(KNOWN_POINTS, [{ resistance_ohm: 10000, quality: 'ok' }], { tare, applyTare: false });
    expect(batchRaw.results[0]!.pressure_kpa).toBe(500);
    expect(S.applyTareToPressure(null, tare)).toBeNull();
    expect(S.tareOffsetFor(tare, [1, 1])).toBe(50);
  });

  it('temporary tare policy: explicit no-pressure required, offsets only, no line-R/R0/device writes', () => {
    expect(S.temporaryTareInactive().active).toBe(false);
    expect(S.normalizeTemporaryTare(null).active).toBe(false);
    expect(S.normalizeTemporaryTare({ active: false, writes_device: true }).active).toBe(false);
    expect(errorCode(() => S.normalizeTemporaryTare({ active: true }))).toBe('explicit_required');
    for (const bad of [
      { active: true, explicit_no_pressure: true, writes_device: true },
      { active: true, explicit_no_pressure: true, line_resistance_subtracted: true },
      { active: true, explicit_no_pressure: true, zero_load_touched: true },
      { active: true, explicit_no_pressure: true, raw_resistance_unmodified: false },
      { active: true, explicit_no_pressure: true, applied_to: 'raw_resistance' },
    ]) {
      expect(errorCode(() => S.normalizeTemporaryTare(bad))).toBe('tare_policy_invalid');
    }
    expect(errorCode(() => S.normalizeTemporaryTare({ active: true, explicit_no_pressure: true, mode: 'current_frame' }))).toBe('tare_invalid');
    expect(errorCode(() => S.normalizeTemporaryTare({ active: true, explicit_no_pressure: true, point_offsets_kpa: { R1C1: 10, bad: 20 } }))).toBe('tare_invalid');
    expect(errorCode(() => S.normalizeTemporaryTare({ active: true, explicit_no_pressure: true, baseline_ohm: { R1C1: -1 } }))).toBe('tare_invalid');
    const current = S.normalizeTemporaryTare({
      active: true, explicit_no_pressure: true, mode: 'current_frame', pressure_offset_kpa: 0,
      point_offsets_kpa: { 'r1c1': 20, 'R2C2': 40, 'R3C3': 30 }, baseline_ohm: { R1C1: 10000 },
      invalid_count: 2, captured_utc: FIXED, label: 'tare', note: 'n',
    });
    expect(current.active).toBe(true);
    expect(current.mode).toBe('current_frame');
    expect(current.explicit_no_pressure).toBe(true);
    expect(current.raw_resistance_unmodified).toBe(true);
    expect(current.writes_device).toBe(false);
    expect(current.line_resistance_subtracted).toBe(false);
    expect(current.zero_load_touched).toBe(false);
    expect(current.point_count).toBe(3);
    expect(current.invalid_count).toBe(2);
    expect(current.median_pressure_offset_kpa).toBe(30);
    expect(S.tareOffsetFor(current, [1, 1])).toBe(20);
    expect(S.tareOffsetFor(current, [2, 2])).toBe(40);
    expect(S.tareOffsetFor(current, 'R3C3')).toBe(30);
    expect(S.tareOffsetFor(current, [9, 9])).toBe(0);
    expect(S.applyTareToPressure(500, current, [1, 1])).toBe(480);
    expect(S.tareProblems(current)).toEqual([]);
    expect(S.tareProblems({ ...current, explicit_no_pressure: false })).toContain('tare.explicit_no_pressure');
    // Tare never rewrites curve points. | ZH: 调零不改曲线点。
    const rev = S.createRevision({ points: KNOWN_POINTS, revisionId: 'rev-tare', displayVersion: 'v1', createdUtc: FIXED });
    const before = JSON.stringify(rev.points);
    S.pressureForResistance(rev, 10000, { tare: current, applyTare: true });
    expect(JSON.stringify(rev.points)).toBe(before);
  });

  it('preserves R0/line resistances/path but never subtracts unverified line resistance', () => {
    const c = loadSample('sample_c_line_resistance_multi_revision').device;
    expect(c.line_resistances).not.toBeNull();
    expect(c.zero_load).not.toBeNull();
    const combo = c.combos.find((x) => x.combo_id === 'combo-c-9x9')!;
    expect(combo.path.status).toBe('measured');
    expect(combo.path.equivalent_series_ohm).toBe(1.75);
    expect(combo.compensation.enabled).toBe(false);
    expect(combo.curve_basis).toBe('model_processed');
    const rev = c.revisions.find((r) => r.revision_id === 'rev-c2')!;
    const state = S.describeCorrectionState(c, 'combo-c-9x9');
    expect(state.raw_resistance_unmodified).toBe(true);
    expect(state.line_resistance_subtracted).toBe(false);
    expect(state.zero_load_subtracted).toBe(false);
    expect(state.compensation_enabled).toBe(false);
    expect(state.zero_load_recorded).toBe(true);
    expect(state.zero_load_active_version_id).toBe('z-c2');
    expect(state.line_resistance_recorded).toBe(true);
    expect(state.line_resistance_row_count).toBe(2);
    expect(state.line_resistance_col_count).toBe(3);
    expect(state.path_status).toBe('measured');
    expect(state.path_equivalent_series_ohm).toBe(1.75);
    // rev-c2 is linear: 15000Ω->480, 6000Ω->760; 10000Ω exact raw curve pressure.
    const expected = 480 + (760 - 480) * ((1 / 10000 - 1 / 15000) / (1 / 6000 - 1 / 15000));
    const got = S.estimatePressure(c, 'rev-c2', 10000, { method: 'linear' }).pressure_kpa!;
    expectClose(got, expected, 1e-12);
    const withSubtracted = S.pressureForResistance(rev, 10000 - 20 - 1.75, { method: 'linear' }).pressure_kpa!;
    expect(Math.abs(got - withSubtracted)).toBeGreaterThan(0.01);
    expect(got).toBe(S.estimatePressure(c, rev, 10000, { method: 'linear' }).pressure_kpa);
    // Explicit revision reference is precise; default is rev-c2; missing revision throws; resistance-only has no pressure.
    expect(S.curveForDevice(c).revision_id).toBe('rev-c2');
    expect(S.curveForDevice(c, 'rev-c1').revision_id).toBe('rev-c1');
    expect(errorCode(() => S.estimatePressure(c, 'missing-rev', 10000))).toBe('revision_not_found');
    const b = loadSample('sample_b_resistance_only').device;
    expect(S.curveForDevice(b).reason).toBe('resistance_only');
    const noPressure = S.estimatePressure(b, null, 10000);
    expect(noPressure.pressure_kpa).toBeNull();
    expect(noPressure.reason).toBe('resistance_only');
    const comboOnlyRes = c.combos.find((x) => x.combo_id === 'combo-c-res-only')!;
    expect(comboOnlyRes.revision_id).toBe('');
    expect(c.line_resistances!.rows.map((r) => r.ohm)).toEqual([20, 20.5]);
    expect(c.line_resistances!.cols.map((r) => r.ohm)).toEqual([18, 19, 21.25]);
    expect(c.line_resistances!.rows.every((r) => r.method === 'four_wire')).toBe(true);
    expect(c.line_resistances!.cols.every((r) => r.method === 'two_wire')).toBe(true);
    expect(c.zero_load!.versions.length).toBe(2);
    expect(c.zero_load!.versions.every((v) => v.explicit === true && v.auto_subtract === false)).toBe(true);
  });
});

// ===========================================================================
function loadSample(name: string, file = 'desktop_export.json'): S.ParsedDeviceDocument {
  const parts = name === 'web_created' ? [name, file] : ['samples', name, file];
  return S.parseDeviceDocument(readText(...parts), { now: FIXED });
}
function stripTimes(device: SensorDevice): JsonObject {
  const doc = S.serializeDevice(device, { clearArchive: true });
  delete doc['updated_utc'];
  return doc;
}

describe('Device/revision/combo import, validation and export (real desktop fixtures)', () => {
  it('parses every desktop sample from envelope and direct library device file', () => {
    const names = sampleNames();
    expect(names).toEqual(Object.keys(SAMPLE_EXPECTED_IDS).sort());
    for (const name of names) {
      const env = loadSample(name, 'desktop_export.json');
      const direct = S.parseDeviceDocument(readText('samples', name, 'desktop_library_device.json'), { now: FIXED });
      expect(env.source_kind).toBe('device_export');
      expect(direct.source_kind).toBe('device');
      expect(env.envelope).not.toBeNull();
      expect(env.envelope!.kind).toBe('arrayreader.sensor.device_export');
      expect(env.envelope!.schema_version).toBe(1);
      expect(env.device.device_id).toBe(SAMPLE_EXPECTED_IDS[name]);
      expect(direct.device.device_id).toBe(SAMPLE_EXPECTED_IDS[name]);
      expect(env.device.schema_version).toBe(1);
      expect(env.device.kind).toBe('arrayreader.sensor.device');
      expect(S.jsonDeepEqual(stripTimes(env.device), stripTimes(direct.device))).toBe(true);
      // Revision digests are re-computed and validated. | ZH: 重新计算并校验摘要。
      for (const rev of env.device.revisions) {
        expect(rev.data_digest).toBe(S.pointsDigest(rev.points));
        expect(rev.data_digest.startsWith('sha256:')).toBe(true);
      }
      // Web export / desktop re-export / web re-import round-trip.
      const web = loadSample(name, 'web_export.json');
      const des = loadSample(name, 'desktop_reexport.json');
      const reimp = loadSample(name, 'web_reimport_export.json');
      const webDirect = S.parseDeviceDocument(readText('samples', name, 'web_export_from_direct.json'), { now: FIXED });
      const desDirect = S.parseDeviceDocument(readText('samples', name, 'desktop_reexport_from_direct.json'), { now: FIXED });
      const reimpDirect = S.parseDeviceDocument(readText('samples', name, 'web_reimport_export_from_direct.json'), { now: FIXED });
      expect(S.jsonDeepEqual(S.serializeDevice(env.device), S.serializeDevice(web.device))).toBe(true);
      expect(S.jsonDeepEqual(stripTimes(web.device), stripTimes(des.device))).toBe(true);
      expect(S.jsonDeepEqual(S.serializeDevice(des.device), S.serializeDevice(reimp.device))).toBe(true);
      expect(S.jsonDeepEqual(S.serializeDevice(env.device), S.serializeDevice(webDirect.device))).toBe(true);
      expect(S.jsonDeepEqual(S.serializeDevice(webDirect.device), S.serializeDevice(desDirect.device))).toBe(true);
      expect(S.jsonDeepEqual(S.serializeDevice(desDirect.device), S.serializeDevice(reimpDirect.device))).toBe(true);
      // Export meta and sizes.
      expect(web.source_kind).toBe('device_export');
      expect(web.bytes).toBeLessThanOrEqual(S.MAX_EXPORT_BYTES);
      expect(web.device_bytes).toBeLessThanOrEqual(S.MAX_DEVICE_FILE_BYTES);
    }
  });

  it('validates sample A: curve metadata, element_body basis and optional metadata', () => {
    const a = loadSample('sample_a_curve').device;
    expect(a.name).toBe('合成样片 A（曲线）');
    expect(a.short_code).toBe('S01');
    expect(a.profile_version).toBe(1);
    expect(a.array_rows).toBe(12);
    expect(a.array_cols).toBe(12);
    expect(a.model).toBe('SYN-A');
    expect(a.vendor).toBe('Synthetic Labs');
    expect(a.batch).toBe('BATCH-A');
    expect(a.serial).toBe('SN-A-001');
    expect(a.tags).toEqual(['synthetic', 'curve', '合成']);
    expect(a.adapter).toBe('SYN-ADAPTER-A');
    expect(a.revisions.length).toBe(1);
    const rev = a.revisions[0]!;
    expect(rev.revision_id).toBe('rev-a1');
    expect(rev.display_version).toBe('v1');
    expect(rev.points).toEqual(KNOWN_POINTS);
    expect(rev.data_digest).toBe(KNOWN_DIGEST);
    expect(rev.usable_range).toEqual({ resistance_ohm: [2000, 100000], pressure_kpa: [50, 1000] });
    expect(rev.method).toBe('pchip');
    expect(rev.direction_code).toBe('load');
    expect(rev.direction_raw).toBe('');
    expect(rev.input_unit_r).toBe('kΩ');
    expect(rev.input_unit_p).toBe('MPa');
    expect(rev.unit_r).toBe('Ω');
    expect(rev.unit_p).toBe('kPa');
    expect(rev.resistance_basis).toBe('element_body');
    expect(rev.basis_note).toBe('Synthetic element_body basis note');
    expect(rev.compat).toEqual({ note: 'synthetic compat A' });
    expect(rev.linked_model).toEqual({ model: 'SYN-LINK-A' });
    expect(rev.source_name).toBe('synthetic_A.csv');
    expect(rev.source_date).toBe('2026-01-02');
    expect(a.zero_load).toBeNull();
    expect(a.line_resistances).toBeNull();
    expect(a.combos).toEqual([]);
    expect(a.archived).toBe(false);
    expect(a.default_revision_id).toBe('rev-a1');
  });

  it('validates sample B resistance-only: no fabricated revision/curve and no pressure', () => {
    const b = loadSample('sample_b_resistance_only').device;
    expect(b.device_id).toBe('22222222-2222-4222-8222-222222222222');
    expect(b.profile_version).toBe(1);
    expect(b.short_code).toBe('S02');
    expect(b.revisions).toEqual([]);
    expect(b.default_revision_id).toBe('');
    expect(b.zero_load).toBeNull();
    expect(b.line_resistances).toBeNull();
    expect(b.combos).toEqual([]);
    const exported = S.exportDevice(b, { exportedUtc: '2026-07-01T00:00:00Z', appVersion: 'web-test' });
    expect(exported.device['revisions']).toEqual([]);
    expect(exported.device['profile_version']).toBe(1);
    // Legacy (no profile marker) empty revisions must stay invalid.
    const bad = clone(S.serializeDevice(b));
    delete bad['profile_version'];
    delete bad['short_code'];
    delete bad['adapter'];
    expect(errorCode(() => S.parseDeviceDocument(bad))).toBe('revisions_required');
  });

  it('validates sample C: 3 revisions, precise refs, row/col line R, R0 versions and combos', () => {
    const c = loadSample('sample_c_line_resistance_multi_revision').device;
    expect(c.revisions.map((r) => [r.revision_id, r.display_version, r.method, r.direction_code, r.resistance_basis])).toEqual([
      ['rev-c1', 'v1', 'pchip', 'load', 'raw_combo_with_path'],
      ['rev-c2', 'v2', 'linear', 'unload', 'model_processed'],
      ['rev-c3', 'v3', 'pchip', 'unspecified', 'legacy_unspecified'],
    ]);
    expect(c.default_revision_id).toBe('rev-c2');
    expect(c.revisions.map((r) => r.points.length)).toEqual([4, 5, 3]);
    expect(new Set(c.revisions.map((r) => r.data_digest)).size).toBe(3);
    expect(c.revisions[0]!.compat).toEqual({ boards: ['l1_v1_mini'] });
    expect(c.revisions[0]!.linked_model).toEqual({ model: 'SYN-C-LINK' });
    // Desktop omits legacy revision basis keys on disk/export. | ZH: 旧口径默认不写新键。
    const raw = readJson('samples', 'sample_c_line_resistance_multi_revision', 'desktop_export.json').device;
    expect('resistance_basis' in raw.revisions[2]).toBe(false);
    expect('basis_note' in raw.revisions[2]).toBe(false);
    expect('compat' in raw.revisions[2]).toBe(false);
    expect('linked_model' in raw.revisions[2]).toBe(false);
    expect(c.zero_load!.state).toBe('recorded');
    expect(c.zero_load!.active_version_id).toBe('z-c2');
    expect(c.zero_load!.versions.map((v) => v.version_id)).toEqual(['z-c1', 'z-c2']);
    expect(c.zero_load!.versions[0]!.baseline.map((p) => [p.sensor_row, p.sensor_col, p.r_ohm])).toEqual([[1, 1, 100000], [2, 2, 10020]]);
    expect(c.zero_load!.versions[1]!.conditions).toEqual({ temperature_c: 24.5, note: 'synthetic' });
    expect(c.zero_load!.versions.every((v) => v.units === 'Ω' && v.auto_subtract === false && v.explicit === true)).toBe(true);
    expect(c.line_resistances!.state).toBe('recorded');
    expect(c.line_resistances!.source).toBe('synthetic_C_line_R.csv');
    expect(c.line_resistances!.measured_utc).toBe('2026-06-01T08:00:00Z');
    expect(c.line_resistances!.rows.map((r) => [r.line, r.ohm, r.method])).toEqual([[1, 20, 'four_wire'], [2, 20.5, 'four_wire']]);
    expect(c.line_resistances!.cols.map((r) => [r.line, r.ohm, r.method])).toEqual([[1, 18, 'two_wire'], [2, 19, 'two_wire'], [3, 21.25, 'two_wire']]);
    expect(c.combos.length).toBe(2);
    const combo1 = c.combos.find((x) => x.combo_id === 'combo-c-9x9')!;
    expect(combo1.revision_id).toBe('rev-c2');
    expect(combo1.curve_basis).toBe('model_processed');
    expect(combo1.wiring.preset_id).toBe('wp_syn_9x9');
    expect(combo1.wiring.preset_version).toBe(1);
    expect(combo1.wiring.source).toBe('preset');
    expect(combo1.wiring.confirmed).toBe(true);
    expect(combo1.wiring.snapshot).not.toBeNull();
    expect(combo1.path.status).toBe('measured');
    expect(combo1.path.equivalent_series_ohm).toBe(1.75);
    expect(combo1.path.components.cable_ohm.state).toBe('measured');
    expect(combo1.path.components.cable_ohm.value_ohm).toBe(1.5);
    expect(combo1.path.components.contact_ohm.state).toBe('unknown');
    expect(combo1.path.components.contact_ohm.value_ohm).toBeNull();
    expect(combo1.compensation.enabled).toBe(false);
    expect(combo1.compatibility).toEqual({ boards: ['l1_v1_mini'], note: 'synthetic compatibility C1' });
    expect(combo1.adapter).toBe('SYN-ADAPTER-9X9');
    const combo2 = c.combos.find((x) => x.combo_id === 'combo-c-res-only')!;
    expect(combo2.revision_id).toBe('');
    expect(combo2.curve_basis).toBe('legacy_unspecified');
    expect(combo2.path.status).toBe('unknown');
    const parsedSnap = S.parseWiringSnapshotDocument(combo1.wiring.snapshot!);
    expect([parsedSnap.mapping.boardRows, parsedSnap.mapping.boardCols, parsedSnap.mapping.sensorRows, parsedSnap.mapping.sensorCols]).toEqual([12, 12, 9, 9]);
  });

  it('validates 9x9, 2x3 and 32x32 samples and their snapshots', () => {
    const nine = loadSample('sample_9x9_subset').device;
    expect([nine.array_rows, nine.array_cols]).toEqual([9, 9]);
    expect(nine.combos[0]!.wiring.snapshot).not.toBeNull();
    const s9 = S.parseWiringSnapshotDocument(nine.combos[0]!.wiring.snapshot!);
    const m9 = s9.mapping;
    expect([m9.boardRows, m9.boardCols, m9.sensorRows, m9.sensorCols]).toEqual([12, 12, 9, 9]);
    expect(m9.unused_board_rows).toEqual([6, 9, 11]);
    expect(m9.unused_board_cols).toEqual([3, 8, 11]);
    expect(S.boardCellToSensor(m9, 5, 9)).toEqual({ sensorRow: 1, sensorCol: 1 });
    expect(S.boardCellToSensor(m9, 2, 10)).toEqual({ sensorRow: 9, sensorCol: 9 });

    const small = loadSample('sample_2x3_asymmetric').device;
    expect([small.array_rows, small.array_cols]).toEqual([2, 3]);
    const s23 = S.parseWiringSnapshotDocument(small.combos[0]!.wiring.snapshot!);
    expect([s23.mapping.boardRows, s23.mapping.boardCols, s23.mapping.sensorRows, s23.mapping.sensorCols]).toEqual([4, 5, 2, 3]);

    const full = loadSample('sample_32x32_interleaved').device;
    expect([full.array_rows, full.array_cols]).toEqual([32, 32]);
    const s32 = S.parseWiringSnapshotDocument(full.combos[0]!.wiring.snapshot!);
    expect([s32.mapping.boardRows, s32.mapping.boardCols, s32.mapping.sensorRows, s32.mapping.sensorCols]).toEqual([32, 32, 32, 32]);
    expect(s32.board_id).toBe('sim32_virtual');
    expect(s32.profile_id).toBe('32x32_interleaved');
    const board = s32.raw['board'] as Record<string, unknown>;
    expect(board['profile_id']).toBe('32x32_interleaved');
    const pin = s32.raw['pin_facts'] as { row_connector: { p_ports: number[] }; col_connector: { p_ports: number[] } };
    expect(pin.row_connector.p_ports).toEqual(Array.from({ length: 32 }, (_, i) => i * 2));
    expect(pin.col_connector.p_ports).toEqual(Array.from({ length: 32 }, (_, i) => i * 2 + 1));
  });

  it('validates old-version sample (legacy shape without profile markers)', () => {
    const raw = readJson('samples', 'sample_old_version', 'desktop_export.json');
    expect(raw.device.profile_version).toBeUndefined();
    expect(raw.device.short_code).toBeUndefined();
    expect(raw.device.adapter).toBeUndefined();
    expect(raw.device.zero_load).toBeUndefined();
    expect(raw.device.line_resistances).toBeUndefined();
    expect(raw.device.combos).toBeUndefined();
    expect('resistance_basis' in raw.device.revisions[0]).toBe(false);
    const old = loadSample('sample_old_version').device;
    expect(old.profile_version).toBe(0);
    expect(old.short_code).toBe('');
    expect(old.adapter).toBe('');
    expect(old.revisions.length).toBe(1);
    expect(old.revisions[0]!.resistance_basis).toBe('legacy_unspecified');
    expect(old.revisions[0]!.data_digest).toBe(KNOWN_DIGEST);
    expect(S.deviceShortCode(old)).toBe('S-7777');
    const res = S.exportDevice(old, { exportedUtc: '2026-07-01T00:00:00Z', appVersion: 'web-test' });
    expect('short_code' in res.device).toBe(false);
    expect('profile_version' in res.device).toBe(false);
    expect('zero_load' in res.device).toBe(false);
    expect('combos' in res.device).toBe(false);
    const revDoc = (res.device['revisions'] as JsonObject[])[0]!;
    expect('resistance_basis' in revDoc).toBe(false);
    expect('compat' in revDoc).toBe(false);
    expect('linked_model' in revDoc).toBe(false);
    // Direct document with no revisions and no profile marker is rejected.
    const legacy = clone(S.serializeDevice(old));
    legacy['revisions'] = [];
    expect(errorCode(() => S.parseDeviceDocument(legacy))).toBe('revisions_required');
  });

  it('exports the exact envelope contract and re-imports identically', () => {
    const c = loadSample('sample_c_line_resistance_multi_revision').device;
    const exported = S.exportDevice(c, { exportedUtc: '2026-07-01T00:00:00Z', appVersion: 'web-test/9.9' });
    expect(exported.schema_version).toBe(1);
    expect(exported.kind).toBe('arrayreader.sensor.device_export');
    expect(exported.exported_utc).toBe('2026-07-01T00:00:00Z');
    expect(exported.app_version).toBe('web-test/9.9');
    expect(exported.device['kind']).toBe('arrayreader.sensor.device');
    expect(exported.device['schema_version']).toBe(1);
    const text = S.exportDeviceText(c, { exportedUtc: '2026-07-01T00:00:00Z', appVersion: 'web-test/9.9' });
    expect(text.endsWith('\n')).toBe(true);
    const parsed = S.parseDeviceDocument(text, { now: FIXED });
    expect(S.jsonDeepEqual(S.serializeDevice(parsed.device), S.serializeDevice(c))).toBe(true);
    // Archived state is local and cleared on export. | ZH: 归档不随导出。
    const archived = S.createDevice({ ...deviceInputFromDevice(c), archived: true, archivedUtc: '2026-06-02T00:00:00Z' }, { now: FIXED });
    expect(archived.archived).toBe(true);
    const expArchived = S.exportDevice(archived, { exportedUtc: '2026-07-01T00:00:00Z' });
    expect(expArchived.device['archived']).toBe(false);
    expect(expArchived.device['archived_utc']).toBe('');
  });

  it('supports revision subset export with precise references, default fixup and combo filtering', () => {
    const c = loadSample('sample_c_line_resistance_multi_revision').device;
    const only2 = S.exportDevice(c, { revisionIds: ['rev-c2'], exportedUtc: FIXED });
    const revs2 = only2.device['revisions'] as JsonObject[];
    expect(revs2.map((r) => r['revision_id'])).toEqual(['rev-c2']);
    expect(only2.device['default_revision_id']).toBe('rev-c2');
    expect((only2.device['combos'] as JsonObject[]).map((x) => x['combo_id'])).toEqual(['combo-c-9x9', 'combo-c-res-only']);
    const noDefault = S.exportDevice(c, { revisionIds: ['rev-c1', 'rev-c3'], exportedUtc: FIXED });
    expect((noDefault.device['revisions'] as JsonObject[]).map((r) => r['revision_id'])).toEqual(['rev-c1', 'rev-c3']);
    expect(noDefault.device['default_revision_id']).toBe('rev-c1');
    // combo-c-9x9 references rev-c2 -> dropped; resistance-only combo kept. | ZH: 悬空组合被移除。
    expect((noDefault.device['combos'] as JsonObject[]).map((x) => x['combo_id'])).toEqual(['combo-c-res-only']);
    expect(errorCode(() => S.exportDevice(c, { revisionIds: ['rev-missing'] }))).toBe('revision_not_found');
    expect(errorCode(() => S.exportDevice(c, { revisionIds: [] }))).toBe('revisions_required');
    const reserialized = S.parseDeviceDocument(only2, { now: FIXED }).device;
    expect(reserialized.revisions.map((r) => r.revision_id)).toEqual(['rev-c2']);
    expect(reserialized.combos.every((x) => !x.revision_id || x.revision_id === 'rev-c2')).toBe(true);
  });

  it('preserves unknown extra fields at device, revision, combo and nested metadata levels', () => {
    const extras = loadSample('web_created', 'web_extras_export.json').device;
    expect(extras.extra).toEqual({ future_device_field: { version: 2, flags: ['alpha'] }, source_app: 'web-extras-test' });
    expect(extras.revisions[0]!.extra).toEqual({ future_revision_field: 'keep-me', future_revision_object: { version: 2, flags: ['alpha'] } });
    expect(extras.combos[0]!.extra).toEqual({ future_combo_field: { keep: true, level: 2 } });
    expect(extras.combos[0]!.wiring.extra).toEqual({ future_wiring_field: 'keep-wiring' });
    expect(extras.combos[0]!.path.extra).toEqual({ future_path_field: 42 });
    expect(extras.zero_load!.extra).toEqual({ future_zero_load_field: 'keep-zero-load' });
    expect(extras.line_resistances!.extra).toEqual({ future_line_field: 'keep-line-resistance' });
    // Web export -> parse -> export keeps everything and matches the round-trip fixture. | ZH: 网页附加字段往返保留。
    const exported = S.exportDevice(extras, { exportedUtc: '2026-07-01T00:00:00Z', appVersion: 'web-test' });
    const reparsed = S.parseDeviceDocument(exported, { now: FIXED }).device;
    expect(S.jsonDeepEqual(S.serializeDevice(reparsed), S.serializeDevice(extras))).toBe(true);
    const reimportFixture = loadSample('web_created', 'web_extras_reimport.json').device;
    expect(S.jsonDeepEqual(S.serializeDevice(reimportFixture), S.serializeDevice(extras))).toBe(true);
    // Extras never override known fields on export. | ZH: 未知字段不会覆盖已知字段。
    const hacked: SensorDevice = { ...extras, extra: { name: 'HACKED', device_id: '00000000-0000-4000-8000-000000000000', future_device_field: 1 } };
    const doc = S.serializeDevice(hacked);
    expect(doc['name']).toBe(extras.name);
    expect(doc['device_id']).toBe(extras.device_id);
    expect(doc['future_device_field']).toBe(1);
    // Web-created fixture roundtrip (desktop re-export -> web re-import).
    const created = loadSample('web_created', 'web_created_export.json').device;
    const desktopRe = loadSample('web_created', 'desktop_reexport.json').device;
    const webRe = loadSample('web_created', 'web_reimport_export.json').device;
    expect(created.device_id).toBe('aaaaaaaa-2222-4222-8222-222222222222');
    expect(S.jsonDeepEqual(stripTimes(created), stripTimes(desktopRe))).toBe(true);
    expect(S.jsonDeepEqual(S.serializeDevice(desktopRe), S.serializeDevice(webRe))).toBe(true);
  });

  it('rejects malformed documents: schema, kind, UUID, size, JSON and encoding', () => {
    const doc = readJson('samples', 'sample_a_curve', 'desktop_library_device.json');
    expect(errorCode(() => S.parseDeviceDocument('not json'))).toBe('invalid_json');
    expect(errorCode(() => S.parseDeviceDocument('[]'))).toBe('device_not_object');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...doc, schema_version: 2 })))).toBe('unsupported_schema');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...doc, schema_version: '1' })))).toBe('schema_missing');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...doc, kind: 'arrayreader.wiring.preset.v1' })))).toBe('unknown_file_kind');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...doc, device_id: 'not-a-uuid' })))).toBe('invalid_uuid');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...doc, device_id: '11111111-1111-4111-8111-11111111111Z' })))).toBe('invalid_uuid');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...doc, name: '' })))).toBe('field_required');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...doc, name: 5 })))).toBe('field_not_string');
    // Uppercase / braced UUID is canonicalized like Python uuid.UUID. | ZH: UUID 规范化。
    const upper = S.parseDeviceDocument(frozen({ ...doc, device_id: '{11111111-1111-4111-8111-111111111111}'.toUpperCase() })).device;
    expect(upper.device_id).toBe('11111111-1111-4111-8111-111111111111');
    // Envelope errors.
    const env = readJson('samples', 'sample_a_curve', 'desktop_export.json');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...env, schema_version: 2 })))).toBe('unsupported_schema');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...env, device: null })))).toBe('missing_device');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...env, kind: 'arrayreader.wiring.preset.v1' })))).toBe('unknown_file_kind');
    // JSON constants / overflow are not strict JSON. | ZH: 非有限 JSON 被拒绝。
    expect(errorCode(() => S.parseDeviceDocument('{"schema_version":1,"kind":"arrayreader.sensor.device","x":NaN}'))).toBe('invalid_json');
    expect(errorCode(() => S.parseDeviceDocument('{"schema_version":1,"kind":"arrayreader.sensor.device","x":1e999}'))).toBe('invalid_json_value');
    expect(errorCode(() => S.parseDeviceDocument(frozen({ ...doc, unknown_extra: Number.POSITIVE_INFINITY })))).toBe('invalid_json_value');
    // BOM accepted; malformed UTF-8 rejected. | ZH: BOM 可读，坏 UTF-8 拒绝。
    expect(S.parseDeviceDocument('\uFEFF' + readText('samples', 'sample_a_curve', 'desktop_library_device.json')).device.device_id).toBe(SAMPLE_EXPECTED_IDS['sample_a_curve']);
    expect(errorCode(() => S.parseDeviceDocument(new Uint8Array([0xff, 0xfe, 0x00])))).toBe('bad_encoding');
    expect(S.parseDeviceDocument(new TextEncoder().encode(readText('samples', 'sample_a_curve', 'desktop_export.json'))).device.short_code).toBe('S01');
  });

  it('enforces byte and count limits (4 MiB device + 128 KiB envelope, 200 revisions, 20000 points)', () => {
    const doc = readJson('samples', 'sample_a_curve', 'desktop_library_device.json');
    // Direct device document over 4 MiB but under outer limit. | ZH: 设备文档超 4 MiB。
    const bigDevice = { ...doc, pad: 'x'.repeat(S.MAX_DEVICE_FILE_BYTES + 100) };
    expect(errorCode(() => S.parseDeviceDocument(bigDevice))).toBe('device_too_large');
    // Outer document over 4 MiB + 128 KiB. | ZH: 外层超限。
    expect(errorCode(() => S.parseDeviceDocument(' '.repeat(S.MAX_EXPORT_BYTES + 1)))).toBe('file_too_large');
    // Envelope with inner device over 4 MiB but outer under 4 MiB + 128 KiB. | ZH: 内层设备超限。
    const innerBig = { ...doc, pad: 'x'.repeat(S.MAX_DEVICE_FILE_BYTES + 200) };
    const envBig = { schema_version: 1, kind: 'arrayreader.sensor.device_export', exported_utc: FIXED, app_version: 't', device: innerBig };
    const envText = JSON.stringify(envBig);
    expect(S.utf8ByteLength(envText)).toBeLessThanOrEqual(S.MAX_EXPORT_BYTES);
    expect(errorCode(() => S.parseDeviceDocument(envText))).toBe('device_too_large');
    // 201 revisions. | ZH: 超过 200 修订。
    const rev0 = doc.revisions[0];
    const tooManyRevs = { ...doc, revisions: Array.from({ length: 201 }, (_, i) => ({ ...rev0, revision_id: 'r' + i, display_version: 'v' + (i + 1) })) };
    expect(errorCode(() => S.parseDeviceDocument(tooManyRevs))).toBe('too_many_revisions');
    // 20001 points. | ZH: 超过 20000 点。
    const pts: number[][] = [];
    for (let i = 0; i < 20001; i++) pts.push([100000 - i * 4, i]);
    const tooManyPts = { ...doc, revisions: [{ ...rev0, points: pts, data_digest: '', usable_range: null }] };
    expect(errorCode(() => S.parseDeviceDocument(tooManyPts))).toBe('too_many_points');
    // Export refuses oversized payloads too (inner device compact > 4 MiB).
    const a = loadSample('sample_a_curve').device;
    const withBigExtra: SensorDevice = { ...a, extra: { pad: 'x'.repeat(S.MAX_DEVICE_FILE_BYTES + 100) } };
    expect(errorCode(() => S.exportDevice(withBigExtra))).toBe('device_too_large');
  });

  it('rejects bad digests, ranges, duplicate/inconsistent revision IDs and dangling references', () => {
    const doc = readJson('samples', 'sample_a_curve', 'desktop_library_device.json');
    const rev = doc.revisions[0];
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, data_digest: 'sha256:' + '0'.repeat(64) }] }))).toBe('digest_mismatch');
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, data_digest: 123 }] }))).toBe('digest_mismatch');
    // Missing/empty digest and range are accepted and recomputed. | ZH: 缺省摘要/范围可重算。
    expect(S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, data_digest: '', usable_range: {} }] }).device.revisions[0]!.data_digest).toBe(KNOWN_DIGEST);
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, usable_range: { resistance_ohm: [2000, 100000], pressure_kpa: [0, 1000] } }] }))).toBe('range_mismatch');
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, usable_range: [2000, 100000] }] }))).toBe('range_mismatch');
    // Ranges within 1e-9 relative tolerance are accepted. | ZH: 容差内范围接受。
    expect(S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, usable_range: { resistance_ohm: [2000 * (1 + 5e-10), 100000], pressure_kpa: [50, 1000] } }] }).device.revisions[0]!.usable_range.resistance_ohm[0]).toBe(2000);
    // Stored units. | ZH: 存储单位。
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, unit_r: 'mΩ' }] }))).toBe('storage_unit_r');
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, unit_p: 'MPa' }] }))).toBe('storage_unit_p');
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, points: [[10000, 0], [10000, 10]] }] }))).toBe('duplicate_resistance');
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, points: [[100000, 50], [10000, 500], [2000, 100]] }] }))).toBe('pressure_not_monotonic');
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [{ ...rev, points: [[10000, 0]] }] }))).toBe('too_few_points');
    // Duplicate revision IDs / display versions.
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [rev, { ...rev }] }))).toBe('duplicate_revision_id');
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, revisions: [rev, { ...rev, revision_id: 'rev-a2' }] }))).toBe('duplicate_display_version');
    expect(errorCode(() => S.parseDeviceDocument({ ...doc, default_revision_id: 'missing' }))).toBe('default_revision_missing');
    // Missing display versions get v1, v2... | ZH: 显示版本自动分配。
    const noVersion = { ...doc, revisions: [{ ...rev, revision_id: 'r1', display_version: '', data_digest: '', usable_range: null }, { ...rev, revision_id: 'r2', display_version: '', data_digest: '', usable_range: null }], default_revision_id: '' };
    const assigned = S.parseDeviceDocument(noVersion).device;
    expect(assigned.revisions.map((r) => r.display_version)).toEqual(['v1', 'v2']);
    expect(assigned.default_revision_id).toBe('r1');
    // Combos: dangling revision, duplicate ids, bad basis, compensation gates.
    const cdoc = readJson('samples', 'sample_c_line_resistance_multi_revision', 'desktop_library_device.json');
    const combo = cdoc.combos[0];
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...combo, revision_id: 'missing' }] }))).toBe('combo_revision_missing');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [combo, { ...combo }] }))).toBe('combo_duplicate');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: Array.from({ length: 65 }, (_, i) => ({ ...combo, combo_id: 'c' + i })) }))).toBe('combo_limit');
    // cdoc default revision rev-c2 has model_processed basis; a legacy combo basis mismatches.
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...combo, curve_basis: 'legacy_unspecified' }] }))).toBe('basis_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...combo, compensation: { enabled: true, model_id: 'm', model_version: '1' } }] }))).toBe('compensation_enabled_unvalidated');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...combo, path: { ...combo.path, status: 'compensation_enabled' } }] }))).toBe('path_state_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...combo, path: { ...combo.path, status: 'unknown' } }] }))).toBe('path_state_invalid');
    // Path without measured values cannot claim measured; unknown values with measured reject.
    const c9 = cdoc.combos[1];
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...c9, combo_id: 'x', path: { status: 'measured', components: { cable_ohm: { state: 'unknown', value_ohm: null } }, equivalent_series_ohm: null } }] }))).toBe('path_state_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...c9, combo_id: 'x', path: { status: 'unknown', components: { cable_ohm: { state: 'measured', value_ohm: 1 } }, equivalent_series_ohm: null } }] }))).toBe('path_state_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...c9, combo_id: 'x', path: { status: 'unknown', components: { unknown_comp: { state: 'unknown', value_ohm: null } } } }] }))).toBe('path_component_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...c9, combo_id: 'x', geometry: { board_rows: -1 } }] }))).toBe('object_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...c9, combo_id: 'x', wiring: { source: 'bogus' } }] }))).toBe('wiring_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, combos: [{ ...c9, combo_id: 'x', wiring: { preset_version: -1 } }] }))).toBe('wiring_invalid');
  });

  it('rejects bad profile metadata (R0, line R, units, tags, short code, dims, extras)', () => {
    const cdoc = readJson('samples', 'sample_c_line_resistance_multi_revision', 'desktop_library_device.json');
    const zero = cdoc.zero_load;
    const line = cdoc.line_resistances;
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, zero_load: { ...zero, versions: [{ ...zero.versions[0], explicit: false }] } }))).toBe('zero_load_explicit_required');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, zero_load: { ...zero, versions: [zero.versions[0], { ...zero.versions[0] }] } }))).toBe('duplicate_id');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, zero_load: { ...zero, active_version_id: 'nope' } }))).toBe('zero_load_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, zero_load: { ...zero, versions: [{ ...zero.versions[0], baseline: [{ sensor_row: 1, sensor_col: 1, r_ohm: 1, r_min: 0, r_max: 2 }, { sensor_row: 1, sensor_col: 1, r_ohm: 2, r_min: 0, r_max: 2 }] }] } }))).toBe('duplicate_id');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, zero_load: { ...zero, versions: [{ ...zero.versions[0], baseline: [{ sensor_row: 10, sensor_col: 1, r_ohm: 1, r_min: null, r_max: null }] }] } }))).toBe('zero_load_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, zero_load: { ...zero, versions: [{ ...zero.versions[0], baseline: [{ sensor_row: 1, sensor_col: 1, r_ohm: 1, r_min: 5, r_max: 2 }] }] } }))).toBe('zero_load_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, zero_load: { ...zero, versions: [{ ...zero.versions[0], baseline: [{ sensor_row: 1, sensor_col: 1, r_ohm: -1, r_min: null, r_max: null }] }] } }))).toBe('number_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, line_resistances: { ...line, rows: [{ line: 1, ohm: 20 }, { line: 1, ohm: 21 }] } }))).toBe('duplicate_id');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, line_resistances: { ...line, rows: [{ line: 10, ohm: 20 }] } }))).toBe('line_r_line_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...cdoc, line_resistances: { ...line, rows: [{ line: 1, ohm: -1 }] } }))).toBe('number_invalid');
    // Unit metadata must be unambiguous; storage units fixed.
    const adoc = readJson('samples', 'sample_a_curve', 'desktop_library_device.json');
    const arev = adoc.revisions[0];
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, revisions: [{ ...arev, input_unit_r: 'mω' }] }))).toBe('unit_ambiguous');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, revisions: [{ ...arev, input_unit_p: 'mpa' }] }))).toBe('unit_ambiguous');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, revisions: [{ ...arev, input_unit_r: 'GΩ' }] }))).toBe('unit_unsupported');
    // Tags / short code / array dims / profile version / extras.
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, tags: Array.from({ length: 33 }, (_, i) => 't' + i) }))).toBe('too_many_tags');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, tags: ['x'.repeat(41)] }))).toBe('field_too_long');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, short_code: 'bad/code' }))).toBe('short_code_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, short_code: 'x'.repeat(25) }))).toBe('short_code_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, array_rows: 12, array_cols: null }))).toBe('array_dims_pair');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, array_rows: 0 }))).toBe('invalid_array_dim');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, array_rows: 4097, array_cols: 12 }))).toBe('invalid_array_dim');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, profile_version: -1 }))).toBe('object_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, profile_version: 101 }))).toBe('object_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, profile_version: true }))).toBe('object_invalid');
    expect(errorCode(() => S.parseDeviceDocument({ ...adoc, extra_bad: { nested: [1, { fn: undefined }] } }))).toBe('invalid_json_value');
    // Ambiguous revision direction goes to other + raw; valid aliases normalized.
    const dirRaw1 = clone(arev);
    delete dirRaw1['direction_code'];
    delete dirRaw1['direction_raw'];
    dirRaw1['direction'] = '升压';
    const customDir = S.parseDeviceDocument({ ...adoc, revisions: [dirRaw1] }).device.revisions[0]!;
    expect([customDir.direction_code, customDir.direction_raw]).toEqual(['load', '']);
    const dirRaw2 = clone(arev);
    delete dirRaw2['direction_code'];
    delete dirRaw2['direction_raw'];
    dirRaw2['direction'] = 'custom label';
    const otherDir = S.parseDeviceDocument({ ...adoc, revisions: [dirRaw2] }).device.revisions[0]!;
    expect([otherDir.direction_code, otherDir.direction_raw]).toEqual(['other', 'custom label']);
  });

  it('is pure: never mutates frozen inputs, and failures leave no partial result', () => {
    const raw = frozen(readJson('samples', 'sample_c_line_resistance_multi_revision', 'desktop_export.json'));
    const before = JSON.stringify(raw);
    const parsed = S.parseDeviceDocument(raw, { now: FIXED });
    expect(parsed.device.revisions.length).toBe(3);
    expect(JSON.stringify(raw)).toBe(before);
    const badRaw = readJson('samples', 'sample_a_curve', 'desktop_export.json');
    const badBefore = JSON.stringify(badRaw);
    badRaw.device.revisions[0].data_digest = 'sha256:bad';
    const badText = JSON.stringify(badRaw);
    expect(badBefore.includes('fece735b')).toBe(true);
    expect(errorCode(() => S.parseDeviceDocument(badText, { now: FIXED }))).toBe('digest_mismatch');
    const safe = S.safeParseDeviceDocument(badText, { now: FIXED });
    expect(safe.ok).toBe(false);
    expect((safe as { ok: false; error: Error }).error.name).toBe('SensorValidationError');
    const safeOk = S.safeParseDeviceDocument(frozen(readJson('samples', 'sample_a_curve', 'desktop_export.json')), { now: FIXED });
    expect(safeOk.ok).toBe(true);
  });
});

function deviceInputFromDevice(device: SensorDevice): S.CreateDeviceInput {
  return {
    deviceId: device.device_id,
    name: device.name,
    revisions: device.revisions,
    defaultRevisionId: device.default_revision_id,
    model: device.model,
    vendor: device.vendor,
    batch: device.batch,
    serial: device.serial,
    tags: [...device.tags],
    notes: device.notes,
    arrayRows: device.array_rows,
    arrayCols: device.array_cols,
    createdUtc: device.created_utc,
    updatedUtc: device.updated_utc,
    archived: device.archived,
    archivedUtc: device.archived_utc,
    shortCode: device.short_code,
    adapter: device.adapter,
    profileVersion: device.profile_version,
    zeroLoad: device.zero_load === null ? undefined : S.serializeZeroLoad(device.zero_load),
    lineResistances: device.line_resistances === null ? undefined : S.serializeLineResistances(device.line_resistances),
    combos: device.combos.map((c) => S.serializeCombo(c)),
    extras: device.extra,
  };
}

describe('Creation APIs and parsing helpers', () => {
  it('createRevision/parseRevision/serializeRevision behave like make_revision', () => {
    const ids = { uuid: () => '00000000-0000-4000-8000-000000000001', hex32: () => 'ab'.repeat(16) };
    const rev = S.createRevision({ points: [[2000, 1000], [100000, 50], [10000, 500]], createdUtc: '2026-01-01T00:00:00Z' }, { ids });
    expect(rev.points).toEqual(KNOWN_POINTS);
    expect(rev.data_digest).toBe(KNOWN_DIGEST);
    expect(rev.revision_id).toBe('rev-' + 'ab'.repeat(16));
    expect(rev.display_version).toBe('');
    expect(rev.method).toBe('pchip');
    expect(rev.direction_code).toBe('unspecified');
    expect(rev.input_unit_r).toBe('Ω');
    expect(rev.input_unit_p).toBe('kPa');
    expect(rev.resistance_basis).toBe('legacy_unspecified');
    expect(rev.usable_range).toEqual({ resistance_ohm: [2000, 100000], pressure_kpa: [50, 1000] });
    expect(errorCode(() => S.createRevision({ points: KNOWN_POINTS, method: 'spline' }))).toBe('unknown_method');
    expect(errorCode(() => S.createRevision({ points: KNOWN_POINTS, inputUnitR: 'mω' }))).toBe('unit_ambiguous');
    // From input units.
    const fromUnits = S.createRevisionFromUnits({ points: [[100, 0.05], [10, 0.5], [2, 1]], resistanceUnit: 'kΩ', pressureUnit: 'MPa', revisionId: 'rev-u', displayVersion: 'v1', createdUtc: '2026-01-01T00:00:00Z' }, { ids });
    expect(fromUnits.points).toEqual(KNOWN_POINTS);
    expect(fromUnits.input_unit_r).toBe('kΩ');
    expect(fromUnits.input_unit_p).toBe('MPa');
    expect(fromUnits.data_digest).toBe(KNOWN_DIGEST);
    expect(errorCode(() => S.createRevisionFromUnits({ points: [[100, 0.05], [10, 0.5]], resistanceUnit: 'mω', pressureUnit: 'kPa' }))).toBe('unit_ambiguous');
    // parse/serialize roundtrip and aliases.
    const doc = S.serializeRevision(rev);
    expect(doc['revision_id']).toBe(rev.revision_id);
    expect('resistance_basis' in doc).toBe(false);
    const parsed = S.parseRevision(doc, { now: FIXED });
    expect(parsed.data_digest).toBe(KNOWN_DIGEST);
    const alias = S.parseRevision({ version: 'v7', created: '2026-01-02T00:00:00Z', source: 'dir/sub/curve.csv', resistance_unit: 'kΩ', pressure_unit: 'MPa', points: KNOWN_POINTS, compatibility: { a: 1 }, direction: '加载' }, { now: FIXED, ids });
    expect(alias.display_version).toBe('v7');
    expect(alias.source_name).toBe('curve.csv');
    expect(alias.input_unit_r).toBe('kΩ');
    expect(alias.input_unit_p).toBe('MPa');
    expect(alias.compat).toEqual({ a: 1 });
    expect(alias.direction_code).toBe('load');
    expect(alias.direction_raw).toBe('');
  });

  it('createDevice/createProfile validate, assign versions/default/short codes and keep extras', () => {
    const ids = { uuid: () => '12345678-1234-4123-8123-123456789abc', hex32: () => 'cd'.repeat(16) };
    const r1 = S.createRevision({ points: KNOWN_POINTS, revisionId: 'r1', createdUtc: FIXED });
    const r2 = S.createRevision({ points: [[150000, 0], [30000, 200], [8000, 600]], revisionId: 'r2', createdUtc: FIXED });
    const dev = S.createDevice({ name: 'Synthetic X', revisions: [r1, r2], model: 'M', tags: ['a'], createdUtc: FIXED, updatedUtc: FIXED }, { ids, now: FIXED });
    expect(dev.device_id).toBe('12345678-1234-4123-8123-123456789abc');
    expect(dev.revisions.map((r) => r.display_version)).toEqual(['v1', 'v2']);
    expect(dev.default_revision_id).toBe('r1');
    expect(dev.profile_version).toBe(0);
    expect(dev.short_code).toBe('');
    expect(errorCode(() => S.createDevice({ name: 'No revisions' }))).toBe('revisions_required');
    expect(errorCode(() => S.createDevice({ name: '  ', revisions: [r1] }))).toBe('field_required');
    const autoProfile = S.createDevice({ name: 'Profile marker', revisions: [r1], shortCode: 'S09' });
    expect(autoProfile.profile_version).toBe(1);
    expect(autoProfile.short_code).toBe('S09');
    // Extras preserved and validated. | ZH: 附加字段保留并校验。
    const withExtras = S.createDevice({ name: 'Extras', revisions: [r1], shortCode: 'S10', extras: { future: { a: 1 } } }, { now: FIXED });
    expect(withExtras.extra).toEqual({ future: { a: 1 } });
    expect(S.serializeDevice(withExtras)['future']).toEqual({ a: 1 });
    expect(errorCode(() => S.createDevice({ name: 'Bad extras', revisions: [r1], shortCode: 'S11', extras: { bad: Number.NaN } }))).toBe('invalid_json_value');
    // Resistance-only profile, auto short codes and default display version v1.
    const profile = S.createProfile({ name: 'Only R', arrayRows: 9, arrayCols: 9, existingShortCodes: ['S01', 'S02'], createdUtc: FIXED, updatedUtc: FIXED, adapter: 'AD' }, { now: FIXED });
    expect(profile.revisions).toEqual([]);
    expect(profile.default_revision_id).toBe('');
    expect(profile.profile_version).toBe(1);
    expect(profile.short_code).toBe('S03');
    const curveProfile = S.createProfile({ name: 'Curve', curve: { points: KNOWN_POINTS, revisionId: 'rc', createdUtc: FIXED }, createdUtc: FIXED, updatedUtc: FIXED }, { now: FIXED });
    expect(curveProfile.revisions[0]!.display_version).toBe('v1');
    expect(curveProfile.revisions[0]!.revision_id).toBe('rc');
    expect(curveProfile.profile_version).toBe(1);
    expect(curveProfile.short_code).toBe('S01');
    expect(errorCode(() => S.createProfile({ name: 'Both', curve: { points: KNOWN_POINTS }, revision: r1 }))).toBe('combo_invalid');
    expect(S.nextShortCode(['S01', 's02', 'S04'])).toBe('S03');
    expect(S.deviceShortCode({ device_id: 'abcdef12-0000-4000-8000-000000000000', short_code: '' })).toBe('S-ABCD');
    expect(S.deviceShortCode({ device_id: 'abcdef12-0000-4000-8000-000000000000', short_code: 'S42' })).toBe('S42');
  });

  it('parseDeviceDocument accepts text/bytes/object and reports metrics; exportDeviceText is pretty JSON', () => {
    const text = readText('samples', 'sample_a_curve', 'desktop_export.json');
    const fromText = S.parseDeviceDocument(text, { now: FIXED });
    const fromBytes = S.parseDeviceDocument(new TextEncoder().encode(text), { now: FIXED });
    const fromObj = S.parseDeviceDocument(JSON.parse(text), { now: FIXED });
    expect(fromText.bytes).toBe(S.utf8ByteLength(text));
    expect(fromBytes.bytes).toBe(fromText.bytes);
    expect(fromObj.bytes).toBeGreaterThan(0);
    expect(fromText.device_bytes).toBeLessThanOrEqual(S.MAX_DEVICE_FILE_BYTES);
    expect(S.jsonDeepEqual(S.serializeDevice(fromText.device), S.serializeDevice(fromObj.device))).toBe(true);
    expect(fromText.envelope!.exported_utc).toBe('2026-06-01T08:00:00Z');
    expect(fromText.envelope!.app_version).toBe('1.3.2');
    const pretty = S.exportDeviceText(fromText.device, { exportedUtc: '2026-07-01T00:00:00Z', appVersion: 't' });
    expect(pretty).toContain('\n  "schema_version": 1');
    expect(JSON.parse(pretty).kind).toBe('arrayreader.sensor.device_export');
    // Envelope unknown fields are preserved in parsed envelope meta. | ZH: 信封未知字段保留。
    const withEnvExtra = JSON.parse(text);
    withEnvExtra.note = 'keep';
    const envParsed = S.parseDeviceDocument(withEnvExtra, { now: FIXED });
    expect(envParsed.envelope!.extra).toEqual({ note: 'keep' });
  });

  it('parseDeviceDocument rejects combos/nested metadata that desktop rejects; accepts safe defaults', () => {
    const r = S.createRevision({ points: KNOWN_POINTS, revisionId: 'r1', displayVersion: 'v1', createdUtc: FIXED });
    const dev = S.createDevice({
      name: 'Combo defaults', revisions: [r], shortCode: 'S20', createdUtc: FIXED, updatedUtc: FIXED,
      combos: [{ combo_id: 'c1', name: 'c', revision_id: 'r1' }],
    }, { now: FIXED });
    const c = dev.combos[0]!;
    expect(c.curve_basis).toBe('legacy_unspecified');
    expect(c.wiring.source).toBe('default');
    expect(c.wiring.confirmed).toBe(true);
    expect(c.wiring.preset_version).toBeNull();
    expect(c.wiring.snapshot).toBeNull();
    expect(c.path.status).toBe('unknown');
    expect(c.path.components.cable_ohm).toEqual({ state: 'unknown', value_ohm: null, source: '', note: '', extra: {} });
    expect(c.compensation.enabled).toBe(false);
    expect(c.compatibility).toEqual({});
    expect(c.adapter).toBe('');
    // Swipe wiring is not confirmed by default; explicit confirmed=true overrides. | ZH: 划线默认未确认。
    const swipe = S.createDevice({ name: 'Swipe', revisions: [r], shortCode: 'S21', combos: [{ combo_id: 'c1', revision_id: 'r1', wiring: { source: 'swipe' } }] }, { now: FIXED }).combos[0]!;
    expect(swipe.wiring.confirmed).toBe(false);
    const swipeConfirmed = S.createDevice({ name: 'Swipe2', revisions: [r], shortCode: 'S22', combos: [{ combo_id: 'c1', revision_id: 'r1', wiring: { source: 'swipe', confirmed: true } }] }, { now: FIXED }).combos[0]!;
    expect(swipeConfirmed.wiring.confirmed).toBe(true);
  });
});

// ===========================================================================
describe('Wiring mapping: small arrays, 9x9 subset, 2x3 asymmetric, 32x32 interleaved', () => {
  const mvec = readJson<{ cases: Array<{ name: string; mapping_id: string; board_rows: number; board_cols: number; sensor_rows: number; sensor_cols: number; axis_swap: boolean; row_to_sensor: Array<number | null>; col_to_sensor: Array<number | null>; row_to_sensor0: Array<number | null>; col_to_sensor0: Array<number | null>; unused_board_rows: number[]; unused_board_cols: number[]; sensor_row_to_board: number[]; sensor_col_to_board: number[]; board_to_sensor: Array<[number, number] | null>; sensor_to_board: Array<[number, number] | null> }>; prompt_checks: Array<{ board?: [number, number]; sensor?: [number, number] }> }>('vectors', 'python_mapping_vectors.json');
  const promptRows: Array<number | null> = [2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];
  const promptCols: Array<number | null> = [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4];

  it('matches the documented 9x9 example (board R5/C9 -> sensor R1/C1, R2/C10 -> R9/C9)', () => {
    const m = S.buildMapping({ boardRows: 12, boardCols: 12, row_to_sensor: promptRows, col_to_sensor: promptCols });
    expect([m.boardRows, m.boardCols, m.sensorRows, m.sensorCols]).toEqual([12, 12, 9, 9]);
    expect(S.boardCellToSensor(m, 5, 9)).toEqual({ sensorRow: 1, sensorCol: 1 });
    expect(S.boardCellToSensor(m, 2, 10)).toEqual({ sensorRow: 9, sensorCol: 9 });
    expect(S.sensorCellToBoard(m, 1, 1)).toEqual({ boardRow: 5, boardCol: 9 });
    expect(S.sensorCellToBoard(m, 9, 9)).toEqual({ boardRow: 2, boardCol: 10 });
    expect(m.unused_board_rows).toEqual([6, 9, 11]);
    expect(m.unused_board_cols).toEqual([3, 8, 11]);
    expect(S.boardCellToSensor(m, 6, 1)).toBeNull();
    expect(S.boardCellToSensor(m, 1, 3)).toBeNull();
    expect(S.boardCellToSensor(m, 0, 1)).toBeNull();
    expect(S.boardCellToSensor(m, 13, 1)).toBeNull();
    expect(S.sensorCellToBoard(m, 10, 1)).toBeNull();
    // Cartesian product: 9x9 = 81 logical points; full board frame = 12x12 = 144 values.
    const points = S.sensorPoints(m);
    expect(points.length).toBe(81);
    for (const p of points) {
      const back = S.boardCellToSensor(m, p.boardRow, p.boardCol)!;
      expect([back.sensorRow, back.sensorCol]).toEqual([p.sensorRow, p.sensorCol]);
    }
    const frame = Array.from({ length: 144 }, (_, i) => i + 1);
    const sensorFrame = S.mapBoardFrameToSensor(frame, m);
    expect(sensorFrame.length).toBe(81);
    expect(sensorFrame[0]).toBe(frame[56]); // board R5/C9 -> flat (5-1)*12+(9-1)=56 -> sensor R1C1
    expect(sensorFrame[80]).toBe(frame[21]); // board R2/C10 -> flat 21 -> sensor R9C9
    expect(points[0]).toMatchObject({ sensorRow: 1, sensorCol: 1, boardRow: 5, boardCol: 9, boardFlatIndex: 56, sensorFlatIndex: 0 });
    expect(points[80]).toMatchObject({ sensorRow: 9, sensorCol: 9, boardRow: 2, boardCol: 10, boardFlatIndex: 21, sensorFlatIndex: 80 });
    expect(frame.length).toBe(144); // full frame unchanged / still stored
    // Round-trip board -> sensor -> board with unused cells preserved.
    const restored = S.mapSensorFrameToBoard(sensorFrame, m);
    expect(restored.length).toBe(144);
    expect(restored[56]).toBe(frame[56]);
    expect(restored[21]).toBe(frame[21]);
    expect(restored[0]).toBe(frame[0]); // board R1/C1 is connected (row1->2, col1->5)
    expect(restored[60]).toBeNull(); // board R6/C1: row 6 is unused
  });

  it('preserves raw full frame and unused cells; logical subset order is sensor row-major', () => {
    const m = S.buildMapping({ boardRows: 12, boardCols: 12, row_to_sensor: promptRows, col_to_sensor: promptCols });
    const frame = Array.from({ length: 144 }, (_, i) => ({ raw: i, tag: 'b' + i }));
    const copy = clone(frame);
    const sensorFrame = S.mapBoardFrameToSensor(frame, m);
    expect(sensorFrame.length).toBe(81);
    expect(frame).toEqual(copy); // input not mutated
    expect(sensorFrame[0]).toEqual({ raw: 56, tag: 'b56' });
    // Fill every unused cell with a live-reading sentinel; mapping must ignore them.
    const base = S.mapBoardFrameToSensor(frame, m);
    const dirty = clone(frame);
    for (let r = 0; r < 12; r++) for (let c = 0; c < 12; c++) if (m.row_to_sensor[r] === null || m.col_to_sensor[c] === null) dirty[r * 12 + c] = { raw: 999999, tag: 'garbage' };
    expect(S.mapBoardFrameToSensor(dirty, m)).toEqual(base);
    // sensor row-major order: R1C1..R1C9 then R2C1...
    const pts = S.sensorPoints(m);
    for (let i = 0; i < 9; i++) expect(pts[i]).toMatchObject({ sensorRow: 1, sensorCol: i + 1 });
    for (let i = 9; i < 18; i++) expect(pts[i]).toMatchObject({ sensorRow: 2, sensorCol: i - 8 });
    // Reconstruct preserving unused raw values (garbage retained).
    const updated = sensorFrame.map((v) => ({ raw: (v as { raw: number }).raw + 1000, tag: 's' }));
    const merged = S.mapSensorFrameToBoardPreservingUnused(updated, dirty, m);
    expect(merged.length).toBe(144);
    expect(merged[56]).toEqual({ raw: 1056, tag: 's' });
    const unusedFlat = (m.unusedRows[0]! * 12) + 0;
    expect(merged[unusedFlat]).toEqual({ raw: 999999, tag: 'garbage' });
    expect(S.mapBoardFrameToSensor(merged, m)).toEqual(updated);
    expect(errorCode(() => S.mapBoardFrameToSensor(frame.slice(0, 143), m))).toBe('frame_size_mismatch');
    expect(errorCode(() => S.mapSensorFrameToBoard(sensorFrame.slice(0, 80), m))).toBe('frame_size_mismatch');
  });

  it('matches all desktop Python mapping vectors (9x9, 2x3 asymmetric, 32x32 interleaved)', () => {
    for (const c of mvec.cases) {
      const m = S.buildMapping({
        boardRows: c.board_rows, boardCols: c.board_cols, row_to_sensor: c.row_to_sensor, col_to_sensor: c.col_to_sensor,
        boardId: c.mapping_id, mappingId: c.mapping_id, mappingVersion: 1,
      });
      expect([m.sensorRows, m.sensorCols], c.name).toEqual([c.sensor_rows, c.sensor_cols]);
      expect(m.row_to_sensor).toEqual(c.row_to_sensor);
      expect(m.col_to_sensor).toEqual(c.col_to_sensor);
      expect(m.row_to_sensor0).toEqual(c.row_to_sensor0);
      expect(m.col_to_sensor0).toEqual(c.col_to_sensor0);
      expect(m.unused_board_rows).toEqual(c.unused_board_rows);
      expect(m.unused_board_cols).toEqual(c.unused_board_cols);
      expect(m.sensor_row_to_board).toEqual(c.sensor_row_to_board);
      expect(m.sensor_col_to_board).toEqual(c.sensor_col_to_board);
      let idx = 0;
      for (let br = 1; br <= c.board_rows; br++) {
        for (let bc = 1; bc <= c.board_cols; bc++) {
          const got = S.boardCellToSensor(m, br, bc);
          const exp = c.board_to_sensor[idx]!;
          if (exp === null) expect(got, c.name + ' board ' + br + ',' + bc).toBeNull();
          else expect([got!.sensorRow, got!.sensorCol], c.name + ' board ' + br + ',' + bc).toEqual(exp);
          idx++;
        }
      }
      idx = 0;
      for (let sr = 1; sr <= c.sensor_rows; sr++) {
        for (let sc = 1; sc <= c.sensor_cols; sc++) {
          const got = S.sensorCellToBoard(m, sr, sc)!;
          expect([got.boardRow, got.boardCol], c.name + ' sensor ' + sr + ',' + sc).toEqual(c.sensor_to_board[idx]!);
          idx++;
        }
      }
      expect(S.sensorPoints(m).length).toBe(c.sensor_rows * c.sensor_cols);
    }
    // 2x3 asymmetric concrete checks: board 4x5, sensor 2x3.
    const m23 = S.buildMapping({ boardRows: 4, boardCols: 5, row_to_sensor: [2, null, 1, null], col_to_sensor: [3, null, 1, 2, null] });
    expect([m23.sensorRows, m23.sensorCols]).toEqual([2, 3]);
    expect(S.boardCellToSensor(m23, 3, 3)).toEqual({ sensorRow: 1, sensorCol: 1 });
    expect(S.boardCellToSensor(m23, 1, 1)).toEqual({ sensorRow: 2, sensorCol: 3 });
    expect(S.sensorCellToBoard(m23, 2, 3)).toEqual({ boardRow: 1, boardCol: 1 });
    expect(S.boardCellToSensor(m23, 4, 1)).toBeNull();
    const sensorOrder = S.sensorPoints(m23).map((p) => [p.sensorRow, p.sensorCol, p.boardFlatIndex]);
    expect(sensorOrder).toEqual([[1, 1, 12], [1, 2, 13], [1, 3, 10], [2, 1, 2], [2, 2, 3], [2, 3, 0]]);
    const frame20 = Array.from({ length: 20 }, (_, i) => i);
    expect(S.mapBoardFrameToSensor(frame20, m23)).toEqual([12, 13, 10, 2, 3, 0]);
    // 32x32 interleaved logical coordinates are identity (protocol already interleaves P ports). | ZH: 32x32 逻辑恒等。
    const m32 = S.identityMapping(32, 32, { boardId: 'sim32_virtual', profileId: '32x32_interleaved' });
    expect(S.boardCellToSensor(m32, 1, 1)).toEqual({ sensorRow: 1, sensorCol: 1 });
    expect(S.boardCellToSensor(m32, 32, 32)).toEqual({ sensorRow: 32, sensorCol: 32 });
    expect(S.sensorPoints(m32).length).toBe(1024);
    expect(S.boardCellToSensor(m32, 5, 9)).toEqual({ sensorRow: 5, sensorCol: 9 });
  });

  it('supports axis swap consistently with inverse and cartesian product', () => {
    const m = S.buildMapping({ boardRows: 3, boardCols: 3, axisSwap: true, row_to_sensor: [2, null, 1], col_to_sensor: [1, null, 2] });
    // axis swap: row targets are sensor cols; col targets are sensor rows. | ZH: 轴互换。
    expect([m.sensorRows, m.sensorCols]).toEqual([2, 2]);
    // board (1,1): row target 2, col target 1 -> swapped -> sensor (colTarget=1, rowTarget=2) = R1C2
    expect(S.boardCellToSensor(m, 1, 1)).toEqual({ sensorRow: 1, sensorCol: 2 });
    // board (3,3): row target 1, col target 2 -> sensor (2, 1) = R2C1
    expect(S.boardCellToSensor(m, 3, 3)).toEqual({ sensorRow: 2, sensorCol: 1 });
    expect(S.sensorCellToBoard(m, 1, 2)).toEqual({ boardRow: 1, boardCol: 1 });
    expect(S.sensorCellToBoard(m, 2, 1)).toEqual({ boardRow: 3, boardCol: 3 });
    // Under axis swap sensor rows come from board columns and sensor cols from board rows (desktop semantics).
    expect(m.sensor_row_to_board).toEqual([1, 3]);
    expect(m.sensor_col_to_board).toEqual([3, 1]);
    expect(m.unused_board_rows).toEqual([2]);
    expect(m.unused_board_cols).toEqual([2]);
    for (let sr = 1; sr <= 2; sr++) for (let sc = 1; sc <= 2; sc++) {
      const b = S.sensorCellToBoard(m, sr, sc)!;
      expect(S.boardCellToSensor(m, b.boardRow, b.boardCol)).toEqual({ sensorRow: sr, sensorCol: sc });
    }
    const frame = Array.from({ length: 9 }, (_, i) => i);
    const sensorFrame = S.mapBoardFrameToSensor(frame, m);
    expect(sensorFrame.length).toBe(4);
    // sensor R1C1 -> board R3C1 (flat 6); R1C2 -> board R1C1 (flat 0); R2C1 -> board R3C3 (flat 8); R2C2 -> board R1C3 (flat 2)
    expect(sensorFrame).toEqual([6, 0, 8, 2]);
  });

  it('validateMapping rejects duplicates, out-of-range, bad lengths and size mismatches without partial mapping', () => {
    const m = S.validateMapping({ boardRows: 3, boardCols: 2, row_to_sensor: [1, null, 2], col_to_sensor: [2, 1] });
    expect(m.ok).toBe(true);
    expect(m.mapping).not.toBeNull();
    const cases: Array<[unknown, string]> = [
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [1, null, 1], col_to_sensor: [2, 1] }, 'duplicate_target'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [1, 2, 4], col_to_sensor: [2, 1] }, 'target_out_of_range'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [0, 2, 1], col_to_sensor: [2, 1] }, 'target_out_of_range'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [1, null], col_to_sensor: [2, 1] }, 'missing_lines'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [1, null, 2, 3], col_to_sensor: [2, 1] }, 'too_many_lines'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [1, 2.5, 2], col_to_sensor: [2, 1] }, 'invalid_value'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [1, 'x', 2], col_to_sensor: [2, 1] }, 'invalid_value'],
      [{ boardRows: 0, boardCols: 2, row_to_sensor: [], col_to_sensor: [1, 2] }, 'invalid_board_size'],
      [{ boardRows: 128, boardCols: 2, row_to_sensor: [], col_to_sensor: [1, 2] }, 'invalid_board_size'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [1, null, 2], col_to_sensor: [2, 1], sensorRows: 3 }, 'sensor_size_mismatch'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [1, null, 2], col_to_sensor: [2, 1], sensorRows: 2, sensorCols: 3 }, 'sensor_size_mismatch'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [null, null, null], col_to_sensor: [2, 1] }, 'sensor_size_mismatch'],
      [{ boardRows: 3, boardCols: 2, row_to_sensor: [1, null, 2], col_to_sensor: [2, 1], axisSwap: 'yes' }, 'invalid_axis_swap'],
    ];
    for (const [input, code] of cases) {
      const res = S.validateMapping(input);
      expect(res.ok, JSON.stringify(input)).toBe(false);
      expect(res.mapping).toBeNull();
      expect(res.issues.some((i) => i.code === code), JSON.stringify(input) + ' -> ' + JSON.stringify(res.issues)).toBe(true);
      let caught: any = null;
      try { S.buildMapping(input as S.MappingInput); } catch (err) { caught = err; }
      expect(caught).not.toBeNull();
      expect(caught.name).toBe('MappingValidationError');
      expect(caught.code).toBe('mapping_invalid');
      expect(Array.isArray(caught.issues)).toBe(true);
    }
    expect(errorCode(() => S.buildMapping(null as unknown as S.MappingInput))).toBe('mapping_invalid');
  });
});

// ===========================================================================
describe('Wiring preset/snapshot interchange and document distinction', () => {
  const presetDirs = readdirSync(path.join(FIXTURE_DIR, 'presets'), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).sort();

  it('parses and round-trips every desktop wiring preset (9x9, 2x3, 32x32 interleaved)', () => {
    expect(presetDirs).toEqual(['preset_2x3_asymmetric', 'preset_32x32_interleaved', 'preset_9x9_subset', 'web_created']);
    for (const dir of ['preset_9x9_subset', 'preset_2x3_asymmetric', 'preset_32x32_interleaved']) {
      const text = readText('presets', dir, 'desktop_preset.json');
      expect(S.detectWiringDocumentKind(JSON.parse(text))).toBe('preset');
      const parsed = S.parseWiringPresetDocument(JSON.parse(text), { now: FIXED });
      expect(parsed.schema).toBe('arrayreader.wiring.preset.v1');
      expect(S.detectWiringDocumentKind(parsed.mapping.raw)).toBe('snapshot');
      // Web round1 export equals desktop preset. | ZH: 网页导出保持桌面预设内容。
      const web = readJson('presets', dir, 'web_preset.json');
      const exported = S.exportWiringPreset(parsed);
      expect(S.jsonDeepEqual(exported, web)).toBe(true);
      expect(exported['schema']).toBe('arrayreader.wiring.preset.v1');
      expect((exported['mapping'] as JsonObject)['schema']).toBe('arrayreader.wiring.snapshot.v1');
      expect(exported['id']).toBe(parsed.id);
      expect(exported['version']).toBe(parsed.version);
      expect(S.jsonDeepEqual(exported['row_to_sensor'], (exported['mapping'] as JsonObject)['row_to_sensor'])).toBe(true);
      // Desktop re-export parsed after allowed normalizations.
      const des = readJson('presets', dir, 'desktop_reexport.json');
      const desParsed = S.parseWiringPresetDocument(des, { now: FIXED });
      expect(desParsed.id).toBe(parsed.id);
      expect(desParsed.name).toBe(parsed.name);
      expect(desParsed.version).toBe(parsed.version);
      expect(desParsed.mapping.mapping.row_to_sensor).toEqual(parsed.mapping.mapping.row_to_sensor);
      expect(desParsed.mapping.mapping.col_to_sensor).toEqual(parsed.mapping.mapping.col_to_sensor);
      expect(desParsed.mapping.mapping.sensorRows).toBe(parsed.mapping.mapping.sensorRows);
      expect(desParsed.mapping.mapping.sensorCols).toBe(parsed.mapping.mapping.sensorCols);
      expect(desParsed.mapping.mapping.unused_board_rows).toEqual(parsed.mapping.mapping.unused_board_rows);
      expect(desParsed.tags).toEqual(parsed.tags);
      expect(desParsed.notes).toEqual(parsed.notes);
      // Web re-import of desktop re-export equals desktop re-export through export. | ZH: 网页回读等价。
      const reimport = readJson('presets', dir, 'web_reimport_preset.json');
      expect(S.jsonDeepEqual(S.exportWiringPreset(desParsed), reimport)).toBe(true);
      // Text export ends with LF and parses. | ZH: 文本导出。
      const exportedText = S.exportWiringPresetText(parsed);
      expect(exportedText.endsWith('\n')).toBe(true);
      const reparsedPreset = S.parseWiringPresetDocument(JSON.parse(exportedText), { now: FIXED });
      expect(reparsedPreset.id).toBe(parsed.id);
    }
  });

  it('parses the 32x32 interleaved preset with SIM32 pin facts and preserves them', () => {
    const raw = readJson('presets', 'preset_32x32_interleaved', 'desktop_preset.json');
    const parsed = S.parseWiringPresetDocument(raw, { now: FIXED });
    const m = parsed.mapping.mapping;
    expect([m.boardRows, m.boardCols, m.sensorRows, m.sensorCols]).toEqual([32, 32, 32, 32]);
    expect(parsed.mapping.board_id).toBe('sim32_virtual');
    expect(parsed.mapping.profile_id).toBe('32x32_interleaved');
    const pin = parsed.mapping.raw['pin_facts'] as { row_connector: { p_ports: number[] }; col_connector: { p_ports: number[] } };
    expect(pin.row_connector.p_ports).toEqual(Array.from({ length: 32 }, (_, i) => i * 2));
    expect(pin.col_connector.p_ports).toEqual(Array.from({ length: 32 }, (_, i) => i * 2 + 1));
    const exported = S.exportWiringPreset(parsed);
    const exportedPin = ((exported['mapping'] as JsonObject)['pin_facts'] as { row_connector: { p_ports: number[] } });
    expect(exportedPin.row_connector.p_ports).toEqual(Array.from({ length: 32 }, (_, i) => i * 2));
    expect(exported['compat']).toMatchObject({ board_id: 'sim32_virtual', profile_id: '32x32_interleaved', sensor_rows: 32, sensor_cols: 32 });
  });

  it('parses a web-created preset, matches desktop re-export core and re-imports', () => {
    const web = readJson('presets', 'web_created', 'web_created_preset.json');
    expect(S.detectWiringDocumentKind(web)).toBe('preset');
    const parsed = S.parseWiringPresetDocument(web, { now: FIXED });
    expect(parsed.id).toBe('wp_web_2x3');
    expect(parsed.name).toBe('Web 合成 2×3 预设');
    expect(parsed.tags).toEqual(['synthetic', 'web-created']);
    const m = parsed.mapping.mapping;
    expect([m.boardRows, m.boardCols, m.sensorRows, m.sensorCols]).toEqual([4, 5, 2, 3]);
    expect(m.row_to_sensor).toEqual([2, null, 1, null]);
    expect(m.col_to_sensor).toEqual([3, null, 1, 2, null]);
    expect(S.boardCellToSensor(m, 3, 3)).toEqual({ sensorRow: 1, sensorCol: 1 });
    const des = readJson('presets', 'web_created', 'desktop_reexport.json');
    const desParsed = S.parseWiringPresetDocument(des, { now: FIXED });
    expect(desParsed.id).toBe(parsed.id);
    expect(desParsed.version).toBe(parsed.version);
    expect(desParsed.name).toBe(parsed.name);
    expect(desParsed.notes).toBe(parsed.notes);
    expect(desParsed.tags).toEqual(parsed.tags);
    expect(desParsed.mapping.mapping.row_to_sensor).toEqual(m.row_to_sensor);
    expect(desParsed.mapping.mapping.col_to_sensor).toEqual(m.col_to_sensor);
    expect(desParsed.mapping.mapping.sensorRows).toBe(2);
    expect(desParsed.mapping.mapping.sensorCols).toBe(3);
    expect(desParsed.mapping.pose).toEqual({ rotation: 0, mirror: false });
    expect(desParsed.compat).toMatchObject({ board_id: 'custom_synth_4x5', sensor_rows: 2, sensor_cols: 3 });
    const reimport = readJson('presets', 'web_created', 'web_reimport_preset.json');
    expect(S.jsonDeepEqual(S.exportWiringPreset(desParsed), reimport)).toBe(true);
    // createWiringPreset is deterministic with injected IDs and validates input. | ZH: 网页新建预设可复现。
    const created = S.createWiringPreset({
      id: 'wp_test_det', version: 2, name: 'Deterministic preset', tags: ['t'], notes: 'n',
      created_utc: FIXED, modified_utc: FIXED, frozen_utc: FIXED,
      snapshot: { mapping: m, meta: { boardId: 'custom_synth_4x5', board_label: 'Carrier' } },
    }, { now: FIXED, ids: { hex32: () => 'ef'.repeat(16), uuid: () => '00000000-0000-4000-8000-000000000000' } });
    expect(created.id).toBe('wp_test_det');
    expect(created.version).toBe(2);
    expect(created.mapping.mapping.sensorRows).toBe(2);
    const exp = S.exportWiringPreset(created);
    expect((exp['mapping'] as JsonObject)['schema']).toBe('arrayreader.wiring.snapshot.v1');
    expect(exp['schema']).toBe('arrayreader.wiring.preset.v1');
    expect(errorCode(() => S.createWiringPreset({ name: '', snapshot: { mapping: m } }))).toBe('preset_corrupt');
    expect(errorCode(() => S.createWiringPreset({ name: 'No snapshot' } as any))).toBe('preset_corrupt');
  });

  it('keeps preset, snapshot, draft, export and csv documents distinct', () => {
    const presetRaw = readJson('presets', 'preset_9x9_subset', 'desktop_preset.json');
    const snapshotRaw = clone(presetRaw.mapping);
    expect(S.detectWiringDocumentKind(presetRaw)).toBe('preset');
    expect(S.detectWiringDocumentKind(snapshotRaw)).toBe('snapshot');
    expect(S.detectWiringDocumentKind({ schema: 'arrayreader.wiring.draft.v1' })).toBe('draft');
    expect(S.detectWiringDocumentKind({ schema: 'arrayreader.wiring.export.v1' })).toBe('export');
    expect(S.detectWiringDocumentKind({ schema: 'arrayreader.wiring.csv.v1' })).toBe('csv');
    expect(S.detectWiringDocumentKind({})).toBe('unknown');
    expect(S.detectWiringDocumentKind(null)).toBe('unknown');
    // Wrong parser for each kind must reject. | ZH: 解析器严格区分文档类型。
    expect(errorCode(() => S.parseWiringPresetDocument(snapshotRaw))).toBe('preset_schema_unsupported');
    expect(errorCode(() => S.parseWiringSnapshotDocument(presetRaw))).toBe('snapshot_schema_unsupported');
    expect(errorCode(() => S.parseWiringPresetDocument({ schema: 'arrayreader.wiring.draft.v1' }))).toBe('preset_schema_unsupported');
    expect(errorCode(() => S.parseWiringSnapshotDocument({ schema: 'arrayreader.wiring.export.v1' }))).toBe('snapshot_schema_unsupported');
    expect(errorCode(() => S.parseWiringPresetDocument('text'))).toBe('preset_corrupt');
    expect(errorCode(() => S.parseWiringSnapshotDocument(null))).toBe('snapshot_invalid');
    // Snapshot parser validates mapping/inverse/unused/pose/coordinate base. | ZH: 快照结构校验。
    expect(errorCode(() => S.parseWiringSnapshotDocument({ ...snapshotRaw, row_to_sensor: [...snapshotRaw.row_to_sensor.slice(0, 11), 1] }))).toBe('snapshot_invalid');
    expect(errorCode(() => S.parseWiringSnapshotDocument({ ...snapshotRaw, sensor_row_to_board: [1, 2, 3, 4, 5, 6, 7, 8, 9] }))).toBe('snapshot_invalid');
    expect(errorCode(() => S.parseWiringSnapshotDocument({ ...snapshotRaw, unused_board_rows: [1] }))).toBe('snapshot_invalid');
    expect(errorCode(() => S.parseWiringSnapshotDocument({ ...snapshotRaw, coordinate_base: 0 }))).toBe('snapshot_invalid');
    expect(errorCode(() => S.parseWiringSnapshotDocument({ ...snapshotRaw, coordinate_system: 'board_raw' }))).toBe('snapshot_invalid');
    expect(errorCode(() => S.parseWiringSnapshotDocument({ ...snapshotRaw, pose: { rotation: 45, mirror: false } }))).toBe('preset_corrupt');
    expect(errorCode(() => S.parseWiringSnapshotDocument({ ...snapshotRaw, mapping_complete: false }))).toBe('snapshot_invalid');
    expect(errorCode(() => S.parseWiringSnapshotDocument({ ...snapshotRaw, row_to_sensor0: [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12] }))).toBe('snapshot_invalid');
    // Preset compat conflicts. | ZH: 预设 compat 冲突。
    expect(errorCode(() => S.parseWiringPresetDocument({ ...presetRaw, compat: { ...presetRaw.compat, board_id: 'other_board' } }))).toBe('preset_corrupt');
    expect(errorCode(() => S.parseWiringPresetDocument({ ...presetRaw, compat: { pin_source: 'electrical_pin_order' } }))).toBe('preset_corrupt');
    expect(errorCode(() => S.parseWiringPresetDocument({ ...presetRaw, mapping: { ...presetRaw.mapping, schema: 'arrayreader.wiring.preset.v1' } }))).toBe('preset_corrupt');
    expect(errorCode(() => S.parseWiringPresetDocument({ ...presetRaw, mapping: null }))).toBe('preset_corrupt');
    // Snapshot export preserves unknown fields and canonicalizes core. | ZH: 快照未知字段保留。
    const parsedSnap = S.parseWiringSnapshotDocument({ ...snapshotRaw, future_snapshot_field: { keep: true } });
    const expSnap = S.exportWiringSnapshot(parsedSnap);
    expect(expSnap['future_snapshot_field']).toEqual({ keep: true });
    expect(expSnap['schema']).toBe('arrayreader.wiring.snapshot.v1');
    expect(expSnap['kind']).toBe('wiring_snapshot');
    expect(S.exportWiringSnapshotText(parsedSnap).endsWith('\n')).toBe(true);
    expect(S.mappingOfWiringDocument(parsedSnap).sensorRows).toBe(9);
    expect(S.mappingOfWiringDocument(S.parseWiringPresetDocument(presetRaw)).sensorRows).toBe(9);
    // Snapshot builder from mapping validates and includes desktop-style channels. | ZH: 由映射构造完整快照。
    const built = S.buildMapping({ boardRows: 4, boardCols: 5, row_to_sensor: [2, null, 1, null], col_to_sensor: [3, null, 1, 2, null], boardId: 'custom_synth_4x5' });
    const snapObj = S.snapshotFromMapping(built, { boardId: 'custom_synth_4x5', board_label: 'Synthetic 4x5 carrier', name: 'snap', created_utc: FIXED, modified_utc: FIXED, frozen_utc: FIXED });
    const parsedBuilt = S.parseWiringSnapshotDocument(snapObj);
    expect(parsedBuilt.mapping.sensorRows).toBe(2);
    expect(parsedBuilt.mapping.sensorCols).toBe(3);
    expect((snapObj['channels'] as unknown[]).length).toBe(9);
    expect(S.wiringFrameDirectionNote('REV')).toContain('never transposes for REV');
  });
});

// ===========================================================================
// Self-contained in-repo cross-check (Round 2).
//
// In-repo expectation: web/tests/fixtures/sensor contains fixed, de-identified synthetic desktop
// ArrayReader 1.3.2 exports / re-exports and web round-trips. Round 1 read an acceptance report that
// lived outside the commit-eligible web/ tree and made `npm test` fail in a clean checkout. The semantic
// comparison below is computed immediately from the checked-in fixtures: every web export / re-import
// must equal its desktop fixture after ignoring
// ONLY the documented volatile provenance fields. JSON integer/float formatting is not a semantic
// difference (numbers compare numerically), arrays stay ordered, and unknown/extra fields are compared
// and must be preserved.
//
// Documented ignore sets (same rules as the desktop fixture generator):
//   ENVELOPE_IGNORE: exported_utc, app_version (export provenance).
//   ENVELOPE_IMPORT_IGNORE: exported_utc, app_version, device.updated_utc (desktop re-import stamps its
//     own updated_utc on the device).
//   PRESET_IMPORT_IGNORE: source / mapping.source (desktop normalizes manual -> preset on re-import) and
//     modified_utc / frozen_utc / mapping.modified_utc / mapping.frozen_utc (desktop store regenerates
//     them on import).
// Device identity, dimensions, revisions/points/digests, combo wiring arrays and preset mapping arrays
// are never ignored.
// ===========================================================================
const ENVELOPE_IGNORE = ['exported_utc', 'app_version'] as const;
const ENVELOPE_IMPORT_IGNORE = ['exported_utc', 'app_version', 'device.updated_utc'] as const;
const PRESET_IMPORT_IGNORE = ['modified_utc', 'frozen_utc', 'mapping.modified_utc', 'mapping.frozen_utc', 'source', 'mapping.source'] as const;

type JsonDiffEntry = { path: string; kind: 'missing_left' | 'missing_right' | 'length' | 'value'; left: unknown; right: unknown };
type JsonDiffResult = { equal: boolean; differences: JsonDiffEntry[]; ignored: Array<{ path: string; left: unknown; right: unknown }> };

function jsonValuesEqual(left: unknown, right: unknown): boolean {
  // Python == semantics for JSON values: 50 == 50.0, object key order is irrelevant, array order matters.
  if (typeof left === 'number' && typeof right === 'number') return left === right;
  if (Array.isArray(left) || Array.isArray(right)) {
    if (!Array.isArray(left) || !Array.isArray(right)) return false;
    return left.length === right.length && left.every((value, index) => jsonValuesEqual(value, right[index]));
  }
  if (left !== null && right !== null && typeof left === 'object' && typeof right === 'object') {
    const l = left as Record<string, unknown>;
    const r = right as Record<string, unknown>;
    const lKeys = Object.keys(l);
    const rKeys = Object.keys(r);
    if (lKeys.length !== rKeys.length) return false;
    return lKeys.every((key) => Object.prototype.hasOwnProperty.call(r, key) && jsonValuesEqual(l[key], r[key]));
  }
  return left === right;
}

function jsonDeepDiff(left: unknown, right: unknown, ignorePaths: readonly string[] = []): JsonDiffResult {
  const ignore = new Set(ignorePaths);
  const differences: JsonDiffEntry[] = [];
  const ignored: Array<{ path: string; left: unknown; right: unknown }> = [];
  const walk = (l: unknown, r: unknown, p: string): void => {
    if (ignore.has(p)) {
      if (!jsonValuesEqual(l, r)) ignored.push({ path: p, left: l, right: r });
      return;
    }
    if (Array.isArray(l) && Array.isArray(r)) {
      if (l.length !== r.length) differences.push({ path: p, kind: 'length', left: l.length, right: r.length });
      for (let i = 0; i < Math.min(l.length, r.length); i++) walk(l[i], r[i], p + '[' + i + ']');
      return;
    }
    if (l !== null && r !== null && typeof l === 'object' && typeof r === 'object' && !Array.isArray(l) && !Array.isArray(r)) {
      const lObj = l as Record<string, unknown>;
      const rObj = r as Record<string, unknown>;
      for (const key of Object.keys(lObj).filter((k) => !Object.prototype.hasOwnProperty.call(rObj, k)).sort()) {
        differences.push({ path: p ? p + '.' + key : key, kind: 'missing_right', left: lObj[key], right: null });
      }
      for (const key of Object.keys(rObj).filter((k) => !Object.prototype.hasOwnProperty.call(lObj, k)).sort()) {
        differences.push({ path: p ? p + '.' + key : key, kind: 'missing_left', left: null, right: rObj[key] });
      }
      for (const key of Object.keys(lObj).filter((k) => Object.prototype.hasOwnProperty.call(rObj, k)).sort()) {
        walk(lObj[key], rObj[key], p ? p + '.' + key : key);
      }
      return;
    }
    if (!jsonValuesEqual(l, r)) differences.push({ path: p, kind: 'value', left: l, right: r });
  };
  walk(left, right, '');
  return { equal: differences.length === 0, differences, ignored };
}

function expectSemanticallyEqual(label: string, left: unknown, right: unknown, ignorePaths: readonly string[] = []): JsonDiffResult {
  const diff = jsonDeepDiff(left, right, ignorePaths);
  expect(diff.differences, label + ' semantic differences: ' + JSON.stringify(diff.differences.slice(0, 8))).toEqual([]);
  expect(diff.equal, label).toBe(true);
  // Only explicitly documented paths may be skipped; no core field can be hidden behind an ignore rule.
  for (const ignored of diff.ignored) expect(ignorePaths, label + ' ignored path ' + ignored.path).toContain(ignored.path);
  return diff;
}

function ignoredPaths(diff: JsonDiffResult): string[] {
  return diff.ignored.map((entry) => entry.path).sort();
}

interface CaughtSensorError { code: string; message: string; path: string; issues: Array<{ code: string; path?: string; message: string }> }

function catchSensorError(fn: () => unknown): CaughtSensorError {
  try {
    fn();
  } catch (err) {
    const e = err as { code?: string; message?: string; path?: string; issues?: Array<{ code: string; path?: string; message: string }>; details?: { path?: string; issues?: Array<{ code: string; path?: string; message: string }> } };
    return { code: String(e.code ?? 'NO_CODE'), message: String(e.message ?? ''), path: String(e.path ?? e.details?.path ?? ''), issues: e.issues ?? e.details?.issues ?? [] };
  }
  throw new Error('Expected validation to reject the input, but it was accepted');
}

interface SampleExpectation {
  rows: number; cols: number; defaultRevisionId: string;
  revisionIds: string[]; pointCounts: number[]; comboIds: string[];
}
const SAMPLE_EXPECTATIONS: Record<string, SampleExpectation> = {
  sample_a_curve: { rows: 12, cols: 12, defaultRevisionId: 'rev-a1', revisionIds: ['rev-a1'], pointCounts: [3], comboIds: [] },
  sample_b_resistance_only: { rows: 9, cols: 9, defaultRevisionId: '', revisionIds: [], pointCounts: [], comboIds: [] },
  sample_c_line_resistance_multi_revision: { rows: 9, cols: 9, defaultRevisionId: 'rev-c2', revisionIds: ['rev-c1', 'rev-c2', 'rev-c3'], pointCounts: [4, 5, 3], comboIds: ['combo-c-9x9', 'combo-c-res-only'] },
  sample_9x9_subset: { rows: 9, cols: 9, defaultRevisionId: 'rev-9x9-1', revisionIds: ['rev-9x9-1'], pointCounts: [3], comboIds: ['combo-9x9-1'] },
  sample_2x3_asymmetric: { rows: 2, cols: 3, defaultRevisionId: 'rev-2x3-1', revisionIds: ['rev-2x3-1'], pointCounts: [4], comboIds: ['combo-2x3-1'] },
  sample_32x32_interleaved: { rows: 32, cols: 32, defaultRevisionId: 'rev-32-1', revisionIds: ['rev-32-1'], pointCounts: [3], comboIds: ['combo-32x32-1'] },
  sample_old_version: { rows: 12, cols: 12, defaultRevisionId: 'rev-legacy-1', revisionIds: ['rev-legacy-1'], pointCounts: [3], comboIds: [] },
};
const WEB_CREATED_EXPECTATION: SampleExpectation = {
  rows: 2, cols: 3, defaultRevisionId: 'rev-web-0001', revisionIds: ['rev-web-0001'], pointCounts: [4], comboIds: ['combo-web-2x3-0001'],
};

interface ExpectedWiring {
  boardRows: number; boardCols: number; sensorRows: number; sensorCols: number;
  rowToSensor: Array<number | null>; colToSensor: Array<number | null>;
  sensorRowToBoard: number[]; sensorColToBoard: number[];
  unusedBoardRows: number[]; unusedBoardCols: number[];
}
const range1to = (n: number): number[] => Array.from({ length: n }, (_, i) => i + 1);
const WIRING_2X3: ExpectedWiring = {
  boardRows: 4, boardCols: 5, sensorRows: 2, sensorCols: 3,
  rowToSensor: [2, null, 1, null], colToSensor: [3, null, 1, 2, null],
  sensorRowToBoard: [3, 1], sensorColToBoard: [3, 4, 1],
  unusedBoardRows: [2, 4], unusedBoardCols: [2, 5],
};
const WIRING_9X9: ExpectedWiring = {
  boardRows: 12, boardCols: 12, sensorRows: 9, sensorCols: 9,
  rowToSensor: [2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3],
  colToSensor: [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4],
  sensorRowToBoard: [5, 1, 12, 3, 7, 8, 4, 10, 2],
  sensorColToBoard: [9, 2, 6, 12, 1, 7, 4, 5, 10],
  unusedBoardRows: [6, 9, 11], unusedBoardCols: [3, 8, 11],
};
const WIRING_32X32: ExpectedWiring = {
  boardRows: 32, boardCols: 32, sensorRows: 32, sensorCols: 32,
  rowToSensor: range1to(32), colToSensor: range1to(32),
  sensorRowToBoard: range1to(32), sensorColToBoard: range1to(32),
  unusedBoardRows: [], unusedBoardCols: [],
};
const EXPECTED_COMBO_WIRING: Record<string, ExpectedWiring> = {
  'sample_2x3_asymmetric/combo-2x3-1': WIRING_2X3,
  'sample_9x9_subset/combo-9x9-1': WIRING_9X9,
  'sample_32x32_interleaved/combo-32x32-1': WIRING_32X32,
  'sample_c_line_resistance_multi_revision/combo-c-9x9': WIRING_9X9,
  'sample_c_line_resistance_multi_revision/combo-c-res-only': WIRING_9X9,
  'web_created/combo-web-2x3-0001': WIRING_2X3,
};
const EXPECTED_PRESET_WIRING: Record<string, ExpectedWiring> = {
  preset_2x3_asymmetric: WIRING_2X3,
  preset_32x32_interleaved: WIRING_32X32,
  preset_9x9_subset: WIRING_9X9,
  web_created: WIRING_2X3,
};

function expectWiring(label: string, mapping: S.WiringMapping, expected: ExpectedWiring): void {
  expect([mapping.boardRows, mapping.boardCols, mapping.sensorRows, mapping.sensorCols], label + ' dimensions').toEqual([expected.boardRows, expected.boardCols, expected.sensorRows, expected.sensorCols]);
  expect(mapping.row_to_sensor, label + ' row_to_sensor').toEqual(expected.rowToSensor);
  expect(mapping.col_to_sensor, label + ' col_to_sensor').toEqual(expected.colToSensor);
  expect(mapping.sensor_row_to_board, label + ' sensor_row_to_board').toEqual(expected.sensorRowToBoard);
  expect(mapping.sensor_col_to_board, label + ' sensor_col_to_board').toEqual(expected.sensorColToBoard);
  expect(mapping.unused_board_rows, label + ' unused_board_rows').toEqual(expected.unusedBoardRows);
  expect(mapping.unused_board_cols, label + ' unused_board_cols').toEqual(expected.unusedBoardCols);
  // Arrays must be complete and the inverse tables must have one 1-based board line per sensor line.
  expect(mapping.row_to_sensor.length, label).toBe(expected.boardRows);
  expect(mapping.col_to_sensor.length, label).toBe(expected.boardCols);
  expect(mapping.sensor_row_to_board.length, label).toBe(expected.sensorRows);
  expect(mapping.sensor_col_to_board.length, label).toBe(expected.sensorCols);
}

function assertSampleDeviceSemantics(sampleName: string, variant: string, device: SensorDevice, expectedId: string, expectation: SampleExpectation = SAMPLE_EXPECTATIONS[sampleName]!): void {
  const label = sampleName + ':' + variant;
  expect(device.schema_version, label).toBe(1);
  expect(device.kind, label).toBe('arrayreader.sensor.device');
  expect(device.device_id, label).toBe(expectedId);
  expect([device.array_rows, device.array_cols], label + ' dimensions').toEqual([expectation.rows, expectation.cols]);
  expect(device.revisions.map((r) => r.revision_id), label + ' revision ids').toEqual(expectation.revisionIds);
  expect(device.revisions.map((r) => r.points.length), label + ' point counts').toEqual(expectation.pointCounts);
  expect(device.default_revision_id, label + ' default revision').toBe(expectation.defaultRevisionId);
  expect(device.combos.map((c) => c.combo_id), label + ' combo ids').toEqual(expectation.comboIds);
  if (device.revisions.length > 0) expect(device.revisions.some((r) => r.revision_id === device.default_revision_id), label + ' default revision exists').toBe(true);
  else expect(device.default_revision_id, label + ' resistance-only default').toBe('');
  for (const rev of device.revisions) {
    const revLabel = label + ' revision ' + rev.revision_id;
    // Digest validity is recomputed from canonical points; importing never trusts a copied digest.
    expect(rev.data_digest, revLabel).toBe(S.pointsDigest(rev.points));
    expect(rev.data_digest, revLabel).toMatch(/^sha256:[0-9a-f]{64}$/);
    expect(rev.usable_range, revLabel + ' usable_range').toEqual(S.usableRangeFor(rev.points));
    expect(rev.points.length, revLabel).toBeGreaterThanOrEqual(2);
    for (const [index, point] of rev.points.entries()) {
      expect(point.length, revLabel + ' point ' + index).toBe(2);
      expect(Number.isFinite(point[0]), revLabel + ' point ' + index + ' R').toBe(true);
      expect(Number.isFinite(point[1]), revLabel + ' point ' + index + ' P').toBe(true);
    }
    expect(rev.unit_r, revLabel).toBe('Ω');
    expect(rev.unit_p, revLabel).toBe('kPa');
  }
  for (const combo of device.combos) {
    const comboLabel = label + ' combo ' + combo.combo_id;
    if (combo.revision_id) expect(device.revisions.some((r) => r.revision_id === combo.revision_id), comboLabel + ' revision ref').toBe(true);
    expect(combo.wiring.snapshot, comboLabel + ' wiring snapshot').not.toBeNull();
    const parsed = S.parseWiringSnapshotDocument(combo.wiring.snapshot);
    expect(parsed.raw['mapping_complete'], comboLabel + ' mapping_complete').toBe(true);
    const expected = EXPECTED_COMBO_WIRING[sampleName + '/' + combo.combo_id];
    expect(expected, comboLabel + ' has fixed wiring expectation').toBeDefined();
    expectWiring(comboLabel, parsed.mapping, expected!);
    expect(combo.geometry, comboLabel + ' geometry').toMatchObject({
      board_rows: expected!.boardRows, board_cols: expected!.boardCols,
      sensor_rows: expected!.sensorRows, sensor_cols: expected!.sensorCols,
    });
  }
  if (sampleName === 'sample_c_line_resistance_multi_revision') {
    expect(device.zero_load, label + ' zero_load').not.toBeNull();
    expect(device.zero_load!.state, label + ' zero_load state').toBe('recorded');
    expect(device.line_resistances, label + ' line_resistances').not.toBeNull();
    expect(device.line_resistances!.state, label + ' line_resistances state').toBe('recorded');
  }
}

describe('In-repo desktop expectations, semantic equality and corrupted samples', () => {
  it('samples: web export, desktop re-export and web re-import are semantically equal to desktop fixtures', () => {
    const names = sampleNames();
    expect(names).toEqual(Object.keys(SAMPLE_EXPECTATIONS).sort());
    for (const name of names) {
      const expectedId = SAMPLE_EXPECTED_IDS[name]!;
      const desktopExport = readJson('samples', name, 'desktop_export.json');
      const webExport = readJson('samples', name, 'web_export.json');
      const desktopReexport = readJson('samples', name, 'desktop_reexport.json');
      const webReimport = readJson('samples', name, 'web_reimport_export.json');
      // Desktop 1.3.2 re-exports the web export; the web re-imports that desktop re-export.
      expect(ignoredPaths(expectSemanticallyEqual(name + ': web_export vs desktop_export', desktopExport, webExport, ENVELOPE_IGNORE))).toEqual(['app_version', 'exported_utc']);
      expect(ignoredPaths(expectSemanticallyEqual(name + ': desktop_reexport vs web_export', webExport, desktopReexport, ENVELOPE_IMPORT_IGNORE))).toEqual(['app_version', 'exported_utc']);
      expect(ignoredPaths(expectSemanticallyEqual(name + ': web_reimport vs desktop_reexport', desktopReexport, webReimport, ENVELOPE_IGNORE))).toEqual(['app_version', 'exported_utc']);
      // Direct library-device path: web export from a direct device document equals desktop's direct device
      // document exactly (no volatile difference), then round-trips with only envelope provenance ignored.
      const desktopDirectDevice = readJson('samples', name, 'desktop_library_device.json');
      const webDirectExport = readJson('samples', name, 'web_export_from_direct.json');
      const desktopDirectReexport = readJson('samples', name, 'desktop_reexport_from_direct.json');
      const webDirectReimport = readJson('samples', name, 'web_reimport_export_from_direct.json');
      expect(ignoredPaths(expectSemanticallyEqual(name + ': web_export_from_direct.device vs desktop_library_device', desktopDirectDevice, webDirectExport['device'], []))).toEqual([]);
      expect(ignoredPaths(expectSemanticallyEqual(name + ': desktop_reexport_from_direct vs web_export_from_direct', webDirectExport, desktopDirectReexport, ENVELOPE_IMPORT_IGNORE))).toEqual(['app_version', 'exported_utc']);
      expect(ignoredPaths(expectSemanticallyEqual(name + ': web_reimport_from_direct vs desktop_reexport_from_direct', desktopDirectReexport, webDirectReimport, ENVELOPE_IGNORE))).toEqual(['app_version', 'exported_utc']);
      // Parsed semantics: identity, dimensions, revisions/points, digests and combo wiring arrays must match
      // the fixed desktop expectations and each other.
      const parsedDesktop = S.parseDeviceDocument(readText('samples', name, 'desktop_export.json'), { now: FIXED });
      const parsedWeb = S.parseDeviceDocument(readText('samples', name, 'web_export.json'), { now: FIXED });
      const parsedDesktopDirect = S.parseDeviceDocument(readText('samples', name, 'desktop_library_device.json'), { now: FIXED });
      const parsedWebDirect = S.parseDeviceDocument(readText('samples', name, 'web_export_from_direct.json'), { now: FIXED });
      expect(parsedDesktop.source_kind, name).toBe('device_export');
      expect(parsedWeb.source_kind, name).toBe('device_export');
      expect(parsedDesktopDirect.source_kind, name).toBe('device');
      expect(parsedWebDirect.source_kind, name).toBe('device_export');
      assertSampleDeviceSemantics(name, 'desktop_export', parsedDesktop.device, expectedId);
      assertSampleDeviceSemantics(name, 'web_export', parsedWeb.device, expectedId);
      assertSampleDeviceSemantics(name, 'desktop_library_device', parsedDesktopDirect.device, expectedId);
      assertSampleDeviceSemantics(name, 'web_export_from_direct', parsedWebDirect.device, expectedId);
      expect(parsedWeb.device.device_id, name).toBe(parsedDesktop.device.device_id);
      expect(parsedWeb.device.array_rows, name).toBe(parsedDesktop.device.array_rows);
      expect(parsedWeb.device.array_cols, name).toBe(parsedDesktop.device.array_cols);
      expect(parsedWeb.device.revisions.map((r) => r.revision_id), name).toEqual(parsedDesktop.device.revisions.map((r) => r.revision_id));
      expect(parsedWeb.device.revisions.map((r) => r.points), name).toEqual(parsedDesktop.device.revisions.map((r) => r.points));
      expect(parsedWeb.device.revisions.map((r) => r.data_digest), name).toEqual(parsedDesktop.device.revisions.map((r) => r.data_digest));
      expect(parsedWeb.device.combos.map((c) => c.combo_id), name).toEqual(parsedDesktop.device.combos.map((c) => c.combo_id));
      expect(parsedWeb.device.combos.map((c) => c.wiring.snapshot), name).toEqual(parsedDesktop.device.combos.map((c) => c.wiring.snapshot));
    }
  });

  it('web_created: desktop re-export, web re-import and unknown extras preserve every non-volatile field', () => {
    const createdExport = readJson('web_created', 'web_created_export.json');
    const desktopReexport = readJson('web_created', 'desktop_reexport.json');
    const webReimport = readJson('web_created', 'web_reimport_export.json');
    expect(ignoredPaths(expectSemanticallyEqual('web_created: desktop_reexport vs web_created_export', createdExport, desktopReexport, ENVELOPE_IMPORT_IGNORE))).toEqual(['app_version', 'device.updated_utc', 'exported_utc']);
    expect(ignoredPaths(expectSemanticallyEqual('web_created: web_reimport vs desktop_reexport', desktopReexport, webReimport, ENVELOPE_IGNORE))).toEqual(['app_version', 'exported_utc']);
    const expectedId = 'aaaaaaaa-2222-4222-8222-222222222222';
    const parsedCreated = S.parseDeviceDocument(readText('web_created', 'web_created_export.json'), { now: FIXED });
    const parsedReimport = S.parseDeviceDocument(readText('web_created', 'web_reimport_export.json'), { now: FIXED });
    assertSampleDeviceSemantics('web_created', 'web_created_export', parsedCreated.device, expectedId, WEB_CREATED_EXPECTATION);
    assertSampleDeviceSemantics('web_created', 'web_reimport_export', parsedReimport.device, expectedId, WEB_CREATED_EXPECTATION);
    expect(parsedReimport.device.revisions.map((r) => r.points)).toEqual(parsedCreated.device.revisions.map((r) => r.points));
    expect(parsedReimport.device.combos.map((c) => c.wiring.snapshot)).toEqual(parsedCreated.device.combos.map((c) => c.wiring.snapshot));
    // Unknown fields at every level are compared verbatim and must survive desktop and web round-trips.
    const extrasExport = readJson('web_created', 'web_extras_export.json');
    const extrasReimport = readJson('web_created', 'web_extras_reimport.json');
    expect(ignoredPaths(expectSemanticallyEqual('web_created: extras_reimport vs extras_export', extrasExport, extrasReimport, ENVELOPE_IGNORE))).toEqual([]);
    const extraLocations: Array<[string, JsonObject, JsonObject]> = [
      ['device', extrasExport['device'], extrasReimport['device']],
      ['device.revisions[0]', extrasExport['device']['revisions'][0], extrasReimport['device']['revisions'][0]],
      ['device.combos[0]', extrasExport['device']['combos'][0], extrasReimport['device']['combos'][0]],
      ['device.combos[0].wiring', extrasExport['device']['combos'][0]['wiring'], extrasReimport['device']['combos'][0]['wiring']],
      ['device.combos[0].path', extrasExport['device']['combos'][0]['path'], extrasReimport['device']['combos'][0]['path']],
      ['device.zero_load', extrasExport['device']['zero_load'], extrasReimport['device']['zero_load']],
      ['device.line_resistances', extrasExport['device']['line_resistances'], extrasReimport['device']['line_resistances']],
    ];
    const extrasByLocation: Record<string, string[]> = {};
    for (const [location, exportedNode, reimportedNode] of extraLocations) {
      const extraKeys = Object.keys(exportedNode).filter((k) => k.startsWith('future_') || k === 'source_app').sort();
      expect(extraKeys.length, location).toBeGreaterThan(0);
      extrasByLocation[location] = extraKeys;
      for (const key of extraKeys) expect(reimportedNode[key], location + '.' + key).toEqual(exportedNode[key]);
    }
    expect(extrasByLocation['device']).toEqual(['future_device_field', 'source_app']);
    expect(extrasByLocation['device.revisions[0]']).toEqual(['future_revision_field', 'future_revision_object']);
    expect(extrasByLocation['device.combos[0]']).toEqual(['future_combo_field']);
    expect(extrasByLocation['device.combos[0].wiring']).toEqual(['future_wiring_field']);
    expect(extrasByLocation['device.combos[0].path']).toEqual(['future_path_field']);
    expect(extrasByLocation['device.zero_load']).toEqual(['future_zero_load_field']);
    expect(extrasByLocation['device.line_resistances']).toEqual(['future_line_field']);
    expect(extrasExport['device']['source_app']).toBe('web-extras-test');
    // Parsing and re-exporting from the web core keeps extras attached to the semantic device.
    const parsedExtras = S.parseDeviceDocument(readText('web_created', 'web_extras_export.json'), { now: FIXED });
    // W02 has its own device_id but the same 2x3 wiring/revision expectations as W01.
    assertSampleDeviceSemantics('web_created', 'web_extras_export', parsedExtras.device, 'aaaaaaaa-3333-4333-8333-333333333333', WEB_CREATED_EXPECTATION);
    const reexportedExtras = S.exportDevice(parsedExtras.device, { exportedUtc: FIXED, appVersion: 'in-repo-test' });
    const reexportedDevice = reexportedExtras.device;
    const reexportedRev = (reexportedDevice['revisions'] as JsonObject[])[0]!;
    const reexportedCombo = (reexportedDevice['combos'] as JsonObject[])[0]!;
    expect(reexportedDevice['future_device_field']).toEqual(extrasExport['device']['future_device_field']);
    expect(reexportedDevice['source_app']).toBe('web-extras-test');
    expect(reexportedRev['future_revision_field']).toEqual(extrasExport['device']['revisions'][0]['future_revision_field']);
    expect(reexportedRev['future_revision_object']).toEqual(extrasExport['device']['revisions'][0]['future_revision_object']);
    expect(reexportedCombo['future_combo_field']).toEqual(extrasExport['device']['combos'][0]['future_combo_field']);
    expect((reexportedCombo['wiring'] as JsonObject)['future_wiring_field']).toEqual(extrasExport['device']['combos'][0]['wiring']['future_wiring_field']);
    expect((reexportedCombo['path'] as JsonObject)['future_path_field']).toEqual(extrasExport['device']['combos'][0]['path']['future_path_field']);
    expect((reexportedDevice['zero_load'] as JsonObject)['future_zero_load_field']).toEqual(extrasExport['device']['zero_load']['future_zero_load_field']);
    expect((reexportedDevice['line_resistances'] as JsonObject)['future_line_field']).toEqual(extrasExport['device']['line_resistances']['future_line_field']);
  });

  it('wiring presets: desktop presets, desktop re-exports and web re-imports match after documented ignores', () => {
    const dirs = readdirSync(path.join(FIXTURE_DIR, 'presets'), { withFileTypes: true }).filter((d) => d.isDirectory()).map((d) => d.name).sort();
    expect(dirs).toEqual(Object.keys(EXPECTED_PRESET_WIRING).sort());
    for (const dir of dirs) {
      const expectedWiring = EXPECTED_PRESET_WIRING[dir]!;
      const desktopReexport = readJson('presets', dir, 'desktop_reexport.json');
      const webReimport = readJson('presets', dir, 'web_reimport_preset.json');
      const hasDesktopPreset = dir !== 'web_created';
      let webSource: any;
      if (hasDesktopPreset) {
        const desktopPreset = readJson('presets', dir, 'desktop_preset.json');
        const webPreset = readJson('presets', dir, 'web_preset.json');
        webSource = webPreset;
        // Round 1 desktop preset and web preset are semantically identical without any volatile ignores.
        expect(ignoredPaths(expectSemanticallyEqual(dir + ': web_preset vs desktop_preset', desktopPreset, webPreset, []))).toEqual([]);
        // Desktop re-export regenerates preset-store timestamps and normalizes source manual -> preset.
        expect(ignoredPaths(expectSemanticallyEqual(dir + ': desktop_reexport vs web_preset', webPreset, desktopReexport, PRESET_IMPORT_IGNORE))).toEqual(['frozen_utc', 'mapping.frozen_utc', 'mapping.source', 'source']);
      } else {
        const webCreatedPreset = readJson('presets', dir, 'web_created_preset.json');
        webSource = webCreatedPreset;
        expect(ignoredPaths(expectSemanticallyEqual(dir + ': desktop_reexport vs web_created_preset', webCreatedPreset, desktopReexport, PRESET_IMPORT_IGNORE))).toEqual(['frozen_utc', 'mapping.frozen_utc', 'mapping.modified_utc', 'mapping.source', 'modified_utc', 'source']);
      }
      // Web re-import of the desktop re-export equals the desktop re-export exactly.
      expect(ignoredPaths(expectSemanticallyEqual(dir + ': web_reimport vs desktop_reexport', desktopReexport, webReimport, []))).toEqual([]);
      // Preset metadata and mapping core checks (same keys as the desktop fixture generator).
      for (const key of ['id', 'version', 'name', 'tags', 'notes', 'schema']) expect(webSource[key], dir + ' metadata ' + key).toEqual(desktopReexport[key]);
      const mappingCoreKeys = ['board_id', 'board_rows', 'board_cols', 'sensor_rows', 'sensor_cols', 'axis_swap', 'row_to_sensor', 'col_to_sensor', 'sensor_row_to_board', 'sensor_col_to_board', 'unused_board_rows', 'unused_board_cols', 'pose', 'profile_id', 'pin_source', 'channel_source', 'coordinate_base', 'coordinate_system', 'mapping_complete'];
      for (const key of mappingCoreKeys) expect(webSource['mapping'][key], dir + ' mapping core ' + key).toEqual(desktopReexport['mapping'][key]);
      // Parsed mapping is valid, complete and equal to the fixed expected wiring arrays.
      const parsedDesktop = S.parseWiringPresetDocument(desktopReexport, { now: FIXED });
      const parsedWeb = S.parseWiringPresetDocument(webSource, { now: FIXED });
      expect(parsedDesktop.mapping.raw['mapping_complete'], dir).toBe(true);
      expect(parsedWeb.mapping.raw['mapping_complete'], dir).toBe(true);
      expectWiring(dir + ': desktop_reexport', parsedDesktop.mapping.mapping, expectedWiring);
      expectWiring(dir + ': web source', parsedWeb.mapping.mapping, expectedWiring);
      expect(parsedWeb.id, dir).toBe(parsedDesktop.id);
      expect(parsedWeb.version, dir).toBe(parsedDesktop.version);
      expect(parsedWeb.name, dir).toBe(parsedDesktop.name);
      expect(parsedWeb.tags, dir).toEqual(parsedDesktop.tags);
      expect(parsedWeb.mapping.mapping.row_to_sensor, dir).toEqual(parsedDesktop.mapping.mapping.row_to_sensor);
      expect(parsedWeb.mapping.mapping.col_to_sensor, dir).toEqual(parsedDesktop.mapping.mapping.col_to_sensor);
    }
  });

  it('semantic diff flags core changes and ignores volatile fields only when explicitly listed', () => {
    const desktopA = readJson('samples', 'sample_a_curve', 'desktop_export.json');
    const webA = readJson('samples', 'sample_a_curve', 'web_export.json');
    expect(jsonDeepDiff(desktopA, webA, ENVELOPE_IGNORE).equal).toBe(true);
    // Changing only documented volatile fields is tolerated when (and only when) they are listed.
    const volatileOnly = clone(webA);
    volatileOnly['app_version'] = 'another-app';
    volatileOnly['exported_utc'] = '2030-01-01T00:00:00Z';
    expect(jsonDeepDiff(desktopA, volatileOnly, ENVELOPE_IGNORE).equal).toBe(true);
    expect(jsonDeepDiff(desktopA, volatileOnly, []).equal).toBe(false);
    // Device identity is never ignored.
    const wrongIdentity = clone(webA);
    wrongIdentity['device']['device_id'] = '99999999-9999-4999-8999-999999999999';
    const identityDiff = jsonDeepDiff(desktopA, wrongIdentity, ENVELOPE_IGNORE);
    expect(identityDiff.equal).toBe(false);
    expect(identityDiff.differences.some((d) => d.path === 'device.device_id')).toBe(true);
    // A single point change is flagged (digest and point value).
    const wrongPoint = clone(webA);
    wrongPoint['device']['revisions'][0]['points'][0][1] = 51.0;
    const pointDiff = jsonDeepDiff(desktopA, wrongPoint, ENVELOPE_IGNORE);
    expect(pointDiff.equal).toBe(false);
    expect(pointDiff.differences.some((d) => d.path === 'device.revisions[0].points[0][1]')).toBe(true);
    // Combo wiring arrays are compared cell by cell.
    const desktop23 = readJson('samples', 'sample_2x3_asymmetric', 'desktop_export.json');
    const wrongWiring = readJson('samples', 'sample_2x3_asymmetric', 'web_export.json');
    wrongWiring['device']['combos'][0]['wiring']['snapshot']['row_to_sensor'][0] = 1;
    const wiringDiff = jsonDeepDiff(desktop23, wrongWiring, ENVELOPE_IGNORE);
    expect(wiringDiff.equal).toBe(false);
    expect(wiringDiff.differences.some((d) => d.path === 'device.combos[0].wiring.snapshot.row_to_sensor[0]')).toBe(true);
    // Missing unknown/extra fields are flagged rather than dropped.
    const extrasExport = readJson('web_created', 'web_extras_export.json');
    const extrasMissing = readJson('web_created', 'web_extras_reimport.json');
    delete extrasMissing['device']['future_device_field'];
    const extrasDiff = jsonDeepDiff(extrasExport, extrasMissing, ENVELOPE_IGNORE);
    expect(extrasDiff.equal).toBe(false);
    expect(extrasDiff.differences.some((d) => d.path === 'device.future_device_field' && d.kind === 'missing_right')).toBe(true);
    // Missing array entries and changed array lengths are flagged.
    const shortPoints = clone(webA);
    shortPoints['device']['revisions'][0]['points'] = shortPoints['device']['revisions'][0]['points'].slice(0, 2);
    expect(jsonDeepDiff(desktopA, shortPoints, ENVELOPE_IGNORE).differences.some((d) => d.path === 'device.revisions[0].points' && d.kind === 'length')).toBe(true);
  });

  it('corrupted device exports (stale digest, truncated points/rows, malformed geometry) are rejected', () => {
    const base = readJson('samples', 'sample_a_curve', 'desktop_export.json');
    expect(base['device']['device_id']).toBe(SAMPLE_EXPECTED_IDS['sample_a_curve']);
    // Positive control: the unmodified base fixture still parses.
    expect(S.parseDeviceDocument(readText('samples', 'sample_a_curve', 'desktop_export.json'), { now: FIXED }).device.device_id).toBe(SAMPLE_EXPECTED_IDS['sample_a_curve']);
    const cases: Array<{ file: string; code: string; path: string }> = [
      { file: 'digest_mismatch_export.json', code: 'digest_mismatch', path: 'device.revisions[0].data_digest' },
      { file: 'truncated_points_export.json', code: 'too_few_points', path: 'device.revisions[0].points' },
      { file: 'truncated_point_row_export.json', code: 'bad_point_row', path: 'device.revisions[0].points[2]' },
      { file: 'malformed_geometry_export.json', code: 'invalid_array_dim', path: 'device.array_rows' },
    ];
    for (const c of cases) {
      const raw = readJson('negative', c.file);
      const err = catchSensorError(() => S.parseDeviceDocument(raw, { now: FIXED }));
      expect(err.code, c.file).toBe(c.code);
      expect(err.path, c.file).toBe(c.path);
      // The non-throwing preview path rejects the same input with the same code.
      const safe = S.safeParseDeviceDocument(raw, { now: FIXED });
      expect(safe.ok, c.file).toBe(false);
      if (!safe.ok) expect((safe.error as { code?: string }).code, c.file).toBe(c.code);
    }
    // Premise checks: the corruption changed calibration data / geometry, not volatile metadata.
    const digestCase = readJson('negative', 'digest_mismatch_export.json');
    expect(S.pointsDigest(digestCase['device']['revisions'][0]['points'])).not.toBe(digestCase['device']['revisions'][0]['data_digest']);
    expect(S.pointsDigest(base['device']['revisions'][0]['points'])).toBe(base['device']['revisions'][0]['data_digest']);
    expect(digestCase['device']['revisions'][0]['points'][0][1]).toBe(51.0);
    expect(readJson('negative', 'truncated_points_export.json')['device']['revisions'][0]['points'].length).toBe(1);
    expect(readJson('negative', 'truncated_point_row_export.json')['device']['revisions'][0]['points'][2].length).toBe(1);
    expect(readJson('negative', 'malformed_geometry_export.json')['device']['array_rows']).toBe(0);
  });

  it('corrupted wiring snapshots (duplicate targets, incomplete mapping, geometry, truncated arrays) are rejected and flagged', () => {
    const basePreset = readJson('presets', 'preset_2x3_asymmetric', 'desktop_preset.json');
    const baseSnapshot = basePreset['mapping'];
    // Positive control: the unmodified in-repo snapshot parses and equals the fixed 2x3 wiring.
    const parsedBase = S.parseWiringSnapshotDocument(baseSnapshot);
    expect(parsedBase.raw['mapping_complete']).toBe(true);
    expectWiring('preset_2x3_asymmetric snapshot', parsedBase.mapping, WIRING_2X3);
    const cases: Array<{ file: string; expectedIssues: Array<{ code: string; path: string }>; mappingValid: boolean; messageIncludes?: string }> = [
      { file: 'duplicate_row_target_snapshot.json', expectedIssues: [{ code: 'duplicate_target', path: 'row_to_sensor[1]' }], mappingValid: false },
      { file: 'duplicate_col_target_snapshot.json', expectedIssues: [{ code: 'duplicate_target', path: 'col_to_sensor[2]' }], mappingValid: false },
      { file: 'malformed_geometry_snapshot.json', expectedIssues: [{ code: 'sensor_size_mismatch', path: 'sensorRows' }], mappingValid: false },
      { file: 'truncated_mapping_snapshot.json', expectedIssues: [{ code: 'missing_lines', path: 'row_to_sensor' }, { code: 'missing_lines', path: 'col_to_sensor' }], mappingValid: false },
      { file: 'incomplete_mapping_snapshot.json', expectedIssues: [], mappingValid: true, messageIncludes: 'incomplete' },
    ];
    for (const c of cases) {
      const raw = readJson('negative', c.file);
      expect(S.detectWiringDocumentKind(raw), c.file).toBe('snapshot');
      const err = catchSensorError(() => S.parseWiringSnapshotDocument(raw));
      expect(err.code, c.file).toBe('snapshot_invalid');
      for (const expectedIssue of c.expectedIssues) {
        const found = err.issues.some((issue) => issue.code === expectedIssue.code && issue.path === expectedIssue.path);
        expect(found, c.file + ' expected issue ' + JSON.stringify(expectedIssue) + ', got ' + JSON.stringify(err.issues)).toBe(true);
      }
      if (c.messageIncludes) expect(err.message, c.file).toContain(c.messageIncludes);
      // The generic mapping validator flags the same wiring defects (mapping_complete lives on the snapshot).
      const mappingResult = S.validateMapping({
        boardRows: raw['board_rows'], boardCols: raw['board_cols'],
        row_to_sensor: raw['row_to_sensor'], col_to_sensor: raw['col_to_sensor'],
        sensorRows: raw['sensor_rows'], sensorCols: raw['sensor_cols'],
      });
      expect(mappingResult.ok, c.file + ' validateMapping').toBe(c.mappingValid);
      if (!c.mappingValid) {
        expect(mappingResult.mapping, c.file).toBeNull();
        for (const expectedIssue of c.expectedIssues) {
          expect(mappingResult.issues.some((issue) => issue.code === expectedIssue.code && issue.path === expectedIssue.path), c.file + ' mapping issues ' + JSON.stringify(mappingResult.issues)).toBe(true);
        }
      }
    }
    // Premise checks: each negative fixture differs from the valid base in exactly the intended corruption.
    const incomplete = readJson('negative', 'incomplete_mapping_snapshot.json');
    expect(incomplete['mapping_complete']).toBe(false);
    expect({ ...incomplete, mapping_complete: true }).toEqual(baseSnapshot);
    const dupRow = readJson('negative', 'duplicate_row_target_snapshot.json');
    expect(dupRow['row_to_sensor']).toEqual([2, 2, 1, null]);
    expect(dupRow['col_to_sensor']).toEqual(baseSnapshot['col_to_sensor']);
    const dupCol = readJson('negative', 'duplicate_col_target_snapshot.json');
    expect(dupCol['col_to_sensor']).toEqual([3, null, 3, 2, null]);
    expect(dupCol['row_to_sensor']).toEqual(baseSnapshot['row_to_sensor']);
    const truncated = readJson('negative', 'truncated_mapping_snapshot.json');
    expect(truncated['row_to_sensor'].length).toBe(3);
    expect(truncated['col_to_sensor'].length).toBe(4);
    const malformedGeom = readJson('negative', 'malformed_geometry_snapshot.json');
    expect(malformedGeom['sensor_rows']).toBe(9);
    expect(malformedGeom['row_to_sensor']).toEqual(baseSnapshot['row_to_sensor']);
  });

  it('all fixture JSON files are strictly valid with synthetic fixed timestamps and no user paths', () => {
    const forbidden = ['C:\\Users', '/Users/', 'AppData', '\\Temp\\', 'arrayreader_sensor_interop_'];
    const walk = (dir: string): string[] => {
      const out: string[] = [];
      for (const entry of readdirSync(dir, { withFileTypes: true })) {
        const p = path.join(dir, entry.name);
        if (entry.isDirectory()) out.push(...walk(p));
        else if (entry.name.endsWith('.json')) out.push(p);
      }
      return out;
    };
    const files = walk(FIXTURE_DIR);
    expect(files.length).toBeGreaterThan(30);
    for (const file of files) {
      const text = readFileSync(file, 'utf8');
      expect(() => JSON.parse(text), file).not.toThrow();
      for (const bad of forbidden) expect(text.includes(bad), file + ' contains ' + bad).toBe(false);
    }
    // The corrupted negative samples are part of the checked-in fixture tree (9 files).
    const negativeFiles = walk(path.join(FIXTURE_DIR, 'negative')).map((file) => path.basename(file)).sort();
    expect(negativeFiles).toEqual([
      'digest_mismatch_export.json', 'duplicate_col_target_snapshot.json', 'duplicate_row_target_snapshot.json',
      'incomplete_mapping_snapshot.json', 'malformed_geometry_export.json', 'malformed_geometry_snapshot.json',
      'truncated_mapping_snapshot.json', 'truncated_point_row_export.json', 'truncated_points_export.json',
    ]);
  });
});
