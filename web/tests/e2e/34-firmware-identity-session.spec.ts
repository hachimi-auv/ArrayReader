// W 分发复查 01: read-only firmware identity hints, dual-port conflict, session/toast scoping, stale async results,
// unplug/reconnect, bilingual copy, narrow/theme regression and no-write assertions.
// W 分发复查 01：只读固件身份提示、双口冲突、会话/提示作用域、旧异步结果、掉线重连、双语/窄屏/主题与无写入断言。
import { test, expect, type Page } from '@playwright/test';
import {
  SENSOR_S04, bindSensor, dismissConnectPrompt, openApp, readDebug, screenshot, selectBoard, skipTutorial,
  unplugSerial, writeEvidence
} from './helpers';
import {
  addV11Board, dismissPrompts, gotoBoards, gotoHeatmap, openV11, readV11, refreshDiag, selectV11Board,
  setSerialModeV11, startV11, stopV11, waitV11, writeV11Evidence
} from './v11-helpers';
import { zh } from '../../src/i18n/zh';
import { en } from '../../src/i18n/en';

const zhDict = zh as unknown as Record<string, string>;
const enDict = en as unknown as Record<string, string>;
const POS_ZH = ['板卡身份一致', '固件包兼容性请在桌面端核验', '未核验'];
const POS_EN = ['Board identity is consistent', 'verify firmware-package compatibility on the desktop', 'not verified'];
const OLD_ZH = '目标匹配';
const OLD_EN = 'Target matches';
const WRITE_KINDS = /FLASH|ERASE|WRITE|UPGRADE|INSTALL|DOWNLOAD|BOOT|DFU|PROGRAM|FIRMWARE/i;
const ALLOWED_KINDS = new Set(['GET_INFO', 'GET_STATUS', 'GET_PROFILE_STATUS', 'GET_TEMP', 'PING', 'START', 'START_PROFILE', 'STOP']);

function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  return errors;
}

async function switchLocale(page: Page, locale: 'zh' | 'en'): Promise<void> {
  await page.keyboard.press('Control+Comma');
  await expect(page.getByTestId('settings-dialog')).toBeVisible({ timeout: 5_000 });
  await page.getByTestId('settings-language').selectOption(locale);
  await page.getByTestId('settings-close').click();
  await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
  await expect(page.locator('html')).toHaveAttribute('lang', locale === 'en' ? 'en' : 'zh-CN');
  await page.waitForTimeout(180);
}

async function serialConnect(page: Page): Promise<void> {
  await page.getByTestId('connect-device').click();
  await expect(page.getByTestId('serial-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('serial-connect').click();
}

async function connectFirstSerial(page: Page, mode: string, expectState: 'idle' | 'rejected' = 'idle'): Promise<void> {
  await openV11(page, { serialMode: mode });
  await serialConnect(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await waitV11(page, (s) => s.boards.length === 1 && Boolean(s.boards[0]!.info) && (expectState === 'rejected' ? s.boards[0]!.state === 'rejected' : ['idle', 'rejected'].includes(s.boards[0]!.state)), 20_000);
  await dismissPrompts(page, 'cancel', 2_000);
}

async function readDispatch(page: Page): Promise<any> {
  return page.evaluate(() => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: any }).__ARRAYREADER_DEBUG__;
    const sel = d && d.selectedBoardId;
    const selectedId = sel && typeof sel === 'object' && 'value' in sel ? sel.value : (sel ?? null);
    const clone = (v: any) => { try { return v === undefined ? null : JSON.parse(JSON.stringify(v)); } catch { return null; } };
    const boards = (d && d.boards ? Array.from(d.boards) : []).map((b: any) => {
      let fw: any = null;
      try { fw = d.workbench.firmwareReadOnlyForBoard(b); } catch { fw = null; }
      let sid: number | null = null;
      try { sid = d.runtimes && d.runtimes.get ? (d.runtimes.get(b.id)?.activeSession?.sid ?? null) : null; } catch { sid = null; }
      return {
        id: b.id, label: b.label, state: b.state, sourceKind: b.sourceKind, role: Number(b.role ?? 0),
        interfaces: Array.isArray(b.interfaces) ? b.interfaces.map((x: any) => ({ role: Number(x.role), active: Boolean(x.active), present: Boolean(x.present) })) : [],
        sid, framesReceived: Number(b.framesReceived ?? 0),
        boot: b.info?.boot ?? null, identity: clone(b.info?.identity), firmwareVersion: b.info?.firmwareVersion ?? null,
        interfaceConflict: clone(b.interfaceConflict), profileStatus: clone(b.profileStatus), profileStatusProblem: b.profileStatusProblem ?? null,
        admissionStatus: b.admissionStatus ?? null, admissionOk: Boolean(b.admissionOk), lastError: clone(b.lastError),
        fw: clone(fw)
      };
    });
    const toasts = Array.from(document.querySelectorAll('[data-testid="toast-item"]')).map((el) => ((el as HTMLElement).innerText || '').replace(/\s+/g, ' ').trim());
    const host = document.querySelector('[data-testid="toast-host"]') as HTMLElement | null;
    return { selectedId, boards, toasts, toastHostText: host ? (host.innerText || '').replace(/\s+/g, ' ').trim() : '' };
  });
}

async function readFirmware(page: Page): Promise<any> {
  await page.waitForTimeout(140);
  return page.evaluate(() => {
    const q = (sel: string) => document.querySelector(sel) as HTMLElement | null;
    const txt = (sel: string): string | null => { const el = q(sel); if (!el) return null; const cs = getComputedStyle(el); const r = el.getBoundingClientRect(); if (cs.display === 'none' || r.width <= 0 || r.height <= 0) return null; return (el.innerText || '').replace(/\s+/g, ' ').trim(); };
    const panel = q('[data-testid="firmware-panel"]');
    const pr = panel ? panel.getBoundingClientRect() : null;
    const rec = q('[data-testid="firmware-recommendation"]');
    const st = q('[data-testid="firmware-status"]');
    const sb = q('.sidebar');
    return {
      panelVisible: Boolean(panel && pr && pr.width > 0 && pr.height > 0),
      panelText: panel ? (panel.innerText || '').replace(/\s+/g, ' ').trim() : '',
      panelRect: pr ? { x: Math.round(pr.x), y: Math.round(pr.y), right: Math.round(pr.right), bottom: Math.round(pr.bottom), w: Math.round(pr.width), h: Math.round(pr.height) } : null,
      recommendation: rec ? {
        text: (rec.innerText || '').replace(/\s+/g, ' ').trim(),
        dataMatch: rec.getAttribute('data-match'), dataIdentityConsistent: rec.getAttribute('data-identity-consistent'), dataPortConflict: rec.getAttribute('data-port-conflict')
      } : null,
      target: q('[data-testid="firmware-target"]')?.getAttribute('data-target') ?? null,
      observed: q('[data-testid="firmware-observed"]')?.getAttribute('data-observed') ?? null,
      status: st ? { text: (st.innerText || '').replace(/\s+/g, ' ').trim(), dataStatus: st.getAttribute('data-status'), dataGate: st.getAttribute('data-gate'), dataIdentityOk: st.getAttribute('data-identity-ok') } : null,
      layout: q('[data-testid="firmware-layout"]')?.getAttribute('data-layout') ?? null,
      interfaceNote: txt('[data-testid="firmware-interface-note"]'),
      packageUnverified: txt('[data-testid="firmware-package-unverified"]'),
      limits: txt('[data-testid="firmware-limits"]'),
      panelControls: panel ? panel.querySelectorAll('button, input, select, textarea, a[href], [role="button"]').length : 0,
      panelLinks: panel ? panel.querySelectorAll('a[href]').length : 0,
      panelOverflow: panel ? panel.scrollWidth - panel.clientWidth : null,
      sidebarOverflow: sb ? sb.scrollWidth - sb.clientWidth : null,
      docOverflow: document.documentElement.scrollWidth - window.innerWidth,
      sidebarOpen: Boolean(sb && sb.classList.contains('open') && sb.getBoundingClientRect().width > 0),
      htmlLang: document.documentElement.lang
    };
  });
}

async function readBoardCenter(page: Page): Promise<any> {
  await page.waitForTimeout(120);
  return page.evaluate(() => {
    const rows = Array.from(document.querySelectorAll('.current-row')).map((row) => {
      const idEl = row.querySelector('[data-testid="current-board-identity"]') as HTMLElement | null;
      return {
        label: (row.querySelector('strong')?.textContent ?? '').trim(),
        text: idEl ? (idEl.innerText || '').replace(/\s+/g, ' ').trim() : '',
        target: idEl?.getAttribute('data-target') ?? null, observed: idEl?.getAttribute('data-observed') ?? null,
        status: idEl?.getAttribute('data-status') ?? null, layout: idEl?.getAttribute('data-layout') ?? null,
        identityOk: idEl?.getAttribute('data-identity-ok') ?? null, handshakeValid: idEl?.getAttribute('data-handshake-valid') ?? null,
        portConflict: idEl?.getAttribute('data-port-conflict') ?? null
      };
    });
    const note = document.querySelector('[data-testid="firmware-readonly-note"]') as HTMLElement | null;
    const nr = note ? note.getBoundingClientRect() : null;
    return {
      rows,
      noteVisible: Boolean(note && nr && nr.width > 0 && nr.height > 0),
      note: note ? (note.innerText || '').replace(/\s+/g, ' ').trim() : null,
      noteControls: note ? note.querySelectorAll('button, input, a[href], [role="button"]').length : 0,
      pageText: (document.body.innerText || '').replace(/\s+/g, ' '),
      docOverflow: document.documentElement.scrollWidth - window.innerWidth
    };
  });
}

async function auditNoWriteControls(page: Page): Promise<any> {
  return page.evaluate(() => {
    const actionRe = /安装|烧录|刷写|擦除|升级|回滚|写入固件|install|flash|erase|upgrade|rollback/i;
    const clickables = Array.from(document.querySelectorAll('button, a[href], input[type="file"], input[type="submit"]')) as HTMLElement[];
    const offenders = clickables.map((el) => ({
      tag: el.tagName,
      text: (el.innerText || el.getAttribute('aria-label') || el.getAttribute('title') || '').replace(/\s+/g, ' ').trim().slice(0, 140),
      href: el.getAttribute('href')
    })).filter((x) => actionRe.test(x.text) || /\.bin|\.hex|\.elf|\.dfu|firmware|install|flash/i.test(x.href || ''));
    const firmwareLinks = Array.from(document.querySelectorAll('a[href]')).map((a) => ({ href: a.getAttribute('href') || '', text: (a.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 120) }))
      .filter((x) => /\.bin|\.hex|\.elf|\.dfu|firmware|install|flash|erase|upgrade|rollback/i.test(x.href + ' ' + x.text));
    return { offenders, firmwareLinks, downloadLinks: document.querySelectorAll('a[download]').length, fileInputs: document.querySelectorAll('input[type="file"]').length };
  });
}

async function injectDrop(page: Page): Promise<void> {
  await page.keyboard.press('Control+Shift+P');
  await expect(page.getByTestId('command-palette')).toBeVisible({ timeout: 5_000 });
  await page.getByTestId('palette-input').fill('drop');
  await page.getByTestId('palette-item-simulate.drop').click();
  await expect(page.getByTestId('command-palette')).toHaveCount(0, { timeout: 5_000 });
}

/** Delay only the next runtime.requestProfileStatus call so a 0x89 refresh is in flight while we switch/reconnect. */
async function delayNextProfileStatus(page: Page, boardId: string, delayMs: number): Promise<boolean> {
  return page.evaluate(({ boardId, delayMs }) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: any }).__ARRAYREADER_DEBUG__;
    const rt = d && d.runtimes && d.runtimes.get ? d.runtimes.get(boardId) : null;
    if (!rt || typeof rt.requestProfileStatus !== 'function') return false;
    const orig = rt.requestProfileStatus.bind(rt);
    let first = true;
    rt.requestProfileStatus = async (...args: any[]) => {
      if (!first) return orig(...args);
      first = false;
      const result = await orig(...args);
      await new Promise((resolve) => setTimeout(resolve, delayMs));
      return result;
    };
    return true;
  }, { boardId, delayMs });
}

/** Delay only the next runtime.disconnect call so a serial reconnect resolves after we switch to another board. */
async function delayNextDisconnect(page: Page, boardId: string, delayMs: number): Promise<boolean> {
  return page.evaluate(({ boardId, delayMs }) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__?: any }).__ARRAYREADER_DEBUG__;
    const rt = d && d.runtimes && d.runtimes.get ? d.runtimes.get(boardId) : null;
    if (!rt || typeof rt.disconnect !== 'function') return false;
    const orig = rt.disconnect.bind(rt);
    let first = true;
    rt.disconnect = (...args: any[]) => {
      if (!first) return orig(...args);
      first = false;
      return new Promise((resolve) => setTimeout(() => resolve(orig(...args)), delayMs));
    };
    return true;
  }, { boardId, delayMs });
}

async function ensureSidebarOpen(page: Page): Promise<void> {
  if (await page.locator('.sidebar.open').count()) return;
  await page.locator('.canvas-box').focus().catch(() => {});
  await page.keyboard.press('Control+KeyB');
  await expect(page.locator('.sidebar.open')).toBeVisible({ timeout: 5_000 });
}

async function waitRow(page: Page, label: string, predicate: (row: any) => boolean, timeout = 8_000): Promise<{ row: any; bc: any }> {
  const start = Date.now();
  let last: any = null;
  while (Date.now() - start < timeout) {
    const bc = await readBoardCenter(page);
    last = bc.rows.find((r: any) => r.label === label) ?? null;
    if (last && predicate(last)) return { row: last, bc };
    await page.waitForTimeout(100);
  }
  throw new Error('waitRow timed out for ' + label + ': ' + JSON.stringify(last));
}

async function assertNoWriteTraffic(traffic: Array<{ kind: string }>): Promise<void> {
  for (const entry of traffic) {
    expect(WRITE_KINDS.test(entry.kind), 'no firmware write command on the wire: ' + entry.kind).toBe(false);
    expect(ALLOWED_KINDS.has(entry.kind), 'only read/control commands on the wire: ' + entry.kind).toBe(true);
  }
}

test('r8fw-34 i18n: new firmware copy exists in zh/en, placeholders align and no package-approval phrasing remains', async () => {
  const keys = [
    'sidebar.firmwareMatch', 'sidebar.firmwareMismatch', 'sidebar.firmwarePortConflict', 'sidebar.firmwareConnectedSingle',
    'sidebar.firmwareConnectedDual', 'sidebar.firmwareSimInterfaces', 'sidebar.firmwarePackageUnverified', 'sidebar.firmwareLimits',
    'sidebar.firmwareReadOnly', 'boards.l1.firmwareNote', 'boards.l1.readonly', 'boards.identity.portConflict',
    'boards.identity.noHandshake', 'boards.identity.layoutUnsupported'
  ];
  const zk = Object.keys(zhDict).sort();
  const ek = Object.keys(enDict).sort();
  expect(ek, 'zh/en i18n key sets must stay identical').toEqual(zk);
  for (const k of keys) {
    expect(zhDict[k], 'zh missing ' + k).toBeTruthy();
    expect(enDict[k], 'en missing ' + k).toBeTruthy();
  }
  const ph = (s: string) => [...s.matchAll(/\{([a-zA-Z0-9_]+)\}/g)].map((m) => m[1]).sort().join(',');
  expect(zk.filter((k) => ph(zhDict[k]!) !== ph(enDict[k]!)), 'zh/en placeholders must align').toEqual([]);

  for (const token of POS_ZH) expect(zhDict['sidebar.firmwareMatch']).toContain(token);
  for (const token of POS_EN) expect(enDict['sidebar.firmwareMatch']).toContain(token);
  expect(zhDict['sidebar.firmwareMatch']).not.toContain(OLD_ZH);
  expect(enDict['sidebar.firmwareMatch']).not.toContain(OLD_EN);
  expect(zhDict['sidebar.firmwareMatch']).toContain('网页不安装/不烧录');
  expect(enDict['sidebar.firmwareMatch']).toContain('never installs or flashes');

  expect(zhDict['sidebar.firmwareMismatch']).toContain('不显示身份一致结论');
  expect(zhDict['sidebar.firmwareMismatch']).toContain('回桌面核验固件包兼容性');
  expect(enDict['sidebar.firmwareMismatch']).toContain('no identity-consistent conclusion is shown');
  expect(enDict['sidebar.firmwareMismatch']).toContain('verify firmware-package compatibility on the desktop');

  expect(zhDict['sidebar.firmwarePortConflict']).toContain('双口身份冲突');
  expect(zhDict['sidebar.firmwarePortConflict']).toContain('不显示身份一致结论');
  expect(zhDict['sidebar.firmwarePortConflict']).toContain('固件包兼容性请在桌面端核验');
  expect(enDict['sidebar.firmwarePortConflict']).toContain('Dual-port identity conflict');
  expect(enDict['sidebar.firmwarePortConflict']).toContain('no identity-consistent conclusion is shown');

  expect(zhDict['sidebar.firmwarePackageUnverified']).toContain('未核验');
  expect(zhDict['sidebar.firmwarePackageUnverified']).toContain('不读取签名');
  expect(enDict['sidebar.firmwarePackageUnverified']).toContain('not verified');
  expect(enDict['sidebar.firmwarePackageUnverified']).toContain('does not read signatures');

  for (const token of ['实际硬件写入未开放', '候选未实板验证', 'H750 不承诺双分区/断电无损回滚', 'H743 双 Bank 不等于 OTA']) expect(zhDict['sidebar.firmwareLimits']).toContain(token);
  for (const token of ['Hardware writes are not enabled', 'not verified on real hardware', 'H750 does not promise', 'H743 dual-bank is not OTA']) expect(enDict['sidebar.firmwareLimits']).toContain(token);

  for (const token of ['已连接 1 个接口', '仅接上另一接口', '不会开放烧录']) expect(zhDict['sidebar.firmwareConnectedSingle']).toContain(token);
  for (const token of ['1 interface connected', 'Attaching the other interface', 'never enables flashing']) expect(enDict['sidebar.firmwareConnectedSingle']).toContain(token);
  expect(zhDict['sidebar.firmwareConnectedDual']).toContain('当前控制接口');
  expect(enDict['sidebar.firmwareConnectedDual']).toContain('current control interface');
  expect(zhDict['sidebar.firmwareSimInterfaces']).toContain('即使同时连接两根线也不会开放烧录');
  expect(enDict['sidebar.firmwareSimInterfaces']).toContain('even connecting both cables would not enable flashing');

  expect(zhDict['sidebar.firmwareReadOnly']).toContain('不提供下载、安装、擦除、烧录、升级或回滚入口');
  expect(enDict['sidebar.firmwareReadOnly']).toContain('no download, install, erase, flash, upgrade or rollback entry point');
  for (const token of ['未核验', '不会因此开放烧录', 'H750 不承诺', 'H743 双 Bank 不等于 OTA']) expect(zhDict['boards.l1.firmwareNote']).toContain(token);
  for (const token of ['not verified', 'never enables flashing', 'H750 does not promise', 'H743 dual-bank is not OTA']) expect(enDict['boards.l1.firmwareNote']).toContain(token);
  expect(zhDict['boards.l1.readonly']).toContain('固件包未核验');
  expect(enDict['boards.l1.readonly']).toContain('firmware packages are not verified');

  for (const key of ['sidebar.firmwareMatch', 'sidebar.firmwareMismatch', 'sidebar.firmwarePortConflict', 'boards.l1.firmwareNote', 'boards.l1.readonly']) {
    expect(zhDict[key], key + ' must not claim package matching').not.toContain(OLD_ZH);
    expect(enDict[key], key + ' must not claim package matching').not.toContain(OLD_EN);
  }
  writeEvidence('r8fw-34-i18n-keys.json', {
    zhKeys: zk.length, enKeys: ek.length, keySetsEqual: true,
    firmwareMatch: { zh: zhDict['sidebar.firmwareMatch'], en: enDict['sidebar.firmwareMatch'] },
    firmwareMismatch: { zh: zhDict['sidebar.firmwareMismatch'], en: enDict['sidebar.firmwareMismatch'] },
    firmwarePortConflict: { zh: zhDict['sidebar.firmwarePortConflict'], en: enDict['sidebar.firmwarePortConflict'] },
    firmwareLimits: { zh: zhDict['sidebar.firmwareLimits'], en: enDict['sidebar.firmwareLimits'] },
    l1FirmwareNote: { zh: zhDict['boards.l1.firmwareNote'], en: enDict['boards.l1.firmwareNote'] }
  });
});

test('r8fw-34 affirmative firmware panel + notes + BoardCenter stay read-only and bilingual (sim H743, 1440x850)', async ({ browser }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await ctx.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openV11(page);
  const board = await addV11Board(page, 'h743');
  const evidence: Record<string, unknown> = { boardId: board.id, boardLabel: board.label, states: [] };

  // ---------- zh ----------
  let fw = await readFirmware(page);
  expect(fw.panelVisible, 'zh firmware panel visible').toBe(true);
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.recommendation.dataIdentityConsistent).toBe('true');
  expect(fw.recommendation.dataPortConflict).toBe('false');
  expect(fw.recommendation.text).toBe(zhDict['sidebar.firmwareMatch']);
  for (const token of POS_ZH) expect(fw.recommendation.text).toContain(token);
  expect(fw.recommendation.text).not.toContain(OLD_ZH);
  expect(fw.panelText).not.toContain(OLD_ZH);
  expect(fw.panelText).not.toContain('inspector.');
  expect(fw.packageUnverified).toBe(zhDict['sidebar.firmwarePackageUnverified']);
  expect(fw.limits).toBe(zhDict['sidebar.firmwareLimits']);
  expect(fw.limits).toContain('实际硬件写入未开放');
  expect(fw.interfaceNote).toContain('模拟接口：USB1');
  expect(fw.interfaceNote).toContain('USB2 · UART 115200');
  expect(fw.interfaceNote).toContain('（虚拟）');
  expect(fw.interfaceNote).toContain('即使同时连接两根线也不会开放烧录');
  expect(fw.panelControls, 'firmware panel has no button/input/link/select').toBe(0);
  expect(fw.panelLinks).toBe(0);
  expect(fw.status.dataIdentityOk).toBe('true');
  expect(fw.status.dataGate).toBe('ok');
  let controls = await auditNoWriteControls(page);
  expect(controls.offenders, 'no install/flash/erase/upgrade/rollback controls on heatmap').toEqual([]);
  expect(controls.firmwareLinks).toEqual([]);
  let dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.fw).toMatchObject({ handshakeValid: true, identityConsistent: true, interfaceConflict: false, packageStatus: 'not_verified', recommendation: 'identity_consistent', gateCode: 'ok' });
  await screenshot(page, 'r8fw-34-1440x850-zh-sim-firmware-consistent');
  evidence.states = [...(evidence.states as unknown[]), { locale: 'zh', firmware: fw, controls }];

  // BoardCenter zh: read-only note in the L1 card, current-board row bound to the live handshake.
  await gotoBoards(page);
  let bc = await readBoardCenter(page);
  expect(bc.noteVisible, 'firmware-readonly-note visible in BoardCenter L1 card').toBe(true);
  expect(bc.note).toBe(zhDict['boards.l1.firmwareNote']);
  for (const token of ['未核验', '不会因此开放烧录', 'H750 不承诺', 'H743 双 Bank 不等于 OTA']) expect(bc.note).toContain(token);
  expect(bc.noteControls, 'readonly note has no controls').toBe(0);
  expect(bc.pageText).toContain('固件包未核验');
  expect(bc.pageText).not.toContain(OLD_ZH);
  let row = bc.rows.find((r: any) => r.label === board.label);
  expect(row, 'current-board row for H743 exists').toBeTruthy();
  expect(row.handshakeValid).toBe('true');
  expect(row.identityOk).toBe('true');
  expect(row.portConflict).toBe('false');
  expect(row.text).toContain('目标 H743VI');
  expect(row.text).toContain('身份 证据一致');
  expect(row.text).not.toContain('目标匹配');
  controls = await auditNoWriteControls(page);
  expect(controls.offenders, 'no install/flash/erase controls on BoardCenter').toEqual([]);
  expect(controls.firmwareLinks).toEqual([]);
  await screenshot(page, 'r8fw-34-1440x850-zh-boardcenter-notes');

  // ---------- en ----------
  await switchLocale(page, 'en');
  bc = await readBoardCenter(page);
  expect(bc.note).toBe(enDict['boards.l1.firmwareNote']);
  for (const token of ['read-only', 'not verified', 'never enables flashing', 'H750 does not promise', 'H743 dual-bank is not OTA']) expect(bc.note).toContain(token);
  expect(bc.pageText).toContain('firmware packages are not verified');
  expect(bc.pageText).not.toContain(OLD_EN);
  row = bc.rows.find((r: any) => r.label === board.label);
  expect(row).toBeTruthy();
  expect(row.handshakeValid).toBe('true');
  expect(row.identityOk).toBe('true');
  expect(row.portConflict).toBe('false');
  expect(row.text).toContain('Evidence consistent');
  expect(row.text).not.toContain(OLD_EN);
  await screenshot(page, 'r8fw-34-1440x850-en-boardcenter-notes');

  await gotoHeatmap(page);
  await selectV11Board(page, board.id).catch(() => {});
  fw = await readFirmware(page);
  expect(fw.recommendation.text).toBe(enDict['sidebar.firmwareMatch']);
  for (const token of POS_EN) expect(fw.recommendation.text).toContain(token);
  expect(fw.recommendation.text).not.toContain(OLD_EN);
  expect(fw.panelText).not.toContain(OLD_EN);
  expect(fw.packageUnverified).toBe(enDict['sidebar.firmwarePackageUnverified']);
  expect(fw.limits).toBe(enDict['sidebar.firmwareLimits']);
  expect(fw.limits).toContain('Hardware writes are not enabled');
  expect(fw.limits).toContain('H750 does not promise');
  expect(fw.limits).toContain('H743 dual-bank is not OTA');
  expect(fw.interfaceNote).toContain('Simulated interfaces: USB1');
  expect(fw.interfaceNote).toContain('USB2 · UART 115200');
  expect(fw.interfaceNote).toContain('(virtual)');
  expect(fw.interfaceNote).toContain('even connecting both cables would not enable flashing');
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.recommendation.dataIdentityConsistent).toBe('true');
  expect(fw.recommendation.dataPortConflict).toBe('false');
  expect(fw.panelControls).toBe(0);
  controls = await auditNoWriteControls(page);
  expect(controls.offenders).toEqual([]);
  expect(controls.firmwareLinks).toEqual([]);
  await screenshot(page, 'r8fw-34-1440x850-en-sim-firmware-consistent');
  evidence.states = [...(evidence.states as unknown[]), { locale: 'en', firmware: fw, controls }];

  expect(errors, 'no page/console errors').toEqual([]);
  writeEvidence('r8fw-34-affirmative-readonly.json', { ...evidence, errors });
  await ctx.close();
});

test('r8fw-34 negative identities never show an affirmative conclusion (unverified/conflict/flash/layout/rev; zh/en)', async ({ browser }) => {
  test.setTimeout(300_000);
  const cases = [
    { mode: 'v11unverified', gate: 'unverified', statusKey: 'boards.identity.unverified', target: '2', observed: '0', layout: '1', status: '0' },
    { mode: 'v11conflict', gate: 'conflict', statusKey: 'boards.identity.conflict', target: '2', observed: '1', layout: '1', status: '2' },
    { mode: 'v11flash128', gate: 'conflict', statusKey: 'boards.identity.conflict', target: '2', observed: '2', layout: '1', status: '1' },
    { mode: 'v11flash2048', gate: 'conflict', statusKey: 'boards.identity.conflict', target: '1', observed: '1', layout: '1', status: '1' },
    { mode: 'v11badlayout', gate: 'layout_unsupported', statusKey: 'boards.identity.layoutUnsupported', target: '2', observed: '2', layout: '2', status: '1' },
    { mode: 'v11badrev', gate: 'conflict', statusKey: 'boards.identity.conflict', target: '2', observed: '2', layout: '1', status: '1' }
  ];
  const evidence: Array<Record<string, unknown>> = [];
  const errors: string[] = [];
  for (const c of cases) {
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
    const page = await ctx.newPage();
    page.on('pageerror', (err) => errors.push(c.mode + ' PAGEERROR ' + String(err)));
    page.on('console', (msg) => { if (msg.type() === 'error') errors.push(c.mode + ' CONSOLE ' + msg.text()); });
    await connectFirstSerial(page, c.mode, 'rejected');
    const dispatch = await readDispatch(page);
    expect(dispatch.boards.length, c.mode + ' one rejected board').toBe(1);
    const b = dispatch.boards[0]!;
    expect(b.state, c.mode + ' rejected').toBe('rejected');
    expect(b.admissionOk, c.mode + ' admission not ok').toBe(false);
    expect(b.fw.handshakeValid, c.mode + ' valid handshake so the read-only panel can explain').toBe(true);
    expect(b.fw.identityConsistent, c.mode + ' no affirmative identity').toBe(false);
    expect(b.fw.interfaceConflict).toBe(false);
    expect(b.fw.gateCode, c.mode + ' gate code').toBe(c.gate);
    expect(b.fw.recommendation, c.mode + ' recommendation').toBe('verify_on_desktop');
    expect(b.fw.packageStatus, c.mode + ' package status').toBe('not_verified');
    expect(b.fw.boot).toBe(123);

    // zh firmware panel
    let fw = await readFirmware(page);
    expect(fw.panelVisible, c.mode + ' zh panel visible').toBe(true);
    expect(fw.recommendation.dataMatch).toBe('false');
    expect(fw.recommendation.dataIdentityConsistent).toBe('false');
    expect(fw.recommendation.dataPortConflict).toBe('false');
    expect(fw.recommendation.text, c.mode + ' zh mismatch copy').toBe(zhDict['sidebar.firmwareMismatch']);
    expect(fw.recommendation.text).not.toContain('板卡身份一致');
    expect(fw.recommendation.text).not.toContain(OLD_ZH);
    expect(fw.panelText).not.toContain('板卡身份一致');
    expect(fw.panelText).not.toContain(OLD_ZH);
    expect(fw.status.dataGate, c.mode + ' data-gate').toBe(c.gate);
    expect(fw.status.dataIdentityOk).toBe('false');
    expect(fw.status.text).toBe(zhDict[c.statusKey]);
    expect(fw.target).toBe(c.target);
    expect(fw.observed).toBe(c.observed);
    expect(fw.layout).toBe(c.layout);
    expect(fw.packageUnverified).toBe(zhDict['sidebar.firmwarePackageUnverified']);
    expect(fw.limits).toBe(zhDict['sidebar.firmwareLimits']);
    expect(fw.interfaceNote).toContain('已连接 1 个接口：USB1 · 原生 CDC');
    expect(fw.interfaceNote).toContain('仅接上另一接口');
    expect(fw.interfaceNote).toContain('不会开放烧录');
    expect(fw.panelControls).toBe(0);
    await expect(page.getByTestId('start-acq')).toBeDisabled();
    await expect(page.getByTestId('stop-board')).toBeVisible();
    await expect(page.getByTestId('stop-board')).toBeEnabled();
    let controls = await auditNoWriteControls(page);
    expect(controls.offenders).toEqual([]);
    expect(controls.firmwareLinks).toEqual([]);
    let state = await readV11(page);
    await assertNoWriteTraffic(state.serialTraffic);
    expect(state.serialTraffic.some((e) => e.kind === 'GET_INFO'), c.mode + ' GET_INFO on the wire').toBe(true);
    expect(state.serialTraffic.some((e) => ['START', 'START_PROFILE', 'PING', 'GET_PROFILE_STATUS', 'STOP'].includes(e.kind)), c.mode + ' no start/ping/diag/stop on connect').toBe(false);
    await screenshot(page, 'r8fw-34-' + c.mode + '-zh-firmware');

    // zh BoardCenter row
    await gotoBoards(page);
    const waitedZh = await waitRow(page, b.label, (r) => r.handshakeValid === 'true' && r.identityOk === 'false');
    let bc = waitedZh.bc;
    expect(bc.note).toBe(zhDict['boards.l1.firmwareNote']);
    let row = waitedZh.row;
    expect(row, c.mode + ' zh row exists').toBeTruthy();
    expect(row.handshakeValid, c.mode + ' row handshake valid').toBe('true');
    expect(row.identityOk, c.mode + ' row identity-ok false').toBe('false');
    expect(row.portConflict, c.mode + ' row no port conflict').toBe('false');
    expect(row.text).toContain(zhDict[c.statusKey]);
    expect(row.text).not.toContain('证据一致');
    expect(row.text).not.toContain('板卡身份一致');
    expect(row.text).not.toContain(OLD_ZH);
    await screenshot(page, 'r8fw-34-' + c.mode + '-zh-boardcenter');

    // en firmware panel + BoardCenter row
    await switchLocale(page, 'en');
    const waitedEn = await waitRow(page, b.label, (r) => r.handshakeValid === 'true' && r.identityOk === 'false' && r.text.includes(enDict[c.statusKey]!));
    bc = waitedEn.bc;
    row = waitedEn.row;
    expect(row, c.mode + ' en row exists').toBeTruthy();
    expect(row.handshakeValid).toBe('true');
    expect(row.identityOk).toBe('false');
    expect(row.portConflict).toBe('false');
    expect(row.text).toContain(enDict[c.statusKey]);
    expect(row.text).not.toContain('Evidence consistent');
    expect(row.text).not.toContain('Board identity is consistent');
    expect(row.text).not.toContain(OLD_EN);
    await screenshot(page, 'r8fw-34-' + c.mode + '-en-boardcenter');

    await gotoHeatmap(page);
    await selectV11Board(page, b.id).catch(() => {});
    fw = await readFirmware(page);
    expect(fw.panelVisible, c.mode + ' en panel visible').toBe(true);
    expect(fw.recommendation.dataMatch).toBe('false');
    expect(fw.recommendation.dataIdentityConsistent).toBe('false');
    expect(fw.recommendation.dataPortConflict).toBe('false');
    expect(fw.recommendation.text, c.mode + ' en mismatch copy').toBe(enDict['sidebar.firmwareMismatch']);
    expect(fw.recommendation.text).not.toContain('Board identity is consistent');
    expect(fw.recommendation.text).not.toContain(OLD_EN);
    expect(fw.panelText).not.toContain('Board identity is consistent');
    expect(fw.panelText).not.toContain(OLD_EN);
    expect(fw.status.dataGate).toBe(c.gate);
    expect(fw.status.dataIdentityOk).toBe('false');
    expect(fw.status.text).toBe(enDict[c.statusKey]);
    expect(fw.packageUnverified).toBe(enDict['sidebar.firmwarePackageUnverified']);
    expect(fw.limits).toBe(enDict['sidebar.firmwareLimits']);
    expect(fw.interfaceNote).toContain('1 interface connected: USB1 · native CDC');
    expect(fw.interfaceNote).toContain('Attaching the other interface');
    expect(fw.interfaceNote).toContain('never enables flashing');
    expect(fw.panelControls).toBe(0);
    controls = await auditNoWriteControls(page);
    expect(controls.offenders).toEqual([]);
    state = await readV11(page);
    await assertNoWriteTraffic(state.serialTraffic);
    await screenshot(page, 'r8fw-34-' + c.mode + '-en-firmware');

    evidence.push({ mode: c.mode, gate: c.gate, fw, row, serialKinds: state.serialTraffic.map((e) => e.kind) });
    await ctx.close();
  }
  expect(errors, 'no page/console errors').toEqual([]);
  writeEvidence('r8fw-34-negative-identities.json', { assertionScope: 'v11unverified/v11conflict/v11flash128/v11flash2048/v11badlayout/v11badrev: rejected, valid handshake, no affirmative conclusion, bilingual mismatch+notes, BoardCenter attrs, no write controls/wire commands', cases: evidence, errors });
});

test('r8fw-34 dual port: same-UID merge + idle control switch; same-UID different boot is rejected as conflict without interrupting the session', async ({ browser }) => {
  test.setTimeout(300_000);
  const errors: string[] = [];
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await ctx.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await connectFirstSerial(page, 'v11h743');
  let state = await readV11(page);
  const boardId = state.boards[0]!.id;
  const label = state.boards[0]!.label;
  expect(state.boards[0]!.info!.boot).toBe(123);
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toBeVisible({ timeout: 8_000 });
  await dismissPrompts(page, 'cancel', 900);
  await startV11(page, 15);
  state = await waitV11(page, (s) => { const b = s.boards[0]!; return Boolean(b.session && b.session.profileId === 4 && b.framesReceived >= 15); }, 15_000);
  const sid = state.boards[0]!.session!.sid;
  await waitV11(page, (s) => s.serialTraffic.some((e) => e.kind === 'PING' && e.sid === sid), 8_000);

  // Single serial interface: affirmative identity only; honest single-interface note.
  let dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.fw).toMatchObject({ handshakeValid: true, identityConsistent: true, interfaceConflict: false, gateCode: 'ok', recommendation: 'identity_consistent', packageStatus: 'not_verified' });
  let fw = await readFirmware(page);
  expect(fw.panelVisible).toBe(true);
  expect(fw.recommendation.text).toBe(zhDict['sidebar.firmwareMatch']);
  expect(fw.interfaceNote).toContain('已连接 1 个接口：USB1 · 原生 CDC');
  expect(fw.interfaceNote).toContain('仅接上另一接口');
  expect(fw.interfaceNote).toContain('不会开放烧录');
  await screenshot(page, 'r8fw-34-zh-serial-single-firmware');

  // ---------- same UID, different boot (v11h743usb2boot: boot 124, role 2) must be rejected as a port conflict ----------
  const trafficBeforeBootConflict = state.serialTraffic.length;
  const attemptsBeforeBoot = state.serialAttempts.length;
  const framesBefore = state.boards[0]!.framesReceived;
  await setSerialModeV11(page, 'v11h743usb2boot');
  await serialConnect(page);
  await expect(page.getByTestId('serial-error')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('serial-error')).toContainText('身份矛盾');
  state = await waitV11(page, (s) => s.boards.length === 1 && s.boards[0]!.state === 'acquiring' && s.boards[0]!.framesReceived >= framesBefore + 3, 10_000);
  const bootConflictTraffic = state.serialTraffic.slice(trafficBeforeBootConflict);
  for (const forbidden of ['STOP', 'START', 'START_PROFILE']) expect(bootConflictTraffic.filter((e) => e.kind === forbidden).length, 'boot-conflict attempt sends no ' + forbidden).toBe(0);
  expect(state.serialTraffic.filter((e) => e.kind === 'PING').every((e) => e.attempt === 1 && e.sid === sid), 'PING continues only on the original USB1 attempt/sid').toBe(true);
  expect(state.serialTraffic.filter((e) => e.kind === 'PING').length).toBeGreaterThan(0);
  dispatch = await readDispatch(page);
  expect(dispatch.boards.length, 'conflicting second port is not merged or added as a second board').toBe(1);
  expect(dispatch.boards[0]!.sid, 'original session sid unchanged').toBe(sid);
  expect(dispatch.boards[0]!.framesReceived, 'frames keep arriving during the rejected attempt').toBeGreaterThanOrEqual(framesBefore + 3);
  expect(dispatch.boards[0]!.interfaces.map((i: any) => i.role), 'only USB1 merged so far').toEqual([1]);
  expect(dispatch.boards[0]!.interfaceConflict, 'existing board records the port conflict').toMatchObject({ role: 2 });
  expect(dispatch.boards[0]!.interfaceConflict.detail).toContain('boot=123/124');
  expect(dispatch.boards[0]!.fw).toMatchObject({ handshakeValid: true, interfaceConflict: true, interfaceConflictRole: 2, identityConsistent: false, gateCode: 'conflict', recommendation: 'verify_on_desktop', packageStatus: 'not_verified' });
  expect(dispatch.boards[0]!.fw.boot, 'conflict snapshot still reports the existing board boot').toBe(123);
  await assertNoWriteTraffic(state.serialTraffic);
  // The rejected boot candidate attempt only did GET_INFO.
  const bootAttempt = state.serialAttempts[state.serialAttempts.length - 1]!;
  expect(state.serialAttempts.length).toBeGreaterThan(attemptsBeforeBoot);
  const bootAttemptKinds = state.serialTraffic.filter((e) => e.attempt === bootAttempt.attempt).map((e) => e.kind);
  expect(bootAttemptKinds).toContain('GET_INFO');
  for (const forbidden of ['START', 'START_PROFILE', 'STOP', 'PING', 'GET_PROFILE_STATUS']) expect(bootAttemptKinds).not.toContain(forbidden);
  const bootFake = state.serialFake.filter((f: any) => f.mode === 'v11h743usb2boot');
  expect(bootFake.length).toBeGreaterThanOrEqual(1);
  expect(bootFake[bootFake.length - 1]!.opened).toBe(false);
  expect(bootFake[bootFake.length - 1]!.startCount).toBe(0);

  // Existing board (not the rejected candidate) must stop showing the affirmative conclusion, in zh.
  await page.getByTestId('serial-cancel').click();
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 8_000 });
  await selectV11Board(page, boardId);
  fw = await readFirmware(page);
  expect(fw.panelVisible, 'firmware panel remains visible with the conflicting port').toBe(true);
  expect(fw.recommendation.dataMatch).toBe('false');
  expect(fw.recommendation.dataIdentityConsistent).toBe('false');
  expect(fw.recommendation.dataPortConflict).toBe('true');
  expect(fw.recommendation.text).toBe(zhDict['sidebar.firmwarePortConflict']);
  expect(fw.recommendation.text).toContain('双口身份冲突');
  expect(fw.recommendation.text).not.toContain('板卡身份一致');
  expect(fw.panelText).not.toContain('板卡身份一致');
  expect(fw.panelText).not.toContain(OLD_ZH);
  expect(fw.status.dataGate).toBe('conflict');
  expect(fw.status.dataIdentityOk).toBe('false');
  expect(fw.status.text).toBe(zhDict['boards.identity.conflict']);
  expect(fw.target).toBe('2');
  expect(fw.observed).toBe('2');
  expect(fw.packageUnverified).toBe(zhDict['sidebar.firmwarePackageUnverified']);
  expect(fw.limits).toBe(zhDict['sidebar.firmwareLimits']);
  await screenshot(page, 'r8fw-34-zh-port-conflict-firmware');

  // Still acquiring with the same sid/frames after the rejected port.
  dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.state).toBe('acquiring');
  expect(dispatch.boards[0]!.sid).toBe(sid);
  expect(dispatch.boards[0]!.framesReceived).toBeGreaterThanOrEqual(framesBefore + 3);
  await assertNoWriteTraffic(state.serialTraffic);

  // en firmware panel for the port conflict
  await switchLocale(page, 'en');
  fw = await readFirmware(page);
  expect(fw.recommendation.dataMatch).toBe('false');
  expect(fw.recommendation.dataIdentityConsistent).toBe('false');
  expect(fw.recommendation.dataPortConflict).toBe('true');
  expect(fw.recommendation.text).toBe(enDict['sidebar.firmwarePortConflict']);
  expect(fw.recommendation.text).toContain('Dual-port identity conflict');
  expect(fw.recommendation.text).not.toContain('Board identity is consistent');
  expect(fw.panelText).not.toContain('Board identity is consistent');
  expect(fw.panelText).not.toContain(OLD_EN);
  expect(fw.status.text).toBe(enDict['boards.identity.conflict']);
  await screenshot(page, 'r8fw-34-en-port-conflict-firmware');

  // BoardCenter: existing board row must be marked port-conflict and identity-ok=false, never affirmative (en + zh).
  await gotoBoards(page);
  const waitedPortEn = await waitRow(page, label, (r) => r.portConflict === 'true' && r.identityOk === 'false');
  let bc = waitedPortEn.bc;
  let row = waitedPortEn.row;
  expect(row, 'existing board row present in BoardCenter').toBeTruthy();
  expect(row.handshakeValid).toBe('true');
  expect(row.identityOk).toBe('false');
  expect(row.portConflict).toBe('true');
  expect(row.text).toBe(enDict['boards.identity.portConflict']);
  expect(row.text).not.toContain('Evidence consistent');
  expect(row.text).not.toContain(OLD_EN);
  await screenshot(page, 'r8fw-34-en-boardcenter-port-conflict');
  await switchLocale(page, 'zh');
  const waitedPortZh = await waitRow(page, label, (r) => r.portConflict === 'true' && r.identityOk === 'false' && r.text === zhDict['boards.identity.portConflict']);
  bc = waitedPortZh.bc;
  row = waitedPortZh.row;
  expect(row.handshakeValid).toBe('true');
  expect(row.identityOk).toBe('false');
  expect(row.portConflict).toBe('true');
  expect(row.text).toBe(zhDict['boards.identity.portConflict']);
  expect(row.text).not.toContain('证据一致');
  expect(row.text).not.toContain('板卡身份一致');
  await screenshot(page, 'r8fw-34-zh-boardcenter-port-conflict');

  // ---------- merge the same-boot USB2 port: clears the conflict, dual-interface note, positive identity restored ----------
  await gotoHeatmap(page);
  await selectV11Board(page, boardId);
  dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.state).toBe('acquiring');
  expect(dispatch.boards[0]!.framesReceived).toBeGreaterThanOrEqual(framesBefore + 3);
  await setSerialModeV11(page, 'v11h743usb2');
  await serialConnect(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  state = await waitV11(page, (s) => s.boards.length === 1 && s.boards[0]!.interfaces.length === 2, 15_000);
  await dismissPrompts(page, 'cancel', 800);
  dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.sid, 'merge keeps the original session').toBe(sid);
  expect(dispatch.boards[0]!.state).toBe('acquiring');
  expect(dispatch.boards[0]!.interfaces.map((i: any) => i.role)).toEqual([1, 2]);
  expect(dispatch.boards[0]!.interfaceConflict, 'successful merge clears the port conflict').toBeNull();
  expect(dispatch.boards[0]!.fw).toMatchObject({ handshakeValid: true, interfaceConflict: false, identityConsistent: true, gateCode: 'ok', recommendation: 'identity_consistent', packageStatus: 'not_verified' });
  fw = await readFirmware(page);
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.recommendation.dataIdentityConsistent).toBe('true');
  expect(fw.recommendation.dataPortConflict).toBe('false');
  expect(fw.recommendation.text).toBe(zhDict['sidebar.firmwareMatch']);
  expect(fw.recommendation.text).toContain('板卡身份一致');
  expect(fw.interfaceNote).toContain('已合并 2 个接口');
  expect(fw.interfaceNote).toContain('USB1 · ');
  expect(fw.interfaceNote).toContain('USB2 · UART 115200');
  expect(fw.interfaceNote).toContain('当前控制接口：USB1');
  await screenshot(page, 'r8fw-34-zh-dual-merged-single-owner');
  await switchLocale(page, 'en');
  fw = await readFirmware(page);
  expect(fw.recommendation.text).toBe(enDict['sidebar.firmwareMatch']);
  expect(fw.interfaceNote).toContain('2 interfaces of the same board are merged');
  expect(fw.interfaceNote).toContain('USB1 · ');
  expect(fw.interfaceNote).toContain('USB2 · UART 115200');
  expect(fw.interfaceNote).toContain('current control interface: USB1');
  await screenshot(page, 'r8fw-34-en-dual-merged-single-owner');
  await switchLocale(page, 'zh');

  // Stop, then switch the control interface while idle: STILL positive, no STOP/START/PING on switch.
  await page.getByTestId('stop-board').click();
  state = await waitV11(page, (s) => s.boards[0]!.state === 'idle' && s.serialTraffic.some((e) => e.kind === 'STOP'), 10_000);
  expect(state.boards[0]!.interfaces.find((i) => i.role === 1)!.active).toBe(true);
  const trafficBeforeSwitch = state.serialTraffic.length;
  await page.getByTestId('role-select').selectOption('2');
  await expect(page.getByTestId('serial-switch-dialog')).toBeVisible({ timeout: 6_000 });
  await page.getByTestId('serial-switch-confirm').click();
  await expect(page.getByTestId('serial-switch-dialog')).toHaveCount(0, { timeout: 12_000 });
  state = await waitV11(page, (s) => { const b = s.boards[0]!; return b.role === 2 && b.info?.role === 2 && b.state === 'idle' && b.profileEntries.length === 1 && b.profileId === 1; }, 15_000);
  expect(state.boards[0]!.interfaces.map((i) => i.role)).toEqual([1, 2]);
  expect(state.boards[0]!.interfaces.find((i) => i.role === 2)!.active).toBe(true);
  expect(state.boards[0]!.interfaces.find((i) => i.role === 1)!.active).toBe(false);
  const afterSwitch = state.serialTraffic.slice(trafficBeforeSwitch);
  for (const forbidden of ['STOP', 'START', 'START_PROFILE', 'PING']) expect(afterSwitch.filter((e) => e.kind === forbidden).length, 'idle control switch must not send ' + forbidden).toBe(0);
  dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.interfaceConflict).toBeNull();
  expect(dispatch.boards[0]!.fw).toMatchObject({ handshakeValid: true, interfaceConflict: false, identityConsistent: true, recommendation: 'identity_consistent' });
  fw = await readFirmware(page);
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.recommendation.dataPortConflict).toBe('false');
  expect(fw.interfaceNote).toContain('已合并 2 个接口');
  expect(fw.interfaceNote).toContain('当前控制接口：USB2');
  await expect(page.getByTestId('profile-select')).toHaveValue('1');
  await screenshot(page, 'r8fw-34-zh-dual-switched-usb2');

  // Switch back to USB1 while idle: positive copy, no auto START, dual note tracks the active control interface.
  const trafficBeforeBack = state.serialTraffic.length;
  await page.getByTestId('role-select').selectOption('1');
  await expect(page.getByTestId('serial-switch-dialog')).toBeVisible({ timeout: 6_000 });
  await page.getByTestId('serial-switch-confirm').click();
  await expect(page.getByTestId('serial-switch-dialog')).toHaveCount(0, { timeout: 12_000 });
  state = await waitV11(page, (s) => { const b = s.boards[0]!; return b.role === 1 && b.info?.role === 1 && b.state === 'idle' && b.profileEntries.length === 7 && b.profileId === 4; }, 15_000);
  const backTraffic = state.serialTraffic.slice(trafficBeforeBack);
  for (const forbidden of ['STOP', 'START', 'START_PROFILE', 'PING']) expect(backTraffic.filter((e) => e.kind === forbidden).length).toBe(0);
  fw = await readFirmware(page);
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.recommendation.dataPortConflict).toBe('false');
  expect(fw.interfaceNote).toContain('当前控制接口：USB1');
  dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.interfaceConflict).toBeNull();
  await assertNoWriteTraffic(state.serialTraffic);

  expect(errors, 'no page/console errors').toEqual([]);
  writeEvidence('r8fw-34-dual-port-merge-conflict.json', {
    boardId, label, sid, bootConflict: { board: dispatch.boards[0], traffic: bootConflictTraffic.map((e) => ({ attempt: e.attempt, kind: e.kind, sid: e.sid })) },
    afterMerge: { interfaces: state.boards[0]!.interfaces, fw: dispatch.boards[0]!.fw }, afterSwitch: { role: state.boards[0]!.role, interfaces: state.boards[0]!.interfaces, fw: dispatch.boards[0]!.fw }, errors
  });
  await ctx.close();
});

test('r8fw-34 unplug/reconnect: session_lost hides identity, stale 0x89 is ignored, new boot 124 restores the affirmative hint', async ({ browser }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await ctx.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await connectFirstSerial(page, 'v11h743');
  let state = await readV11(page);
  const boardId = state.boards[0]!.id;
  const label = state.boards[0]!.label;
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toBeVisible({ timeout: 8_000 });
  await dismissPrompts(page, 'cancel', 900);
  await startV11(page, 15);
  state = await waitV11(page, (s) => { const b = s.boards[0]!; return Boolean(b.session && b.session.profileId === 4 && b.framesReceived >= 15); }, 15_000);
  const sid = state.boards[0]!.session!.sid;
  await refreshDiag(page, boardId);
  state = await waitV11(page, (s) => { const ps = s.boards[0]!.profileStatus; return Boolean(ps && ps.id === 4 && ps.n === 5 && ps.actualMhz === 100000); }, 10_000);
  let dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.fw).toMatchObject({ handshakeValid: true, identityConsistent: true, interfaceConflict: false, recommendation: 'identity_consistent' });

  // Start a 0x89 refresh that will only resolve after the unplug + reconnect; it must never overwrite the new handshake.
  const refreshStartedAt = Date.now();
  const delay = 3200;
  expect(await delayNextProfileStatus(page, boardId, delay), 'delay wrapper installed on the live runtime').toBe(true);
  await page.getByTestId('diag-refresh').click();
  await page.waitForTimeout(80);
  const trafficBeforeUnplug = state.serialTraffic.length;
  const unplugged = await unplugSerial(page, 1, 'v11h743');
  expect(unplugged).toBe(1);
  await expect(page.getByTestId('lost-dialog')).toBeVisible({ timeout: 10_000 });
  state = await waitV11(page, (s) => s.boards[0]!.state === 'session_lost', 10_000);
  expect(state.boards[0]!.state).toBe('session_lost');
  expect(state.serialTraffic.filter((e) => e.kind === 'STOP').length, 'unplug never sends STOP').toBe(0);
  dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.fw).toMatchObject({ handshakeValid: false, identityConsistent: false, interfaceConflict: false, gateCode: null, recommendation: 'verify_on_desktop', packageStatus: 'not_verified' });
  expect(dispatch.boards[0]!.fw.target).toBeNull();
  await expect(page.getByTestId('firmware-panel')).toHaveCount(0, { timeout: 5_000 });
  await expect(page.locator('.v11-info-section')).toHaveCount(0, { timeout: 5_000 });
  const bodyTextLost = (await page.locator('body').innerText()).replace(/\s+/g, ' ');
  expect(bodyTextLost).not.toContain('板卡身份一致');
  expect(bodyTextLost).not.toContain(OLD_ZH);
  let fw = await readFirmware(page);
  expect(fw.panelVisible, 'no firmware identity panel while the handshake is lost').toBe(false);
  await screenshot(page, 'r8fw-34-zh-session-lost');

  // BoardCenter during session_lost: not a valid handshake, never affirmative.
  await page.getByTestId('lost-close').click();
  await expect(page.getByTestId('lost-dialog')).toHaveCount(0, { timeout: 5_000 });
  await gotoBoards(page);
  const waitedLost = await waitRow(page, label, (r) => r.handshakeValid === 'false' && r.identityOk === 'false');
  let bc = waitedLost.bc;
  let row = waitedLost.row;
  expect(row.handshakeValid, 'row handshake invalid during session_lost').toBe('false');
  expect(row.identityOk).toBe('false');
  expect(row.portConflict).toBe('false');
  expect(row.text).not.toContain('证据一致');
  expect(row.text).not.toContain('板卡身份一致');
  expect(row.text).not.toContain(OLD_ZH);
  if (row.text) expect(row.text, 'BoardCenter row explains the invalid handshake').toContain(zhDict['boards.identity.noHandshake']);
  await screenshot(page, 'r8fw-34-zh-boardcenter-session-lost');

  // Reconnect on the stored port: the simulator power-cycled, so the new handshake reports boot 124.
  await gotoHeatmap(page);
  await selectV11Board(page, boardId);
  const sidebarReconnect = page.locator('.sidebar').getByTestId('lost-reconnect');
  await expect(sidebarReconnect).toBeVisible({ timeout: 8_000 });
  await sidebarReconnect.click();
  state = await waitV11(page, (s) => s.boards[0]!.state === 'idle' && s.boards[0]!.info?.boot === 124, 20_000);
  expect(state.boards[0]!.info!.boot, 'reconnect sees the power-cycled boot 124').toBe(124);
  expect(state.boards[0]!.framesReceived).toBe(0);
  await expect(page.getByTestId('lost-dialog')).toHaveCount(0);
  await expect(page.getByTestId('firmware-panel')).toBeVisible({ timeout: 5_000 });
  await expect(page.getByTestId('firmware-recommendation')).toHaveAttribute('data-match', 'true', { timeout: 5_000 });
  const trafficAtReconnect = state.serialTraffic.length;
  await page.waitForTimeout(700);
  state = await readV11(page);
  const newAfterReconnect = state.serialTraffic.slice(trafficAtReconnect);
  const newKinds = newAfterReconnect.map((e) => e.kind);
  expect(newKinds.filter((k) => k === 'PING' || k === 'START' || k === 'START_PROFILE' || k === 'STOP').length, 'no auto START/STOP/PING after reconnect; read-only polling kinds=' + JSON.stringify(newKinds)).toBe(0);
  expect(newKinds.every((k) => ['GET_INFO', 'GET_STATUS', 'GET_TEMP', 'GET_PROFILE_STATUS'].includes(k)), 'only read-only polling after reconnect: ' + JSON.stringify(newKinds)).toBe(true);
  const afterUnplugTraffic = state.serialTraffic.slice(trafficBeforeUnplug);
  expect(afterUnplugTraffic.filter((e) => e.kind === 'START' || e.kind === 'START_PROFILE').length, 'reconnect never auto-starts').toBe(0);
  expect(afterUnplugTraffic.some((e) => e.kind === 'STOP'), 'unplug/reconnect never sends STOP').toBe(false);
  await assertNoWriteTraffic(state.serialTraffic);
  dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.interfaceConflict).toBeNull();
  expect(dispatch.boards[0]!.fw).toMatchObject({ handshakeValid: true, interfaceConflict: false, identityConsistent: true, gateCode: 'ok', recommendation: 'identity_consistent', packageStatus: 'not_verified', boot: 124 });
  fw = await readFirmware(page);
  expect(fw.panelVisible, 'affirmative panel returns after reconnect').toBe(true);
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.recommendation.dataIdentityConsistent).toBe('true');
  expect(fw.recommendation.dataPortConflict).toBe('false');
  expect(fw.recommendation.text).toBe(zhDict['sidebar.firmwareMatch']);
  expect(fw.recommendation.text).toContain('板卡身份一致');
  await screenshot(page, 'r8fw-34-zh-reconnected-boot124');

  // Let the stale 0x89 request finish (captured on the old USB1 handshake before the unplug). It must not populate the new handshake's diagnostics.
  const waitMs = Math.max(0, refreshStartedAt + delay + 900 - Date.now());
  if (waitMs > 0) await page.waitForTimeout(waitMs);
  dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.profileStatus, 'stale 0x89 from the old handshake is ignored after reconnect').toBeNull();
  expect(dispatch.boards[0]!.profileStatusProblem).toBeNull();
  await expect(page.getByTestId('diag-inconsistent')).toHaveCount(0);
  expect(await page.getByTestId('diag-profile-id').getAttribute('data-value'), 'no diagnostics until a fresh 0x89').toBe('—');
  await screenshot(page, 'r8fw-34-zh-reconnected-stale-diag-ignored');

  // A manual restart on the new boot starts cleanly and its fresh 0x89 reports profile 4 / N=5 / 100 Hz.
  await startV11(page, 8);
  state = await waitV11(page, (s) => { const b = s.boards[0]!; const ps = b.profileStatus; return Boolean(b.session && b.framesReceived >= 8 && ps && ps.id === 4 && ps.n === 5 && ps.actualMhz === 100000); }, 15_000);
  expect(state.boards[0]!.session!.sid).not.toBe(sid);
  expect(state.boards[0]!.info!.boot).toBe(124);
  await expect(page.getByTestId('diag-profile-id')).toHaveAttribute('data-value', '4');
  await expect(page.getByTestId('diag-profile-n')).toHaveAttribute('data-value', '5');
  await expect(page.getByTestId('diag-profile-mhz')).toHaveAttribute('data-value', '100000');
  await expect(page.getByTestId('diag-inconsistent')).toHaveCount(0);
  fw = await readFirmware(page);
  expect(fw.recommendation.dataMatch).toBe('true');
  await screenshot(page, 'r8fw-34-zh-reconnected-fresh-diag');
  await stopV11(page);

  await gotoBoards(page);
  const waitedFinal = await waitRow(page, label, (r) => r.identityOk === 'true');
  bc = waitedFinal.bc;
  row = waitedFinal.row;
  expect(row.handshakeValid).toBe('true');
  expect(row.identityOk).toBe('true');
  expect(row.portConflict).toBe('false');
  expect(row.text).toContain('证据一致');

  expect(errors, 'no page/console errors').toEqual([]);
  writeEvidence('r8fw-34-unplug-reconnect-stale.json', {
    boardId, label, oldSid: sid, newBoot: state.boards[0]!.info!.boot, delayMs: delay,
    profileStatusAfterStale: dispatch.boards[0]!.profileStatus, fwAfterReconnect: dispatch.boards[0]!.fw,
    trafficAfterReconnect: newKinds, trafficKinds: state.serialTraffic.map((e) => e.kind), errors
  });
  await ctx.close();
});

test('r8fw-34 stale 0x89 captured on USB1 is ignored after an idle control switch; a fresh USB2 session reports profile 1 / N=32', async ({ browser }) => {
  test.setTimeout(200_000);
  const errors: string[] = [];
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await ctx.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await connectFirstSerial(page, 'v11h743');
  let state = await readV11(page);
  const boardId = state.boards[0]!.id;
  await setSerialModeV11(page, 'v11h743usb2');
  await serialConnect(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  state = await waitV11(page, (s) => s.boards.length === 1 && s.boards[0]!.interfaces.length === 2 && s.boards[0]!.state === 'idle', 15_000);
  await dismissPrompts(page, 'cancel', 800);
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toBeVisible({ timeout: 8_000 });
  await dismissPrompts(page, 'cancel', 900);
  await startV11(page, 10);
  state = await waitV11(page, (s) => { const b = s.boards[0]!; return Boolean(b.session && b.session.profileId === 4 && b.profileStatus && b.profileStatus.id === 4 && b.profileStatus.n === 5 && b.framesReceived >= 10); }, 15_000);
  const sidUsb = state.boards[0]!.session!.sid;

  // Capture a real USB1 0x89 response (profile 4 / N=5) and hold its promise while we stop and switch roles.
  const delay = 2200;
  expect(await delayNextProfileStatus(page, boardId, delay), 'delay wrapper installed on the live runtime').toBe(true);
  const capturedAt = Date.now();
  await page.getByTestId('diag-refresh').click();
  await page.waitForTimeout(150);
  await page.getByTestId('stop-board').click();
  state = await waitV11(page, (s) => s.boards[0]!.state === 'idle' && Boolean(s.boards[0]!.profileStatus && s.boards[0]!.profileStatus!.id === 0) && s.serialTraffic.some((e) => e.kind === 'STOP'), 10_000);
  expect(state.serialTraffic.filter((e) => e.kind === 'STOP').length).toBe(1);
  expect(state.boards[0]!.profileStatus!.id, 'STOP auto-refresh stores the idle snapshot (id 0)').toBe(0);

  const trafficBeforeSwitch = state.serialTraffic.length;
  await page.getByTestId('role-select').selectOption('2');
  await expect(page.getByTestId('serial-switch-dialog')).toBeVisible({ timeout: 6_000 });
  await page.getByTestId('serial-switch-confirm').click();
  await expect(page.getByTestId('serial-switch-dialog')).toHaveCount(0, { timeout: 12_000 });
  state = await waitV11(page, (s) => { const b = s.boards[0]!; return b.role === 2 && b.info?.role === 2 && b.state === 'idle' && b.profileEntries.length === 1 && b.profileId === 1; }, 15_000);
  const afterSwitch = state.serialTraffic.slice(trafficBeforeSwitch);
  for (const forbidden of ['STOP', 'START', 'START_PROFILE', 'PING']) expect(afterSwitch.filter((e) => e.kind === forbidden).length, 'idle switch sends no ' + forbidden).toBe(0);

  const waitMs = Math.max(0, capturedAt + delay + 1000 - Date.now());
  if (waitMs > 0) await page.waitForTimeout(waitMs);
  let dispatch = await readDispatch(page);
  expect(dispatch.boards[0]!.role).toBe(2);
  expect(dispatch.boards[0]!.interfaceConflict).toBeNull();
  expect(dispatch.boards[0]!.fw).toMatchObject({ handshakeValid: true, interfaceConflict: false, identityConsistent: true, gateCode: 'ok', recommendation: 'identity_consistent', boot: 123 });
  const stalePs = dispatch.boards[0]!.profileStatus;
  expect(stalePs?.id ?? 0, 'old USB1 0x89 (profile 4 / N=5) must not overwrite the new role state').not.toBe(4);
  if (stalePs) {
    expect(stalePs.id, 'stale profile 4 snapshot ignored after the control switch').toBe(0);
    expect(stalePs.n).toBe(0);
  }
  expect(dispatch.boards[0]!.profileStatusProblem).toBeNull();
  await expect(page.getByTestId('diag-inconsistent')).toHaveCount(0);
  expect(await page.getByTestId('diag-profile-id').getAttribute('data-value'), 'stale profile 4 must not appear in the diagnostics UI').not.toBe('4');
  let fw = await readFirmware(page);
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.recommendation.dataPortConflict).toBe('false');
  expect(fw.interfaceNote).toContain('当前控制接口：USB2');

  // Starting on USB2/UART yields the UART profile 1 / N=32 / 10 Hz diagnostics (never the old USB1 profile).
  await startV11(page, 6);
  state = await waitV11(page, (s) => { const b = s.boards[0]!; const ps = b.profileStatus; return b.role === 2 && Boolean(b.session) && b.session!.profileId === 1 && Boolean(ps && ps.id === 1 && ps.n === 32 && ps.actualMhz === 10000); }, 15_000);
  const sidUart = state.boards[0]!.session!.sid;
  expect(sidUart).not.toBe(sidUsb);
  await expect(page.getByTestId('diag-profile-id')).toHaveAttribute('data-value', '1');
  await expect(page.getByTestId('diag-profile-n')).toHaveAttribute('data-value', '32');
  await expect(page.getByTestId('diag-profile-mhz')).toHaveAttribute('data-value', '10000');
  await expect(page.getByTestId('diag-inconsistent')).toHaveCount(0);
  fw = await readFirmware(page);
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.recommendation.dataPortConflict).toBe('false');
  expect(fw.recommendation.text).toBe(zhDict['sidebar.firmwareMatch']);
  expect(fw.interfaceNote).toContain('当前控制接口：USB2');
  await screenshot(page, 'r8fw-34-zh-stale-089-switch-fresh-uart-diag');

  expect(errors, 'no page/console errors').toEqual([]);
  const final = await readDispatch(page);
  writeEvidence('r8fw-34-stale-089-switch.json', {
    boardId, sidUsb, sidUart, delayMs: delay, profileAfterStale: dispatch.boards[0]!.profileStatus,
    freshProfile: state.boards[0]!.profileStatus, fwAfterSwitch: final.boards[0]!.fw,
    trafficKinds: state.serialTraffic.map((e) => e.kind), errors
  });
  await ctx.close();
});

test('r8fw-34 board-scoped toasts: A start/bind hints never remain on B; a global sim warning stays visible across boards', async ({ browser }) => {
  test.setTimeout(200_000);
  const errors: string[] = [];
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await ctx.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await connectFirstSerial(page, 'v11h743');
  let state = await readV11(page);
  const aId = state.boards[0]!.id;
  const aLabel = state.boards[0]!.label;
  // Add a second, independent simulator board B (H750); then go back to A.
  const b = await addV11Board(page, 'h750');
  const bId = b.id;
  const bLabel = b.label;
  expect(bId).not.toBe(aId);
  await selectV11Board(page, aId);
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toBeVisible({ timeout: 8_000 });
  await dismissPrompts(page, 'cancel', 900);
  await startV11(page, 10);
  await expect(page.getByTestId('toast-item').filter({ hasText: '采集中' }).first()).toBeVisible({ timeout: 6_000 });
  let dispatch = await readDispatch(page);
  expect(dispatch.selectedId).toBe(aId);
  expect(dispatch.toastHostText, 'A shows its own acquisition hint').toContain(aLabel);
  expect(dispatch.toastHostText).toContain('采集中');
  const toastOnA = dispatch.toasts.slice();
  expect(toastOnA.some((t) => t.includes(aLabel) && t.includes('采集中')), 'A toast is board-scoped to A').toBe(true);
  await screenshot(page, 'r8fw-34-zh-toast-scope-A');

  // Switch to B: A's "acquiring" and "sample applied" hints must not appear on B (toast-host and readDebug.toasts).
  await selectV11Board(page, bId);
  await page.waitForTimeout(250);
  dispatch = await readDispatch(page);
  const dbgB = await readDebug(page);
  expect(dispatch.selectedId).toBe(bId);
  for (const text of [dispatch.toastHostText, ...dispatch.toasts, ...dbgB.toasts]) {
    expect(text, 'B must not show A label').not.toContain(aLabel);
    expect(text, 'B must not show A acquiring hint').not.toContain('采集中');
    expect(text, 'B must not show the sample-applied toast for A').not.toContain('到 ' + aLabel);
  }
  let fw = await readFirmware(page);
  expect(fw.panelVisible, 'B firmware panel visible').toBe(true);
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.target).toBe('1');
  await screenshot(page, 'r8fw-34-zh-toast-scope-B-no-A-hint');

  // Back to A: its still-live board-scoped hint is visible again (filtering, not deletion).
  await selectV11Board(page, aId);
  await page.waitForTimeout(200);
  dispatch = await readDispatch(page);
  expect(dispatch.selectedId).toBe(aId);
  expect(dispatch.toastHostText, 'A hint returns when A is selected again').toContain(aLabel);
  expect(dispatch.toastHostText).toContain('采集中');
  expect(dispatch.toasts.some((t) => t.includes(aLabel) && t.includes('采集中'))).toBe(true);

  // Start B (sim), then inject a global drop warning on B: it must remain visible after switching to A, while B's own hints do not.
  await selectV11Board(page, bId);
  await startV11(page, 8);
  await injectDrop(page);
  await expect(page.getByTestId('toast-item').filter({ hasText: '丢弃下一帧' }).first()).toBeVisible({ timeout: 6_000 });
  dispatch = await readDispatch(page);
  expect(dispatch.selectedId).toBe(bId);
  expect(dispatch.toastHostText).toContain('丢弃下一帧');
  expect(dispatch.toastHostText).toContain(bLabel);
  await screenshot(page, 'r8fw-34-zh-toast-scope-B-global-warning');

  await selectV11Board(page, aId);
  await page.waitForTimeout(250);
  dispatch = await readDispatch(page);
  const dbgA = await readDebug(page);
  expect(dispatch.selectedId).toBe(aId);
  expect(dispatch.toastHostText, 'global warning remains visible on A').toContain('丢弃下一帧');
  for (const text of [dispatch.toastHostText, ...dispatch.toasts, ...dbgA.toasts]) {
    expect(text, 'A must not show B acquiring hint').not.toContain('采集中');
    expect(text, 'A must not show B sample-applied toast').not.toContain('到 ' + bLabel);
  }
  await screenshot(page, 'r8fw-34-zh-toast-scope-A-global-warning');

  expect(errors, 'no page/console errors').toEqual([]);
  writeEvidence('r8fw-34-toast-scope.json', { a: { id: aId, label: aLabel }, b: { id: bId, label: bLabel }, toastOnA, toastOnB: dispatch.toasts, errors });
  await ctx.close();
});

test('r8fw-34 delayed serial reconnect finishing while B is selected shows no A hint/popup on B and restores A identity on its own board', async ({ browser }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await ctx.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await connectFirstSerial(page, 'v11h743');
  let state = await readV11(page);
  const aId = state.boards[0]!.id;
  const aLabel = state.boards[0]!.label;
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toBeVisible({ timeout: 8_000 });
  await dismissPrompts(page, 'cancel', 900);
  await startV11(page, 12);
  state = await waitV11(page, (s) => s.boards[0]!.framesReceived >= 12, 12_000);
  const oldSid = state.boards[0]!.session!.sid;

  // Unplug A; close the lost dialog; delay A's reconnect disconnect so it resolves after we add/select B.
  expect(await unplugSerial(page, 1, 'v11h743')).toBe(1);
  await expect(page.getByTestId('lost-dialog')).toBeVisible({ timeout: 10_000 });
  state = await waitV11(page, (s) => s.boards[0]!.state === 'session_lost', 10_000);
  await page.getByTestId('lost-close').click();
  await expect(page.getByTestId('lost-dialog')).toHaveCount(0, { timeout: 5_000 });
  expect(await delayNextDisconnect(page, aId, 3000), 'delay wrapper installed on A runtime disconnect').toBe(true);
  const sidebarReconnect = page.locator('.sidebar').getByTestId('lost-reconnect');
  await expect(sidebarReconnect).toBeVisible({ timeout: 8_000 });
  await sidebarReconnect.click();

  // While A's reconnect is still pending, add and select independent simulator board B (H750).
  const b = await addV11Board(page, 'h750');
  await gotoHeatmap(page);
  await selectV11Board(page, b.id);
  await waitV11(page, (s) => { const a = s.boards.find((x) => x.id === aId); return Boolean(a && a.state === 'idle' && a.info?.boot === 124); }, 20_000);
  await page.waitForTimeout(300);
  let dispatch = await readDispatch(page);
  expect(dispatch.selectedId).toBe(b.id);
  const aBoard = dispatch.boards.find((x: any) => x.id === aId);
  const bBoard = dispatch.boards.find((x: any) => x.id === b.id);
  expect(aBoard, 'A reconnected in the background').toBeTruthy();
  expect(aBoard.state).toBe('idle');
  expect(aBoard.boot).toBe(124);
  expect(aBoard.interfaceConflict).toBeNull();
  expect(aBoard.fw).toMatchObject({ handshakeValid: true, identityConsistent: true, interfaceConflict: false, recommendation: 'identity_consistent', boot: 124 });
  expect(bBoard.fw).toMatchObject({ handshakeValid: true, identityConsistent: true, interfaceConflict: false, recommendation: 'identity_consistent' });
  // A's reconnect success hint, onboarding/reconnect prompts and navigation must not leak onto B (toast-host + readDebug.toasts + dialogs).
  for (const text of [dispatch.toastHostText, ...dispatch.toasts]) {
    expect(text, 'B must not show A label').not.toContain(aLabel);
    expect(text, 'B must not show A reconnect hint').not.toContain('重连');
  }
  const afterReconnect = await readV11(page);
  expect(afterReconnect.lostDialogOpen, 'no stale lost dialog on B').toBe(false);
  expect(afterReconnect.dialogState?.reconnect ?? false, 'no reconnect prompt for A on B').toBe(false);
  expect(afterReconnect.dialogState?.onboarding ?? false, 'no onboarding prompt for A on B').toBe(false);
  expect(afterReconnect.dialogState?.serial ?? false, 'no serial dialog for A on B').toBe(false);
  expect(afterReconnect.toasts.some((t) => t.includes(aLabel) || t.includes('重连')), 'readDebug.toasts has no A reconnect hint on B').toBe(false);
  let fw = await readFirmware(page);
  expect(fw.panelVisible).toBe(true);
  expect(fw.target).toBe('1');
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.interfaceNote).toContain('模拟接口：USB1');
  expect(fw.interfaceNote).toContain('（虚拟）');
  expect(fw.interfaceNote).toContain('即使同时连接两根线也不会开放烧录');
  await screenshot(page, 'r8fw-34-zh-delayed-reconnect-B-selected');

  // Selecting A afterwards shows its restored affirmative identity and its own reconnect hint.
  await selectV11Board(page, aId);
  await dismissPrompts(page, 'cancel', 800);
  await page.waitForTimeout(200);
  await expect(page.getByTestId('firmware-panel')).toBeVisible({ timeout: 5_000 });
  fw = await readFirmware(page);
  expect(fw.panelVisible).toBe(true);
  expect(fw.target).toBe('2');
  expect(fw.recommendation.dataMatch).toBe('true');
  expect(fw.recommendation.dataPortConflict).toBe('false');
  dispatch = await readDispatch(page);
  expect(dispatch.selectedId).toBe(aId);
  expect(dispatch.boards.find((x: any) => x.id === aId).fw).toMatchObject({ handshakeValid: true, identityConsistent: true, boot: 124 });
  expect(dispatch.toastHostText, 'A sees its own reconnect hint').toContain(aLabel);
  await screenshot(page, 'r8fw-34-zh-delayed-reconnect-A-restored');
  await assertNoWriteTraffic(state.serialTraffic);

  expect(errors, 'no page/console errors').toEqual([]);
  writeEvidence('r8fw-34-delayed-reconnect-scope.json', { a: { id: aId, label: aLabel, oldSid }, b: { id: b.id, label: b.label }, aAfter: aBoard, bAfter: bBoard, toastOnB: dispatch.toasts, dialogs: afterReconnect.dialogState, errors });
  await ctx.close();
});

test('r8fw-34 520x360 + theme + language: firmware panel copy is visible, bilingual and does not overflow; BoardCenter note stays read-only', async ({ browser }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  const ctx = await browser.newContext({ viewport: { width: 520, height: 360 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await ctx.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openV11(page);
  await gotoBoards(page);
  await page.getByTestId('board-start-l1-h743').click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 20_000 });
  await expect(page.getByTestId('onboarding-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('onboarding-raw').click();
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  await waitV11(page, (s) => s.boards.length === 1 && Boolean(s.boards[0]!.info) && ['idle', 'rejected'].includes(s.boards[0]!.state), 20_000);
  await page.locator('.canvas-box').focus();

  // Open the narrow sidebar drawer with Ctrl+B (the desktop toggle button is hidden at 520px) and scroll to the firmware panel.
  await ensureSidebarOpen(page);
  const panel = page.getByTestId('firmware-panel');
  await expect(panel).toBeVisible({ timeout: 8_000 });
  await panel.scrollIntoViewIfNeeded();
  await page.waitForTimeout(250);
  let fw = await readFirmware(page);
  expect(fw.panelVisible, 'zh firmware panel visible in the 520x360 sidebar drawer').toBe(true);
  expect(fw.recommendation.text).toBe(zhDict['sidebar.firmwareMatch']);
  for (const token of POS_ZH) expect(fw.recommendation.text).toContain(token);
  expect(fw.packageUnverified).toBe(zhDict['sidebar.firmwarePackageUnverified']);
  expect(fw.limits).toBe(zhDict['sidebar.firmwareLimits']);
  expect(fw.interfaceNote).toContain('模拟接口：USB1');
  expect(fw.interfaceNote).toContain('即使同时连接两根线也不会开放烧录');
  expect(fw.panelControls).toBe(0);
  expect(fw.panelOverflow, 'firmware panel must not overflow horizontally at 520px').toBeLessThanOrEqual(1);
  expect(fw.sidebarOverflow, 'sidebar drawer must not overflow horizontally at 520px').toBeLessThanOrEqual(1);
  expect(fw.docOverflow, 'page must not overflow horizontally at 520px').toBeLessThanOrEqual(1);
  expect(fw.panelRect!.x, 'panel inside viewport left').toBeGreaterThanOrEqual(0);
  expect(fw.panelRect!.right, 'panel inside viewport right').toBeLessThanOrEqual(521);
  let controls = await auditNoWriteControls(page);
  expect(controls.offenders).toEqual([]);
  await screenshot(page, 'r8fw-34-520x360-zh-firmware');

  // Switch language to English while the firmware state is live; the drawer copy updates and still fits.
  await switchLocale(page, 'en');
  await ensureSidebarOpen(page);
  await panel.scrollIntoViewIfNeeded();
  await page.waitForTimeout(250);
  fw = await readFirmware(page);
  expect(fw.panelVisible).toBe(true);
  expect(fw.recommendation.text).toBe(enDict['sidebar.firmwareMatch']);
  for (const token of POS_EN) expect(fw.recommendation.text).toContain(token);
  expect(fw.recommendation.text).not.toContain(OLD_EN);
  expect(fw.packageUnverified).toBe(enDict['sidebar.firmwarePackageUnverified']);
  expect(fw.limits).toBe(enDict['sidebar.firmwareLimits']);
  expect(fw.interfaceNote).toContain('Simulated interfaces: USB1');
  expect(fw.interfaceNote).toContain('even connecting both cables would not enable flashing');
  expect(fw.panelOverflow).toBeLessThanOrEqual(1);
  expect(fw.sidebarOverflow).toBeLessThanOrEqual(1);
  expect(fw.docOverflow).toBeLessThanOrEqual(1);
  await screenshot(page, 'r8fw-34-520x360-en-firmware');

  // Theme switch to graphite (dark): copy remains visible and readable, still no overflow.
  await page.locator('.canvas-box').focus().catch(() => {});
  await page.keyboard.press('Control+Comma');
  await expect(page.getByTestId('settings-dialog')).toBeVisible({ timeout: 5_000 });
  await page.getByTestId('settings-open-theme').scrollIntoViewIfNeeded();
  await page.getByTestId('settings-open-theme').click();
  await expect(page.getByTestId('theme-picker-dialog')).toBeVisible({ timeout: 8_000 });
  await page.locator('#theme-graphite').scrollIntoViewIfNeeded();
  await page.locator('#theme-graphite').click();
  await page.getByTestId('theme-apply').click();
  await expect(page.getByTestId('theme-picker-dialog')).toHaveCount(0, { timeout: 10_000 });
  if (await page.getByTestId('settings-dialog').isVisible().catch(() => false)) {
    await page.getByTestId('settings-close').click();
    await expect(page.getByTestId('settings-dialog')).toHaveCount(0);
  }
  await expect(page.getByTestId('workbench-theme-scope')).toHaveAttribute('data-theme', 'graphite');
  await ensureSidebarOpen(page);
  await panel.scrollIntoViewIfNeeded();
  await page.waitForTimeout(250);
  fw = await readFirmware(page);
  expect(fw.panelVisible, 'firmware panel visible in graphite theme').toBe(true);
  expect(fw.recommendation.text).toBe(enDict['sidebar.firmwareMatch']);
  expect(fw.recommendation.text).toContain('Board identity is consistent');
  expect(fw.packageUnverified).toContain('not verified');
  expect(fw.limits).toContain('Hardware writes are not enabled');
  expect(fw.panelOverflow).toBeLessThanOrEqual(1);
  expect(fw.sidebarOverflow).toBeLessThanOrEqual(1);
  // Text remains rendered (non-transparent) in the dark theme.
  const themeVisibility = await page.evaluate(() => {
    const el = document.querySelector('[data-testid="firmware-limits"]') as HTMLElement | null;
    if (!el) return null;
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    return { color: cs.color, display: cs.display, w: r.width, h: r.height, visible: cs.visibility };
  });
  expect(themeVisibility).toBeTruthy();
  expect(themeVisibility!.display).not.toBe('none');
  expect(themeVisibility!.visible).toBe('visible');
  expect(themeVisibility!.w).toBeGreaterThan(100);
  expect(themeVisibility!.h).toBeGreaterThan(10);
  await screenshot(page, 'r8fw-34-520x360-en-firmware-graphite');

  // BoardCenter at 520x360: the L1 read-only note is visible, bilingual and non-interactive.
  await gotoBoards(page);
  const note = page.getByTestId('firmware-readonly-note');
  await expect(note).toBeVisible({ timeout: 8_000 });
  await note.scrollIntoViewIfNeeded();
  await page.waitForTimeout(200);
  let bc = await readBoardCenter(page);
  expect(bc.noteVisible).toBe(true);
  expect(bc.note).toBe(enDict['boards.l1.firmwareNote']);
  for (const token of ['read-only', 'not verified', 'never enables flashing', 'H750 does not promise', 'H743 dual-bank is not OTA']) expect(bc.note).toContain(token);
  expect(bc.noteControls).toBe(0);
  expect(bc.docOverflow, 'BoardCenter must not overflow horizontally at 520px').toBeLessThanOrEqual(1);
  controls = await auditNoWriteControls(page);
  expect(controls.offenders).toEqual([]);
  expect(controls.firmwareLinks).toEqual([]);
  await screenshot(page, 'r8fw-34-520x360-en-graphite-boardcenter-notes');

  // zh BoardCenter note for the same narrow/theme state (language switch keeps the note read-only and readable).
  await switchLocale(page, 'zh');
  await note.scrollIntoViewIfNeeded();
  await page.waitForTimeout(200);
  bc = await readBoardCenter(page);
  expect(bc.note).toBe(zhDict['boards.l1.firmwareNote']);
  expect(bc.note).toContain('不会因此开放烧录');
  expect(bc.note).toContain('H750 不承诺');
  expect(bc.note).toContain('H743 双 Bank 不等于 OTA');
  expect(bc.docOverflow).toBeLessThanOrEqual(1);
  await screenshot(page, 'r8fw-34-520x360-zh-graphite-boardcenter-notes');

  expect(errors, 'no page/console errors').toEqual([]);
  writeEvidence('r8fw-34-narrow-theme-language.json', {
    viewport: '520x360', finalTheme: 'graphite', firmware: fw, themeVisibility,
    boardCenterNote: { zh: bc.note, en: enDict['boards.l1.firmwareNote'] }, controls, errors
  });
  await ctx.close();
});
