// Pure V1/V1.1 binary virtual board — not a UI animation.
// 纯协议虚拟板：解析主机真实字节并生成真实响应帧，与实板共用协议编解码器。
import {
  ACK_BAD_ARGUMENT, ACK_BAD_SESSION, ACK_BUSY, ACK_FAULT, ACK_NOT_READY, ACK_OK, ACK_RATE_LIMIT,
  ACK_UNSUPPORTED, CAP_CONTINUOUS, CAP_SINGLE, DIR_FWD, DIR_REV, IDENTITY_CONFLICT, IDENTITY_CONSISTENT,
  IDENTITY_UNVERIFIED, MODE_B, MODE_F, MODE_P2, MODE_U, MODEL_L1, MODEL_SIM, OBSERVED_H743, OBSERVED_H750,
  OBSERVED_UNKNOWN, PROFILE_FLAG_AGGREGATE, PROFILE_FLAG_EXPERIMENTAL, ROLE_UART, ROLE_USB, START_PROFILE_SIZE,
  TARGET_H743, TARGET_H750, TARGET_UNKNOWN, TLV_BIDIR_COLS, TLV_BIDIR_LIMITS, TLV_BIDIR_META,
  TLV_BIDIR_ROWS, TLV_HARDWARE, TLV_IDENTITY, TLV_MODE_TABLE, TLV_PROFILES, TLV_TEMP, TLV_VERSION,
  T_ACK, T_DATA, T_GET_INFO, T_GET_PROFILE_STATUS, T_GET_STATUS, T_GET_TEMP, T_INFO, T_PING, T_PROFILE_STATUS,
  T_START, T_START_DIR, T_START_PROFILE, T_STATUS, T_STOP, T_TEMP, type Ack, type BoardIdentity, type Frame,
  type Info, type ProfileEntry, type ProfileStatus, type Status, type TempDesc
} from '../protocol';
import {
  StreamParser, buildAck, encodeFrame, packAckPayload, packBidirLimits, packBidirMeta, packInfoPayload,
  packPins, packStartDirPayload, packStartPayload, packStatusPayload, packTempDescPayload, packTempPayload,
  packTempPayload as _packTemp, parseStartDirPayload, parseStartPayload, tlvBytes
} from '../protocol';
import { encodeResistance } from '../protocol/r16';
import { sha256Bytes } from '../sensor/sha256';
import {
  SIM_FIXED_PROFILES, SIM_PROFILE_TABLE_VERSION, buildOfferedProfiles, buildProfileTlvValue, cloneProfile,
  effectiveMaxMhz, fixedProfile, identityIsConsistent, packIdentityValue, packProfileStatusValue,
  parseStartProfilePayloadValue, profileConvertUs, profilePeriodUs, type SimProfileTableFault
} from './simProfiles';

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
  /** Firmware generation: legacy 1.2.0 (default, unchanged), V1.1 dual-firmware, or legacy 1.0.2. */
  /** 固件代际：legacy 1.2.0（默认，行为不变）、V1.1 双固件、旧 1.0.2。 */
  generation?: SimFirmwareGeneration;
  /** V1.1 identity TLV 0x22 content; null for legacy boards. / V1.1 身份（旧板为 null）。 */
  identity?: BoardIdentity | null;
  /** Experimental build flag (F/U offered on USB, maxAcq raised). / 实验构建开关。 */
  experimental?: boolean;
  /** Subset of fixed profile IDs to announce (null/undefined = all offered). / 只公告的档 ID 子集。 */
  profileIds?: number[] | null;
  /** Advertised profile table version (default 1). / 公告档表版本。 */
  tableVersion?: number;
  /** Raw 0x23 TLV value override (all roles). / 直接覆盖 0x23 TLV 值。 */
  profileTableRaw?: Uint8Array | null;
  /** Synthetic table damage for host parser/UI tests. / 合成损坏档表。 */
  profileTableFault?: SimProfileTableFault | null;
  /** Override acquisition readiness (identity gates it when null). / 覆盖 ready（默认由身份推导）。 */
  ready?: boolean | null;
  /** Maximum DATA frames emitted per poll before backlog accounting (default 4096). */
  /** 单次 poll 最多补发帧数（默认 4096），超出记 backlog。 */
  maxCatchUpFrames?: number;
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
  fault: number;
  invalidFrame: number;
  /** Active profile session fields (0/0 when idle or legacy START). / 当前档会话字段。 */
  profileId: number;
  profileN: number;
  profileFlags: number;
  tableVersion: number;
  spanUs: number;
  integNs: number;
  /** Cumulative profile diagnostics (mirror PROFILE_STATUS 0x89). / 累计档诊断计数。 */
  matricesTotal: number;
  discardedGroups: number;
  invalidPoints: number;
  txHighWater: number;
  maxConvertUs: number;
  /** Catch-up / backlog diagnostics for high-rate polling. / 高码率补发与积压诊断。 */
  catchUpFrames: number;
  backlogDropped: number;
  backlogEvents: number;
  peakPollFrames: number;
  /** V1.1 identity and per-role announcements; null/legacy for old boards. / V1.1 身份与按角色公告。 */
  identity: BoardIdentity | null;
  effectiveMaxMhz: Record<number, number>;
  profileTable: Record<number, ProfileEntry[]>;
}

/** Firmware generation of the virtual board. / 虚拟板固件代际。 */
export type SimFirmwareGeneration = 'legacy' | 'v11' | 'legacy102';

/** Public-vector test UID (B_返修02 字段字典 §5: boot=123, UID=0123456789ABCDEF12345678, first_sid=9). */
export const SIM_VECTOR_UID: Uint8Array = Uint8Array.from([0x01, 0x23, 0x45, 0x67, 0x89, 0xab, 0xcd, 0xef, 0x12, 0x34, 0x56, 0x78]);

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
  readonly generation: SimFirmwareGeneration;
  readonly identity: BoardIdentity | null;
  readonly experimental: boolean;
  readonly profileIds: number[] | null;
  readonly announcedTableVersion: number;
  readonly profileTableRaw: Uint8Array | null;
  readonly profileTableFault: SimProfileTableFault | null;
  readonly maxCatchUpFrames: number;
  readonly effectiveMaxByRole: Record<number, number> = {};
  readonly profileTableByRole: Record<number, ProfileEntry[]> = {};
  /** Active profile session (0 when legacy START or idle). / 当前档会话。 */
  profileId = 0;
  profileN = 0;
  profileFlags = 0;
  profileSpanUs = 0;
  profileIntegNs = 0;
  /** Cumulative PROFILE_STATUS counters (since boot; u32 wrap, maxima retained). / 累计诊断计数。 */
  matricesTotal = 0;
  discardedGroups = 0;
  invalidPoints = 0;
  txHighWater = 0;
  maxConvertUs = 0;
  /** Catch-up/backlog diagnostics for high-rate polling. / 补发与积压诊断。 */
  catchUpFrames = 0;
  backlogDropped = 0;
  backlogEvents = 0;
  peakPollFrames = 0;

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
  private readyOverride: boolean | null;
  private nextGroupStartUs = 0;
  private activePeriodUs = 0;
  private activeSpanUs = 0;
  private activeConvertUs = 0;
  private linkDownRoles = new Set<number>();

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
    this.generation = options.generation ?? 'legacy';
    this.identity = options.identity ?? null;
    this.experimental = options.experimental ?? false;
    this.profileIds = options.profileIds ?? null;
    this.announcedTableVersion = options.tableVersion ?? SIM_PROFILE_TABLE_VERSION;
    this.profileTableRaw = options.profileTableRaw ?? null;
    this.profileTableFault = options.profileTableFault ?? null;
    this.readyOverride = options.ready ?? null;
    this.maxCatchUpFrames = Math.max(1, Math.floor(options.maxCatchUpFrames ?? 4096));
    this.clockOriginMs = typeof performance !== 'undefined' ? performance.now() : Date.now();
    this.ports = this.roles.map((role, index) => {
      const parser = new StreamParser(this.dataLen);
      return { index, role, parser, out: [] };
    });
    this.byRole = new Map(this.ports.map((p) => [p.role, p]));
    this.caches = this.ports.map(() => new Map());
    this.retiredStarts = this.ports.map(() => new Map());
    // Per-role effective ceilings and announced profile tables (V1.1 only).
    // 按角色的有效上限与公告档表（仅 V1.1）。
    for (const role of this.roles) {
      const eff = effectiveMaxMhz(this.maxAcqMhz, this.maxPortMhz[role] ?? 0);
      this.effectiveMaxByRole[role] = eff;
      this.profileTableByRole[role] = this.generation === 'v11'
        ? buildOfferedProfiles(role, this.experimental, eff, this.profileIds)
        : [];
    }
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
    if (this.generation !== 'legacy') return this.firmwareInfoPayloadFor(role);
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

  /** V1.1 / legacy 1.0.2 INFO in firmware TLV order: app, hw, tag3, temp, [0x22, 0x23]. */
  /** V1.1 / 旧 1.0.2 INFO：按固件 TLV 顺序 app、hw、tag3、temp，再 0x22/0x23。 */
  private firmwareInfoPayloadFor(role: number): Uint8Array {
    const tlvList: Array<{ tag: number; value: Uint8Array }> = [];
    if (this.appVersion) tlvList.push({ tag: TLV_VERSION, value: new TextEncoder().encode(this.appVersion) });
    if (this.hwRevision) tlvList.push({ tag: TLV_HARDWARE, value: new TextEncoder().encode(this.hwRevision) });
    const eff = this.effectiveMaxByRole[role] ?? effectiveMaxMhz(this.maxAcqMhz, this.maxPortMhz[role] ?? 0);
    const modes: Array<{ mode: number; mhz: number }> = [];
    for (const m of this.modeTable) {
      if (m.mode === 0) continue;
      const lim = Math.min(m.mhz >>> 0, eff);
      if (lim > 0) modes.push({ mode: m.mode, mhz: lim });
    }
    const raw = new Uint8Array(modes.length * 5);
    const view = new DataView(raw.buffer);
    modes.forEach((m, i) => {
      raw[i * 5] = m.mode & 0xff;
      view.setUint32(i * 5 + 1, m.mhz >>> 0, true);
    });
    tlvList.push({ tag: TLV_MODE_TABLE, value: raw });
    if (this.tempSources.length > 0) tlvList.push({ tag: TLV_TEMP, value: packTempDescPayload(this.tempSources) });
    if (this.generation === 'v11') {
      if (this.identity) tlvList.push({ tag: TLV_IDENTITY, value: packIdentityValue(this.identity) });
      const profiles = this.profileTableRaw
        ?? buildProfileTlvValue(this.profileTableByRole[role] ?? [], role, this.announcedTableVersion, this.profileTableFault);
      tlvList.push({ tag: TLV_PROFILES, value: profiles });
    }
    const announcedPort = Math.min(this.maxPortMhz[role] ?? 0, this.maxAcqMhz);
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
      maxPortMhz: announcedPort,
      caps: this.caps[role] ?? 0,
      tlvs: tlvList
    });
  }

  private send(portIndex: number, frame: Frame, now: number): void {
    const copy = { ...frame, us: frame.us ?? now };
    const port = this.ports[portIndex]!;
    port.out.push(encodeFrame(copy));
    this.noteTxWatermark(port.out.length);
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
    // Timers (heartbeat timeout) run before newly arrived frames, like the firmware main loop.
    // 先处理定时器（心跳超时）再处理新到帧，与固件主循环一致。
    this.timeoutIfStale(now);
    if (data.length > 0 && !this.linkDownRoles.has(port.role)) {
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
    if (this.generation === 'v11') requestKinds.push(T_START_PROFILE, T_GET_PROFILE_STATUS);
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
      if ((frame.kind === T_START || frame.kind === T_START_DIR || frame.kind === T_START_PROFILE) && retired.has(frame.seq)) {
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
    if (frame.kind === T_START || frame.kind === T_START_DIR || frame.kind === T_START_PROFILE) {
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
      if (this.generation === 'v11' && frame.sid !== 0) {
        this.send(portIndex, this.ack(portIndex, frame.seq, kind, ACK_BAD_ARGUMENT), now);
        return;
      }
      this.send(portIndex, { kind: T_INFO, sid: 0, seq: frame.seq, us: now, payload: this.infoPayloadFor(port.role) }, now);
      return;
    }
    if (kind === T_GET_STATUS) {
      if (this.generation === 'v11' && frame.sid !== 0) {
        this.send(portIndex, this.ack(portIndex, frame.seq, kind, ACK_BAD_ARGUMENT), now);
        return;
      }
      const stateCode = this.state === 'idle' ? 0 : this.state === 'continuous' ? 1 : this.state === 'single' ? 2 : 3;
      const owner = this.ownerIndex === null ? 0 : this.ports[this.ownerIndex]!.role;
      const active = this.state === 'continuous' || this.state === 'single';
      const payload = packStatusPayload({
        boot: this.boot,
        state: stateCode,
        owner,
        mode: active ? this.mode : 0,
        fault: this.fault,
        acquired: this.acquired,
        sent: this.sent,
        dropTx: this.dropTx,
        invalidFrame: this.invalidFrame,
        adcOverrun: this.adcOverrun,
        rxCrcError: port.parser.badCrc,
        actualMhz: this.state === 'continuous' ? this.mhz : 0
      });
      const headerSid = this.generation === 'v11' ? (active ? this.sid : 0) : frame.sid;
      this.send(portIndex, { kind: T_STATUS, sid: headerSid, seq: frame.seq, us: now, payload }, now);
      return;
    }
    if (kind === T_GET_TEMP) {
      if (this.generation === 'v11' && frame.sid !== 0) {
        this.send(portIndex, this.ack(portIndex, frame.seq, kind, ACK_BAD_ARGUMENT), now);
        return;
      }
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
    if (kind === T_START_PROFILE) {
      if (this.generation !== 'v11') return;
      this.handleStartProfile(portIndex, frame, now);
      return;
    }
    if (kind === T_GET_PROFILE_STATUS) {
      if (this.generation !== 'v11') return;
      this.handleGetProfileStatus(portIndex, frame, now);
      return;
    }
    // Unknown types and DATA are ignored by the board. / 未知类型和 DATA 被板端忽略。
  }

  private capFor(role: number, mode: number, direction: number | null): number | null {
    if (mode !== MODE_B && mode !== MODE_P2 && mode !== MODE_F) return null;
    if (this.model === MODEL_L1 && this.generation === 'legacy' && mode !== MODE_P2) return null;
    if (this.generation !== 'legacy' && mode !== MODE_B && mode !== MODE_P2) return null;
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
    if (this.generation === 'v11' && !this.isReady()) {
      this.send(portIndex, this.ack(portIndex, frame.seq, frame.kind, ACK_NOT_READY), now);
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
    this.fault = 0;
    this.profileId = 0;
    this.profileN = 0;
    this.profileFlags = 0;
    this.profileSpanUs = 0;
    this.profileIntegNs = 0;
    this.activePeriodUs = 0;
    this.activeSpanUs = 0;
    this.activeConvertUs = 0;
    this.nextGroupStartUs = now;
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
      this.clearProfileSession();
    } else {
      this.send(portIndex, this.ack(portIndex, frame.seq, T_STOP, ACK_BAD_SESSION), now);
    }
  }

  private clearProfileSession(): void {
    this.profileId = 0;
    this.profileN = 0;
    this.profileFlags = 0;
    this.profileSpanUs = 0;
    this.profileIntegNs = 0;
    this.activePeriodUs = 0;
    this.activeSpanUs = 0;
    this.activeConvertUs = 0;
    this.nextGroupStartUs = 0;
  }

  /** Identity/ready gate: consistent target/observed, status=1, layout01. / 身份与就绪判定。 */
  isReady(): boolean {
    if (this.readyOverride !== null) return this.readyOverride;
    if (this.generation !== 'v11') return true;
    const id = this.identity;
    if (!id) return true;
    return identityIsConsistent(id) && id.layoutId === 1;
  }

  /** Public alias for tests/UI readiness diagnostics. / 就绪状态别名。 */
  acquisitionReady(): boolean {
    return this.isReady();
  }

  /** Announced profile entries for a port role (V1.1; admin-filtered). / 本口公告档表。 */
  profileEntriesForRole(role: number): ProfileEntry[] {
    return (this.profileTableByRole[role] ?? []).map(cloneProfile);
  }

  /** Effective ceiling min(max_acq, port max) for a role. / 角色有效上限。 */
  effectiveMaxMhzForRole(role: number): number {
    return this.effectiveMaxByRole[role] ?? effectiveMaxMhz(this.maxAcqMhz, this.maxPortMhz[role] ?? 0);
  }

  /** Note TX queue depth high-water (monotonic max). / 记录 TX 队列高水位。 */
  noteTxWatermark(depth: number): void {
    const d = Math.max(0, Math.floor(depth));
    if (d > this.txHighWater) this.txHighWater = d;
  }

  /** Simulate a port link loss: owner session faults with LINK(3), caches cleared. */
  /** 模拟端口链路丢失：当前 owner 会话 fault=LINK(3)，清该口去重/退休缓存。 */
  linkDown(role?: number, nowUs?: number): void {
    const now = nowUs ?? this.nowUs();
    if (nowUs !== undefined) this.hasExternalClock = true;
    this.nowUsCache = now;
    const ownerRole = this.ownerIndex === null ? null : this.ports[this.ownerIndex]!.role;
    const targets = role === undefined ? (ownerRole !== null ? [ownerRole] : [...this.roles]) : [role];
    for (const r of targets) {
      this.linkDownRoles.add(r);
      const idx = this.portIndexFor(r);
      if (idx !== null) {
        this.caches[idx]!.clear();
        this.retiredStarts[idx]!.clear();
        // Link loss drops queued frames for that port (old sid data never reaches the host).
        // 断链丢弃该口未发帧，旧 sid 数据不得到达主机。
        this.ports[idx]!.out = [];
      }
    }
    if (ownerRole !== null && targets.includes(ownerRole)) {
      this.lastStopReason = 'link_loss';
      this.fault = 3;
      this.state = 'fault';
      this.ownerIndex = null;
      this.sid = 0;
      this.mhz = 0;
      this.mode = 0;
      this.single = false;
      this.clearProfileSession();
    }
  }

  /** Restore a port link after linkDown(); does not restart acquisition. / 恢复链路，不自动续采。 */
  linkUp(role?: number, nowUs?: number): void {
    const now = nowUs ?? this.nowUs();
    if (nowUs !== undefined) this.hasExternalClock = true;
    this.nowUsCache = now;
    if (role === undefined) this.linkDownRoles.clear();
    else this.linkDownRoles.delete(role);
  }

  private handleStartProfile(portIndex: number, frame: Frame, now: number): void {
    const port = this.ports[portIndex]!;
    const role = port.role;
    this.pendingAckSid = frame.sid;
    const fail = (result: number): void => {
      this.send(portIndex, this.ack(portIndex, frame.seq, T_START_PROFILE, result), now);
    };
    // Validation order: length/sid -> boot(2) -> owner(1) -> ready(5) -> table_version/reserved(6)
    // -> profile/port/experiment(4) -> effective ceiling(3) -> exact mHz(6).
    // 校验顺序：长度/sid → boot → owner → ready → 表版本/保留 → 档位/端口/实验 → 有效上限 → mHz 精确。
    const req = parseStartProfilePayloadValue(frame.payload);
    if (req === null || frame.sid !== 0) {
      fail(ACK_BAD_ARGUMENT);
      return;
    }
    if (req.boot !== this.boot) {
      fail(ACK_BAD_SESSION);
      return;
    }
    if (this.ownerIndex !== null) {
      fail(ACK_BUSY);
      return;
    }
    if (!this.isReady()) {
      fail(ACK_NOT_READY);
      return;
    }
    if (req.tableVersion !== SIM_PROFILE_TABLE_VERSION || req.reserved !== 0) {
      fail(ACK_BAD_ARGUMENT);
      return;
    }
    const entry = fixedProfile(req.id);
    const roleOffered = entry !== undefined && (role === ROLE_USB || (role === ROLE_UART && entry.id === 1));
    const expOffered = entry !== undefined && ((entry.flags & PROFILE_FLAG_EXPERIMENTAL) === 0 || this.experimental);
    const subsetOffered = entry !== undefined && (this.profileIds === null || this.profileIds.includes(entry.id));
    if (!entry || !roleOffered || !expOffered || !subsetOffered) {
      fail(ACK_UNSUPPORTED);
      return;
    }
    const eff = this.effectiveMaxMhzForRole(role);
    if (entry.actualMhz > eff) {
      fail(ACK_RATE_LIMIT);
      return;
    }
    if (req.actualMhz !== entry.actualMhz) {
      fail(ACK_BAD_ARGUMENT);
      return;
    }
    // Accepted: allocate the next non-zero sid and commit the profile session.
    // 接受：分配下一个非零 sid 并建立档会话；不自动续采。
    this.nextSidValue = (this.nextSidValue % 65535) + 1;
    if (this.nextSidValue === 0) this.nextSidValue = 1;
    this.sid = this.nextSidValue;
    this.ownerIndex = portIndex;
    this.mode = entry.mode;
    this.single = false;
    this.mhz = entry.actualMhz;
    this.direction = 0;
    this.state = 'continuous';
    this.fault = 0;
    this.profileId = entry.id;
    this.profileN = entry.n;
    this.profileFlags = entry.flags;
    this.profileSpanUs = entry.spanUs;
    this.profileIntegNs = entry.integNs;
    this.activePeriodUs = profilePeriodUs(entry.actualMhz);
    this.activeSpanUs = entry.spanUs;
    this.activeConvertUs = profileConvertUs(entry.mode, entry.n);
    this.dataSeq = 0;
    this.sampleIndex = 0;
    this.singleFramesLeft = 0;
    this.waveOriginUs = now;
    this.lastPingUs = now;
    this.startCount++;
    this.pendingAckSid = this.sid;
    this.nextGroupStartUs = now;
    this.nextDataUs = now + entry.spanUs;
    this.send(portIndex, this.ack(portIndex, frame.seq, T_START_PROFILE, ACK_OK, entry.actualMhz, this.sid), now);
  }

  /** Current PROFILE_STATUS 0x89 semantics (without frame header). / 当前 0x89 状态。 */
  profileStatusSnapshot(): ProfileStatus {
    const active = this.state === 'continuous' || this.state === 'single';
    return {
      boot: this.boot,
      tableVersion: SIM_PROFILE_TABLE_VERSION,
      id: active ? this.profileId : 0,
      n: active ? (this.profileId !== 0 ? this.profileN : 1) : 0,
      actualMhz: active ? this.mhz : 0,
      matricesTotal: this.matricesTotal >>> 0,
      discardedGroups: this.discardedGroups >>> 0,
      invalidPoints: this.invalidPoints >>> 0,
      txHighWater: this.txHighWater >>> 0,
      maxConvertUs: this.maxConvertUs >>> 0
    };
  }

  private handleGetProfileStatus(portIndex: number, frame: Frame, now: number): void {
    this.pendingAckSid = frame.sid;
    if (frame.sid !== 0 || frame.payload.length !== 0) {
      this.send(portIndex, this.ack(portIndex, frame.seq, T_GET_PROFILE_STATUS, ACK_BAD_ARGUMENT), now);
      return;
    }
    const active = this.state === 'continuous' || this.state === 'single';
    this.send(portIndex, {
      kind: T_PROFILE_STATUS,
      sid: active ? this.sid : 0,
      seq: frame.seq,
      us: now,
      payload: packProfileStatusValue(this.profileStatusSnapshot())
    }, now);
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
    if (this.ownerIndex === null || this.state === 'idle' || this.state === 'fault') return;
    if (this.timeoutIfStale(now)) return;
    if (this.state === 'single') {
      if (now >= this.nextDataUs && this.singleFramesLeft === 0) {
        this.emitData(now);
        this.state = 'idle';
        this.ownerIndex = null;
        this.sid = 0;
        this.mode = 0;
        this.single = false;
        this.clearProfileSession();
        this.lastStopReason = 'single_done';
      }
      return;
    }
    if (this.profileId !== 0) {
      this.pollProfileAt(now);
    } else {
      this.pollLegacyAt(now);
    }
  }

  /** Heartbeat timeout (2 s without matching PING). V1.1 enters FAULT(2); legacy keeps idle state. */
  /** 心跳超时（2 s 无匹配 PING）：V1.1 进入 FAULT(2)，旧板保持 idle 行为。 */
  private timeoutIfStale(now: number): boolean {
    if (this.ownerIndex === null || (this.state !== 'continuous' && this.state !== 'single')) return false;
    if (now - this.lastPingUs < HEARTBEAT_TIMEOUT_US) return false;
    this.lastStopReason = 'heartbeat_timeout';
    if (this.generation === 'v11') {
      this.fault = 2;
      this.state = 'fault';
    } else {
      if (this.fault === 0) this.fault = 2;
      this.state = 'idle';
    }
    this.ownerIndex = null;
    this.sid = 0;
    this.mhz = 0;
    this.mode = 0;
    this.single = false;
    this.clearProfileSession();
    return true;
  }

  /** Legacy START continuous polling: emit every due frame, cap per poll, account backlog. */
  /** 旧 START 连续补发：发完所有到期帧；单次 poll 有上限，超出按槽丢弃并推进时间轴。 */
  private pollLegacyAt(now: number): void {
    const interval = Math.max(1, Math.round(1_000_000_000 / Math.max(1, this.mhz)));
    const cap = this.maxCatchUpFrames;
    let emitted = 0;
    while (this.state === 'continuous' && this.nextDataUs <= now && emitted < cap) {
      const dueUs = this.nextDataUs;
      this.emitData(dueUs);
      if (dueUs < now) this.catchUpFrames++;
      this.nextDataUs = dueUs + interval;
      emitted++;
    }
    if (emitted > this.peakPollFrames) this.peakPollFrames = emitted;
    if (this.state === 'continuous' && this.nextDataUs <= now) {
      // Backlog: drop whole output slots instead of mixing late data into the stream.
      // 积压：整槽丢弃，绝不把迟到数据混入后续序号。
      let skipped = Math.floor((now - this.nextDataUs) / interval) + 1;
      if (skipped < 1) skipped = 1;
      this.backlogEvents++;
      this.backlogDropped += skipped;
      this.dataSeq = (this.dataSeq + skipped) >>> 0;
      this.acquired += skipped;
      this.dropTx += skipped;
      this.invalidFrame += skipped;
      this.discardedGroups += skipped;
      this.invalidPoints += skipped * 144;
      this.nextDataUs += skipped * interval;
      if (this.nextDataUs <= now) this.nextDataUs = now + interval;
    }
  }

  /** V1.1 profile polling: each due group emits one DATA at group-end; group start = t_us. */
  /** V1.1 档位补发：每个到期组在组末输出一帧，t_us=组首拍；超出上限按整组丢弃。 */
  private pollProfileAt(now: number): void {
    const periodUs = Math.max(1, this.activePeriodUs || profilePeriodUs(this.mhz));
    const spanUs = this.activeSpanUs;
    const cap = this.maxCatchUpFrames;
    let emitted = 0;
    while (this.state === 'continuous' && this.nextDataUs <= now && emitted < cap) {
      const dueUs = this.nextDataUs;
      const groupStartUs = this.nextGroupStartUs;
      this.emitProfileData(groupStartUs);
      if (dueUs < now) this.catchUpFrames++;
      this.nextGroupStartUs = groupStartUs + periodUs;
      this.nextDataUs = this.nextGroupStartUs + spanUs;
      emitted++;
    }
    if (emitted > this.peakPollFrames) this.peakPollFrames = emitted;
    if (this.state === 'continuous' && this.nextDataUs <= now) {
      // Skip whole overdue groups; never emit a late mixed group. / 整组跳过，不输出迟到混合组。
      let skipped = Math.floor((now - spanUs - this.nextGroupStartUs) / periodUs) + 1;
      if (skipped < 1) skipped = 1;
      this.backlogEvents++;
      this.backlogDropped += skipped;
      this.skipProfileGroups(skipped);
      this.nextGroupStartUs += skipped * periodUs;
      this.nextDataUs = this.nextGroupStartUs + spanUs;
      while (this.nextDataUs <= now) {
        this.nextGroupStartUs += periodUs;
        this.nextDataUs += periodUs;
      }
    }
  }

  /** Account skipped overdue groups as one invalid output slot each (counts +N matrices). */
  /** 跳过整组按各 1 个无效输出槽计入：不计 N 个槽，但矩阵总数 +N。 */
  private skipProfileGroups(count: number): void {
    const n = Math.max(1, this.profileN);
    for (let i = 0; i < count; i++) {
      this.dataSeq = (this.dataSeq + 1) >>> 0;
      this.acquired++;
      this.dropTx++;
      this.invalidFrame++;
      this.discardedGroups++;
      this.invalidPoints += 144;
      this.matricesTotal = (this.matricesTotal + n) >>> 0;
    }
    if (this.activeConvertUs > this.maxConvertUs) this.maxConvertUs = this.activeConvertUs;
  }

  /** Emit one aggregated profile group as 144 R16 codes (306 B DATA). */
  /** 输出一个聚合档组（144 codes，306 B DATA）；N>1 时矩阵数累计 +N。 */
  private emitProfileData(groupStartUs: number): void {
    if (this.ownerIndex === null || this.profileId === 0) return;
    const port = this.ports[this.ownerIndex]!;
    const n = Math.max(1, this.profileN);
    const codes = this.profileMatrix(groupStartUs, n);
    this.sampleIndex++;
    this.acquired++;
    this.matricesTotal = (this.matricesTotal + n) >>> 0;
    if (this.activeConvertUs > this.maxConvertUs) this.maxConvertUs = this.activeConvertUs;
    if (this.dropNext > 0) {
      // Injected drop: advance seq and count one discarded output slot (+144 invalid points).
      // 注入丢帧：推进序号，并按 1 个废弃输出槽计（无效点 +144）。
      this.dropNext--;
      this.dropTx++;
      this.invalidFrame++;
      this.discardedGroups++;
      this.invalidPoints += 144;
      this.dataSeq = (this.dataSeq + 1) >>> 0;
      return;
    }
    let invalid = 0;
    const payload = new Uint8Array(codes.length * 2);
    const view = new DataView(payload.buffer);
    for (let i = 0; i < codes.length; i++) {
      const code = codes[i]!;
      if (code === 0xfffd || code === 0xfffe || code === 0xffff) invalid++;
      view.setUint16(i * 2, code, true);
    }
    this.invalidPoints += invalid;
    const frame: Frame = { kind: T_DATA, sid: this.sid, seq: this.dataSeq, us: groupStartUs >>> 0, payload };
    port.out.push(encodeFrame(frame));
    this.noteTxWatermark(port.out.length);
    this.dataSeq = (this.dataSeq + 1) >>> 0;
    this.sent++;
  }

  /** Synthetic aggregated codes: P2 N>1 averages N matrices 2 ms apart; F/U N=1 keep R16 shape. */
  /** 合成聚合码：P2 N>1 对相隔 2 ms 的 N 个矩阵取平均；F/U N=1 输出仍为 R16。 */
  private profileMatrix(groupStartUs: number, n: number): Uint16Array {
    if (this.fixtureCodes && (this.pattern === '24x40' || this.pattern === '2x3')) return this.fixtureCodes;
    if (n <= 1) {
      const phase = Math.max(0, (groupStartUs - this.waveOriginUs) / WAVE_REFERENCE_INTERVAL_US);
      return this.matrix(phase);
    }
    const count = this.rows * this.cols;
    const acc = new Float64Array(count);
    for (let k = 0; k < n; k++) {
      const phase = Math.max(0, (groupStartUs + k * WAVE_REFERENCE_INTERVAL_US - this.waveOriginUs) / WAVE_REFERENCE_INTERVAL_US);
      const ohms = synthOhms(this.rows, this.cols, phase);
      for (let i = 0; i < count; i++) acc[i] = acc[i]! + ohms[i]!;
    }
    const out = new Uint16Array(count);
    for (let i = 0; i < count; i++) out[i] = encodeResistance(acc[i]! / n);
    return out;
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
      this.invalidFrame++;
      this.discardedGroups++;
      this.invalidPoints += 144;
      this.dataSeq = (this.dataSeq + 1) >>> 0;
      if (this.state === 'single') this.singleFramesLeft = 1;
      return;
    }
    const payload = new Uint8Array(codes.length * 2);
    const view = new DataView(payload.buffer);
    let invalid = 0;
    for (let i = 0; i < codes.length; i++) {
      const code = codes[i]!;
      if (code === 0xfffd || code === 0xfffe || code === 0xffff) invalid++;
      view.setUint16(i * 2, code, true);
    }
    this.invalidPoints += invalid;
    const frame: Frame = { kind: T_DATA, sid: this.sid, seq: this.dataSeq, us: atUs >>> 0, payload };
    port.out.push(encodeFrame(frame));
    this.noteTxWatermark(port.out.length);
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
    this.clearProfileSession();
    this.matricesTotal = 0;
    this.discardedGroups = 0;
    this.invalidPoints = 0;
    this.txHighWater = 0;
    this.maxConvertUs = 0;
    this.catchUpFrames = 0;
    this.backlogDropped = 0;
    this.backlogEvents = 0;
    this.peakPollFrames = 0;
    this.linkDownRoles.clear();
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
    const active = this.state === 'continuous' || this.state === 'single';
    const profileTable: Record<number, ProfileEntry[]> = {};
    for (const role of this.roles) profileTable[role] = (this.profileTableByRole[role] ?? []).map(cloneProfile);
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
      lastStopReason: this.lastStopReason,
      fault: this.fault,
      invalidFrame: this.invalidFrame,
      profileId: active ? this.profileId : 0,
      profileN: active ? (this.profileId !== 0 ? this.profileN : 1) : 0,
      profileFlags: active ? this.profileFlags : 0,
      tableVersion: SIM_PROFILE_TABLE_VERSION,
      spanUs: active && this.profileId !== 0 ? this.profileSpanUs : 0,
      integNs: active && this.profileId !== 0 ? this.profileIntegNs : 0,
      matricesTotal: this.matricesTotal,
      discardedGroups: this.discardedGroups,
      invalidPoints: this.invalidPoints,
      txHighWater: this.txHighWater,
      maxConvertUs: this.maxConvertUs,
      catchUpFrames: this.catchUpFrames,
      backlogDropped: this.backlogDropped,
      backlogEvents: this.backlogEvents,
      peakPollFrames: this.peakPollFrames,
      identity: this.identity ? { ...this.identity } : null,
      effectiveMaxMhz: { ...this.effectiveMaxByRole },
      profileTable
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


// ---------------------------------------------------------------------------
// V1.1 dual-firmware virtual boards (H750/H743, identity, profiles) and legacy 1.0.2.
// V1.1 双固件虚拟板（H750/H743、身份、档表）与旧 1.0.2 虚拟板。
// ---------------------------------------------------------------------------
export interface MakeL1V11Options {
  /** Compiled target: 1=H750VB, 2=H743VI (default H743). / 编译目标。 */
  target?: 1 | 2;
  /** Observed hardware class: 0 unknown, 1 H750VB, 2 H743VI (default = target). / 硬件观测。 */
  observed?: 0 | 1 | 2;
  /** Identity status: 0 unverified, 1 consistent, 2 conflict (derived from observed/target). / 判定状态。 */
  identityStatus?: 0 | 1 | 2;
  /** Nominal flash KiB (default: observed unknown→0, H750→128, H743→2048). / 标称 Flash。 */
  flashKiB?: number;
  devId?: number;
  revId?: number;
  layoutId?: number;
  /** Experimental build: USB offers F/U (ids 8/9), maxAcq/USB max 1876172. Default false. / 实验构建开关。 */
  experimental?: boolean;
  maxAcqMhz?: number;
  usbMaxMhz?: number;
  uartMaxMhz?: number;
  boot?: number;
  uid?: Uint8Array;
  /** First allocated non-zero session id (default 9, matching public vectors). / 首个会话 sid。 */
  firstSid?: number;
  firmwareVersion?: string;
  appVersion?: string;
  hwRevision?: string;
  /** Optional subset of fixed profile IDs to announce; [] = legal empty table. / 公告档 ID 子集。 */
  profileIds?: number[];
  tableVersion?: number;
  profileTableRaw?: Uint8Array;
  profileTableFault?: SimProfileTableFault;
  /** Override acquisition readiness (default derived from identity). / 覆盖 ready。 */
  ready?: boolean;
  withTemp?: boolean;
  tempValue?: number;
  roles?: number[];
  pattern?: 'wave' | '24x40' | '2x3';
  name?: string;
  maxCatchUpFrames?: number;
}

/**
 * V1.1 virtual board (dual firmware, identity 0x22, profile table 0x23).
 * Defaults: H743VI consistent, flash 2048 KiB, DEV 0x0450, REV 0x2003, layout 1,
 * official build (USB profiles 1..7, UART id 1), USB 500 Hz / UART 10 Hz ceilings.
 * 默认 H743VI 一致身份；正式构建 7 档；USB 500 Hz / UART 10 Hz。
 */
export function makeL1V11Sim(options: MakeL1V11Options = {}): SimBoard {
  const target = options.target ?? TARGET_H743;
  const observed = options.observed ?? target;
  const identityStatus = options.identityStatus ?? (observed === OBSERVED_UNKNOWN ? IDENTITY_UNVERIFIED : observed === target ? IDENTITY_CONSISTENT : IDENTITY_CONFLICT);
  const flashKiB = options.flashKiB ?? (observed === OBSERVED_UNKNOWN ? 0 : observed === OBSERVED_H750 ? 128 : 2048);
  const devId = options.devId ?? (observed === OBSERVED_UNKNOWN ? 0 : 0x0450);
  const revId = options.revId ?? (observed === OBSERVED_UNKNOWN ? 0 : 0x2003);
  const layoutId = options.layoutId ?? 1;
  const experimental = options.experimental ?? false;
  const maxAcqMhz = options.maxAcqMhz ?? (experimental ? 1876172 : 500000);
  const usbMaxMhz = options.usbMaxMhz ?? (experimental ? 1876172 : 500000);
  const uartMaxMhz = options.uartMaxMhz ?? 10000;
  const roles = options.roles ?? [ROLE_USB, ROLE_UART];
  const uid = options.uid ?? (options.name ? uidFromText(options.name) : SIM_VECTOR_UID);
  const firstSid = options.firstSid ?? 9;
  const sources: TempDesc[] = options.withTemp === false ? [] : [{ sourceId: 1, kind: 1, periodMs: 1000 }];
  const defaults: Record<number, SimTempDefault> = {};
  if (sources.length > 0) defaults[1] = { status: 0, value: options.tempValue ?? 4230 };
  return new SimBoard({
    model: MODEL_L1,
    uid,
    rows: 12,
    cols: 12,
    boot: options.boot ?? 123,
    minor: 1,
    fmt: 1,
    mapId: 1,
    appVersion: options.firmwareVersion ?? options.appVersion ?? '1.1.0',
    hwRevision: options.hwRevision ?? 'V1-mini',
    roles,
    maxAcqMhz,
    maxPortMhz: { [ROLE_USB]: usbMaxMhz, [ROLE_UART]: uartMaxMhz },
    caps: { [ROLE_USB]: 7, [ROLE_UART]: 3 },
    modeTable: [{ mode: MODE_B, mhz: 500000 }, { mode: MODE_P2, mhz: 500000 }],
    tempSources: sources,
    tempDefaults: defaults,
    nextSid: Math.max(0, firstSid - 1),
    pattern: options.pattern ?? 'wave',
    name: options.name ?? 'L1-V11',
    generation: 'v11',
    identity: { format: 1, target, observed, status: identityStatus, flashKiB, devId, revId, layoutId },
    experimental,
    profileIds: options.profileIds ?? null,
    tableVersion: options.tableVersion ?? SIM_PROFILE_TABLE_VERSION,
    profileTableRaw: options.profileTableRaw ?? null,
    profileTableFault: options.profileTableFault ?? null,
    ready: options.ready ?? null,
    maxCatchUpFrames: options.maxCatchUpFrames
  });
}

export interface MakeL1Legacy102Options {
  uid?: Uint8Array;
  boot?: number;
  roles?: number[];
  firstSid?: number;
  name?: string;
  withTemp?: boolean;
  tempValue?: number;
  pattern?: 'wave' | '24x40' | '2x3';
  maxCatchUpFrames?: number;
}

/**
 * Legacy 1.0.2 virtual board: no 0x22/0x23, firmware '1.0.2', USB 500 Hz / UART 10 Hz,
 * old tag3 modes B/P2, caps 7/3. Ignores 0x08/0x09 (unknown commands on old firmware).
 * 旧 1.0.2 虚拟板：无 0x22/0x23、无新命令；旧 B/P2 能力与旧 tag3 保持不变。
 */
export function makeL1Legacy102Sim(options: MakeL1Legacy102Options = {}): SimBoard {
  const roles = options.roles ?? [ROLE_USB, ROLE_UART];
  const uid = options.uid ?? (options.name ? uidFromText(options.name) : SIM_VECTOR_UID);
  const firstSid = options.firstSid ?? 9;
  const sources: TempDesc[] = options.withTemp === false ? [] : [{ sourceId: 1, kind: 1, periodMs: 1000 }];
  const defaults: Record<number, SimTempDefault> = {};
  if (sources.length > 0) defaults[1] = { status: 0, value: options.tempValue ?? 4230 };
  return new SimBoard({
    model: MODEL_L1,
    uid,
    rows: 12,
    cols: 12,
    boot: options.boot ?? 123,
    minor: 1,
    fmt: 1,
    mapId: 1,
    appVersion: '1.0.2',
    hwRevision: 'V1-mini',
    roles,
    maxAcqMhz: 500000,
    maxPortMhz: { [ROLE_USB]: 500000, [ROLE_UART]: 10000 },
    caps: { [ROLE_USB]: 7, [ROLE_UART]: 3 },
    modeTable: [{ mode: MODE_B, mhz: 500000 }, { mode: MODE_P2, mhz: 500000 }],
    tempSources: sources,
    tempDefaults: defaults,
    nextSid: Math.max(0, firstSid - 1),
    pattern: options.pattern ?? 'wave',
    name: options.name ?? 'L1-Legacy102',
    generation: 'legacy102',
    identity: null,
    experimental: false,
    maxCatchUpFrames: options.maxCatchUpFrames
  });
}

export { SIM_FIXED_PROFILES, SIM_PROFILE_TABLE_VERSION, type SimProfileTableFault };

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
