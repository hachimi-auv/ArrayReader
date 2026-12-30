// Board <-> sensor wiring mapping for small arrays (desktop wiring_map.py / array_geometry semantics).
// ZH: 板端 <-> 传感器接线映射（小阵列）：
//     - row_to_sensor/col_to_sensor 为一基目标数组，null 表示明确未接（不是坏点/未确定）；
//     - 已接行列做笛卡尔积得到传感器逻辑阵列，完整原始帧仍为 boardRows x boardCols（未接单元保留在原始帧里）；
//     - 校验：长度、目标范围、重复、显式尺寸一致；未接绝不参与逻辑点/统计/压力；
//     - 只做坐标搬运，不改值、不按 FWD/REV 换向（REV 帧已由协议归位，映射永不转置）。

import { MappingValidationError, SensorValidationError, type ErrorIssue } from './errors';
import { MAX_WIRING_LINES, type FrameDirection } from './types';

export interface MappingInput {
  boardRows: number;
  boardCols: number;
  /** ZH: 一基传感器行号或 null（未接），长度必须为 boardRows。 EN: 1-based sensor row or null (unused); length must equal boardRows. */
  row_to_sensor: ReadonlyArray<number | null>;
  /** ZH: 一基传感器列号或 null（未接），长度必须为 boardCols。 EN: 1-based sensor col or null (unused); length must equal boardCols. */
  col_to_sensor: ReadonlyArray<number | null>;
  axisSwap?: boolean;
  sensorRows?: number | null;
  sensorCols?: number | null;
  boardId?: string;
  profileId?: string | null;
  mappingId?: string;
  mappingVersion?: number;
}

export interface SensorCell { sensorRow: number; sensorCol: number }
export interface BoardCell { boardRow: number; boardCol: number }

export interface SensorPointMapping {
  sensorRow: number;
  sensorCol: number;
  boardRow: number;
  boardCol: number;
  /** ZH: 一维板端原始帧索引（row-major，0 基）。 EN: Flat board raw-frame index (row-major, 0-based). */
  boardFlatIndex: number;
  /** ZH: 一维传感器逻辑帧索引（row-major，0 基）。 EN: Flat sensor logical-frame index (row-major, 0-based). */
  sensorFlatIndex: number;
}

export interface WiringMapping {
  boardRows: number;
  boardCols: number;
  sensorRows: number;
  sensorCols: number;
  axisSwap: boolean;
  row_to_sensor: Array<number | null>;
  col_to_sensor: Array<number | null>;
  row_to_sensor0: Array<number | null>;
  col_to_sensor0: Array<number | null>;
  usedRows: number[];
  usedCols: number[];
  unusedRows: number[];
  unusedCols: number[];
  unused_board_rows: number[];
  unused_board_cols: number[];
  sensor_row_to_board: number[];
  sensor_col_to_board: number[];
  sensor_row_to_board0: number[];
  sensor_col_to_board0: number[];
  boardId: string;
  profileId: string | null;
  mappingId: string;
  mappingVersion: number;
  frame_direction: FrameDirection | null;
  direction_note: string;
}

export interface MappingValidationResult {
  ok: boolean;
  issues: ErrorIssue[];
  mapping: WiringMapping | null;
}

function addIssue(issues: ErrorIssue[], code: string, message: string, path?: string): void {
  issues.push(path ? { code, message, path } : { code, message });
}

function validateGroup(
  raw: unknown,
  dim: number,
  group: 'row' | 'col',
  issues: ErrorIssue[],
): { values: Array<number | null>; connected: number } {
  const key = group + '_to_sensor';
  if (!Array.isArray(raw)) {
    addIssue(issues, 'missing_lines', key + ' must be an array with ' + dim + ' entries', key);
    return { values: new Array<number | null>(dim).fill(null), connected: 0 };
  }
  if (raw.length < dim) addIssue(issues, 'missing_lines', key + ' has ' + raw.length + ' entries, expected ' + dim, key);
  else if (raw.length > dim) addIssue(issues, 'too_many_lines', key + ' has ' + raw.length + ' entries, expected ' + dim, key);
  const values: Array<number | null> = new Array<number | null>(dim).fill(null);
  let connected = 0;
  for (let i = 0; i < dim; i++) {
    if (i >= raw.length) continue;
    const v = raw[i];
    if (v === null) continue;
    if (typeof v !== 'number' || !Number.isInteger(v)) {
      addIssue(issues, 'invalid_value', key + '[' + i + '] must be a 1-based integer or null (got ' + String(v) + ')', key + '[' + i + ']');
      continue;
    }
    if (v < 1) {
      addIssue(issues, 'target_out_of_range', key + '[' + i + '] target ' + v + ' is out of range 1..' + dim, key + '[' + i + ']');
      continue;
    }
    values[i] = v;
    connected++;
  }
  // Range check uses the number of connected lines (targets must be a permutation of 1..connected). | ZH: 目标必须是 1..已接数量 的排列。
  for (let i = 0; i < dim; i++) {
    const v = values[i];
    if (v === null || v === undefined) continue;
    if (v > connected) {
      addIssue(issues, 'target_out_of_range', key + '[' + i + '] target ' + v + ' exceeds connected line count ' + connected, key + '[' + i + ']');
    }
  }
  const owners = new Map<number, number>();
  for (let i = 0; i < dim; i++) {
    const v = values[i];
    if (v === null || v === undefined) continue;
    if (owners.has(v)) {
      addIssue(issues, 'duplicate_target', key + '[' + i + '] target ' + v + ' is already used by index ' + owners.get(v), key + '[' + i + ']');
    } else {
      owners.set(v, i);
    }
  }
  return { values, connected };
}

/**
 * ZH: 校验并构建不可变映射（不抛异常）。新阵列映射必须是已接行列目标 1..N 的双射；不允许未确定值（null 只表示明确未接）。
 * EN: Validate and build an immutable mapping (non-throwing). Targets of connected lines must be a bijection onto 1..N;
 *     no undetermined values are accepted (null means explicitly unused).
 */
export function validateMapping(input: unknown): MappingValidationResult {
  const issues: ErrorIssue[] = [];
  if (input === null || typeof input !== 'object' || Array.isArray(input)) {
    addIssue(issues, 'invalid_value', 'Mapping input must be an object');
    return { ok: false, issues, mapping: null };
  }
  const raw = input as Record<string, unknown>;
  const boardRows = raw['boardRows'];
  const boardCols = raw['boardCols'];
  if (typeof boardRows !== 'number' || !Number.isInteger(boardRows) || boardRows < 1 || boardRows > MAX_WIRING_LINES) {
    addIssue(issues, 'invalid_board_size', 'boardRows must be an integer in 1..' + MAX_WIRING_LINES, 'boardRows');
  }
  if (typeof boardCols !== 'number' || !Number.isInteger(boardCols) || boardCols < 1 || boardCols > MAX_WIRING_LINES) {
    addIssue(issues, 'invalid_board_size', 'boardCols must be an integer in 1..' + MAX_WIRING_LINES, 'boardCols');
  }
  const axisSwapRaw = raw['axisSwap'];
  if (axisSwapRaw !== undefined && typeof axisSwapRaw !== 'boolean') addIssue(issues, 'invalid_axis_swap', 'axisSwap must be a boolean', 'axisSwap');
  const axisSwap = axisSwapRaw === true;
  if (issues.length > 0) return { ok: false, issues, mapping: null };
  const rowsValid = validateGroup(raw['row_to_sensor'], boardRows as number, 'row', issues);
  const colsValid = validateGroup(raw['col_to_sensor'], boardCols as number, 'col', issues);
  const usedRows = rowsValid.values.map((v, i) => (v === null ? -1 : i)).filter((i) => i >= 0);
  const usedCols = colsValid.values.map((v, i) => (v === null ? -1 : i)).filter((i) => i >= 0);
  const unusedRows = rowsValid.values.map((v, i) => (v === null ? i : -1)).filter((i) => i >= 0);
  const unusedCols = colsValid.values.map((v, i) => (v === null ? i : -1)).filter((i) => i >= 0);
  const sensorRows = axisSwap ? colsValid.connected : rowsValid.connected;
  const sensorCols = axisSwap ? rowsValid.connected : colsValid.connected;
  // Explicit sensor size must match connected counts (desktop lint). | ZH: 显式尺寸必须等于已接行列数。
  const expSr = raw['sensorRows'];
  const expSc = raw['sensorCols'];
  if (expSr !== undefined && expSr !== null) {
    if (typeof expSr !== 'number' || !Number.isInteger(expSr)) addIssue(issues, 'invalid_value', 'sensorRows must be an integer or null', 'sensorRows');
    else if (expSr !== sensorRows) addIssue(issues, 'sensor_size_mismatch', 'sensorRows ' + expSr + ' does not match mapped count ' + sensorRows, 'sensorRows');
  }
  if (expSc !== undefined && expSc !== null) {
    if (typeof expSc !== 'number' || !Number.isInteger(expSc)) addIssue(issues, 'invalid_value', 'sensorCols must be an integer or null', 'sensorCols');
    else if (expSc !== sensorCols) addIssue(issues, 'sensor_size_mismatch', 'sensorCols ' + expSc + ' does not match mapped count ' + sensorCols, 'sensorCols');
  }
  if ((expSr === undefined || expSr === null) !== (expSc === undefined || expSc === null)) {
    addIssue(issues, 'sensor_size_mismatch', 'sensorRows and sensorCols must be provided together', 'sensorRows');
  }
  if (issues.length > 0) return { ok: false, issues, mapping: null };
  if (sensorRows < 1 || sensorCols < 1) {
    addIssue(issues, 'sensor_size_mismatch', 'Mapping has no connected rows or columns', 'row_to_sensor');
    return { ok: false, issues, mapping: null };
  }
  // Inverse tables (1-based board row/col for each sensor line). | ZH: 反查表（传感器每个行列对应的板端一基行列）。
  const sensorRowToBoard = new Array<number>(sensorRows).fill(0);
  const sensorColToBoard = new Array<number>(sensorCols).fill(0);
  if (!axisSwap) {
    for (const i of usedRows) sensorRowToBoard[rowsValid.values[i]! - 1] = i + 1;
    for (const j of usedCols) sensorColToBoard[colsValid.values[j]! - 1] = j + 1;
  } else {
    for (const j of usedCols) sensorRowToBoard[colsValid.values[j]! - 1] = j + 1;
    for (const i of usedRows) sensorColToBoard[rowsValid.values[i]! - 1] = i + 1;
  }
  const mapping: WiringMapping = {
    boardRows: boardRows as number,
    boardCols: boardCols as number,
    sensorRows,
    sensorCols,
    axisSwap,
    row_to_sensor: [...rowsValid.values],
    col_to_sensor: [...colsValid.values],
    row_to_sensor0: rowsValid.values.map((v) => (v === null ? null : v - 1)),
    col_to_sensor0: colsValid.values.map((v) => (v === null ? null : v - 1)),
    usedRows,
    usedCols,
    unusedRows,
    unusedCols,
    unused_board_rows: unusedRows.map((i) => i + 1),
    unused_board_cols: unusedCols.map((j) => j + 1),
    sensor_row_to_board: sensorRowToBoard,
    sensor_col_to_board: sensorColToBoard,
    sensor_row_to_board0: sensorRowToBoard.map((v) => v - 1),
    sensor_col_to_board0: sensorColToBoard.map((v) => v - 1),
    boardId: typeof raw['boardId'] === 'string' ? raw['boardId'] : '',
    profileId: typeof raw['profileId'] === 'string' ? raw['profileId'] : null,
    mappingId: typeof raw['mappingId'] === 'string' ? raw['mappingId'] : '',
    mappingVersion: typeof raw['mappingVersion'] === 'number' && Number.isInteger(raw['mappingVersion']) ? raw['mappingVersion'] : 1,
    frame_direction: null,
    direction_note: 'FWD/REV DATA is already normalized by the protocol; mapping never transposes for REV',
  };
  return { ok: true, issues: [], mapping };
}

/** ZH: 构建映射；非法输入抛出带全部 issues 的 MappingValidationError，绝不返回部分结果。 EN: Build mapping; invalid input throws MappingValidationError with all issues, never returns a partial result. */
export function buildMapping(input: MappingInput): WiringMapping {
  const res = validateMapping(input);
  if (!res.ok || res.mapping === null) throw new MappingValidationError(res.issues);
  return res.mapping;
}

/** ZH: 恒等映射（1..rows / 1..cols），供大阵列/交错板逻辑坐标使用。 EN: Identity mapping (1..rows / 1..cols) for full arrays / interleaved boards' logical coordinates. */
export function identityMapping(rows: number, cols: number, opts: Partial<MappingInput> = {}): WiringMapping {
  return buildMapping({
    boardRows: rows,
    boardCols: cols,
    row_to_sensor: Array.from({ length: rows }, (_, i) => i + 1),
    col_to_sensor: Array.from({ length: cols }, (_, j) => j + 1),
    ...opts,
  });
}

/** ZH: 板端 (1 基 R,C) -> 传感器 (1 基 R,C)；未接/越界/非整数返回 null。 EN: Board (1-based) -> sensor (1-based); unused/out-of-range/non-integer returns null. */
export function boardCellToSensor(mapping: WiringMapping, boardRow: number, boardCol: number): SensorCell | null {
  if (!Number.isInteger(boardRow) || !Number.isInteger(boardCol)) return null;
  if (boardRow < 1 || boardRow > mapping.boardRows || boardCol < 1 || boardCol > mapping.boardCols) return null;
  const r = mapping.row_to_sensor[boardRow - 1] ?? null;
  const c = mapping.col_to_sensor[boardCol - 1] ?? null;
  if (r === null || c === null) return null;
  return mapping.axisSwap ? { sensorRow: c, sensorCol: r } : { sensorRow: r, sensorCol: c };
}

/** ZH: 传感器 (1 基 R,C) -> 板端 (1 基 R,C)；越界/非整数返回 null。 EN: Sensor (1-based) -> board (1-based); out-of-range/non-integer returns null. */
export function sensorCellToBoard(mapping: WiringMapping, sensorRow: number, sensorCol: number): BoardCell | null {
  if (!Number.isInteger(sensorRow) || !Number.isInteger(sensorCol)) return null;
  if (sensorRow < 1 || sensorRow > mapping.sensorRows || sensorCol < 1 || sensorCol > mapping.sensorCols) return null;
  if (mapping.axisSwap) {
    return { boardRow: mapping.sensor_col_to_board[sensorCol - 1]!, boardCol: mapping.sensor_row_to_board[sensorRow - 1]! };
  }
  return { boardRow: mapping.sensor_row_to_board[sensorRow - 1]!, boardCol: mapping.sensor_col_to_board[sensorCol - 1]! };
}

/** ZH: 板端一维索引（行优先，0 基）。 EN: Flat board index (row-major, 0-based). */
export function boardFlatIndex(mapping: WiringMapping, boardRow: number, boardCol: number): number {
  return (boardRow - 1) * mapping.boardCols + (boardCol - 1);
}

/** ZH: 传感器一维索引（行优先，0 基）。 EN: Flat sensor index (row-major, 0-based). */
export function sensorFlatIndex(mapping: WiringMapping, sensorRow: number, sensorCol: number): number {
  return (sensorRow - 1) * mapping.sensorCols + (sensorCol - 1);
}

/** ZH: 传感器点对应的板端原始一维帧索引；越界返回 null。 EN: Board raw flat index for a sensor point; null when out of range. */
export function rawIndexForSensorCell(mapping: WiringMapping, sensorRow: number, sensorCol: number): number | null {
  const b = sensorCellToBoard(mapping, sensorRow, sensorCol);
  return b === null ? null : boardFlatIndex(mapping, b.boardRow, b.boardCol);
}

/** ZH: 板端原始帧中某单元的传感器逻辑一维索引；未接/越界返回 null。 EN: Sensor logical flat index for a board cell; null when unused/out of range. */
export function sensorIndexForBoardCell(mapping: WiringMapping, boardRow: number, boardCol: number): number | null {
  const s = boardCellToSensor(mapping, boardRow, boardCol);
  return s === null ? null : sensorFlatIndex(mapping, s.sensorRow, s.sensorCol);
}

/** ZH: 单个传感器点的完整坐标映射。 EN: Full coordinate record for one sensor point. */
export function sensorPointAt(mapping: WiringMapping, sensorRow: number, sensorCol: number): SensorPointMapping | null {
  const b = sensorCellToBoard(mapping, sensorRow, sensorCol);
  if (b === null) return null;
  return {
    sensorRow,
    sensorCol,
    boardRow: b.boardRow,
    boardCol: b.boardCol,
    boardFlatIndex: boardFlatIndex(mapping, b.boardRow, b.boardCol),
    sensorFlatIndex: sensorFlatIndex(mapping, sensorRow, sensorCol),
  };
}

/**
 * ZH: 逻辑子集顺序（传感器行优先：先 R1C1..R1Cn，再 R2...）；这是唯一导出/统计/压力使用的顺序。
 * EN: Logical subset order (sensor row-major: R1C1..R1Cn then R2...); the canonical order for export/stats/pressure.
 */
export function sensorPoints(mapping: WiringMapping): SensorPointMapping[] {
  const out: SensorPointMapping[] = [];
  for (let sr = 1; sr <= mapping.sensorRows; sr++) {
    for (let sc = 1; sc <= mapping.sensorCols; sc++) {
      const pt = sensorPointAt(mapping, sr, sc);
      if (pt !== null) out.push(pt);
    }
  }
  return out;
}

/**
 * ZH: 从完整板端原始帧（长度 boardRows*boardCols，未接单元仍在帧内）提取传感器逻辑帧（顺序为逻辑子集顺序）。
 *     不修改输入帧；值（电阻/质量码/原码）原样搬运。
 * EN: Extract the sensor logical frame (logical subset order) from a full board frame (length boardRows*boardCols; unused
 *     cells remain in the frame). Input is not mutated; values (ohm/quality/raw codes) are moved unchanged.
 */
export function mapBoardFrameToSensor<T>(boardFrame: readonly T[], mapping: WiringMapping): T[] {
  const expected = mapping.boardRows * mapping.boardCols;
  if (boardFrame.length !== expected) {
    throw new SensorValidationError('frame_size_mismatch', 'Board frame length ' + boardFrame.length + ' != ' + expected);
  }
  const out: T[] = [];
  for (let sr = 1; sr <= mapping.sensorRows; sr++) {
    for (let sc = 1; sc <= mapping.sensorCols; sc++) {
      const b = sensorCellToBoard(mapping, sr, sc)!;
      out.push(boardFrame[boardFlatIndex(mapping, b.boardRow, b.boardCol)]!);
    }
  }
  return out;
}

/**
 * ZH: 从传感器逻辑帧还原完整板端帧，未接单元用 fillValue 填充（默认 null）。输入长度必须为 sensorRows*sensorCols。
 * EN: Reconstruct a full board frame from a sensor logical frame; unused cells are filled with fillValue (default null).
 */
export function mapSensorFrameToBoard<T>(sensorFrame: readonly T[], mapping: WiringMapping, fillValue: T | null = null): Array<T | null> {
  const expected = mapping.sensorRows * mapping.sensorCols;
  if (sensorFrame.length !== expected) {
    throw new SensorValidationError('frame_size_mismatch', 'Sensor frame length ' + sensorFrame.length + ' != ' + expected);
  }
  const out = new Array<T | null>(mapping.boardRows * mapping.boardCols).fill(fillValue);
  for (let sr = 1; sr <= mapping.sensorRows; sr++) {
    for (let sc = 1; sc <= mapping.sensorCols; sc++) {
      const b = sensorCellToBoard(mapping, sr, sc)!;
      out[boardFlatIndex(mapping, b.boardRow, b.boardCol)] = sensorFrame[sensorFlatIndex(mapping, sr, sc)]!;
    }
  }
  return out;
}

/**
 * ZH: 用传感器逻辑帧更新一份已有完整板端帧，未接单元保留原板端值（含未接处的原始读数/垃圾填充），用于“完整帧仍存”检查。
 * EN: Overwrite connected cells of an existing full board frame from a sensor frame, keeping unused cells' raw board values
 *     (preserving raw readings at unused cells) — for full-frame storage/round-trip checks.
 */
export function mapSensorFrameToBoardPreservingUnused<T>(sensorFrame: readonly T[], boardFrame: readonly T[], mapping: WiringMapping): T[] {
  const expectedBoard = mapping.boardRows * mapping.boardCols;
  const expectedSensor = mapping.sensorRows * mapping.sensorCols;
  if (boardFrame.length !== expectedBoard) throw new SensorValidationError('frame_size_mismatch', 'Board frame length ' + boardFrame.length + ' != ' + expectedBoard);
  if (sensorFrame.length !== expectedSensor) throw new SensorValidationError('frame_size_mismatch', 'Sensor frame length ' + sensorFrame.length + ' != ' + expectedSensor);
  const out = [...boardFrame];
  for (let sr = 1; sr <= mapping.sensorRows; sr++) {
    for (let sc = 1; sc <= mapping.sensorCols; sc++) {
      const b = sensorCellToBoard(mapping, sr, sc)!;
      out[boardFlatIndex(mapping, b.boardRow, b.boardCol)] = sensorFrame[sensorFlatIndex(mapping, sr, sc)]!;
    }
  }
  return out;
}

/** ZH: 诊断用：完整板端帧中每个单元 -> 传感器 (1 基) 或 null。 EN: Diagnostic: each board cell -> sensor (1-based) or null, in board row-major order. */
export function boardCellMap(mapping: WiringMapping): Array<{ boardRow: number; boardCol: number; boardFlatIndex: number; sensor: SensorCell | null }> {
  const out: Array<{ boardRow: number; boardCol: number; boardFlatIndex: number; sensor: SensorCell | null }> = [];
  for (let br = 1; br <= mapping.boardRows; br++) {
    for (let bc = 1; bc <= mapping.boardCols; bc++) {
      out.push({ boardRow: br, boardCol: bc, boardFlatIndex: boardFlatIndex(mapping, br, bc), sensor: boardCellToSensor(mapping, br, bc) });
    }
  }
  return out;
}