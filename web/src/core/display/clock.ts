// Display clock abstraction: real browser rAF/performance clock by default, injectable for deterministic tests.
// 显示时钟抽象：生产使用浏览器 rAF/performance；测试可注入假时钟。

export interface DisplayClock {
  /** Monotonic milliseconds. / 单调毫秒时钟。 */
  now(): number;
  /** Schedule a frame callback; returns a cancel handle. / 预约下一帧回调，返回取消句柄。 */
  requestFrame(callback: (timestampMs: number) => void): number;
  cancelFrame(handle: number): void;
  /** Whether the page/document is visible. / 页面是否可见。 */
  isVisible(): boolean;
  /** Subscribe to visibility changes; returns unsubscribe. / 订阅可见性变化，返回取消函数。 */
  onVisibilityChange(listener: (visible: boolean) => void): () => void;
}

function hasDom(): boolean {
  return typeof document !== 'undefined' && typeof window !== 'undefined';
}

function fallbackNow(): number {
  if (typeof performance !== 'undefined' && typeof performance.now === 'function') return performance.now();
  return Date.now();
}

function fallbackRequestFrame(callback: (timestampMs: number) => void): number {
  if (typeof requestAnimationFrame === 'function') return requestAnimationFrame(callback);
  // Non-browser hosts (unit tests without injected clock / SSR): approximate 60 Hz timer.
  return setTimeout(() => callback(fallbackNow()), 16) as unknown as number;
}

function fallbackCancelFrame(handle: number): void {
  if (typeof cancelAnimationFrame === 'function') cancelAnimationFrame(handle);
  else clearTimeout(handle as unknown as ReturnType<typeof setTimeout>);
}

export const defaultDisplayClock: DisplayClock = {
  now: fallbackNow,
  requestFrame: fallbackRequestFrame,
  cancelFrame: fallbackCancelFrame,
  isVisible(): boolean {
    return typeof document === 'undefined' ? true : document.visibilityState !== 'hidden';
  },
  onVisibilityChange(listener: (visible: boolean) => void): () => void {
    if (typeof document === 'undefined' || typeof document.addEventListener !== 'function') return () => {};
    const handler = (): void => listener(document.visibilityState !== 'hidden');
    document.addEventListener('visibilitychange', handler);
    return () => document.removeEventListener('visibilitychange', handler);
  }
};

/** Merge caller-provided partial clock overrides with the default browser clock. */
export function resolveDisplayClock(overrides?: Partial<DisplayClock>): DisplayClock {
  if (!overrides) return defaultDisplayClock;
  return {
    now: overrides.now ?? defaultDisplayClock.now,
    requestFrame: overrides.requestFrame ?? defaultDisplayClock.requestFrame,
    cancelFrame: overrides.cancelFrame ?? defaultDisplayClock.cancelFrame,
    isVisible: overrides.isVisible ?? defaultDisplayClock.isVisible,
    onVisibilityChange: overrides.onVisibilityChange ?? defaultDisplayClock.onVisibilityChange
  };
}

/** True when the current runtime has a usable DOM environment (real browser). */
export function isBrowserDisplayEnvironment(): boolean {
  return hasDom() && typeof requestAnimationFrame === 'function';
}
