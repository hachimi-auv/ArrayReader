// Round-3 multi-combo regression: explicit selector, preview/confirm/cancel, stable combo_id across file order,
// real heatmap/CSV/record/replay value checks, active-session switch semantics and combo change/missing review.
import { test, expect } from '@playwright/test';
import path from 'node:path';
import {
  FIXTURES, addL1, clickHeatmapCell, connectL1NoDismiss, decodeOhmsCode, exportCurrentCsv, importSensorFixture, mutateStoredSensorCombo, openApp, parseCsvFile, pauseAndRead,
  rawCodeAt, readDebug, saveDownload, screenshot, startAcq, stopBoard, waitFor, writeEvidence
} from './helpers';

const C_TEST = 'combo-22b0b3e5a633435b91715cd0c9b485c1'; // 测试组合: S1,1 -> R8/C9
const C_SECOND = 'combo-15c174d016ca4996b378aa4ae72de44d'; // 第二种接线: S1,1 -> R5/C9
const TWO_ID = '5b29b3a7-3def-4483-a570-b38943bda8eb';
const ROWS_TEST = [3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2];
const ROWS_SECOND = [2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];
const COLS = [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4];
const TWO_JSON = path.join(FIXTURES, 'sensor/round3/Two.json');
const SWAPPED_JSON = path.join(FIXTURES, 'sensor/round3/Swapped.json');
function compact(text: string): string { return text.replace(/\s+/g, ' ').trim(); }

test('Two.json: explicit combo selector (preview/cancel/confirm), S1,1 R8C9 across heatmap/current CSV/record/replay, fixed reload', async ({ page }) => {
  test.setTimeout(300_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const twoId = await importSensorFixture(page, TWO_JSON);
  expect(twoId).toBe(TWO_ID);
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);

  // Selecting the ambiguous sample opens the compact selector; nothing is activated before confirmation.
  await page.getByTestId('sensor-select').selectOption(twoId);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  await expect(page.locator('.combo-choice-card')).toHaveCount(2);
  await expect(page.getByTestId('combo-choice-' + C_TEST)).toContainText('测试组合');
  await expect(page.getByTestId('combo-choice-' + C_TEST)).toContainText('S1,1→R8/C9');
  await expect(page.getByTestId('combo-choice-' + C_TEST)).toContainText('R2,R4,R7');
  await expect(page.getByTestId('combo-choice-' + C_SECOND)).toContainText('第二种接线');
  await expect(page.getByTestId('combo-choice-' + C_SECOND)).toContainText('S1,1→R5/C9');
  await expect(page.getByTestId('combo-choice-' + C_SECOND)).toContainText('R6,R9,R11');
  await expect(page.getByTestId('combo-choice-' + C_SECOND)).toContainText('C3,C8,C11');
  await expect(page.getByTestId('combo-choice-' + C_SECOND)).toContainText('与首个候选相比');
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.comboChoice?.open).toBe(true);
  expect(state.comboChoice?.selectedComboId).toBe('');
  expect(state.comboChoice?.choices.map((c) => c.comboId)).toEqual([C_TEST, C_SECOND]);
  await expect(page.getByTestId('sensor-select')).toHaveValue('');

  // Preview the second combo: shows coordinate differences; cancel must leave binding/session unchanged.
  await page.getByTestId('combo-choice-' + C_SECOND).click();
  await expect(page.getByTestId('combo-choice-preview')).toContainText('第二种接线');
  await expect(page.getByTestId('combo-choice-preview')).toContainText('S1,1→R5/C9');
  await expect(page.getByTestId('combo-choice-preview')).toContainText('S1,1：此组合 R5/C9；首个候选 R8/C9');
  await screenshot(page, 'r3-multi-combo-two-preview');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.comboChoice?.open).toBe(false);
  await expect(page.getByTestId('sensor-select')).toHaveValue('');

  // Re-open and confirm 测试组合 (S1,1 -> board R8/C9).
  await page.getByTestId('sensor-select').selectOption(twoId);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  await page.getByTestId('combo-choice-' + C_TEST).click();
  await expect(page.getByTestId('combo-choice-preview')).toContainText('S1,1→R8/C9');
  await page.getByTestId('combo-choice-confirm').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await expect(page.getByTestId('binding-summary')).toContainText('测试组合');
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBe(twoId);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_TEST);
  expect(state.boards[0]!.bindingCols).toEqual(COLS);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);

  await startAcq(page);
  let paused = await pauseAndRead(page, 12);
  let codes = paused.codes;
  const rawTest = rawCodeAt(codes, 12, 8, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  let inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  expect(inspector).toContain(String(rawTest));
  await expect(page.getByTestId('selected-value')).toContainText('kΩ');
  await screenshot(page, 'r3-two-combo1-s11-r8c9');
  const currentCsv = await exportCurrentCsv(page, 'r3_two_combo1_current_86.csv');
  expect(currentCsv.columns.length).toBe(86);
  expect(currentCsv.columns[5]).toBe('R01C01_ohm');
  expect(Number(currentCsv.rows[0]![5])).toBeCloseTo(decodeOhmsCode(rawTest), 2);
  await page.getByTestId('tab-heatmap').click();
  await page.getByTestId('live-pause').click();
  await page.waitForTimeout(250);

  // Record under combo 1, then replay: the frozen mapping must keep S1,1 -> R8/C9 and values.
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  state = await waitFor(page, (s) => { const r = s.recordings.find((x) => x.status === 'recording'); return Boolean(r && Number(r.frameCount) >= 25); }, 15_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('R3 Two 测试组合');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await readDebug(page);
  const rec = state.recordings.find((r) => r.id === recId)!;
  expect(rec.mappingSensor).toBe(twoId);
  expect(rec.rowToSensor).toEqual(ROWS_TEST);
  expect(rec.colToSensor).toEqual(COLS);
  await stopBoard(page);
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await page.getByTestId('record-open-' + recId).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  state = await waitFor(page, (s) => s.replay.active && s.replay.metaId === recId && s.replay.firstFrameCodes !== null);
  const replayCodes = state.replay.firstFrameCodes!;
  const replayRaw = rawCodeAt(replayCodes, 12, 8, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  expect(inspector).toContain(String(replayRaw));
  await screenshot(page, 'r3-two-combo1-record-replay');
  await page.getByTestId('activity-records').click();
  await page.getByTestId('record-export-' + recId).click();
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 15_000 });
  const [download] = await Promise.all([
    page.waitForEvent('download', { timeout: 30_000 }),
    page.getByTestId('csv-export-download').click()
  ]);
  const recCsvPath = await saveDownload(download, 'r3_two_combo1_record_86.csv');
  const recCsv = parseCsvFile(recCsvPath);
  expect(recCsv.columns.length).toBe(86);
  const firstIdx = state.replay.firstFrameIndex ?? 0;
  const recRow = recCsv.rows.find((r) => Number(r[0]) === firstIdx) ?? recCsv.rows[0]!;
  expect(Number(recRow[5])).toBeCloseTo(decodeOhmsCode(rawCodeAt(replayCodes, 12, 8, 9)), 2);
  expect(Number(recRow[85])).toBeCloseTo(decodeOhmsCode(rawCodeAt(replayCodes, 12, 11, 10)), 2);
  await page.getByTestId('tab-heatmap').click();
  if (await page.getByTestId('replay-exit').isVisible().catch(() => false)) await page.getByTestId('replay-exit').click();

  // Fixed install stores combo_id + full wiring; reload twice restores it idle with zero START.
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  state = await readDebug(page);
  expect(state.fixedBindings.length).toBe(1);
  expect(state.fixedBindings[0]!.comboId).toBe(C_TEST);
  expect(state.fixedBindings[0]!.rowToSensor).toEqual(ROWS_TEST);
  for (let reload = 1; reload <= 2; reload++) {
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
    await addL1(page);
    await expect(page.getByTestId('binding-summary')).toContainText('测试组合', { timeout: 10_000 });
    await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
    state = await readDebug(page);
    expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
    expect(state.boards[0]!.bindingRows).toEqual(ROWS_TEST);
    expect(state.boards[0]!.fixedInstall).toBe(true);
    expect(state.boards[0]!.state).toBe('idle');
    expect(state.boards[0]!.sim!.starts).toBe(0);
  }
  await screenshot(page, 'r3-two-combo1-fixed-restored');
  expect(errors).toEqual([]);
  writeEvidence('multicombo-two-summary.json', { twoId, recId, C_TEST, C_SECOND, rows: ROWS_TEST, cols: COLS, rawTest, replayRaw, currentCsv: currentCsv.path, recordCsv: recCsvPath, errors });
});

test('Swapped.json: same-name choice keeps R8C9, second combo gives R5C9; fixed survives refresh twice; changed/missing combo requires review', async ({ page }) => {
  test.setTimeout(300_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const swappedId = await importSensorFixture(page, SWAPPED_JSON);
  expect(swappedId).toBe(TWO_ID);
  await page.getByTestId('sensor-select').selectOption(swappedId);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  let state = await readDebug(page);
  expect(state.comboChoice?.choices.map((c) => c.comboName)).toEqual(['第二种接线', '测试组合']);
  // Explicitly choose 第二种接线 -> S1,1 = R5/C9.
  await page.getByTestId('combo-choice-' + C_SECOND).click();
  await expect(page.getByTestId('combo-choice-preview')).toContainText('S1,1→R5/C9');
  await page.getByTestId('combo-choice-confirm').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_SECOND);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_SECOND);
  expect(state.boards[0]!.bindingCols).toEqual(COLS);
  await startAcq(page);
  const paused = await pauseAndRead(page, 12);
  const rawSecond = rawCodeAt(paused.codes, 12, 5, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  const inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R05 / C09');
  expect(inspector).toContain(String(rawSecond));
  await screenshot(page, 'r3-swapped-combo2-s11-r5c9');
  await page.getByTestId('live-pause').click();
  await stopBoard(page);
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  state = await readDebug(page);
  expect(state.fixedBindings[0]!.comboId).toBe(C_SECOND);
  expect(state.fixedBindings[0]!.rowToSensor).toEqual(ROWS_SECOND);
  const fixedStoreAfter = state.fixedStores?.fixed ?? '';
  expect(fixedStoreAfter).toContain(C_SECOND);
  for (let reload = 1; reload <= 2; reload++) {
    await page.reload({ waitUntil: 'domcontentloaded' });
    await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
    await addL1(page);
    await expect(page.getByTestId('binding-summary')).toContainText('第二种接线', { timeout: 10_000 });
    state = await readDebug(page);
    expect(state.boards[0]!.bindingComboId).toBe(C_SECOND);
    expect(state.boards[0]!.bindingRows).toEqual(ROWS_SECOND);
    expect(state.boards[0]!.fixedInstall).toBe(true);
    expect(state.boards[0]!.state).toBe('idle');
    expect(state.boards[0]!.sim!.starts).toBe(0);
    expect(state.boards[0]!.sim!.stops).toBe(0);
  }
  await screenshot(page, 'r3-swapped-fixed-restored');
  // Real combo content change blocks the old fixed recipe with an explicit review.
  expect(await mutateStoredSensorCombo(page, swappedId, C_SECOND, 'rename')).toBe(1);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('reconnect-review-reason')).toContainText('接线组合内容已变化');
  await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.boards[0]!.fixedReview).toBe('fixed.review.comboChanged');
  await screenshot(page, 'r3-combo-changed-review');
  await page.getByTestId('reconnect-cancel').click();
  // Removing the combo entirely also requires review (combo_missing), never auto-applied.
  expect(await mutateStoredSensorCombo(page, swappedId, C_SECOND, 'remove')).toBe(1);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('reconnect-review-reason')).toContainText('接线组合已缺失');
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.fixedReview).toBe('fixed.review.comboMissing');
  await screenshot(page, 'r3-combo-missing-review');
  await page.getByTestId('reconnect-cancel').click();
  expect(errors).toEqual([]);
  writeEvidence('multicombo-swapped-summary.json', { swappedId, C_SECOND, rawSecond, rows: ROWS_SECOND, cols: COLS, errors });
});

test('file order does not change the same named selection: 测试组合 yields R8C9 in both Two.json and Swapped.json', async ({ browser }) => {
  test.setTimeout(240_000);
  const results: Array<Record<string, unknown>> = [];
  for (const file of [TWO_JSON, SWAPPED_JSON]) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
    const page = await context.newPage();
    await openApp(page);
    await addL1(page);
    const id = await importSensorFixture(page, file);
    await page.getByTestId('sensor-select').selectOption(id);
    await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
    await page.getByTestId('combo-choice-' + C_TEST).click();
    await page.getByTestId('combo-choice-confirm').click();
    await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
    await startAcq(page);
    const paused = await pauseAndRead(page, 12);
    const raw = rawCodeAt(paused.codes, 12, 8, 9);
    await clickHeatmapCell(page, 0, 0, 9, 9);
    const inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
    expect(inspector).toContain('R08 / C09');
    expect(inspector).toContain(String(raw));
    const st = await readDebug(page);
    expect(st.boards[0]!.bindingComboId).toBe(C_TEST);
    expect(st.boards[0]!.bindingRows).toEqual(ROWS_TEST);
    await screenshot(page, file === TWO_JSON ? 'r3-order-two-same-choice' : 'r3-order-swapped-same-choice');
    results.push({ file: path.basename(file), comboId: st.boards[0]!.bindingComboId, rows: st.boards[0]!.bindingRows, firstS11: 'R08/C09', raw, rawAtBoardR8C9: rawCodeAt(paused.codes, 12, 8, 9) });
    await stopBoard(page);
    await context.close();
  }
  expect(results[0]!.comboId).toBe(results[1]!.comboId);
  expect(results[0]!.rows).toEqual(results[1]!.rows);
  expect(results[0]!.raw).toBe(results[0]!.rawAtBoardR8C9);
  expect(results[1]!.raw).toBe(results[1]!.rawAtBoardR8C9);
  writeEvidence('multicombo-order-independence-summary.json', { results });
});

test('active session keeps old snapshot; cancel preserves it; confirmed switch updates binding/fixed and applies after restart', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const twoId = await importSensorFixture(page, TWO_JSON);
  await page.getByTestId('sensor-select').selectOption(twoId);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  await page.getByTestId('combo-choice-' + C_TEST).click();
  await page.getByTestId('combo-choice-confirm').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  await startAcq(page);
  const paused = await pauseAndRead(page, 12);
  const oldRaw = rawCodeAt(paused.codes, 12, 8, 9);
  const sidBefore = paused.state.boards[0]!.sid;
  await clickHeatmapCell(page, 0, 0, 9, 9);
  let inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  expect(inspector).toContain(String(oldRaw));
  await page.getByTestId('live-pause').click();
  await page.waitForTimeout(250);
  // Open change-combo while acquiring; cancel must keep everything unchanged.
  await page.getByTestId('sidebar-change-combo').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  let state = await readDebug(page);
  expect(state.comboChoice?.selectedComboId).toBe(C_TEST);
  await page.getByTestId('combo-choice-' + C_SECOND).click();
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_TEST);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sidBefore);
  expect(state.fixedBindings[0]!.comboId).toBe(C_TEST);
  // Confirm switch to 第二种接线 while the old session continues on its frozen snapshot.
  await page.getByTestId('sidebar-change-combo').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  await page.getByTestId('combo-choice-' + C_SECOND).click();
  await page.getByTestId('combo-choice-confirm').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await expect(page.getByTestId('binding-summary')).toContainText('第二种接线');
  await expect(page.getByTestId('binding-pending')).toBeVisible({ timeout: 8_000 });
  await page.waitForTimeout(500);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_SECOND);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_SECOND);
  expect(state.boards[0]!.sessionMappingRows).toEqual(ROWS_TEST);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sidBefore);
  expect(state.fixedBindings[0]!.comboId).toBe(C_SECOND);
  expect(state.fixedBindings[0]!.rowToSensor).toEqual(ROWS_SECOND);
  await screenshot(page, 'r3-active-switch-pending');
  // Old session still displays R08/C09 (live code may advance); restart then uses R05/C09.
  await clickHeatmapCell(page, 0, 0, 9, 9);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  await stopBoard(page);
  await startAcq(page);
  const pausedNew = await pauseAndRead(page, 12);
  const newRaw = rawCodeAt(pausedNew.codes, 12, 5, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R05 / C09');
  expect(inspector).toContain(String(newRaw));
  await expect(page.getByTestId('selected-value')).toContainText('kΩ');
  await screenshot(page, 'r3-active-switch-new-session');
  await page.getByTestId('live-pause').click();
  await stopBoard(page);
  // Reload: fixed record now follows the confirmed second combo (idle, no auto START).
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await addL1(page);
  await expect(page.getByTestId('binding-summary')).toContainText('第二种接线', { timeout: 10_000 });
  state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_SECOND);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_SECOND);
  expect(state.boards[0]!.fixedInstall).toBe(true);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(errors).toEqual([]);
  writeEvidence('multicombo-active-switch-summary.json', { sidBefore, oldRaw, newRaw, bindingComboId: C_SECOND, errors });
});
