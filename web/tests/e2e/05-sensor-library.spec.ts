// Sensor library: desktop export import preview/digest/conflict, export download, metadata edit + new revision,
// create + "save and apply", built-in read-only guards, delete, invalid-file rejection and persistence after reload.
// 传感器库互通：导入预览/摘要/冲突、导出真实下载、编辑建档、创建并应用、内置只读、删除、坏文件拒绝、刷新后保留。
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import {
  DOWNLOAD_DIR, FIXTURES, SENSOR_S04, addL1, bindSensor, completeOnboardingPreset, downloadByClick, openApp, readDebug, saveDownload, screenshot, startAcq, writeEvidence
} from './helpers';

test('sensor library: import/export interop, editor, save-and-apply, conflict and persistence', async ({ page }) => {
  test.setTimeout(150_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  await page.getByTestId('sensor-item-44444444-4444-4444-8444-444444444444').click();
  await expect(page.getByTestId('sensor-edit')).toBeDisabled();
  await expect(page.getByTestId('sensor-delete')).toBeDisabled();
  await screenshot(page, 'sensor-01-builtin-readonly');

  // --- Import a desktop-exported sample (2×3 asymmetric, no conflict) ---
  const sample2x3 = path.join(FIXTURES, 'sensor/samples/sample_2x3_asymmetric/desktop_export.json');
  const [fc] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('library-sensor-import').click()]);
  await fc.setFiles(sample2x3);
  await expect(page.getByTestId('sensor-import-dialog')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('sensor-import-digest')).toContainText('通过');
  await expect(page.getByTestId('sensor-import-preview')).toContainText('合成样片 2×3 非对称');
  await screenshot(page, 'sensor-02-import-preview');
  await page.getByTestId('sensor-import-confirm').click();
  await expect(page.getByTestId('sensor-import-dialog')).toHaveCount(0);
  let state = await readDebug(page);
  expect(state.localSensors).toContain('55555555-5555-4555-8555-555555555555');
  await expect(page.getByTestId('sensor-item-55555555-5555-4555-8555-555555555555')).toContainText('合成样片 2×3 非对称');
  await screenshot(page, 'sensor-03-local-imported');

  // --- Export the local sample: real JSON download, parse and check identity (no path/UID leakage). ---
  const dl = await downloadByClick(page, '[data-testid="library-sensor-export"]', { timeout: 20_000 });
  const exportPath = await saveDownload(dl);
  const exported = JSON.parse(fs.readFileSync(exportPath, 'utf8')) as Record<string, any>;
  expect(exported['schema_version']).toBe(1);
  expect(exported['kind']).toBe('arrayreader.sensor.device_export');
  expect(exported['device']['device_id']).toBe('55555555-5555-4555-8555-555555555555');
  expect(exported['device']['name']).toBe('合成样片 2×3 非对称');
  expect(exported['device']['combos'].length).toBe(1);
  const exportText = fs.readFileSync(exportPath, 'utf8');
  expect(exportText).not.toContain('C:\\Users');
  expect(exportText).not.toContain('AppData');
  expect(exportText).not.toContain('23111');

  // --- Edit metadata only (no new revision) ---
  await page.getByTestId('sensor-edit').click();
  await expect(page.getByTestId('sensor-editor')).toBeVisible();
  await page.getByTestId('sensor-editor-name').fill('验收 2×3 改');
  await page.getByTestId('sensor-editor-model').fill('SYN-2X3-V2');
  await page.getByTestId('sensor-editor-notes').fill('网页端修改，仅元数据');
  await screenshot(page, 'sensor-04-editor-edit');
  await page.getByTestId('sensor-editor-save').click();
  await expect(page.getByTestId('sensor-editor')).toHaveCount(0);
  await expect(page.getByTestId('sensor-item-55555555-5555-4555-8555-555555555555')).toContainText('验收 2×3 改');
  await page.getByTestId('sensor-tab-revisions').click();
  let revButtons = page.locator('[data-testid^="sensor-rev-"]');
  expect(await revButtons.count()).toBe(1);

  // --- Edit and add a new revision with a new curve (linear, 3 points) ---
  await page.getByTestId('sensor-edit').click();
  await expect(page.getByTestId('sensor-editor')).toBeVisible();
  await page.getByTestId('sensor-editor-newrev').check();
  await page.getByTestId('sensor-editor-method').selectOption('linear');
  await page.getByTestId('sensor-editor-points').fill('2000, 1000\n10000, 500\n200000, 20');
  await page.getByTestId('sensor-editor-revid').fill('rev-web-2');
  await page.getByTestId('sensor-editor-save').click();
  await expect(page.getByTestId('sensor-editor')).toHaveCount(0);
  await expect(page.locator('[data-testid^="sensor-rev-"]')).toHaveCount(2, { timeout: 8_000 });
  await page.getByTestId('sensor-rev-rev-web-2').click();
  await expect(page.getByTestId('sensor-revisions')).toContainText('rev-web-2');
  await screenshot(page, 'sensor-05-new-revision');

  // --- Create a new 9×9 sample with a curve and "save and apply" to the acquiring board ---
  await page.getByTestId('library-sensor-new').click();
  await expect(page.getByTestId('sensor-editor')).toBeVisible();
  await page.getByTestId('sensor-editor-name').fill('验收 新建样片');
  await page.getByTestId('sensor-editor-model').fill('SYN-U9');
  await page.getByTestId('sensor-editor-shortcode').fill('S98');
  await page.getByTestId('sensor-editor-rows').fill('9');
  await page.getByTestId('sensor-editor-cols').fill('9');
  await page.getByTestId('sensor-editor-points').fill('2000, 1000\n10000, 500\n100000, 50');
  await page.getByTestId('sensor-editor-apply').check();
  await screenshot(page, 'sensor-06-editor-new');
  await page.getByTestId('sensor-editor-save').click();
  await expect(page.getByTestId('sensor-editor')).toHaveCount(0, { timeout: 10_000 });
  // The new 9×9 sample declares no combo wiring: the app must ask for a mapping source instead of inferring subset9x9.
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('onboarding-reason')).toBeVisible();
  state = await readDebug(page);
  // Cancelling/pending setup preserves the previous effective binding (S04); nothing is auto-applied for the new sample.
  expect(state.boards[0]!.bindingSensor).toBe(SENSOR_S04);
  await completeOnboardingPreset(page, 'subset9x9');
  state = await readDebug(page);
  expect(state.localSensors.length).toBe(2);
  await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  const newId = state.localSensors.find((id) => id !== '55555555-5555-4555-8555-555555555555')!;
  expect(state.boards[0]!.bindingSensor).toBe(newId);
  await page.getByTestId('sensor-item-' + newId).click();
  await expect(page.getByTestId('sensor-detail')).toContainText('验收 新建样片');
  await expect(page.getByTestId('sensor-detail')).toContainText('S98');
  // Export the newly created sample and verify its curve/digest survived the round trip.
  const [dl2] = await Promise.all([page.waitForEvent('download'), page.getByTestId('library-sensor-export').click()]);
  const newExportPath = await saveDownload(dl2);
  const newExport = JSON.parse(fs.readFileSync(newExportPath, 'utf8')) as Record<string, any>;
  expect(newExport['device']['device_id']).toBe(newId);
  expect(newExport['device']['revisions'].length).toBe(1);
  expect(newExport['device']['revisions'][0]['points'].length).toBe(3);
  expect(newExport['device']['revisions'][0]['method']).toBe('linear');
  expect(String(newExport['device']['revisions'][0]['data_digest'])).toMatch(/^sha256:[0-9a-f]{64}$/);
  // Applying while acquiring must show as pending, leaving the current session on the old sample.
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-pending')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await screenshot(page, 'sensor-07-new-sample-pending');

  // --- Conflict import: keep existing, then save as new ---
  const sample9 = path.join(FIXTURES, 'sensor/samples/sample_9x9_subset/desktop_export.json');
  await page.getByTestId('activity-sensors').click();
  const [fc2] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('library-sensor-import').click()]);
  await fc2.setFiles(sample9);
  await expect(page.getByTestId('sensor-import-conflict')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('sensor-import-conflict')).toContainText('合成样片 9×9 子集');
  await screenshot(page, 'sensor-08-import-conflict');
  const beforeCount = (await readDebug(page)).localSensors.length;
  await page.getByTestId('sensor-import-keep').click();
  await expect(page.getByTestId('sensor-import-dialog')).toHaveCount(0);
  expect((await readDebug(page)).localSensors.length).toBe(beforeCount);
  const [fc3] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('library-sensor-import').click()]);
  await fc3.setFiles(sample9);
  await expect(page.getByTestId('sensor-import-conflict')).toBeVisible({ timeout: 10_000 });
  await page.getByTestId('sensor-import-new').click();
  await expect(page.getByTestId('sensor-import-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.localSensors.length).toBe(beforeCount + 1);
  const copyId = state.localSensors[state.localSensors.length - 1]!;
  expect(copyId).not.toBe('44444444-4444-4444-8444-444444444444');
  await page.getByTestId('sensor-item-' + copyId).click();
  await expect(page.getByTestId('sensor-detail')).toContainText('导入副本');

  // --- Invalid file rejected with a readable reason; no library change ---
  const badFile = path.join(DOWNLOAD_DIR, 'invalid_sensor_for_ui.json');
  fs.writeFileSync(badFile, JSON.stringify({ schema_version: 1, kind: 'arrayreader.sensor.device_export', device: { bad: true } }));
  const countBeforeBad = (await readDebug(page)).localSensors.length;
  const [fc4] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('library-sensor-import').click()]);
  await fc4.setFiles(badFile);
  await expect(page.locator('.toast').filter({ hasText: '样片文件无效' }).first()).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('sensor-import-dialog')).toHaveCount(0);
  expect((await readDebug(page)).localSensors.length).toBe(countBeforeBad);
  fs.rmSync(badFile, { force: true });

  // --- Delete the imported copy (local only) ---
  await page.getByTestId('sensor-delete').click();
  await expect(page.getByTestId('sensor-delete-dialog')).toBeVisible();
  await page.getByTestId('sensor-delete-confirm').click();
  await expect(page.getByTestId('sensor-delete-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.localSensors).not.toContain(copyId);
  await expect(page.getByTestId('sensor-item-' + copyId)).toHaveCount(0);
  await expect(page.getByTestId('sensor-item-44444444-4444-4444-8444-444444444444')).toBeVisible();

  // --- Reload: local samples persist in IndexedDB; built-ins remain; board binding is not persisted for the simulator ---
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  state = await readDebug(page);
  expect(state.localSensors.sort()).toEqual(['55555555-5555-4555-8555-555555555555', newId].sort());
  await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensor-item-' + newId)).toBeVisible();
  await expect(page.getByTestId('sensor-item-55555555-5555-4555-8555-555555555555')).toContainText('验收 2×3 改');
  await screenshot(page, 'sensor-09-after-reload');
  expect(errors).toEqual([]);
  writeEvidence('sensor-library-summary.json', {
    imported2x3: exportPath, createdId: newId, createdExport: newExportPath,
    localAfterReload: state.localSensors, conflictCopyDeleted: copyId, errors
  });
});
