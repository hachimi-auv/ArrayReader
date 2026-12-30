// Wiring preset / snapshot interchange (optional, paired with mapping.ts).
// ZH: 接线预设与快照互通（与 mapping.ts 配套）：
//     - 预设 schema=arrayreader.wiring.preset.v1；快照 schema=arrayreader.wiring.snapshot.v1；
//     - 内部草稿（draft）、导出元数据（export）、CSV（csv）是不同文档，绝不混作预设；
//     - 预设与快照都做完整映射校验（双射、范围、尺寸、逆表/未接清单一致），保留未知字段与板卡脚位事实；
//     - 导出保持桌面 WiringPreset/WiringMap 的字段语义，未知字段原样保留。

import { WiringPresetError, MappingValidationError, type ErrorIssue } from './errors';
import { resolveNow, type CoreOptions } from './ids';
import { assertJsonValue, cloneJsonStrict, utf8ByteLength } from './json';
import {
  buildMapping,
  type MappingInput,
  type WiringMapping,
} from './mapping';
import {
  MAX_NOTES_LENGTH,
  MAX_PRESET_BYTES,
  MAX_WIRING_LINES,
  isPlainObject,
  type FrameDirection,
  type JsonObject,
  type JsonValue,
} from './types';

export const WIRING_PRESET_SCHEMA = 'arrayreader.wiring.preset.v1';
export const WIRING_SNAPSHOT_SCHEMA = 'arrayreader.wiring.snapshot.v1';
export const WIRING_DRAFT_SCHEMA = 'arrayreader.wiring.draft.v1';
export const WIRING_CSV_SCHEMA = 'arrayreader.wiring.csv.v1';
export const WIRING_EXPORT_SCHEMA = 'arrayreader.wiring.export.v1';
export const WIRING_MAX_TAGS = 24;
export const WIRING_MAX_TAG_LEN = 40;
export const WIRING_MAX_NAME_LEN = 120;
export const WIRING_MAX_NOTE_LEN = 4000;
export const WIRING_MAX_WIRE_NAME_LEN = 64;

export type WiringDocumentKind = 'preset' | 'snapshot' | 'draft' | 'export' | 'csv' | 'unknown';

/** ZH: 按 schema 区分文档类型；不把草稿/导出/CSV 当成预设。 EN: Distinguish document kinds by schema; never treats draft/export/CSV as a preset. */
export function detectWiringDocumentKind(raw: unknown): WiringDocumentKind {
  if (!isPlainObject(raw)) return 'unknown';
  const schema = raw['schema'];
  if (schema === WIRING_PRESET_SCHEMA) return 'preset';
  if (schema === WIRING_SNAPSHOT_SCHEMA) return 'snapshot';
  if (schema === WIRING_DRAFT_SCHEMA) return 'draft';
  if (schema === WIRING_EXPORT_SCHEMA) return 'export';
  if (schema === WIRING_CSV_SCHEMA) return 'csv';
  return 'unknown';
}

function fail(code: string, message: string, issues: ErrorIssue[] = []): never {
  throw new WiringPresetError(code, message, issues);
}

function cleanStr(value: unknown, maxLen: number, field: string, allowEmpty = true): string {
  if (value === null || value === undefined) {
    if (allowEmpty) return '';
    fail('preset_corrupt', field + ' is required');
  }
  if (typeof value !== 'string') fail('preset_corrupt', field + ' must be a string');
  const text = value.trim();
  if (!text && !allowEmpty) fail('preset_corrupt', field + ' is required');
  if (Array.from(text).length > maxLen) fail('preset_corrupt', field + ' exceeds ' + maxLen + ' characters');
  return text;
}

function cleanTags(value: unknown): string[] {
  if (value === null || value === undefined) return [];
  if (!Array.isArray(value)) fail('preset_corrupt', 'tags must be an array');
  const out: string[] = [];
  for (const item of value) {
    if (typeof item !== 'string') fail('preset_corrupt', 'tags must contain strings');
    const text = item.trim();
    if (!text) continue;
    if (Array.from(text).length > WIRING_MAX_TAG_LEN) fail('preset_corrupt', 'tag too long');
    if (!out.includes(text)) out.push(text);
  }
  if (out.length > WIRING_MAX_TAGS) fail('preset_corrupt', 'too many tags');
  return out;
}

function cleanVersion(value: unknown): number {
  if (value === null || value === undefined || value === '') return 1;
  if (typeof value === 'boolean') fail('preset_corrupt', 'version must be an integer');
  if (typeof value === 'number' && Number.isFinite(value)) return Math.max(1, Math.trunc(value));
  if (typeof value === 'string' && /^[+-]?\d+$/.test(value.trim())) return Math.max(1, Number.parseInt(value.trim(), 10));
  return 1;
}

function intOrNull(value: unknown, field: string): number | null {
  if (value === null || value === undefined) return null;
  if (typeof value !== 'number' || !Number.isInteger(value)) fail('preset_corrupt', field + ' must be an integer or null');
  return value;
}

function stringList(value: unknown, field: string): string[] {
  if (value === null || value === undefined) return [];
  if (!Array.isArray(value)) fail('preset_corrupt', field + ' must be an array');
  return value.map((v) => String(v));
}

interface Pose { rotation: 0 | 90 | 180 | 270; mirror: boolean }

function cleanPose(value: unknown): Pose {
  if (value === null || value === undefined) return { rotation: 0, mirror: false };
  if (typeof value === 'number' || typeof value === 'string') {
    const rot = Number(value);
    if (!Number.isInteger(rot) || ![0, 90, 180, 270].includes(((rot % 360) + 360) % 360)) fail('preset_corrupt', 'invalid pose rotation');
    return { rotation: (((rot % 360) + 360) % 360) as Pose['rotation'], mirror: false };
  }
  if (!isPlainObject(value)) fail('preset_corrupt', 'invalid pose');
  const rotRaw = value['rotation'] ?? value['rotate'] ?? 0;
  const rot = Number(rotRaw ?? 0);
  if (!Number.isFinite(rot) || ![0, 90, 180, 270].includes(((Math.trunc(rot) % 360) + 360) % 360)) fail('preset_corrupt', 'invalid pose rotation');
  return { rotation: (((Math.trunc(rot) % 360) + 360) % 360) as Pose['rotation'], mirror: Boolean(value['mirror'] ?? value['mirrored'] ?? false) };
}

export interface SnapshotMeta {
  mapping_id?: string;
  mapping_version?: number;
  name?: string;
  tags?: string[];
  notes?: string;
  created_utc?: string;
  modified_utc?: string;
  frozen_utc?: string;
  source?: string;
  record_source?: string;
  board_label?: string;
  board_model?: number | null;
  board_revision?: string | null;
  interfaces?: string[];
  profile_rev?: number | null;
  map_id?: number | null;
  board_rows?: number;
  board_cols?: number;
  boardId?: string;
  profileId?: string | null;
  pose?: unknown;
  row_wire_names?: string[];
  col_wire_names?: string[];
  recommendation?: JsonObject;
  qualified_revisions?: string[];
  pin_source?: string;
  channel_source?: string;
  qualifiedRevisions?: string[];
  boardFacts?: JsonObject;
  board_facts?: JsonObject;
}

export interface ParsedWiringSnapshot {
  schema: typeof WIRING_SNAPSHOT_SCHEMA;
  mapping: WiringMapping;
  raw: JsonObject;
  mapping_id: string;
  mapping_version: number;
  name: string;
  tags: string[];
  notes: string;
  created_utc: string;
  modified_utc: string;
  frozen_utc: string;
  board_id: string;
  board_label: string;
  board_rows: number;
  board_cols: number;
  board_model: number | null;
  board_revision: string | null;
  interfaces: string[];
  profile_id: string | null;
  profile_rev: number | null;
  map_id: number | null;
  pin_source: string;
  channel_source: string;
  pose: Pose;
  qualified_revisions: string[];
}

export interface ParsedWiringPreset {
  schema: typeof WIRING_PRESET_SCHEMA;
  id: string;
  version: number;
  name: string;
  tags: string[];
  notes: string;
  created_utc: string;
  modified_utc: string;
  compat: JsonObject;
  recommendation: JsonObject;
  mapping: ParsedWiringSnapshot;
  raw: JsonObject;
}

function asObj(value: unknown): JsonObject {
  if (value === null || value === undefined) return {};
  if (!isPlainObject(value)) fail('preset_corrupt', 'expected an object');
  return cloneJsonStrict(value, 'document') as JsonObject;
}

function firstPresent(raw: Record<string, unknown>, keys: string[]): unknown {
  for (const k of keys) {
    if (raw[k] !== undefined && raw[k] !== null) return raw[k];
  }
  return undefined;
}

/**
 * ZH: 解析并校验自包含接线快照（schema=arrayreader.wiring.snapshot.v1）；拒绝草稿/导出/预设误传。
 * EN: Parse and validate a self-contained wiring snapshot; rejects draft/export/preset documents passed by mistake.
 */
export function parseWiringSnapshotDocument(rawInput: unknown): ParsedWiringSnapshot {
  if (!isPlainObject(rawInput)) fail('snapshot_invalid', 'Wiring snapshot must be an object');
  const kind = detectWiringDocumentKind(rawInput);
  if (kind !== 'snapshot') {
    fail('snapshot_schema_unsupported', 'Expected ' + WIRING_SNAPSHOT_SCHEMA + ', got ' + String(rawInput['schema']));
  }
  assertJsonValue(rawInput, 'snapshot');
  const raw = cloneJsonStrict(rawInput, 'snapshot') as JsonObject;
  if (raw['mapping_complete'] === false) fail('snapshot_invalid', 'Snapshot mapping is marked incomplete');
  const coordinateBase = raw['coordinate_base'];
  if (coordinateBase !== undefined && coordinateBase !== null && coordinateBase !== 1) {
    fail('snapshot_invalid', 'Snapshot coordinate_base must be 1, got ' + String(coordinateBase));
  }
  const coordinateSystem = raw['coordinate_system'];
  if (coordinateSystem !== undefined && coordinateSystem !== null && coordinateSystem !== 'sensor') {
    fail('snapshot_invalid', 'Snapshot coordinate_system must be sensor, got ' + String(coordinateSystem));
  }
  const boardObj = isPlainObject(raw['board']) ? (raw['board'] as Record<string, unknown>) : {};
  const boardRowsRaw = firstPresent(raw, ['board_rows']) ?? boardObj['rows'];
  const boardColsRaw = firstPresent(raw, ['board_cols']) ?? boardObj['cols'];
  if (typeof boardRowsRaw !== 'number' || !Number.isInteger(boardRowsRaw) || boardRowsRaw < 1 || boardRowsRaw > MAX_WIRING_LINES) {
    fail('snapshot_invalid', 'Snapshot lacks valid board_rows');
  }
  if (typeof boardColsRaw !== 'number' || !Number.isInteger(boardColsRaw) || boardColsRaw < 1 || boardColsRaw > MAX_WIRING_LINES) {
    fail('snapshot_invalid', 'Snapshot lacks valid board_cols');
  }
  const boardRows = boardRowsRaw as number;
  const boardCols = boardColsRaw as number;
  const rowRaw = raw['row_to_sensor'];
  const colRaw = raw['col_to_sensor'];
  let rowToSensor: Array<number | null>;
  let colToSensor: Array<number | null>;
  if (Array.isArray(rowRaw) && Array.isArray(colRaw)) {
    rowToSensor = rowRaw.map((v) => (v === null ? null : (typeof v === 'number' && Number.isInteger(v) ? v : (v as number))));
    colToSensor = colRaw.map((v) => (v === null ? null : (typeof v === 'number' && Number.isInteger(v) ? v : (v as number))));
  } else if (Array.isArray(raw['row_to_sensor0']) && Array.isArray(raw['col_to_sensor0'])) {
    rowToSensor = (raw['row_to_sensor0'] as unknown[]).map((v) => (v === null ? null : Number(v) + 1));
    colToSensor = (raw['col_to_sensor0'] as unknown[]).map((v) => (v === null ? null : Number(v) + 1));
  } else {
    fail('snapshot_invalid', 'Snapshot lacks row_to_sensor/col_to_sensor');
  }
  const axisSwap = raw['axis_swap'] === true;
  const sensorRowsRaw = raw['sensor_rows'];
  const sensorColsRaw = raw['sensor_cols'];
  const mappingInput: MappingInput = {
    boardRows,
    boardCols,
    row_to_sensor: rowToSensor,
    col_to_sensor: colToSensor,
    axisSwap,
    sensorRows: typeof sensorRowsRaw === 'number' ? sensorRowsRaw : null,
    sensorCols: typeof sensorColsRaw === 'number' ? sensorColsRaw : null,
    boardId: String(raw['board_id'] ?? boardObj['board_id'] ?? ''),
    profileId: raw['profile_id'] !== undefined ? (raw['profile_id'] === null ? null : String(raw['profile_id'])) : (boardObj['profile_id'] !== undefined ? (boardObj['profile_id'] === null ? null : String(boardObj['profile_id'])) : null),
    mappingId: String(raw['mapping_id'] ?? ''),
    mappingVersion: cleanVersion(raw['mapping_version'] ?? raw['version'] ?? 1),
  };
  let mapping: WiringMapping;
  try {
    mapping = buildMapping(mappingInput);
  } catch (exc) {
    if (exc instanceof MappingValidationError) fail('snapshot_invalid', 'Snapshot mapping is invalid: ' + exc.message, exc.issues);
    throw exc;
  }
  // Cross-check 0-based and inverse/unused lists when present. | ZH: 交叉校验 0 基数组、逆表与未接清单。
  const sameNullable = (a: Array<number | null>, b: Array<number | null>): boolean => a.length === b.length && a.every((v, i) => v === b[i]);
  const sameNums = (a: number[], b: number[]): boolean => a.length === b.length && a.every((v, i) => v === b[i]);
  if (raw['row_to_sensor0'] !== undefined && raw['row_to_sensor0'] !== null) {
    if (!Array.isArray(raw['row_to_sensor0']) || !sameNullable(raw['row_to_sensor0'] as Array<number | null>, mapping.row_to_sensor0)) fail('snapshot_invalid', 'row_to_sensor0 conflicts with row_to_sensor');
  }
  if (raw['col_to_sensor0'] !== undefined && raw['col_to_sensor0'] !== null) {
    if (!Array.isArray(raw['col_to_sensor0']) || !sameNullable(raw['col_to_sensor0'] as Array<number | null>, mapping.col_to_sensor0)) fail('snapshot_invalid', 'col_to_sensor0 conflicts with col_to_sensor');
  }
  for (const [key, expected] of [
    ['sensor_row_to_board', mapping.sensor_row_to_board],
    ['sensor_col_to_board', mapping.sensor_col_to_board],
    ['sensor_row_to_board0', mapping.sensor_row_to_board0],
    ['sensor_col_to_board0', mapping.sensor_col_to_board0],
  ] as const) {
    if (raw[key] !== undefined && raw[key] !== null) {
      if (!Array.isArray(raw[key]) || !sameNums(raw[key] as number[], expected as number[])) fail('snapshot_invalid', key + ' conflicts with mapping');
    }
  }
  for (const [key, expected] of [
    ['unused_rows0', mapping.unusedRows],
    ['unused_cols0', mapping.unusedCols],
    ['unused_board_rows', mapping.unused_board_rows],
    ['unused_board_cols', mapping.unused_board_cols],
  ] as const) {
    if (raw[key] !== undefined && raw[key] !== null) {
      if (!Array.isArray(raw[key]) || !sameNums(raw[key] as number[], expected as number[])) fail('snapshot_invalid', key + ' conflicts with mapping');
    }
  }
  const pose = cleanPose(raw['pose']);
  // Check declared display dimensions when present. | ZH: 校验显示尺寸（如提供）。
  const dispRows = raw['display_rows'];
  const dispCols = raw['display_cols'];
  const expDispRows = pose.rotation === 90 || pose.rotation === 270 ? mapping.sensorCols : mapping.sensorRows;
  const expDispCols = pose.rotation === 90 || pose.rotation === 270 ? mapping.sensorRows : mapping.sensorCols;
  if (dispRows !== undefined && dispRows !== null && dispRows !== expDispRows) fail('snapshot_invalid', 'display_rows conflicts with pose/sensor size');
  if (dispCols !== undefined && dispCols !== null && dispCols !== expDispCols) fail('snapshot_invalid', 'display_cols conflicts with pose/sensor size');
  const mappingId = String(raw['mapping_id'] ?? raw['id'] ?? '');
  const mappingVersion = cleanVersion(raw['mapping_version'] ?? raw['version'] ?? 1);
  const created = cleanStr(firstPresent(raw, ['created_utc']) ?? '', 40, 'created_utc');
  const modified = cleanStr(firstPresent(raw, ['modified_utc', 'frozen_utc']) ?? '', 40, 'modified_utc');
  const frozen = cleanStr(raw['frozen_utc'] ?? '', 40, 'frozen_utc');
  return {
    schema: WIRING_SNAPSHOT_SCHEMA,
    mapping,
    raw,
    mapping_id: mappingId,
    mapping_version: mappingVersion,
    name: cleanStr(raw['name'] ?? '', WIRING_MAX_NAME_LEN, 'name'),
    tags: cleanTags(raw['tags']),
    notes: cleanStr(raw['notes'] ?? '', WIRING_MAX_NOTE_LEN, 'notes'),
    created_utc: created,
    modified_utc: modified,
    frozen_utc: frozen,
    board_id: mapping.boardId,
    board_label: cleanStr(firstPresent(raw, ['board_label']) ?? boardObj['label'] ?? '', 200, 'board_label'),
    board_rows: boardRows,
    board_cols: boardCols,
    board_model: intOrNull(firstPresent(raw, ['board_model']) ?? boardObj['model'], 'board_model'),
    board_revision: raw['board_revision'] === null || raw['board_revision'] === undefined ? null : String(raw['board_revision']),
    interfaces: stringList(firstPresent(raw, ['interfaces']) ?? boardObj['interfaces'], 'interfaces'),
    profile_id: mapping.profileId,
    profile_rev: intOrNull(firstPresent(raw, ['profile_rev']) ?? boardObj['profile_rev'], 'profile_rev'),
    map_id: intOrNull(firstPresent(raw, ['map_id']) ?? boardObj['map_id'], 'map_id'),
    pin_source: String(raw['pin_source'] ?? 'logical'),
    channel_source: String(raw['channel_source'] ?? 'board_logical'),
    pose,
    qualified_revisions: stringList(firstPresent(raw, ['qualified_revisions']) ?? raw['qualified_revisions'], 'qualified_revisions'),
  };
}

function defaultConnector(role: 'row' | 'col'): JsonObject {
  return {
    name: 'P',
    role,
    pins: [],
    p_ports: [],
    pin_known: false,
    p_known: false,
    qualified_revisions: [],
    source: '',
  };
}

/**
 * ZH: 由已校验映射构造完整桌面风格快照（供网页新建预设/换片快照导出；保留可选元数据与脚位事实）。
 * EN: Build a complete desktop-style snapshot from a validated mapping (for web-created presets/snapshots).
 */
export function snapshotFromMapping(mapping: WiringMapping, meta: SnapshotMeta = {}): JsonObject {
  const now = String(meta.frozen_utc ?? '');
  const boardId = meta.boardId ?? mapping.boardId ?? 'custom';
  const profileId = meta.profileId !== undefined ? meta.profileId : mapping.profileId;
  const pose = cleanPose(meta.pose);
  const dispRows = pose.rotation === 90 || pose.rotation === 270 ? mapping.sensorCols : mapping.sensorRows;
  const dispCols = pose.rotation === 90 || pose.rotation === 270 ? mapping.sensorRows : mapping.sensorCols;
  const pinSource = meta.pin_source ?? 'logical';
  const channelSource = meta.channel_source ?? 'board_logical';
  const boardModel = meta.board_model ?? null;
  const boardRevision = meta.board_revision ?? null;
  const interfaces = meta.interfaces ?? [];
  const qualified = meta.qualified_revisions ?? meta.qualifiedRevisions ?? [];
  const boardFacts = meta.boardFacts ?? meta.board_facts ?? {
    board_id: boardId,
    label: meta.board_label ?? 'Custom',
    model: boardModel,
    rows: mapping.boardRows,
    cols: mapping.boardCols,
    revision: boardRevision,
    interfaces,
    map_id: meta.map_id ?? 1,
    profile_id: profileId,
    profile_rev: meta.profile_rev ?? null,
    pin_source: pinSource,
    qualified_revisions: qualified,
    bidirectional: false,
    can_apply_roles: false,
  };
  const rowConn = defaultConnector('row');
  const colConn = defaultConnector('col');
  const rowWireNames = meta.row_wire_names ?? new Array<string>(mapping.boardRows).fill('');
  const colWireNames = meta.col_wire_names ?? new Array<string>(mapping.boardCols).fill('');
  const channels: JsonValue[] = [];
  for (const group of ['row', 'col'] as const) {
    const dim = group === 'row' ? mapping.boardRows : mapping.boardCols;
    const targets = group === 'row' ? mapping.row_to_sensor : mapping.col_to_sensor;
    const names = group === 'row' ? rowWireNames : colWireNames;
    for (let i = 0; i < dim; i++) {
      const target = targets[i] ?? null;
      channels.push({
        group,
        board: i + 1,
        target,
        state: target === null ? 'unused' : 'mapped',
        channel: (group === 'row' ? 'R' : 'C') + String(i + 1),
        wire_name: names[i] ?? '',
      });
    }
  }
  const snap: JsonObject = {
    schema: WIRING_SNAPSHOT_SCHEMA,
    kind: 'wiring_snapshot',
    mapping_id: meta.mapping_id ?? mapping.mappingId,
    mapping_version: meta.mapping_version ?? mapping.mappingVersion ?? 1,
    version: meta.mapping_version ?? mapping.mappingVersion ?? 1,
    name: meta.name ?? '',
    tags: meta.tags ?? [],
    notes: meta.notes ?? '',
    source: meta.source ?? 'manual',
    record_source: meta.record_source ?? '',
    created_utc: meta.created_utc ?? now,
    modified_utc: meta.modified_utc ?? now,
    frozen_utc: now,
    board_id: boardId,
    board_label: meta.board_label ?? 'Custom',
    board_model: boardModel,
    board_rows: mapping.boardRows,
    board_cols: mapping.boardCols,
    board_revision: boardRevision,
    interfaces,
    profile_id: profileId,
    profile_rev: meta.profile_rev ?? null,
    map_id: meta.map_id ?? 1,
    board: boardFacts,
    pin_facts: { board_id: boardId, row_connector: rowConn, col_connector: colConn, qualified_revisions: qualified, pin_source: pinSource },
    row_connector: rowConn,
    col_connector: colConn,
    qualified_revisions: qualified,
    pin_source: pinSource,
    channel_source: channelSource,
    coordinate_base: 1,
    coordinate_system: 'sensor',
    board_coordinate_system: 'board_raw',
    sensor_rows: mapping.sensorRows,
    sensor_cols: mapping.sensorCols,
    sensor_size: [mapping.sensorRows, mapping.sensorCols],
    board_size: [mapping.boardRows, mapping.boardCols],
    axis_swap: mapping.axisSwap,
    pose: { rotation: pose.rotation, mirror: pose.mirror },
    display_rows: dispRows,
    display_cols: dispCols,
    row_to_sensor: [...mapping.row_to_sensor],
    col_to_sensor: [...mapping.col_to_sensor],
    row_to_sensor0: [...mapping.row_to_sensor0],
    col_to_sensor0: [...mapping.col_to_sensor0],
    sensor_row_to_board: [...mapping.sensor_row_to_board],
    sensor_col_to_board: [...mapping.sensor_col_to_board],
    sensor_row_to_board0: [...mapping.sensor_row_to_board0],
    sensor_col_to_board0: [...mapping.sensor_col_to_board0],
    unused_rows0: [...mapping.unusedRows],
    unused_cols0: [...mapping.unusedCols],
    unused_board_rows: [...mapping.unused_board_rows],
    unused_board_cols: [...mapping.unused_board_cols],
    undetermined_rows0: [],
    undetermined_cols0: [],
    undetermined_board_rows: [],
    undetermined_board_cols: [],
    unused_confirmed: true,
    active_channels_known: true,
    mapping_complete: true,
    row_wire_names: rowWireNames,
    col_wire_names: colWireNames,
    channels,
    recommendation: meta.recommendation ?? {},
    direction_note: 'FWD/REV DATA is already normalized by the protocol; mapping never transposes for REV',
    rotation_does_not_change_export: true,
    absolute_pins_inferred: false,
    unused_note: 'unused board lines are not indexed; they are excluded from logical points, stats, alarms and pressure conversion',
  };
  return snap;
}

function canonicalSnapshotCore(s: ParsedWiringSnapshot): JsonObject {
  return {
    schema: WIRING_SNAPSHOT_SCHEMA,
    kind: 'wiring_snapshot',
    mapping_id: s.mapping_id,
    mapping_version: s.mapping_version,
    version: s.mapping_version,
    name: s.name,
    tags: [...s.tags],
    notes: s.notes,
    created_utc: s.created_utc,
    modified_utc: s.modified_utc,
    frozen_utc: s.frozen_utc,
    board_id: s.board_id,
    board_label: s.board_label,
    board_model: s.board_model,
    board_rows: s.board_rows,
    board_cols: s.board_cols,
    board_revision: s.board_revision,
    interfaces: [...s.interfaces],
    profile_id: s.profile_id,
    profile_rev: s.profile_rev,
    map_id: s.map_id,
    pin_source: s.pin_source,
    channel_source: s.channel_source,
    coordinate_base: 1,
    coordinate_system: 'sensor',
    board_coordinate_system: 'board_raw',
    sensor_rows: s.mapping.sensorRows,
    sensor_cols: s.mapping.sensorCols,
    sensor_size: [s.mapping.sensorRows, s.mapping.sensorCols],
    board_size: [s.mapping.boardRows, s.mapping.boardCols],
    axis_swap: s.mapping.axisSwap,
    pose: { rotation: s.pose.rotation, mirror: s.pose.mirror },
    display_rows: s.pose.rotation === 90 || s.pose.rotation === 270 ? s.mapping.sensorCols : s.mapping.sensorRows,
    display_cols: s.pose.rotation === 90 || s.pose.rotation === 270 ? s.mapping.sensorRows : s.mapping.sensorCols,
    row_to_sensor: [...s.mapping.row_to_sensor],
    col_to_sensor: [...s.mapping.col_to_sensor],
    row_to_sensor0: [...s.mapping.row_to_sensor0],
    col_to_sensor0: [...s.mapping.col_to_sensor0],
    sensor_row_to_board: [...s.mapping.sensor_row_to_board],
    sensor_col_to_board: [...s.mapping.sensor_col_to_board],
    sensor_row_to_board0: [...s.mapping.sensor_row_to_board0],
    sensor_col_to_board0: [...s.mapping.sensor_col_to_board0],
    unused_rows0: [...s.mapping.unusedRows],
    unused_cols0: [...s.mapping.unusedCols],
    unused_board_rows: [...s.mapping.unused_board_rows],
    unused_board_cols: [...s.mapping.unused_board_cols],
    mapping_complete: true,
  };
}

/** ZH: 导出快照对象（保留原始未知字段；规范化核心映射字段）。 EN: Export a snapshot object (unknown fields preserved; core mapping fields canonicalized). */
export function exportWiringSnapshot(snapshot: ParsedWiringSnapshot): JsonObject {
  const out: JsonObject = { ...cloneJsonStrict(snapshot.raw, 'snapshot'), ...canonicalSnapshotCore(snapshot) };
  return out;
}

/** ZH: 导出快照 JSON 文本。 EN: Export snapshot JSON text. */
export function exportWiringSnapshotText(snapshot: ParsedWiringSnapshot): string {
  return JSON.stringify(exportWiringSnapshot(snapshot), null, 2) + '\n';
}

function compatFromSnapshot(s: ParsedWiringSnapshot, raw: JsonObject): JsonObject {
  return {
    board_id: s.board_id,
    board_model: s.board_model,
    board_rows: s.board_rows,
    board_cols: s.board_cols,
    board_revision: s.board_revision,
    interfaces: [...s.interfaces],
    profile_id: s.profile_id,
    profile_rev: s.profile_rev,
    map_id: s.map_id,
    pin_source: s.pin_source,
    channel_source: s.channel_source,
    requires_pin_facts: s.pin_source === 'electrical_pin_order' || s.channel_source === 'electrical_pin',
    sensor_rows: s.mapping.sensorRows,
    sensor_cols: s.mapping.sensorCols,
    unused_board_rows: [...s.mapping.unused_board_rows],
    unused_board_cols: [...s.mapping.unused_board_cols],
  };
}

function cleanRecommendation(value: unknown): JsonObject {
  if (!isPlainObject(value)) return {};
  const rec = value;
  const txt = (v: unknown, maxLen: number): string => {
    if (v === null || v === undefined) return '';
    const t = String(v).trim();
    return Array.from(t).length > maxLen ? t.slice(0, maxLen) : t;
  };
  return {
    sensor_device_id: txt(rec['sensor_device_id'] ?? rec['device_id'], 120),
    sensor_revision: txt(rec['sensor_revision'] ?? rec['revision'], 80),
    sensor_short_id: txt(rec['sensor_short_id'] ?? rec['short_id'], 40),
    note: txt(rec['note'], 400),
  };
}

/**
 * ZH: 解析并校验接线预设（schema=arrayreader.wiring.preset.v1）。必须含完整 mapping 快照；
 *     compat 若声明 board_id/pin_source/channel_source 必须与映射体一致；未知字段保留。
 * EN: Parse and validate a wiring preset (arrayreader.wiring.preset.v1). Must contain a complete mapping snapshot;
 *     declared compat board_id/pin_source/channel_source must match the mapping body; unknown fields preserved.
 */
export function parseWiringPresetDocument(rawInput: unknown, options: CoreOptions = {}): ParsedWiringPreset {
  if (!isPlainObject(rawInput)) fail('preset_corrupt', 'Wiring preset must be an object');
  const kind = detectWiringDocumentKind(rawInput);
  if (kind !== 'preset') {
    fail('preset_schema_unsupported', 'Expected ' + WIRING_PRESET_SCHEMA + ', got ' + String(rawInput['schema']));
  }
  assertJsonValue(rawInput, 'preset');
  const raw = cloneJsonStrict(rawInput, 'preset') as JsonObject;
  const mappingRaw = raw['mapping'];
  if (!isPlainObject(mappingRaw)) fail('preset_corrupt', 'Preset lacks a mapping object');
  if ((mappingRaw as Record<string, unknown>)['schema'] !== WIRING_SNAPSHOT_SCHEMA) {
    fail('preset_corrupt', 'Preset mapping body must use schema ' + WIRING_SNAPSHOT_SCHEMA);
  }
  let snapshot: ParsedWiringSnapshot;
  try {
    snapshot = parseWiringSnapshotDocument(mappingRaw);
  } catch (exc) {
    if (exc instanceof WiringPresetError) fail('preset_corrupt', 'Preset mapping invalid: ' + exc.message, exc.issues);
    throw exc;
  }
  const now = options.now ?? resolveNow(options);
  let id = typeof raw['id'] === 'string' ? raw['id'] : '';
  if (!/^[A-Za-z0-9_.-]{1,64}$/.test(id)) {
    const ids = options.ids;
    id = 'wp_' + (ids?.hex32 ? ids.hex32() : Math.random().toString(16).slice(2).padEnd(12, '0').slice(0, 12));
  }
  const version = cleanVersion(raw['version'] ?? snapshot.mapping_version ?? 1);
  const name = cleanStr(raw['name'] ?? snapshot.name ?? 'Wiring preset', WIRING_MAX_NAME_LEN, 'name');
  const tags = cleanTags(raw['tags'] ?? snapshot.tags);
  const notes = cleanStr(raw['notes'] ?? snapshot.notes ?? '', WIRING_MAX_NOTE_LEN, 'notes');
  const created = cleanStr(raw['created_utc'] ?? snapshot.created_utc ?? now, 40, 'created_utc');
  const modified = cleanStr(raw['modified_utc'] ?? snapshot.modified_utc ?? created, 40, 'modified_utc');
  const rec = cleanRecommendation(raw['recommendation'] ?? snapshot.raw['recommendation']);
  // compat conflict checks (desktop WiringPreset.from_dict) | ZH: compat 冲突检查
  const compatRaw = raw['compat'];
  if (isPlainObject(compatRaw)) {
    for (const key of ['board_id', 'pin_source', 'channel_source'] as const) {
      if (compatRaw[key] !== undefined && compatRaw[key] !== null && String(compatRaw[key]) !== String(snapshot[key as keyof ParsedWiringSnapshot] ?? '')) {
        fail('preset_corrupt', 'Preset compat ' + key + ' conflicts with mapping body');
      }
    }
  }
  const compat = compatFromSnapshot(snapshot, raw);
  // Mapping metadata must follow preset metadata (desktop normalizes snapshot metadata in from_dict). | ZH: 映射体元数据以预设头为准。
  const syncedSnapshot: ParsedWiringSnapshot = {
    ...snapshot,
    mapping_id: id,
    mapping_version: version,
    name,
    tags,
    notes,
    created_utc: created,
    modified_utc: modified,
    raw: {
      ...snapshot.raw,
      mapping_id: id,
      mapping_version: version,
      name,
      tags,
      notes,
      recommendation: rec,
      created_utc: created,
      modified_utc: modified,
    },
  };
  return {
    schema: WIRING_PRESET_SCHEMA,
    id,
    version,
    name,
    tags,
    notes,
    created_utc: created,
    modified_utc: modified,
    compat,
    recommendation: rec,
    mapping: syncedSnapshot,
    raw,
  };
}

/** ZH: 导出桌面风格接线预设对象（顶层保留快照字段 + id/version/compat + 嵌套 mapping 快照）。 EN: Export a desktop-style wiring preset object (top-level snapshot fields + id/version/compat + nested mapping snapshot). */
export function exportWiringPreset(preset: ParsedWiringPreset): JsonObject {
  const snap = exportWiringSnapshot(preset.mapping);
  snap['mapping_id'] = preset.id;
  snap['mapping_version'] = preset.version;
  snap['version'] = preset.version;
  snap['name'] = preset.name;
  snap['tags'] = [...preset.tags];
  snap['notes'] = preset.notes;
  snap['recommendation'] = cloneJsonStrict(preset.recommendation, 'recommendation');
  snap['created_utc'] = preset.created_utc;
  snap['modified_utc'] = preset.modified_utc;
  const out: JsonObject = { ...cloneJsonStrict(snap, 'preset'), ...cloneJsonStrict(preset.raw, 'preset.raw') };
  // Canonical top-level metadata (desktop WiringPreset.to_dict). | ZH: 规范化顶层元数据。
  out['schema'] = WIRING_PRESET_SCHEMA;
  out['id'] = preset.id;
  out['version'] = preset.version;
  out['name'] = preset.name;
  out['tags'] = [...preset.tags];
  out['notes'] = preset.notes;
  out['created_utc'] = preset.created_utc;
  out['modified_utc'] = preset.modified_utc;
  out['compat'] = cloneJsonStrict(compatFromSnapshot(preset.mapping, preset.raw), 'compat');
  out['mapping'] = snap;
  out['recommendation'] = cloneJsonStrict(preset.recommendation, 'recommendation');
  // Core snapshot fields at top-level mirror the mapping body (schema stays preset). | ZH: 顶层快照字段与 mapping 同步（顶层 schema 保持 preset）。
  for (const key of Object.keys(snap)) {
    if (key === 'schema' || key === 'mapping_id' || key === 'mapping_version' || key === 'name' || key === 'tags' || key === 'notes' || key === 'combined' || key === 'recommendation' || key === 'created_utc' || key === 'modified_utc') continue;
    if (!(key in preset.raw) || ['row_to_sensor', 'col_to_sensor', 'sensor_rows', 'sensor_cols', 'board_rows', 'board_cols', 'axis_swap'].includes(key)) out[key] = cloneJsonStrict(snap[key] as JsonValue, 'preset.' + key);
  }
  return out;
}

/** ZH: 导出预设 JSON 文本，并检查有界大小（1 MiB 上限，对应桌面 MAX_PRESET_BYTES）。 EN: Export preset JSON text with bounded size (1 MiB, desktop MAX_PRESET_BYTES). */
export function exportWiringPresetText(preset: ParsedWiringPreset): string {
  const doc = exportWiringPreset(preset);
  const text = JSON.stringify(doc, null, 2) + '\n';
  if (utf8ByteLength(text) > MAX_PRESET_BYTES) fail('preset_too_large', 'Preset JSON exceeds ' + MAX_PRESET_BYTES + ' bytes');
  return text;
}

/** ZH: 便捷构造网页新建的接线预设（含完整快照）。 EN: Convenience constructor for a web-created wiring preset (with complete snapshot). */
export function createWiringPreset(
  input: { id?: string; version?: number; name: string; tags?: string[]; notes?: string; created_utc?: string; modified_utc?: string; frozen_utc?: string; recommendation?: JsonObject; snapshot?: { mapping: WiringMapping; meta?: SnapshotMeta } },
  options: CoreOptions = {},
): ParsedWiringPreset {
  const ids = options.ids;
  const now = options.now ?? resolveNow(options);
  const id = input.id && /^[A-Za-z0-9_.-]{1,64}$/.test(input.id)
    ? input.id
    : 'wp_' + (ids?.hex32 ? ids.hex32() : Math.random().toString(16).slice(2).padEnd(12, '0').slice(0, 12));
  const version = cleanVersion(input.version ?? 1);
  const name = cleanStr(input.name, WIRING_MAX_NAME_LEN, 'name', false);
  const tags = cleanTags(input.tags ?? []);
  const notes = cleanStr(input.notes ?? '', WIRING_MAX_NOTE_LEN, 'notes');
  const created = input.created_utc ?? now;
  const modified = input.modified_utc ?? created;
  if (!input.snapshot) fail('preset_corrupt', 'createWiringPreset requires a validated mapping snapshot');
  const mapping = input.snapshot.mapping;
  const snapRaw = snapshotFromMapping(mapping, {
    ...(input.snapshot.meta ?? {}),
    mapping_id: id,
    mapping_version: version,
    name,
    tags,
    notes,
    created_utc: created,
    modified_utc: modified,
    frozen_utc: input.frozen_utc ?? now,
    recommendation: input.recommendation ?? {},
  });
  const presetRaw: JsonObject = {
    ...cloneJsonStrict(snapRaw, 'preset'),
    schema: WIRING_PRESET_SCHEMA,
    id,
    version,
    name,
    tags: [...tags],
    notes,
    created_utc: created,
    modified_utc: modified,
    mapping: cloneJsonStrict(snapRaw, 'preset.mapping'),
  };
  // Re-parse through the strict validator so creation and import share one path. | ZH: 经同一严格校验路径。
  return parseWiringPresetDocument(presetRaw, { ...options, now });
}

/** ZH: 便捷：把解析后的快照/预设还原为映射。 EN: Convenience: restore the mapping from a parsed snapshot or preset. */
export function mappingOfWiringDocument(doc: ParsedWiringSnapshot | ParsedWiringPreset): WiringMapping {
  return 'mapping' in doc && 'schema' in doc && (doc as ParsedWiringPreset).schema === WIRING_PRESET_SCHEMA
    ? (doc as ParsedWiringPreset).mapping.mapping
    : (doc as ParsedWiringSnapshot).mapping;
}

/** ZH: 供采集/记录冻结使用的帧方向说明（映射不按 REV 转置）。 EN: Frame-direction note for frozen manifests (mapping never transposes for REV). */
export function wiringFrameDirectionNote(direction?: FrameDirection | null): string {
  return 'FWD/REV DATA is already normalized by the protocol; mapping never transposes for REV' + (direction ? ' (frame ' + direction + ')' : '');
}
