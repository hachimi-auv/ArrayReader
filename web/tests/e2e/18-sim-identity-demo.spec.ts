// Round-3 simulator identity & demo isolation: no UID/key collision after removing a same-model instance,
// no inherited fixed binding, 32x32 parity, reload restore, and ephemeral dual-board demo identities.
import { test, expect } from '@playwright/test';
import { createHash } from 'node:crypto';
import path from 'node:path';
import {
  FIXTURES, SENSOR_S04, SENSOR_S06, SIM_UID_L1A, SIM_UID_L1B, SIM_UID_SIM32, addL1, importSensorFixture, openApp, readDebug, readStoredSensorRaw,
  screenshot, skipTutorial, waitFor, writeEvidence
} from './helpers';

const A09_JSON = path.join(FIXTURES, 'sensor/round2/A09.json');
const A09_ID = '5b29b3a7-3def-4483-a570-b38943bda8eb';
function uidHex(text: string): string { return createHash('sha256').update(text).digest('hex').slice(0, 24).toUpperCase(); }
function uidOfKey(identityKey: string): string { return identityKey.split(':')[2] ?? ''; }

async function dismissPrompt(page: any): Promise<void> {
  for (const id of ['onboarding-cancel', 'reconnect-cancel']) {
    const l = page.getByTestId(id);
    if (await l.isVisible().catch(() => false)) {
      await l.click();
      await expect(l).toHaveCount(0, { timeout: 5_000 });
      return;
    }
  }
}
async function addSim(page: any, kind: 'l1' | 'sim32'): Promise<void> {
  const before = (await readDebug(page)).boards.length;
  await page.getByTestId('add-sim').click();
  await page.getByTestId(kind === 'l1' ? 'add-sim-l1' : 'add-sim-32').click();
  await waitFor(page, (s) => s.boards.length === before + 1 && s.boards.every((b) => b.state === 'idle'), 15_000);
  await page.waitForTimeout(150);
  await dismissPrompt(page);
  await page.waitForTimeout(120);
}
async function removeBoard(page: any, id: string, expectedCount: number): Promise<void> {
  await page.getByTestId('board-card-' + id).click();
  await page.getByTestId('remove-board').click();
  await expect(page.getByTestId('remove-sim-dialog')).toBeVisible();
  await page.getByTestId('remove-sim-confirm').click();
  await waitFor(page, (s) => s.boards.length === expectedCount, 10_000);
}

test('L1 A+B (B fixed S04): remove A, add C gets a distinct UID/key and no inherited binding; sample switch and two-board reload keep B fixed', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  let state = await readDebug(page);
  const A = state.boards[0]!;
  expect(uidOfKey(A.identityKey)).toBe(SIM_UID_L1A);
  await addSim(page, 'l1');
  state = await readDebug(page);
  const B = state.boards.find((b) => b.id !== A.id)!;
  expect(uidOfKey(B.identityKey)).toBe(SIM_UID_L1B);
  // B fixed S04, A left unbound.
  await page.getByTestId('board-card-' + B.id).click();
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 9×9 子集');
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  state = await readDebug(page);
  expect(state.boards.find((b) => b.id === B.id)!.fixedInstall).toBe(true);
  expect(state.boards.find((b) => b.id === B.id)!.bindingSensor).toBe(SENSOR_S04);
  expect(state.fixedBindings.length).toBe(1);
  expect(state.fixedBindings[0]!.key).toBe(B.identityKey);
  await screenshot(page, 'r3-sim-ab-b-fixed');
  // Remove A; B stays fixed; add C: new UID/key must differ from active B and not inherit its binding.
  await removeBoard(page, A.id, 1);
  state = await readDebug(page);
  expect(state.boards[0]!.id).toBe(B.id);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  await addSim(page, 'l1');
  state = await readDebug(page);
  const C = state.boards.find((b) => b.id !== B.id)!;
  expect(C.id).not.toBe(A.id);
  expect(C.id).not.toBe(B.id);
  expect(C.identityKey).not.toBe(B.identityKey);
  expect(uidOfKey(C.identityKey)).toBe(SIM_UID_L1A);
  expect(new Set(state.boards.map((b) => b.identityKey)).size).toBe(2);
  expect(C.fixedInstall).toBe(false);
  expect(C.bindingSensor).toBeNull();
  expect(C.rawMode).toBe(false);
  expect(C.state).toBe('idle');
  const bAfter = state.boards.find((b) => b.id === B.id)!;
  expect(bAfter.fixedInstall).toBe(true);
  expect(bAfter.bindingSensor).toBe(SENSOR_S04);
  expect(bAfter.bindingRows).toEqual([2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3]);
  expect(state.fixedBindings.length).toBe(1);
  expect(state.fixedBindings[0]!.key).toBe(B.identityKey);
  await screenshot(page, 'r3-sim-replace-c-no-inherit');
  // Switch C to another sample (A09): B's fixed binding and rows stay untouched.
  const a09Id = await importSensorFixture(page, A09_JSON);
  await page.getByTestId('board-card-' + C.id).click();
  await page.getByTestId('sensor-select').selectOption(a09Id);
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  state = await readDebug(page);
  const cAfter = state.boards.find((b) => b.id === C.id)!;
  expect(cAfter.bindingSensor).toBe(a09Id);
  expect(cAfter.fixedInstall).toBe(false);
  const bStill = state.boards.find((b) => b.id === B.id)!;
  expect(bStill.bindingSensor).toBe(SENSOR_S04);
  expect(bStill.fixedInstall).toBe(true);
  expect(state.fixedBindings.length).toBe(1);
  expect(state.fixedBindings[0]!.key).toBe(B.identityKey);
  // Reload and add two L1 boards: B's fixed identity is restored first (idle, zero START), the second gets C's identity.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await addL1(page);
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 9×9 子集', { timeout: 10_000 });
  state = await readDebug(page);
  expect(uidOfKey(state.boards[0]!.identityKey)).toBe(SIM_UID_L1B);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.boards[0]!.bindingSensor).toBe(SENSOR_S04);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  await addSim(page, 'l1');
  state = await readDebug(page);
  expect(state.boards.length).toBe(2);
  expect(new Set(state.boards.map((b) => b.identityKey)).size).toBe(2);
  expect(state.boards.map((b) => uidOfKey(b.identityKey)).sort()).toEqual([SIM_UID_L1A, SIM_UID_L1B].sort());
  expect(state.fixedBindings.length).toBe(1);
  const fixedRestored = state.boards.find((b) => b.fixedInstall)!;
  expect(fixedRestored.bindingSensor).toBe(SENSOR_S04);
  await screenshot(page, 'r3-sim-l1-reload-restored');
  expect(errors).toEqual([]);
  writeEvidence('sim-identity-l1-summary.json', { uidA: uidOfKey(A.identityKey), uidB: uidOfKey(B.identityKey), uidC: uidOfKey(C.identityKey), fixedKey: state.fixedBindings[0]!.key, errors });
});

test('32x32: two instances, remove first, add new with distinct UID; fixed S06 stays on the surviving instance and restores after reload', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await skipTutorial(page);
  await addSim(page, 'sim32');
  await addSim(page, 'sim32');
  let state = await readDebug(page);
  expect(state.boards.length).toBe(2);
  const A = state.boards[0]!;
  const B = state.boards[1]!;
  expect(uidOfKey(A.identityKey)).toBe(SIM_UID_SIM32);
  expect(uidOfKey(B.identityKey)).toBe(uidHex('SIM-32x32_interleaved-2'));
  await page.getByTestId('board-card-' + B.id).click();
  await page.getByTestId('sensor-select').selectOption(SENSOR_S06);
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 32×32 交错');
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  state = await readDebug(page);
  expect(state.boards.find((b) => b.id === B.id)!.bindingSensor).toBe(SENSOR_S06);
  expect(state.boards.find((b) => b.id === B.id)!.bindingComboId).toBe('combo-32x32-1');
  expect(state.boards.find((b) => b.id === B.id)!.fixedInstall).toBe(true);
  await removeBoard(page, A.id, 1);
  await addSim(page, 'sim32');
  state = await readDebug(page);
  const C = state.boards.find((b) => b.id !== B.id)!;
  expect(C.identityKey).not.toBe(B.identityKey);
  expect(uidOfKey(C.identityKey)).toBe(SIM_UID_SIM32);
  expect(C.fixedInstall).toBe(false);
  expect(C.bindingSensor).toBeNull();
  const bStill = state.boards.find((b) => b.id === B.id)!;
  expect(bStill.fixedInstall).toBe(true);
  expect(bStill.bindingSensor).toBe(SENSOR_S06);
  expect(uidOfKey(bStill.identityKey)).toBe(uidHex('SIM-32x32_interleaved-2'));
  expect(state.fixedBindings.length).toBe(1);
  expect(state.fixedBindings[0]!.key).toBe(B.identityKey);
  await screenshot(page, 'r3-sim-32-remove-add-distinct');
  // Reload: one 32x32 add restores the persisted fixed identity (idle, no START); another add gets a distinct identity.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await addSim(page, 'sim32');
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 32×32 交错', { timeout: 10_000 });
  state = await readDebug(page);
  expect(uidOfKey(state.boards[0]!.identityKey)).toBe(uidHex('SIM-32x32_interleaved-2'));
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.boards[0]!.bindingSensor).toBe(SENSOR_S06);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  await addSim(page, 'sim32');
  state = await readDebug(page);
  expect(state.boards.length).toBe(2);
  expect(new Set(state.boards.map((b) => b.identityKey)).size).toBe(2);
  expect(state.boards.map((b) => uidOfKey(b.identityKey)).sort()).toEqual([SIM_UID_SIM32, uidHex('SIM-32x32_interleaved-2')].sort());
  expect(state.fixedBindings.length).toBe(1);
  await screenshot(page, 'r3-sim-32-reload-restored');
  expect(errors).toEqual([]);
  writeEvidence('sim-identity-32-summary.json', { uidA: uidOfKey(A.identityKey), uidB: uidOfKey(B.identityKey), uidC: uidOfKey(C.identityKey), fixedKey: state.fixedBindings[0]!.key, errors });
});

test('dual-board demo uses ephemeral identities: normal L1 fixed S04, local sample, fixed/last stores survive demo enter/exit/refresh and restore idle', async ({ page }) => {
  test.setTimeout(300_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const a09Id = await importSensorFixture(page, A09_JSON);
  expect(a09Id).toBe(A09_ID);
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 9×9 子集');
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  let state = await readDebug(page);
  const normalKey = state.boards[0]!.identityKey;
  expect(uidOfKey(normalKey)).toBe(SIM_UID_L1A);
  expect(state.fixedBindings.length).toBe(1);
  expect(state.fixedBindings[0]!.key).toBe(normalKey);
  const fixedBefore = state.fixedStores!.fixed;
  const lastBefore = state.fixedStores!.last;
  expect(fixedBefore).toContain(SENSOR_S04);
  expect(lastBefore).toContain(SENSOR_S04);
  const sensorsBefore = JSON.stringify(state.localSensors);
  const sampleRawBefore = JSON.stringify(await readStoredSensorRaw(page, a09Id));
  await screenshot(page, 'r3-demo-before-normal-fixed');
  // Enter dual-board demo while the normal L1 remains active: 3 boards, demo identities are DEMO-* and raw.
  await page.getByTestId('add-sim').click();
  await page.getByTestId('add-sim-dual').click();
  state = await waitFor(page, (s) => s.boards.length === 3 && s.boards.filter((b) => b.state === 'acquiring').length >= 2, 15_000);
  // Find the original board by identity key; the two remaining are the demo instances.
  const normalBoard = state.boards.find((b) => b.identityKey === normalKey)!;
  const demos = state.boards.filter((b) => b !== normalBoard);
  expect(demos.length).toBe(2);
  expect(normalBoard.fixedInstall).toBe(true);
  expect(normalBoard.bindingSensor).toBe(SENSOR_S04);
  expect(normalBoard.state).toBe('idle');
  for (const d of demos) {
    expect(d.identityKey).not.toBe(normalKey);
    expect(d.rawMode).toBe(true);
    expect(d.fixedInstall).toBe(false);
    expect(d.bindingSensor).toBeNull();
    expect(d.state).toBe('acquiring');
    expect(uidOfKey(d.identityKey)).not.toBe(SIM_UID_L1A);
    expect(uidOfKey(d.identityKey)).not.toBe(SIM_UID_L1B);
    expect(uidOfKey(d.identityKey)).not.toBe(SIM_UID_SIM32);
  }
  expect(state.fixedBindings.length).toBe(1);
  expect(state.fixedBindings[0]!.key).toBe(normalKey);
  expect(state.fixedStores!.fixed).toBe(fixedBefore);
  expect(state.fixedStores!.last).toBe(lastBefore);
  expect(JSON.stringify(state.localSensors)).toBe(sensorsBefore);
  expect(JSON.stringify(await readStoredSensorRaw(page, a09Id))).toBe(sampleRawBefore);
  await screenshot(page, 'r3-demo-ephemeral-while-normal-active');
  // Remove the two demo boards; normal fixed board and all persisted data must remain unchanged.
  for (const d of demos) await removeBoard(page, d.id, state.boards.length - 1 - demos.indexOf(d));
  state = await readDebug(page);
  expect(state.boards.length).toBe(1);
  expect(state.boards[0]!.identityKey).toBe(normalKey);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.fixedStores!.fixed).toBe(fixedBefore);
  expect(state.fixedStores!.last).toBe(lastBefore);
  // Refresh (no normal board yet) and launch demo from welcome: persisted profile must remain identical.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await page.getByTestId('add-sim').click();
  await page.getByTestId('add-sim-dual').click();
  state = await waitFor(page, (s) => s.boards.length === 2 && s.boards.every((b) => b.state === 'acquiring'), 15_000);
  const fixedAfterDemo = JSON.parse((await page.evaluate(() => localStorage.getItem('arrayreader.web.v2.fixedBindings'))) ?? 'null');
  const lastAfterDemo = JSON.parse((await page.evaluate(() => localStorage.getItem('arrayreader.web.v2.lastBindings'))) ?? 'null');
  expect(Object.keys(fixedAfterDemo?.recipes ?? {})).toEqual([normalKey]);
  expect(JSON.stringify(fixedAfterDemo)).toBe(JSON.stringify(JSON.parse(fixedBefore!)));
  expect(JSON.stringify(lastAfterDemo)).toBe(JSON.stringify(JSON.parse(lastBefore!)));
  for (const d of state.boards) {
    expect(d.rawMode).toBe(true);
    expect(d.fixedInstall).toBe(false);
    expect(uidOfKey(d.identityKey)).not.toBe(SIM_UID_L1A);
  }
  await screenshot(page, 'r3-demo-after-refresh-ephemeral');
  // Refresh again and add the normal L1: fixed S04 restored idle, local sample still present.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await addL1(page);
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 9×9 子集', { timeout: 10_000 });
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.identityKey).toBe(normalKey);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.boards[0]!.bindingSensor).toBe(SENSOR_S04);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.localSensors).toContain(a09Id);
  expect(state.fixedStores!.fixed).toBe(fixedBefore);
  // Fixed restore refreshes lastConfirmed's timestamp by design; the binding content must stay identical and not point at the sample.
  const lastRestored = JSON.parse(state.fixedStores!.last ?? 'null');
  const lastExpected = JSON.parse(lastBefore ?? 'null');
  expect(Object.keys(lastRestored?.entries ?? {})).toEqual(Object.keys(lastExpected?.entries ?? {}));
  const restoredLast = lastRestored.entries[normalKey];
  const expectedLast = lastExpected.entries[normalKey];
  expect(restoredLast.binding.sensorId).toBe(SENSOR_S04);
  expect(restoredLast.binding.comboId).toBe(expectedLast.binding.comboId);
  expect(restoredLast.bindingFingerprint).toBe(expectedLast.bindingFingerprint);
  expect(restoredLast.binding.rowToSensor).toEqual(expectedLast.binding.rowToSensor);
  expect(JSON.stringify(state.fixedStores!.last)).not.toContain('"sensorId":"' + a09Id + '"');
  await screenshot(page, 'r3-demo-back-to-l1-fixed-restored');
  expect(errors).toEqual([]);
  writeEvidence('sim-demo-isolation-summary.json', { normalKey, fixedBefore, lastBefore, a09Id, demos: demos.map((d) => ({ id: d.id, identityKey: d.identityKey })), errors });
});
