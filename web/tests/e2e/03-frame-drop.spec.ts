// Injected frame loss: visible warning, gap preserved in seq, frame_index never renumbered, recording metadata counts drops.
// 漏帧注入：界面警告 + 缺帧计数；CSV 保留 seq 缺口、frame_index 连续；录制元数据记录丢帧，不静默。
import { test, expect } from '@playwright/test';
import {
  SENSOR_S04, addL1, bindSensor, downloadByClick, openApp, parseCsvFile, readDebug, saveDownload, screenshot, startAcq, waitFor, writeEvidence
} from './helpers';

test('injected dropped frame is reported in UI, recording meta and CSV seq gap', async ({ page }) => {
  test.setTimeout(120_000);
  let state: Awaited<ReturnType<typeof readDebug>>;
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  await openApp(page);
  await addL1(page);
  await bindSensor(page, SENSOR_S04, '合成样片 9×9 子集');
  await startAcq(page);
  await page.waitForTimeout(600);
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible();
  await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && Number(r.frameCount) >= 25);
  }, 12_000);
  const before = await readDebug(page);
  expect(before.boards[0]!.droppedFrames).toBe(0);
  const recId = String(before.recordings.find((r) => r.status === 'recording')!.id);

  // Trigger the documented acceptance injection from the Simulate menu (the same action as the command palette).
  await page.getByTestId('menu-simulate').click();
  await page.getByTestId('cmd-simulate.drop').click();
  state = await waitFor(page, (s) => s.boards[0]!.droppedFrames >= 1, 10_000);
  await expect(page.getByTestId('status-dropped')).toBeVisible();
  await expect(page.getByTestId('heatmap-dropped')).toBeVisible();
  await screenshot(page, 'drop-01-dropped-warning');
  state = await waitFor(page, (s) => {
    const r = s.recordings.find((x) => x.id === recId);
    return Boolean(r && Number(r.droppedFrames) >= 1 && Number(r.frameCount) >= 60);
  }, 12_000);
  const recMid = state.recordings.find((r) => r.id === recId)!;
  expect(Number(recMid.droppedFrames)).toBeGreaterThanOrEqual(1);

  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 含漏帧记录');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await readDebug(page);
  const rec = state.recordings.find((r) => r.id === recId)!;
  expect(rec.status).toBe('saved');
  expect(Number(rec.droppedFrames)).toBeGreaterThanOrEqual(1);
  const frames = Number(rec.frameCount);

  await page.getByTestId('activity-records').click();
  await page.getByTestId('record-export-' + recId).click();
  await expect(page.getByTestId('csv-rows')).toHaveText(String(frames), { timeout: 15_000 });
  const dl = await downloadByClick(page, '[data-testid="csv-export-download"]');
  const file = await saveDownload(dl);
  const csv = parseCsvFile(file);
  expect(csv.rows.length).toBe(frames);
  const indices = csv.rows.map((r) => Number(r[0]));
  expect(indices).toEqual(Array.from({ length: frames }, (_, i) => i));
  const seqs = csv.rows.map((r) => Number(r[1]));
  const gaps: Array<{ at: number; from: number; to: number }> = [];
  for (let i = 1; i < seqs.length; i++) {
    if (seqs[i]! - seqs[i - 1]! > 1) gaps.push({ at: i, from: seqs[i - 1]!, to: seqs[i]! });
  }
  expect(gaps.length).toBeGreaterThanOrEqual(1);
  const totalGap = gaps.reduce((n, g) => n + (g.to - g.from - 1), 0);
  expect(totalGap).toBeGreaterThanOrEqual(1);
  expect(Number(rec.droppedFrames)).toBeGreaterThanOrEqual(totalGap);
  // Every row still carries all 86 values, with frame_index not renumbered around the gap.
  for (const row of csv.rows) expect(row.length).toBe(86);
  await screenshot(page, 'drop-02-csv-result-with-gap');
  expect(errors).toEqual([]);
  writeEvidence('frame-drop-summary.json', {
    recordingId: recId, frames, droppedFrames: rec.droppedFrames, csv: file, seqGaps: gaps,
    firstRowAfterGap: gaps.length ? csv.rows[gaps[0]!.at]!.slice(0, 6) : null, errors
  });
});

