// Unit tests: display refresh setting/effective cap, rAF Hz estimation, async detection and shared cache.
// 单测：显示刷新设置/有效上限、rAF 刷新率估计、异步检测与共享缓存。
import { describe, expect, it, beforeEach } from 'vitest';
import {
  DEFAULT_DETECTED_HZ, DISPLAY_REFRESH_OPTIONS, DISPLAY_REFRESH_VALUES,
  detectDisplayHz, detectDisplayHzShared, effectiveDisplayCap, estimateDisplayHzFromSamples,
  getDetectedDisplayHz, normalizeDetectedHz, normalizeDisplayRefreshSetting,
  onDetectedDisplayHzChange, resetDetectedDisplayHzForTests, setDetectedDisplayHz
} from '../../src/core/display';
import { FakeDisplayClock } from './displayTestClock';

function stamps(hz: number, count = 20, jitter = 0): number[] {
  const period = 1000 / hz;
  const out: number[] = [];
  for (let i = 0; i < count; i++) out.push(i * period + (i % 2 === 0 ? jitter : -jitter));
  return out;
}

describe('display refresh setting and effective cap', () => {
  it('exposes the contract options in order', () => {
    expect(DISPLAY_REFRESH_OPTIONS).toEqual(['auto', 30, 60, 90, 120, 144, 165, 200, 240]);
    expect(DISPLAY_REFRESH_VALUES).toEqual([30, 60, 90, 120, 144, 165, 200, 240]);
    expect(DEFAULT_DETECTED_HZ).toBe(60);
  });

  it('normalizes settings and migrates legacy 30/60 drawFps', () => {
    expect(normalizeDisplayRefreshSetting('auto')).toBe('auto');
    for (const v of DISPLAY_REFRESH_VALUES) expect(normalizeDisplayRefreshSetting(v)).toBe(v);
    expect(normalizeDisplayRefreshSetting('120')).toBe(120);
    expect(normalizeDisplayRefreshSetting(30)).toBe(30);
    expect(normalizeDisplayRefreshSetting(60)).toBe(60);
    expect(normalizeDisplayRefreshSetting(45)).toBe('auto');
    expect(normalizeDisplayRefreshSetting('bogus')).toBe('auto');
    expect(normalizeDisplayRefreshSetting(undefined)).toBe('auto');
    expect(normalizeDisplayRefreshSetting(null)).toBe('auto');
  });

  it('follows detected rate in auto mode and clamps manual settings above the detected rate', () => {
    expect(effectiveDisplayCap('auto', 144)).toBe(144);
    expect(effectiveDisplayCap('auto', 60)).toBe(60);
    expect(effectiveDisplayCap(30, 144)).toBe(30);
    expect(effectiveDisplayCap(60, 144)).toBe(60);
    expect(effectiveDisplayCap(120, 60)).toBe(60);
    expect(effectiveDisplayCap(240, 165)).toBe(165);
    expect(effectiveDisplayCap(200, 200)).toBe(200);
  });

  it('falls back to 60 Hz for invalid detected values', () => {
    expect(normalizeDetectedHz(0)).toBe(60);
    expect(normalizeDetectedHz(-1)).toBe(60);
    expect(normalizeDetectedHz(Number.NaN)).toBe(60);
    expect(normalizeDetectedHz(5000)).toBe(60);
    expect(normalizeDetectedHz(144.2)).toBe(144.2);
    expect(effectiveDisplayCap('auto', Number.NaN)).toBe(60);
    expect(effectiveDisplayCap(120, 0)).toBe(60);
  });
});

describe('estimateDisplayHzFromSamples', () => {
  it('recognises common panel rates from rAF timestamps', () => {
    expect(estimateDisplayHzFromSamples(stamps(60))).toBe(60);
    expect(estimateDisplayHzFromSamples(stamps(30))).toBe(30);
    expect(estimateDisplayHzFromSamples(stamps(120))).toBe(120);
    expect(estimateDisplayHzFromSamples(stamps(144))).toBe(144);
    expect(estimateDisplayHzFromSamples(stamps(165))).toBe(165);
    expect(estimateDisplayHzFromSamples(stamps(200))).toBe(200);
    expect(estimateDisplayHzFromSamples(stamps(240))).toBe(240);
  });

  it('tolerates small rAF jitter', () => {
    expect(estimateDisplayHzFromSamples(stamps(60, 20, 0.4))).toBe(60);
    expect(estimateDisplayHzFromSamples(stamps(144, 20, 0.3))).toBe(144);
    expect(estimateDisplayHzFromSamples(stamps(165, 20, 0.25))).toBe(165);
  });

  it('ignores long-task outliers instead of lowering the estimate', () => {
    const ts = stamps(60, 20);
    ts.splice(8, 0, ts[7]! + 16.667 + 80); // one 80 ms long task
    for (let i = 9; i < ts.length; i++) ts[i] = ts[i]! + 80;
    expect(estimateDisplayHzFromSamples(ts)).toBe(60);
  });

  it('returns the fallback when samples are missing or unusable', () => {
    expect(estimateDisplayHzFromSamples([])).toBe(60);
    expect(estimateDisplayHzFromSamples([0, 16.67])).toBe(60);
    expect(estimateDisplayHzFromSamples([0, 16.67, 33.3], 75)).toBe(60);
    expect(estimateDisplayHzFromSamples([0, 200, 400, 600])).toBe(60);
    expect(estimateDisplayHzFromSamples(stamps(120), 30)).toBe(120);
  });
});

describe('detectDisplayHz (async rAF sampling)', () => {
  it('detects 60 Hz and 144 Hz with an injected clock', async () => {
    for (const hz of [60, 144, 165]) {
      const clock = new FakeDisplayClock();
      const promise = detectDisplayHz({ clock, samples: 16, maxMs: 240 });
      const period = 1000 / hz;
      for (let i = 1; i <= 16; i++) {
        clock.time = i * period;
        clock.frame(clock.time);
      }
      await expect(promise).resolves.toBe(hz);
      expect(clock.pendingFrames).toBe(0);
    }
  });

  it('falls back to 60 Hz when the document is hidden or rAF is unavailable', async () => {
    const hidden = new FakeDisplayClock();
    hidden.visible = false;
    await expect(detectDisplayHz({ clock: hidden })).resolves.toBe(60);
    await expect(detectDisplayHz({ clock: hidden, fallbackHz: 75 })).resolves.toBe(75);
    const clock = new FakeDisplayClock();
    await expect(detectDisplayHz({ clock, samples: 16, maxMs: 240 })).resolves.toBe(60);
  });

  it('resolves with the fallback when the timeout fires before enough frames', async () => {
    const clock = new FakeDisplayClock();
    let timeoutCb: (() => void) | null = null;
    const promise = detectDisplayHz({
      clock, samples: 16, maxMs: 200, fallbackHz: 60,
      scheduleTimeout: (cb) => { timeoutCb = cb; return 1; },
      clearTimeout: () => { timeoutCb = null; }
    });
    clock.time = 20;
    clock.frame();
    clock.time = 40;
    clock.frame();
    expect(timeoutCb).not.toBeNull();
    timeoutCb!();
    await expect(promise).resolves.toBe(60);
    expect(clock.pendingFrames).toBe(0);
  });
});

describe('shared display Hz detection', () => {
  beforeEach(() => { resetDetectedDisplayHzForTests(60); });

  it('shares one detection, caches it and notifies subscribers', async () => {
    const seen: number[] = [];
    const unsubscribe = onDetectedDisplayHzChange((hz) => seen.push(hz));
    const clock = new FakeDisplayClock();
    const first = detectDisplayHzShared({ clock, samples: 12, force: true });
    for (let i = 1; i <= 12; i++) {
      clock.time = i * (1000 / 144);
      clock.frame(clock.time);
    }
    await expect(first).resolves.toBe(144);
    expect(getDetectedDisplayHz()).toBe(144);
    expect(seen).toEqual([144]);
    // Cached fresh result is returned synchronously (no further sampling needed).
    const second = detectDisplayHzShared();
    await expect(second).resolves.toBe(144);
    expect(seen).toEqual([144]);
    unsubscribe();
    setDetectedDisplayHz(60);
    expect(getDetectedDisplayHz()).toBe(60);
  });

  it('supports forced re-detection and notifies only on change', async () => {
    const seen: number[] = [];
    const unsubscribe = onDetectedDisplayHzChange((hz) => seen.push(hz));
    const clock = new FakeDisplayClock();
    const first = detectDisplayHzShared({ clock, samples: 12, force: true });
    for (let i = 1; i <= 12; i++) { clock.time = i * (1000 / 120); clock.frame(clock.time); }
    await expect(first).resolves.toBe(120);
    const again = detectDisplayHzShared({ clock, samples: 12, force: true });
    for (let i = 1; i <= 12; i++) { clock.time += 1000 / 120; clock.frame(clock.time); }
    await expect(again).resolves.toBe(120);
    expect(seen).toEqual([120]);
    unsubscribe();
    resetDetectedDisplayHzForTests(60);
  });
});
