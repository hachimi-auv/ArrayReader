// Round 7: left activity rail and sidebar state preservation.
// 左侧图标轨切页保留侧栏开合：仅点当前活动图标才切换一次；其他图标只导航，不写侧栏状态。
import { test, expect, type Page } from '@playwright/test';
import {
  SENSOR_S04, addL1, bindSensor, clickHeatmapCell, openApp, readDebug, readLocal, screenshot, skipTutorial, startAcq, stopBoard, waitFor, writeEvidence
} from './helpers';

const SETTINGS_KEY = 'arrayreader.web.v1.settings';
const errorsOf = (page: Page): string[] => {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  return errors;
};
const sidebarOpen = (page: Page) => page.locator('.sidebar').evaluate((el) => el.classList.contains('open'));
const storedSettings = async (page: Page) => JSON.parse((await readLocal(page, SETTINGS_KEY)) || 'null') as Record<string, unknown> | null;
const activeIcons = (page: Page) => page.evaluate(() => Array.from(document.querySelectorAll('.activity-btn.active, .more-item.active')).map((el) => el.getAttribute('data-testid')));
const activePage = (page: Page) => page.locator('.view-host').getAttribute('data-page');
const tabCount = (page: Page) => page.locator('.tab').count();
const activeTabTitle = (page: Page) => page.locator('.tab.active .tab-title').innerText();
const storageSnapshot = (page: Page) => page.evaluate(() => { const o: Record<string, string> = {}; for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i)!; o[k] = localStorage.getItem(k) ?? ''; } return o; });

async function snap(page: Page) {
  return {
    page: await activePage(page), sidebarOpen: await sidebarOpen(page), storedSidebar: (await storedSettings(page))?.sidebarOpen ?? null,
    tabs: await tabCount(page), activeTab: await activeTabTitle(page), activeIcons: await activeIcons(page),
    focus: await page.evaluate(() => document.activeElement?.getAttribute('data-testid') || document.activeElement?.getAttribute('id') || document.activeElement?.tagName || null)
  };
}

async function expectSidebar(page: Page, open: boolean): Promise<void> {
  if (open) await expect(page.locator('.sidebar')).toBeVisible();
  else await expect(page.locator('.sidebar')).toBeHidden();
}

async function clickMore(page: Page, id: string): Promise<void> {
  await page.getByTestId('activity-more').click();
  await expect(page.getByTestId(id)).toBeVisible();
  await page.getByTestId(id).click();
  await expect(page.locator('.more-pop')).toHaveCount(0);
}

async function startLive(page: Page): Promise<{ sid: number | null; frames: number }> {
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  const st = await waitFor(page, (s) => Boolean(s.boards[0] && s.boards[0].framesReceived >= 8), 15_000);
  await expect(page.locator('.sidebar')).toBeVisible();
  return { sid: st.boards[0]!.sid, frames: st.boards[0]!.framesReceived };
}

test('r7 sidebar desktop: six-row matrix, no writes on other icons, current-icon toggle, tabs/palette/help/empty workspace', async ({ page }) => {
  test.setTimeout(180_000);
  const errors = errorsOf(page);
  await openApp(page);
  await skipTutorial(page);
  expect(await activePage(page)).toBe('welcome');
  expect(await activeIcons(page), 'empty workspace has no active rail icon').toEqual([]);
  await expectSidebar(page, true);

  // Empty workspace: first icon click opens the target and keeps the existing sidebar state (collapsed here).
  await page.keyboard.press('Control+KeyB');
  await expectSidebar(page, false);
  expect((await storedSettings(page))?.sidebarOpen).toBe(false);
  const beforeOther = await storageSnapshot(page);
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await expectSidebar(page, false);
  expect(await activeIcons(page)).toEqual(['activity-records']);
  expect(await tabCount(page)).toBe(2);
  expect(await storedSettings(page)).toMatchObject({ sidebarOpen: false });
  expect(await storageSnapshot(page), 'other-icon click writes nothing').toEqual(beforeOther);
  // Closing the tab returns to welcome; the rail highlight follows the real active page, not the last clicked icon.
  await page.getByTestId('tab-close-records').click();
  await expect(page.getByTestId('welcome-page')).toBeVisible();
  expect(await activeIcons(page)).toEqual([]);
  await expectSidebar(page, false);

  // Live heatmap with output content and multiple tabs. Re-open the sidebar first (empty workspace had it collapsed);
  // addL1/startAcq then keep the desktop sidebar state unchanged.
  await page.keyboard.press('Control+KeyB');
  await expectSidebar(page, true);
  expect((await storedSettings(page))?.sidebarOpen).toBe(true);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  const st0 = await waitFor(page, (s) => Boolean(s.boards[0] && s.boards[0].framesReceived >= 8), 15_000);
  const before = { sid: st0.boards[0]!.sid, frames: st0.boards[0]!.framesReceived };
  await expectSidebar(page, true);
  expect(await activeIcons(page)).toEqual(['activity-heatmap']);
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  await clickHeatmapCell(page, 2, 2, 9, 9);
  const sel0 = await readDebug(page);
  const selected = { row: sel0.boards[0]!.selectedRow, col: sel0.boards[0]!.selectedCol };
  const tabsMatrix = await tabCount(page);
  const rows: Array<Record<string, unknown>> = [];

  // Row 1: heatmap expanded → click heatmap → collapsed.
  await page.getByTestId('activity-heatmap').click();
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('heatmap');
  expect(await storedSettings(page)).toMatchObject({ sidebarOpen: false });
  expect(await tabCount(page)).toBe(tabsMatrix);
  const selRow1 = await readDebug(page);
  expect({ row: selRow1.boards[0]!.selectedRow, col: selRow1.boards[0]!.selectedCol }, 'current-icon click preserves the selected point').toEqual(selected);
  rows.push(await snap(page));
  // Row 2: heatmap collapsed → click records → records page, still collapsed, no settings write.
  const beforeRow2 = await storageSnapshot(page);
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await expectSidebar(page, false);
  expect(await activeIcons(page)).toEqual(['activity-records']);
  expect(await tabCount(page)).toBe(tabsMatrix + 1);
  expect(await storageSnapshot(page), 'other icon (records) writes nothing').toEqual(beforeRow2);
  rows.push(await snap(page));
  // Row 3: records collapsed → click sensors → sensors page, still collapsed, no settings write.
  const beforeRow3 = await storageSnapshot(page);
  await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  await expectSidebar(page, false);
  expect(await activeIcons(page)).toEqual(['activity-sensors']);
  expect(await tabCount(page)).toBe(tabsMatrix + 2);
  expect(await storageSnapshot(page), 'other icon (sensors) writes nothing').toEqual(beforeRow3);
  rows.push(await snap(page));
  // Row 4: sensors collapsed → click sensors → expands, same page/tab.
  await page.getByTestId('activity-sensors').click();
  await expectSidebar(page, true);
  expect(await activePage(page)).toBe('sensors');
  expect(await storedSettings(page)).toMatchObject({ sidebarOpen: true });
  expect(await tabCount(page)).toBe(tabsMatrix + 2);
  rows.push(await snap(page));
  // Row 5: sensors expanded → click records → records page, still expanded, no settings write.
  const beforeRow5 = await storageSnapshot(page);
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await expectSidebar(page, true);
  expect(await activeIcons(page)).toEqual(['activity-records']);
  expect(await tabCount(page)).toBe(tabsMatrix + 2);
  expect(await storageSnapshot(page), 'other icon (records, open) writes nothing').toEqual(beforeRow5);
  rows.push(await snap(page));
  // Row 6: records expanded → click records → collapses, same page/tab.
  await page.getByTestId('activity-records').click();
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('records');
  expect(await storedSettings(page)).toMatchObject({ sidebarOpen: false });
  expect(await tabCount(page)).toBe(tabsMatrix + 2);
  rows.push(await snap(page));

  // Two ordinary clicks any interval apart (no dblclick / time threshold).
  await page.waitForTimeout(650);
  await page.getByTestId('activity-records').click();
  await expectSidebar(page, true);
  await page.waitForTimeout(700);
  await page.getByTestId('activity-records').click();
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('records');
  expect(await tabCount(page)).toBe(tabsMatrix + 2);

  // Explicit collapse button and Ctrl+B only toggle the sidebar state (no page/tab change).
  await page.getByTestId('toggle-sidebar').click();
  await expectSidebar(page, true);
  await page.getByTestId('toggle-sidebar').click();
  await expectSidebar(page, false);
  await page.keyboard.press('Control+KeyB');
  await expectSidebar(page, true);
  await page.keyboard.press('Control+KeyB');
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('records');
  expect(await tabCount(page)).toBe(tabsMatrix + 2);
  expect(await storedSettings(page)).toMatchObject({ sidebarOpen: false });

  // Help acts as tutorial navigation: from another page it only navigates (sidebar stays collapsed);
  // when the tutorial page is already active it follows the current-icon rule and toggles once.
  const beforeHelp = await storageSnapshot(page);
  await page.getByTestId('activity-help').click();
  await expect(page.getByTestId('tutorial-page')).toBeVisible();
  await expectSidebar(page, false);
  expect(await activeIcons(page)).toEqual(['activity-tutorial']);
  expect(await storageSnapshot(page), 'help navigation writes nothing').toEqual(beforeHelp);
  await page.getByTestId('activity-help').click();
  await expectSidebar(page, true);
  expect(await activePage(page)).toBe('tutorial');
  expect(await tabCount(page)).toBe(tabsMatrix + 3);
  await page.getByTestId('activity-tutorial').click();
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('tutorial');

  // Tabs, palette and F1 navigation update the active icon from the real active page; sidebar state stays as-is.
  const beforeTab = await storageSnapshot(page);
  await page.getByTestId('tab-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  expect(await activeIcons(page)).toEqual(['activity-records']);
  await expectSidebar(page, false);
  expect(await storageSnapshot(page), 'tab navigation writes no sidebar state').toEqual(beforeTab);
  const beforePalette = await storageSnapshot(page);
  await page.keyboard.press('Control+Shift+P');
  await expect(page.getByTestId('command-palette')).toBeVisible();
  await page.getByTestId('palette-input').fill('wiring');
  await page.getByTestId('palette-item-go.wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  expect(await activeIcons(page)).toEqual(['activity-wiring']);
  await expectSidebar(page, false);
  const afterPalette = await storageSnapshot(page);
  expect(JSON.parse(afterPalette[SETTINGS_KEY] || '{}').sidebarOpen, 'palette navigation keeps sidebar state').toBe(false);
  expect(JSON.parse(beforePalette[SETTINGS_KEY] || '{}').sidebarOpen).toBe(false);
  await page.locator('body').click({ position: { x: 5, y: 5 } });
  await page.keyboard.press('F1');
  await expect(page.getByTestId('tutorial-page')).toBeVisible();
  expect(await activeIcons(page)).toEqual(['activity-tutorial']);
  await expectSidebar(page, false);
  // Current-icon rule uses the real page after tab/palette navigation too.
  await page.getByTestId('activity-tutorial').click();
  await expectSidebar(page, true);
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  expect(await activeIcons(page)).toEqual(['activity-heatmap']);
  await expectSidebar(page, true);
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await expectSidebar(page, true);
  await page.getByTestId('activity-records').click();
  await expectSidebar(page, false);

  // Simulation stayed continuous across every navigation/sidebar action.
  const st1 = await readDebug(page);
  expect(st1.boards[0]!.state).toBe('acquiring');
  expect(st1.boards[0]!.sid).toBe(before.sid);
  expect(st1.boards[0]!.framesReceived).toBeGreaterThan(before.frames);
  expect(st1.boards[0]!.sim!.stops).toBe(0);
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  await page.getByTestId('activity-heatmap').click();
  await expectSidebar(page, true);
  await stopBoard(page);
  writeEvidence('r7-sidebar-desktop-summary.json', { viewport: '1440x850', before, after: { state: st1.boards[0]!.state, sid: st1.boards[0]!.sid, frames: st1.boards[0]!.framesReceived }, selected, rows, activeTab: await activeTabTitle(page), errors });
  expect(errors).toEqual([]);
});

test('r7 sidebar narrow: collapsed drawer stays closed on rail navigation; current icon toggles; More/keyboard/backdrop/internal/resize', async ({ page }) => {
  test.setTimeout(180_000);
  const errors = errorsOf(page);
  await page.setViewportSize({ width: 520, height: 360 });
  await openApp(page);
  await skipTutorial(page);
  await page.getByTestId('welcome-choose-sim').click();
  await expect(page.getByTestId('boards-page')).toBeVisible();
  await page.getByTestId('board-start-l1').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('onboarding-cancel').click();
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  await expectSidebar(page, false);
  // Narrow layouts start with a closed drawer. Open it via the active Heatmap icon to bind S04 and start acquisition, then Esc.
  await page.getByTestId('activity-heatmap').click();
  await expectSidebar(page, true);
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 9×9 子集');
  await page.getByTestId('start-acq').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
  await page.keyboard.press('Escape');
  await expectSidebar(page, false);
  await waitFor(page, (s) => Boolean(s.boards[0] && s.boards[0].framesReceived >= 8), 15_000);
  const before = { sid: (await readDebug(page)).boards[0]!.sid, frames: (await readDebug(page)).boards[0]!.framesReceived };
  const tabs0 = await tabCount(page);
  expect(await activePage(page)).toBe('heatmap');
  expect(await activeIcons(page)).toEqual(['activity-heatmap']);
  await expectSidebar(page, false);
  expect((await storedSettings(page))?.sidebarOpen ?? false).toBe(false);

  // More menu is available at 520×360; opening it or choosing another page keeps the collapsed drawer closed.
  await page.getByTestId('activity-more').click();
  await expect(page.locator('.more-pop')).toBeVisible();
  expect(await activeIcons(page)).toEqual(['activity-heatmap']);
  await expectSidebar(page, false);
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await expect(page.locator('.more-pop')).toHaveCount(0);
  expect(await tabCount(page)).toBe(tabs0 + 1);
  await expectSidebar(page, false);
  expect((await storedSettings(page))?.sidebarOpen ?? false).toBe(false);
  expect(await activeIcons(page)).toEqual(['activity-more']);
  // More item for the current page toggles the drawer open.
  await clickMore(page, 'activity-records');
  await expectSidebar(page, true);
  expect(await activePage(page)).toBe('records');
  expect((await storedSettings(page))?.sidebarOpen).toBe(true);
  expect(await tabCount(page)).toBe(tabs0 + 1);
  // Another icon (via More) while the drawer is open only navigates; the drawer stays open (rail vs drawer actions).
  await clickMore(page, 'activity-sensors');
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  await expectSidebar(page, true);
  expect((await storedSettings(page))?.sidebarOpen).toBe(true);
  expect(await tabCount(page)).toBe(tabs0 + 2);
  // Clicking the now-active sensors item in More toggles the drawer closed.
  await clickMore(page, 'activity-sensors');
  await expectSidebar(page, false);
  expect((await storedSettings(page))?.sidebarOpen).toBe(false);
  expect(await activePage(page)).toBe('sensors');

  // Keyboard Enter/Space on the primary rail: other page navigates and preserves state; current page toggles exactly once.
  await page.getByTestId('activity-heatmap').focus();
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  await expectSidebar(page, false);
  expect(await activeIcons(page)).toEqual(['activity-heatmap']);
  expect(await tabCount(page), 'existing heatmap tab is reused, not duplicated').toBe(tabs0 + 2);
  const tabsAfterEnter = await tabCount(page);
  await page.keyboard.press('Enter');
  await expectSidebar(page, true);
  expect(await activePage(page)).toBe('heatmap');
  expect(await tabCount(page)).toBe(tabsAfterEnter);
  await page.keyboard.press('Space');
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('heatmap');
  expect(await tabCount(page)).toBe(tabsAfterEnter);
  await page.keyboard.press('Space');
  await expectSidebar(page, true);
  expect(await tabCount(page)).toBe(tabsAfterEnter);
  await page.keyboard.press('Escape');
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('heatmap');
  // Backdrop click closes the open drawer.
  await page.getByTestId('activity-heatmap').click();
  await expectSidebar(page, true);
  await page.getByTestId('sidebar-backdrop').click({ position: { x: 380, y: 180 } });
  await expectSidebar(page, false);

  // Drawer-internal action: clicking a sidebar item navigates and yields the screen (drawer closes).
  await page.getByTestId('activity-heatmap').click();
  await expectSidebar(page, true);
  await page.getByTestId('choose-sim-btn').click();
  await expect(page.getByTestId('boards-page')).toBeVisible();
  await expectSidebar(page, false);
  expect(await activeIcons(page)).toEqual(['activity-boards']);
  expect((await storedSettings(page))?.sidebarOpen).toBe(false);

  // Help from another page navigates only; on the active tutorial it toggles the drawer once.
  const beforeHelp = await storageSnapshot(page);
  await page.getByTestId('activity-help').click();
  await expect(page.getByTestId('tutorial-page')).toBeVisible();
  await expectSidebar(page, false);
  expect(await storageSnapshot(page), 'help navigation writes nothing in narrow mode').toEqual(beforeHelp);
  await page.getByTestId('activity-help').click();
  await expectSidebar(page, true);
  await page.keyboard.press('Control+KeyB');
  await expectSidebar(page, false);

  // Resize does not bounce a collapsed sidebar back; a previously collapsed state survives moving between wide and narrow.
  await page.setViewportSize({ width: 1440, height: 850 });
  await page.waitForTimeout(500);
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('tutorial');
  expect(await activeIcons(page)).toEqual(['activity-tutorial']);
  await page.setViewportSize({ width: 520, height: 360 });
  await page.waitForTimeout(500);
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('tutorial');
  expect(await activeIcons(page)).toEqual(['activity-more']);
  await clickMore(page, 'activity-tutorial');
  await expectSidebar(page, true);
  await page.setViewportSize({ width: 1440, height: 850 });
  await page.waitForTimeout(400);
  await expectSidebar(page, true);
  await page.getByTestId('activity-tutorial').click();
  await expectSidebar(page, false);
  await page.setViewportSize({ width: 520, height: 360 });
  await page.waitForTimeout(400);
  await expectSidebar(page, false);

  // Keyboard in the More menu activates exactly once; other-page item keeps the state and closes the menu.
  await page.getByTestId('activity-more').click();
  const moreRecords = page.locator('.more-item[data-testid="activity-records"]');
  await moreRecords.focus();
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('records-page')).toBeVisible();
  await expect(page.locator('.more-pop')).toHaveCount(0);
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('records');
  const st = await readDebug(page);
  expect(st.boards[0]!.state).toBe('acquiring');
  expect(st.boards[0]!.sid).toBe(before.sid);
  expect(st.boards[0]!.framesReceived).toBeGreaterThan(before.frames);
  expect(st.boards[0]!.sim!.stops).toBe(0);
  await page.setViewportSize({ width: 1440, height: 850 });
  await expectSidebar(page, false);
  await page.getByTestId('tab-heatmap').click();
  await page.getByTestId('activity-heatmap').click();
  await expectSidebar(page, true);
  await stopBoard(page);
  writeEvidence('r7-sidebar-narrow-summary.json', { viewport: '520x360 -> 1440x850 -> 520x360', before, after: { state: st.boards[0]!.state, sid: st.boards[0]!.sid, frames: st.boards[0]!.framesReceived }, tabs0, errors });
  expect(errors).toEqual([]);
});

test('r7 sidebar: language, theme, tabs/palette and continuous simulation keep sidebar state and active icon', async ({ page }) => {
  test.setTimeout(150_000);
  const errors = errorsOf(page);
  const before = await startLive(page);
  const tabs0 = await tabCount(page);
  await page.keyboard.press('Control+KeyB');
  await expectSidebar(page, false);
  expect((await storedSettings(page))?.sidebarOpen).toBe(false);

  // Language switch while collapsed: sidebar stays collapsed, active icon/page unchanged.
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-language').selectOption('en');
  await page.getByTestId('settings-close').click();
  await expect(page.locator('html')).toHaveAttribute('lang', 'en');
  await expectSidebar(page, false);
  expect(await activePage(page)).toBe('heatmap');
  expect(await activeIcons(page)).toEqual(['activity-heatmap']);
  expect((await storedSettings(page))?.sidebarOpen).toBe(false);
  expect(await tabCount(page)).toBe(tabs0);
  // Other icon in English: navigate only, no sidebar write.
  const beforeRecords = await storageSnapshot(page);
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await expectSidebar(page, false);
  expect(await activeIcons(page)).toEqual(['activity-records']);
  expect(await storageSnapshot(page), 'English other-icon click writes nothing').toEqual(beforeRecords);
  // Current icon opens the sidebar once.
  await page.getByTestId('activity-records').click();
  await expectSidebar(page, true);
  expect((await storedSettings(page))?.sidebarOpen).toBe(true);
  // Applying a theme while the sidebar is open preserves the sidebar, active page and running acquisition.
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-open-theme').click();
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible();
  await page.locator('#theme-graphite').click();
  await page.waitForTimeout(380);
  await page.getByTestId('theme-apply').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'graphite');
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'graphite');
  await expectSidebar(page, true);
  expect(await activePage(page)).toBe('records');
  expect(await activeIcons(page)).toEqual(['activity-records']);
  expect((await storedSettings(page))).toMatchObject({ sidebarOpen: true, theme: 'graphite', locale: 'en' });
  await screenshot(page, 'r7-sidebar-en-graphite-open');
  // Back to Chinese while open: sidebar state persists.
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-language').selectOption('zh');
  await page.getByTestId('settings-close').click();
  await expect(page.locator('html')).toHaveAttribute('lang', 'zh-CN');
  await expectSidebar(page, true);
  expect((await storedSettings(page))?.sidebarOpen).toBe(true);
  // Palette navigation: active icon follows the real page; sidebar stays open on desktop.
  await page.keyboard.press('Control+Shift+P');
  await expect(page.getByTestId('command-palette')).toBeVisible();
  await page.getByTestId('palette-input').fill('wiring');
  await page.getByTestId('palette-item-go.wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  expect(await activeIcons(page)).toEqual(['activity-wiring']);
  await expectSidebar(page, true);
  expect((await storedSettings(page))?.sidebarOpen).toBe(true);
  // F1/tab navigation: active icon and sidebar state stay consistent.
  await page.keyboard.press('F1');
  await expect(page.getByTestId('tutorial-page')).toBeVisible();
  expect(await activeIcons(page)).toEqual(['activity-tutorial']);
  await expectSidebar(page, true);
  await page.getByTestId('tab-heatmap').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  expect(await activeIcons(page)).toEqual(['activity-heatmap']);
  await expectSidebar(page, true);
  // Current icon toggles; other icon navigates without writing.
  await page.getByTestId('activity-heatmap').click();
  await expectSidebar(page, false);
  const beforeSensors = await storageSnapshot(page);
  await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  await expectSidebar(page, false);
  expect(await storageSnapshot(page), 'other icon writes nothing after language/theme').toEqual(beforeSensors);
  await page.getByTestId('activity-sensors').click();
  await expectSidebar(page, true);
  expect((await storedSettings(page))?.sidebarOpen).toBe(true);
  // Simulation continuity across language, theme, palette/F1 and sidebar toggles.
  const st = await readDebug(page);
  expect(st.boards[0]!.state).toBe('acquiring');
  expect(st.boards[0]!.sid).toBe(before.sid);
  expect(st.boards[0]!.framesReceived).toBeGreaterThan(before.frames);
  expect(st.boards[0]!.sim!.stops).toBe(0);
  const tabs1 = await tabCount(page);
  expect(tabs1).toBeGreaterThanOrEqual(tabs0);
  await stopBoard(page);
  writeEvidence('r7-sidebar-lang-theme-summary.json', { viewport: '1440x850', before, after: { state: st.boards[0]!.state, sid: st.boards[0]!.sid, frames: st.boards[0]!.framesReceived }, tabs0, tabs1, theme: 'graphite', localeRoundTrip: ['en', 'zh'], errors });
  expect(errors).toEqual([]);
});
