// Round 8 W acceptance: V1.1 recordings & CSV. Full-frame recording under display skipping, archive manifest and
// CSV metadata (target/profileId/N/polarity/span/actual mHz/timestamp meaning/anomalies/0x89), F/U polarity metadata,
// and backward compatibility with old archives (open/replay/export, old CSV columns/rows and unchanged metadata keys).
// 第 8 轮 W 验收：V1.1 记录与 CSV：显示跳过下全量录制、归档清单与 CSV 元数据（目标/档位/N/极性/跨度/实际 mHz/时标含义/异常/0x89）、
// F/U 极性元数据、旧档案打开/回放/导出与旧 CSV 列/行数/元数据向后兼容。
import { test, expect, type Page } from '@playwright/test';
import fs from 'node:fs';
import path from 'node:path';
import { strFromU8, unzipSync } from 'fflate';
import {
  FIXTURES, downloadByClick, saveDownload, screenshot
} from './helpers';
import {
  addV11Board, closeSettings, exportRecordingCsv, gotoHeatmap as gotoHeatmapIfNeeded, openV11, readDisplayStats, readStoredRecording, readV11,
  setDisplayRefresh, setExperimentalProfiles, startV11, stopV11, waitV11, writeV11Evidence, type V11State
} from './v11-helpers';

function trackErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push('PAGEERROR ' + String(err)));
  page.on('console', (msg) => { if (msg.type() === 'error') errors.push('CONSOLE ' + msg.text()); });
  return errors;
}

async function recordAndSave(page: Page, minFrames: number, name: string, timeout = 20_000): Promise<{ recId: string; state: V11State; rec: any; stored: any }> {
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible({ timeout: 8_000 });
  let state = await waitV11(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && r.frameCount >= minFrames);
  }, timeout);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  // Read a fresh 0x09 -> 0x89 snapshot while recording so anomalies/profileStatus capture populated counters.
  const diagBtn = page.getByTestId('diag-refresh');
  if (await diagBtn.isEnabled().catch(() => false)) {
    await diagBtn.click().catch(() => undefined);
    await waitV11(page, (sv) => {
      const b = sv.boards.find((x) => x.state === 'acquiring' || x.state === 'single');
      const ps = b?.profileStatus;
      return Boolean(ps && ps.matricesTotal > 0);
    }, 4_000).catch(() => undefined);
  }
  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible({ timeout: 8_000 });
  await page.getByTestId('save-record-name').fill(name);
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0, { timeout: 10_000 });
  state = await waitV11(page, (s) => s.recordings.some((r) => r.id === recId && r.status === 'saved'), 15_000);
  const rec = state.recordings.find((r) => r.id === recId)!;
  const stored = await readStoredRecording(page, recId);
  return { recId, state, rec, stored };
}

async function exportArchive(page: Page, recId: string, name: string): Promise<{ archivePath: string; manifest: any; entries: Record<string, Uint8Array>; index: any[] }> {
  if (!(await page.getByTestId('records-page').isVisible().catch(() => false))) {
    await page.getByTestId('activity-records').click();
  }
  await expect(page.getByTestId('records-page')).toBeVisible({ timeout: 10_000 });
  await page.getByTestId('rec-tab-saved').click();
  await expect(page.getByTestId('record-' + recId)).toBeVisible({ timeout: 10_000 });
  const dl = await downloadByClick(page, '[data-testid="record-archive-' + recId + '"]', { timeout: 30_000 });
  const archivePath = await saveDownload(dl, name);
  const entries = unzipSync(new Uint8Array(fs.readFileSync(archivePath)));
  const manifest = JSON.parse(strFromU8(entries['manifest.json']!));
  const index = strFromU8(entries['index.jsonl']!).split(/\r?\n/).filter((l) => l.trim()).map((l) => JSON.parse(l));
  return { archivePath, manifest, entries, index };
}

async function chooseExperimental(page: Page, boardId: string, strategy: 'high-speed' | 'extreme'): Promise<void> {
  await page.getByTestId('strategy-select').selectOption(strategy);
  await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.strategy === strategy && (strategy === 'high-speed' ? b.profileId === 8 : b.profileId === 9);
  }, 8_000);
  const ack = page.getByTestId('experimental-ack');
  if (await ack.isVisible().catch(() => false) && !(await ack.isChecked().catch(() => true))) {
    await ack.check();
    await waitV11(page, (s) => s.boards.find((x) => x.id === boardId)!.experimentalAck === true, 5_000);
  }
  await expect(page.getByTestId('start-acq')).toBeEnabled();
}

test('precision H743 recording under a 30 Hz display cap: full frame count, 0x89/anomalies, archive and CSV metadata', async ({ page }) => {
  test.setTimeout(240_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page);
  const h743 = await addV11Board(page, 'h743');
  const boardId = h743.id;
  await setDisplayRefresh(page, 30);
  await startV11(page, 25);
  let state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.state === 'acquiring' && b.framesReceived >= 100 && b.displaySkipped > 5;
  }, 20_000);
  expect(state.boards.find((b) => b.id === boardId)!.session).toMatchObject({ profileId: 4, profileN: 5, actualMhz: 100000, strategy: 'precision', polarity: 'bipolar' });

  // Start recording; sample display stats before/after to prove the record path is full-rate while drawing is capped.
  await page.getByTestId('record-start').click();
  await expect(page.getByTestId('record-stop')).toBeVisible({ timeout: 8_000 });
  state = await waitV11(page, (s) => {
    const r = s.recordings.find((x) => x.status === 'recording');
    return Boolean(r && r.frameCount >= 12);
  }, 12_000);
  const recId = String(state.recordings.find((r) => r.status === 'recording')!.id);
  const statsA = await readDisplayStats(page, boardId);
  const recA = (await readV11(page)).recordings.find((r) => r.id === recId)!;
  await waitV11(page, (s) => {
    const r = s.recordings.find((x) => x.id === recId && x.status === 'recording');
    return Boolean(r && r.frameCount >= recA.frameCount + 90);
  }, 15_000);
  const statsB = await readDisplayStats(page, boardId);
  const stateB = await readV11(page);
  const recB = stateB.recordings.find((r) => r.id === recId)!;
  expect(recB.frameCount).toBeGreaterThanOrEqual(recA.frameCount + 90);
  const receivedDelta = statsB.receivedFrames - statsA.receivedFrames;
  const drawnDelta = statsB.drawnFrames - statsA.drawnFrames;
  const skippedDelta = statsB.displaySkipped - statsA.displaySkipped;
  expect(receivedDelta).toBeGreaterThanOrEqual(70);
  expect(skippedDelta).toBeGreaterThan(10);
  expect(drawnDelta).toBeLessThan(receivedDelta / 2);
  expect(statsB.duplicateFrames).toBe(0);
  // Refresh 0x09 while recording: the stopped draft keeps populated matrices/invalid counters and a fresh 0x89 snapshot.
  await page.getByTestId('diag-refresh').click();
  await waitV11(page, (sv) => {
    const b = sv.boards.find((x) => x.id === boardId)!;
    const ps = b.profileStatus;
    return Boolean(ps && ps.id === 4 && ps.n === 5 && ps.actualMhz === 100000 && ps.matricesTotal >= 5);
  }, 10_000);

  await page.getByTestId('record-stop').click();
  await expect(page.getByTestId('record-stop-dialog')).toBeVisible();
  await page.getByTestId('record-stop-save').click();
  await expect(page.getByTestId('save-record-dialog')).toBeVisible();
  await page.getByTestId('save-record-name').fill('验收 H743 100Hz×5 精度记录');
  await page.getByTestId('save-record-confirm').click();
  await expect(page.getByTestId('save-record-dialog')).toHaveCount(0);
  state = await waitV11(page, (s) => s.recordings.some((r) => r.id === recId && r.status === 'saved'), 12_000);
  const rec = state.recordings.find((r) => r.id === recId)!;
  const stored = await readStoredRecording(page, recId);
  const meta = stored.meta;
  expect(meta).toBeTruthy();
  expect(meta.format).toBe('arrayreader.web.recording/1');
  expect(meta.status).toBe('saved');
  expect(stored.frameCount).toBe(rec.frameCount);
  expect(rec.frameCount).toBeGreaterThanOrEqual(90);
  // frameCount equals the frames received in the recorded range: contiguous runtime indices minus explicit gaps.
  const dropped = Number(meta.anomalies?.droppedFrames ?? 0);
  expect(dropped).toBeLessThanOrEqual(2);
  expect(rec.frameCount).toBe(rec.lastFrameIndex! - rec.firstFrameIndex! + 1 - dropped);
  expect(rec.frameCount + dropped).toBe(stored.indices[stored.indices.length - 1]! - stored.indices[0]! + 1);
  expect(stored.indices).toEqual(Array.from({ length: stored.frameCount }, (_, i) => i));
  expect(stored.seqs.every((q, i) => i === 0 || q > stored.seqs[i - 1]!)).toBe(true);
  expect(stored.seqs[stored.seqs.length - 1]! - stored.seqs[0]! + 1).toBe(rec.frameCount + dropped);
  expect(stored.dataLengths.every((n) => n === 144)).toBe(true);
  const recDelta = rec.frameCount - recA.frameCount;
  expect(recDelta).toBeGreaterThanOrEqual(receivedDelta - 20);
  expect(recDelta).toBeLessThanOrEqual(receivedDelta + 50);
  expect(recDelta).toBeGreaterThan(drawnDelta * 2);
  // Display skipping is a display statistic, never a data anomaly / dropped frame.
  expect(meta.anomalies.displaySkipped).toBeUndefined();
  expect(meta.anomalies.droppedFrames).toBe(dropped);

  // ---- Recording metadata (IndexedDB / debug) ----
  expect(meta.session).toMatchObject({
    profileId: 4, profileN: 5, profileFlags: 4, strategy: 'precision', polarity: 'bipolar',
    spanUs: 9920, integNs: 51000, actualMhz: 100000, tableVersion: 1, mode: 2, single: false
  });
  expect(meta.session.requestedMhz).toBe(100000);
  expect(meta.session.ackMhz).toBe(100000);
  expect(meta.session.sid).toBeGreaterThan(0);
  expect(meta.board).toMatchObject({
    target: 2, observed: 2, identityStatus: 1, layoutId: 1, devId: 0x0450, revId: 0x2003, flashKiB: 2048,
    protocolVersion: '1.1', firmwareVersion: '1.1.0', boot: 123
  });
  expect(meta.anomalies).toMatchObject({ saturated: 0, overrange: 0, invalid: 0, reserved: 0, invalidFrames: 0, endReason: 'user_stop' });
  expect(meta.anomalies.discardedGroups).toBeGreaterThanOrEqual(0);
  expect(meta.anomalies.matricesTotal).toBeGreaterThanOrEqual(5);
  expect(meta.anomalies.invalidPoints).toBeGreaterThanOrEqual(0);
  expect(meta.anomalies.fault === null || meta.anomalies.fault === 0).toBe(true);
  expect(meta.profileStatus).toBeTruthy();
  expect(meta.profileStatus).toMatchObject({ boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000 });
  expect(meta.profileStatus.matricesTotal).toBeGreaterThanOrEqual(5);
  expect(meta.profileStatus.txHighWater).toBeGreaterThanOrEqual(1);
  expect(meta.profileStatus.maxConvertUs).toBeGreaterThan(0);
  expect(meta.durationSeconds).toBeGreaterThan(0.5);
  expect(meta.firstHostEpochUs).toBeGreaterThan(1_600_000_000_000_000);
  expect(meta.lastHostEpochUs).toBeGreaterThan(meta.firstHostEpochUs);
  expect(meta.endedAt).toBeTruthy();
  evidence.recording = {
    recId, frameCount: rec.frameCount, firstFrameIndex: rec.firstFrameIndex, lastFrameIndex: rec.lastFrameIndex, dropped,
    receivedDelta, drawnDelta, skippedDelta, recDelta,
    session: meta.session, board: { target: meta.board.target, observed: meta.board.observed, identityStatus: meta.board.identityStatus, layoutId: meta.board.layoutId, protocolVersion: meta.board.protocolVersion },
    anomalies: meta.anomalies, profileStatus: meta.profileStatus
  };
  await screenshot(page, 'r8-31-01-precision-record-saved');

  // ---- Archive ZIP: manifest + index + frames.bin ----
  const archive = await exportArchive(page, recId, 'r8-h743-precision-record.zip');
  const names = Object.keys(archive.entries).sort();
  expect(names).toEqual(expect.arrayContaining(['manifest.json', 'frames.bin', 'index.jsonl', 'temps.jsonl']));
  const manifest = archive.manifest;
  expect(manifest.schema).toBe('arrayreader.recording/1');
  expect(manifest.status).toBe('complete');
  expect(manifest.counts.frames).toBe(rec.frameCount);
  expect(manifest.counts.data_frames).toBe(rec.frameCount);
  expect(manifest.counts.index_rows).toBe(rec.frameCount);
  // Identity + protocol (desktop-compatible snake_case).
  expect(manifest.board).toMatchObject({ target: 2, observed: 2, identity_status: 1, layout_id: 1, dev_id: 0x0450, rev_id: 0x2003, flash_kib: 2048, protocol_version: '1.1', identity_consistent: true, identity_conflict: false });
  expect(manifest.board.identity).toMatchObject({ target: 2, observed: 2, status: 1, flash_kib: 2048, dev_id: 0x0450, rev_id: 0x2003, layout_id: 1, consistent: true, conflict: false });
  expect(manifest.session).toMatchObject({
    strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_mode: 2,
    acquisition_profile_flags: 4, acquisition_profile_span_us: 9920, acquisition_profile_integ_ns: 51000,
    acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar',
    timestamp_meaning: 'group_first_scan_start', layout_id: 1, identity_status: 1, sid: meta.session.sid, mhz_ack: 100000
  });
  expect(manifest.anomalies).toMatchObject({ saturated: 0, overrange: 0, invalid: 0, reserved: 0, dropped_frames: dropped, invalid_frames: 0, end_reason: 'user_stop' });
  expect(manifest.anomalies.matrices_total).toBeGreaterThanOrEqual(5);
  expect(manifest.anomalies.discarded_groups).toBeGreaterThanOrEqual(0);
  expect(manifest.anomalies.invalid_points).toBeGreaterThanOrEqual(0);
  expect(manifest.end_reason).toBe('user_stop');
  expect(manifest.profile_status).toMatchObject({ boot: 123, table_version: 1, id: 4, n: 5, actual_mhz: 100000 });
  expect(manifest.profile_status.matrices_total).toBeGreaterThanOrEqual(5);
  // Index rows: contiguous ordinals, real timestamps (host monotonic ns + UTC unix ns) and frame offsets into frames.bin.
  expect(archive.index.length).toBe(rec.frameCount);
  expect(archive.index[0].i).toBe(0);
  expect(archive.index[archive.index.length - 1].i).toBe(rec.frameCount - 1);
  const frameBytes = archive.entries['frames.bin']!.length;
  expect(archive.index.every((e) => e.len === 306)).toBe(true);
  expect(frameBytes).toBe(rec.frameCount * 306);
  expect(archive.index[0].offset).toBe(0);
  expect(archive.index[archive.index.length - 1].offset + archive.index[archive.index.length - 1].len).toBe(frameBytes);
  expect(archive.index.every((e, i) => i === 0 || e.offset === archive.index[i - 1].offset + archive.index[i - 1].len)).toBe(true);
  expect(archive.index.map((e) => Number(e.seq))).toEqual(stored.seqs);
  expect(Number(archive.index[0].recv_unix_ns)).toBeGreaterThan(1_600_000_000_000_000_000);
  expect(Number(archive.index[archive.index.length - 1].recv_unix_ns)).toBeGreaterThan(Number(archive.index[0].recv_unix_ns));
  expect(Number(archive.index[archive.index.length - 1].recv_mono_ns)).toBeGreaterThanOrEqual(Number(archive.index[0].recv_mono_ns));
  evidence.archive = {
    archivePath: archive.archivePath, names, frameBytes, indexCount: archive.index.length,
    board: { target: manifest.board.target, observed: manifest.board.observed, identity_status: manifest.board.identity_status, layout_id: manifest.board.layout_id, protocol_version: manifest.board.protocol_version, identity_consistent: manifest.board.identity_consistent },
    session: manifest.session, anomalies: manifest.anomalies, profile_status: manifest.profile_status
  };

  // ---- CSV + metadata: 86 columns (9x9 sample subset) with exactly frameCount rows; metadata preserves all V1.1 fields ----
  const csvExport = await exportRecordingCsv(page, recId, 'r8-h743-precision-record.csv', 'r8-h743-precision-record.metadata.json');
  expect(csvExport.csv.columns.length).toBe(86);
  expect(csvExport.csv.columns[0]).toBe('frame_index');
  expect(csvExport.csv.columns[1]).toBe('seq');
  expect(csvExport.csv.columns.slice(0, 5)).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc']);
  expect(csvExport.csv.columns[85]).toBe('R09C09_ohm');
  expect(csvExport.csv.rows.length).toBe(rec.frameCount);
  for (const row of csvExport.csv.rows) expect(row.length).toBe(86);
  expect(csvExport.csv.rows[0]![0]).toBe('0');
  expect(csvExport.csv.rows[csvExport.csv.rows.length - 1]![0]).toBe(String(rec.frameCount - 1));
  expect(csvExport.csv.hasBom).toBe(true);
  expect(csvExport.csv.crlf).toBe(true);
  expect(csvExport.meta).toBeTruthy();
  const csvMeta = csvExport.meta;
  expect(csvMeta.record.board).toMatchObject({ target: 2, observed: 2, identity_status: 1, layout_id: 1, dev_id: 0x0450, rev_id: 0x2003, flash_kib: 2048, protocol_version: '1.1', identity_consistent: true, identity_conflict: false });
  expect(csvMeta.record.board.identity).toMatchObject({ target: 2, observed: 2, status: 1, consistent: true, conflict: false });
  expect(csvMeta.record.session).toMatchObject({
    strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_mode: 2,
    acquisition_profile_flags: 4, acquisition_profile_span_us: 9920, acquisition_profile_integ_ns: 51000,
    acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar',
    timestamp_meaning: 'group_first_scan_start', sid: meta.session.sid
  });
  expect(csvMeta.record.rate.profile).toMatchObject({
    strategy: 'precision', id: 4, n: 5, mode: 2, flags: 4, table_version: 1, actual_mhz: 100000, actual_hz: 100,
    span_us: 9920, integ_ns: 51000, polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start'
  });
  expect(csvMeta.record.anomalies).toMatchObject({ saturated: 0, overrange: 0, invalid: 0, reserved: 0, dropped_frames: dropped, invalid_frames: 0, end_reason: 'user_stop' });
  expect(csvMeta.record.anomalies.matrices_total).toBeGreaterThanOrEqual(5);
  expect(csvMeta.record.profile_status).toMatchObject({ boot: 123, table_version: 1, id: 4, n: 5, actual_mhz: 100000 });
  expect(csvMeta.record.profile_status.matrices_total).toBeGreaterThanOrEqual(5);
  expect(csvMeta.actual.frames).toBe(rec.frameCount);
  expect(csvMeta.actual.data_rows).toBe(rec.frameCount);
  expect(csvMeta.export.row_count.frames).toBe(rec.frameCount);
  expect(csvMeta.export.row_count.data_rows).toBe(rec.frameCount);
  evidence.csv = { csvPath: csvExport.csvPath, metaPath: csvExport.metaPath, columns: csvExport.csv.columns.length, rows: csvExport.csv.rows.length, frameCount: rec.frameCount, rateProfile: csvMeta.record.rate.profile, anomalies: csvMeta.record.anomalies, profileStatus: csvMeta.record.profile_status };
  await screenshot(page, 'r8-31-02-csv-metadata-result');

  // The same CSV export reaches all frames; display skipped was > 0 while recording.
  expect(skippedDelta).toBeGreaterThan(10);
  // The sidebar must still be open on the export page so the selected board can be stopped by the user.
  await expect(page.getByTestId('stop-board')).toBeVisible({ timeout: 8_000 });
  await stopV11(page);
  expect(errors).toEqual([]);
  writeV11Evidence('r8-31-precision-recording-summary.json', { ...evidence, errors });
});

test('F/U experimental recordings preserve unipolar/bipolar polarity, N=1, flags and actual mHz in archive and CSV metadata', async ({ page }) => {
  test.setTimeout(240_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page);
  const exp = await addV11Board(page, 'h743-exp');
  const boardId = exp.id;
  await setExperimentalProfiles(page, true);
  await setDisplayRefresh(page, 30);

  // ---- U (extreme): unipolar low precision, profile 9, N=1, flags 3, 1876172 mHz ----
  await chooseExperimental(page, boardId, 'extreme');
  await startV11(page, 40);
  let state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.state === 'acquiring' && Boolean(b.session && b.session.profileId === 9) && b.framesReceived >= 60;
  }, 20_000);
  let board = state.boards.find((b) => b.id === boardId)!;
  expect(board.session).toMatchObject({ profileId: 9, profileN: 1, profileFlags: 3, strategy: 'extreme', actualMhz: 1876172, spanUs: 492, integNs: 14000, polarity: 'unipolar' });
  const uSave = await recordAndSave(page, 60, '验收 极速 U 单极性记录', 15_000);
  const uMeta = uSave.stored.meta;
  expect(uSave.rec.frameCount).toBeGreaterThanOrEqual(60);
  expect(uMeta.session).toMatchObject({ profileId: 9, profileN: 1, profileFlags: 3, strategy: 'extreme', polarity: 'unipolar', actualMhz: 1876172, spanUs: 492, integNs: 14000, tableVersion: 1 });
  expect(uMeta.board).toMatchObject({ target: 2, observed: 2, identityStatus: 1, layoutId: 1, protocolVersion: '1.1' });
  expect(uMeta.anomalies.endReason).toBe('user_stop');
  expect(uSave.rec.frameCount).toBe(uSave.rec.lastFrameIndex! - uSave.rec.firstFrameIndex! + 1 - Number(uMeta.anomalies.droppedFrames));
  expect(uMeta.profileStatus).toMatchObject({ id: 9, n: 1, actualMhz: 1876172, tableVersion: 1 });
  expect(uMeta.profileStatus.matricesTotal).toBeGreaterThanOrEqual(5);
  expect(uSave.stored.frameCount).toBe(uSave.rec.frameCount);
  const uCsv = await exportRecordingCsv(page, uSave.recId, 'r8-extreme-u-record.csv', 'r8-extreme-u-record.metadata.json');
  expect(uCsv.csv.columns.length).toBe(86);
  expect(uCsv.csv.rows.length).toBe(uSave.rec.frameCount);
  expect(uCsv.meta.record.session).toMatchObject({ strategy: 'extreme', acquisition_profile_id: 9, acquisition_profile_n: 1, acquisition_profile_flags: 3, acquisition_profile_actual_mhz: 1876172, polarity: 'unipolar', timestamp_meaning: 'group_first_scan_start' });
  expect(uCsv.meta.record.rate.profile).toMatchObject({ strategy: 'extreme', id: 9, n: 1, mode: 4, flags: 3, actual_mhz: 1876172, actual_hz: 1876.172, span_us: 492, integ_ns: 14000, polarity: 'unipolar', timestamp_meaning: 'group_first_scan_start' });
  expect(uCsv.meta.record.anomalies.end_reason).toBe('user_stop');
  expect(uCsv.meta.record.profile_status).toMatchObject({ id: 9, n: 1, actual_mhz: 1876172 });
  const uArchive = await exportArchive(page, uSave.recId, 'r8-extreme-u-record.zip');
  expect(uArchive.manifest.session).toMatchObject({ strategy: 'extreme', acquisition_profile_id: 9, acquisition_profile_n: 1, acquisition_profile_mode: 4, acquisition_profile_flags: 3, acquisition_profile_actual_mhz: 1876172, acquisition_profile_span_us: 492, acquisition_profile_integ_ns: 14000, polarity: 'unipolar', timestamp_meaning: 'group_first_scan_start' });
  expect(uArchive.manifest.anomalies.end_reason).toBe('user_stop');
  expect(uArchive.manifest.profile_status).toMatchObject({ id: 9, n: 1, actual_mhz: 1876172 });
  expect(uArchive.index.length).toBe(uSave.rec.frameCount);
  evidence.extreme = { recId: uSave.recId, frameCount: uSave.rec.frameCount, dropped: uMeta.anomalies.droppedFrames, firstFrameIndex: uSave.rec.firstFrameIndex, lastFrameIndex: uSave.rec.lastFrameIndex, session: uMeta.session, anomalies: uMeta.anomalies, profileStatus: uMeta.profileStatus, rateProfile: uCsv.meta.record.rate.profile };
  await screenshot(page, 'r8-31-03-extreme-u-record-metadata');
  await stopV11(page);

  // ---- F (high-speed): bipolar, profile 8, N=1, flags 2, 975609 mHz ----
  await gotoHeatmapIfNeeded(page);
  await chooseExperimental(page, boardId, 'high-speed');
  await startV11(page, 40);
  state = await waitV11(page, (s) => {
    const b = s.boards.find((x) => x.id === boardId)!;
    return b.state === 'acquiring' && Boolean(b.session && b.session.profileId === 8) && b.framesReceived >= 60;
  }, 20_000);
  board = state.boards.find((b) => b.id === boardId)!;
  expect(board.session).toMatchObject({ profileId: 8, profileN: 1, profileFlags: 2, strategy: 'high-speed', actualMhz: 975609, spanUs: 984, integNs: 14000, polarity: 'bipolar' });
  const fSave = await recordAndSave(page, 60, '验收 高速 F 双极性记录', 15_000);
  const fMeta = fSave.stored.meta;
  expect(fSave.rec.frameCount).toBeGreaterThanOrEqual(60);
  expect(fMeta.session).toMatchObject({ profileId: 8, profileN: 1, profileFlags: 2, strategy: 'high-speed', polarity: 'bipolar', actualMhz: 975609, spanUs: 984, integNs: 14000, tableVersion: 1 });
  expect(fMeta.profileStatus).toMatchObject({ id: 8, n: 1, actualMhz: 975609 });
  expect(fMeta.anomalies.endReason).toBe('user_stop');
  expect(fSave.rec.frameCount + Number(fMeta.anomalies.droppedFrames) <= fSave.rec.lastFrameIndex! - fSave.rec.firstFrameIndex! + 1).toBe(true);
  expect(fSave.rec.frameCount).toBe(fSave.rec.lastFrameIndex! - fSave.rec.firstFrameIndex! + 1 - Number(fMeta.anomalies.droppedFrames));
  const fCsv = await exportRecordingCsv(page, fSave.recId, 'r8-highspeed-f-record.csv', 'r8-highspeed-f-record.metadata.json');
  expect(fCsv.csv.columns.length).toBe(86);
  expect(fCsv.csv.rows.length).toBe(fSave.rec.frameCount);
  expect(fCsv.meta.record.session).toMatchObject({ strategy: 'high-speed', acquisition_profile_id: 8, acquisition_profile_n: 1, acquisition_profile_flags: 2, acquisition_profile_actual_mhz: 975609, polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start' });
  expect(fCsv.meta.record.rate.profile).toMatchObject({ strategy: 'high-speed', id: 8, n: 1, mode: 3, flags: 2, actual_mhz: 975609, actual_hz: 975.609, span_us: 984, integ_ns: 14000, polarity: 'bipolar' });
  expect(fCsv.meta.record.anomalies.end_reason).toBe('user_stop');
  const fArchive = await exportArchive(page, fSave.recId, 'r8-highspeed-f-record.zip');
  expect(fArchive.manifest.session).toMatchObject({ strategy: 'high-speed', acquisition_profile_id: 8, acquisition_profile_n: 1, acquisition_profile_mode: 3, acquisition_profile_flags: 2, acquisition_profile_actual_mhz: 975609, polarity: 'bipolar' });
  expect(fArchive.manifest.anomalies.end_reason).toBe('user_stop');
  expect(fArchive.index.length).toBe(fSave.rec.frameCount);
  evidence.highSpeed = { recId: fSave.recId, frameCount: fSave.rec.frameCount, dropped: fMeta.anomalies.droppedFrames, firstFrameIndex: fSave.rec.firstFrameIndex, lastFrameIndex: fSave.rec.lastFrameIndex, session: fMeta.session, anomalies: fMeta.anomalies, profileStatus: fMeta.profileStatus, rateProfile: fCsv.meta.record.rate.profile };
  await screenshot(page, 'r8-31-04-highspeed-f-record-metadata');
  await stopV11(page);

  expect(errors).toEqual([]);
  writeV11Evidence('r8-31-experimental-recording-summary.json', { ...evidence, errors });
});

test('old desktop archive still imports, replays and exports the legacy 86-column CSV with unchanged metadata (no V1.1 keys injected)', async ({ page }) => {
  test.setTimeout(180_000);
  const errors = trackErrors(page);
  const evidence: Record<string, unknown> = {};
  await openV11(page);
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible({ timeout: 10_000 });
  await page.getByTestId('rec-tab-import').click();
  const zipPath = path.join(FIXTURES, 'recording/main_desktop_recording.zip');
  const [fc] = await Promise.all([page.waitForEvent('filechooser'), page.getByTestId('import-zip').click()]);
  await fc.setFiles(zipPath);
  let state = await waitV11(page, (s) => s.recordings.length === 1 && s.recordings[0]!.status === 'saved', 20_000);
  const rec = state.recordings[0]!;
  expect(rec.status).toBe('saved');
  expect(rec.defaultColumns).toBe(86);
  expect(rec.frameCount).toBeGreaterThan(5);
  await page.getByTestId('rec-tab-saved').click();
  await expect(page.getByTestId('record-' + rec.id)).toBeVisible({ timeout: 10_000 });

  // Open replay: old archive frames load and render (fixture deliberately has 78/81 valid points on its first frame).
  await page.getByTestId('record-open-' + rec.id).click();
  await expect(page.getByTestId('heatmap-page')).toBeVisible({ timeout: 10_000 });
  state = await waitV11(page, (s) => s.boards.length === 0 || s.recordings.length === 1, 5_000);
  await expect(page.getByTestId('replay-exit')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('heatmap-valid')).toContainText('78/81', { timeout: 10_000 });
  await expect(page.getByTestId('heatmap-valid')).not.toContainText('81/81');
  await screenshot(page, 'r8-31-05-old-archive-replay');
  await page.getByTestId('replay-exit').click();
  await expect(page.getByTestId('replay-exit')).toHaveCount(0);

  // Export the legacy record to CSV + metadata; columns/rows and old metadata keys stay exactly compatible.
  const out = await exportRecordingCsv(page, rec.id, 'r8-old-archive-export.csv', 'r8-old-archive-export.metadata.json');
  expect(out.csv.columns.length).toBe(86);
  expect(out.csv.columns.slice(0, 5)).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc']);
  expect(out.csv.columns[85]).toBe('R09C09_ohm');
  expect(out.csv.rows.length).toBe(rec.frameCount);
  for (const row of out.csv.rows) expect(row.length).toBe(86);
  expect(out.meta).toBeTruthy();
  const metaDoc = out.meta;
  // Empty/legacy record fields: V1.1 keys must be absent, so old archives and old goldens remain unchanged.
  expect(metaDoc.record.session.strategy).toBeUndefined();
  expect(metaDoc.record.session.acquisition_profile_id).toBeUndefined();
  expect(metaDoc.record.session.polarity).toBeUndefined();
  expect(metaDoc.record.session.timestamp_meaning).toBeUndefined();
  expect(metaDoc.record.board.target).toBeUndefined();
  expect(metaDoc.record.board.observed).toBeUndefined();
  expect(metaDoc.record.board.identity_status).toBeUndefined();
  expect(metaDoc.record.board.protocol_version).toBeUndefined();
  expect(metaDoc.record.board.identity).toBeUndefined();
  expect(metaDoc.record.rate.profile).toBeUndefined();
  expect(metaDoc.record.anomalies).toBeUndefined();
  expect(metaDoc.record.profile_status).toBeUndefined();
  expect(metaDoc.record.session.sid === undefined || metaDoc.record.session.sid >= 0).toBe(true);
  expect(metaDoc.record.rate.ack_hz === null || typeof metaDoc.record.rate.ack_hz === 'number').toBe(true);
  expect(metaDoc.actual.frames).toBe(rec.frameCount);
  expect(metaDoc.actual.data_rows).toBe(rec.frameCount);
  await screenshot(page, 'r8-31-06-old-archive-csv-metadata');

  // The old record can also be re-exported as a desktop-compatible archive ZIP (manifest preserved from the desktop fixture).
  await page.getByTestId('activity-records').click();
  await expect(page.getByTestId('records-page')).toBeVisible({ timeout: 10_000 });
  await page.getByTestId('rec-tab-saved').click();
  const dl = await downloadByClick(page, '[data-testid="record-archive-' + rec.id + '"]', { timeout: 25_000 });
  const archivePath = await saveDownload(dl, 'r8-old-archive-reexport.zip');
  const entries = unzipSync(new Uint8Array(fs.readFileSync(archivePath)));
  const manifest = JSON.parse(strFromU8(entries['manifest.json']!));
  expect(manifest.schema).toBe('arrayreader.recording/1');
  expect(manifest.board.target).toBeUndefined();
  expect(manifest.board.identity).toBeUndefined();
  expect(manifest.session.strategy).toBeUndefined();
  expect(manifest.session.acquisition_profile_id).toBeUndefined();
  expect(manifest.anomalies).toBeUndefined();
  expect(manifest.profile_status).toBeUndefined();
  expect(manifest.counts.frames).toBe(rec.frameCount);
  expect(entries['frames.bin']!.length).toBeGreaterThan(0);
  const indexLines = strFromU8(entries['index.jsonl']!).split(/\r?\n/).filter((l) => l.trim());
  expect(indexLines.length).toBe(rec.frameCount);
  evidence.oldArchive = { recId: rec.id, frameCount: rec.frameCount, csvPath: out.csvPath, metaPath: out.metaPath, archivePath, csvColumns: out.csv.columns.length, csvRows: out.csv.rows.length, manifestKeys: Object.keys(manifest), sessionKeys: Object.keys(metaDoc.record.session), boardKeys: Object.keys(metaDoc.record.board) };
  await screenshot(page, 'r8-31-07-old-archive-reexport');

  expect(errors).toEqual([]);
  writeV11Evidence('r8-31-old-archive-summary.json', { ...evidence, errors });
});
