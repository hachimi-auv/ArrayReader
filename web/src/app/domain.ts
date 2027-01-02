// Shared domain types for workbench, recordings and replay.
// 工作台、记录与回放共享的领域类型。JSON field names are stable across UI languages.

export type SourceKind = 'sim' | 'serial' | 'replay' | 'demo';
export type Direction = 'FWD' | 'REV';
export type AcquisitionMode = 'P2' | 'B' | 'F';
export type QualityKind = 'ok' | 'reserved' | 'saturated' | 'overrange' | 'invalid' | 'unconnected';
/** V1.1 acquisition strategy label shared with runtime/UI. / V1.1 采集策略名称。 */
export type AcquisitionStrategyName = 'precision' | 'low-latency' | 'high-speed' | 'extreme';
/** V1.1 signal polarity. / V1.1 信号极性。 */
export type PolarityName = 'bipolar' | 'unipolar';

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
  // --- V1.1 optional identity/protocol fields (old archives omit them; null = unknown) ---
  // --- V1.1 可选身份/协议字段（旧档案缺省；null=未知，不推断型号/布局） ---
  /** Compiled target: 0 unknown, 1 STM32H750VBT6 (H750VB), 2 STM32H743VIT6 (H743VI). */
  target?: number | null;
  /** Read-only hardware observation classification: 0 unknown, 1 H750VB, 2 H743VI. */
  observed?: number | null;
  /** Identity status: 0 unverified, 1 consistent, 2 conflict. */
  identityStatus?: number | null;
  /** Layout id: 1 = layout01 (2026-12-31 1.0.2 wiring); 0/absent = unknown. */
  layoutId?: number | null;
  devId?: number | null;
  revId?: number | null;
  flashKiB?: number | null;
  /** Protocol/feature revision label, e.g. '1.1' when identity/profile TLVs are present, '1.0' for legacy. */
  protocolVersion?: string | null;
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
  // --- V1.1 optional acquisition-profile fields (old archives omit them) ---
  // --- V1.1 可选采集档位字段（旧档案缺省） ---
  /** Acquisition profile id 1..9; 0 = legacy START path; null/absent = not recorded. */
  profileId?: number | null;
  /** Independent matrices aggregated per reported frame (legacy = 1). */
  profileN?: number | null;
  /** Profile flags: bit0 unipolar, bit1 experimental, bit2 on-board aggregate. */
  profileFlags?: number | null;
  strategy?: AcquisitionStrategyName | string | null;
  polarity?: PolarityName | string | null;
  /** Acquisition span in microseconds (first scan start to last scan complete). */
  spanUs?: number | null;
  /** Effective integration time in nanoseconds. */
  integNs?: number | null;
  /** Actual reported rate in milli-Hz (ACK/table value, truncated integer mHz). */
  actualMhz?: number | null;
  /** Profile table version carried by START_PROFILE. */
  tableVersion?: number | null;
}

/**
 * V1.1 anomaly counters stored with a recording. Point-quality counts come from stored R16 codes;
 * droppedFrames/invalidFrames are DATA loss, kept separate from render/display skipping.
 * V1.1 异常计数：点质量计数来自已保存 R16 码；droppedFrames/invalidFrames 为数据丢失，与显示跳过分开。
 */
export interface RecordingAnomalies {
  saturated: number;
  overrange: number;
  invalid: number;
  reserved: number;
  droppedFrames: number;
  invalidFrames: number;
  discardedGroups?: number;
  matricesTotal?: number;
  invalidPoints?: number;
  fault?: number | null;
  endReason?: string;
}

/**
 * Snapshot of GET_PROFILE_STATUS 0x89 (32-byte payload) plus optional capture context.
 * 0x89 档位状态快照（32 B 载荷）及可选采集上下文。
 */
export interface ProfileStatusSnapshot {
  boot: number;
  tableVersion: number;
  /** Current profile id; 0 = legacy path or idle. */
  id: number;
  /** Current aggregation N; 0 = idle, 1 = legacy. */
  n: number;
  actualMhz: number;
  matricesTotal: number;
  discardedGroups: number;
  invalidPoints: number;
  txHighWater: number;
  maxConvertUs: number;
  /** Response header sid at query time (0 = idle/fault). */
  sid?: number;
  capturedUtc?: string;
  capturedEpochUs?: number;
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
  /** V1.1 anomaly counters (optional; old archives omit them). / V1.1 异常计数（可选）。 */
  anomalies?: RecordingAnomalies;
  /** V1.1 GET_PROFILE_STATUS 0x89 snapshot (optional; old archives omit it). / 0x89 档位状态快照。 */
  profileStatus?: ProfileStatusSnapshot | null;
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
  anomalies?: RecordingAnomalies | null;
  profileStatus?: ProfileStatusSnapshot | null;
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
