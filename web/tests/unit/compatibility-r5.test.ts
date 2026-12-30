// Round 5 unit tests: conflicting legacy/current board allow-lists and stale curve_compat snapshots.
// Covers per-source strictest evaluation, sources listed on issues, key/condition order independence,
// allowed multi-value lists/aliases/empty fields, SwipeAndWrong priority, binding gates and zh/en messages.
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { parseDeviceDocument } from '../../src/core/sensor';
import {
  comboApplicationSignature, declaredBoardModelSources, declaredBoardModels, evaluateComboApplicability,
  type BoardCompatContext, type ComboApplicability
} from '../../src/core/sensor/compatibility';
import {
  assessCombosForBoard, bindingCompatibility, bindingFingerprint, buildBindingFromSensor, comboFingerprint,
  deepClone, validateBindingAgainstLibrary,
} from '../../src/app/bindings';
import { zh } from '../../src/i18n/zh';
import { en } from '../../src/i18n/en';

const FIXTURES = path.resolve(process.cwd(), 'tests/fixtures/sensor/round5');
function fixture(name: string): any { return JSON.parse(readFileSync(path.join(FIXTURES, name + '.json'), 'utf8')); }
function parsed(name: string) { return parseDeviceDocument(fixture(name)); }
function recordOf(name: string) { const p = parsed(name); return { id: p.device.device_id, device: p.device }; }
function l1(overrides: Partial<BoardCompatContext> = {}): BoardCompatContext {
  return {
    model: 1, modelLabel: 'L1 V1-mini', rows: 12, cols: 12, hardwareVersion: 'V1-mini', firmwareVersion: '1.2.0',
    mapId: 1, direction: 'FWD', mappingId: '', mappingVersion: null, ...overrides
  };
}
const C_TEST = 'combo-22b0b3e5a633435b91715cd0c9b485c1';
const C_SECOND = 'combo-15c174d016ca4996b378aa4ae72de44d';
function appFor(name: string, ctx = l1(), idx = 0): ComboApplicability {
  const p = parsed(name);
  return evaluateComboApplicability(p.device, p.device.combos[idx]!, ctx);
}
function codes(app: ComboApplicability, severity?: 'block' | 'review'): string[] {
  return app.issues.filter((i) => !severity || i.severity === severity).map((i) => i.code);
}
function blockOf(app: ComboApplicability, code: string) { return app.issues.find((i) => i.code === code && i.severity === 'block'); }
function reviewOf(app: ComboApplicability, code: string) { return app.issues.find((i) => i.code === code && i.severity === 'review'); }
function reverseKeys(value: any): any {
  if (Array.isArray(value)) return value.map(reverseKeys);
  if (value && typeof value === 'object') {
    const out: Record<string, any> = {};
    for (const key of Object.keys(value).reverse()) out[key] = reverseKeys(value[key]);
    return out;
  }
  return value;
}
function reorderDoc(name: string, mutate: (doc: any) => void): any {
  const p = parsed(name);
  mutate(p.device);
  return p.device;
}

describe('Round 5: legacy boards vs current board_models are separate restriction sources', () => {
  it('AliasConflict blocks (legacy allow-list cannot widen board_models) while WrongModel/LegacyAlias/AliasAgree behave', () => {
    const conflict = appFor('AliasConflict');
    expect(conflict.level).toBe('blocked');
    expect(conflict.blocked).toBe(true);
    expect(codes(conflict, 'block')).toEqual(['board_model_mismatch', 'board_model_conflict']);
    expect(blockOf(conflict, 'board_model_mismatch')!.params).toEqual({ models: 'other_12x12', current: '1（L1 V1-mini）' });
    expect(blockOf(conflict, 'board_model_mismatch')!.sources).toEqual(['board_models']);
    expect(blockOf(conflict, 'board_model_conflict')!.params).toEqual({ models: 'other_12x12', legacy: 'l1_v1_mini', current: '1（L1 V1-mini）', excluded: 'board_models' });
    expect(blockOf(conflict, 'board_model_conflict')!.sources).toEqual(['board_models', 'boards']);
    expect(conflict.boardModelSources.map((s) => [s.source, s.match])).toEqual([['combo.board_models', 'excluded'], ['combo.boards', 'allowed']]);
    expect(conflict.declaredBoardModels).toEqual(['other_12x12', 'l1_v1_mini']);
    // Regressions: single-source WrongModel still only reports board_model_mismatch; legacy-only and agreeing archives work.
    const wrong = appFor('WrongModel');
    expect(wrong.level).toBe('blocked');
    expect(codes(wrong)).toEqual(['board_model_mismatch']);
    expect(wrong.issues[0]!.sources).toEqual(['board_models']);
    expect(appFor('LegacyAlias').level).toBe('allowed');
    expect(appFor('AliasAgree').level).toBe('allowed');
    expect(appFor('Allowed').level).toBe('allowed');
  });
  it('reverse conflict, legacy-only exclusion and both-excluding fields', () => {
    const reverse = appFor('AliasConflictReverse');
    expect(reverse.level).toBe('blocked');
    expect(codes(reverse, 'block')).toEqual(['board_model_mismatch', 'board_model_conflict']);
    expect(blockOf(reverse, 'board_model_mismatch')!.sources).toEqual(['boards']);
    expect(blockOf(reverse, 'board_model_conflict')!.params).toEqual({ models: '1', legacy: 'other_12x12', current: '1（L1 V1-mini）', excluded: 'boards' });
    expect(reverse.boardModelSources.map((s) => [s.source, s.match])).toEqual([['combo.board_models', 'allowed'], ['combo.boards', 'excluded']]);
    const legacy = appFor('LegacyExcludesCurrent');
    expect(legacy.level).toBe('blocked');
    expect(codes(legacy, 'block')).toEqual(['board_model_mismatch']);
    expect(legacy.issues[0]!.sources).toEqual(['boards']);
    const both = appFor('AliasBothExclude');
    expect(both.level).toBe('blocked');
    expect(codes(both, 'block')).toEqual(['board_model_mismatch']);
    expect(both.issues[0]!.params).toEqual({ models: 'other_12x12', current: '1（L1 V1-mini）' });
    expect(both.issues[0]!.sources).toEqual(['board_models', 'boards']);
    expect(both.issues.some((i) => i.code === 'board_model_conflict')).toBe(false);
  });
  it('multi-value lists and verified aliases still match within one list; empty lists are unrestricted', () => {
    expect(declaredBoardModelSources(parsed('AliasAgree').device.combos[0]!.compatibility)).toEqual({ boardModels: ['1'], boards: ['l1_v1_mini'] });
    expect(declaredBoardModelSources(parsed('EmptyCompatAllowed').device.combos[0]!.compatibility)).toEqual({ boardModels: [], boards: [] });
    expect(appFor('MultiAllowedAliases').level).toBe('allowed');
    expect(appFor('EmptyCompatAllowed').level).toBe('allowed');
    // 0x1 normalizes to 1, L1/l1_v1_mini are verified aliases; an extra non-current token in the same list is fine.
    expect(appFor('MultiAllowedAliases').issues).toEqual([]);
    // Unknown platform identity can never verify an allow-list even if the raw number matches (review).
    const unknown = l1({ model: 77, modelLabel: 'Model 77' });
    const doc = parsed('Allowed').device;
    doc.combos[0]!.compatibility = { board_models: ['77'], boards: ['77'] };
    const app = evaluateComboApplicability(doc, doc.combos[0]!, unknown);
    expect(app.level).toBe('review');
    expect(app.blocked).toBe(false);
    expect(codes(app)).toContain('board_model_unknown');
  });
  it('key order and combo/revision order do not change the verdict or issue signature', () => {
    for (const name of ['AliasConflict', 'StaleCurve', 'MultiAllowedAliases']) {
      const base = appFor(name);
      const doc = reorderDoc(name, (d) => {
        d.combos[0] = reverseKeys(d.combos[0]);
        d.revisions = d.revisions.map((r: any) => reverseKeys(r));
      });
      const permuted = evaluateComboApplicability(doc, doc.combos[0]!, l1());
      expect(permuted.level, name).toBe(base.level);
      expect(codes(permuted).sort(), name).toEqual(codes(base).sort());
      expect(permuted.boardModelSources.map((s) => [s.source, s.match]), name).toEqual(base.boardModelSources.map((s) => [s.source, s.match]));
      expect(comboApplicationSignature(permuted), name).toBe(comboApplicationSignature(base));
    }
    expect(appFor('AliasConflictReordered').level).toBe('blocked');
    expect(codes(appFor('AliasConflictReordered'), 'block')).toEqual(['board_model_mismatch', 'board_model_conflict']);
    expect(appFor('StaleCurveReordered').level).toBe('blocked');
    expect(codes(appFor('StaleCurveReordered'), 'block')).toContain('curve_board_conflict');
    // MixedAliasConflict puts the blocked candidate first in the array; selection must still pick the usable one.
    const scan = assessCombosForBoard(recordOf('MixedAliasConflict').device, l1());
    expect(scan.all.map((c) => c.comboId)).toEqual([C_SECOND, C_TEST]);
    expect(scan.all.map((c) => c.applicability.level)).toEqual(['blocked', 'allowed']);
    expect(scan.usable.map((c) => c.comboId)).toEqual([C_TEST]);
    expect(scan.blocked.map((c) => c.comboId)).toEqual([C_SECOND]);
    const reversed = reorderDoc('MixedAliasConflict', (d) => { d.combos.reverse(); });
    expect(assessCombosForBoard(reversed, l1()).usable.map((c) => c.comboId)).toEqual([C_TEST]);
  });
});

describe('Round 5: current revision compat vs curve_compat snapshot', () => {
  it('StaleCurve blocks: current revision exclusion is not overridden by an allowing curve_compat snapshot', () => {
    const stale = appFor('StaleCurve');
    expect(stale.level).toBe('blocked');
    expect(codes(stale, 'block')).toEqual(['curve_board_mismatch', 'curve_board_conflict']);
    expect(blockOf(stale, 'curve_board_mismatch')!.params).toEqual({ models: 'other_12x12', current: '1（L1 V1-mini）' });
    expect(blockOf(stale, 'curve_board_mismatch')!.sources).toEqual(['revision']);
    expect(blockOf(stale, 'curve_board_conflict')!.params).toEqual({ models: 'other_12x12', snapshot: '1', current: '1（L1 V1-mini）', excluded: 'revision' });
    expect(blockOf(stale, 'curve_board_conflict')!.sources).toEqual(['revision', 'curve_compat']);
    expect(stale.boardModelSources.map((s) => [s.source, s.match])).toEqual([
      ['combo.board_models', 'allowed'], ['revision.board_models', 'excluded'], ['curve_compat.board_models', 'allowed']
    ]);
    // RevisionBlock (no snapshot) keeps its round-4 contract exactly: same code, same params, source=current revision.
    const rev = appFor('RevisionBlock');
    expect(rev.level).toBe('blocked');
    expect(codes(rev, 'block')).toEqual(['curve_board_mismatch']);
    expect(rev.issues[0]!.params).toEqual({ models: 'other_12x12', current: '1（L1 V1-mini）' });
    expect(rev.issues[0]!.sources).toEqual(['revision']);
    // A combo snapshot that restricts boards on its own is also honoured (strictest wins).
    const comboOnly = appFor('CurveSnapshotOnlyBlock');
    expect(comboOnly.level).toBe('blocked');
    expect(codes(comboOnly, 'block')).toEqual(['curve_board_mismatch']);
    expect(comboOnly.issues[0]!.sources).toEqual(['curve_compat']);
  });
  it('reverse-direction old snapshot and both-excluding sources block; agreeing/empty snapshots stay allowed', () => {
    const reverse = appFor('CurveSnapshotReverseBlock');
    expect(reverse.level).toBe('blocked');
    expect(codes(reverse, 'block')).toEqual(['curve_board_mismatch', 'curve_board_conflict']);
    expect(blockOf(reverse, 'curve_board_mismatch')!.sources).toEqual(['curve_compat']);
    expect(blockOf(reverse, 'curve_board_conflict')!.params).toEqual({ models: '1', snapshot: 'other_12x12', current: '1（L1 V1-mini）', excluded: 'curve_compat' });
    const both = appFor('CurveBothExcludeBlock');
    expect(both.level).toBe('blocked');
    expect(codes(both, 'block')).toEqual(['curve_board_mismatch']);
    expect(both.issues[0]!.params).toEqual({ models: 'other_12x12', current: '1（L1 V1-mini）' });
    expect(both.issues[0]!.sources).toEqual(['revision', 'curve_compat']);
    expect(both.issues.some((i) => i.code === 'curve_board_conflict')).toBe(false);
    expect(appFor('CurveSnapshotAgreeAllowed').level).toBe('allowed');
    expect(appFor('CurveSnapshotEmptyAllowed').level).toBe('allowed');
    expect(appFor('CurveSnapshotEmptyAllowed').issues).toEqual([]);
  });
  it('same-named snapshot fields cannot erase review conditions from the current revision; snapshot conditions are evaluated too', () => {
    const keep = appFor('CurveReviewNotErased');
    expect(keep.level).toBe('review');
    expect(keep.blocked).toBe(false);
    expect(codes(keep)).toEqual(expect.arrayContaining(['curve_direction_mismatch', 'curve_wiring_changed']));
    for (const issue of keep.issues) {
      expect(['curve_direction_mismatch', 'curve_wiring_changed']).toContain(issue.code);
      expect(issue.sources).toEqual(['revision']);
    }
    expect(reviewOf(keep, 'curve_direction_mismatch')!.params).toEqual({ want: 'REV', actual: 'FWD' });
    expect(reviewOf(keep, 'curve_wiring_changed')!.params).toEqual({ want: 'other_preset', actual: 'demo_s09' });
    // The snapshot itself can also declare a review condition (direction REV while the revision allows L1).
    const snapReview = appFor('CurveSnapshotReview');
    expect(snapReview.level).toBe('review');
    expect(reviewOf(snapReview, 'curve_direction_mismatch')!.sources).toEqual(['curve_compat']);
    // When both declaration sources carry the same mismatch, the issue lists both sources.
    const bothDoc = parsed('CurveSnapshotReview').device;
    bothDoc.revisions[0]!.compat = { board_models: ['1'], direction: 'REV' };
    const bothApp = evaluateComboApplicability(bothDoc, bothDoc.combos[0]!, l1());
    expect(bothApp.level).toBe('review');
    const dir = bothApp.issues.filter((i) => i.code === 'curve_direction_mismatch');
    expect(dir).toHaveLength(1);
    expect(dir[0]!.sources).toEqual(['revision', 'curve_compat']);
  });
});

describe('Round 5: entry gates, SwipeAndWrong priority and binding enforcement', () => {
  it('SwipeAndWrong is blocked by board model first (not a confirm dialog); swipe regression fixtures unchanged', () => {
    const sw = appFor('SwipeAndWrong');
    expect(sw.level).toBe('blocked');
    expect(sw.blocked).toBe(true);
    expect(sw.unconfirmedSwipe).toBe(true);
    expect(codes(sw, 'block')).toEqual(['board_model_mismatch']);
    expect(codes(sw)).toContain('wiring_unconfirmed');
    expect(appFor('Unconfirmed').level).toBe('review');
    expect(appFor('Unconfirmed').unconfirmedSwipe).toBe(true);
    expect(appFor('SwipeConfirmed').level).toBe('allowed');
    expect(appFor('SwipeConfirmed').unconfirmedSwipe).toBe(false);
  });
  it('blocked AliasConflict/StaleCurve cannot bind via auto, explicit combo_id or forced flags; mixed/all-blocked scans behave', () => {
    for (const name of ['AliasConflict', 'StaleCurve', 'WrongModel', 'RevisionBlock', 'SwipeAndWrong']) {
      const rec = recordOf(name);
      const auto = buildBindingFromSensor(rec, 12, 12, { board: l1() });
      expect(auto.ok, name).toBe(false);
      expect(auto.blocked, name).toBe(true);
      expect(auto.binding, name).toBeUndefined();
      const explicit = buildBindingFromSensor(rec, 12, 12, { comboId: C_TEST, board: l1(), allowReview: true, wiringConfirmed: true });
      expect(explicit.ok, name + ' explicit').toBe(false);
      expect(explicit.blocked, name + ' explicit').toBe(true);
      expect(explicit.binding, name + ' explicit').toBeUndefined();
    }
    const mixed = recordOf('MixedAliasConflict');
    const auto = buildBindingFromSensor(mixed, 12, 12, { board: l1() });
    expect(auto.ok).toBe(true);
    expect(auto.binding!.comboId).toBe(C_TEST);
    const blockedExplicit = buildBindingFromSensor(mixed, 12, 12, { comboId: C_SECOND, board: l1() });
    expect(blockedExplicit.ok).toBe(false);
    expect(blockedExplicit.blocked).toBe(true);
    const all = buildBindingFromSensor(recordOf('AllBlockedConflict'), 12, 12, { board: l1() });
    expect(all.ok).toBe(false);
    expect(all.blocked).toBe(true);
    expect(all.choices).toHaveLength(2);
    expect(assessCombosForBoard(recordOf('MixedAliasConflict').device, l1()).usable.map((c) => c.comboId)).toEqual([C_TEST]);
  });
  it('a frozen binding whose stored combo became AliasConflict/StaleCurve is rejected by compatibility and library validation', () => {
    for (const name of ['AliasConflict', 'StaleCurve']) {
      const rec = recordOf(name);
      const base = deepClone(rec.device.combos[0]!);
      base.combo_id = C_TEST;
      const frozen = {
        id: rec.id, device: rec.device, sensorId: rec.id, comboId: C_TEST, revisionId: String(base.revision_id),
        boardRows: 12, boardCols: 12, sensorRows: 9, sensorCols: 9, rowToSensor: [3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2], colToSensor: [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4],
        mappingComplete: true, rowToSensorFrozen: [3, null, 8, null, 6, 5, null, 1, 7, 4, 9, 2], colToSensorFrozen: [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4],
        mappingFingerprint: '', comboFingerprint: '', mappingId: 'demo_s09', mappingVersion: 1, revisionFingerprint: '',
        sampleDeviceId: rec.id, source: 'declared_combo', compatLevel: 'allowed',
        sensorDevice: deepClone(rec.device),
      } as any;
      frozen.comboFingerprint = comboFingerprint(frozen.sensorDevice.combos[0]!);
      frozen.mappingFingerprint = bindingFingerprint(frozen);
      const app = bindingCompatibility(frozen, l1());
      expect(app, name).toBeTruthy();
      expect(app!.blocked, name).toBe(true);
      expect(app!.level, name).toBe('blocked');
      const val = validateBindingAgainstLibrary(frozen, { id: rec.id, device: rec.device }, 12, 12, { board: l1() });
      expect(val.ok, name).toBe(false);
      expect(val.code, name).toBe('compat_blocked');
    }
  });
  it('library-only revision compat drift is caught even though revision/combo fingerprints exclude compat', () => {
    const rec = recordOf('Allowed');
    const built = buildBindingFromSensor(rec, 12, 12, { comboId: C_TEST, board: l1() });
    expect(built.ok).toBe(true);
    const frozen = built.binding!;
    // Library-only revision.compat change (RevisionBlock-style); the frozen binding snapshot still allows L1 and
    // revisionFingerprint/comboFingerprint are unchanged (both exclude revision.compat), so only the current-library
    // evaluation can catch it for fixed restore / reconnect Keep / start guards.
    const drifted = deepClone(rec);
    drifted.device.revisions[0]!.compat = { board_models: ['other_12x12'] };
    const blocked = validateBindingAgainstLibrary(frozen, drifted, 12, 12, { board: l1() });
    expect(blocked.ok).toBe(false);
    expect(blocked.code).toBe('compat_blocked');
    // Without a board context the legacy fingerprint-only call keeps its old result.
    expect(validateBindingAgainstLibrary(frozen, drifted, 12, 12).ok).toBe(true);
    // A library-side review condition the frozen binding never acknowledged requires review.
    const reviewed = deepClone(rec);
    reviewed.device.revisions[0]!.compat = { direction: 'REV' };
    const rev = validateBindingAgainstLibrary(frozen, reviewed, 12, 12, { board: l1() });
    expect(rev.ok).toBe(false);
    expect(rev.code).toBe('compat_review');
    // A library-side curve_compat snapshot exclusion changes the combo fingerprint -> combo_changed review before
    // applicability; still never auto-restored.
    const snapshot = deepClone(rec);
    snapshot.device.combos[0]!.compatibility = { board_models: ['1'], curve_compat: { board_models: ['other_12x12'] } };
    const snap = validateBindingAgainstLibrary(frozen, snapshot, 12, 12, { board: l1() });
    expect(snap.ok).toBe(false);
    expect(['combo_changed', 'compat_blocked']).toContain(snap.code);
  });
  it('zh/en conflict messages name both sources and give reselect/board-only guidance', () => {
    const zhKeys = ['compat.issue.board_model_conflict', 'compat.issue.board_model_conflict_legacy', 'compat.issue.curve_board_conflict', 'compat.issue.curve_board_conflict_snapshot', 'compat.issue.curve_snapshot_board_mismatch', 'compat.issue.sourceSuffix', 'compat.issue.source.board_models', 'compat.issue.source.boards', 'compat.issue.source.revision', 'compat.issue.source.curve_compat'] as const;
    for (const key of zhKeys) {
      expect((zh as Record<string, string>)[key], 'zh ' + key).toBeTruthy();
      expect((en as Record<string, string>)[key], 'en ' + key).toBeTruthy();
    }
    const zhText = Object.values(zh).join('\n');
    const enText = Object.values(en).join('\n');
    for (const token of ['board_models', 'boards', 'curve_compat', '冲突', '仅板端电阻', '改选']) expect(zhText).toContain(token);
    for (const token of ['board_models', 'boards', 'curve_compat', 'conflict', 'board-only resistance', 'Choose a']) expect(enText).toContain(token);
    expect(zh['compat.issue.board_model_conflict']).toContain('{models}');
    expect(zh['compat.issue.board_model_conflict']).toContain('{legacy}');
    expect(zh['compat.issue.curve_board_conflict']).toContain('{snapshot}');
    expect(en['compat.issue.curve_board_conflict_snapshot']).toContain('{snapshot}');
    expect(en['compat.issue.sourceSuffix']).toContain('{sources}');
    // Both locale dictionaries expose the same key set.
    expect(Object.keys(zh).sort()).toEqual(Object.keys(en).sort());
  });
});

