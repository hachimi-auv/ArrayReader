import {
  ACK_BAD_ARGUMENT, ACK_BAD_SESSION, ACK_BUSY, ACK_FAULT, ACK_NOT_READY, ACK_OK, ACK_RATE_LIMIT,
  ACK_UNSUPPORTED, DIR_FWD, DIR_REV, T_ACK, T_DATA, T_GET_INFO, T_GET_STATUS, T_GET_TEMP, T_INFO,
  T_PING, T_START, T_START_DIR, T_STATUS, T_STOP, T_TEMP, buildGetInfo, buildGetStatus, buildGetTemp,
  buildPing, buildStart, buildStartDir, buildStop, encodeFrame, evaluateControl, evaluateRateCapability,
  evaluateRateRequest, formatMhz, parseAckPayload, parseData, parseInfo, parseStatus, parseTemp,
  StreamParser, type Ack, type Frame, type Info, type RateStatusCode, type Status, type TempDesc,
  type TransportKind, type CapabilityEvaluation, type ControlOptions
} from '../protocol';
import type { FrozenMapping, StoredFrame, TempEventRecord } from '../../app/domain';
import type { Transport } from '../transport/transport';

export type RuntimeConnectionState =
  | 'disconnected' | 'handshaking' | 'rejected' | 'idle' | 'starting'
  | 'acquiring' | 'single' | 'stopping' | 'session_lost' | 'error';

export interface RuntimeErrorInfo {
  code: string;
  key: string;
  params?: Record<string, string | number>;
  detail?: string;
}

export interface RuntimeSessionInfo {
  sid: number;
  mode: number;
  direction: number;
  requestedMhz: number;
  ackMhz: number;
  single: boolean;
  boot: number;
  role: number;
  protocolMinor: number;
  startedMonoMs: number;
  startedEpochUs: number;
  mapping: FrozenMapping | null;
  lastFrameIndex: number | null;
  frameCount: number;
  droppedFrames: number;
  firstFrameMonoMs: number | null;
  endedAtEpochUs?: number;
  endReason?: 'host_stop' | 'single_done' | 'heartbeat_timeout' | 'transport' | 'stop_unconfirmed' | 'single_timeout';
}

export interface RuntimeTempState {
  sourceId: number;
  kind: number;
  periodMs: number;
  status: number;
  centiC: number | null;
  sampleUs: number | null;
  sampleAgeUs: number | null;
  receivedMonoMs: number;
  receivedEpochUs: number;
  receivedHostRelUs: number;
  boot: number;
  simulated: boolean;
  firmwareVersion: string | null;
}

export interface RuntimeMetrics {
  framesReceived: number;
  droppedFrames: number;
  lateDuplicates: number;
  invalidFrames: number;
  badCrc: number;
  badHeader: number;
  parserUnknown: number;
  parserExpired: number;
  effectiveFps: number;
  drawFps: number;
  pending: boolean;
  peerBoot: number | null;
  lastStopReason: string;
}

export interface RuntimeCallbacks {
  onState?: (state: RuntimeConnectionState) => void;
  onUiUpdate?: () => void;
  onFrame?: (frame: StoredFrame, meta: { gapBefore: number; session: RuntimeSessionInfo }) => void;
  onTemp?: (event: TempEventRecord) => void;
  onSessionLost?: (error: RuntimeErrorInfo) => void;
  onError?: (error: RuntimeErrorInfo) => void;
}

export interface RuntimeOptions {
  id: string;
  sourceKind: TransportKind;
  transport: Transport;
  callbacks?: RuntimeCallbacks;
  drawFpsProvider?: () => number;
  roleOptions?: number[];
  label?: string;
}

export interface RuntimeStartOptions {
  mode: number;
  direction: number;
  requestedMhz: number;
  single: boolean;
  mapping?: FrozenMapping | null;
}

export interface RuntimeStartResult {
  ok: boolean;
  error?: RuntimeErrorInfo;
  sid?: number;
  ackMhz?: number;
}

export interface RuntimeStopResult {
  ok: boolean;
  error?: RuntimeErrorInfo;
}

export interface RuntimeConnectResult {
  ok: boolean;
  error?: RuntimeErrorInfo;
}

class RequestTimeoutError extends Error {
  constructor(readonly kind: number, readonly attempts: number) {
    super('No response for ' + frameName(kind) + ' after ' + attempts + ' attempts');
    this.name = 'RequestTimeoutError';
  }
}

class RequestSkippedError extends Error {
  constructor() {
    super('request skipped');
    this.name = 'RequestSkippedError';
  }
}

class RequestFailedError extends Error {
  constructor(message: string, readonly causeError?: unknown) {
    super(message);
    this.name = 'RequestFailedError';
  }
}

function frameName(kind: number): string {
  switch (kind) {
    case T_GET_INFO: return 'GET_INFO';
    case T_START: return 'START';
    case T_START_DIR: return 'START_DIR';
    case T_STOP: return 'STOP';
    case T_PING: return 'PING';
    case T_GET_STATUS: return 'GET_STATUS';
    case T_GET_TEMP: return 'GET_TEMP';
    default: return '0x' + kind.toString(16);
  }
}

const ACK_ERROR_KEYS: Record<number, { key: string; code: string }> = {
  [ACK_BUSY]: { key: 'error.ackBusy', code: 'ack_busy' },
  [ACK_BAD_SESSION]: { key: 'error.ackBadSession', code: 'ack_bad_session' },
  [ACK_RATE_LIMIT]: { key: 'error.ackRateLimit', code: 'ack_rate_limit' },
  [ACK_UNSUPPORTED]: { key: 'error.ackUnsupported', code: 'ack_unsupported' },
  [ACK_NOT_READY]: { key: 'error.ackNotReady', code: 'ack_not_ready' },
  [ACK_BAD_ARGUMENT]: { key: 'error.ackBadArg', code: 'ack_bad_argument' },
  [ACK_FAULT]: { key: 'error.ackFault', code: 'ack_fault' }
};

const RING_CAPACITY = 6000;
const PING_INTERVAL_MS = 500;
const HEARTBEAT_TIMEOUT_MS = 2100;
const SINGLE_TIMEOUT_MS = 6000;

interface PendingRequest {
  seq: number;
  kind: number;
  bytes: Uint8Array;
  resolve: (frame: Frame) => void;
  reject: (error: Error) => void;
  timer: ReturnType<typeof setTimeout> | null;
  attemptsLeft: number;
  totalAttempts: number;
  timeoutMs: number;
  bestEffort: boolean;
}

interface ActiveSession extends RuntimeSessionInfo {
  lastSeq: number | null;
  expectedIndex: number;
}

/**
 * Per-board connection and acquisition state machine shared by simulation and Web Serial.
 * 每块板独立的连接/采集状态机；真实串口与模拟器共用协议解析、心跳、计时与错误处理。
 */
export class BoardRuntime {
  readonly id: string;
  readonly sourceKind: TransportKind;
  readonly transport: Transport;
  readonly label: string;
  readonly roleOptions: number[];

  info: Info | null = null;
  state: RuntimeConnectionState = 'disconnected';
  lastError: RuntimeErrorInfo | null = null;
  lastSession: RuntimeSessionInfo | null = null;
  admissionStatus: RateStatusCode = 'no_board';
  admissionOk = false;
  remoteBusy = false;
  statusSnapshot: Status | null = null;
  connectionGeneration = 0;
  portGeneration = 0;
  lastStopReason = '';

  private callbacks: RuntimeCallbacks;
  private drawFpsProvider: () => number;
  private parser = new StreamParser(null);
  private seq = randomSeq();
  private pending: PendingRequest | null = null;
  private pendingWaiters: Array<() => void> = [];
  private controlWaiting = 0;

  private session: ActiveSession | null = null;
  private ring: StoredFrame[] = [];
  private latestFrame: StoredFrame | null = null;
  private frameTimes: number[] = [];
  private framesReceived = 0;
  private droppedFrames = 0;
  private lateDuplicates = 0;
  private invalidFrames = 0;
  private uiNotifyCount = 0;
  private uiNotifyWindowStart = 0;
  private drawFps = 0;
  private lastUiNotifyMono = 0;
  private uiTimer: ReturnType<typeof setTimeout> | null = null;

  private simPollTimer: ReturnType<typeof setInterval> | null = null;
  private pingTimer: ReturnType<typeof setInterval> | null = null;
  private watchdogTimer: ReturnType<typeof setInterval> | null = null;
  private tempTimer: ReturnType<typeof setInterval> | null = null;
  private tempInitialTimer: ReturnType<typeof setTimeout> | null = null;
  private singleTimer: ReturnType<typeof setTimeout> | null = null;
  private lastPingAckMono = 0;
  private tempEventCounter = 1;
  private temps = new Map<number, RuntimeTempState>();
  private earlyData: Frame[] = [];
  private connecting = false;
  private closing = false;
  private connectedMonoMs = 0;

  constructor(options: RuntimeOptions) {
    this.id = options.id;
    this.sourceKind = options.sourceKind;
    this.transport = options.transport;
    this.callbacks = options.callbacks ?? {};
    this.drawFpsProvider = options.drawFpsProvider ?? (() => 30);
    this.roleOptions = options.roleOptions ?? [1];
    this.label = options.label ?? options.id;
    this.transport.onData = (chunk) => this.handleBytes(chunk);
    this.transport.onFatal = (reason) => this.handleTransportFatal(reason);
  }

  // ------------------------------------------------------------------ accessors
  get activeSession(): RuntimeSessionInfo | null {
    return this.session ? this.publicSession(this.session) : null;
  }
  get latest(): StoredFrame | null {
    return this.latestFrame;
  }
  get isAcquiring(): boolean {
    return this.state === 'acquiring' || this.state === 'single' || this.state === 'starting' || this.state === 'stopping';
  }
  get isActiveCapture(): boolean {
    return this.state === 'acquiring' || this.state === 'single' || this.state === 'starting' || this.state === 'stopping';
  }
  get currentRole(): number {
    return this.info?.role ?? this.transport.role;
  }
  get generationToken(): string {
    return this.connectionGeneration + ':' + this.portGeneration + ':' + (this.info?.boot ?? 0);
  }

  getRecentFrames(limit = RING_CAPACITY): StoredFrame[] {
    return limit >= this.ring.length ? this.ring.slice() : this.ring.slice(-limit);
  }

  getLatestFrame(): StoredFrame | null {
    return this.latestFrame;
  }

  getTemps(): RuntimeTempState[] {
    return Array.from(this.temps.values());
  }

  getMetrics(now = performance.now()): RuntimeMetrics {
    const cutoff = now - 2000;
    while (this.frameTimes.length > 0 && this.frameTimes[0]! < cutoff) this.frameTimes.shift();
    const ref = this.session?.firstFrameMonoMs ?? this.session?.startedMonoMs ?? now;
    const span = Math.max(0.25, Math.min(2, (now - ref) / 1000));
    const effectiveFps = this.session && this.frameTimes.length > 0 ? this.frameTimes.length / span : 0;
    return {
      framesReceived: this.framesReceived,
      droppedFrames: this.droppedFrames,
      lateDuplicates: this.lateDuplicates,
      invalidFrames: this.invalidFrames,
      badCrc: this.parser.badCrc,
      badHeader: this.parser.badHeader,
      parserUnknown: this.parser.unknown,
      parserExpired: this.parser.expired,
      effectiveFps,
      drawFps: this.drawFps,
      pending: this.pending !== null,
      peerBoot: this.statusSnapshot?.boot ?? null,
      lastStopReason: this.lastStopReason
    };
  }

  private publicSession(s: ActiveSession): RuntimeSessionInfo {
    const { lastSeq: _lastSeq, expectedIndex: _expectedIndex, ...pub } = s;
    return { ...pub, mapping: s.mapping };
  }

  private setState(state: RuntimeConnectionState): void {
    if (this.state === state) return;
    this.state = state;
    this.callbacks.onState?.(state);
  }

  private fail(error: RuntimeErrorInfo, notifyError = true): void {
    this.lastError = error;
    if (notifyError) this.callbacks.onError?.(error);
  }

  private nowEpochUs(): number {
    return Math.round((performance.timeOrigin + performance.now()) * 1000);
  }

  // ------------------------------------------------------------------ request machinery
  private nextSeq(): number {
    this.seq = this.seq === 0xffffffff ? 1 : this.seq + 1;
    if (this.seq === 0) this.seq = 1;
    return this.seq;
  }

  private wakePendingWaiters(): void {
    const waiters = this.pendingWaiters;
    this.pendingWaiters = [];
    for (const w of waiters) w();
  }

  private clearPending(): void {
    if (!this.pending) return;
    if (this.pending.timer !== null) clearTimeout(this.pending.timer);
    const waiterWake = this.pendingWaiters.length > 0;
    this.pending = null;
    if (waiterWake) this.wakePendingWaiters();
  }

  private resolvePending(frame: Frame): void {
    const p = this.pending;
    if (!p) return;
    if (p.timer !== null) clearTimeout(p.timer);
    this.pending = null;
    p.resolve(frame);
    this.wakePendingWaiters();
  }

  private rejectPending(error: Error): void {
    const p = this.pending;
    if (!p) return;
    if (p.timer !== null) clearTimeout(p.timer);
    this.pending = null;
    p.reject(error);
    this.wakePendingWaiters();
  }

  private async waitForPendingSlot(bestEffort: boolean): Promise<void> {
    if (bestEffort) {
      if (this.pending || this.controlWaiting > 0) throw new RequestSkippedError();
      return;
    }
    this.controlWaiting++;
    try {
      while (this.pending) {
        await new Promise<void>((resolve) => {
          this.pendingWaiters.push(resolve);
          // Guard against a lost wake-up if the pending request resolved between checks.
          setTimeout(() => {
            const idx = this.pendingWaiters.indexOf(resolve);
            if (idx >= 0 && !this.pending) {
              this.pendingWaiters.splice(idx, 1);
              resolve();
            }
          }, 350);
        });
      }
    } finally {
      this.controlWaiting = Math.max(0, this.controlWaiting - 1);
    }
  }

  private sendRequest(frame: Frame, options: { timeoutMs?: number; retries?: number; bestEffort?: boolean } = {}): Promise<Frame> {
    const bytes = encodeFrame(frame);
    const timeoutMs = options.timeoutMs ?? 300;
    const retries = options.retries ?? 2;
    const bestEffort = options.bestEffort === true;
    return new Promise<Frame>((resolve, reject) => {
      const start = async (): Promise<void> => {
        try {
          await this.waitForPendingSlot(bestEffort);
        } catch (error) {
          reject(error);
          return;
        }
        if (this.closing) {
          reject(new RequestFailedError('transport closing'));
          return;
        }
        const pending: PendingRequest = {
          seq: frame.seq,
          kind: frame.kind,
          bytes,
          resolve,
          reject,
          timer: null,
          attemptsLeft: retries,
          totalAttempts: retries + 1,
          timeoutMs,
          bestEffort
        };
        this.pending = pending;
        const attempt = (): void => {
          if (this.pending !== pending) return;
          if (pending.timer !== null) clearTimeout(pending.timer);
          pending.timer = setTimeout(() => this.onRequestTimeout(pending), timeoutMs);
          this.transport.write(bytes).catch((error) => {
            if (this.pending === pending) this.rejectPending(new RequestFailedError(error instanceof Error ? error.message : String(error), error));
          });
        };
        attempt();
      };
      void start();
    });
  }

  private onRequestTimeout(pending: PendingRequest): void {
    if (this.pending !== pending) return;
    if (pending.attemptsLeft > 0) {
      pending.attemptsLeft--;
      if (pending.timer !== null) clearTimeout(pending.timer);
      pending.timer = setTimeout(() => this.onRequestTimeout(pending), pending.timeoutMs);
      this.transport.write(pending.bytes).catch((error) => {
        if (this.pending === pending) this.rejectPending(new RequestFailedError(error instanceof Error ? error.message : String(error), error));
      });
      return;
    }
    this.rejectPending(new RequestTimeoutError(pending.kind, pending.totalAttempts));
  }

  // ------------------------------------------------------------------ inbound frames
  private handleBytes(chunk: Uint8Array): void {
    if (this.closing) return;
    let frames: Frame[];
    try {
      frames = this.parser.feed(chunk);
    } catch (error) {
      this.callbacks.onError?.({ code: 'parser', key: 'error.unknown', detail: error instanceof Error ? error.message : String(error) });
      return;
    }
    for (const frame of frames) this.handleFrame(frame);
  }

  private handleFrame(frame: Frame): void {
    const p = this.pending;
    if (p) {
      if (frame.kind === T_ACK) {
        try {
          const ack = parseAckPayload(frame.payload);
          if (frame.seq === p.seq && ack.original === p.kind) {
            this.resolvePending(frame);
            return;
          }
        } catch {
          // Ignore malformed ACK payload; pending request will time out.
        }
      } else if (p.kind === T_GET_INFO && frame.kind === T_INFO && frame.seq === p.seq) {
        this.resolvePending(frame);
        return;
      } else if (p.kind === T_GET_STATUS && frame.kind === T_STATUS && frame.seq === p.seq) {
        this.resolvePending(frame);
        return;
      } else if (p.kind === T_GET_TEMP && frame.kind === T_TEMP && frame.seq === p.seq) {
        this.resolvePending(frame);
        return;
      }
    }
    if (frame.kind === T_DATA) {
      this.handleDataFrame(frame);
      return;
    }
    if (frame.kind === T_INFO) {
      // Unsolicited INFO does not automatically resume or alter a session; record diagnostics only.
      return;
    }
    if (frame.kind === T_STATUS) {
      try {
        const s = parseStatus(frame);
        if (this.info && s.boot === this.info.boot) this.statusSnapshot = s;
      } catch {
        // ignore malformed status
      }
    }
  }

  private handleDataFrame(frame: Frame): void {
    const s = this.session;
    const info = this.info;
    if (this.state === 'starting' && !s) {
      // DATA can arrive in the same serial chunk as the START ACK; preserve it until the ACK is processed.
      // 首帧可能与 START ACK 同包到达；先缓存，等 ACK 处理后按新会话校验。
      if (this.earlyData.length < 16) this.earlyData.push(frame);
      return;
    }
    if (!s || !info || (this.state !== 'acquiring' && this.state !== 'single')) return;
    if (frame.sid !== s.sid) {
      this.lateDuplicates++;
      return;
    }
    let gap = 0;
    if (s.lastSeq === null) {
      // DATA sequences start at 0 in a session. A first frame far ahead is stale/foreign, not a gap.
      if (frame.seq > 1_000_000) {
        this.lateDuplicates++;
        return;
      }
      gap = frame.seq;
    } else {
      const expected = (s.lastSeq + 1) >>> 0;
      const delta = (frame.seq - expected) >>> 0;
      if (delta >= 0x80000000) {
        // Duplicate or late frame; never allow it to overwrite current state.
        this.lateDuplicates++;
        return;
      }
      gap = delta;
    }
    let codes: Uint16Array;
    try {
      codes = parseData(frame, info, s.sid);
    } catch {
      this.invalidFrames++;
      return;
    }
    if (gap > 0) {
      s.droppedFrames += gap;
      s.expectedIndex += gap;
      this.droppedFrames += gap;
    }
    const index = s.expectedIndex;
    s.expectedIndex++;
    s.lastSeq = frame.seq;
    s.lastFrameIndex = index;
    const nowPerf = performance.now();
    const hostRelUs = Math.max(0, Math.round((nowPerf - s.startedMonoMs) * 1000));
    const hostEpochUs = this.nowEpochUs();
    const stored: StoredFrame = {
      index,
      seq: frame.seq,
      deviceUsRaw: frame.us >>> 0,
      hostRelUs,
      hostEpochUs,
      codes
    };
    s.frameCount++;
    this.framesReceived++;
    if (s.firstFrameMonoMs === null) s.firstFrameMonoMs = nowPerf;
    this.latestFrame = stored;
    this.ring.push(stored);
    if (this.ring.length > RING_CAPACITY) this.ring.shift();
    this.frameTimes.push(nowPerf);
    while (this.frameTimes.length > 0 && this.frameTimes[0]! < nowPerf - 2000) this.frameTimes.shift();
    this.callbacks.onFrame?.(stored, { gapBefore: gap, session: this.publicSession(s) });
    if (s.single) {
      this.finishSingle(s);
    } else {
      this.scheduleUiNotify();
    }
  }

  private scheduleUiNotify(): void {
    if (this.uiTimer !== null) return;
    const fps = Math.max(1, Math.min(60, this.drawFpsProvider() || 30));
    const interval = 1000 / fps;
    const wait = Math.max(0, interval - (performance.now() - this.lastUiNotifyMono));
    this.uiTimer = setTimeout(() => {
      this.uiTimer = null;
      this.emitUiUpdate();
    }, wait);
  }

  private emitUiUpdate(): void {
    const now = performance.now();
    if (this.uiNotifyWindowStart === 0 || now - this.uiNotifyWindowStart > 1000) {
      this.uiNotifyWindowStart = now;
      this.uiNotifyCount = 1;
    } else {
      this.uiNotifyCount++;
      if (now - this.uiNotifyWindowStart >= 900) {
        this.drawFps = this.uiNotifyCount / ((now - this.uiNotifyWindowStart) / 1000);
      }
    }
    this.lastUiNotifyMono = now;
    this.callbacks.onUiUpdate?.();
  }

  private notifyUiNow(): void {
    if (this.uiTimer !== null) {
      clearTimeout(this.uiTimer);
      this.uiTimer = null;
    }
    this.emitUiUpdate();
  }

  // ------------------------------------------------------------------ connect / handshake
  canSwitchRole(role: number): boolean {
    return this.sourceKind === 'sim' && this.roleOptions.includes(role) && !this.isActiveCapture && !this.connecting;
  }

  async switchRole(role: number): Promise<RuntimeConnectResult> {
    if (this.sourceKind !== 'sim') return { ok: false, error: { code: 'unsupported', key: 'error.unsupportedCommand' } };
    if (this.isActiveCapture) return { ok: false, error: { code: 'busy', key: 'serial.switchRoleBusy' } };
    if (!this.roleOptions.includes(role)) return { ok: false, error: { code: 'no_role', key: 'serial.identityMismatch', params: { reason: 'role not available' } } };
    this.portGeneration++;
    return this.connect(role);
  }

  async connect(role?: number): Promise<RuntimeConnectResult> {
    if (this.connecting) return { ok: false, error: { code: 'busy', key: 'error.unsupportedCommand' } };
    if (this.isActiveCapture) {
      return { ok: false, error: { code: 'active', key: 'serial.switchRoleBusy' } };
    }
    this.connecting = true;
    this.closing = false;
    this.cancelPending(new RequestFailedError('reconnect'));
    this.stopHeartbeat();
    this.stopSingleTimer();
    this.stopTempPolling();
    this.connectionGeneration++;
    this.lastError = null;
    this.earlyData = [];
    this.info = null;
    this.session = null;
    this.lastSession = null;
    this.ring = [];
    this.latestFrame = null;
    this.frameTimes = [];
    this.framesReceived = 0;
    this.droppedFrames = 0;
    this.lateDuplicates = 0;
    this.invalidFrames = 0;
    this.remoteBusy = false;
    this.statusSnapshot = null;
    this.admissionOk = false;
    this.admissionStatus = 'no_handshake';
    this.temps.clear();
    this.parser = new StreamParser(null);
    this.lastStopReason = '';
    this.setState('handshaking');
    try {
      if (this.sourceKind === 'sim') {
        if (role !== undefined && this.transport.setRole) {
          try {
            this.transport.setRole(role);
          } catch (error) {
            const err: RuntimeErrorInfo = { code: 'role_switch', key: 'serial.identityMismatch', params: { reason: error instanceof Error ? error.message : String(error) } };
            this.setState('error');
            this.fail(err);
            return { ok: false, error: err };
          }
        }
        await this.transport.open();
        this.startSimPolling();
      } else {
        try {
          await this.transport.open();
        } catch (error) {
          const name = (error as { name?: string } | null)?.name ?? '';
          const detail = error instanceof Error ? error.message : String(error);
          const err: RuntimeErrorInfo = {
            code: 'transport_open',
            key: name === 'NetworkError' || name === 'InvalidStateError' ? 'serial.busy' : 'serial.driver',
            detail
          };
          this.setState('error');
          this.fail(err);
          return { ok: false, error: err };
        }
      }
      this.connectedMonoMs = performance.now();
      let infoFrame: Frame;
      try {
        infoFrame = await this.sendRequest(buildGetInfo(this.nextSeq()), { timeoutMs: 300, retries: 3 });
      } catch (error) {
        const detail = error instanceof Error ? error.message : String(error);
        const err: RuntimeErrorInfo = {
          code: error instanceof RequestTimeoutError ? 'info_timeout' : 'info_transport',
          key: 'serial.invalidInfo',
          params: { reason: detail },
          detail
        };
        this.setState('error');
        this.fail(err);
        return { ok: false, error: err };
      }
      if (infoFrame.kind === T_ACK) {
        const ack = parseAckPayload(infoFrame.payload);
        const mapped = ACK_ERROR_KEYS[ack.result] ?? { key: 'error.ackFault', code: 'ack_error' };
        const err: RuntimeErrorInfo = { code: mapped.code, key: mapped.key, detail: 'GET_INFO ACK result ' + ack.result };
        this.setState('error');
        this.fail(err);
        return { ok: false, error: err };
      }
      let info: Info;
      try {
        info = parseInfo(infoFrame);
      } catch (error) {
        const detail = error instanceof Error ? error.message : String(error);
        const err: RuntimeErrorInfo = { code: 'info_invalid', key: 'serial.invalidInfo', params: { reason: detail }, detail };
        this.setState('error');
        this.fail(err);
        return { ok: false, error: err };
      }
      this.info = info;
      this.parser.setDataLen(info.dataLen);
      // GET_STATUS is read-only and may be unavailable on old firmware; do not let it block handshake.
      try {
        const sf = await this.sendRequest(buildGetStatus(this.nextSeq()), { timeoutMs: 300, retries: 1 });
        if (sf.kind === T_STATUS) {
          const st = parseStatus(sf);
          if (st.boot === info.boot) {
            this.statusSnapshot = st;
            this.remoteBusy = st.state !== 0;
          }
        }
      } catch {
        // Non-fatal; keep diagnostics unavailable.
      }
      this.recomputeAdmission();
      if (!this.admissionOk) {
        this.setState('rejected');
        const err = this.admissionError(this.admissionStatus);
        this.fail(err, false);
      } else {
        this.setState('idle');
      }
      this.startTempPolling();
      this.lastPingAckMono = performance.now();
      this.callbacks.onUiUpdate?.();
      return { ok: true };
    } finally {
      this.connecting = false;
    }
  }

  /** Re-read STATUS without starting/stopping anything. Used by Device health refresh and busy recovery. */
  async refreshStatus(): Promise<{ ok: boolean; error?: RuntimeErrorInfo }> {
    if (!this.info || this.state === 'handshaking' || this.connecting) return { ok: false, error: { code: 'no_handshake', key: 'error.noDevice' } };
    try {
      const sf = await this.sendRequest(buildGetStatus(this.nextSeq()), { timeoutMs: 300, retries: 1 });
      const st = parseStatus(sf);
      if (st.boot === this.info.boot) {
        this.statusSnapshot = st;
        this.remoteBusy = st.state !== 0 && !this.session;
        this.recomputeAdmission();
        if (this.state === 'rejected' && this.admissionOk) {
          this.setState('idle');
          this.startTempPolling();
        }
      }
      return { ok: true };
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      return { ok: false, error: { code: 'status_timeout', key: 'health.statusFetch', params: { reason: detail }, detail } };
    }
  }

  private controlOptions(): ControlOptions {
    return {
      boardPresent: true,
      conflict: this.remoteBusy ? 'remote_busy' : '',
      controllable: true
    };
  }

  private recomputeAdmission(): void {
    if (!this.info) {
      this.admissionOk = false;
      this.admissionStatus = 'no_handshake';
      return;
    }
    const control = evaluateControl(this.info, this.sourceKind, this.controlOptions());
    this.admissionOk = control.ok;
    this.admissionStatus = control.status;
  }

  setDrawFpsProvider(fn: () => number): void {
    this.drawFpsProvider = fn;
  }

  // ------------------------------------------------------------------ start / stop
  private mappingError(mapping: FrozenMapping | null | undefined): RuntimeErrorInfo | null {
    if (!mapping || !this.info) return null;
    if (mapping.boardRows !== this.info.rows || mapping.boardCols !== this.info.cols) {
      return { code: 'mapping_stale', key: 'error.mappingStale' };
    }
    if (mapping.rowToSensor.length !== this.info.rows || mapping.colToSensor.length !== this.info.cols) {
      return { code: 'mapping_stale', key: 'error.mappingStale' };
    }
    return null;
  }

  private rateErrorFor(code: string | undefined, cap: CapabilityEvaluation, requestedMhz: number): RuntimeErrorInfo {
    switch (code) {
      case 'over_limit':
        return { code: 'rate_over_limit', key: 'error.rateOutOfRange', params: { req: formatMhz(requestedMhz), max: formatMhz(cap.limit_mhz) } };
      case 'zero':
      case 'rate_zero':
        return { code: 'rate_zero', key: 'error.rateNotPositive' };
      case 'zero_limit':
      case 'max_zero':
        return { code: 'rate_max_zero', key: 'error.rateMaxZero' };
      case 'single_disabled':
        return { code: 'single_disabled', key: 'error.capsSingle' };
      case 'continuous_disabled':
        return { code: 'continuous_disabled', key: 'error.capsContinuous' };
      case 'mode_unsupported':
      case 'direction_unsupported':
        return { code: 'mode_unsupported', key: 'error.modeUnsupported' };
      case 'single_unsupported':
        return { code: 'single_unsupported', key: 'error.capsSingle' };
      case 'not_controllable':
      case 'readonly':
      case 'no_board':
      case 'no_handshake':
        return { code: 'no_control', key: 'error.noDevice' };
      default:
        return { code: 'rate_invalid', key: 'error.rateInvalid', params: { reason: code ?? 'invalid' } };
    }
  }

  private admissionError(status: RateStatusCode): RuntimeErrorInfo {
    const info = this.info;
    switch (status) {
      case 'sim_spoofed':
        return { code: status, key: 'serial.simDeclared' };
      case 'unregistered_model':
        return { code: status, key: 'serial.unknownModel', params: { model: info?.model ?? '?' } };
      case 'unregistered_configuration':
        return { code: status, key: 'serial.identityMismatch', params: { reason: 'L1 requires 12×12, fmt 1, map 1 and fixed FWD' } };
      case 'invalid_bidir':
        return { code: status, key: 'serial.identityMismatch', params: { reason: 'invalid bidirectional extension' } };
      case 'invalid_mode_table':
        return { code: status, key: 'serial.identityMismatch', params: { reason: 'invalid mode table' } };
      case 'conflict':
        return { code: status, key: 'error.ackBusy' };
      case 'mode_unsupported':
        return { code: status, key: 'error.modeUnsupported' };
      default:
        return { code: status, key: 'error.modeUnsupported' };
    }
  }

  private ackError(ack: Ack, context: string): RuntimeErrorInfo {
    const mapped = ACK_ERROR_KEYS[ack.result] ?? { key: 'error.ackFault', code: 'ack_error' };
    return { code: mapped.code, key: mapped.key, detail: context + ' ACK result=' + ack.result + ' reserved=' + ack.reserved };
  }

  async start(options: RuntimeStartOptions): Promise<RuntimeStartResult> {
    const info = this.info;
    if (!info) return { ok: false, error: { code: 'no_handshake', key: 'error.noDevice' } };
    if (this.state !== 'idle') {
      return { ok: false, error: { code: 'bad_state', key: this.state === 'session_lost' ? 'error.ackBadSession' : 'error.unsupportedCommand', detail: 'state=' + this.state } };
    }
    if (!this.admissionOk) return { ok: false, error: this.admissionError(this.admissionStatus) };
    const mappingErr = this.mappingError(options.mapping);
    if (mappingErr) return { ok: false, error: mappingErr };

    const single = options.single;
    const requestedMhz = single ? 0 : options.requestedMhz;
    const capability = evaluateRateCapability(info, this.sourceKind, options.mode, options.direction, single, this.controlOptions());
    const effectiveRequestMhz = single ? 0 : options.requestedMhz;
    const request = evaluateRateRequest(capability, effectiveRequestMhz, single);
    if (!request.ok) {
      const err = this.rateErrorFor(request.code, capability, options.requestedMhz);
      return { ok: false, error: err };
    }
    if (info.bidir && ![DIR_FWD, DIR_REV].includes(options.direction)) {
      return { ok: false, error: { code: 'direction_unsupported', key: 'error.modeUnsupported' } };
    }
    const token = this.generationToken;
    const sidBefore = this.session?.sid ?? 0;
    this.lastError = null;
    this.earlyData = [];
    this.setState('starting');
    const seq = this.nextSeq();
    const startKind = info.bidir ? T_START_DIR : T_START;
    let frame: Frame;
    if (info.bidir) {
      frame = buildStartDir(seq, info.boot, options.mode, single, info.fmt, requestedMhz, info.mapId, info.bidir.profileId, info.bidir.profileRev, options.direction);
    } else {
      frame = buildStart(seq, info.boot, options.mode, single, info.fmt, requestedMhz);
    }
    let response: Frame;
    try {
      response = await this.sendRequest(frame, { timeoutMs: 300, retries: 2 });
    } catch (error) {
      this.setState('idle');
      const detail = error instanceof Error ? error.message : String(error);
      const err: RuntimeErrorInfo = { code: error instanceof RequestTimeoutError ? 'start_timeout' : 'start_transport', key: 'error.startTimeout', detail };
      this.fail(err);
      return { ok: false, error: err };
    }
    if (response.kind !== T_ACK) {
      this.setState('idle');
      const err: RuntimeErrorInfo = { code: 'start_bad_response', key: 'error.startTimeout', detail: 'response kind ' + response.kind };
      this.fail(err);
      return { ok: false, error: err };
    }
    const ack = parseAckPayload(response.payload);
    if (ack.original !== startKind) {
      this.setState('idle');
      const err: RuntimeErrorInfo = { code: 'start_bad_original', key: 'error.startTimeout', detail: 'ACK original=' + ack.original };
      this.fail(err);
      return { ok: false, error: err };
    }
    if (ack.result !== ACK_OK) {
      this.setState('idle');
      const err = this.ackError(ack, 'START');
      this.fail(err);
      return { ok: false, error: err };
    }
    // Verify target and port generation did not change while waiting for ACK.
    if (this.generationToken !== token || (this.session?.sid ?? 0) !== sidBefore) {
      this.setState('idle');
      const err: RuntimeErrorInfo = { code: 'start_target_changed', key: 'error.ackBadSession', detail: 'target changed before START ACK' };
      this.fail(err);
      return { ok: false, error: err };
    }
    const newSid = response.sid;
    if (newSid === 0 || (single && ack.mhz !== 0) || (!single && ack.mhz <= 0)) {
      this.setState('idle');
      const err: RuntimeErrorInfo = { code: 'start_ack_invalid', key: 'error.ackBadArg', detail: 'ACK sid=' + newSid + ' mhz=' + ack.mhz };
      this.fail(err);
      return { ok: false, error: err };
    }
    // From here on the new session is committed; reset live buffers only after START was accepted.
    // 确认 START 成功后才清空实时缓冲，失败时不破坏当前帧。
    this.latestFrame = null;
    this.ring = [];
    this.frameTimes = [];
    this.framesReceived = 0;
    this.droppedFrames = 0;
    this.lateDuplicates = 0;
    this.invalidFrames = 0;
    this.lastSession = null;
    const nowMs = performance.now();
    const active: ActiveSession = {
      sid: newSid,
      mode: options.mode,
      direction: options.direction,
      requestedMhz: requestedMhz,
      ackMhz: ack.mhz,
      single,
      boot: info.boot,
      role: info.role,
      protocolMinor: info.minor,
      startedMonoMs: nowMs,
      startedEpochUs: this.nowEpochUs(),
      mapping: options.mapping ?? null,
      lastFrameIndex: null,
      frameCount: 0,
      droppedFrames: 0,
      firstFrameMonoMs: null,
      lastSeq: null,
      expectedIndex: 0
    };
    this.session = active;
    this.lastPingAckMono = nowMs;
    this.setState(single ? 'single' : 'acquiring');
    if (single) {
      this.singleTimer = setTimeout(() => {
        if (this.state === 'single' && this.session?.sid === active.sid) {
          const err: RuntimeErrorInfo = { code: 'single_timeout', key: 'error.timeout', detail: 'single acquisition returned no frame' };
          this.loseSession(err, 'single_timeout');
        }
      }, SINGLE_TIMEOUT_MS);
    } else {
      this.startHeartbeat();
    }
    const early = this.earlyData;
    this.earlyData = [];
    for (const earlyFrame of early) this.handleDataFrame(earlyFrame);
    this.callbacks.onUiUpdate?.();
    return { ok: true, sid: newSid, ackMhz: ack.mhz };
  }

  private finishSingle(s: ActiveSession): void {
    if (!this.session || this.session.sid !== s.sid) return;
    if (this.singleTimer !== null) {
      clearTimeout(this.singleTimer);
      this.singleTimer = null;
    }
    s.endedAtEpochUs = this.nowEpochUs();
    s.endReason = 'single_done';
    this.lastSession = this.publicSession(s);
    this.session = null;
    this.lastStopReason = 'single_done';
    this.stopHeartbeat();
    this.setState('idle');
    this.notifyUiNow();
  }

  private loseSession(error: RuntimeErrorInfo, reason: RuntimeSessionInfo['endReason']): void {
    const s = this.session;
    if (!s) return;
    s.endedAtEpochUs = this.nowEpochUs();
    s.endReason = reason;
    this.lastSession = this.publicSession(s);
    this.lastStopReason = reason ?? 'session_lost';
    this.session = null;
    this.stopHeartbeat();
    this.stopSingleTimer();
    this.setState('session_lost');
    this.fail(error);
    this.callbacks.onSessionLost?.(error);
    this.notifyUiNow();
  }

  async stop(): Promise<RuntimeStopResult> {
    if (this.state === 'idle' || this.state === 'rejected' || this.state === 'disconnected' || this.state === 'error') {
      return { ok: true };
    }
    if (this.state === 'session_lost') {
      return { ok: false, error: { code: 'session_lost', key: 'error.stopTimeout', detail: 'session already interrupted' } };
    }
    if (this.state === 'starting' || this.state === 'stopping') {
      return { ok: false, error: { code: 'busy', key: 'error.unsupportedCommand', detail: 'state=' + this.state } };
    }
    const s = this.session;
    if (!s) {
      this.setState('idle');
      return { ok: true };
    }
    const token = this.generationToken;
    this.setState('stopping');
    this.stopHeartbeat();
    let response: Frame;
    try {
      response = await this.sendRequest(buildStop(this.nextSeq(), s.sid), { timeoutMs: 300, retries: 2 });
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      const err: RuntimeErrorInfo = { code: error instanceof RequestTimeoutError ? 'stop_timeout' : 'stop_transport', key: 'error.stopTimeout', detail };
      s.endedAtEpochUs = this.nowEpochUs();
      s.endReason = 'stop_unconfirmed';
      this.lastSession = this.publicSession(s);
      this.lastStopReason = 'stop_unconfirmed';
      this.session = null;
      this.stopSingleTimer();
      this.setState('session_lost');
      this.fail(err);
      this.callbacks.onSessionLost?.(err);
      this.notifyUiNow();
      return { ok: false, error: err };
    }
    if (response.kind !== T_ACK) {
      const err: RuntimeErrorInfo = { code: 'stop_bad_response', key: 'error.stopTimeout', detail: 'non-ACK stop response' };
      return this.handleStopUnconfirmed(s, err);
    }
    const ack = parseAckPayload(response.payload);
    if (ack.original !== T_STOP || ack.result !== ACK_OK || response.sid !== s.sid) {
      const err = ack.result === ACK_OK
        ? { code: 'stop_sid_mismatch', key: 'error.stopTimeout', detail: 'STOP ACK sid=' + response.sid + ' expected=' + s.sid } as RuntimeErrorInfo
        : this.ackError(ack, 'STOP');
      return this.handleStopUnconfirmed(s, err);
    }
    // Even if the target generation changed while waiting, ACK proved stop for this sid; do not restart.
    void token;
    s.endedAtEpochUs = this.nowEpochUs();
    s.endReason = 'host_stop';
    this.lastSession = this.publicSession(s);
    this.lastStopReason = 'host_stop';
    this.lastError = null;
    this.session = null;
    this.stopSingleTimer();
    this.setState('idle');
    this.notifyUiNow();
    return { ok: true };
  }

  private handleStopUnconfirmed(s: ActiveSession, err: RuntimeErrorInfo): RuntimeStopResult {
    s.endedAtEpochUs = this.nowEpochUs();
    s.endReason = 'stop_unconfirmed';
    this.lastSession = this.publicSession(s);
    this.lastStopReason = 'stop_unconfirmed';
    this.session = null;
    this.stopSingleTimer();
    this.setState('session_lost');
    this.fail(err);
    this.callbacks.onSessionLost?.(err);
    this.notifyUiNow();
    return { ok: false, error: err };
  }

  // ------------------------------------------------------------------ heartbeat and temperature
  private startHeartbeat(): void {
    this.stopHeartbeat();
    this.pingTimer = setInterval(() => this.pingTick(), PING_INTERVAL_MS);
    this.watchdogTimer = setInterval(() => this.watchdogTick(), 250);
  }

  private stopHeartbeat(): void {
    if (this.pingTimer !== null) {
      clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
    if (this.watchdogTimer !== null) {
      clearInterval(this.watchdogTimer);
      this.watchdogTimer = null;
    }
  }

  private stopSingleTimer(): void {
    if (this.singleTimer !== null) {
      clearTimeout(this.singleTimer);
      this.singleTimer = null;
    }
  }

  private pingTick(): void {
    const s = this.session;
    if (this.state !== 'acquiring' || !s || this.pending || this.controlWaiting > 0) return;
    const seq = this.nextSeq();
    void this.sendRequest(buildPing(seq, s.sid), { timeoutMs: 300, retries: 0, bestEffort: true })
      .then((frame) => {
        if (!this.session || this.session.sid !== s.sid) return;
        if (frame.kind !== T_ACK) return;
        const ack = parseAckPayload(frame.payload);
        if (ack.original !== T_PING) return;
        if (ack.result === ACK_OK && frame.sid === s.sid) {
          this.lastPingAckMono = performance.now();
        } else if (ack.result === ACK_BAD_SESSION) {
          this.loseSession({ code: 'ack_bad_session', key: 'error.pingTimeout', detail: 'PING ACK BAD_SESSION' }, 'heartbeat_timeout');
        }
      })
      .catch(() => {
        // Timeouts are evaluated by the watchdog; no immediate session loss on one missed PING.
      });
  }

  private watchdogTick(): void {
    if (this.state !== 'acquiring' || !this.session) return;
    const elapsed = performance.now() - this.lastPingAckMono;
    if (elapsed > HEARTBEAT_TIMEOUT_MS) {
      this.loseSession(
        { code: 'heartbeat_timeout', key: 'error.pingTimeout', detail: 'no PING ACK for ' + Math.round(elapsed) + ' ms' },
        'heartbeat_timeout'
      );
    }
  }

  private startTempPolling(): void {
    this.stopTempPolling();
    if (!this.info || this.info.tempSources.length === 0 || this.info.minor < 1) return;
    if (!this.admissionOk) return;
    this.tempInitialTimer = setTimeout(() => void this.pollTemperature(), 250);
    this.tempTimer = setInterval(() => void this.pollTemperature(), 1000);
  }

  private stopTempPolling(): void {
    if (this.tempInitialTimer !== null) {
      clearTimeout(this.tempInitialTimer);
      this.tempInitialTimer = null;
    }
    if (this.tempTimer !== null) {
      clearInterval(this.tempTimer);
      this.tempTimer = null;
    }
  }

  private async pollTemperature(): Promise<void> {
    const info = this.info;
    if (!info || info.tempSources.length === 0) return;
    if (!['idle', 'acquiring', 'single'].includes(this.state)) return;
    if (this.pending || this.controlWaiting > 0 || this.connecting) return;
    const seq = this.nextSeq();
    try {
      const frame = await this.sendRequest(buildGetTemp(seq), { timeoutMs: 100, retries: 0, bestEffort: true });
      if (frame.kind !== T_TEMP) return;
      const parsed = parseTemp(frame, info, seq, info.role, 0);
      const nowMono = performance.now();
      const nowEpochUs = this.nowEpochUs();
      const active = this.session;
      const refMono = active ? active.startedMonoMs : this.connectedMonoMs;
      const hostRelUs = Math.max(0, Math.round((nowMono - refMono) * 1000));
      for (const val of parsed.values) {
        const desc = info.tempSources.find((d) => d.sourceId === val.sourceId);
        if (!desc) continue;
        const valid = val.status === 0 && val.value !== null;
        const sampleAge = valid && val.sampleUs !== null ? ((frame.us - val.sampleUs) >>> 0) : null;
        this.temps.set(val.sourceId, {
          sourceId: val.sourceId,
          kind: desc.kind,
          periodMs: desc.periodMs,
          status: val.status,
          centiC: valid ? val.value : null,
          sampleUs: val.sampleUs,
          sampleAgeUs: sampleAge,
          receivedMonoMs: nowMono,
          receivedEpochUs: nowEpochUs,
          receivedHostRelUs: hostRelUs,
          boot: parsed.boot,
          simulated: this.sourceKind === 'sim',
          firmwareVersion: info.firmwareVersion
        });
        const event: TempEventRecord = {
          seq: this.tempEventCounter++,
          sourceId: val.sourceId,
          sourceKind: desc.kind,
          status: val.status,
          centiC: valid ? (val.value as number) : 0,
          sampleUs: val.sampleUs ?? 0,
          receivedUs: frame.us,
          hostRelUs,
          hostEpochUs: nowEpochUs,
          boot: parsed.boot,
          simulated: this.sourceKind === 'sim',
          firmwareVersion: info.firmwareVersion ?? undefined
        };
        this.callbacks.onTemp?.(event);
      }
      this.callbacks.onUiUpdate?.();
    } catch {
      // Temperature is an independent read-only extension; a failed poll never blocks acquisition.
    }
  }

  // ------------------------------------------------------------------ transport helpers and teardown
  private startSimPolling(): void {
    if (this.simPollTimer !== null) return;
    this.simPollTimer = setInterval(() => {
      if (!this.closing && this.sourceKind === 'sim') this.transport.poll();
    }, 2);
  }

  private stopSimPolling(): void {
    if (this.simPollTimer !== null) {
      clearInterval(this.simPollTimer);
      this.simPollTimer = null;
    }
  }

  private cancelPending(error: Error): void {
    if (this.pending) this.rejectPending(error);
  }

  private handleTransportFatal(reason: string): void {
    if (this.closing || this.state === 'disconnected') return;
    const err: RuntimeErrorInfo = { code: 'transport_fatal', key: 'serial.readError', params: { reason }, detail: reason };
    if (this.session) {
      this.loseSession(err, 'transport');
    } else {
      this.cancelPending(new RequestFailedError(reason));
      this.stopHeartbeat();
      this.stopTempPolling();
      this.stopSimPolling();
      this.stopSingleTimer();
      this.setState('error');
      this.fail(err);
    }
  }

  async disconnect(): Promise<void> {
    this.closing = true;
    if (this.session) {
      try {
        await this.stop();
      } catch {
        // Force close below regardless of stop outcome.
      }
    }
    this.cancelPending(new RequestFailedError('disconnect'));
    this.stopHeartbeat();
    this.stopTempPolling();
    this.stopSimPolling();
    this.stopSingleTimer();
    if (this.uiTimer !== null) {
      clearTimeout(this.uiTimer);
      this.uiTimer = null;
    }
    try {
      await this.transport.close();
    } catch {
      // Port may already be gone; state is still disconnected.
    }
    this.session = null;
    this.lastSession = null;
    this.info = null;
    this.latestFrame = null;
    this.ring = [];
    this.frameTimes = [];
    this.temps.clear();
    this.statusSnapshot = null;
    this.remoteBusy = false;
    this.admissionOk = false;
    this.admissionStatus = 'no_board';
    this.lastStopReason = '';
    this.parser = new StreamParser(null);
    this.lastError = null;
    this.earlyData = [];
    this.setState('disconnected');
    this.callbacks.onUiUpdate?.();
  }

  setSimDropNext(count = 1): boolean {
    if (this.sourceKind !== 'sim' || !this.transport.dropNextFrames) return false;
    this.transport.dropNextFrames(count);
    return true;
  }

  /** For tests/diagnostics: current public session or last session. */
  getSessionForDisplay(): RuntimeSessionInfo | null {
    return this.session ? this.publicSession(this.session) : this.lastSession;
  }

  getLedgerSize(): number {
    return this.ring.length;
  }
}

function randomSeq(): number {
  try {
    const buf = new Uint32Array(1);
    crypto.getRandomValues(buf);
    const v = buf[0]! % 0x7fffffff;
    return v === 0 ? 1 : v;
  } catch {
    return Math.floor(Math.random() * 0x7fffffff) + 1;
  }
}

export type { TempDesc };