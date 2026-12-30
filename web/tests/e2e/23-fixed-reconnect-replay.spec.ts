// Round-4 fixed/reconnect/replay guards: frozen combos that exclude the current board never auto-restore
// or make Keep available; reconnect hardware identity is revalidated; old replay keeps its frozen snapshot.
import { test, expect } from '@playwright/test';
import path from 'node:path';
import {
  FIXTURES, addL1, clickHeatmapCell, connectL1NoDismiss, debugFingerprint, importSensorFixture, openApp, readDebug, readLocal,
  readStoredSensorRaw, screenshot, startAcq, stopBoard, waitFor, writeEvidence, writeLocal, writeStoredSensorRaw,
} from './helpers';

const R4 = path.join(FIXTURES, 'sensor/round4');
const C_TEST = 'combo-22b0b3e5a633435b91715cd0c9b485c1';
const FIXED_KEY = 'arrayreader.web.v2.fixedBindings';
const LAST_KEY = 'arrayreader.web.v2.lastBindings';
function compact(text: string): string { return text.replace(/\s+/g, ' ').trim(); }
function fixturePath(name: string): string { return path.join(R4, name + '.json'); }
async function mutateLibraryBlocked(page: any, id: string): Promise<void> {
  const rec = await readStoredSensorRaw(page, id);
  rec.device.combos[0].compatibility = { board_models: ['other_12x12'] };
  await writeStoredSensorRaw(page, rec);
}
/** Mutate a frozen binding so its combo excludes L1, then recompute the app fingerprints stored beside it. */
async function blockFrozenBinding(page: any, binding: any): Promise<void> {
  binding.sensorDevice.combos[0].compatibility = { board_models: ['other_12x12'] };
  binding.comboFingerprint = await debugFingerprint(page, 'combo', binding.sensorDevice.combos[0]);
  binding.mappingFingerprint = await debugFingerprint(page, 'binding', binding);
}
async function expectCompatBlockedReview(page: any, key: string, waitStart = 0): Promise<any> {
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  const dialogText = compact(await page.getByTestId('reconnect-dialog').innerText());
  expect(dialogText).toContain('明确排除了当前板型');
  await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
  const state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(waitStart);
  expect(state.fixedReview[key]).toBe('fixed.review.compatBlocked');
  return { state, dialogText };
}

test('fixed recipe with frozen blocked combo is not auto-restored (review); no START; explicit raw then works', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, fixturePath('Allowed'));
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  let state = await readDebug(page);
  expect(state.fixedBindings.length).toBe(1);
  const key = state.fixedBindings[0]!.key;
  await mutateLibraryBlocked(page, id);
  const stored = JSON.parse((await readLocal(page, FIXED_KEY))!) as any;
  const recipe = stored.recipes[key];
  await blockFrozenBinding(page, recipe.binding);
  recipe.bindingFingerprint = recipe.binding.mappingFingerprint;
  await writeLocal(page, FIXED_KEY, JSON.stringify(stored));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  const first = await expectCompatBlockedReview(page, key);
  await expect(page.getByTestId('fixed-review-note')).toContainText('固定安装待复核');
  await screenshot(page, 'r4-fixed-compat-blocked-review');
  await page.getByTestId('reconnect-cancel').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  state = await readDebug(page);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  // Reload again and explicitly choose board-only resistance: clears fixed/last, never inherits the blocked wiring.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('reconnect-raw').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await waitFor(page, (s) => s.boards[0]!.rawMode === true, 8_000);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(0);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  await expect(page.getByTestId('raw-summary')).toContainText('12×12 板端坐标');
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 12_000);
  await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();
  await screenshot(page, 'r4-fixed-compat-blocked-explicit-raw');
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('fixed-compat-blocked-summary.json', { key, reviewReason: 'fixed.review.compatBlocked', autoStart: 0, rawStart: 1, errors });
});

test('last-confirmed binding with frozen blocked combo: reconnect Keep disabled (review), no auto START, zero START/STOP', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, fixturePath('Allowed'));
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  let state = await readDebug(page);
  expect(state.lastConfirmed.length).toBe(1);
  expect(state.fixedBindings.length).toBe(0);
  const key = state.lastConfirmed[0]!.key;
  await mutateLibraryBlocked(page, id);
  const stored = JSON.parse((await readLocal(page, LAST_KEY))!) as any;
  const entry = stored.entries[key];
  await blockFrozenBinding(page, entry.binding);
  entry.bindingFingerprint = entry.binding.mappingFingerprint;
  await writeLocal(page, LAST_KEY, JSON.stringify(stored));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  const { state: after, dialogText } = await expectCompatBlockedReview(page, key);
  await expect(page.getByTestId('reconnect-summary')).toHaveCount(0);
  await screenshot(page, 'r4-last-compat-blocked-review');
  await page.getByTestId('reconnect-cancel').click();
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await page.waitForTimeout(400);
  state = await readDebug(page);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.boards[0]!.sim!.stops).toBe(0);
  expect(state.lastConfirmed.length).toBe(1);
  expect(errors).toEqual([]);
  writeEvidence('last-compat-blocked-summary.json', { key, reviewReason: after.fixedReview[key], dialogText: dialogText.slice(0, 320), starts: 0, stops: 0, errors });
});

test('reconnect identity change: last-confirmed binding with changed or unrecorded hardware requires review and Keep stays disabled', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, fixturePath('Allowed'));
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  let state = await readDebug(page);
  const key = state.lastConfirmed[0]!.key;
  let stored = JSON.parse((await readLocal(page, LAST_KEY))!) as any;
  // --- changed hardware revision recorded in the last-confirmed snapshot
  stored.entries[key].hardware.hardwareVersion = 'V2-mini';
  await writeLocal(page, LAST_KEY, JSON.stringify(stored));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  let dialogText = compact(await page.getByTestId('reconnect-dialog').innerText());
  expect(dialogText).toContain('设备身份（完整 UID / 型号 / 硬件或固件版本 / 尺寸）与固定记录不一致');
  await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.fixedReview[key]).toBe('fixed.review.hardware');
  await screenshot(page, 'r4-reconnect-hardware-changed-review');
  await page.getByTestId('reconnect-cancel').click();
  // --- unrecorded hardware identity (legacy last store) is not treated as verified either
  stored = JSON.parse((await readLocal(page, LAST_KEY))!) as any;
  delete stored.entries[key].hardware;
  await writeLocal(page, LAST_KEY, JSON.stringify(stored));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  dialogText = compact(await page.getByTestId('reconnect-dialog').innerText());
  expect(dialogText).toContain('设备身份（完整 UID / 型号 / 硬件或固件版本 / 尺寸）与固定记录不一致');
  await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.fixedReview[key]).toBe('fixed.review.hardware');
  await screenshot(page, 'r4-reconnect-hardware-unrecorded-review');
  await page.getByTestId('reconnect-cancel').click();
  expect(errors).toEqual([]);
  writeEvidence('reconnect-identity-review-summary.json', { key, changedHardwareReview: 'fixed.review.hardware', unrecordedHardwareReview: 'fixed.review.hardware', starts: 0, errors });
});

test('old recording/replay keeps its frozen snapshot after the library combo becomes blocked for L1', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, fixturePath('Allowed'));
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 12, 12_000);
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  let state = await waitFor(page, (s) => { const r = s.recordings.find((x) => x.status === 'recording'); return Boolean(r && Number(r.frameCount) >= 25); }, 15_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('R4 冻结快照回放');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  await stopBoard(page);
  state = await readDebug(page);
  const saved = state.recordings.find((r) => r.id === recId)!;
  expect(saved.status).toBe('saved');
  expect(saved.mappingSensor).toBe(id);
  expect(saved.rowToSensor).toEqual([3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2]);
  // The library combo now explicitly excludes L1. The old record must still replay with its frozen snapshot.
  await mutateLibraryBlocked(page, id);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await page.getByTestId('record-open-' + recId).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 10_000 });
  state = await waitFor(page, (s) => s.replay.active && s.replay.metaId === recId && s.replay.firstFrameCodes !== null, 15_000);
  expect(await page.getByTestId('combo-choice-dialog').count()).toBe(0);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  const inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  await screenshot(page, 'r4-replay-frozen-after-compat-change');
  await page.getByTestId('replay-exit').click();
  expect(errors).toEqual([]);
  writeEvidence('replay-frozen-compat-summary.json', { recId, savedMappingRows: saved.rowToSensor, replayActive: true, frozenR8C9: true, libraryComboBlocked: true, errors });
});
