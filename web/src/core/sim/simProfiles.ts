// V1.1 fixed profile table and wire encoders used by the virtual board.
// V1.1 固定档表与虚拟板使用的线格式编码（与公共向量/固件字段字典逐字节一致）。
import {
  IDENTITY_CONSISTENT, MODE_B, MODE_F, MODE_P2, MODE_U, PROFILE_FLAG_AGGREGATE, PROFILE_FLAG_EXPERIMENTAL,
  PROFILE_FLAG_UNIPOLAR, ROLE_UART, ROLE_USB, TARGET_H743, TARGET_H750,
  type BoardIdentity, type ProfileEntry, type ProfileStatus
} from '../protocol';

export const SIM_PROFILE_TABLE_VERSION = 1;
export const SIM_PROFILE_FORMAT = 1;

// Fixed table from 02_通信与协议/10_双固件与精测档_V1.1增量.md §3 / B 返修02 字段字典.
// 固定档表（设计值，未经实板测量）。
export const SIM_FIXED_PROFILES: readonly ProfileEntry[] = Object.freeze([
  Object.freeze({ id: 1, mode: MODE_P2, n: 32, flags: PROFILE_FLAG_AGGREGATE, actualMhz: 10000, spanUs: 63920, integNs: 51000 }),
  Object.freeze({ id: 2, mode: MODE_P2, n: 10, flags: PROFILE_FLAG_AGGREGATE, actualMhz: 25000, spanUs: 19920, integNs: 51000 }),
  Object.freeze({ id: 3, mode: MODE_P2, n: 8, flags: PROFILE_FLAG_AGGREGATE, actualMhz: 50000, spanUs: 15920, integNs: 51000 }),
  Object.freeze({ id: 4, mode: MODE_P2, n: 5, flags: PROFILE_FLAG_AGGREGATE, actualMhz: 100000, spanUs: 9920, integNs: 51000 }),
  Object.freeze({ id: 5, mode: MODE_P2, n: 4, flags: PROFILE_FLAG_AGGREGATE, actualMhz: 125000, spanUs: 7920, integNs: 51000 }),
  Object.freeze({ id: 6, mode: MODE_P2, n: 2, flags: PROFILE_FLAG_AGGREGATE, actualMhz: 250000, spanUs: 3920, integNs: 51000 }),
  Object.freeze({ id: 7, mode: MODE_P2, n: 1, flags: 0, actualMhz: 500000, spanUs: 1920, integNs: 51000 }),
  Object.freeze({ id: 8, mode: MODE_F, n: 1, flags: PROFILE_FLAG_EXPERIMENTAL, actualMhz: 975609, spanUs: 984, integNs: 14000 }),
  Object.freeze({ id: 9, mode: MODE_U, n: 1, flags: PROFILE_FLAG_UNIPOLAR | PROFILE_FLAG_EXPERIMENTAL, actualMhz: 1876172, spanUs: 492, integNs: 14000 })
]);

/** Synthetic table damage used only to exercise host-side INFO validation. */
/** 仅用于主机侧 INFO 校验测试的合成档表损坏方式（不改变板端准入固定表）。 */
export type SimProfileTableFault =
  | 'empty'
  | 'truncated_prefix'
  | 'entry_length_mismatch'
  | 'zero_table_version'
  | 'duplicate_profile_id'
  | 'unknown_mode'
  | 'unknown_feature_bits'
  | 'zero_actual_mhz'
  | 'zero_n'
  | 'span_exceeds_period'
  | 'zero_span'
  | 'experimental_profile_missing_flag'
  | 'u_missing_experimental_flag'
  | 'uart_lists_f_u'
  | 'non_id1_profile_on_uart';

export function fixedProfile(id: number): ProfileEntry | undefined {
  return SIM_FIXED_PROFILES.find((p) => p.id === id);
}

export function cloneProfile(entry: ProfileEntry): ProfileEntry {
  return { ...entry };
}

/** effective_max_mhz = min(max_acq, this port max). / 有效上限取全局与端口较小者。 */
export function effectiveMaxMhz(maxAcqMhz: number, portMaxMhz: number): number {
  const a = maxAcqMhz >>> 0;
  const p = portMaxMhz >>> 0;
  return a < p ? a : p;
}

/** Group period in µs derived from actual_mhz (P2 exact; F=1025, U=533). */
/** 由实际 mHz 推得的组周期 µs（F≈1025、U≈533，按最近整数拍）。 */
export function profilePeriodUs(actualMhz: number): number {
  if (!(actualMhz > 0)) return 1;
  return Math.max(1, Math.round(1_000_000_000 / actualMhz));
}

/** Synthetic group-end conversion time (P2: 12+5N µs, F/U: 12 µs); design value only. */
/** 组末换算用时合成值（P2: 12+5N µs，F/U: 12 µs），仅设计值。 */
export function profileConvertUs(mode: number, n: number): number {
  if (mode === MODE_P2) return 12 + 5 * Math.max(1, n);
  return 12;
}

/** Offered entries per firmware fw_profile_offered_limited plus optional subset filter. */
/** 按固件 fw_profile_offered_limited 规则得出本口公告条目（再按 profileIds 子集过滤）。 */
export function buildOfferedProfiles(
  role: number,
  experimental: boolean,
  effectiveMax: number,
  profileIds: number[] | null | undefined
): ProfileEntry[] {
  const allowed = profileIds === null || profileIds === undefined ? null : new Set(profileIds);
  const out: ProfileEntry[] = [];
  for (const p of SIM_FIXED_PROFILES) {
    if ((p.flags & PROFILE_FLAG_EXPERIMENTAL) !== 0 && !experimental) continue;
    if (p.actualMhz > effectiveMax) continue;
    if (role === ROLE_USB) {
      // USB offers every candidate. / USB 公告全部候选档。
    } else if (role === ROLE_UART) {
      if (p.id !== 1) continue;
    } else {
      continue;
    }
    if (allowed !== null && !allowed.has(p.id)) continue;
    out.push(cloneProfile(p));
  }
  return out;
}

/** Up to 9 raw entries (unfiltered fixed table) for synthetic damaged tables. */
function rawEntriesForFault(fault: SimProfileTableFault, role: number, normal: ProfileEntry[]): ProfileEntry[] {
  const entries = normal.map(cloneProfile);
  if (fault === 'experimental_profile_missing_flag') {
    const f = fixedProfile(8)!;
    entries.push({ ...f, flags: f.flags & ~PROFILE_FLAG_EXPERIMENTAL });
  } else if (fault === 'u_missing_experimental_flag') {
    const u = fixedProfile(9)!;
    entries.push({ ...u, flags: PROFILE_FLAG_UNIPOLAR });
  } else if (fault === 'uart_lists_f_u' && role === ROLE_UART) {
    const f = fixedProfile(8)!;
    const u = fixedProfile(9)!;
    if (!entries.some((e) => e.id === f.id)) entries.push(cloneProfile(f));
    if (!entries.some((e) => e.id === u.id)) entries.push(cloneProfile(u));
  } else if (fault === 'non_id1_profile_on_uart' && role === ROLE_UART) {
    if (!entries.some((e) => e.id === 2)) entries.push(cloneProfile(fixedProfile(2)!));
  }
  return entries;
}

/** Encode the TLV 0x23 value (<BBH> prefix + 16 B entries) for one role. */
/** 编码本口 TLV 0x23 的值（<BBH> 前缀 + 每项 16 B）。 */
export function buildProfileTlvValue(
  normalEntries: ProfileEntry[],
  role: number,
  tableVersion = SIM_PROFILE_TABLE_VERSION,
  fault: SimProfileTableFault | null = null
): Uint8Array {
  let entries = normalEntries.map(cloneProfile);
  let version = tableVersion >>> 0;
  let countOverride: number | null = null;
  let prefixLengthOverride: number | null = null;
  if (fault === 'empty') {
    entries = [];
  } else if (fault === 'truncated_prefix') {
    prefixLengthOverride = 3;
  } else if (fault === 'entry_length_mismatch') {
    countOverride = entries.length + 1;
  } else if (fault === 'zero_table_version') {
    version = 0;
  } else if (fault === 'duplicate_profile_id') {
    entries = rawEntriesForFault(fault, role, entries);
    if (entries.length === 0) entries = [cloneProfile(SIM_FIXED_PROFILES[0]!), cloneProfile(SIM_FIXED_PROFILES[0]!)];
    if (entries.length === 1) entries.push(cloneProfile(entries[0]!));
    entries[1] = { ...entries[1]!, id: entries[0]!.id };
  } else if (fault === 'unknown_mode') {
    entries = rawEntriesForFault(fault, role, entries);
    if (entries.length === 0) entries.push(cloneProfile(SIM_FIXED_PROFILES[0]!));
    entries[0] = { ...entries[0]!, mode: 5 };
  } else if (fault === 'unknown_feature_bits') {
    entries = rawEntriesForFault(fault, role, entries);
    if (entries.length === 0) entries.push(cloneProfile(SIM_FIXED_PROFILES[0]!));
    entries[0] = { ...entries[0]!, flags: entries[0]!.flags | 0x08 };
  } else if (fault === 'zero_actual_mhz') {
    entries = rawEntriesForFault(fault, role, entries);
    if (entries.length === 0) entries.push(cloneProfile(SIM_FIXED_PROFILES[0]!));
    entries[0] = { ...entries[0]!, actualMhz: 0 };
  } else if (fault === 'zero_n') {
    entries = rawEntriesForFault(fault, role, entries);
    if (entries.length === 0) entries.push(cloneProfile(SIM_FIXED_PROFILES[0]!));
    entries[0] = { ...entries[0]!, n: 0 };
  } else if (fault === 'span_exceeds_period') {
    entries = rawEntriesForFault(fault, role, entries);
    if (entries.length === 0) entries.push(cloneProfile(SIM_FIXED_PROFILES[0]!));
    const base = entries[0]!;
    const period = base.actualMhz > 0 ? Math.floor(1_000_000_000 / base.actualMhz) : 0;
    entries[0] = { ...base, spanUs: Math.max(1, period) + 1 };
  } else if (fault === 'zero_span') {
    entries = rawEntriesForFault(fault, role, entries);
    if (entries.length === 0) entries.push(cloneProfile(SIM_FIXED_PROFILES[0]!));
    entries[0] = { ...entries[0]!, spanUs: 0 };
  } else if (fault !== null) {
    entries = rawEntriesForFault(fault, role, entries);
  }
  const count = countOverride ?? entries.length;
  const prefixLength = prefixLengthOverride ?? 4;
  const out = new Uint8Array(prefixLength + (prefixLength === 4 ? entries.length * 16 : 0));
  const view = new DataView(out.buffer);
  if (prefixLength >= 1) out[0] = SIM_PROFILE_FORMAT;
  if (prefixLength >= 2) out[1] = count & 0xff;
  if (prefixLength >= 3) out[2] = version & 0xff;
  if (prefixLength >= 4) out[3] = (version >>> 8) & 0xff;
  if (prefixLength === 4) {
    entries.forEach((e, i) => {
      const pos = 4 + i * 16;
      out[pos] = e.id & 0xff;
      out[pos + 1] = e.mode & 0xff;
      out[pos + 2] = e.n & 0xff;
      out[pos + 3] = e.flags & 0xff;
      view.setUint32(pos + 4, e.actualMhz >>> 0, true);
      view.setUint32(pos + 8, e.spanUs >>> 0, true);
      view.setUint32(pos + 12, e.integNs >>> 0, true);
    });
  }
  return out;
}

/** Encode TLV 0x22 identity value <BBBBHHHH> (12 B). / 编码 0x22 身份值。 */
export function packIdentityValue(identity: BoardIdentity): Uint8Array {
  const out = new Uint8Array(12);
  const view = new DataView(out.buffer);
  out[0] = identity.format & 0xff;
  out[1] = identity.target & 0xff;
  out[2] = identity.observed & 0xff;
  out[3] = identity.status & 0xff;
  view.setUint16(4, identity.flashKiB & 0xffff, true);
  view.setUint16(6, identity.devId & 0xffff, true);
  view.setUint16(8, identity.revId & 0xffff, true);
  view.setUint16(10, identity.layoutId & 0xffff, true);
  return out;
}

/** Encode PROFILE_STATUS 0x89 payload <IHBBIIIIII> (32 B). / 编码 0x89 载荷。 */
export function packProfileStatusValue(status: ProfileStatus): Uint8Array {
  const out = new Uint8Array(32);
  const view = new DataView(out.buffer);
  view.setUint32(0, status.boot >>> 0, true);
  view.setUint16(4, status.tableVersion & 0xffff, true);
  out[6] = status.id & 0xff;
  out[7] = status.n & 0xff;
  view.setUint32(8, status.actualMhz >>> 0, true);
  view.setUint32(12, status.matricesTotal >>> 0, true);
  view.setUint32(16, status.discardedGroups >>> 0, true);
  view.setUint32(20, status.invalidPoints >>> 0, true);
  view.setUint32(24, status.txHighWater >>> 0, true);
  view.setUint32(28, status.maxConvertUs >>> 0, true);
  return out;
}

/** START_PROFILE 0x08 payload <IHBBI> (12 B). / 编码 START_PROFILE 载荷。 */
export function packStartProfilePayloadValue(boot: number, tableVersion: number, id: number, actualMhz: number, reserved = 0): Uint8Array {
  const out = new Uint8Array(12);
  const view = new DataView(out.buffer);
  view.setUint32(0, boot >>> 0, true);
  view.setUint16(4, tableVersion & 0xffff, true);
  out[6] = id & 0xff;
  out[7] = reserved & 0xff;
  view.setUint32(8, actualMhz >>> 0, true);
  return out;
}

/** Decode START_PROFILE payload; returns null when length is not 12. */
/** 解析 START_PROFILE 载荷；长度不为 12 返回 null。 */
export function parseStartProfilePayloadValue(payload: Uint8Array): { boot: number; tableVersion: number; id: number; reserved: number; actualMhz: number } | null {
  if (payload.length !== 12) return null;
  const view = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
  return {
    boot: view.getUint32(0, true),
    tableVersion: view.getUint16(4, true),
    id: payload[6]!,
    reserved: payload[7]!,
    actualMhz: view.getUint32(8, true)
  };
}

/** True when observed evidence matches the compiled target. / 观测与编译目标一致。 */
export function identityIsConsistent(identity: BoardIdentity | null | undefined): boolean {
  if (!identity) return false;
  return identity.status === IDENTITY_CONSISTENT && identity.observed === identity.target && identity.observed !== 0;
}

export const SIM_TARGET_UNKNOWN = 0;
export const SIM_TARGET_H750 = TARGET_H750;
export const SIM_TARGET_H743 = TARGET_H743;
export { MODE_B };
