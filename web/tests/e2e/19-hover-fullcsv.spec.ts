// Round-3 delivery regressions: 520×360 large-font hover detail flip/clamp (zh/en) and full-width 86-column
// synthetic 80k-frame CSV export: cancel/retry, multi-volume links + manifest hashes, seq/index continuity, single-file alternative.
import { test, expect } from '@playwright/test';
import { createHash } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import {
  FIXTURES, SENSOR_S04, addL1, bindSensor, decodeOhmsCode, downloadByClick, openApp, parseCsvFile, readBoardBinding, readCsvSourcePerf, readDebug,
  readExportPerf, saveDownload, screenshot, SCREENSHOT_DIR, seedSyntheticRecording, skipTutorial, writeEvidence
} from './helpers';

function intersects(a: any, b: any): boolean {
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
  await page.getByTestId('settings-language').selectOption(locale);
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
  await expect(page.locator('html')).toHaveAttribute('lang', locale === 'zh' ? 'zh-CN' : 'en');
}
async function hoverCell(page: any, gridRow: number, gridCol: number, rows: number, cols: number): Promise<void> {
  const box = page.locator('.canvas-box');
  await expect(box).toBeVisible();
  const bb = await box.boundingBox();
  if (!bb) throw new Error('canvas box not measurable');
  const cell = Math.max(2, Math.floor(Math.min((bb.width - 38) / cols, (bb.height - 32) / rows)));
  const gridW = cell * cols;
  const gridH = cell * rows;
  const ox = 30 + Math.max(0, Math.floor((bb.width - 38 - gridW) / 2));
  const oy = 24 + Math.max(0, Math.floor((bb.height - 32 - gridH) / 2));
  await page.mouse.move(bb.x + ox + (gridCol + 0.5) * cell, bb.y + oy + (gridRow + 0.5) * cell);
  await page.waitForTimeout(260);
}

test('520×360 150% zh/en: bottom-right heatmap hover detail is fully inside the canvas and never covers stop controls', async ({ browser }) => {
  test.setTimeout(180_000);
  const context = await browser.newContext({ viewport: { width: 520, height: 360 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await context.newPage();
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await skipTutorial(page);
  await page.getByTestId('welcome-choose-sim').click();
  await expect(page.getByTestId('boards-page')).toBeVisible();
  await page.getByTestId('board-start-l1').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('onboarding-raw').click();
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  await page.getByTestId('live-start').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
  await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();
  const pause = page.getByTestId('live-pause');
  if (await pause.isVisible().catch(() => false)) { await pause.click(); await page.waitForTimeout(200); }
  const evidence: Array<Record<string, unknown>> = [];
  for (const variant of [{ locale: 'zh' as const, label: 'zh-150' }, { locale: 'en' as const, label: 'en-150' }]) {
    await setFontAndLocale(page, 1.5, variant.locale);
    await page.waitForTimeout(350);
    await hoverCell(page, 11, 11, 12, 12);
    const tip = page.getByTestId('heatmap-tooltip');
    await expect(tip).toBeVisible({ timeout: 5_000 });
    await expect(tip).toContainText('R12/C12');
    const geo = await page.evaluate(() => {
      const rect = (sel: string) => { const el = document.querySelector(sel) as HTMLElement | null; if (!el) return null; const r = el.getBoundingClientRect(); return { x: r.x, y: r.y, width: r.width, height: r.height, right: r.right, bottom: r.bottom }; };
      const tipEl = document.querySelector('[data-testid="heatmap-tooltip"]') as HTMLElement | null;
      return { tip: rect('[data-testid="heatmap-tooltip"]'), tipPosition: tipEl ? getComputedStyle(tipEl).position : '', canvas: rect('.canvas-box'), stop: rect('[data-testid="live-stop"]'), stopAll: rect('[data-testid="live-stop-all"]'), stopSim: rect('[data-testid="stop-all-sim"]'), vw: window.innerWidth, vh: window.innerHeight };
    });
    expect(geo.tip).not.toBeNull();
    expect(geo.canvas).not.toBeNull();
    // Popup is fixed-position (escapes the short canvas overflow clip), fully inside the viewport and flips away from stop controls.
    expect(geo.tipPosition).toBe('fixed');
    expect(geo.tip!.x).toBeGreaterThanOrEqual(0);
    expect(geo.tip!.y).toBeGreaterThanOrEqual(0);
    expect(geo.tip!.right).toBeLessThanOrEqual(geo.vw + 0.5);
    expect(geo.tip!.bottom).toBeLessThanOrEqual(geo.vh + 0.5);
    expect(geo.tip!.right).toBeLessThanOrEqual(geo.vw + 0.5);
    expect(geo.tip!.bottom).toBeLessThanOrEqual(geo.vh + 0.5);
    for (const key of ['stop', 'stopAll', 'stopSim'] as const) {
      if (geo[key]) expect(intersects(geo.tip, geo[key]), 'tooltip must not cover ' + key).toBe(false);
    }
    expect(geo.stop).not.toBeNull();
    const overflow = await page.evaluate(() => ({ sw: document.documentElement.scrollWidth, iw: window.innerWidth }));
    expect(overflow.sw).toBeLessThanOrEqual(overflow.iw + 1);
    await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'r3-hover-520x360-' + variant.label + '.png') });
    evidence.push({ variant: variant.label, tip: geo.tip, canvas: geo.canvas, stop: geo.stop, stopAll: geo.stopAll, stopSim: geo.stopSim, text: (await tip.innerText()).replace(/\s+/g, ' ').trim() });
  }
  // The stop control remains clickable while the flipped tooltip is shown.
  await hoverCell(page, 11, 11, 12, 12);
  await expect(page.getByTestId('heatmap-tooltip')).toBeVisible();
  await page.getByTestId('live-stop').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });
  await page.screenshot({ path: path.join(SCREENSHOT_DIR, 'r3-hover-520x360-after-stop.png') });
  expect(errors).toEqual([]);
  writeEvidence('short-hover-summary.json', { viewport: '520x360', variants: evidence, errors });
  await context.close();
});

test('full-width 86-column synthetic 80k CSV: cancel/retry, 2-volume links + manifest hashes, seq/index continuity, single-file alternative', async ({ page }) => {
  test.setTimeout(300_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  const downloadsSeen: string[] = [];
  page.on('download', (d) => downloadsSeen.push(d.suggestedFilename()));
  const N = 80000;
  const recId = 'rec_r3_full_80k';
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  const binding = await readBoardBinding(page);
  expect(binding.comboId).toBe('combo-9x9-1');
  await seedSyntheticRecording(page, { id: recId, frameCount: N, binding, name: 'R3 合成 80k 全宽' });
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible();
  await page.getByTestId('record-export-' + recId).click();
  await expect(page.getByTestId('csv-page')).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 120_000 });
  await expect(page.getByTestId('csv-rows')).toHaveText(String(N), { timeout: 120_000 });
  const sourcePerf = await readCsvSourcePerf(page);
  expect(sourcePerf.frameCount).toBe(N);
  expect(sourcePerf.totalMs).toBeGreaterThan(0);
  // Browser download mode splits at 32 MiB/volume; switch destination so the preview shows the real volume count.
  await page.getByTestId('csv-dest-download').click();
  await expect(page.getByTestId('csv-download-parts-hint')).toBeVisible();
  await expect(page.getByTestId('csv-volumes')).toHaveText('2', { timeout: 20_000 });
  const estimate = { volumes: '2', size: (await page.getByTestId('csv-size').innerText()).trim() };
  // --- Cancel mid-export, no links, no download; then retry the same full-width export. ---
  await page.getByTestId('csv-filename').fill('r3_full_80k');
  // Start via DOM click so this assertion is not blocked by Playwright's input ack waiting for the async export to finish.
  await page.evaluate(() => (document.querySelector('[data-testid="csv-export-download"]') as HTMLElement | null)?.click());
  await expect(page.getByTestId('export-progress')).toBeVisible({ timeout: 10_000 });
  for (let i = 0; i < 100; i++) {
    const t = await page.evaluate(() => { const d = (window as any).__ARRAYREADER_DEBUG__; return d?.exportTask ? { done: d.exportTask.framesDone, active: d.exportTask.active } : null; });
    if (t && t.done >= 1000) break;
    await page.waitForTimeout(80);
  }
  // DOM click bypasses Playwright actionability waiting on the continuously-updating progress bar; it exercises the real button handler.
  await page.evaluate(() => (document.querySelector('[data-testid="export-cancel"]') as HTMLElement | null)?.click());
  await expect(page.getByTestId('csv-result')).toBeVisible({ timeout: 30_000 });
  await expect(page.getByTestId('csv-result')).toContainText('取消');
  await expect(page.locator('[data-testid^="csv-link-"]')).toHaveCount(0);
  const afterCancel = await page.evaluate(() => { const d = (window as any).__ARRAYREADER_DEBUG__; return { phase: d?.exportTask?.phase, cancelled: d?.exportTask?.cancelled, active: d?.exportTask?.active }; });
  expect(afterCancel.active).toBe(false);
  expect(afterCancel.phase).toBe('cancelled');
  expect(afterCancel.cancelled).toBe(true);
  const downloadsAtCancel = downloadsSeen.length;
  await page.waitForTimeout(700);
  expect(downloadsSeen.length).toBe(downloadsAtCancel);
  await screenshot(page, 'r3-csv-80k-cancelled');
  // Retry: full 80k, 86 columns, 2 volumes + manifest; each CSV link must be downloaded explicitly.
  await page.getByTestId('csv-export-download').click();
  await expect(page.getByTestId('csv-result')).toBeVisible({ timeout: 120_000 });
  const resultTitle = (await page.getByTestId('csv-result-title').innerText()).trim();
  expect(resultTitle).toContain('分卷');
  const exportPerf = await readExportPerf(page);
  expect(exportPerf).not.toBeNull();
  expect(exportPerf.totalMs).toBeGreaterThan(0);
  expect(exportPerf.hashMs).toBeGreaterThan(0);
  const partFiles: Array<{ path: string; name: string; hash: string }> = [];
  for (const part of ['part_0001.csv', 'part_0002.csv']) {
    const dl = await downloadByClick(page, '[data-testid="csv-link-csv-' + part + '"]', { timeout: 30_000 });
    const out = await saveDownload(dl, 'r3_full_80k_' + part);
    partFiles.push({ path: out, name: part, hash: createHash('sha256').update(fs.readFileSync(out)).digest('hex') });
  }
  const dlManifest = await downloadByClick(page, '[data-testid="csv-link-manifest-manifest.json"]', { timeout: 30_000 });
  const manifestPath = await saveDownload(dlManifest, 'r3_full_80k_manifest.json');
  const manifest = JSON.parse(fs.readFileSync(manifestPath, 'utf8')) as any;
  expect(Array.isArray(manifest.chunks)).toBe(true);
  expect(manifest.chunks.length).toBe(2);
  const chunkByFile = new Map(manifest.chunks.map((c: any) => [c.file, c]));
  for (const pf of partFiles) {
    const chunk = chunkByFile.get(pf.name) as any;
    expect(chunk, 'manifest chunk for ' + pf.name).toBeTruthy();
    expect(chunk.sha256).toBe(pf.hash);
  }
  const tables = partFiles.map((f) => parseCsvFile(f.path));
  expect(tables.every((t) => t.columns.length === 86)).toBe(true);
  expect(tables[0]!.columns[5]).toBe('R01C01_ohm');
  expect(tables[0]!.columns[85]).toBe('R09C09_ohm');
  const allRows = tables.flatMap((t) => t.rows);
  expect(allRows.length).toBe(N);
  expect(tables[0]!.rows.length + tables[1]!.rows.length).toBe(N);
  for (let i = 0; i < allRows.length; i++) {
    if (Number(allRows[i]![0]) !== i || Number(allRows[i]![1]) !== 1000 + i) {
      throw new Error('sequence discontinuity at row ' + i + ': ' + allRows[i]!.slice(0, 2).join(','));
    }
  }
  expect(Number(manifest.chunks.reduce((a: number, c: any) => a + Number(c.data_rows), 0))).toBe(N);
  // S04 combo: S1,1 is board R5/C9 -> board index 4*12+8 = 56; deterministic synthetic code = 1000 + ((i*7 + p*13) % 60000).
  const expectedOhm = (i: number) => decodeOhmsCode(1000 + ((i * 7 + 56 * 13) % 60000));
  expect(Number(allRows[0]![5])).toBeCloseTo(expectedOhm(0), 2);
  const boundary = tables[0]!.rows.length;
  expect(Number(allRows[boundary]![5])).toBeCloseTo(expectedOhm(boundary), 2);
  expect(Number(allRows[N - 1]![5])).toBeCloseTo(expectedOhm(N - 1), 2);
  // S04 mapping: S9 is board row R2 (index 1); S9 col is board C10 (index 9) -> board index 1*12+9 = 21.
  const expectedLast = (i: number) => decodeOhmsCode(1000 + ((i * 7 + 21 * 13) % 60000));
  expect(Number(allRows[0]![85])).toBeCloseTo(expectedLast(0), 2);
  expect(Number(allRows[N - 1]![85])).toBeCloseTo(expectedLast(N - 1), 2);
  await screenshot(page, 'r3-csv-80k-two-volumes-ready');
  // --- Single-volume alternative: one ~50 MB browser download, 86 columns, all rows. ---
  await page.getByTestId('csv-volume-mode').selectOption('single');
  await expect(page.getByTestId('csv-volumes')).toHaveText('1', { timeout: 20_000 });
  const singleDl = await downloadByClick(page, '[data-testid="csv-export-download"]', { timeout: 120_000 });
  const singlePath = await saveDownload(singleDl, 'r3_full_80k_single.csv');
  await expect(page.getByTestId('csv-result')).toBeVisible({ timeout: 120_000 });
  const single = parseCsvFile(singlePath);
  expect(single.columns.length).toBe(86);
  expect(single.rows.length).toBe(N);
  expect(Number(single.rows[0]![5])).toBeCloseTo(expectedOhm(0), 2);
  expect(Number(single.rows[N - 1]![5])).toBeCloseTo(expectedOhm(N - 1), 2);
  expect(Number(single.rows[0]![0])).toBe(0);
  expect(Number(single.rows[N - 1]![0])).toBe(N - 1);
  const singlePerf = await readExportPerf(page);
  await screenshot(page, 'r3-csv-80k-single-volume');
  expect(errors).toEqual([]);
  writeEvidence('csv-fullwidth-80k-summary.json', {
    frames: N, columns: 86, estimate, cancel: afterCancel, resultTitle, sourcePerf, multiVolumePerf: exportPerf, singleVolumePerf: singlePerf,
    parts: partFiles.map((p) => ({ name: p.name, bytes: fs.statSync(p.path).size, sha256: p.hash })), manifestPath,
    single: { path: singlePath, bytes: fs.statSync(singlePath).size, rows: single.rows.length }, errors
  });
});
