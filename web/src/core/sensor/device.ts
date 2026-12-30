// Sensor device/revision/combo model: strict validation, normalization and export.
// ZH: 传感器器件/修订/组合模型：严格校验、规范化与导出。
//     以桌面 01_通用上位机/源码/arrayreader/sensor_library.py 为准：
//     - 合法文档规范化后导出；未知附加字段（device/revision/combo 及嵌套元数据）保留并写回；
//     - 拒绝重复/越界/非有限值/歧义单位/损坏摘要/不一致 ID；任何失败都不产生半写结果（纯函数，不写库）；
//     - 设备文档 <= 4 MiB，导出信封 <= 4 MiB + 128 KiB；<= 200 修订；每修订 <= 20000 点。
// EN: Desktop-authoritative model. Normalized device/revision/combo validation; unknown extra fields
//     preserved; strict rejection of duplicates/out-of-range/non-finite/ambiguous units/bad digests/
//     inconsistent IDs; pure functions (no partial writes). Limits: 4 MiB device, +128 KiB envelope,
//     200 revisions, 20000 points/revision.

import { SensorImportError, SensorValidationError, UnitError, UnsupportedSchemaError } from './errors';
import { nextShortCode, resolveIds, resolveNow, utcNowIso, type CoreOptions, type IdGenerator } from './ids';
import {
  assertJsonValue,
  basename,
  cloneJsonStrict,
  decodeUtf8Strict,
  jsonCleanDict,
  pythonJsonStringify,
  utf8ByteLength,
} from './json';
import { normalizePoints, pointsDigest, rangesEqual, usableRangeFor } from './points';
import { detectUnit, resolveUnit } from './units';
import {
  BASIS_LEGACY,
  BASIS_MODEL_PROCESSED,
  COMPONENT_STATES,
  CURVE_DIRECTIONS,
  DEVICE_KIND,
  DEVICE_SCHEMA_VERSION,
  EXPORT_ENVELOPE_KIND,
  EXPORT_SCHEMA_VERSION,
  MAX_ARRAY_SIDE,
  MAX_COMBOS,
  MAX_CONDITIONS_KEYS,
  MAX_DEVICE_FILE_BYTES,
  MAX_EXPORT_BYTES,
  MAX_LABEL_LENGTH,
  MAX_NAME_LENGTH,
  MAX_NOTES_LENGTH,
  MAX_POINTS_PER_REVISION,
  MAX_REVISIONS,
  MAX_TAGS,
  MAX_TAG_LENGTH,
  MAX_TEXT_FIELD,
  MAX_WIRING_LINES,
  MAX_ZERO_LOAD_BASELINE,
  MAX_ZERO_LOAD_VERSIONS,
  METHODS,
  PATH_COMPONENT_KEYS,
  PATH_COORDINATES,
  PATH_STATUSES,
  PROFILE_VERSION,
  RESISTANCE_BASES,
  SHORT_CODE_MAX,
  STORAGE_UNIT_P,
  STORAGE_UNIT_R,
  VALIDATED_COMPENSATION_MODELS,
  WIRING_SOURCES,
  isInteger,
  isPlainObject,
  pickExtras,
  type Compensation,
  type CurveDirection,
  type DeviceEnvelopeMeta,
  type DeviceExportEnvelope,
  type ExtraFields,
  type ExternalPath,
  type JsonObject,
  type JsonValue,
  type LineResistanceItem,
  type LineResistances,
  type ParsedDeviceDocument,
  type PathComponent,
  type PathComponentKey,
  type Point,
  type ResistanceBasis,
  type SensorCombo,
  type SensorDevice,
  type SensorMethod,
  type SensorRevision,
  type UsableRange,
  type WiringRef,
  type ZeroLoad,
  type ZeroLoadBaselinePoint,
  type ZeroLoadVersion,
} from './types';

export const WEB_APP_VERSION = '1.0.0';

// ---------------------------------------------------------------------------
// Small Python-compatible helpers | ZH: Python 语义小工具
// ---------------------------------------------------------------------------
function pyTruthy(value: unknown): boolean {
  if (value === null || value === undefined || value === false) return false;
  if (typeof value === 'number') return value !== 0;
  if (typeof value === 'string') return value.length > 0;
  if (Array.isArray(value)) return value.length > 0;
  if (isPlainObject(value)) return Object.keys(value).length > 0;
  return Boolean(value);
}

function orDefault(value: unknown, fallback: unknown): unknown {
  return pyTruthy(value) ? value : fallback;
}

function codePointLength(text: string): number {
  return Array.from(text).length;
}

function cleanText(
  value: unknown,
  opts: { maxLen: number; field: string; allowEmpty?: boolean; path?: string },
): string {
  const allowEmpty = opts.allowEmpty !== false;
  const where = opts.path ? opts.path + '.' + opts.field : opts.field;
  if (value === null || value === undefined) {
    if (allowEmpty) return '';
    throw new SensorValidationError('field_required', opts.field + ' is required', where);
  }
  if (typeof value !== 'string') {
    throw new SensorValidationError('field_not_string', opts.field + ' must be a string', where);
  }
  const text = value.trim();
  if (!text && !allowEmpty) throw new SensorValidationError('field_required', opts.field + ' is required', where);
  if (codePointLength(text) > opts.maxLen) {
    throw new SensorValidationError('field_too_long', opts.field + ' exceeds ' + opts.maxLen + ' characters', where);
  }
  return text;
}

function cleanOptionalText(raw: Record<string, unknown>, key: string, maxLen: number, field: string, path: string): string {
  return cleanText(orDefault(raw[key], ''), { maxLen, field, path });
}

function cleanTags(value: unknown, path = 'tags'): string[] {
  if (value === null || value === undefined) return [];
  if (typeof value === 'string' || !Array.isArray(value)) {
    throw new SensorValidationError('field_not_string', 'tags must be an array of strings', path);
  }
  const out: string[] = [];
  for (let i = 0; i < value.length; i++) {
    const item = value[i];
    if (typeof item !== 'string') throw new SensorValidationError('field_not_string', 'tags must contain only strings', path + '[' + i + ']');
    const text = item.trim();
    if (!text) continue;
    if (codePointLength(text) > MAX_TAG_LENGTH) {
      throw new SensorValidationError('field_too_long', 'tags exceeds ' + MAX_TAG_LENGTH + ' characters', path + '[' + i + ']');
    }
    if (!out.includes(text)) out.push(text);
  }
  if (out.length > MAX_TAGS) throw new SensorValidationError('too_many_tags', 'Too many tags: ' + out.length + ' > ' + MAX_TAGS, path);
  return out;
}

const SHORT_CODE_BAD = new Set([' ', '\t', '\r', '\n', '/', '\\', ':', ';', '*', '?', '"', '<', '>', '|']);

function cleanShortCode(value: unknown, path = 'short_code'): string {
  if (value === null || value === undefined) return '';
  if (typeof value !== 'string') throw new SensorValidationError('short_code_invalid', 'short_code must be a string', path);
  const text = value.trim();
  if (!text) return '';
  let bad = codePointLength(text) > SHORT_CODE_MAX;
  if (!bad) {
    for (const ch of text) {
      if (SHORT_CODE_BAD.has(ch) || ch.codePointAt(0)! < 32) { bad = true; break; }
    }
  }
  if (bad) throw new SensorValidationError('short_code_invalid', 'Invalid short_code: ' + JSON.stringify(text), path);
  return text;
}

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

/** ZH: 与 Python uuid.UUID 类似，接受标准/无连字符/花括号/urn 形式，输出小写连字符形式。 EN: Python-uuid.UUID-like parsing; accepts canonical, compact, braced and urn forms; returns lowercase hyphenated form. */
export function canonicalUuid(value: unknown, field = 'device_id', path = 'device.device_id'): string {
  if (typeof value !== 'string' || !value.trim()) {
    throw new SensorValidationError('invalid_uuid', 'Invalid ' + field + ': ' + String(value), path);
  }
  let text = value.trim();
  if (/^urn:uuid:/i.test(text)) text = text.slice(9);
  if (text.startsWith('{') && text.endsWith('}')) text = text.slice(1, -1);
  const hex = text.replace(/-/g, '').toLowerCase();
  if (!/^[0-9a-f]{32}$/.test(hex)) throw new SensorValidationError('invalid_uuid', 'Invalid ' + field + ': ' + value, path);
  const canonical = hex.slice(0, 8) + '-' + hex.slice(8, 12) + '-' + hex.slice(12, 16) + '-' + hex.slice(16, 20) + '-' + hex.slice(20, 32);
  if (!UUID_RE.test(canonical)) throw new SensorValidationError('invalid_uuid', 'Invalid ' + field + ': ' + value, path);
  return canonical;
}

function finiteNum(
  value: unknown,
  field: string,
  opts: { allowNone?: boolean; minValue?: number; path?: string } = {},
): number | null {
  const where = opts.path ? opts.path + '.' + field : field;
  const allowNone = opts.allowNone === true;
  if (value === null || value === undefined) {
    if (allowNone) return null;
    throw new SensorValidationError('number_required', field + ' is required', where);
  }
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new SensorValidationError('number_invalid', field + ' must be a finite number, got ' + String(value), where);
  }
  if (opts.minValue !== undefined && value < opts.minValue) {
    throw new SensorValidationError('number_invalid', field + ' must be >= ' + opts.minValue + ', got ' + value, where);
  }
  return value;
}

function cleanArrayDim(value: unknown, field: string, path: string): number | null {
  if (value === null || value === undefined) return null;
  if (typeof value !== 'number' || !Number.isInteger(value) || value < 1 || value > MAX_ARRAY_SIDE) {
    throw new SensorValidationError('invalid_array_dim', field + ' must be an integer in 1..' + MAX_ARRAY_SIDE, path + '.' + field);
  }
  return value;
}

function boolField(raw: Record<string, unknown>, key: string, fallback: boolean): boolean {
  if (!Object.prototype.hasOwnProperty.call(raw, key)) return fallback;
  return pyTruthy(raw[key]);
}

function cleanBasis(value: unknown, fallback: ResistanceBasis = BASIS_LEGACY, path = 'curve_basis'): ResistanceBasis {
  const text = String(orDefault(value, fallback)).trim();
  if (!(RESISTANCE_BASES as readonly string[]).includes(text)) {
    throw new SensorValidationError('basis_invalid', 'Unknown resistance basis: ' + text, path);
  }
  return text as ResistanceBasis;
}

function normalizeMethod(method: unknown, path = 'method'): SensorMethod {
  const text = String(orDefault(method, 'pchip')).trim().toLowerCase();
  if (text === 'pchip' || text === 'linear') return text;
  throw new SensorValidationError('unknown_method', 'Unknown interpolation method: ' + String(method), path);
}

// ---------------------------------------------------------------------------
// Direction (load/unload) | ZH: 曲线方向（加载/卸载）
// ---------------------------------------------------------------------------
export function directionCodeFromText(value: unknown): CurveDirection {
  const raw = value === null || value === undefined ? '' : String(value).trim();
  const low = raw.toLowerCase();
  if (['load', 'loading', '加载', '升压', '加压', 'loading curve'].includes(low)) return 'load';
  if (['unload', 'unloading', '卸载', '卸压', '降压', 'unloading curve'].includes(low)) return 'unload';
  if (['', 'none', 'n/a', 'na', '-', '—', 'unspecified', 'unknown', '未标注', '未指定', '无'].includes(low)) return 'unspecified';
  return 'other';
}

/** ZH: 返回 (稳定枚举, 原始文字)；未知非空方向归为 other 并保留原文（对应桌面 normalize_direction）。 EN: Returns [enum, raw]; unknown non-empty directions become 'other' with raw kept. */
export function normalizeDirection(value: unknown, rawText?: unknown): [CurveDirection, string] {
  const text = value === null || value === undefined ? '' : String(value).trim();
  let code: CurveDirection;
  if ((CURVE_DIRECTIONS as readonly string[]).includes(text)) code = text as CurveDirection;
  else code = directionCodeFromText(text);
  let raw = rawText === null || rawText === undefined ? '' : String(rawText).trim();
  if (code === 'other') {
    raw = raw || ((CURVE_DIRECTIONS as readonly string[]).includes(text) ? '' : text);
  } else {
    raw = raw && !['load', 'loading', 'unload', 'unloading'].includes(raw.toLowerCase()) ? raw : '';
  }
  if (raw && codePointLength(raw) > MAX_LABEL_LENGTH) {
    throw new SensorValidationError('field_too_long', 'direction exceeds ' + MAX_LABEL_LENGTH + ' characters', 'direction');
  }
  return [code, raw];
}

// ---------------------------------------------------------------------------
// Nested metadata cleaning | ZH: 嵌套元数据校验
// ---------------------------------------------------------------------------
function validateInputUnitText(text: string, kind: 'resistance' | 'pressure', path: string): void {
  const det = detectUnit(text, kind);
  if (det.problem) throw new UnitError(kind, text, det.problem);
  if (det.scale === null) throw new UnitError(kind, text, 'unsupported');
  void path;
}

function cleanConditions(raw: unknown, field: string, path: string, maxBytes = 32 * 1024): JsonObject {
  const doc = jsonCleanDict(raw, field, maxBytes, path);
  if (Object.keys(doc).length > MAX_CONDITIONS_KEYS) {
    throw new SensorValidationError('object_too_large', field + ' has more than ' + MAX_CONDITIONS_KEYS + ' keys', path);
  }
  return doc as JsonObject;
}

function cleanWiringRef(rawInput: unknown, path: string): WiringRef {
  const extrasKeys = ['preset_id', 'preset_version', 'name', 'source', 'adapter', 'verified_utc', 'coordinate_system', 'snapshot', 'geometry', 'confirmed', 'note'];
  const makeDefault = (): WiringRef => ({
    preset_id: '', preset_version: null, name: '', source: 'default', adapter: '', verified_utc: '',
    coordinate_system: 'sensor', snapshot: null, geometry: {}, confirmed: true, note: '', extra: {},
  });
  if (rawInput === null || rawInput === undefined) return makeDefault();
  if (!isPlainObject(rawInput)) throw new SensorValidationError('wiring_invalid', 'wiring must be an object', path);
  if (Object.keys(rawInput).length === 0) return makeDefault();
  const raw = rawInput;
  const sourceText = String(orDefault(raw['source'], 'default')).trim();
  if (!(WIRING_SOURCES as readonly string[]).includes(sourceText)) {
    throw new SensorValidationError('wiring_invalid', 'Invalid wiring source: ' + sourceText, path + '.source');
  }
  let presetVersion: number | null = null;
  const pvRaw = raw['preset_version'];
  if (pvRaw !== null && pvRaw !== undefined && pvRaw !== '') {
    if (typeof pvRaw === 'boolean') throw new SensorValidationError('wiring_invalid', 'preset_version must be an integer or null', path + '.preset_version');
    let pv: number;
    if (typeof pvRaw === 'number') {
      if (!Number.isFinite(pvRaw)) throw new SensorValidationError('wiring_invalid', 'preset_version must be an integer or null', path + '.preset_version');
      pv = Math.trunc(pvRaw);
    } else if (typeof pvRaw === 'string' && /^[+-]?\d+$/.test(pvRaw.trim())) {
      pv = Number.parseInt(pvRaw.trim(), 10);
    } else {
      throw new SensorValidationError('wiring_invalid', 'preset_version must be an integer or null', path + '.preset_version');
    }
    if (pv < 0) throw new SensorValidationError('wiring_invalid', 'preset_version must be >= 0', path + '.preset_version');
    presetVersion = pv;
  }
  let snapshot: JsonObject | null = null;
  if (raw['snapshot'] !== null && raw['snapshot'] !== undefined) {
    const cleaned = jsonCleanDict(raw['snapshot'], 'wiring.snapshot', 768 * 1024, path + '.snapshot');
    snapshot = Object.keys(cleaned).length > 0 ? (cleaned as JsonObject) : null;
  }
  const geometry = jsonCleanDict(raw['geometry'], 'wiring.geometry', 256 * 1024, path + '.geometry') as JsonObject;
  const coord = String(orDefault(raw['coordinate_system'], 'sensor')).trim();
  if (coord !== 'sensor' && coord !== 'board_channel') {
    throw new SensorValidationError('wiring_invalid', 'Invalid wiring coordinate_system: ' + coord, path + '.coordinate_system');
  }
  return {
    preset_id: cleanText(orDefault(raw['preset_id'], ''), { maxLen: 120, field: 'preset_id', path: path + '.wiring' }),
    preset_version: presetVersion,
    name: cleanText(orDefault(raw['name'], ''), { maxLen: MAX_NAME_LENGTH, field: 'name', path: path + '.wiring' }),
    source: sourceText as WiringRef['source'],
    adapter: cleanText(orDefault(raw['adapter'], ''), { maxLen: MAX_TEXT_FIELD, field: 'adapter', path: path + '.wiring' }),
    verified_utc: cleanText(orDefault(raw['verified_utc'], ''), { maxLen: 40, field: 'verified_utc', path: path + '.wiring' }),
    coordinate_system: coord,
    snapshot,
    geometry,
    confirmed: boolField(raw, 'confirmed', sourceText !== 'swipe'),
    note: cleanText(orDefault(raw['note'], ''), { maxLen: MAX_NOTES_LENGTH, field: 'note', path: path + '.wiring' }),
    extra: pickExtras(raw, extrasKeys) as ExtraFields,
  };
}

export function serializeWiringRef(w: WiringRef): JsonObject {
  const out: JsonObject = { ...(cloneJsonStrict(w.extra, 'wiring.extra') as JsonObject) };
  out['preset_id'] = w.preset_id;
  out['preset_version'] = w.preset_version;
  out['name'] = w.name;
  out['source'] = w.source;
  out['adapter'] = w.adapter;
  out['verified_utc'] = w.verified_utc;
  out['coordinate_system'] = w.coordinate_system;
  out['snapshot'] = w.snapshot === null ? null : cloneJsonStrict(w.snapshot, 'wiring.snapshot');
  out['geometry'] = cloneJsonStrict(w.geometry, 'wiring.geometry');
  out['confirmed'] = w.confirmed;
  out['note'] = w.note;
  return out;
}

const GEOMETRY_KEYS = ['board_rows', 'board_cols', 'sensor_rows', 'sensor_cols', 'mapping_version'] as const;

function cleanGeometryRef(raw: unknown, path: string): JsonObject {
  if (raw === null || raw === undefined) return {};
  if (!isPlainObject(raw)) throw new SensorValidationError('object_invalid', 'geometry must be an object', path);
  if (Object.keys(raw).length === 0) return {};
  const doc = jsonCleanDict(raw, 'geometry', 512 * 1024, path);
  for (const key of GEOMETRY_KEYS) {
    if (key in doc && doc[key] !== null && doc[key] !== undefined) {
      if (typeof doc[key] !== 'number' || !Number.isInteger(doc[key]) || (doc[key] as number) < 0) {
        throw new SensorValidationError('object_invalid', 'geometry.' + key + ' must be a non-negative integer', path + '.' + key);
      }
    }
  }
  return doc as JsonObject;
}

function defaultPath(): ExternalPath {
  const comps = {} as Record<PathComponentKey, PathComponent>;
  for (const key of PATH_COMPONENT_KEYS) {
    comps[key] = { state: 'unknown', value_ohm: null, source: '', note: '', extra: {} };
  }
  return {
    coordinate_system: 'sensor', status: 'unknown', components: comps,
    equivalent_series_ohm: null, source: '', measured_utc: '', note: '', applicability: {}, extra: {},
  };
}

const PATH_KNOWN = ['coordinate_system', 'status', 'components', 'equivalent_series_ohm', 'source', 'measured_utc', 'note', 'applicability'];
const COMPONENT_KNOWN = ['state', 'value_ohm', 'source', 'note'];

function cleanPath(rawInput: unknown, path: string): ExternalPath {
  if (rawInput === null || rawInput === undefined) return defaultPath();
  if (!isPlainObject(rawInput)) throw new SensorValidationError('path_invalid', 'path must be an object', path);
  if (Object.keys(rawInput).length === 0) return defaultPath();
  const raw = rawInput;
  const coord = String(orDefault(raw['coordinate_system'], 'sensor')).trim();
  if (!(PATH_COORDINATES as readonly string[]).includes(coord)) {
    throw new SensorValidationError('path_coordinate_invalid', 'Invalid path coordinate_system: ' + coord, path + '.coordinate_system');
  }
  const compsIn = orDefault(raw['components'], {});
  if (!isPlainObject(compsIn)) throw new SensorValidationError('path_invalid', 'path.components must be an object', path + '.components');
  for (const key of Object.keys(compsIn)) {
    if (!(PATH_COMPONENT_KEYS as readonly string[]).includes(key)) {
      throw new SensorValidationError('path_component_invalid', 'Unknown path component: ' + key, path + '.components.' + key);
    }
  }
  let anyMeasured = false;
  const components = {} as Record<PathComponentKey, PathComponent>;
  for (const key of PATH_COMPONENT_KEYS) {
    const itemIn = orDefault(compsIn[key], {});
    if (!isPlainObject(itemIn)) throw new SensorValidationError('path_component_invalid', 'path component ' + key + ' must be an object', path + '.components.' + key);
    const item = itemIn as Record<string, unknown>;
    const state = String(orDefault(item['state'], 'unknown')).trim();
    if (!(COMPONENT_STATES as readonly string[]).includes(state)) {
      throw new SensorValidationError('path_component_invalid', 'Invalid path component state for ' + key + ': ' + state, path + '.components.' + key + '.state');
    }
    const valRaw = item['value_ohm'];
    const val = valRaw === undefined ? null : valRaw;
    let valueOhm: number | null;
    if (state === 'measured') {
      valueOhm = finiteNum(val, 'path.' + key, { minValue: 0, path: path + '.components.' + key });
      anyMeasured = true;
    } else {
      if (val !== null) throw new SensorValidationError('path_component_invalid', 'Unknown path component ' + key + ' must not carry value_ohm', path + '.components.' + key + '.value_ohm');
      valueOhm = null;
    }
    components[key] = {
      state: state as PathComponent['state'],
      value_ohm: valueOhm,
      source: cleanText(orDefault(item['source'], ''), { maxLen: 160, field: 'source', path: path + '.components.' + key }),
      note: cleanText(orDefault(item['note'], ''), { maxLen: 400, field: 'note', path: path + '.components.' + key }),
      extra: pickExtras(item, COMPONENT_KNOWN) as ExtraFields,
    };
  }
  let eq: number | null = null;
  if (raw['equivalent_series_ohm'] !== null && raw['equivalent_series_ohm'] !== undefined) {
    eq = finiteNum(raw['equivalent_series_ohm'], 'equivalent_series_ohm', { minValue: 0, path });
    anyMeasured = true;
  }
  const status = String(orDefault(raw['status'], anyMeasured ? 'measured' : 'unknown')).trim();
  if (!(PATH_STATUSES as readonly string[]).includes(status)) {
    throw new SensorValidationError('path_state_invalid', 'Invalid path status: ' + status, path + '.status');
  }
  if (status === 'unknown' && anyMeasured) throw new SensorValidationError('path_state_invalid', 'path.status unknown conflicts with measured values', path + '.status');
  if (status === 'measured' && !anyMeasured) throw new SensorValidationError('path_state_invalid', 'path.status measured requires at least one measured value', path + '.status');
  return {
    coordinate_system: coord as ExternalPath['coordinate_system'],
    status: status as ExternalPath['status'],
    components,
    equivalent_series_ohm: eq,
    source: basename(orDefault(raw['source'], '')),
    measured_utc: cleanText(orDefault(raw['measured_utc'], ''), { maxLen: 40, field: 'measured_utc', path: path + '.path' }),
    note: cleanText(orDefault(raw['note'], ''), { maxLen: MAX_NOTES_LENGTH, field: 'note', path: path + '.path' }),
    applicability: cleanConditions(raw['applicability'], 'path.applicability', path + '.applicability'),
    extra: pickExtras(raw, PATH_KNOWN) as ExtraFields,
  };
}

export function serializePath(p: ExternalPath): JsonObject {
  const out: JsonObject = { ...(cloneJsonStrict(p.extra, 'path.extra') as JsonObject) };
  out['coordinate_system'] = p.coordinate_system;
  out['status'] = p.status;
  const comps: JsonObject = {};
  for (const key of PATH_COMPONENT_KEYS) {
    const c = p.components[key];
    const co: JsonObject = { ...(cloneJsonStrict(c.extra, 'path.component.extra') as JsonObject) };
    co['state'] = c.state;
    co['value_ohm'] = c.value_ohm;
    co['source'] = c.source;
    co['note'] = c.note;
    comps[key] = co;
  }
  out['components'] = comps;
  out['equivalent_series_ohm'] = p.equivalent_series_ohm;
  out['source'] = p.source;
  out['measured_utc'] = p.measured_utc;
  out['note'] = p.note;
  out['applicability'] = cloneJsonStrict(p.applicability, 'path.applicability');
  return out;
}

const COMPENSATION_KNOWN = ['enabled', 'model_id', 'model_version', 'params', 'basis', 'note'];

function cleanCompensation(rawInput: unknown, path: string, extPath: ExternalPath, curveBasis: ResistanceBasis): Compensation {
  if (rawInput === null || rawInput === undefined) {
    return { enabled: false, model_id: '', model_version: '', params: {}, basis: BASIS_LEGACY, note: '', extra: {} };
  }
  if (!isPlainObject(rawInput)) throw new SensorValidationError('compensation_invalid', 'compensation must be an object', path);
  if (Object.keys(rawInput).length === 0) {
    return { enabled: false, model_id: '', model_version: '', params: {}, basis: BASIS_LEGACY, note: '', extra: {} };
  }
  const raw = rawInput;
  const enabled = boolField(raw, 'enabled', false);
  const modelId = cleanText(orDefault(raw['model_id'], ''), { maxLen: 120, field: 'model_id', path: path + '.compensation' });
  const modelVersion = cleanText(orDefault(raw['model_version'], ''), { maxLen: 60, field: 'model_version', path: path + '.compensation' });
  const params = jsonCleanDict(raw['params'], 'compensation.params', 64 * 1024, path + '.params') as JsonObject;
  const basis = cleanBasis(orDefault(raw['basis'], BASIS_LEGACY), BASIS_LEGACY, path + '.basis');
  const note = cleanText(orDefault(raw['note'], ''), { maxLen: MAX_NOTES_LENGTH, field: 'note', path: path + '.compensation' });
  if (enabled) {
    const spec = VALIDATED_COMPENSATION_MODELS[modelId];
    if (!modelId || !spec) {
      throw new SensorValidationError('compensation_enabled_unvalidated', 'Compensation model is not validated: ' + (modelId || '?'), path + '.model_id');
    }
  }
  const comp: Compensation = { enabled, model_id: modelId, model_version: modelVersion, params, basis, note, extra: pickExtras(raw, COMPENSATION_KNOWN) as ExtraFields };
  if (extPath.status === 'compensation_enabled' && !comp.enabled) {
    throw new SensorValidationError('path_state_invalid', 'path.status compensation_enabled requires enabled compensation', path);
  }
  if (comp.enabled) {
    if (extPath.status !== 'compensation_enabled') {
      throw new SensorValidationError('path_state_invalid', 'Enabled compensation requires path.status compensation_enabled', path);
    }
    if (comp.basis !== BASIS_MODEL_PROCESSED) {
      throw new SensorValidationError('compensation_model_unvalidated', 'Compensation requires model_processed basis', path);
    }
    if (curveBasis !== BASIS_MODEL_PROCESSED) {
      throw new SensorValidationError('compensation_double_adjust', 'Compensation cannot be combined with non-model_processed curve basis', path);
    }
  }
  return comp;
}

export function serializeCompensation(c: Compensation): JsonObject {
  const out: JsonObject = { ...(cloneJsonStrict(c.extra, 'compensation.extra') as JsonObject) };
  out['enabled'] = c.enabled;
  out['model_id'] = c.model_id;
  out['model_version'] = c.model_version;
  out['params'] = cloneJsonStrict(c.params, 'compensation.params');
  out['basis'] = c.basis;
  out['note'] = c.note;
  return out;
}

// ---------------------------------------------------------------------------
// Revisions | ZH: 修订
// ---------------------------------------------------------------------------
const REVISION_KNOWN = [
  'revision_id', 'display_version', 'version', 'label', 'calibration_id', 'method',
  'direction_code', 'direction', 'direction_raw', 'input_unit_r', 'input_unit_p',
  'resistance_unit', 'pressure_unit', 'unit_r', 'unit_p', 'points', 'usable_range',
  'data_digest', 'source_name', 'source', 'source_date', 'created_utc', 'created',
  'notes', 'resistance_basis', 'basis_note', 'compat', 'compatibility', 'linked_model',
];

export interface RevisionInput {
  points: unknown;
  method?: string;
  direction?: unknown;
  directionRaw?: unknown;
  inputUnitR?: string;
  inputUnitP?: string;
  calibrationId?: string;
  sourceName?: string;
  sourceDate?: string;
  notes?: string;
  label?: string;
  revisionId?: string;
  displayVersion?: string;
  createdUtc?: string;
  resistanceBasis?: string;
  basisNote?: string;
  compat?: unknown;
  linkedModel?: unknown;
  extras?: ExtraFields;
}

export type RevisionFromUnitsInput = Omit<RevisionInput, 'points'> & { points: unknown; resistanceUnit: string; pressureUnit: string };

function validateInputUnitForRevision(text: string, kind: 'resistance' | 'pressure'): void {
  const det = detectUnit(text, kind);
  if (det.problem || det.scale === null) throw new UnitError(kind, text, det.problem ?? 'unsupported');
}

function cleanExtras(value: unknown, path: string): ExtraFields {
  if (value === null || value === undefined) return {};
  if (!isPlainObject(value)) throw new SensorValidationError('object_invalid', 'extras must be an object', path);
  return cloneJsonStrict(value, path) as ExtraFields;
}

/**
 * ZH: 构造修订（对应桌面 make_revision）。输入点必须已是 Ω/kPa；按 G=1/R 排序、校验并计算范围与摘要。
 * EN: Build a revision (desktop make_revision). Input points must already be Ω/kPa; sorts by G=1/R, validates, computes range and digest.
 */
export function createRevision(input: RevisionInput, options: CoreOptions = {}): SensorRevision {
  if (!isPlainObject(input)) throw new SensorValidationError('invalid_revision', 'Revision input must be an object');
  const ids = resolveIds(options);
  const now = resolveNow(options);
  const points = normalizePoints(input.points, 'points');
  const method = normalizeMethod(input.method ?? 'pchip');
  const [directionCode, directionRaw] = normalizeDirection(input.direction ?? 'unspecified', input.directionRaw);
  let inputUnitR = cleanText(orDefault(input.inputUnitR, STORAGE_UNIT_R), { maxLen: 40, field: 'input_unit_r' }) || STORAGE_UNIT_R;
  let inputUnitP = cleanText(orDefault(input.inputUnitP, STORAGE_UNIT_P), { maxLen: 40, field: 'input_unit_p' }) || STORAGE_UNIT_P;
  validateInputUnitForRevision(inputUnitR, 'resistance');
  validateInputUnitForRevision(inputUnitP, 'pressure');
  const revisionId = cleanText(orDefault(input.revisionId, ''), { maxLen: 120, field: 'revision_id' }) || 'rev-' + ids.hex32();
  const displayVersion = cleanText(orDefault(input.displayVersion, ''), { maxLen: 80, field: 'display_version' });
  const createdUtc = cleanText(orDefault(input.createdUtc, ''), { maxLen: 40, field: 'created_utc' }) || now;
  const label = cleanText(orDefault(input.label, ''), { maxLen: MAX_LABEL_LENGTH, field: 'label' });
  const calibrationId = cleanText(orDefault(input.calibrationId, ''), { maxLen: 160, field: 'calibration_id' });
  const sourceName = basename(orDefault(input.sourceName, ''));
  const sourceDate = cleanText(orDefault(input.sourceDate, ''), { maxLen: 40, field: 'source_date' });
  const notes = cleanText(orDefault(input.notes, ''), { maxLen: MAX_NOTES_LENGTH, field: 'notes' });
  const resistanceBasis = cleanBasis(input.resistanceBasis, BASIS_LEGACY);
  const basisNote = cleanText(orDefault(input.basisNote, ''), { maxLen: MAX_NOTES_LENGTH, field: 'basis_note' });
  const compat = jsonCleanDict(input.compat, 'revision.compat', 128 * 1024, 'compat') as JsonObject;
  const linkedModel = jsonCleanDict(input.linkedModel, 'revision.linked_model', 64 * 1024, 'linked_model') as JsonObject;
  const extra = cleanExtras(input.extras, 'extra');
  const rev: SensorRevision = {
    revision_id: revisionId,
    display_version: displayVersion,
    label,
    calibration_id: calibrationId,
    method,
    direction_code: directionCode,
    direction_raw: directionRaw,
    input_unit_r: inputUnitR,
    input_unit_p: inputUnitP,
    unit_r: STORAGE_UNIT_R,
    unit_p: STORAGE_UNIT_P,
    points,
    usable_range: usableRangeFor(points),
    data_digest: pointsDigest(points),
    source_name: sourceName,
    source_date: sourceDate,
    created_utc: createdUtc,
    notes,
    resistance_basis: resistanceBasis,
    basis_note: basisNote,
    compat,
    linked_model: linkedModel,
    extra,
  };
  return rev;
}

/** ZH: 按输入单位换算点后构造修订（保存原始输入单位标签，不二次乘倍率）。 EN: Build a revision from raw points in input units (keeps input unit labels; never rescales stored points again). */
export function createRevisionFromUnits(input: RevisionFromUnitsInput, options: CoreOptions = {}): SensorRevision {
  const { points, resistanceUnit, pressureUnit, ...rest } = input;
  const rDet = resolveUnit(resistanceUnit, 'resistance');
  const pDet = resolveUnit(pressureUnit, 'pressure');
  if (!Array.isArray(points)) throw new SensorValidationError('points_not_list', 'points must be an array', 'points');
  const converted: unknown[] = [];
  let shapeOk = true;
  for (let i = 0; i < points.length; i++) {
    const row = points[i];
    if (!Array.isArray(row) || row.length !== 2 || typeof row[0] !== 'number' || typeof row[1] !== 'number') { shapeOk = false; break; }
    converted.push([row[0] * rDet.scale, row[1] * pDet.scale]);
  }
  const pts = shapeOk ? normalizePoints(converted, 'points') : normalizePoints(points, 'points');
  return createRevision({ ...rest, points: pts, inputUnitR: String(resistanceUnit), inputUnitP: String(pressureUnit) }, options);
}

/**
 * ZH: 解析器件文件中的修订字典（对应桌面 _revision_from_dict）：校验存储单位、摘要、范围与方向。
 * EN: Parse a revision dict from a device document (desktop _revision_from_dict): validates storage units, digest, range and direction.
 */
export function parseRevision(rawInput: unknown, options: CoreOptions = {}, path = 'revision', index = 0): SensorRevision {
  if (!isPlainObject(rawInput)) throw new SensorValidationError('invalid_revision', 'Revision ' + (index + 1) + ' must be an object', path);
  const raw = rawInput;
  const unitR = raw['unit_r'];
  if (unitR !== null && unitR !== undefined && unitR !== '' && !['Ω', 'ohm', 'Ohm', 'OHM'].includes(String(unitR))) {
    throw new SensorValidationError('storage_unit_r', 'Stored revision unit_r must be Ω, got ' + String(unitR), path + '.unit_r');
  }
  const unitP = raw['unit_p'];
  if (unitP !== null && unitP !== undefined && unitP !== '' && !['kPa', 'KPA', 'kpa'].includes(String(unitP))) {
    throw new SensorValidationError('storage_unit_p', 'Stored revision unit_p must be kPa, got ' + String(unitP), path + '.unit_p');
  }
  if (!Object.prototype.hasOwnProperty.call(raw, 'points')) {
    throw new SensorValidationError('points_missing', 'Revision ' + (index + 1) + ' lacks points', path + '.points');
  }
  let dirValue: unknown = raw['direction_code'];
  if (dirValue === null || dirValue === undefined || dirValue === '') dirValue = raw['direction'];
  if (dirValue === null || dirValue === undefined || dirValue === '') dirValue = raw['direction_raw'];
  if (dirValue === null || dirValue === undefined || dirValue === '') dirValue = 'unspecified';
  const hasDirCode = raw['direction_code'] !== null && raw['direction_code'] !== undefined && raw['direction_code'] !== '';
  const rawDirInput = hasDirCode ? raw['direction_raw'] : null;

  const ids = resolveIds(options);
  const now = resolveNow(options);
  const points = normalizePoints(raw['points'], path + '.points');
  const method = normalizeMethod(raw['method'] ?? 'pchip', path + '.method');
  const [directionCode, directionRaw] = normalizeDirection(dirValue, rawDirInput);
  const inputUnitR = cleanText(orDefault(raw['input_unit_r'], orDefault(raw['resistance_unit'], STORAGE_UNIT_R)), { maxLen: 40, field: 'input_unit_r', path }) || STORAGE_UNIT_R;
  const inputUnitP = cleanText(orDefault(raw['input_unit_p'], orDefault(raw['pressure_unit'], STORAGE_UNIT_P)), { maxLen: 40, field: 'input_unit_p', path }) || STORAGE_UNIT_P;
  // ZH: 严格导入：输入单位元数据也不得是歧义/不支持写法（桌面仅存文本；网页要求拒绝歧义单位）。 EN: Strict import also rejects ambiguous/unsupported input-unit metadata (desktop only stores text).
  validateInputUnitForRevision(inputUnitR, 'resistance');
  validateInputUnitForRevision(inputUnitP, 'pressure');
  const calibrationId = cleanText(orDefault(raw['calibration_id'], ''), { maxLen: 160, field: 'calibration_id', path });
  const sourceName = basename(orDefault(raw['source_name'], orDefault(raw['source'], '')));
  const sourceDate = cleanText(orDefault(raw['source_date'], ''), { maxLen: 40, field: 'source_date', path });
  const notes = cleanText(orDefault(raw['notes'], ''), { maxLen: MAX_NOTES_LENGTH, field: 'notes', path });
  const label = cleanText(orDefault(raw['label'], ''), { maxLen: MAX_LABEL_LENGTH, field: 'label', path });
  const revisionId = cleanText(orDefault(raw['revision_id'], ''), { maxLen: 120, field: 'revision_id', path }) || 'rev-' + ids.hex32();
  const displayVersion = cleanText(orDefault(raw['display_version'], orDefault(raw['version'], '')), { maxLen: 80, field: 'display_version', path });
  const createdUtc = cleanText(orDefault(raw['created_utc'], orDefault(raw['created'], '')), { maxLen: 40, field: 'created_utc', path }) || now;
  const resistanceBasis = cleanBasis(orDefault(raw['resistance_basis'], BASIS_LEGACY), BASIS_LEGACY, path + '.resistance_basis');
  const basisNote = cleanText(orDefault(raw['basis_note'], ''), { maxLen: MAX_NOTES_LENGTH, field: 'basis_note', path });
  const compat = jsonCleanDict(orDefault(raw['compat'], orDefault(raw['compatibility'], {})), 'revision.compat', 128 * 1024, path + '.compat') as JsonObject;
  const linkedModel = jsonCleanDict(raw['linked_model'], 'revision.linked_model', 64 * 1024, path + '.linked_model') as JsonObject;
  const computedDigest = pointsDigest(points);
  const storedDigest = raw['data_digest'];
  if (storedDigest !== null && storedDigest !== undefined && storedDigest !== '') {
    if (typeof storedDigest !== 'string' || storedDigest !== computedDigest) {
      throw new SensorValidationError('digest_mismatch', 'data_digest mismatch for revision ' + (displayVersion || revisionId), path + '.data_digest');
    }
  }
  const computedRange = usableRangeFor(points);
  const storedRange = raw['usable_range'];
  const rangeIsEmpty = storedRange === null || storedRange === undefined || (isPlainObject(storedRange) && Object.keys(storedRange).length === 0);
  if (!rangeIsEmpty && !rangesEqual(storedRange, computedRange)) {
    throw new SensorValidationError('range_mismatch', 'usable_range mismatch for revision ' + (displayVersion || revisionId), path + '.usable_range');
  }
  return {
    revision_id: revisionId,
    display_version: displayVersion,
    label,
    calibration_id: calibrationId,
    method,
    direction_code: directionCode,
    direction_raw: directionRaw,
    input_unit_r: inputUnitR,
    input_unit_p: inputUnitP,
    unit_r: STORAGE_UNIT_R,
    unit_p: STORAGE_UNIT_P,
    points,
    usable_range: computedRange,
    data_digest: computedDigest,
    source_name: sourceName,
    source_date: sourceDate,
    created_utc: createdUtc,
    notes,
    resistance_basis: resistanceBasis,
    basis_note: basisNote,
    compat,
    linked_model: linkedModel,
    extra: pickExtras(raw, REVISION_KNOWN) as ExtraFields,
  };
}

/** ZH: 修订 -> 桌面 JSON 形状（旧口径默认不写新键，保持旧导出稳定）。 EN: Revision -> desktop JSON shape (legacy basis omits new keys, keeping old exports stable). */
export function serializeRevision(rev: SensorRevision): JsonObject {
  const out: JsonObject = { ...(cloneJsonStrict(rev.extra, 'revision.extra') as JsonObject) };
  out['revision_id'] = rev.revision_id;
  out['display_version'] = rev.display_version;
  out['label'] = rev.label;
  out['calibration_id'] = rev.calibration_id;
  out['method'] = rev.method;
  out['direction_code'] = rev.direction_code;
  out['direction_raw'] = rev.direction_raw;
  out['input_unit_r'] = rev.input_unit_r;
  out['input_unit_p'] = rev.input_unit_p;
  out['unit_r'] = rev.unit_r;
  out['unit_p'] = rev.unit_p;
  out['points'] = rev.points.map((p) => [p[0], p[1]]);
  out['usable_range'] = {
    resistance_ohm: [rev.usable_range.resistance_ohm[0], rev.usable_range.resistance_ohm[1]],
    pressure_kpa: [rev.usable_range.pressure_kpa[0], rev.usable_range.pressure_kpa[1]],
  };
  out['data_digest'] = rev.data_digest;
  out['source_name'] = rev.source_name;
  out['source_date'] = rev.source_date;
  out['created_utc'] = rev.created_utc;
  out['notes'] = rev.notes;
  if (rev.resistance_basis && rev.resistance_basis !== BASIS_LEGACY) out['resistance_basis'] = rev.resistance_basis;
  if (rev.basis_note) out['basis_note'] = rev.basis_note;
  if (Object.keys(rev.compat).length > 0) out['compat'] = cloneJsonStrict(rev.compat, 'revision.compat');
  if (Object.keys(rev.linked_model).length > 0) out['linked_model'] = cloneJsonStrict(rev.linked_model, 'revision.linked_model');
  return out;
}

// ---------------------------------------------------------------------------
// Combos | ZH: 使用组合
// ---------------------------------------------------------------------------
const COMBO_KNOWN = [
  'combo_id', 'name', 'revision_id', 'curve_basis', 'wiring', 'geometry', 'path', 'compensation',
  'compatibility', 'adapter', 'note', 'created_utc', 'updated_utc', 'last_used_utc',
];

interface ComboContext {
  revisions: SensorRevision[];
  now: string;
  ids: IdGenerator;
}

function parseCombo(rawInput: unknown, ctx: ComboContext, path: string): SensorCombo {
  if (!isPlainObject(rawInput)) throw new SensorValidationError('combo_invalid', 'Combo must be an object', path);
  const raw = rawInput;
  const revMap = new Map(ctx.revisions.map((r) => [r.revision_id, r]));
  const ridRaw = raw['revision_id'];
  const rid = ridRaw === null || ridRaw === undefined || ridRaw === '' ? '' : String(ridRaw).trim();
  if (rid && !revMap.has(rid)) throw new SensorValidationError('combo_revision_missing', 'Combo references missing revision: ' + rid, path + '.revision_id');
  const rev = rid ? revMap.get(rid) : undefined;
  const expectedBasis: ResistanceBasis = rev ? rev.resistance_basis : BASIS_LEGACY;
  const basisIn = raw['curve_basis'];
  let curveBasis: ResistanceBasis;
  if (basisIn === null || basisIn === undefined || basisIn === '') {
    curveBasis = expectedBasis;
  } else {
    curveBasis = cleanBasis(basisIn, BASIS_LEGACY, path + '.curve_basis');
    if (curveBasis !== expectedBasis) {
      throw new SensorValidationError('basis_invalid', 'Combo curve_basis ' + curveBasis + ' does not match revision basis ' + expectedBasis, path + '.curve_basis');
    }
  }
  const wiring = cleanWiringRef(raw['wiring'], path + '.wiring');
  const geometry = cleanGeometryRef(raw['geometry'], path + '.geometry');
  const extPath = cleanPath(raw['path'], path + '.path');
  const compensation = cleanCompensation(raw['compensation'], path + '.compensation', extPath, curveBasis);
  const compatibility = cleanConditions(raw['compatibility'], 'combo.compatibility', path + '.compatibility');
  const comboId = cleanText(orDefault(raw['combo_id'], ''), { maxLen: 120, field: 'combo_id', path }) || 'combo-' + ctx.ids.hex32();
  const name = cleanText(orDefault(raw['name'], ''), { maxLen: MAX_NAME_LENGTH, field: 'combo.name', path: path + '.name' });
  const adapter = cleanText(
    orDefault(raw['adapter'], orDefault(wiring.adapter, '')),
    { maxLen: MAX_TEXT_FIELD, field: 'combo.adapter', path: path + '.adapter' },
  );
  const note = cleanText(orDefault(raw['note'], ''), { maxLen: MAX_NOTES_LENGTH, field: 'combo.note', path: path + '.note' });
  const createdUtc = cleanText(orDefault(raw['created_utc'], ctx.now), { maxLen: 40, field: 'combo.created_utc', path: path + '.created_utc' });
  const updatedUtc = cleanText(orDefault(raw['updated_utc'], ctx.now), { maxLen: 40, field: 'combo.updated_utc', path: path + '.updated_utc' });
  const lastUsedUtc = cleanText(orDefault(raw['last_used_utc'], ''), { maxLen: 40, field: 'combo.last_used_utc', path: path + '.last_used_utc' });
  return {
    combo_id: comboId,
    name,
    revision_id: rid,
    curve_basis: curveBasis,
    wiring,
    geometry,
    path: extPath,
    compensation,
    compatibility,
    adapter,
    note,
    created_utc: createdUtc,
    updated_utc: updatedUtc,
    last_used_utc: lastUsedUtc,
    extra: pickExtras(raw, COMBO_KNOWN) as ExtraFields,
  };
}

export function serializeCombo(c: SensorCombo): JsonObject {
  const out: JsonObject = { ...(cloneJsonStrict(c.extra, 'combo.extra') as JsonObject) };
  out['combo_id'] = c.combo_id;
  out['name'] = c.name;
  out['revision_id'] = c.revision_id;
  out['curve_basis'] = c.curve_basis;
  out['wiring'] = serializeWiringRef(c.wiring);
  out['geometry'] = cloneJsonStrict(c.geometry, 'combo.geometry');
  out['path'] = serializePath(c.path);
  out['compensation'] = serializeCompensation(c.compensation);
  out['compatibility'] = cloneJsonStrict(c.compatibility, 'combo.compatibility');
  out['adapter'] = c.adapter;
  out['note'] = c.note;
  out['created_utc'] = c.created_utc;
  out['updated_utc'] = c.updated_utc;
  out['last_used_utc'] = c.last_used_utc;
  return out;
}

function parseCombos(raw: unknown, ctx: ComboContext, path: string): SensorCombo[] {
  if (raw === null || raw === undefined) return [];
  if (!Array.isArray(raw)) throw new SensorValidationError('combo_invalid', 'combos must be an array', path);
  if (raw.length === 0) return [];
  if (raw.length > MAX_COMBOS) throw new SensorValidationError('combo_limit', 'Too many combos: ' + raw.length + ' > ' + MAX_COMBOS, path);
  const out: SensorCombo[] = [];
  const seen = new Set<string>();
  for (let i = 0; i < raw.length; i++) {
    const combo = parseCombo(raw[i], ctx, path + '[' + i + ']');
    if (seen.has(combo.combo_id)) throw new SensorValidationError('combo_duplicate', 'Duplicate combo_id: ' + combo.combo_id, path + '[' + i + '].combo_id');
    seen.add(combo.combo_id);
    out.push(combo);
  }
  return out;
}

// ---------------------------------------------------------------------------
// Zero-load baseline and line resistances | ZH: 无载基线与线阻（仅记录）
// ---------------------------------------------------------------------------
const ZERO_LOAD_KNOWN = ['state', 'active_version_id', 'versions', 'note'];
const ZERO_VERSION_KNOWN = ['version_id', 'label', 'acquired_utc', 'recorded_utc', 'source', 'explicit', 'units', 'conditions', 'applicability', 'note', 'overrange', 'range_ohm', 'baseline', 'auto_subtract'];
const ZERO_POINT_KNOWN = ['sensor_row', 'sensor_col', 'r_ohm', 'r_min', 'r_max'];

function cleanZeroLoad(rawInput: unknown, rows: number | null, cols: number | null, path: string, ids: IdGenerator): ZeroLoad | null {
  if (rawInput === null || rawInput === undefined) return null;
  if (!isPlainObject(rawInput)) throw new SensorValidationError('zero_load_invalid', 'zero_load must be an object', path);
  if (Object.keys(rawInput).length === 0) return null;
  const raw = rawInput;
  const versionsRaw = orDefault(raw['versions'], []);
  if (!Array.isArray(versionsRaw)) throw new SensorValidationError('zero_load_invalid', 'zero_load.versions must be an array', path + '.versions');
  if (versionsRaw.length > MAX_ZERO_LOAD_VERSIONS) {
    throw new SensorValidationError('object_too_large', 'zero_load has more than ' + MAX_ZERO_LOAD_VERSIONS + ' versions', path + '.versions');
  }
  const versions: ZeroLoadVersion[] = [];
  const seenIds = new Set<string>();
  for (let vi = 0; vi < versionsRaw.length; vi++) {
    const itemRaw = versionsRaw[vi];
    const vp = path + '.versions[' + vi + ']';
    if (!isPlainObject(itemRaw)) throw new SensorValidationError('zero_load_invalid', 'zero_load version must be an object', vp);
    const item = itemRaw;
    if (!pyTruthy(item['explicit'])) throw new SensorValidationError('zero_load_explicit_required', 'zero_load version must be explicit (explicit=true)', vp + '.explicit');
    const vid = cleanText(orDefault(item['version_id'], ''), { maxLen: 120, field: 'zero_load.version_id', path: vp }) || 'z-' + ids.hex32();
    if (seenIds.has(vid)) throw new SensorValidationError('duplicate_id', 'Duplicate zero_load version_id: ' + vid, vp + '.version_id');
    seenIds.add(vid);
    let rangeOhm: [number, number] | null = null;
    const rngRaw = item['range_ohm'];
    if (rngRaw !== null && rngRaw !== undefined && !(Array.isArray(rngRaw) && rngRaw.length === 0)) {
      if (!Array.isArray(rngRaw) || rngRaw.length !== 2) throw new SensorValidationError('zero_load_invalid', 'range_ohm must be null or [min, max]', vp + '.range_ohm');
      const lo = finiteNum(rngRaw[0], 'range_ohm.min', { minValue: 0, path: vp })!;
      const hi = finiteNum(rngRaw[1], 'range_ohm.max', { minValue: 0, path: vp })!;
      if (lo > hi) throw new SensorValidationError('zero_load_invalid', 'range_ohm min > max', vp + '.range_ohm');
      rangeOhm = [lo, hi];
    }
    const baselineRaw = orDefault(item['baseline'], []);
    if (!Array.isArray(baselineRaw)) throw new SensorValidationError('zero_load_invalid', 'baseline must be an array', vp + '.baseline');
    if (baselineRaw.length > MAX_ZERO_LOAD_BASELINE) {
      throw new SensorValidationError('object_too_large', 'zero_load baseline exceeds ' + MAX_ZERO_LOAD_BASELINE + ' points', vp + '.baseline');
    }
    const baseline: ZeroLoadBaselinePoint[] = [];
    const seenPts = new Set<string>();
    for (let pi = 0; pi < baselineRaw.length; pi++) {
      const ptRaw = baselineRaw[pi];
      const pp = vp + '.baseline[' + pi + ']';
      if (!isPlainObject(ptRaw)) throw new SensorValidationError('zero_load_invalid', 'baseline point must be an object', pp);
      const pt = ptRaw;
      const sr = pt['sensor_row'];
      const sc = pt['sensor_col'];
      if (!isInteger(sr) || !isInteger(sc)) throw new SensorValidationError('zero_load_invalid', 'baseline sensor_row/sensor_col must be integers', pp);
      if (sr < 1 || sc < 1 || sr > MAX_ARRAY_SIDE || sc > MAX_ARRAY_SIDE) throw new SensorValidationError('zero_load_invalid', 'baseline sensor coordinate out of range', pp);
      if ((rows !== null && sr > rows) || (cols !== null && sc > cols)) throw new SensorValidationError('zero_load_invalid', 'baseline sensor coordinate exceeds device array size', pp);
      const pk = 'R' + sr + 'C' + sc;
      if (seenPts.has(pk)) throw new SensorValidationError('duplicate_id', 'Duplicate zero_load baseline point: ' + pk, pp);
      seenPts.add(pk);
      const rOhm = finiteNum(pt['r_ohm'], 'r_ohm', { minValue: 0, path: pp })!;
      const rMin = finiteNum(pt['r_min'], 'r_min', { allowNone: true, minValue: 0, path: pp });
      const rMax = finiteNum(pt['r_max'], 'r_max', { allowNone: true, minValue: 0, path: pp });
      if (rMin !== null && rMax !== null && rMin > rMax) throw new SensorValidationError('zero_load_invalid', 'baseline r_min > r_max', pp);
      baseline.push({
        sensor_row: sr,
        sensor_col: sc,
        r_ohm: rOhm,
        r_min: rMin,
        r_max: rMax,
        extra: pickExtras(pt, ZERO_POINT_KNOWN) as ExtraFields,
      });
    }
    versions.push({
      version_id: vid,
      label: cleanText(orDefault(item['label'], ''), { maxLen: MAX_LABEL_LENGTH, field: 'zero_load.label', path: vp }),
      acquired_utc: cleanText(orDefault(item['acquired_utc'], ''), { maxLen: 40, field: 'zero_load.acquired_utc', path: vp }),
      recorded_utc: cleanText(orDefault(item['recorded_utc'], ''), { maxLen: 40, field: 'zero_load.recorded_utc', path: vp }),
      source: cleanText(orDefault(item['source'], 'explicit_no_pressure_acquisition'), { maxLen: 160, field: 'zero_load.source', path: vp }),
      explicit: true,
      units: STORAGE_UNIT_R,
      conditions: cleanConditions(item['conditions'], 'zero_load.conditions', vp + '.conditions'),
      applicability: cleanText(orDefault(item['applicability'], ''), { maxLen: 400, field: 'zero_load.applicability', path: vp }),
      note: cleanText(orDefault(item['note'], ''), { maxLen: MAX_NOTES_LENGTH, field: 'zero_load.note', path: vp }),
      overrange: boolField(item, 'overrange', false),
      range_ohm: rangeOhm,
      baseline,
      auto_subtract: false,
      extra: pickExtras(item, ZERO_VERSION_KNOWN) as ExtraFields,
    });
  }
  let active = cleanText(orDefault(raw['active_version_id'], ''), { maxLen: 120, field: 'zero_load.active_version_id', path });
  let state: 'recorded' | 'unknown';
  if (versions.length > 0) {
    state = 'recorded';
    if (active) {
      if (!seenIds.has(active)) throw new SensorValidationError('zero_load_invalid', 'active_version_id does not exist: ' + active, path + '.active_version_id');
    } else {
      active = versions[versions.length - 1]!.version_id;
    }
  } else {
    state = 'unknown';
    active = '';
  }
  return {
    state,
    active_version_id: active,
    versions,
    note: cleanText(orDefault(raw['note'], ''), { maxLen: MAX_NOTES_LENGTH, field: 'zero_load.note', path }),
    extra: pickExtras(raw, ZERO_LOAD_KNOWN) as ExtraFields,
  };
}

export function serializeZeroLoad(zl: ZeroLoad): JsonObject {
  const out: JsonObject = { ...(cloneJsonStrict(zl.extra, 'zero_load.extra') as JsonObject) };
  out['state'] = zl.state;
  out['active_version_id'] = zl.active_version_id;
  out['versions'] = zl.versions.map((v) => {
    const vo: JsonObject = { ...(cloneJsonStrict(v.extra, 'zero_load.version.extra') as JsonObject) };
    vo['version_id'] = v.version_id;
    vo['label'] = v.label;
    vo['acquired_utc'] = v.acquired_utc;
    vo['recorded_utc'] = v.recorded_utc;
    vo['source'] = v.source;
    vo['explicit'] = true;
    vo['units'] = STORAGE_UNIT_R;
    vo['conditions'] = cloneJsonStrict(v.conditions, 'zero_load.conditions');
    vo['applicability'] = v.applicability;
    vo['note'] = v.note;
    vo['overrange'] = v.overrange;
    vo['range_ohm'] = v.range_ohm === null ? null : [v.range_ohm[0], v.range_ohm[1]];
    vo['baseline'] = v.baseline.map((p) => {
      const po: JsonObject = { ...(cloneJsonStrict(p.extra, 'zero_load.baseline.extra') as JsonObject) };
      po['sensor_row'] = p.sensor_row;
      po['sensor_col'] = p.sensor_col;
      po['r_ohm'] = p.r_ohm;
      po['r_min'] = p.r_min;
      po['r_max'] = p.r_max;
      return po;
    });
    vo['auto_subtract'] = false;
    return vo;
  });
  out['note'] = zl.note;
  return out;
}

const LINE_R_KNOWN = ['unit', 'method', 'terminals', 'measured_utc', 'source', 'note', 'rows', 'cols', 'state'];
const LINE_ITEM_KNOWN = ['line', 'ohm', 'method', 'terminals', 'note'];

function cleanLineResistances(rawInput: unknown, rows: number | null, cols: number | null, path: string): LineResistances | null {
  if (rawInput === null || rawInput === undefined) return null;
  if (!isPlainObject(rawInput)) throw new SensorValidationError('line_r_invalid', 'line_resistances must be an object', path);
  if (Object.keys(rawInput).length === 0) return null;
  const raw = rawInput;
  const outerMethod = cleanText(orDefault(raw['method'], ''), { maxLen: 160, field: 'line_resistances.method', path });
  const outerTerminals = cleanText(orDefault(raw['terminals'], ''), { maxLen: 200, field: 'line_resistances.terminals', path });
  const measuredUtc = cleanText(orDefault(raw['measured_utc'], ''), { maxLen: 40, field: 'line_resistances.measured_utc', path });
  const source = basename(orDefault(raw['source'], ''));
  const note = cleanText(orDefault(raw['note'], ''), { maxLen: MAX_NOTES_LENGTH, field: 'line_resistances.note', path });
  let anyEntry = false;
  const groups: { rows: LineResistanceItem[]; cols: LineResistanceItem[] } = { rows: [], cols: [] };
  for (const [group, limit] of [['rows', rows], ['cols', cols]] as const) {
    const gp = path + '.' + group;
    const itemsIn = orDefault(raw[group], []);
    if (!Array.isArray(itemsIn)) throw new SensorValidationError('line_r_invalid', 'line_resistances.' + group + ' must be an array', gp);
    if (itemsIn.length > MAX_ARRAY_SIDE) throw new SensorValidationError('object_too_large', 'line_resistances.' + group + ' has too many items', gp);
    const items: LineResistanceItem[] = [];
    const seen = new Set<number>();
    for (let i = 0; i < itemsIn.length; i++) {
      const itemRaw = itemsIn[i];
      const ip = gp + '[' + i + ']';
      if (!isPlainObject(itemRaw)) throw new SensorValidationError('line_r_invalid', 'line resistance item must be an object', ip);
      const item = itemRaw;
      const line = item['line'];
      if (!isInteger(line) || line < 1 || line > MAX_ARRAY_SIDE) throw new SensorValidationError('line_r_line_invalid', 'Invalid line number: ' + String(line), ip + '.line');
      if (limit !== null && line > limit) throw new SensorValidationError('line_r_line_invalid', 'Line ' + line + ' exceeds device size ' + limit, ip + '.line');
      if (seen.has(line)) throw new SensorValidationError('duplicate_id', 'Duplicate ' + group + ' line: ' + line, ip + '.line');
      seen.add(line);
      anyEntry = true;
      items.push({
        line,
        ohm: finiteNum(item['ohm'], 'line_resistances.ohm', { minValue: 0, path: ip })!,
        method: cleanText(orDefault(item['method'], outerMethod), { maxLen: 160, field: 'line_resistances.method', path: ip }),
        terminals: cleanText(orDefault(item['terminals'], outerTerminals), { maxLen: 200, field: 'line_resistances.terminals', path: ip }),
        note: cleanText(orDefault(item['note'], ''), { maxLen: 400, field: 'line_resistances.note', path: ip }),
        extra: pickExtras(item, LINE_ITEM_KNOWN) as ExtraFields,
      });
    }
    items.sort((a, b) => a.line - b.line);
    groups[group] = items;
  }
  if (!anyEntry) return null;
  return {
    unit: STORAGE_UNIT_R,
    method: outerMethod,
    terminals: outerTerminals,
    measured_utc: measuredUtc,
    source,
    note,
    rows: groups.rows,
    cols: groups.cols,
    state: 'recorded',
    extra: pickExtras(raw, LINE_R_KNOWN) as ExtraFields,
  };
}

export function serializeLineResistances(lr: LineResistances): JsonObject {
  const out: JsonObject = { ...(cloneJsonStrict(lr.extra, 'line_resistances.extra') as JsonObject) };
  out['unit'] = STORAGE_UNIT_R;
  out['method'] = lr.method;
  out['terminals'] = lr.terminals;
  out['measured_utc'] = lr.measured_utc;
  out['source'] = lr.source;
  out['note'] = lr.note;
  const ser = (items: LineResistanceItem[]): JsonValue[] => items.map((it) => {
    const io: JsonObject = { ...(cloneJsonStrict(it.extra, 'line_resistance.extra') as JsonObject) };
    io['line'] = it.line;
    io['ohm'] = it.ohm;
    io['method'] = it.method;
    io['terminals'] = it.terminals;
    io['note'] = it.note;
    return io;
  });
  out['rows'] = ser(lr.rows);
  out['cols'] = ser(lr.cols);
  out['state'] = 'recorded';
  return out;
}

// ---------------------------------------------------------------------------
// Device parsing / building | ZH: 器件解析与构造
// ---------------------------------------------------------------------------
const DEVICE_KNOWN = [
  'schema_version', 'kind', 'device_id', 'name', 'model', 'vendor', 'batch', 'serial', 'tags', 'notes',
  'array_rows', 'array_cols', 'created_utc', 'updated_utc', 'default_revision_id', 'archived', 'archived_utc',
  'revisions', 'short_code', 'adapter', 'profile_version', 'zero_load', 'line_resistances', 'combos',
];

function parseProfileVersion(value: unknown, path: string): number {
  if (value === null || value === undefined || value === '' || value === 0 || value === '0') return 0;
  if (typeof value === 'boolean') throw new SensorValidationError('object_invalid', 'profile_version must be an integer', path);
  let pv: number;
  if (typeof value === 'number') {
    if (!Number.isFinite(value)) throw new SensorValidationError('object_invalid', 'profile_version must be an integer', path);
    pv = Math.trunc(value);
  } else if (typeof value === 'string' && /^[+-]?\d+$/.test(value.trim())) {
    pv = Number.parseInt(value.trim(), 10);
  } else {
    throw new SensorValidationError('object_invalid', 'profile_version must be an integer', path);
  }
  if (pv < 0 || pv > 100) throw new SensorValidationError('object_invalid', 'profile_version out of range 0..100', path);
  return pv;
}

function nextDisplayVersion(used: Set<string>): string {
  let n = used.size + 1;
  while (used.has('v' + n)) n++;
  return 'v' + n;
}

/**
 * ZH: 解析并严格校验一份器件文档对象（对应桌面 _device_from_dict + _build_device）。
 * EN: Parse and strictly validate a device document object (desktop _device_from_dict + _build_device).
 */
export function parseDevice(rawInput: unknown, options: CoreOptions = {}): SensorDevice {
  if (!isPlainObject(rawInput)) throw new SensorValidationError('device_not_object', 'Device document must be an object', 'device');
  const raw = rawInput;
  const schema = raw['schema_version'];
  if (!isInteger(schema)) throw new SensorValidationError('schema_missing', 'schema_version is required and must be an integer', 'device.schema_version');
  if (schema !== DEVICE_SCHEMA_VERSION) {
    throw new UnsupportedSchemaError('Unsupported device schema_version: ' + schema + ' (expected ' + DEVICE_SCHEMA_VERSION + ')', 'device.schema_version');
  }
  if (raw['kind'] !== DEVICE_KIND) {
    throw new SensorValidationError('unknown_file_kind', 'Unknown device kind: ' + String(raw['kind']), 'device.kind');
  }
  const ids = resolveIds(options);
  const now = resolveNow(options);
  const deviceId = canonicalUuid(raw['device_id'], 'device_id', 'device.device_id');
  if (!Array.isArray(raw['revisions'])) throw new SensorValidationError('revisions_required', 'revisions must be an array', 'device.revisions');
  const revsRaw = raw['revisions'];
  if (revsRaw.length > MAX_REVISIONS) {
    throw new SensorValidationError('too_many_revisions', 'Too many revisions: ' + revsRaw.length + ' > ' + MAX_REVISIONS, 'device.revisions');
  }
  const rawPv = raw['profile_version'];
  const nonzeroPvMarker = !(rawPv === null || rawPv === undefined || rawPv === '' || rawPv === 0 || rawPv === '0');
  const emptyMarker = nonzeroPvMarker || pyTruthy(raw['short_code']) || pyTruthy(raw['zero_load']) || pyTruthy(raw['line_resistances']) || pyTruthy(raw['combos']);
  if (revsRaw.length === 0 && !emptyMarker) {
    throw new SensorValidationError('revisions_required', 'At least one revision is required for legacy devices', 'device.revisions');
  }
  const parsedRevs: SensorRevision[] = [];
  for (let i = 0; i < revsRaw.length; i++) {
    parsedRevs.push(parseRevision(revsRaw[i], options, 'device.revisions[' + i + ']', i));
  }
  const name = cleanText(raw['name'], { maxLen: MAX_NAME_LENGTH, field: 'name', allowEmpty: false, path: 'device' });
  const rows = cleanArrayDim(raw['array_rows'] ?? null, 'array_rows', 'device');
  const cols = cleanArrayDim(raw['array_cols'] ?? null, 'array_cols', 'device');
  if ((rows === null) !== (cols === null)) throw new SensorValidationError('array_dims_pair', 'array_rows and array_cols must both be set or both be null', 'device');
  const shortCode = cleanShortCode(orDefault(raw['short_code'], ''));
  const adapter = cleanText(orDefault(raw['adapter'], ''), { maxLen: MAX_TEXT_FIELD, field: 'adapter', path: 'device' });
  let profileVersion = parseProfileVersion(rawPv, 'device.profile_version');
  const hasProfileFields = Boolean(shortCode) || pyTruthy(raw['adapter']) || pyTruthy(raw['zero_load']) || pyTruthy(raw['line_resistances']) || pyTruthy(raw['combos']);
  if (profileVersion === 0 && hasProfileFields) profileVersion = PROFILE_VERSION;

  // Assign/reject revision identity and display versions (desktop _build_device). | ZH: 分配/校验修订 ID 与显示版本。
  const revIds = new Set<string>();
  const versions = new Set<string>();
  const finalizedRevs: SensorRevision[] = [];
  for (let i = 0; i < parsedRevs.length; i++) {
    let rev = parsedRevs[i]!;
    let rid = rev.revision_id || 'rev-' + ids.hex32();
    if (revIds.has(rid)) throw new SensorValidationError('duplicate_revision_id', 'Duplicate revision_id: ' + rid, 'device.revisions[' + i + '].revision_id');
    revIds.add(rid);
    let dv = rev.display_version;
    if (!dv) dv = nextDisplayVersion(versions);
    if (versions.has(dv)) throw new SensorValidationError('duplicate_display_version', 'Duplicate display_version: ' + dv, 'device.revisions[' + i + '].display_version');
    versions.add(dv);
    if (rid !== rev.revision_id || dv !== rev.display_version) rev = { ...rev, revision_id: rid, display_version: dv };
    finalizedRevs.push(rev);
  }
  if (finalizedRevs.length === 0 && profileVersion < 1) {
    throw new SensorValidationError('revisions_required', 'At least one revision is required for legacy devices', 'device.revisions');
  }
  let defaultId = cleanText(orDefault(raw['default_revision_id'], ''), { maxLen: 120, field: 'default_revision_id', path: 'device' });
  if (finalizedRevs.length === 0) {
    if (defaultId) throw new SensorValidationError('default_revision_missing', 'default_revision_id set without revisions: ' + defaultId, 'device.default_revision_id');
    defaultId = '';
  } else {
    if (!defaultId) defaultId = finalizedRevs[0]!.revision_id;
    if (!revIds.has(defaultId)) throw new SensorValidationError('default_revision_missing', 'default_revision_id not found: ' + defaultId, 'device.default_revision_id');
  }
  const zeroLoad = cleanZeroLoad(raw['zero_load'], rows, cols, 'device.zero_load', ids);
  const lineResistances = cleanLineResistances(raw['line_resistances'], rows, cols, 'device.line_resistances');
  const combos = parseCombos(raw['combos'], { revisions: finalizedRevs, now, ids }, 'device.combos');
  const createdUtc = cleanText(orDefault(raw['created_utc'], now), { maxLen: 40, field: 'created_utc', path: 'device' });
  const updatedUtc = cleanText(orDefault(raw['updated_utc'], now), { maxLen: 40, field: 'updated_utc', path: 'device' });
  const archived = boolField(raw, 'archived', false);
  const archivedUtc = cleanText(orDefault(raw['archived_utc'], ''), { maxLen: 40, field: 'archived_utc', path: 'device' });
  const device: SensorDevice = {
    schema_version: DEVICE_SCHEMA_VERSION,
    kind: DEVICE_KIND,
    device_id: deviceId,
    name,
    model: cleanOptionalText(raw, 'model', MAX_TEXT_FIELD, 'model', 'device'),
    vendor: cleanOptionalText(raw, 'vendor', MAX_TEXT_FIELD, 'vendor', 'device'),
    batch: cleanOptionalText(raw, 'batch', MAX_TEXT_FIELD, 'batch', 'device'),
    serial: cleanOptionalText(raw, 'serial', MAX_TEXT_FIELD, 'serial', 'device'),
    tags: cleanTags(orDefault(raw['tags'], []), 'device.tags'),
    notes: cleanOptionalText(raw, 'notes', MAX_NOTES_LENGTH, 'notes', 'device'),
    array_rows: rows,
    array_cols: cols,
    created_utc: createdUtc,
    updated_utc: updatedUtc,
    default_revision_id: defaultId,
    archived,
    archived_utc: archivedUtc,
    revisions: finalizedRevs,
    short_code: shortCode,
    adapter,
    profile_version: profileVersion,
    zero_load: zeroLoad,
    line_resistances: lineResistances,
    combos,
    extra: pickExtras(raw, DEVICE_KNOWN) as ExtraFields,
  };
  return device;
}

/** ZH: 器件 -> 桌面 JSON 形状（可选清空归档状态；导出时桌面会写 archived=false）。 EN: Device -> desktop JSON shape (optionally clearing archive state; desktop export writes archived=false). */
export function serializeDevice(device: SensorDevice, opts: { clearArchive?: boolean } = {}): JsonObject {
  const out: JsonObject = { ...(cloneJsonStrict(device.extra, 'device.extra') as JsonObject) };
  out['schema_version'] = DEVICE_SCHEMA_VERSION;
  out['kind'] = DEVICE_KIND;
  out['device_id'] = device.device_id;
  out['name'] = device.name;
  out['model'] = device.model;
  out['vendor'] = device.vendor;
  out['batch'] = device.batch;
  out['serial'] = device.serial;
  out['tags'] = [...device.tags];
  out['notes'] = device.notes;
  out['array_rows'] = device.array_rows;
  out['array_cols'] = device.array_cols;
  out['created_utc'] = device.created_utc;
  out['updated_utc'] = device.updated_utc;
  out['default_revision_id'] = device.default_revision_id;
  out['archived'] = opts.clearArchive ? false : device.archived;
  out['archived_utc'] = opts.clearArchive ? '' : device.archived_utc;
  out['revisions'] = device.revisions.map(serializeRevision);
  if (device.short_code) out['short_code'] = device.short_code;
  if (device.adapter) out['adapter'] = device.adapter;
  if (device.profile_version) out['profile_version'] = device.profile_version;
  if (device.zero_load) out['zero_load'] = serializeZeroLoad(device.zero_load);
  if (device.line_resistances) out['line_resistances'] = serializeLineResistances(device.line_resistances);
  if (device.combos.length > 0) out['combos'] = device.combos.map(serializeCombo);
  return out;
}

// ---------------------------------------------------------------------------
// Create device / profile | ZH: 新建器件/样片
// ---------------------------------------------------------------------------
export interface CreateDeviceInput {
  deviceId?: string;
  name: string;
  revisions?: Array<SensorRevision | RevisionInput>;
  defaultRevisionId?: string;
  model?: string;
  vendor?: string;
  batch?: string;
  serial?: string;
  tags?: string[];
  notes?: string;
  arrayRows?: number | null;
  arrayCols?: number | null;
  createdUtc?: string;
  updatedUtc?: string;
  archived?: boolean;
  archivedUtc?: string;
  shortCode?: string;
  adapter?: string;
  profileVersion?: number;
  zeroLoad?: unknown;
  lineResistances?: unknown;
  combos?: unknown[];
  extras?: ExtraFields;
}

function isSensorRevisionLike(value: unknown): value is SensorRevision {
  return isPlainObject(value) && typeof value['data_digest'] === 'string' && 'usable_range' in value && 'resistance_basis' in value && 'extra' in value;
}

function revisionDocsFromInput(revisions: CreateDeviceInput['revisions'], options: CoreOptions): JsonObject[] {
  if (!revisions) return [];
  const out: JsonObject[] = [];
  for (let i = 0; i < revisions.length; i++) {
    const rev = revisions[i]!;
    if (isSensorRevisionLike(rev)) out.push(serializeRevision(rev));
    else out.push(serializeRevision(createRevision(rev as RevisionInput, options)));
  }
  return out;
}

function buildRawDeviceDoc(input: CreateDeviceInput, options: CoreOptions, opts: { allowEmpty: boolean; forceProfileVersion?: number; autoShortCode?: boolean }): JsonObject {
  const ids = resolveIds(options);
  const now = resolveNow(options);
  const extras = input.extras ? cleanExtras(input.extras, 'extras') : {};
  const revisions = revisionDocsFromInput(input.revisions, options);
  let pv: number | undefined;
  if (opts.forceProfileVersion !== undefined) pv = opts.forceProfileVersion;
  else if (input.profileVersion !== undefined) pv = input.profileVersion;
  let shortCode = input.shortCode;
  if (shortCode === undefined && opts.autoShortCode) {
    shortCode = nextShortCode(options.existingShortCodes ?? []);
  }
  const doc: Record<string, unknown> = { ...extras };
  doc['schema_version'] = DEVICE_SCHEMA_VERSION;
  doc['kind'] = DEVICE_KIND;
  doc['device_id'] = input.deviceId !== undefined ? input.deviceId : ids.uuid();
  doc['name'] = input.name;
  doc['model'] = input.model ?? '';
  doc['vendor'] = input.vendor ?? '';
  doc['batch'] = input.batch ?? '';
  doc['serial'] = input.serial ?? '';
  doc['tags'] = input.tags ?? [];
  doc['notes'] = input.notes ?? '';
  doc['array_rows'] = input.arrayRows ?? null;
  doc['array_cols'] = input.arrayCols ?? null;
  doc['created_utc'] = input.createdUtc ?? now;
  doc['updated_utc'] = input.updatedUtc ?? now;
  doc['default_revision_id'] = input.defaultRevisionId ?? '';
  doc['archived'] = input.archived ?? false;
  doc['archived_utc'] = input.archivedUtc ?? '';
  doc['revisions'] = revisions;
  if (shortCode !== undefined) doc['short_code'] = shortCode;
  if (input.adapter !== undefined) doc['adapter'] = input.adapter;
  if (pv !== undefined) doc['profile_version'] = pv;
  if (input.zeroLoad !== undefined) doc['zero_load'] = input.zeroLoad;
  if (input.lineResistances !== undefined) doc['line_resistances'] = input.lineResistances;
  if (input.combos !== undefined) doc['combos'] = input.combos;
  void opts.allowEmpty;
  return doc as JsonObject;
}

/**
 * ZH: 新建并校验器件（对应桌面 create_device 的严格构造；不允许无曲线，除非带 profile 标记/字段）。
 * EN: Create and validate a device (strict construction like desktop create_device; resistance-only requires profile marker/fields).
 */
export function createDevice(input: CreateDeviceInput, options: CoreOptions = {}): SensorDevice {
  return parseDevice(buildRawDeviceDoc(input, options, { allowEmpty: false }), options);
}

export interface CreateProfileInput extends Omit<CreateDeviceInput, 'revisions' | 'profileVersion'> {
  revision?: SensorRevision | RevisionInput;
  curve?: RevisionInput | SensorRevision;
  shortCode?: string;
  existingShortCodes?: string[];
}

/**
 * ZH: 新建传感器样片（对应桌面 create_profile）：允许无曲线（仅电阻），不伪造修订；短号为空时自动分配；profile_version=1。
 * EN: Create a sensor profile (desktop create_profile): resistance-only allowed, never fabricates a revision; auto short code; profile_version=1.
 */
export function createProfile(input: CreateProfileInput, options: CoreOptions = {}): SensorDevice {
  if (input.curve !== undefined && input.revision !== undefined) {
    throw new SensorValidationError('combo_invalid', 'Provide either curve or revision, not both');
  }
  const rawRevs: Array<SensorRevision | RevisionInput> = [];
  if (input.curve !== undefined) {
    if (isSensorRevisionLike(input.curve)) rawRevs.push(input.curve);
    else rawRevs.push({ ...(input.curve as RevisionInput), displayVersion: (input.curve as RevisionInput).displayVersion ?? 'v1' });
  } else if (input.revision !== undefined) {
    rawRevs.push(input.revision);
  }
  const existing = [...(input.existingShortCodes ?? []), ...(options.existingShortCodes ?? [])];
  const { curve: _curve, revision: _revision, existingShortCodes: _existing, ...base } = input;
  void _curve; void _revision; void _existing;
  const shortCode = input.shortCode !== undefined && input.shortCode.trim() !== ''
    ? input.shortCode
    : nextShortCode(existing);
  return createDevice(
    { ...base, revisions: rawRevs, profileVersion: PROFILE_VERSION, shortCode },
    { ...options, existingShortCodes: existing },
  );
}

// ---------------------------------------------------------------------------
// Export | ZH: 导出
// ---------------------------------------------------------------------------
export interface ExportDeviceOptions extends CoreOptions {
  revisionIds?: string[];
  exportedUtc?: string;
  appVersion?: string;
}

function buildExport(device: SensorDevice, options: ExportDeviceOptions = {}): { envelope: DeviceExportEnvelope; text: string; deviceDoc: JsonObject; deviceBytes: number; textBytes: number } {
  let doc = serializeDevice(device, { clearArchive: true });
  if (options.revisionIds !== undefined) {
    const wanted = options.revisionIds.map((x) => String(x));
    for (const rid of wanted) {
      if (!device.revisions.some((r) => r.revision_id === rid)) {
        throw new SensorValidationError('revision_not_found', 'Revision not found for export subset: ' + rid, 'revision_ids');
      }
    }
    const keep = new Set(wanted);
    const keptRevs = device.revisions.filter((r) => keep.has(r.revision_id));
    if (keptRevs.length === 0) throw new SensorValidationError('revisions_required', 'Export subset keeps no revisions', 'revision_ids');
    const defaultId = keep.has(device.default_revision_id) ? device.default_revision_id : keptRevs[0]!.revision_id;
    doc['revisions'] = keptRevs.map(serializeRevision);
    doc['default_revision_id'] = defaultId;
    if (device.combos.length > 0) {
      const combos = device.combos.filter((c) => !c.revision_id || keep.has(c.revision_id));
      if (combos.length > 0) doc['combos'] = combos.map(serializeCombo);
      else delete doc['combos'];
    }
  }
  // Validate the exact payload again before export (no invalid payload leaves this function). | ZH: 导出前再次严格校验，避免导出非法内容。
  const parsed = parseDevice(doc, options);
  const deviceDoc = serializeDevice(parsed, { clearArchive: true });
  const deviceBytes = utf8ByteLength(pythonJsonStringify(deviceDoc, { sortKeys: false, ensureAscii: false, separators: 'compact' }));
  if (deviceBytes > MAX_DEVICE_FILE_BYTES) {
    throw new SensorValidationError('device_too_large', 'Device JSON exceeds ' + MAX_DEVICE_FILE_BYTES + ' bytes', 'device', { bytes: deviceBytes });
  }
  const envelope: DeviceExportEnvelope = {
    schema_version: EXPORT_SCHEMA_VERSION,
    kind: EXPORT_ENVELOPE_KIND,
    exported_utc: options.exportedUtc ?? options.now ?? utcNowIso(),
    app_version: options.appVersion ?? WEB_APP_VERSION,
    device: deviceDoc,
  };
  const text = JSON.stringify(envelope, null, 2) + '\n';
  const textBytes = utf8ByteLength(text);
  if (textBytes > MAX_EXPORT_BYTES) {
    throw new SensorValidationError('file_too_large', 'Export JSON exceeds ' + MAX_EXPORT_BYTES + ' bytes', 'export', { bytes: textBytes });
  }
  return { envelope, text, deviceDoc, deviceBytes, textBytes };
}

/** ZH: 导出为便携信封对象（kind=arrayreader.sensor.device_export, schema_version=1, device.kind=arrayreader.sensor.device）。 EN: Export a portable envelope object. */
export function exportDevice(device: SensorDevice, options: ExportDeviceOptions = {}): DeviceExportEnvelope {
  return buildExport(device, options).envelope;
}

/** ZH: 导出为格式化 JSON 文本（2 空格缩进 + 末尾 LF，同桌面 _atomic_write_json）。 EN: Export pretty JSON text (2-space indent + trailing LF, like desktop _atomic_write_json). */
export function exportDeviceText(device: SensorDevice, options: ExportDeviceOptions = {}): string {
  return buildExport(device, options).text;
}

// ---------------------------------------------------------------------------
// Import | ZH: 导入
// ---------------------------------------------------------------------------
export interface ParseDeviceOptions extends CoreOptions {
  maxDeviceBytes?: number;
  maxExportBytes?: number;
}

function parseJsonText(text: string): unknown {
  let source = text;
  if (source.charCodeAt(0) === 0xfeff) source = source.slice(1);
  try {
    return JSON.parse(source);
  } catch (exc) {
    throw new SensorImportError('invalid_json', 'Invalid JSON: ' + (exc instanceof Error ? exc.message : String(exc)));
  }
}

function inputToRaw(input: unknown, options: ParseDeviceOptions): { raw: unknown; bytes: number } {
  const maxExport = options.maxExportBytes ?? MAX_EXPORT_BYTES;
  if (typeof input === 'string') {
    const bytes = utf8ByteLength(input);
    if (bytes > maxExport) throw new SensorImportError('file_too_large', 'Import text exceeds ' + maxExport + ' bytes: ' + bytes);
    const raw = parseJsonText(input);
    assertJsonValue(raw, 'document');
    return { raw, bytes };
  }
  if (input instanceof Uint8Array) {
    const bytes = input.length;
    if (bytes > maxExport) throw new SensorImportError('file_too_large', 'Import file exceeds ' + maxExport + ' bytes: ' + bytes);
    let text: string;
    try {
      text = decodeUtf8Strict(input);
    } catch (exc) {
      throw new SensorImportError('bad_encoding', 'Import file is not valid UTF-8: ' + (exc instanceof Error ? exc.message : String(exc)));
    }
    const raw = parseJsonText(text);
    assertJsonValue(raw, 'document');
    return { raw, bytes };
  }
  if (input instanceof ArrayBuffer) {
    return inputToRaw(new Uint8Array(input), options);
  }
  if (input === null || typeof input !== 'object') {
    throw new SensorValidationError('device_not_object', 'Device document must be an object', 'device');
  }
  assertJsonValue(input, 'document');
  let bytes: number;
  try {
    bytes = utf8ByteLength(pythonJsonStringify(input, { sortKeys: false, ensureAscii: false, separators: 'compact' }));
  } catch (exc) {
    throw new SensorValidationError('invalid_json_value', 'Document is not strict JSON: ' + (exc instanceof Error ? exc.message : String(exc)));
  }
  if (bytes > maxExport) throw new SensorImportError('file_too_large', 'Import document exceeds ' + maxExport + ' bytes: ' + bytes);
  return { raw: input, bytes };
}

/**
 * ZH: 导入便携传感器 JSON（文本/字节/对象）。支持外层信封（arrayreader.sensor.device_export）与直接器件文档
 *     （arrayreader.sensor.device）；拒绝超限、坏 JSON、重名/冲突、摘要/范围不一致、悬空/重复 ID 等。
 *     纯函数；失败不修改任何状态（无半写）。
 * EN: Import portable sensor JSON (text/bytes/object). Accepts the export envelope or a direct device document;
 *     rejects oversize/JSON errors/duplicates/bad digests/dangling IDs etc. Pure function; failures leave no partial state.
 */
export function parseDeviceDocument(input: unknown, options: ParseDeviceOptions = {}): ParsedDeviceDocument {
  const maxDevice = options.maxDeviceBytes ?? MAX_DEVICE_FILE_BYTES;
  const { raw, bytes } = inputToRaw(input, options);
  if (!isPlainObject(raw)) throw new SensorValidationError('device_not_object', 'Document must be a JSON object', 'document');
  const kind = raw['kind'];
  if (kind === EXPORT_ENVELOPE_KIND) {
    const schema = raw['schema_version'];
    if (!isInteger(schema)) throw new SensorValidationError('schema_missing', 'schema_version is required and must be an integer', 'schema_version');
    if (schema !== EXPORT_SCHEMA_VERSION) {
      throw new UnsupportedSchemaError('Unsupported export schema_version: ' + schema + ' (expected ' + EXPORT_SCHEMA_VERSION + ')', 'schema_version');
    }
    const inner = raw['device'];
    if (!isPlainObject(inner)) throw new SensorValidationError('missing_device', 'Export envelope lacks a device object', 'device');
    const innerBytes = utf8ByteLength(pythonJsonStringify(inner, { sortKeys: false, ensureAscii: false, separators: 'compact' }));
    if (innerBytes > maxDevice) {
      throw new SensorImportError('device_too_large', 'Inner device JSON exceeds ' + maxDevice + ' bytes: ' + innerBytes);
    }
    const device = parseDevice(inner, options);
    const envRaw = raw;
    const asString = (v: unknown): string => (typeof v === 'string' ? v : v === null || v === undefined ? '' : String(v));
    const envelope: DeviceEnvelopeMeta = {
      schema_version: EXPORT_SCHEMA_VERSION,
      kind: EXPORT_ENVELOPE_KIND,
      exported_utc: asString(envRaw['exported_utc']),
      app_version: asString(envRaw['app_version']),
      extra: pickExtras(envRaw, ['schema_version', 'kind', 'exported_utc', 'app_version', 'device']) as ExtraFields,
    };
    return { device, envelope, source_kind: 'device_export', bytes, device_bytes: innerBytes };
  }
  if (bytes > maxDevice) {
    throw new SensorImportError('device_too_large', 'Device document exceeds ' + maxDevice + ' bytes: ' + bytes);
  }
  const device = parseDevice(raw, options);
  return { device, envelope: null, source_kind: 'device', bytes, device_bytes: bytes };
}

export type SafeParseResult =
  | { ok: true; value: ParsedDeviceDocument }
  | { ok: false; error: Error };

/** ZH: 不抛异常的导入封装（供预览/界面使用）。 EN: Non-throwing import wrapper for previews/UI. */
export function safeParseDeviceDocument(input: unknown, options: ParseDeviceOptions = {}): SafeParseResult {
  try {
    return { ok: true, value: parseDeviceDocument(input, options) };
  } catch (exc) {
    return { ok: false, error: exc instanceof Error ? exc : new Error(String(exc)) };
  }
}

/** ZH: 仅校验器件对象（不含信封），返回规范化器件或抛错。 EN: Validate a plain device object (no envelope) and return the normalized device. */
export function validateDeviceObject(raw: unknown, options: CoreOptions = {}): SensorDevice {
  return parseDevice(raw, options);
}

/** ZH: 器件内容的宽松相等比较（忽略导出时间/归档/创建更新时间），用于导入去重与回读校验。 EN: Loose device content equality ignoring export times/archive/created+updated, for dedupe and read-back checks. */
export function deviceContentMatches(a: SensorDevice, b: SensorDevice): boolean {
  const strip = (dev: SensorDevice): JsonObject => {
    const doc = serializeDevice(dev, { clearArchive: true });
    delete doc['created_utc'];
    delete doc['updated_utc'];
    const revs = doc['revisions'];
    if (Array.isArray(revs)) {
      doc['revisions'] = revs.map((r) => {
        const copy = { ...(r as JsonObject) };
        delete copy['created_utc'];
        return copy;
      });
    }
    return doc;
  };
  return JSON.stringify(strip(a)) === JSON.stringify(strip(b));
}

