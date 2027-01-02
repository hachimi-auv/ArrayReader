// Round 08 W rework 01: recording/replay/archive/CSV metadata and 0x89 semantic defense regression.
// 第 08 轮 W 返修 01：录制/重放/归档/CSV 元数据与 0x89 语义防御回归。
// Covers precision ID4, F ID8, U ID9 and legacy 1.0.2 low-latency: real group-head t_us vs host timestamps,
// ID/N/polarity/actual_mHz/span/integ/table_version/timestamp_meaning separately from 0x89 profile_status,
// full frames through replay/archive/CSV, and rejection of inconsistent 0x89 (id/N/mHz/sid/table/boot) without
// leaking bad profile_status or counters into sessions, recordings, archives, replay or CSV.
// 覆盖精度 ID4、高速 F ID8、极速 U ID9 与旧 1.0.2 低延迟：真实组首 t_us 与主机时标分离、ID/N/极性/实际 mHz/
// 跨度/积分/表版本/timestamp_meaning 与 0x89 profile_status 分离、全帧重放/归档/CSV，以及不一致 0x89
// （id/N/mHz/sid/table/boot）整条拒收且不把坏快照/计数写进会话、录制、归档、重放或 CSV。
import 'fake-indexeddb/auto';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { BoardRuntime, type RuntimeCallbacks, type RuntimeSessionInfo } from '../../src/core/runtime/boardRuntime';
import { SimTransport } from '../../src/core/transport/simTransport';
import type { Transport } from '../../src/core/transport/transport';
import { makeL1V11Sim, type SimBoard } from '../../src/core/sim/simBoard';
import {
  StreamParser, T_PROFILE_STATUS, T_START_PROFILE, decodeFrame, encodeFrame, packProfileStatusPayload,
  parseProfileStatus, type Frame, type ProfileStatus,
} from '../../src/core/protocol';
import * as rec from '../../src/core/recording';
import * as csv from '../../src/core/csv';
import type {
  BoardSnapshot, RecordingAnomalies, RecordingMeta, SessionSnapshot, StoredFrame, TempEventRecord,
} from '../../src/app/domain';
import type { BoardState, SimVariant } from '../../src/app/workbench';

type WbModule = typeof import('../../src/app/workbench');
type UiModule = typeof import('../../src/app/ui');
let wb!: WbModule;
let ui!: UiModule;

const sleep = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

async function waitFor(predicate: () => boolean, timeoutMs = 6000, label = 'condition'): Promise<void> {
  const start = performance.now();
  while (performance.now() - start < timeoutMs) {
    if (predicate()) return;
    await sleep(5);
  }
  throw new Error('waitFor timed out: ' + label);
}

function plain<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

// Isolated browser-storage stand-in for the workbench (Node vitest + fake IndexedDB).
// 隔离的浏览器存储替身，用于 Node vitest + fake IndexedDB 下驱动 workbench。
const localStore = new Map<string, string>();
function installLocalStorage(): void {
  const stub = {
    getItem: (key: string) => (localStore.has(key) ? localStore.get(key)! : null),
    setItem: (key: string, value: string) => { localStore.set(key, String(value)); },
    removeItem: (key: string) => { localStore.delete(key); },
    clear: () => { localStore.clear(); },
    key: (index: number) => Array.from(localStore.keys())[index] ?? null,
    get length() { return localStore.size; },
  };
  (globalThis as unknown as { localStorage: typeof stub }).localStorage = stub;
}

// ---------------------------------------------------------------------------
// Direct runtime harness with a 0x89 tamper seam / 直接运行时夹具：可篡改 0x89 应答
// ---------------------------------------------------------------------------
type TamperSpec = { status?: Partial<ProfileStatus>; sid?: number } | null;

class Tamper089Transport implements Transport {
  readonly kind: 'sim' | 'serial';
  role: number;
  label = 'tamper-089';
  onData: ((chunk: Uint8Array) => void) | null = null;
  onFatal: ((reason: string) => void) | null = null;
  writes: number[] = [];
  tamper: ((status: ProfileStatus, frame: Frame) => TamperSpec) | null = null;
  autoPoll = true;
  private readonly parser = new StreamParser(288);
  constructor(private readonly inner: SimTransport) {
    this.kind = inner.kind;
    this.role = inner.role;
    inner.onData = (chunk) => this.forward(chunk);
  }
  async open(): Promise<void> { await this.inner.open(); }
  async write(bytes: Uint8Array): Promise<void> {
    this.writes.push(decodeFrame(bytes).kind);
    await this.inner.write(bytes);
  }
  poll(): void { if (this.autoPoll) this.inner.poll(); }
  manualPoll(): void { this.inner.poll(); }
  async close(): Promise<void> { await this.inner.close(); }
  setRole(role: number): void { this.role = role; this.inner.setRole?.(role); }
  dropNextFrames(count: number): void { this.inner.dropNextFrames?.(count); }
  private forward(chunk: Uint8Array): void {
    if (!this.tamper) { this.onData?.(chunk); return; }
    let frames: Frame[];
    try { frames = this.parser.feed(chunk); } catch { this.onData?.(chunk); return; }
    let changed = false;
    const outFrames: Frame[] = [];
    for (const frame of frames) {
      if (frame.kind === T_PROFILE_STATUS) {
        const status = parseProfileStatus(frame);
        const mod = this.tamper(status, frame);
        if (mod) {
          changed = true;
          outFrames.push({
            ...frame,
            sid: mod.sid === undefined ? frame.sid : mod.sid,
            payload: packProfileStatusPayload({ ...status, ...(mod.status ?? {}) }),
          });
          continue;
        }
      }
      outFrames.push(frame);
    }
    if (!changed) { this.onData?.(chunk); return; }
    const encoded = outFrames.map((f) => encodeFrame(f));
    let total = 0; for (const e of encoded) total += e.length;
    const merged = new Uint8Array(total); let off = 0;
    for (const e of encoded) { merged.set(e, off); off += e.length; }
    this.onData?.(merged);
  }
}

function patch089(patch: Partial<ProfileStatus>, sid?: number): (status: ProfileStatus) => TamperSpec {
  return (status: ProfileStatus) => ({ status: { ...status, ...patch }, sid });
}

// Workbench-level 0x89 injection: wrap the runtime transport's onData so the simulator's own 0x89 can be
// re-encoded with a different payload/header sid (sim.profileStatusSnapshot cannot change the header sid).
// 工作台层 0x89 注入：包裹运行时 transport.onData，重封 0x89 载荷/响应头 sid（模拟器快照钩子改不了头 sid）。
function tamperRuntime089(runtime: BoardRuntime, patch: Partial<ProfileStatus>, sid?: number): () => void {
  const transport = runtime.transport as unknown as { onData: ((chunk: Uint8Array) => void) | null };
  const original = transport.onData;
  const parser = new StreamParser(288);
  transport.onData = (chunk: Uint8Array) => {
    let frames: Frame[];
    try { frames = parser.feed(chunk); } catch { original?.(chunk); return; }
    let changed = false;
    const out: Frame[] = [];
    for (const frame of frames) {
      if (frame.kind === T_PROFILE_STATUS) {
        changed = true;
        const st = parseProfileStatus(frame);
        out.push({ ...frame, sid: sid === undefined ? frame.sid : sid, payload: packProfileStatusPayload({ ...st, ...patch }) });
      } else {
        out.push(frame);
      }
    }
    if (!changed) { original?.(chunk); return; }
    const encoded = out.map((fr) => encodeFrame(fr));
    let total = 0; for (const e of encoded) total += e.length;
    const merged = new Uint8Array(total); let off = 0;
    for (const e of encoded) { merged.set(e, off); off += e.length; }
    original?.(merged);
  };
  return () => { transport.onData = original; };
}

const activeRuntimes: BoardRuntime[] = [];
const activeTransports: Tamper089Transport[] = [];

interface RuntimeHarness {
  runtime: BoardRuntime;
  transport: Tamper089Transport;
  board: SimBoard;
  frames: StoredFrame[];
}

function createRuntimeHarness(board: SimBoard, options: { role?: number; autoPoll?: boolean; callbacks?: RuntimeCallbacks } = {}): RuntimeHarness {
  const inner = new SimTransport(board, options.role ?? 1);
  const transport = new Tamper089Transport(inner);
  transport.autoPoll = options.autoPoll !== false;
  activeTransports.push(transport);
  const frames: StoredFrame[] = [];
  const runtime = new BoardRuntime({
    id: 'record-check-' + Math.random().toString(36).slice(2),
    sourceKind: 'sim',
    transport,
    roleOptions: [1, 2],
    label: 'record-check',
    callbacks: {
      ...options.callbacks,
      onFrame: (frame, meta) => {
        frames.push(frame);
        options.callbacks?.onFrame?.(frame, meta);
      },
    },
  });
  activeRuntimes.push(runtime);
  return { runtime, transport, board, frames };
}

function sessionIdentity(session: RuntimeSessionInfo | null) {
  if (!session) return null;
  return {
    sid: session.sid, mode: session.mode, direction: session.direction,
    requestedMhz: session.requestedMhz, ackMhz: session.ackMhz, single: session.single,
    boot: session.boot, strategy: session.strategy, profileId: session.profileId, profileN: session.profileN,
    profileFlags: session.profileFlags, tableVersion: session.tableVersion, spanUs: session.spanUs,
    integNs: session.integNs, actualMhz: session.actualMhz, polarity: session.polarity,
    startedEpochUs: session.startedEpochUs, target: session.target, observed: session.observed,
    identityStatus: session.identityStatus, layoutId: session.layoutId, firmwareVersion: session.firmwareVersion,
  };
}

const MISMATCH_CODE = 'profile_status_inconsistent';
const MISMATCH_KEY = 'error.profileStatusMismatch';

// ---------------------------------------------------------------------------
// Workbench / recording flow helpers / 工作台与录制流程辅助
// ---------------------------------------------------------------------------
const PROFILES = {
  precision: { profileId: 4, n: 5, flags: 4, mode: 2, mhz: 100000, spanUs: 9920, integNs: 51000, strategy: 'precision' as const, polarity: 'bipolar' as const, hz: 100, tableVersion: 1, periodUs: 10000 },
  highSpeed: { profileId: 8, n: 1, flags: 2, mode: 3, mhz: 975609, spanUs: 984, integNs: 14000, strategy: 'high-speed' as const, polarity: 'bipolar' as const, hz: 975.609, tableVersion: 1, periodUs: 1025 },
  extreme: { profileId: 9, n: 1, flags: 3, mode: 4, mhz: 1876172, spanUs: 492, integNs: 14000, strategy: 'extreme' as const, polarity: 'unipolar' as const, hz: 1876.172, tableVersion: 1, periodUs: 533 },
};
type ProfileKey = keyof typeof PROFILES;
type BoardVariant = 'h743' | 'h743-exp' | 'legacy102';

async function addBoard(variant: BoardVariant, rateText?: string): Promise<BoardState> {
  const board = await wb.addSimBoard('l1', { variant: variant as SimVariant, silent: true, rateText });
  expect(board, 'simulator board created').toBeTruthy();
  expect(wb.applyRawMode(board!.id), 'raw board mode for recording').toBe(true);
  return board!;
}

async function chooseStrategy(boardId: string, key: ProfileKey): Promise<void> {
  const spec = PROFILES[key];
  if (key !== 'precision') ui.settings.experimentalProfiles = true;
  expect(await wb.selectBoardStrategy(boardId, spec.strategy), 'select strategy ' + spec.strategy).toBe(true);
  if (key !== 'precision') wb.acknowledgeExperimental(boardId, spec.strategy, true);
  const board = wb.findBoard(boardId)!;
  expect(board.strategy, 'board strategy').toBe(spec.strategy);
  expect(board.profileId, 'board profile id').toBe(spec.profileId);
  expect(board.experimentalAck, 'experimental acknowledgement').toBe(key !== 'precision');
}

async function runCsv(source: csv.CsvSource, selection: Record<string, unknown>, name: string) {
  const destination = csv.createBlobDestination();
  const result = await csv.runCsvExport({
    source, selection, name, destination, yieldEvery: 0,
    wallNow: () => Date.UTC(2026, 11, 30, 0, 0, 0), namingTimeZoneOffsetMinutes: 480,
  });
  expect(result.ok, 'CSV export ' + name).toBe(true);
  const bytes = new Map<string, Uint8Array>();
  for (const b of destination.getBlobs()) bytes.set(b.fileName, new Uint8Array(await b.blob.arrayBuffer()));
  return { result, metadata: result.metadata as Record<string, any>, bytes };
}

function csvBytesOf(run: { bytes: Map<string, Uint8Array> }): Uint8Array {
  const hit = Array.from(run.bytes.entries()).find(([name]) => name.toLowerCase().endsWith('.csv'));
  expect(hit, 'CSV data blob').toBeTruthy();
  return hit![1];
}

function csvLinesOf(run: { bytes: Map<string, Uint8Array> }): string[] {
  return new TextDecoder().decode(csvBytesOf(run)).replace(/^\uFEFF/, '').split('\r\n');
}

interface RecordedFlow {
  board: BoardState;
  recId: string;
  meta: RecordingMeta;
  frames: StoredFrame[];
  temps: TempEventRecord[];
  manifest: Record<string, any>;
  files: Record<string, Uint8Array>;
  zip: Uint8Array;
  csv: Awaited<ReturnType<typeof runCsv>>;
}

async function recordFlow(input: { variant: BoardVariant; profile: ProfileKey | 'legacy'; targetFrames?: number; rateText?: string }): Promise<RecordedFlow> {
  const board = await addBoard(input.variant, input.rateText);
  if (input.profile !== 'legacy') {
    await chooseStrategy(board.id, input.profile);
  } else if (board.rateText !== '100') {
    wb.setBoardRateText(board.id, '100');
  }
  const started = await wb.startAcquisition(board.id, { silent: true });
  expect(started.ok, 'start acquisition').toBe(true);
  await waitFor(() => (wb.findBoard(board.id)?.framesReceived ?? 0) >= 3, 6000, 'pre-recording frames');
  const sessionBefore = plain(wb.findBoard(board.id)!.session);
  expect(await wb.startRecording(board.id), 'start recording').toBe(true);
  const recId = wb.recordings[0]!.id;
  const target = input.targetFrames ?? 6;
  await waitFor(() => (wb.recordings.find((r) => r.id === recId)?.frameCount ?? 0) >= target, 8000, 'recorded frames');
  if (input.profile !== 'legacy') {
    await wb.refreshProfileStatus(board.id);
    const b = wb.findBoard(board.id)!;
    expect(b.profileStatus, 'fresh valid 0x89').toBeTruthy();
    expect(b.profileStatusRemote, 'active 0x89 is local, not remote').toBe(false);
    expect(b.profileStatusProblem, 'no 0x89 problem for valid response').toBeNull();
  }
  const stop = await wb.stopBoard(board.id, { silent: true });
  expect(stop.ok, 'stop board').toBe(true);
  await waitFor(() => wb.recordings.some((r) => r.id === recId && r.status !== 'recording'), 5000, 'draft finalized');
  const meta = wb.recordings.find((r) => r.id === recId)!;
  const built = await wb.buildCsvSourceForRecording(recId);
  const frames = built.frames;
  const temps = built.temps;
  const csvRun = await runCsv(built.source, { content: 'full_array', layout: 'wide' }, 'record_check');
  const archive = csv.buildWebRecordingArchive(meta, frames, temps);
  const files = rec.archiveToFiles(archive);
  const zip = rec.archiveToZip(archive);
  return { board, recId, meta, frames, temps, manifest: archive.manifest as Record<string, any>, files, zip, csv: csvRun };
}

function assertFrameTimestamps(frames: StoredFrame[], meta: RecordingMeta, periodUs: number, label: string): void {
  expect(frames.length, label + ' frames').toBeGreaterThanOrEqual(2);
  const first = frames[0]!;
  const last = frames[frames.length - 1]!;
  expect(first.index, label + ' first recording index').toBe(0);
  expect(first.hostRelUs, label + ' first host-relative time').toBe(0);
  expect(meta.firstHostEpochUs, label + ' first host epoch').toBe(first.hostEpochUs);
  expect(meta.lastHostEpochUs, label + ' last host epoch').toBe(last.hostEpochUs);
  expect(meta.lastHostRelUs, label + ' last host-relative time').toBe(last.hostRelUs);
  expect(first.hostEpochUs, label + ' real host epoch').toBeGreaterThan(1_700_000_000_000_000);
  expect(meta.session.startedEpochUs, label + ' session epoch').toBeGreaterThan(1_700_000_000_000_000);
  expect(meta.firstHostEpochUs - meta.session.startedEpochUs, label + ' recording begins after session start').toBeGreaterThanOrEqual(0);
  expect(meta.firstHostEpochUs - meta.session.startedEpochUs, label + ' recording begins shortly after session start').toBeLessThan(5_000_000);
  let exactSteps = 0;
  for (let i = 1; i < frames.length; i++) {
    const prev = frames[i - 1]!;
    const cur = frames[i]!;
    expect(cur.index, label + ' recording index').toBe(i);
    expect(cur.seq, label + ' seq').toBe((prev.seq + 1) >>> 0);
    const deltaUs = (cur.deviceUsRaw - prev.deviceUsRaw) >>> 0;
    expect(deltaUs % periodUs, label + ' t_us step is a group period').toBe(0);
    expect(deltaUs, label + ' t_us step').toBeGreaterThanOrEqual(periodUs);
    if (deltaUs === periodUs) exactSteps++;
    expect(cur.deviceUsRaw, label + ' t_us monotonic').toBeGreaterThan(prev.deviceUsRaw);
    expect(cur.deviceUsRaw, label + ' device clock is not host epoch').toBeLessThan(100_000_000);
    expect(cur.hostRelUs, label + ' host-relative monotonic').toBeGreaterThanOrEqual(prev.hostRelUs);
    expect(cur.hostEpochUs, label + ' host epoch monotonic').toBeGreaterThanOrEqual(prev.hostEpochUs);
    const hostDelta = cur.hostRelUs - prev.hostRelUs;
    const epochDelta = cur.hostEpochUs - prev.hostEpochUs;
    expect(Math.abs(epochDelta - hostDelta), label + ' host clocks aligned').toBeLessThanOrEqual(5000);
  }
  expect(exactSteps, label + ' exact group-head steps').toBeGreaterThanOrEqual(Math.max(1, frames.length - 2));
}

function expectedRateProfile(spec: typeof PROFILES[ProfileKey] | LegacySpec) {
  return {
    strategy: spec.strategy, id: spec.profileId, n: spec.n, mode: spec.mode, flags: spec.flags,
    table_version: spec.tableVersion, actual_mhz: spec.mhz, actual_hz: spec.hz,
    span_us: spec.spanUs, integ_ns: spec.integNs, polarity: spec.polarity,
    timestamp_meaning: 'group_first_scan_start',
  };
}
type LegacySpec = {
  profileId: 0; n: 1; flags: 0; mode: 2; mhz: 100000; spanUs: 0; integNs: 0; strategy: 'low-latency';
  polarity: 'bipolar'; hz: 100; tableVersion: 0; periodUs: 10000;
};
const LEGACY_SPEC: LegacySpec = {
  profileId: 0, n: 1, flags: 0, mode: 2, mhz: 100000, spanUs: 0, integNs: 0, strategy: 'low-latency',
  polarity: 'bipolar', hz: 100, tableVersion: 0, periodUs: 10000,
};

function assertProfileSessionAndCsv(run: Awaited<ReturnType<typeof runCsv>>, spec: typeof PROFILES[ProfileKey] | LegacySpec, label: string): void {
  const meta = run.metadata;
  expect(meta.record.session, label + ' CSV session').toMatchObject({
    strategy: spec.strategy,
    acquisition_profile_id: spec.profileId,
    acquisition_profile_n: spec.n,
    acquisition_profile_mode: spec.mode,
    acquisition_profile_flags: spec.flags,
    acquisition_profile_span_us: spec.spanUs,
    acquisition_profile_integ_ns: spec.integNs,
    acquisition_profile_table_version: spec.tableVersion,
    acquisition_profile_actual_mhz: spec.mhz,
    polarity: spec.polarity,
    timestamp_meaning: 'group_first_scan_start',
    mhz_req: spec.mhz,
    mhz_ack: spec.mhz,
  });
  expect(meta.record.rate.profile, label + ' rate.profile').toEqual(expectedRateProfile(spec));
  expect(meta.record.rate.requested_hz, label + ' requested_hz').toBe(spec.hz);
  expect(meta.record.rate.ack_hz, label + ' ack_hz').toBe(spec.hz);
  expect(meta.export.rate.profile, label + ' export rate.profile').toEqual(meta.record.rate.profile);
  expect(meta.record.session, label + ' no hardware mapping collision').not.toHaveProperty('profile_id');
}

async function assertReplayAndImport(flow: RecordedFlow, spec: typeof PROFILES[ProfileKey] | LegacySpec, label: string): Promise<void> {
  // Replay: loaded frames keep stored t_us/host times; replay current-frame CSV keeps V1.1 profile fields.
  expect(await wb.openRecording(flow.recId), label + ' open replay').toBe(true);
  expect(wb.replay.active, label + ' replay active').toBe(true);
  expect(wb.replay.meta?.id, label + ' replay id').toBe(flow.recId);
  expect(wb.replay.frames.length, label + ' replay frame count').toBe(flow.frames.length);
  const replayFrame = wb.currentReplayFrame.value!;
  expect(replayFrame.deviceUsRaw, label + ' replay t_us').toBe(flow.frames[0]!.deviceUsRaw);
  expect(replayFrame.hostRelUs, label + ' replay host rel').toBe(flow.frames[0]!.hostRelUs);
  expect(replayFrame.hostEpochUs, label + ' replay host epoch').toBe(flow.frames[0]!.hostEpochUs);
  expect(replayFrame.codes.length, label + ' replay code count').toBe(144);
  const replaySource = wb.buildCurrentCsvSourceForTarget({ target: 'replay' });
  const replayRun = await runCsv(replaySource.source, { content: 'frame', layout: 'wide' }, 'replay_frame');
  expect(replayRun.metadata.record.frozen, label + ' replay CSV frozen').toBe(true);
  assertProfileSessionAndCsv(replayRun, spec, label + ' replay');
  const replayLines = csvLinesOf(replayRun);
  expect(replayLines.length, label + ' replay CSV lines').toBe(3);
  const replayRow = replayLines[1]!.split(',');
  expect(replayRow[2], label + ' replay CSV t_us').toBe(String(replayFrame.deviceUsRaw));
  expect(replayRow[4], label + ' replay CSV host_utc').toBe(csv.formatIsoUtcNs(BigInt(replayFrame.hostEpochUs) * 1000n));
  if (spec.tableVersion > 0) {
    expect(replayRun.metadata.record.profile_status, label + ' replay profile_status').toEqual(rec.profileStatusToDict(flow.meta.profileStatus));
  } else {
    expect(replayRun.metadata.record, label + ' legacy replay has no profile_status').not.toHaveProperty('profile_status');
  }
  expect(replayRun.metadata.record.anomalies, label + ' replay anomalies').toEqual(flow.manifest.anomalies);
  wb.exitReplay();
  // Archive roundtrip + desktop-style import: every frame and metadata block survives unchanged.
  const back = rec.readRecordingArchive(flow.files, { name: 'record-check', verifyFrames: true });
  expect(back.index.length, label + ' archive index rows').toBe(flow.frames.length);
  expect(back.frames.length, label + ' archive raw bytes').toBe(flow.frames.length * 306);
  expect(back.manifest, label + ' archive manifest').toEqual(flow.manifest);
  expect(rec.verifyRecordingArchive(back).ok, label + ' archive integrity').toBe(true);
  for (let i = 0; i < flow.frames.length; i++) {
    const f = flow.frames[i]!;
    const e = back.index[i]!;
    expect(e, label + ' index entry ' + i).toMatchObject({ i: f.index, seq: f.seq, us: f.deviceUsRaw });
    expect(e.recvMonoNs, label + ' index recvMonoNs ' + i).toBe(BigInt(f.hostRelUs) * 1000n);
    expect(e.recvUnixNs, label + ' index recvUnixNs ' + i).toBe(BigInt(f.hostEpochUs) * 1000n);
  }
  expect(back.index[0]!.recvMonoNs, label + ' first index is recording origin').toBe(0n);
  const zipped = rec.readRecordingZip(flow.zip, { name: 'record-check', verifyFrames: true });
  expect(zipped.index.length, label + ' zip index rows').toBe(flow.frames.length);
  expect(zipped.manifest, label + ' zip manifest').toEqual(flow.manifest);
  const imported = csv.importArchiveToLocal(zipped, 'imported', 'zip');
  expect(imported.frames.length, label + ' imported frames').toBe(flow.frames.length);
  expect(imported.meta.session, label + ' imported session').toMatchObject({
    profileId: spec.profileId, profileN: spec.n, profileFlags: spec.flags, strategy: spec.strategy,
    polarity: spec.polarity, actualMhz: spec.mhz, spanUs: spec.spanUs, integNs: spec.integNs, tableVersion: spec.tableVersion,
  });
  expect(csv.buildWebManifest(imported.meta), label + ' imported manifest verbatim').toEqual(flow.manifest);
  const importedRun = await runCsv(csv.buildWebRecordingCsvSource(imported.meta, imported.frames, imported.temps), { content: 'full_array', layout: 'wide' }, 'imported');
  assertProfileSessionAndCsv(importedRun, spec, label + ' imported');
  expect(importedRun.metadata.record.anomalies, label + ' imported anomalies').toEqual(flow.manifest.anomalies);
  if (spec.tableVersion > 0) {
    expect(importedRun.metadata.record.profile_status, label + ' imported profile_status').toEqual(flow.manifest.profile_status);
  } else {
    expect(importedRun.metadata.record, label + ' imported legacy no profile_status').not.toHaveProperty('profile_status');
  }
}

// ---------------------------------------------------------------------------
// Manual recording projection for direct runtime tests / 直接运行时测试用的录制投影
// ---------------------------------------------------------------------------
function makeRecordingMeta(board: BoardSnapshot, session: SessionSnapshot, frames: StoredFrame[], profileStatus: ProfileStatus | null, anomalies: RecordingAnomalies, endReason: string): RecordingMeta {
  const first = frames[0]!;
  const last = frames[frames.length - 1]!;
  return {
    id: 'rec_projection', blobId: 'rec_projection', format: 'arrayreader.web.recording/1', status: 'draft', origin: 'web',
    name: 'projection', notes: '', createdAt: '2027-01-01T00:00:00.000Z', endedAt: '2027-01-01T00:00:01.000Z',
    sourceKind: 'sim', simulated: true, board, session, mapping: null, tempSources: [],
    frameCount: frames.length, droppedFrames: 0, durationSeconds: last.hostRelUs / 1e6,
    firstHostRelUs: first.hostRelUs, lastHostRelUs: last.hostRelUs,
    firstHostEpochUs: first.hostEpochUs, lastHostEpochUs: last.hostEpochUs,
    startDeviceUsRaw: first.deviceUsRaw, lastDeviceUsRaw: last.deviceUsRaw,
    estimatedBytes: frames.length * 418, defaultColumns: 5 + 144, dataLength: 288,
    firstFrameIndex: first.index, lastFrameIndex: last.index,
    anomalies, profileStatus,
  };
}

function projectRuntimeRecording(h: RuntimeHarness, profileStatusOverride?: ProfileStatus | null): { meta: RecordingMeta; frames: StoredFrame[]; manifest: Record<string, any> } {
  const capturedStatus = profileStatusOverride === undefined ? h.runtime.profileStatus : profileStatusOverride;
  expect(h.runtime.info, 'runtime info').toBeTruthy();
  const boardState = { id: 'record-check', sourceKind: 'sim', role: 1, label: 'record-check', info: h.runtime.info } as unknown as BoardState;
  const boardSnap = wb.boardSnapshotFromRuntime(boardState);
  const sessionSnap = wb.sessionSnapshotFromRuntime(boardState, h.runtime.activeSession ?? h.runtime.lastSession)!;
  expect(sessionSnap, 'session snapshot').toBeTruthy();
  // Mirror handleLiveFrame: recording-relative host time, all frames in order.
  const origin = h.frames[0]!.hostRelUs;
  const frames: StoredFrame[] = h.frames.map((f, i) => ({
    index: i, seq: f.seq, deviceUsRaw: f.deviceUsRaw,
    hostRelUs: Math.max(0, f.hostRelUs - origin), hostEpochUs: f.hostEpochUs, codes: f.codes.slice(),
  }));
  expect(frames.length, 'projected frames').toBeGreaterThanOrEqual(2);
  const anomalies = rec.emptyAnomalies();
  for (const f of frames) rec.addFrameAnomalies(anomalies, f.codes);
  const finished = rec.finishAnomalies(anomalies, {
    endReason: 'user_stop', fault: 0, droppedFrames: 0, invalidFrames: 0,
    profileStatus: capturedStatus,
  });
  const meta = makeRecordingMeta(boardSnap, sessionSnap, frames, capturedStatus, finished, 'user_stop');
  const archive = csv.buildWebRecordingArchive(meta, frames, []);
  return { meta, frames, manifest: archive.manifest as Record<string, any> };
}

// ---------------------------------------------------------------------------
// Lifecycle / 生命周期
// ---------------------------------------------------------------------------
beforeAll(async () => {
  installLocalStorage();
  wb = await import('../../src/app/workbench');
  ui = await import('../../src/app/ui');
  await wb.initialize();
});

afterEach(async () => {
  if (wb) {
    for (const b of wb.boards.slice()) {
      if (b.state === 'acquiring' || b.state === 'single') {
        try { await wb.stopBoard(b.id, { silent: true }); } catch { /* best effort */ }
      }
    }
    try { wb.exitReplay(); } catch { /* best effort */ }
    try { wb.releasingAllForDispose(); } catch { /* best effort */ }
  }
  if (ui) ui.settings.experimentalProfiles = false;
  for (const rt of activeRuntimes.splice(0)) {
    try { await rt.disconnect(); } catch { /* best effort */ }
  }
  activeTransports.splice(0);
});

afterAll(() => {
  try { wb?.releasingAllForDispose(); } catch { /* best effort */ }
});

// ===========================================================================
// 1. Recording -> stop -> replay -> archive -> import -> CSV (precision/F/U/legacy)
//    录制→停止→重放→归档→导入→CSV（精度/F/U/旧 1.0.2）
// ===========================================================================
describe('recording -> stop -> replay/archive/CSV metadata (V1.1 + legacy 1.0.2)', () => {
  it('precision ID4 100Hz x5 keeps ID/N/polarity/mHz/span/integ/table and real timestamps through replay, archive, import and CSV', async () => {
    const flow = await recordFlow({ variant: 'h743', profile: 'precision', targetFrames: 6 });
    const spec = PROFILES.precision;
    const meta = flow.meta;
    expect(meta.status, 'draft status after stop').toBe('draft');
    expect(meta.frameCount, 'stored frame count').toBeGreaterThanOrEqual(6);
    expect(flow.frames.length, 'DB frames').toBe(meta.frameCount);
    expect(meta.session, 'frozen session fields').toMatchObject({
      sid: 9, mode: 2, direction: 'FWD', requestedMhz: 100000, ackMhz: 100000, single: false,
      strategy: 'precision', profileId: 4, profileN: 5, profileFlags: 4, tableVersion: 1,
      spanUs: 9920, integNs: 51000, actualMhz: 100000, polarity: 'bipolar',
    });
    expect(meta.session.startedUtc, 'host start time').toMatch(/Z$/);
    expect(meta.board, 'board identity').toMatchObject({
      target: 2, observed: 2, identityStatus: 1, layoutId: 1, devId: 0x0450, revId: 0x2003,
      flashKiB: 2048, protocolVersion: '1.1', boot: 123,
    });
    expect(meta.profileStatus, 'stop-time active 0x89 snapshot').toMatchObject({
      boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000,
    });
    expect(meta.profileStatus!.matricesTotal, 'matrices >= recorded frames x N').toBeGreaterThanOrEqual(flow.frames.length * spec.n);
    expect(meta.profileStatus!.discardedGroups).toBe(0);
    expect(meta.profileStatus!.invalidPoints).toBe(0);
    expect(meta.profileStatus!.txHighWater).toBeGreaterThanOrEqual(1);
    expect(meta.profileStatus!.maxConvertUs).toBeGreaterThan(0);
    expect(meta.anomalies, 'recording anomalies combine R16/frames + 0x89 counters').toMatchObject({
      saturated: 0, overrange: 0, invalid: 0, reserved: 0, droppedFrames: meta.droppedFrames, invalidFrames: 0,
      fault: 0, endReason: 'board_stop',
      discardedGroups: meta.profileStatus!.discardedGroups, matricesTotal: meta.profileStatus!.matricesTotal,
      invalidPoints: meta.profileStatus!.invalidPoints,
    });
    expect(meta.anomalies, 'display skips are never mixed into data anomalies').not.toHaveProperty('displaySkipped');
    assertFrameTimestamps(flow.frames, meta, spec.periodUs, 'precision');
    // Archive manifest: acquisition profile block and 0x89 block stay separate.
    const manifest = flow.manifest;
    expect(manifest.schema).toBe('arrayreader.recording/1');
    expect(manifest.time_base).toEqual({ host: 'monotonic_ns', device: 'microseconds_u32_wrapping' });
    expect(manifest.counts, 'manifest counts').toMatchObject({ frames: flow.frames.length, data_frames: flow.frames.length, index_rows: flow.frames.length, gaps: 0 });
    expect(manifest.board, 'manifest board').toMatchObject({
      target: 2, observed: 2, identity_status: 1, layout_id: 1, dev_id: 0x0450, rev_id: 0x2003,
      flash_kib: 2048, protocol_version: '1.1', identity_consistent: true, identity_conflict: false,
    });
    expect(manifest.board.identity, 'manifest identity doc').toEqual({
      target: 2, observed: 2, status: 1, flash_kib: 2048, dev_id: 0x0450, rev_id: 0x2003, layout_id: 1,
      consistent: true, conflict: false,
    });
    expect(manifest.session, 'manifest session').toMatchObject({
      sid: 9, boot: 123, mode: 2, mhz_req: 100000, mhz_ack: 100000, direction: 'FWD',
      strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5,
      acquisition_profile_mode: 2, acquisition_profile_flags: 4,
      acquisition_profile_span_us: 9920, acquisition_profile_integ_ns: 51000,
      acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: 100000,
      polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start', layout_id: 1, identity_status: 1,
    });
    expect(manifest.session, 'hardware mapping profile keys stay unused').not.toHaveProperty('profile_id');
    expect(manifest.session).not.toHaveProperty('profile_n');
    expect(manifest.profile_status, 'manifest 0x89 block').toEqual(rec.profileStatusToDict(meta.profileStatus));
    expect(manifest.anomalies, 'manifest anomalies').toEqual(rec.anomaliesToDict(meta.anomalies));
    expect(manifest.end_reason).toBe('board_stop');
    // CSV metadata: session/rate.profile/anomalies/profile_status + CSV data row timing.
    const csvMeta = flow.csv.metadata;
    assertProfileSessionAndCsv(flow.csv, spec, 'precision');
    expect(csvMeta.record.board, 'CSV board identity').toMatchObject({
      target: 2, observed: 2, identity_status: 1, layout_id: 1, dev_id: 0x0450, rev_id: 0x2003,
      flash_kib: 2048, protocol_version: '1.1', identity_consistent: true, identity_conflict: false,
    });
    expect(csvMeta.record.board.identity).toEqual(manifest.board.identity);
    expect(csvMeta.record.anomalies, 'CSV anomalies').toEqual(manifest.anomalies);
    expect(csvMeta.record.profile_status, 'CSV 0x89 block').toEqual(manifest.profile_status);
    expect(csvMeta.export.row_count.data_rows, 'CSV data rows = stored frames').toBe(flow.frames.length);
    const lines = csvLinesOf(flow.csv);
    expect(lines.length, 'header + all frames + trailing CRLF').toBe(flow.frames.length + 2);
    expect(lines[0]!.split(',').length, '12x12 wide CSV columns').toBe(5 + 144);
    const firstRow = lines[1]!.split(',');
    const lastRow = lines[flow.frames.length]!.split(',');
    expect(firstRow.slice(0, 5), 'first CSV timing columns').toEqual([
      '0', String(flow.frames[0]!.seq), String(flow.frames[0]!.deviceUsRaw), '0.000000',
      csv.formatIsoUtcNs(BigInt(flow.frames[0]!.hostEpochUs) * 1000n),
    ]);
    expect(lastRow.slice(0, 5), 'last CSV timing columns').toEqual([
      String(flow.frames.length - 1), String(flow.frames[flow.frames.length - 1]!.seq),
      String(flow.frames[flow.frames.length - 1]!.deviceUsRaw),
      (flow.frames[flow.frames.length - 1]!.hostRelUs / 1e6).toFixed(6),
      csv.formatIsoUtcNs(BigInt(flow.frames[flow.frames.length - 1]!.hostEpochUs) * 1000n),
    ]);
    await assertReplayAndImport(flow, spec, 'precision');
    // After STOP the auto-refreshed idle 0x89 (0/0/0) must not be paired with the last precision session in current-frame CSV.
    await waitFor(() => {
      const b = wb.findBoard(flow.board.id);
      return b?.state === 'idle' && b.profileStatus?.id === 0 && b.profileStatus?.n === 0 && b.profileStatus?.actualMhz === 0;
    }, 5000, 'idle 0x89 after stop');
    const idleBoard = wb.findBoard(flow.board.id)!;
    expect(idleBoard.profileStatusRemote, 'idle snapshot is local idle, not remote').toBe(false);
    expect(idleBoard.profileStatusProblem).toBeNull();
    expect(idleBoard.lastSession, 'last session kept for history').toMatchObject({ profileId: 4, profileN: 5, actualMhz: 100000 });
    const sourceBoard = wb.findBoard(flow.board.id)!;
    const sourceFrame = sourceBoard.displayFrame ?? sourceBoard.latestFrame!;
    expect(sourceFrame, 'current frame available after stop').toBeTruthy();
    const current = wb.buildCurrentCsvSourceForTarget({ target: 'board', boardId: flow.board.id });
    const currentRun = await runCsv(current.source, { content: 'frame', layout: 'wide' }, 'current_after_stop');
    const currentMeta = currentRun.metadata;
    expect(currentMeta.record.frozen, 'current frame frozen').toBe(true);
    expect(currentMeta.record.session, 'current frame uses last session fields').toMatchObject({
      strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar',
    });
    expect(currentMeta.record.profile_status, 'idle 0x89 must be omitted after STOP').toBeUndefined();
    expect(currentMeta.record, 'current frame carries no 0x89 counters').not.toHaveProperty('profile_status');
    expect(currentMeta.record.anomalies, 'current-frame anomalies are frame-local').toMatchObject({ end_reason: 'current_frame' });
    expect(currentMeta.record.anomalies).not.toHaveProperty('matrices_total');
    expect(currentMeta.record.rate.profile, 'current frame rate.profile still describes last session').toEqual(expectedRateProfile(spec));
    const currentRow = csvLinesOf(currentRun)[1]!.split(',');
    expect(currentRow[2], 'current-frame CSV t_us').toBe(String(sourceFrame.deviceUsRaw));
    expect(currentRow[4], 'current-frame CSV host_utc').toBe(csv.formatIsoUtcNs(BigInt(sourceFrame.hostEpochUs) * 1000n));
    expect(currentRun.metadata.export.row_count.data_rows).toBe(1);
  });

  it('F ID8 975.609Hz x1 bipolar and U ID9 1876.172Hz x1 unipolar keep polarity/N/mHz/table and real group-head t_us', async () => {
    for (const key of ['highSpeed', 'extreme'] as const) {
      const spec = PROFILES[key];
      const flow = await recordFlow({ variant: 'h743-exp', profile: key, targetFrames: 6 });
      const meta = flow.meta;
      expect(meta.session, key + ' session').toMatchObject({
        strategy: spec.strategy, profileId: spec.profileId, profileN: spec.n, profileFlags: spec.flags,
        mode: spec.mode, tableVersion: 1, spanUs: spec.spanUs, integNs: spec.integNs, actualMhz: spec.mhz, polarity: spec.polarity,
      });
      expect(meta.board, key + ' identity').toMatchObject({ target: 2, observed: 2, identityStatus: 1, layoutId: 1, flashKiB: 2048, protocolVersion: '1.1' });
      expect(meta.profileStatus, key + ' 0x89 snapshot').toMatchObject({ boot: 123, tableVersion: 1, id: spec.profileId, n: spec.n, actualMhz: spec.mhz });
      expect(meta.profileStatus!.matricesTotal, key + ' matrices').toBeGreaterThanOrEqual(flow.frames.length);
      expect(meta.anomalies, key + ' anomalies include 0x89 counters').toMatchObject({
        matricesTotal: meta.profileStatus!.matricesTotal, discardedGroups: meta.profileStatus!.discardedGroups, invalidPoints: meta.profileStatus!.invalidPoints,
        endReason: 'board_stop',
      });
      assertFrameTimestamps(flow.frames, meta, spec.periodUs, key);
      const manifest = flow.manifest;
      expect(manifest.session, key + ' manifest session').toMatchObject({
        strategy: spec.strategy, acquisition_profile_id: spec.profileId, acquisition_profile_n: spec.n,
        acquisition_profile_mode: spec.mode, acquisition_profile_flags: spec.flags,
        acquisition_profile_span_us: spec.spanUs, acquisition_profile_integ_ns: spec.integNs,
        acquisition_profile_table_version: 1, acquisition_profile_actual_mhz: spec.mhz,
        polarity: spec.polarity, timestamp_meaning: 'group_first_scan_start',
      });
      expect(manifest.profile_status, key + ' manifest 0x89').toEqual(rec.profileStatusToDict(meta.profileStatus));
      expect(manifest.anomalies, key + ' manifest anomalies').toEqual(rec.anomaliesToDict(meta.anomalies));
      assertProfileSessionAndCsv(flow.csv, spec, key);
      const lines = csvLinesOf(flow.csv);
      expect(lines.length, key + ' CSV rows').toBe(flow.frames.length + 2);
      expect(lines[0]!.split(',').length, key + ' CSV columns').toBe(5 + 144);
      expect(lines[1]!.split(',')[2], key + ' CSV t_us').toBe(String(flow.frames[0]!.deviceUsRaw));
      expect(lines[1]!.split(',')[4], key + ' CSV host_utc').toBe(csv.formatIsoUtcNs(BigInt(flow.frames[0]!.hostEpochUs) * 1000n));
      await assertReplayAndImport(flow, spec, key);
      ui.settings.experimentalProfiles = false;
    }
  });

  it('legacy 1.0.2 low-latency keeps protocolVersion 1.0, no guessed identity/0x89, and the agreed legacy session keys', async () => {
    const flow = await recordFlow({ variant: 'legacy102', profile: 'legacy', targetFrames: 5, rateText: '100' });
    const spec = LEGACY_SPEC;
    const meta = flow.meta;
    expect(flow.board.info, 'legacy info').toMatchObject({ firmwareVersion: '1.0.2', identityPresent: false, profileTablePresent: false });
    expect(meta.session, 'legacy session fields').toMatchObject({
      sid: 9, mode: 2, direction: 'FWD', requestedMhz: 100000, ackMhz: 100000, single: false,
      strategy: 'low-latency', profileId: 0, profileN: 1, profileFlags: 0, tableVersion: 0,
      spanUs: 0, integNs: 0, actualMhz: 100000, polarity: 'bipolar',
    });
    expect(meta.board, 'legacy board identity is not guessed').toMatchObject({ protocolVersion: '1.0' });
    for (const k of ['target', 'observed', 'identityStatus', 'layoutId', 'devId', 'revId', 'flashKiB'] as const) {
      expect(meta.board[k], 'legacy board must not invent ' + k).toBeUndefined();
    }
    expect(meta.profileStatus, 'legacy firmware has no 0x89').toBeNull();
    expect(meta.anomalies, 'legacy anomalies have no 0x89 counters').toMatchObject({
      saturated: 0, overrange: 0, invalid: 0, reserved: 0, droppedFrames: 0, invalidFrames: 0, fault: 0, endReason: 'board_stop',
    });
    for (const k of ['discardedGroups', 'matricesTotal', 'invalidPoints'] as const) {
      expect(meta.anomalies, 'legacy anomalies must not invent ' + k).not.toHaveProperty(k);
    }
    assertFrameTimestamps(flow.frames, meta, spec.periodUs, 'legacy');
    const manifest = flow.manifest;
    expect(manifest.board, 'legacy manifest board').toMatchObject({ protocol_version: '1.0' });
    expect(manifest.session.boot, 'legacy manifest session boot').toBe(123);
    for (const k of ['target', 'observed', 'identity_status', 'layout_id', 'dev_id', 'rev_id', 'flash_kib', 'identity', 'identity_consistent', 'identity_conflict']) {
      expect(manifest.board, 'legacy manifest board must not add ' + k).not.toHaveProperty(k);
    }
    expect(manifest.session, 'legacy manifest session keeps agreed low-latency keys').toMatchObject({
      strategy: 'low-latency', acquisition_profile_id: 0, acquisition_profile_n: 1, acquisition_profile_mode: 2,
      acquisition_profile_flags: 0, acquisition_profile_span_us: 0, acquisition_profile_integ_ns: 0,
      acquisition_profile_table_version: 0, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar',
      timestamp_meaning: 'group_first_scan_start',
    });
    expect(manifest, 'legacy manifest has no profile_status').not.toHaveProperty('profile_status');
    expect(manifest.anomalies, 'legacy manifest anomalies').toEqual(rec.anomaliesToDict(meta.anomalies));
    expect(manifest.anomalies).not.toHaveProperty('discarded_groups');
    expect(manifest.anomalies).not.toHaveProperty('matrices_total');
    expect(manifest.anomalies).not.toHaveProperty('invalid_points');
    const csvMeta = flow.csv.metadata;
    assertProfileSessionAndCsv(flow.csv, spec, 'legacy');
    expect(csvMeta.record.board, 'legacy CSV board').toMatchObject({ protocol_version: '1.0' });
    for (const k of ['target', 'observed', 'identity', 'identity_status', 'layout_id', 'dev_id', 'rev_id', 'flash_kib', 'identity_consistent', 'identity_conflict']) {
      expect(csvMeta.record.board, 'legacy CSV board must not add ' + k).not.toHaveProperty(k);
    }
    expect(csvMeta.record, 'legacy CSV has no profile_status').not.toHaveProperty('profile_status');
    expect(csvMeta.record.anomalies, 'legacy CSV anomalies').toEqual(manifest.anomalies);
    const lines = csvLinesOf(flow.csv);
    expect(lines.length).toBe(flow.frames.length + 2);
    expect(lines[1]!.split(',')[2]).toBe(String(flow.frames[0]!.deviceUsRaw));
    await assertReplayAndImport(flow, spec, 'legacy');
    // After STOP legacy firmware never has a 0x89 snapshot; current-frame CSV also omits it.
    const current = wb.buildCurrentCsvSourceForTarget({ target: 'board', boardId: flow.board.id });
    const currentRun = await runCsv(current.source, { content: 'frame', layout: 'wide' }, 'legacy_current');
    expect(currentRun.metadata.record.session, 'legacy current-frame session').toMatchObject({ strategy: 'low-latency', acquisition_profile_id: 0, acquisition_profile_n: 1, polarity: 'bipolar' });
    expect(currentRun.metadata.record, 'legacy current-frame has no profile_status').not.toHaveProperty('profile_status');
    expect(currentRun.metadata.record.anomalies, 'legacy current-frame anomalies').toMatchObject({ end_reason: 'current_frame' });
  });
});

// ===========================================================================
// 2. 0x89 semantic defense at the runtime layer / 运行时层 0x89 语义防御
// ===========================================================================
describe('0x89 semantics: local session validation, remote hints and idle/legacy/single rules', () => {
  it('accepts valid 0x89 for precision/F/U/legacy/single and never mutates session fields or timestamps', async () => {
    const cases: Array<{ name: string; board: () => SimBoard; start: Parameters<BoardRuntime['start']>[0]; expected: Partial<ProfileStatus>; minFrames: number }> = [
      { name: 'precision ID4', board: () => makeL1V11Sim({ withTemp: false }), start: { mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 }, expected: { id: 4, n: 5, actualMhz: 100000 }, minFrames: 4 },
      { name: 'F ID8', board: () => makeL1V11Sim({ experimental: true, withTemp: false }), start: { mode: 3, direction: 1, requestedMhz: 975609, single: false, strategy: 'high-speed', profileId: 8, experimentalAck: true }, expected: { id: 8, n: 1, actualMhz: 975609 }, minFrames: 4 },
      { name: 'U ID9', board: () => makeL1V11Sim({ experimental: true, withTemp: false }), start: { mode: 4, direction: 1, requestedMhz: 1876172, single: false, strategy: 'extreme', profileId: 9, experimentalAck: true }, expected: { id: 9, n: 1, actualMhz: 1876172 }, minFrames: 4 },
      { name: 'legacy continuous', board: () => makeL1V11Sim({ withTemp: false }), start: { mode: 2, direction: 1, requestedMhz: 500000, single: false }, expected: { id: 0, n: 1, actualMhz: 500000 }, minFrames: 2 },
    ];
    for (const c of cases) {
      const h = createRuntimeHarness(c.board());
      expect((await h.runtime.connect()).ok, c.name + ' connect').toBe(true);
      const started = await h.runtime.start(c.start);
      expect(started.ok, c.name + ' start').toBe(true);
      await waitFor(() => h.frames.length >= c.minFrames, 5000, c.name + ' frames');
      const before = plain(sessionIdentity(h.runtime.activeSession));
      const probe = await h.runtime.requestProfileStatus();
      expect(probe.ok, c.name + ' valid 0x89').toBe(true);
      expect(probe.status, c.name + ' 0x89 fields').toMatchObject({ boot: 123, tableVersion: 1, ...c.expected });
      expect(h.runtime.profileStatus, c.name + ' snapshot accepted').toEqual(probe.status);
      expect(h.runtime.profileStatusProblem, c.name + ' no problem').toBeNull();
      expect(h.runtime.profileStatusRemote, c.name + ' local snapshot is not remote').toBe(false);
      expect(plain(sessionIdentity(h.runtime.activeSession)), c.name + ' session unchanged by 0x89').toEqual(before);
      expect(h.runtime.state, c.name + ' still acquiring').toBe('acquiring');
      expect((await h.runtime.stop()).ok, c.name + ' stop').toBe(true);
      expect(h.runtime.profileStatus, c.name + ' snapshot cleared on stop').toBeNull();
      expect(h.runtime.lastSession, c.name + ' last session kept').toMatchObject(c.name === 'legacy continuous' ? { strategy: 'low-latency', profileId: 0, profileN: 1, actualMhz: 500000 } : { profileId: c.expected.id, profileN: c.expected.n, actualMhz: c.expected.actualMhz });
      const idle = await h.runtime.requestProfileStatus();
      expect(idle.ok, c.name + ' idle 0x89').toBe(true);
      expect(idle.status, c.name + ' idle fields').toMatchObject({ boot: 123, tableVersion: 1, id: 0, n: 0, actualMhz: 0 });
      expect(h.runtime.profileStatusRemote, c.name + ' idle snapshot is local').toBe(false);
      await h.runtime.disconnect();
      expect(h.runtime.state, c.name + ' disconnected').toBe('disconnected');
    }
    // Active single: 0x89 reports id=0, n=1, actual_mhz=0 and header sid=session sid; deterministic manual poll keeps it active.
    const single = createRuntimeHarness(makeL1V11Sim({ withTemp: false }), { autoPoll: false });
    single.board.poll(0); // freeze simulator clock so 0x09 writes cannot complete the single read early
    expect((await single.runtime.connect()).ok).toBe(true);
    const startedSingle = await single.runtime.start({ mode: 2, direction: 1, requestedMhz: 0, single: true, strategy: 'precision', profileId: 4 });
    expect(startedSingle).toMatchObject({ ok: true, strategy: 'low-latency', profileId: 0, profileN: 1, ackMhz: 0 });
    expect(single.runtime.state).toBe('single');
    const singleBefore = plain(sessionIdentity(single.runtime.activeSession));
    const singleProbe = await single.runtime.requestProfileStatus();
    expect(singleProbe.ok).toBe(true);
    expect(singleProbe.status).toMatchObject({ boot: 123, tableVersion: 1, id: 0, n: 1, actualMhz: 0 });
    expect(single.runtime.profileStatusRemote).toBe(false);
    expect(plain(sessionIdentity(single.runtime.activeSession))).toEqual(singleBefore);
    single.board.poll(10_000);
    single.transport.manualPoll();
    await waitFor(() => single.runtime.state === 'idle', 3000, 'single finished');
    expect(single.runtime.lastSession).toMatchObject({ single: true, strategy: 'low-latency', profileId: 0, profileN: 1, endReason: 'single_done' });
    const afterSingle = await single.runtime.requestProfileStatus();
    expect(afterSingle.ok).toBe(true);
    expect(afterSingle.status).toMatchObject({ id: 0, n: 0, actualMhz: 0 });
  });

  it('rejects active-session 0x89 mismatches (id/N/mHz/table/sid) wholesale without altering session, board or future frames', async () => {
    const h = createRuntimeHarness(makeL1V11Sim({ withTemp: false }));
    expect((await h.runtime.connect()).ok).toBe(true);
    expect((await h.runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 })).ok).toBe(true);
    await waitFor(() => h.frames.length >= 4, 5000, 'precision frames');
    const before = plain(sessionIdentity(h.runtime.activeSession));
    const badCases: Array<{ name: string; tamper: (s: ProfileStatus) => TamperSpec }> = [
      { name: 'ID9 N1 1876172 at active ID4', tamper: patch089({ id: 9, n: 1, actualMhz: 1876172 }) },
      { name: 'announced ID5 shape at active ID4', tamper: patch089({ id: 5, n: 4, actualMhz: 125000 }) },
      { name: 'N only', tamper: patch089({ n: 1 }) },
      { name: 'actual mHz only', tamper: patch089({ actualMhz: 99999 }) },
      { name: 'table_version', tamper: patch089({ tableVersion: 2 }) },
      { name: 'header sid', tamper: (s) => ({ status: s, sid: 10 }) },
      { name: 'bad counters with mismatched id/N/mHz', tamper: patch089({ id: 9, n: 1, actualMhz: 1876172, matricesTotal: 424242, discardedGroups: 77, invalidPoints: 7777 }) },
    ];
    for (const c of badCases) {
      h.transport.tamper = c.tamper;
      const writesBefore = h.transport.writes.slice();
      const res = await h.runtime.requestProfileStatus();
      expect(res.ok, c.name + ' rejected').toBe(false);
      expect(res.error, c.name + ' error').toMatchObject({ code: MISMATCH_CODE, key: MISMATCH_KEY });
      expect(res.error?.detail, c.name + ' detail').toBeTruthy();
      expect(h.runtime.profileStatus, c.name + ' bad snapshot not stored').toBeNull();
      expect(h.runtime.profileStatusProblem, c.name + ' problem recorded').toBeTruthy();
      expect(h.runtime.profileStatusRemote, c.name + ' not remote').toBe(false);
      expect(h.runtime.state, c.name + ' state still acquiring').toBe('acquiring');
      expect(plain(sessionIdentity(h.runtime.activeSession)), c.name + ' session fields unchanged').toEqual(before);
      expect(h.board.snapshot(), c.name + ' board session unchanged').toMatchObject({ state: 'continuous', sid: 9, profileId: 4, profileN: 5, mhz: 100000 });
      expect(h.transport.writes, c.name + ' only read-only 0x09 added').toEqual([...writesBefore, 0x09]);
    }
    // boot mismatch: rejected even though boot is the only accepted response from this board generation.
    h.transport.tamper = patch089({ boot: 124 });
    const bootRes = await h.runtime.requestProfileStatus();
    expect(bootRes.ok, 'boot mismatch rejected').toBe(false);
    expect(bootRes.error, 'boot mismatch error').toMatchObject({ code: MISMATCH_CODE, key: MISMATCH_KEY });
    expect(bootRes.error?.detail, 'boot mismatch detail').toBeTruthy();
    expect(h.runtime.profileStatus, 'boot mismatch snapshot not stored').toBeNull();
    expect(h.runtime.profileStatusProblem, 'boot mismatch problem recorded').toBeTruthy();
    expect(h.runtime.profileStatusRemote, 'boot mismatch not remote').toBe(false);
    expect(plain(sessionIdentity(h.runtime.activeSession)), 'boot mismatch session unchanged').toEqual(before);
    expect(h.runtime.state).toBe('acquiring');
    h.transport.tamper = null;
    const good = await h.runtime.requestProfileStatus();
    expect(good.ok).toBe(true);
    expect(good.status).toMatchObject({ id: 4, n: 5, actualMhz: 100000 });
    expect(h.runtime.profileStatus).toEqual(good.status);
    expect(h.runtime.profileStatusProblem).toBeNull();
    expect(h.runtime.profileStatusRemote).toBe(false);
    expect(plain(sessionIdentity(h.runtime.activeSession)), 'session untouched after bad+good 0x89').toEqual(before);
    const framesBefore = h.frames.length;
    await waitFor(() => h.frames.length >= framesBefore + 2, 2000, 'data continues after rejected 0x89');
    expect(h.frames.length).toBeGreaterThanOrEqual(framesBefore + 2);
    expect((await h.runtime.stop()).ok).toBe(true);
  });

  it('enforces idle 0x89 rules: all-zero requires sid=0; active shapes need sid!=0 and a protocol-valid shape (accepted only as remote hint)', async () => {
    const h = createRuntimeHarness(makeL1V11Sim({ withTemp: false }));
    expect((await h.runtime.connect()).ok).toBe(true);
    expect(h.runtime.state).toBe('idle');
    const idle = await h.runtime.requestProfileStatus();
    expect(idle.ok, 'idle all-zero 0x89 accepted').toBe(true);
    expect(idle.status).toMatchObject({ boot: 123, tableVersion: 1, id: 0, n: 0, actualMhz: 0 });
    expect(h.runtime.profileStatusRemote, 'idle snapshot is local').toBe(false);
    expect(h.runtime.profileStatusProblem).toBeNull();
    const badIdle: Array<{ name: string; tamper: (s: ProfileStatus) => TamperSpec }> = [
      { name: 'shape-invalid active shape (ID5 with N=1)', tamper: patch089({ id: 5, n: 1, actualMhz: 100000 }, 9) },
      { name: 'shape-invalid ID8 with N=5', tamper: patch089({ id: 8, n: 5, actualMhz: 975609 }, 9) },
      { name: 'announced active shape with header sid=0', tamper: patch089({ id: 4, n: 5, actualMhz: 100000 }, 0) },
      { name: 'all-zero snapshot with non-zero sid', tamper: (s) => ({ status: { ...s, id: 0, n: 0, actualMhz: 0 }, sid: 9 }) },
      { name: 'n=0 with actual_mhz', tamper: patch089({ id: 0, n: 0, actualMhz: 100000 }, 9) },
      { name: 'unknown profile shape', tamper: patch089({ id: 99, n: 1, actualMhz: 100000 }, 9) },
    ];
    for (const c of badIdle) {
      h.transport.tamper = c.tamper;
      const res = await h.runtime.requestProfileStatus();
      expect(res.ok, c.name + ' rejected').toBe(false);
      expect(res.error, c.name + ' error').toMatchObject({ code: MISMATCH_CODE, key: MISMATCH_KEY });
      expect(h.runtime.profileStatus, c.name + ' snapshot null').toBeNull();
      expect(h.runtime.profileStatusProblem, c.name + ' problem').toBeTruthy();
      expect(h.runtime.profileStatusRemote, c.name + ' not remote').toBe(false);
      expect(h.runtime.activeSession, c.name + ' no local session invented').toBeNull();
      expect(h.runtime.state, c.name + ' stays idle').toBe('idle');
    }
    // Remote read-only diagnostics: announced shape / legacy shape / single shape with header sid are accepted as hints only.
    const remoteShapes: Array<{ name: string; patch: Partial<ProfileStatus> }> = [
      { name: 'announced ID4 shape', patch: { id: 4, n: 5, actualMhz: 100000 } },
      { name: 'announced ID5 shape', patch: { id: 5, n: 4, actualMhz: 125000 } },
      { name: 'legacy shape', patch: { id: 0, n: 1, actualMhz: 500000 } },
      { name: 'single shape', patch: { id: 0, n: 1, actualMhz: 0 } },
    ];
    for (const c of remoteShapes) {
      h.transport.tamper = patch089(c.patch, 9);
      const res = await h.runtime.requestProfileStatus();
      expect(res.ok, c.name + ' remote hint accepted').toBe(true);
      expect(res.status, c.name + ' fields').toMatchObject(c.patch);
      expect(h.runtime.profileStatusRemote, c.name + ' flagged remote').toBe(true);
      expect(h.runtime.profileStatusProblem, c.name + ' no problem').toBeNull();
      expect(h.runtime.activeSession, c.name + ' not a local session').toBeNull();
      expect(h.runtime.lastSession, c.name + ' no last session').toBeNull();
      expect(h.runtime.state, c.name + ' state idle').toBe('idle');
    }
    h.transport.tamper = null;
    const back = await h.runtime.requestProfileStatus();
    expect(back.ok).toBe(true);
    expect(back.status).toMatchObject({ id: 0, n: 0, actualMhz: 0 });
    expect(h.runtime.profileStatusRemote).toBe(false);
  });

  it('enforces legacy continuous and single 0x89 shapes; local stop followed by a non-matching sid snapshot is rejected', async () => {
    // Legacy continuous on a V1.1 board: id=0, N=1, mHz=ack.
    const legacy = createRuntimeHarness(makeL1V11Sim({ withTemp: false }));
    expect((await legacy.runtime.connect()).ok).toBe(true);
    expect((await legacy.runtime.start({ mode: 2, direction: 1, requestedMhz: 500000, single: false })).ok).toBe(true);
    await waitFor(() => legacy.frames.length >= 2, 4000, 'legacy frames');
    const legacyBefore = plain(sessionIdentity(legacy.runtime.activeSession));
    const validLegacy = await legacy.runtime.requestProfileStatus();
    expect(validLegacy.ok).toBe(true);
    expect(validLegacy.status).toMatchObject({ id: 0, n: 1, actualMhz: 500000 });
    expect(legacy.runtime.profileStatusRemote).toBe(false);
    const badLegacy: Array<{ name: string; tamper: (s: ProfileStatus) => TamperSpec }> = [
      { name: 'profile shape during legacy session', tamper: patch089({ id: 4, n: 5, actualMhz: 100000 }) },
      { name: 'wrong actual mHz', tamper: patch089({ actualMhz: 100000 }) },
      { name: 'N=0', tamper: patch089({ n: 0 }) },
      { name: 'header sid mismatch', tamper: (s) => ({ status: s, sid: 10 }) },
      { name: 'table version', tamper: patch089({ tableVersion: 2 }) },
    ];
    for (const c of badLegacy) {
      legacy.transport.tamper = c.tamper;
      const res = await legacy.runtime.requestProfileStatus();
      expect(res.ok, c.name + ' rejected').toBe(false);
      expect(res.error, c.name + ' error').toMatchObject({ code: MISMATCH_CODE, key: MISMATCH_KEY });
      expect(legacy.runtime.profileStatus, c.name + ' snapshot null').toBeNull();
      expect(legacy.runtime.profileStatusProblem, c.name + ' problem').toBeTruthy();
      expect(plain(sessionIdentity(legacy.runtime.activeSession)), c.name + ' session unchanged').toEqual(legacyBefore);
    }
    legacy.transport.tamper = null;
    expect((await legacy.runtime.stop()).ok).toBe(true);
    expect(legacy.runtime.lastSession).toMatchObject({ strategy: 'low-latency', profileId: 0, profileN: 1, actualMhz: 500000 });
    // Just stopped: header sid != 0 but protocol-invalid shape (ID5 requires N>=2) -> reject.
    legacy.transport.tamper = patch089({ id: 5, n: 1, actualMhz: 100000 }, 9);
    const afterStopBad = await legacy.runtime.requestProfileStatus();
    expect(afterStopBad.ok, 'shape-invalid active snapshot after stop rejected').toBe(false);
    expect(afterStopBad.error).toMatchObject({ code: MISMATCH_CODE, key: MISMATCH_KEY });
    expect(legacy.runtime.profileStatus).toBeNull();
    expect(legacy.runtime.profileStatusProblem).toBeTruthy();
    expect(legacy.runtime.state).toBe('idle');
    expect(legacy.runtime.lastSession).toMatchObject({ strategy: 'low-latency', profileId: 0, actualMhz: 500000 });
    // Announced active shape after stop is accepted only as a remote hint, never as a local session.
    legacy.transport.tamper = patch089({ id: 4, n: 5, actualMhz: 100000 }, 9);
    const remote = await legacy.runtime.requestProfileStatus();
    expect(remote.ok).toBe(true);
    expect(legacy.runtime.profileStatusRemote).toBe(true);
    expect(legacy.runtime.activeSession).toBeNull();
    expect(legacy.runtime.lastSession).toMatchObject({ strategy: 'low-latency', profileId: 0, actualMhz: 500000 });
    legacy.transport.tamper = null;
    // Single active: exact 0,1,0 shape required; mismatched shape rejected and session kept.
    const single = createRuntimeHarness(makeL1V11Sim({ withTemp: false }), { autoPoll: false });
    single.board.poll(0); // freeze simulator clock so 0x09 writes cannot complete the single read early
    expect((await single.runtime.connect()).ok).toBe(true);
    expect((await single.runtime.start({ mode: 2, direction: 1, requestedMhz: 0, single: true })).ok).toBe(true);
    const singleBefore = plain(sessionIdentity(single.runtime.activeSession));
    single.transport.tamper = patch089({ id: 4, n: 5, actualMhz: 100000 }, 9);
    const badSingle = await single.runtime.requestProfileStatus();
    expect(badSingle.ok).toBe(false);
    expect(badSingle.error).toMatchObject({ code: MISMATCH_CODE, key: MISMATCH_KEY });
    expect(single.runtime.profileStatus).toBeNull();
    expect(single.runtime.profileStatusProblem).toBeTruthy();
    expect(plain(sessionIdentity(single.runtime.activeSession))).toEqual(singleBefore);
    single.transport.tamper = patch089({ n: 0 }, 9);
    expect((await single.runtime.requestProfileStatus()).ok, 'single with N=0 rejected').toBe(false);
    single.transport.tamper = null;
    const goodSingle = await single.runtime.requestProfileStatus();
    expect(goodSingle.ok).toBe(true);
    expect(goodSingle.status).toMatchObject({ id: 0, n: 1, actualMhz: 0 });
    expect(single.runtime.profileStatusRemote).toBe(false);
    single.board.poll(10_000);
    single.transport.manualPoll();
    await waitFor(() => single.runtime.state === 'idle', 3000, 'single idle');
    expect((await single.runtime.requestProfileStatus()).ok, 'idle after single').toBe(true);
  });

  it('accepts a non-owner/rejected port 0x89 only as a remote read-only hint and leaves the owner session untouched', async () => {
    const board = makeL1V11Sim({ withTemp: false });
    const owner = createRuntimeHarness(board, { role: 1 });
    expect((await owner.runtime.connect()).ok).toBe(true);
    expect((await owner.runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 })).ok).toBe(true);
    await waitFor(() => owner.frames.length >= 2, 4000, 'owner frames');
    const guest = createRuntimeHarness(board, { role: 2 });
    expect((await guest.runtime.connect()).ok).toBe(true);
    expect(guest.runtime.state, 'second host is rejected/conflict').toBe('rejected');
    expect(guest.runtime.remoteBusy, 'second host sees remote busy').toBe(true);
    const probe = await guest.runtime.requestProfileStatus();
    expect(probe.ok, 'remote-busy read-only 0x89 accepted').toBe(true);
    expect(probe.status).toMatchObject({ id: 4, n: 5, actualMhz: 100000 });
    expect(guest.runtime.profileStatusRemote, 'remote hint flagged').toBe(true);
    expect(guest.runtime.profileStatusProblem).toBeNull();
    expect(guest.runtime.activeSession, 'remote hint is not this host session').toBeNull();
    expect(guest.runtime.lastSession, 'remote hint creates no local session').toBeNull();
    expect(guest.runtime.state).toBe('rejected');
    expect(owner.runtime.state, 'owner session untouched').toBe('acquiring');
    expect(owner.runtime.activeSession).toMatchObject({ sid: 9, profileId: 4, profileN: 5, actualMhz: 100000 });
    expect(board.snapshot()).toMatchObject({ state: 'continuous', ownerRole: 1, sid: 9, profileId: 4, profileN: 5 });
    expect((await owner.runtime.stop()).ok).toBe(true);
  });
});

// ===========================================================================
// 3. Counters: raw diagnostics preserved, bad 0x89 never reaches recording/archive/CSV
//    计数：原始诊断保留，坏 0x89 绝不进入录制/归档/CSV
// ===========================================================================
describe('0x89 counters and recording projection: valid raw counters preserved, rejected snapshot excluded', () => {
  it('keeps valid 0x89 counters raw (including u32 wrap and discarded/invalid) separate from R16 anomalies in archive and CSV', async () => {
    const h = createRuntimeHarness(makeL1V11Sim({ withTemp: false }));
    expect((await h.runtime.connect()).ok).toBe(true);
    expect((await h.runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 })).ok).toBe(true);
    await waitFor(() => h.frames.length >= 6, 5000, 'frames before counters');
    // Semantic shape is valid; counters are raw boot-cumulative diagnostics (u32 wrap is legal, never guessed/rejected).
    const rawCounters: Partial<ProfileStatus> = {
      matricesTotal: 0xfffffff0, discardedGroups: 5, invalidPoints: 720, txHighWater: 9, maxConvertUs: 123,
    };
    h.transport.tamper = patch089({ ...rawCounters, id: 4, n: 5, actualMhz: 100000 });
    const before = plain(sessionIdentity(h.runtime.activeSession));
    const probe = await h.runtime.requestProfileStatus();
    expect(probe.ok, 'valid shape with wrapped counters accepted').toBe(true);
    expect(probe.status).toMatchObject({ id: 4, n: 5, actualMhz: 100000, ...rawCounters });
    expect(h.runtime.profileStatus).toEqual(probe.status);
    expect(h.runtime.profileStatusRemote).toBe(false);
    expect(h.runtime.profileStatusProblem).toBeNull();
    expect(plain(sessionIdentity(h.runtime.activeSession)), 'counters do not alter session').toEqual(before);
    const validSnapshot = h.runtime.profileStatus;
    expect(validSnapshot, 'valid counters snapshot captured before stop').toBeTruthy();
    h.transport.tamper = null;
    expect((await h.runtime.stop()).ok).toBe(true);
    const projection = projectRuntimeRecording(h, validSnapshot);
    const { meta, frames } = projection;
    // Inject R16 quality codes into one recorded frame; these are counted separately from 0x89 counters.
    const framesWithQuality = frames.map((f, i) => ({ ...f, codes: f.codes.slice() }));
    framesWithQuality[0]!.codes[0] = 0xfffd;
    framesWithQuality[0]!.codes[1] = 0xfffe;
    framesWithQuality[0]!.codes[2] = 0xffff;
    framesWithQuality[0]!.codes[3] = 65001;
    const anomalies = rec.emptyAnomalies();
    for (const f of framesWithQuality) rec.addFrameAnomalies(anomalies, f.codes);
    const finished = rec.finishAnomalies(anomalies, {
      endReason: 'user_stop', fault: 0, droppedFrames: 0, invalidFrames: 0, profileStatus: validSnapshot,
    });
    const fullMeta = makeRecordingMeta(meta.board, meta.session, framesWithQuality, validSnapshot, finished, 'user_stop');
    const archive = csv.buildWebRecordingArchive(fullMeta, framesWithQuality, []);
    const m = archive.manifest as Record<string, any>;
    expect(m.session).toMatchObject({ strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start' });
    expect(m.profile_status, 'raw 0x89 counters preserved in manifest').toMatchObject({
      boot: 123, table_version: 1, id: 4, n: 5, actual_mhz: 100000,
      matrices_total: 0xfffffff0, discarded_groups: 5, invalid_points: 720, tx_high_water: 9, max_convert_us: 123,
    });
    expect(m.anomalies, 'anomalies carry both R16 quality and raw 0x89 counters').toMatchObject({
      saturated: 1, overrange: 1, invalid: 1, reserved: 1,
      discarded_groups: 5, matrices_total: 0xfffffff0, invalid_points: 720,
      end_reason: 'user_stop',
    });
    expect(m.anomalies, 'no display skip field').not.toHaveProperty('display_skipped');
    const source = csv.buildWebRecordingCsvSource(fullMeta, framesWithQuality, []);
    const run = await runCsv(source, { content: 'full_array', layout: 'wide' }, 'counters');
    const csvMeta = run.metadata;
    assertProfileSessionAndCsv(run, PROFILES.precision, 'counters');
    expect(csvMeta.record.profile_status, 'CSV raw 0x89 counters').toEqual(m.profile_status);
    expect(csvMeta.record.anomalies, 'CSV anomalies').toEqual(m.anomalies);
    expect(csvLinesOf(run).length).toBe(framesWithQuality.length + 2);
  });

  it('clears a previous valid snapshot on a rejected 0x89 and excludes the bad counters from anomalies, archive, replay and CSV', async () => {
    const h = createRuntimeHarness(makeL1V11Sim({ withTemp: false }));
    expect((await h.runtime.connect()).ok).toBe(true);
    expect((await h.runtime.start({ mode: 2, direction: 1, requestedMhz: 100000, single: false, strategy: 'precision', profileId: 4 })).ok).toBe(true);
    await waitFor(() => h.frames.length >= 6, 5000, 'frames before bad 0x89');
    h.transport.tamper = null;
    const firstGood = await h.runtime.requestProfileStatus();
    expect(firstGood.ok).toBe(true);
    expect(h.runtime.profileStatus, 'valid snapshot exists first').toBeTruthy();
    // Inconsistent 0x89 carries bogus counters; it must be rejected and clear the earlier snapshot.
    h.transport.tamper = patch089({ id: 9, n: 1, actualMhz: 1876172, matricesTotal: 424242, discardedGroups: 77, invalidPoints: 7777 });
    const bad = await h.runtime.requestProfileStatus();
    expect(bad.ok).toBe(false);
    expect(bad.error).toMatchObject({ code: MISMATCH_CODE, key: MISMATCH_KEY });
    expect(h.runtime.profileStatus, 'rejected 0x89 clears prior snapshot').toBeNull();
    expect(h.runtime.profileStatusProblem, 'problem recorded').toBeTruthy();
    expect(h.runtime.profileStatusRemote).toBe(false);
    h.transport.tamper = null;
    expect((await h.runtime.stop()).ok).toBe(true);
    const projection = projectRuntimeRecording(h);
    const { meta, frames, manifest } = projection;
    expect(meta.profileStatus, 'no bad snapshot captured').toBeNull();
    expect(meta.anomalies, 'no counters from rejected 0x89').not.toHaveProperty('matricesTotal');
    expect(meta.anomalies).not.toHaveProperty('discardedGroups');
    expect(meta.anomalies).not.toHaveProperty('invalidPoints');
    expect(manifest).not.toHaveProperty('profile_status');
    expect(manifest.anomalies, 'no bad counters in manifest anomalies').not.toHaveProperty('matrices_total');
    expect(manifest.anomalies).not.toHaveProperty('discarded_groups');
    expect(manifest.anomalies).not.toHaveProperty('invalid_points');
    expect(JSON.stringify(manifest), 'bad counters never serialized anywhere').not.toContain('424242');
    expect(manifest.session, 'session fields intact').toMatchObject({ strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_actual_mhz: 100000, polarity: 'bipolar', timestamp_meaning: 'group_first_scan_start' });
    const run = await runCsv(csv.buildWebRecordingCsvSource(meta, frames, []), { content: 'full_array', layout: 'wide' }, 'bad089');
    assertProfileSessionAndCsv(run, PROFILES.precision, 'bad089');
    expect(run.metadata.record, 'CSV has no profile_status').not.toHaveProperty('profile_status');
    expect(run.metadata.record.anomalies, 'CSV has no bad counters').not.toHaveProperty('matrices_total');
    expect(JSON.stringify(run.metadata), 'bad counters never serialized in CSV metadata').not.toContain('424242');
  });
});

// ===========================================================================
// 4. Workbench-level 0x89 defense during recording and current-frame export
//    工作台层：录制与当前帧导出中的 0x89 防御
// ===========================================================================
describe('workbench 0x89 defense: rejected snapshots never pollute active recording, archive, replay or current-frame CSV', () => {
  it('bad active 0x89 (id/N/mHz/counters) sets problem, keeps session unchanged, and produces no profile_status/bad counters in recording, manifest or CSV', async () => {
    const board = await addBoard('h743');
    await chooseStrategy(board.id, 'precision');
    expect((await wb.startAcquisition(board.id, { silent: true })).ok).toBe(true);
    await waitFor(() => (wb.findBoard(board.id)?.framesReceived ?? 0) >= 5, 6000, 'pre-recording frames');
    // Wait for the automatic post-start 0x89 read so the bad refresh is the only fresh answer.
    await waitFor(() => Boolean(wb.findBoard(board.id)?.profileStatus), 4000, 'initial valid 0x89');
    const runtime = wb.runtimes.get(board.id)!;
    const sessionBefore = plain(sessionIdentity(wb.findBoard(board.id)!.session));
    const sim = (runtime.transport as unknown as { board: SimBoard }).board;
    const badCounters = { matricesTotal: 424242, discardedGroups: 77, invalidPoints: 7777 };
    const restoreTamper = tamperRuntime089(runtime, { id: 9, n: 1, actualMhz: 1876172, ...badCounters });
    try {
      await wb.refreshProfileStatus(board.id);
      const b = wb.findBoard(board.id)!;
      expect(b.state, 'still acquiring after bad 0x89').toBe('acquiring');
      expect(b.profileStatus, 'board snapshot cleared').toBeNull();
      expect(b.profileStatusProblem, 'board problem surfaced').toBeTruthy();
      expect(b.profileStatusRemote, 'board not remote').toBe(false);
      expect(wb.findBoard(board.id)!.profileStatus).toBeNull();
      expect(runtime.profileStatus, 'runtime snapshot cleared').toBeNull();
      expect(runtime.profileStatusProblem, 'runtime problem surfaced').toBeTruthy();
      expect(runtime.profileStatusRemote).toBe(false);
      expect(plain(sessionIdentity(wb.findBoard(board.id)!.session)), 'session fields unchanged').toEqual(sessionBefore);
      expect(sim.snapshot(), 'sim board session unchanged').toMatchObject({ state: 'continuous', sid: 9, profileId: 4, profileN: 5 });
      // Start recording only after the rejected 0x89, then reject it again mid-recording; draft must not carry it.
      expect(await wb.startRecording(board.id), 'start recording').toBe(true);
      const recId = wb.recordings[0]!.id;
      await waitFor(() => (wb.recordings.find((r) => r.id === recId)?.frameCount ?? 0) >= 5, 6000, 'recorded frames');
      await wb.refreshProfileStatus(board.id);
      expect(wb.findBoard(board.id)!.profileStatus, 'still null after mid-recording bad 0x89').toBeNull();
      expect((await wb.stopBoard(board.id, { silent: true })).ok).toBe(true);
      await waitFor(() => wb.recordings.some((r) => r.id === recId && r.status !== 'recording'), 5000, 'draft finalized');
      const meta = wb.recordings.find((r) => r.id === recId)!;
      expect(meta.profileStatus, 'draft has no bad 0x89 snapshot').toBeNull();
      expect(meta.anomalies, 'draft anomalies exclude bad counters').not.toHaveProperty('matricesTotal');
      expect(meta.anomalies).not.toHaveProperty('discardedGroups');
      expect(meta.anomalies).not.toHaveProperty('invalidPoints');
      expect(meta.session, 'draft session intact').toMatchObject({ strategy: 'precision', profileId: 4, profileN: 5, profileFlags: 4, tableVersion: 1, spanUs: 9920, integNs: 51000, actualMhz: 100000, polarity: 'bipolar' });
      const built = await wb.buildCsvSourceForRecording(recId);
      const archive = csv.buildWebRecordingArchive(meta, built.frames, built.temps);
      expect(archive.manifest, 'archive manifest has no profile_status').not.toHaveProperty('profile_status');
      expect(JSON.stringify(archive.manifest), 'bad counters absent from manifest').not.toContain('424242');
      expect(archive.manifest.anomalies, 'manifest anomalies exclude bad counters').not.toHaveProperty('matrices_total');
      const run = await runCsv(built.source, { content: 'full_array', layout: 'wide' }, 'workbench_bad');
      assertProfileSessionAndCsv(run, PROFILES.precision, 'workbench_bad');
      expect(run.metadata.record, 'CSV has no profile_status').not.toHaveProperty('profile_status');
      expect(run.metadata.record.anomalies, 'CSV anomalies exclude bad counters').not.toHaveProperty('matrices_total');
      expect(JSON.stringify(run.metadata), 'bad counters absent from CSV metadata').not.toContain('424242');
      expect(run.metadata.export.row_count.data_rows, 'all recorded frames exported').toBe(built.frames.length);
      // Replay of the bad-0x89 draft still shows the correct precision metadata and no profile_status.
      expect(await wb.openRecording(recId)).toBe(true);
      expect(wb.currentReplayFrame.value, 'replay frame present').toBeTruthy();
      const replaySource = wb.buildCurrentCsvSourceForTarget({ target: 'replay' });
      const replayRun = await runCsv(replaySource.source, { content: 'frame', layout: 'wide' }, 'workbench_bad_replay');
      assertProfileSessionAndCsv(replayRun, PROFILES.precision, 'workbench_bad_replay');
      expect(replayRun.metadata.record, 'replay CSV has no profile_status').not.toHaveProperty('profile_status');
      expect(JSON.stringify(replayRun.metadata)).not.toContain('424242');
      wb.exitReplay();
    } finally {
      restoreTamper();
    }
    // Restoring the real simulator allows a fresh valid 0x89 again (diagnostics recover; idle after stop).
    await sleep(30);
    await wb.refreshProfileStatus(board.id);
    const b = wb.findBoard(board.id)!;
    expect(b.profileStatus, 'idle 0x89 recovers').toMatchObject({ id: 0, n: 0, actualMhz: 0 });
    expect(b.profileStatusProblem).toBeNull();
    expect(b.profileStatusRemote).toBe(false);
    expect(b.lastSession).toMatchObject({ profileId: 4, profileN: 5, actualMhz: 100000 });
  });

  it('idle/stopped 0x89 rules at workbench: mismatched shape rejected, announced shape becomes remote hint, last session and current-frame CSV stay clean', async () => {
    const board = await addBoard('h743');
    await chooseStrategy(board.id, 'precision');
    expect((await wb.startAcquisition(board.id, { silent: true })).ok).toBe(true);
    await waitFor(() => (wb.findBoard(board.id)?.framesReceived ?? 0) >= 5, 6000, 'frames');
    expect((await wb.stopBoard(board.id, { silent: true })).ok).toBe(true);
    const runtime = wb.runtimes.get(board.id)!;
    // Wait for the automatic idle refresh (all-zero, sid 0).
    await waitFor(() => {
      const b = wb.findBoard(board.id);
      return b?.state === 'idle' && b.profileStatus?.id === 0 && b.profileStatus?.n === 0 && b.profileStatus?.actualMhz === 0;
    }, 5000, 'idle auto refresh');
    const b0 = wb.findBoard(board.id)!;
    expect(b0.profileStatusRemote).toBe(false);
    expect(runtime.profileStatusRemote).toBe(false);
    // Protocol-invalid active shape after stop (ID5 requires N>=2) -> rejected.
    let restore = tamperRuntime089(runtime, { id: 5, n: 1, actualMhz: 100000 }, 9);
    await wb.refreshProfileStatus(board.id);
    restore();
    let b = wb.findBoard(board.id)!;
    expect(b.profileStatus, 'mismatched idle snapshot rejected').toBeNull();
    expect(b.profileStatusProblem, 'board problem surfaced').toBeTruthy();
    expect(b.profileStatusRemote).toBe(false);
    expect(runtime.profileStatus).toBeNull();
    expect(runtime.profileStatusProblem, 'runtime problem surfaced').toBeTruthy();
    expect(b.state).toBe('idle');
    expect(b.lastSession, 'last session intact').toMatchObject({ profileId: 4, profileN: 5, actualMhz: 100000 });
    expect(runtime.activeSession, 'no local session invented').toBeNull();
    // Announced active shape after stop is accepted as remote read-only diagnostic, not as a local session.
    restore = tamperRuntime089(runtime, { id: 4, n: 5, actualMhz: 100000 }, 9);
    await wb.refreshProfileStatus(board.id);
    restore();
    b = wb.findBoard(board.id)!;
    expect(b.profileStatus, 'announced active shape accepted as remote hint').toMatchObject({ id: 4, n: 5, actualMhz: 100000 });
    expect(b.profileStatusRemote, 'board remote flag').toBe(true);
    expect(runtime.profileStatusRemote, 'runtime remote flag').toBe(true);
    expect(b.profileStatusProblem).toBeNull();
    expect(b.state).toBe('idle');
    expect(runtime.activeSession).toBeNull();
    expect(runtime.lastSession, 'remote hint does not overwrite last session').toMatchObject({ profileId: 4, profileN: 5, actualMhz: 100000 });
    // Even when the remote hint has the same shape as the last local session, current-frame CSV must omit it.
    const remoteCur = wb.buildCurrentCsvSourceForTarget({ target: 'board', boardId: board.id });
    const remoteCurRun = await runCsv(remoteCur.source, { content: 'frame', layout: 'wide' }, 'remote_current');
    expect(remoteCurRun.metadata.record.session, 'remote hint does not change session export').toMatchObject({ strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_actual_mhz: 100000 });
    expect(remoteCurRun.metadata.record, 'remote 0x89 hint never paired into current-frame CSV').not.toHaveProperty('profile_status');
    expect(JSON.stringify(remoteCurRun.metadata), 'remote hint counters absent').not.toContain('matrices_total');
    // Natural idle snapshot after restoring the real simulator is paired with nothing in current-frame CSV.
    await wb.refreshProfileStatus(board.id);
    b = wb.findBoard(board.id)!;
    expect(b.profileStatus).toMatchObject({ id: 0, n: 0, actualMhz: 0 });
    expect(b.profileStatusRemote).toBe(false);
    expect(b.profileStatusProblem).toBeNull();
    const cur = wb.buildCurrentCsvSourceForTarget({ target: 'board', boardId: board.id });
    const curRun = await runCsv(cur.source, { content: 'frame', layout: 'wide' }, 'idle_current');
    expect(curRun.metadata.record.session, 'current-frame keeps last session').toMatchObject({ strategy: 'precision', acquisition_profile_id: 4, acquisition_profile_n: 5, acquisition_profile_actual_mhz: 100000 });
    expect(curRun.metadata.record, 'idle 0x89 omitted from current-frame CSV').not.toHaveProperty('profile_status');
  });
});
