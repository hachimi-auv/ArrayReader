// Runtime V1.1 tests: identity gate, START_PROFILE/0x09 sessions, ACK/timeout/retry, early DATA,
// dual-port arbitration, legacy 1.0.2, background heartbeat, de-throttled UI ticks and chunked serial bytes.
// 运行时 V1.1 单测：身份门禁、0x08/0x09 会话、ACK/超时/重试、earlyData、双口、旧 1.0.2、后台心跳、去节流与跨块串口。
import { afterEach, describe, expect, it } from 'vitest';
import {
  BoardRuntime, type RuntimeCallbacks
} from '../../src/core/runtime/boardRuntime';
import { SimTransport } from '../../src/core/transport/simTransport';
import { SerialTransport, type SerialPortLike } from '../../src/core/transport/serialTransport';
import type { Transport } from '../../src/core/transport/transport';
import { makeL1Legacy102Sim, makeL1Sim, makeL1V11Sim, type SimBoard } from '../../src/core/sim/simBoard';
import {
  StreamParser, T_DATA, T_GET_PROFILE_STATUS, T_GET_STATUS, T_GET_TEMP, T_START, T_START_PROFILE,
  T_STOP, buildAck, buildStop, decodeFrame, encodeFrame, type Frame
} from '../../src/core/protocol';
import { FakeSerialPort, fakeSerialSnapshot, requestFakeSerialPort } from '../../src/core/serial/fakeSerial';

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

function track(runtime: BoardRuntime): BoardRuntime {
  activeRuntimes.push(runtime);
  return runtime;
}

afterEach(async () => {
  for (const runtime of activeRuntimes.splice(0)) {
    try {
      await runtime.disconnect();
    } catch {
      // best-effort cleanup
    }
  }
});

interface HarnessOptions {
  role?: number;
  roleOptions?: number[];
  callbacks?: RuntimeCallbacks;
  drawFpsProvider?: () => number;
  transport?: Transport;
}

function createHarness(board: SimBoard, options: HarnessOptions = {}) {
  const transport = options.transport ?? new SimTransport(board, options.role ?? 1);
  const runtime = track(new BoardRuntime({
    id: 'rt-' + Math.random().toString(36).slice(2),
    sourceKind: transport.kind,
    transport,
    roleOptions: options.roleOptions ?? [1, 2],
    label: 'test-board',
    drawFpsProvider: options.drawFpsProvider,
    callbacks: options.callbacks
  }));
  return { runtime, transport, board };
}

/** Records host TX frame kinds while forwarding to a real SimTransport. / 记录主机发送帧类型并转发。 */
class SpyTransport implements Transport {
  readonly kind: 'sim' | 'serial';
  role: number;
  label = 'spy';
  onData: ((chunk: Uint8Array) => void) | null = null;
  onFatal: ((reason: string) => void) | null = null;
  writes: number[] = [];
  constructor(readonly inner: Transport) {
    this.kind = inner.kind;
    this.role = inner.role;
    inner.onData = (chunk) => this.onData?.(chunk);
    inner.onFatal = (reason) => this.onFatal?.(reason);
  }
  async open(): Promise<void> { await this.inner.open(); }
  async write(bytes: Uint8Array): Promise<void> {
    this.writes.push(decodeFrame(bytes).kind);
    await this.inner.write(bytes);
  }
  poll(): void { this.inner.poll(); }
  async close(): Promise<void> { await this.inner.close(); }
  setRole(role: number): void { this.role = role; this.inner.setRole?.(role); }
  dropNextFrames(count: number): void { this.inner.dropNextFrames?.(count); }
}

/** Deterministic external-clock SimTransport; absorbs extra time on each write to emit DATA in the same chunk as ACK. */
/** 外部时钟传输：每次写入推进固定时间，可在 START ACK 同包内产生 DATA（验证 earlyData）。 */
class ExternalClockSimTransport implements Transport {
  readonly kind = 'sim' as const;
  role: number;
  label = 'external-clock';
  onData: ((chunk: Uint8Array) => void) | null = null;
  onFatal: ((reason: string) => void) | null = null;
  private portIndex: number;
  private nowUs = 2_000_000;
  constructor(readonly board: SimBoard, role = 1, private readonly absorbUs = 20_000) {
    const idx = board.portIndexFor(role);
    if (idx === null) throw new Error('no sim port for role ' + role);
    this.role = role;
    this.portIndex = idx;
  }
  async open(): Promise<void> {}
  setRole(role: number): void {
    const idx = this.board.portIndexFor(role);
    if (idx === null) throw new Error('no sim port for role ' + role);
    this.role = role;
    this.portIndex = idx;
  }
  private emit(): void {
    const out = this.board.takeOutput(this.portIndex);
    if (out.length > 0) this.onData?.(out);
  }
  async write(bytes: Uint8Array): Promise<void> {
    this.board.feed(this.portIndex, bytes, this.nowUs);
    this.nowUs += this.absorbUs;
    this.board.poll(this.nowUs);
    this.emit();
  }
  poll(): void {
    this.board.poll(this.nowUs);
    this.emit();
  }
  async close(): Promise<void> {}
}

type StartFaultMode = 'forward' | 'ack-result' | 'silent' | 'drop-first-ack';

/** Rewrites/suppresses the START_PROFILE ACK to exercise timeout, retry and ACK error mapping. */
/** 改写/吞掉 START_PROFILE ACK，验证超时重试、错误映射与 ACK 校验。 */
class StartProfileFaultTransport implements Transport {
  readonly kind: 'sim' | 'serial';
  role: number;
  label = 'start-fault';
  onData: ((chunk: Uint8Array) => void) | null = null;
  onFatal: ((reason: string) => void) | null = null;
  startProfileWrites = 0;
  mode: StartFaultMode = 'forward';
  result = 0;
  ackMhz = 0;
  ackSid = 0;
  private swallowNext = false;
  constructor(readonly inner: Transport) {
    this.kind = inner.kind;
    this.role = inner.role;
    inner.onData = (chunk) => {
      if (this.swallowNext) {
        this.swallowNext = false;
        return;
      }
      this.onData?.(chunk);
    };
    inner.onFatal = (reason) => this.onFatal?.(reason);
  }
  async open(): Promise<void> { await this.inner.open(); }
  async write(bytes: Uint8Array): Promise<void> {
    const frame = decodeFrame(bytes);
    if (frame.kind === T_START_PROFILE && this.mode !== 'forward') {
      this.startProfileWrites++;
      if (this.mode === 'silent') return;
      if (this.mode === 'ack-result') {
        const ack = buildAck(frame.seq, this.ackSid, T_START_PROFILE, this.result, this.ackMhz);
        this.onData?.(encodeFrame(ack));
        return;
      }
      if (this.mode === 'drop-first-ack' && this.startProfileWrites === 1) this.swallowNext = true;
    }
    await this.inner.write(bytes);
  }
  poll(): void { this.inner.poll(); }
  async close(): Promise<void> { await this.inner.close(); }
  setRole(role: number): void { this.role = role; this.inner.setRole?.(role); }
  dropNextFrames(count: number): void { this.inner.dropNextFrames?.(count); }
}

/** Swallows selected request kinds (e.g. 0x09) while letting others through. / 吞掉指定请求类型。 */
class DropKindsTransport implements Transport {
  readonly kind: 'sim' | 'serial';
  role: number;
  label = 'drop-kinds';
  onData: ((chunk: Uint8Array) => void) | null = null;
  onFatal: ((reason: string) => void) | null = null;
  writes: number[] = [];
  blocked: number[] = [];
  constructor(readonly inner: Transport) {
    this.kind = inner.kind;
    this.role = inner.role;
    inner.onData = (chunk) => this.onData?.(chunk);
    inner.onFatal = (reason) => this.onFatal?.(reason);
  }
  async open(): Promise<void> { await this.inner.open(); }
  async write(bytes: Uint8Array): Promise<void> {
    const kind = decodeFrame(bytes).kind;
    this.writes.push(kind);
    if (this.blocked.includes(kind)) return;
    await this.inner.write(bytes);
  }
  poll(): void { this.inner.poll(); }
  async close(): Promise<void> { await this.inner.close(); }
  setRole(role: number): void { this.role = role; this.inner.setRole?.(role); }
  dropNextFrames(count: number): void { this.inner.dropNextFrames?.(count); }
}

/** SerialPortLike over SimBoard that splits every read into tiny fragments (cross-chunk headers/lengths/CRCs). */
/** 串口替身：每个应答按 fragment 字节切片（跨块帧头/长度/CRC），并可切换为整块粘包。 */
class FragmentingSerialPort implements SerialPortLike {
  readable: ReadableStream<Uint8Array> | null = null;
  writable: WritableStream<Uint8Array> | null = null;
  fragment = 5;
  enqueuedChunks = 0;
  private controller: ReadableStreamDefaultController<Uint8Array> | null = null;
  private timer: ReturnType<typeof setInterval> | null = null;
  private portIndex: number;
  constructor(private readonly board: SimBoard, role = 1, fragment = 5) {
    const idx = board.portIndexFor(role);
    if (idx === null) throw new Error('no sim port for role ' + role);
    this.portIndex = idx;
    this.fragment = fragment;
  }
  async open(): Promise<void> {
    this.readable = new ReadableStream<Uint8Array>({
      start: (controller) => { this.controller = controller; },
      cancel: () => { this.stopTimer(); }
    });
    this.writable = new WritableStream<Uint8Array>({
      write: (chunk) => {
        this.board.feed(this.portIndex, chunk);
        this.emit();
      }
    });
    this.stopTimer();
    this.timer = setInterval(() => {
      this.board.poll();
      this.emit();
    }, 2);
  }
  private emit(): void {
    const out = this.board.takeOutput(this.portIndex);
    if (out.length === 0 || !this.controller) return;
    const step = Math.max(1, Math.floor(this.fragment));
    for (let offset = 0; offset < out.length; offset += step) {
      this.controller.enqueue(out.slice(offset, Math.min(out.length, offset + step)));
      this.enqueuedChunks++;
    }
  }
  private stopTimer(): void {
    if (this.timer !== null) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }
  async close(): Promise<void> {
    this.stopTimer();
    try {
      this.controller?.close();
    } catch {
      // already closed
    }
    this.controller = null;
    this.readable = null;
    this.writable = null;
  }
  getInfo(): { usbVendorId: number; usbProductId: number } {
    return { usbVendorId: 0x0483, usbProductId: 0x5740 };
  }
}

function dataFrameBytes(sid: number, seq: number): Uint8Array {
  const frame: Frame = { kind: T_DATA, sid, seq, us: 1000, payload: new Uint8Array(12 * 12 * 2) };
  return encodeFrame(frame);
}

const PROTOCOL_START: Frame = { kind: T_START, sid: 0, seq: 1, us: 0, payload: new Uint8Array(12) };

describe('BoardRuntime V1.1 handshake and identity gate', () => {
  it('H743 handshake exposes identity, 7-profile table and gate; disconnect clears state', async () => {
    const board = makeL1V11Sim();
    const { runtime } = createHarness(board);
    expect(await runtime.connect()).toMatchObject({ ok: true });
    expect(runtime.state).toBe('idle');
    expect(runtime.admissionOk).toBe(true);
    expect(runtime.admissionStatus).toBe('ok');
    expect(runtime.canUseProfiles).toBe(true);
    expect(runtime.getIdentityGate()).toEqual({ code: 'ok', canStart: true, canUseProfiles: true, legacy: false });
    const info = runtime.info!;
    expect(info.firmwareVersion).toBe('1.1.0');
    expect(info.identity).toMatchObject({ format: 1, target: 2, observed: 2, status: 1, flashKiB: 2048, devId: 0x0450, revId: 0x2003, layoutId: 1 });
    expect(info.identityPresent).toBe(true);
    expect(info.profileTableProblem).toBe('');
    expect(info.profileTable).toMatchObject({ format: 1, count: 7, version: 1 });
    expect(info.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    expect(runtime.profileStatus).toBeNull();
    const metrics = runtime.getMetrics();
    expect(metrics.framesReceived).toBe(0);
    expect(metrics.drawFps).toBe(0);
    expect(metrics.peerBoot).toBe(123);
    expect(metrics.badCrc).toBe(0);
    expect(metrics.badHeader).toBe(0);
    expect(metrics.parserUnknown).toBe(0);
    await runtime.disconnect();
    expect(runtime.state).toBe('disconnected');
    expect(runtime.info).toBeNull();
    expect(runtime.canUseProfiles).toBe(false);
    expect(runtime.profileStatus).toBeNull();
  });

  it('H750 identity reports target/observed 1 with 128 KiB flash', async () => {
    const board = makeL1V11Sim({ target: 1, observed: 1, identityStatus: 1, flashKiB: 128 });
    const { runtime } = createHarness(board);
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.state).toBe('idle');
    expect(runtime.info!.identity).toMatchObject({ target: 1, observed: 1, status: 1, flashKiB: 128, layoutId: 1 });
    expect(runtime.canUseProfiles).toBe(true);
    expect(runtime.info!.profileTable!.count).toBe(7);
  });
});

describe('BoardRuntime START_PROFILE sessions and PROFILE_STATUS', () => {
  it('precision id4: full profile session, full-rate onFrame, 0x09 while active and after stop, then reconnect', async () => {
    const board = makeL1V11Sim();
    const frames: Array<{ index: number; seq: number; sid: number; profileId: number; profileN: number; polarity: string }> = [];
    const { runtime } = createHarness(board, {
      callbacks: {
        onFrame: (frame, meta) => frames.push({
          index: frame.index, seq: frame.seq, sid: meta.session.sid,
          profileId: meta.session.profileId, profileN: meta.session.profileN, polarity: meta.session.polarity
        })
      }
    });
    expect((await runtime.connect()).ok).toBe(true);
    const gate = runtime.getIdentityGate()!;
    expect(gate.canUseProfiles).toBe(true);
    const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(started).toMatchObject({ ok: true, sid: 9, ackMhz: 100000, strategy: 'precision', profileId: 4, profileN: 5, actualMhz: 100000 });
    expect(runtime.state).toBe('acquiring');
    const session = runtime.activeSession!;
    expect(session).toMatchObject({
      sid: 9, mode: 2, direction: 1, requestedMhz: 100000, ackMhz: 100000, single: false,
      boot: 123, role: 1, protocolMinor: 1,
      strategy: 'precision', profileId: 4, profileN: 5, profileFlags: 4, tableVersion: 1,
      spanUs: 9920, integNs: 51000, actualMhz: 100000, polarity: 'bipolar',
      target: 2, observed: 2, identityStatus: 1, layoutId: 1, firmwareVersion: '1.1.0'
    });
    expect(board.snapshot()).toMatchObject({ state: 'continuous', ownerRole: 1, sid: 9, profileId: 4, profileN: 5, profileFlags: 4, tableVersion: 1 });
    // A second START while acquiring is rejected without sending another frame.
    const second = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(second).toMatchObject({ ok: false, error: { code: 'bad_state', key: 'error.unsupportedCommand' } });
    await waitFor(() => frames.length >= 3, 2000);
    expect(frames.slice(0, 3).map((f) => f.seq)).toEqual([0, 1, 2]);
    expect(frames.every((f) => f.sid === 9 && f.profileId === 4 && f.profileN === 5 && f.polarity === 'bipolar')).toBe(true);
    expect(frames.slice(0, 3).map((f) => f.index)).toEqual([0, 1, 2]);
    const metrics = runtime.getMetrics();
    expect(metrics.framesReceived).toBe(frames.length);
    expect(metrics.droppedFrames).toBe(0);
    expect(metrics.lateDuplicates).toBe(0);
    expect(metrics.invalidFrames).toBe(0);
    expect(metrics.effectiveFps).toBeGreaterThan(0);
    expect(board.startCount).toBe(1);
    expect(runtime.getRecentFrames().length).toBeGreaterThanOrEqual(3);
    // 0x09 -> 0x89 read-only diagnostics while acquiring; the lease timestamp must not be renewed by 0x09.
    const leaseBefore = board.lastPingUs;
    const probe = await runtime.requestProfileStatus();
    expect(probe.ok).toBe(true);
    expect(probe.status).toMatchObject({ boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000 });
    expect(probe.status!.matricesTotal).toBeGreaterThanOrEqual(10);
    expect(probe.status!.invalidPoints).toBe(0);
    expect(runtime.profileStatus).toEqual(probe.status);
    expect(board.lastPingUs).toBe(leaseBefore);
    expect(board.snapshot()).toMatchObject({ state: 'continuous', sid: 9, profileId: 4 });
    // Losing a few frames is reflected as sequence gaps while old sid data is ignored.
    const framesBefore = frames.length;
    runtime.transport.onData?.(dataFrameBytes(0x77, 100));
    expect(runtime.getMetrics().lateDuplicates).toBe(1);
    expect(frames.length).toBe(framesBefore);
    // Stop clears the active session but keeps profile data in lastSession; 0x89 afterwards reports idle + retained counters.
    const totalBeforeStop = (await runtime.requestProfileStatus()).status!.matricesTotal;
    const stopped = await runtime.stop();
    expect(stopped.ok).toBe(true);
    expect(runtime.state).toBe('idle');
    expect(runtime.activeSession).toBeNull();
    expect(runtime.profileStatus).toBeNull();
    expect(runtime.lastSession).toMatchObject({ sid: 9, strategy: 'precision', profileId: 4, profileN: 5, actualMhz: 100000, endReason: 'host_stop' });
    expect(board.snapshot()).toMatchObject({ state: 'idle', sid: 0, profileId: 0 });
    const idleStatus = await runtime.requestProfileStatus();
    expect(idleStatus.ok).toBe(true);
    expect(idleStatus.status).toMatchObject({ boot: 123, tableVersion: 1, id: 0, n: 0, actualMhz: 0 });
    expect(idleStatus.status!.matricesTotal).toBeGreaterThanOrEqual(totalBeforeStop);
    await sleep(80);
    expect(board.startCount).toBe(1);
    expect(runtime.state).toBe('idle');
    // disconnect -> reconnect on the same runtime works with a fresh handshake.
    await runtime.disconnect();
    expect(runtime.state).toBe('disconnected');
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.state).toBe('idle');
    const restarted = await runtime.start({ mode: 2, direction: 1, requestedMhz: 250000, single: false, strategy: 'precision', profileId: 6 });
    expect(restarted).toMatchObject({ ok: true, strategy: 'precision', profileId: 6, profileN: 2, actualMhz: 250000 });
    expect(runtime.activeSession).toMatchObject({ profileId: 6, profileN: 2, spanUs: 3920, profileFlags: 4 });
    await waitFor(() => frames.some((f) => f.profileId === 6), 2000);
    // Data carrying the previous session's sid is discarded, never merged into the new session.
    const framesBeforeOldSid = frames.length;
    const oldSidLate = runtime.getMetrics().lateDuplicates;
    runtime.transport.onData?.(dataFrameBytes(9, 2));
    expect(runtime.getMetrics().lateDuplicates).toBe(oldSidLate + 1);
    expect(frames.length).toBe(framesBeforeOldSid);
    expect(runtime.activeSession).toMatchObject({ sid: 10, profileId: 6 });
    expect((await runtime.stop()).ok).toBe(true);
  });

  it('experimental F/U require explicit acknowledgement, report polarity and remain USB-only', async () => {
    const board = makeL1V11Sim({ experimental: true });
    const spy = new SpyTransport(new SimTransport(board, 1));
    const frames: Array<{ seq: number; profileN: number; polarity: string; profileId: number }> = [];
    const { runtime } = createHarness(board, {
      transport: spy,
      callbacks: { onFrame: (frame, meta) => frames.push({ seq: frame.seq, profileN: meta.session.profileN, polarity: meta.session.polarity, profileId: meta.session.profileId }) }
    });
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.info!.profileTable!.entries.map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    // Without acknowledgement the new command must not be sent.
    const fDenied = await runtime.start({ mode: 3, direction: 1, requestedMhz: 975609, single: false, strategy: 'high-speed', profileId: 8 });
    expect(fDenied).toMatchObject({ ok: false, error: { code: 'experimental_required', key: 'error.experimentalRequired' } });
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(board.startCount).toBe(0);
    expect(runtime.state).toBe('idle');
    // F: 975.609 Hz x1, bipolar, experimental flag.
    const fStarted = await runtime.start({ mode: 3, direction: 1, requestedMhz: 975609, single: false, strategy: 'high-speed', profileId: 8, experimentalAck: true });
    expect(fStarted).toMatchObject({ ok: true, strategy: 'high-speed', profileId: 8, profileN: 1, actualMhz: 975609 });
    expect(runtime.activeSession).toMatchObject({
      mode: 3, profileId: 8, profileN: 1, profileFlags: 2, polarity: 'bipolar', spanUs: 984, integNs: 14000, actualMhz: 975609, tableVersion: 1
    });
    await waitFor(() => frames.length >= 5, 2000);
    expect(frames.every((f) => f.profileId === 8 && f.profileN === 1 && f.polarity === 'bipolar')).toBe(true);
    expect(frames.slice(0, 5).map((f) => f.seq)).toEqual([0, 1, 2, 3, 4]);
    expect((await runtime.stop()).ok).toBe(true);
    // U: 1876.172 Hz x1, unipolar, experimental+unipolar flags.
    const uStarted = await runtime.start({ mode: 4, direction: 1, requestedMhz: 1876172, single: false, strategy: 'extreme', profileId: 9, experimentalAck: true });
    expect(uStarted).toMatchObject({ ok: true, strategy: 'extreme', profileId: 9, profileN: 1, actualMhz: 1876172 });
    expect(runtime.activeSession).toMatchObject({
      mode: 4, profileId: 9, profileN: 1, profileFlags: 3, polarity: 'unipolar', spanUs: 492, integNs: 14000, actualMhz: 1876172
    });
    await waitFor(() => frames.some((f) => f.profileId === 9), 2000);
    expect(frames.filter((f) => f.profileId === 9).every((f) => f.polarity === 'unipolar' && f.profileN === 1)).toBe(true);
    expect((await runtime.stop()).ok).toBe(true);
    // Official (non-experimental) firmware does not announce F/U at all.
    const official = makeL1V11Sim();
    const officialSpy = new SpyTransport(new SimTransport(official, 1));
    const h = createHarness(official, { transport: officialSpy });
    expect((await h.runtime.connect()).ok).toBe(true);
    expect(official.profileEntriesForRole(1).map((e) => e.id)).toEqual([1, 2, 3, 4, 5, 6, 7]);
    const fUnavailable = await h.runtime.start({ mode: 3, direction: 1, requestedMhz: 975609, single: false, strategy: 'high-speed', profileId: 8, experimentalAck: true });
    expect(fUnavailable).toMatchObject({ ok: false, error: { key: 'error.profileUnavailable' } });
    expect(officialSpy.writes).not.toContain(T_START_PROFILE);
  });

  it('UART announces only id1 (10 Hz x32); F/U and USB-only ids are refused locally without frames', async () => {
    const board = makeL1V11Sim({ experimental: true });
    const spy = new SpyTransport(new SimTransport(board, 2));
    const frames: number[] = [];
    const { runtime } = createHarness(board, { transport: spy, callbacks: { onFrame: (frame) => frames.push(frame.seq) } });
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.info!.role).toBe(2);
    expect(runtime.info!.profileTable!.entries.map((e) => e.id)).toEqual([1]);
    expect(runtime.canUseProfiles).toBe(true);
    const before = spy.writes.filter((k) => k === T_START_PROFILE).length;
    const usbOnly = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(usbOnly).toMatchObject({ ok: false, error: { key: 'error.profileUnavailable' } });
    const fUart = await runtime.start({ mode: 3, direction: 1, requestedMhz: 975609, single: false, strategy: 'high-speed', profileId: 8, experimentalAck: true });
    expect(fUart).toMatchObject({ ok: false, error: { key: 'error.profileUnavailable' } });
    expect(spy.writes.filter((k) => k === T_START_PROFILE).length).toBe(before);
    expect(board.startCount).toBe(0);
    const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 10000, single: false, strategy: 'precision', profileId: 1 });
    expect(started).toMatchObject({ ok: true, profileId: 1, profileN: 32, actualMhz: 10000 });
    expect(runtime.activeSession).toMatchObject({ mode: 2, profileN: 32, spanUs: 63920, polarity: 'bipolar', role: 2 });
    await waitFor(() => frames.length >= 1, 1000);
    expect(frames[0]).toBe(0);
    expect((await runtime.stop()).ok).toBe(true);
  });

  it('requestProfileStatus refuses when unavailable; timeout maps to error.timeout and recovery works', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const drop = new DropKindsTransport(new SimTransport(board, 1));
    const { runtime } = createHarness(board, { transport: drop });
    expect((await runtime.connect()).ok).toBe(true);
    drop.blocked = [T_GET_PROFILE_STATUS];
    const timedOut = await runtime.requestProfileStatus();
    expect(timedOut.ok).toBe(false);
    expect(timedOut.error).toMatchObject({ code: 'profile_status_timeout', key: 'error.timeout' });
    expect(drop.writes.filter((k) => k === T_GET_PROFILE_STATUS).length).toBe(2);
    expect(runtime.profileStatus).toBeNull();
    expect(runtime.state).toBe('idle');
    expect(board.startCount).toBe(0);
    drop.blocked = [];
    const ok = await runtime.requestProfileStatus();
    expect(ok.ok).toBe(true);
    expect(ok.status).toMatchObject({ boot: 123, tableVersion: 1, id: 0, n: 0, actualMhz: 0, matricesTotal: 0 });
    expect(runtime.profileStatus).toEqual(ok.status);
  });
});

describe('BoardRuntime local START_PROFILE validation and ACK mapping', () => {
  it('rejects unknown ids, strategy mismatch and stale table version before sending', async () => {
    const board = makeL1V11Sim();
    const spy = new SpyTransport(new SimTransport(board, 1));
    const { runtime } = createHarness(board, { transport: spy });
    expect((await runtime.connect()).ok).toBe(true);
    const cases: Array<[Parameters<BoardRuntime['start']>[0], string]> = [
      [{ mode: 2, direction: 1, requestedMhz: 975609, single: false, strategy: 'precision', profileId: 8 }, 'profile_not_found'],
      [{ mode: 3, direction: 1, requestedMhz: 100000, single: false, strategy: 'high-speed', profileId: 4, experimentalAck: true }, 'strategy_mismatch'],
      [{ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4, tableVersion: 2 }, 'table_version_mismatch'],
      [{ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 0 }, 'profile_not_found']
    ];
    for (const [request, code] of cases) {
      const res = await runtime.start(request);
      expect(res.ok).toBe(false);
      expect(res.error).toMatchObject({ code, key: 'error.profileUnavailable' });
      expect(runtime.state).toBe('idle');
    }
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(board.startCount).toBe(0);
    // Omitting profileId selects the lowest announced id for the strategy (precision -> id 1).
    const defaultPrecision = await runtime.start({ mode: 2, direction: 1, requestedMhz: 10000, single: false, strategy: 'precision' });
    expect(defaultPrecision).toMatchObject({ ok: true, profileId: 1, profileN: 32, strategy: 'precision' });
    expect(spy.writes.filter((k) => k === T_START_PROFILE).length).toBe(1);
    expect((await runtime.stop()).ok).toBe(true);
  });

  it('maps ACK RATE_LIMIT/UNSUPPORTED/NOT_READY/BAD_ARGUMENT/FAULT/BUSY/BAD_SESSION and rejects sid/mHz mismatch', async () => {
    const expected: Array<[number, { code: string; key: string }]> = [
      [1, { code: 'ack_busy', key: 'error.ackBusy' }],
      [2, { code: 'ack_bad_session', key: 'error.ackBadSession' }],
      [3, { code: 'ack_rate_limit', key: 'error.ackRateLimit' }],
      [4, { code: 'ack_unsupported', key: 'error.ackUnsupported' }],
      [5, { code: 'ack_not_ready', key: 'error.ackNotReady' }],
      [6, { code: 'ack_bad_argument', key: 'error.ackBadArg' }],
      [7, { code: 'ack_fault', key: 'error.ackFault' }]
    ];
    for (const [result, error] of expected) {
      const board = makeL1V11Sim({ withTemp: false });
      const fault = new StartProfileFaultTransport(new SimTransport(board, 1));
      fault.mode = 'ack-result';
      fault.result = result;
      const { runtime } = createHarness(board, { transport: fault });
      expect((await runtime.connect()).ok).toBe(true);
      const res = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
      expect(res.ok).toBe(false);
      expect(res.error).toMatchObject(error);
      expect(runtime.state).toBe('idle');
      expect(runtime.activeSession).toBeNull();
      expect(runtime.lastError).toMatchObject(error);
      expect(board.startCount).toBe(0);
      expect(fault.startProfileWrites).toBe(1);
    }
    // OK ACK with a silently substituted mHz, or with sid=0, must never commit a session.
    for (const bad of [{ sid: 9, mhz: 500000 }, { sid: 0, mhz: 100000 }, { sid: 9, mhz: 0 }]) {
      const board = makeL1V11Sim({ withTemp: false });
      const fault = new StartProfileFaultTransport(new SimTransport(board, 1));
      fault.mode = 'ack-result';
      fault.result = 0;
      fault.ackSid = bad.sid;
      fault.ackMhz = bad.mhz;
      const { runtime } = createHarness(board, { transport: fault });
      expect((await runtime.connect()).ok).toBe(true);
      const res = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
      expect(res.ok).toBe(false);
      expect(res.error).toMatchObject({ code: 'start_ack_invalid', key: 'error.ackBadArg' });
      expect(runtime.state).toBe('idle');
      expect(runtime.activeSession).toBeNull();
      expect(runtime.lastSession).toBeNull();
    }
  });

  it('retries on lost ACK (same seq dedupe) and times out with error.startTimeout', async () => {
    // A) First ACK is dropped; retry replays the deduped ACK, early DATA is preserved without gaps.
    const board = makeL1V11Sim({ withTemp: false });
    const fault = new StartProfileFaultTransport(new SimTransport(board, 1));
    fault.mode = 'drop-first-ack';
    const frames: number[] = [];
    const { runtime } = createHarness(board, { transport: fault, callbacks: { onFrame: (frame) => frames.push(frame.seq) } });
    expect((await runtime.connect()).ok).toBe(true);
    const retried = await runtime.start({ mode: 2, direction: 1, requestedMhz: 10000, single: false, strategy: 'precision', profileId: 1 });
    expect(retried).toMatchObject({ ok: true, sid: 9, profileId: 1, profileN: 32, actualMhz: 10000 });
    expect(fault.startProfileWrites).toBe(2);
    expect(board.startCount).toBe(1);
    await waitFor(() => frames.length >= 4, 1500);
    expect(frames.slice(0, 4)).toEqual([0, 1, 2, 3]);
    expect(runtime.getMetrics().droppedFrames).toBe(0);
    expect(runtime.getMetrics().lateDuplicates).toBe(0);
    expect((await runtime.stop()).ok).toBe(true);
    // B) No ACK at all: 3 attempts, timeout, no session, explicit error key; a later start succeeds.
    const board2 = makeL1V11Sim({ withTemp: false });
    const fault2 = new StartProfileFaultTransport(new SimTransport(board2, 1));
    fault2.mode = 'silent';
    const h2 = createHarness(board2, { transport: fault2 });
    expect((await h2.runtime.connect()).ok).toBe(true);
    const pendingStart = h2.runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    await sleep(40);
    // Read-only 0x09 must not race a pending START_PROFILE: busy refusal without sending 0x09.
    const busyProbe = await h2.runtime.requestProfileStatus();
    expect(busyProbe).toMatchObject({ ok: false, error: { code: 'busy', key: 'error.unsupportedCommand' } });
    expect(h2.runtime.state).toBe('starting');
    expect(h2.runtime.profileStatus).toBeNull();
    const timedOut = await pendingStart;
    expect(timedOut.ok).toBe(false);
    expect(timedOut.error).toMatchObject({ code: 'start_timeout', key: 'error.startTimeout' });
    expect(fault2.startProfileWrites).toBe(3);
    expect(h2.runtime.state).toBe('idle');
    expect(h2.runtime.activeSession).toBeNull();
    expect(board2.startCount).toBe(0);
    fault2.mode = 'forward';
    const ok = await h2.runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(ok).toMatchObject({ ok: true, profileId: 4 });
    expect(board2.startCount).toBe(1);
    expect((await h2.runtime.stop()).ok).toBe(true);
  });

  it('recovers DATA that arrives in the same chunk as the START_PROFILE ACK (earlyData)', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const transport = new ExternalClockSimTransport(board, 1, 20_000);
    const frames: Array<{ seq: number; index: number; sid: number; profileId: number; gap: number }> = [];
    const { runtime } = createHarness(board, {
      transport,
      callbacks: { onFrame: (frame, meta) => frames.push({ seq: frame.seq, index: frame.index, sid: meta.session.sid, profileId: meta.session.profileId, gap: meta.gapBefore }) }
    });
    expect((await runtime.connect()).ok).toBe(true);
    const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(started).toMatchObject({ ok: true, sid: 9, profileId: 4 });
    // 20 ms absorbed on the START_PROFILE write emits DATA at 9.92 ms and 19.92 ms in the very same chunk.
    expect(frames.length).toBeGreaterThanOrEqual(2);
    expect(frames.slice(0, 2).map((f) => f.seq)).toEqual([0, 1]);
    expect(frames.slice(0, 2).map((f) => f.index)).toEqual([0, 1]);
    expect(frames.slice(0, 2).every((f) => f.profileId === 4 && f.sid === 9 && f.gap === 0)).toBe(true);
    expect(runtime.activeSession).toMatchObject({ sid: 9, profileId: 4, profileN: 5 });
    expect(runtime.getMetrics().droppedFrames).toBe(0);
    expect(runtime.getMetrics().framesReceived).toBe(frames.length);
    expect((await runtime.stop()).ok).toBe(true);
  });
});

describe('BoardRuntime legacy firmware, empty/corrupt tables and identity refusals', () => {
  it('legacy 1.0.2 keeps old START/single behavior and never sends new commands', async () => {
    const board = makeL1Legacy102Sim();
    const spy = new SpyTransport(new SimTransport(board, 1));
    const frames: number[] = [];
    const { runtime } = createHarness(board, { transport: spy, callbacks: { onFrame: (frame) => frames.push(frame.seq) } });
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.state).toBe('idle');
    expect(runtime.info!.firmwareVersion).toBe('1.0.2');
    expect(runtime.info!.identity).toBeNull();
    expect(runtime.info!.identityPresent).toBe(false);
    expect(runtime.info!.profileTablePresent).toBe(false);
    expect(runtime.canUseProfiles).toBe(false);
    expect(runtime.getIdentityGate()).toEqual({ code: 'legacy', canStart: true, canUseProfiles: false, legacy: true });
    const precision = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(precision).toMatchObject({ ok: false, error: { code: 'profile_unavailable', key: 'error.profileUnavailable' } });
    const probe = await runtime.requestProfileStatus();
    expect(probe).toMatchObject({ ok: false, error: { code: 'profile_unavailable', key: 'error.profileUnavailable' } });
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(spy.writes).not.toContain(T_GET_PROFILE_STATUS);
    // Old continuous START still works and session fields report legacy defaults.
    const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false });
    expect(started).toMatchObject({ ok: true, sid: 9, ackMhz: 100000, strategy: 'low-latency', profileId: 0, profileN: 1, actualMhz: 100000 });
    expect(runtime.activeSession).toMatchObject({
      strategy: 'low-latency', profileId: 0, profileN: 1, profileFlags: 0, tableVersion: 0, spanUs: 0, integNs: 0,
      actualMhz: 100000, polarity: 'bipolar', target: null, observed: null, identityStatus: null, layoutId: null, firmwareVersion: '1.0.2'
    });
    await waitFor(() => frames.length >= 2, 2000);
    expect(frames.slice(0, 2)).toEqual([0, 1]);
    expect((await runtime.stop()).ok).toBe(true);
    const continuousFrames = frames.length;
    expect(continuousFrames).toBeGreaterThanOrEqual(2);
    // Single read remains the legacy START single path with no fake aggregation N.
    const single = await runtime.start({ mode: 2, direction: 1, requestedMhz: 0, single: true, strategy: 'precision', profileId: 4 });
    expect(single).toMatchObject({ ok: true, strategy: 'low-latency', profileId: 0, profileN: 1, ackMhz: 0 });
    await waitFor(() => runtime.state === 'idle', 2000);
    expect(runtime.lastSession).toMatchObject({ single: true, strategy: 'low-latency', profileId: 0, profileN: 1, endReason: 'single_done' });
    expect(runtime.lastStopReason).toBe('single_done');
    expect(frames.length).toBe(continuousFrames + 1);
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(spy.writes).not.toContain(T_GET_PROFILE_STATUS);
    expect(spy.writes).toContain(T_START);
    expect(spy.writes).toContain(T_STOP);
  });

  it('empty or corrupt profile table keeps legacy B/P2 usable while new commands stay disabled', async () => {
    for (const [label, options, problem] of [
      ['empty', { profileIds: [] as number[], withTemp: false }, ''],
      ['corrupt', { profileTableFault: 'span_exceeds_period' as const, withTemp: false }, 'span_exceeds_period']
    ] as const) {
      const board = makeL1V11Sim(options);
      const spy = new SpyTransport(new SimTransport(board, 1));
      const { runtime } = createHarness(board, { transport: spy });
      expect((await runtime.connect()).ok).toBe(true);
      expect(runtime.state, label).toBe('idle');
      expect(runtime.admissionOk, label).toBe(true);
      expect(runtime.info!.profileTablePresent, label).toBe(true);
      expect(runtime.info!.profileTableProblem, label).toBe(problem);
      expect(runtime.canUseProfiles, label).toBe(false);
      expect(runtime.getIdentityGate(), label).toMatchObject({ code: 'ok', canStart: true, canUseProfiles: false, legacy: false });
      const blocked = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
      expect(blocked, label).toMatchObject({ ok: false, error: { code: 'profile_unavailable', key: 'error.profileUnavailable' } });
      const probe = await runtime.requestProfileStatus();
      expect(probe, label).toMatchObject({ ok: false, error: { key: 'error.profileUnavailable' } });
      expect(spy.writes, label).not.toContain(T_START_PROFILE);
      expect(spy.writes, label).not.toContain(T_GET_PROFILE_STATUS);
      // Old P2 100 Hz continuous acquisition is still usable with legacy capability checks.
      const legacy = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false });
      expect(legacy, label).toMatchObject({ ok: true, strategy: 'low-latency', profileId: 0 });
      expect(spy.writes.filter((k) => k === T_START).length, label).toBe(1);
      expect((await runtime.stop()).ok, label).toBe(true);
    }
  });

  it('old makeL1Sim without 0x22/0x23 stays on the legacy path and reports low-latency defaults', async () => {
    const board = makeL1Sim({ name: 'L1-legacy-A' });
    const spy = new SpyTransport(new SimTransport(board, 1));
    const frames: number[] = [];
    const { runtime } = createHarness(board, { transport: spy, callbacks: { onFrame: (frame) => frames.push(frame.seq) } });
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.state).toBe('idle');
    expect(runtime.info!.firmwareVersion).toBe('1.2.0');
    expect(runtime.info!.identityPresent).toBe(false);
    expect(runtime.info!.profileTablePresent).toBe(false);
    expect(runtime.canUseProfiles).toBe(false);
    expect(runtime.getIdentityGate()).toEqual({ code: 'legacy', canStart: true, canUseProfiles: false, legacy: true });
    expect(runtime.admissionStatus).toBe('ok');
    const blocked = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(blocked).toMatchObject({ ok: false, error: { code: 'profile_unavailable', key: 'error.profileUnavailable' } });
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(spy.writes).not.toContain(T_GET_PROFILE_STATUS);
    const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false });
    expect(started).toMatchObject({ ok: true, strategy: 'low-latency', profileId: 0, profileN: 1, ackMhz: 100000 });
    expect(runtime.activeSession).toMatchObject({ strategy: 'low-latency', profileId: 0, profileN: 1, target: null, observed: null, identityStatus: null, layoutId: null, firmwareVersion: '1.2.0' });
    await waitFor(() => frames.length >= 2, 2000);
    expect(frames.slice(0, 2)).toEqual([0, 1]);
    expect((await runtime.stop()).ok).toBe(true);
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(spy.writes).not.toContain(T_GET_PROFILE_STATUS);
  });

  it('V1.1 board on low-latency or single still uses legacy START and records identity-aware session fields', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const spy = new SpyTransport(new SimTransport(board, 1));
    const frames: number[] = [];
    const { runtime } = createHarness(board, { transport: spy, callbacks: { onFrame: (frame) => frames.push(frame.seq) } });
    expect((await runtime.connect()).ok).toBe(true);
    const lowLatency = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'low-latency' });
    expect(lowLatency).toMatchObject({ ok: true, strategy: 'low-latency', profileId: 0, profileN: 1, actualMhz: 100000 });
    expect(runtime.activeSession).toMatchObject({
      strategy: 'low-latency', profileId: 0, profileN: 1, profileFlags: 0, tableVersion: 0, spanUs: 0, integNs: 0,
      actualMhz: 100000, polarity: 'bipolar', target: 2, observed: 2, identityStatus: 1, layoutId: 1, firmwareVersion: '1.1.0'
    });
    await waitFor(() => frames.length >= 2, 2000);
    expect((await runtime.stop()).ok).toBe(true);
    const single = await runtime.start({ mode: 2, direction: 1, requestedMhz: 0, single: true, strategy: 'precision', profileId: 4 });
    expect(single).toMatchObject({ ok: true, strategy: 'low-latency', profileId: 0, profileN: 1, ackMhz: 0 });
    await waitFor(() => runtime.state === 'idle', 2000);
    expect(runtime.lastSession).toMatchObject({ single: true, strategy: 'low-latency', profileId: 0, profileN: 1, endReason: 'single_done', target: 2 });
    expect(spy.writes).toContain(T_START);
    expect(spy.writes).not.toContain(T_START_PROFILE);
    expect(spy.writes).not.toContain(T_GET_PROFILE_STATUS);
    expect(board.startCount).toBe(2);
  });

  it('unverified/conflict/layout-unsupported identities reject starts, allow diagnostics and safe STOP', async () => {
    const variants: Array<{ label: string; options: Parameters<typeof makeL1V11Sim>[0]; status: string; key: string; layout?: number }> = [
      { label: 'unverified', options: { target: 2, observed: 0, identityStatus: 0, flashKiB: 0, withTemp: false }, status: 'identity_unverified', key: 'error.identityUnverified' },
      { label: 'conflict', options: { target: 2, observed: 1, identityStatus: 2, flashKiB: 128, withTemp: false }, status: 'identity_conflict', key: 'error.identityConflict' },
      { label: 'layout', options: { layoutId: 2, withTemp: false }, status: 'layout_unsupported', key: 'error.layoutUnsupported', layout: 2 }
    ];
    for (const variant of variants) {
      const board = makeL1V11Sim(variant.options);
      const spy = new SpyTransport(new SimTransport(board, 1));
      const { runtime } = createHarness(board, { transport: spy });
      expect((await runtime.connect()).ok, variant.label).toBe(true);
      expect(runtime.state, variant.label).toBe('rejected');
      expect(runtime.admissionOk, variant.label).toBe(false);
      expect(runtime.admissionStatus, variant.label).toBe(variant.status);
      expect(runtime.lastError, variant.label).toMatchObject({ code: variant.status, key: variant.key });
      expect(runtime.canUseProfiles, variant.label).toBe(false);
      expect(runtime.getIdentityGate()!.canStart, variant.label).toBe(false);
      if (variant.layout !== undefined) expect(runtime.info!.identity!.layoutId, variant.label).toBe(2);
      // Both legacy and profile starts are refused with the identity error and send no START frames.
      const legacyStart = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false });
      expect(legacyStart, variant.label).toMatchObject({ ok: false, error: { key: variant.key } });
      const profileStart = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
      expect(profileStart, variant.label).toMatchObject({ ok: false, error: { key: variant.key } });
      const probe = await runtime.requestProfileStatus();
      expect(probe, variant.label).toMatchObject({ ok: false, error: { key: 'error.profileUnavailable' } });
      expect(spy.writes, variant.label).not.toContain(T_START);
      expect(spy.writes, variant.label).not.toContain(T_START_PROFILE);
      expect(spy.writes, variant.label).not.toContain(T_GET_PROFILE_STATUS);
      expect(board.startCount, variant.label).toBe(0);
      // GET_STATUS diagnostic refresh still works.
      expect((await runtime.refreshStatus()).ok, variant.label).toBe(true);
      // STOP is allowed even when the board is not ready; state stays rejected and no START is sent.
      const stopped = await runtime.stop();
      expect(stopped.ok, variant.label).toBe(true);
      expect(runtime.state, variant.label).toBe('rejected');
      expect(runtime.lastError, variant.label).toMatchObject({ key: variant.key });
      expect(spy.writes, variant.label).toContain(T_STOP);
      expect(spy.writes, variant.label).not.toContain(T_START);
      expect(spy.writes, variant.label).not.toContain(T_START_PROFILE);
      expect(spy.writes.filter((k) => k === T_GET_STATUS).length, variant.label).toBeGreaterThanOrEqual(2);
      expect(spy.writes, variant.label).not.toContain(T_GET_TEMP);
    }
  });
});

describe('BoardRuntime dual-port, old sid discard, switching and transport loss', () => {
  it('dual port: BUSY for the second owner, non-owner 0x09 works, wrong STOP never stops the owner', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const frames1: number[] = [];
    const h1 = createHarness(board, { role: 1, callbacks: { onFrame: (frame) => frames1.push(frame.seq) } });
    const sim2 = new SimTransport(board, 2);
    const spy2 = new SpyTransport(sim2);
    const h2 = createHarness(board, { transport: spy2 });
    expect((await h1.runtime.connect()).ok).toBe(true);
    expect((await h2.runtime.connect()).ok).toBe(true);
    expect(h2.runtime.info!.role).toBe(2);
    const started = await h1.runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(started).toMatchObject({ ok: true, sid: 9, profileId: 4 });
    await waitFor(() => frames1.length >= 2, 2000);
    const sid = h1.runtime.activeSession!.sid;
    // Port 2 cannot start a second session on the same physical board.
    const busyProfile = await h2.runtime.start({ mode: 2, direction: 1, requestedMhz: 10000, single: false, strategy: 'precision', profileId: 1 });
    expect(busyProfile).toMatchObject({ ok: false, error: { code: 'ack_busy', key: 'error.ackBusy' } });
    const busyLegacy = await h2.runtime.start({ mode: 2, direction: 1, requestedMhz: 10000, single: false });
    expect(busyLegacy).toMatchObject({ ok: false, error: { code: 'ack_busy', key: 'error.ackBusy' } });
    expect(h2.runtime.state).toBe('idle');
    expect(board.snapshot()).toMatchObject({ ownerRole: 1, sid, profileId: 4 });
    // Any role may read 0x89 without touching the owner session.
    const beforeOwnerFrames = frames1.length;
    const probe = await h2.runtime.requestProfileStatus();
    expect(probe.ok).toBe(true);
    expect(probe.status).toMatchObject({ boot: 123, id: 4, n: 5, actualMhz: 100000 });
    expect(probe.status!.matricesTotal).toBeGreaterThanOrEqual(5);
    expect(h2.runtime.profileStatus).toEqual(probe.status);
    expect(board.snapshot()).toMatchObject({ ownerRole: 1, sid, state: 'continuous' });
    await waitFor(() => frames1.length > beforeOwnerFrames, 1000);
    // A STOP carrying a wrong sid on port 2 gets BAD_SESSION and leaves the owner session untouched.
    await sim2.write(encodeFrame(buildStop(41234, (sid + 7) & 0xffff)));
    await sleep(30);
    expect(board.snapshot()).toMatchObject({ ownerRole: 1, sid, state: 'continuous', profileId: 4 });
    // Idle stop on port 2 sends nothing and does not disturb port 1.
    const stopsBefore = spy2.writes.filter((k) => k === T_STOP).length;
    expect((await h2.runtime.stop()).ok).toBe(true);
    expect(spy2.writes.filter((k) => k === T_STOP).length).toBe(stopsBefore);
    expect((await h1.runtime.stop()).ok).toBe(true);
    // After the owner stops, UART port 2 may start its only announced profile (id1, 10 Hz x32).
    const uartStart = await h2.runtime.start({ mode: 2, direction: 1, requestedMhz: 10000, single: false, strategy: 'precision', profileId: 1 });
    expect(uartStart).toMatchObject({ ok: true, profileId: 1, profileN: 32, actualMhz: 10000 });
    expect(h2.runtime.activeSession).toMatchObject({ role: 2, profileId: 1, profileN: 32 });
    expect((await h2.runtime.stop()).ok).toBe(true);
  });

  it('switchRole is blocked while acquiring, clears sessions and reconnects the other port', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const { runtime } = createHarness(board, { role: 1, roleOptions: [1, 2] });
    expect((await runtime.connect(1)).ok).toBe(true);
    expect(runtime.info!.role).toBe(1);
    const token1 = runtime.generationToken;
    expect((await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 })).ok).toBe(true);
    expect(runtime.generationToken).toBe(token1);
    const blocked = await runtime.switchRole(2);
    expect(blocked).toMatchObject({ ok: false, error: { code: 'busy', key: 'serial.switchRoleBusy' } });
    expect(runtime.state).toBe('acquiring');
    expect((await runtime.stop()).ok).toBe(true);
    expect(runtime.generationToken).toBe(token1);
    const switched = await runtime.switchRole(2);
    expect(switched.ok).toBe(true);
    expect(runtime.state).toBe('idle');
    expect(runtime.info!.role).toBe(2);
    expect(runtime.generationToken).not.toBe(token1);
    expect(runtime.activeSession).toBeNull();
    expect(runtime.lastSession).toBeNull();
    expect(runtime.profileStatus).toBeNull();
    expect(runtime.info!.profileTable!.entries.map((e) => e.id)).toEqual([1]);
    expect((await runtime.start({ mode: 2, direction: 1, requestedMhz: 10000, single: false, strategy: 'precision', profileId: 1 })).ok).toBe(true);
    expect(runtime.activeSession).toMatchObject({ role: 2, profileId: 1, profileN: 32 });
    expect((await runtime.stop()).ok).toBe(true);
    expect(runtime.lastSession).toMatchObject({ role: 2, profileId: 1 });
  });

  it('a second host connection on an owned board is rejected (conflict) yet may read 0x89 without sending STOP', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const h1 = createHarness(board, { role: 1 });
    expect((await h1.runtime.connect()).ok).toBe(true);
    expect((await h1.runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 })).ok).toBe(true);
    await waitFor(() => h1.runtime.getMetrics().framesReceived >= 2, 2000);
    const sim3 = new SimTransport(board, 2);
    const spy3 = new SpyTransport(sim3);
    const h3 = createHarness(board, { transport: spy3 });
    expect((await h3.runtime.connect()).ok).toBe(true);
    expect(h3.runtime.state).toBe('rejected');
    expect(h3.runtime.admissionStatus).toBe('conflict');
    expect(h3.runtime.lastError).toMatchObject({ code: 'conflict', key: 'error.ackBusy' });
    expect(h3.runtime.canUseProfiles).toBe(true);
    const probe = await h3.runtime.requestProfileStatus();
    expect(probe.ok).toBe(true);
    expect(probe.status).toMatchObject({ boot: 123, id: 4, n: 5, actualMhz: 100000 });
    const stop = await h3.runtime.stop();
    expect(stop.ok).toBe(true);
    expect(h3.runtime.state).toBe('rejected');
    expect(spy3.writes.filter((k) => k === T_STOP).length).toBe(0);
    expect(board.snapshot()).toMatchObject({ ownerRole: 1, state: 'continuous', profileId: 4 });
    expect((await h1.runtime.stop()).ok).toBe(true);
  });

  it('fake serial V1.1 modes: full session, dual-port merge identity, conflict/unverified refusal and legacy', async () => {
    // v11h743: complete session with profile fields and board snapshot.
    {
      const port = requestFakeSerialPort('v11h743') as FakeSerialPort;
      const transport = new SerialTransport(port, { role: 1 });
      const kinds: number[] = [];
      const parser = new StreamParser(null);
      transport.onWrite = (bytes) => { for (const frame of parser.feed(bytes)) kinds.push(frame.kind); };
      const frames: number[] = [];
      const runtime = track(new BoardRuntime({ id: 'fake-v11h743', sourceKind: 'serial', transport, roleOptions: [1], callbacks: { onFrame: (frame) => frames.push(frame.seq) } }));
      expect((await runtime.connect()).ok).toBe(true);
      expect(runtime.state).toBe('idle');
      expect(runtime.info!.identity).toMatchObject({ target: 2, observed: 2, status: 1, layoutId: 1 });
      expect(runtime.canUseProfiles).toBe(true);
      const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
      expect(started).toMatchObject({ ok: true, profileId: 4, profileN: 5, actualMhz: 100000 });
      await waitFor(() => frames.length >= 2, 3000);
      const snap = fakeSerialSnapshot().filter((s) => s.mode === 'v11h743').at(-1)!;
      expect(snap).toMatchObject({ role: 1, profileId: 4, profileN: 5, tableVersion: 1, target: 2, observed: 2, identityStatus: 1, layoutId: 1, firmwareVersion: '1.1.0' });
      expect(kinds).toContain(T_START_PROFILE);
      expect(kinds).not.toContain(T_GET_PROFILE_STATUS);
      const probe = await runtime.requestProfileStatus();
      expect(probe.ok).toBe(true);
      expect(probe.status).toMatchObject({ id: 4, n: 5, actualMhz: 100000 });
      expect(kinds).toContain(T_GET_PROFILE_STATUS);
      expect((await runtime.stop()).ok).toBe(true);
      expect(kinds).toContain(T_STOP);
      await runtime.disconnect();
    }
    // v11h743usb2: same board identity on port 2 (UART table only id1).
    {
      const port = requestFakeSerialPort('v11h743usb2') as FakeSerialPort;
      const transport = new SerialTransport(port, { role: 2 });
      const runtime = track(new BoardRuntime({ id: 'fake-v11h743usb2', sourceKind: 'serial', transport, roleOptions: [2] }));
      expect((await runtime.connect()).ok).toBe(true);
      expect(runtime.state).toBe('idle');
      expect(runtime.info!.role).toBe(2);
      expect(runtime.info!.identity).toMatchObject({ target: 2, observed: 2, status: 1, layoutId: 1 });
      expect(runtime.info!.profileTable!.entries.map((e) => e.id)).toEqual([1]);
      const snap = fakeSerialSnapshot().filter((s) => s.mode === 'v11h743usb2').at(-1)!;
      expect(snap).toMatchObject({ role: 2, target: 2, observed: 2, identityStatus: 1, layoutId: 1 });
      await runtime.disconnect();
    }
    // v11conflict / v11unverified: handshake completes but admission is rejected with identity error keys.
    for (const [mode, status, key] of [
      ['v11conflict', 'identity_conflict', 'error.identityConflict'],
      ['v11unverified', 'identity_unverified', 'error.identityUnverified']
    ] as const) {
      const port = requestFakeSerialPort(mode) as FakeSerialPort;
      const transport = new SerialTransport(port, { role: 1 });
      const kinds: number[] = [];
      const parser = new StreamParser(null);
      transport.onWrite = (bytes) => { for (const frame of parser.feed(bytes)) kinds.push(frame.kind); };
      const runtime = track(new BoardRuntime({ id: 'fake-' + mode, sourceKind: 'serial', transport, roleOptions: [1] }));
      expect((await runtime.connect()).ok, mode).toBe(true);
      expect(runtime.state, mode).toBe('rejected');
      expect(runtime.admissionStatus, mode).toBe(status);
      expect(runtime.lastError, mode).toMatchObject({ code: status, key });
      const blocked = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false });
      expect(blocked, mode).toMatchObject({ ok: false, error: { key } });
      expect(kinds, mode).not.toContain(T_START);
      expect(kinds, mode).not.toContain(T_START_PROFILE);
      expect((await runtime.stop()).ok, mode).toBe(true);
      expect(runtime.state, mode).toBe('rejected');
      expect(kinds, mode).toContain(T_STOP);
      await runtime.disconnect();
    }
    // v11legacy102: old START works, new commands never appear on the wire.
    {
      const port = requestFakeSerialPort('v11legacy102') as FakeSerialPort;
      const transport = new SerialTransport(port, { role: 1 });
      const kinds: number[] = [];
      const parser = new StreamParser(null);
      transport.onWrite = (bytes) => { for (const frame of parser.feed(bytes)) kinds.push(frame.kind); };
      const frames: number[] = [];
      const runtime = track(new BoardRuntime({ id: 'fake-v11legacy102', sourceKind: 'serial', transport, roleOptions: [1], callbacks: { onFrame: (frame) => frames.push(frame.seq) } }));
      expect((await runtime.connect()).ok).toBe(true);
      expect(runtime.info!.firmwareVersion).toBe('1.0.2');
      expect(runtime.canUseProfiles).toBe(false);
      expect(runtime.getIdentityGate()).toMatchObject({ code: 'legacy', canStart: true });
      const blocked = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
      expect(blocked).toMatchObject({ ok: false, error: { code: 'profile_unavailable' } });
      expect(kinds).not.toContain(T_START_PROFILE);
      expect(kinds).not.toContain(T_GET_PROFILE_STATUS);
      expect((await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false })).ok).toBe(true);
      await waitFor(() => frames.length >= 2, 3000);
      expect((await runtime.stop()).ok).toBe(true);
      expect(kinds).toContain(T_START);
      expect(kinds).toContain(T_STOP);
      expect(kinds).not.toContain(T_START_PROFILE);
      expect(kinds).not.toContain(T_GET_PROFILE_STATUS);
      await runtime.disconnect();
    }
  });

  it('unplug during a V1.1 profile session loses the session safely (no STOP) and a fresh runtime reconnects', async () => {
    const port = requestFakeSerialPort('v11h743') as FakeSerialPort;
    const transport = new SerialTransport(port, { role: 1 });
    const kinds: number[] = [];
    const parser = new StreamParser(null);
    transport.onWrite = (bytes) => { for (const frame of parser.feed(bytes)) kinds.push(frame.kind); };
    const lost: string[] = [];
    const frames: number[] = [];
    const runtime = track(new BoardRuntime({
      id: 'fake-unplug', sourceKind: 'serial', transport, roleOptions: [1],
      callbacks: { onFrame: (frame) => frames.push(frame.seq), onSessionLost: (err) => lost.push(err.key) }
    }));
    expect((await runtime.connect()).ok).toBe(true);
    expect((await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 })).ok).toBe(true);
    await waitFor(() => frames.length >= 2, 3000);
    const sid = runtime.activeSession!.sid;
    port.simulateUnplug();
    await waitFor(() => runtime.state === 'session_lost', 3000);
    expect(lost).toEqual(['serial.readError']);
    expect(runtime.lastError).toMatchObject({ code: 'transport_fatal', key: 'serial.readError' });
    expect(runtime.activeSession).toBeNull();
    expect(runtime.lastSession).toMatchObject({ sid, profileId: 4, profileN: 5, strategy: 'precision', endReason: 'transport' });
    expect(runtime.profileStatus).toBeNull();
    expect(kinds).not.toContain(T_STOP);
    await sleep(60);
    expect(runtime.state).toBe('session_lost');
    // A fresh transport/runtime reconnects to the power-cycled board; nothing restarts automatically.
    const transport2 = new SerialTransport(port, { role: 1 });
    const frames2: number[] = [];
    const runtime2 = track(new BoardRuntime({ id: 'fake-reconnect', sourceKind: 'serial', transport: transport2, roleOptions: [1], callbacks: { onFrame: (frame) => frames2.push(frame.seq) } }));
    expect((await runtime2.connect()).ok).toBe(true);
    expect(runtime2.state).toBe('idle');
    expect(runtime2.info!.boot).toBe(124);
    expect(runtime2.canUseProfiles).toBe(true);
    expect(runtime2.activeSession).toBeNull();
    expect((await runtime2.start({ mode: 2, direction: 1, requestedMhz: 250000, single: false, strategy: 'precision', profileId: 6 })).ok).toBe(true);
    expect(runtime2.activeSession).toMatchObject({ profileId: 6, profileN: 2, boot: 124 });
    await waitFor(() => frames2.length >= 1, 3000);
    expect((await runtime2.stop()).ok).toBe(true);
  });
});

describe('BoardRuntime de-throttled callbacks and background heartbeat', () => {
  it('onFrame stays full rate, onUiUpdate ticks ~5 Hz plus immediate state changes, drawFpsProvider is ignored', async () => {
    const board = makeL1V11Sim({ withTemp: false, maxCatchUpFrames: 2000 });
    let frames = 0;
    let uiUpdates = 0;
    const { runtime } = createHarness(board, {
      drawFpsProvider: () => 60,
      callbacks: { onFrame: () => { frames++; }, onUiUpdate: () => { uiUpdates++; } }
    });
    expect((await runtime.connect()).ok).toBe(true);
    const uiAfterConnect = uiUpdates;
    expect(uiAfterConnect).toBeGreaterThan(0);
    const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 500000, single: false, strategy: 'precision', profileId: 7 });
    expect(started).toMatchObject({ ok: true, profileId: 7, profileN: 1, actualMhz: 500000 });
    const uiAfterStart = uiUpdates;
    expect(uiAfterStart).toBeGreaterThan(uiAfterConnect);
    frames = 0;
    uiUpdates = 0;
    await sleep(760);
    // 500 Hz for ~760 ms yields hundreds of onFrame callbacks, but only a handful of 5 Hz UI ticks.
    expect(frames).toBeGreaterThanOrEqual(180);
    expect(uiUpdates).toBeGreaterThanOrEqual(2);
    expect(uiUpdates).toBeLessThanOrEqual(6);
    expect(frames).toBeGreaterThan(uiUpdates * 20);
    expect(runtime.getMetrics().framesReceived).toBe(frames);
    expect(runtime.getMetrics().drawFps).toBe(0);
    expect(runtime.getMetrics().effectiveFps).toBeGreaterThan(100);
    const uiBeforeStop = uiUpdates;
    expect((await runtime.stop()).ok).toBe(true);
    expect(uiUpdates).toBeGreaterThan(uiBeforeStop);
    const uiAfterStop = uiUpdates;
    await sleep(350);
    expect(uiUpdates).toBe(uiAfterStop);
  });

  it('hidden within the heartbeat window keeps the session, PING and frames; long hidden loss stops safely on resume', async () => {
    // A) Hidden for < 2.1 s: PING keeps the lease, frames keep arriving, no false drops.
    const board = makeL1V11Sim({ withTemp: false });
    const lostA: string[] = [];
    const framesA: number[] = [];
    const { runtime } = createHarness(board, {
      callbacks: { onFrame: (frame) => framesA.push(frame.seq), onSessionLost: (err) => lostA.push(err.key) }
    });
    expect((await runtime.connect()).ok).toBe(true);
    expect((await runtime.start({ mode: 2, direction: 1, requestedMhz: 250000, single: false, strategy: 'precision', profileId: 6 })).ok).toBe(true);
    await waitFor(() => framesA.length >= 5, 2000);
    const pingBeforeHidden = board.lastPingUs;
    runtime.handleVisibilityChange(true);
    expect(runtime.isPageHidden).toBe(true);
    expect(runtime.hiddenSinceMono).not.toBeNull();
    await sleep(820);
    expect(runtime.state).toBe('acquiring');
    expect(lostA).toEqual([]);
    expect(board.lastPingUs).toBeGreaterThan(pingBeforeHidden);
    expect(framesA.length).toBeGreaterThan(100);
    const framesHidden = framesA.length;
    runtime.handleVisibilityChange(false);
    expect(runtime.isPageHidden).toBe(false);
    expect(runtime.hiddenSinceMono).toBeNull();
    expect(runtime.state).toBe('acquiring');
    expect(lostA).toEqual([]);
    await waitFor(() => framesA.length > framesHidden + 5, 1000);
    expect(runtime.getMetrics().droppedFrames).toBe(0);
    expect(framesA.every((seq, i) => seq === i)).toBe(true);
    expect((await runtime.stop()).ok).toBe(true);

    // B) Link drops while hidden: watchdog is deferred while hidden, resume after > 2.1 s loses the session safely.
    const boardB = makeL1V11Sim({ withTemp: false });
    const lostB: string[] = [];
    const framesB: number[] = [];
    const { runtime: runtimeB } = createHarness(boardB, {
      callbacks: { onFrame: (frame) => framesB.push(frame.seq), onSessionLost: (err) => lostB.push(err.key) }
    });
    expect((await runtimeB.connect()).ok).toBe(true);
    expect((await runtimeB.start({ mode: 2, direction: 1, requestedMhz: 250000, single: false, strategy: 'precision', profileId: 6 })).ok).toBe(true);
    await waitFor(() => framesB.length >= 3, 2000);
    boardB.linkDown();
    runtimeB.handleVisibilityChange(true);
    await sleep(2300);
    expect(runtimeB.state).toBe('acquiring');
    expect(lostB).toEqual([]);
    runtimeB.handleVisibilityChange(false);
    expect(runtimeB.state).toBe('session_lost');
    expect(lostB).toEqual(['error.pingTimeout']);
    expect(runtimeB.lastError).toMatchObject({ code: 'heartbeat_timeout', key: 'error.pingTimeout' });
    expect(runtimeB.activeSession).toBeNull();
    expect(runtimeB.lastSession).toMatchObject({ profileId: 6, profileN: 2, strategy: 'precision', endReason: 'heartbeat_timeout' });
    expect(runtimeB.profileStatus).toBeNull();
    // No auto-restart, no rewritten sequence gaps while hidden.
    await sleep(120);
    expect(runtimeB.state).toBe('session_lost');
    expect(boardB.startCount).toBe(1);
    expect(runtimeB.getMetrics().droppedFrames).toBe(0);
    expect(framesB.every((seq, i) => seq === i)).toBe(true);
  });

  it('visible link loss trips the 2100 ms watchdog with heartbeat_timeout', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const lost: string[] = [];
    const { runtime } = createHarness(board, { callbacks: { onSessionLost: (err) => lost.push(err.key) } });
    expect((await runtime.connect()).ok).toBe(true);
    expect((await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 })).ok).toBe(true);
    board.linkDown();
    await waitFor(() => runtime.state === 'session_lost', 3500, 20);
    expect(lost).toEqual(['error.pingTimeout']);
    expect(runtime.lastError).toMatchObject({ code: 'heartbeat_timeout', key: 'error.pingTimeout' });
    expect(runtime.lastSession).toMatchObject({ profileId: 4, endReason: 'heartbeat_timeout' });
    expect(board.snapshot()).toMatchObject({ state: 'fault', fault: 3 });
    expect(board.startCount).toBe(1);
  });
});

describe('SerialTransport chunked bytes into the shared StreamParser', () => {
  it('reassembles 5-byte fragments across INFO/STATUS/ACK/0x89/DATA frames and coalesced frames without CRC loss', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const port = new FragmentingSerialPort(board, 1, 5);
    const transport = new SerialTransport(port, { role: 1 });
    const frames: Array<{ seq: number; codes: number }> = [];
    const runtime = track(new BoardRuntime({
      id: 'fragment-serial', sourceKind: 'serial', transport, roleOptions: [1],
      callbacks: { onFrame: (frame) => frames.push({ seq: frame.seq, codes: frame.codes.length }) }
    }));
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.state).toBe('idle');
    expect(runtime.info!.identity).toMatchObject({ target: 2, observed: 2, status: 1, layoutId: 1 });
    expect(runtime.info!.profileTable!.count).toBe(7);
    expect(runtime.canUseProfiles).toBe(true);
    expect(port.enqueuedChunks).toBeGreaterThan(40);
    const started = await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 });
    expect(started).toMatchObject({ ok: true, profileId: 4, profileN: 5, actualMhz: 100000 });
    await waitFor(() => frames.length >= 3, 2000);
    expect(frames.slice(0, 3).map((f) => f.seq)).toEqual([0, 1, 2]);
    expect(frames.every((f) => f.codes === 144)).toBe(true);
    // Coalesced frames: one read can contain the 0x89 response plus scheduled DATA frames.
    port.fragment = 4096;
    const probe = await runtime.requestProfileStatus();
    expect(probe.ok).toBe(true);
    expect(probe.status).toMatchObject({ id: 4, n: 5, actualMhz: 100000 });
    expect(probe.status!.matricesTotal).toBeGreaterThanOrEqual(10);
    await waitFor(() => frames.length >= 5, 2000);
    const metrics = runtime.getMetrics();
    expect(metrics.badCrc).toBe(0);
    expect(metrics.badHeader).toBe(0);
    expect(metrics.parserUnknown).toBe(0);
    expect(metrics.invalidFrames).toBe(0);
    expect(metrics.droppedFrames).toBe(0);
    expect(frames.every((f, i) => f.seq === i)).toBe(true);
    // Back to tiny fragments for the STOP ACK.
    port.fragment = 3;
    expect((await runtime.stop()).ok).toBe(true);
    expect(runtime.state).toBe('idle');
    expect(runtime.lastSession).toMatchObject({ profileId: 4, endReason: 'host_stop' });
  });

  it('legacy 1.0.2 over fragmenting serial still never emits START_PROFILE/GET_PROFILE_STATUS', async () => {
    const board = makeL1Legacy102Sim({ withTemp: false });
    const port = new FragmentingSerialPort(board, 1, 7);
    const transport = new SerialTransport(port, { role: 1 });
    const kinds: number[] = [];
    const parser = new StreamParser(null);
    transport.onWrite = (bytes) => { for (const frame of parser.feed(bytes)) kinds.push(frame.kind); };
    const frames: number[] = [];
    const runtime = track(new BoardRuntime({ id: 'fragment-legacy', sourceKind: 'serial', transport, roleOptions: [1], callbacks: { onFrame: (frame) => frames.push(frame.seq) } }));
    expect((await runtime.connect()).ok).toBe(true);
    expect(runtime.info!.firmwareVersion).toBe('1.0.2');
    expect(runtime.canUseProfiles).toBe(false);
    expect((await runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false })).ok).toBe(true);
    await waitFor(() => frames.length >= 2, 2000);
    expect(frames.slice(0, 2)).toEqual([0, 1]);
    expect((await runtime.stop()).ok).toBe(true);
    expect(kinds).toContain(T_START);
    expect(kinds).toContain(T_STOP);
    expect(kinds).not.toContain(T_START_PROFILE);
    expect(kinds).not.toContain(T_GET_PROFILE_STATUS);
  });
});
