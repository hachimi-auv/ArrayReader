// V1.1 identity / profile-table validation, capability helpers and payload codecs.
// V1.1 身份/连续档表校验、能力辅助函数与载荷编解码；布局见 02_通信与协议/10_双固件与精测档_V1.1增量.md。
import {
  IDENTITY_CONFLICT, IDENTITY_CONSISTENT, IDENTITY_UNVERIFIED, MODE_F, MODE_P2, MODE_U, OBSERVED_UNKNOWN,
  PROFILE_EXPERIMENTAL_BUILD_MIN_ACQ_MHZ, PROFILE_FLAG_AGGREGATE, PROFILE_FLAG_EXPERIMENTAL,
  PROFILE_FLAG_RESERVED_MASK, PROFILE_FLAG_UNIPOLAR, PROFILE_SPAN_PRODUCT_LIMIT, ROLE_UART, TARGET_H743,
  TARGET_H750, TARGET_UNKNOWN, TLV_IDENTITY, TLV_PROFILES, modeName
} from './constants';
import {
  ProtocolError, type AcquisitionStrategy, type BoardIdentity, type Info, type ProfileEntry,
  type ProfileStatus, type ProfileTable, type Tlv
} from './types';

/** Identity gate result; code 'legacy' is the untouched V1.0.x path. */
/** 身份门禁结果；'legacy' 表示无 0x22/0x23 的旧固件路径。 */
export interface IdentityGate {
  code: 'legacy' | 'ok' | 'unverified' | 'conflict' | 'invalid' | 'layout_unsupported';
  canStart: boolean;
  canUseProfiles: boolean;
  legacy: boolean;
}

export interface IdentityParseResult {
  identity: BoardIdentity | null;
  present: boolean;
  problem: string;
}

export interface ProfileTableParseResult {
  table: ProfileTable | null;
  present: boolean;
  problem: string;
}

export interface ProfileTiming {
  spanMs: number;
  periodMs: number;
  averageLagMs: number;
  firstFrameWaitMs: number;
}

export type ProfileStartCheckCode =
  | 'ok' | 'identity_unverified' | 'identity_conflict' | 'invalid_identity' | 'layout_unsupported'
  | 'profile_unavailable' | 'profile_not_found' | 'strategy_mismatch' | 'mode_mismatch' | 'experimental_required'
  | 'over_limit' | 'table_version_mismatch' | 'mhz_mismatch';

export interface ProfileStartCheckOptions {
  strategy?: AcquisitionStrategy;
  profileId: number;
  /** Expected protocol mode (2=P2, 3=F, 4=U); when supplied it must equal the announced entry mode. */
  /** 期望协议模式（2=P2、3=F、4=U）；提供时必须等于公告条目模式。 */
  mode?: number;
  mhz?: number;
  tableVersion?: number;
  experimentalAck?: boolean;
}

export interface ProfileStartCheck {
  ok: boolean;
  code: ProfileStartCheckCode;
  entry: ProfileEntry | null;
  reason: string;
}

/** Known nominal evidence for the supported L1 V1.1 dual-target assembly (H750VB=128 KiB, H743VI=2048 KiB). */
/** 支持的双目标 L1 V1.1 装配的已知标称证据（H750VB=128 KiB、H743VI=2048 KiB）。 */
export const NOMINAL_FLASH_KIB: Readonly<Record<number, number>> = Object.freeze({ [TARGET_H750]: 128, [TARGET_H743]: 2048 });
export const KNOWN_DBGMCU_DEV_ID = 0x0450;
export const KNOWN_DBGMCU_REV_IDS: readonly number[] = Object.freeze([0x1003, 0x2003]);
export const SUPPORTED_LAYOUT_ID = 1;

/** Cross-checked identity evidence verdict. Unknown values are never treated as confirmation. */
/** 交叉核验后的身份证据结论；未知值绝不当成证实。 */
export interface IdentityEvidence {
  code: IdentityGate['code'];
  reason: string;
}

/**
 * Evaluate identity evidence beyond the declared status: status=1 still cross-checks target/observed,
 * nominal Flash, DEV_ID, supported REV_IDs and layout. Explicit contradictions are `conflict`,
 * incomplete/unknown evidence is `unverified`, unsupported layout stays `layout_unsupported`.
 * 身份证据判定：status=1 仍交叉核验 target/observed、标称 Flash、DEV_ID、支持的 REV_ID 与布局；
 * 明确矛盾为 conflict，未知/不完整证据为 unverified，不支持的布局为 layout_unsupported。
 */
export function identityEvidence(info: Info): IdentityEvidence {
  if (!info.identityPresent && !info.profileTablePresent) return { code: 'legacy', reason: '' };
  if (info.identityPresent && (info.identityProblem !== '' || !info.identity)) {
    return { code: 'invalid', reason: info.identityProblem || 'identity_invalid' };
  }
  if (!info.identityPresent) return { code: 'unverified', reason: 'identity_absent' };
  const id = info.identity;
  if (!id) return { code: 'invalid', reason: 'identity_invalid' };
  if (id.status === IDENTITY_CONFLICT || (id.observed !== OBSERVED_UNKNOWN && id.target !== TARGET_UNKNOWN && id.observed !== id.target)) {
    return { code: 'conflict', reason: 'identity_conflict' };
  }
  if (id.status === IDENTITY_UNVERIFIED || id.observed === OBSERVED_UNKNOWN || id.target === TARGET_UNKNOWN) {
    return { code: 'unverified', reason: 'identity_unverified' };
  }
  if (id.status !== IDENTITY_CONSISTENT || id.observed !== id.target) return { code: 'invalid', reason: 'inconsistent_identity_status' };
  if (id.target !== TARGET_H750 && id.target !== TARGET_H743) return { code: 'invalid', reason: 'invalid_identity_values' };
  if (id.layoutId !== SUPPORTED_LAYOUT_ID) return { code: 'layout_unsupported', reason: 'layout_unsupported' };
  // status=1 is a claim, not proof: cross-check the read-only evidence. Unknown (0) never confirms.
  // status=1 只是声明而非证明：交叉核验只读证据；未知（0）不得当成证实。
  if (id.flashKiB === 0 || id.devId === 0 || id.revId === 0) return { code: 'unverified', reason: 'identity_evidence_incomplete' };
  if (id.flashKiB !== NOMINAL_FLASH_KIB[id.target]) return { code: 'conflict', reason: 'identity_flash_mismatch' };
  if (id.devId !== KNOWN_DBGMCU_DEV_ID) return { code: 'conflict', reason: 'identity_dev_id_mismatch' };
  if (!KNOWN_DBGMCU_REV_IDS.includes(id.revId)) return { code: 'conflict', reason: 'identity_rev_id_unsupported' };
  return { code: 'ok', reason: '' };
}

/**
 * Semantic consistency of one announced profile entry by its fixed ID role (1.1 table):
 * IDs 1–6 aggregated P2 multi-scan, ID7 non-aggregated single-scan P2, ID8 experimental bipolar F,
 * ID9 experimental unipolar U. Durations/rates are not hard-coded here (span/ceil rules stay separate);
 * only mode/N/aggregate/experimental/unipolar/integration relationships are checked.
 * 单条公告档位的 ID 语义一致性：ID1–6 为带聚合标志的多次扫描 P2，ID7 为非聚合单次 P2，
 * ID8 为实验双极 F，ID9 为实验单极 U；不写死时长/速率（跨度与上限另有规则），只校验模式/N/聚合/实验/单极/积分关系。
 */
export function profileEntrySemanticsProblem(entry: ProfileEntry): string {
  if (entry.integNs === 0) return 'zero_integ_ns';
  const expectedMode = entry.id >= 1 && entry.id <= 7 ? MODE_P2 : entry.id === 8 ? MODE_F : entry.id === 9 ? MODE_U : 0;
  if (expectedMode === 0) return 'unknown_profile_id';
  if (entry.mode !== expectedMode) return 'id_mode_mismatch';
  const experimental = (entry.flags & PROFILE_FLAG_EXPERIMENTAL) !== 0;
  const aggregate = (entry.flags & PROFILE_FLAG_AGGREGATE) !== 0;
  const unipolar = (entry.flags & PROFILE_FLAG_UNIPOLAR) !== 0;
  if (entry.mode !== MODE_U && unipolar) return 'unipolar_flag_not_allowed';
  if (entry.id <= 7 && experimental) return 'experimental_flag_not_allowed';
  if ((entry.id === 8 || entry.id === 9) && !experimental) return 'experimental_profile_missing_flag';
  if (entry.id === 9 && !unipolar) return 'unipolar_flag_required_for_u';
  if (entry.id <= 6) {
    if (!aggregate) return 'aggregate_flag_required';
    if (entry.n < 2) return 'aggregate_requires_multiple_n';
    if (entry.flags !== PROFILE_FLAG_AGGREGATE) return 'id_flags_mismatch';
  } else if (entry.id === 7) {
    if (aggregate) return 'aggregate_flag_not_allowed';
    if (entry.flags !== 0) return 'id_flags_mismatch';
    if (entry.n !== 1) return 'n_incompatible';
  } else if (entry.id === 8) {
    if (aggregate) return 'aggregate_flag_not_allowed';
    if (entry.flags !== PROFILE_FLAG_EXPERIMENTAL) return 'id_flags_mismatch';
    if (entry.n !== 1) return 'n_incompatible';
  } else {
    if (aggregate) return 'aggregate_flag_not_allowed';
    if (entry.flags !== (PROFILE_FLAG_UNIPOLAR | PROFILE_FLAG_EXPERIMENTAL)) return 'id_flags_mismatch';
    if (entry.n !== 1) return 'n_incompatible';
  }
  return '';
}

/**
 * Parse INFO TLV 0x22 identity. A malformed or duplicate TLV yields identity=null and a reason code.
 * 解析 INFO TLV 0x22 身份；损坏或重复时 identity=null 并给出 reason 代码。
 */
export function parseIdentityTlv(tlvs: Tlv[]): IdentityParseResult {
  const values = tlvs.filter((t) => t.tag === TLV_IDENTITY).map((t) => t.value);
  if (values.length === 0) return { identity: null, present: false, problem: '' };
  if (values.length > 1) return { identity: null, present: true, problem: 'duplicate_identity' };
  const v = values[0]!;
  if (v.length !== 12) return { identity: null, present: true, problem: 'identity_length_mismatch' };
  const view = new DataView(v.buffer, v.byteOffset, v.byteLength);
  const identity: BoardIdentity = {
    format: v[0]!, target: v[1]!, observed: v[2]!, status: v[3]!,
    flashKiB: view.getUint16(4, true), devId: view.getUint16(6, true),
    revId: view.getUint16(8, true), layoutId: view.getUint16(10, true)
  };
  if (identity.format !== 1) return { identity: null, present: true, problem: 'unsupported_identity_format' };
  if (identity.target > TARGET_H743 || identity.observed > TARGET_H743 || identity.status > IDENTITY_CONFLICT) {
    return { identity: null, present: true, problem: 'invalid_identity_values' };
  }
  const consistent = identity.status === IDENTITY_CONSISTENT && identity.observed !== OBSERVED_UNKNOWN && identity.observed === identity.target;
  const conflict = identity.status === IDENTITY_CONFLICT && identity.observed !== OBSERVED_UNKNOWN && identity.observed !== identity.target;
  const unverified = identity.status === IDENTITY_UNVERIFIED && identity.observed === OBSERVED_UNKNOWN;
  if (!consistent && !conflict && !unverified) {
    return { identity: null, present: true, problem: 'inconsistent_identity_status' };
  }
  return { identity, present: true, problem: '' };
}

/**
 * Parse and validate INFO TLV 0x23 profile table. count=0 is a legal empty table.
 * 解析并校验 INFO TLV 0x23 档表；count=0 是合法空表。校验顺序与公共向量 reason 精确对齐。
 */
export function parseProfileTableTlv(tlvs: Tlv[], role: number, maxAcqMhz: number, maxPortMhz: number): ProfileTableParseResult {
  const values = tlvs.filter((t) => t.tag === TLV_PROFILES).map((t) => t.value);
  if (values.length === 0) return { table: null, present: false, problem: '' };
  if (values.length > 1) return { table: null, present: true, problem: 'duplicate_profile_table' };
  const v = values[0]!;
  const reject = (problem: string): ProfileTableParseResult => ({ table: null, present: true, problem });
  if (v.length < 4) return reject('truncated_prefix');
  const view = new DataView(v.buffer, v.byteOffset, v.byteLength);
  const format = v[0]!;
  const count = v[1]!;
  const version = view.getUint16(2, true);
  if (format !== 1) return reject('unsupported_table_format');
  if (v.length !== 4 + 16 * count) return reject('entry_length_mismatch');
  if (count > 9) return reject('too_many_profiles');
  if (version === 0) return reject('zero_table_version');
  if (count === 0) return { table: { format, count, version, entries: [] }, present: true, problem: '' };
  const effectiveMax = Math.min(maxAcqMhz, maxPortMhz);
  // F/U actual mHz both exceed 500000, so an experimental build is the only build able to announce them.
  // F/U 实际 mHz 均高于 500000，故只有实验构建（max_acq>500000）才能公告它们。
  const experimentalBuild = maxAcqMhz >= PROFILE_EXPERIMENTAL_BUILD_MIN_ACQ_MHZ;
  const seen = new Set<number>();
  const entries: ProfileEntry[] = [];
  // UART must never list F/U at all: reject with the dedicated reason before per-entry checks,
  // so a table that also lists non-id1 P2 entries still reports F_U_not_allowed_on_uart.
  // UART 永不得公告 F/U：在逐条校验前先扫描，保证同时含非 id1 P2 条目时仍报 F_U_not_allowed_on_uart。
  if (role === ROLE_UART) {
    for (let i = 0; i < count; i++) {
      const mode = v[4 + i * 16 + 1]!;
      if (mode === MODE_F || mode === MODE_U) return reject('F_U_not_allowed_on_uart');
    }
  }
  for (let i = 0; i < count; i++) {
    const o = 4 + i * 16;
    const entry: ProfileEntry = {
      id: v[o]!, mode: v[o + 1]!, n: v[o + 2]!, flags: v[o + 3]!,
      actualMhz: view.getUint32(o + 4, true), spanUs: view.getUint32(o + 8, true), integNs: view.getUint32(o + 12, true)
    };
    if (entry.id < 1 || entry.id > 9) return reject('unknown_profile_id');
    if (seen.has(entry.id)) return reject('duplicate_profile_id');
    seen.add(entry.id);
    if (entry.mode !== MODE_P2 && entry.mode !== MODE_F && entry.mode !== MODE_U) return reject('unknown_mode');
    if (entry.n === 0) return reject('zero_n');
    if (entry.n > 32) return reject('n_out_of_range');
    if ((entry.flags & PROFILE_FLAG_RESERVED_MASK) !== 0) return reject('unknown_feature_bits');
    if (entry.actualMhz === 0) return reject('zero_actual_mhz');
    if (entry.spanUs === 0) return reject('zero_span');
    // 64-bit unsigned product (mHz*us): reject only when > 1e9; equality is legal. Never use 32-bit math.
    // 64 位无符号乘积：仅当 > 1e9 拒绝，等号合法；禁止 32 位乘法。
    const product = BigInt(entry.spanUs) * BigInt(entry.actualMhz);
    if (product > PROFILE_SPAN_PRODUCT_LIMIT) return reject('span_exceeds_period');
    if ((entry.mode === MODE_F || entry.mode === MODE_U) && (entry.flags & PROFILE_FLAG_EXPERIMENTAL) === 0) {
      return reject('experimental_profile_missing_flag');
    }
    if ((entry.mode === MODE_F || entry.mode === MODE_U) && !experimentalBuild) {
      return reject('experimental_profile_not_in_experimental_build');
    }
    if (role === ROLE_UART && (entry.mode === MODE_F || entry.mode === MODE_U)) return reject('F_U_not_allowed_on_uart');
    if (role === ROLE_UART && entry.id !== 1) return reject('non_id1_profile_on_uart');
    if (entry.mode === MODE_U && (entry.flags & PROFILE_FLAG_UNIPOLAR) === 0) return reject('unipolar_flag_required_for_u');
    if (entry.mode === MODE_P2 && entry.id >= 1 && entry.id <= 6 && (entry.flags & PROFILE_FLAG_AGGREGATE) === 0) {
      return reject('aggregate_flag_required');
    }
    if (entry.actualMhz > effectiveMax) return reject('entry_exceeds_effective_limit');
    // ID semantics (mode/N/aggregate/experimental/unipolar/integration) are checked after the legacy
    // structural/span/flag reasons so existing vectors keep their exact reason codes.
    // ID 语义（模式/N/聚合/实验/单极/积分）在既有结构/跨度/标志原因之后校验，保持既有向量 reason 不变。
    const semanticProblem = profileEntrySemanticsProblem(entry);
    if (semanticProblem) return reject(semanticProblem);
    entries.push(entry);
  }
  return { table: { format, count, version, entries }, present: true, problem: '' };
}

function parseSemverParts(text: string | null): { major: number; minor: number; patch: number; prerelease: boolean } | null {
  if (!text) return null;
  const m = /^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$/.exec(text);
  if (!m) return null;
  return { major: Number(m[1]), minor: Number(m[2]), patch: Number(m[3]), prerelease: m[4] !== undefined };
}

/** True when app version >= target (prerelease sorts below its release). */
/** 应用版本 >= 目标版本（预发布低于同号正式版）。 */
export function appVersionAtLeast(text: string | null, major: number, minor: number, patch: number): boolean {
  const v = parseSemverParts(text);
  if (!v) return false;
  if (v.major !== major) return v.major > major;
  if (v.minor !== minor) return v.minor > minor;
  if (v.patch !== patch) return v.patch > patch;
  return !v.prerelease;
}

/**
 * Identity gate: old firmware (no 0x22/0x23) stays legacy; any V1.1 clue must pass identity/layout.
 * 身份门禁：无 0x22/0x23 的旧固件保持 legacy；出现任一 V1.1 线索时必须通过身份/布局校验。
 */
export function identityGate(info: Info): IdentityGate {
  const evidence = identityEvidence(info);
  if (evidence.code === 'legacy') {
    return { code: 'legacy', canStart: true, canUseProfiles: false, legacy: true };
  }
  if (evidence.code !== 'ok') {
    return { code: evidence.code, canStart: false, canUseProfiles: false, legacy: false };
  }
  return { code: 'ok', canStart: true, canUseProfiles: canUseProfiles(info), legacy: false };
}

/**
 * Profiles are usable only with a consistent identity, layout 1, app >= 1.1.0 and a legal non-empty table.
 * 仅当身份一致、layout=1、app>=1.1.0 且档表合法非空时允许新命令/精度档。
 */
export function canUseProfiles(info: Info): boolean {
  // Same evidence gate as identityGate (status=1 still cross-checks Flash/DEV_ID/REV_ID/layout).
  // 与 identityGate 使用同一证据门禁（status=1 仍交叉核验 Flash/DEV_ID/REV_ID/布局）。
  if (identityEvidence(info).code !== 'ok') return false;
  if (!info.profileTablePresent || info.profileTableProblem !== '' || !info.profileTable) return false;
  const table = info.profileTable;
  if (table.count <= 0 || table.version === 0 || table.entries.length !== table.count) return false;
  return appVersionAtLeast(info.firmwareVersion, 1, 1, 0);
}

/** Legal non-empty announced entries; diagnostic only when identity gate is closed. */
/** 仅当档表合法非空时返回条目；身份门禁关闭时仅供诊断，不代表可用。 */
export function profileEntries(info: Info): ProfileEntry[] {
  if (!info.profileTablePresent || info.profileTableProblem !== '') return [];
  const table = info.profileTable;
  if (!table || table.count <= 0 || table.entries.length !== table.count) return [];
  return table.entries.slice();
}

/** Effective board ceiling: min(max_acq, this port's max_port). / 有效上限=min(max_acq,本口 max_port)。 */
export function effectiveMaxMhz(info: Info): number {
  const acq = Number.isFinite(info.maxAcqMhz) ? info.maxAcqMhz : 0;
  const port = Number.isFinite(info.maxPortMhz) ? info.maxPortMhz : 0;
  return Math.max(0, Math.min(acq, port));
}

/** Map a profile entry mode to the user-facing strategy (2=P2 precision, 3=F high-speed, 4=U extreme). */
/** 档模式到策略映射（2=P2 精度优先，3=F 高速，4=U 极速）。 */
export function classifyProfile(entry: ProfileEntry): 'precision' | 'high-speed' | 'extreme' {
  if (entry.mode === MODE_P2) return 'precision';
  if (entry.mode === MODE_F) return 'high-speed';
  if (entry.mode === MODE_U) return 'extreme';
  throw new ProtocolError('unknown profile mode: ' + entry.mode);
}

/** Strategy to protocol mode; low-latency keeps legacy P2 mode. / 策略到协议模式；low-latency 沿用旧 P2。 */
export function strategyMode(strategy: AcquisitionStrategy): number {
  if (strategy === 'precision' || strategy === 'low-latency') return MODE_P2;
  if (strategy === 'high-speed') return MODE_F;
  if (strategy === 'extreme') return MODE_U;
  throw new ProtocolError('unknown acquisition strategy: ' + String(strategy));
}

export function isExperimentalProfile(entry: ProfileEntry): boolean {
  return (entry.flags & PROFILE_FLAG_EXPERIMENTAL) !== 0;
}

export function isUnipolarProfile(entry: ProfileEntry): boolean {
  return (entry.flags & PROFILE_FLAG_UNIPOLAR) !== 0;
}

/**
 * Design timing values (not measured on hardware): spanMs, periodMs=1e6/actualMhz, averageLagMs,
 * firstFrameWaitMs=spanMs (first group is submitted as soon as the Nth matrix completes; excludes conversion/transfer).
 * averageLagMs is the group-average sample age at group-end output: spanMs - (n-1)*1ms, using the design 2 ms
 * intra-group first-tick spacing (samples at 0,2,...,2(n-1) ms -> mean offset (n-1) ms); n=1 gives spanMs. Output is at group end.
 * 设计值（未实板测量）：周期=1e6/actualMhz；首帧等待取跨度（组末即提交，不含换算/传输）；
 * 组内平均样本滞后 = 各样本到组末输出的平均年龄 = spanMs - (n-1) ms（按 P2 组内首拍间隔 2ms 的设计值，n=1 时即 spanMs；输出在组末）。
 */
export function profileTiming(entry: ProfileEntry): ProfileTiming {
  const spanMs = entry.spanUs / 1000;
  const periodMs = entry.actualMhz > 0 ? 1_000_000 / entry.actualMhz : 0;
  // Average age at group-end output: sample first-tick offsets are 0,2,...,2(n-1) ms -> mean offset (n-1) ms.
  // 组末输出的平均样本年龄：首拍偏移 0,2,...,2(n-1) ms，均值 (n-1) ms，故 spanMs-(n-1) ms。
  const averageLagMs = Math.max(0, spanMs - (entry.n > 1 ? entry.n - 1 : 0));
  const firstFrameWaitMs = spanMs;
  return { spanMs, periodMs, averageLagMs, firstFrameWaitMs };
}

/** Mode label for profile modes (P2/F/U); falls back to modeName for legacy modes. */
/** 档模式名称（P2/F/U）；旧模式回退 modeName。 */
export function profileModeName(mode: number): string {
  if (mode === MODE_P2) return 'P2';
  if (mode === MODE_F) return 'F';
  if (mode === MODE_U) return 'U';
  return modeName(mode);
}

/**
 * Host-side START_PROFILE admission helper (does not build or send frames).
 * 主机侧 START_PROFILE 准入辅助（不构造/不发送帧）；供 runtime 选择新档前校验。
 */
export function checkProfileStart(info: Info, request: ProfileStartCheckOptions): ProfileStartCheck {
  const fail = (code: ProfileStartCheckCode, reason: string, entry: ProfileEntry | null = null): ProfileStartCheck => ({ ok: false, code, reason, entry });
  const gate = identityGate(info);
  if (!gate.canStart) {
    const map: Record<string, ProfileStartCheckCode> = {
      unverified: 'identity_unverified', conflict: 'identity_conflict', invalid: 'invalid_identity',
      layout_unsupported: 'layout_unsupported', legacy: 'profile_unavailable', ok: 'ok'
    };
    return fail(map[gate.code] ?? 'profile_unavailable', 'identity gate: ' + gate.code);
  }
  if (!canUseProfiles(info)) return fail('profile_unavailable', 'profiles are not usable (identity, table or app version)');
  const table = info.profileTable!;
  if (request.tableVersion !== undefined && request.tableVersion !== table.version) {
    return fail('table_version_mismatch', 'table version ' + request.tableVersion + ' != announced ' + table.version);
  }
  if (!Number.isInteger(request.profileId)) return fail('profile_not_found', 'profile id is not an integer');
  const entry = table.entries.find((e) => e.id === request.profileId) ?? null;
  if (!entry) return fail('profile_not_found', 'profile id ' + request.profileId + ' is not announced on this port');
  // Defense in depth: re-check the entry's own ID/mode/N/flags/integration semantics and the request mode.
  // 纵深防御：再次校验条目自身的 ID/模式/N/标志/积分语义与请求模式。
  const semanticProblem = profileEntrySemanticsProblem(entry);
  if (semanticProblem) return fail('profile_unavailable', 'profile ' + entry.id + ' entry semantics: ' + semanticProblem, entry);
  if (request.strategy === 'low-latency') return fail('strategy_mismatch', 'low-latency uses legacy START, not START_PROFILE', entry);
  if (request.strategy !== undefined && classifyProfile(entry) !== request.strategy) {
    return fail('strategy_mismatch', 'profile ' + entry.id + ' is ' + classifyProfile(entry) + ', not ' + request.strategy, entry);
  }
  if (request.mode !== undefined && request.mode !== entry.mode) {
    return fail('mode_mismatch', 'requested mode ' + request.mode + ' != announced profile mode ' + entry.mode, entry);
  }
  if (isExperimentalProfile(entry) && !request.experimentalAck) return fail('experimental_required', 'experimental profile requires explicit acknowledgement', entry);
  if (entry.actualMhz > effectiveMaxMhz(info)) return fail('over_limit', 'profile ' + entry.id + ' exceeds effective max ' + effectiveMaxMhz(info) + ' mHz', entry);
  if (request.mhz !== undefined && request.mhz !== entry.actualMhz) return fail('mhz_mismatch', 'requested mHz must equal the announced entry mHz exactly', entry);
  return { ok: true, code: 'ok', entry, reason: '' };
}

/** Encode INFO TLV 0x22 value (12 B, <BBBBHHHH>). / 编码 0x22 身份值。 */
export function packIdentity(identity: BoardIdentity): Uint8Array {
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

/** Encode INFO TLV 0x23 value (<BBH> + 16 B per entry); count field comes from table.count. */
/** 编码 0x23 档表值（<BBH>+每条 16B）；count 字段取 table.count，便于构造畸形用例。 */
export function packProfileTable(table: ProfileTable): Uint8Array {
  const out = new Uint8Array(4 + table.entries.length * 16);
  const view = new DataView(out.buffer);
  out[0] = table.format & 0xff;
  out[1] = table.count & 0xff;
  view.setUint16(2, table.version & 0xffff, true);
  table.entries.forEach((entry, i) => {
    const o = 4 + i * 16;
    out[o] = entry.id & 0xff;
    out[o + 1] = entry.mode & 0xff;
    out[o + 2] = entry.n & 0xff;
    out[o + 3] = entry.flags & 0xff;
    view.setUint32(o + 4, entry.actualMhz >>> 0, true);
    view.setUint32(o + 8, entry.spanUs >>> 0, true);
    view.setUint32(o + 12, entry.integNs >>> 0, true);
  });
  return out;
}

/** Encode START_PROFILE 0x08 payload (12 B, <IHBBI>). / 编码 START_PROFILE 载荷。 */
export function packStartProfilePayload(boot: number, tableVersion: number, id: number, actualMhz: number, reserved = 0): Uint8Array {
  const out = new Uint8Array(12);
  const view = new DataView(out.buffer);
  view.setUint32(0, boot >>> 0, true);
  view.setUint16(4, tableVersion & 0xffff, true);
  out[6] = id & 0xff;
  out[7] = reserved & 0xff;
  view.setUint32(8, actualMhz >>> 0, true);
  return out;
}

/** Encode PROFILE_STATUS 0x89 payload (32 B, <IHBBIIIIII>). / 编码 0x89 载荷。 */
export function packProfileStatusPayload(status: ProfileStatus): Uint8Array {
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
