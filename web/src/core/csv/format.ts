// Desktop-compatible text/time formatting and filename helpers.
// 与桌面端 csv_export.py 严格对齐的数值、时间、CSV 转义、文件名与公式注入中和规则。
// All functions here are pure and locale-independent (stable ASCII decimal dot).

import { CsvExportError } from './errors';

export const FRAME_KEYS = ['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc'] as const;
export const UNWRAPPED_KEY = 'device_us_unwrapped' as const;
export const MEASURE_ORDER = ['ohm', 'code', 'quality', 'pressure'] as const;
export const WIDE_SUFFIX: Record<string, string> = { ohm: 'ohm', code: 'code', quality: 'quality', pressure: 'kPa' };
export const LONG_COLUMN: Record<string, string> = {
  ohm: 'resistance_ohm', code: 'code', quality: 'quality', pressure: 'pressure_kPa',
};
export const TEMP_COLUMNS = [
  'host_utc', 'host_rel_s', 'frame_us', 'boot', 'source_id', 'kind',
  'status', 'value_c', 'value_centi_c', 'sample_us', 'age_us',
] as const;

export const QUALITY_DEFINITIONS: Record<string, string> = {
  ok: 'valid R16 code (0..65000); ohm column carries the decoded value (0 ohm is valid)',
  reserved: 'reserved R16 status code (65001..65532); ohm/pressure blank',
  saturated: 'saturated R16 code 65533; ohm/pressure blank',
  over_range: 'over-range R16 code 65534; ohm/pressure blank',
  invalid: 'invalid R16 code 65535; ohm/pressure blank',
};

export const TIME_DEFINITIONS: Record<string, string> = {
  frame_index: '0-based original frame ordinal in the source record index; never renumbered by range/extraction',
  seq: 'device frame sequence number as recorded',
  device_us_raw: 'raw 32-bit wrapping device microsecond counter, preserved unchanged',
  device_us_unwrapped: 'optional: device microseconds unwrapped across 32-bit rollover relative to the original first frame (per session)',
  host_rel_s: 'host receive monotonic time relative to the ORIGINAL first frame of the record, in seconds with 6 fractional digits (microseconds)',
  host_utc: 'host receive wall clock in ISO 8601 UTC with 6 fractional digits',
};

export type BigIntLike = bigint | number | string;

/** Convert a ns/epoch integer to bigint. Callers must pass bigint for values above 2^53. */
export function toBigIntValue(value: BigIntLike): bigint {
  if (typeof value === 'bigint') return value;
  if (typeof value === 'number') {
    if (!Number.isFinite(value) || !Number.isInteger(value)) {
      throw new RangeError('expected an integer nanosecond value, got ' + String(value));
    }
    return BigInt(value);
  }
  const text = String(value).trim();
  if (!/^[+-]?\d+$/.test(text)) throw new RangeError('expected a decimal integer, got ' + JSON.stringify(value));
  return BigInt(text);
}

function floorDiv(a: bigint, b: bigint): bigint {
  // Python-style floor division (round toward -infinity).
  let q = a / b;
  if (a % b !== 0n && (a < 0n) !== (b < 0n)) q -= 1n;
  return q;
}

function pad2(n: number | bigint): string {
  return String(n).padStart(2, '0');
}

/** At most 3 decimals, trailing zeros trimmed; null/NaN/Inf -> empty; 0 stays "0". Desktop format_ohm. */
export function formatOhm(value: unknown): string {
  if (value === null || value === undefined) return '';
  const v = Number(value);
  if (!Number.isFinite(v)) return '';
  const text = v.toFixed(3).replace(/0+$/, '').replace(/\.$/, '');
  if (text === '' || text === '-0' || text === '+0') return '0';
  return text;
}

/** At most 6 decimals, trailing zeros trimmed; null/NaN/Inf -> empty. Desktop format_pressure. */
export function formatPressure(value: unknown): string {
  if (value === null || value === undefined) return '';
  const v = Number(value);
  if (!Number.isFinite(v)) return '';
  const text = v.toFixed(6).replace(/0+$/, '').replace(/\.$/, '');
  if (text === '' || text === '-0' || text === '+0') return '0';
  return text;
}

/**
 * Integer nanoseconds -> seconds text with microsecond precision (6 decimals).
 * Mirrors desktop format_rel_seconds: negative values keep the sign on the whole text.
 * Example: 2500000 -> "0.002500"; -1500 -> "-0.000001".
 */
export function formatRelSeconds(relNs: BigIntLike): string {
  const value = toBigIntValue(relNs);
  const sign = value < 0n ? '-' : '';
  const abs = value < 0n ? -value : value;
  const sec = abs / 1_000_000_000n;
  const rem = abs % 1_000_000_000n;
  return sign + sec.toString() + '.' + (rem / 1000n).toString().padStart(6, '0');
}

/**
 * Nanosecond Unix epoch -> ISO 8601 UTC with 6 fractional digits (microseconds, truncated).
 * Uses pure bigint civil-date arithmetic so no precision or Date-range loss occurs.
 * Matches desktop format_iso_utc_ns, e.g. 1700000000002000000 -> "2023-11-14T22:13:20.002000Z".
 */
export function formatIsoUtcNs(unixNs: BigIntLike): string {
  const ns = toBigIntValue(unixNs);
  const sec = floorDiv(ns, 1_000_000_000n);
  const rem = ns - sec * 1_000_000_000n; // 0..999999999
  const micro = rem / 1000n;
  const days = floorDiv(sec, 86400n);
  let sod = sec - days * 86400n;
  const hh = sod / 3600n;
  sod -= hh * 3600n;
  const mi = sod / 60n;
  const ss = sod - mi * 60n;
  // Howard Hinnant's civil_from_days (proleptic Gregorian, UTC).
  const z = days + 719468n;
  const era = floorDiv(z, 146097n);
  const doe = z - era * 146097n;
  const yoe = (doe - doe / 1460n + doe / 36524n - doe / 146096n) / 365n;
  let y = yoe + era * 400n;
  const doy = doe - (365n * yoe + yoe / 4n - yoe / 100n);
  const mp = (5n * doy + 2n) / 153n;
  const d = doy - (153n * mp + 2n) / 5n + 1n;
  const m = mp + (mp < 10n ? 3n : -9n);
  if (m <= 2n) y += 1n;
  const yearText = y < 0n
    ? '-' + (-y).toString().padStart(4, '0')
    : y.toString().padStart(4, '0');
  return yearText + '-' + pad2(m) + '-' + pad2(d) + 'T' + pad2(hh) + ':' + pad2(mi) + ':' + pad2(ss) + '.' +
    micro.toString().padStart(6, '0') + 'Z';
}

/** Seconds -> HH:MM:SS.ffffff; hours may exceed 24. Desktop format_hms. */
export function formatHms(seconds: number): string {
  let total = Number(seconds || 0);
  if (!Number.isFinite(total) || total < 0) total = 0;
  const micro = Math.round(total * 1_000_000);
  const hours = Math.floor(micro / 3_600_000_000);
  let rem = micro % 3_600_000_000;
  const minutes = Math.floor(rem / 60_000_000);
  rem %= 60_000_000;
  const secs = Math.floor(rem / 1_000_000);
  const frac = rem % 1_000_000;
  return pad2(hours) + ':' + pad2(minutes) + ':' + pad2(secs) + '.' + String(frac).padStart(6, '0');
}

const TIME_RE = /^\s*(?:(\d+):)?(?:(\d+):)?(\d+(?:\.\d+)?)\s*$/;

/**
 * Parse time range text: seconds ("12.5"), MM:SS(.fff) or HH:MM:SS(.ffffff); hours may exceed 24.
 * Mirrors desktop parse_time_text and raises CsvExportError("invalid_time").
 */
export function parseTimeText(text: string | number | null | undefined): number {
  if (typeof text === 'number') {
    if (!Number.isFinite(text) || text < 0) {
      throw new CsvExportError('invalid_time', 'time must be a non-negative finite number: ' + String(text));
    }
    return text;
  }
  const raw = text === null || text === undefined ? '' : String(text).trim();
  const m = TIME_RE.exec(raw);
  if (!m) throw new CsvExportError('invalid_time', 'cannot parse time ' + JSON.stringify(raw) + '; use HH:MM:SS.ffffff');
  const hText = m[1];
  const mText = m[2];
  const sText = m[3] ?? '';
  const seconds = Number(sText);
  let minutes = 0;
  let hours = 0;
  if (hText !== undefined && mText !== undefined) {
    hours = Number.parseInt(hText, 10);
    minutes = Number.parseInt(mText, 10);
  } else if (mText !== undefined) {
    minutes = Number.parseInt(mText, 10);
  } else if (hText !== undefined) {
    // only one colon: treat as MM:SS (hText is minutes)
    minutes = Number.parseInt(hText, 10);
    hours = 0;
  }
  if (minutes >= 60 || (raw.includes(':') && seconds >= 60)) {
    throw new CsvExportError('invalid_time', 'minutes/seconds out of range in ' + JSON.stringify(raw));
  }
  return hours * 3600 + minutes * 60 + seconds;
}

function roundHalfEven(x: number): number {
  const f = Math.floor(x);
  const d = x - f;
  if (d < 0.5) return f;
  if (d > 0.5) return f + 1;
  return f % 2 === 0 ? f : f + 1;
}

/** Parse time text into integer nanoseconds (half-even rounding like Python round). */
export function parseTimeNs(text: string | number | null | undefined): number {
  return roundHalfEven(parseTimeText(text) * 1_000_000_000);
}

/** Coordinate label width, at least two digits (100x100 -> 3). */
export function coordWidth(rows: number, cols: number): number {
  return Math.max(2, String(Math.max(Math.trunc(rows || 0), Math.trunc(cols || 0), 1)).length);
}

/** 0-based logical coordinates -> R01C01 (1-based, zero padded). */
export function formatCellRef(row0: number, col0: number, rows: number, cols: number): string {
  const w = coordWidth(rows, cols);
  return 'R' + String(row0 + 1).padStart(w, '0') + 'C' + String(col0 + 1).padStart(w, '0');
}

const CELL_REF_RE = /^[Rr]\s*(\d+)\s*[Cc]\s*(\d+)$/;

/** Parse R03C08 list (comma/semicolon/whitespace separated) into unique 0-based [row, col] pairs. */
export function parseCellRefs(text: string, rows: number, cols: number): Array<[number, number]> {
  const raw = String(text ?? '').replace(/，/g, ',').replace(/；/g, ';');
  const tokens = raw.trim().split(/[,;\s]+/).filter(Boolean);
  const out: Array<[number, number]> = [];
  const seen = new Set<string>();
  for (const token of tokens) {
    const m = CELL_REF_RE.exec(token);
    if (!m) throw new CsvExportError('invalid_point', 'invalid point reference ' + JSON.stringify(token) + '; expected like R03C08');
    const r1 = Number.parseInt(m[1] ?? '', 10);
    const c1 = Number.parseInt(m[2] ?? '', 10);
    if (!(r1 >= 1 && r1 <= rows && c1 >= 1 && c1 <= cols)) {
      throw new CsvExportError('point_out_of_range', 'point ' + token + ' is outside ' + rows + 'x' + cols);
    }
    const key = (r1 - 1) + ',' + (c1 - 1);
    if (!seen.has(key)) {
      seen.add(key);
      out.push([r1 - 1, c1 - 1]);
    }
  }
  if (out.length === 0) throw new CsvExportError('empty_selection', 'no points selected');
  return out;
}

/**
 * Neutralise free text in metadata: strip control chars, clamp length, prefix a single quote for
 * spreadsheet formula prefixes (= + - @ Tab CR). Metadata only: CSV data cells are numeric/ASCII.
 */
export function sanitizeFreeText(value: unknown, options: { limit?: number } = {}): string {
  const limit = options.limit ?? 240;
  let text = value === null || value === undefined ? '' : String(value);
  const chars: string[] = [];
  for (const ch of Array.from(text)) chars.push(ch >= ' ' || ch === '\t' ? ch : ' ');
  text = chars.join('').trim();
  if (text.length > 0 && ['=', '+', '-', '@', '\t', '\r'].includes(text[0] ?? '')) text = "'" + text;
  const cps = Array.from(text);
  if (cps.length > limit) text = cps.slice(0, Math.max(0, limit - 1)).join('') + '…';
  return text;
}

/** Standard CSV cell escaping: quote and double quotes when the cell has comma, quote, CR or LF. */
export function csvEscape(cell: unknown): string {
  const text = cell === null || cell === undefined ? '' : String(cell);
  if (text.includes(',') || text.includes('"') || text.includes('\r') || text.includes('\n')) {
    return '"' + text.replace(/"/g, '""') + '"';
  }
  return text;
}

/** Fast path for known-safe numeric/ASCII/ISO cells; falls back to RFC4180 escaping if needed. */
export function safeCsvCell(text: unknown): string {
  const s = text === null || text === undefined ? '' : String(text);
  if (s.includes(',') || s.includes('"') || s.includes('\r') || s.includes('\n')) return csvEscape(s);
  return s;
}

/** Filename fragment like desktop _sanitize_filename_component: keeps CJK/spaces, replaces Windows-illegal chars. */
export function sanitizeFilenameComponent(value: unknown, fallback = 'record', limit = 56): string {
  let text = value === null || value === undefined ? '' : String(value);
  const chars: string[] = [];
  for (const ch of Array.from(text)) {
    const code = ch.codePointAt(0) ?? 0;
    chars.push('<>:"/\\|?*'.includes(ch) || code < 32 ? '_' : ch);
  }
  text = chars.join('').replace(/^[ .]+|[ .]+$/g, '');
  const cps = Array.from(text);
  if (cps.length > limit) text = cps.slice(0, limit).join('').replace(/[ .]+$/g, '');
  return text || fallback;
}

/** Remove known device/sensor UIDs and explicit UID-looking tokens from a suggested filename. */
export function stripUidLeakage(text: string, knownUids: Array<string | null | undefined> = []): string {
  let out = String(text ?? '');
  for (const raw of knownUids) {
    const uid = String(raw ?? '').trim();
    if (uid.length < 4) continue;
    const escaped = uid.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    out = out.replace(new RegExp(escaped, 'gi'), '');
  }
  out = out.replace(/\b(?:uid|sn|serial)[=_:\-\s]*[0-9a-f]{6,}(?![0-9a-f])/gi, '');
  return out;
}

const RESERVED_NAMES = new Set([
  'CON', 'PRN', 'AUX', 'NUL', 'CLOCK$', 'CONIN$', 'CONOUT$',
  'COM1', 'COM2', 'COM3', 'COM4', 'COM5', 'COM6', 'COM7', 'COM8', 'COM9',
  'LPT1', 'LPT2', 'LPT3', 'LPT4', 'LPT5', 'LPT6', 'LPT7', 'LPT8', 'LPT9',
]);
const ILLEGAL_NAME_RE = /[<>:"/\\|?*\u0000-\u001f]/;

export function normalizeExportName(name: unknown): string {
  let text = name === null || name === undefined ? '' : String(name).trim();
  if (text.toLowerCase().endsWith('.csv')) text = text.slice(0, -4).replace(/[ .]+$/g, '');
  return text;
}

/** Validate a user-entered export base name (without .csv) like desktop _validate_export_name. */
export function validateExportName(nameInput: string): { ok: boolean; code: string; message: string } {
  const name = normalizeExportName(nameInput);
  if (!name) return { ok: false, code: 'invalid_name', message: 'name is empty' };
  if (name.startsWith('.')) return { ok: false, code: 'invalid_name', message: 'name must not start with a dot' };
  if (ILLEGAL_NAME_RE.test(name)) {
    return { ok: false, code: 'invalid_name', message: 'name contains characters illegal in file names (< > : " / \\ | ? * or control)' };
  }
  if (name.endsWith('.') || name.endsWith(' ')) {
    return { ok: false, code: 'invalid_name', message: 'name must not end with a dot or space' };
  }
  if (RESERVED_NAMES.has(name.split('.')[0]?.toUpperCase() ?? '')) {
    return { ok: false, code: 'invalid_name', message: 'name is reserved by Windows' };
  }
  if (Array.from(name).length > 120) return { ok: false, code: 'invalid_name', message: 'name is longer than 120 characters' };
  if (name === '.' || name === '..') return { ok: false, code: 'invalid_name', message: 'name must not be . or ..' };
  return { ok: true, code: '', message: '' };
}

/**
 * Make a safe export base name (without extension) from arbitrary input: replaces Windows-illegal
 * characters/control chars/path separators, strips leading/trailing dots and spaces, avoids Windows
 * reserved device names, limits to 120 code points, and removes known UID leakage.
 * Use validateExportName() for strict user-input feedback; use this for suggested names.
 */
export function sanitizeExportName(nameInput: unknown, options: { knownUids?: Array<string | null | undefined>; fallback?: string; limit?: number } = {}): string {
  const fallback = options.fallback ?? 'ArrayReader_export';
  let text = stripUidLeakage(nameInput === null || nameInput === undefined ? '' : String(nameInput), options.knownUids);
  text = Array.from(text).map((ch) => {
    const code = ch.codePointAt(0) ?? 0;
    return ILLEGAL_NAME_RE.test(ch) || code < 32 ? '_' : ch;
  }).join('');
  text = text.replace(/\s+/g, ' ');
  text = text.replace(/^[ .]+|[ .]+$/g, '');
  text = text.replace(/_{2,}/g, '_');
  if (RESERVED_NAMES.has(text.split('.')[0]?.toUpperCase() ?? '')) text = '_' + text;
  const cps = Array.from(text);
  const limit = options.limit ?? 120;
  if (cps.length > limit) text = cps.slice(0, limit).join('').replace(/[ .]+$/g, '');
  return text || fallback;
}

export interface ExportNameSourceInfo {
  name?: string | null;
  rows?: number;
  cols?: number;
  geometry?: { rows?: number; cols?: number } | null;
  outputGeometry?: { rows?: number; cols?: number } | null;
  board?: { board_id?: string; model_label?: string; key?: string; uid_hex?: string } | null;
  direction?: string | null;
  sim?: boolean;
  coordinate_space?: string | null;
  coordinateSpace?: string | null;
  mapping?: { present?: boolean } | null;
  mappingPresent?: boolean;
  started_utc?: string | null;
  created_utc?: string | null;
  startedUtc?: string | null;
  createdUtc?: string | null;
}

const CONTENT_TOKEN: Record<string, string> = {
  full_array: 'fullarray', points: 'points', range: 'range', frame: 'frame', temperature: 'temperature',
};

/**
 * Desktop-compatible default export base name (no extension):
 *   <record>_<boardId>_<geometry>[_<direction>][_boarddiag][_SIM]_<YYYYMMDD_HHMMSS>_<contentToken>
 * Geometry becomes AxBtoCxD when mapping reduces 12x12 -> 9x9. Time comes from record start
 * (started_utc / created_utc) converted to local time; the offset is documented in metadata.
 * UID hex strings are stripped from the record/board name to avoid leaking device UIDs.
 * measureToken is optional and only appended when explicitly requested (the desktop name uses
 * the content token, not the measure; UI may pass "ohm" to produce "..._ohm").
 */
export function defaultExportName(
  sourceInfo: ExportNameSourceInfo,
  content = 'full_array',
  options: { when?: number | Date; timeZoneOffsetMinutes?: number; measureToken?: string; includeMeasureToken?: boolean } = {},
): string {
  const info = sourceInfo ?? {};
  const knownUids = [info.board?.uid_hex];
  const rec = sanitizeFilenameComponent(sanitizeFreeText(info.name || 'record', { limit: 40 }), 'record', 40);
  const geom = info.geometry ?? {};
  const rawRows = Math.trunc(Number(geom.rows ?? info.rows ?? 0) || 0);
  const rawCols = Math.trunc(Number(geom.cols ?? info.cols ?? 0) || 0);
  const board = info.board ?? {};
  let boardId = String(board.board_id || board.model_label || '');
  if (!boardId) {
    const key = String(board.key || '');
    const idx = key.indexOf(':');
    boardId = idx >= 0 ? (key.slice(idx + 1) || 'BOARD') : 'BOARD';
  }
  boardId = sanitizeFilenameComponent(stripUidLeakage(boardId.toUpperCase(), knownUids), 'BOARD', 16);
  let direction = String(info.direction || 'FWD').toUpperCase();
  if (direction !== 'FWD' && direction !== 'REV') direction = 'FWD';
  const outGeom = info.outputGeometry ?? {};
  const outRows = Math.trunc(Number(outGeom.rows ?? rawRows) || 0);
  const outCols = Math.trunc(Number(outGeom.cols ?? rawCols) || 0);
  const cleanRecord = stripUidLeakage(rec, knownUids).replace(/\s+/g, ' ').replace(/^[ .]+|[ .]+$/g, '') || 'record';
  const parts: string[] = [cleanRecord, boardId];
  if (outRows > 0 && outCols > 0) {
    if (outRows !== rawRows || outCols !== rawCols) parts.push(rawRows + 'x' + rawCols + 'to' + outRows + 'x' + outCols);
    else parts.push(outRows + 'x' + outCols);
  }
  parts.push(direction);
  if (String(info.coordinate_space ?? info.coordinateSpace ?? '') === 'board_diagnostic') parts.push('boarddiag');
  if (info.sim) parts.push('SIM');
  // Timestamp: record start -> local time (or explicit timezone offset / fallback now).
  const rawStart = info.started_utc ?? info.created_utc ?? info.startedUtc ?? info.createdUtc ?? null;
  let stamp: string;
  const offsetOverride = options.timeZoneOffsetMinutes;
  if (rawStart) {
    const ms = Date.parse(String(rawStart));
    if (Number.isFinite(ms)) {
      stamp = formatLocalStamp(new Date(ms), offsetOverride);
    } else {
      stamp = formatLocalStamp(options.when instanceof Date ? options.when : new Date(options.when ?? Date.now()), offsetOverride);
    }
  } else {
    stamp = formatLocalStamp(options.when instanceof Date ? options.when : new Date(options.when ?? Date.now()), offsetOverride);
  }
  parts.push(stamp);
  parts.push(CONTENT_TOKEN[content] ?? 'data');
  if (options.includeMeasureToken && options.measureToken) {
    parts.push(sanitizeFilenameComponent(options.measureToken, 'data', 16));
  }
  let base = parts.filter(Boolean).join('_');
  const cps = Array.from(base);
  if (cps.length > 120) base = cps.slice(0, 120).join('').replace(/[_ .]+$/g, '');
  return base;
}

function formatLocalStamp(date: Date, offsetMinutes?: number): string {
  let y: number;
  let mo: number;
  let d: number;
  let h: number;
  let mi: number;
  let s: number;
  if (offsetMinutes !== undefined && Number.isFinite(offsetMinutes)) {
    const shifted = new Date(date.getTime() + offsetMinutes * 60_000);
    y = shifted.getUTCFullYear(); mo = shifted.getUTCMonth() + 1; d = shifted.getUTCDate();
    h = shifted.getUTCHours(); mi = shifted.getUTCMinutes(); s = shifted.getUTCSeconds();
  } else {
    y = date.getFullYear(); mo = date.getMonth() + 1; d = date.getDate();
    h = date.getHours(); mi = date.getMinutes(); s = date.getSeconds();
  }
  return String(y).padStart(4, '0') + pad2(mo) + pad2(d) + '_' + pad2(h) + pad2(mi) + pad2(s);
}

/** Time-zone metadata for the naming timestamp (mirrors desktop _naming_time_info). */
export function namingTimeInfo(sourceInfo: ExportNameSourceInfo, options: { timeZoneOffsetMinutes?: number } = {}): Record<string, unknown> {
  const raw = sourceInfo.started_utc ?? sourceInfo.created_utc ?? sourceInfo.startedUtc ?? sourceInfo.createdUtc ?? '';
  if (!raw) {
    return { mode: 'local', basis: 'current time (record start missing)', utc_offset_seconds: null };
  }
  const ms = Date.parse(String(raw));
  if (!Number.isFinite(ms)) {
    return { mode: 'local', basis: 'current time (record start missing)', utc_offset_seconds: null };
  }
  const offsetMinutes = options.timeZoneOffsetMinutes ?? -new Date(ms).getTimezoneOffset();
  const local = new Date(ms + offsetMinutes * 60_000);
  const p = (n: number) => String(n).padStart(2, '0');
  return {
    mode: 'local',
    basis: 'record start (started_utc/created_utc converted from UTC to local time)',
    local_time: local.getUTCFullYear() + p(local.getUTCMonth() + 1) + p(local.getUTCDate()) + '_' +
      p(local.getUTCHours()) + p(local.getUTCMinutes()) + p(local.getUTCSeconds()),
    utc_offset_seconds: Math.round(offsetMinutes * 60),
    record_start_utc: String(raw),
  };
}

/** UTF-8 encode/decode without Node-only APIs (browser + Node global TextEncoder/TextDecoder). */
export function utf8Encode(text: string): Uint8Array {
  return new TextEncoder().encode(text);
}

export function utf8Decode(bytes: Uint8Array): string {
  return new TextDecoder('utf-8').decode(bytes);
}

export function utf8ByteLength(text: string): number {
  // Fast ASCII path covers all CSV data cells; fall back to UTF-8 for metadata/header safety.
  let ascii = true;
  for (let i = 0; i < text.length; i++) {
    if (text.charCodeAt(i) > 0x7f) { ascii = false; break; }
  }
  return ascii ? text.length : utf8Encode(text).length;
}
