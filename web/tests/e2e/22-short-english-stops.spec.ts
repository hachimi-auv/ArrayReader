// Round-4 short-screen regressions (520×360, zh/en 150%): every stop control must be fully inside
// the viewport and every clipping ancestor, hit-testable, clear of output/status/toast, and clickable;
// heatmap axis labels must thin out with cell size so digits never overlap in the short canvas.
import { test, expect, type Page } from '@playwright/test';
import { openApp, readDebug, screenshot, skipTutorial, writeEvidence } from './helpers';

type Box = { x: number; y: number; width: number; height: number; right: number; bottom: number };
interface AncestorBox { tag: string; cls: string; testid: string | null; rect: Box | null; overflowX: string; overflowY: string; clips: boolean; }
interface HitSample { x: number; y: number; hitSelf: boolean; target: string | null; }
interface ControlInfo {
  present: boolean;
  rect?: Box;
  text?: string;
  fontPx?: number;
  lineHeight?: string;
  disabled?: boolean;
  inViewport?: boolean;
  ancestorClasses?: string[];
  ancestors?: AncestorBox[];
  clippingFailures?: Array<{ tag: string; cls: string }>;
  hit?: HitSample;
  hitSamples?: HitSample[];
  horizontalOverflow?: boolean;
}
interface Geometry {
  viewport: { width: number; height: number };
  scroll: { width: number; height: number };
  lang: string;
  fontScale: string;
  regions: Record<string, Box | null>;
  controls: Record<string, ControlInfo>;
  state: string;
}
interface AxisDebug {
  canvasWidth: number; canvasHeight: number; cellPx: number; gapPx: number;
  originX: number; originY: number; dispRows: number; dispCols: number;
  labelFontPx: number; minLabelGapPx: number; colStep: number; rowStep: number;
  colLabels: number[]; rowLabels: number[]; colMinGapPx: number | null; rowMinGapPx: number | null;
  colOverlap: boolean; rowOverlap: boolean;
}

const MEASURE_IDS = ['live-start', 'live-pause', 'live-record', 'live-stop-record', 'live-stop', 'live-stop-all', 'stop-all-sim'];
const STOP_IDS = ['live-stop', 'live-stop-all', 'stop-all-sim'] as const;
const REQUIRED_ANCESTORS = ['heatmap-view', 'view-host', 'main-col'];
const MIN_AXIS_GAP = 11;
const EPS = 0.51;

function intersects(a: Box, b: Box): boolean {
  return a.x < b.right - 0.01 && a.right > b.x + 0.01 && a.y < b.bottom - 0.01 && a.bottom > b.y + 0.01;
}

async function setFontAndLocale(page: Page, targetScale: number, locale: 'zh' | 'en'): Promise<void> {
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

async function collectGeometry(page: Page): Promise<Geometry> {
  return (await page.evaluate(({ ids, requiredAncestors }) => {
    const round = (n: number) => Math.round(n * 100) / 100;
    const boxOf = (el: Element | null): Box | null => {
      if (!el) return null;
      const r = el.getBoundingClientRect();
      return { x: round(r.x), y: round(r.y), width: round(r.width), height: round(r.height), right: round(r.right), bottom: round(r.bottom) };
    };
    const visible = (el: Element | null): boolean => {
      if (!el) return false;
      const r = el.getBoundingClientRect();
      const s = getComputedStyle(el);
      return r.width > 0 && r.height > 0 && s.display !== 'none' && s.visibility !== 'hidden';
    };
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const hitAt = (el: HTMLElement, x: number, y: number): HitSample => {
      const hit = document.elementFromPoint(x, y);
      return {
        x: round(x), y: round(y),
        hitSelf: Boolean(hit && (hit === el || el.contains(hit))),
        target: hit ? hit.tagName.toLowerCase() + (hit.getAttribute('data-testid') ? '[' + hit.getAttribute('data-testid') + ']' : '') + '.' + String(hit.className || '').slice(0, 60) : null
      };
    };
    const controls: Record<string, ControlInfo> = {};
    for (const id of ids) {
      const el = document.querySelector('[data-testid="' + id + '"]') as HTMLElement | null;
      if (!el || !visible(el)) { controls[id] = { present: false }; continue; }
      const r = el.getBoundingClientRect();
      const ancestors: AncestorBox[] = [];
      const ancestorClasses: string[] = [];
      let p = el.parentElement;
      while (p && p !== document.documentElement) {
        const s = getComputedStyle(p);
        const clips = s.overflowX !== 'visible' || s.overflowY !== 'visible';
        for (const cls of requiredAncestors) if (p.classList.contains(cls)) ancestorClasses.push(cls);
        if (clips || requiredAncestors.some((c) => p!.classList.contains(c)) || ['app-body', 'app-shell'].some((c) => p!.classList.contains(c))) {
          ancestors.push({ tag: p.tagName.toLowerCase(), cls: String(p.className || '').slice(0, 90), testid: p.getAttribute('data-testid'), rect: boxOf(p), overflowX: s.overflowX, overflowY: s.overflowY, clips });
        }
        p = p.parentElement;
      }
      const clippingFailures = ancestors.filter((a) => a.clips && a.rect && (r.left < a.rect.x - 0.01 || r.top < a.rect.y - 0.01 || r.right > a.rect.right + 0.01 || r.bottom > a.rect.bottom + 0.01)).map((a) => ({ tag: a.tag, cls: a.cls }));
      const cs = getComputedStyle(el);
      const inset = Math.min(6, r.width / 4);
      controls[id] = {
        present: true,
        rect: boxOf(el)!,
        text: (el.textContent || '').replace(/\s+/g, ' ').trim(),
        fontPx: Number.parseFloat(cs.fontSize),
        lineHeight: cs.lineHeight,
        disabled: 'disabled' in el ? Boolean((el as HTMLButtonElement).disabled) : false,
        inViewport: r.left >= -0.01 && r.top >= -0.01 && r.right <= vw + 0.01 && r.bottom <= vh + 0.01,
        ancestorClasses,
        ancestors,
        clippingFailures,
        hit: hitAt(el, r.x + r.width / 2, r.y + r.height / 2),
        hitSamples: [hitAt(el, r.x + inset, r.y + r.height / 2), hitAt(el, r.right - inset, r.y + r.height / 2)],
        horizontalOverflow: el.scrollWidth > el.clientWidth + 1
      };
    }
    const regions: Record<string, Box | null> = {};
    const regionSelectors: Record<string, string> = {
      view: '[data-testid="heatmap-page"]', viewHost: '.view-host', mainCol: '.main-col', toolbar: '[data-testid="heatmap-toolbar"]',
      timeline: '.heatmap-timeline', canvas: '.canvas-box', output: '.output-area', statusbar: '[data-testid="statusbar"]',
      toast: '[data-testid="toast-host"]', rawBadge: '[data-testid="heatmap-raw-mode"]'
    };
    for (const [name, sel] of Object.entries(regionSelectors)) {
      const el = document.querySelector(sel);
      regions[name] = el && visible(el) ? boxOf(el) : null;
    }
    const debug = (window as unknown as { __ARRAYREADER_DEBUG__?: { boards?: Array<{ state?: string }> } }).__ARRAYREADER_DEBUG__;
    return {
      viewport: { width: vw, height: vh },
      scroll: { width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight },
      lang: document.documentElement.lang,
      fontScale: getComputedStyle(document.documentElement).getPropertyValue('--font-scale').trim(),
      regions, controls, state: debug?.boards?.[0]?.state ?? ''
    };
  }, { ids: MEASURE_IDS, requiredAncestors: REQUIRED_ANCESTORS })) as Geometry;
}

function assertControlReachable(geo: Geometry, id: string, context: string): void {
  const c = geo.controls[id];
  expect(c && c.present, context + ': ' + id + ' must be present/visible').toBeTruthy();
  const rect = c.rect!;
  expect(c.text && c.text.length > 0, context + ': ' + id + ' must have a readable label').toBe(true);
  expect(c.fontPx!, context + ': ' + id + ' font size must be readable (>=11px)').toBeGreaterThanOrEqual(11);
  expect(c.horizontalOverflow, context + ': ' + id + ' label must not be clipped horizontally').toBe(false);
  expect(c.inViewport, context + ': ' + id + ' must be fully inside the viewport').toBe(true);
  expect(c.clippingFailures, context + ': ' + id + ' must be inside every clipping ancestor').toEqual([]);
  for (const cls of REQUIRED_ANCESTORS) {
    expect(c.ancestorClasses, context + ': ' + id + ' must be inside .' + cls).toContain(cls);
  }
  // Full border box inside every ancestor, including .heatmap-view / .view-host / .main-col.
  for (const a of c.ancestors ?? []) {
    if (!a.rect) continue;
    expect(rect.x, context + ': ' + id + ' left inside ' + a.cls).toBeGreaterThanOrEqual(a.rect.x - EPS);
    expect(rect.y, context + ': ' + id + ' top inside ' + a.cls).toBeGreaterThanOrEqual(a.rect.y - EPS);
    expect(rect.right, context + ': ' + id + ' right inside ' + a.cls).toBeLessThanOrEqual(a.rect.right + EPS);
    expect(rect.bottom, context + ': ' + id + ' bottom inside ' + a.cls).toBeLessThanOrEqual(a.rect.bottom + EPS);
  }
  // Explicitly verify against the three named clipping ancestors from the report.
  for (const key of ['view', 'viewHost', 'mainCol'] as const) {
    const r = geo.regions[key];
    expect(r, context + ': region ' + key + ' must be measurable').not.toBeNull();
    expect(rect.x, context + ': ' + id + ' left inside ' + key).toBeGreaterThanOrEqual(r!.x - EPS);
    expect(rect.y, context + ': ' + id + ' top inside ' + key).toBeGreaterThanOrEqual(r!.y - EPS);
    expect(rect.right, context + ': ' + id + ' right inside ' + key).toBeLessThanOrEqual(r!.right + EPS);
    expect(rect.bottom, context + ': ' + id + ' bottom inside ' + key).toBeLessThanOrEqual(r!.bottom + EPS);
  }
  // Hit-test the center (requirement) and two near-edge samples on the control's mid-line.
  expect(c.hit!.hitSelf, context + ': elementFromPoint(center) must hit ' + id + ' or a descendant (got ' + c.hit!.target + ')').toBe(true);
  for (const s of c.hitSamples ?? []) {
    expect(s.hitSelf, context + ': elementFromPoint(' + s.x + ',' + s.y + ') must hit ' + id + ' (got ' + s.target + ')').toBe(true);
  }
  // Never overlapped by output panel, status bar or toast.
  for (const region of ['output', 'statusbar', 'toast'] as const) {
    const rr = geo.regions[region];
    if (!rr) continue;
    expect(intersects(rect, rr), context + ': ' + id + ' must not overlap ' + region).toBe(false);
  }
}

async function assertAllStopControls(page: Page, label: string, phase: string): Promise<Geometry> {
  const geo = await collectGeometry(page);
  const context = label + '/' + phase;
  expect(geo.fontScale, context + ': font scale').toBe('1.5');
  expect(geo.lang, context + ': html lang').toBe(label.startsWith('en') ? 'en' : 'zh-CN');
  for (const id of STOP_IDS) assertControlReachable(geo, id, context);
  expect(geo.scroll.width, context + ': document must not overflow horizontally').toBeLessThanOrEqual(geo.viewport.width + 1);
  expect(geo.scroll.height, context + ': document must not overflow vertically').toBeLessThanOrEqual(geo.viewport.height + 1);
  const raw = geo.regions.rawBadge;
  expect(raw, context + ': raw-mode badge visible').not.toBeNull();
  expect(raw!.x, context + ': raw badge left in viewport').toBeGreaterThanOrEqual(-EPS);
  expect(raw!.right, context + ': raw badge right in viewport').toBeLessThanOrEqual(geo.viewport.width + EPS);
  return geo;
}

async function readAxisDebug(page: Page): Promise<AxisDebug> {
  await page.waitForFunction(() => {
    const d = (window as unknown as { __ARRAYREADER_HEATMAP_DEBUG__?: AxisDebug }).__ARRAYREADER_HEATMAP_DEBUG__;
    const box = document.querySelector('.canvas-box') as HTMLElement | null;
    return Boolean(d && box && d.canvasWidth === box.clientWidth && d.canvasHeight === box.clientHeight && d.cellPx > 0);
  }, null, { timeout: 8_000 });
  return (await page.evaluate(() => (window as unknown as { __ARRAYREADER_HEATMAP_DEBUG__?: AxisDebug }).__ARRAYREADER_HEATMAP_DEBUG__)) as AxisDebug;
}

function assertAxisDensity(axis: AxisDebug, context: string): void {
  expect(axis.dispCols, context + ': raw board columns').toBe(12);
  expect(axis.dispRows, context + ': raw board rows').toBe(12);
  expect(axis.labelFontPx, context + ': axis font stays readable').toBeGreaterThanOrEqual(10);
  expect(axis.minLabelGapPx, context + ': configured minimum label gap').toBeGreaterThanOrEqual(MIN_AXIS_GAP);
  expect(axis.colOverlap, context + ': column labels must not overlap').toBe(false);
  expect(axis.rowOverlap, context + ': row labels must not overlap').toBe(false);
  // On the 520x360 canvas cells are below the minimum label gap, so density must thin out.
  expect(axis.cellPx, context + ': short canvas cell size').toBeLessThan(MIN_AXIS_GAP);
  expect(axis.colStep, context + ': column step grows as cells shrink').toBeGreaterThanOrEqual(Math.ceil(MIN_AXIS_GAP / axis.cellPx));
  expect(axis.rowStep, context + ': row step grows as cells shrink').toBeGreaterThanOrEqual(Math.ceil(MIN_AXIS_GAP / axis.cellPx));
  expect(axis.colStep, context + ': column step > 1 on short canvas').toBeGreaterThan(1);
  expect(axis.rowStep, context + ': row step > 1 on short canvas').toBeGreaterThan(1);
  const kinds: Array<{ name: string; labels: number[]; count: number; minGap: number | null }> = [
    { name: 'column', labels: axis.colLabels, count: axis.dispCols, minGap: axis.colMinGapPx },
    { name: 'row', labels: axis.rowLabels, count: axis.dispRows, minGap: axis.rowMinGapPx }
  ];
  for (const k of kinds) {
    expect(k.labels.length, context + ': ' + k.name + ' labels thinned out').toBeLessThan(k.count);
    expect(k.labels.length, context + ': ' + k.name + ' labels kept').toBeGreaterThanOrEqual(2);
    expect(k.labels[0], context + ': ' + k.name + ' first index always labelled').toBe(1);
    expect(k.labels[k.labels.length - 1], context + ': ' + k.name + ' last index always labelled').toBe(k.count);
    for (let i = 1; i < k.labels.length; i++) {
      expect(k.labels[i]!, context + ': ' + k.name + ' labels sorted/unique').toBeGreaterThan(k.labels[i - 1]!);
    }
    const gaps = k.labels.slice(1).map((v, i) => (v - k.labels[i]!) * axis.cellPx);
    const minGap = Math.min(...gaps);
    expect(minGap, context + ': ' + k.name + ' adjacent label gap >= ' + MIN_AXIS_GAP + 'px').toBeGreaterThanOrEqual(MIN_AXIS_GAP);
    expect(k.minGap, context + ': ' + k.name + ' reported min gap').not.toBeNull();
    expect(k.minGap!, context + ': ' + k.name + ' reported min gap').toBeCloseTo(minGap, 5);
  }
}

test('520×360 en/zh 150%: stop controls fully visible, unclipped, hit-testable and clickable; axis labels thin out', async ({ browser }) => {
  test.setTimeout(240_000);
  const context = await browser.newContext({ viewport: { width: 520, height: 360 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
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
  await expect(page.getByTestId('live-start')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('live-start').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
  await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();

  const variants: Array<{ locale: 'zh' | 'en'; label: string }> = [
    { locale: 'en', label: 'en-150' },
    { locale: 'zh', label: 'zh-150' }
  ];
  const evidence: Array<Record<string, unknown>> = [];
  for (const v of variants) {
    await setFontAndLocale(page, 1.5, v.locale);
    await page.waitForTimeout(350);
    // Ensure acquiring before measuring (a stop/restart from the previous variant can leave idle).
    if ((await readDebug(page)).boards[0]!.state !== 'acquiring') {
      await page.getByTestId('live-start').click();
      await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
    }
    await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();
    await page.waitForTimeout(250);
    const acquiring = await assertAllStopControls(page, v.label, 'acquiring');
    const acquiringAxis = await readAxisDebug(page);
    assertAxisDensity(acquiringAxis, v.label + '/acquiring');

    // Exact P2 repro: pausing adds the 'View paused' toolbar badge, which used to push the wrapped
    // second timeline row below the .heatmap-view clip and under the output strip.
    await page.getByTestId('live-pause').click();
    await expect(page.getByTestId('live-pause')).toContainText(v.locale === 'zh' ? '继续实时' : 'Resume live');
    await page.waitForTimeout(300);
    const paused = await assertAllStopControls(page, v.label, 'paused');
    const pausedAxis = await readAxisDebug(page);
    assertAxisDensity(pausedAxis, v.label + '/paused');
    await screenshot(page, 'r4-short-520x360-' + v.label + '-stops');

    // Real mouse click on live-stop while paused: goes idle and Start becomes visible/enabled/reachable.
    await page.getByTestId('live-stop').click();
    await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });
    expect((await readDebug(page)).boards[0]!.state).toBe('idle');
    const start = page.getByTestId('live-start');
    await expect(start).toBeVisible();
    await expect(start).toBeEnabled();
    const afterStop = await collectGeometry(page);
    expect(afterStop.controls['live-start']?.disabled).toBe(false);
    assertControlReachable(afterStop, 'live-start', v.label + '/after-stop');

    // Restart via the real Start button.
    await start.click();
    await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring', { timeout: 12_000 });
    await expect(page.getByTestId('heatmap-raw-mode')).toBeVisible();
    await page.waitForTimeout(300);
    const restarted = await assertAllStopControls(page, v.label, 'restarted');

    // Real mouse click on live-stop-all opens the stop-all dialog; cancel leaves acquisition running.
    await page.getByTestId('live-stop-all').click();
    await expect(page.getByTestId('stop-all-dialog')).toBeVisible({ timeout: 5_000 });
    const stopAllTitle = (await page.getByTestId('stop-all-dialog').locator('h2').innerText()).trim();
    const cancelName = v.locale === 'zh' ? '取消' : 'Cancel';
    await page.getByTestId('stop-all-dialog').getByRole('button', { name: cancelName, exact: true }).click();
    await expect(page.getByTestId('stop-all-dialog')).toHaveCount(0, { timeout: 5_000 });
    await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring');
    expect((await readDebug(page)).boards[0]!.state).toBe('acquiring');

    // Real mouse click on stop-all-sim (visible for the acquiring simulated board) opens the same dialog.
    const stopSim = page.getByTestId('stop-all-sim');
    await expect(stopSim).toBeVisible();
    const stopSimText = (await stopSim.innerText()).replace(/\s+/g, ' ').trim();
    await stopSim.click();
    await expect(page.getByTestId('stop-all-dialog')).toBeVisible({ timeout: 5_000 });
    await page.getByTestId('stop-all-dialog').getByRole('button', { name: cancelName, exact: true }).click();
    await expect(page.getByTestId('stop-all-dialog')).toHaveCount(0, { timeout: 5_000 });
    await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring');
    expect((await readDebug(page)).boards[0]!.state).toBe('acquiring');

    evidence.push({
      variant: v.label,
      locale: v.locale,
      fontScale: 1.5,
      acquiring: { geometry: acquiring, axis: acquiringAxis },
      paused: { geometry: paused, axis: pausedAxis, screenshot: 'r4-short-520x360-' + v.label + '-stops.png' },
      liveStop: { clicked: true, boardStateAfter: 'idle', startEnabled: true, start: afterStop.controls['live-start'] },
      restarted: { state: restarted.state, geometry: restarted },
      liveStopAll: { clicked: true, dialogOpened: true, dialogTitle: stopAllTitle, cancelled: true, boardStateAfter: 'acquiring' },
      stopAllSim: { clicked: true, text: stopSimText, dialogOpened: true, cancelled: true, boardStateAfter: 'acquiring' }
    });
  }
  // Leave the simulated acquisition stopped cleanly.
  await page.getByTestId('live-stop').click();
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'idle', { timeout: 10_000 });
  expect(errors).toEqual([]);
  writeEvidence('short-english-stops-summary.json', {
    viewport: '520x360',
    generatedAt: new Date().toISOString(),
    assertionScope: 'en-150 and zh-150, acquiring and paused: each stop control fully inside viewport and every clipping ancestor, elementFromPoint(center) + near-edge samples hit the control, no overlap with output/statusbar/toast, labels readable, real clicks on live-stop/live-start/live-stop-all/stop-all-sim; axis labels thin with cell size.',
    variants: evidence,
    errors
  });
  await context.close();
});
