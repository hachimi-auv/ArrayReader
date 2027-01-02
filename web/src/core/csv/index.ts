// Public entry point for the CSV export core (browser + Node, strict TypeScript).
// CSV 导出核心公共入口：格式化、计划、行编码、分卷、元数据、估算、下载编排与选择器辅助。
//
// Typical flow:
//   const { plan, estimate } = prepareCsvExport({ source, selection });
//   const name = defaultExportName(sourceInfo, selection.content); // base name, no .csv
//   // File System Access: pick first (direct user click), then run:
//   const dest = await pickCsvFileDestination({ suggestedName: name + '.csv' }); // null = user cancelled
//   const result = await runCsvExport({ source, selection, name, destination: dest });
//   // Browser download: collect blobs, then create links and let the user click them:
//   const blobs = createBlobDestination();
//   const result2 = await runCsvExport({ source, selection, name, destination: blobs });
//   const links = createBlobDownloadLinks(blobs);
//
// Recording -> CSV: import the desktop four-file recording / ZIP via core/recording, convert with
// createRecordingCsvSource(), then pass the returned source here.

export * from './errors';
export {
  FRAME_KEYS, UNWRAPPED_KEY, MEASURE_ORDER, WIDE_SUFFIX, LONG_COLUMN, TEMP_COLUMNS,
  QUALITY_DEFINITIONS, TIME_DEFINITIONS,
  toBigIntValue, formatOhm, formatPressure, formatRelSeconds, formatIsoUtcNs, formatHms,
  parseTimeText, parseTimeNs, coordWidth, formatCellRef, parseCellRefs,
  sanitizeFreeText, csvEscape, safeCsvCell, sanitizeFilenameComponent, stripUidLeakage,
  normalizeExportName, validateExportName, sanitizeExportName,
  defaultExportName, namingTimeInfo, utf8Encode, utf8Decode, utf8ByteLength,
} from './format';
export type { BigIntLike, ExportNameSourceInfo } from './format';
export * from './r16';
export {
  PressureModel, calibrationSummary, pchipSlopes,
} from './pressure';
export type { CalibrationSnapshotLike, CalibrationPoint } from './pressure';
export {
  CSV_EXPORT_SCHEMA, RECORDING_SCHEMA, DEFAULT_MAX_CHUNK_BYTES, DEFAULT_MAX_CHUNK_ROWS,
  DOWNLOAD_MAX_CHUNK_BYTES, EXCEL_MAX_ROWS, EXCEL_MAX_COLUMNS, SPACE_MARGIN_RATIO,
  CONTENTS, LAYOUTS, RANGE_MODES, EXTRACT_MODES, COORDINATE_SPACES,
  normalizeChunkPolicy, chunkPolicyLimits, chunkPolicyToDict, recommendedChunkPolicy,
  normalizeExtractionSpec, extractionToDict, normalizeRangeSpec, rangeToDict,
  normalizeSelection, selectionToDict,
} from './types';
export type {
  ChunkPolicy, ChunkPolicyInput, ChunkLimits, RangeSpec, RangeSpecInput,
  ExtractionSpec, ExtractionSpecInput, Selection, SelectionInput, Content, Layout,
  RangeMode, ExtractionMode, CoordinateSpace,
} from './types';
export type { Measure } from './format-types';
export {
  detectSim, detectDirection, createCurrentFrameSource,
} from './source';
export type {
  CsvIndexEntry, CsvTempEntry, CsvTempEvent, CsvSource, CurrentFrameSourceOptions,
} from './source';
export { sanitizeContextObject, gatherSensorContext, resolveExportMapping } from './mapping';
export type { ExportWarning, ResolvedMapping } from './mapping';
export {
  RangeSelector, buildPlan, buildTables, buildExcelInfo, iterateSelected, iterateSelectedEvents,
  publicSourceSummary, publicBoard, publicSession, prepassFrames, manifestDurationSeconds,
  samplePositions, nowIsoSeconds, randomHex, validateRangeGeometry,
} from './plan';
export type {
  ExportPlan, PlannedTable, ExcelInfo, SelectedHit, SelectedEventHit,
} from './plan';
export { RowBuilder, headerInfoFor, tableHeaderColumns, encodeRowLine } from './encode';
export type { EncodedFrame, TablesHeaderInfo } from './encode';
export {
  Sha256, sha256Hex, shouldRotate, oversizeWarnings, TableChunkWriter,
  planVolumeBoundaries, limitsOf,
} from './chunk';
export type {
  VolumeState, ChunkRecord, CsvVolumeSink, TableChunkWriterOptions,
} from './chunk';
export {
  buildMetadataDoc, buildStableMetadata, indexChunkRecords, metadataFileName, planDigest,
} from './metadata';
export type {
  MetadataChunk, ActualSummary, BuildMetadataArgs, StableMetadataResult,
} from './metadata';
export { estimateExport, chunksForTable } from './estimate';
export type { EstimateOptions } from './estimate';
export {
  ExportCancelToken, createBlobDestination, createBlobDownloadLinks, revokeDownloadLinks,
  triggerDownloadLink, createFileSystemFileDestination, createFileSystemDirectoryDestination,
  fileSystemAccessSupported, pickCsvFileDestination, pickCsvDirectoryDestination,
  runCsvExport, willNeedMultipleFiles, prepareCsvExport,
} from './download';
export type {
  CsvExportPhase, CsvExportProgress, CsvCleanupReport, CsvDeliverableInfo, CsvFinalizeInfo,
  CsvAbortInfo, CsvDestination, CsvExportResult, RunCsvExportOptions,
  BlobDestination, BlobDestinationOptions, BlobDeliverable, DownloadLink,
  FileSystemWritableLike, FileSystemFileHandleLike, FileSystemDirectoryHandleLike,
  FileSystemFileDestination, FileSystemDirectoryDestination, FileSystemDirectoryDestinationOptions,
} from './download';
export {
  WEB_META_SCHEMA, buildWebManifest, buildWebRecordingArchive, buildWebRecordingCsvSource,
  buildCurrentFrameCsvSource, exportWebRecordingZip, importArchiveToLocal, mappingFromManifest,
  csvMappingFromFrozen, calibrationFromFrozen, isoFromEpochUs,
} from './webSource';
export type { CurrentFrameSourceArgs } from './webSource';
