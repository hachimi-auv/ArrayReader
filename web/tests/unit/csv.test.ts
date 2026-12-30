// Unit + desktop-golden tests for web/src/core/csv.
// 运行：npm test -- tests/unit/csv.test.ts tests/unit/recording.test.ts
import { describe, it, expect } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as csv from '../../src/core/csv';
import * as rec from '../../src/core/recording';

const FIX = fileURLToPath(new URL('../fixtures/csv/', import.meta.url));
const SCENARIOS = JSON.parse(fs.readFileSync(path.join(FIX, 'scenarios.json'), 'utf8')) as {
  scenarios: Array<{
    id: string; recording: string; selection: Record<string, unknown>; name: string;
    mode: 'single' | 'directory'; golden: string; files: string[];
    columns: string[]; column_count: number; data_rows: number; frames: number; bytes: number;
    chunks: Array<Record<string, unknown>>; warnings: Array<{ code: string }>;
    output_geometry: { rows: number; cols: number }; raw_geometry: { rows: number; cols: number };
    coordinate_space: string;
  }>;
};

interface LoadedRecording { archive: rec.RecordingArchive; source: csv.CsvSource }
const recordingCache = new Map<string, LoadedRecording>();
function loadRecording(name: string): LoadedRecording {
  const cached = recordingCache.get(name);
  if (cached) return cached;
  const dir = path.join(FIX, 'recordings', name);
  const files: Record<string, Uint8Array> = {};
  for (const f of ['manifest.json', 'frames.bin', 'index.jsonl', 'temps.jsonl']) {
    files[f] = new Uint8Array(fs.readFileSync(path.join(dir, f)));
  }
  const archive = rec.readRecordingArchive(files, { name, verifyFrames: true });
  const source = rec.createRecordingCsvSource(archive, { name });
  const loaded = { archive, source };
  recordingCache.set(name, loaded);
  return loaded;
}

function blobBytes(blob: Blob): Promise<Uint8Array> {
  return blob.arrayBuffer().then((b) => new Uint8Array(b));
}

function concatBytes(parts: Uint8Array[]): Uint8Array {
  let total = 0;
  for (const p of parts) total += p.length;
  const out = new Uint8Array(total);
  let off = 0;
  for (const p of parts) { out.set(p, off); off += p.length; }
  return out;
}

async function runBlob(source: csv.CsvSource, selection: Record<string, unknown> | csv.Selection, name: string, extra: Partial<csv.RunCsvExportOptions> = {}) {
  const destination = csv.createBlobDestination();
  const result = await csv.runCsvExport({
    source, selection, name, destination,
    yieldEvery: 0,
    wallNow: () => Date.UTC(2026, 11, 30, 0, 0, 0),
    namingTimeZoneOffsetMinutes: 480,
    ...extra,
  });
  const blobs = destination.getBlobs();
  const byName = new Map(blobs.map((b) => [b.fileName, b]));
  const bytes = new Map<string, Uint8Array>();
  for (const b of blobs) bytes.set(b.fileName, await blobBytes(b.blob));
  return { destination, result, blobs, byName, bytes };
}

/** Decode a CSV blob (UTF-8 BOM + CRLF) into header + rows (cells split by comma). */
function parseCsv(bytes: Uint8Array): { header: string[]; rows: string[][] } {
  const text = new TextDecoder('utf-8', { ignoreBOM: true }).decode(bytes);
  expect(text.charCodeAt(0)).toBe(0xfeff);
  const body = text.slice(1);
  const lines = body.split('\r\n');
  if (lines[lines.length - 1] === '') lines.pop();
  const header = lines[0]!.split(',');
  const rows = lines.slice(1).map((l) => l.split(','));
  return { header, rows };
}

// ===========================================================================
// 1. Formatting / R16 / pressure
// ===========================================================================
describe('CSV formatting matches desktop semantics', () => {
  it('formats ohm/pressure cells: trimmed decimals, blank invalid, 0 preserved', () => {
    expect(csv.formatOhm(0)).toBe('0');
    expect(csv.formatOhm(-0)).toBe('0');
    expect(csv.formatOhm(0.125)).toBe('0.125');
    expect(csv.formatOhm(132)).toBe('132');
    expect(csv.formatOhm(100000000)).toBe('100000000');
    expect(csv.formatOhm(1292.625)).toBe('1292.625');
    expect(csv.formatOhm(null)).toBe('');
    expect(csv.formatOhm(Number.NaN)).toBe('');
    expect(csv.formatOhm(Number.POSITIVE_INFINITY)).toBe('');
    expect(csv.formatPressure(25)).toBe('25');
    expect(csv.formatPressure(6.936583)).toBe('6.936583');
    expect(csv.formatPressure(0)).toBe('0');
    expect(csv.formatPressure(null)).toBe('');
    expect(csv.formatPressure(Number.NaN)).toBe('');
  });

  it('formats relative seconds and ISO UTC from bigint nanoseconds', () => {
    expect(csv.formatRelSeconds(0n)).toBe('0.000000');
    expect(csv.formatRelSeconds(2_500_000n)).toBe('0.002500');
    expect(csv.formatRelSeconds(20_000_000n)).toBe('0.020000');
    expect(csv.formatRelSeconds(1_000_000_000n)).toBe('1.000000');
    expect(csv.formatRelSeconds(-1500n)).toBe('-0.000001');
    expect(csv.formatIsoUtcNs(1_700_000_000_002_000_000n)).toBe('2023-11-14T22:13:20.002000Z');
    expect(csv.formatIsoUtcNs(0n)).toBe('1970-01-01T00:00:00.000000Z');
    expect(csv.formatIsoUtcNs(-1n)).toBe('1969-12-31T23:59:59.999999Z');
    expect(csv.formatIsoUtcNs(1_700_000_000_123_456_789n)).toBe('2023-11-14T22:13:20.123456Z');
    // > 2^53 nanosecond values must stay exact (no Number rounding).
    expect(csv.formatIsoUtcNs(1_234_567_890_123_456_789n)).toBe('2009-02-13T23:31:30.123456Z');
  });

  it('parses time text and formats HH:MM:SS.ffffff', () => {
    expect(csv.parseTimeText('12.5')).toBe(12.5);
    expect(csv.parseTimeText('01:02.5')).toBe(62.5);
    expect(csv.parseTimeText('1:02:03.25')).toBe(3723.25);
    expect(csv.parseTimeText('25:01:02.500000')).toBe(90062.5);
    expect(csv.parseTimeText(' 0 ')).toBe(0);
    expect(csv.parseTimeNs('1.000000001')).toBe(1_000_000_001);
    expect(() => csv.parseTimeText('1:75')).toThrowError(/invalid_time/);
    expect(() => csv.parseTimeText('1:2:60')).toThrowError(/invalid_time/);
    expect(() => csv.parseTimeText(-1)).toThrowError(/invalid_time/);
    expect(csv.formatHms(90062.5)).toBe('25:01:02.500000');
    expect(csv.formatHms(0)).toBe('00:00:00.000000');
    expect(csv.formatHms(-5)).toBe('00:00:00.000000');
  });

  it('handles coordinates, CSV escaping, formula neutralisation and filenames', () => {
    expect(csv.coordWidth(9, 9)).toBe(2);
    expect(csv.coordWidth(12, 12)).toBe(2);
    expect(csv.coordWidth(100, 100)).toBe(3);
    expect(csv.formatCellRef(0, 0, 12, 12)).toBe('R01C01');
    expect(csv.formatCellRef(99, 99, 100, 100)).toBe('R100C100');
    expect(csv.parseCellRefs('R01C01, r2c3；R01C01', 9, 9)).toEqual([[0, 0], [1, 2]]);
    expect(() => csv.parseCellRefs('R10C01', 9, 9)).toThrowError(/point_out_of_range/);
    expect(() => csv.parseCellRefs('xx', 9, 9)).toThrowError(/invalid_point/);
    expect(() => csv.parseCellRefs('  ', 9, 9)).toThrowError(/empty_selection/);
    expect(csv.csvEscape('a,b')).toBe('"a,b"');
    expect(csv.csvEscape('a"b')).toBe('"a""b"');
    expect(csv.csvEscape('a\nb')).toBe('"a\nb"');
    expect(csv.csvEscape('plain')).toBe('plain');
    expect(csv.csvEscape(null)).toBe('');
    expect(csv.sanitizeFreeText('=SUM(A1)')).toBe("'=SUM(A1)");
    expect(csv.sanitizeFreeText('+cmd')).toBe("'+cmd");
    expect(csv.sanitizeFreeText('@x')).toBe("'@x");
    expect(csv.sanitizeFreeText('normal')).toBe('normal');
    expect(csv.sanitizeFreeText('a\u0001b')).toBe('a b');
    expect(csv.sanitizeFreeText('x'.repeat(300)).length).toBe(240);
    // Numeric CSV data never goes through sanitizeFreeText; negatives keep their minus sign.
    expect(csv.formatPressure(-0.5)).toBe('-0.5');
    expect(csv.sanitizeFreeText('-0.5')).toBe("'-0.5");
  });

  it('sanitises Windows-illegal names, strips UIDs and validates export names', () => {
    expect(csv.sanitizeFilenameComponent('a<b>c:d"e/f\\g|h?i*j', 'x')).toBe('a_b_c_d_e_f_g_h_i_j');
    expect(csv.sanitizeFilenameComponent('  中文 名称.. ', 'x')).toBe('中文 名称');
    expect(csv.sanitizeFilenameComponent('  ..  ', 'fallback')).toBe('fallback');
    expect(csv.sanitizeExportName('../CON', { knownUids: [] })).toBe('_CON');
    expect(csv.sanitizeExportName('run 0000A1B2 end', { knownUids: ['0000A1B2'] })).toBe('run end');
    expect(csv.sanitizeExportName('UID:0000A1B2_test', { knownUids: [] })).toBe('_test');
    expect(csv.sanitizeExportName('a/b\\c:d*e?f"g<h>i|j', {})).toBe('a_b_c_d_e_f_g_h_i_j');
    expect(csv.validateExportName('good_name.csv').ok).toBe(true);
    expect(csv.validateExportName('CON').code).toBe('invalid_name');
    expect(csv.validateExportName('a/b').ok).toBe(false);
    expect(csv.validateExportName('.hidden').ok).toBe(false);
    expect(csv.validateExportName('trail.').ok).toBe(false);
    expect(csv.validateExportName('x'.repeat(121)).ok).toBe(false);
    expect(csv.validateExportName('').ok).toBe(false);

    const info: csv.ExportNameSourceInfo = {
      name: 'ArrayReader 0000A1B2', board: { board_id: 'L1V1', uid_hex: '0000A1B2' },
      geometry: { rows: 12, cols: 12 }, outputGeometry: { rows: 9, cols: 9 },
      direction: 'FWD', sim: true, started_utc: '2026-12-29T07:00:00Z', coordinate_space: 'sensor',
    };
    const name = csv.defaultExportName(info, 'full_array', { timeZoneOffsetMinutes: 480 });
    expect(name).toBe('ArrayReader_L1V1_12x12to9x9_FWD_SIM_20261229_150000_fullarray');
    expect(name).not.toContain('0000A1B2');
    expect(csv.defaultExportName({ ...info, coordinate_space: 'board_diagnostic' }, 'frame', { timeZoneOffsetMinutes: 480 }))
      .toBe('ArrayReader_L1V1_12x12to9x9_FWD_boarddiag_SIM_20261229_150000_frame');
    const withMeasure = csv.defaultExportName(info, 'full_array', { timeZoneOffsetMinutes: 480, includeMeasureToken: true, measureToken: 'ohm' });
    expect(withMeasure.endsWith('_fullarray_ohm')).toBe(true);
    expect(csv.validateExportName(name).ok).toBe(true);
    expect(csv.namingTimeInfo(info, { timeZoneOffsetMinutes: 480 })).toMatchObject({
      mode: 'local', local_time: '20261229_150000', utc_offset_seconds: 28800, record_start_utc: '2026-12-29T07:00:00Z',
    });
  });

  it('R16 decode/quality tables never turn special codes into 0 ohm', () => {
    expect(csv.decodeOhms(0)).toBe(0);
    expect(csv.decodeOhms(1)).toBe(0.125);
    expect(csv.decodeOhms(32000)).toBe(4000);
    expect(csv.decodeOhms(32001)).toBe(4001);
    expect(csv.decodeOhms(53000)).toBe(25000);
    expect(csv.decodeOhms(56000)).toBe(100000);
    expect(csv.decodeOhms(59600)).toBe(1000000);
    expect(csv.decodeOhms(63200)).toBe(10000000);
    expect(csv.decodeOhms(65000)).toBe(100000000);
    expect(Number.isNaN(csv.decodeOhms(65001))).toBe(true);
    expect(Number.isNaN(csv.decodeOhms(65535))).toBe(true);
    expect(csv.qualityOf(0)).toBe('ok');
    expect(csv.qualityOf(65000)).toBe('ok');
    expect(csv.qualityOf(65001)).toBe('reserved');
    expect(csv.qualityOf(65532)).toBe('reserved');
    expect(csv.qualityOf(65533)).toBe('saturated');
    expect(csv.qualityOf(65534)).toBe('over_range');
    expect(csv.qualityOf(65535)).toBe('invalid');
    expect(csv.ohmTextForCode(0)).toBe('0');
    expect(csv.ohmTextForCode(1)).toBe('0.125');
    expect(csv.ohmTextForCode(65001)).toBe('');
    expect(csv.ohmTextForCode(65533)).toBe('');
    expect(csv.ohmTextForCode(65535)).toBe('');
    expect(csv.qualityTextForCode(65001)).toBe('reserved');
    expect(csv.qualityTextForCode(65535)).toBe('invalid');
    expect(csv.codeTextForCode(65535)).toBe('65535');
  });

  it('PressureModel matches desktop text vectors exactly (pchip / linear / invalid / none)', () => {
    const vectors = JSON.parse(fs.readFileSync(path.join(FIX, 'pressure_vectors.json'), 'utf8'));
    const pchip = new csv.PressureModel(vectors.calibration);
    const linear = new csv.PressureModel({ ...vectors.calibration, method: 'linear' });
    const none = new csv.PressureModel(null);
    const invalid = new csv.PressureModel({ points: [[100, 0]] });
    for (const code of vectors.codes as number[]) {
      expect(pchip.text[code], 'pchip code ' + code).toBe(vectors.pchip[String(code)]);
      expect(linear.text[code], 'linear code ' + code).toBe(vectors.linear[String(code)]);
      expect(none.text[code], 'none code ' + code).toBe(vectors.no_calibration[String(code)]);
      expect(invalid.text[code], 'invalid code ' + code).toBe(vectors.invalid_calibration[String(code)]);
    }
    expect(pchip.metadata()).toEqual(vectors.pchip_metadata);
    expect(linear.metadata()).toEqual(vectors.linear_metadata);
    expect(pchip.present).toBe(true);
    expect(pchip.text[0]).toBe(''); // 0 ohm -> pressure blank
    expect(pchip.text[65000]).toBe(''); // out of calibration range -> blank
    expect(pchip.text[65001]).toBe(''); // reserved -> blank
    expect(linear.text[1000]).toBe('10');
  });
});

// ===========================================================================
// 2. Desktop golden comparison (actual desktop output generated in isolated temp dir)
// ===========================================================================
describe('desktop CSV goldens: exact bytes, volume boundaries and metadata', () => {
  it('covers the required column counts (86 / 149 / 1029)', () => {
    const byId = new Map(SCENARIOS.scenarios.map((s) => [s.id, s]));
    expect(byId.get('9x9_sensor_wide')!.column_count).toBe(86);
    expect(byId.get('12x12_board_diag_wide')!.column_count).toBe(149);
    expect(byId.get('12x12_plain_legacy_wide')!.column_count).toBe(149);
    expect(byId.get('32x32_wide')!.column_count).toBe(1029);
    expect(byId.get('9x9_sensor_allfields_wide')!.column_count).toBe(5 + 1 + 81 * 4);
    expect(byId.get('9x9_sensor_long')!.column_count).toBe(8);
    expect(byId.get('9x9_frame_matrix')!.column_count).toBe(15);
    const w = byId.get('9x9_sensor_wide')!;
    expect(w.columns.slice(0, 6)).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc', 'R01C01_ohm']);
    expect(w.columns.slice(-2)).toEqual(['R09C08_ohm', 'R09C09_ohm']);
    expect(byId.get('32x32_wide')!.columns[byId.get('32x32_wide')!.columns.length - 1]).toBe('R32C32_ohm');
  });

  for (const scenario of SCENARIOS.scenarios) {
    it('matches desktop golden for ' + scenario.id, async () => {
      const { source } = loadRecording(scenario.recording);
      const { result, destination } = await runBlob(source, scenario.selection, scenario.name);
      expect(result.ok, JSON.stringify(result)).toBe(true);
      expect(result.status).toBe('download-ready');
      expect(result.saved).toBe(false);
      expect(result.cancelled).toBe(false);
      const blobsByName = new Map(destination.getBlobs().map((b) => [b.fileName, b]));
      const goldenMetaName = scenario.mode === 'single' ? scenario.name + '.metadata.json' : 'manifest.json';
      const goldenMetaPath = scenario.mode === 'single'
        ? path.join(FIX, scenario.golden.replace(/\.csv$/, '.metadata.json'))
        : path.join(FIX, scenario.golden, 'manifest.json');
      const goldenMeta = JSON.parse(fs.readFileSync(goldenMetaPath, 'utf8'));
      if (scenario.mode === 'single') {
        // Exact byte-for-byte CSV match (BOM, header, CRLF, values, formatting).
        const ours = blobsByName.get(scenario.name + '.csv');
        expect(ours, 'missing csv blob ' + scenario.name + '.csv').toBeDefined();
        const oursBytes = await blobBytes(ours!.blob);
        const goldenBytes = new Uint8Array(fs.readFileSync(path.join(FIX, scenario.golden)));
        expect(Buffer.compare(Buffer.from(oursBytes), Buffer.from(goldenBytes)), scenario.id + ' CSV bytes differ').toBe(0);
        expect(oursBytes.length).toBe(scenario.bytes);
        expect(oursBytes[0]).toBe(0xef); expect(oursBytes[1]).toBe(0xbb); expect(oursBytes[2]).toBe(0xbf);
        const metaBlob = blobsByName.get(scenario.name + '.metadata.json');
        expect(metaBlob, 'missing metadata blob').toBeDefined();
        const metaBytes = await blobBytes(metaBlob!.blob);
        const parsedOurs = result.metadata as Record<string, any>;
        expect(parsedOurs).toBeTruthy();
        expect(metaBytes.length).toBe(parsedOurs.actual.metadata_bytes);
        expect(new TextDecoder().decode(metaBytes).length).toBeLessThanOrEqual(parsedOurs.actual.metadata_bytes);
        expect(parsedOurs.actual.total_bytes).toBe(parsedOurs.actual.csv_bytes + parsedOurs.actual.metadata_bytes);
        expect(parsedOurs.actual.files).toBe(2);
      } else {
        // Every part is byte-for-byte identical; file list + manifest positions match.
        const goldenDir = path.join(FIX, scenario.golden);
        for (const file of scenario.files) {
          if (file === 'manifest.json') continue;
          const blob = blobsByName.get(file);
          expect(blob, 'missing part blob ' + file).toBeDefined();
          const oursBytes = await blobBytes(blob!.blob);
          const goldenBytes = new Uint8Array(fs.readFileSync(path.join(goldenDir, file)));
          expect(Buffer.compare(Buffer.from(oursBytes), Buffer.from(goldenBytes)), scenario.id + ' ' + file + ' bytes differ').toBe(0);
        }
        const manifestBlob = blobsByName.get('manifest.json');
        expect(manifestBlob).toBeDefined();
        expect((await blobBytes(manifestBlob!.blob)).length).toBe((result.metadata as any).actual.metadata_bytes);
        expect((result.metadata as any).actual.total_bytes).toBe((result.metadata as any).actual.csv_bytes + (result.metadata as any).actual.metadata_bytes);
      }
      const ours = result.metadata as Record<string, any>;
      expect(ours.schema).toBe('arrayreader.csv_export/1');
      expect(ours.kind).toBe(goldenMeta.kind);
      expect(ours.output.mode).toBe(goldenMeta.output.mode);
      expect(ours.output.name).toBe(goldenMeta.output.name);
      expect(ours.output.directory).toBe(goldenMeta.output.directory);
      expect(ours.output.csv_files).toEqual(goldenMeta.output.csv_files);
      expect(ours.output.metadata_file).toBe(goldenMeta.output.metadata_file);
      expect(ours.export.content).toBe(goldenMeta.export.content);
      expect(ours.export.layout).toBe(goldenMeta.export.layout);
      expect(ours.export.measures).toEqual(goldenMeta.export.measures);
      expect(ours.export.include_unwrapped).toBe(goldenMeta.export.include_unwrapped);
      expect(ours.export.coordinate_space).toBe(goldenMeta.export.coordinate_space);
      expect(ours.export.mapping_applied).toBe(goldenMeta.export.mapping_applied);
      expect(ours.export.raw_geometry).toEqual(goldenMeta.export.raw_geometry);
      expect(ours.export.output_geometry).toEqual(goldenMeta.export.output_geometry);
      expect(ours.export.column_groups.frame_keys).toEqual(goldenMeta.export.column_groups.frame_keys);
      expect(ours.export.column_groups.coordinate_keys).toEqual(goldenMeta.export.column_groups.coordinate_keys);
      expect(ours.export.tables.map((t: any) => t.columns)).toEqual(goldenMeta.export.tables.map((t: any) => t.columns));
      expect(ours.export.extraction).toEqual(goldenMeta.export.extraction);
      expect(ours.export.sampling.sampled).toBe(goldenMeta.export.sampling.sampled);
      expect(ours.export.chunk_policy.effective).toEqual(goldenMeta.export.chunk_policy.effective);
      expect(ours.export.format).toEqual(goldenMeta.export.format);
      expect(ours.export.quality_definitions).toEqual(goldenMeta.export.quality_definitions);
      expect(ours.export.pressure).toEqual(goldenMeta.export.pressure);
      expect(ours.export.excel).toEqual(goldenMeta.export.excel);
      expect(ours.export.row_count.formula).toEqual(goldenMeta.export.row_count.formula);
      expect(ours.export.row_count.data_rows).toBe(goldenMeta.export.row_count.data_rows);
      expect(ours.export.warnings.map((w: any) => w.code)).toEqual(goldenMeta.export.warnings.map((w: any) => w.code));
      expect(ours.export.time_definitions).toEqual(goldenMeta.export.time_definitions);
      // Range resolution + missing-frame statistics.
      for (const k of ['mode', 'first_frame_index', 'last_frame_index', 'first_seq', 'last_seq', 'first_host_rel_s', 'last_host_rel_s', 'covered_duration_s', 'frames_total', 'range_hit_frames', 'output_frames', 'seq_gaps', 'missing_frames_est', 'identical_timestamps', 'nonuniform_timestamps']) {
        expect(ours.export.range[k], 'range.' + k).toEqual(goldenMeta.export.range[k]);
      }
      // Record summary essentials.
      expect(ours.record.name).toBe(goldenMeta.record.name);
      expect(ours.record.sim).toBe(goldenMeta.record.sim);
      expect(ours.record.record_id).toBe(goldenMeta.record.record_id);
      expect(ours.record.geometry).toEqual(goldenMeta.record.geometry);
      expect(ours.record.direction).toBe(goldenMeta.record.direction);
      expect(ours.record.status).toBe(goldenMeta.record.status);
      expect(ours.record.incomplete).toBe(goldenMeta.record.incomplete);
      expect(ours.record.created_utc).toBe(goldenMeta.record.created_utc);
      expect(ours.record.ended_utc).toBe(goldenMeta.record.ended_utc);
      expect(ours.record.started_utc).toBe(goldenMeta.record.started_utc);
      expect(ours.record.manifest_frames).toBe(goldenMeta.record.manifest_frames);
      expect(ours.record.temperature_available).toBe(goldenMeta.record.temperature_available);
      expect(ours.record.calibration).toEqual(goldenMeta.record.calibration);
      expect(ours.record.coordinate_space).toBe(goldenMeta.record.coordinate_space);
      expect(ours.record.mapping_applied).toBe(goldenMeta.record.mapping_applied);
      expect(ours.record.board_raw_size).toEqual(goldenMeta.record.board_raw_size);
      expect(ours.record.output_size).toEqual(goldenMeta.record.output_size);
      expect(ours.record.sensor_size).toEqual(goldenMeta.record.sensor_size);
      expect(ours.record.rate).toEqual(goldenMeta.record.rate);
      expect(ours.record.unused_vs_bad).toEqual(goldenMeta.record.unused_vs_bad);
      expect(ours.record.resistance_compensation_applied).toBe(false);
      for (const k of ['present', 'injected', 'source', 'version', 'name', 'direction', 'coordinate_space', 'diagnostic', 'identity', 'applied', 'valid', 'axis_swap', 'mapping_complete', 'sensor_row_to_board_1based', 'sensor_col_to_board_1based', 'used_board_rows_1based', 'used_board_cols_1based', 'unused_board_rows_1based', 'unused_board_cols_1based', 'undetermined_board_rows_1based', 'undetermined_board_cols_1based', 'undetermined_sensor_rows_1based', 'undetermined_sensor_cols_1based']) {
        expect(ours.record.mapping[k], 'mapping.' + k).toEqual(goldenMeta.record.mapping[k]);
      }
      expect(ours.record.mapping.sensor_context.sensor).toEqual(goldenMeta.record.mapping.sensor_context.sensor);
      expect(ours.record.mapping.sensor_context.profile).toEqual(goldenMeta.record.mapping.sensor_context.profile);
      expect(ours.record.mapping.sensor_context.curve).toEqual(goldenMeta.record.mapping.sensor_context.curve);
      expect(ours.record.mapping.sensor_context.wiring).toEqual(goldenMeta.record.mapping.sensor_context.wiring);
      expect(ours.record.mapping.sensor_context.path).toEqual(goldenMeta.record.mapping.sensor_context.path);
      expect(ours.record.mapping.sensor_context.unused_vs_bad).toEqual(goldenMeta.record.mapping.sensor_context.unused_vs_bad);
      expect(ours.naming_time_zone).toEqual(goldenMeta.naming_time_zone);
      // Volume boundaries and hashes are identical field-by-field.
      expect(ours.chunks).toEqual(goldenMeta.chunks);
      for (const k of ['frames', 'data_rows', 'chunks', 'csv_files', 'files', 'csv_bytes', 'experiment_duration_s', 'estimate_only']) {
        expect(ours.actual[k], 'actual.' + k).toEqual(goldenMeta.actual[k]);
      }
      // Estimate parity (same sampled serialization algorithm).
      expect(ours.estimate).toBeTruthy();
      for (const k of ['estimate_only', 'method', 'samples', 'estimated_frames', 'estimated_data_rows', 'estimated_columns', 'estimated_chunks', 'estimated_tables', 'estimated_data_bytes', 'estimated_header_bytes', 'estimated_metadata_bytes', 'estimated_bytes', 'avg_frame_bytes', 'avg_rows_per_frame', 'chunks_per_table', 'margin_ratio', 'required_bytes', 'peak_temp_bytes']) {
        expect(ours.estimate[k], 'estimate.' + k).toEqual(goldenMeta.estimate[k]);
      }
      // No local user paths anywhere in metadata/manifest.
      const metaText = JSON.stringify(ours);
      expect(metaText).not.toMatch(/[A-Za-z]:\\\\/);
      expect(metaText).not.toContain('C:\\');
      expect(metaText).not.toContain('/Users/');
      expect(metaText).not.toContain('AppData');
    });
  }
});

// ===========================================================================
// 3. Selection / range / extraction / ordering / special codes
// ===========================================================================
describe('selection, range, extraction and ordering semantics', () => {
  const main = () => loadRecording('main');
  const selectedFrames = (selection: Record<string, unknown>) => {
    const { source } = main();
    const plan = csv.buildPlan(source, selection);
    return { plan, frames: Array.from(csv.iterateSelected(source, plan), (h) => h.entry.i) };
  };

  it('builds full-array default frame table with source statistics', () => {
    const { plan, frames } = selectedFrames({});
    expect(frames).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(plan.content).toBe('full_array');
    expect(plan.layout).toBe('wide');
    expect(plan.column_count).toBe(86);
    expect(plan.table_count).toBe(1);
    expect(plan.output_frames).toBe(10);
    expect(plan.data_rows).toBe(10);
    expect(plan.raw_rows).toBe(12); expect(plan.raw_cols).toBe(12);
    expect(plan.output_rows).toBe(9); expect(plan.output_cols).toBe(9);
    expect(plan.coordinate_space).toBe('sensor');
    expect(plan.mapping_applied).toBe(true);
    expect(plan.mapping.point_map[0]).toBe(56); // 13_A: S[1,1] = board row 5, col 9 (1-based) = index 4*12+8
    expect(plan.mapping.point_map[80]).toBe(21); // S[9,9] = board row 2, col 10 (1-based) = index 1*12+9
    expect(plan.mapping.unused_board_rows).toEqual([6, 9, 11]);
    expect(plan.mapping.unused_board_cols).toEqual([3, 8, 11]);
    expect(plan.range_resolved.seq_gaps).toBe(1);
    expect(plan.range_resolved.missing_frames_est).toBe(1);
    expect(plan.range_resolved.identical_timestamps).toBe(1);
    expect(plan.range_resolved.nonuniform_timestamps).toBe(true);
    expect(plan.warnings.map((w) => w.code)).toEqual(['seq_gaps', 'identical_timestamps', 'nonuniform_timestamps']);
    expect(plan.range_resolved.frames_total).toBe(10);
    expect(plan.range_resolved.first_frame_index).toBe(0);
    expect(plan.range_resolved.last_frame_index).toBe(9);
    expect(plan.range_resolved.first_seq).toBe(10);
    expect(plan.range_resolved.last_seq).toBe(20);
    expect(plan.range_resolved.first_host_utc).toBe('2023-11-14T22:13:20.000000Z');
    expect(plan.range_resolved.last_host_utc).toBe('2023-11-14T22:13:20.020000Z');
  });

  it('supports frame ranges, time ranges, last-N, duration and end inclusion', () => {
    expect(selectedFrames({ range: { mode: 'frames', start_frame: 2, end_frame: 8 } }).frames).toEqual([2, 3, 4, 5, 6, 7, 8]);
    const clamped = selectedFrames({ range: { mode: 'frames', start_frame: 5, end_frame: 50 } });
    expect(clamped.frames).toEqual([5, 6, 7, 8, 9]);
    expect(clamped.plan.warnings.map((w) => w.code)).toContain('frame_range_clamped');
    expect(clamped.plan.range_resolved.resolved_end_frame).toBe(9);
    expect(clamped.plan.range_resolved.resolved_start_frame).toBe(5);
    // time [0.004, 0.014): rel ms 4,6,8,8,12 -> frames 2..6; frame 7 at 14ms excluded.
    expect(selectedFrames({ range: { mode: 'time', start_s: 0.004, end_s: 0.014 } }).frames).toEqual([2, 3, 4, 5, 6]);
    expect(selectedFrames({ range: { mode: 'time', start_s: 0.004, end_s: 0.014, end_inclusive: true } }).frames).toEqual([2, 3, 4, 5, 6, 7]);
    expect(selectedFrames({ range: { mode: 'time', start_s: 0.004, end_s: null } }).frames).toEqual([2, 3, 4, 5, 6, 7, 8, 9]);
    // last 10ms: last rel = 20ms -> window 10ms -> i6(12), i7(14), i8(16), i9(20)
    expect(selectedFrames({ range: { mode: 'last', seconds: 0.010 } }).frames).toEqual([6, 7, 8, 9]);
    expect(selectedFrames({ range: { mode: 'duration', start_s: 0.004, duration_s: 0.008 } }).frames).toEqual([2, 3, 4, 5]);
    expect(selectedFrames({ range: { mode: 'duration', start_s: 0.004, duration_s: 0.008, end_inclusive: true } }).frames).toEqual([2, 3, 4, 5, 6]);
  });

  it('supports extraction every_n / every_dt and keeps original frame_index', () => {
    const n = selectedFrames({ extraction: { mode: 'every_n', every_n: 2 } });
    expect(n.frames).toEqual([0, 2, 4, 6, 8]);
    expect(n.plan.sampled).toBe(true);
    expect(n.plan.extraction.every_n).toBe(2);
    expect(n.plan.warnings.map((w) => w.code)).toContain('sampled_not_averaged');
    const dt = selectedFrames({ extraction: { mode: 'every_dt', dt_s: 0.005 } });
    // buckets (rel_ms // 5): [0,0,0,1,1,1,2,2,3,4] -> first of each bucket = i0, i3, i6, i8, i9
    expect(dt.frames).toEqual([0, 3, 6, 8, 9]);
    expect(dt.plan.export_ctx.extract_t0_ns).toBe(0n);
    const both = selectedFrames({ range: { mode: 'frames', start_frame: 2, end_frame: 8 }, extraction: { mode: 'every_n', every_n: 2 } });
    expect(both.frames).toEqual([2, 4, 6, 8]); // extraction counts within the range; original indices preserved
    expect(both.plan.output_frames).toBe(4);
    expect(both.plan.range_hit_frames).toBe(7);
    expect(selectedFrames({ extraction: { mode: 'every_n', every_n: 1 } }).plan.extraction.mode).toBe('none');
    expect(() => selectedFrames({ extraction: { mode: 'every_n', every_n: 0 } })).toThrowError(/invalid_extraction/);
    expect(() => selectedFrames({ extraction: { mode: 'every_dt', dt_s: 0 } })).toThrowError(/invalid_extraction/);
  });

  it('raises stable codes for empty/out-of-range selections', () => {
    expect(() => selectedFrames({ range: { mode: 'time', start_s: 0.1, end_s: 0.2 } })).toThrowError(/empty_selection/);
    expect(() => selectedFrames({ range: { mode: 'frames', start_frame: 20, end_frame: 25 } })).toThrowError(/frame_out_of_range/);
    expect(() => selectedFrames({ content: 'frame', frame_index: 99 })).toThrowError(/frame_out_of_range/);
    expect(() => selectedFrames({ content: 'points', points: [] })).toThrowError(/empty_selection/);
    expect(() => selectedFrames({ content: 'points', points: [[9, 0]] })).toThrowError(/point_out_of_range/);
    expect(() => selectedFrames({ content: 'range', rows: [0, 9], cols: [0, 8] })).toThrowError(/point_out_of_range/);
    expect(selectedFrames({ content: 'points', points: [[2, 3], [0, 0], [2, 3]] }).plan.points).toEqual([[2, 3], [0, 0]]);
    expect(() => selectedFrames({ range: { mode: 'time', start_s: 1, end_s: 0 } })).toThrowError(/invalid_range/);
    expect(() => selectedFrames({ range: { mode: 'frames', start_frame: 5, end_frame: 2 } })).toThrowError(/invalid_range/);
    expect(() => selectedFrames({ range: { mode: 'last', seconds: 0 } })).toThrowError(/invalid_range/);
    expect(() => selectedFrames({ measures: [] })).toThrowError(/no_measures/);
    expect(() => selectedFrames({ measures: ['bogus'] })).toThrowError(/invalid_measure/);
    expect(() => selectedFrames({ layout: 'bogus' })).toThrowError(/invalid_layout/);
    expect(() => selectedFrames({ coordinate_space: 'bogus' })).toThrowError(/invalid_coordinate_space/);
    expect(() => selectedFrames({ content: 'frame', range: { mode: 'time' } })).toThrowError(/invalid_range/);
  });

  it('applies row/col selections in logical row-major order and raw board coordinates', () => {
    const { source } = main();
    const rangePlan = csv.buildPlan(source, { content: 'range', rows: [2, 3], cols: [1, 2] });
    expect(rangePlan.tables[0]!.columns).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc', 'R03C02_ohm', 'R03C03_ohm', 'R04C02_ohm', 'R04C03_ohm']);
    expect(rangePlan.points).toEqual([[2, 1], [2, 2], [3, 1], [3, 2]]);
    // 13_A example: S[1,1]=D[5,9]=1056 -> 132 ohm; S[9,9]=D[2,10]=1021 -> 127.625 ohm;
    // S[2,4] lands on board saturated D[1,12]; S[9,2] invalid D[2,2]; S[9,5] over-range D[2,1].
    const sensorPlan = csv.buildPlan(source, { content: 'frame', frame_index: 0 });
    expect(sensorPlan.output_rows).toBe(9); expect(sensorPlan.output_cols).toBe(9);
    const boardPlan = csv.buildPlan(source, { content: 'full_array', coordinate_space: 'board' });
    expect(boardPlan.output_rows).toBe(12); expect(boardPlan.output_cols).toBe(12);
    expect(boardPlan.column_count).toBe(149);
    expect(boardPlan.coordinate_space).toBe('board_diagnostic');
    expect(boardPlan.mapping.applied).toBe(false);
    expect(boardPlan.warnings.map((w) => w.code)).toContain('board_diagnostic_export');
    expect(boardPlan.mapping.point_map.length).toBe(144);
    expect(() => csv.buildPlan(source, { content: 'points', coordinate_space: 'board', points: [[12, 0]] })).toThrowError(/point_out_of_range/);
    expect(() => csv.buildPlan(source, { content: 'points', points: [[9, 0]] })).toThrowError(/point_out_of_range/);
    const plain = loadRecording('plain').source;
    const plainPlan = csv.buildPlan(plain, {});
    expect(plainPlan.coordinate_space).toBe('sensor_identity');
    expect(plainPlan.mapping.applied).toBe(false);
    expect(plainPlan.mapping.identity).toBe(true);
    expect(plainPlan.column_count).toBe(149);
  });

  it('encodes special R16 codes and quality/pressure columns exactly as desktop', async () => {
    const { source } = main();
    const { result, bytes } = await runBlob(source, {
      content: 'frame', frame_index: 0, coordinate_space: 'board',
      measures: ['ohm', 'code', 'quality', 'pressure'],
    }, 'codes_probe');
    expect(result.ok).toBe(true);
    const parsed = parseCsv(bytes.get('codes_probe.csv')!);
    expect(parsed.header.slice(5, 9)).toEqual(['R01C01_ohm', 'R01C01_code', 'R01C01_quality', 'R01C01_kPa']);
    const col = (name: string): number => parsed.header.indexOf(name);
    const cell = (_row: number, name: string): string => parsed.rows[0]![col(name)]!;
    // Board row 1 (row index 0): 0 ohm valid, 0.125, 1000, 4000, 4001, 25000, 100000, 1e6, 1e7, 1e8, reserved, saturated.
    expect(cell(0, 'R01C01_ohm')).toBe('0'); expect(cell(0, 'R01C01_code')).toBe('0'); expect(cell(0, 'R01C01_quality')).toBe('ok'); expect(cell(0, 'R01C01_kPa')).toBe('');
    expect(cell(0, 'R01C02_ohm')).toBe('0.125'); expect(cell(0, 'R01C02_kPa')).toBe(''); // 78.125? no: 0.125 ohm is below 100 ohm calibration range -> blank
    expect(cell(0, 'R01C03_ohm')).toBe('1000'); expect(cell(0, 'R01C04_ohm')).toBe('4000');
    expect(cell(0, 'R01C04_kPa')).toBe(''); // 4000 ohm above 2000 ohm calibration range -> blank
    expect(cell(0, 'R01C05_ohm')).toBe('4001'); expect(cell(0, 'R01C06_ohm')).toBe('25000');
    expect(cell(0, 'R01C07_ohm')).toBe('100000'); expect(cell(0, 'R01C08_ohm')).toBe('1000000');
    expect(cell(0, 'R01C09_ohm')).toBe('10000000'); expect(cell(0, 'R01C10_ohm')).toBe('100000000');
    expect(cell(0, 'R01C11_ohm')).toBe(''); expect(cell(0, 'R01C11_code')).toBe('65001'); expect(cell(0, 'R01C11_quality')).toBe('reserved'); expect(cell(0, 'R01C11_kPa')).toBe('');
    expect(cell(0, 'R01C12_ohm')).toBe(''); expect(cell(0, 'R01C12_code')).toBe('65533'); expect(cell(0, 'R01C12_quality')).toBe('saturated');
    // Board row 2: over-range, invalid, 4767 -> 595.875 ohm (pressure present), 625 -> 78.125 ohm (below calibration -> blank).
    expect(cell(0, 'R02C01_ohm')).toBe(''); expect(cell(0, 'R02C01_code')).toBe('65534'); expect(cell(0, 'R02C01_quality')).toBe('over_range');
    expect(cell(0, 'R02C02_ohm')).toBe(''); expect(cell(0, 'R02C02_code')).toBe('65535'); expect(cell(0, 'R02C02_quality')).toBe('invalid');
    expect(cell(0, 'R02C03_ohm')).toBe('595.875'); expect(cell(0, 'R02C03_code')).toBe('4767'); expect(cell(0, 'R02C03_quality')).toBe('ok');
    expect(cell(0, 'R02C03_kPa')).not.toBe('');
    expect(cell(0, 'R02C04_ohm')).toBe('78.125'); expect(cell(0, 'R02C04_quality')).toBe('ok'); expect(cell(0, 'R02C04_kPa')).toBe('');
    // Missing/invalid cells are blank, never "0"; 0 ohm is present only when valid.
    const blanks = parsed.rows[0]!.filter((x) => x === '').length;
    expect(blanks).toBeGreaterThan(0);
    for (const row of parsed.rows) {
      for (let i = 0; i < parsed.header.length; i++) {
        const h = parsed.header[i]!;
        if (h.endsWith('_quality')) {
          expect(['ok', 'reserved', 'saturated', 'over_range', 'invalid']).toContain(row[i]);
        }
      }
    }
  });

  it('unwraps the 32-bit device counter and formats host time from integer nanoseconds', () => {
    const golden = parseCsv(new Uint8Array(fs.readFileSync(path.join(FIX, 'desktop_9x9_sensor_allfields_wide.csv'))));
    const idx = (name: string): number => golden.header.indexOf(name);
    const unwrapped = golden.rows.map((r) => r[idx('device_us_unwrapped')]);
    expect(unwrapped).toEqual(['0', '3096', '5096', '7096', '9096', '11096', '13096', '15096', '17096', '19096']);
    expect(golden.rows.map((r) => r[idx('device_us_raw')])).toEqual(['4294965200', '1000', '3000', '5000', '7000', '9000', '11000', '13000', '15000', '17000']);
    expect(golden.rows.map((r) => r[idx('host_rel_s')])).toEqual(['0.000000', '0.002000', '0.004000', '0.006000', '0.008000', '0.008000', '0.012000', '0.014000', '0.016000', '0.020000']);
    expect(golden.rows.map((r) => r[idx('host_utc')])[0]).toBe('2023-11-14T22:13:20.000000Z');
    expect(golden.rows.map((r) => r[idx('host_utc')])[9]).toBe('2023-11-14T22:13:20.020000Z');
    expect(golden.rows.map((r) => r[idx('frame_index')])).toEqual(['0', '1', '2', '3', '4', '5', '6', '7', '8', '9']);
  });

  it('long table is frame-major with unique (frame_index,row1,col1) and row-major point order', () => {
    const golden = parseCsv(new Uint8Array(fs.readFileSync(path.join(FIX, 'desktop_9x9_sensor_long.csv'))));
    expect(golden.header).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc', 'row1', 'col1', 'resistance_ohm']);
    expect(golden.rows.length).toBe(810);
    const keys = new Set<string>();
    for (const row of golden.rows) {
      const key = row[0] + ':' + row[5] + ':' + row[6];
      expect(keys.has(key)).toBe(false);
      keys.add(key);
    }
    expect(keys.size).toBe(810);
    expect(golden.rows[0]!.slice(0, 8)).toEqual(['0', '10', '4294965200', '0.000000', '2023-11-14T22:13:20.000000Z', '1', '1', '132']);
    expect(golden.rows[1]!.slice(5, 8)).toEqual(['1', '2', '131.125']);
    expect(golden.rows[2]!.slice(5, 8)).toEqual(['1', '3', '131.625']);
    expect(golden.rows[8]!.slice(5, 8)).toEqual(['1', '9', '132.125']);
    expect(golden.rows[9]!.slice(5, 8)).toEqual(['2', '1', '10000000']); // 13_A mapping lands on board (1,9) special 63200
    expect(golden.rows[80]!.slice(0, 8)).toEqual(['0', '10', '4294965200', '0.000000', '2023-11-14T22:13:20.000000Z', '9', '9', '127.625']);
    expect(golden.rows[81]!.slice(0, 8)).toEqual(['1', '11', '1000', '0.002000', '2023-11-14T22:13:20.002000Z', '1', '1', '132.375']);
    expect(golden.rows[809]!.slice(0, 8)).toEqual(['9', '20', '17000', '0.020000', '2023-11-14T22:13:20.020000Z', '9', '9', '131']);
  });

  it('matrix layout repeats frame identity and row labels; current-frame wide is a deep snapshot', async () => {
    const golden = parseCsv(new Uint8Array(fs.readFileSync(path.join(FIX, 'desktop_9x9_frame_matrix.csv'))));
    expect(golden.header.slice(0, 7)).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc', 'row1', 'C01_ohm']);
    expect(golden.header.length).toBe(15);
    expect(golden.rows.length).toBe(9);
    expect(golden.rows.map((r) => r[5])).toEqual(['R01', 'R02', 'R03', 'R04', 'R05', 'R06', 'R07', 'R08', 'R09']);
    for (const row of golden.rows) expect(row.slice(0, 5)).toEqual(['4', '15', '7000', '0.008000', '2023-11-14T22:13:20.008000Z']);

    const codes = new Uint16Array([0, 1, 2, 65535]);
    const snapshot = csv.createCurrentFrameSource({
      codes, rows: 2, cols: 2, seq: 77, deviceUs: 123456, recvMonoNs: 1_234_567_890_123_456_789n,
      recvUnixNs: 1_700_000_000_000_000_000n, frameIndex: 7, board: { key: 'sim:2x2', source: 'sim' }, name: 'snap',
    });
    codes[0] = 65000; // mutate live buffer after snapshot; snapshot must keep 0
    expect(Array.from(snapshot.readCodes({ i: 7, seq: 77, us: 123456, recvMonoNs: 0n, recvUnixNs: 0n, offset: 0, length: 8 }))).toEqual([0, 1, 2, 65535]);
    const plan = csv.buildPlan(snapshot, { content: 'frame', layout: 'wide' });
    expect(plan.rows).toBe(2); expect(plan.output_frames).toBe(1);
    expect(plan.range_resolved.target_frame_index).toBe(7);
    const { result, bytes } = await runBlob(snapshot, { content: 'frame', layout: 'wide' }, 'snap');
    expect(result.ok).toBe(true);
    const parsed = parseCsv(bytes.get('snap.csv')!);
    expect(parsed.header).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc', 'R01C01_ohm', 'R01C02_ohm', 'R02C01_ohm', 'R02C02_ohm']);
    expect(parsed.rows[0]).toEqual(['7', '77', '123456', '0.000000', '2023-11-14T22:13:20.000000Z', '0', '0.125', '0.25', '']);
    expect(() => csv.buildPlan(snapshot, { content: 'frame', frame_index: 8 })).toThrowError(/frame_out_of_range/);
    const matrix = csv.buildPlan(snapshot, { content: 'frame', layout: 'matrix' });
    expect(matrix.table_count).toBe(1);
    expect(matrix.tables[0]!.columns).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc', 'row1', 'C01_ohm', 'C02_ohm']);
    expect(() => csv.buildPlan(snapshot, { content: 'frame', layout: 'matrix', extraction: { mode: 'every_n', every_n: 2 } })).toThrowError(/invalid_extraction/);
    expect(() => csv.buildPlan(snapshot, { content: 'temperature' })).toThrowError(/no_temperature_data/);
  });

  it('temperature event stream is independent, blanks invalid statuses and respects time ranges', async () => {
    const golden = parseCsv(new Uint8Array(fs.readFileSync(path.join(FIX, 'desktop_9x9_temperature.csv'))));
    expect(golden.header).toEqual(['host_utc', 'host_rel_s', 'frame_us', 'boot', 'source_id', 'kind', 'status', 'value_c', 'value_centi_c', 'sample_us', 'age_us']);
    expect(golden.rows.length).toBe(13);
    expect(golden.rows[0]).toEqual(['2023-11-14T22:13:20.000000Z', '0.000000', '4294965200', '123', '0', '0', '0', '25.00', '2500', '1000', '10']);
    expect(golden.rows[1]!.slice(7, 9)).toEqual(['25.12', '2512']);
    expect(golden.rows[2]).toEqual(['2023-11-14T22:13:20.000000Z', '0.000000', '4294965200', '123', '2', '2', '6', '', '', '', '99']);
    expect(golden.rows[3]).toEqual(['2023-11-14T22:13:20.000000Z', '0.000000', '4294965200', '123', '3', '3', '0', '', '', '3000', '5']);
    expect(golden.rows[5]).toEqual(['2023-11-14T22:13:20.004000Z', '0.004000', '1000', '123', '1', '1', '2', '', '', '2000', '20']);
    expect(golden.rows[9]!.slice(7, 9)).toEqual(['0.00', '0']);
    expect(golden.rows[11]).toEqual(['2023-11-14T22:13:20.025000Z', '0.025000', '17000', '123', '2', '2', '6', '', '', '', '99']);

    const { source } = main();
    const lastCsv = parseCsv(new Uint8Array(fs.readFileSync(path.join(FIX, 'desktop_9x9_temperature_last.csv'))));
    expect(lastCsv.rows.length).toBe(5);
    expect(lastCsv.rows[0]!.slice(1, 2)).toEqual(['0.012000']);
    expect(lastCsv.rows[4]!.slice(1, 2)).toEqual(['0.025000']);
    const plan = csv.buildPlan(source, { content: 'temperature' });
    expect(plan.units_kind).toBe('entries');
    expect(plan.output_frames).toBe(5); // 5 events
    expect(plan.data_rows).toBe(13); // 13 entries
    expect(() => csv.buildPlan(source, { content: 'temperature', range: { mode: 'time', start_s: 0.03, end_s: 0.04 } })).toThrowError(/empty_selection/);
    expect(() => csv.buildPlan(source, { content: 'temperature', range: { mode: 'frames', start_frame: 0, end_frame: 1 } })).toThrowError(/invalid_range/);
    expect(() => csv.buildPlan(source, { content: 'temperature', extraction: { mode: 'every_n', every_n: 2 } })).toThrowError(/invalid_extraction/);
    expect(() => csv.buildPlan(loadRecording('plain').source, { content: 'temperature' })).toThrowError(/no_temperature_data/);
  });
});

// ===========================================================================
// 4. Chunking, hashing, estimates, download strategies and FSA/Blob orchestration
// ===========================================================================
class MockWritable {
  chunks: Uint8Array[] = [];
  closed = false;
  aborted = false;
  writes = 0;
  activeWrites = 0;
  maxConcurrent = 0;
  writeDelayMs: number;
  failOnWrite: Error | null;
  failOnClose: Error | null;
  closeGate: { promise: Promise<void>; resolve: () => void } | null;
  abortGate: { promise: Promise<void>; resolve: () => void } | null;
  constructor(opts: { writeDelayMs?: number; failOnWrite?: Error | null; failOnClose?: Error | null; deferClose?: boolean } = {}) {
    this.writeDelayMs = opts.writeDelayMs ?? 0;
    this.failOnWrite = opts.failOnWrite ?? null;
    this.failOnClose = opts.failOnClose ?? null;
    this.closeGate = opts.deferClose ? (() => { let resolve!: () => void; const promise = new Promise<void>((r) => { resolve = r; }); return { promise, resolve }; })() : null;
  }
  async write(data: Uint8Array): Promise<void> {
    if (this.closed || this.aborted) throw new Error('write after close/abort');
    this.writes += 1;
    this.activeWrites += 1;
    this.maxConcurrent = Math.max(this.maxConcurrent, this.activeWrites);
    if (this.writeDelayMs > 0) await new Promise((r) => setTimeout(r, this.writeDelayMs));
    this.activeWrites -= 1;
    if (this.failOnWrite) throw this.failOnWrite;
    this.chunks.push(data.slice());
  }
  async close(): Promise<void> {
    if (this.failOnClose) throw this.failOnClose;
    if (this.closeGate) await this.closeGate.promise;
    this.closed = true;
  }
  async abort(): Promise<void> {
    this.aborted = true;
    if (this.abortGate) await this.abortGate.promise;
  }
  bytes(): Uint8Array { return concatBytes(this.chunks); }
}

class MockFileHandle {
  name: string;
  writable: MockWritable;
  createCalls = 0;
  constructor(name: string, writable: MockWritable) { this.name = name; this.writable = writable; }
  async createWritable(): Promise<MockWritable> { this.createCalls += 1; return this.writable; }
}

class MockDirHandle {
  name: string;
  files = new Map<string, MockFileHandle>();
  dirs = new Map<string, MockDirHandle>();
  log: string[] = [];
  factory: (name: string) => MockWritable;
  constructor(name = 'picked-folder', factory: (name: string) => MockWritable = () => new MockWritable()) {
    this.name = name;
    this.factory = factory;
  }
  async getFileHandle(name: string, options?: { create?: boolean }): Promise<MockFileHandle> {
    const existing = this.files.get(name);
    if (existing) return existing;
    if (options?.create) {
      const fh = new MockFileHandle(name, this.factory(name));
      this.files.set(name, fh);
      this.log.push('create:' + name);
      return fh;
    }
    throw Object.assign(new Error('not found: ' + name), { name: 'NotFoundError' });
  }
  async getDirectoryHandle(name: string, options?: { create?: boolean }): Promise<MockDirHandle> {
    const existing = this.dirs.get(name);
    if (existing) return existing;
    if (options?.create) {
      const dir = new MockDirHandle(name, this.factory);
      this.dirs.set(name, dir);
      this.log.push('mkdir:' + name);
      return dir;
    }
    throw Object.assign(new Error('not found dir: ' + name), { name: 'NotFoundError' });
  }
  async removeEntry(name: string, options?: { recursive?: boolean }): Promise<void> {
    const dir = this.dirs.get(name);
    if (dir) {
      if (!options?.recursive && (dir.files.size > 0 || dir.dirs.size > 0)) {
        throw Object.assign(new Error('directory not empty'), { name: 'InvalidModificationError' });
      }
      this.dirs.delete(name);
      this.log.push('rmdir:' + name);
      return;
    }
    if (this.files.has(name)) {
      this.files.delete(name);
      this.log.push('rm:' + name);
      return;
    }
    throw Object.assign(new Error('not found: ' + name), { name: 'NotFoundError' });
  }
}

describe('hashing, chunk planning and streaming volume writer', () => {
  it('implements SHA-256 matching known vectors and incremental updates', () => {
    const enc = new TextEncoder();
    expect(csv.sha256Hex(enc.encode(''))).toBe('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855');
    expect(csv.sha256Hex(enc.encode('abc'))).toBe('ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad');
    expect(csv.sha256Hex(enc.encode('hello'))).toBe('2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824');
    const long = enc.encode('abcdbcdecdefdefgefghfghighijhijkijkljklmklmnlmnomnopnopq');
    expect(csv.sha256Hex(long)).toBe('248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1');
    const h = new csv.Sha256();
    h.update(long.subarray(0, 7)); h.update(long.subarray(7, 30)); h.update(long.subarray(30));
    expect(h.digestHex()).toBe('248d6a61d20638b8e5c026930c3e6039a33ce45964ff2167f6ecedd419db06c1');
  });

  it('sets default limits (256 MiB / 1,000,000 rows) and a smaller 32 MiB browser-download limit', () => {
    const auto = csv.normalizeChunkPolicy();
    expect(auto.mode).toBe('auto');
    expect(auto.max_bytes).toBe(256 * 1024 * 1024);
    expect(auto.max_data_rows).toBe(1_000_000);
    expect(csv.chunkPolicyLimits(auto)).toEqual({ mode: 'auto', bytes: 268435456, data_rows: 1000000, frames: null, seconds: null });
    const dl = csv.recommendedChunkPolicy('browser-download');
    expect(dl.max_bytes).toBe(32 * 1024 * 1024);
    expect(dl.max_data_rows).toBe(1_000_000);
    const fs = csv.recommendedChunkPolicy('file-system');
    expect(fs.max_bytes).toBe(256 * 1024 * 1024);
    expect(csv.chunkPolicyLimits(csv.normalizeChunkPolicy({ mode: 'single' }))).toEqual({ mode: 'single', bytes: null, data_rows: null, frames: null, seconds: null });
    expect(csv.chunkPolicyLimits(csv.normalizeChunkPolicy({ mode: 'custom', custom_frames: 3, custom_seconds: 2.5 }))).toEqual({ mode: 'custom', bytes: null, data_rows: null, frames: 3, seconds: 2.5 });
    expect(() => csv.normalizeChunkPolicy({ mode: 'bogus' })).toThrowError(/invalid_chunk_policy/);
    expect(() => csv.normalizeChunkPolicy({ mode: 'custom' })).toThrowError(/invalid_chunk_policy/);
    expect(() => csv.normalizeChunkPolicy({ mode: 'auto', maxBytes: 0 })).toThrowError(/invalid_chunk_policy/);
    expect(() => csv.normalizeChunkPolicy({ mode: 'auto', maxDataRows: 0 })).toThrowError(/invalid_chunk_policy/);
  });

  it('rotates exactly on byte/row/frame/second boundaries and never splits units', () => {
    const limits = csv.chunkPolicyLimits(csv.normalizeChunkPolicy());
    const state = (over: Record<string, unknown> = {}) => ({
      bytes: 100, data_rows: 1, frames: 1, first_rel_ns: 0n, last_rel_ns: 0n,
      first_frame_index: 0, last_frame_index: 0, first_seq: 0, last_seq: 0, ...over,
    });
    expect(csv.shouldRotate(limits, null, 1000, 1, 0n)).toBe(false);
    // 1,000,000 data rows: the row that makes exactly 1,000,000 still fits; the next one rotates.
    expect(csv.shouldRotate(limits, state({ data_rows: 999_999 }), 100, 1, 0n)).toBe(false);
    expect(csv.shouldRotate(limits, state({ data_rows: 1_000_000 }), 100, 1, 0n)).toBe(true);
    expect(csv.shouldRotate(limits, state({ data_rows: 999_900 }), 100, 100, 0n)).toBe(false);
    expect(csv.shouldRotate(limits, state({ data_rows: 999_900 }), 100, 101, 0n)).toBe(true);
    // 256 MiB actual bytes (header already included in current.bytes / unit bytes include CRLF).
    expect(csv.shouldRotate(limits, state({ bytes: 256 * 1024 * 1024 - 10 }), 10, 1, 0n)).toBe(false);
    expect(csv.shouldRotate(limits, state({ bytes: 256 * 1024 * 1024 - 10 }), 11, 1, 0n)).toBe(true);
    // custom frames / seconds
    const byFrames = csv.chunkPolicyLimits(csv.normalizeChunkPolicy({ mode: 'custom', custom_frames: 3 }));
    expect(csv.shouldRotate(byFrames, state({ frames: 2 }), 100, 1, 0n)).toBe(false);
    expect(csv.shouldRotate(byFrames, state({ frames: 3 }), 100, 1, 0n)).toBe(true);
    const bySeconds = csv.chunkPolicyLimits(csv.normalizeChunkPolicy({ mode: 'custom', custom_seconds: 2 }));
    expect(csv.shouldRotate(bySeconds, state({ first_rel_ns: 0n }), 100, 1, 1_999_999_999n)).toBe(false);
    expect(csv.shouldRotate(bySeconds, state({ first_rel_ns: 0n }), 100, 1, 2_000_000_000n)).toBe(true);
    // A single oversized unit is never split: first unit stays even if bigger than limit.
    const tiny = csv.chunkPolicyLimits(csv.normalizeChunkPolicy({ mode: 'custom', custom_bytes: 10 }));
    expect(csv.shouldRotate(tiny, state({ bytes: 5, frames: 1 }), 1000, 1, 0n)).toBe(true);
    expect(csv.shouldRotate(tiny, null, 1000, 1, 0n)).toBe(false);
  });

  it('plans volume boundaries from whole records', () => {
    const limits = csv.chunkPolicyLimits(csv.normalizeChunkPolicy({ mode: 'custom', custom_bytes: 50 }));
    // header 10, units of 20 bytes: 10+20=30 fits, 30+20=50 fits, +20=70 rotates -> starts [0, 2]
    const starts = csv.planVolumeBoundaries(10, [0, 1, 2, 3, 4].map((i) => ({ bytes: 20, rows: 1, relNs: BigInt(i) * 1_000_000n })), limits);
    expect(starts).toEqual([0, 2, 4]);
    const rowLimits = csv.chunkPolicyLimits(csv.normalizeChunkPolicy({ mode: 'custom', custom_frames: 3 }));
    expect(csv.planVolumeBoundaries(5, [0, 1, 2, 3, 4, 5, 6].map((i) => ({ bytes: 1, rows: 1, relNs: BigInt(i) })), rowLimits)).toEqual([0, 3, 6]);
  });

  it('TableChunkWriter writes BOM+header per volume, awaits backpressure and reports hashes', async () => {
    const table: csv.PlannedTable = { table: 1, kind: 'points', points: [[0, 0]], column_count: 2, columns: ['a', 'b'], first_column: 'a', last_column: 'b', frame_keys: [] };
    const headerBytes = 3 + 3 + 2; // BOM + 'a,b' + CRLF = 8
    const limits = csv.chunkPolicyLimits(csv.normalizeChunkPolicy({ mode: 'custom', custom_bytes: headerBytes + 10 }));
    const sinks: MockWritable[] = [];
    const writer = new csv.TableChunkWriter({
      tableIndex: 1, tableCount: 1, table, limits,
      openVolume: async () => { const w = new MockWritable({ writeDelayMs: 1 }); sinks.push(w); return w; },
    });
    const enc = (row: string): csv.EncodedFrame => ({ rows: [row], byteLen: row.length + 2, dataRows: 1 });
    const entry = (i: number): csv.CsvIndexEntry => ({ i, seq: i, us: i, recvMonoNs: 0n, recvUnixNs: 0n, offset: 0, length: 0 });
    await writer.add(enc('1,2'), entry(0), 0n);
    await writer.add(enc('3,4'), entry(1), 2_000_000n); // header(8) + 2 rows(5+5) = 18 fits the 18-byte limit
    await writer.add(enc('5,6'), entry(2), 4_000_000n); // 18+5 = 23 > 18 -> rotate
    const records = await writer.finish();
    expect(records.length).toBe(2);
    expect(records[0]).toMatchObject({ part: 1, file: 'part_0001.csv', table: 1, bytes: 18, data_rows: 2, frames: 2, header_rows: 1, first_frame_index: 0, last_frame_index: 1, first_seq: 0, last_seq: 1, first_host_rel_s: 0, last_host_rel_s: 0.002 });
    expect(records[1]).toMatchObject({ part: 2, file: 'part_0002.csv', bytes: 13, data_rows: 1, frames: 1, first_frame_index: 2, last_frame_index: 2, first_host_rel_s: 0.004, last_host_rel_s: 0.004 });
    expect(records[0]!.sha256).toBe(csv.sha256Hex(new TextEncoder().encode('\uFEFFa,b\r\n1,2\r\n3,4\r\n')));
    expect(records[0]!.key_range).toEqual({ frame_index: [0, 1], seq: [0, 1] });
    expect(sinks[0]!.bytes()).toEqual(new TextEncoder().encode('\uFEFFa,b\r\n1,2\r\n3,4\r\n'));
    expect(sinks[1]!.bytes()).toEqual(new TextEncoder().encode('\uFEFFa,b\r\n5,6\r\n'));
    expect(sinks[0]!.maxConcurrent).toBe(1);
    expect(sinks[0]!.closed).toBe(true);
    expect(sinks[0]!.chunks[0]!.slice(0, 3)).toEqual(new Uint8Array([0xef, 0xbb, 0xbf]));
  });

  it('keeps an oversized record whole and emits desktop oversize warnings', async () => {
    const table: csv.PlannedTable = { table: 1, kind: 'points', points: [], column_count: 2, columns: ['a', 'b'], first_column: 'a', last_column: 'b', frame_keys: [] };
    const limits: csv.ChunkLimits = { mode: 'custom', bytes: 5, data_rows: 2, frames: null, seconds: null };
    const sinks: MockWritable[] = [];
    const writer = new csv.TableChunkWriter({
      tableIndex: 1, tableCount: 1, table, limits,
      openVolume: async () => { const w = new MockWritable(); sinks.push(w); return w; },
    });
    const enc: csv.EncodedFrame = { rows: ['1,2', '3,4', '5,6'], byteLen: 15, dataRows: 3 };
    const entry: csv.CsvIndexEntry = { i: 0, seq: 0, us: 0, recvMonoNs: 0n, recvUnixNs: 0n, offset: 0, length: 0 };
    await writer.add(enc, entry, 0n);
    expect(writer.lastWarnings.map((w) => w.code)).toEqual(['oversized_frame_bytes', 'oversized_frame_rows']);
    await writer.add(enc, { ...entry, i: 1 }, 1_000_000n);
    const records = await writer.finish();
    expect(records.length).toBe(2); // whole record stayed in volume 1; next record rotates
    expect(records[0]!.frames).toBe(1);
    expect(records[0]!.data_rows).toBe(3);
    expect(records[0]!.bytes).toBe(8 + 15);
    expect(sinks[0]!.bytes().length).toBe(23);
  });

  it('refuses a second volume when maxVolumes=1 (single-file destination)', async () => {
    const table: csv.PlannedTable = { table: 1, kind: 'points', points: [], column_count: 2, columns: ['a', 'b'], first_column: 'a', last_column: 'b', frame_keys: [] };
    const limits = csv.chunkPolicyLimits(csv.normalizeChunkPolicy({ mode: 'custom', custom_frames: 1 }));
    const opened: MockWritable[] = [];
    const writer = new csv.TableChunkWriter({
      tableIndex: 1, tableCount: 1, table, limits, maxVolumes: 1,
      openVolume: async () => { const w = new MockWritable(); opened.push(w); return w; },
    });
    const enc: csv.EncodedFrame = { rows: ['1,2'], byteLen: 4, dataRows: 1 };
    const entry: csv.CsvIndexEntry = { i: 0, seq: 0, us: 0, recvMonoNs: 0n, recvUnixNs: 0n, offset: 0, length: 0 };
    await writer.add(enc, entry, 0n);
    await expect(writer.add(enc, { ...entry, i: 1 }, 1_000_000n)).rejects.toThrowError(/multiple_volumes_required/);
    expect(opened.length).toBe(1);
    expect(writer.recordsSoFar.length).toBe(0);
    await writer.abort();
    expect(opened[0]!.aborted).toBe(true);
  });

  it('estimates volumes with the desktop model (10 volumes for 1.8M wide frames; 260 for long)', () => {
    const limits = csv.chunkPolicyLimits(csv.normalizeChunkPolicy());
    // Desktop README: 12x12 wide 1,358 B/frame, 1.8M frames, 256 MiB volumes -> 10 volumes.
    expect(csv.chunksForTable(1_800_000, 1358, 1, 900, limits, 0.002)).toBe(10);
    // Long table: 81 points/frame? Desktop README 12x12 144 points -> 6,944 frames = 999,936 rows per volume -> 260 volumes.
    expect(csv.chunksForTable(1_800_000, 144 * 60, 144, 900, limits, 0.002)).toBe(260);
    // 32x32 10 Hz x 1 h = 36,000 frames at 9,273 B/frame -> 2 volumes.
    expect(csv.chunksForTable(36_000, 9273, 1, 10_000, limits, 0.1)).toBe(2);
  });

  it('prepareCsvExport estimates from real sample rows, marks estimate-only and checks free space', () => {
    const { source } = loadRecording('main');
    const wide = csv.prepareCsvExport({ source, selection: {}, freeBytes: 1000 });
    expect(wide.estimate.estimate_only).toBe(true);
    expect(wide.estimate.method).toBe('sampled_first_mid_last');
    expect(wide.estimate.samples).toBe(5);
    expect(wide.estimate.estimated_frames).toBe(10);
    expect(wide.estimate.estimated_data_rows).toBe(10);
    expect(wide.estimate.estimated_columns).toBe(86);
    expect(wide.estimate.estimated_chunks).toBe(1);
    expect(wide.estimate.estimated_data_bytes).toBeGreaterThan(5800);
    expect(wide.estimate.estimated_header_bytes).toBeGreaterThan(700);
    expect(wide.estimate.estimated_metadata_bytes).toBeGreaterThan(2000);
    expect(wide.estimate.required_bytes).toBe(Math.ceil((wide.estimate.estimated_bytes as number) * 1.1));
    expect(wide.estimate.sufficient).toBe(false);
    expect(wide.estimate.free_bytes).toBe(1000);
    const ample = csv.prepareCsvExport({ source, selection: {}, freeBytes: 10_000_000 });
    expect(ample.estimate.sufficient).toBe(true);
    const multi = csv.prepareCsvExport({ source, selection: { content: 'full_array', layout: 'wide', chunks: { mode: 'custom', custom_bytes: 3000, custom_frames: 4 } } });
    expect(multi.estimate.estimated_chunks).toBe(4); // matches the actual 4 desktop volumes
    const temp = csv.prepareCsvExport({ source, selection: { content: 'temperature' } });
    expect(temp.estimate.samples).toBe(5); // all 5 events serialized
    expect(temp.estimate.estimated_frames).toBe(5);
    expect(temp.estimate.estimated_data_rows).toBe(13);
    expect(temp.estimate.estimated_chunks).toBe(1);
    const noMeta = csv.prepareCsvExport({ source, selection: { metadata: false } });
    expect(noMeta.estimate.estimated_metadata_bytes).toBe(0);
  });

  it('splits ultra-wide tables by points (100x100, 4 measures -> 3 tables, never truncated)', async () => {
    const codes = new Uint32Array(10000);
    codes[0] = 0; codes[1] = 65535; codes[2] = 65001; codes[3] = 65533; codes[4] = 65534;
    for (let i = 5; i < 10000; i++) codes[i] = (1000 + i) % 65001;
    const src = csv.createCurrentFrameSource({ codes, rows: 100, cols: 100, seq: 1, deviceUs: 0, recvMonoNs: 0n, recvUnixNs: 1_700_000_000_000_000_000n, board: { key: 'sim:100x100', source: 'sim' }, name: 'hundred' });
    const sel = { content: 'full_array', layout: 'wide', measures: ['ohm', 'code', 'quality', 'pressure'] } as const;
    const plan = csv.buildPlan(src, sel);
    expect(plan.table_count).toBe(3);
    expect(plan.tables.map((t) => t.column_count)).toEqual([16381, 16381, 7253]);
    expect(plan.tables.every((t) => t.column_count <= 16384)).toBe(true);
    expect(plan.column_count).toBe(16381);
    expect(plan.column_count_total).toBe(40015);
    expect(plan.excel.column_warning).toBe(false);
    expect(plan.data_rows).toBe(3); // one row per table for this single frame
    expect(plan.warnings.map((w) => w.code)).toContain('wide_columns_split');
    expect(plan.tables[0]!.columns.length).toBe(16381);
    expect(plan.tables[0]!.columns[5]).toBe('R001C001_ohm');
    expect(plan.tables[1]!.columns[5]).toBe('R041C095_ohm'); // point index 4094 -> row 41, col 95 (1-based); frame keys repeated
    expect(plan.tables[1]!.columns[9]).toBe('R041C096_ohm');
    expect(plan.tables[2]!.columns[5]).toBe('R082C089_ohm'); // point index 8188 -> row 82, col 89
    expect(plan.tables[2]!.columns[plan.tables[2]!.columns.length - 1]).toBe('R100C100_kPa');
    const { result, blobs } = await runBlob(src, sel, 'hundred_export', { computeEstimate: false, hash: false, yieldEvery: 0 });
    expect(result.ok, JSON.stringify(result)).toBe(true);
    expect(result.mode).toBe('directory');
    const csvs = blobs.filter((b) => b.role === 'csv');
    expect(csvs.map((b) => b.fileName)).toEqual(['table_0001_part_0001.csv', 'table_0002_part_0001.csv', 'table_0003_part_0001.csv']);
    const first = parseCsv(await blobBytes(csvs[0]!.blob));
    expect(first.header.length).toBe(16381);
    expect(first.header.slice(0, 5)).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc']);
    expect(first.rows.length).toBe(1);
    expect(first.rows[0]!.slice(0, 5)).toEqual(['0', '1', '0', '0.000000', '2023-11-14T22:13:20.000000Z']);
    expect(first.rows[0]![first.header.indexOf('R001C001_ohm')]).toBe('0');
    const second = parseCsv(await blobBytes(csvs[1]!.blob));
    expect(second.header.length).toBe(16381);
    expect(second.header[5]).toBe('R041C095_ohm');
    // Single-table no-split requires excel_ack and keeps all 40,005 columns.
    const noSplit = { content: 'full_array', layout: 'wide', measures: ['ohm', 'code', 'quality', 'pressure'], split_columns: false } as const;
    const noSplitPlan = csv.buildPlan(src, noSplit);
    expect(noSplitPlan.table_count).toBe(1);
    expect(noSplitPlan.column_count).toBe(40005);
    expect(noSplitPlan.excel.column_warning).toBe(true);
    const dom = new MockDirHandle('parent');
    const preflight = await csv.runCsvExport({ source: src, selection: noSplit, name: 'wide_no_split', destination: csv.createBlobDestination(), computeEstimate: false, yieldEvery: 0 });
    expect(preflight.ok).toBe(false);
    expect(preflight.code).toBe('excel_limit_ack_required');
    expect(preflight.saved).toBe(false);
    const ack = await runBlob(src, { ...noSplit, excel_ack: true, chunks: { mode: 'single' }, metadata: false }, 'wide_ack', { computeEstimate: false, hash: false });
    expect(ack.result.ok).toBe(true);
    expect(ack.result.mode).toBe('single_file');
    const ackCsv = parseCsv(ack.bytes.get('wide_ack.csv')!);
    expect(ackCsv.header.length).toBe(40005);
    expect(ackCsv.rows.length).toBe(1);
    void dom;
  });

  it('computes Excel worksheet warnings from row/column limits', () => {
    const tables: csv.PlannedTable[] = [{ table: 1, kind: 'points', column_count: 86, columns: [], first_column: '', last_column: '', frame_keys: [] }];
    const singleSel = csv.normalizeSelection({ content: 'full_array', chunks: { mode: 'single' } });
    expect(csv.buildExcelInfo(singleSel, tables, [1], 'frames', 1_048_575).row_warning).toBe(false);
    expect(csv.buildExcelInfo(singleSel, tables, [1], 'frames', 1_048_576).row_warning).toBe(true);
    const autoSel = csv.normalizeSelection({ content: 'full_array' });
    expect(csv.buildExcelInfo(autoSel, tables, [1], 'frames', 10_000_000).row_warning).toBe(false); // auto chunks cap at 1M rows/volume
    expect(csv.buildExcelInfo(autoSel, tables, [81], 'frames', 10_000_000).row_warning).toBe(false);
    const customFrames = csv.normalizeSelection({ content: 'full_array', layout: 'long', chunks: { mode: 'custom', custom_frames: 20_000 } });
    expect(csv.buildExcelInfo(customFrames, tables, [81], 'frames', 1_000_000).row_warning).toBe(true);
    const wide: csv.PlannedTable[] = [{ ...tables[0]!, column_count: 16_385 }];
    expect(csv.buildExcelInfo(autoSel, wide, [1], 'frames', 10).column_warning).toBe(true);
    expect(csv.buildExcelInfo(autoSel, tables, [1], 'frames', 10).any_warning).toBe(false);
  });
});

describe('download orchestration: Blob fallback, File System Access, cancellation and errors', () => {
  const wide = () => loadRecording('main');
  const goldenWide = () => new Uint8Array(fs.readFileSync(path.join(FIX, 'desktop_9x9_sensor_wide.csv')));
  const multiSel = { content: 'full_array', layout: 'wide', chunks: { mode: 'custom', custom_bytes: 3000, custom_frames: 4 } };

  it('Blob fallback returns download-ready (never saved), offers CSV+metadata links and revokes URLs explicitly', async () => {
    const { source } = wide();
    const { destination, result } = await runBlob(source, {}, 'blob_wide');
    expect(result.ok).toBe(true);
    expect(result.saved).toBe(false);
    expect(result.status).toBe('download-ready');
    expect(result.code).toBe('download_ready');
    expect(result.outputs).toEqual([
      { fileName: 'blob_wide.csv', role: 'csv', bytes: 6824 },
      { fileName: 'blob_wide.metadata.json', role: 'metadata', bytes: (result.metadata as any).actual.metadata_bytes },
    ]);
    const created: string[] = [];
    const revoked: string[] = [];
    const links = csv.createBlobDownloadLinks(destination, {
      createObjectURL: () => { const u = 'blob:test/' + (created.length + 1); created.push(u); return u; },
      revokeObjectURL: (u) => { revoked.push(u); },
    });
    expect(links.map((l) => l.fileName)).toEqual(['blob_wide.csv', 'blob_wide.metadata.json']);
    expect(links.map((l) => l.role)).toEqual(['csv', 'metadata']);
    expect(created).toEqual(['blob:test/1', 'blob:test/2']);
    expect(revoked).toEqual([]); // not revoked early
    links[0]!.revoke(); links[0]!.revoke();
    expect(revoked).toEqual(['blob:test/1']);
    csv.revokeDownloadLinks(links);
    expect(revoked).toEqual(['blob:test/1', 'blob:test/2']);
    // Anchor click helper (fake DOM).
    const clicks: Array<{ href: string; download: string }> = [];
    const fakeDoc = {
      createElement: () => ({ style: {}, href: '', download: '', rel: '', click() { clicks.push({ href: this.href, download: this.download }); } }),
      body: { appendChild() {}, removeChild() {} },
    };
    expect(csv.triggerDownloadLink(links[0]!, fakeDoc as unknown as Document)).toBe(true);
    expect(clicks).toEqual([{ href: 'blob:test/1', download: 'blob_wide.csv' }]);
    expect(csv.triggerDownloadLink(links[0]!, null)).toBe(false);
    destination.dispose();
    expect(destination.getBlobs()).toEqual([]);
  });

  it('Blob fallback can omit metadata and emits multiple parts + manifest for multi-volume exports', async () => {
    const { source } = wide();
    const noMeta = await runBlob(source, { metadata: false }, 'blob_nometa');
    expect(noMeta.result.ok).toBe(true);
    expect(noMeta.result.outputs.map((o) => o.fileName)).toEqual(['blob_nometa.csv']);
    expect(noMeta.result.metadata).toBeNull();
    expect(noMeta.result.metadata_text).toBeNull();
    expect(noMeta.result.actual).toMatchObject({ metadata_bytes: 0, total_bytes: 6824, files: 1 });
    expect(noMeta.destination.getBlobs().map((b) => b.fileName)).toEqual(['blob_nometa.csv']);
    const multi = await runBlob(source, { ...multiSel, metadata: false }, 'blob_multi');
    expect(multi.result.ok).toBe(true);
    expect(multi.result.mode).toBe('directory');
    expect(multi.result.outputs.map((o) => o.fileName)).toEqual(['part_0001.csv', 'part_0002.csv', 'part_0003.csv', 'part_0004.csv', 'manifest.json']);
    expect(multi.result.metadata).not.toBeNull(); // manifest is mandatory for multi-volume
    expect(multi.result.actual?.files).toBe(5);
  });

  it('File System Access single-file: awaits backpressure writes and only reports saved after close resolves', async () => {
    const { source } = wide();
    const writable = new MockWritable({ writeDelayMs: 2 });
    const fh = new MockFileHandle('out.csv', writable);
    const dest = csv.createFileSystemFileDestination(fh);
    expect(dest.mode).toBe('single-file');
    expect(dest.fileName).toBe('out.csv');
    const progress: csv.CsvExportProgress[] = [];
    const result = await csv.runCsvExport({
      source, selection: {}, name: 'out', destination: dest,
      wallNow: () => Date.UTC(2026, 11, 30), onProgress: (p) => progress.push(p), yieldEvery: 0, progressEvery: 1,
    });
    expect(result.ok, JSON.stringify(result)).toBe(true);
    expect(result.saved).toBe(true);
    expect(result.status).toBe('saved');
    expect(result.kind).toBe('file-system');
    expect(result.code).toBe('exported');
    expect(result.outputs).toEqual([{ fileName: 'out.csv', role: 'csv', bytes: 6824 }]);
    expect(Buffer.compare(Buffer.from(writable.bytes()), Buffer.from(goldenWide()))).toBe(0);
    expect(writable.closed).toBe(true);
    expect(writable.aborted).toBe(false);
    expect(writable.maxConcurrent).toBe(1); // writes were awaited one at a time (backpressure)
    expect(writable.writes).toBe(11); // 1 header + 10 frame rows
    expect(Buffer.compare(Buffer.from(writable.bytes()), Buffer.from(goldenWide()))).toBe(0);
    // Browser limitation: single-file picker cannot create a sibling metadata JSON; metadata still returned.
    expect(result.details?.metadata_written_as_file).toBe(false);
    expect(result.details?.metadata_available_in_result).toBe(true);
    expect(result.metadata_text).toContain('"schema": "arrayreader.csv_export/1"');
    expect(result.metadata?.output).toMatchObject({ mode: 'single_file', name: 'out', csv_files: ['out.csv'], metadata_file: '' });
    expect(result.metadata?.actual).toMatchObject({ metadata_bytes: 0, total_bytes: 6824, files: 1 });
    expect(progress.length).toBeGreaterThan(2);
    expect(progress[0]!.phase).toBe('planning');
    expect(progress[progress.length - 1]).toMatchObject({ phase: 'done', framesDone: 10, framesTotal: 10, dataRowsDone: 10, bytesWritten: 6824, volumesDone: 1 });
    expect(progress.some((p) => p.phase === 'exporting')).toBe(true);
  });

  it('File System Access single-file: does not resolve before close and fails honestly when close fails', async () => {
    const { source } = wide();
    const slow = new MockWritable({ deferClose: true });
    const dest = csv.createFileSystemFileDestination(new MockFileHandle('slow.csv', slow));
    const run = csv.runCsvExport({ source, selection: {}, name: 'slow', destination: dest, yieldEvery: 0, computeEstimate: false });
    let settled = false;
    void run.then(() => { settled = true; });
    await new Promise((r) => setTimeout(r, 30));
    expect(settled).toBe(false);
    expect(slow.writes).toBe(11);
    expect(slow.closed).toBe(false);
    slow.closeGate!.resolve();
    const okResult = await run;
    expect(okResult.ok).toBe(true);
    expect(okResult.saved).toBe(true);

    const bad = new MockWritable({ failOnClose: Object.assign(new Error('quota exceeded while closing'), { name: 'QuotaExceededError' }) });
    const badDest = csv.createFileSystemFileDestination(new MockFileHandle('bad.csv', bad));
    const failed = await csv.runCsvExport({ source, selection: {}, name: 'bad', destination: badDest, yieldEvery: 0, computeEstimate: false });
    expect(failed.ok).toBe(false);
    expect(failed.saved).toBe(false);
    expect(failed.status).toBe('failed');
    expect(failed.code).toBe('quota_exceeded');
    expect(failed.outputs).toEqual([]);
    expect(failed.cleanup).toBeTruthy();
    expect(bad.aborted).toBe(true);

    const noPerm = new MockWritable();
    const denyHandle = { name: 'deny.csv', async createWritable(): Promise<MockWritable> { throw Object.assign(new Error('permission denied'), { name: 'NotAllowedError' }); } };
    const denied = await csv.runCsvExport({ source, selection: {}, name: 'deny', destination: csv.createFileSystemFileDestination(denyHandle), yieldEvery: 0, computeEstimate: false });
    expect(denied.ok).toBe(false);
    expect(denied.saved).toBe(false);
    expect(denied.code).toBe('permission_denied');
    expect(noPerm.writes).toBe(0);
  });

  it('File System Access single-file refuses multiple volumes before overwriting the target again', async () => {
    const { source } = wide();
    const writable = new MockWritable();
    const fh = new MockFileHandle('single.csv', writable);
    const dest = csv.createFileSystemFileDestination(fh);
    const result = await csv.runCsvExport({ source, selection: multiSel, name: 'single', destination: dest, yieldEvery: 0, computeEstimate: false });
    expect(result.ok).toBe(false);
    expect(result.saved).toBe(false);
    expect(result.code).toBe('multiple_volumes_required');
    expect(fh.createCalls).toBe(1);
    expect(writable.aborted).toBe(true);
    expect(writable.writes).toBeLessThan(11); // stopped at the boundary, never wrote part 2
    expect(result.chunks).toEqual([]);
    expect(result.cleanup?.cleaned).toBe(true);
  });

  it('cancellation aborts uncommitted writes, reports completed volumes and cleans only task files', async () => {
    const { source } = wide();
    const token = new csv.ExportCancelToken();
    const dir = new MockDirHandle('parent');
    const dest = csv.createFileSystemDirectoryDestination(dir, { directoryName: 'cancel_export' });
    const stages: csv.CsvExportProgress[] = [];
    // custom_frames=3 -> volume 1 is closed after the 4th unit starts volume 2; cancel after unit 4.
    const result = await csv.runCsvExport({
      source, selection: multiSel, name: 'cancel_export', destination: dest, cancelToken: token,
      yieldEvery: 0, computeEstimate: false, progressEvery: 1, onProgress: (p) => stages.push(p),
      afterUnit: async ({ unitsDone }) => { if (unitsDone === 4) token.cancel('test'); },
    });
    expect(result.ok).toBe(false);
    expect(result.cancelled).toBe(true);
    expect(result.status).toBe('cancelled');
    expect(result.saved).toBe(false);
    expect(result.code).toBe('cancelled');
    expect(result.frames).toBe(4);
    expect(result.chunks.length).toBe(1); // volume 1 closed before cancellation; volume 2 was uncommitted
    expect(result.chunks[0]).toMatchObject({ file: 'part_0001.csv', frames: 3, data_rows: 3, index: 1 });
    expect(result.cleanup?.cleaned).toBe(true);
    expect(result.cleanup?.removed).toContain('cancel_export/part_0001.csv');
    expect(result.cleanup?.removed).toContain('cancel_export/part_0002.csv');
    expect(result.cleanup?.removed).toContain('cancel_export/');
    expect(dir.dirs.size).toBe(0); // no partial directory left behind
    expect(dir.log).toEqual(['mkdir:cancel_export', 'rmdir:cancel_export']);
    expect(stages[stages.length - 1]!.phase).toBe('cancelled');
    // pre-aborted signal
    const pre = csv.runCsvExport({ source, selection: multiSel, name: 'pre_cancel', destination: csv.createBlobDestination(), signal: AbortSignal.abort(), yieldEvery: 0 });
    const preResult = await pre;
    expect(preResult.cancelled).toBe(true);
    expect(preResult.frames).toBe(0);
    expect(preResult.chunks).toEqual([]);
  });

  it('File System Access directory: creates an independent folder, writes parts + manifest.json last, no overwrites', async () => {
    const { source } = wide();
    const parent = new MockDirHandle('parent');
    const dest = csv.createFileSystemDirectoryDestination(parent, { directoryName: 'export_1' });
    const result = await csv.runCsvExport({ source, selection: multiSel, name: 'export_1', destination: dest, yieldEvery: 0 });
    expect(result.ok, JSON.stringify(result)).toBe(true);
    expect(result.saved).toBe(true);
    expect(result.status).toBe('saved');
    expect(result.mode).toBe('directory');
    expect(result.outputs.map((o) => o.fileName)).toEqual([
      'export_1/part_0001.csv', 'export_1/part_0002.csv', 'export_1/part_0003.csv', 'export_1/part_0004.csv', 'export_1/manifest.json',
    ]);
    const dir = parent.dirs.get('export_1');
    expect(dir).toBeTruthy();
    expect(Array.from(dir!.files.keys()).sort()).toEqual(['manifest.json', 'part_0001.csv', 'part_0002.csv', 'part_0003.csv', 'part_0004.csv']);
    for (let i = 1; i <= 4; i++) {
      const file = 'part_000' + i + '.csv';
      const golden = new Uint8Array(fs.readFileSync(path.join(FIX, 'desktop_9x9_multivolume', file)));
      expect(Buffer.compare(Buffer.from(dir!.files.get(file)!.writable.bytes()), Buffer.from(golden))).toBe(0);
    }
    const manifestText = new TextDecoder().decode(dir!.files.get('manifest.json')!.writable.bytes());
    const manifest = JSON.parse(manifestText);
    expect(manifest.schema).toBe('arrayreader.csv_export/1');
    expect(manifest.kind).toBe('manifest');
    expect(manifest.output.csv_files).toEqual(['part_0001.csv', 'part_0002.csv', 'part_0003.csv', 'part_0004.csv']);
    const goldenManifest = JSON.parse(fs.readFileSync(path.join(FIX, 'desktop_9x9_multivolume', 'manifest.json'), 'utf8'));
    expect(manifest.chunks).toEqual(goldenManifest.chunks);
    expect(manifest.actual.metadata_bytes).toBe(dir!.files.get('manifest.json')!.writable.bytes().length);
    // manifest created last; independent folder created first
    expect(parent.log).toContain('mkdir:export_1');
    const creates = dir!.log.filter((x) => x.startsWith('create:'));
    expect(creates).toEqual(['create:part_0001.csv', 'create:part_0002.csv', 'create:part_0003.csv', 'create:part_0004.csv', 'create:manifest.json']);
    // Refuses an existing output folder without writing anything or deleting it.
    const parent2 = new MockDirHandle('parent2');
    parent2.dirs.set('export_1', new MockDirHandle('export_1'));
    const blocked = await csv.runCsvExport({ source, selection: multiSel, name: 'export_1', destination: csv.createFileSystemDirectoryDestination(parent2, { directoryName: 'export_1' }), yieldEvery: 0, computeEstimate: false });
    expect(blocked.ok).toBe(false);
    expect(blocked.code).toBe('target_exists');
    expect(blocked.saved).toBe(false);
    expect(parent2.dirs.has('export_1')).toBe(true);
    expect(parent2.dirs.get('export_1')!.files.size).toBe(0);
    // Direct folder mode refuses an existing target file and leaves it untouched.
    const parent3 = new MockDirHandle('parent3');
    const existing = new MockFileHandle('part_0001.csv', new MockWritable());
    existing.writable.chunks.push(new TextEncoder().encode('USER DATA'));
    existing.writable.closed = true;
    parent3.files.set('part_0001.csv', existing);
    const conflict = await csv.runCsvExport({ source, selection: multiSel, name: 'direct', destination: csv.createFileSystemDirectoryDestination(parent3), yieldEvery: 0, computeEstimate: false });
    expect(conflict.ok).toBe(false);
    expect(conflict.code).toBe('target_exists');
    expect(parent3.files.get('part_0001.csv')).toBe(existing);
    expect(new TextDecoder().decode(existing.writable.bytes())).toBe('USER DATA');
  });

  it('reports failures honestly when manifest writing fails, with cleanup of task-created files', async () => {
    const { source } = wide();
    const quota = Object.assign(new Error('disk full while writing manifest'), { name: 'QuotaExceededError' });
    const parent = new MockDirHandle('parent', (name) => new MockWritable({ failOnWrite: name === 'manifest.json' ? quota : null }));
    const dest = csv.createFileSystemDirectoryDestination(parent, { directoryName: 'fail_export' });
    const result = await csv.runCsvExport({ source, selection: multiSel, name: 'fail_export', destination: dest, yieldEvery: 0, computeEstimate: false });
    expect(result.ok).toBe(false);
    expect(result.saved).toBe(false);
    expect(result.code).toBe('quota_exceeded');
    expect(result.frames).toBe(10);
    expect(result.chunks.length).toBe(4); // all CSV parts had closed...
    expect(result.outputs).toEqual([]); // ...but the export is NOT claimed successful without manifest
    expect(result.cleanup?.cleaned).toBe(true);
    expect(result.cleanup?.removed).toEqual(expect.arrayContaining(['fail_export/part_0001.csv', 'fail_export/manifest.json', 'fail_export/']));
    expect(parent.dirs.size).toBe(0); // task-created folder removed; no half-success left behind
  });

  it('picker helpers: unavailable, cancelled (null, no silent fallback), and successful handle creation', async () => {
    const g = globalThis as unknown as Record<string, unknown>;
    const hadSave = 'showSaveFilePicker' in g;
    const hadDir = 'showDirectoryPicker' in g;
    const oldSave = g.showSaveFilePicker;
    const oldDir = g.showDirectoryPicker;
    try {
      delete g.showSaveFilePicker; delete g.showDirectoryPicker;
      expect(csv.fileSystemAccessSupported()).toBe(false);
      await expect(csv.pickCsvFileDestination({ suggestedName: 'x' })).rejects.toThrowError(/picker_unavailable/);
      await expect(csv.pickCsvDirectoryDestination()).rejects.toThrowError(/picker_unavailable/);

      let saveOptions: Record<string, unknown> | null = null;
      g.showSaveFilePicker = async (opts: Record<string, unknown>) => { saveOptions = opts; return new MockFileHandle('picked.csv', new MockWritable()); };
      g.showDirectoryPicker = async () => new MockDirHandle('picked-folder');
      expect(csv.fileSystemAccessSupported()).toBe(true);
      const fileDest = await csv.pickCsvFileDestination({ suggestedName: 'ArrayReader_test' });
      expect(fileDest?.kind).toBe('file-system');
      expect(fileDest?.mode).toBe('single-file');
      expect(fileDest?.fileName).toBe('picked.csv');
      expect(saveOptions?.suggestedName).toBe('ArrayReader_test.csv');
      expect(Array.isArray(saveOptions?.types)).toBe(true);

      const dirDest = await csv.pickCsvDirectoryDestination({ directoryName: 'run_1' });
      expect(dirDest?.mode).toBe('directory');
      expect(dirDest?.label).toBe('selected folder / run_1');
      // Cancelled picker -> null, never an automatic fallback.
      g.showSaveFilePicker = async () => { throw Object.assign(new Error('user cancelled'), { name: 'AbortError' }); };
      g.showDirectoryPicker = async () => { throw Object.assign(new Error('user cancelled'), { name: 'AbortError' }); };
      expect(await csv.pickCsvFileDestination({ suggestedName: 'x' })).toBeNull();
      expect(await csv.pickCsvDirectoryDestination()).toBeNull();
      // Permission error is NOT treated as cancellation.
      g.showSaveFilePicker = async () => { throw Object.assign(new Error('denied'), { name: 'NotAllowedError' }); };
      await expect(csv.pickCsvFileDestination()).rejects.toMatchObject({ name: 'NotAllowedError' });
    } finally {
      if (hadSave) g.showSaveFilePicker = oldSave; else delete g.showSaveFilePicker;
      if (hadDir) g.showDirectoryPicker = oldDir; else delete g.showDirectoryPicker;
    }
  });

  it('reports a corrupt source frame as frame_invalid and never claims success', async () => {
    const dir = path.join(FIX, 'recordings', 'main');
    const files: Record<string, Uint8Array> = {};
    for (const f of ['manifest.json', 'frames.bin', 'index.jsonl', 'temps.jsonl']) files[f] = new Uint8Array(fs.readFileSync(path.join(dir, f)));
    const tampered = files['frames.bin']!.slice();
    tampered[20] = (tampered[20]! ^ 0xff) & 0xff; // corrupt payload byte -> CRC mismatch on frame 0
    files['frames.bin'] = tampered;
    const archive = rec.readRecordingArchive(files, { name: 'tampered' }); // lazy: no verifyFrames
    const source = rec.createRecordingCsvSource(archive, { name: 'tampered' });
    const dest = csv.createBlobDestination();
    const result = await csv.runCsvExport({ source, selection: {}, name: 'tampered_out', destination: dest, yieldEvery: 0, computeEstimate: false });
    expect(result.ok).toBe(false);
    expect(result.saved).toBe(false);
    expect(result.code).toBe('frame_invalid');
    expect(result.frames).toBe(0);
    expect(dest.getBlobs()).toEqual([]);
    expect(result.cleanup?.cleaned).toBe(true);
  });

  it('single-file FSA uses the browser-selected filename (user rename) as the output name', async () => {
    const { source } = wide();
    const writable = new MockWritable();
    const dest = csv.createFileSystemFileDestination(new MockFileHandle('renamed by user.csv', writable));
    const result = await csv.runCsvExport({ source, selection: {}, name: 'suggested_name', destination: dest, yieldEvery: 0, computeEstimate: false });
    expect(result.ok, JSON.stringify(result)).toBe(true);
    expect(result.name).toBe('renamed by user');
    expect(result.outputs).toEqual([{ fileName: 'renamed by user.csv', role: 'csv', bytes: 6824 }]);
    expect(result.metadata?.output).toMatchObject({ name: 'renamed by user', csv_files: ['renamed by user.csv'] });
    expect(result.chunks[0]!.file).toBe('renamed by user.csv');
    expect(writable.closed).toBe(true);
  });

  it('invalid export names fail before opening any destination', async () => {
    const { source } = wide();
    const writable = new MockWritable();
    const dest = csv.createFileSystemFileDestination(new MockFileHandle('x.csv', writable));
    const r = await csv.runCsvExport({ source, selection: {}, name: 'CON', destination: dest, yieldEvery: 0, computeEstimate: false });
    expect(r.ok).toBe(false);
    expect(r.code).toBe('invalid_name');
    expect(writable.writes).toBe(0);
    expect(writable.closed).toBe(false);
    const r2 = await csv.runCsvExport({ source, selection: {}, name: 'a/b', destination: csv.createBlobDestination(), yieldEvery: 0 });
    expect(r2.ok).toBe(false);
    expect(r2.code).toBe('invalid_name');
    expect(r2.saved).toBe(false);
  });

  it('formula neutralisation applies to metadata free text only; CSV headers/data stay stable ASCII', async () => {
    const codes = new Uint16Array([0, 1, 2, 3]);
    const src = csv.createCurrentFrameSource({
      codes, rows: 2, cols: 2, seq: 1, recvMonoNs: 0n, recvUnixNs: 1_700_000_000_000_000_000n,
      board: { key: 'sim:2x2', source: 'sim', alias: '+cmd|/c calc', board_id: 'L1V1' },
      name: '=SUM(A1:A9)', recordId: 'id', capturedUtc: '2026-12-29T07:00:00Z',
    });
    const { result, bytes } = await runBlob(src, { content: 'frame', layout: 'wide' }, 'formula_test');
    expect(result.ok).toBe(true);
    const parsed = parseCsv(bytes.get('formula_test.csv')!);
    expect(parsed.header).toEqual(['frame_index', 'seq', 'device_us_raw', 'host_rel_s', 'host_utc', 'R01C01_ohm', 'R01C02_ohm', 'R02C01_ohm', 'R02C02_ohm']);
    expect(parsed.rows[0]!.slice(5)).toEqual(['0', '0.125', '0.25', '0.375']);
    const meta = result.metadata as any;
    expect(meta.record.name).toBe("'=SUM(A1:A9)");
    expect(meta.record.board.alias).toBe("'+cmd|/c calc");
    expect(JSON.stringify(meta)).not.toContain("'=SUM(A1:A9) =SUM");
    // Data CSV never contains free text or a formula prefix.
    const csvText = new TextDecoder().decode(bytes.get('formula_test.csv')!);
    expect(csvText).not.toContain('SUM');
    expect(csvText).not.toContain("'");
  });

  it('metadata sanitisation drops local paths and notes from snapshots', () => {
    const cleaned = csv.sanitizeContextObject({
      sensor: { id: 'S09' }, path: { cable_ohm: 0.8 }, source_path: 'C:\\Users\\alice\\secret.csv',
      note: 'private note', comment: 'x', nested: { file: 'D:\\data\\x.bin', ok: 'fine', raw: '/home/bob/y' },
    }) as Record<string, unknown>;
    expect(cleaned.sensor).toEqual({ id: 'S09' });
    expect(cleaned.path).toEqual({ cable_ohm: 0.8 });
    expect(cleaned.source_path).toBeUndefined();
    expect(cleaned.note).toBeUndefined();
    expect(cleaned.comment).toBeUndefined();
    expect(JSON.stringify(cleaned)).not.toContain('alice');
    expect(JSON.stringify(cleaned)).not.toContain('D:\\data');
    expect(JSON.stringify(cleaned)).not.toContain('/home/bob');
  });
});
