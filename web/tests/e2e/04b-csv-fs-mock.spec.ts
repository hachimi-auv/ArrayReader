// File System Access delivery path (structural handles injected for automation; native picker UI is untested)
// plus cancel → no silent fallback, and explicit switch to browser download. 真实文件下载监听 + 模拟可写句柄。
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import {
  DOWNLOAD_DIR, SENSOR_S04, addL1, bindSensor, downloadByClick, openApp, parseCsvFile, saveDownload, screenshot, startAcq, stopBoard, writeEvidence
} from './helpers';

test('CSV File System Access mock save, user cancel (no fallback), and explicit browser download', async ({ page }) => {
  test.setTimeout(120_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  let downloadCount = 0;
  page.on('download', () => { downloadCount++; });
  await page.addInitScript(() => {
    const state = { mode: 'ok', files: {} as Record<string, number[]>, pickerCalls: 0 };
    (window as unknown as { __FS_TEST__: typeof state }).__FS_TEST__ = state;
    const g = window as unknown as {
      showSaveFilePicker: (opts?: { suggestedName?: string }) => Promise<unknown>;
      showDirectoryPicker: () => Promise<unknown>;
    };
    g.showDirectoryPicker = async () => ({ name: 'MockDirectory' });
    g.showSaveFilePicker = async (opts?: { suggestedName?: string }) => {
      state.pickerCalls++;
      if (state.mode === 'cancel') throw new DOMException('The user aborted a request.', 'AbortError');
      const name = opts?.suggestedName || 'out.csv';
      let parts: number[][] = [];
      return {
        name,
        async createWritable() {
          return {
            async write(data: unknown) {
              let bytes: Uint8Array;
              if (data instanceof Uint8Array) bytes = data;
              else if (data instanceof ArrayBuffer) bytes = new Uint8Array(data);
              else if (typeof Blob !== 'undefined' && data instanceof Blob) bytes = new Uint8Array(await data.arrayBuffer());
              else if (typeof data === 'string') bytes = new TextEncoder().encode(data);
              else bytes = new Uint8Array(data as ArrayBuffer);
              parts.push(Array.from(bytes));
            },
            async close() {
              state.files[name] = parts.flat();
            },
            async abort() {
              parts = [];
              throw new DOMException('The user aborted a request.', 'AbortError');
            }
          };
        }
      };
    };
  });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  await page.waitForTimeout(500);

  // Open the unified CSV wizard for the current frozen frame via the File menu (same request as other entries).
  await page.getByTestId('menu-file').click();
  await page.getByTestId('cmd-file.export_current').click();
  await expect(page.getByTestId('csv-page')).toBeVisible();
  await expect(page.getByTestId('csv-rows')).toHaveText('1', { timeout: 15_000 });
  await expect(page.getByTestId('csv-dest-fs')).toHaveClass(/active/);
  await page.getByTestId('csv-filename').fill('fs_mock_9x9');
  await screenshot(page, 'csv-fs-01-wizard');

  // --- Success: writes and closes the handle; message says "saved", not "download started" ---
  await page.getByTestId('csv-export-fs').click();
  await expect(page.getByTestId('csv-result')).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId('csv-result')).toContainText('已保存');
  await expect(page.getByTestId('csv-result')).toContainText('fs_mock_9x9.csv');
  await expect(page.getByTestId('csv-result')).not.toContainText('已发起下载');
  const fsState = await page.evaluate(() => {
    const s = (window as unknown as { __FS_TEST__: { files: Record<string, number[]>; pickerCalls: number; mode: string } }).__FS_TEST__;
    return { names: Object.keys(s.files), bytes: Object.fromEntries(Object.entries(s.files).map(([k, v]) => [k, v.length])), pickerCalls: s.pickerCalls };
  });
  expect(fsState.names).toEqual(['fs_mock_9x9.csv']); // single-file FSA cannot write a sibling metadata JSON; no extra file is invented
  expect(fsState.bytes['fs_mock_9x9.csv']).toBeGreaterThan(1000);
  expect(downloadCount).toBe(0);
  // Materialise the bytes the mock handle received and parse the real CSV (BOM + 86 columns + 1 frame row).
  const savedBytes = Buffer.from(await page.evaluate(() => (window as unknown as { __FS_TEST__: { files: Record<string, number[]> } }).__FS_TEST__.files['fs_mock_9x9.csv'] as number[]));
  expect(savedBytes[0]).toBe(0xef);
  expect(savedBytes[1]).toBe(0xbb);
  expect(savedBytes[2]).toBe(0xbf);
  const savedPath = path.join(DOWNLOAD_DIR, 'fs_mock_saved_9x9.csv');
  fs.writeFileSync(savedPath, savedBytes);
  const table = parseCsvFile(savedPath);
  expect(table.columns.length).toBe(86);
  expect(table.rows.length).toBe(1);
  expect(table.rows[0]!.length).toBe(86);
  expect(table.columns[5]).toBe('R01C01_ohm');
  await screenshot(page, 'csv-fs-02-saved');

  // --- Cancel picker: operation cancels, nothing is written, and NO fallback browser download is triggered ---
  await page.evaluate(() => { (window as unknown as { __FS_TEST__: { mode: string } }).__FS_TEST__.mode = 'cancel'; });
  await page.getByTestId('csv-export-fs').click();
  await expect(page.getByTestId('csv-result')).toContainText('取消', { timeout: 10_000 });
  await page.waitForTimeout(600);
  expect(downloadCount).toBe(0);
  const afterCancel = await page.evaluate(() => {
    const s = (window as unknown as { __FS_TEST__: { files: Record<string, number[]>; pickerCalls: number } }).__FS_TEST__;
    return { names: Object.keys(s.files), pickerCalls: s.pickerCalls };
  });
  expect(afterCancel.names).toEqual(['fs_mock_9x9.csv']);
  expect(afterCancel.pickerCalls).toBe(2);
  await screenshot(page, 'csv-fs-03-cancelled');

  // --- Explicit switch to browser download and real download event ---
  await page.evaluate(() => { (window as unknown as { __FS_TEST__: { mode: string } }).__FS_TEST__.mode = 'ok'; });
  await page.getByTestId('csv-dest-download').click();
  await page.getByTestId('csv-filename').fill('browser_fallback_9x9');
  const dl = await downloadByClick(page, '[data-testid="csv-export-download"]', { timeout: 20_000 });
  const dlPath = await saveDownload(dl, 'browser_fallback_9x9.csv');
  const dlTable = parseCsvFile(dlPath);
  expect(dlTable.columns.length).toBe(86);
  expect(dlTable.rows.length).toBe(1);
  expect(dlTable.rows[0]![0]).toBe(table.rows[0]![0]);
  await expect(page.getByTestId('csv-result')).toContainText('已发起下载');
  const afterDownload = await page.evaluate(() => {
    const s = (window as unknown as { __FS_TEST__: { files: Record<string, number[]>; pickerCalls: number } }).__FS_TEST__;
    return { names: Object.keys(s.files), pickerCalls: s.pickerCalls };
  });
  expect(afterDownload.pickerCalls).toBe(2); // download mode never calls showSaveFilePicker
  expect(downloadCount).toBe(1);
  await screenshot(page, 'csv-fs-04-browser-download');
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('csv-fs-mock-summary.json', {
    mockHandleSavedFile: savedPath, bytes: fs.statSync(savedPath).size, columns: table.columns.length, rows: table.rows.length,
    cancelDidNotFallback: downloadCount === 1, browserDownload: dlPath, pickerCalls: afterDownload.pickerCalls,
    note: 'Native showSaveFilePicker / showDirectoryPicker UI is not exercised; structural handles were injected. Single-file FSA writes only the CSV; metadata is returned in the UI result text.'
  });
});
