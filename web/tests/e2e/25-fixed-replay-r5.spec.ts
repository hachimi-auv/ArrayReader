// Round-5 fixed/reconnect/replay E2E: valid fixed installs keep working; frozen AliasConflict/StaleCurve
// recipes require review and never auto-apply; saved recordings keep their frozen R8/C9 snapshot when the
// library combo later becomes conflicting.
import { test, expect } from '@playwright/test';
import path from 'node:path';
import {
  FIXTURES, addL1, assessCombos, clickHeatmapCell, connectL1NoDismiss, debugFingerprint, importSensorFixture, openApp,
  readDebug, readLocal, readStoredSensorRaw, screenshot, startAcq, stopBoard, waitFor, writeEvidence, writeLocal,
  writeStoredSensorRaw,
} from './helpers';

const R5 = path.join(FIXTURES, 'sensor/round5');
const C_TEST = 'combo-22b0b3e5a633435b91715cd0c9b485c1';
const FIXED_KEY = 'arrayreader.web.v2.fixedBindings';
function compact(text: string): string { return text.replace(/\s+/g, ' ').trim(); }
function fixturePath(name: string): string { return path.join(R5, name + '.json'); }
const ALIAS_CONFLICT = { board_models: ['other_12x12'], boards: ['l1_v1_mini'] };
const STALE_CURVE_COMBO = { board_models: ['1'], curve_compat: { board_models: ['1'] } };
const STALE_CURVE_REVISION = { board_models: ['other_12x12'] };

async function setFixedCombo(page: any, id: string, compatibility: unknown): Promise<void> {
  const rec = await readStoredSensorRaw(page, id);
  rec.device.combos[0].compatibility = compatibility;
  await writeStoredSensorRaw(page, rec);
}
async function setFixedStaleCurve(page: any, id: string): Promise<void> {
  const rec = await readStoredSensorRaw(page, id);
  rec.device.combos[0].compatibility = STALE_CURVE_COMBO;
  rec.device.revisions[0].compat = STALE_CURVE_REVISION;
  await writeStoredSensorRaw(page, rec);
}
/** Mutate the frozen recipe itself (same conflict as the library) and recompute its stored fingerprints. */
async function mutateFrozenBinding(page: any, binding: any, kind: 'alias' | 'stale'): Promise<void> {
  if (kind === 'alias') binding.sensorDevice.combos[0].compatibility = ALIAS_CONFLICT;
  else {
    binding.sensorDevice.combos[0].compatibility = STALE_CURVE_COMBO;
    binding.sensorDevice.revisions[0].compat = STALE_CURVE_REVISION;
  }
  binding.comboFingerprint = await debugFingerprint(page, 'combo', binding.sensorDevice.combos[0]);
  binding.mappingFingerprint = await debugFingerprint(page, 'binding', binding);
}
async function expectFixedCompatBlockedReview(page: any, key: string, label: string): Promise<any> {
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  const dialogText = compact(await page.getByTestId('reconnect-dialog').innerText());
  expect(dialogText).toContain('明确排除了当前板型');
  await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
  const state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.boards[0]!.sim!.stops).toBe(0);
  expect(state.fixedReview[key]).toBe('fixed.review.compatBlocked');
  await expect(page.getByTestId('fixed-review-note')).toContainText('固定安装待复核');
  await screenshot(page, label);
  return { state, dialogText };
}

test('valid fixed installs on AliasAgree / MultiAllowedAliases / LegacyAlias still auto-restore idle without START', async ({ browser }) => {
  test.setTimeout(300_000);
  const results: any[] = [];
  const allErrors: string[] = [];
  for (const name of ['AliasAgree', 'MultiAllowedAliases', 'LegacyAlias']) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openApp(page);
      await addL1(page);
      const id = await importSensorFixture(page, fixturePath(name));
      await page.getByTestId('sensor-select').selectOption(id);
      await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
      await page.getByTestId('fixed-toggle').check();
      await expect(page.getByTestId('fixed-toggle')).toBeChecked();
      let state = await readDebug(page);
      expect(state.fixedBindings.length, name + ' fixed stored').toBe(1);
      const key = state.fixedBindings[0]!.key;
      await page.reload({ waitUntil: 'domcontentloaded' });
      await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
      await connectL1NoDismiss(page);
      state = await waitFor(page, (s) => Boolean(s.boards[0] && s.boards[0].bindingSensor === id && s.boards[0].fixedInstall), 10_000);
      await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
      await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
      expect(state.boards[0]!.bindingComboId, name).toBe(C_TEST);
      expect(state.boards[0]!.bindingCompatLevel, name).toBe('allowed');
      expect(state.boards[0]!.state, name).toBe('idle');
      expect(state.boards[0]!.sim!.starts, name + ' auto START').toBe(0);
      expect(state.fixedBindings[0]!.key, name).toBe(key);
      await expect(page.getByTestId('start-acq')).toBeEnabled();
      await screenshot(page, 'r5-fixed-valid-' + name);
      results.push({ fixture: name, restored: true, autoStart: 0, fixedKey: key, errors });
    } finally {
      allErrors.push(...errors);
      await context.close();
    }
  }
  await expect(allErrors).toEqual([]);
  writeEvidence('r5-fixed-valid-summary.json', { results, errors: allErrors });
});

test('frozen AliasConflict recipe: not auto-restored, Keep disabled, review compatBlocked, no START; explicit board-only resistance then starts once', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, fixturePath('AliasAgree'));
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  let state = await readDebug(page);
  expect(state.fixedBindings.length).toBe(1);
  const key = state.fixedBindings[0]!.key;
  await setFixedCombo(page, id, ALIAS_CONFLICT);
  const stored = JSON.parse((await readLocal(page, FIXED_KEY))!) as any;
  const recipe = stored.recipes[key];
  await mutateFrozenBinding(page, recipe.binding, 'alias');
  recipe.bindingFingerprint = recipe.binding.mappingFingerprint;
  await writeLocal(page, FIXED_KEY, JSON.stringify(stored));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  const first = await expectFixedCompatBlockedReview(page, key, 'r5-fixed-aliasconflict-review');
  await page.getByTestId('reconnect-cancel').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  state = await readDebug(page);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  // Reload and explicitly choose board-only resistance -> one START, no inherited wiring.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('reconnect-raw').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  state = await waitFor(page, (s) => s.boards[0]!.rawMode === true, 8_000);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(0);
  expect(state.boards[0]!.sim!.starts).toBe(0);
  await expect(page.getByTestId('raw-summary')).toContainText('12×12 板端坐标');
  await startAcq(page);
  await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 8, 12_000);
  await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();
  await screenshot(page, 'r5-fixed-aliasconflict-explicit-raw');
  state = await readDebug(page);
  expect(state.boards[0]!.sim!.starts).toBe(1);
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('r5-fixed-aliasconflict-summary.json', { key, reviewReason: 'fixed.review.compatBlocked', autoStart: 0, rawStart: 1, dialogText: first.dialogText.slice(0, 360), errors });
});

test('frozen StaleCurve recipe: current revision exclusion blocks despite allowing curve_compat snapshot; no auto START', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, fixturePath('Allowed'));
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  await page.getByTestId('fixed-toggle').check();
  await expect(page.getByTestId('fixed-toggle')).toBeChecked();
  let state = await readDebug(page);
  expect(state.fixedBindings.length).toBe(1);
  const key = state.fixedBindings[0]!.key;
  await setFixedStaleCurve(page, id);
  // The library combo now carries a current-revision exclusion plus an allowing curve_compat snapshot; the
  // in-memory library is refreshed on reload, where both the frozen recipe and library are re-evaluated.
  const stored = JSON.parse((await readLocal(page, FIXED_KEY))!) as any;
  const recipe = stored.recipes[key];
  await mutateFrozenBinding(page, recipe.binding, 'stale');
  recipe.bindingFingerprint = recipe.binding.mappingFingerprint;
  await writeLocal(page, FIXED_KEY, JSON.stringify(stored));
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await connectL1NoDismiss(page);
  const first = await expectFixedCompatBlockedReview(page, key, 'r5-fixed-stalecurve-review');
  await page.getByTestId('reconnect-cancel').click();
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await page.waitForTimeout(350);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.sim!.starts).toBe(0);
  expect(state.boards[0]!.sim!.stops).toBe(0);
  expect(errors).toEqual([]);
  writeEvidence('r5-fixed-stalecurve-summary.json', { key, reviewReason: 'fixed.review.compatBlocked', autoStart: 0, starts: 0, stops: 0, dialogText: first.dialogText.slice(0, 360), errors });
});

test('old recording/replay keeps its frozen R8/C9 snapshot after the library combo becomes AliasConflict and then StaleCurve', async ({ page }) => {
  test.setTimeout(300_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, fixturePath('Allowed'));
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  await startAcq(page);
  await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 12, 12_000);
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  let state = await waitFor(page, (s) => { const r = s.recordings.find((x) => x.status === 'recording'); return Boolean(r && Number(r.frameCount) >= 25); }, 15_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('R5 冲突快照回放');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  await stopBoard(page);
  state = await readDebug(page);
  const saved = state.recordings.find((r) => r.id === recId)!;
  expect(saved.status).toBe('saved');
  expect(saved.mappingSensor).toBe(id);
  expect(saved.rowToSensor).toEqual([3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2]);
  // --- Mutation 1: library combo becomes AliasConflict (legacy boards allow-list conflicts with board_models).
  await setFixedCombo(page, id, ALIAS_CONFLICT);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  // Re-add an L1 board so the library evaluates the persisted combo against the current board.
  await addL1(page);
  // The reloaded library now blocks the combo (board_models vs legacy boards conflict), while the old record stays frozen.
  await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-tab-combos').click();
  const compatNow = page.getByTestId('sensor-compat-' + C_TEST);
  await expect(compatNow).toContainText('阻止');
  await expect(compatNow).toContainText('来源冲突');
  await expect(compatNow).toContainText('旧字段 boards');
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await page.getByTestId('record-open-' + recId).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 10_000 });
  state = await waitFor(page, (s) => s.replay.active && s.replay.metaId === recId && s.replay.firstFrameCodes !== null, 15_000);
  expect(await page.getByTestId('combo-choice-dialog').count()).toBe(0);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  expect(compact(await page.getByTestId('heatmap-inspector').innerText())).toContain('R08 / C09');
  await screenshot(page, 'r5-replay-frozen-aliasconflict');
  await page.getByTestId('replay-exit').click();
  // --- Mutation 2: library combo becomes StaleCurve (current revision excludes L1, curve_compat snapshot allows).
  await setFixedStaleCurve(page, id);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await addL1(page);
  await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-tab-combos').click();
  await expect(page.getByTestId('sensor-compat-' + C_TEST)).toContainText('阻止');
  await expect(page.getByTestId('sensor-compat-' + C_TEST)).toContainText('curve_compat');
  await expect(page.getByTestId('sensor-compat-' + C_TEST)).toContainText('冲突');
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await page.getByTestId('record-open-' + recId).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 10_000 });
  state = await waitFor(page, (s) => s.replay.active && s.replay.metaId === recId && s.replay.firstFrameCodes !== null, 15_000);
  expect(await page.getByTestId('combo-choice-dialog').count()).toBe(0);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  expect(compact(await page.getByTestId('heatmap-inspector').innerText())).toContain('R08 / C09');
  await screenshot(page, 'r5-replay-frozen-stalecurve');
  await page.getByTestId('replay-exit').click();
  expect(errors).toEqual([]);
  writeEvidence('r5-replay-frozen-summary.json', { recId, savedMappingRows: saved.rowToSensor, libraryAliasConflictBlocked: true, libraryStaleCurveBlocked: true, frozenR8C9: true, errors });
});

test('library-only revision.compat drift (RevisionBlock-style) blocks fixed auto-restore and reconnect Keep', async ({ browser }) => {
  test.setTimeout(300_000);
  const results: any = { fixed: null, last: null };
  const allErrors: string[] = [];
  // --- fixed install: only the library revision.compat changes; frozen recipe/combo compatibility stay untouched.
  {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openApp(page);
      await addL1(page);
      const id = await importSensorFixture(page, fixturePath('Allowed'));
      await page.getByTestId('sensor-select').selectOption(id);
      await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
      await page.getByTestId('fixed-toggle').check();
      await expect(page.getByTestId('fixed-toggle')).toBeChecked();
      let state = await readDebug(page);
      expect(state.fixedBindings.length).toBe(1);
      const key = state.fixedBindings[0]!.key;
      const rec = await readStoredSensorRaw(page, id);
      rec.device.revisions[0].compat = { board_models: ['other_12x12'] };
      await writeStoredSensorRaw(page, rec);
      await page.reload({ waitUntil: 'domcontentloaded' });
      await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
      await connectL1NoDismiss(page);
      const first = await expectFixedCompatBlockedReview(page, key, 'r5-fixed-revision-drift-review');
      await page.getByTestId('reconnect-cancel').click();
      await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
      await expect(page.getByTestId('start-acq')).toBeDisabled();
      await page.waitForTimeout(350);
      state = await readDebug(page);
      expect(state.boards[0]!.sim!.starts).toBe(0);
      // Explicit board-only resistance is still possible and sends exactly one START.
      await page.reload({ waitUntil: 'domcontentloaded' });
      await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
      await connectL1NoDismiss(page);
      await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
      await page.getByTestId('reconnect-raw').click();
      await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
      state = await waitFor(page, (s) => s.boards[0]!.rawMode === true, 8_000);
      expect(state.boards[0]!.bindingSensor).toBeNull();
      expect(state.fixedBindings.length).toBe(0);
      expect(state.boards[0]!.sim!.starts).toBe(0);
      await startAcq(page);
      await waitFor(page, (s) => (s.boards[0]?.framesReceived ?? 0) >= 8, 12_000);
      await page.waitForTimeout(200);
      state = await readDebug(page);
      expect(state.boards[0]!.sim!.starts).toBe(1);
      await screenshot(page, 'r5-fixed-revision-drift-explicit-raw');
      await stopBoard(page);
      expect(errors).toEqual([]);
      results.fixed = { key, reviewReason: 'fixed.review.compatBlocked', autoStart: 0, rawStart: 1, dialogText: first.dialogText.slice(0, 300), errors };
    } finally {
      allErrors.push(...errors);
      await context.close();
    }
  }
  // --- last-confirmed reconnect Keep: library-only revision drift must disable Keep and never bind.
  {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openApp(page);
      await addL1(page);
      const id = await importSensorFixture(page, fixturePath('Allowed'));
      await page.getByTestId('sensor-select').selectOption(id);
      await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
      let state = await readDebug(page);
      expect(state.lastConfirmed.length).toBe(1);
      const key = state.lastConfirmed[0]!.key;
      const rec = await readStoredSensorRaw(page, id);
      rec.device.revisions[0].compat = { board_models: ['other_12x12'] };
      await writeStoredSensorRaw(page, rec);
      await page.reload({ waitUntil: 'domcontentloaded' });
      await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
      await connectL1NoDismiss(page);
      await expect(page.getByTestId('reconnect-dialog')).toBeVisible({ timeout: 8_000 });
      const dialogText = compact(await page.getByTestId('reconnect-dialog').innerText());
      expect(dialogText).toContain('明确排除了当前板型');
      await expect(page.getByTestId('reconnect-keep')).toBeDisabled();
      await expect(page.getByTestId('reconnect-summary')).toHaveCount(0);
      state = await readDebug(page);
      expect(state.boards[0]!.bindingSensor).toBeNull();
      expect(state.boards[0]!.fixedInstall).toBe(false);
      expect(state.boards[0]!.state).toBe('idle');
      expect(state.boards[0]!.sim!.starts).toBe(0);
      expect(state.fixedReview[key]).toBe('fixed.review.compatBlocked');
      await screenshot(page, 'r5-last-revision-drift-review');
      await page.getByTestId('reconnect-cancel').click();
      await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
      await expect(page.getByTestId('start-acq')).toBeDisabled();
      expect(errors).toEqual([]);
      results.last = { key, keepDisabled: true, reviewReason: 'fixed.review.compatBlocked', starts: 0, dialogText: dialogText.slice(0, 300), errors };
    } finally {
      allErrors.push(...errors);
      await context.close();
    }
  }
  await expect(allErrors).toEqual([]);
  writeEvidence('r5-revision-drift-summary.json', { results, errors: allErrors });
});
