// Single serialization boundary for locally stored sensor records (Round 3).
// 本地存储的传感器档案单一序列化入口：IndexedDB 存外部交换格式（arrayreader.sensor.device），
// 读出时统一解析为内部模型；旧版内部模型记录按版本迁移，未知扩展字段保留、不再产生 extra.extra。
import { parseDeviceDocument, serializeDevice } from '../sensor';
import type { SensorDevice } from '../sensor/types';
import type { SensorRecord } from './db';

export const SENSOR_STORAGE_VERSION = 2;

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/**
 * Legacy (pre-Round-3) records stored the normalized internal model directly. Its `extra` objects
 * were then re-parsed as unknown fields on reload, producing nested `extra.extra`. Unwrap one
 * bug-era wrapper when the extras object contains only that wrapper, preserving real unknown
 * fields (including a field literally named `extra`). Only used for unversioned legacy records.
 */
function normalizeLegacyExtra(extra: unknown): Record<string, unknown> {
  if (!isPlainObject(extra)) return {};
  const keys = Object.keys(extra);
  // Bug-era first reload produced exactly { extra: <previous internal extras> }. Unwrap only that
  // single wrapper; an unknown external field literally named `extra` alongside others is kept.
  if (keys.length === 1 && keys[0] === 'extra' && isPlainObject(extra['extra'])) {
    return extra['extra'] as Record<string, unknown>;
  }
  return extra;
}
// Raw JSON sub-documents preserved verbatim (never interpreted as internal nodes).
const RAW_KEYS = new Set(['snapshot', 'geometry', 'compatibility', 'compat', 'linked_model', 'conditions', 'params', 'applicability']);

function migrateLegacyNode(node: unknown): void {
  if (Array.isArray(node)) {
    for (const item of node) migrateLegacyNode(item);
    return;
  }
  if (!isPlainObject(node)) return;
  if (isPlainObject(node['extra'])) node['extra'] = normalizeLegacyExtra(node['extra']);
  for (const [key, value] of Object.entries(node)) {
    if (key === 'extra' || RAW_KEYS.has(key)) continue;
    migrateLegacyNode(value);
  }
}

/** Internal record -> canonical external device document for IndexedDB. */
export function encodeSensorRecord(record: SensorRecord): SensorRecord {
  const device = record.device as SensorDevice;
  const external = JSON.parse(JSON.stringify(serializeDevice(device))) as Record<string, unknown>;
  return { ...record, storage_version: SENSOR_STORAGE_VERSION, device: external };
}

export interface DecodedSensorRecord {
  record: SensorRecord;
  /** True when an unversioned legacy record was migrated; caller should persist the result. */
  migrated: boolean;
}

/** IndexedDB record -> internal model. Version 2 parses the external device; unversioned records migrate. */
export function decodeSensorRecordFromStorage(raw: SensorRecord): DecodedSensorRecord {
  if (!raw || typeof raw !== 'object' || !raw.device || typeof raw.device !== 'object') {
    throw new Error('stored sensor record is missing a device object');
  }
  if (raw.storage_version === SENSOR_STORAGE_VERSION) {
    const parsed = parseDeviceDocument(raw.device);
    return { record: { ...raw, storage_version: SENSOR_STORAGE_VERSION, device: parsed.device }, migrated: false };
  }
  const legacy = JSON.parse(JSON.stringify(raw.device)) as Record<string, unknown>;
  migrateLegacyNode(legacy);
  let device: SensorDevice;
  try {
    device = parseDeviceDocument(serializeDevice(legacy as unknown as SensorDevice)).device;
  } catch (legacyError) {
    // Last-resort compatibility: an unversioned record may already be an external document.
    try {
      device = parseDeviceDocument(raw.device).device;
    } catch {
      throw legacyError;
    }
  }
  return { record: { ...raw, storage_version: SENSOR_STORAGE_VERSION, device }, migrated: true };
}