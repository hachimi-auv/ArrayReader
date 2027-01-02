// Round 8 recording V1.1 tests: domain fields, anomaly counters, profile status, manifest/zip roundtrip and legacy compatibility.
// 第 8 轮录制 V1.1 测试：领域字段、异常计数、档位状态、manifest/ZIP 往返与旧档兼容。
import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as rec from '../../src/core/recording';
import * as csv from '../../src/core/csv';
import type {
  BoardSnapshot, ProfileStatusSnapshot, RecordingAnomalies, RecordingMeta, SessionSnapshot, StoredFrame, TempEventRecord,
} from '../../src/app/domain';

const REC_FIX = fileURLToPath(new URL('../fixtures/recording/', import.meta.url));
function readFixedFiles(dir: string): Record<string, Uint8Array> {
  const files: Record<string, Uint8Array> = {};
  for (const f of ['manifest.json', 'frames.bin', 'index.jsonl', 'temps.jsonl']) files[f] = new Uint8Array(fs.readFileSync(path.join(dir, f)));
  return files;
}
function enc(s: string): Uint8Array { return new TextEncoder().encode(s); }
function dec(b: Uint8Array): string { return new TextDecoder().decode(b); }

const V11_BOARD: BoardSnapshot = {
  key: 'sim:l1:test', label: 'H743 L1 模拟', model: 1, modelLabel: 'L1 V1-mini', rows: 12, cols: 12, mapId: 1,
  protocolMinor: 1, sourceKind: 'sim', simulated: true, role: 1, firmwareVersion: '1.1.0', hardwareVersion: 'V1-mini',
  boot: 123, temperatureSourceKinds: [1], temperatureSourceLabels: ['T1'],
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
  discardedGroups: 1, matricesTotal: 20, invalidPoints: 150, fault: 4, endReason: 'session_lost',
};
const V11_PROFILE_STATUS: ProfileStatusSnapshot = {
  boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000, matricesTotal: 20, discardedGroups: 1,
  invalidPoints: 150, txHighWater: 4, maxConvertUs: 37, sid: 9, capturedUtc: '2027-01-01T00:00:01Z', capturedEpochUs: 1798761601000000,
};

function makeFrame(index: number, seq: number, deviceUs: number, hostRelUs: number, codes: Uint16Array): StoredFrame {
  return { index, seq, deviceUsRaw: deviceUs, hostRelUs, hostEpochUs: 1798761600000000 + hostRelUs, codes };
}
function frameCodes(fill = 1000): Uint16Array {
  const codes = new Uint16Array(144); codes.fill(fill);
  codes[0] = 0xfffd; codes[1] = 0xfffe; codes[2] = 0xffff; codes[3] = 65001; codes[4] = 0xfffc;
  return codes;
}

function legacyMeta(overrides: Partial<RecordingMeta> = {}): RecordingMeta {
  return {
    id: 'rec_legacy_1', blobId: 'rec_legacy_1', format: 'arrayreader.web.recording/1', status: 'saved', origin: 'web',
    name: 'Legacy recording', notes: '', createdAt: '2026-12-31T00:00:00Z', endedAt: '2026-12-31T00:00:01Z', savedAt: '2026-12-31T00:00:02Z',
    sourceKind: 'sim', simulated: true,
    board: {
      key: 'sim:l1:old', label: 'Legacy L1', model: 1, modelLabel: 'L1 V1-mini', rows: 12, cols: 12, mapId: 1,
      protocolMinor: 1, sourceKind: 'sim', simulated: true, role: 1, firmwareVersion: '1.0.2', hardwareVersion: 'V1-mini', boot: 7,
    },
    session: { sid: 3, mode: 2, direction: 'FWD', requestedMhz: 100000, ackMhz: 100000, startedUtc: '2026-12-31T00:00:00Z', startedEpochUs: 1798675200000000, single: false },
    mapping: null,
    tempSources: [{ sourceId: 1, kind: 1, periodMs: 1000 }],
    frameCount: 2, droppedFrames: 0, durationSeconds: 0.01,
    firstHostRelUs: 0, lastHostRelUs: 10000, firstHostEpochUs: 1798675200000000, lastHostEpochUs: 1798675200010000,
    startDeviceUsRaw: 0, lastDeviceUsRaw: 10000, estimatedBytes: 800, defaultColumns: 149, dataLength: 288,
    firstFrameIndex: 0, lastFrameIndex: 1,
    ...overrides,
  };
}

function v11Meta(overrides: Partial<RecordingMeta> = {}): RecordingMeta {
  return legacyMeta({
    id: 'rec_v11_1', blobId: 'rec_v11_1', name: 'H743 precision x5', board: V11_BOARD, session: V11_SESSION,
    anomalies: { ...V11_ANOMALIES }, profileStatus: { ...V11_PROFILE_STATUS },
    ...overrides,
  });
}

function legacyFrames(): StoredFrame[] {
  const a = new Uint16Array(144); a.fill(1000);
  const b = new Uint16Array(144); b.fill(1001);
  return [makeFrame(0, 10, 0, 0, a), makeFrame(1, 11, 10000, 10000, b)];
}
function v11Frames(): StoredFrame[] {
  const codes = frameCodes();
  return [makeFrame(0, 0, 31000, 0, codes.slice()), makeFrame(1, 1, 131000, 100000, frameCodes()), makeFrame(2, 2, 231000, 200000, frameCodes())];
}

// ===========================================================================
// 1. Old archives / old web metadata stay byte- and key-compatible
// ===========================================================================
describe('legacy recording compatibility', () => {
  it('keeps old desktop fixture readable and its manifest unchanged after re-serialization', () => {
    const files = readFixedFiles(path.join(REC_FIX, 'main'));
    const archive = rec.readRecordingArchive(files, { name: 'main', verifyFrames: true });
    expect(archive.index.length).toBe(10);
    const round = rec.archiveToFiles(archive);
    expect(rec.parseJsonBigInts(dec(round['manifest.json']))).toEqual(archive.manifest);
    const again = rec.readRecordingArchive(round, { name: 'main', verifyFrames: true });
    expect(again.manifest).toEqual(archive.manifest);
    expect(rec.recordingSummary(archive)).toMatchObject({ rows: 12, cols: 12, frames: 10, temp_events: 5 });
  });

  it('reads the old desktop zip fixture and keeps all frames', () => {
    const zip = new Uint8Array(fs.readFileSync(path.join(REC_FIX, 'main_desktop_recording.zip')));
    const archive = rec.readRecordingZip(zip, { name: 'desktop-zip' });
    expect(archive.index.length).toBe(10);
    expect(archive.frames.length).toBe(3060);
    expect(archive.manifest.board && (archive.manifest.board as Record<string, unknown>).uid_hex).toBe('0000A1B2');
  });

  it('legacy web meta exports no V1.1 keys (writes readable arrayreader.recording/1)', () => {
    const frames = legacyFrames();
    const meta = legacyMeta();
    const manifest = csv.buildWebManifest(meta);
    expect(manifest.schema).toBe('arrayreader.recording/1');
    const board = manifest.board as Record<string, unknown>;
    for (const k of ['target', 'observed', 'identity_status', 'layout_id', 'dev_id', 'rev_id', 'flash_kib', 'protocol_version', 'identity', 'identity_consistent', 'identity_conflict']) {
      expect(board, 'legacy board should not add ' + k).not.toHaveProperty(k);
    }
    const session = manifest.session as Record<string, unknown>;
    for (const k of ['strategy', 'acquisition_profile_id', 'acquisition_profile_n', 'acquisition_profile_mode', 'acquisition_profile_flags', 'acquisition_profile_span_us', 'acquisition_profile_integ_ns', 'acquisition_profile_table_version', 'acquisition_profile_actual_mhz', 'polarity', 'timestamp_meaning', 'layout_id', 'identity_status']) {
      expect(session, 'legacy session should not add ' + k).not.toHaveProperty(k);
    }
    expect(manifest).not.toHaveProperty('anomalies');
    expect(manifest).not.toHaveProperty('profile_status');
    expect(manifest).not.toHaveProperty('end_reason');
    const info = (manifest.info_by_role as Record<string, Record<string, unknown>>)['1']!;
    expect(info).not.toHaveProperty('identity');
    const archive = csv.buildWebRecordingArchive(meta, frames, []);
    const files = rec.archiveToFiles(archive);
    const back = rec.readRecordingArchive(files, { verifyFrames: true });
    expect(back.index.length).toBe(2);
    expect(back.manifest).toEqual(archive.manifest);
  });
});

// ===========================================================================
// 2. Anomaly counters and helpers
// ===========================================================================
describe('anomaly counters', () => {
  it('tallies R16 special codes only into saturated/overrange/invalid/reserved', () => {
    expect(rec.tallyFrameAnomalies([0, 1, 65000, 32000, 0xfffd, 0xfffe, 0xffff, 65001, 0xfffc])).toEqual({
      saturated: 1, overrange: 1, invalid: 1, reserved: 2,
    });
    expect(rec.tallyFrameAnomalies(new Uint16Array(0))).toEqual({ saturated: 0, overrange: 0, invalid: 0, reserved: 0 });
    const codes = frameCodes();
    const a = rec.emptyAnomalies();
    rec.addFrameAnomalies(a, codes);
    rec.addFrameAnomalies(a, codes);
    expect(a).toMatchObject({ saturated: 2, overrange: 2, invalid: 2, reserved: 4, droppedFrames: 0, invalidFrames: 0 });
    expect(Object.keys(a)).not.toContain('displaySkipped');
  });

  it('normalizes snake/camel input, runtime metrics and finish fields', () => {
    const fromSnake = rec.normalizeAnomalies({ saturated: 1, overrange: 2, invalid: 3, reserved: 4, dropped_frames: 5, invalid_frames: 6, discarded_groups: 7, matrices_total: 8, invalid_points: 9, fault: 4, end_reason: 'session_lost' });
    expect(fromSnake).toEqual({ saturated: 1, overrange: 2, invalid: 3, reserved: 4, droppedFrames: 5, invalidFrames: 6, discardedGroups: 7, matricesTotal: 8, invalidPoints: 9, fault: 4, endReason: 'session_lost' });
    const fromCamel = rec.normalizeAnomalies({ droppedFrames: 2, invalidFrames: 1, fault: null });
    expect(fromCamel.droppedFrames).toBe(2);
    expect(fromCamel.fault).toBeNull();
    const metric = rec.anomaliesFromRuntime({ droppedFrames: 3, invalidFrames: 2 }, { saturated: 1 });
    expect(metric).toMatchObject({ saturated: 1, droppedFrames: 3, invalidFrames: 2 });
    const finished = rec.finishAnomalies(metric, { endReason: 'rate_change', fault: 4, profileStatus: V11_PROFILE_STATUS });
    expect(finished).toMatchObject({ saturated: 1, droppedFrames: 3, invalidFrames: 2, endReason: 'rate_change', fault: 4, discardedGroups: 1, matricesTotal: 20, invalidPoints: 150 });
    const updated = rec.updateAnomalies(rec.emptyAnomalies(), { saturated: 2, endReason: 'user_stop' });
    expect(updated).toMatchObject({ saturated: 2, invalid: 0, endReason: 'user_stop' });
  });

  it('serializes snake_case blocks and round-trips through dict parsers', () => {
    const dict = rec.anomaliesToDict(V11_ANOMALIES)!;
    expect(dict).toEqual({
      saturated: 2, overrange: 1, invalid: 3, reserved: 4, dropped_frames: 1, invalid_frames: 2,
      discarded_groups: 1, matrices_total: 20, invalid_points: 150, fault: 4, end_reason: 'session_lost',
    });
    expect(rec.anomaliesFromDict(dict)).toEqual(V11_ANOMALIES);
    expect(rec.anomaliesFromDict(null)).toBeUndefined();
    const statusDict = rec.profileStatusToDict(V11_PROFILE_STATUS)!;
    expect(statusDict).toEqual({
      boot: 123, table_version: 1, id: 4, n: 5, actual_mhz: 100000, matrices_total: 20,
      discarded_groups: 1, invalid_points: 150, tx_high_water: 4, max_convert_us: 37,
      sid: 9, captured_utc: '2027-01-01T00:00:01Z', captured_epoch_us: 1798761601000000,
    });
    expect(rec.profileStatusFromDict(statusDict)).toEqual(V11_PROFILE_STATUS);
    expect(rec.profileStatusFromDict(null)).toBeUndefined();
    const minStatus: ProfileStatusSnapshot = { boot: 1, tableVersion: 1, id: 0, n: 0, actualMhz: 0, matricesTotal: 0, discardedGroups: 0, invalidPoints: 0, txHighWater: 0, maxConvertUs: 0 };
    expect(rec.profileStatusToDict(minStatus)).toEqual({ boot: 1, table_version: 1, id: 0, n: 0, actual_mhz: 0, matrices_total: 0, discarded_groups: 0, invalid_points: 0, tx_high_water: 0, max_convert_us: 0 });
  });
});

// ===========================================================================
// 3. Identity / profile mapping helpers
// ===========================================================================
describe('identity and profile field mapping', () => {
  it('derives protocol feature version without guessing', () => {
    expect(rec.protocolVersionOf({ identityPresent: true, profileTablePresent: false })).toBe('1.1');
    expect(rec.protocolVersionOf({ identityPresent: false, profileTablePresent: true })).toBe('1.1');
    expect(rec.protocolVersionOf({ identityPresent: false, profileTablePresent: false })).toBe('1.0');
    expect(rec.protocolVersionOf(null)).toBeNull();
    expect(rec.protocolVersionOf(null, '1.0')).toBe('1.0');
  });

  it('fills BoardSnapshot V1.1 fields directly from protocol Info identity', () => {
    const info = {
      identity: { format: 1, target: 2, observed: 2, status: 1, flashKiB: 2048, devId: 0x0450, revId: 0x2003, layoutId: 1 },
      identityPresent: true, profileTablePresent: true, firmwareVersion: '1.1.0',
    };
    expect(rec.boardV11FromInfo(info)).toEqual({ target: 2, observed: 2, identityStatus: 1, layoutId: 1, devId: 0x0450, revId: 0x2003, flashKiB: 2048, protocolVersion: '1.1' });
    // Legacy firmware (identity/profile table absent) -> protocolVersion 1.0 only, no guessed identity.
    expect(rec.boardV11FromInfo({ identity: null, identityPresent: false, profileTablePresent: false, firmwareVersion: '1.0.2' })).toEqual({ protocolVersion: '1.0' });
    expect(rec.boardV11FromInfo(null)).toEqual({});
  });

  it('maps board identity into snake_case + desktop-compatible identity doc', () => {
    const d = rec.boardV11ToDict(V11_BOARD);
    expect(d).toMatchObject({
      target: 2, observed: 2, identity_status: 1, layout_id: 1, dev_id: 0x0450, rev_id: 0x2003, flash_kib: 2048, protocol_version: '1.1',
      identity_consistent: true, identity_conflict: false,
    });
    expect(d.identity).toEqual({ target: 2, observed: 2, status: 1, flash_kib: 2048, dev_id: 0x0450, rev_id: 0x2003, layout_id: 1, consistent: true, conflict: false });
    const conflict = rec.boardV11ToDict({ ...V11_BOARD, target: 2, observed: 1, identityStatus: 2, flashKiB: 128, protocolVersion: '1.1' });
    expect(conflict.identity_consistent).toBe(false);
    expect(conflict.identity_conflict).toBe(true);
    expect((conflict.identity as Record<string, unknown>).conflict).toBe(true);
    const unverified = rec.boardV11ToDict({ ...V11_BOARD, target: 2, observed: 0, identityStatus: 0 });
    expect(unverified.identity_consistent).toBe(false);
    expect(unverified.identity_conflict).toBe(false);
    // No identity -> no V1.1 keys at all.
    const plain = rec.boardV11ToDict({ ...V11_BOARD, target: undefined, observed: undefined, identityStatus: undefined, layoutId: undefined, devId: undefined, revId: undefined, flashKiB: undefined, protocolVersion: undefined });
    expect(plain).toEqual({});
  });

  it('maps session acquisition profile without colliding with hardware mapping profile_id', () => {
    const s = rec.sessionV11ToDict(V11_SESSION, V11_BOARD);
    expect(s).toEqual({
      strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_mode: 2,
      acquisition_profile_flags: 4, acquisition_profile_span_us: 9920, acquisition_profile_integ_ns: 51000,
      acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar',
      timestamp_meaning: 'group_first_scan_start', layout_id: 1, identity_status: 1,
    });
    expect(s).not.toHaveProperty('profile_id');
    expect(s).not.toHaveProperty('profile_n');
    const legacyV11 = rec.sessionV11ToDict({ ...V11_SESSION, profileId: 0, profileN: 1, profileFlags: 0, strategy: 'low-latency', polarity: 'bipolar', spanUs: 1920, integNs: 51000, actualMhz: 500000, tableVersion: 0 });
    expect(legacyV11).toMatchObject({ strategy: 'low-latency', acquisition_profile_id: 0, acquisition_profile_n: 1, acquisition_profile_mode: 2, acquisition_profile_actual_mhz: 500000, polarity: 'bipolar' });
    const unipolar = rec.sessionV11ToDict({ ...V11_SESSION, profileId: 9, profileFlags: 3, polarity: undefined });
    expect(unipolar.polarity).toBe('unipolar');
  });

  it('parses desktop-shaped board/session dicts back into domain fields', () => {
    const boardRaw = {
      key: 'serial:l1:abc', model: 1, source: 'serial', alias: 'H743', uid_hex: '0000A1B2',
      target_mcu: 'H743VI', observed_mcu: 'H743VI', identity_status: 1, layout_id: 1,
      identity: { target: 2, observed: 2, status: 1, flash_kib: 2048, dev_id: 1104, rev_id: 8195, layout_id: 1, consistent: true, conflict: false },
    };
    const info = { identity: boardRaw.identity, profile_table: { format: 1, version: 1, count: 0, entries: [] } };
    const b = rec.boardV11FromDict(boardRaw, info);
    expect(b).toEqual({ target: 2, observed: 2, identityStatus: 1, layoutId: 1, devId: 1104, revId: 8195, flashKiB: 2048, protocolVersion: '1.1' });
    // identity only in info_by_role (desktop recorder info_to_dict)
    const b2 = rec.boardV11FromDict({ key: 'x' }, { identity: { target: 1, observed: 1, status: 1, flash_kib: 128, dev_id: 1104, rev_id: 4099, layout_id: 1 } });
    expect(b2).toMatchObject({ target: 1, observed: 1, identityStatus: 1, layoutId: 1, flashKiB: 128, protocolVersion: '1.1' });
    // old info (identity/profile_table absent) -> no protocolVersion derived
    expect(rec.boardV11FromDict({ key: 'old' }, { rows: 12, cols: 12 })).toEqual({});
    const sessionRaw = {
      sid: 9, mode: 2, started_utc: '2027-01-01T00:00:00Z', profile_id: 11, profile_rev: 7,
      strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_mode: 2,
      acquisition_profile_flags: 4, acquisition_profile_span_us: 9920, acquisition_profile_integ_ns: 51000,
      acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start',
    };
    const s = rec.sessionV11FromDict(sessionRaw, boardRaw);
    expect(s).toEqual({ profileId: 4, profileN: 5, profileFlags: 4, strategy: 'precision', polarity: 'bipolar', spanUs: 9920, integNs: 51000, actualMhz: 100000, tableVersion: 1 });
    // desktop session.profile_id (hardware mapping) must NOT become acquisition profileId
    const oldSession = rec.sessionV11FromDict({ sid: 1, mode: 2, profile_id: 11, profile_rev: 7 });
    expect(oldSession).toEqual({});
  });
});

// ===========================================================================
// 4. Manifest / archive / zip persistence
// ===========================================================================
describe('V1.1 manifest and archive persistence', () => {
  it('stores identity, profile fields, anomalies and profile status in manifest.json', () => {
    const meta = v11Meta();
    const archive = csv.buildWebRecordingArchive(meta, v11Frames(), []);
    const manifest = archive.manifest;
    expect((manifest.board as Record<string, unknown>)).toMatchObject({
      target: 2, observed: 2, identity_status: 1, layout_id: 1, dev_id: 0x0450, rev_id: 0x2003, flash_kib: 2048, protocol_version: '1.1',
      identity_consistent: true, identity_conflict: false,
    });
    expect(((manifest.board as Record<string, unknown>).identity as Record<string, unknown>)).toMatchObject({ target: 2, observed: 2, status: 1, consistent: true, conflict: false });
    expect((manifest.session as Record<string, unknown>)).toMatchObject({
      sid: 9, mode: 2, boot: 123, strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5,
      acquisition_profile_mode: 2, acquisition_profile_flags: 4, acquisition_profile_span_us: 9920,
      acquisition_profile_integ_ns: 51000, acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000,
      polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start', layout_id: 1, identity_status: 1,
    });
    expect(manifest.anomalies).toEqual({
      saturated: 2, overrange: 1, invalid: 3, reserved: 4, dropped_frames: 1, invalid_frames: 2,
      discarded_groups: 1, matrices_total: 20, invalid_points: 150, fault: 4, end_reason: 'session_lost',
    });
    expect(manifest.profile_status).toEqual({
      boot: 123, table_version: 1, id: 4, n: 5, actual_mhz: 100000, matrices_total: 20, discarded_groups: 1,
      invalid_points: 150, tx_high_water: 4, max_convert_us: 37, sid: 9,
      captured_utc: '2027-01-01T00:00:01Z', captured_epoch_us: 1798761601000000,
    });
    expect(manifest.end_reason).toBe('session_lost');
    expect((manifest.counts as Record<string, unknown>)).toMatchObject({ frames: 3, data_frames: 3, index_rows: 3, gaps: 1 });
    expect(rec.verifyRecordingArchive(archive).ok).toBe(true);
  });

  it('round-trips all stored frames through zip and preserves every frame (no display sampling)', () => {
    const frames = v11Frames();
    const temps: TempEventRecord[] = [];
    const meta = v11Meta({ frameCount: frames.length });
    const archive = csv.buildWebRecordingArchive(meta, frames, temps);
    expect(archive.index.length).toBe(3);
    expect(archive.frames.length).toBe(3 * 306);
    const zip = rec.archiveToZip(archive);
    const back = rec.readRecordingZip(zip, { verifyFrames: true });
    expect(back.index.map((e) => e.seq)).toEqual([0, 1, 2]);
    expect(back.manifest.board).toEqual(archive.manifest.board);
    expect(back.manifest.session).toEqual(archive.manifest.session);
    expect(back.manifest.anomalies).toEqual(archive.manifest.anomalies);
    expect(back.manifest.profile_status).toEqual(archive.manifest.profile_status);
    const source = rec.createRecordingCsvSource(back, { name: 'v11' });
    expect(source.session).toMatchObject({ strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_span_us: 9920 });
    expect(source.manifest.anomalies).toMatchObject({ saturated: 2, dropped_frames: 1 });
    const entries = Array.from(source.iterEntries());
    expect(entries.length).toBe(3);
    expect(Array.from(source.readCodes(entries[0]!)).slice(0, 5)).toEqual([0xfffd, 0xfffe, 0xffff, 65001, 0xfffc]);
  });

  it('keeps V1.1 low-latency legacy session with profileId=0 explicit', () => {
    const meta = v11Meta({ session: { ...V11_SESSION, profileId: 0, profileN: 1, profileFlags: 0, strategy: 'low-latency', polarity: 'bipolar', spanUs: 1920, integNs: 51000, actualMhz: 500000, tableVersion: 0 } });
    const manifest = csv.buildWebManifest(meta);
    expect(manifest.session).toMatchObject({ strategy: 'low-latency', acquisition_profile_id: 0, acquisition_profile_n: 1, acquisition_profile_mode: 2, acquisition_profile_actual_mhz: 500000, polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start' });
  });

  it('supports the flow-style recording sequence: empty -> addFrameAnomalies per stored frame -> finishAnomalies at stop', () => {
    const frames = v11Frames();
    const meta = v11Meta({ anomalies: rec.emptyAnomalies(), profileStatus: null, droppedFrames: 0, frameCount: 0 });
    for (const f of frames) {
      rec.addFrameAnomalies(meta.anomalies!, f.codes);
      meta.frameCount += 1;
    }
    // Simulate one runtime frame-index gap and two invalid frames reported by runtime metrics.
    meta.droppedFrames = 1;
    meta.anomalies!.droppedFrames = meta.droppedFrames;
    meta.anomalies!.invalidFrames = 2;
    meta.profileStatus = { ...V11_PROFILE_STATUS, capturedUtc: '2027-01-01T00:00:05Z' };
    meta.anomalies = rec.finishAnomalies(meta.anomalies, {
      endReason: 'rate_change', fault: 0, droppedFrames: meta.droppedFrames, invalidFrames: 2, profileStatus: meta.profileStatus,
    });
    const manifest = csv.buildWebManifest(meta);
    expect(manifest.anomalies).toEqual({
      saturated: 3, overrange: 3, invalid: 3, reserved: 6, dropped_frames: 1, invalid_frames: 2,
      discarded_groups: 1, matrices_total: 20, invalid_points: 150, fault: 0, end_reason: 'rate_change',
    });
    expect(manifest.end_reason).toBe('rate_change');
    expect(manifest.profile_status).toMatchObject({ id: 4, n: 5, matrices_total: 20, captured_utc: '2027-01-01T00:00:05Z' });
    const archive = csv.buildWebRecordingArchive(meta, frames, []);
    expect(rec.verifyRecordingArchive(archive).ok).toBe(true);
    expect((archive.manifest.counts as Record<string, unknown>).gaps).toBe(1);
    expect(archive.index.length).toBe(3);
    // Roundtrip through CSV metadata still keeps the counters.
    const source = rec.createRecordingCsvSource(rec.readRecordingZip(rec.archiveToZip(archive), { verifyFrames: true }), { name: 'flow-style' });
    expect(source.manifest.anomalies).toMatchObject({ saturated: 3, dropped_frames: 1, invalid_frames: 2, end_reason: 'rate_change' });
  });
});

// ===========================================================================
// 5. Desktop new-format import and web re-export
// ===========================================================================
describe('desktop new-format archive import', () => {
  function desktopNewManifest(): Record<string, unknown> {
    const base = JSON.parse(dec(readFixedFiles(path.join(REC_FIX, 'main'))['manifest.json']!)) as Record<string, unknown>;
    const board = { ...(base.board as Record<string, unknown>) };
    delete board.uid_hex;
    Object.assign(board, {
      source: 'serial', model: 1, alias: 'H743 bench', board_id: 'L1', app_version: '1.1.0', hw_revision: 'V1-mini',
      target_mcu: 'H743VI', observed_mcu: 'H743VI', identity_status: 1, layout_id: 1,
      identity: { target: 2, observed: 2, status: 1, flash_kib: 2048, dev_id: 1104, rev_id: 8195, layout_id: 1, target_name: 'H743VI', observed_name: 'H743VI', consistent: true, conflict: false },
    });
    const session = { ...(base.session as Record<string, unknown>) };
    Object.assign(session, {
      sid: 9, boot: 123, profile_id: 11, profile_rev: 7, owner_port: 'USB1',
      strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_mode: 2,
      acquisition_profile_flags: 4, acquisition_profile_span_us: 9920, acquisition_profile_integ_ns: 51000,
      acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar',
      timestamp_meaning: 'group_first_scan_start', layout_id: 1, identity_status: 1,
      mhz_req: 100000, mhz_ack: 100000,
    });
    const infos = base.info_by_role as Record<string, Record<string, unknown>>;
    infos['1'] = {
      ...infos['1'],
      app_version: '1.1.0', identity: board.identity,
      profile_table: { format: 1, version: 1, count: 2, valid: true, problem: '', entries: [
        { id: 1, mode: 2, n: 32, flags: 4, actual_mhz: 10000, span_us: 63920, integ_ns: 51000 },
        { id: 4, mode: 2, n: 5, flags: 4, actual_mhz: 100000, span_us: 9920, integ_ns: 51000 },
      ] },
    };
    return {
      ...base,
      app_version: '1.1.0',
      status: 'complete',
      board, session, info_by_role: infos,
      anomalies: { saturated: 2, overrange: 1, invalid: 3, reserved: 4, dropped_frames: 1, invalid_frames: 2, discarded_groups: 1, matrices_total: 20, invalid_points: 150, fault: 4, end_reason: 'user_stop' },
      profile_status: { boot: 123, table_version: 1, id: 4, n: 5, actual_mhz: 100000, matrices_total: 20, discarded_groups: 1, invalid_points: 150, tx_high_water: 4, max_convert_us: 37 },
      end_reason: 'user_stop',
    };
  }

  it('imports desktop V1.1 manifest fields into BoardSnapshot/SessionSnapshot/anomalies/profileStatus', () => {
    const files = readFixedFiles(path.join(REC_FIX, 'main'));
    files['manifest.json'] = enc(JSON.stringify(desktopNewManifest(), null, 1));
    const archive = rec.readRecordingArchive(files, { name: 'desktop-v11', verifyFrames: true });
    const { meta, frames, temps } = csv.importArchiveToLocal(archive, 'desktop-v11', 'zip');
    expect(meta.board).toMatchObject({ target: 2, observed: 2, identityStatus: 1, layoutId: 1, protocolVersion: '1.1' });
    expect(meta.board.target).toBe(2);
    expect(meta.board.observed).toBe(2);
    expect(meta.board.devId).toBe(1104);
    expect(meta.board.revId).toBe(8195);
    expect(meta.board.flashKiB).toBe(2048);
    expect(meta.session).toMatchObject({ profileId: 4, profileN: 5, profileFlags: 4, strategy: 'precision', polarity: 'bipolar', spanUs: 9920, integNs: 51000, actualMhz: 100000, tableVersion: 1 });
    // desktop hardware mapping profile_id=11 must not leak into acquisition profileId
    expect(meta.session.profileId).toBe(4);
    expect(meta.anomalies).toMatchObject({ saturated: 2, overrange: 1, invalid: 3, reserved: 4, droppedFrames: 1, invalidFrames: 2, discardedGroups: 1, matricesTotal: 20, invalidPoints: 150, fault: 4, endReason: 'user_stop' });
    expect(meta.droppedFrames).toBe(1);
    expect(meta.profileStatus).toMatchObject({ boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000, matricesTotal: 20, discardedGroups: 1, invalidPoints: 150, txHighWater: 4, maxConvertUs: 37 });
    expect(frames.length).toBe(10);
    expect(meta.desktopManifest).toBeTruthy();
    // Re-exporting the imported archive must preserve the original desktop manifest verbatim.
    expect(csv.buildWebManifest(meta)).toEqual(desktopNewManifest());
    const zip = csv.exportWebRecordingZip(meta, frames, temps);
    const again = rec.readRecordingZip(zip, { verifyFrames: true });
    const orig = desktopNewManifest();
    for (const k of ['schema', 'status', 'board', 'session', 'anomalies', 'profile_status', 'end_reason', 'info_by_role']) {
      expect(again.manifest[k], 'manifest.' + k).toEqual(orig[k]);
    }
    expect((again.manifest.counts as Record<string, unknown>).frames).toBe(10);
  });

  it('imports old desktop manifest without inventing V1.1 fields', () => {
    const archive = rec.readRecordingArchive(readFixedFiles(path.join(REC_FIX, 'main')), { name: 'main', verifyFrames: true });
    const { meta } = csv.importArchiveToLocal(archive, 'main', 'fixture');
    expect(meta.anomalies).toBeUndefined();
    expect(meta.profileStatus).toBeUndefined();
    expect(meta.board.target).toBeUndefined();
    expect(meta.board.observed).toBeUndefined();
    expect(meta.board.identityStatus).toBeUndefined();
    expect(meta.board.protocolVersion).toBeUndefined();
    expect(meta.session.profileId).toBeUndefined();
    expect(meta.session.strategy).toBeUndefined();
    expect(meta.droppedFrames).toBe(0);
  });

  it('marks conflicting identity import consistently', () => {
    const files = readFixedFiles(path.join(REC_FIX, 'main'));
    const manifest = desktopNewManifest() as Record<string, any>;
    manifest.board.identity = { ...manifest.board.identity, observed: 1, status: 2, flash_kib: 128, consistent: false, conflict: true };
    manifest.board.identity_status = 2;
    manifest.board.observed_mcu = 'H750VB';
    manifest.session.identity_status = 2;
    files['manifest.json'] = enc(JSON.stringify(manifest));
    const archive = rec.readRecordingArchive(files, { name: 'conflict', verifyFrames: true });
    const { meta } = csv.importArchiveToLocal(archive, 'conflict', 'zip');
    expect(meta.board).toMatchObject({ target: 2, observed: 1, identityStatus: 2, layoutId: 1, protocolVersion: '1.1' });
    const dict = rec.boardV11ToDict(meta.board);
    expect(dict.identity_consistent).toBe(false);
    expect(dict.identity_conflict).toBe(true);
  });
});

// ===========================================================================
// 6. Current-frame snapshot carries V1.1 fields
// ===========================================================================
describe('current-frame CSV source V1.1 metadata', () => {
  it('includes board/session/anomalies/profile_status only when present', () => {
    const codes = frameCodes();
    const captured = { codes, frameIndex: 0, seq: 0, deviceUs: 31000, hostRelUs: 0, hostEpochUs: 1798761600000000 };
    const v11 = csv.buildCurrentFrameCsvSource({
      ...captured, board: V11_BOARD, session: V11_SESSION, mapping: null, name: 'v11 frame',
      anomalies: V11_ANOMALIES, profileStatus: V11_PROFILE_STATUS,
    });
    expect(v11.manifest.board).toMatchObject({ target: 2, observed: 2, identity_status: 1, layout_id: 1, protocol_version: '1.1' });
    expect(v11.manifest.session).toMatchObject({ strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_span_us: 9920 });
    expect(v11.manifest.anomalies).toMatchObject({ saturated: 2, dropped_frames: 1, end_reason: 'session_lost' });
    expect(v11.manifest.profile_status).toMatchObject({ id: 4, n: 5, matrices_total: 20, tx_high_water: 4 });
    const legacy = csv.buildCurrentFrameCsvSource({
      ...captured, board: legacyMeta().board, session: legacyMeta().session, mapping: null, name: 'legacy frame',
    });
    expect(legacy.manifest).not.toHaveProperty('anomalies');
    expect(legacy.manifest).not.toHaveProperty('profile_status');
    const lb = legacy.manifest.board as Record<string, unknown>;
    expect(lb).not.toHaveProperty('identity');
    expect(lb).not.toHaveProperty('protocol_version');
    const ls = legacy.manifest.session as Record<string, unknown>;
    expect(ls).not.toHaveProperty('strategy');
    expect(ls).not.toHaveProperty('acquisition_profile_id');
  });
});
