// Round 8 W acceptance: display refresh settings 30..240/auto, receive vs render vs record vs display-skip separation,
// same-frame no double count, background tab pause + recording continuity, heartbeat/link-loss safe stop (no auto resume),
// unplug safety, high-DPI (deviceScaleFactor 2) context, theme switch, page switching and bilingual UI while acquiring.
// 第 8 轮 W 验收：显示刷新设置、收包/渲染/录制/显示跳过分离、同帧不重复计数、后台暂停与记录连续、失联安全停机、
// 高 DPI、主题、切页与双语采集。
import { test, expect, type Page } from '@playwright/test';
import { unplugSerial } from './helpers';
import {
  addV11Board, closeSettings, diagValue, dismissPrompts, openSettings, openV11,
  readDisplayStats, readStatusFlow, readStoredRecording, readV11, setDisplayRefresh, setSyntheticVisibility,
  startV11, stopV11, waitV11, writeV11Evidence
} from './v11-helpers';

function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  return errors;
}

const SENSOR_S04 = '44444444-4444-4444-8444-444444444444';

async function setupH743Acquiring(page: Page, cap: 30 | 60 | 120): Promise<{ boardId: string; detected: number; effective: number; hint: string }> {
  await openV11(page);
  const board = await addV11Board(page, 'h743');
  const info = await setDisplayRefresh(page, cap);
  await startV11(page, 20);
  return { boardId: board.id, detected: info.detected, effective: info.effective, hint: info.text };
}

test('display refresh settings; 30 Hz cap separates RX / render / recording / display skip and never double-counts a frame', async ({ page }) => {
  test.setTimeout(200_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page);
  const h743 = await addV11Board(page, 'h743');
  const boardId = h743.id;
  const settings = JSON.parse((await page.evaluate(() => localStorage.getItem('arrayreader.web.v1.settings'))) ?? '{}');
  expect(settings.displayRefresh ?? 'auto').toBe('auto');
  expect(settings.experimentalProfiles ?? false).toBe(false);

  await openSettings(page);
  const optionValues = await page.getByTestId('settings-display-refresh').locator('option').evaluateAll((els) => els.map((e) => (e as HTMLOptionElement).value));
  expect(optionValues).toEqual(['auto', '30', '60', '90', '120', '144', '165', '200', '240']);
  await expect(page.getByTestId('settings-display-refresh')).toHaveValue('auto');
  const hintAuto = await page.getByTestId('display-refresh-hint').evaluate((el) => ({
    setting: (el as HTMLElement).dataset.setting, detected: Number((el as HTMLElement).dataset.detected), effective: Number((el as HTMLElement).dataset.effective), text: (el as HTMLElement).innerText.replace(/\s+/g, ' ').trim()
  }));
  expect(hintAuto.setting).toBe('auto');
  expect(hintAuto.detected).toBeGreaterThanOrEqual(20);
  expect(hintAuto.effective).toBe(hintAuto.detected);
  expect(hintAuto.text).toContain('检测屏幕约');
  expect(hintAuto.text).toContain('有效上限');
  await expect(page.getByTestId('settings-experimental-profiles')).not.toBeChecked();
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-01-settings-display-refresh-options.png' });
  await closeSettings(page);

  const cap30 = await setDisplayRefresh(page, 30);
  // Headless CI runners can detect a screen refresh below 30 Hz; the product clamps the effective cap
  // to the freshly detected value. Keep asserting the 30 setting while deriving the effective target.
  const expected30 = Math.min(30, cap30.detected);
  expect(cap30.setting).toBe('30');
  expect(cap30.effective).toBe(expected30);
  if (cap30.detected < 30) {
    expect(cap30.text).toContain('已按 ' + cap30.detected + ' Hz 生效');
  } else {
    expect(cap30.text).toContain('有效上限 30 Hz');
  }
  expect(cap30.text).toContain('检测屏幕约 ' + cap30.detected + ' Hz');
  expect((await page.evaluate(() => localStorage.getItem('arrayreader.web.v1.settings'))) ?? '').toContain('"displayRefresh":30');

  await startV11(page, 20);
  let state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.state === 'acquiring' && b.framesReceived >= 100 && b.displaySkipped > 10 && b.renderFps > 0;
  }, 20_000);
  let board = state.boards.find((b) => b.id === boardId)!;
  let stats = await readDisplayStats(page, boardId);
  expect(stats).toBeTruthy();
  expect(String(stats.setting)).toBe('30');
  expect(stats.targetHz).toBe(expected30);
  expect(stats.detectedHz).toBeGreaterThanOrEqual(20);
  expect(board.displayTargetHz).toBe(expected30);
  expect(board.displayDetectedHz).toBe(stats.detectedHz);
  expect(board.droppedFrames).toBe(0);
  expect(stats.receivedFrames).toBeGreaterThanOrEqual(90);
  expect(stats.drawnFrames).toBeGreaterThan(8);
  expect(stats.drawnFrames).toBeLessThan(stats.receivedFrames);
  expect(stats.displaySkipped).toBeGreaterThan(0);
  expect(stats.duplicateFrames).toBe(0); // a frame is never accepted/drawn twice
  // Every accepted frame is either drawn, superseded (display skip), or still pending; nothing vanishes or duplicates.
  expect(stats.receivedFrames - stats.drawnFrames - stats.displaySkipped).toBe(stats.pending ? 1 : 0);
  expect(stats.renderFps).toBeGreaterThan(5);
  expect(stats.renderFps).toBeLessThanOrEqual(expected30 + 6);
  expect(stats.averageRenderFps).toBeLessThanOrEqual(expected30 + 6);
  // Compare counters read at (roughly) the same moment: the display keeps drawing between reads.
  const fresh = await readV11(page);
  const freshBoard = fresh.boards.find((b) => b.id === boardId)!;
  expect(Math.abs(freshBoard.displaySkipped - stats.displaySkipped)).toBeLessThanOrEqual(10);
  expect(Math.abs(freshBoard.renderFps - stats.renderFps)).toBeLessThanOrEqual(6);
  expect(freshBoard.displayFrameIndex).not.toBeNull();
  expect(freshBoard.latestFrameIndex).not.toBeNull();
  // The drawn index is owned by the rAF draw sink while latestFrameIndex is a 5 Hz UI snapshot, so they can differ by a
  // few frames under load; the displayed frame must never run ahead of the accepted frame stream.
  const guardStats = await readDisplayStats(page, boardId);
  expect(freshBoard.displayFrameIndex!).toBeLessThanOrEqual(guardStats.receivedFrames + 5);
  expect(freshBoard.latestFrameIndex!).toBeLessThanOrEqual(guardStats.receivedFrames + 3);

  const flow = await readStatusFlow(page);
  expect(flow.rx).toBeGreaterThan(60);
  expect(flow.render).toBeLessThanOrEqual(expected30 + 6);
  expect(flow.rx).toBeGreaterThan(flow.render + 20);
  expect(flow.skipped).toBeGreaterThan(0);
  expect(flow.dropped).toBe(0);
  expect(flow.rec).toBe(0);
  expect(flow.text).toContain('显示跳过');
  expect(flow.text).toContain('数据丢帧');
  expect(flow.text).toContain('收');
  expect(flow.title).toContain('显示目标 ' + expected30 + ' Hz');
  // flow/stats/diag are read sequentially while display-skip keeps growing (~70/s at 100 Hz under a 30 Hz cap): allow the read skew.
  expect(Math.abs(flow.skipped - stats.displaySkipped)).toBeLessThanOrEqual(14);
  const freshFlow = await readV11(page);
  const freshFlowBoard = freshFlow.boards.find((b) => b.id === boardId)!;
  expect(Math.abs(Number(await page.getByTestId('diag-display-skipped').getAttribute('data-value')) - freshFlowBoard.displaySkipped)).toBeLessThanOrEqual(4);
  expect(await diagValue(page, 'diag-rx-fps')).toBeGreaterThan(50);
  expect(await diagValue(page, 'diag-render-fps')).toBeLessThanOrEqual(expected30 + 10);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-02-cap30-rx-render-skipped.png' });
  evidence.initial = { expected30, detected30: cap30.detected, stats, flow, board: { frames: freshFlowBoard.framesReceived, renderFps: freshFlowBoard.renderFps, displaySkipped: freshFlowBoard.displaySkipped, displayIndex: freshFlowBoard.displayFrameIndex, latestIndex: freshFlowBoard.latestFrameIndex } };

  // Record under the 30 Hz cap: every received frame must still be recorded (display skip never downsamples the record).
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible({ timeout: 8_000 });
  state = await waitV11(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && r.frameCount >= 15);
  }, 12_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const tA = Date.now();
  const statsA = await readDisplayStats(page, boardId);
  const recA = (await readV11(page)).recordings.find((r) => r.id === recId)!;
  let stateB = await waitV11(page, (s) => {
    const r = s.recordings.find((x) => x.id === recId && x.status === 'recording');
    return Boolean(r && r.frameCount >= recA.frameCount + 80);
  }, 12_000);
  await page.waitForTimeout(250);
  const tB = Date.now();
  const statsB = await readDisplayStats(page, boardId);
  const recB = (await readV11(page)).recordings.find((r) => r.id === recId)!;
  const flowB = await readStatusFlow(page);
  expect(flowB.rec).toBeGreaterThan(50); // recording FPS tracks the source rate, not the 30 Hz display cap
  expect(flowB.rx).toBeGreaterThan(flowB.render + 20);
  expect(flowB.skipped).toBeGreaterThan(flow.skipped);
  const receivedDelta = statsB.receivedFrames - statsA.receivedFrames;
  const drawnDelta = statsB.drawnFrames - statsA.drawnFrames;
  const skippedDelta = statsB.displaySkipped - statsA.displaySkipped;
  const recDelta = recB.frameCount - recA.frameCount;
  const seconds = (tB - tA) / 1000;
  expect(receivedDelta).toBeGreaterThanOrEqual(50);
  expect(drawnDelta).toBeLessThanOrEqual(Math.ceil(36 * seconds) + 3);
  expect(skippedDelta).toBeGreaterThan(10);
  // Recording stores every received frame, far above the drawn frame count.
  expect(recDelta).toBeGreaterThanOrEqual(receivedDelta - 15);
  expect(recDelta).toBeLessThanOrEqual(receivedDelta + 25);
  expect(recDelta).toBeGreaterThan(drawnDelta * 2);
  expect(recB.frameCount).toBeGreaterThanOrEqual(recA.frameCount + 50);

  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 30Hz 显示上限全量记录');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await waitV11(page, (s) => s.recordings.some((r) => r.id === recId && r.status === 'saved'), 12_000);
  const rec = state.recordings.find((r) => r.id === recId)!;
  const stored = await readStoredRecording(page, recId);
  expect(rec.frameCount).toBe(stored.frameCount);
  expect(rec.frameCount).toBeGreaterThanOrEqual(receivedDelta - 10);
  expect(rec.lastFrameIndex).not.toBeNull();
  expect(rec.firstFrameIndex).not.toBeNull();
  const dropped = Number(rec.anomalies?.droppedFrames ?? 0);
  expect(dropped).toBeLessThanOrEqual(2);
  expect(rec.frameCount + dropped).toBe(rec.lastFrameIndex! - rec.firstFrameIndex! + 1);
  expect(stored.indices.length).toBe(rec.frameCount);
  expect(stored.dataLengths.every((n) => n === 144)).toBe(true);
  expect(rec.anomalies).toBeTruthy();
  expect(rec.anomalies.displaySkipped).toBeUndefined(); // display skip is not a data anomaly
  expect(board.droppedFrames).toBe(0);

  const statsC = await readDisplayStats(page, boardId);
  expect(statsC.duplicateFrames).toBe(0);
  expect(statsC.receivedFrames - statsC.drawnFrames - statsC.displaySkipped).toBe(statsC.pending ? 1 : 0);
  evidence.recording = { recId, frameCount: rec.frameCount, storedFrames: stored.frameCount, receivedDelta, drawnDelta, skippedDelta, recDelta, dropped, firstFrameIndex: rec.firstFrameIndex, lastFrameIndex: rec.lastFrameIndex, statsAtStart: { received: statsA.receivedFrames, drawn: statsA.drawnFrames, skipped: statsA.displaySkipped }, statsAtEnd: { received: statsB.receivedFrames, drawn: statsB.drawnFrames, skipped: statsB.displaySkipped } };
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-03-cap30-recording-full-rate.png' });
  await stopV11(page);

  expect(errors).toEqual([]);
  writeV11Evidence('r8-30-display-cap30-summary.json', { ...evidence, errors });
});

test('120 Hz option clamps to detected screen with a hint; render FPS rises and display-skip ratio drops while RX/record stay full', async ({ page }) => {
  test.setTimeout(200_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page);
  const h743 = await addV11Board(page, 'h743');
  const boardId = h743.id;
  const cap30 = await setDisplayRefresh(page, 30);
  const expected30 = Math.min(30, cap30.detected);
  expect(cap30.effective).toBe(expected30);
  if (cap30.detected < 30) {
    expect(cap30.text).toContain('已按 ' + cap30.detected + ' Hz 生效');
  } else {
    expect(cap30.text).toContain('有效上限 30 Hz');
  }
  await startV11(page, 20);
  await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.framesReceived >= 90 && b.renderFps > 0 && b.displaySkipped > 10;
  }, 20_000);

  // Sample at 30 Hz over ~1.4 s.
  const s30a = await readDisplayStats(page, boardId);
  const t30a = Date.now();
  await page.waitForTimeout(1400);
  const s30b = await readDisplayStats(page, boardId);
  const t30b = Date.now();
  expect(String(s30a.setting)).toBe('30');
  expect(s30b.targetHz).toBe(expected30);
  const rx30 = s30b.receivedFrames - s30a.receivedFrames;
  const drawn30 = s30b.drawnFrames - s30a.drawnFrames;
  const skip30 = s30b.displaySkipped - s30a.displaySkipped;
  const sec30 = (t30b - t30a) / 1000;
  expect(rx30).toBeGreaterThan(60);
  expect(drawn30 / sec30).toBeGreaterThan(15);
  expect((drawn30 / sec30)).toBeLessThanOrEqual(expected30 + 6);
  expect(skip30 / rx30).toBeGreaterThan(0.45);
  const flow30 = await readStatusFlow(page);
  expect(flow30.render).toBeLessThanOrEqual(expected30 + 6);
  expect(flow30.skipped).toBeGreaterThan(0);

  // Switch to 120 Hz while acquiring: hint reports detected/effective and explicit clamping note when the screen is lower.
  const cap120 = await setDisplayRefresh(page, 120);
  expect(cap120.setting).toBe('120');
  const expectedEffective = Math.min(120, cap120.detected);
  expect(cap120.effective).toBe(expectedEffective);
  if (cap120.detected < 120) {
    expect(cap120.text).toContain('已按 ' + cap120.detected + ' Hz 生效');
  } else {
    expect(cap120.text).toContain('有效上限 120 Hz');
  }
  expect(cap120.text).toContain('检测屏幕约 ' + cap120.detected + ' Hz');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-04-settings-120-clamped.png' });

  await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.displayTargetHz === expectedEffective && b.state === 'acquiring';
  }, 8_000);
  await page.waitForTimeout(700);
  const s120a = await readDisplayStats(page, boardId);
  const t120a = Date.now();
  await page.waitForTimeout(1500);
  const s120b = await readDisplayStats(page, boardId);
  const t120b = Date.now();
  expect(String(s120b.setting)).toBe('120');
  expect(s120b.targetHz).toBe(expectedEffective);
  expect(s120b.detectedHz).toBe(cap120.detected);
  const rx120 = s120b.receivedFrames - s120a.receivedFrames;
  const drawn120 = s120b.drawnFrames - s120a.drawnFrames;
  const skip120 = s120b.displaySkipped - s120a.displaySkipped;
  const sec120 = (t120b - t120a) / 1000;
  expect(rx120).toBeGreaterThan(60);
  expect(drawn120 / sec120).toBeLessThanOrEqual(expectedEffective + 5);
  const flow120 = await readStatusFlow(page);
  expect(flow120.render).toBeLessThanOrEqual(expectedEffective + 5);
  expect(flow120.rx).toBeGreaterThan(60);
  expect(flow120.dropped).toBe(0);
  expect(s120b.duplicateFrames).toBe(0);
  expect(s120b.receivedFrames - s120b.drawnFrames - s120b.displaySkipped).toBe(s120b.pending ? 1 : 0);
  let compared = false;
  if (expectedEffective > 30) {
    compared = true;
    expect(drawn120 / sec120).toBeGreaterThan(drawn30 / sec30 + 8); // higher cap really draws more uniques
    expect(skip120 / rx120).toBeLessThan(skip30 / rx30 - 0.08); // and skips a smaller share
  }
  evidence.cap30 = { rx: rx30, drawn: drawn30, skipped: skip30, seconds: sec30, renderFps: s30b.renderFps, targetHz: s30b.targetHz, detectedHz: s30b.detectedHz };
  evidence.cap120 = { rx: rx120, drawn: drawn120, skipped: skip120, seconds: sec120, renderFps: s120b.renderFps, targetHz: s120b.targetHz, detectedHz: s120b.detectedHz, compared, hint: cap120.text };
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-05-120-clamped-acquiring.png' });
  await stopV11(page);

  // Setting persists across reload; effective cap is reported again from the same screen detection.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await openSettings(page);
  await expect(page.getByTestId('settings-display-refresh')).toHaveValue('120');
  await page.waitForTimeout(400); // let the new page's rAF screen detection settle
  const persisted = await page.getByTestId('display-refresh-hint').evaluate((el) => ({ setting: (el as HTMLElement).dataset.setting, detected: Number((el as HTMLElement).dataset.detected), effective: Number((el as HTMLElement).dataset.effective), text: (el as HTMLElement).innerText.replace(/\s+/g, ' ') }));
  // Detection can differ between page loads under CPU contention: compare effective against the freshly detected value.
  expect(persisted.setting).toBe('120');
  expect(persisted.detected).toBeGreaterThanOrEqual(20);
  expect(persisted.effective).toBe(Math.min(120, persisted.detected));
  expect(persisted.text).toContain('检测屏幕约 ' + persisted.detected + ' Hz');
  expect(persisted.text).toContain('有效上限 ' + persisted.effective + ' Hz');
  evidence.persisted = persisted;
  await closeSettings(page);

  expect(errors).toEqual([]);
  writeV11Evidence('r8-30-display-120-summary.json', { ...evidence, errors });
});

test('hidden tab pauses drawing but keeps receiving/recording; heartbeat or link loss safely stops with visible alert and no auto-resume', async ({ browser }) => {
  test.setTimeout(260_000);
  const errors: string[] = [];
  const evidence: Record<string, unknown> = {};
  const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await context.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openV11(page);
  const h743 = await addV11Board(page, 'h743');
  const boardId = h743.id;
  await setDisplayRefresh(page, 30);
  await startV11(page, 20);
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible({ timeout: 8_000 });
  let state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    const r = s.recordings.find((x) => x.status === 'recording');
    return b.framesReceived >= 70 && b.displaySkipped > 10 && Boolean(r && r.frameCount >= 15);
  }, 20_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const sid = state.boards.find((b) => b.id === boardId)!.session!.sid;
  let board = state.boards.find((b) => b.id === boardId)!;
  const before = {
    frames: board.framesReceived, displayIndex: board.displayFrameIndex, displaySkipped: board.displaySkipped,
    stats: await readDisplayStats(page, boardId), recFrames: state.recordings.find((r) => r.id === recId)!.frameCount
  };
  expect(before.stats.hidden).toBe(false);
  expect(before.stats.running).toBe(true);

  // ---- Synthetic visibilitychange (headless-safe): rAF drawing pauses, receive + recording keep running ----
  await setSyntheticVisibility(page, true);
  await page.waitForTimeout(300);
  const hiddenStart = await readV11(page);
  const hiddenStatsStart = await readDisplayStats(page, boardId);
  expect(hiddenStatsStart.hidden).toBe(true);
  expect(hiddenStatsStart.running).toBe(false);
  const hiddenStartBoard = hiddenStart.boards.find((b) => b.id === boardId)!;
  const hiddenStartRec = hiddenStart.recordings.find((r) => r.id === recId)!;
  expect(hiddenStartBoard.state).toBe('acquiring');
  await page.waitForTimeout(1200);
  const hiddenEnd = await readV11(page);
  const hiddenStatsEnd = await readDisplayStats(page, boardId);
  const hiddenEndBoard = hiddenEnd.boards.find((b) => b.id === boardId)!;
  const hiddenEndRec = hiddenEnd.recordings.find((r) => r.id === recId)!;
  expect(hiddenEndBoard.state).toBe('acquiring');
  expect(hiddenEndBoard.session!.sid).toBe(sid);
  expect(hiddenEndBoard.framesReceived - hiddenStartBoard.framesReceived).toBeGreaterThan(50); // data keeps flowing
  expect(hiddenEndRec.frameCount - hiddenStartRec.frameCount).toBeGreaterThan(50); // recording keeps full rate
  expect(hiddenStatsEnd.hidden).toBe(true);
  expect(hiddenStatsEnd.drawnFrames - hiddenStatsStart.drawnFrames).toBeLessThanOrEqual(1); // no drawing while hidden
  expect(hiddenEndBoard.displayFrameIndex).toBe(hiddenStartBoard.displayFrameIndex); // no catch-up repaint from stale frames
  expect(hiddenEndBoard.displaySkipped).toBeGreaterThanOrEqual(hiddenStartBoard.displaySkipped);
  expect(hiddenStatsEnd.receivedFrames - hiddenStatsEnd.drawnFrames - hiddenStatsEnd.displaySkipped).toBe(hiddenStatsEnd.pending ? 1 : 0);
  expect(hiddenEndBoard.droppedFrames).toBe(0);
  expect(hiddenEnd.toasts.some((t) => /超时|lost|Timeout/i.test(t))).toBe(false);
  expect(await page.getByTestId('lost-dialog').count()).toBe(0);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-06-hidden-paused-drawing.png' });
  evidence.hidden = {
    framesDelta: hiddenEndBoard.framesReceived - hiddenStartBoard.framesReceived,
    recDelta: hiddenEndRec.frameCount - hiddenStartRec.frameCount,
    drawnDelta: hiddenStatsEnd.drawnFrames - hiddenStatsStart.drawnFrames,
    displayIndexBefore: hiddenStartBoard.displayFrameIndex, displayIndexAfter: hiddenEndBoard.displayFrameIndex,
    hidden: hiddenStatsEnd.hidden, running: hiddenStatsEnd.running, pending: hiddenStatsEnd.pending
  };

  await setSyntheticVisibility(page, false);
  await page.waitForTimeout(1000);
  state = await readV11(page);
  board = state.boards.find((b) => b.id === boardId)!;
  const resumedStats = await readDisplayStats(page, boardId);
  expect(board.state).toBe('acquiring');
  expect(board.session!.sid).toBe(sid); // still inside the heartbeat lease: no false session loss
  expect(resumedStats.hidden).toBe(false);
  expect(resumedStats.running).toBe(true);
  expect(resumedStats.drawnFrames).toBeGreaterThan(hiddenStatsEnd.drawnFrames); // drawing resumes
  expect(board.displayFrameIndex!).toBeGreaterThan(hiddenEndBoard.displayFrameIndex!);
  expect(state.recordings.find((r) => r.id === recId)!.frameCount).toBeGreaterThan(hiddenEndRec.frameCount);
  expect(await page.getByTestId('lost-dialog').count()).toBe(0);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-07-visible-resumed.png' });

  // Save the recording: full-rate frame count despite hidden pause + 30 Hz display cap.
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 后台暂停期间全量记录');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await waitV11(page, (s) => s.recordings.some((r) => r.id === recId && r.status === 'saved'), 12_000);
  const rec = state.recordings.find((r) => r.id === recId)!;
  const stored = await readStoredRecording(page, recId);
  expect(rec.frameCount).toBe(stored.frameCount);
  const dropped = Number(rec.anomalies?.droppedFrames ?? 0);
  expect(rec.frameCount + dropped).toBe(rec.lastFrameIndex! - rec.firstFrameIndex! + 1);
  expect(rec.frameCount).toBeGreaterThan(150);
  evidence.savedRecording = { frameCount: rec.frameCount, firstFrameIndex: rec.firstFrameIndex, lastFrameIndex: rec.lastFrameIndex, dropped, stored: stored.frameCount };
  await stopV11(page);

  // ---- Simulated heartbeat/link loss (simulateLinkLoss): watchdog stops safely, alerts, no auto-resume ----
  await startV11(page, 20);
  await page.getByTestId('record-start').click();
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    const r = s.recordings.find((x) => x.status === 'recording');
    return b.framesReceived >= 20 && Boolean(r && r.frameCount >= 8);
  }, 15_000);
  const lossRecId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const startsBeforeLoss = state.boards.find((b) => b.id === boardId)!.sim!.starts as number;
  const lossSid = state.boards.find((b) => b.id === boardId)!.session!.sid;
  const triggered = await page.evaluate((id: string) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    return typeof d?.simulateLinkLoss === 'function' ? Boolean(d.simulateLinkLoss(id)) : false;
  }, boardId);
  expect(triggered).toBe(true);
  state = await waitV11(page, (s) => s.boards.find((b) => b.id === boardId)!.state === 'session_lost' && s.lostDialogOpen && s.recordings.some((r) => r.id === lossRecId && r.status === 'draft'), 12_000);
  board = state.boards.find((b) => b.id === boardId)!;
  expect(board.state).toBe('session_lost');
  expect(board.lastError?.key).toBe('error.pingTimeout');
  expect(board.lastSession?.endReason).toBe('heartbeat_timeout');
  expect(board.session).toBeNull();
  await expect(page.getByTestId('lost-dialog')).toBeVisible({ timeout: 5_000 });
  const lostText = (await page.getByTestId('lost-dialog').innerText()).replace(/\s+/g, ' ');
  expect(lostText).toMatch(/失联|超时|心跳|lost|timeout/i);
  expect(state.toasts.some((t) => /超时|心跳|失联|lost|timeout/i.test(t))).toBe(true);
  const lossRec = state.recordings.find((r) => r.id === lossRecId)!;
  expect(lossRec.status).toBe('draft');
  expect(lossRec.endedAt).toBeTruthy();
  expect(lossRec.frameCount).toBeGreaterThanOrEqual(8);
  expect(lossRec.session.sid).toBe(lossSid);
  const lostFrames = board.framesReceived;
  await page.waitForTimeout(1200);
  state = await readV11(page);
  board = state.boards.find((b) => b.id === boardId)!;
  expect(board.state).toBe('session_lost'); // never auto-resumes
  expect(board.framesReceived).toBe(lostFrames);
  expect(board.sim!.starts).toBe(startsBeforeLoss);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-08-link-loss-alert.png' });
  evidence.linkLoss = { state: board.state, error: board.lastError, endReason: board.lastSession?.endReason, recording: { id: lossRecId, status: lossRec.status, frames: lossRec.frameCount }, lostText, startsBeforeLoss, framesAtLoss: lostFrames };

  // Close dialog; reconnect explicitly through the sidebar control (the lost dialog also renders one, so scope by sidebar).
  // A simulator whose board still holds the old session after a transport-only link loss is expected to refuse the
  // reconnect as busy/conflict rather than return idle; both idle and rejected are safe as long as no session exists and
  // no acquisition auto-starts. (Serial reconnect of the old 1.0.x path is covered by 14-serial-single-control.)
  await page.getByTestId('lost-close').click({ timeout: 8_000 });
  await expect(page.getByTestId('lost-dialog')).toHaveCount(0, { timeout: 8_000 });
  await expect(page.locator('[data-testid="stop-board"]')).toHaveCount(0);
  const sideReconnect = page.locator('.sidebar').getByTestId('lost-reconnect');
  await expect(sideReconnect).toBeVisible({ timeout: 8_000 });
  await sideReconnect.click({ timeout: 8_000 });
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.state === 'idle' || b.state === 'rejected';
  }, 15_000);
  board = state.boards.find((b) => b.id === boardId)!;
  expect(['idle', 'rejected']).toContain(board.state);
  expect(board.session).toBeNull();
  expect(board.sim!.starts).toBe(startsBeforeLoss); // reconnect never auto-starts acquisition
  expect(board.framesReceived).toBe(0);
  await page.waitForTimeout(1000);
  state = await readV11(page);
  board = state.boards.find((b) => b.id === boardId)!;
  expect(['idle', 'rejected']).toContain(board.state);
  expect(board.session).toBeNull();
  expect(board.sim!.starts).toBe(startsBeforeLoss);
  expect(await page.getByTestId('lost-dialog').count()).toBe(0);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-09-reconnect-settled-no-autostart.png' });
  evidence.reconnect = { state: board.state, admissionStatus: board.admissionStatus, lastError: board.lastError, starts: board.sim!.starts, frames: board.framesReceived, note: board.state === 'rejected' ? 'simulator board still holds the old session after transport-only link loss; reconnect safely stays busy/read-only with no auto START' : 'reconnect returned idle with no auto START' };
  await context.close();

  // ---- Real second tab (best effort): report whether headless Chromium actually marks the first tab hidden ----
  const realCtx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const realPage = await realCtx.newPage();
  await openV11(realPage);
  const realBoard = await addV11Board(realPage, 'h743');
  await startV11(realPage, 20);
  await waitV11(realPage, (s) => s.boards[0]!.framesReceived >= 40, 12_000);
  const realBefore = await readV11(realPage);
  let realHidden = false;
  let realHiddenDelta = 0;
  let realRecvDelta = 0;
  try {
    const tab2 = await realCtx.newPage();
    await tab2.goto('about:blank');
    await tab2.bringToFront();
    await realPage.waitForTimeout(500);
    realHidden = (await realPage.evaluate(() => document.visibilityState)) === 'hidden';
    if (realHidden) {
      const a = await readDisplayStats(realPage, realBoard.id);
      const b0 = (await readV11(realPage)).boards[0]!;
      await realPage.waitForTimeout(1200);
      const b = await readDisplayStats(realPage, realBoard.id);
      const b1 = (await readV11(realPage)).boards[0]!;
      realRecvDelta = b1.framesReceived - b0.framesReceived;
      realHiddenDelta = b.drawnFrames - a.drawnFrames;
      expect(b.hidden).toBe(true);
      expect(realHiddenDelta).toBeLessThanOrEqual(2);
    }
    await realPage.bringToFront();
    await tab2.close();
  } catch (err) {
    evidence.realTabError = String(err);
  }
  evidence.realTab = { realHidden, realHiddenDelta, realRecvDelta, note: realHidden ? 'headless Chromium reported hidden on background tab' : 'headless Chromium did not toggle visibilityState; synthetic visibilitychange + unit tests cover background pause' };
  await realCtx.close();

  // ---- Serial unplug safety (fake serial transport): session_lost, alert, no STOP/auto-restart ----
  const sctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const spage = await sctx.newPage();
  spage.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  spage.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openV11(spage, { serialMode: 'v11h743' });
  await spage.getByTestId('connect-device').click();
  await expect(spage.getByTestId('serial-dialog')).toBeVisible();
  await spage.getByTestId('serial-connect').click();
  await expect(spage.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await expect(spage.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await waitV11(spage, (s) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 20_000);
  await dismissPrompts(spage, 'cancel', 2_500);
  await spage.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(spage.getByTestId('binding-summary')).toBeVisible({ timeout: 8_000 });
  await startV11(spage, 20);
  await spage.getByTestId('record-start').click();
  let sstate = await waitV11(spage, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return s.boards[0]!.framesReceived >= 20 && Boolean(r && r.frameCount >= 8);
  }, 15_000);
  const unplugRecId = String(sstate.recordings.find((r) => r.status === 'recording')!.id);
  const unplugged = await unplugSerial(spage, 1, 'v11h743');
  expect(unplugged).toBeGreaterThanOrEqual(1);
  sstate = await waitV11(spage, (s) => s.boards[0]!.state === 'session_lost' && s.lostDialogOpen && s.recordings.some((r) => r.id === unplugRecId && r.status === 'draft'), 15_000);
  expect(sstate.boards[0]!.state).toBe('session_lost');
  await expect(spage.getByTestId('lost-dialog')).toBeVisible();
  const trafficAfterUnplug = sstate.serialTraffic.slice();
  expect(trafficAfterUnplug.some((e) => e.kind === 'STOP')).toBe(false); // unplug never fabricates a STOP
  const unplugRec = sstate.recordings.find((r) => r.id === unplugRecId)!;
  expect(unplugRec.status).toBe('draft');
  const unplugFrames = sstate.boards[0]!.framesReceived;
  await spage.waitForTimeout(1300);
  const slater = await readV11(spage);
  expect(slater.boards[0]!.state).toBe('session_lost');
  expect(slater.boards[0]!.framesReceived).toBe(unplugFrames);
  await expect(spage.getByTestId('lost-dialog')).toBeVisible();
  const unplugLostText = (await spage.getByTestId('lost-dialog').innerText()).replace(/\s+/g, ' ');
  expect(unplugLostText).toMatch(/失联|断开|读取|lost|read|timeout/i);
  await spage.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-10-serial-unplug-lost.png' });
  evidence.unplug = { state: slater.boards[0]!.state, frames: slater.boards[0]!.framesReceived, recording: { id: unplugRecId, status: unplugRec.status, frames: unplugRec.frameCount }, kinds: Array.from(new Set(trafficAfterUnplug.map((e) => e.kind))), lostText: unplugLostText };
  await sctx.close();

  expect(errors).toEqual([]);
  writeV11Evidence('r8-30-background-loss-summary.json', { ...evidence, errors });
});

test('high-DPI (DPR 2): crisp canvas, theme switch, page switching and EN/ZH while acquiring; numbers and session stay stable', async ({ browser }) => {
  test.setTimeout(220_000);
  const errors: string[] = [];
  const evidence: Record<string, unknown> = {};
  const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, deviceScaleFactor: 2, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await context.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openV11(page);
  const h743 = await addV11Board(page, 'h743');
  const boardId = h743.id;
  await setDisplayRefresh(page, 30);
  await startV11(page, 25);
  let state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.state === 'acquiring' && b.framesReceived >= 60 && b.displayFrameCount === 144;
  }, 20_000);
  let board = state.boards.find((b) => b.id === boardId)!;
  const sid = board.session!.sid;
  expect(await page.evaluate(() => window.devicePixelRatio)).toBe(2);
  const canvas = await page.getByTestId('heatmap-canvas').evaluate((el) => {
    const c = el as HTMLCanvasElement;
    const r = c.getBoundingClientRect();
    return { w: c.width, h: c.height, cw: r.width, ch: r.height };
  });
  expect(canvas.cw).toBeGreaterThan(50);
  expect(canvas.ch).toBeGreaterThan(50);
  expect(canvas.w / canvas.cw).toBeGreaterThan(1.8);
  expect(canvas.w / canvas.cw).toBeLessThan(2.2);
  expect(canvas.h / canvas.ch).toBeGreaterThan(1.8);
  expect(canvas.h / canvas.ch).toBeLessThan(2.2);
  const overflowHeatmap = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  expect(overflowHeatmap.sw).toBeLessThanOrEqual(overflowHeatmap.iw + 1);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-11-highdpi-zh-heatmap.png' });
  evidence.highDpi = { dpr: 2, canvas, overflow: overflowHeatmap };

  // Theme switch while acquiring: graphite via picker; acquisition continues with the same session.
  const framesBeforeTheme = board.framesReceived;
  await openSettings(page);
  await page.getByTestId('settings-open-theme').click();
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible();
  await page.click('#theme-graphite');
  await page.getByTestId('theme-apply').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0, { timeout: 8_000 });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'graphite');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'graphite');
  await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.state === 'acquiring' && b.framesReceived >= framesBeforeTheme + 20;
  }, 10_000);
  state = await readV11(page);
  expect(state.boards.find((b) => b.id === boardId)!.session!.sid).toBe(sid);
  await expect(page.getByTestId('lost-dialog')).toHaveCount(0);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-12-highdpi-graphite-acquiring.png' });

  // Page switching with live acquisition: records / boards / export / back to heatmap; session and counters keep running.
  const beforePages = state.boards.find((b) => b.id === boardId)!.framesReceived;
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible({ timeout: 8_000 });
  await page.waitForTimeout(500);
  await page.getByTestId('activity-boards').click();
  await expect(page.getByTestId('boards-page')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('current-board-identity').first()).toHaveAttribute('data-target', '2');
  await page.waitForTimeout(400);
  await page.getByTestId('activity-export').click();
  await expect(page.getByTestId('csv-page')).toBeVisible({ timeout: 8_000 });
  await page.waitForTimeout(400);
  await page.getByTestId('activity-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 8_000 });
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.state === 'acquiring' && b.framesReceived >= beforePages + 60;
  }, 12_000);
  board = state.boards.find((b) => b.id === boardId)!;
  expect(board.session!.sid).toBe(sid);
  expect(await page.getByTestId('lost-dialog').count()).toBe(0);
  expect(board.droppedFrames).toBe(0);
  const pagesState = await readDisplayStats(page, boardId);
  expect(pagesState.receivedFrames - pagesState.drawnFrames - pagesState.displaySkipped).toBe(pagesState.pending ? 1 : 0);
  expect(pagesState.duplicateFrames).toBe(0);
  evidence.pageSwitch = { framesBefore: beforePages, framesAfter: board.framesReceived, sid, dropped: board.droppedFrames };

  // Language switch to English while acquiring: all new V1.1 surfaces translate; numbers/session stay identical.
  const framesBeforeLang = board.framesReceived;
  await openSettings(page);
  await page.getByTestId('settings-language').selectOption('en');
  await closeSettings(page);
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  const strategyLabelsEn = await page.getByTestId('strategy-select').locator('option').evaluateAll((els) => els.map((e) => (e.textContent ?? '').replace(/\s+/g, ' ').trim()));
  expect(strategyLabelsEn.find((l) => l.includes('Precision first'))).toBeTruthy();
  expect(strategyLabelsEn.join(' | ')).not.toContain('精度优先');
  const hintEn = (await page.getByTestId('profile-hint').innerText()).replace(/\s+/g, ' ');
  expect(hintEn).toContain('N=5');
  expect(hintEn).toContain('100 Hz report');
  expect(hintEn).toContain('acquisition span');
  expect(hintEn).not.toContain('回报');
  await expect(page.locator('.v11-info-section')).toContainText('Firmware and identity (read-only)');
  await expect(page.locator('.v11-info-section')).toContainText('Profile and acquisition diagnostics');
  await expect(page.getByTestId('firmware-target')).toHaveAttribute('data-target', '2');
  await expect(page.getByTestId('firmware-recommendation')).toContainText('Board identity is consistent');
  await expect(page.getByTestId('firmware-recommendation')).toContainText('firmware packages are not verified here');
  await expect(page.getByTestId('firmware-recommendation')).not.toContainText('Target matches');
  await expect(page.getByTestId('diag-identity')).toContainText('Consistent');
  await expect(page.getByTestId('diag-identity')).toContainText('Consistent');
  await expect(page.getByTestId('status-flow')).toContainText('FPS');
  await expect(page.getByTestId('status-flow')).toContainText('Display skipped');
  await expect(page.getByTestId('status-flow')).toContainText('Data dropped');
  await waitV11(page, (s) => s.boards.find((x) => x.id === boardId)!.framesReceived >= framesBeforeLang + 20, 10_000);
  state = await readV11(page);
  board = state.boards.find((b) => b.id === boardId)!;
  expect(board.session).toMatchObject({ sid, profileId: 4, actualMhz: 100000, strategy: 'precision' });
  expect(board.rateText).toBe('100');
  expect(board.profileId).toBe(4);
  expect(state.recordings.length).toBe(0);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-13-highdpi-graphite-en-acquiring.png' });
  evidence.bilingual = { strategyLabelsEn, hintEn, sid, profileId: board.profileId, rateText: board.rateText };

  // Switch back to Chinese; check dark theme persists and the app remains healthy.
  await openSettings(page);
  await page.getByTestId('settings-language').selectOption('zh');
  await closeSettings(page);
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN');
  await expect(page.getByTestId('strategy-select')).toContainText('精度优先');
  await expect(page.getByTestId('status-flow')).toContainText('显示跳过');
  expect((await readV11(page)).boards.find((b) => b.id === boardId)!.session!.sid).toBe(sid);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-30-14-highdpi-zh-back.png' });
  await stopV11(page);
  await context.close();

  expect(errors).toEqual([]);
  writeV11Evidence('r8-30-highdpi-theme-bilingual-summary.json', { ...evidence, errors });
});