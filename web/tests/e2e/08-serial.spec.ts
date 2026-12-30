// Web Serial stand-in (test hook, never touches real ports): cancel/deny/busy/driver messages, spoof/unknown admission refusal,
// then full USB1 and USB2 sessions with acquisition, recording and a real 86-column CSV download.
// 串口替身仅通过测试钩子启用；真实端口授权、驱动与吞吐未在本机验证。
import { test, expect, type Browser, type Page } from '@playwright/test';
import fs from 'node:fs';
import {
  SENSOR_S04, dismissConnectPrompt, downloadByClick, openApp, parseCsvFile, readDebug, saveDownload, screenshot, skipTutorial, startAcq, stopBoard, waitFor, writeEvidence
} from './helpers';

async function serialContext(browser: Browser, mode: string): Promise<Page> {
  const context = await browser.newContext({ viewport: { width: 1440, height: 850 }, locale: 'zh-CN', timezoneId: 'Asia/Shanghai', acceptDownloads: true });
  const page = await context.newPage();
  await openApp(page, { serialMode: mode });
  await skipTutorial(page);
  return page;
}

test('serial stand-in errors and admission refusals', async ({ browser }) => {
  test.setTimeout(120_000);
  const expected: Record<string, string> = {
    cancel: '已取消串口选择',
    deny: '串口访问被拒绝',
    busy: '端口被占用或无法打开',
    driver: '无法打开端口'
  };
  const evidence: Record<string, unknown> = {};
  for (const [mode, text] of Object.entries(expected)) {
    const page = await serialContext(browser, mode);
    await page.getByTestId('connect-device').click();
    await expect(page.getByTestId('serial-dialog')).toBeVisible();
    await expect(page.getByTestId('serial-dialog')).toContainText('仅 USB2');
    await page.getByTestId('serial-connect').click();
    await expect(page.getByTestId('serial-error')).toContainText(text, { timeout: 10_000 });
    await expect(page.getByTestId('serial-dialog')).toBeVisible();
    const state = await readDebug(page);
    expect(state.boards.length).toBe(0);
    await page.screenshot({ path: (await import('./helpers')).SCREENSHOT_DIR + '/serial-error-' + mode + '.png' });
    evidence[mode] = (await page.getByTestId('serial-error').innerText()).trim();
    await page.getByTestId('serial-cancel').click();
    await expect(page.getByTestId('serial-dialog')).toHaveCount(0);
    await page.context().close();
  }

  // Spoofed simulator model over "serial": read-only diagnostics, control refused, never START.
  for (const [mode, expectText, expectState] of [['spoof', '串口设备自称模拟板型号', 'rejected'], ['unknown', '无法控制此设备：未知板型', 'rejected']] as const) {
    const page = await serialContext(browser, mode);
    await page.getByTestId('connect-device').click();
    await expect(page.getByTestId('serial-dialog')).toBeVisible();
    await page.getByTestId('serial-connect').click();
    await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
    await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
    const state = await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.state === expectState, 12_000);
    expect(state.boards[0]!.sourceKind).toBe('serial');
    await expect(page.getByTestId('status-source')).toContainText('实板');
    await expect(page.locator('body')).toContainText(expectText);
    await expect(page.getByTestId('start-acq')).toBeDisabled();
    await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'rejected');
    await screenshot(page, 'serial-' + mode + '-rejected');
    evidence[mode] = { state: state.boards[0]!.state, warningVisible: true, startDisabled: true };
    await page.context().close();
  }
  writeEvidence('serial-errors-summary.json', evidence);
});

test('serial stand-in USB1: connect, bind, acquire, record, real CSV download', async ({ page }) => {
  test.setTimeout(150_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page, { serialMode: 'ok' });
  await skipTutorial(page);
  await page.getByTestId('connect-device').click();
  await expect(page.getByTestId('serial-dialog')).toBeVisible();
  await page.getByTestId('serial-connect').click();
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  let state = await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 15_000);
  expect(state.boards[0]!.sourceKind).toBe('serial');
  expect(state.boards[0]!.rateText).toBe('123.456');
  expect(state.boards[0]!.role).toBe(1);
  await expect(page.getByTestId('status-source')).toContainText('实板');
  await dismissConnectPrompt(page, 'cancel');
  await page.getByTestId('sensor-select').selectOption(SENSOR_S04);
  await expect(page.getByTestId('binding-summary')).toContainText('合成样片 9×9 子集');
  await startAcq(page);
  await expect(page.getByTestId('heatmap-valid')).toContainText('81/81', { timeout: 10_000 });
  state = await waitFor(page, (s) => s.boards[0]!.framesReceived >= 20, 10_000);
  const sid = state.boards[0]!.sid!;
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 60);
  }, 12_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 串口替身记录');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await readDebug(page);
  const rec = state.recordings.find((r) => r.id === recId)!;
  expect(rec.status).toBe('saved');
  expect(rec.defaultColumns).toBe(86);
  expect(Number(rec.frameCount)).toBeGreaterThanOrEqual(60);
  expect(Number(rec.sessionSid)).toBe(sid);
  await screenshot(page, 'serial-ok-acquiring-recording');
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('record-' + recId)).toContainText('实板');
  await page.getByTestId('record-export-' + recId).click();
  await expect(page.getByTestId('csv-columns')).toHaveText('86', { timeout: 15_000 });
  const dl = await downloadByClick(page, '[data-testid="csv-export-download"]', { timeout: 25_000 });
  const csvPath = await saveDownload(dl, 'serial_standin_9x9_86.csv');
  const csv = parseCsvFile(csvPath);
  expect(csv.columns.length).toBe(86);
  expect(csv.rows.length).toBe(Number(rec.frameCount));
  for (const row of csv.rows) expect(row.length).toBe(86);
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('serial-ok-summary.json', { recordingId: recId, frames: rec.frameCount, sids: [sid], csv: csvPath, columns: csv.columns.length, rows: csv.rows.length, errors });
});

test('serial stand-in USB2: role 2, 10 Hz default, lower-rate acquisition', async ({ page }) => {
  test.setTimeout(120_000);
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page, { serialMode: 'usb2' });
  await skipTutorial(page);
  await page.getByTestId('connect-device').click();
  await page.getByTestId('serial-connect').click();
  await expect(page.getByTestId('serial-dialog')).toHaveCount(0, { timeout: 15_000 });
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 15_000 });
  let state = await waitFor(page, (s) => s.boards.length === 1 && s.boards[0]!.state === 'idle', 15_000);
  expect(state.boards[0]!.sourceKind).toBe('serial');
  expect(state.boards[0]!.role).toBe(2);
  expect(state.boards[0]!.rateText).toBe('10');
  await expect(page.getByTestId('rate-input').first()).toHaveValue('10');
  // Explicit board-only resistance so raw 12×12 acquisition is allowed without inferring a mapping.
  await dismissConnectPrompt(page, 'raw');
  await expect(page.getByTestId('raw-summary')).toBeVisible();
  await screenshot(page, 'serial-usb2-idle-10hz');
  const sidBefore = state.boards[0]!.sid;
  await startAcq(page);
  await expect(page.getByTestId('heatmap-valid')).toContainText('144/144', { timeout: 10_000 });
  state = await waitFor(page, (s) => s.boards[0]!.framesReceived >= 6, 12_000);
  expect(state.boards[0]!.sid).not.toBe(sidBefore);
  expect(state.boards[0]!.sid).toBeGreaterThan(0);
  // USB2 is a low-speed port (10 Hz cap in this simulation); it must not quietly run at 123.456 Hz.
  await expect(page.getByTestId('status-state')).toHaveAttribute('data-board-state', 'acquiring');
  await page.waitForTimeout(1000);
  state = await readDebug(page);
  expect(state.boards[0]!.framesReceived).toBeLessThan(40); // clearly slower than USB1's ~123 fps
  await screenshot(page, 'serial-usb2-acquiring');
  await stopBoard(page);
  expect(errors).toEqual([]);
  writeEvidence('serial-usb2-summary.json', { role: 2, rate: 10, framesAfterStart: state.boards[0]!.framesReceived, errors });
});
