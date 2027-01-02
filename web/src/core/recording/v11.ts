// V1.1 recording metadata helpers: identity/profile fields, anomaly counters and 0x89 profile status.
// V1.1 记录元数据帮助函数：身份/档位字段、异常计数与 0x89 档位状态快照。
// Domain types use camelCase; manifest / CSV metadata use desktop-compatible snake_case.
// 领域类型用 camelCase；归档 manifest 与 CSV 元数据用与桌面一致的 snake_case。
// Legacy compatibility: fields are emitted only when present, so old manifests/metadata stay byte-identical.
// 旧档兼容：只有存在的新字段才输出，旧 manifest/元数据保持逐字节不变。

import type {
  BoardSnapshot, ProfileStatusSnapshot, RecordingAnomalies, SessionSnapshot,
} from '../../app/domain';

type Dict = Record<string, unknown>;
const isRecord = (v: unknown): v is Dict => typeof v === 'object' && v !== null && !Array.isArray(v);

/** R16 status code boundaries mirrored from csv/r16.ts (kept local to avoid a cycle). */
export const ANOMALY_SATURATED_CODE = 0xfffd;
export const ANOMALY_OVER_RANGE_CODE = 0xfffe;
export const ANOMALY_INVALID_CODE = 0xffff;
export const ANOMALY_RESERVED_FIRST = 65001;
export const ANOMALY_RESERVED_LAST = 0xfffc;
export const TIMESTAMP_MEANING_GROUP_FIRST_SCAN = 'group_first_scan_start';

export interface AnomalyCounts {
  saturated: number;
  overrange: number;
  invalid: number;
  reserved: number;
}

export interface AnomalyRuntimeMetricsInput {
  droppedFrames?: number | null;
  invalidFrames?: number | null;
}

export interface FinishAnomaliesInput {
  endReason?: string | null;
  fault?: number | null;
  droppedFrames?: number | null;
  invalidFrames?: number | null;
  profileStatus?: ProfileStatusSnapshot | null;
}

export interface BoardV11Fields {
  target?: number | null;
  observed?: number | null;
  identityStatus?: number | null;
  layoutId?: number | null;
  devId?: number | null;
  revId?: number | null;
  flashKiB?: number | null;
  protocolVersion?: string | null;
}

export interface SessionV11Fields {
  profileId?: number | null;
  profileN?: number | null;
  profileFlags?: number | null;
  strategy?: string | null;
  polarity?: string | null;
  spanUs?: number | null;
  integNs?: number | null;
  actualMhz?: number | null;
  tableVersion?: number | null;
}

function nonNegInt(v: unknown, fallback = 0): number {
  let n: number;
  if (typeof v === 'number') n = v;
  else if (typeof v === 'bigint') n = Number(v);
  else if (typeof v === 'string' && v.trim() !== '') n = Number(v);
  else n = Number.NaN;
  if (!Number.isFinite(n)) return fallback;
  return Math.max(0, Math.trunc(n));
}

function intOrUndefined(v: unknown): number | undefined {
  if (v === undefined || v === null || v === '') return undefined;
  let n: number;
  if (typeof v === 'number') n = v;
  else if (typeof v === 'bigint') n = Number(v);
  else if (typeof v === 'string') n = Number(v.trim());
  else return undefined;
  if (!Number.isFinite(n) || !Number.isInteger(n)) return undefined;
  return n;
}

function strOrUndefined(v: unknown): string | undefined {
  if (v === undefined || v === null) return undefined;
  const s = String(v);
  return s === '' ? undefined : s;
}

function firstDefined(src: Dict, keys: string[]): unknown {
  for (const k of keys) {
    if (src[k] !== undefined) return src[k];
  }
  return undefined;
}

/**
 * Protocol/feature revision label for recording metadata: '1.1' when identity/profile TLVs are present,
 * '1.0' for legacy firmware INFO; null when no INFO is known.
 */
export function protocolVersionOf(
  info: { identityPresent?: boolean; profileTablePresent?: boolean; firmwareVersion?: string | null } | null | undefined,
  fallback: string | null = null,
): string | null {
  if (!info) return fallback;
  if (info.identityPresent || info.profileTablePresent) return '1.1';
  return '1.0';
}

/** Zeroed required anomaly counters. / 归零的必需异常计数。 */
export function emptyAnomalies(): RecordingAnomalies {
  return { saturated: 0, overrange: 0, invalid: 0, reserved: 0, droppedFrames: 0, invalidFrames: 0 };
}

/** Count saturated/over-range/invalid/reserved R16 codes in one stored frame. */
export function tallyFrameAnomalies(codes: Uint16Array | ArrayLike<number>): AnomalyCounts {
  const out: AnomalyCounts = { saturated: 0, overrange: 0, invalid: 0, reserved: 0 };
  const n = Number(codes.length) || 0;
  for (let i = 0; i < n; i++) {
    const c = Number(codes[i]) & 0xffff;
    if (c === ANOMALY_SATURATED_CODE) out.saturated += 1;
    else if (c === ANOMALY_OVER_RANGE_CODE) out.overrange += 1;
    else if (c === ANOMALY_INVALID_CODE) out.invalid += 1;
    else if (c >= ANOMALY_RESERVED_FIRST && c <= ANOMALY_RESERVED_LAST) out.reserved += 1;
  }
  return out;
}

/** Add one frame's point-quality counts to the recording anomaly counters (mutates and returns). */
export function addFrameAnomalies(anomalies: RecordingAnomalies, codes: Uint16Array | ArrayLike<number>): RecordingAnomalies {
  const t = tallyFrameAnomalies(codes);
  anomalies.saturated = nonNegInt(anomalies.saturated) + t.saturated;
  anomalies.overrange = nonNegInt(anomalies.overrange) + t.overrange;
  anomalies.invalid = nonNegInt(anomalies.invalid) + t.invalid;
  anomalies.reserved = nonNegInt(anomalies.reserved) + t.reserved;
  return anomalies;
}

/** Accept snake_case (manifest/metadata) or camelCase (domain) keys; coerce to non-negative integers. */
export function normalizeAnomalies(raw: unknown, base?: Partial<RecordingAnomalies>): RecordingAnomalies {
  const src: Dict = isRecord(raw) ? raw : {};
  const b = (base ?? {}) as Record<string, unknown>;
  const pick = (keys: string[], fallback: number): number => {
    for (const k of keys) {
      if (src[k] !== undefined && src[k] !== null) return nonNegInt(src[k], fallback);
    }
    for (const k of keys) {
      if (b[k] !== undefined && b[k] !== null) return nonNegInt(b[k], fallback);
    }
    return fallback;
  };
  const opt = (keys: string[]): unknown => {
    for (const k of keys) {
      if (src[k] !== undefined) return src[k];
    }
    for (const k of keys) {
      if (b[k] !== undefined) return b[k];
    }
    return undefined;
  };
  const out: RecordingAnomalies = {
    saturated: pick(['saturated'], 0),
    overrange: pick(['overrange', 'over_range'], 0),
    invalid: pick(['invalid'], 0),
    reserved: pick(['reserved'], 0),
    droppedFrames: pick(['dropped_frames', 'droppedFrames'], 0),
    invalidFrames: pick(['invalid_frames', 'invalidFrames'], 0),
  };
  const dg = opt(['discarded_groups', 'discardedGroups']);
  if (dg !== undefined && dg !== null) out.discardedGroups = nonNegInt(dg);
  const mt = opt(['matrices_total', 'matricesTotal']);
  if (mt !== undefined && mt !== null) out.matricesTotal = nonNegInt(mt);
  const ip = opt(['invalid_points', 'invalidPoints']);
  if (ip !== undefined && ip !== null) out.invalidPoints = nonNegInt(ip);
  const fault = opt(['fault']);
  if (fault !== undefined) out.fault = fault === null ? null : nonNegInt(fault);
  const endReason = opt(['end_reason', 'endReason']);
  if (endReason !== undefined && endReason !== null) out.endReason = String(endReason);
  return out;
}

/** Merge explicit patch fields into an anomaly record (mutates and returns). */
export function updateAnomalies(anomalies: RecordingAnomalies, patch: Partial<RecordingAnomalies>): RecordingAnomalies {
  for (const [k, v] of Object.entries(patch)) {
    if (v === undefined) continue;
    if (k === 'fault') { anomalies.fault = v === null ? null : nonNegInt(v); continue; }
    if (k === 'endReason') { if (v !== null) anomalies.endReason = String(v); continue; }
    if (k === 'saturated' || k === 'overrange' || k === 'invalid' || k === 'reserved' || k === 'droppedFrames' || k === 'invalidFrames' || k === 'discardedGroups' || k === 'matricesTotal' || k === 'invalidPoints') {
      (anomalies as unknown as Dict)[k] = nonNegInt(v);
    }
  }
  return anomalies;
}

/** Build counters seeded from runtime DATA metrics (dropped/invalid frames are DATA loss, not display skips). */
export function anomaliesFromRuntime(metrics: AnomalyRuntimeMetricsInput | null | undefined, base?: Partial<RecordingAnomalies>): RecordingAnomalies {
  const out = normalizeAnomalies({}, base);
  if (metrics) {
    if (metrics.droppedFrames !== undefined && metrics.droppedFrames !== null) out.droppedFrames = nonNegInt(metrics.droppedFrames, out.droppedFrames);
    if (metrics.invalidFrames !== undefined && metrics.invalidFrames !== null) out.invalidFrames = nonNegInt(metrics.invalidFrames, out.invalidFrames);
  }
  return out;
}

/**
 * Finalize anomaly counters at stop/timeout: optional fault/endReason plus 0x89 status counters
 * (matrices_total / discarded_groups / invalid_points). Returns a new normalized object.
 */
export function finishAnomalies(anomalies: RecordingAnomalies | null | undefined, input: FinishAnomaliesInput = {}): RecordingAnomalies {
  const out = normalizeAnomalies(anomalies);
  if (input.droppedFrames !== undefined && input.droppedFrames !== null) out.droppedFrames = nonNegInt(input.droppedFrames, out.droppedFrames);
  if (input.invalidFrames !== undefined && input.invalidFrames !== null) out.invalidFrames = nonNegInt(input.invalidFrames, out.invalidFrames);
  if (input.fault !== undefined) out.fault = input.fault === null ? null : nonNegInt(input.fault);
  if (input.endReason !== undefined && input.endReason !== null) out.endReason = String(input.endReason);
  const ps = input.profileStatus;
  if (ps) {
    out.discardedGroups = nonNegInt(ps.discardedGroups, out.discardedGroups ?? 0);
    out.matricesTotal = nonNegInt(ps.matricesTotal, out.matricesTotal ?? 0);
    out.invalidPoints = nonNegInt(ps.invalidPoints, out.invalidPoints ?? 0);
  }
  return out;
}

/** Snake_case manifest/metadata block for anomalies (optional keys only when present). */
export function anomaliesToDict(a: RecordingAnomalies | null | undefined): Dict | undefined {
  if (!a) return undefined;
  const out: Dict = {
    saturated: nonNegInt(a.saturated),
    overrange: nonNegInt(a.overrange),
    invalid: nonNegInt(a.invalid),
    reserved: nonNegInt(a.reserved),
    dropped_frames: nonNegInt(a.droppedFrames),
    invalid_frames: nonNegInt(a.invalidFrames),
  };
  if (a.discardedGroups !== undefined) out.discarded_groups = nonNegInt(a.discardedGroups);
  if (a.matricesTotal !== undefined) out.matrices_total = nonNegInt(a.matricesTotal);
  if (a.invalidPoints !== undefined) out.invalid_points = nonNegInt(a.invalidPoints);
  if (a.fault !== undefined) out.fault = a.fault === null ? null : nonNegInt(a.fault);
  if (a.endReason !== undefined) out.end_reason = String(a.endReason);
  return out;
}

/** Parse anomalies from a manifest/metadata object; undefined when not an object. */
export function anomaliesFromDict(raw: unknown): RecordingAnomalies | undefined {
  if (!isRecord(raw)) return undefined;
  return normalizeAnomalies(raw);
}

/** Snake_case manifest/metadata block for a 0x89 profile-status snapshot. */
export function profileStatusToDict(s: ProfileStatusSnapshot | null | undefined): Dict | undefined {
  if (!s) return undefined;
  const out: Dict = {
    boot: nonNegInt(s.boot),
    table_version: nonNegInt(s.tableVersion),
    id: nonNegInt(s.id),
    n: nonNegInt(s.n),
    actual_mhz: nonNegInt(s.actualMhz),
    matrices_total: nonNegInt(s.matricesTotal),
    discarded_groups: nonNegInt(s.discardedGroups),
    invalid_points: nonNegInt(s.invalidPoints),
    tx_high_water: nonNegInt(s.txHighWater),
    max_convert_us: nonNegInt(s.maxConvertUs),
  };
  if (s.sid !== undefined && s.sid !== null) out.sid = nonNegInt(s.sid);
  if (s.capturedUtc !== undefined && s.capturedUtc !== null) out.captured_utc = String(s.capturedUtc);
  if (s.capturedEpochUs !== undefined && s.capturedEpochUs !== null) out.captured_epoch_us = nonNegInt(s.capturedEpochUs);
  return out;
}

/** Parse a 0x89 snapshot from a manifest/metadata object (snake_case or camelCase); undefined when not an object. */
export function profileStatusFromDict(raw: unknown): ProfileStatusSnapshot | undefined {
  if (!isRecord(raw)) return undefined;
  const num = (keys: string[], fallback = 0): number => nonNegInt(firstDefined(raw, keys), fallback);
  const out: ProfileStatusSnapshot = {
    boot: num(['boot']),
    tableVersion: num(['table_version', 'tableVersion']),
    id: num(['id']),
    n: num(['n']),
    actualMhz: num(['actual_mhz', 'actualMhz']),
    matricesTotal: num(['matrices_total', 'matricesTotal']),
    discardedGroups: num(['discarded_groups', 'discardedGroups']),
    invalidPoints: num(['invalid_points', 'invalidPoints']),
    txHighWater: num(['tx_high_water', 'txHighWater']),
    maxConvertUs: num(['max_convert_us', 'maxConvertUs']),
  };
  const sid = intOrUndefined(firstDefined(raw, ['sid']));
  if (sid !== undefined) out.sid = nonNegInt(sid);
  const capturedUtc = strOrUndefined(firstDefined(raw, ['captured_utc', 'capturedUtc']));
  if (capturedUtc !== undefined) out.capturedUtc = capturedUtc;
  const capturedEpochUs = intOrUndefined(firstDefined(raw, ['captured_epoch_us', 'capturedEpochUs']));
  if (capturedEpochUs !== undefined) out.capturedEpochUs = nonNegInt(capturedEpochUs);
  return out;
}

/**
 * Desktop-compatible identity document (`record.board.identity` / manifest board.identity).
 * Uses numeric protocol fields only; never infers a target/layout from UID or port.
 */
export function identityDocFromBoard(board: BoardSnapshot | null | undefined): Dict | undefined {
  if (!board) return undefined;
  const vals = [board.target, board.observed, board.identityStatus, board.layoutId, board.devId, board.revId, board.flashKiB];
  if (!vals.some((v) => v !== undefined && v !== null)) return undefined;
  const target = nonNegInt(board.target ?? 0);
  const observed = nonNegInt(board.observed ?? 0);
  const status = nonNegInt(board.identityStatus ?? 0);
  const doc: Dict = {
    target,
    observed,
    status,
    flash_kib: nonNegInt(board.flashKiB ?? 0),
    dev_id: nonNegInt(board.devId ?? 0),
    rev_id: nonNegInt(board.revId ?? 0),
    layout_id: nonNegInt(board.layoutId ?? 0),
    consistent: status === 1 && target !== 0 && target === observed,
    conflict: status === 2 || (target !== 0 && observed !== 0 && target !== observed),
  };
  return doc;
}

/**
 * BoardSnapshot V1.1 fields -> snake_case manifest/CSV fields (only present fields).
 * Adds `identity` and derived `identity_consistent`/`identity_conflict` for desktop interop.
 */
export function boardV11ToDict(board: BoardSnapshot | null | undefined): Dict {
  const out: Dict = {};
  if (!board) return out;
  const setNum = (key: string, v: number | null | undefined): void => {
    if (v !== undefined && v !== null) out[key] = nonNegInt(v);
  };
  setNum('target', board.target);
  setNum('observed', board.observed);
  setNum('identity_status', board.identityStatus);
  setNum('layout_id', board.layoutId);
  setNum('dev_id', board.devId);
  setNum('rev_id', board.revId);
  setNum('flash_kib', board.flashKiB);
  if (board.protocolVersion !== undefined && board.protocolVersion !== null && board.protocolVersion !== '') out.protocol_version = String(board.protocolVersion);
  const identity = identityDocFromBoard(board);
  if (identity) {
    out.identity = identity;
    out.identity_consistent = Boolean(identity.consistent);
    out.identity_conflict = Boolean(identity.conflict);
  }
  return out;
}

/** Parse V1.1 board fields from a manifest board / info_by_role info object (desktop or web format). */
export function boardV11FromDict(boardRaw: unknown, infoRaw?: unknown): BoardV11Fields {
  const b: Dict = isRecord(boardRaw) ? boardRaw : {};
  const info: Dict = isRecord(infoRaw) ? infoRaw : {};
  const ident: Dict | null = isRecord(b.identity) ? b.identity : isRecord(info.identity) ? info.identity : null;
  const pick = (...cands: unknown[]): number | undefined => {
    for (const c of cands) {
      const n = intOrUndefined(c);
      if (n !== undefined) return Math.max(0, n);
    }
    return undefined;
  };
  const out: BoardV11Fields = {};
  const target = pick(b.target, ident?.target, info.target);
  if (target !== undefined) out.target = target;
  const observed = pick(b.observed, ident?.observed, info.observed);
  if (observed !== undefined) out.observed = observed;
  const identityStatus = pick(b.identity_status, ident?.status, info.identity_status);
  if (identityStatus !== undefined) out.identityStatus = identityStatus;
  const layoutId = pick(b.layout_id, ident?.layout_id, ident?.layoutId, info.layout_id, info.layoutId);
  if (layoutId !== undefined) out.layoutId = layoutId;
  const devId = pick(b.dev_id, ident?.dev_id, ident?.devId, info.dev_id, info.devId);
  if (devId !== undefined) out.devId = devId;
  const revId = pick(b.rev_id, ident?.rev_id, ident?.revId, info.rev_id, info.revId);
  if (revId !== undefined) out.revId = revId;
  const flashKiB = pick(b.flash_kib, ident?.flash_kib, ident?.flashKiB, info.flash_kib, info.flashKiB);
  if (flashKiB !== undefined) out.flashKiB = flashKiB;
  const explicit = strOrUndefined(b.protocol_version);
  if (explicit !== undefined) out.protocolVersion = explicit;
  else if (isRecord(info.identity) || isRecord(info.profile_table)) out.protocolVersion = '1.1';
  return out;
}

/**
 * Build BoardSnapshot V1.1 fields directly from protocol Info (`identity` + presence flags).
 * Never guesses target/layout: missing identity -> only protocolVersion ('1.0' when no 0x22/0x23).
 */
export function boardV11FromInfo(info: {
  identity?: unknown;
  identityPresent?: boolean;
  profileTablePresent?: boolean;
  firmwareVersion?: string | null;
} | null | undefined): BoardV11Fields {
  if (!info) return {};
  const out: BoardV11Fields = {};
  if (isRecord(info.identity)) {
    const ident = info.identity;
    const pick = (...cands: unknown[]): number | undefined => {
      for (const c of cands) {
        const n = intOrUndefined(c);
        if (n !== undefined) return Math.max(0, n);
      }
      return undefined;
    };
    const target = pick(ident.target);
    if (target !== undefined) out.target = target;
    const observed = pick(ident.observed);
    if (observed !== undefined) out.observed = observed;
    const identityStatus = pick(ident.status);
    if (identityStatus !== undefined) out.identityStatus = identityStatus;
    const layoutId = pick(ident.layoutId, ident.layout_id);
    if (layoutId !== undefined) out.layoutId = layoutId;
    const devId = pick(ident.devId, ident.dev_id);
    if (devId !== undefined) out.devId = devId;
    const revId = pick(ident.revId, ident.rev_id);
    if (revId !== undefined) out.revId = revId;
    const flashKiB = pick(ident.flashKiB, ident.flash_kib);
    if (flashKiB !== undefined) out.flashKiB = flashKiB;
  }
  const pv = protocolVersionOf({ identityPresent: Boolean(info.identityPresent), profileTablePresent: Boolean(info.profileTablePresent) });
  if (pv !== null) out.protocolVersion = pv;
  return out;
}

/**
 * SessionSnapshot V1.1 fields -> desktop-compatible snake_case manifest session keys.
 * `profile_id` stays reserved for hardware mapping (bidir) profile on desktop; acquisition uses `acquisition_profile_*`.
 */
export function sessionV11ToDict(session: SessionSnapshot | null | undefined, board?: BoardSnapshot | null): Dict {
  const out: Dict = {};
  if (!session) return out;
  if (session.strategy !== undefined && session.strategy !== null && session.strategy !== '') out.strategy = String(session.strategy);
  const setNum = (key: string, v: number | null | undefined): void => {
    if (v !== undefined && v !== null) out[key] = nonNegInt(v);
  };
  setNum('acquisition_profile_id', session.profileId);
  setNum('acquisition_profile_n', session.profileN);
  if (session.profileId !== undefined && session.profileId !== null) out.acquisition_profile_mode = nonNegInt(session.mode);
  setNum('acquisition_profile_flags', session.profileFlags);
  setNum('acquisition_profile_span_us', session.spanUs);
  setNum('acquisition_profile_integ_ns', session.integNs);
  setNum('acquisition_profile_table_version', session.tableVersion);
  if (session.actualMhz !== undefined && session.actualMhz !== null) out.acquisition_profile_actual_mhz = nonNegInt(session.actualMhz);
  else if (session.profileId !== undefined && session.profileId !== null) out.acquisition_profile_actual_mhz = nonNegInt(session.ackMhz);
  let polarity: string | undefined;
  if (typeof session.polarity === 'string' && session.polarity !== '') polarity = session.polarity;
  else if (session.profileFlags !== undefined && session.profileFlags !== null) polarity = (session.profileFlags & 1) ? 'unipolar' : 'bipolar';
  if (polarity !== undefined) out.polarity = polarity;
  if (out.strategy !== undefined || out.acquisition_profile_id !== undefined) out.timestamp_meaning = TIMESTAMP_MEANING_GROUP_FIRST_SCAN;
  if (board) {
    if (board.layoutId !== undefined && board.layoutId !== null) out.layout_id = nonNegInt(board.layoutId);
    if (board.identityStatus !== undefined && board.identityStatus !== null) out.identity_status = nonNegInt(board.identityStatus);
  }
  return out;
}

/** Parse V1.1 acquisition session fields from a manifest session object (desktop/web, snake_case or camelCase). */
export function sessionV11FromDict(sessionRaw: unknown, boardRaw?: unknown): SessionV11Fields {
  const s: Dict = isRecord(sessionRaw) ? sessionRaw : {};
  const b: Dict = isRecord(boardRaw) ? boardRaw : {};
  const pick = (keys: string[]): number | undefined => intOrUndefined(firstDefined(s, keys));
  const out: SessionV11Fields = {};
  const profileId = pick(['acquisition_profile_id', 'profileId']);
  if (profileId !== undefined) out.profileId = Math.max(0, profileId);
  const profileN = pick(['acquisition_profile_n', 'profileN']);
  if (profileN !== undefined) out.profileN = Math.max(0, profileN);
  const profileFlags = pick(['acquisition_profile_flags', 'profileFlags']);
  if (profileFlags !== undefined) out.profileFlags = Math.max(0, profileFlags);
  const strategy = strOrUndefined(firstDefined(s, ['strategy']));
  if (strategy !== undefined) out.strategy = strategy;
  let polarity = strOrUndefined(firstDefined(s, ['polarity']));
  if (polarity === undefined && profileFlags !== undefined) polarity = (profileFlags & 1) ? 'unipolar' : 'bipolar';
  if (polarity !== undefined) out.polarity = polarity;
  const spanUs = pick(['acquisition_profile_span_us', 'spanUs']);
  if (spanUs !== undefined) out.spanUs = Math.max(0, spanUs);
  const integNs = pick(['acquisition_profile_integ_ns', 'integNs']);
  if (integNs !== undefined) out.integNs = Math.max(0, integNs);
  const tableVersion = pick(['acquisition_profile_table_version', 'tableVersion']);
  if (tableVersion !== undefined) out.tableVersion = Math.max(0, tableVersion);
  let actualMhz = pick(['acquisition_profile_actual_mhz', 'actualMhz']);
  if (actualMhz === undefined && profileId !== undefined) actualMhz = pick(['mhz_ack']);
  if (actualMhz !== undefined) out.actualMhz = Math.max(0, actualMhz);
  // board fallback for identity mirror fields is intentionally ignored here (board handles its own fields)
  void b;
  return out;
}

export { isRecord as isPlainRecord };
