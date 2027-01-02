// Deterministic fake display clock for DisplayPipeline / detectDisplayHz unit tests.
// 用于显示管线与刷新率检测单测的确定性假时钟。
import type { DisplayClock } from '../../src/core/display';

export class FakeDisplayClock implements DisplayClock {
  time = 0;
  visible = true;
  private nextHandle = 1;
  private frames = new Map<number, (timestampMs: number) => void>();
  private visibilityListeners = new Set<(visible: boolean) => void>();
  /** Advance wall time without firing rAF (e.g. background work). / 推进时间但不触发 rAF。 */
  advance(ms: number): void {
    this.time += ms;
  }
  /** Set time and fire all currently scheduled rAF callbacks once with `time` as timestamp. / 触发已预约的 rAF 回调。 */
  frame(atTime?: number): number {
    if (atTime !== undefined) this.time = Math.max(this.time, atTime);
    const pending = Array.from(this.frames.entries());
    this.frames.clear();
    for (const [, cb] of pending) cb(this.time);
    return pending.length;
  }
  /** Drive a 60 Hz rAF sequence from current time for `durationMs`. / 以 60Hz 驱动一段时间。 */
  runAtHz(hz: number, durationMs: number, onTick?: (t: number) => void): number {
    const period = 1000 / hz;
    const start = this.time;
    let ticks = 0;
    while (this.time - start < durationMs - 1e-9) {
      this.time = start + period * (ticks + 1);
      ticks++;
      onTick?.(this.time);
      this.frame();
    }
    return ticks;
  }
  setVisible(visible: boolean): void {
    this.visible = visible;
    for (const listener of Array.from(this.visibilityListeners)) listener(visible);
  }
  get pendingFrames(): number {
    return this.frames.size;
  }
  now = (): number => this.time;
  requestFrame = (callback: (timestampMs: number) => void): number => {
    const handle = this.nextHandle++;
    this.frames.set(handle, callback);
    return handle;
  };
  cancelFrame = (handle: number): void => {
    this.frames.delete(handle);
  };
  isVisible = (): boolean => this.visible;
  onVisibilityChange = (listener: (visible: boolean) => void): (() => void) => {
    this.visibilityListeners.add(listener);
    return () => { this.visibilityListeners.delete(listener); };
  };
}

export interface TestFrame {
  index: number;
  seq: number;
  deviceUsRaw: number;
  hostRelUs: number;
  hostEpochUs: number;
  codes: number[];
}

export function testFrame(index: number, value = index): TestFrame {
  return { index, seq: index, deviceUsRaw: index * 1000, hostRelUs: index * 1000, hostEpochUs: 1_000_000 + index, codes: [value] };
}
