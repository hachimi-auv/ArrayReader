// Round 3 unit tests: multi-combo selection (no file-order inference), stable combo_id binding,
// single sensor storage codec, unknown extension preservation and legacy migration.
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { BUILTIN_SENSORS } from '../../src/core/sensor/builtin';
import { parseDeviceDocument } from '../../src/core/sensor';
import {
  buildBindingFromSensor, comboFingerprint, compatibleComboChoices, deepClone, validateBindingAgainstLibrary
} from '../../src/app/bindings';
import { decodeSensorRecordFromStorage, encodeSensorRecord, SENSOR_STORAGE_VERSION } from '../../src/core/storage/sensorCodec';

const FIXTURES = path.resolve(process.cwd(), 'tests/fixtures/sensor');
function readJson(...parts: string[]): any { return JSON.parse(readFileSync(path.join(FIXTURES, ...parts), 'utf8')); }
function builtinRecord(shortCode: string): { id: string; device: any } {
  const b = BUILTIN_SENSORS.find((s) => s.device.short_code === shortCode);
  if (!b) throw new Error('missing builtin ' + shortCode);
  return { id: b.id, device: b.device };
}

const C_TEST = 'combo-22b0b3e5a633435b91715cd0c9b485c1'; // 测试组合: S1,1 -> R8/C9
const C_SECOND = 'combo-15c174d016ca4996b378aa4ae72de44d'; // 第二种接线: S1,1 -> R5/C9

describe('Round 3: multiple compatible wiring combos are never resolved by file order', () => {
  function scanFixture(name: 'Two' | 'Swapped') {
    const parsed = parseDeviceDocument(readJson('round3', name + '.json'));
    return { parsed, device: parsed.device };
  }
  it('Two.json / Swapped.json expose two compatible combos; no auto-selection without comboId', () => {
    const two = scanFixture('Two');
    const swapped = scanFixture('Swapped');
    const a = compatibleComboChoices(two.device, 12, 12);
    const b = compatibleComboChoices(swapped.device, 12, 12);
    expect(a.choices.map((c) => c.comboId)).toEqual([C_TEST, C_SECOND]);
    expect(b.choices.map((c) => c.comboId)).toEqual([C_SECOND, C_TEST]);
    for (const scan of [a, b]) {
      const first = scan.choices.find((c) => c.comboName === '测试组合')!;
      const second = scan.choices.find((c) => c.comboName === '第二种接线')!;
      expect(first.mapping.sensor_row_to_board[0]).toBe(8);
      expect(first.mapping.sensor_col_to_board[0]).toBe(9);
      expect(second.mapping.sensor_row_to_board[0]).toBe(5);
      expect(second.mapping.sensor_col_to_board[0]).toBe(9);
      expect(first.unusedBoardRows).toEqual([2, 4, 7]);
      expect(second.unusedBoardRows).toEqual([6, 9, 11]);
    }
    const res = buildBindingFromSensor({ id: two.device.device_id, device: two.device }, 12, 12);
    expect(res.ok).toBe(false);
    expect(res.needsComboChoice).toBe(true);
    expect(res.needsSetup).toBeUndefined();
    expect(res.binding).toBeUndefined();
    expect(res.choices?.map((c) => c.comboId)).toHaveLength(2);
  });
  it('explicit combo selection is stable by combo_id and content across file order', () => {
    const two = scanFixture('Two');
    const swapped = scanFixture('Swapped');
    const b1a = buildBindingFromSensor({ id: two.device.device_id, device: two.device }, 12, 12, { comboId: C_TEST }).binding!;
    const b1b = buildBindingFromSensor({ id: swapped.device.device_id, device: swapped.device }, 12, 12, { comboId: C_TEST }).binding!;
    const b2a = buildBindingFromSensor({ id: two.device.device_id, device: two.device }, 12, 12, { comboId: C_SECOND }).binding!;
    const b2b = buildBindingFromSensor({ id: swapped.device.device_id, device: swapped.device }, 12, 12, { comboId: C_SECOND }).binding!;
    expect([b1a.comboId, b1b.comboId, b2a.comboId, b2b.comboId]).toEqual([C_TEST, C_TEST, C_SECOND, C_SECOND]);
    expect(b1a.rowToSensor).toEqual([3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2]);
    expect(b2a.rowToSensor).toEqual([2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3]);
    expect(b1a.rowToSensor[7]).toBe(1);
    expect(b2a.rowToSensor[4]).toBe(1);
    expect(b1a.mappingFingerprint).toBe(b1b.mappingFingerprint);
    expect(b2a.mappingFingerprint).toBe(b2b.mappingFingerprint);
    expect(b1a.comboFingerprint).toBe(b1b.comboFingerprint);
    expect(b1a.mappingFingerprint).not.toBe(b2a.mappingFingerprint);
    expect(validateBindingAgainstLibrary(b1b, { id: swapped.device.device_id, device: swapped.device }, 12, 12)).toEqual({ ok: true });
    const mutated = deepClone(swapped.device);
    mutated.combos.find((c: any) => c.combo_id === C_TEST)!.name = 'renamed combo';
    expect(validateBindingAgainstLibrary(b1b, { id: swapped.device.device_id, device: mutated }, 12, 12)).toMatchObject({ ok: false, code: 'combo_changed' });
    const removed = deepClone(swapped.device);
    removed.combos = removed.combos.filter((c: any) => c.combo_id !== C_TEST);
    expect(validateBindingAgainstLibrary(b1b, { id: swapped.device.device_id, device: removed }, 12, 12)).toMatchObject({ ok: false, code: 'combo_missing' });
  });
  it('built-in two-combo sample C becomes an explicit choice too; single-combo S04 stays simple', () => {
    const s03 = builtinRecord('S03');
    const scan = compatibleComboChoices(s03.device, 12, 12);
    expect(scan.choices.map((c) => c.comboId)).toEqual(['combo-c-9x9', 'combo-c-res-only']);
    const ambiguous = buildBindingFromSensor(s03, 12, 12);
    expect(ambiguous.needsComboChoice).toBe(true);
    const chosen = buildBindingFromSensor(s03, 12, 12, { comboId: 'combo-c-res-only' });
    expect(chosen.ok).toBe(true);
    expect(chosen.binding!.comboId).toBe('combo-c-res-only');
    expect(chosen.binding!.revisionId).toBe('rev-c2'); // no explicit combo revision -> default curve revision
    const s04 = buildBindingFromSensor(builtinRecord('S04'), 12, 12);
    expect(s04.ok).toBe(true);
    expect(s04.binding!.comboId).toBe('combo-9x9-1');
  });
  it('drops candidates whose revision is missing or whose mapping is incomplete, and reports geometry mismatches', () => {
    const { device } = scanFixture('Two');
    const missingRev = deepClone(device);
    missingRev.revisions = missingRev.revisions.filter((r: any) => r.revision_id !== missingRev.combos[0].revision_id);
    const scanMissingRev = compatibleComboChoices(missingRev, 12, 12);
    expect(scanMissingRev.choices).toHaveLength(0);
    expect(scanMissingRev.reason).toBe('incomplete');
    const partial = deepClone(device);
    const c2 = partial.combos.find((c: any) => c.combo_id === C_SECOND)!;
    c2.wiring.snapshot!.row_to_sensor = c2.wiring.snapshot!.row_to_sensor.slice(0, 11);
    expect(compatibleComboChoices(partial, 12, 12).choices.map((c) => c.comboId)).toEqual([C_TEST]);
    const wrongBoard = compatibleComboChoices(device, 32, 32);
    expect(wrongBoard.choices).toHaveLength(0);
    expect(wrongBoard.reason).toBe('geometry');
    expect(compatibleComboChoices(device, 12, 12, 'combo-does-not-exist')).toMatchObject({ choices: [], reason: 'combo_missing' });
  });
});

describe('Round 3: single storage codec, unknown extras and legacy migration', () => {
  it('encodes internal device -> external document; unknown fields survive without extra.extra nesting', () => {
    const parsed = parseDeviceDocument(readJson('round3', 'A09_extras.json'));
    const rec = { id: parsed.device.device_id, builtin: false, device: parsed.device, createdAt: '2026-12-30T00:00:00Z', updatedAt: '2026-12-30T00:00:00Z' };
    const stored = encodeSensorRecord(rec as any);
    expect(stored.storage_version).toBe(SENSOR_STORAGE_VERSION);
    const ext = stored.device as any;
    expect(ext.x_device_ext).toEqual({ from: 'desktop', keep: true, nested: { a: 1, b: ['x'] } });
    expect(ext.extra).toEqual({ note: 'unknown field literally named extra must survive' });
    expect(ext.revisions[0].x_revision_ext).toEqual({ method_note: 'keep-me', nums: [1, 2, 3] });
    expect(ext.combos[0].x_combo_ext).toEqual({ wire: 'keep' });
    expect(ext.combos[0].extra).toEqual({ combo_unknown_extra: 'keep' });
    expect(ext.combos[0].wiring.x_wiring_ext).toEqual({ pin: 'keep' });
    expect(ext.combos[0].wiring.snapshot.x_snapshot_ext).toEqual({ snapshot_unknown: [1, 2] });
    expect(ext.combos[0].path.x_path_ext).toEqual({ path: 'keep' });
    expect(ext.combos[0].path.components.cable_ohm.x_component_ext).toEqual({ value: 0.8 });
    expect(ext.combos[0].path.components.adapter_ohm.x_component_ext).toEqual({ value: 0.2 });
    expect(ext.combos[0].compensation.x_comp_ext).toEqual({ model: 'custom' });
    expect(JSON.stringify(ext)).not.toContain('"extra":{"extra"');
    expect(ext.combos[0].wiring.extra).toBeUndefined();
    expect(ext.combos[0].wiring.snapshot.extra).toBeUndefined();
  });
  it('decode(encode(device)) is stable, preserves fingerprints and survives repeated round-trips', () => {
    const parsed = parseDeviceDocument(readJson('round3', 'A09_extras.json'));
    const rec = { id: parsed.device.device_id, builtin: false, device: parsed.device, createdAt: '2026-12-30T00:00:00Z', updatedAt: '2026-12-30T00:00:00Z' };
    const bindOrig = buildBindingFromSensor({ id: rec.id, device: parsed.device }, 12, 12, { comboId: C_TEST }).binding!;
    let stored: any = encodeSensorRecord(rec as any);
    for (let i = 0; i < 3; i++) {
      const decoded = decodeSensorRecordFromStorage(stored);
      expect(decoded.migrated).toBe(false);
      expect(decoded.record.storage_version).toBe(SENSOR_STORAGE_VERSION);
      const dev = decoded.record.device as any;
      expect(dev.extra).toEqual({ x_device_ext: rec.device.extra['x_device_ext'], extra: rec.device.extra['extra'] });
      expect(comboFingerprint(dev.combos[0])).toBe(comboFingerprint(parsed.device.combos[0]));
      expect(validateBindingAgainstLibrary(bindOrig, decoded.record as any, 12, 12)).toEqual({ ok: true });
      stored = encodeSensorRecord(decoded.record);
    }
    const ext = stored.device as any;
    expect(ext.combos[0].wiring.snapshot.x_snapshot_ext).toEqual({ snapshot_unknown: [1, 2] });
    expect(ext.combos[0].extra).toEqual({ combo_unknown_extra: 'keep' });
  });
  it('migrates legacy unversioned records (including bug-era nested extra wrappers) without losing unknown fields', () => {
    for (const fixture of ['A09.json', 'A09_extras.json']) {
      const parsed = parseDeviceDocument(fixture === 'A09.json' ? readJson('round2', fixture) : readJson('round3', fixture));
      const legacyDevice = deepClone(parsed.device);
      if (fixture === 'A09_extras.json') {
        (legacyDevice as any).extra = { extra: deepClone((legacyDevice as any).extra) };
        (legacyDevice.combos[0] as any).extra = { extra: deepClone((legacyDevice.combos[0] as any).extra) };
        (legacyDevice.combos[0]!.wiring as any).extra = { extra: deepClone((legacyDevice.combos[0]!.wiring as any).extra) };
        (legacyDevice.combos[0]!.path as any).extra = { extra: deepClone((legacyDevice.combos[0]!.path as any).extra) };
      }
      const rawRecord = { id: parsed.device.device_id, builtin: false, device: legacyDevice, createdAt: '2026-12-30T00:00:00Z', updatedAt: '2026-12-30T00:00:00Z' };
      const decoded = decodeSensorRecordFromStorage(rawRecord as any);
      expect(decoded.migrated).toBe(true);
      expect(decoded.record.storage_version).toBe(SENSOR_STORAGE_VERSION);
      const dev = decoded.record.device as any;
      expect(dev.extra).toEqual(parsed.device.extra);
      expect(dev.combos[0].extra).toEqual(parsed.device.combos[0]!.extra);
      expect(dev.combos[0].wiring.extra).toEqual(parsed.device.combos[0]!.wiring.extra);
      expect(comboFingerprint(dev.combos[0])).toBe(comboFingerprint(parsed.device.combos[0]));
      const reEncoded = encodeSensorRecord(decoded.record);
      const reDecoded = decodeSensorRecordFromStorage(reEncoded);
      expect(reDecoded.migrated).toBe(false);
      expect(comboFingerprint((reDecoded.record.device as any).combos[0])).toBe(comboFingerprint(parsed.device.combos[0]));
      expect(JSON.stringify(reEncoded.device)).not.toContain('"extra":{"extra"');
    }
  });
});
