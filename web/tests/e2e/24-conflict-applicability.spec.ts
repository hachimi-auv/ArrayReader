// Round-5 conflict applicability E2E: legacy boards cannot widen current board_models; a stale curve_compat
// snapshot cannot override the current revision or erase review conditions. All entry points share the
// same evaluation; idle/active rejection paths are asserted with real state and serial START/STOP counts.
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import {
  FIXTURES, addL1, assessCombos, clickHeatmapCell, dismissConnectPrompt, downloadByClick, importSensorFixture,
  openApp, readDebug, readStoredSensorRaw, saveDownload, screenshot, serialConnect, skipTutorial, startAcq, stopBoard,
  waitFor, writeEvidence, writeStoredSensorRaw,
} from './helpers';

const R5 = path.join(FIXTURES, 'sensor/round5');
const C_TEST = 'combo-22b0b3e5a633435b91715cd0c9b485c1';
const C_SECOND = 'combo-15c174d016ca4996b378aa4ae72de44d';
const SUBSET_ROWS = [2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];

function kindCount(state: any, kind: string): number { return state.serialTraffic.filter((e: any) => e.kind === kind).length; }
function compact(text: string): string { return text.replace(/\s+/g, ' ').trim(); }
function fixturePath(name: string): string { return path.join(R5, name + '.json'); }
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
async function openWiring(page: any): Promise<void> {
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
}
async function waitOutcome(page: any, id: string): Promise<any> {
  const deadline = Date.now() + 6_000;
  let state: any = null;
  while (Date.now() < deadline) {
    state = await readDebug(page);
    if (state.comboChoice && state.comboChoice.open) return state;
    if (state.boards[0] && state.boards[0].bindingSensor === id) return state;
    await page.waitForTimeout(120);
  }
  return state;
}
async function addSimL1(page: any): Promise<void> {
  const beforeState = await readDebug(page);
  const beforeIds = beforeState.boards.map((b) => b.id);
  await page.getByTestId('add-sim').click();
  await page.getByTestId('add-sim-l1').click();
  // Board A may still be acquiring; only the newly added simulator board needs to be idle.
  await waitFor(page, (s) => s.boards.length === beforeIds.length + 1 && s.boards.some((b) => !beforeIds.includes(b.id) && b.state === 'idle'), 15_000);
  for (const id of ['onboarding-cancel', 'reconnect-cancel']) {
    const l = page.getByTestId(id);
    if (await l.isVisible().catch(() => false)) { await l.click(); await expect(l).toHaveCount(0, { timeout: 5_000 }); }
  }
}
/** Import a same-UUID fixture as a new library copy (conflict -> Save as new sample). */
async function importNewCopy(page: any, name: string, existing: string[]): Promise<string> {
  const [fc] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('sensor-import').click()]);
  await fc.setFiles(fixturePath(name));
  await expect(page.getByTestId('sensor-import-dialog')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('sensor-import-new')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('sensor-import-new').click();
  await expect(page.getByTestId('sensor-import-dialog')).toHaveCount(0, { timeout: 10_000 });
  const state = await readDebug(page);
  const added = state.localSensors.filter((x) => !existing.includes(x));
  expect(added.length).toBe(1);
  return added[0]!;
}

test('Allowed / LegacyAlias / AliasAgree / MultiAllowedAliases remain usable on L1: bind, Start sends START=1, frames arrive', async ({ browser }) => {
  test.setTimeout(300_000);
  const results: any[] = [];
  const allErrors: string[] = [];
  for (const name of ['Allowed', 'LegacyAlias', 'AliasAgree', 'MultiAllowedAliases']) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openSerial(page);
      const id = await importSensorFixture(page, fixturePath(name));
      let state = await readDebug(page);
      const startsBefore = kindCount(state, 'START');
      const stopsBefore = kindCount(state, 'STOP');
      await page.getByTestId('sensor-select').selectOption(id);
      state = await waitOutcome(page, id);
      expect(state.comboChoice && state.comboChoice.open, name + ' should not open a dialog').toBeFalsy();
      expect(state.boards[0]!.bindingSensor, name).toBe(id);
      expect(state.boards[0]!.bindingComboId, name).toBe(C_TEST);
      expect(state.boards[0]!.bindingCompatLevel, name).toBe('allowed');
      await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
      await startAcq(page);
      state = await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 8, 15_000);
      await page.waitForTimeout(180);
      state = await readDebug(page);
      expect(kindCount(state, 'START') - startsBefore, name + ' START delta').toBe(1);
      expect(kindCount(state, 'STOP') - stopsBefore, name + ' STOP delta').toBe(0);
      expect(state.boards[0]!.state, name).toBe('acquiring');
      expect(Number(state.boards[0]!.framesReceived), name).toBeGreaterThanOrEqual(8);
      await screenshot(page, 'r5-allowed-' + name + '-acquiring');
      await stopBoard(page);
      await page.waitForTimeout(250);
      state = await readDebug(page);
      expect(state.boards[0]!.state, name).toBe('idle');
      expect(kindCount(state, 'STOP') - stopsBefore, name + ' stop after acquisition').toBe(1);
      results.push({ fixture: name, bound: id, comboId: C_TEST, compatLevel: 'allowed', startDelta: 1, frames: Number(state.boards[0]!.framesReceived), errors });
    } finally {
      allErrors.push(...errors);
      await context.close();
    }
  }
  await expect(allErrors).toEqual([]);
  writeEvidence('r5-allowed-fixtures-summary.json', { results, errors: allErrors });
});

test('AliasConflict on L1: blocked everywhere (board_models vs legacy boards conflict), exportable/viewable, no START; only explicit board-only resistance starts', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, fixturePath('AliasConflict'));
  // Library: blocked disposition with both conflicting sources, but still viewable/exportable.
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-tab-combos').click();
  const compat = page.getByTestId('sensor-compat-' + C_TEST);
  await expect(compat).toContainText('阻止');
  await expect(compat).toContainText('other_12x12');
  await expect(compat).toContainText('l1_v1_mini');
  await expect(compat).toContainText('board_models');
  await expect(compat).toContainText('冲突');
  await screenshot(page, 'r5-aliasconflict-library-blocked');
  const dl = await downloadByClick(page, '[data-testid="library-sensor-export"]', { timeout: 20_000 });
  const exportedPath = await saveDownload(dl, 'r5_aliasconflict_export.json');
  const exported = JSON.parse(fs.readFileSync(exportedPath, 'utf8'));
  expect(exported.device.combos[0].compatibility).toEqual({ board_models: ['other_12x12'], boards: ['l1_v1_mini'] });
  await backToHeatmap(page);
  const boardId = (await readDebug(page)).boards[0]!.id;
  let state = await readDebug(page);
  const startsBefore = kindCount(state, 'START');
  const stopsBefore = kindCount(state, 'STOP');
  // Sidebar selection -> blocked dialog with conflict source and reselect/raw guidance; no binding, no traffic.
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  const dialogText = compact(await page.getByTestId('combo-choice-dialog').innerText());
  for (const token of ['没有可用接线', 'board_models', '旧字段 boards', '来源冲突', 'other_12x12', 'l1_v1_mini', '改选与当前板型适配', '仅板端电阻', '处理方式：阻止', '当前板型：1（L1 V1-mini）']) {
    expect(dialogText, 'dialog should explain: ' + token).toContain(token);
  }
  await screenshot(page, 'r5-aliasconflict-dialog');
  await expect(page.getByTestId('combo-choice-' + C_TEST)).toBeDisabled();
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  state = await readDebug(page);
  expect(state.comboChoice?.kind).toBe('blocked');
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(kindCount(state, 'START')).toBe(startsBefore);
  expect(kindCount(state, 'STOP')).toBe(stopsBefore);
  const scan = await assessCombos(page, boardId, id);
  expect(scan.choices[0].applicability.level).toBe('blocked');
  expect(scan.choices[0].applicability.issues.map((i: any) => i.code)).toEqual(['board_model_mismatch', 'board_model_conflict']);
  expect(scan.choices[0].applicability.boardModelSources.map((s: any) => [s.source, s.match])).toEqual([
    ['combo.board_models', 'excluded'], ['combo.boards', 'allowed']
  ]);
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await expect(page.getByTestId('sensor-select')).toHaveValue('');
  await expect(page.getByTestId('sidebar-compat-note')).toContainText('other_12x12');
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  // Library Apply entry is blocked too (forced confirm click cannot bind).
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-apply-board').selectOption(boardId);
  await page.getByTestId('sensor-apply').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  await page.getByTestId('combo-choice-confirm').evaluate((el) => (el as HTMLElement).click());
  await page.waitForTimeout(150);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await page.getByTestId('sensor-apply').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  await page.getByTestId('combo-choice-raw').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  state = await waitFor(page, (s) => s.boards[0]!.rawMode === true, 8_000);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.rawMode).toBe(true);
  expect(kindCount(state, 'START')).toBe(startsBefore);
  await backToHeatmap(page);
  await expect(page.getByTestId('raw-summary')).toContainText('12×12 板端坐标');
  await startAcq(page);
  state = await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 8, 12_000);
  await page.waitForTimeout(200);
  state = await readDebug(page);
  expect(kindCount(state, 'START')).toBe(startsBefore + 1);
  expect(kindCount(state, 'STOP')).toBe(stopsBefore);
  await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();
  await expect(page.getByTestId('heatmap-valid')).toContainText('144/144');
  await screenshot(page, 'r5-aliasconflict-explicit-raw');
  await stopBoard(page);
  state = await readDebug(page);
  expect(state.fixedBindings.length).toBe(0);
  expect(errors).toEqual([]);
  writeEvidence('r5-aliasconflict-summary.json', { id, idleStartDelta: 0, idleStopDelta: 0, rawStartTotal: kindCount(state, 'START'), startsBefore, exportedCompat: exported.device.combos[0].compatibility, errors });
});

test('StaleCurve on L1: current revision exclusion wins over allowing curve_compat snapshot; blocked, no START; explicit raw works', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, fixturePath('StaleCurve'));
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-tab-combos').click();
  const compat = page.getByTestId('sensor-compat-' + C_TEST);
  await expect(compat).toContainText('阻止');
  await expect(compat).toContainText('other_12x12');
  await expect(compat).toContainText('curve_compat');
  await expect(compat).toContainText('当前修订');
  await expect(compat).toContainText('冲突');
  await screenshot(page, 'r5-stalecurve-library-blocked');
  await backToHeatmap(page);
  const boardId = (await readDebug(page)).boards[0]!.id;
  let state = await readDebug(page);
  const startsBefore = kindCount(state, 'START');
  const stopsBefore = kindCount(state, 'STOP');
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  const dialogText = compact(await page.getByTestId('combo-choice-dialog').innerText());
  for (const token of ['没有可用接线', '当前修订 compat', 'curve_compat 快照', '来源冲突', 'other_12x12', '当前板型：1（L1 V1-mini）', '改选与当前板型适配', '仅板端电阻', '处理方式：阻止']) {
    expect(dialogText, 'dialog should explain: ' + token).toContain(token);
  }
  await screenshot(page, 'r5-stalecurve-dialog');
  await expect(page.getByTestId('combo-choice-' + C_TEST)).toBeDisabled();
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  state = await readDebug(page);
  expect(state.comboChoice?.kind).toBe('blocked');
  const scan = await assessCombos(page, boardId, id);
  expect(scan.choices[0].applicability.level).toBe('blocked');
  expect(scan.choices[0].applicability.issues.map((i: any) => i.code)).toEqual(['curve_board_mismatch', 'curve_board_conflict']);
  expect(scan.choices[0].applicability.boardModelSources.map((s: any) => [s.source, s.match])).toEqual([
    ['combo.board_models', 'allowed'], ['revision.board_models', 'excluded'], ['curve_compat.board_models', 'allowed']
  ]);
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(kindCount(state, 'START')).toBe(startsBefore);
  expect(kindCount(state, 'STOP')).toBe(stopsBefore);
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  // Library Apply -> blocked dialog -> explicit raw only.
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-apply-board').selectOption(boardId);
  await page.getByTestId('sensor-apply').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('combo-choice-raw').click();
  state = await waitFor(page, (s) => s.boards[0]!.rawMode === true, 8_000);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(kindCount(state, 'START')).toBe(startsBefore);
  await backToHeatmap(page);
  await startAcq(page);
  await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 8, 12_000);
  await page.waitForTimeout(200);
  state = await readDebug(page);
  expect(kindCount(state, 'START')).toBe(startsBefore + 1);
  expect(await page.getByTestId('heatmap-raw-mode').isVisible()).toBe(true);
  await screenshot(page, 'r5-stalecurve-explicit-raw');
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('r5-stalecurve-summary.json', { id, idleStartDelta: 0, idleStopDelta: 0, rawStartTotal: kindCount(state, 'START'), startsBefore, errors });
});

test('MixedAliasConflict / AllBlockedConflict chooser and wiring preset cannot re-enable a blocked combo', async ({ browser }) => {
  test.setTimeout(300_000);
  const results: any[] = [];
  const allErrors: string[] = [];
  for (const name of ['MixedAliasConflict', 'AllBlockedConflict']) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openSerial(page);
      const id = await importSensorFixture(page, fixturePath(name));
      const boardId = (await readDebug(page)).boards[0]!.id;
      const scan = await assessCombos(page, boardId, id);
      if (name === 'MixedAliasConflict') {
        expect(scan.choices.map((c: any) => [c.comboId, c.applicability.level])).toEqual([[C_SECOND, 'blocked'], [C_TEST, 'allowed']]);
        // Single usable allowed candidate auto-binds even though the blocked candidate is first in the array.
        await page.getByTestId('sensor-select').selectOption(id);
        let state = await waitOutcome(page, id);
        expect(state.comboChoice && state.comboChoice.open).toBeFalsy();
        expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
        expect(state.boards[0]!.bindingCompatLevel).toBe('allowed');
        // Change-combo chooser: blocked card first, unselectable even via forced DOM click; cancel keeps binding.
        await page.getByTestId('sidebar-change-combo').click();
        await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
        state = await readDebug(page);
        expect(state.comboChoice?.kind).toBe('mixed');
        expect(state.comboChoice?.selectedComboId).toBe(C_TEST);
        await expect(page.getByTestId('combo-choice-' + C_SECOND)).toBeDisabled();
        await expect(page.getByTestId('combo-choice-' + C_SECOND)).toContainText('冲突');
        await page.getByTestId('combo-choice-' + C_SECOND).evaluate((el) => (el as HTMLElement).click());
        await page.waitForTimeout(120);
        state = await readDebug(page);
        expect(state.comboChoice?.selectedComboId).toBe(C_TEST);
        await screenshot(page, 'r5-mixed-conflict-chooser');
        await page.getByTestId('combo-choice-cancel').click();
        state = await readDebug(page);
        expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
        await startAcq(page);
        state = await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 8, 12_000);
        await page.getByTestId('live-pause').click();
        await page.waitForTimeout(200);
        await clickHeatmapCell(page, 0, 0, 9, 9);
        expect(compact(await page.getByTestId('heatmap-inspector').innerText())).toContain('R08 / C09');
        await screenshot(page, 'r5-mixed-conflict-allowed-r8c9');
        await stopBoard(page);
        results.push({ fixture: name, levels: scan.choices.map((c: any) => c.applicability.level), binding: C_TEST, errors });
      } else {
        expect(scan.choices.map((c: any) => c.applicability.level)).toEqual(['blocked', 'blocked']);
        const before = await readDebug(page);
        const startsBefore = kindCount(before, 'START');
        await page.getByTestId('sensor-select').selectOption(id);
        await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
        await expect(page.getByTestId('combo-choice-' + C_TEST)).toBeDisabled();
        await expect(page.getByTestId('combo-choice-' + C_SECOND)).toBeDisabled();
        await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
        await screenshot(page, 'r5-allblocked-conflict-chooser');
        let state = await readDebug(page);
        expect(state.comboChoice?.kind).toBe('blocked');
        await page.getByTestId('combo-choice-cancel').click();
        state = await readDebug(page);
        expect(state.boards[0]!.bindingSensor).toBeNull();
        expect(state.fixedBindings.length).toBe(0);
        expect(kindCount(state, 'START')).toBe(startsBefore);
        expect(kindCount(state, 'STOP')).toBe(0);
        await expect(page.getByTestId('start-acq')).toBeDisabled();
        results.push({ fixture: name, levels: scan.choices.map((c: any) => c.applicability.level), idleStartDelta: 0, errors });
      }
    } finally {
      allErrors.push(...errors);
      await context.close();
    }
  }
  // Wiring preset entry: same declared rows as subset9x9 must still be refused for AliasConflict.
  {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openApp(page);
      await addL1(page);
      const id = await importSensorFixture(page, fixturePath('AliasConflict'));
      const rec = await readStoredSensorRaw(page, id);
      const snap = rec.device.combos[0].wiring.snapshot;
      snap.row_to_sensor = SUBSET_ROWS;
      snap.mapping_complete = true;
      await writeStoredSensorRaw(page, rec);
      await page.reload({ waitUntil: 'domcontentloaded' });
      await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
      await addL1(page);
      await openWiring(page);
      await page.getByTestId('wiring-sensor-select').selectOption(id);
      await page.getByTestId('wiring-preset-select').selectOption('subset9x9');
      await page.getByTestId('wiring-preset-load').click();
      const notice = page.getByTestId('wiring-compat-notice');
      await expect(notice).toBeVisible({ timeout: 5_000 });
      for (const token of ['阻止', 'other_12x12', 'l1_v1_mini', '来源冲突', '旧字段 boards', '改选与当前板型适配', '仅板端电阻']) {
        await expect(notice, 'wiring notice should explain: ' + token).toContainText(token);
      }
      await expect(page.getByTestId('wiring-apply')).toBeDisabled();
      await screenshot(page, 'r5-wiring-preset-conflict-blocked');
      let state = await readDebug(page);
      expect(state.boards[0]!.bindingSensor).toBeNull();
      await page.getByTestId('wiring-apply').evaluate((el) => (el as HTMLElement).click());
      await page.waitForTimeout(220);
      state = await readDebug(page);
      expect(state.boards[0]!.bindingSensor).toBeNull();
      expect(await page.getByTestId('wiring-apply-dialog').count()).toBe(0);
      results.push({ fixture: 'AliasConflict', entry: 'wiring-preset subset9x9', applyDisabled: true, noBinding: true, errors });
    } finally {
      allErrors.push(...errors);
      await context.close();
    }
  }
  await expect(allErrors).toEqual([]);
  writeEvidence('r5-mixed-and-preset-summary.json', { results, errors: allErrors });
});

test('Fixture matrix: key-order/reverse/empty/agree variants keep strict verdicts; blocked no binding/START, allowed start, review requires ack', async ({ browser }) => {
  test.setTimeout(540_000);
  const cases: Array<{ name: string; kind: 'blocked' | 'review' | 'confirm' | 'allowed'; codes?: string[] }> = [
    { name: 'AliasConflictReordered', kind: 'blocked', codes: ['board_model_mismatch', 'board_model_conflict'] },
    { name: 'AliasConflictReverse', kind: 'blocked', codes: ['board_model_mismatch', 'board_model_conflict'] },
    { name: 'LegacyExcludesCurrent', kind: 'blocked', codes: ['board_model_mismatch'] },
    { name: 'AliasBothExclude', kind: 'blocked', codes: ['board_model_mismatch'] },
    { name: 'StaleCurveReordered', kind: 'blocked', codes: ['curve_board_mismatch', 'curve_board_conflict'] },
    { name: 'CurveSnapshotReverseBlock', kind: 'blocked', codes: ['curve_board_mismatch', 'curve_board_conflict'] },
    { name: 'CurveSnapshotOnlyBlock', kind: 'blocked', codes: ['curve_board_mismatch'] },
    { name: 'CurveBothExcludeBlock', kind: 'blocked', codes: ['curve_board_mismatch'] },
    { name: 'WrongModel', kind: 'blocked', codes: ['board_model_mismatch'] },
    { name: 'RevisionBlock', kind: 'blocked', codes: ['curve_board_mismatch'] },
    { name: 'CurveReviewNotErased', kind: 'review', codes: ['curve_direction_mismatch', 'curve_wiring_changed'] },
    { name: 'CurveSnapshotReview', kind: 'review', codes: ['curve_direction_mismatch'] },
    { name: 'Unconfirmed', kind: 'confirm' },
    { name: 'EmptyCompatAllowed', kind: 'allowed' },
    { name: 'MultiAllowedAliases', kind: 'allowed' },
    { name: 'CurveSnapshotEmptyAllowed', kind: 'allowed' },
    { name: 'CurveSnapshotAgreeAllowed', kind: 'allowed' },
    { name: 'SwipeConfirmed', kind: 'allowed' },
  ];
  const results: any[] = [];
  const allErrors: string[] = [];
  for (const c of cases) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openSerial(page);
      const id = await importSensorFixture(page, fixturePath(c.name));
      const boardId = (await readDebug(page)).boards[0]!.id;
      const scan = await assessCombos(page, boardId, id);
      const app = scan.choices[0].applicability;
      const before = await readDebug(page);
      const startsBefore = kindCount(before, 'START');
      const stopsBefore = kindCount(before, 'STOP');
      expect(app.level, c.name + ' pre-scan level').toBe(c.kind === 'confirm' ? 'review' : c.kind);
      if (c.codes) expect(app.issues.map((i: any) => i.code), c.name + ' issue codes').toEqual(c.codes);
      await page.getByTestId('sensor-select').selectOption(id);
      if (c.kind === 'allowed') {
        let state = await waitOutcome(page, id);
        expect(state.comboChoice && state.comboChoice.open, c.name + ' no dialog').toBeFalsy();
        expect(state.boards[0]!.bindingSensor, c.name).toBe(id);
        expect(state.boards[0]!.bindingComboId, c.name).toBe(C_TEST);
        expect(state.boards[0]!.bindingCompatLevel, c.name).toBe('allowed');
        await startAcq(page);
        state = await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 8, 15_000);
        await page.waitForTimeout(150);
        state = await readDebug(page);
        expect(kindCount(state, 'START') - startsBefore, c.name + ' START delta').toBe(1);
        expect(kindCount(state, 'STOP') - stopsBefore, c.name + ' STOP delta').toBe(0);
        await screenshot(page, 'r5-matrix-' + c.name + '-acquiring');
        await stopBoard(page);
        results.push({ fixture: c.name, kind: 'allowed', bound: true, startDelta: 1, errors });
      } else {
        await expect(page.getByTestId('combo-choice-dialog'), c.name + ' dialog').toBeVisible({ timeout: 8_000 });
        let state = await readDebug(page);
        expect(state.comboChoice?.kind, c.name + ' dialog kind').toBe(c.kind);
        expect(state.boards[0]!.bindingSensor, c.name + ' no binding').toBeNull();
        expect(state.fixedBindings.length, c.name + ' no fixed').toBe(0);
        expect(kindCount(state, 'START'), c.name + ' START delta 0').toBe(startsBefore);
        expect(kindCount(state, 'STOP'), c.name + ' STOP delta 0').toBe(stopsBefore);
        if (c.kind === 'blocked') await expect(page.getByTestId('combo-choice-' + C_TEST), c.name + ' card disabled').toBeDisabled();
        await expect(page.getByTestId('combo-choice-confirm'), c.name + ' confirm disabled').toBeDisabled();
        await screenshot(page, 'r5-matrix-' + c.name + '-dialog');
        await page.getByTestId('combo-choice-cancel').click();
        await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
        state = await readDebug(page);
        expect(state.boards[0]!.bindingSensor, c.name + ' still unbound').toBeNull();
        expect(kindCount(state, 'START'), c.name + ' START still 0').toBe(startsBefore);
        expect(kindCount(state, 'STOP'), c.name + ' STOP still 0').toBe(stopsBefore);
        if (c.kind === 'review') {
          // Review conditions survive (not downgraded to allowed): explicit ack then Start sends exactly one START.
          await page.getByTestId('sensor-select').selectOption(id);
          await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
          await page.getByTestId('combo-choice-' + C_TEST).click();
          await expect(page.getByTestId('combo-choice-ack')).toBeVisible();
          await page.getByTestId('combo-choice-ack').check();
          await page.getByTestId('combo-choice-confirm').click();
          await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
          state = await readDebug(page);
          expect(state.boards[0]!.bindingComboId, c.name + ' bound after ack').toBe(C_TEST);
          expect(state.boards[0]!.bindingCompatLevel, c.name).toBe('review');
          expect(state.boards[0]!.bindingCompatAcknowledged, c.name).toBe(true);
          expect(state.fixedBindings.length, c.name + ' review not fixed').toBe(0);
          await startAcq(page);
          state = await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 8, 15_000);
          await page.waitForTimeout(150);
          state = await readDebug(page);
          expect(kindCount(state, 'START') - startsBefore, c.name + ' ack START delta').toBe(1);
          await screenshot(page, 'r5-matrix-' + c.name + '-ack-started');
          await stopBoard(page);
        }
        results.push({ fixture: c.name, kind: c.kind, codes: app.issues.map((i: any) => i.code), startDelta: 0, errors });
      }
    } finally {
      allErrors.push(...errors);
      await context.close();
    }
  }
  await expect(allErrors).toEqual([]);
  writeEvidence('r5-fixture-matrix-summary.json', { results, errors: allErrors });
});

test('Active session + recording + second board: AliasConflict/StaleCurve attempts are refused; sid, recording, binding and board A untouched; extra START/STOP=0', async ({ page }) => {
  test.setTimeout(300_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const allowedId = await importSensorFixture(page, fixturePath('Allowed'));
  await backToHeatmap(page);
  await page.getByTestId('sensor-select').selectOption(allowedId);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  await startAcq(page);
  await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 12, 12_000);
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  let state = await waitFor(page, (s) => { const r = s.recordings.find((x) => x.status === 'recording'); return Boolean(r && Number(r.frameCount) >= 15); }, 15_000);
  const aId = state.boards[0]!.id;
  const aSid0 = state.boards[0]!.sid!;
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const starts0 = kindCount(state, 'START');
  const stops0 = kindCount(state, 'STOP');
  const frames0 = Number(state.recordings.find((r) => r.id === recId)!.frameCount);
  // 1) Import AliasConflict as a new copy and try to apply it on the ACTIVE board A (library + sidebar).
  await openLibrary(page);
  const conflictId = await importNewCopy(page, 'AliasConflict', state.localSensors);
  await page.getByTestId('sensor-item-' + conflictId).click();
  await page.getByTestId('sensor-apply-board').selectOption(aId);
  await page.getByTestId('sensor-apply').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('board_models');
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('旧字段 boards');
  await screenshot(page, 'r5-active-aliasconflict-blocked');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await backToHeatmap(page);
  await page.getByTestId('sensor-select').selectOption(conflictId);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('来源冲突');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  // 2) Add a second (simulator) board B and attempt StaleCurve + AliasConflict on it; board A must stay untouched.
  await addSimL1(page);
  state = await readDebug(page);
  const bId = state.boards.find((b) => b.id !== aId)!.id;
  await page.getByTestId('board-card-' + bId).click();
  await openLibrary(page);
  const staleId = await importNewCopy(page, 'StaleCurve', state.localSensors);
  await page.getByTestId('sensor-item-' + staleId).click();
  await page.getByTestId('sensor-apply-board').selectOption(bId);
  await page.getByTestId('sensor-apply').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('curve_compat');
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('来源冲突');
  await screenshot(page, 'r5-active-stalecurve-blocked-b');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await backToHeatmap(page);
  await page.getByTestId('sensor-select').selectOption(staleId);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('处理方式：阻止');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await page.getByTestId('sensor-select').selectOption(conflictId);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await page.waitForTimeout(800);
  state = await readDebug(page);
  const a = state.boards.find((b) => b.id === aId)!;
  const b = state.boards.find((b) => b.id === bId)!;
  const recNow = state.recordings.find((r) => r.id === recId)!;
  expect(a.state).toBe('acquiring');
  expect(a.sid).toBe(aSid0);
  expect(a.bindingComboId).toBe(C_TEST);
  expect(a.bindingCompatLevel).toBe('allowed');
  expect(state.activeRecordingId ?? state.recordings.find((r) => r.status === 'recording')?.id).toBe(recId);
  expect(recNow.status).toBe('recording');
  expect(Number(recNow.frameCount)).toBeGreaterThan(frames0);
  expect(kindCount(state, 'START')).toBe(starts0);
  expect(kindCount(state, 'STOP')).toBe(stops0);
  expect(state.serialTraffic.some((e) => e.kind === 'STOP')).toBe(false);
  expect(b.state).toBe('idle');
  expect(b.bindingSensor).toBeNull();
  expect(b.rawMode).toBe(false);
  expect(state.fixedBindings.length).toBe(0);
  await screenshot(page, 'r5-active-session-and-board-intact');
  // Clean up: stop recording, stop board A.
  await page.getByTestId('board-card-' + aId).click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-later').click();
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('r5-active-session-summary.json', { allowedId, conflictId, staleId, aId, bId, sid: aSid0, recordingId: recId, startsBefore: starts0, startsAfter: kindCount(state, 'START'), stopsBefore: stops0, stopsAfter: kindCount(state, 'STOP'), recFramesBefore: frames0, recFramesAfter: Number(recNow.frameCount), boardB: { state: b.state, binding: b.bindingSensor, rawMode: b.rawMode }, errors });
});

test('English conflict guidance and SwipeAndWrong board-block priority (not a confirm dialog)', async ({ browser }) => {
  test.setTimeout(240_000);
  const allErrors: string[] = [];
  // --- English AliasConflict: library + dialog explain the conflicting sources and how to reselect.
  {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openSerial(page);
      await page.keyboard.press('Control+Comma');
      await expect(page.getByTestId('settings-dialog')).toBeVisible({ timeout: 5_000 });
      await page.getByTestId('settings-language').selectOption('en');
      await page.getByTestId('settings-close').click();
      await expect(page.locator('html')).toHaveAttribute('lang', 'en');
      const id = await importSensorFixture(page, fixturePath('AliasConflict'));
      await openLibrary(page);
      await page.getByTestId('sensor-item-' + id).click();
      await page.getByTestId('sensor-tab-combos').click();
      const compat = page.getByTestId('sensor-compat-' + C_TEST);
      for (const token of ['Blocked', 'Board-model restriction sources conflict', 'board_models', 'legacy boards', 'conflict', 'compatible with this board', 'board-only resistance']) {
        await expect(compat, 'EN library compat should contain: ' + token).toContainText(token);
      }
      await backToHeatmap(page);
      await page.getByTestId('sensor-select').selectOption(id);
      await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
      const dialogText = compact(await page.getByTestId('combo-choice-dialog').innerText());
      for (const token of ['Board-model restriction sources conflict', 'board_models', 'legacy boards', 'Choose a wiring combo compatible with this board', 'Board-only resistance', 'Blocked']) {
        expect(dialogText, 'EN dialog should explain: ' + token).toContain(token);
      }
      await screenshot(page, 'r5-aliasconflict-en-dialog');
      let state = await readDebug(page);
      const starts = kindCount(state, 'START');
      await page.getByTestId('combo-choice-cancel').click();
      state = await readDebug(page);
      expect(state.boards[0]!.bindingSensor).toBeNull();
      expect(state.fixedBindings.length).toBe(0);
      expect(kindCount(state, 'START')).toBe(starts);
      await expect(page.getByTestId('start-acq')).toBeDisabled();
      allErrors.push(...errors);
    } finally { await context.close(); }
  }
  // --- SwipeAndWrong: board-model block wins over the unconfirmed swipe gate (must not open the confirm dialog).
  {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openSerial(page);
      const id = await importSensorFixture(page, fixturePath('SwipeAndWrong'));
      let state = await readDebug(page);
      const startsBefore = kindCount(state, 'START');
      await page.getByTestId('sensor-select').selectOption(id);
      await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
      state = await readDebug(page);
      expect(state.comboChoice?.kind).toBe('blocked');
      expect(state.comboChoice?.kind).not.toBe('confirm');
      await expect(page.getByTestId('combo-choice-' + C_TEST)).toBeDisabled();
      await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
      const dialogText = compact(await page.getByTestId('combo-choice-dialog').innerText());
      expect(dialogText).toContain('没有可用接线');
      expect(dialogText).toContain('other_12x12');
      expect(dialogText).toContain('wiring.source=swipe');
      await screenshot(page, 'r5-swipeandwrong-blocked-dialog');
      const scan = await assessCombos(page, state.boards[0]!.id, id);
      const codes = scan.choices[0].applicability.issues.map((i: any) => i.code);
      expect(codes).toContain('board_model_mismatch');
      expect(codes).toContain('wiring_unconfirmed');
      await page.getByTestId('combo-choice-cancel').click();
      {
        state = await readDebug(page);
        expect(state.boards[0]!.bindingSensor).toBeNull();
        expect(state.fixedBindings.length).toBe(0);
        expect(kindCount(state, 'START')).toBe(startsBefore);
        expect(kindCount(state, 'STOP')).toBe(0);
        await expect(page.getByTestId('start-acq')).toBeDisabled();
      }
      allErrors.push(...errors);
    } finally { await context.close(); }
  }
  await expect(allErrors).toEqual([]);
  writeEvidence('r5-en-guidance-swipe-priority-summary.json', { englishConflictExplained: true, swipeAndWrongKind: 'blocked', errors: allErrors });
});

