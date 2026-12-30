// Built-in synthetic sensor samples and wiring presets (from isolated desktop fixtures).
// 内置合成样片与接线预设（来自隔离环境由当前桌面源码生成的真实导出，非真实用户数据）。
import sample9 from '../../assets/builtin-sensors/builtin_9x9_subset.json';
import sample12 from '../../assets/builtin-sensors/builtin_12x12_curve.json';
import sampleMulti from '../../assets/builtin-sensors/builtin_multirev_9x9.json';
import sampleResOnly from '../../assets/builtin-sensors/builtin_resistance_only.json';
import sample32 from '../../assets/builtin-sensors/builtin_32x32_interleaved.json';
import preset9 from '../../assets/builtin-presets/preset_9x9_subset.json';
import preset2x3 from '../../assets/builtin-presets/preset_2x3_asymmetric.json';
import preset32 from '../../assets/builtin-presets/preset_32x32_interleaved.json';
import {
  buildMapping, identityMapping, mappingOfWiringDocument, parseDeviceDocument, parseWiringPresetDocument,
  type ParsedWiringPreset, type SensorDevice, type WiringMapping
} from './index';
import type { WiringPresetRecord } from '../storage/db';

export interface BuiltinSensor {
  id: string;
  device: SensorDevice;
  builtin: true;
  sourceName: string;
  createdAt: string;
  updatedAt: string;
}

function parseBuiltin(raw: unknown, sourceName: string): BuiltinSensor | null {
  try {
    const parsed = parseDeviceDocument(raw);
    return {
      id: parsed.device.device_id,
      device: parsed.device,
      builtin: true,
      sourceName,
      createdAt: parsed.device.created_utc,
      updatedAt: parsed.device.updated_utc
    };
  } catch (error) {
    console.error('Builtin sensor invalid', sourceName, error);
    return null;
  }
}

export const BUILTIN_SENSORS: BuiltinSensor[] = [
  parseBuiltin(sample9, 'desktop_export:sample_9x9_subset'),
  parseBuiltin(sample12, 'desktop_export:sample_a_curve'),
  parseBuiltin(sampleMulti, 'desktop_export:sample_c_line_resistance_multi_revision'),
  parseBuiltin(sampleResOnly, 'desktop_export:sample_b_resistance_only'),
  parseBuiltin(sample32, 'desktop_export:sample_32x32_interleaved')
].filter((x): x is BuiltinSensor => x !== null);

function parseBuiltinPreset(raw: unknown): WiringPresetRecord | null {
  try {
    const parsed: ParsedWiringPreset = parseWiringPresetDocument(raw);
    const doc = (parsed as unknown as { raw?: Record<string, unknown> }).raw ?? (raw as Record<string, unknown>);
    const id = String(doc.id ?? parsed.id ?? 'preset');
    return {
      id,
      name: parsed.name ?? id,
      preset: doc,
      createdAt: String(doc.created_utc ?? ''),
      updatedAt: String(doc.modified_utc ?? doc.updated_utc ?? '')
    };
  } catch (error) {
    console.error('Builtin wiring preset invalid', error);
    return null;
  }
}

export const BUILTIN_WIRING_PRESETS: WiringPresetRecord[] = [preset9, preset2x3, preset32]
  .map(parseBuiltinPreset)
  .filter((x): x is WiringPresetRecord => x !== null);

/** 12×12 board → 9×9 sample asymmetric subset from the project prompt. */
export const SUBSET_9X9_ROWS: Array<number | null> = [2, 9, 4, 7, 1, null, 5, 6, null, 8, null, 3];
export const SUBSET_9X9_COLS: Array<number | null> = [5, 2, null, 7, 8, 3, 6, null, 1, 9, null, 4];

export function presetByName(name: 'identity12' | 'subset9x9' | 'identity32' | 'identityBoard'): WiringMapping | null {
  if (name === 'identity12') return identityMapping(12, 12, { boardId: 'l1_v1_mini', profileId: 'l1_v1_mini' });
  if (name === 'identity32') return identityMapping(32, 32, { boardId: 'sim32_virtual', profileId: '32x32_interleaved' });
  if (name === 'subset9x9') {
    try {
      return buildMapping({ boardRows: 12, boardCols: 12, row_to_sensor: SUBSET_9X9_ROWS, col_to_sensor: SUBSET_9X9_COLS, sensorRows: 9, sensorCols: 9, boardId: 'l1_v1_mini', mappingId: 'wp_syn_9x9', mappingVersion: 1 });
    } catch {
      return null;
    }
  }
  return null;
}

/**
 * Extract the mapping declared by a combo snapshot. Strict: never infers a mapping from array sizes.
 * A combo only counts as declared wiring when its snapshot carries board geometry equal to the live board,
 * sensor geometry equal to the sample, and either complete row/col arrays or an explicit channels list.
 * 只读取组合快照中明确声明的接线：板卡几何、样片几何、完整行列数组（或显式 channels），绝不按尺寸推断。
 */
export function mappingForCombo(device: SensorDevice, comboIndex: number, boardRows: number, boardCols: number): WiringMapping | null {
  const combo = device.combos[comboIndex];
  const raw = combo?.wiring?.snapshot;
  if (!raw || typeof raw !== 'object') return null;
  const snap = raw as Record<string, unknown>;
  const br = Number(snap.board_rows);
  const bc = Number(snap.board_cols);
  const sr = Number(snap.sensor_rows ?? device.array_rows);
  const sc = Number(snap.sensor_cols ?? device.array_cols);
  if (!Number.isInteger(br) || !Number.isInteger(bc) || br < 1 || bc < 1) return null;
  if (br !== boardRows || bc !== boardCols) return null;
  if (!Number.isInteger(sr) || !Number.isInteger(sc) || sr !== device.array_rows || sc !== device.array_cols) return null;
  let rowToSensor: Array<number | null> | null = null;
  let colToSensor: Array<number | null> | null = null;
  if (Array.isArray(snap.row_to_sensor) && Array.isArray(snap.col_to_sensor)) {
    rowToSensor = (snap.row_to_sensor as unknown[]).map((v) => (v === null ? null : Number(v)));
    colToSensor = (snap.col_to_sensor as unknown[]).map((v) => (v === null ? null : Number(v)));
  } else if (Array.isArray(snap.channels)) {
    const rows: Array<number | null> = new Array<number | null>(br).fill(null);
    const cols: Array<number | null> = new Array<number | null>(bc).fill(null);
    let found = false;
    for (const rawCh of snap.channels as Array<Record<string, unknown>>) {
      const b = Number(rawCh['board']);
      const group = String(rawCh['group'] ?? '');
      const state = String(rawCh['state'] ?? '');
      if (!Number.isInteger(b) || b < 1) continue;
      const target = state === 'mapped' && typeof rawCh['target'] === 'number' ? (rawCh['target'] as number) : null;
      if (group === 'row' && b <= br) { rows[b - 1] = target; found = true; }
      else if (group === 'col' && b <= bc) { cols[b - 1] = target; found = true; }
    }
    if (found) { rowToSensor = rows; colToSensor = cols; }
  }
  if (!rowToSensor || !colToSensor) return null;
  if (rowToSensor.length !== br || colToSensor.length !== bc) return null;
  try {
    return buildMapping({
      boardRows: br,
      boardCols: bc,
      row_to_sensor: rowToSensor,
      col_to_sensor: colToSensor,
      sensorRows: sr,
      sensorCols: sc,
      axisSwap: Boolean(snap.axis_swap),
      boardId: String(snap.board_id ?? combo.wiring.name ?? 'board'),
      profileId: snap.profile_id === null || snap.profile_id === undefined ? null : String(snap.profile_id),
      mappingId: String(snap.mapping_id ?? combo.wiring.preset_id ?? 'mapping'),
      mappingVersion: Number(snap.mapping_version ?? 1) || 1
    });
  } catch {
    return null;
  }
}

export function parsePresetRecord(record: WiringPresetRecord): { mapping: WiringMapping; name: string; id: string } | null {
  try {
    const parsed = parseWiringPresetDocument(record.preset);
    return { mapping: mappingOfWiringDocument(parsed), name: parsed.name ?? record.name, id: record.id };
  } catch {
    return null;
  }
}
