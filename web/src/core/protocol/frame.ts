import { crc16 } from './crc';
import {
  ACK_SIZE, FIXED_PAYLOAD, HEADER_SIZE, INFO_MAX_SIZE, INFO_FIXED_SIZE, MAGIC_0, MAGIC_1, MAJOR,
  T_ACK, T_DATA, T_GET_INFO, T_GET_STATUS, T_GET_TEMP, T_INFO, T_PING, T_START, T_START_DIR,
  T_STATUS, T_STOP, T_TEMP, TYPE_NAMES, T_START_PROFILE, T_GET_PROFILE_STATUS
} from './constants';
import { packStartDirPayload, packStartPayload, ProtocolError, type Frame } from './types';
import { packStartProfilePayload } from './profiles';

/** Build a request or response frame; byte layout is struct '<2sBBHHII'. */
export function encodeFrame(frame: Frame): Uint8Array {
  const { kind, sid, seq, us, payload } = frame;
  if (payload.length > 0xffff) throw new ProtocolError('payload exceeds u16 length');
  if (sid < 0 || sid > 0xffff) throw new ProtocolError('sid out of range');
  const total = HEADER_SIZE + payload.length + 2;
  const out = new Uint8Array(total);
  const view = new DataView(out.buffer);
  out[0] = MAGIC_0;
  out[1] = MAGIC_1;
  out[2] = frame.major ?? MAJOR;
  out[3] = kind & 0xff;
  view.setUint16(4, payload.length, true);
  view.setUint16(6, sid & 0xffff, true);
  view.setUint32(8, (seq ?? 0) >>> 0, true);
  view.setUint32(12, (us ?? 0) >>> 0, true);
  out.set(payload, HEADER_SIZE);
  view.setUint16(total - 2, crc16(out, 0, total - 2), true);
  return out;
}

/** Parse exactly one complete frame; throws ProtocolError on any structural problem. */
export function decodeFrame(blob: Uint8Array): Frame {
  if (blob.length < HEADER_SIZE + 2) throw new ProtocolError('frame shorter than header+CRC');
  if (blob[0] !== MAGIC_0 || blob[1] !== MAGIC_1) throw new ProtocolError('bad magic');
  const view = new DataView(blob.buffer, blob.byteOffset, blob.byteLength);
  const major = blob[2]!;
  const kind = blob[3]!;
  const length = view.getUint16(4, true);
  if (major !== MAJOR) throw new ProtocolError('unsupported major');
  if (blob.length !== HEADER_SIZE + length + 2) throw new ProtocolError('length mismatch');
  const expected = crc16(blob, 0, HEADER_SIZE + length);
  const actual = view.getUint16(HEADER_SIZE + length, true);
  if (expected !== actual) throw new ProtocolError('bad CRC');
  return {
    kind,
    sid: view.getUint16(6, true),
    seq: view.getUint32(8, true),
    us: view.getUint32(12, true),
    payload: blob.slice(HEADER_SIZE, HEADER_SIZE + length),
    major
  };
}

export function frameName(kind: number): string {
  return TYPE_NAMES[kind] ?? '0x' + kind.toString(16).padStart(2, '0').toUpperCase();
}

export function frameHex(frame: Frame): string {
  return Array.from(encodeFrame(frame))
    .map((b) => b.toString(16).padStart(2, '0').toUpperCase())
    .join('');
}

/**
 * Per-physical-port byte-stream parser with resynchronisation and counters.
 * 每个物理端口独立的字节流解析器：处理断包、粘包、坏 CRC 重同步，保留跨块魔数。
 */
export class StreamParser {
  private buf = new Uint8Array(0);
  dataLen: number | null;
  badCrc = 0;
  badHeader = 0;
  expired = 0;
  unknown = 0;
  /** Drop unknown valid frames instead of returning them (default true per protocol rule). */
  dropUnknown = true;

  constructor(dataLen: number | null = null) {
    this.dataLen = dataLen;
  }

  setDataLen(length: number | null): void {
    this.dataLen = length;
  }

  reset(): void {
    this.buf = new Uint8Array(0);
    this.badCrc = 0;
    this.badHeader = 0;
    this.expired = 0;
    this.unknown = 0;
  }

  pendingBytes(): number {
    return this.buf.length;
  }

  feed(chunk: Uint8Array | ArrayBuffer | ArrayBufferView): Frame[] {
    const incoming = chunk instanceof Uint8Array ? chunk : new Uint8Array(ArrayBuffer.isView(chunk) ? chunk.buffer.slice(chunk.byteOffset, chunk.byteOffset + chunk.byteLength) : chunk);
    if (incoming.byteLength > 0) {
      if (this.buf.length === 0) {
        this.buf = incoming.slice();
      } else {
        const merged = new Uint8Array(this.buf.length + incoming.length);
        merged.set(this.buf, 0);
        merged.set(incoming, this.buf.length);
        this.buf = merged;
      }
    }
    const out: Frame[] = [];
    const b = this.buf;
    let start = 0;
    while (true) {
      // Locate magic.
      let p = -1;
      for (let i = start; i + 1 < b.length; i++) {
        if (b[i] === MAGIC_0 && b[i + 1] === MAGIC_1) {
          p = i;
          break;
        }
      }
      if (p < 0) {
        // Keep a trailing 0xA5 which may be the first byte of a split magic.
        start = b.length > 0 && b[b.length - 1] === MAGIC_0 ? b.length - 1 : b.length;
        break;
      }
      if (p > start) start = p;
      if (b.length - start < HEADER_SIZE) break;
      const view = new DataView(b.buffer, b.byteOffset + start, b.length - start);
      const major = b[start + 2]!;
      const kind = b[start + 3]!;
      const n = view.getUint16(4, true);
      const sid = view.getUint16(6, true);
      const fixed = FIXED_PAYLOAD[kind];
      let bad = false;
      if (major !== MAJOR) bad = true;
      else if (fixed !== undefined && n !== fixed) bad = true;
      else if (kind === T_INFO && !(n >= INFO_FIXED_SIZE && n <= INFO_MAX_SIZE)) bad = true;
      else if (kind === T_TEMP && !(n >= 5 && n <= INFO_MAX_SIZE)) bad = true;
      else if (kind === T_DATA && (sid === 0 || n === 0 || n % 2 !== 0 || (this.dataLen !== null && n !== this.dataLen))) bad = true;
      if (bad) {
        this.badHeader++;
        start += 1;
        continue;
      }
      const total = n + HEADER_SIZE + 2;
      if (b.length - start < total) break;
      const expected = view.getUint16(HEADER_SIZE + n, true);
      if (crc16(b, start, HEADER_SIZE + n) !== expected) {
        this.badCrc++;
        start += 1;
        continue;
      }
      const frame: Frame = {
        kind,
        sid,
        seq: view.getUint32(8, true),
        us: view.getUint32(12, true),
        payload: b.slice(start + HEADER_SIZE, start + HEADER_SIZE + n),
        major
      };
      const known = fixed !== undefined || kind === T_INFO || kind === T_DATA || kind === T_TEMP;
      if (!known) {
        this.unknown++;
        if (!this.dropUnknown) out.push(frame);
      } else {
        out.push(frame);
      }
      start += total;
    }
    this.buf = start >= b.length ? new Uint8Array(0) : b.slice(start);
    return out;
  }

  /** Timeout path: drop one byte of a stalled partial frame and retry. */
  expire(): Frame[] {
    if (this.buf.length > 0) {
      this.expired++;
      this.buf = this.buf.slice(1);
    }
    return this.feed(new Uint8Array(0));
  }
}

export function buildGetInfo(seq: number, us = 0): Frame {
  return { kind: T_GET_INFO, sid: 0, seq: seq >>> 0, us, payload: new Uint8Array(0) };
}
export function buildStart(seq: number, boot: number, mode: number, single: boolean, fmt: number, mhz: number): Frame {
  return { kind: T_START, sid: 0, seq: seq >>> 0, us: 0, payload: packStartPayload(boot, mode, single, fmt, mhz) };
}
export function buildStartDir(seq: number, boot: number, mode: number, single: boolean, fmt: number, mhz: number, mapId: number, profileId: number, profileRev: number, direction: number): Frame {
  return { kind: T_START_DIR, sid: 0, seq: seq >>> 0, us: 0, payload: packStartDirPayload(boot, mode, single, fmt, mhz, mapId, profileId, profileRev, direction) };
}
export function buildStop(seq: number, sid: number): Frame {
  return { kind: T_STOP, sid, seq: seq >>> 0, us: 0, payload: new Uint8Array(0) };
}
export function buildPing(seq: number, sid: number): Frame {
  return { kind: T_PING, sid, seq: seq >>> 0, us: 0, payload: new Uint8Array(0) };
}
export function buildGetStatus(seq: number): Frame {
  return { kind: T_GET_STATUS, sid: 0, seq: seq >>> 0, us: 0, payload: new Uint8Array(0) };
}
export function buildGetTemp(seq: number): Frame {
  return { kind: T_GET_TEMP, sid: 0, seq: seq >>> 0, us: 0, payload: new Uint8Array(0) };
}
/** Build START_PROFILE 0x08 (sid=0, 12 B <IHBBI>). / 构造 START_PROFILE 请求。 */
export function buildStartProfile(seq: number, boot: number, tableVersion: number, id: number, actualMhz: number): Frame {
  return { kind: T_START_PROFILE, sid: 0, seq: seq >>> 0, us: 0, payload: packStartProfilePayload(boot, tableVersion, id, actualMhz) };
}
/** Build GET_PROFILE_STATUS 0x09 (sid=0, empty payload); response is 0x89. / 构造档状态查询。 */
export function buildGetProfileStatus(seq: number): Frame {
  return { kind: T_GET_PROFILE_STATUS, sid: 0, seq: seq >>> 0, us: 0, payload: new Uint8Array(0) };
}
export function buildAck(seq: number, sid: number, original: number, result: number, mhz = 0, us = 0): Frame {
  return { kind: T_ACK, sid, seq: seq >>> 0, us, payload: new Uint8Array([original & 0xff, result & 0xff, 0, 0, mhz & 0xff, (mhz >>> 8) & 0xff, (mhz >>> 16) & 0xff, (mhz >>> 24) & 0xff]) };
}
export { ACK_SIZE, T_ACK, T_DATA };
