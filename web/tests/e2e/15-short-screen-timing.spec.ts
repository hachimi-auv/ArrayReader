// Round-2 short-screen behaviour (520×360): merged compact toast, heatmap/stop usable, zh/en at 100/125/150%.
// Plus settings close → immediate Ctrl+B timing with focus restoration (no fixed sleeps, 5 cycles).
import { test, expect } from '@playwright/test';
import {
  SENSOR_S04, addL1, bindSensor, clickHeatmapCell, openApp, readDebug, screenshot, skipTutorial,
  startAcq, stopBoard, writeEvidence
} from './helpers';

function intersects(a: { x: number; y: number; width: number; height: number } | null, b: { x: number; y: number; width: number; height: number } | null): boolean {
  if (!a || !b) return false;
  return a.x < b.x + b.width && a.x + a.width > b.x && a.y < b.y + b.height && a.y + a.height > b.y;
}

async function setFontAndLocale(page: any, targetScale: number, locale: 'zh' | 'en'): Promise<void> {
  await page.keyboard.press('Control+Comma');
  await expect(page.getByTestId('settings-dialog')).toBeVisible({ timeout: 5_000 });
  for (let i = 0; i < 24; i++) {
    const cur = Number(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--font-scale').trim()));
    if (Math.abs(cur - targetScale) < 0.005) break;
    if (cur < targetScale) await page.getByTestId('settings-font-larger').click();
    else await page.getByTestId('settings-font-smaller').click();
  }
  const finalScale = Number(await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--font-scale').trim()));
  expect(Math.abs(finalScale - targetScale)).toBeLessThan(0.005);
  await page.getByTestId('settings-language').selectOption(locale);
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
  await expect(page.locator('html')).toHaveAttribute('lang', locale === 'zh' ? 'zh-CN' : 'en');
}

async function injectDrop(page: any): Promise<void> {
  await page.keyboard.press('Control+Shift+P');
  await expect(page.getByTestId('command-palette')).toBeVisible({ timeout: 5_000 });
  await page.getByTestId('palette-input').fill('drop');
  await expect(page.getByTestId('palette-item-simulate.drop')).toBeVisible({ timeout: 5_000 });
  await page.keyboard.press('Enter');
  await expect(page.getByTestId('command-palette')).toHaveCount(0, { timeout: 5_000 });
}

test('520×360: merged compact toast never covers heatmap or stop controls; zh/en at 100/125/150%', async ({ browser }) => {
  test.setTimeout(240_000);
  const context = await browser.newContext({ viewport: { width: 520, height: 360 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
  const page = await context.newPage();
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await screenshot(page, 'r2-short-520x360-welcome');
  await skipTutorial(page);
  await page.getByTestId('welcome-choose-sim').click();
  await expect(page.getByTestId('boards-page')).toBeVisible();
  await page.getByTestId('board-start-l1').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  // Choose explicit board-only resistance; onboarding must fit and be usable at 520×360 too.
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await screenshot(page, 'r2-short-520x360-onboarding');
  await page.getByTestId('onboarding-raw').click();
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  // Start via timeline button (drawer is closed in narrow layout).
  await expect(page.getByTestId('live-start')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('live-start').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
  await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();

  const variants: Array<{ scale: number; locale: 'zh' | 'en'; label: string }> = [
    { scale: 1, locale: 'zh', label: 'zh-100' },
    { scale: 1.25, locale: 'zh', label: 'zh-125' },
    { scale: 1.5, locale: 'zh', label: 'zh-150' },
    { scale: 1, locale: 'en', label: 'en-100' },
    { scale: 1.25, locale: 'en', label: 'en-125' },
    { scale: 1.5, locale: 'en', label: 'en-150' }
  ];
  const evidence: Array<Record<string, unknown>> = [];
  for (const v of variants) {
    await setFontAndLocale(page, v.scale, v.locale);
    // Ensure acquiring (the previous variant stopped it at the end).
    if ((await readDebug(page)).boards[0]!.state !== 'acquiring') {
      await page.getByTestId('live-start').click();
      await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
    }
    await page.waitForTimeout(300);
    // Real user actions producing three separate hints in quick succession (drop-next-frame warnings).
    await injectDrop(page);
    await injectDrop(page);
    await injectDrop(page);
    await expect(page.getByTestId('toast-item')).toHaveCount(1, { timeout: 5_000 });
    await expect(page.getByTestId('toast-host')).toHaveClass(/compact/);
    await expect(page.getByTestId('toast-more')).toBeVisible();
    await expect(page.getByTestId('toast-host')).toContainText(v.locale === 'zh' ? '丢弃下一帧' : 'drop its next frame');
    await page.waitForTimeout(120);
    const overflow = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    expect(overflow.sw).toBeLessThanOrEqual(overflow.iw + 1);
    const boxes = await page.evaluate(() => {
      const rect = (sel: string) => {
        const el = document.querySelector(sel) as HTMLElement | null;
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return { x: r.x, y: r.y, width: r.width, height: r.height };
      };
      return {
        toast: rect('[data-testid="toast-host"]'),
        stop: rect('[data-testid="live-stop"]'),
        canvas: rect('.canvas-box'),
        status: rect('[data-testid="statusbar"]')
      };
    });
    expect(boxes.toast).not.toBeNull();
    expect(boxes.stop).not.toBeNull();
    // Every visible stop control and the raw-mode badge must remain inside the viewport (no clipped "Stop all" at 150% / en).
    for (const testid of ['live-stop', 'live-stop-all', 'stop-all-sim', 'heatmap-raw-mode']) {
      const loc = page.getByTestId(testid);
      if ((await loc.count()) > 0 && (await loc.isVisible().catch(() => false))) {
        const b = await loc.boundingBox();
        expect(b, testid + ' must be measurable').not.toBeNull();
        expect(b!.x, testid + ' left in viewport').toBeGreaterThanOrEqual(0);
        expect(b!.x + b!.width, testid + ' right in viewport').toBeLessThanOrEqual(521);
        expect(b!.y + b!.height, testid + ' bottom in viewport').toBeLessThanOrEqual(361);
        expect(intersects(boxes.toast, b), testid + ' must not be covered by toast').toBe(false);
      }
    }
    expect(boxes.stop!.x).toBeGreaterThanOrEqual(0);
    expect(boxes.stop!.y).toBeGreaterThanOrEqual(0);
    expect(boxes.stop!.x + boxes.stop!.width).toBeLessThanOrEqual(521);
    expect(boxes.stop!.y + boxes.stop!.height).toBeLessThanOrEqual(361);
    expect(intersects(boxes.toast, boxes.stop), 'toast must not cover stop control').toBe(false);
    expect(intersects(boxes.toast, boxes.canvas), 'toast must not cover heatmap canvas').toBe(false);
    const hostPointer = await page.getByTestId('toast-host').evaluate((el) => getComputedStyle(el).pointerEvents);
    expect(hostPointer).toBe('none');
    const itemPointer = await page.getByTestId('toast-item').first().evaluate((el) => getComputedStyle(el).pointerEvents);
    expect(itemPointer, 'toast content must be click-through').toBe('none');
    const closePointer = await page.locator('[data-testid="toast-item"] .toast-close').first().evaluate((el) => getComputedStyle(el).pointerEvents);
    expect(closePointer, 'toast close button stays clickable').toBe('auto');
    // The heatmap remains interactive while the merged toast is visible: clicking the last cell selects it.
    const before = await readDebug(page);
    await clickHeatmapCell(page, 11, 11, 12, 12);
    const after = await readDebug(page);
    expect(after.boards[0]!.selectedRow).toBe(11);
    expect(after.boards[0]!.selectedCol).toBe(11);
    expect(after.boards[0]!.framesReceived).toBeGreaterThanOrEqual(before.boards[0]!.framesReceived);
    await screenshot(page, 'r2-short-520x360-' + v.label + '-merged-toast');
    // Stop control works (not occluded).
    await page.getByTestId('live-stop').click();
    await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });
    evidence.push({ variant: v.label, fontScale: v.scale, overflow, toastBox: boxes.toast, stopBox: boxes.stop, canvasBox: boxes.canvas, mergedCount: await page.getByTestId('toast-more').innerText().catch(() => '') });
  }

  expect(errors).toEqual([]);
  writeEvidence('short-screen-summary.json', { viewport: '520x360', variants: evidence, errors });
  await context.close();
});

test('settings close + immediate Ctrl+B: focus restored, exactly one toggle, 5 cycles (no fixed sleep)', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  await clickHeatmapCell(page, 0, 0, 9, 9); // focuses .canvas-box
  await expect(page.locator('.canvas-box')).toBeFocused();
  const cycles: Array<{ cycle: number; close: string; focusRestored: boolean; hiddenAfterFirst: boolean; visibleAfterSecond: boolean; sidebarHidden: boolean }> = [];
  for (let i = 1; i <= 5; i++) {
    await page.locator('.canvas-box').focus();
    const closeMethod = i % 2 === 1 ? 'Escape' : 'button';
    await page.keyboard.press('Control+Comma');
    await expect(page.getByTestId('settings-dialog')).toBeVisible({ timeout: 5_000 });
    const focusInsideDialog = await page.evaluate(() => Boolean(document.activeElement?.closest('[data-testid="settings-dialog"]')));
    expect(focusInsideDialog).toBe(true);
    if (closeMethod === 'Escape') {
      await page.keyboard.press('Escape');
      await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
    } else {
      await page.getByTestId('settings-close').click();
      // Deliberately no wait/sleep: the very next key must see the closed state reactively.
    }
    // Ctrl+B must toggle exactly once, immediately after closing the modal.
    await page.keyboard.press('Control+KeyB');
    let hidden = true;
    try {
      await expect(page.locator('.sidebar')).toBeHidden({ timeout: 2500 });
    } catch {
      hidden = false;
    }
    const focusRestored = await page.evaluate(() => Boolean(document.activeElement?.classList.contains('canvas-box')));
    await page.keyboard.press('Control+KeyB');
    let visible = true;
    try {
      await expect(page.locator('.sidebar')).toBeVisible({ timeout: 2500 });
    } catch {
      visible = false;
    }
    const sidebarHiddenNow = await page.evaluate(() => !document.querySelector('.sidebar')?.classList.contains('open'));
    cycles.push({ cycle: i, close: closeMethod, focusRestored, hiddenAfterFirst: hidden, visibleAfterSecond: visible, sidebarHidden: sidebarHiddenNow });
    expect(hidden, 'cycle ' + i + ': sidebar must hide after immediate Ctrl+B').toBe(true);
    expect(visible, 'cycle ' + i + ': second Ctrl+B must restore sidebar').toBe(true);
    expect(focusRestored, 'cycle ' + i + ': settings close must restore focus').toBe(true);
  }
  // Focus restoration with a click-close and no keyboard follow-up: active element must be the canvas again.
  await page.locator('.canvas-box').focus();
  await page.keyboard.press('Control+Comma');
  await expect(page.getByTestId('settings-dialog')).toBeVisible();
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
  await expect(page.locator('.canvas-box')).toBeFocused();
  await screenshot(page, 'r2-settings-closed-focus-restored');
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('settings-ctrlB-timing-summary.json', { cycles, focusRestored: true, errors });
});

test('desktop: transient ok toast sits below dialogs and is click-through; warn toast stays above dialogs', async ({ page }) => {
  test.setTimeout(150_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  // Starting acquisition emits an ok/info toast; on a fresh profile the PWA offline-ready toast and tutorial toast can stack above it.
  const okToast = page.locator('.toast.ok').filter({ hasText: '采集中' }).first();
  await expect(okToast).toBeVisible({ timeout: 5_000 });
  const infoLayers = await page.evaluate(() => {
    const host = document.querySelector('[data-testid="toast-host"]') as HTMLElement;
    const item = document.querySelector('[data-testid="toast-item"]') as HTMLElement;
    const close = item.querySelector('.toast-close') as HTMLElement;
    return {
      hostZ: getComputedStyle(host).zIndex,
      elevated: host.classList.contains('elevated'),
      itemPointer: getComputedStyle(item).pointerEvents,
      closePointer: getComputedStyle(close).pointerEvents
    };
  });
  expect(infoLayers).toMatchObject({ hostZ: '900', elevated: false, itemPointer: 'none', closePointer: 'auto' });
  // Opening Settings while the toast is still visible: the modal backdrop (1000) layers above the non-critical toast (900).
  await page.keyboard.press('Control+Comma');
  await expect(page.getByTestId('settings-dialog')).toBeVisible({ timeout: 5_000 });
  const backdropZ = await page.getByTestId('settings-dialog').evaluate((el) => getComputedStyle(el).zIndex);
  expect(Number(backdropZ), 'modal backdrop must stack above info/ok toasts').toBeGreaterThan(Number(infoLayers.hostZ));
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
  // A warning toast must stay visible above dialogs; its content still lets clicks reach controls underneath.
  await page.locator('.canvas-box').focus();
  await page.keyboard.press('Control+Shift+P');
  await expect(page.getByTestId('command-palette')).toBeVisible({ timeout: 5_000 });
  await page.getByTestId('palette-input').fill('drop');
  await page.getByTestId('palette-item-simulate.drop').click();
  await expect(page.getByTestId('command-palette')).toHaveCount(0, { timeout: 5_000 });
  const warnToast = page.locator('.toast.warn').filter({ hasText: '丢弃下一帧' }).first();
  await expect(warnToast).toBeVisible({ timeout: 5_000 });
  const warnLayers = await page.evaluate(() => {
    const host = document.querySelector('[data-testid="toast-host"]') as HTMLElement;
    const item = document.querySelector('.toast.warn') as HTMLElement;
    return { hostZ: getComputedStyle(host).zIndex, elevated: host.classList.contains('elevated'), itemPointer: getComputedStyle(item).pointerEvents };
  });
  expect(warnLayers).toMatchObject({ hostZ: '1210', elevated: true, itemPointer: 'none' });
  await page.keyboard.press('Control+Comma');
  await expect(page.getByTestId('settings-dialog')).toBeVisible({ timeout: 5_000 });
  await expect(warnToast).toBeVisible();
  // The warning toast is above the dialog (1210 > 1000) but is click-through, so the footer button can still be clicked.
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
  writeEvidence('toast-layering-summary.json', { infoLayers, backdropZ, warnLayers, errors });
  await stopBoard(page);
  expect(errors).toEqual([]);
});
