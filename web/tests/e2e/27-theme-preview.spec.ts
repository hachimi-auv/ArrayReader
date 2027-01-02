// Round 7: theme preview stability and workbench-only wipe.
// 主题试色：仅工作台参与揭色，选色弹窗/遮罩保持进入时配色、同一 DOM 与稳定几何/焦点。
import { test, expect, type Page } from '@playwright/test';
import {
  SENSOR_S04, addL1, bindSensor, openApp, readDebug, readLocal, screenshot, skipTutorial, startAcq, stopBoard, waitFor, writeEvidence
} from './helpers';

const SETTINGS_KEY = 'arrayreader.web.v1.settings';
const NAMES: Record<string, string> = {
  lavender: '浅色 · HRS 浅紫', graphite: '深色 · 石墨', contrast: '高对比度 · 黑',
  'contrast-light': '高对比度 · 白', dune: '浅色 · 暖砂', pine: '深色 · 松林', rosewood: '浅色 · 蔷薇'
};
const scope = (page: Page) => page.getByTestId('workbench-theme-scope');
const rootTheme = (page: Page) => page.evaluate(() => document.documentElement.dataset.theme || null);
const scopeTheme = (page: Page) => scope(page).getAttribute('data-theme');
const wipeDir = (page: Page) => page.evaluate(() => document.documentElement.dataset.themeWipe || null);

function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  return errors;
}

async function waitWipe(page: Page, dir: 'in' | 'out'): Promise<void> {
  await page.waitForFunction((d) => document.documentElement.dataset.themeWipe === d, dir, { timeout: 2500 });
}
async function waitIdle(page: Page): Promise<void> {
  await page.waitForFunction(
    () => !document.documentElement.dataset.themeWipe && !document.getAnimations().some((a) => Boolean((a as unknown as { effect?: { pseudoElement?: string } }).effect?.pseudoElement)),
    null, { timeout: 4000 }
  );
}

async function startLive(page: Page) {
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  const st = await waitFor(page, (s) => Boolean(s.boards[0] && s.boards[0].framesReceived >= 8), 15_000);
  if (!(await page.getByTestId('output-list').isVisible().catch(() => false))) {
    await page.keyboard.press('Control+KeyJ');
    await expect(page.getByTestId('output-list')).toBeVisible();
  }
  await expect(page.locator('.sidebar')).toBeVisible();
  await expect(page.getByTestId('output-list')).not.toBeEmpty();
  await expect(page.getByTestId('heatmap-page')).toBeVisible();
  return st;
}

async function waitModalSettled(page: Page): Promise<void> {
  await page.waitForFunction(() => {
    const d = document.querySelector<HTMLElement>('[data-testid=theme-picker-dialog]');
    if (!d) return false;
    return d.getAnimations().every((a) => a.playState !== 'running');
  }, null, { timeout: 3_000 });
}

async function openPicker(page: Page): Promise<void> {
  await page.getByTestId('activity-settings').click();
  await expect(page.getByTestId('settings-dialog')).toBeVisible();
  await page.getByTestId('settings-open-theme').click();
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible();
  await page.waitForTimeout(180);
  await waitModalSettled(page);
}

async function cardBoxes(page: Page, ids: string[]): Promise<Record<string, { x: number; y: number; width: number; height: number }>> {
  const out: Record<string, { x: number; y: number; width: number; height: number }> = {};
  for (const id of ids) {
    const b = await page.locator('#theme-' + id).boundingBox();
    if (!b) throw new Error('no bounding box for #theme-' + id);
    out[id] = b;
  }
  return out;
}
function centerOf(b: { x: number; y: number; width: number; height: number }): [number, number] {
  return [b.x + b.width / 2, b.y + b.height / 2];
}

async function moveToCard(page: Page, id: string): Promise<void> {
  const loc = page.locator('#theme-' + id);
  await loc.scrollIntoViewIfNeeded();
  const b = await loc.boundingBox();
  if (!b) throw new Error('no bounding box for #theme-' + id);
  await page.mouse.move(b.x + b.width / 2, b.y + b.height / 2);
}

async function leaveGrid(page: Page): Promise<void> {
  await page.locator('.theme-modal .hint').hover();
}

async function modalState(page: Page) {
  return page.evaluate(() => {
    const d = document.querySelector<HTMLElement>('[data-testid=theme-picker-dialog]');
    if (!d) throw new Error('no theme picker dialog');
    const cs = getComputedStyle(d);
    const body = document.querySelector<HTMLElement>('.theme-body')!;
    const backdrop = document.querySelector<HTMLElement>('.theme-backdrop')!;
    const rect = d.getBoundingClientRect();
    const active = document.activeElement as HTMLElement | null;
    return {
      ref: d.dataset.r7ref || null, connected: d.isConnected,
      rect: [rect.x, rect.y, rect.width, rect.height].map((v) => Math.round(v * 100) / 100),
      bg: cs.backgroundColor, color: cs.color, border: cs.borderTopColor, shadow: cs.boxShadow,
      bodyBg: getComputedStyle(body).backgroundColor,
      backdropBg: getComputedStyle(backdrop).backgroundColor,
      rootTheme: document.documentElement.dataset.theme || null,
      rootScheme: getComputedStyle(document.documentElement).colorScheme,
      dialogScheme: cs.colorScheme,
      scrollTop: body.scrollTop, scrollHeight: body.scrollHeight,
      focus: active?.id || active?.getAttribute('data-testid') || active?.tagName || null,
      activeCard: d.querySelector('.theme-card.active')?.id || null,
      lockedCard: d.querySelector('.theme-card.locked')?.id || null
    };
  });
}

function stable(s: Awaited<ReturnType<typeof modalState>>) {
  return {
    ref: s.ref, connected: s.connected, rect: s.rect, bg: s.bg, color: s.color, border: s.border, shadow: s.shadow,
    bodyBg: s.bodyBg, backdropBg: s.backdropBg, rootTheme: s.rootTheme, rootScheme: s.rootScheme,
    dialogScheme: s.dialogScheme, scrollTop: s.scrollTop, scrollHeight: s.scrollHeight
  };
}

async function tagDialog(page: Page): Promise<void> {
  await page.evaluate(() => { (document.querySelector('[data-testid=theme-picker-dialog]') as HTMLElement).dataset.r7ref = 'picker-1'; });
}

test('r7 theme: workbench-only preview with stable picker through hover, lock, leave and cancel', async ({ page }) => {
  test.setTimeout(120_000);
  const errors = trackErrors(page);
  const st0 = await startLive(page);
  const before = { sid: st0.boards[0]!.sid, frames: st0.boards[0]!.framesReceived };
  await openPicker(page);
  await tagDialog(page);
  const base = await modalState(page);
  expect(base.ref, 'dialog node tagged').toBe('picker-1');
  expect(base.rootTheme, 'root keeps committed lavender').toBe('lavender');
  expect(base.bg, 'picker panel committed').toBe('rgb(255, 255, 255)');
  expect(base.color, 'picker text committed').toBe('rgb(48, 40, 62)');
  expect(base.rootScheme, 'native color-scheme committed').toBe('light');
  expect(base.focus, 'focus starts on locked card').toBe('theme-lavender');
  expect(await page.getByTestId('theme-locked-badge').innerText()).toContain(NAMES.lavender);
  expect(await page.getByTestId('theme-apply').innerText()).toContain(NAMES.lavender);

  // Hover dwell (80–120 ms): perform the quick cross entirely inside the page so CPU contention cannot
  // stretch the gap past the 100 ms dwell. Both synthetic mousemoves and the wipe/transition timestamps are
  // measured in-page; the real pointer is moved into the grid afterwards so the later leave is a genuine
  // mouseleave. Cross-process 15 ms assertions here used to flake under parallel workers.
  const boxes = await cardBoxes(page, ['graphite', 'contrast-light']);
  const cross = await page.evaluate(async () => {
    const root = document.documentElement;
    const scopeEl = () => document.querySelector('.workbench-theme-scope')?.getAttribute('data-theme') || null;
    const t0 = performance.now();
    const rec: { at55: { wipe: string | null; scope: string | null } | null; secondAt: number; wipeAt: number | null; wipe: string | null; scopeAt: string | null; anims: Array<{ name: string; pseudo: string; state: string }>; legacy: number } = { at55: null, secondAt: 0, wipeAt: null, wipe: null, scopeAt: null, anims: [], legacy: 0 };
    const a = document.getElementById('theme-graphite')!;
    const b = document.getElementById('theme-contrast-light')!;
    a.dispatchEvent(new MouseEvent('mousemove', { bubbles: true }));
    await new Promise((r) => setTimeout(r, 55));
    rec.at55 = { wipe: root.dataset.themeWipe || null, scope: scopeEl() };
    b.dispatchEvent(new MouseEvent('mousemove', { bubbles: true }));
    rec.secondAt = performance.now() - t0;
    const deadline = performance.now() + 2000;
    while (!root.dataset.themeWipe && performance.now() < deadline) await new Promise((r) => setTimeout(r, 5));
    rec.wipe = root.dataset.themeWipe || null;
    rec.wipeAt = performance.now() - t0;
    rec.scopeAt = scopeEl();
    // Sample the native View Transition pseudo animations while they are alive.
    const animDeadline = performance.now() + 800;
    while (performance.now() < animDeadline && rec.anims.length === 0) {
      for (const anim of document.getAnimations()) {
        const pseudo = (anim as unknown as { effect?: { pseudoElement?: string } }).effect?.pseudoElement || '';
        if (pseudo) rec.anims.push({ name: (anim as unknown as { animationName?: string }).animationName || '', pseudo, state: anim.playState });
      }
      if (document.querySelector('.arrayreader-theme-wipe')) rec.legacy++;
      if (rec.anims.length === 0) await new Promise((r) => requestAnimationFrame(r));
    }
    // data-theme-wipe is set just before startViewTransition; the scope itself switches inside the
    // update callback (a frame later). Wait for the new scope so a loaded machine cannot race this read.
    const scopeDeadline = performance.now() + 900;
    while (scopeEl() !== 'contrast-light' && performance.now() < scopeDeadline) await new Promise((r) => setTimeout(r, 5));
    rec.scopeAt = scopeEl();
    return rec;
  });
  expect(cross.at55?.wipe, 'no wipe before the 100 ms dwell').toBeNull();
  expect(cross.at55?.scope, 'workbench still committed before the dwell').toBe('lavender');
  expect(cross.wipe, 'preview starts for the last hovered card').toBe('in');
  expect(cross.scopeAt, 'last hovered card previews').toBe('contrast-light');
  expect(cross.wipeAt! - cross.secondAt, 'dwell waits ~100 ms after the last card change, never instant').toBeGreaterThanOrEqual(70);
  expect(cross.anims.some((a) => a.pseudo === '::view-transition-new(root)' && a.name === 'theme-wipe-in'), 'native workbench clip reveal used (no DOM overlay)').toBe(true);
  expect(cross.legacy, 'no legacy solid overlay element').toBe(0);
  // The window-level leave tracker restores on real pointer movement outside the grid, so the later
  // leaveGrid() works even though the synthetic cross never moved the real pointer into a card.
  expect(await rootTheme(page), 'root untouched during preview').toBe('lavender');
  const mid = await modalState(page);
  expect(stable(mid), 'modal stable at mid-wipe').toEqual(stable(base));
  expect(mid.focus, 'focus does not move on hover').toBe('theme-lavender');
  expect(await page.getByTestId('theme-preview-badge').innerText()).toContain(NAMES['contrast-light']);
  expect(await page.getByTestId('theme-locked-badge').innerText()).toContain(NAMES.lavender);
  expect(await page.getByTestId('theme-apply').innerText(), 'apply names the locked theme').toContain(NAMES.lavender);
  expect(await page.locator('.arrayreader-theme-wipe').count(), 'no legacy solid overlay').toBe(0);
  await screenshot(page, 'r7-theme-mid-forward');
  await page.waitForTimeout(110);
  await screenshot(page, 'r7-theme-mid2-forward');
  await waitIdle(page);
  expect(await scopeTheme(page)).toBe('contrast-light');
  expect(await rootTheme(page)).toBe('lavender');
  let now = await modalState(page);
  expect(stable(now), 'modal stable after preview settles').toEqual(stable(base));

  // Leaving the cards restores the locked candidate right→left.
  await leaveGrid(page);
  await waitWipe(page, 'out');
  expect(await scopeTheme(page), 'reverse restores locked theme').toBe('lavender');
  expect(await rootTheme(page)).toBe('lavender');
  const rev = await modalState(page);
  expect(stable(rev), 'modal stable during reverse').toEqual(stable(base));
  expect(rev.focus, 'focus stays on locked card during reverse').toBe('theme-lavender');
  await screenshot(page, 'r7-theme-mid-reverse');
  await waitIdle(page);
  expect(await wipeDir(page)).toBeNull();
  expect(await page.getByTestId('theme-preview-badge').count()).toBe(0);

  // Clicking a card locks it (no persistence) and updates the marker, button text and focus.
  await page.locator('#theme-graphite').click();
  await waitIdle(page);
  expect(await scopeTheme(page)).toBe('graphite');
  expect(await rootTheme(page)).toBe('lavender');
  expect(await page.getByTestId('theme-locked-badge').innerText()).toContain(NAMES.graphite);
  expect(await page.getByTestId('theme-apply').innerText()).toContain(NAMES.graphite);
  now = await modalState(page);
  expect(stable(now), 'modal geometry/colors unchanged by lock').toEqual(stable(base));
  expect(now.focus, 'click focuses locked card').toBe('theme-graphite');
  expect(now.lockedCard).toBe('theme-graphite');
  expect(JSON.parse((await readLocal(page, SETTINGS_KEY)) || '{}').theme, 'lock is not persisted').toBe('lavender');

  // Previewing another card does not change the locked candidate/button; leaving restores graphite.
  await moveToCard(page, 'contrast-light');
  await waitWipe(page, 'in');
  expect(await scopeTheme(page)).toBe('contrast-light');
  expect(await page.getByTestId('theme-locked-badge').innerText()).toContain(NAMES.graphite);
  expect(await page.getByTestId('theme-apply').innerText()).toContain(NAMES.graphite);
  await waitIdle(page);
  await leaveGrid(page);
  await waitWipe(page, 'out');
  await waitIdle(page);
  expect(await scopeTheme(page)).toBe('graphite');
  expect(await rootTheme(page)).toBe('lavender');
  expect(await page.getByTestId('theme-preview-badge').count()).toBe(0);

  // Cancel closes the picker, wipes the workbench back to entry theme and writes nothing.
  await page.getByTestId('theme-cancel').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await waitIdle(page);
  expect(await scopeTheme(page), 'cancel restores entry theme').toBe('lavender');
  expect(await rootTheme(page)).toBe('lavender');
  expect(await wipeDir(page)).toBeNull();
  expect(await page.locator('.arrayreader-theme-wipe').count()).toBe(0);
  expect(JSON.parse((await readLocal(page, SETTINGS_KEY)) || '{}').theme).toBe('lavender');

  // Running acquisition was never interrupted or restarted by preview/lock/cancel.
  await waitFor(page, (s) => Boolean(s.boards[0] && s.boards[0].framesReceived > before.frames), 10_000);
  const st1 = await readDebug(page);
  expect(st1.boards[0]!.state).toBe('acquiring');
  expect(st1.boards[0]!.sid).toBe(before.sid);
  expect(st1.boards[0]!.sim!.stops).toBe(0);
  await stopBoard(page);
  writeEvidence('r7-theme-preview-summary.json', {
    mode: 'normal-motion', viewport: '1440x850', before, after: { state: st1.boards[0]!.state, sid: st1.boards[0]!.sid, frames: st1.boards[0]!.framesReceived, simStops: st1.boards[0]!.sim!.stops },
    baseline: base, midPreview: mid, midReverse: rev, locked: now,
    notes: 'Only workbench-theme-scope previewed; root/modal stayed lavender. Hover dwell 100 ms, wipe 280 ms; reverse on leave; cancel restored entry theme; picker DOM node/rect/colors/scroll/focus stable.'
  });
  // Regression: during an active reveal Chrome dispatches mousemove with target <html>; a real move onto a
  // card must still count as inside the grid (by coordinates) and must not snap the preview back to the lock.
  await openPicker(page);
  await moveToCard(page, 'graphite');
  await waitWipe(page, 'in');
  await moveToCard(page, 'contrast-light');
  await page.waitForTimeout(240);
  expect(await page.getByTestId('theme-preview-badge').count(), 'move over a card during reveal keeps the preview').toBe(1);
  expect(await rootTheme(page), 'root stays committed while moving over cards during reveal').toBe('lavender');
  await page.keyboard.press('Escape');
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await waitIdle(page);
  expect(await scopeTheme(page)).toBe('lavender');
  expect(await wipeDir(page)).toBeNull();
  expect(errors).toEqual([]);
});

test('r7 theme: locked-only apply, apply during animation, cancel paths, rapid sweep, reopen and reload', async ({ page }) => {
  test.setTimeout(150_000);
  const errors = trackErrors(page);
  await openApp(page);
  await skipTutorial(page);

  // 1) Hover preview is never persisted; another setting saved during preview keeps the committed theme.
  await openPicker(page);
  await tagDialog(page);
  const base = await modalState(page);
  await moveToCard(page, 'graphite');
  await waitWipe(page, 'in');
  expect(await scopeTheme(page)).toBe('graphite');
  expect(await rootTheme(page)).toBe('lavender');
  expect(JSON.parse((await readLocal(page, SETTINGS_KEY)) || '{}').theme ?? 'lavender').toBe('lavender');
  const outputBefore = await page.evaluate(() => JSON.parse(localStorage.getItem('arrayreader.web.v1.settings') || '{}').outputVisible);
  await page.evaluate(() => (document.querySelector('[data-testid="toggle-output"]') as HTMLElement).click());
  await page.waitForTimeout(100);
  const storedOther = JSON.parse((await readLocal(page, SETTINGS_KEY)) || '{}');
  expect(storedOther.theme, 'other setting save keeps committed theme').toBe('lavender');
  expect(storedOther.outputVisible).toBe(!outputBefore);
  await page.evaluate(() => (document.querySelector('[data-testid="toggle-output"]') as HTMLElement).click());
  expect(await scopeTheme(page), 'preview survives unrelated setting write').toBe('graphite');
  await waitIdle(page);

  // 2) Apply while only hovering commits the LOCKED candidate (lavender), not the hover preview.
  expect(await page.getByTestId('theme-apply').innerText()).toContain(NAMES.lavender);
  await page.getByTestId('theme-apply').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await waitIdle(page);
  expect(await rootTheme(page), 'apply commits locked, not hover').toBe('lavender');
  expect(await scopeTheme(page)).toBe('lavender');
  expect(JSON.parse((await readLocal(page, SETTINGS_KEY)) || '{}').theme).toBe('lavender');
  expect(await wipeDir(page)).toBeNull();

  // 3) Lock graphite, preview dune, then click Apply during the wipe: commits graphite once, no second flash.
  await openPicker(page);
  await page.locator('#theme-graphite').click();
  await waitIdle(page);
  expect(await scopeTheme(page)).toBe('graphite');
  const logGraphite0 = await page.locator('.output-row').filter({ hasText: NAMES.graphite }).count();
  await moveToCard(page, 'dune');
  await waitWipe(page, 'in');
  expect(await scopeTheme(page)).toBe('dune');
  expect(await page.getByTestId('theme-locked-badge').innerText()).toContain(NAMES.graphite);
  // Raw mouse click at the Apply button while the 280 ms reveal is running: Chrome hit-tests the View
  // Transition snapshot as <html>, so the picker re-routes this real click to Apply (a locator click would
  // wait out the transition and not prove the "confirm during animation" requirement for real users).
  const applyBox = await page.getByTestId('theme-apply').boundingBox();
  if (!applyBox) throw new Error('apply button not measurable');
  await page.mouse.move(applyBox.x + applyBox.width / 2, applyBox.y + applyBox.height / 2);
  await page.mouse.down();
  await page.mouse.up();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await waitIdle(page);
  expect(await rootTheme(page), 'apply during animation commits locked graphite').toBe('graphite');
  expect(await scopeTheme(page)).toBe('graphite');
  expect(JSON.parse((await readLocal(page, SETTINGS_KEY)) || '{}').theme).toBe('graphite');
  expect(await page.locator('.arrayreader-theme-wipe').count()).toBe(0);
  expect(await wipeDir(page)).toBeNull();
  await page.waitForTimeout(120);
  expect(await page.locator('.output-row').filter({ hasText: NAMES.graphite }).count(), 'one apply log').toBe(logGraphite0 + 1);
  await screenshot(page, 'r7-theme-applied-graphite');

  // 4) Double-click Apply: one commit, one log, one toast.
  await openPicker(page);
  await page.locator('#theme-contrast-light').click();
  await waitIdle(page);
  const logCl0 = await page.locator('.output-row').filter({ hasText: NAMES['contrast-light'] }).count();
  await page.evaluate(() => { const b = document.querySelector('[data-testid="theme-apply"]') as HTMLButtonElement; b.click(); b.click(); });
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await waitIdle(page);
  expect(await rootTheme(page)).toBe('contrast-light');
  expect(await scopeTheme(page)).toBe('contrast-light');
  expect(JSON.parse((await readLocal(page, SETTINGS_KEY)) || '{}').theme).toBe('contrast-light');
  await page.waitForTimeout(150);
  expect(await page.locator('.output-row').filter({ hasText: NAMES['contrast-light'] }).count(), 'single commit log').toBe(logCl0 + 1);
  expect(await page.getByTestId('toast-item').filter({ hasText: NAMES['contrast-light'] }).count(), 'single apply toast').toBe(1);

  // 5) Rapid 10-card sweep: only the last hover previews; leaving restores the locked theme.
  await openPicker(page);
  await tagDialog(page);
  const settledBase = await modalState(page);
  // Dispatch 10 rapid mousemoves inside the page (8 ms apart, well under the 100 ms dwell) so the sweep
  // itself is genuinely fast even on a slow headless frame; only the final card may start a preview.
  await page.evaluate(async (ids) => {
    for (const id of ids) {
      const el = document.getElementById('theme-' + id);
      if (!el) throw new Error('missing theme card ' + id);
      el.dispatchEvent(new MouseEvent('mousemove', { bubbles: true }));
      await new Promise((r) => setTimeout(r, 8));
    }
  }, ['lavender', 'graphite', 'contrast', 'celadon', 'dune', 'ember', 'glacier', 'indigo', 'ocean', 'pine']);
  await waitWipe(page, 'in');
  expect(await scopeTheme(page), 'only the final hovered card previews').toBe('pine');
  expect(await rootTheme(page)).toBe('contrast-light');
  expect(await page.getByTestId('theme-locked-badge').innerText()).toContain(NAMES['contrast-light']);
  expect(await page.getByTestId('theme-preview-badge').innerText()).toContain(NAMES.pine);
  expect(stable(await modalState(page)), 'modal stable during rapid final wipe').toEqual(stable(settledBase));
  await waitIdle(page);
  await screenshot(page, 'r7-theme-rapid-sweep-settled');
  // Cancel the hover-only preview: it was never locked, so the workbench returns to contrast-light.
  await page.getByTestId('theme-cancel').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await waitIdle(page);
  expect(await rootTheme(page)).toBe('contrast-light');
  expect(await scopeTheme(page)).toBe('contrast-light');
  // Moving inside the same previewed card does not replay; leaving restores the locked theme.
  await openPicker(page);
  await moveToCard(page, 'graphite');
  await waitWipe(page, 'in');
  await waitIdle(page);
  const gb = await page.locator('#theme-graphite').boundingBox();
  await page.mouse.move(gb!.x + 12, gb!.y + 12);
  await page.waitForTimeout(60);
  expect(await wipeDir(page), 'same previewed card does not replay').toBeNull();
  expect(await page.getByTestId('theme-preview-badge').innerText()).toContain(NAMES.graphite);
  await leaveGrid(page);
  await waitWipe(page, 'out');
  await waitIdle(page);
  expect(await scopeTheme(page)).toBe('contrast-light');
  await page.getByTestId('theme-cancel').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await waitIdle(page);
  expect(await rootTheme(page)).toBe('contrast-light');

  // 6) Esc, close button, backdrop and Cancel during an active wipe all reverse to the entry theme.
  const cancelPaths: string[] = [];
  for (const how of ['escape', 'close', 'backdrop', 'cancel'] as const) {
    await openPicker(page);
    await moveToCard(page, 'graphite');
    await waitWipe(page, 'in');
    if (how === 'escape') await page.keyboard.press('Escape');
    else if (how === 'close') await page.getByTestId('theme-close').click();
    else if (how === 'backdrop') await page.getByTestId('theme-picker').click({ position: { x: 8, y: 8 } });
    else await page.getByTestId('theme-cancel').click();
    await expect(page.getByTestId('theme-picker-dialog'), how + ' closes picker').toHaveCount(0);
    await waitIdle(page);
    expect(await rootTheme(page), how + ' keeps committed root').toBe('contrast-light');
    expect(await scopeTheme(page), how + ' restores workbench').toBe('contrast-light');
    expect(await wipeDir(page), how + ' cleans wipe state').toBeNull();
    expect(await page.locator('.arrayreader-theme-wipe').count(), how + ' leaves no overlay').toBe(0);
    expect(JSON.parse((await readLocal(page, SETTINGS_KEY)) || '{}').theme, how + ' writes nothing').toBe('contrast-light');
    expect(await page.evaluate(() => document.querySelectorAll('.modal-backdrop').length), how + ' leaves no modal').toBe(0);
    cancelPaths.push(how);
  }

  // 7) Reopen during the reverse wipe cancels it and starts cleanly on the committed theme.
  await openPicker(page);
  await moveToCard(page, 'graphite');
  await waitWipe(page, 'in');
  await page.getByTestId('theme-cancel').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await page.getByTestId('activity-settings').click();
  await page.getByTestId('settings-open-theme').click();
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible();
  await page.waitForTimeout(80);
  expect(await rootTheme(page)).toBe('contrast-light');
  expect(await scopeTheme(page)).toBe('contrast-light');
  expect(await page.getByTestId('theme-locked-badge').innerText()).toContain(NAMES['contrast-light']);
  await page.getByTestId('theme-cancel').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await waitIdle(page);
  expect(await scopeTheme(page)).toBe('contrast-light');
  await screenshot(page, 'r7-theme-reopened-committed');

  // 8) Reload restores the committed theme for both root and workbench; the picker reopens on it.
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'contrast-light');
  await expect(scope(page)).toHaveAttribute('data-theme', 'contrast-light');
  await openPicker(page);
  expect(await page.getByTestId('theme-locked-badge').innerText()).toContain(NAMES['contrast-light']);
  await moveToCard(page, 'graphite');
  await waitWipe(page, 'in');
  expect(await scopeTheme(page)).toBe('graphite');
  expect(await rootTheme(page)).toBe('contrast-light');
  await leaveGrid(page);
  await waitWipe(page, 'out');
  await waitIdle(page);
  expect(await scopeTheme(page)).toBe('contrast-light');
  await page.getByTestId('theme-cancel').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  await waitIdle(page);
  expect(await rootTheme(page)).toBe('contrast-light');
  await screenshot(page, 'r7-theme-after-reload');

  writeEvidence('r7-theme-edge-summary.json', {
    mode: 'normal-motion', viewport: '1440x850', committedFinal: 'contrast-light',
    checks: ['preview-not-persisted', 'other-setting-save-keeps-committed', 'hover-only-apply-commits-locked', 'apply-during-animation-commits-locked-once', 'double-apply-single-commit', 'rapid-10-card-sweep', 'same-card-no-replay', 'cancel-paths', 'reopen-during-reverse', 'reload-restores'],
    cancelPaths, errors
  });
  expect(errors).toEqual([]);
});

test('r7 theme: reduced motion switches directly; unsupported View Transitions falls back directly (modal stable)', async ({ page }) => {
  test.setTimeout(120_000);
  // --- Reduced motion (normal motion is tested in the two tests above, not by disabling animation here) ---
  const errors = trackErrors(page);
  await page.emulateMedia({ reducedMotion: 'reduce' });
  await openApp(page);
  await skipTutorial(page);
  await openPicker(page);
  await tagDialog(page);
  await expect(page.getByText('已尊重系统“减少动态效果”设置，主题将直接切换。')).toBeVisible();
  const base = await modalState(page);
  await page.locator('#theme-graphite').click();
  await page.waitForTimeout(30);
  expect(await scopeTheme(page), 'reduced motion previews directly').toBe('graphite');
  expect(await rootTheme(page)).toBe('lavender');
  expect(await wipeDir(page), 'no wipe attribute under reduced motion').toBeNull();
  expect(await page.evaluate(() => document.getAnimations().filter((a) => Boolean((a as unknown as { effect?: { pseudoElement?: string } }).effect?.pseudoElement)).length), 'no view-transition animation').toBe(0);
  expect(stable(await modalState(page)), 'modal stable under reduced motion').toEqual(stable(base));
  await page.getByTestId('theme-cancel').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0);
  expect(await scopeTheme(page), 'reduced motion restore is direct').toBe('lavender');
  expect(await wipeDir(page)).toBeNull();
  await screenshot(page, 'r7-theme-reduced-motion');
  expect(errors).toEqual([]);

  // --- Unsupported View Transitions: remove startViewTransition before app boot; preview/cancel switch directly ---
  const errors2: string[] = [];
  const page2 = await page.context().newPage();
  page2.on('pageerror', (err) => errors2.push('PAGEERROR ' + String(err)));
  page2.on('console', (msg) => { if (msg.type() === 'error') errors2.push('CONSOLE ' + msg.text()); });
  await page2.addInitScript(() => {
    try { Object.defineProperty(Document.prototype, 'startViewTransition', { value: undefined, configurable: true, writable: true }); } catch { /* ignore */ }
    try { Object.defineProperty(document, 'startViewTransition', { value: undefined, configurable: true }); } catch { /* ignore */ }
  });
  await page2.emulateMedia({ reducedMotion: 'no-preference' });
  await openApp(page2);
  await skipTutorial(page2);
  await openPicker(page2);
  await tagDialog(page2);
  expect(await page2.evaluate(() => typeof (document as unknown as { startViewTransition?: unknown }).startViewTransition)).toBe('undefined');
  const base2 = await modalState(page2);
  await page2.locator('#theme-contrast-light').click();
  await page2.waitForTimeout(40);
  expect(await scopeTheme(page2), 'fallback preview switches directly').toBe('contrast-light');
  expect(await rootTheme(page2)).toBe('lavender');
  expect(await wipeDir(page2), 'fallback uses no wipe attr').toBeNull();
  expect(await page2.evaluate(() => document.getAnimations().filter((a) => Boolean((a as unknown as { effect?: { pseudoElement?: string } }).effect?.pseudoElement)).length)).toBe(0);
  expect(stable(await modalState(page2)), 'fallback modal stable').toEqual(stable(base2));
  await page2.getByTestId('theme-cancel').click();
  await expect(page2.getByTestId('theme-picker-dialog')).toHaveCount(0);
  expect(await scopeTheme(page2)).toBe('lavender');
  expect(await rootTheme(page2)).toBe('lavender');
  await screenshot(page2, 'r7-theme-fallback-no-vt');
  expect(errors2).toEqual([]);
  await page2.close();
  writeEvidence('r7-theme-reduced-fallback-summary.json', { reducedMotion: { direct: true, modalStable: true }, fallback: { startViewTransition: 'undefined', direct: true, modalStable: true }, errors, errors2 });
});
