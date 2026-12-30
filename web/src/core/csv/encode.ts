// CSV row encoding: wide (one row per frame), long (frame x point), matrix grid and temperature events.
// 行编码：宽表/长表/当前帧矩阵/温度事件流；Ω/质量/码值文本 LUT + 录制时标定压力 LUT。
// Rows never include CRLF here; byteLen includes CRLF per row (desktop EncodedFrame semantics).

import { CsvExportError } from './errors';
import {
  LONG_COLUMN, TEMP_COLUMNS, WIDE_SUFFIX, coordWidth, formatIsoUtcNs, formatRelSeconds, safeCsvCell, utf8ByteLength,
} from './format';
import type { ExportPlan } from './plan';
import { PressureModel } from './pressure';
import { ohmTextTable, qualityTextTable } from './r16';
import type { CsvIndexEntry, CsvSource, CsvTempEntry, CsvTempEvent } from './source';

export interface EncodedFrame {
  /** Rows without CRLF. */
  rows: string[];
  /** UTF-8 bytes of all rows plus 2 bytes CRLF per row (header/BOM excluded). */
  byteLen: number;
  dataRows: number;
}

export interface TablesHeaderInfo {
  headerText: string;
  /** 3-byte BOM + UTF-8 header + 2-byte CRLF. */
  headerBytes: number;
}

export function headerInfoFor(columns: string[]): TablesHeaderInfo {
  const headerText = columns.join(',');
  return { headerText, headerBytes: 3 + utf8ByteLength(headerText) + 2 };
}

/** Join cells with commas without quoting known-safe data cells. */
function joinCells(cells: string[]): string {
  return cells.join(',');
}

/**
 * Encodes one frame or temperature event into CSV rows for every planned table.
 * Mirrors desktop RowBuilder. Pressure uses ONLY the recording-time calibration snapshot.
 */
export class RowBuilder {
  readonly plan: ExportPlan;
  readonly rowsN: number;
  readonly colsN: number;
  readonly W: number;
  readonly measures: string[];
  readonly layout: string;
  readonly content: string;
  readonly includeUnwrapped: boolean;
  readonly baseNs: bigint;
  readonly tables: ExportPlan['tables'];
  readonly pressure: PressureModel;
  readonly headers: TablesHeaderInfo[];
  private readonly ohmText = ohmTextTable();
  private readonly qualityText = qualityTextTable();
  private readonly pressureText: readonly string[];
  private readonly pointMap: number[];
  private readonly mappingApplied: boolean;
  private readonly longPoints: Array<{ r: number; c: number; idx: number; r1: string; c1: string }>;
  private readonly matrixRowsList: number[];
  private readonly matrixTables: number[][];
  private readonly rowLabels: string[];

  constructor(plan: ExportPlan, source: CsvSource) {
    this.plan = plan;
    this.rowsN = plan.rows;
    this.colsN = plan.cols;
    this.W = coordWidth(plan.rows, plan.cols);
    this.measures = [...plan.measures];
    this.layout = plan.layout;
    this.content = plan.content;
    this.includeUnwrapped = plan.include_unwrapped;
    this.baseNs = plan.export_ctx.base_ns;
    this.tables = plan.tables;
    this.pointMap = plan.mapping.point_map;
    this.mappingApplied = plan.mapping.applied;
    this.pressure = new PressureModel(source.calibration);
    this.pressureText = this.pressure.text;
    this.headers = this.tables.map((t) => headerInfoFor(t.columns));
    this.rowLabels = Array.from({ length: this.rowsN }, (_, r) => 'R' + String(r + 1).padStart(this.W, '0'));
    this.longPoints = this.layout === 'long'
      ? plan.points.map(([r, c]) => ({ r, c, idx: r * this.colsN + c, r1: String(r + 1), c1: String(c + 1) }))
      : [];
    this.matrixRowsList = this.layout === 'matrix' && plan.matrix_rows
      ? Array.from({ length: plan.matrix_rows[1] - plan.matrix_rows[0] + 1 }, (_, i) => plan.matrix_rows![0] + i)
      : [];
    this.matrixTables = this.tables.map((t) => (t.cols ?? []).slice());
  }

  private measureCells(code: number): string[] {
    const out: string[] = [];
    for (const m of this.measures) {
      if (m === 'ohm') out.push(this.ohmText[code] ?? '');
      else if (m === 'code') out.push(String(code));
      else if (m === 'quality') out.push(this.qualityText[code] ?? 'invalid');
      else out.push(this.pressureText[code] ?? '');
    }
    return out;
  }

  /** Frame identity cells: frame_index, seq, device_us_raw, host_rel_s, host_utc [, device_us_unwrapped]. */
  frameCells(entry: CsvIndexEntry, relNs: bigint, unwrapUs: number): string[] {
    const cells = [
      String(entry.i), String(entry.seq), String(entry.us >>> 0),
      formatRelSeconds(relNs), formatIsoUtcNs(entry.recvUnixNs),
    ];
    if (this.includeUnwrapped) cells.push(String(unwrapUs));
    return cells;
  }

  /** Encode a frame into one EncodedFrame per table (rows exclude CRLF; byteLen includes CRLF). */
  encodeFrame(entry: CsvIndexEntry, codes: Uint16Array, unwrapUs: number): EncodedFrame[] {
    const relNs = entry.recvMonoNs - this.baseNs;
    const frameCells = this.frameCells(entry, relNs, unwrapUs);
    const prefix = frameCells.join(',');
    let codesList: ArrayLike<number> = codes;
    if (this.mappingApplied && this.pointMap.length > 0) {
      // Raw 12x12 codes -> sensor/output coordinates once by index; quality/values unchanged.
      const mapped = new Uint16Array(this.pointMap.length);
      for (let i = 0; i < this.pointMap.length; i++) mapped[i] = codes[this.pointMap[i] ?? 0] ?? 0;
      codesList = mapped;
    }
    const singleOhm = this.measures.length === 1 && this.measures[0] === 'ohm';
    const out: EncodedFrame[] = [];
    if (this.layout === 'wide') {
      for (const t of this.tables) {
        const cells = [...frameCells];
        for (const [r, c] of t.points ?? []) {
          const code = Number(codesList[r * this.colsN + c] ?? 0);
          if (singleOhm) cells.push(this.ohmText[code] ?? '');
          else cells.push(...this.measureCells(code));
        }
        const row = joinCells(cells);
        out.push({ rows: [row], byteLen: utf8ByteLength(row) + 2, dataRows: 1 });
      }
    } else if (this.layout === 'long') {
      const rows: string[] = [];
      const basePrefix = prefix + ',';
      for (const pt of this.longPoints) {
        const code = Number(codesList[pt.idx] ?? 0);
        if (singleOhm) rows.push(basePrefix + pt.r1 + ',' + pt.c1 + ',' + (this.ohmText[code] ?? ''));
        else rows.push(basePrefix + pt.r1 + ',' + pt.c1 + ',' + this.measureCells(code).join(','));
      }
      let byteLen = 0;
      for (const row of rows) byteLen += utf8ByteLength(row) + 2;
      out.push({ rows, byteLen, dataRows: rows.length });
    } else if (this.layout === 'matrix') {
      for (let ti = 0; ti < this.tables.length; ti++) {
        const rows: string[] = [];
        const cols = this.matrixTables[ti] ?? [];
        for (const r of this.matrixRowsList) {
          const cells = [...frameCells, this.rowLabels[r] ?? ''];
          const rowOff = r * this.colsN;
          for (const c of cols) {
            const code = Number(codesList[rowOff + c] ?? 0);
            if (singleOhm) cells.push(this.ohmText[code] ?? '');
            else cells.push(...this.measureCells(code));
          }
          rows.push(joinCells(cells));
        }
        let byteLen = 0;
        for (const row of rows) byteLen += utf8ByteLength(row) + 2;
        out.push({ rows, byteLen, dataRows: rows.length });
      }
    } else {
      throw new CsvExportError('invalid_layout', 'unsupported layout ' + JSON.stringify(this.layout));
    }
    return out;
  }

  /** Encode a temperature event into rows (columns identical to legacy export_temp_csv). */
  encodeEvent(event: CsvTempEvent, relNs: bigint): EncodedFrame {
    const rows: string[] = [];
    const utc = formatIsoUtcNs(event.recvUnixNs);
    const rel = formatRelSeconds(relNs);
    const frameUs = event.frameUs;
    const boot = event.boot;
    for (const e of event.entries) {
      const st = e.status;
      const val = e.value_centi;
      const ok = (st === 0 || st === 0n) && val !== null && val !== undefined;
      const valueC = ok ? (Number(val) / 100).toFixed(2) : '';
      const valueCenti = ok ? String(Math.trunc(Number(val))) : '';
      const sampleUs = Object.prototype.hasOwnProperty.call(e, 'sample_us') ? e.sample_us : 0;
      const ageUs = Object.prototype.hasOwnProperty.call(e, 'age_us') ? e.age_us : 0;
      const cells = [
        utc, rel, String(frameUs), String(boot),
        safeCsvCell(e.source_id), safeCsvCell(e.kind), safeCsvCell(st),
        valueC, valueCenti,
        safeCsvCell(sampleUs), safeCsvCell(ageUs),
      ];
      rows.push(joinCells(cells));
    }
    let byteLen = 0;
    for (const row of rows) byteLen += utf8ByteLength(row) + 2;
    return { rows, byteLen, dataRows: rows.length };
  }
}

/** Header cell list for a planned table (wide/long/matrix/events). */
export function tableHeaderColumns(plan: ExportPlan, tableIndex: number): string[] {
  return plan.tables[tableIndex]?.columns ?? [];
}

/** One encoded row with CRLF, for previews and unit tests. */
export function encodeRowLine(row: string): string {
  return row + '\r\n';
}

export { TEMP_COLUMNS, WIDE_SUFFIX, LONG_COLUMN };
export type { CsvTempEntry };
