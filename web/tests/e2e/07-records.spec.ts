// Records: archive ZIP export → re-import, desktop four-file recording import → replay/CSV, draft survives reload,
// discard/delete confirmations. 记录与回放：归档 ZIP 往返、桌面四文件导入、刷新后草稿、放弃/删除确认。
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { strFromU8, unzipSync } from 'fflate';
import {
  DOWNLOAD_DIR, FIXTURES, SENSOR_S04, addL1, bindSensor, downloadByClick, openApp, parseCsvFile, readDebug, saveDownload, screenshot, selectBoard, startAcq, stopBoard, waitFor, writeEvidence
} from './helpers';

test('records: archive roundtrip, desktop recording import, drafts after reload, discard/delete', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  await page.waitForTimeout(500);

  // --- Record and save ---
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  let state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 90);
  }, 15_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 归档来源记录');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await readDebug(page);
  const original = state.recordings.find((r) => r.id === recId)!;
  const frames = Number(original.frameCount);
  expect(frames).toBeGreaterThanOrEqual(90);
  expect(original.defaultColumns).toBe(86);

  // --- Export recording archive ZIP (real download), inspect entries with fflate ---
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  const archiveDl = await downloadByClick(page, '[data-testid="record-archive-' + recId + '"]', { timeout: 25_000 });
  const archivePath = await saveDownload(archiveDl);
  const zipEntries = unzipSync(new Uint8Array(fs.readFileSync(archivePath)));
  const names = Object.keys(zipEntries).sort();
  expect(names).toEqual(expect.arrayContaining(['manifest.json', 'frames.bin', 'index.jsonl']));
  const manifest = JSON.parse(strFromU8(zipEntries['manifest.json']!)) as Record<string, any>;
  expect(manifest['schema']).toBe('arrayreader.recording/1');
  expect(zipEntries['frames.bin']!.length).toBeGreaterThan(0);
  const indexLines = strFromU8(zipEntries['index.jsonl']!).split('\n').filter((l) => l.trim());
  expect(indexLines.length).toBe(frames);
  const zipFramesLen = zipEntries['frames.bin']!.length;
  await screenshot(page, 'records-01-saved-with-archive');

  // --- Import the archive ZIP back: becomes a new saved record, not auto-opened; replay uses its own snapshot ---
  await page.getByTestId('rec-tab-import').click();
  const [fcZip] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('import-zip').click()]);
  await fcZip.setFiles(archivePath);
  state = await waitFor(page, (s) => s.recordings.length === 2, 15_000);
  expect(state.replay.active).toBe(false);
  const importedZip = state.recordings.find((r) => r.id !== recId)!;
  expect(importedZip.status).toBe('saved');
  expect(Number(importedZip.frameCount)).toBe(frames);
  expect(importedZip.defaultColumns).toBe(86);
  expect(importedZip.mappingSensor).toBe(SENSOR_S04);
  await page.getByTestId('rec-tab-saved').click();
  await expect(page.getByTestId('record-' + importedZip.id)).toBeVisible();
  await page.getByTestId('record-open-' + importedZip.id).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  state = await waitFor(page, (s) => s.replay.active);
  expect(state.replay.metaId).toBe(importedZip.id);
  expect(state.replay.frameCount).toBe(frames);
  expect(state.replay.mappingSensor).toBe(SENSOR_S04);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await screenshot(page, 'records-02-replay-imported-archive');
  await page.getByTestId('replay-exit').click();
  await expect(page.getByTestId('replay-exit')).toHaveCount(0);

  // --- Desktop arrayreader.recording/1 four-file import (manifest/frames.bin/index.jsonl/temps.jsonl) ---
  await page.getByTestId('activity-records').click();
  await page.getByTestId('rec-tab-import').click();
  const desktopDir = path.join(FIXTURES, 'recording/main');
  const [fcFiles] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('import-files').click()]);
  await fcFiles.setFiles(['manifest.json', 'frames.bin', 'index.jsonl', 'temps.jsonl'].map((f) => path.join(desktopDir, f)));
  state = await waitFor(page, (s) => s.recordings.length === 3, 20_000);
  expect(state.replay.active).toBe(false);
  const desktopRec = state.recordings.find((r) => r.id !== recId && r.id !== importedZip.id)!;
  expect(desktopRec.status).toBe('saved');
  expect(Number(desktopRec.frameCount)).toBeGreaterThan(0);
  expect(Number(desktopRec.frameCount)).toBeGreaterThan(5);
  expect(desktopRec.defaultColumns).toBe(86);
  expect(desktopRec.mappingSensor).toBeTruthy();
  await page.getByTestId('rec-tab-saved').click();
  await expect(page.getByTestId('record-' + desktopRec.id)).toBeVisible();
  await screenshot(page, 'records-03-desktop-imported');

  // Open the desktop recording in replay and export CSV through the same wizard (real download).
  await page.getByTestId('record-open-' + desktopRec.id).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  state = await waitFor(page, (s) => s.replay.active && s.replay.metaId === desktopRec.id);
  // The desktop fixture's first frame deliberately includes special R16 codes (not all points are valid ohm readings).
  await expect(page.getByTestId('heatmap-valid')).toContainText('78/81');
  await expect(page.getByTestId('heatmap-valid')).not.toContainText('81/81');
  await screenshot(page, 'records-04-replay-desktop-recording');
  await page.getByTestId('activity-records').click();
  await page.getByTestId('record-export-' + desktopRec.id).click();
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 15_000 });
  const rowsText = await page.getByTestId('csv-rows').innerText();
  expect(Number(rowsText)).toBe(Number(desktopRec.frameCount));
  const dlCsv = await downloadByClick(page, '[data-testid="csv-export-download"]', { timeout: 25_000 });
  const desktopCsvPath = await saveDownload(dlCsv, 'desktop_imported_export_86.csv');
  const desktopCsv = parseCsvFile(desktopCsvPath);
  expect(desktopCsv.columns.length).toBe(86);
  expect(desktopCsv.rows.length).toBe(Number(desktopRec.frameCount));
  expect(desktopCsv.columns[0]).toBe('frame_index');
  expect(desktopCsv.columns[85]).toBe('R09C09_ohm');
  expect(desktopCsv.rows[0]!.length).toBe(86);
  for (const row of desktopCsv.rows) expect(row.length).toBe(86);
  await screenshot(page, 'records-05-desktop-csv-result');

  // --- Draft: record → stop → "later", stop the board, reload. Draft must survive; discard with confirmation. ---
  await selectBoard(page, state.boards[0]!.id);
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 35);
  }, 12_000);
  const draftId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-later').click();
  await stopBoard(page);
  state = await readDebug(page);
  expect(state.recordings.find((r) => r.id === draftId)!.status).toBe('draft');
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  state = await readDebug(page);
  expect(state.recordings.map((r) => r.id)).toContain(draftId);
  const persistedDraft = state.recordings.find((r) => r.id === draftId)!;
  expect(persistedDraft.status).toBe('draft');
  expect(Number(persistedDraft.frameCount)).toBeGreaterThanOrEqual(35);
  await page.getByTestId('activity-records').click();
  await page.getByTestId('rec-tab-drafts').click();
  await expect(page.getByTestId('draft-' + draftId)).toBeVisible();
  await screenshot(page, 'records-06-draft-after-reload');
  await page.getByTestId('draft-discard-' + draftId).click();
  await expect(page.getByTestId('discard-dialog')).toBeVisible();
  await page.getByTestId('discard-cancel').click();
  await expect(page.getByTestId('draft-' + draftId)).toBeVisible();
  await page.getByTestId('draft-discard-' + draftId).click();
  await page.getByTestId('discard-confirm').click();
  await expect(page.getByTestId('discard-dialog')).toHaveCount(0);
  // The confirm dialog closes immediately while IndexedDB deletion is still async; wait for the list update.
  state = await waitFor(page, (s) => !s.recordings.some((r) => r.id === draftId), 10_000);
  expect(state.recordings.map((r) => r.id)).not.toContain(draftId);
  await expect(page.getByTestId('draft-' + draftId)).toHaveCount(0);

  // --- Delete the desktop-imported saved record with confirmation ---
  await page.getByTestId('rec-tab-saved').click();
  await page.getByTestId('record-delete-' + desktopRec.id).click();
  await expect(page.getByTestId('discard-dialog')).toBeVisible();
  await page.getByTestId('discard-confirm').click();
  await expect(page.getByTestId('discard-dialog')).toHaveCount(0);
  state = await waitFor(page, (s) => !s.recordings.some((r) => r.id === desktopRec.id), 10_000);
  expect(state.recordings.map((r) => r.id)).not.toContain(desktopRec.id);
  await expect(page.getByTestId('record-' + desktopRec.id)).toHaveCount(0);
  expect(state.recordings.map((r) => r.id)).toContain(recId);
  await screenshot(page, 'records-07-after-delete');

  expect(errors).toEqual([]);
  writeEvidence('records-summary.json', {
    originalId: recId, frames, archiveZip: archivePath, zipEntries: names, zipFramesBytes: zipFramesLen,
    importedZipId: importedZip.id, desktopImportedId: desktopRec.id, desktopFrames: desktopRec.frameCount,
    desktopCsv: desktopCsvPath, persistedDraftId: draftId, errors
  });
});
