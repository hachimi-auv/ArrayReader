// Round 8 rework 01 runtime regressions: tampered INFO advert, final pre-send gates, identity contradictions,
// normal F/U confirmation, mode/mHz/table checks, bad/empty tables keeping legacy B/P2, and strict 0x89 consistency.
// 第 8 轮返修 01 运行时回归：篡改 INFO 公告、最终发包门禁、身份矛盾、正常 F/U 确认、模式/mHz/表版本、
// 坏表/空表保留旧 B/P2，以及 0x89 严格一致性校验。
import { afterEach, describe, expect, it } from 'vitest';
import { BoardRuntime, type RuntimeCallbacks } from '../../src/core/runtime/boardRuntime';
import { SimTransport } from '../../src/core/transport/simTransport';
import type { Transport } from '../../src/core/transport/transport';
import { makeL1Legacy102Sim, makeL1V11Sim, type SimBoard } from '../../src/core/sim/simBoard';
import {
  StreamParser, T_GET_PROFILE_STATUS, T_GET_STATUS, T_INFO, T_PROFILE_STATUS, T_START, T_START_PROFILE,
  TLV_PROFILES, decodeFrame, encodeFrame, type Frame
} from '../../src/core/protocol';

const sleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));
async function waitFor(predicate: () => boolean, timeoutMs = 3000, stepMs = 4): Promise<void> {
  const start = performance.now();
  while (performance.now() - start < timeoutMs) {
    if (predicate()) return;
    await sleep(stepMs);
  }
  throw new Error('waitFor timed out after ' + timeoutMs + ' ms');
}

const activeRuntimes: BoardRuntime[] = [];
afterEach(async () => {
  for (const runtime of activeRuntimes.splice(0)) {
    try { await runtime.stop(); } catch { /* best effort */ }
    try { await runtime.disconnect(); } catch { /* best effort */ }
  }
});

interface HarnessOptions { roleOptions?: number[]; callbacks?: RuntimeCallbacks }
function createHarness(board: SimBoard, transport: Transport, options: HarnessOptions = {}) {
  const runtime = new BoardRuntime({
    id: 'rt-' + Math.random().toString(36).slice(2),
    sourceKind: transport.kind,
    transport,
    roleOptions: options.roleOptions ?? [1, 2],
    label: 'test-board',
    callbacks: options.callbacks
  });
  activeRuntimes.push(runtime);
  return { runtime, board };
}

/** Records host TX kinds and lets a test tamper inbound INFO or PROFILE_STATUS frames at the wire boundary. */
/** 记录主机发送帧类型，并可在帧层篡改入站 INFO / PROFILE_STATUS，用于验收探针与 0x89 注入。 */
class InterceptTransport implements Transport {
  readonly kind: 'sim' | 'serial';
  role: number;
  label = 'intercept';
  onData: ((chunk: Uint8Array) => void) | null = null;
  onFatal: ((reason: string) => void) | null = null;
  writes: number[] = [];
  tamperInfo?: (payload: Uint8Array) => Uint8Array;
  tamperProfileStatus?: (frame: Frame) => Frame;
  tamperedInfo = false;
  private parser = new StreamParser(288);
  constructor(readonly inner: Transport) {
    this.kind = inner.kind;
    this.role = inner.role;
    this.parser.dropUnknown = false;
    inner.onData = (chunk) => this.handleInbound(chunk);
    inner.onFatal = (reason) => this.onFatal?.(reason);
  }
  private handleInbound(chunk: Uint8Array): void {
    for (const frame of this.parser.feed(chunk)) {
      let out = frame;
      if (out.kind === T_INFO && this.tamperInfo && !this.tamperedInfo) {
        out = { ...out, payload: this.tamperInfo(out.payload.slice()) };
        this.tamperedInfo = true;
      }
      if (out.kind === T_PROFILE_STATUS && this.tamperProfileStatus) out = this.tamperProfileStatus(out);
      this.onData?.(encodeFrame(out));
    }
  }
  async open(): Promise<void> { await this.inner.open(); }
  async write(bytes: Uint8Array): Promise<void> { this.writes.push(decodeFrame(bytes).kind); await this.inner.write(bytes); }
  poll(): void { this.inner.poll(); }
  async close(): Promise<void> { await this.inner.close(); }
  setRole(role: number): void { this.role = role; this.inner.setRole?.(role); }
  dropNextFrames(count: number): void { this.inner.dropNextFrames?.(count); }
}

/** Rewrite one 0x23 profile entry (id/mode/n/flags/…) inside an INFO payload; all other TLVs/board data stay real. */
function tamperProfileEntry(payload: Uint8Array, targetId: number, mutate: (entry: Uint8Array) => void): Uint8Array {
  const out = payload.slice();
  for (let o = 40; o + 2 <= out.length; o += 2 + out[o + 1]!) {
    if (out[o] !== TLV_PROFILES) continue;
    const count = out[o + 3]!;
    for (let i = 0; i < count; i++) {
      const base = o + 2 + 4 + i * 16;
      if (out[base] === targetId) mutate(out.subarray(base, base + 16));
    }
  }
  return out;
}

interface StatusMutation { sid?: number; boot?: number; tableVersion?: number; id?: number; n?: number; actualMhz?: number }
function mutateProfileStatus(mut: StatusMutation): (frame: Frame) => Frame {
  return (frame) => {
    const payload = frame.payload.slice();
    const dv = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
    if (mut.boot !== undefined) dv.setUint32(0, mut.boot, true);
    if (mut.tableVersion !== undefined) dv.setUint16(4, mut.tableVersion, true);
    if (mut.id !== undefined) payload[6] = mut.id;
    if (mut.n !== undefined) payload[7] = mut.n;
    if (mut.actualMhz !== undefined) dv.setUint32(8, mut.actualMhz, true);
    return { ...frame, payload, sid: mut.sid ?? frame.sid };
  };
}
const countKind = (transport: InterceptTransport, kind: number): number => transport.writes.filter((k) => k === kind).length;

describe('rework 01: original acceptance probe — mislabelled ID9 must never start', () => {
  it('rejects ID9 declared as P2/flags0 before START_PROFILE, leaves no session/data, and keeps legacy B/P2 usable', async () => {
    const board = makeL1V11Sim({ experimental: true, withTemp: false });
    const inner = new SimTransport(board, 1);
    const spy = new InterceptTransport(inner);
    // The original W_runtime.test.ts mutates ID9 to mode=2, flags=0 while keeping ID9, mHz, table version and all other entries.
    spy.tamperInfo = (payload) => tamperProfileEntry(payload, 9, (entry) => { entry[1] = 2; entry[3] = 0; });
    const { runtime } = createHarness(board, spy);
    expect((await runtime.connect()).ok).toBe(true);
    expect(spy.tamperedInfo).toBe(true);
    expect(runtime.info?.profileTableProblem).toBe('id_mode_mismatch');
    expect(runtime.canUseProfiles).toBe(false);
    expect(runtime.state).toBe('idle');
    const writesBefore = spy.writes.length;
    const got = await runtime.start({ mode: 2, direction: 1, requestedMhz: 1876172, single: false, strategy: 'precision', profileId: 9, experimentalAck: false });
    expect(got.ok).toBe(false);
    expect(got.error).toMatchObject({ code: 'profile_unavailable', key: 'error.profileUnavailable', detail: 'id_mode_mismatch' });
    // No 0x08 / 0x07 START frame at all; only read-only handshake frames were already written.
    expect(spy.writes.slice(writesBefore)).toEqual([]);
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(spy.writes).not.toContain(T_START);
    expect(runtime.activeSession).toBeNull();
    expect(runtime.lastSession).toBeNull();
    expect(runtime.state).toBe('idle');
    expect(runtime.getMetrics().framesReceived).toBe(0);
    expect(board.startCount).toBe(0);
    expect(board.snapshot().mode).toBe(0);
    // Bad table disables new commands only; identity and legacy B/P2 remain usable.
    const legacy = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'low-latency' });
    expect(legacy.ok).toBe(true);
    expect(spy.writes).toContain(T_START);
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(runtime.activeSession).toMatchObject({ strategy: 'low-latency', profileId: 0, profileN: 1, mode: 2, polarity: 'bipolar' });
    await runtime.stop();
    expect(runtime.activeSession).toBeNull();
  });

  it('rejects ID4 with N=1 while aggregate flag remains set, with zero 0x08 writes', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const spy = new InterceptTransport(new SimTransport(board, 1));
    spy.tamperInfo = (payload) => tamperProfileEntry(payload, 4, (entry) => { entry[2] = 1; });
    const { runtime } = createHarness(board, spy);
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.info?.profileTableProblem).toBe('aggregate_requires_multiple_n');
    const before = spy.writes.length;
    const got = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(got.ok).toBe(false);
    expect(got.error).toMatchObject({ code: 'profile_unavailable', key: 'error.profileUnavailable', detail: 'aggregate_requires_multiple_n' });
    expect(spy.writes.slice(before)).toEqual([]);
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(runtime.activeSession).toBeNull();
    expect(runtime.getMetrics().framesReceived).toBe(0);
  });
});

describe('rework 01: identity evidence contradictions block all starts but keep STOP/diagnostics', () => {
  it('rejects flash/DEV/REV contradictions even when status=1 and zero evidence as unverified', async () => {
    const variants: Array<{ label: string; board: SimBoard; status: string; key: string }> = [
      { label: 'H743+128KiB', board: makeL1V11Sim({ withTemp: false, flashKiB: 128 }), status: 'identity_conflict', key: 'error.identityConflict' },
      { label: 'H750+2048KiB', board: makeL1V11Sim({ withTemp: false, target: 1, observed: 1, identityStatus: 1, flashKiB: 2048 }), status: 'identity_conflict', key: 'error.identityConflict' },
      { label: 'wrong DEV_ID', board: makeL1V11Sim({ withTemp: false, devId: 0x9999 }), status: 'identity_conflict', key: 'error.identityConflict' },
      { label: 'unsupported REV_ID', board: makeL1V11Sim({ withTemp: false, revId: 0x3003 }), status: 'identity_conflict', key: 'error.identityConflict' },
      { label: 'status=1 with zero evidence', board: makeL1V11Sim({ withTemp: false, identityStatus: 1, flashKiB: 0, devId: 0, revId: 0 }), status: 'identity_unverified', key: 'error.identityUnverified' },
      { label: 'observed unknown', board: makeL1V11Sim({ withTemp: false, observed: 0 }), status: 'identity_unverified', key: 'error.identityUnverified' }
    ];
    for (const v of variants) {
      const spy = new InterceptTransport(new SimTransport(v.board, 1));
      const { runtime } = createHarness(v.board, spy);
      expect((await runtime.connect()).ok, v.label).toBe(true);
      expect(runtime.state, v.label).toBe('rejected');
      expect(runtime.admissionOk, v.label).toBe(false);
      expect(runtime.admissionStatus, v.label).toBe(v.status);
      expect(runtime.canUseProfiles, v.label).toBe(false);
      // A status=1 contradiction keeps the table syntactically valid, but identity still blocks every start.
      expect(runtime.info?.profileTableProblem, v.label).toBe('');
      expect(spy.writes, v.label).not.toContain(T_GET_PROFILE_STATUS);
      const profileStart = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4, experimentalAck: true });
      expect(profileStart.ok, v.label).toBe(false);
      expect(profileStart.error?.key, v.label).toBe(v.key);
      const legacyStart = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'low-latency' });
      expect(legacyStart.ok, v.label).toBe(false);
      expect(legacyStart.error?.key, v.label).toBe(v.key);
      expect(spy.writes, v.label).not.toContain(T_START);
      expect(spy.writes, v.label).not.toContain(T_START_PROFILE);
      expect(runtime.activeSession, v.label).toBeNull();
      expect(runtime.getMetrics().framesReceived, v.label).toBe(0);
      // STOP remains available and the rejected diagnosis stays visible; no session is created.
      expect((await runtime.stop()).ok, v.label).toBe(true);
      expect(runtime.state, v.label).toBe('rejected');
      expect((await runtime.refreshStatus()).ok, v.label).toBe(true);
      expect(spy.writes, v.label).not.toContain(T_START_PROFILE);
      expect(runtime.state, v.label).toBe('rejected');
      await runtime.disconnect();
    }
  });

  it('accepts consistent H743/H750 evidence (including REV 0x1003) and starts precision normally', async () => {
    for (const options of [{}, { target: 1, observed: 1 }, { target: 1, observed: 1, revId: 0x1003 }]) {
      const board = makeL1V11Sim({ withTemp: false, ...options });
      const spy = new InterceptTransport(new SimTransport(board, 1));
      const { runtime } = createHarness(board, spy);
      expect((await runtime.connect()).ok).toBe(true);
      expect(runtime.state).toBe('idle');
      expect(runtime.admissionOk).toBe(true);
      expect(runtime.canUseProfiles).toBe(true);
      const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
      expect(started).toMatchObject({ ok: true, strategy: 'precision', profileId: 4, profileN: 5, actualMhz: 100000 });
      expect(spy.writes).toContain(T_START_PROFILE);
      expect(runtime.activeSession).toMatchObject({ profileId: 4, profileN: 5, actualMhz: 100000, polarity: 'bipolar' });
      await runtime.stop();
      await runtime.disconnect();
    }
  });
});

describe('rework 01: normal F/U confirmation and exact profile requests', () => {
  it('keeps explicit experimental acknowledgement for F/U and records exact ID/N/polarity', async () => {
    const board = makeL1V11Sim({ experimental: true, withTemp: false });
    const spy = new InterceptTransport(new SimTransport(board, 1));
    const { runtime } = createHarness(board, spy);
    expect((await runtime.connect()).ok).toBe(true);
    // F without acknowledgement: rejected before any 0x08.
    const fDenied = await runtime.start({ mode: 3, direction: 1, requestedMhz: 975609, single: false, strategy: 'high-speed', profileId: 8, experimentalAck: false });
    expect(fDenied).toMatchObject({ ok: false, error: { code: 'experimental_required', key: 'error.experimentalRequired' } });
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(runtime.activeSession).toBeNull();
    // F with acknowledgement.
    const f = await runtime.start({ mode: 3, direction: 1, requestedMhz: 975609, single: false, strategy: 'high-speed', profileId: 8, experimentalAck: true });
    expect(f).toMatchObject({ ok: true, strategy: 'high-speed', profileId: 8, profileN: 1, actualMhz: 975609 });
    expect(runtime.activeSession).toMatchObject({ mode: 3, strategy: 'high-speed', profileId: 8, profileN: 1, profileFlags: 2, actualMhz: 975609, spanUs: 984, integNs: 14000, polarity: 'bipolar', tableVersion: 1 });
    expect(spy.writes.filter((k) => k === T_START_PROFILE).length).toBe(1);
    await waitFor(() => runtime.getMetrics().framesReceived >= 2, 2000);
    expect((await runtime.stop()).ok).toBe(true);
    // U without acknowledgement.
    const uDenied = await runtime.start({ mode: 4, direction: 1, requestedMhz: 1876172, single: false, strategy: 'extreme', profileId: 9, experimentalAck: false });
    expect(uDenied).toMatchObject({ ok: false, error: { code: 'experimental_required', key: 'error.experimentalRequired' } });
    expect(spy.writes.filter((k) => k === T_START_PROFILE).length).toBe(1);
    const u = await runtime.start({ mode: 4, direction: 1, requestedMhz: 1876172, single: false, strategy: 'extreme', profileId: 9, experimentalAck: true });
    expect(u).toMatchObject({ ok: true, strategy: 'extreme', profileId: 9, profileN: 1, actualMhz: 1876172 });
    expect(runtime.activeSession).toMatchObject({ mode: 4, strategy: 'extreme', profileId: 9, profileN: 1, profileFlags: 3, actualMhz: 1876172, spanUs: 492, integNs: 14000, polarity: 'unipolar', tableVersion: 1 });
    await waitFor(() => runtime.getMetrics().framesReceived >= 2, 2000);
    expect((await runtime.stop()).ok).toBe(true);
    // ID7 non-aggregate precision remains available without experimental acknowledgement; N=1 is real.
    const p7 = await runtime.start({ mode: 2, direction: 1, requestedMhz: 500000, single: false, strategy: 'precision', profileId: 7 });
    expect(p7).toMatchObject({ ok: true, strategy: 'precision', profileId: 7, profileN: 1, actualMhz: 500000 });
    expect(runtime.activeSession).toMatchObject({ profileId: 7, profileN: 1, profileFlags: 0, polarity: 'bipolar' });
    expect((await runtime.stop()).ok).toBe(true);
    // Running switch: start precision id4 again on the same runtime after F/U/P7.
    const p4 = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(p4).toMatchObject({ ok: true, profileId: 4, profileN: 5, actualMhz: 100000 });
    expect((await runtime.stop()).ok).toBe(true);
  });

  it('rejects mode/mHz/table-version mismatch before sending, never substituting a neighbouring profile', async () => {
    const board = makeL1V11Sim({ experimental: true, withTemp: false });
    const spy = new InterceptTransport(new SimTransport(board, 1));
    const { runtime } = createHarness(board, spy);
    expect((await runtime.connect()).ok).toBe(true);
    const cases: Array<[Parameters<BoardRuntime['start']>[0], string]> = [
      [{ mode: 2, direction: 1, requestedMhz: 10000, single: false, strategy: 'precision', profileId: 4 }, 'mhz_mismatch'],
      [{ mode: 3, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 }, 'mode_mismatch'],
      [{ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4, tableVersion: 2 }, 'table_version_mismatch'],
      [{ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 8 }, 'strategy_mismatch'],
      [{ mode: 3, direction: 1, requestedMhz: 975608, single: false, strategy: 'high-speed', profileId: 8, experimentalAck: true }, 'mhz_mismatch'],
      [{ mode: 4, direction: 1, requestedMhz: 975609, single: false, strategy: 'high-speed', profileId: 8, experimentalAck: true }, 'mode_mismatch']
    ];
    for (const [request, code] of cases) {
      const startWrites = countKind(spy, T_START_PROFILE);
      const legacyWrites = countKind(spy, T_START);
      const got = await runtime.start(request);
      expect(got.ok, code).toBe(false);
      expect(got.error?.code, code).toBe(code);
      expect(countKind(spy, T_START_PROFILE), code).toBe(startWrites);
      expect(countKind(spy, T_START), code).toBe(legacyWrites);
      expect(runtime.state, code).toBe('idle');
      expect(runtime.activeSession, code).toBeNull();
      expect(runtime.lastSession, code).toBeNull();
      expect(runtime.getMetrics().framesReceived, code).toBe(0);
    }
  });
});

describe('rework 01: bad/empty tables keep legacy B/P2 and legacy 1.0.2 stays compatible', () => {
  it('legal empty table disables profiles but allows legacy START', async () => {
    const board = makeL1V11Sim({ withTemp: false, profileIds: [] });
    const spy = new InterceptTransport(new SimTransport(board, 1));
    const { runtime } = createHarness(board, spy);
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.state).toBe('idle');
    expect(runtime.info?.profileTablePresent).toBe(true);
    expect(runtime.info?.profileTableProblem).toBe('');
    expect(runtime.info?.profileTable?.count).toBe(0);
    expect(runtime.canUseProfiles).toBe(false);
    const rejected = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(rejected.ok).toBe(false);
    expect(rejected.error).toMatchObject({ code: 'profile_unavailable', key: 'error.profileUnavailable' });
    expect(spy.writes).not.toContain(T_START_PROFILE);
    const legacy = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'low-latency' });
    expect(legacy.ok).toBe(true);
    expect(runtime.activeSession).toMatchObject({ strategy: 'low-latency', profileId: 0, profileN: 1, polarity: 'bipolar' });
    expect(spy.writes).toContain(T_START);
    await runtime.stop();
  });

  it('legacy 1.0.2 has no profile commands but keeps low-latency START', async () => {
    const board = makeL1Legacy102Sim({ withTemp: false });
    const spy = new InterceptTransport(new SimTransport(board, 1));
    const { runtime } = createHarness(board, spy);
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.state).toBe('idle');
    expect(runtime.info?.identityPresent).toBe(false);
    expect(runtime.info?.profileTablePresent).toBe(false);
    expect(runtime.canUseProfiles).toBe(false);
    const rejected = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(rejected.ok).toBe(false);
    expect(rejected.error).toMatchObject({ code: 'profile_unavailable', key: 'error.profileUnavailable' });
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(spy.writes).not.toContain(T_GET_PROFILE_STATUS);
    const legacy = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'low-latency' });
    expect(legacy.ok).toBe(true);
    expect(runtime.activeSession).toMatchObject({ strategy: 'low-latency', profileId: 0, profileN: 1, actualMhz: 100000, polarity: 'bipolar' });
    await runtime.stop();
  });
});

describe('rework 01: 0x89 PROFILE_STATUS consistency must never silently change semantics', () => {
  it('accepts only the exact local session snapshot; id/N/mHz/table/boot/sid mismatches are rejected wholesale', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const spy = new InterceptTransport(new SimTransport(board, 1));
    const { runtime } = createHarness(board, spy);
    expect((await runtime.connect()).ok).toBe(true);
    const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(started.ok).toBe(true);
    await waitFor(() => runtime.getMetrics().framesReceived >= 2, 2000);
    const sid = runtime.activeSession!.sid;
    // Compare session semantics only: frameCount/lastFrameIndex/droppedFrames legitimately advance with live DATA.
    const semanticSession = (session: NonNullable<typeof runtime.activeSession>) => {
      const { frameCount: _fc, lastFrameIndex: _lfi, droppedFrames: _df, firstFrameMonoMs: _ffm, ...rest } = session;
      return rest;
    };
    const sessionBefore = semanticSession(runtime.activeSession!);
    // Baseline active snapshot is accepted for the local precision session.
    const base = await runtime.requestProfileStatus();
    expect(base.ok).toBe(true);
    expect(base.status).toMatchObject({ boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000 });
    expect(runtime.profileStatusProblem).toBeNull();
    expect(runtime.profileStatusRemote).toBe(false);
    expect(runtime.profileStatus).toEqual(base.status);
    const mutations: Array<[string, StatusMutation, string]> = [
      ['id mismatch', { id: 5 }, 'id 5'],
      ['n mismatch', { n: 4 }, 'n 4'],
      ['mHz mismatch', { actualMhz: 250000 }, 'actual_mhz 250000'],
      ['table version mismatch', { tableVersion: 2 }, 'table_version 2'],
      ['boot mismatch', { boot: 124 }, 'boot 124'],
      ['header sid mismatch', { sid: sid + 1 }, 'header sid'],
      ['header sid zero', { sid: 0 }, 'header sid 0']
    ];
    for (const [label, mutation, detail] of mutations) {
      spy.tamperProfileStatus = mutateProfileStatus(mutation);
      const bad = await runtime.requestProfileStatus();
      expect(bad.ok, label).toBe(false);
      expect(bad.error, label).toMatchObject({ code: 'profile_status_inconsistent', key: 'error.profileStatusMismatch' });
      expect(bad.error?.detail, label).toContain(detail);
      expect(runtime.profileStatus, label).toBeNull();
      expect(runtime.profileStatusProblem, label).toBeTruthy();
      expect(runtime.profileStatusRemote, label).toBe(false);
      // Session semantics and metrics stay untouched; the bad snapshot is not stored anywhere.
      expect(semanticSession(runtime.activeSession!), label).toEqual(sessionBefore);
      expect(runtime.lastSession, label).toBeNull();
      expect(runtime.state, label).toBe('acquiring');
      expect(runtime.getMetrics().framesReceived, label).toBeGreaterThanOrEqual(2);
    }
    spy.tamperProfileStatus = undefined;
    const recovered = await runtime.requestProfileStatus();
    expect(recovered.ok).toBe(true);
    expect(runtime.profileStatusProblem).toBeNull();
    expect(runtime.profileStatusRemote).toBe(false);
    // STOP clears the snapshot; idle 0x89 must be all-zero with header sid 0.
    await runtime.stop();
    expect(runtime.profileStatus).toBeNull();
    const idle = await runtime.requestProfileStatus();
    expect(idle.ok).toBe(true);
    expect(runtime.profileStatus).toMatchObject({ id: 0, n: 0, actualMhz: 0 });
    expect(runtime.profileStatusRemote).toBe(false);
    expect(runtime.profileStatusProblem).toBeNull();
  });

  it('idle rejection/remote-diagnostic rules: bad idle shapes rejected; valid remote shapes flagged remote only', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const spy = new InterceptTransport(new SimTransport(board, 1));
    const { runtime } = createHarness(board, spy);
    expect((await runtime.connect()).ok).toBe(true);
    // Bad idle shapes: all-zero with non-zero sid, or n=0 with mHz>0.
    spy.tamperProfileStatus = mutateProfileStatus({ id: 0, n: 0, actualMhz: 0, sid: 9 });
    const oddIdle = await runtime.requestProfileStatus();
    expect(oddIdle.ok).toBe(false);
    expect(oddIdle.error?.detail).toContain('idle snapshot');
    spy.tamperProfileStatus = mutateProfileStatus({ id: 0, n: 0, actualMhz: 100000, sid: 9 });
    const halfIdle = await runtime.requestProfileStatus();
    expect(halfIdle.ok).toBe(false);
    expect(halfIdle.error?.detail).toContain('n=0');
    expect(runtime.profileStatus).toBeNull();
    // A valid active shape from another owner/port role is a read-only remote diagnostic, never a local session.
    spy.tamperProfileStatus = mutateProfileStatus({ id: 4, n: 5, actualMhz: 100000, sid: 9 });
    const remoteProfile = await runtime.requestProfileStatus();
    expect(remoteProfile.ok).toBe(true);
    expect(runtime.profileStatusRemote).toBe(true);
    expect(runtime.profileStatusProblem).toBeNull();
    expect(runtime.activeSession).toBeNull();
    expect(runtime.state).toBe('idle');
    // Remote single shape (id=0,N=1,mHz=0) and legacy continuous (id=0,N=1,mHz>0) are accepted as remote hints too.
    spy.tamperProfileStatus = mutateProfileStatus({ id: 0, n: 1, actualMhz: 0, sid: 9 });
    const remoteSingle = await runtime.requestProfileStatus();
    expect(remoteSingle.ok).toBe(true);
    expect(runtime.profileStatusRemote).toBe(true);
    expect(runtime.profileStatus).toMatchObject({ id: 0, n: 1, actualMhz: 0 });
    spy.tamperProfileStatus = mutateProfileStatus({ id: 0, n: 1, actualMhz: 100000, sid: 9 });
    const remoteLegacy = await runtime.requestProfileStatus();
    expect(remoteLegacy.ok).toBe(true);
    expect(runtime.profileStatusRemote).toBe(true);
    // Contradictory remote shapes are rejected: aggregate profile with N=1, ID out of range, N=0 active.
    for (const [mutation, detail] of [
      [{ id: 4, n: 1, actualMhz: 100000, sid: 9 }, 'aggregate profile 4'],
      [{ id: 9, n: 2, actualMhz: 1876172, sid: 9 }, 'profile 9'],
      [{ id: 10, n: 1, actualMhz: 100000, sid: 9 }, 'outside 1..9'],
      [{ id: 4, n: 5, actualMhz: 0, sid: 9 }, 'non-positive actual_mhz'],
      [{ id: 4, n: 5, actualMhz: 100000, sid: 0 }, 'header sid 0']
    ] as Array<[StatusMutation, string]>) {
      spy.tamperProfileStatus = mutateProfileStatus(mutation);
      const bad = await runtime.requestProfileStatus();
      expect(bad.ok, detail).toBe(false);
      expect(bad.error?.code, detail).toBe('profile_status_inconsistent');
      expect(bad.error?.detail, detail).toContain(detail);
      expect(runtime.profileStatus, detail).toBeNull();
      expect(runtime.profileStatusRemote, detail).toBe(false);
    }
    spy.tamperProfileStatus = undefined;
  });

  it('F/U and legacy sessions are validated against their own ID/N/mHz shape, then reconnect handshake resets diagnostics', async () => {
    const board = makeL1V11Sim({ experimental: true, withTemp: false });
    const spy = new InterceptTransport(new SimTransport(board, 1));
    const { runtime } = createHarness(board, spy);
    expect((await runtime.connect()).ok).toBe(true);
    // F session: id8,N=1,975609.
    expect((await runtime.start({ mode: 3, direction: 1, requestedMhz: 975609, single: false, strategy: 'high-speed', profileId: 8, experimentalAck: true })).ok).toBe(true);
    await waitFor(() => runtime.getMetrics().framesReceived >= 1, 2000);
    const f = await runtime.requestProfileStatus();
    expect(f.ok).toBe(true);
    expect(f.status).toMatchObject({ id: 8, n: 1, actualMhz: 975609 });
    expect(runtime.profileStatusRemote).toBe(false);
    spy.tamperProfileStatus = mutateProfileStatus({ id: 4, n: 5, actualMhz: 100000 });
    const badF = await runtime.requestProfileStatus();
    expect(badF.ok).toBe(false);
    expect(badF.error?.detail).toContain('id 4');
    expect(runtime.activeSession).toMatchObject({ strategy: 'high-speed', profileId: 8, actualMhz: 975609 });
    spy.tamperProfileStatus = undefined;
    await runtime.stop();
    // Legacy continuous on the same V1.1 board: id=0,N=1,ack mHz; another profile shape is inconsistent.
    expect((await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'low-latency' })).ok).toBe(true);
    await waitFor(() => runtime.getMetrics().framesReceived >= 1, 2000);
    const legacy = await runtime.requestProfileStatus();
    expect(legacy.ok).toBe(true);
    expect(legacy.status).toMatchObject({ id: 0, n: 1, actualMhz: 100000 });
    expect(runtime.profileStatusRemote).toBe(false);
    spy.tamperProfileStatus = mutateProfileStatus({ id: 4 });
    const badLegacy = await runtime.requestProfileStatus();
    expect(badLegacy.ok).toBe(false);
    expect(badLegacy.error?.detail).toContain('legacy session');
    expect(runtime.activeSession).toMatchObject({ strategy: 'low-latency', profileId: 0, profileN: 1, actualMhz: 100000 });
    spy.tamperProfileStatus = undefined;
    await runtime.stop();
    // Reconnect/re-handshake: old diagnostics are cleared; a fresh idle 0x89 is accepted again.
    expect((await runtime.requestProfileStatus()).ok).toBe(true);
    expect(runtime.profileStatus).not.toBeNull();
    await runtime.disconnect();
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.profileStatus).toBeNull();
    expect(runtime.profileStatusProblem).toBeNull();
    expect(runtime.state).toBe('idle');
    const idle = await runtime.requestProfileStatus();
    expect(idle.ok).toBe(true);
    expect(runtime.profileStatus).toMatchObject({ id: 0, n: 0, actualMhz: 0 });
    expect(spy.writes.filter((k) => k === T_GET_PROFILE_STATUS).length).toBeGreaterThanOrEqual(2);
  });
});
