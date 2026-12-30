// Sensor binding helpers: resolve a board/sensor mapping into an immutable FrozenMapping.
// 样片绑定辅助：把样片/组合/接线预设解析为可冻结的映射快照，并校验完整性。
// Round 2: NO size-based inference. A mapping is only auto-selected from a declared combo snapshot
// (or supplied explicitly by a user-confirmed preset/manual edit); raw board-only acquisition is explicit.
// 第 2 轮：绝不按尺寸推断接线；只接受组合中明确声明的接线、用户确认的预设或手工编辑；未绑定原始电阻需显式选择。
import {
  buildMapping, exportDevice, parseDeviceDocument, parseWiringSnapshotDocument,
  type SensorDevice, type SensorCombo, type SensorRevision, type WiringMapping
} from '../core/sensor';
import { mappingForCombo } from '../core/sensor/builtin';
import {
  comboApplicationSignature, evaluateBindingCombo, evaluateComboApplicability,
  type BoardCompatContext, type ComboApplicability
} from '../core/sensor/compatibility';
import type { FrozenMapping } from './domain';

export interface Binding extends Omit<FrozenMapping, 'sensorDevice'> {
  sensorDevice: SensorDevice;
  shortCode: string;
  boardRows: number;
  boardCols: number;
}

export interface BindingOptions {
  revisionId?: string;
  comboId?: string;
  mapping?: WiringMapping | null;
  wiringSource?: FrozenMapping['wiringSource'];
  wiringPresetId?: string;
  mappingId?: string;
  /** Round 4: when provided, declared combo applicability is enforced and recorded on the binding. */
  board?: BoardCompatContext;
  /** User explicitly acknowledged review-level compatibility issues. */
  allowReview?: boolean;
  /** User explicitly confirmed an unconfirmed swipe wiring draft (already persisted in the library). */
  wiringConfirmed?: boolean;
}

export function deepClone<T>(value: T): T {
  if (value === null || value === undefined) return value;
  return JSON.parse(JSON.stringify(value)) as T;
}

/** Complete means every sensor row and column is mapped exactly once (board lines may be unused). */
export function isMappingCompleteFromArrays(rowToSensor: Array<number | null>, colToSensor: Array<number | null>, sensorRows: number, sensorCols: number): boolean {
  if (rowToSensor.length === 0 || colToSensor.length === 0 || sensorRows < 1 || sensorCols < 1) return false;
  const rows = new Set<number>();
  const cols = new Set<number>();
  for (const t of rowToSensor) {
    if (t === null) continue;
    if (!Number.isInteger(t) || t < 1 || t > sensorRows || rows.has(t)) return false;
    rows.add(t);
  }
  for (const t of colToSensor) {
    if (t === null) continue;
    if (!Number.isInteger(t) || t < 1 || t > sensorCols || cols.has(t)) return false;
    cols.add(t);
  }
  return rows.size === sensorRows && cols.size === sensorCols;
}

export function mappingComplete(mapping: WiringMapping): boolean {
  return isMappingCompleteFromArrays(mapping.row_to_sensor, mapping.col_to_sensor, mapping.sensorRows, mapping.sensorCols);
}

export function mappingArraysEqual(
  a: { boardRows: number; boardCols: number; sensorRows: number; sensorCols: number; rowToSensor: Array<number | null>; colToSensor: Array<number | null> },
  b: { boardRows: number; boardCols: number; sensorRows: number; sensorCols: number; rowToSensor: Array<number | null>; colToSensor: Array<number | null> }
): boolean {
  return a.boardRows === b.boardRows && a.boardCols === b.boardCols && a.sensorRows === b.sensorRows && a.sensorCols === b.sensorCols
    && a.rowToSensor.length === b.rowToSensor.length && a.colToSensor.length === b.colToSensor.length
    && a.rowToSensor.every((v, i) => v === b.rowToSensor[i]) && a.colToSensor.every((v, i) => v === b.colToSensor[i]);
}

// ---------------------------------------------------------------------------
// Stable fingerprints (version validation for fixed install / reconnect / records)
// 稳定指纹：固定安装、重连沿用与映射版本校验；仅依赖内容，不依赖时间戳等易变字段。
// ---------------------------------------------------------------------------
export function stableStringify(value: unknown): string {
  if (value === null || value === undefined) return 'null';
  if (typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return '[' + value.map((v) => stableStringify(v)).join(',') + ']';
  const obj = value as Record<string, unknown>;
  return '{' + Object.keys(obj).sort().filter((k) => obj[k] !== undefined).map((k) => JSON.stringify(k) + ':' + stableStringify(obj[k])).join(',') + '}';
}

/** Deterministic 16-hex content fingerprint (two independent FNV-style 32-bit lanes; not cryptographic). */
export function contentFingerprint(value: unknown): string {
  const input = typeof value === 'string' ? value : stableStringify(value);
  let h1 = 0x811c9dc5;
  let h2 = 0x9e3779b9;
  for (let i = 0; i < input.length; i++) {
    const c = input.charCodeAt(i);
    h1 ^= c; h1 = Math.imul(h1, 0x01000193);
    h2 = Math.imul(h2 ^ c, 0x85ebca6b); h2 ^= h2 >>> 13;
  }
  return (h1 >>> 0).toString(16).padStart(8, '0') + (h2 >>> 0).toString(16).padStart(8, '0');
}

const VOLATILE_KEYS = new Set(['created_utc', 'updated_utc', 'last_used_utc', 'modified_utc', 'frozen_utc', 'verified_utc', 'exported_utc', 'saved_utc', 'measured_utc']);

function stripVolatile(value: unknown): unknown {
  if (value === null || typeof value !== 'object') return value;
  if (Array.isArray(value)) return value.map(stripVolatile);
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
    if (VOLATILE_KEYS.has(k)) continue;
    out[k] = stripVolatile(v);
  }
  return out;
}

export function revisionFingerprint(rev: SensorRevision | null | undefined): string {
  if (!rev) return '';
  return contentFingerprint({
    revision_id: rev.revision_id,
    display_version: rev.display_version,
    label: rev.label,
    method: rev.method,
    unit_r: rev.unit_r,
    unit_p: rev.unit_p,
    points: rev.points,
    usable_range: rev.usable_range,
    data_digest: rev.data_digest,
    resistance_basis: rev.resistance_basis
  });
}

export function comboFingerprint(combo: SensorCombo | null | undefined): string {
  if (!combo) return '';
  return contentFingerprint(stripVolatile(combo));
}

export function bindingFingerprint(binding: Binding): string {
  return contentFingerprint({
    sensorId: binding.sensorId,
    revisionId: binding.revisionId,
    revisionFingerprint: binding.revisionFingerprint ?? '',
    comboId: binding.comboId,
    comboFingerprint: binding.comboFingerprint ?? '',
    boardRows: binding.boardRows,
    boardCols: binding.boardCols,
    sensorRows: binding.sensorRows,
    sensorCols: binding.sensorCols,
    rowToSensor: binding.rowToSensor,
    colToSensor: binding.colToSensor,
    mappingId: binding.mappingId ?? '',
    mappingVersion: binding.mappingVersion ?? 1,
    wiringSource: binding.wiringSource ?? '',
    wiringPresetId: binding.wiringPresetId ?? ''
  });
}

/** A trusted identity requires the complete 12-byte (24 hex) UID from INFO plus model/geometry; never a short suffix or port name. */
export function isTrustedUidHex(uidHex: string | null | undefined): boolean {
  if (typeof uidHex !== 'string' || !/^[0-9A-Fa-f]{24}$/.test(uidHex)) return false;
  const upper = uidHex.toUpperCase();
  if (/^0{24}$/.test(upper) || /^F{24}$/.test(upper)) return false;
  return true;
}

export function trustedIdentityKey(sourceKind: 'sim' | 'serial', model: number | null | undefined, uidHex: string | null | undefined): string {
  if (model === null || model === undefined || !Number.isInteger(model) || !isTrustedUidHex(uidHex)) return '';
  return sourceKind + ':' + model + ':' + String(uidHex).toUpperCase();
}

/** Physical identity used for single-control arbitration across USB1/USB2 (same model + full UID regardless of port or source). */
export function physicalIdentityKey(model: number | null | undefined, uidHex: string | null | undefined): string {
  if (model === null || model === undefined || !Number.isInteger(model) || !isTrustedUidHex(uidHex)) return '';
  return model + ':' + String(uidHex).toUpperCase();
}

function chooseRevision(device: SensorDevice, revisionId?: string): SensorRevision | null {
  if (revisionId) {
    const r = device.revisions.find((x) => x.revision_id === revisionId);
    if (r) return r;
  }
  if (device.default_revision_id) {
    const r = device.revisions.find((x) => x.revision_id === device.default_revision_id);
    if (r) return r;
  }
  return device.revisions[0] ?? null;
}

function revisionLabel(rev: SensorRevision | null): string {
  if (!rev) return '';
  return rev.display_version || rev.revision_id;
}

export interface DeclaredComboChoice {
  comboIndex: number;
  comboId: string;
  comboName: string;
  revisionId: string;
  revisionLabel: string;
  curveBasis: string;
  adapter: string;
  unusedBoardRows: number[];
  unusedBoardCols: number[];
  mapping: WiringMapping;
}

export interface DeclaredComboScan {
  choices: DeclaredComboChoice[];
  reason?: 'none' | 'incomplete' | 'geometry' | 'combo_missing';
}

/**
 * Enumerate every declared combo that is usable on this board/sample. Round 3: never pick the first
 * matching combo implicitly; callers must distinguish zero, one and multiple compatible choices.
 * Contract checks: combo wiring snapshot, board/sample geometry, complete channel mapping, a present
 * revision (when referenced), and mapping_complete when the snapshot declares it false.
 */
export function compatibleComboChoices(device: SensorDevice, boardRows: number, boardCols: number, comboId?: string): DeclaredComboScan {
  const candidates: number[] = [];
  if (comboId) {
    const idx = device.combos.findIndex((c) => c.combo_id === comboId);
    if (idx < 0) return { choices: [], reason: 'combo_missing' };
    candidates.push(idx);
  } else {
    for (let i = 0; i < device.combos.length; i++) candidates.push(i);
  }
  let sawMapping = false;
  let sawGeometry = false;
  let sawIncomplete = false;
  const choices: DeclaredComboChoice[] = [];
  for (const idx of candidates) {
    const combo = device.combos[idx]!;
    const raw = combo.wiring?.snapshot;
    if (!raw || typeof raw !== 'object') { sawIncomplete = true; continue; }
    const snap = raw as Record<string, unknown>;
    if (snap.board_rows === undefined || snap.board_cols === undefined) { sawIncomplete = true; continue; }
    sawMapping = true;
    if (Number(snap.board_rows) !== boardRows || Number(snap.board_cols) !== boardCols) { sawGeometry = true; continue; }
    if (snap.mapping_complete === false) { sawIncomplete = true; continue; }
    const m = mappingForCombo(device, idx, boardRows, boardCols);
    if (!m) { sawGeometry = true; continue; }
    if (!mappingComplete(m)) { sawIncomplete = true; continue; }
    if (combo.revision_id && !device.revisions.some((r) => r.revision_id === combo.revision_id)) { sawIncomplete = true; continue; }
    const rev = chooseRevision(device, combo.revision_id);
    choices.push({
      comboIndex: idx,
      comboId: combo.combo_id,
      comboName: combo.name || combo.combo_id,
      revisionId: rev?.revision_id ?? '',
      revisionLabel: revisionLabel(rev),
      curveBasis: combo.curve_basis ?? rev?.resistance_basis ?? 'legacy_unspecified',
      adapter: combo.adapter || combo.wiring.adapter || '',
      unusedBoardRows: [...m.unused_board_rows],
      unusedBoardCols: [...m.unused_board_cols],
      mapping: m
    });
  }
  if (choices.length > 0) return { choices };
  return { choices: [], reason: sawMapping ? (sawGeometry ? 'geometry' : sawIncomplete ? 'incomplete' : 'none') : (sawIncomplete ? 'incomplete' : 'none') };
}

export interface BuildBindingResult {
  ok: boolean;
  binding?: Binding;
  error?: string;
  /** True when the sample has no usable declared wiring for this board; caller must offer manual/preset/raw setup. */
  needsSetup?: boolean;
  setupReason?: 'none' | 'incomplete' | 'geometry' | 'combo_missing';
  /** True when several declared combos are compatible and the user has not made a verified choice. */
  needsComboChoice?: boolean;
  /** All compatible declared combos (populated when needsComboChoice is true). */
  choices?: DeclaredComboChoice[];
  /** Round 4: explicit exclusion / blocked combo requires a different sample or explicit raw mode. */
  blocked?: boolean;
  /** Round 4: review-level issues require explicit acknowledgement before applying. */
  needsReview?: boolean;
  /** Round 4: unconfirmed swipe draft requires explicit wiring confirmation before applying. */
  needsConfirm?: boolean;
  applicability?: ComboApplicability;
}

export interface AssessedComboChoice extends DeclaredComboChoice {
  applicability: ComboApplicability;
}

export interface ComboAssessmentScan {
  /** Structurally valid combos (including blocked / review / unconfirmed ones, all shown for transparency). */
  all: AssessedComboChoice[];
  /** Not blocked: allowed, review (needs acknowledgement) and unconfirmed swipe (needs confirmation). */
  usable: AssessedComboChoice[];
  blocked: AssessedComboChoice[];
  /** Allowed and already confirmed (no acknowledgement needed). */
  allowed: AssessedComboChoice[];
  reason?: DeclaredComboScan['reason'];
}

/** Round 4: evaluate every structurally valid combo against the current board platform/context. */
export function assessCombosForBoard(device: SensorDevice, board: BoardCompatContext, comboId?: string): ComboAssessmentScan {
  const structural = compatibleComboChoices(device, board.rows, board.cols, comboId);
  const all: AssessedComboChoice[] = structural.choices.map((c) => ({
    ...c,
    applicability: evaluateComboApplicability(device, device.combos[c.comboIndex]!, board)
  }));
  return {
    all,
    usable: all.filter((c) => !c.applicability.blocked),
    blocked: all.filter((c) => c.applicability.blocked),
    allowed: all.filter((c) => c.applicability.level === 'allowed' && !c.applicability.unconfirmedSwipe),
    reason: structural.reason
  };
}

function finalizeBinding(binding: Binding): Binding {
  binding.revisionFingerprint = revisionFingerprint(binding.sensorDevice.revisions.find((r) => r.revision_id === binding.revisionId) ?? null);
  binding.comboFingerprint = comboFingerprint(binding.sensorDevice.combos.find((c) => c.combo_id === binding.comboId) ?? null);
  binding.mappingFingerprint = bindingFingerprint(binding);
  return binding;
}

export function buildBindingFromSensor(record: { id: string; device: SensorDevice }, boardRows: number, boardCols: number, options: BindingOptions = {}): BuildBindingResult {
  const device = record.device;
  try {
    let mapping: WiringMapping | null = null;
    let combo: SensorCombo | null = null;
    let comboIndex = -1;
    let source = options.wiringSource ?? 'preset';
    let mappingId = options.mappingId ?? '';
    if (options.mapping) {
      mapping = options.mapping;
      if (options.comboId) comboIndex = device.combos.findIndex((c) => c.combo_id === options.comboId);
      if (comboIndex >= 0) combo = device.combos[comboIndex] ?? null;
      source = options.wiringSource ?? 'manual';
      mappingId = options.mappingId ?? options.mapping.mappingId ?? (combo ? String(combo.wiring.preset_id || 'manual') : 'manual');
    } else {
      const boardScan = options.board ? assessCombosForBoard(device, options.board, options.comboId || undefined) : null;
      const structural = compatibleComboChoices(device, boardRows, boardCols, options.comboId || undefined);
      const candidates = boardScan ? boardScan.usable : structural.choices;
      if (candidates.length === 0) {
        if (boardScan && boardScan.all.length > 0) {
          return {
            ok: false, needsComboChoice: true, blocked: true, choices: boardScan.all,
            applicability: boardScan.all[0]!.applicability,
            error: 'all declared wiring combos are blocked for this board'
          };
        }
        const reason = structural.reason ?? 'none';
        const message = reason === 'combo_missing'
          ? 'selected wiring combo does not exist in the sample'
          : reason === 'geometry'
            ? 'declared wiring geometry does not match this board/sample'
            : reason === 'incomplete'
              ? 'declared wiring is incomplete or invalid'
              : 'sample declares no wiring for board ' + boardRows + '×' + boardCols;
        return { ok: false, needsSetup: true, setupReason: reason, error: message };
      }
      if (!options.comboId && candidates.length > 1) {
        // Ambiguous sample: never choose the first combo by file order. The caller must show an explicit,
        // previewable selector (or reuse an already confirmed/fixed selection for this board and sample).
        return {
          ok: false,
          needsComboChoice: true,
          choices: boardScan ? boardScan.all : structural.choices,
          error: 'multiple compatible wiring combos for this sample; explicit selection is required'
        };
      }
      const choice = candidates[0]!;
      comboIndex = choice.comboIndex;
      combo = device.combos[comboIndex] ?? null;
      mapping = choice.mapping;
      source = options.wiringSource ?? String(combo?.wiring.source || 'preset');
      mappingId = options.mappingId ?? (combo ? String(combo.wiring.preset_id || mapping.mappingId || 'combo') : mapping.mappingId);
    }
    if (!mapping) return { ok: false, needsSetup: true, setupReason: 'none', error: 'no declared wiring for board ' + boardRows + '×' + boardCols };
    if (!mappingComplete(mapping)) return { ok: false, needsSetup: true, setupReason: 'incomplete', error: 'wiring map is incomplete: every sample row and column must be mapped' };
    if (mapping.boardRows !== boardRows || mapping.boardCols !== boardCols) return { ok: false, error: 'mapping board size does not match board' };
    if (device.array_rows !== mapping.sensorRows || device.array_cols !== mapping.sensorCols) {
      return { ok: false, error: 'mapping sample size does not match sample archive' };
    }
    if (combo && combo.revision_id && !device.revisions.some((r) => r.revision_id === combo.revision_id)) {
      return { ok: false, error: 'sample revision referenced by the wiring combo is missing' };
    }
    // Round 4: enforce declared applicability when a board context is supplied. Explicit user flags
    // (allowReview / wiringConfirmed) are only ever set by an explicit dialog acknowledgement.
    let applicability: ComboApplicability | null = null;
    if (options.board && combo) {
      applicability = evaluateComboApplicability(device, combo, options.board);
      if (applicability.blocked) {
        return { ok: false, needsComboChoice: true, blocked: true, applicability, error: 'wiring combo is blocked for this board' };
      }
      if (applicability.unconfirmedSwipe && !options.wiringConfirmed) {
        return { ok: false, needsComboChoice: true, needsConfirm: true, applicability, error: 'wiring draft must be explicitly confirmed before use' };
      }
      if (applicability.level === 'review' && !options.allowReview) {
        return { ok: false, needsComboChoice: true, needsReview: true, applicability, error: 'wiring combo requires explicit review acknowledgement' };
      }
    }
    const rev = chooseRevision(device, options.revisionId ?? combo?.revision_id);
    const shortCode = device.short_code || device.device_id.slice(0, 8);
    const binding: Binding = {
      sensorId: record.id || device.device_id,
      sensorName: device.name,
      revisionId: rev?.revision_id ?? '',
      revisionLabel: revisionLabel(rev),
      comboId: combo?.combo_id ?? '',
      comboName: combo?.name ?? '',
      sensorRows: mapping.sensorRows,
      sensorCols: mapping.sensorCols,
      boardRows,
      boardCols,
      rowToSensor: [...mapping.row_to_sensor],
      colToSensor: [...mapping.col_to_sensor],
      curveBasis: combo?.curve_basis ?? rev?.resistance_basis ?? 'legacy_unspecified',
      method: rev?.method ?? '',
      unitR: rev?.unit_r ?? 'Ω',
      unitP: rev?.unit_p ?? 'kPa',
      wiringSource: source,
      wiringPresetId: options.wiringPresetId ?? (combo ? String(combo.wiring.preset_id || '') : ''),
      mappingId,
      mappingVersion: mapping.mappingVersion ?? 1,
      wiringConfirmedUtc: new Date().toISOString(),
      ...(applicability ? {
        compatLevel: (applicability.level === 'review' ? 'review' : 'allowed') as 'allowed' | 'review',
        ...(applicability.level === 'review' ? {
          compatAcknowledgedUtc: new Date().toISOString(),
          compatSignature: comboApplicationSignature(applicability)
        } : {})
      } : {}),
      sensorDevice: deepClone(device),
      shortCode
    };
    return { ok: true, binding: finalizeBinding(binding) };
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : String(error) };
  }
}

export interface BuildBindingFromMappingOptions {
  preserveSensor?: SensorDevice;
  base?: Binding | null;
  sensorRecord?: { id: string; device: SensorDevice };
  revisionId?: string;
  comboId?: string;
  wiringSource?: string;
  wiringPresetId?: string;
  mappingId?: string;
}

export function buildBindingFromMapping(base: Binding | null, mapping: WiringMapping, options: BuildBindingFromMappingOptions = {}): BuildBindingResult {
  const device = options.preserveSensor ?? options.sensorRecord?.device ?? base?.sensorDevice ?? null;
  if (!device) return { ok: false, error: 'No sample is bound or selected for this mapping.' };
  if (!mappingComplete(mapping)) return { ok: false, error: 'wiring map is incomplete: every sample row and column must be mapped' };
  if (device.array_rows !== mapping.sensorRows || device.array_cols !== mapping.sensorCols) {
    return { ok: false, error: 'sample archive ' + device.array_rows + '×' + device.array_cols + ' does not match mapping ' + mapping.sensorRows + '×' + mapping.sensorCols };
  }
  const sameBase = Boolean(base && (options.sensorRecord ? base.sensorId === options.sensorRecord.id : true));
  const b = sameBase ? base : null;
  const requestedRevision = options.revisionId ?? b?.revisionId;
  const chosenRev = chooseRevision(device, requestedRevision);
  const requestedComboId = options.comboId !== undefined ? options.comboId : (b?.comboId ?? '');
  const combo = requestedComboId ? device.combos.find((c) => c.combo_id === requestedComboId) ?? null : null;
  const binding: Binding = {
    sensorId: options.sensorRecord?.id ?? b?.sensorId ?? device.device_id,
    sensorName: b?.sensorName ?? device.name,
    revisionId: chosenRev?.revision_id ?? '',
    revisionLabel: revisionLabel(chosenRev),
    comboId: combo?.combo_id ?? '',
    comboName: combo?.name ?? '',
    sensorRows: mapping.sensorRows,
    sensorCols: mapping.sensorCols,
    boardRows: mapping.boardRows,
    boardCols: mapping.boardCols,
    rowToSensor: [...mapping.row_to_sensor],
    colToSensor: [...mapping.col_to_sensor],
    curveBasis: combo?.curve_basis ?? chosenRev?.resistance_basis ?? 'legacy_unspecified',
    method: chosenRev?.method ?? '',
    unitR: chosenRev?.unit_r ?? 'Ω',
    unitP: chosenRev?.unit_p ?? 'kPa',
    wiringSource: options.wiringSource ?? 'manual',
    wiringPresetId: options.wiringPresetId ?? b?.wiringPresetId ?? '',
    mappingId: options.mappingId ?? mapping.mappingId ?? b?.mappingId ?? 'manual',
    mappingVersion: mapping.mappingVersion ?? 1,
    wiringConfirmedUtc: new Date().toISOString(),
    sensorDevice: deepClone(device),
    shortCode: device.short_code || b?.shortCode || ''
  };
  return { ok: true, binding: finalizeBinding(binding) };
}

/** Convert a Binding back to a WiringMapping for presets/CSV/wiring editor. */
export function bindingToWiringMapping(binding: Binding): WiringMapping {
  try {
    return buildMapping({
      boardRows: binding.boardRows,
      boardCols: binding.boardCols,
      row_to_sensor: binding.rowToSensor,
      col_to_sensor: binding.colToSensor,
      sensorRows: binding.sensorRows,
      sensorCols: binding.sensorCols,
      boardId: binding.sensorId,
      mappingId: binding.mappingId ?? 'manual',
      mappingVersion: binding.mappingVersion ?? 1
    });
  } catch {
    return buildMapping({
      boardRows: binding.boardRows,
      boardCols: binding.boardCols,
      row_to_sensor: binding.rowToSensor.map((v) => (v === null ? null : Math.min(binding.sensorRows, Math.max(1, v)))),
      col_to_sensor: binding.colToSensor.map((v) => (v === null ? null : Math.min(binding.sensorCols, Math.max(1, v)))),
      sensorRows: binding.sensorRows,
      sensorCols: binding.sensorCols,
      boardId: binding.sensorId,
      mappingId: binding.mappingId ?? 'manual',
      mappingVersion: binding.mappingVersion ?? 1
    });
  }
}

export function bindingKey(binding: Binding | null | undefined): string {
  if (!binding) return 'none';
  return [binding.sensorId, binding.revisionId, binding.comboId, binding.boardRows, binding.boardCols, binding.sensorRows, binding.sensorCols, binding.rowToSensor.join(','), binding.colToSensor.join(',')].join('|');
}

export function validateBindingForBoard(binding: Binding, boardRows: number, boardCols: number): { ok: boolean; reason?: string } {
  if (!binding) return { ok: true };
  if (binding.boardRows !== boardRows || binding.boardCols !== boardCols) return { ok: false, reason: 'mapping dimensions do not match board' };
  if (binding.rowToSensor.length !== boardRows || binding.colToSensor.length !== boardCols) return { ok: false, reason: 'mapping line count does not match board' };
  if (!binding.sensorDevice || binding.sensorRows !== binding.sensorDevice.array_rows || binding.sensorCols !== binding.sensorDevice.array_cols) return { ok: false, reason: 'mapping sensor dimensions do not match sample' };
  if (!isMappingCompleteFromArrays(binding.rowToSensor, binding.colToSensor, binding.sensorRows, binding.sensorCols)) return { ok: false, reason: 'mapping is incomplete (unmapped sample row/column)' };
  if (binding.revisionId && !binding.sensorDevice.revisions.some((r) => r.revision_id === binding.revisionId)) return { ok: false, reason: 'sample revision is missing from the frozen archive' };
  if (binding.comboId && !binding.sensorDevice.combos.some((c) => c.combo_id === binding.comboId)) return { ok: false, reason: 'wiring combo is missing from the frozen archive' };
  if (binding.mappingFingerprint && binding.mappingFingerprint !== bindingFingerprint(binding)) return { ok: false, reason: 'binding fingerprint mismatch' };
  return { ok: true };
}

export interface LibraryValidationResult {
  ok: boolean;
  code?: 'sample_missing' | 'sample_geometry' | 'revision_missing' | 'revision_changed' | 'combo_missing' | 'combo_changed' | 'mapping_invalid' | 'fingerprint_mismatch'
    | 'compat_blocked' | 'compat_review' | 'wiring_unconfirmed';
  reason?: string;
}

/** Validate a frozen binding against the current library record (used for fixed restore and reconnect keep). */
export function validateBindingAgainstLibrary(binding: Binding | null | undefined, record: { id: string; device: SensorDevice } | null | undefined, boardRows: number, boardCols: number, options: { board?: BoardCompatContext } = {}): LibraryValidationResult {
  if (!binding) return { ok: false, code: 'mapping_invalid', reason: 'no binding' };
  const boardCheck = validateBindingForBoard(binding, boardRows, boardCols);
  if (!boardCheck.ok) return { ok: false, code: 'mapping_invalid', reason: boardCheck.reason };
  if (!record) return { ok: false, code: 'sample_missing', reason: 'sample is no longer in the library' };
  const dev = record.device;
  if (record.id !== binding.sensorId) return { ok: false, code: 'sample_missing', reason: 'sample id mismatch' };
  if (dev.array_rows !== binding.sensorRows || dev.array_cols !== binding.sensorCols) return { ok: false, code: 'sample_geometry', reason: 'sample geometry changed' };
  if (binding.revisionId) {
    const rev = dev.revisions.find((r) => r.revision_id === binding.revisionId);
    if (!rev) return { ok: false, code: 'revision_missing', reason: 'revision ' + binding.revisionId + ' is missing from the current sample' };
    if (binding.revisionFingerprint && revisionFingerprint(rev) !== binding.revisionFingerprint) return { ok: false, code: 'revision_changed', reason: 'revision content changed' };
  }
  let libraryCombo: SensorCombo | undefined;
  if (binding.comboId) {
    libraryCombo = dev.combos.find((c) => c.combo_id === binding.comboId);
    if (!libraryCombo) return { ok: false, code: 'combo_missing', reason: 'wiring combo ' + binding.comboId + ' is missing from the current sample' };
    if (binding.comboFingerprint && comboFingerprint(libraryCombo) !== binding.comboFingerprint) return { ok: false, code: 'combo_changed', reason: 'wiring combo content changed' };
  }
  if (binding.mappingFingerprint && binding.mappingFingerprint !== bindingFingerprint(binding)) return { ok: false, code: 'fingerprint_mismatch', reason: 'binding fingerprint mismatch' };
  if (options.board && binding.comboId) {
    // Round 5: evaluate BOTH the frozen binding snapshot and the current library combo/revision against the board.
    // A library-side revision compat change does not alter revisionFingerprint/comboFingerprint, so relying on the
    // frozen snapshot alone would let a now-blocked combo auto-restore as fixed or be re-applied via reconnect Keep.
    // Any stricter current restriction wins; a review acknowledgement only covers the exact acknowledged signature.
    const apps: ComboApplicability[] = [];
    const frozenApp = evaluateBindingCombo(binding.sensorDevice, binding.comboId, options.board);
    if (frozenApp) apps.push(frozenApp);
    if (libraryCombo) apps.push(evaluateComboApplicability(dev, libraryCombo, options.board));
    const blockedApps = apps.filter((a) => a.blocked);
    if (blockedApps.length) {
      const codes = Array.from(new Set(blockedApps.flatMap((a) => a.issues.filter((i) => i.severity === 'block').map((i) => i.code))));
      return { ok: false, code: 'compat_blocked', reason: 'wiring combo is blocked for this board (' + codes.join(', ') + ')' };
    }
    if (apps.some((a) => a.unconfirmedSwipe)) {
      return { ok: false, code: 'wiring_unconfirmed', reason: 'wiring draft has not been explicitly confirmed' };
    }
    const reviewApps = apps.filter((a) => a.level === 'review');
    const unacknowledged = reviewApps.filter((a) => !bindingReviewAcknowledged(binding, a));
    if (unacknowledged.length) {
      const codes = Array.from(new Set(unacknowledged.flatMap((a) => a.issues.filter((i) => i.severity === 'review').map((i) => i.code))));
      return { ok: false, code: 'compat_review', reason: 'wiring combo requires review (' + codes.join(', ') + ')' };
    }
  }
  return { ok: true };
}

/** Round 4: applicability of the combo frozen inside a binding; null for manual/raw bindings without a declared combo. */
export function bindingCompatibility(binding: Binding | null | undefined, board: BoardCompatContext): ComboApplicability | null {
  if (!binding || !binding.comboId) return null;
  return evaluateBindingCombo(binding.sensorDevice, binding.comboId, board);
}

/** True when this exact review-level applicability result was explicitly acknowledged on the binding. */
export function bindingReviewAcknowledged(binding: Binding | null | undefined, app: ComboApplicability): boolean {
  return Boolean(binding && binding.compatLevel === 'review' && binding.compatAcknowledgedUtc && binding.compatSignature === comboApplicationSignature(app));
}

/** Patch the combo snapshot of a local sensor device with a new mapping; returns a re-validated device copy. */
export function updateDeviceComboSnapshot(device: SensorDevice, comboId: string, mapping: WiringMapping, boardLabel: string): SensorDevice {
  const raw = deepClone(exportDevice(device).device) as Record<string, unknown>;
  const combos = Array.isArray(raw['combos']) ? (raw['combos'] as Array<Record<string, unknown>>) : [];
  const combo = combos.find((c) => c['combo_id'] === comboId);
  if (!combo) throw new Error('wiring combo not found');
  const wiring = (combo['wiring'] ?? {}) as Record<string, unknown>;
  let snapshot: Record<string, unknown>;
  const existing = wiring['snapshot'];
  if (existing && typeof existing === 'object') {
    snapshot = deepClone(existing) as Record<string, unknown>;
  } else {
    try {
      const parsed = parseWiringSnapshotDocument(existing as Record<string, unknown>);
      snapshot = deepClone(parsed.raw ?? parsed) as Record<string, unknown>;
    } catch {
      snapshot = {};
    }
  }
  snapshot['board_rows'] = mapping.boardRows;
  snapshot['board_cols'] = mapping.boardCols;
  snapshot['sensor_rows'] = mapping.sensorRows;
  snapshot['sensor_cols'] = mapping.sensorCols;
  snapshot['row_to_sensor'] = [...mapping.row_to_sensor];
  snapshot['col_to_sensor'] = [...mapping.col_to_sensor];
  snapshot['axis_swap'] = false;
  snapshot['sensor_row_to_board'] = [...mapping.sensor_row_to_board];
  snapshot['sensor_col_to_board'] = [...mapping.sensor_col_to_board];
  snapshot['sensor_row_to_board0'] = [...mapping.sensor_row_to_board0];
  snapshot['sensor_col_to_board0'] = [...mapping.sensor_col_to_board0];
  snapshot['unused_board_rows'] = mapping.unused_board_rows.map((x) => x);
  snapshot['unused_board_cols'] = mapping.unused_board_cols.map((x) => x);
  snapshot['mapping_id'] = mapping.mappingId || String(snapshot['mapping_id'] ?? 'manual');
  snapshot['mapping_version'] = mapping.mappingVersion ?? 1;
  snapshot['name'] = String(snapshot['name'] ?? combo['name'] ?? '');
  snapshot['board_label'] = boardLabel;
  snapshot['modified_utc'] = new Date().toISOString();
  wiring['snapshot'] = snapshot;
  wiring['source'] = 'manual';
  wiring['confirmed'] = true;
  combo['wiring'] = wiring;
  combo['updated_utc'] = new Date().toISOString();
  raw['combos'] = combos;
  raw['updated_utc'] = new Date().toISOString();
  const parsed = parseDeviceDocument(raw);
  return parsed.device;
}

/**
 * Round 4: persist the user's explicit confirmation of an unconfirmed swipe wiring draft into the device
 * (wiring.confirmed=true, verified_utc/updated_utc=now). Keeps source='swipe' as honest provenance so the UI can
 * show "swipe draft · confirmed". Returns the same device when nothing needed confirmation.
 */
export function confirmSwipeComboWiring(device: SensorDevice, comboId: string): SensorDevice {
  const raw = deepClone(exportDevice(device).device) as Record<string, unknown>;
  const combos = Array.isArray(raw['combos']) ? raw['combos'] as Array<Record<string, unknown>> : [];
  const combo = combos.find((c) => c['combo_id'] === comboId);
  if (!combo) throw new Error('wiring combo not found');
  const wiring = (combo['wiring'] ?? {}) as Record<string, unknown>;
  if (wiring['source'] !== 'swipe' || wiring['confirmed'] === true) return device;
  const now = new Date().toISOString();
  wiring['confirmed'] = true;
  wiring['verified_utc'] = now;
  combo['wiring'] = wiring;
  combo['updated_utc'] = now;
  raw['combos'] = combos;
  raw['updated_utc'] = now;
  return parseDeviceDocument(raw).device;
}
