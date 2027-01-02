// Dual-board isolation, live recording across board selection, rate changes, stop-all target-change abort.
// 双板隔离：切页/主题/语言/教程/回放示例/录制/换速/停止一板/停止全部，均不得误发 STOP 或串扰另一块板。
import { test, expect } from '@playwright/test';
import {
  SENSOR_S04, addL1, bindSensor, openApp, readDebug, screenshot, selectBoard, skipTutorial, startAcq, waitFor, writeEvidence
} from './helpers';

test('dual boards: isolation, recording across selection, rate change with recording, stop-all abort', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });

  await openApp(page);
  await skipTutorial(page);
  await page.getByTestId('add-sim').click();
  await page.getByTestId('add-sim-dual').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
  let state = await waitFor(page, (s) => s.boards.length === 2 && s.boards.every((b) => b.state === 'acquiring'));
  const b0 = state.boards[0]!;
  const b1 = state.boards[1]!;
  expect(new Set([b0.sid, b1.sid]).size).toBe(2);
  expect([b0.rateText, b1.rateText].sort()).toEqual(['123.456', '8.125']);
  expect(b0.sourceKind).toBe('sim');
  expect(b1.sourceKind).toBe('sim');
  let sid0 = b0.sid!;
  const sid1 = b1.sid!;
  const frames0 = b0.framesReceived;
  const frames1 = b1.framesReceived;
  await screenshot(page, 'dual-01-two-boards');

  // Navigation across every page must not stop either board or send extra STOPs.
  for (const [pageId, testId] of [['sensors', 'sensors-page'], ['wiring', 'wiring-page'], ['records', 'records-page'], ['export', 'csv-page'], ['boards', 'boards-page'], ['tutorial', 'tutorial-page']] as const) {
    await page.getByTestId('activity-' + pageId).click();
    await expect(page.getByTestId(testId)).toBeVisible();
  }
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();

  // Read-only tutorial demo must not stop live sessions, create records, or leave the replay target after exit.
  const recCountBeforeDemo = (await readDebug(page)).recordings.length;
  await page.getByTestId('activity-tutorial').click();
  await page.getByTestId('tutorial-demo').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  state = await waitFor(page, (s) => s.replay.active && s.replay.demo && s.replay.framesLen > 0);
  expect(state.recordings.length).toBe(recCountBeforeDemo);
  expect(state.boards.every((b) => b.state === 'acquiring')).toBe(true);
  await screenshot(page, 'dual-02-tutorial-demo-while-acquiring');
  await page.getByTestId('replay-exit').click();
  await expect(page.getByTestId('replay-exit')).toHaveCount(0);
  await page.getByTestId('tab-heatmap').click();

  // Theme preview + cancel while acquiring. Round 7: only the workbench scope previews graphite; the root
  // keeps the committed lavender theme so the picker modal/backdrop stay stable. Old assertions on
  // html[data-theme] during preview were superseded by this scope-based behaviour.
  await page.getByTestId('activity-settings').click();
  await expect(page.getByTestId('settings-dialog')).toBeVisible();
  await page.getByTestId('settings-open-theme').click();
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible();
  await page.click('#theme-graphite');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'graphite', { timeout: 5_000 });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'lavender');
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible();
  await page.waitForTimeout(380);
  await screenshot(page, 'dual-03-theme-preview-graphite');
  await page.getByTestId('theme-cancel').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0, { timeout: 5_000 });
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'lavender', { timeout: 5_000 });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'lavender');
  await page.waitForTimeout(380);

  // Language switch to English and back; session ids/frames unaffected.
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-language').selectOption('en');
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('status-state')).toContainText('Acquiring', { timeout: 5_000 });
  await screenshot(page, 'dual-04-english-acquiring');
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-language').selectOption('zh');
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring');

  state = await readDebug(page);
  expect(state.boards[0]!.sid).toBe(sid0);
  expect(state.boards[1]!.sid).toBe(sid1);
  expect(state.boards[0]!.sim!.stops).toBe(0);
  expect(state.boards[1]!.sim!.stops).toBe(0);
  expect(state.boards[0]!.framesReceived).toBeGreaterThan(frames0);
  expect(state.boards[1]!.framesReceived).toBeGreaterThan(frames1);

  // Select the second board: target changes, both sessions keep running.
  await selectBoard(page, b1.id);
  await expect(page.getByTestId('target-picker')).toContainText(b1.label);
  await page.waitForTimeout(600);
  state = await readDebug(page);
  expect(state.boards[0]!.sid).toBe(sid0);
  expect(state.boards[1]!.sid).toBe(sid1);
  await page.getByTestId('tab-heatmap').click();
  await screenshot(page, 'dual-05-second-board-heatmap');

  // Bind the 9×9 sample to the first board while its raw session is active: the new mapping stays pending.
  await selectBoard(page, b0.id);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await expect(page.getByTestId('binding-pending')).toBeVisible();

  // Recording on a mismatched active session must be blocked explicitly (no draft/manifest created).
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('toast-host')).toContainText('不能开始录制', { timeout: 6_000 });
  let blockedState = await readDebug(page);
  expect(blockedState.recordings.some((r) => r.status === 'recording')).toBe(false);
  expect(blockedState.boards[0]!.state).toBe('acquiring');
  // Stop/restart board 0 so the pending S04 mapping becomes the active session mapping; board 1 is untouched.
  await page.getByTestId('stop-board').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });
  await startAcq(page);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81', { timeout: 10_000 });
  state = await readDebug(page);
  sid0 = state.boards[0]!.sid!;
  const stopsAfterApply = state.boards[0]!.sim!.stops;
  expect(stopsAfterApply).toBe(1);
  expect(state.boards[1]!.sid).toBe(sid1);
  expect(state.boards[1]!.sim!.stops).toBe(0);
  await page.getByTestId('tab-heatmap').click();

  // Record on board 0 while selecting board 1 in between.
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 40);
  }, 12_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const recFramesBefore = Number(state.recordings.find((r) => r.id === recId)!.frameCount);
  await selectBoard(page, b1.id);
  await page.waitForTimeout(700);
  state = await readDebug(page);
  const recMid = state.recordings.find((r) => r.id === recId)!;
  expect(Number(recMid.frameCount)).toBeGreaterThan(recFramesBefore);
  expect(Number(recMid.frameCount)).toBeGreaterThan(0);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sid0);
  expect(state.boards[1]!.sid).toBe(sid1);
  expect(state.boards[0]!.sim!.stops).toBe(stopsAfterApply);
  expect(state.boards[1]!.sim!.stops).toBe(0);

  // Stop recording on board 0; choose "later" so it remains a browser-local draft; acquisition continues.
  await selectBoard(page, b0.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-later').click();
  await expect(page.getByTestId('record-stop-dialog')).toHaveCount(0);
  state = await readDebug(page);
  const draft = state.recordings.find((r) => r.id === recId)!;
  expect(draft.status).toBe('draft');
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[1]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sid0);
  expect(state.boards[1]!.sid).toBe(sid1);

  // Save the "later" draft from Records; both boards keep acquiring.
  await page.getByTestId('activity-records').click();
  await page.getByTestId('rec-tab-drafts').click();
  await expect(page.getByTestId('draft-' + recId)).toBeVisible();
  await page.getByTestId('draft-save-' + recId).click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 双板 A 板录制');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.recordings.find((r) => r.id === recId)!.status).toBe('saved');
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[1]!.state).toBe('acquiring');

  // Stop board 1 only: board 0 keeps its sid and receives no extra STOP.
  await selectBoard(page, b1.id);
  await page.getByTestId('stop-board').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });
  state = await readDebug(page);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[1]!.state).toBe('idle');
  expect(state.boards[0]!.sid).toBe(sid0);
  expect(state.boards[0]!.sim!.stops).toBe(stopsAfterApply);
  expect(state.boards[1]!.sim!.stops).toBe(1);
  await screenshot(page, 'dual-06-board1-stopped-board0-running');

  // Stop board 0 (no recording active), both idle.
  await selectBoard(page, b0.id);
  await page.getByTestId('stop-board').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });

  // ----- Rate change on board 0 while idle, then with a recording. -----
  await selectBoard(page, b0.id);
  await startAcq(page);
  state = await readDebug(page);
  const sidRateBefore = state.boards[0]!.sid!;
  const stopsBeforeRate = state.boards[0]!.sim!.stops;
  await page.getByTestId('adjust-rate').click();
  await expect(page.getByTestId('rate-dialog')).toBeVisible();
  await page.getByTestId('rate-dialog-input').fill('50.5');
  await expect(page.getByTestId('rate-invalid')).toHaveCount(0);
  await page.getByTestId('rate-confirm').click();
  await expect(page.getByTestId('rate-dialog')).toHaveCount(0, { timeout: 12_000 });
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 10_000 });
  state = await waitFor(page, (s) => s.boards[0]!.sid !== sidRateBefore);
  expect(state.boards[0]!.rateText).toBe('50.5');
  expect(state.boards[0]!.sid).not.toBe(sidRateBefore);
  expect(state.boards[0]!.sim!.stops).toBe(stopsBeforeRate + 1);
  expect(state.boards[1]!.sim!.stops).toBe(1); // untouched

  // Rate change while recording: must ask for confirmation, end the recording into a draft, then restart with new sid.
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 20);
  }, 12_000);
  state = await readDebug(page);
  const recRateId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const sidRecBefore = state.boards[0]!.sid!;
  await page.getByTestId('adjust-rate').click();
  await expect(page.getByTestId('rate-dialog')).toBeVisible();
  await expect(page.getByTestId('rate-recording-warning')).toBeVisible();
  await page.getByTestId('rate-dialog-input').fill('80');
  await page.getByTestId('rate-confirm').click();
  await expect(page.getByTestId('rate-dialog')).toHaveCount(0, { timeout: 15_000 });
  state = await waitFor(page, (s) => s.boards[0]!.sid !== sidRecBefore && s.boards[0]!.state === 'acquiring', 15_000);
  expect(state.boards[0]!.rateText).toBe('80');
  const recRate = state.recordings.find((r) => r.id === recRateId)!;
  expect(recRate.status).toBe('draft');
  expect(Number(recRate.frameCount)).toBeGreaterThan(0);
  expect(recRate.mappingSensor).toBe(SENSOR_S04);
  await screenshot(page, 'dual-07-rate-80-after-recording');

  // ----- Stop-all target-change abort + recording draft finalisation. -----
  // Start board 1 again and record on board 0.
  await selectBoard(page, b1.id);
  await startAcq(page);
  await selectBoard(page, b0.id);
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 20);
  }, 12_000);
  const stopAllRecId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const stops0BeforeAll = state.boards[0]!.sim!.stops;
  await page.getByTestId('stop-all').click();
  await expect(page.getByTestId('stop-all-dialog')).toBeVisible();
  const dialogText = await page.getByTestId('stop-all-dialog').innerText();
  expect(dialogText).toContain('2');
  expect(dialogText).toContain(b0.label);
  expect(dialogText).toContain(b1.label);
  const stopListCount = await page.locator('[data-testid="stop-all-dialog"] .target-list li').count();
  expect(stopListCount).toBe(2);
  await screenshot(page, 'dual-08-stop-all-dialog');
  // Simulate the second target being stopped through the normal UI entry while the dialog is open (e.g. another tab/action):
  // selecting it and pressing Stop changes its session/generation before confirmation, so Stop-All must abort.
  await page.evaluate((id) => {
    (document.querySelector('[data-testid="board-card-' + id + '"]') as HTMLElement | null)?.click();
  }, b1.id);
  await page.getByTestId('stop-board').evaluate((el) => (el as HTMLElement).click());
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });
  await page.getByTestId('stop-all-confirm').click();
  await expect(page.getByTestId('stop-all-notice')).toBeVisible();
  state = await readDebug(page);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sim!.stops).toBe(stops0BeforeAll);
  await screenshot(page, 'dual-09-stop-all-target-changed');
  // Re-confirm against the refreshed target list (only board 0 remains); its recording must end as a preserved draft.
  await page.getByTestId('stop-all-confirm').click();
  await expect(page.getByTestId('stop-all-dialog')).toHaveCount(0, { timeout: 15_000 });
  state = await waitFor(page, (s) => s.boards.every((b) => b.state === 'idle'), 12_000);
  const stoppedRec = state.recordings.find((r) => r.id === stopAllRecId)!;
  expect(stoppedRec.status).toBe('draft');
  expect(Number(stoppedRec.frameCount)).toBeGreaterThan(0);

  expect(errors).toEqual([]);
  writeEvidence('dual-isolation-summary.json', {
    boards: state.boards.map((b) => ({ id: b.id, label: b.label, rate: b.rateText, simStops: b.sim?.stops, sid: b.sid })),
    recordedDraftId: recId,
    stoppedByRateChangeDraftId: recRateId,
    stoppedByStopAllDraftId: stopAllRecId,
    errors
  });
});
