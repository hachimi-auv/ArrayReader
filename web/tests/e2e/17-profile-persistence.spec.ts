// Round-3 archive persistence: imported A09 fixed config across two refreshes (plain, manual reverse once, saved combo),
// single storage codec / unknown extension fields / legacy migration, exports semantically equal to the desktop input.
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import {
  FIXTURES, addL1, downloadByClick, importSensorFixture, openApp, readDebug, readStoredSensorRaw, saveDownload, screenshot, startAcq, stopBoard, waitFor, writeEvidence, writeStoredSensorRaw
} from './helpers';

const A09_ID = '5b29b3a7-3def-4483-a570-b38943bda8eb';
const A09_ROWS = [3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2];
const A09_COLS = [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4];
const REVERSED_ROWS = [2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];
const A09_JSON = path.join(FIXTURES, 'sensor/round2/A09.json');
const EXTRAS_JSON = path.join(FIXTURES, 'sensor/round3/A09_extras.json');
const originalA09 = JSON.parse(fs.readFileSync(A09_JSON, 'utf8')) as { device: any };
const originalExtras = JSON.parse(fs.readFileSync(EXTRAS_JSON, 'utf8')) as { device: any };

function readJsonFile(p: string): any { return JSON.parse(fs.readFileSync(p, 'utf8')); }
async function exportFromLibrary(page: any, sensorId: string, fileName: string): Promise<{ path: string; doc: any }> {
  if (!(await page.getByTestId('sensors-page').isVisible().catch(() => false))) await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  await page.getByTestId('sensor-item-' + sensorId).click();
  const dl = await downloadByClick(page, '[data-testid="library-sensor-export"]', { timeout: 20_000 });
  const out = await saveDownload(dl, fileName);
  const doc = readJsonFile(out);
  // Direct export is the portable envelope with inner desktop device (no paths/UIDs).
  expect(doc.kind).toBe('arrayreader.sensor.device_export');
  expect(JSON.stringify(doc)).not.toContain('C:\\\\Users');
  return { path: out, doc };
}
async function backToHeatmap(page: any): Promise<void> {
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
}
async function selectAndFixA09(page: any, id: string, expectedName: string): Promise<void> {
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await expect(page.getByTestId('binding-summary')).toContainText(expectedName);
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
}
async function reloadAndRestore(page: any, expectedName: string, expectedRows: Array<number | null>, comboId: string): Promise<any> {
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await addL1(page);
  await expect(page.getByTestId('binding-summary')).toContainText(expectedName, { timeout: 10_000 });
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  const state = await readDebug(page);
  expect(state.boards[0]!.bindingRows).toEqual(expectedRows);
  expect(state.boards[0]!.bindingCols).toEqual(A09_COLS);
  expect(state.boards[0]!.bindingComboId).toBe(comboId);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.boards[0]!.sim!.stops).toBe(0);
  return state;
}

test('A09 plain: import -> export immediately -> fixed -> two refreshes restore idle without START; exports stay semantically equal', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, A09_JSON);
  expect(id).toBe(A09_ID);
  const immediate = await exportFromLibrary(page, id, 'r3_a09_immediate_export.json');
  expect(immediate.doc.device).toEqual(originalA09.device);
  const rawV2 = await readStoredSensorRaw(page, id);
  expect(rawV2.storage_version).toBe(2);
  expect(JSON.stringify(rawV2.device)).not.toContain('"extra":{"extra"');
  await backToHeatmap(page);
  await selectAndFixA09(page, id, '验收S09逆序');
  let state = await readDebug(page);
  expect(state.fixedBindings[0]!.comboId).toBe('combo-22b0b3e5a633435b91715cd0c9b485c1');
  for (let i = 0; i < 2; i++) state = await reloadAndRestore(page, '验收S09逆序', A09_ROWS, 'combo-22b0b3e5a633435b91715cd0c9b485c1');
  const after = await exportFromLibrary(page, id, 'r3_a09_after_refresh_export.json');
  expect(after.doc.device).toEqual(originalA09.device);
  expect(JSON.stringify(after.doc.device)).not.toContain('"extra":{"extra"');
  const rawAfter = await readStoredSensorRaw(page, id);
  expect(rawAfter.storage_version).toBe(2);
  expect(rawAfter.device.revisions[0].extra).toBeUndefined();
  expect(rawAfter.device.combos[0].wiring.extra).toBeUndefined();
  await screenshot(page, 'r3-a09-plain-after-reload');
  expect(errors).toEqual([]);
  writeEvidence('profile-a09-plain-summary.json', { id, immediateExport: immediate.path, afterRefreshExport: after.path, rawStorageVersion: rawAfter.storage_version, errors });
});

test('A09 manual row reverse (not saved to combo): fixed binding restores reversed rows twice, exported device stays original', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, A09_JSON);
  await selectAndFixA09(page, id, '验收S09逆序');
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  await page.getByTestId('wiring-reverse-rows').click();
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  if (await page.getByTestId('wiring-apply-save-combo').isVisible().catch(() => false)) await page.getByTestId('wiring-apply-save-combo').uncheck();
  await page.getByTestId('wiring-apply-confirm').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toHaveCount(0, { timeout: 8_000 });
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingRows).toEqual(REVERSED_ROWS);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  // Combo content in the library stays unchanged (manual one-time mapping overrides only the binding arrays).
  let raw = await readStoredSensorRaw(page, id);
  expect(raw.storage_version).toBe(2);
  expect(raw.device.combos[0].wiring.snapshot.row_to_sensor).toEqual(A09_ROWS);
  await backToHeatmap(page);
  for (let i = 0; i < 2; i++) state = await reloadAndRestore(page, '验收S09逆序', REVERSED_ROWS, 'combo-22b0b3e5a633435b91715cd0c9b485c1');
  const exported = await exportFromLibrary(page, id, 'r3_a09_manual_reverse_export.json');
  // The library combo is unchanged; the reversed mapping lives only in the frozen binding recipes.
  expect(exported.doc.device).toEqual(originalA09.device);
  await backToHeatmap(page);
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 12_000);
  await stopBoard(page);
  await screenshot(page, 'r3-a09-manual-reverse-restored');
  expect(errors).toEqual([]);
  writeEvidence('profile-a09-manual-summary.json', { id, reversedRows: REVERSED_ROWS, exportPath: exported.path, errors });
});

test('A09 row reverse saved into combo: combo snapshot, binding and fixed recipe stay consistent across two refreshes', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, A09_JSON);
  await selectAndFixA09(page, id, '验收S09逆序');
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  await page.getByTestId('wiring-reverse-rows').click();
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  const saveCombo = page.getByTestId('wiring-apply-save-combo');
  await expect(saveCombo).toBeVisible();
  await saveCombo.check();
  await page.getByTestId('wiring-apply-confirm').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toHaveCount(0, { timeout: 8_000 });
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingRows).toEqual(REVERSED_ROWS);
  let raw = await readStoredSensorRaw(page, id);
  expect(raw.storage_version).toBe(2);
  expect(raw.device.combos[0].wiring.snapshot.row_to_sensor).toEqual(REVERSED_ROWS);
  expect(raw.device.revisions[0].points[0]).toEqual(originalA09.device.revisions[0].points[0]);
  await backToHeatmap(page);
  const beforeReload = await exportFromLibrary(page, id, 'r3_a09_saved_combo_before_reload_export.json');
  expect(beforeReload.doc.device.combos[0].wiring.snapshot.row_to_sensor).toEqual(REVERSED_ROWS);
  await backToHeatmap(page);
  for (let i = 0; i < 2; i++) state = await reloadAndRestore(page, '验收S09逆序', REVERSED_ROWS, 'combo-22b0b3e5a633435b91715cd0c9b485c1');
  const afterReload = await exportFromLibrary(page, id, 'r3_a09_saved_combo_after_reload_export.json');
  expect(afterReload.doc.device).toEqual(beforeReload.doc.device);
  expect(afterReload.doc.device.combos[0].wiring.snapshot.row_to_sensor).toEqual(REVERSED_ROWS);
  await screenshot(page, 'r3-a09-saved-combo-restored');
  expect(errors).toEqual([]);
  writeEvidence('profile-a09-saved-combo-summary.json', { id, reversedRows: REVERSED_ROWS, beforeExport: beforeReload.path, afterExport: afterReload.path, errors });
});

test('unknown extension fields survive import/export/refresh as canonical storage; legacy internal records migrate and fixed restore still works', async ({ page }) => {
  test.setTimeout(300_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, EXTRAS_JSON);
  expect(id).toBe(A09_ID);
  const immediate = await exportFromLibrary(page, id, 'r3_a09_extras_immediate_export.json');
  expect(immediate.doc.device).toEqual(originalExtras.device);
  const rawImport = await readStoredSensorRaw(page, id);
  expect(rawImport.storage_version).toBe(2);
  const extText = JSON.stringify(rawImport.device);
  expect(extText).not.toContain('"extra":{"extra"');
  expect(rawImport.device.x_device_ext).toEqual({ from: 'desktop', keep: true, nested: { a: 1, b: ['x'] } });
  expect(rawImport.device.extra).toEqual({ note: 'unknown field literally named extra must survive' });
  expect(rawImport.device.combos[0].wiring.snapshot.x_snapshot_ext).toEqual({ snapshot_unknown: [1, 2] });
  expect(rawImport.device.combos[0].path.components.cable_ohm.x_component_ext).toEqual({ value: 0.8 });
  expect(rawImport.device.combos[0].compensation.x_comp_ext).toEqual({ model: 'custom' });
  await backToHeatmap(page);
  await selectAndFixA09(page, id, '验收S09逆序');
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  for (let i = 0; i < 2; i++) await reloadAndRestore(page, '验收S09逆序', A09_ROWS, 'combo-22b0b3e5a633435b91715cd0c9b485c1');
  const afterRefresh = await exportFromLibrary(page, id, 'r3_a09_extras_after_refresh_export.json');
  expect(afterRefresh.doc.device).toEqual(originalExtras.device);
  await backToHeatmap(page);

  // Simulate a bug-era unversioned stored record: internal model with nested `extra` wrappers.
  const rawCurrent = await readStoredSensorRaw(page, id);
  const internal = await page.evaluate((sid) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: Record<string, any> }).__ARRAYREADER_DEBUG__;
    const rec = d?.localSensors?.find((x: any) => x.id === sid);
    return rec ? JSON.parse(JSON.stringify(rec.device)) : null;
  }, id);
  expect(internal).not.toBeNull();
  const legacyDevice = JSON.parse(JSON.stringify(internal));
  const wrap = (node: any) => { if (node && node.extra && typeof node.extra === 'object') node.extra = { extra: node.extra }; };
  wrap(legacyDevice);
  for (const rev of legacyDevice.revisions ?? []) wrap(rev);
  for (const combo of legacyDevice.combos ?? []) {
    wrap(combo); wrap(combo.wiring); wrap(combo.path); wrap(combo.compensation);
    for (const component of Object.values(combo.path?.components ?? {})) wrap(component);
  }
  const legacyRecord: any = { ...rawCurrent, device: legacyDevice };
  delete legacyRecord.storage_version;
  await writeStoredSensorRaw(page, legacyRecord);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await addL1(page);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序', { timeout: 10_000 });
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingRows).toEqual(A09_ROWS);
  expect(state.boards[0]!.bindingComboId).toBe('combo-22b0b3e5a633435b91715cd0c9b485c1');
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  // App rewrites migrated records in the canonical v2 external format.
  let migratedRaw: any = null;
  for (let i = 0; i < 30; i++) {
    migratedRaw = await readStoredSensorRaw(page, id);
    if (migratedRaw && migratedRaw.storage_version === 2) break;
    await page.waitForTimeout(150);
  }
  expect(migratedRaw.storage_version).toBe(2);
  expect(migratedRaw.device.x_device_ext).toEqual({ from: 'desktop', keep: true, nested: { a: 1, b: ['x'] } });
  expect(JSON.stringify(migratedRaw.device)).not.toContain('"extra":{"extra"');
  const afterMigrate = await exportFromLibrary(page, id, 'r3_a09_extras_after_legacy_migration_export.json');
  expect(afterMigrate.doc.device).toEqual(originalExtras.device);
  await screenshot(page, 'r3-a09-extras-legacy-migrated');
  expect(errors).toEqual([]);
  writeEvidence('profile-a09-extras-summary.json', { id, immediateExport: immediate.path, afterRefreshExport: afterRefresh.path, afterMigrationExport: afterMigrate.path, legacyMigrated: true, errors });
});
