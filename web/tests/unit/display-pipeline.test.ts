// Unit tests: DisplayPipeline rAF loop, absolute-deadline pacing, latest-only drawing, duplicate suppression,
// hidden/pause behaviour, long-task/latency stats, and the per-board registry.
// 单测：显示管线 rAF 循环、绝对截止节拍、只画最新帧、同帧去重、隐藏/暂停、长任务/延迟统计与每板注册表。
import { describe, expect, it, afterEach } from 'vitest';
import {
  DisplayPipeline, clearBoardDisplayPipelines, ensureBoardDisplayPipeline, getBoardDisplayPipeline,
  listBoardDisplayPipelines, releaseBoardDisplayPipeline, boardDisplayPipelineCount,
  type DisplayDrawEvent, type DisplayStats
} from '../../src/core/display';
import { FakeDisplayClock, testFrame, type TestFrame } from './displayTestClock';

function makePipeline(options: { setting?: 'auto' | number; detectedHz?: number; onDraw?: (e: DisplayDrawEvent<TestFrame>) => void; longTaskMs?: number } = {}) {
  const clock = new FakeDisplayClock();
  const events: DisplayDrawEvent<TestFrame>[] = [];
  const pipeline = new DisplayPipeline<TestFrame>({
    clock,
    setting: options.setting ?? 'auto',
    detectedHz: options.detectedHz ?? 60,
    longTaskMs: options.longTaskMs ?? 50,
    onDraw: (e) => { events.push(e); options.onDraw?.(e); }
  });
  return { clock, events, pipeline };
}

afterEach(() => { clearBoardDisplayPipelines(); });

describe('DisplayPipeline: latest frame only, no duplicate counting', () => {
  it('keeps only the latest pending frame and draws it exactly once', () => {
    const { clock, events, pipeline } = makePipeline();
    const a = testFrame(0); const b = testFrame(1); const c = testFrame(2);
    expect(pipeline.publish(a)).toBe(true);
    clock.time = 1; expect(pipeline.publish(b)).toBe(true);
    clock.time = 2; expect(pipeline.publish(c)).toBe(true);
    const before = pipeline.getSummary({ nowMs: 2 });
    expect(before.receivedFrames).toBe(3);
    expect(before.drawnFrames).toBe(0);
    expect(before.pending).toBe(true);
    expect(before.displaySkipped).toBe(2); // 3 received - 0 drawn - 1 still pending
    clock.time = 16.67;
    expect(clock.frame()).toBe(1);
    expect(events).toHaveLength(1);
    expect(events[0]!.frame).toBe(c);
    expect(events[0]!.frameSeq).toBe(3);
    expect(events[0]!.supersededSinceLastDraw).toBe(2);
    const after = pipeline.getSummary({ nowMs: 16.67 });
    expect(after.receivedFrames).toBe(3);
    expect(after.drawnFrames).toBe(1);
    expect(after.displaySkipped).toBe(2);
    expect(after.pending).toBe(false);
    // One grace rAF tick keeps the absolute slot grid alive for continuous streams.
    expect(clock.pendingFrames).toBe(1);
    clock.time = 33.34; expect(clock.frame()).toBe(1);
    // No frame arrived by that tick: the loop stops and nothing is redrawn.
    expect(events).toHaveLength(1);
    expect(clock.pendingFrames).toBe(0);
    expect(pipeline.running).toBe(false);
  });

  it('does not count a republished identical frame twice and never redraws it', () => {
    const { clock, events, pipeline } = makePipeline();
    const a = testFrame(0);
    expect(pipeline.publish(a)).toBe(true);
    expect(pipeline.publish(a)).toBe(false);
    expect(pipeline.publish({ ...a })).toBe(false); // same index+seq+epoch+device identity
    clock.frame(16.67);
    expect(events).toHaveLength(1);
    expect(pipeline.publish(a)).toBe(false);
    clock.frame(33.34); // no rAF scheduled: same frame is not redrawn
    expect(events).toHaveLength(1);
    const s = pipeline.getSummary({ nowMs: 33.34 });
    expect(s.receivedFrames).toBe(1);
    expect(s.duplicateFrames).toBe(3);
    expect(s.drawnFrames).toBe(1);
    expect(s.displaySkipped).toBe(0);
  });

  it('supports duplicate detection by object identity for frames without index/seq', () => {
    const clock = new FakeDisplayClock();
    const pipeline = new DisplayPipeline<{ value: number }>({ clock, detectedHz: 60 });
    const a = { value: 1 }; const b = { value: 2 };
    expect(pipeline.publish(a)).toBe(true);
    expect(pipeline.publish(a)).toBe(false);
    expect(pipeline.publish(b)).toBe(true);
    clock.frame(16.67);
    const s = pipeline.getSummary({ nowMs: 16.67 });
    expect(s.receivedFrames).toBe(2);
    expect(s.duplicateFrames).toBe(1);
    expect(s.drawnFrames).toBe(1);
    expect(s.displaySkipped).toBe(1);
  });

  it('draws every accepted frame when the cap covers the panel rate and each frame arrives per tick', () => {
    const { clock, events, pipeline } = makePipeline({ setting: 'auto', detectedHz: 60 });
    for (let i = 0; i < 10; i++) {
      clock.time = i * (1000 / 60) + 0.1;
      pipeline.publish(testFrame(i), { receivedAtMs: clock.time });
      clock.time = (i + 1) * (1000 / 60);
      clock.frame();
    }
    expect(events).toHaveLength(10);
    expect(events.map((e) => e.frame.index)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
    const s = pipeline.getStats({ nowMs: clock.time });
    expect(s.drawnFrames).toBe(10);
    expect(s.displaySkipped).toBe(0);
    expect(s.duplicateFrames).toBe(0);
  });
});

describe('DisplayPipeline: absolute-deadline pacing', () => {
  function runStream(setting: 'auto' | number, detectedHz: number, rafHz: number, durationMs = 1000) {
    const clock = new FakeDisplayClock();
    const events: DisplayDrawEvent<TestFrame>[] = [];
    const pipeline = new DisplayPipeline<TestFrame>({ clock, setting, detectedHz, onDraw: (e) => events.push(e) });
    const period = 1000 / rafHz;
    let tick = 0; let frameIndex = 0;
    while (clock.time < durationMs - 1e-9) {
      tick++;
      clock.time = period * tick;
      pipeline.publish(testFrame(frameIndex++), { receivedAtMs: clock.time - 0.2 });
      clock.frame();
    }
    return { clock, events, pipeline, ticks: tick, framesPublished: frameIndex };
  }

  it('paces draws to the effective cap using absolute deadlines (no 33 ms fixed throttle)', () => {
    const cases: Array<{ setting: 'auto' | number; detected: number; raf: number; expected: number; label: string }> = [
      { setting: 'auto', detected: 60, raf: 60, expected: 60, label: 'auto @60 display' },
      { setting: 'auto', detected: 144, raf: 144, expected: 144, label: 'auto @144 display' },
      { setting: 'auto', detected: 165, raf: 165, expected: 165, label: 'auto @165 display' },
      { setting: 'auto', detected: 200, raf: 200, expected: 200, label: 'auto @200 display' },
      { setting: 30, detected: 60, raf: 60, expected: 30, label: 'cap 30 @60 display' },
      { setting: 30, detected: 144, raf: 144, expected: 30, label: 'cap 30 @144 display' },
      { setting: 60, detected: 144, raf: 144, expected: 60, label: 'cap 60 @144 display' },
      { setting: 120, detected: 144, raf: 144, expected: 120, label: 'cap 120 @144 display' },
      { setting: 120, detected: 60, raf: 60, expected: 60, label: 'cap 120 clamped to 60 display' },
      { setting: 200, detected: 60, raf: 60, expected: 60, label: 'cap 200 clamped to 60 display' },
      { setting: 200, detected: 144, raf: 144, expected: 144, label: 'cap 200 clamped to 144 display' }
    ];
    for (const c of cases) {
      const { events, pipeline, clock } = runStream(c.setting, c.detected, c.raf, 1000);
      expect(Math.abs(events.length - c.expected), c.label + ' draws=' + events.length).toBeLessThanOrEqual(1);
      expect(pipeline.targetHz, c.label).toBe(Math.min(c.setting === 'auto' ? c.detected : c.setting, c.detected));
      const intervals = events.slice(1).map((e, i) => e.nowMs - events[i]!.nowMs);
      const mean = intervals.reduce((a, b) => a + b, 0) / Math.max(1, intervals.length);
      const expectedInterval = 1000 / c.expected;
      expect(Math.abs(mean - expectedInterval), c.label + ' mean interval ' + mean).toBeLessThanOrEqual(expectedInterval * 0.06 + 0.5);
      // Latest frame of the stream is never older than one rAF period + cap period at draw time.
      const last = events[events.length - 1]!;
      const stats = pipeline.getStats({ nowMs: clock.time });
      expect(stats.receivedFrames).toBeGreaterThanOrEqual(events.length);
      expect(stats.drawnFrames).toBe(events.length);
      expect(stats.displaySkipped).toBe(stats.receivedFrames - events.length - (stats.pending ? 1 : 0));
      expect(stats.displaySkipped + stats.drawnFrames + (stats.pending ? 1 : 0)).toBe(stats.receivedFrames);
      expect(last.frame.index).toBeGreaterThan(0);
    }
  });

  it('renders at the panel rate on a 144 Hz display without 33 ms fixed throttling', () => {
    const { events } = runStream('auto', 144, 144, 1000);
    expect(events.length).toBeGreaterThanOrEqual(140);
    const mean = (events[events.length - 1]!.nowMs - events[0]!.nowMs) / (events.length - 1);
    expect(mean).toBeGreaterThan(6.5);
    expect(mean).toBeLessThan(7.4);
  });

  it('skips stale slots after a long stall instead of catching up with a burst', () => {
    const clock = new FakeDisplayClock();
    const events: number[] = [];
    const pipeline = new DisplayPipeline<TestFrame>({ clock, setting: 30, detectedHz: 60, onDraw: (e) => events.push(e.nowMs) });
    let idx = 0;
    pipeline.publish(testFrame(idx++), { receivedAtMs: 0 });
    clock.time = 16.67; clock.frame(); // draw 1 (anchor 16.67, slot 0)
    expect(events).toEqual([16.67]);
    // Simulate a long main-thread stall: frames keep arriving but no rAF fires for ~180 ms.
    for (let t = 20; t < 200; t += 10) {
      clock.time = t;
      pipeline.publish(testFrame(idx++), { receivedAtMs: t });
    }
    clock.time = 200;
    pipeline.publish(testFrame(idx++), { receivedAtMs: 199 });
    clock.frame(); // one draw for the whole stall; stale slots are skipped, not replayed
    expect(events).toHaveLength(2);
    expect(events[1]).toBe(200);
    // Absolute slot 6 is due at 16.67 + 6 * 33.333 = 216.67: one normal draw, no catch-up burst.
    clock.time = 210;
    pipeline.publish(testFrame(idx++), { receivedAtMs: 210 });
    clock.time = 216.67;
    clock.frame();
    expect(events).toHaveLength(3);
    expect(events[2]).toBeCloseTo(216.67, 5);
    const s = pipeline.getStats({ nowMs: clock.time });
    expect(s.stalls).toBe(1);
    expect(s.receivedFrames).toBe(idx);
    expect(s.drawnFrames).toBe(3);
    expect(s.displaySkipped).toBe(idx - 3);
  });
});

describe('DisplayPipeline: hidden tab and user pause', () => {
  it('pauses while hidden, keeps receiving frames as skipped and draws only the latest on resume', () => {
    const { clock, events, pipeline } = makePipeline();
    pipeline.publish(testFrame(0), { receivedAtMs: 0 });
    clock.frame(16.67);
    expect(events).toHaveLength(1);
    clock.setVisible(false);
    expect(pipeline.hidden).toBe(true);
    for (let i = 1; i <= 5; i++) {
      clock.time += 10;
      pipeline.publish(testFrame(i), { receivedAtMs: clock.time });
    }
    expect(clock.pendingFrames).toBe(0); // no rAF while hidden
    const hiddenStats = pipeline.getSummary({ nowMs: clock.time });
    expect(hiddenStats.hidden).toBe(true);
    expect(hiddenStats.receivedFrames).toBe(6);
    expect(hiddenStats.drawnFrames).toBe(1);
    expect(hiddenStats.displaySkipped).toBe(4); // 6 received - 1 drawn - 1 latest pending still waiting
    expect(hiddenStats.pending).toBe(true);
    clock.setVisible(true);
    expect(clock.pendingFrames).toBe(1); // resume schedules exactly one rAF
    clock.time += 16.67;
    clock.frame();
    expect(events).toHaveLength(2); // latest only, no catch-up
    expect(events[1]!.frame.index).toBe(5);
    expect(events[1]!.supersededSinceLastDraw).toBe(4);
    const resumed = pipeline.getSummary({ nowMs: clock.time });
    expect(resumed.hidden).toBe(false);
    expect(resumed.drawnFrames).toBe(2);
    expect(resumed.displaySkipped).toBe(4); // monotonic: the latest pending frame moved to drawn
    expect(resumed.pending).toBe(false);
    // Normal drawing resumes with the next frame.
    clock.time += 20;
    pipeline.publish(testFrame(6), { receivedAtMs: clock.time });
    clock.time += 16.67; clock.frame();
    expect(events).toHaveLength(3);
    expect(events[2]!.frame.index).toBe(6);
  });

  it('user pause stops drawing and resume draws only the latest pending frame', () => {
    const { clock, events, pipeline } = makePipeline();
    pipeline.publish(testFrame(0), { receivedAtMs: 0 });
    clock.frame(16.67);
    expect(events).toHaveLength(1);
    pipeline.setPaused(true);
    expect(pipeline.paused).toBe(true);
    clock.time = 20; pipeline.publish(testFrame(1), { receivedAtMs: 20 });
    clock.time = 30; pipeline.publish(testFrame(2), { receivedAtMs: 30 });
    expect(clock.pendingFrames).toBe(0);
    const paused = pipeline.getSummary({ nowMs: 30 });
    expect(paused.paused).toBe(true);
    expect(paused.receivedFrames).toBe(3);
    expect(paused.drawnFrames).toBe(1);
    expect(paused.displaySkipped).toBe(1); // newest frame is still pending (will be drawn on resume)
    expect(paused.pending).toBe(true);
    pipeline.setPaused(false);
    expect(clock.pendingFrames).toBe(1);
    clock.time = 46.67; clock.frame();
    expect(events).toHaveLength(2);
    expect(events[1]!.frame.index).toBe(2);
    expect(events[1]!.supersededSinceLastDraw).toBe(1);
  });

  it('pause before the first draw keeps the latest frame pending until resume', () => {
    const { clock, events, pipeline } = makePipeline();
    pipeline.publish(testFrame(0), { receivedAtMs: 0 });
    pipeline.setPaused(true);
    expect(clock.pendingFrames).toBe(0);
    clock.time = 10; pipeline.publish(testFrame(1), { receivedAtMs: 10 });
    expect(events).toHaveLength(0);
    pipeline.setPaused(false);
    clock.time = 26.67; clock.frame();
    expect(events).toHaveLength(1);
    expect(events[0]!.frame.index).toBe(1);
    expect(events[0]!.latencyMs).toBeCloseTo(16.67, 5);
  });
});

describe('DisplayPipeline: stats, long tasks, latency and listener isolation', () => {
  it('measures draw durations, long tasks and stalls', () => {
    const clock = new FakeDisplayClock();
    const events: DisplayDrawEvent<TestFrame>[] = [];
    let slow = true;
    const pipeline = new DisplayPipeline<TestFrame>({
      clock, detectedHz: 60, longTaskMs: 50,
      onDraw: (e) => { events.push(e); if (slow) { slow = false; clock.advance(60); } }
    });
    pipeline.publish(testFrame(0), { receivedAtMs: 0 });
    clock.time = 16.67; clock.frame(); // draw start 16.67, sink advances to 76.67 => 60 ms draw
    expect(events).toHaveLength(1);
    let s = pipeline.getStats({ nowMs: 76.67 });
    expect(s.longTasks).toBe(1);
    expect(s.maxDrawMs).toBeCloseTo(60, 5);
    expect(s.drawMsP50).toBeCloseTo(60, 5);
    expect(s.drawMsP99).toBeCloseTo(60, 5);
    expect(s.stalls).toBe(0);
    // Next draw 76.67 ms later => interval stall (> 50 ms) and a normal short draw.
    clock.time = 93.34; pipeline.publish(testFrame(1), { receivedAtMs: 90 });
    clock.frame();
    expect(events).toHaveLength(2);
    s = pipeline.getStats({ nowMs: 93.34 });
    expect(s.longTasks).toBe(1);
    expect(s.stalls).toBe(1);
    expect(s.drawIntervalMsMax).toBeCloseTo(76.67, 3);
    expect(s.sampleCounts.drawDurations).toBe(2);
    expect(s.sampleCounts.drawIntervals).toBe(1);
  });

  it('reports receive-to-draw latency quantiles and data age', () => {
    const { clock, events, pipeline } = makePipeline();
    clock.time = 10;
    pipeline.publish(testFrame(0), { receivedAtMs: 10 });
    clock.time = 25; clock.frame(); // anchor 25, slot 0
    expect(events[0]!.latencyMs).toBe(15);
    clock.time = 30; pipeline.publish(testFrame(1), { receivedAtMs: 30 });
    clock.time = 41.67; clock.frame(); // slot 1
    expect(events[1]!.latencyMs).toBeCloseTo(11.67, 5);
    clock.time = 45; pipeline.publish(testFrame(2), { receivedAtMs: 40 });
    clock.time = 58.34; clock.frame(); // slot 2
    expect(events[2]!.latencyMs).toBeCloseTo(18.34, 5);
    const s = pipeline.getStats({ nowMs: 60 });
    expect(s.latencyMsP50).toBeCloseTo(15, 5);
    expect(s.latencyMsMax).toBeCloseTo(18.34, 5);
    expect(s.latencyMsP95).toBeGreaterThan(15);
    expect(s.dataAgeMs).toBeCloseTo(20, 5); // now(60) - receivedAt(40)
    expect(s.lastDrawAtMs).toBeCloseTo(58.34, 5);
    expect(s.elapsedMs).toBe(50);
    expect(s.averageRenderFps).toBeCloseTo(3 / 0.05, 5);
  });

  it('computes rolling render FPS and frame intervals from actual draws', () => {
    const { clock, events, pipeline } = makePipeline({ detectedHz: 60 });
    for (let i = 0; i < 60; i++) {
      clock.time = (i + 1) * (1000 / 60);
      pipeline.publish(testFrame(i), { receivedAtMs: clock.time - 0.5 });
      clock.frame();
    }
    expect(events).toHaveLength(60);
    const s = pipeline.getStats({ nowMs: clock.time });
    expect(s.renderFps).toBeGreaterThan(56);
    expect(s.renderFps).toBeLessThan(64);
    expect(s.drawIntervalMsP50).toBeGreaterThan(15);
    expect(s.drawIntervalMsP95).toBeLessThan(18.5);
    expect(s.sampleCounts.latencies).toBe(60);
    expect(s.sampleCounts.drawIntervals).toBe(59);
    // After 2 s idle the rolling FPS decays to zero while counters are kept.
    const later = pipeline.getStats({ nowMs: clock.time + 2000 });
    expect(later.renderFps).toBe(0);
    expect(later.drawnFrames).toBe(60);
    expect(later.displaySkipped).toBe(0);
  });

  it('isolates throwing listeners, counts errors and keeps drawing', () => {
    const { clock, events, pipeline } = makePipeline();
    pipeline.subscribeDraw(() => { throw new Error('boom'); });
    pipeline.subscribePublish(() => { throw new Error('publish boom'); });
    expect(pipeline.publish(testFrame(0))).toBe(true);
    clock.frame(16.67);
    expect(events).toHaveLength(1);
    let s = pipeline.getSummary({ nowMs: 16.67 });
    expect(s.listenerErrors).toBe(2);
    expect(s.drawnFrames).toBe(1);
    clock.time = 40; pipeline.publish(testFrame(1));
    clock.time = 60; clock.frame();
    expect(events).toHaveLength(2);
    s = pipeline.getSummary({ nowMs: 60 });
    expect(s.listenerErrors).toBe(4);
    expect(s.drawnFrames).toBe(2);
  });

  it('runs publish listeners at full rate without drawing (recording/trend path)', () => {
    const { clock, events, pipeline } = makePipeline();
    const seen: number[] = [];
    pipeline.subscribePublish((_f, seq) => seen.push(seq));
    for (let i = 0; i < 1000; i++) {
      clock.time = i * 0.5;
      pipeline.publish(testFrame(i), { receivedAtMs: clock.time });
    }
    expect(seen).toHaveLength(1000);
    expect(seen[0]).toBe(1);
    expect(seen[999]).toBe(1000);
    expect(events).toHaveLength(0);
    const before = pipeline.getSummary({ nowMs: clock.time });
    expect(before.receivedFrames).toBe(1000);
    expect(before.drawnFrames).toBe(0);
    expect(before.pending).toBe(true);
    expect(before.displaySkipped).toBe(999); // latest frame still pending; 999 superseded
    // Single rAF tick then draws the latest frame once, skipping 999.
    clock.time = 501; clock.frame();
    expect(events).toHaveLength(1);
    expect(events[0]!.frame.index).toBe(999);
    expect(events[0]!.supersededSinceLastDraw).toBe(999);
    const after = pipeline.getSummary({ nowMs: 501 });
    expect(after.displaySkipped).toBe(999); // unchanged: pending frame moved to drawn
  });

  it('discardPending drops the undrawn frame without double counting; reset clears stats', () => {
    const { clock, events, pipeline } = makePipeline();
    pipeline.publish(testFrame(0));
    clock.time = 5; pipeline.publish(testFrame(1));
    pipeline.discardPending();
    expect(pipeline.hasPending).toBe(false);
    expect(clock.pendingFrames).toBe(0);
    clock.time = 16.67; clock.frame();
    expect(events).toHaveLength(0);
    let s = pipeline.getSummary({ nowMs: 16.67 });
    expect(s.receivedFrames).toBe(2);
    expect(s.drawnFrames).toBe(0);
    expect(s.displaySkipped).toBe(2);
    pipeline.reset();
    s = pipeline.getSummary({ nowMs: 16.67 });
    expect(s.receivedFrames).toBe(0);
    expect(s.drawnFrames).toBe(0);
    expect(s.displaySkipped).toBe(0);
    expect(s.lastDrawAtMs).toBeNull();
    expect(pipeline.lastDrawnFrame).toBeNull();
    pipeline.publish(testFrame(2));
    clock.time = 40; clock.frame();
    expect(events).toHaveLength(1);
    expect(events[0]!.frame.index).toBe(2);
  });
});

describe('DisplayPipeline: settings and rate changes', () => {
  it('derives target Hz from setting and detected rate', () => {
    const clock = new FakeDisplayClock();
    const pipeline = new DisplayPipeline({ clock, setting: 'auto', detectedHz: 60 });
    expect(pipeline.targetHz).toBe(60);
    pipeline.setSetting(120);
    expect(pipeline.targetHz).toBe(60); // manual above detected is clamped
    pipeline.setDetectedHz(144);
    expect(pipeline.targetHz).toBe(120);
    pipeline.setSetting('auto');
    expect(pipeline.targetHz).toBe(144);
    pipeline.setSetting(240);
    expect(pipeline.targetHz).toBe(144);
    pipeline.setSetting(30);
    expect(pipeline.targetHz).toBe(30);
    pipeline.setDetectedHz(0); // invalid falls back to 60
    expect(pipeline.detectedHz).toBe(60);
    expect(pipeline.targetHz).toBe(30);
  });

  it('applies a new cap to subsequent draws without dropping the pending latest frame', () => {
    const clock = new FakeDisplayClock();
    const events: DisplayDrawEvent<TestFrame>[] = [];
    const pipeline = new DisplayPipeline<TestFrame>({ clock, setting: 30, detectedHz: 60, onDraw: (e) => events.push(e) });
    let idx = 0;
    for (let t = 1; t <= 60; t++) {
      clock.time = t * (1000 / 60);
      pipeline.publish(testFrame(idx++), { receivedAtMs: clock.time });
      if (t === 20) pipeline.setSetting(60);
      clock.frame();
    }
    // ~19 ticks at 30 Hz => ~10 draws; after setSetting(60) the remaining 41 ticks draw every tick => ~51 total.
    expect(events.length).toBeGreaterThanOrEqual(49);
    expect(events.length).toBeLessThanOrEqual(53);
    const s = pipeline.getSummary({ nowMs: clock.time });
    expect(s.drawnFrames).toBe(events.length);
    expect(s.displaySkipped).toBe(idx - events.length);
  });
});

describe('DisplayPipeline: registry', () => {
  it('creates one pipeline per board, reuses it and updates sinks/settings', () => {
    const sinkEvents: number[] = [];
    const first = ensureBoardDisplayPipeline<TestFrame>('board-1', { clock: new FakeDisplayClock(), setting: 30, detectedHz: 60, onDraw: (e) => sinkEvents.push(e.frame.index) });
    const second = ensureBoardDisplayPipeline<TestFrame>('board-1', { setting: 120 });
    expect(second).toBe(first);
    expect(first.setting).toBe(120);
    expect(first.targetHz).toBe(60);
    expect(getBoardDisplayPipeline('board-1')).toBe(first);
    expect(getBoardDisplayPipeline('missing')).toBeNull();
    expect(boardDisplayPipelineCount()).toBe(1);
    expect(listBoardDisplayPipelines().get('board-1')).toBe(first);
    // The clock of the first creation is kept; publish via the pipeline and fire the sink.
    first.publish(testFrame(7));
    const other = ensureBoardDisplayPipeline<TestFrame>('board-2', { detectedHz: 60, setting: 'auto' });
    expect(other).not.toBe(first);
    expect(boardDisplayPipelineCount()).toBe(2);
    releaseBoardDisplayPipeline('board-1');
    expect(getBoardDisplayPipeline('board-1')).toBeNull();
    expect(first.isDestroyed).toBe(true);
    expect(boardDisplayPipelineCount()).toBe(1);
    const recreated = ensureBoardDisplayPipeline<TestFrame>('board-1', { detectedHz: 60 });
    expect(recreated).not.toBe(first);
    expect(recreated.isDestroyed).toBe(false);
    clearBoardDisplayPipelines();
    expect(boardDisplayPipelineCount()).toBe(0);
  });

  it('destroy stops scheduling and publishing', () => {
    const clock = new FakeDisplayClock();
    const events: number[] = [];
    const pipeline = new DisplayPipeline<TestFrame>({ clock, detectedHz: 60, onDraw: (e) => events.push(e.frame.index) });
    pipeline.publish(testFrame(0));
    expect(clock.pendingFrames).toBe(1);
    pipeline.destroy();
    expect(pipeline.isDestroyed).toBe(true);
    expect(clock.pendingFrames).toBe(0);
    expect(pipeline.publish(testFrame(1))).toBe(false);
    clock.time = 16.67; clock.frame();
    expect(events).toHaveLength(0);
  });
});
