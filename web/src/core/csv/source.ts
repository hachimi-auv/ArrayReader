// CSV export source contract + frozen current-frame source.
// 导出源接口（录制目录/浏览器录制归档/当前帧快照统一实现）与当前帧深拷贝快照。
// No DOM or Node-only APIs; recording archives implement CsvSource in core/recording.

import { CsvExportError } from './errors';
import { formatIsoUtcNs } from './format';

export interface CsvIndexEntry {
  /** 0-based original frame ordinal in the source record index; never renumbered. */
  i: number;
  seq: number;
  /** Raw 32-bit device microsecond counter (may wrap). */
  us: number;
  /** Host receive monotonic nanoseconds (bigint to preserve >2^53 values). */
  recvMonoNs: bigint;
  /** Host receive Unix wall-clock nanoseconds (bigint). */
  recvUnixNs: bigint;
  offset: number;
  length: number;
}

export interface CsvTempEntry {
  source_id?: unknown;
  kind?: unknown;
  status?: unknown;
  value_centi?: number | null;
  sample_us?: unknown;
  age_us?: unknown;
  last_valid_value_centi?: number | null;
  last_valid_age_us?: unknown;
  [key: string]: unknown;
}

export interface CsvTempEvent {
  recvMonoNs: bigint;
  recvUnixNs: bigint;
  frameUs: number;
  boot: number;
  entries: CsvTempEntry[];
}

export interface CsvSource {
  readonly kind: string;
  readonly name: string;
  readonly recordId: string;
  readonly rows: number;
  readonly cols: number;
  readonly dataLen: number;
  /** Raw recording manifest (or current-frame equivalent); used for mapping/context snapshots. */
  readonly manifest: Record<string, unknown>;
  readonly board: Record<string, unknown>;
  readonly session: Record<string, unknown>;
  readonly calibration: Record<string, unknown> | null;
  readonly direction: 'FWD' | 'REV';
  readonly sim: boolean;
  readonly incomplete: boolean;
  readonly status: string;
  readonly sourceKindLabel: string;
  readonly startedUtc: string | null;
  readonly createdUtc: string | null;
  readonly endedUtc: string | null;
  readonly manifestFrames: number;
  /** Optional injected / adapter mapping; manifest snapshots are also searched. */
  readonly exportMapping?: Record<string, unknown> | null;
  iterEntries(): Iterable<CsvIndexEntry>;
  /** Return row-major u16 codes for the frame; must validate length/CRC/type and not silently mask errors. */
  readCodes(entry: CsvIndexEntry): Uint16Array;
  iterTemps(): Iterable<CsvTempEvent>;
  temperatureAvailable(): boolean;
}

/** Mirror desktop _sim_flag: board/session source sim, model 0xFF01, sim: key, manifest.sim. */
export function detectSim(board: Record<string, unknown>, session: Record<string, unknown>, manifest: Record<string, unknown>): boolean {
  const source = String(board.source ?? session.source ?? '').toLowerCase();
  if (source === 'sim') return true;
  if (Number(board.model) === 0xff01) return true;
  const key = String(board.key ?? '');
  if (key.startsWith('sim:') || String(board.source ?? '') === 'sim') return true;
  return Boolean(manifest.sim);
}

/** Mirror desktop _direction_of: session.direction -> direction_code -> board.direction -> FWD. */
export function detectDirection(session: Record<string, unknown>, board: Record<string, unknown>): 'FWD' | 'REV' {
  const d = String(session.direction ?? '').toUpperCase();
  if (d === 'FWD' || d === 'REV') return d;
  const code = Number(session.direction_code);
  if (code === 2) return 'REV';
  if (code === 1) return 'FWD';
  const bd = String(board.direction ?? '').toUpperCase();
  return bd === 'FWD' || bd === 'REV' ? bd : 'FWD';
}

function cloneCodes(codes: Uint16Array | ArrayLike<number>, expected: number): Uint16Array {
  if (codes.length !== expected) {
    throw new CsvExportError('frame_invalid', 'current frame has ' + codes.length + ' codes, expected ' + expected);
  }
  const out = new Uint16Array(expected);
  for (let i = 0; i < expected; i++) {
    const v = Number(codes[i]);
    if (!Number.isInteger(v) || v < 0 || v > 0xffff) {
      throw new CsvExportError('frame_invalid', 'current frame code ' + String(codes[i]) + ' at index ' + i + ' is not uint16');
    }
    out[i] = v;
  }
  return out;
}

export interface CurrentFrameSourceOptions {
  codes: Uint16Array | ArrayLike<number>;
  rows: number;
  cols: number;
  seq?: number;
  deviceUs?: number;
  recvMonoNs?: bigint | number;
  recvUnixNs?: bigint | number;
  frameIndex?: number;
  direction?: 'FWD' | 'REV' | string;
  board?: Record<string, unknown> | null;
  session?: Record<string, unknown> | null;
  calibration?: Record<string, unknown> | null;
  name?: string;
  recordId?: string;
  capturedUtc?: string;
  sourceKindLabel?: string;
  mapping?: Record<string, unknown> | null;
  /** Optional V1.1 anomaly counters block (snake_case) stored in the frozen manifest. */
  anomalies?: Record<string, unknown> | null;
  /** Optional V1.1 0x89 profile-status snapshot (snake_case) stored in the frozen manifest. */
  profileStatus?: Record<string, unknown> | null;
}

/**
 * Create an immutable "current frame" snapshot source. Codes are deep-copied at construction,
 * so later live updates can never alter an export started from this snapshot. No recording
 * history is required. Mirrors desktop CurrentFrameSource.
 */
export function createCurrentFrameSource(options: CurrentFrameSourceOptions): CsvSource {
  const rows = Math.trunc(Number(options.rows));
  const cols = Math.trunc(Number(options.cols));
  if (!(rows > 0 && cols > 0)) throw new CsvExportError('unsupported_record', 'current frame needs rows/cols > 0');
  const codes = cloneCodes(options.codes, rows * cols);
  const dataLen = 2 * rows * cols;
  const frameIndex = Math.trunc(Number(options.frameIndex ?? 0)) || 0;
  const seq = (Number(options.seq ?? 0) >>> 0);
  const us = (Number(options.deviceUs ?? 0) >>> 0);
  const mono = BigInt(options.recvMonoNs ?? 0);
  const unix = BigInt(options.recvUnixNs ?? mono);
  const board = { ...(options.board ?? {}) };
  const session = { ...(options.session ?? {}) };
  const calibration = options.calibration ? { ...options.calibration } : null;
  const directionRaw = String(options.direction ?? detectDirection(session, board)).toUpperCase();
  const direction: 'FWD' | 'REV' = directionRaw === 'REV' ? 'REV' : directionRaw === 'FWD' ? 'FWD' : detectDirection(session, board);
  const capturedUtc = options.capturedUtc ?? formatIsoUtcNs(unix);
  const name = options.name ?? 'current_frame';
  const recordId = options.recordId ?? '';
  const sourceKindLabel = options.sourceKindLabel ?? 'current_frame';
  const manifest: Record<string, unknown> = {
    schema: 'arrayreader.recording/1',
    status: 'current_frame',
    board,
    session,
    calibration,
    info_by_role: { '1': { rows, cols, data_len: dataLen } },
    counts: { frames: 1, temp_events: 0 },
  };
  if (options.anomalies) manifest.anomalies = { ...options.anomalies };
  if (options.profileStatus) manifest.profile_status = { ...options.profileStatus };
  const entry: CsvIndexEntry = {
    i: frameIndex, seq, us, recvMonoNs: mono, recvUnixNs: unix,
    offset: frameIndex * dataLen, length: dataLen,
  };
  const source: CsvSource = {
    kind: 'current_frame',
    name,
    recordId,
    rows,
    cols,
    dataLen,
    manifest,
    board,
    session,
    calibration,
    direction,
    sim: detectSim(board, session, {}),
    incomplete: false,
    status: 'current_frame',
    sourceKindLabel,
    startedUtc: session.started_utc ? String(session.started_utc) : null,
    createdUtc: capturedUtc,
    endedUtc: capturedUtc,
    manifestFrames: 1,
    exportMapping: options.mapping ?? null,
    iterEntries() {
      return [entry];
    },
    readCodes(e: CsvIndexEntry): Uint16Array {
      if (e.i !== frameIndex) {
        throw new CsvExportError('frame_out_of_range', 'frozen current frame only contains frame ' + frameIndex);
      }
      return codes.slice();
    },
    iterTemps() {
      return [];
    },
    temperatureAvailable() {
      return false;
    },
  };
  return source;
}
