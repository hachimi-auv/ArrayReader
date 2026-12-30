// Round-2 binding provenance / validation unit tests: no size-based inference, full-array fingerprints,
// library drift codes and trusted identity rules. Self-contained (in-repo fixtures only).
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { BUILTIN_SENSORS } from '../../src/core/sensor/builtin';
import { parseDeviceDocument } from '../../src/core/sensor';
import {
  bindingFingerprint, buildBindingFromSensor, comboFingerprint, contentFingerprint, deepClone, isTrustedUidHex,
  mappingArraysEqual, physicalIdentityKey, revisionFingerprint, trustedIdentityKey, validateBindingAgainstLibrary,
  validateBindingForBoard, type Binding
} from '../../src/app/bindings';

const FIXTURES = path.resolve(process.cwd(), 'tests/fixtures/sensor');
function readJson(...parts: string[]): any {
  return JSON.parse(readFileSync(path.join(FIXTURES, ...parts), 'utf8'));
}
function builtin(shortCode: string) {
  const rec = BUILTIN_SENSORS.find((s) => s.device.short_code === shortCode);
  if (!rec) throw new Error('missing builtin ' + shortCode);
  return rec;
}
function builtinRecord(shortCode: string): { id: string; device: any } {
  const b = builtin(shortCode);
  return { id: b.id, device: b.device };
}

describe('strict declared wiring (no size inference)', () => {
  it('Ablank (9x9, zero combos) never gains subset9x9 or identity wiring on a 12x12 board', () => {
    const parsed = parseDeviceDocument(readJson('round2', 'Ablank.json'));
    const res = buildBindingFromSensor({ id: parsed.device.device_id, device: parsed.device }, 12, 12);
    expect(res.ok).toBe(false);
    expect(res.needsSetup).toBe(true);
    expect(res.binding).toBeUndefined();
    expect(res.setupReason).toBe('none');
  });
  it('12x12 S01 (no combos) is not auto-bound by size', () => {
    const res = buildBindingFromSensor(builtinRecord('S01'), 12, 12);
    expect(res.ok).toBe(false);
    expect(res.needsSetup).toBe(true);
    expect(res.setupReason).toBe('none');
  });
  it('S04 binds only from its declared combo with the complete default arrays', () => {
    const res = buildBindingFromSensor(builtinRecord('S04'), 12, 12);
    expect(res.ok).toBe(true);
    const b = res.binding!;
    expect(b.rowToSensor).toEqual([2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3]);
    expect(b.colToSensor).toEqual([5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4]);
    expect(b.comboId).not.toBe('');
    expect(b.mappingFingerprint).toMatch(/^[0-9a-f]{16}$/);
    expect(b.comboFingerprint).toMatch(/^[0-9a-f]{16}$/);
    expect(b.revisionFingerprint).toMatch(/^[0-9a-f]{16}$/);
  });
  it('A09 declared custom combo binds with its own arrays and revision', () => {
    const parsed = parseDeviceDocument(readJson('round2', 'A09.json'));
    const res = buildBindingFromSensor({ id: parsed.device.device_id, device: parsed.device }, 12, 12);
    expect(res.ok).toBe(true);
    const b = res.binding!;
    expect(b.rowToSensor).toEqual([3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2]);
    expect(b.colToSensor).toEqual([5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4]);
    expect(b.revisionId).toBe('rev-3e23ba45d1ce4ed28afc7caf4c4fd6ad');
    expect(b.comboId).toContain('combo-');
  });
  it('a declared combo is rejected when geometry does not match the live board/sample', () => {
    const res = buildBindingFromSensor(builtinRecord('S04'), 32, 32);
    expect(res.ok).toBe(false);
    expect(res.needsSetup).toBe(true);
    expect(res.setupReason).toBe('geometry');
  });
  it('explicit preset mapping is accepted only with matching geometry and complete arrays', () => {
    const identityRows = Array.from({ length: 12 }, (_, i) => i + 1);
    const identityCols = Array.from({ length: 12 }, (_, i) => i + 1);
    const ok = buildBindingFromSensor(builtinRecord('S01'), 12, 12, {
      mapping: { boardRows: 12, boardCols: 12, sensorRows: 12, sensorCols: 12, row_to_sensor: identityRows, col_to_sensor: identityCols } as any,
      wiringSource: 'preset', mappingId: 'identity12'
    });
    expect(ok.ok).toBe(true);
    expect(ok.binding!.wiringSource).toBe('preset');
    expect(ok.binding!.sensorRows).toBe(12);
    const incomplete = buildBindingFromSensor(builtinRecord('S01'), 12, 12, {
      mapping: { boardRows: 12, boardCols: 12, sensorRows: 12, sensorCols: 12, row_to_sensor: identityRows.slice(0, 11), col_to_sensor: identityCols } as any
    });
    expect(incomplete.ok).toBe(false);
    expect(incomplete.needsSetup).toBe(true);
    expect(incomplete.setupReason).toBe('incomplete');
  });
});

describe('fingerprints are content/version based', () => {
  it('row order changes binding, combo and mapping fingerprints (same sample/geometry)', () => {
    const def = buildBindingFromSensor(builtinRecord('S04'), 12, 12).binding!;
    const reversedRows = [...def.rowToSensor].reverse();
    const reversedDevice = deepClone(def.sensorDevice);
    reversedDevice.combos[0]!.wiring.snapshot!['row_to_sensor'] = reversedRows;
    const rev = buildBindingFromSensor({ id: def.sensorId, device: reversedDevice }, 12, 12, { comboId: def.comboId }).binding!;
    expect(rev.rowToSensor).toEqual(reversedRows);
    expect(mappingArraysEqual(rev, def)).toBe(false);
    expect(rev.mappingFingerprint).not.toBe(def.mappingFingerprint);
    expect(bindingFingerprint(rev)).not.toBe(bindingFingerprint(def));
    expect(comboFingerprint(reversedDevice.combos[0]!)).not.toBe(def.comboFingerprint);
    // Unchanged content gives the same fingerprint deterministically.
    expect(bindingFingerprint(deepClone(def))).toBe(bindingFingerprint(def));
  });
  it('revision content fingerprint detects curve edits and is stable for unchanged content', () => {
    const b = buildBindingFromSensor(builtinRecord('S04'), 12, 12).binding!;
    const rev = b.sensorDevice.revisions.find((r) => r.revision_id === b.revisionId)!;
    expect(revisionFingerprint(rev)).toBe(b.revisionFingerprint);
    const changed = deepClone(rev);
    changed.points[0]![0] += 1;
    expect(revisionFingerprint(changed)).not.toBe(b.revisionFingerprint);
    expect(contentFingerprint({ b: 1, a: 2 })).toBe(contentFingerprint({ a: 2, b: 1 }));
  });
});

describe('library drift validation codes (used by fixed restore / reconnect Keep)', () => {
  function base(): { binding: Binding; record: { id: string; device: any } } {
    const rec = builtinRecord('S04');
    const binding = buildBindingFromSensor(rec, 12, 12).binding!;
    return { binding, record: { id: rec.id, device: deepClone(rec.device) } };
  }
  it('accepts the unchanged library and detects each drift class explicitly', () => {
    const { binding, record } = base();
    expect(validateBindingAgainstLibrary(binding, record, 12, 12)).toEqual({ ok: true });
    // sample deleted
    expect(validateBindingAgainstLibrary(binding, null, 12, 12)).toMatchObject({ ok: false, code: 'sample_missing' });
    // sample geometry changed
    const geom = deepClone(record); geom.device.array_rows = 8; geom.device.array_cols = 8;
    expect(validateBindingAgainstLibrary(binding, geom, 12, 12)).toMatchObject({ ok: false, code: 'sample_geometry' });
    // revision missing / changed
    const missingRev = deepClone(record); missingRev.device.revisions = missingRev.device.revisions.filter((r: any) => r.revision_id !== binding.revisionId);
    expect(validateBindingAgainstLibrary(binding, missingRev, 12, 12)).toMatchObject({ ok: false, code: 'revision_missing' });
    const changedRev = deepClone(record);
    const targetRev = changedRev.device.revisions.find((r: any) => r.revision_id === binding.revisionId);
    targetRev.points[0][0] += 5;
    expect(validateBindingAgainstLibrary(binding, changedRev, 12, 12)).toMatchObject({ ok: false, code: 'revision_changed' });
    // combo missing / changed
    const missingCombo = deepClone(record); missingCombo.device.combos = [];
    expect(validateBindingAgainstLibrary(binding, missingCombo, 12, 12)).toMatchObject({ ok: false, code: 'combo_missing' });
    const changedCombo = deepClone(record); changedCombo.device.combos[0].name = 'renamed';
    expect(validateBindingAgainstLibrary(binding, changedCombo, 12, 12)).toMatchObject({ ok: false, code: 'combo_changed' });
    // frozen binding tampered: incomplete array or mismatched complete array -> mapping_invalid
    const badRows = deepClone(binding); badRows.rowToSensor = [9, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];
    expect(validateBindingAgainstLibrary(badRows, record, 12, 12)).toMatchObject({ ok: false, code: 'mapping_invalid' });
    const swapped = deepClone(binding); swapped.rowToSensor = [9, 2, 4, 7, 1, null, 5, 6, null, 8, null, 3];
    // A complete but altered array keeps the stored fingerprint, so the frozen-binding integrity check rejects it first.
    expect(validateBindingAgainstLibrary(swapped, record, 12, 12)).toMatchObject({ ok: false, code: 'mapping_invalid' });
    expect(validateBindingForBoard(badRows, 12, 12).ok).toBe(false);
    expect(validateBindingForBoard(binding, 12, 12).ok).toBe(true);
  });
});

describe('trusted identity rules', () => {
  it('requires a complete 12-byte UID, rejecting placeholders and short suffixes', () => {
    expect(isTrustedUidHex('C0FB1D072A25054F743E6E57')).toBe(true);
    expect(isTrustedUidHex('c0fb1d072a25054f743e6e57')).toBe(true);
    expect(isTrustedUidHex('000000000000000000000000')).toBe(false);
    expect(isTrustedUidHex('FFFFFFFFFFFFFFFFFFFFFFFF')).toBe(false);
    expect(isTrustedUidHex('6E57')).toBe(false);
    expect(isTrustedUidHex('C0FB1D072A25054F743E6E5')).toBe(false);
    expect(isTrustedUidHex(null)).toBe(false);
  });
  it('identity keys use source/model/full UID and physical keys cross ports', () => {
    const uid = 'C0FB1D072A25054F743E6E57';
    expect(trustedIdentityKey('sim', 1, uid)).toBe('sim:1:' + uid);
    expect(trustedIdentityKey('serial', 1, uid)).toBe('serial:1:' + uid);
    expect(physicalIdentityKey(1, uid)).toBe('1:' + uid);
    expect(physicalIdentityKey(0xff01, 'BB82F8A965926CF426893730')).toBe('65281:BB82F8A965926CF426893730');
    expect(trustedIdentityKey('sim', 1, '000000000000000000000000')).toBe('');
    expect(physicalIdentityKey(1, '6E57')).toBe('');
  });
});
