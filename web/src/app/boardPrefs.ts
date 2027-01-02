// Per-board acquisition preferences for the V1.1 dual-firmware / profile workflow.
// 按板隔离的 V1.1 双固件/连续档偏好：仅在用户显式选择或确认时写入，绝不用于推断型号/目标。
import type { AcquisitionStrategy, Info } from '../core/protocol';

export const BOARD_PREFS_KEY = 'arrayreader.web.v2.boardPrefs';

export const BOARD_PREF_STRATEGIES: readonly AcquisitionStrategy[] = ['precision', 'low-latency', 'high-speed', 'extreme'];

/** One persisted explicit choice for a physical board interface. / 单块板单个接口的显式选择。 */
export interface BoardPrefRecord {
  strategy: AcquisitionStrategy;
  /** Precision profile id; null for low-latency (and when no precision choice exists). / 精度档 ID；低延迟为 null。 */
  profileId: number | null;
  /** Legacy START mode (1=B, 2=P2); never used to infer target/model. / 旧 START 模式。 */
  mode: number;
  /** Rate text for low-latency, or the selected profile's actual mHz text. / 低延迟速率文本或所选档实际 mHz 文本。 */
  rateText: string;
  /** Explicit user acknowledgement of experimental profiles (F/U). / 是否已主动确认实验档。 */
  experimentalAck: boolean;
}

export type BoardPrefTable = Record<string, BoardPrefRecord>;

export interface StorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
  removeItem?(key: string): void;
}

export interface BoardPrefIdentity {
  model: number;
  target: number;
  layout: number;
  uidHex: string;
  role: number;
}

function defaultStorage(): StorageLike | null {
  try {
    if (typeof localStorage !== 'undefined' && localStorage) return localStorage as unknown as StorageLike;
  } catch {
    // Storage can throw in hardened/private contexts; preferences are optional. / 隐私模式可能抛错，偏好非必需。
  }
  return null;
}

function resolveStorage(storage?: StorageLike | null): StorageLike | null {
  return storage === undefined ? defaultStorage() : storage;
}

/** Identity tuple used only for storage isolation; it never back-fills target/model from history. */
/** 仅用于存储隔离的身份元组；绝不用历史偏好回填 target/model。 */
export function boardPrefIdentity(info: Info | null | undefined, role: number): BoardPrefIdentity | null {
  if (!info) return null;
  const uidHex = String(info.uidHex ?? '').toUpperCase();
  if (!uidHex) return null;
  const identity = info.identity ?? null;
  return {
    model: Number(info.model) || 0,
    target: identity ? Number(identity.target) || 0 : 0,
    layout: identity ? Number(identity.layoutId) || 0 : 0,
    uidHex,
    role: Number(role) || 0
  };
}

/** Storage key `model|target|layout|uidHex|role`; absent identity fields stay 0 (unknown). */
/** 存储键 `model|target|layout|uidHex|role`；身份缺失字段保持 0（未知），不猜。 */
export function boardPrefKey(info: Info | null | undefined, role: number): string | null {
  const id = boardPrefIdentity(info, role);
  if (!id) return null;
  return id.model + '|' + id.target + '|' + id.layout + '|' + id.uidHex + '|' + id.role;
}

function isStrategy(value: unknown): value is AcquisitionStrategy {
  return value === 'precision' || value === 'low-latency' || value === 'high-speed' || value === 'extreme';
}

/** Validate and canonicalise one stored record; malformed records are ignored, never repaired via guessing. */
/** 校验并规范化单条记录；畸形记录直接忽略，不做猜测性修复。 */
export function sanitizeBoardPref(raw: unknown): BoardPrefRecord | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const r = raw as Record<string, unknown>;
  if (!isStrategy(r.strategy)) return null;
  let profileId: number | null = null;
  if (r.profileId !== null && r.profileId !== undefined) {
    const n = Number(r.profileId);
    if (!Number.isInteger(n) || n < 1 || n > 255) return null;
    profileId = n;
  }
  const mode = Number(r.mode);
  const rateText = typeof r.rateText === 'string' ? r.rateText.trim().slice(0, 32) : '';
  return {
    strategy: r.strategy,
    profileId,
    mode: Number.isInteger(mode) && mode >= 0 ? mode : 0,
    rateText,
    experimentalAck: r.experimentalAck === true
  };
}

function readRaw(storage: StorageLike | null): string | null {
  if (!storage) return null;
  try {
    return storage.getItem(BOARD_PREFS_KEY);
  } catch {
    return null;
  }
}

/** Load all valid records; corrupted JSON yields an empty table without touching storage. */
/** 读取全部有效记录；JSON 损坏时返回空表且不改写存储。 */
export function loadBoardPrefs(storage?: StorageLike | null): BoardPrefTable {
  const s = resolveStorage(storage);
  const raw = readRaw(s);
  if (!raw) return {};
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return {};
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
  const out: BoardPrefTable = {};
  for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
    if (!key || key.length > 256) continue;
    const record = sanitizeBoardPref(value);
    if (record) out[key] = record;
  }
  return out;
}

function writeTable(table: BoardPrefTable, storage: StorageLike | null): boolean {
  if (!storage) return false;
  try {
    storage.setItem(BOARD_PREFS_KEY, JSON.stringify(table));
    return true;
  } catch {
    return false;
  }
}

export function getBoardPref(info: Info | null | undefined, role: number, storage?: StorageLike | null): BoardPrefRecord | null {
  const key = boardPrefKey(info, role);
  if (!key) return null;
  const record = loadBoardPrefs(storage)[key];
  return record ? { ...record } : null;
}

/** Persist one explicit choice. Returns false when storage is unavailable or the record is malformed. */
/** 持久化一次显式选择；存储不可用或记录非法时返回 false。 */
export function setBoardPref(info: Info | null | undefined, role: number, record: BoardPrefRecord, storage?: StorageLike | null): boolean {
  const key = boardPrefKey(info, role);
  const clean = sanitizeBoardPref(record);
  if (!key || !clean) return false;
  const table = loadBoardPrefs(storage);
  const previous = table[key];
  if (previous && previous.strategy === clean.strategy && previous.profileId === clean.profileId && previous.mode === clean.mode && previous.rateText === clean.rateText && previous.experimentalAck === clean.experimentalAck) {
    return true;
  }
  table[key] = clean;
  return writeTable(table, resolveStorage(storage));
}

export function clearBoardPref(info: Info | null | undefined, role: number, storage?: StorageLike | null): boolean {
  const key = boardPrefKey(info, role);
  if (!key) return false;
  const s = resolveStorage(storage);
  const table = loadBoardPrefs(storage);
  if (!(key in table)) return true;
  delete table[key];
  return writeTable(table, s);
}

/** Test/debug helper: remove all board preferences. / 测试与调试用：清除全部按板偏好。 */
export function clearBoardPrefs(storage?: StorageLike | null): boolean {
  const s = resolveStorage(storage);
  if (!s) return false;
  try {
    if (typeof s.removeItem === 'function') s.removeItem(BOARD_PREFS_KEY);
    else s.setItem(BOARD_PREFS_KEY, '{}');
    return true;
  } catch {
    return false;
  }
}
