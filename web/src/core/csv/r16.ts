// Read-only mirror of the desktop/host R16 segmented resistance code (arrayreader/r16.py).
// 只读镜像桌面 R16 分段电阻码；无效/保留/饱和/超量程码绝不悄悄显示为 0 Ω。
// Kept self-contained inside the CSV core so CSV generation does not depend on protocol/UI layers.

import { formatOhm } from './format';

export const R16_SEGMENTS: ReadonlyArray<readonly [number, number, number]> = [
  [0, 0.0, 0.125],
  [32000, 4000.0, 1.0],
  [53000, 25000.0, 25.0],
  [56000, 100000.0, 250.0],
  [59600, 1000000.0, 2500.0],
  [63200, 10000000.0, 50000.0],
];
export const R16_MAX_CODE = 65000;
export const R16_MAX_OHMS = 100_000_000.0;
export const R16_SATURATED = 0xfffd;
export const R16_OVER_RANGE = 0xfffe;
export const R16_INVALID = 0xffff;
export const R16_RESERVED_FIRST = 65001;
export const R16_RESERVED_LAST = 0xfffc;
export const QUALITY_CODES = ['ok', 'reserved', 'saturated', 'over_range', 'invalid'] as const;
export type QualityCode = (typeof QUALITY_CODES)[number];

/** Decode a valid code to ohm; invalid/reserved codes return NaN. 0 is a valid code -> 0 ohm. */
export function decodeOhms(code: number): number {
  const c = Math.trunc(code);
  if (!(c >= 0 && c <= R16_MAX_CODE)) return Number.NaN;
  for (let i = R16_SEGMENTS.length - 1; i >= 0; i--) {
    const seg = R16_SEGMENTS[i];
    if (!seg) continue;
    const [base, start, step] = seg;
    if (c >= base) return start + (c - base) * step;
  }
  return Number.NaN;
}

/** Stable ASCII quality enum for any 16-bit code. */
export function qualityOf(code: number): QualityCode {
  const c = Math.trunc(code);
  if (c < 0 || c > 0xffff) return 'invalid';
  if (c <= R16_MAX_CODE) return 'ok';
  if (c === R16_SATURATED) return 'saturated';
  if (c === R16_OVER_RANGE) return 'over_range';
  if (c === R16_INVALID) return 'invalid';
  return 'reserved';
}

let ohmTextLut: string[] | null = null;
let qualityTextLut: string[] | null = null;

/** 65536-entry ohm text LUT: at most 3 decimals trimmed; blank for non-valid codes. */
export function ohmTextTable(): readonly string[] {
  if (ohmTextLut === null) {
    const out = new Array<string>(65536).fill('');
    for (let code = 0; code <= R16_MAX_CODE; code++) out[code] = formatOhm(decodeOhms(code));
    ohmTextLut = out;
  }
  return ohmTextLut;
}

/** 65536-entry quality text LUT (ok/reserved/saturated/over_range/invalid). */
export function qualityTextTable(): readonly string[] {
  if (qualityTextLut === null) {
    const out = new Array<string>(65536);
    for (let code = 0; code < 65536; code++) out[code] = qualityOf(code);
    qualityTextLut = out;
  }
  return qualityTextLut;
}

export function ohmTextForCode(code: number): string {
  return ohmTextTable()[code & 0xffff] ?? '';
}

export function qualityTextForCode(code: number): string {
  return qualityTextTable()[code & 0xffff] ?? 'invalid';
}

/** Raw code as unsigned decimal text. */
export function codeTextForCode(code: number): string {
  return String(code & 0xffff);
}
