// Responsive checks at 1440×850, 1280×720, 1024×640, 800×480, 520×360 with a real simulated acquisition:
// no horizontal overflow, stop control always visible, drawer/Esc behaviour; plus English/theme/font-scale screenshots.
// 响应式：五个视口检查横向溢出与停止键可见；另含英文、主题与大字号截图。
import { test, expect, type Browser, type Page } from '@playwright/test';
import { SENSOR_S04, openApp, screenshot, skipTutorial, writeEvidence } from './helpers';

const SIZES = [
  { width: 1440, height: 850 },
  { width: 1280, height: 720 },
  { width: 1024, height: 640 },
  { width: 800, height: 480 },
  { width: 520, height: 360 }
];

async function overflow(page: Page): Promise<{ sw: number; iw: number }> {
  return page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
}

test('responsive: five viewports with live acquisition, drawer, overflow and stop visibility', async ({ browser }) => {
  test.setTimeout(180_000);
  const evidence: Array<Record<string, unknown>> = [];
  for (const { width, height } of SIZES) {
    const context = await browser.newContext({ viewport: { width, height }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
    const page = await context.newPage();
    const errors: string[] = [];
    page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
    await openApp(page);
    await screenshot(page, 'viewport-' + width + 'x' + height + '-welcome');
    const o1 = await overflow(page);
    expect(o1.sw).toBeLessThanOrEqual(o1.iw + 1);
    await skipTutorial(page);
    await page.getByTestId('welcome-choose-sim').click();
    await expect(page.getByTestId('boards-page')).toBeVisible();
    await screenshot(page, 'viewport-' + width + 'x' + height + '-boards');
    await page.getByTestId('board-start-l1').click();
    await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
    // First use asks for a mapping source; cancel here, then bind S04 explicitly below.
    await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
    await page.getByTestId('onboarding-cancel').click();
    // Narrow layouts start with a closed drawer. Round 7 keeps that closed state when another rail icon is
    // clicked and lets the active Heatmap icon toggle it open; Esc/backdrop close it. Full rail/drawer matrix is
    // covered in 27-theme-preview.spec.ts and 28-sidebar-navigation.spec.ts.
    if (!(await page.getByTestId('sensor-select').isVisible().catch(() => false))) {
      await page.getByTestId('activity-heatmap').click();
      await expect(page.getByTestId('sensor-select')).toBeVisible({ timeout: 8_000 });
    }
    await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
    await expect(page.getByTestId('binding-summary')).toContainText('合成样片 9×9 子集');
    await page.getByTestId('start-acq').click();
    await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
    if (width < 980) {
      await page.keyboard.press('Escape');
      await page.waitForTimeout(350);
    }
    await expect(page.getByTestId('heatmap-valid')).toContainText('81/81', { timeout: 10_000 });
    const o2 = await overflow(page);
    expect(o2.sw).toBeLessThanOrEqual(o2.iw + 1);
    const stop = page.getByTestId('live-stop');
    await expect(stop).toBeVisible();
    await expect(stop).toBeEnabled();
    const box = await stop.boundingBox();
    expect(box).not.toBeNull();
    expect(box!.x).toBeGreaterThanOrEqual(0);
    expect(box!.y).toBeGreaterThanOrEqual(0);
    expect(box!.x + box!.width).toBeLessThanOrEqual(width + 1);
    expect(box!.y + box!.height).toBeLessThanOrEqual(height + 1);
    await screenshot(page, 'viewport-' + width + 'x' + height + '-heatmap');
    if (width === 1024) {
      // Large text (150%) at 1024×640: last columns/timeline/Chinese text/checkbox/stop key must stay usable.
      await page.getByTestId('activity-settings').click();
      for (let i = 0; i < 10; i++) await page.getByTestId('settings-font-larger').click();
      await page.getByTestId('settings-close').click();
      await expect(page.getByTestId('heatmap-page')).toBeVisible();
      await page.waitForTimeout(350);
      const o3 = await overflow(page);
      expect(o3.sw).toBeLessThanOrEqual(o3.iw + 1);
      const stop2 = page.getByTestId('live-stop');
      await expect(stop2).toBeVisible();
      const box2 = await stop2.boundingBox();
      expect(box2!.x + box2!.width).toBeLessThanOrEqual(width + 1);
      expect(box2!.y + box2!.height).toBeLessThanOrEqual(height + 1);
      await screenshot(page, 'viewport-1024x640-font150-heatmap');
      await page.getByTestId('activity-settings').click();
      await page.getByRole('button', { name: '恢复默认' }).click();
      await page.getByTestId('settings-close').click();
    }
    await stop.click();
    await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });
    expect(errors).toEqual([]);
    evidence.push({ viewport: width + 'x' + height, welcomeOverflow: o1, heatmapOverflow: o2, stopBox: box, drawerEscClosed: width < 980, errors });
    await context.close();
  }
  writeEvidence('responsive-summary.json', { sizes: evidence });
});

test('desktop visual matrix: pages, English, themes and font scale', async ({ page }) => {
  test.setTimeout(150_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await skipTutorial(page);
  await page.getByTestId('welcome-choose-sim').click();
  await expect(page.getByTestId('boards-page')).toBeVisible();
  await screenshot(page, 'desktop-01-board-center');
  await page.getByTestId('board-start-l1').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('onboarding-cancel').click();
  await expect(page.getByTestId('sensor-select')).toBeVisible();
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await page.getByTestId('start-acq').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
  await page.waitForTimeout(900);
  await screenshot(page, 'desktop-02-heatmap-zh');
  await page.getByTestId('activity-sensors').click();
  await expect(page.getByTestId('sensors-page')).toBeVisible();
  await screenshot(page, 'desktop-03-sensors');
  await page.getByTestId('sensor-tab-revisions').click();
  await screenshot(page, 'desktop-03b-sensor-revisions');
  await page.getByTestId('sensor-tab-combos').click();
  await screenshot(page, 'desktop-03c-sensor-combos');
  await page.getByTestId('activity-wiring').click();
  await expect(page.getByTestId('wiring-page')).toBeVisible();
  await screenshot(page, 'desktop-04-wiring');
  await page.getByTestId('activity-tutorial').click();
  await expect(page.getByTestId('tutorial-page')).toBeVisible();
  await screenshot(page, 'desktop-05-tutorial');
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await screenshot(page, 'desktop-06-records-empty');
  await page.getByTestId('menu-file').click();
  await page.getByTestId('cmd-file.export_current').click();
  await expect(page.getByTestId('csv-page')).toBeVisible();
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 15_000 });
  await screenshot(page, 'desktop-07-export-zh');
  await page.getByTestId('tab-heatmap').click();
  await page.getByTestId('btn-trend').click();
  await page.waitForTimeout(500);
  await screenshot(page, 'desktop-08-heatmap-trend');
  // English
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-language').selectOption('en');
  await page.getByTestId('settings-close').click();
  await page.getByTestId('tab-welcome').click();
  await expect(page.getByTestId('welcome-page')).toBeVisible();
  await screenshot(page, 'desktop-09-welcome-en');
  await page.getByTestId('tab-heatmap').click();
  await screenshot(page, 'desktop-10-heatmap-en');
  await page.getByTestId('activity-wiring').click();
  await screenshot(page, 'desktop-11-wiring-en');
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-language').selectOption('zh');
  await page.getByTestId('settings-close').click();
  // 125% and 150% font scale
  await page.getByTestId('tab-heatmap').click();
  await page.getByTestId('activity-settings').click();
  for (let i = 0; i < 5; i++) await page.getByTestId('settings-font-larger').click();
  await page.getByTestId('settings-close').click();
  await page.waitForTimeout(350);
  const o125 = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  expect(o125.sw).toBeLessThanOrEqual(o125.iw + 1);
  await screenshot(page, 'desktop-12-heatmap-font125');
  await page.getByTestId('activity-settings').click();
  for (let i = 0; i < 5; i++) await page.getByTestId('settings-font-larger').click();
  await page.getByTestId('settings-close').click();
  await page.waitForTimeout(350);
  const o150 = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
  expect(o150.sw).toBeLessThanOrEqual(o150.iw + 1);
  await expect(page.getByTestId('live-stop')).toBeVisible();
  await screenshot(page, 'desktop-13-heatmap-font150');
  await page.getByTestId('activity-settings').click();
  await page.getByRole('button', { name: '恢复默认' }).click();
  await page.getByTestId('settings-close').click();
  // Stop acquisition through the sidebar so the test leaves a clean state.
  const stopBtn = page.getByTestId('stop-board');
  await expect(stopBtn).toBeVisible();
  await stopBtn.click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });
  // Round 7: other-icon rail navigation preserves the sidebar state; clicking the now-active icon toggles it.
  await page.getByTestId('toggle-sidebar').click();
  await expect(page.locator('.sidebar')).toBeHidden();
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await expect(page.locator('.sidebar')).toBeHidden();
  await page.getByTestId('activity-records').click();
  await expect(page.locator('.sidebar')).toBeVisible();
  await expect(page.getByTestId('records-page')).toBeVisible();
  expect(errors).toEqual([]);
  writeEvidence('visual-matrix-summary.json', { overflowAt125: o125, overflowAt150: o150, errors });
});
