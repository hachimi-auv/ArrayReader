// arrayreader.recording/1 reader/writer, raw protocol DATA frame validation and CSV source adapter.
// 与桌面 recording/1 兼容的四文件录制：manifest.json / frames.bin / index.jsonl / temps.jsonl。
// 原始协议字节逐字节保存（16B 头 + payload + 2B CRC16），索引纳秒时间戳以 bigint 精确保留。
//
// 兼容范围：
//  - Reading: desktop four-file recording directories (as file maps), desktop ZIP archives,
//    and browser recordings written by RecordingWriter (same schema/files).
//  - Writing: browser-friendly in-memory RecordingWriter writes the same four files; manifest/temps/index
//    layout mirrors desktop recorder.py. It is not a disk-thread writer: callers persist chunks/archive
//    themselves (IndexedDB/OPFS/File System Access/ZIP) and should bound memory accordingly.
//  - Not implemented: crash-recovery draft store (recording_store.py state machine / locks / sidecars),
//    decompression of non-store/deflate ZIP methods, ZIP64, encrypted ZIPs, and cross-volume >4 GiB ZIPs.

import { CsvExportError } from '../csv/errors';
import { detectDirection, detectSim, type CsvIndexEntry, type CsvSource, type CsvTempEntry, type CsvTempEvent } from '../csv/source';
import {
  asBigIntOrNull, asSafeIntOrNull, cloneJsonLike, parseJsonBigInts, stringifyJsonBigInts,
} from './json';
import { createZipArchive, extractZipArchive, type CreateZipOptions, type ExtractZipOptions } from './zip';

export const RECORDING_SCHEMA = 'arrayreader.recording/1';
export const RECORDING_CORE_FILES = ['manifest.json', 'frames.bin', 'index.jsonl', 'temps.jsonl'] as const;
export const PROTOCOL_MAGIC_0 = 0xa5;
export const PROTOCOL_MAGIC_1 = 0x5a;
export const PROTOCOL_MAJOR = 1;
export const PROTOCOL_HEADER_SIZE = 16;
export const PROTOCOL_CRC_SIZE = 2;
export const PROTOCOL_DATA_KIND = 0x40;

export class RecordingError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;
  constructor(code: string, message?: string, details: Record<string, unknown> = {}) {
    super(message && message !== code ? code + ': ' + message : code);
    this.name = 'RecordingError';
    this.code = code;
    this.details = details;
  }
}

// ---------------------------------------------------------------------------
// Protocol frame subset (DATA frames + CRC16) | ZH: 协议 DATA 帧与 CRC16
// ---------------------------------------------------------------------------
/** CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF), identical to Python binascii.crc_hqx(data, 0xFFFF). */
export function crc16Ccitt(data: Uint8Array): number {
  let crc = 0xffff;
  for (let i = 0; i < data.length; i++) {
    crc ^= (data[i] ?? 0) << 8;
    for (let b = 0; b < 8; b++) {
      crc = crc & 0x8000 ? ((crc << 1) ^ 0x1021) & 0xffff : (crc << 1) & 0xffff;
    }
  }
  return crc & 0xffff;
}

export interface WireFrame {
  kind: number;
  sid: number;
  seq: number;
  us: number;
  major: number;
  payload: Uint8Array;
  blob: Uint8Array;
}

/** Pack a protocol DATA frame: 16-byte little-endian header + payload + CRC16 little-endian. */
export function packDataFrame(input: { seq: number; us: number; payload: Uint8Array; sid?: number }): Uint8Array {
  const payload = input.payload;
  const total = PROTOCOL_HEADER_SIZE + payload.length + PROTOCOL_CRC_SIZE;
  const out = new Uint8Array(total);
  const view = new DataView(out.buffer);
  out[0] = PROTOCOL_MAGIC_0;
  out[1] = PROTOCOL_MAGIC_1;
  out[2] = PROTOCOL_MAJOR;
  out[3] = PROTOCOL_DATA_KIND;
  view.setUint16(4, payload.length, true);
  view.setUint16(6, (input.sid ?? 1) & 0xffff, true);
  view.setUint32(8, input.seq >>> 0, true);
  view.setUint32(12, input.us >>> 0, true);
  out.set(payload, PROTOCOL_HEADER_SIZE);
  const crc = crc16Ccitt(out.subarray(0, PROTOCOL_HEADER_SIZE + payload.length));
  view.setUint16(PROTOCOL_HEADER_SIZE + payload.length, crc, true);
  return out;
}

/** Little-endian u16 codes -> payload bytes. */
export function codesToPayload(codes: Uint16Array | ArrayLike<number>): Uint8Array {
  const out = new Uint8Array(codes.length * 2);
  const view = new DataView(out.buffer);
  for (let i = 0; i < codes.length; i++) view.setUint16(i * 2, (Number(codes[i]) || 0) & 0xffff, true);
  return out;
}

/** Little-endian payload bytes -> u16 codes copy. */
export function payloadToCodes(payload: Uint8Array): Uint16Array {
  if (payload.length % 2 !== 0) throw new RecordingError('frame_invalid', 'DATA payload length is not even');
  const out = new Uint16Array(payload.length / 2);
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  for (let i = 0; i < out.length; i++) out[i] = view.getUint16(i * 2, true);
  return out;
}

/** Strictly parse one complete wire frame (header + length + CRC). */
export function unpackWireFrame(blob: Uint8Array): WireFrame {
  if (blob.length < PROTOCOL_HEADER_SIZE + PROTOCOL_CRC_SIZE) {
    throw new RecordingError('invalid_frame', 'frame shorter than header+CRC');
  }
  if (blob[0] !== PROTOCOL_MAGIC_0 || blob[1] !== PROTOCOL_MAGIC_1) throw new RecordingError('invalid_frame', 'bad magic');
  const major = blob[2] ?? 0;
  if (major !== PROTOCOL_MAJOR) throw new RecordingError('invalid_frame', 'unsupported major ' + major);
  const kind = blob[3] ?? 0;
  const view = new DataView(blob.buffer, blob.byteOffset, blob.byteLength);
  const n = view.getUint16(4, true);
  if (blob.length !== PROTOCOL_HEADER_SIZE + n + PROTOCOL_CRC_SIZE) {
    throw new RecordingError('invalid_frame', 'length mismatch (header says ' + n + ' payload bytes)');
  }
  const expected = view.getUint16(PROTOCOL_HEADER_SIZE + n, true);
  const actual = crc16Ccitt(blob.subarray(0, PROTOCOL_HEADER_SIZE + n));
  if (actual !== expected) throw new RecordingError('invalid_frame', 'bad CRC (expected ' + expected + ', got ' + actual + ')');
  return {
    kind, sid: view.getUint16(6, true), seq: view.getUint32(8, true), us: view.getUint32(12, true), major,
    payload: blob.subarray(PROTOCOL_HEADER_SIZE, PROTOCOL_HEADER_SIZE + n), blob,
  };
}

// ---------------------------------------------------------------------------
// Archive model | ZH: 归档模型
// ---------------------------------------------------------------------------
export interface RecordingIndexEntry {
  i: number;
  offset: number;
  len: number;
  seq: number;
  us: number;
  recvMonoNs: bigint;
  recvUnixNs: bigint;
}

export interface RecordingTempEvent {
  recvMonoNs: bigint;
  recvUnixNs: bigint;
  frameUs: number;
  boot: number;
  entries: Array<Record<string, unknown>>;
}

export interface RecordingArchive {
  schema: string;
  manifest: Record<string, unknown>;
  frames: Uint8Array;
  index: RecordingIndexEntry[];
  temps: RecordingTempEvent[];
  indexWarnings: Array<Record<string, unknown>>;
  /** Optional store.json provenance (read-only, not required). */
  store: Record<string, unknown> | null;
  /** Optional human name / source label (never stored in the manifest). */
  name?: string;
  sourceKindLabel?: string;
}

export type RecordingFileMap = Record<string, Uint8Array | string>;

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function enc(text: string): Uint8Array {
  return new TextEncoder().encode(text);
}

function dec(bytes: Uint8Array): string {
  return new TextDecoder('utf-8').decode(bytes);
}

function toBig(value: bigint | number, label: string): bigint {
  if (typeof value === 'bigint') return value;
  if (typeof value === 'number' && Number.isFinite(value) && Number.isInteger(value)) return BigInt(value);
  throw new RecordingError('invalid_timestamp', label + ' must be an integer bigint/number');
}

/** Extract rows/cols/data_len from manifest info_by_role (role 1 preferred), like desktop _pick_info. */
export function pickRecordingInfo(manifest: Record<string, unknown>): { info: Record<string, unknown>; rows: number; cols: number; dataLen: number } {
  const infos = isRecord(manifest.info_by_role) ? manifest.info_by_role : {};
  let info: Record<string, unknown> = {};
  const roleOne = infos['1'];
  if (isRecord(roleOne)) {
    info = roleOne;
  } else {
    for (const v of Object.values(infos)) { if (isRecord(v)) { info = v; break; } }
  }
  const rows = Number(info.rows ?? 0);
  const cols = Number(info.cols ?? 0);
  const dataLen = Number(info.data_len ?? (rows * cols * 2));
  if (!(Number.isInteger(rows) && rows > 0 && Number.isInteger(cols) && cols > 0)) {
    throw new RecordingError('unsupported_record', 'manifest info does not describe a valid rows x cols matrix');
  }
  if (dataLen !== 2 * rows * cols) {
    throw new RecordingError('unsupported_record', 'manifest data_len ' + dataLen + ' does not match ' + rows + 'x' + cols + ' matrix (' + rows * cols * 2 + ' bytes)');
  }
  return { info, rows, cols, dataLen };
}

// ---------------------------------------------------------------------------
// JSONL (de)serialization | ZH: 索引/温度 JSONL
// ---------------------------------------------------------------------------
export function serializeIndexEntry(entry: RecordingIndexEntry): string {
  return stringifyJsonBigInts({
    i: entry.i, offset: entry.offset, len: entry.len, seq: entry.seq, us: entry.us >>> 0,
    recv_mono_ns: entry.recvMonoNs, recv_unix_ns: entry.recvUnixNs,
  });
}

export function serializeTempEvent(event: RecordingTempEvent): string {
  return stringifyJsonBigInts({
    recv_mono_ns: event.recvMonoNs,
    recv_unix_ns: event.recvUnixNs,
    frame_us: event.frameUs,
    boot: event.boot,
    entries: event.entries,
  });
}

/**
 * Parse index.jsonl exactly: contiguous i, integer fields, nanosecond timestamps as bigint.
 * A trailing/unparseable line is ignored with a warning (desktop crash-prefix semantics).
 */
export function parseIndexJsonl(text: string): { entries: RecordingIndexEntry[]; warnings: Array<Record<string, unknown>> } {
  const entries: RecordingIndexEntry[] = [];
  const warnings: Array<Record<string, unknown>> = [];
  const lines = text.split(/\r?\n/);
  let ordinal = 0;
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line) continue;
    try {
      const parsed = parseJsonBigInts(line);
      if (!isRecord(parsed)) throw new Error('index line is not a JSON object');
      const i = asSafeIntOrNull(parsed.i ?? ordinal);
      const seq = asSafeIntOrNull(parsed.seq);
      const us = asSafeIntOrNull(parsed.us);
      const offset = asSafeIntOrNull(parsed.offset ?? 0);
      const len = asSafeIntOrNull(parsed.len ?? 0);
      const recvMono = asBigIntOrNull(parsed.recv_mono_ns);
      const recvUnix = asBigIntOrNull(parsed.recv_unix_ns);
      if (i === null || seq === null || us === null || offset === null || len === null || recvMono === null || recvUnix === null) {
        throw new Error('index line missing/invalid required field');
      }
      if (i !== ordinal) throw new Error('index line ' + (ordinal + 1) + ' has i=' + i + ', expected contiguous ordinal ' + ordinal);
      if (offset < 0 || len < 0) throw new Error('index line has negative offset/length');
      entries.push({ i, offset, len, seq, us: us >>> 0, recvMonoNs: recvMono, recvUnixNs: recvUnix });
      ordinal += 1;
    } catch {
      // Trailing partial line after a crash is ignored (desktop RecordingSource semantics).
      warnings.push({ code: 'index_trailing_partial_ignored', line: ordinal + 1 });
      break;
    }
  }
  return { entries, warnings };
}

export function parseTempsJsonl(text: string): RecordingTempEvent[] {
  const events: RecordingTempEvent[] = [];
  for (const rawLine of text.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line) continue;
    let parsed: unknown;
    try { parsed = parseJsonBigInts(line); } catch { break; }
    if (!isRecord(parsed)) continue;
    const entries = Array.isArray(parsed.entries) ? parsed.entries.filter(isRecord) as Array<Record<string, unknown>> : [];
    events.push({
      recvMonoNs: asBigIntOrNull(parsed.recv_mono_ns) ?? 0n,
      recvUnixNs: asBigIntOrNull(parsed.recv_unix_ns) ?? 0n,
      frameUs: asSafeIntOrNull(parsed.frame_us) ?? 0,
      boot: asSafeIntOrNull(parsed.boot) ?? 0,
      entries,
    });
  }
  return events;
}

// ---------------------------------------------------------------------------
// File map handling / reading | ZH: 文件映射读取
// ---------------------------------------------------------------------------
function normalizeFileMap(files: RecordingFileMap): Map<string, Uint8Array> {
  const map = new Map<string, Uint8Array>();
  for (const [rawName, value] of Object.entries(files)) {
    let name = String(rawName).replace(/\\/g, '/').replace(/^\.\/+/g, '');
    if (name.startsWith('/') || /^[A-Za-z]:/.test(name) || name.split('/').includes('..')) {
      throw new RecordingError('unsafe_path', 'recording file path is not allowed: ' + JSON.stringify(rawName));
    }
    const bytes = typeof value === 'string' ? enc(value) : value;
    if (!(bytes instanceof Uint8Array)) throw new RecordingError('invalid_input', 'recording file ' + JSON.stringify(rawName) + ' must be bytes or string');
    map.set(name, bytes);
  }
  // Accept archives/files wrapped in a single top-level folder (e.g. ZIP with recording/manifest.json).
  if (!map.has('manifest.json')) {
    const prefixes = new Set<string>();
    for (const name of map.keys()) {
      if (name.endsWith('/manifest.json')) prefixes.add(name.slice(0, -'manifest.json'.length));
    }
    const valid: string[] = [];
    for (const prefix of prefixes) {
      const needed = ['manifest.json', 'frames.bin', 'index.jsonl'];
      if (needed.every((f) => map.has(prefix + f))) valid.push(prefix);
    }
    if (valid.length === 1) {
      const prefix = valid[0] as string;
      const stripped = new Map<string, Uint8Array>();
      for (const [name, bytes] of map) {
        if (name.startsWith(prefix)) stripped.set(name.slice(prefix.length), bytes);
      }
      return stripped;
    }
  }
  return map;
}

function requireFile(map: Map<string, Uint8Array>, name: string): Uint8Array {
  const bytes = map.get(name);
  if (!bytes) throw new RecordingError('missing_recording_file', 'required recording file missing: ' + name);
  return bytes;
}

export interface ReadRecordingOptions {
  /** Verify every frame's length/CRC/type/payload length at import time (default false; frames are always verified on read). */
  verifyFrames?: boolean;
  /** Allow incomplete/interrupted recordings (manifest status incomplete or incomplete=true). */
  allowIncomplete?: boolean;
  /** Allow manifests that still say status=recording / recovery.in_progress (default false, like desktop). */
  allowInProgress?: boolean;
  /** Optional display name (directory name etc.); never persisted. */
  name?: string;
  /** Optional source label. */
  sourceKindLabel?: string;
}

/** Read a desktop-compatible arrayreader.recording/1 file map (no ZIP unpacking here). */
export function readRecordingArchive(files: RecordingFileMap, options: ReadRecordingOptions = {}): RecordingArchive {
  const map = normalizeFileMap(files);
  const manifestBytes = requireFile(map, 'manifest.json');
  const frames = requireFile(map, 'frames.bin');
  const indexBytes = requireFile(map, 'index.jsonl');
  let manifestRaw: unknown;
  try { manifestRaw = parseJsonBigInts(dec(manifestBytes)); } catch (error) {
    throw new RecordingError('invalid_manifest', 'cannot parse manifest.json: ' + (error instanceof Error ? error.message : String(error)));
  }
  if (!isRecord(manifestRaw)) throw new RecordingError('invalid_manifest', 'manifest.json is not a JSON object');
  const schema = String(manifestRaw.schema ?? '');
  if (schema !== RECORDING_SCHEMA) {
    throw new RecordingError('unsupported_recording_schema', 'unsupported recording schema ' + JSON.stringify(manifestRaw.schema ?? null) + ' (expected ' + RECORDING_SCHEMA + ')');
  }
  const status = String(manifestRaw.status ?? '');
  const recovery = isRecord(manifestRaw.recovery) ? manifestRaw.recovery : {};
  const inProgress = status === 'recording' || Boolean(recovery.in_progress);
  if (inProgress && !options.allowInProgress) {
    throw new RecordingError('recording_in_progress', 'recording is still being written; end recording first or export the current frame');
  }
  const incomplete = status === 'incomplete' || Boolean(manifestRaw.incomplete);
  if (incomplete && !options.allowIncomplete) {
    throw new RecordingError('record_incomplete_ack_required', 'record is marked incomplete/interrupted; explicit acknowledgement is required');
  }
  const { rows, cols, dataLen } = pickRecordingInfo(manifestRaw);
  const { entries: index, warnings } = parseIndexJsonl(dec(indexBytes));
  const tempsBytes = map.get('temps.jsonl');
  const temps = tempsBytes ? parseTempsJsonl(dec(tempsBytes)) : [];
  for (const entry of index) {
    if (entry.offset + entry.len > frames.length) {
      throw new RecordingError('invalid_index', 'index entry ' + entry.i + ' offset/len exceeds frames.bin length ' + frames.length);
    }
    if (entry.len < PROTOCOL_HEADER_SIZE + PROTOCOL_CRC_SIZE) {
      throw new RecordingError('invalid_index', 'index entry ' + entry.i + ' length ' + entry.len + ' is too small for a frame');
    }
  }
  let store: Record<string, unknown> | null = null;
  const storeBytes = map.get('store.json');
  if (storeBytes) {
    try {
      const parsed = parseJsonBigInts(dec(storeBytes));
      if (isRecord(parsed)) store = parsed;
    } catch { store = null; }
  }
  const archive: RecordingArchive = {
    schema, manifest: manifestRaw, frames, index, temps, indexWarnings: warnings, store,
    name: options.name, sourceKindLabel: options.sourceKindLabel,
  };
  if (options.verifyFrames) {
    const report = verifyRecordingArchive(archive);
    if (!report.ok) {
      throw new RecordingError('frame_invalid', 'recording contains ' + report.bad.length + ' invalid frame(s)', { bad: report.bad, index_rows: index.length, rows, cols, data_len: dataLen });
    }
  }
  return archive;
}

/** Verify all index entries/frames (length, magic, major, CRC, DATA kind, payload matrix length). */
export function verifyRecordingArchive(archive: RecordingArchive): {
  ok: boolean; frames: number; index_rows: number; bad: Array<{ i: number; error: string }>;
} {
  const { dataLen } = pickRecordingInfo(archive.manifest);
  const bad: Array<{ i: number; error: string }> = [];
  for (const entry of archive.index) {
    try {
      if (entry.offset + entry.len > archive.frames.length) throw new Error('offset/len outside frames.bin');
      const blob = archive.frames.subarray(entry.offset, entry.offset + entry.len);
      const frame = unpackWireFrame(blob);
      if (frame.kind !== PROTOCOL_DATA_KIND) throw new Error('not a DATA frame (kind=0x' + frame.kind.toString(16) + ')');
      if (frame.payload.length !== dataLen) throw new Error('payload length ' + frame.payload.length + ' != matrix ' + dataLen);
    } catch (error) {
      bad.push({ i: entry.i, error: error instanceof Error ? error.message : String(error) });
    }
  }
  return { ok: bad.length === 0, frames: archive.index.length, index_rows: archive.index.length, bad };
}

export interface ReadRecordingZipOptions extends ExtractZipOptions, ReadRecordingOptions {}

/** Safely extract a ZIP of a recording and read it as arrayreader.recording/1 (guards apply). */
export function readRecordingZip(zipBytes: Uint8Array, options: ReadRecordingZipOptions = {}): RecordingArchive {
  const extracted = extractZipArchive(zipBytes, options);
  const archive = readRecordingArchive(extracted, options);
  if (options.verifyFrames !== false) {
    const report = verifyRecordingArchive(archive);
    if (!report.ok) {
      throw new RecordingError('frame_invalid', 'recording archive contains ' + report.bad.length + ' invalid frame(s)', { bad: report.bad });
    }
  }
  return archive;
}

// ---------------------------------------------------------------------------
// Writing (browser-compatible) | ZH: 写入器
// ---------------------------------------------------------------------------
export interface RecordingContext {
  app_version?: string | null;
  board?: Record<string, unknown>;
  session?: Record<string, unknown>;
  info_by_role?: Record<string, unknown>;
  calibration?: unknown;
  wiring?: unknown;
  sensor_context?: unknown;
  sensor_profile?: unknown;
  components?: unknown;
  [key: string]: unknown;
}

export interface RecordingWriterOptions {
  /** Explicit created_utc (default now UTC seconds). */
  createdUtc?: string;
  /** Injectable wall clock (ms) for created/ended timestamps; tests pass fixed value. */
  now?: () => number;
}

export interface RecordingAddFrameInput {
  seq: number;
  us: number;
  /** Raw R16 payload bytes (little-endian u16 codes), 2*rows*cols bytes. */
  payload: Uint8Array;
  sid?: number;
}

export interface RecordingAddBlobInput {
  /** Complete wire frame exactly as received (16B header + payload + CRC16); validated, stored verbatim. */
  blob: Uint8Array;
}

export interface RecordingWriterCounters {
  gaps?: number;
  duplicates?: number;
  stale?: number;
}

/**
 * Browser recording writer for arrayreader.recording/1. Produces manifest.json / frames.bin /
 * index.jsonl / temps.jsonl content in memory (and archiveToFiles()/archiveToZip()).
 * It is intentionally synchronous (no disk thread) and validates frames as they are added.
 * For long recordings persist chunks to OPFS/IndexedDB regularly and bound memory in the caller.
 */
export class RecordingWriter {
  readonly context: RecordingContext;
  private readonly manifest: Record<string, unknown>;
  private readonly chunks: Uint8Array[] = [];
  private readonly index: RecordingIndexEntry[] = [];
  private readonly temps: RecordingTempEvent[] = [];
  private readonly expectedDataLen: number | null;
  private readonly now: () => number;
  private offset = 0;
  private frameCount = 0;
  private totalBytes = 0;
  private closed = false;
  private archive: RecordingArchive | null = null;

  constructor(context: RecordingContext = {}, options: RecordingWriterOptions = {}) {
    this.context = context ?? {};
    this.now = options.now ?? (() => Date.now());
    const createdUtc = options.createdUtc ?? new Date(this.now()).toISOString().replace(/\.\d{3}Z$/, 'Z');
    const infoByRole = isRecord(this.context.info_by_role) ? cloneJsonLike(this.context.info_by_role) : {};
    let expected: number | null = null;
    try {
      const picked = pickRecordingInfo({ info_by_role: infoByRole });
      expected = picked.dataLen;
    } catch { expected = null; }
    this.expectedDataLen = expected;
    this.manifest = {
      schema: RECORDING_SCHEMA,
      status: 'recording',
      created_utc: createdUtc,
      app_version: this.context.app_version ?? null,
      board: cloneJsonLike(this.context.board ?? {}),
      session: cloneJsonLike(this.context.session ?? {}),
      info_by_role: infoByRole,
      calibration: this.context.calibration === undefined ? null : cloneJsonLike(this.context.calibration),
      wiring: this.context.wiring === undefined ? null : cloneJsonLike(this.context.wiring),
      sensor_context: this.context.sensor_context === undefined ? null : cloneJsonLike(this.context.sensor_context),
      sensor_profile: this.context.sensor_profile === undefined ? null : cloneJsonLike(this.context.sensor_profile),
      components: this.context.components === undefined ? null : cloneJsonLike(this.context.components),
      time_base: { host: 'monotonic_ns', device: 'microseconds_u32_wrapping' },
      counts: { frames: 0, gaps: 0, duplicates: 0, stale: 0, bad_crc: 0, temp_events: 0, index_rows: 0, data_frames: 0 },
      files: { frames: 'frames.bin', index: 'index.jsonl', temps: 'temps.jsonl' },
      recovery: { in_progress: true },
      end_reason: null,
      ended_utc: null,
    };
  }

  get isClosed(): boolean {
    return this.closed;
  }

  get frameCountValue(): number {
    return this.frameCount;
  }

  get tempEventCount(): number {
    return this.temps.length;
  }

  get bytesWritten(): number {
    return this.totalBytes;
  }

  /**
   * Add one raw DATA frame. Either pass seq/us/payload (packed with the protocol header+CRC) or a
   * complete wire blob (stored verbatim after strict CRC/length/type validation). Returns the index
   * entry, or null when the writer was already finalized.
   */
  addFrame(input: RecordingAddFrameInput | RecordingAddBlobInput, recvMonoNs: bigint | number, recvUnixNs: bigint | number, counters: RecordingWriterCounters = {}): RecordingIndexEntry | null {
    if (this.closed) return null;
    const mono = toBig(recvMonoNs, 'recvMonoNs');
    const unix = toBig(recvUnixNs, 'recvUnixNs');
    let blob: Uint8Array;
    let seq: number;
    let us: number;
    if ('blob' in input) {
      blob = input.blob;
      const frame = unpackWireFrame(blob);
      if (frame.kind !== PROTOCOL_DATA_KIND) throw new RecordingError('frame_invalid', 'frame kind 0x' + frame.kind.toString(16) + ' is not DATA');
      seq = frame.seq;
      us = frame.us;
      if (this.expectedDataLen !== null && frame.payload.length !== this.expectedDataLen) {
        throw new RecordingError('frame_invalid', 'payload length ' + frame.payload.length + ' != matrix ' + this.expectedDataLen);
      }
      blob = blob.slice();
    } else {
      const payload = input.payload;
      if (!(payload instanceof Uint8Array) || payload.length % 2 !== 0) {
        throw new RecordingError('frame_invalid', 'payload must be little-endian u16 bytes (even length)');
      }
      if (this.expectedDataLen !== null && payload.length !== this.expectedDataLen) {
        throw new RecordingError('frame_invalid', 'payload length ' + payload.length + ' != matrix ' + this.expectedDataLen);
      }
      seq = input.seq >>> 0;
      us = input.us >>> 0;
      blob = packDataFrame({ seq, us, payload, sid: input.sid });
    }
    const rec: RecordingIndexEntry = {
      i: this.frameCount, offset: this.offset, len: blob.length, seq, us,
      recvMonoNs: mono, recvUnixNs: unix,
    };
    this.chunks.push(blob);
    this.index.push(rec);
    this.offset += blob.length;
    this.totalBytes += blob.length;
    this.frameCount += 1;
    const counts = this.manifest.counts as Record<string, number>;
    counts.frames = this.frameCount;
    counts.data_frames = this.frameCount;
    counts.gaps = (counts.gaps ?? 0) + Math.trunc(counters.gaps ?? 0);
    counts.duplicates = (counts.duplicates ?? 0) + Math.trunc(counters.duplicates ?? 0);
    counts.stale = (counts.stale ?? 0) + Math.trunc(counters.stale ?? 0);
    return rec;
  }

  /** Add one temperature event (independent stream; never repeated per pixel). */
  addTempEvent(event: { recvMonoNs: bigint | number; recvUnixNs: bigint | number; frameUs?: number; boot?: number; entries: Array<Record<string, unknown>> }): RecordingTempEvent | null {
    if (this.closed) return null;
    const normalized: RecordingTempEvent = {
      recvMonoNs: toBig(event.recvMonoNs, 'recvMonoNs'),
      recvUnixNs: toBig(event.recvUnixNs, 'recvUnixNs'),
      frameUs: Math.trunc(Number(event.frameUs ?? 0)) || 0,
      boot: Math.trunc(Number(event.boot ?? 0)) || 0,
      entries: Array.isArray(event.entries) ? cloneJsonLike(event.entries) : [],
    };
    this.temps.push(normalized);
    const counts = this.manifest.counts as Record<string, number>;
    counts.temp_events = this.temps.length;
    return normalized;
  }

  /** Flush/finalize like desktop RecordingWriter.close(reason): complete manifest + integrity block. */
  finalize(reason = '', options: { endedUtc?: string } = {}): RecordingArchive {
    if (this.archive !== null) return this.archive;
    this.closed = true;
    const counts = this.manifest.counts as Record<string, number>;
    counts.frames = this.frameCount;
    counts.data_frames = this.frameCount;
    counts.index_rows = this.index.length;
    counts.index_lines = this.index.length;
    this.manifest.integrity = {
      index_matches: this.index.length === this.frameCount,
      ok: this.index.length === this.frameCount,
      frames: this.frameCount,
      index_rows: this.index.length,
      crc_checked_on_read: true,
    };
    this.manifest.status = 'complete';
    this.manifest.end_reason = reason;
    this.manifest.ended_utc = options.endedUtc ?? new Date(this.now()).toISOString().replace(/\.\d{3}Z$/, 'Z');
    this.manifest.recovery = { in_progress: false, recoverable_prefix: true };
    let total = 0;
    for (const c of this.chunks) total += c.length;
    const frames = new Uint8Array(total);
    let off = 0;
    for (const c of this.chunks) { frames.set(c, off); off += c.length; }
    this.archive = {
      schema: RECORDING_SCHEMA,
      manifest: cloneJsonLike(this.manifest),
      frames,
      index: this.index.map((e) => ({ ...e })),
      temps: this.temps.map((t) => ({ ...t, entries: cloneJsonLike(t.entries) })),
      indexWarnings: [],
      store: null,
    };
    return this.archive;
  }

  /** Finalize (if needed) and return the four files (manifest.json pretty like desktop; JSONL compact). */
  toFiles(reason = ''): Record<typeof RECORDING_CORE_FILES[number], Uint8Array> {
    return archiveToFiles(this.finalize(reason));
  }
}

/** Serialize an archive to the four desktop-compatible files (manifest indent=1; JSONL compact). */
export function archiveToFiles(archive: RecordingArchive): Record<typeof RECORDING_CORE_FILES[number], Uint8Array> {
  const manifestText = stringifyJsonBigInts(archive.manifest, { indent: 1 });
  const indexText = archive.index.map((e) => serializeIndexEntry(e)).join('\n') + (archive.index.length ? '\n' : '');
  const tempsText = archive.temps.map((t) => serializeTempEvent(t)).join('\n') + (archive.temps.length ? '\n' : '');
  return {
    'manifest.json': enc(manifestText),
    'frames.bin': archive.frames,
    'index.jsonl': enc(indexText),
    'temps.jsonl': enc(tempsText),
  };
}

/** Zip the four recording files (bounded by createZipArchive limits; default 64 MiB input cap). */
export function archiveToZip(archive: RecordingArchive, options: CreateZipOptions = {}): Uint8Array {
  const files = archiveToFiles(archive);
  const map: Record<string, Uint8Array | string> = {};
  for (const [name, bytes] of Object.entries(files)) map[name] = bytes;
  return createZipArchive(map, options);
}

// ---------------------------------------------------------------------------
// CSV source adapter | ZH: CSV 导出源适配
// ---------------------------------------------------------------------------
export interface RecordingCsvSourceOptions {
  name?: string;
  recordId?: string;
  sourceKindLabel?: string;
}

/**
 * Adapt a recording archive to the CSV core CsvSource. Each readCodes() validates the stored wire
 * frame (offset/length, CRC, DATA type, payload matrix length) exactly like desktop read_codes.
 */
export function createRecordingCsvSource(archive: RecordingArchive, options: RecordingCsvSourceOptions = {}): CsvSource {
  const manifest = archive.manifest;
  const { rows, cols, dataLen } = pickRecordingInfo(manifest);
  const board = isRecord(manifest.board) ? manifest.board : {};
  const session = isRecord(manifest.session) ? manifest.session : {};
  const calibration = isRecord(manifest.calibration) ? manifest.calibration : null;
  const counts = isRecord(manifest.counts) ? manifest.counts : {};
  const store = archive.store ?? {};
  const recordId = options.recordId ?? String(store.recording_id ?? manifest.recording_id ?? '');
  const name = options.name ?? archive.name ?? 'recording';
  const sourceKindLabel = options.sourceKindLabel ?? archive.sourceKindLabel ?? 'formal_record';
  const entries: CsvIndexEntry[] = archive.index.map((e) => ({
    i: e.i, seq: e.seq, us: e.us, recvMonoNs: e.recvMonoNs, recvUnixNs: e.recvUnixNs, offset: e.offset, length: e.len,
  }));
  const tempEvents: CsvTempEvent[] = archive.temps.map((ev) => ({
    recvMonoNs: ev.recvMonoNs,
    recvUnixNs: ev.recvUnixNs,
    frameUs: ev.frameUs,
    boot: ev.boot,
    entries: ev.entries.map((raw) => {
      const entry: CsvTempEntry = { ...raw };
      if (typeof entry.value_centi === 'bigint') entry.value_centi = Number(entry.value_centi);
      if (entry.value_centi === undefined) entry.value_centi = null;
      return entry;
    }),
  }));
  const manifestFrames = Number(counts.frames ?? entries.length) || 0;
  return {
    kind: 'formal_record',
    name,
    recordId,
    rows,
    cols,
    dataLen,
    manifest,
    board,
    session,
    calibration,
    direction: detectDirection(session, board),
    sim: detectSim(board, session, manifest),
    incomplete: manifest.status === 'incomplete' || Boolean(manifest.incomplete),
    status: String(manifest.status ?? 'unknown'),
    sourceKindLabel,
    startedUtc: session.started_utc === undefined || session.started_utc === null ? null : String(session.started_utc),
    createdUtc: manifest.created_utc === undefined || manifest.created_utc === null ? null : String(manifest.created_utc),
    endedUtc: manifest.ended_utc === undefined || manifest.ended_utc === null ? null : String(manifest.ended_utc),
    manifestFrames,
    iterEntries(): Iterable<CsvIndexEntry> {
      return entries;
    },
    readCodes(entry: CsvIndexEntry): Uint16Array {
      const start = entry.offset;
      const end = entry.offset + entry.length;
      if (!(start >= 0 && end <= archive.frames.length)) {
        throw new CsvExportError('source_read_failed', 'frame ' + entry.i + ' offset/len is outside frames.bin', { frame_index: entry.i });
      }
      const blob = archive.frames.subarray(start, end);
      let frame;
      try {
        frame = unpackWireFrame(blob);
      } catch (error) {
        throw new CsvExportError('frame_invalid', 'frame ' + entry.i + ' failed CRC/length validation: ' + (error instanceof Error ? error.message : String(error)), { frame_index: entry.i });
      }
      if (frame.kind !== PROTOCOL_DATA_KIND) {
        throw new CsvExportError('frame_invalid', 'frame ' + entry.i + ' is not a DATA frame', { frame_index: entry.i });
      }
      if (frame.payload.length !== dataLen) {
        throw new CsvExportError('frame_invalid', 'frame ' + entry.i + ' payload length ' + frame.payload.length + ' != matrix ' + dataLen, { frame_index: entry.i });
      }
      return payloadToCodes(frame.payload);
    },
    iterTemps(): Iterable<CsvTempEvent> {
      return tempEvents;
    },
    temperatureAvailable(): boolean {
      return tempEvents.length > 0 || Number(counts.temp_events ?? 0) > 0;
    },
  };
}

// ---------------------------------------------------------------------------
// Replay helpers | ZH: 回放辅助
// ---------------------------------------------------------------------------
/** Experiment duration in seconds (last frame receive monotonic time - first), from exact bigint ns. */
export function recordingDurationSeconds(archive: RecordingArchive): number {
  if (archive.index.length === 0) return 0;
  const first = archive.index[0] as RecordingIndexEntry;
  const last = archive.index[archive.index.length - 1] as RecordingIndexEntry;
  return Number(last.recvMonoNs - first.recvMonoNs) / 1e9;
}

/** Relative receive times in seconds (relative to original first frame). */
export function recordingFrameTimesSeconds(archive: RecordingArchive): number[] {
  if (archive.index.length === 0) return [];
  const base = (archive.index[0] as RecordingIndexEntry).recvMonoNs;
  return archive.index.map((e) => Number(e.recvMonoNs - base) / 1e9);
}

/** Latest frame index at or before tSeconds (relative to first frame), -1 when empty. */
export function recordingIndexAtTime(archive: RecordingArchive, tSeconds: number): number {
  if (archive.index.length === 0) return -1;
  const base = (archive.index[0] as RecordingIndexEntry).recvMonoNs;
  const target = base + BigInt(Math.round(tSeconds * 1e9));
  let lo = 0;
  let hi = archive.index.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if ((archive.index[mid] as RecordingIndexEntry).recvMonoNs <= target) lo = mid + 1; else hi = mid;
  }
  return Math.max(0, Math.min(archive.index.length - 1, lo - 1));
}

/** Latest temperature event not after tSeconds (relative to first frame), or null. */
export function recordingTempAt(archive: RecordingArchive, tSeconds: number): RecordingTempEvent | null {
  if (archive.temps.length === 0 || archive.index.length === 0) return null;
  const base = (archive.index[0] as RecordingIndexEntry).recvMonoNs;
  const target = base + BigInt(Math.round(tSeconds * 1e9));
  let best: RecordingTempEvent | null = null;
  for (const ev of archive.temps) {
    if (ev.recvMonoNs <= target) best = ev; else break;
  }
  return best;
}

/** Lightweight summarize (no local paths; safe for UI). */
export function recordingSummary(archive: RecordingArchive): Record<string, unknown> {
  const { rows, cols } = pickRecordingInfo(archive.manifest);
  const counts = isRecord(archive.manifest.counts) ? archive.manifest.counts : {};
  return {
    schema: archive.schema,
    rows, cols,
    frames: archive.index.length,
    temp_events: archive.temps.length,
    duration_s: recordingDurationSeconds(archive),
    status: archive.manifest.status ?? 'unknown',
    incomplete: archive.manifest.status === 'incomplete' || Boolean(archive.manifest.incomplete),
    created_utc: archive.manifest.created_utc ?? null,
    ended_utc: archive.manifest.ended_utc ?? null,
    board: isRecord(archive.manifest.board) ? archive.manifest.board : {},
    session: isRecord(archive.manifest.session) ? archive.manifest.session : {},
    counts,
    bytes: archive.frames.length,
  };
}
