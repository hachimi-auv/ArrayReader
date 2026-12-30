// Core acceptance flow: skip tutorial → simulator → 9×9 sample/mapping → acquire → record → save → real CSV download (86 cols)
// → switch to 12×12 while acquiring (pending binding) → 149 cols → reopen old record (frozen 86-col snapshot) → export again.
// 核心验收闭环：真实下载、冻结映射与换片待生效，全部在真实 Chrome 中完成。
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import { createHash } from 'node:crypto';
import {
  SENSOR_S01, SENSOR_S04, addL1, bindSensor, bindSensorWithPreset, downloadByClick, openApp, parseCsvFile, readDebug, saveDownload,
  screenshot, skipTutorial, startAcq, stopBoard, waitFor, writeEvidence
} from './helpers';

const EXPECTED_ROWS_9X9 = [2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];
const EXPECTED_COLS_9X9 = [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4];

test('core loop: 9x9 86 cols -> 12x12 149 cols -> old record stays 86 cols, with real downloads', async ({ page }) => {
  test.setTimeout(150_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });

  await openApp(page);
  await expect(page.getByTestId('first-run-hint')).toBeVisible();
  await skipTutorial(page);
  await expect(page.getByTestId('first-run-hint')).toHaveCount(0);
  await addL1(page);

  // Select the 9×9 subset sample; its combo supplies the 12×12→9×9 asymmetric mapping.
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBe(SENSOR_S04);
  expect(state.boards[0]!.bindingRows).toEqual(EXPECTED_ROWS_9X9);
  expect(state.boards[0]!.bindingCols).toEqual(EXPECTED_COLS_9X9);

  await startAcq(page);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await page.waitForTimeout(900);
  state = await readDebug(page);
  const sid9 = state.boards[0]!.sid!;
  expect(sid9).toBeGreaterThan(0);
  expect(state.boards[0]!.latestFrameLen).toBe(144); // full raw frame kept for 12×12 board
  expect(state.boards[0]!.framesReceived).toBeGreaterThan(10);

  // Record until enough frames are actually buffered in IndexedDB-backed draft.
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 80);
  }, 15_000);
  const rec9Id = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await expect(page.getByTestId('status-recording')).toContainText('帧');
  await screenshot(page, 'core-01-recording-9x9');

  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await expect(page.getByTestId('record-stop-summary')).toContainText('帧');
  await screenshot(page, 'core-02-stop-record-dialog');
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 9×9 记录');
  await page.getByTestId('save-record-notes').fill('第01轮核心闭环：9×9 子集，123.456 Hz');
  await screenshot(page, 'core-03-save-record-dialog');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);

  state = await readDebug(page);
  const rec9 = state.recordings.find((r) => r.id === rec9Id)!;
  expect(rec9.status).toBe('saved');
  expect(rec9.defaultColumns).toBe(86);
  expect(rec9.mappingSensor).toBe(SENSOR_S04);
  expect(rec9.rowToSensor).toEqual(EXPECTED_ROWS_9X9);
  expect(rec9.colToSensor).toEqual(EXPECTED_COLS_9X9);
  const frames9 = Number(rec9.frameCount);
  expect(frames9).toBeGreaterThanOrEqual(80);
  expect(rec9.sessionSid).toBe(sid9);
  // Acquisition keeps running after recording stops, with the same session/sid.
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sid9);

  // Export CSV from the saved record and assert the real downloaded file.
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await expect(page.getByTestId('record-' + rec9Id)).toContainText('86');
  await screenshot(page, 'core-04-records-9x9');
  await page.getByTestId('record-export-' + rec9Id).click();
  await expect(page.getByTestId('csv-page')).toBeVisible();
  await expect(page.getByTestId('csv-columns')).toHaveText('86');
  await expect(page.getByTestId('csv-rows')).toHaveText(String(frames9), { timeout: 15_000 });
  await screenshot(page, 'core-05-csv-wizard-9x9');

  const dl9 = await downloadByClick(page, '[data-testid="csv-export-download"]');
  const csv9Path = await saveDownload(dl9);
  const csv9 = parseCsvFile(csv9Path);
  expect(csv9.bytes[0]).toBe(0xef);
  expect(csv9.bytes[1]).toBe(0xbb);
  expect(csv9.bytes[2]).toBe(0xbf);
  expect(csv9.crlf).toBe(true);
  expect(csv9.columns.length).toBe(86);
  expect(csv9.columns.slice(0, 5)).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc']);
  expect(csv9.columns[5]).toBe('R01C01_ohm');
  expect(csv9.columns[85]).toBe('R09C09_ohm');
  expect(csv9.rows.length).toBe(frames9);
  // frame_index is contiguous from zero; seq preserves the original board sequence (recording may start later than session start).
  const indices = csv9.rows.map((r) => Number(r[0]));
  expect(indices).toEqual(Array.from({ length: frames9 }, (_, i) => i));
  const seqs = csv9.rows.map((r) => Number(r[1]));
  for (let i = 1; i < seqs.length; i++) expect(seqs[i]!).toBeGreaterThan(seqs[i - 1]!);
  for (const row of csv9.rows) {
    expect(row.length).toBe(86);
    for (let c = 5; c < 86; c++) expect(Number.isFinite(Number(row[c]))).toBe(true);
    expect(Number.isFinite(Number(row[3]))).toBe(true);
    expect(row[4]).toMatch(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/);
  }
  expect(csv9.rows[0]![4]).not.toBe(undefined);
  await expect(page.getByTestId('csv-result')).toContainText('ArrayReader_');
  await expect(page.getByTestId('csv-result')).toContainText('已发起下载');

  // Download the companion manifest/metadata JSON from the retained link.
  const metaLink = page.locator('[data-testid^="csv-link-"]').filter({ hasText: 'metadata.json' }).first();
  await expect(metaLink).toBeVisible();
  const [metaDownload] = await Promise.all([page.waitForEvent('download', { timeout: 20_000 }), metaLink.click()]);
  const metaPath = await saveDownload(metaDownload);
  const metaDoc = JSON.parse(fs.readFileSync(metaPath, 'utf8')) as Record<string, unknown>;
  expect(metaDoc['schema']).toBe('arrayreader.csv_export/1');
  const metaText = JSON.stringify(metaDoc);
  expect(metaText).toContain('R01C09_ohm');
  const actual = metaDoc['actual'] as Record<string, unknown>;
  expect(actual['frames']).toBe(frames9);
  expect(actual['data_rows']).toBe(frames9);
  expect(actual['csv_files']).toBe(1);
  const chunks = metaDoc['chunks'] as Array<Record<string, unknown>>;
  expect(chunks.length).toBe(1);
  expect(chunks[0]!['data_rows']).toBe(frames9);
  // Manifest chunk hash must equal the real downloaded CSV bytes (UTF-8 BOM + header + rows).
  const csvSha = createHash('sha256').update(csv9.bytes).digest('hex');
  expect(chunks[0]!['sha256']).toBe(csvSha);
  expect(metaText).toContain('12x12');
  await screenshot(page, 'core-06-csv-result-9x9');

  // Acquisition is still untouched by the export (another board/target independence check).
  state = await readDebug(page);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sid9);

  // ----- Swap sample while acquiring: new binding is pending, old session mapping stays frozen. -----
  // 12×12 S01 declares no wiring combo: size alone must not imply identity wiring — choose the identity12 preset explicitly.
  await bindSensorWithPreset(page, SENSOR_S01, 'identity12', '合成样片 A（曲线）');
  await expect(page.getByTestId('binding-pending')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  await expect(page.getByTestId('heatmap-pending')).toBeVisible({ timeout: 8_000 });
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBe(SENSOR_S01);
  expect(state.boards[0]!.sessionMappingSensor).toBe(SENSOR_S04);
  expect(state.boards[0]!.sid).toBe(sid9);
  await screenshot(page, 'core-07-pending-binding');
  await page.waitForTimeout(400);
  const stillOld = await readDebug(page);
  expect(stillOld.boards[0]!.sessionMappingSensor).toBe(SENSOR_S04);

  // Restart: the new 12×12 binding takes effect and produces 144 valid points / 149 columns.
  await stopBoard(page);
  await startAcq(page);
  await expect(page.getByTestId('heatmap-valid')).toContainText('144/144');
  state = await readDebug(page);
  const sid12 = state.boards[0]!.sid!;
  expect(state.boards[0]!.sessionMappingSensor).toBe(SENSOR_S01);
  expect(sid12).not.toBe(sid9);
  await page.waitForTimeout(500);

  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 80);
  }, 15_000);
  const rec12Id = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 12×12 记录');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await readDebug(page);
  const rec12 = state.recordings.find((r) => r.id === rec12Id)!;
  expect(rec12.status).toBe('saved');
  expect(rec12.defaultColumns).toBe(149);
  expect(rec12.mappingSensor).toBe(SENSOR_S01);
  expect(Number(rec12.frameCount)).toBeGreaterThanOrEqual(80);
  const frames12 = Number(rec12.frameCount);

  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('record-' + rec12Id)).toContainText('149');
  await screenshot(page, 'core-08-records-both');
  await page.getByTestId('record-export-' + rec12Id).click();
  await expect(page.getByTestId('csv-columns')).toHaveText('149');
  await expect(page.getByTestId('csv-rows')).toHaveText(String(frames12), { timeout: 15_000 });
  const dl12 = await downloadByClick(page, '[data-testid="csv-export-download"]');
  const csv12Path = await saveDownload(dl12);
  const csv12 = parseCsvFile(csv12Path);
  expect(csv12.columns.length).toBe(149);
  expect(csv12.columns[5]).toBe('R01C01_ohm');
  expect(csv12.columns[148]).toBe('R12C12_ohm');
  expect(csv12.rows.length).toBe(frames12);
  for (const row of csv12.rows) expect(row.length).toBe(149);
  await screenshot(page, 'core-09-csv-result-12x12');

  // ----- Reopen the old 9×9 record: replay uses its frozen 86-column snapshot, live board keeps acquiring. -----
  await page.getByTestId('activity-records').click();
  await page.getByTestId('record-open-' + rec9Id).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  state = await readDebug(page);
  expect(state.replay.active).toBe(true);
  expect(state.replay.metaId).toBe(rec9Id);
  expect(state.replay.defaultColumns).toBe(86);
  expect(state.replay.mappingSensor).toBe(SENSOR_S04);
  expect(state.replay.frameCount).toBe(frames9);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sid12);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await screenshot(page, 'core-10-replay-old-9x9');
  await page.waitForTimeout(400);
  const duringReplay = await readDebug(page);
  expect(duringReplay.boards[0]!.state).toBe('acquiring');
  expect(duringReplay.boards[0]!.sid).toBe(sid12);
  expect(duringReplay.boards[0]!.framesReceived).toBeGreaterThan(state.boards[0]!.framesReceived);

  // Export the old record again from Records (same request wizard, replay source frozen).
  await page.getByTestId('activity-records').click();
  await page.getByTestId('record-export-' + rec9Id).click();
  await expect(page.getByTestId('csv-columns')).toHaveText('86');
  await expect(page.getByTestId('csv-rows')).toHaveText(String(frames9), { timeout: 15_000 });
  const dl9again = await downloadByClick(page, '[data-testid="csv-export-download"]');
  const csv9AgainPath = await saveDownload(dl9again);
  const csv9Again = parseCsvFile(csv9AgainPath);
  expect(csv9Again.columns).toEqual(csv9.columns);
  expect(csv9Again.rows.length).toBe(frames9);
  expect(csv9Again.rows[0]!.slice(0, 5)).toEqual(csv9.rows[0]!.slice(0, 5));
  // Original download must remain unchanged on disk.
  expect(fs.readFileSync(csv9Path).equals(csv9.bytes)).toBe(true);
  // Live session still untouched by replay/export.
  state = await readDebug(page);
  expect(state.boards[0]!.sid).toBe(sid12);
  expect(state.boards[0]!.state).toBe('acquiring');

  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('core-flow-summary.json', {
    sid9, sid12, rec9Id, rec12Id, frames9, frames12,
    csv9: { file: csv9Path, bytes: csv9.bytes.length, columns: csv9.columns.length, rows: csv9.rows.length, firstRow: csv9.rows[0]!.slice(0, 8) },
    csv12: { file: csv12Path, bytes: csv12.bytes.length, columns: csv12.columns.length, rows: csv12.rows.length },
    metadata: { file: metaPath, schema: metaDoc['schema'], bytes: fs.statSync(metaPath).size },
    mapping9x9: { rows: EXPECTED_ROWS_9X9, cols: EXPECTED_COLS_9X9 },
    errors
  });
});
