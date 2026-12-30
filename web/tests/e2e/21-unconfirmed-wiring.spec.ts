// Round-4 unconfirmed wiring drafts: swipe + confirmed=false is never auto-adopted; explicit confirmation is
// persisted, cancel/refresh keep it unconfirmed, and the wiring editor supports inspection/manual correction.
import { test, expect } from '@playwright/test';
import path from 'node:path';
import {
  FIXTURES, bindingCompat, clickHeatmapCell, dismissConnectPrompt, expectToast, importSensorFixture, openApp, readDebug,
  readStoredSensorRaw, screenshot, serialConnect, skipTutorial, startAcq, stopBoard, waitFor, writeEvidence,
} from './helpers';

const R4 = path.join(FIXTURES, 'sensor/round4');
const C_TEST = 'combo-22b0b3e5a633435b91715cd0c9b485c1';
const ROWS_TEST = [3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2];
const UNCONFIRMED_ID = '5b29b3a7-3def-4483-a570-b38943bda8eb';
function compact(text: string): string { return text.replace(/\s+/g, ' ').trim(); }
function kindCount(state: any, kind: string): number { return state.serialTraffic.filter((e: any) => e.kind === kind).length; }
async function openSerial(page: any): Promise<void> {
  await openApp(page, { serialMode: 'ok' });
  await skipTutorial(page);
  await serialConnect(page);
  await dismissConnectPrompt(page, 'cancel');
  await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 15_000);
}
async function openLibrary(page: any): Promise<void> {
  await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible();
}
async function backToHeatmap(page: any): Promise<void> {
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
}
async function reconnectSerialKeep(page: any): Promise<void> {
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await skipTutorial(page);
  await serialConnect(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
}

test('Unconfirmed.json: import/view allowed, blocked as 待确认; cancel keeps unbound; refresh never turns it confirmed; no START', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, path.join(R4, 'Unconfirmed.json'));
  expect(id).toBe(UNCONFIRMED_ID);
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-tab-combos').click();
  await expect(page.getByTestId('sensor-compat-' + C_TEST)).toContainText('待确认');
  await expect(page.getByTestId('sensor-compat-' + C_TEST)).toContainText('wiring.source=swipe');
  await expect(page.getByTestId('sensor-combos')).toContainText('swipe');
  await screenshot(page, 'r4-unconfirmed-library');
  await backToHeatmap(page);
  let state = await readDebug(page);
  const startsBefore = kindCount(state, 'START');
  const rawBefore = await readStoredSensorRaw(page, id);
  expect(rawBefore.device.combos[0].wiring.source).toBe('swipe');
  expect(rawBefore.device.combos[0].wiring.confirmed).toBe(false);
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-body')).toContainText('未确认的划线草稿');
  await expect(page.getByTestId('combo-choice-body')).toContainText('confirmed=false');
  await expect(page.getByTestId('combo-choice-body')).toContainText('刷新后仍为未确认');
  await expect(page.getByTestId('combo-choice-' + C_TEST)).toContainText('待确认');
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  state = await readDebug(page);
  expect(state.comboChoice?.kind).toBe('confirm');
  expect(state.comboChoice?.choices[0]!.unconfirmedSwipe).toBe(true);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(0);
  expect(kindCount(state, 'START')).toBe(startsBefore);
  // Selecting the card shows the full mapping but still requires the explicit acknowledgement.
  await page.getByTestId('combo-choice-' + C_TEST).click();
  await expect(page.getByTestId('combo-choice-preview')).toContainText('3, -, 8, -, 6, 5, -, 1, 7, 4, 9, 2');
  await expect(page.getByTestId('combo-choice-ack-label')).toBeVisible();
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  await screenshot(page, 'r4-unconfirmed-dialog');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(0);
  expect(kindCount(state, 'START')).toBe(startsBefore);
  await expect(page.getByTestId('sidebar-compat-note')).toContainText('待确认');
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await screenshot(page, 'r4-unconfirmed-sidebar-pending');
  // Refresh: the draft must still be unconfirmed and must still require confirmation.
  // No last-confirmed record exists, so this is the first-use onboarding prompt; cancel it.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await skipTutorial(page);
  await serialConnect(page);
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('onboarding-cancel').click();
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  const rawAfter = await readStoredSensorRaw(page, id);
  expect(rawAfter.device.combos[0].wiring.source).toBe('swipe');
  expect(rawAfter.device.combos[0].wiring.confirmed).toBe(false);
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  state = await readDebug(page);
  expect(state.comboChoice?.kind).toBe('confirm');
  expect(state.boards[0]!.bindingSensor).toBeNull();
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  await screenshot(page, 'r4-unconfirmed-after-refresh');
  await page.getByTestId('combo-choice-cancel').click();
  expect(errors).toEqual([]);
  writeEvidence('unconfirmed-refresh-cancel-summary.json', { id, storedConfirmedBefore: false, storedConfirmedAfterRefresh: false, noBinding: true, noStart: true, errors });
});

test('Unconfirmed.json: explicit acknowledgement persists confirmation, applies, survives refresh and reconnect Keep', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, path.join(R4, 'Unconfirmed.json'));
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('combo-choice-' + C_TEST).click();
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  await page.getByTestId('combo-choice-ack').check();
  await expect(page.getByTestId('combo-choice-confirm')).toBeEnabled();
  await page.getByTestId('combo-choice-confirm').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_TEST);
  expect(state.boards[0]!.bindingCompatLevel).toBe('allowed');
  expect((await bindingCompat(page, state.boards[0]!.id)).level).toBe('allowed');
  const raw = await readStoredSensorRaw(page, id);
  expect(raw.storage_version).toBe(2);
  expect(raw.device.combos[0].wiring.source).toBe('swipe');
  expect(raw.device.combos[0].wiring.confirmed).toBe(true);
  expect(raw.device.combos[0].wiring.verified_utc).toBeTruthy();
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(1);
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 10, 12_000);
  await page.getByTestId('live-pause').click();
  await page.waitForTimeout(220);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  expect(compact(await page.getByTestId('heatmap-inspector').innerText())).toContain('R08 / C09');
  await screenshot(page, 'r4-unconfirmed-confirmed-r8c9');
  await stopBoard(page);
  // Refresh + reconnect Keep: confirmation persisted, so the binding is allowed and Keep is offered.
  await reconnectSerialKeep(page);
  await expect(page.getByTestId('reconnect-summary')).toContainText('验收S09逆序');
  await expect(page.getByTestId('reconnect-keep')).toBeEnabled();
  await screenshot(page, 'r4-unconfirmed-reconnect-keep');
  await page.getByTestId('reconnect-keep').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  expect(state.boards[0]!.bindingCompatLevel).toBe('allowed');
  expect(state.boards[0]!.state).toBe('idle');
  const rawAfter = await readStoredSensorRaw(page, id);
  expect(rawAfter.device.combos[0].wiring.confirmed).toBe(true);
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 12_000);
  await stopBoard(page);
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-tab-combos').click();
  await expect(page.getByTestId('sensor-compat-' + C_TEST)).toContainText('允许');
  await screenshot(page, 'r4-unconfirmed-library-confirmed');
  expect(errors).toEqual([]);
  writeEvidence('unconfirmed-confirm-persist-summary.json', { id, storedConfirmedBefore: false, storedConfirmedAfter: true, sourceKept: 'swipe', keepOffered: true, errors });
});

test('Unconfirmed.json: continue manual correction opens the editor with the draft; viewing/cancelling never auto-confirms; explicit apply with acknowledgement persists', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, path.join(R4, 'Unconfirmed.json'));
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('combo-choice-' + C_TEST).click();
  await page.getByTestId('combo-choice-edit').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await expect(page.getByTestId('wiring-page')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('row-map-1')).toHaveValue('3');
  await expect(page.getByTestId('row-map-3')).toHaveValue('8');
  await expect(page.getByTestId('col-map-1')).toHaveValue('5');
  await expect(page.getByTestId('wiring-compat-notice')).toContainText('待确认');
  await expect(page.getByTestId('wiring-compat-notice')).toContainText('wiring.source=swipe');
  await screenshot(page, 'r4-unconfirmed-wiring-draft');
  // Merely opening/viewing the draft must not persist confirmation.
  let raw = await readStoredSensorRaw(page, id);
  expect(raw.device.combos[0].wiring.confirmed).toBe(false);
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  // Cancel draft: still unconfirmed, still unbound.
  await page.getByTestId('wiring-cancel').click();
  await page.waitForTimeout(200);
  raw = await readStoredSensorRaw(page, id);
  expect(raw.device.combos[0].wiring.confirmed).toBe(false);
  // Reopen the pending draft from the wiring sample selector and attempt Apply: acknowledgement is mandatory.
  await page.getByTestId('wiring-sensor-select').selectOption(id);
  await expect(page.getByTestId('wiring-compat-notice')).toContainText('待确认');
  await expect(page.getByTestId('wiring-apply')).toBeEnabled();
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  await expect(page.getByTestId('wiring-apply-compat')).toContainText('待确认');
  await expect(page.getByTestId('wiring-apply-ack-label')).toBeVisible();
  await expect(page.getByTestId('wiring-apply-confirm')).toBeDisabled();
  await screenshot(page, 'r4-unconfirmed-wiring-ack-required');
  await page.getByTestId('wiring-apply-cancel').click();
  raw = await readStoredSensorRaw(page, id);
  expect(raw.device.combos[0].wiring.confirmed).toBe(false);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  // Tick the explicit acknowledgement and apply: confirmation is written and the binding is created.
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  await page.getByTestId('wiring-apply-ack').check();
  await expect(page.getByTestId('wiring-apply-confirm')).toBeEnabled();
  await page.getByTestId('wiring-apply-confirm').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toHaveCount(0, { timeout: 10_000 });
  state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_TEST);
  expect(state.boards[0]!.bindingCompatLevel).toBe('allowed');
  raw = await readStoredSensorRaw(page, id);
  expect(raw.device.combos[0].wiring.source).toBe('swipe');
  expect(raw.device.combos[0].wiring.confirmed).toBe(true);
  await expect(page.getByTestId('wiring-compat-notice')).toContainText('允许');
  await screenshot(page, 'r4-unconfirmed-wiring-confirmed');
  await backToHeatmap(page);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 12_000);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('unconfirmed-manual-correction-summary.json', { id, draftPrefilled: true, viewDoesNotConfirm: true, applyRequiresAck: true, confirmedAfterApply: true, errors });
});
