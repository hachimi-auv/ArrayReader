// Public entry point for recording format, big-int JSON and guarded ZIP transport.
// 录制格式（arrayreader.recording/1）读写的公共入口；与 CSV 核心解耦，通过 createRecordingCsvSource 对接。

export {
  parseJsonBigInts, stringifyJsonBigInts, cloneJsonLike, asBigIntOrNull, asSafeIntOrNull,
} from './json';
export type { JsonLike } from './json';
export {
  RECORDING_SCHEMA, RECORDING_CORE_FILES, PROTOCOL_DATA_KIND, PROTOCOL_HEADER_SIZE, PROTOCOL_CRC_SIZE,
  PROTOCOL_MAJOR, RecordingError, crc16Ccitt, packDataFrame, codesToPayload, payloadToCodes,
  unpackWireFrame, pickRecordingInfo, serializeIndexEntry, serializeTempEvent,
  parseIndexJsonl, parseTempsJsonl, readRecordingArchive, readRecordingZip, verifyRecordingArchive,
  RecordingWriter, archiveToFiles, archiveToZip, createRecordingCsvSource,
  recordingDurationSeconds, recordingFrameTimesSeconds, recordingIndexAtTime, recordingTempAt,
  recordingSummary,
} from './recording';
export type {
  WireFrame, RecordingIndexEntry, RecordingTempEvent, RecordingArchive, RecordingFileMap,
  ReadRecordingOptions, ReadRecordingZipOptions, RecordingContext, RecordingWriterOptions,
  RecordingAddFrameInput, RecordingAddBlobInput, RecordingWriterCounters, RecordingCsvSourceOptions,
} from './recording';
export {
  ZipGuardError, DEFAULT_ZIP_LIMITS, DEFAULT_ZIP_CREATION_LIMITS, crc32, normalizeZipPath,
  inspectZip, extractZipArchive, extractZipEntries, createZipArchive, createVolumeZip,
} from './zip';
export type {
  ZipLimits, ZipCreationLimits, ZipEntryInfo, ZipInspection, ExtractZipOptions, CreateZipOptions,
} from './zip';
export {
  ANOMALY_SATURATED_CODE, ANOMALY_OVER_RANGE_CODE, ANOMALY_INVALID_CODE, ANOMALY_RESERVED_FIRST, ANOMALY_RESERVED_LAST,
  TIMESTAMP_MEANING_GROUP_FIRST_SCAN, protocolVersionOf, emptyAnomalies, tallyFrameAnomalies,
  addFrameAnomalies, normalizeAnomalies, updateAnomalies, anomaliesFromRuntime, finishAnomalies,
  anomaliesToDict, anomaliesFromDict, profileStatusToDict, profileStatusFromDict,
  identityDocFromBoard, boardV11ToDict, boardV11FromDict, boardV11FromInfo, sessionV11ToDict, sessionV11FromDict,
} from './v11';
export type {
  AnomalyCounts, AnomalyRuntimeMetricsInput, FinishAnomaliesInput, BoardV11Fields, SessionV11Fields,
} from './v11';
