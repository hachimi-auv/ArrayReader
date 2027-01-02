// Display contract tests: public API surface, registry wiring, pipeline + trend integration and boundaries.
// 显示契约测试：公开 API、注册表接线、管线+趋势联动与边界。
import { describe, expect, it, afterEach } from 'vitest';
import {
  DEFAULT_DETECTED_HZ, DISPLAY_REFRESH_OPTIONS, DISPLAY_REFRESH_VALUES, DisplayPipeline, TrendPeaks,
  boardDisplayPipelineCount, clearBoardDisplayPipelines, detectDisplayHz, effectiveDisplayCap,
  ensureBoardDisplayPipeline, estimateDisplayHzFromSamples, getBoardDisplayPipeline, normalizeDisplayRefreshSetting,
  releaseBoardDisplayPipeline,
} from '../../src/core/display';
import { FakeDisplayClock, testFrame } from './displayTestClock';

afterEach(() => { clearBoardDisplayPipelines(); });

describe('display public API surface', () => {
  it('exports the contract names used by flow-w / ui-w / HeatmapView / bench', () => {
    expect(typeof DisplayPipeline).toBe('function');
    expect(typeof TrendPeaks).toBe('function');
    expect(typeof detectDisplayHz).toBe('function');
    expect(typeof effectiveDisplayCap).toBe('function');
    expect(typeof ensureBoardDisplayPipeline).toBe('function');
    expect(typeof getBoardDisplayPipeline).toBe('function');
    expect(typeof releaseBoardDisplayPipeline).toBe('function');
    expect(typeof estimateDisplayHzFromSamples).toBe('function');
    expect(typeof normalizeDisplayRefreshSetting).toBe('function');
    expect(DISPLAY_REFRESH_OPTIONS).toEqual(['auto', 30, 60, 90, 120, 144, 165, 200, 240]);
    expect(DISPLAY_REFRESH_VALUES).toEqual([30, 60, 90, 120, 144, 165, 200, 240]);
    expect(DEFAULT_DETECTED_HZ).toBe(60);
  });

  it('clamps manual display settings to the detected panel rate (auto follows)', () => {
    expect(effectiveDisplayCap('auto', 120)).toBe(120);
    expect(effectiveDisplayCap(200, 120)).toBe(120);
    expect(effectiveDisplayCap(30, 120)).toBe(30);
    expect(effectiveDisplayCap(120, 144)).toBe(120);
    expect(effectiveDisplayCap(240, 165)).toBe(165);
    expect(normalizeDisplayRefreshSetting('60')).toBe(60);
  });
});

describe('display pipeline + trend integration', () => {
  it('drives the draw sink at the effective cap while publish listeners aggregate every frame', () => {
    const clock = new FakeDisplayClock();
    const draws = [];
    const pipeline = ensureBoardDisplayPipeline('bench-board', {
      clock, setting: 'auto', detectedHz: 120, longTaskMs: 50,
      onDraw: (event) => draws.push(event)
    });
    const peaks = new TrendPeaks({ bucketMs: 20, windowMs: 10000, maxBuckets: 3000 });
    pipeline.subscribePublish((frame) => {
      const code = frame.codes[0] ?? 0xffff;
      const ohms = code <= 65000 ? code * 0.5 : Number.NaN;
      peaks.push(frame.hostRelUs / 1000, Number.isFinite(ohms) ? ohms : null);
    });
    let index = 0;
    for (let tick = 1; tick <= 120; tick++) {
      clock.time = tick * (1000 / 120);
      // Burst of frames per display tick (like a 500 Hz source on a 120 Hz display).
      for (let b = 0; b < 4; b++) {
        pipeline.publish(testFrame(index, 1000 + (index % 7)), { receivedAtMs: clock.time - 0.5 });
        index++;
      }
      clock.frame();
    }
    expect(draws.length).toBe(120);
    const last = draws[draws.length - 1];
    expect(last.receivedFrames).toBe(480);
    expect(last.drawnFrames).toBe(120);
    expect(last.displaySkipped).toBe(360);
    expect(last.supersededSinceLastDraw).toBe(3);
    expect(last.targetHz).toBe(120);
    expect(last.detectedHz).toBe(120);
    // Every received frame reached the trend aggregator (full rate, not sampled at draw cadence).
    expect(peaks.sampleCount).toBe(480);
    expect(peaks.invalidSampleCount).toBe(0);
    const stats = pipeline.getStats({ nowMs: clock.time });
    expect(stats.receivedFrames).toBe(480);
    expect(stats.drawnFrames).toBe(120);
    expect(stats.displaySkipped).toBe(360);
    expect(stats.duplicateFrames).toBe(0);
    expect(stats.drawIntervalMsP50).toBeGreaterThan(7.5);
    expect(stats.drawIntervalMsP50).toBeLessThan(9.5);
    expect(stats.latencyMsP50).toBeLessThan(1);
    expect(stats.longTasks).toBe(0);
    expect(stats.setting).toBe('auto'); // serialized display setting (auto | '30' | '120' ...)
    expect(stats.renderFps).toBeGreaterThan(110);
    expect(stats.averageRenderFps).toBeGreaterThan(110);
    releaseBoardDisplayPipeline('bench-board');
    expect(getBoardDisplayPipeline('bench-board')).toBeNull();
    expect(boardDisplayPipelineCount()).toBe(0);
  });

  it('paused/hidden display never loses frames for the full-rate trend aggregator', () => {
    const clock = new FakeDisplayClock();
    const pipeline = ensureBoardDisplayPipeline('trend-board', { clock, setting: 30, detectedHz: 60 });
    expect(pipeline.getStats({ nowMs: 0 }).setting).toBe('30');
    expect(pipeline.getSummary({ nowMs: 0 }).setting).toBe('30');
    expect(pipeline.setting).toBe(30);
    const peaks = new TrendPeaks({ bucketMs: 20, windowMs: 10000, maxBuckets: 3000 });
    pipeline.subscribePublish((frame) => peaks.push(frame.hostRelUs / 1000, frame.index));
    for (let i = 0; i < 30; i++) {
      clock.time = i * 10;
      pipeline.publish(testFrame(i), { receivedAtMs: clock.time });
    }
    expect(peaks.sampleCount).toBe(30);
    const s = pipeline.getSummary({ nowMs: clock.time });
    expect(s.receivedFrames).toBe(30);
    expect(s.drawnFrames).toBe(0);
    expect(s.displaySkipped).toBe(29); // latest still pending
    expect(s.pending).toBe(true);
    clock.setVisible(false);
    for (let i = 30; i < 40; i++) { clock.time = i * 10; pipeline.publish(testFrame(i), { receivedAtMs: clock.time }); }
    expect(peaks.sampleCount).toBe(40);
    expect(pipeline.getSummary({ nowMs: clock.time }).hidden).toBe(true);
    expect(pipeline.getSummary({ nowMs: clock.time }).drawnFrames).toBe(0);
    clock.setVisible(true);
    clock.frame(); // draws only the latest frame
    expect(pipeline.getSummary({ nowMs: clock.time }).drawnFrames).toBe(1);
    expect(pipeline.lastDrawnFrame.index).toBe(39);
  });
});

describe('display rate detection integration', () => {
  it('detects 144 Hz from a fake rAF clock and clamps manual 200 Hz to it', async () => {
    const clock = new FakeDisplayClock();
    const promise = detectDisplayHz({ clock, samples: 16, maxMs: 240 });
    for (let i = 1; i <= 16; i++) { clock.time = i * (1000 / 144); clock.frame(clock.time); }
    await expect(promise).resolves.toBe(144);
    expect(effectiveDisplayCap(200, 144)).toBe(144);
    expect(effectiveDisplayCap('auto', 144)).toBe(144);
  });
});
