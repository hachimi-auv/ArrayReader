// Public entry point for the ArrayReader Web sensor-library compatibility core.
// ZH: 传感器档案互通核心公共入口。所有函数均为纯函数（不读写浏览器/本地库），便于 UI/IndexedDB 层组合。
//     桌面权威：01_通用上位机/源码/arrayreader/{sensor_library,sensor_profiles,wiring_map,array_geometry,calibration,wiring_gesture}.py
//     以及 13_网页上位机/开发提示词/04_W_传感器档案与桌面互通.md。
//
// 主要入口（按用途）：
//   - 导入/导出：parseDeviceDocument, exportDevice, exportDeviceText, createRevision, createRevisionFromUnits,
//                createDevice, createProfile, parseRevision, serializeRevision, safeParseDeviceDocument
//   - 摘要/点：  pointsDigest, normalizePoints, usableRangeFor, coverageSummary, pythonFloatRepr, sha256Hex
//   - 压力：     pressureForResistance, estimatePressure, curveForDevice, preparePressureCurve,
//                pchipSlopes, pchipValue, linearValue, convertMeasurements, describeCorrectionState
//   - 调零：     normalizeTemporaryTare, temporaryTareInactive, tareOffsetFor, applyTareToPressure, tareProblems
//   - 单位：     detectUnit, resolveUnit, resistanceToOhm/FromOhm, pressureToKpa/FromKpa
//   - 映射：     validateMapping, buildMapping, identityMapping, boardCellToSensor, sensorCellToBoard,
//                sensorPoints, mapBoardFrameToSensor, mapSensorFrameToBoard, mapSensorFrameToBoardPreservingUnused
//   - 接线预设： detectWiringDocumentKind, parseWiringPresetDocument, parseWiringSnapshotDocument,
//                exportWiringPreset, exportWiringPresetText, exportWiringSnapshot, createWiringPreset, snapshotFromMapping
//
// EN: All functions are pure (no storage/IO); UI and IndexedDB layers compose them. Desktop source is authoritative.

export * from './types';
export * from './errors';
export * from './sha256';
export * from './json';
export * from './ids';
export * from './units';
export * from './points';
export * from './device';
export * from './tare';
export * from './pressure';
export * from './mapping';
export * from './wiringPreset';
export * from './compatibility';
