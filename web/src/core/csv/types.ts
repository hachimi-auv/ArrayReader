// Shared CSV export option types + desktop-compatible normalisation.
// 导出选项（内容/布局/范围/抽取/字段/分卷/坐标空间）与桌面 Selection 对齐；输入同时接受 camelCase 与 snake_case。

import { CsvExportError } from './errors';
import { MEASURE_ORDER } from './format';
import type { Measure, QualityCode } from './format-types';

export const CSV_EXPORT_SCHEMA = 'arrayreader.csv_export/1';
export const RECORDING_SCHEMA = 'arrayreader.recording/1';
export const DEFAULT_MAX_CHUNK_BYTES = 256 * 1024 * 1024;
export const DEFAULT_MAX_CHUNK_ROWS = 1_000_000;
/** Smaller per-volume byte ceiling recommended for plain browser-download mode. */
export const DOWNLOAD_MAX_CHUNK_BYTES = 32 * 1024 * 1024;
export const EXCEL_MAX_ROWS = 1_048_576;
export const EXCEL_MAX_COLUMNS = 16_384;
export const SPACE_MARGIN_RATIO = 0.10;
export const CONTENTS = ['full_array', 'points', 'range', 'frame', 'temperature'] as const;
export const LAYOUTS = ['wide', 'long', 'matrix'] as const;
export const RANGE_MODES = ['all', 'time', 'frames', 'last', 'duration'] as const;
export const EXTRACT_MODES = ['none', 'every_n', 'every_dt'] as const;
export const COORDINATE_SPACES = ['sensor', 'board'] as const;

export type Content = (typeof CONTENTS)[number];
export type Layout = (typeof LAYOUTS)[number] | 'events';
export type RangeMode = (typeof RANGE_MODES)[number];
export type ExtractionMode = (typeof EXTRACT_MODES)[number];
export type CoordinateSpace = (typeof COORDINATE_SPACES)[number];

export interface ChunkPolicy {
  mode: 'auto' | 'single' | 'custom';
  max_bytes: number;
  max_data_rows: number;
  custom_bytes: number | null;
  custom_frames: number | null;
  custom_seconds: number | null;
}

export interface ChunkPolicyInput {
  mode?: string;
  maxBytes?: number | null;
  max_bytes?: number | null;
  maxDataRows?: number | null;
  max_data_rows?: number | null;
  customBytes?: number | null;
  custom_bytes?: number | null;
  customFrames?: number | null;
  custom_frames?: number | null;
  customSeconds?: number | null;
  custom_seconds?: number | null;
}

export interface ChunkLimits {
  mode: 'auto' | 'single' | 'custom';
  bytes: number | null;
  data_rows: number | null;
  frames: number | null;
  seconds: number | null;
}

export interface RangeSpec {
  mode: RangeMode;
  start_s: number | null;
  end_s: number | null;
  end_inclusive: boolean;
  start_frame: number | null;
  end_frame: number | null;
  seconds: number | null;
  duration_s: number | null;
}

export interface RangeSpecInput {
  mode?: string;
  start_s?: number | null;
  end_s?: number | null;
  startS?: number | null;
  endS?: number | null;
  end_inclusive?: boolean;
  endInclusive?: boolean;
  start_frame?: number | null;
  end_frame?: number | null;
  startFrame?: number | null;
  endFrame?: number | null;
  seconds?: number | null;
  duration_s?: number | null;
  durationS?: number | null;
}

export interface ExtractionSpec {
  mode: ExtractionMode;
  every_n: number;
  dt_s: number | null;
}

export interface ExtractionSpecInput {
  mode?: string;
  every_n?: number | null;
  everyN?: number | null;
  dt_s?: number | null;
  dtS?: number | null;
}

export interface Selection {
  content: Content;
  layout: Layout;
  points: Array<[number, number]> | null;
  rows: [number, number] | null;
  cols: [number, number] | null;
  frame_index: number | null;
  range: RangeSpec;
  extraction: ExtractionSpec;
  measures: Measure[];
  include_unwrapped: boolean;
  chunks: ChunkPolicy;
  metadata: boolean;
  excel_ack: boolean;
  split_columns: boolean;
  max_columns_per_table: number;
  coordinate_space: CoordinateSpace;
  mapping: Record<string, unknown> | null;
}

export interface SelectionInput {
  content?: string;
  layout?: string;
  points?: Array<[number, number]> | Array<number[]> | null;
  rows?: [number, number] | number[] | null;
  cols?: [number, number] | number[] | null;
  frame_index?: number | null;
  frameIndex?: number | null;
  range?: RangeSpecInput | RangeSpec | null;
  extraction?: ExtractionSpecInput | ExtractionSpec | null;
  measures?: string[] | string | null;
  include_unwrapped?: boolean;
  includeUnwrapped?: boolean;
  chunks?: ChunkPolicyInput | ChunkPolicy | null;
  metadata?: boolean;
  excel_ack?: boolean;
  excelAck?: boolean;
  split_columns?: boolean;
  splitColumns?: boolean;
  max_columns_per_table?: number;
  maxColumnsPerTable?: number;
  coordinate_space?: string;
  coordinateSpace?: string;
  mapping?: Record<string, unknown> | null;
}

function pickNumber(primary: unknown, secondary: unknown): number | null {
  const v = primary !== undefined && primary !== null ? primary : secondary;
  if (v === undefined || v === null) return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export function normalizeChunkPolicy(input?: ChunkPolicyInput | ChunkPolicy | null): ChunkPolicy {
  const data = (input ?? {}) as ChunkPolicyInput;
  const mode = String(data.mode ?? 'auto');
  if (mode !== 'auto' && mode !== 'single' && mode !== 'custom') {
    throw new CsvExportError('invalid_chunk_policy', 'unknown chunk mode ' + JSON.stringify(mode));
  }
  const maxBytes = pickNumber(data.maxBytes, data.max_bytes) ?? DEFAULT_MAX_CHUNK_BYTES;
  const maxRows = pickNumber(data.maxDataRows, data.max_data_rows) ?? DEFAULT_MAX_CHUNK_ROWS;
  const customBytes = pickNumber(data.customBytes, data.custom_bytes);
  const customFrames = pickNumber(data.customFrames, data.custom_frames);
  const customSeconds = pickNumber(data.customSeconds, data.custom_seconds);
  if (mode === 'auto') {
    if (!(maxBytes > 0) || !Number.isInteger(maxBytes)) {
      throw new CsvExportError('invalid_chunk_policy', 'auto chunk byte limit must be a positive integer');
    }
    if (!(maxRows > 0) || !Number.isInteger(maxRows)) {
      throw new CsvExportError('invalid_chunk_policy', 'auto chunk data-row limit must be a positive integer');
    }
  }
  if (mode === 'custom') {
    if (customBytes === null && customFrames === null && customSeconds === null) {
      throw new CsvExportError('invalid_chunk_policy', 'custom chunk mode needs bytes, frames or seconds');
    }
    if (customBytes !== null && (!(customBytes > 0) || !Number.isInteger(customBytes))) {
      throw new CsvExportError('invalid_chunk_policy', 'custom bytes must be a positive integer');
    }
    if (customFrames !== null && (!(customFrames > 0) || !Number.isInteger(customFrames))) {
      throw new CsvExportError('invalid_chunk_policy', 'custom frames must be a positive integer');
    }
    if (customSeconds !== null && !(customSeconds > 0)) {
      throw new CsvExportError('invalid_chunk_policy', 'custom seconds must be positive');
    }
  }
  return {
    mode,
    max_bytes: Math.trunc(maxBytes),
    max_data_rows: Math.trunc(maxRows),
    custom_bytes: customBytes === null ? null : Math.trunc(customBytes),
    custom_frames: customFrames === null ? null : Math.trunc(customFrames),
    custom_seconds: customSeconds,
  };
}

/** Normalised limits (bytes / data rows / frames / seconds; null = unlimited). */
export function chunkPolicyLimits(policy: ChunkPolicy): ChunkLimits {
  if (policy.mode === 'single') return { mode: 'single', bytes: null, data_rows: null, frames: null, seconds: null };
  if (policy.mode === 'custom') {
    return {
      mode: 'custom',
      bytes: policy.custom_bytes,
      data_rows: null,
      frames: policy.custom_frames,
      seconds: policy.custom_seconds,
    };
  }
  return { mode: 'auto', bytes: policy.max_bytes, data_rows: policy.max_data_rows, frames: null, seconds: null };
}

/** Desktop-shaped chunk policy dict (used in metadata + scenarios). */
export function chunkPolicyToDict(policy: ChunkPolicy): Record<string, unknown> {
  const limits = chunkPolicyLimits(policy);
  return {
    mode: policy.mode,
    max_bytes: policy.max_bytes,
    max_data_rows: policy.max_data_rows,
    custom_bytes: policy.custom_bytes,
    custom_frames: policy.custom_frames,
    custom_seconds: policy.custom_seconds,
    effective: { ...limits },
  };
}

/** Recommended policy: File System Access uses desktop defaults (256 MiB / 1M rows); browser download 32 MiB. */
export function recommendedChunkPolicy(strategy: 'file-system' | 'browser-download', overrides: ChunkPolicyInput = {}): ChunkPolicy {
  const base: ChunkPolicyInput = {
    mode: 'auto',
    max_bytes: strategy === 'browser-download' ? DOWNLOAD_MAX_CHUNK_BYTES : DEFAULT_MAX_CHUNK_BYTES,
    max_data_rows: DEFAULT_MAX_CHUNK_ROWS,
    ...overrides,
  };
  return normalizeChunkPolicy(base);
}

export function normalizeExtractionSpec(input?: ExtractionSpecInput | ExtractionSpec | null): ExtractionSpec {
  const data = (input ?? {}) as ExtractionSpecInput;
  const mode = String(data.mode ?? 'none');
  if (mode === 'none') return { mode: 'none', every_n: 1, dt_s: null };
  if (mode === 'every_n') {
    const raw = pickNumber(data.everyN, data.every_n) ?? 1;
    if (!(raw >= 1) || !Number.isInteger(raw)) {
      throw new CsvExportError('invalid_extraction', 'every_n must be an integer >= 1 frame');
    }
    if (raw === 1) return { mode: 'none', every_n: 1, dt_s: null };
    return { mode: 'every_n', every_n: raw, dt_s: null };
  }
  if (mode === 'every_dt') {
    const dt = pickNumber(data.dtS, data.dt_s);
    if (dt === null || !(dt > 0) || !Number.isFinite(dt)) {
      throw new CsvExportError('invalid_extraction', 'every_dt needs dt_s > 0');
    }
    return { mode: 'every_dt', every_n: 1, dt_s: dt };
  }
  throw new CsvExportError('invalid_extraction', 'unknown extraction mode ' + JSON.stringify(mode));
}

export function extractionToDict(ext: ExtractionSpec): Record<string, unknown> {
  const active = ext.mode !== 'none';
  return {
    mode: ext.mode,
    every_n: ext.every_n,
    dt_s: ext.dt_s,
    sampled: active,
    label: active ? 'sampled, not averaged' : 'all selected frames',
    note: 'extraction is sampling, not averaging; intervals created by extraction are not dropped frames',
  };
}

export function normalizeRangeSpec(input?: RangeSpecInput | RangeSpec | null): RangeSpec {
  const data = (input ?? {}) as RangeSpecInput;
  const mode = String(data.mode ?? 'all');
  if (!(RANGE_MODES as readonly string[]).includes(mode)) {
    throw new CsvExportError('invalid_range', 'unknown range mode ' + JSON.stringify(mode));
  }
  if (mode === 'all') {
    return { mode: 'all', start_s: null, end_s: null, end_inclusive: false, start_frame: null, end_frame: null, seconds: null, duration_s: null };
  }
  if (mode === 'time') {
    const start = pickNumber(data.start_s, data.startS) ?? 0;
    const end = pickNumber(data.end_s, data.endS);
    if (!Number.isFinite(start) || start < 0) throw new CsvExportError('invalid_range', 'time range start must be >= 0');
    if (end !== null && (!Number.isFinite(end) || end < 0)) throw new CsvExportError('invalid_range', 'time range end must be >= 0');
    if (end !== null && end < start) throw new CsvExportError('invalid_range', 'time range end must be >= start');
    const requestedInclusive = Boolean(data.end_inclusive ?? data.endInclusive ?? false);
    const inclusive = end === null ? true : requestedInclusive;
    return { mode: 'time', start_s: start, end_s: end, end_inclusive: inclusive, start_frame: null, end_frame: null, seconds: null, duration_s: null };
  }
  if (mode === 'frames') {
    const sf = pickNumber(data.start_frame, data.startFrame);
    const ef = pickNumber(data.end_frame, data.endFrame);
    if (sf === null || ef === null) throw new CsvExportError('invalid_range', 'frame range needs start_frame and end_frame');
    if (!Number.isInteger(sf) || !Number.isInteger(ef) || sf < 0 || ef < 0) {
      throw new CsvExportError('invalid_range', 'frame indices are 0-based and must be integers >= 0');
    }
    if (ef < sf) throw new CsvExportError('invalid_range', 'end_frame must be >= start_frame');
    return { mode: 'frames', start_s: null, end_s: null, end_inclusive: false, start_frame: sf, end_frame: ef, seconds: null, duration_s: null };
  }
  if (mode === 'last') {
    const sec = pickNumber(data.seconds, null);
    if (sec === null || !Number.isFinite(sec) || sec <= 0) {
      throw new CsvExportError('invalid_range', 'last-N range needs seconds > 0');
    }
    return { mode: 'last', start_s: null, end_s: null, end_inclusive: false, start_frame: null, end_frame: null, seconds: sec, duration_s: null };
  }
  // duration
  const start = pickNumber(data.start_s, data.startS) ?? 0;
  const dur = pickNumber(data.duration_s, data.durationS);
  if (!Number.isFinite(start) || start < 0 || dur === null || !Number.isFinite(dur) || dur <= 0) {
    throw new CsvExportError('invalid_range', 'custom duration needs start >= 0 and duration_s > 0');
  }
  return {
    mode: 'duration', start_s: start, end_s: null, end_inclusive: Boolean(data.end_inclusive ?? data.endInclusive ?? false),
    start_frame: null, end_frame: null, seconds: null, duration_s: dur,
  };
}

export function rangeToDict(range: RangeSpec): RangeSpec {
  return { ...range };
}

export function normalizeSelection(input?: SelectionInput | Selection | null): Selection {
  const data = (input ?? {}) as SelectionInput & Partial<Selection>;
  const content = String(data.content ?? 'full_array');
  if (!(CONTENTS as readonly string[]).includes(content)) {
    throw new CsvExportError('invalid_content', 'unknown content ' + JSON.stringify(content));
  }
  let layout: string;
  if (content === 'temperature') {
    layout = 'events';
  } else {
    layout = String(data.layout ?? 'wide');
    if (!(LAYOUTS as readonly string[]).includes(layout)) {
      throw new CsvExportError('invalid_layout', 'unknown layout ' + JSON.stringify(layout));
    }
  }
  const rawMeasures = data.measures === undefined || data.measures === null
    ? ['ohm']
    : (typeof data.measures === 'string' ? [data.measures] : Array.from(data.measures));
  const measureSet = new Set<string>();
  for (const m of rawMeasures) {
    const name = String(m);
    if (!(MEASURE_ORDER as readonly string[]).includes(name)) {
      throw new CsvExportError('invalid_measure', 'unknown measure ' + JSON.stringify(name));
    }
    measureSet.add(name);
  }
  if (measureSet.size === 0) throw new CsvExportError('no_measures', 'select at least one data column (ohm/code/quality/pressure)');
  const measures: Measure[] = content === 'temperature'
    ? rawMeasures.map((m) => String(m) as Measure)
    : MEASURE_ORDER.filter((m) => measureSet.has(m)) as Measure[];
  const extraction = normalizeExtractionSpec(data.extraction ?? null);
  const range = normalizeRangeSpec(data.range ?? null);
  const chunks = normalizeChunkPolicy(data.chunks ?? null);
  const maxColumns = Math.trunc(Number(data.max_columns_per_table ?? data.maxColumnsPerTable ?? EXCEL_MAX_COLUMNS));
  if (!Number.isFinite(maxColumns) || maxColumns < 8) {
    throw new CsvExportError('invalid_layout', 'max_columns_per_table must be >= 8');
  }
  const coordinateSpace = String(data.coordinate_space ?? data.coordinateSpace ?? 'sensor');
  if (!(COORDINATE_SPACES as readonly string[]).includes(coordinateSpace)) {
    throw new CsvExportError('invalid_coordinate_space', 'unknown coordinate space ' + JSON.stringify(coordinateSpace) + '; use sensor or board');
  }
  let mapping: Record<string, unknown> | null = null;
  if (data.mapping !== undefined && data.mapping !== null) {
    if (typeof data.mapping !== 'object' || Array.isArray(data.mapping)) {
      throw new CsvExportError('invalid_mapping', 'injected mapping must be a dict or an object with to_dict()');
    }
    mapping = data.mapping as Record<string, unknown>;
  }
  if (layout === 'matrix' && !['frame', 'full_array', 'range'].includes(content)) {
    throw new CsvExportError('invalid_layout', 'matrix/grid layout needs a single frame or a dense point set (full_array/range)');
  }
  if (layout === 'matrix' && content === 'frame' && extraction.mode !== 'none') {
    throw new CsvExportError('invalid_extraction', 'extraction does not apply to a single-frame export');
  }
  const frameRaw = data.frame_index ?? data.frameIndex ?? null;
  return {
    content: content as Content,
    layout: layout as Layout,
    points: Array.isArray(data.points) ? data.points.map((p) => [Math.trunc(Number(p[0])), Math.trunc(Number(p[1]))] as [number, number]) : null,
    rows: Array.isArray(data.rows) && data.rows.length === 2 ? [Math.trunc(Number(data.rows[0])), Math.trunc(Number(data.rows[1]))] : null,
    cols: Array.isArray(data.cols) && data.cols.length === 2 ? [Math.trunc(Number(data.cols[0])), Math.trunc(Number(data.cols[1]))] : null,
    frame_index: frameRaw === null ? null : Math.trunc(Number(frameRaw)),
    range,
    extraction,
    measures,
    include_unwrapped: Boolean(data.include_unwrapped ?? data.includeUnwrapped ?? false),
    chunks,
    metadata: data.metadata === undefined ? true : Boolean(data.metadata),
    excel_ack: Boolean(data.excel_ack ?? data.excelAck ?? false),
    split_columns: data.split_columns === undefined ? (data.splitColumns === undefined ? true : Boolean(data.splitColumns)) : Boolean(data.split_columns),
    max_columns_per_table: maxColumns,
    coordinate_space: coordinateSpace as CoordinateSpace,
    mapping,
  };
}

/** Desktop-shaped selection dict for metadata (snake_case). */
export function selectionToDict(sel: Selection): Record<string, unknown> {
  return {
    content: sel.content,
    layout: sel.layout,
    points: sel.points ? sel.points.map((p) => [p[0], p[1]]) : null,
    rows: sel.rows ? [sel.rows[0], sel.rows[1]] : null,
    cols: sel.cols ? [sel.cols[0], sel.cols[1]] : null,
    frame_index: sel.frame_index,
    range: rangeToDict(sel.range),
    extraction: extractionToDict(sel.extraction),
    measures: [...sel.measures],
    include_unwrapped: sel.include_unwrapped,
    chunks: chunkPolicyToDict(sel.chunks),
    metadata: sel.metadata,
    excel_ack: sel.excel_ack,
    split_columns: sel.split_columns,
    max_columns_per_table: sel.max_columns_per_table,
    coordinate_space: sel.coordinate_space,
    mapping: sel.mapping,
  };
}

export type { QualityCode };
