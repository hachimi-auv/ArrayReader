// Unit + desktop-fixture tests for web/src/core/recording and the recording -> CSV adapter.
// 运行：npm test -- tests/unit/csv.test.ts tests/unit/recording.test.ts
import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { zipSync } from 'fflate';
import * as rec from '../../src/core/recording';
import * as csv from '../../src/core/csv';

const REC_FIX = fileURLToPath(new URL('../fixtures/recording/', import.meta.url));
const CSV_FIX = fileURLToPath(new URL('../fixtures/csv/', import.meta.url));

function readFixedFiles(dir: string): Record<string, Uint8Array> {
  const files: Record<string, Uint8Array> = {};
  for (const f of ['manifest.json', 'frames.bin', 'index.jsonl', 'temps.jsonl']) {
    files[f] = new Uint8Array(fs.readFileSync(path.join(dir, f)));
  }
  return files;
}
const fixtureFiles = () => readFixedFiles(path.join(REC_FIX, 'main'));
const enc = (s: string) => new TextEncoder().encode(s);
const dec = (b: Uint8Array) => new TextDecoder().decode(b);

function findCentral(zip: Uint8Array): number {
  for (let i = 0; i + 4 <= zip.length; i++) {
    if (zip[i] === 0x50 && zip[i + 1] === 0x4b && zip[i + 2] === 0x01 && zip[i + 3] === 0x02) return i;
  }
  throw new Error('central directory not found');
}
function patchU32(bytes: Uint8Array, offset: number, value: number): void {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  view.setUint32(offset, value >>> 0, true);
}
function patchU16(bytes: Uint8Array, offset: number, value: number): void {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  view.setUint16(offset, value & 0xffff, true);
}
function findBytes(haystack: Uint8Array, needle: Uint8Array): number {
  outer: for (let i = 0; i + needle.length <= haystack.length; i++) {
    for (let j = 0; j < needle.length; j++) if (haystack[i + j] !== needle[j]) continue outer;
    return i;
  }
  return -1;
}

// ===========================================================================
// 1. BigInt-preserving JSON
// ===========================================================================
describe('bigint-preserving JSON', () => {
  it('parses integers beyond 2^53 as bigint and keeps safe integers as number', () => {
    const parsed = rec.parseJsonBigInts('{"a":1234567890123456789,"b":9007199254740991,"c":9007199254740992,"d":1.5,"e":-1234567890123456789,"f":[1,true,null,"x\\u4e2d"],"g":1e3}') as Record<string, unknown>;
    expect(parsed.a).toBe(1234567890123456789n);
    expect(parsed.b).toBe(9007199254740991);
    expect(parsed.c).toBe(9007199254740992n);
    expect(parsed.d).toBe(1.5);
    expect(parsed.e).toBe(-1234567890123456789n);
    expect(parsed.f).toEqual([1, true, null, 'x中']);
    expect(parsed.g).toBe(1000);
    expect(() => rec.parseJsonBigInts('{"a":1} trailing')).toThrow(SyntaxError);
    expect(() => rec.parseJsonBigInts('{"a":')).toThrow(SyntaxError);
    expect(() => rec.parseJsonBigInts('not json')).toThrow(SyntaxError);
  });

  it('serializes bigint as raw digits with compact and indented output', () => {
    const value = { i: 0, offset: 0, len: 306, seq: 10, us: 4294965200, recv_mono_ns: 1234567890123456789n, recv_unix_ns: 1700000000000000000n };
    expect(rec.stringifyJsonBigInts(value)).toBe('{"i":0,"offset":0,"len":306,"seq":10,"us":4294965200,"recv_mono_ns":1234567890123456789,"recv_unix_ns":1700000000000000000}');
    const pretty = rec.stringifyJsonBigInts({ schema: 'x', n: 1700000000000000000n, arr: [1n, 2] }, { indent: 1 });
    expect(pretty).toBe('{\n "schema": "x",\n "n": 1700000000000000000,\n "arr": [\n  1,\n  2\n ]\n}');
    const round = rec.parseJsonBigInts(pretty) as Record<string, unknown>;
    expect(round.n).toBe(1700000000000000000n);
    expect(rec.stringifyJsonBigInts({ a: undefined, b: 1, c: Number.NaN, d: Number.POSITIVE_INFINITY })).toBe('{"b":1,"c":null,"d":null}');
    expect(rec.stringifyJsonBigInts({ a: 'line\n\"quote\"', b: '中' })).toBe('{"a":"line\\n\\"quote\\"","b":"中"}');
    expect(rec.asBigIntOrNull('1234567890123456789')).toBe(1234567890123456789n);
    expect(rec.asBigIntOrNull('abc')).toBeNull();
    expect(rec.asSafeIntOrNull(1234567890123456789n)).toBeNull();
    expect(rec.asSafeIntOrNull(12n)).toBe(12);
    const cloned = rec.cloneJsonLike({ a: [1n, { b: 'x' }], u: undefined as unknown });
    expect(cloned).toEqual({ a: [1n, { b: 'x' }] });
  });
});

// ===========================================================================
// 2. Protocol DATA frames, CRC and desktop fixture
// ===========================================================================
describe('raw protocol DATA frames and CRC16', () => {
  it('matches CRC-16/CCITT-FALSE and round-trips pack/unpack', () => {
    expect(rec.crc16Ccitt(enc('123456789'))).toBe(0x29b1);
    const payload = rec.codesToPayload([0, 1, 2, 65535]);
    expect(Array.from(payload)).toEqual([0, 0, 1, 0, 2, 0, 255, 255]);
    expect(Array.from(rec.payloadToCodes(payload))).toEqual([0, 1, 2, 65535]);
    const blob = rec.packDataFrame({ seq: 77, us: 0xfffffff0, payload, sid: 2 });
    expect(blob.length).toBe(16 + 8 + 2);
    expect(Array.from(blob.slice(0, 4))).toEqual([0xa5, 0x5a, 1, 0x40]);
    const frame = rec.unpackWireFrame(blob);
    expect(frame).toMatchObject({ kind: 0x40, sid: 2, seq: 77, us: 0xfffffff0, major: 1 });
    expect(Array.from(frame.payload)).toEqual([0, 0, 1, 0, 2, 0, 255, 255]);
    expect(() => rec.payloadToCodes(new Uint8Array([1, 2, 3]))).toThrowError(/frame_invalid/);
  });

  it('reconstructs the desktop fixture frame byte-for-byte (header/CRC compatibility)', () => {
    const files = fixtureFiles();
    const blob = files['frames.bin']!.subarray(0, 306);
    const frame = rec.unpackWireFrame(blob);
    expect(frame.kind).toBe(0x40);
    expect(frame.sid).toBe(1);
    expect(frame.seq).toBe(10);
    expect(frame.us).toBe(4294965200);
    expect(frame.payload.length).toBe(288);
    const repacked = rec.packDataFrame({ seq: frame.seq, us: frame.us, payload: frame.payload, sid: frame.sid });
    expect(Buffer.compare(Buffer.from(repacked), Buffer.from(blob))).toBe(0);
    const codes = rec.payloadToCodes(frame.payload);
    expect(codes.length).toBe(144);
    expect(codes[0]).toBe(0);
    expect(codes[1]).toBe(1);
    expect(codes[2]).toBe(8000);
    expect(codes[11]).toBe(65533);
    expect(codes[12]).toBe(65534);
    expect(codes[13]).toBe(65535);
    expect(codes[14]).toBe(4767);
    expect(codes[56]).toBe(1056); // board (5,9) 1-based = sensor S[1,1]
    expect(codes[20]).toBe(1020); // board row 2 col 9
  });

  it('rejects corrupt/truncated/non-DATA frames', () => {
    const blob = rec.packDataFrame({ seq: 1, us: 2, payload: rec.codesToPayload([1, 2, 3, 4]) });
    const badMagic = blob.slice(); badMagic[0] = 0;
    expect(() => rec.unpackWireFrame(badMagic)).toThrowError(/bad magic/);
    const badMajor = blob.slice(); badMajor[2] = 2;
    expect(() => rec.unpackWireFrame(badMajor)).toThrowError(/unsupported major/);
    expect(() => rec.unpackWireFrame(blob.subarray(0, blob.length - 1))).toThrowError(/length mismatch/);
    const badCrc = blob.slice(); badCrc[17] = (badCrc[17]! ^ 0xff) & 0xff;
    expect(() => rec.unpackWireFrame(badCrc)).toThrowError(/bad CRC/);
    expect(() => rec.unpackWireFrame(new Uint8Array([0xa5, 0x5a]))).toThrowError(/shorter than header/);
    // Valid CRC but non-DATA kind is rejected by the writer and CSV adapter.
    const nonData = blob.slice(); nonData[3] = 0x01;
    const crc = rec.crc16Ccitt(nonData.subarray(0, nonData.length - 2));
    nonData[nonData.length - 2] = crc & 0xff; nonData[nonData.length - 1] = (crc >> 8) & 0xff;
    const frame = rec.unpackWireFrame(nonData);
    expect(frame.kind).toBe(0x01);
    const w = new rec.RecordingWriter({}, { now: () => Date.UTC(2026, 0, 1) });
    expect(() => w.addFrame({ blob: nonData }, 0n, 0n)).toThrowError(/not DATA/);
  });
});

// ===========================================================================
// 3. Reading desktop recording fixtures
// ===========================================================================
describe('desktop arrayreader.recording/1 fixture import', () => {
  it('reads the four desktop files with exact nanosecond bigints and passes frame verification', () => {
    const archive = rec.readRecordingArchive(fixtureFiles(), { name: 'main', verifyFrames: true });
    expect(archive.schema).toBe('arrayreader.recording/1');
    expect(archive.manifest.status).toBe('complete');
    expect(archive.manifest.counts).toMatchObject({ frames: 10, data_frames: 10, index_rows: 10, index_lines: 10, gaps: 1, temp_events: 5 });
    expect(archive.frames.length).toBe(3060);
    expect(archive.index.length).toBe(10);
    expect(archive.index[0]).toMatchObject({ i: 0, offset: 0, len: 306, seq: 10, us: 4294965200 });
    expect(archive.index[0]!.recvMonoNs).toBe(1234567890123456789n);
    expect(archive.index[0]!.recvUnixNs).toBe(1700000000000000000n);
    expect(archive.index[9]).toMatchObject({ i: 9, offset: 2754, len: 306, seq: 20, us: 17000 });
    expect(archive.index[9]!.recvMonoNs).toBe(1234567890143456789n); // base + 20 ms
    expect(archive.index[9]!.recvUnixNs).toBe(1700000000020000000n);
    expect(archive.temps.length).toBe(5);
    expect(archive.temps[0]!.recvMonoNs).toBe(1234567890123456789n);
    expect(archive.temps[4]!.recvMonoNs).toBe(1234567890148456789n);
    expect(archive.temps[0]!.entries.length).toBe(4);
    expect(archive.temps[0]!.entries[2]).toMatchObject({ source_id: 2, kind: 2, status: 6, value_centi: null, sample_us: null, age_us: 99 });
    expect(rec.verifyRecordingArchive(archive)).toEqual({ ok: true, frames: 10, index_rows: 10, bad: [] });
    expect(rec.recordingSummary(archive)).toMatchObject({ rows: 12, cols: 12, frames: 10, temp_events: 5, duration_s: 0.02, status: 'complete', incomplete: false, bytes: 3060 });
  });

  it('serializes index/temps lines exactly like the desktop writer', () => {
    const files = fixtureFiles();
    const indexText = dec(files['index.jsonl']!);
    const lines = indexText.trim().split('\n');
    const { entries } = rec.parseIndexJsonl(indexText);
    expect(entries.length).toBe(lines.length);
    for (let i = 0; i < entries.length; i++) {
      expect(rec.serializeIndexEntry(entries[i]!)).toBe(lines[i]);
    }
    const tempLines = dec(files['temps.jsonl']!).trim().split('\n');
    const temps = rec.parseTempsJsonl(dec(files['temps.jsonl']!));
    for (let i = 0; i < temps.length; i++) {
      expect(rec.serializeTempEvent(temps[i]!)).toBe(tempLines[i]);
    }
    const outFiles = rec.archiveToFiles(rec.readRecordingArchive(files));
    expect(dec(outFiles['index.jsonl'])).toBe(indexText);
    expect(dec(outFiles['temps.jsonl'])).toBe(dec(files['temps.jsonl']!));
  });

  it('imports desktop ZIP archives safely and yields the same archive', () => {
    const zipBytes = new Uint8Array(fs.readFileSync(path.join(REC_FIX, 'main_desktop_recording.zip')));
    const viaZip = rec.readRecordingZip(zipBytes, { name: 'zipped', verifyFrames: true });
    const raw = rec.readRecordingArchive(fixtureFiles(), { name: 'raw', verifyFrames: true });
    expect(viaZip.index).toEqual(raw.index);
    expect(viaZip.temps).toEqual(raw.temps);
    expect(Buffer.compare(Buffer.from(viaZip.frames), Buffer.from(raw.frames))).toBe(0);
    expect(viaZip.manifest).toEqual(raw.manifest);
    // Nested single-folder archives are accepted; unsafe archives are rejected by the ZIP guards.
    const nested = rec.createZipArchive({
      'my_recording/manifest.json': fixtureFiles()['manifest.json']!,
      'my_recording/frames.bin': fixtureFiles()['frames.bin']!,
      'my_recording/index.jsonl': fixtureFiles()['index.jsonl']!,
      'my_recording/temps.jsonl': fixtureFiles()['temps.jsonl']!,
    });
    const nestedArchive = rec.readRecordingArchive(rec.extractZipArchive(nested), { name: 'nested' });
    expect(nestedArchive.index.length).toBe(10);
    const evil = zipSync({ '../manifest.json': enc('{}') });
    expect(() => rec.readRecordingZip(evil)).toThrowError(/unsafe_zip_path/);
  });

  it('rejects bad schema, missing files, in-progress/incomplete manifests and out-of-range index', () => {
    const files = fixtureFiles();
    const manifest = JSON.parse(dec(files['manifest.json']!));
    const withManifest = (m: Record<string, unknown>) => ({ ...files, 'manifest.json': enc(JSON.stringify(m)) });
    expect(() => rec.readRecordingArchive(withManifest({ ...manifest, schema: 'arrayreader.recording/2' }))).toThrowError(/unsupported_recording_schema/);
    expect(() => rec.readRecordingArchive(withManifest({ ...manifest, status: 'recording' }))).toThrowError(/recording_in_progress/);
    expect(() => rec.readRecordingArchive(withManifest({ ...manifest, status: 'incomplete' }))).toThrowError(/record_incomplete_ack_required/);
    const incompleteArchive = rec.readRecordingArchive(withManifest({ ...manifest, status: 'incomplete' }), { allowIncomplete: true });
    expect(rec.createRecordingCsvSource(incompleteArchive).incomplete).toBe(true);
    const { 'frames.bin': _drop, ...withoutFrames } = files;
    void _drop;
    expect(() => rec.readRecordingArchive(withoutFrames)).toThrowError(/missing_recording_file/);
    const indexLines = dec(files['index.jsonl']!).trim().split('\n');
    indexLines[9] = indexLines[9]!.replace('"offset":2754', '"offset":99999');
    expect(() => rec.readRecordingArchive({ ...files, 'index.jsonl': enc(indexLines.join('\n') + '\n') })).toThrowError(/invalid_index/);
    // Non-contiguous i is treated as a trailing corrupt line (desktop crash-prefix semantics).
    const badOrdinal = indexLines.slice(0, 4); badOrdinal.push('{"i":99,"offset":0,"len":306,"seq":1,"us":0,"recv_mono_ns":1,"recv_unix_ns":1}');
    const partial = rec.readRecordingArchive({ ...files, 'index.jsonl': enc(badOrdinal.join('\n') + '\n') });
    expect(partial.index.length).toBe(4);
    expect(partial.indexWarnings[0]).toMatchObject({ code: 'index_trailing_partial_ignored', line: 5 });
    // Truncated trailing line is ignored too.
    const truncated = rec.readRecordingArchive({ ...files, 'index.jsonl': enc(lines8(files) + '{"i":10,"offset":') });
    expect(truncated.index.length).toBe(8);
    expect(truncated.indexWarnings.length).toBe(1);
    // temps.jsonl is optional.
    const { 'temps.jsonl': _t, ...noTemps } = files;
    void _t;
    const noTempsArchive = rec.readRecordingArchive(noTemps);
    expect(noTempsArchive.temps).toEqual([]);
    const manifestNoTemps = JSON.parse(dec(files['manifest.json']!));
    manifestNoTemps.counts.temp_events = 0;
    const noTempsArchive2 = rec.readRecordingArchive({ ...noTemps, 'manifest.json': enc(JSON.stringify(manifestNoTemps)) });
    expect(rec.createRecordingCsvSource(noTempsArchive2).temperatureAvailable()).toBe(false);
    // When the manifest still counts temp events, availability remains true even if temps.jsonl is missing.
    expect(rec.createRecordingCsvSource(noTempsArchive).temperatureAvailable()).toBe(true);
  });

  it('verifies frames lazily on read and rejects tampered frame bytes', () => {
    const files = fixtureFiles();
    const tampered = { ...files, 'frames.bin': files['frames.bin']!.slice() };
    tampered['frames.bin']![20] = (tampered['frames.bin']![20]! ^ 0xff) & 0xff;
    const archive = rec.readRecordingArchive(tampered); // no verifyFrames -> import succeeds...
    const report = rec.verifyRecordingArchive(archive);
    expect(report.ok).toBe(false);
    expect(report.bad.length).toBe(1);
    expect(report.bad[0]!.i).toBe(0);
    expect(report.bad[0]!.error).toMatch(/bad CRC/);
    expect(() => rec.readRecordingArchive(tampered, { verifyFrames: true })).toThrowError(/frame_invalid/);
    const source = rec.createRecordingCsvSource(archive);
    // Frame 0 is the tampered frame: its CRC check fails on read.
    expect(() => source.readCodes({ i: 0, seq: 10, us: 4294965200, recvMonoNs: 0n, recvUnixNs: 0n, offset: 0, length: 306 })).toThrowError(/frame_invalid/);
    // Frame 1 is intact and decodes normally.
    expect(Array.from(source.readCodes({ i: 1, seq: 11, us: 1000, recvMonoNs: 0n, recvUnixNs: 0n, offset: 306, length: 306 }))).toEqual(Array.from(rec.payloadToCodes(rec.unpackWireFrame(files['frames.bin']!.subarray(306, 612)).payload)));
    expect(() => source.readCodes({ i: 9, seq: 20, us: 17000, recvMonoNs: 0n, recvUnixNs: 0n, offset: 99999, length: 306 })).toThrowError(/source_read_failed/);
  });
});

function lines8(files: Record<string, Uint8Array>): string {
  const lines = dec(files['index.jsonl']!).trim().split('\n').slice(0, 8);
  return lines.join('\n') + '\n';
}

// ===========================================================================
// 4. Browser RecordingWriter (schema-compatible writer)
// ===========================================================================
describe('RecordingWriter writes arrayreader.recording/1 compatible archives', () => {
  const context = () => ({
    app_version: 'web-test',
    board: { key: 'sim:2x2', board_id: 'T2', source: 'sim', alias: 'Test 2x2', uid_hex: '0000BEEF' },
    session: { started_utc: '2026-12-30T00:00:00Z', mhz_req: 100000, mhz_ack: 100000, mode: 2, direction: 'REV', direction_code: 2, source: 'sim' },
    info_by_role: { '1': { rows: 2, cols: 2, data_len: 8 } },
    calibration: { sensor_id: 'S2', version: 'v1', method: 'linear', points: [[100, 0], [500, 100]] },
    components: { sensor_context: { sensor: { id: 'S2' }, mapping: null } },
  });

  it('writes frames/index/temps/manifest and round-trips through files and ZIP', () => {
    const ctx = context();
    const writer = new rec.RecordingWriter(ctx, { createdUtc: '2026-12-30T01:02:03Z', now: () => Date.UTC(2026, 11, 30, 1, 2, 4) });
    const payload1 = rec.codesToPayload([0, 1, 2, 65535]);
    const payload2 = rec.codesToPayload([10, 11, 12, 13]);
    const r0 = writer.addFrame({ seq: 5, us: 4294967200, payload: payload1 }, 1_700_000_000_000_000_001n, 1_700_000_100_000_000_000n);
    expect(r0).toMatchObject({ i: 0, offset: 0, len: 26, seq: 5, us: 4294967200 });
    expect(r0!.recvMonoNs).toBe(1700000000000000001n);
    const blob2 = rec.packDataFrame({ seq: 6, us: 500, payload: payload2, sid: 1 });
    const r1 = writer.addFrame({ blob: blob2 }, 1_700_000_000_002_000_000n, 1_700_000_100_002_000_000n, { gaps: 0, duplicates: 1 });
    expect(r1).toMatchObject({ i: 1, offset: 26, len: 26, seq: 6, us: 500 });
    writer.addTempEvent({
      recvMonoNs: 1_700_000_000_001_500_000n, recvUnixNs: 1_700_000_100_001_500_000n,
      frameUs: 4294967200, boot: 9,
      entries: [{ source_id: 0, kind: 0, status: 0, value_centi: 2500, sample_us: 10, age_us: 5 }],
    });
    // Snapshot isolation: mutate live inputs after adding; archive must not change.
    payload1[0] = 0xff;
    ctx.board.alias = 'MUTATED';
    ctx.calibration.points[0]![0] = 999999;
    expect(writer.frameCountValue).toBe(2);
    expect(writer.bytesWritten).toBe(52);
    const archive = writer.finalize('unit_test', { endedUtc: '2026-12-30T01:02:05Z' });
    expect(writer.finalize('again')).toBe(archive); // idempotent
    expect(writer.addFrame({ seq: 7, us: 0, payload: rec.codesToPayload([0, 0, 0, 0]) }, 0n, 0n)).toBeNull();
    expect(archive.manifest.schema).toBe('arrayreader.recording/1');
    expect(archive.manifest.status).toBe('complete');
    expect(archive.manifest.end_reason).toBe('unit_test');
    expect(archive.manifest.created_utc).toBe('2026-12-30T01:02:03Z');
    expect(archive.manifest.ended_utc).toBe('2026-12-30T01:02:05Z');
    expect(archive.manifest.counts).toMatchObject({ frames: 2, data_frames: 2, index_rows: 2, index_lines: 2, gaps: 0, duplicates: 1, temp_events: 1 });
    expect(archive.manifest.integrity).toEqual({ index_matches: true, ok: true, frames: 2, index_rows: 2, crc_checked_on_read: true });
    expect(archive.manifest.recovery).toEqual({ in_progress: false, recoverable_prefix: true });
    expect(archive.manifest.board).toMatchObject({ alias: 'Test 2x2' }); // snapshot, not mutated value
    expect((archive.manifest.calibration as any).points[0][0]).toBe(100);
    expect(archive.frames.length).toBe(52);
    expect(Buffer.compare(Buffer.from(archive.frames.subarray(0, 26)), Buffer.from(rec.packDataFrame({ seq: 5, us: 4294967200, payload: rec.codesToPayload([0, 1, 2, 65535]) })))).toBe(0);
    const files = rec.archiveToFiles(archive);
    expect(Object.keys(files).sort()).toEqual(['frames.bin', 'index.jsonl', 'manifest.json', 'temps.jsonl']);
    expect(dec(files['index.jsonl']!)).toContain('"recv_mono_ns":1700000000000000001');
    expect(dec(files['temps.jsonl']!)).toContain('"recv_mono_ns":1700000000001500000');
    expect(dec(files['manifest.json']!)).toContain('"schema": "arrayreader.recording/1"');
    // Round-trip through the reader (validates all frames).
    const reread = rec.readRecordingArchive(files, { name: 'writer_test', verifyFrames: true });
    expect(reread.index).toEqual(archive.index);
    expect(reread.index[0]!.recvMonoNs).toBe(1700000000000000001n);
    expect(reread.temps).toEqual(archive.temps);
    expect(Buffer.compare(Buffer.from(reread.frames), Buffer.from(archive.frames))).toBe(0);
    // Round-trip through ZIP.
    const zipBytes = rec.archiveToZip(archive);
    const fromZip = rec.readRecordingZip(zipBytes, { name: 'writer_zip' });
    expect(fromZip.index).toEqual(archive.index);
    expect(Buffer.compare(Buffer.from(fromZip.frames), Buffer.from(archive.frames))).toBe(0);
  });

  it('validates payload length/kind and accepts payloads without info', () => {
    const w = new rec.RecordingWriter(context());
    expect(() => w.addFrame({ seq: 1, us: 0, payload: rec.codesToPayload([1, 2, 3]) }, 0n, 0n)).toThrowError(/payload length/);
    expect(() => w.addFrame({ seq: 1, us: 0, payload: new Uint8Array([1, 2, 3]) }, 0n, 0n)).toThrowError(/even length/);
    const badBlob = rec.packDataFrame({ seq: 1, us: 0, payload: rec.codesToPayload([1, 2, 3, 4]) });
    badBlob[20] = (badBlob[20]! ^ 0xff) & 0xff;
    expect(() => w.addFrame({ blob: badBlob }, 0n, 0n)).toThrowError(/bad CRC/);
    expect(w.frameCountValue).toBe(0);
    const generic = new rec.RecordingWriter({}, { createdUtc: '2026-01-01T00:00:00Z' });
    generic.addFrame({ seq: 1, us: 2, payload: rec.codesToPayload([1, 2, 3, 4, 5, 6]) }, 0n, 0n);
    const archive = generic.finalize('generic');
    expect(archive.frames.length).toBe(16 + 12 + 2);
    expect(archive.manifest.info_by_role).toEqual({});
  });

  it('replays time-indexed frames and temperature events with exact ns', () => {
    const archive = rec.readRecordingArchive(fixtureFiles(), { name: 'main', verifyFrames: true });
    expect(rec.recordingDurationSeconds(archive)).toBe(0.02);
    expect(rec.recordingFrameTimesSeconds(archive)).toEqual([0, 0.002, 0.004, 0.006, 0.008, 0.008, 0.012, 0.014, 0.016, 0.02]);
    expect(rec.recordingIndexAtTime(archive, 0)).toBe(0);
    expect(rec.recordingIndexAtTime(archive, 0.0045)).toBe(2);
    expect(rec.recordingIndexAtTime(archive, 0.008)).toBe(5); // identical timestamp: latest indexed frame
    expect(rec.recordingIndexAtTime(archive, 0.010)).toBe(5);
    expect(rec.recordingIndexAtTime(archive, 0.012)).toBe(6);
    expect(rec.recordingIndexAtTime(archive, 5)).toBe(9);
    expect(rec.recordingTempAt(archive, -0.001)).toBeNull();
    expect(rec.recordingTempAt(archive, 0)!.recvMonoNs).toBe(1234567890123456789n);
    expect(rec.recordingTempAt(archive, 0.011)!.recvMonoNs).toBe(1234567890131456789n); // 8ms event
    expect(rec.recordingTempAt(archive, 0.012)!.recvMonoNs).toBe(1234567890135456789n); // 12ms event
    expect(rec.recordingTempAt(archive, 0.024)!.recvMonoNs).toBe(1234567890135456789n);
    expect(rec.recordingTempAt(archive, 0.025)!.recvMonoNs).toBe(1234567890148456789n); // 25ms event
  });
});

// ===========================================================================
// 5. ZIP creation and extraction guards
// ===========================================================================
describe('guarded ZIP transport (fflate)', () => {
  it('creates deterministic ZIPs within limits and extracts them with CRC verification', () => {
    expect(rec.crc32(enc('123456789'))).toBe(0xcbf43926);
    const files = { 'a.txt': 'hello 中文', 'sub/b.bin': new Uint8Array([0, 1, 2, 255]) };
    const zip1 = rec.createZipArchive(files);
    const zip2 = rec.createZipArchive(files);
    expect(Buffer.compare(Buffer.from(zip1), Buffer.from(zip2))).toBe(0); // deterministic mtime
    const info = rec.inspectZip(zip1);
    expect(info.entries.map((e) => e.name).sort()).toEqual(['a.txt', 'sub/b.bin']);
    expect(info.totalUncompressed).toBe(enc('hello 中文').length + 4);
    const extracted = rec.extractZipArchive(zip1);
    expect(dec(extracted['a.txt']!)).toBe('hello 中文');
    expect(Array.from(extracted['sub/b.bin']!)).toEqual([0, 1, 2, 255]);
    expect(rec.extractZipEntries(zip1).map((e) => e.name)).toEqual(['a.txt', 'sub/b.bin']);
    expect(() => rec.createZipArchive({})).toThrowError(/empty_zip/);
    expect(() => rec.createZipArchive({ a: '1', b: '2', c: '3' }, { maxEntries: 2 })).toThrowError(/zip_too_many_entries/);
    expect(() => rec.createZipArchive({ a: '123456' }, { maxTotalBytes: 5 })).toThrowError(/zip_too_large/);
    for (const name of ['../evil.txt', '/abs.txt', 'C:/drive.txt', 'a\\b.txt', 'a/../b.txt', './x.txt']) {
      expect(() => rec.createZipArchive({ [name]: 'x' }), name).toThrowError(/unsafe_zip_path/);
    }
  });

  it('creates and extracts a bounded multi-volume CSV ZIP', () => {
    const dir = path.join(CSV_FIX, 'desktop_9x9_multivolume');
    const names = fs.readdirSync(dir).sort();
    const parts = names.map((name) => ({ name, bytes: new Uint8Array(fs.readFileSync(path.join(dir, name))) }));
    const zip = rec.createVolumeZip(parts);
    const back = rec.extractZipArchive(zip);
    expect(Object.keys(back).sort()).toEqual(names);
    for (const p of parts) expect(Buffer.compare(Buffer.from(back[p.name]!), Buffer.from(p.bytes))).toBe(0);
    const total = parts.reduce((a, p) => a + p.bytes.length, 0);
    expect(() => rec.createVolumeZip(parts, { maxTotalBytes: total - 1 })).toThrowError(/zip_too_large/);
    expect(() => rec.createVolumeZip(parts, { maxEntries: 2 })).toThrowError(/zip_too_many_entries/);
  });

  it('rejects path traversal, absolute paths, backslashes, duplicates and entry-count bombs before extraction', () => {
    for (const name of ['../evil.txt', '/etc/passwd', 'C:/Windows/evil.txt', 'a\\..\\evil.txt', 'a/../../evil.txt']) {
      const zip = zipSync({ [name]: enc('evil') });
      expect(() => rec.extractZipArchive(zip), name).toThrowError(/unsafe_zip_path/);
    }
    const many = zipSync({ a: enc('1'), b: enc('2'), c: enc('3'), d: enc('4') });
    expect(() => rec.extractZipArchive(many, { maxEntries: 2 })).toThrowError(/zip_too_many_entries/);
    // Duplicate names (raw ZIP manipulated: append same name twice via two source keys? fflate dedups keys,
    // so craft duplicates by patching a two-entry archive's second central name).
    const two = zipSync({ aa: enc('1'), bb: enc('2') });
    const c1 = findCentral(two);
    // locate second central entry: first entry length = 46 + nameLen(2) = 48
    const c2 = c1 + 48;
    const dup = two.slice();
    dup[c2 + 46] = dup[c1 + 46]!; dup[c2 + 47] = dup[c1 + 47]!; // rename bb -> aa
    expect(() => rec.inspectZip(dup)).toThrowError(/zip_duplicate_entry/);
  });

  it('rejects expanded-size, per-entry and compression-ratio bombs using declared sizes', () => {
    const zeros = new Uint8Array(100_000);
    const zip = zipSync({ 'big.bin': zeros }, { level: 6 });
    expect(() => rec.extractZipArchive(zip, { maxEntryBytes: 1000, maxCompressionRatio: 0 })).toThrowError(/zip_entry_too_large/);
    expect(() => rec.extractZipArchive(zip, { maxExpandedBytes: 1000, maxEntryBytes: 1_000_000, maxCompressionRatio: 0 })).toThrowError(/zip_expanded_too_large/);
    expect(() => rec.extractZipArchive(zip)).toThrowError(/zip_compression_ratio_too_high/);
    // A lying central directory (huge declared size) is rejected by inspectZip WITHOUT decompression.
    const central = findCentral(zip);
    const lying = zip.slice();
    patchU32(lying, central + 24, 300 * 1024 * 1024);
    expect(() => rec.inspectZip(lying)).toThrowError(/zip_entry_too_large/);
  });

  it('rejects encrypted entries, ZIP64 markers, CRC/size mismatches and corrupt archives', () => {
    const zip = zipSync({ 'a.txt': enc('hello world') }, { level: 0 });
    const central = findCentral(zip);
    const encrypted = zip.slice();
    patchU16(encrypted, central + 8, 0x0001);
    expect(() => rec.extractZipArchive(encrypted)).toThrowError(/zip_encrypted_unsupported/);
    const zip64 = zip.slice();
    patchU32(zip64, central + 24, 0xffffffff);
    expect(() => rec.extractZipArchive(zip64)).toThrowError(/zip64_unsupported/);
    const payloadAt = findBytes(zip, enc('hello world'));
    expect(payloadAt).toBeGreaterThan(0);
    const corrupted = zip.slice();
    corrupted[payloadAt] = (corrupted[payloadAt]! ^ 0xff) & 0xff;
    expect(() => rec.extractZipArchive(corrupted)).toThrowError(/zip_crc_mismatch/);
    const badSize = zip.slice();
    patchU32(badSize, central + 24, 5);
    expect(() => rec.extractZipArchive(badSize)).toThrowError(/zip_size_mismatch|zip_corrupt|zip_crc_mismatch/);
    expect(() => rec.extractZipArchive(new Uint8Array(10))).toThrowError(/invalid_zip/);
    expect(() => rec.extractZipArchive(enc('not a zip archive at all, definitely not'))).toThrowError(/invalid_zip/);
    expect(() => rec.normalizeZipPath('/abs')).toThrowError(/unsafe_zip_path/);
    expect(rec.normalizeZipPath('dir/file.txt')).toBe('dir/file.txt');
  });
});

// ===========================================================================
// 6. Recording -> CSV adapter (desktop format -> desktop-identical CSV)
// ===========================================================================
describe('recording archive -> CSV source -> golden CSV', () => {
  it('exports the desktop 12x12->9x9 sensor wide golden from the raw recording and from the ZIP', async () => {
    const golden = new Uint8Array(fs.readFileSync(path.join(CSV_FIX, 'desktop_9x9_sensor_wide.csv')));
    const raw = rec.readRecordingArchive(fixtureFiles(), { name: 'main', verifyFrames: true });
    for (const archive of [raw, rec.readRecordingZip(new Uint8Array(fs.readFileSync(path.join(REC_FIX, 'main_desktop_recording.zip'))), { name: 'main' })]) {
      const source = rec.createRecordingCsvSource(archive, { name: 'main' });
      expect(source.direction).toBe('FWD');
      expect(source.sim).toBe(true);
      expect(source.status).toBe('complete');
      expect(source.incomplete).toBe(false);
      expect(source.rows).toBe(12); expect(source.cols).toBe(12); expect(source.dataLen).toBe(288);
      expect(source.temperatureAvailable()).toBe(true);
      expect(source.manifestFrames).toBe(10);
      const fixtureManifest = JSON.parse(dec(fixtureFiles()['manifest.json']!));
      expect(source.createdUtc).toBe(fixtureManifest.created_utc);
      expect(source.endedUtc).toBe(fixtureManifest.ended_utc);
      expect(source.startedUtc).toBe('2026-12-29T07:00:00Z');
      const dest = csv.createBlobDestination();
      const result = await csv.runCsvExport({
        source, selection: {}, name: 'desktop_9x9_sensor_wide', destination: dest,
        yieldEvery: 0, wallNow: () => Date.UTC(2026, 11, 30), namingTimeZoneOffsetMinutes: 480,
      });
      expect(result.ok, JSON.stringify(result)).toBe(true);
      const blob = dest.getBlobs().find((b) => b.fileName === 'desktop_9x9_sensor_wide.csv');
      expect(blob).toBeDefined();
      const bytes = new Uint8Array(await blob!.blob.arrayBuffer());
      expect(Buffer.compare(Buffer.from(bytes), Buffer.from(golden))).toBe(0);
      // Metadata output name differs only because we chose the golden name; content must be identical structurally.
      expect((result.metadata as any).record.name).toBe('main');
      expect((result.metadata as any).record.sim).toBe(true);
      expect((result.metadata as any).record.calibration).toMatchObject({ present: true, sensor_id: 'S09', version: 'v2', method: 'pchip', point_count: 4 });
    }
  });

  it('uses record_id from store.json when present and keeps names path-free', () => {
    const files = fixtureFiles();
    files['store.json'] = enc(JSON.stringify({ schema: 'arrayreader.recording_store/1', recording_id: 'rec-0001' }));
    const archive = rec.readRecordingArchive(files, { name: 'main' });
    expect(rec.createRecordingCsvSource(archive).recordId).toBe('rec-0001');
    expect(archive.store?.recording_id).toBe('rec-0001');
  });
});
