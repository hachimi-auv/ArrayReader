// Protocol-friendly TypeScript structures and payload building/parsing helpers.
import {
  ACK_SIZE, BIDIR_LIMIT_SIZE, BIDIR_META_SIZE, CAP_CONTINUOUS, CAP_SINGLE, DIR_FWD, DIR_REV,
  INFO_FIXED_SIZE, INFO_MAX_SIZE, MAJOR, MAX_U32, MODE_B, MODE_F, MODE_P2, MODEL_SIM, ROLE_UART,
  ROLE_USB, START_DIR_SIZE, START_SIZE, STATUS_SIZE, TEMP_DESC_SIZE, TEMP_ENTRY_SIZE,
  TEMP_HEAD_SIZE, TLV_BIDIR_COLS, TLV_BIDIR_LIMITS, TLV_BIDIR_META, TLV_BIDIR_ROWS, TLV_HARDWARE,
  TLV_MODE_TABLE, TLV_TEMP, TLV_VERSION, T_ACK, T_DATA, T_INFO, T_STATUS, T_TEMP, T_START,
  T_START_DIR, T_GET_INFO, T_GET_STATUS, T_GET_TEMP, T_PING, T_STOP
} from './constants';

export interface Frame {
  kind: number;
  sid: number;
  seq: number;
  us: number;
  payload: Uint8Array;
  major?: number;
}

export interface Tlv {
  tag: number;
  value: Uint8Array;
}

export interface TempDesc {
  sourceId: number;
  kind: number;
  periodMs: number;
}

export interface BidirInfo {
  extVersion: number;
  flags: number;
  portCount: number;
  profileId: number;
  profileRev: number;
  rowsPins: number[];
  colsPins: number[];
  limits: Array<{ mode: number; direction: number; mhz: number }>;
}

/** V1.1 INFO TLV 0x22 identity (12 B: &lt;BBBBHHHH&gt;). / V1.1 身份信息。 */
export interface BoardIdentity {
  format: number;
  target: number;
  observed: number;
  status: number;
  flashKiB: number;
  devId: number;
  revId: number;
  layoutId: number;
}

/** One entry of INFO TLV 0x23 (16 B: &lt;BBBBIII&gt;). / 连续档表条目。 */
export interface ProfileEntry {
  id: number;
  mode: number;
  n: number;
  flags: number;
  actualMhz: number;
  spanUs: number;
  integNs: number;
}

/** Parsed INFO TLV 0x23 profile table. count=0 is a legal empty table. / 合法空表 count=0。 */
export interface ProfileTable {
  format: number;
  count: number;
  version: number;
  entries: ProfileEntry[];
}

/** PROFILE_STATUS 0x89 payload (32 B: &lt;IHBBIIIIII&gt;). / 档诊断状态。 */
export interface ProfileStatus {
  boot: number;
  tableVersion: number;
  id: number;
  n: number;
  actualMhz: number;
  matricesTotal: number;
  discardedGroups: number;
  invalidPoints: number;
  txHighWater: number;
  maxConvertUs: number;
}

/** User-facing acquisition strategy; low-latency keeps the legacy START path. */
/** 采集策略；low-latency 沿用旧 START 路径，其余走 START_PROFILE。 */
export type AcquisitionStrategy = 'precision' | 'low-latency' | 'high-speed' | 'extreme';

export interface Info {
  minor: number;
  role: number;
  model: number;
  uid: Uint8Array;
  uidHex: string;
  uidShort: string;
  boot: number;
  rows: number;
  cols: number;
  fmt: number;
  mapId: number;
  maxAcqMhz: number;
  maxPortMhz: number;
  caps: number;
  dataLen: number;
  tlvs: Tlv[];
  firmwareVersion: string | null;
  hardwareVersion: string | null;
  versionState: 'missing' | 'valid' | 'invalid' | 'duplicate';
  versionProblem: string;
  tempSources: TempDesc[];
  tempProblem: string;
  bidir: BidirInfo | null;
  bidirProblem: string;
  modeTable: Array<{ mode: number; mhz: number }>;
  modeTableProblem: string;
  /** True when any tag 3 TLV exists, even if empty/malformed. / 是否出现过模式表 TLV。 */
  modeTablePresent: boolean;
  /** V1.1 TLV 0x22 identity; null when absent/invalid. / 身份；缺失或无效时为 null。 */
  identity: BoardIdentity | null;
  identityPresent: boolean;
  /** Empty string when absent or valid; reason code when malformed. / 空串=合法。 */
  identityProblem: string;
  /** V1.1 TLV 0x23 profile table; legal empty table has count=0, entries=[]. */
  /** V1.1 连续档表；合法空表 count=0、entries=[]；损坏时 null。 */
  profileTable: ProfileTable | null;
  profileTablePresent: boolean;
  /** Empty string when absent or valid; reason code when malformed. / 空串=合法。 */
  profileTableProblem: string;
  key: string;
}

export interface Ack {
  original: number;
  result: number;
  reserved: number;
  mhz: number;
}

export interface Status {
  boot: number;
  state: number;
  owner: number;
  mode: number;
  fault: number;
  acquired: number;
  sent: number;
  dropTx: number;
  invalidFrame: number;
  adcOverrun: number;
  rxCrcError: number;
  actualMhz: number;
}

export interface TempValue {
  sourceId: number;
  status: number;
  value: number | null;
  sampleUs: number | null;
}

export interface TempPayload {
  boot: number;
  count: number;
  values: TempValue[];
}

export class ProtocolError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'ProtocolError';
  }
}

export function toU8(data: ArrayBuffer | ArrayBufferView | Uint8Array): Uint8Array {
  if (data instanceof Uint8Array) return data;
  if (ArrayBuffer.isView(data)) return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  return new Uint8Array(data);
}

export function concatBytes(parts: Uint8Array[]): Uint8Array {
  const total = parts.reduce((n, p) => n + p.length, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const part of parts) {
    out.set(part, offset);
    offset += part.length;
  }
  return out;
}

export function tlvBytes(tag: number, value: Uint8Array): Uint8Array {
  if (!Number.isInteger(tag) || tag < 0 || tag > 255) throw new ProtocolError('TLV tag out of range');
  if (value.length > 255) throw new ProtocolError('TLV value too long');
  const out = new Uint8Array(value.length + 2);
  out[0] = tag;
  out[1] = value.length;
  out.set(value, 2);
  return out;
}

export function packStartPayload(boot: number, mode: number, single: boolean, fmt: number, mhz: number): Uint8Array {
  const out = new Uint8Array(START_SIZE);
  const view = new DataView(out.buffer);
  view.setUint32(0, boot >>> 0, true);
  out[4] = mode & 0xff;
  out[5] = single ? 1 : 0;
  view.setUint16(6, fmt & 0xffff, true);
  view.setUint32(8, mhz >>> 0, true);
  return out;
}

export function packStartDirPayload(boot: number, mode: number, single: boolean, fmt: number, mhz: number, mapId: number, profileId: number, profileRev: number, direction: number): Uint8Array {
  const out = new Uint8Array(START_DIR_SIZE);
  const view = new DataView(out.buffer);
  view.setUint32(0, boot >>> 0, true);
  out[4] = mode & 0xff;
  out[5] = single ? 1 : 0;
  view.setUint16(6, fmt & 0xffff, true);
  view.setUint32(8, mhz >>> 0, true);
  view.setUint16(12, mapId & 0xffff, true);
  view.setUint16(14, profileId & 0xffff, true);
  // struct '<IBBHIHHIB3x': profile_rev is u32 at offset 16, direction at offset 20.
  view.setUint32(16, profileRev >>> 0, true);
  out[20] = direction & 0xff;
  // bytes 21..23 reserved zero
  return out;
}

export function packAckPayload(original: number, result: number, mhz = 0, reserved = 0): Uint8Array {
  const out = new Uint8Array(ACK_SIZE);
  const view = new DataView(out.buffer);
  out[0] = original & 0xff;
  out[1] = result & 0xff;
  view.setUint16(2, reserved & 0xffff, true);
  view.setUint32(4, mhz >>> 0, true);
  return out;
}

export function packStatusPayload(s: Omit<Status, 'acquired' | 'sent' | 'dropTx' | 'invalidFrame' | 'adcOverrun' | 'rxCrcError' | 'actualMhz'> & Partial<Status>): Uint8Array {
  const out = new Uint8Array(STATUS_SIZE);
  const view = new DataView(out.buffer);
  view.setUint32(0, (s.boot ?? 0) >>> 0, true);
  out[4] = s.state & 0xff;
  out[5] = s.owner & 0xff;
  out[6] = s.mode & 0xff;
  out[7] = s.fault & 0xff;
  view.setUint32(8, (s.acquired ?? 0) >>> 0, true);
  view.setUint32(12, (s.sent ?? 0) >>> 0, true);
  view.setUint32(16, (s.dropTx ?? 0) >>> 0, true);
  view.setUint32(20, (s.invalidFrame ?? 0) >>> 0, true);
  view.setUint32(24, (s.adcOverrun ?? 0) >>> 0, true);
  view.setUint32(28, (s.rxCrcError ?? 0) >>> 0, true);
  view.setUint32(32, (s.actualMhz ?? 0) >>> 0, true);
  return out;
}

export function packTempPayload(boot: number, count: number, values: Array<{ sourceId: number; status: number; value: number; sampleUs: number }>): Uint8Array {
  const out = new Uint8Array(TEMP_HEAD_SIZE + values.length * TEMP_ENTRY_SIZE);
  const view = new DataView(out.buffer);
  view.setUint32(0, boot >>> 0, true);
  out[4] = count & 0xff;
  let pos = TEMP_HEAD_SIZE;
  for (const item of values) {
    out[pos] = item.sourceId & 0xff;
    out[pos + 1] = item.status & 0xff;
    view.setInt16(pos + 2, item.value | 0, true);
    view.setUint32(pos + 4, item.sampleUs >>> 0, true);
    pos += TEMP_ENTRY_SIZE;
  }
  return out;
}

export function packTempDescPayload(sources: TempDesc[]): Uint8Array {
  const out = new Uint8Array(1 + sources.length * TEMP_DESC_SIZE);
  out[0] = 1;
  let pos = 1;
  for (const d of sources) {
    out[pos] = d.sourceId & 0xff;
    out[pos + 1] = d.kind & 0xff;
    new DataView(out.buffer).setUint16(pos + 2, d.periodMs & 0xffff, true);
    pos += TEMP_DESC_SIZE;
  }
  return out;
}

export interface InfoBuildOptions {
  minor: number;
  role: number;
  model: number;
  uid: Uint8Array;
  boot: number;
  rows: number;
  cols: number;
  fmt: number;
  mapId: number;
  maxAcqMhz: number;
  maxPortMhz: number;
  caps: number;
  tlvs?: Array<{ tag: number; value: Uint8Array }>;
}

export function packInfoPayload(info: InfoBuildOptions): Uint8Array {
  if (info.uid.length !== 12) throw new ProtocolError('UID must be 12 bytes');
  const base = new Uint8Array(INFO_FIXED_SIZE);
  const view = new DataView(base.buffer);
  base[0] = info.minor & 0xff;
  base[1] = info.role & 0xff;
  view.setUint16(2, info.model & 0xffff, true);
  base.set(info.uid, 4);
  view.setUint32(16, info.boot >>> 0, true);
  view.setUint16(20, info.rows & 0xffff, true);
  view.setUint16(22, info.cols & 0xffff, true);
  view.setUint16(24, info.fmt & 0xffff, true);
  view.setUint16(26, info.mapId & 0xffff, true);
  view.setUint32(28, info.maxAcqMhz >>> 0, true);
  view.setUint32(32, info.maxPortMhz >>> 0, true);
  view.setUint32(36, info.caps >>> 0, true);
  const extra = (info.tlvs ?? []).map((t) => tlvBytes(t.tag, t.value));
  return concatBytes([base, ...extra]);
}

export function packBidirMeta(flags: number, portCount: number, profileId: number, profileRev: number): Uint8Array {
  const out = new Uint8Array(BIDIR_META_SIZE);
  const view = new DataView(out.buffer);
  out[0] = 1;
  out[1] = flags & 0xff;
  view.setUint16(2, portCount & 0xffff, true);
  view.setUint16(4, profileId & 0xffff, true);
  // struct '<BBHHI': profile_rev is u32 at offset 6.
  view.setUint32(6, profileRev >>> 0, true);
  return out;
}

export function packBidirLimits(limits: Array<{ mode: number; direction: number; mhz: number }>): Uint8Array {
  const out = new Uint8Array(limits.length * BIDIR_LIMIT_SIZE);
  const view = new DataView(out.buffer);
  limits.forEach((item, i) => {
    const pos = i * BIDIR_LIMIT_SIZE;
    out[pos] = item.mode & 0xff;
    out[pos + 1] = item.direction & 0xff;
    view.setUint32(pos + 2, item.mhz >>> 0, true);
  });
  return out;
}

export function packPins(pins: number[]): Uint8Array {
  const out = new Uint8Array(pins.length * 2);
  const view = new DataView(out.buffer);
  pins.forEach((p, i) => view.setUint16(i * 2, p & 0xffff, true));
  return out;
}

// Re-exported for convenience in builders / tests.
export {
  T_ACK, T_DATA, T_INFO, T_STATUS, T_TEMP, T_START, T_START_DIR, T_GET_INFO, T_GET_STATUS,
  T_GET_TEMP, T_PING, T_STOP, CAP_SINGLE, CAP_CONTINUOUS, DIR_FWD, DIR_REV, MAJOR,
  INFO_FIXED_SIZE, INFO_MAX_SIZE, MODEL_SIM, MODE_B, MODE_F, MODE_P2, ROLE_UART, ROLE_USB,
  TLV_BIDIR_COLS, TLV_BIDIR_LIMITS, TLV_BIDIR_META, TLV_BIDIR_ROWS, TLV_HARDWARE,
  TLV_MODE_TABLE, TLV_TEMP, TLV_VERSION, MAX_U32
};
