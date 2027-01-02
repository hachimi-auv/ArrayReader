// Deterministic export planning: range/extraction selection, hit frames, column tables,
// Excel limits, warnings, row formulas and metadata context. Mirrors desktop build_plan.
// 导出计划：范围/抽取选择、命中帧、列分组、Excel 限制、警告、行数公式与元数据上下文；不读取整份帧数据。

import { CsvExportError } from './errors';
import { anomaliesFromDict, anomaliesToDict, profileStatusFromDict, profileStatusToDict } from '../recording/v11';
import {
  FRAME_KEYS, MEASURE_ORDER, UNWRAPPED_KEY, WIDE_SUFFIX, LONG_COLUMN, TEMP_COLUMNS,
  coordWidth, formatIsoUtcNs, sanitizeFreeText,
} from './format';
import type { Measure } from './format-types';
import { resolveExportMapping, type ExportWarning, type ResolvedMapping } from './mapping';
import { calibrationSummary } from './pressure';
import type { CsvIndexEntry, CsvSource, CsvTempEvent } from './source';
import {
  CSV_EXPORT_SCHEMA, DEFAULT_MAX_CHUNK_ROWS, EXCEL_MAX_COLUMNS, EXCEL_MAX_ROWS, SPACE_MARGIN_RATIO,
  chunkPolicyLimits, extractionToDict, normalizeSelection, rangeToDict, selectionToDict,
  type Content, type ChunkLimits, type ExtractionSpec, type Layout, type RangeSpec, type Selection,
  type SelectionInput,
} from './types';

export interface PlannedTable {
  table: number;
  kind: 'points' | 'all_points' | 'cols' | 'events';
  points?: Array<[number, number]>;
  cols?: number[];
  rows?: [number, number];
  column_count: number;
  columns: string[];
  first_column: string;
  last_column: string;
  frame_keys: string[];
}

export interface ExcelInfo {
  row_limit: number;
  column_limit: number;
  row_warning: boolean;
  column_warning: boolean;
  any_warning: boolean;
  max_table_columns: number;
  table_count: number;
  chunk_mode: string;
  note: string;
}

export interface ExportPlan {
  schema: string;
  plan_id: string;
  created_utc: string;
  source: Record<string, unknown>;
  selection: Selection;
  content: Content;
  layout: Layout;
  measures: Measure[];
  include_unwrapped: boolean;
  /** Output logical geometry (sensor coordinates when a mapping is applied). */
  rows: number;
  cols: number;
  raw_rows: number;
  raw_cols: number;
  output_rows: number;
  output_cols: number;
  coordinate_space: string;
  mapping_applied: boolean;
  mapping: ResolvedMapping;
  frame_keys: string[];
  tables: PlannedTable[];
  points: Array<[number, number]>;
  matrix_rows: [number, number] | null;
  matrix_cols: [number, number] | null;
  output_frames: number;
  range_hit_frames: number;
  data_rows: number;
  column_count: number;
  column_count_total: number;
  table_count: number;
  units_kind: 'frames' | 'entries';
  row_formula: Record<string, unknown>;
  extraction: Record<string, unknown>;
  range_resolved: Record<string, unknown>;
  excel: ExcelInfo;
  warnings: ExportWarning[];
  sampled: boolean;
  export_ctx: {
    base_ns: bigint;
    window_start_ns?: bigint | null;
    extract_t0_ns?: bigint | null;
    target_frame_index?: number;
    unwrap_first_us?: number;
  };
}

export interface SelectedHit {
  entry: CsvIndexEntry;
  relNs: bigint;
  unwrapUs: number;
}

export interface SelectedEventHit {
  event: CsvTempEvent;
  relNs: bigint;
  eventIndex: number;
}

export function nowIsoSeconds(now?: number | Date): string {
  const d = now instanceof Date ? now : new Date(now ?? Date.now());
  return d.toISOString().replace(/\.\d{3}Z$/, 'Z');
}

/** Random export/plan id (16 hex chars) without Node-only APIs. */
export function randomHex(byteCount = 8): string {
  const bytes = new Uint8Array(byteCount);
  const c = (globalThis as { crypto?: { getRandomValues?: (arr: Uint8Array) => Uint8Array } }).crypto;
  if (c && typeof c.getRandomValues === 'function') {
    c.getRandomValues(bytes);
    return Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  }
  let out = '';
  for (let i = 0; i < byteCount; i++) out += Math.floor(Math.random() * 256).toString(16).padStart(2, '0');
  return out;
}

function secondsToNs(seconds: number): bigint {
  return BigInt(Math.round(seconds * 1_000_000_000));
}

function floorDivBig(a: bigint, b: bigint): bigint {
  let q = a / b;
  if (a % b !== 0n && (a < 0n) !== (b < 0n)) q -= 1n;
  return q;
}

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

/** Public board summary (mirrors desktop _public_board; UID is metadata-only, not CSV). */
export function publicBoard(board: Record<string, unknown>): Record<string, unknown> {
  const b = board ?? {};
  const alias = b.alias ?? b.label ?? b.name ?? '';
  const out: Record<string, unknown> = {
    alias: sanitizeFreeText(alias, { limit: 120 }),
    board_id: sanitizeFreeText(b.board_id ?? b.model_label ?? '', { limit: 40 }),
    model: b.model ?? null,
    uid_hex: sanitizeFreeText(b.uid_hex ?? '', { limit: 40 }),
    source: sanitizeFreeText(b.source ?? '', { limit: 20 }),
    key: sanitizeFreeText(b.key ?? '', { limit: 80 }),
    app_version: b.app_version ?? null,
    hw_revision: b.hw_revision ?? null,
    revision: b.revision ?? null,
  };
  // V1.1 identity/protocol fields (optional; old archives omit them). / V1.1 身份/协议字段（可选，旧档案缺省）。
  for (const k of ['target', 'observed', 'identity_status', 'identity_consistent', 'identity_conflict', 'layout_id', 'dev_id', 'rev_id', 'flash_kib']) {
    if (k in b && b[k] !== undefined && b[k] !== null) out[k] = b[k];
  }
  for (const k of ['protocol_version', 'target_mcu', 'observed_mcu']) {
    if (k in b && b[k] !== undefined && b[k] !== null) out[k] = sanitizeFreeText(b[k], { limit: 80 });
  }
  if (isRecord(b.identity)) {
    const ident: Record<string, unknown> = {};
    for (const k of ['target', 'observed', 'status', 'flash_kib', 'dev_id', 'rev_id', 'layout_id', 'target_name', 'observed_name', 'consistent', 'conflict', 'problem']) {
      if (k in b.identity && b.identity[k] !== undefined) {
        ident[k] = typeof b.identity[k] === 'string' ? sanitizeFreeText(b.identity[k], { limit: 80 }) : b.identity[k];
      }
    }
    out.identity = ident;
    // Derive top-level consistency flags from the identity doc when the source manifest only has identity{...}.
    // 源 manifest 仅含 identity{...} 时，在 board 顶层补出身份一致性标志。
    if (!('identity_consistent' in out) && typeof ident.consistent === 'boolean') out.identity_consistent = ident.consistent;
    if (!('identity_conflict' in out) && typeof ident.conflict === 'boolean') out.identity_conflict = ident.conflict;
  }
  return out;
}

/** Public session summary (mirrors desktop _public_session; owner port only, no COM paths). */
export function publicSession(session: Record<string, unknown>): Record<string, unknown> {
  const s = session ?? {};
  const out: Record<string, unknown> = {};
  for (const k of ['sid', 'boot', 'mode', 'single', 'mhz_req', 'mhz_ack', 'direction', 'direction_code',
    'started_utc', 'profile_id', 'profile_rev', 'protocol_minor',
    // V1.1 acquisition profile metadata (separate from hardware mapping profile_id); absent in old records.
    // V1.1 采集档位元数据（与硬件映射 profile_id 分开）；旧记录缺省。
    'strategy', 'acquisition_profile_id', 'acquisition_profile_n', 'acquisition_profile_mode',
    'acquisition_profile_flags', 'acquisition_profile_span_us', 'acquisition_profile_integ_ns',
    'acquisition_profile_table_version', 'acquisition_profile_actual_mhz', 'polarity',
    'timestamp_meaning', 'target_mcu', 'observed_mcu', 'layout_id', 'identity_status']) {
    if (k in s) {
      const v = s[k];
      out[k] = typeof v === 'string' ? sanitizeFreeText(v, { limit: 80 }) : v;
    }
  }
  out.owner_port = sanitizeFreeText(s.owner_port ?? '', { limit: 40 });
  return out;
}

/** Parse ISO start/end timestamps and return experiment duration in seconds, or null. */
export function manifestDurationSeconds(manifest: Record<string, unknown>): number | null {
  const parse = (raw: unknown): number | null => {
    if (!raw) return null;
    const t = Date.parse(String(raw));
    return Number.isFinite(t) ? t : null;
  };
  const a = parse(manifest.created_utc);
  const b = parse(manifest.ended_utc);
  if (a !== null && b !== null && b >= a) return (b - a) / 1000;
  return null;
}

/** Lightweight source summary for plan/metadata (no local paths). */
export function publicSourceSummary(source: CsvSource, framesTotal: number | null, experimentDurationS: number | null): Record<string, unknown> {
  const info: Record<string, unknown> = {
    kind: source.kind,
    name: sanitizeFreeText(source.name, { limit: 160 }),
    sim: Boolean(source.sim),
    record_id: sanitizeFreeText(source.recordId, { limit: 80 }),
    geometry: { rows: source.rows, cols: source.cols },
    direction: source.direction,
    board: publicBoard(source.board),
    session: publicSession(source.session),
    calibration: calibrationSummary(source.calibration),
    status: source.status || 'unknown',
    incomplete: Boolean(source.incomplete),
    created_utc: source.createdUtc,
    ended_utc: source.endedUtc,
    started_utc: source.startedUtc,
    manifest_frames: source.manifestFrames,
    temperature_available: source.temperatureAvailable(),
    source_kind_label: source.sourceKindLabel,
    frames_total: framesTotal ?? source.manifestFrames,
    experiment_duration_s: experimentDurationS === null ? null : Math.round(experimentDurationS * 1e9) / 1e9,
  };
  if (source.kind === 'current_frame') {
    info.frozen = true;
    info.captured_utc = source.createdUtc;
  }
  // V1.1 anomaly counters and 0x89 profile status (optional; old manifests omit them).
  // V1.1 异常计数与 0x89 档位状态（可选；旧 manifest 缺省）。
  const manifest = isRecord(source.manifest) ? source.manifest : {};
  const anomalies = anomaliesFromDict(manifest.anomalies);
  if (anomalies) info.anomalies = anomaliesToDict(anomalies);
  const profileStatus = profileStatusFromDict(manifest.profile_status);
  if (profileStatus) info.profile_status = profileStatusToDict(profileStatus);
  return info;
}

/** Mirror desktop _RangeSelector: range + extraction + gap/uniformity stats + device unwrap. */
export class RangeSelector {
  readonly spec: RangeSpec;
  readonly baseNs: bigint;
  readonly content: Content;
  readonly frameIndex: number | null;
  readonly mode: RangeSpec['mode'];
  readonly windowStartNs: bigint | null;
  readonly extraction: ExtractionSpec;
  readonly extractDtNs: bigint | null;
  extractT0Ns: bigint | null;
  readonly startNs: bigint;
  readonly endNs: bigint | null;
  readonly endInclusive: boolean;
  readonly startFrame: number;
  readonly endFrame: number;
  private prevUs: number | null = null;
  private unwrapUs = 0;
  totalSeen = 0;
  rangeHits = 0;
  outputHits = 0;
  rangeFirst: CsvIndexEntry | null = null;
  rangeLast: CsvIndexEntry | null = null;
  outputFirst: CsvIndexEntry | null = null;
  outputLast: CsvIndexEntry | null = null;
  seqGaps = 0;
  missingFrames = 0;
  identicalTimestamps = 0;
  nonuniform = false;
  firstRelNs: bigint | null = null;
  lastRelNs: bigint | null = null;
  private prevRangeSeq: number | null = null;
  private prevRangeRel: bigint | null = null;
  private prevRangeDt: bigint | null = null;
  private lastBucket: bigint | null = null;
  private stopAfter: number | null = null;

  constructor(
    spec: RangeSpec,
    baseNs: bigint,
    options: {
      content?: Content;
      frameIndex?: number | null;
      windowStartNs?: bigint | null;
      extraction?: ExtractionSpec;
      extractT0Ns?: bigint | null;
    } = {},
  ) {
    this.spec = spec;
    this.baseNs = baseNs;
    this.content = options.content ?? 'full_array';
    this.frameIndex = options.frameIndex ?? null;
    this.mode = spec.mode;
    this.windowStartNs = options.windowStartNs ?? null;
    this.extraction = options.extraction ?? { mode: 'none', every_n: 1, dt_s: null };
    this.extractDtNs = this.extraction.mode === 'every_dt' && this.extraction.dt_s !== null
      ? secondsToNs(this.extraction.dt_s) : null;
    this.extractT0Ns = options.extractT0Ns ?? null;
    this.startNs = 0n;
    this.endNs = null;
    this.endInclusive = true;
    this.startFrame = 0;
    this.endFrame = 0;
    if (this.mode === 'time') {
      this.startNs = secondsToNs(spec.start_s ?? 0);
      this.endNs = spec.end_s === null ? null : secondsToNs(spec.end_s);
      this.endInclusive = spec.end_inclusive || this.endNs === null;
    } else if (this.mode === 'duration') {
      this.startNs = secondsToNs(spec.start_s ?? 0);
      this.endNs = this.startNs + secondsToNs(spec.duration_s ?? 0);
      this.endInclusive = spec.end_inclusive;
    } else if (this.mode === 'frames') {
      this.startFrame = spec.start_frame ?? 0;
      this.endFrame = spec.end_frame ?? 0;
    }
    if (this.content === 'frame') this.stopAfter = this.frameIndex;
  }

  private inRange(entry: CsvIndexEntry, relNs: bigint): boolean {
    if (this.content === 'frame') return entry.i === this.frameIndex;
    switch (this.mode) {
      case 'all': return true;
      case 'frames': return entry.i >= this.startFrame && entry.i <= this.endFrame;
      case 'last': return this.windowStartNs !== null && relNs >= this.windowStartNs;
      case 'time':
      case 'duration': {
        if (relNs < this.startNs) return false;
        if (this.endNs === null) return true;
        return this.endInclusive ? relNs <= this.endNs : relNs < this.endNs;
      }
      default: return true;
    }
  }

  /** Feed one index entry; returns {entry, relNs, unwrapUs} when selected, else null. */
  feed(entry: CsvIndexEntry): SelectedHit | null {
    this.totalSeen += 1;
    const us = entry.us >>> 0;
    if (this.prevUs === null) {
      this.prevUs = us;
      this.unwrapUs = 0;
    } else {
      let delta = (us - this.prevUs) >>> 0;
      if (delta >= 0x80000000) delta -= 0x100000000;
      this.unwrapUs += delta;
      this.prevUs = us;
    }
    const relNs = entry.recvMonoNs - this.baseNs;
    if (this.firstRelNs === null) this.firstRelNs = relNs;
    this.lastRelNs = relNs;
    if (!this.inRange(entry, relNs)) return null;
    if (this.rangeFirst === null) {
      this.rangeFirst = entry;
    } else {
      const deltaSeq = entry.seq - (this.prevRangeSeq ?? entry.seq);
      if (deltaSeq !== 1) {
        this.seqGaps += 1;
        if (deltaSeq > 1) this.missingFrames += deltaSeq - 1;
      }
      const relPrev = this.prevRangeRel ?? relNs;
      if (relNs === relPrev) this.identicalTimestamps += 1;
      const dt = relNs - relPrev;
      if (this.prevRangeDt === null) this.prevRangeDt = dt;
      else if (dt !== this.prevRangeDt) this.nonuniform = true;
      if (dt < 0n) this.nonuniform = true;
    }
    this.rangeHits += 1;
    this.rangeLast = entry;
    this.prevRangeSeq = entry.seq;
    this.prevRangeRel = relNs;
    let selected = true;
    const ext = this.extraction;
    if (this.content === 'frame' || ext.mode === 'none') {
      selected = true;
    } else if (ext.mode === 'every_n') {
      selected = (this.rangeHits - 1) % ext.every_n === 0;
    } else if (ext.mode === 'every_dt') {
      if (this.extractT0Ns === null) this.extractT0Ns = relNs;
      const dtNs = this.extractDtNs ?? 1n;
      const bucket = floorDivBig(relNs - this.extractT0Ns, dtNs);
      if (this.lastBucket === null || bucket > this.lastBucket) {
        selected = true;
        this.lastBucket = bucket;
      } else {
        selected = false;
      }
    }
    if (!selected) return null;
    this.outputHits += 1;
    this.outputFirst = this.outputFirst ?? entry;
    this.outputLast = entry;
    return { entry, relNs, unwrapUs: this.unwrapUs };
  }

  shouldStop(entry: CsvIndexEntry): boolean {
    if (this.content === 'frame' && this.stopAfter !== null) return entry.i >= this.stopAfter;
    if (this.content !== 'frame' && this.mode === 'frames') return entry.i >= this.endFrame;
    return false;
  }
}

export function prepassFrames(source: CsvSource): { count: number; baseNs: bigint | null; lastRelNs: bigint } {
  let count = 0;
  let base: bigint | null = null;
  let lastRel = 0n;
  for (const entry of source.iterEntries()) {
    if (base === null) base = entry.recvMonoNs;
    count += 1;
    lastRel = entry.recvMonoNs - base;
  }
  return { count, baseNs: base, lastRelNs: lastRel };
}

/** Replay the deterministic frame selection resolved by buildPlan (matches desktop _iter_selected). */
export function* iterateSelected(source: CsvSource, plan: ExportPlan): Generator<SelectedHit> {
  const ctx = plan.export_ctx;
  const sel = plan.selection;
  const selector = new RangeSelector(sel.range, ctx.base_ns, {
    content: sel.content,
    frameIndex: ctx.target_frame_index ?? null,
    windowStartNs: ctx.window_start_ns ?? null,
    extraction: sel.extraction,
    extractT0Ns: ctx.extract_t0_ns ?? null,
  });
  for (const entry of source.iterEntries()) {
    const hit = selector.feed(entry);
    if (hit !== null) yield hit;
    if (selector.shouldStop(entry)) break;
  }
}

function tempInRange(spec: RangeSpec, relNs: bigint, windowStartNs: bigint | null): boolean {
  if (spec.mode === 'all') return true;
  if (spec.mode === 'last') return windowStartNs !== null && relNs >= windowStartNs;
  const startNs = secondsToNs(spec.start_s ?? 0);
  if (relNs < startNs) return false;
  if (spec.mode === 'duration') {
    const endNs = startNs + secondsToNs(spec.duration_s ?? 0);
    return spec.end_inclusive ? relNs <= endNs : relNs < endNs;
  }
  if (spec.end_s === null) return true;
  const endNs = secondsToNs(spec.end_s);
  return spec.end_inclusive ? relNs <= endNs : relNs < endNs;
}

/** Replay temperature event range selection (time-based ranges only). */
export function* iterateSelectedEvents(source: CsvSource, plan: ExportPlan): Generator<SelectedEventHit> {
  const ctx = plan.export_ctx;
  const spec = plan.selection.range;
  const baseNs = ctx.base_ns;
  const windowStartNs = ctx.window_start_ns ?? null;
  let idx = -1;
  for (const event of source.iterTemps()) {
    idx += 1;
    const relNs = event.recvMonoNs - baseNs;
    if (tempInRange(spec, relNs, windowStartNs)) yield { event, relNs, eventIndex: idx };
  }
}

export function validateRangeGeometry(rows: number, cols: number, sel: Selection): void {
  if (sel.rows !== null) {
    if (sel.rows.length !== 2) throw new CsvExportError('invalid_range', 'rows must be [start, end]');
    const [r0, r1] = sel.rows;
    if (!(r0 >= 0 && r0 <= r1 && r1 < rows)) {
      throw new CsvExportError('point_out_of_range', 'row range ' + r0 + '..' + r1 + ' outside 0..' + (rows - 1));
    }
  }
  if (sel.cols !== null) {
    if (sel.cols.length !== 2) throw new CsvExportError('invalid_range', 'cols must be [start, end]');
    const [c0, c1] = sel.cols;
    if (!(c0 >= 0 && c0 <= c1 && c1 < cols)) {
      throw new CsvExportError('point_out_of_range', 'col range ' + c0 + '..' + c1 + ' outside 0..' + (cols - 1));
    }
  }
}

interface BuiltTables {
  tables: PlannedTable[];
  matrixRows: [number, number] | null;
  matrixCols: [number, number] | null;
  perFrameRows: number[];
  splitInfo: Record<string, unknown> | null;
}

/** Build column groups/tables: wide column splitting, long, matrix (split by columns), events. */
export function buildTables(sel: Selection, rows: number, cols: number, points: Array<[number, number]>, frameKeys: string[]): BuiltTables {
  const W = coordWidth(rows, cols);
  const measures = sel.measures;
  const tables: PlannedTable[] = [];
  let matrixRows: [number, number] | null = null;
  let matrixCols: [number, number] | null = null;
  const perFrameRows: number[] = [];
  let splitInfo: Record<string, unknown> | null = null;
  const maxCols = sel.max_columns_per_table;
  const splitEnabled = sel.split_columns;
  if (sel.layout === 'wide') {
    const perPointCols: string[][] = [];
    for (const [r, c] of points) {
      const label = 'R' + String(r + 1).padStart(W, '0') + 'C' + String(c + 1).padStart(W, '0');
      perPointCols.push(measures.map((m) => label + '_' + (WIDE_SUFFIX[m] ?? m)));
    }
    const totalCols = frameKeys.length + points.length * measures.length;
    let chunks: Array<Array<[number, number]>>;
    if (splitEnabled && totalCols > maxCols) {
      const perTable = Math.floor((maxCols - frameKeys.length) / Math.max(1, measures.length));
      if (perTable < 1) {
        throw new CsvExportError('cannot_split_columns', 'max_columns_per_table is too small for the fixed frame keys plus one point');
      }
      chunks = [];
      for (let i = 0; i < points.length; i += perTable) chunks.push(points.slice(i, i + perTable));
      splitInfo = { split: true, split_by: 'point', tables: chunks.length, points_per_table: perTable, max_columns_per_table: maxCols };
    } else {
      chunks = [points];
    }
    let startPi = 0;
    for (let ti = 0; ti < chunks.length; ti++) {
      const chunk = chunks[ti] ?? [];
      const columns: string[] = [...frameKeys];
      for (let pi = startPi; pi < startPi + chunk.length; pi++) {
        columns.push(...(perPointCols[pi] ?? []));
      }
      startPi += chunk.length;
      tables.push({
        table: ti + 1, kind: 'points', points: chunk.map(([r, c]) => [r, c] as [number, number]),
        column_count: columns.length, columns,
        first_column: columns[frameKeys.length] ?? '', last_column: columns[columns.length - 1] ?? '',
        frame_keys: [...frameKeys],
      });
      perFrameRows.push(1);
    }
  } else if (sel.layout === 'long') {
    const columns = [...frameKeys, 'row1', 'col1', ...measures.map((m) => LONG_COLUMN[m] ?? m)];
    tables.push({
      table: 1, kind: 'all_points', points: points.map(([r, c]) => [r, c] as [number, number]),
      column_count: columns.length, columns,
      first_column: columns[frameKeys.length] ?? '', last_column: columns[columns.length - 1] ?? '',
      frame_keys: [...frameKeys],
    });
    perFrameRows.push(points.length);
  } else if (sel.layout === 'matrix') {
    if (sel.content === 'range') {
      matrixRows = sel.rows ? [sel.rows[0], sel.rows[1]] : [0, rows - 1];
      matrixCols = sel.cols ? [sel.cols[0], sel.cols[1]] : [0, cols - 1];
    } else {
      matrixRows = [0, rows - 1];
      matrixCols = [0, cols - 1];
    }
    const [c0, c1] = matrixCols;
    const selectedCols: number[] = [];
    for (let c = c0; c <= c1; c++) selectedCols.push(c);
    const totalCols = frameKeys.length + 1 + selectedCols.length * measures.length;
    let colChunks: number[][];
    if (splitEnabled && totalCols > maxCols) {
      const perTable = Math.floor((maxCols - frameKeys.length - 1) / Math.max(1, measures.length));
      if (perTable < 1) {
        throw new CsvExportError('cannot_split_columns', 'max_columns_per_table is too small for the fixed frame keys plus one column');
      }
      colChunks = [];
      for (let i = 0; i < selectedCols.length; i += perTable) colChunks.push(selectedCols.slice(i, i + perTable));
      splitInfo = { split: true, split_by: 'column', tables: colChunks.length, cols_per_table: perTable, max_columns_per_table: maxCols };
    } else {
      colChunks = [selectedCols];
    }
    const nRows = matrixRows[1] - matrixRows[0] + 1;
    for (let ti = 0; ti < colChunks.length; ti++) {
      const cchunk = colChunks[ti] ?? [];
      const columns: string[] = [...frameKeys, 'row1'];
      for (const c of cchunk) {
        for (const m of measures) columns.push('C' + String(c + 1).padStart(W, '0') + '_' + (WIDE_SUFFIX[m] ?? m));
      }
      const firstCol = cchunk.length > 0 ? 'C' + String((cchunk[0] ?? 0) + 1).padStart(W, '0') + '_' + (WIDE_SUFFIX[measures[0] ?? 'ohm'] ?? 'ohm') : '';
      tables.push({
        table: ti + 1, kind: 'cols', cols: [...cchunk], rows: [matrixRows[0], matrixRows[1]],
        column_count: columns.length, columns, first_column: firstCol,
        last_column: columns[columns.length - 1] ?? '', frame_keys: [...frameKeys],
      });
      perFrameRows.push(nRows);
    }
  } else {
    throw new CsvExportError('invalid_layout', 'unsupported layout ' + JSON.stringify(sel.layout));
  }
  return { tables, matrixRows, matrixCols, perFrameRows, splitInfo };
}

/** Excel worksheet limits (1,048,576 rows incl. header / 16,384 columns) warning info. */
export function buildExcelInfo(sel: Selection, tables: PlannedTable[], perFrameRows: number[], unitsKind: 'frames' | 'entries', dataRows: number, maxEventEntries = 0): ExcelInfo {
  const limits = chunkPolicyLimits(sel.chunks);
  const maxCols = Math.max(0, ...tables.map((t) => t.column_count));
  const colWarning = maxCols > EXCEL_MAX_COLUMNS;
  let rowWarning = false;
  const maxRowsPerUnit = perFrameRows.length ? Math.max(...perFrameRows) : 0;
  if (limits.mode === 'single') {
    rowWarning = dataRows + 1 > EXCEL_MAX_ROWS;
  } else if (limits.mode === 'custom') {
    if (limits.frames !== null) {
      const bound = unitsKind === 'entries'
        ? limits.frames * Math.max(1, maxEventEntries) + 1
        : limits.frames * maxRowsPerUnit + 1;
      rowWarning = bound > EXCEL_MAX_ROWS;
    } else {
      rowWarning = dataRows + 1 > EXCEL_MAX_ROWS;
    }
  } else {
    rowWarning = unitsKind === 'entries'
      ? DEFAULT_MAX_CHUNK_ROWS + Math.max(1, maxEventEntries) + 1 > EXCEL_MAX_ROWS
      : DEFAULT_MAX_CHUNK_ROWS + maxRowsPerUnit + 1 > EXCEL_MAX_ROWS;
  }
  return {
    row_limit: EXCEL_MAX_ROWS, column_limit: EXCEL_MAX_COLUMNS,
    row_warning: rowWarning, column_warning: colWarning,
    any_warning: rowWarning || colWarning,
    max_table_columns: maxCols, table_count: tables.length, chunk_mode: limits.mode,
    note: 'Excel limits apply to one worksheet (header counts as a row). A single CSV for Python/MATLAB may exceed them after explicit confirmation; wide tables over 16,384 columns are split by point/column by default so every table keeps the same frame keys.',
  };
}

function rowFormula(sel: Selection, outputUnits: number, rangeHitFrames: number, pointsCount: number, perFrameRows: number[], dataRows: number, unitsKind: 'frames' | 'entries'): Record<string, unknown> {
  if (unitsKind === 'entries') {
    return {
      kind: 'temperature_events', formula: 'data_rows = temperature entries in range',
      data_rows: dataRows, events: outputUnits,
      note: 'temperature is an independent event stream; it is never repeated per pixel',
    };
  }
  const nTables = perFrameRows.length;
  let base: Record<string, unknown>;
  if (sel.layout === 'wide') {
    const formula = nTables > 1
      ? 'wide tables (column split): data_rows = frames x tables; each table has one row per frame and the same frame keys'
      : 'wide (default): data_rows = frames (one row per frame)';
    base = { kind: 'wide', formula, frames: outputUnits, tables: nTables, rows_per_frame: 1, data_rows: dataRows, points: pointsCount };
  } else if (sel.layout === 'long') {
    base = { kind: 'long', formula: 'long: data_rows = frames x exported points', frames: outputUnits, points: pointsCount, rows_per_frame: pointsCount, data_rows: dataRows };
  } else {
    base = { kind: 'matrix', formula: 'matrix/grid: data_rows = frames x selected rows x tables', frames: outputUnits, rows_per_frame: perFrameRows[0] ?? 0, tables: nTables, data_rows: dataRows };
  }
  base.range_hit_frames = rangeHitFrames;
  return base;
}

/**
 * Build the deterministic export plan (mirrors desktop build_plan). Scans the index in bounded
 * streaming order; reads no frame data. Raises stable codes for empty/out-of-range selections.
 */
export function buildPlan(source: CsvSource, selectionInput?: SelectionInput | Selection | null, options: { now?: number | Date } = {}): ExportPlan {
  const sel = normalizeSelection(selectionInput);
  const rawRows = Math.trunc(source.rows);
  const rawCols = Math.trunc(source.cols);
  if (!(rawRows > 0 && rawCols > 0)) throw new CsvExportError('unsupported_record', 'source geometry is invalid');
  if (sel.content === 'temperature') return buildTemperaturePlan(source, sel, options);
  const mapping = resolveExportMapping(source, sel.coordinate_space, sel.mapping);
  const rows = mapping.output_rows;
  const cols = mapping.output_cols;
  validateRangeGeometry(rows, cols, sel);
  const points: Array<[number, number]> = [];
  if (sel.content === 'points') {
    if (!sel.points || sel.points.length === 0) throw new CsvExportError('empty_selection', 'no points selected');
    const seen = new Set<string>();
    for (const item of sel.points) {
      if (!Array.isArray(item) || item.length < 2) throw new CsvExportError('invalid_point', 'invalid point ' + JSON.stringify(item));
      const r = Number(item[0]);
      const c = Number(item[1]);
      if (!Number.isInteger(r) || !Number.isInteger(c)) throw new CsvExportError('invalid_point', 'invalid point ' + JSON.stringify(item));
      if (!(r >= 0 && r < rows && c >= 0 && c < cols)) {
        throw new CsvExportError('point_out_of_range', 'point (' + r + ', ' + c + ') is outside ' + rows + 'x' + cols);
      }
      const key = r + ',' + c;
      if (!seen.has(key)) {
        seen.add(key);
        points.push([r, c]);
      }
    }
  } else if (sel.content === 'range') {
    const r0 = sel.rows ? sel.rows[0] : 0;
    const r1 = sel.rows ? sel.rows[1] : rows - 1;
    const c0 = sel.cols ? sel.cols[0] : 0;
    const c1 = sel.cols ? sel.cols[1] : cols - 1;
    for (let r = r0; r <= r1; r++) for (let c = c0; c <= c1; c++) points.push([r, c]);
  } else {
    for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) points.push([r, c]);
  }
  const frameKeys: string[] = [...FRAME_KEYS, ...(sel.include_unwrapped ? [UNWRAPPED_KEY] : [])];
  const entriesIter = source.iterEntries()[Symbol.iterator]();
  const firstRes = entriesIter.next();
  if (firstRes.done) throw new CsvExportError('empty_source', 'source contains no frames');
  const first = firstRes.value;
  const baseNs = first.recvMonoNs;
  const warnings: ExportWarning[] = [...mapping.warnings];
  let outputFrames: number;
  let rangeHitFrames: number;
  let unitsKind: 'frames' | 'entries' = 'frames';
  let rangeResolved: Record<string, unknown>;
  let exportCtx: ExportPlan['export_ctx'];
  const sampled = sel.extraction.mode !== 'none';
  if (sel.content === 'frame') {
    if (sel.range.mode !== 'all') throw new CsvExportError('invalid_range', 'single-frame export uses frame_index; range must be all');
    let targetFrame: number;
    if (sel.frame_index === null) targetFrame = source.kind === 'current_frame' ? first.i : 0;
    else targetFrame = sel.frame_index;
    if (source.kind === 'current_frame' && targetFrame !== first.i) {
      throw new CsvExportError('frame_out_of_range', 'frozen current frame is frame_index ' + first.i + ', not ' + targetFrame);
    }
    if (!(targetFrame >= 0)) throw new CsvExportError('frame_out_of_range', 'frame_index must be >= 0');
    if (sel.extraction.mode !== 'none') throw new CsvExportError('invalid_extraction', 'extraction does not apply to a single-frame export');
    const selector = new RangeSelector({ ...sel.range, mode: 'all' }, baseNs, { content: 'frame', frameIndex: targetFrame });
    let found: SelectedHit | null = null;
    let seenCount = 0;
    let entry: CsvIndexEntry | undefined = first;
    while (entry !== undefined) {
      seenCount += 1;
      const hit = selector.feed(entry);
      if (hit !== null) { found = hit; break; }
      if (entry.i > targetFrame) break;
      const nxt = entriesIter.next();
      entry = nxt.done ? undefined : nxt.value;
    }
    if (found === null) {
      throw new CsvExportError('frame_out_of_range', 'frame_index ' + targetFrame + ' does not exist (frames seen: ' + seenCount + ')', { frame_index: targetFrame, frames_seen: seenCount });
    }
    const hit = found;
    const manifestFrames = Number((source.manifest.counts as Record<string, unknown> | undefined)?.frames ?? 0) || 0;
    const framesTotal = manifestFrames > 0 ? manifestFrames : seenCount;
    const expDur = manifestDurationSeconds(source.manifest);
    rangeResolved = {
      mode: 'frame', requested: { mode: 'frame', frame_index: targetFrame },
      first_frame_index: hit.entry.i, last_frame_index: hit.entry.i,
      first_seq: hit.entry.seq, last_seq: hit.entry.seq,
      first_host_rel_s: Number(hit.relNs) / 1e9, last_host_rel_s: Number(hit.relNs) / 1e9,
      first_host_utc: formatIsoUtcNs(hit.entry.recvUnixNs), last_host_utc: formatIsoUtcNs(hit.entry.recvUnixNs),
      covered_duration_s: 0, experiment_duration_s: expDur,
      frames_total: framesTotal, frames_total_source: manifestFrames > 0 ? 'manifest' : 'stream',
      range_hit_frames: 1, output_frames: 1,
      seq_gaps: 0, missing_frames_est: 0, identical_timestamps: 0,
      nonuniform_timestamps: false, target_frame_index: targetFrame,
    };
    exportCtx = { base_ns: baseNs, target_frame_index: targetFrame, unwrap_first_us: hit.unwrapUs };
    outputFrames = 1;
    rangeHitFrames = 1;
    if (source.incomplete) warnings.push({ code: 'incomplete_source', detail: 'source is marked incomplete/interrupted; only verified index frames are exported' });
  } else {
    const spec = sel.range;
    let windowStartNs: bigint | null = null;
    if (spec.mode === 'last') {
      const pre = prepassFrames(source);
      if (pre.count === 0) throw new CsvExportError('empty_source', 'source contains no frames');
      windowStartNs = pre.lastRelNs - secondsToNs(spec.seconds ?? 0);
    }
    const selector = new RangeSelector(spec, baseNs, { content: sel.content, windowStartNs, extraction: sel.extraction });
    let entry: CsvIndexEntry | undefined = first;
    while (entry !== undefined) {
      selector.feed(entry);
      const nxt = entriesIter.next();
      entry = nxt.done ? undefined : nxt.value;
    }
    const framesTotal = selector.totalSeen;
    if (framesTotal === 0) throw new CsvExportError('empty_source', 'source contains no frames');
    if (sel.range.mode === 'frames') {
      const startF = sel.range.start_frame ?? 0;
      const endF = sel.range.end_frame ?? 0;
      if (startF >= framesTotal) {
        throw new CsvExportError('frame_out_of_range', 'start_frame ' + startF + ' is beyond the last frame ' + (framesTotal - 1), { frames_total: framesTotal, start_frame: startF });
      }
      if (endF > framesTotal - 1) {
        warnings.push({ code: 'frame_range_clamped', detail: 'end_frame ' + endF + ' clamped to ' + (framesTotal - 1), requested_end: endF, clamped_end: framesTotal - 1 });
      }
    }
    if (selector.rangeHits === 0 || selector.outputHits === 0) {
      throw new CsvExportError('empty_selection',
        selector.rangeHits === 0 ? 'the selected range contains no frames' : 'extraction selected no frames',
        { mode: sel.range.mode, range_hit_frames: selector.rangeHits, output_frames: selector.outputHits, frames_total: framesTotal });
    }
    const firstOut = selector.outputFirst as CsvIndexEntry;
    const lastOut = selector.outputLast as CsvIndexEntry;
    const firstOutRel = firstOut.recvMonoNs - baseNs;
    const lastOutRel = lastOut.recvMonoNs - baseNs;
    const expDur = selector.lastRelNs === null ? null : Number(selector.lastRelNs) / 1e9;
    rangeResolved = {
      mode: spec.mode, requested: rangeToDict(spec),
      first_frame_index: firstOut.i, last_frame_index: lastOut.i,
      first_seq: firstOut.seq, last_seq: lastOut.seq,
      first_host_rel_s: Number(firstOutRel) / 1e9, last_host_rel_s: Number(lastOutRel) / 1e9,
      first_host_utc: formatIsoUtcNs(firstOut.recvUnixNs), last_host_utc: formatIsoUtcNs(lastOut.recvUnixNs),
      covered_duration_s: Number(lastOutRel - firstOutRel) / 1e9,
      experiment_duration_s: expDur,
      frames_total: framesTotal, frames_total_source: 'stream',
      range_hit_frames: selector.rangeHits, output_frames: selector.outputHits,
      range_first_frame_index: selector.rangeFirst?.i ?? null,
      range_last_frame_index: selector.rangeLast?.i ?? null,
      seq_gaps: selector.seqGaps, missing_frames_est: selector.missingFrames,
      identical_timestamps: selector.identicalTimestamps,
      nonuniform_timestamps: selector.nonuniform,
    };
    if (spec.mode === 'frames') {
      rangeResolved.resolved_start_frame = spec.start_frame ?? 0;
      rangeResolved.resolved_end_frame = Math.min(spec.end_frame ?? 0, framesTotal - 1);
    }
    exportCtx = { base_ns: baseNs, window_start_ns: windowStartNs, extract_t0_ns: selector.extractT0Ns };
    outputFrames = selector.outputHits;
    rangeHitFrames = selector.rangeHits;
    if (selector.seqGaps > 0) {
      warnings.push({ code: 'seq_gaps', detail: selector.seqGaps + ' seq gap(s), estimated missing frames ' + selector.missingFrames + '; gaps are never filled', seq_gaps: selector.seqGaps, missing_frames_est: selector.missingFrames });
    }
    if (selector.identicalTimestamps > 0) {
      warnings.push({ code: 'identical_timestamps', detail: selector.identicalTimestamps + ' frame(s) share the previous frame receive timestamp; kept in original order, never sorted by device counter', count: selector.identicalTimestamps });
    }
    if (selector.nonuniform) {
      warnings.push({ code: 'nonuniform_timestamps', detail: 'receive timestamps are non-uniform; ranges are evaluated on actual receive timestamps, never duration x configured rate' });
    }
    if (source.incomplete) warnings.push({ code: 'incomplete_source', detail: 'source is marked incomplete/interrupted; only verified index frames are exported' });
  }
  if (sampled) {
    warnings.push({ code: 'sampled_not_averaged', detail: 'extraction mode ' + sel.extraction.mode + ': sampled, not averaged; intervals created by extraction are not dropped frames' });
  }
  const built = buildTables(sel, rows, cols, points, frameKeys);
  if (built.splitInfo && built.splitInfo.split) {
    warnings.push({
      code: 'wide_columns_split',
      detail: built.tables.length + ' tables split by ' + String(built.splitInfo.split_by) + ' to stay within ' + sel.max_columns_per_table + ' columns; all tables keep the same frame keys',
      tables: built.tables.length, split_by: built.splitInfo.split_by,
    });
  }
  const dataRows = outputFrames * built.perFrameRows.reduce((a, b) => a + b, 0);
  const excel = buildExcelInfo(sel, built.tables, built.perFrameRows, unitsKind, dataRows);
  if (excel.row_warning) warnings.push({ code: 'excel_row_limit', detail: "a single CSV sheet would exceed Excel's row limit; confirm before exporting for Excel or switch to auto/row-bounded chunking", limit: EXCEL_MAX_ROWS });
  if (excel.column_warning) warnings.push({ code: 'excel_column_limit', detail: 'a table exceeds Excel column limit; enable column splitting or reduce points/measures', limit: EXCEL_MAX_COLUMNS });
  const rowFormulaInfo = rowFormula(sel, outputFrames, rangeHitFrames, points.length, built.perFrameRows, dataRows, unitsKind);
  const columnCount = Math.max(0, ...built.tables.map((t) => t.column_count));
  const columnCountTotal = built.tables.reduce((a, t) => a + t.column_count, 0);
  return {
    schema: CSV_EXPORT_SCHEMA,
    plan_id: randomHex(8),
    created_utc: nowIsoSeconds(options.now),
    source: publicSourceSummary(source, rangeResolved.frames_total as number | null, rangeResolved.experiment_duration_s as number | null),
    selection: sel,
    content: sel.content,
    layout: sel.layout,
    measures: [...sel.measures],
    include_unwrapped: sel.include_unwrapped,
    rows, cols, raw_rows: rawRows, raw_cols: rawCols,
    output_rows: rows, output_cols: cols,
    coordinate_space: mapping.coordinate_space,
    mapping_applied: mapping.applied,
    mapping,
    frame_keys: frameKeys,
    tables: built.tables,
    points,
    matrix_rows: built.matrixRows,
    matrix_cols: built.matrixCols,
    output_frames: outputFrames,
    range_hit_frames: rangeHitFrames,
    data_rows: dataRows,
    column_count: columnCount,
    column_count_total: columnCountTotal,
    table_count: built.tables.length,
    units_kind: unitsKind,
    row_formula: rowFormulaInfo,
    extraction: extractionToDict(sel.extraction),
    range_resolved: rangeResolved,
    excel,
    warnings,
    sampled,
    export_ctx: exportCtx,
  };
}

function buildTemperaturePlan(source: CsvSource, sel: Selection, options: { now?: number | Date }): ExportPlan {
  if (sel.range.mode === 'frames') throw new CsvExportError('invalid_range', 'temperature events support all/time/last/duration ranges, not frame ranges');
  if (sel.extraction.mode !== 'none') throw new CsvExportError('invalid_extraction', 'extraction does not apply to the temperature event stream');
  const mapping = resolveExportMapping(source, 'board', sel.mapping);
  let first: CsvIndexEntry | null = null;
  for (const entry of source.iterEntries()) { first = entry; break; }
  if (first === null) throw new CsvExportError('empty_source', 'source contains no frames');
  const baseNs = first.recvMonoNs;
  const pre = prepassFrames(source);
  const framesTotal = pre.count;
  const lastFrameRel = pre.lastRelNs;
  let windowStartNs: bigint | null = null;
  if (sel.range.mode === 'last') windowStartNs = lastFrameRel - secondsToNs(sel.range.seconds ?? 0);
  let totalEntriesAll = 0;
  let totalEventsAll = 0;
  let hitEntries = 0;
  let hitEvents = 0;
  let maxEventEntries = 0;
  let firstRel: bigint | null = null;
  let lastRel: bigint | null = null;
  let firstUtc: string | null = null;
  let lastUtc: string | null = null;
  for (const ev of source.iterTemps()) {
    totalEventsAll += 1;
    const entries = Array.isArray(ev.entries) ? ev.entries : [];
    const nEntries = entries.length;
    totalEntriesAll += nEntries;
    const relNs = ev.recvMonoNs - baseNs;
    if (!tempInRange(sel.range, relNs, windowStartNs)) continue;
    hitEvents += 1;
    hitEntries += nEntries;
    maxEventEntries = Math.max(maxEventEntries, nEntries);
    if (firstRel === null) {
      firstRel = relNs;
      firstUtc = formatIsoUtcNs(ev.recvUnixNs);
    }
    lastRel = relNs;
    lastUtc = formatIsoUtcNs(ev.recvUnixNs);
  }
  if (totalEventsAll === 0 || totalEntriesAll === 0) {
    throw new CsvExportError('no_temperature_data', 'the source contains no temperature events/entries; temperature export is unavailable', { events: totalEventsAll, entries: totalEntriesAll });
  }
  if (hitEntries === 0) {
    throw new CsvExportError('empty_selection', 'no temperature entries fall inside the selected range', { range: rangeToDict(sel.range), total_entries: totalEntriesAll });
  }
  const outputUnits = hitEvents;
  const dataRows = hitEntries;
  const tables: PlannedTable[] = [{
    table: 1, kind: 'events', column_count: TEMP_COLUMNS.length, columns: [...TEMP_COLUMNS],
    first_column: TEMP_COLUMNS[0] ?? '', last_column: TEMP_COLUMNS[TEMP_COLUMNS.length - 1] ?? '', frame_keys: [],
  }];
  const perFrameRows = [1];
  const excel = buildExcelInfo(sel, tables, perFrameRows, 'entries', dataRows, maxEventEntries);
  const warnings: ExportWarning[] = [
    { code: 'temperature_event_stream', detail: 'temperature is exported as an independent event stream (source/status/time/age), never repeated per pixel; host_rel_s is relative to the original first frame' },
  ];
  if (excel.row_warning) warnings.push({ code: 'excel_row_limit', detail: "a single CSV sheet would exceed Excel row limit including header", limit: EXCEL_MAX_ROWS });
  if (source.incomplete) warnings.push({ code: 'incomplete_source', detail: 'source is marked incomplete/interrupted; only verified index frames are exported' });
  const covered = firstRel !== null && lastRel !== null ? Number(lastRel - firstRel) / 1e9 : 0;
  const rangeResolved: Record<string, unknown> = {
    mode: sel.range.mode, requested: rangeToDict(sel.range),
    first_frame_index: null, last_frame_index: null, first_seq: null, last_seq: null,
    first_host_rel_s: firstRel === null ? null : Number(firstRel) / 1e9,
    last_host_rel_s: lastRel === null ? null : Number(lastRel) / 1e9,
    first_host_utc: firstUtc, last_host_utc: lastUtc,
    covered_duration_s: covered,
    experiment_duration_s: Number(lastFrameRel) / 1e9,
    frames_total: framesTotal, frames_total_source: 'stream',
    range_hit_frames: hitEvents, output_frames: hitEvents,
    hit_entries: hitEntries, hit_events: hitEvents,
    seq_gaps: 0, missing_frames_est: 0, identical_timestamps: 0, nonuniform_timestamps: false,
  };
  const extractionDict = {
    mode: 'none', every_n: 1, dt_s: null, sampled: false,
    label: 'temperature event stream (no frame extraction)',
    note: 'extraction does not apply to independent temperature events',
  };
  const rowFormulaInfo = rowFormula(sel, outputUnits, hitEvents, 0, [1], dataRows, 'entries');
  return {
    schema: CSV_EXPORT_SCHEMA,
    plan_id: randomHex(8),
    created_utc: nowIsoSeconds(options.now),
    source: publicSourceSummary(source, framesTotal, Number(lastFrameRel) / 1e9),
    selection: sel,
    content: 'temperature',
    layout: 'events',
    measures: [...sel.measures],
    include_unwrapped: false,
    rows: source.rows, cols: source.cols, raw_rows: source.rows, raw_cols: source.cols,
    output_rows: source.rows, output_cols: source.cols,
    coordinate_space: 'temperature_event_stream',
    mapping_applied: false,
    mapping,
    frame_keys: [],
    tables,
    points: [],
    matrix_rows: null, matrix_cols: null,
    output_frames: outputUnits,
    range_hit_frames: hitEvents,
    data_rows: dataRows,
    column_count: TEMP_COLUMNS.length,
    column_count_total: TEMP_COLUMNS.length,
    table_count: 1,
    units_kind: 'entries',
    row_formula: rowFormulaInfo,
    extraction: extractionDict,
    range_resolved: rangeResolved,
    excel,
    warnings,
    sampled: false,
    export_ctx: { base_ns: baseNs, window_start_ns: windowStartNs },
  };
}

/** Sample positions for estimates: first/mid/last + evenly spaced (desktop _sample_positions). */
export function samplePositions(total: number, samples = 5): number[] {
  const t = Math.trunc(total);
  if (t <= 0) return [];
  if (t === 1) return [0];
  const k = Math.max(2, Math.min(Math.trunc(samples || 5), t));
  const set = new Set<number>();
  for (let i = 0; i < k; i++) set.add(Math.floor((i * (t - 1)) / (k - 1)));
  return Array.from(set).sort((a, b) => a - b);
}

// Re-export helpers used by metadata/estimation without creating import cycles.
export { SPACE_MARGIN_RATIO, chunkPolicyLimits, selectionToDict, rangeToDict, extractionToDict };
export type { ChunkLimits, SelectionInput };
