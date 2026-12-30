// Round-2 serial single control: same full-UID merge, duplicate-role/identity-conflict rejection,
// different-UID parallel sessions, idle-only control switching and real wire-traffic evidence.
import { test, expect } from '@playwright/test';
import {
  addL1, dismissConnectPrompt, expectToast, openApp, readDebug, screenshot, skipTutorial, startAcq,
  stopBoard, unplugSerial, waitFor, writeEvidence
} from './helpers';

const SENSOR_S04 = '44444444-4444-4444-8444-444444444444';

async function setSerialMode(page: any, mode: string): Promise<void> {
  await page.evaluate((m: string) => { (window as unknown as { __ARRAYREADER_TEST__: Record<string, unknown> }).__ARRAYREADER_TEST__.serialMode = m; }, mode);
}

async function serialConnect(page: any): Promise<void> {
  await page.getByTestId('connect-device').click();
  await expect(page.getByTestId('serial-dialog')).toBeVisible();
  await page.getByTestId('serial-connect').click();
}

async function attemptKinds(state: any, attempt: number): Promise<string[]> {
  return state.serialTraffic.filter((e: any) => e.attempt === attempt).map((e: any) => e.kind);
}

test('ok + usb2 merge into one board: no second START/STOP/PING, sid kept, idle-only explicit switch', async ({ page }) => {
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page, { serialMode: 'ok' });
  await skipTutorial(page);
  await serialConnect(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 15_000);
  await dismissConnectPrompt(page, 'cancel');
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 15, 12_000);
  let state = await waitFor(page, (s) => s.serialTraffic.some((e) => e.kind === 'PING' && e.sid === s.boards[0]!.sid), 8_000);
  const sid1 = state.boards[0]!.sid!;
  const boardId = state.boards[0]!.id;
  expect(state.boards[0]!.interfaces.map((i) => i.role)).toEqual([1]);
  await expect(page.getByTestId('board-interfaces-' + boardId)).toContainText('USB1');
  await expect(page.getByTestId('board-interfaces-' + boardId)).not.toContainText('USB2');

  // --- Attach USB2 of the same board while acquiring: merge, keep the existing control/session ---
  await setSerialMode(page, 'usb2');
  await serialConnect(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  state = await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.interfaces.length === 2, 12_000);
  expect(state.boards[0]!.id).toBe(boardId);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.sid).toBe(sid1);
  expect(state.boards[0]!.role).toBe(1);
  expect(state.boards[0]!.interfaces.map((i) => i.role)).toEqual([1, 2]);
  expect(state.serialAttempts.length).toBe(2);
  const tempAttempt = state.serialAttempts.find((a) => a.kind === 'temp')!;
  expect(tempAttempt).toBeTruthy();
  expect(tempAttempt.boardId).toBe(boardId);
  expect(tempAttempt.role).toBe(2);
  const tempKinds = await attemptKinds(state, tempAttempt.attempt);
  expect(tempKinds).toContain('GET_INFO');
  expect(tempKinds).not.toContain('START');
  expect(tempKinds).not.toContain('STOP');
  expect(tempKinds).not.toContain('PING');
  // PING traffic continues only on the original USB1 attempt with the original sid.
  const ping1 = state.serialTraffic.filter((e) => e.kind === 'PING');
  expect(ping1.length).toBeGreaterThan(0);
  expect(ping1.every((e) => e.attempt === 1 && e.sid === sid1)).toBe(true);
  // USB2 fake port was released (closed, never started).
  const usb2Fake = state.serialFake.filter((f: any) => f.role === 2);
  expect(usb2Fake.length).toBeGreaterThanOrEqual(1);
  expect(usb2Fake[0]!.opened).toBe(false);
  expect(usb2Fake[0]!.startCount).toBe(0);
  await expect(page.getByTestId('board-interfaces-' + boardId)).toContainText('USB2');
  await expect(page.getByTestId('board-interfaces-' + boardId)).toContainText('当前');
  await screenshot(page, 'r2-serial-merged-acquiring');

  // --- Duplicate same role (second ok, role 1): rejected, temporary resources released, old session untouched ---
  await setSerialMode(page, 'ok');
  await serialConnect(page);
  await expect(page.getByTestId('serial-error')).toContainText('拒绝第二个控制器', { timeout: 10_000 });
  await expect(page.getByTestId('serial-error')).toContainText('USB1');
  await expect(page.getByTestId('serial-dialog')).toBeVisible();
  state = await readDebug(page);
  expect(state.boards.length).toBe(1);
  expect(state.boards[0]!.sid).toBe(sid1);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.interfaces.map((i) => i.role)).toEqual([1, 2]);
  const dupAttempt = state.serialAttempts[state.serialAttempts.length - 1]!;
  const dupKinds = await attemptKinds(state, dupAttempt.attempt);
  expect(dupKinds).not.toContain('START');
  expect(dupKinds).not.toContain('STOP');
  expect(dupKinds).not.toContain('PING');
  const dupFake = state.serialFake.filter((f: any) => f.mode === 'ok');
  expect(dupFake[dupFake.length - 1]!.opened).toBe(false);
  expect(dupFake[dupFake.length - 1]!.startCount).toBe(0);
  await screenshot(page, 'r2-serial-duplicate-role-rejected');
  await page.getByTestId('serial-cancel').click();

  // --- Identity conflict (same full UID, hw V2-mini, role 2): rejected before merging, old session untouched ---
  await setSerialMode(page, 'conflict');
  await serialConnect(page);
  await expect(page.getByTestId('serial-error')).toContainText('身份矛盾', { timeout: 10_000 });
  await expect(page.getByTestId('serial-error')).toContainText('V2-mini');
  state = await readDebug(page);
  expect(state.boards.length).toBe(1);
  expect(state.boards[0]!.sid).toBe(sid1);
  expect(state.boards[0]!.state).toBe('acquiring');
  expect(state.boards[0]!.interfaces.map((i) => i.role)).toEqual([1, 2]);
  const conflictAttempt = state.serialAttempts[state.serialAttempts.length - 1]!;
  const conflictKinds = await attemptKinds(state, conflictAttempt.attempt);
  expect(conflictKinds).not.toContain('START');
  expect(conflictKinds).not.toContain('STOP');
  expect(conflictKinds).not.toContain('PING');
  await screenshot(page, 'r2-serial-identity-conflict-rejected');
  await page.getByTestId('serial-cancel').click();

  // --- Control switch blocked while acquiring (explicit chip click): no dialog, no STOP ---
  const stopsBeforeBusy = state.serialTraffic.filter((e) => e.kind === 'STOP').length;
  await page.getByTestId('interface-chip-2').click();
  await expectToast(page, '采集中不能切换控制端口');
  await expect(page.getByTestId('serial-switch-dialog')).toHaveCount(0);
  state = await readDebug(page);
  expect(state.boards[0]!.sid).toBe(sid1);
  expect(state.boards[0]!.role).toBe(1);
  expect(state.serialTraffic.filter((e) => e.kind === 'STOP').length).toBe(stopsBeforeBusy);

  // --- Stop: the actual STOP carries the session sid on USB1 ---
  await stopBoard(page);
  state = await waitFor(page, (s) => s.boards[0]!.state === 'idle' && s.serialTraffic.some((e) => e.kind === 'STOP'), 10_000);
  const stopEntry = state.serialTraffic.find((e) => e.kind === 'STOP')!;
  expect(stopEntry.attempt).toBe(1);
  expect(stopEntry.sid).toBe(sid1);
  const trafficBeforeSwitch = state.serialTraffic.length;
  const stopsBeforeSwitch = state.serialTraffic.filter((e) => e.kind === 'STOP').length;

  // --- Explicit idle switch USB1 -> USB2: confirmation dialog, fresh transport, no STOP, no auto START ---
  await page.getByTestId('role-select').selectOption('2');
  await expect(page.getByTestId('serial-switch-dialog')).toBeVisible({ timeout: 5_000 });
  await page.getByTestId('serial-switch-confirm').click();
  await expect(page.getByTestId('serial-switch-dialog')).toHaveCount(0, { timeout: 10_000 });
  state = await waitFor(page, (s) => s.boards[0]!.state === 'idle' && s.boards[0]!.role === 2, 10_000);
  expect(state.boards[0]!.rateText).toBe('10');
  expect(state.boards[0]!.interfaces.find((i) => i.role === 2)!.active).toBe(true);
  expect(state.boards[0]!.interfaces.find((i) => i.role === 1)!.active).toBe(false);
  const afterSwitch = state.serialTraffic.slice(trafficBeforeSwitch);
  expect(afterSwitch.filter((e) => e.kind === 'STOP').length).toBe(0);
  expect(afterSwitch.filter((e) => e.kind === 'START').length).toBe(0);
  expect(afterSwitch.filter((e) => e.kind === 'PING').length).toBe(0);
  expect(state.serialTraffic.filter((e) => e.kind === 'STOP').length).toBe(stopsBeforeSwitch);
  expect(state.boards[0]!.framesReceived).toBe(0);
  await page.waitForTimeout(500);
  state = await readDebug(page);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.framesReceived).toBe(0);
  await screenshot(page, 'r2-serial-switched-usb2-idle');

  // --- Next START uses USB2 only; old USB1 attempt gets no further PING/START/STOP ---
  const switchAttempt = state.serialAttempts[state.serialAttempts.length - 1]!.attempt;
  const attempt1Pings = state.serialTraffic.filter((e) => e.attempt === 1 && e.kind === 'PING').length;
  await startAcq(page);
  state = await waitFor(page, (s) => s.boards[0]!.state === 'acquiring' && s.serialTraffic.some((e) => e.attempt === switchAttempt && e.kind === 'PING'), 10_000);
  const sid2 = state.boards[0]!.sid!;
  expect(sid2).not.toBe(sid1);
  const newTraffic = state.serialTraffic.filter((e) => e.attempt === switchAttempt);
  expect(newTraffic.filter((e) => e.kind === 'START').length).toBe(1);
  expect(newTraffic.some((e) => e.kind === 'PING' && e.sid === sid2)).toBe(true);
  expect(state.serialTraffic.filter((e) => e.attempt === 1 && e.kind === 'PING').length).toBe(attempt1Pings);
  expect(state.boards[0]!.interfaces.find((i) => i.role === 2)!.active).toBe(true);
  await stopBoard(page);
  state = await waitFor(page, (s) => s.boards[0]!.state === 'idle' && s.serialTraffic.some((e) => e.kind === 'STOP' && e.attempt === switchAttempt), 10_000);
  const stop2 = state.serialTraffic.find((e) => e.kind === 'STOP' && e.attempt === switchAttempt)!;
  expect(stop2.sid).toBe(sid2);

  // --- Switch back USB2 -> USB1 while idle: no STOP, no auto START ---
  const trafficBeforeBack = state.serialTraffic.length;
  await page.getByTestId('interface-chip-1').click();
  await expect(page.getByTestId('serial-switch-dialog')).toBeVisible({ timeout: 5_000 });
  await page.getByTestId('serial-switch-confirm').click();
  await expect(page.getByTestId('serial-switch-dialog')).toHaveCount(0, { timeout: 10_000 });
  state = await waitFor(page, (s) => s.boards[0]!.state === 'idle' && s.boards[0]!.role === 1, 10_000);
  expect(state.boards[0]!.rateText).toBe('123.456');
  const backTraffic = state.serialTraffic.slice(trafficBeforeBack);
  expect(backTraffic.filter((e) => e.kind === 'STOP').length).toBe(0);
  expect(backTraffic.filter((e) => e.kind === 'START').length).toBe(0);
  expect(backTraffic.filter((e) => e.kind === 'PING').length).toBe(0);
  expect(state.boards[0]!.framesReceived).toBe(0);
  await screenshot(page, 'r2-serial-switched-back-usb1-idle');

  expect(errors).toEqual([]);
  writeEvidence('serial-single-control-summary.json', {
    boardId, sid1, sid2, tempAttempt: tempAttempt.attempt, dupAttempt: dupAttempt.attempt,
    conflictAttempt: conflictAttempt.attempt, switchAttempt,
    mergeTrafficKinds: tempKinds, duplicateTrafficKinds: dupKinds, conflictTrafficKinds: conflictKinds,
    stopUsb1Sid: stopEntry.sid, stopUsb2Sid: stop2.sid, errors
  });
});

test('different full UIDs run in parallel; sim-vs-serial same identity and untrusted fixed install are handled', async ({ page }) => {
  test.setTimeout(200_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page, { serialMode: 'ok' });
  await skipTutorial(page);
  await serialConnect(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 15_000);
  await dismissConnectPrompt(page, 'cancel');
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await startAcq(page);
  await waitFor(page, (s) => s.boards[0]!.framesReceived >= 6, 10_000);

  // Connect a different full UID (L1-B): separate board, parallel control allowed.
  await setSerialMode(page, 'ok_b');
  await serialConnect(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  let state = await waitFor(page, (s) => s.boards.length === 2 && s.boards[1]!.state === 'idle', 15_000);
  expect(state.boards[0]!.identityKey).toBe('serial:1:C0FB1D072A25054F743E6E57');
  expect(state.boards[1]!.identityKey).toBe('serial:1:ADADC6165632461B55AA52F7');
  expect(state.boards[1]!.physicalKey).not.toBe(state.boards[0]!.physicalKey);
  expect(state.boards[0]!.state).toBe('acquiring');
  await dismissConnectPrompt(page, 'cancel');
  // Select the second board and bind/start it independently.
  await page.getByTestId('board-card-' + state.boards[1]!.id).click();
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await startAcq(page);
  state = await waitFor(page, (s) => s.boards.length === 2 && s.boards.every((b) => b.state === 'acquiring'), 12_000);
  const sidA = state.boards[0]!.sid!;
  const sidB = state.boards[1]!.sid!;
  expect(sidA).not.toBe(sidB);
  await waitFor(page, (s) => s.serialTraffic.filter((e) => e.kind === 'PING' && e.sid === sidB).length > 0, 10_000);
  state = await readDebug(page);
  const startAttempts = new Set(state.serialTraffic.filter((e) => e.kind === 'START').map((e) => e.attempt));
  expect(startAttempts.size).toBe(2);
  expect(state.serialTraffic.some((e) => e.kind === 'PING' && e.sid === sidA)).toBe(true);
  expect(state.serialTraffic.some((e) => e.kind === 'PING' && e.sid === sidB)).toBe(true);
  await expect(page.getByTestId('board-card-' + state.boards[0]!.id)).toContainText('L1 V1-mini #6E57');
  await expect(page.getByTestId('board-card-' + state.boards[1]!.id)).toContainText('L1 V1-mini #52F7');
  await screenshot(page, 'r2-serial-different-uid-parallel');
  await stopBoard(page);
  await page.getByTestId('board-card-' + state.boards[0]!.id).click();
  await stopBoard(page);

  // --- Same physical identity as simulator: reject serial candidate; original simulator untouched ---
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await addL1(page); // sim L1-A, onboarding cancelled
  await setSerialMode(page, 'ok');
  await serialConnect(page);
  await expect(page.getByTestId('serial-error')).toContainText('不能把真实串口与模拟板当作两个控制器', { timeout: 10_000 });
  state = await readDebug(page);
  expect(state.boards.length).toBe(1);
  expect(state.boards[0]!.sourceKind).toBe('sim');
  expect(state.boards[0]!.state).toBe('idle');
  await page.getByTestId('serial-cancel').click();

  // --- Invalid / all-zero UID over the wire is refused by INFO validation before any control or fixed state ---
  await setSerialMode(page, 'untrusted');
  await serialConnect(page);
  await expect(page.getByTestId('serial-error')).toContainText('invalid UID', { timeout: 10_000 });
  let bad = await readDebug(page);
  // The existing simulator board is untouched; the invalid-UID candidate is released and never becomes a board.
  expect(bad.boards.length).toBe(1);
  expect(bad.boards[0]!.sourceKind).toBe('sim');
  expect(bad.fixedBindings.length).toBe(0);
  expect(bad.serialFake.filter((f: any) => f.mode === 'untrusted').every((f: any) => f.opened === false)).toBe(true);
  await page.getByTestId('serial-cancel').click();

  // --- Defensive rule: a connected board whose identity lacks the full UID cannot enable fixed install ---
  await page.reload({ waitUntil: 'domcontentloaded' });
  await expect(page.getByTestId('welcome-page')).toBeVisible({ timeout: 15_000 });
  await setSerialMode(page, 'ok');
  await serialConnect(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 15_000);
  await dismissConnectPrompt(page, 'cancel');
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  state = await readDebug(page);
  const serialBoardId = state.boards[0]!.id;
  await page.evaluate((id) => {
    const d = (window as unknown as { __ARRAYREADER_DEBUG__: Record<string, any> }).__ARRAYREADER_DEBUG__;
    const b = d.boards.find((x: any) => x.id === id);
    b.info.uidHex = '1234';
    b.info.uidShort = '1234';
    b.trustedIdentity = false;
  }, serialBoardId);
  await expect(page.getByTestId('fixed-untrusted')).toBeVisible();
  await expect(page.getByTestId('fixed-toggle')).toBeDisabled();
  await expect(page.getByTestId('fixed-toggle')).not.toBeChecked();
  state = await readDebug(page);
  expect(state.boards[0]!.trustedIdentity).toBe(false);
  expect(state.boards[0]!.fixedInstall).toBe(false);
  expect(state.fixedBindings.length).toBe(0);
  await screenshot(page, 'r2-serial-untrusted-fixed-disabled');
  await stopBoard(page);

  expect(errors).toEqual([]);
  writeEvidence('serial-parallel-untrusted-summary.json', { parallelSids: [sidA, sidB], simConflict: true, invalidUidRejected: true, untrustedFixedDisabled: true, errors });
});

test('serial unplug: session_lost without STOP; fresh reconnect on stored port; no auto START', async ({ page }) => {
  test.setTimeout(180_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page, { serialMode: 'ok' });
  await skipTutorial(page);
  await serialConnect(page);
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 15_000);
  await dismissConnectPrompt(page, 'cancel');
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await startAcq(page);
  let state = await waitFor(page, (s) => s.boards[0]!.framesReceived >= 12, 12_000);
  const sid1 = state.boards[0]!.sid!;
  const stopsBefore = state.serialTraffic.filter((e) => e.kind === 'STOP').length;

  // Simulate an abrupt cable unplug: the port stream errors; runtime must enter session_lost and send no STOP.
  const unplugged = await unplugSerial(page, 1, 'ok');
  expect(unplugged).toBe(1);
  await expect(page.getByTestId('lost-dialog')).toBeVisible({ timeout: 10_000 });
  state = await waitFor(page, (s) => s.boards[0]!.state === 'session_lost', 10_000);
  expect(state.boards[0]!.state).toBe('session_lost');
  expect(state.serialTraffic.filter((e) => e.kind === 'STOP').length).toBe(stopsBefore);
  expect(state.boards[0]!.bindingSensor).toBe(SENSOR_S04);
  await screenshot(page, 'r2-serial-unplug-session-lost');

  // Reconnect from the lost dialog: fresh transport on the stored port, binding retained, idle, no auto START.
  const beforeReconnect = state.serialTraffic.length;
  await page.getByTestId('lost-dialog').getByTestId('lost-reconnect').click();
  state = await waitFor(page, (s) => s.boards[0]!.state === 'idle', 15_000);
  await expect(page.getByTestId('lost-dialog')).toHaveCount(0);
  await page.waitForTimeout(500);
  state = await readDebug(page);
  expect(state.boards[0]!.state).toBe('idle');
  expect(state.boards[0]!.bindingSensor).toBe(SENSOR_S04);
  expect(state.boards[0]!.framesReceived).toBe(0);
  expect(state.boards[0]!.sim).toBeNull();
  const reconnectTraffic = state.serialTraffic.slice(beforeReconnect);
  expect(reconnectTraffic.filter((e) => e.kind === 'STOP').length).toBe(0);
  expect(reconnectTraffic.filter((e) => e.kind === 'START').length).toBe(0);
  expect(reconnectTraffic.filter((e) => e.kind === 'PING').length).toBe(0);
  expect(state.serialTraffic.filter((e) => e.kind === 'STOP').length).toBe(stopsBefore);
  await expect(page.getByTestId('onboarding-dialog')).toHaveCount(0);
  await expect(page.getByTestId('reconnect-dialog')).toHaveCount(0);
  await screenshot(page, 'r2-serial-reconnected-idle');

  // Manual START after reconnect works with the retained S04 mapping.
  await startAcq(page);
  state = await waitFor(page, (s) => s.boards[0]!.framesReceived >= 8, 12_000);
  expect(state.boards[0]!.sid).not.toBe(sid1);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81', { timeout: 10_000 });
  await stopBoard(page);

  expect(errors).toEqual([]);
  writeEvidence('serial-unplug-reconnect-summary.json', { sid1, stoppedWithoutStop: true, reconnectedIdle: true, reconnectTrafficKinds: reconnectTraffic.map((e) => e.kind), errors });
});
