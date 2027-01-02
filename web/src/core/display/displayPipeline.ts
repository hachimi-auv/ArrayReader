// Display pipeline: one rAF loop per board with absolute-deadline pacing, latest-frame-only drawing,
// no duplicate frame counting, background pause without catch-up, and display/communication-separated stats.
// 显示管线：每板一个 rAF 循环，绝对截止时间节拍，只画最新帧，同帧不重复计数，后台暂停不补画，
// 显示跳过与通信丢帧分开统计。
import { resolveDisplayClock, isBrowserDisplayEnvironment, type DisplayClock } from './clock';
import {
  DEFAULT_DETECTED_HZ, detectDisplayHzShared, effectiveDisplayCap, getDetectedDisplayHz,
  normalizeDetectedHz, normalizeDisplayRefreshSetting, onDetectedDisplayHzChange,
  type DisplayRefreshSetting
} from './refresh';

export interface DisplayDrawEvent<TFrame = unknown> {
  /** The latest received frame that is now displayed (unique; never drawn twice). / 本次绘制的最新帧（唯一，不重复绘制）。 */
  frame: TFrame;
  /** Monotonic accepted-frame sequence number (unique frames only). / 唯一帧序号。 */
  frameSeq: number;
  /** rAF timestamp for this draw in ms. / 本次绘制的 rAF 时间戳 ms。 */
  drawTimeMs: number;
  /** Clock now (ms) at draw start. / 绘制开始时钟 ms。 */
  nowMs: number;
  /** Receive (publish) to draw-start latency in ms. / 收帧到绘制开始延迟 ms。 */
  latencyMs: number;
  /** Frames accepted since the previous draw that were superseded (never drawn). / 自上次绘制后被覆盖的帧数。 */
  supersededSinceLastDraw: number;
  receivedFrames: number;
  drawnFrames: number;
  /** receivedFrames - drawnFrames: frames not displayed (superseded / paused / hidden). / 未显示帧数。 */
  displaySkipped: number;
  /** Actual completed draws per second over roughly the last second. / 最近约 1 秒实际绘制 FPS。 */
  renderFps: number;
  /** Effective display cap in Hz used for absolute-deadline pacing. / 当前有效显示上限 Hz。 */
  targetHz: number;
  detectedHz: number;
}

export interface DisplayStatsSummary {
  receivedFrames: number;
  duplicateFrames: number;
  drawnFrames: number;
  displaySkipped: number;
  pending: boolean;
  renderFps: number;
  averageRenderFps: number;
  targetHz: number;
  detectedHz: number;
  /** Serialized display setting: 'auto' or the numeric Hz value as a string ('30' | '60' | ...). / 序列化显示设置。 */
  setting: string;
  paused: boolean;
  hidden: boolean;
  running: boolean;
  elapsedMs: number;
  lastDrawAtMs: number | null;
  dataAgeMs: number | null;
  longTasks: number;
  longTaskMs: number;
  maxDrawMs: number;
  stalls: number;
  listenerErrors: number;
}

export interface DisplayStats extends DisplayStatsSummary {
  drawMsP50: number | null;
  drawMsP95: number | null;
  drawMsP99: number | null;
  drawIntervalMsP50: number | null;
  drawIntervalMsP95: number | null;
  drawIntervalMsP99: number | null;
  drawIntervalMsMax: number | null;
  latencyMsP50: number | null;
  latencyMsP95: number | null;
  latencyMsP99: number | null;
  latencyMsMax: number | null;
  rafIntervalMsP50: number | null;
  rafIntervalMsP95: number | null;
  rafIntervalMsP99: number | null;
  sampleCounts: { drawIntervals: number; drawDurations: number; latencies: number; rafIntervals: number; drawTimes: number };
}

export interface DisplayPipelineOptions<TFrame = unknown> {
  /** Display refresh setting; default 'auto' (follow detected rate). / 显示刷新设置，默认 auto。 */
  setting?: DisplayRefreshSetting | number | string;
  /** Detected panel refresh Hz; when omitted the shared detector is followed. / 检测到的屏幕刷新率；省略时跟随共享检测。 */
  detectedHz?: number;
  /** Called once per actual draw (inside rAF). Keep light. / 每次实际绘制调用一次（在 rAF 内），保持轻量。 */
  onDraw?: (event: DisplayDrawEvent<TFrame>) => void;
  /** Called for every accepted frame at full rate. / 每个唯一收帧全速率调用。 */
  onPublish?: (frame: TFrame, frameSeq: number, receivedAtMs: number) => void;
  /** Draw durations at or above this are long tasks; draw intervals above it are stalls. / 长任务阈值 ms。 */
  longTaskMs?: number;
  /** Per-metric sample ring capacity. / 每项统计样本环容量。 */
  maxSamples?: number;
  /** Injectable clock for deterministic tests. / 测试可注入时钟。 */
  clock?: Partial<DisplayClock>;
}

export interface DisplaySummaryOptions {
  /** Override the clock used for fps/age calculations (tests). / 测试可覆盖当前时钟。 */
  nowMs?: number;
}

interface PendingFrame<TFrame> {
  frame: TFrame;
  seq: number;
  receivedAtMs: number;
}

class SampleRing {
  private readonly data: Float64Array;
  private head = 0;
  private length = 0;
  constructor(capacity: number) {
    this.data = new Float64Array(Math.max(8, Math.floor(capacity)));
  }
  push(value: number): void {
    this.data[this.head] = value;
    this.head = (this.head + 1) % this.data.length;
    if (this.length < this.data.length) this.length++;
  }
  clear(): void {
    this.head = 0;
    this.length = 0;
  }
  get size(): number {
    return this.length;
  }
  toArray(): number[] {
    const out: number[] = new Array(this.length);
    const cap = this.data.length;
    const start = (this.head - this.length + cap) % cap;
    for (let i = 0; i < this.length; i++) out[i] = this.data[(start + i) % cap]!;
    return out;
  }
}

function quantileSorted(sorted: readonly number[], q: number): number | null {
  if (sorted.length === 0) return null;
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  const a = sorted[lo]!;
  const b = sorted[hi]!;
  return a + (b - a) * (pos - lo);
}

function ringQuantiles(ring: SampleRing): { p50: number | null; p95: number | null; p99: number | null; max: number | null } {
  const arr = ring.toArray().sort((a, b) => a - b);
  return {
    p50: quantileSorted(arr, 0.5),
    p95: quantileSorted(arr, 0.95),
    p99: quantileSorted(arr, 0.99),
    max: arr.length > 0 ? arr[arr.length - 1]! : null
  };
}

/** Stable identity for duplicate-frame suppression (index+seq+epoch+device time). / 重复帧判定标识。 */
function frameIdentity(frame: unknown): string | null {
  if (frame !== null && typeof frame === 'object') {
    const f = frame as { index?: unknown; seq?: unknown; hostEpochUs?: unknown; deviceUsRaw?: unknown };
    if (typeof f.index === 'number' && typeof f.seq === 'number') {
      const epoch = typeof f.hostEpochUs === 'number' ? f.hostEpochUs : '';
      const device = typeof f.deviceUsRaw === 'number' ? f.deviceUsRaw : '';
      return f.index + ':' + f.seq + ':' + epoch + ':' + device;
    }
  }
  return null;
}

export class DisplayPipeline<TFrame = unknown> {
  private readonly clock: DisplayClock;
  private settingValue: DisplayRefreshSetting;
  private detectedValue: number;
  private drawSink: ((event: DisplayDrawEvent<TFrame>) => void) | undefined;
  private publishSink: ((frame: TFrame, frameSeq: number, receivedAtMs: number) => void) | undefined;
  private readonly drawListeners = new Set<(event: DisplayDrawEvent<TFrame>) => void>();
  private readonly publishListeners = new Set<(frame: TFrame, frameSeq: number, receivedAtMs: number) => void>();
  private unsubVisibility: (() => void) | null = null;
  private unsubDetectedHz: (() => void) | null = null;
  private longTaskMs: number;

  private pending: PendingFrame<TFrame> | null = null;
  private lastAcceptedKey: string | null = null;
  private lastAcceptedObject: TFrame | null = null;
  private frameSeqValue = 0;
  private acceptedSinceLastDraw = 0;
  private lastDrawnFrameValue: TFrame | null = null;
  private lastDrawnReceivedAtMs: number | null = null;
  private rafHandle: number | null = null;
  private anchorTs: number | null = null;
  private lastSlot = -1;
  private prevRafTs: number | null = null;
  private hiddenFlag: boolean;
  private pausedByUser = false;
  private destroyed = false;

  // Monotonic counters / 累计计数
  private receivedFrames = 0;
  private duplicateFrames = 0;
  private drawnFrames = 0;
  private stalls = 0;
  private longTasks = 0;
  private maxDrawMs = 0;
  private listenerErrors = 0;
  private firstPublishAtMs: number | null = null;
  private prevDrawAtMs: number | null = null;

  // Bounded sample rings / 有界统计样本环
  private readonly drawIntervals: SampleRing;
  private readonly drawDurations: SampleRing;
  private readonly latencies: SampleRing;
  private readonly rafIntervals: SampleRing;
  private readonly drawTimes: SampleRing;

  constructor(options: DisplayPipelineOptions<TFrame> = {}) {
    this.clock = resolveDisplayClock(options.clock);
    this.longTaskMs = Number.isFinite(options.longTaskMs) && (options.longTaskMs ?? 0) > 0 ? Number(options.longTaskMs) : 50;
    const capacity = Number.isFinite(options.maxSamples) && (options.maxSamples ?? 0) >= 16 ? Math.floor(Number(options.maxSamples)) : 8192;
    this.drawIntervals = new SampleRing(capacity);
    this.drawDurations = new SampleRing(capacity);
    this.latencies = new SampleRing(capacity);
    this.rafIntervals = new SampleRing(Math.min(capacity, 4096));
    this.drawTimes = new SampleRing(1024);
    this.settingValue = normalizeDisplayRefreshSetting(options.setting ?? 'auto');
    this.hiddenFlag = !this.clock.isVisible();
    this.drawSink = options.onDraw;
    this.publishSink = options.onPublish;
    const suppliedHz = options.detectedHz === undefined ? null : normalizeDetectedHz(options.detectedHz);
    if (suppliedHz !== null) {
      this.detectedValue = suppliedHz;
    } else {
      this.detectedValue = getDetectedDisplayHz();
      this.unsubDetectedHz = onDetectedDisplayHzChange((hz) => this.setDetectedHz(hz));
      if (!options.clock && isBrowserDisplayEnvironment()) void detectDisplayHzShared();
    }
    this.unsubVisibility = this.clock.onVisibilityChange((visible) => this.handleVisibility(visible));
  }

  // ------------------------------------------------------------------ accessors
  get setting(): DisplayRefreshSetting {
    return this.settingValue;
  }
  get detectedHz(): number {
    return this.detectedValue;
  }
  get targetHz(): number {
    return effectiveDisplayCap(this.settingValue, this.detectedValue);
  }
  get paused(): boolean {
    return this.pausedByUser;
  }
  get hidden(): boolean {
    return this.hiddenFlag;
  }
  get running(): boolean {
    return this.rafHandle !== null;
  }
  get lastDrawnFrame(): TFrame | null {
    return this.lastDrawnFrameValue;
  }
  get frameSeq(): number {
    return this.frameSeqValue;
  }
  get hasPending(): boolean {
    return this.pending !== null;
  }
  get isDestroyed(): boolean {
    return this.destroyed;
  }

  // ------------------------------------------------------------------ configuration
  setSetting(setting: DisplayRefreshSetting | number | string): void {
    const next = normalizeDisplayRefreshSetting(setting);
    if (next === this.settingValue) return;
    this.settingValue = next;
    this.reanchor();
  }

  setDetectedHz(hz: number): void {
    const next = normalizeDetectedHz(hz);
    if (next === this.detectedValue) return;
    this.detectedValue = next;
    this.reanchor();
  }

  private reanchor(): void {
    this.anchorTs = null;
    this.lastSlot = -1;
    if (this.pending !== null && !this.pausedByUser && this.clock.isVisible() && this.rafHandle === null && !this.destroyed) this.schedule();
  }

  /** User pause (freeze view): stop drawing while frames keep accumulating as skipped. / 用户暂停查看：停止绘制，收帧仍累计为显示跳过。 */
  setPaused(paused: boolean): void {
    const next = Boolean(paused);
    if (next === this.pausedByUser) return;
    this.pausedByUser = next;
    if (next) {
      this.cancelLoop();
    } else if (this.pending !== null && !this.destroyed && this.clock.isVisible()) {
      this.hiddenFlag = false;
      this.schedule();
    }
  }

  setDrawSink(fn: ((event: DisplayDrawEvent<TFrame>) => void) | undefined): void {
    this.drawSink = fn;
  }

  setPublishSink(fn: ((frame: TFrame, frameSeq: number, receivedAtMs: number) => void) | undefined): void {
    this.publishSink = fn;
  }

  subscribeDraw(listener: (event: DisplayDrawEvent<TFrame>) => void): () => void {
    this.drawListeners.add(listener);
    return () => { this.drawListeners.delete(listener); };
  }

  subscribePublish(listener: (frame: TFrame, frameSeq: number, receivedAtMs: number) => void): () => void {
    this.publishListeners.add(listener);
    return () => { this.publishListeners.delete(listener); };
  }

  // ------------------------------------------------------------------ ingestion
  /**
   * Feed one received frame at full rate. Only the newest frame is kept pending; older pending frames are
   * superseded (counted in displaySkipped, never drawn). Republishing the same frame is ignored.
   * 全速率送入一帧；只保留最新待绘帧，旧待绘帧被覆盖（计入显示跳过、不绘制）；同一帧重复送入被忽略。
   */
  publish(frame: TFrame, options: { receivedAtMs?: number } = {}): boolean {
    if (this.destroyed) return false;
    const key = frameIdentity(frame);
    if (key !== null) {
      if (key === this.lastAcceptedKey) {
        this.duplicateFrames++;
        return false;
      }
    } else if (frame === this.lastAcceptedObject && this.lastAcceptedKey === null) {
      this.duplicateFrames++;
      return false;
    }
    this.lastAcceptedKey = key;
    this.lastAcceptedObject = frame;
    const nowMs = this.clock.now();
    const receivedAtMs = typeof options.receivedAtMs === 'number' && Number.isFinite(options.receivedAtMs) ? options.receivedAtMs : nowMs;
    this.receivedFrames++;
    this.acceptedSinceLastDraw++;
    if (this.firstPublishAtMs === null) this.firstPublishAtMs = nowMs;
    this.frameSeqValue++;
    const seq = this.frameSeqValue;
    this.pending = { frame, seq, receivedAtMs };
    this.emitPublish(frame, seq, receivedAtMs);
    if (this.pausedByUser) return true;
    if (!this.clock.isVisible()) {
      this.hiddenFlag = true;
      return true;
    }
    this.hiddenFlag = false;
    this.schedule();
    return true;
  }

  private emitPublish(frame: TFrame, seq: number, receivedAtMs: number): void {
    const call = (fn: () => void): void => {
      try { fn(); } catch { this.listenerErrors++; }
    };
    if (this.publishSink) call(() => this.publishSink!(frame, seq, receivedAtMs));
    for (const listener of Array.from(this.publishListeners)) call(() => listener(frame, seq, receivedAtMs));
  }

  // ------------------------------------------------------------------ rAF loop
  private schedule(): void {
    if (this.destroyed || this.rafHandle !== null) return;
    if (this.pausedByUser) return;
    if (!this.clock.isVisible()) {
      this.hiddenFlag = true;
      return;
    }
    this.rafHandle = this.clock.requestFrame((ts) => this.onRaf(ts));
  }

  private cancelLoop(): void {
    if (this.rafHandle !== null) {
      this.clock.cancelFrame(this.rafHandle);
      this.rafHandle = null;
    }
    this.anchorTs = null;
    this.lastSlot = -1;
    this.prevRafTs = null;
  }

  private handleVisibility(visible: boolean): void {
    if (this.destroyed) return;
    if (!visible) {
      this.hiddenFlag = true;
      this.cancelLoop();
      return;
    }
    this.hiddenFlag = false;
    if (this.pending !== null && !this.pausedByUser) this.schedule();
  }

  private onRaf(ts: number): void {
    this.rafHandle = null;
    if (this.destroyed) return;
    if (!this.clock.isVisible()) {
      this.hiddenFlag = true;
      this.cancelLoop();
      return;
    }
    this.hiddenFlag = false;
    if (this.pausedByUser) {
      this.cancelLoop();
      return;
    }
    if (this.prevRafTs !== null && ts >= this.prevRafTs) this.rafIntervals.push(ts - this.prevRafTs);
    this.prevRafTs = ts;
    if (this.pending === null) {
      // Idle: stop the rAF loop entirely; the next publish starts a fresh loop. / 空闲停 rAF，下一次收帧再启动。
      this.anchorTs = null;
      this.lastSlot = -1;
      this.prevRafTs = null;
      return;
    }
    if (this.anchorTs === null) {
      this.anchorTs = ts;
      this.lastSlot = -1;
    }
    const target = this.targetHz;
    const period = 1000 / Math.max(1, target);
    // Tolerance absorbs rAF jitter so a cap equal to the panel rate still draws every frame.
    // 容差吸收 rAF 抖动，使上限等于屏幕刷新率时仍能每帧绘制。
    const tolerance = Math.min(2, period * 0.25);
    const slot = Math.floor((ts - this.anchorTs + tolerance) / period);
    if (slot <= this.lastSlot) {
      // Not due yet: keep waiting on rAF (no busy wait, no frame count based throttling).
      this.schedule();
      return;
    }
    // Advance to the current absolute slot, skipping missed slots instead of catching up.
    // 推进到当前绝对槽位；落后时跳过陈旧槽位，不补画。
    this.lastSlot = slot;
    const item = this.pending;
    this.pending = null;
    const nowMs = this.clock.now();
    this.drawItem(item, ts, nowMs);
    if (this.pausedByUser || !this.clock.isVisible()) {
      this.cancelLoop();
      return;
    }
    // Keep the absolute slot grid alive for one more rAF tick: a continuous stream publishes the next
    // frame before that tick, so pacing deadlines persist across draws. If no frame arrives by the next
    // tick, onRaf sees an empty pending slot and stops the loop (zero idle rAF, fresh anchor on next frame).
    // 绘制后多保留一拍绝对节拍：连续数据流会在该拍前送入下一帧，截止时间网格跨绘制保持；若该拍仍无新帧则停 rAF。
    this.schedule();
  }

  private drawItem(item: PendingFrame<TFrame>, ts: number, nowMs: number): void {
    const latencyMs = Math.max(0, nowMs - item.receivedAtMs);
    const acceptedSince = this.acceptedSinceLastDraw;
    this.acceptedSinceLastDraw = 0;
    this.drawnFrames++;
    if (this.prevDrawAtMs !== null) {
      const interval = nowMs - this.prevDrawAtMs;
      if (interval >= 0) this.drawIntervals.push(interval);
      if (interval > this.longTaskMs) this.stalls++;
    }
    this.prevDrawAtMs = nowMs;
    this.drawTimes.push(nowMs);
    this.latencies.push(latencyMs);
    this.lastDrawnFrameValue = item.frame;
    this.lastDrawnReceivedAtMs = item.receivedAtMs;
    const event: DisplayDrawEvent<TFrame> = {
      frame: item.frame,
      frameSeq: item.seq,
      drawTimeMs: ts,
      nowMs,
      latencyMs,
      supersededSinceLastDraw: Math.max(0, acceptedSince - 1),
      receivedFrames: this.receivedFrames,
      drawnFrames: this.drawnFrames,
      displaySkipped: this.receivedFrames - this.drawnFrames,
      renderFps: this.computeRenderFps(nowMs),
      targetHz: this.targetHz,
      detectedHz: this.detectedValue
    };
    const call = (fn: () => void): void => {
      try { fn(); } catch { this.listenerErrors++; }
    };
    if (this.drawSink) call(() => this.drawSink!(event));
    for (const listener of Array.from(this.drawListeners)) call(() => listener(event));
    const duration = Math.max(0, this.clock.now() - nowMs);
    this.drawDurations.push(duration);
    if (duration > this.maxDrawMs) this.maxDrawMs = duration;
    if (duration >= this.longTaskMs) this.longTasks++;
  }

  private computeRenderFps(nowMs: number): number {
    const times = this.drawTimes.toArray();
    let count = 0;
    let first = Infinity;
    let last = -Infinity;
    for (const t of times) {
      if (t >= nowMs - 1000 && t <= nowMs + 1) {
        count++;
        if (t < first) first = t;
        if (t > last) last = t;
      }
    }
    if (count < 2) return 0;
    const span = (last - first) / 1000;
    return span > 0 ? (count - 1) / span : 0;
  }

  // ------------------------------------------------------------------ stats
  private baseSummary(nowMs: number): DisplayStatsSummary {
    const elapsedMs = this.firstPublishAtMs === null ? 0 : Math.max(0, nowMs - this.firstPublishAtMs);
    const pending = this.pending !== null;
    // A frame still pending has not been skipped yet: skipped = received - drawn - pending.
    // 仍待绘的最新帧尚未跳过：displaySkipped = received - drawn - pending，保持单调不回落。
    const skipped = Math.max(0, this.receivedFrames - this.drawnFrames - (pending ? 1 : 0));
    return {
      receivedFrames: this.receivedFrames,
      duplicateFrames: this.duplicateFrames,
      drawnFrames: this.drawnFrames,
      displaySkipped: skipped,
      pending,
      renderFps: this.computeRenderFps(nowMs),
      averageRenderFps: elapsedMs > 0 ? this.drawnFrames / (elapsedMs / 1000) : 0,
      targetHz: this.targetHz,
      detectedHz: this.detectedValue,
      setting: String(this.settingValue),
      paused: this.pausedByUser,
      hidden: this.hiddenFlag,
      running: this.rafHandle !== null,
      elapsedMs,
      lastDrawAtMs: this.prevDrawAtMs,
      dataAgeMs: this.lastDrawnReceivedAtMs === null ? null : Math.max(0, nowMs - this.lastDrawnReceivedAtMs),
      longTasks: this.longTasks,
      longTaskMs: this.longTaskMs,
      maxDrawMs: this.maxDrawMs,
      stalls: this.stalls,
      listenerErrors: this.listenerErrors
    };
  }

  /** Cheap summary (no sorting) for frequent UI/status reads. / 轻量摘要（不排序），适合高频 UI/状态读取。 */
  getSummary(options: DisplaySummaryOptions = {}): DisplayStatsSummary {
    const nowMs = typeof options.nowMs === 'number' ? options.nowMs : this.clock.now();
    return this.baseSummary(nowMs);
  }

  /** Full stats including sorted quantiles; compute on demand, not per frame. / 完整统计含分位数，按需计算，不要逐帧调用。 */
  getStats(options: DisplaySummaryOptions = {}): DisplayStats {
    const nowMs = typeof options.nowMs === 'number' ? options.nowMs : this.clock.now();
    const base = this.baseSummary(nowMs);
    const draw = ringQuantiles(this.drawDurations);
    const interval = ringQuantiles(this.drawIntervals);
    const latency = ringQuantiles(this.latencies);
    const raf = ringQuantiles(this.rafIntervals);
    return {
      ...base,
      drawMsP50: draw.p50,
      drawMsP95: draw.p95,
      drawMsP99: draw.p99,
      drawIntervalMsP50: interval.p50,
      drawIntervalMsP95: interval.p95,
      drawIntervalMsP99: interval.p99,
      drawIntervalMsMax: interval.max,
      latencyMsP50: latency.p50,
      latencyMsP95: latency.p95,
      latencyMsP99: latency.p99,
      latencyMsMax: latency.max,
      rafIntervalMsP50: raf.p50,
      rafIntervalMsP95: raf.p95,
      rafIntervalMsP99: raf.p99,
      sampleCounts: {
        drawIntervals: this.drawIntervals.size,
        drawDurations: this.drawDurations.size,
        latencies: this.latencies.size,
        rafIntervals: this.rafIntervals.size,
        drawTimes: this.drawTimes.size
      }
    };
  }

  // ------------------------------------------------------------------ lifecycle
  /** Drop the pending (not yet drawn) frame on stop; received/skipped accounting keeps it. / 停止时丢弃未绘旧帧，计入跳过。 */
  discardPending(): void {
    this.pending = null;
    this.acceptedSinceLastDraw = 0;
    this.cancelLoop();
  }

  /** Reset all counters/samples while keeping setting, detected rate and listeners. / 重置计数与样本，保留设置与监听。 */
  reset(): void {
    this.cancelLoop();
    this.pending = null;
    this.lastAcceptedKey = null;
    this.lastAcceptedObject = null;
    this.frameSeqValue = 0;
    this.acceptedSinceLastDraw = 0;
    this.lastDrawnFrameValue = null;
    this.lastDrawnReceivedAtMs = null;
    this.receivedFrames = 0;
    this.duplicateFrames = 0;
    this.drawnFrames = 0;
    this.stalls = 0;
    this.longTasks = 0;
    this.maxDrawMs = 0;
    this.listenerErrors = 0;
    this.firstPublishAtMs = null;
    this.prevDrawAtMs = null;
    this.drawIntervals.clear();
    this.drawDurations.clear();
    this.latencies.clear();
    this.rafIntervals.clear();
    this.drawTimes.clear();
  }

  destroy(): void {
    if (this.destroyed) return;
    this.destroyed = true;
    this.cancelLoop();
    this.pending = null;
    this.unsubVisibility?.();
    this.unsubVisibility = null;
    this.unsubDetectedHz?.();
    this.unsubDetectedHz = null;
    this.drawListeners.clear();
    this.publishListeners.clear();
    this.drawSink = undefined;
    this.publishSink = undefined;
  }
}

export { DEFAULT_DETECTED_HZ };
