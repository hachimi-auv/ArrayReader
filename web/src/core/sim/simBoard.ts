// Pure V1/V1.1 binary virtual board — not a UI animation.
// 纯协议虚拟板：解析主机真实字节并生成真实响应帧，与实板共用协议编解码器。
import {
  ACK_BAD_ARGUMENT, ACK_BAD_SESSION, ACK_BUSY, ACK_FAULT, ACK_NOT_READY, ACK_OK, ACK_RATE_LIMIT,
  ACK_UNSUPPORTED, CAP_CONTINUOUS, CAP_SINGLE, DIR_FWD, DIR_REV, MODE_B, MODE_F, MODE_P2, MODEL_L1,
  MODEL_SIM, ROLE_USB, TLV_BIDIR_COLS, TLV_BIDIR_LIMITS, TLV_BIDIR_META, TLV_BIDIR_ROWS, TLV_HARDWARE,
  TLV_MODE_TABLE, TLV_TEMP, TLV_VERSION, T_ACK, T_DATA, T_GET_INFO, T_GET_STATUS, T_GET_TEMP, T_INFO,
  T_PING, T_START, T_START_DIR, T_STATUS, T_STOP, T_TEMP, type Ack, type Frame, type Info, type Status,
  type TempDesc
} from '../protocol';
import {
  StreamParser, buildAck, encodeFrame, packAckPayload, packBidirLimits, packBidirMeta, packInfoPayload,
  packPins, packStartDirPayload, packStartPayload, packStatusPayload, packTempDescPayload, packTempPayload,
  packTempPayload as _packTemp, parseStartDirPayload, parseStartPayload, tlvBytes
} from '../protocol';
import { encodeResistance } from '../protocol/r16';
import { sha256Bytes } from '../sensor/sha256';

export const WAVE_REFERENCE_INTERVAL_US = 2000;
export const WAVE_PHASE_STEP = 0.035;
const HEARTBEAT_TIMEOUT_US = 2_000_000;

export interface SimTempDefault {
  status: number;
  value: number;
}

export interface SimBidirOptions {
  flags: number;
  portCount: number;
  profileId: number;
  profileRev: number;
  rowsPins: number[];
  colsPins: number[];
  limits: Array<{ mode: number; direction: number; mhz: number }>;
}

export interface SimBoardOptions {
  model: number;
  uid: Uint8Array;
  rows: number;
  cols: number;
  boot?: number;
  minor?: number;
  fmt?: number;
  mapId?: number;
  appVersion?: string | null;
  hwRevision?: string | null;
  roles?: number[];
  maxAcqMhz?: number;
  maxPortMhz?: number | Record<number, number>;
  caps?: number | Record<number, number>;
  tempSources?: TempDesc[];
  tempDefaults?: Record<number, SimTempDefault>;
  modeTable?: Array<{ mode: number; mhz: number }>;
  bidir?: SimBidirOptions | null;
  pattern?: 'wave' | '24x40' | '2x3';
  nextSid?: number;
  name?: string;
}

export interface SimPort {
  index: number;
  role: number;
  parser: StreamParser;
  out: Uint8Array[];
}

export interface SimBoardStateSnapshot {
  state: 'idle' | 'continuous' | 'single' | 'fault';
  ownerRole: number | null;
  sid: number;
  mode: number;
  direction: number;
  mhz: number;
  acquired: number;
  sent: number;
  dropped: number;
  starts: number;
  stops: number;
  lastStopReason: string;
}

export function uidFromText(text: string): Uint8Array {
  const digest = sha256Bytes(new TextEncoder().encode(text));
  return digest.slice(0, 12);
}

function asPerRole(value: number | Record<number, number> | undefined, roles: number[], fallback: number): Record<number, number> {
  if (typeof value === 'number') return Object.fromEntries(roles.map((r) => [r, value]));
  const out: Record<number, number> = {};
  for (const role of roles) out[role] = value?.[role] ?? fallback;
  return out;
}

function linspace(count: number): number[] {
  if (count <= 1) return [0];
  return Array.from({ length: count }, (_, i) => i / (count - 1));
}

/** Synthetic moving resistance field; matches desktop simulator synth_ohms. */
export function synthOhms(rows: number, cols: number, index: number): Float64Array {
  const out = new Float64Array(rows * cols);
  const ys = linspace(rows);
  const xs = linspace(cols);
  const phase = index * WAVE_PHASE_STEP;
  const cx = 0.35 + 0.12 * Math.sin(phase);
  const cy = 0.55 + 0.08 * Math.cos(phase * 0.6);
  for (let r = 0; r < rows; r++) {
    const yy = ys[r]!;
    for (let c = 0; c < cols; c++) {
      const xx = xs[c]!;
      const base = 9000 + 2800 * Math.sin(2.1 * xx + phase) * Math.cos(1.8 * yy - phase * 0.7);
      const bump = 5200 * Math.exp(-((xx - cx) ** 2 / 0.012 + (yy - cy) ** 2 / 0.02));
      const value = Math.min(60000, Math.max(500, base + bump));
      out[r * cols + c] = value;
    }
  }
  return out;
}

/**
 * One physical virtual board sharing state across its USB1/USB2 ports.
 * 一个虚拟物理板：USB1/USB2 端口共享状态，单一控制权。
 */
export class SimBoard {
  readonly model: number;
  readonly uid: Uint8Array;
  readonly rows: number;
  readonly cols: number;
  readonly name: string;
  boot: number;
  readonly minor: number;
  readonly fmt: number;
  readonly mapId: number;
  readonly appVersion: string | null;
  readonly hwRevision: string | null;
  readonly roles: number[];
  readonly maxAcqMhz: number;
  readonly maxPortMhz: Record<number, number>;
  readonly caps: Record<number, number>;
  readonly tempSources: TempDesc[];
  readonly modeTable: Array<{ mode: number; mhz: number }>;
  readonly bidir: SimBidirOptions | null;
  readonly dataLen: number;
  readonly ports: SimPort[];
  readonly byRole: Map<number, SimPort>;

  state: 'idle' | 'continuous' | 'single' | 'fault' = 'idle';
  ownerIndex: number | null = null;
  sid = 0;
  mode = 0;
  direction = 0;
  mhz = 0;
  single = false;
  nextSidValue: number;
  nextDataUs = 0;
  lastPingUs = 0;
  dataSeq = 0;
  sampleIndex = 0;
  startCount = 0;
  stopCount = 0;
  acquired = 0;
  sent = 0;
  dropTx = 0;
  invalidFrame = 0;
  adcOverrun = 0;
  fault = 0;
  lastStopReason = '';

  private waveOriginUs = 0;
  private singleFramesLeft = 0;
  private pendingAckSid = 0;
  private caches: Map<number, { digest: string; blob: Uint8Array }>[];
  private retiredStarts: Map<number, Uint8Array>[];
  private tempSampleUs: Record<number, number> = {};
  private tempValue: Record<number, number> = {};
  private tempStatus: Record<number, number> = {};
  private pattern: 'wave' | '24x40' | '2x3';
  private fixtureCodes: Uint16Array | null = null;
  private dropNext = 0;
  private clockOriginMs: number;
  private nowUsCache = 0;
  private hasExternalClock = false;
  private pausedClock = false;

  constructor(options: SimBoardOptions) {
    this.model = options.model;
    this.uid = options.uid.slice(0, 12);
    this.rows = options.rows;
    this.cols = options.cols;
    this.name = options.name ?? 'SIM';
    this.boot = options.boot ?? 123;
    this.minor = options.minor ?? 1;
    this.fmt = options.fmt ?? 1;
    this.mapId = options.mapId ?? 1;
    this.appVersion = options.appVersion ?? null;
    this.hwRevision = options.hwRevision ?? null;
    this.roles = options.roles ?? [ROLE_USB];
    this.maxAcqMhz = options.maxAcqMhz ?? 520833;
    this.maxPortMhz = asPerRole(options.maxPortMhz, this.roles, this.maxAcqMhz);
    this.caps = asPerRole(options.caps, this.roles, 7);
    this.tempSources = options.tempSources ?? [];
    this.modeTable = options.modeTable ?? [];
    this.bidir = options.bidir ?? null;
    this.dataLen = 2 * this.rows * this.cols;
    this.nextSidValue = options.nextSid ?? (this.model === MODEL_SIM ? 30 : 8);
    this.pattern = options.pattern ?? 'wave';
    this.clockOriginMs = typeof performance !== 'undefined' ? performance.now() : Date.now();
    this.ports = this.roles.map((role, index) => {
      const parser = new StreamParser(this.dataLen);
      return { index, role, parser, out: [] };
    });
    this.byRole = new Map(this.ports.map((p) => [p.role, p]));
    this.caches = this.ports.map(() => new Map());
    this.retiredStarts = this.ports.map(() => new Map());
    for (const d of this.tempSources) {
      this.tempSampleUs[d.sourceId] = 0;
      const def = options.tempDefaults?.[d.sourceId];
      if (def) {
        this.tempStatus[d.sourceId] = def.status;
        this.tempValue[d.sourceId] = def.value;
      } else {
        this.tempStatus[d.sourceId] = 0;
        this.tempValue[d.sourceId] = d.kind === 1 ? 4230 : 2000;
      }
    }
    if (this.pattern === '24x40') {
      const codes = new Uint16Array(this.rows * this.cols);
      for (let i = 0; i < codes.length; i++) {
        codes[i] = encodeResistance(4000 + 6 * i);
      }
      codes[codes.length - 3] = 0xfffd;
      codes[codes.length - 2] = 0xfffe;
      codes[codes.length - 1] = 0xffff;
      this.fixtureCodes = codes;
    } else if (this.pattern === '2x3') {
      this.fixtureCodes = Uint16Array.from([101, 102, 103, 201, 202, 203]);
    }
  }

  /** Monotonic board microseconds unless an external clock is supplied to poll/feed. */
  nowUs(): number {
    if (this.hasExternalClock) return this.nowUsCache;
    const nowMs = typeof performance !== 'undefined' ? performance.now() : Date.now();
    return Math.max(0, Math.floor((nowMs - this.clockOriginMs) * 1000));
  }

  portIndexFor(role: number): number | null {
    return this.byRole.get(role)?.index ?? null;
  }

  private infoPayloadFor(role: number): Uint8Array {
    const tlvList: Array<{ tag: number; value: Uint8Array }> = [];
    // Unknown test TLV 0x90 comes first, as in the desktop simulator.
    tlvList.push({ tag: 0x90, value: Uint8Array.from([0xaa, 0xbb]) });
    if (this.appVersion) tlvList.push({ tag: TLV_VERSION, value: new TextEncoder().encode(this.appVersion) });
    if (this.hwRevision) tlvList.push({ tag: TLV_HARDWARE, value: new TextEncoder().encode(this.hwRevision) });
    if (this.tempSources.length > 0) tlvList.push({ tag: TLV_TEMP, value: packTempDescPayload(this.tempSources) });
    if (this.modeTable.length > 0) {
      const raw = new Uint8Array(this.modeTable.length * 5);
      const view = new DataView(raw.buffer);
      this.modeTable.forEach((m, i) => {
        raw[i * 5] = m.mode & 0xff;
        view.setUint32(i * 5 + 1, m.mhz >>> 0, true);
      });
      tlvList.push({ tag: TLV_MODE_TABLE, value: raw });
    }
    if (this.bidir) {
      tlvList.push({ tag: TLV_BIDIR_META, value: packBidirMeta(this.bidir.flags, this.bidir.portCount, this.bidir.profileId, this.bidir.profileRev) });
      tlvList.push({ tag: TLV_BIDIR_ROWS, value: packPins(this.bidir.rowsPins) });
      tlvList.push({ tag: TLV_BIDIR_COLS, value: packPins(this.bidir.colsPins) });
      tlvList.push({ tag: TLV_BIDIR_LIMITS, value: packBidirLimits(this.bidir.limits) });
    }
    return packInfoPayload({
      minor: this.minor,
      role,
      model: this.model,
      uid: this.uid,
      boot: this.boot,
      rows: this.rows,
      cols: this.cols,
      fmt: this.fmt,
      mapId: this.mapId,
      maxAcqMhz: this.maxAcqMhz,
      maxPortMhz: this.maxPortMhz[role] ?? 0,
      caps: this.caps[role] ?? 0,
      tlvs: tlvList
    });
  }

  private send(portIndex: number, frame: Frame, now: number): void {
    const copy = { ...frame, us: frame.us ?? now };
    this.ports[portIndex]!.out.push(encodeFrame(copy));
  }

  private ack(portIndex: number, seq: number, original: number, result: number, mhz = 0, sid?: number): Frame {
    const outSid = result === ACK_OK ? (sid ?? this.sid) : this.pendingAckSid;
    return { kind: T_ACK, sid: outSid, seq: seq >>> 0, us: this.nowUsCache, payload: packAckPayload(original, result, mhz, 0) };
  }

  /** Feed bytes received from host on a port, then advance internal timers.
   *  Passing nowUs switches to an external test clock; internal transport traffic must never do that,
   *  otherwise simulated time would freeze at the first request. */
  feed(portIndex: number, data: Uint8Array, nowUs?: number): void {
    const now = nowUs ?? this.nowUs();
    if (nowUs !== undefined) this.hasExternalClock = true;
    this.nowUsCache = now;
    const port = this.ports[portIndex];
    if (!port) return;
    if (data.length > 0) {
      const frames = port.parser.feed(data);
      for (const frame of frames) this.handle(portIndex, frame, now);
    }
    this.pollAt(now);
  }

  /** Convenience: feed and return all bytes the board produced. */
  process(portIndex: number, data: Uint8Array, nowUs?: number): Uint8Array {
    this.feed(portIndex, data, nowUs);
    return this.takeOutput(portIndex);
  }

  takeOutput(portIndex: number): Uint8Array {
    const port = this.ports[portIndex];
    if (!port || port.out.length === 0) return new Uint8Array(0);
    const chunks = port.out;
    port.out = [];
    const total = chunks.reduce((n, c) => n + c.length, 0);
    const out = new Uint8Array(total);
    let offset = 0;
    for (const chunk of chunks) {
      out.set(chunk, offset);
      offset += chunk.length;
    }
    return out;
  }

  private handle(portIndex: number, frame: Frame, now: number): void {
    const port = this.ports[portIndex]!;
    const cache = this.caches[portIndex]!;
    const retired = this.retiredStarts[portIndex]!;
    const requestKinds = [T_GET_INFO, T_GET_STATUS, T_GET_TEMP, T_START, T_START_DIR, T_STOP, T_PING];
    if (requestKinds.includes(frame.kind)) {
      const rec = cache.get(frame.seq);
      if (rec) {
        const digest = frame.kind + ':' + frame.sid + ':' + Array.from(frame.payload).join(',');
        if (rec.digest === digest) {
          port.out.push(rec.blob);
          return;
        }
        this.pendingAckSid = frame.sid;
        this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_BAD_ARGUMENT), now);
        return;
      }
      if ((frame.kind === T_START || frame.kind === T_START_DIR) && retired.has(frame.seq)) {
        port.out.push(retired.get(frame.seq)!);
        return;
      }
    }
    const before = port.out.length;
    this.dispatch(portIndex, frame, now);
    const blob = port.out.length > before ? concat(port.out.slice(before)) : new Uint8Array(0);
    if (requestKinds.includes(frame.kind)) {
      const digest = frame.kind + ':' + frame.sid + ':' + Array.from(frame.payload).join(',');
      cache.set(frame.seq, { digest, blob });
      while (cache.size > 2048) {
        const first = cache.keys().next().value as number | undefined;
        if (first === undefined) break;
        cache.delete(first);
      }
    }
    if (frame.kind === T_START || frame.kind === T_START_DIR) {
      if (blob.length > 17 && blob[3] === T_ACK && blob[17] === ACK_OK) {
        retired.set(frame.seq, blob);
      }
    }
  }

  private dispatch(portIndex: number, frame: Frame, now: number): void {
    const port = this.ports[portIndex]!;
    const kind = frame.kind;
    this.pendingAckSid = frame.sid;
    if (kind === T_GET_INFO) {
      this.send(portIndex, { kind: T_INFO, sid: 0, seq: frame.seq, us: now, payload: this.infoPayloadFor(port.role) }, now);
      return;
    }
    if (kind === T_GET_STATUS) {
      const stateCode = this.state === 'idle' ? 0 : this.state === 'continuous' ? 1 : this.state === 'single' ? 2 : 3;
      const owner = this.ownerIndex === null ? 0 : this.ports[this.ownerIndex]!.role;
      const payload = packStatusPayload({
        boot: this.boot,
        state: stateCode,
        owner,
        mode: this.mode,
        fault: this.fault,
        acquired: this.acquired,
        sent: this.sent,
        dropTx: this.dropTx,
        invalidFrame: this.invalidFrame,
        adcOverrun: this.adcOverrun,
        rxCrcError: port.parser.badCrc,
        actualMhz: this.state === 'idle' ? 0 : this.mhz
      });
      this.send(portIndex, { kind: T_STATUS, sid: frame.sid, seq: frame.seq, us: now, payload }, now);
      return;
    }
    if (kind === T_GET_TEMP) {
      if (this.tempSources.length === 0 || this.minor < 1) return;
      const values = this.tempSources.map((d) => {
        const st = this.tempStatus[d.sourceId] ?? 0;
        const val = st === 0 ? (this.tempValue[d.sourceId] ?? 0) : 0;
        const smp = st === 0 ? (this.tempSampleUs[d.sourceId] ?? 0) : 0;
        return { sourceId: d.sourceId, status: st, value: val, sampleUs: smp };
      });
      this.send(portIndex, { kind: T_TEMP, sid: 0, seq: frame.seq, us: now, payload: packTempPayload(this.boot, this.tempSources.length, values) }, now);
      return;
    }
    if (kind === T_START) {
      if (this.bidir) {
        // Bidirectional draft boards reject the legacy START without direction.
        // 双向草案板拒绝不带方向的旧 START。
        this.pendingAckSid = frame.sid;
        this.send(portIndex, this.ack(portIndex, frame.seq, kind, ACK_UNSUPPORTED), now);
        return;
      }
      this.handleStart(portIndex, frame, now, false);
      return;
    }
    if (kind === T_START_DIR) {
      if (!this.bidir) {
        this.pendingAckSid = frame.sid;
        this.send(portIndex, this.ack(portIndex, frame.seq, kind, ACK_UNSUPPORTED), now);
        return;
      }
      this.handleStart(portIndex, frame, now, true);
      return;
    }
    if (kind === T_PING) {
      this.handlePing(portIndex, frame, now);
      return;
    }
    if (kind === T_STOP) {
      this.handleStop(portIndex, frame, now);
      return;
    }
    // Unknown types and DATA are ignored by the board. / 未知类型和 DATA 被板端忽略。
  }

  private capFor(role: number, mode: number, direction: number | null): number | null {
    if (mode !== MODE_B && mode !== MODE_P2 && mode !== MODE_F) return null;
    if (this.model === MODEL_L1 && mode !== MODE_P2) return null;
    let lim: number;
    if (this.modeTable.length > 0) {
      const entry = this.modeTable.find((m) => m.mode === mode);
      if (!entry || entry.mhz <= 0) return null;
      lim = entry.mhz;
    } else {
      lim = this.model === MODEL_L1 ? this.maxAcqMhz : 10000;
    }
    let cap = Math.min(this.maxAcqMhz, this.maxPortMhz[role] ?? 0, lim);
    if (direction !== null && this.bidir) {
      const entry = this.bidir.limits.find((l) => l.mode === mode && l.direction === direction);
      if (!entry) return null;
      cap = Math.min(cap, entry.mhz);
    }
    return cap;
  }

  private handleStart(portIndex: number, frame: Frame, now: number, withDirection: boolean): void {
    const failSid = frame.sid;
    this.pendingAckSid = failSid;
    let boot: number, mode: number, singleByte: number, fmt: number, mhz: number;
    let mapId: number | null = null, profileId: number | null = null, profileRev: number | null = null, direction = 0;
    try {
      if (!withDirection) {
        const p = parseStartPayload(frame.payload);
        ({ boot, mode, fmt, mhz } = p);
        singleByte = p.single ? 1 : 0;
      } else {
        const p = parseStartDirPayload(frame.payload);
        ({ boot, mode, fmt, mhz, mapId, profileId, profileRev, direction } = p);
        singleByte = p.single ? 1 : 0;
      }
    } catch {
      return;
    }
    if (frame.sid !== 0) {
      this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_BAD_ARGUMENT), now);
      return;
    }
    if (boot !== this.boot) {
      this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_BAD_SESSION), now);
      return;
    }
    if (this.ownerIndex !== null) {
      this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_BUSY), now);
      return;
    }
    if (fmt !== this.fmt) {
      this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_UNSUPPORTED), now);
      return;
    }
    if (withDirection) {
      const b = this.bidir!;
      if (mapId !== this.mapId || profileId !== b.profileId || profileRev !== b.profileRev || ![DIR_FWD, DIR_REV].includes(direction) || (b.flags & direction) === 0) {
        this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_UNSUPPORTED), now);
        return;
      }
    }
    const cap = this.capFor(this.ports[portIndex]!.role, mode, withDirection ? direction : null);
    if (cap === null) {
      this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_UNSUPPORTED), now);
      return;
    }
    const caps = this.caps[this.ports[portIndex]!.role] ?? 0;
    if (singleByte !== 0 && singleByte !== 1) {
      this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_BAD_ARGUMENT), now);
      return;
    }
    const single = singleByte === 1;
    if (single) {
      if (mhz !== 0) {
        this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_BAD_ARGUMENT), now);
        return;
      }
      if ((caps & CAP_SINGLE) === 0) {
        this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_UNSUPPORTED), now);
        return;
      }
    } else {
      if ((caps & CAP_CONTINUOUS) === 0) {
        this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_UNSUPPORTED), now);
        return;
      }
      if (mhz === 0) {
        this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_BAD_ARGUMENT), now);
        return;
      }
      if (mhz > cap) {
        this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_RATE_LIMIT), now);
        return;
      }
    }
    // Accept: allocate next non-zero sid, record session snapshot.
    this.nextSidValue = (this.nextSidValue % 65535) + 1;
    if (this.nextSidValue === 0) this.nextSidValue = 1;
    this.sid = this.nextSidValue;
    this.ownerIndex = portIndex;
    this.mode = mode;
    this.single = single;
    this.mhz = single ? 0 : Math.trunc(mhz);
    this.direction = withDirection ? direction : 0;
    this.state = single ? 'single' : 'continuous';
    this.dataSeq = 0;
    this.sampleIndex = 0;
    this.singleFramesLeft = 0;
    this.waveOriginUs = now;
    this.lastPingUs = now;
    this.startCount++;
    this.pendingAckSid = this.sid;
    this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_OK, this.mhz, this.sid), now);
    const interval = Math.max(1, Math.round(1_000_000_000 / this.mhz));
    this.nextDataUs = single ? now + 1000 : now + interval;
  }

  private handlePing(portIndex: number, frame: Frame, now: number): void {
    this.pendingAckSid = frame.sid;
    if (this.ownerIndex === portIndex && this.sid === frame.sid && frame.sid !== 0 && (this.state === 'continuous' || this.state === 'single')) {
      this.lastPingUs = now;
      this.send(portIndex, this.ack(portIndex, frame.seq, T_PING, ACK_OK, 0, this.sid), now);
    } else {
      this.send(portIndex, this.ack(portIndex, frame.seq, T_PING, ACK_BAD_SESSION), now);
    }
  }

  private handleStop(portIndex: number, frame: Frame, now: number): void {
    this.pendingAckSid = frame.sid;
    if (this.ownerIndex === portIndex && frame.sid === this.sid && frame.sid !== 0) {
      this.lastStopReason = 'host_stop';
      this.stopCount++;
      this.state = 'idle';
      this.ownerIndex = null;
      this.send(portIndex, this.ack(portIndex, frame.seq, T_STOP, ACK_OK, 0, frame.sid), now);
      this.sid = 0;
      this.mode = 0;
      this.mhz = 0;
      this.single = false;
    } else {
      this.send(portIndex, this.ack(portIndex, frame.seq, T_STOP, ACK_BAD_SESSION), now);
    }
  }

  /** Advance timers and emit scheduled DATA frames. Pass nowUs for deterministic tests. */
  poll(nowUs?: number): void {
    const now = nowUs ?? this.nowUs();
    if (nowUs !== undefined) this.hasExternalClock = true;
    this.pollAt(now);
  }

  /** Advance internal timers at an already-resolved timestamp without changing the clock mode. */
  private pollAt(now: number): void {
    this.nowUsCache = now;
    // Temperature cache sampling by declared period (1 Hz default).
    for (const d of this.tempSources) {
      if ((this.tempStatus[d.sourceId] ?? 0) !== 0) continue;
      const last = this.tempSampleUs[d.sourceId] ?? 0;
      if (now - last >= d.periodMs * 1000) {
        this.tempSampleUs[d.sourceId] = now;
      }
    }
    if (this.ownerIndex === null || this.state === 'idle') return;
    if (now - this.lastPingUs > HEARTBEAT_TIMEOUT_US) {
      this.lastStopReason = 'heartbeat_timeout';
      if (this.fault === 0) this.fault = 2;
      this.state = 'idle';
      this.ownerIndex = null;
      this.sid = 0;
      this.mhz = 0;
      this.mode = 0;
      this.single = false;
      return;
    }
    if (this.state === 'single') {
      if (now >= this.nextDataUs && this.singleFramesLeft === 0) {
        this.emitData(now);
        this.state = 'idle';
        this.ownerIndex = null;
        this.sid = 0;
        this.mode = 0;
        this.single = false;
        this.lastStopReason = 'single_done';
      }
      return;
    }
    const interval = Math.max(1, Math.round(1_000_000_000 / this.mhz));
    let n = 0;
    while (now >= this.nextDataUs && this.state === 'continuous' && n < 200) {
      this.emitData(this.nextDataUs);
      this.nextDataUs += interval;
      n++;
    }
    if (n === 200 && now > this.nextDataUs) {
      this.nextDataUs = now + interval;
    }
  }

  private matrix(index: number): Uint16Array {
    if (this.fixtureCodes && (this.pattern === '24x40' || this.pattern === '2x3')) {
      return this.fixtureCodes;
    }
    const ohms = synthOhms(this.rows, this.cols, index);
    const out = new Uint16Array(ohms.length);
    for (let i = 0; i < ohms.length; i++) out[i] = encodeResistance(ohms[i]!);
    return out;
  }

  private emitData(atUs: number): void {
    if (this.ownerIndex === null) return;
    const port = this.ports[this.ownerIndex]!;
    const phaseIndex = Math.max(0, (atUs - this.waveOriginUs) / WAVE_REFERENCE_INTERVAL_US);
    const codes = this.matrix(phaseIndex);
    this.sampleIndex++;
    this.acquired++;
    if (this.dropNext > 0) {
      // Acceptance-test injection: skip transmission but advance DATA seq so the host can detect a real gap.
      // 验收漏帧注入：不发送该帧，但推进 DATA 序号，主机可检测缺帧。
      this.dropNext--;
      this.dropTx++;
      this.dataSeq = (this.dataSeq + 1) >>> 0;
      if (this.state === 'single') this.singleFramesLeft = 1;
      return;
    }
    const payload = new Uint8Array(codes.length * 2);
    const view = new DataView(payload.buffer);
    for (let i = 0; i < codes.length; i++) view.setUint16(i * 2, codes[i]!, true);
    const frame: Frame = { kind: T_DATA, sid: this.sid, seq: this.dataSeq, us: atUs >>> 0, payload };
    port.out.push(encodeFrame(frame));
    this.dataSeq = (this.dataSeq + 1) >>> 0;
    this.sent++;
    if (this.state === 'single') this.singleFramesLeft = 1;
  }

  // ------------------------------------------------------------------ test helpers
  /** Make the next N scheduled DATA frames disappear while seq still advances. */
  dropNextFrames(count = 1): void {
    this.dropNext = Math.max(0, Math.floor(count));
  }

  setTemperature(sourceId: number, patch: { status?: number; value?: number; sampleUs?: number }): void {
    if (patch.status !== undefined) this.tempStatus[sourceId] = patch.status;
    if (patch.value !== undefined) this.tempValue[sourceId] = patch.value;
    if (patch.sampleUs !== undefined) this.tempSampleUs[sourceId] = patch.sampleUs;
  }

  /** Simulate a board reboot: new boot id, all sessions and counters cleared. */
  reset(boot?: number): void {
    if (boot !== undefined) this.boot = boot;
    this.ownerIndex = null;
    this.state = 'idle';
    this.sid = 0;
    this.mode = 0;
    this.mhz = 0;
    this.single = false;
    this.fault = 0;
    this.dataSeq = 0;
    this.sampleIndex = 0;
    this.waveOriginUs = 0;
    this.acquired = this.sent = this.dropTx = 0;
    this.invalidFrame = this.adcOverrun = 0;
    this.lastStopReason = '';
    for (const cache of this.caches) cache.clear();
    for (const retired of this.retiredStarts) retired.clear();
    for (const port of this.ports) {
      port.out = [];
      port.parser = new StreamParser(this.dataLen);
    }
    this.nowUsCache = 0;
    this.hasExternalClock = false;
    this.clockOriginMs = typeof performance !== 'undefined' ? performance.now() : Date.now();
  }

  snapshot(): SimBoardStateSnapshot {
    return {
      state: this.state,
      ownerRole: this.ownerIndex === null ? null : this.ports[this.ownerIndex]!.role,
      sid: this.sid,
      mode: this.mode,
      direction: this.direction,
      mhz: this.mhz,
      acquired: this.acquired,
      sent: this.sent,
      dropped: this.dropTx,
      starts: this.startCount,
      stops: this.stopCount,
      lastStopReason: this.lastStopReason
    };
  }
}

function concat(chunks: Uint8Array[]): Uint8Array {
  const total = chunks.reduce((n, c) => n + c.length, 0);
  const out = new Uint8Array(total);
  let offset = 0;
  for (const c of chunks) {
    out.set(c, offset);
    offset += c.length;
  }
  return out;
}

// ---------------------------------------------------------------------------
// Factory constructors matching desktop simulator.make_l1 / make_bidir.
// 与桌面模拟器一致的工厂函数。
// ---------------------------------------------------------------------------
export interface MakeL1Options {
  uid?: Uint8Array;
  boot?: number;
  roles?: number[];
  appVersion?: string | null;
  hwRevision?: string | null;
  minor?: number;
  withTemp?: boolean;
  nextSid?: number;
  pattern?: 'wave' | '24x40' | '2x3';
  tempValue?: number;
  name?: string;
}

export function makeL1Sim(options: MakeL1Options = {}): SimBoard {
  const roles = options.roles ?? [1, 2];
  const sources: TempDesc[] = options.withTemp === false ? [] : [{ sourceId: 1, kind: 1, periodMs: 1000 }];
  const defaults: Record<number, SimTempDefault> = {};
  if (sources.length > 0) defaults[1] = { status: 0, value: options.tempValue ?? 4230 };
  return new SimBoard({
    model: MODEL_L1,
    uid: options.uid ?? uidFromText('L1-A'),
    rows: 12,
    cols: 12,
    boot: options.boot ?? 123,
    minor: options.minor ?? 1,
    fmt: 1,
    mapId: 1,
    appVersion: options.appVersion === undefined ? '1.2.0' : options.appVersion,
    hwRevision: options.hwRevision === undefined ? 'V1-mini' : options.hwRevision,
    roles,
    maxAcqMhz: 520833,
    maxPortMhz: { 1: 520833, 2: 10000 },
    caps: { 1: 7, 2: 3 },
    tempSources: sources,
    tempDefaults: defaults,
    nextSid: options.nextSid ?? 8,
    pattern: options.pattern ?? 'wave',
    name: options.name ?? 'L1-A'
  });
}

const SIM32_ROWS_PINS = Array.from({ length: 32 }, (_, i) => i * 2);
const SIM32_COLS_PINS = Array.from({ length: 32 }, (_, i) => i * 2 + 1);

export interface MakeSim32Options {
  uid?: Uint8Array;
  boot?: number;
  appVersion?: string | null;
  hwRevision?: string | null;
  nextSid?: number;
  minor?: number;
  name?: string;
}

/** 32×32 bidirectional draft simulator (model 0xFF01, map 9, profile 11 rev 7). */
export function makeSim32(options: MakeSim32Options = {}): SimBoard {
  return new SimBoard({
    model: MODEL_SIM,
    uid: options.uid ?? uidFromText('SIM-32x32_interleaved'),
    rows: 32,
    cols: 32,
    boot: options.boot ?? 123,
    minor: options.minor ?? 1,
    fmt: 1,
    mapId: 9,
    appVersion: options.appVersion ?? null,
    hwRevision: options.hwRevision ?? null,
    roles: [1],
    maxAcqMhz: 10000,
    maxPortMhz: 10000,
    caps: 3,
    bidir: {
      flags: 3,
      portCount: 64,
      profileId: 11,
      profileRev: 7,
      rowsPins: SIM32_ROWS_PINS,
      colsPins: SIM32_COLS_PINS,
      limits: [
        { mode: MODE_P2, direction: DIR_FWD, mhz: 10000 },
        { mode: MODE_P2, direction: DIR_REV, mhz: 10000 }
      ]
    },
    nextSid: options.nextSid ?? 30,
    pattern: 'wave',
    name: options.name ?? 'SIM-32x32 #1'
  });
}

/** 2×3/24×40 fixture boards for protocol tests. */
export function makeBidirFixture(name: '2x3' | '24x40' | '32x32_interleaved', options: MakeSim32Options & { pattern?: 'wave' | '24x40' | '2x3' } = {}): SimBoard {
  if (name === '2x3') {
    return new SimBoard({
      model: MODEL_SIM,
      uid: options.uid ?? uidFromText('SIM-2x3'),
      rows: 2, cols: 3, boot: options.boot ?? 123, minor: 1, fmt: 1, mapId: 9,
      roles: [1], maxAcqMhz: 10000, maxPortMhz: 10000, caps: 3,
      bidir: { flags: 3, portCount: 5, profileId: 11, profileRev: 7, rowsPins: [4, 1], colsPins: [3, 0, 2], limits: [{ mode: 2, direction: 1, mhz: 10000 }, { mode: 2, direction: 2, mhz: 10000 }] },
      nextSid: options.nextSid ?? 30, pattern: '2x3', name: 'SIM-2x3'
    });
  }
  if (name === '24x40') {
    const rowsPins = Array.from({ length: 24 }, (_, i) => i);
    const colsPins = Array.from({ length: 40 }, (_, i) => 24 + i);
    return new SimBoard({
      model: MODEL_SIM,
      uid: options.uid ?? Uint8Array.from([...new TextEncoder().encode('BIDIR-TEST'), 64, 0]),
      rows: 24, cols: 40, boot: options.boot ?? 123, minor: 1, fmt: 1, mapId: 9,
      roles: [1], maxAcqMhz: 10000, maxPortMhz: 10000, caps: 3,
      bidir: { flags: 3, portCount: 64, profileId: 11, profileRev: 7, rowsPins, colsPins, limits: [{ mode: 2, direction: 1, mhz: 10000 }, { mode: 2, direction: 2, mhz: 10000 }] },
      nextSid: options.nextSid ?? 30, pattern: '24x40', name: 'SIM-24x40'
    });
  }
  return makeSim32(options);
}

export { T_GET_INFO, T_GET_STATUS, T_GET_TEMP, T_START, T_START_DIR, T_STOP, T_PING, T_DATA, T_ACK, T_INFO, T_STATUS, T_TEMP, ROLE_USB, MODEL_L1, MODEL_SIM };
