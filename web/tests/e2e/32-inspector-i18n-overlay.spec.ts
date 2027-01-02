// Round 8 rework 01 (W): heatmap inspector bilingual labels, bottom-hint/tooltip/toast occlusion, and
// E2E helpers following the configured Playwright baseURL (no hardcoded 4173).
// 第 8 轮 W 返修 01：热图检查器双语标签、下方提示/悬浮提示/底部提示遮挡检查，以及 E2E 助手跟随配置的 baseURL。
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  APP_URL, SENSOR_S04, addL1, appUrl, bindSensor, clickHeatmapCell, openApp, readDebug, screenshot, skipTutorial,
  startAcq, stopBoard, writeEvidence
} from './helpers';
import { zh } from '../../src/i18n/zh';
import { en } from '../../src/i18n/en';

type Locale = 'zh' | 'en';
const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB_ROOT = path.resolve(HERE, '../..');
const RAW_KEY_RE = /\b[a-z][A-Za-z0-9]*(?:\.[A-Za-z0-9_]+)+\b/;
const SESSION_LABEL: Record<Locale, string> = { zh: '会话', en: 'Session' };
const STOP_IDS = ['live-pause', 'live-record', 'live-stop', 'live-stop-all', 'stop-all-sim'] as const;

interface BoxRect { x: number; y: number; right: number; bottom: number; width: number; height: number }
interface ToastSnapshot extends BoxRect { text: string; growClient: number; growScroll: number; truncated: boolean }
interface LayoutSnapshot {
  viewport: { w: number; h: number };
  inspector: BoxRect | null; inspectorDisplay: string; inspectorScroll: BoxRect | null; selectedCard: BoxRect | null; sessionRow: BoxRect | null;
  timeline: BoxRect | null; note: BoxRect | null; noteText: BoxRect | null; noteDisplay: string;
  output: BoxRect | null; outputCollapsed: boolean; statusbar: BoxRect | null; canvas: BoxRect | null;
  sidebar: BoxRect | null; activityBar: BoxRect | null;
  toastHost: BoxRect | null; toastHostClass: string; toastHostPointer: string; toastMore: string | null;
  toasts: ToastSnapshot[]; tooltip: BoxRect | null; tooltipText: string;
  controls: Record<string, BoxRect | null>;
  inspectorText: string; bodyText: string; htmlLang: string;
}

function overlaps(a: BoxRect | null, b: BoxRect | null): boolean {
  if (!a || !b) return false;
  return a.x < b.right - 0.5 && a.right > b.x + 0.5 && a.y < b.bottom - 0.5 && a.bottom > b.y + 0.5;
}
function inside(r: BoxRect, outer: BoxRect, tol = 0.75): boolean {
  return r.x >= outer.x - tol && r.right <= outer.right + tol && r.y >= outer.y - tol && r.bottom <= outer.bottom + tol;
}
function expectInViewport(r: BoxRect, viewport: { w: number; h: number }, label: string): void {
  expect(r.x, label + ' left inside viewport').toBeGreaterThanOrEqual(-0.5);
  expect(r.y, label + ' top inside viewport').toBeGreaterThanOrEqual(-0.5);
  expect(r.right, label + ' right inside viewport').toBeLessThanOrEqual(viewport.w + 0.5);
  expect(r.bottom, label + ' bottom inside viewport').toBeLessThanOrEqual(viewport.h + 0.5);
}

/** Switch language through the real Settings dialog so reactive i18n state and html lang are exercised. */
async function switchLocale(page: Page, locale: Locale): Promise<void> {
  await page.keyboard.press('Control+Comma');
  await expect(page.getByTestId('settings-dialog')).toBeVisible({ timeout: 5_000 });
  await page.getByTestId('settings-language').selectOption(locale);
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
  await expect(page.locator('html')).toHaveAttribute('lang', locale === 'en' ? 'en' : 'zh-CN');
}

/** Measure real browser geometry: overlays, docked toast, stop controls, inspector and bottom-hint text. */
async function readGeometry(page: Page): Promise<LayoutSnapshot> {
  return page.evaluate(() => {
    const box = (el: Element | null): BoxRect | null => {
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: r.x, y: r.y, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
    };
    const visible = (el: Element | null): BoxRect | null => {
      if (!el) return null;
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden') return null;
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.height > 0 ? { x: r.x, y: r.y, right: r.right, bottom: r.bottom, width: r.width, height: r.height } : null;
    };
    const q = (sel: string) => document.querySelector(sel) as HTMLElement | null;
    const inspector = q('[data-testid="heatmap-inspector"]');
    const sessionRow = inspector
      ? Array.from(inspector.querySelectorAll('.sel-meta > div') as NodeListOf<HTMLElement>).find((el) => /\bsid\s+\d+\s+·\s+FWD\b/.test((el.innerText || '').replace(/\s+/g, ' '))) ?? null
      : null;
    const noteEl = q('.timeline-note');
    let noteText: BoxRect | null = null;
    if (noteEl && getComputedStyle(noteEl).display !== 'none') {
      const range = document.createRange();
      range.selectNodeContents(noteEl);
      const r = range.getBoundingClientRect();
      noteText = { x: r.x, y: r.y, right: r.right, bottom: r.bottom, width: r.width, height: r.height };
    }
    const toasts = Array.from(document.querySelectorAll('[data-testid="toast-item"]') as NodeListOf<HTMLElement>)
      .filter((el) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0 && getComputedStyle(el).display !== 'none'; })
      .map((el) => {
        const r = el.getBoundingClientRect();
        const grow = el.querySelector('.grow') as HTMLElement | null;
        return {
          x: r.x, y: r.y, right: r.right, bottom: r.bottom, width: r.width, height: r.height,
          text: (el.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 120),
          growClient: grow ? grow.clientWidth : 0, growScroll: grow ? grow.scrollWidth : 0,
          truncated: grow ? grow.scrollWidth > grow.clientWidth + 1 : false
        };
      });
    const tip = q('[data-testid="heatmap-tooltip"]');
    const tipVisible = tip ? visible(tip) : null;
    const controls: Record<string, BoxRect | null> = {};
    for (const id of ['live-start', 'live-pause', 'live-record', 'live-stop-record', 'live-stop', 'live-stop-all', 'stop-all-sim']) {
      controls[id] = visible(q('[data-testid="' + id + '"]'));
    }
    const host = q('[data-testid="toast-host"]');
    const more = q('[data-testid="toast-more"]');
    return {
      viewport: { w: window.innerWidth, h: window.innerHeight },
      inspector: box(inspector), inspectorDisplay: inspector ? getComputedStyle(inspector).display : 'absent',
      inspectorScroll: box(q('.inspector-scroll')), selectedCard: box(q('.selected-card')), sessionRow: box(sessionRow),
      timeline: box(q('.heatmap-timeline')), note: box(noteEl), noteText, noteDisplay: noteEl ? getComputedStyle(noteEl).display : 'absent',
      output: box(q('.output-area')), outputCollapsed: Boolean(q('.output-area')?.classList.contains('collapsed')),
      statusbar: box(q('[data-testid="statusbar"]')), canvas: box(q('.canvas-box')),
      sidebar: visible(q('.sidebar')), activityBar: visible(q('.activity-bar')),
      toastHost: box(host), toastHostClass: host ? host.className : '', toastHostPointer: host ? getComputedStyle(host).pointerEvents : '',
      toastMore: more && visible(more) ? (more.innerText || '').trim() : null,
      toasts, tooltip: tipVisible, tooltipText: tipVisible ? (tip!.innerText || '').replace(/\s+/g, ' ').trim() : '',
      controls,
      inspectorText: inspector ? inspector.innerText : '', bodyText: document.body.innerText || '', htmlLang: document.documentElement.lang
    };
  }) as unknown as LayoutSnapshot;
}

/** Hover a grid cell with the same cell geometry as helpers.clickHeatmapCell. */
async function hoverCell(page: Page, gridRow: number, gridCol: number, rows: number, cols: number): Promise<void> {
  const bb = await page.locator('.canvas-box').boundingBox();
  if (!bb) throw new Error('canvas box not measurable');
  const cell = Math.max(2, Math.floor(Math.min((bb.width - 38) / cols, (bb.height - 32) / rows)));
  const gridW = cell * cols;
  const gridH = cell * rows;
  const ox = 30 + Math.max(0, Math.floor((bb.width - 38 - gridW) / 2));
  const oy = 24 + Math.max(0, Math.floor((bb.height - 32 - gridH) / 2));
  await page.mouse.move(bb.x + ox + (gridCol + 0.5) * cell, bb.y + oy + (gridRow + 0.5) * cell);
  await expect(page.getByTestId('heatmap-tooltip')).toBeVisible({ timeout: 5_000 });
  await page.waitForTimeout(120);
}

test('r8-rew01 i18n audit: zh/en key sets identical, placeholders aligned, every HeatmapView literal t() key exists', async () => {
  const zhDict = zh as unknown as Record<string, string>;
  const enDict = en as unknown as Record<string, string>;
  const zk = Object.keys(zhDict).sort();
  const ek = Object.keys(enDict).sort();
  expect(ek, 'zh/en key sets must be identical').toEqual(zk);
  expect(zk.length).toBeGreaterThan(1700);
  const ph = (s: string) => [...s.matchAll(/\{([a-zA-Z0-9_]+)\}/g)].map((m) => m[1]).sort().join(',');
  const phMismatch = zk.filter((k) => ph(zhDict[k]!) !== ph(enDict[k]!));
  expect(phMismatch, 'zh/en placeholder sets must match').toEqual([]);

  // Requested bilingual copy (keys are stable; comments in zh/en must stay paired).
  expect(zhDict['inspector.session']).toBe('会话');
  expect(enDict['inspector.session']).toBe('Session');
  expect(zhDict['error.profileStatusMismatch']).toBe('0x89 诊断与当前会话不一致：{reason}；已忽略该快照，不改变会话/记录语义。');
  expect(enDict['error.profileStatusMismatch']).toBe('0x89 diagnostics disagree with the current session: {reason}; the snapshot was ignored and session/recording semantics are unchanged.');
  expect(zhDict['error.identityConflict']).toContain('身份冲突');
  expect(zhDict['error.identityConflict']).toContain('已禁止开始采集');
  expect(enDict['error.identityConflict']).toContain('Board identity evidence conflicts');
  expect(zhDict['sidebar.block.identityConflict']).toContain('身份冲突');
  expect(zhDict['sidebar.block.identityConflict']).toContain('已禁止开始采集');
  expect(enDict['sidebar.block.identityConflict']).toContain('Identity evidence conflict');
  expect(zhDict['error.identityUnverified']).toContain('证据不完整或硬件观测未知');
  expect(enDict['error.identityUnverified']).toContain('incomplete evidence or unknown hardware observation');
  expect(zhDict['sidebar.block.identityUnverified']).toContain('身份证据不完整或硬件观测未知');
  expect(enDict['sidebar.block.identityUnverified']).toContain('identity evidence is incomplete or hardware observation is unknown');
  expect(zhDict['error.profileTableInvalid']).toContain('ID/模式/N/聚合/实验/单极/积分/上限');
  expect(enDict['error.profileTableInvalid']).toContain('ID/mode/N/aggregation/experimental/unipolar/integration/limits');
  expect(zhDict['csv.invalidName']).toBeTruthy();
  expect(enDict['csv.invalidName']).toBeTruthy();

  // Every literal t('...') key in HeatmapView.vue must exist in both dictionaries (dynamic prefixes handled below).
  const source = fs.readFileSync(path.join(WEB_ROOT, 'src/views/HeatmapView.vue'), 'utf8');
  const keys = new Set<string>();
  for (const m of source.matchAll(/(?<![A-Za-z0-9_$])t\(\s*(['"])([^'"]+)\1/g)) keys.add(m[2]!);
  const dynamicPrefixes = [...keys].filter((k) => k.endsWith('.')).sort();
  expect(dynamicPrefixes, 'expected dynamic key prefixes in HeatmapView').toEqual(['health.sourceKind.']);
  const literal = [...keys].filter((k) => !k.endsWith('.')).sort();
  expect(literal.length, 'HeatmapView literal t() key count').toBeGreaterThan(100);
  expect(literal.filter((k) => !(k in zhDict)), 'literal keys missing from zh').toEqual([]);
  expect(literal.filter((k) => !(k in enDict)), 'literal keys missing from en').toEqual([]);
  for (let kind = 0; kind <= 5; kind++) {
    expect(zhDict['health.sourceKind.' + kind], 'zh health.sourceKind.' + kind).toBeTruthy();
    expect(enDict['health.sourceKind.' + kind], 'en health.sourceKind.' + kind).toBeTruthy();
  }

  writeEvidence('r8rew01-32-i18n-audit.json', {
    zhKeys: zk.length, enKeys: ek.length, keySetsEqual: true, placeholderMismatchCount: phMismatch.length,
    heatmapView: { literalKeyCount: literal.length, dynamicPrefixes, missingZh: [], missingEn: [] },
    session: { zh: zhDict['inspector.session'], en: enDict['inspector.session'] },
    conflict: { zh: zhDict['error.identityConflict'], en: enDict['error.identityConflict'], sidebarZh: zhDict['sidebar.block.identityConflict'] },
    unverified: { zh: zhDict['error.identityUnverified'], en: enDict['error.identityUnverified'] },
    profileStatusMismatch: { zh: zhDict['error.profileStatusMismatch'], en: enDict['error.profileStatusMismatch'] }
  });
});

test('r8-rew01 inspector session label is readable in zh/en (no raw keys) and helpers follow the configured baseURL', async ({ page }) => {
  test.setTimeout(150_000);
  const configured = test.info().project.use.baseURL;
  expect(configured, 'Playwright project must configure use.baseURL').toBeTruthy();
  const expectedUrl = new URL(configured!).toString();
  const configuredOrigin = new URL(configured!).origin;
  expect(appUrl(), 'helpers.appUrl() must follow the configured project baseURL').toBe(expectedUrl);
  const requests: string[] = [];
  page.on('request', (req) => { try { requests.push(req.url()); } catch { /* ignore */ } });
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  // openApp must land on the configured origin/path, never jump back to the 4173 fallback when another port is configured.
  expect(new URL(page.url()).origin, 'openApp must use the configured baseURL origin').toBe(configuredOrigin);
  expect(new URL(page.url()).pathname).toBe(new URL(expectedUrl).pathname);
  if (configuredOrigin !== new URL(APP_URL).origin) {
    expect(requests.some((u) => u.includes(':4173')), 'no request may fall back to 4173 when another port is configured').toBe(false);
  }
  await addL1(page);
  await bindSensor(page, SENSOR_S04);
  await startAcq(page);
  await clickHeatmapCell(page, 1, 4, 9, 9);
  const inspector = page.getByTestId('heatmap-inspector');
  await expect(inspector).toBeVisible();
  await expect(inspector.locator('.selected-card')).toBeVisible();
  const evidence: Record<string, unknown> = {
    configuredBaseURL: expectedUrl, fallbackAPP_URL: APP_URL, pageUrl: page.url(),
    requestOrigins: Array.from(new Set(requests.map((u) => new URL(u).origin))),
    requestPaths: Array.from(new Set(requests.map((u) => new URL(u).pathname))).slice(0, 20),
    requestCount: requests.length, states: []
  };

  for (const locale of ['zh', 'en'] as const) {
    if (locale === 'en') await switchLocale(page, 'en');
    await page.waitForTimeout(250);
    const label = SESSION_LABEL[locale];
    const geom = await readGeometry(page);
    expect(geom.htmlLang).toBe(locale === 'en' ? 'en' : 'zh-CN');
    expect(geom.inspector, 'inspector visible at 1440x850').not.toBeNull();
    // Readable labels for the sample/board coordinates, raw code, pressure and the session row.
    for (const text of locale === 'zh' ? ['样片 R/C', '板端 R/C', '原始码', '压力', '会话'] : ['Sample R/C', 'Board R/C', 'Raw code', 'Pressure', 'Session']) {
      expect(geom.inspectorText, locale + ' inspector must show ' + text).toContain(text);
    }
    // The session row must show the readable label followed by the real session sid and direction.
    expect(geom.sessionRow, 'session row must be rendered').not.toBeNull();
    const rows = (await inspector.locator('.sel-meta > div').allInnerTexts()).map((s) => s.replace(/\s+/g, ' ').trim());
    const sessionLine = rows.find((s) => new RegExp('^' + label + ' sid \\d+ · FWD$').test(s));
    expect(sessionLine, 'zh/en inspector session row = readable label + sid + direction').toBeTruthy();
    const sessionDiv = inspector.locator('.sel-meta > div').filter({ hasText: label });
    await expect(sessionDiv).toHaveCount(1);
    await expect(sessionDiv.locator('.muted')).toHaveText(label);
    expect(geom.inspectorText, 'inspector must not show the raw i18n key').not.toContain('inspector.session');
    expect(geom.inspectorText, 'inspector must not show raw dotted i18n keys').not.toMatch(RAW_KEY_RE);
    // The session row is inside the scrollable inspector viewport and is not covered by any visible overlay.
    expect(inside(geom.sessionRow!, geom.inspector!), 'session row inside inspector').toBe(true);
    expect(inside(geom.sessionRow!, geom.inspectorScroll!), 'session row inside inspector scroll viewport').toBe(true);
    expectInViewport(geom.sessionRow!, geom.viewport, 'session row');
    for (const toast of geom.toasts) expect(overlaps(geom.sessionRow, toast), 'toast must not cover the inspector session row: ' + toast.text).toBe(false);
    expect(overlaps(geom.sessionRow, geom.toastHost), 'toast host must not cover the inspector session row').toBe(false);
    expect(overlaps(geom.toastHost, geom.inspector), 'docked toast must stay out of the inspector').toBe(false);
    // Wait for transient toasts to clear, then capture clean bilingual inspector screenshots.
    await page.waitForFunction(() => document.querySelectorAll('[data-testid="toast-item"]').length === 0, undefined, { timeout: 8_000 }).catch(() => {});
    await screenshot(page, 'r8rew01-32-inspector-' + locale);
    const clean = await readGeometry(page);
    expect(clean.toasts.length, 'clean screenshot after transient toasts expire').toBe(0);
    (evidence.states as unknown[]).push({
      locale, label, sessionLine, inspectorText: clean.inspectorText, toasts: clean.toasts.length,
      row: clean.sessionRow, inspector: clean.inspector, screenshot: 'r8rew01-32-inspector-' + locale + '.png'
    });
  }
  expect(requests.every((u) => new URL(u).origin === configuredOrigin), 'every request must stay on the configured origin').toBe(true);
  expect(errors, 'no page/console errors').toEqual([]);
  const board = (await readDebug(page)).boards[0]!;
  expect(board.state).toBe('acquiring');
  evidence.board = { state: board.state, sid: board.sid, framesReceived: board.framesReceived };
  writeEvidence('r8rew01-32-inspector-baseurl.json', evidence);
  await stopBoard(page);
});

test('r8-rew01 desktop heatmap: compact docked toast stays in the main status strip; no overlap with stop buttons, inspector, bottom hint, canvas, sidebar or activity bar', async ({ browser }) => {
  test.setTimeout(240_000);
  const evidence: Array<Record<string, unknown>> = [];
  const errors: string[] = [];
  for (const vp of [{ width: 1440, height: 850, label: '1440x850' }, { width: 1024, height: 640, label: '1024x640' }] as const) {
    for (const locale of ['zh', 'en'] as const) {
      const ctx = await browser.newContext({ viewport: { width: vp.width, height: vp.height }, locale: locale === 'en' ? 'en-US' : 'zh-CN', timezoneId: 'Asia/Shanghai' });
      await ctx.addInitScript((loc) => { try { localStorage.setItem('arrayreader.web.v1.settings', JSON.stringify({ locale: loc })); } catch { /* ignore */ } }, locale);
      const page = await ctx.newPage();
      page.on('pageerror', (err) => errors.push(vp.label + '/' + locale + ' PAGEERROR ' + String(err)));
      page.on('console', (msg) => { if (msg.type() === 'error') errors.push(vp.label + '/' + locale + ' CONSOLE ' + msg.text()); });
      await openApp(page);
      await expect(page.locator('html')).toHaveAttribute('lang', locale === 'en' ? 'en' : 'zh-CN');
      await addL1(page);
      await bindSensor(page, SENSOR_S04);
      await startAcq(page);
      await page.waitForTimeout(450);

      const check = async (phase: string): Promise<LayoutSnapshot> => {
        const g = await readGeometry(page);
        const host = g.toastHost!;
        expect(host, phase + ': toast host present').not.toBeNull();
        expect(g.toastHostClass, phase + ': compact + heatmap-dock classes').toContain('compact');
        expect(g.toastHostClass, phase + ': heatmap-dock class on desktop heatmap').toContain('heatmap-dock');
        expect(g.toastHostPointer, phase + ': toast host stays click-through').toBe('none');
        // Docked strip lives inside the main status-bar strip (not over sidebar/activity bar).
        expect(g.statusbar, phase + ': statusbar present').not.toBeNull();
        expect(inside(host, g.statusbar!, 1), phase + ': toast host must sit inside the main statusbar strip; host=' + JSON.stringify(host) + ' status=' + JSON.stringify(g.statusbar)).toBe(true);
        expect(host.height, phase + ': compact dock height').toBeLessThanOrEqual(24);
        expectInViewport(host, g.viewport, 'toast host');
        expect(host.x, phase + ': host starts right of sidebar').toBeGreaterThan(g.statusbar!.x);
        // No overlap with the heatmap controls, inspector, bottom hint, canvas, sidebar, activity bar.
        expect(g.timeline, phase + ': timeline present').not.toBeNull();
        expect(g.inspector, phase + ': inspector present').not.toBeNull();
        expect(g.canvas, phase + ': canvas present').not.toBeNull();
        expect(g.sidebar, phase + ': sidebar laid out at desktop width').not.toBeNull();
        expect(g.activityBar, phase + ': activity bar present').not.toBeNull();
        const regions: Record<string, BoxRect | null> = {
          timeline: g.timeline, inspector: g.inspector, canvas: g.canvas, sidebar: g.sidebar, activityBar: g.activityBar,
          bottomHintText: g.noteText, sessionRow: g.sessionRow
        };
        for (const [name, r] of Object.entries(regions)) {
          expect(overlaps(host, r), phase + ': toast host must not overlap ' + name + '; host=' + JSON.stringify(host) + ' target=' + JSON.stringify(r)).toBe(false);
        }
        for (const t of g.toasts) {
          for (const [name, r] of Object.entries(regions)) expect(overlaps(t, r), phase + ': toast must not overlap ' + name).toBe(false);
        }
        // Stop/pause/record controls: all present inside the viewport and clear of the docked toast (and each other region).
        for (const id of STOP_IDS) {
          const c = g.controls[id];
          expect(c, phase + ': control ' + id + ' visible').not.toBeNull();
          expectInViewport(c!, g.viewport, phase + ' ' + id);
          expect(overlaps(host, c), phase + ': toast host must not cover ' + id + '; host=' + JSON.stringify(host) + ' control=' + JSON.stringify(c)).toBe(false);
          for (const t of g.toasts) expect(overlaps(t, c), phase + ': toast must not cover ' + id).toBe(false);
          for (const [name, r] of Object.entries({ inspector: g.inspector, bottomHintText: g.noteText, canvas: g.canvas })) {
            expect(overlaps(c, r), phase + ': ' + id + ' must not overlap ' + name).toBe(false);
          }
        }
        // Bottom hint text is visible, inside the timeline and viewport, and not covered by any toast/host.
        expect(g.noteDisplay, phase + ': bottom hint shown on desktop').not.toBe('none');
        expect(g.noteText, phase + ': bottom hint text measured').not.toBeNull();
        expect(inside(g.noteText!, g.timeline!, 1), phase + ': bottom hint text inside timeline').toBe(true);
        expectInViewport(g.noteText!, g.viewport, 'bottom hint text');
        for (const t of g.toasts) expect(overlaps(t, g.noteText), phase + ': toast must not cover bottom hint text').toBe(false);
        // Latest toast only, with a +N indicator for merged older hints; latest text fully visible (no ellipsis clipping).
        expect(g.toasts.length, phase + ': exactly one compact toast item').toBe(1);
        expect(g.toastMore, phase + ': +N indicator').toMatch(/^\+\d+$/);
        expect(Number(g.toastMore!.slice(1)), phase + ': hidden toast count').toBeGreaterThanOrEqual(1);
        const toast = g.toasts[0]!;
        const latest = await readDebug(page);
        const board = latest.boards[0]!;
        expect(toast.text, phase + ': latest toast is the acquisition hint').toMatch(locale === 'zh' ? /采集中/ : /Acquiring/);
        expect(toast.text, phase + ': latest toast carries the real sid').toContain('sid ' + board.sid);
        expect(toast.truncated, phase + ': latest toast text must not be ellipsized; grow=' + toast.growScroll + '/' + toast.growClient + ' text=' + toast.text).toBe(false);
        expect(toast.x, phase + ': latest toast text starts inside host').toBeGreaterThanOrEqual(host.x - 0.5);
        expect(toast.right, phase + ': latest toast item inside host').toBeLessThanOrEqual(host.right + 0.5);
        await screenshot(page, 'r8rew01-32-' + vp.label + '-' + locale + '-' + phase);
        evidence.push({
          viewport: vp.label, locale, phase, outputCollapsed: g.outputCollapsed, htmlLang: g.htmlLang,
          host, hostClass: g.toastHostClass, toastMore: g.toastMore, latestToast: toast,
          controls: g.controls, inspector: g.inspector, timeline: g.timeline, bottomHintText: g.noteText,
          canvas: g.canvas, sidebar: g.sidebar, activityBar: g.activityBar, statusbar: g.statusbar,
          screenshot: 'r8rew01-32-' + vp.label + '-' + locale + '-' + phase + '.png'
        });
        return g;
      };

      const expanded = await check('toasts-expanded');
      if (vp.height === 850) {
        expect(expanded.outputCollapsed, '1440x850 starts with the output panel expanded').toBe(false);
        await page.getByTestId('output-collapse').click();
        await expect(page.locator('.output-area.collapsed')).toHaveCount(1, { timeout: 5_000 });
        // Restart acquisition so the collapsed pass checks a fresh compact acquisition hint (not a near-expiry one).
        await stopBoard(page);
        await startAcq(page);
        await page.waitForTimeout(350);
        const collapsed = await check('toasts-collapsed');
        expect(collapsed.outputCollapsed, 'output panel collapsed for the second pass').toBe(true);
      } else {
        expect(expanded.outputCollapsed, '1024x640 starts with the output panel collapsed').toBe(true);
      }
      await ctx.close();
    }
  }
  expect(errors, 'no page/console errors').toEqual([]);
  writeEvidence('r8rew01-32-desktop-occlusion.json', { assertionScope: '1440x850 expanded+collapsed, 1024x640 collapsed; zh/en; host inside main statusbar strip, no overlap with stop controls, inspector, bottom hint text, canvas, sidebar or activity bar; single compact toast +N; latest text unclipped', cases: evidence });
});

test('r8-rew01 520x360: compact toast and hover tooltip never cover stop controls, canvas or timeline; inspector stays hidden', async ({ browser }) => {
  test.setTimeout(180_000);
  const evidence: Array<Record<string, unknown>> = [];
  const errors: string[] = [];
  for (const locale of ['zh', 'en'] as const) {
    const ctx = await browser.newContext({ viewport: { width: 520, height: 360 }, locale: locale === 'en' ? 'en-US' : 'zh-CN', timezoneId: 'Asia/Shanghai' });
    await ctx.addInitScript((loc) => { try { localStorage.setItem('arrayreader.web.v1.settings', JSON.stringify({ locale: loc })); } catch { /* ignore */ } }, locale);
    const page = await ctx.newPage();
    page.on('pageerror', (err) => errors.push('520/' + locale + ' PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push('520/' + locale + ' CONSOLE ' + msg.text()); });
    await openApp(page);
    await expect(page.locator('html')).toHaveAttribute('lang', locale === 'en' ? 'en' : 'zh-CN');
    await skipTutorial(page);
    await page.getByTestId('welcome-choose-sim').click();
    await expect(page.getByTestId('boards-page')).toBeVisible();
    await page.getByTestId('board-start-l1').click();
    await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
    await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
    await page.getByTestId('onboarding-raw').click();
    await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
    await expect(page.getByTestId('live-start')).toBeVisible({ timeout: 8_000 });
    await page.getByTestId('live-start').click();
    await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
    await page.waitForTimeout(450);

    const g = await readGeometry(page);
    expect(g.inspectorDisplay, '520x360 hides the side inspector by design').toBe('none');
    expect(g.noteDisplay, '520x360 hides the bottom timeline hint by design').toBe('none');
    expect(g.toastHostClass, 'compact class without desktop heatmap-dock').toContain('compact');
    expect(g.toastHostClass, '520x360 keeps the original compact dock, not heatmap-dock').not.toContain('heatmap-dock');
    const host = g.toastHost!;
    expectInViewport(host, g.viewport, 'compact toast host');
    expect(host.height).toBeLessThanOrEqual(24);
    expect(host.bottom).toBeGreaterThan(340);
    for (const [name, r] of Object.entries({ canvas: g.canvas, timeline: g.timeline })) {
      expect(overlaps(host, r), 'compact toast must not overlap ' + name).toBe(false);
    }
    for (const id of STOP_IDS) {
      const c = g.controls[id];
      expect(c, '520x360 control ' + id + ' visible').not.toBeNull();
      expectInViewport(c!, g.viewport, '520x360 ' + id);
      expect(overlaps(host, c), 'compact toast must not cover ' + id).toBe(false);
      for (const t of g.toasts) expect(overlaps(t, c), 'toast item must not cover ' + id).toBe(false);
    }
    expect(g.toasts.length, 'one merged compact toast').toBe(1);
    expect(g.toastMore, '+N indicator at 520x360').toMatch(/^\+\d+$/);
    expect(Number(g.toastMore!.slice(1))).toBeGreaterThanOrEqual(1);
    const board = (await readDebug(page)).boards[0]!;
    expect(g.toasts[0]!.text).toMatch(locale === 'zh' ? /采集中/ : /Acquiring/);
    expect(g.toasts[0]!.text).toContain('sid ' + board.sid);
    await screenshot(page, 'r8rew01-32-520x360-' + locale);
    const beforeHover = { host, toast: g.toasts[0], controls: g.controls, canvas: g.canvas, timeline: g.timeline, toastMore: g.toastMore };

    // Hover the last cell: the tooltip must stay inside the viewport and clear of stop controls and the toast.
    await hoverCell(page, 11, 11, 12, 12);
    const h = await readGeometry(page);
    expect(h.tooltip, 'hover tooltip visible').not.toBeNull();
    expect(h.tooltipText, 'tooltip shows the hovered cell').toContain('R12/C12');
    expectInViewport(h.tooltip!, h.viewport, 'hover tooltip');
    for (const id of STOP_IDS) {
      const c = h.controls[id];
      expect(c, 'hover: control ' + id + ' visible').not.toBeNull();
      expect(overlaps(h.tooltip, c), 'hover tooltip must not cover ' + id + '; tooltip=' + JSON.stringify(h.tooltip) + ' control=' + JSON.stringify(c)).toBe(false);
      expect(overlaps(h.toastHost, c), 'compact toast must not cover ' + id + ' while hovering').toBe(false);
    }
    expect(overlaps(h.tooltip, h.toastHost), 'hover tooltip must not cover the compact toast').toBe(false);
    await screenshot(page, 'r8rew01-32-520x360-' + locale + '-hover');
    evidence.push({
      locale, viewport: '520x360', hostClass: g.toastHostClass, toastMore: g.toastMore, beforeHover,
      tooltip: h.tooltip, tooltipText: h.tooltipText, controls: h.controls, toastHost: h.toastHost,
      noteDisplay: g.noteDisplay, inspectorDisplay: g.inspectorDisplay,
      screenshots: ['r8rew01-32-520x360-' + locale + '.png', 'r8rew01-32-520x360-' + locale + '-hover.png']
    });
    await ctx.close();
  }
  expect(errors, 'no page/console errors').toEqual([]);
  writeEvidence('r8rew01-32-short-occlusion.json', { assertionScope: '520x360 zh/en: compact merged toast +N in status strip, no overlap with canvas/timeline/stop controls; hover tooltip within viewport, clear of stop controls and toast; inspector and bottom hint hidden by design', cases: evidence });
});
