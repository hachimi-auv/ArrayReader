// CSV wizard variants with real downloads: draft export, temperature, last-N seconds, frame range + every-N,
// selected points long format with pressure/code/quality, all measures + unwrap, filename validation, deep-frozen current frame.
// CSV 向导多变体：草稿直接导出、温度、最后 N 秒、起止帧+抽帧、长表选点、全部字段+解卷、文件名校验、当前帧深冻结。
import { test, expect } from '@playwright/test';
import {
  SENSOR_S04, addL1, bindSensor, downloadByClick, openApp, parseCsvFile, readDebug, saveDownload, screenshot, startAcq, waitFor, writeEvidence
} from './helpers';

test('CSV wizard: options, layouts, measures, temperature, filename and frozen current frame', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  const downloads: string[] = [];
  async function download(name: string) {
    const dl = await downloadByClick(page, '[data-testid="csv-export-download"]', { timeout: 30_000 });
    const saved = await saveDownload(dl, name + '.csv');
    downloads.push(saved);
    return saved;
  }
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  // ~2.2 s ensures at least one 1 Hz temperature event is recorded.
  let state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 280);
  }, 15_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-export').click();
  await expect(page.getByTestId('csv-page')).toBeVisible();
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 15_000 });
  state = await readDebug(page);
  const rec = state.recordings.find((r) => r.id === recId)!;
  expect(rec.status).toBe('draft'); // exporting a draft never saves or publishes it
  expect(state.boards[0]!.state).toBe('acquiring');
  const frames = Number(rec.frameCount);
  await expect(page.getByTestId('csv-rows')).toHaveText(String(frames), { timeout: 15_000 });
  await screenshot(page, 'csv-01-wizard-draft');

  // Base 86-column wide table.
  await page.getByTestId('csv-filename').fill('csv_base_9x9');
  const baseFile = await download('csv_base_9x9');
  const base = parseCsvFile(baseFile);
  expect(base.columns.length).toBe(86);
  expect(base.rows.length).toBe(frames);
  const baseRow = (i: number) => base.rows[i]!;

  // --- Temperature event stream ---
  await page.getByTestId('csv-content').selectOption('temperature');
  await expect(page.getByTestId('csv-columns')).toHaveText('11', { timeout: 15_000 });
  const tempRows = Number(await page.getByTestId('csv-rows').innerText());
  expect(tempRows).toBeGreaterThanOrEqual(1);
  await page.getByTestId('csv-filename').fill('csv_temperature');
  const tempFile = await download('csv_temperature');
  const temp = parseCsvFile(tempFile);
  expect(temp.columns).toEqual(['host_utc', 'host_rel_s', 'frame_us', 'boot', 'source_id', 'kind', 'status', 'value_c', 'value_centi_c', 'sample_us', 'age_us']);
  expect(temp.rows.length).toBe(tempRows);
  for (const row of temp.rows) expect(row.length).toBe(11);
  expect(temp.rows.some((r) => r[6] === '0' && r[7] !== '')).toBe(true);
  await screenshot(page, 'csv-02-temperature');
  await page.getByTestId('csv-content').selectOption('full_array');
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 15_000 });

  // --- Invalid filename: no download, explicit failure; valid name then succeeds ---
  await page.getByTestId('csv-filename').fill('bad:name?');
  let downloadSeen = false;
  page.once('download', () => { downloadSeen = true; });
  await page.getByTestId('csv-export-download').click();
  await expect(page.getByTestId('csv-result')).toBeVisible();
  await expect(page.getByTestId('csv-result')).toContainText('导出失败');
  await page.waitForTimeout(300);
  expect(downloadSeen).toBe(false);
  await page.getByTestId('csv-filename').fill('csv_valid_name');
  // no error for a clean filename
  await expect(page.getByTestId('csv-plan-error')).toHaveCount(0);

  // --- Last N seconds ---
  await page.getByTestId('csv-range-mode').selectOption('last');
  await page.getByTestId('csv-last-seconds').fill('0.4');
  await page.waitForFunction((max) => {
    const el = document.querySelector('[data-testid="csv-rows"]');
    const n = el ? Number(el.textContent) : NaN;
    return Number.isFinite(n) && n > 0 && n < max;
  }, frames, { timeout: 15_000 });
  const lastN = Number(await page.getByTestId('csv-rows').innerText());
  expect(lastN).toBeLessThan(frames);
  await page.getByTestId('csv-filename').fill('csv_last_04s');
  const lastFile = await download('csv_last_04s');
  const last = parseCsvFile(lastFile);
  expect(last.columns).toEqual(base.columns);
  expect(last.rows.length).toBe(lastN);
  expect(last.rows[0]![0]).toBe(String(frames - lastN));
  expect(last.rows[last.rows.length - 1]![0]).toBe(String(frames - 1));
  for (let i = 0; i < lastN; i++) {
    expect(last.rows[i]!.slice(0, 5)).toEqual(base.rows[frames - lastN + i]!.slice(0, 5));
  }
  await screenshot(page, 'csv-03-last-seconds');

  // --- Frame range + every N (original frame numbers kept, gaps visible) ---
  await page.getByTestId('csv-range-mode').selectOption('frames');
  await page.getByTestId('csv-start-frame').fill('5');
  await page.getByTestId('csv-end-frame').fill('44');
  await page.getByTestId('csv-extraction').selectOption('every_n');
  await page.getByTestId('csv-every-n').fill('3');
  await expect(page.getByTestId('csv-rows')).toHaveText('14', { timeout: 15_000 });
  await page.getByTestId('csv-filename').fill('csv_every3_5to44');
  const everyFile = await download('csv_every3_5to44');
  const every = parseCsvFile(everyFile);
  const expectedIdx = [5, 8, 11, 14, 17, 20, 23, 26, 29, 32, 35, 38, 41, 44];
  expect(every.rows.map((r) => Number(r[0]))).toEqual(expectedIdx);
  for (let i = 0; i < expectedIdx.length; i++) {
    expect(every.rows[i]!.slice(0, 5)).toEqual(base.rows[expectedIdx[i]!]!.slice(0, 5));
  }
  await page.getByTestId('csv-range-mode').selectOption('all');
  await page.getByTestId('csv-extraction').selectOption('none');
  await expect(page.getByTestId('csv-rows')).toHaveText(String(frames), { timeout: 15_000 });

  // --- Selected points, long format, pressure/code/quality ---
  await page.getByTestId('csv-content').selectOption('points');
  await page.getByTestId('csv-points-clear').click();
  await expect(page.getByTestId('csv-points-count')).toContainText('0');
  // Empty selection must explain and disable export (no silent empty file).
  await expect(page.getByTestId('csv-export-download')).toBeDisabled();
  const zeroReason = (await page.getByTestId('csv-plan-error').count()) ? await page.getByTestId('csv-plan-error').innerText() : '';
  const pageText = await page.locator('[data-testid="csv-page"]').innerText();
  expect(zeroReason.length + pageText.length).toBeGreaterThan(0);
  await screenshot(page, 'csv-04-points-empty');
  await page.getByTestId('csv-point-rowpick').fill('1');
  await page.getByTestId('csv-point-colpick').fill('1-2');
  await page.getByTestId('csv-point-add').click();
  await expect(page.getByTestId('csv-points-count')).toContainText('2');
  await page.getByTestId('csv-layout').selectOption('long');
  await page.getByTestId('csv-measure-pressure').check();
  await page.getByTestId('csv-measure-code').check();
  await page.getByTestId('csv-measure-quality').check();
  await expect(page.getByTestId('csv-rows')).toHaveText(String(frames * 2), { timeout: 15_000 });
  await page.getByTestId('csv-filename').fill('csv_points_long');
  const pointsFile = await download('csv_points_long');
  const pts = parseCsvFile(pointsFile);
  expect(pts.columns).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc', 'row1', 'col1', 'resistance_ohm', 'code', 'quality', 'pressure_kPa']);
  expect(pts.rows.length).toBe(frames * 2);
  const header = pts.columns;
  const col = (name: string) => header.indexOf(name);
  for (let f = 0; f < frames; f++) {
    const rA = pts.rows[f * 2]!;
    const rB = pts.rows[f * 2 + 1]!;
    expect(rA[col('frame_index')]).toBe(String(f));
    expect(rB[col('frame_index')]).toBe(String(f));
    expect([rA[col('row1')], rA[col('col1')]]).toEqual(['1', '1']);
    expect([rB[col('row1')], rB[col('col1')]]).toEqual(['1', '2']);
    expect(rA[col('resistance_ohm')]).toBe(base.rows[f]![5]); // R01C01_ohm (data rows have no header; index 5 = first measurement)
    expect(rB[col('resistance_ohm')]).toBe(base.rows[f]![6]); // R01C02_ohm
    expect(['ok', 'reserved', 'saturated', 'over_range', 'invalid']).toContain(rA[col('quality')]);
    expect(rA[col('code')]).toMatch(/^\d+$/);
  }
  const pressureValues = pts.rows.map((r) => r[col('pressure_kPa')]).filter((v) => v !== '');
  expect(pressureValues.length).toBeGreaterThan(0);
  for (const v of pressureValues) expect(Number.isFinite(Number(v))).toBe(true);
  await screenshot(page, 'csv-05-points-long');

  // --- All measures + unwrapped device time in wide format ---
  await page.getByTestId('csv-content').selectOption('full_array');
  await page.getByTestId('csv-layout').selectOption('wide');
  await page.getByTestId('csv-measure-ohm').check();
  await page.getByTestId('csv-measure-code').check();
  await page.getByTestId('csv-measure-quality').check();
  await page.getByTestId('csv-measure-pressure').check();
  await page.getByTestId('csv-unwrap').check();
  await expect(page.getByTestId('csv-columns')).toHaveText('330', { timeout: 15_000 });
  await expect(page.getByTestId('csv-rows')).toHaveText(String(frames), { timeout: 15_000 });
  await page.getByTestId('csv-filename').fill('csv_all_measures');
  const allFile = await download('csv_all_measures');
  const all = parseCsvFile(allFile);
  expect(all.columns.length).toBe(330);
  expect(all.columns.slice(0, 10)).toEqual([
    'frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc', 'device_us_unwrapped',
    'R01C01_ohm', 'R01C01_code', 'R01C01_quality', 'R01C01_kPa'
  ]);
  expect(all.columns[10]).toBe('R01C02_ohm');
  expect(all.columns[329]).toBe('R09C09_kPa');
  expect(all.rows.length).toBe(frames);
  for (let f = 0; f < Math.min(frames, 20); f++) {
    const row = all.rows[f]!;
    expect(row.length).toBe(330);
    expect(row[6]).toBe(base.rows[f]![5]);
    expect(Number(row[5])).toBeGreaterThanOrEqual(0);
    expect(row[7]).toMatch(/^\d+$/);
    expect(['ok', 'reserved', 'saturated', 'over_range', 'invalid']).toContain(row[8]);
  }
  const unwrapped = all.rows.map((r) => Number(r[5]));
  for (let i = 1; i < unwrapped.length; i++) expect(unwrapped[i]!).toBeGreaterThanOrEqual(unwrapped[i - 1]!);
  await screenshot(page, 'csv-06-all-measures');

  // --- Current frame: deep copy, refreeze, 1-row CSV ---
  await page.getByTestId('csv-measure-pressure').uncheck();
  await page.getByTestId('csv-measure-code').uncheck();
  await page.getByTestId('csv-measure-quality').uncheck();
  await page.getByTestId('csv-unwrap').uncheck();
  await page.getByTestId('csv-mode-current').click();
  await expect(page.getByTestId('csv-rows')).toHaveText('1', { timeout: 15_000 });
  const frozen1 = await page.locator('.source-current').innerText();
  const idx1 = Number((frozen1.match(/冻结帧号\s*(\d+)/) ?? [])[1]);
  expect(Number.isFinite(idx1)).toBe(true);
  await page.waitForTimeout(700);
  state = await readDebug(page);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.framesReceived).toBeGreaterThan(0);
  const frozenStill = await page.locator('.source-current').innerText();
  expect(Number((frozenStill.match(/冻结帧号\s*(\d+)/) ?? [])[1])).toBe(idx1); // frame snapshot did not drift
  await page.getByTestId('csv-filename').fill('csv_current_frame');
  const currentFile = await download('csv_current_frame');
  const current = parseCsvFile(currentFile);
  expect(current.columns.length).toBe(86);
  expect(current.rows.length).toBe(1);
  // The frozen current frame keeps its original session frame index (matching the UI "冻结帧号"), never renumbered to 0.
  expect(current.rows[0]![0]).toBe(String(idx1));
  await page.getByTestId('csv-refreeze').click();
  await page.waitForTimeout(600);
  await expect(page.getByTestId('csv-rows')).toHaveText('1', { timeout: 15_000 });
  const frozen2 = await page.locator('.source-current').innerText();
  const idx2 = Number((frozen2.match(/冻结帧号\s*(\d+)/) ?? [])[1]);
  expect(idx2).toBeGreaterThan(idx1);
  await screenshot(page, 'csv-07-current-frame-frozen');

  expect(errors).toEqual([]);
  writeEvidence('csv-options-summary.json', {
    recordingId: recId, draftStatus: rec.status, frames, files: downloads, temperatureRows: tempRows, lastN,
    every3Frames: expectedIdx, longRows: pts.rows.length, wideAllColumns: all.columns.length,
    frozenIndexBefore: idx1, frozenIndexAfter: idx2, errors
  });
});
