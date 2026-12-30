// Wiring editor: manual per-line edits, validation, undo/redo/reverse/swap/paste, presets (load/save/import/export),
// reverse lookup and previews, apply-while-acquiring pending semantics, dirty board-switch guard.
// 接线编辑器：逐线、校验、撤销/重做/反序/交换/粘贴、预设载入/保存/导入/导出、反查与预览、采集中待生效、带脏草稿切板确认。
import { test, expect } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import {
  FIXTURES, SENSOR_S04, addL1, bindSensor, dismissConnectPrompt, downloadByClick, openApp, readDebug, saveDownload, screenshot, startAcq, stopBoard, writeEvidence
} from './helpers';

const ROWS = [2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];
const COLS = [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4];
const ALT_COLS = [5, 2, 7, 8, 3, 6, 1, 9, 4, null, null, null];

test('wiring editor: validation, edits, presets, previews and pending apply on an acquiring board', async ({ page }) => {
  test.setTimeout(150_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  await expect(page.getByTestId('wiring-validation')).toContainText('映射完整且无重复');
  expect(await page.getByTestId('row-map-1').inputValue()).toBe('2');
  expect(await page.getByTestId('col-map-1').inputValue()).toBe('5');
  await expect(page.getByTestId('wiring-dirty')).toContainText('一致');
  await expect(page.getByTestId('wiring-gesture-note')).toContainText('首版未实现');
  await page.getByTestId('wiring-lookup-input').fill('1,1');
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('板端 R5/C9');
  await expect(page.getByTestId('sensor-preview-1-1')).toHaveText('R5/C9');
  await expect(page.getByTestId('board-preview-5-9')).toHaveText('S1/1');
  // Only presets matching the current board 12×12 and sensor 9×9 are offered (identity 12×12 is correctly not offered).
  const presetLabels = await page.getByTestId('wiring-preset-select').locator('option').allInnerTexts();
  expect(presetLabels.some((x) => x.includes('12×12 → 9×9'))).toBe(true);
  expect(presetLabels.some((x) => x.includes('逻辑恒等'))).toBe(false);
  await screenshot(page, 'wiring-01-initial');

  // --- Incomplete draft: validation blocks apply, dirty flag, undo/redo ---
  await page.getByTestId('col-map-1').selectOption('');
  await expect(page.getByTestId('wiring-validation')).toContainText('映射尚未完成');
  await expect(page.getByTestId('wiring-apply')).toBeDisabled();
  await expect(page.getByTestId('wiring-dirty')).toContainText('不一致');
  await page.getByTestId('wiring-undo').click();
  expect(await page.getByTestId('col-map-1').inputValue()).toBe('5');
  await expect(page.getByTestId('wiring-validation')).toContainText('映射完整');
  await expect(page.getByTestId('wiring-dirty')).toContainText('一致');
  await page.getByTestId('wiring-redo').click();
  await expect(page.getByTestId('wiring-validation')).toContainText('映射尚未完成');
  await page.getByTestId('wiring-undo').click();
  await expect(page.getByTestId('wiring-dirty')).toContainText('一致');
  // Edit menu → Undo/Redo dispatch the same draft history (central command registry, no duplicate command).
  await page.getByTestId('col-map-2').selectOption('');
  await expect(page.getByTestId('wiring-dirty')).toContainText('不一致');
  await page.getByTestId('menu-edit').click();
  await page.getByTestId('cmd-edit.undo').click();
  expect(await page.getByTestId('col-map-2').inputValue()).toBe('2');
  await page.getByTestId('menu-edit').click();
  await page.getByTestId('cmd-edit.redo').click();
  expect(await page.getByTestId('col-map-2').inputValue()).toBe('');
  await page.getByTestId('wiring-undo').click();

  // --- Reverse rows, then swap rows 1 and 2 ---
  await page.getByTestId('wiring-reverse-rows').click();
  expect(await page.getByTestId('row-map-1').inputValue()).toBe('3');
  await page.getByTestId('wiring-undo').click();
  expect(await page.getByTestId('row-map-1').inputValue()).toBe('2');
  await page.getByTestId('wiring-swap').click();
  await expect(page.getByTestId('wiring-swap-dialog')).toBeVisible();
  await page.getByTestId('wiring-swap-confirm').click();
  await expect(page.getByTestId('wiring-swap-dialog')).toHaveCount(0);
  expect(await page.getByTestId('row-map-1').inputValue()).toBe('9');
  expect(await page.getByTestId('row-map-2').inputValue()).toBe('2');
  await page.getByTestId('wiring-undo').click();
  expect(await page.getByTestId('row-map-1').inputValue()).toBe('2');
  expect(await page.getByTestId('row-map-2').inputValue()).toBe('9');
  // Swapping the same position explains and does not change the draft.
  await page.getByTestId('wiring-swap').click();
  await page.getByTestId('wiring-swap-b').selectOption('1');
  await page.getByTestId('wiring-swap-confirm').click();
  await expect(page.getByTestId('wiring-swap-error')).toBeVisible();
  await page.getByTestId('wiring-swap-group-col').click();
  await page.getByTestId('wiring-swap-a').selectOption('1');
  await page.getByTestId('wiring-swap-b').selectOption('2');
  await page.getByTestId('wiring-swap-confirm').click();
  expect(await page.getByTestId('col-map-1').inputValue()).toBe('2');
  expect(await page.getByTestId('col-map-2').inputValue()).toBe('5');
  await page.getByTestId('wiring-undo').click();
  expect(await page.getByTestId('col-map-1').inputValue()).toBe('5');

  // --- Paste: invalid count, then a valid alternative column mapping ---
  await page.getByTestId('wiring-paste').click();
  await expect(page.getByTestId('wiring-paste-dialog')).toBeVisible();
  await page.getByTestId('wiring-paste-rows').fill('2,9,4');
  await page.getByTestId('wiring-paste-apply').click();
  await expect(page.getByTestId('wiring-paste-error')).toContainText('12');
  await page.getByTestId('wiring-paste-rows').fill('2,9,4,7,1,-,5,6,-,8,-,3');
  await page.getByTestId('wiring-paste-cols').fill('5,2,7,8,3,6,1,9,4,-,-,-');
  await page.getByTestId('wiring-paste-apply').click();
  await expect(page.getByTestId('wiring-paste-dialog')).toHaveCount(0);
  await expect(page.getByTestId('wiring-validation')).toContainText('映射完整');
  await expect(page.getByTestId('wiring-dirty')).toContainText('不一致');
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('板端 R5/C7');
  await expect(page.getByTestId('sensor-preview-1-1')).toHaveText('R5/C7');
  expect(await page.getByTestId('col-map-7').inputValue()).toBe('1');
  await screenshot(page, 'wiring-02-pasted-alt-cols');

  // --- Save preset + export preset (real download) ---
  await page.getByTestId('wiring-preset-save').click();
  await expect(page.getByTestId('wiring-preset-dialog')).toBeVisible();
  await page.getByTestId('wiring-preset-name').fill('验收 9x9 变体接线');
  await page.getByTestId('wiring-preset-save-confirm').click();
  await expect(page.getByTestId('wiring-preset-dialog')).toHaveCount(0);
  let state = await readDebug(page);
  const presetId = state.localPresets[state.localPresets.length - 1]!;
  await expect(page.getByTestId('wiring-preset-select')).toContainText('验收 9x9 变体接线');
  const presetDl = await downloadByClick(page, '[data-testid="wiring-preset-export"]', { timeout: 20_000 });
  const presetPath = await saveDownload(presetDl);
  const presetText = fs.readFileSync(presetPath, 'utf8');
  expect(presetText).toContain('arrayreader.wiring.preset.v1');
  expect(presetText).toContain('验收 9x9 变体接线');
  expect(presetText).toContain('row_to_sensor');
  expect(presetText.replace(/\s+/g, '')).toContain(JSON.stringify(ALT_COLS).replace(/\s+/g, ''));

  // --- Apply while acquiring: old session keeps old mapping (pending); new mapping takes effect at next start ---
  const beforeApply = await readDebug(page);
  expect(beforeApply.boards[0]!.sessionMappingCols).toEqual(COLS);
  await page.getByTestId('wiring-apply').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toBeVisible();
  await expect(page.getByTestId('wiring-apply-save-combo')).toHaveCount(0); // built-in sample combo is read-only
  await screenshot(page, 'wiring-03-apply-confirm');
  await page.getByTestId('wiring-apply-confirm').click();
  await expect(page.getByTestId('wiring-apply-dialog')).toHaveCount(0, { timeout: 10_000 });
  await expect(page.getByTestId('wiring-pending')).toBeVisible();
  await expect(page.getByTestId('wiring-dirty')).toContainText('一致');
  state = await readDebug(page);
  expect(state.boards[0]!.bindingCols).toEqual(ALT_COLS);
  expect(state.boards[0]!.sessionMappingCols).toEqual(COLS); // frozen old snapshot
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-pending')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await screenshot(page, 'wiring-04-pending-apply');
  await stopBoard(page);
  await startAcq(page);
  state = await readDebug(page);
  expect(state.boards[0]!.sessionMappingCols).toEqual(ALT_COLS);
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81');
  await expect(page.getByTestId('heatmap-pending')).toHaveCount(0);
  await screenshot(page, 'wiring-04b-restarted-with-new-mapping');

  // --- Reopen wiring; add a second simulator and test the dirty board-switch guard ---
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  expect(await page.getByTestId('col-map-7').inputValue()).toBe('1'); // applied alt mapping loaded
  await page.getByTestId('add-sim').click();
  await page.getByTestId('add-sim-l1').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await dismissConnectPrompt(page, 'cancel');
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  // Newly added board is selected and unbound: no editor, explicit hint.
  await expect(page.getByTestId('wiring-no-sensor')).toBeVisible();
  await expect(page.getByTestId('wiring-apply')).toBeDisabled();
  const boardOptions = await page.getByTestId('wiring-board-select').locator('option').evaluateAll((els) => els.map((e) => ({ value: (e as HTMLOptionElement).value, text: e.textContent ?? '' })));
  expect(boardOptions.length).toBe(2);
  // Pick the board that has a bound 9×9 sample (we select each until the editor appears).
  let boundBoardId = '';
  for (const opt of boardOptions) {
    await page.getByTestId('wiring-board-select').selectOption(opt.value);
    await page.waitForTimeout(150);
    if (await page.getByTestId('row-map-1').count()) { boundBoardId = opt.value; break; }
  }
  expect(boundBoardId).not.toBe('');
  expect(await page.getByTestId('col-map-7').inputValue()).toBe('1');
  // Dirty the draft, then switch target: cancel keeps the draft and restores the select; confirm discards it.
  await page.getByTestId('row-map-1').selectOption('');
  await expect(page.getByTestId('wiring-dirty')).toContainText('不一致');
  const otherId = boardOptions.find((o) => o.value !== boundBoardId)!.value;
  await page.getByTestId('wiring-board-select').selectOption(otherId);
  await expect(page.getByTestId('wiring-switch-dialog')).toBeVisible();
  await page.getByTestId('wiring-switch-cancel').click();
  await expect(page.getByTestId('wiring-switch-dialog')).toHaveCount(0);
  expect(await page.getByTestId('wiring-board-select').inputValue()).toBe(boundBoardId);
  expect(await page.getByTestId('row-map-1').inputValue()).toBe('');
  await page.getByTestId('wiring-board-select').selectOption(otherId);
  await expect(page.getByTestId('wiring-switch-dialog')).toBeVisible();
  await page.getByTestId('wiring-switch-confirm').click();
  await expect(page.getByTestId('wiring-switch-dialog')).toHaveCount(0);
  await expect(page.getByTestId('wiring-no-sensor')).toBeVisible();
  await page.getByTestId('wiring-board-select').selectOption(boundBoardId);
  await expect(page.getByTestId('row-map-1')).toBeVisible();
  expect(await page.getByTestId('row-map-1').inputValue()).toBe('2');
  await expect(page.getByTestId('wiring-dirty')).toContainText('一致');

  // --- Import mismatched preset (saved, not loaded) then a matching 9×9 preset (loaded as draft, needs Apply) ---
  await page.getByTestId('wiring-lookup-input').fill('1,1');
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('板端 R5/C7');
  const mismatchPreset = path.join(FIXTURES, 'sensor/presets/web_created/web_created_preset.json');
  const localBefore = (await readDebug(page)).localPresets.length;
  const [fc1] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('wiring-preset-import').click()]);
  await fc1.setFiles(mismatchPreset);
  await expect(page.locator('.toast').filter({ hasText: '未载入草稿' }).first()).toBeVisible({ timeout: 8_000 });
  state = await readDebug(page);
  expect(state.localPresets.length).toBe(localBefore + 1);
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('板端 R5/C7'); // draft untouched
  const matchPreset = path.join(FIXTURES, 'sensor/presets/preset_9x9_subset/desktop_preset.json');
  const [fc2] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('wiring-preset-import').click()]);
  await fc2.setFiles(matchPreset);
  await expect(page.locator('.toast').filter({ hasText: '已导入并载入预设' }).first()).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('wiring-dirty')).toContainText('不一致');
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('板端 R5/C9');
  await screenshot(page, 'wiring-05-imported-preset-draft');
  // Reload applied mapping discards the imported draft and restores the applied alternative mapping.
  await page.getByTestId('wiring-reload').click();
  await expect(page.getByTestId('wiring-dirty')).toContainText('一致');
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('板端 R5/C7');

  // --- Load preset from dropdown (9×9 subset) → dirty draft; invalid lookup message; gesture note ---
  // Imported presets with the same mapping as the built-in 9×9 subset are de-duplicated in the dropdown;
  // load the built-in asymmetric subset preset (distinct from the currently applied alternative).
  const optionValue = await page.getByTestId('wiring-preset-select').evaluate((el) => {
    const sel = el as HTMLSelectElement;
    const opt = Array.from(sel.options).find((o) => (o.textContent ?? '').includes('非对称子集'));
    return opt ? opt.value : '';
  });
  expect(optionValue).not.toBe('');
  await page.getByTestId('wiring-preset-select').selectOption(optionValue);
  await page.getByTestId('wiring-preset-load').click();
  await expect(page.getByTestId('wiring-dirty')).toContainText('不一致');
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('板端 R5/C9');
  await page.getByTestId('wiring-lookup-input').fill('0,9');
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('一基');
  await page.getByTestId('wiring-lookup-input').fill('10,1');
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('一基');
  await page.getByTestId('wiring-lookup-input').fill('1,1');
  await page.getByTestId('wiring-reload').click();
  await expect(page.getByTestId('wiring-lookup-result')).toContainText('板端 R5/C7');
  await screenshot(page, 'wiring-06-final');

  expect(errors).toEqual([]);
  writeEvidence('wiring-summary.json', {
    presetId, presetExport: presetPath, appliedAltCols: ALT_COLS, originalCols: COLS, boundBoardId,
    localPresets: (await readDebug(page)).localPresets, errors
  });
});
