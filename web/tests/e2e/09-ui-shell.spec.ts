// Shell behaviours: font scale 90–150/persistence, theme preview→apply/cancel/persist, language switch (numbers/CSV headers fixed),
// keyboard shortcuts and command palette, tutorial/read-only demo. 外观、语言、快捷键与教程。
import { test, expect } from '@playwright/test';
import {
  SENSOR_S04, addL1, bindSensor, openApp, readDebug, screenshot, skipTutorial, startAcq, stopBoard, waitFor, writeEvidence
} from './helpers';

test('settings: font scale persistence, themes, language, keyboard shortcuts and palette', async ({ page }) => {
  test.setTimeout(150_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await skipTutorial(page);

  // --- Font scale: 100% → 130%, persisted across reload, reset works ---
  await page.getByTestId('activity-settings').click();
  await expect(page.getByTestId('settings-dialog')).toBeVisible();
  for (let i = 0; i < 6; i++) await page.getByTestId('settings-font-larger').click();
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--font-scale').trim())).toBe('1.3');
  await expect(page.getByTestId('settings-dialog')).toContainText('130%');
  await screenshot(page, 'ui-01-settings-font-130');
  await page.getByTestId('settings-close').click();
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--font-scale').trim())).toBe('1.3');
  await page.getByTestId('activity-settings').click();
  await page.getByRole('button', { name: '恢复默认' }).click();
  expect(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--font-scale').trim())).toBe('1');
  await page.getByTestId('settings-close').click();

  // --- Board for language/CSV and theme screenshots ---
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);

  // --- Language switch: UI text changes, numbers, storage and CSV headers do not ---
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-language').selectOption('en');
  await page.getByTestId('settings-close').click();
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await expect(page.getByTestId('menu-file')).toHaveText('File');
  await expect(page.getByTestId('status-state')).toContainText('Acquiring');
  expect(await page.getByTestId('rate-input').first().inputValue()).toBe('123.456');
  await page.getByTestId('menu-file').click();
  await page.getByTestId('cmd-file.export_current').click();
  await expect(page.getByTestId('csv-page')).toBeVisible();
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 15_000 });
  const enPreview = (await page.getByTestId('csv-preview').innerText()).replace(/\s+/g, ' ');
  expect(enPreview).toContain('frame_index,seq,device_us_raw,host_rel_s,host_utc');
  await screenshot(page, 'ui-02-english-export');
  // Switch back to Chinese while the CSV view is cached; field names and numbers stay identical.
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-language').selectOption('zh');
  await page.getByTestId('settings-close').click();
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN');
  await expect(page.getByTestId('menu-file')).toHaveText('文件');
  await page.getByTestId('tab-export').click();
  const zhPreview = (await page.getByTestId('csv-preview').innerText()).replace(/\s+/g, ' ');
  expect(zhPreview).toContain('frame_index,seq,device_us_raw,host_rel_s,host_utc');
  expect(await page.getByTestId('csv-columns').innerText()).toBe('86');
  await expect(page.getByTestId('status-state')).toContainText('采集中');
  await page.getByTestId('tab-heatmap').click();

  // --- Theme preview → cancel restores original; click locks; Apply persists; reload keeps theme ---
  // Round 7 supersedes the old root-theme/DOM-overlay assertions: only the workbench scope previews; html[data-theme]
  // and the picker modal/backdrop keep the committed theme; the wipe uses native View Transition snapshots
  // (no .arrayreader-theme-wipe element), and cancel/apply follow the new scoped state rules.
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-open-theme').click();
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'lavender');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'lavender');
  const pickerBefore = await page.getByTestId('theme-picker-dialog').evaluate((el) => {
    const s = getComputedStyle(el);
    return { bg: s.backgroundColor, color: s.color, border: s.borderColor, scheme: getComputedStyle(document.documentElement).colorScheme, same: ((el as unknown as { __r7?: string }).__r7 = 'stable') === 'stable' };
  });
  await page.click('#theme-graphite');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'graphite');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'lavender');
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible();
  await expect(page.locator('.arrayreader-theme-wipe')).toHaveCount(0);
  const pickerDuring = await page.getByTestId('theme-picker-dialog').evaluate((el) => {
    const s = getComputedStyle(el);
    return { bg: s.backgroundColor, color: s.color, border: s.borderColor, scheme: getComputedStyle(document.documentElement).colorScheme, same: (el as unknown as { __r7?: string }).__r7 === 'stable' };
  });
  expect(pickerDuring).toEqual(pickerBefore);
  await page.waitForTimeout(360);
  await expect(page.locator('html')).not.toHaveAttribute('data-theme-wipe', /in|out/);
  await page.getByTestId('theme-cancel').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'lavender');
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'lavender');
  await page.waitForTimeout(360);
  await expect(page.locator('html')).not.toHaveAttribute('data-theme-wipe', /in|out/);
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-open-theme').click();
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible();
  await page.click('#theme-graphite');
  await page.getByTestId('theme-apply').click();
  await expect(page.getByTestId('theme-apply')).toHaveCount(0);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'graphite');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'graphite');
  await expect(page.locator('html')).not.toHaveAttribute('data-theme-wipe', /in|out/);
  await screenshot(page, 'ui-03-graphite-theme');
  // Persisted across reload (applying a theme closes the settings dialog already).
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'graphite');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'graphite');
  // High-contrast themes via picker, then back to lavender.
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-open-theme').click();
  await page.click('#theme-contrast');
  await page.getByTestId('theme-apply').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'contrast');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'contrast');
  await screenshot(page, 'ui-04-contrast-theme');
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-open-theme').click();
  await page.click('#theme-contrast-light');
  await page.getByTestId('theme-apply').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'contrast-light');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'contrast-light');
  await screenshot(page, 'ui-05-contrast-light-theme');
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-open-theme').click();
  await page.click('#theme-lavender');
  await page.getByTestId('theme-apply').click();
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'lavender');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'lavender');

  // --- Keyboard shortcuts (after reload there are no boards): add a simulator again ---
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  // Command palette: open, filter, keyboard select + Escape.
  await page.keyboard.press('Control+Shift+P');
  await expect(page.getByTestId('command-palette')).toBeVisible();
  await page.getByTestId('palette-input').fill('wiring');
  await expect(page.getByTestId('palette-item-go.wiring')).toBeVisible();
  await screenshot(page, 'ui-06-command-palette');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('command-palette')).toHaveCount(0);
  // Ctrl+B sidebar
  await page.keyboard.press('Control+KeyB');
  await expect(page.locator('.sidebar')).toBeHidden();
  await page.keyboard.press('Control+KeyB');
  await expect(page.locator('.sidebar')).toBeVisible();
  // Ctrl+J output
  await page.keyboard.press('Control+KeyJ');
  await expect(page.getByTestId('output-expand')).toBeVisible();
  await page.keyboard.press('Control+KeyJ');
  await expect(page.getByTestId('output-list')).toBeVisible();
  // Ctrl+I inspector
  const inspector = page.getByTestId('heatmap-inspector');
  if (await inspector.count()) {
    await page.keyboard.press('Control+KeyI');
    await expect(page.getByTestId('heatmap-inspector')).toHaveCount(0);
    await page.keyboard.press('Control+KeyI');
    await expect(page.getByTestId('heatmap-inspector')).toBeVisible();
  }
  // Ctrl+, settings, Escape closes
  await page.keyboard.press('Control+Comma');
  await expect(page.getByTestId('settings-dialog')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
  // F1 tutorial
  await page.locator('body').click({ position: { x: 5, y: 5 } });
  await page.keyboard.press('F1');
  await expect(page.getByTestId('tutorial-page')).toBeVisible();
  await page.getByTestId('tab-heatmap').click();
  // While typing in an input, shortcuts must not fire.
  await page.keyboard.press('Control+KeyB');
  await expect(page.locator('.sidebar')).toBeHidden();
  await page.getByTestId('activity-settings').click();
  const langSelect = page.getByTestId('settings-language');
  await langSelect.focus();
  await page.keyboard.press('Control+KeyB');
  // While a modal is open the sidebar shortcut is suppressed too.
  await expect(page.locator('.sidebar')).toBeHidden();
  await page.getByTestId('settings-close').click();
  await page.keyboard.press('Control+KeyB');
  await expect(page.locator('.sidebar')).toBeVisible();

  // Boards were reloaded; stop acquisition for clean evidence.
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('ui-shell-summary.json', {
    fontPersisted: '1.3 then reset to 1', languageRoundTrip: { enMenu: 'File', zhMenu: '文件' },
    csvHeaderUnchanged: true, themes: ['lavender', 'graphite', 'contrast', 'contrast-light'],
    shortcuts: ['Ctrl+Shift+P', 'Ctrl+B', 'Ctrl+J', 'Ctrl+I', 'Ctrl+,', 'F1'], errors
  });
});

test('tutorial: first-run entry, 8 topics/50 steps, skip, read-only demo without side effects', async ({ page }) => {
  test.setTimeout(90_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await expect(page.getByTestId('first-run-hint')).toBeVisible();
  await page.getByTestId('welcome-tutorial').click();
  await expect(page.getByTestId('tutorial-page')).toBeVisible();
  await expect(page.getByTestId('tutorial-page')).toContainText('8 · 50');
  await expect(page.locator('[data-testid^="tutorial-step-"]').first()).toBeVisible();
  const topicText = await page.getByTestId('tutorial-page').innerText();
  for (const title of ['快速上手 · 模拟板', '连接实板', '调整帧率', '核对排线', '记录与 CSV', '器件和压力曲线', '传感器档案与上电复用', '大板接小阵列']) {
    expect(topicText).toContain(title);
  }
  await screenshot(page, 'ui-07-tutorial');
  // Read-only demo: no boards, no records, no serial access.
  await page.getByTestId('tutorial-demo').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  const state = await waitFor(page, (s) => s.replay.active && s.replay.demo && s.replay.framesLen > 0);
  expect(state.replay.demo).toBe(true);
  expect(state.boards.length).toBe(0);
  expect(state.recordings.length).toBe(0);
  expect(state.replay.framesLen).toBe(24);
  await page.getByTestId('replay-exit').click();
  await expect(page.getByTestId('replay-exit')).toHaveCount(0);
  // Skip from tutorial returns to welcome and persists tutorialSeen.
  await page.getByTestId('tab-tutorial').click();
  await page.getByTestId('tutorial-skip').click();
  await expect(page.getByTestId('welcome-page')).toBeVisible();
  await expect(page.getByTestId('first-run-hint')).toHaveCount(0);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('first-run-hint')).toHaveCount(0);
  expect(errors).toEqual([]);
});
