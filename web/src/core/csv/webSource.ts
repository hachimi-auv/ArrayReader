// Build desktop-compatible arrayreader.recording/1 archives and CSV sources from browser recordings.
// 将浏览器录制元数据/帧/温度转换为桌面兼容录制归档，并适配 CSV 核心；导入桌面记录也走此路径。
import {
  archiveToZip, createRecordingCsvSource, packDataFrame, codesToPayload, RecordingError,
  anomaliesFromDict, anomaliesToDict, boardV11FromDict, boardV11ToDict, identityDocFromBoard,
  profileStatusFromDict, profileStatusToDict, sessionV11FromDict, sessionV11ToDict,
  type RecordingArchive, type RecordingIndexEntry, type RecordingTempEvent
} from '../recording';
import {
  createCurrentFrameSource, type CsvSource, type CsvTempEntry
} from './source';
import type {
  BoardSnapshot, FrozenMapping, ProfileStatusSnapshot, RecordingAnomalies, RecordingMeta,
  SessionSnapshot, StoredFrame, TempEventRecord
} from '../../app/domain';
import type { SensorDevice, SensorRevision } from '../sensor';
import { mappingOfWiringDocument, parseWiringPresetDocument } from '../sensor';

export const WEB_META_SCHEMA = 'arrayreader.web.recording/1';

type Dict = Record<string, unknown>;
const isRecord = (v: unknown): v is Dict => typeof v === 'object' && v !== null && !Array.isArray(v);

function uuidShort(): string {
  try {
    const b = new Uint8Array(4);
    crypto.getRandomValues(b);
    return Array.from(b).map((x) => x.toString(16).padStart(2, '0')).join('');
  } catch {
    return Math.random().toString(16).slice(2, 10).padEnd(8, '0');
  }
}

export function isoFromEpochUs(us: number): string {
  const d = new Date(us / 1000);
  if (Number.isNaN(d.getTime())) return new Date().toISOString();
  return d.toISOString().replace(/\.\d{3}Z$/, 'Z');
}

function directionString(code: number | string): 'FWD' | 'REV' {
  if (typeof code === 'string') return code.toUpperCase() === 'REV' ? 'REV' : 'FWD';
  return code === 2 ? 'REV' : 'FWD';
}

function sessionRate(session: SessionSnapshot): number {
  return session.ackMhz || session.requestedMhz;
}

/** Invert board→sensor maps and build the CSV-core mapping object. */
export function csvMappingFromFrozen(mapping: FrozenMapping | null): Dict | null {
  if (!mapping) return null;
  const sensorRowToBoard: Array<number | null> = new Array(mapping.sensorRows).fill(null);
  const sensorColToBoard: Array<number | null> = new Array(mapping.sensorCols).fill(null);
  mapping.rowToSensor.forEach((target, bi) => {
    if (target !== null && target >= 1 && target <= mapping.sensorRows) sensorRowToBoard[target - 1] = bi + 1;
  });
  mapping.colToSensor.forEach((target, bi) => {
    if (target !== null && target >= 1 && target <= mapping.sensorCols) sensorColToBoard[target - 1] = bi + 1;
  });
  const unusedRows: number[] = [];
  const unusedCols: number[] = [];
  mapping.rowToSensor.forEach((t, i) => { if (t === null) unusedRows.push(i + 1); });
  mapping.colToSensor.forEach((t, i) => { if (t === null) unusedCols.push(i + 1); });
  const complete = !sensorRowToBoard.includes(null) && !sensorColToBoard.includes(null);
  const device = isRecord(mapping.sensorDevice) ? (mapping.sensorDevice as unknown as SensorDevice) : null;
  const sensorMeta = device
    ? {
      id: device.short_code || device.device_id,
      short_id: device.short_code || device.device_id,
      device_id: device.device_id,
      label: device.name,
      rows: mapping.sensorRows,
      cols: mapping.sensorCols,
      model: device.model,
      batch: device.batch
    }
    : {
      id: mapping.sensorId,
      short_id: mapping.sensorId,
      label: mapping.sensorName,
      rows: mapping.sensorRows,
      cols: mapping.sensorCols
    };
  return {
    schema: 'arrayreader.array_geometry.v1',
    mapping_version: 1,
    version: 1,
    source: mapping.wiringSource ?? 'manual',
    name: mapping.comboName || mapping.sensorName,
    direction: '',
    board_rows: mapping.boardRows,
    board_cols: mapping.boardCols,
    sensor_rows: mapping.sensorRows,
    sensor_cols: mapping.sensorCols,
    axis_swap: false,
    mapping_complete: complete,
    row_to_sensor: [...mapping.rowToSensor],
    col_to_sensor: [...mapping.colToSensor],
    sensor_row_to_board: sensorRowToBoard,
    sensor_col_to_board: sensorColToBoard,
    unused_board_rows: unusedRows,
    unused_board_cols: unusedCols,
    sensor: sensorMeta,
    wiring: {
      preset_id: mapping.wiringPresetId ?? '',
      name: mapping.comboName || '',
      adapter: device?.adapter ?? ''
    }
  };
}

/** Build recording-time calibration snapshot for CSV pressure conversion. */
export function calibrationFromFrozen(mapping: FrozenMapping | null, direction = 'FWD'): Dict | null {
  if (!mapping) return null;
  const device = isRecord(mapping.sensorDevice) ? (mapping.sensorDevice as unknown as SensorDevice) : null;
  if (!device) return null;
  const rev: SensorRevision | undefined = device.revisions.find((r) => r.revision_id === mapping.revisionId)
    ?? device.revisions.find((r) => r.revision_id === device.default_revision_id)
    ?? device.revisions[0];
  if (!rev || !Array.isArray(rev.points) || rev.points.length < 2) return null;
  return {
    sensor_id: device.short_code || device.device_id,
    version: rev.display_version || rev.revision_id,
    method: rev.method,
    direction,
    unit_p: 'kPa',
    points: rev.points.map((p) => [Number(p[0]), Number(p[1])])
  };
}

function sensorContextFromFrozen(mapping: FrozenMapping | null, calibration: Dict | null, direction: string): Dict {
  if (!mapping) {
    return {
      schema: 'arrayreader.sensor_context/1',
      sensor: {},
      profile: {},
      curve: { present: false, method: null, point_count: 0, source: 'recording-time calibration snapshot' },
      wiring: {},
      path: { present: false, note: 'no sensor/path data recorded' },
      compensation: { enabled: false, applied: false }
    };
  }
  const device = isRecord(mapping.sensorDevice) ? (mapping.sensorDevice as unknown as SensorDevice) : null;
  const combo = device?.combos.find((c) => c.combo_id === mapping.comboId);
  const mapped = csvMappingFromFrozen(mapping)!;
  const rev = device?.revisions.find((r) => r.revision_id === mapping.revisionId);
  const sensor = isRecord(mapped['sensor']) ? mapped['sensor'] : {};
  return {
    schema: 'arrayreader.sensor_context/1',
    mapping: mapped,
    sensor,
    profile: device
      ? { id: device.device_id, version: device.profile_version, name: device.name, board_id: device.adapter }
      : { id: mapping.sensorId, version: '', name: mapping.sensorName, board_id: '' },
    curve: calibration
      ? {
        present: true,
        sensor_id: calibration['sensor_id'],
        version: calibration['version'],
        method: calibration['method'],
        direction,
        point_count: Array.isArray(calibration['points']) ? calibration['points'].length : 0,
        source: 'recording-time calibration snapshot'
      }
      : { present: false, method: null, point_count: 0, source: 'recording-time calibration snapshot' },
    wiring: {
      preset_id: mapping.wiringPresetId ?? combo?.wiring.preset_id ?? '',
      version: RevVersion(combo?.wiring.preset_version),
      name: combo?.name ?? mapping.comboName,
      connector: '',
      adapter: combo?.adapter ?? device?.adapter ?? '',
      source: mapping.wiringSource ?? 'manual'
    },
    path: combo
      ? {
        present: combo.path.status !== 'unknown',
        status: combo.path.status,
        cable_ohm: combo.path.components.cable_ohm.value_ohm,
        adapter_ohm: combo.path.components.adapter_ohm.value_ohm,
        contact_ohm: combo.path.components.contact_ohm.value_ohm,
        board_offset_ohm: combo.path.components.board_offset_ohm.value_ohm,
        note: 'recorded line/path data only; never subtracted from exported resistance'
      }
      : { present: false, note: 'no external path data recorded' },
    compensation: {
      enabled: Boolean(combo?.compensation.enabled),
      applied: false,
      model: combo?.compensation.model_id || null,
      version: combo?.compensation.model_version || null
    },
    curve_basis: combo?.curve_basis,
    revision_id: rev?.revision_id ?? mapping.revisionId
  };
}

function RevVersion(v: number | null | undefined): string {
  return v === null || v === undefined ? '' : String(v);
}

function infoFromMeta(meta: RecordingMeta): Dict {
  const board = meta.board;
  const role = board.role ?? 1;
  const identity = identityDocFromBoard(board);
  return {
    minor: board.protocolMinor,
    role,
    model: board.model,
    uid_hex: '',
    boot: board.boot ?? 0,
    rows: board.rows,
    cols: board.cols,
    fmt: 1,
    map_id: board.mapId,
    max_acq: 0,
    max_port: 0,
    caps: 0,
    app_version: board.firmwareVersion ?? null,
    hw_revision: board.hardwareVersion ?? null,
    version_state: board.firmwareVersion ? 'valid' : 'missing',
    version_problem: '',
    temp_sources: meta.tempSources ?? [],
    temp_problem: '',
    bidir: null,
    bidir_problem: '',
    tlvs_hex: [],
    data_len: 2 * board.rows * board.cols,
    // V1.1 identity document (only when recorded; old web archives omit the key).
    ...(identity ? { identity } : {})
  };
}

/** Build the manifest used by CSV core and archive export. */
export function buildWebManifest(meta: RecordingMeta): Dict {
  if (meta.desktopManifest) return JSON.parse(JSON.stringify(meta.desktopManifest)) as Dict;
  const board = meta.board;
  const session = meta.session;
  const direction = directionString(session.direction);
  const calibration = calibrationFromFrozen(meta.mapping, direction);
  const source = meta.simulated ? 'sim' : 'serial';
  const info = infoFromMeta(meta);
  const boardV11 = boardV11ToDict(board);
  const sessionV11 = sessionV11ToDict(session, board);
  const anomalies = anomaliesToDict(meta.anomalies);
  const profileStatus = profileStatusToDict(meta.profileStatus);
  const counts = {
    frames: meta.frameCount,
    gaps: meta.anomalies?.droppedFrames ?? meta.droppedFrames ?? 0,
    duplicates: 0,
    stale: 0,
    bad_crc: 0,
    temp_events: meta.tempSources.length ? 0 : 0,
    index_rows: meta.frameCount,
    data_frames: meta.frameCount
  };
  const boardDoc: Dict = {
    key: source + ':' + (board.model === 65281 ? 'sim32' : board.model === 1 ? 'l1' : 'board') + ':' + board.key,
    board_id: board.modelLabel,
    model: board.model,
    source,
    alias: board.label,
    uid_hex: '',
    direction,
    ...(board.firmwareVersion !== undefined && board.firmwareVersion !== null ? { app_version: board.firmwareVersion } : {}),
    ...(board.hardwareVersion !== undefined && board.hardwareVersion !== null ? { hw_revision: board.hardwareVersion, revision: board.hardwareVersion } : {}),
    ...boardV11,
  };
  const sessionDoc: Dict = {
    started_utc: session.startedUtc,
    mhz_req: session.requestedMhz,
    mhz_ack: session.ackMhz,
    mode: session.mode,
    direction,
    direction_code: session.direction,
    source,
    sid: session.sid,
    ...(board.boot !== undefined && board.boot !== null ? { boot: board.boot } : {}),
    ...sessionV11,
  };
  const manifest: Dict = {
    schema: 'arrayreader.recording/1',
    status: 'complete',
    created_utc: meta.createdAt,
    ended_utc: meta.endedAt ?? meta.createdAt,
    app_version: '1.0.0',
    board: boardDoc,
    session: sessionDoc,
    info_by_role: { [String(board.role ?? 1)]: info },
    calibration,
    wiring: null,
    sensor_context: sensorContextFromFrozen(meta.mapping, calibration, direction),
    time_base: { host: 'monotonic_ns', device: 'microseconds_u32_wrapping' },
    counts,
    files: { frames: 'frames.bin', index: 'index.jsonl', temps: 'temps.jsonl' },
    recovery: { in_progress: false, recoverable_prefix: true }
  };
  if (anomalies) {
    manifest.anomalies = anomalies;
    if (anomalies.end_reason !== undefined) manifest.end_reason = anomalies.end_reason;
  }
  if (profileStatus) manifest.profile_status = profileStatus;
  return manifest;
}

function archiveTempsFromEvents(temps: TempEventRecord[], originEpochUs: number | null): RecordingTempEvent[] {
  const lastValid = new Map<number, { value: number | null; age: number | null }>();
  const sorted = [...temps].sort((a, b) => a.seq - b.seq);
  return sorted.map((t) => {
    const valid = t.status === 0;
    const age = valid ? ((t.receivedUs - t.sampleUs) >>> 0) : null;
    if (valid) lastValid.set(t.sourceId, { value: t.centiC, age });
    const prev = lastValid.get(t.sourceId);
    const entry: CsvTempEntry = {
      source_id: t.sourceId,
      kind: t.sourceKind,
      status: t.status,
      value_centi: valid ? t.centiC : null,
      sample_us: valid ? t.sampleUs : null,
      age_us: age,
      last_valid_value_centi: prev?.value ?? null,
      last_valid_age_us: prev?.age ?? null
    };
    // Temp events are aligned to the recording's first-frame epoch origin; independent event timeline.
    // 温度事件按录制首帧原点对齐，保持独立事件时间轴。
    const relEpochUs = originEpochUs !== null ? Math.max(0, Math.round(t.hostEpochUs - originEpochUs)) : Math.max(0, Math.round(t.hostRelUs));
    return {
      recvMonoNs: BigInt(relEpochUs) * 1000n,
      recvUnixNs: BigInt(Math.max(0, Math.round(t.hostEpochUs))) * 1000n,
      frameUs: t.receivedUs >>> 0,
      boot: t.boot,
      entries: [entry]
    };
  });
}

/** Build a full desktop-compatible archive from stored web frames. */
export function buildWebRecordingArchive(meta: RecordingMeta, frames: StoredFrame[], temps: TempEventRecord[] = []): RecordingArchive {
  const manifest = buildWebManifest(meta);
  if (Array.isArray(manifest['counts'])) manifest['counts'] = { frames: 0 };
  const counts = isRecord(manifest['counts']) ? manifest['counts'] : {};
  counts['frames'] = frames.length;
  counts['data_frames'] = frames.length;
  counts['index_rows'] = frames.length;
  counts['temp_events'] = temps.length;
  manifest['counts'] = counts;
  manifest['status'] = 'complete';
  manifest['schema'] = 'arrayreader.recording/1';
  const sid = meta.session.sid || 1;
  const chunks: Uint8Array[] = [];
  const index: RecordingIndexEntry[] = [];
  let offset = 0;
  for (const f of frames) {
    const blob = packDataFrame({ seq: f.seq, us: f.deviceUsRaw, payload: codesToPayload(f.codes), sid });
    chunks.push(blob);
    index.push({
      i: f.index,
      offset,
      len: blob.length,
      seq: f.seq,
      us: f.deviceUsRaw,
      recvMonoNs: BigInt(Math.max(0, Math.round(f.hostRelUs))) * 1000n,
      recvUnixNs: BigInt(Math.max(0, Math.round(f.hostEpochUs))) * 1000n
    });
    offset += blob.length;
  }
  const raw = new Uint8Array(offset);
  let pos = 0;
  for (const c of chunks) { raw.set(c, pos); pos += c.length; }
  const originEpochUs = frames.length > 0 ? frames[0]!.hostEpochUs : meta.firstHostEpochUs || null;
  return {
    schema: 'arrayreader.recording/1',
    manifest,
    frames: raw,
    index,
    temps: archiveTempsFromEvents(temps, originEpochUs),
    indexWarnings: [],
    store: null,
    name: meta.name,
    sourceKindLabel: meta.imported ? 'imported_record' : meta.status === 'saved' ? 'formal_record' : 'draft'
  };
}

export function buildWebRecordingCsvSource(meta: RecordingMeta, frames: StoredFrame[], temps: TempEventRecord[] = []): CsvSource {
  const archive = buildWebRecordingArchive(meta, frames, temps);
  return createRecordingCsvSource(archive, {
    name: meta.name,
    recordId: meta.id,
    sourceKindLabel: meta.imported ? 'imported_record' : meta.status === 'saved' ? 'formal_record' : 'draft'
  });
}

export interface CurrentFrameSourceArgs {
  codes: Uint16Array;
  frameIndex: number;
  seq: number;
  deviceUs: number;
  hostRelUs: number;
  hostEpochUs: number;
  board: BoardSnapshot;
  session: SessionSnapshot | null;
  mapping: FrozenMapping | null;
  name: string;
  recordId?: string;
  sourceKindLabel?: string;
  direction?: string;
  capturedUtc?: string;
  /** Optional V1.1 anomaly counters for the frozen snapshot. / 可选 V1.1 异常计数。 */
  anomalies?: RecordingAnomalies | null;
  /** Optional V1.1 0x89 profile-status snapshot for the frozen snapshot. / 可选 0x89 档位状态快照。 */
  profileStatus?: ProfileStatusSnapshot | null;
}

/** Frozen current-frame source: deep copies codes and injects mapping + recording-time calibration. */
export function buildCurrentFrameCsvSource(args: CurrentFrameSourceArgs): CsvSource {
  const b = args.board;
  const direction = args.direction ?? (args.session ? directionString(args.session.direction) : 'FWD');
  const calibration = calibrationFromFrozen(args.mapping, direction);
  const mapping = csvMappingFromFrozen(args.mapping);
  const source = args.board.simulated ? 'sim' : 'serial';
  const board: Dict = {
    key: source + ':' + b.key,
    board_id: b.modelLabel,
    model: b.model,
    source,
    alias: b.label,
    uid_hex: '',
    direction,
    ...(b.firmwareVersion !== undefined && b.firmwareVersion !== null ? { app_version: b.firmwareVersion } : {}),
    ...(b.hardwareVersion !== undefined && b.hardwareVersion !== null ? { hw_revision: b.hardwareVersion, revision: b.hardwareVersion } : {}),
    ...boardV11ToDict(b)
  };
  const session: Dict = args.session
    ? {
      started_utc: args.session.startedUtc,
      mhz_req: args.session.requestedMhz,
      mhz_ack: args.session.ackMhz,
      mode: args.session.mode,
      direction,
      direction_code: args.session.direction,
      source,
      sid: args.session.sid,
      ...(b.boot !== undefined && b.boot !== null ? { boot: b.boot } : {}),
      ...sessionV11ToDict(args.session, b)
    }
    : { direction, direction_code: direction === 'REV' ? 2 : 1, source };
  return createCurrentFrameSource({
    codes: args.codes,
    rows: b.rows,
    cols: b.cols,
    seq: args.seq,
    deviceUs: args.deviceUs,
    recvMonoNs: BigInt(Math.max(0, Math.round(args.hostRelUs))) * 1000n,
    recvUnixNs: BigInt(Math.max(0, Math.round(args.hostEpochUs))) * 1000n,
    frameIndex: args.frameIndex,
    direction,
    board,
    session,
    calibration,
    mapping,
    name: args.name,
    recordId: args.recordId ?? '',
    capturedUtc: args.capturedUtc ?? new Date().toISOString(),
    sourceKindLabel: args.sourceKindLabel ?? 'current_frame',
    anomalies: anomaliesToDict(args.anomalies) ?? null,
    profileStatus: profileStatusToDict(args.profileStatus) ?? null
  });
}

// ---------------------------------------------------------------------------
// Import desktop/web recording archives / 导入桌面与网页录制归档
// ---------------------------------------------------------------------------
export function mappingFromManifest(manifest: Dict): FrozenMapping | null {
  try {
    const sc = isRecord(manifest['sensor_context']) ? manifest['sensor_context'] : null;
    if (!sc) return null;
    const mapRaw = isRecord(sc['mapping']) ? sc['mapping'] : sc;
    if (!isRecord(mapRaw)) return null;
    const boardSize = isRecord(mapRaw['board_raw_size']) ? mapRaw['board_raw_size'] : {};
    let boardRows = Number(mapRaw['board_rows'] ?? boardSize['rows'] ?? 0);
    let boardCols = Number(mapRaw['board_cols'] ?? boardSize['cols'] ?? 0);
    const info = Object.values(isRecord(manifest['info_by_role']) ? manifest['info_by_role'] : {}).find(isRecord) as Dict | undefined;
    if ((!boardRows || !boardCols) && info) {
      boardRows = Number(info['rows'] ?? 0);
      boardCols = Number(info['cols'] ?? 0);
    }
    const sensor = isRecord(sc['sensor']) ? sc['sensor'] : {};
    const sensorRows = Number(mapRaw['sensor_rows'] ?? sensor['rows'] ?? 0);
    const sensorCols = Number(mapRaw['sensor_cols'] ?? sensor['cols'] ?? 0);
    if (!(boardRows > 0 && boardCols > 0 && sensorRows > 0 && sensorCols > 0)) return null;
    let rowToSensor: Array<number | null> | null = null;
    let colToSensor: Array<number | null> | null = null;
    if (Array.isArray(mapRaw['row_to_sensor'])) {
      rowToSensor = (mapRaw['row_to_sensor'] as unknown[]).map((v) => (v === null || v === undefined ? null : Number(v)));
      colToSensor = Array.isArray(mapRaw['col_to_sensor']) ? (mapRaw['col_to_sensor'] as unknown[]).map((v) => (v === null || v === undefined ? null : Number(v))) : null;
    } else if (Array.isArray(mapRaw['sensor_row_to_board'])) {
      const sr = mapRaw['sensor_row_to_board'] as unknown[];
      const scb = mapRaw['sensor_col_to_board'] as unknown[];
      rowToSensor = new Array(boardRows).fill(null);
      colToSensor = new Array(boardCols).fill(null);
      sr.forEach((b, si) => { if (b !== null && b !== undefined) rowToSensor![Number(b) - 1] = si + 1; });
      (scb ?? []).forEach((b, si) => { if (b !== null && b !== undefined) colToSensor![Number(b) - 1] = si + 1; });
    }
    if (!rowToSensor || !colToSensor || rowToSensor.length !== boardRows || colToSensor.length !== boardCols) return null;
    const mappingVersion = String(mapRaw['mapping_version'] ?? mapRaw['version'] ?? '1');
    const session = isRecord(manifest['session']) ? manifest['session'] : {};
    const direction = String(session['direction'] ?? 'FWD') === 'REV' ? 2 : 1;
    return {
      sensorId: String(sensor['device_id'] ?? sensor['id'] ?? 'imported'),
      sensorName: String(sensor['label'] ?? sensor['name'] ?? 'Imported sample'),
      revisionId: String(sc['revision_id'] ?? (isRecord(sc['curve']) ? sc['curve']['version'] : '') ?? ''),
      revisionLabel: String((isRecord(sc['curve']) ? sc['curve']['version'] : '') ?? ''),
      comboId: String((isRecord(sc['wiring']) ? sc['wiring']['preset_id'] : '') ?? ''),
      comboName: String((isRecord(sc['wiring']) ? sc['wiring']['name'] : '') ?? ''),
      sensorRows,
      sensorCols,
      boardRows,
      boardCols,
      rowToSensor,
      colToSensor,
      curveBasis: String(sc['curve_basis'] ?? ''),
      method: isRecord(sc['curve']) ? String(sc['curve']['method'] ?? '') : '',
      unitR: 'Ω',
      unitP: 'kPa',
      wiringSource: String((isRecord(sc['wiring']) ? sc['wiring']['source'] : '') ?? 'imported'),
      wiringPresetId: String((isRecord(sc['wiring']) ? sc['wiring']['preset_id'] : '') ?? ''),
      sensorDevice: null
    };
  } catch {
    return null;
  }
}

/** Convert an imported recording archive (desktop ZIP/dir or web archive) into local draft metadata + frames. */
export function importArchiveToLocal(archive: RecordingArchive, name?: string, sourceLabel?: string): { meta: RecordingMeta; frames: StoredFrame[]; temps: TempEventRecord[] } {
  const csvSource = createRecordingCsvSource(archive, { name: name ?? 'imported' });
  const entries = Array.from(csvSource.iterEntries());
  const baseMono = entries.length > 0 ? entries[0]!.recvMonoNs : 0n;
  const baseUnix = entries.length > 0 ? entries[0]!.recvUnixNs : 0n;
  const frames: StoredFrame[] = [];
  for (const e of entries) {
    const codes = csvSource.readCodes(e);
    const relUs = Number((e.recvMonoNs - baseMono) / 1000n);
    const epochUs = Number(e.recvUnixNs / 1000n);
    frames.push({ index: e.i, seq: e.seq, deviceUsRaw: e.us >>> 0, hostRelUs: relUs, hostEpochUs: epochUs, codes });
  }
  if (frames.length === 0) throw new RecordingError('empty_record', 'recording archive contains no frames');
  const manifest = archive.manifest;
  const info = Object.values(isRecord(manifest['info_by_role']) ? manifest['info_by_role'] : {}).find(isRecord) as Dict | undefined;
  const boardRaw = isRecord(manifest['board']) ? manifest['board'] : {};
  const sessionRaw = isRecord(manifest['session']) ? manifest['session'] : {};
  const dir = String(sessionRaw['direction'] ?? 'FWD') === 'REV' ? 2 : 1;
  const rows = csvSource.rows;
  const cols = csvSource.cols;
  const mapping = mappingFromManifest(manifest);
  const now = new Date();
  const id = 'rec_imp_' + now.getTime().toString(36) + '_' + uuidShort();
  const first = frames[0]!;
  const last = frames[frames.length - 1]!;
  const src = String(boardRaw['source'] ?? sessionRaw['source'] ?? '').toLowerCase();
  const simulated = src === 'sim' || Number(boardRaw['model'] ?? info?.['model'] ?? 0) === 0xff01;
  const model = Number(boardRaw['model'] ?? info?.['model'] ?? 0) || 0;
  // V1.1 metadata (optional; old desktop/web archives have none of these keys).
  // V1.1 元数据（可选；旧桌面/网页档案没有这些键）。
  const boardV11 = boardV11FromDict(boardRaw, info);
  if (boardV11.protocolVersion === undefined && typeof sessionRaw['strategy'] === 'string' && sessionRaw['strategy'] !== '') {
    boardV11.protocolVersion = '1.1';
  }
  const sessionV11 = sessionV11FromDict(sessionRaw, boardRaw);
  const anomalies = anomaliesFromDict(manifest['anomalies']);
  const profileStatus = profileStatusFromDict(manifest['profile_status']);
  const board: BoardSnapshot = {
    key: 'imported:' + id,
    label: String(boardRaw['alias'] ?? boardRaw['board_id'] ?? 'Imported recording'),
    model,
    modelLabel: String(boardRaw['board_id'] ?? (model === 1 ? 'L1' : model === 0xff01 ? 'SIM-SIM32' : 'Imported')),
    rows,
    cols,
    mapId: Number(info?.['map_id'] ?? 0) || 0,
    protocolMinor: Number(info?.['minor'] ?? 0) || 0,
    sourceKind: 'replay',
    simulated,
    role: Number(info?.['role'] ?? 1) || 1,
    firmwareVersion: info?.['app_version'] === null || info?.['app_version'] === undefined ? undefined : String(info['app_version']),
    hardwareVersion: info?.['hw_revision'] === null || info?.['hw_revision'] === undefined ? undefined : String(info['hw_revision']),
    boot: Number(info?.['boot'] ?? 0) || undefined,
    temperatureSourceKinds: Array.isArray(info?.['temp_sources']) ? (info!['temp_sources'] as Array<{ kind?: number }>).map((x) => Number(x.kind ?? 0)) : undefined,
    ...boardV11
  };
  const startedUtc = String(sessionRaw['started_utc'] ?? manifest['created_utc'] ?? now.toISOString());
  const session: SessionSnapshot = {
    sid: Number(sessionRaw['sid'] ?? 0) || 0,
    mode: Number(sessionRaw['mode'] ?? sessionRaw['acquisition_profile_mode'] ?? 2) || 2,
    direction: dir === 2 ? 'REV' : 'FWD',
    requestedMhz: Number(sessionRaw['mhz_req'] ?? 0) || 0,
    ackMhz: Number(sessionRaw['mhz_ack'] ?? 0) || 0,
    startedUtc,
    startedEpochUs: first.hostEpochUs - first.hostRelUs,
    single: false,
    ...sessionV11
  };
  const tempSources: RecordingMeta['tempSources'] = Array.isArray(info?.['temp_sources'])
    ? (info!['temp_sources'] as Array<{ source_id?: number; kind?: number; period_ms?: number }>).map((d) => ({ sourceId: Number(d.source_id ?? 0), kind: Number(d.kind ?? 0), periodMs: Number(d.period_ms ?? 1000) }))
    : [];
  const temps: TempEventRecord[] = [];
  let tseq = 1;
  for (const ev of csvSource.iterTemps()) {
    for (const e of ev.entries) {
      const status = Number(e.status ?? 0);
      const valid = status === 0 && e.value_centi !== null && e.value_centi !== undefined;
      temps.push({
        seq: tseq++,
        sourceId: Number(e.source_id ?? 0),
        sourceKind: Number(e.kind ?? 0),
        status,
        centiC: valid ? Number(e.value_centi) : 0,
        sampleUs: e.sample_us === null || e.sample_us === undefined ? 0 : Number(e.sample_us),
        receivedUs: ev.frameUs,
        hostRelUs: Math.max(0, Number((ev.recvMonoNs - baseMono) / 1000n)),
        hostEpochUs: Number(ev.recvUnixNs / 1000n),
        boot: ev.boot,
        simulated,
        firmwareVersion: board.firmwareVersion
      });
    }
  }
  const defaultColumns = 5 + (mapping ? mapping.sensorRows * mapping.sensorCols : rows * cols);
  const meta: RecordingMeta = {
    id,
    blobId: id,
    format: WEB_META_SCHEMA,
    status: 'saved',
    origin: 'web',
    imported: true,
    name: name ?? 'Imported recording',
    notes: 'Imported from ' + (sourceLabel ?? 'arrayreader.recording/1 archive'),
    createdAt: String(manifest['created_utc'] ?? now.toISOString()),
    endedAt: String(manifest['ended_utc'] ?? manifest['created_utc'] ?? now.toISOString()),
    savedAt: now.toISOString(),
    sourceKind: 'replay',
    simulated,
    board,
    session,
    mapping,
    tempSources,
    frameCount: frames.length,
    droppedFrames: anomalies?.droppedFrames ?? 0,
    durationSeconds: Number((last.hostRelUs - first.hostRelUs) / 1e6),
    firstHostRelUs: first.hostRelUs,
    lastHostRelUs: last.hostRelUs,
    firstHostEpochUs: first.hostEpochUs,
    lastHostEpochUs: last.hostEpochUs,
    startDeviceUsRaw: first.deviceUsRaw,
    lastDeviceUsRaw: last.deviceUsRaw,
    estimatedBytes: frames.length * (32 + rows * cols * 2),
    defaultColumns,
    dataLength: rows * cols * 2,
    archiveSource: 'arrayreader.recording/1',
    desktopManifest: JSON.parse(JSON.stringify(manifest)) as Dict,
    firstFrameIndex: first.index,
    lastFrameIndex: last.index,
    ...(anomalies ? { anomalies } : {}),
    ...(profileStatus ? { profileStatus } : {})
  };
  return { meta, frames, temps };
}

/** Build a desktop-compatible ZIP archive for a saved/draft web recording. */
export function exportWebRecordingZip(meta: RecordingMeta, frames: StoredFrame[], temps: TempEventRecord[]): Uint8Array {
  return archiveToZip(buildWebRecordingArchive(meta, frames, temps));
}
