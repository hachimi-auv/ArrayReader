// Round 4: unified applicability of a declared wiring combo / curve revision to the current board.
// Mirrors the desktop contract in arrayreader/sensor_profiles.py (validate_combo + _check_explicit_compat),
// extended with the board platform profile (model / board_id / config / channel definitions / hardware revision),
// snapshot provenance checks and the web-only swipe-draft confirmation gate.
// 第 4 轮：统一的“当前板 × 接线组合/曲线修订”适用性判定（允许 / 需要复核 / 阻止），不写库、不应用。
import type { SensorCombo, SensorDevice } from './types';

export type CompatSeverity = 'block' | 'review';
export type CompatLevel = 'allowed' | 'review' | 'blocked';

export interface CompatIssue {
  code: string;
  severity: CompatSeverity;
  params: Record<string, string | number>;
  /**
   * Round 5: which declaration sources produced this issue (e.g. board_models, boards, revision, curve_compat).
   * Kept outside `params` so existing message parameter contracts stay stable. UI text lists the sources.
   */
  sources?: string[];
}

/** Board facts available to the applicability decision (from INFO + acquisition settings + active binding). */
export interface BoardCompatContext {
  /** Protocol INFO model number (L1 = 1, SIM32 = 0xFF01). null when INFO is unavailable. */
  model: number | null;
  modelLabel: string;
  rows: number;
  cols: number;
  hardwareVersion: string | null;
  firmwareVersion: string | null;
  /** INFO map id (board configuration/map identifier). */
  mapId: number | null;
  /** Current acquisition scan direction: 'FWD' | 'REV'. */
  direction: string;
  /** Active binding mapping metadata when a mapping is already bound; informational. */
  mappingId: string;
  mappingVersion: number | null;
}

/** Platform profile for the two boards supported by the web app (mirrors desktop board_catalog.py). */
export interface PlatformProfile {
  key: string;
  protocolModel: number;
  boardId: string;
  config: string;
  label: string;
  hardwareRevision: string;
  shortAliases: string[];
  mapId: number;
  channelSource: string;
  channelCount: number;
}

export const PLATFORM_PROFILES: readonly PlatformProfile[] = Object.freeze([
  Object.freeze({
    key: 'l1_v1_mini', protocolModel: 1, boardId: 'l1_v1_mini', config: 'L1-12', label: 'L1 V1-mini',
    hardwareRevision: 'V1-mini', shortAliases: ['L1'], mapId: 1, channelSource: 'board_logical', channelCount: 24
  }),
  Object.freeze({
    key: 'sim32_virtual', protocolModel: 0xff01, boardId: 'sim32_virtual', config: 'SIM-32', label: 'SIM 32×32',
    hardwareRevision: 'virtual', shortAliases: ['SIM'], mapId: 1, channelSource: 'board_logical', channelCount: 64
  })
]);

export function platformProfileForModel(model: number | null | undefined): PlatformProfile | null {
  if (model === null || model === undefined || !Number.isInteger(model)) return null;
  return PLATFORM_PROFILES.find((p) => p.protocolModel === model) ?? null;
}

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
function asString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : (typeof value === 'number' && Number.isFinite(value) ? String(value) : '');
}
function asInt(value: unknown): number | null {
  if (typeof value === 'number') return Number.isInteger(value) ? value : null;
  if (typeof value === 'string' && /^-?\d+$/.test(value.trim())) return Number(value.trim());
  return null;
}

/** Normalize an identifier for exact token comparison (case-insensitive; canonical decimal for numeric/hex tokens). */
export function normalizeModelToken(value: unknown): string {
  const raw = asString(value).toLowerCase();
  if (!raw) return '';
  if (/^0x[0-9a-f]+$/.test(raw) || /^\d+$/.test(raw)) {
    const num = Number(raw);
    if (Number.isSafeInteger(num)) return String(num);
  }
  return raw;
}

/** Canonical identifiers describing the current board platform. Exact-token matching only (never substring/size guessing). */
export function boardIdentityTokens(ctx: BoardCompatContext): string[] {
  const tokens = new Set<string>();
  const profile = platformProfileForModel(ctx.model);
  if (ctx.model !== null && Number.isInteger(ctx.model)) {
    tokens.add(String(ctx.model));
    tokens.add('0x' + ctx.model.toString(16));
  }
  if (profile) {
    tokens.add(profile.boardId);
    tokens.add(profile.config);
    tokens.add(profile.label);
    for (const alias of profile.shortAliases) tokens.add(alias);
  }
  return Array.from(new Set(Array.from(tokens).map(normalizeModelToken).filter(Boolean)));
}

export function currentBoardModelText(ctx: BoardCompatContext): string {
  if (ctx.model === null || !Number.isInteger(ctx.model)) return '—';
  const label = ctx.modelLabel ? '（' + ctx.modelLabel + '）' : '';
  return String(ctx.model) + label;
}

/**
 * Declared board allow-lists split by field: current `board_models` and the legacy `boards` alias.
 * Round 5: these are different declaration sources. Compatibility with the legacy field must never union
 * or widen a restriction expressed by the current field (and vice versa) — decisions are per source.
 */
export interface BoardModelSources {
  boardModels: string[];
  boards: string[];
}

export function declaredBoardModelSources(compat: unknown): BoardModelSources {
  if (!isPlainObject(compat)) return { boardModels: [], boards: [] };
  const read = (key: 'board_models' | 'boards'): string[] => {
    const list = compat[key];
    if (!Array.isArray(list) || list.length === 0) return [];
    const out: string[] = [];
    for (const item of list) {
      const token = asString(item);
      if (token && !out.includes(token)) out.push(token);
    }
    return out;
  };
  return { boardModels: read('board_models'), boards: read('boards') };
}

/** Union of all declared board models (display / backwards compatibility only). Decisions are per source. */
export function declaredBoardModels(compat: unknown): string[] {
  const s = declaredBoardModelSources(compat);
  return Array.from(new Set([...s.boardModels, ...s.boards]));
}

export type ModelMatch = 'allowed' | 'excluded' | 'unknown';
export type BoardModelOrigin = 'combo' | 'revision' | 'curve_compat';
export type BoardModelField = 'board_models' | 'boards';

/** One evaluated allow-list source. Different sources are never unioned to make a decision. */
export interface BoardModelSourceResult {
  origin: BoardModelOrigin;
  field: BoardModelField;
  /** Stable identifier, e.g. "combo.board_models", "revision.compat.boards", "curve_compat.board_models". */
  source: string;
  declared: string[];
  match: ModelMatch;
}

function matchBoardModels(declared: string[], ctx: BoardCompatContext): ModelMatch {
  if (declared.length === 0) return 'allowed';
  if (ctx.model === null || !Number.isInteger(ctx.model)) return 'unknown';
  const profile = platformProfileForModel(ctx.model);
  const tokens = new Set(boardIdentityTokens(ctx));
  const hit = declared.some((token) => tokens.has(normalizeModelToken(token)));
  if (!hit) return 'excluded';
  // A known platform identity token is verified. An unregistered protocol model can never be verified
  // merely because the archive spells its raw number the same way.
  return profile ? 'allowed' : 'unknown';
}

function boardModelSources(origin: BoardModelOrigin, compat: unknown, ctx: BoardCompatContext): BoardModelSourceResult[] {
  const s = declaredBoardModelSources(compat);
  const out: BoardModelSourceResult[] = [];
  if (s.boardModels.length) {
    out.push({ origin, field: 'board_models', source: origin + '.board_models', declared: s.boardModels, match: matchBoardModels(s.boardModels, ctx) });
  }
  if (s.boards.length) {
    out.push({ origin, field: 'boards', source: origin + '.boards', declared: s.boards, match: matchBoardModels(s.boards, ctx) });
  }
  return out;
}

/** Strictest result across declaration sources: excluded (block) > unknown (review) > allowed. */
function summarizeModelMatches(sources: BoardModelSourceResult[]): ModelMatch {
  if (sources.some((s) => s.match === 'excluded')) return 'excluded';
  if (sources.some((s) => s.match === 'unknown')) return 'unknown';
  return 'allowed';
}

function uniqueStrings(values: string[]): string[] {
  return Array.from(new Set(values.filter((v) => Boolean(v))));
}

/** Human-readable restriction list used in conflict explanations (language-neutral identifiers/values). */
function boardModelDisplay(sources: BoardModelSourceResult[]): string {
  return sources
    .map((s) => (sources.length > 1 || s.field === 'boards' ? s.field + ': ' + s.declared.join(', ') : s.declared.join(', ')))
    .join('；');
}

type SnapshotModelMatch = 'match' | 'mismatch' | 'unknown';

function matchSnapshotBoardModel(snap: Record<string, unknown>, ctx: BoardCompatContext): SnapshotModelMatch {
  const rawModel = snap['board_model'];
  if (rawModel === null || rawModel === undefined || rawModel === '') return 'match';
  if (ctx.model === null || !Number.isInteger(ctx.model)) return 'unknown';
  const profile = platformProfileForModel(ctx.model);
  if (!profile) return 'unknown';
  const numeric = asInt(rawModel);
  if (numeric !== null) return numeric === ctx.model ? 'match' : 'mismatch';
  const token = normalizeModelToken(rawModel);
  return boardIdentityTokens(ctx).includes(token) ? 'match' : 'unknown';
}

export interface ComboApplicability {
  level: CompatLevel;
  blocked: boolean;
  requiresReview: boolean;
  unconfirmedSwipe: boolean;
  issues: CompatIssue[];
  declaredBoardModels: string[];
  /** Round 5: every evaluated board-model allow-list source and its per-source result. */
  boardModelSources: BoardModelSourceResult[];
  currentBoardModel: string;
  currentBoardLabel: string;
  profileKey: string;
}

export function comboApplicationSignature(app: ComboApplicability): string {
  const issues = app.issues.slice().sort((a, b) => (a.code + ':' + a.severity).localeCompare(b.code + ':' + b.severity))
    .map((i) => i.code + ':' + i.severity).join(',');
  return (app.unconfirmedSwipe ? 'unconfirmed,' : '') + issues;
}

function commandText(compat: Record<string, unknown>): string {
  return asString(compat['direction']).toUpperCase();
}

/**
 * Evaluate whether a declared combo may be applied to the given board. Pure; no storage/UI side effects.
 * Severity convention (desktop-aligned, with explicit exclusion strict):
 *  - block: combo/revision board_models explicitly excludes this known board; explicit sensor size mismatch;
 *  - review: board geometry, direction, mapping id/version, wiring preset, snapshot provenance (board model/id,
 *            map id, channel source/count, qualified hardware revisions), unknown board identity, swipe draft;
 *  - allowed: no issue (legacy `{}` archives with matching or absent provenance remain usable).
 */
export function evaluateComboApplicability(device: SensorDevice, combo: SensorCombo, ctx: BoardCompatContext): ComboApplicability {
  const issues: CompatIssue[] = [];
  const add = (code: string, severity: CompatSeverity, params: Record<string, string | number> = {}, sources?: string[]): void => {
    const existing = issues.find((i) => i.code === code && i.severity === severity && JSON.stringify(i.params) === JSON.stringify(params));
    if (existing) {
      if (sources && sources.length) existing.sources = uniqueStrings([...(existing.sources ?? []), ...sources]);
      return;
    }
    const issue: CompatIssue = { code, severity, params };
    if (sources && sources.length) issue.sources = uniqueStrings(sources);
    issues.push(issue);
  };
  const addReview = (code: string, params: Record<string, string | number> = {}, sources?: string[]): void => add(code, 'review', params, sources);
  const addBlock = (code: string, params: Record<string, string | number> = {}, sources?: string[]): void => add(code, 'block', params, sources);
  const compat = isPlainObject(combo.compatibility) ? combo.compatibility as Record<string, unknown> : {};
  const snap = isPlainObject(combo.wiring?.snapshot) ? combo.wiring.snapshot as Record<string, unknown> : null;
  const rev = combo.revision_id ? device.revisions.find((r) => r.revision_id === combo.revision_id) ?? null : null;
  const profile = platformProfileForModel(ctx.model);
  const currentText = currentBoardModelText(ctx);
  const currentLabel = ctx.modelLabel || '—';
  const unconfirmedSwipe = combo.wiring?.source === 'swipe' && combo.wiring?.confirmed !== true;

  // --- 1. Swipe draft: never auto-adopt an unconfirmed wiring draft (web-owned confirmation gate).
  if (unconfirmedSwipe) addReview('wiring_unconfirmed');

  // --- 2. Explicit board-model allow-lists, evaluated per declaration source (Round 5).
  // `compatibility.board_models` and the legacy `compatibility.boards` alias are different sources, as are
  // the current revision's `compat` and the combo's `compatibility.curve_compat` snapshot. A matching
  // allow-list in one source must never widen an explicit exclusion expressed by another source; the
  // strictest result (excluded > unknown > allowed) wins and the contributing sources are recorded.
  const revisionCompatRaw: Record<string, unknown> = rev && isPlainObject(rev.compat) ? rev.compat as Record<string, unknown> : {};
  const curveCompatRaw: Record<string, unknown> = isPlainObject(compat['curve_compat']) ? compat['curve_compat'] as Record<string, unknown> : {};
  const comboModelSources = boardModelSources('combo', compat, ctx);
  const revisionModelSources = boardModelSources('revision', revisionCompatRaw, ctx);
  const snapshotModelSources = boardModelSources('curve_compat', curveCompatRaw, ctx);
  const allModelSources = [...comboModelSources, ...revisionModelSources, ...snapshotModelSources];

  const comboModelMatch = summarizeModelMatches(comboModelSources);
  if (comboModelMatch === 'excluded') {
    const excluded = comboModelSources.filter((s) => s.match === 'excluded');
    const excludedModels = uniqueStrings(excluded.flatMap((s) => s.declared));
    addBlock('board_model_mismatch', { models: excludedModels.join(', '), current: currentText }, uniqueStrings(excluded.map((s) => s.field)));
    // Both fields present: if one excludes while the other allows (or cannot verify), say so explicitly.
    if (comboModelSources.length > 1 && excluded.length !== comboModelSources.length) {
      const boardModels = comboModelSources.filter((s) => s.field === 'board_models').flatMap((s) => s.declared);
      const legacyBoards = comboModelSources.filter((s) => s.field === 'boards').flatMap((s) => s.declared);
      const excludedFields = uniqueStrings(excluded.map((s) => s.field));
      addBlock('board_model_conflict', {
        models: boardModels.join(', '),
        legacy: legacyBoards.join(', '),
        current: currentText,
        excluded: excludedFields.length > 1 ? 'both' : excludedFields[0]!
      }, ['board_models', 'boards']);
    }
  } else if (comboModelMatch === 'unknown') {
    const declared = uniqueStrings(comboModelSources.flatMap((s) => s.declared));
    addReview('board_model_unknown', { models: declared.join(', '), current: currentText }, uniqueStrings(comboModelSources.map((s) => s.field)));
  }

  const curveModelSources = [...revisionModelSources, ...snapshotModelSources];
  const curveModelMatch = summarizeModelMatches(curveModelSources);
  if (curveModelMatch === 'excluded') {
    const excluded = curveModelSources.filter((s) => s.match === 'excluded');
    const excludedModels = uniqueStrings(excluded.flatMap((s) => s.declared));
    const excludedOrigins = uniqueStrings(excluded.map((s) => s.origin));
    addBlock('curve_board_mismatch', { models: excludedModels.join(', '), current: currentText }, excludedOrigins);
    const origins = new Set(curveModelSources.map((s) => s.origin));
    if (origins.size > 1) {
      const allRevisionExcluded = revisionModelSources.length > 0 && revisionModelSources.every((s) => s.match === 'excluded');
      const allSnapshotExcluded = snapshotModelSources.length > 0 && snapshotModelSources.every((s) => s.match === 'excluded');
      // If both sides exclude consistently there is no conflict; otherwise the sources contradict/partially contradict.
      if (!(allRevisionExcluded && allSnapshotExcluded)) {
        addBlock('curve_board_conflict', {
          models: boardModelDisplay(revisionModelSources),
          snapshot: boardModelDisplay(snapshotModelSources),
          current: currentText,
          excluded: excludedOrigins.length > 1 ? 'both' : excludedOrigins[0]!
        }, ['revision', 'curve_compat']);
      }
    }
  } else if (curveModelMatch === 'unknown') {
    const declared = uniqueStrings(curveModelSources.flatMap((s) => s.declared));
    addReview('curve_board_unknown', { models: declared.join(', '), current: currentText }, uniqueStrings(curveModelSources.map((s) => s.origin)));
  }

  // --- 3. Explicit numeric geometry declarations.
  const wantBR = asInt(compat['board_rows']); const wantBC = asInt(compat['board_cols']);
  if ((wantBR !== null && wantBR !== ctx.rows) || (wantBC !== null && wantBC !== ctx.cols)) {
    addReview('board_geometry_mismatch', { want: (wantBR ?? '?') + '×' + (wantBC ?? '?'), actual: ctx.rows + '×' + ctx.cols });
  }
  const wantSR = asInt(compat['sensor_rows']); const wantSC = asInt(compat['sensor_cols']);
  if ((wantSR !== null && wantSR !== device.array_rows) || (wantSC !== null && wantSC !== device.array_cols)) {
    addBlock('sensor_size_mismatch', { want: (wantSR ?? '?') + '×' + (wantSC ?? '?'), actual: device.array_rows + '×' + device.array_cols });
  }
  for (const src of [{ origin: 'revision' as const, compat: revisionCompatRaw }, { origin: 'curve_compat' as const, compat: curveCompatRaw }]) {
    const revWantBR = asInt(src.compat['board_rows']); const revWantBC = asInt(src.compat['board_cols']);
    if ((revWantBR !== null && revWantBR !== ctx.rows) || (revWantBC !== null && revWantBC !== ctx.cols)) {
      addReview('curve_board_geometry_mismatch', { want: (revWantBR ?? '?') + '×' + (revWantBC ?? '?'), actual: ctx.rows + '×' + ctx.cols }, [src.origin]);
    }
  }

  // --- 4. Snapshot provenance: board model/id, config map id, channel definitions, hardware revision.
  if (snap) {
    const snapModel = matchSnapshotBoardModel(snap, ctx);
    if (snapModel === 'mismatch') addReview('snapshot_board_model_mismatch', { want: asString(snap['board_model']), current: currentText });
    else if (snapModel === 'unknown') addReview('board_identity_unknown', { current: currentText });
    const snapBoardId = asString(snap['board_id']);
    if (snapBoardId) {
      if (!profile) addReview('board_identity_unknown', { current: currentText });
      else if (normalizeModelToken(snapBoardId) !== normalizeModelToken(profile.boardId)) {
        addReview('snapshot_board_id_mismatch', { want: snapBoardId, current: profile.boardId });
      }
    }
    const snapMapId = asInt(snap['map_id']);
    if (snapMapId !== null) {
      // `map_id` in a wiring snapshot is the platform/config map id (e.g. SIM-32 config map 1), while INFO's
      // protocol map id is firmware-defined (SIM32 simulator reports 9; L1 reports 1). Accept either the
      // platform profile's config map id or the current INFO map id; anything else needs review.
      if (!profile) addReview('board_identity_unknown', { current: currentText });
      else {
        const configMapId = profile.mapId;
        const infoMatches = ctx.mapId !== null && snapMapId === ctx.mapId;
        if (snapMapId !== configMapId && !infoMatches) {
          addReview('board_config_mismatch', { want: String(snapMapId), actual: String(configMapId) });
        }
      }
    }
    const snapChannelSource = asString(snap['channel_source']);
    if (snapChannelSource) {
      if (!profile) addReview('board_identity_unknown', { current: currentText });
      else if (normalizeModelToken(snapChannelSource) !== normalizeModelToken(profile.channelSource)) {
        addReview('channel_defs_mismatch', { want: snapChannelSource, actual: profile.channelSource });
      }
    }
    if (Array.isArray(snap['channels']) && profile && snap['channels'].length !== profile.channelCount) {
      addReview('channel_defs_mismatch', { want: String(snap['channels'].length) + ' channels', actual: profile.channelCount + ' channels' });
    }
    const qualified = Array.isArray(snap['qualified_revisions']) ? snap['qualified_revisions'].map((v) => asString(v)).filter(Boolean) : [];
    const snapRevision = asString(snap['board_revision']);
    if (qualified.length > 0 || snapRevision) {
      const currentTokens = new Set<string>();
      // Use the board's reported hardware revision when present; only fall back to the platform profile's
      // virtual/reference revision when INFO does not report one (e.g. SIM32 virtual board).
      if (ctx.hardwareVersion) currentTokens.add(normalizeModelToken(ctx.hardwareVersion));
      else if (profile) currentTokens.add(normalizeModelToken(profile.hardwareRevision));
      if (currentTokens.size === 0) {
        addReview('board_identity_unknown', { current: currentText });
      } else {
        const currentRevText = ctx.hardwareVersion || profile?.hardwareRevision || '—';
        if (qualified.length > 0 && !qualified.some((q) => currentTokens.has(normalizeModelToken(q)))) {
          addReview('board_revision_mismatch', { want: qualified.join(', '), actual: currentRevText });
        }
        if (snapRevision && !currentTokens.has(normalizeModelToken(snapRevision))) {
          const already = issues.some((i) => i.code === 'board_revision_mismatch');
          if (!already) addReview('board_revision_mismatch', { want: snapRevision, actual: currentRevText });
        }
      }
    }
  }

  // --- 5. Explicit mapping / direction / wiring preset declarations (combo + revision).
  const snapMapIdText = asString(snap?.['mapping_id'] ?? '');
  const snapMapVer = asInt(snap?.['mapping_version'] ?? combo.geometry?.['mapping_version']);
  const wantMapId = asString(compat['mapping_id']);
  if (wantMapId && (!snapMapIdText || normalizeModelToken(wantMapId) !== normalizeModelToken(snapMapIdText))) {
    addReview('mapping_id_mismatch', { want: wantMapId, actual: snapMapIdText || '—' });
  }
  const wantMapVer = asInt(compat['mapping_version']);
  if (wantMapVer !== null && (snapMapVer === null || wantMapVer !== snapMapVer)) {
    addReview('mapping_version_mismatch', { want: String(wantMapVer), actual: snapMapVer === null ? '—' : String(snapMapVer) });
  }
  const geomMapVer = asInt(combo.geometry?.['mapping_version']);
  if (geomMapVer !== null && snapMapVer !== null && geomMapVer !== snapMapVer) {
    addReview('mapping_version_mismatch', { want: String(geomMapVer), actual: String(snapMapVer) });
  }
  const wantDir = commandText(compat);
  if (wantDir) {
    const curDir = asString(ctx.direction).toUpperCase();
    if (!curDir) addReview('direction_mismatch', { want: wantDir, actual: '—' });
    else if (wantDir !== curDir) addReview('direction_mismatch', { want: wantDir, actual: curDir });
  }
  const wantCoord = asString(compat['coordinate_system']);
  const snapCoord = asString(snap?.['coordinate_system'] ?? combo.wiring?.coordinate_system ?? '');
  if (wantCoord && snapCoord && normalizeModelToken(wantCoord) !== normalizeModelToken(snapCoord)) {
    addReview('coordinate_system_mismatch', { want: wantCoord, actual: snapCoord });
  }
  const actualPresetId = asString(combo.wiring?.preset_id);
  const actualPresetVer = asInt(combo.wiring?.preset_version);
  const wantPresetId = asString(compat['wiring_preset_id']);
  const wantPresetVer = asInt(compat['wiring_preset_version']);
  if (wantPresetId && normalizeModelToken(wantPresetId) !== normalizeModelToken(actualPresetId)) {
    addReview('curve_wiring_changed', { want: wantPresetId + (wantPresetVer !== null ? ' v' + wantPresetVer : ''), actual: actualPresetId || '—' });
  } else if (wantPresetVer !== null && wantPresetVer !== actualPresetVer) {
    addReview('curve_wiring_changed', { want: (wantPresetId || actualPresetId || 'preset') + ' v' + wantPresetVer, actual: actualPresetId + (actualPresetVer !== null ? ' v' + actualPresetVer : '') });
  }
  // Curve-level mapping / direction / wiring declarations (Round 5): the current revision's compat and the
  // combo's curve_compat snapshot are evaluated independently. A same-named snapshot field therefore cannot
  // silently erase a review condition declared by the current revision (and vice versa).
  for (const src of [{ origin: 'revision' as const, compat: revisionCompatRaw }, { origin: 'curve_compat' as const, compat: curveCompatRaw }]) {
    const c = src.compat;
    const srcList = [src.origin];
    const cMapId = asString(c['mapping_id']);
    const cMapVer = asInt(c['mapping_version']);
    if (cMapId && (!snapMapIdText || normalizeModelToken(cMapId) !== normalizeModelToken(snapMapIdText))) {
      addReview('curve_mapping_changed', { want: cMapId, actual: snapMapIdText || '—' }, srcList);
    }
    if (cMapVer !== null && (snapMapVer === null || cMapVer !== snapMapVer)) {
      addReview('curve_mapping_changed', { want: cMapId || 'mapping', actual: snapMapVer === null ? '—' : String(snapMapVer) }, srcList);
    }
    const cDir = commandText(c);
    if (cDir) {
      const curDir = asString(ctx.direction).toUpperCase();
      if (!curDir || cDir !== curDir) addReview('curve_direction_mismatch', { want: cDir, actual: curDir || '—' }, srcList);
    }
    const cPresetId = asString(c['wiring_preset_id']);
    const cPresetVer = asInt(c['wiring_preset_version']);
    if (cPresetId && normalizeModelToken(cPresetId) !== normalizeModelToken(actualPresetId)) {
      addReview('curve_wiring_changed', { want: cPresetId, actual: actualPresetId || '—' }, srcList);
    } else if (cPresetVer !== null && cPresetVer !== actualPresetVer) {
      addReview('curve_wiring_changed', { want: cPresetId || 'preset', actual: actualPresetId || '—' }, srcList);
    }
  }

  const blocked = issues.some((i) => i.severity === 'block');
  const review = issues.some((i) => i.severity === 'review');
  const level: CompatLevel = blocked ? 'blocked' : (review || unconfirmedSwipe) ? 'review' : 'allowed';
  const declared = uniqueStrings(allModelSources.flatMap((s) => s.declared));
  return {
    level, blocked, requiresReview: !blocked && (review || unconfirmedSwipe), unconfirmedSwipe, issues,
    declaredBoardModels: declared, boardModelSources: allModelSources,
    currentBoardModel: currentText, currentBoardLabel: currentLabel,
    profileKey: profile?.key ?? ''
  };
}

/** Evaluate the combo referenced by a frozen/current binding; null when the binding has no declared combo. */
export function evaluateBindingCombo(device: SensorDevice, comboId: string, ctx: BoardCompatContext): ComboApplicability | null {
  if (!comboId) return null;
  const combo = device.combos.find((c) => c.combo_id === comboId);
  if (!combo) return null;
  return evaluateComboApplicability(device, combo, ctx);
}

