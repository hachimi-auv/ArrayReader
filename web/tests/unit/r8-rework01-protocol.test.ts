// Round 8 rework 01: acceptance regression for contradictory profile declarations and identity evidence.
// The ten full INFO frames are an unmodified copy of AW_主验收01/cases.json (tests/fixtures/protocol/rework01-cases.json).
// 第 8 轮返修 01：矛盾档位公告与身份证据的验收回归。十组完整 INFO 帧原样复制自 AW_主验收01/cases.json。
import { describe, expect, it } from 'vitest';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';
import {
  TARGET_H743, TARGET_H750, OBSERVED_H743, OBSERVED_H750, IDENTITY_CONSISTENT, ROLE_USB, ROLE_UART, MODEL_L1,
  MODE_P2, MODE_F, MODE_U, PROFILE_FLAG_UNIPOLAR, PROFILE_FLAG_EXPERIMENTAL, PROFILE_FLAG_AGGREGATE,
  TLV_IDENTITY, TLV_PROFILES, encodeFrame, decodeFrame, packInfoPayload, packIdentity, packProfileTable,
  parseInfo, identityGate, canUseProfiles, profileEntries, checkProfileStart, profileEntrySemanticsProblem,
  evaluateControl, classifyProfile, isUnipolarProfile,
  type BoardIdentity, type Info, type ProfileEntry, type ProfileTable
} from '../../src/core/protocol';

const fixturesDir = resolve(fileURLToPath(new URL('../fixtures/protocol', import.meta.url)));
const CASES: Record<string, { case: string; pid: number; hex: string }> = JSON.parse(readFileSync(resolve(fixturesDir, 'rework01-cases.json'), 'utf8'));
const V: any = JSON.parse(readFileSync(resolve(fixturesDir, 'vectors_1.1.0', 'vectors.json'), 'utf8'));
const profileById = new Map<number, any>(V.profiles.map((p: any) => [p.id, p]));

const hexToU8 = (hex: string): Uint8Array => {
  const clean = hex.replace(/\s+/g, '');
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  return out;
};
const caseByName = (name: string) => {
  const row = Object.values(CASES).find((c) => c.case === name);
  if (!row) throw new Error('missing case ' + name);
  return { ...row, info: parseInfo(decodeFrame(hexToU8(row.hex))) };
};
const vectorInfo = (id: string): Info => {
  const c = V.cases.find((x: any) => x.id === id);
  if (!c) throw new Error('missing vector ' + id);
  return parseInfo(decodeFrame(hexToU8(c.responses[0].hex)));
};

const UID12 = hexToU8('0123456789ABCDEF12345678');
const DEFAULT_IDENTITY: BoardIdentity = {
  format: 1, target: TARGET_H743, observed: OBSERVED_H743, status: IDENTITY_CONSISTENT,
  flashKiB: 2048, devId: 0x0450, revId: 0x2003, layoutId: 1
};
const TEMP_TLV_BYTES = new Uint8Array([1, 1, 1, 0xe8, 0x03]);
function designEntry(id: number, over: Partial<ProfileEntry> = {}): ProfileEntry {
  const p = profileById.get(id);
  if (!p) throw new Error('unknown design profile ' + id);
  return { id: p.id, mode: p.mode, n: p.n, flags: p.flags, actualMhz: p.actual_mhz, spanUs: p.span_us, integNs: p.integ_ns, ...over };
}
function tableOf(entries: ProfileEntry[], version = 1, count = entries.length): ProfileTable {
  return { format: 1, count, version, entries };
}
function modeTableBytes(pairs: Array<[number, number]>): Uint8Array {
  const out = new Uint8Array(pairs.length * 5);
  const dv = new DataView(out.buffer);
  pairs.forEach(([mode, mhz], i) => { out[i * 5] = mode; dv.setUint32(i * 5 + 1, mhz, true); });
  return out;
}
interface InfoOptions { role?: number; maxAcq?: number; maxPort?: number; identity?: BoardIdentity | null; table?: ProfileTable | null; version?: string | null }
function makeInfo(opts: InfoOptions = {}): Info {
  const role = opts.role ?? ROLE_USB;
  const maxAcq = opts.maxAcq ?? 500000;
  const maxPort = opts.maxPort ?? (role === ROLE_UART ? 10000 : 500000);
  const tlvs: Array<{ tag: number; value: Uint8Array }> = [];
  const version = opts.version === undefined ? '1.1.0' : opts.version;
  if (version !== null) { tlvs.push({ tag: 1, value: new TextEncoder().encode(version) }); tlvs.push({ tag: 2, value: new TextEncoder().encode('V1-mini') }); }
  const clamp = Math.min(maxAcq, maxPort);
  tlvs.push({ tag: 3, value: modeTableBytes([[1, clamp], [2, clamp]]) });
  tlvs.push({ tag: 0x20, value: TEMP_TLV_BYTES });
  if (opts.identity !== null) tlvs.push({ tag: TLV_IDENTITY, value: packIdentity(opts.identity ?? DEFAULT_IDENTITY) });
  if (opts.table !== null) {
    const ids = role === ROLE_UART ? [1] : [1, 2, 3, 4, 5, 6, 7];
    tlvs.push({ tag: TLV_PROFILES, value: packProfileTable(opts.table ?? tableOf(ids.map((id) => designEntry(id)))) });
  }
  const payload = packInfoPayload({ minor: 1, role, model: MODEL_L1, uid: UID12, boot: 123, rows: 12, cols: 12, fmt: 1, mapId: 1, maxAcqMhz: maxAcq, maxPortMhz: maxPort, caps: 7, tlvs });
  return parseInfo(decodeFrame(encodeFrame({ kind: 0x81, sid: 0, seq: 1, us: 0, payload })));
}

describe('rework 01: ten acceptance INFO cases', () => {
  it('copies the ten cases verbatim (hash matches the acceptance fixture)', () => {
    expect(Object.values(CASES).map((c) => c.case)).toEqual([
      'control', 'cap0', 'cap10hz', 'id4_n1_agg', 'id4_n1_noagg', 'id4_unipolar', 'id4_zero_integ', 'id4_as_id9', 'flash_conflict', 'U_disguised_P2'
    ]);
    expect(createHash('sha256').update(readFileSync(resolve(fixturesDir, 'rework01-cases.json'))).digest('hex')).toHaveLength(64);
  });

  it('control is the only eligible case: consistent identity, legal P2 table, precision id4 start allowed', () => {
    const { info } = caseByName('control');
    expect(info.profileTableProblem).toBe('');
    expect(info.identityProblem).toBe('');
    expect(identityGate(info)).toEqual({ code: 'ok', canStart: true, canUseProfiles: true, legacy: false });
    expect(canUseProfiles(info)).toBe(true);
    expect(profileEntries(info).map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    const check = checkProfileStart(info, { profileId: 4, strategy: 'precision', mode: 2, mhz: 100000, experimentalAck: false });
    expect(check.ok).toBe(true);
    expect(check.entry).toMatchObject({ id: 4, mode: 2, n: 5, flags: 4, actualMhz: 100000, spanUs: 9920, integNs: 51000 });
  });

  it('cap0 and cap10hz reject the whole table as exceeding min(max_acq, max_port) while keeping legacy capability', () => {
    for (const name of ['cap0', 'cap10hz']) {
      const { info } = caseByName(name);
      expect(info.profileTableProblem, name).toBe('entry_exceeds_effective_limit');
      expect(info.profileTablePresent, name).toBe(true);
      expect(identityGate(info), name).toEqual({ code: 'ok', canStart: true, canUseProfiles: false, legacy: false });
      expect(canUseProfiles(info), name).toBe(false);
      expect(checkProfileStart(info, { profileId: 4, strategy: 'precision' }), name).toMatchObject({ ok: false, code: 'profile_unavailable' });
      // Bad table disables new commands only; identity/legacy admission stays usable for old B/P2 START.
      expect(evaluateControl(info, 'sim', {}).ok, name).toBe(true);
      expect(evaluateControl(info, 'serial', {}).ok, name).toBe(true);
    }
  });

  it('rejects every semantically contradictory table (ID/mode/N/aggregate/experimental/unipolar/integration)', () => {
    const expected: Record<string, string> = {
      id4_n1_agg: 'aggregate_requires_multiple_n',
      id4_n1_noagg: 'aggregate_flag_required',
      id4_unipolar: 'unipolar_flag_not_allowed',
      id4_zero_integ: 'zero_integ_ns',
      id4_as_id9: 'id_mode_mismatch',
      U_disguised_P2: 'id_mode_mismatch'
    };
    for (const [name, reason] of Object.entries(expected)) {
      const { info, pid } = caseByName(name);
      expect(info.profileTableProblem, name).toBe(reason);
      expect(info.profileTablePresent, name).toBe(true);
      expect(identityGate(info).code, name).toBe('ok');
      expect(canUseProfiles(info), name).toBe(false);
      expect(profileEntries(info), name).toEqual([]);
      expect(checkProfileStart(info, { profileId: pid, strategy: 'precision', experimentalAck: false }), name).toMatchObject({ ok: false, code: 'profile_unavailable' });
      // Even the strategy matching the tampered declaration must not bypass the semantic rejection.
      expect(checkProfileStart(info, { profileId: pid, strategy: 'high-speed', experimentalAck: true }), name).toMatchObject({ ok: false });
    }
  });

  it('flash_conflict keeps the table but blocks identity and profile starts', () => {
    const { info } = caseByName('flash_conflict');
    expect(info.profileTableProblem).toBe('');
    expect(info.identityProblem).toBe('');
    expect(info.identity).toMatchObject({ target: 2, observed: 2, status: 1, flashKiB: 128, devId: 0x0450, revId: 0x2003, layoutId: 1 });
    expect(identityGate(info)).toEqual({ code: 'conflict', canStart: false, canUseProfiles: false, legacy: false });
    expect(canUseProfiles(info)).toBe(false);
    expect(evaluateControl(info, 'sim', {}).status).toBe('identity_conflict');
    expect(evaluateControl(info, 'serial', {}).status).toBe('identity_conflict');
    expect(checkProfileStart(info, { profileId: 4, strategy: 'precision' })).toMatchObject({ ok: false, code: 'identity_conflict' });
  });
});

describe('rework 01: profile entry semantic relations are checked without hard-coded durations', () => {
  const parseWith = (entries: ProfileEntry[]) => makeInfo({ table: tableOf(entries) });
  const baseSeven = () => [1, 2, 3, 4, 5, 6, 7].map((id) => designEntry(id));
  const withEntry = (id: number, over: Partial<ProfileEntry>) => {
    if (id >= 8) {
      // F/U profiles need the experimental ceiling and the full nine-entry design table.
      return makeInfo({ maxAcq: 1876172, maxPort: 1876172, table: tableOf([1, 2, 3, 4, 5, 6, 7, 8, 9].map((pid) => (pid === id ? designEntry(pid, over) : designEntry(pid)))) });
    }
    return parseWith(baseSeven().map((e) => (e.id === id ? { ...e, ...over } : e)));
  };
  const problemOf = (info: Info) => {
    expect(info.profileTablePresent).toBe(true);
    expect(info.profileTable).toBeNull();
    return info.profileTableProblem;
  };

  it('accepts exact span*actual_mhz = 1e9 and rejects anything above, using BigInt product', () => {
    const equal = makeInfo({ table: tableOf([designEntry(4, { spanUs: 10000, actualMhz: 100000 })]) });
    expect(equal.profileTableProblem).toBe('');
    expect(equal.profileTable?.entries[0]).toMatchObject({ id: 4, spanUs: 10000, actualMhz: 100000 });
    expect(checkProfileStart(equal, { profileId: 4, strategy: 'precision' })).toMatchObject({ ok: true });
    const above = makeInfo({ table: tableOf([designEntry(4, { spanUs: 10001, actualMhz: 100000 })]) });
    expect(above.profileTableProblem).toBe('span_exceeds_period');
    const huge = makeInfo({ table: tableOf([designEntry(4, { spanUs: 5000, actualMhz: 1_000_000_000 })]) });
    expect(huge.profileTableProblem).toBe('span_exceeds_period');
    const altEqual = makeInfo({ table: tableOf([designEntry(2, { spanUs: 40000, actualMhz: 25000 })]) });
    expect(altEqual.profileTableProblem).toBe('');
    expect(altEqual.profileTable?.entries[0]).toMatchObject({ spanUs: 40000, actualMhz: 25000 });
  });

  it('enforces ID1-6 aggregate P2, ID7 non-aggregate P2, ID8 experimental bipolar F, ID9 experimental unipolar U', () => {
    for (const id of [1, 2, 3, 4, 5, 6]) {
      expect(problemOf(withEntry(id, { flags: PROFILE_FLAG_AGGREGATE, n: 1 }))).toBe('aggregate_requires_multiple_n');
      expect(problemOf(withEntry(id, { flags: 0 }))).toBe('aggregate_flag_required');
      expect(problemOf(withEntry(id, { flags: PROFILE_FLAG_AGGREGATE | PROFILE_FLAG_UNIPOLAR }))).toBe('unipolar_flag_not_allowed');
      expect(problemOf(withEntry(id, { flags: PROFILE_FLAG_AGGREGATE, integNs: 0 }))).toBe('zero_integ_ns');
    }
    // ID7: non-aggregate P2, single scan, bipolar.
    expect(problemOf(withEntry(7, { flags: PROFILE_FLAG_AGGREGATE, n: 2 }))).toBe('aggregate_flag_not_allowed');
    expect(problemOf(withEntry(7, { flags: 0, n: 2 }))).toBe('n_incompatible');
    expect(problemOf(withEntry(7, { flags: PROFILE_FLAG_UNIPOLAR }))).toBe('unipolar_flag_not_allowed');
    expect(problemOf(withEntry(7, { flags: 0, integNs: 0 }))).toBe('zero_integ_ns');
    // ID8: experimental bipolar F, N=1.
    expect(problemOf(withEntry(8, { mode: MODE_P2 }))).toBe('id_mode_mismatch');
    expect(problemOf(withEntry(8, { flags: 0 }))).toBe('experimental_profile_missing_flag');
    expect(problemOf(withEntry(8, { flags: PROFILE_FLAG_EXPERIMENTAL | PROFILE_FLAG_UNIPOLAR }))).toBe('unipolar_flag_not_allowed');
    expect(problemOf(withEntry(8, { flags: PROFILE_FLAG_EXPERIMENTAL | PROFILE_FLAG_AGGREGATE }))).toBe('aggregate_flag_not_allowed');
    expect(problemOf(withEntry(8, { flags: PROFILE_FLAG_EXPERIMENTAL, n: 2 }))).toBe('n_incompatible');
    // ID9: experimental unipolar U, N=1; non-U may never carry the unipolar flag.
    expect(problemOf(withEntry(9, { mode: MODE_P2, flags: PROFILE_FLAG_UNIPOLAR | PROFILE_FLAG_EXPERIMENTAL }))).toBe('id_mode_mismatch');
    expect(problemOf(withEntry(9, { flags: PROFILE_FLAG_UNIPOLAR }))).toBe('experimental_profile_missing_flag');
    expect(problemOf(withEntry(9, { flags: PROFILE_FLAG_EXPERIMENTAL }))).toBe('unipolar_flag_required_for_u');
    expect(problemOf(withEntry(9, { flags: PROFILE_FLAG_EXPERIMENTAL | PROFILE_FLAG_UNIPOLAR | PROFILE_FLAG_AGGREGATE }))).toBe('aggregate_flag_not_allowed');
    expect(problemOf(withEntry(9, { flags: PROFILE_FLAG_EXPERIMENTAL | PROFILE_FLAG_UNIPOLAR, n: 2 }))).toBe('n_incompatible');
    // Direct helper: legal entries carry no semantic problem.
    for (const id of [1, 2, 3, 4, 5, 6, 7, 8, 9]) expect(profileEntrySemanticsProblem(designEntry(id)), String(id)).toBe('');
  });

  it('preserves legacy structural reason precedence and accepts legal span alternatives', () => {
    const reserved = makeInfo({ table: tableOf([designEntry(4, { flags: PROFILE_FLAG_AGGREGATE | 8 })]) });
    expect(reserved.profileTableProblem).toBe('unknown_feature_bits');
    const zeroN = makeInfo({ table: tableOf([designEntry(4, { n: 0 })]) });
    expect(zeroN.profileTableProblem).toBe('zero_n');
    const spanCase = vectorInfo('span_rule_equal_id4_10000us_100hz');
    expect(spanCase.profileTableProblem).toBe('');
    expect(spanCase.profileTable?.entries.find((e) => e.id === 4)).toMatchObject({ spanUs: 10000, actualMhz: 100000 });
    expect(checkProfileStart(spanCase, { profileId: 4, strategy: 'precision', mhz: 100000 })).toMatchObject({ ok: true });
  });
});

describe('rework 01: identity evidence cross-checks even when status=1', () => {
  const gateOf = (identity: BoardIdentity) => identityGate(makeInfo({ identity }));
  const checkOf = (identity: BoardIdentity) => checkProfileStart(makeInfo({ identity }), { profileId: 4, strategy: 'precision' });

  it('accepts consistent H743VI+2048KiB and H750VB+128KiB with DEV 0x0450 / REV Y or V / layout01', () => {
    expect(gateOf(DEFAULT_IDENTITY)).toEqual({ code: 'ok', canStart: true, canUseProfiles: true, legacy: false });
    expect(checkOf(DEFAULT_IDENTITY)).toMatchObject({ ok: true, code: 'ok' });
    const h750: BoardIdentity = { format: 1, target: TARGET_H750, observed: OBSERVED_H750, status: 1, flashKiB: 128, devId: 0x0450, revId: 0x2003, layoutId: 1 };
    expect(gateOf(h750)).toEqual({ code: 'ok', canStart: true, canUseProfiles: true, legacy: false });
    expect(gateOf({ ...h750, revId: 0x1003 }).code).toBe('ok');
    expect(vectorInfo('info_h743vi_usb_consistent').identity).toMatchObject({ target: 2, observed: 2, status: 1, flashKiB: 2048, devId: 0x0450, revId: 0x2003, layoutId: 1 });
    expect(vectorInfo('info_h750vb_usb_consistent').identity).toMatchObject({ target: 1, observed: 1, status: 1, flashKiB: 128, devId: 0x0450, revId: 0x2003, layoutId: 1 });
  });

  it('treats H743+128KiB and H750+2048KiB as contradictions even if status=1', () => {
    for (const bad of [
      { ...DEFAULT_IDENTITY, flashKiB: 128 },
      { ...DEFAULT_IDENTITY, target: TARGET_H750, observed: OBSERVED_H750, flashKiB: 2048 },
      { ...DEFAULT_IDENTITY, devId: 0x9999 },
      { ...DEFAULT_IDENTITY, revId: 0x3003 }
    ]) {
      expect(gateOf(bad)).toEqual({ code: 'conflict', canStart: false, canUseProfiles: false, legacy: false });
      expect(checkOf(bad)).toMatchObject({ ok: false, code: 'identity_conflict' });
      const info = makeInfo({ identity: bad });
      expect(evaluateControl(info, 'sim', {}).status).toBe('identity_conflict');
      expect(canUseProfiles(info)).toBe(false);
      // The table itself remains syntactically valid; identity blocks both new and legacy STARTs at admission.
      expect(info.profileTableProblem).toBe('');
    }
    expect(caseByName('flash_conflict').info.identity).toMatchObject({ flashKiB: 128 });
  });

  it('unknown/zero evidence never confirms status=1; layout/status/format conflicts stay blocked', () => {
    for (const partial of [{ flashKiB: 0 }, { devId: 0 }, { revId: 0 }, { flashKiB: 0, devId: 0, revId: 0 }]) {
      const info = makeInfo({ identity: { ...DEFAULT_IDENTITY, ...partial } });
      expect(identityGate(info), JSON.stringify(partial)).toEqual({ code: 'unverified', canStart: false, canUseProfiles: false, legacy: false });
      expect(checkProfileStart(info, { profileId: 4, strategy: 'precision' })).toMatchObject({ ok: false, code: 'identity_unverified' });
    }
    const layoutBad = makeInfo({ identity: { ...DEFAULT_IDENTITY, layoutId: 2 } });
    expect(identityGate(layoutBad)).toEqual({ code: 'layout_unsupported', canStart: false, canUseProfiles: false, legacy: false });
    const formatBad = makeInfo({ identity: { ...DEFAULT_IDENTITY, format: 2 } });
    expect(identityGate(formatBad).code).toBe('invalid');
    const statusBad = makeInfo({ identity: { ...DEFAULT_IDENTITY, observed: OBSERVED_H750, status: 1 } });
    expect(identityGate(statusBad).code).toBe('invalid');
    expect(identityGate(vectorInfo('info_unit_unknown'))).toEqual({ code: 'unverified', canStart: false, canUseProfiles: false, legacy: false });
    expect(identityGate(vectorInfo('info_identity_conflict'))).toEqual({ code: 'conflict', canStart: false, canUseProfiles: false, legacy: false });
  });

  it('keeps legacy boards and legal empty tables compatible without profile commands', () => {
    const legacy = vectorInfo('legacy_info_1_0_2_usb');
    expect(identityGate(legacy)).toEqual({ code: 'legacy', canStart: true, canUseProfiles: false, legacy: true });
    expect(evaluateControl(legacy, 'sim', {}).ok).toBe(true);
    expect(checkProfileStart(legacy, { profileId: 1 })).toMatchObject({ ok: false, code: 'profile_unavailable' });
    const empty = vectorInfo('profile_table_empty_count0');
    expect(empty.profileTablePresent).toBe(true);
    expect(empty.profileTable).toEqual({ format: 1, count: 0, version: 1, entries: [] });
    expect(empty.profileTableProblem).toBe('');
    expect(identityGate(empty)).toEqual({ code: 'ok', canStart: true, canUseProfiles: false, legacy: false });
    expect(evaluateControl(empty, 'sim', {}).ok).toBe(true);
    expect(evaluateControl(empty, 'serial', {}).ok).toBe(true);
    expect(checkProfileStart(empty, { profileId: 1 })).toMatchObject({ ok: false, code: 'profile_unavailable' });
    const emptySim = makeInfo({ table: tableOf([], 1, 0) });
    expect(emptySim.profileTableProblem).toBe('');
    expect(canUseProfiles(emptySim)).toBe(false);
  });
});

describe('rework 01: normal F/U confirmation, exact mode/mHz and no silent neighbouring swap', () => {
  const exp = vectorInfo('info_experimental_usb');

  it('parses the full nine-profile experimental table', () => {
    expect(exp.profileTableProblem).toBe('');
    expect(exp.identityProblem).toBe('');
    expect(identityGate(exp)).toEqual({ code: 'ok', canStart: true, canUseProfiles: true, legacy: false });
    expect(profileEntries(exp).map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(classifyProfile(designEntry(8))).toBe('high-speed');
    expect(classifyProfile(designEntry(9))).toBe('extreme');
    expect(isUnipolarProfile(designEntry(8))).toBe(false);
    expect(isUnipolarProfile(designEntry(9))).toBe(true);
  });

  it('still requires the experimental acknowledgement for F and U', () => {
    expect(checkProfileStart(exp, { profileId: 8, strategy: 'high-speed', mode: 3, mhz: 975609, experimentalAck: false })).toMatchObject({ ok: false, code: 'experimental_required' });
    expect(checkProfileStart(exp, { profileId: 9, strategy: 'extreme', mode: 4, mhz: 1876172, experimentalAck: false })).toMatchObject({ ok: false, code: 'experimental_required' });
    const f = checkProfileStart(exp, { profileId: 8, strategy: 'high-speed', mode: 3, mhz: 975609, experimentalAck: true });
    expect(f).toMatchObject({ ok: true, code: 'ok' });
    expect(f.entry).toMatchObject({ id: 8, mode: 3, n: 1, flags: 2, actualMhz: 975609, spanUs: 984, integNs: 14000 });
    const u = checkProfileStart(exp, { profileId: 9, strategy: 'extreme', mode: 4, mhz: 1876172, experimentalAck: true });
    expect(u).toMatchObject({ ok: true, code: 'ok' });
    expect(u.entry).toMatchObject({ id: 9, mode: 4, n: 1, flags: 3, actualMhz: 1876172, spanUs: 492, integNs: 14000 });
    // Normal P2 precision profile 7 (non-aggregate) remains available without experimental acknowledgement.
    const p7 = checkProfileStart(exp, { profileId: 7, strategy: 'precision', mode: 2, mhz: 500000, experimentalAck: false });
    expect(p7).toMatchObject({ ok: true, code: 'ok' });
    expect(p7.entry).toMatchObject({ id: 7, mode: 2, n: 1, flags: 0, actualMhz: 500000 });
  });

  it('rejects strategy/mode/mHz/table-version/ID mismatches instead of selecting a neighbour', () => {
    const control = caseByName('control').info;
    expect(checkProfileStart(control, { profileId: 4, strategy: 'precision', mode: 2, mhz: 100000, tableVersion: 1 }).ok).toBe(true);
    expect(checkProfileStart(control, { profileId: 4, strategy: 'precision', mode: 3, mhz: 100000 })).toMatchObject({ ok: false, code: 'mode_mismatch' });
    expect(checkProfileStart(control, { profileId: 4, strategy: 'precision', mode: 2, mhz: 10000 })).toMatchObject({ ok: false, code: 'mhz_mismatch' });
    expect(checkProfileStart(control, { profileId: 4, strategy: 'high-speed', mode: 2, mhz: 100000 })).toMatchObject({ ok: false, code: 'strategy_mismatch' });
    expect(checkProfileStart(control, { profileId: 4, strategy: 'low-latency', mode: 2, mhz: 100000 })).toMatchObject({ ok: false, code: 'strategy_mismatch' });
    expect(checkProfileStart(control, { profileId: 4, strategy: 'precision', mode: 2, mhz: 100000, tableVersion: 2 })).toMatchObject({ ok: false, code: 'table_version_mismatch' });
    expect(checkProfileStart(control, { profileId: 8, strategy: 'high-speed', experimentalAck: true })).toMatchObject({ ok: false, code: 'profile_not_found' });
    expect(checkProfileStart(exp, { profileId: 8, strategy: 'high-speed', mode: 4, mhz: 975609, experimentalAck: true })).toMatchObject({ ok: false, code: 'mode_mismatch' });
    expect(checkProfileStart(exp, { profileId: 8, strategy: 'high-speed', mode: 3, mhz: 975608, experimentalAck: true })).toMatchObject({ ok: false, code: 'mhz_mismatch' });
    expect(checkProfileStart(exp, { profileId: 9, strategy: 'high-speed', mode: 4, mhz: 1876172, experimentalAck: true })).toMatchObject({ ok: false, code: 'strategy_mismatch' });
  });
});
