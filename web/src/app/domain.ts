// Shared domain types for workbench, recordings and replay.
// 工作台、记录与回放共享的领域类型。JSON field names are stable across UI languages.

export type SourceKind = 'sim' | 'serial' | 'replay' | 'demo';
export type Direction = 'FWD' | 'REV';
export type AcquisitionMode = 'P2' | 'B' | 'F';
export type QualityKind = 'ok' | 'reserved' | 'saturated' | 'overrange' | 'invalid' | 'unconnected';

/** Frozen frame stored in IndexedDB and memory replay. / 冻结保存的数据帧。 */
export interface StoredFrame {
  /** Zero-based original frame ordinal in the source recording index. / 原记录零基帧号。 */
  index: number;
  /** Board DATA sequence number, preserved as sent (32-bit). / 板端 DATA 序号。 */
  seq: number;
  /** Raw 32-bit board microseconds from frame header. / 帧头 32 位设备微秒。 */
  deviceUsRaw: number;
  /** Host monotonic time relative to recording origin, in microseconds. / 相对录制原点的主机微秒。 */
  hostRelUs: number;
  /** Host epoch time at receipt, in microseconds since Unix epoch (safe integer). / 主机 UTC 微秒。 */
  hostEpochUs: number;
  /** R16 raw codes, logical row-major. / R16 原始码。 */
  codes: Uint16Array;
  /** Unwrapped board time in microseconds (computed on demand, optional cache). / 解卷设备时间。 */
  deviceUsUnwrapped?: number;
}

/** One temperature event with independent timing. / 独立时间轴的温度事件。 */
export interface TempEventRecord {
  seq: number;
  sourceId: number;
  sourceKind: number;
  status: number;
  /** Signed hundredths of °C; 0 when invalid status. / 有符号 0.01 °C。 */
  centiC: number;
  sampleUs: number;
  receivedUs: number;
  hostRelUs: number;
  hostEpochUs: number;
  boot: number;
  simulated: boolean;
  firmwareVersion?: string;
}

/** Deep snapshot of the effective mapping at capture start. / 采集开始时冻结的有效映射。 */
export interface FrozenMapping {
  sensorId: string;
  sensorName: string;
  revisionId: string;
  revisionLabel: string;
  comboId: string;
  comboName: string;
  sensorRows: number;
  sensorCols: number;
  boardRows: number;
  boardCols: number;
  /** One-based sensor index per board row (index 0 = board R1), null unconnected. */
  rowToSensor: Array<number | null>;
  /** One-based sensor index per board col (index 0 = board C1), null unconnected. */
  colToSensor: Array<number | null>;
  curveBasis?: string;
  method?: string;
  unitR?: string;
  unitP?: string;
  wiringSource?: string;
  wiringPresetId?: string;
  mappingId?: string;
  mappingVersion?: number;
  /** Content fingerprints frozen with this binding (revision curve, combo snapshot, full binding). */
  revisionFingerprint?: string;
  comboFingerprint?: string;
  mappingFingerprint?: string;
  wiringConfirmedUtc?: string;
  /** Round 4: applicability result of the declared combo when this binding was applied. */
  compatLevel?: 'allowed' | 'review';
  compatAcknowledgedUtc?: string;
  compatSignature?: string;
  shortCode?: string;
  /** Full deep-copied parsed sensor device used for curves/pressure/export. / 冻结的完整样片档案。 */
  sensorDevice: unknown;
}

export interface BoardSnapshot {
  key: string;
  label: string;
  model: number;
  modelLabel: string;
  rows: number;
  cols: number;
  mapId: number;
  protocolMinor: number;
  sourceKind: SourceKind;
  simulated: boolean;
  role?: number;
  firmwareVersion?: string;
  hardwareVersion?: string;
  uidShort?: string;
  boot?: number;
  temperatureSourceKinds?: number[];
  temperatureSourceLabels?: string[];
}

export interface SessionSnapshot {
  sid: number;
  /** Numeric protocol mode (1=B, 2=P2, 3=F), matching CSV metadata. */
  mode: number;
  direction: Direction;
  requestedMhz: number;
  ackMhz: number;
  startedUtc: string;
  startedEpochUs: number;
  single: boolean;
}

/** Recording metadata persisted in IndexedDB. Frames live under blobId. */
export interface RecordingMeta {
  id: string;
  blobId: string;
  format: 'arrayreader.web.recording/1';
  status: 'recording' | 'draft' | 'saved';
  origin: 'web';
  readOnly?: boolean;
  imported?: boolean;
  name: string;
  notes: string;
  createdAt: string;
  endedAt?: string;
  savedAt?: string;
  sourceKind: SourceKind;
  simulated: boolean;
  board: BoardSnapshot;
  session: SessionSnapshot;
  mapping: FrozenMapping | null;
  /** Deep snapshot of temperature source descriptors from INFO. */
  tempSources: Array<{ sourceId: number; kind: number; periodMs: number; label?: string }>;
  frameCount: number;
  droppedFrames: number;
  durationSeconds: number;
  firstHostRelUs: number;
  lastHostRelUs: number;
  firstHostEpochUs: number;
  lastHostEpochUs: number;
  startDeviceUsRaw: number;
  lastDeviceUsRaw: number;
  estimatedBytes: number;
  defaultColumns: number;
  dataLength: number;
  archiveSource?: string;
  importWarnings?: string[];
  /** Preserved desktop manifest for imported arrayreader.recording/1 archives. / 导入桌面记录的原始清单。 */
  desktopManifest?: Record<string, unknown>;
  /** Optional original session-frame range for display diagnostics. */
  firstFrameIndex?: number;
  lastFrameIndex?: number;
}

export interface CsvSourceSelection {
  kind: 'current' | 'recording';
  recordingId?: string;
  blobId?: string;
  boardKey?: string;
  frame?: StoredFrame;
  frameLabel?: string;
  recordedAt?: string;
  frozenMapping?: FrozenMapping | null;
  board?: BoardSnapshot;
  session?: SessionSnapshot;
  readOnly?: boolean;
  temps?: TempEventRecord[];
  duration?: number;
}

export interface TempSourceState {
  sourceId: number;
  kind: number;
  periodMs: number;
  status: number;
  centiC: number;
  sampleUs: number;
  sampleMonotonicUs?: number;
  receivedAtMs: number;
  receivedHostRelS?: number;
  boot: number;
  simulated: boolean;
  label?: string;
  firmwareVersion?: string;
}
