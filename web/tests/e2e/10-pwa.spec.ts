// PWA: app-shell cache, offline reload + offline simulation, install dismissal, cache isolation, and update gating.
// 离线应用外壳、离线可用、安装拒绝持久化、缓存隔离；新版本仅在空闲且用户确认后激活。
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { addL1, bindSensor, SENSOR_S04, openApp, readDebug, screenshot, skipTutorial, startAcq, stopBoard, waitFor, writeEvidence } from './helpers';

async function waitForController(page: Page): Promise<void> {
  await page.waitForFunction(() => Boolean(navigator.serviceWorker.controller), null, { timeout: 20_000 });
}

async function cacheInfo(page: Page): Promise<{ keys: string[]; entries: number; paths: string[] }> {
  return page.evaluate(async () => {
    const keys = await caches.keys();
    let entries = 0;
    let paths: string[] = [];
    for (const key of keys) {
      const cache = await caches.open(key);
      const reqs = await cache.keys();
      entries += reqs.length;
      if (paths.length === 0) paths = reqs.map((r) => new URL(r.url).pathname);
    }
    return { keys, entries, paths };
  });
}

test('PWA: offline app shell works, caches stay scoped, install can be dismissed', async ({ page, context }) => {
  test.setTimeout(120_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await waitForController(page);
  await page.waitForFunction(() => navigator.serviceWorker.ready.then(() => true), null, { timeout: 15_000 });
  const initial = await cacheInfo(page);
  expect(initial.keys.length).toBe(1);
  expect(initial.keys[0]).toMatch(/^arrayreader-web-shell-[0-9a-f]{16}$/);
  expect(initial.entries).toBeGreaterThanOrEqual(18);
  expect(initial.paths.every((p) => p.startsWith('/ArrayReader/'))).toBe(true);
  expect(initial.paths).toContain('/ArrayReader/index.html');
  expect(initial.paths).toContain('/ArrayReader/manifest.webmanifest');
  // The cache contains only the static app shell, never recordings/CSV exports (there is no HTTP API or user upload).
  expect(initial.paths.some((p) => /blob|frames\.bin|index\.jsonl|manifest\.json$|backup|recording/i.test(p))).toBe(false);
  await screenshot(page, 'pwa-01-online-shell-cached');

  // Install banner + "do not install, keep using web" persists.
  await page.evaluate(() => {
    const e = new Event('beforeinstallprompt') as Event & { prompt?: () => Promise<void>; userChoice?: Promise<{ outcome: string }> };
    e.prompt = async () => undefined;
    e.userChoice = Promise.resolve({ outcome: 'dismissed' });
    window.dispatchEvent(e);
  });
  await expect(page.getByTestId('install-banner')).toBeVisible();
  await screenshot(page, 'pwa-02-install-banner');
  await page.getByTestId('install-dismiss').click();
  await expect(page.getByTestId('install-banner')).toHaveCount(0);
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('arrayreader.web.v1.settings') || '{}').installDismissed)).toBe(true);

  // Go offline and reload: the app shell must load from cache and remain fully usable.
  await context.setOffline(true);
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId('offline-banner')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('install-banner')).toHaveCount(0);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81', { timeout: 10_000 });
  const state = await waitFor(page, (s) => s.boards[0]!.framesReceived >= 20, 10_000);
  expect(state.boards[0]!.state).toBe('acquiring');
  await screenshot(page, 'pwa-03-offline-acquiring');
  await stopBoard(page);
  const offlineCache = await cacheInfo(page);
  expect(offlineCache.keys).toEqual(initial.keys);
  expect(offlineCache.paths.every((p) => p.startsWith('/ArrayReader/'))).toBe(true);
  // Back online: banner clears.
  await context.setOffline(false);
  await expect(page.getByTestId('offline-banner')).toHaveCount(0, { timeout: 10_000 });
  expect(errors).toEqual([]);
  writeEvidence('pwa-offline-summary.json', {
    cacheKeys: initial.keys, cachedEntries: initial.entries, cachedPathsSample: initial.paths.slice(0, 12),
    offlineReloadOk: true, offlineFramesReceived: state.boards[0]!.framesReceived, installDismissedPersisted: true, errors
  });
});

test('PWA: new version waits; update blocked while recording, activates only on idle user click', async ({ page }) => {
  test.setTimeout(120_000);
  const distSw = path.resolve(process.cwd(), 'dist/sw.js');
  const originalSw = fs.readFileSync(distSw, 'utf8');
  const oldHash = (originalSw.match(/const CACHE_NAME = CACHE_PREFIX \+ "([0-9a-f]{16})";/) ?? [])[1];
  expect(oldHash).toBeTruthy();
  let restored = false;
  const restore = () => { if (!restored) { fs.writeFileSync(distSw, originalSw, 'utf8'); restored = true; } };
  try {
    await openApp(page);
    await waitForController(page);
    const oldKeys = (await cacheInfo(page)).keys;
    expect(oldKeys.length).toBe(1);
    // Publish a byte-different SW for the same app version (same precache list, new cache name).
    const newHash = 'f'.repeat(16);
    const updatedSw = originalSw.replace('const CACHE_NAME = CACHE_PREFIX + "' + oldHash + '";', 'const CACHE_NAME = CACHE_PREFIX + "' + newHash + '";');
    expect(updatedSw).not.toBe(originalSw);
    fs.writeFileSync(distSw, updatedSw, 'utf8');
    await page.evaluate(async () => {
      const reg = await navigator.serviceWorker.getRegistration();
      await reg?.update();
    });
    await expect(page.getByTestId('update-banner')).toBeVisible({ timeout: 20_000 });
    await expect(page.getByTestId('update-banner')).toContainText('新版本已就绪');
    await expect(page.getByTestId('update-now')).toBeEnabled();
    await screenshot(page, 'pwa-04-update-ready');

    // Busy: recording → update must be blocked and the button disabled; no reload may happen.
    await addL1(page);
    await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
    await startAcq(page);
    await page.getByTestId('record-start').click();
    await expect(page.getByTestId('record-stop')).toBeVisible();
    await expect(page.getByTestId('update-now')).toBeDisabled();
    await expect(page.getByTestId('update-banner')).toContainText('当前正在采集、录制或导出');
    await page.waitForTimeout(600);
    let state = await readDebug(page);
    expect(state.boards[0]!.state).toBe('acquiring');
    await screenshot(page, 'pwa-05-update-blocked-while-recording');
    // Stop recording (draft kept) and stop the board: update becomes available.
    await page.getByTestId('record-stop').click();
    await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
    await page.getByTestId('record-stop-later').click();
    await stopBoard(page);
    await expect(page.getByTestId('update-now')).toBeEnabled({ timeout: 10_000 });
    await screenshot(page, 'pwa-06-update-ready-idle');
    // Clicking activates the waiting worker and reloads once idle.
    await page.getByTestId('update-now').click();
    await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 20_000 });
    await waitForController(page);
    await expect(page.getByTestId('update-banner')).toHaveCount(0);
    const newKeys = (await cacheInfo(page)).keys;
    expect(newKeys.length).toBe(1);
    expect(newKeys[0]).toBe('arrayreader-web-shell-' + newHash);
    expect(newKeys).not.toEqual(oldKeys);
    // Shell still works after the update (offline-ready).
    await page.waitForFunction(() => navigator.serviceWorker.ready.then(() => true), null, { timeout: 15_000 });
    await screenshot(page, 'pwa-07-after-update');
    writeEvidence('pwa-update-summary.json', {
      oldCache: oldKeys, newCache: newKeys, blockedWhileRecording: true, activatedAfterIdleClick: true,
      note: 'A byte-different sw.js (new cache name) was served from the same origin to simulate a new release. The Next build approach was not deployed to GitHub Pages in this round.'
    });
  } finally {
    restore();
  }
});
