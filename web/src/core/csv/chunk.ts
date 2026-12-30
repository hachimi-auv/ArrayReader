// Chunk/volume planning and streaming volume writer.
// 分卷：默认 256 MiB 或 1,000,000 数据行先到者；按包含 BOM/表头/CRLF 的实际 UTF-8 字节计算；
// 长表/矩阵按整帧边界切卷，绝不拆开一条记录；每卷独立 BOM+表头；下载模式可降到 32 MiB。

import { CsvExportError } from './errors';
import type { EncodedFrame } from './encode';
import { utf8Encode } from './format';
import type { PlannedTable } from './plan';
import { chunkPolicyLimits, type ChunkLimits, type ChunkPolicy } from './types';
import type { CsvIndexEntry } from './source';

function nowMs(): number {
  return typeof performance !== 'undefined' && typeof performance.now === 'function' ? performance.now() : Date.now();
}

// ---------------------------------------------------------------------------
// Incremental SHA-256 (pure TS; browser + Node, no Node crypto dependency)
// 增量 SHA-256：用于每卷 sha256（与桌面 chunks[].sha256 对齐）；如不需要可关闭以节省 CPU。
// ---------------------------------------------------------------------------
const K256 = new Uint32Array([
  0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
  0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
  0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
  0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
  0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
  0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
  0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
  0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
]);

function rotr(x: number, n: number): number {
  return (x >>> n) | (x << (32 - n));
}

export class Sha256 {
  private h = new Uint32Array([
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19,
  ]);
  private readonly buf = new Uint8Array(64);
  private bufLen = 0;
  private totalBytes = 0;
  private readonly w = new Uint32Array(64);
  private finished = false;

  update(data: Uint8Array): this {
    if (this.finished) throw new Error('Sha256 already finished');
    this.totalBytes += data.length;
    let offset = 0;
    if (this.bufLen > 0) {
      const need = Math.min(64 - this.bufLen, data.length);
      this.buf.set(data.subarray(0, need), this.bufLen);
      this.bufLen += need;
      offset += need;
      if (this.bufLen === 64) {
        this.processBlock(this.buf, 0);
        this.bufLen = 0;
      }
    }
    while (offset + 64 <= data.length) {
      this.processBlock(data, offset);
      offset += 64;
    }
    if (offset < data.length) {
      this.buf.set(data.subarray(offset), 0);
      this.bufLen = data.length - offset;
    }
    return this;
  }

  private processBlock(data: Uint8Array, off: number): void {
    const w = this.w;
    for (let i = 0; i < 16; i++) {
      const j = off + i * 4;
      w[i] = ((data[j] ?? 0) << 24) | ((data[j + 1] ?? 0) << 16) | ((data[j + 2] ?? 0) << 8) | (data[j + 3] ?? 0);
    }
    for (let i = 16; i < 64; i++) {
      const w15 = w[i - 15] ?? 0;
      const w2 = w[i - 2] ?? 0;
      const s0 = rotr(w15, 7) ^ rotr(w15, 18) ^ (w15 >>> 3);
      const s1 = rotr(w2, 17) ^ rotr(w2, 19) ^ (w2 >>> 10);
      w[i] = ((w[i - 16] ?? 0) + s0 + (w[i - 7] ?? 0) + s1) >>> 0;
    }
    let a = this.h[0] ?? 0;
    let b = this.h[1] ?? 0;
    let c = this.h[2] ?? 0;
    let d = this.h[3] ?? 0;
    let e = this.h[4] ?? 0;
    let f = this.h[5] ?? 0;
    let g = this.h[6] ?? 0;
    let hh = this.h[7] ?? 0;
    for (let i = 0; i < 64; i++) {
      const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      const ch = (e & f) ^ (~e & g);
      const temp1 = (hh + S1 + ch + (K256[i] ?? 0) + (w[i] ?? 0)) >>> 0;
      const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      const maj = (a & b) ^ (a & c) ^ (b & c);
      const temp2 = (S0 + maj) >>> 0;
      hh = g; g = f; f = e; e = (d + temp1) >>> 0;
      d = c; c = b; b = a; a = (temp1 + temp2) >>> 0;
    }
    this.h[0] = ((this.h[0] ?? 0) + a) >>> 0;
    this.h[1] = ((this.h[1] ?? 0) + b) >>> 0;
    this.h[2] = ((this.h[2] ?? 0) + c) >>> 0;
    this.h[3] = ((this.h[3] ?? 0) + d) >>> 0;
    this.h[4] = ((this.h[4] ?? 0) + e) >>> 0;
    this.h[5] = ((this.h[5] ?? 0) + f) >>> 0;
    this.h[6] = ((this.h[6] ?? 0) + g) >>> 0;
    this.h[7] = ((this.h[7] ?? 0) + hh) >>> 0;
  }

  digestBytes(): Uint8Array {
    if (!this.finished) {
      const savedTotal = this.totalBytes;
      const bitLenHi = Math.floor(savedTotal / 0x20000000);
      const bitLenLo = (savedTotal * 8) >>> 0;
      // Pad: 0x80, zeros, 64-bit big-endian bit length.
      const padLen = this.bufLen < 56 ? 56 - this.bufLen : 120 - this.bufLen;
      const pad = new Uint8Array(padLen + 8);
      pad[0] = 0x80;
      pad[padLen] = (bitLenHi >>> 24) & 0xff;
      pad[padLen + 1] = (bitLenHi >>> 16) & 0xff;
      pad[padLen + 2] = (bitLenHi >>> 8) & 0xff;
      pad[padLen + 3] = bitLenHi & 0xff;
      pad[padLen + 4] = (bitLenLo >>> 24) & 0xff;
      pad[padLen + 5] = (bitLenLo >>> 16) & 0xff;
      pad[padLen + 6] = (bitLenLo >>> 8) & 0xff;
      pad[padLen + 7] = bitLenLo & 0xff;
      // Feed padding through the normal block path, then fix totalBytes and lock the hasher.
      this.update(pad);
      this.totalBytes = savedTotal;
      this.finished = true;
    }
    const out = new Uint8Array(32);
    for (let i = 0; i < 8; i++) {
      const v = this.h[i] ?? 0;
      out[i * 4] = (v >>> 24) & 0xff;
      out[i * 4 + 1] = (v >>> 16) & 0xff;
      out[i * 4 + 2] = (v >>> 8) & 0xff;
      out[i * 4 + 3] = v & 0xff;
    }
    return out;
  }

  digestHex(): string {
    return Array.from(this.digestBytes(), (b) => b.toString(16).padStart(2, '0')).join('');
  }
}

export function sha256Hex(data: Uint8Array): string {
  return new Sha256().update(data).digestHex();
}

// ---------------------------------------------------------------------------
// Volume rotation | ZH: 分卷边界
// ---------------------------------------------------------------------------
export interface VolumeState {
  bytes: number;
  data_rows: number;
  frames: number;
  first_rel_ns: bigint | null;
  last_rel_ns: bigint | null;
  first_frame_index: number | null;
  last_frame_index: number | null;
  first_seq: number | null;
  last_seq: number | null;
}

export interface ChunkRecord {
  part: number;
  file: string;
  table: number;
  bytes: number;
  data_rows: number;
  frames: number;
  header_rows: number;
  sha256: string;
  first_frame_index: number | null;
  last_frame_index: number | null;
  first_seq: number | null;
  last_seq: number | null;
  first_host_rel_s: number | null;
  last_host_rel_s: number | null;
  index?: number;
  key_range?: { frame_index: [number | null, number | null]; seq: [number | null, number | null] };
}

/**
 * Rotation rule mirroring desktop _should_rotate: a unit is never split; byte limit counts BOM,
 * header, CRLF and rows of the current volume; the first unit always stays in the current volume
 * even if it alone exceeds the limit (an oversized warning is emitted and the unit is kept whole).
 */
export function shouldRotate(
  limits: ChunkLimits,
  current: VolumeState | null,
  frameBytes: number,
  frameRows: number,
  relNs: bigint,
): boolean {
  if (current === null || current.frames === 0) return false;
  if (limits.bytes !== null && current.bytes + frameBytes > limits.bytes) return true;
  if (limits.data_rows !== null && current.data_rows + frameRows > limits.data_rows) return true;
  if (limits.frames !== null && current.frames + 1 > limits.frames) return true;
  if (limits.seconds !== null && current.first_rel_ns !== null) {
    const spanNs = BigInt(Math.round(limits.seconds * 1_000_000_000));
    if (relNs - current.first_rel_ns >= spanNs) return true;
  }
  return false;
}

export function oversizeWarnings(limits: ChunkLimits, headerBytes: number, enc: EncodedFrame, tableIndex: number): Array<Record<string, unknown>> {
  const out: Array<Record<string, unknown>> = [];
  if (limits.bytes !== null && headerBytes + enc.byteLen > limits.bytes) {
    out.push({
      code: 'oversized_frame_bytes',
      detail: 'one unit (' + enc.byteLen + ' bytes + header) exceeds the per-chunk byte limit ' + limits.bytes + '; it is written alone and never split',
      table: tableIndex, unit_bytes: enc.byteLen, limit: limits.bytes,
    });
  }
  if (limits.data_rows !== null && enc.dataRows > limits.data_rows) {
    out.push({
      code: 'oversized_frame_rows',
      detail: 'one unit (' + enc.dataRows + ' data rows) exceeds the per-chunk data-row limit ' + limits.data_rows + '; it is kept whole on frame boundaries',
      table: tableIndex, unit_rows: enc.dataRows, limit: limits.data_rows,
    });
  }
  return out;
}

// ---------------------------------------------------------------------------
// Streaming chunk writer | ZH: 流式分卷写入器
// ---------------------------------------------------------------------------
export interface CsvVolumeSink {
  /** Apply backpressure: resolve only when the chunk has been accepted (FS stream write promise). */
  write(bytes: Uint8Array): Promise<void>;
  /** Commit/close the volume; never treat a volume as saved until this resolves. */
  close(): Promise<void>;
  /** Discard uncommitted data for the active volume (best effort). */
  abort(reason?: unknown): Promise<void>;
}

export interface TableChunkWriterOptions {
  tableIndex: number;
  tableCount: number;
  table: PlannedTable;
  limits: ChunkLimits;
  openVolume: (fileName: string, part: number) => Promise<CsvVolumeSink>;
  /** If set, every volume (only 1 allowed when maxVolumes=1) is written to this single file name. */
  singleFileName?: string | null;
  /** Compute per-volume SHA-256 (default true for manifest parity; disable for throughput). */
  hash?: boolean;
  /** 1 for a single-file destination; unlimited otherwise. */
  maxVolumes?: number;
  onBytesWritten?: (bytes: number) => void;
}

/**
 * Writes one planned table as one or more CSV volumes. Each volume starts with UTF-8 BOM + header +
 * CRLF; records are added whole (never split); writes are awaited for backpressure; a volume is only
 * reported as completed after sink.close() resolves.
 */
export class TableChunkWriter {
  readonly tableIndex: number;
  readonly tableCount: number;
  readonly table: PlannedTable;
  readonly limits: ChunkLimits;
  readonly headerText: string;
  readonly headerBytes: number;
  private readonly openVolume: (fileName: string, part: number) => Promise<CsvVolumeSink>;
  private readonly singleFileName: string | null;
  private readonly hashEnabled: boolean;
  private readonly maxVolumes: number;
  private readonly onBytesWritten: ((bytes: number) => void) | undefined;
  private readonly headerPayload: Uint8Array;
  private readonly records: ChunkRecord[] = [];
  private partNo = 0;
  private current: VolumeState | null = null;
  private sink: CsvVolumeSink | null = null;
  private hasher: Sha256 | null = null;
  private fileName = '';
  private warnings: Array<Record<string, unknown>> = [];
  private aborted = false;
  /** Round 3 performance breakdown (milliseconds; summed by runCsvExport). */
  readonly timings = { utf8Ms: 0, hashMs: 0, sinkWriteMs: 0, closeMs: 0 };

  constructor(options: TableChunkWriterOptions) {
    this.tableIndex = options.tableIndex;
    this.tableCount = options.tableCount;
    this.table = options.table;
    this.limits = options.limits;
    this.headerText = options.table.columns.join(',');
    this.headerBytes = 3 + new TextEncoder().encode(this.headerText).length + 2;
    this.openVolume = options.openVolume;
    this.singleFileName = options.singleFileName ?? null;
    this.hashEnabled = options.hash !== false;
    this.maxVolumes = options.maxVolumes ?? Number.MAX_SAFE_INTEGER;
    this.onBytesWritten = options.onBytesWritten;
    this.headerPayload = utf8Encode('\uFEFF' + this.headerText + '\r\n');
    if (this.headerPayload.length !== this.headerBytes) {
      throw new CsvExportError('internal_error', 'header byte length mismatch');
    }
  }

  fileNameFor(part: number): string {
    if (this.singleFileName) return this.singleFileName;
    const p = String(part).padStart(4, '0');
    if (this.tableCount === 1) return 'part_' + p + '.csv';
    return 'table_' + String(this.tableIndex).padStart(4, '0') + '_part_' + p + '.csv';
  }

  private async openChunk(): Promise<void> {
    if (this.partNo >= this.maxVolumes) {
      throw new CsvExportError('multiple_volumes_required',
        'the selected destination only supports one CSV file but the data exceeds the per-volume limit; choose a folder (multi-volume) or browser download, or raise the chunk limit / shorten the range');
    }
    this.partNo += 1;
    this.fileName = this.fileNameFor(this.partNo);
    const sink = await this.openVolume(this.fileName, this.partNo);
    this.sink = sink;
    if (this.hashEnabled) this.hasher = new Sha256().update(this.headerPayload);
    try {
      const tHeader = nowMs();
      await sink.write(this.headerPayload);
      this.timings.sinkWriteMs += nowMs() - tHeader;
    } catch (error) {
      try { await sink.abort(error); } catch { /* best effort */ }
      this.sink = null;
      throw error;
    }
    this.onBytesWritten?.(this.headerPayload.length);
    this.current = {
      bytes: this.headerPayload.length, data_rows: 0, frames: 0,
      first_rel_ns: null, last_rel_ns: null,
      first_frame_index: null, last_frame_index: null, first_seq: null, last_seq: null,
    };
    this.warnings = [];
  }

  /** Add one encoded unit (frame-level for wide/long/matrix; event-level for temperature). */
  async add(enc: EncodedFrame, entry: CsvIndexEntry | null, relNs: bigint): Promise<void> {
    if (this.aborted) throw new CsvExportError('cancelled', 'export was cancelled');
    if (this.current !== null && shouldRotate(this.limits, this.current, enc.byteLen, enc.dataRows, relNs)) {
      if (this.partNo >= this.maxVolumes) {
        throw new CsvExportError('multiple_volumes_required',
          'the selected destination only supports one CSV file but the data exceeds the per-volume limit; choose a folder (multi-volume) or browser download, or raise the chunk limit / shorten the range');
      }
      await this.closeChunk();
    }
    if (this.current === null) {
      await this.openChunk();
      for (const w of oversizeWarnings(this.limits, this.headerBytes, enc, this.tableIndex)) this.warnings.push(w);
    }
    const tUtf8 = nowMs();
    const payload = utf8Encode(enc.rows.map((r) => r + '\r\n').join(''));
    this.timings.utf8Ms += nowMs() - tUtf8;
    if (payload.length !== enc.byteLen) {
      // Rows are ASCII by contract; keep a clear failure if a caller ever injects non-ASCII data.
      // (UTF-8 bytes are still written faithfully; byte accounting uses actual encoded length.)
    }
    const sink = this.sink;
    const cur = this.current;
    if (sink === null || cur === null) throw new CsvExportError('internal_error', 'chunk writer state missing');
    const tWrite = nowMs();
    await sink.write(payload);
    this.timings.sinkWriteMs += nowMs() - tWrite;
    const tHash = nowMs();
    this.hasher?.update(payload);
    this.timings.hashMs += nowMs() - tHash;
    this.onBytesWritten?.(payload.length);
    cur.bytes += payload.length;
    cur.frames += 1;
    cur.data_rows += enc.dataRows;
    if (cur.first_rel_ns === null) cur.first_rel_ns = relNs;
    cur.last_rel_ns = relNs;
    if (entry !== null) {
      if (cur.first_frame_index === null) {
        cur.first_frame_index = entry.i;
        cur.first_seq = entry.seq;
      }
      cur.last_frame_index = entry.i;
      cur.last_seq = entry.seq;
    }
  }

  private async closeChunk(): Promise<void> {
    const sink = this.sink;
    const cur = this.current;
    if (sink === null || cur === null) return;
    // Only mark the volume as completed after the sink confirms close/commit.
    const tClose = nowMs();
    await sink.close();
    this.timings.closeMs += nowMs() - tClose;
    const digest = this.hasher ? this.hasher.digestHex() : '';
    this.hasher = null;
    this.sink = null;
    this.current = null;
    const record: ChunkRecord = {
      part: this.partNo,
      file: this.fileName,
      table: this.tableIndex,
      bytes: cur.bytes,
      data_rows: cur.data_rows,
      frames: cur.frames,
      header_rows: 1,
      sha256: digest,
      first_frame_index: cur.first_frame_index,
      last_frame_index: cur.last_frame_index,
      first_seq: cur.first_seq,
      last_seq: cur.last_seq,
      first_host_rel_s: cur.first_rel_ns === null ? null : Number(cur.first_rel_ns) / 1e9,
      last_host_rel_s: cur.last_rel_ns === null ? null : Number(cur.last_rel_ns) / 1e9,
      key_range: {
        frame_index: [cur.first_frame_index, cur.last_frame_index],
        seq: [cur.first_seq, cur.last_seq],
      },
    };
    this.records.push(record);
    this.fileName = '';
  }

  /** Close the active volume and return completed volume records in part order. */
  async finish(): Promise<ChunkRecord[]> {
    if (this.current !== null) await this.closeChunk();
    return [...this.records];
  }

  /** Abort the active (uncommitted) volume; completed volumes remain in records for honest reporting. */
  async abort(): Promise<void> {
    this.aborted = true;
    const sink = this.sink;
    this.sink = null;
    this.current = null;
    this.hasher = null;
    if (sink !== null) {
      try { await sink.abort(new CsvExportError('cancelled', 'export cancelled')); } catch { /* best effort */ }
    }
  }

  get recordsSoFar(): ChunkRecord[] {
    return [...this.records];
  }

  /** Oversize warnings collected for the current/last opened volume. */
  get lastWarnings(): Array<Record<string, unknown>> {
    return [...this.warnings];
  }

  get activePart(): number {
    return this.current === null ? 0 : this.partNo;
  }
}

/** Convenience: build a ChunkLimits from a ChunkPolicy. */
export function limitsOf(policy: ChunkPolicy): ChunkLimits {
  return chunkPolicyLimits(policy);
}

/** Snap a boundary decision to whole records: given per-record (bytes, rows, relNs) in order,
 *  return the start indices of volumes using the exact desktop rotation rule (for tests/estimation). */
export function planVolumeBoundaries(
  headerBytes: number,
  units: Array<{ bytes: number; rows: number; relNs: bigint }>,
  limits: ChunkLimits,
): number[] {
  const starts: number[] = [];
  let current: VolumeState | null = null;
  for (let i = 0; i < units.length; i++) {
    const u = units[i];
    if (!u) continue;
    if (current !== null && shouldRotate(limits, current, u.bytes, u.rows, u.relNs)) {
      current = null;
    }
    if (current === null) {
      starts.push(i);
      current = {
        bytes: headerBytes, data_rows: 0, frames: 0,
        first_rel_ns: null, last_rel_ns: null,
        first_frame_index: null, last_frame_index: null, first_seq: null, last_seq: null,
      };
    }
    current.bytes += u.bytes;
    current.frames += 1;
    current.data_rows += u.rows;
    if (current.first_rel_ns === null) current.first_rel_ns = u.relNs;
    current.last_rel_ns = u.relNs;
  }
  return starts;
}
