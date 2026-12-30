// Size / volume estimate from real serialized sample rows (sampled first/mid/last + evenly spaced).
// 体积估算：按首/中/末/均匀位置真实序列化样本外推，加表头/元数据开销与 10% 余量；永远标注 estimate_only。
// Explicitly an estimate: actual bytes/rows are reported by the export result; chunking does not save space.

import { CsvExportError } from './errors';
import type { RowBuilder } from './encode';
import type { ExportPlan } from './plan';
import { iterateSelected, iterateSelectedEvents, samplePositions } from './plan';
import type { CsvSource } from './source';
import { SPACE_MARGIN_RATIO, chunkPolicyLimits, type ChunkLimits } from './types';

/** Estimate how many volumes one table needs, using average sizes and exact desktop rotation limits. */
export function chunksForTable(
  nUnits: number,
  avgFrameBytes: number,
  avgRowsPerUnit: number,
  headerBytes: number,
  limits: ChunkLimits,
  avgDtS: number,
): number {
  if (!(nUnits > 0)) return 0;
  if (limits.mode === 'single') return 1;
  let framesPerChunk = Math.trunc(nUnits);
  if (limits.bytes !== null) {
    const usable = Math.max(1, limits.bytes - headerBytes);
    const byBytes = Math.max(1, Math.floor(usable / Math.max(1, avgFrameBytes)));
    framesPerChunk = Math.min(framesPerChunk, byBytes);
  }
  if (limits.data_rows !== null) {
    const byRows = Math.max(1, Math.floor(limits.data_rows / Math.max(1, avgRowsPerUnit)));
    framesPerChunk = Math.min(framesPerChunk, byRows);
  }
  if (limits.frames !== null) framesPerChunk = Math.min(framesPerChunk, limits.frames);
  if (limits.seconds !== null && avgDtS > 0) {
    const byTime = Math.max(1, Math.floor(limits.seconds / avgDtS));
    framesPerChunk = Math.min(framesPerChunk, byTime);
  }
  framesPerChunk = Math.max(1, framesPerChunk);
  return Math.ceil(nUnits / framesPerChunk);
}

export interface EstimateOptions {
  /** Number of sample units (default 5, same as desktop). */
  samples?: number;
  /** Free bytes on the chosen destination if known; null/undefined = unknown (sufficient=true). */
  freeBytes?: number | null;
  /** Optional now hook; not used for math. */
  now?: number;
}

/**
 * Estimate total CSV size, byte range, volume count and space requirement. Always marks
 * estimate_only=true. For temperature, every event is serialized (events are small); for frame
 * tables, at most 5 real frames are serialized and extrapolated.
 */
export function estimateExport(plan: ExportPlan, builder: RowBuilder, source: CsvSource, options: EstimateOptions = {}): Record<string, unknown> {
  const sel = plan.selection;
  const limits = chunkPolicyLimits(sel.chunks);
  const nUnits = plan.output_frames;
  const nTables = plan.tables.length;
  const perTableSum = new Array<number>(nTables).fill(0);
  const perTableRows = new Array<number>(nTables).fill(0);
  const perTableMin: Array<number | null> = new Array<number | null>(nTables).fill(null);
  const perTableMax: Array<number | null> = new Array<number | null>(nTables).fill(null);
  const sampleCount = { value: 0 };
  let avgDtS = 0;
  let effectiveUnits: number;
  if (plan.content === 'temperature') {
    let totalBytes = 0;
    let totalRows = 0;
    let events = 0;
    for (const hit of iterateSelectedEvents(source, plan)) {
      const enc = builder.encodeEvent(hit.event, hit.relNs);
      totalBytes += enc.byteLen;
      totalRows += enc.dataRows;
      events += 1;
    }
    sampleCount.value = events;
    perTableSum[0] = totalBytes;
    perTableRows[0] = totalRows;
    perTableMin[0] = totalBytes;
    perTableMax[0] = totalBytes;
    avgDtS = 0;
    effectiveUnits = Math.max(1, events);
  } else {
    const positions = samplePositions(nUnits, options.samples ?? 5);
    const posSet = new Set(positions);
    if (nUnits > 1) {
      const cov = Number(plan.range_resolved.covered_duration_s ?? 0);
      if (cov > 0) avgDtS = cov / (nUnits - 1);
    }
    const lastPos = positions.length ? Math.max(...positions) : 0;
    let idx = 0;
    let samplesTaken = 0;
    for (const hit of iterateSelected(source, plan)) {
      if (posSet.has(idx)) {
        const codes = source.readCodes(hit.entry);
        const encs = builder.encodeFrame(hit.entry, codes, hit.unwrapUs);
        samplesTaken += 1;
        for (let ti = 0; ti < encs.length; ti++) {
          const enc = encs[ti];
          if (!enc) continue;
          perTableSum[ti] = (perTableSum[ti] ?? 0) + enc.byteLen;
          perTableRows[ti] = (perTableRows[ti] ?? 0) + enc.dataRows;
          perTableMin[ti] = perTableMin[ti] === null ? enc.byteLen : Math.min(perTableMin[ti] as number, enc.byteLen);
          perTableMax[ti] = perTableMax[ti] === null ? enc.byteLen : Math.max(perTableMax[ti] as number, enc.byteLen);
        }
      }
      idx += 1;
      if (idx - 1 >= lastPos) break;
    }
    sampleCount.value = samplesTaken;
    if (samplesTaken === 0) throw new CsvExportError('empty_selection', 'no frames available for estimation');
    effectiveUnits = nUnits;
  }
  const headerBytes = builder.headers.map((h) => h.headerBytes);
  const avgBytes = perTableSum.map((s) => s / Math.max(1, sampleCount.value));
  const avgRows = perTableRows.map((s) => s / Math.max(1, sampleCount.value));
  let estDataBytes = 0;
  let estHeaderBytes = 0;
  let estBytesLow = 0;
  let estBytesHigh = 0;
  let estChunks = 0;
  let chunksPerTable: number[] = [];
  if (plan.content === 'temperature') {
    const totalBytes = perTableSum[0] ?? 0;
    const totalRows = perTableRows[0] ?? 0;
    const avgEventBytes = totalBytes / Math.max(1, sampleCount.value);
    const avgEventRows = totalRows / Math.max(1, sampleCount.value);
    const chunksI = chunksForTable(effectiveUnits, avgEventBytes, Math.max(1, avgEventRows), headerBytes[0] ?? 0, limits, 0);
    chunksPerTable = [chunksI];
    estChunks = chunksI;
    estDataBytes = totalBytes;
    estHeaderBytes = chunksI * (headerBytes[0] ?? 0);
    estBytesLow = totalBytes + estHeaderBytes;
    estBytesHigh = estBytesLow;
  } else {
    const lowList: number[] = [];
    const highList: number[] = [];
    for (let ti = 0; ti < nTables; ti++) {
      const chunksI = chunksForTable(effectiveUnits, avgBytes[ti] ?? 0, Math.max(1, avgRows[ti] ?? 0), headerBytes[ti] ?? 0, limits, avgDtS);
      chunksPerTable.push(chunksI);
      estChunks += chunksI;
      const dataI = (avgBytes[ti] ?? 0) * nUnits;
      estDataBytes += dataI;
      estHeaderBytes += chunksI * (headerBytes[ti] ?? 0);
      estBytesLow += (perTableMin[ti] ?? avgBytes[ti] ?? 0) * nUnits + chunksI * (headerBytes[ti] ?? 0);
      estBytesHigh += (perTableMax[ti] ?? avgBytes[ti] ?? 0) * nUnits + chunksI * (headerBytes[ti] ?? 0);
      lowList.push(perTableMin[ti] ?? avgBytes[ti] ?? 0);
      highList.push(perTableMax[ti] ?? avgBytes[ti] ?? 0);
    }
  }
  const metadataRequired = Boolean(sel.metadata) || estChunks > 1 || nTables > 1;
  let columnsChars = 0;
  for (const t of plan.tables) for (const c of t.columns) columnsChars += c.length + 1;
  let pointsChars = 0;
  for (const t of plan.tables) pointsChars += (t.points ?? []).length;
  if (plan.content === 'points') pointsChars += plan.points.length;
  const estMetaBytes = metadataRequired
    ? 2400 + estChunks * 320 + Math.trunc(columnsChars * 4.2) + Math.trunc(pointsChars * 9) + 1200
    : 0;
  const estTotal = Math.ceil(estDataBytes + estHeaderBytes + estMetaBytes);
  const lowTotal = Math.ceil(estBytesLow + estMetaBytes * 0.7);
  const highTotal = Math.ceil(estBytesHigh + estMetaBytes * 1.4);
  const margin = SPACE_MARGIN_RATIO;
  const required = Math.ceil(estTotal * (1 + margin));
  const free = options.freeBytes === undefined || options.freeBytes === null ? null : Math.trunc(options.freeBytes);
  const sufficient = free === null ? true : free >= required;
  return {
    estimate_only: true,
    method: 'sampled_first_mid_last',
    samples: sampleCount.value,
    estimated_frames: effectiveUnits,
    estimated_data_rows: plan.data_rows,
    estimated_columns: plan.column_count,
    estimated_chunks: estChunks,
    estimated_tables: nTables,
    estimated_data_bytes: Math.ceil(estDataBytes),
    estimated_header_bytes: Math.ceil(estHeaderBytes),
    estimated_metadata_bytes: estMetaBytes,
    estimated_bytes: estTotal,
    estimated_bytes_low: lowTotal,
    estimated_bytes_high: highTotal,
    avg_frame_bytes: avgBytes.map((x) => Math.round(x * 1000) / 1000),
    avg_rows_per_frame: avgRows.map((x) => Math.round(x * 1000) / 1000),
    chunks_per_table: chunksPerTable,
    coordinate_space: plan.coordinate_space,
    raw_geometry: { rows: plan.raw_rows, cols: plan.raw_cols },
    output_geometry: { rows: plan.output_rows, cols: plan.output_cols },
    raw_frame: {
      rows: plan.raw_rows, cols: plan.raw_cols,
      wire_bytes: 16 + 2 * plan.raw_rows * plan.raw_cols + 2,
      note: 'raw recorded frames remain at board size; small-sensor output does not reduce scan/transfer rate',
    },
    margin_ratio: margin,
    required_bytes: required,
    peak_temp_bytes: estTotal,
    free_bytes: free,
    sufficient,
    note: 'estimate-only: sampled serialization extrapolated to all output units plus headers/metadata; actual bytes and rows are reported by the export result. Chunking does not reduce total size.',
  };
}
