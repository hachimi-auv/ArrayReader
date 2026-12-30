// Central workbench store: boards, sensor bindings, recordings, replay, CSV sources and serial sessions.
// 中央工作台状态：板卡、样片绑定、录制、回放、CSV 来源与串口会话。UI 组件只通过这里改变领域状态。
import { computed, reactive, ref } from 'vue';
import {
  log, openPage, settings, toast, APP_VERSION, DESKTOP_REF_VERSION, type PageId
} from './ui';
import { t } from '../i18n';
import {
  BoardRuntime, type RuntimeConnectionState, type RuntimeErrorInfo, type RuntimeMetrics, type RuntimeSessionInfo,
  type RuntimeTempState, type RuntimeStartResult, type RuntimeStopResult
} from '../core/runtime/boardRuntime';
import { SimTransport } from '../core/transport/simTransport';
import { SerialTransport, type SerialPortLike } from '../core/transport/serialTransport';
import { fakeSerialSnapshot, unplugFakeSerialPorts } from '../core/serial/fakeSerial';
import { makeL1Sim, makeSim32, synthOhms, uidFromText, type SimBoard } from '../core/sim/simBoard';
import { requestPortForConnect, classifySerialRequestError } from '../core/serial/serialApi';
import {
  DIR_FWD, DIR_REV, MODEL_L1, MODEL_SIM, MODE_P2, evaluateRateCapability, evaluateRateRequest, getSupportedModes,
  formatMhz, frameName, parseRateText, rateErrorReason, StreamParser, type CapabilityEvaluation, type ControlOptions, type Info,
  type RateStatusCode, type Status
} from '../core/protocol';
import {
  BUILTIN_SENSORS, BUILTIN_WIRING_PRESETS, mappingForCombo, parsePresetRecord, presetByName
} from '../core/sensor/builtin';
import {
  createProfile, createRevision, createWiringPreset, exportDevice, exportDeviceText, exportWiringPresetText,
  nextShortCode, parseDeviceDocument, parseWiringPresetDocument, mappingOfWiringDocument, pointsDigest,
  snapshotFromMapping, type SensorDevice, type SensorCombo, type WiringMapping, type ParsedDeviceDocument
} from '../core/sensor';
import {
  bindingKey, buildBindingFromMapping, buildBindingFromSensor, compatibleComboChoices,
  bindingFingerprint, comboFingerprint, contentFingerprint, deepClone, isMappingCompleteFromArrays,
  isTrustedUidHex, mappingArraysEqual, mappingComplete, physicalIdentityKey, revisionFingerprint,
  trustedIdentityKey, updateDeviceComboSnapshot, validateBindingAgainstLibrary, validateBindingForBoard,
  assessCombosForBoard, bindingCompatibility, bindingReviewAcknowledged, confirmSwipeComboWiring,
  type AssessedComboChoice, type Binding, type ComboAssessmentScan, type DeclaredComboChoice
} from './bindings';
import {
  comboApplicationSignature, evaluateComboApplicability, type BoardCompatContext, type CompatIssue, type ComboApplicability
} from '../core/sensor/compatibility';
export { assessCombosForBoard };
import { decodeSensorRecordFromStorage } from '../core/storage/sensorCodec';
import {
  closeDb, deleteRecordingCompletely, deleteRecordingMeta, deleteSensorRecord, deleteWiringPresetRecord,
  exportBackupDocument, getRecordingFrames, getRecordingMeta, getRecordingTemps, getStorageEstimate,
  listRecordings, listSensorRecords, listWiringPresets, putFramesBatch, putRecordingMeta, putSensorRecord,
  putTempsBatch, putWiringPresetRecord, restoreBackupDocument, validateBackupDocument,
  type BackupDocument, type SensorRecord, type WiringPresetRecord
} from '../core/storage/db';
import {
  buildCurrentFrameCsvSource, buildWebRecordingArchive, buildWebRecordingCsvSource, exportWebRecordingZip,
  importArchiveToLocal, isoFromEpochUs, mappingFromManifest, type CurrentFrameSourceArgs
} from '../core/csv/webSource';
import { createRecordingCsvSource, readRecordingArchive, readRecordingZip, RecordingError } from '../core/recording';
import {
  defaultExportName, resolveExportMapping, sanitizeExportName, validateExportName, type CsvSource
} from '../core/csv';
import { pickLocalFiles, readFileBytes } from '../core/export/filePick';
import { triggerBlobDownload, triggerJsonDownload, triggerTextDownload } from '../core/export/download';
import type {
  BoardSnapshot, FrozenMapping, RecordingMeta, SessionSnapshot, StoredFrame, TempEventRecord
} from './domain';

// Local-storage keys are initialised before any read (Round 1 bug: load ran before the key binding existed).
// 本地存储键在任何读取之前定义；第 1 轮曾因读取早于常量初始化而静默失败。
export const FIXED_KEY_V2 = 'arrayreader.web.v2.fixedBindings';
export const LAST_KEY_V2 = 'arrayreader.web.v2.lastBindings';
export const LEGACY_FIXED_KEY_V1 = 'arrayreader.web.v1.fixedBindings';

// ---------------------------------------------------------------------------
// Public state
// ---------------------------------------------------------------------------
export interface BoardState {
  id: string;
  sourceKind: 'sim' | 'serial';
  kind: 'l1' | 'sim32' | 'serial';
  baseName: string;
  label: string;
  shortLabel: string;
  identityKey: string;
  /** Trusted physical identity key used for single-control arbitration (model:fullUID), '' when untrusted. */
  physicalKey: string;
  trustedIdentity: boolean;
  role: number;
  roleOptions: number[];
  /** Interfaces attached to this board (simulator exposes both virtual ports; real serial merges USB1+USB2). */
  interfaces: BoardInterface[];
  state: RuntimeConnectionState;
  info: Info | null;
  admissionOk: boolean;
  admissionStatus: RateStatusCode;
  remoteBusy: boolean;
  lastError: RuntimeErrorInfo | null;
  rateText: string;
  mode: number;
  direction: number;
  single: boolean;
  binding: Binding | null;
  fixedInstall: boolean;
  /** Explicit board-only resistance acquisition (no sample coordinates/pressure/subset). */
  rawMode: boolean;
  selectedRow: number;
  selectedCol: number;
  viewMode: 'sensor' | 'board';
  viewPaused: boolean;
  latestFrame: StoredFrame | null;
  displayFrame: StoredFrame | null;
  session: RuntimeSessionInfo | null;
  lastSession: RuntimeSessionInfo | null;
  framesReceived: number;
  droppedFrames: number;
  effectiveFps: number;
  drawFps: number;
  badCrc: number;
  badHeader: number;
  lateDuplicates: number;
  invalidFrames: number;
  temps: RuntimeTempState[];
  statusSnapshot: Status | null;
  activeRecordingId: string | null;
  lastRecordingDraftId: string | null;
  viewEpoch: number;
  lastErrorAt?: number;
}

export interface BoardInterface {
  role: number;
  source: 'sim' | 'serial';
  present: boolean;
  active: boolean;
}

export interface ReplayState {
  active: boolean;
  demo: boolean;
  meta: RecordingMeta | null;
  frames: StoredFrame[];
  temps: TempEventRecord[];
  index: number;
  timeUs: number;
  playing: boolean;
  speed: number;
  loading: boolean;
  error: string;
}

export interface RateDialogState {
  open: boolean;
  boardId: string;
  text: string;
  error: string;
  needsRecordingConfirm: boolean;
  stopping: boolean;
}

export interface SerialDialogState {
  open: boolean;
  busy: boolean;
  errorKind: string;
  errorText: string;
}

export interface OnboardingState {
  open: boolean;
  boardId: string;
  sensorId: string;
  reason: string;
}

export interface ReconnectDialogState {
  open: boolean;
  boardId: string;
  label: string;
  mode: 'choice' | 'review';
  /** i18n key explaining why the previous configuration cannot be kept. */
  reasonKey: string;
  keepAvailable: boolean;
  keepBinding: Binding | null;
  fixedReview: boolean;
}

export interface SerialControlSwitchState {
  open: boolean;
  boardId: string;
  label: string;
  fromRole: number;
  toRole: number;
  busy: boolean;
  error: string;
}

export interface MappingIntentState {
  nonce: number;
  boardId: string;
  sensorId: string;
  mode: 'manual' | 'preset';
}

export interface SerialTrafficEvent {
  t: number;
  attempt: number;
  boardId: string;
  role: number | null;
  kind: string;
  sid: number;
  seq: number;
}

export interface FixedStoreState {
  loaded: boolean;
  legacyCount: number;
  invalidJson: boolean;
  readError: boolean;
  writeError: boolean;
  removeError: boolean;
  writeErrorKey: string;
}

export interface StopTarget {
  boardId: string;
  label: string;
  sid: number;
  token: string;
  recordingId: string | null;
  recordingName: string | null;
}

export interface RecordStopDialogState {
  open: boolean;
  draftId: string;
  boardId: string;
}

export interface SaveRecordDialogState {
  open: boolean;
  draftId: string;
  name: string;
  notes: string;
}

export interface DiscardDialogState {
  open: boolean;
  draftId: string;
  isSavedRecord: boolean;
}

export interface RemoveSimDialogState {
  open: boolean;
  boardId: string;
  label: string;
}

export interface LostDialogState {
  open: boolean;
  boardId: string;
  label: string;
  errorKey: string;
  errorParams: Record<string, string | number>;
  detail: string;
}

export interface CsvRequest {
  seq: number;
  mode: 'current' | 'recording';
  recordingId: string;
  target: 'board' | 'replay';
  auto?: boolean;
}

export interface ExportTaskState {
  active: boolean;
  phase: string;
  framesDone: number;
  framesTotal: number;
  dataRowsDone: number;
  dataRowsTotal: number;
  bytesWritten: number;
  bytesEstimated: number | null;
  volumesDone: number;
  currentVolume: number;
  volumesEstimate: number | null;
  currentFile: string;
  elapsedMs: number;
  message: string;
  cancelled: boolean;
  failed: boolean;
  lastResult: Record<string, unknown> | null;
  /** Phase timings of the last export (round 3 performance evidence). */
  perf: Record<string, number | null> | null;
}

export interface SensorEditorInput {
  sensorId?: string;
  name: string;
  model: string;
  batch: string;
  serial: string;
  shortCode: string;
  rows: number;
  cols: number;
  notes: string;
  pointsText: string;
  method: 'linear' | 'pchip';
  revisionId: string;
  createNewRevision: boolean;
}

export const ready = ref(false);
export const boards = reactive<BoardState[]>([]);
export const selectedBoardId = ref<string | null>(null);
export const targetMode = ref<'board' | 'replay'>('board');
export const replay = reactive<ReplayState>({
  active: false, demo: false, meta: null, frames: [], temps: [], index: 0, timeUs: 0,
  playing: false, speed: 1, loading: false, error: ''
});
export const recordings = reactive<RecordingMeta[]>([]);
export type UiSensorRecord = Omit<SensorRecord, 'device'> & { device: SensorDevice };
export const localSensors = reactive<UiSensorRecord[]>([]);
export const localPresets = reactive<WiringPresetRecord[]>([]);
export const clockTick = ref(Date.now());
export const serialDialog = reactive<SerialDialogState>({ open: false, busy: false, errorKind: '', errorText: '' });
export const stopAllDialog = reactive({
  open: false, scope: 'all' as 'all' | 'sim', targets: [] as StopTarget[], notice: ''
});
export const rateDialog = reactive<RateDialogState>({ open: false, boardId: '', text: '', error: '', needsRecordingConfirm: false, stopping: false });
export const recordStopDialog = reactive<RecordStopDialogState>({ open: false, draftId: '', boardId: '' });
export const saveRecordDialog = reactive<SaveRecordDialogState>({ open: false, draftId: '', name: '', notes: '' });
export const discardDialog = reactive<DiscardDialogState>({ open: false, draftId: '', isSavedRecord: false });
export const removeSimDialog = reactive<RemoveSimDialogState>({ open: false, boardId: '', label: '' });
export const lostDialog = reactive<LostDialogState>({ open: false, boardId: '', label: '', errorKey: '', errorParams: {}, detail: '' });
export const csvRequest = reactive<CsvRequest>({ seq: 0, mode: 'current', recordingId: '', target: 'board' });
export const exportTask = reactive<ExportTaskState>({
  active: false, phase: 'idle', framesDone: 0, framesTotal: 0, dataRowsDone: 0, dataRowsTotal: 0,
  bytesWritten: 0, bytesEstimated: null, volumesDone: 0, currentVolume: 0, volumesEstimate: null,
  currentFile: '', elapsedMs: 0, message: '', cancelled: false, failed: false, lastResult: null, perf: null
});
/** Measured timings for building the CSV source from a stored recording. */
export const csvSourcePerf = reactive({ recordingId: '', frameCount: 0, loadFramesMs: 0, sortMs: 0, buildArchiveMs: 0, totalMs: 0, at: '' });

export const runtimes = new Map<string, BoardRuntime>();
export const recordingBuffers = new Map<string, RecordingBuffer>();
export const fixedBindings = reactive<Record<string, FixedRecipeV2>>({});
export const lastConfirmedBindings = reactive<Record<string, LastConfirmedV2>>({});
export const fixedReviewReasons = reactive<Record<string, string>>({});
export const fixedStoreState = reactive<FixedStoreState>({
  loaded: false, legacyCount: 0, invalidJson: false, readError: false, writeError: false, removeError: false, writeErrorKey: ''
});
export const onboardingDialog = reactive<OnboardingState>({ open: false, boardId: '', sensorId: '', reason: '' });
export interface ComboChoiceInfo {
  comboId: string;
  comboName: string;
  adapter: string;
  revisionId: string;
  revisionLabel: string;
  curveBasis: string;
  unusedBoardRows: number[];
  unusedBoardCols: number[];
  rowToSensor: Array<number | null>;
  colToSensor: Array<number | null>;
  sensorRows: number;
  sensorCols: number;
  boardRows: number;
  boardCols: number;
  /** A few sample→board coordinate previews (for the compact selector). */
  samplePoints: Array<{ label: string; board: string }>;
  /** Number of board rows/cols whose wiring differs from the first compatible combo. */
  diffRows: number;
  diffCols: number;
  /** A few differing coordinates compared with the first compatible combo. */
  coordinateDiffs: Array<{ label: string; board: string; first: string }>;
  differsFromFirst: boolean;
  /** Round 4: applicability of this combo to the current board (allowed / review / blocked). */
  level: 'allowed' | 'review' | 'blocked';
  blocked: boolean;
  unconfirmedSwipe: boolean;
  /** True when applying requires an explicit acknowledgement checkbox (review or unconfirmed swipe). */
  needsAck: boolean;
  declaredBoardModels: string[];
  currentBoardModel: string;
  currentBoardLabel: string;
  disposition: string;
  issues: Array<{ code: string; severity: 'block' | 'review'; message: string }>;
}
export interface ComboChoiceDialogState {
  open: boolean;
  boardId: string;
  sensorId: string;
  choices: ComboChoiceInfo[];
  selectedComboId: string;
  mode: 'apply' | 'switch';
  /** choose | mixed | review | confirm | blocked */
  kind: 'choose' | 'mixed' | 'review' | 'confirm' | 'blocked';
  acknowledged: boolean;
  error: string;
}
export const comboChoiceDialog = reactive<ComboChoiceDialogState>({
  open: false, boardId: '', sensorId: '', choices: [], selectedComboId: '', mode: 'apply', kind: 'choose', acknowledged: false, error: ''
});
export const reconnectDialog = reactive<ReconnectDialogState>({
  open: false, boardId: '', label: '', mode: 'choice', reasonKey: '', keepAvailable: false, keepBinding: null, fixedReview: false
});
export const serialControlSwitch = reactive<SerialControlSwitchState>({
  open: false, boardId: '', label: '', fromRole: 1, toRole: 2, busy: false, error: ''
});
export const mappingIntent = reactive<MappingIntentState>({ nonce: 0, boardId: '', sensorId: '', mode: 'manual' });
export const serialTraffic = reactive<SerialTrafficEvent[]>([]);
export const serialAttempts = reactive<Record<number, SerialAttemptInfo>>({});
export const serialPorts = new Map<string, Map<number, SerialPortLike>>();
let legacyFixedRecords: Record<string, unknown> = {};
let serialCounter = 1;
let serialAttemptCounter = 0;
let selectedDemoId: string | null = null;

export interface FixedHardwareIdentity {
  model: number;
  uidHex: string;
  hardwareVersion: string | null;
  firmwareVersion: string | null;
  rows: number;
  cols: number;
}

export interface FixedRecipeV2 {
  version: 2;
  identityKey: string;
  physicalKey: string;
  hardware: FixedHardwareIdentity;
  /** Full immutable binding: library id, revision/combo, geometry, complete line arrays with nulls, mapping version, fingerprints. */
  binding: Binding;
  bindingFingerprint: string;
  confirmedUtc: string;
}

export interface LastConfirmedV2 {
  version: 2;
  binding: Binding;
  bindingFingerprint: string;
  confirmedUtc: string;
  /** Round 4: hardware identity snapshot of the board that confirmed this binding (revalidated on Keep). */
  hardware?: FixedHardwareIdentity;
}

interface FixedStoreFileV2 {
  version: 2;
  recipes: Record<string, FixedRecipeV2>;
  updatedUtc: string;
}

interface LastStoreFileV2 {
  version: 2;
  entries: Record<string, LastConfirmedV2>;
  updatedUtc: string;
}

export interface SerialAttemptInfo {
  attempt: number;
  boardId: string;
  role: number;
  kind: 'primary' | 'temp' | 'switch' | 'reconnect';
}

interface RecordingBuffer {
  id: string;
  blobId: string;
  boardId: string;
  meta: RecordingMeta;
  pendingFrames: StoredFrame[];
  pendingTemps: TempEventRecord[];
  flushTimer: ReturnType<typeof setTimeout> | null;
  flushing: Promise<void> | null;
  flushAgain: boolean;
  originRelUs: number | null;
  lastRuntimeFrameIndex: number | null;
  recordingFrameCount: number;
  startedMonoMs: number;
  error: string | null;
  stopping: boolean;
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------
interface StorageTestHook {
  fixedFailWrite?: boolean;
  fixedFailRead?: boolean;
}

function storageTestHook(): StorageTestHook | undefined {
  if (typeof window === 'undefined') return undefined;
  return (window as unknown as { __ARRAYREADER_TEST__?: StorageTestHook }).__ARRAYREADER_TEST__;
}

function readLocalStorage(key: string): { ok: boolean; raw: string | null } {
  const hook = storageTestHook();
  if (hook?.fixedFailRead) return { ok: false, raw: null };
  try {
    return { ok: true, raw: localStorage.getItem(key) };
  } catch {
    return { ok: false, raw: null };
  }
}

function writeLocalStorage(key: string, value: string): boolean {
  const hook = storageTestHook();
  if (hook?.fixedFailWrite) return false;
  try {
    localStorage.setItem(key, value);
    return true;
  } catch {
    return false;
  }
}

function removeLocalStorage(key: string): boolean {
  const hook = storageTestHook();
  if (hook?.fixedFailWrite) return false;
  try {
    localStorage.removeItem(key);
    return true;
  } catch {
    return false;
  }
}

function isBindingShape(value: unknown): value is Binding {
  if (!value || typeof value !== 'object') return false;
  const b = value as Record<string, unknown>;
  return typeof b['sensorId'] === 'string' && typeof b['revisionId'] === 'string' && typeof b['comboId'] === 'string'
    && Number.isInteger(b['boardRows']) && Number.isInteger(b['boardCols']) && Number.isInteger(b['sensorRows']) && Number.isInteger(b['sensorCols'])
    && Array.isArray(b['rowToSensor']) && Array.isArray(b['colToSensor']) && b['sensorDevice'] !== null && typeof b['sensorDevice'] === 'object';
}

function isFixedRecipeShape(value: unknown): value is FixedRecipeV2 {
  if (!value || typeof value !== 'object') return false;
  const r = value as Record<string, unknown>;
  return r['version'] === 2 && typeof r['identityKey'] === 'string' && isBindingShape(r['binding'])
    && typeof r['bindingFingerprint'] === 'string' && typeof r['hardware'] === 'object' && r['hardware'] !== null;
}

function isLastConfirmedShape(value: unknown): value is LastConfirmedV2 {
  if (!value || typeof value !== 'object') return false;
  const e = value as Record<string, unknown>;
  return e['version'] === 2 && isBindingShape(e['binding']) && typeof e['bindingFingerprint'] === 'string';
}

/** Load v2 fixed + last-confirmed records and legacy v1 records. Never throws; issues are explicit in fixedStoreState. */
export function loadFixedStores(): void {
  fixedStoreState.loaded = true;
  fixedStoreState.invalidJson = false;
  fixedStoreState.readError = false;
  fixedStoreState.writeError = false;
  fixedStoreState.removeError = false;
  fixedStoreState.writeErrorKey = '';
  fixedStoreState.legacyCount = 0;
  legacyFixedRecords = {};
  for (const key of Object.keys(fixedBindings)) delete fixedBindings[key];
  for (const key of Object.keys(lastConfirmedBindings)) delete lastConfirmedBindings[key];
  // ----- fixed v2 -----
  const fixedRead = readLocalStorage(FIXED_KEY_V2);
  if (!fixedRead.ok) {
    fixedStoreState.readError = true;
  } else if (fixedRead.raw) {
    try {
      const parsed = JSON.parse(fixedRead.raw) as Partial<FixedStoreFileV2>;
      if (!parsed || parsed.version !== 2 || !parsed.recipes || typeof parsed.recipes !== 'object' || Array.isArray(parsed.recipes)) {
        fixedStoreState.invalidJson = true;
      } else {
        for (const [key, recipe] of Object.entries(parsed.recipes)) {
          if (isFixedRecipeShape(recipe)) fixedBindings[key] = recipe;
          else fixedStoreState.invalidJson = true;
        }
      }
    } catch {
      fixedStoreState.invalidJson = true;
    }
  }
  // ----- last confirmed v2 -----
  const lastRead = readLocalStorage(LAST_KEY_V2);
  if (!lastRead.ok) {
    fixedStoreState.readError = true;
  } else if (lastRead.raw) {
    try {
      const parsed = JSON.parse(lastRead.raw) as Partial<LastStoreFileV2>;
      if (!parsed || parsed.version !== 2 || !parsed.entries || typeof parsed.entries !== 'object' || Array.isArray(parsed.entries)) {
        fixedStoreState.invalidJson = true;
      } else {
        for (const [key, entry] of Object.entries(parsed.entries)) {
          if (isLastConfirmedShape(entry)) lastConfirmedBindings[key] = entry;
          else fixedStoreState.invalidJson = true;
        }
      }
    } catch {
      fixedStoreState.invalidJson = true;
    }
  }
  // ----- legacy v1 (never auto-applied; review required) -----
  const legacyRead = readLocalStorage(LEGACY_FIXED_KEY_V1);
  if (legacyRead.ok && legacyRead.raw) {
    try {
      const parsed = JSON.parse(legacyRead.raw) as Record<string, unknown>;
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        legacyFixedRecords = parsed;
        fixedStoreState.legacyCount = Object.keys(parsed).length;
      }
    } catch {
      // A malformed legacy payload cannot be trusted; treat it as an unusable legacy record.
      fixedStoreState.legacyCount = 1;
    }
  }
  if (fixedStoreState.readError || fixedStoreState.invalidJson || fixedStoreState.legacyCount > 0) {
    log('warn', 'Fixed/last mapping storage: ' + JSON.stringify({ readError: fixedStoreState.readError, invalidJson: fixedStoreState.invalidJson, legacy: fixedStoreState.legacyCount }));
  }
}

function persistFixedStore(): boolean {
  const file: FixedStoreFileV2 = { version: 2, recipes: plain(fixedBindings), updatedUtc: new Date().toISOString() };
  const ok = writeLocalStorage(FIXED_KEY_V2, JSON.stringify(file));
  fixedStoreState.writeError = !ok;
  fixedStoreState.writeErrorKey = ok ? '' : 'fixed.storageWriteFailed';
  return ok;
}

function persistLastStore(): boolean {
  const file: LastStoreFileV2 = { version: 2, entries: plain(lastConfirmedBindings), updatedUtc: new Date().toISOString() };
  const ok = writeLocalStorage(LAST_KEY_V2, JSON.stringify(file));
  if (!ok) {
    fixedStoreState.writeError = true;
    fixedStoreState.writeErrorKey = 'fixed.storageWriteFailed';
  }
  return ok;
}

function persistLegacyStore(): boolean {
  const keys = Object.keys(legacyFixedRecords);
  const ok = keys.length === 0
    ? removeLocalStorage(LEGACY_FIXED_KEY_V1)
    : writeLocalStorage(LEGACY_FIXED_KEY_V1, JSON.stringify(legacyFixedRecords));
  if (!ok) {
    fixedStoreState.removeError = true;
    fixedStoreState.writeError = true;
  }
  fixedStoreState.legacyCount = keys.length;
  return ok;
}

function removeLegacyFixedRecord(identityKey: string): boolean {
  if (!identityKey || !(identityKey in legacyFixedRecords)) return true;
  delete legacyFixedRecords[identityKey];
  return persistLegacyStore();
}

function hardwareIdentityOf(info: Info): FixedHardwareIdentity {
  return {
    model: info.model,
    uidHex: info.uidHex.toUpperCase(),
    hardwareVersion: info.hardwareVersion,
    firmwareVersion: info.firmwareVersion,
    rows: info.rows,
    cols: info.cols
  };
}

function hardwareIdentityMatches(a: FixedHardwareIdentity, b: FixedHardwareIdentity): boolean {
  return a.model === b.model && a.uidHex.toUpperCase() === b.uidHex.toUpperCase() && a.rows === b.rows && a.cols === b.cols
    && (a.hardwareVersion ?? null) === (b.hardwareVersion ?? null) && (a.firmwareVersion ?? null) === (b.firmwareVersion ?? null);
}

function boardHardwareIdentity(board: BoardState): FixedHardwareIdentity | null {
  return board.info ? hardwareIdentityOf(board.info) : null;
}

/** Trusted local identity for fixed/last records: requires full UID + model. */
function boardStorageKey(board: BoardState): string {
  return board.info ? trustedIdentityKey(board.sourceKind, board.info.model, board.info.uidHex) : '';
}

function plain<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function uuid4(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  } catch {
    // fall through
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

function randomHex(n = 8): string {
  try {
    const b = new Uint8Array(n);
    crypto.getRandomValues(b);
    return Array.from(b).map((x) => x.toString(16).padStart(2, '0')).join('');
  } catch {
    return Math.random().toString(16).slice(2, 2 + n).padEnd(n, '0');
  }
}

function modeName(mode: number): string {
  return mode === 1 ? 'B' : mode === 2 ? 'P2' : mode === 3 ? 'F' : String(mode);
}

function modelLabel(model: number): string {
  if (model === MODEL_L1) return 'L1 V1-mini';
  if (model === MODEL_SIM) return 'SIM 32×32';
  return 'Model ' + model;
}

function directionCode(dir: string | number | undefined): number {
  return dir === 'REV' || dir === 2 ? DIR_REV : DIR_FWD;
}

function directionNameOf(dir: number): 'FWD' | 'REV' {
  return dir === DIR_REV ? 'REV' : 'FWD';
}

/** Round 4: board facts used by the unified compatibility/applicability evaluation. */
export function boardCompatContext(board: BoardState | null | undefined): BoardCompatContext | null {
  const info = board?.info;
  if (!board || !info) return null;
  return {
    model: Number.isInteger(info.model) ? info.model : null,
    modelLabel: modelLabel(info.model),
    rows: info.rows,
    cols: info.cols,
    hardwareVersion: info.hardwareVersion ?? null,
    firmwareVersion: info.firmwareVersion ?? null,
    mapId: Number.isInteger(info.mapId) ? info.mapId : null,
    direction: directionNameOf(board.direction),
    mappingId: board.binding?.mappingId ?? '',
    mappingVersion: board.binding?.mappingVersion ?? null
  };
}

// Round 5: source labels for board-model/revision/curve-snapshot issues (kept in i18n for zh/en parity).
const COMPAT_SOURCE_LABEL_KEYS: Record<string, Parameters<typeof t>[0]> = {
  board_models: 'compat.issue.source.board_models',
  boards: 'compat.issue.source.boards',
  revision: 'compat.issue.source.revision',
  curve_compat: 'compat.issue.source.curve_compat'
};

export function compatIssueText(issue: CompatIssue): string {
  const params = issue.params;
  const sources = issue.sources ?? [];
  let key = ('compat.issue.' + issue.code) as Parameters<typeof t>[0];
  let omitSourceSuffix = false;
  if (issue.code === 'board_model_conflict') {
    // Conflict issues carry which source excluded the current board: current board_models vs legacy boards.
    if (params.excluded === 'boards') key = 'compat.issue.board_model_conflict_legacy';
  } else if (issue.code === 'curve_board_conflict') {
    // Conflict issues carry which side excluded the current board: current revision compat vs curve_compat snapshot.
    if (params.excluded === 'curve_compat') key = 'compat.issue.curve_board_conflict_snapshot';
  } else if (issue.code === 'curve_board_mismatch') {
    if (sources.length === 1 && sources[0] === 'curve_compat') {
      key = 'compat.issue.curve_snapshot_board_mismatch';
      omitSourceSuffix = true;
    }
  } else if (issue.code === 'curve_board_unknown' && sources.length === 1 && sources[0] === 'curve_compat') {
    key = 'compat.issue.curve_snapshot_board_unknown';
    omitSourceSuffix = true;
  }
  if (issue.code === 'board_model_conflict' || issue.code === 'curve_board_conflict') omitSourceSuffix = true;
  let text: string;
  try {
    text = t(key, params);
  } catch {
    return issue.code;
  }
  if (!omitSourceSuffix && sources.length) {
    const labels = sources.map((s) => {
      const k = COMPAT_SOURCE_LABEL_KEYS[s];
      return k ? t(k) : s;
    });
    text += ' ' + t('compat.issue.sourceSuffix', { sources: labels.join(', ') });
  }
  return text;
}

export function compatIssuesText(app: ComboApplicability, severity?: 'block' | 'review'): string {
  return app.issues.filter((i) => !severity || i.severity === severity).map(compatIssueText).join('；');
}

export function compatLevelText(app: Pick<ComboApplicability, 'level' | 'unconfirmedSwipe'>): string {
  if (app.level === 'blocked') return t('compat.level.blocked');
  if (app.unconfirmedSwipe) return t('compat.level.unconfirmed');
  if (app.level === 'review') return t('compat.level.review');
  return t('compat.level.allowed');
}

export function compatSummaryLine(app: ComboApplicability): string {
  const models = app.declaredBoardModels.length ? app.declaredBoardModels.join(', ') : t('compat.unrestricted');
  return t('compat.summaryLine', { models, current: app.currentBoardModel, disposition: compatLevelText(app) });
}

function reviewReasonKey(code: string | undefined): string {
  switch (code) {
    case 'sample_missing': return 'fixed.review.sampleMissing';
    case 'sample_geometry': return 'fixed.review.geometry';
    case 'revision_missing': return 'fixed.review.revisionMissing';
    case 'revision_changed': return 'fixed.review.revisionChanged';
    case 'combo_missing': return 'fixed.review.comboMissing';
    case 'combo_changed': return 'fixed.review.comboChanged';
    case 'mapping_invalid':
    case 'fingerprint_mismatch': return 'fixed.review.changed';
    case 'hardware':
    case 'identity_unknown': return 'fixed.review.hardware';
    case 'compat_blocked': return 'fixed.review.compatBlocked';
    case 'compat_review': return 'fixed.review.compatReview';
    case 'wiring_unconfirmed': return 'fixed.review.wiringUnconfirmed';
    default: return 'fixed.review.invalid';
  }
}

export function findBoard(boardId: string | null | undefined): BoardState | undefined {
  return boardId ? boards.find((b) => b.id === boardId) : undefined;
}
export function findRuntime(boardId: string | null | undefined): BoardRuntime | undefined {
  return boardId ? runtimes.get(boardId) : undefined;
}
export const activeBoard = computed<BoardState | null>(() => findBoard(selectedBoardId.value) ?? boards[0] ?? null);

export const sensorLibrary = computed<UiSensorRecord[]>(() => {
  const builtins = BUILTIN_SENSORS.map((b) => ({ ...b, device: b.device }) as UiSensorRecord);
  const localIds = new Set(localSensors.map((s) => s.id));
  return [...builtins.filter((b) => !localIds.has(b.id)), ...localSensors];
});
export const wiringPresetList = computed<WiringPresetRecord[]>(() => {
  const builtins = BUILTIN_WIRING_PRESETS.map((p) => ({ ...p }));
  const ids = new Set(localPresets.map((p) => p.id));
  return [...builtins.filter((p) => !ids.has(p.id)), ...localPresets];
});
export const savedRecords = computed(() => recordings.filter((r) => r.status === 'saved').sort((a, b) => (b.savedAt ?? b.createdAt).localeCompare(a.savedAt ?? a.createdAt)));
export const drafts = computed(() => recordings.filter((r) => r.status === 'draft').sort((a, b) => b.createdAt.localeCompare(a.createdAt)));
export const recentRecords = computed(() => savedRecords.value.slice(0, 8));
export const currentReplayFrame = computed<StoredFrame | null>(() => replay.frames[replay.index] ?? null);
export const currentReplayMapping = computed<FrozenMapping | null>(() => replay.meta?.mapping ?? null);
export const activeExportText = computed(() => exportTask.active ? t('csv.progressFrames', { done: exportTask.framesDone, total: exportTask.framesTotal || '?' }) : '');

export function findSensorRecord(id: string | null | undefined): UiSensorRecord | undefined {
  if (!id) return undefined;
  return sensorLibrary.value.find((s) => s.id === id);
}
export function findRecordingMeta(id: string | null | undefined): RecordingMeta | undefined {
  return id ? recordings.find((r) => r.id === id) : undefined;
}

export function getDisplayMapping(board: BoardState | null | undefined): FrozenMapping | null {
  if (!board) return null;
  // Runtime session fields are not reactive proxies; viewEpoch is bumped by syncBoard on every state/frame change
  // so computed properties that display the frozen session mapping re-evaluate when a new session starts.
  // 运行时会话字段不是响应式代理；读取 viewEpoch 让依赖显示映射的计算属性在换片/新会话后重新求值。
  void board.viewEpoch;
  const rt = findRuntime(board.id);
  if (!rt) return board.binding;
  // An active session is authoritative even when it has no mapping (raw board view): binding a sample mid-session
  // must show as pending, and the live frames must keep using the frozen raw session until the next START.
  // 活动会话即使没有映射（仅电阻/原始板端）也是权威快照；采集中途绑定样片必须显示待生效，旧帧不得被新映射重解释。
  if (rt.activeSession) return rt.activeSession.mapping ?? null;
  if (rt.lastSession && (rt.latest || rt.state === 'session_lost' || rt.state === 'idle')) return rt.lastSession.mapping ?? null;
  return board.binding;
}

export function isBindingPending(board: BoardState | null | undefined): boolean {
  if (!board) return false;
  void board.viewEpoch;
  const display = getDisplayMapping(board);
  const binding = board.binding;
  if (display === binding) return false;
  if (!display && !binding) return false;
  if (!display || !binding) return true;
  return bindingKey(binding as Binding) !== bindingKey(display as Binding) || JSON.stringify(display.rowToSensor) !== JSON.stringify(binding.rowToSensor) || JSON.stringify(display.colToSensor) !== JSON.stringify(binding.colToSensor);
}

export function boardSnapshotFromRuntime(board: BoardState): BoardSnapshot {
  const info = board.info;
  const model = info?.model ?? 0;
  const source = board.sourceKind;
  return {
    key: board.id,
    label: board.label,
    model,
    modelLabel: modelLabel(model),
    rows: info?.rows ?? 0,
    cols: info?.cols ?? 0,
    mapId: info?.mapId ?? 0,
    protocolMinor: info?.minor ?? 0,
    sourceKind: source === 'sim' ? 'sim' : 'serial',
    simulated: source === 'sim',
    role: info?.role ?? board.role,
    firmwareVersion: info?.firmwareVersion ?? undefined,
    hardwareVersion: info?.hardwareVersion ?? undefined,
    boot: info?.boot,
    temperatureSourceKinds: info?.tempSources.map((s) => s.kind),
    temperatureSourceLabels: info?.tempSources.map((s) => t('health.sourceKind.' + s.kind))
  };
}

export function sessionSnapshotFromRuntime(board: BoardState, session: RuntimeSessionInfo | null): SessionSnapshot | null {
  if (!session) return null;
  return {
    sid: session.sid,
    mode: session.mode,
    direction: session.direction === DIR_REV ? 'REV' : 'FWD',
    requestedMhz: session.requestedMhz,
    ackMhz: session.ackMhz,
    startedUtc: isoFromEpochUs(session.startedEpochUs),
    startedEpochUs: session.startedEpochUs,
    single: session.single
  };
}

function boardShortLabel(board: BoardState): string {
  const info = board.info;
  if (board.sourceKind === 'sim') {
    if (info?.model === MODEL_SIM || board.kind === 'sim32') return 'SIM32';
    if (info?.model === MODEL_L1 || board.kind === 'l1') return 'SIM-L1';
    return 'SIM';
  }
  if (info?.model === MODEL_L1) return 'L1';
  return 'DEV';
}

function updateBoardIdentity(board: BoardState): void {
  const info = board.info;
  if (info) {
    const short = info.uidShort || '????';
    board.label = modelLabel(info.model) + ' #' + short;
    board.shortLabel = boardShortLabel(board);
    board.trustedIdentity = isTrustedUidHex(info.uidHex);
    board.physicalKey = board.trustedIdentity ? physicalIdentityKey(info.model, info.uidHex) : '';
    board.identityKey = board.trustedIdentity ? boardStorageKey(board) : board.sourceKind + ':untrusted:' + board.id;
  } else {
    board.label = board.baseName;
    board.shortLabel = boardShortLabel(board);
    board.identityKey = board.sourceKind + ':' + board.id;
    board.trustedIdentity = false;
    board.physicalKey = '';
  }
}

export function refreshBoardInterfaces(board: BoardState): void {
  if (board.sourceKind === 'sim') {
    board.interfaces = board.roleOptions.map((role) => ({ role, source: 'sim' as const, present: true, active: role === board.role }));
  } else {
    const ports = serialPorts.get(board.id);
    const roles = ports ? Array.from(ports.keys()).sort((a, b) => a - b) : [board.role];
    board.interfaces = roles.map((role) => ({ role, source: 'serial' as const, present: Boolean(ports?.has(role)), active: role === board.role }));
  }
}

export function syncBoard(board: BoardState): void {
  const rt = findRuntime(board.id);
  if (!rt) return;
  const previousState = board.state;
  board.state = rt.state;
  board.info = rt.info;
  // The port role is authoritative from INFO; keep the UI port chips/role selector in sync with the handshake.
  if (rt.info && rt.info.role) {
    board.role = rt.info.role;
    // A serial board exposes all attached interfaces; only the active one owns control. A simulator may expose both virtual ports.
    if (board.sourceKind === 'serial') {
      const ports = serialPorts.get(board.id);
      const roles = ports ? Array.from(ports.keys()).sort((a, b) => a - b) : [rt.info.role];
      board.roleOptions = roles.length > 0 ? roles : [rt.info.role];
    }
  }
  refreshBoardInterfaces(board);
  board.admissionOk = rt.admissionOk;
  board.admissionStatus = rt.admissionStatus;
  board.remoteBusy = rt.remoteBusy;
  board.lastError = rt.lastError;
  board.statusSnapshot = rt.statusSnapshot;
  board.session = rt.activeSession;
  board.lastSession = rt.lastSession;
  board.latestFrame = rt.latest;
  if (!board.viewPaused) {
    board.displayFrame = rt.latest;
  } else if (!rt.latest) {
    board.displayFrame = null;
  }
  if (rt.state !== 'acquiring' && rt.state !== 'single') {
    board.viewPaused = false;
    if (rt.latest) board.displayFrame = rt.latest;
  }
  const metrics: RuntimeMetrics = rt.getMetrics();
  board.framesReceived = metrics.framesReceived;
  board.droppedFrames = metrics.droppedFrames;
  board.effectiveFps = metrics.effectiveFps;
  board.drawFps = metrics.drawFps;
  board.badCrc = metrics.badCrc;
  board.badHeader = metrics.badHeader;
  board.lateDuplicates = metrics.lateDuplicates;
  board.invalidFrames = metrics.invalidFrames;
  board.temps = rt.getTemps();
  if (board.state === 'idle' && previousState === 'handshaking') {
    // Connection just succeeded; identity and fixed installation can be resolved.
    updateBoardIdentity(board);
  } else {
    updateBoardIdentity(board);
  }
  ensureSelection(board);
  board.viewEpoch++;
}

function ensureSelection(board: BoardState): void {
  const info = board.info;
  if (!info) {
    board.selectedRow = 0;
    board.selectedCol = 0;
    return;
  }
  const mapping = getDisplayMapping(board);
  if (board.viewMode === 'sensor' && mapping) {
    // If current board cell is unmapped in sensor view, pick the first mapped cell.
    const rowIdx = board.selectedRow;
    const colIdx = board.selectedCol;
    const rowInBounds = rowIdx >= 0 && rowIdx < mapping.boardRows;
    const colInBounds = colIdx >= 0 && colIdx < mapping.boardCols;
    const mapped = rowInBounds && colInBounds && mapping.rowToSensor[rowIdx] !== null && mapping.colToSensor[colIdx] !== null;
    if (!mapped) {
      let found = false;
      for (let r = 0; r < mapping.boardRows && !found; r++) {
        if (mapping.rowToSensor[r] === null) continue;
        for (let c = 0; c < mapping.boardCols; c++) {
          if (mapping.colToSensor[c] === null) continue;
          board.selectedRow = r;
          board.selectedCol = c;
          found = true;
          break;
        }
      }
      if (!found) {
        board.selectedRow = 0;
        board.selectedCol = 0;
      }
    }
  } else {
    board.selectedRow = Math.min(Math.max(0, board.selectedRow), Math.max(0, info.rows - 1));
    board.selectedCol = Math.min(Math.max(0, board.selectedCol), Math.max(0, info.cols - 1));
  }
}

function errorTextOf(err: RuntimeErrorInfo | null | undefined, fallbackKey = 'error.unknown'): string {
  if (!err) return t(fallbackKey, { reason: '' });
  return t(err.key, err.params);
}

function controlOpts(board: BoardState): ControlOptions {
  return { boardPresent: true, conflict: board.remoteBusy ? 'remote_busy' : '', controllable: true };
}

export interface BoardRateCheck {
  ok: boolean;
  mhz: number | null;
  errorKey?: string;
  errorParams?: Record<string, string | number>;
  capability: CapabilityEvaluation | null;
}

export function getBoardCapability(board: BoardState | null | undefined, single = board?.single ?? false, mode = board?.mode ?? MODE_P2, direction = board?.direction ?? DIR_FWD): CapabilityEvaluation | null {
  if (!board || !board.info) return null;
  return evaluateRateCapability(board.info, board.sourceKind, mode, direction, single, controlOpts(board));
}

export function rateHintForBoard(board: BoardState | null | undefined): { maxMhz: number; text: string; allowed: boolean } {
  if (!board || !board.info) return { maxMhz: 0, text: t('sidebar.rateRangeUnknown'), allowed: false };
  const cap = getBoardCapability(board, false, board.mode, board.direction);
  if (!cap || !getSupportedModes(board.info, board.direction).includes(board.mode)) return { maxMhz: 0, text: t('error.modeUnsupported'), allowed: false };
  const max = cap.limit_mhz;
  return {
    maxMhz: max,
    allowed: cap.ok && max > 0,
    text: max > 0 ? t('sidebar.rateRange', { min: '0.001', max: formatMhz(max), resolution: '0.001' }) : t('error.rateMaxZero')
  };
}

function mapCapabilityError(board: BoardState, code: string | undefined, requestedMhz: number, cap: CapabilityEvaluation | null): { errorKey: string; errorParams: Record<string, string | number> } {
  switch (code) {
    case 'over_limit':
      return { errorKey: 'error.rateOutOfRange', errorParams: { req: formatMhz(requestedMhz), max: formatMhz(cap?.limit_mhz ?? 0) } };
    case 'zero':
      return { errorKey: 'error.rateNotPositive', errorParams: {} };
    case 'zero_limit':
    case 'max_zero':
      return { errorKey: 'error.rateMaxZero', errorParams: {} };
    case 'continuous_disabled':
      return { errorKey: 'error.capsContinuous', errorParams: {} };
    case 'single_disabled':
    case 'single_unsupported':
      return { errorKey: 'error.capsSingle', errorParams: {} };
    case 'mode_unsupported':
    case 'direction_unsupported':
      return { errorKey: 'error.modeUnsupported', errorParams: {} };
    case 'sim_spoofed':
      return { errorKey: 'serial.simDeclared', errorParams: {} };
    case 'unregistered_model':
      return { errorKey: 'serial.unknownModel', errorParams: { model: board.info?.model ?? '?' } };
    case 'unregistered_configuration':
    case 'invalid_bidir':
    case 'invalid_mode_table':
      return { errorKey: 'serial.identityMismatch', errorParams: { reason: code ?? 'unregistered' } };
    case 'conflict':
      return { errorKey: 'error.ackBusy', errorParams: {} };
    default:
      return { errorKey: 'error.rateInvalid', errorParams: { reason: code ?? 'invalid' } };
  }
}

/** Validate the editable rate text for the current board/mode/direction. */
export function validateBoardRate(board: BoardState, text: string, singleOverride?: boolean): BoardRateCheck {
  if (!board.info) return { ok: false, mhz: null, errorKey: 'error.noDevice', errorParams: {}, capability: null };
  if (!board.admissionOk) {
    const mapped = mapCapabilityError(board, board.admissionStatus, 0, null);
    return { ok: false, mhz: null, errorKey: mapped.errorKey, errorParams: mapped.errorParams, capability: null };
  }
  const single = singleOverride ?? board.single;
  const cap = getBoardCapability(board, single, board.mode, board.direction);
  if (single) {
    const req = evaluateRateRequest(cap!, 0, true);
    if (!req.ok) {
      const mapped = mapCapabilityError(board, req.code, 0, cap);
      return { ok: false, mhz: 0, errorKey: mapped.errorKey, errorParams: mapped.errorParams, capability: cap };
    }
    return { ok: true, mhz: 0, capability: cap };
  }
  const parsed = parseRateText(text);
  if (!parsed.ok) {
    let key = 'error.rateInvalid';
    if (parsed.code === 'zero') key = 'error.rateNotPositive';
    else if (parsed.code === 'over_precision') key = 'error.rateTooPrecise';
    return { ok: false, mhz: null, errorKey: key, errorParams: { reason: rateErrorReason(parsed.code) }, capability: cap };
  }
  const req = evaluateRateRequest(cap!, parsed.mhz!, false);
  if (!req.ok) {
    const mapped = mapCapabilityError(board, req.code, parsed.mhz!, cap);
    return { ok: false, mhz: parsed.mhz, errorKey: mapped.errorKey, errorParams: mapped.errorParams, capability: cap };
  }
  return { ok: true, mhz: parsed.mhz, capability: cap };
}

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------
export async function initialize(): Promise<void> {
  try {
    // Load fixed/reconnect records only after all storage keys are initialised.
    loadFixedStores();
    const [savedSensors, savedPresets, savedRecordings] = await Promise.all([
      listSensorRecords(), listWiringPresets(), listRecordings()
    ]);
    localSensors.splice(0, localSensors.length);
    for (const rec of savedSensors) {
      try {
        const decoded = decodeSensorRecordFromStorage(rec);
        localSensors.push({ ...decoded.record, device: decoded.record.device as SensorDevice, builtin: false } as UiSensorRecord);
        if (decoded.migrated) {
          // Rewrite legacy internal-model records once in the canonical external shape.
          void putSensorRecord(plain(decoded.record)).catch((error) => log('warn', 'Could not migrate stored sample: ' + (error instanceof Error ? error.message : String(error))));
        }
      } catch (error) {
        log('warn', 'Skipped invalid stored sample: ' + (error instanceof Error ? error.message : String(error)));
      }
    }
    localPresets.splice(0, localPresets.length);
    for (const rec of savedPresets) {
      if (parsePresetRecord(rec)) localPresets.push(rec);
    }
    recordings.splice(0, recordings.length);
    for (const rec of savedRecordings) {
      if (rec.status === 'recording') {
        // Recover an interrupted recording as an ended draft, never as a formal record.
        // 页面异常关闭后恢复为已结束草稿，不冒充正式记录。
        const recovered: RecordingMeta = {
          ...rec,
          status: 'draft',
          endedAt: rec.endedAt ?? new Date().toISOString(),
          importWarnings: [...(rec.importWarnings ?? []), 'Recovered after an interrupted page session; verify frames before saving.'],
          notes: rec.notes || 'Recovered interrupted draft'
        };
        try {
          await putRecordingMeta(plain(recovered));
        } catch {
          // keep in memory anyway
        }
        recordings.push(recovered);
      } else {
        recordings.push(rec);
      }
    }
    log('info', t('app.subtitle') + ' · ' + APP_VERSION + ' · 本地数据已加载');
  } catch (error) {
    log('error', t('error.io', { reason: error instanceof Error ? error.message : String(error) }));
    toast('error', t('error.io', { reason: error instanceof Error ? error.message : String(error) }));
  }
  ready.value = true;
  if (typeof window !== 'undefined' && window.__ARRAYREADER_TEST__?.debug) {
    // Test-only observation seam (enabled by Playwright via addInitScript); never set in normal use.
    (window as unknown as { __ARRAYREADER_DEBUG__?: unknown }).__ARRAYREADER_DEBUG__ = {
      boards, selectedBoardId, activeBoard, runtimes, recordings, localSensors, localPresets, replay, exportTask,
      serialTraffic, serialAttempts, serialPorts, fixedBindings, lastConfirmedBindings, fixedReviewReasons, fixedStoreState,
      onboardingDialog, comboChoiceDialog, reconnectDialog, serialControlSwitch, csvSourcePerf,
      serialPortsSnapshot: () => Array.from(serialPorts.entries()).map(([boardId, m]) => ({ boardId, roles: Array.from(m.keys()).sort((a, b) => a - b) })),
      serialFake: fakeSerialSnapshot,
      unplugSerial: (role?: number, mode?: string) => unplugFakeSerialPorts(role, mode),
      reloadFixedStores: () => loadFixedStores(),
      // Round 4 test-only observation helpers (no side effects): applicability scans and fingerprint recomputation.
      evaluateCombos: (boardId: string, sensorId: string) => {
        const board = findBoard(boardId);
        const record = findSensorRecord(sensorId);
        const ctx = boardCompatContext(board);
        if (!board || !record || !ctx) return null;
        const scan = assessCombosForBoard(record.device, ctx);
        return {
          context: ctx,
          choices: scan.all.map((c) => ({ comboId: c.comboId, comboName: c.comboName, applicability: c.applicability }))
        };
      },
      bindingCompat: (boardId: string) => {
        const board = findBoard(boardId);
        const ctx = boardCompatContext(board);
        const app = board && ctx ? bindingCompatibility(board.binding, ctx) : null;
        return {
          level: app?.level ?? null,
          unconfirmedSwipe: app?.unconfirmedSwipe ?? false,
          issues: app?.issues ?? [],
          acknowledged: Boolean(app && board?.binding && bindingReviewAcknowledged(board.binding, app)),
          compatLevel: board?.binding?.compatLevel ?? null
        };
      },
      fingerprintCombo: (combo: unknown) => comboFingerprint(combo as SensorCombo),
      fingerprintRevision: (rev: unknown) => revisionFingerprint(rev as Parameters<typeof revisionFingerprint>[0]),
      fingerprintBinding: (binding: unknown) => bindingFingerprint(binding as Binding)
    };
  }
}

// ---------------------------------------------------------------------------
// Runtime and board lifecycle
// ---------------------------------------------------------------------------
function createBoardState(partial: Partial<BoardState> & Pick<BoardState, 'id' | 'sourceKind' | 'kind' | 'baseName'>): BoardState {
  const state: BoardState = {
    sourceKind: partial.sourceKind,
    kind: partial.kind,
    baseName: partial.baseName,
    id: partial.id,
    label: partial.label ?? partial.baseName,
    shortLabel: partial.shortLabel ?? 'SIM',
    identityKey: partial.identityKey ?? partial.sourceKind + ':' + partial.id,
    physicalKey: '',
    trustedIdentity: false,
    role: partial.role ?? 1,
    roleOptions: partial.roleOptions ?? [1],
    interfaces: [],
    state: 'disconnected',
    info: null,
    admissionOk: false,
    admissionStatus: 'no_handshake',
    remoteBusy: false,
    lastError: null,
    rateText: partial.rateText ?? '10',
    mode: partial.mode ?? MODE_P2,
    direction: partial.direction ?? DIR_FWD,
    single: partial.single ?? false,
    binding: null,
    fixedInstall: false,
    rawMode: partial.rawMode ?? false,
    selectedRow: 0,
    selectedCol: 0,
    viewMode: 'sensor',
    viewPaused: false,
    latestFrame: null,
    displayFrame: null,
    session: null,
    lastSession: null,
    framesReceived: 0,
    droppedFrames: 0,
    effectiveFps: 0,
    drawFps: 0,
    badCrc: 0,
    badHeader: 0,
    lateDuplicates: 0,
    invalidFrames: 0,
    temps: [],
    statusSnapshot: null,
    activeRecordingId: null,
    lastRecordingDraftId: null,
    viewEpoch: 0
  };
  return state;
}

function attachCallbacks(board: BoardState, transport: SimTransport | SerialTransport, roleOptions: number[]): BoardRuntime {
  const runtime = new BoardRuntime({
    id: board.id,
    sourceKind: board.sourceKind,
    transport,
    roleOptions,
    label: board.baseName,
    drawFpsProvider: () => settings.drawFps,
    callbacks: {
      onState: () => syncBoard(board),
      onUiUpdate: () => syncBoard(board),
      onFrame: (frame, meta) => handleLiveFrame(board, frame, meta),
      onTemp: (event) => handleLiveTemp(board, event),
      onSessionLost: (error) => handleSessionLost(board, error),
      onError: (error) => {
        log('error', board.label + ': ' + errorTextOf(error));
      }
    }
  });
  runtimes.set(board.id, runtime);
  return runtime;
}

function selectBoardInternal(board: BoardState, openHeatmap = false): void {
  selectedBoardId.value = board.id;
  targetMode.value = 'board';
  if (openHeatmap) openPage('heatmap');
}

async function afterConnected(board: BoardState, announce = true): Promise<void> {
  syncBoard(board);
  if (board.state === 'rejected') {
    const err = board.lastError;
    const msg = errorTextOf(err, 'error.modeUnsupported');
    log('warn', board.label + ': ' + msg);
    toast('warn', msg, 6000);
  } else if (board.state === 'idle') {
    if (announce) log('info', t('sidebar.connected') + ': ' + board.label + ' · ' + (board.info?.firmwareVersion ? t('status.fwVersion', { v: board.info.firmwareVersion }) : t('status.fwUnknown')));
    handleConnectionMapping(board);
  }
}

// ---------------------------------------------------------------------------
// Mapping setup, fixed-install restore, reconnect prompt and explicit raw mode
// 映射来源（首用/固定恢复/重连沿用）与显式仅板端电阻：不按尺寸推断接线、不自动采集。
// ---------------------------------------------------------------------------
export function fixedReviewMessage(key: string): string {
  try {
    return t(key as Parameters<typeof t>[0]);
  } catch {
    return key;
  }
}

function openReconnectDialog(board: BoardState, mode: 'choice' | 'review', reasonKey = '', keepBinding: Binding | null = null, fixedReview = false): void {
  reconnectDialog.open = true;
  reconnectDialog.boardId = board.id;
  reconnectDialog.label = board.label;
  reconnectDialog.mode = mode;
  reconnectDialog.reasonKey = reasonKey;
  reconnectDialog.keepAvailable = Boolean(keepBinding && mode === 'choice');
  reconnectDialog.keepBinding = keepBinding ? deepClone(keepBinding) : null;
  reconnectDialog.fixedReview = fixedReview;
}

export function openOnboarding(boardId: string, sensorId = '', reason = ''): void {
  const board = findBoard(boardId);
  if (!board || !board.info) return;
  onboardingDialog.open = true;
  onboardingDialog.boardId = boardId;
  onboardingDialog.sensorId = sensorId;
  onboardingDialog.reason = reason;
}

export function closeOnboarding(): void {
  onboardingDialog.open = false;
  onboardingDialog.boardId = '';
  onboardingDialog.sensorId = '';
  onboardingDialog.reason = '';
}

export function beginMappingIntent(boardId: string, sensorId: string, mode: 'manual' | 'preset'): void {
  mappingIntent.boardId = boardId;
  mappingIntent.sensorId = sensorId;
  mappingIntent.mode = mode;
  mappingIntent.nonce++;
  openPage('wiring');
}

export function clearMappingIntent(): void {
  mappingIntent.boardId = '';
  mappingIntent.sensorId = '';
  mappingIntent.mode = 'manual';
  mappingIntent.nonce = 0;
}

export function onboardingManual(): void {
  const boardId = onboardingDialog.boardId;
  const sensorId = onboardingDialog.sensorId;
  closeOnboarding();
  beginMappingIntent(boardId, sensorId, 'manual');
}

export function onboardingPreset(): void {
  const boardId = onboardingDialog.boardId;
  const sensorId = onboardingDialog.sensorId;
  closeOnboarding();
  beginMappingIntent(boardId, sensorId, 'preset');
}

export function onboardingRaw(): boolean {
  const boardId = onboardingDialog.boardId;
  const ok = applyRawMode(boardId);
  if (ok) closeOnboarding();
  return ok;
}

function evaluateFixedRecipe(board: BoardState, recipe: FixedRecipeV2): { ok: true } | { ok: false; reasonKey: string } {
  const info = board.info;
  const hw = boardHardwareIdentity(board);
  if (!info || !hw) return { ok: false, reasonKey: 'fixed.review.hardware' };
  if (!board.trustedIdentity || recipe.identityKey !== boardStorageKey(board) || recipe.physicalKey !== board.physicalKey) {
    return { ok: false, reasonKey: 'fixed.review.hardware' };
  }
  if (!recipe.hardware || !hardwareIdentityMatches(recipe.hardware, hw)) return { ok: false, reasonKey: 'fixed.review.hardware' };
  if (recipe.binding.boardRows !== info.rows || recipe.binding.boardCols !== info.cols) return { ok: false, reasonKey: 'fixed.review.geometry' };
  const record = findSensorRecord(recipe.binding.sensorId);
  const ctx = boardCompatContext(board);
  // Round 5: pass the board context so the CURRENT library combo/revision is also evaluated (a revision compat
  // change is invisible to revisionFingerprint/comboFingerprint and must still block auto-restore).
  const val = validateBindingAgainstLibrary(recipe.binding, record ?? null, info.rows, info.cols, { board: ctx ?? undefined });
  if (!val.ok) return { ok: false, reasonKey: reviewReasonKey(val.code) };
  if (bindingFingerprint(recipe.binding) !== recipe.bindingFingerprint) return { ok: false, reasonKey: 'fixed.review.changed' };
  // Round 4: a fixed recipe must still be applicable to this board; blocked or review-level never auto-restores.
  const compat = ctx ? bindingCompatibility(recipe.binding, ctx) : null;
  if (compat) {
    if (compat.blocked) return { ok: false, reasonKey: 'fixed.review.compatBlocked' };
    if (compat.level === 'review' || compat.unconfirmedSwipe) return { ok: false, reasonKey: 'fixed.review.compatReview' };
  }
  return { ok: true };
}

/** Decide mapping source for a freshly connected board. Never infer wiring from array sizes; never auto-START. */
function handleConnectionMapping(board: BoardState): void {
  if (!board.info || board.state !== 'idle' || board.binding) return;
  // Ephemeral demo boards are explicit board-only resistance; never restore/revoke normal fixed records.
  if (board.rawMode) return;
  const key = boardStorageKey(board);
  if (key && fixedBindings[key]) {
    const recipe = fixedBindings[key]!;
    const check = evaluateFixedRecipe(board, recipe);
    if (check.ok) {
      board.binding = deepClone(recipe.binding);
      board.fixedInstall = true;
      board.rawMode = false;
      delete fixedReviewReasons[key];
      ensureSelection(board);
      board.viewEpoch++;
      rememberLast(board, board.binding);
      const label = board.binding.shortCode ? board.binding.shortCode + ' · ' + board.binding.sensorName : board.binding.sensorName;
      log('info', board.label + ' · ' + t('fixed.restored', { name: label, board: board.label }) + ' · ' + t('fixed.noAutoStart'));
      toast('ok', t('fixed.restored', { name: label, board: board.label }), 3800);
      return;
    }
    fixedReviewReasons[key] = check.reasonKey;
    openReconnectDialog(board, 'review', check.reasonKey, null, true);
    log('warn', board.label + ' · fixed install needs review: ' + check.reasonKey);
    return;
  }
  if (key && key in legacyFixedRecords) {
    fixedReviewReasons[key] = 'fixed.review.legacy';
    openReconnectDialog(board, 'review', 'fixed.review.legacy', null, true);
    log('warn', board.label + ' · legacy fixed record requires review (not auto-applied)');
    return;
  }
  if (key) {
    const last = lastConfirmedBindings[key];
    if (last) {
      // Round 4: reconnect identity change (unrecorded or different hardware/firmware/geometry) is never verified.
      const hwNow = boardHardwareIdentity(board);
      const hwOk = Boolean(last.hardware && hwNow && hardwareIdentityMatches(last.hardware, hwNow));
      if (!hwOk) {
        fixedReviewReasons[key] = 'fixed.review.hardware';
        openReconnectDialog(board, 'review', 'fixed.review.hardware', null, false);
        log('warn', board.label + ' · last confirmed binding needs review: device identity changed or not recorded');
        return;
      }
      const record = findSensorRecord(last.binding.sensorId);
      const ctx = boardCompatContext(board);
      const val = validateBindingAgainstLibrary(last.binding, record ?? null, board.info.rows, board.info.cols, { board: ctx ?? undefined });
      const fp = last.binding.mappingFingerprint ?? bindingFingerprint(last.binding);
      if (val.ok && last.bindingFingerprint === fp) {
        openReconnectDialog(board, 'choice', '', last.binding, false);
        return;
      }
      fixedReviewReasons[key] = reviewReasonKey(val.code);
      openReconnectDialog(board, 'review', reviewReasonKey(val.code), null, false);
      log('warn', board.label + ' · last confirmed binding needs review: ' + (val.code ?? 'fingerprint'));
      return;
    }
  }
  if (fixedStoreState.invalidJson || fixedStoreState.readError) {
    openReconnectDialog(board, 'review', 'fixed.review.storage', null, true);
    return;
  }
  if (board.rawMode) return;
  openOnboarding(board.id, '', 'first_use');
}

export function closeReconnectDialog(): void {
  reconnectDialog.open = false;
  reconnectDialog.keepBinding = null;
  reconnectDialog.keepAvailable = false;
}

/** 沿用: re-apply the last confirmed full binding. Does not enable fixed install and never sends START. */
export function reconnectKeep(): boolean {
  const board = findBoard(reconnectDialog.boardId);
  if (!board || !board.info || !reconnectDialog.keepAvailable || !reconnectDialog.keepBinding) return false;
  const record = findSensorRecord(reconnectDialog.keepBinding.sensorId);
  const ctx = boardCompatContext(board);
  const val = validateBindingAgainstLibrary(reconnectDialog.keepBinding, record ?? null, board.info.rows, board.info.cols, { board: ctx ?? undefined });
  if (!val.ok) {
    reconnectDialog.mode = 'review';
    reconnectDialog.reasonKey = reviewReasonKey(val.code);
    reconnectDialog.keepAvailable = false;
    reconnectDialog.keepBinding = null;
    return false;
  }
  const binding = deepClone(reconnectDialog.keepBinding);
  board.binding = binding;
  board.fixedInstall = false;
  board.rawMode = false;
  ensureSelection(board);
  board.viewEpoch++;
  closeReconnectDialog();
  delete fixedReviewReasons[board.identityKey];
  rememberLast(board, binding);
  log('info', board.label + ' · ' + t('reconnect.kept', { name: binding.sensorName }));
  toast('ok', t('reconnect.kept', { name: binding.sensorName }), 3400);
  return true;
}

/** 更换: revoke old fixed/last links and go to the sample library; the old binding is not silently reused. */
export function reconnectChange(): void {
  const board = findBoard(reconnectDialog.boardId);
  const boardId = reconnectDialog.boardId;
  closeReconnectDialog();
  if (board && board.info) {
    const key = boardStorageKey(board);
    if (key) {
      delete fixedReviewReasons[key];
      revokeMappingPersistence(board, { clearFixed: true, clearLast: true });
    }
    board.binding = null;
    board.fixedInstall = false;
    board.rawMode = false;
    ensureSelection(board);
    board.viewEpoch++;
  }
  log('info', t('reconnect.change') + (board ? ' · ' + board.label : ''));
  if (boardId) openPage('sensors');
}

export function reconnectRaw(): boolean {
  const boardId = reconnectDialog.boardId;
  closeReconnectDialog();
  return applyRawMode(boardId);
}

interface RevokeOptions {
  clearFixed?: boolean;
  clearLast?: boolean;
}

/**
 * Revoke persisted mapping links for a board. Returns false when localStorage refuses the removal;
 * callers must surface this explicitly (never pretend the old fixed record was cleared).
 */
function revokeMappingPersistence(board: BoardState, options: RevokeOptions): boolean {
  const key = boardStorageKey(board);
  if (!key) return true;
  let ok = true;
  if (options.clearFixed) {
    const prevFixed = fixedBindings[key];
    if (prevFixed) {
      delete fixedBindings[key];
      if (!persistFixedStore()) {
        fixedBindings[key] = prevFixed;
        ok = false;
      }
    }
    if (key in legacyFixedRecords) {
      const prevLegacy = legacyFixedRecords[key];
      delete legacyFixedRecords[key];
      if (!persistLegacyStore()) {
        legacyFixedRecords[key] = prevLegacy;
        fixedStoreState.legacyCount = Object.keys(legacyFixedRecords).length;
        ok = false;
      }
    }
    delete fixedReviewReasons[key];
  }
  if (options.clearLast) {
    const prevLast = lastConfirmedBindings[key];
    if (prevLast) {
      delete lastConfirmedBindings[key];
      if (!persistLastStore()) {
        lastConfirmedBindings[key] = prevLast;
        ok = false;
      }
    }
  }
  if (!ok) {
    fixedStoreState.removeError = true;
    fixedStoreState.writeError = true;
    fixedStoreState.writeErrorKey = 'fixed.storageRemoveFailed';
    log('error', board.label + ': ' + t('fixed.storageRemoveFailed'));
    toast('error', t('fixed.storageRemoveFailed'), 6800);
  }
  return ok;
}

/** Update (or create) the immutable fixed recipe for the board's current binding. */
function updateFixedRecipeForBoard(board: BoardState, binding: Binding): boolean {
  const key = board.identityKey;
  const hw = boardHardwareIdentity(board);
  if (!key || !board.trustedIdentity || !hw) return false;
  const recipe: FixedRecipeV2 = {
    version: 2,
    identityKey: key,
    physicalKey: board.physicalKey,
    hardware: hw,
    binding: deepClone(binding),
    bindingFingerprint: bindingFingerprint(binding),
    confirmedUtc: new Date().toISOString()
  };
  fixedBindings[key] = recipe;
  const ok = persistFixedStore();
  if (!ok) {
    delete fixedBindings[key];
    fixedStoreState.writeError = true;
    fixedStoreState.writeErrorKey = 'fixed.storageWriteFailed';
    return false;
  }
  delete fixedReviewReasons[key];
  if (key in legacyFixedRecords) removeLegacyFixedRecord(key);
  return true;
}

function rememberLast(board: BoardState, binding: Binding): boolean {
  const key = boardStorageKey(board);
  if (!key || !board.trustedIdentity) return true;
  const hw = boardHardwareIdentity(board);
  const entry: LastConfirmedV2 = {
    version: 2,
    binding: deepClone(binding),
    bindingFingerprint: bindingFingerprint(binding),
    confirmedUtc: new Date().toISOString(),
    ...(hw ? { hardware: hw } : {})
  };
  lastConfirmedBindings[key] = entry;
  const ok = persistLastStore();
  if (!ok) {
    fixedStoreState.writeError = true;
    fixedStoreState.writeErrorKey = 'fixed.lastWriteFailed';
    log('warn', board.label + ': ' + t('fixed.lastWriteFailed'));
    toast('warn', t('fixed.lastWriteFailed'), 5200);
  }
  return ok;
}

/** Persist mapping changes after a successful apply: fixed recipe is updated atomically or the toggle is turned off explicitly. */
function finalizeBindingPersistence(board: BoardState, binding: Binding): void {
  const key = board.identityKey;
  delete fixedReviewReasons[key];
  if (binding.compatLevel === 'review') {
    // Round 4: a review-acknowledged binding is session-only: never fixed, never reused as last-confirmed.
    let turnedOff = false;
    if (key && fixedBindings[key]) {
      const saved = fixedBindings[key];
      delete fixedBindings[key];
      if (!persistFixedStore()) {
        fixedBindings[key] = saved;
        fixedStoreState.writeError = true;
        fixedStoreState.writeErrorKey = 'fixed.storageWriteFailed';
      } else {
        turnedOff = true;
      }
    }
    if (board.fixedInstall) {
      board.fixedInstall = false;
      turnedOff = true;
    }
    if (key && lastConfirmedBindings[key]) {
      const prevLast = lastConfirmedBindings[key];
      delete lastConfirmedBindings[key];
      if (!persistLastStore()) lastConfirmedBindings[key] = prevLast;
    }
    if (turnedOff) {
      log('info', board.label + ' · ' + t('fixed.disabledForReview'));
      toast('info', t('fixed.disabledForReview'), 4600);
    }
    return;
  }
  if (board.fixedInstall) {
    if (!updateFixedRecipeForBoard(board, binding)) {
      board.fixedInstall = false;
      delete fixedBindings[key];
      toast('error', t('fixed.storageWriteFailed'), 6800);
      log('error', board.label + ': ' + t('fixed.storageWriteFailed'));
    }
  } else if (key && (fixedBindings[key] || key in legacyFixedRecords)) {
    const saved = fixedBindings[key];
    if (saved) {
      delete fixedBindings[key];
      if (!persistFixedStore()) {
        fixedBindings[key] = saved;
        fixedStoreState.writeError = true;
        fixedStoreState.writeErrorKey = 'fixed.storageWriteFailed';
      }
    }
    if (key in legacyFixedRecords) removeLegacyFixedRecord(key);
  }
  rememberLast(board, binding);
}

/** Explicit board-only resistance acquisition: clears sample binding/pressure/subset, revokes fixed + last links. */
export function applyRawMode(boardId: string): boolean {
  const board = findBoard(boardId);
  if (!board || !board.info) return false;
  revokeMappingPersistence(board, { clearFixed: true, clearLast: true });
  board.binding = null;
  board.fixedInstall = false;
  board.rawMode = true;
  ensureSelection(board);
  board.viewEpoch++;
  const msg = t('raw.applied', { rows: board.info.rows, cols: board.info.cols, points: board.info.rows * board.info.cols });
  log('info', board.label + ' · ' + msg);
  toast('ok', msg, 3600);
  return true;
}

/** Internal raw mode for explicit dual-board demo (no dialogs); never touches normal persisted bindings. */
function setRawModeForDemo(board: BoardState): void {
  board.binding = null;
  board.fixedInstall = false;
  board.rawMode = true;
  ensureSelection(board);
  board.viewEpoch++;
}

function uidHexFromText(text: string): string {
  return Array.from(uidFromText(text)).map((b) => b.toString(16).padStart(2, '0')).join('').toUpperCase();
}

/**
 * Allocate a simulator identity that never collides with an active instance of the same kind.
 * Normal instances reuse the lowest free suffix (so one-board fixed install still restores after reload);
 * dual-board demo instances use an isolated DEMO-* identity so they cannot touch normal fixed/last records.
 */
function simUidSuffix(kind: 'l1' | 'sim32', ephemeral = false): string {
  const active = new Set<string>();
  for (const b of boards) {
    if (b.sourceKind === 'sim' && b.kind === kind && b.info?.uidHex) active.add(b.info.uidHex.toUpperCase());
  }
  const free = (suffix: string): boolean => !active.has(uidHexFromText(suffix));
  const persisted = (suffix: string): boolean => {
    const model = kind === 'l1' ? MODEL_L1 : MODEL_SIM;
    const key = trustedIdentityKey('sim', model, uidHexFromText(suffix));
    return Boolean(key && (fixedBindings[key] || lastConfirmedBindings[key]));
  };
  const persistedFixed = (suffix: string): boolean => {
    const model = kind === 'l1' ? MODEL_L1 : MODEL_SIM;
    const key = trustedIdentityKey('sim', model, uidHexFromText(suffix));
    return Boolean(key && fixedBindings[key]);
  };
  const candidates: string[] = [];
  if (kind === 'l1') {
    for (let i = 0; i < 26; i++) candidates.push('L1-' + String.fromCharCode(65 + i));
    for (let n = 27; n <= 99; n++) candidates.push('L1-' + n);
  } else {
    candidates.push('SIM-32x32_interleaved');
    for (let n = 2; n <= 99; n++) candidates.push('SIM-32x32_interleaved-' + n);
  }
  if (ephemeral) {
    const prefix = kind === 'l1' ? 'DEMO-L1-' : 'DEMO-SIM32-';
    for (let i = 0; i < 26; i++) {
      const suffix = prefix + String.fromCharCode(65 + i);
      if (free(suffix)) return suffix;
    }
    return prefix + randomHex(4).toUpperCase();
  }
  const freeCandidates = candidates.filter(free);
  if (freeCandidates.length === 0) throw new Error('no free simulator identity available');
  // Prefer a persisted fixed/last identity that is not currently active so fixed installs restore deterministically
  // (including the second board of a two-board reload). Active UIDs are excluded above, so an existing board's
  // identity/key is never reused; an unused identity without persisted records falls back to the lowest suffix.
  return freeCandidates.find(persistedFixed) ?? freeCandidates.find(persisted) ?? freeCandidates[0]!;
}

export async function addSimBoard(kind: 'l1' | 'sim32', options: { silent?: boolean; rateText?: string; start?: boolean; ephemeral?: boolean } = {}): Promise<BoardState | null> {
  const suffix = simUidSuffix(kind, options.ephemeral === true);
  const uid = uidFromText(suffix);
  let simBoard: SimBoard;
  let id = 'sim-' + kind + '-' + (boards.filter((b) => b.sourceKind === 'sim').length + 1) + '-' + randomHex(3);
  while (boards.some((b) => b.id === id)) id = 'sim-' + kind + '-' + randomHex(4);
  if (kind === 'l1') {
    simBoard = makeL1Sim({ uid, name: suffix });
  } else {
    simBoard = makeSim32({ uid, name: suffix });
  }
  const transport = new SimTransport(simBoard, 1);
  const state = createBoardState({
    id,
    sourceKind: 'sim',
    kind,
    baseName: kind === 'l1' ? 'L1 V1-mini · 模拟' : 'SIM 32×32 · 模拟',
    role: 1,
    roleOptions: kind === 'l1' ? [1, 2] : [1],
    rateText: options.rateText ?? (kind === 'l1' ? '123.456' : '8.125'),
    mode: MODE_P2,
    direction: DIR_FWD,
    rawMode: options.ephemeral === true
  });
  boards.push(state);
  // Use the reactive proxy stored in the array: mutating the raw local object would bypass Vue's reactivity.
  // 必须使用数组中的响应式代理；直接修改裸对象不会触发界面更新。
  const live = boards[boards.length - 1] ?? state;
  const runtime = attachCallbacks(live, transport, live.roleOptions);
  selectedBoardId.value = live.id;
  targetMode.value = 'board';
  const result = await runtime.connect(1);
  await afterConnected(live, !options.silent);
  if (!result.ok) {
    log('error', t('error.title') + ': ' + errorTextOf(result.error));
    toast('error', errorTextOf(result.error));
  }
  openPage('heatmap');
  if (options.start) {
    await startAcquisition(live.id, { silent: true });
  }
  return live;
}

export async function addDualSimulation(): Promise<void> {
  // Ephemeral demo identities: never collide with normal L1/SIM32 fixed bindings and never revoke them.
  const l1 = await addSimBoard('l1', { silent: true, rateText: '123.456', ephemeral: true });
  const sim32 = await addSimBoard('sim32', { silent: true, rateText: '8.125', ephemeral: true });
  if (!l1 || !sim32) return;
  // The dual-board example explicitly captures board-only resistance on both simulators; no sample wiring is inferred.
  setRawModeForDemo(l1);
  setRawModeForDemo(sim32);
  if (onboardingDialog.open && (onboardingDialog.boardId === l1.id || onboardingDialog.boardId === sim32.id)) closeOnboarding();
  const a = await startAcquisition(l1.id, { silent: true });
  const b = await startAcquisition(sim32.id, { silent: true });
  if (l1) {
    selectedBoardId.value = l1.id;
    targetMode.value = 'board';
  }
  log('info', t('sim.dualStarted') + (a.ok && b.ok ? '' : ' (one or more starts failed)'));
  if (!a.ok || !b.ok) {
    toast('error', t('error.modeUnsupported'));
  } else {
    toast('ok', t('sim.dualStarted'));
  }
  openPage('heatmap');
}

export function openSerialDialog(): void {
  serialDialog.open = true;
  serialDialog.busy = false;
  serialDialog.errorKind = '';
  serialDialog.errorText = '';
}

export function closeSerialDialog(): void {
  if (serialDialog.busy) return;
  serialDialog.open = false;
}

// ---------------------------------------------------------------------------
// Serial control: single physical board across USB1/USB2; traffic tap for verification
// 串口单一控制权：同 UID+硬件身份合并接口、拒绝重复同角色/身份矛盾；实际发送帧留痕。
// ---------------------------------------------------------------------------
function serialRoleName(role: number): string {
  return role === 1 ? 'USB1' : role === 2 ? 'USB2' : 'ROLE' + role;
}

function createSerialAttempt(port: SerialPortLike, boardId: string, role: number, kind: SerialAttemptInfo['kind']): { transport: SerialTransport; attempt: number } {
  const attempt = ++serialAttemptCounter;
  serialAttempts[attempt] = { attempt, boardId, role, kind };
  const transport = new SerialTransport(port, { baudRate: 115200, role });
  const parser = new StreamParser(null);
  transport.onWrite = (bytes) => {
    try {
      const frames = parser.feed(bytes);
      for (const frame of frames) {
        serialTraffic.push({
          t: Date.now(), attempt, boardId, role,
          kind: frameName(frame.kind), sid: frame.sid, seq: frame.seq
        });
      }
      if (serialTraffic.length > 6000) serialTraffic.splice(0, serialTraffic.length - 6000);
    } catch {
      // Observation must never break the protocol path.
    }
  };
  return { transport, attempt };
}

function patchSerialAttempt(attempt: number, boardId: string, role: number, kind?: SerialAttemptInfo['kind']): void {
  const meta = serialAttempts[attempt];
  if (meta) {
    meta.boardId = boardId;
    meta.role = role;
    if (kind) meta.kind = kind;
  }
  for (const event of serialTraffic) {
    if (event.attempt === attempt) {
      event.boardId = boardId;
      event.role = role;
    }
  }
}

function rejectSerialCandidate(kind: string, text: string, detail = ''): void {
  serialDialog.busy = false;
  serialDialog.errorKind = kind;
  serialDialog.errorText = text;
  log('warn', 'Serial rejected: ' + text + (detail ? ' (' + detail + ')' : ''));
}

async function releaseCandidateBoard(live: BoardState, runtime: BoardRuntime, previousSelected: string | null): Promise<void> {
  await runtime.disconnect().catch(() => undefined);
  runtimes.delete(live.id);
  serialPorts.delete(live.id);
  const idx = boards.findIndex((b) => b.id === live.id);
  if (idx >= 0) boards.splice(idx, 1);
  if (selectedBoardId.value === live.id) {
    selectedBoardId.value = previousSelected && findBoard(previousSelected) ? previousSelected : boards[0]?.id ?? null;
    targetMode.value = 'board';
  }
}

export async function connectRealDevice(): Promise<void> {
  if (serialDialog.busy) return;
  serialDialog.busy = true;
  serialDialog.errorKind = '';
  serialDialog.errorText = '';
  let port: SerialPortLike;
  try {
    port = await requestPortForConnect();
  } catch (error) {
    const classified = classifySerialRequestError(error);
    serialDialog.busy = false;
    serialDialog.errorKind = classified.kind;
    if (classified.kind === 'cancelled') serialDialog.errorText = t('serial.cancelled');
    else if (classified.kind === 'permission') serialDialog.errorText = t('serial.permission');
    else if (classified.kind === 'busy') serialDialog.errorText = t('serial.busy');
    else if (classified.kind === 'unsupported') serialDialog.errorText = t('serial.unsupported');
    else if (classified.kind === 'insecure') serialDialog.errorText = t('serial.insecure');
    else serialDialog.errorText = t('serial.driver');
    log('warn', 'Serial request: ' + serialDialog.errorText + (classified.detail ? ' (' + classified.detail + ')' : ''));
    return;
  }
  const previousSelected = selectedBoardId.value;
  const id = 'serial-' + serialCounter++ + '-' + randomHex(3);
  const state = createBoardState({
    id,
    sourceKind: 'serial',
    kind: 'serial',
    baseName: 'L1 V1-mini',
    shortLabel: 'L1',
    rateText: '123.456',
    mode: MODE_P2,
    direction: DIR_FWD,
    roleOptions: [1]
  });
  boards.push(state);
  // Reactive proxy, so serial state changes update every component. / 使用响应式代理，串口状态变化才能驱动界面。
  const live = boards[boards.length - 1] ?? state;
  const { transport, attempt } = createSerialAttempt(port, live.id, 1, 'primary');
  const runtime = attachCallbacks(live, transport, [1]);
  selectedBoardId.value = live.id;
  targetMode.value = 'board';
  const result = await runtime.connect();
  serialDialog.busy = false;
  if (!result.ok) {
    const err = result.error;
    const isRequestError = err?.code === 'transport_open';
    serialDialog.errorKind = isRequestError ? 'busy' : 'info';
    serialDialog.errorText = isRequestError ? (err?.key === 'serial.busy' ? t('serial.busy') : t('serial.driver')) : errorTextOf(err);
    log('error', serialDialog.errorText);
    await releaseCandidateBoard(live, runtime, previousSelected);
    return;
  }
  const info = live.info;
  if (!info) {
    rejectSerialCandidate('info', t('serial.invalidInfo', { reason: 'missing INFO' }));
    await releaseCandidateBoard(live, runtime, previousSelected);
    return;
  }
  patchSerialAttempt(attempt, live.id, info.role, 'primary');
  serialPorts.set(live.id, new Map<number, SerialPortLike>([[info.role, port]]));
  live.role = info.role;
  live.roleOptions = [info.role];
  refreshBoardInterfaces(live);
  syncBoard(live);

  // ----- single-control arbitration by trusted physical identity (model + complete UID), never by name/port/suffix -----
  const existing = live.trustedIdentity && live.physicalKey
    ? boards.find((b) => b.id !== live.id && b.info && b.trustedIdentity && b.physicalKey === live.physicalKey) ?? null
    : null;
  if (existing) {
    const existingHw = boardHardwareIdentity(existing);
    const candHw = hardwareIdentityOf(info);
    if (live.state !== 'idle') {
      const err = live.lastError ? errorTextOf(live.lastError) : t('serial.identityMismatch', { reason: 'admission rejected' });
      rejectSerialCandidate('info', t('serial.secondRejected', { board: existing.label, reason: err }));
      await releaseCandidateBoard(live, runtime, previousSelected);
      return;
    }
    if (existing.sourceKind !== 'serial') {
      rejectSerialCandidate('conflict', t('serial.simConflict', { board: existing.label, role: serialRoleName(info.role), uid: info.uidHex }));
      await releaseCandidateBoard(live, runtime, previousSelected);
      return;
    }
    if (!existingHw || !hardwareIdentityMatches(existingHw, candHw)) {
      const diff = 'hw=' + String(existingHw?.hardwareVersion) + '/' + String(candHw.hardwareVersion)
        + ' fw=' + String(existingHw?.firmwareVersion) + '/' + String(candHw.firmwareVersion)
        + ' geom=' + (existingHw ? existingHw.rows + 'x' + existingHw.cols : '?') + '/' + candHw.rows + 'x' + candHw.cols;
      rejectSerialCandidate('conflict', t('serial.identityConflict', { board: existing.label, uid: info.uidHex, detail: diff }), diff);
      await releaseCandidateBoard(live, runtime, previousSelected);
      return;
    }
    const existingPorts = serialPorts.get(existing.id) ?? new Map<number, SerialPortLike>();
    if (existingPorts.has(info.role) || existing.role === info.role) {
      rejectSerialCandidate('duplicate', t('serial.duplicateRole', { board: existing.label, role: serialRoleName(info.role), uid: info.uidHex }));
      await releaseCandidateBoard(live, runtime, previousSelected);
      return;
    }
    // Merge: keep the existing controller/session untouched, store the new interface port, release the temporary runtime (no STOP).
    existingPorts.set(info.role, port);
    serialPorts.set(existing.id, existingPorts);
    existing.roleOptions = Array.from(existingPorts.keys()).sort((a, b) => a - b);
    refreshBoardInterfaces(existing);
    patchSerialAttempt(attempt, existing.id, info.role, 'temp');
    await runtime.disconnect().catch(() => undefined);
    runtimes.delete(live.id);
    const ci = boards.findIndex((b) => b.id === live.id);
    if (ci >= 0) boards.splice(ci, 1);
    serialDialog.open = false;
    serialDialog.busy = false;
    serialDialog.errorKind = '';
    serialDialog.errorText = '';
    selectedBoardId.value = existing.id;
    targetMode.value = 'board';
    syncBoard(existing);
    const msg = t('serial.merged', { board: existing.label, role: serialRoleName(info.role), uid: info.uidHex });
    log('info', msg + ' · ' + t('serial.mergedKeepControl', { role: serialRoleName(existing.role) }));
    toast('info', msg, 4000);
    openPage('heatmap');
    return;
  }
  if (live.info) live.rateText = defaultRateFor(live.info, live.info.role);
  await afterConnected(live, true);
  serialDialog.open = false;
  openPage('heatmap');
  if (live.state === 'rejected') {
    // Keep read-only diagnostics; explain why no control is offered.
    serialDialog.open = false;
  }
}

export function selectBoard(boardId: string, openHeatmap = false): void {
  const board = findBoard(boardId);
  if (!board) return;
  selectBoardInternal(board, openHeatmap);
}

export function setBoardRateText(boardId: string, text: string): void {
  const board = findBoard(boardId);
  if (board) board.rateText = text;
}

export function setBoardMode(boardId: string, mode: number): void {
  const board = findBoard(boardId);
  if (!board || !board.info) return;
  if (board.state === 'acquiring' || board.state === 'starting' || board.state === 'single' || board.state === 'stopping') return;
  board.mode = mode;
}

export function setBoardDirection(boardId: string, direction: number): void {
  const board = findBoard(boardId);
  if (!board || !board.info) return;
  if (board.state === 'acquiring' || board.state === 'starting' || board.state === 'single' || board.state === 'stopping') return;
  board.direction = direction === DIR_REV ? DIR_REV : DIR_FWD;
}

export function setBoardSingle(boardId: string, single: boolean): void {
  const board = findBoard(boardId);
  if (!board) return;
  if (board.state === 'acquiring' || board.state === 'starting' || board.state === 'single' || board.state === 'stopping') return;
  board.single = single;
}

export function setBoardViewMode(boardId: string, mode: 'sensor' | 'board'): void {
  const board = findBoard(boardId);
  if (!board) return;
  board.viewMode = mode;
  ensureSelection(board);
  board.viewEpoch++;
}

export function setSelectedCell(boardId: string, row: number, col: number): void {
  const board = findBoard(boardId);
  if (!board) return;
  board.selectedRow = Math.max(0, row);
  board.selectedCol = Math.max(0, col);
}

export function togglePauseView(boardId?: string): void {
  const board = findBoard(boardId ?? selectedBoardId.value);
  if (!board) return;
  if (board.state !== 'acquiring' && board.state !== 'single') return;
  board.viewPaused = !board.viewPaused;
  const rt = findRuntime(board.id);
  if (!board.viewPaused && rt?.latest) board.displayFrame = rt.latest;
  const key = board.viewPaused ? 'sidebar.paused' : 'sidebar.resume';
  log('info', t(key) + ' · ' + board.label + (board.viewPaused ? '' : ''));
  board.viewEpoch++;
}

export async function setBoardRole(boardId: string, role: number): Promise<boolean> {
  const board = findBoard(boardId);
  const runtime = findRuntime(boardId);
  if (!board || !runtime) return false;
  if (runtime.isActiveCapture) {
    toast('warn', t('serial.switchRoleBusy'));
    return false;
  }
  if (board.activeRecordingId) {
    toast('warn', t('error.recordingActive'));
    return false;
  }
  const result = await runtime.switchRole(role);
  if (!result.ok) {
    toast('error', errorTextOf(result.error));
    log('error', errorTextOf(result.error));
    return false;
  }
  board.role = role;
  if (board.info) {
    board.rateText = defaultRateFor(board.info, role);
  }
  board.single = false;
  board.viewPaused = false;
  refreshBoardInterfaces(board);
  await afterConnected(board, true);
  log('info', t('sim.roleSwitch') + ' → ' + (role === 1 ? t('sidebar.portUsb1') : t('sidebar.portUsb2')) + ' · ' + board.label);
  return true;
}

// ---------------------------------------------------------------------------
// Serial control switching: explicit, idle-only, fresh transport on the stored port; never sends STOP/START
// 串口控制权切换：仅在空闲且无录制/导出时显式执行；在已保存端口上新建传输与运行时，不发送 STOP/START。
// ---------------------------------------------------------------------------
function serialSwitchBlockedReason(board: BoardState, runtime: BoardRuntime): string {
  if (runtime.state !== 'idle' || board.state !== 'idle') return t('serial.switchRoleBusy');
  if (board.activeRecordingId || recordingBuffers.has(board.id)) return t('error.recordingActive');
  if (exportTask.active) return t('serial.switchExportBusy');
  return '';
}

export function requestSerialControlSwitch(boardId: string, toRole: number): boolean {
  const board = findBoard(boardId);
  const runtime = findRuntime(boardId);
  if (!board || !runtime || !board.info || board.sourceKind !== 'serial') return false;
  if (board.role === toRole) return true;
  const ports = serialPorts.get(board.id);
  if (!board.roleOptions.includes(toRole) || !ports?.has(toRole)) {
    toast('warn', t('serial.interfaceMissing', { role: serialRoleName(toRole) }), 4200);
    return false;
  }
  const blocked = serialSwitchBlockedReason(board, runtime);
  if (blocked) {
    toast('warn', blocked, 4600);
    log('warn', board.label + ' · control switch blocked: ' + blocked);
    return false;
  }
  serialControlSwitch.open = true;
  serialControlSwitch.boardId = board.id;
  serialControlSwitch.label = board.label;
  serialControlSwitch.fromRole = board.role;
  serialControlSwitch.toRole = toRole;
  serialControlSwitch.busy = false;
  serialControlSwitch.error = '';
  return true;
}

export function closeSerialControlSwitch(): void {
  if (serialControlSwitch.busy) return;
  serialControlSwitch.open = false;
  serialControlSwitch.error = '';
}

export async function confirmSerialControlSwitch(): Promise<boolean> {
  if (!serialControlSwitch.open || serialControlSwitch.busy) return false;
  const board = findBoard(serialControlSwitch.boardId);
  const oldRuntime = findRuntime(serialControlSwitch.boardId);
  if (!board || !board.info || !oldRuntime) return false;
  const blocked = serialSwitchBlockedReason(board, oldRuntime);
  if (blocked) {
    serialControlSwitch.error = blocked;
    toast('warn', blocked, 4600);
    return false;
  }
  const targetRole = serialControlSwitch.toRole;
  const oldRole = board.role;
  const ports = serialPorts.get(board.id);
  const targetPort = ports?.get(targetRole);
  const oldPort = ports?.get(oldRole);
  if (!ports || !targetPort || !oldPort) {
    serialControlSwitch.error = t('serial.interfaceMissing', { role: serialRoleName(targetRole) });
    return false;
  }
  serialControlSwitch.busy = true;
  serialControlSwitch.error = '';
  const targetLabel = serialRoleName(targetRole);
  const oldLabel = serialRoleName(oldRole);
  // Idle old runtime: disconnect closes the old port without STOP (no session). New fresh transport on the other port.
  await oldRuntime.disconnect().catch(() => undefined);
  runtimes.delete(board.id);
  const attemptInfo = createSerialAttempt(targetPort, board.id, targetRole, 'switch');
  const nextRuntime = attachCallbacks(board, attemptInfo.transport, board.roleOptions.slice());
  const result = await nextRuntime.connect();
  if (!result.ok || nextRuntime.info?.role !== targetRole) {
    const errText = result.ok ? t('serial.identityMismatch', { reason: 'role ' + String(nextRuntime.info?.role) + ' != ' + targetRole }) : errorTextOf(result.error, 'serial.driver');
    log('error', board.label + ' · switch to ' + targetLabel + ' failed: ' + errText);
    await nextRuntime.disconnect().catch(() => undefined);
    runtimes.delete(board.id);
    // Roll back to the previous interface so the board remains controllable where it was.
    const rollbackAttempt = createSerialAttempt(oldPort, board.id, oldRole, 'switch');
    const rollbackRuntime = attachCallbacks(board, rollbackAttempt.transport, board.roleOptions.slice());
    const rolledBack = await rollbackRuntime.connect();
    syncBoard(board);
    serialControlSwitch.busy = false;
    serialControlSwitch.error = rolledBack.ok
      ? t('serial.switchFailedRolledBack', { role: targetLabel, reason: errText })
      : t('serial.switchFailedOffline', { role: targetLabel, reason: errText });
    log('error', board.label + ' · ' + serialControlSwitch.error);
    return false;
  }
  board.role = targetRole;
  board.roleOptions = Array.from(ports.keys()).sort((a, b) => a - b);
  board.rateText = defaultRateFor(board.info, targetRole);
  board.single = false;
  board.viewPaused = false;
  refreshBoardInterfaces(board);
  syncBoard(board);
  serialControlSwitch.busy = false;
  serialControlSwitch.open = false;
  const msg = t('serial.switched', { board: board.label, from: oldLabel, to: targetLabel });
  log('info', msg + ' · ' + t('fixed.noAutoStart'));
  toast('ok', msg, 3600);
  // Do not run the fixed/reconnect prompt on an explicit control switch, and never auto-START.
  return true;
}

function defaultRateFor(info: Info, role: number): string {
  if (info.model === MODEL_SIM && info.bidir) return '8.125';
  if (info.model === MODEL_L1) return info.maxPortMhz <= 10000 || role === 2 ? '10' : '123.456';
  return '10';
}

function sameMappingConfig(a: FrozenMapping | Binding | null, b: FrozenMapping | Binding | null): boolean {
  if (!a && !b) return true;
  if (!a || !b) return false;
  return a.sensorId === b.sensorId && a.revisionId === b.revisionId && a.comboId === b.comboId
    && mappingArraysEqual(
      { boardRows: a.boardRows, boardCols: a.boardCols, sensorRows: a.sensorRows, sensorCols: a.sensorCols, rowToSensor: a.rowToSensor, colToSensor: a.colToSensor },
      { boardRows: b.boardRows, boardCols: b.boardCols, sensorRows: b.sensorRows, sensorCols: b.sensorCols, rowToSensor: b.rowToSensor, colToSensor: b.colToSensor }
    );
}

function configDescriptor(mapping: FrozenMapping | Binding | null, boardRows: number, boardCols: number): string {
  if (!mapping) return boardRows + '×' + boardCols + ' (' + t('raw.coordsShort') + ')';
  const short = mapping.shortCode || mapping.sensorName || mapping.sensorId;
  const fp = mapping.mappingFingerprint ? ' · ' + mapping.mappingFingerprint.slice(0, 8) : '';
  return mapping.sensorRows + '×' + mapping.sensorCols + ' (' + short + fp + ')';
}

/** Validate the current binding before START / rate restart / recording; never let an invalid or unconfirmed config start silently. */
export function mappingStartError(board: BoardState): { code: string; key: string; params?: Record<string, string | number> } | null {
  if (!board.binding) {
    return board.rawMode ? null : { code: 'mapping_setup_required', key: 'error.mappingSetupRequired' };
  }
  const info = board.info;
  if (!info) return { code: 'no_device', key: 'error.noDevice' };
  const b = board.binding;
  const dev = b.sensorDevice;
  if (!dev || dev.array_rows !== b.sensorRows || dev.array_cols !== b.sensorCols) {
    return { code: 'sample_mapping_mismatch', key: 'error.sampleMappingMismatch', params: { dr: dev?.array_rows ?? '?', dc: dev?.array_cols ?? '?', sr: b.sensorRows, sc: b.sensorCols } };
  }
  const valid = validateBindingForBoard(b, info.rows, info.cols);
  if (!valid.ok) return { code: 'mapping_invalid', key: 'error.mappingInvalid', params: { reason: valid.reason ?? '' } };
  const record = findSensorRecord(b.sensorId);
  const lib = validateBindingAgainstLibrary(b, record ?? null, info.rows, info.cols);
  if (!lib.ok) {
    if (lib.code === 'sample_geometry') {
      return { code: 'sample_mapping_mismatch', key: 'error.sampleMappingMismatch', params: { dr: record?.device.array_rows ?? '?', dc: record?.device.array_cols ?? '?', sr: b.sensorRows, sc: b.sensorCols } };
    }
    return { code: 'binding_review_required', key: 'error.bindingReviewRequired', params: { reason: fixedReviewMessage(reviewReasonKey(lib.code)) } };
  }
  // Round 4: restart/rate/record paths must never run a binding that is blocked or lacks a required review acknowledgement.
  const ctx = boardCompatContext(board);
  const compat = ctx ? bindingCompatibility(b, ctx) : null;
  if (compat) {
    if (compat.blocked) {
      return { code: 'binding_compat_blocked', key: 'error.bindingCompatBlocked', params: { reason: compatIssuesText(compat, 'block') || compat.issues.map((i) => i.code).join(', ') } };
    }
    if (compat.unconfirmedSwipe) {
      return { code: 'wiring_unconfirmed', key: 'error.wiringUnconfirmed', params: {} };
    }
    if (compat.level === 'review' && !bindingReviewAcknowledged(b, compat)) {
      return { code: 'binding_compat_review', key: 'error.bindingCompatReview', params: { reason: compatIssuesText(compat, 'review') || compat.issues.map((i) => i.code).join(', ') } };
    }
  }
  // Round 5: the current library combo/revision may carry stricter restrictions than the frozen binding snapshot
  // (revision compat is not part of the revision/combo fingerprints). Never start/rate/record if that blocks it.
  const libCombo = record && b.comboId ? record.device.combos.find((c) => c.combo_id === b.comboId) : undefined;
  const libApp = ctx && libCombo && record ? evaluateComboApplicability(record.device, libCombo, ctx) : null;
  if (libApp) {
    if (libApp.blocked) {
      return { code: 'binding_compat_blocked', key: 'error.bindingCompatBlocked', params: { reason: compatIssuesText(libApp, 'block') || libApp.issues.map((i) => i.code).join(', ') } };
    }
    if (libApp.unconfirmedSwipe) {
      return { code: 'wiring_unconfirmed', key: 'error.wiringUnconfirmed', params: {} };
    }
    if (libApp.level === 'review' && !bindingReviewAcknowledged(b, libApp)) {
      return { code: 'binding_compat_review', key: 'error.bindingCompatReview', params: { reason: compatIssuesText(libApp, 'review') || libApp.issues.map((i) => i.code).join(', ') } };
    }
  }
  return null;
}

/** Active session vs current config mismatch (pending swap/raw): used to block recording and rate changes mid-flight. */
function sessionConfigMismatch(board: BoardState): string {
  const rt = findRuntime(board.id);
  const active = rt?.activeSession;
  if (!active) return '';
  const sessionMapping = active.mapping ?? null;
  const current = board.binding ?? null;
  if (!sessionMapping && !current) return board.rawMode ? '' : t('error.mappingSetupRequired');
  if (!sessionMapping || !current) return t('error.recordingConfigMismatch');
  if (!sameMappingConfig(sessionMapping, current)) return t('error.recordingConfigMismatch');
  return '';
}

export async function startAcquisition(boardId?: string, options: { single?: boolean; silent?: boolean } = {}): Promise<RuntimeStartResult> {
  const board = findBoard(boardId ?? selectedBoardId.value);
  if (!board) return { ok: false, error: { code: 'no_board', key: 'error.noBoard' } };
  const runtime = findRuntime(board.id);
  if (!runtime) return { ok: false, error: { code: 'no_device', key: 'error.noDevice' } };
  if (board.state !== 'idle') {
    const err: RuntimeErrorInfo = { code: 'bad_state', key: board.state === 'session_lost' ? 'error.ackBadSession' : 'error.unsupportedCommand' };
    if (!options.silent) toast('warn', errorTextOf(err));
    return { ok: false, error: err };
  }
  const setupErr = mappingStartError(board);
  if (setupErr) {
    if (setupErr.key === 'error.mappingSetupRequired') openOnboarding(board.id, '');
    const err: RuntimeErrorInfo = { code: setupErr.code, key: setupErr.key, params: setupErr.params };
    if (!options.silent) toast('warn', errorTextOf(err), 5400);
    log('warn', board.label + ': ' + errorTextOf(err));
    return { ok: false, error: err };
  }
  const single = options.single ?? board.single;
  let mhz = 0;
  if (single) {
    const check = validateBoardRate(board, board.rateText, true);
    if (!check.ok) {
      const err: RuntimeErrorInfo = { code: check.errorKey ?? 'rate_invalid', key: check.errorKey ?? 'error.rateInvalid', params: check.errorParams };
      if (!options.silent) toast('error', errorTextOf(err));
      log('error', errorTextOf(err));
      return { ok: false, error: err };
    }
    mhz = 0;
  } else {
    const check = validateBoardRate(board, board.rateText, false);
    if (!check.ok || check.mhz === null) {
      const err: RuntimeErrorInfo = { code: check.errorKey ?? 'rate_invalid', key: check.errorKey ?? 'error.rateInvalid', params: check.errorParams };
      if (!options.silent) toast('error', errorTextOf(err));
      log('error', errorTextOf(err));
      return { ok: false, error: err };
    }
    mhz = check.mhz;
  }
  const mapping = board.binding ? (deepClone(board.binding) as FrozenMapping) : null;
  board.viewPaused = false;
  const result = await runtime.start({ mode: board.mode, direction: board.direction, requestedMhz: mhz, single, mapping });
  syncBoard(board);
  if (!result.ok) {
    const err = result.error ?? { code: 'start_failed', key: 'error.startTimeout' };
    if (!options.silent) toast('error', errorTextOf(err));
    log('error', board.label + ': ' + errorTextOf(err));
    return result;
  }
  if (!single) board.rateText = formatMhz(mhz);
  log('info', board.label + ' · ' + t('sidebar.start') + ' · ' + t('sidebar.mode') + ' ' + modeName(board.mode) + ' · ' + directionNameOf(board.direction) + ' · ' + (single ? t('sidebar.single') : formatMhz(mhz) + ' Hz') + ' · sid=' + result.sid + (result.ackMhz !== undefined ? ' · ACK=' + formatMhz(result.ackMhz) + ' Hz' : ''));
  if (!options.silent) toast('ok', t('sidebar.acquiring') + ' · ' + board.label + ' · sid ' + result.sid, 2600);
  return result;
}

export async function stopBoard(boardId?: string, options: { silent?: boolean; finalizeRecording?: boolean } = {}): Promise<RuntimeStopResult> {
  const board = findBoard(boardId ?? selectedBoardId.value);
  if (!board) return { ok: true };
  const runtime = findRuntime(board.id);
  if (!runtime) return { ok: true };
  const result = await runtime.stop();
  if (board.activeRecordingId) {
    await stopRecording(board.id, { silent: true, reason: 'board_stop' });
  }
  syncBoard(board);
  if (result.ok) {
    board.viewPaused = false;
    log('info', board.label + ' · ' + t('controls.stopBoard') + ' · sid ' + (runtime.lastSession?.sid ?? '—'));
  } else if (result.error) {
    const msg = errorTextOf(result.error);
    if (!options.silent) toast('error', msg, 6000);
    log('error', board.label + ': ' + msg);
  }
  return result;
}

export function openStopAllDialog(scope: 'all' | 'sim' = 'all'): void {
  const targets = collectStopTargets(scope);
  if (targets.length === 0) {
    toast('info', t('status.noBoard'));
    return;
  }
  stopAllDialog.scope = scope;
  stopAllDialog.targets = targets;
  stopAllDialog.notice = '';
  stopAllDialog.open = true;
}

function collectStopTargets(scope: 'all' | 'sim'): StopTarget[] {
  const out: StopTarget[] = [];
  for (const board of boards) {
    const rt = findRuntime(board.id);
    if (!rt) continue;
    if (scope === 'sim' && board.sourceKind !== 'sim') continue;
    if (rt.state !== 'acquiring' && rt.state !== 'single') continue;
    const rec = board.activeRecordingId ? findRecordingMeta(board.activeRecordingId) : undefined;
    out.push({
      boardId: board.id,
      label: board.label,
      sid: rt.activeSession?.sid ?? rt.lastSession?.sid ?? 0,
      token: rt.generationToken,
      recordingId: rec?.id ?? null,
      recordingName: rec?.name ?? null
    });
  }
  return out;
}

export async function confirmStopAll(): Promise<void> {
  if (!stopAllDialog.open) return;
  const targets = stopAllDialog.targets.slice();
  const changed = targets.some((target) => {
    const rt = findRuntime(target.boardId);
    if (!rt) return true;
    const sid = rt.activeSession?.sid ?? rt.lastSession?.sid ?? 0;
    if (rt.generationToken !== target.token || sid !== target.sid) return true;
    return rt.state !== 'acquiring' && rt.state !== 'single';
  });
  if (changed) {
    stopAllDialog.notice = t('dialog.stopAllChanged');
    stopAllDialog.targets = collectStopTargets(stopAllDialog.scope);
    return;
  }
  stopAllDialog.open = false;
  let stopped = 0;
  for (const target of targets) {
    const board = findBoard(target.boardId);
    const rt = findRuntime(target.boardId);
    if (!board || !rt) continue;
    const res = await rt.stop();
    if (board.activeRecordingId) await stopRecording(board.id, { silent: true, reason: 'stop_all' });
    syncBoard(board);
    log(res.ok ? 'info' : 'error', board.label + ' · ' + t('controls.stopAll') + (res.ok ? ' · OK' : ' · ' + errorTextOf(res.error)));
    if (res.ok) stopped++;
  }
  toast('ok', t('dialog.stopAllStopped', { n: stopped }), 3000);
}

export function openRateDialog(boardId?: string): void {
  const board = findBoard(boardId ?? selectedBoardId.value);
  if (!board) return;
  if (board.state !== 'acquiring' || !board.session) {
    toast('info', t('error.unsupportedCommand'));
    return;
  }
  rateDialog.open = true;
  rateDialog.boardId = board.id;
  rateDialog.text = formatMhz(board.session.requestedMhz);
  rateDialog.error = '';
  rateDialog.needsRecordingConfirm = Boolean(board.activeRecordingId);
  rateDialog.stopping = false;
}

export function closeRateDialog(): void {
  if (rateDialog.stopping) return;
  rateDialog.open = false;
}

export async function applyRateChange(confirmRecording = false): Promise<boolean> {
  const board = findBoard(rateDialog.boardId);
  const runtime = findRuntime(rateDialog.boardId);
  if (!board || !runtime) return false;
  const check = validateBoardRate({ ...board, single: false }, rateDialog.text, false);
  if (!check.ok || check.mhz === null) {
    rateDialog.error = t(check.errorKey ?? 'error.rateInvalid', check.errorParams);
    return false;
  }
  const mhz = check.mhz;
  if (board.activeRecordingId && !confirmRecording) {
    rateDialog.needsRecordingConfirm = true;
    rateDialog.error = '';
    return false;
  }
  const pendingMismatch = sessionConfigMismatch(board);
  if (pendingMismatch) {
    rateDialog.error = t('error.ratePendingBinding');
    return false;
  }
  const startErr = mappingStartError(board);
  if (startErr) {
    rateDialog.error = t(startErr.key as Parameters<typeof t>[0], startErr.params);
    return false;
  }
  rateDialog.stopping = true;
  rateDialog.error = '';
  const token = runtime.generationToken;
  const boot = board.info?.boot ?? 0;
  const mapping = board.binding ? (deepClone(board.binding) as FrozenMapping) : null;
  try {
    if (board.activeRecordingId) {
      await stopRecording(board.id, { silent: true, reason: 'rate_change' });
      syncBoard(board);
    }
    const stopped = await runtime.stop();
    syncBoard(board);
    if (!stopped.ok) {
      rateDialog.error = errorTextOf(stopped.error, 'error.stopTimeout');
      return false;
    }
    if (runtime.generationToken !== token || runtime.info?.boot !== boot) {
      rateDialog.error = t('error.ackBadSession');
      return false;
    }
    const started = await runtime.start({ mode: board.mode, direction: board.direction, requestedMhz: mhz, single: false, mapping });
    syncBoard(board);
    if (!started.ok) {
      rateDialog.error = errorTextOf(started.error, 'error.startTimeout');
      log('error', board.label + ': ' + rateDialog.error);
      return false;
    }
    board.rateText = formatMhz(mhz);
    log('info', board.label + ' · ' + t('sidebar.rateApply') + ' · ' + t('sidebar.rate') + ' ' + formatMhz(mhz) + ' Hz · sid ' + started.sid + ' · ACK ' + formatMhz(started.ackMhz ?? 0) + ' Hz');
    rateDialog.open = false;
    toast('ok', t('sidebar.rate') + ' ' + formatMhz(mhz) + ' Hz · sid ' + started.sid, 2800);
    return true;
  } finally {
    rateDialog.stopping = false;
  }
}

export async function reconnectBoard(boardId: string): Promise<boolean> {
  const board = findBoard(boardId);
  const runtime = findRuntime(boardId);
  if (!board || !runtime) return false;
  if (runtime.isActiveCapture || board.activeRecordingId) {
    toast('warn', t('serial.switchRoleBusy'));
    return false;
  }
  if (board.sourceKind === 'serial') {
    const ports = serialPorts.get(board.id);
    const port = ports?.get(board.role);
    if (!port) {
      toast('error', t('serial.interfaceMissing', { role: serialRoleName(board.role) }), 4800);
      openSerialDialog();
      return false;
    }
    await runtime.disconnect().catch(() => undefined);
    runtimes.delete(board.id);
    const attemptInfo = createSerialAttempt(port, board.id, board.role, 'reconnect');
    const fresh = attachCallbacks(board, attemptInfo.transport, board.roleOptions.slice());
    const result = await fresh.connect();
    if (!result.ok) {
      const msg = errorTextOf(result.error);
      toast('error', msg, 5200);
      log('error', board.label + ' · reconnect failed: ' + msg);
      syncBoard(board);
      return false;
    }
    const info = fresh.info;
    if (info) {
      patchSerialAttempt(attemptInfo.attempt, board.id, info.role, 'reconnect');
      board.role = info.role;
      if (!board.roleOptions.includes(info.role)) board.roleOptions = [...board.roleOptions, info.role].sort((a, b) => a - b);
      board.rateText = defaultRateFor(info, info.role);
      board.single = false;
      board.viewPaused = false;
    }
    refreshBoardInterfaces(board);
    syncBoard(board);
    await afterConnected(board, false);
    log('info', board.label + ' · ' + t('sidebar.reconnect') + ' · ' + (board.info?.firmwareVersion ? t('status.fwVersion', { v: board.info.firmwareVersion }) : t('status.fwUnknown')));
    toast('ok', t('sidebar.reconnect') + ' · ' + board.label, 2600);
    return true;
  }
  const result = await runtime.connect();
  refreshBoardInterfaces(board);
  syncBoard(board);
  if (!result.ok) {
    toast('error', errorTextOf(result.error));
    log('error', errorTextOf(result.error));
    return false;
  }
  await afterConnected(board, false);
  log('info', board.label + ' · ' + t('sidebar.reconnect') + ' · ' + (board.info?.firmwareVersion ? t('status.fwVersion', { v: board.info.firmwareVersion }) : t('status.fwUnknown')));
  toast('ok', t('sidebar.reconnect') + ' · ' + board.label, 2600);
  return true;
}

export function openRemoveSimDialog(boardId: string): void {
  const board = findBoard(boardId);
  if (!board) return;
  removeSimDialog.open = true;
  removeSimDialog.boardId = boardId;
  removeSimDialog.label = board.label;
}

export async function confirmRemoveSim(): Promise<void> {
  const board = findBoard(removeSimDialog.boardId);
  removeSimDialog.open = false;
  if (!board) return;
  await removeBoardInternal(board.id, true);
}

export async function disconnectSelectedBoard(): Promise<void> {
  const board = activeBoard.value;
  if (!board) return;
  if (board.sourceKind === 'sim') {
    openRemoveSimDialog(board.id);
    return;
  }
  await removeBoardInternal(board.id, false);
}

async function removeBoardInternal(boardId: string, isSim: boolean): Promise<void> {
  const board = findBoard(boardId);
  const runtime = findRuntime(boardId);
  if (!board || !runtime) return;
  if (runtime.state === 'acquiring' || runtime.state === 'single' || runtime.state === 'starting' || runtime.state === 'stopping') {
    await runtime.stop().catch(() => undefined);
  }
  if (board.activeRecordingId) await stopRecording(board.id, { silent: true, reason: 'board_removed' });
  const label = board.label;
  await runtime.disconnect().catch(() => undefined);
  runtimes.delete(board.id);
  serialPorts.delete(board.id);
  if (serialControlSwitch.boardId === board.id) {
    serialControlSwitch.open = false;
    serialControlSwitch.busy = false;
  }
  if (reconnectDialog.boardId === board.id) closeReconnectDialog();
  if (onboardingDialog.boardId === board.id) closeOnboarding();
  if (comboChoiceDialog.open && comboChoiceDialog.boardId === board.id) closeComboChoiceDialog();
  const idx = boards.findIndex((b) => b.id === boardId);
  if (idx >= 0) boards.splice(idx, 1);
  if (selectedBoardId.value === boardId) {
    selectedBoardId.value = boards[0]?.id ?? (replay.active ? null : null);
    targetMode.value = selectedBoardId.value ? 'board' : 'board';
  }
  const idx2 = boards.findIndex((b) => b.id === selectedBoardId.value);
  if (idx2 < 0) selectedBoardId.value = boards[0]?.id ?? null;
  log('info', (isSim ? t('sim.removed') : t('serial.disconnected')) + ': ' + label);
  toast('info', isSim ? t('sim.removed', { name: label }) : t('serial.disconnected', { name: label }), 2600);
  if (boards.length === 0 && !replay.active) openPage('welcome');
}

export function injectFrameDrop(): void {
  const board = activeBoard.value;
  if (!board || board.sourceKind !== 'sim') {
    toast('info', t('sim.dropNoBoard'));
    return;
  }
  const runtime = findRuntime(board.id);
  if (!runtime || runtime.state !== 'acquiring') {
    toast('info', t('sim.dropNoBoard'));
    return;
  }
  runtime.setSimDropNext(1);
  log('warn', t('sim.dropInjected', { board: board.label }));
  toast('warn', t('sim.dropInjected', { board: board.label }), 4200);
}

export function openLostDialogForBoard(boardId: string): void {
  const board = findBoard(boardId);
  if (!board) return;
  lostDialog.open = true;
  lostDialog.boardId = boardId;
  lostDialog.label = board.label;
  lostDialog.errorKey = board.lastError?.key ?? 'error.pingTimeout';
  lostDialog.errorParams = board.lastError?.params ?? {};
  lostDialog.detail = board.lastError?.detail ?? '';
}

// ---------------------------------------------------------------------------
// Live recording ingestion
// ---------------------------------------------------------------------------
export function handleLiveFrame(board: BoardState, frame: StoredFrame, _meta: { gapBefore: number; session: RuntimeSessionInfo }): void {
  const recId = board.activeRecordingId;
  if (!recId) return;
  const buf = recordingBuffers.get(recId);
  if (!buf || buf.error || buf.stopping) return;
  const recIndex = buf.recordingFrameCount;
  if (buf.originRelUs === null) {
    buf.originRelUs = frame.hostRelUs;
    buf.meta.firstHostRelUs = 0;
    buf.meta.firstHostEpochUs = frame.hostEpochUs;
  }
  if (buf.lastRuntimeFrameIndex !== null && frame.index > buf.lastRuntimeFrameIndex + 1) {
    buf.meta.droppedFrames += frame.index - buf.lastRuntimeFrameIndex - 1;
  }
  buf.lastRuntimeFrameIndex = frame.index;
  const adjustedRel = Math.max(0, frame.hostRelUs - buf.originRelUs);
  const stored: StoredFrame = {
    index: recIndex,
    seq: frame.seq,
    deviceUsRaw: frame.deviceUsRaw,
    hostRelUs: adjustedRel,
    hostEpochUs: frame.hostEpochUs,
    codes: frame.codes.slice()
  };
  buf.recordingFrameCount++;
  buf.pendingFrames.push(stored);
  const meta = buf.meta;
  meta.frameCount = buf.recordingFrameCount;
  meta.durationSeconds = adjustedRel / 1e6;
  meta.lastHostRelUs = adjustedRel;
  meta.lastHostEpochUs = frame.hostEpochUs;
  meta.lastDeviceUsRaw = frame.deviceUsRaw;
  meta.startDeviceUsRaw = meta.frameCount === 1 ? frame.deviceUsRaw : meta.startDeviceUsRaw;
  meta.estimatedBytes = meta.frameCount * (meta.dataLength + 16 + 2 + 112);
  meta.firstFrameIndex = meta.firstFrameIndex ?? frame.index;
  meta.lastFrameIndex = frame.index;
  scheduleRecordingFlush(buf);
}

function handleLiveTemp(board: BoardState, event: TempEventRecord): void {
  const recId = board.activeRecordingId;
  if (!recId) return;
  const buf = recordingBuffers.get(recId);
  if (!buf || buf.error || buf.stopping) return;
  buf.pendingTemps.push({ ...event });
  scheduleRecordingFlush(buf);
}

function scheduleRecordingFlush(buf: RecordingBuffer): void {
  if (buf.flushing || buf.stopping || buf.error) return;
  if (buf.pendingFrames.length >= 64 || buf.pendingTemps.length >= 32) {
    if (buf.flushTimer !== null) {
      clearTimeout(buf.flushTimer);
      buf.flushTimer = null;
    }
    void flushRecordingBuffer(buf);
  } else if (buf.flushTimer === null) {
    buf.flushTimer = setTimeout(() => {
      buf.flushTimer = null;
      void flushRecordingBuffer(buf);
    }, 140);
  }
}

async function flushRecordingBuffer(buf: RecordingBuffer, drain = false): Promise<void> {
  if (buf.error) return;
  if (buf.flushing) {
    buf.flushAgain = true;
    await buf.flushing;
    if (drain && (buf.pendingFrames.length > 0 || buf.pendingTemps.length > 0) && !buf.error) {
      await flushRecordingBuffer(buf, true);
    }
    return;
  }
  buf.flushing = (async () => {
    do {
      buf.flushAgain = false;
      const frames = buf.pendingFrames.splice(0, buf.pendingFrames.length);
      const temps = buf.pendingTemps.splice(0, buf.pendingTemps.length);
      if (frames.length > 0) await putFramesBatch(buf.blobId, frames);
      if (temps.length > 0) await putTempsBatch(buf.blobId, temps);
      await putRecordingMeta(plain(buf.meta));
    } while (buf.pendingFrames.length > 0 || buf.pendingTemps.length > 0 || buf.flushAgain);
  })();
  try {
    await buf.flushing;
  } catch (error) {
    buf.error = error instanceof Error ? error.message : String(error);
    if (!buf.stopping) {
      void failActiveRecording(buf, buf.error);
    }
  } finally {
    buf.flushing = null;
  }
}

async function failActiveRecording(buf: RecordingBuffer, message: string): Promise<void> {
  const board = findBoard(buf.boardId);
  if (board && board.activeRecordingId === buf.id) board.activeRecordingId = null;
  recordingBuffers.delete(buf.id);
  stopClockIfIdle();
  buf.meta.status = 'draft';
  buf.meta.endedAt = new Date().toISOString();
  buf.meta.importWarnings = [...(buf.meta.importWarnings ?? []), 'Write failure: ' + message];
  try {
    await putRecordingMeta(plain(buf.meta));
  } catch {
    // keep in memory draft row
  }
  toast('error', t('record.recordingFailed', { reason: message }), 8000);
  log('error', buf.meta.name + ': ' + t('record.recordingFailed', { reason: message }));
}

function recordingClockStart(): void {
  if (clockTimer === null) {
    clockTick.value = Date.now();
    clockTimer = setInterval(() => { clockTick.value = Date.now(); }, 500);
  }
}
let clockTimer: ReturnType<typeof setInterval> | null = null;
function stopClockIfIdle(): void {
  if (boards.some((b) => b.activeRecordingId) || recordingBuffers.size > 0) return;
  if (clockTimer !== null) {
    clearInterval(clockTimer);
    clockTimer = null;
  }
}

export function activeRecordingForBoard(boardId: string): RecordingMeta | null {
  const board = findBoard(boardId);
  return board?.activeRecordingId ? findRecordingMeta(board.activeRecordingId) ?? null : null;
}

export async function startRecording(boardId?: string): Promise<boolean> {
  const board = findBoard(boardId ?? selectedBoardId.value);
  if (!board) return false;
  const runtime = findRuntime(board.id);
  if (!runtime || board.state !== 'acquiring' || !runtime.activeSession || board.single) {
    toast('warn', t('record.needAcq'));
    return false;
  }
  if (board.activeRecordingId) {
    toast('warn', t('error.recordingActive'));
    return false;
  }
  const info = board.info;
  const active = runtime.activeSession;
  if (!info || !active) return false;
  // Recording freezes the active session snapshot. Never start when the current config differs (pending swap/raw)
  // or the binding/sample archive is no longer valid; surface the reason before creating any recording metadata.
  const activeMapErr = mappingStartError(board);
  if (activeMapErr) {
    const msg = t('error.recordingBlocked', { reason: t(activeMapErr.key as Parameters<typeof t>[0], activeMapErr.params) });
    toast('error', msg, 6600);
    log('error', board.label + ': ' + msg);
    return false;
  }
  const activeMismatch = sessionConfigMismatch(board);
  if (activeMismatch) {
    const msg = t('error.recordingBlocked', { reason: activeMismatch });
    toast('error', msg, 6600);
    log('error', board.label + ': ' + msg);
    return false;
  }
  const metaId = 'rec_' + timestampForFile() + '_' + randomHex(3);
  const mapping = active.mapping ? (deepClone(active.mapping) as FrozenMapping) : null;
  const sensorShort = mapping ? String((mapping as { shortCode?: string }).shortCode ?? '') : '';
  const sensorLabel = mapping ? sensorShort || mapping.sensorName : t('sidebar.unbound');
  const boardSnap: BoardSnapshot = boardSnapshotFromRuntime(board);
  const sessionSnap: SessionSnapshot = {
    sid: active.sid,
    mode: active.mode,
    direction: active.direction === DIR_REV ? 'REV' : 'FWD',
    requestedMhz: active.requestedMhz,
    ackMhz: active.ackMhz,
    startedUtc: isoFromEpochUs(active.startedEpochUs),
    startedEpochUs: active.startedEpochUs,
    single: false
  };
  const defaultCols = 5 + (mapping ? mapping.sensorRows * mapping.sensorCols : info.rows * info.cols);
  const meta: RecordingMeta = {
    id: metaId,
    blobId: metaId,
    format: 'arrayreader.web.recording/1',
    status: 'recording',
    origin: 'web',
    name: board.label + ' · ' + sensorLabel,
    notes: '',
    createdAt: new Date().toISOString(),
    sourceKind: board.sourceKind,
    simulated: board.sourceKind === 'sim',
    board: boardSnap,
    session: sessionSnap,
    mapping,
    tempSources: info.tempSources.map((d) => ({ sourceId: d.sourceId, kind: d.kind, periodMs: d.periodMs })),
    frameCount: 0,
    droppedFrames: 0,
    durationSeconds: 0,
    firstHostRelUs: 0,
    lastHostRelUs: 0,
    firstHostEpochUs: 0,
    lastHostEpochUs: 0,
    startDeviceUsRaw: 0,
    lastDeviceUsRaw: 0,
    estimatedBytes: 0,
    defaultColumns: defaultCols,
    dataLength: info.dataLen,
    firstFrameIndex: undefined,
    lastFrameIndex: undefined
  };
  try {
    await putRecordingMeta(plain(meta));
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('record.saveFailed', { reason: msg }));
    log('error', t('record.saveFailed', { reason: msg }));
    return false;
  }
  recordings.unshift(meta);
  // Use the reactive proxy retained by the recordings array so live counters (frames, duration, size) update the UI.
  // 保留数组中的响应式代理，录制中的帧数/时长/大小才能实时刷新界面。
  const liveMeta = recordings[0] ?? meta;
  const buf: RecordingBuffer = {
    id: metaId,
    blobId: metaId,
    boardId: board.id,
    meta: liveMeta,
    pendingFrames: [],
    pendingTemps: [],
    flushTimer: null,
    flushing: null,
    flushAgain: false,
    originRelUs: null,
    lastRuntimeFrameIndex: null,
    recordingFrameCount: 0,
    startedMonoMs: performance.now(),
    error: null,
    stopping: false
  };
  recordingBuffers.set(metaId, buf);
  board.activeRecordingId = metaId;
  board.lastRecordingDraftId = null;
  recordingClockStart();
  log('info', board.label + ' · ' + t('record.started') + ' · ' + meta.name + ' · ' + meta.defaultColumns + ' 列');
  toast('ok', t('record.started'), 2800);
  // Browser storage is not the target disk; surface low quota early.
  void getStorageEstimate().then((est) => {
    if (est && est.quota && est.usage !== undefined) {
      if (est.quota - est.usage < 60 * 1024 * 1024 || est.usage / est.quota > 0.85) {
        const used = Math.round(est.usage / 1024 / 1024) + ' MiB';
        const quota = Math.round(est.quota / 1024 / 1024) + ' MiB';
        toast('warn', t('record.capacityWarn', { used, quota }), 6500);
        log('warn', t('record.capacityWarn', { used, quota }));
      }
    }
  });
  return true;
}

export async function stopRecording(boardId?: string, options: { silent?: boolean; reason?: string } = {}): Promise<RecordingMeta | null> {
  const board = findBoard(boardId ?? selectedBoardId.value);
  if (!board) return null;
  const recId = board.activeRecordingId;
  if (!recId) return null;
  const buf = recordingBuffers.get(recId);
  const meta = findRecordingMeta(recId);
  if (!buf || !meta) {
    board.activeRecordingId = null;
    return null;
  }
  buf.stopping = true;
  if (buf.flushTimer !== null) {
    clearTimeout(buf.flushTimer);
    buf.flushTimer = null;
  }
  await flushRecordingBuffer(buf, true);
  if (buf.flushTimer !== null) {
    clearTimeout(buf.flushTimer);
    buf.flushTimer = null;
  }
  if (!buf.error) {
    await flushRecordingBuffer(buf, true);
  }
  meta.status = 'draft';
  meta.endedAt = new Date().toISOString();
  meta.frameCount = buf.recordingFrameCount;
  meta.estimatedBytes = meta.frameCount * (meta.dataLength + 16 + 2 + 112);
  try {
    await putRecordingMeta(plain(meta));
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('record.saveFailed', { reason: msg }), 7000);
    log('error', t('record.saveFailed', { reason: msg }));
  }
  recordingBuffers.delete(recId);
  board.activeRecordingId = null;
  board.lastRecordingDraftId = recId;
  stopClockIfIdle();
  syncBoard(board);
  log('info', board.label + ' · ' + t('record.stopped') + ' · ' + meta.frameCount + ' 帧 · ' + meta.durationSeconds.toFixed(2) + ' s · ' + meta.defaultColumns + ' 列');
  if (!options.silent) {
    recordStopDialog.open = true;
    recordStopDialog.draftId = recId;
    recordStopDialog.boardId = board.id;
  }
  return meta;
}

function timestampForFile(date?: Date): string {
  const d = date ?? new Date();
  const p = (n: number) => String(n).padStart(2, '0');
  return d.getFullYear() + p(d.getMonth() + 1) + p(d.getDate()) + '_' + p(d.getHours()) + p(d.getMinutes()) + p(d.getSeconds());
}

function handleSessionLost(board: BoardState, error: RuntimeErrorInfo): void {
  if (board.activeRecordingId) {
    void stopRecording(board.id, { silent: true, reason: 'session_lost' });
  }
  syncBoard(board);
  const msg = errorTextOf(error);
  toast('error', msg, 7000);
  log('error', board.label + ': ' + msg + (error.detail ? ' (' + error.detail + ')' : ''));
  lostDialog.open = true;
  lostDialog.boardId = board.id;
  lostDialog.label = board.label;
  lostDialog.errorKey = error.key;
  lostDialog.errorParams = error.params ?? {};
  lostDialog.detail = (error.detail ?? '') + (error.code ? ' · ' + error.code : '');
}

// ---------------------------------------------------------------------------
// Recording dialogs and management
// ---------------------------------------------------------------------------
export function closeRecordStopDialog(): void {
  recordStopDialog.open = false;
}

export function openRecordStopSave(): void {
  const meta = findRecordingMeta(recordStopDialog.draftId);
  if (!meta) return;
  saveRecordDialog.open = true;
  saveRecordDialog.draftId = meta.id;
  saveRecordDialog.name = meta.name;
  saveRecordDialog.notes = meta.notes ?? '';
  recordStopDialog.open = false;
}

export function openRecordStopDiscard(): void {
  discardDialog.open = true;
  discardDialog.draftId = recordStopDialog.draftId;
  discardDialog.isSavedRecord = false;
  recordStopDialog.open = false;
}

export function openRecordStopExport(): void {
  const draftId = recordStopDialog.draftId;
  recordStopDialog.open = false;
  requestCsvExport({ mode: 'recording', recordingId: draftId });
}

export async function confirmSaveRecord(name: string, notes: string): Promise<boolean> {
  const meta = findRecordingMeta(saveRecordDialog.draftId);
  if (!meta) return false;
  const cleanName = name.trim() || meta.name;
  meta.name = cleanName;
  meta.notes = notes.trim();
  meta.status = 'saved';
  meta.savedAt = new Date().toISOString();
  try {
    await putRecordingMeta(plain(meta));
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('record.saveFailed', { reason: msg }));
    log('error', t('record.saveFailed', { reason: msg }));
    return false;
  }
  saveRecordDialog.open = false;
  recordStopDialog.open = false;
  log('info', t('record.saved') + ': ' + meta.name + ' · ' + meta.frameCount + ' 帧 · ' + meta.defaultColumns + ' 列');
  toast('ok', t('record.savedToast', { name: meta.name }), 3600);
  return true;
}

export function openDiscardDraft(draftId: string): void {
  discardDialog.open = true;
  discardDialog.draftId = draftId;
  discardDialog.isSavedRecord = false;
}

export function openDeleteSavedRecord(draftId: string): void {
  discardDialog.open = true;
  discardDialog.draftId = draftId;
  discardDialog.isSavedRecord = true;
}

export async function confirmDiscardOrDelete(): Promise<void> {
  const id = discardDialog.draftId;
  const isSaved = discardDialog.isSavedRecord;
  discardDialog.open = false;
  const meta = findRecordingMeta(id);
  if (!meta) return;
  if (recordingBuffers.has(id) || boards.some((b) => b.activeRecordingId === id)) {
    toast('warn', t('error.recordingActive'));
    return;
  }
  try {
    await deleteRecordingCompletely(id);
  } catch (error) {
    toast('error', isSaved ? t('record.saveFailed', { reason: error instanceof Error ? error.message : String(error) }) : t('record.discardFailed', { reason: error instanceof Error ? error.message : String(error) }));
    return;
  }
  const idx = recordings.findIndex((r) => r.id === id);
  if (idx >= 0) recordings.splice(idx, 1);
  if (replay.active && replay.meta?.id === id) exitReplay();
  for (const b of boards) {
    if (b.lastRecordingDraftId === id) b.lastRecordingDraftId = null;
  }
  log('info', (isSaved ? t('records.delete') : t('record.discard')) + ': ' + meta.name);
  toast('info', isSaved ? t('records.delete') + ': ' + meta.name : t('record.discard') + ': ' + meta.name, 2600);
}

export async function deleteSavedRecord(id: string): Promise<void> {
  openDeleteSavedRecord(id);
}

export async function discardDraft(id: string): Promise<void> {
  openDiscardDraft(id);
}

export function openSaveDraftDialog(draftId: string): void {
  const meta = findRecordingMeta(draftId);
  if (!meta) return;
  saveRecordDialog.open = true;
  saveRecordDialog.draftId = meta.id;
  saveRecordDialog.name = meta.name;
  saveRecordDialog.notes = meta.notes ?? '';
  recordStopDialog.open = false;
}

export function closeSaveRecordDialog(): void {
  saveRecordDialog.open = false;
}

export function closeDiscardDialog(): void {
  discardDialog.open = false;
}

export async function exportRecordingArchive(id: string): Promise<boolean> {
  const meta = findRecordingMeta(id);
  if (!meta) return false;
  if (meta.status === 'recording') {
    toast('warn', t('csv.needStoppedDraft'));
    return false;
  }
  try {
    let frames: StoredFrame[];
    let temps: TempEventRecord[];
    if (replay.active && replay.meta?.id === id) {
      frames = replay.frames;
      temps = replay.temps;
    } else {
      frames = await getRecordingFrames(meta.blobId);
      temps = await getRecordingTemps(meta.blobId);
    }
    const zip = exportWebRecordingZip(meta, frames, temps);
    const base = sanitizeExportName(meta.name).replace(/\.csv$/i, '');
    const fileName = 'ArrayReader_recording_' + base + '_' + timestampForFile() + '.zip';
    triggerBlobDownload(new Blob([zip as BlobPart], { type: 'application/zip' }), fileName);
    log('info', t('records.archiveDownloaded', { name: fileName }));
    toast('ok', t('records.archiveDownloaded', { name: fileName }), 4200);
    return true;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('records.archiveFailed', { reason: msg }));
    log('error', t('records.archiveFailed', { reason: msg }));
    return false;
  }
}

// ---------------------------------------------------------------------------
// Replay
// ---------------------------------------------------------------------------
let replayTimer: ReturnType<typeof setTimeout> | null = null;
let replayLastTick = 0;
let replayStartFrameIndex = 0;

function stopReplayTimer(): void {
  if (replayTimer !== null) {
    clearTimeout(replayTimer);
    replayTimer = null;
  }
  replay.playing = false;
}

function replayTick(): void {
  if (!replay.playing || !replay.active) return;
  const now = performance.now();
  const dt = Math.min(500, now - replayLastTick);
  replayLastTick = now;
  replay.timeUs += dt * 1000 * replay.speed;
  const frames = replay.frames;
  if (frames.length === 0) {
    stopReplayTimer();
    return;
  }
  const base = frames[0]!.hostRelUs;
  const last = frames[frames.length - 1]!.hostRelUs;
  const target = base + replay.timeUs;
  if (target >= last) {
    replay.index = frames.length - 1;
    replay.timeUs = Math.max(0, last - base);
    stopReplayTimer();
    return;
  }
  // Frames are ordered by original index; advance to the latest frame at or before target.
  while (replay.index < frames.length - 1 && frames[replay.index + 1]!.hostRelUs <= target) replay.index++;
  while (replay.index > 0 && frames[replay.index]!.hostRelUs > target) replay.index--;
  replayTimer = setTimeout(replayTick, 40);
}

export function toggleReplayPlay(): void {
  if (!replay.active || replay.frames.length <= 1) return;
  if (replay.playing) {
    stopReplayTimer();
    return;
  }
  const frames = replay.frames;
  if (replay.index >= frames.length - 1) {
    replay.index = 0;
    replay.timeUs = 0;
  }
  replay.playing = true;
  replayLastTick = performance.now();
  replayTimer = setTimeout(replayTick, 40);
}

export function seekReplayFrame(index: number): void {
  if (!replay.active || replay.frames.length === 0) return;
  const clamped = Math.max(0, Math.min(replay.frames.length - 1, Math.trunc(index)));
  replay.index = clamped;
  replay.timeUs = Math.max(0, replay.frames[clamped]!.hostRelUs - replay.frames[0]!.hostRelUs);
  if (replay.playing) replayLastTick = performance.now();
}

export function stepReplay(delta: number): void {
  stopReplayTimer();
  seekReplayFrame(replay.index + delta);
}

export function setReplaySpeed(speed: number): void {
  replay.speed = Math.max(0.25, Math.min(8, Number(speed) || 1));
}

export function openReplayTarget(): void {
  if (!replay.active) return;
  targetMode.value = 'replay';
  openPage('heatmap');
}

export async function openRecording(id: string, options: { openHeatmap?: boolean } = {}): Promise<boolean> {
  let meta = findRecordingMeta(id);
  if (!meta) {
    meta = await getRecordingMeta(id);
    if (!meta) {
      toast('error', t('records.unsupportedArchive', { reason: 'not found' }));
      return false;
    }
    recordings.push(meta);
  }
  if (meta.frameCount === 0 && meta.status !== 'recording') {
    toast('warn', t('csv.zeroFrames'));
    return false;
  }
  stopReplayTimer();
  replay.loading = true;
  replay.error = '';
  try {
    let frames: StoredFrame[];
    let temps: TempEventRecord[];
    if (replay.active && replay.demo && replay.meta?.id === id) {
      frames = replay.frames;
      temps = replay.temps;
    } else {
      frames = await getRecordingFrames(meta.blobId);
      temps = await getRecordingTemps(meta.blobId);
    }
    if (frames.length === 0) {
      replay.loading = false;
      toast('warn', t('csv.zeroFrames'));
      return false;
    }
    frames.sort((a, b) => a.index - b.index);
    replay.active = true;
    replay.demo = false;
    replay.meta = meta;
    replay.frames = frames;
    replay.temps = temps;
    replay.index = 0;
    replay.timeUs = 0;
    replay.playing = false;
    replay.loading = false;
    targetMode.value = 'replay';
    replayStartFrameIndex = frames[0]!.index;
    if (options.openHeatmap !== false) openPage('heatmap');
    log('info', 'record.replay: ' + meta.name + ' · ' + frames.length + ' 帧 · ' + meta.defaultColumns + ' 列 · ' + (meta.readOnly ? '只读' : meta.status));
    return true;
  } catch (error) {
    replay.loading = false;
    const msg = error instanceof Error ? error.message : String(error);
    replay.error = msg;
    toast('error', t('records.unsupportedArchive', { reason: msg }));
    log('error', t('records.unsupportedArchive', { reason: msg }));
    return false;
  }
}

export function exitReplay(): void {
  stopReplayTimer();
  const wasDemo = replay.demo;
  replay.active = false;
  replay.demo = false;
  replay.meta = null;
  replay.frames = [];
  replay.temps = [];
  replay.index = 0;
  replay.timeUs = 0;
  replay.error = '';
  targetMode.value = selectedBoardId.value || boards[0] ? 'board' : 'board';
  if (!selectedBoardId.value && boards[0]) selectedBoardId.value = boards[0].id;
  log('info', t('timeline.exitReplay') + (wasDemo ? ' (demo)' : ''));
}

export async function openReadOnlyDemo(): Promise<void> {
  const sample = BUILTIN_SENSORS.find((s) => s.device.array_rows === 9 && s.device.array_cols === 9 && s.device.combos.length > 0);
  if (!sample) return;
  const built = buildBindingFromSensor(sample, 12, 12);
  if (!built.ok || !built.binding) return;
  const mapping = built.binding as FrozenMapping;
  const now = Date.now();
  const frameCount = 24;
  const frames: StoredFrame[] = [];
  const baseRel = 10000;
  for (let i = 0; i < frameCount; i++) {
    const phaseIndex = (i * 8100) / 2000;
    const ohms = synthOhms(12, 12, phaseIndex);
    const codes = new Uint16Array(ohms.length);
    for (let j = 0; j < ohms.length; j++) codes[j] = encodeResistanceForDemo(ohms[j]!);
    frames.push({
      index: i,
      seq: i,
      deviceUsRaw: i * 8100,
      hostRelUs: baseRel + i * 8100,
      hostEpochUs: (now + i * 8) * 1000,
      codes
    });
  }
  const boardSnap: BoardSnapshot = {
    key: 'demo:readonly',
    label: '只读示例 · L1 V1-mini 模拟',
    model: MODEL_L1,
    modelLabel: 'L1 V1-mini',
    rows: 12,
    cols: 12,
    mapId: 1,
    protocolMinor: 1,
    sourceKind: 'replay',
    simulated: true,
    role: 1,
    firmwareVersion: '1.2.0',
    hardwareVersion: 'V1-mini',
    boot: 123
  };
  const session: SessionSnapshot = {
    sid: 9,
    mode: MODE_P2,
    direction: 'FWD',
    requestedMhz: 123456,
    ackMhz: 123456,
    startedUtc: new Date(now).toISOString(),
    startedEpochUs: now * 1000,
    single: false
  };
  const meta: RecordingMeta = {
    id: 'demo_readonly',
    blobId: 'demo_readonly',
    format: 'arrayreader.web.recording/1',
    status: 'saved',
    origin: 'web',
    readOnly: true,
    name: '只读示例 · 9×9 样片 · L1 V1-mini（模拟）',
    notes: 'Read-only tutorial/demo replay. Not a formal recording; no serial port and no browser library writes.',
    createdAt: new Date(now).toISOString(),
    endedAt: new Date(now + 200).toISOString(),
    savedAt: new Date(now).toISOString(),
    sourceKind: 'replay',
    simulated: true,
    board: boardSnap,
    session,
    mapping,
    tempSources: [{ sourceId: 1, kind: 1, periodMs: 1000 }],
    frameCount,
    droppedFrames: 0,
    durationSeconds: (frames[frameCount - 1]!.hostRelUs - frames[0]!.hostRelUs) / 1e6,
    firstHostRelUs: frames[0]!.hostRelUs,
    lastHostRelUs: frames[frameCount - 1]!.hostRelUs,
    firstHostEpochUs: frames[0]!.hostEpochUs,
    lastHostEpochUs: frames[frameCount - 1]!.hostEpochUs,
    startDeviceUsRaw: 0,
    lastDeviceUsRaw: frames[frameCount - 1]!.deviceUsRaw,
    estimatedBytes: frameCount * (288 + 130),
    defaultColumns: 5 + 81,
    dataLength: 288,
    firstFrameIndex: 0,
    lastFrameIndex: frameCount - 1
  };
  stopReplayTimer();
  replay.active = true;
  replay.demo = true;
  replay.meta = meta;
  replay.frames = frames;
  replay.temps = [];
  replay.index = 0;
  replay.timeUs = 0;
  replay.playing = false;
  replay.loading = false;
  replay.error = '';
  targetMode.value = 'replay';
  replayStartFrameIndex = 0;
  openPage('heatmap');
  log('info', t('tutorial.demoOpened'));
  toast('info', t('tutorial.demoOpened'), 3400);
}

function encodeResistanceForDemo(ohms: number): number {
  // Same R16 nearest-code encoding table used by protocol core.
  // 与协议核心共享 R16 编码逻辑。
  if (!Number.isFinite(ohms) || ohms < 0) return 0xffff;
  const segs: Array<[number, number, number]> = [[0, 0, 0.125], [32000, 4000, 1], [53000, 25000, 25], [56000, 100000, 250], [59600, 1000000, 2500], [63200, 10000000, 50000]];
  for (let i = segs.length - 1; i >= 0; i--) {
    const [base, start, step] = segs[i]!;
    if (ohms >= start) return base + Math.floor((ohms - start) / step + 0.5);
  }
  return 0xffff;
}

// ---------------------------------------------------------------------------
// CSV export requests and sources
// ---------------------------------------------------------------------------
export function requestCsvExport(options: { mode?: 'current' | 'recording'; recordingId?: string; target?: 'board' | 'replay'; auto?: boolean } = {}): void {
  const mode = options.mode ?? (options.recordingId ? 'recording' : 'current');
  csvRequest.mode = mode;
  csvRequest.recordingId = options.recordingId ?? '';
  csvRequest.target = options.target ?? (targetMode.value === 'replay' && replay.active ? 'replay' : 'board');
  csvRequest.auto = options.auto ?? false;
  csvRequest.seq++;
  openPage('export');
}

export interface CurrentCsvBuildResult {
  source: CsvSource;
  content: 'frame';
  defaultName: string;
  label: string;
  meta: { simulated: boolean; target: string; recordedAt: string; frameIndex: number; columns: number; mapping: FrozenMapping | null; boardRows: number; boardCols: number; sensorRows: number | null; sensorCols: number | null };
}

/** Deep-copy the currently displayed frame and freeze it into a CSV source. Called once when entering current-frame mode. */
export function buildCurrentCsvSourceForTarget(options: { target?: 'board' | 'replay'; boardId?: string } = {}): CurrentCsvBuildResult {
  const target = options.target ?? ((targetMode.value === 'replay' && replay.active) ? 'replay' : 'board');
  if (target === 'replay') {
    if (!replay.active || !replay.meta || !currentReplayFrame.value) throw new Error(t('csv.noFrame'));
    const meta = replay.meta;
    const frame = currentReplayFrame.value;
    const direction = meta.session.direction === 'REV' ? 'REV' : 'FWD';
    const source = buildCurrentFrameCsvSource({
      codes: frame.codes,
      frameIndex: frame.index,
      seq: frame.seq,
      deviceUs: frame.deviceUsRaw,
      hostRelUs: frame.hostRelUs,
      hostEpochUs: frame.hostEpochUs,
      board: meta.board,
      session: meta.session,
      mapping: meta.mapping,
      name: meta.name,
      recordId: meta.id,
      sourceKindLabel: meta.readOnly ? 'readonly_demo' : 'historical_replay',
      direction,
      capturedUtc: new Date().toISOString()
    });
    const content = 'frame';
    return {
      source,
      content,
      defaultName: csvNameFor({
        base: 'ArrayReader',
        boardShort: meta.simulated ? (meta.board.model === MODEL_L1 ? 'SIM-L1' : 'SIM32') : (meta.board.model === MODEL_L1 ? 'L1' : 'DEV'),
        sensorShort: meta.mapping ? (meta.mapping as { shortCode?: string }).shortCode ?? '' : '',
        rows: meta.board.rows,
        cols: meta.board.cols,
        outRows: meta.mapping?.sensorRows ?? meta.board.rows,
        outCols: meta.mapping?.sensorCols ?? meta.board.cols,
        startedUtc: meta.session.startedUtc,
        content: 'frame',
        sim: meta.simulated
      }),
      label: meta.name,
      meta: { simulated: meta.simulated, target: meta.name, recordedAt: meta.createdAt, frameIndex: frame.index, columns: 5 + (meta.mapping ? meta.mapping.sensorRows * meta.mapping.sensorCols : meta.board.rows * meta.board.cols), mapping: meta.mapping, boardRows: meta.board.rows, boardCols: meta.board.cols, sensorRows: meta.mapping?.sensorRows ?? null, sensorCols: meta.mapping?.sensorCols ?? null }
    };
  }
  const board = findBoard(options.boardId ?? selectedBoardId.value) ?? activeBoard.value;
  if (!board || !board.info) throw new Error(t('csv.noFrame'));
  const frame = board.displayFrame ?? board.latestFrame;
  if (!frame) throw new Error(t('csv.noFrame'));
  const runtime = findRuntime(board.id);
  const session = runtime?.activeSession ?? runtime?.lastSession ?? board.session ?? board.lastSession;
  const mapping = getDisplayMapping(board);
  // Current-frame export must match the current binding/config exactly. A stale last-session frame (e.g. after a pending
  // swap or explicit raw mode) is blocked with an explicit explanation; old records remain exportable from Records.
  const currentBinding = board.binding ?? null;
  if (!mapping && !currentBinding) {
    if (!board.rawMode) throw new Error(t('csv.currentSetupRequired'));
  } else if (!mapping || !currentBinding || !sameMappingConfig(mapping, currentBinding)) {
    throw new Error(t('csv.staleCurrentFrame', {
      display: configDescriptor(mapping, board.info.rows, board.info.cols),
      current: configDescriptor(currentBinding, board.info.rows, board.info.cols)
    }));
  }
  const snapshot = boardSnapshotFromRuntime(board);
  const sessionSnap = sessionSnapshotFromRuntime(board, session);
  const nsnapshot = sessionSnap ?? {
    sid: 0, mode: board.mode, direction: drawingDir(board.direction), requestedMhz: 0, ackMhz: 0,
    startedUtc: new Date().toISOString(), startedEpochUs: Date.now() * 1000, single: false
  };
  const source = buildCurrentFrameCsvSource({
    codes: frame.codes,
    frameIndex: frame.index,
    seq: frame.seq,
    deviceUs: frame.deviceUsRaw,
    hostRelUs: frame.hostRelUs,
    hostEpochUs: frame.hostEpochUs,
    board: snapshot,
    session: nsnapshot,
    mapping,
    name: board.label,
    recordId: board.id,
    sourceKindLabel: board.sourceKind === 'sim' ? 'simulated_current_frame' : 'device_current_frame',
    direction: nsnapshot.direction,
    capturedUtc: new Date().toISOString()
  });
  const columns = 5 + (mapping ? mapping.sensorRows * mapping.sensorCols : board.info.rows * board.info.cols);
  return {
    source,
    content: 'frame',
    defaultName: csvNameFor({
      base: 'ArrayReader', boardShort: board.shortLabel,
      sensorShort: mapping ? String((mapping as { shortCode?: string }).shortCode ?? '') : '',
      rows: board.info.rows, cols: board.info.cols,
      outRows: mapping?.sensorRows ?? board.info.rows, outCols: mapping?.sensorCols ?? board.info.cols,
      startedUtc: session?.startedEpochUs ? isoFromEpochUs(session.startedEpochUs) : new Date().toISOString(),
      content: 'frame', sim: board.sourceKind === 'sim'
    }),
    label: board.label,
    meta: {
      simulated: board.sourceKind === 'sim', target: board.label,
      recordedAt: session?.startedEpochUs ? isoFromEpochUs(session.startedEpochUs) : new Date().toISOString(),
      frameIndex: frame.index, columns, mapping, boardRows: board.info.rows, boardCols: board.info.cols,
      sensorRows: mapping?.sensorRows ?? null, sensorCols: mapping?.sensorCols ?? null
    }
  };
}

function drawingDir(dir: number): 'FWD' | 'REV' {
  return dir === DIR_REV ? 'REV' : 'FWD';
}

export interface RecordingCsvBuildResult {
  source: CsvSource;
  meta: RecordingMeta;
  frames: StoredFrame[];
  temps: TempEventRecord[];
  defaultName: string;
  columns: number;
}

export async function buildCsvSourceForRecording(recordingId: string): Promise<RecordingCsvBuildResult> {
  const perfStart = typeof performance !== 'undefined' ? performance.now() : Date.now();
  const meta = findRecordingMeta(recordingId);
  if (!meta) throw new Error(t('csv.noSource'));
  if (meta.status === 'recording') throw new Error(t('csv.needStoppedDraft'));
  let frames: StoredFrame[];
  let temps: TempEventRecord[];
  let loadMs = 0;
  let sortMs = 0;
  if (replay.active && replay.meta?.id === recordingId) {
    frames = replay.frames;
    temps = replay.temps;
  } else {
    const tLoad = typeof performance !== 'undefined' ? performance.now() : Date.now();
    frames = await getRecordingFrames(meta.blobId);
    temps = await getRecordingTemps(meta.blobId);
    loadMs = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - tLoad;
  }
  const tSort = typeof performance !== 'undefined' ? performance.now() : Date.now();
  frames.sort((a, b) => a.index - b.index);
  sortMs = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - tSort;
  if (frames.length === 0) throw new Error(t('csv.zeroFrames'));
  const tBuild = typeof performance !== 'undefined' ? performance.now() : Date.now();
  const source = buildWebRecordingCsvSource(meta, frames, temps);
  const buildMs = (typeof performance !== 'undefined' ? performance.now() : Date.now()) - tBuild;
  csvSourcePerf.recordingId = recordingId;
  csvSourcePerf.frameCount = frames.length;
  csvSourcePerf.loadFramesMs = Math.round(loadMs);
  csvSourcePerf.sortMs = Math.round(sortMs);
  csvSourcePerf.buildArchiveMs = Math.round(buildMs);
  csvSourcePerf.totalMs = Math.round((typeof performance !== 'undefined' ? performance.now() : Date.now()) - perfStart);
  csvSourcePerf.at = new Date().toISOString();
  const outRows = meta.mapping?.sensorRows ?? meta.board.rows;
  const outCols = meta.mapping?.sensorCols ?? meta.board.cols;
  const shortCode = meta.mapping ? String((meta.mapping as { shortCode?: string }).shortCode ?? '') : '';
  return {
    source,
    meta,
    frames,
    temps,
    defaultName: csvNameFor({
      base: 'ArrayReader',
      boardShort: meta.simulated ? (meta.board.model === MODEL_L1 ? 'SIM-L1' : meta.board.model === MODEL_SIM ? 'SIM32' : 'SIM') : (meta.board.model === MODEL_L1 ? 'L1' : 'DEV'),
      sensorShort: shortCode,
      rows: meta.board.rows, cols: meta.board.cols,
      outRows, outCols,
      startedUtc: meta.session.startedUtc || meta.createdAt,
      content: 'full_array',
      sim: meta.simulated
    }),
    columns: 5 + outRows * outCols
  };
}

export function csvNameFor(args: { base: string; boardShort: string; sensorShort: string; rows: number; cols: number; outRows: number; outCols: number; startedUtc: string; content: string; sim: boolean }): string {
  const sanitize = (s: string) => s.replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_').replace(/\s+/g, '_').replace(/[. ]+$/g, '').replace(/^_+|_+$/g, '');
  const stampDate = new Date(args.startedUtc);
  const stamp = Number.isNaN(stampDate.getTime()) ? timestampForFile() : timestampForFile(stampDate);
  const parts = [sanitize(args.base || 'ArrayReader')];
  if (args.boardShort) parts.push(sanitize(args.sim ? args.boardShort : args.boardShort).toUpperCase());
  if (args.sensorShort) parts.push(sanitize(args.sensorShort));
  if (args.rows > 0 && args.cols > 0) {
    parts.push(args.outRows !== args.rows || args.outCols !== args.cols ? args.rows + 'x' + args.cols + 'to' + args.outRows + 'x' + args.outCols : args.outRows + 'x' + args.outCols);
  }
  parts.push(stamp);
  parts.push(sanitize(args.content === 'temperature' ? 'temperature' : args.content === 'frame' ? 'frame' : 'ohm'));
  let name = parts.join('_');
  if (!/\.csv$/i.test(name)) name += '.csv';
  try {
    return sanitizeExportName(name);
  } catch {
    return 'ArrayReader_export.csv';
  }
}

export function defaultCsvNameForSource(source: CsvSource, content: string, coordinateSpace: string, meta?: { sensorShort?: string }): string {
  let outRows = source.rows;
  let outCols = source.cols;
  try {
    const resolved = resolveExportMapping(source, coordinateSpace);
    outRows = resolved.output_rows;
    outCols = resolved.output_cols;
  } catch {
    // keep raw dimensions
  }
  const board = source.board as Record<string, unknown>;
  const model = Number(board['model'] ?? 0);
  const simulated = source.sim;
  const boardShort = simulated ? (model === MODEL_L1 ? 'SIM-L1' : model === MODEL_SIM ? 'SIM32' : 'SIM') : (model === MODEL_L1 ? 'L1' : 'DEV');
  return csvNameFor({
    base: 'ArrayReader', boardShort, sensorShort: meta?.sensorShort ?? '', rows: source.rows, cols: source.cols,
    outRows, outCols, startedUtc: source.startedUtc ?? source.createdUtc ?? new Date().toISOString(),
    content, sim: simulated
  });
}

export function beginExportTask(): void {
  exportTask.active = true;
  exportTask.phase = 'planning';
  exportTask.framesDone = 0;
  exportTask.framesTotal = 0;
  exportTask.dataRowsDone = 0;
  exportTask.dataRowsTotal = 0;
  exportTask.bytesWritten = 0;
  exportTask.bytesEstimated = null;
  exportTask.volumesDone = 0;
  exportTask.currentVolume = 0;
  exportTask.volumesEstimate = null;
  exportTask.currentFile = '';
  exportTask.elapsedMs = 0;
  exportTask.message = '';
  exportTask.cancelled = false;
  exportTask.failed = false;
  exportTask.lastResult = null;
  exportTask.perf = null;
}

export function updateExportTask(progress: {
  phase?: string; framesDone?: number; framesTotal?: number; dataRowsDone?: number; dataRowsTotal?: number;
  bytesWritten?: number; bytesEstimated?: number | null; volumesDone?: number; currentVolume?: number;
  volumesEstimate?: number | null; currentFile?: string; elapsedMs?: number; message?: string;
}): void {
  if (progress.phase !== undefined) exportTask.phase = progress.phase;
  if (progress.framesDone !== undefined) exportTask.framesDone = progress.framesDone;
  if (progress.framesTotal !== undefined) exportTask.framesTotal = progress.framesTotal;
  if (progress.dataRowsDone !== undefined) exportTask.dataRowsDone = progress.dataRowsDone;
  if (progress.dataRowsTotal !== undefined) exportTask.dataRowsTotal = progress.dataRowsTotal;
  if (progress.bytesWritten !== undefined) exportTask.bytesWritten = progress.bytesWritten;
  if (progress.bytesEstimated !== undefined) exportTask.bytesEstimated = progress.bytesEstimated;
  if (progress.volumesDone !== undefined) exportTask.volumesDone = progress.volumesDone;
  if (progress.currentVolume !== undefined) exportTask.currentVolume = progress.currentVolume;
  if (progress.volumesEstimate !== undefined) exportTask.volumesEstimate = progress.volumesEstimate;
  if (progress.currentFile !== undefined) exportTask.currentFile = progress.currentFile;
  if (progress.elapsedMs !== undefined) exportTask.elapsedMs = progress.elapsedMs;
  if (progress.message !== undefined) exportTask.message = progress.message;
}

export function finishExportTask(result: { ok: boolean; status?: string; code?: string; cancelled?: boolean; error?: string; perf?: Record<string, number | null> | null }): void {
  exportTask.active = false;
  exportTask.perf = result.perf ?? null;
  exportTask.phase = result.ok ? 'done' : result.cancelled || result.code === 'cancelled' ? 'cancelled' : 'failed';
  exportTask.cancelled = Boolean(result.cancelled || result.code === 'cancelled');
  exportTask.failed = !result.ok && !exportTask.cancelled;
  exportTask.message = result.error ?? result.code ?? result.status ?? '';
  exportTask.lastResult = result as Record<string, unknown>;
}

export function cancelExportTask(): void {
  if (!exportTask.active) return;
  exportTask.cancelled = true;
  exportTask.message = t('csv.cancelling');
  if (activeExportCancel) activeExportCancel();
}
let activeExportCancel: (() => void) | null = null;
export function setExportCancelHandler(fn: (() => void) | null): void {
  activeExportCancel = fn;
}

// ---------------------------------------------------------------------------
// Sensors and wiring presets
// ---------------------------------------------------------------------------
export function toggleFixedInstall(boardId: string): boolean {
  const board = findBoard(boardId);
  const runtime = findRuntime(boardId);
  if (!board || !runtime || !board.info) return false;
  const key = boardStorageKey(board);
  if (board.fixedInstall) {
    if (!key) {
      board.fixedInstall = false;
      return false;
    }
    const prev = fixedBindings[key];
    if (prev) delete fixedBindings[key];
    if (!persistFixedStore()) {
      if (prev) fixedBindings[key] = prev;
      fixedStoreState.writeError = true;
      fixedStoreState.writeErrorKey = 'fixed.storageWriteFailed';
      toast('error', t('fixed.storageRemoveFailed'), 6800);
      log('error', board.label + ': ' + t('fixed.storageRemoveFailed'));
      return true;
    }
    if (key in legacyFixedRecords) removeLegacyFixedRecord(key);
    board.fixedInstall = false;
    log('info', t('sidebar.fixed') + ' · OFF · ' + board.label);
    toast('info', t('sidebar.fixed') + ' · OFF', 2400);
    return false;
  }
  if (!board.trustedIdentity || !key) {
    toast('warn', t('fixed.identityUntrusted'), 5200);
    log('warn', board.label + ': ' + t('fixed.identityUntrusted'));
    return false;
  }
  if (!board.binding) {
    toast('warn', t('sensors.unbound'));
    return false;
  }
  const record = findSensorRecord(board.binding.sensorId);
  const ctx = boardCompatContext(board);
  // Round 5: include the current library combo/revision (strictest) before a fixed recipe may be written.
  const lib = validateBindingAgainstLibrary(board.binding, record ?? null, board.info.rows, board.info.cols, { board: ctx ?? undefined });
  if (!lib.ok) {
    const reason = fixedReviewMessage(reviewReasonKey(lib.code));
    toast('error', t('fixed.bindingInvalid', { reason }), 6400);
    log('error', board.label + ': ' + t('fixed.bindingInvalid', { reason }));
    return false;
  }
  // Round 4: review-acknowledged or blocked/unconfirmed bindings can never be fixed (desktop fixed_review_required).
  const compat = ctx ? bindingCompatibility(board.binding, ctx) : null;
  if (compat && (compat.blocked || compat.level !== 'allowed' || compat.unconfirmedSwipe)) {
    toast('error', t('fixed.reviewNotAllowed'), 6400);
    log('error', board.label + ': ' + t('fixed.reviewNotAllowed'));
    return false;
  }
  const recipe: FixedRecipeV2 = {
    version: 2,
    identityKey: key,
    physicalKey: board.physicalKey,
    hardware: hardwareIdentityOf(board.info),
    binding: deepClone(board.binding),
    bindingFingerprint: bindingFingerprint(board.binding),
    confirmedUtc: new Date().toISOString()
  };
  fixedBindings[key] = recipe;
  if (!persistFixedStore()) {
    delete fixedBindings[key];
    fixedStoreState.writeError = true;
    fixedStoreState.writeErrorKey = 'fixed.storageWriteFailed';
    toast('error', t('fixed.storageWriteFailed'), 6800);
    log('error', board.label + ': ' + t('fixed.storageWriteFailed'));
    return false;
  }
  if (key in legacyFixedRecords) removeLegacyFixedRecord(key);
  delete fixedReviewReasons[key];
  board.fixedInstall = true;
  rememberLast(board, board.binding);
  log('info', t('sidebar.fixed') + ' · ON · ' + board.label + ' → ' + board.binding.sensorName);
  toast('ok', t('sidebar.fixed') + ' · ON', 2600);
  return true;
}

export function toggleFixedForBoard(boardId: string): boolean {
  return toggleFixedInstall(boardId);
}

export function validateMappingDraft(rowToSensor: Array<number | null>, colToSensor: Array<number | null>, sensorRows: number, sensorCols: number, boardRows: number, boardCols: number): { ok: boolean; error?: string } {
  if (rowToSensor.length !== boardRows || colToSensor.length !== boardCols) return { ok: false, error: 'line count mismatch' };
  for (const v of rowToSensor) if (v !== null && (!Number.isInteger(v) || v < 1 || v > sensorRows)) return { ok: false, error: 'sample row out of range' };
  for (const v of colToSensor) if (v !== null && (!Number.isInteger(v) || v < 1 || v > sensorCols)) return { ok: false, error: 'sample column out of range' };
  const dupR = rowToSensor.filter((v): v is number => v !== null);
  const dupC = colToSensor.filter((v): v is number => v !== null);
  if (new Set(dupR).size !== dupR.length || new Set(dupC).size !== dupC.length) return { ok: false, error: 'duplicate sample line target' };
  if (!isMappingCompleteFromArrays(rowToSensor, colToSensor, sensorRows, sensorCols)) return { ok: false, error: 'every sample row and column must be mapped' };
  return { ok: true };
}

function comboBoardCoord(mapping: WiringMapping, sr: number, sc: number): string {
  const br = Number(mapping.sensor_row_to_board[sr - 1] ?? 0);
  const bc = Number(mapping.sensor_col_to_board[sc - 1] ?? 0);
  return (br > 0 ? 'R' + br : '—') + '/' + (bc > 0 ? 'C' + bc : '—');
}

function comboChoiceInfo(choice: AssessedComboChoice, first: AssessedComboChoice): ComboChoiceInfo {
  const m = choice.mapping;
  const fm = first.mapping;
  const samplePoints: Array<{ label: string; board: string }> = [];
  const labels = [[1, 1], [1, m.sensorCols], [m.sensorRows, 1], [m.sensorRows, m.sensorCols]];
  const seen = new Set<string>();
  for (const [sr, sc] of labels) {
    if (!sr || !sc) continue;
    const label = 'S' + sr + ',' + sc;
    if (seen.has(label)) continue;
    seen.add(label);
    samplePoints.push({ label, board: comboBoardCoord(m, sr, sc) });
  }
  let diffRows = 0;
  let diffCols = 0;
  for (let i = 0; i < m.row_to_sensor.length; i++) if (m.row_to_sensor[i] !== fm.row_to_sensor[i]) diffRows++;
  for (let i = 0; i < m.col_to_sensor.length; i++) if (m.col_to_sensor[i] !== fm.col_to_sensor[i]) diffCols++;
  const coordinateDiffs: Array<{ label: string; board: string; first: string }> = [];
  for (let sr = 1; sr <= m.sensorRows && coordinateDiffs.length < 4; sr++) {
    for (let sc = 1; sc <= m.sensorCols && coordinateDiffs.length < 4; sc++) {
      const board = comboBoardCoord(m, sr, sc);
      const firstBoard = comboBoardCoord(fm, sr, sc);
      if (board !== firstBoard) coordinateDiffs.push({ label: 'S' + sr + ',' + sc, board, first: firstBoard });
    }
  }
  const differsFromFirst = choice.comboId !== first.comboId && (diffRows > 0 || diffCols > 0);
  return {
    comboId: choice.comboId, comboName: choice.comboName, adapter: choice.adapter,
    revisionId: choice.revisionId, revisionLabel: choice.revisionLabel, curveBasis: choice.curveBasis,
    unusedBoardRows: [...choice.unusedBoardRows], unusedBoardCols: [...choice.unusedBoardCols],
    rowToSensor: [...m.row_to_sensor], colToSensor: [...m.col_to_sensor],
    sensorRows: m.sensorRows, sensorCols: m.sensorCols, boardRows: m.boardRows, boardCols: m.boardCols,
    samplePoints, diffRows, diffCols, coordinateDiffs, differsFromFirst,
    level: choice.applicability.level,
    blocked: choice.applicability.blocked,
    unconfirmedSwipe: choice.applicability.unconfirmedSwipe,
    needsAck: choice.applicability.level === 'review' || choice.applicability.unconfirmedSwipe,
    declaredBoardModels: [...choice.applicability.declaredBoardModels],
    currentBoardModel: choice.applicability.currentBoardModel,
    currentBoardLabel: choice.applicability.currentBoardLabel,
    disposition: compatLevelText(choice.applicability),
    issues: choice.applicability.issues.map((issue) => ({ code: issue.code, severity: issue.severity, message: compatIssueText(issue) }))
  };
}

/** Return a previously confirmed/fixed/current combo for this board+sample, but only when its applicability and wiring still match. */
function verifiedComboForBoard(board: BoardState, record: { id: string; device: SensorDevice }, scan: ComboAssessmentScan, ctx: BoardCompatContext): { comboId: string; allowReview: boolean } | null {
  const candidates: Binding[] = [];
  if (board.binding && board.binding.sensorId === record.id) candidates.push(board.binding);
  const key = boardStorageKey(board);
  if (key) {
    const fixed = fixedBindings[key];
    if (fixed?.binding.sensorId === record.id) candidates.push(fixed.binding);
    const last = lastConfirmedBindings[key];
    if (last?.binding.sensorId === record.id) candidates.push(last.binding);
  }
  for (const binding of candidates) {
    if (!binding.comboId) continue;
    const choice = scan.all.find((c) => c.comboId === binding.comboId);
    if (!choice) continue;
    const app = choice.applicability;
    if (app.blocked || app.unconfirmedSwipe) continue;
    if (binding.revisionId !== choice.revisionId) continue;
    if (!mappingArraysEqual(
      { boardRows: binding.boardRows, boardCols: binding.boardCols, sensorRows: binding.sensorRows, sensorCols: binding.sensorCols, rowToSensor: binding.rowToSensor, colToSensor: binding.colToSensor },
      { boardRows: choice.mapping.boardRows, boardCols: choice.mapping.boardCols, sensorRows: choice.mapping.sensorRows, sensorCols: choice.mapping.sensorCols, rowToSensor: choice.mapping.row_to_sensor, colToSensor: choice.mapping.col_to_sensor }
    )) continue;
    if (!validateBindingAgainstLibrary(binding, record, board.info!.rows, board.info!.cols, { board: ctx }).ok) continue;
    if (app.level === 'review') {
      // Only the current binding may carry a review acknowledgement; fixed/last entries are never review-level.
      if (binding !== board.binding || !bindingReviewAcknowledged(binding, app)) continue;
      return { comboId: choice.comboId, allowReview: true };
    }
    return { comboId: choice.comboId, allowReview: false };
  }
  return null;
}

interface ApplyBindingOptions {
  comboId?: string;
  allowReview?: boolean;
  wiringConfirmed?: boolean;
}

function blockedSummary(app: ComboApplicability): string {
  const reasons = compatIssuesText(app) || app.issues.map((i) => i.code).join(', ');
  const models = app.declaredBoardModels.length ? app.declaredBoardModels.join(', ') : t('compat.unrestricted');
  return t('combo.compatBlockedDetail', { models, current: app.currentBoardModel, disposition: compatLevelText(app), reasons });
}

function resolveApplyBinding(board: BoardState, record: { id: string; device: SensorDevice }, options: ApplyBindingOptions = {}): ReturnType<typeof buildBindingFromSensor> {
  if (!board.info) return { ok: false, error: t('wiring.noBoard') };
  const rows = board.info.rows;
  const cols = board.info.cols;
  const ctx = boardCompatContext(board);
  if (!ctx) return { ok: false, error: t('wiring.noBoard') };
  const scan = assessCombosForBoard(record.device, ctx);
  if (options.comboId) {
    const choice = scan.all.find((c) => c.comboId === options.comboId);
    if (!choice) return { ok: false, error: t('combo.missingSelection'), needsComboChoice: true, choices: [] };
    const app = choice.applicability;
    if (app.blocked) {
      return { ok: false, needsComboChoice: true, blocked: true, choices: scan.all, applicability: app, error: blockedSummary(app) };
    }
    if (app.unconfirmedSwipe && !options.wiringConfirmed) {
      return { ok: false, needsComboChoice: true, needsConfirm: true, choices: scan.all, applicability: app, error: t('combo.unconfirmedRequired') };
    }
    if (app.level === 'review' && !options.allowReview) {
      return { ok: false, needsComboChoice: true, needsReview: true, choices: scan.all, applicability: app, error: t('combo.reviewRequired') };
    }
    return buildBindingFromSensor(record, rows, cols, { comboId: options.comboId, board: ctx, allowReview: options.allowReview, wiringConfirmed: options.wiringConfirmed });
  }
  if (scan.all.length === 0) return buildBindingFromSensor(record, rows, cols, { board: ctx });
  if (scan.usable.length === 0) {
    const first = scan.all[0]!;
    return { ok: false, needsComboChoice: true, blocked: true, choices: scan.all, applicability: first.applicability, error: blockedSummary(first.applicability) };
  }
  const verified = verifiedComboForBoard(board, record, scan, ctx);
  if (verified) {
    return buildBindingFromSensor(record, rows, cols, { comboId: verified.comboId, board: ctx, allowReview: verified.allowReview, wiringConfirmed: true });
  }
  if (scan.usable.length === 1) {
    const only = scan.usable[0]!;
    if (only.applicability.unconfirmedSwipe) {
      return { ok: false, needsComboChoice: true, needsConfirm: true, choices: scan.all, applicability: only.applicability, error: t('combo.unconfirmedRequired') };
    }
    if (only.applicability.level === 'review') {
      return { ok: false, needsComboChoice: true, needsReview: true, choices: scan.all, applicability: only.applicability, error: t('combo.reviewRequired') };
    }
    return buildBindingFromSensor(record, rows, cols, { comboId: only.comboId, board: ctx });
  }
  return { ok: false, needsComboChoice: true, choices: scan.all, error: t('combo.chooseRequired', { name: record.device.name, n: scan.usable.length }) };
}

function comboChoiceKind(choices: AssessedComboChoice[]): ComboChoiceDialogState['kind'] {
  const selectable = choices.filter((c) => !c.applicability.blocked);
  if (selectable.length === 0) return 'blocked';
  if (selectable.length === 1) {
    if (selectable[0]!.applicability.unconfirmedSwipe) return 'confirm';
    if (selectable[0]!.applicability.level === 'review') return 'review';
    return choices.length > selectable.length ? 'mixed' : 'choose';
  }
  if (choices.length === selectable.length && selectable.every((c) => c.applicability.level === 'allowed' && !c.applicability.unconfirmedSwipe)) return 'choose';
  return 'mixed';
}

function openComboChoiceDialog(board: BoardState, record: { id: string; device: SensorDevice }, choices: AssessedComboChoice[], options: { mode: 'apply' | 'switch'; preselect?: string }): void {
  if (choices.length === 0) return;
  const first = choices[0]!;
  comboChoiceDialog.open = true;
  comboChoiceDialog.boardId = board.id;
  comboChoiceDialog.sensorId = record.id;
  comboChoiceDialog.choices = choices.map((c) => comboChoiceInfo(c, first));
  comboChoiceDialog.mode = options.mode;
  comboChoiceDialog.kind = comboChoiceKind(choices);
  const canPreselect = Boolean(options.preselect && choices.some((c) => c.comboId === options.preselect && !c.applicability.blocked));
  comboChoiceDialog.selectedComboId = canPreselect ? options.preselect! : '';
  comboChoiceDialog.acknowledged = false;
  comboChoiceDialog.error = '';
}

export function closeComboChoiceDialog(): void {
  comboChoiceDialog.open = false;
  comboChoiceDialog.boardId = '';
  comboChoiceDialog.sensorId = '';
  comboChoiceDialog.choices = [];
  comboChoiceDialog.selectedComboId = '';
  comboChoiceDialog.kind = 'choose';
  comboChoiceDialog.acknowledged = false;
  comboChoiceDialog.error = '';
}

export function selectComboChoice(comboId: string): void {
  const choice = comboChoiceDialog.choices.find((c) => c.comboId === comboId);
  if (!choice || choice.blocked) return;
  comboChoiceDialog.selectedComboId = comboId;
  comboChoiceDialog.acknowledged = false;
  comboChoiceDialog.error = '';
}

export function setComboChoiceAcknowledged(value: boolean): void {
  comboChoiceDialog.acknowledged = Boolean(value);
  comboChoiceDialog.error = '';
}

/** Persist explicit confirmation of an unconfirmed swipe draft into the local library (only after user confirmation). */
async function persistWiringConfirmation(sensorId: string, comboId: string): Promise<{ ok: boolean; error?: string }> {
  const record = findSensorRecord(sensorId);
  const local = localSensors.find((s) => s.id === sensorId);
  if (!record || !local) return { ok: false, error: t('combo.confirmStoreOnly') };
  try {
    const device = confirmSwipeComboWiring(record.device, comboId);
    const updated = { ...local, device, updatedAt: new Date().toISOString() } as UiSensorRecord;
    await putSensorRecord(plain(updated));
    const idx = localSensors.findIndex((s) => s.id === sensorId);
    if (idx >= 0) localSensors.splice(idx, 1, updated);
    return { ok: true };
  } catch (error) {
    return { ok: false, error: t('combo.confirmPersistFailed', { reason: error instanceof Error ? error.message : String(error) }) };
  }
}

export async function confirmComboChoice(): Promise<boolean> {
  const boardId = comboChoiceDialog.boardId;
  const sensorId = comboChoiceDialog.sensorId;
  const comboId = comboChoiceDialog.selectedComboId;
  if (!comboId) return false;
  const choice = comboChoiceDialog.choices.find((c) => c.comboId === comboId);
  if (!choice || choice.blocked) {
    comboChoiceDialog.error = t('combo.blockedSelection');
    return false;
  }
  if (choice.needsAck && !comboChoiceDialog.acknowledged) {
    comboChoiceDialog.error = t('combo.ackRequired');
    return false;
  }
  if (choice.unconfirmedSwipe) {
    const persisted = await persistWiringConfirmation(sensorId, comboId);
    if (!persisted.ok) {
      comboChoiceDialog.error = persisted.error ?? t('combo.confirmPersistFailed', { reason: '' });
      return false;
    }
  }
  const res = applySensorToBoard(boardId, sensorId, { comboId, allowReview: choice.needsAck, wiringConfirmed: choice.unconfirmedSwipe });
  if (!res.ok) {
    comboChoiceDialog.error = res.error ?? t('combo.applyFailed');
    return false;
  }
  closeComboChoiceDialog();
  return true;
}

/** Explicit "continue manual correction" from an unconfirmed swipe dialog; opens the wiring editor with the draft loaded. */
export function continueUnconfirmedWiringEdit(): boolean {
  const boardId = comboChoiceDialog.boardId;
  const sensorId = comboChoiceDialog.sensorId;
  closeComboChoiceDialog();
  if (!boardId || !sensorId || !findBoard(boardId)) return false;
  beginMappingIntent(boardId, sensorId, 'manual');
  return true;
}

/** Explicit board-only resistance from a blocked/unconfirmed wiring dialog: clears binding/fixed/last and inherits nothing. */
export function comboChoiceUseRaw(): boolean {
  const boardId = comboChoiceDialog.boardId;
  closeComboChoiceDialog();
  return boardId ? applyRawMode(boardId) : false;
}

/** Explicit "change combo" entry used by Sidebar and Sensor Library (unified path). */
export function openComboChooser(boardId: string, sensorId?: string): boolean {
  const board = findBoard(boardId);
  if (!board || !board.info) return false;
  const sid = sensorId || board.binding?.sensorId || '';
  const record = sid ? findSensorRecord(sid) : null;
  if (!record) return false;
  const ctx = boardCompatContext(board);
  if (!ctx) return false;
  const scan = assessCombosForBoard(record.device, ctx);
  if (scan.all.length === 0) {
    openOnboarding(boardId, sid, scan.reason ?? 'none');
    return false;
  }
  if (scan.all.length === 1 && scan.usable.length === 1) {
    const only = scan.usable[0]!;
    if (only.applicability.level === 'allowed' && !only.applicability.unconfirmedSwipe) {
      const res = applySensorToBoard(boardId, sid, { comboId: only.comboId });
      if (!res.ok) toast('error', res.error ?? t('combo.applyFailed'), 5000);
      return res.ok;
    }
  }
  // Multiple declared combos (including blocked siblings), review or unconfirmed drafts: always show the chooser
  // so the user can inspect each candidate's applicability; blocked cards stay unselectable.
  const current = board.binding?.sensorId === sid && board.binding.comboId ? board.binding.comboId : '';
  openComboChoiceDialog(board, record, scan.all, { mode: 'switch', preselect: current });
  return true;
}

export function hasMultipleCompatibleCombos(boardId: string, sensorId: string): boolean {
  const board = findBoard(boardId);
  const record = sensorId ? findSensorRecord(sensorId) : null;
  if (!board || !board.info || !record) return false;
  const ctx = boardCompatContext(board);
  if (!ctx) return false;
  const scan = assessCombosForBoard(record.device, ctx);
  return scan.usable.length > 1 || scan.all.some((c) => c.applicability.level !== 'allowed' || c.applicability.unconfirmedSwipe);
}

export interface BindingPreview {
  ok: boolean;
  binding?: Binding;
  error?: string;
  needsSetup?: boolean;
  needsComboChoice?: boolean;
  choices?: number;
  blocked?: boolean;
  needsReview?: boolean;
  needsConfirm?: boolean;
}

export function buildSensorBindingPreview(boardId: string, sensorId: string): BindingPreview {
  const board = findBoard(boardId);
  const record = findSensorRecord(sensorId);
  if (!board || !board.info) return { ok: false, error: t('wiring.noBoard') };
  if (!record) return { ok: false, error: t('sensors.noBoard') };
  const built = resolveApplyBinding(board, record);
  return {
    ok: built.ok, binding: built.binding, error: built.error, needsSetup: built.needsSetup, needsComboChoice: built.needsComboChoice,
    choices: built.choices?.length, blocked: built.blocked, needsReview: built.needsReview, needsConfirm: built.needsConfirm
  };
}

export interface ApplySensorOptions {
  comboId?: string;
  allowReview?: boolean;
  wiringConfirmed?: boolean;
}

export function applySensorToBoard(boardId: string, sensorId: string, options: ApplySensorOptions = {}): { ok: boolean; error?: string; deferred?: boolean; needsSetup?: boolean; needsComboChoice?: boolean; blocked?: boolean; needsReview?: boolean; needsConfirm?: boolean; comboId?: string } {
  const board = findBoard(boardId);
  if (!board || !board.info) return { ok: false, error: t('sensors.applyNoBoard') };
  const record = findSensorRecord(sensorId);
  if (!record) return { ok: false, error: t('sensors.applyNoBoard') };
  const ctx = boardCompatContext(board);
  const built = resolveApplyBinding(board, record, options);
  if (built.needsComboChoice) {
    if (ctx) {
      const scan = assessCombosForBoard(record.device, ctx);
      if (scan.all.length > 0 && (!options.comboId || !comboChoiceDialog.open)) {
        const current = board.binding?.sensorId === sensorId && board.binding.comboId ? board.binding.comboId : '';
        openComboChoiceDialog(board, record, scan.all, { mode: 'apply', preselect: options.comboId || current });
      }
    }
    return {
      ok: false, needsComboChoice: true, blocked: built.blocked, needsReview: built.needsReview, needsConfirm: built.needsConfirm,
      error: built.error ?? t('combo.chooseRequired', { name: record.device.name, n: built.choices?.length ?? 0 })
    };
  }
  if (built.needsSetup) {
    // Never infer wiring from array sizes. Open the explicit 手动接线 / 加载预设 / 仅板端电阻 choice.
    openOnboarding(board.id, sensorId, built.setupReason ?? 'none');
    return { ok: false, needsSetup: true, error: t('sensors.needsWiringSetup', { name: record.device.name, rows: board.info.rows, cols: board.info.cols }) };
  }
  if (!built.ok || !built.binding) return { ok: false, error: built.error ?? t('wiring.invalidMapping', { reason: '' }) };
  if (comboChoiceDialog.boardId === boardId && comboChoiceDialog.sensorId === sensorId) comboChoiceDialog.error = '';
  board.binding = built.binding;
  board.rawMode = false;
  finalizeBindingPersistence(board, built.binding);
  ensureSelection(board);
  board.viewEpoch++;
  const deferred = board.state === 'acquiring' || board.state === 'single' || (board.latestFrame !== null && getDisplayMapping(board) !== board.binding);
  const reviewSuffix = built.binding.compatLevel === 'review' ? ' · ' + t('combo.reviewAcknowledged') : '';
  const msg = t('sensors.applied', { name: record.device.name, board: board.label }) + reviewSuffix;
  log('info', msg + (deferred ? ' · ' + t('sensors.applyWhileAcquiring') : ''));
  toast('ok', msg + (deferred ? ' · ' + t('wiring.pendingBinding') : ''), 3400);
  return { ok: true, deferred, comboId: built.binding.comboId };
}

export async function applySensorToBoardAndClose(boardId: string, sensorId: string): Promise<boolean> {
  const res = applySensorToBoard(boardId, sensorId);
  if (!res.ok) {
    if (!res.needsSetup && !res.needsComboChoice) {
      toast('error', res.error ?? t('wiring.invalidMapping', { reason: '' }));
      log('error', res.error ?? 'apply sensor failed');
    }
    return false;
  }
  return true;
}

export function unbindBoard(boardId: string): void {
  const board = findBoard(boardId);
  if (!board) return;
  revokeMappingPersistence(board, { clearFixed: true, clearLast: true });
  board.binding = null;
  board.fixedInstall = false;
  board.rawMode = true;
  ensureSelection(board);
  board.viewEpoch++;
  const msg = board.info ? t('raw.applied', { rows: board.info.rows, cols: board.info.cols, points: board.info.rows * board.info.cols }) : t('sidebar.unbound');
  log('info', board.label + ' · ' + msg);
  toast('info', msg, 3000);
}

export async function duplicateSensor(sensorId: string): Promise<UiSensorRecord | null> {
  const record = findSensorRecord(sensorId);
  if (!record) return null;
  try {
    const raw = plain(exportDevice(record.device).device) as Record<string, unknown>;
    raw['device_id'] = uuid4();
    raw['name'] = String(raw['name'] ?? record.device.name) + ' ' + t('sensors.duplicate');
    const shortCodes = sensorLibrary.value.map((s) => s.device.short_code || '').filter(Boolean);
    raw['short_code'] = nextShortCode(shortCodes);
    raw['updated_utc'] = new Date().toISOString();
    const parsed = parseDeviceDocument(raw);
    const rec: UiSensorRecord = {
      id: parsed.device.device_id, device: parsed.device, builtin: false,
      sourceName: 'web:' + record.id + ':duplicate', createdAt: new Date().toISOString(), updatedAt: new Date().toISOString()
    };
    await putSensorRecord(plain(rec));
    localSensors.push(rec);
    log('info', t('sensors.saved', { name: parsed.device.name }));
    toast('ok', t('sensors.saved', { name: parsed.device.name }), 2800);
    return rec;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('sensors.importInvalid', { reason: msg }));
    log('error', msg);
    return null;
  }
}

export async function deleteLocalSensor(sensorId: string): Promise<boolean> {
  const local = localSensors.find((s) => s.id === sensorId);
  if (!local) {
    toast('warn', t('sensors.builtinNotice'));
    return false;
  }
  await deleteSensorRecord(sensorId);
  const idx = localSensors.findIndex((s) => s.id === sensorId);
  if (idx >= 0) localSensors.splice(idx, 1);
  let revoked = false;
  if (comboChoiceDialog.open && comboChoiceDialog.sensorId === sensorId) closeComboChoiceDialog();
  for (const key of Object.keys(fixedBindings)) {
    if (fixedBindings[key]?.binding.sensorId === sensorId) { delete fixedBindings[key]; revoked = true; }
  }
  for (const key of Object.keys(lastConfirmedBindings)) {
    if (lastConfirmedBindings[key]?.binding.sensorId === sensorId) { delete lastConfirmedBindings[key]; revoked = true; }
  }
  if (revoked) {
    persistFixedStore();
    persistLastStore();
  }
  for (const board of boards) {
    if (board.binding?.sensorId === sensorId) {
      revokeMappingPersistence(board, { clearFixed: true, clearLast: true });
      board.binding = null;
      board.fixedInstall = false;
      board.rawMode = true;
      ensureSelection(board);
      board.viewEpoch++;
    }
  }
  log('info', t('sensors.deleted', { name: local.device.name }));
  toast('info', t('sensors.deleted', { name: local.device.name }), 2800);
  return true;
}

export function exportSensorProfile(sensorId: string): boolean {
  const record = findSensorRecord(sensorId);
  if (!record) return false;
  try {
    const text = exportDeviceText(record.device, { appVersion: APP_VERSION });
    const safe = String(record.device.short_code || record.device.name || 'sample').replace(/[^A-Za-z0-9_.-]+/g, '_');
    const fileName = 'ArrayReader_sensor_' + safe + '.json';
    triggerTextDownload(text, fileName, 'application/json');
    log('info', t('sensors.exportDone', { name: fileName }));
    toast('ok', t('sensors.exportDone', { name: fileName }), 3200);
    return true;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('sensors.exportFailed', { reason: msg }));
    log('error', t('sensors.exportFailed', { reason: msg }));
    return false;
  }
}

export interface SensorImportPreview {
  parsed: ParsedDeviceDocument;
  digestOk: boolean;
  conflict: UiSensorRecord | null;
}

export function parseSensorImportText(text: string): SensorImportPreview {
  const parsed = parseDeviceDocument(text);
  let digestOk = true;
  for (const rev of parsed.device.revisions) {
    try {
      if (rev.points.length > 0 && rev.data_digest && rev.data_digest !== sensorDigest(rev.points)) {
        digestOk = false;
      }
    } catch {
      digestOk = false;
    }
  }
  const conflict = sensorLibrary.value.find((s) => s.id === parsed.device.device_id || s.device.name === parsed.device.name) ?? null;
  return { parsed, digestOk, conflict };
}

function sensorDigest(points: Array<[number, number]>): string {
  return pointsDigest(points);
}

export async function importSensor(parsed: ParsedDeviceDocument, mode: 'keep' | 'new'): Promise<UiSensorRecord | null> {
  if (mode === 'keep') return sensorLibrary.value.find((s) => s.id === parsed.device.device_id || s.device.name === parsed.device.name) ?? null;
  try {
    let device = parsed.device;
    const conflicts = sensorLibrary.value.some((s) => s.id === parsed.device.device_id || s.device.name === parsed.device.name);
    if (mode === 'new' && conflicts) {
      const raw = plain(exportDevice(device).device) as Record<string, unknown>;
      raw['device_id'] = uuid4();
      raw['name'] = String(raw['name'] ?? device.name) + '（导入副本）';
      raw['short_code'] = nextShortCode(sensorLibrary.value.map((s) => s.device.short_code || '').filter(Boolean));
      raw['updated_utc'] = new Date().toISOString();
      device = parseDeviceDocument(raw).device;
    }
    const rec: UiSensorRecord = {
      id: device.device_id, device, builtin: false, sourceName: 'imported_file',
      createdAt: new Date().toISOString(), updatedAt: new Date().toISOString()
    };
    await putSensorRecord(plain(rec));
    localSensors.push(rec);
    log('info', t('sensors.imported', { name: device.name }));
    toast('ok', t('sensors.imported', { name: device.name }), 3200);
    return rec;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('sensors.importInvalid', { reason: msg }));
    log('error', t('sensors.importInvalid', { reason: msg }));
    return null;
  }
}

export async function importSensorFromFile(): Promise<void> {
  const files = await pickLocalFiles({ accept: '.json,application/json', multiple: false });
  if (files.length === 0) return;
  await importSensorFromPickedFile(files[0]!);
}

export async function importSensorFromPickedFile(file: File): Promise<void> {
  try {
    const text = await file.text();
    const preview = parseSensorImportText(text);
    if (!preview.digestOk) throw new Error(t('sensors.digestBad', { expected: 'core', actual: 'mismatch' }));
    // Always show the preview before committing to the local library.
    sensorImportPreview.preview = preview;
    sensorImportPreview.fileName = file.name;
    sensorImportPreview.error = '';
    sensorImportPreview.open = true;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('sensors.importInvalid', { reason: msg }));
    log('error', t('sensors.importInvalid', { reason: msg }));
  }
}

export const sensorImportPreview = reactive<{
  open: boolean; fileName: string; preview: SensorImportPreview | null; busy: boolean; error: string;
}>({ open: false, fileName: '', preview: null, busy: false, error: '' });

export function closeSensorImportPreview(): void {
  sensorImportPreview.open = false;
  sensorImportPreview.preview = null;
  sensorImportPreview.fileName = '';
  sensorImportPreview.error = '';
}

export async function confirmSensorImport(mode: 'keep' | 'new'): Promise<void> {
  const p = sensorImportPreview.preview;
  if (!p) return;
  sensorImportPreview.busy = true;
  try {
    if (mode === 'keep') {
      sensorImportPreview.open = false;
      log('info', t('sensors.importKeep') + ': ' + p.parsed.device.name);
      return;
    }
    await importSensor(p.parsed, 'new');
    sensorImportPreview.open = false;
    sensorImportPreview.preview = null;
  } finally {
    sensorImportPreview.busy = false;
  }
}

export function parseCurvePointsText(text: string): { ok: boolean; points: Array<[number, number]>; error?: string } {
  const lines = text.split(/\r?\n/).map((l) => l.trim()).filter((l) => l.length > 0);
  const points: Array<[number, number]> = [];
  for (const line of lines) {
    const clean = line.replace(/[，;；\t]+/g, ',').replace(/\s+/g, ',');
    const parts = clean.split(',').filter((p) => p.length > 0);
    if (parts.length !== 2) return { ok: false, points: [], error: line };
    const r = Number(parts[0]);
    const p = Number(parts[1]);
    if (!Number.isFinite(r) || !Number.isFinite(p) || r <= 0 || p < 0) return { ok: false, points: [], error: line };
    points.push([r, p]);
  }
  if (points.length === 1) return { ok: false, points: [], error: 'at least 2 points are required' };
  return { ok: true, points };
}

export async function saveSensorFromEditor(input: SensorEditorInput, applyToBoardId?: string): Promise<UiSensorRecord | null> {
  try {
    if (!input.name.trim()) throw new Error(t('sensors.editorNameRequired'));
    if (!Number.isInteger(input.rows) || !Number.isInteger(input.cols) || input.rows < 1 || input.cols < 1 || input.rows > 1000 || input.cols > 1000) {
      throw new Error(t('sensors.editorRowsRange'));
    }
    const parsedCurve = parseCurvePointsText(input.pointsText);
    if (!parsedCurve.ok) throw new Error(t('sensors.editorPointsInvalid', { line: parsedCurve.error ?? '' }));
    let device: SensorDevice;
    if (!input.sensorId) {
      const curve = parsedCurve.points.length >= 2
        ? {
          points: parsedCurve.points,
          method: input.method,
          displayVersion: 'v1',
          label: 'v1',
          direction: 'load',
          inputUnitR: 'Ω',
          inputUnitP: 'kPa',
          revisionId: input.revisionId.trim() || undefined
        }
        : undefined;
      device = createProfile({
        name: input.name.trim(),
        model: input.model.trim(),
        vendor: '',
        batch: input.batch.trim(),
        serial: input.serial.trim(),
        notes: input.notes.trim(),
        arrayRows: input.rows,
        arrayCols: input.cols,
        shortCode: input.shortCode.trim() || undefined,
        revision: curve ? undefined : undefined,
        curve
      } as Parameters<typeof createProfile>[0]);
      // Ensure default_revision_id is set when a curve exists.
      if (curve && device.revisions.length > 0 && !device.default_revision_id) {
        const raw = plain(exportDevice({ ...device, default_revision_id: device.revisions[0]!.revision_id }).device) as Record<string, unknown>;
        raw['default_revision_id'] = device.revisions[0]!.revision_id;
        device = parseDeviceDocument(raw).device;
      }
    } else {
      const existing = localSensors.find((s) => s.id === input.sensorId);
      if (!existing) throw new Error(t('sensors.builtinNotice'));
      const raw = plain(exportDevice(existing.device).device) as Record<string, unknown>;
      raw['name'] = input.name.trim();
      raw['model'] = input.model.trim();
      raw['batch'] = input.batch.trim();
      raw['serial'] = input.serial.trim();
      raw['short_code'] = input.shortCode.trim() || existing.device.short_code;
      raw['notes'] = input.notes.trim();
      raw['updated_utc'] = new Date().toISOString();
      if (parsedCurve.points.length >= 2 && input.createNewRevision) {
        const rev = createRevision({
          points: parsedCurve.points,
          method: input.method,
          displayVersion: 'v' + (existing.device.revisions.length + 1),
          label: 'v' + (existing.device.revisions.length + 1),
          direction: 'load',
          inputUnitR: 'Ω',
          inputUnitP: 'kPa',
          revisionId: input.revisionId.trim() || undefined
        });
        const revs = [...(existing.device.revisions.map((r) => plain(r))), plain(rev)];
        raw['revisions'] = revs;
        raw['default_revision_id'] = rev.revision_id;
      }
      device = parseDeviceDocument(raw).device;
    }
    const existingLocal = localSensors.find((s) => s.id === device.device_id);
    const rec: UiSensorRecord = {
      id: device.device_id,
      device,
      builtin: false,
      sourceName: existingLocal?.sourceName ?? 'web:created',
      createdAt: existingLocal?.createdAt ?? new Date().toISOString(),
      updatedAt: new Date().toISOString()
    };
    await putSensorRecord(plain(rec));
    if (existingLocal) {
      const idx = localSensors.findIndex((s) => s.id === rec.id);
      if (idx >= 0) localSensors.splice(idx, 1, rec);
    } else {
      localSensors.push(rec);
    }
    log('info', t('sensors.saved', { name: device.name }));
    toast('ok', t('sensors.editorSaved') + ' · ' + device.name, 2800);
    if (applyToBoardId) {
      const applied = applySensorToBoard(applyToBoardId, device.device_id);
      if (!applied.ok) toast('warn', applied.error ?? '', 4000);
    }
    return rec;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('sensors.importInvalid', { reason: msg }), 6000);
    log('error', t('sensors.importInvalid', { reason: msg }));
    return null;
  }
}

// ---------------------------------------------------------------------------
// Wiring preset helpers and applying mappings
// ---------------------------------------------------------------------------
export function saveWiringPreset(name: string, mapping: WiringMapping, boardId?: string): WiringPresetRecord | null {
  try {
    const board = findBoard(boardId ?? selectedBoardId.value);
    const parsed = createWiringPreset({
      name,
      snapshot: {
        mapping,
        meta: {
          board_rows: mapping.boardRows,
          board_cols: mapping.boardCols,
          boardId: board?.binding?.sensorId ?? 'board',
          board_label: board?.label ?? 'Board',
          source: 'manual'
        }
      }
    });
    const raw = plain((parsed as unknown as { raw?: Record<string, unknown> }).raw ?? parsed) as Record<string, unknown>;
    const id = String(raw['id'] ?? parsed.id ?? 'wp_' + randomHex(6));
    const rec: WiringPresetRecord = {
      id, name, preset: raw, createdAt: String(raw['created_utc'] ?? new Date().toISOString()), updatedAt: new Date().toISOString()
    };
    localPresets.push(rec);
    void putWiringPresetRecord(plain(rec)).catch((error) => {
      log('warn', t('error.io', { reason: error instanceof Error ? error.message : String(error) }));
    });
    log('info', t('wiring.presetSaved', { name }));
    toast('ok', t('wiring.presetSaved', { name }), 2800);
    return rec;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('wiring.wiringPresetInvalid', { reason: msg }));
    log('error', msg);
    return null;
  }
}

export function mappingFromPresetRecord(rec: WiringPresetRecord): WiringMapping | null {
  const parsed = parsePresetRecord(rec);
  return parsed?.mapping ?? null;
}

export function exportWiringPresetForMapping(name: string, mapping: WiringMapping, boardId?: string): boolean {
  try {
    const board = findBoard(boardId ?? selectedBoardId.value);
    const parsed = createWiringPreset({
      name,
      snapshot: {
        mapping,
        meta: {
          board_rows: mapping.boardRows, board_cols: mapping.boardCols,
          boardId: board?.binding?.sensorId ?? 'board', board_label: board?.label ?? 'Board', source: 'manual'
        }
      }
    });
    const text = exportWiringPresetText(parsed);
    const safe = name.replace(/[^A-Za-z0-9_.-]+/g, '_') || 'preset';
    const fileName = 'ArrayReader_wiring_' + safe + '.json';
    triggerTextDownload(text, fileName, 'application/json');
    log('info', t('wiring.wiringPresetExported', { name: fileName }));
    toast('ok', t('wiring.wiringPresetExported', { name: fileName }), 3200);
    return true;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('wiring.wiringPresetInvalid', { reason: msg }));
    log('error', msg);
    return false;
  }
}

export async function importWiringPresetFromFile(): Promise<{ name: string; mapping: WiringMapping; record: WiringPresetRecord } | null> {
  const files = await pickLocalFiles({ accept: '.json,application/json', multiple: false });
  if (files.length === 0) return null;
  try {
    const text = await files[0]!.text();
    const raw = JSON.parse(text) as Record<string, unknown>;
    const parsed = parseWiringPresetDocument(raw);
    const mapping = mappingOfWiringDocument(parsed);
    const rawDoc = plain((parsed as unknown as { raw?: Record<string, unknown> }).raw ?? raw) as Record<string, unknown>;
    const id = String(rawDoc['id'] ?? parsed.id ?? 'wp_' + randomHex(6));
    const name = String(parsed.name ?? rawDoc['name'] ?? 'Imported wiring preset');
    const rec: WiringPresetRecord = {
      id, name, preset: rawDoc, createdAt: new Date().toISOString(), updatedAt: new Date().toISOString()
    };
    localPresets.push(rec);
    await putWiringPresetRecord(plain(rec));
    log('info', t('wiring.wiringPresetImported', { name }));
    toast('ok', t('wiring.wiringPresetImported', { name }), 3000);
    return { name, mapping, record: rec };
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('wiring.wiringPresetInvalid', { reason: msg }));
    log('error', msg);
    return null;
  }
}

function comboForManualMapping(device: SensorDevice, mapping: WiringMapping, boardRows: number, boardCols: number): SensorCombo | null {
  for (let i = 0; i < device.combos.length; i++) {
    const declared = mappingForCombo(device, i, boardRows, boardCols);
    if (!declared) continue;
    if (mappingArraysEqual({
      boardRows: declared.boardRows, boardCols: declared.boardCols, sensorRows: declared.sensorRows, sensorCols: declared.sensorCols,
      rowToSensor: declared.row_to_sensor, colToSensor: declared.col_to_sensor
    }, {
      boardRows: mapping.boardRows, boardCols: mapping.boardCols, sensorRows: mapping.sensorRows, sensorCols: mapping.sensorCols,
      rowToSensor: mapping.row_to_sensor, colToSensor: mapping.col_to_sensor
    })) return device.combos[i] ?? null;
  }
  return null;
}

export interface ApplyWiringOptions {
  saveToCombo?: boolean;
  presetName?: string;
  presetId?: string;
  /** Target sample selected in the wiring draft. When omitted, the currently effective binding's sample is used. */
  sensorId?: string;
  revisionId?: string;
  mappingId?: string;
  /** User explicitly acknowledged review-level compatibility issues in the wiring apply dialog. */
  allowReview?: boolean;
  /** User explicitly confirmed an unconfirmed swipe draft / draft derived from one. */
  confirmWiring?: boolean;
}

export interface WiringDraftAssessment {
  comboId: string;
  comboName: string;
  baseComboId: string;
  applicability: ComboApplicability | null;
}

/** Round 4: assess the current wiring draft (base effective combo or the declared combo matching the draft) for the target board. */
export function assessWiringDraft(boardId: string, sensorId: string, mapping: WiringMapping): WiringDraftAssessment | null {
  const board = findBoard(boardId);
  const record = sensorId ? findSensorRecord(sensorId) : null;
  if (!board || !board.info || !record) return null;
  const ctx = boardCompatContext(board);
  if (!ctx) return null;
  const base = board.binding && board.binding.sensorId === record.id ? board.binding : null;
  const combo = base?.comboId
    ? record.device.combos.find((c) => c.combo_id === base.comboId) ?? null
    : comboForManualMapping(record.device, mapping, board.info.rows, board.info.cols);
  return {
    comboId: combo?.combo_id ?? '',
    comboName: combo?.name ?? '',
    baseComboId: base?.comboId ?? '',
    applicability: combo ? evaluateComboApplicability(record.device, combo, ctx) : null
  };
}

export function applyWiringMapping(boardId: string, mapping: WiringMapping, options: ApplyWiringOptions = {}): { ok: boolean; error?: string; blocked?: boolean; needsReview?: boolean; needsConfirm?: boolean } {
  const board = findBoard(boardId);
  if (!board || !board.info) return { ok: false, error: t('wiring.noBoard') };
  const targetRecord = options.sensorId ? findSensorRecord(options.sensorId) : board.binding ? findSensorRecord(board.binding.sensorId) : null;
  if (!targetRecord) return { ok: false, error: t('wiring.noSensor') };
  const base = board.binding && board.binding.sensorId === targetRecord.id ? board.binding : null;
  const targetRows = targetRecord.device.array_rows;
  const targetCols = targetRecord.device.array_cols;
  const check = validateMappingDraft(mapping.row_to_sensor, mapping.col_to_sensor, mapping.sensorRows, mapping.sensorCols, board.info.rows, board.info.cols);
  if (!check.ok) return { ok: false, error: t('wiring.invalidMapping', { reason: check.error ?? '' }) };
  if (mapping.sensorRows !== targetRows || mapping.sensorCols !== targetCols) {
    return { ok: false, error: t('wiring.invalidMapping', { reason: 'sample ' + targetRows + '×' + targetCols + ' does not match mapping ' + mapping.sensorRows + '×' + mapping.sensorCols }) };
  }
  let nextDevice = targetRecord.device;
  let nextRecord: UiSensorRecord | null = null;
  const localRecord = localSensors.find((s) => s.id === targetRecord.id);
  if (options.saveToCombo && base && localRecord && base.comboId) {
    try {
      nextDevice = updateDeviceComboSnapshot(nextDevice, base.comboId, mapping, board.label);
      nextRecord = { ...localRecord, device: nextDevice, updatedAt: new Date().toISOString() } as UiSensorRecord;
    } catch (error) {
      log('warn', 'Could not save mapping into sample combo: ' + (error instanceof Error ? error.message : String(error)));
    }
  }
  let combo = base
    ? nextDevice.combos.find((c) => c.combo_id === base.comboId) ?? null
    : comboForManualMapping(nextDevice, mapping, board.info.rows, board.info.cols);
  // Round 4: wiring editor / presets / manual edits cannot bypass applicability, and an unconfirmed swipe
  // draft must be explicitly confirmed (and persisted) before it becomes an effective binding.
  const ctx = boardCompatContext(board);
  let compatApp: ComboApplicability | null = combo && ctx ? evaluateComboApplicability(nextDevice, combo, ctx) : null;
  if (compatApp && ctx && combo) {
    if (compatApp.blocked) {
      return { ok: false, blocked: true, error: t('wiring.compatBlocked', { reasons: compatIssuesText(compatApp, 'block') || compatApp.issues.map((i) => i.code).join(', ') }) };
    }
    if (compatApp.unconfirmedSwipe) {
      if (!options.confirmWiring) return { ok: false, needsConfirm: true, error: t('wiring.unconfirmedConfirmRequired') };
      try {
        nextDevice = confirmSwipeComboWiring(nextDevice, combo.combo_id);
        const fresh = nextDevice.combos.find((c) => c.combo_id === combo!.combo_id) ?? null;
        if (!fresh) return { ok: false, error: t('wiring.invalidMapping', { reason: 'combo missing after confirmation' }) };
        if (localRecord) nextRecord = { ...localRecord, device: nextDevice, updatedAt: new Date().toISOString() } as UiSensorRecord;
        combo = fresh;
        compatApp = evaluateComboApplicability(nextDevice, fresh, ctx);
        if (compatApp.blocked) {
          return { ok: false, blocked: true, error: t('wiring.compatBlocked', { reasons: compatIssuesText(compatApp, 'block') || compatApp.issues.map((i) => i.code).join(', ') }) };
        }
      } catch (error) {
        return { ok: false, error: t('wiring.unconfirmedConfirmFailed', { reason: error instanceof Error ? error.message : String(error) }) };
      }
    }
    if (compatApp.level === 'review' && !options.allowReview) {
      return { ok: false, needsReview: true, error: t('wiring.compatReviewRequired', { reasons: compatIssuesText(compatApp, 'review') || compatApp.issues.map((i) => i.code).join(', ') }) };
    }
  }
  const built = buildBindingFromMapping(base, mapping, {
    preserveSensor: nextDevice,
    sensorRecord: { id: targetRecord.id, device: nextDevice },
    revisionId: options.revisionId ?? base?.revisionId,
    comboId: combo?.combo_id ?? '',
    wiringSource: options.presetId ? 'preset' : 'manual',
    wiringPresetId: options.presetId ?? base?.wiringPresetId,
    mappingId: options.mappingId ?? (options.presetId ? 'preset-' + options.presetId : 'manual')
  });
  if (!built.ok || !built.binding) return { ok: false, error: built.error ?? t('wiring.invalidMapping', { reason: '' }) };
  if (compatApp) {
    built.binding.compatLevel = compatApp.level === 'review' ? 'review' : 'allowed';
    if (compatApp.level === 'review') {
      built.binding.compatAcknowledgedUtc = new Date().toISOString();
      built.binding.compatSignature = comboApplicationSignature(compatApp);
    }
  }
  board.binding = built.binding;
  board.rawMode = false;
  if (nextRecord) {
    const idx = localSensors.findIndex((s) => s.id === nextRecord!.id);
    if (idx >= 0) localSensors.splice(idx, 1, nextRecord);
    void putSensorRecord(plain(nextRecord)).catch((error) => log('warn', t('error.io', { reason: error instanceof Error ? error.message : String(error) })));
  }
  finalizeBindingPersistence(board, built.binding);
  ensureSelection(board);
  board.viewEpoch++;
  const msg = t('wiring.applied', { points: mapping.sensorRows * mapping.sensorCols }) + (built.binding.compatLevel === 'review' ? ' · ' + t('combo.reviewAcknowledged') : '');
  log('info', board.label + ' · ' + msg + (isBindingPending(board) ? ' · ' + t('wiring.pendingBinding') : ''));
  toast('ok', msg + (isBindingPending(board) ? ' · ' + t('wiring.pendingBinding') : ''), 3200);
  return { ok: true };
}

// ---------------------------------------------------------------------------
// Recording import from files
// ---------------------------------------------------------------------------
const MAX_IMPORT_BYTES = 256 * 1024 * 1024;

export async function importRecordingFromZipFile(file: File): Promise<RecordingMeta | null> {
  try {
    if (file.size > MAX_IMPORT_BYTES) throw new Error(t('error.importLimit', { reason: 'file > ' + Math.round(MAX_IMPORT_BYTES / 1024 / 1024) + ' MiB' }));
    const bytes = await readFileBytes(file);
    const archive = readRecordingZip(bytes);
    return await persistImportedArchive(archive, file.name);
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('records.importFailed', { reason: msg }), 6500);
    log('error', t('records.importFailed', { reason: msg }));
    return null;
  }
}

export async function importRecordingFromFiles(files: File[]): Promise<RecordingMeta | null> {
  try {
    if (files.length === 0) return null;
    const zipFile = files.find((f) => /\.zip$/i.test(f.name));
    if (zipFile) return await importRecordingFromZipFile(zipFile);
    const map: Record<string, Uint8Array | string> = {};
    let total = 0;
    for (const f of files) {
      if (f.size > MAX_IMPORT_BYTES) throw new Error('file too large');
      total += f.size;
      if (total > MAX_IMPORT_BYTES) throw new Error('archive selection too large');
      const base = (f as File & { webkitRelativePath?: string }).webkitRelativePath?.split('/').pop() || f.name;
      if (['manifest.json', 'frames.bin', 'index.jsonl', 'temps.jsonl'].includes(base)) {
        map[base] = await readFileBytes(f);
      }
    }
    if (!map['manifest.json'] || !map['frames.bin'] || !map['index.jsonl']) {
      throw new Error('select manifest.json, frames.bin, index.jsonl (and temps.jsonl), or a ZIP archive');
    }
    const archive = readRecordingArchive(map);
    return await persistImportedArchive(archive, files.length === 1 ? files[0]!.name : 'selected recording files');
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('records.importFailed', { reason: msg }), 6500);
    log('error', t('records.importFailed', { reason: msg }));
    return null;
  }
}

async function persistImportedArchive(archive: Parameters<typeof importArchiveToLocal>[0], sourceName: string): Promise<RecordingMeta> {
  const { meta, frames, temps } = importArchiveToLocal(archive, sourceName.replace(/\.(zip|json|bin|jsonl)$/i, '') || 'Imported recording', sourceName);
  await putRecordingMeta(plain(meta));
  for (let i = 0; i < frames.length; i += 200) {
    await putFramesBatch(meta.blobId, frames.slice(i, i + 200));
  }
  for (let i = 0; i < temps.length; i += 200) {
    await putTempsBatch(meta.blobId, temps.slice(i, i + 200));
  }
  recordings.unshift(meta);
  log('info', t('records.importSuccess', { name: meta.name, frames: frames.length }));
  toast('ok', t('records.importSuccess', { name: meta.name, frames: frames.length }), 4200);
  return meta;
}

export async function importRecordingFromPicker(options: { zipOnly?: boolean; directory?: boolean; open?: boolean } = {}): Promise<void> {
  const files = await pickLocalFiles({ accept: options.zipOnly ? '.zip,application/zip' : '.zip,.json,.bin,.jsonl,application/zip,application/json', multiple: true, directory: options.directory });
  if (files.length === 0) return;
  const meta = await importRecordingFromFiles(files);
  // Records-tab import only adds the record to the local list (no auto-open, no overwrite).
  // "Open record…" from Welcome/Sidebar explicitly requests opening via { open: true }.
  if (meta && options.open) await openRecording(meta.id);
}

export async function openRecordingFromPicker(): Promise<void> {
  await importRecordingFromPicker({ open: true });
}

// ---------------------------------------------------------------------------
// Backup / restore
// ---------------------------------------------------------------------------
export async function exportLocalBackup(): Promise<boolean> {
  try {
    const doc = await exportBackupDocument(APP_VERSION);
    (doc as unknown as { uiSettings?: unknown }).uiSettings = plain(settings);
    const fileName = 'ArrayReader_Web_backup_' + timestampForFile() + '.json';
    triggerJsonDownload(doc, fileName);
    log('info', t('settings.backupDone', { name: fileName }));
    toast('ok', t('settings.backupDone', { name: fileName }), 4200);
    return true;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('settings.backupFailed', { reason: msg }), 6500);
    log('error', t('settings.backupFailed', { reason: msg }));
    return false;
  }
}

export async function restoreLocalBackup(file: File): Promise<boolean> {
  try {
    if (isBusyForReload()) throw new Error(t('dialog.leaveBody'));
    const text = await file.text();
    const raw = JSON.parse(text) as unknown;
    const doc = validateBackupDocument(raw);
    await restoreBackupDocument(doc);
    localSensors.splice(0, localSensors.length);
    for (const rec of doc.sensors) {
      try {
        const decoded = decodeSensorRecordFromStorage(rec);
        localSensors.push({ ...decoded.record, device: decoded.record.device as SensorDevice, builtin: false } as UiSensorRecord);
      } catch {
        // skip invalid
      }
    }
    localPresets.splice(0, localPresets.length, ...doc.wiringPresets);
    recordings.splice(0, recordings.length, ...doc.recordings);
    stopReplayTimer();
    replay.active = false;
    replay.meta = null;
    replay.frames = [];
    replay.temps = [];
    targetMode.value = 'board';
    const uiSettings = (doc as unknown as { uiSettings?: Partial<typeof settings> }).uiSettings;
    if (uiSettings && typeof uiSettings === 'object') {
      if (uiSettings.locale === 'zh' || uiSettings.locale === 'en') {
        settings.locale = uiSettings.locale;
        const { setLanguage } = await import('./ui');
        setLanguage(uiSettings.locale);
      }
      if (typeof uiSettings.fontScale === 'number') {
        const { setFontScale } = await import('./ui');
        setFontScale(uiSettings.fontScale);
      }
    }
    log('info', t('settings.restoreDone', { sensors: doc.sensors.length, records: doc.recordings.filter((r) => r.status === 'saved').length, drafts: doc.recordings.filter((r) => r.status === 'draft').length }));
    toast('ok', t('settings.restoreDone', { sensors: doc.sensors.length, records: doc.recordings.filter((r) => r.status === 'saved').length, drafts: doc.recordings.filter((r) => r.status === 'draft').length }), 5000);
    return true;
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    toast('error', t('settings.restoreFailed', { reason: msg }), 6500);
    log('error', t('settings.restoreFailed', { reason: msg }));
    return false;
  }
}

export function isBusyForReload(): boolean {
  return boards.some((b) => b.state === 'acquiring' || b.state === 'single' || b.state === 'starting' || b.state === 'stopping' || b.state === 'handshaking' || Boolean(b.activeRecordingId)) || exportTask.active || recordingBuffers.size > 0 || saveRecordDialog.open;
}

export function releasingAllForDispose(): void {
  stopReplayTimer();
  if (clockTimer !== null) clearInterval(clockTimer);
  clockTimer = null;
  for (const rt of runtimes.values()) {
    void rt.disconnect().catch(() => undefined);
  }
  runtimes.clear();
  recordingBuffers.clear();
}

export async function fetchHealthStatus(boardId: string): Promise<void> {
  const board = findBoard(boardId);
  const runtime = findRuntime(boardId);
  if (!board || !runtime) return;
  await runtime.refreshStatus();
  syncBoard(board);
}
