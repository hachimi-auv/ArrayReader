// Round 08 W dispatch recheck 01: read-only firmware identity hints, handshake binding, dual-port conflicts,
// stale async 0x89 invalidation, toast scoping, single-interface notes and no-write guarantees.
// 第 08 轮 W 分发复查 01：只读固件身份提示、握手绑定、双口冲突、旧异步 0x89 失效、toast 作用域、
// 单接口说明与无写入保证。
// Runtime-level and workbench-level coverage (Node vitest + fake-indexeddb/localStorage stand-in + real
// workbench/fake serial stand-ins); no hardware, no deployment, no real preferences.
// 运行时层与 workbench 层覆盖（Node vitest + fake-indexeddb/localStorage 替身 + 真实 workbench/fake serial）；
// 不接硬件、不部署、不写真实偏好。
import 'fake-indexeddb/auto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import {
  IDENTITY_CONFLICT, IDENTITY_CONSISTENT, IDENTITY_UNVERIFIED, MODEL_L1, OBSERVED_H743, OBSERVED_H750, OBSERVED_UNKNOWN,
  ROLE_USB, TARGET_H743, TARGET_H750, T_GET_INFO, T_INFO, TLV_IDENTITY, TLV_PROFILES, canUseProfiles, decodeFrame, encodeFrame,
  packIdentity, packInfoPayload, packProfileTable, parseInfo,
  type BoardIdentity, type Info, type ProfileEntry, type ProfileTable,
} from '../../src/core/protocol';
import { SIM_FIXED_PROFILES, type SimBoard } from '../../src/core/sim/simBoard';
import type { BoardState, FirmwareReadOnlyInfo, SimVariant } from '../../src/app/workbench';

type WbModule = typeof import('../../src/app/workbench');
type UiModule = typeof import('../../src/app/ui');
type I18nModule = typeof import('../../src/i18n');
let wb!: WbModule;
let ui!: UiModule;
let i18n!: I18nModule;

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

// ---------------------------------------------------------------------------
// Browser storage / window stand-ins / 浏览器存储与 window 替身
// ---------------------------------------------------------------------------
const localStore = new Map<string, string>();
function installLocalStorage(): void {
  (globalThis as unknown as { localStorage: unknown }).localStorage = {
    getItem: (key: string) => (localStore.has(key) ? localStore.get(key)! : null),
    setItem: (key: string, value: string) => { localStore.set(key, String(value)); },
    removeItem: (key: string) => { localStore.delete(key); },
    clear: () => { localStore.clear(); },
    key: (index: number) => Array.from(localStore.keys())[index] ?? null,
    get length() { return localStore.size; },
  };
}
const originalWindow = (globalThis as unknown as { window?: unknown }).window;
/** Install the fake-serial test hook used by requestPortForConnect (no real Web Serial access). */
function installSerialMode(mode: string): void {
  (globalThis as unknown as { window: unknown }).window = {
    __ARRAYREADER_TEST__: { serialMode: mode },
    isSecureContext: true,
    innerWidth: 1440,
    innerHeight: 850,
  };
}
function restoreWindow(): void {
  const g = globalThis as unknown as { window?: unknown };
  if (originalWindow === undefined) delete g.window;
  else g.window = originalWindow;
}

// ---------------------------------------------------------------------------
// Synthetic INFO builders / 合成 INFO 构造器（只用于只读身份证据矩阵）
// ---------------------------------------------------------------------------
const UID12 = Uint8Array.from([0x01, 0x23, 0x45, 0x67, 0x89, 0xab, 0xcd, 0xef, 0x12, 0x34, 0x56, 0x78]);
const H743_IDENTITY: BoardIdentity = {
  format: 1, target: TARGET_H743, observed: OBSERVED_H743, status: IDENTITY_CONSISTENT,
  flashKiB: 2048, devId: 0x0450, revId: 0x2003, layoutId: 1,
};
const H750_IDENTITY: BoardIdentity = {
  ...H743_IDENTITY, target: TARGET_H750, observed: OBSERVED_H750, flashKiB: 128,
};
const UNKNOWN_IDENTITY: BoardIdentity = {
  ...H743_IDENTITY, observed: OBSERVED_UNKNOWN, status: IDENTITY_UNVERIFIED, flashKiB: 0, devId: 0, revId: 0,
};

function tableOf(entries: readonly ProfileEntry[]): ProfileTable {
  return { format: 1, count: entries.length, version: 1, entries: entries.map((entry) => ({ ...entry })) };
}
function modeTableBytes(pairs: Array<[number, number]>): Uint8Array {
  const out = new Uint8Array(pairs.length * 5);
  const view = new DataView(out.buffer);
  pairs.forEach(([mode, mhz], i) => { out[i * 5] = mode; view.setUint32(i * 5 + 1, mhz, true); });
  return out;
}
function makeInfo(options: { identity?: BoardIdentity | null; table?: 'full' | 'empty' | 'none'; version?: string | null } = {}): Info {
  const tlvs: Array<{ tag: number; value: Uint8Array }> = [];
  const version = options.version === undefined ? '1.1.0' : options.version;
  if (version !== null) {
    tlvs.push({ tag: 1, value: new TextEncoder().encode(version) });
    tlvs.push({ tag: 2, value: new TextEncoder().encode('V1-mini') });
  }
  tlvs.push({ tag: 3, value: modeTableBytes([[1, 500000], [2, 500000]]) });
  const identity = options.identity === undefined ? H743_IDENTITY : options.identity;
  if (identity !== null) tlvs.push({ tag: TLV_IDENTITY, value: packIdentity(identity) });
  const table = options.table ?? 'full';
  if (table === 'full') {
    tlvs.push({ tag: TLV_PROFILES, value: packProfileTable(tableOf(SIM_FIXED_PROFILES.filter((entry) => entry.id <= 7))) });
  } else if (table === 'empty') {
    tlvs.push({ tag: TLV_PROFILES, value: packProfileTable(tableOf([])) });
  }
  const payload = packInfoPayload({
    minor: 1, role: ROLE_USB, model: MODEL_L1, uid: UID12, boot: 123, rows: 12, cols: 12,
    fmt: 1, mapId: 1, maxAcqMhz: 500000, maxPortMhz: 500000, caps: 7, tlvs,
  });
  return parseInfo(decodeFrame(encodeFrame({ kind: T_INFO, sid: 0, seq: 1, us: 0, payload })));
}

function invalidHandshakeInfo(): FirmwareReadOnlyInfo {
  return {
    target: null, observed: null, status: null, layoutId: null, flashKiB: null, devId: null, revId: null,
    boot: null, firmwareVersion: null, handshakeValid: false, identityConsistent: false,
    interfaceConflict: false, interfaceConflictRole: null, gateCode: null,
    packageStatus: 'not_verified', recommendation: 'verify_on_desktop',
  };
}

// ---------------------------------------------------------------------------
// Workbench helpers / 工作台辅助
// ---------------------------------------------------------------------------
async function addSim(variant: SimVariant = 'h743', raw = true): Promise<BoardState> {
  const board = await wb.addSimBoard('l1', { variant, silent: true });
  expect(board, 'simulator board').toBeTruthy();
  if (raw) expect(wb.applyRawMode(board!.id), 'raw mode').toBe(true);
  await waitFor(() => Boolean(board!.info), 4000, 'sim INFO ' + variant);
  return board!;
}

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function activeStaleSnapshot(): { boot: number; tableVersion: number; id: number; n: number; actualMhz: number; matricesTotal: number; discardedGroups: number; invalidPoints: number; txHighWater: number; maxConvertUs: number } {
  return { boot: 123, tableVersion: 1, id: 4, n: 5, actualMhz: 100000, matricesTotal: 999, discardedGroups: 9, invalidPoints: 9, txHighWater: 9, maxConvertUs: 9 };
}

async function connectFakeBoard(mode: string): Promise<BoardState> {
  installSerialMode(mode);
  await wb.connectRealDevice();
  await waitFor(() => wb.boards.length === 1 && wb.boards[0]!.state === 'idle' && Boolean(wb.boards[0]!.info) && !wb.serialDialog.busy, 6000, 'fake serial board ' + mode);
  return wb.boards[0]!;
}

async function removeAllBoards(): Promise<void> {
  if (!wb) return;
  for (const board of wb.boards.slice()) {
    try {
      if (board.sourceKind === 'serial') {
        wb.selectBoard(board.id);
        await wb.disconnectSelectedBoard();
      } else {
        wb.openRemoveSimDialog(board.id);
        await wb.confirmRemoveSim();
      }
    } catch { /* best effort */ }
  }
}

// ---------------------------------------------------------------------------
// Lifecycle / 生命周期
// ---------------------------------------------------------------------------
beforeAll(async () => {
  installLocalStorage();
  wb = await import('../../src/app/workbench');
  ui = await import('../../src/app/ui');
  i18n = await import('../../src/i18n');
  i18n.setLocale('zh');
  await wb.initialize();
});

afterEach(async () => {
  if (wb) {
    try { wb.exitReplay(); } catch { /* best effort */ }
    await removeAllBoards();
    try { wb.releasingAllForDispose(); } catch { /* best effort */ }
    wb.serialDialog.open = false;
    wb.serialDialog.busy = false;
    wb.serialDialog.errorKind = '';
    wb.serialDialog.errorText = '';
  }
  if (ui) {
    ui.toasts.splice(0, ui.toasts.length);
    ui.outputLog.splice(0, ui.outputLog.length);
  }
  if (i18n) i18n.setLocale('zh');
  restoreWindow();
});

afterAll(() => {
  try { wb?.releasingAllForDispose(); } catch { /* best effort */ }
});

// ===========================================================================
// 1. firmwareReadOnlyForInfo evidence matrix / 证据矩阵
// ===========================================================================
describe('firmwareReadOnlyForInfo: identity evidence only, package always not_verified', () => {
  it('H743+2048 and H750+128 report identity_consistent; H743 identity without 0x23 table keeps identity-only semantics', () => {
    const h743 = wb.firmwareReadOnlyForInfo(makeInfo({ identity: H743_IDENTITY }));
    expect(h743).toEqual({
      target: 2, observed: 2, status: 1, layoutId: 1, flashKiB: 2048, devId: 0x0450, revId: 0x2003,
      boot: 123, firmwareVersion: '1.1.0', handshakeValid: true, identityConsistent: true,
      interfaceConflict: false, interfaceConflictRole: null, gateCode: 'ok',
      packageStatus: 'not_verified', recommendation: 'identity_consistent',
    });
    const h750 = wb.firmwareReadOnlyForInfo(makeInfo({ identity: H750_IDENTITY }));
    expect(h750).toMatchObject({
      target: 1, observed: 1, status: 1, layoutId: 1, flashKiB: 128, devId: 0x0450, revId: 0x2003, boot: 123,
      handshakeValid: true, identityConsistent: true, gateCode: 'ok',
      packageStatus: 'not_verified', recommendation: 'identity_consistent',
    });
    // Identity present but no 0x23 profile table: identity semantics stay consistent, profile usability is separate (false).
    // 有 0x22 身份但无 0x23 档表：身份语义仍一致（不代表档位/固件包可用，canUseProfiles 另为 false）。
    const noTable = makeInfo({ identity: H743_IDENTITY, table: 'none' });
    expect(noTable.identityPresent).toBe(true);
    expect(noTable.profileTablePresent).toBe(false);
    expect(canUseProfiles(noTable)).toBe(false);
    expect(wb.firmwareReadOnlyForInfo(noTable)).toMatchObject({
      target: 2, observed: 2, status: 1, flashKiB: 2048, boot: 123, handshakeValid: true,
      identityConsistent: true, interfaceConflict: false, gateCode: 'ok',
      packageStatus: 'not_verified', recommendation: 'identity_consistent',
    });
    // Pure INFO null/undefined: no handshake, no fields, verify on desktop, package still not verified.
    for (const value of [null, undefined]) {
      expect(wb.firmwareReadOnlyForInfo(value)).toEqual(invalidHandshakeInfo());
    }
  });

  it('contradictory, incomplete, unknown, layout-unsupported, missing-identity and legacy INFO never report consistent', () => {
    const cases: Array<{ name: string; info: Info; gate: string; fields?: Record<string, unknown> }> = [
      { name: 'H743 + 128 KiB', info: makeInfo({ identity: { ...H743_IDENTITY, flashKiB: 128 } }), gate: 'conflict', fields: { target: 2, flashKiB: 128 } },
      { name: 'H750 + 2048 KiB', info: makeInfo({ identity: { ...H750_IDENTITY, flashKiB: 2048 } }), gate: 'conflict', fields: { target: 1, flashKiB: 2048 } },
      { name: 'DEV_ID != 0x0450', info: makeInfo({ identity: { ...H743_IDENTITY, devId: 0x0451 } }), gate: 'conflict', fields: { devId: 0x0451 } },
      { name: 'unsupported REV_ID', info: makeInfo({ identity: { ...H743_IDENTITY, revId: 0x3003 } }), gate: 'conflict', fields: { revId: 0x3003 } },
      { name: 'layout != 1', info: makeInfo({ identity: { ...H743_IDENTITY, layoutId: 2 } }), gate: 'layout_unsupported', fields: { layoutId: 2 } },
      { name: 'unknown observation', info: makeInfo({ identity: UNKNOWN_IDENTITY }), gate: 'unverified', fields: { target: 2, observed: 0, status: 0, flashKiB: 0 } },
      { name: 'declared conflict', info: makeInfo({ identity: { ...H743_IDENTITY, observed: 1, status: IDENTITY_CONFLICT, flashKiB: 128 } }), gate: 'conflict', fields: { target: 2, observed: 1, status: 2, flashKiB: 128 } },
      { name: 'status=1 incomplete flash', info: makeInfo({ identity: { ...H743_IDENTITY, flashKiB: 0 } }), gate: 'unverified', fields: { flashKiB: 0 } },
      { name: 'no identity but has table', info: makeInfo({ identity: null, table: 'full' }), gate: 'unverified', fields: { target: null, observed: null, status: null } },
      { name: 'legacy 1.0.2 (no 0x22/0x23)', info: makeInfo({ identity: null, table: 'none', version: '1.0.2' }), gate: 'legacy', fields: { target: null, boot: 123, firmwareVersion: '1.0.2' } },
    ];
    for (const c of cases) {
      const r = wb.firmwareReadOnlyForInfo(c.info);
      expect(r.identityConsistent, c.name + ' consistent').toBe(false);
      expect(r.handshakeValid, c.name + ' handshake').toBe(true);
      expect(r.gateCode, c.name + ' gate').toBe(c.gate);
      expect(r.recommendation, c.name + ' recommendation').toBe('verify_on_desktop');
      expect(r.packageStatus, c.name + ' package').toBe('not_verified');
      expect(r.interfaceConflict, c.name + ' conflict flag').toBe(false);
      expect(r.interfaceConflictRole, c.name + ' conflict role').toBeNull();
      if (c.fields) expect(r, c.name + ' raw evidence still shown').toMatchObject(c.fields);
    }
    // Empty legal table with identity/evidence consistent is still identity-consistent (identity-only semantics).
    expect(wb.firmwareReadOnlyForInfo(makeInfo({ identity: H743_IDENTITY, table: 'empty' }))).toMatchObject({
      handshakeValid: true, identityConsistent: true, gateCode: 'ok', packageStatus: 'not_verified', recommendation: 'identity_consistent',
    });
  });

  it('interface conflict context forces conflict gate and suppresses consent; invalid handshake nulls all fields', () => {
    const info = makeInfo({ identity: H743_IDENTITY });
    const conflict = { role: 2, detail: 'boot 123/124' };
    const conflicted = wb.firmwareReadOnlyForInfo(info, { interfaceConflict: conflict });
    expect(conflicted).toMatchObject({
      target: 2, observed: 2, status: 1, layoutId: 1, flashKiB: 2048, devId: 0x0450, revId: 0x2003, boot: 123,
      handshakeValid: true, identityConsistent: false, interfaceConflict: true, interfaceConflictRole: 2,
      gateCode: 'conflict', packageStatus: 'not_verified', recommendation: 'verify_on_desktop',
    });
    // A rejected/unverified INFO cannot become consistent even if a conflict is also supplied.
    expect(wb.firmwareReadOnlyForInfo(makeInfo({ identity: UNKNOWN_IDENTITY }), { interfaceConflict: conflict })).toMatchObject({
      identityConsistent: false, interfaceConflict: true, interfaceConflictRole: 2, gateCode: 'conflict', recommendation: 'verify_on_desktop',
    });
    // handshakeValid=false wins over evidence and conflict: all identity fields are null and no conflict flag is claimed.
    expect(wb.firmwareReadOnlyForInfo(info, { handshakeValid: false, interfaceConflict: conflict })).toEqual(invalidHandshakeInfo());
  });
});

// ===========================================================================
// 2. firmwareReadOnlyForBoard + boardHandshakeValid binding / 板级绑定
// ===========================================================================
describe('firmwareReadOnlyForBoard: live runtime + INFO binding and handshake guards', () => {
  it('binds to the live runtime INFO; state, stale INFO object, missing runtime or null board never affirm', async () => {
    const board = await addSim('h743');
    const rt = wb.findRuntime(board.id)!;
    const info = board.info!;
    await waitFor(() => rt.state === 'idle' && wb.boardHandshakeValid(board), 4000, 'idle handshake');
    expect(wb.boardHandshakeValid(board)).toBe(true);
    expect(board.interfaceConflict).toBeNull();
    expect(wb.firmwareReadOnlyForBoard(board)).toEqual({
      target: 2, observed: 2, status: 1, layoutId: 1, flashKiB: 2048, devId: 0x0450, revId: 0x2003,
      boot: 123, firmwareVersion: '1.1.0', handshakeValid: true, identityConsistent: true,
      interfaceConflict: false, interfaceConflictRole: null, gateCode: 'ok',
      packageStatus: 'not_verified', recommendation: 'identity_consistent',
    });
    // A JSON-equal but foreign INFO object is not the live runtime.info: stale INFO must not affirm.
    const staleInfo = JSON.parse(JSON.stringify(info)) as Info;
    expect(staleInfo).not.toBe(info);
    const staleBoard = { ...board, info: staleInfo } as BoardState;
    expect(wb.boardHandshakeValid(staleBoard)).toBe(false);
    expect(wb.firmwareReadOnlyForBoard(staleBoard)).toEqual(invalidHandshakeInfo());
    board.info = staleInfo;
    try {
      expect(wb.boardHandshakeValid(board)).toBe(false);
      expect(wb.firmwareReadOnlyForBoard(board)).toEqual(invalidHandshakeInfo());
    } finally { board.info = info; }
    // Every non-established runtime state must fail closed, while established states may affirm.
    try {
      for (const state of ['handshaking', 'disconnected', 'error', 'session_lost'] as const) {
        rt.state = state;
        expect(wb.boardHandshakeValid(board), 'state ' + state).toBe(false);
        expect(wb.firmwareReadOnlyForBoard(board), 'state ' + state + ' fw').toEqual(invalidHandshakeInfo());
      }
      for (const state of ['idle', 'rejected', 'acquiring', 'single', 'starting', 'stopping'] as const) {
        rt.state = state;
        expect(wb.boardHandshakeValid(board), 'state ' + state).toBe(true);
        expect(wb.firmwareReadOnlyForBoard(board), 'state ' + state + ' fw').toMatchObject({
          handshakeValid: true, identityConsistent: true, gateCode: 'ok', recommendation: 'identity_consistent', packageStatus: 'not_verified',
        });
      }
    } finally { rt.state = 'idle'; }
    // No runtime for this board id: stale board.info alone cannot affirm.
    wb.runtimes.delete(board.id);
    try {
      expect(wb.boardHandshakeValid(board)).toBe(false);
      expect(wb.firmwareReadOnlyForBoard(board)).toEqual(invalidHandshakeInfo());
    } finally { wb.runtimes.set(board.id, rt); }
    // Null/undefined board: no handshake, all fields null, package not verified.
    expect(wb.boardHandshakeValid(null)).toBe(false);
    expect(wb.boardHandshakeValid(undefined)).toBe(false);
    expect(wb.firmwareReadOnlyForBoard(null)).toEqual(invalidHandshakeInfo());
    expect(wb.firmwareReadOnlyForBoard(undefined)).toEqual(invalidHandshakeInfo());
  });

  it('rejected identity conflicts/unverified and legacy firmware keep handshakeValid=true but never identity_consistent', async () => {
    const conflict = await addSim('conflict', false);
    await waitFor(() => wb.findRuntime(conflict.id)?.state === 'rejected' && wb.boardHandshakeValid(conflict), 4000, 'conflict rejected');
    expect(wb.boardHandshakeValid(conflict)).toBe(true);
    expect(wb.firmwareReadOnlyForBoard(conflict)).toMatchObject({
      handshakeValid: true, identityConsistent: false, interfaceConflict: false, interfaceConflictRole: null,
      gateCode: 'conflict', recommendation: 'verify_on_desktop', packageStatus: 'not_verified',
      target: 2, observed: 1, status: 2, layoutId: 1, flashKiB: 128, boot: 123,
    });
    const unknown = await addSim('unverified', false);
    await waitFor(() => wb.findRuntime(unknown.id)?.state === 'rejected' && wb.boardHandshakeValid(unknown), 4000, 'unverified rejected');
    expect(wb.firmwareReadOnlyForBoard(unknown)).toMatchObject({
      handshakeValid: true, identityConsistent: false, gateCode: 'unverified', recommendation: 'verify_on_desktop',
      packageStatus: 'not_verified', target: 2, observed: 0, status: 0, flashKiB: 0,
    });
    const legacy = await addSim('legacy', false);
    await waitFor(() => wb.findRuntime(legacy.id)?.state === 'idle' && wb.boardHandshakeValid(legacy), 4000, 'legacy idle');
    const legacyFw = wb.firmwareReadOnlyForBoard(legacy);
    expect(legacyFw).toMatchObject({
      handshakeValid: true, identityConsistent: false, interfaceConflict: false, interfaceConflictRole: null,
      gateCode: 'legacy', recommendation: 'verify_on_desktop', packageStatus: 'not_verified',
      target: null, observed: null, status: null, layoutId: null, flashKiB: null, devId: null, revId: null,
      boot: 123, firmwareVersion: '1.0.2',
    });
  });

  it('handshaking/reconnect, role switch and disconnect invalidate old INFO; only the new live handshake affirms', async () => {
    const board = await addSim('h743');
    const rt = wb.findRuntime(board.id)!;
    const oldInfo = board.info!;
    // Hold the GET_INFO write so the board stays in handshaking while old INFO is still attached.
    const transport = rt.transport;
    const origWrite = transport.write.bind(transport);
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    let held = false;
    transport.write = async (bytes: Uint8Array) => {
      if (!held && decodeFrame(bytes).kind === T_GET_INFO) { held = true; await gate; }
      return origWrite(bytes);
    };
    try {
      const pending = wb.reconnectBoard(board.id);
      await waitFor(() => board.state === 'handshaking' && held, 3000, 'handshaking with held GET_INFO');
      expect(wb.boardHandshakeValid(board)).toBe(false);
      expect(wb.firmwareReadOnlyForBoard(board)).toEqual(invalidHandshakeInfo());
      // board.info may still carry the previous INFO object until the next syncBoard; the handshake guard, not INFO removal,
      // is what must suppress the affirmative hint during handshaking.
      // 在下次 syncBoard 前 board.info 可能仍残留旧对象；此处由握手 guard 而非 INFO 清空来阻止肯定结论。
      expect(board.info === null || board.info === oldInfo, 'board.info may be stale or cleared during handshake').toBe(true);
      release();
      expect(await pending).toBe(true);
    } finally {
      release();
      transport.write = origWrite;
    }
    expect(board.state).toBe('idle');
    expect(board.info).not.toBe(oldInfo);
    expect(wb.boardHandshakeValid(board)).toBe(true);
    expect(wb.firmwareReadOnlyForBoard(board)).toMatchObject({ handshakeValid: true, identityConsistent: true, gateCode: 'ok', recommendation: 'identity_consistent' });
    expect(wb.firmwareReadOnlyForBoard({ ...board, info: oldInfo } as BoardState)).toEqual(invalidHandshakeInfo());
    // Sim virtual role switch builds a fresh handshake; the previous INFO object stays stale.
    const beforeRole = board.info!;
    expect(await wb.setBoardRole(board.id, 2)).toBe(true);
    expect(board.role).toBe(2);
    expect(board.info).not.toBe(beforeRole);
    expect(wb.boardHandshakeValid(board)).toBe(true);
    expect(wb.firmwareReadOnlyForBoard(board)).toMatchObject({ handshakeValid: true, identityConsistent: true, gateCode: 'ok', target: 2, boot: 123 });
    expect(wb.firmwareReadOnlyForBoard({ ...board, info: beforeRole } as BoardState)).toEqual(invalidHandshakeInfo());
    // Direct disconnect clears runtime INFO; even a board object still carrying old INFO must fail closed.
    const currentInfo = board.info!;
    await rt.disconnect();
    expect(wb.boardHandshakeValid(board)).toBe(false);
    expect(wb.firmwareReadOnlyForBoard(board)).toEqual(invalidHandshakeInfo());
    expect(wb.firmwareReadOnlyForBoard({ ...board, info: currentInfo } as BoardState)).toEqual(invalidHandshakeInfo());
    // Reconnect restores a valid handshake and an affirmative identity hint.
    expect(await wb.reconnectBoard(board.id)).toBe(true);
    await waitFor(() => wb.boardHandshakeValid(board) && board.state === 'idle', 4000, 'reconnected');
    expect(wb.firmwareReadOnlyForBoard(board)).toMatchObject({ handshakeValid: true, identityConsistent: true, recommendation: 'identity_consistent' });
  });
});

// ===========================================================================
// 3. Stale async 0x89 refresh invalidation / 旧异步 0x89 失效
// ===========================================================================
describe('refreshProfileStatus stale-async guards: newer refresh/reconnect/re-handshake/control switch win', () => {
  it('same-board concurrent refresh: an older deferred result cannot overwrite the newer snapshot/problem/remote', async () => {
    const board = await addSim('h743');
    const rt = wb.findRuntime(board.id)!;
    await waitFor(() => wb.boardHandshakeValid(board) && rt.canUseProfiles, 4000, 'profiles ready');
    const orig = rt.requestProfileStatus.bind(rt);
    const oldDeferred = deferred<Awaited<ReturnType<typeof orig>>>();
    rt.requestProfileStatus = () => oldDeferred.promise;
    const oldRefresh = wb.refreshProfileStatus(board.id);
    expect(board.profileStatus, 'initial refresh clears snapshot before awaiting').toBeNull();
    rt.requestProfileStatus = orig;
    await wb.refreshProfileStatus(board.id);
    const fresh = plain(board.profileStatus);
    expect(fresh).toMatchObject({ boot: 123, tableVersion: 1, id: 0, n: 0, actualMhz: 0 });
    expect(plain(rt.profileStatus)).toEqual(fresh);
    expect(board.profileStatusProblem).toBeNull();
    expect(board.profileStatusRemote).toBe(false);
    expect(rt.profileStatusProblem).toBeNull();
    expect(rt.profileStatusRemote).toBe(false);
    oldDeferred.resolve({ ok: true, status: activeStaleSnapshot() });
    await oldRefresh;
    expect(plain(board.profileStatus), 'stale old refresh must not overwrite newer snapshot').toEqual(fresh);
    expect(plain(rt.profileStatus), 'runtime snapshot stays fresh').toEqual(fresh);
    expect(board.profileStatusProblem).toBeNull();
    expect(board.profileStatusRemote).toBe(false);
    expect(rt.profileStatusProblem).toBeNull();
    expect(rt.profileStatusRemote).toBe(false);
    expect(JSON.stringify(board.profileStatus)).not.toContain('999');
  });

  it('serial reconnect creates a new runtime; an old deferred refresh resolving afterwards is ignored', async () => {
    const board = await connectFakeBoard('v11h743');
    const rt1 = wb.findRuntime(board.id)!;
    expect(wb.boardHandshakeValid(board)).toBe(true);
    expect(wb.firmwareReadOnlyForBoard(board).identityConsistent).toBe(true);
    const orig1 = rt1.requestProfileStatus.bind(rt1);
    const oldDeferred = deferred<Awaited<ReturnType<typeof orig1>>>();
    rt1.requestProfileStatus = () => oldDeferred.promise;
    const oldRefresh = wb.refreshProfileStatus(board.id);
    expect(board.profileStatus).toBeNull();
    expect(await wb.reconnectBoard(board.id)).toBe(true);
    const rt2 = wb.findRuntime(board.id)!;
    expect(rt2).not.toBe(rt1);
    await waitFor(() => rt2.state === 'idle' && wb.boardHandshakeValid(board), 4000, 'rt2 idle');
    // Old result resolves after reconnect and before any fresh refresh: it must not write onto the new handshake.
    // Also poison the old runtime's problem/remote flags to prove those are never copied from the stale task.
    rt1.profileStatusProblem = 'stale old problem';
    rt1.profileStatusRemote = true;
    oldDeferred.resolve({ ok: true, status: activeStaleSnapshot() });
    await oldRefresh;
    expect(board.profileStatus, 'stale refresh after runtime replacement ignored').toBeNull();
    expect(rt2.profileStatus).toBeNull();
    expect(board.profileStatusProblem, 'stale problem not copied').toBeNull();
    expect(rt2.profileStatusProblem).toBeNull();
    expect(board.profileStatusRemote, 'stale remote flag not copied').toBe(false);
    expect(rt2.profileStatusRemote).toBe(false);
    expect(wb.boardHandshakeValid(board)).toBe(true);
    expect(wb.firmwareReadOnlyForBoard(board)).toMatchObject({ handshakeValid: true, identityConsistent: true, recommendation: 'identity_consistent' });
    await wb.refreshProfileStatus(board.id);
    const fresh = plain(board.profileStatus);
    expect(fresh).toMatchObject({ boot: 123, tableVersion: 1, id: 0, n: 0, actualMhz: 0 });
    expect(plain(rt2.profileStatus)).toEqual(fresh);
    expect(JSON.stringify(fresh)).not.toContain('999');
  });

  it('same-runtime re-handshake with a new boot invalidates an old deferred refresh', async () => {
    const board = await addSim('h743');
    const rt = wb.findRuntime(board.id)!;
    expect(rt.info!.boot).toBe(123);
    const sim = (rt.transport as unknown as { board: SimBoard }).board;
    const orig = rt.requestProfileStatus.bind(rt);
    const oldDeferred = deferred<Awaited<ReturnType<typeof orig>>>();
    rt.requestProfileStatus = () => oldDeferred.promise;
    const oldRefresh = wb.refreshProfileStatus(board.id);
    rt.requestProfileStatus = orig;
    expect(board.profileStatus).toBeNull();
    // Power-cycle the virtual board to boot=124 and re-handshake on the same runtime object.
    sim.reset(124);
    expect(await wb.reconnectBoard(board.id)).toBe(true);
    expect(rt.info!.boot).toBe(124);
    expect(board.info!.boot).toBe(124);
    expect(wb.boardHandshakeValid(board)).toBe(true);
    oldDeferred.resolve({ ok: true, status: activeStaleSnapshot() });
    await oldRefresh;
    expect(board.profileStatus, 'stale boot=123 refresh ignored after boot=124 handshake').toBeNull();
    expect(rt.profileStatus).toBeNull();
    expect(board.profileStatusProblem).toBeNull();
    expect(rt.profileStatusProblem).toBeNull();
    await wb.refreshProfileStatus(board.id);
    expect(board.profileStatus).toMatchObject({ boot: 124, tableVersion: 1, id: 0, n: 0, actualMhz: 0 });
    expect(JSON.stringify(board.profileStatus)).not.toContain('999');
  });

  it('serial control switch replaces the runtime and clears conflicts; an old deferred refresh cannot overwrite', async () => {
    const board = await connectFakeBoard('v11h743');
    const rt1 = wb.findRuntime(board.id)!;
    installSerialMode('v11h743usb2');
    await wb.connectRealDevice();
    await waitFor(() => wb.boards.length === 1 && board.interfaces.length === 2 && !wb.serialDialog.busy, 6000, 'merged dual port');
    expect(wb.findRuntime(board.id)).toBe(rt1);
    expect(board.interfaceConflict).toBeNull();
    expect(board.role).toBe(1);
    const orig = rt1.requestProfileStatus.bind(rt1);
    const oldDeferred = deferred<Awaited<ReturnType<typeof orig>>>();
    rt1.requestProfileStatus = () => oldDeferred.promise;
    const oldRefresh = wb.refreshProfileStatus(board.id);
    expect(board.profileStatus).toBeNull();
    expect(wb.requestSerialControlSwitch(board.id, 2)).toBe(true);
    expect(await wb.confirmSerialControlSwitch()).toBe(true);
    const rt2 = wb.findRuntime(board.id)!;
    expect(rt2).not.toBe(rt1);
    expect(board.role).toBe(2);
    expect(board.interfaceConflict).toBeNull();
    await waitFor(() => rt2.state === 'idle' && wb.boardHandshakeValid(board), 4000, 'rt2 idle after switch');
    rt1.profileStatusProblem = 'stale old problem';
    rt1.profileStatusRemote = true;
    oldDeferred.resolve({ ok: true, status: activeStaleSnapshot() });
    await oldRefresh;
    expect(board.profileStatus, 'stale refresh from old runtime ignored after control switch').toBeNull();
    expect(rt2.profileStatus).toBeNull();
    expect(board.profileStatusProblem, 'stale problem not copied after switch').toBeNull();
    expect(rt2.profileStatusProblem).toBeNull();
    expect(board.profileStatusRemote, 'stale remote flag not copied after switch').toBe(false);
    expect(rt2.profileStatusRemote).toBe(false);
    await wb.refreshProfileStatus(board.id);
    expect(board.profileStatus).toMatchObject({ boot: 123, tableVersion: 1, id: 0, n: 0, actualMhz: 0 });
    expect(plain(rt2.profileStatus)).toEqual(plain(board.profileStatus));
    expect(wb.firmwareReadOnlyForBoard(board)).toMatchObject({ handshakeValid: true, interfaceConflict: false, identityConsistent: true, recommendation: 'identity_consistent' });
  });
});

// ===========================================================================
// 4. Toast scoping / toast 作用域与多板切换
// ===========================================================================
describe('toast scoping: global vs board-scoped hints across board switches', () => {
  it('toast() stores optional boardId; visibleToastsForBoard/ toastVisibleForBoard keep globals and only the owning board', () => {
    ui.toasts.splice(0, ui.toasts.length);
    const idA = ui.toast('ok', 'A hint', 0, 'board-A');
    const idGlobal = ui.toast('warn', 'global warning', 0);
    const idB = ui.toast('info', 'B hint', 0, 'board-B');
    const itemA = ui.toasts.find((item) => item.id === idA)!;
    const itemGlobal = ui.toasts.find((item) => item.id === idGlobal)!;
    const itemB = ui.toasts.find((item) => item.id === idB)!;
    expect(itemA.boardId).toBe('board-A');
    expect(itemGlobal).not.toHaveProperty('boardId');
    expect(itemB.boardId).toBe('board-B');
    expect(ui.toastVisibleForBoard(itemA, 'board-A')).toBe(true);
    expect(ui.toastVisibleForBoard(itemA, 'board-B')).toBe(false);
    expect(ui.toastVisibleForBoard(itemA, null)).toBe(false);
    expect(ui.toastVisibleForBoard(itemGlobal, 'board-A')).toBe(true);
    expect(ui.toastVisibleForBoard(itemGlobal, null)).toBe(true);
    expect(ui.visibleToastsForBoard(ui.toasts, 'board-A').map((item) => item.text)).toEqual(['A hint', 'global warning']);
    expect(ui.visibleToastsForBoard(ui.toasts, 'board-B').map((item) => item.text)).toEqual(['global warning', 'B hint']);
    expect(ui.visibleToastsForBoard(ui.toasts, null).map((item) => item.text)).toEqual(['global warning']);
  });

  it('workbench start/record/reconnect success hints carry boardId; warnings stay global; old async completion stays scoped after board switch', async () => {
    const a = await addSim('h743');
    const b = await addSim('h743');
    wb.selectBoard(a.id);
    ui.toasts.splice(0, ui.toasts.length);
    expect((await wb.startAcquisition(a.id)).ok).toBe(true);
    const startA = [...ui.toasts].reverse().find((item) => item.kind === 'ok' && item.text.includes(a.label));
    expect(startA, 'start success toast').toBeTruthy();
    expect(startA!.boardId).toBe(a.id);
    // Switching selected board hides A's board-scoped success hint, while global warnings remain visible.
    wb.selectBoard(b.id);
    expect(wb.selectedBoardId.value).toBe(b.id);
    expect(ui.visibleToastsForBoard(ui.toasts, wb.selectedBoardId.value).some((item) => item.id === startA!.id)).toBe(false);
    expect((await wb.startAcquisition(a.id)).ok, 'second start on acquiring board fails').toBe(false);
    const warn = [...ui.toasts].reverse().find((item) => item.kind === 'warn');
    expect(warn, 'global warning toast').toBeTruthy();
    expect(warn!.boardId, 'warnings remain global').toBeUndefined();
    expect(ui.toasts.some((item) => item.boardId === a.id && item.kind === 'warn')).toBe(false);
    expect(ui.visibleToastsForBoard(ui.toasts, b.id).some((item) => item.id === warn!.id)).toBe(true);
    // B start hint is scoped to B (not visible while A is selected).
    expect((await wb.startAcquisition(b.id)).ok).toBe(true);
    const startB = [...ui.toasts].reverse().find((item) => item.kind === 'ok' && item.text.includes(b.label));
    expect(startB?.boardId).toBe(b.id);
    expect(ui.visibleToastsForBoard(ui.toasts, b.id).some((item) => item.id === startB!.id)).toBe(true);
    expect(ui.visibleToastsForBoard(ui.toasts, a.id).some((item) => item.id === startB!.id)).toBe(false);
    // Record-start success hint also carries the owning board id.
    ui.toasts.splice(0, ui.toasts.length);
    expect(await wb.startRecording(a.id), 'start recording').toBe(true);
    const recToast = [...ui.toasts].reverse().find((item) => item.kind === 'ok');
    expect(recToast?.boardId).toBe(a.id);
    expect((await wb.stopBoard(a.id, { silent: true })).ok).toBe(true);
    await waitFor(() => !wb.findBoard(a.id)?.activeRecordingId, 4000, 'A recording stopped');
    // Old async reconnect task completes after the user switched to board B: its toast keeps boardId A and is hidden on B.
    const rtA = wb.findRuntime(a.id)!;
    // Hold the reconnect handshake so the old success toast is emitted only after the user selects board B.
    const transportA = rtA.transport;
    const origWriteA = transportA.write.bind(transportA);
    let release!: () => void;
    const gate = new Promise<void>((resolve) => { release = resolve; });
    let held = false;
    transportA.write = async (bytes: Uint8Array) => {
      if (!held && decodeFrame(bytes).kind === T_GET_INFO) { held = true; await gate; }
      return origWriteA(bytes);
    };
    ui.toasts.splice(0, ui.toasts.length);
    try {
      wb.selectBoard(a.id);
      const pending = wb.reconnectBoard(a.id);
      await waitFor(() => a.state === 'handshaking' && held, 3000, 'A handshaking with held GET_INFO');
      wb.selectBoard(b.id);
      expect(wb.selectedBoardId.value).toBe(b.id);
      release();
      expect(await pending).toBe(true);
      const reconnectToast = [...ui.toasts].reverse().find((item) => item.kind === 'ok' && item.text.includes(a.label));
      expect(reconnectToast, 'reconnect success toast').toBeTruthy();
      expect(reconnectToast!.boardId).toBe(a.id);
      expect(ui.toastVisibleForBoard(reconnectToast!, wb.selectedBoardId.value), 'old-board async success hidden on new board').toBe(false);
      expect(ui.visibleToastsForBoard(ui.toasts, wb.selectedBoardId.value).some((item) => item.id === reconnectToast!.id)).toBe(false);
      wb.selectBoard(a.id);
      expect(ui.visibleToastsForBoard(ui.toasts, wb.selectedBoardId.value).some((item) => item.id === reconnectToast!.id)).toBe(true);
    } finally {
      release();
      transportA.write = origWriteA;
    }
  });
});

// ===========================================================================
// 5. Same-UID dual-port identity/boot consistency / 同 UID 双口一致性
// ===========================================================================
describe('same-UID dual-port checks: merge, boot mismatch interface conflict and recovery', () => {
  it('same UID/boot merge keeps one board/control runtime, records two interfaces, clears conflict and scopes the merge hint', async () => {
    const board = await connectFakeBoard('v11h743');
    const rt = wb.findRuntime(board.id)!;
    expect(board.sourceKind).toBe('serial');
    expect(board.role).toBe(1);
    expect(board.interfaces.map((i) => ({ role: i.role, active: i.active, present: i.present }))).toEqual([{ role: 1, active: true, present: true }]);
    expect(board.interfaceConflict).toBeNull();
    expect(wb.boardHandshakeValid(board)).toBe(true);
    expect(wb.firmwareReadOnlyForBoard(board)).toMatchObject({
      handshakeValid: true, interfaceConflict: false, interfaceConflictRole: null, identityConsistent: true,
      gateCode: 'ok', recommendation: 'identity_consistent', packageStatus: 'not_verified',
    });
    ui.toasts.splice(0, ui.toasts.length);
    installSerialMode('v11h743usb2');
    await wb.connectRealDevice();
    await waitFor(() => wb.boards.length === 1 && board.interfaces.length === 2 && !wb.serialDialog.busy, 6000, 'merged');
    expect(wb.boards[0], 'existing board kept').toBe(board);
    expect(wb.findRuntime(board.id), 'existing controller runtime kept').toBe(rt);
    expect(board.roleOptions).toEqual([1, 2]);
    expect(board.role, 'control role stays on primary').toBe(1);
    expect(board.interfaces.map((i) => ({ role: i.role, active: i.active, present: i.present }))).toEqual([
      { role: 1, active: true, present: true },
      { role: 2, active: false, present: true },
    ]);
    expect(board.interfaceConflict, 'successful merge clears any stale conflict').toBeNull();
    expect(wb.firmwareReadOnlyForBoard(board)).toMatchObject({ handshakeValid: true, interfaceConflict: false, identityConsistent: true, recommendation: 'identity_consistent' });
    expect(wb.serialPorts.get(board.id)?.size).toBe(2);
    expect(wb.selectedBoardId.value).toBe(board.id);
    const mergeToast = ui.toasts.find((item) => item.kind === 'info' && item.text.includes(board.label));
    expect(mergeToast, 'merge info toast').toBeTruthy();
    expect(mergeToast!.boardId).toBe(board.id);
    expect(ui.visibleToastsForBoard(ui.toasts, board.id).some((item) => item.id === mergeToast!.id)).toBe(true);
  });

  it('same-UID different-boot second interface is rejected as interface conflict, never merged; a later matching merge clears it', async () => {
    const board = await connectFakeBoard('v11h743');
    const rt = wb.findRuntime(board.id)!;
    const originalInfo = board.info!;
    expect(originalInfo.boot).toBe(123);
    ui.toasts.splice(0, ui.toasts.length);
    installSerialMode('v11h743usb2boot');
    await wb.connectRealDevice();
    await waitFor(() => wb.boards.length === 1 && !wb.serialDialog.busy && board.interfaceConflict !== null, 6000, 'boot conflict recorded');
    // Candidate live board was released; the existing board/info/runtime and single interface stay untouched.
    expect(wb.boards.length).toBe(1);
    expect(wb.boards[0]).toBe(board);
    expect(wb.findRuntime(board.id)).toBe(rt);
    expect(board.info).toBe(originalInfo);
    expect(board.info!.boot).toBe(123);
    expect(board.interfaces.map((i) => i.role)).toEqual([1]);
    expect(board.roleOptions).toEqual([1]);
    expect(wb.serialPorts.get(board.id)?.size).toBe(1);
    expect(board.role).toBe(1);
    expect(board.interfaceConflict).toMatchObject({ role: 2 });
    expect(board.interfaceConflict!.detail).toContain('boot=123/124');
    expect(board.interfaceConflict!.detail).toContain('target=2/2');
    expect(board.interfaceConflict!.detail).toContain('layout=1/1');
    expect(wb.boardHandshakeValid(board)).toBe(true);
    const fw = wb.firmwareReadOnlyForBoard(board);
    expect(fw).toMatchObject({
      handshakeValid: true, interfaceConflict: true, interfaceConflictRole: 2, identityConsistent: false,
      gateCode: 'conflict', recommendation: 'verify_on_desktop', packageStatus: 'not_verified',
      target: 2, observed: 2, status: 1, layoutId: 1, flashKiB: 2048, devId: 0x0450, revId: 0x2003, boot: 123, firmwareVersion: '1.1.0',
    });
    // Conflict is an error/log (serialDialog), not a board-scoped success toast.
    expect(wb.serialDialog.errorKind).toBe('conflict');
    expect(wb.serialDialog.errorText.length).toBeGreaterThan(0);
    expect(ui.toasts.some((item) => item.boardId === board.id), 'no board success toast for rejected interface').toBe(false);
    // After a valid later handshake/merge the conflict flag is cleared and identity-consistent may be shown again.
    installSerialMode('v11h743usb2');
    await wb.connectRealDevice();
    await waitFor(() => wb.boards.length === 1 && board.interfaces.length === 2 && !wb.serialDialog.busy, 6000, 'matching merge after conflict');
    expect(board.interfaceConflict).toBeNull();
    expect(board.interfaces.map((i) => i.role)).toEqual([1, 2]);
    expect(wb.firmwareReadOnlyForBoard(board)).toMatchObject({
      handshakeValid: true, interfaceConflict: false, interfaceConflictRole: null, identityConsistent: true,
      gateCode: 'ok', recommendation: 'identity_consistent', packageStatus: 'not_verified',
    });
  });
});

// ===========================================================================
// 6. Single-interface note data + bilingual copy / 单接口提示数据与双语文案
// ===========================================================================
describe('single-interface notes and bilingual read-only copy', () => {
  it('serial single interface, merged dual interface and virtual simulator expose honest interface data', async () => {
    const serial = await connectFakeBoard('v11h743');
    expect(serial.sourceKind).toBe('serial');
    expect(serial.interfaces).toHaveLength(1);
    expect(serial.interfaces[0]).toMatchObject({ role: 1, present: true, active: true });
    expect(serial.interfaceConflict).toBeNull();
    // The firmware identity summary binds to the live handshake and carries no package approval.
    expect(wb.firmwareReadOnlyForBoard(serial)).toMatchObject({ handshakeValid: true, identityConsistent: true, gateCode: 'ok', recommendation: 'identity_consistent', packageStatus: 'not_verified' });
    const sim = await addSim('h743');
    expect(sim.sourceKind).toBe('sim');
    expect(sim.interfaces).toHaveLength(2);
    expect(sim.interfaces.map((i) => ({ role: i.role, present: i.present, active: i.active }))).toEqual([
      { role: 1, present: true, active: true },
      { role: 2, present: true, active: false },
    ]);
    expect(sim.interfaceConflict).toBeNull();
    expect(wb.firmwareReadOnlyForBoard(sim)).toMatchObject({ handshakeValid: true, identityConsistent: true, gateCode: 'ok', recommendation: 'identity_consistent', packageStatus: 'not_verified' });
  });

  it('zh/en copy states identity-only, package not verified, single/dual/sim interface limits, H750 rollback and H743 non-OTA', () => {
    i18n.setLocale('zh');
    const zhMatch = i18n.t('sidebar.firmwareMatch');
    expect(zhMatch).toContain('板卡身份一致');
    expect(zhMatch).toContain('桌面端核验');
    expect(zhMatch).toContain('未核验');
    expect(zhMatch).not.toContain('目标匹配');
    const zhMismatch = i18n.t('sidebar.firmwareMismatch');
    expect(zhMismatch).toContain('不显示身份一致结论');
    expect(zhMismatch).toContain('桌面核验');
    expect(zhMismatch).toContain('不推荐');
    const zhConflict = i18n.t('sidebar.firmwarePortConflict');
    expect(zhConflict).toContain('双口身份冲突');
    expect(zhConflict).toContain('不显示身份一致结论');
    expect(zhConflict).toContain('未合并');
    const zhSingle = i18n.t('sidebar.firmwareConnectedSingle', { roles: 'USB1' });
    expect(zhSingle).toContain('已连接 1 个接口');
    expect(zhSingle).toContain('USB1');
    expect(zhSingle).toContain('不可做');
    expect(zhSingle).toContain('不会开放烧录');
    const zhDual = i18n.t('sidebar.firmwareConnectedDual', { n: 2, roles: 'USB1 + USB2', active: 'USB1' });
    expect(zhDual).toContain('2 个接口');
    expect(zhDual).toContain('USB1 + USB2');
    expect(zhDual).toContain('不烧录');
    const zhSim = i18n.t('sidebar.firmwareSimInterfaces', { roles: 'USB1 + USB2' });
    expect(zhSim).toContain('虚拟');
    expect(zhSim).toContain('不会开放烧录');
    const zhNote = i18n.t('boards.l1.firmwareNote');
    for (const token of ['未核验', '不下载', '不安装', '不擦除', '不烧录', '不会因此开放烧录', 'H750', 'H743', 'OTA']) expect(zhNote).toContain(token);
    expect(i18n.t('sidebar.firmwarePackageUnverified')).toContain('未核验');
    const zhLimits = i18n.t('sidebar.firmwareLimits');
    for (const token of ['硬件写入未开放', '未实板验证', 'H750', 'H743', 'OTA']) expect(zhLimits).toContain(token);
    i18n.setLocale('en');
    const enMatch = i18n.t('sidebar.firmwareMatch');
    expect(enMatch).toContain('Board identity is consistent');
    expect(enMatch).toContain('desktop');
    expect(enMatch).toContain('never installs or flashes');
    expect(enMatch).not.toContain('Target matches');
    const enMismatch = i18n.t('sidebar.firmwareMismatch');
    expect(enMismatch).toContain('no identity-consistent conclusion');
    expect(enMismatch).toContain('desktop');
    expect(enMismatch).toContain('does not recommend');
    const enConflict = i18n.t('sidebar.firmwarePortConflict');
    expect(enConflict).toContain('Dual-port identity conflict');
    expect(enConflict).toContain('no identity-consistent conclusion');
    const enSingle = i18n.t('sidebar.firmwareConnectedSingle', { roles: 'USB1' });
    expect(enSingle).toContain('1 interface connected');
    expect(enSingle).toContain('USB1');
    expect(enSingle).toContain('Not available');
    expect(enSingle).toContain('never enables flashing');
    const enDual = i18n.t('sidebar.firmwareConnectedDual', { n: 2, roles: 'USB1 + USB2', active: 'USB1' });
    expect(enDual).toContain('2 interfaces');
    expect(enDual).toContain('never downloads');
    const enSim = i18n.t('sidebar.firmwareSimInterfaces', { roles: 'USB1 + USB2' });
    expect(enSim).toContain('Simulated interfaces');
    expect(enSim).toContain('would not enable flashing');
    const enNote = i18n.t('boards.l1.firmwareNote');
    for (const token of ['not verified', 'never downloads', 'installs', 'erases', 'flashes', 'H750', 'H743', 'OTA']) expect(enNote).toContain(token);
    expect(i18n.t('sidebar.firmwarePackageUnverified')).toContain('not verified');
    const enLimits = i18n.t('sidebar.firmwareLimits');
    for (const token of ['Hardware writes are not enabled', 'not verified on real hardware', 'H750', 'H743', 'OTA']) expect(enLimits).toContain(token);
    i18n.setLocale('zh');
  });
});

// ===========================================================================
// 7. No firmware write/download/erase/flash/upgrade surface / 无写入断言
// ===========================================================================
describe('read-only web guarantee: no firmware write/download/erase/flash/upgrade surface', () => {
  it('source exports and routes contain no firmware write/install/flash/erase/upgrade API; simulator has no write concepts', () => {
    const srcRoot = fileURLToPath(new URL('../../src', import.meta.url));
    const files: string[] = [];
    const walk = (dir: string): void => {
      for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
        const full = path.join(dir, entry.name);
        if (entry.isDirectory()) walk(full);
        else if (/\.(ts|vue)$/.test(entry.name)) files.push(full);
      }
    };
    walk(srcRoot);
    expect(files.length).toBeGreaterThan(50);
    const exported: string[] = [];
    for (const file of files) {
      const text = fs.readFileSync(file, 'utf8');
      for (const match of text.matchAll(/export\s+(?:async\s+)?(?:function|const|let|var|class)\s+([A-Za-z0-9_$]+)/g)) exported.push(match[1]!);
      for (const match of text.matchAll(/export\s*\{([^}]*)\}/g)) {
        for (const part of match[1]!.split(',')) {
          const name = part.trim().split(/\s+as\s+/).pop()?.trim();
          if (name) exported.push(name);
        }
      }
    }
    const firmwareWriteExports = exported.filter((name) =>
      /(firmware|flash|erase|burn|rollback|downgrade|upgrade|install)/i.test(name)
      && !/^firmwareReadOnly/.test(name)
      && !/^NOMINAL_FLASH/i.test(name)
      && !/^(toggleFixed|fixed)/i.test(name)
      && !/^(promptInstall|dismissInstall)$/.test(name));
    expect(firmwareWriteExports, 'no firmware write/flash/erase/install/upgrade exports').toEqual([]);
    // Only the two read-only firmware summary helpers are exported from the workbench firmware surface.
    expect(Object.keys(wb).filter((name) => /firmware/i.test(name)).sort()).toEqual(['firmwareReadOnlyForBoard', 'firmwareReadOnlyForInfo']);
    for (const forbidden of ['installFirmware', 'flashFirmware', 'eraseFirmware', 'downloadFirmware', 'writeFirmware', 'programFirmware', 'upgradeFirmware', 'rollbackFirmware']) {
      expect(Object.keys(wb)).not.toContain(forbidden);
    }
    // Routes/pages: PageId union has no firmware/install/flash/upgrade route.
    const uiText = fs.readFileSync(path.join(srcRoot, 'app', 'ui.ts'), 'utf8');
    const pageMatch = uiText.match(/export type PageId = ([^;]+);/);
    expect(pageMatch, 'PageId union found').toBeTruthy();
    expect(pageMatch![1], 'no firmware route').not.toMatch(/firmware|install|flash|erase|upgrade/i);
    // Simulator has no hardware write/install concepts (only read-only identity 'flashKiB' evidence).
    const simText = files.filter((file) => file.includes(path.join('core', 'sim'))).map((file) => fs.readFileSync(file, 'utf8')).join('\n');
    expect(simText).not.toMatch(/hardware_writes|write_blocks|sim_installs|install_gate|SimulatedUpdater|firmware_install/);
    expect(simText).not.toMatch(/\berase\b|\bflashFirmware\b|\bwriteFirmware\b/i);
  });
});
