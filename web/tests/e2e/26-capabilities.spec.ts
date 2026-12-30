// Round 6: browser capability dialog in a real Chrome environment and controlled stand-ins.
// Every state asserts the whole dialog (7 cards, badges, hints, warnings, auth note, diagnostics, subtitle, zh/en, reopen).
// 真实环境用例直接记录 Chrome 探测值与调用计数；受控替身通过 addInitScript 注入，不按浏览器名称推测。
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import {
  SENSOR_S04, addL1, bindSensor, exportCurrentCsv, openApp, readDebug, screenshot, startAcq, stopBoard, waitFor, writeEvidence
} from './helpers';
import { zh } from '../../src/i18n/zh';
import { en } from '../../src/i18n/en';

type UiLocale = 'zh' | 'en';
const DICT = { zh, en } as const;
const CARD_KEYS = ['secure', 'serial', 'fs', 'dir', 'idb', 'sw', 'storage'] as const;
type CardKey = (typeof CARD_KEYS)[number];
const CORE_KEYS = ['secure', 'serial', 'fs', 'dir'] as const;
type CoreKey = (typeof CORE_KEYS)[number];
const WARN_KEYS = ['secure', 'serial', 'fs'] as const;
type WarnKey = (typeof WARN_KEYS)[number];
const WARN_MSG: Record<WarnKey, string> = {
  secure: 'capabilities.secureNo',
  serial: 'capabilities.serialNo',
  fs: 'capabilities.fsNo'
};

interface CapConfig { secure: boolean; serial: boolean; save: boolean; dir: boolean; }
interface Probe {
  secureContext: boolean; protocol: string; serialType: string; serialRequestPortType: string;
  showSaveFilePickerType: string; showDirectoryPickerType: string; indexedDB: boolean;
  serviceWorker: boolean; storageEstimate: boolean; userAgent: string; language: string; online: boolean;
}
interface CardExpect { ok: boolean; hintKey: string; }
interface ScenarioExpect {
  cards: Record<CoreKey, CardExpect>;
  warnings: WarnKey[];
  authNote: boolean;
  forbiddenKeys: string[];
  requiredKeys: string[];
}

function tr(locale: UiLocale, key: string): string {
  return (DICT[locale] as Record<string, string>)[key]!;
}
function copyKey(key: string): string { return key.startsWith('capabilities.') ? key : 'capabilities.' + key; }

// Semantic markers per copy key: exact dictionary equality checks key wiring, markers check meaning in both languages.
const MARKERS: Record<string, { zh: string[]; en: string[] }> = {
  'capabilities.secureYes': { zh: ['安全上下文'], en: ['secure context'] },
  'capabilities.secureCardNo': { zh: ['HTTPS', 'localhost', '环境'], en: ['secure context', 'HTTPS', 'localhost'] },
  'capabilities.secureNo': { zh: ['HTTPS', 'localhost', '模拟板', '浏览器下载 CSV'], en: ['HTTPS', 'localhost', 'simulators', 'browser-download CSV'] },
  'capabilities.serialNote': { zh: ['不代表已授权或已连接', '连接设备'], en: ['does not mean permission was granted or a board is connected', 'Connect device'] },
  'capabilities.serialNo': { zh: ['不支持 Web Serial', '模拟板', '浏览器下载 CSV'], en: ['does not support Web Serial', 'simulators', 'browser-download CSV'] },
  'capabilities.serialNoCard': { zh: ['Web Serial 不可用', '模拟板', '浏览器下载 CSV'], en: ['Web Serial is unavailable', 'simulators', 'browser-download CSV'] },
  'capabilities.serialBlockedEnv': { zh: ['非安全上下文', 'HTTPS', 'localhost'], en: ['insecure context', 'HTTPS', 'localhost'] },
  'capabilities.fsYes': { zh: ['不代表已授权写盘', '浏览器下载 CSV'], en: ['does not mean writing is permitted', 'Browser-download CSV'] },
  'capabilities.fsNo': { zh: ['不支持 File System Access', '浏览器下载方式'], en: ['does not support File System Access', 'browser downloads'] },
  'capabilities.fsNoCard': { zh: ['本地文件保存不可用', '浏览器下载'], en: ['Local file saving is unavailable', 'browser downloads'] },
  'capabilities.fsBlockedEnv': { zh: ['非安全上下文', '浏览器下载 CSV'], en: ['insecure context', 'browser-download CSV'] },
  'capabilities.dirYes': { zh: ['可以请求选择目录'], en: ['directory request may be made'] },
  'capabilities.dirNo': { zh: ['showDirectoryPicker', '浏览器下载'], en: ['showDirectoryPicker', 'browser downloads'] },
  'capabilities.dirBlockedEnv': { zh: ['非安全上下文', 'HTTPS', 'localhost'], en: ['insecure context', 'HTTPS', 'localhost'] },
  'capabilities.authNote': { zh: ['真实串口连接须由你点击“连接设备”', '取消、未授权或未选择端口时不会连接、写入或开始采集'], en: ['requires you to click “Connect device”', 'never connects, writes or starts acquisition'] },
  'capabilities.subtitle': { zh: ['不代表已授权、已连接或已写入'], en: ['never implies permission, connection or a completed write'] },
  'capabilities.idbYes': { zh: ['IndexedDB'], en: ['IndexedDB'] },
  'capabilities.offlineNote': { zh: ['离线'], en: ['offline'] },
  'capabilities.storageYes': { zh: ['配额'], en: ['quota'] }
};

function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  return errors;
}

function trackEvents(page: Page): { fileChoosers: number; downloads: number; downloadNames: string[] } {
  const counters = { fileChoosers: 0, downloads: 0, downloadNames: [] as string[] };
  page.on('filechooser', () => { counters.fileChoosers++; });
  page.on('download', (dl) => { counters.downloads++; counters.downloadNames.push(dl.suggestedFilename()); });
  return counters;
}

async function installControlledCaps(page: Page, initial: CapConfig): Promise<void> {
  await page.addInitScript((cfg) => {
    const state = { config: { ...cfg }, spies: { requestPort: 0, save: 0, dir: 0 } };
    (window as unknown as { __CAP_TEST__: typeof state }).__CAP_TEST__ = state;
    const serialSpy = {
      requestPort: async () => {
        state.spies.requestPort++;
        throw new DOMException('test stand-in: no port selected', 'AbortError');
      },
      getPorts: async () => []
    };
    const saveSpy = async () => {
      state.spies.save++;
      throw new DOMException('test stand-in: no file chosen', 'AbortError');
    };
    const dirSpy = async () => {
      state.spies.dir++;
      throw new DOMException('test stand-in: no directory chosen', 'AbortError');
    };
    Object.defineProperty(window, 'isSecureContext', { configurable: true, enumerable: true, get: () => state.config.secure });
    try {
      Object.defineProperty(navigator, 'serial', { configurable: true, enumerable: true, get: () => (state.config.serial ? serialSpy : undefined) });
    } catch {
      Object.defineProperty(Object.getPrototypeOf(navigator), 'serial', { configurable: true, get: () => (state.config.serial ? serialSpy : undefined) });
    }
    Object.defineProperty(window, 'showSaveFilePicker', { configurable: true, enumerable: true, get: () => (state.config.save ? saveSpy : undefined) });
    Object.defineProperty(window, 'showDirectoryPicker', { configurable: true, enumerable: true, get: () => (state.config.dir ? dirSpy : undefined) });
  }, initial);
}

async function installRealProbes(page: Page): Promise<void> {
  await page.addInitScript(() => {
    const state = {
      requestPortCalls: 0, saveCalls: 0, dirCalls: 0,
      hadSerial: false, hadSave: false, hadDir: false,
      wrappedSerial: false, wrappedSave: false, wrappedDir: false
    };
    (window as unknown as { __CAP_REAL__: typeof state }).__CAP_REAL__ = state;
    try {
      const serial = (navigator as unknown as { serial?: { requestPort?: (...a: unknown[]) => unknown } }).serial;
      if (serial && typeof serial.requestPort === 'function') {
        state.hadSerial = true;
        const orig = serial.requestPort.bind(serial);
        serial.requestPort = function (this: unknown, ...args: unknown[]) { state.requestPortCalls++; return orig(...args); };
        state.wrappedSerial = true;
      }
    } catch { /* leave unwrapped and record via hadSerial/wrappedSerial */ }
    try {
      const w = window as unknown as { showSaveFilePicker?: (...a: unknown[]) => unknown };
      if (typeof w.showSaveFilePicker === 'function') {
        state.hadSave = true;
        const orig = w.showSaveFilePicker.bind(window);
        Object.defineProperty(window, 'showSaveFilePicker', { configurable: true, writable: true, value: function (...args: unknown[]) { state.saveCalls++; return orig(...args); } });
        state.wrappedSave = true;
      }
    } catch { /* ignored */ }
    try {
      const w = window as unknown as { showDirectoryPicker?: (...a: unknown[]) => unknown };
      if (typeof w.showDirectoryPicker === 'function') {
        state.hadDir = true;
        const orig = w.showDirectoryPicker.bind(window);
        Object.defineProperty(window, 'showDirectoryPicker', { configurable: true, writable: true, value: function (...args: unknown[]) { state.dirCalls++; return orig(...args); } });
        state.wrappedDir = true;
      }
    } catch { /* ignored */ }
  });
}

async function readProbe(page: Page): Promise<Probe> {
  return page.evaluate(() => {
    const w = window as unknown as { isSecureContext: boolean; showSaveFilePicker?: unknown; showDirectoryPicker?: unknown };
    const serial = (navigator as unknown as { serial?: { requestPort?: unknown } }).serial;
    return {
      secureContext: w.isSecureContext === true,
      protocol: location.protocol,
      serialType: typeof serial,
      serialRequestPortType: typeof serial?.requestPort,
      showSaveFilePickerType: typeof w.showSaveFilePicker,
      showDirectoryPickerType: typeof w.showDirectoryPicker,
      indexedDB: typeof indexedDB !== 'undefined',
      serviceWorker: 'serviceWorker' in navigator,
      storageEstimate: Boolean(navigator.storage && typeof navigator.storage.estimate === 'function'),
      userAgent: navigator.userAgent,
      language: navigator.language,
      online: navigator.onLine
    };
  });
}

async function readCounters(page: Page) {
  return page.evaluate(() => {
    const w = window as unknown as {
      __CAP_TEST__?: { config: CapConfig; spies: { requestPort: number; save: number; dir: number } };
      __CAP_REAL__?: Record<string, unknown>;
    };
    return {
      controlled: w.__CAP_TEST__ ? { config: { ...w.__CAP_TEST__.config }, spies: { ...w.__CAP_TEST__.spies } } : null,
      real: w.__CAP_REAL__ ? { ...w.__CAP_REAL__ } : null
    };
  });
}

function expectControlledSpiesZero(counters: Awaited<ReturnType<typeof readCounters>>, label: string): void {
  expect(counters.controlled, label + ' controlled state present').not.toBeNull();
  expect(counters.controlled!.spies.requestPort, label + ' requestPort calls').toBe(0);
  expect(counters.controlled!.spies.save, label + ' save picker calls').toBe(0);
  expect(counters.controlled!.spies.dir, label + ' directory picker calls').toBe(0);
}

function expectNoRealPickerCalls(real: Record<string, unknown>, label: string): void {
  expect(Number(real.requestPortCalls ?? 0), label + ' requestPort calls').toBe(0);
  expect(Number(real.saveCalls ?? 0), label + ' save picker calls').toBe(0);
  expect(Number(real.dirCalls ?? 0), label + ' directory picker calls').toBe(0);
}

function assertProbeMatchesConfig(probe: Probe, config: CapConfig): void {
  expect(probe.secureContext, 'overridden secure context').toBe(config.secure);
  expect(probe.protocol, 'page protocol').toBe('http:');
  expect(probe.serialType, 'serial object').toBe(config.serial ? 'object' : 'undefined');
  expect(probe.serialRequestPortType, 'requestPort type').toBe(config.serial ? 'function' : 'undefined');
  expect(probe.showSaveFilePickerType, 'showSaveFilePicker type').toBe(config.save ? 'function' : 'undefined');
  expect(probe.showDirectoryPickerType, 'showDirectoryPicker type').toBe(config.dir ? 'function' : 'undefined');
}

async function openCapabilities(page: Page): Promise<void> {
  await expect(page.getByTestId('capabilities-dialog')).toHaveCount(0);
  // Open through Help -> Browser & device capabilities. The command palette stores its own recent-command
  // history in localStorage, so the menu path keeps the no-side-effect assertions focused on the dialog.
  await page.getByTestId('menu-help').click();
  await expect(page.getByTestId('cmd-help.capabilities')).toBeVisible();
  await page.getByTestId('cmd-help.capabilities').click();
  await expect(page.getByTestId('capabilities-dialog')).toBeVisible();
}

async function closeCapabilities(page: Page): Promise<void> {
  await page.getByTestId('capabilities-close').click();
  await expect(page.getByTestId('capabilities-dialog')).toHaveCount(0, { timeout: 5_000 });
}

async function switchLanguage(page: Page, locale: UiLocale): Promise<void> {
  await page.getByTestId('activity-settings').click();
  await expect(page.getByTestId('settings-dialog')).toBeVisible();
  await page.getByTestId('settings-language').selectOption(locale);
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0, { timeout: 5_000 });
  await expect(page.locator('html')).toHaveAttribute('lang', locale === 'en' ? 'en' : 'zh-CN');
}

async function localStorageSnapshot(page: Page): Promise<Record<string, string>> {
  return page.evaluate(() => {
    const out: Record<string, string> = {};
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i)!;
      out[key] = localStorage.getItem(key) ?? '';
    }
    return out;
  });
}

function debugSummary(state: Awaited<ReturnType<typeof readDebug>>) {
  return {
    boards: state.boards.length,
    recordings: state.recordings.length,
    serialTraffic: state.serialTraffic.length,
    serialAttempts: state.serialAttempts.length,
    fixedBindings: state.fixedBindings.length
  };
}

async function readDialog(page: Page) {
  await expect(page.getByTestId('capabilities-dialog')).toBeVisible();
  const cards: Record<string, { ok: boolean; status: string; hint: string }> = {};
  for (const key of CARD_KEYS) {
    const card = page.getByTestId('capabilities-card-' + key);
    await expect(card, 'card ' + key + ' present').toBeVisible();
    cards[key] = {
      ok: (await card.getAttribute('data-ok')) === 'true',
      status: (await page.getByTestId('capabilities-status-' + key).innerText()).trim(),
      hint: (await page.getByTestId('capabilities-hint-' + key).innerText()).trim()
    };
  }
  const warnings: Record<string, string> = {};
  for (const w of WARN_KEYS) {
    const loc = page.getByTestId('capabilities-warning-' + w);
    if ((await loc.count()) > 0) warnings[w] = (await loc.innerText()).trim();
  }
  const authLoc = page.getByTestId('capabilities-auth-note');
  const authNote = (await authLoc.count()) > 0 ? (await authLoc.innerText()).trim() : null;
  const detailsLoc = page.locator('[data-testid="capabilities-diagnostics-details"] summary');
  const detailsSummary = (await detailsLoc.innerText()).trim();
  const diagnosticsText = (await page.getByTestId('capabilities-diagnostics').textContent()) ?? '';
  const dialogText = await page.getByTestId('capabilities-dialog').innerText();
  const warningsContainer = await page.getByTestId('capabilities-warnings').count();
  const subtitle = (await page.getByTestId('capabilities-subtitle').innerText()).trim();
  return { cards, warnings, authNote, dialogText, diagnosticsText, detailsSummary, warningsContainer, subtitle };
}

async function assertScenario(page: Page, locale: UiLocale, expected: ScenarioExpect, probe: Probe, raw: { serial: boolean; save: boolean; dir: boolean }, label: string) {
  const snap = await readDialog(page);
  const dialog = page.getByTestId('capabilities-dialog');
  const dialogText = snap.dialogText;
  // Whole-dialog headings, labels, close button and subtitle.
  expect(dialogText, label + ' title').toContain(tr(locale, 'capabilities.title'));
  for (const key of CARD_KEYS) expect(dialogText, label + ' label ' + key).toContain(tr(locale, 'capabilities.' + key));
  expect(dialogText, label + ' close button').toContain(tr(locale, 'capabilities.close'));
  expect(snap.subtitle, label + ' subtitle').toBe(tr(locale, 'capabilities.subtitle'));
  for (const mark of MARKERS['capabilities.subtitle'][locale]) expect(snap.subtitle, label + ' subtitle marker ' + mark).toContain(mark);
  // Four context/API cards: explicit expectations (badges, hints and copy keys).
  for (const key of CORE_KEYS) {
    const exp = expected.cards[key];
    const card = snap.cards[key]!;
    expect.soft(card.ok, label + ' card ' + key + ' data-ok').toBe(exp.ok);
    expect.soft(card.status, label + ' card ' + key + ' badge').toBe(exp.ok ? tr(locale, 'capabilities.available') : tr(locale, 'capabilities.unavailable'));
    const hintKey = copyKey(exp.hintKey);
    expect.soft(card.hint, label + ' card ' + key + ' hint').toBe(tr(locale, hintKey));
    for (const mark of MARKERS[hintKey]?.[locale] ?? []) expect.soft(card.hint, label + ' card ' + key + ' marker ' + mark).toContain(mark);
  }
  // Storage / offline / quota cards: expected values come from the observed raw probes.
  const aux: Array<[CardKey, boolean, string, string]> = [
    ['idb', probe.indexedDB, 'capabilities.idbYes', 'capabilities.idbNo'],
    ['sw', probe.serviceWorker, 'capabilities.offlineNote', 'capabilities.swNo'],
    ['storage', probe.storageEstimate, 'capabilities.storageYes', 'capabilities.storageNo']
  ];
  for (const [key, ok, yesKey, noKey] of aux) {
    const card = snap.cards[key]!;
    expect.soft(card.ok, label + ' aux ' + key + ' data-ok').toBe(ok);
    expect.soft(card.status, label + ' aux ' + key + ' badge').toBe(ok ? tr(locale, 'capabilities.available') : tr(locale, 'capabilities.unavailable'));
    const hintKey = ok ? yesKey : noKey;
    expect.soft(card.hint, label + ' aux ' + key + ' hint').toBe(tr(locale, hintKey));
    for (const mark of MARKERS[hintKey]?.[locale] ?? []) expect.soft(card.hint, label + ' aux ' + key + ' marker ' + mark).toContain(mark);
  }
  // Bottom warnings: exact set, exact text, unique occurrence, no duplicates; absent warning copy must not appear.
  expect(Object.keys(snap.warnings).sort(), label + ' warning set').toEqual([...expected.warnings].sort());
  expect(snap.warningsContainer, label + ' warnings container').toBe(expected.warnings.length > 0 ? 1 : 0);
  for (const w of WARN_KEYS) {
    const msg = tr(locale, WARN_MSG[w]);
    if (expected.warnings.includes(w)) {
      expect.soft(snap.warnings[w], label + ' warning ' + w).toBe(msg);
      for (const mark of MARKERS[WARN_MSG[w]]?.[locale] ?? []) expect.soft(snap.warnings[w] ?? '', label + ' warning ' + w + ' marker ' + mark).toContain(mark);
      expect.soft(dialogText.split(msg).length - 1, label + ' warning ' + w + ' appears exactly once').toBe(1);
    } else {
      expect.soft(snap.warnings[w], label + ' warning ' + w + ' absent').toBeUndefined();
      expect.soft(dialogText.includes(msg), label + ' warning copy ' + w + ' absent from dialog').toBe(false);
    }
  }
  // Neutral authorization note: shown only in a secure context with at least one requestable capability.
  const authText = tr(locale, 'capabilities.authNote');
  if (expected.authNote) {
    expect.soft(snap.authNote, label + ' auth note').toBe(authText);
    for (const mark of MARKERS['capabilities.authNote'][locale]) expect.soft(snap.authNote ?? '', label + ' auth note marker ' + mark).toContain(mark);
    expect.soft(dialogText.split(authText).length - 1, label + ' auth note appears exactly once').toBe(1);
  } else {
    expect.soft(snap.authNote, label + ' auth note absent').toBeNull();
    expect.soft(dialogText.includes(authText), label + ' auth note copy absent from dialog').toBe(false);
  }
  // Negative assertions: forbidden copy must not appear anywhere in the dialog.
  for (const key of expected.forbiddenKeys) {
    const text = tr(locale, copyKey(key));
    expect.soft(dialogText.includes(text), label + ' forbidden copy ' + key).toBe(false);
  }
  // Positive assertions: required copy must appear, with meaningful markers in the selected language.
  for (const key of expected.requiredKeys) {
    const ck = copyKey(key);
    expect.soft(dialogText.includes(tr(locale, ck)), label + ' required copy ' + key).toBe(true);
    for (const mark of MARKERS[ck]?.[locale] ?? []) expect.soft(dialogText.includes(mark), label + ' required marker ' + key + ' / ' + mark).toBe(true);
  }
  // Diagnostics: hidden in <details> until expanded; content is localized and reports raw API probes.
  const secureWord = probe.secureContext ? tr(locale, 'capabilities.yes') : tr(locale, 'capabilities.no');
  const onlineWord = probe.online ? tr(locale, 'capabilities.yes') : tr(locale, 'capabilities.no');
  const expectedDiagLine = tr(locale, 'capabilities.diagLine')
    .split('{protocol}').join(probe.protocol)
    .split('{secure}').join(secureWord)
    .split('{language}').join(probe.language)
    .split('{online}').join(onlineWord);
  const expectedDiagApis = tr(locale, 'capabilities.diagApis')
    .split('{serial}').join(raw.serial ? 'function' : 'undefined')
    .split('{save}').join(raw.save ? 'function' : 'undefined')
    .split('{dir}').join(raw.dir ? 'function' : 'undefined');
  expect.soft(snap.diagnosticsText, label + ' diagnostics UA').toContain(probe.userAgent);
  expect.soft(snap.diagnosticsText, label + ' diagnostics line').toContain(expectedDiagLine);
  expect.soft(snap.diagnosticsText, label + ' diagnostics raw APIs').toContain(expectedDiagApis);
  expect.soft(snap.detailsSummary, label + ' diagnostics summary').toBe(tr(locale, 'capabilities.browser') + ' / ' + tr(locale, 'capabilities.diag'));
  expect.soft(await dialog.locator('[role="dialog"]').count(), label + ' dialog role').toBe(1);
  return snap;
}

async function expandDiagnostics(page: Page): Promise<void> {
  const pre = page.getByTestId('capabilities-diagnostics');
  if (!(await pre.isVisible())) await page.locator('[data-testid="capabilities-diagnostics-details"] summary').click();
  await expect(pre).toBeVisible();
}

async function proveSimulatorWithoutSerial(page: Page) {
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  const st = await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 15_000);
  const b = st.boards[0]!;
  const during = {
    state: b.state, framesReceived: b.framesReceived, sid: b.sid, sourceKind: b.sourceKind,
    bindingSensor: b.bindingSensor, rawMode: b.rawMode,
    simStarts: b.sim?.starts ?? null, simAcquired: b.sim?.acquired ?? null, simSent: b.sim?.sent ?? null
  };
  await stopBoard(page);
  const after = await readDebug(page);
  const e = after.boards[0]!;
  const end = {
    state: e.state, framesReceived: e.framesReceived, sid: e.sid, bindingSensor: e.bindingSensor,
    simStops: e.sim?.stops ?? null, simStarts: e.sim?.starts ?? null, simAcquired: e.sim?.acquired ?? null
  };
  expect(during.state).toBe('acquiring');
  expect(during.framesReceived).toBeGreaterThanOrEqual(8);
  expect(during.sourceKind).toBe('sim');
  expect(during.bindingSensor).toBe(SENSOR_S04);
  expect(during.simStarts ?? 0).toBeGreaterThanOrEqual(1);
  expect(end.state).toBe('idle');
  expect(end.simStops ?? 0).toBeGreaterThanOrEqual(1);
  return { during, end };
}

function realScenario(probe: Probe, dirOk: boolean): ScenarioExpect {
  const forbidden = [
    'secureNo', 'secureCardNo', 'serialNo', 'serialNoCard', 'fsNo', 'fsNoCard',
    'serialBlockedEnv', 'fsBlockedEnv', 'dirBlockedEnv', 'idbNo', 'swNo', 'storageNo'
  ];
  if (dirOk) forbidden.push('dirNo');
  return {
    cards: {
      secure: { ok: true, hintKey: 'secureYes' },
      serial: { ok: true, hintKey: 'serialNote' },
      fs: { ok: true, hintKey: 'fsYes' },
      dir: { ok: dirOk, hintKey: dirOk ? 'dirYes' : 'dirNo' }
    },
    warnings: [],
    authNote: true,
    forbiddenKeys: forbidden,
    requiredKeys: ['secureYes', 'serialNote', 'fsYes', dirOk ? 'dirYes' : 'dirNo', 'authNote', 'subtitle']
  };
}

test('r6 real Chrome: API probes drive every card, warning and diagnostic; open/reopen/language call no picker', async ({ page }) => {
  test.setTimeout(120_000);
  const errors = trackErrors(page);
  const events = trackEvents(page);
  await installRealProbes(page);
  await openApp(page);
  const loaded = await readCounters(page);
  const realAtLoad = loaded.real!;
  const probe = await readProbe(page);
  expect(probe.secureContext, 'real secure context').toBe(true);
  expect(probe.serialRequestPortType, 'real navigator.serial.requestPort').toBe('function');
  expect(probe.showSaveFilePickerType, 'real showSaveFilePicker').toBe('function');
  expect(probe.protocol, 'real protocol').toBe('http:');
  expect(Number(realAtLoad.requestPortCalls ?? 0), 'requestPort calls before dialog').toBe(0);
  const dirOk = probe.showDirectoryPickerType === 'function';
  const expected = realScenario(probe, dirOk);
  const storageBefore = await localStorageSnapshot(page);
  const debugBefore = debugSummary(await readDebug(page));
  await openCapabilities(page);
  const snapZh = await assertScenario(page, 'zh', expected, probe, { serial: true, save: true, dir: dirOk }, 'real-zh');
  await screenshot(page, 'r6-capabilities-real-zh');
  await expandDiagnostics(page);
  const diagVisibleZh = await page.getByTestId('capabilities-diagnostics').isVisible();
  expect(diagVisibleZh).toBe(true);
  await screenshot(page, 'r6-capabilities-real-zh-diag');
  await closeCapabilities(page);
  const afterZh = await readCounters(page);
  expectNoRealPickerCalls(afterZh.real!, 'after real zh dialog');
  expect(events.fileChoosers, 'file choosers after zh dialog').toBe(0);
  expect(events.downloads, 'downloads after zh dialog').toBe(0);
  expect(await localStorageSnapshot(page), 'storage unchanged by dialog open/close').toEqual(storageBefore);
  expect(debugSummary(await readDebug(page)), 'no boards/recordings/port traffic after dialog').toEqual(debugBefore);
  await switchLanguage(page, 'en');
  const storageAfterLang = await localStorageSnapshot(page);
  const changedKeys = Object.keys(storageAfterLang).filter((k) => storageAfterLang[k] !== storageBefore[k]).sort();
  expect(changedKeys, 'language switch stores only ui settings').toEqual(['arrayreader.web.v1.settings']);
  expect(JSON.parse(storageAfterLang['arrayreader.web.v1.settings']!).locale, 'stored locale').toBe('en');
  await openCapabilities(page);
  const snapEn = await assertScenario(page, 'en', expected, probe, { serial: true, save: true, dir: dirOk }, 'real-en');
  await screenshot(page, 'r6-capabilities-real-en');
  await closeCapabilities(page);
  const afterEn = await readCounters(page);
  expectNoRealPickerCalls(afterEn.real!, 'after real en reopen');
  expect(events.fileChoosers, 'file choosers after en reopen').toBe(0);
  expect(events.downloads, 'downloads after en reopen').toBe(0);
  expect(await localStorageSnapshot(page), 'storage unchanged by reopen').toEqual(storageAfterLang);
  expect(debugSummary(await readDebug(page)), 'no state change after en reopen').toEqual(debugBefore);
  expect(realAtLoad.wrappedSerial, 'requestPort wrapped for counting').toBe(true);
  writeEvidence('r6-capability-real-env.json', {
    mode: 'real-environment',
    environment: {
      browser: 'Chrome via Playwright channel=chrome, headless (real navigator.serial, showSaveFilePicker, showDirectoryPicker, isSecureContext)',
      url: 'http://127.0.0.1:4173/ArrayReader/',
      note: 'No capability values were overridden. real navigator.serial.requestPort and window pickers were wrapped only to count calls.'
    },
    probe,
    dirPickerAvailable: dirOk,
    requestPortCallsOnLoad: Number(realAtLoad.requestPortCalls ?? 0),
    realCountersAtLoad: realAtLoad,
    states: [{ locale: 'zh', diagnosticsExpanded: diagVisibleZh, ...snapZh }, { locale: 'en', ...snapEn }],
    sideEffects: {
      storageBefore, storageAfterDialogClose: storageBefore, storageAfterLanguage: storageAfterLang, storageAfterReopen: storageAfterLang,
      changedKeysByLanguage: changedKeys, debugBefore, debugAfter: debugBefore,
      fileChoosers: events.fileChoosers, downloads: events.downloads
    },
    counters: { afterZh: afterZh.real, afterEn: afterEn.real },
    errors
  });
  expect(errors, 'no page/console errors').toEqual([]);
});

test('r6 controlled (secure, all available): positive/neutral copy, no warnings, zh/en + reopen, zero picker calls or state writes', async ({ page }) => {
  test.setTimeout(90_000);
  const errors = trackErrors(page);
  const events = trackEvents(page);
  const config: CapConfig = { secure: true, serial: true, save: true, dir: true };
  await installControlledCaps(page, config);
  await openApp(page);
  const probe = await readProbe(page);
  assertProbeMatchesConfig(probe, config);
  const storageBefore = await localStorageSnapshot(page);
  const debugBefore = debugSummary(await readDebug(page));
  const scenario: ScenarioExpect = {
    cards: {
      secure: { ok: true, hintKey: 'secureYes' }, serial: { ok: true, hintKey: 'serialNote' },
      fs: { ok: true, hintKey: 'fsYes' }, dir: { ok: true, hintKey: 'dirYes' }
    },
    warnings: [],
    authNote: true,
    forbiddenKeys: [
      'secureNo', 'secureCardNo', 'serialNo', 'serialNoCard', 'fsNo', 'fsNoCard', 'dirNo',
      'serialBlockedEnv', 'fsBlockedEnv', 'dirBlockedEnv', 'idbNo', 'swNo', 'storageNo'
    ],
    requiredKeys: ['secureYes', 'serialNote', 'fsYes', 'dirYes', 'authNote', 'subtitle']
  };
  await openCapabilities(page);
  const snapZh = await assertScenario(page, 'zh', scenario, probe, { serial: true, save: true, dir: true }, 'all-zh');
  const zhText = snapZh.dialogText;
  for (const mark of ['不代表已授权、已连接或已写入', '不代表已授权或已连接', '不代表已授权写盘', '可以发起保存请求', '可以请求选择目录']) expect(zhText, 'zh all-available marker ' + mark).toContain(mark);
  expect(zhText, 'zh all-available no browser-blame').not.toContain('浏览器不支持');
  await screenshot(page, 'r6-capabilities-all-available-zh');
  await expandDiagnostics(page);
  const diagVisible = await page.getByTestId('capabilities-diagnostics').isVisible();
  expect(diagVisible).toBe(true);
  await screenshot(page, 'r6-capabilities-all-available-zh-diag');
  await closeCapabilities(page);
  let counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after all-available zh');
  expect(await localStorageSnapshot(page), 'open/close/diagnostics expansion wrote no storage').toEqual(storageBefore);
  expect(debugSummary(await readDebug(page)), 'no boards/recordings/port traffic').toEqual(debugBefore);
  await switchLanguage(page, 'en');
  const storageAfterLang = await localStorageSnapshot(page);
  const changedKeys = Object.keys(storageAfterLang).filter((k) => storageAfterLang[k] !== storageBefore[k]).sort();
  expect(changedKeys, 'only ui settings changed by language switch').toEqual(['arrayreader.web.v1.settings']);
  expect(JSON.parse(storageAfterLang['arrayreader.web.v1.settings']!).locale).toBe('en');
  expect(Object.keys(storageAfterLang).sort(), 'no new storage keys besides settings').toEqual([...new Set([...Object.keys(storageBefore), 'arrayreader.web.v1.settings'])].sort());
  await openCapabilities(page);
  const snapEn = await assertScenario(page, 'en', scenario, probe, { serial: true, save: true, dir: true }, 'all-en');
  const enText = snapEn.dialogText;
  for (const mark of ['never implies permission, connection or a completed write', 'does not mean permission was granted or a board is connected', 'does not mean writing is permitted', 'may be made']) expect(enText, 'en all-available marker ' + mark).toContain(mark);
  expect(enText, 'en all-available no browser-blame').not.toContain('does not support');
  await screenshot(page, 'r6-capabilities-all-available-en');
  await closeCapabilities(page);
  counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after all-available en reopen');
  expect(await localStorageSnapshot(page), 'reopen/close wrote no storage').toEqual(storageAfterLang);
  expect(debugSummary(await readDebug(page)), 'no state change after reopen').toEqual(debugBefore);
  expect(events.fileChoosers).toBe(0);
  expect(events.downloads).toBe(0);
  writeEvidence('r6-capability-all-available.json', {
    mode: 'controlled-stand-in',
    config,
    probe,
    states: [{ locale: 'zh', diagnosticsExpanded: diagVisible, ...snapZh }, { locale: 'en', ...snapEn }],
    sideEffects: {
      storageBefore, storageAfterDialogClose: storageBefore, storageAfterLanguage: storageAfterLang, storageAfterReopen: storageAfterLang,
      changedKeysByLanguage: changedKeys, debugBefore, debugAfter: debugBefore, fileChoosers: events.fileChoosers, downloads: events.downloads
    },
    counters: counters.controlled,
    errors
  });
  expect(errors, 'no page/console errors').toEqual([]);
});

test('r6 controlled (secure, only serial missing): serial-only warning; simulator acquires/stops; requestPort stays 0', async ({ page }) => {
  test.setTimeout(120_000);
  const errors = trackErrors(page);
  const events = trackEvents(page);
  const config: CapConfig = { secure: true, serial: false, save: true, dir: true };
  await installControlledCaps(page, config);
  await openApp(page);
  const probe = await readProbe(page);
  assertProbeMatchesConfig(probe, config);
  const scenario: ScenarioExpect = {
    cards: {
      secure: { ok: true, hintKey: 'secureYes' }, serial: { ok: false, hintKey: 'serialNoCard' },
      fs: { ok: true, hintKey: 'fsYes' }, dir: { ok: true, hintKey: 'dirYes' }
    },
    warnings: ['serial'],
    authNote: true,
    forbiddenKeys: [
      'secureNo', 'secureCardNo', 'fsNo', 'fsNoCard', 'dirNo', 'serialBlockedEnv', 'fsBlockedEnv', 'dirBlockedEnv', 'idbNo', 'swNo', 'storageNo'
    ],
    requiredKeys: ['secureYes', 'serialNoCard', 'serialNo', 'fsYes', 'dirYes', 'authNote', 'subtitle']
  };
  await openCapabilities(page);
  const snap = await assertScenario(page, 'zh', scenario, probe, { serial: false, save: true, dir: true }, 'serial-missing');
  expect(snap.dialogText, 'serial-missing no secure warning').not.toContain('当前不是 HTTPS');
  expect(snap.dialogText, 'serial-missing no save warning').not.toContain('此浏览器不支持 File System Access');
  expect(snap.dialogText, 'serial-missing no browser-blame for directory').not.toContain('此浏览器不支持目录选择');
  expect(snap.dialogText, 'serial warning once').toContain('模拟板、教程、样片档案、记录、回放和浏览器下载 CSV 仍可用');
  expect(snap.dialogText, 'serial card hint').toContain('Web Serial 不可用；模拟板、回放与浏览器下载 CSV 仍可用。');
  await screenshot(page, 'r6-capabilities-serial-missing-zh');
  await closeCapabilities(page);
  let counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after serial-missing dialog');
  // Without navigator.serial the simulator still connects, binds, acquires >= 8 frames and stops cleanly.
  const simulator = await proveSimulatorWithoutSerial(page);
  counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after simulator without serial');
  expect(events.fileChoosers).toBe(0);
  expect(events.downloads).toBe(0);
  writeEvidence('r6-capability-serial-missing.json', {
    mode: 'controlled-stand-in',
    config,
    probe,
    state: snap,
    simulator,
    sideEffects: { fileChoosers: events.fileChoosers, downloads: events.downloads },
    counters: counters.controlled,
    errors
  });
  expect(errors, 'no page/console errors').toEqual([]);
});

test('r6 controlled (secure, only file-save missing): save-only warning, directory independent, browser-download CSV works', async ({ page }) => {
  test.setTimeout(120_000);
  const errors = trackErrors(page);
  const events = trackEvents(page);
  const config: CapConfig = { secure: true, serial: true, save: false, dir: true };
  await installControlledCaps(page, config);
  await openApp(page);
  const probe = await readProbe(page);
  assertProbeMatchesConfig(probe, config);
  const scenario: ScenarioExpect = {
    cards: {
      secure: { ok: true, hintKey: 'secureYes' }, serial: { ok: true, hintKey: 'serialNote' },
      fs: { ok: false, hintKey: 'fsNoCard' }, dir: { ok: true, hintKey: 'dirYes' }
    },
    warnings: ['fs'],
    authNote: true,
    forbiddenKeys: [
      'secureNo', 'secureCardNo', 'serialNo', 'serialNoCard', 'dirNo', 'serialBlockedEnv', 'fsBlockedEnv', 'dirBlockedEnv', 'idbNo', 'swNo', 'storageNo'
    ],
    requiredKeys: ['secureYes', 'serialNote', 'fsNoCard', 'fsNo', 'dirYes', 'authNote', 'subtitle']
  };
  await openCapabilities(page);
  const snap = await assertScenario(page, 'zh', scenario, probe, { serial: true, save: false, dir: true }, 'save-missing');
  expect(snap.dialogText, 'save-missing no secure warning').not.toContain('当前不是 HTTPS');
  expect(snap.dialogText, 'save-missing no serial warning').not.toContain('此浏览器不支持 Web Serial');
  expect(snap.dialogText, 'save-missing no directory-blame').not.toContain('此浏览器不支持目录选择');
  expect(snap.dialogText, 'save-missing browser download fallback copy').toContain('CSV 仍可通过浏览器下载方式获取');
  await screenshot(page, 'r6-capabilities-save-missing-zh');
  await closeCapabilities(page);
  let counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after save-missing dialog');
  // Browser-download CSV still works when showSaveFilePicker is absent; no File System Access path is offered.
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 15_000);
  const csv = await exportCurrentCsv(page, 'r6_no_save_api_browser_download_9x9.csv');
  expect(csv.columns.length, 'CSV columns').toBe(86);
  expect(csv.columns[5], 'first sensor column').toBe('R01C01_ohm');
  expect(csv.rows.length, 'CSV rows').toBe(1);
  expect(csv.rows[0]!.length, 'CSV row width').toBe(86);
  await expect(page.getByTestId('csv-result')).toContainText('已发起下载', { timeout: 20_000 });
  await expect(page.getByTestId('csv-result')).toHaveClass(/download/);
  await expect(page.getByTestId('csv-result-title')).toContainText('已发起下载');
  await expect(page.getByTestId('csv-dest-download')).toHaveClass(/active/);
  await expect(page.getByTestId('csv-dest-fs')).toBeDisabled();
  await expect(page.getByTestId('csv-export-fs')).toBeDisabled();
  await screenshot(page, 'r6-capabilities-no-save-browser-download');
  await stopBoard(page);
  counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after browser-download CSV');
  expect(events.downloads, 'exactly one browser download').toBe(1);
  expect(events.downloadNames.some((n) => n.endsWith('.csv')), 'CSV download event').toBe(true);
  expect(events.fileChoosers, 'no file chooser').toBe(0);
  const csvInfo = {
    file: csv.path, bytes: fs.statSync(csv.path).size, columns: csv.columns.length, rows: csv.rows.length,
    firstRowHead: csv.rows[0]!.slice(0, 5), downloadCounter: events.downloads, downloadNames: events.downloadNames, saveApiType: probe.showSaveFilePickerType
  };
  writeEvidence('r6-capability-save-missing.json', {
    mode: 'controlled-stand-in',
    config,
    probe,
    state: snap,
    browserDownloadCsv: csvInfo,
    sideEffects: { fileChoosers: events.fileChoosers, downloads: events.downloads },
    counters: counters.controlled,
    errors
  });
  expect(errors, 'no page/console errors').toEqual([]);
});

test('r6 controlled (secure, serial and save both missing): two independent warnings, directory still available, simulator works', async ({ page }) => {
  test.setTimeout(120_000);
  const errors = trackErrors(page);
  const events = trackEvents(page);
  const config: CapConfig = { secure: true, serial: false, save: false, dir: true };
  await installControlledCaps(page, config);
  await openApp(page);
  const probe = await readProbe(page);
  assertProbeMatchesConfig(probe, config);
  const scenario: ScenarioExpect = {
    cards: {
      secure: { ok: true, hintKey: 'secureYes' }, serial: { ok: false, hintKey: 'serialNoCard' },
      fs: { ok: false, hintKey: 'fsNoCard' }, dir: { ok: true, hintKey: 'dirYes' }
    },
    warnings: ['serial', 'fs'],
    authNote: true,
    forbiddenKeys: ['secureNo', 'secureCardNo', 'serialBlockedEnv', 'fsBlockedEnv', 'dirNo', 'dirBlockedEnv', 'idbNo', 'swNo', 'storageNo'],
    requiredKeys: ['secureYes', 'serialNoCard', 'serialNo', 'fsNoCard', 'fsNo', 'dirYes', 'authNote', 'subtitle']
  };
  await openCapabilities(page);
  const snap = await assertScenario(page, 'zh', scenario, probe, { serial: false, save: false, dir: true }, 'both-missing');
  expect(snap.dialogText, 'both-missing no secure warning').not.toContain('当前不是 HTTPS');
  expect(snap.dialogText, 'both-missing no environment-blame').not.toContain('非安全上下文');
  const serialPos = snap.dialogText.indexOf(tr('zh', 'capabilities.serialNo'));
  const fsPos = snap.dialogText.indexOf(tr('zh', 'capabilities.fsNo'));
  expect(serialPos, 'serial warning present').toBeGreaterThanOrEqual(0);
  expect(fsPos, 'save warning present').toBeGreaterThan(serialPos);
  expect(snap.dialogText, 'directory remains independently available').toContain('可以请求选择目录');
  expect(snap.dialogText, 'no directory warning').not.toContain(tr('zh', 'capabilities.dirNo'));
  await screenshot(page, 'r6-capabilities-serial-and-save-missing-zh');
  await closeCapabilities(page);
  let counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after both-missing dialog');
  const simulator = await proveSimulatorWithoutSerial(page);
  counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after simulator with serial+save missing');
  expect(events.fileChoosers).toBe(0);
  expect(events.downloads).toBe(0);
  writeEvidence('r6-capability-serial-and-save-missing.json', {
    mode: 'controlled-stand-in',
    config,
    probe,
    state: snap,
    simulator,
    sideEffects: { fileChoosers: events.fileChoosers, downloads: events.downloads },
    counters: counters.controlled,
    errors
  });
  expect(errors, 'no page/console errors').toEqual([]);
});

test('r6 controlled (insecure context with raw APIs present): environment warning only, no browser-blame, zh/en + reopen, zero picker calls', async ({ page }) => {
  test.setTimeout(90_000);
  const errors = trackErrors(page);
  const events = trackEvents(page);
  const config: CapConfig = { secure: false, serial: true, save: true, dir: true };
  await installControlledCaps(page, config);
  await openApp(page);
  const probe = await readProbe(page);
  assertProbeMatchesConfig(probe, config);
  expect(probe.secureContext, 'isSecureContext really overridden to false').toBe(false);
  expect(probe.serialRequestPortType, 'raw serial API still present').toBe('function');
  expect(probe.showSaveFilePickerType, 'raw save API still present').toBe('function');
  expect(probe.showDirectoryPickerType, 'raw directory API still present').toBe('function');
  const scenario: ScenarioExpect = {
    cards: {
      secure: { ok: false, hintKey: 'secureCardNo' }, serial: { ok: false, hintKey: 'serialBlockedEnv' },
      fs: { ok: false, hintKey: 'fsBlockedEnv' }, dir: { ok: false, hintKey: 'dirBlockedEnv' }
    },
    warnings: ['secure'],
    authNote: false,
    forbiddenKeys: ['serialNo', 'serialNoCard', 'fsNo', 'fsNoCard', 'dirNo', 'idbNo', 'swNo', 'storageNo', 'authNote'],
    requiredKeys: ['secureNo', 'secureCardNo', 'serialBlockedEnv', 'fsBlockedEnv', 'dirBlockedEnv', 'subtitle']
  };
  const raw = { serial: true, save: true, dir: true };
  await openCapabilities(page);
  const snapZh = await assertScenario(page, 'zh', scenario, probe, raw, 'insecure-zh');
  expect(snapZh.dialogText, 'insecure zh no browser-blame').not.toContain('浏览器不支持');
  expect(snapZh.dialogText, 'insecure zh one environment warning').toContain('当前页面不是安全上下文（HTTPS 或 localhost），因此 Web Serial、本地文件保存与目录选择不会开放');
  expect(snapZh.dialogText, 'insecure zh solution').toContain('请改用 HTTPS 地址或 localhost');
  expect(snapZh.dialogText, 'insecure zh sim/records/csv still work').toContain('模拟板、教程、样片档案、记录、回放与浏览器下载 CSV 仍可用');
  expect(snapZh.diagnosticsText, 'insecure raw APIs shown as functions').toContain('API 探测：serial=function · showSaveFilePicker=function · showDirectoryPicker=function');
  expect(snapZh.diagnosticsText, 'insecure secure=no in diagnostics').toContain('安全上下文=否');
  await screenshot(page, 'r6-capabilities-insecure-zh');
  await expandDiagnostics(page);
  const diagVisible = await page.getByTestId('capabilities-diagnostics').isVisible();
  expect(diagVisible).toBe(true);
  await screenshot(page, 'r6-capabilities-insecure-zh-diag');
  await closeCapabilities(page);
  let counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after insecure zh dialog');
  await switchLanguage(page, 'en');
  await openCapabilities(page);
  const snapEn = await assertScenario(page, 'en', scenario, probe, raw, 'insecure-en');
  expect(snapEn.dialogText, 'insecure en no browser-blame').not.toContain('does not support');
  expect(snapEn.dialogText, 'insecure en one environment warning').toContain('This page is not a secure context (HTTPS or localhost), so Web Serial, local file saving and directory picking are not available');
  expect(snapEn.dialogText, 'insecure en solution').toContain('Open the site via HTTPS or localhost');
  expect(snapEn.dialogText, 'insecure en sim/records/csv still work').toContain('simulators, tutorial, sensor profiles, recordings, replay and browser-download CSV still work');
  expect(snapEn.diagnosticsText, 'insecure en raw APIs shown as functions').toContain('API probe: serial=function · showSaveFilePicker=function · showDirectoryPicker=function');
  expect(snapEn.diagnosticsText, 'insecure en secure context=no').toContain('secure context=no');
  await screenshot(page, 'r6-capabilities-insecure-en');
  await closeCapabilities(page);
  counters = await readCounters(page);
  expectControlledSpiesZero(counters, 'after insecure en reopen');
  expect(events.fileChoosers).toBe(0);
  expect(events.downloads).toBe(0);
  writeEvidence('r6-capability-insecure.json', {
    mode: 'controlled-stand-in',
    config,
    probe,
    rawApisStillPresent: raw,
    states: [{ locale: 'zh', diagnosticsExpanded: diagVisible, ...snapZh }, { locale: 'en', ...snapEn }],
    sideEffects: { fileChoosers: events.fileChoosers, downloads: events.downloads },
    counters: counters.controlled,
    errors
  });
  expect(errors, 'no page/console errors').toEqual([]);
});

test('r6 controlled reopen refresh: removing directory only stays independent; removing serial+save updates cards, warnings and auth note', async ({ page }) => {
  test.setTimeout(90_000);
  const errors = trackErrors(page);
  const events = trackEvents(page);
  const initial: CapConfig = { secure: true, serial: true, save: true, dir: true };
  await installControlledCaps(page, initial);
  await openApp(page);
  const storageBefore = await localStorageSnapshot(page);
  const debugBefore = debugSummary(await readDebug(page));
  const allScenario: ScenarioExpect = {
    cards: {
      secure: { ok: true, hintKey: 'secureYes' }, serial: { ok: true, hintKey: 'serialNote' },
      fs: { ok: true, hintKey: 'fsYes' }, dir: { ok: true, hintKey: 'dirYes' }
    },
    warnings: [], authNote: true,
    forbiddenKeys: ['secureNo', 'secureCardNo', 'serialNo', 'serialNoCard', 'fsNo', 'fsNoCard', 'dirNo', 'serialBlockedEnv', 'fsBlockedEnv', 'dirBlockedEnv', 'idbNo', 'swNo', 'storageNo'],
    requiredKeys: ['secureYes', 'serialNote', 'fsYes', 'dirYes', 'authNote', 'subtitle']
  };
  const t0 = await readProbe(page);
  assertProbeMatchesConfig(t0, initial);
  await openCapabilities(page);
  const snapAll = await assertScenario(page, 'zh', allScenario, t0, { serial: true, save: true, dir: true }, 'refresh-all');
  await closeCapabilities(page);
  expectControlledSpiesZero(await readCounters(page), 'after all-available');
  // Reopen refreshes the probe: only the directory API disappears; file saving and serial stay independent; no warning appears.
  const dirRemoved: CapConfig = { secure: true, serial: true, save: true, dir: false };
  await page.evaluate((cfg) => { (window as unknown as { __CAP_TEST__: { config: CapConfig } }).__CAP_TEST__.config = cfg; }, dirRemoved);
  const t1 = await readProbe(page);
  assertProbeMatchesConfig(t1, dirRemoved);
  const dirScenario: ScenarioExpect = {
    cards: {
      secure: { ok: true, hintKey: 'secureYes' }, serial: { ok: true, hintKey: 'serialNote' },
      fs: { ok: true, hintKey: 'fsYes' }, dir: { ok: false, hintKey: 'dirNo' }
    },
    warnings: [], authNote: true,
    forbiddenKeys: ['secureNo', 'secureCardNo', 'serialNo', 'serialNoCard', 'fsNo', 'fsNoCard', 'serialBlockedEnv', 'fsBlockedEnv', 'dirBlockedEnv', 'idbNo', 'swNo', 'storageNo'],
    requiredKeys: ['secureYes', 'serialNote', 'fsYes', 'dirNo', 'authNote', 'subtitle']
  };
  await openCapabilities(page);
  const snapDir = await assertScenario(page, 'zh', dirScenario, t1, { serial: true, save: true, dir: false }, 'refresh-dir-removed');
  expect(snapDir.dialogText, 'dir removed: no bottom warning for directory').not.toContain(tr('zh', 'capabilities.serialNo'));
  expect(snapDir.dialogText, 'dir removed: directory hint once').toContain('此浏览器不支持目录选择 API（showDirectoryPicker）');
  await screenshot(page, 'r6-capabilities-reopen-dir-missing-zh');
  await closeCapabilities(page);
  expectControlledSpiesZero(await readCounters(page), 'after dir-removed reopen');
  // Reopen again: serial and save APIs disappear too; two independent warnings appear and the auth note hides.
  const serialSaveRemoved: CapConfig = { secure: true, serial: false, save: false, dir: false };
  await page.evaluate((cfg) => { (window as unknown as { __CAP_TEST__: { config: CapConfig } }).__CAP_TEST__.config = cfg; }, serialSaveRemoved);
  const t2 = await readProbe(page);
  assertProbeMatchesConfig(t2, serialSaveRemoved);
  const noneScenario: ScenarioExpect = {
    cards: {
      secure: { ok: true, hintKey: 'secureYes' }, serial: { ok: false, hintKey: 'serialNoCard' },
      fs: { ok: false, hintKey: 'fsNoCard' }, dir: { ok: false, hintKey: 'dirNo' }
    },
    warnings: ['serial', 'fs'], authNote: false,
    forbiddenKeys: ['secureNo', 'secureCardNo', 'serialBlockedEnv', 'fsBlockedEnv', 'dirBlockedEnv', 'idbNo', 'swNo', 'storageNo', 'authNote'],
    requiredKeys: ['secureYes', 'serialNoCard', 'serialNo', 'fsNoCard', 'fsNo', 'dirNo']
  };
  await openCapabilities(page);
  const snapNone = await assertScenario(page, 'zh', noneScenario, t2, { serial: false, save: false, dir: false }, 'refresh-serial-save-removed');
  expect(snapNone.dialogText, 'auth note hidden when nothing can be requested').not.toContain(tr('zh', 'capabilities.authNote'));
  expect(snapNone.dialogText, 'environment remains secure').toContain('当前页面处于安全上下文');
  await screenshot(page, 'r6-capabilities-reopen-refresh-zh');
  await closeCapabilities(page);
  expectControlledSpiesZero(await readCounters(page), 'after serial+save-removed reopen');
  expect(await localStorageSnapshot(page), 'dialog reopen wrote no storage').toEqual(storageBefore);
  expect(debugSummary(await readDebug(page)), 'no boards/recordings/port traffic').toEqual(debugBefore);
  expect(events.fileChoosers).toBe(0);
  expect(events.downloads).toBe(0);
  writeEvidence('r6-capability-reopen-refresh.json', {
    mode: 'controlled-stand-in',
    note: 'API stubs changed while the dialog was closed; each open re-probes and renders the new state.',
    transitions: [
      { step: 'all available', config: initial, probe: t0, state: snapAll },
      { step: 'directory API removed', config: dirRemoved, probe: t1, state: snapDir },
      { step: 'serial + save APIs also removed', config: serialSaveRemoved, probe: t2, state: snapNone }
    ],
    sideEffects: { storageBefore, storageAfter: storageBefore, debugBefore, debugAfter: debugBefore, fileChoosers: events.fileChoosers, downloads: events.downloads },
    counters: (await readCounters(page)).controlled,
    errors
  });
  expect(errors, 'no page/console errors').toEqual([]);
});
