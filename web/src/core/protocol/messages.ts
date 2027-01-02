import {
  ACK_SIZE, DIR_FWD, DIR_REV, INFO_FIXED_SIZE, MODE_B, MODE_F, MODE_P2, MODEL_SIM, ROLE_UART,
  ROLE_USB, START_DIR_SIZE, START_PROFILE_SIZE, START_SIZE, STATUS_SIZE, PROFILE_STATUS_SIZE, TEMP_DESC_SIZE, TEMP_ENTRY_SIZE,
  TEMP_HEAD_SIZE, TLV_BIDIR_COLS, TLV_BIDIR_LIMITS, TLV_BIDIR_META, TLV_BIDIR_ROWS, TLV_HARDWARE,
  TLV_MODE_TABLE, TLV_TEMP, TLV_VERSION, T_ACK, T_DATA, T_INFO, T_STATUS, T_TEMP, T_START,
  T_START_DIR, T_PROFILE_STATUS
} from './constants';
import {
  ProtocolError, type Ack, type BidirInfo, type Frame, type Info, type ProfileStatus, type Status, type TempDesc,
  type TempPayload, type TempValue, type Tlv
} from './types';
import { decodeFrame, encodeFrame } from './frame';
import { parseIdentityTlv, parseProfileTableTlv } from './profiles';

const decoderFatal = new TextDecoder('utf-8', { fatal: true });

function decodeText(raw: Uint8Array): string | null {
  if (raw.length < 1 || raw.length > 64) return null;
  try {
    const text = decoderFatal.decode(raw);
    if (text.trim() !== text) return null;
    // Python str.isprintable(): disallow control chars and line separators.
    if (/[\u0000-\u001f\u007f-\u009f\u2028\u2029]/.test(text)) return null;
    return text;
  } catch {
    return null;
  }
}

function delta32(newValue: number, oldValue: number): number {
  return (newValue - oldValue) >>> 0;
}

function parseSemver(text: string): boolean {
  return /^\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?$/.test(text);
}

function parseTempTlv(infoMinor: number, tlvs: Tlv[]): { sources: TempDesc[]; problem: string } {
  const values = tlvs.filter((t) => t.tag === TLV_TEMP).map((t) => t.value);
  if (values.length === 0) return { sources: [], problem: '' };
  if (infoMinor < 1) return { sources: [], problem: 'temperature TLV requires INFO minor >= 1' };
  if (values.length !== 1) return { sources: [], problem: 'duplicate temperature TLV' };
  const v = values[0]!;
  if (v.length < 5 || v.length > 65 || v[0] !== 1 || (v.length - 1) % TEMP_DESC_SIZE !== 0) {
    return { sources: [], problem: 'malformed temperature TLV' };
  }
  const out: TempDesc[] = [];
  const seen = new Set<number>();
  const view = new DataView(v.buffer, v.byteOffset, v.byteLength);
  for (let i = 1; i < v.length; i += TEMP_DESC_SIZE) {
    const sourceId = v[i]!;
    const kind = v[i + 1]!;
    const periodMs = view.getUint16(i + 2, true);
    if (sourceId === 0 || seen.has(sourceId) || periodMs < 100 || periodMs > 60000) {
      return { sources: [], problem: 'invalid temperature source descriptor' };
    }
    seen.add(sourceId);
    out.push({ sourceId, kind, periodMs });
  }
  return { sources: out, problem: '' };
}

function parseBidir(infoMinor: number, tlvs: Tlv[], rows: number, cols: number, model: number): { bidir: BidirInfo | null; problem: string } {
  const tags = [TLV_BIDIR_META, TLV_BIDIR_ROWS, TLV_BIDIR_COLS, TLV_BIDIR_LIMITS] as const;
  const present = tags.filter((tag) => tlvs.some((t) => t.tag === tag));
  if (present.length === 0) return { bidir: null, problem: '' };
  if (infoMinor < 1) return { bidir: null, problem: 'bidirectional TLVs require INFO minor >= 1' };
  if (model !== MODEL_SIM) return { bidir: null, problem: 'bidirectional draft TLVs only allowed for simulation model 0xFF01' };
  const groups = new Map<number, Uint8Array[]>();
  for (const tag of tags) groups.set(tag, tlvs.filter((t) => t.tag === tag).map((t) => t.value));
  if (tags.some((tag) => groups.get(tag)!.length !== 1)) {
    return { bidir: null, problem: 'each bidirectional TLV must appear exactly once' };
  }
  const meta = groups.get(TLV_BIDIR_META)![0]!;
  if (meta.length !== 10) return { bidir: null, problem: 'bad bidirectional meta length' };
  const mv = new DataView(meta.buffer, meta.byteOffset, meta.byteLength);
  const extVersion = meta[0]!;
  const flags = meta[1]!;
  const portCount = mv.getUint16(2, true);
  const profileId = mv.getUint16(4, true);
  const profileRev = mv.getUint32(6, true);
  if (extVersion !== 1 || ![1, 2, 3].includes(flags) || profileId === 0 || profileRev === 0 || portCount < 1) {
    return { bidir: null, problem: 'invalid bidirectional meta' };
  }
  const rb = groups.get(TLV_BIDIR_ROWS)![0]!;
  const cb = groups.get(TLV_BIDIR_COLS)![0]!;
  if (rb.length !== rows * 2 || cb.length !== cols * 2) return { bidir: null, problem: 'bidirectional pin table size mismatch' };
  const rv = new DataView(rb.buffer, rb.byteOffset, rb.byteLength);
  const cv = new DataView(cb.buffer, cb.byteOffset, cb.byteLength);
  const rowsPins: number[] = [];
  const colsPins: number[] = [];
  for (let i = 0; i < rows; i++) rowsPins.push(rv.getUint16(i * 2, true));
  for (let i = 0; i < cols; i++) colsPins.push(cv.getUint16(i * 2, true));
  const allPins = [...rowsPins, ...colsPins];
  if (allPins.some((p) => p >= portCount) || new Set(allPins).size !== allPins.length) {
    return { bidir: null, problem: 'pin numbers out of range or duplicated' };
  }
  const lim = groups.get(TLV_BIDIR_LIMITS)![0]!;
  if (lim.length === 0 || lim.length % 6 !== 0) return { bidir: null, problem: 'bad bidirectional limits length' };
  const lv = new DataView(lim.buffer, lim.byteOffset, lim.byteLength);
  const limits: BidirInfo['limits'] = [];
  const seen = new Set<string>();
  for (let pos = 0; pos < lim.length; pos += 6) {
    const mode = lim[pos]!;
    const direction = lim[pos + 1]!;
    const mhz = lv.getUint32(pos + 2, true);
    if (mode === 0 || (direction !== DIR_FWD && direction !== DIR_REV) || (flags & direction) === 0) {
      return { bidir: null, problem: 'invalid bidirectional limit entry' };
    }
    const key = mode + ':' + direction;
    if (seen.has(key)) return { bidir: null, problem: 'duplicate bidirectional mode/direction limit' };
    seen.add(key);
    limits.push({ mode, direction, mhz });
  }
  return { bidir: { extVersion, flags, portCount, profileId, profileRev, rowsPins, colsPins, limits }, problem: '' };
}

/** Parse and structurally validate INFO, including TLVs. */
export function parseInfo(frame: Frame): Info {
  if (frame.kind !== T_INFO || frame.sid !== 0) throw new ProtocolError('not an INFO frame');
  if (frame.payload.length < INFO_FIXED_SIZE || frame.payload.length > 1024) throw new ProtocolError('INFO length');
  const p = frame.payload;
  const view = new DataView(p.buffer, p.byteOffset, p.byteLength);
  const minor = p[0]!;
  const role = p[1]!;
  const model = view.getUint16(2, true);
  const uid = p.slice(4, 16);
  const boot = view.getUint32(16, true);
  const rows = view.getUint16(20, true);
  const cols = view.getUint16(22, true);
  const fmt = view.getUint16(24, true);
  const mapId = view.getUint16(26, true);
  const maxAcqMhz = view.getUint32(28, true);
  const maxPortMhz = view.getUint32(32, true);
  const caps = view.getUint32(36, true);
  if (uid.every((b) => b === 0) || uid.every((b) => b === 0xff)) throw new ProtocolError('invalid UID');
  if (role !== ROLE_USB && role !== ROLE_UART) throw new ProtocolError('invalid role');
  if (boot === 0 || rows === 0 || cols === 0) throw new ProtocolError('zero boot or geometry');
  if (fmt !== 1) throw new ProtocolError('unsupported resistance format');
  if (rows * cols > 32767 || 2 * rows * cols > 0xffff) throw new ProtocolError('matrix too large');
  const tlvs: Tlv[] = [];
  let pos = INFO_FIXED_SIZE;
  while (pos < p.length) {
    if (pos + 2 > p.length) throw new ProtocolError('truncated TLV header');
    const tag = p[pos]!;
    const n = p[pos + 1]!;
    pos += 2;
    if (pos + n > p.length) throw new ProtocolError('truncated TLV value');
    tlvs.push({ tag, value: p.slice(pos, pos + n) });
    pos += n;
  }
  // Version tags (1 = application, 2 = hardware).
  const v1 = tlvs.filter((t) => t.tag === TLV_VERSION).map((t) => t.value);
  const v2 = tlvs.filter((t) => t.tag === TLV_HARDWARE).map((t) => t.value);
  let versionState: Info['versionState'] = 'missing';
  let versionProblem = '';
  let firmwareVersion: string | null = null;
  let hardwareVersion: string | null = null;
  if (v1.length > 0 || v2.length > 0) {
    if (v1.length > 1 || v2.length > 1) {
      versionState = 'duplicate';
      versionProblem = 'duplicate version TLV';
    } else if (v1.length !== 1 || v2.length !== 1) {
      versionState = 'invalid';
      versionProblem = 'both firmware and hardware version TLVs are required';
    } else {
      const appText = decodeText(v1[0]!);
      const hwText = decodeText(v2[0]!);
      if (appText === null || hwText === null) {
        versionState = 'invalid';
        versionProblem = 'version TLV text is invalid';
      } else if (!parseSemver(appText)) {
        versionState = 'invalid';
        versionProblem = 'firmware version is not SemVer';
      } else {
        versionState = 'valid';
        firmwareVersion = appText;
        hardwareVersion = hwText;
      }
    }
  }
  const tempParsed = parseTempTlv(minor, tlvs);
  const bidirParsed = parseBidir(minor, tlvs, rows, cols, model);
  const modeTable: Array<{ mode: number; mhz: number }> = [];
  const modeTablePresent = tlvs.some((t) => t.tag === TLV_MODE_TABLE);
  let modeTableProblem = '';
  for (const raw of tlvs.filter((t) => t.tag === TLV_MODE_TABLE).map((t) => t.value)) {
    if (raw.length % 5 !== 0) {
      modeTable.length = 0;
      modeTableProblem = 'mode table length is not a multiple of 5';
      break;
    }
    const rv = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
    for (let i = 0; i < raw.length; i += 5) {
      const mode = raw[i]!;
      const mhz = rv.getUint32(i + 1, true);
      if (mode !== 0) modeTable.push({ mode, mhz });
    }
  }
  const uidHex = Array.from(uid).map((b) => b.toString(16).padStart(2, '0')).join('').toUpperCase();
  // V1.1 TLVs: unknown tags are skipped by length; 0x22/0x23 are validated independently.
  // V1.1 TLV：未知 tag 按长度跳过；0x22/0x23 独立校验，损坏档表不影响旧 tag3 能力。
  const identityParsed = parseIdentityTlv(tlvs);
  const profileTableParsed = parseProfileTableTlv(tlvs, role, maxAcqMhz, maxPortMhz);
  return {
    minor,
    role,
    model,
    uid,
    uidHex,
    uidShort: uidHex.slice(-4),
    boot,
    rows,
    cols,
    fmt,
    mapId,
    maxAcqMhz,
    maxPortMhz,
    caps,
    dataLen: 2 * rows * cols,
    tlvs,
    firmwareVersion,
    hardwareVersion,
    versionState,
    versionProblem,
    tempSources: tempParsed.sources,
    tempProblem: tempParsed.problem,
    bidir: bidirParsed.bidir,
    bidirProblem: bidirParsed.problem,
    modeTable,
    modeTableProblem,
    modeTablePresent,
    identity: identityParsed.identity,
    identityPresent: identityParsed.present,
    identityProblem: identityParsed.problem,
    profileTable: profileTableParsed.table,
    profileTablePresent: profileTableParsed.present,
    profileTableProblem: profileTableParsed.problem,
    key: model + ':' + uidHex
  };
}

export function parseAckPayload(payload: Uint8Array): Ack {
  if (payload.length !== ACK_SIZE) throw new ProtocolError('ACK size');
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  return {
    original: payload[0]!,
    result: payload[1]!,
    reserved: view.getUint16(2, true),
    mhz: view.getUint32(4, true)
  };
}

export function parseAck(frame: Frame): Ack {
  if (frame.kind !== T_ACK) throw new ProtocolError('not an ACK frame');
  return parseAckPayload(frame.payload);
}

export function parseStatusPayload(payload: Uint8Array): Status {
  if (payload.length !== STATUS_SIZE) throw new ProtocolError('STATUS size');
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  return {
    boot: view.getUint32(0, true),
    state: payload[4]!,
    owner: payload[5]!,
    mode: payload[6]!,
    fault: payload[7]!,
    acquired: view.getUint32(8, true),
    sent: view.getUint32(12, true),
    dropTx: view.getUint32(16, true),
    invalidFrame: view.getUint32(20, true),
    adcOverrun: view.getUint32(24, true),
    rxCrcError: view.getUint32(28, true),
    actualMhz: view.getUint32(32, true)
  };
}

export function parseStatus(frame: Frame): Status {
  if (frame.kind !== T_STATUS) throw new ProtocolError('not a STATUS frame');
  return parseStatusPayload(frame.payload);
}

/** Parse PROFILE_STATUS 0x89 payload (32 B, <IHBBIIIIII>). / 解析 0x89 载荷。 */
export function parseProfileStatusPayload(payload: Uint8Array): ProfileStatus {
  if (payload.length !== PROFILE_STATUS_SIZE) throw new ProtocolError('PROFILE_STATUS size');
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  return {
    boot: view.getUint32(0, true),
    tableVersion: view.getUint16(4, true),
    id: payload[6]!,
    n: payload[7]!,
    actualMhz: view.getUint32(8, true),
    matricesTotal: view.getUint32(12, true),
    discardedGroups: view.getUint32(16, true),
    invalidPoints: view.getUint32(20, true),
    txHighWater: view.getUint32(24, true),
    maxConvertUs: view.getUint32(28, true)
  };
}

/** Parse PROFILE_STATUS 0x89; header sid is the current session sid (0 when idle) and is not rejected. */
/** 解析 0x89；响应头 sid 为当前会话 sid（空闲为 0），不在此处拒绝。 */
export function parseProfileStatus(frame: Frame): ProfileStatus {
  if (frame.kind !== T_PROFILE_STATUS) throw new ProtocolError('not a PROFILE_STATUS frame');
  return parseProfileStatusPayload(frame.payload);
}

/**
 * Parse TEMP with desktop validation: boot/count/order/status, wrap-safe sample age.
 * 温度事件独立解析；不接受未声明的温度源、错误 boot 或重复源。
 */
export function parseTemp(frame: Frame, info: Info, expectedSeq: number, role: number, elapsedUs = 0): TempPayload {
  if (frame.kind !== T_TEMP || frame.sid !== 0 || frame.seq !== expectedSeq) throw new ProtocolError('TEMP frame/seq/sid mismatch');
  if (role !== info.role) throw new ProtocolError('TEMP arrived on the other role');
  if (frame.payload.length < TEMP_HEAD_SIZE) throw new ProtocolError('TEMP length');
  if (info.tempSources.length === 0) throw new ProtocolError('TEMP without a temperature declaration');
  const p = frame.payload;
  const view = new DataView(p.buffer, p.byteOffset, p.byteLength);
  const boot = view.getUint32(0, true);
  const count = p[4]!;
  if (boot !== info.boot) throw new ProtocolError('TEMP boot mismatch');
  if (count !== info.tempSources.length) throw new ProtocolError('TEMP source count mismatch');
  if (p.length !== TEMP_HEAD_SIZE + TEMP_ENTRY_SIZE * count) throw new ProtocolError('TEMP payload length');
  const out: TempValue[] = [];
  const seen = new Set<number>();
  for (let pos = TEMP_HEAD_SIZE; pos < p.length; pos += TEMP_ENTRY_SIZE) {
    const sourceId = p[pos]!;
    const rawStatus = p[pos + 1]!;
    const rawValue = view.getInt16(pos + 2, true);
    const sampleUs = view.getUint32(pos + 4, true);
    const desc = info.tempSources.find((d) => d.sourceId === sourceId);
    if (!desc || seen.has(sourceId)) throw new ProtocolError('unknown or duplicate temperature source');
    seen.add(sourceId);
    if (rawStatus !== 0) {
      out.push({ sourceId, status: rawStatus >= 1 && rawStatus <= 6 ? rawStatus : 3, value: null, sampleUs: null });
      continue;
    }
    const age = delta32(frame.us, sampleUs);
    const limit = Math.max(3_000_000, desc.periodMs * 3000);
    if (age >= 2 ** 31 || age + elapsedUs > limit) {
      out.push({ sourceId, status: 6, value: null, sampleUs: null });
    } else {
      out.push({ sourceId, status: 0, value: rawValue, sampleUs });
    }
  }
  return { boot, count, values: out };
}

export function parseData(frame: Frame, info: Info, expectedSid: number | null = null): Uint16Array {
  if (frame.kind !== T_DATA) throw new ProtocolError('not a DATA frame');
  if (frame.sid === 0) throw new ProtocolError('DATA without session');
  if (expectedSid !== null && frame.sid !== expectedSid) throw new ProtocolError('DATA from another session');
  if (frame.payload.length !== info.dataLen) throw new ProtocolError('DATA length mismatch');
  const count = info.rows * info.cols;
  const out = new Uint16Array(count);
  const view = new DataView(frame.payload.buffer, frame.payload.byteOffset, frame.payload.byteLength);
  for (let i = 0; i < count; i++) out[i] = view.getUint16(i * 2, true);
  return out;
}

export function parseStartPayload(payload: Uint8Array): { boot: number; mode: number; single: boolean; fmt: number; mhz: number } {
  if (payload.length !== START_SIZE) throw new ProtocolError('START size');
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  return { boot: view.getUint32(0, true), mode: payload[4]!, single: payload[5] === 1, fmt: view.getUint16(6, true), mhz: view.getUint32(8, true) };
}

/** Parse START_PROFILE 0x08 payload (12 B, <IHBBI>). / 解析 START_PROFILE 载荷。 */
export function parseStartProfilePayload(payload: Uint8Array): { boot: number; tableVersion: number; id: number; reserved: number; actualMhz: number } {
  if (payload.length !== START_PROFILE_SIZE) throw new ProtocolError('START_PROFILE size');
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  return {
    boot: view.getUint32(0, true),
    tableVersion: view.getUint16(4, true),
    id: payload[6]!,
    reserved: payload[7]!,
    actualMhz: view.getUint32(8, true)
  };
}

export function parseStartDirPayload(payload: Uint8Array): { boot: number; mode: number; single: boolean; fmt: number; mhz: number; mapId: number; profileId: number; profileRev: number; direction: number } {
  if (payload.length !== START_DIR_SIZE) throw new ProtocolError('START_DIR size');
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  return {
    boot: view.getUint32(0, true), mode: payload[4]!, single: payload[5] === 1, fmt: view.getUint16(6, true),
    mhz: view.getUint32(8, true), mapId: view.getUint16(12, true), profileId: view.getUint16(14, true),
    profileRev: view.getUint32(16, true), direction: payload[20]!
  };
}

export { decodeFrame, encodeFrame };
