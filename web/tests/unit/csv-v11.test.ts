// Round 8 CSV metadata tests: V1.1 identity/profile/anomalies/profile_status preservation and legacy CSV compatibility.
// 第 8 轮 CSV 元数据测试：V1.1 身份/档位/异常/0x89 状态保留，以及旧 CSV 兼容。
import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as csv from '../../src/core/csv';
import * as rec from '../../src/core/recording';
import type { BoardSnapshot, ProfileStatusSnapshot, RecordingAnomalies, SessionSnapshot } from '../../src/app/domain';

const FIX = fileURLToPath(new URL('../fixtures/csv/', import.meta.url));
const REC_FIX = fileURLToPath(new URL('../fixtures/recording/', import.meta.url));
const SCENARIOS = JSON.parse(fs.readFileSync(path.join(FIX, 'scenarios.json'), 'utf8')) as {
  scenarios: Array<{ id: string; recording: string; selection: Record<string, unknown>; name: string; golden: string; column_count: number; bytes: number }>;
};
const SENSOR_SCENARIO = SCENARIOS.scenarios.find((s) => s.id === '9x9_sensor_wide')!;

function enc(s: string): Uint8Array { return new TextEncoder().encode(s); }
function dec(b: Uint8Array): string { return new TextDecoder().decode(b); }
async function blobBytes(blob: Blob): Promise<Uint8Array> { return new Uint8Array(await blob.arrayBuffer()); }
function concatBytes(parts: Uint8Array[]): Uint8Array {
  let total = 0; for (const p of parts) total += p.length;
  const out = new Uint8Array(total); let off = 0;
  for (const p of parts) { out.set(p, off); off += p.length; }
  return out;
}
async function runBlob(source: csv.CsvSource, selection: Record<string, unknown>, name: string) {
  const destination = csv.createBlobDestination();
  const result = await csv.runCsvExport({
    source, selection, name, destination, yieldEvery: 0,
    wallNow: () => Date.UTC(2026, 11, 30, 0, 0, 0), namingTimeZoneOffsetMinutes: 480,
  });
  const blobs = destination.getBlobs();
  const byName = new Map(blobs.map((b) => [b.fileName, b]));
  const bytes = new Map<string, Uint8Array>();
  for (const b of blobs) bytes.set(b.fileName, await blobBytes(b.blob));
  return { result, blobs, byName, bytes };
}

function fixtureFiles(): Record<string, Uint8Array> {
  const files: Record<string, Uint8Array> = {};
  for (const f of ['manifest.json', 'frames.bin', 'index.jsonl', 'temps.jsonl']) files[f] = new Uint8Array(fs.readFileSync(path.join(REC_FIX, 'main', f)));
  return files;
}
function fixtureSource(name = 'main'): csv.CsvSource {
  const archive = rec.readRecordingArchive(fixtureFiles(), { name, verifyFrames: true });
  return rec.createRecordingCsvSource(archive, { name });
}

/** Build the desktop-shaped V1.1 manifest (same fields as A's engine.py/recorder.py emit) from the old main fixture. */
function v11Manifest(): Record<string, any> {
  const base = JSON.parse(dec(fixtureFiles()['manifest.json']!)) as Record<string, any>;
  base.app_version = '1.1.0';
  base.board = {
    ...base.board,
    source: 'serial', model: 1, alias: 'H743 bench', board_id: 'L1', app_version: '1.1.0', hw_revision: 'V1-mini',
    target_mcu: 'H743VI', observed_mcu: 'H743VI', identity_status: 1, layout_id: 1,
    identity: {
      target: 2, observed: 2, status: 1, flash_kib: 2048, dev_id: 1104, rev_id: 8195, layout_id: 1,
      target_name: 'H743VI', observed_name: 'H743VI', consistent: true, conflict: false,
    },
  };
  base.session = {
    ...base.session,
    sid: 9, boot: 123, profile_id: 11, profile_rev: 7, owner_port: 'USB1', protocol_minor: 1,
    mhz_req: 100000, mhz_ack: 100000, mode: 2,
    strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_mode: 2,
    acquisition_profile_flags: 4, acquisition_profile_span_us: 9920, acquisition_profile_integ_ns: 51000,
    acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar',
    timestamp_meaning: 'group_first_scan_start', layout_id: 1, identity_status: 1,
  };
  base.info_by_role['1'] = {
    ...base.info_by_role['1'],
    app_version: '1.1.0',
    identity: base.board.identity,
    profile_table: { format: 1, version: 1, count: 2, valid: true, problem: '', entries: [
      { id: 1, mode: 2, n: 32, flags: 4, actual_mhz: 10000, span_us: 63920, integ_ns: 51000 },
      { id: 4, mode: 2, n: 5, flags: 4, actual_mhz: 100000, span_us: 9920, integ_ns: 51000 },
    ] },
  };
  base.anomalies = {
    saturated: 2, overrange: 1, invalid: 3, reserved: 4, dropped_frames: 1, invalid_frames: 2,
    discarded_groups: 1, matrices_total: 20, invalid_points: 150, fault: 0, end_reason: 'user_stop',
  };
  base.profile_status = {
    boot: 123, table_version: 1, id: 4, n: 5, actual_mhz: 100000, matrices_total: 20, discarded_groups: 1,
    invalid_points: 150, tx_high_water: 4, max_convert_us: 37, sid: 9,
    captured_utc: '2027-01-01T00:00:01Z', captured_epoch_us: 1798761601000000,
  };
  base.end_reason = 'user_stop';
  return base;
}

function v11Source(): { archive: rec.RecordingArchive; source: csv.CsvSource } {
  const files = fixtureFiles();
  files['manifest.json'] = enc(JSON.stringify(v11Manifest(), null, 1));
  const archive = rec.readRecordingArchive(files, { name: 'main', verifyFrames: true });
  const source = rec.createRecordingCsvSource(archive, { name: 'main' });
  return { archive, source };
}

const V11_BOARD: BoardSnapshot = {
  key: 'sim:l1:test', label: 'H743 L1 模拟', model: 1, modelLabel: 'L1 V1-mini', rows: 12, cols: 12, mapId: 1,
  protocolMinor: 1, sourceKind: 'sim', simulated: true, role: 1, firmwareVersion: '1.1.0', hardwareVersion: 'V1-mini', boot: 123,
  target: 2, observed: 2, identityStatus: 1, layoutId: 1, devId: 0x0450, revId: 0x2003, flashKiB: 2048, protocolVersion: '1.1',
};
const V11_SESSION: SessionSnapshot = {
  sid: 9, mode: 2, direction: 'FWD', requestedMhz: 100000, ackMhz: 100000,
  startedUtc: '2027-01-01T00:00:00Z', startedEpochUs: 1798761600000000, single: false,
  profileId: 4, profileN: 5, profileFlags: 4, strategy: 'precision', polarity: 'bipolar',
  spanUs: 9920, integNs: 51000, actualMhz: 100000, tableVersion: 1,
};
const V11_ANOMALIES: RecordingAnomalies = {
  saturated: 2, overrange: 1, invalid: 3, reserved: 4, droppedFrames: 1, invalidFrames: 2,
  discardedGroups: 1, matricesTotal: 20, invalidPoints: 150, fault: 0, endReason: 'user_stop',
};
const V11_STATUS: ProfileStatusSnapshot = {
  boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000, matricesTotal: 20, discardedGroups: 1,
  invalidPoints: 150, txHighWater: 4, maxConvertUs: 37, sid: 9,
};

// ===========================================================================
// 1. Old records: metadata shape unchanged
// ===========================================================================
describe('legacy CSV metadata compatibility', () => {
  it('old desktop fixture export metadata has no V1.1 keys and rate matches the old golden shape', async () => {
    const source = fixtureSource();
    const { result, bytes } = await runBlob(source, SENSOR_SCENARIO.selection, SENSOR_SCENARIO.name);
    expect(result.ok).toBe(true);
    const meta = result.metadata as Record<string, any>;
    for (const k of ['target', 'observed', 'identity_status', 'identity_consistent', 'layout_id', 'dev_id', 'rev_id', 'flash_kib', 'protocol_version', 'identity']) {
      expect(meta.record.board, 'legacy record.board should not add ' + k).not.toHaveProperty(k);
    }
    for (const k of ['strategy', 'acquisition_profile_id', 'acquisition_profile_n', 'acquisition_profile_mode', 'acquisition_profile_flags', 'acquisition_profile_span_us', 'acquisition_profile_integ_ns', 'acquisition_profile_table_version', 'acquisition_profile_actual_mhz', 'polarity', 'timestamp_meaning']) {
      expect(meta.record.session, 'legacy record.session should not add ' + k).not.toHaveProperty(k);
    }
    expect(meta.record).not.toHaveProperty('anomalies');
    expect(meta.record).not.toHaveProperty('profile_status');
    expect(meta.record.rate).toEqual({
      requested_hz: 500, ack_hz: 500, mode: 2,
      raw_frame: { rows: 12, cols: 12, wire_bytes: 306, note: meta.record.rate.raw_frame.note },
      source: 'recording manifest session (mhz_req/mhz_ack are milli-Hz)',
    });
    expect(meta.record.rate).not.toHaveProperty('profile');
    expect(meta.export.rate).not.toHaveProperty('profile');
    // CSV data bytes and column count are untouched.
    const csvBytes = bytes.get(SENSOR_SCENARIO.name + '.csv')!;
    const goldenBytes = new Uint8Array(fs.readFileSync(path.join(FIX, SENSOR_SCENARIO.golden)));
    expect(Buffer.compare(Buffer.from(csvBytes), Buffer.from(goldenBytes))).toBe(0);
    const header = dec(csvBytes).replace(/^\uFEFF/, '').split('\r\n')[0]!;
    expect(header.split(',').length).toBe(86);
  });

  it('old desktop zip and old web recording still export CSV without V1.1 metadata', async () => {
    const zip = new Uint8Array(fs.readFileSync(path.join(REC_FIX, 'main_desktop_recording.zip')));
    const archive = rec.readRecordingZip(zip, { name: 'main' });
    const { meta, frames, temps } = csv.importArchiveToLocal(archive, 'main', 'zip');
    const source = csv.buildWebRecordingCsvSource(meta, frames, temps);
    const { result, bytes } = await runBlob(source, SENSOR_SCENARIO.selection, SENSOR_SCENARIO.name);
    expect(result.ok).toBe(true);
    const outMeta = result.metadata as Record<string, any>;
    expect(outMeta.record).not.toHaveProperty('anomalies');
    expect(outMeta.record).not.toHaveProperty('profile_status');
    expect(outMeta.record.board).not.toHaveProperty('identity');
    expect(outMeta.record.session).not.toHaveProperty('acquisition_profile_id');
    expect(outMeta.record.rate).not.toHaveProperty('profile');
    const csvBytes = bytes.get(SENSOR_SCENARIO.name + '.csv')!;
    const goldenBytes = new Uint8Array(fs.readFileSync(path.join(FIX, SENSOR_SCENARIO.golden)));
    expect(Buffer.compare(Buffer.from(csvBytes), Buffer.from(goldenBytes))).toBe(0);
  });
});

// ===========================================================================
// 2. V1.1 metadata preserved in CSV record section
// ===========================================================================
describe('V1.1 CSV metadata preservation', () => {
  it('keeps identity, profile, polarity, N, span, actual mHz, anomalies and 0x89 status while CSV bytes stay unchanged', async () => {
    const { source } = v11Source();
    const { result, bytes } = await runBlob(source, SENSOR_SCENARIO.selection, SENSOR_SCENARIO.name);
    expect(result.ok).toBe(true);
    const meta = result.metadata as Record<string, any>;
    // Board identity / protocol fields.
    expect(meta.record.board).toMatchObject({
      target_mcu: 'H743VI', observed_mcu: 'H743VI', identity_status: 1, layout_id: 1,
      identity_consistent: true, identity_conflict: false,
    });
    expect(meta.record.board).not.toHaveProperty('target');
    expect(meta.record.board.identity).toEqual({
      target: 2, observed: 2, status: 1, flash_kib: 2048, dev_id: 1104, rev_id: 8195, layout_id: 1,
      target_name: 'H743VI', observed_name: 'H743VI', consistent: true, conflict: false,
    });
    // Session acquisition metadata; hardware mapping profile_id stays separate.
    expect(meta.record.session).toMatchObject({
      sid: 9, boot: 123, mode: 2, mhz_req: 100000, mhz_ack: 100000, profile_id: 11, profile_rev: 7, protocol_minor: 1,
      strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_mode: 2,
      acquisition_profile_flags: 4, acquisition_profile_span_us: 9920, acquisition_profile_integ_ns: 51000,
      acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar',
      timestamp_meaning: 'group_first_scan_start', layout_id: 1, identity_status: 1,
    });
    expect(meta.record.session.acquisition_profile_id).not.toBe(meta.record.session.profile_id);
    // Rate profile block (desktop _safe_rate shape).
    expect(meta.record.rate.requested_hz).toBe(100);
    expect(meta.record.rate.ack_hz).toBe(100);
    expect(meta.record.rate.profile).toEqual({
      strategy: 'precision', id: 4, n: 5, mode: 2, flags: 4, table_version: 1,
      actual_mhz: 100000, actual_hz: 100, span_us: 9920, integ_ns: 51000,
      polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start',
    });
    expect(meta.record.rate.layout_id).toBe(1);
    expect(meta.record.rate.identity_status).toBe(1);
    expect(meta.export.rate.profile).toEqual(meta.record.rate.profile);
    // Anomalies and 0x89 profile status.
    expect(meta.record.anomalies).toEqual({
      saturated: 2, overrange: 1, invalid: 3, reserved: 4, dropped_frames: 1, invalid_frames: 2,
      discarded_groups: 1, matrices_total: 20, invalid_points: 150, fault: 0, end_reason: 'user_stop',
    });
    expect(meta.record.anomalies).not.toHaveProperty('display_skipped');
    expect(meta.record.profile_status).toEqual({
      boot: 123, table_version: 1, id: 4, n: 5, actual_mhz: 100000, matrices_total: 20, discarded_groups: 1,
      invalid_points: 150, tx_high_water: 4, max_convert_us: 37, sid: 9,
      captured_utc: '2027-01-01T00:00:01Z', captured_epoch_us: 1798761601000000,
    });
    // CSV data bytes and column count are identical to the old desktop golden.
    const csvBytes = bytes.get(SENSOR_SCENARIO.name + '.csv')!;
    const goldenBytes = new Uint8Array(fs.readFileSync(path.join(FIX, SENSOR_SCENARIO.golden)));
    expect(Buffer.compare(Buffer.from(csvBytes), Buffer.from(goldenBytes))).toBe(0);
    const header = dec(csvBytes).replace(/^\uFEFF/, '').split('\r\n')[0]!;
    expect(header.split(',').length).toBe(86);
    expect(meta.export.row_count.data_rows).toBe(10);
  });

  it('imports a desktop V1.1 recording/zip and exports the same metadata', async () => {
    const files = fixtureFiles();
    files['manifest.json'] = enc(JSON.stringify(v11Manifest(), null, 1));
    const archive = rec.readRecordingArchive(files, { name: 'main', verifyFrames: true });
    const { meta, frames, temps } = csv.importArchiveToLocal(archive, 'main', 'zip');
    const source = csv.buildWebRecordingCsvSource(meta, frames, temps);
    const { result, bytes } = await runBlob(source, SENSOR_SCENARIO.selection, SENSOR_SCENARIO.name);
    expect(result.ok).toBe(true);
    const outMeta = result.metadata as Record<string, any>;
    expect(outMeta.record.board.identity).toMatchObject({ target: 2, observed: 2, status: 1, flash_kib: 2048, dev_id: 1104, rev_id: 8195, layout_id: 1 });
    expect(outMeta.record.session).toMatchObject({ acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_span_us: 9920 });
    expect(outMeta.record.rate.profile).toMatchObject({ id: 4, n: 5, actual_hz: 100, polarity: 'bipolar' });
    expect(outMeta.record.anomalies).toMatchObject({ saturated: 2, dropped_frames: 1, matrices_total: 20 });
    expect(outMeta.record.profile_status).toMatchObject({ id: 4, n: 5, tx_high_water: 4 });
    // Same CSV bytes as the golden: metadata-only additions never alter data cells.
    const csvBytes = bytes.get(SENSOR_SCENARIO.name + '.csv')!;
    const goldenBytes = new Uint8Array(fs.readFileSync(path.join(FIX, SENSOR_SCENARIO.golden)));
    expect(Buffer.compare(Buffer.from(csvBytes), Buffer.from(goldenBytes))).toBe(0);
  });
});

// ===========================================================================
// 3. Current-frame CSV metadata
// ===========================================================================
describe('current-frame CSV V1.1 metadata', () => {
  function codes(): Uint16Array {
    const c = new Uint16Array(144); c.fill(1000); c[0] = 0xfffd; c[1] = 65001; return c;
  }
  const capture = {
    codes: codes(), frameIndex: 0, seq: 0, deviceUs: 31000, hostRelUs: 0, hostEpochUs: 1798761600000000,
  };

  it('writes board/session/rate.profile/anomalies/profile_status for a V1.1 snapshot', async () => {
    const source = csv.buildCurrentFrameCsvSource({
      ...capture, board: V11_BOARD, session: V11_SESSION, mapping: null, name: 'v11 frame',
      recordId: 'rec_v11', sourceKindLabel: 'simulated_current_frame',
      anomalies: V11_ANOMALIES, profileStatus: V11_STATUS,
    });
    const { result, bytes } = await runBlob(source, { content: 'frame', layout: 'wide' }, 'v11_frame');
    expect(result.ok).toBe(true);
    const meta = result.metadata as Record<string, any>;
    expect(meta.record.frozen).toBe(true);
    expect(meta.record.board).toMatchObject({
      target: 2, observed: 2, identity_status: 1, layout_id: 1, dev_id: 1104, rev_id: 8195, flash_kib: 2048,
      protocol_version: '1.1', identity_consistent: true, identity_conflict: false,
    });
    expect(meta.record.board.identity).toEqual({ target: 2, observed: 2, status: 1, flash_kib: 2048, dev_id: 1104, rev_id: 8195, layout_id: 1, consistent: true, conflict: false });
    expect(meta.record.session).toMatchObject({
      strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_mode: 2,
      acquisition_profile_flags: 4, acquisition_profile_span_us: 9920, acquisition_profile_integ_ns: 51000,
      acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar',
      timestamp_meaning: 'group_first_scan_start', layout_id: 1, identity_status: 1,
    });
    expect(meta.record.rate).toMatchObject({ requested_hz: 100, ack_hz: 100, mode: 2, layout_id: 1, identity_status: 1 });
    expect(meta.record.rate.profile).toEqual({
      strategy: 'precision', id: 4, n: 5, mode: 2, flags: 4, table_version: 1,
      actual_mhz: 100000, actual_hz: 100, span_us: 9920, integ_ns: 51000,
      polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start',
    });
    expect(meta.record.anomalies).toEqual({
      saturated: 2, overrange: 1, invalid: 3, reserved: 4, dropped_frames: 1, invalid_frames: 2,
      discarded_groups: 1, matrices_total: 20, invalid_points: 150, fault: 0, end_reason: 'user_stop',
    });
    expect(meta.record.profile_status).toMatchObject({ id: 4, n: 5, matrices_total: 20, tx_high_water: 4 });
    const csvBytes = bytes.get('v11_frame.csv')!;
    const header = dec(csvBytes).replace(/^\uFEFF/, '').split('\r\n')[0]!;
    expect(header.split(',').length).toBe(5 + 144);
    expect(dec(csvBytes).replace(/^\uFEFF/, '').split('\r\n').length).toBe(3); // header + 1 row + trailing CRLF
  });

  it('old snapshot keeps the pre-V1.1 metadata shape', async () => {
    const legacyBoard: BoardSnapshot = {
      key: 'sim:l1:old', label: 'Legacy L1', model: 1, modelLabel: 'L1 V1-mini', rows: 12, cols: 12, mapId: 1,
      protocolMinor: 1, sourceKind: 'sim', simulated: true, role: 1, firmwareVersion: '1.0.2', hardwareVersion: 'V1-mini', boot: 7,
    };
    const legacySession: SessionSnapshot = {
      sid: 3, mode: 2, direction: 'FWD', requestedMhz: 500000, ackMhz: 500000,
      startedUtc: '2026-12-31T00:00:00Z', startedEpochUs: 1798675200000000, single: false,
    };
    const source = csv.buildCurrentFrameCsvSource({
      ...capture, board: legacyBoard, session: legacySession, mapping: null, name: 'legacy frame',
    });
    const { result } = await runBlob(source, { content: 'frame', layout: 'wide' }, 'legacy_frame');
    expect(result.ok).toBe(true);
    const meta = result.metadata as Record<string, any>;
    expect(meta.record.board).not.toHaveProperty('identity');
    expect(meta.record.board).not.toHaveProperty('target');
    expect(meta.record.board).not.toHaveProperty('protocol_version');
    expect(meta.record.session).not.toHaveProperty('strategy');
    expect(meta.record.session).not.toHaveProperty('acquisition_profile_id');
    expect(meta.record.rate).not.toHaveProperty('profile');
    expect(meta.record).not.toHaveProperty('anomalies');
    expect(meta.record).not.toHaveProperty('profile_status');
  });
});
