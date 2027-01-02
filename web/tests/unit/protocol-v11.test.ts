import { describe, it, expect } from 'vitest';
import { createHash } from 'node:crypto';
import { readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { resolve } from 'node:path';
import {
  T_INFO, T_DATA, T_ACK, T_STATUS, T_TEMP, T_PROFILE_STATUS, T_START_PROFILE, T_GET_PROFILE_STATUS,
  T_GET_INFO, T_START, T_STOP, T_PING, T_GET_STATUS, T_GET_TEMP, TLV_IDENTITY, TLV_PROFILES,
  MODE_B, MODE_P2, MODE_F, MODE_U, DIR_FWD, ROLE_USB, ROLE_UART, MODEL_L1,
  TARGET_H750, TARGET_H743, TARGET_UNKNOWN, OBSERVED_H750, OBSERVED_H743, OBSERVED_UNKNOWN,
  IDENTITY_CONSISTENT, IDENTITY_UNVERIFIED, IDENTITY_CONFLICT,
  PROFILE_FLAG_UNIPOLAR, PROFILE_FLAG_EXPERIMENTAL, PROFILE_FLAG_AGGREGATE,
  StreamParser, encodeFrame, decodeFrame, frameHex, concatBytes, tlvBytes, packInfoPayload,
  parseInfo, parseAck, parseStatus, parseTemp, parseData, parseStartPayload,
  parseStartProfilePayload, parseProfileStatus, parseProfileStatusPayload,
  buildGetInfo, buildStart, buildStop, buildPing, buildGetStatus, buildGetTemp,
  buildStartProfile, buildGetProfileStatus,
  packIdentity, packProfileTable, packStartProfilePayload, packProfileStatusPayload,
  identityGate, canUseProfiles, profileEntries, effectiveMaxMhz, classifyProfile, strategyMode,
  isExperimentalProfile, isUnipolarProfile, profileTiming, profileModeName, modeName,
  evaluateControl, evaluateRateCapability, getSupportedModes, getRateCapability,
  appVersionAtLeast, checkProfileStart,
  type Info, type Frame, type BoardIdentity, type ProfileEntry, type ProfileTable, type ProfileStatus
} from '../../src/core/protocol';

const fixturesDir = resolve(fileURLToPath(new URL('../fixtures/protocol/vectors_1.1.0', import.meta.url)));
const V: any = JSON.parse(readFileSync(resolve(fixturesDir, 'vectors.json'), 'utf8'));
const profileById = new Map<number, any>(V.profiles.map((p: any) => [p.id, p]));

const hexToU8 = (hex: string): Uint8Array => {
  const clean = hex.replace(/\s+/g, '');
  const out = new Uint8Array(clean.length / 2);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(clean.slice(i * 2, i * 2 + 2), 16);
  return out;
};
const u8ToHex = (u8: Uint8Array): string => Array.from(u8).map((b) => b.toString(16).padStart(2, '0').toUpperCase()).join('');
const sha256 = (data: Uint8Array | string): string => createHash('sha256').update(data).digest('hex');
const stripEv = (ev: string): string => (ev.startsWith('EV ') ? ev.slice(3) : ev);
const caseById = (id: string): any => V.cases.find((c: any) => c.id === id);
const frameOf = (hex: string): Frame => decodeFrame(hexToU8(hex));

const KIND_COUNTS: Record<string, number> = {
  info: 13, legacy_info: 2, temp: 3, start_profile: 27, profile_status: 10, data: 3,
  fault: 2, malformed_info: 14, ceiling_status: 1, legacy_start: 2, span_rule: 5
};
const exercised: string[] = [];

function mirrorRequest(frame: Frame): string | null {
  switch (frame.kind) {
    case T_GET_INFO: return frameHex(buildGetInfo(frame.seq, 0));
    case T_START: {
      const p = parseStartPayload(frame.payload);
      return frameHex(buildStart(frame.seq, p.boot, p.mode, p.single, p.fmt, p.mhz));
    }
    case T_STOP: return frameHex(buildStop(frame.seq, frame.sid));
    case T_PING: return frameHex(buildPing(frame.seq, frame.sid));
    case T_GET_STATUS: return frameHex(buildGetStatus(frame.seq));
    case T_GET_TEMP: return frameHex(buildGetTemp(frame.seq));
    case T_START_PROFILE: {
      const p = parseStartProfilePayload(frame.payload);
      if (frame.sid !== 0 || p.reserved !== 0) return null;
      return frameHex(buildStartProfile(frame.seq, p.boot, p.tableVersion, p.id, p.actualMhz));
    }
    case T_GET_PROFILE_STATUS: {
      if (frame.sid !== 0 || frame.payload.length !== 0) return null;
      return frameHex(buildGetProfileStatus(frame.seq));
    }
    default: return null;
  }
}

function allEvents(c: any): string[] {
  const out: string[] = [];
  for (const op of c.prelude ?? []) for (const ev of op.events ?? []) out.push(stripEv(ev));
  for (const ev of c.events ?? []) out.push(stripEv(ev));
  return out;
}

function evKv(ev: string): Record<string, string> {
  const out: Record<string, string> = {};
  for (const tok of ev.split(' ').slice(1)) {
    const eq = tok.indexOf('=');
    if (eq > 0) out[tok.slice(0, eq)] = tok.slice(eq + 1);
  }
  return out;
}

interface SessionModel {
  state: number; owner: number; sid: number; fault: number; profile_id: number; n: number; mode: number; actual_mhz: number;
}

function deriveSessionModel(c: any): SessionModel {
  const m: SessionModel = { state: 0, owner: 0, sid: 0, fault: 0, profile_id: 0, n: 0, mode: 0, actual_mhz: 0 };
  for (const ev of allEvents(c)) {
    const name = ev.split(' ')[0];
    if (name === 'PROFILE_START') {
      const kv = evKv(ev);
      const id = Number(kv.id);
      const p = profileById.get(id);
      m.state = 1; m.owner = Number(kv.role); m.sid = Number(kv.sid); m.fault = 0;
      m.profile_id = id; m.n = p ? p.n : 0; m.mode = p ? p.mode : 0; m.actual_mhz = p ? p.actual_mhz : 0;
    } else if (name === 'SCAN_START') {
      const kv = evKv(ev);
      m.state = kv.single === '1' ? 2 : 1; m.owner = Number(kv.role); m.sid = Number(kv.sid);
      m.fault = 0; m.profile_id = 0; m.n = 1; m.mode = Number(kv.mode); m.actual_mhz = Number(kv.actual);
    } else if (name === 'SCAN_STOP') {
      const reason = Number(evKv(ev).reason);
      m.owner = 0; m.sid = 0; m.profile_id = 0; m.n = 0; m.mode = 0; m.actual_mhz = 0;
      if (reason === 0) { m.state = 0; m.fault = 0; } else { m.state = 3; m.fault = reason; }
    }
  }
  return m;
}

function lastCeil(c: any): { maxAcq: number; usb: number; uart: number } | null {
  let out: { maxAcq: number; usb: number; uart: number } | null = null;
  for (const op of c.prelude ?? []) {
    if (op.op === 'cmd' && typeof op.line === 'string' && op.line.startsWith('CEIL ')) {
      const parts = op.line.trim().split(/\s+/);
      out = { maxAcq: Number(parts[1]), usb: Number(parts[2]), uart: Number(parts[3]) };
    }
  }
  return out;
}

function assertInfoExp(info: Info, exp: any): void {
  const entries = info.profileTable ? info.profileTable.entries : [];
  const mapping: Record<string, unknown> = {
    application_version: info.firmwareVersion,
    minor: info.minor,
    role: info.role,
    target: info.identity ? info.identity.target : null,
    observed: info.identity ? info.identity.observed : null,
    identity_status: info.identity ? info.identity.status : null,
    flash_kib: info.identity ? info.identity.flashKiB : null,
    dev_id: info.identity ? info.identity.devId : null,
    rev_id: info.identity ? info.identity.revId : null,
    layout_id: info.identity ? info.identity.layoutId : null,
    max_acq_mhz: info.maxAcqMhz,
    max_port_mhz: info.maxPortMhz,
    caps: info.caps,
    mode_table: Object.fromEntries(info.modeTable.map((m) => [String(m.mode), m.mhz])),
    profiles_count: info.profileTable ? info.profileTable.count : 0,
    profile_ids: entries.map((e) => e.id),
    experimental_ids: entries.filter(isExperimentalProfile).map((e) => e.id)
  };
  for (const k of Object.keys(exp)) {
    if (k === 'profile_entries') {
      const want = exp.profile_entries as any[];
      const protoKeys = ['id', 'mode', 'n', 'flags', 'actual_mhz', 'span_us', 'integ_ns'];
      for (const we of want) {
        const ae = entries.find((e) => e.id === we.id);
        expect(ae, 'profile entry ' + we.id).toBeDefined();
        const snap: Record<string, number> = {
          id: ae!.id, mode: ae!.mode, n: ae!.n, flags: ae!.flags,
          actual_mhz: ae!.actualMhz, span_us: ae!.spanUs, integ_ns: ae!.integNs
        };
        for (const ek of Object.keys(we)) {
          if (protoKeys.includes(ek)) expect(snap[ek]).toBe(we[ek]);
          else {
            const design = profileById.get(we.id);
            expect(design[ek], 'design field ' + ek).toBe(we[ek]);
          }
        }
      }
      continue;
    }
    if (!(k in mapping)) throw new Error('unhandled info expect key: ' + k);
    expect(mapping[k], 'info.' + k).toEqual(exp[k]);
  }
}

function assertProfileTableExp(info: Info, value: string): void {
  if (value === 'absent') {
    expect(info.profileTablePresent).toBe(false);
    expect(info.profileTable).toBeNull();
    expect(info.profileTableProblem).toBe('');
    expect(info.identityPresent).toBe(false);
    expect(info.identity).toBeNull();
    expect(info.identityProblem).toBe('');
  } else if (value === 'empty') {
    expect(info.profileTablePresent).toBe(true);
    expect(info.profileTableProblem).toBe('');
    expect(info.profileTable).not.toBeNull();
    expect(info.profileTable!.count).toBe(0);
    expect(info.profileTable!.entries).toEqual([]);
    expect(canUseProfiles(info)).toBe(false);
    expect(profileEntries(info)).toEqual([]);
  } else if (value === 'accept') {
    expect(info.profileTablePresent).toBe(true);
    expect(info.profileTableProblem).toBe('');
    expect(info.profileTable).not.toBeNull();
    expect(info.profileTable!.count).toBeGreaterThan(0);
    expect(info.profileTable!.entries).toHaveLength(info.profileTable!.count);
  } else if (value === 'reject' || value === 'reject_or_filter_port_capabilities') {
    expect(info.profileTablePresent).toBe(true);
    expect(info.profileTableProblem).not.toBe('');
    expect(info.profileTable).toBeNull();
    expect(profileEntries(info)).toEqual([]);
    expect(canUseProfiles(info)).toBe(false);
  } else {
    throw new Error('unhandled profile_table expect: ' + value);
  }
}

function legacyUsable(info: Info): boolean {
  const control = evaluateControl(info, 'serial', {});
  const modes = getSupportedModes(info, DIR_FWD);
  const p2 = evaluateRateCapability(info, 'serial', MODE_P2, DIR_FWD, false);
  return control.ok && modes.includes(MODE_P2) && p2.ok && p2.continuous_ok;
}

/** Board-side acquisition readiness inferred from prelude CFG/READY commands. */
/** 由预置 CFG/READY 命令推断板端是否允许采集（身份状态=1 且 READY=1）。 */
function preludeBoardReady(c: any): boolean {
  let ready = true;
  let status = 1;
  for (const op of c.prelude ?? []) {
    if (op.op !== 'cmd' || typeof op.line !== 'string') continue;
    if (op.line.startsWith('READY ')) ready = Number(op.line.split(' ')[1]) === 1;
    if (op.line.startsWith('CFG ')) {
      const parsed = Number(op.line.split(' ')[3]);
      status = Number.isNaN(parsed) ? 1 : parsed;
    }
  }
  return ready && status === 1;
}

function assertMustNotEnableUart(info: Info, labels: string[]): void {
  expect(info.role).toBe(ROLE_UART);
  const modes = getSupportedModes(info, DIR_FWD);
  for (const label of labels) {
    const mode = label === 'F' ? MODE_F : label === 'U' ? MODE_U : -1;
    expect(mode).toBeGreaterThan(0);
    expect(modes).not.toContain(mode);
    expect(getRateCapability(info, mode, DIR_FWD).supported).toBe(false);
    expect(evaluateRateCapability(info, 'serial', mode, DIR_FWD, false).ok).toBe(false);
  }
  expect(modes).toEqual([MODE_B, MODE_P2]);
  expect(canUseProfiles(info)).toBe(false);
  expect(profileEntries(info)).toEqual([]);
}

function assertEffective(info: Info | null, c: any, exp: any): void {
  const ceil = lastCeil(c);
  expect(ceil, 'CEIL prelude').not.toBeNull();
  const effUsb = Math.min(ceil!.maxAcq, ceil!.usb);
  const effUart = Math.min(ceil!.maxAcq, ceil!.uart);
  if (typeof exp === 'number') {
    const role = info ? info.role : c.request.role;
    const eff = role === ROLE_USB ? effUsb : effUart;
    expect(eff).toBe(exp);
    if (info) {
      expect(effectiveMaxMhz(info)).toBe(exp);
      expect(info.maxAcqMhz).toBe(ceil!.maxAcq);
      expect(info.maxPortMhz).toBe(exp);
    }
  } else {
    expect(exp.usb).toBe(effUsb);
    expect(exp.uart).toBe(effUart);
    if (info) {
      expect(info.maxAcqMhz).toBe(ceil!.maxAcq);
      expect(info.maxPortMhz).toBe(info.role === ROLE_USB ? effUsb : effUart);
      expect(effectiveMaxMhz(info)).toBe(info.role === ROLE_USB ? effUsb : effUart);
    }
  }
}

function assertSpanRule(info: Info, exp: any, fullExp: any): void {
  const raw = info.tlvs.filter((t) => t.tag === TLV_PROFILES).map((t) => t.value);
  expect(raw).toHaveLength(1);
  const v = raw[0]!;
  const dv = new DataView(v.buffer, v.byteOffset, v.byteLength);
  const count = v[1]!;
  let found: { id: number; mode: number; n: number; flags: number; actualMhz: number; spanUs: number; integNs: number } | null = null;
  for (let i = 0; i < count; i++) {
    const o = 4 + i * 16;
    if (v[o] === exp.id) {
      found = { id: v[o]!, mode: v[o + 1]!, n: v[o + 2]!, flags: v[o + 3]!, actualMhz: dv.getUint32(o + 4, true), spanUs: dv.getUint32(o + 8, true), integNs: dv.getUint32(o + 12, true) };
    }
  }
  expect(found).not.toBeNull();
  expect(found!.actualMhz).toBe(exp.actual_mhz);
  expect(found!.spanUs).toBe(exp.span_us);
  const product = BigInt(found!.spanUs) * BigInt(found!.actualMhz);
  expect(Number(product)).toBe(exp.product_u64);
  if ('u32_product' in exp) expect(Number(product & 0xffffffffn)).toBe(exp.u32_product);
  const relation = product < 1000000000n ? 'less_than_period' : product === 1000000000n ? 'equal_to_period' : 'greater_than_period';
  const verdict = product <= 1000000000n ? 'accept' : 'reject';
  expect(relation).toBe(exp.relation);
  expect(verdict).toBe(exp.verdict);
  if (verdict === 'accept') {
    const parsed = profileEntries(info).find((e) => e.id === exp.id);
    expect(parsed).toBeDefined();
    expect(parsed!.actualMhz).toBe(exp.actual_mhz);
    expect(parsed!.spanUs).toBe(exp.span_us);
    expect(fullExp.profile_table).toBe('accept');
    expect(info.profileTableProblem).toBe('');
  } else {
    expect(fullExp.profile_table).toBe('reject');
    expect(fullExp.reason).toBe('span_exceeds_period');
    expect(info.profileTable).toBeNull();
    expect(info.profileTableProblem).toBe('span_exceeds_period');
  }
}

function assertProfileStatusExp(ps: ProfileStatus, exp: any): void {
  const mapping: Record<string, number> = {
    boot: ps.boot, table_version: ps.tableVersion, id: ps.id, n: ps.n, actual_mhz: ps.actualMhz,
    matrices_total: ps.matricesTotal, discarded_groups: ps.discardedGroups, invalid_points: ps.invalidPoints,
    tx_high_water: ps.txHighWater, max_convert_us: ps.maxConvertUs
  };
  for (const k of Object.keys(exp)) {
    if (!(k in mapping)) throw new Error('unhandled profile_status expect key: ' + k);
    expect(mapping[k], 'profile_status.' + k).toBe(exp[k]);
  }
}

function runCase(c: any): void {
  exercised.push(c.id);
  const exp = c.expect ?? {};
  const covered = new Set<string>();
  const mark = (k: string): void => { covered.add(k); };
  const responses = c.responses ?? [];
  expect(responses.length, c.id + ' responses').toBe(1);
  const respEntry = responses[0];
  const respBytes = hexToU8(respEntry.hex);
  // Binary fixture must match vectors.json hex byte-for-byte. / 二进制夹具与 hex 逐字节一致。
  expect(u8ToHex(readFileSync(resolve(fixturesDir, respEntry.bin))), c.id + ' response bin').toBe(respEntry.hex);
  const respFrame = decodeFrame(respBytes);
  // StreamParser must round-trip every V1.1 response frame exactly. / 解析器逐字节往返。
  const parsedFrames = new StreamParser(288).feed(respBytes);
  expect(parsedFrames, c.id + ' parser').toHaveLength(1);
  expect(u8ToHex(encodeFrame(parsedFrames[0]!)), c.id + ' re-encode').toBe(respEntry.hex);
  // Prelude frames (hex only, no bin refs) must decode cleanly. / 预置帧可解码。
  for (const op of c.prelude ?? []) {
    for (const r of op.responses ?? []) expect(frameOf(r.hex).kind, c.id + ' prelude resp').toBeGreaterThan(0);
    if (op.op === 'rx' && op.hex) expect(frameOf(op.hex).kind, c.id + ' prelude req').toBeGreaterThan(0);
    if (op.op === 'slot' && op.valid && op.responses && op.responses.length > 0) expect(frameOf(op.responses[0].hex).kind).toBe(T_DATA);
  }
  // Request bins and builders. / 请求字节与构造器镜像。
  const req = c.request;
  let reqFrame: Frame | null = null;
  if (req) {
    if (req.bin) expect(u8ToHex(readFileSync(resolve(fixturesDir, req.bin))), c.id + ' request bin').toBe(req.hex);
    if (req.hex) {
      reqFrame = frameOf(req.hex);
      if (req.op === 'slot') {
        expect(respFrame.kind).toBe(T_DATA);
        expect(u8ToHex(encodeFrame({ kind: T_DATA, sid: respFrame.sid, seq: respFrame.seq, us: req.frame_us, payload: hexToU8(req.payload_hex) }))).toBe(respEntry.hex);
      } else {
        const mirrored = mirrorRequest(reqFrame);
        if (mirrored === null) {
          if (reqFrame.kind === T_START_PROFILE) expect(parseStartProfilePayload(reqFrame.payload).reserved, c.id + ' reserved').toBeGreaterThan(0);
          else if (reqFrame.kind === T_GET_PROFILE_STATUS) expect(reqFrame.sid, c.id + ' malformed sid').toBeGreaterThan(0);
          else throw new Error(c.id + ': no request builder mirror for kind ' + reqFrame.kind);
        } else {
          expect(mirrored, c.id + ' request mirror').toBe(req.hex);
        }
      }
    }
  }
  const currentEv = (c.events ?? []).map(stripEv);
  const model = deriveSessionModel(c);

  if (respFrame.kind === T_INFO) {
    const info = parseInfo(respFrame);
    if ('info' in exp) { mark('info'); assertInfoExp(info, exp.info); }
    if ('acquisition_ready' in exp) {
      mark('acquisition_ready');
      expect(evaluateControl(info, 'serial', {}).ok, c.id + ' acquisition_ready').toBe(exp.acquisition_ready);
    }
    if ('upgrade_allowed' in exp) {
      mark('upgrade_allowed');
      const allowed = info.identityProblem === '' && info.identity !== null && info.identity.status !== IDENTITY_CONFLICT;
      expect(allowed, c.id + ' upgrade_allowed').toBe(exp.upgrade_allowed);
    }
    if ('profile_table' in exp) { mark('profile_table'); assertProfileTableExp(info, exp.profile_table); }
    if ('new_commands_allowed' in exp) { mark('new_commands_allowed'); expect(canUseProfiles(info), c.id + ' new_commands_allowed').toBe(exp.new_commands_allowed); }
    if ('reason' in exp) { mark('reason'); expect(info.profileTableProblem, c.id + ' reason').toBe(exp.reason); }
    if ('legacy_capabilities_usable' in exp) {
      mark('legacy_capabilities_usable');
      expect(legacyUsable(info), c.id + ' legacy_capabilities_usable').toBe(exp.legacy_capabilities_usable);
      expect(legacyUsable(info)).toBe(true);
    }
    if ('must_not_enable_on_uart' in exp) { mark('must_not_enable_on_uart'); assertMustNotEnableUart(info, exp.must_not_enable_on_uart); }
    if ('effective_max_mhz' in exp) { mark('effective_max_mhz'); assertEffective(info, c, exp.effective_max_mhz); }
    if ('span_rule' in exp) { mark('span_rule'); assertSpanRule(info, exp.span_rule, exp); }
  } else if (respFrame.kind === T_TEMP) {
    expect(reqFrame, c.id + ' temp request').not.toBeNull();
    expect(respFrame.sid).toBe(0);
    expect(respFrame.seq).toBe(reqFrame!.seq);
    expect(respFrame.us).toBe(reqFrame!.us === 0 ? req.now : reqFrame!.us);
    const infoStub = { boot: 123, role: req.role, tempSources: [{ sourceId: 1, kind: 1, periodMs: 1000 }] } as unknown as Info;
    const parsed = parseTemp(respFrame, infoStub, reqFrame!.seq, req.role, 0);
    const tv = parsed.values[0]!;
    if ('temp' in exp) {
      mark('temp');
      expect(tv.status, c.id + ' temp.status').toBe(exp.temp.status);
      expect(tv.value ?? 0, c.id + ' temp.centi').toBe(exp.temp.centi);
      expect(tv.sampleUs ?? 0, c.id + ' temp.sample_us').toBe(exp.temp.sample_us);
    }
    if ('temperature_valid' in exp) { mark('temperature_valid'); expect(tv.status === 0 && tv.value !== null, c.id + ' temperature_valid').toBe(exp.temperature_valid); }
  } else if (respFrame.kind === T_ACK) {
    const ack = parseAck(respFrame);
    if ('ack' in exp) {
      mark('ack');
      const e = exp.ack;
      expect(ack.original, c.id + ' ACK original/request_type').toBe(e.request_type);
      expect(ack.result, c.id + ' ACK result').toBe(e.result);
      expect(respFrame.sid, c.id + ' ACK header_sid').toBe(e.header_sid);
      expect(respFrame.payload.length).toBe(8);
      if (reqFrame) expect(reqFrame.kind, c.id + ' request type').toBe(e.request_type);
      if ('actual_mhz' in e) expect(ack.mhz, c.id + ' ACK actual_mhz').toBe(e.actual_mhz);
      if (e.result !== 0) expect(ack.mhz, c.id + ' failure ACK mhz').toBe(0);
    }
    if ('effective_max_mhz' in exp) { mark('effective_max_mhz'); assertEffective(null, c, exp.effective_max_mhz); }
    if ('acquisition_ready' in exp) {
      mark('acquisition_ready');
      expect(preludeBoardReady(c), c.id + ' acquisition_ready').toBe(exp.acquisition_ready);
    }
  } else if (respFrame.kind === T_PROFILE_STATUS) {
    const ps = parseProfileStatus(respFrame);
    expect(respFrame.payload.length).toBe(32);
    expect(respFrame.sid, c.id + ' header sid vs session model').toBe(model.sid);
    if ('header_sid' in exp) { mark('header_sid'); expect(respFrame.sid, c.id + ' header_sid').toBe(exp.header_sid); }
    if ('profile_status' in exp) { mark('profile_status'); assertProfileStatusExp(ps, exp.profile_status); }
  } else if (respFrame.kind === T_DATA) {
    if ('data' in exp) {
      mark('data');
      expect(respFrame.sid, c.id + ' DATA sid').toBe(exp.data.sid);
      expect(respFrame.seq, c.id + ' DATA seq').toBe(exp.data.seq);
      expect(respFrame.us, c.id + ' DATA t_us').toBe(exp.data.t_us);
      expect(respFrame.payload.length).toBe(288);
      expect(16 + respFrame.payload.length + 2, c.id + ' DATA frame len').toBe(exp.data.len);
      if ('payload_hex' in exp.data) expect(u8ToHex(respFrame.payload), c.id + ' DATA payload').toBe(exp.data.payload_hex);
      else expect(u8ToHex(respFrame.payload), c.id + ' DATA payload = slot payload').toBe(req.payload_hex);
      const infoStub = { rows: 12, cols: 12, dataLen: 288 } as Info;
      expect(parseData(respFrame, infoStub, exp.data.sid), c.id + ' parseData').toHaveLength(144);
    }
    if ('group' in exp) {
      mark('group');
      const starts = (c.prelude ?? []).filter((op: any) => op.op === 'rx' && op.hex && frameOf(op.hex).kind === T_START_PROFILE);
      expect(starts.length, c.id + ' START_PROFILE prelude').toBeGreaterThan(0);
      const sp = parseStartProfilePayload(frameOf(starts[starts.length - 1].hex).payload);
      const p = profileById.get(sp.id);
      expect(p, c.id + ' profile lookup').toBeDefined();
      const derived: Record<string, unknown> = {
        profile_id: sp.id, n: p.n, mode: p.mode, actual_mhz: p.actual_mhz,
        polarity: (p.flags & PROFILE_FLAG_UNIPOLAR) !== 0 ? 'unipolar' : 'bipolar'
      };
      for (const k of Object.keys(exp.group)) {
        if (!(k in derived)) throw new Error('unhandled group expect key: ' + k);
        expect(derived[k], c.id + ' group.' + k).toBe(exp.group[k]);
      }
    }
  } else if (respFrame.kind === T_STATUS) {
    const st = parseStatus(respFrame);
    expect(respFrame.sid, c.id + ' STATUS header sid vs session model').toBe(model.sid);
    if ('header_sid' in exp) { mark('header_sid'); expect(respFrame.sid, c.id + ' header_sid').toBe(exp.header_sid); }
    if ('status' in exp) {
      mark('status');
      const mapping: Record<string, unknown> = {
        state: st.state, owner: st.owner, mode: st.mode, fault: st.fault, actual_mhz: st.actualMhz
      };
      for (const k of Object.keys(exp.status)) {
        if (!(k in mapping)) throw new Error('unhandled status expect key: ' + k);
        expect(mapping[k], c.id + ' status.' + k).toBe(exp.status[k]);
        expect((model as any)[k], c.id + ' event-model status.' + k).toBe(exp.status[k]);
      }
    }
  } else {
    throw new Error(c.id + ': unhandled response kind ' + respFrame.kind);
  }

  // Event-derived expectations shared across ACK/INFO families. / 事件派生断言。
  if ('events' in exp) { mark('events'); expect(currentEv, c.id + ' events').toEqual(exp.events); }
  if ('state' in exp) {
    mark('state');
    for (const k of Object.keys(exp.state)) {
      if (!(k in model)) throw new Error('unhandled state expect key: ' + k);
      expect((model as any)[k], c.id + ' state.' + k).toBe(exp.state[k]);
    }
  }
  if ('prepared' in exp) { mark('prepared'); expect(currentEv.some((e) => e.startsWith('PROFILE_PREPARE ')), c.id + ' prepared').toBe(exp.prepared); }
  if ('started' in exp) { mark('started'); expect(currentEv.some((e) => e.startsWith('PROFILE_START ')), c.id + ' started').toBe(exp.started); }
  if ('replayed_from_cache' in exp) {
    mark('replayed_from_cache');
    const totalPrepare = allEvents(c).filter((e) => e.startsWith('PROFILE_PREPARE ')).length;
    const ackOk = respFrame.kind === T_ACK && parseAck(respFrame).result === 0;
    const replayed = ackOk && currentEv.length === 0 && totalPrepare === 1;
    expect(replayed, c.id + ' replayed_from_cache').toBe(exp.replayed_from_cache);
  }
  expect([...covered].sort(), c.id + ' expect keys covered').toEqual(Object.keys(exp).sort());
}

describe('V1.1 shared vectors fixture', () => {
  it('copies 82 cases / 140 bin frames with manifest hashes intact', () => {
    const manifest = readFileSync(resolve(fixturesDir, 'manifest.sha256'), 'utf8').trim().split(/\r?\n/);
    expect(manifest).toHaveLength(142);
    for (const line of manifest) {
      const hash = line.slice(0, 64);
      const file = line.slice(66);
      expect(sha256(readFileSync(resolve(fixturesDir, file))), file).toBe(hash);
    }
    const bins = readdirSync(resolve(fixturesDir, 'bin')).sort();
    expect(bins).toHaveLength(140);
    expect(V.application_version).toBe('1.1.0');
    expect(V.protocol).toEqual({ major: 1, minor: 1 });
    expect(V.cases).toHaveLength(82);
    expect(new Set(V.cases.map((c: any) => c.id)).size).toBe(82);
    const byKind: Record<string, number> = {};
    for (const c of V.cases) byKind[c.kind] = (byKind[c.kind] ?? 0) + 1;
    expect(byKind).toEqual(KIND_COUNTS);
    const malformedIds = V.cases.filter((c: any) => c.kind === 'malformed_info').map((c: any) => c.id);
    expect(malformedIds).toHaveLength(14);
    for (const id of V.malformed_info_cases) expect(malformedIds, 'malformed_info_cases entry ' + id).toContain(id);
    expect(malformedIds.filter((id: string) => !V.malformed_info_cases.includes(id))).toEqual(['profile_table_empty_count0']);
    expect(V.malformed_info_cases).toHaveLength(13);
    expect(V.span_rule_cases).toHaveLength(5);
    expect(V.ceiling_cases).toHaveLength(13);
    for (const id of [...V.span_rule_cases, ...V.ceiling_cases]) expect(caseById(id), id).toBeDefined();
    const referenced = new Set<string>();
    for (const c of V.cases) {
      for (const r of c.responses ?? []) referenced.add(r.bin.slice(4));
      if (c.request?.bin) referenced.add(c.request.bin.slice(4));
    }
    expect([...referenced].sort()).toEqual(bins);
    expect(V.profiles).toHaveLength(9);
    expect(V.profiles.map((p: any) => p.id)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
  });
});

describe('V1.1 vector consumption (82 cases)', () => {
  for (const kind of Object.keys(KIND_COUNTS)) {
    it('consumes every ' + kind + ' vector and asserts every expect key', () => {
      const cases = V.cases.filter((c: any) => c.kind === kind);
      expect(cases).toHaveLength(KIND_COUNTS[kind]);
      for (const c of cases) runCase(c);
    });
  }
  it('exercises all 82 unique cases with no gaps', () => {
    expect([...new Set(exercised)].sort()).toEqual(V.cases.map((c: any) => c.id).sort());
    expect(exercised).toHaveLength(82);
  });
});

// ---------------------------------------------------------------------------
// Synthetic INFO builders and dedicated V1.1 contract tests.
// 合成 INFO 构造器与 V1.1 契约专项测试。
// ---------------------------------------------------------------------------
const UID12 = hexToU8('0123456789ABCDEF12345678');
const DEFAULT_IDENTITY: BoardIdentity = {
  format: 1, target: TARGET_H743, observed: OBSERVED_H743, status: IDENTITY_CONSISTENT,
  flashKiB: 2048, devId: 0x0450, revId: 0x2003, layoutId: 1
};
const TEMP_TLV_BYTES = new Uint8Array([1, 1, 1, 0xe8, 0x03]);

function designEntries(ids: number[]): ProfileEntry[] {
  return ids.map((id) => {
    const p = profileById.get(id);
    if (!p) throw new Error('unknown design profile ' + id);
    return { id: p.id, mode: p.mode, n: p.n, flags: p.flags, actualMhz: p.actual_mhz, spanUs: p.span_us, integNs: p.integ_ns };
  });
}

function entry(id: number, over: Partial<ProfileEntry> = {}): ProfileEntry {
  const p = profileById.get(id);
  const base: ProfileEntry = p
    ? { id: p.id, mode: p.mode, n: p.n, flags: p.flags, actualMhz: p.actual_mhz, spanUs: p.span_us, integNs: p.integ_ns }
    : { id, mode: MODE_P2, n: 1, flags: 0, actualMhz: 10000, spanUs: 1920, integNs: 51000 };
  return { ...base, ...over };
}

function tableOf(entries: ProfileEntry[], version = 1, count = entries.length): ProfileTable {
  return { format: 1, count, version, entries };
}

function modeTableBytes(pairs: Array<[number, number]>): Uint8Array {
  const out = new Uint8Array(pairs.length * 5);
  const dv = new DataView(out.buffer);
  pairs.forEach(([mode, mhz], i) => {
    out[i * 5] = mode;
    dv.setUint32(i * 5 + 1, mhz, true);
  });
  return out;
}

interface InfoOptions {
  role?: number;
  maxAcq?: number;
  maxPort?: number;
  caps?: number;
  version?: string | null;
  minor?: number;
  identity?: BoardIdentity | null;
  table?: ProfileTable | null;
  identityTlvs?: Uint8Array[];
  tableTlvs?: Uint8Array[];
  extraTlvs?: Array<{ tag: number; value: Uint8Array }>;
}

function makeInfo(opts: InfoOptions = {}): Info {
  const role = opts.role ?? ROLE_USB;
  const maxAcq = opts.maxAcq ?? 500000;
  const maxPort = opts.maxPort ?? (role === ROLE_UART ? 10000 : 500000);
  const caps = opts.caps ?? (role === ROLE_UART ? 3 : 7);
  const tlvs: Array<{ tag: number; value: Uint8Array }> = [];
  const version = opts.version === undefined ? '1.1.0' : opts.version;
  if (version !== null) {
    tlvs.push({ tag: 1, value: new TextEncoder().encode(version) });
    tlvs.push({ tag: 2, value: new TextEncoder().encode('V1-mini') });
  }
  const clamp = Math.min(maxAcq, maxPort);
  tlvs.push({ tag: 3, value: modeTableBytes([[1, clamp], [2, clamp]]) });
  tlvs.push({ tag: 0x20, value: TEMP_TLV_BYTES });
  if (opts.identityTlvs) {
    for (const raw of opts.identityTlvs) tlvs.push({ tag: TLV_IDENTITY, value: raw });
  } else if (opts.identity !== null) {
    tlvs.push({ tag: TLV_IDENTITY, value: packIdentity(opts.identity ?? DEFAULT_IDENTITY) });
  }
  if (opts.tableTlvs) {
    for (const raw of opts.tableTlvs) tlvs.push({ tag: TLV_PROFILES, value: raw });
  } else if (opts.table !== null) {
    const ids = role === ROLE_UART ? [1] : [1, 2, 3, 4, 5, 6, 7];
    tlvs.push({ tag: TLV_PROFILES, value: packProfileTable(opts.table ?? tableOf(designEntries(ids))) });
  }
  if (opts.extraTlvs) tlvs.push(...opts.extraTlvs);
  const payload = packInfoPayload({
    minor: opts.minor ?? 1, role, model: MODEL_L1, uid: UID12, boot: 123, rows: 12, cols: 12,
    fmt: 1, mapId: 1, maxAcqMhz: maxAcq, maxPortMhz: maxPort, caps, tlvs
  });
  return parseInfo(decodeFrame(encodeFrame({ kind: T_INFO, sid: 0, seq: 1, us: 0, payload })));
}

const vectorInfo = (id: string): Info => parseInfo(frameOf(caseById(id).responses[0].hex));

describe('V1.1 identity gate, profile helpers and admission', () => {
  it('maps legacy/consistent/unverified/conflict/invalid/layout gates and evaluateControl statuses', () => {
    const h743 = makeInfo();
    expect(identityGate(h743)).toEqual({ code: 'ok', canStart: true, canUseProfiles: true, legacy: false });
    expect(evaluateControl(h743, 'serial', {})).toEqual({ ok: true, status: 'ok' });
    expect(evaluateControl(h743, 'sim', {})).toEqual({ ok: true, status: 'ok' });
    const legacy = vectorInfo('legacy_info_1_0_2_usb');
    expect(identityGate(legacy)).toEqual({ code: 'legacy', canStart: true, canUseProfiles: false, legacy: true });
    expect(evaluateControl(legacy, 'serial', {})).toEqual({ ok: true, status: 'ok' });
    const unknown = vectorInfo('info_unit_unknown');
    expect(unknown.identity).toMatchObject({ target: 2, observed: 0, status: 0, flashKiB: 0, devId: 0, revId: 0, layoutId: 1 });
    expect(identityGate(unknown)).toEqual({ code: 'unverified', canStart: false, canUseProfiles: false, legacy: false });
    expect(evaluateControl(unknown, 'serial', {}).status).toBe('identity_unverified');
    expect(evaluateControl(unknown, 'sim', {}).status).toBe('identity_unverified');
    const conflict = vectorInfo('info_identity_conflict');
    expect(identityGate(conflict)).toEqual({ code: 'conflict', canStart: false, canUseProfiles: false, legacy: false });
    expect(evaluateControl(conflict, 'serial', {}).status).toBe('identity_conflict');
    expect(evaluateControl(conflict, 'sim', {}).status).toBe('identity_conflict');
    expect(profileEntries(conflict)).toHaveLength(7);
    expect(canUseProfiles(conflict)).toBe(false);
    const layoutBad = makeInfo({ identity: { ...DEFAULT_IDENTITY, layoutId: 2 } });
    expect(identityGate(layoutBad)).toEqual({ code: 'layout_unsupported', canStart: false, canUseProfiles: false, legacy: false });
    expect(evaluateControl(layoutBad, 'serial', {}).status).toBe('layout_unsupported');
    expect(evaluateControl(layoutBad, 'sim', {}).status).toBe('layout_unsupported');
    const dupId = makeInfo({ identityTlvs: [packIdentity(DEFAULT_IDENTITY), packIdentity(DEFAULT_IDENTITY)] });
    expect(dupId.identityProblem).toBe('duplicate_identity');
    expect(identityGate(dupId).code).toBe('invalid');
    expect(evaluateControl(dupId, 'serial', {}).status).toBe('invalid_identity');
    expect(makeInfo({ identity: { ...DEFAULT_IDENTITY, format: 2 } }).identityProblem).toBe('unsupported_identity_format');
    expect(makeInfo({ identity: { ...DEFAULT_IDENTITY, observed: OBSERVED_H750, status: IDENTITY_CONSISTENT } }).identityProblem).toBe('inconsistent_identity_status');
    expect(makeInfo({ identity: { ...DEFAULT_IDENTITY, status: IDENTITY_UNVERIFIED } }).identityProblem).toBe('inconsistent_identity_status');
    expect(makeInfo({ identity: { ...DEFAULT_IDENTITY, target: TARGET_H743, observed: OBSERVED_H750, status: IDENTITY_CONFLICT } }).identityProblem).toBe('');
    expect(makeInfo({ identityTlvs: [packIdentity(DEFAULT_IDENTITY).slice(0, 11)] }).identityProblem).toBe('identity_length_mismatch');
    expect(makeInfo({ identity: { ...DEFAULT_IDENTITY, target: 3 } }).identityProblem).toBe('invalid_identity_values');
  });

  it('requires consistent identity, layout 1, legal non-empty table and app >= 1.1.0 for profiles', () => {
    expect(canUseProfiles(makeInfo())).toBe(true);
    expect(canUseProfiles(makeInfo({ version: '1.1.0+build.7' }))).toBe(true);
    expect(canUseProfiles(makeInfo({ version: '1.2.0' }))).toBe(true);
    expect(canUseProfiles(makeInfo({ version: '1.1.0-rc1' }))).toBe(false);
    expect(canUseProfiles(makeInfo({ version: '1.0.2' }))).toBe(false);
    expect(canUseProfiles(makeInfo({ version: null }))).toBe(false);
    const noTable = makeInfo({ table: null });
    expect(noTable.profileTablePresent).toBe(false);
    expect(identityGate(noTable)).toEqual({ code: 'ok', canStart: true, canUseProfiles: false, legacy: false });
    expect(evaluateControl(noTable, 'serial', {}).ok).toBe(true);
    const empty = makeInfo({ table: tableOf([], 1, 0) });
    expect(empty.profileTable).toEqual({ format: 1, count: 0, version: 1, entries: [] });
    expect(identityGate(empty)).toEqual({ code: 'ok', canStart: true, canUseProfiles: false, legacy: false });
    expect(evaluateControl(empty, 'serial', {}).ok).toBe(true);
    expect(profileEntries(empty)).toEqual([]);
    const noIdentity = makeInfo({ identity: null });
    expect(noIdentity.identityPresent).toBe(false);
    expect(profileEntries(noIdentity)).toHaveLength(7);
    expect(identityGate(noIdentity)).toEqual({ code: 'unverified', canStart: false, canUseProfiles: false, legacy: false });
    expect(evaluateControl(noIdentity, 'serial', {}).status).toBe('identity_unverified');
    expect(appVersionAtLeast('1.1.0', 1, 1, 0)).toBe(true);
    expect(appVersionAtLeast('1.1.0-pre', 1, 1, 0)).toBe(false);
    expect(appVersionAtLeast('1.10.0', 1, 1, 0)).toBe(true);
    expect(appVersionAtLeast(null, 1, 1, 0)).toBe(false);
  });

  it('keeps legacy B/P2 usable when the profile table is malformed but identity is consistent', () => {
    const broken = makeInfo({ tableTlvs: [packProfileTable(tableOf(designEntries([1, 2, 3, 4, 5, 6, 7]), 0))] });
    expect(broken.profileTablePresent).toBe(true);
    expect(broken.profileTableProblem).toBe('zero_table_version');
    expect(broken.profileTable).toBeNull();
    expect(identityGate(broken)).toEqual({ code: 'ok', canStart: true, canUseProfiles: false, legacy: false });
    expect(evaluateControl(broken, 'serial', {})).toEqual({ ok: true, status: 'ok' });
    expect(legacyUsable(broken)).toBe(true);
    expect(profileEntries(broken)).toEqual([]);
    expect(canUseProfiles(broken)).toBe(false);
  });

  it('rejects synthetic malformed profile tables with precise reasons', () => {
    expect(makeInfo({ tableTlvs: [new Uint8Array([1, 7, 1])] }).profileTableProblem).toBe('truncated_prefix');
    expect(makeInfo({ table: { format: 2, count: 0, version: 1, entries: [] } }).profileTableProblem).toBe('unsupported_table_format');
    expect(makeInfo({ tableTlvs: [packProfileTable({ format: 1, count: 6, version: 1, entries: designEntries([1, 2, 3, 4, 5, 6, 7]) })] }).profileTableProblem).toBe('entry_length_mismatch');
    expect(makeInfo({ table: tableOf([...designEntries([1, 2, 3, 4, 5, 6, 7]), entry(8), entry(9), entry(10)]) }).profileTableProblem).toBe('too_many_profiles');
    expect(makeInfo({ table: tableOf([entry(0)]) }).profileTableProblem).toBe('unknown_profile_id');
    expect(makeInfo({ table: tableOf([entry(7, { n: 33 })]) }).profileTableProblem).toBe('n_out_of_range');
    expect(makeInfo({ table: tableOf([entry(4, { flags: 0 })]) }).profileTableProblem).toBe('aggregate_flag_required');
    expect(makeInfo({ maxAcq: 100000, maxPort: 100000, table: tableOf(designEntries([1, 2, 3, 4, 5])) }).profileTableProblem).toBe('entry_exceeds_effective_limit');
    expect(makeInfo({ maxAcq: 500000, maxPort: 500000, table: tableOf([entry(7), entry(8)]) }).profileTableProblem).toBe('experimental_profile_not_in_experimental_build');
    expect(makeInfo({ maxAcq: 1876172, maxPort: 1876172, table: tableOf([...designEntries([1, 2, 3, 4, 5, 6, 7]), entry(9, { flags: PROFILE_FLAG_EXPERIMENTAL })]) }).profileTableProblem).toBe('unipolar_flag_required_for_u');
    expect(makeInfo({ role: ROLE_UART, table: tableOf([entry(2)]) }).profileTableProblem).toBe('non_id1_profile_on_uart');
    // F/U pre-scan wins on UART even when a non-id1 P2 entry (or malformed F flags) appears earlier.
    // UART 上 F/U 预扫描优先：即使前面有非 id1 P2 条目或 F 自身缺标志，也先报 F_U_not_allowed_on_uart。
    expect(makeInfo({ role: ROLE_UART, table: tableOf([entry(2), entry(8, { flags: 0 })]) }).profileTableProblem).toBe('F_U_not_allowed_on_uart');
    const validBytes = packProfileTable(tableOf(designEntries([1, 2, 3, 4, 5, 6, 7])));
    expect(makeInfo({ tableTlvs: [validBytes, validBytes] }).profileTableProblem).toBe('duplicate_profile_table');
    const uartOk = makeInfo({ role: ROLE_UART, table: tableOf(designEntries([1])) });
    expect(uartOk.profileTableProblem).toBe('');
    expect(canUseProfiles(uartOk)).toBe(true);
    expect(profileEntries(uartOk).map((e) => e.id)).toEqual([1]);
  });

  it('computes design timing, classification, polarity and names for all 9 profiles', () => {
    const expectedStrategy: Record<number, string> = { 1: 'precision', 2: 'precision', 3: 'precision', 4: 'precision', 5: 'precision', 6: 'precision', 7: 'precision', 8: 'high-speed', 9: 'extreme' };
    const modeNames: Record<number, string> = { 2: 'P2', 3: 'F', 4: 'U' };
    for (const p of V.profiles) {
      const e = designEntries([p.id])[0]!;
      const spanMs = p.span_us / 1000;
      const periodMs = 1_000_000 / p.actual_mhz;
      // Group-average sample age at group-end output: spanMs - (n-1) ms for the 2 ms P2 first-tick spacing.
      // 组末输出的组内平均样本年龄：P2 首拍间隔 2ms，N 样本平均偏移 (n-1)ms → spanMs-(n-1)ms。
      const averageLagMs = Math.max(0, p.span_us / 1000 - (p.n > 1 ? p.n - 1 : 0));
      const t = profileTiming(e);
      expect(t.spanMs, 'span ' + p.id).toBeCloseTo(spanMs, 9);
      expect(t.periodMs, 'period ' + p.id).toBeCloseTo(periodMs, 9);
      expect(t.averageLagMs, 'lag ' + p.id).toBeCloseTo(averageLagMs, 9);
      expect(t.firstFrameWaitMs, 'first ' + p.id).toBeCloseTo(spanMs, 9);
      expect(classifyProfile(e), 'strategy ' + p.id).toBe(expectedStrategy[p.id]);
      expect(isExperimentalProfile(e), 'exp ' + p.id).toBe((p.flags & PROFILE_FLAG_EXPERIMENTAL) !== 0);
      expect(isUnipolarProfile(e), 'uni ' + p.id).toBe((p.flags & PROFILE_FLAG_UNIPOLAR) !== 0);
      expect(profileModeName(p.mode), 'mode name ' + p.id).toBe(modeNames[p.mode]);
    }
    expect(profileTiming(designEntries([1])[0]!)).toMatchObject({ spanMs: 63.92, periodMs: 100, averageLagMs: 32.92, firstFrameWaitMs: 63.92 });
    expect(profileTiming(designEntries([4])[0]!)).toMatchObject({ spanMs: 9.92, periodMs: 10, averageLagMs: 5.92, firstFrameWaitMs: 9.92 });
    expect(profileTiming(designEntries([7])[0]!)).toMatchObject({ spanMs: 1.92, periodMs: 2, averageLagMs: 1.92, firstFrameWaitMs: 1.92 });
    expect(profileTiming(designEntries([8])[0]!)).toMatchObject({ spanMs: 0.984, averageLagMs: 0.984, firstFrameWaitMs: 0.984 });
    expect(profileTiming(designEntries([9])[0]!)).toMatchObject({ spanMs: 0.492, averageLagMs: 0.492, firstFrameWaitMs: 0.492 });
    expect(profileTiming(designEntries([8])[0]!).periodMs).toBeCloseTo(1.025, 5);
    expect(profileTiming(designEntries([9])[0]!).periodMs).toBeCloseTo(0.533, 5);
    expect(modeName(MODE_U)).toBe('U');
    expect(modeName(MODE_B)).toBe('B');
    expect(profileModeName(MODE_P2)).toBe('P2');
    expect(profileModeName(MODE_F)).toBe('F');
    expect(profileModeName(MODE_U)).toBe('U');
    expect(strategyMode('precision')).toBe(MODE_P2);
    expect(strategyMode('low-latency')).toBe(MODE_P2);
    expect(strategyMode('high-speed')).toBe(MODE_F);
    expect(strategyMode('extreme')).toBe(MODE_U);
    const expInfo = vectorInfo('info_experimental_usb');
    expect(canUseProfiles(expInfo)).toBe(true);
    expect(profileEntries(expInfo).map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(profileEntries(expInfo).filter(isExperimentalProfile).map((e) => e.id)).toEqual([8, 9]);
    expect(profileEntries(expInfo).filter(isUnipolarProfile).map((e) => e.id)).toEqual([9]);
    expect(effectiveMaxMhz(vectorInfo('info_h743vi_usb_consistent'))).toBe(500000);
    expect(effectiveMaxMhz(vectorInfo('info_h743vi_uart_consistent'))).toBe(10000);
    expect(effectiveMaxMhz(expInfo)).toBe(1876172);
    expect(effectiveMaxMhz(vectorInfo('ceiling_info_usb_cap_100hz'))).toBe(100000);
    expect(effectiveMaxMhz(vectorInfo('ceiling_info_uart_port_5000'))).toBe(5000);
    expect(effectiveMaxMhz(vectorInfo('ceiling_info_experimental_cap_500k'))).toBe(500000);
  });
});

describe('V1.1 framing, codecs, admission helper and long INFO', () => {
  const infoCase = caseById('info_h743vi_usb_consistent');
  const startCase = caseById('start_profile_p2_100hz_x5');
  const statusCase = caseById('profile_status_active_p2_100hz_x5');
  const idleCase = caseById('profile_status_idle');

  it('recognises 0x08/0x09/0x89, handles split/coalesced streams and rejects malformed headers', () => {
    const stream = concatBytes([
      hexToU8(infoCase.responses[0].hex),
      hexToU8(statusCase.responses[0].hex),
      hexToU8(startCase.request.hex),
      hexToU8(idleCase.request.hex)
    ]);
    const frames = new StreamParser(288).feed(stream);
    expect(frames.map((f) => f.kind)).toEqual([T_INFO, T_PROFILE_STATUS, T_START_PROFILE, T_GET_PROFILE_STATUS]);
    expect(parseInfo(frames[0]!).identity?.target).toBe(2);
    expect(parseProfileStatus(frames[1]!)).toMatchObject({ id: 4, n: 5, actualMhz: 100000 });
    expect(parseStartProfilePayload(frames[2]!.payload)).toEqual({ boot: 123, tableVersion: 1, id: 4, reserved: 0, actualMhz: 100000 });
    expect(frames[3]!.payload).toHaveLength(0);
    // One byte at a time across every header/payload boundary. / 逐字节跨块解析。
    const chunked = new StreamParser(288);
    const got: Frame[] = [];
    for (const b of stream) got.push(...chunked.feed(new Uint8Array([b])));
    expect(got.map((f) => frameHex(f))).toEqual(frames.map((f) => frameHex(f)));
    // Split magic 0xA5 / 0x5A across chunks. / 跨块魔数保留。
    const pMagic = new StreamParser(288);
    const ackBytes = hexToU8(startCase.responses[0].hex);
    expect(pMagic.feed(new Uint8Array([0x00, 0xa5]))).toHaveLength(0);
    expect(pMagic.pendingBytes()).toBe(1);
    expect(pMagic.feed(concatBytes([new Uint8Array([0x5a]), ackBytes.slice(2)]))).toHaveLength(1);
    // Wrong fixed lengths for 0x89/0x09/0x08 are dropped as bad headers, then resync on a good frame.
    // 0x89/0x09/0x08 固定长度不符按坏头丢弃并重同步。
    const badStatus = encodeFrame({ kind: T_PROFILE_STATUS, sid: 0, seq: 1, us: 0, payload: new Uint8Array(31) });
    const badGetStatus = encodeFrame({ kind: T_GET_PROFILE_STATUS, sid: 0, seq: 1, us: 0, payload: new Uint8Array([1]) });
    const badStartProfile = encodeFrame({ kind: T_START_PROFILE, sid: 0, seq: 1, us: 0, payload: new Uint8Array(11) });
    const pBad = new StreamParser(288);
    const outBad = pBad.feed(concatBytes([badStatus, badGetStatus, badStartProfile, hexToU8(statusCase.responses[0].hex)]));
    expect(outBad.map((f) => f.kind)).toEqual([T_PROFILE_STATUS]);
    expect(pBad.badHeader).toBeGreaterThanOrEqual(3);
    // Unknown valid frame kinds are counted and dropped by default; 0x21 is not used for V1.1.
    // 未知合法帧默认丢弃计数；V1.1 不使用 0x21。
    const unknown = encodeFrame({ kind: 0x7a, sid: 0, seq: 1, us: 0, payload: new Uint8Array([1, 2, 3]) });
    const pUnknown = new StreamParser(288);
    expect(pUnknown.feed(unknown)).toHaveLength(0);
    expect(pUnknown.unknown).toBe(1);
    const dataCase = caseById('profile_data_p2_100hz_x5');
    expect(new StreamParser(288).feed(hexToU8(dataCase.responses[0].hex))[0]!.kind).toBe(T_DATA);
  });

  it('round-trips pack helpers and rejects malformed V1.1 payloads', () => {
    const info = vectorInfo('info_h743vi_usb_consistent');
    const rawId = info.tlvs.find((t) => t.tag === TLV_IDENTITY)!.value;
    expect(u8ToHex(packIdentity(info.identity!))).toBe(u8ToHex(rawId));
    const rawTable = info.tlvs.find((t) => t.tag === TLV_PROFILES)!.value;
    expect(u8ToHex(packProfileTable(info.profileTable!))).toBe(u8ToHex(rawTable));
    const psFrame = frameOf(statusCase.responses[0].hex);
    const ps = parseProfileStatus(psFrame);
    expect(u8ToHex(packProfileStatusPayload(ps))).toBe(u8ToHex(psFrame.payload));
    expect(parseProfileStatusPayload(packProfileStatusPayload(ps))).toEqual(ps);
    const spFrame = frameOf(startCase.request.hex);
    const sp = parseStartProfilePayload(spFrame.payload);
    expect(sp).toEqual({ boot: 123, tableVersion: 1, id: 4, reserved: 0, actualMhz: 100000 });
    expect(u8ToHex(packStartProfilePayload(sp.boot, sp.tableVersion, sp.id, sp.actualMhz, sp.reserved))).toBe(u8ToHex(spFrame.payload));
    expect(frameHex(buildStartProfile(1, 123, 1, 4, 100000))).toBe(startCase.request.hex);
    expect(frameHex(buildGetProfileStatus(1))).toBe(idleCase.request.hex);
    const ackFrame = frameOf(startCase.responses[0].hex);
    expect(parseAck(ackFrame)).toEqual({ original: 8, result: 0, reserved: 0, mhz: 100000 });
    expect(ackFrame.sid).toBe(9);
    const failFrame = frameOf(caseById('start_profile_bad_table_version').responses[0].hex);
    expect(parseAck(failFrame)).toEqual({ original: 8, result: 6, reserved: 0, mhz: 0 });
    expect(failFrame.sid).toBe(0);
    expect(() => parseStartProfilePayload(new Uint8Array(11))).toThrow();
    expect(() => parseStartProfilePayload(hexToU8('00'))).toThrow();
    expect(() => parseProfileStatusPayload(new Uint8Array(31))).toThrow();
    expect(() => parseProfileStatus({ kind: T_ACK, sid: 0, seq: 0, us: 0, payload: new Uint8Array(32) })).toThrow();
    expect(() => parseProfileStatus({ kind: T_PROFILE_STATUS, sid: 0, seq: 0, us: 0, payload: new Uint8Array(33) })).toThrow();
  });

  it('gates START_PROFILE choices through checkProfileStart', () => {
    const h743 = vectorInfo('info_h743vi_usb_consistent');
    expect(checkProfileStart(h743, { strategy: 'precision', profileId: 4 })).toMatchObject({ ok: true, code: 'ok', entry: { id: 4 } });
    expect(checkProfileStart(h743, { profileId: 1 })).toMatchObject({ ok: true, code: 'ok' });
    expect(checkProfileStart(h743, { strategy: 'precision', profileId: 8 })).toMatchObject({ ok: false, code: 'profile_not_found', entry: null });
    expect(checkProfileStart(h743, { profileId: 99 })).toMatchObject({ ok: false, code: 'profile_not_found' });
    expect(checkProfileStart(h743, { profileId: 1.5 })).toMatchObject({ ok: false, code: 'profile_not_found' });
    expect(checkProfileStart(h743, { profileId: 4, tableVersion: 2 })).toMatchObject({ ok: false, code: 'table_version_mismatch' });
    expect(checkProfileStart(h743, { profileId: 4, tableVersion: 1 })).toMatchObject({ ok: true, code: 'ok' });
    expect(checkProfileStart(h743, { profileId: 4, mhz: 100001 })).toMatchObject({ ok: false, code: 'mhz_mismatch' });
    expect(checkProfileStart(h743, { profileId: 4, mhz: 100000 })).toMatchObject({ ok: true, code: 'ok' });
    expect(checkProfileStart(h743, { strategy: 'low-latency', profileId: 4 })).toMatchObject({ ok: false, code: 'strategy_mismatch' });
    const exp = vectorInfo('info_experimental_usb');
    expect(checkProfileStart(exp, { profileId: 8 })).toMatchObject({ ok: false, code: 'experimental_required' });
    expect(checkProfileStart(exp, { strategy: 'high-speed', profileId: 8, experimentalAck: false })).toMatchObject({ ok: false, code: 'experimental_required' });
    expect(checkProfileStart(exp, { strategy: 'high-speed', profileId: 8, experimentalAck: true })).toMatchObject({ ok: true, code: 'ok', entry: { id: 8 } });
    expect(checkProfileStart(exp, { strategy: 'extreme', profileId: 9, experimentalAck: true })).toMatchObject({ ok: true, code: 'ok', entry: { id: 9 } });
    expect(checkProfileStart(exp, { strategy: 'precision', profileId: 8, experimentalAck: true })).toMatchObject({ ok: false, code: 'strategy_mismatch' });
    expect(checkProfileStart(exp, { strategy: 'high-speed', profileId: 4 })).toMatchObject({ ok: false, code: 'strategy_mismatch' });
    expect(checkProfileStart(vectorInfo('info_unit_unknown'), { profileId: 4 })).toMatchObject({ ok: false, code: 'identity_unverified' });
    expect(checkProfileStart(vectorInfo('info_identity_conflict'), { profileId: 4 })).toMatchObject({ ok: false, code: 'identity_conflict' });
    expect(checkProfileStart(vectorInfo('legacy_info_1_0_2_usb'), { profileId: 4 })).toMatchObject({ ok: false, code: 'profile_unavailable' });
    expect(checkProfileStart(vectorInfo('profile_table_empty_count0'), { profileId: 1 })).toMatchObject({ ok: false, code: 'profile_unavailable' });
    expect(checkProfileStart(vectorInfo('ceiling_info_usb_cap_100hz'), { strategy: 'precision', profileId: 4 })).toMatchObject({ ok: true, code: 'ok' });
    expect(checkProfileStart(vectorInfo('ceiling_info_usb_cap_100hz'), { profileId: 5 })).toMatchObject({ ok: false, code: 'profile_not_found' });
    expect(checkProfileStart(makeInfo({ identity: { ...DEFAULT_IDENTITY, layoutId: 2 } }), { profileId: 4 })).toMatchObject({ ok: false, code: 'layout_unsupported' });
    // Defensive limit check: parser already rejects tables with entries above the effective max.
    // 防御性上限检查：解析器已拒绝超限表，这里手工构造 Info 覆盖 over_limit 分支。
    const manual: Info = { ...h743, maxAcqMhz: 50000, maxPortMhz: 50000 };
    expect(checkProfileStart(manual, { profileId: 7 })).toMatchObject({ ok: false, code: 'over_limit' });
  });

  it('cross-checks 0x89 invalid_points against DATA invalid codes', () => {
    const dataCase = caseById('profile_data_p2_100hz_x5');
    const codes = parseData(frameOf(dataCase.responses[0].hex), { rows: 12, cols: 12, dataLen: 288 } as Info, 9);
    let invalidFromData = 0;
    for (const v of codes) if (v === 0xfffd || v === 0xfffe || v === 0xffff) invalidFromData++;
    expect(invalidFromData).toBe(3);
    expect(caseById('profile_status_after_data').expect.profile_status.invalid_points).toBe(invalidFromData);
    const afterInvalid = caseById('profile_status_after_invalid_codes');
    const slot = afterInvalid.prelude.find((op: any) => op.op === 'slot' && op.valid && op.payload_hex);
    expect(slot).toBeDefined();
    const bytes = hexToU8(slot.payload_hex);
    const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    let invalidFromSlot = 0;
    for (let i = 0; i < bytes.length; i += 2) {
      const v = dv.getUint16(i, true);
      if (v === 0xfffd || v === 0xfffe || v === 0xffff) invalidFromSlot++;
    }
    expect(invalidFromSlot).toBe(6);
    expect(afterInvalid.expect.profile_status.invalid_points).toBe(invalidFromSlot);
    expect(caseById('profile_status_after_discarded_group').expect.profile_status.discarded_groups).toBe(1);
    expect(caseById('profile_status_after_discarded_group').expect.profile_status.invalid_points).toBe(144);
  });

  it('parses long INFO payloads up to 1024 bytes and skips unknown TLVs before/between known tags', () => {
    const info = vectorInfo('info_h743vi_usb_consistent');
    const baseFrame = hexToU8(infoCase.responses[0].hex);
    const basePayload = baseFrame.slice(16, baseFrame.length - 2);
    expect(basePayload).toHaveLength(207);
    const decodeInfoPayload = (payload: Uint8Array): Info => parseInfo(decodeFrame(encodeFrame({ kind: T_INFO, sid: 0, seq: 1, us: 0, payload })));
    const rebuiltPayload = packInfoPayload({
      minor: 1, role: 1, model: MODEL_L1, uid: UID12, boot: 123, rows: 12, cols: 12, fmt: 1, mapId: 1,
      maxAcqMhz: 500000, maxPortMhz: 500000, caps: 7,
      tlvs: [...info.tlvs.slice(0, 4), { tag: 0x7e, value: new Uint8Array([9, 9, 9]) }, ...info.tlvs.slice(4)]
    });
    const withUnknown = decodeInfoPayload(rebuiltPayload);
    expect(withUnknown.tlvs.some((t) => t.tag === 0x7e)).toBe(true);
    expect(withUnknown.identity?.target).toBe(2);
    expect(withUnknown.identity?.observed).toBe(2);
    expect(withUnknown.profileTable?.count).toBe(7);
    expect(withUnknown.profileTableProblem).toBe('');
    const p378 = concatBytes([basePayload, tlvBytes(0x7e, new Uint8Array(169))]);
    expect(p378).toHaveLength(378);
    const i378 = decodeInfoPayload(p378);
    expect(i378.identity?.layoutId).toBe(1);
    expect(i378.profileTable?.count).toBe(7);
    const p1024 = concatBytes([
      basePayload,
      tlvBytes(0x7e, new Uint8Array(255)), tlvBytes(0x7e, new Uint8Array(255)),
      tlvBytes(0x7e, new Uint8Array(255)), tlvBytes(0x7e, new Uint8Array(44))
    ]);
    expect(p1024).toHaveLength(1024);
    expect(decodeInfoPayload(p1024).identity?.target).toBe(2);
    const p1025 = concatBytes([p1024, tlvBytes(0x7e, new Uint8Array(1))]);
    expect(p1025).toHaveLength(1027);
    expect(() => decodeInfoPayload(p1025)).toThrow();
    const overFrame = encodeFrame({ kind: T_INFO, sid: 0, seq: 1, us: 0, payload: p1025 });
    const pOver = new StreamParser(288);
    expect(pOver.feed(overFrame)).toHaveLength(0);
    expect(pOver.badHeader).toBeGreaterThanOrEqual(1);
  });
});
