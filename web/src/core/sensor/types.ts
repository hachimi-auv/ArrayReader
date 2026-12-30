// ArrayReader Web — sensor library interchange core.
// ZH: 传感器档案互通核心的数据模型。字段命名与桌面导出 JSON 一一对应（snake_case），
//     这样导入/导出、字段差异报告和桌面端保持一致，减少映射层出错的机会。
// EN: Data model for the sensor-library interoperability core. Field names mirror the
//     desktop export JSON (snake_case) one-to-one so import/export and field diffs stay
//     aligned with the desktop authority and no lossy rename layer is needed.

/** ZH: JSON 值（只允许严格 JSON 可表示的值）。 EN: JSON value (strict JSON only). */
export type JsonPrimitive = string | number | boolean | null;
export type JsonValue = JsonPrimitive | JsonValue[] | { [key: string]: JsonValue };
export type JsonObject = { [key: string]: JsonValue };

/** ZH: 未知附加字段；导入时保留，导出时原样写回（不与已知字段冲突）。 EN: Unknown extra fields preserved on import and written back verbatim on export. */
export type ExtraFields = Record<string, unknown>;

// ---------------------------------------------------------------------------
// Schema / format constants | ZH: 格式常量（与桌面 sensor_library.py 一致）
// ---------------------------------------------------------------------------
export const DEVICE_SCHEMA_VERSION = 1 as const;
export const EXPORT_SCHEMA_VERSION = 1 as const;
export const DEVICE_KIND = 'arrayreader.sensor.device' as const;
export const EXPORT_ENVELOPE_KIND = 'arrayreader.sensor.device_export' as const;
export const STATE_KIND = 'arrayreader.sensor.library_state' as const;

export const STORAGE_UNIT_R = 'Ω' as const;
export const STORAGE_UNIT_P = 'kPa' as const;

export const METHODS = ['pchip', 'linear'] as const;
export type SensorMethod = (typeof METHODS)[number];

/** ZH: 曲线方向（加载/卸载），与帧扫描方向 FWD/REV 完全不同。 EN: Curve direction (load/unload); completely distinct from frame scan direction FWD/REV. */
export const CURVE_DIRECTIONS = ['load', 'unload', 'unspecified', 'other'] as const;
export type CurveDirection = (typeof CURVE_DIRECTIONS)[number];

/** ZH: 帧扫描方向（协议 FWD/REV）；仅作采集元数据，压力换算与映射绝不据此换向。 EN: Frame scan direction (protocol FWD/REV); capture metadata only — pressure conversion and mapping never reorder for it. */
export const FRAME_DIRECTIONS = ['FWD', 'REV'] as const;
export type FrameDirection = (typeof FRAME_DIRECTIONS)[number];

export const RESISTANCE_BASES = [
  'legacy_unspecified',
  'raw_combo_with_path',
  'model_processed',
  'element_body',
] as const;
export type ResistanceBasis = (typeof RESISTANCE_BASES)[number];

export const BASIS_LEGACY: ResistanceBasis = 'legacy_unspecified';
export const BASIS_RAW_COMBO_WITH_PATH: ResistanceBasis = 'raw_combo_with_path';
export const BASIS_MODEL_PROCESSED: ResistanceBasis = 'model_processed';
export const BASIS_ELEMENT_BODY: ResistanceBasis = 'element_body';

export const PATH_COORDINATES = ['sensor', 'board_channel'] as const;
export type PathCoordinateSystem = (typeof PATH_COORDINATES)[number];

export const PATH_STATUSES = ['unknown', 'measured', 'compensation_enabled'] as const;
export type PathStatus = (typeof PATH_STATUSES)[number];

export const PATH_COMPONENT_KEYS = ['cable_ohm', 'adapter_ohm', 'contact_ohm', 'board_offset_ohm'] as const;
export type PathComponentKey = (typeof PATH_COMPONENT_KEYS)[number];

export const COMPONENT_STATES = ['unknown', 'measured'] as const;
export type ComponentState = (typeof COMPONENT_STATES)[number];

/** ZH: R16 质量码（与桌面 r16.QUALITY_CODES 一致）；只有 ok 参与压力换算。 EN: R16 quality codes (same as desktop r16.QUALITY_CODES); only 'ok' converts to pressure. */
export const QUALITY_CODES = ['ok', 'reserved', 'saturated', 'over_range', 'invalid'] as const;
export type QualityCode = (typeof QUALITY_CODES)[number];

export const WIRING_SOURCES = ['default', 'preset', 'manual', 'swipe', 'legacy_default'] as const;
export type WiringSource = (typeof WIRING_SOURCES)[number];

export const ZERO_LOAD_STATES = ['unknown', 'recorded'] as const;
export type ZeroLoadState = (typeof ZERO_LOAD_STATES)[number];

/** ZH: 当前桌面没有已验证的补偿模型（VALIDATED_COMPENSATION_MODELS 为空）；任何 enabled=true 都必须被拒绝。 EN: The desktop registry has no validated compensation model; any enabled=true must be rejected. */
export const VALIDATED_COMPENSATION_MODELS: Readonly<Record<string, unknown>> = Object.freeze({});

export const PROFILE_VERSION = 1 as const;
export const TARE_SCHEMA = 'arrayreader.sensor_profile.tare.v1' as const;
export const TARE_APPLIED_TO = 'derived_pressure_only' as const;

// ---------------------------------------------------------------------------
// Limits | ZH: 上限（对应桌面 sensor_library.py / wiring_map.py）
// ---------------------------------------------------------------------------
export const MAX_DEVICE_FILE_BYTES = 4 * 1024 * 1024;
export const MAX_EXPORT_BYTES = MAX_DEVICE_FILE_BYTES + 128 * 1024;
export const MAX_REVISIONS = 200;
export const MAX_POINTS_PER_REVISION = 20000;
export const MAX_NAME_LENGTH = 200;
export const MAX_LABEL_LENGTH = 120;
export const MAX_TAGS = 32;
export const MAX_TAG_LENGTH = 40;
export const MAX_NOTES_LENGTH = 4000;
export const MAX_ARRAY_SIDE = 4096;
export const MAX_TEXT_FIELD = 200;
export const SHORT_CODE_MAX = 24;
export const MAX_COMBOS = 64;
export const MAX_ZERO_LOAD_VERSIONS = 64;
export const MAX_ZERO_LOAD_BASELINE = 4096;
export const MAX_CONDITIONS_KEYS = 48;
export const MAX_WIRING_LINES = 127;
export const MAX_PRESET_BYTES = 1048576;

/** ZH: 设备内容摘要（device_content_digest）未在网页端实现：桌面 JSON 区分 int/float，JS 数字不保留该区分。 EN: Desktop device_content_digest is not reproduced: desktop JSON distinguishes int vs float while JS numbers do not. */
export const DEVICE_CONTENT_DIGEST_IMPLEMENTED = false;

// ---------------------------------------------------------------------------
// Revisions | ZH: 修订
// ---------------------------------------------------------------------------
/** ZH: 规范化点 [电阻 Ω, 压力 kPa]；按电导 G=1/R 升序。 EN: Normalized point [resistance Ω, pressure kPa], sorted by conductance G=1/R ascending. */
export type Point = [number, number];

export interface UsableRange {
  resistance_ohm: [number, number];
  pressure_kpa: [number, number];
}

export interface SensorRevision {
  revision_id: string;
  display_version: string;
  label: string;
  calibration_id: string;
  method: SensorMethod;
  direction_code: CurveDirection;
  direction_raw: string;
  /** ZH: 原始输入单位标签（仅元数据，点值已是 Ω/kPa）。 EN: Original input unit label (metadata only; points are already Ω/kPa). */
  input_unit_r: string;
  input_unit_p: string;
  unit_r: typeof STORAGE_UNIT_R;
  unit_p: typeof STORAGE_UNIT_P;
  points: Point[];
  usable_range: UsableRange;
  data_digest: string;
  source_name: string;
  source_date: string;
  created_utc: string;
  notes: string;
  resistance_basis: ResistanceBasis;
  basis_note: string;
  compat: JsonObject;
  linked_model: JsonObject;
  extra: ExtraFields;
}

// ---------------------------------------------------------------------------
// Profile / combo metadata | ZH: 档案组合元数据
// ---------------------------------------------------------------------------
export interface WiringRef {
  preset_id: string;
  preset_version: number | null;
  name: string;
  source: WiringSource;
  adapter: string;
  verified_utc: string;
  coordinate_system: 'sensor' | 'board_channel';
  snapshot: JsonObject | null;
  geometry: JsonObject;
  confirmed: boolean;
  note: string;
  extra: ExtraFields;
}

export interface PathComponent {
  state: ComponentState;
  value_ohm: number | null;
  source: string;
  note: string;
  extra: ExtraFields;
}

export interface ExternalPath {
  coordinate_system: PathCoordinateSystem;
  status: PathStatus;
  components: Record<PathComponentKey, PathComponent>;
  equivalent_series_ohm: number | null;
  source: string;
  measured_utc: string;
  note: string;
  applicability: JsonObject;
  extra: ExtraFields;
}

export interface Compensation {
  enabled: boolean;
  model_id: string;
  model_version: string;
  params: JsonObject;
  basis: ResistanceBasis;
  note: string;
  extra: ExtraFields;
}

export interface SensorCombo {
  combo_id: string;
  name: string;
  revision_id: string;
  curve_basis: ResistanceBasis;
  wiring: WiringRef;
  geometry: JsonObject;
  path: ExternalPath;
  compensation: Compensation;
  compatibility: JsonObject;
  adapter: string;
  note: string;
  created_utc: string;
  updated_utc: string;
  last_used_utc: string;
  extra: ExtraFields;
}

export interface ZeroLoadBaselinePoint {
  sensor_row: number;
  sensor_col: number;
  r_ohm: number;
  r_min: number | null;
  r_max: number | null;
  extra: ExtraFields;
}

export interface ZeroLoadVersion {
  version_id: string;
  label: string;
  acquired_utc: string;
  recorded_utc: string;
  source: string;
  explicit: true;
  units: typeof STORAGE_UNIT_R;
  conditions: JsonObject;
  applicability: string;
  note: string;
  overrange: boolean;
  range_ohm: [number, number] | null;
  baseline: ZeroLoadBaselinePoint[];
  auto_subtract: false;
  extra: ExtraFields;
}

export interface ZeroLoad {
  state: ZeroLoadState;
  active_version_id: string;
  versions: ZeroLoadVersion[];
  note: string;
  extra: ExtraFields;
}

export interface LineResistanceItem {
  line: number;
  ohm: number;
  method: string;
  terminals: string;
  note: string;
  extra: ExtraFields;
}

export interface LineResistances {
  unit: typeof STORAGE_UNIT_R;
  method: string;
  terminals: string;
  measured_utc: string;
  source: string;
  note: string;
  rows: LineResistanceItem[];
  cols: LineResistanceItem[];
  state: 'recorded';
  extra: ExtraFields;
}

// ---------------------------------------------------------------------------
// Device | ZH: 器件
// ---------------------------------------------------------------------------
export interface SensorDevice {
  schema_version: typeof DEVICE_SCHEMA_VERSION;
  kind: typeof DEVICE_KIND;
  device_id: string;
  name: string;
  model: string;
  vendor: string;
  batch: string;
  serial: string;
  tags: string[];
  notes: string;
  array_rows: number | null;
  array_cols: number | null;
  created_utc: string;
  updated_utc: string;
  default_revision_id: string;
  archived: boolean;
  archived_utc: string;
  revisions: SensorRevision[];
  short_code: string;
  adapter: string;
  profile_version: number;
  zero_load: ZeroLoad | null;
  line_resistances: LineResistances | null;
  combos: SensorCombo[];
  extra: ExtraFields;
}

export interface DeviceEnvelopeMeta {
  schema_version: typeof EXPORT_SCHEMA_VERSION;
  kind: typeof EXPORT_ENVELOPE_KIND;
  exported_utc: string;
  app_version: string;
  extra: ExtraFields;
}

export interface DeviceExportEnvelope {
  schema_version: typeof EXPORT_SCHEMA_VERSION;
  kind: typeof EXPORT_ENVELOPE_KIND;
  exported_utc: string;
  app_version: string;
  device: JsonObject;
}

export interface ParsedDeviceDocument {
  device: SensorDevice;
  envelope: DeviceEnvelopeMeta | null;
  source_kind: 'device_export' | 'device';
  /** ZH: 输入总字节数（UTF-8）。 EN: Total UTF-8 input byte size. */
  bytes: number;
  /** ZH: 内层设备紧凑 JSON 的 UTF-8 字节数。 EN: Compact UTF-8 byte size of the inner device JSON. */
  device_bytes: number;
}

// ---------------------------------------------------------------------------
// Temporary tare | ZH: 临时调零（只影响派生压力，不改原始电阻/曲线/线阻/R0）
// ---------------------------------------------------------------------------
export interface TemporaryTare {
  schema: typeof TARE_SCHEMA;
  active: boolean;
  scope: 'board_session';
  applied_to: typeof TARE_APPLIED_TO;
  raw_resistance_unmodified: true;
  writes_device: false;
  line_resistance_subtracted: false;
  zero_load_touched: false;
  explicit_no_pressure: true;
  mode: 'none' | 'manual' | 'current_frame';
  source: string;
  pressure_offset_kpa: number | null;
  point_offsets_kpa: Record<string, number>;
  baseline_ohm: Record<string, number>;
  captured_utc: string;
  label: string;
  point_count: number;
  invalid_count: number;
  median_pressure_offset_kpa: number | null;
  note: string;
}

// ---------------------------------------------------------------------------
// Small helpers shared by the modules | ZH: 模块共享小工具
// ---------------------------------------------------------------------------
/** ZH: 严格整数（排除布尔与非整数）。 EN: Strict integer (excludes booleans and non-integral numbers). */
export function isInteger(value: unknown): value is number {
  return typeof value === 'number' && Number.isInteger(value);
}

/** ZH: 有限数字（排除布尔）。 EN: Finite number (excludes booleans). */
export function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

/** ZH: 普通对象判断。 EN: Plain-object check. */
export function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (value === null || typeof value !== 'object' || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

/** ZH: 提取已知字段之外的未知字段。 EN: Pick unknown fields outside the known-key set. */
export function pickExtras(raw: Record<string, unknown>, knownKeys: readonly string[]): ExtraFields {
  const known = new Set(knownKeys);
  const out: ExtraFields = {};
  for (const key of Object.keys(raw)) {
    if (!known.has(key)) out[key] = raw[key];
  }
  return out;
}

/** ZH: 深拷贝 JSON 值（确保调用方输入不被修改）。 EN: Deep-clone a JSON value so caller input is never mutated. */
export function cloneJson<T>(value: T): T {
  if (value === null || typeof value !== 'object') return value;
  if (Array.isArray(value)) return value.map((item) => cloneJson(item)) as unknown as T;
  const out: Record<string, unknown> = {};
  for (const key of Object.keys(value as Record<string, unknown>)) {
    out[key] = cloneJson((value as Record<string, unknown>)[key]);
  }
  return out as T;
}
