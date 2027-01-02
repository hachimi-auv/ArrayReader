// Round 8 W acceptance: dual-firmware identities (H743/H750/legacy 1.0.2/unverified/conflict),
// precision/profile strategies, experimental F/U gating, single-read old path, running rate change with
// STOP -> ACK -> new START_PROFILE and recording segmentation, 0x89 diagnostics, board preferences,
// safe STOP on identity-rejected boards and dual-port / role switching.
// 第 8 轮 W 验收：双固件身份、档位策略、实验档门禁、单次旧路径、运行中换档与录制分段、0x89 诊断、按板偏好、
// 身份拒绝下的安全 STOP 与双口/角色切换。
import { test, expect, type Page } from '@playwright/test';
import {
  addV11Board, dismissPrompts, gotoBoards, gotoHeatmap, openV11, readV11, refreshDiag, setExperimentalProfiles,
  startV11, stopV11, waitV11, writeV11Evidence, type V11State, type V11Variant
} from './v11-helpers';

function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  return errors;
}

async function selectOptions(page: Page, testid: string): Promise<Array<{ value: string; disabled: boolean; label: string }>> {
  return page.getByTestId(testid).locator('option').evaluateAll((els) => els.map((e) => ({
    value: (e as HTMLOptionElement).value,
    disabled: (e as HTMLOptionElement).disabled,
    label: (e.textContent ?? '').replace(/\s+/g, ' ').trim()
  })));
}

/** Poll a <select>'s option values until the expected list is rendered (Vue updates after the model). */
async function waitOptions(page: Page, testid: string, expected: string[], timeout = 8_000): Promise<void> {
  const start = Date.now();
  let last: string[] = [];
  while (Date.now() - start < timeout) {
    last = await page.getByTestId(testid).locator('option').evaluateAll((els) => els.map((e) => (e as HTMLOptionElement).value));
    if (JSON.stringify(last) === JSON.stringify(expected)) return;
    await page.waitForTimeout(80);
  }
  throw new Error('waitOptions ' + testid + ' expected ' + JSON.stringify(expected) + ' got ' + JSON.stringify(last));
}

async function serialConnectV11(page: Page): Promise<void> {
  await page.getByTestId('connect-device').click();
  await expect(page.getByTestId('serial-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('serial-connect').click();
}

async function connectSerialOk(page: Page): Promise<V11State> {
  await serialConnectV11(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  const state = await waitV11(page, (s) => s.boards.length === 1 && Boolean(s.boards[0]!.info) && ['idle', 'rejected'].includes(s.boards[0]!.state), 20_000);
  await dismissPrompts(page, 'cancel', 2_500);
  return state;
}

async function bindS04(page: Page): Promise<void> {
  await page.getByTestId('sensor-select').selectOption('44444444-4444-4444-8444-444444444444');
  await expect(page.getByTestId('binding-summary')).toBeVisible({ timeout: 8_000 });
  await dismissPrompts(page, 'cancel', 800);
}

test('H743/H750 identity, 7-profile precision defaults, 0x08 start and 0x89 diagnostics; read-only firmware panel', async ({ page }) => {
  test.setTimeout(180_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page);
  await gotoBoards(page);
  for (const id of ['board-start-l1-h743', 'board-start-l1-h750', 'board-start-l1-h743-exp', 'board-start-l1-h750-exp', 'board-start-l1-legacy', 'board-start-l1-unverified', 'board-start-l1-conflict']) {
    await expect(page.getByTestId(id)).toBeVisible();
  }
  await expect(page.getByTestId('boards-page')).toContainText('H743');
  await expect(page.getByTestId('boards-page')).toContainText('H750');
  await expect(page.getByTestId('boards-page')).toContainText('网页只读');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-01-board-center-variants.png' });

  // ---------------- H743 (consistent, official 7-profile build) ----------------
  const h743 = await addV11Board(page, 'h743');
  let state = await readV11(page);
  let board = state.boards.find((b) => b.id === h743.id)!;
  expect(board.state).toBe('idle');
  expect(board.framesReceived).toBe(0);
  expect(board.sim?.starts ?? 0).toBe(0); // never auto-starts
  expect(board.info!.firmwareVersion).toBe('1.1.0');
  expect(board.info!.identity).toEqual({ format: 1, target: 2, observed: 2, status: 1, flashKiB: 2048, devId: 0x0450, revId: 0x2003, layoutId: 1 });
  expect(board.info!.identityPresent).toBe(true);
  expect(board.info!.identityProblem).toBe('');
  expect(board.info!.profileTablePresent).toBe(true);
  expect(board.info!.profileTableProblem).toBe('');
  expect(board.info!.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
  const id4 = board.info!.profileTable!.entries.find((e) => e.id === 4)!;
  expect(id4).toEqual({ id: 4, mode: 2, n: 5, flags: 4, actualMhz: 100000, spanUs: 9920, integNs: 51000 });
  expect(board.info!.profileTable!.entries.some((e) => (e.flags & 2) !== 0)).toBe(false); // official build: no experimental F/U
  expect(board.strategy).toBe('precision');
  expect(board.profileId).toBe(4);
  expect(board.rateText).toBe('100');
  expect(board.canUseProfiles).toBe(true);
  expect(board.gate?.code).toBe('ok');
  expect(board.gate?.canStart).toBe(true);

  await expect(page.getByTestId('strategy-select')).toHaveValue('precision');
  await expect(page.getByTestId('profile-select')).toHaveValue('4');
  await waitOptions(page, 'profile-select', ['1', '2', '3', '4', '5', '6', '7']);
  const profileLabels = await selectOptions(page, 'profile-select');
  expect(profileLabels.map((o) => o.value)).toEqual(['1', '2', '3', '4', '5', '6', '7']);
  expect(profileLabels.find((o) => o.value === '4')!.label).toMatch(/100 Hz\s*×\s*5/);
  expect(profileLabels.find((o) => o.value === '1')!.label).toMatch(/10 Hz\s*×\s*32/);
  const hint4 = (await page.getByTestId('profile-hint').innerText()).replace(/\s+/g, ' ');
  for (const token of ['N=5', '回报 100 Hz', '采集跨度 9.92 ms', '组内平均样本滞后 5.92 ms', '首帧等待']) expect(hint4).toContain(token);
  await expect(page.locator('#rate-input')).toHaveCount(0); // precision profiles do not accept arbitrary input

  // Read-only firmware panel (always visible, zero buttons inside / no install or flash entry point anywhere).
  const fw = page.getByTestId('firmware-panel');
  await expect(fw).toBeVisible();
  await expect(page.getByTestId('firmware-target')).toHaveAttribute('data-target', '2');
  await expect(page.getByTestId('firmware-target')).toContainText('H743VI');
  await expect(page.getByTestId('firmware-observed')).toHaveAttribute('data-observed', '2');
  await expect(page.getByTestId('firmware-observed')).toContainText('H743VI');
  await expect(page.getByTestId('firmware-status')).toHaveAttribute('data-status', '1');
  await expect(page.getByTestId('firmware-status')).toHaveAttribute('data-identity-ok', 'true');
  await expect(page.getByTestId('firmware-status')).toContainText('证据一致');
  await expect(page.getByTestId('firmware-layout')).toHaveAttribute('data-layout', '1');
  await expect(page.getByTestId('firmware-layout')).toContainText('layout01');
  await expect(page.getByTestId('firmware-recommendation')).toHaveAttribute('data-match', 'true');
  await expect(page.getByTestId('firmware-recommendation')).toContainText('板卡身份一致，固件包兼容性请在桌面端核验');
  await expect(page.getByTestId('firmware-recommendation')).toContainText('网页不安装');
  await expect(page.getByTestId('firmware-recommendation')).not.toContainText('目标匹配');
  await expect(page.getByTestId('firmware-recommendation')).not.toContainText('目标匹配');
  expect(await fw.locator('button').count()).toBe(0);
  expect(await page.locator('button').filter({ hasText: /安装|烧录|刷写|install|flash/i }).count()).toBe(0);

  // Diagnostics visible; 0x09 not read yet (no active session) -> placeholders, no fault.
  await expect(page.getByTestId('profile-diagnostics')).toBeVisible();
  await expect(page.getByTestId('diag-identity')).toHaveAttribute('data-gate', 'ok');
  await expect(page.getByTestId('diag-identity')).toContainText('一致');
  await expect(page.getByTestId('diag-fault')).toHaveAttribute('data-fault', '0');
  await expect(page.getByTestId('diag-fault')).toContainText('无故障');
  // Before any 0x09 the cell is '—'; the sidebar may already have auto-read an idle 0x89 (id=0/N=0/mHz=0).
  expect(['—', '0']).toContain((await page.getByTestId('diag-profile-id').innerText()).trim());

  // Board Center current-board identity line (read-only target/observed/status/layout).
  await gotoBoards(page);
  const identityRow = page.getByTestId('current-board-identity').first();
  await expect(identityRow).toHaveAttribute('data-target', '2');
  await expect(identityRow).toHaveAttribute('data-observed', '2');
  await expect(identityRow).toHaveAttribute('data-status', '1');
  await expect(identityRow).toHaveAttribute('data-layout', '1');
  await expect(identityRow).toHaveAttribute('data-identity-ok', 'true');
  await expect(identityRow).toContainText('目标 H743VI');
  await expect(identityRow).toContainText('观测 H743VI');
  await expect(identityRow).toContainText('身份 证据一致');
  await expect(identityRow).toContainText('布局 layout01');
  await expect(identityRow).toContainText('固件 1.1.0');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-02-board-center-h743-identity.png' });
  await gotoHeatmap(page);

  // Start: new path sends START_PROFILE (profile 4, N=5, 100 Hz bipolar) and local aggregation.
  await startV11(page, 12);
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === h743.id)!;
    return Boolean(b.session && b.session.profileId === 4 && b.framesReceived >= 12);
  }, 15_000);
  board = state.boards.find((b) => b.id === h743.id)!;
  expect(board.session).toMatchObject({ profileId: 4, profileN: 5, profileFlags: 4, strategy: 'precision', actualMhz: 100000, spanUs: 9920, integNs: 51000, polarity: 'bipolar' });
  expect(board.session!.requestedMhz).toBe(100000);
  expect(board.session!.ackMhz).toBe(100000);
  expect(board.rateText).toBe('100');
  // Simulator only records a profile session when START_PROFILE 0x08 (not legacy START 0x02) was accepted.
  expect(board.sim).toMatchObject({ state: 'continuous', profileId: 4, profileN: 5, profileFlags: 4, spanUs: 9920, integNs: 51000, mhz: 100000 });
  expect(board.sim!.starts).toBe(1);

  // 0x89 GET_PROFILE_STATUS diagnostics (explicit refresh) update counters and diagnostics UI.
  await refreshDiag(page, h743.id);
  state = await waitV11(page, (s) => {
    const ps = s.boards.find((x) => x.id === h743.id)!.profileStatus;
    return Boolean(ps && ps.id === 4 && ps.matricesTotal >= 5);
  }, 10_000);
  board = state.boards.find((b) => b.id === h743.id)!;
  expect(board.profileStatus).toMatchObject({ boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000 });
  // 0x89 arrives asynchronously and the 5 Hz UI stats snapshot can lag a few 5-frame groups behind the draw/counter thread.
  expect(board.profileStatus!.matricesTotal % 5).toBe(0);
  const afterDiag = await readV11(page);
  const afterDiagBoard = afterDiag.boards.find((b) => b.id === h743.id)!;
  expect(board.profileStatus!.matricesTotal).toBeGreaterThanOrEqual(Math.max(5, afterDiagBoard.framesReceived * 5 - 60));
  expect(board.profileStatus!.matricesTotal).toBeLessThanOrEqual(afterDiagBoard.framesReceived * 5 + 40);
  expect(board.profileStatus!.txHighWater).toBeGreaterThanOrEqual(1);
  expect(board.profileStatus!.maxConvertUs).toBeGreaterThan(0);
  await expect(page.getByTestId('diag-profile-id')).toHaveAttribute('data-value', '4');
  await expect(page.getByTestId('diag-profile-n')).toHaveAttribute('data-value', '5');
  await expect(page.getByTestId('diag-profile-mhz')).toHaveAttribute('data-value', '100000');
  expect(Number(await page.getByTestId('diag-matrices').getAttribute('data-value'))).toBeGreaterThanOrEqual(5);
  await expect(page.getByTestId('diag-display-skipped')).toBeVisible();
  await expect(page.getByTestId('diag-rx-fps')).toBeVisible();
  await expect(page.getByTestId('diag-fault')).toHaveAttribute('data-fault', '0');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-03-h743-precision-acquiring-diag.png' });
  evidence.h743 = { session: board.session, profileStatus: board.profileStatus, framesReceived: board.framesReceived, hint: hint4 };

  await stopV11(page);
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === h743.id)!;
    return b.state === 'idle' && b.sim?.stops === 1;
  }, 10_000);
  board = state.boards.find((b) => b.id === h743.id)!;
  expect(board.session).toBeNull();
  expect(board.lastSession).toMatchObject({ profileId: 4, strategy: 'precision', actualMhz: 100000 });
  expect(board.sim!.profileId).toBe(0);
  evidence.h743LastSession = board.lastSession;

  // ---------------- H750 (same fixed table, target/observed=H750VB, flash 128 KiB) ----------------
  const h750 = await addV11Board(page, 'h750');
  state = await readV11(page);
  board = state.boards.find((b) => b.id === h750.id)!;
  expect(board.state).toBe('idle');
  expect(board.info!.identity).toEqual({ format: 1, target: 1, observed: 1, status: 1, flashKiB: 128, devId: 0x0450, revId: 0x2003, layoutId: 1 });
  expect(board.info!.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
  expect(board.strategy).toBe('precision');
  expect(board.profileId).toBe(4);
  expect(board.rateText).toBe('100');
  await expect(page.getByTestId('firmware-target')).toHaveAttribute('data-target', '1');
  await expect(page.getByTestId('firmware-target')).toContainText('H750VB');
  await expect(page.getByTestId('firmware-observed')).toHaveAttribute('data-observed', '1');
  await expect(page.getByTestId('firmware-status')).toHaveAttribute('data-status', '1');
  await expect(page.getByTestId('firmware-recommendation')).toHaveAttribute('data-match', 'true');
  await expect(page.getByTestId('firmware-recommendation')).toContainText('板卡身份一致，固件包兼容性请在桌面端核验');
  await expect(page.getByTestId('firmware-recommendation')).not.toContainText('目标匹配');
  await expect(page.getByTestId('diag-identity')).toHaveAttribute('data-gate', 'ok');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-04-h750-identity-firmware.png' });
  await startV11(page, 10);
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === h750.id)!;
    return Boolean(b.session && b.session.profileId === 4 && b.framesReceived >= 10);
  }, 15_000);
  board = state.boards.find((b) => b.id === h750.id)!;
  expect(board.session).toMatchObject({ profileId: 4, profileN: 5, actualMhz: 100000, strategy: 'precision', polarity: 'bipolar' });
  expect(board.sim).toMatchObject({ profileId: 4, profileN: 5, mhz: 100000 });
  expect(board.framesReceived).toBeGreaterThanOrEqual(10);
  await stopV11(page);
  evidence.h750 = { identity: board.info!.identity, session: board.session };

  expect(errors).toEqual([]);
  writeV11Evidence('r8-29-dual-firmware-summary.json', { ...evidence, errors });
});

test('legacy 1.0.2 keeps old UI/old START and old serial firmware receives no new V1.1 commands', async ({ browser }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  const evidence: Record<string, unknown> = {};

  // ---------------- legacy 1.0.2 simulator: old controls, old START, no 0x22/0x23 ----------------
  const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await context.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openV11(page);
  const legacy = await addV11Board(page, 'legacy');
  let state = await readV11(page);
  let board = state.boards.find((b) => b.id === legacy.id)!;
  expect(board.state).toBe('idle');
  expect(board.framesReceived).toBe(0);
  expect(board.sim?.starts ?? 0).toBe(0);
  expect(board.info!.firmwareVersion).toBe('1.0.2');
  expect(board.info!.identityPresent).toBe(false);
  expect(board.info!.profileTablePresent).toBe(false);
  expect(board.info!.identity).toBeNull();
  expect(board.info!.profileTable).toBeNull();
  expect(board.strategy).toBe('low-latency');
  expect(board.profileId).toBeNull();
  expect(board.profileEntries).toEqual([]);
  expect(board.rateText).toBe('123.456');
  expect(board.canUseProfiles).toBe(false);
  expect(board.gate?.code).toBe('legacy');
  expect(board.gate?.canStart).toBe(true);
  expect(board.gate?.canUseProfiles).toBe(false);

  // Old controls remain; no V1.1 strategy/profile/firmware/diagnostics widgets.
  await expect(page.getByTestId('strategy-select')).toHaveCount(0);
  await expect(page.getByTestId('profile-select')).toHaveCount(0);
  await expect(page.getByTestId('firmware-panel')).toHaveCount(0);
  await expect(page.getByTestId('profile-diagnostics')).toHaveCount(0);
  await expect(page.getByTestId('experimental-confirm')).toHaveCount(0);
  await expect(page.getByTestId('mode-select')).toBeVisible();
  await expect(page.getByTestId('rate-input')).toHaveValue('123.456');
  await expect(page.getByTestId('single-toggle')).toBeVisible();
  await expect(page.getByTestId('start-block-reason')).toHaveCount(0);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-05-legacy102-old-controls.png' });

  await startV11(page, 12);
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === legacy.id)!;
    return Boolean(b.session && b.framesReceived >= 12);
  }, 15_000);
  board = state.boards.find((b) => b.id === legacy.id)!;
  expect(board.session!.single ?? false).toBe(false);
  expect(board.session!.profileId ?? 0).toBe(0);
  expect(board.session!.profileN ?? 1).toBe(1);
  expect(board.session!.strategy).toBe('low-latency');
  expect(board.session!.requestedMhz).toBe(123456);
  expect(board.sim).toMatchObject({ state: 'continuous', profileId: 0, profileN: 1, mhz: 123456 });
  await expect(page.getByTestId('strategy-select')).toHaveCount(0);
  await stopV11(page);
  state = await waitV11(page, (s) => s.boards.find((x) => x.id === legacy.id)!.state === 'idle', 10_000);
  evidence.legacySim = { firmware: board.info!.firmwareVersion, session: board.session, gate: board.gate };
  await context.close();

  // ---------------- old 1.0.2 serial stand-in: only legacy commands on the wire ----------------
  const sctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const spage = await sctx.newPage();
  spage.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  spage.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openV11(spage, { serialMode: 'v11legacy102' });
  await serialConnectV11(spage);
  await expect(spage.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await expect(spage.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  state = await waitV11(spage, (s) => s.boards.length === 1 && Boolean(s.boards[0]!.info) && s.boards[0]!.state === 'idle', 20_000);
  await dismissPrompts(spage, 'cancel', 2_500);
  await bindS04(spage);
  board = state.boards[0]!;
  expect(board.info!.firmwareVersion).toBe('1.0.2');
  expect(board.info!.identityPresent).toBe(false);
  expect(board.info!.profileTablePresent).toBe(false);
  expect(board.strategy).toBe('low-latency');
  expect(board.profileId).toBeNull();
  expect(board.gate?.code).toBe('legacy');
  await expect(spage.getByTestId('strategy-select')).toHaveCount(0);
  await expect(spage.getByTestId('firmware-panel')).toHaveCount(0);
  await expect(spage.getByTestId('profile-diagnostics')).toHaveCount(0);
  await startV11(spage, 12);
  state = await waitV11(spage, (s) => s.boards[0]!.framesReceived >= 12, 15_000);
  const legacySid = state.boards[0]!.session!.sid;
  state = await waitV11(spage, (s) => s.serialTraffic.some((e) => e.kind === 'PING' && e.sid === legacySid), 8_000);
  await stopV11(spage);
  await waitV11(spage, (s) => s.boards[0]!.state === 'idle' && s.serialTraffic.some((e) => e.kind === 'STOP'), 10_000);
  const legacyKinds = Array.from(new Set(state.serialTraffic.map((e) => e.kind)));
  const legacyKindsAfterStop = Array.from(new Set((await readV11(spage)).serialTraffic.map((e) => e.kind)));
  expect(legacyKinds).toContain('GET_INFO');
  expect(legacyKinds).toContain('START');
  expect(legacyKinds).toContain('PING');
  for (const forbidden of ['START_PROFILE', 'GET_PROFILE_STATUS', 'PROFILE_STATUS']) {
    expect(legacyKindsAfterStop).not.toContain(forbidden);
  }
  expect((await readV11(spage)).serialTraffic.filter((e) => e.kind === 'START').length).toBe(1);
  await spage.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-06-legacy102-serial-wire.png' });
  evidence.legacySerial = { firmware: board.info!.firmwareVersion, kinds: legacyKindsAfterStop, traffic: (await readV11(spage)).serialTraffic.map((e) => ({ kind: e.kind, sid: e.sid, seq: e.seq })) };
  await sctx.close();

  expect(errors).toEqual([]);
  writeV11Evidence('r8-29-legacy-summary.json', { ...evidence, errors });
});

test('experimental F/U: dev switch, acknowledgement gate, U unipolar warning; F/U start; single read stays old path', async ({ page }) => {
  test.setTimeout(240_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page);
  const exp = await addV11Board(page, 'h743-exp');
  let state = await readV11(page);
  let board = state.boards.find((b) => b.id === exp.id)!;
  expect(board.state).toBe('idle');
  expect(board.info!.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
  expect(board.info!.profileTable!.entries.find((e) => e.id === 8)).toMatchObject({ mode: 3, n: 1, flags: 2, actualMhz: 975609, spanUs: 984, integNs: 14000 });
  expect(board.info!.profileTable!.entries.find((e) => e.id === 9)).toMatchObject({ mode: 4, n: 1, flags: 3, actualMhz: 1876172, spanUs: 492, integNs: 14000 });
  expect(board.strategy).toBe('precision'); // exp build still defaults to precision id4, never auto-selects F/U
  expect(board.profileId).toBe(4);
  expect(board.experimentalAck).toBe(false);

  // Dev switch is off by default: precision lists only P2 profiles 1..7 and F/U strategies are disabled with a reason.
  expect(state.settings.experimentalProfiles).toBe(false);
  let strategies = await selectOptions(page, 'strategy-select');
  expect(strategies.map((o) => o.value)).toEqual(['precision', 'low-latency', 'high-speed', 'extreme']);
  expect(strategies.find((o) => o.value === 'precision')!.disabled).toBe(false);
  expect(strategies.find((o) => o.value === 'low-latency')!.disabled).toBe(false);
  expect(strategies.find((o) => o.value === 'high-speed')!.disabled).toBe(true);
  expect(strategies.find((o) => o.value === 'extreme')!.disabled).toBe(true);
  expect(strategies.find((o) => o.value === 'high-speed')!.label).toMatch(/实验档.*(尚未确认|未开启)/);
  expect(strategies.find((o) => o.value === 'extreme')!.label).toMatch(/实验档.*(尚未确认|未开启)/);
  await waitOptions(page, 'profile-select', ['1', '2', '3', '4', '5', '6', '7']);
  let profileOptions = await selectOptions(page, 'profile-select');
  expect(profileOptions.map((o) => o.value)).toEqual(['1', '2', '3', '4', '5', '6', '7']);
  const hintId4 = (await page.getByTestId('profile-hint').innerText()).replace(/\s+/g, ' ');
  for (const token of ['N=5', '回报 100 Hz', '采集跨度 9.92 ms', '组内平均样本滞后 5.92 ms']) expect(hintId4).toContain(token);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-07-exp-switch-off.png' });

  // Enable the developer switch in Settings (persisted in arrayreader.web.v1.settings).
  await setExperimentalProfiles(page, true);
  await waitV11(page, (s) => Boolean(s.settings && s.settings.experimentalProfiles === true), 5_000);
  strategies = await selectOptions(page, 'strategy-select');
  expect(strategies.find((o) => o.value === 'high-speed')!.disabled).toBe(false);
  expect(strategies.find((o) => o.value === 'extreme')!.disabled).toBe(false);
  await setExperimentalProfiles(page, false);
  strategies = await selectOptions(page, 'strategy-select');
  expect(strategies.find((o) => o.value === 'high-speed')!.disabled).toBe(true);
  await setExperimentalProfiles(page, true);
  await waitV11(page, (s) => Boolean(s.settings && s.settings.experimentalProfiles === true), 5_000);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-08-settings-experimental-on.png' });

  // ---------------- F (high-speed) requires explicit acknowledgement ----------------
  await page.getByTestId('strategy-select').selectOption('high-speed');
  state = await waitV11(page, (s) => { const b = s.boards.find((x) => x.id === exp.id)!; return b.strategy === 'high-speed' && b.profileId === 8; }, 8_000);
  board = state.boards.find((b) => b.id === exp.id)!;
  // profile-select is rendered for precision strategies only; F/U each have exactly one announced profile and
  // are shown through the strategy selector + hint (verify-r8 probe confirmed the frozen UI hides profile-select here).
  expect(board.profileId).toBe(8);
  await expect(page.getByTestId('strategy-select')).toHaveValue('high-speed');
  if ((await page.getByTestId('profile-select').count()) > 0) {
    await waitOptions(page, 'profile-select', ['8']);
    profileOptions = await selectOptions(page, 'profile-select');
    expect(profileOptions.map((o) => o.value)).toEqual(['8']);
    expect(profileOptions[0]!.label).toMatch(/975\.609|1000/);
  }
  const hintF = (await page.getByTestId('profile-hint').innerText()).replace(/\s+/g, ' ');
  for (const token of ['N=1', '975.609', '采集跨度 0.984', '组内平均样本滞后 0.984']) expect(hintF).toContain(token);
  await expect(page.getByTestId('experimental-confirm')).toBeVisible();
  await expect(page.getByTestId('experimental-ack')).not.toBeChecked();
  await expect(page.getByTestId('experimental-u-warning')).toHaveCount(0);
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await expect(page.getByTestId('start-block-reason')).toContainText('实验档尚未确认');
  await expect(page.getByTestId('firmware-recommendation')).toHaveAttribute('data-match', 'true');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-09-high-speed-unconfirmed.png' });

  await page.getByTestId('experimental-ack').check();
  state = await waitV11(page, (s) => s.boards.find((x) => x.id === exp.id)!.experimentalAck === true, 5_000);
  await expect(page.getByTestId('start-acq')).toBeEnabled();
  await expect(page.getByTestId('start-block-reason')).toHaveCount(0);

  // ---------------- U (extreme) adds the unipolar / low-precision warning ----------------
  await page.getByTestId('strategy-select').selectOption('extreme');
  state = await waitV11(page, (s) => { const b = s.boards.find((x) => x.id === exp.id)!; return b.strategy === 'extreme' && b.profileId === 9; }, 8_000);
  board = state.boards.find((b) => b.id === exp.id)!;
  expect(board.profileId).toBe(9);
  await expect(page.getByTestId('strategy-select')).toHaveValue('extreme');
  if ((await page.getByTestId('profile-select').count()) > 0) {
    await waitOptions(page, 'profile-select', ['9']);
    profileOptions = await selectOptions(page, 'profile-select');
    expect(profileOptions.map((o) => o.value)).toEqual(['9']);
    expect(profileOptions[0]!.label).toMatch(/1876\.172|2000/);
  }
  const hintU = (await page.getByTestId('profile-hint').innerText()).replace(/\s+/g, ' ');
  for (const token of ['N=1', '1876.172', '单极性低精度', '组内平均样本滞后 0.492']) expect(hintU).toContain(token);
  await expect(page.getByTestId('experimental-u-warning')).toBeVisible();
  await expect(page.getByTestId('experimental-u-warning')).toContainText('单极性');
  await expect(page.getByTestId('experimental-u-warning')).toContainText('不提供双极性抵消');
  // Acknowledgement is per strategy/board; confirm again if the board demands it after switching.
  if ((await page.getByTestId('experimental-ack').isVisible().catch(() => false)) && !(await page.getByTestId('experimental-ack').isChecked().catch(() => true))) {
    await page.getByTestId('experimental-ack').check();
    await waitV11(page, (s) => s.boards.find((x) => x.id === exp.id)!.experimentalAck === true, 5_000);
  }
  await expect(page.getByTestId('start-acq')).toBeEnabled();
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-10-extreme-u-warning.png' });

  // Start U: START_PROFILE id 9, actual 1876172 mHz, unipolar.
  await startV11(page, 20);
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === exp.id)!;
    return Boolean(b.session && b.session.profileId === 9 && b.framesReceived >= 20);
  }, 15_000);
  board = state.boards.find((b) => b.id === exp.id)!;
  expect(board.session).toMatchObject({ profileId: 9, profileN: 1, profileFlags: 3, strategy: 'extreme', actualMhz: 1876172, spanUs: 492, integNs: 14000, polarity: 'unipolar' });
  expect(board.sim).toMatchObject({ state: 'continuous', profileId: 9, profileN: 1, profileFlags: 3 });
  await refreshDiag(page, exp.id);
  state = await waitV11(page, (s) => { const ps = s.boards.find((x) => x.id === exp.id)!.profileStatus; return Boolean(ps && ps.id === 9 && ps.n === 1 && ps.actualMhz === 1876172); }, 10_000);
  await expect(page.getByTestId('diag-profile-id')).toHaveAttribute('data-value', '9');
  await expect(page.getByTestId('diag-profile-n')).toHaveAttribute('data-value', '1');
  await expect(page.getByTestId('diag-profile-mhz')).toHaveAttribute('data-value', '1876172');
  await expect(page.getByTestId('experimental-u-warning')).toBeVisible();
  const rxBeforeStop = board.framesReceived;
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-11-extreme-acquiring.png' });
  await stopV11(page);
  evidence.extreme = { session: board.session, profileStatus: state.boards.find((b) => b.id === exp.id)!.profileStatus, framesReceived: rxBeforeStop, hint: hintU };
  await waitV11(page, (s) => s.boards.find((x) => x.id === exp.id)!.state === 'idle', 10_000);

  // ---------------- F (high-speed): 975.609 Hz bipolar, N=1 ----------------
  await page.getByTestId('strategy-select').selectOption('high-speed');
  await waitV11(page, (s) => { const b = s.boards.find((x) => x.id === exp.id)!; return b.strategy === 'high-speed' && b.profileId === 8; }, 8_000);
  if ((await page.getByTestId('experimental-ack').isVisible().catch(() => false)) && !(await page.getByTestId('experimental-ack').isChecked().catch(() => true))) {
    await page.getByTestId('experimental-ack').check();
    await waitV11(page, (s) => s.boards.find((x) => x.id === exp.id)!.experimentalAck === true, 5_000);
  }
  await expect(page.getByTestId('start-acq')).toBeEnabled();
  await startV11(page, 25);
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === exp.id)!;
    return Boolean(b.session && b.session.profileId === 8 && b.framesReceived >= 25);
  }, 15_000);
  board = state.boards.find((b) => b.id === exp.id)!;
  expect(board.session).toMatchObject({ profileId: 8, profileN: 1, profileFlags: 2, strategy: 'high-speed', actualMhz: 975609, spanUs: 984, polarity: 'bipolar' });
  expect(board.sim).toMatchObject({ state: 'continuous', profileId: 8, profileN: 1 });
  expect((await readV11(page)).boards.find((b) => b.id === exp.id)!.framesReceived).toBeGreaterThanOrEqual(25);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-12-high-speed-acquiring.png' });
  await stopV11(page);
  await waitV11(page, (s) => s.boards.find((x) => x.id === exp.id)!.state === 'idle', 10_000);
  evidence.highSpeed = { session: board.session };

  // ---------------- Single read stays on legacy START single (no fake merged N) ----------------
  await page.getByTestId('strategy-select').selectOption('low-latency');
  state = await waitV11(page, (s) => { const b = s.boards.find((x) => x.id === exp.id)!; return b.strategy === 'low-latency' && b.profileId === null; }, 8_000);
  const lowHint = (await page.getByTestId('profile-hint').innerText()).replace(/\s+/g, ' ');
  expect(lowHint).toContain('单次扫描约 1.92 ms');
  expect(lowHint).toContain('报告间隔约');
  await expect(page.getByTestId('rate-input')).toBeVisible();
  await page.getByTestId('rate-input').fill('100');
  await expect(page.getByTestId('rate-input')).toHaveValue('100');
  await expect(page.getByTestId('single-toggle')).toBeEnabled();
  await page.getByTestId('single-toggle').check();
  await expect(page.getByTestId('single-toggle')).toBeChecked();
  const singleBefore = await readV11(page);
  const singleBeforeBoard = singleBefore.boards.find((x) => x.id === exp.id)!;
  const startsBeforeSingle = singleBeforeBoard.sim!.starts as number;
  await page.getByTestId('start-acq').click();
  // Legacy single START emits exactly one DATA frame and immediately returns to idle. runtime.start resets the
  // per-session frame counter, so the completed single read leaves framesReceived===1 (never compare with the previous session).
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === exp.id)!;
    const last = b.lastSession as unknown as { single?: boolean; endReason?: string } | null;
    return b.state === 'idle' && Boolean(last && last.single === true && last.endReason === 'single_done');
  }, 12_000);
  board = state.boards.find((b) => b.id === exp.id)!;
  const last = state.boards.find((b) => b.id === exp.id)!.lastSession as unknown as Record<string, any>;
  expect(last.single).toBe(true);
  expect(last.endReason).toBe('single_done');
  // Single read stays on the legacy START single path: no profile id and no fake merged N.
  expect(last.profileId ?? 0).toBe(0);
  expect(last.profileN ?? 1).toBe(1);
  expect(board.framesReceived).toBe(1); // one DATA frame for this new single session
  expect(board.session).toBeNull();
  expect(board.sim!.starts).toBe(startsBeforeSingle + 1);
  await expect(page.getByTestId('start-acq')).toBeVisible();
  await expect(page.getByTestId('single-toggle')).toBeChecked();
  // 0x89 after the completed single read is the idle snapshot (id=0, N=0, mHz=0); the active-single 0x89 vector is covered by protocol/unit tests.
  await refreshDiag(page, exp.id);
  state = await waitV11(page, (s) => { const ps = s.boards.find((x) => x.id === exp.id)!.profileStatus; return Boolean(ps && ps.id === 0 && ps.n === 0); }, 10_000);
  const psSingle = state.boards.find((b) => b.id === exp.id)!.profileStatus!;
  expect(psSingle.id).toBe(0);
  expect(psSingle.n).toBe(0);
  expect(psSingle.actualMhz).toBe(0);
  await expect(page.getByTestId('diag-profile-id')).toHaveAttribute('data-value', '0');
  await expect(page.getByTestId('diag-profile-n')).toHaveAttribute('data-value', '0');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-13-single-read.png' });
  evidence.single = { lastSession: last, framesAfter: board.framesReceived, profileStatus: psSingle, simStarts: board.sim!.starts };
  await page.getByTestId('single-toggle').uncheck();
  await setExperimentalProfiles(page, false);

  expect(errors).toEqual([]);
  writeV11Evidence('r8-29-experimental-single-summary.json', { ...evidence, errors });
});

test('running rate change: STOP -> ACK -> new START_PROFILE, recording segmented as draft, 0x89 diagnostics follow the new profile', async ({ page }) => {
  test.setTimeout(200_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page, { serialMode: 'v11h743' });
  let state = await connectSerialOk(page);
  await bindS04(page);
  state = await readV11(page);
  let board = state.boards[0]!;
  expect(board.sourceKind).toBe('serial');
  expect(board.info!.identity).toMatchObject({ target: 2, observed: 2, status: 1, layoutId: 1 });
  expect(board.info!.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
  expect(board.strategy).toBe('precision');
  expect(board.profileId).toBe(4);
  expect(board.rateText).toBe('100');
  expect(board.canUseProfiles).toBe(true);
  const beforeKinds = state.serialTraffic.map((e) => e.kind);
  expect(beforeKinds).toContain('GET_INFO');
  expect(beforeKinds).not.toContain('START');
  expect(beforeKinds).not.toContain('START_PROFILE');

  await startV11(page, 20);
  state = await waitV11(page, (s) => {
    const b = s.boards[0]!;
    return Boolean(b.session && b.session.profileId === 4 && b.framesReceived >= 20);
  }, 15_000);
  board = state.boards[0]!;
  const oldSid = board.session!.sid;
  expect(oldSid).toBeGreaterThan(0);
  expect(board.session).toMatchObject({ profileId: 4, profileN: 5, actualMhz: 100000, strategy: 'precision', polarity: 'bipolar' });
  expect(state.serialTraffic.filter((e) => e.kind === 'START_PROFILE').length).toBe(1);
  expect(state.serialTraffic.some((e) => e.kind === 'START')).toBe(false);

  // Record at profile 4, then change to profile 6 (250 Hz x2) while recording.
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible({ timeout: 8_000 });
  state = await waitV11(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && r.frameCount >= 25);
  }, 12_000);
  const seg1Id = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const trafficBeforeChange = state.serialTraffic.length;

  await page.getByTestId('adjust-rate').click();
  await expect(page.getByTestId('rate-dialog')).toBeVisible({ timeout: 8_000 });
  await expect(page.getByTestId('rate-dialog-strategy')).toHaveValue('precision');
  await expect(page.getByTestId('rate-dialog-profile')).toHaveValue('4');
  const rateDialogProfiles = await selectOptions(page, 'rate-dialog-profile');
  expect(rateDialogProfiles.map((o) => o.value)).toEqual(['1', '2', '3', '4', '5', '6', '7']);
  await page.getByTestId('rate-dialog-profile').selectOption('6');
  await expect(page.getByTestId('rate-dialog-profile')).toHaveValue('6');
  const hadWarning = await page.getByTestId('rate-recording-warning').isVisible().catch(() => false);
  await page.getByTestId('rate-confirm').click();
  if (!hadWarning) {
    await expect(page.getByTestId('rate-recording-warning')).toBeVisible({ timeout: 4_000 });
    await page.getByTestId('rate-confirm').click();
  }
  await expect(page.getByTestId('rate-dialog')).toHaveCount(0, { timeout: 15_000 });

  state = await waitV11(page, (s) => {
    const b = s.boards[0]!;
    return b.state === 'acquiring' && Boolean(b.session && b.session.profileId === 6 && b.session.actualMhz === 250000);
  }, 15_000);
  board = state.boards[0]!;
  const newSid = board.session!.sid;
  expect(newSid).not.toBe(oldSid);
  expect(newSid).toBeGreaterThan(oldSid);
  expect(board.session).toMatchObject({ profileId: 6, profileN: 2, profileFlags: 4, actualMhz: 250000, strategy: 'precision', polarity: 'bipolar', spanUs: 3920 });
  expect(board.rateText).toBe('250');
  expect(board.activeRecordingId).toBeNull();

  // The old recording is segmented and kept as a draft preserving its original session/profile.
  const seg1 = state.recordings.find((r) => r.id === seg1Id)!;
  expect(seg1.status).toBe('draft');
  expect(seg1.endedAt).toBeTruthy();
  expect(seg1.frameCount).toBeGreaterThanOrEqual(25);
  expect(seg1.session).toMatchObject({ profileId: 4, profileN: 5, actualMhz: 100000, strategy: 'precision', polarity: 'bipolar' });
  expect(seg1.session.sid).toBe(oldSid);

  // Wait for the first PING with the new sid, then inspect the wire trace captured since before the change.
  state = await waitV11(page, (s) => s.serialTraffic.some((e) => e.kind === 'PING' && e.sid === newSid && e.attempt === 1), 8_000);
  // Wire evidence: STOP(old sid) occurred before the new START_PROFILE, then PING with the new sid; no legacy START.
  const afterChange = state.serialTraffic.slice(trafficBeforeChange);
  const stopIdx = afterChange.findIndex((e) => e.kind === 'STOP' && e.sid === oldSid);
  // START_PROFILE requests are sent with sid=0; only the ACK carries the new sid, so locate the request by kind.
  const newStartIdx = afterChange.findIndex((e, i) => i > stopIdx && e.kind === 'START_PROFILE');
  expect(stopIdx).toBeGreaterThanOrEqual(0);
  expect(newStartIdx).toBeGreaterThan(stopIdx);
  expect(afterChange.filter((e) => e.kind === 'START').length).toBe(0);
  expect(afterChange.some((e) => e.kind === 'PING' && e.sid === newSid)).toBe(true);
  const firstPingNew = afterChange.findIndex((e) => e.kind === 'PING' && e.sid === newSid);
  expect(afterChange.filter((e, i) => i > newStartIdx && e.kind === 'PING' && e.sid === oldSid).length).toBe(0);
  expect(firstPingNew).toBeGreaterThan(newStartIdx);

  // 0x89 diagnostics now report profile 6 / N=2 / 250000 mHz.
  await refreshDiag(page, board.id);
  state = await waitV11(page, (s) => { const ps = s.boards[0]!.profileStatus; return Boolean(ps && ps.id === 6 && ps.n === 2 && ps.actualMhz === 250000); }, 10_000);
  const ps6 = state.boards[0]!.profileStatus!;
  expect(ps6.matricesTotal).toBeGreaterThanOrEqual(2);
  await expect(page.getByTestId('diag-profile-id')).toHaveAttribute('data-value', '6');
  await expect(page.getByTestId('diag-profile-n')).toHaveAttribute('data-value', '2');
  await expect(page.getByTestId('diag-profile-mhz')).toHaveAttribute('data-value', '250000');
  await expect(page.getByTestId('diag-fault')).toHaveAttribute('data-fault', '0');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-14-rate-changed-250hz-recording-segmented.png' });

  // A new recording after the change becomes a separate saved segment with the new profile.
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible({ timeout: 8_000 });
  state = await waitV11(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && r.frameCount >= 30 && r.session && r.session.profileId === 6);
  }, 12_000);
  const seg2Id = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 换档后 250Hz×2 分段');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await waitV11(page, (s) => s.recordings.some((r) => r.id === seg2Id && r.status === 'saved'), 12_000);
  const seg2 = state.recordings.find((r) => r.id === seg2Id)!;
  expect(seg2.session).toMatchObject({ profileId: 6, profileN: 2, actualMhz: 250000, strategy: 'precision', polarity: 'bipolar', sid: newSid });
  expect(seg2.frameCount).toBeGreaterThanOrEqual(30);
  const seg1After = state.recordings.find((r) => r.id === seg1Id)!;
  expect(seg1After.status).toBe('draft');
  expect(seg1After.frameCount).toBeGreaterThanOrEqual(25);
  expect(seg1After.session.sid).toBe(oldSid);
  evidence.rateChange = { oldSid, newSid, seg1: { id: seg1Id, status: seg1After.status, frames: seg1After.frameCount, session: seg1After.session }, seg2: { id: seg2Id, status: seg2.status, frames: seg2.frameCount, session: seg2.session }, afterChangeKinds: afterChange.map((e) => e.kind + (e.sid ? ':' + e.sid : '')), profileStatus: ps6 };
  await stopV11(page);

  expect(errors).toEqual([]);
  writeV11Evidence('r8-29-rate-change-summary.json', { ...evidence, errors });
});

test('per-board preferences: low-latency reload restore, UART fallback keeps the USB precision choice, no model inference', async ({ page }) => {
  test.setTimeout(180_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page);
  const h743 = await addV11Board(page, 'h743');
  let state = await readV11(page);
  let board = state.boards.find((b) => b.id === h743.id)!;
  const uid = board.info!.uidHex!;
  const usbKey = '1|2|1|' + uid + '|1';
  const uartKey = '1|2|1|' + uid + '|2';
  expect(board.info!.identity).toMatchObject({ target: 2, layoutId: 1 });

  // Explicit precision choice 250 Hz x2 is stored under the full identity tuple (model|target|layout|uid|role).
  await page.getByTestId('profile-select').selectOption('6');
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === h743.id)!;
    const p = s.prefs && s.prefs[usbKey];
    return b.profileId === 6 && Boolean(p && p.profileId === 6);
  }, 8_000);
  board = state.boards.find((b) => b.id === h743.id)!;
  expect(board.profileId).toBe(6);
  expect(state.prefs![usbKey]).toMatchObject({ strategy: 'precision', profileId: 6, mode: 2 });
  expect(state.prefs![usbKey]!.rateText).toMatch(/^250(\.0+)?$/);
  expect(state.prefsSnapshot).toBeTruthy();
  evidence.usbPrefAfterId6 = state.prefs![usbKey];

  // Role switch USB1 -> UART (USB2): id6 is not announced on the 10 Hz port -> safe fallback to id1; stored USB choice untouched.
  await page.getByTestId('role-select').selectOption('2');
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === h743.id)!;
    return b.role === 2 && b.info?.role === 2 && b.profileEntries.length === 1 && b.profileId === 1;
  }, 15_000);
  board = state.boards.find((b) => b.id === h743.id)!;
  expect(board.info!.profileTable!.entries.map((e) => e.id)).toEqual([1]);
  expect(board.profileEntries.map((e) => e.id)).toEqual([1]);
  expect(board.strategy).toBe('precision');
  expect(board.profileId).toBe(1);
  expect(board.rateText).toBe('10');
  expect(board.state).toBe('idle');
  expect(board.sim?.starts ?? 0).toBe(0); // role switch never auto-starts
  await expect(page.getByTestId('profile-select')).toHaveValue('1');
  const hintUart = (await page.getByTestId('profile-hint').innerText()).replace(/\s+/g, ' ');
  for (const token of ['N=32', '回报 10 Hz', '采集跨度 63.92 ms', '组内平均样本滞后 32.92 ms', '10 Hz × 32 为静态测量']) expect(hintUart).toContain(token);
  expect(state.prefs![usbKey]).toMatchObject({ strategy: 'precision', profileId: 6, mode: 2 });
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-15-h743-uart-profile-id1.png' });
  evidence.uartPref = { uartKey, uart: state.prefs![uartKey] ?? null, usbStill: state.prefs![usbKey] };

  // Switch back to USB1: the explicit USB choice id6 is restored, still no auto-start.
  await page.getByTestId('role-select').selectOption('1');
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === h743.id)!;
    return b.role === 1 && b.info?.role === 1 && b.profileEntries.length === 7 && b.profileId === 6;
  }, 15_000);
  board = state.boards.find((b) => b.id === h743.id)!;
  expect(board.strategy).toBe('precision');
  expect(board.profileId).toBe(6);
  expect(board.rateText).toMatch(/^250(\.0+)?$/);
  expect(board.sim?.starts ?? 0).toBe(0);
  await expect(page.getByTestId('profile-select')).toHaveValue('6');

  // Explicit low-latency custom rate is also stored and restored across reload.
  await page.getByTestId('strategy-select').selectOption('low-latency');
  await waitV11(page, (s) => { const b = s.boards.find((x) => x.id === h743.id)!; return b.strategy === 'low-latency'; }, 8_000);
  const rateInput = page.getByTestId('rate-input');
  await expect(rateInput).toBeVisible();
  await rateInput.fill('123.456');
  await rateInput.press('Tab');
  state = await waitV11(page, (s) => {
    const p = s.prefs && s.prefs[usbKey];
    return Boolean(p && p.strategy === 'low-latency' && p.profileId === null && p.rateText === '123.456');
  }, 8_000);
  expect(state.prefs![usbKey]).toMatchObject({ strategy: 'low-latency', profileId: null, mode: 2, rateText: '123.456' });
  evidence.lowLatencyPref = state.prefs![usbKey];
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-16-h743-low-latency-pref.png' });

  // Reload: the same H743 identity restores the explicit low-latency custom rate (idle, no auto-start).
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  const h743b = await addV11Board(page, 'h743');
  state = await readV11(page);
  board = state.boards.find((b) => b.id === h743b.id)!;
  expect(board.info!.uidHex).toBe(uid);
  expect(board.info!.identity).toMatchObject({ target: 2, observed: 2, status: 1, layoutId: 1 });
  expect(board.strategy).toBe('low-latency');
  expect(board.profileId).toBeNull();
  expect(board.rateText).toBe('123.456');
  expect(board.state).toBe('idle');
  expect(board.sim?.starts ?? 0).toBe(0);
  await expect(page.getByTestId('strategy-select')).toHaveValue('low-latency');
  await expect(page.getByTestId('rate-input')).toHaveValue('123.456');
  evidence.reloaded = { uid: board.info!.uidHex, strategy: board.strategy, rateText: board.rateText, profileId: board.profileId };

  // A different target (H750) never inherits the H743 preference and is never inferred as H743.
  const h750 = await addV11Board(page, 'h750');
  state = await readV11(page);
  const b750 = state.boards.find((b) => b.id === h750.id)!;
  expect(b750.info!.identity).toEqual({ format: 1, target: 1, observed: 1, status: 1, flashKiB: 128, devId: 0x0450, revId: 0x2003, layoutId: 1 });
  expect(b750.strategy).toBe('precision');
  expect(b750.profileId).toBe(4);
  expect(b750.rateText).toBe('100');
  expect(b750.rawMode).toBe(false);
  const h750Wrong = Object.entries(state.prefs ?? {}).filter(([k, v]) => k.includes(b750.info!.uidHex!) && k.split('|')[1] === '1' && (v.strategy === 'low-latency' || v.profileId === 6));
  expect(h750Wrong).toEqual([]);
  await expect(page.getByTestId('profile-select')).toHaveValue('4');
  await expect(page.getByTestId('firmware-target')).toHaveAttribute('data-target', '1');
  await expect(page.getByTestId('firmware-observed')).toHaveAttribute('data-observed', '1');
  evidence.h750 = { uid: b750.info!.uidHex, target: b750.info!.identity!.target, strategy: b750.strategy, profileId: b750.profileId, rateText: b750.rateText };
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-17-h750-no-pref-inference.png' });

  expect(errors).toEqual([]);
  writeV11Evidence('r8-29-preferences-summary.json', { ...evidence, errors });
});

test('unverified/conflict identity: start blocked, safe STOP available, read-only firmware recommendation, no 0x09; serial conflict wire', async ({ browser }) => {
  test.setTimeout(200_000);
  const errors: string[] = [];
  const evidence: Record<string, unknown> = {};

  const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const page = await context.newPage();
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openV11(page);

  // ---------------- unverified simulator variant ----------------
  const unv = await addV11Board(page, 'unverified', { bind: null });
  let state = await readV11(page);
  let board = state.boards.find((b) => b.id === unv.id)!;
  expect(board.state).toBe('rejected');
  expect(board.admissionOk).toBe(false);
  expect(board.admissionStatus).toBe('identity_unverified');
  expect(board.info!.identity).toEqual({ format: 1, target: 2, observed: 0, status: 0, flashKiB: 0, devId: 0, revId: 0, layoutId: 1 });
  expect(board.strategy).toBe('low-latency');
  expect(board.profileId).toBeNull();
  expect(board.profileEntries).toEqual([]);
  expect(board.canUseProfiles).toBe(false);
  expect(board.gate?.code).toBe('unverified');
  expect(board.gate?.canStart).toBe(false);
  expect(board.framesReceived).toBe(0);
  expect(board.sim?.starts ?? 0).toBe(0);

  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await expect(page.getByTestId('start-block-reason')).toContainText('身份未验证');
  await expect(page.getByTestId('start-block-reason')).toContainText('已禁止开始采集');
  const fw = page.getByTestId('firmware-panel');
  await expect(fw).toBeVisible();
  await expect(page.getByTestId('firmware-target')).toHaveAttribute('data-target', '2');
  await expect(page.getByTestId('firmware-target')).toContainText('H743VI');
  await expect(page.getByTestId('firmware-observed')).toHaveAttribute('data-observed', '0');
  await expect(page.getByTestId('firmware-observed')).toContainText('未知');
  await expect(page.getByTestId('firmware-status')).toHaveAttribute('data-status', '0');
  await expect(page.getByTestId('firmware-status')).toHaveAttribute('data-identity-ok', 'false');
  await expect(page.getByTestId('firmware-status')).toContainText('未验证');
  await expect(page.getByTestId('firmware-layout')).toHaveAttribute('data-layout', '1');
  await expect(page.getByTestId('firmware-recommendation')).toHaveAttribute('data-match', 'false');
  await expect(page.getByTestId('firmware-recommendation')).toContainText('回桌面核验');
  await expect(page.getByTestId('firmware-recommendation')).not.toContainText('目标匹配');
  await expect(page.getByTestId('firmware-recommendation')).not.toContainText('板卡身份一致');
  expect(await fw.locator('button').count()).toBe(0);

  await expect(page.getByTestId('profile-diagnostics')).toBeVisible();
  await expect(page.getByTestId('diag-identity')).toHaveAttribute('data-gate', 'unverified');
  await expect(page.getByTestId('diag-identity')).toContainText('未验证');
  await expect(page.getByTestId('diag-profile-id')).toHaveText('—');
  await expect(page.getByTestId('diag-fault')).toHaveAttribute('data-fault', '0');
  // 0x09 must not be sent for a non-profile-capable board; refresh stays placeholder.
  const refreshBtn = page.getByTestId('diag-refresh');
  if (await refreshBtn.isEnabled().catch(() => false)) await refreshBtn.click();
  await page.waitForTimeout(600);
  state = await readV11(page);
  board = state.boards.find((b) => b.id === unv.id)!;
  expect(board.profileStatus).toBeNull();
  await expect(page.getByTestId('diag-profile-id')).toHaveText('—');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-18-unverified-blocked.png' });

  // Safe STOP is available on rejected boards: clicking it must not start anything or raise a lost-session dialog.
  const stopBtn = page.getByTestId('stop-board');
  await expect(stopBtn).toBeVisible();
  await expect(stopBtn).toBeEnabled();
  await stopBtn.click();
  await page.waitForTimeout(900);
  state = await readV11(page);
  board = state.boards.find((b) => b.id === unv.id)!;
  expect(board.state).toBe('rejected');
  expect(board.framesReceived).toBe(0);
  expect(state.lostDialogOpen).toBe(false);
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  evidence.unverifiedSim = { identity: board.info!.identity, state: board.state, admission: board.admissionStatus, gate: board.gate, profileStatus: board.profileStatus };

  // ---------------- conflict simulator variant ----------------
  const conf = await addV11Board(page, 'conflict', { bind: null });
  state = await readV11(page);
  board = state.boards.find((b) => b.id === conf.id)!;
  expect(board.state).toBe('rejected');
  expect(board.admissionOk).toBe(false);
  expect(board.admissionStatus).toBe('identity_conflict');
  expect(board.info!.identity).toEqual({ format: 1, target: 2, observed: 1, status: 2, flashKiB: 128, devId: 0x0450, revId: 0x2003, layoutId: 1 });
  expect(board.canUseProfiles).toBe(false);
  expect(board.profileEntries).toEqual([]);
  expect(board.gate?.code).toBe('conflict');
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await expect(page.getByTestId('start-block-reason')).toContainText('身份冲突');
  await expect(page.getByTestId('start-block-reason')).toContainText('已禁止开始采集');
  await expect(page.getByTestId('firmware-target')).toHaveAttribute('data-target', '2');
  await expect(page.getByTestId('firmware-observed')).toHaveAttribute('data-observed', '1');
  await expect(page.getByTestId('firmware-status')).toHaveAttribute('data-status', '2');
  await expect(page.getByTestId('firmware-status')).toHaveAttribute('data-identity-ok', 'false');
  await expect(page.getByTestId('firmware-status')).toContainText('冲突');
  await expect(page.getByTestId('firmware-recommendation')).toHaveAttribute('data-match', 'false');
  await expect(page.getByTestId('firmware-recommendation')).toContainText('回桌面核验');
  await expect(page.getByTestId('firmware-recommendation')).not.toContainText('目标匹配');
  await expect(page.getByTestId('firmware-recommendation')).not.toContainText('板卡身份一致');
  await expect(page.getByTestId('diag-identity')).toHaveAttribute('data-gate', 'conflict');
  await expect(page.getByTestId('diag-identity')).toContainText('冲突');
  await expect(page.getByTestId('diag-profile-id')).toHaveText('—');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-19-conflict-blocked.png' });
  await expect(page.getByTestId('stop-board')).toBeVisible();
  await page.getByTestId('stop-board').click();
  await page.waitForTimeout(700);
  state = await readV11(page);
  board = state.boards.find((b) => b.id === conf.id)!;
  expect(board.state).toBe('rejected');
  expect(state.lostDialogOpen).toBe(false);
  evidence.conflictSim = { identity: board.info!.identity, state: board.state, admission: board.admissionStatus, gate: board.gate };

  // Board Center identity row for the unverified/conflict board never claims a match.
  await gotoBoards(page);
  const rows = page.getByTestId('current-board-identity');
  const conflictRow = page.locator('[data-testid="current-board-identity"][data-status="2"]');
  await expect(conflictRow.first()).toHaveAttribute('data-identity-ok', 'false');
  await expect(conflictRow.first()).toContainText('身份 冲突');
  expect(await rows.count()).toBeGreaterThanOrEqual(1);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-20-board-center-conflict.png' });
  await context.close();

  // ---------------- serial v11conflict: no START/0x08/0x09, safe STOP on the wire, state stays rejected ----------------
  const sctx = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai' });
  const spage = await sctx.newPage();
  spage.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  spage.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openV11(spage, { serialMode: 'v11conflict' });
  await serialConnectV11(spage);
  await expect(spage.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await expect(spage.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  state = await waitV11(spage, (s) => s.boards.length === 1 && Boolean(s.boards[0]!.info) && s.boards[0]!.state === 'rejected', 20_000);
  await dismissPrompts(spage, 'cancel', 2_000);
  board = state.boards[0]!;
  expect(board.sourceKind).toBe('serial');
  expect(board.info!.identity).toMatchObject({ target: 2, observed: 1, status: 2 });
  expect(board.admissionStatus).toBe('identity_conflict');
  expect(board.canUseProfiles).toBe(false);
  await expect(spage.getByTestId('start-acq')).toBeDisabled();
  await expect(spage.getByTestId('start-block-reason')).toContainText('身份冲突');
  await expect(spage.getByTestId('diag-identity')).toHaveAttribute('data-gate', 'conflict');
  await expect(spage.getByTestId('firmware-status')).toHaveAttribute('data-status', '2');
  let kinds = state.serialTraffic.map((e) => e.kind);
  expect(kinds).toContain('GET_INFO');
  expect(kinds).not.toContain('START');
  expect(kinds).not.toContain('START_PROFILE');
  expect(kinds).not.toContain('GET_PROFILE_STATUS');
  expect(kinds).not.toContain('STOP');
  const refresh = spage.getByTestId('diag-refresh');
  if (await refresh.isEnabled().catch(() => false)) await refresh.click();
  await spage.waitForTimeout(700);
  state = await readV11(spage);
  expect(state.boards[0]!.profileStatus).toBeNull();
  expect(state.serialTraffic.some((e) => e.kind === 'GET_PROFILE_STATUS')).toBe(false);
  expect(state.serialTraffic.some((e) => e.kind === 'START' || e.kind === 'START_PROFILE')).toBe(false);

  await expect(spage.getByTestId('stop-board')).toBeVisible();
  await spage.getByTestId('stop-board').click();
  state = await waitV11(spage, (s) => s.serialTraffic.some((e) => e.kind === 'STOP'), 8_000);
  const stops = state.serialTraffic.filter((e) => e.kind === 'STOP');
  expect(stops.length).toBe(1);
  expect(stops[0]!.sid).toBe(0); // safe STOP with no session
  expect(state.serialTraffic.some((e) => e.kind === 'START' || e.kind === 'START_PROFILE' || e.kind === 'GET_PROFILE_STATUS')).toBe(false);
  expect(state.boards[0]!.state).toBe('rejected');
  expect(state.boards[0]!.framesReceived).toBe(0);
  await expect(spage.getByTestId('start-acq')).toBeDisabled();
  await spage.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-21-serial-conflict-safe-stop.png' });
  evidence.serialConflict = { kinds: state.serialTraffic.map((e) => e.kind), stopSid: stops[0]!.sid, state: state.boards[0]!.state };
  await sctx.close();

  expect(errors).toEqual([]);
  writeV11Evidence('r8-29-identity-gating-summary.json', { ...evidence, errors });
});

test('V1.1 dual-port merge (USB1 + UART), idle-only control switch, UART profile table and conflicting second port rejection', async ({ page }) => {
  test.setTimeout(240_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page, { serialMode: 'v11h743' });
  let state = await connectSerialOk(page);
  await bindS04(page);
  state = await readV11(page);
  let board = state.boards[0]!;
  expect(board.sourceKind).toBe('serial');
  expect(board.info!.identity).toMatchObject({ target: 2, observed: 2, status: 1, layoutId: 1 });
  expect(board.info!.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
  expect(board.strategy).toBe('precision');
  expect(board.profileId).toBe(4);
  expect(board.rateText).toBe('100');
  expect(board.interfaces.map((i) => i.role)).toEqual([1]);
  const boardId = board.id;

  await startV11(page, 15);
  state = await waitV11(page, (s) => { const b = s.boards[0]!; return Boolean(b.session && b.session.profileId === 4 && b.framesReceived >= 15); }, 15_000);
  board = state.boards[0]!;
  const sidUsb = board.session!.sid;
  expect(state.serialTraffic.filter((e) => e.kind === 'START_PROFILE').length).toBe(1);
  expect(state.serialTraffic.some((e) => e.kind === 'START')).toBe(false);
  await waitV11(page, (s) => s.serialTraffic.some((e) => e.kind === 'PING' && e.sid === sidUsb), 8_000);

  // Attach USB2 of the same physical V1.1 board while acquiring: merge, keep the USB1 session/sid, no second START/PING/STOP.
  await (await import('./v11-helpers')).setSerialModeV11(page, 'v11h743usb2');
  await serialConnectV11(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  state = await waitV11(page, (s) => s.boards.length === 1 && s.boards[0]!.interfaces.length === 2, 12_000);
  board = state.boards[0]!;
  expect(board.id).toBe(boardId);
  expect(board.state).toBe('acquiring');
  expect(board.session?.sid).toBe(sidUsb);
  expect(board.role).toBe(1);
  expect(board.interfaces.map((i) => i.role)).toEqual([1, 2]);
  expect(board.interfaces.find((i) => i.role === 1)!.active).toBe(true);
  expect(state.serialAttempts.length).toBe(2);
  const tempAttempt = state.serialAttempts.find((a: any) => a.kind === 'temp' || a.attempt > 1)!;
  expect(tempAttempt).toBeTruthy();
  const tempKinds = state.serialTraffic.filter((e) => e.attempt === tempAttempt.attempt).map((e) => e.kind);
  expect(tempKinds).toContain('GET_INFO');
  for (const forbidden of ['START', 'START_PROFILE', 'STOP', 'PING', 'GET_PROFILE_STATUS']) expect(tempKinds).not.toContain(forbidden);
  const ping1 = state.serialTraffic.filter((e) => e.kind === 'PING');
  expect(ping1.length).toBeGreaterThan(0);
  expect(ping1.every((e) => e.attempt === 1 && e.sid === sidUsb)).toBe(true);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-22-v11-dual-port-merged.png' });
  evidence.merged = { boardId, sidUsb, tempAttempt: tempAttempt.attempt, tempKinds, interfaces: board.interfaces };

  // Stop on USB1 (STOP carries the session sid), then explicit idle-only switch to USB2/UART.
  await page.getByTestId('stop-board').click();
  state = await waitV11(page, (s) => s.boards[0]!.state === 'idle' && s.serialTraffic.some((e) => e.kind === 'STOP'), 10_000);
  const stopUsb = state.serialTraffic.find((e) => e.kind === 'STOP')!;
  expect(stopUsb.sid).toBe(sidUsb);
  const trafficBeforeSwitch = state.serialTraffic.length;

  await page.getByTestId('role-select').selectOption('2');
  await expect(page.getByTestId('serial-switch-dialog')).toBeVisible({ timeout: 6_000 });
  await page.getByTestId('serial-switch-confirm').click();
  await expect(page.getByTestId('serial-switch-dialog')).toHaveCount(0, { timeout: 12_000 });
  state = await waitV11(page, (s) => {
    const b = s.boards[0]!;
    return b.role === 2 && b.info?.role === 2 && b.state === 'idle' && b.profileEntries.length === 1 && b.profileId === 1;
  }, 15_000);
  board = state.boards[0]!;
  expect(board.info!.profileTable!.entries.map((e) => e.id)).toEqual([1]);
  expect(board.profileEntries.map((e) => e.id)).toEqual([1]);
  expect(board.strategy).toBe('precision');
  expect(board.profileId).toBe(1);
  expect(board.rateText).toBe('10');
  expect(board.interfaces.find((i) => i.role === 2)!.active).toBe(true);
  expect(board.interfaces.find((i) => i.role === 1)!.active).toBe(false);
  const switchAttempts = state.serialAttempts.filter((a: any) => a.role === 2 && a.attempt > tempAttempt.attempt);
  expect(switchAttempts.length).toBeGreaterThanOrEqual(1);
  const switchAttempt = Math.max(...switchAttempts.map((a) => a.attempt));
  const afterSwitch = state.serialTraffic.slice(trafficBeforeSwitch);
  for (const forbidden of ['STOP', 'START', 'START_PROFILE', 'PING']) expect(afterSwitch.filter((e) => e.kind === forbidden).length).toBe(0);
  await expect(page.getByTestId('profile-select')).toHaveValue('1');
  const uartHint = (await page.getByTestId('profile-hint').innerText()).replace(/\s+/g, ' ');
  for (const token of ['N=32', '回报 10 Hz', '采集跨度 63.92 ms', '10 Hz × 32 为静态测量']) expect(uartHint).toContain(token);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-23-v11-uart-usb2-idle.png' });

  // Start on USB2: START_PROFILE id1 (10 Hz x32) on the new attempt only; old USB1 attempt gets no more traffic.
  const attempt1TrafficBefore = state.serialTraffic.filter((e) => e.attempt === 1).length;
  await startV11(page, 6);
  state = await waitV11(page, (s) => {
    const b = s.boards[0]!;
    return b.state === 'acquiring' && Boolean(b.session && b.session.profileId === 1 && b.session.actualMhz === 10000);
  }, 15_000);
  board = state.boards[0]!;
  const sidUart = board.session!.sid;
  expect(sidUart).not.toBe(sidUsb);
  expect(board.session).toMatchObject({ profileId: 1, profileN: 32, actualMhz: 10000, strategy: 'precision', polarity: 'bipolar' });
  const uartNewTraffic = state.serialTraffic.filter((e) => e.attempt === switchAttempt);
  expect(uartNewTraffic.filter((e) => e.kind === 'START' || e.kind === 'START_PROFILE').length).toBe(1);
  expect(uartNewTraffic.some((e) => e.kind === 'START_PROFILE')).toBe(true);
  expect(uartNewTraffic.filter((e) => e.kind === 'START').length).toBe(0);
  expect(state.serialTraffic.filter((e) => e.attempt === 1).length).toBe(attempt1TrafficBefore);
  await waitV11(page, (s) => s.serialTraffic.some((e) => e.kind === 'PING' && e.sid === sidUart && e.attempt === switchAttempt), 8_000);
  await refreshDiag(page, boardId);
  state = await waitV11(page, (s) => { const ps = s.boards[0]!.profileStatus; return Boolean(ps && ps.id === 1 && ps.n === 32 && ps.actualMhz === 10000); }, 10_000);
  expect(state.boards[0]!.profileStatus!.matricesTotal).toBeGreaterThanOrEqual(32);
  await expect(page.getByTestId('diag-profile-id')).toHaveAttribute('data-value', '1');
  await expect(page.getByTestId('diag-profile-n')).toHaveAttribute('data-value', '32');
  await expect(page.getByTestId('diag-profile-mhz')).toHaveAttribute('data-value', '10000');
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-24-v11-uart-10hz-x32-acquiring.png' });
  const framesUart = state.boards[0]!.framesReceived;
  await page.waitForTimeout(1000);
  state = await readV11(page);
  expect(state.boards[0]!.framesReceived - framesUart).toBeLessThan(25); // really ~10 Hz, not 100 Hz
  evidence.uart = { sidUart, switchAttempt, session: board.session, profileStatus: state.boards[0]!.profileStatus, framesUart };

  await page.getByTestId('stop-board').click();
  await waitV11(page, (s) => s.boards[0]!.state === 'idle' && s.serialTraffic.some((e) => e.kind === 'STOP' && e.attempt === switchAttempt), 10_000);

  // Switch back to USB1 idle: no auto START, USB profile table restored.
  await page.getByTestId('role-select').selectOption('1');
  await expect(page.getByTestId('serial-switch-dialog')).toBeVisible({ timeout: 6_000 });
  await page.getByTestId('serial-switch-confirm').click();
  await expect(page.getByTestId('serial-switch-dialog')).toHaveCount(0, { timeout: 12_000 });
  state = await waitV11(page, (s) => {
    const b = s.boards[0]!;
    return b.role === 1 && b.info?.role === 1 && b.state === 'idle' && b.profileEntries.length === 7 && b.profileId === 4;
  }, 15_000);
  expect(state.boards[0]!.rateText).toBe('100');
  expect(state.boards[0]!.sim ?? null).toBeNull(); // serial board

  // Confirm the original board really switched back to USB1 (chip text carries the active marker).
  const originalAfterSwitch = state.boards[0]!;
  expect(originalAfterSwitch.role).toBe(1);
  expect(originalAfterSwitch.interfaces.find((i) => i.role === 1)!.active).toBe(true);
  expect(originalAfterSwitch.interfaces.find((i) => i.role === 2)!.active).toBe(false);
  await expect(page.getByTestId('interface-chip-1')).toContainText('当前');
  await expect(page.getByTestId('interface-chip-2')).not.toContainText('当前');
  const trafficBeforeConflict = state.serialTraffic.length;

  // A second port with a conflicting V1.1 identity (different UID, target2/observed1/status2) is not a same-UID second
  // controller: existing safety semantics keep it as an independent read-only diagnostics board (start blocked, no
  // recommendation, STOP allowed) while the original board and its USB1 control stay untouched. Same-UID second-controller
  // rejection is covered by 14-serial-single-control (R7).
  await (await import('./v11-helpers')).setSerialModeV11(page, 'v11conflict');
  await serialConnectV11(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  state = await waitV11(page, (s) => s.boards.length === 2 && s.boards.some((b) => b.id !== boardId && b.state === 'rejected'), 20_000);
  await dismissPrompts(page, 'cancel', 700);
  const conflictBoard = state.boards.find((b) => b.id !== boardId)!;
  expect(conflictBoard.state).toBe('rejected');
  expect(conflictBoard.admissionOk).toBe(false);
  expect(conflictBoard.admissionStatus).toBe('identity_conflict');
  expect(conflictBoard.info!.identity).toMatchObject({ target: 2, observed: 1, status: 2 });
  expect(conflictBoard.canUseProfiles).toBe(false);
  await expect(page.getByTestId('serial-error')).toHaveCount(0);
  expect(await page.getByTestId('serial-dialog').count()).toBe(0);
  const original = state.boards.find((b) => b.id === boardId)!;
  expect(original.state).toBe('idle');
  expect(original.role).toBe(1);
  expect(original.interfaces.map((i) => i.role)).toEqual([1, 2]);
  expect(original.interfaces.find((i) => i.role === 1)!.active).toBe(true);
  expect(original.interfaces.find((i) => i.role === 2)!.active).toBe(false);
  // The new conflict board is the active/selected board: read-only, reason shown, no start, firmware not recommended.
  await expect(page.getByTestId('start-block-reason')).toContainText('身份冲突');
  await expect(page.getByTestId('start-acq')).toBeDisabled();
  await expect(page.getByTestId('firmware-status')).toHaveAttribute('data-status', '2');
  await expect(page.getByTestId('firmware-recommendation')).toHaveAttribute('data-match', 'false');
  await expect(page.getByTestId('firmware-recommendation')).toContainText('回桌面核验');
  await expect(page.getByTestId('diag-identity')).toHaveAttribute('data-gate', 'conflict');
  const conflictTraffic = state.serialTraffic.slice(trafficBeforeConflict);
  expect(conflictTraffic.some((e) => e.kind === 'GET_INFO')).toBe(true);
  for (const forbidden of ['START', 'START_PROFILE', 'STOP', 'PING', 'GET_PROFILE_STATUS']) expect(conflictTraffic.filter((e) => e.kind === forbidden).length).toBe(0);
  await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/r8-29-25-v11-conflict-diagnostic-board.png' });
  evidence.conflict = { boards: state.boards.length, conflictBoardId: conflictBoard.id, conflictState: conflictBoard.state, conflictIdentity: conflictBoard.info!.identity, conflictKinds: conflictTraffic.map((e) => e.kind), originalState: original.state, originalRole: original.role, originalUsb1Active: true, originalUsb2Active: false };

  // STOP remains available on the rejected conflict board; it stays read-only and the original board is untouched.
  await expect(page.getByTestId('stop-board')).toBeVisible();
  await page.getByTestId('stop-board').click();
  await page.waitForTimeout(700);
  state = await readV11(page);
  expect(state.boards.find((b) => b.id === conflictBoard.id)!.state).toBe('rejected');
  expect(state.boards.find((b) => b.id === boardId)!.state).toBe('idle');
  expect(state.boards.find((b) => b.id === boardId)!.interfaces.find((i) => i.role === 1)!.active).toBe(true);
  evidence.conflictStop = { conflictState: state.boards.find((b) => b.id === conflictBoard.id)!.state, originalState: state.boards.find((b) => b.id === boardId)!.state, kinds: state.serialTraffic.slice(trafficBeforeConflict).map((e) => e.kind) };

  expect(errors).toEqual([]);
  writeV11Evidence('r8-29-dual-port-summary.json', { ...evidence, errors });
});
