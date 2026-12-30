// Round-2 mapping provenance: Ablank never infers subset9x9; manual wiring, explicit raw mode,
// cancel semantics, stale current-frame guard and value-position checks across heatmap/CSV.
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import {
  FIXTURES, addL1, bindSensor, clickHeatmapCell, connectL1NoDismiss, decodeOhmsCode, downloadByClick, expectToast, formatOhmsExpected,
  importSensorFixture, openApp, parseCsvFile, rawCodeAt, readDebug, readLocal, saveDownload, screenshot, startAcq, stopBoard, waitFor, writeEvidence
} from './helpers';

const ROWS_CUSTOM = [9, 8, 7, 6, 5, 4, 3, 2, 1, null, null, null];
const COLS_CUSTOM = [9, 8, 7, 6, 5, 4, 3, 2, 1, null, null, null];

function compact(text: string): string {
  return text.replace(/\s+/g, ' ').trim();
}

async function exportCurrentCsv(page: any, fileName: string): Promise<{ path: string; columns: string[]; rows: string[][]; text: string }> {
  await page.getByTestId('menu-file').click();
  await page.getByTestId('cmd-file.export_current').click();
  await expect(page.getByTestId('csv-page')).toBeVisible();
  await expect(page.getByTestId('csv-columns')).not.toHaveText('—', { timeout: 15_000 });
  const dl = await downloadByClick(page, '[data-testid="csv-export-download"]', { timeout: 30_000 });
  const out = await saveDownload(dl, fileName);
  const table = parseCsvFile(out);
  return { path: out, columns: table.columns, rows: table.rows, text: table.text };
}

test('Ablank: explicit onboarding, manual wiring, raw mode and coordinate/value provenance', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page); // onboarding cancelled by helper; board is unbound and NOT raw
  const ablankId = await importSensorFixture(page, path.join(FIXTURES, 'sensor/round2/Ablank.json'));
  expect(ablankId).toBe('20ccb383-d16f-46eb-91a2-d2d5457dba4b');

  // --- Select the blank 9×9 sample on a 12×12 L1: no size-based subset9x9 auto-binding ---
  await page.getByTestId('sensor-select').selectOption(ablankId);
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('onboarding-reason')).toContainText('没有为当前板卡声明任何接线组合');
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.rawMode).toBe(false);
  await expect(page.getByTestId('binding-summary')).toHaveCount(0);
  await expect(page.getByTestId('start-block-reason')).toContainText('尚未确认映射来源');
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await screenshot(page, 'r2-blank-onboarding');

  // --- Cancel preserves binding/session and can still enter the wiring editor from the unconfirmed state ---
  await page.getByTestId('onboarding-cancel').click();
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  await page.getByTestId('wiring-open').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  await expect(page.getByTestId('wiring-effective-none')).toBeVisible();
  await expect(page.getByTestId('wiring-no-sensor')).toBeVisible();
  await expect(page.getByTestId('wiring-sensor-select')).toHaveValue('');
  await page.getByTestId('wiring-sensor-select').selectOption(ablankId);
  await expect(page.getByTestId('wiring-valid')).toHaveCount(0);
  await expect(page.getByTestId('row-map-1')).toHaveValue('');
  await expect(page.getByTestId('col-map-1')).toHaveValue('');
  expect(await page.getByTestId('row-map-1').locator('option').count()).toBe(10);
  await expect(page.getByTestId('wiring-apply')).toBeDisabled();
  await expect(page.getByTestId('wiring-dirty')).toContainText('一致'); // blank draft is not dirty against "no binding"

  // --- Enter a complete custom mapping explicitly (S1,1 -> board R9C9; distinct from subset S1,1 -> R5C9) ---
  await page.getByTestId('wiring-paste').click();
  await expect(page.getByTestId('wiring-paste-dialog')).toBeVisible();
  await page.getByTestId('wiring-paste-rows').fill('9,8,7,6,5,4,3,2,1,-,-,-');
  await page.getByTestId('wiring-paste-cols').fill('9,8,7,6,5,4,3,2,1,-,-,-');
  await page.getByTestId('wiring-paste-apply').click();
  await expect(page.getByTestId('wiring-paste-dialog')).toHaveCount(0);
  await expect(page.getByTestId('row-map-1')).toHaveValue('9');
  await expect(page.getByTestId('row-map-9')).toHaveValue('1');
  await expect(page.getByTestId('row-map-10')).toHaveValue('');
  await expect(page.getByTestId('wiring-valid')).toBeVisible();
  expect(await page.getByTestId('wiring-apply')).toBeEnabled();
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  await page.getByTestId('wiring-apply-confirm').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toHaveCount(0, { timeout: 8_000 });
  await expect(page.getByTestId('wiring-effective')).toContainText('验收空白09');
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBe(ablankId);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_CUSTOM);
  expect(state.boards[0]!.bindingCols).toEqual(COLS_CUSTOM);
  expect(state.boards[0]!.bindingComboId).toBe('');
  expect(state.boards[0]!.bindingRevisionId).toBe('');
  expect(state.boards[0]!.bindingMappingId).toBe('manual');
  await page.getByTestId('tab-heatmap').click();

  // --- Heatmap + inspector: sensor S1,1 is board R9/C9, raw code and ohm value match that board position ---
  await startAcq(page);
  let st = await readDebug(page);
  const start = Date.now();
  while (st.boards[0]!.framesReceived < 10 && Date.now() - start < 12_000) {
    await page.waitForTimeout(120);
    st = await readDebug(page);
  }
  await page.getByTestId('live-pause').click();
  await page.waitForTimeout(250);
  state = await readDebug(page);
  const codes = state.boards[0]!.latestFrameCodes!;
  expect(codes.length).toBe(144);
  const rawR9C9 = rawCodeAt(codes, 12, 9, 9);
  const ohmsR9C9 = decodeOhmsCode(rawR9C9);
  await expect(page.getByTestId('heatmap-display-mode')).toHaveValue('sensor');
  await clickHeatmapCell(page, 0, 0, 9, 9);
  let inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R01 / C01');
  expect(inspector).toContain('R09 / C09');
  expect(inspector).toContain(String(rawR9C9));
  await expect(page.getByTestId('selected-value')).toContainText(formatOhmsExpected(ohmsR9C9));
  await screenshot(page, 'r2-manual-ablank-sensor-coords');

  // Board mode shows the same raw value at R9/C9.
  await page.getByTestId('heatmap-display-mode').selectOption('board');
  await clickHeatmapCell(page, 8, 8, 12, 12);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R09 / C09');
  expect(inspector).toContain(String(rawR9C9));
  await expect(page.getByTestId('selected-value')).toContainText(formatOhmsExpected(ohmsR9C9));
  await page.getByTestId('heatmap-display-mode').selectOption('sensor');
  await clickHeatmapCell(page, 0, 0, 9, 9);

  // --- Current-frame CSV: frozen frame, 86 sensor columns; values come from the mapped board positions ---
  state = await readDebug(page);
  const frozenCodes = state.boards[0]!.latestFrameCodes!;
  const rawR9C1 = rawCodeAt(frozenCodes, 12, 9, 1);
  const rawR1C1 = rawCodeAt(frozenCodes, 12, 1, 1);
  const csv = await exportCurrentCsv(page, 'r2_manual_ablank_86.csv');
  expect(csv.columns.length).toBe(86);
  expect(csv.columns[5]).toBe('R01C01_ohm');
  expect(csv.columns[85]).toBe('R09C09_ohm');
  expect(csv.rows.length).toBeGreaterThanOrEqual(1);
  const row0 = csv.rows[0]!;
  expect(row0.length).toBe(86);
  expect(Number(row0[5])).toBeCloseTo(decodeOhmsCode(rawR9C9), 2);
  expect(Number(row0[13])).toBeCloseTo(decodeOhmsCode(rawR9C1), 2); // sensor R1C9 -> board R9C1
  expect(Number(row0[85])).toBeCloseTo(decodeOhmsCode(rawR1C1), 2); // sensor R9C9 -> board R1C1
  await screenshot(page, 'r2-manual-ablank-csv');

  // --- Explicit raw mode while an old mapped session exists: old frame stays visible, export is blocked ---
  await page.getByTestId('tab-heatmap').click();
  await stopBoard(page);
  await page.getByTestId('sensor-select').selectOption(ablankId);
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('onboarding-raw').click();
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.rawMode).toBe(true);
  await expect(page.getByTestId('raw-summary')).toContainText('12×12 板端坐标');
  await expect(page.getByTestId('heatmap-pending')).toBeVisible();
  await screenshot(page, 'r2-raw-pending-stale-frame');
  await page.getByTestId('menu-file').click();
  await page.getByTestId('cmd-file.export_current').click();
  await expect(page.getByTestId('csv-page')).toBeVisible();
  await expect(page.getByTestId('csv-page')).toContainText('不一致', { timeout: 8_000 });
  await expect(page.getByTestId('csv-page')).toContainText('重新开始采集');
  await expect(page.getByTestId('csv-export-download')).toHaveCount(0);
  await screenshot(page, 'r2-raw-stale-export-blocked');

  // --- Next START is raw 12×12: 144 points, board coordinates only, 149-column CSV ---
  await page.getByTestId('tab-heatmap').click();
  await startAcq(page);
  await expect(page.getByTestId('heatmap-valid')).toContainText('144/144', { timeout: 10_000 });
  await expect(page.getByTestId('heatmap-raw-mode')).toContainText('12×12');
  await expect(page.getByTestId('heatmap-raw-mode')).toContainText('144 点');
  await page.waitForTimeout(500);
  await page.getByTestId('live-pause').click();
  await page.waitForTimeout(250);
  state = await readDebug(page);
  const rawCodes = state.boards[0]!.latestFrameCodes!;
  expect(rawCodes.length).toBe(144);
  await clickHeatmapCell(page, 0, 0, 12, 12);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R01 / C01');
  expect(inspector).toContain(String(rawCodes[0]));
  expect(inspector).toContain('未绑定曲线');
  // Sensor-coordinate display is disabled while raw.
  const sensorOption = page.getByTestId('heatmap-display-mode').locator('option[value="sensor"]');
  await expect(sensorOption).toBeDisabled();
  await expect(page.getByTestId('heatmap-display-mode')).toHaveValue('board');
  await screenshot(page, 'r2-raw-12x12-heatmap');

  const rawCsv = await exportCurrentCsv(page, 'r2_raw_boardonly_149.csv');
  expect(rawCsv.columns.length).toBe(149);
  expect(rawCsv.columns[5]).toBe('R01C01_ohm');
  expect(rawCsv.columns[148]).toBe('R12C12_ohm');
  const rawRow = rawCsv.rows[0]!;
  expect(rawRow.length).toBe(149);
  expect(Number(rawRow[5])).toBeCloseTo(decodeOhmsCode(rawCodes[0]!), 2);
  expect(Number(rawRow[148])).toBeCloseTo(decodeOhmsCode(rawCodes[143]!), 2);
  // Raw mode disables sample coordinates and pressure fields; the CSV contains only board raw values.
  await expect(page.getByTestId('csv-coord')).toBeDisabled();
  await expect(page.getByTestId('csv-measure-pressure')).toBeDisabled();
  await expect(page.getByTestId('csv-content')).toHaveValue('frame');
  await screenshot(page, 'r2-raw-csv-149');

  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('mapping-provenance-ablank-summary.json', {
    ablankId,
    manualRows: state.boards[0]!.bindingRows,
    manualCols: state.boards[0]!.bindingCols,
    manualCsv: csv.path,
    rawCsv: rawCsv.path,
    rawR9C9, rawR9C1, rawR1C1,
    errors
  });
});

async function pauseAndRead(page: any, minFrames = 8): Promise<{ codes: number[]; state: any }> {
  let st = await readDebug(page);
  const start = Date.now();
  while (st.boards[0]!.framesReceived < minFrames && Date.now() - start < 12_000) {
    await page.waitForTimeout(120);
    st = await readDebug(page);
  }
  await page.getByTestId('live-pause').click();
  await page.waitForTimeout(250);
  st = await readDebug(page);
  return { codes: st.boards[0]!.latestFrameCodes!, state: st };
}

test('S04: default vs row-reversed coordinates; fixed install keeps full line order across re-add and reload', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, '44444444-4444-4444-8444-444444444444', '合成样片 9×9 子集');
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingRows).toEqual([2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3]);
  expect(state.boards[0]!.bindingCols).toEqual([5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4]);
  expect(state.boards[0]!.bindingComboId).not.toBe('');

  // Default S04: S1,1 -> board R5/C9.
  await startAcq(page);
  let { codes, state: st } = await pauseAndRead(page);
  expect(rawCodeAt(codes, 12, 5, 9)).toBe(codes[4 * 12 + 8]);
  let rawS11 = rawCodeAt(codes, 12, 5, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  let inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R01 / C01');
  expect(inspector).toContain('R05 / C09');
  expect(inspector).toContain(String(rawS11));
  await expect(page.getByTestId('selected-value')).toContainText(formatOhmsExpected(decodeOhmsCode(rawS11)));
  await screenshot(page, 'r2-s04-default-s11-r5c9');
  await stopBoard(page);

  // Row-reverse in the wiring editor; confirm apply: D1 -> S3 and S1,1 -> D8,9.
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  await page.getByTestId('wiring-reverse-rows').click();
  await expect(page.getByTestId('row-map-1')).toHaveValue('3');
  await expect(page.getByTestId('row-map-8')).toHaveValue('1');
  await expect(page.getByTestId('wiring-dirty')).toContainText('不一致');
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  await page.getByTestId('wiring-apply-confirm').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toHaveCount(0, { timeout: 8_000 });
  state = await readDebug(page);
  const reversedRows = [3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2];
  expect(state.boards[0]!.bindingRows).toEqual(reversedRows);
  await page.getByTestId('tab-heatmap').click();

  // Reversed S04: S1,1 -> board R8/C9; CSV corner must follow the mapped position.
  await startAcq(page);
  const second = await pauseAndRead(page);
  codes = second.codes;
  rawS11 = rawCodeAt(codes, 12, 8, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R01 / C01');
  expect(inspector).toContain('R08 / C09');
  expect(inspector).toContain(String(rawS11));
  await expect(page.getByTestId('selected-value')).toContainText(formatOhmsExpected(decodeOhmsCode(rawS11)));
  await screenshot(page, 'r2-s04-rowreversed-s11-r8c9');
  const csvReversed = await exportCurrentCsv(page, 'r2_s04_rowreversed_86.csv');
  expect(csvReversed.columns.length).toBe(86);
  expect(Number(csvReversed.rows[0]![5])).toBeCloseTo(decodeOhmsCode(rawS11), 2);
  await page.getByTestId('tab-heatmap').click();
  await stopBoard(page);

  // --- Fixed install ON stores the immutable full line order (incl. nulls + fingerprint) ---
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  state = await readDebug(page);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.fixedBindings.length).toBe(1);
  expect(state.fixedBindings[0]!.key).toBe('sim:1:C0FB1D072A25054F743E6E57');
  expect(state.fixedBindings[0]!.rowToSensor).toEqual(reversedRows);
  expect(state.fixedBindings[0]!.colToSensor).toEqual([5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4]);
  expect(state.fixedBindings[0]!.fingerprint).toMatch(/^[0-9a-f]{16}$/);
  expect(state.lastConfirmed.length).toBe(1);
  const storedV2 = JSON.parse((await readLocal(page, 'arrayreader.web.v2.fixedBindings'))!) as any;
  expect(storedV2.version).toBe(2);
  const recipeKey = Object.keys(storedV2.recipes)[0]!;
  expect(storedV2.recipes[recipeKey].binding.rowToSensor).toEqual(reversedRows);
  await screenshot(page, 'r2-fixed-on-reversed');

  // --- Same-page remove + re-add: full recipe restores S1,1 -> R8/C9, idle, no auto START ---
  await page.getByTestId('remove-board').click();
  await expect(page.getByTestId('remove-sim-dialog')).toBeVisible();
  await page.getByTestId('remove-sim-confirm').click();
  await waitFor(page, (s) => s.boards.length === 0);
  await page.getByTestId('add-sim').click();
  await page.getByTestId('add-sim-l1').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 15_000);
  await page.waitForTimeout(500);
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingRows).toEqual(reversedRows);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.framesReceived).toBe(0);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.boards[0]!.sim!.stops).toBe(0);
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  await screenshot(page, 'r2-fixed-readd-idle');

  await startAcq(page);
  const readd = await pauseAndRead(page);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  expect(inspector).toContain(String(rawCodeAt(readd.codes, 12, 8, 9)));
  await stopBoard(page);

  // --- Full page reload: fixed install v2 restores the same line order from storage, still idle ---
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await page.waitForTimeout(500);
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingRows).toEqual(reversedRows);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.boards[0]!.sim!.stops).toBe(0);
  expect(state.boards[0]!.framesReceived).toBe(0);
  await startAcq(page);
  const reloaded = await pauseAndRead(page);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  expect(inspector).toContain(String(rawCodeAt(reloaded.codes, 12, 8, 9)));
  await screenshot(page, 'r2-fixed-reload-s11-r8c9');
  await stopBoard(page);

  expect(errors).toEqual([]);
  writeEvidence('mapping-provenance-s04-fixed-summary.json', {
    defaultS11Board: 'R5C9', reversedRows, defaultS11BoardReversed: 'R8C9',
    csvReversed: csvReversed.path, recipeKey,
    readdIdle: { starts: 0, stops: 0, frames: 0 }, reloadIdle: true, errors
  });
});

test('A09/A09-derived wiring: same-size direct swap, old record replay and CSV keep old coordinates', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const a09Id = await importSensorFixture(page, path.join(FIXTURES, 'sensor/round2/A09.json'));
  expect(a09Id).toBe('5b29b3a7-3def-4483-a570-b38943bda8eb');

  const A09_ROWS = [3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2];
  const A09_COLS = [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4];
  // Declared combo only: selecting A09 binds its declared wiring without any size fallback.
  await page.getByTestId('sensor-select').selectOption(a09Id);
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBe(a09Id);
  expect(state.boards[0]!.bindingRows).toEqual(A09_ROWS);
  expect(state.boards[0]!.bindingCols).toEqual(A09_COLS);
  expect(state.boards[0]!.bindingRevisionId).toBe('rev-3e23ba45d1ce4ed28afc7caf4c4fd6ad');
  expect(state.boards[0]!.bindingComboId).not.toBe('');

  // A09 declared wiring: S1,1 -> board R8/C9 (row S1 at board R8, col S1 at board C9).
  await startAcq(page);
  let paused = await pauseAndRead(page, 12);
  let codes = paused.codes;
  const a09RawS11 = rawCodeAt(codes, 12, 8, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  let inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  expect(inspector).toContain(String(a09RawS11));
  await expect(page.getByTestId('selected-value')).toContainText(formatOhmsExpected(decodeOhmsCode(a09RawS11)));
  await screenshot(page, 'r2-a09-s11-r8c9');

  // Record under the A09 declared mapping.
  await page.getByTestId('live-pause').click(); // resume live view; recording still works either way
  await page.waitForTimeout(300);
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 25);
  }, 15_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 A09 旧映射记录');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await readDebug(page);
  const rec = state.recordings.find((r) => r.id === recId)!;
  expect(rec.mappingSensor).toBe(a09Id);
  expect(rec.rowToSensor).toEqual(A09_ROWS);
  expect(rec.colToSensor).toEqual(A09_COLS);
  await stopBoard(page);

  // Same-size direct swap: choose the S04 subset preset explicitly in the wiring editor (9×9 -> 9×9, different line order).
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  await expect(page.getByTestId('wiring-sensor-select')).toHaveValue(a09Id);
  await page.getByTestId('wiring-preset-select').selectOption('subset9x9');
  await page.getByTestId('wiring-preset-load').click();
  await expect(page.getByTestId('wiring-dirty')).toContainText('不一致');
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  await page.getByTestId('wiring-apply-confirm').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toHaveCount(0, { timeout: 8_000 });
  state = await readDebug(page);
  expect(state.boards[0]!.bindingRows).toEqual([2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3]);
  expect(state.boards[0]!.bindingCols).toEqual(A09_COLS);
  await page.getByTestId('tab-heatmap').click();

  await startAcq(page);
  paused = await pauseAndRead(page);
  codes = paused.codes;
  const subsetRawS11 = rawCodeAt(codes, 12, 5, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R05 / C09');
  expect(inspector).toContain(String(subsetRawS11));
  expect(subsetRawS11).not.toBe(a09RawS11);
  const liveSid = paused.state.boards[0]!.sid;
  await page.getByTestId('live-pause').click();

  // --- Open the old A09 recording while the live board keeps acquiring on the swapped mapping ---
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await page.getByTestId('record-open-' + recId).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  state = await waitFor(page, (s) => s.replay.active && s.replay.metaId === recId && s.replay.firstFrameCodes !== null);
  expect(state.replay.mappingSensor).toBe(a09Id);
  expect(state.replay.mappingRows).toEqual(A09_ROWS);
  expect(state.replay.mappingCols).toEqual(A09_COLS);
  const replayCodes = state.replay.firstFrameCodes!;
  const replayRawS11 = rawCodeAt(replayCodes, 12, 8, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  expect(inspector).toContain(String(replayRawS11));
  await expect(page.getByTestId('selected-value')).toContainText(formatOhmsExpected(decodeOhmsCode(replayRawS11)));
  await screenshot(page, 'r2-a09-old-record-replay-r8c9');
  // Live board is untouched by replay.
  state = await readDebug(page);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(liveSid);
  expect(state.boards[0]!.sessionMappingRows).toEqual([2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3]);

  // Export the old record: CSV values must follow the frozen A09 coordinates (S1,1 -> R8C9), not the live subset.
  await page.getByTestId('activity-records').click();
  await page.getByTestId('record-export-' + recId).click();
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 15_000 });
  const dl = await downloadByClick(page, '[data-testid="csv-export-download"]', { timeout: 30_000 });
  const oldCsvPath = await saveDownload(dl, 'r2_a09_record_86.csv');
  const oldCsv = parseCsvFile(oldCsvPath);
  expect(oldCsv.columns.length).toBe(86);
  expect(oldCsv.columns[5]).toBe('R01C01_ohm');
  const firstIndex = state.replay.firstFrameIndex ?? 0;
  const oldRow = oldCsv.rows.find((r) => Number(r[0]) === firstIndex) ?? oldCsv.rows[0]!;
  // Rows A09: sensor S1 at board R8; sensor S9 at board R11. Cols: S1 at C9; S9 at C10.
  expect(Number(oldRow[5])).toBeCloseTo(decodeOhmsCode(rawCodeAt(replayCodes, 12, 8, 9)), 2);
  expect(Number(oldRow[85])).toBeCloseTo(decodeOhmsCode(rawCodeAt(replayCodes, 12, 11, 10)), 2);
  await screenshot(page, 'r2-a09-old-record-csv');
  await page.getByTestId('tab-heatmap').click();
  if (await page.getByTestId('replay-exit').isVisible().catch(() => false)) await page.getByTestId('replay-exit').click();
  await stopBoard(page);

  expect(errors).toEqual([]);
  writeEvidence('mapping-provenance-a09-swap-summary.json', {
    a09Id, recId, A09_ROWS, A09_COLS, liveSid, replayFirstFrameIndex: firstIndex,
    a09RawS11, subsetRawS11, oldCsv: oldCsvPath, errors
  });
});

test('onboarding cancel preserves existing binding and active session; unbind revokes fixed and enters raw', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, '44444444-4444-4444-8444-444444444444', '合成样片 9×9 子集');
  const ablankId = await importSensorFixture(page, path.join(FIXTURES, 'sensor/round2/Ablank.json'));
  await startAcq(page);
  const before = await pauseAndRead(page, 10);
  const sid = before.state.boards[0]!.sid!;
  await page.getByTestId('live-pause').click(); // resume live view
  await page.getByTestId('sensor-select').selectOption(ablankId);
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBe('44444444-4444-4444-8444-444444444444');
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sid);
  expect(state.boards[0]!.sessionMappingSensor).toBe('44444444-4444-4444-8444-444444444444');
  await page.getByTestId('onboarding-cancel').click();
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBe('44444444-4444-4444-8444-444444444444');
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sid);
  await expect(page.getByTestId('sensor-select')).toHaveValue('44444444-4444-4444-8444-444444444444');
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 9×9 子集');
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81', { timeout: 8_000 });
  await screenshot(page, 'r2-onboarding-cancel-preserves-session');
  await stopBoard(page);

  // Fixed ON then explicit unbind: revokes fixed + last-confirmed and enters raw mode.
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  state = await readDebug(page);
  expect(state.fixedBindings.length).toBe(1);
  expect(state.lastConfirmed.length).toBe(1);
  await page.getByRole('button', { name: /解除绑定/ }).click();
  await expect(page.getByTestId('raw-summary')).toBeVisible();
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.rawMode).toBe(true);
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(0);
  await expect(page.getByTestId('fixed-toggle')).not.toBeChecked();
  await expect(page.getByTestId('fixed-toggle')).toBeDisabled();
  await startAcq(page);
  await expect(page.getByTestId('heatmap-valid')).toContainText('144/144', { timeout: 10_000 });
  await expect(page.getByTestId('heatmap-raw-mode')).toContainText('12×12');
  await screenshot(page, 'r2-unbind-raw-12x12');
  await stopBoard(page);

  expect(errors).toEqual([]);
  writeEvidence('mapping-provenance-cancel-unbind-summary.json', { sid, cancelPreserved: true, unbindRevokedFixed: true, errors });
});
