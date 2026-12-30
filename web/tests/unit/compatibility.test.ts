// Round 4 unit tests: unified board × combo applicability (allowed / review / blocked),
// platform identity tokens, snapshot provenance, swipe confirmation gate and binding enforcement.
import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { BUILTIN_SENSORS } from '../../src/core/sensor/builtin';
import { parseDeviceDocument } from '../../src/core/sensor';
import {
  PLATFORM_PROFILES, boardIdentityTokens, comboApplicationSignature, currentBoardModelText,
  declaredBoardModels, evaluateBindingCombo, evaluateComboApplicability, normalizeModelToken,
  platformProfileForModel, type BoardCompatContext, type ComboApplicability
} from '../../src/core/sensor/compatibility';
import {
  assessCombosForBoard, bindingCompatibility, bindingReviewAcknowledged, buildBindingFromSensor,
  bindingFingerprint, comboFingerprint, confirmSwipeComboWiring, deepClone, validateBindingAgainstLibrary,
} from '../../src/app/bindings';
import { decodeSensorRecordFromStorage, encodeSensorRecord } from '../../src/core/storage/sensorCodec';

const FIXTURES = path.resolve(process.cwd(), 'tests/fixtures/sensor/round4');
function fixture(name: string): any { return JSON.parse(readFileSync(path.join(FIXTURES, name + '.json'), 'utf8')); }
function parsed(name: string) { return parseDeviceDocument(fixture(name)); }
function recordOf(name: string) { const p = parsed(name); return { id: p.device.device_id, device: p.device }; }
function l1(overrides: Partial<BoardCompatContext> = {}): BoardCompatContext {
  return {
    model: 1, modelLabel: 'L1 V1-mini', rows: 12, cols: 12, hardwareVersion: 'V1-mini', firmwareVersion: '1.2.0',
    mapId: 1, direction: 'FWD', mappingId: '', mappingVersion: null, ...overrides
  };
}
function sim32(overrides: Partial<BoardCompatContext> = {}): BoardCompatContext {
  return { ...l1(), model: 0xff01, modelLabel: 'SIM 32×32', rows: 32, cols: 32, hardwareVersion: null, firmwareVersion: null, ...overrides };
}
const C_TEST = 'combo-22b0b3e5a633435b91715cd0c9b485c1';
const C_SECOND = 'combo-15c174d016ca4996b378aa4ae72de44d';
function comboOf(name: string, idx = 0) { return parsed(name).device.combos[idx]!; }
function appFor(name: string, ctx = l1(), idx = 0): ComboApplicability {
  const p = parsed(name);
  return evaluateComboApplicability(p.device, p.device.combos[idx]!, ctx);
}
function codes(app: ComboApplicability, severity?: 'block' | 'review'): string[] {
  return app.issues.filter((i) => !severity || i.severity === severity).map((i) => i.code);
}

describe('Round 4: built-in samples remain usable on their native platform', () => {
  it('32x32 S06 (legacy boards:[sim32_virtual], snapshot config map 1, virtual revision) is allowed on SIM32', () => {
    const s06 = BUILTIN_SENSORS.find((s) => s.id === '66666666-6666-4666-8666-666666666666')!;
    expect(s06).toBeTruthy();
    const ctx: BoardCompatContext = {
      model: 0xff01, modelLabel: 'SIM 32×32', rows: 32, cols: 32,
      hardwareVersion: null, firmwareVersion: null, mapId: 9, direction: 'FWD', mappingId: '', mappingVersion: null
    };
    const scan = assessCombosForBoard(s06.device, ctx);
    expect(scan.all.length).toBe(1);
    expect(scan.all[0]!.applicability.level).toBe('allowed');
    expect(scan.all[0]!.applicability.issues).toEqual([]);
    // L1 remains incompatible with the 32×32 sample: geometry excludes every candidate (never auto-allowed).
    const l1Scan = assessCombosForBoard(s06.device, l1());
    expect(l1Scan.all).toHaveLength(0);
    expect(l1Scan.usable).toHaveLength(0);
  });
});

describe('Round 4: platform identity and explicit board-model compatibility', () => {
  it('declares L1 / SIM32 platform profiles and exact identity tokens (no substring guessing)', () => {
    expect(PLATFORM_PROFILES.map((p) => p.protocolModel)).toEqual([1, 0xff01]);
    expect(platformProfileForModel(1)?.boardId).toBe('l1_v1_mini');
    expect(platformProfileForModel(0xff01)?.boardId).toBe('sim32_virtual');
    expect(platformProfileForModel(7)).toBeNull();
    const t1 = boardIdentityTokens(l1());
    expect(t1).toContain('1'); expect(t1).toContain('l1_v1_mini'); expect(t1).toContain('l1-12'); expect(t1).toContain('l1');
    expect(t1).not.toContain('10'); expect(t1).not.toContain('12'); expect(t1).not.toContain('other_12x12'); expect(t1).not.toContain('l1_v1_mini_2');
    const t32 = boardIdentityTokens(sim32());
    expect(t32).toContain('65281'); expect(t32).toContain('sim32_virtual'); expect(t32).toContain('sim-32'); expect(t32).toContain('sim');
    expect(t32).not.toContain('1'); expect(normalizeModelToken('0xFF01')).toBe('65281');
    expect(currentBoardModelText(l1())).toBe('1（L1 V1-mini）');
    expect(declaredBoardModels(comboOf('Allowed').compatibility)).toEqual(['1']);
    expect(declaredBoardModels({ boards: ['l1_v1_mini'] })).toEqual(['l1_v1_mini']);
  });
  it('Allowed is allowed on L1; WrongModel is explicitly blocked with declared/current models', () => {
    const allowed = appFor('Allowed');
    expect(allowed.level).toBe('allowed');
    expect(allowed.blocked).toBe(false);
    expect(allowed.declaredBoardModels).toEqual(['1']);
    expect(allowed.currentBoardModel).toBe('1（L1 V1-mini）');
    const wrong = appFor('WrongModel');
    expect(wrong.level).toBe('blocked');
    expect(wrong.blocked).toBe(true);
    expect(codes(wrong, 'block')).toEqual(['board_model_mismatch']);
    expect(wrong.issues[0]!.params).toEqual({ models: 'other_12x12', current: '1（L1 V1-mini）' });
    expect(wrong.declaredBoardModels).toEqual(['other_12x12']);
  });
  it('accepts matching aliases/config tokens but never by coincidence; legacy {} stays usable', () => {
    expect(appFor('ExtraAllowed').level).toBe('allowed');
    expect(appFor('LegacyAlias').level).toBe('allowed');
    expect(appFor('MappedTwo').level).toBe('allowed');
    // Legacy {} on a different platform/size is review (provenance differs); geometry is handled by the scan.
    expect(appFor('MappedTwo', sim32()).level).toBe('review');
    expect(assessCombosForBoard(recordOf('MappedTwo').device, sim32()).all).toHaveLength(0);
    const legacy = appFor('LegacyAlias', sim32());
    expect(legacy.level).toBe('blocked');
    expect(codes(legacy, 'block')).toEqual(['board_model_mismatch']);
    // Same size 12×12 but an unrelated model identifier must not be treated as compatible.
    const other = l1({ model: 9, modelLabel: 'M9' });
    const wrongOnOther = appFor('WrongModel', other);
    expect(wrongOnOther.level).toBe('blocked'); // ['other_12x12'] still does not match raw model 9
    const legacyOther = appFor('MappedTwo', other);
    // legacy snapshot declares board_model=1 while current model 9 is unregistered -> review, never verified.
    expect(legacyOther.level).toBe('review');
    expect(codes(legacyOther)).toContain('board_identity_unknown');
  });
  it('unknown board identity cannot verify an explicit allow-list (review, not allowed); explicit exclusion still blocks', () => {
    const unknown = l1({ model: 77, modelLabel: 'Model 77' });
    const declaredSame = parsed('Allowed').device;
    declaredSame.combos[0].compatibility = { board_models: ['77'] };
    const same = evaluateComboApplicability(declaredSame, declaredSame.combos[0], unknown);
    expect(same.level).toBe('review');
    expect(codes(same)).toContain('board_model_unknown');
    expect(same.blocked).toBe(false);
    const declaredOther = parsed('Allowed').device;
    declaredOther.combos[0].compatibility = { board_models: ['1'] };
    const mismatch = evaluateComboApplicability(declaredOther, declaredOther.combos[0], unknown);
    expect(mismatch.level).toBe('blocked');
    expect(codes(mismatch, 'block')).toEqual(['board_model_mismatch']);
    const noCompat = parsed('MappedTwo').device; // {} but snapshot board_model=1
    const noCompatApp = evaluateComboApplicability(noCompat, noCompat.combos[0], unknown);
    expect(noCompatApp.level).toBe('review');
    expect(codes(noCompatApp)).toContain('board_identity_unknown');
  });
});

describe('Round 4: zero / one / multiple candidates and blocking across entry points', () => {
  it('Mixed = one allowed + one blocked: only 测试组合 is usable; AllBlocked = zero usable', () => {
    const mixed = recordOf('Mixed');
    const scan = assessCombosForBoard(mixed.device, l1());
    expect(scan.all.map((c) => c.comboId)).toEqual([C_TEST, C_SECOND]);
    expect(scan.all.map((c) => c.applicability.level)).toEqual(['allowed', 'blocked']);
    expect(scan.usable.map((c) => c.comboId)).toEqual([C_TEST]);
    expect(scan.blocked.map((c) => c.comboId)).toEqual([C_SECOND]);
    const allBlocked = recordOf('AllBlocked');
    const scan2 = assessCombosForBoard(allBlocked.device, l1());
    expect(scan2.all).toHaveLength(2);
    expect(scan2.usable).toHaveLength(0);
    expect(scan2.blocked.map((c) => c.comboId)).toEqual([C_TEST, C_SECOND]);
  });
  it('single allowed combo binds; blocked combos are rejected even when addressed explicitly by combo_id', () => {
    const allowed = recordOf('Allowed');
    const built = buildBindingFromSensor(allowed, 12, 12, { comboId: C_TEST, board: l1() });
    expect(built.ok).toBe(true);
    expect(built.binding!.compatLevel).toBe('allowed');
    const wrong = recordOf('WrongModel');
    const auto = buildBindingFromSensor(wrong, 12, 12, { board: l1() });
    expect(auto.ok).toBe(false);
    expect(auto.needsComboChoice).toBe(true);
    expect(auto.blocked).toBe(true);
    expect(auto.binding).toBeUndefined();
    const explicit = buildBindingFromSensor(wrong, 12, 12, { comboId: C_TEST, board: l1() });
    expect(explicit.ok).toBe(false);
    expect(explicit.blocked).toBe(true);
    expect(explicit.binding).toBeUndefined();
    // Even with allowReview / wiringConfirmed flags, a blocked combo can never bind.
    const force = buildBindingFromSensor(wrong, 12, 12, { comboId: C_TEST, board: l1(), allowReview: true, wiringConfirmed: true });
    expect(force.ok).toBe(false);
    expect(force.blocked).toBe(true);
  });
  it('Mixed auto-selects the single usable allowed combo; AllBlocked returns a blocked result with no binding', () => {
    const mixed = recordOf('Mixed');
    const auto = buildBindingFromSensor(mixed, 12, 12, { board: l1() });
    expect(auto.ok).toBe(true);
    expect(auto.binding!.comboId).toBe(C_TEST);
    expect(auto.binding!.compatLevel).toBe('allowed');
    const blockedExplicit = buildBindingFromSensor(mixed, 12, 12, { comboId: C_SECOND, board: l1() });
    expect(blockedExplicit.ok).toBe(false);
    expect(blockedExplicit.blocked).toBe(true);
    const allBlocked = recordOf('AllBlocked');
    const none = buildBindingFromSensor(allBlocked, 12, 12, { board: l1() });
    expect(none.ok).toBe(false);
    expect(none.blocked).toBe(true);
    expect(none.choices).toHaveLength(2);
  });
});

describe('Round 4: review-level declarations, revision compat and snapshot provenance', () => {
  it('direction change needs review; matches when the active direction matches', () => {
    const rev = appFor('DirectionReview');
    expect(rev.level).toBe('review');
    expect(codes(rev)).toContain('direction_mismatch');
    expect(rev.issues.find((i) => i.code === 'direction_mismatch')!.params).toEqual({ want: 'REV', actual: 'FWD' });
    expect(appFor('DirectionReview', l1({ direction: 'REV' })).level).toBe('allowed');
  });
  it('mapping id/version change needs review; geometry/size declarations are honoured', () => {
    const map = appFor('MappingReview');
    expect(map.level).toBe('review');
    expect(codes(map)).toEqual(expect.arrayContaining(['mapping_id_mismatch', 'mapping_version_mismatch']));
    const geom = parsed('Allowed').device;
    geom.combos[0].compatibility = { board_models: ['1'], board_rows: 8, board_cols: 8, sensor_rows: 8, sensor_cols: 8 };
    const g = evaluateComboApplicability(geom, geom.combos[0], l1());
    expect(g.level).toBe('blocked');
    expect(codes(g, 'block')).toEqual(['sensor_size_mismatch']);
    expect(codes(g, 'review')).toContain('board_geometry_mismatch');
    const sensorOnly = parsed('Allowed').device;
    sensorOnly.combos[0].compatibility = { board_models: ['1'], sensor_rows: 9, sensor_cols: 9 };
    expect(evaluateComboApplicability(sensorOnly, sensorOnly.combos[0], l1()).level).toBe('allowed');
  });
  it('revision compat: explicit board exclusion blocks; direction/preset changes require review', () => {
    const block = appFor('RevisionBlock');
    expect(block.level).toBe('blocked');
    expect(codes(block, 'block')).toEqual(['curve_board_mismatch']);
    expect(block.issues.find((i) => i.code === 'curve_board_mismatch')!.params).toEqual({ models: 'other_12x12', current: '1（L1 V1-mini）' });
    const rev = appFor('RevisionReview');
    expect(rev.level).toBe('review');
    expect(codes(rev)).toEqual(expect.arrayContaining(['curve_direction_mismatch', 'curve_wiring_changed']));
    expect(appFor('RevisionReview', l1({ direction: 'REV' })).level).toBe('review'); // preset still differs
    // revision compat is also read from compatibility.curve_compat (desktop _compat_for shape).
    const curve = parsed('Allowed').device;
    curve.combos[0].compatibility = { board_models: ['1'], curve_compat: { board_models: ['other_12x12'] } };
    const c = evaluateComboApplicability(curve, curve.combos[0], l1());
    expect(c.level).toBe('blocked');
    expect(codes(c, 'block')).toContain('curve_board_mismatch');
  });
  it('snapshot provenance (board model/id, map id, channel defs, qualified hardware revision) requires review', () => {
    const model = appFor('SnapshotModelReview');
    expect(model.level).toBe('review');
    expect(codes(model)).toEqual(expect.arrayContaining(['snapshot_board_model_mismatch', 'snapshot_board_id_mismatch']));
    const cfg = appFor('ConfigReview');
    expect(cfg.level).toBe('review');
    expect(codes(cfg)).toEqual(expect.arrayContaining(['board_config_mismatch', 'channel_defs_mismatch', 'board_revision_mismatch']));
    // Current board hardware revision changed on reconnect (V2-mini): snapshot qualified V1-mini -> review.
    const hw = appFor('Allowed', l1({ hardwareVersion: 'V2-mini' }));
    expect(hw.level).toBe('review');
    expect(codes(hw)).toContain('board_revision_mismatch');
    // Channel list length differs from the L1 platform definition -> review.
    const ch = parsed('Allowed').device;
    (ch.combos[0].wiring.snapshot as any).channels = (ch.combos[0].wiring.snapshot as any).channels.slice(0, 12);
    const chApp = evaluateComboApplicability(ch, ch.combos[0], l1());
    expect(chApp.level).toBe('review');
    expect(codes(chApp)).toContain('channel_defs_mismatch');
    // SIM32 built-in sample stays compatible with the SIM32 platform profile.
    const s06 = BUILTIN_SENSORS.find((s) => s.device.short_code === 'S06')!;
    expect(evaluateComboApplicability(s06.device, s06.device.combos[0]!, sim32()).level).toBe('allowed');
    // L1 built-in two-combo sample stays usable (legacy `boards` alias).
    const s03 = BUILTIN_SENSORS.find((s) => s.device.short_code === 'S03')!;
    for (const combo of s03.device.combos) expect(evaluateComboApplicability(s03.device, combo, l1()).level).toBe('allowed');
  });
});

describe('Round 4: unconfirmed swipe wiring requires explicit confirmation', () => {
  it('swipe+confirmed=false needs confirmation; same arrays are not auto-confirmed; confirmed copy is allowed', () => {
    const unconf = appFor('Unconfirmed');
    expect(unconf.unconfirmedSwipe).toBe(true);
    expect(unconf.level).toBe('review');
    expect(codes(unconf)).toContain('wiring_unconfirmed');
    const conf = appFor('SwipeConfirmed');
    expect(conf.unconfirmedSwipe).toBe(false);
    expect(conf.level).toBe('allowed');
    const rec = recordOf('Unconfirmed');
    const blocked = buildBindingFromSensor(rec, 12, 12, { board: l1() });
    expect(blocked.ok).toBe(false);
    expect(blocked.needsConfirm).toBe(true);
    expect(blocked.needsComboChoice).toBe(true);
    const explicit = buildBindingFromSensor(rec, 12, 12, { comboId: C_TEST, board: l1() });
    expect(explicit.ok).toBe(false);
    expect(explicit.needsConfirm).toBe(true);
    const forced = buildBindingFromSensor(rec, 12, 12, { comboId: C_TEST, board: l1(), allowReview: true });
    expect(forced.ok).toBe(false); // allowReview alone cannot replace explicit wiring confirmation
    expect(forced.needsConfirm).toBe(true);
  });
  it('confirmSwipeComboWiring persists confirmed=true while keeping swipe provenance; survives storage round-trip', () => {
    const p = parsed('Unconfirmed');
    const dev = confirmSwipeComboWiring(p.device, C_TEST);
    expect((dev.combos[0]!.wiring as any).source).toBe('swipe');
    expect(dev.combos[0]!.wiring.confirmed).toBe(true);
    expect((dev.combos[0]!.wiring as any).verified_utc).toBeTruthy();
    expect(p.device.combos[0]!.wiring.confirmed).toBe(false); // pure function: original unchanged
    const app = evaluateComboApplicability(dev, dev.combos[0]!, l1());
    expect(app.unconfirmedSwipe).toBe(false);
    expect(app.level).toBe('allowed');
    const built = buildBindingFromSensor({ id: dev.device_id, device: dev }, 12, 12, { comboId: C_TEST, board: l1(), wiringConfirmed: true });
    expect(built.ok).toBe(true);
    expect(built.binding!.compatLevel).toBe('allowed');
    // Persisted v2 record + reload keeps the confirmation; no implicit re-confirmation for a fresh unconfirmed copy.
    const rec = { id: dev.device_id, builtin: false, device: dev, createdAt: '2026-12-30T00:00:00Z', updatedAt: '2026-12-30T00:00:00Z' };
    const decoded = decodeSensorRecordFromStorage(encodeSensorRecord(rec as any));
    expect(decoded.record.device.combos[0]!.wiring.confirmed).toBe(true);
    expect(evaluateComboApplicability(decoded.record.device, decoded.record.device.combos[0]!, l1()).level).toBe('allowed');
    // Already-confirmed swipe copy is a no-op for confirmation.
    expect(confirmSwipeComboWiring(dev, C_TEST)).toBe(dev);
  });
  it('Unconfirmed fixture + confirmed copy have identical mapping arrays (no array-shape shortcut)', () => {
    const a = comboOf('Unconfirmed');
    const b = comboOf('SwipeConfirmed');
    expect(a.wiring.snapshot).toEqual(b.wiring.snapshot);
    expect((a.wiring as any).confirmed).toBe(false);
    expect((b.wiring as any).confirmed).toBe(true);
  });
});

describe('Round 4: binding / fixed / reconnect enforcement', () => {
  it('review-level combos require explicit acknowledgement; binding records signature; start/fixed need it', () => {
    const rec = recordOf('DirectionReview');
    const refused = buildBindingFromSensor(rec, 12, 12, { comboId: C_TEST, board: l1() });
    expect(refused.ok).toBe(false);
    expect(refused.needsReview).toBe(true);
    expect(refused.binding).toBeUndefined();
    const accepted = buildBindingFromSensor(rec, 12, 12, { comboId: C_TEST, board: l1(), allowReview: true });
    expect(accepted.ok).toBe(true);
    const binding = accepted.binding!;
    expect(binding.compatLevel).toBe('review');
    expect(binding.compatAcknowledgedUtc).toBeTruthy();
    const app = bindingCompatibility(binding, l1())!;
    expect(app.level).toBe('review');
    expect(binding.compatSignature).toBe(comboApplicationSignature(app));
    expect(bindingReviewAcknowledged(binding, app)).toBe(true);
    expect(validateBindingAgainstLibrary(binding, { id: rec.id, device: rec.device }, 12, 12, { board: l1() }).ok).toBe(true);
    // Removing the acknowledgement (e.g. a tampered/legacy record) makes start validation fail with compat_review.
    const noAck = deepClone(binding);
    delete (noAck as any).compatAcknowledgedUtc; noAck.compatLevel = 'allowed';
    const v = validateBindingAgainstLibrary(noAck, { id: rec.id, device: rec.device }, 12, 12, { board: l1() });
    expect(v.ok).toBe(false);
    expect(v.code).toBe('compat_review');
    // If the declared direction later matches, the same review binding is now fully allowed.
    const v2 = validateBindingAgainstLibrary(noAck, { id: rec.id, device: rec.device }, 12, 12, { board: l1({ direction: 'REV' }) });
    expect(v2.ok).toBe(true);
  });
  it('frozen binding whose combo is blocked is rejected by bindingCompatibility and library validation (fixed/keep/start)', () => {
    const allowed = recordOf('Allowed');
    const built = buildBindingFromSensor(allowed, 12, 12, { comboId: C_TEST, board: l1(), allowReview: true });
    expect(built.ok).toBe(true);
    const binding = built.binding!;
    // Simulate a blocked combo frozen in a binding/recipe: same UUID, compatibility excludes L1.
    const blocked = deepClone(binding);
    const frozen = blocked.sensorDevice as any;
    frozen.combos[0].compatibility = { board_models: ['other_12x12'] };
    blocked.comboFingerprint = comboFingerprint(frozen.combos[0]);
    blocked.mappingFingerprint = bindingFingerprint(blocked);
    const app = bindingCompatibility(blocked, l1())!;
    expect(app.blocked).toBe(true);
    expect(app.level).toBe('blocked');
    const rec = { id: blocked.sensorId, device: deepClone(frozen) };
    const v = validateBindingAgainstLibrary(blocked, rec, 12, 12, { board: l1() });
    expect(v.ok).toBe(false);
    expect(v.code).toBe('compat_blocked');
    // Even an explicit acknowledgement flag cannot unblock it.
    const force = validateBindingAgainstLibrary({ ...blocked, compatLevel: 'review', compatAcknowledgedUtc: new Date().toISOString(), compatSignature: comboApplicationSignature(app) }, rec, 12, 12, { board: l1() });
    expect(force.ok).toBe(false);
    expect(force.code).toBe('compat_blocked');
  });
  it('snapshot-board mismatch on an otherwise allowed combo produces review and blocks fixed-style auto use without ack', () => {
    const rec = recordOf('SnapshotModelReview');
    const refused = buildBindingFromSensor(rec, 12, 12, { comboId: C_TEST, board: l1() });
    expect(refused.ok).toBe(false);
    expect(refused.needsReview).toBe(true);
    const accepted = buildBindingFromSensor(rec, 12, 12, { comboId: C_TEST, board: l1(), allowReview: true });
    expect(accepted.ok).toBe(true);
    expect(accepted.binding!.compatLevel).toBe('review');
  });
  it('comboApplicationSignature is order-independent and changes with issues/unconfirmed state', () => {
    const a = appFor('DirectionReview');
    const b = appFor('DirectionReview');
    expect(comboApplicationSignature(a)).toBe(comboApplicationSignature(b));
    expect(comboApplicationSignature(a)).toContain('direction_mismatch:review');
    const un = appFor('Unconfirmed');
    expect(comboApplicationSignature(un)).toContain('unconfirmed');
    expect(comboApplicationSignature(un)).toContain('wiring_unconfirmed:review');
    expect(comboApplicationSignature(appFor('Allowed'))).toBe('');
  });
});
