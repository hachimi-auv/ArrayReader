// Round 8: board-scoped acquisition preferences (V1.1).
// 第 8 轮：按板隔离的采集偏好（V1.1）；偏好绝不用于推断 target/model。
import { describe, expect, it } from 'vitest';
import type { Info } from '../../src/core/protocol';
import {
  BOARD_PREFS_KEY, boardPrefIdentity, boardPrefKey, clearBoardPref, clearBoardPrefs, getBoardPref,
  loadBoardPrefs, sanitizeBoardPref, setBoardPref, type BoardPrefRecord, type StorageLike
} from '../../src/app/boardPrefs';

function fakeStorage(initial: Record<string, string> = {}): StorageLike & { data: Record<string, string>; writes: number } {
  const data: Record<string, string> = { ...initial };
  return {
    data,
    writes: 0,
    getItem(key: string) { return key in data ? data[key]! : null; },
    setItem(key: string, value: string) { this.writes++; data[key] = value; },
    removeItem(key: string) { delete data[key]; }
  };
}

function infoOf(options: { model?: number; uidHex?: string; target?: number; layout?: number; noIdentity?: boolean } = {}): Info {
  const base = { model: options.model ?? 1, uidHex: options.uidHex ?? '0123456789ABCDEF12345678' };
  if (options.noIdentity) return base as unknown as Info;
  return {
    ...base,
    identity: {
      format: 1, target: options.target ?? 2, observed: options.target ?? 2, status: 1,
      flashKiB: 2048, devId: 0x0450, revId: 0x2003, layoutId: options.layout ?? 1
    }
  } as unknown as Info;
}

const baseRecord: BoardPrefRecord = { strategy: 'precision', profileId: 4, mode: 2, rateText: '100', experimentalAck: false };

describe('boardPrefKey isolation / 隔离键', () => {
  it('uses model|target|layout|uidHex|role exactly', () => {
    expect(boardPrefKey(infoOf({ target: 2, layout: 1, uidHex: 'aabbccddeeff001122334455' }), 1)).toBe('1|2|1|AABBCCDDEEFF001122334455|1');
    expect(boardPrefKey(infoOf({ target: 1, layout: 1, uidHex: 'aabbccddeeff001122334455' }), 1)).toBe('1|1|1|AABBCCDDEEFF001122334455|1');
    expect(boardPrefKey(infoOf({ target: 2, layout: 1, uidHex: 'aabbccddeeff001122334455' }), 2)).toBe('1|2|1|AABBCCDDEEFF001122334455|2');
  });
  it('keeps legacy boards at target=0/layout=0 and never guesses', () => {
    const legacy = infoOf({ noIdentity: true, uidHex: 'C0FB1D072A25054F743E6E57' });
    expect(boardPrefIdentity(legacy, 1)).toEqual({ model: 1, target: 0, layout: 0, uidHex: 'C0FB1D072A25054F743E6E57', role: 1 });
    expect(boardPrefKey(legacy, 1)).toBe('1|0|0|C0FB1D072A25054F743E6E57|1');
  });
  it('isolates model, target, layout, uid and role combinations', () => {
    const keys = new Set([
      boardPrefKey(infoOf({ model: 1, target: 2, layout: 1 }), 1),
      boardPrefKey(infoOf({ model: 1, target: 1, layout: 1 }), 1),
      boardPrefKey(infoOf({ model: 1, target: 2, layout: 2 }), 1),
      boardPrefKey(infoOf({ model: 1, target: 2, layout: 1, uidHex: 'FFEEDDCCBBAA998877665544' }), 1),
      boardPrefKey(infoOf({ model: 0xFF01, target: 2, layout: 1 }), 1),
      boardPrefKey(infoOf({ model: 1, target: 2, layout: 1 }), 2)
    ]);
    expect(keys.size).toBe(6);
  });
  it('returns null without an INFO or UID', () => {
    expect(boardPrefKey(null, 1)).toBeNull();
    expect(boardPrefKey(undefined, 1)).toBeNull();
    expect(boardPrefKey({ model: 1, uidHex: '', identity: null } as unknown as Info, 1)).toBeNull();
  });
});

describe('board preference storage / 偏好持久化', () => {
  it('round-trips an explicit record under the documented key', () => {
    const storage = fakeStorage();
    const info = infoOf();
    expect(setBoardPref(info, 1, baseRecord, storage)).toBe(true);
    expect(Object.keys(storage.data)).toEqual([BOARD_PREFS_KEY]);
    expect(JSON.parse(storage.data[BOARD_PREFS_KEY]!)).toEqual({ [boardPrefKey(info, 1)!]: baseRecord });
    expect(getBoardPref(info, 1, storage)).toEqual(baseRecord);
    expect(getBoardPref(info, 2, storage)).toBeNull();
    expect(getBoardPref(infoOf({ target: 1 }), 1, storage)).toBeNull();
  });
  it('does not rewrite identical records and keeps other boards', () => {
    const storage = fakeStorage();
    const h743 = infoOf({ target: 2 });
    const h750 = infoOf({ target: 1 });
    setBoardPref(h743, 1, baseRecord, storage);
    setBoardPref(h750, 1, { ...baseRecord, strategy: 'low-latency', profileId: null, rateText: '123.456' }, storage);
    const writesBefore = storage.writes;
    setBoardPref(h743, 1, { ...baseRecord }, storage);
    expect(storage.writes).toBe(writesBefore);
    const table = loadBoardPrefs(storage);
    expect(Object.keys(table).length).toBe(2);
    expect(table[boardPrefKey(h743, 1)!]!.strategy).toBe('precision');
    expect(table[boardPrefKey(h750, 1)!]!.strategy).toBe('low-latency');
  });
  it('supports experimental acknowledgement and clears a record', () => {
    const storage = fakeStorage();
    const info = infoOf({ target: 2 });
    const ack: BoardPrefRecord = { strategy: 'extreme', profileId: 9, mode: 4, rateText: '1876.172', experimentalAck: true };
    expect(setBoardPref(info, 1, ack, storage)).toBe(true);
    expect(getBoardPref(info, 1, storage)?.experimentalAck).toBe(true);
    expect(clearBoardPref(info, 1, storage)).toBe(true);
    expect(getBoardPref(info, 1, storage)).toBeNull();
    expect(clearBoardPref(info, 1, storage)).toBe(true);
    expect(clearBoardPrefs(storage)).toBe(true);
    expect(storage.data[BOARD_PREFS_KEY]).toBeUndefined();
  });
  it('rejects malformed records and invalid storage input', () => {
    expect(sanitizeBoardPref(null)).toBeNull();
    expect(sanitizeBoardPref([])).toBeNull();
    expect(sanitizeBoardPref({ ...baseRecord, strategy: 'turbo' })).toBeNull();
    expect(sanitizeBoardPref({ ...baseRecord, profileId: 0 })).toBeNull();
    expect(sanitizeBoardPref({ ...baseRecord, profileId: 1.5 })).toBeNull();
    expect(sanitizeBoardPref({ ...baseRecord, profileId: 'x' })).toBeNull();
    expect(sanitizeBoardPref({ ...baseRecord, profileId: 300 })).toBeNull();
    expect(sanitizeBoardPref({ ...baseRecord, experimentalAck: 'yes' })).toEqual({ ...baseRecord, experimentalAck: false });
    expect(sanitizeBoardPref({ strategy: 'low-latency', profileId: null, mode: 'bad', rateText: ' 12.5 ', experimentalAck: true })).toEqual({
      strategy: 'low-latency', profileId: null, mode: 0, rateText: '12.5', experimentalAck: true
    });
    const storage = fakeStorage();
    expect(setBoardPref(infoOf(), 1, { ...baseRecord, strategy: 'nope' as BoardPrefRecord['strategy'] }, storage)).toBe(false);
    expect(storage.writes).toBe(0);
  });
  it('ignores corrupted JSON and malformed entries without touching storage', () => {
    const corrupted = fakeStorage({ [BOARD_PREFS_KEY]: '{not json' });
    expect(loadBoardPrefs(corrupted)).toEqual({});
    expect(corrupted.writes).toBe(0);
    const mixed = fakeStorage({ [BOARD_PREFS_KEY]: JSON.stringify({
      '1|2|1|AA|1': baseRecord,
      '1|2|1|BB|1': { ...baseRecord, strategy: 'bogus' },
      '1|2|1|CC|1': { ...baseRecord, profileId: -2 },
      '': baseRecord
    }) });
    expect(Object.keys(loadBoardPrefs(mixed))).toEqual(['1|2|1|AA|1']);
    expect(loadBoardPrefs(fakeStorage({ [BOARD_PREFS_KEY]: '[]' }))).toEqual({});
  });
  it('fails safely when storage is unavailable or throws', () => {
    const throws: StorageLike = { getItem() { throw new Error('denied'); }, setItem() { throw new Error('quota'); } };
    expect(loadBoardPrefs(throws)).toEqual({});
    expect(getBoardPref(infoOf(), 1, throws)).toBeNull();
    expect(setBoardPref(infoOf(), 1, baseRecord, throws)).toBe(false);
    expect(setBoardPref(infoOf(), 1, baseRecord, null)).toBe(false);
    expect(loadBoardPrefs(null)).toEqual({});
    expect(clearBoardPrefs(null)).toBe(false);
  });
  it('falls back to writing an empty object when removeItem is absent', () => {
    const storage = fakeStorage({ [BOARD_PREFS_KEY]: '{}' });
    expect(clearBoardPrefs({ getItem: storage.getItem.bind(storage), setItem: storage.setItem.bind(storage) })).toBe(true);
    expect(storage.data[BOARD_PREFS_KEY]).toBe('{}');
  });
});
