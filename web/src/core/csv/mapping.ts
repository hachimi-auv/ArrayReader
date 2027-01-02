// Coordinate-space / mapping resolution for CSV export (12x12 board -> 9x9 sensor, or raw board).
// 解析导出坐标：有映射快照且 coordinate_space=sensor 时按传感器坐标输出；board 为显式板端诊断。
// Mirrors desktop resolve_export_mapping / _gather_sensor_context / _normalize_mapping.

import { CsvExportError } from './errors';
import { sanitizeFreeText } from './format';
import type { CsvSource } from './source';

export interface ExportWarning {
  code: string;
  detail: string;
  [key: string]: unknown;
}

export interface ResolvedMapping {
  coordinate_space: 'sensor' | 'sensor_identity' | 'board_diagnostic' | 'board_identity';
  board_rows: number;
  board_cols: number;
  sensor_rows: number;
  sensor_cols: number;
  output_rows: number;
  output_cols: number;
  point_map: number[];
  applied: boolean;
  diagnostic: boolean;
  identity: boolean;
  mapping_complete: boolean;
  axis_swap: boolean;
  sensor_row_to_board: number[] | null;
  sensor_col_to_board: number[] | null;
  used_board_rows: number[];
  used_board_cols: number[];
  unused_board_rows: number[];
  unused_board_cols: number[];
  undetermined_board_rows: number[];
  undetermined_board_cols: number[];
  undetermined_sensor_rows: number[];
  undetermined_sensor_cols: number[];
  mapping_meta: Record<string, unknown>;
  sensor_context_meta: Record<string, unknown>;
  coordinate_note: string;
  unused_vs_bad: Record<string, unknown>;
  rate: Record<string, unknown>;
  compensation: Record<string, unknown> | null;
  curve: Record<string, unknown> | null;
  sensor: Record<string, unknown> | null;
  profile: Record<string, unknown> | null;
  wiring: Record<string, unknown> | null;
  path: Record<string, unknown> | null;
  warnings: ExportWarning[];
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function intOrNull(v: unknown): number | null {
  if (v === null || v === undefined || typeof v === 'boolean') return null;
  const n = Number(v);
  return Number.isFinite(n) && Number.isInteger(n) ? n : null;
}

function looksLikeLocalPath(text: string): boolean {
  return /^[A-Za-z]:[\\/]|^\\\\|^\/(?:home|Users|tmp|var|mnt|media|private)\//i.test(text.trim());
}

/** Recursively sanitise metadata snapshots: drop personal paths/notes, neutralise free text. */
export function sanitizeContextObject(obj: unknown, depth = 0): unknown {
  if (depth > 5) return '…';
  if (Array.isArray(obj)) return obj.slice(0, 128).map((x) => sanitizeContextObject(x, depth + 1));
  if (isRecord(obj)) {
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(obj).slice(0, 160)) {
      const kl = key.toLowerCase();
      if (['path', 'file', 'filename', 'local_path', 'source_path', 'source_file', 'dir', 'directory', 'folder',
        'user', 'username', 'notes', 'note', 'comment', 'comments', 'raw_path'].includes(kl)) {
        if (!(kl === 'path' && isRecord(obj[key]))) continue;
      }
      const v = obj[key];
      if (typeof v === 'string' && looksLikeLocalPath(v)) continue;
      out[key] = sanitizeContextObject(v, depth + 1);
    }
    return out;
  }
  if (typeof obj === 'string') return sanitizeFreeText(obj, { limit: 240 });
  if (obj === null || typeof obj === 'boolean') return obj;
  if (typeof obj === 'number') return Number.isFinite(obj) ? obj : null;
  if (typeof obj === 'bigint') return obj.toString();
  return sanitizeFreeText(String(obj), { limit: 240 });
}

function looksLikeMapping(d: unknown): d is Record<string, unknown> {
  return isRecord(d) && ['sensor_row_to_board', 'sensor_col_to_board', 'row_to_sensor', 'col_to_sensor', 'mapping_complete', 'axis_swap']
    .some((k) => k in d);
}

interface GatheredContext {
  ctx: Record<string, unknown>;
  mappingRaw: Record<string, unknown> | null;
  injected: boolean;
  mappingSource: string;
}

/** Mirror desktop _gather_sensor_context. */
export function gatherSensorContext(source: CsvSource, injected?: Record<string, unknown> | null): GatheredContext {
  const manifest = source.manifest ?? {};
  const ctx: Record<string, unknown> = {};
  let mappingRaw: Record<string, unknown> | null = null;
  let injectedFlag = false;
  let mappingSource = 'none';
  const sources: Array<[string, Record<string, unknown>]> = [];
  const rawInjected = injected ?? source.exportMapping ?? null;
  if (isRecord(rawInjected)) {
    injectedFlag = true;
    sources.push(['injected', rawInjected]);
  }
  for (const key of ['sensor_context', 'export_sensor_context', 'mapping_snapshot', 'mapping', 'wiring_map', 'wiring', 'sensor']) {
    const v = manifest[key];
    if (isRecord(v)) sources.push([key, v]);
  }
  const comp = manifest.components;
  if (isRecord(comp)) {
    for (const key of ['sensor_context', 'mapping_snapshot', 'mapping', 'wiring_map', 'wiring', 'sensor', 'sensor_profile']) {
      const v = comp[key];
      if (isRecord(v)) sources.push(['components.' + key, v]);
    }
  }
  for (const [label, item] of sources) {
    const wrapper = isRecord(item.mapping);
    if (wrapper) {
      if (mappingRaw === null) {
        mappingRaw = item.mapping as Record<string, unknown>;
        mappingSource = label.startsWith('injected') ? 'injected' : label + '.mapping';
      }
      for (const k of Object.keys(item)) {
        if (k === 'mapping' || k === 'sensor_context') continue;
        if (!(k in ctx)) ctx[k] = item[k];
      }
    } else if (looksLikeMapping(item)) {
      if (mappingRaw === null) {
        mappingRaw = item;
        mappingSource = label;
      }
      for (const k of ['sensor', 'profile', 'sensor_profile', 'wiring', 'path', 'path_params', 'compensation', 'curve', 'rate', 'version', 'name', 'direction', 'sensor_id']) {
        if (k in item && typeof item[k] !== 'boolean' && !(k in ctx)) ctx[k] = item[k];
      }
    } else {
      for (const k of Object.keys(item)) {
        if (k === 'mapping' && isRecord(item[k])) {
          if (mappingRaw === null) {
            mappingRaw = item[k] as Record<string, unknown>;
            mappingSource = label.startsWith('injected') ? 'injected' : label + '.mapping';
          }
        } else if (!(k in ctx)) {
          ctx[k] = item[k];
        }
      }
    }
  }
  for (const k of ['sensor', 'sensor_profile', 'profile', 'wiring', 'path', 'path_params', 'compensation', 'curve', 'rate', 'rate_config', 'sensor_binding']) {
    const v = manifest[k];
    if (isRecord(v) && !(k in ctx)) ctx[k] = v;
  }
  return { ctx, mappingRaw, injected: injectedFlag, mappingSource };
}

function normBoardList(value: unknown, zeroBased: boolean): Array<number | null> | null {
  if (value === null || value === undefined) return null;
  if (!Array.isArray(value)) throw new CsvExportError('invalid_mapping', 'mapping index list is not a list');
  return value.map((item) => {
    if (item === null || item === undefined) return null;
    const v = intOrNull(item);
    if (v === null) throw new CsvExportError('invalid_mapping', 'mapping index ' + JSON.stringify(item) + ' is not an integer');
    return zeroBased ? v + 1 : v;
  });
}

function invertBoardToSensor(values: unknown, sensorCount: number, boardLen: number): Array<number | null> {
  const out = new Array<number | null>(sensorCount).fill(null);
  const vals = Array.isArray(values) ? values : [];
  if (vals.length !== boardLen) {
    throw new CsvExportError('invalid_mapping', 'board-to-sensor list length ' + vals.length + ' != board size ' + boardLen);
  }
  for (let bi = 0; bi < vals.length; bi++) {
    const sv = vals[bi];
    if (sv === null || sv === undefined) continue;
    const s = intOrNull(sv);
    if (s === null || !(s >= 1 && s <= sensorCount)) {
      throw new CsvExportError('invalid_mapping', 'board channel ' + (bi + 1) + ' maps to invalid sensor index ' + JSON.stringify(sv));
    }
    if (out[s - 1] !== null) throw new CsvExportError('invalid_mapping', 'duplicate sensor index ' + s + ' in mapping');
    out[s - 1] = bi + 1;
  }
  return out;
}

interface NormalizedMapping {
  board_rows: number; board_cols: number; sensor_rows: number; sensor_cols: number;
  axis_swap: boolean;
  sensor_row_to_board: Array<number | null>; sensor_col_to_board: Array<number | null>;
  used_board_rows: number[]; used_board_cols: number[];
  unused_board_rows: number[]; unused_board_cols: number[];
  undetermined_board_rows: number[]; undetermined_board_cols: number[];
  undetermined_sensor_rows: number[]; undetermined_sensor_cols: number[];
  complete: boolean;
  point_map: number[];
  version: string; name: string; direction: string;
  raw_mapping: Record<string, unknown>;
}

function normalizeMapping(rawIn: Record<string, unknown>, boardRows: number, boardCols: number, ctx: Record<string, unknown>): NormalizedMapping {
  const raw = rawIn;
  let br = intOrNull(raw.board_rows);
  let bc = intOrNull(raw.board_cols);
  for (const srcKey of ['board_size', 'board_raw_size']) {
    const sv = raw[srcKey];
    if ((br === null || bc === null) && isRecord(sv)) {
      br = br ?? intOrNull(sv.rows);
      bc = bc ?? intOrNull(sv.cols);
    }
  }
  br = br ?? boardRows;
  bc = bc ?? boardCols;
  if (br !== boardRows || bc !== boardCols) {
    throw new CsvExportError('invalid_mapping', 'mapping board size ' + br + 'x' + bc + ' does not match raw frame geometry ' + boardRows + 'x' + boardCols, { reason: 'board_dimension_mismatch' });
  }
  const axisSwap = Boolean(raw.axis_swap);
  const sensor = isRecord(ctx.sensor) ? ctx.sensor : {};
  const sensorSize = isRecord(raw.sensor_size) ? raw.sensor_size : {};
  let srN = intOrNull(raw.sensor_rows) ?? intOrNull(sensor.rows) ?? intOrNull(sensorSize.rows);
  let scN = intOrNull(raw.sensor_cols) ?? intOrNull(sensor.cols) ?? intOrNull(sensorSize.cols);
  const zeroBased = Boolean(raw.zero_based);
  let sr: Array<number | null> | null;
  let sc: Array<number | null> | null;
  const rawSr = raw.sensor_row_to_board ?? raw.sensor_row_to_board_1based ?? null;
  const rawSc = raw.sensor_col_to_board ?? raw.sensor_col_to_board_1based ?? null;
  if (rawSr === null && raw.row_to_sensor !== undefined && raw.row_to_sensor !== null) {
    const r2s = Array.isArray(raw.row_to_sensor) ? raw.row_to_sensor : [];
    const c2s = Array.isArray(raw.col_to_sensor) ? raw.col_to_sensor : [];
    const rVals = r2s.filter((x) => x !== null && x !== undefined).map((x) => Number(x));
    const cVals = c2s.filter((x) => x !== null && x !== undefined).map((x) => Number(x));
    if (axisSwap) {
      if (srN === null) srN = cVals.length ? Math.max(...cVals) : (r2s.length || null);
      if (scN === null) scN = rVals.length ? Math.max(...rVals) : (c2s.length || null);
    } else {
      if (srN === null) srN = rVals.length ? Math.max(...rVals) : (r2s.length || null);
      if (scN === null) scN = cVals.length ? Math.max(...cVals) : (c2s.length || null);
    }
    if (srN === null || scN === null) throw new CsvExportError('invalid_mapping', 'cannot determine sensor dimensions from row_to_sensor/col_to_sensor');
    if (axisSwap) {
      sr = invertBoardToSensor(c2s, srN, bc);
      sc = invertBoardToSensor(r2s, scN, br);
    } else {
      sr = invertBoardToSensor(r2s, srN, br);
      sc = invertBoardToSensor(c2s, scN, bc);
    }
  } else {
    sr = normBoardList(rawSr, zeroBased);
    sc = normBoardList(rawSc, zeroBased);
    if (sr === null || sc === null) {
      throw new CsvExportError('invalid_mapping', 'mapping needs sensor_row_to_board/sensor_col_to_board or row_to_sensor/col_to_sensor');
    }
    if (srN === null) srN = sr.length;
    if (scN === null) scN = sc.length;
  }
  if (!srN || !scN || srN < 1 || scN < 1) throw new CsvExportError('invalid_mapping', 'sensor dimensions must be >= 1');
  if (sr.length !== srN || sc.length !== scN) {
    throw new CsvExportError('invalid_mapping', 'mapping list lengths (' + sr.length + ', ' + sc.length + ') do not match sensor size ' + srN + 'x' + scN, { reason: 'length_mismatch' });
  }
  const limitSr = axisSwap ? bc : br;
  const limitSc = axisSwap ? br : bc;
  if (srN > limitSr || scN > limitSc) {
    throw new CsvExportError('invalid_mapping', 'sensor ' + srN + 'x' + scN + ' exceeds board capacity on this axis (axis_swap=' + axisSwap + ', board ' + br + 'x' + bc + ')', { reason: 'capacity_exceeded' });
  }
  for (const [label, values, limit] of [['sensor_row_to_board', sr, limitSr], ['sensor_col_to_board', sc, limitSc]] as Array<[string, Array<number | null>, number]>) {
    const seen = new Set<number>();
    for (const v of values) {
      if (v === null) continue;
      if (!Number.isInteger(v) || !(v >= 1 && v <= limit)) {
        throw new CsvExportError('invalid_mapping', label + ' value ' + JSON.stringify(v) + ' outside 1..' + limit, { reason: 'out_of_range' });
      }
      if (seen.has(v)) throw new CsvExportError('invalid_mapping', label + ' has duplicate board index ' + v, { reason: 'duplicate_channel' });
      seen.add(v);
    }
  }
  const hasNone = sr.some((v) => v === null) || sc.some((v) => v === null);
  let complete = raw.mapping_complete !== false && !hasNone;
  if (raw.mapping_complete === false) complete = false;
  const usedRowsAll = (axisSwap ? sc : sr).filter((v): v is number => v !== null);
  const usedColsAll = (axisSwap ? sr : sc).filter((v): v is number => v !== null);
  const usedBoardRows = Array.from(new Set(usedRowsAll)).sort((a, b) => a - b);
  const usedBoardCols = Array.from(new Set(usedColsAll)).sort((a, b) => a - b);
  const explicitUnusedRows = normBoardList(raw.unused_board_rows, false);
  const explicitUnusedCols = normBoardList(raw.unused_board_cols, false);
  const explicitUndetRows = normBoardList(raw.undetermined_board_rows, false) ?? [];
  const explicitUndetCols = normBoardList(raw.undetermined_board_cols, false) ?? [];
  if (explicitUnusedRows !== null) {
    if (explicitUnusedRows.some((v) => v === null || !(v >= 1 && v <= br))) throw new CsvExportError('invalid_mapping', 'unused_board_rows contains invalid board row index');
    if (explicitUnusedRows.some((v) => usedBoardRows.includes(v as number))) throw new CsvExportError('invalid_mapping', 'unused_board_rows overlaps mapped board rows', { reason: 'unused_overlap' });
  }
  if (explicitUnusedCols !== null) {
    if (explicitUnusedCols.some((v) => v === null || !(v >= 1 && v <= bc))) throw new CsvExportError('invalid_mapping', 'unused_board_cols contains invalid board col index');
    if (explicitUnusedCols.some((v) => usedBoardCols.includes(v as number))) throw new CsvExportError('invalid_mapping', 'unused_board_cols overlaps mapped board cols', { reason: 'unused_overlap' });
  }
  const computedUnusedRows = Array.from({ length: br }, (_, i) => i + 1).filter((i) => !usedBoardRows.includes(i));
  const computedUnusedCols = Array.from({ length: bc }, (_, i) => i + 1).filter((i) => !usedBoardCols.includes(i));
  let unusedRows: number[];
  let unusedCols: number[];
  let undetRows: number[];
  let undetCols: number[];
  if (complete) {
    const setEq = (a: Array<number | null>, b: number[]) => new Set(a.filter((x): x is number => x !== null)).size === new Set(b).size &&
      b.every((x) => a.includes(x));
    if (explicitUnusedRows !== null && !setEq(explicitUnusedRows, computedUnusedRows)) throw new CsvExportError('invalid_mapping', 'declared unused_board_rows disagree with mapped channels', { reason: 'unused_mismatch' });
    if (explicitUnusedCols !== null && !setEq(explicitUnusedCols, computedUnusedCols)) throw new CsvExportError('invalid_mapping', 'declared unused_board_cols disagree with mapped channels', { reason: 'unused_mismatch' });
    if (explicitUndetRows.length || explicitUndetCols.length) throw new CsvExportError('invalid_mapping', 'complete mapping must not declare undetermined channels', { reason: 'undetermined_on_complete' });
    unusedRows = computedUnusedRows;
    unusedCols = computedUnusedCols;
    undetRows = [];
    undetCols = [];
  } else {
    unusedRows = Array.from(new Set((explicitUnusedRows ?? []) as number[])).sort((a, b) => a - b);
    unusedCols = Array.from(new Set((explicitUnusedCols ?? []) as number[])).sort((a, b) => a - b);
    const undetR = new Set<number>((explicitUndetRows ?? []) as number[]);
    const undetC = new Set<number>((explicitUndetCols ?? []) as number[]);
    for (let i = 1; i <= br; i++) if (!usedBoardRows.includes(i) && !unusedRows.includes(i)) undetR.add(i);
    for (let i = 1; i <= bc; i++) if (!usedBoardCols.includes(i) && !unusedCols.includes(i)) undetC.add(i);
    undetRows = Array.from(undetR).sort((a, b) => a - b);
    undetCols = Array.from(undetC).sort((a, b) => a - b);
  }
  const undetSensorRows = sr.map((v, i) => (v === null ? i + 1 : null)).filter((v): v is number => v !== null);
  const undetSensorCols = sc.map((v, i) => (v === null ? i + 1 : null)).filter((v): v is number => v !== null);
  const pointMap: number[] = [];
  if (complete) {
    for (let sri = 0; sri < srN; sri++) {
      for (let sci = 0; sci < scN; sci++) {
        const srVal = sr[sri] as number;
        const scVal = sc[sci] as number;
        if (axisSwap) {
          const brdR = scVal - 1;
          const brdC = srVal - 1;
          const flat = brdR * bc + brdC;
          if (!(flat >= 0 && flat < br * bc)) throw new CsvExportError('invalid_mapping', 'mapped index outside raw frame');
          pointMap.push(flat);
        } else {
          const brdR = srVal - 1;
          const brdC = scVal - 1;
          const flat = brdR * bc + brdC;
          if (!(flat >= 0 && flat < br * bc)) throw new CsvExportError('invalid_mapping', 'mapped index outside raw frame');
          pointMap.push(flat);
        }
      }
    }
    if (new Set(pointMap).size !== pointMap.length) throw new CsvExportError('invalid_mapping', 'mapping is not one-to-one (duplicate sensor cell)', { reason: 'duplicate_cell' });
  }
  return {
    board_rows: br, board_cols: bc, sensor_rows: srN, sensor_cols: scN, axis_swap: axisSwap,
    sensor_row_to_board: sr, sensor_col_to_board: sc,
    used_board_rows: usedBoardRows, used_board_cols: usedBoardCols,
    unused_board_rows: unusedRows, unused_board_cols: unusedCols,
    undetermined_board_rows: undetRows, undetermined_board_cols: undetCols,
    undetermined_sensor_rows: undetSensorRows, undetermined_sensor_cols: undetSensorCols,
    complete, point_map: pointMap,
    version: String(raw.version ?? raw.mapping_version ?? raw.revision ?? raw.preset_version ?? ''),
    name: String(raw.name ?? raw.preset_name ?? raw.label ?? ''),
    direction: String(raw.direction ?? ctx.direction ?? ''),
    raw_mapping: raw,
  };
}

function safeRate(source: CsvSource): Record<string, unknown> {
  const session = source.session ?? {};
  const wireBytes = 16 + 2 * source.rows * source.cols + 2;
  const hz = (key: string): number | null => {
    const v = session[key];
    if (v === null || v === undefined) return null;
    const n = Number(v);
    return Number.isFinite(n) ? Math.round((n / 1000) * 1e6) / 1e6 : null;
  };
  const out: Record<string, unknown> = {
    requested_hz: hz('mhz_req'),
    ack_hz: hz('mhz_ack'),
    mode: session.mode ?? null,
    raw_frame: {
      rows: source.rows, cols: source.cols, wire_bytes: wireBytes,
      note: 'raw recorded frames remain at board size (e.g. 12x12 payload 288 B + header/CRC = 306 B); small-sensor output does not reduce scan/transfer rate',
    },
    source: 'recording manifest session (mhz_req/mhz_ack are milli-Hz)',
  };
  // V1.1 dual-firmware/precision-profile semantics: target report (ACK), internal matrices, polarity,
  // span and timestamp meaning. Emitted only when V1.1 session keys exist so old records/goldens stay unchanged.
  // V1.1 双固件/精测档语义：目标回报（ACK）、内部矩阵数、极性、跨度与时间戳含义；仅 V1.1 会话存在时输出，旧记录/黄金样例不变。
  const v11Keys = ['strategy', 'acquisition_profile_id', 'acquisition_profile_n', 'acquisition_profile_mode',
    'acquisition_profile_flags', 'acquisition_profile_span_us', 'acquisition_profile_integ_ns',
    'acquisition_profile_table_version', 'acquisition_profile_actual_mhz', 'polarity', 'timestamp_meaning'];
  if (v11Keys.some((k) => k in session)) {
    const actualRaw = session.acquisition_profile_actual_mhz;
    const actualPresent = actualRaw !== undefined && actualRaw !== null;
    const hzValue = (v: unknown): number | null => {
      if (v === undefined || v === null) return null;
      const n = Number(v);
      return Number.isFinite(n) ? Math.round((n / 1000) * 1e6) / 1e6 : null;
    };
    out.profile = {
      strategy: session.strategy ?? '',
      id: session.acquisition_profile_id ?? null,
      n: session.acquisition_profile_n ?? null,
      mode: session.acquisition_profile_mode ?? null,
      flags: session.acquisition_profile_flags ?? null,
      table_version: session.acquisition_profile_table_version ?? null,
      actual_mhz: actualPresent ? actualRaw : null,
      actual_hz: actualPresent ? hzValue(actualRaw) : hz('mhz_ack'),
      span_us: session.acquisition_profile_span_us ?? null,
      integ_ns: session.acquisition_profile_integ_ns ?? null,
      polarity: session.polarity ?? 'bipolar',
      timestamp_meaning: session.timestamp_meaning ?? 'group_first_scan_start',
    };
    for (const k of ['target_mcu', 'observed_mcu', 'layout_id', 'identity_status']) {
      if (k in session) out[k] = session[k];
    }
  }
  return out;
}

const MAPPING_RULES = [
  'mapping is applied exactly once between raw board frames and output rows; REV frames are already logical and are never transposed again',
  'raw R16 codes and quality flags move with the same index; no value is recomputed or masked',
  'unused board channels are not bad points; mapped sensor points that decode invalid/reserved/saturated/over-range stay in place with ohm blank and a stable quality enum',
  'no silent mask/trim: sensor-coordinate output is the default when a mapping snapshot exists; raw board diagnostics require the explicit coordinate_space=board option',
];

/**
 * Resolve coordinate space and mapping. Default coordinate_space="sensor": applies a recorded
 * mapping snapshot (sensor coordinates, unused channels excluded, never marked bad). Explicit
 * coordinate_space="board" is a raw board diagnostic export including unmapped channel readings.
 * A missing mapping snapshot keeps raw board logical coordinates (sensor == board).
 */
export function resolveExportMapping(source: CsvSource, coordinateSpace: string, injected?: Record<string, unknown> | null): ResolvedMapping {
  const boardRows = source.rows;
  const boardCols = source.cols;
  const { ctx, mappingRaw, injected: injectedFlag, mappingSource } = gatherSensorContext(source, injected);
  const present = mappingRaw !== null;
  const space = coordinateSpace === 'board' ? 'board' : 'sensor';
  const warnings: ExportWarning[] = [];
  let norm: NormalizedMapping | null = null;
  let valid = true;
  let reason = '';
  let reported: Record<string, unknown> | null = null;
  let undetSr: number[] = [];
  let undetSc: number[] = [];
  let rawUnusedRows: number[] = [];
  let rawUnusedCols: number[] = [];
  let rawUndetRows: number[] = [];
  let rawUndetCols: number[] = [];
  if (present && mappingRaw) {
    try {
      norm = normalizeMapping(mappingRaw, boardRows, boardCols, ctx);
      if (!norm.complete) {
        undetSr = norm.undetermined_sensor_rows;
        undetSc = norm.undetermined_sensor_cols;
        rawUnusedRows = norm.unused_board_rows;
        rawUnusedCols = norm.unused_board_cols;
        rawUndetRows = norm.undetermined_board_rows;
        rawUndetCols = norm.undetermined_board_cols;
      }
    } catch (error) {
      valid = false;
      const code = error instanceof CsvExportError ? error.code : 'invalid_mapping';
      const msg = error instanceof Error ? error.message : String(error);
      reason = msg;
      if (space === 'sensor' && code === 'invalid_mapping' && msg.includes('undetermined')) {
        // incomplete mapping is a different stable code; normalizeMapping flags it below.
      }
      if (space === 'sensor') {
        if (mappingRaw && mappingRaw.mapping_complete === false) {
          throw new CsvExportError('mapping_incomplete', 'mapping snapshot has undetermined channels; complete the mapping or explicitly choose board diagnostic export', { reason: msg });
        }
        throw error instanceof CsvExportError ? error : new CsvExportError('invalid_mapping', msg);
      }
      norm = null;
    }
    if (norm && !norm.complete && space === 'sensor') {
      throw new CsvExportError('mapping_incomplete', 'mapping snapshot has undetermined channels; complete the mapping or explicitly choose board diagnostic export', {
        undetermined_sensor_rows: norm.undetermined_sensor_rows,
        undetermined_sensor_cols: norm.undetermined_sensor_cols,
        undetermined_board_rows: norm.undetermined_board_rows,
        undetermined_board_cols: norm.undetermined_board_cols,
        unused_board_rows: norm.unused_board_rows,
        unused_board_cols: norm.unused_board_cols,
      });
    }
    if (norm) {
      rawUnusedRows = norm.unused_board_rows;
      rawUnusedCols = norm.unused_board_cols;
      rawUndetRows = norm.undetermined_board_rows;
      rawUndetCols = norm.undetermined_board_cols;
    } else {
      rawUnusedRows = Array.isArray(mappingRaw.unused_board_rows) ? mappingRaw.unused_board_rows.map((x) => Number(x)).filter((x) => Number.isInteger(x)) : [];
      rawUnusedCols = Array.isArray(mappingRaw.unused_board_cols) ? mappingRaw.unused_board_cols.map((x) => Number(x)).filter((x) => Number.isInteger(x)) : [];
      rawUndetRows = Array.isArray(mappingRaw.undetermined_board_rows) ? mappingRaw.undetermined_board_rows.map((x) => Number(x)).filter((x) => Number.isInteger(x)) : [];
      rawUndetCols = Array.isArray(mappingRaw.undetermined_board_cols) ? mappingRaw.undetermined_board_cols.map((x) => Number(x)).filter((x) => Number.isInteger(x)) : [];
    }
  }
  let outputRows: number;
  let outputCols: number;
  let sensorRows: number;
  let sensorCols: number;
  let effective: ResolvedMapping['coordinate_space'];
  let diagnostic = false;
  let identity = false;
  let applied = false;
  let pointMap: number[];
  let complete: boolean;
  let usedRows: number[];
  let usedCols: number[];
  let unusedRows: number[];
  let unusedCols: number[];
  let undetRows: number[];
  let undetCols: number[];
  if (space === 'sensor') {
    if (present && norm && norm.complete) {
      outputRows = norm.sensor_rows;
      outputCols = norm.sensor_cols;
      sensorRows = outputRows;
      sensorCols = outputCols;
      effective = 'sensor';
      diagnostic = false;
      identity = false;
      applied = true;
      pointMap = [...norm.point_map];
      complete = true;
      usedRows = norm.used_board_rows;
      usedCols = norm.used_board_cols;
      unusedRows = norm.unused_board_rows;
      unusedCols = norm.unused_board_cols;
      undetRows = norm.undetermined_board_rows;
      undetCols = norm.undetermined_board_cols;
      undetSr = norm.undetermined_sensor_rows;
      undetSc = norm.undetermined_sensor_cols;
    } else {
      outputRows = boardRows;
      outputCols = boardCols;
      sensorRows = boardRows;
      sensorCols = boardCols;
      effective = 'sensor_identity';
      diagnostic = false;
      identity = true;
      applied = false;
      pointMap = Array.from({ length: boardRows * boardCols }, (_, i) => i);
      complete = true;
      usedRows = Array.from({ length: boardRows }, (_, i) => i + 1);
      usedCols = Array.from({ length: boardCols }, (_, i) => i + 1);
      unusedRows = [];
      unusedCols = [];
      undetRows = [];
      undetCols = [];
    }
  } else {
    outputRows = boardRows;
    outputCols = boardCols;
    sensorRows = norm?.sensor_rows ?? boardRows;
    sensorCols = norm?.sensor_cols ?? boardCols;
    if (present) {
      effective = 'board_diagnostic';
      diagnostic = true;
      identity = false;
      applied = false;
      pointMap = Array.from({ length: boardRows * boardCols }, (_, i) => i);
      complete = norm ? norm.complete : false;
      usedRows = norm?.used_board_rows ?? [];
      usedCols = norm?.used_board_cols ?? [];
      unusedRows = rawUnusedRows;
      unusedCols = rawUnusedCols;
      undetRows = rawUndetRows;
      undetCols = rawUndetCols;
      warnings.push({
        code: 'board_diagnostic_export',
        detail: 'explicit board diagnostic export: raw board ' + boardRows + 'x' + boardCols + ' coordinates (' + (boardRows * boardCols) +
          ' points); unmapped channels are included as raw readings and are NOT sensor bad points',
      });
      if (!norm || !complete) {
        warnings.push({
          code: 'mapping_incomplete_board_diagnostic',
          detail: 'mapping snapshot is incomplete/invalid; board diagnostic export records undetermined/unused channels without trimming them',
        });
      }
    } else {
      effective = 'board_identity';
      diagnostic = true;
      identity = true;
      applied = false;
      pointMap = Array.from({ length: boardRows * boardCols }, (_, i) => i);
      complete = true;
      usedRows = Array.from({ length: boardRows }, (_, i) => i + 1);
      usedCols = Array.from({ length: boardCols }, (_, i) => i + 1);
      unusedRows = [];
      unusedCols = [];
      undetRows = [];
      undetCols = [];
    }
  }
  const compRaw = isRecord(ctx.compensation) ? ctx.compensation : null;
  const compEnabled = Boolean(compRaw && (compRaw.enabled === true || compRaw.applied === true));
  const compModelRaw = compRaw ? (compRaw.model ?? compRaw.type ?? null) : null;
  const compVersionRaw = compRaw ? (compRaw.version ?? null) : null;
  if (compEnabled) {
    warnings.push({
      code: 'compensation_snapshot_not_applied',
      detail: 'source snapshot records resistance compensation enabled, but raw frames only carry R16 codes; exported resistance is uncompensated raw LUT decode and the snapshot is reported in metadata',
    });
  }
  let identityNote = '';
  let coordinateNote = '';
  if (effective === 'sensor_identity' || effective === 'board_identity') {
    identityNote = 'no mapping snapshot recorded; raw board logical coordinates (sensor == board)';
    coordinateNote = 'raw board logical coordinates ' + boardRows + 'x' + boardCols + ' (' + (boardRows * boardCols) + ' points); no mapping snapshot recorded';
  } else if (effective === 'sensor') {
    coordinateNote = 'sensor-coordinate output ' + sensorRows + 'x' + sensorCols + ' (' + (sensorRows * sensorCols) + ' points) mapped once from raw board ' + boardRows + 'x' + boardCols + '; ' +
      'R/C are 1-based sensor logical indices; raw codes/quality move with the same index; unused board channels are excluded and are not bad points';
  } else {
    coordinateNote = 'board diagnostic output ' + boardRows + 'x' + boardCols + ' (' + (boardRows * boardCols) + ' points) in raw board logical coordinates; ' +
      'includes unmapped channels as raw readings; unused channels are not sensor bad points; mapping snapshot recorded in metadata';
  }
  const mappedSensorPoints = present && norm && norm.complete ? sensorRows * sensorCols : null;
  const unusedVsBad: Record<string, unknown> = {
    mapped_sensor_points: mappedSensorPoints,
    board_points: boardRows * boardCols,
    unused_channels_excluded_from_sensor_output: effective === 'sensor',
    unused_board_rows_1based: unusedRows,
    unused_board_cols_1based: unusedCols,
    undetermined_board_rows_1based: undetRows,
    undetermined_board_cols_1based: undetCols,
    unused_vs_bad: 'unused board rows/cols have no physical sensor connection and are excluded from sensor-coordinate output; they are never marked as bad points. Mapped sensor points with invalid/reserved/saturated/over-range R16 codes stay at their coordinates with ohm blank and a quality enum.',
  };
  const rate = safeRate(source);
  const sensorMeta = isRecord(ctx.sensor) ? sanitizeContextObject(ctx.sensor) as Record<string, unknown> : {};
  const profileMeta = isRecord(ctx.profile) ? sanitizeContextObject(ctx.profile) as Record<string, unknown>
    : (isRecord(ctx.sensor_profile) ? sanitizeContextObject(ctx.sensor_profile) as Record<string, unknown> : {});
  const curveMeta = isRecord(ctx.curve)
    ? sanitizeContextObject(ctx.curve) as Record<string, unknown>
    : { present: false, sensor_id: '', version: '', method: null, direction: '', point_count: 0, source: 'recording-time calibration snapshot' };
  const wiringMeta = isRecord(ctx.wiring) ? sanitizeContextObject(ctx.wiring) as Record<string, unknown> : {};
  const pathMeta = isRecord(ctx.path)
    ? sanitizeContextObject(ctx.path) as Record<string, unknown>
    : { present: false, note: 'no external cable/adapter/contact/path resistance parameters recorded in the source snapshot' };
  // Mirrors desktop compensation summary: raw resistance is always exported; snapshot is metadata only.
  const compensationMeta: Record<string, unknown> = {
    applied: Boolean(compRaw && compRaw.applied === true),
    enabled: compEnabled,
    exported_resistance: 'raw R16 code decoded through R16 LUT to ohm; no line/path compensation subtracted',
    model: compModelRaw === null || compModelRaw === undefined ? null : sanitizeFreeText(compModelRaw, { limit: 80 }),
    version: compVersionRaw === null || compVersionRaw === undefined ? null : sanitizeFreeText(compVersionRaw, { limit: 80 }),
    note: 'derived/compensated resistance is never produced here; if the source snapshot records compensation it is reported but raw resistance is exported unchanged',
    snapshot_present: compRaw !== null,
  };
  const rawMappingSnapshot = mappingRaw ? sanitizeContextObject(mappingRaw) : (norm ? sanitizeContextObject(norm.raw_mapping) : null);
  const sensorContextMeta: Record<string, unknown> = {
    schema: 'arrayreader.sensor_context/1',
    sensor: sensorMeta,
    profile: profileMeta,
    curve: curveMeta,
    wiring: wiringMeta,
    path: pathMeta,
    compensation: compensationMeta,
    rate,
    unused_vs_bad: unusedVsBad,
    resistance_compensation_applied: false,
    identity_note: identityNote,
  };
  const mappingMeta: Record<string, unknown> = present && norm
    ? {
      schema: 'arrayreader.export.mapping/1', present: true, injected: injectedFlag, source: mappingSource,
      version: sanitizeFreeText(norm.version, { limit: 120 }), name: sanitizeFreeText(norm.name, { limit: 120 }),
      direction: sanitizeFreeText(norm.direction || source.direction || '', { limit: 40 }),
      coordinate_space: effective, diagnostic, identity, applied,
      valid, reason: sanitizeFreeText(reason, { limit: 200 }),
      board_raw_size: { rows: boardRows, cols: boardCols },
      sensor_size: { rows: sensorRows, cols: sensorCols },
      output_size: { rows: outputRows, cols: outputCols },
      axis_swap: norm.axis_swap, mapping_complete: norm.complete,
      sensor_row_to_board_1based: norm.sensor_row_to_board,
      sensor_col_to_board_1based: norm.sensor_col_to_board,
      used_board_rows_1based: usedRows, used_board_cols_1based: usedCols,
      unused_board_rows_1based: unusedRows, unused_board_cols_1based: unusedCols,
      undetermined_board_rows_1based: undetRows, undetermined_board_cols_1based: undetCols,
      undetermined_sensor_rows_1based: undetSr, undetermined_sensor_cols_1based: undetSc,
      rules: MAPPING_RULES,
      raw_mapping_snapshot: rawMappingSnapshot,
      sensor_context: sensorContextMeta,
    }
    : {
      schema: 'arrayreader.export.mapping/1', present, injected: injectedFlag, source: mappingSource,
      version: '', name: '', direction: source.direction || '',
      coordinate_space: effective, diagnostic, identity, applied: false,
      valid, reason: sanitizeFreeText(reason, { limit: 240 }),
      board_raw_size: { rows: boardRows, cols: boardCols },
      sensor_size: { rows: sensorRows, cols: sensorCols },
      output_size: { rows: outputRows, cols: outputCols },
      axis_swap: false, mapping_complete: present ? false : true,
      sensor_row_to_board_1based: present ? null : Array.from({ length: boardRows }, (_, i) => i + 1),
      sensor_col_to_board_1based: present ? null : Array.from({ length: boardCols }, (_, i) => i + 1),
      used_board_rows_1based: present ? null : Array.from({ length: boardRows }, (_, i) => i + 1),
      used_board_cols_1based: present ? null : Array.from({ length: boardCols }, (_, i) => i + 1),
      unused_board_rows_1based: unusedRows, unused_board_cols_1based: unusedCols,
      undetermined_board_rows_1based: undetRows, undetermined_board_cols_1based: undetCols,
      undetermined_sensor_rows_1based: [], undetermined_sensor_cols_1based: [],
      rules: MAPPING_RULES,
      note: present ? 'mapping snapshot could not be validated; raw diagnostics still available' : 'no mapping snapshot recorded in the source; output uses raw board logical coordinates (sensor == board)',
      raw_mapping_snapshot: rawMappingSnapshot,
      sensor_context: sensorContextMeta,
    };
  // Desktop MappingResolution.summary() adds these flattened fields on top of _build_mapping_meta.
  Object.assign(mappingMeta, {
    used_board_rows: usedRows, used_board_cols: usedCols,
    unused_board_rows: unusedRows, unused_board_cols: unusedCols,
    undetermined_board_rows: undetRows, undetermined_board_cols: undetCols,
    undetermined_sensor_rows: undetSr, undetermined_sensor_cols: undetSc,
    sensor_row_to_board: norm ? norm.sensor_row_to_board : null,
    sensor_col_to_board: norm ? norm.sensor_col_to_board : null,
    warnings,
    coordinate_note: coordinateNote,
  });
  return {
    coordinate_space: effective,
    board_rows: boardRows, board_cols: boardCols, sensor_rows: sensorRows, sensor_cols: sensorCols,
    output_rows: outputRows, output_cols: outputCols,
    point_map: pointMap, applied, diagnostic, identity, mapping_complete: complete,
    axis_swap: norm?.axis_swap ?? false,
    sensor_row_to_board: norm ? norm.sensor_row_to_board.map((v) => v ?? 0) : null,
    sensor_col_to_board: norm ? norm.sensor_col_to_board.map((v) => v ?? 0) : null,
    used_board_rows: usedRows, used_board_cols: usedCols,
    unused_board_rows: unusedRows, unused_board_cols: unusedCols,
    undetermined_board_rows: undetRows, undetermined_board_cols: undetCols,
    undetermined_sensor_rows: undetSr, undetermined_sensor_cols: undetSc,
    mapping_meta: mappingMeta, sensor_context_meta: sensorContextMeta,
    coordinate_note: coordinateNote, unused_vs_bad: unusedVsBad, rate,
    compensation: compensationMeta, curve: curveMeta, sensor: sensorMeta, profile: profileMeta,
    wiring: wiringMeta, path: pathMeta, warnings,
  };
}
