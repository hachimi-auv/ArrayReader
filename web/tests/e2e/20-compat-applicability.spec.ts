// Round-4 compatibility applicability: Allowed vs WrongModel, mixed/all-blocked candidates, review-level
// declarations, wiring-preset bypass, and active-session/recording isolation with serial stand-in traffic.
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import {
  FIXTURES, addL1, assessCombos, bindingCompat, clickHeatmapCell, dismissConnectPrompt, downloadByClick, expectToast, importSensorFixture,
  openApp, rawCodeAt, readDebug, readStoredSensorRaw, saveDownload, screenshot, serialConnect, setSerialMode, skipTutorial, startAcq,
  stopBoard, waitFor, writeEvidence, writeStoredSensorRaw,
} from './helpers';

const R4 = path.join(FIXTURES, 'sensor/round4');
const C_TEST = 'combo-22b0b3e5a633435b91715cd0c9b485c1'; // 测试组合 S1,1 -> R8/C9
const C_SECOND = 'combo-15c174d016ca4996b378aa4ae72de44d'; // 第二种接线 S1,1 -> R5/C9
const SUBSET_ROWS = [2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];
const ROWS_TEST = [3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2];

function kindCount(state: any, kind: string): number { return state.serialTraffic.filter((e: any) => e.kind === kind).length; }
function compact(text: string): string { return text.replace(/\s+/g, ' ').trim(); }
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
function fixturePath(name: string): string { return path.join(R4, name + '.json'); }

test('Allowed.json on L1 serial stand-in: import/view/export + allowed apply; 81 points with S1,1 from board R8/C9; START sent', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, fixturePath('Allowed'));
  expect(id).toBe('5b29b3a7-3def-4483-a570-b38943bda8eb');
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-tab-combos').click();
  const compat = page.getByTestId('sensor-compat-' + C_TEST);
  await expect(compat).toContainText('允许');
  await expect(compat).toContainText('限定板型：1；当前板型：1（L1 V1-mini）');
  await screenshot(page, 'r4-allowed-library-compat');
  // Export is allowed and preserves the declared compatibility.
  const dl = await downloadByClick(page, '[data-testid="library-sensor-export"]', { timeout: 20_000 });
  const exportedPath = await saveDownload(dl, 'r4_allowed_library_export.json');
  const exported = JSON.parse(fs.readFileSync(exportedPath, 'utf8'));
  expect(exported.device.combos[0].compatibility).toEqual({ board_models: ['1'] });
  await backToHeatmap(page);
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_TEST);
  expect((await bindingCompat(page, state.boards[0]!.id)).level).toBe('allowed');
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 12, 12_000);
  await page.getByTestId('live-pause').click();
  await page.waitForTimeout(250);
  state = await readDebug(page);
  const raw = rawCodeAt(state.boards[0]!.latestFrameCodes!, 12, 8, 9);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  const inspector = compact(await page.getByTestId('heatmap-inspector').innerText());
  expect(inspector).toContain('R08 / C09');
  expect(inspector).toContain(String(raw));
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await screenshot(page, 'r4-allowed-l1-r8c9');
  state = await readDebug(page);
  expect(kindCount(state, 'START')).toBe(1);
  const attempt = Math.max(...state.serialTraffic.map((e) => e.attempt));
  expect(state.serialTraffic.filter((e) => e.attempt === attempt && e.kind === 'START')).toHaveLength(1);
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('compat-allowed-summary.json', { id, raw, startCount: kindCount(state, 'START'), errors });
});

test('WrongModel.json on L1: stored/viewed/exported but blocked on apply; shows limited/current board and disposition; no START; explicit raw works', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, fixturePath('WrongModel'));
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-tab-combos').click();
  const compat = page.getByTestId('sensor-compat-' + C_TEST);
  await expect(compat).toContainText('阻止');
  await expect(compat).toContainText('限定板型：other_12x12；当前板型：1（L1 V1-mini）');
  await expect(compat).toContainText('other_12x12');
  await screenshot(page, 'r4-wrongmodel-library-blocked');
  const dl = await downloadByClick(page, '[data-testid="library-sensor-export"]', { timeout: 20_000 });
  const exportedPath = await saveDownload(dl, 'r4_wrongmodel_library_export.json');
  expect(JSON.parse(fs.readFileSync(exportedPath, 'utf8')).device.combos[0].compatibility.board_models).toEqual(['other_12x12']);
  await backToHeatmap(page);
  let state = await readDebug(page);
  const startsBefore = kindCount(state, 'START');
  const stopsBefore = kindCount(state, 'STOP');
  const boardId = state.boards[0]!.id;
  // Sidebar selection opens the blocked dialog; nothing is activated.
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-body')).toContainText('没有可用接线');
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('other_12x12');
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('当前板型：1（L1 V1-mini）');
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('处理方式：阻止');
  await expect(page.getByTestId('combo-choice-' + C_TEST)).toBeDisabled();
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  await expect(page.getByTestId('combo-choice-raw')).toBeVisible();
  await screenshot(page, 'r4-wrongmodel-blocked-dialog');
  state = await readDebug(page);
  expect(state.comboChoice?.kind).toBe('blocked');
  expect(state.comboChoice?.choices[0]!.blocked).toBe(true);
  expect(state.comboChoice?.choices[0]!.declaredBoardModels).toEqual(['other_12x12']);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.fixedBindings.length).toBe(0);
  expect(kindCount(state, 'START')).toBe(startsBefore);
  expect(kindCount(state, 'STOP')).toBe(stopsBefore);
  // Cancel keeps the state and select reset; sidebar keeps an explicit limitation note.
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await expect(page.getByTestId('sensor-select')).toHaveValue('');
  await expect(page.getByTestId('sidebar-compat-note')).toContainText('other_12x12');
  await expect(page.getByTestId('sidebar-compat-note')).toContainText('1（L1 V1-mini）');
  await expect(page.getByTestId('sidebar-compat-note')).toContainText('阻止');
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await screenshot(page, 'r4-wrongmodel-sidebar-blocked');
  // Sensor-library Apply entry is blocked too; idle failure path sends no START/STOP.
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-apply-board').selectOption(boardId);
  await expect(page.getByTestId('sensor-apply-blocked-hint')).toContainText('other_12x12');
  await page.getByTestId('sensor-apply').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('处理方式：阻止');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(kindCount(state, 'START')).toBe(startsBefore);
  expect(kindCount(state, 'STOP')).toBe(stopsBefore);
  // The user can explicitly choose board-only resistance; no incompatible wiring/calibration is inherited.
  await page.getByTestId('sensor-apply').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  await page.getByTestId('combo-choice-raw').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  state = await waitFor(page, (s) => s.boards[0]!.rawMode === true, 8_000);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.boards[0]!.rawMode).toBe(true);
  await backToHeatmap(page);
  await expect(page.getByTestId('raw-summary')).toContainText('12×12 板端坐标');
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 12_000);
  await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();
  await expect(page.getByTestId('heatmap-valid')).toContainText('144/144');
  await screenshot(page, 'r4-wrongmodel-explicit-raw');
  state = await readDebug(page);
  expect(kindCount(state, 'START')).toBe(startsBefore + 1);
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('compat-wrongmodel-blocked-summary.json', { id, idleStartDelta: 0, idleStopDelta: 0, rawStartCount: kindCount(state, 'START'), errors });
});

test('Mixed.json: one allowed + one blocked candidate; auto-uses the allowed one, chooser disables the blocked card; change-combo cannot bypass', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, fixturePath('Mixed'));
  await openLibrary(page);
  await page.getByTestId('sensor-item-' + id).click();
  await page.getByTestId('sensor-tab-combos').click();
  await expect(page.getByTestId('sensor-compat-' + C_TEST)).toContainText('允许');
  await expect(page.getByTestId('sensor-compat-' + C_SECOND)).toContainText('other_12x12');
  await expect(page.getByTestId('sensor-compat-' + C_SECOND)).toContainText('阻止');
  await screenshot(page, 'r4-mixed-library-compat');
  await backToHeatmap(page);
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('binding-summary')).toContainText('测试组合');
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  expect(state.boards[0]!.bindingRows).toEqual(ROWS_TEST);
  await expect(page.getByTestId('sidebar-change-combo')).toBeVisible();
  await page.getByTestId('sidebar-change-combo').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  state = await readDebug(page);
  expect(state.comboChoice?.kind).toBe('mixed');
  expect(state.comboChoice?.selectedComboId).toBe(C_TEST);
  expect(state.comboChoice?.choices.map((c: any) => [c.comboId, c.level])).toEqual([[C_TEST, 'allowed'], [C_SECOND, 'blocked']]);
  await expect(page.getByTestId('combo-choice-' + C_SECOND)).toBeDisabled();
  await expect(page.getByTestId('combo-choice-' + C_SECOND)).toContainText('other_12x12');
  await screenshot(page, 'r4-mixed-chooser');
  // A forced DOM click on the disabled blocked card must not select it; confirm stays on the allowed combo.
  await page.getByTestId('combo-choice-' + C_SECOND).evaluate((el) => (el as HTMLElement).click());
  await page.waitForTimeout(120);
  state = await readDebug(page);
  expect(state.comboChoice?.selectedComboId).toBe(C_TEST);
  await page.getByTestId('combo-choice-cancel').click();
  state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 10, 12_000);
  await page.getByTestId('live-pause').click();
  await page.waitForTimeout(200);
  await clickHeatmapCell(page, 0, 0, 9, 9);
  expect(compact(await page.getByTestId('heatmap-inspector').innerText())).toContain('R08 / C09');
  await screenshot(page, 'r4-mixed-allowed-r8c9');
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('compat-mixed-summary.json', { id, usable: [C_TEST], blocked: [C_SECOND], binding: C_TEST, errors });
});

test('AllBlocked.json: both candidates blocked; chooser offers raw only; cancel leaves no binding and zero START', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, fixturePath('AllBlocked'));
  let state = await readDebug(page);
  const startsBefore = kindCount(state, 'START');
  const boardId = state.boards[0]!.id;
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  state = await readDebug(page);
  expect(state.comboChoice?.kind).toBe('blocked');
  expect(state.comboChoice?.choices.length).toBe(2);
  for (const cid of [C_TEST, C_SECOND]) {
    await expect(page.getByTestId('combo-choice-' + cid)).toBeDisabled();
    await expect(page.getByTestId('combo-choice-' + cid)).toContainText('other_12x12');
  }
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  await expect(page.getByTestId('combo-choice-raw')).toBeVisible();
  const scan = await assessCombos(page, boardId, id);
  expect(scan.choices.map((c: any) => c.applicability.level)).toEqual(['blocked', 'blocked']);
  await screenshot(page, 'r4-allblocked-chooser');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(state.fixedBindings.length).toBe(0);
  expect(kindCount(state, 'START')).toBe(startsBefore);
  // Explicit board-only resistance is the allowed path for an all-blocked sample.
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  await page.getByTestId('combo-choice-raw').click();
  state = await waitFor(page, (s) => s.boards[0]!.rawMode === true, 8_000);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 12_000);
  await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();
  await screenshot(page, 'r4-allblocked-explicit-raw');
  state = await readDebug(page);
  expect(kindCount(state, 'START')).toBe(startsBefore + 1);
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('compat-allblocked-summary.json', { id, blocked: [C_TEST, C_SECOND], idleStartDelta: 0, rawStartCount: kindCount(state, 'START'), errors });
});

test('DirectionReview.json: review dialog requires explicit acknowledgement; cancel keeps unbound; fixed install is refused; acknowledged session starts', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const id = await importSensorFixture(page, fixturePath('DirectionReview'));
  let state = await readDebug(page);
  const startsBefore = kindCount(state, 'START');
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-body')).toContainText('需要复核');
  await expect(page.getByTestId('combo-choice-dialog')).toContainText('REV');
  await expect(page.getByTestId('combo-choice-dialog')).toContainText('FWD');
  state = await readDebug(page);
  expect(state.comboChoice?.kind).toBe('review');
  expect(state.comboChoice?.choices[0]!.issues.map((i: any) => i.code)).toContain('direction_mismatch');
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  await screenshot(page, 'r4-direction-review-dialog');
  await page.getByTestId('combo-choice-cancel').click();
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(kindCount(state, 'START')).toBe(startsBefore);
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await expect(page.getByTestId('sidebar-compat-note')).toContainText('需要复核');
  // Re-open, select the combo, tick the explicit acknowledgement, then apply.
  await page.getByTestId('sensor-select').selectOption(id);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible();
  await page.getByTestId('combo-choice-' + C_TEST).click();
  await expect(page.getByTestId('combo-choice-preview')).toContainText('S1,1→R8/C9');
  await expect(page.getByTestId('combo-choice-ack-label')).toBeVisible();
  await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
  await page.getByTestId('combo-choice-ack').check();
  await expect(page.getByTestId('combo-choice-confirm')).toBeEnabled();
  await screenshot(page, 'r4-direction-review-ack');
  await page.getByTestId('combo-choice-confirm').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  expect(state.boards[0]!.bindingCompatLevel).toBe('review');
  expect(state.boards[0]!.bindingCompatAcknowledged).toBe(true);
  const bc = await bindingCompat(page, state.boards[0]!.id);
  expect(bc.level).toBe('review');
  expect(bc.acknowledged).toBe(true);
  // Review-level bindings are never fixed and never become last-confirmed reuse candidates.
  expect(state.fixedBindings.length).toBe(0);
  expect(state.lastConfirmed.length).toBe(0);
  await expect(page.getByTestId('fixed-toggle')).not.toBeChecked();
  await page.getByTestId('fixed-toggle').click();
  await page.waitForTimeout(300);
  await expect(page.getByTestId('fixed-toggle')).not.toBeChecked();
  await expectToast(page, '固定安装');
  state = await readDebug(page);
  expect(state.fixedBindings.length).toBe(0);
  expect(state.boards[0]!.fixedInstall).toBe(false);
  // START is allowed because the review was explicitly acknowledged, and it sends exactly one START.
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 12_000);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await screenshot(page, 'r4-direction-review-ack-started');
  state = await readDebug(page);
  expect(kindCount(state, 'START')).toBe(startsBefore + 1);
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('compat-direction-review-summary.json', { id, bindingCompat: bc, fixedAllowed: false, startCount: kindCount(state, 'START'), errors });
});

test('Review/blocked fixtures: MappingReview, RevisionBlock, RevisionReview, SnapshotModelReview, ConfigReview show declared/current/disposition with no binding or traffic', async ({ browser }) => {
  test.setTimeout(300_000);
  const cases: Array<{ name: string; kind: 'review' | 'blocked'; tokens: string[] }> = [
    { name: 'MappingReview', kind: 'review', tokens: ['other_mapping', 'demo_s09', '映射版本 2', '实际映射版本 1'] },
    { name: 'RevisionBlock', kind: 'blocked', tokens: ['曲线修订仅兼容板型', 'other_12x12', '当前板型为 1（L1 V1-mini）'] },
    { name: 'RevisionReview', kind: 'review', tokens: ['REV', 'other_preset'] },
    { name: 'SnapshotModelReview', kind: 'review', tokens: ['板型为 2', 'other_12x12', '当前板型为 1（L1 V1-mini）'] },
    { name: 'ConfigReview', kind: 'review', tokens: ['map_id=2', 'electrical_pin', 'V2-mini'] },
  ];
  const results: Array<Record<string, unknown>> = [];
  for (const c of cases) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
    try {
      await openSerial(page);
      const id = await importSensorFixture(page, fixturePath(c.name));
      const before = await readDebug(page);
      await page.getByTestId('sensor-select').selectOption(id);
      await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
      const state = await readDebug(page);
      expect(state.comboChoice?.kind, c.name).toBe(c.kind);
      const body = compact(await page.getByTestId('combo-choice-dialog').innerText());
      for (const token of c.tokens) expect(body, c.name + ' should show ' + token).toContain(token);
      if (c.kind === 'blocked') {
        await expect(page.getByTestId('combo-choice-confirm')).toBeDisabled();
        await expect(page.getByTestId('combo-choice-' + C_TEST)).toBeDisabled();
      }
      await screenshot(page, 'r4-compat-' + c.name.toLowerCase());
      await page.getByTestId('combo-choice-cancel').click();
      const after = await readDebug(page);
      expect(after.boards[0]!.bindingSensor, c.name).toBeNull();
      expect(after.fixedBindings.length, c.name).toBe(0);
      expect(kindCount(after, 'START'), c.name).toBe(kindCount(before, 'START'));
      expect(kindCount(after, 'STOP'), c.name).toBe(kindCount(before, 'STOP'));
      expect(errors, c.name).toEqual([]);
      results.push({ fixture: c.name, kind: c.kind, tokensMatched: c.tokens, dialogText: body.slice(0, 420), noStart: true, noStop: true });
    } finally {
      await context.close();
    }
  }
  writeEvidence('compat-review-blocked-fixtures.json', { results });
});

test('wiring preset cannot bypass a blocked combo: preset mapping equal to the blocked declaration is refused', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  const id = await importSensorFixture(page, fixturePath('WrongModel'));
  // Make the blocked combo's declared mapping equal to the built-in subset9x9 preset (rows reversed) to prove
  // that loading that preset cannot silently bypass the explicit board-model exclusion.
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
  await expect(page.getByTestId('wiring-draft-target')).toContainText('验收S09逆序');
  await page.getByTestId('wiring-preset-select').selectOption('subset9x9');
  await page.getByTestId('wiring-preset-load').click();
  await expect(page.getByTestId('wiring-compat-notice')).toBeVisible({ timeout: 5_000 });
  await expect(page.getByTestId('wiring-compat-notice')).toContainText('阻止');
  await expect(page.getByTestId('wiring-compat-notice')).toContainText('other_12x12');
  await expect(page.getByTestId('wiring-compat-notice')).toContainText('1（L1 V1-mini）');
  await expect(page.getByTestId('wiring-compat-notice')).toContainText('接线预设');
  await expect(page.getByTestId('wiring-apply')).toBeDisabled();
  await screenshot(page, 'r4-wiring-preset-blocked');
  let state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  // Even a forced DOM click on the disabled Apply button must not create a binding.
  await page.getByTestId('wiring-apply').evaluate((el) => (el as HTMLElement).click());
  await page.waitForTimeout(200);
  state = await readDebug(page);
  expect(state.boards[0]!.bindingSensor).toBeNull();
  expect(await page.getByTestId('wiring-apply-dialog').count()).toBe(0);
  expect(errors).toEqual([]);
  writeEvidence('compat-wiring-preset-blocked-summary.json', { id, preset: 'subset9x9', applyDisabled: true, noBinding: true, errors });
});

test('active session + recording survive a blocked apply attempt; original sid/record unchanged; no extra START or STOP', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openSerial(page);
  const allowedId = await importSensorFixture(page, fixturePath('Allowed'));
  await backToHeatmap(page);
  await page.getByTestId('sensor-select').selectOption(allowedId);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 12, 12_000);
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  let state = await waitFor(page, (s) => { const r = s.recordings.find((x) => x.status === 'recording'); return Boolean(r && Number(r.frameCount) >= 15); }, 15_000);
  const sid0 = state.boards[0]!.sid!;
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const boardId = state.boards[0]!.id;
  const starts0 = kindCount(state, 'START');
  const stops0 = kindCount(state, 'STOP');
  const recFrames0 = Number(state.recordings.find((r) => r.id === recId)!.frameCount);
  // Import WrongModel as a new local sample (same UUID, different compatibility -> conflict -> import copy).
  await openLibrary(page);
  const [fc] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('sensor-import').click()]);
  await fc.setFiles(fixturePath('WrongModel'));
  await expect(page.getByTestId('sensor-import-dialog')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('sensor-import-new')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('sensor-import-new').click();
  await expect(page.getByTestId('sensor-import-dialog')).toHaveCount(0, { timeout: 10_000 });
  state = await readDebug(page);
  const wrongId = state.localSensors.find((x) => x !== allowedId)!;
  expect(wrongId).toBeTruthy();
  await page.getByTestId('sensor-item-' + wrongId).click();
  await page.getByTestId('sensor-apply-board').selectOption(boardId);
  await page.getByTestId('sensor-apply').click();
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('other_12x12');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  // Same blocked sample from the sidebar while still acquiring/recording.
  await backToHeatmap(page);
  await page.getByTestId('sensor-select').selectOption(wrongId);
  await expect(page.getByTestId('combo-choice-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('combo-choice-blocked-note')).toContainText('处理方式：阻止');
  await screenshot(page, 'r4-active-blocked-dialog');
  await page.getByTestId('combo-choice-cancel').click();
  await expect(page.getByTestId('combo-choice-dialog')).toHaveCount(0);
  await page.waitForTimeout(700);
  state = await readDebug(page);
  expect(state.boards[0]!.id).toBe(boardId);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sid0);
  expect(state.boards[0]!.bindingComboId).toBe(C_TEST);
  expect(state.boards[0]!.bindingCompatLevel).toBe('allowed');
  expect(state.boards[0]!.activeRecordingId ?? state.recordings.find((r) => r.status === 'recording')?.id).toBe(recId);
  const recNow = state.recordings.find((r) => r.id === recId)!;
  expect(recNow.status).toBe('recording');
  expect(Number(recNow.frameCount)).toBeGreaterThan(recFrames0);
  expect(kindCount(state, 'START')).toBe(starts0);
  expect(kindCount(state, 'STOP')).toBe(stops0);
  expect(state.serialTraffic.some((e) => e.kind === 'STOP')).toBe(false);
  const lastAttempt = Math.max(...state.serialTraffic.map((e) => e.attempt));
  expect(state.serialTraffic.filter((e) => e.attempt === lastAttempt && e.kind === 'START')).toHaveLength(1);
  await expect(page.getByTestId('binding-summary')).toContainText('验收S09逆序');
  await expect(page.getByTestId('record-stop')).toBeVisible();
  await screenshot(page, 'r4-active-blocked-session-intact');
  // Finish the active recording + session cleanly.
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-later').click();
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('compat-active-session-summary.json', { allowedId, wrongId, sid0, recId, startsBefore: starts0, startsAfter: kindCount(state, 'START'), stopsBefore: stops0, stopsAfter: kindCount(state, 'STOP'), recFramesBefore: recFrames0, recFramesAfter: Number(recNow.frameCount), errors });
});
