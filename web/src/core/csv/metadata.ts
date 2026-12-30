// Metadata / manifest document builder (schema arrayreader.csv_export/1).
// 元数据/清单：schema、记录/仿真/几何/方向/坐标空间/映射/标定/质量定义/时间定义/列分组/分卷边界与实际行数；
// 不含本机用户路径；自由文本只进元数据并做公式前缀中和。结构与桌面 _build_metadata_doc 对齐。

import {
  QUALITY_DEFINITIONS, TEMP_COLUMNS, TIME_DEFINITIONS, formatHms, namingTimeInfo, sanitizeFreeText,
} from './format';
import type { ChunkRecord } from './chunk';
import { RowBuilder } from './encode';
import type { ExportPlan } from './plan';
import { buildPlan, type ExportPlan as Plan } from './plan';
import {
  CSV_EXPORT_SCHEMA, chunkPolicyToDict, selectionToDict, type Selection,
} from './types';

export interface MetadataChunk extends ChunkRecord {
  index: number;
  key_range: { frame_index: [number | null, number | null]; seq: [number | null, number | null] };
}

/** Flatten per-table volume records in table order and assign 1-based manifest index (desktop order). */
export function indexChunkRecords(recordsPerTable: ChunkRecord[][]): MetadataChunk[] {
  const out: MetadataChunk[] = [];
  let index = 0;
  for (const tableRecords of recordsPerTable) {
    for (const rec of tableRecords) {
      index += 1;
      out.push({
        ...rec,
        index,
        key_range: rec.key_range ?? { frame_index: [rec.first_frame_index, rec.last_frame_index], seq: [rec.first_seq, rec.last_seq] },
      });
    }
  }
  return out;
}

/** Plan digest included in results (no paths). */
export function planDigest(plan: ExportPlan): Record<string, unknown> {
  return {
    content: plan.content,
    layout: plan.layout,
    measures: [...plan.measures],
    output_frames: plan.output_frames,
    data_rows: plan.data_rows,
    column_count: plan.column_count,
    table_count: plan.table_count,
    first_frame_index: plan.range_resolved.first_frame_index ?? null,
    last_frame_index: plan.range_resolved.last_frame_index ?? null,
    coordinate_space: plan.coordinate_space,
    raw_geometry: [plan.raw_rows, plan.raw_cols],
    output_geometry: [plan.output_rows, plan.output_cols],
    mapping_applied: plan.mapping_applied,
    extraction: plan.selection.extraction.mode,
    sampled: plan.sampled,
  };
}

function planRecordMeta(plan: ExportPlan): Record<string, unknown> {
  const rec: Record<string, unknown> = { ...plan.source };
  const mp = plan.mapping.mapping_meta;
  const sc = (mp.sensor_context as Record<string, unknown> | undefined) ?? plan.mapping.sensor_context_meta;
  rec.board_raw_size = { rows: plan.raw_rows, cols: plan.raw_cols };
  rec.output_size = { rows: plan.output_rows, cols: plan.output_cols };
  rec.sensor_size = mp.sensor_size ?? { rows: plan.output_rows, cols: plan.output_cols };
  rec.coordinate_space = plan.coordinate_space;
  rec.mapping_applied = plan.mapping_applied;
  rec.mapping = mp;
  rec.sensor = sc.sensor ?? null;
  rec.profile = sc.profile ?? null;
  rec.curve = sc.curve ?? null;
  rec.wiring = sc.wiring ?? null;
  rec.path = sc.path ?? null;
  rec.compensation = sc.compensation ?? null;
  rec.rate = sc.rate ?? plan.mapping.rate;
  rec.unused_vs_bad = sc.unused_vs_bad ?? plan.mapping.unused_vs_bad;
  rec.resistance_compensation_applied = false;
  return rec;
}

export interface ActualSummary {
  frames: number;
  data_rows: number;
  chunks: number;
  csv_files: number;
  files: number;
  csv_bytes: number;
  metadata_bytes: number;
  total_bytes: number;
  elapsed_s: number;
  exported_utc: string;
  experiment_duration_s: number | null;
  throughput_frames_per_s: number | null;
  throughput_bytes_per_s: number | null;
  estimated_bytes: number | null;
  estimate_only: boolean;
  estimate_error_ratio?: number | null;
}

export interface BuildMetadataArgs {
  plan: ExportPlan;
  builder: RowBuilder;
  selection: Selection;
  chunks: MetadataChunk[];
  actual: ActualSummary;
  estimate: Record<string, unknown> | null;
  mode: 'single_file' | 'directory';
  name: string;
  metadataFile: string;
  exportId: string;
  exportedUtc: string;
  runtimeWarnings: Array<Record<string, unknown>>;
  namingTimeZoneOffsetMinutes?: number;
}

/** Build metadata/manifest doc (desktop schema; chunks already carry final relative file names). */
export function buildMetadataDoc(args: BuildMetadataArgs): Record<string, unknown> {
  const { plan, builder, selection: sel, chunks, actual, estimate, mode, name, metadataFile, exportId, exportedUtc, runtimeWarnings } = args;
  const mapNote = String(plan.mapping.coordinate_note || '');
  let coordinateKeys: string[] = [];
  let coordNote: string;
  if (plan.layout === 'long') {
    coordinateKeys = ['row1', 'col1'];
    coordNote = 'row1/col1 are 1-based logical row/column numbers in the exported coordinate space';
  } else if (plan.layout === 'matrix') {
    coordinateKeys = ['row1'];
    coordNote = 'row1 contains labels like R01 (1-based, width ' + builder.W + '); column headers C01_* are 1-based logical columns; source frame identity columns are repeated on every matrix row';
  } else {
    coordNote = 'wide column names use R{row:0' + builder.W + 'd}C{col:0' + builder.W + 'd} 1-based logical coordinates with the same row-major order as the exported matrix (direction FWD/REV is preserved, never transposed)';
  }
  if (mapNote) coordNote = mapNote + '; ' + coordNote;
  const output = {
    mode,
    name: sanitizeFreeText(name, { limit: 160 }),
    directory: mode === 'directory' ? sanitizeFreeText(name, { limit: 160 }) : '',
    csv_files: chunks.map((c) => c.file),
    metadata_file: metadataFile,
  };
  const selectionBlock = {
    content: plan.content,
    layout: plan.layout,
    points_count: plan.points.length,
    points: plan.content === 'points' ? plan.points.map(([r, c]) => [r, c]) : null,
    rows: plan.matrix_rows ? [plan.matrix_rows[0], plan.matrix_rows[1]] : null,
    cols: plan.matrix_cols ? [plan.matrix_cols[0], plan.matrix_cols[1]] : null,
    frame_index: plan.content === 'frame' ? (plan.range_resolved.target_frame_index ?? null) : null,
    requested: sel.range,
  };
  const sc = (plan.mapping.mapping_meta.sensor_context as Record<string, unknown> | undefined) ?? {};
  const doc: Record<string, unknown> = {
    schema: CSV_EXPORT_SCHEMA,
    kind: mode === 'directory' ? 'manifest' : 'metadata',
    export_id: exportId,
    exported_utc: exportedUtc,
    record: planRecordMeta(plan),
    naming_time_zone: namingTimeInfo(plan.source as Record<string, unknown>, { timeZoneOffsetMinutes: args.namingTimeZoneOffsetMinutes }),
    export: {
      content: plan.content,
      layout: plan.layout,
      measures: [...plan.measures],
      include_unwrapped: plan.include_unwrapped,
      coordinate_space: plan.coordinate_space,
      mapping_applied: plan.mapping_applied,
      raw_geometry: { rows: plan.raw_rows, cols: plan.raw_cols },
      output_geometry: { rows: plan.output_rows, cols: plan.output_cols },
      mapping_ref: 'record.mapping',
      unused_vs_bad: sc.unused_vs_bad ?? plan.mapping.unused_vs_bad,
      rate: sc.rate ?? plan.mapping.rate,
      selection: selectionBlock,
      range: plan.range_resolved,
      extraction: plan.extraction,
      sampling: {
        label: plan.extraction.label ?? (plan.sampled ? 'sampled, not averaged' : 'all selected frames'),
        sampled: plan.sampled,
        note: 'sampled, not averaged; extraction intervals are not dropped frames',
      },
      chunk_policy: chunkPolicyToDict(sel.chunks),
      format: {
        encoding: 'utf-8-sig', bom: true, delimiter: ',', line_ending: 'CRLF',
        decimal: 'dot', csv_quoting: 'RFC4180-style; data cells are numeric/ASCII/ISO and never free text',
        header_rows_per_chunk: 1,
      },
      time_definitions: TIME_DEFINITIONS,
      column_groups: {
        frame_keys: [...plan.frame_keys],
        coordinate_keys: coordinateKeys,
        coordinate_note: coordNote,
        measures: {
          ohm: { wide_suffix: 'ohm', long_column: 'resistance_ohm', unit: 'ohm', decimals: 'at most 3, trimmed', source: 'R16 LUT decode; blank for invalid/reserved/saturated/over-range; 0 ohm is valid' },
          code: { wide_suffix: 'code', long_column: 'code', unit: 'u16', source: 'raw R16 code as unsigned integer' },
          quality: { wide_suffix: 'quality', long_column: 'quality', unit: 'enum', values: ['ok', 'reserved', 'saturated', 'over_range', 'invalid'], source: 'stable ASCII enum, independent of UI language' },
          pressure: { wide_suffix: 'kPa', long_column: 'pressure_kPa', unit: 'kPa', decimals: 'at most 6, trimmed', source: 'recording-time calibration snapshot + recorded method; blank when invalid/out of range/no calibration' },
        },
      },
      tables: plan.tables.map((t) => ({ ...t, points: t.points ? t.points.map(([r, c]) => [r, c]) : undefined, cols: t.cols ? [...t.cols] : undefined, rows: t.rows ? [t.rows[0], t.rows[1]] : undefined, columns: [...t.columns], frame_keys: [...t.frame_keys] })),
      row_count: {
        formula: plan.row_formula,
        data_rows: Number(actual.data_rows),
        frames: Number(actual.frames),
        range_hit_frames: plan.range_hit_frames,
        note: 'wide: frames; long: frames x exported points; matrix: frames x selected rows x tables; gaps are never filled and extraction never adds rows',
      },
      quality_definitions: QUALITY_DEFINITIONS,
      pressure: builder.pressure.metadata(),
      missing_frames: {
        seq_gaps: Number(plan.range_resolved.seq_gaps ?? 0),
        estimated_missing_frames: Number(plan.range_resolved.missing_frames_est ?? 0),
        identical_timestamps: Number(plan.range_resolved.identical_timestamps ?? 0),
        nonuniform_timestamps: Boolean(plan.range_resolved.nonuniform_timestamps ?? false),
        note: 'drops are described by seq/time/quality; no rows are inserted, no zero filling, no carry-forward; intervals produced by extraction are NOT dropped frames',
      },
      excel: plan.excel,
      warnings: [...plan.warnings, ...runtimeWarnings],
    },
    estimate: estimate ? { ...estimate, estimate_only: true } : null,
    actual: { ...actual },
    output,
    chunks: chunks.map((c) => ({ ...c, key_range: { frame_index: [...c.key_range.frame_index], seq: [...c.key_range.seq] } })),
  };
  // Remove undefined optional table fields to keep metadata clean and deterministic.
  const tablesOut = (doc.export as Record<string, unknown>).tables as Array<Record<string, unknown>>;
  for (const t of tablesOut) {
    for (const k of Object.keys(t)) if (t[k] === undefined) delete t[k];
  }
  return doc;
}

export interface StableMetadataResult {
  doc: Record<string, unknown>;
  text: string;
  bytes: number;
}

/**
 * Serialize metadata and stabilize self-referential actual.metadata_bytes / total_bytes
 * (same iterative approach as desktop _run_export; up to 5 passes). UTF-8 with 2-space indent + LF.
 */
export function buildStableMetadata(args: Omit<BuildMetadataArgs, 'actual'> & { actualBase: Omit<ActualSummary, 'metadata_bytes' | 'total_bytes'>; metadataWrittenAsFile?: boolean }): StableMetadataResult {
  const written = args.metadataWrittenAsFile !== false;
  const actual: ActualSummary = { ...args.actualBase, metadata_bytes: 0, total_bytes: args.actualBase.csv_bytes };
  const baseEstimate = args.estimate && typeof args.estimate.estimated_bytes === 'number' && args.estimate.estimated_bytes > 0
    ? args.estimate.estimated_bytes : null;
  const buildText = (): { doc: Record<string, unknown>; text: string; bytes: number } => {
    const doc = buildMetadataDoc({ ...args, actual: { ...actual } });
    const text = JSON.stringify(doc, null, 2) + '\n';
    return { doc, text, bytes: new TextEncoder().encode(text).length };
  };
  if (!written) {
    // Informational metadata only (single-file FSA cannot create a sibling file): no self-reference.
    actual.metadata_bytes = 0;
    actual.total_bytes = args.actualBase.csv_bytes;
    if (baseEstimate !== null) {
      actual.estimate_error_ratio = Math.round(((actual.total_bytes - baseEstimate) / baseEstimate) * 1e5) / 1e5;
    }
    const out = buildText();
    return { doc: out.doc, text: out.text, bytes: 0 };
  }
  // Phase 1: stabilize self-referential metadata_bytes/total_bytes (ratio omitted to avoid digit oscillation).
  delete actual.estimate_error_ratio;
  let bytes = 0;
  let out: { doc: Record<string, unknown>; text: string; bytes: number } = { doc: {}, text: '', bytes: 0 };
  for (let pass = 0; pass < 12; pass++) {
    actual.metadata_bytes = bytes;
    actual.total_bytes = args.actualBase.csv_bytes + bytes;
    out = buildText();
    if (out.bytes === bytes) break;
    bytes = out.bytes;
  }
  // Phase 2: freeze estimate_error_ratio from the stabilized total and re-stabilize sizes.
  actual.metadata_bytes = bytes;
  actual.total_bytes = args.actualBase.csv_bytes + bytes;
  if (baseEstimate !== null) {
    actual.estimate_error_ratio = Math.round(((actual.total_bytes - baseEstimate) / baseEstimate) * 1e5) / 1e5;
  }
  for (let pass = 0; pass < 12; pass++) {
    actual.metadata_bytes = bytes;
    actual.total_bytes = args.actualBase.csv_bytes + bytes;
    out = buildText();
    if (out.bytes === bytes) break;
    bytes = out.bytes;
  }
  // Guarantee the reported metadata_bytes/total_bytes equal the serialized text length.
  if (out.bytes !== bytes) {
    actual.metadata_bytes = out.bytes;
    actual.total_bytes = args.actualBase.csv_bytes + out.bytes;
    out = buildText();
  }
  return { doc: out.doc, text: out.text, bytes: out.bytes };
}

/** Names for metadata files: single -> <name>.metadata.json; multi -> manifest.json inside directory. */
export function metadataFileName(mode: 'single_file' | 'directory', name: string): string {
  return mode === 'directory' ? 'manifest.json' : name + '.metadata.json';
}

/** Extra CSV metadata for legacy/single-point exports? Not needed: unified metadata only. */

// Re-export a few constants for convenience in tests/UI.
export { TEMP_COLUMNS, formatHms, buildPlan };
export type { Plan };
