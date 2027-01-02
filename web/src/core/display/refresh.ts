// Display refresh-rate setting, detection and effective display cap.
// 显示刷新率设置、屏幕检测与有效显示上限。
import { defaultDisplayClock, resolveDisplayClock, type DisplayClock } from './clock';

export type DisplayRefreshSetting = 'auto' | 30 | 60 | 90 | 120 | 144 | 165 | 200 | 240;

/** Manual refresh options in display order (auto first). / 手动刷新选项（auto 在前）。 */
export const DISPLAY_REFRESH_OPTIONS: readonly DisplayRefreshSetting[] = ['auto', 30, 60, 90, 120, 144, 165, 200, 240];
export const DISPLAY_REFRESH_VALUES: readonly number[] = [30, 60, 90, 120, 144, 165, 200, 240];
export const DEFAULT_DETECTED_HZ = 60;

/** Common panel refresh rates used to quantise noisy rAF estimates. / 用于量化 rAF 估计值的常见刷新率。 */
const COMMON_HZ: readonly number[] = [24, 30, 48, 50, 60, 75, 90, 100, 120, 144, 165, 200, 240, 360];

export function normalizeDisplayRefreshSetting(value: unknown): DisplayRefreshSetting {
  if (value === 'auto') return 'auto';
  if (typeof value === 'number' && Number.isFinite(value)) {
    const match = DISPLAY_REFRESH_VALUES.find((v) => v === value);
    return match === undefined ? 'auto' : (match as DisplayRefreshSetting);
  }
  if (typeof value === 'string' && value.trim() !== '') {
    const num = Number(value);
    if (Number.isFinite(num)) return normalizeDisplayRefreshSetting(num);
  }
  return 'auto';
}

/** Sanitise a detected refresh rate; invalid/out-of-range values fall back to 60 Hz. */
export function normalizeDetectedHz(value: unknown, fallback = DEFAULT_DETECTED_HZ): number {
  const n = Number(value);
  if (!Number.isFinite(n) || n < 20 || n > 1000) return fallback;
  return n;
}

/**
 * Effective display cap: 'auto' follows the detected panel rate; a manual setting above the detected
 * screen rate is clamped to the detected rate (the UI must show this effective cap).
 * 有效显示上限：auto 跟随检测值；手选超过屏幕时钳制到检测值（界面需显示该有效上限）。
 */
export function effectiveDisplayCap(setting: DisplayRefreshSetting | number | string, detectedHz: number): number {
  const detected = normalizeDetectedHz(detectedHz);
  const normalized = normalizeDisplayRefreshSetting(setting);
  if (normalized === 'auto') return detected;
  return Math.min(normalized, detected);
}

/**
 * Estimate refresh rate from rAF timestamps. Outlier intervals (long tasks / dropped frames / hidden-tab
 * gaps) are rejected around the median; the result is quantised to a common panel rate when close.
 * 由 rAF 时间戳估计刷新率；剔除中位数附近的异常间隔并量化到常见刷新率。
 */
export function estimateDisplayHzFromSamples(timestampsMs: readonly number[], fallbackHz = DEFAULT_DETECTED_HZ): number {
  const fallback = normalizeDetectedHz(fallbackHz);
  if (timestampsMs.length < 3) return fallback;
  const deltas: number[] = [];
  for (let i = 1; i < timestampsMs.length; i++) {
    const d = timestampsMs[i]! - timestampsMs[i - 1]!;
    if (Number.isFinite(d) && d >= 1 && d <= 100) deltas.push(d);
  }
  if (deltas.length < 2) return fallback;
  const sorted = deltas.slice().sort((a, b) => a - b);
  const median = sorted[Math.floor(sorted.length / 2)]!;
  const kept = deltas.filter((d) => d >= median * 0.5 && d <= median * 2.5);
  if (kept.length < 2) return fallback;
  const mean = kept.reduce((sum, d) => sum + d, 0) / kept.length;
  if (!Number.isFinite(mean) || mean <= 0) return fallback;
  const raw = 1000 / mean;
  for (const hz of COMMON_HZ) {
    if (Math.abs(raw - hz) <= Math.max(1.5, hz * 0.03)) return hz;
  }
  const rounded = Math.round(raw);
  return rounded >= 20 && rounded <= 1000 ? rounded : fallback;
}

export interface DetectDisplayHzOptions {
  /** rAF timestamps to collect. / 采集的 rAF 时间戳数量（默认 16）。 */
  samples?: number;
  /** Max sampling duration in ms. / 最长采样时长 ms（默认 240）。 */
  maxMs?: number;
  /** Fallback when hidden/unsupported/too few frames. / 隐藏/不支持/样本不足时的回退值（默认 60）。 */
  fallbackHz?: number;
  /** Injectable clock/timers for tests. / 测试可注入时钟与定时器。 */
  clock?: Partial<DisplayClock>;
  scheduleTimeout?: (callback: () => void, ms: number) => unknown;
  clearTimeout?: (handle: unknown) => void;
}

/**
 * Detect the display refresh rate by sampling requestAnimationFrame timestamps (async, ~16 frames / <=240 ms).
 * Falls back to 60 Hz when the document is hidden, rAF is unavailable, or too few samples arrive.
 * 通过采样 rAF 时间戳检测屏幕刷新率（异步，约 16 帧/≤240ms）；隐藏、不可用或样本不足回退 60 Hz。
 */
export function detectDisplayHz(options: DetectDisplayHzOptions = {}): Promise<number> {
  const clock = resolveDisplayClock(options.clock);
  const fallbackHz = normalizeDetectedHz(options.fallbackHz ?? DEFAULT_DETECTED_HZ);
  const sampleTarget = Math.max(4, Math.min(240, Math.floor(options.samples ?? 16)));
  const maxMs = Math.max(60, Math.min(5000, options.maxMs ?? 240));
  const hasRealRaf = typeof requestAnimationFrame === 'function';
  if (!clock.isVisible()) return Promise.resolve(fallbackHz);
  if (!hasRealRaf && !options.clock?.requestFrame) return Promise.resolve(fallbackHz);
  return new Promise<number>((resolve) => {
    const stamps: number[] = [];
    let handle: number | null = null;
    let timer: unknown = null;
    let done = false;
    const schedule = options.scheduleTimeout ?? ((cb: () => void, ms: number) => setTimeout(cb, ms));
    const clear = options.clearTimeout ?? ((h: unknown) => clearTimeout(h as ReturnType<typeof setTimeout>));
    const finish = (hz: number): void => {
      if (done) return;
      done = true;
      if (handle !== null) clock.cancelFrame(handle);
      if (timer !== null) clear(timer);
      resolve(normalizeDetectedHz(hz, fallbackHz));
    };
    timer = schedule(() => finish(estimateDisplayHzFromSamples(stamps, fallbackHz)), maxMs + 80);
    let startedAt: number | null = null;
    const tick = (timestampMs: number): void => {
      if (done) return;
      const ts = Number.isFinite(timestampMs) ? timestampMs : clock.now();
      if (startedAt === null) startedAt = ts;
      stamps.push(ts);
      if (stamps.length >= sampleTarget || ts - startedAt >= maxMs) {
        finish(estimateDisplayHzFromSamples(stamps, fallbackHz));
        return;
      }
      handle = clock.requestFrame(tick);
    };
    handle = clock.requestFrame(tick);
  });
}

// ---------------------------------------------------------------------------
// Shared single-flight detection / 共享单飞检测
// ---------------------------------------------------------------------------
let sharedDetectedHz = DEFAULT_DETECTED_HZ;
let sharedInflight: Promise<number> | null = null;
let sharedResolvedAtMs = -Infinity;
const hzListeners = new Set<(hz: number) => void>();

export function getDetectedDisplayHz(): number {
  return sharedDetectedHz;
}

export function onDetectedDisplayHzChange(listener: (hz: number) => void): () => void {
  hzListeners.add(listener);
  return () => { hzListeners.delete(listener); };
}

export interface SharedDetectDisplayHzOptions extends DetectDisplayHzOptions {
  force?: boolean;
  /** Cache freshness in ms (default 5000). / 缓存有效期 ms（默认 5000）。 */
  maxAgeMs?: number;
}

/**
 * Shared detector so multiple callers (Settings dialog, display pipelines) sample only once at a time.
 * 共享检测：设置对话框与各板显示管线共用同一次采样，避免重复采样。
 */
export function detectDisplayHzShared(options: SharedDetectDisplayHzOptions = {}): Promise<number> {
  const maxAgeMs = Math.max(0, options.maxAgeMs ?? 5000);
  const now = defaultDisplayClock.now();
  if (!options.force) {
    if (sharedInflight) return sharedInflight;
    if (sharedResolvedAtMs >= 0 && now - sharedResolvedAtMs <= maxAgeMs) return Promise.resolve(sharedDetectedHz);
  }
  const { force: _force, maxAgeMs: _maxAge, ...detectOptions } = options;
  const promise = detectDisplayHz(detectOptions).then((hz) => {
    sharedResolvedAtMs = defaultDisplayClock.now();
    setDetectedDisplayHz(hz);
    return hz;
  }).catch(() => sharedDetectedHz).finally(() => {
    if (sharedInflight === promise) sharedInflight = null;
  });
  sharedInflight = promise;
  return promise;
}

/** Publish a newly detected rate to pipelines/subscribers. / 将检测结果发布给管线与订阅者。 */
export function setDetectedDisplayHz(hz: number): number {
  const next = normalizeDetectedHz(hz);
  if (next !== sharedDetectedHz) {
    sharedDetectedHz = next;
    for (const listener of Array.from(hzListeners)) {
      try { listener(next); } catch { /* listener errors must not break detection */ }
    }
  }
  return sharedDetectedHz;
}

/** Reset shared detection cache (tests only). / 重置共享检测缓存（仅测试）。 */
export function resetDetectedDisplayHzForTests(hz: number = DEFAULT_DETECTED_HZ): void {
  sharedDetectedHz = normalizeDetectedHz(hz);
  sharedInflight = null;
  sharedResolvedAtMs = -Infinity;
}
