// Exact decimal mHz parsing and board capability limits.
// 以整数 mHz 为准的十进制帧率解析与板卡能力限制；绝不使用浮点决定 ACK。
import { CAP_CONTINUOUS, CAP_SINGLE, DIR_FWD, DIR_REV, MODE_P2, MODEL_L1, MODEL_SIM, ROLE_UART, ROLE_USB } from './constants';
import type { Info } from './types';

export const MHZ_PER_HZ = 1000;
export const PROTOCOL_MAX_MHZ = 0xffffffff;
export const MIN_CONTINUOUS_MHZ = 1;
export const DEFAULT_RATE_MHZ = 10000;
export const COMMON_RATE_MHZ = [100, 200, 500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1000000] as const;

export type RateParseCode =
  | 'empty' | 'negative' | 'zero' | 'nonfinite' | 'exponent' | 'ambiguous_thousands'
  | 'over_precision' | 'out_of_range' | 'format' | 'not_int' | 'over_limit';

export interface RateParseResult {
  ok: boolean;
  mhz: number | null;
  code?: RateParseCode;
  text: string;
}

/**
 * Parse decimal text (zh-CN/en-US both use '.'; commas are always ambiguous thousands).
 * Rejects +/-, exponents, spaces/underscores, >3 non-zero fractional digits, and u32 overflow.
 */
export function parseRateText(text: string, options: { allowZero?: boolean; lang?: string } = {}): RateParseResult {
  if (typeof text !== 'string') return { ok: false, mhz: null, code: 'format', text: String(text ?? '') };
  const rawOriginal = text;
  let raw = text.trim();
  if (!raw) return { ok: false, mhz: null, code: 'empty', text: rawOriginal };
  const low = raw.toLowerCase();
  if (['nan', '+nan', '-nan', 'inf', '+inf', '-inf', 'infinity', '+infinity', '-infinity'].includes(low)) {
    return { ok: false, mhz: null, code: 'nonfinite', text: rawOriginal };
  }
  if (/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+$/.test(raw)) {
    return { ok: false, mhz: null, code: 'exponent', text: rawOriginal };
  }
  if (/[a-zA-Z]/.test(raw)) return { ok: false, mhz: null, code: 'format', text: rawOriginal };
  if (raw[0] === '-') return { ok: false, mhz: null, code: 'negative', text: rawOriginal };
  if (raw[0] === '+') {
    raw = raw.slice(1);
    if (!raw) return { ok: false, mhz: null, code: 'format', text: rawOriginal };
  }
  if (/[\s_'\u2019\uff0c]/.test(raw)) return { ok: false, mhz: null, code: 'ambiguous_thousands', text: rawOriginal };
  // zh-CN/en-US use '.', matching desktop; explicit comma-decimal locales are supported for parity.
  // zh/en 使用 '.'；显式逗号小数语言按语言解析，以保持与桌面纯模型一致。
  const commaDecimal = /^(de|fr|es|it|pt|nl|pl|ru|tr|id|vi|da|fi|nb|sv|cs|sk|hu|ro|bg|hr|sl|sr|lt|lv|et|el|uk)$/.test(
    String(options.lang ?? '').replace('_', '-').trim().toLowerCase().split('-')[0] ?? ''
  );
  let intPart = raw;
  let fracPart = '';
  if (commaDecimal) {
    if (raw.includes('.') || (raw.match(/,/g) ?? []).length > 1) {
      return { ok: false, mhz: null, code: 'ambiguous_thousands', text: rawOriginal };
    }
    const comma = raw.indexOf(',');
    if (comma >= 0) {
      intPart = raw.slice(0, comma);
      fracPart = raw.slice(comma + 1);
      if (!fracPart) return { ok: false, mhz: null, code: 'format', text: rawOriginal };
      if (!intPart) intPart = '0';
    }
  } else {
    if (raw.includes(',')) return { ok: false, mhz: null, code: 'ambiguous_thousands', text: rawOriginal };
    if ((raw.match(/\./g) ?? []).length > 1) return { ok: false, mhz: null, code: 'ambiguous_thousands', text: rawOriginal };
    const dot = raw.indexOf('.');
    if (dot >= 0) {
      intPart = raw.slice(0, dot);
      fracPart = raw.slice(dot + 1);
      if (!fracPart) return { ok: false, mhz: null, code: 'format', text: rawOriginal };
      if (!intPart) intPart = '0';
    }
  }
  if (!/^\d+$/.test(intPart) || (fracPart && !/^\d+$/.test(fracPart))) {
    return { ok: false, mhz: null, code: 'format', text: rawOriginal };
  }
  if (fracPart.length > 3) {
    if (/[^0]/.test(fracPart.slice(3))) return { ok: false, mhz: null, code: 'over_precision', text: rawOriginal };
    fracPart = fracPart.slice(0, 3);
  }
  fracPart = fracPart.padEnd(3, '0');
  // Avoid Number precision loss for big integer parts: use BigInt.
  let mhzBig: bigint;
  try {
    mhzBig = BigInt(intPart) * 1000n + BigInt(fracPart || '0');
  } catch {
    return { ok: false, mhz: null, code: 'format', text: rawOriginal };
  }
  if (mhzBig > BigInt(PROTOCOL_MAX_MHZ)) return { ok: false, mhz: null, code: 'out_of_range', text: rawOriginal };
  const mhz = Number(mhzBig);
  if (mhz === 0 && !options.allowZero) return { ok: false, mhz: null, code: 'zero', text: rawOriginal };
  return { ok: true, mhz, text: rawOriginal };
}

/** Exact integer mHz formatting with minimal fractional digits (never float rounding). */
export function formatMhz(mhz: number | null | undefined): string {
  if (mhz === null || mhz === undefined || !Number.isFinite(mhz) || !Number.isInteger(mhz)) return '—';
  if (mhz < 0) return '-' + formatMhz(-mhz);
  const whole = Math.floor(mhz / 1000);
  const frac = mhz % 1000;
  if (frac === 0) return String(whole);
  if (frac % 100 === 0) return whole + '.' + frac / 100;
  if (frac % 10 === 0) return whole + '.' + String(frac / 10).padStart(2, '0');
  return whole + '.' + String(frac).padStart(3, '0');
}

export function formatHz(mhz: number | null | undefined, unit = 'Hz'): string {
  const text = formatMhz(mhz);
  return text === '—' ? text : text + ' ' + unit;
}

export function formatFramePeriod(mhz: number | null | undefined): string {
  if (mhz === null || mhz === undefined || mhz <= 0) return '—';
  // Matches desktop format_frame_period: seconds with 3 decimals, ms with 1 decimal, trim zeros.
  // 与桌面一致：秒保留 3 位、毫秒保留 1 位并去掉尾随零。
  const ms = 1_000_000 / mhz;
  if (ms >= 1000) {
    const sec = (ms / 1000).toFixed(3).replace(/\.?0+$/, '');
    return sec + ' s';
  }
  const val = ms.toFixed(1).replace(/\.?0+$/, '');
  return (val === '' || val === '-0' ? '0' : val) + ' ms';
}

export interface RateCapability {
  model: number;
  mode: number;
  direction: number;
  capMhz: number;
  singleAllowed: boolean;
  continuousAllowed: boolean;
  supported: boolean;
  maxAcqMhz: number;
  maxPortMhz: number;
  reason?: string;
}

export function getSupportedDirections(info: Info): number[] {
  if (info.model === MODEL_L1) return [DIR_FWD];
  if (info.bidir) {
    const dirs = new Set<number>();
    for (const lim of info.bidir.limits) if (info.bidir.flags & lim.direction) dirs.add(lim.direction);
    return Array.from(dirs).sort();
  }
  return [DIR_FWD];
}

export function getSupportedModes(info: Info, direction: number): number[] {
  if (info.model === MODEL_L1) {
    if (info.modeTablePresent) {
      if (info.modeTableProblem) return [];
      return Array.from(new Set(info.modeTable.map((m) => m.mode))).sort();
    }
    return [MODE_P2];
  }
  if (info.bidir) {
    const modes = new Set<number>();
    for (const lim of info.bidir.limits) {
      if (lim.direction !== direction || !(info.bidir.flags & lim.direction)) continue;
      if (info.modeTablePresent) {
        const entry = info.modeTable.find((m) => m.mode === lim.mode);
        if (!entry) continue;
      }
      modes.add(lim.mode);
    }
    return Array.from(modes).sort();
  }
  if (info.modeTablePresent) {
    if (info.modeTable.length === 0 || info.modeTableProblem) return [];
    return Array.from(new Set(info.modeTable.map((m) => m.mode))).sort();
  }
  return [MODE_P2];
}

/** Return undefined if no mode table was announced, null if present but this mode is absent. */
function modeTableLimit(info: Info, mode: number): number | null | undefined {
  if (!info.modeTablePresent) return undefined;
  if (info.modeTable.length === 0 || info.modeTableProblem) return null;
  const entry = info.modeTable.find((m) => m.mode === mode);
  return entry ? entry.mhz : null;
}

/** Capability ceiling for one interface/mode/direction combination. */
export function getRateCapability(info: Info, mode: number, direction: number): RateCapability {
  const capsSingle = (info.caps & CAP_SINGLE) !== 0;
  const capsContinuous = (info.caps & CAP_CONTINUOUS) !== 0;
  const base: RateCapability = {
    model: info.model,
    mode,
    direction,
    capMhz: 0,
    singleAllowed: capsSingle,
    continuousAllowed: false,
    supported: false,
    maxAcqMhz: info.maxAcqMhz,
    maxPortMhz: info.maxPortMhz
  };
  if (info.model === MODEL_L1) {
    if (mode !== MODE_P2 || direction !== DIR_FWD) return { ...base, reason: 'mode_unsupported' };
    if (info.bidirProblem) return { ...base, reason: 'bidir_invalid' };
    if (info.bidir) return { ...base, reason: 'bidir_invalid' };
    if (info.modeTableProblem) return { ...base, reason: 'mode_unsupported' };
    const table = modeTableLimit(info, mode);
    if (table === null) return { ...base, reason: 'mode_unsupported' };
    const cap = Math.min(info.maxAcqMhz, info.maxPortMhz, table ?? Infinity);
    // A mode-table entry with 0 mHz disables single reads as well (desktop parity).
    const singleAllowed = capsSingle && !(table === 0);
    return { ...base, capMhz: cap, supported: true, singleAllowed, continuousAllowed: capsContinuous && cap > 0 };
  }
  if (info.bidir) {
    if (info.bidirProblem) return { ...base, reason: 'bidir_invalid' };
    if (info.modeTableProblem) return { ...base, reason: 'mode_unsupported' };
    if (!(info.bidir.flags & direction)) return { ...base, reason: 'direction_unsupported' };
    const limit = info.bidir.limits.find((l) => l.mode === mode && l.direction === direction);
    if (!limit) return { ...base, reason: 'mode_unsupported' };
    const table = modeTableLimit(info, mode);
    if (table === null) return { ...base, reason: 'mode_unsupported' };
    const cap = Math.min(info.maxAcqMhz, info.maxPortMhz, limit.mhz, table ?? Infinity);
    // Bidir limit 0 still allows single if caps.bit0; a tag3 zero entry denies single.
    const singleAllowed = capsSingle && table !== 0;
    return { ...base, capMhz: cap, supported: true, singleAllowed, continuousAllowed: capsContinuous && cap > 0 };
  }
  if (info.modeTablePresent) {
    if (info.modeTableProblem) return { ...base, reason: 'mode_unsupported' };
    const table = modeTableLimit(info, mode);
    if (table === null || table === undefined) return { ...base, reason: 'mode_unsupported' };
    const cap = Math.min(info.maxAcqMhz, info.maxPortMhz, table);
    return { ...base, capMhz: cap, supported: true, singleAllowed: capsSingle && table !== 0, continuousAllowed: capsContinuous && cap > 0 };
  }
  if (![1, 2, 3].includes(mode)) return { ...base, reason: 'mode_unsupported' };
  const cap = Math.min(info.maxAcqMhz, info.maxPortMhz);
  return { ...base, capMhz: cap, supported: true, continuousAllowed: capsContinuous && cap > 0 };
}

export interface RateValidation extends RateCapability {
  ok: boolean;
  requestedMhz: number;
  errorCode?: 'mode_unsupported' | 'single_disabled' | 'continuous_disabled' | 'max_zero' | 'rate_zero' | 'over_limit' | 'over_precision';
  requested?: number;
}

export function validateRateRequest(info: Info, mode: number, direction: number, mhz: number, single: boolean): RateValidation {
  const cap = getRateCapability(info, mode, direction);
  const err = (errorCode: NonNullable<RateValidation['errorCode']>): RateValidation => ({ ...cap, ok: false, requestedMhz: mhz, errorCode });
  if (!cap.supported) return err('mode_unsupported');
  if (single) {
    if (!cap.singleAllowed) return err('single_disabled');
    return { ...cap, ok: true, requestedMhz: 0 };
  }
  if (!cap.continuousAllowed) return err(cap.capMhz === 0 ? 'max_zero' : 'continuous_disabled');
  if (!Number.isInteger(mhz) || mhz < MIN_CONTINUOUS_MHZ) return err('rate_zero');
  if (mhz > cap.capMhz) return err('over_limit');
  return { ...cap, ok: true, requestedMhz: mhz };
}

export interface RatePreset {
  mhz: number;
  kind: 'cap' | 'recent' | 'common';
}

/** Dropdown candidates: current caps + recent + common, all strictly within caps. */
export function buildRatePresets(capMhz: number, recent: number[] = [], includeSingleZero = false): RatePreset[] {
  const out: RatePreset[] = [];
  const seen = new Set<number>();
  const add = (mhz: number, kind: RatePreset['kind']) => {
    if (!Number.isInteger(mhz) || mhz < 0 || mhz > capMhz || seen.has(mhz)) return;
    if (mhz === 0 && !includeSingleZero) return;
    seen.add(mhz);
    out.push({ mhz, kind });
  };
  add(capMhz, 'cap');
  for (const r of recent) add(r, 'recent');
  for (const c of COMMON_RATE_MHZ) add(c, 'common');
  return out;
}

export function defaultRateTextFor(info: Info, role: number): string {
  if (info.model === MODEL_SIM && info.bidir) return '8.125';
  if (info.model === MODEL_L1) return role === ROLE_UART || info.maxPortMhz <= 10000 ? '10' : '123.456';
  const caps = getRateCapability(info, getSupportedModes(info, DIR_FWD)[0] ?? MODE_P2, DIR_FWD);
  if (caps.capMhz > 0) return formatMhz(Math.min(caps.capMhz, 123456));
  return '10';
}

export function rateErrorKey(code: RateParseCode | RateValidation['errorCode'] | undefined): string {
  switch (code) {
    case 'over_limit': return 'error.rateOutOfRange';
    case 'over_precision': return 'error.rateTooPrecise';
    case 'zero': return 'error.rateNotPositive';
    case 'max_zero': return 'error.rateMaxZero';
    case 'mode_unsupported': return 'error.modeUnsupported';
    case 'single_disabled': return 'error.capsSingle';
    case 'continuous_disabled': return 'error.capsContinuous';
    case 'empty': return 'error.rateInvalid';
    default: return 'error.rateInvalid';
  }
}

export function rateErrorReason(code: RateParseCode | RateValidation['errorCode'] | undefined, fallback = ''): string {
  switch (code) {
    case 'empty': return 'empty input';
    case 'negative': return 'negative value';
    case 'zero': return 'zero is not allowed for continuous acquisition';
    case 'nonfinite': return 'NaN/Infinity';
    case 'exponent': return 'exponent notation is not allowed';
    case 'ambiguous_thousands': return 'ambiguous thousands/decimal separator';
    case 'over_precision': return 'more than three fractional digits';
    case 'out_of_range': return 'exceeds u32 mHz range';
    case 'format': return 'invalid number format';
    case 'over_limit': return 'above the interface limit';
    case 'max_zero': return 'maximum is zero';
    case 'mode_unsupported': return 'mode or direction unsupported';
    case 'single_disabled': return 'single read not supported';
    case 'continuous_disabled': return 'continuous acquisition not supported';
    default: return fallback || 'invalid rate';
  }
}

export { ROLE_USB, ROLE_UART, MODEL_L1, MODEL_SIM };