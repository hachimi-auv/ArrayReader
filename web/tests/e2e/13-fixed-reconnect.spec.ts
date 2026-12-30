// Round-2 fixed install / reconnect: full immutable recipes, legacy review, storage failures,
// tampered recipe review, missing revision review and keep/change/raw reconnect choices.
import { test, expect } from '@playwright/test';
import path from 'node:path';
import {
  FIXTURES, addL1, bindSensor, completeOnboardingPreset, connectL1NoDismiss, createLocalSample,
  expectToast, mutateStoredSensor, openApp, readDebug, readLocal, screenshot, startAcq, stopBoard,
  waitFor, writeEvidence, writeLocal
} from './helpers';

const SENSOR_S04 = '44444444-4444-4444-8444-444444444444';
const SIM_KEY = 'sim:1:C0FB1D072A25054F743E6E57';
const FIXED_KEY = 'arrayreader.web.v2.fixedBindings';
const LAST_KEY = 'arrayreader.web.v2.lastBindings';
const LEGACY_KEY = 'arrayreader.web.v1.fixedBindings';

async function removeBoard(page: any): Promise<void> {
  await page.getByTestId('remove-board').click();
  await expect(page.getByTestId('remove-sim-dialog')).toBeVisible();
  await page.getByTestId('remove-sim-confirm').click();
  await waitFor(page, (s: any) => s.boards.length === 0);
}

async function readdL1(page: any): Promise<void> {
  await page.getByTestId('add-sim').click();
  await page.getByTestId('add-sim-l1').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await waitFor(page, (s: any) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 15_000);
}

test('reconnect choices: cancel, keep, raw and change; no auto START', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');

  // --- Remove + re-add with last-confirmed record: explicit prompt, no auto START ---
  await removeBoard(page);
  await readdL1(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('reconnect-summary')).toContainText('合成样片 9×9 子集');
  await expect(page.getByTestId('reconnect-summary')).toContainText('2,9,4,7,1,-,5,6,-,8,-,3');
  await expect(page.getByTestId('reconnect-summary')).toContainText('5,2,-,7,8,3,6,-,1,9,-,4');
  await expect(page.getByTestId('reconnect-keep')).toBeEnabled();
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.framesReceived).toBe(0);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  await page.waitForTimeout(500);
  state = await readDebug(page);
  expect(state.boards[0]!.framesReceived).toBe(0);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  await screenshot(page, 'r2-reconnect-prompt');

  // Cancel keeps the last-confirmed record for a later retry, but leaves the board unconfirmed (start blocked).
  await page.getByTestId('reconnect-cancel').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.lastConfirmed.length).toBe(1);
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await expect(page.getByTestId('start-block-reason')).toContainText('尚未确认映射来源');

  // Re-add again: prompt returns; choose Keep -> binding restored, idle, no START, fixed remains off.
  await removeBoard(page);
  await readdL1(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('reconnect-keep').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBe(SENSOR_S04);
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  await page.waitForTimeout(500);
  state = await readDebug(page);
  expect(state.boards[0]!.framesReceived).toBe(0);
  await startAcq(page);
  await stopBoard(page);
  await screenshot(page, 'r2-reconnect-kept');

  // --- Reconnect -> 仅电阻 clears last-confirmed and starts raw only ---
  await removeBoard(page);
  await readdL1(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('reconnect-raw').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.rawMode).toBe(true);
  expect(state.lastConfirmed.length).toBe(0);
  await expect(page.getByTestId('raw-summary')).toContainText('12×12 板端坐标');
  await startAcq(page);
  await expect(page.getByTestId('heatmap-valid')).toContainText('144/144', { timeout: 10_000 });
  await stopBoard(page);

  // No last-confirmed / fixed remains: next connect opens first-use onboarding, not reconnect.
  await removeBoard(page);
  await readdL1(page);
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  await page.getByTestId('onboarding-cancel').click();

  // --- Change: revokes old last/fixed and sends the user to the sample library; new explicit binding works ---
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await removeBoard(page);
  await readdL1(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('reconnect-change').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible({ timeout: 8_000 });
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.lastConfirmed.length).toBe(0);
  expect(state.fixedBindings.length).toBe(0);
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 9×9 子集');
  expect((await readDebug(page)).boards[0]!.bindingSensor).toBe(SENSOR_S04);
  await screenshot(page, 'r2-reconnect-change-sensors');

  expect(errors).toEqual([]);
  writeEvidence('fixed-reconnect-choices-summary.json', { keep: 'restored S04 idle', raw: '12x12 board-only', change: 'last/fixed cleared', errors });
});

test('storage failures: fixed write rejected, toggle-off rejected, fixed recipe update failure', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page, { testInit: { fixedFailWrite: true } });
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await expectToast(page, '上次配置未能保存');
  let state = await readDebug(page);
  expect(state.fixedStoreState.writeError).toBe(true);

  // ON must fail explicitly and leave the toggle off / no recipe.
  await page.getByTestId('fixed-toggle').click();
  await expectToast(page, '固定安装保存失败');
  await expect(page.getByTestId('fixed-toggle')).not.toBeChecked();
  state = await readDebug(page);
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.fixedBindings.length).toBe(0);
  await screenshot(page, 'r2-fixed-write-rejected');

  // Storage recovers: ON succeeds.
  await page.evaluate(() => { (window as unknown as { __ARRAYREADER_TEST__: Record<string, unknown> }).__ARRAYREADER_TEST__.fixedFailWrite = false; });
  await page.getByTestId('fixed-toggle').click();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  state = await readDebug(page);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.fixedBindings.length).toBe(1);
  expect(state.lastConfirmed.length).toBe(1);

  // OFF failure must keep the old recipe/toggle on and show an explicit error.
  await page.evaluate(() => { (window as unknown as { __ARRAYREADER_TEST__: Record<string, unknown> }).__ARRAYREADER_TEST__.fixedFailWrite = true; });
  await page.getByTestId('fixed-toggle').click();
  await expectToast(page, '撤销失败');
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  state = await readDebug(page);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.fixedBindings.length).toBe(1);
  await screenshot(page, 'r2-fixed-remove-rejected');

  // Storage recovers: OFF succeeds and keeps last-confirmed for reconnect.
  await page.evaluate(() => { (window as unknown as { __ARRAYREADER_TEST__: Record<string, unknown> }).__ARRAYREADER_TEST__.fixedFailWrite = false; });
  await page.getByTestId('fixed-toggle').click();
  await expect(page.getByTestId('fixed-toggle')).not.toBeChecked();
  state = await readDebug(page);
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(1);

  // Fixed ON again, then change the mapping while storage is unwritable: the toggle must be turned off,
  // not silently left claiming a stale recipe.
  await page.getByTestId('fixed-toggle').click();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  await page.evaluate(() => { (window as unknown as { __ARRAYREADER_TEST__: Record<string, unknown> }).__ARRAYREADER_TEST__.fixedFailWrite = true; });
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  await page.getByTestId('wiring-reverse-rows').click();
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  await page.getByTestId('wiring-apply-confirm').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toHaveCount(0, { timeout: 8_000 });
  await expectToast(page, '固定安装保存失败');
  state = await readDebug(page);
  expect(state.boards[0]!.bindingRows).toEqual([3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2]);
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.fixedBindings.length).toBe(0);
  expect(state.fixedStoreState.writeError).toBe(true);
  await screenshot(page, 'r2-fixed-update-failed-off');
  await page.evaluate(() => { (window as unknown as { __ARRAYREADER_TEST__: Record<string, unknown> }).__ARRAYREADER_TEST__.fixedFailWrite = false; });

  expect(errors).toEqual([]);
  writeEvidence('fixed-storage-failures-summary.json', { writeRejected: true, removeRejectedKeptOn: true, updateFailureFixedOff: true, errors });
});

test('legacy v1 review and corrupted fixed store are never auto-applied', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);

  // Seed a Round-1 v1 fixed record (ID + geometry only, no line arrays / fingerprint).
  await writeLocal(page, LEGACY_KEY, JSON.stringify({
    [SIM_KEY]: { sensorId: SENSOR_S04, revisionId: 'rev-1', comboId: '', boardRows: 12, boardCols: 12, sensorRows: 9, sensorCols: 9 }
  }));
  await writeLocal(page, FIXED_KEY, null);
  await writeLocal(page, LAST_KEY, null);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  let dialogText = (await page.getByTestId('reconnect-dialog').innerText()).replace(/\s+/g, ' ');
  expect(dialogText).toContain('旧版固定安装记录');
  await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.rawMode).toBe(false);
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.fixedBindings.length).toBe(0);
  expect(state.fixedStoreState.legacyCount).toBe(1);
  expect(state.fixedReview[SIM_KEY]).toBe('fixed.review.legacy');
  await expect(page.getByTestId('fixed-review-note')).toBeVisible();
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await screenshot(page, 'r2-legacy-v1-review');
  // Cancel keeps the legacy record for review on the next connect; nothing is auto-applied in between.
  await page.getByTestId('reconnect-cancel').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  expect((await readDebug(page)).boards[0]!.bindingSensor).toBeNull();
  expect(await readLocal(page, LEGACY_KEY)).not.toBeNull();
  await removeBoard(page);
  await readdL1(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('reconnect-raw').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.rawMode).toBe(true);
  expect(state.fixedStoreState.legacyCount).toBe(0);
  expect(state.fixedReview[SIM_KEY]).toBeUndefined();
  expect(await readLocal(page, LEGACY_KEY)).toBeNull();
  await stopBoard(page).catch(() => undefined);

  // Corrupted v2 JSON: review with an explicit storage reason, sidebar warning, no auto-apply.
  await writeLocal(page, FIXED_KEY, '{not-valid-json');
  await writeLocal(page, LAST_KEY, null);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  dialogText = (await page.getByTestId('reconnect-dialog').innerText()).replace(/\s+/g, ' ');
  expect(dialogText).toContain('存储无法读取或已损坏');
  await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedStoreState.invalidJson).toBe(true);
  await expect(page.getByTestId('fixed-storage-warning')).toBeVisible();
  await screenshot(page, 'r2-corrupted-store-review');
  await page.getByTestId('reconnect-change').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible({ timeout: 8_000 });
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);

  expect(errors).toEqual([]);
  writeEvidence('fixed-review-legacy-storage-summary.json', { legacyReviewed: true, legacyClearedByRaw: true, corruptedStoreReviewed: true, errors });
});

test('tampered v2 recipe and missing library revision both fall back to explicit review', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  let stored = JSON.parse((await readLocal(page, FIXED_KEY))!) as any;
  const key = Object.keys(stored.recipes)[0]!;
  expect(key).toBe(SIM_KEY);

  // --- Tamper with the stored line array (fingerprint / completeness no longer match) ---
  stored.recipes[key].binding.rowToSensor = [9, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];
  await writeLocal(page, FIXED_KEY, JSON.stringify(stored));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  let dialogText = (await page.getByTestId('reconnect-dialog').innerText()).replace(/\s+/g, ' ');
  expect(dialogText).toContain('完整线序或版本指纹不一致');
  await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.fixedReview[SIM_KEY]).toBe('fixed.review.changed');
  await expect(page.getByTestId('fixed-review-note')).toBeVisible();
  await screenshot(page, 'r2-tampered-v2-review');
  await page.getByTestId('reconnect-change').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible({ timeout: 8_000 });
  state = await readDebug(page);
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(0);
  const clearedFixed = JSON.parse((await readLocal(page, FIXED_KEY)) ?? '{"recipes":{}}') as any;
  expect(Object.keys(clearedFixed.recipes ?? {}).length).toBe(0);

  // --- Missing revision in the current library: bind a local sample with rev-keep, fix it, remove the revision, reload ---
  const localId = await createLocalSample(page, {
    name: '验收 旧修订样片', rows: 9, cols: 9, short: 'S97', revisionId: 'rev-keep',
    points: '2000, 1000\n10000, 500\n100000, 50'
  });
  const boardId = state.boards[0]!.id;
  await page.getByTestId('sensor-apply-board').selectOption(boardId);
  await page.getByTestId('sensor-apply').click();
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await completeOnboardingPreset(page, 'subset9x9');
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBe(localId);
  expect(state.boards[0]!.bindingRevisionId).toBe('rev-keep');
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  const beforeMutation = await readDebug(page);
  expect(beforeMutation.fixedBindings.length).toBe(1);
  const removed = await mutateStoredSensor(page, localId, 'remove-revision', 'rev-keep');
  expect(removed).toBe(1);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  dialogText = (await page.getByTestId('reconnect-dialog').innerText()).replace(/\s+/g, ' ');
  expect(dialogText).toContain('修订已缺失');
  await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
  state = await readDebug(page);
  expect(state.localSensors).toContain(localId);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.fixedReview[SIM_KEY]).toBe('fixed.review.revisionMissing');
  await screenshot(page, 'r2-missing-revision-review');
  await page.getByTestId('reconnect-change').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible({ timeout: 8_000 });
  state = await readDebug(page);
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(0);

  expect(errors).toEqual([]);
  writeEvidence('fixed-review-tampered-revision-summary.json', { tamperedReview: true, missingRevisionReview: true, localId, errors });
});
