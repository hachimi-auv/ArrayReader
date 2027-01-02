import {
  ACK_BAD_ARGUMENT, ACK_BAD_SESSION, ACK_BUSY, ACK_FAULT, ACK_NOT_READY, ACK_OK, ACK_RATE_LIMIT,
  ACK_UNSUPPORTED, DIR_FWD, DIR_REV, T_ACK, T_DATA, T_GET_INFO, T_GET_PROFILE_STATUS, T_GET_STATUS,
  T_GET_TEMP, T_INFO, T_PING, T_PROFILE_STATUS, T_START, T_START_DIR, T_START_PROFILE, T_STATUS,
  T_STOP, T_TEMP, buildGetInfo, buildGetProfileStatus, buildGetStatus, buildGetTemp, buildPing,
  buildStart, buildStartDir, buildStartProfile, buildStop, canUseProfiles, checkProfileStart,
  classifyProfile, effectiveMaxMhz, encodeFrame, evaluateControl, evaluateRateCapability,
  evaluateRateRequest, formatMhz, identityGate, isUnipolarProfile, parseAckPayload, parseData,
  parseInfo, parseProfileStatus, parseStatus, parseTemp, profileEntries, profileEntrySemanticsProblem, StreamParser, type Ack,
  type AcquisitionStrategy, type CapabilityEvaluation, type ControlOptions, type Frame,
  type IdentityGate, type Info, type ProfileEntry, type ProfileStartCheckCode, type ProfileStatus,
  type RateStatusCode, type Status, type TempDesc, type TransportKind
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
  /** V1.1 acquisition strategy; legacy/single sessions report 'low-latency'. / V1.1 采集策略。 */
  strategy: AcquisitionStrategy;
  /** Profile id 1..9 for START_PROFILE sessions; legacy/single = 0. / 档 ID（旧路径=0）。 */
  profileId: number;
  /** Aggregated matrices per report (N); legacy/single = 1. / 聚合矩阵数。 */
  profileN: number;
  /** Profile flags (bit0 unipolar, bit1 experimental, bit2 aggregate). / 档标志位。 */
  profileFlags: number;
  /** INFO TLV 0x23 table version used by the session; legacy = 0. / 档表版本。 */
  tableVersion: number;
  /** Acquisition span in µs; legacy = 0. / 采集跨度 µs。 */
  spanUs: number;
  /** Effective integration time in ns; legacy = 0. / 有效积分 ns。 */
  integNs: number;
  /** Actual report rate in mHz acknowledged by the board. / 板端 ACK 实际回报 mHz。 */
  actualMhz: number;
  /** Effective polarity of the session. / 会话有效极性。 */
  polarity: 'bipolar' | 'unipolar';
  /** Identity snapshot at session start; null on legacy firmware without 0x22. / 身份快照。 */
  target: number | null;
  observed: number | null;
  identityStatus: number | null;
  layoutId: number | null;
  firmwareVersion: string | null;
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
  /** Deprecated: no longer a display frame rate. Kept at 0; flow/render report display metrics. */
  /** 已弃用：不再代表显示帧率，固定为 0；显示指标由 flow/render 填写。 */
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
  /** Deprecated and ignored: UI notifications are no longer throttled by the draw FPS setting. */
  /** 已弃用并忽略：UI 通知不再按绘制帧率设置节流。 */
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
  /** Omitted or 'low-latency' keeps the legacy START path; new strategies require START_PROFILE. */
  /** 省略或 'low-latency' 走旧 START；新策略走 START_PROFILE。 */
  strategy?: AcquisitionStrategy;
  /** Requested profile id; null/omitted selects the lowest announced id for the strategy. */
  profileId?: number | null;
  /** Expected TLV 0x23 version; mismatches fail before any frame is sent. / 期望档表版本。 */
  tableVersion?: number;
  /** Explicit acknowledgement required for F/U experimental profiles. / 实验档显式确认。 */
  experimentalAck?: boolean;
}

export interface RuntimeStartResult {
  ok: boolean;
  error?: RuntimeErrorInfo;
  sid?: number;
  ackMhz?: number;
  strategy?: AcquisitionStrategy;
  profileId?: number;
  profileN?: number;
  actualMhz?: number;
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
    case T_START_PROFILE: return 'START_PROFILE';
    case T_GET_PROFILE_STATUS: return 'GET_PROFILE_STATUS';
    case T_PROFILE_STATUS: return 'PROFILE_STATUS';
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
const UI_NOTIFY_INTERVAL_MS = 200;
const PROFILE_STRATEGIES: AcquisitionStrategy[] = ['precision', 'high-speed', 'extreme'];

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
  /** Latest PROFILE_STATUS 0x89 snapshot (cleared on connect/disconnect/start/stop). / 最近 0x89 快照。 */
  profileStatus: ProfileStatus | null = null;
  /** Why the latest 0x89 snapshot was rejected as inconsistent (null when none). / 最近 0x89 被拒为不一致的原因。 */
  profileStatusProblem: string | null = null;
  /** True when the accepted 0x89 snapshot describes another owner's session (read-only diagnostic only). / 接受的 0x89 属于他机会话时为真（仅只读诊断）。 */
  profileStatusRemote: boolean = false;

  private callbacks: RuntimeCallbacks;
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
  private uiTickTimer: ReturnType<typeof setInterval> | null = null;
  private pageHidden = false;
  private hiddenAtMono: number | null = null;
  private lastVisibilityChangeMono = 0;
  private visibilityListener: (() => void) | null = null;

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
    this.roleOptions = options.roleOptions ?? [1];
    this.label = options.label ?? options.id;
    this.transport.onData = (chunk) => this.handleBytes(chunk);
    this.transport.onFatal = (reason) => this.handleTransportFatal(reason);
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
      this.pageHidden = true;
      this.hiddenAtMono = performance.now();
      this.lastVisibilityChangeMono = this.hiddenAtMono;
    }
    this.bindVisibility();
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
  /** True only when a legal V1.1 table, consistent identity, layout 1 and app >= 1.1.0 are present. */
  /** 仅当档表合法非空、身份一致、布局 1 且应用版本 >= 1.1.0 时为 true。 */
  get canUseProfiles(): boolean {
    return this.info ? canUseProfiles(this.info) : false;
  }
  /** Identity gate result for the current INFO (null before handshake). / 当前身份门禁结果。 */
  getIdentityGate(): IdentityGate | null {
    return this.info ? identityGate(this.info) : null;
  }
  /** True while the page is hidden; visibility changes are handled via document or handleVisibilityChange(). */
  /** 页面是否处于隐藏状态。 */
  get isPageHidden(): boolean {
    return this.pageHidden;
  }
  /** Monotonic time when the page became hidden (null when visible). / 页面隐藏时刻。 */
  get hiddenSinceMono(): number | null {
    return this.hiddenAtMono;
  }
  /** Monotonic time of the latest visibility change. / 最近一次可见性变化时刻。 */
  get lastVisibilityChange(): number {
    return this.lastVisibilityChangeMono;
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
      // Display refresh is owned by the display pipeline; this legacy field is no longer a draw FPS.
      drawFps: 0,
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
    // State changes are reported immediately; only frame-stat notifications are throttled.
    this.callbacks.onUiUpdate?.();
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
      } else if (p.kind === T_GET_PROFILE_STATUS && frame.kind === T_PROFILE_STATUS && frame.seq === p.seq) {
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
    }
  }

  // Low-frequency UI statistics tick (~5 Hz). Frame delivery via onFrame is never throttled.
  // 低频 UI 统计节拍（约 5 Hz）；onFrame 全速率回调不受此节流影响。
  private startUiTick(): void {
    if (this.uiTickTimer !== null) return;
    this.uiTickTimer = setInterval(() => this.emitUiUpdate(), UI_NOTIFY_INTERVAL_MS);
  }

  private stopUiTick(): void {
    if (this.uiTickTimer !== null) {
      clearInterval(this.uiTickTimer);
      this.uiTickTimer = null;
    }
  }

  private emitUiUpdate(): void {
    this.callbacks.onUiUpdate?.();
  }

  private notifyUiNow(): void {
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
    this.profileStatus = null;
    this.profileStatusProblem = null;
    this.profileStatusRemote = false;
    this.admissionOk = false;
    this.admissionStatus = 'no_handshake';
    this.temps.clear();
    this.parser = new StreamParser(null);
    this.lastStopReason = '';
    this.bindVisibility();
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden' && !this.pageHidden) {
      this.handleVisibilityChange(true);
    }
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
    // V1.1 clue present: the identity gate decides admission for both legacy START and START_PROFILE.
    // 出现 V1.1 线索时身份门禁对新旧 START 同时生效；旧固件（无 0x22/0x23）走原有逻辑。
    const gate = identityGate(this.info);
    if (!gate.canStart) {
      this.admissionOk = false;
      this.admissionStatus = gate.code === 'unverified' ? 'identity_unverified'
        : gate.code === 'conflict' ? 'identity_conflict'
        : gate.code === 'layout_unsupported' ? 'layout_unsupported'
        : 'invalid_identity';
      return;
    }
    const control = evaluateControl(this.info, this.sourceKind, this.controlOptions());
    this.admissionOk = control.ok;
    this.admissionStatus = control.status;
  }

  /** Deprecated: kept for callers; UI notifications are no longer tied to draw FPS. / 已弃用：不再按绘制帧率节流。 */
  setDrawFpsProvider(_fn: () => number): void {
    // No-op: onUiUpdate runs at a fixed low-frequency statistics tick plus immediate state changes.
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
      case 'identity_unverified':
        return { code: status, key: 'error.identityUnverified', detail: 'identity gate: ' + (info?.identityProblem || 'unverified') };
      case 'identity_conflict':
        return { code: status, key: 'error.identityConflict', detail: 'target=' + (info?.identity?.target ?? '?') + ' observed=' + (info?.identity?.observed ?? '?') + ' status=' + (info?.identity?.status ?? '?') };
      case 'invalid_identity':
        return { code: status, key: 'error.invalidIdentity', detail: 'identity problem: ' + (info?.identityProblem || 'invalid') };
      case 'layout_unsupported':
        return { code: status, key: 'error.layoutUnsupported', detail: 'layout_id=' + (info?.identity?.layoutId ?? '?') };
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
    // Admission (including V1.1 identity gate) is reported before generic state errors so that
    // identity unverified/conflict always surfaces the specific error key.
    if (!this.admissionOk) return { ok: false, error: this.admissionError(this.admissionStatus) };
    // Final pre-send identity gate: never emit START or START_PROFILE when the live INFO carries a
    // contradictory/unverified V1.1 identity, even if admission state were stale. Diagnostics/STOP stay available.
    // 最终发包身份门禁：即使准入状态过期，也绝不向矛盾/未验证身份发送 START 或 START_PROFILE；诊断/STOP 保留。
    const liveGate = identityGate(info);
    if (!liveGate.canStart) return { ok: false, error: this.admissionError(this.gateStatus(liveGate.code)) };
    if (this.state !== 'idle') {
      return { ok: false, error: { code: 'bad_state', key: this.state === 'session_lost' ? 'error.ackBadSession' : 'error.unsupportedCommand', detail: 'state=' + this.state } };
    }
    const mappingErr = this.mappingError(options.mapping);
    if (mappingErr) return { ok: false, error: mappingErr };
    const useProfile = !options.single && options.strategy !== undefined && PROFILE_STRATEGIES.includes(options.strategy);
    if (useProfile) return this.startProfile(info, options);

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
      expectedIndex: 0,
      strategy: 'low-latency',
      profileId: 0,
      profileN: 1,
      profileFlags: 0,
      tableVersion: 0,
      spanUs: 0,
      integNs: 0,
      actualMhz: ack.mhz,
      polarity: 'bipolar',
      target: info.identity?.target ?? null,
      observed: info.identity?.observed ?? null,
      identityStatus: info.identity?.status ?? null,
      layoutId: info.identity?.layoutId ?? null,
      firmwareVersion: info.firmwareVersion
    };
    this.session = active;
    this.profileStatus = null;
    this.profileStatusProblem = null;
    this.profileStatusRemote = false;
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
    return { ok: true, sid: newSid, ackMhz: ack.mhz, strategy: 'low-latency', profileId: 0, profileN: 1, actualMhz: ack.mhz };
  }

  
  /**
   * V1.1 START_PROFILE path: local validation, ACK correlation/timeout/retry, generation check,
   * old-sid discard, early-DATA recovery and profile session commit.
   * V1.1 START_PROFILE：本地校验、ACK 关联/超时/重试、代次校验、旧 sid 丢弃、earlyData 与档会话提交。
   */
  private async startProfile(info: Info, options: RuntimeStartOptions): Promise<RuntimeStartResult> {
    const strategy = options.strategy as AcquisitionStrategy;
    const gate = identityGate(info);
    if (!gate.canStart) {
      const status: RateStatusCode = gate.code === 'unverified' ? 'identity_unverified'
        : gate.code === 'conflict' ? 'identity_conflict'
        : gate.code === 'layout_unsupported' ? 'layout_unsupported'
        : 'invalid_identity';
      return { ok: false, error: this.admissionError(status) };
    }
    if (!canUseProfiles(info) || !info.profileTable) {
      return { ok: false, error: { code: 'profile_unavailable', key: 'error.profileUnavailable', detail: info.profileTableProblem || 'profile table unavailable on this port' } };
    }
    const table = info.profileTable;
    let profileId: number;
    if (options.profileId === null || options.profileId === undefined) {
      const candidates = profileEntries(info).filter((e) => classifyProfile(e) === strategy).sort((a, b) => a.id - b.id);
      if (candidates.length === 0) {
        return { ok: false, error: { code: 'profile_not_found', key: 'error.profileUnavailable', detail: 'no announced profile for strategy ' + strategy } };
      }
      profileId = candidates[0]!.id;
    } else {
      profileId = options.profileId;
    }
    const check = checkProfileStart(info, {
      strategy,
      profileId,
      mode: options.mode,
      mhz: options.requestedMhz,
      tableVersion: options.tableVersion,
      experimentalAck: options.experimentalAck === true
    });
    if (!check.ok || !check.entry) {
      return { ok: false, error: this.profileStartError(check.code, check.reason, check.entry, info) };
    }
    const entry = check.entry;
    // Final pre-send gate: re-read the live INFO and atomically re-validate identity, whole-table
    // semantics, strategy/id/mode/mHz/table version/experimental acknowledgement. Any contradiction or
    // advertisement change aborts before state becomes 'starting' and before any 0x08 frame is emitted.
    // 最终发包门禁：重新读取当前 INFO，原子复核身份、整表语义、策略/ID/模式/mHz/表版本/实验确认；
    // 任何矛盾或公告变化都会在进入 starting、发送 0x08 之前中止。
    const liveInfo = this.info;
    if (!liveInfo || liveInfo !== info) {
      return { ok: false, error: { code: 'info_changed', key: 'error.ackBadSession', detail: 'INFO changed before START_PROFILE' } };
    }
    const finalGate = identityGate(liveInfo);
    if (!finalGate.canStart) {
      return { ok: false, error: this.admissionError(this.gateStatus(finalGate.code)) };
    }
    if (!canUseProfiles(liveInfo) || !liveInfo.profileTable) {
      return { ok: false, error: { code: 'profile_unavailable', key: 'error.profileUnavailable', detail: liveInfo.profileTableProblem || 'profile table unavailable on this port' } };
    }
    const badEntry = profileEntries(liveInfo).find((candidate) => profileEntrySemanticsProblem(candidate) !== '');
    if (badEntry) {
      return { ok: false, error: { code: 'profile_unavailable', key: 'error.profileUnavailable', detail: 'profile ' + badEntry.id + ' semantics: ' + profileEntrySemanticsProblem(badEntry) } };
    }
    const finalCheck = checkProfileStart(liveInfo, {
      strategy,
      profileId,
      mode: options.mode,
      mhz: options.requestedMhz,
      tableVersion: options.tableVersion,
      experimentalAck: options.experimentalAck === true
    });
    if (!finalCheck.ok || !finalCheck.entry) {
      return { ok: false, error: this.profileStartError(finalCheck.code, finalCheck.reason, finalCheck.entry, liveInfo) };
    }
    const liveEntry = finalCheck.entry;
    if (liveEntry.id !== entry.id || liveEntry.mode !== entry.mode || liveEntry.n !== entry.n
      || liveEntry.flags !== entry.flags || liveEntry.actualMhz !== entry.actualMhz
      || liveEntry.spanUs !== entry.spanUs || liveEntry.integNs !== entry.integNs
      || liveInfo.profileTable.version !== table.version) {
      return { ok: false, error: { code: 'profile_changed', key: 'error.ackBadSession', detail: 'announced profile changed before START_PROFILE' } };
    }
    const token = this.generationToken;
    const sidBefore = this.session?.sid ?? 0;
    this.lastError = null;
    this.earlyData = [];
    this.setState('starting');
    const seq = this.nextSeq();
    const frame = buildStartProfile(seq, info.boot, table.version, entry.id, entry.actualMhz);
    let response: Frame;
    try {
      response = await this.sendRequest(frame, { timeoutMs: 300, retries: 2 });
    } catch (error) {
      this.setState('idle');
      const detail = error instanceof Error ? error.message : String(error);
      const err: RuntimeErrorInfo = { code: error instanceof RequestTimeoutError ? 'start_timeout' : 'start_transport', key: 'error.startTimeout', detail: 'START_PROFILE: ' + detail };
      this.fail(err);
      return { ok: false, error: err };
    }
    if (response.kind !== T_ACK) {
      this.setState('idle');
      const err: RuntimeErrorInfo = { code: 'start_bad_response', key: 'error.startTimeout', detail: 'START_PROFILE response kind ' + response.kind };
      this.fail(err);
      return { ok: false, error: err };
    }
    let ack: Ack;
    try {
      ack = parseAckPayload(response.payload);
    } catch (error) {
      this.setState('idle');
      const err: RuntimeErrorInfo = { code: 'start_bad_response', key: 'error.startTimeout', detail: 'START_PROFILE malformed ACK: ' + (error instanceof Error ? error.message : String(error)) };
      this.fail(err);
      return { ok: false, error: err };
    }
    if (ack.original !== T_START_PROFILE) {
      this.setState('idle');
      const err: RuntimeErrorInfo = { code: 'start_bad_original', key: 'error.startTimeout', detail: 'START_PROFILE ACK original=' + ack.original };
      this.fail(err);
      return { ok: false, error: err };
    }
    if (ack.result !== ACK_OK) {
      this.setState('idle');
      const err = this.ackError(ack, 'START_PROFILE');
      this.fail(err);
      return { ok: false, error: err };
    }
    // The target, port generation and boot must not have changed while waiting for the ACK.
    if (this.generationToken !== token || (this.session?.sid ?? 0) !== sidBefore || this.info?.boot !== info.boot) {
      this.setState('idle');
      const err: RuntimeErrorInfo = { code: 'start_target_changed', key: 'error.ackBadSession', detail: 'target changed before START_PROFILE ACK' };
      this.fail(err);
      return { ok: false, error: err };
    }
    const newSid = response.sid;
    // Never accept a silently substituted rate: the ACK must carry the exact announced mHz and a fresh sid.
    if (newSid === 0 || ack.mhz <= 0 || ack.mhz !== entry.actualMhz) {
      this.setState('idle');
      const err: RuntimeErrorInfo = { code: 'start_ack_invalid', key: 'error.ackBadArg', detail: 'START_PROFILE ACK sid=' + newSid + ' mhz=' + ack.mhz + ' expected=' + entry.actualMhz };
      this.fail(err);
      return { ok: false, error: err };
    }
    // Commit: reset live buffers only after START_PROFILE was accepted.
    // 确认 START_PROFILE 成功后才清空实时缓冲，失败时不破坏当前帧。
    this.latestFrame = null;
    this.ring = [];
    this.frameTimes = [];
    this.framesReceived = 0;
    this.droppedFrames = 0;
    this.lateDuplicates = 0;
    this.invalidFrames = 0;
    this.lastSession = null;
    this.profileStatus = null;
    this.profileStatusProblem = null;
    this.profileStatusRemote = false;
    const nowMs = performance.now();
    const active: ActiveSession = {
      sid: newSid,
      mode: entry.mode,
      direction: DIR_FWD,
      requestedMhz: entry.actualMhz,
      ackMhz: ack.mhz,
      single: false,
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
      expectedIndex: 0,
      strategy,
      profileId: entry.id,
      profileN: entry.n,
      profileFlags: entry.flags,
      tableVersion: table.version,
      spanUs: entry.spanUs,
      integNs: entry.integNs,
      actualMhz: ack.mhz,
      polarity: isUnipolarProfile(entry) ? 'unipolar' : 'bipolar',
      target: info.identity?.target ?? null,
      observed: info.identity?.observed ?? null,
      identityStatus: info.identity?.status ?? null,
      layoutId: info.identity?.layoutId ?? null,
      firmwareVersion: info.firmwareVersion
    };
    this.session = active;
    this.lastPingAckMono = nowMs;
    this.setState('acquiring');
    this.startHeartbeat();
    const early = this.earlyData;
    this.earlyData = [];
    for (const earlyFrame of early) this.handleDataFrame(earlyFrame);
    this.notifyUiNow();
    return { ok: true, sid: newSid, ackMhz: ack.mhz, strategy, profileId: entry.id, profileN: entry.n, actualMhz: ack.mhz };
  }

  private profileStartError(code: ProfileStartCheckCode, reason: string, entry: ProfileEntry | null, info: Info): RuntimeErrorInfo {
    switch (code) {
      case 'identity_unverified':
      case 'identity_conflict':
      case 'invalid_identity':
      case 'layout_unsupported':
        return this.admissionError(code);
      case 'mode_mismatch':
        return { code: 'mode_mismatch', key: 'error.modeUnsupported', detail: reason };
      case 'experimental_required':
        return { code: 'experimental_required', key: 'error.experimentalRequired', detail: reason };
      case 'over_limit':
        return { code: 'rate_over_limit', key: 'error.rateOutOfRange', params: { req: formatMhz(entry?.actualMhz ?? 0), max: formatMhz(effectiveMaxMhz(info)) }, detail: reason };
      case 'ok':
      case 'profile_unavailable':
      case 'profile_not_found':
      case 'strategy_mismatch':
      case 'table_version_mismatch':
      case 'mhz_mismatch':
      default:
        return { code: code === 'ok' ? 'profile_unavailable' : code, key: 'error.profileUnavailable', detail: reason || code };
    }
  }

  /** Map an identity gate code to the admission status used by error mapping. / 身份门禁码映射到准入状态。 */
  private gateStatus(code: IdentityGate['code']): RateStatusCode {
    return code === 'unverified' ? 'identity_unverified'
      : code === 'conflict' ? 'identity_conflict'
      : code === 'layout_unsupported' ? 'layout_unsupported'
      : 'invalid_identity';
  }

  /**
   * Cross-check a 0x89 PROFILE_STATUS snapshot against the current INFO and local session.
   * Returns '' when consistent, otherwise a short reason. An inconsistent snapshot is rejected wholesale:
   * it never becomes profileStatus, never reaches archives/CSV/anomalies and never alters session fields.
   * 将 0x89 快照与当前 INFO 和本机会话交叉核验；一致返回空串，否则返回原因。不一致的快照整条拒绝：
   * 不写入 profileStatus、不进入归档/CSV/异常计数，也不改变会话字段。
   */
  private profileStatusInconsistency(info: Info, status: ProfileStatus, headerSid: number): string {
    if (status.boot !== info.boot) return 'boot ' + status.boot + ' != info boot ' + info.boot;
    const table = info.profileTable;
    if (table && status.tableVersion !== table.version) {
      return 'table_version ' + status.tableVersion + ' != announced ' + table.version;
    }
    const idleDecl = status.id === 0 && status.n === 0 && status.actualMhz === 0;
    const session = this.session;
    if (session) {
      // A live local session must be described exactly: sid, profile id/N/actual mHz, single/legacy shape.
      if (headerSid !== session.sid) return 'header sid ' + headerSid + ' != session sid ' + session.sid;
      if (session.strategy !== 'low-latency' && session.profileId !== 0) {
        if (status.id !== session.profileId) return 'id ' + status.id + ' != session profile ' + session.profileId;
        if (status.n !== session.profileN) return 'n ' + status.n + ' != session n ' + session.profileN;
        if (status.actualMhz !== session.actualMhz) return 'actual_mhz ' + status.actualMhz + ' != session ' + session.actualMhz;
        const announced = table?.entries.find((entry) => entry.id === session.profileId);
        if (!announced) return 'session profile ' + session.profileId + ' is not announced by INFO';
        if (announced.n !== session.profileN || announced.actualMhz !== session.actualMhz) {
          return 'announced profile ' + session.profileId + ' disagrees with session';
        }
        return '';
      }
      if (session.single) {
        if (!(status.id === 0 && status.n === 1 && status.actualMhz === 0)) {
          return 'single session but snapshot reports id=' + status.id + ' n=' + status.n + ' actual_mhz=' + status.actualMhz;
        }
        return '';
      }
      if (!(status.id === 0 && status.n === 1 && status.actualMhz === session.ackMhz)) {
        return 'legacy session but snapshot reports id=' + status.id + ' n=' + status.n + ' actual_mhz=' + status.actualMhz + ' (ack ' + session.ackMhz + ')';
      }
      return '';
    }
    // No local session: idle/stopped must be all-zero with header sid 0. An active-looking snapshot may
    // describe another host/role's session (read-only diagnostics, existing dual-port behavior); accept it
    // only when it exactly matches an announced profile or the single/legacy shape and has a header sid,
    // and flag it remote so it never counts as this host's session/recording state.
    // 无本机会话：空闲/停止必须全零且头 sid=0。活动形状的快照可能描述他机/他角色会话（只读诊断，兼容既有双口行为），
    // 仅当与公告档表或单次/旧连续形状完全一致且头 sid 非零时接受，并标记 remote，绝不当作本机会话/录制状态。
    if (idleDecl) return headerSid === 0 ? '' : 'idle snapshot has non-zero header sid ' + headerSid;
    if (headerSid === 0) return 'active snapshot reports header sid 0';
    if (status.id === 0) {
      if (status.n === 0) return 'snapshot reports n=0 with actual_mhz ' + status.actualMhz;
      if (status.n !== 1) return 'legacy/single snapshot reports n=' + status.n;
      // id=0,N=1 is a valid remote single (mHz=0) or legacy continuous (mHz>0) shape; mHz is unsigned.
      return '';
    }
    if (status.actualMhz <= 0) return 'active snapshot reports non-positive actual_mhz ' + status.actualMhz;
    if (table?.entries.some((entry) => entry.id === status.id && entry.n === status.n && entry.actualMhz === status.actualMhz)) return '';
    // The owner may run a profile from the other port role's table (e.g. role 1 USB id4 while this role-2 UART
    // INFO only announces id1). Without the owner's table, validate the protocol-level profile shape instead:
    // ID1-6 aggregate P2 require N>=2, ID7 non-aggregate P2 and ID8/9 F/U require N=1, active mHz > 0; id=0
    // is single (N=1, mHz=0) or legacy continuous (N=1, mHz>0). Anything else is contradictory.
    // 拥有者可能运行另一端口角色的档表（如 role1 USB id4，而本 role2 UART INFO 只公告 id1）。拿不到对方档表时
    // 按协议级形状校验：ID1–6 聚合 P2 须 N>=2，ID7 非聚合 P2 与 ID8/9 F/U 须 N=1，活动 mHz>0；
    // id=0 为单次（N=1,mHz=0）或旧连续（N=1,mHz>0）。其余形状均视为矛盾。
    if (status.id < 1 || status.id > 9) return 'snapshot profile id ' + status.id + ' is outside 1..9';
    if (status.id <= 6) {
      return status.n >= 2 ? '' : 'aggregate profile ' + status.id + ' reports n=' + status.n + ' (requires >=2)';
    }
    return status.n === 1 ? '' : 'profile ' + status.id + ' reports n=' + status.n + ' (requires 1)';
  }

  /**
   * Read-only GET_PROFILE_STATUS 0x09 -> 0x89. Only sent when canUseProfiles; never renews the heartbeat lease
   * or changes the session/state. Snapshots are cleared on connect/disconnect/start/stop to avoid stale diagnostics.
   * 只读 0x09→0x89 查询：仅 canUseProfiles 时发送，不续租、不改会话；连接/启动/停止时清空旧快照。
   */
  async requestProfileStatus(): Promise<{ ok: boolean; status?: ProfileStatus; error?: RuntimeErrorInfo }> {
    const info = this.info;
    if (!info || !canUseProfiles(info)) {
      return { ok: false, error: { code: 'profile_unavailable', key: 'error.profileUnavailable', detail: 'GET_PROFILE_STATUS requires a legal V1.1 profile table and consistent identity' } };
    }
    // Read-only diagnostics are also allowed while rejected (e.g. another host owns the board);
    // identity-rejected boards never reach here because canUseProfiles is false.
    if (!['idle', 'acquiring', 'single', 'rejected'].includes(this.state)) {
      return { ok: false, error: { code: 'busy', key: 'error.unsupportedCommand', detail: 'state=' + this.state } };
    }
    const token = this.generationToken;
    const seq = this.nextSeq();
    let frame: Frame;
    try {
      frame = await this.sendRequest(buildGetProfileStatus(seq), { timeoutMs: 300, retries: 1 });
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      const err: RuntimeErrorInfo = {
        code: error instanceof RequestTimeoutError ? 'profile_status_timeout' : 'profile_status_transport',
        key: 'error.timeout',
        detail: 'GET_PROFILE_STATUS: ' + detail
      };
      return { ok: false, error: err };
    }
    if (this.generationToken !== token || !this.info || this.info.boot !== info.boot) {
      return { ok: false, error: { code: 'profile_status_stale', key: 'error.ackBadSession', detail: 'connection changed during GET_PROFILE_STATUS' } };
    }
    if (frame.kind === T_ACK) {
      try {
        return { ok: false, error: this.ackError(parseAckPayload(frame.payload), 'GET_PROFILE_STATUS') };
      } catch {
        return { ok: false, error: { code: 'profile_status_bad_response', key: 'error.unknown', detail: 'malformed ACK for GET_PROFILE_STATUS' } };
      }
    }
    if (frame.kind !== T_PROFILE_STATUS) {
      return { ok: false, error: { code: 'profile_status_bad_response', key: 'error.unknown', detail: 'response kind=' + frame.kind } };
    }
    try {
      const status = parseProfileStatus(frame);
      if (status.boot !== info.boot) {
        const bootProblem = 'boot ' + status.boot + ' != info boot ' + info.boot;
        this.profileStatus = null;
        this.profileStatusProblem = bootProblem;
        this.profileStatusRemote = false;
        this.notifyUiNow();
        return { ok: false, error: { code: 'profile_status_inconsistent', key: 'error.profileStatusMismatch', detail: bootProblem } };
      }
      const mismatch = this.profileStatusInconsistency(info, status, frame.sid);
      if (mismatch) {
        this.profileStatus = null;
        this.profileStatusProblem = mismatch;
        this.profileStatusRemote = false;
        this.notifyUiNow();
        return { ok: false, error: { code: 'profile_status_inconsistent', key: 'error.profileStatusMismatch', detail: mismatch } };
      }
      this.profileStatus = status;
      this.profileStatusProblem = null;
      this.profileStatusRemote = !this.session && !(status.id === 0 && status.n === 0 && status.actualMhz === 0);
      this.notifyUiNow();
      return { ok: true, status };
    } catch (error) {
      return { ok: false, error: { code: 'profile_status_bad_response', key: 'error.unknown', detail: error instanceof Error ? error.message : String(error) } };
    }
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
    this.profileStatus = null;
    this.profileStatusProblem = null;
    this.profileStatusRemote = false;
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
    this.profileStatus = null;
    this.profileStatusProblem = null;
    this.profileStatusRemote = false;
    this.stopHeartbeat();
    this.stopSingleTimer();
    this.setState('session_lost');
    this.fail(error);
    this.callbacks.onSessionLost?.(error);
    this.notifyUiNow();
  }

  async stop(): Promise<RuntimeStopResult> {
    if (this.state === 'disconnected' || this.state === 'error' || this.state === 'idle') {
      return { ok: true };
    }
    if (this.state === 'session_lost') {
      return { ok: false, error: { code: 'session_lost', key: 'error.stopTimeout', detail: 'session already interrupted' } };
    }
    if (this.state === 'starting' || this.state === 'stopping') {
      return { ok: false, error: { code: 'busy', key: 'error.unsupportedCommand', detail: 'state=' + this.state } };
    }
    if (this.state === 'rejected') {
      // Identity-rejected connections still allow safe STOP (protocol allows STOP when not ready).
      // 身份被拒时仍允许安全 STOP（协议允许未就绪时 STOP），旧拒绝类型保持不发。
      return this.identityDenied() ? this.sendSafeStop() : { ok: true };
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
      this.profileStatus = null;
      this.profileStatusProblem = null;
      this.profileStatusRemote = false;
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
    this.profileStatus = null;
    this.profileStatusProblem = null;
    this.profileStatusRemote = false;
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
    this.profileStatus = null;
    this.profileStatusProblem = null;
    this.profileStatusRemote = false;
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
    this.startUiTick();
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
    this.stopUiTick();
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
    // While hidden, browser timer throttling must not falsely kill a session; the lease is checked on resume.
    // 页面隐藏时定时器降频不得误杀会话；恢复可见时再按心跳窗口判定。
    if (this.pageHidden) return;
    if (this.state !== 'acquiring' || !this.session) return;
    const elapsed = performance.now() - this.lastPingAckMono;
    if (elapsed > HEARTBEAT_TIMEOUT_MS) {
      this.loseSession(
        { code: 'heartbeat_timeout', key: 'error.pingTimeout', detail: 'no PING ACK for ' + Math.round(elapsed) + ' ms' },
        'heartbeat_timeout'
      );
    }
  }

  private identityDenied(): boolean {
    return this.admissionStatus === 'identity_unverified' || this.admissionStatus === 'identity_conflict'
      || this.admissionStatus === 'invalid_identity' || this.admissionStatus === 'layout_unsupported';
  }

  /** Safe STOP for identity-rejected connections: the protocol allows STOP even when the board is not ready. */
  /** 身份门禁拒绝时仍发送 STOP 做安全停机；板端未就绪时也允许 STOP。 */
  private async sendSafeStop(): Promise<RuntimeStopResult> {
    const token = this.generationToken;
    try {
      const response = await this.sendRequest(buildStop(this.nextSeq(), 0), { timeoutMs: 300, retries: 1 });
      if (this.generationToken !== token) return { ok: true };
      if (response.kind !== T_ACK) return { ok: true };
      const ack = parseAckPayload(response.payload);
      if (ack.original !== T_STOP) return { ok: true };
      if (ack.result === ACK_OK || ack.result === ACK_BAD_SESSION) {
        // ACK OK or BAD_SESSION both mean no session owned by this host remains; state stays 'rejected'.
        // ACK OK 或 BAD_SESSION 均表示本机无残留会话；state 保持 'rejected'，不清身份错误。
        this.notifyUiNow();
        return { ok: true };
      }
      const err = this.ackError(ack, 'STOP');
      this.fail(err);
      return { ok: false, error: err };
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      const err: RuntimeErrorInfo = { code: error instanceof RequestTimeoutError ? 'stop_timeout' : 'stop_transport', key: 'error.stopTimeout', detail: 'identity-rejected safe STOP: ' + detail };
      this.fail(err);
      return { ok: false, error: err };
    }
  }

  /** Bind the document visibility listener when available; tests call handleVisibilityChange() directly. */
  private bindVisibility(): void {
    if (this.visibilityListener !== null) return;
    if (typeof document === 'undefined' || typeof document.addEventListener !== 'function') return;
    this.visibilityListener = () => {
      this.handleVisibilityChange(typeof document !== 'undefined' && document.visibilityState === 'hidden');
    };
    document.addEventListener('visibilitychange', this.visibilityListener);
  }

  private unbindVisibility(): void {
    if (this.visibilityListener !== null && typeof document !== 'undefined' && typeof document.removeEventListener === 'function') {
      document.removeEventListener('visibilitychange', this.visibilityListener);
    }
    this.visibilityListener = null;
  }

  /**
   * Tab visibility handling: record the hidden timestamp; on resume, if an acquiring session's heartbeat lease
   * expired (> 2100 ms since the last PING ACK), lose it safely (visible alert, no auto-restart). Hidden time never
   * marks DATA frames as dropped: drop accounting stays sequence based. PING keeps running while hidden if scheduled.
   * 标签页隐藏/恢复：隐藏时记录时刻且不误杀；恢复时若距上次 PING ACK 超过 2100ms 则安全停机、告警、不自动续采；
   * 隐藏时间不计入丢帧（丢帧只按 DATA 序号缺口）；隐藏期间若 PING 仍被调度则继续。
   */
  handleVisibilityChange(hidden: boolean): void {
    const now = performance.now();
    if (hidden) {
      if (!this.pageHidden) {
        this.pageHidden = true;
        this.hiddenAtMono = now;
      }
      this.lastVisibilityChangeMono = now;
      return;
    }
    const wasHidden = this.pageHidden;
    const hiddenAt = this.hiddenAtMono;
    this.pageHidden = false;
    this.hiddenAtMono = null;
    this.lastVisibilityChangeMono = now;
    if (!wasHidden) return;
    const s = this.session;
    if (!s || this.state !== 'acquiring') return;
    const elapsed = now - this.lastPingAckMono;
    if (elapsed > HEARTBEAT_TIMEOUT_MS) {
      const hiddenFor = hiddenAt !== null ? Math.max(0, now - hiddenAt) : 0;
      this.loseSession({
        code: 'heartbeat_timeout',
        key: 'error.pingTimeout',
        detail: 'no PING ACK for ' + Math.round(elapsed) + ' ms after page became visible (hidden ' + Math.round(hiddenFor) + ' ms)'
      }, 'heartbeat_timeout');
      return;
    }
    // Still inside the lease window: refresh the lease immediately and resume statistics.
    this.pingTick();
    this.notifyUiNow();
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
      this.profileStatus = null;
      this.profileStatusProblem = null;
      this.profileStatusRemote = false;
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
    this.unbindVisibility();
    this.pageHidden = false;
    this.hiddenAtMono = null;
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
    this.profileStatus = null;
    this.profileStatusProblem = null;
    this.profileStatusRemote = false;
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
