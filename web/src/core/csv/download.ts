// Download helpers: File System Access (streaming writes with backpressure) and Blob fallback.
// 下载辅助：File System Access 流式写入（等待背压与 close 成功才算保存）与浏览器 Blob 降级；
// 也提供可测试的纯编排 runCsvExport（供 UI/Worker 调用）。DOM/FS API 全部藏在接口后。
//
// 关键约束 / Key guarantees:
//  - "saved" is only reported after every volume's close()/manifest write resolved for File System Access.
//  - Blob mode only reports "download-ready"; the UI says "download initiated" after the user clicks.
//  - Cancellation is checked before/after every unit; abort only touches files created by this task.
//  - Progress/ETA comes from actual processed units/bytes; experiment duration is kept separate.
//  - Single-file FSA destination cannot create a sibling metadata JSON (browser limitation): the metadata
//    object/text is still returned in the result; multi-volume folder mode always writes manifest.json.
//  - The FSA picker must be called directly from a user gesture; pickCsv*Destination() does that and must
//    be awaited before runCsvExport; a cancelled picker returns null and must NOT fall back silently.

import { CsvExportError, errorCodeOf } from './errors';
import { TableChunkWriter, type ChunkRecord, type CsvVolumeSink } from './chunk';
import { RowBuilder } from './encode';
import { estimateExport } from './estimate';
import { normalizeExportName, utf8Encode, validateExportName } from './format';
import { buildStableMetadata, indexChunkRecords, metadataFileName, planDigest, type MetadataChunk } from './metadata';
import { buildPlan, iterateSelected, iterateSelectedEvents, nowIsoSeconds, randomHex, type ExportPlan } from './plan';
import type { CsvSource } from './source';
import { chunkPolicyLimits, normalizeSelection, recommendedChunkPolicy, type ChunkPolicyInput, type Selection, type SelectionInput } from './types';

// ---------------------------------------------------------------------------
// Cancellation & progress | ZH: 取消与进度
// ---------------------------------------------------------------------------
export class ExportCancelToken {
  private cancelledFlag = false;
  private reason: unknown = undefined;
  private readonly listeners = new Set<() => void>();

  get isCancelled(): boolean {
    return this.cancelledFlag;
  }

  cancel(reason?: unknown): void {
    if (this.cancelledFlag) return;
    this.cancelledFlag = true;
    this.reason = reason;
    for (const fn of Array.from(this.listeners)) {
      try { fn(); } catch { /* listener errors must not break cancellation */ }
    }
    this.listeners.clear();
  }

  onCancel(fn: () => void): () => void {
    if (this.cancelledFlag) {
      try { fn(); } catch { /* ignore */ }
      return () => undefined;
    }
    this.listeners.add(fn);
    return () => { this.listeners.delete(fn); };
  }

  get cancelReason(): unknown {
    return this.reason;
  }
}

export type CsvExportPhase = 'planning' | 'exporting' | 'committing' | 'done' | 'cancelled' | 'failed';

export interface CsvExportProgress {
  phase: CsvExportPhase;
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
  throughputBytesPerSec: number | null;
  etaMs: number | null;
  message: string;
}

export interface CsvCleanupReport {
  cleaned: boolean;
  removed: string[];
  failed: Array<{ name: string; error: string }>;
  note: string;
}

export interface CsvDeliverableInfo {
  fileName: string;
  role: 'csv' | 'metadata' | 'manifest';
  bytes: number;
}

export interface CsvFinalizeInfo {
  /** Map of original volume file names (as opened) to final relative output names. */
  finalVolumes: Array<{ originalFileName: string; fileName: string }>;
  singleFile: boolean;
}

export interface CsvAbortInfo {
  createdFiles: string[];
  closedFiles: string[];
  activeFile: string | null;
}

/** Destination abstraction: FSA file/folder or in-memory Blob collector. */
export interface CsvDestination {
  readonly kind: 'file-system' | 'browser-download';
  readonly mode: 'single-file' | 'directory' | 'auto';
  /** UI-safe description (never an absolute local path). */
  readonly label: string;
  openVolume(fileName: string, info: { table: number; part: number }): Promise<CsvVolumeSink>;
  /** Write metadata/manifest (not supported by single-file FSA destinations). */
  writeAuxFile?(fileName: string, bytes: Uint8Array): Promise<void>;
  /** After all volumes and aux files are written; e.g. build Blob URLs / remap single-file name. */
  finalize?(info: CsvFinalizeInfo): Promise<void>;
  /** Best-effort cleanup of only files created by this task on cancel/failure. */
  abort?(info: CsvAbortInfo): Promise<CsvCleanupReport>;
  /** Non-CSV deliverables known only after finalize (Blob destination). */
  deliverables?(): CsvDeliverableInfo[];
  /** Optional actual free bytes if the host can know it (FSA cannot reliably); used for estimate only. */
  freeBytes?(): Promise<number | null> | number | null;
}

// ---------------------------------------------------------------------------
// Blob fallback destination | ZH: 浏览器下载降级
// ---------------------------------------------------------------------------
export interface BlobDeliverable {
  fileName: string;
  role: 'csv' | 'metadata' | 'manifest';
  mime: string;
  blob: Blob;
  bytes: number;
}

export interface BlobDestinationOptions {
  /** MIME for CSV blobs (default "text/csv;charset=utf-8"). */
  csvMime?: string;
  /** Optional clock used only for file metadata; not required. */
  now?: () => number;
}

export interface BlobDestination extends CsvDestination {
  readonly kind: 'browser-download';
  readonly mode: 'auto';
  /** Final blobs after a successful run (empty before finalize or after abort). */
  getBlobs(): BlobDeliverable[];
  /** Clear collected bytes after the UI has finished downloading (releases memory). */
  dispose(): void;
}

interface CollectedVolume {
  originalFileName: string;
  fileName: string;
  table: number;
  part: number;
  parts: Uint8Array[];
  bytes: number;
  closed: boolean;
  aborted: boolean;
}

/**
 * Browser-download strategy: bounded in-memory volumes (recommended 32 MiB each) collected as
 * Blob parts. Nothing is written to disk by this destination; after a successful run the UI gets
 * download links and MUST tell the user "download initiated", never "saved to <path>".
 */
export function createBlobDestination(options: BlobDestinationOptions = {}): BlobDestination {
  const csvMime = options.csvMime ?? 'text/csv;charset=utf-8';
  const volumes: CollectedVolume[] = [];
  const volumeByOriginal = new Map<string, CollectedVolume>();
  const auxFiles = new Map<string, { fileName: string; role: 'metadata' | 'manifest'; bytes: Uint8Array }>();
  let committed = false;
  let disposed = false;
  let active: CollectedVolume | null = null;

  const destination: BlobDestination = {
    kind: 'browser-download',
    mode: 'auto',
    label: 'browser download (Blob)',
    async openVolume(fileName: string, info: { table: number; part: number }): Promise<CsvVolumeSink> {
      if (committed || disposed) throw new CsvExportError('internal_error', 'blob destination already finalized');
      const vol: CollectedVolume = {
        originalFileName: fileName, fileName, table: info.table, part: info.part,
        parts: [], bytes: 0, closed: false, aborted: false,
      };
      volumes.push(vol);
      volumeByOriginal.set(fileName, vol);
      active = vol;
      return {
        async write(bytes: Uint8Array): Promise<void> {
          if (vol.aborted || vol.closed) throw new CsvExportError('internal_error', 'write to closed/cancelled blob volume');
          vol.parts.push(bytes);
          vol.bytes += bytes.length;
        },
        async close(): Promise<void> {
          if (vol.aborted) throw new CsvExportError('cancelled', 'blob volume was aborted');
          if (vol.closed) return;
          vol.closed = true;
          if (active === vol) active = null;
        },
        async abort(): Promise<void> {
          vol.aborted = true;
          vol.parts = [];
          vol.bytes = 0;
          if (active === vol) active = null;
        },
      };
    },
    async writeAuxFile(fileName: string, bytes: Uint8Array): Promise<void> {
      if (committed || disposed) throw new CsvExportError('internal_error', 'blob destination already finalized');
      auxFiles.set(fileName, {
        fileName, role: fileName === 'manifest.json' ? 'manifest' : 'metadata',
        bytes: bytes.slice(),
      });
    },
    async finalize(info: CsvFinalizeInfo): Promise<void> {
      const mapping = new Map(info.finalVolumes.map((v) => [v.originalFileName, v.fileName]));
      for (const vol of volumes) {
        if (vol.aborted) continue;
        vol.fileName = mapping.get(vol.originalFileName) ?? vol.fileName;
      }
      committed = true;
    },
    async abort(_info: CsvAbortInfo): Promise<CsvCleanupReport> {
      const removed: string[] = [];
      for (const vol of volumes) {
        if (!vol.aborted && (vol.closed || vol.parts.length > 0)) removed.push(vol.fileName);
        vol.aborted = true;
        vol.parts = [];
        vol.bytes = 0;
      }
      for (const name of auxFiles.keys()) removed.push(name);
      auxFiles.clear();
      active = null;
      return {
        cleaned: true, removed, failed: [],
        note: 'browser download blobs are memory-only; nothing was written to disk by this task',
      };
    },
    deliverables(): CsvDeliverableInfo[] {
      if (!committed) return [];
      const out: CsvDeliverableInfo[] = [];
      for (const vol of volumes) {
        if (!vol.aborted) out.push({ fileName: vol.fileName, role: 'csv', bytes: vol.bytes });
      }
      for (const aux of auxFiles.values()) out.push({ fileName: aux.fileName, role: aux.role, bytes: aux.bytes.length });
      return out;
    },
    getBlobs(): BlobDeliverable[] {
      if (!committed || disposed) return [];
      const out: BlobDeliverable[] = [];
      for (const vol of volumes) {
        if (vol.aborted) continue;
        const blob = new Blob(vol.parts as unknown as BlobPart[], { type: csvMime });
        out.push({ fileName: vol.fileName, role: 'csv', mime: csvMime, blob, bytes: vol.bytes });
      }
      for (const aux of auxFiles.values()) {
        const mime = 'application/json;charset=utf-8';
        out.push({ fileName: aux.fileName, role: aux.role, mime, blob: new Blob([aux.bytes as unknown as BlobPart], { type: mime }), bytes: aux.bytes.length });
      }
      return out;
    },
    dispose(): void {
      disposed = true;
      volumes.length = 0;
      auxFiles.clear();
      active = null;
      committed = false;
    },
  };
  return destination;
}

export interface DownloadLink {
  fileName: string;
  role: 'csv' | 'metadata' | 'manifest';
  bytes: number;
  url: string;
  blob: Blob;
  /** Revoke the object URL only after the user has had a chance to download; safe to call repeatedly. */
  revoke(): void;
}

/**
 * Materialise object URLs for Blob deliverables. Keep the returned links alive until the download
 * has been initiated/saved; call revoke() (each link or revokeDownloadLinks) at an appropriate time.
 * Does NOT auto-click links or auto-download dozens of files.
 */
export function createBlobDownloadLinks(
  destination: BlobDestination,
  options: { createObjectURL?: (blob: Blob) => string; revokeObjectURL?: (url: string) => void } = {},
): DownloadLink[] {
  const create = options.createObjectURL ?? (typeof URL !== 'undefined' && typeof URL.createObjectURL === 'function'
    ? (b: Blob) => URL.createObjectURL(b) : null);
  const revoke = options.revokeObjectURL ?? (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function'
    ? (u: string) => URL.revokeObjectURL(u) : null);
  if (!create || !revoke) throw new CsvExportError('object_url_unavailable', 'URL.createObjectURL is unavailable in this environment');
  const links: DownloadLink[] = [];
  for (const item of destination.getBlobs()) {
    const url = create(item.blob);
    let revoked = false;
    links.push({
      fileName: item.fileName, role: item.role, bytes: item.bytes, url, blob: item.blob,
      revoke() {
        if (revoked) return;
        revoked = true;
        try { revoke(url); } catch { /* ignore */ }
      },
    });
  }
  return links;
}

export function revokeDownloadLinks(links: DownloadLink[]): void {
  for (const link of links) link.revoke();
}

/**
 * Convenience for plain browser download: click a temporary anchor with the download attribute.
 * The browser decides where to save; callers must say "download initiated" not "saved to <path>".
 */
export function triggerDownloadLink(link: Pick<DownloadLink, 'url' | 'fileName'>, doc: Document | null = typeof document !== 'undefined' ? document : null): boolean {
  if (!doc) return false;
  const a = doc.createElement('a');
  a.href = link.url;
  a.download = link.fileName;
  a.rel = 'noopener';
  a.style.display = 'none';
  doc.body.appendChild(a);
  a.click();
  doc.body.removeChild(a);
  return true;
}

// ---------------------------------------------------------------------------
// File System Access destination | ZH: 文件系统访问策略
// ---------------------------------------------------------------------------
/** Structural subset of FileSystemWritableFileStream (kept local so core stays DOM-typing light). */
export interface FileSystemWritableLike {
  write(data: Uint8Array | ArrayBuffer | Blob | string): Promise<void>;
  close(): Promise<void>;
  abort(reason?: unknown): Promise<void>;
}

export interface FileSystemFileHandleLike {
  readonly name?: string;
  createWritable(options?: { keepExistingData?: boolean }): Promise<FileSystemWritableLike>;
}

export interface FileSystemDirectoryHandleLike {
  readonly name?: string;
  getFileHandle(name: string, options?: { create?: boolean }): Promise<FileSystemFileHandleLike>;
  getDirectoryHandle?(name: string, options?: { create?: boolean }): Promise<FileSystemDirectoryHandleLike>;
  removeEntry?(name: string, options?: { recursive?: boolean }): Promise<void>;
}

export interface FileSystemDirectoryDestinationOptions {
  /**
   * Optional leaf folder to create inside the user-selected directory (desktop-style independent
   * output folder, e.g. the export name). Existing folder -> target_exists (never overwritten).
   * When omitted, part files + manifest.json are written directly into the selected folder and any
   * pre-existing target file causes target_exists without truncation.
   */
  directoryName?: string;
}

function isNotFoundError(error: unknown): boolean {
  return Boolean(error && typeof error === 'object' && String((error as { name?: unknown }).name ?? '') === 'NotFoundError');
}

export interface FileSystemFileDestination extends CsvDestination {
  readonly kind: 'file-system';
  readonly mode: 'single-file';
  readonly fileName: string;
}

export interface FileSystemDirectoryDestination extends CsvDestination {
  readonly kind: 'file-system';
  readonly mode: 'directory';
}

/**
 * Single-file File System Access destination (from showSaveFilePicker). Writes through
 * FileSystemWritableFileStream; close() commits atomically in browsers. Only one CSV file is
 * allowed: if the export needs more volumes, runCsvExport fails with multiple_volumes_required
 * before overwriting the target again (use a directory destination or browser download instead).
 * Browser limitation: a sibling metadata JSON cannot be created; metadata is returned in the result.
 */
export function createFileSystemFileDestination(fileHandle: FileSystemFileHandleLike, fileName?: string): FileSystemFileDestination {
  const finalName = fileName || fileHandle.name || 'export.csv';
  let opened = false;
  let activeWritable: FileSystemWritableLike | null = null;
  let activeClosed = false;
  let totalBytes = 0;
  const destination: FileSystemFileDestination = {
    kind: 'file-system',
    mode: 'single-file',
    label: finalName,
    fileName: finalName,
    async openVolume(name: string, _info: { table: number; part: number }): Promise<CsvVolumeSink> {
      if (opened) throw new CsvExportError('multiple_volumes_required', 'single-file destination received more than one volume');
      opened = true;
      const writable = await fileHandle.createWritable();
      activeWritable = writable;
      activeClosed = false;
      return {
        async write(bytes: Uint8Array): Promise<void> {
          await writable.write(bytes);
          totalBytes += bytes.length;
        },
        async close(): Promise<void> {
          // Only mark saved after the browser's close/commit succeeds.
          await writable.close();
          activeClosed = true;
          activeWritable = null;
        },
        async abort(reason?: unknown): Promise<void> {
          try { await writable.abort(reason); } catch { /* best effort; uncommitted data discarded */ }
          activeWritable = null;
          activeClosed = false;
        },
      };
    },
    async abort(_info: CsvAbortInfo): Promise<CsvCleanupReport> {
      const removed: string[] = [];
      const failed: Array<{ name: string; error: string }> = [];
      if (activeWritable !== null) {
        try { await activeWritable.abort(new CsvExportError('cancelled', 'export cancelled')); } catch (error) {
          failed.push({ name: finalName, error: String(error) });
        }
        activeWritable = null;
      }
      // A committed file cannot be rolled back through the file handle API.
      return {
        cleaned: activeClosed === false,
        removed,
        failed,
        note: activeClosed
          ? 'the CSV file had already been closed; it was not deleted'
          : 'uncommitted FileSystemWritableFileStream data was aborted; the browser may still show a 0-byte file for a newly created target',
      };
    },
    deliverables(): CsvDeliverableInfo[] {
      return activeClosed ? [{ fileName: finalName, role: 'csv', bytes: totalBytes }] : [];
    },
  };
  return destination;
}

/**
 * Directory File System Access destination (from showDirectoryPicker). With directoryName it creates
 * an independent leaf folder inside the selected folder (desktop-style, refuses if it already exists);
 * without it writes part files + manifest.json directly into the selected folder (refuses existing
 * target files, never truncates/overwrites them). manifest.json is written last. On cancel/failure it
 * best-effort removes only files/folder it created itself and reports what could not be removed.
 */
export function createFileSystemDirectoryDestination(
  dirHandle: FileSystemDirectoryHandleLike,
  options: FileSystemDirectoryDestinationOptions = {},
): FileSystemDirectoryDestination {
  const exportDirName = String(options.directoryName ?? '').trim().replace(/^[ .]+|[ .]+$/g, '');
  if (exportDirName.includes('/') || exportDirName.includes('\\') || exportDirName === '.' || exportDirName === '..') {
    throw new CsvExportError('invalid_name', 'directoryName must be a single folder name');
  }
  let root: FileSystemDirectoryHandleLike = dirHandle;
  let rootCreated = false;
  const createdFiles: string[] = [];
  const createdSet = new Set<string>();
  const closedFiles: string[] = [];
  const fileBytes = new Map<string, number>();
  let activeWritable: FileSystemWritableLike | null = null;
  let activeFileName: string | null = null;
  let activeClosed = false;

  const logicalName = (name: string): string => (exportDirName ? exportDirName + '/' + name : name);

  async function ensureRoot(): Promise<FileSystemDirectoryHandleLike> {
    if (!exportDirName) return dirHandle;
    if (rootCreated) return root;
    if (typeof dirHandle.getDirectoryHandle !== 'function') {
      throw new CsvExportError('directory_create_unsupported', 'this browser cannot create a subfolder in the selected directory; choose a folder destination without directoryName or an empty folder');
    }
    let exists = false;
    try {
      await dirHandle.getDirectoryHandle(exportDirName, { create: false });
      exists = true;
    } catch (error) {
      if (!isNotFoundError(error)) throw error;
    }
    if (exists) {
      throw new CsvExportError('target_exists', 'a folder named ' + JSON.stringify(exportDirName) + ' already exists in the selected folder; nothing was overwritten (choose another name or folder)', { suggested_name: exportDirName });
    }
    root = await dirHandle.getDirectoryHandle(exportDirName, { create: true });
    rootCreated = true;
    return root;
  }

  async function fileExists(name: string): Promise<boolean> {
    try {
      await root.getFileHandle(name, { create: false });
      return true;
    } catch (error) {
      if (isNotFoundError(error)) return false;
      throw error;
    }
  }

  async function removeOwnFile(name: string): Promise<void> {
    if (!createdSet.has(name)) return;
    if (typeof root.removeEntry !== 'function') throw new Error('removeEntry is unavailable');
    await root.removeEntry(name);
    createdSet.delete(name);
  }

  const destination: FileSystemDirectoryDestination = {
    kind: 'file-system',
    mode: 'directory',
    label: exportDirName ? 'selected folder / ' + exportDirName : 'selected folder',
    async openVolume(fileName: string, _info: { table: number; part: number }): Promise<CsvVolumeSink> {
      const dir = await ensureRoot();
      if (createdSet.has(fileName)) throw new CsvExportError('target_exists', 'refusing to overwrite a file created by this export: ' + fileName);
      if (await fileExists(fileName)) {
        throw new CsvExportError('target_exists', 'refusing to overwrite an existing file in the selected folder: ' + logicalName(fileName) + '; nothing was overwritten', { file: logicalName(fileName) });
      }
      const handle = await dir.getFileHandle(fileName, { create: true });
      createdFiles.push(fileName);
      createdSet.add(fileName);
      fileBytes.set(fileName, 0);
      const writable = await handle.createWritable();
      activeWritable = writable;
      activeFileName = fileName;
      activeClosed = false;
      return {
        async write(bytes: Uint8Array): Promise<void> {
          await writable.write(bytes);
          fileBytes.set(fileName, (fileBytes.get(fileName) ?? 0) + bytes.length);
        },
        async close(): Promise<void> {
          await writable.close();
          activeClosed = true;
          activeWritable = null;
          activeFileName = null;
          closedFiles.push(fileName);
        },
        async abort(reason?: unknown): Promise<void> {
          // Keep the file in createdSet so destination.abort reports and removes it together
          // with every other task-created file (including already-closed volumes).
          try { await writable.abort(reason); } catch { /* best effort */ }
          activeWritable = null;
          activeClosed = false;
          activeFileName = null;
        },
      };
    },
    async writeAuxFile(fileName: string, bytes: Uint8Array): Promise<void> {
      const dir = await ensureRoot();
      if (createdSet.has(fileName)) throw new CsvExportError('target_exists', 'refusing to overwrite a file created by this export: ' + fileName);
      if (await fileExists(fileName)) {
        throw new CsvExportError('target_exists', 'refusing to overwrite an existing file in the selected folder: ' + logicalName(fileName) + '; nothing was overwritten', { file: logicalName(fileName) });
      }
      const handle = await dir.getFileHandle(fileName, { create: true });
      createdFiles.push(fileName);
      createdSet.add(fileName);
      fileBytes.set(fileName, 0);
      const writable = await handle.createWritable();
      try {
        await writable.write(bytes);
        fileBytes.set(fileName, bytes.length);
        await writable.close();
        closedFiles.push(fileName);
      } catch (error) {
        try { await writable.abort(error); } catch { /* ignore */ }
        throw error;
      }
    },
    async finalize(): Promise<void> {
      // manifest.json is already written by runCsvExport via writeAuxFile; nothing to rename.
    },
    async abort(_info: CsvAbortInfo): Promise<CsvCleanupReport> {
      const removed: string[] = [];
      const failed: Array<{ name: string; error: string }> = [];
      if (activeWritable !== null) {
        try { await activeWritable.abort(new CsvExportError('cancelled', 'export cancelled')); } catch { /* ignore */ }
        activeWritable = null;
        activeFileName = null;
        activeClosed = false;
      }
      // Remove only files created by this task (parts + manifest); never touch pre-existing files.
      for (const name of Array.from(createdSet)) {
        try {
          await removeOwnFile(name);
          removed.push(logicalName(name));
        } catch (error) {
          failed.push({ name: logicalName(name), error: String(error) });
        }
      }
      // Remove the leaf folder only if this task created it.
      if (rootCreated && exportDirName) {
        try {
          if (typeof dirHandle.removeEntry !== 'function') throw new Error('removeEntry is unavailable');
          await dirHandle.removeEntry(exportDirName, { recursive: true });
          removed.push(exportDirName + '/');
          rootCreated = false;
        } catch (error) {
          failed.push({ name: exportDirName + '/', error: String(error) });
        }
      }
      return {
        cleaned: failed.length === 0,
        removed,
        failed,
        note: failed.length === 0
          ? 'removed only files/folder created by this export task from the selected folder'
          : 'some files/folder created by this export task could not be removed; they are listed in failed (no pre-existing files were touched)',
      };
    },
    deliverables(): CsvDeliverableInfo[] {
      return createdFiles.filter((n) => createdSet.has(n)).map((fileName) => ({
        fileName: logicalName(fileName),
        role: fileName === 'manifest.json' ? 'manifest' : fileName.endsWith('.json') ? 'metadata' : 'csv',
        bytes: fileBytes.get(fileName) ?? 0,
      }));
    },
  };
  return destination;
}

// ---------------------------------------------------------------------------
// Pickers | ZH: 原生选择器（必须在用户手势中直接调用）
// ---------------------------------------------------------------------------
interface PickerGlobal {
  showSaveFilePicker?: (options?: Record<string, unknown>) => Promise<FileSystemFileHandleLike>;
  showDirectoryPicker?: (options?: Record<string, unknown>) => Promise<FileSystemDirectoryHandleLike>;
}

function pickerGlobal(): PickerGlobal {
  return globalThis as unknown as PickerGlobal;
}

/** Whether showSaveFilePicker/showDirectoryPicker are exposed (secure context + supporting browser). */
export function fileSystemAccessSupported(): boolean {
  const g = pickerGlobal();
  return typeof g.showSaveFilePicker === 'function' && typeof g.showDirectoryPicker === 'function';
}

function isPickerCancel(error: unknown): boolean {
  return Boolean(error && typeof error === 'object' && String((error as { name?: unknown }).name ?? '') === 'AbortError');
}

/**
 * Call showSaveFilePicker for a single CSV file. MUST be invoked directly from a user click
 * (before any long-running work). Returns null if the user cancelled; never silently falls back to
 * browser download. Throws CsvExportError("picker_unavailable") if unsupported.
 */
export async function pickCsvFileDestination(options: { suggestedName?: string } = {}): Promise<FileSystemFileDestination | null> {
  const g = pickerGlobal();
  if (typeof g.showSaveFilePicker !== 'function') {
    throw new CsvExportError('picker_unavailable', 'File System Access (showSaveFilePicker) is unavailable in this browser/context; use browser download');
  }
  const suggestedName = options.suggestedName ?? 'ArrayReader_export.csv';
  try {
    const handle = await g.showSaveFilePicker({
      suggestedName: suggestedName.toLowerCase().endsWith('.csv') ? suggestedName : suggestedName + '.csv',
      types: [{ description: 'CSV text', accept: { 'text/csv': ['.csv'] } }],
    });
    const fileName = handle.name || (suggestedName.toLowerCase().endsWith('.csv') ? suggestedName : suggestedName + '.csv');
    return createFileSystemFileDestination(handle, fileName);
  } catch (error) {
    if (isPickerCancel(error)) return null;
    throw error;
  }
}

/**
 * Call showDirectoryPicker for a multi-volume CSV directory. MUST be invoked directly from a user
 * click. Returns null if the user cancelled. Throws CsvExportError("picker_unavailable") if unsupported.
 */
export async function pickCsvDirectoryDestination(options: { id?: string; directoryName?: string } = {}): Promise<FileSystemDirectoryDestination | null> {
  const g = pickerGlobal();
  if (typeof g.showDirectoryPicker !== 'function') {
    throw new CsvExportError('picker_unavailable', 'File System Access (showDirectoryPicker) is unavailable in this browser/context; use browser download');
  }
  try {
    const handle = await g.showDirectoryPicker({ id: options.id ?? 'arrayreader-csv-export', mode: 'readwrite' });
    return createFileSystemDirectoryDestination(handle, { directoryName: options.directoryName });
  } catch (error) {
    if (isPickerCancel(error)) return null;
    throw error;
  }
}

// ---------------------------------------------------------------------------
// Orchestration | ZH: 导出编排
// ---------------------------------------------------------------------------
export interface RunCsvExportOptions {
  source: CsvSource;
  selection: SelectionInput | Selection;
  /** Base export name without extension (validated as desktop _validate_export_name). */
  name: string;
  destination: CsvDestination;
  plan?: ExportPlan;
  signal?: AbortSignal;
  cancelToken?: ExportCancelToken;
  /** Monotonic clock in milliseconds (tests inject). Default performance.now()/Date.now(). */
  now?: () => number;
  /** Wall clock for exported_utc (tests inject). Default Date.now(). */
  wallNow?: () => number;
  onProgress?: (progress: CsvExportProgress) => void;
  /** Emit progress every N units (default 32; 1 = every unit). */
  progressEvery?: number;
  /** Compute per-volume SHA-256 for manifest parity (default true). */
  hash?: boolean;
  /** Precomputed estimate; otherwise estimateExport() is run (can be disabled with estimate:null). */
  estimate?: Record<string, unknown> | null;
  /** Compute estimate automatically (default true). */
  computeEstimate?: boolean;
  /**
   * Yield to the event loop every N units. Default 0: run exports in a Worker (preferred) or rely on
   * awaited sink writes. When set for a UI-thread export, yields a macrotask via setTimeout(0) so
   * rendering/input/cancellation are not starved; choose N to bound input latency vs. timer overhead.
   */
  yieldEvery?: number;
  /** Optional timezone offset used only for metadata naming_time_zone. */
  namingTimeZoneOffsetMinutes?: number;
  /** Test/host hook fired after each unit (e.g. simulate cancel). */
  afterUnit?: (info: { unitsDone: number; frameIndex: number | null }) => void | Promise<void>;
}

export interface CsvExportResult {
  ok: boolean;
  code: string;
  status: 'saved' | 'download-ready' | 'cancelled' | 'failed';
  saved: boolean;
  cancelled: boolean;
  message: string;
  name: string;
  mode: 'single_file' | 'directory';
  export_id: string;
  exported_utc: string;
  kind: 'file-system' | 'browser-download';
  frames: number;
  data_rows: number;
  chunks: MetadataChunk[];
  outputs: CsvDeliverableInfo[];
  bytes_written: number;
  total_bytes: number;
  metadata_bytes: number;
  elapsed_s: number;
  experiment_duration_s: number | null;
  estimate: Record<string, unknown> | null;
  actual: Record<string, unknown> | null;
  metadata: Record<string, unknown> | null;
  /** Serialized metadata/manifest text (also for single-file FSA where no sibling file can be written). */
  metadata_text: string | null;
  warnings: Array<Record<string, unknown>>;
  plan_digest: Record<string, unknown> | null;
  cleanup?: CsvCleanupReport;
  details?: Record<string, unknown>;
  /** Round 3 measured phase timings (ms, real monotonic clock) for performance evidence. */
  perf?: Record<string, number | null>;
}

class ExportCancelledError extends Error {
  constructor() {
    super('export cancelled');
    this.name = 'ExportCancelledError';
  }
}

function defaultNow(): number {
  if (typeof performance !== 'undefined' && typeof performance.now === 'function') return performance.now();
  return Date.now();
}

/** Create a chunk policy recommendation for the chosen delivery strategy. */
export { recommendedChunkPolicy };
export type { ChunkPolicyInput };

/**
 * Run a complete CSV export to the given destination (File System Access or Blob collector).
 * Never throws for expected export errors: always resolves with ok=false + stable code/message and
 * honest partial/cleanup information. "saved" is returned only for a File System Access run where
 * every volume close and the manifest write resolved; Blob runs resolve "download-ready".
 */
export async function runCsvExport(options: RunCsvExportOptions): Promise<CsvExportResult> {
  const now = options.now ?? defaultNow;
  const perfNow = defaultNow;
  const wallNow = options.wallNow ?? (() => Date.now());
  const started = now();
  const perfStarted = perfNow();
  let perfPlanEstimateMs = 0;
  let perfEncodeMs = 0;
  let perfWriterAddMs = 0;
  let perfLoopEnd = 0;
  const exportId = randomHex(16);
  const destination = options.destination;
  const sel = normalizeSelection(options.selection);
  let plan: ExportPlan | null = options.plan ?? null;
  let builder: RowBuilder | null = null;
  let estimate: Record<string, unknown> | null = null;
  let normalizedName = '';
  let metadataEnabled = false;
  let metadataFile = '';
  let metadataText: string | null = null;
  let metadataDoc: Record<string, unknown> | null = null;
  let actual: Record<string, unknown> | null = null;
  let warnings: Array<Record<string, unknown>> = [];
  let framesDone = 0;
  let dataRowsDone = 0;
  let unitsTotal = 0;
  let dataRowsTotal = 0;
  let bytesWritten = 0;
  let bytesEstimated: number | null = null;
  let volumesEstimate: number | null = null;
  let volumesDone = 0;
  let currentVolume = 0;
  let currentFile = '';
  let phase: CsvExportPhase = 'planning';
  let exportMode: 'single_file' | 'directory' = 'single_file';
  const writers: TableChunkWriter[] = [];
  const recordsPerTable: ChunkRecord[][] = [];
  let firstUnitDone = false;
  const token = options.cancelToken ?? new ExportCancelToken();
  let abortListener: (() => void) | null = null;
  if (options.signal) {
    const signal = options.signal;
    if (signal.aborted) token.cancel(signal.reason);
    else {
      abortListener = () => token.cancel(signal.reason);
      signal.addEventListener('abort', abortListener, { once: true });
    }
  }
  const isCancelled = (): boolean => token.isCancelled || Boolean(options.signal?.aborted);
  const checkCancel = (): void => {
    if (isCancelled()) throw new ExportCancelledError();
  };
  const progressEvery = Math.max(1, Math.trunc(options.progressEvery ?? 32));
  const yieldEvery = Math.max(0, Math.trunc(options.yieldEvery ?? 0));
  const hashEnabled = options.hash !== false;

  const emit = (force = false): void => {
    if (!force && !firstUnitDone && framesDone === 0) return;
    if (!force && progressEvery > 1 && framesDone > 0 && framesDone % progressEvery !== 0 && framesDone !== unitsTotal) return;
    if (!options.onProgress) return;
    const elapsedMs = Math.max(0, now() - started);
    let throughput: number | null = null;
    let etaMs: number | null = null;
    if (elapsedMs > 50 && bytesWritten > 0) {
      throughput = bytesWritten / (elapsedMs / 1000);
      if (bytesEstimated !== null && bytesEstimated > 0) {
        etaMs = Math.max(0, Math.round(((bytesEstimated - bytesWritten) / throughput) * 1000));
      }
    }
    try {
      options.onProgress({
        phase, framesDone, framesTotal: unitsTotal, dataRowsDone, dataRowsTotal,
        bytesWritten, bytesEstimated, volumesDone, currentVolume, volumesEstimate, currentFile,
        elapsedMs: Math.round(elapsedMs), throughputBytesPerSec: throughput === null ? null : Math.round(throughput),
        etaMs, message: '',
      });
    } catch { /* progress callback errors must not abort export */ }
  };

  const addWarning = (w: Record<string, unknown>): void => {
    const key = String(w.code) + ':' + String(w.table ?? '');
    if (!warnings.some((x) => String(x.code) + ':' + String(x.table ?? '') === key)) warnings.push(w);
  };

  let cleanup: CsvCleanupReport | undefined;
  let failureDetails: Record<string, unknown> | undefined;
  let failureCode = 'error';
  let failureMessage = '';
  let cancelled = false;
  let metadataWritten = false;
  let createdFiles: string[] = [];
  let closedFiles: string[] = [];

  const collectWriterState = (): void => {
    createdFiles = Array.from(new Set(writers.flatMap((w) => w.recordsSoFar.map((r) => r.file))));
    closedFiles = [...createdFiles];
  };

  try {
    if (isCancelled()) throw new ExportCancelledError();
    // ---- Preflight ----
    normalizedName = normalizeExportName(options.name);
    const nameCheck = validateExportName(normalizedName);
    if (!nameCheck.ok) throw new CsvExportError('invalid_name', nameCheck.message);
    // For a picked single file the browser-selected filename is authoritative: if the user renamed
    // the file in the native save dialog, metadata/output names follow the actual target file.
    if (destination.mode === 'single-file') {
      const destFile = (destination as { fileName?: unknown }).fileName;
      if (typeof destFile === 'string' && destFile.trim()) {
        const fromDest = normalizeExportName(destFile);
        if (fromDest) {
          const destCheck = validateExportName(fromDest);
          if (!destCheck.ok) throw new CsvExportError('invalid_name', destCheck.message);
          normalizedName = fromDest;
        }
      }
    }
    if (sel.content === 'frame' && sel.layout === 'matrix' && sel.extraction.mode !== 'none') {
      throw new CsvExportError('invalid_extraction', 'extraction does not apply to a single-frame export');
    }
    plan = plan ?? buildPlan(options.source, sel);
    builder = new RowBuilder(plan, options.source);
    unitsTotal = plan.output_frames;
    dataRowsTotal = plan.data_rows;
    // Runtime warnings only; plan.warnings are prepended when building metadata/result.
    if (plan.excel.any_warning && !sel.excel_ack) {
      throw new CsvExportError('excel_limit_ack_required', 'export exceeds Excel worksheet limits; explicit confirmation is required', { excel: plan.excel });
    }
    if (destination.mode === 'single-file' && plan.table_count > 1) {
      throw new CsvExportError('multiple_files_required', 'this export produces ' + plan.table_count + ' tables; choose a folder destination or browser download instead of a single file');
    }
    if (options.computeEstimate !== false && options.estimate === undefined) {
      let free: number | null = null;
      try { free = destination.freeBytes ? await destination.freeBytes() : null; } catch { free = null; }
      const est = estimateExport(plan, builder, options.source, { freeBytes: free });
      estimate = est;
    } else {
      estimate = options.estimate ?? null;
    }
    if (estimate) {
      bytesEstimated = typeof estimate.estimated_bytes === 'number' ? estimate.estimated_bytes : null;
      volumesEstimate = typeof estimate.estimated_chunks === 'number' ? estimate.estimated_chunks : null;
    }
    perfPlanEstimateMs = perfNow() - perfStarted;
    checkCancel();
    // Emit an initial planning snapshot (total units/rows known, no bytes written yet).
    phase = 'planning';
    emit(true);
    // ---- Writers ----
    const singleFileName = destination.mode === 'single-file' ? normalizedName + '.csv' : null;
    const maxVolumes = destination.mode === 'single-file' ? 1 : Number.MAX_SAFE_INTEGER;
    const openVolume = async (fileName: string, part: number, tableIdx: number): Promise<CsvVolumeSink> => {
      createdFiles.push(fileName);
      currentFile = fileName;
      currentVolume = Math.max(currentVolume, part);
      return destination.openVolume(fileName, { table: tableIdx + 1, part });
    };
    // Limits computed from the normalized chunk policy.
    const limitsObj = chunkPolicyLimits(plan.selection.chunks);
    for (let ti = 0; ti < plan.tables.length; ti++) {
      const table = plan.tables[ti];
      if (!table) continue;
      const tableIndex = ti + 1;
      const writer = new TableChunkWriter({
        tableIndex,
        tableCount: plan.tables.length,
        table,
        limits: limitsObj,
        openVolume: (fileName, part) => openVolume(fileName, part, ti),
        singleFileName,
        hash: hashEnabled,
        maxVolumes,
        onBytesWritten: (n) => { bytesWritten += n; },
      });
      writers.push(writer);
    }
    phase = 'exporting';
    emit(true);
    checkCancel();

    const yieldIfNeeded = async (unitsDone: number): Promise<void> => {
      // Round 3: always yield a real macrotask. scheduler.yield() continuations can starve DevTools/CDP
      // evaluate and input acks while a long export runs, which made the Cancel button unusable during a
      // full-width export. setTimeout(0) lets progress rendering, user input and cancellation run between chunks.
      if (yieldEvery > 0 && unitsDone % yieldEvery === 0) {
        await new Promise<void>((resolve) => setTimeout(resolve, 0));
      }
    };

    if (plan.content === 'temperature') {
      const writer = writers[0];
      if (!writer) throw new CsvExportError('internal_error', 'temperature writer missing');
      for (const hit of iterateSelectedEvents(options.source, plan)) {
        checkCancel();
        const tEnc0 = perfNow();
        const enc = builder.encodeEvent(hit.event, hit.relNs);
        perfEncodeMs += perfNow() - tEnc0;
        const tAdd0 = perfNow();
        await writer.add(enc, null, hit.relNs);
        perfWriterAddMs += perfNow() - tAdd0;
        framesDone += 1;
        dataRowsDone += enc.dataRows;
        currentVolume = writer.activePart;
        for (const w of writer.lastWarnings) addWarning(w);
        firstUnitDone = true;
        if (options.afterUnit) await options.afterUnit({ unitsDone: framesDone, frameIndex: null });
        emit();
        checkCancel();
        await yieldIfNeeded(framesDone);
      }
    } else {
      for (const hit of iterateSelected(options.source, plan)) {
        checkCancel();
        const tEnc0 = perfNow();
        const codes = options.source.readCodes(hit.entry);
        const encs = builder.encodeFrame(hit.entry, codes, hit.unwrapUs);
        perfEncodeMs += perfNow() - tEnc0;
        for (let ti = 0; ti < writers.length; ti++) {
          const enc = encs[ti];
          const writer = writers[ti];
          if (!enc || !writer) continue;
          const tAdd0 = perfNow();
          await writer.add(enc, hit.entry, hit.relNs);
          perfWriterAddMs += perfNow() - tAdd0;
          for (const w of writer.lastWarnings) addWarning(w);
        }
        framesDone += 1;
        for (const e of encs) dataRowsDone += e.dataRows;
        currentVolume = Math.max(...writers.map((w) => w.activePart));
        firstUnitDone = true;
        if (options.afterUnit) await options.afterUnit({ unitsDone: framesDone, frameIndex: hit.entry.i });
        emit();
        checkCancel();
        await yieldIfNeeded(framesDone);
      }
    }
    perfLoopEnd = perfNow();
    checkCancel();
    // ---- Finish/close all volumes (close success = committed part) ----
    for (let i = 0; i < writers.length; i++) {
      const writer = writers[i];
      if (!writer) continue;
      const records = await writer.finish();
      recordsPerTable.push(records);
      volumesDone += records.length;
    }
    const flatRecords = recordsPerTable.flat();
    const tablesCount = plan.tables.length;
    // ---- Determine final layout (desktop: single iff 1 table & 1 volume) ----
    let singleOutput: boolean;
    if (destination.mode === 'single-file') {
      if (flatRecords.length !== 1 || tablesCount !== 1) {
        throw new CsvExportError('multiple_volumes_required', 'the selected single file destination cannot hold multiple volumes/tables');
      }
      singleOutput = true;
    } else if (destination.mode === 'directory') {
      singleOutput = false;
    } else {
      singleOutput = flatRecords.length === 1 && tablesCount === 1;
    }
    exportMode = singleOutput ? 'single_file' : 'directory';
    let metaChunks: MetadataChunk[];
    const finalVolumeMap: Array<{ originalFileName: string; fileName: string }> = [];
    if (singleOutput) {
      const rec = flatRecords[0] as ChunkRecord;
      metaChunks = [{
        ...rec,
        file: normalizedName + '.csv',
        key_range: rec.key_range ?? { frame_index: [rec.first_frame_index, rec.last_frame_index], seq: [rec.first_seq, rec.last_seq] },
        index: 1,
      }];
      finalVolumeMap.push({ originalFileName: rec.file, fileName: normalizedName + '.csv' });
      metadataEnabled = sel.metadata;
      metadataFile = metadataEnabled ? metadataFileName('single_file', normalizedName) : '';
    } else {
      metaChunks = indexChunkRecords(recordsPerTable);
      for (const rec of metaChunks) finalVolumeMap.push({ originalFileName: rec.file, fileName: rec.file });
      metadataEnabled = true;
      metadataFile = 'manifest.json';
    }
    // For single-file FSA destination there is no place to write a sibling metadata JSON.
    const canWriteAux = typeof destination.writeAuxFile === 'function';
    const writeMetadata = metadataEnabled && canWriteAux;
    if (!writeMetadata && exportMode === 'single_file') metadataFile = '';
    const csvBytes = metaChunks.reduce((a, c) => a + c.bytes, 0);
    if (csvBytes !== bytesWritten) {
      throw new CsvExportError('verify_failed', 'written bytes ' + bytesWritten + ' do not match volume records ' + csvBytes);
    }
    checkCancel();
    phase = 'committing';
    emit(true);
    const elapsedS = Math.max(0, now() - started) / 1000;
    const exportedUtc = nowIsoSeconds(wallNow());
    const actualBase = {
      frames: framesDone,
      data_rows: dataRowsDone,
      chunks: metaChunks.length,
      csv_files: metaChunks.length,
      files: metaChunks.length + (writeMetadata ? 1 : 0),
      csv_bytes: csvBytes,
      elapsed_s: Math.round(elapsedS * 1e4) / 1e4,
      exported_utc: exportedUtc,
      experiment_duration_s: plan.range_resolved.experiment_duration_s === undefined ? null : (plan.range_resolved.experiment_duration_s as number | null),
      throughput_frames_per_s: elapsedS > 0 ? Math.round((framesDone / elapsedS) * 100) / 100 : null,
      throughput_bytes_per_s: elapsedS > 0 ? Math.round((csvBytes / elapsedS) * 10) / 10 : null,
      estimated_bytes: estimate && typeof estimate.estimated_bytes === 'number' ? estimate.estimated_bytes : null,
      estimate_only: true,
    };
    if (metadataEnabled) {
      const stable = buildStableMetadata({
        plan, builder, selection: sel, chunks: metaChunks, estimate,
        mode: exportMode, name: normalizedName, metadataFile,
        exportId, exportedUtc, runtimeWarnings: warnings,
        namingTimeZoneOffsetMinutes: options.namingTimeZoneOffsetMinutes,
        actualBase,
        metadataWrittenAsFile: writeMetadata,
      });
      metadataDoc = stable.doc;
      metadataText = stable.text;
      actual = stable.doc.actual as Record<string, unknown>;
      if (writeMetadata) {
        await destination.writeAuxFile?.(metadataFile, utf8Encode(stable.text));
        metadataWritten = true;
        createdFiles.push(metadataFile);
        closedFiles.push(metadataFile);
      }
    } else {
      actual = { ...actualBase, metadata_bytes: 0, total_bytes: csvBytes };
    }
    checkCancel();
    if (destination.finalize) {
      await destination.finalize({ finalVolumes: finalVolumeMap, singleFile: singleOutput });
    }
    // ---- Success ----
    const outputs: CsvDeliverableInfo[] = [];
    if (destination.deliverables) {
      for (const d of destination.deliverables()) {
        outputs.push({ fileName: d.fileName, role: d.role, bytes: d.bytes });
      }
    } else {
      for (const c of metaChunks) outputs.push({ fileName: c.file, role: 'csv', bytes: c.bytes });
      if (writeMetadata) outputs.push({ fileName: metadataFile, role: exportMode === 'single_file' ? 'metadata' : 'manifest', bytes: Number(actual?.metadata_bytes ?? 0) });
    }
    // For FSA single-file with metadata requested but unwritable as sibling, expose metadata in result only.
    phase = 'done';
    emit(true);
    const perfSum = (key: 'utf8Ms' | 'hashMs' | 'sinkWriteMs' | 'closeMs'): number => Math.round(writers.reduce((a, w) => a + w.timings[key], 0));
    const perfDone = perfNow();
    const perf = {
      totalMs: Math.round(perfDone - perfStarted),
      planAndEstimateMs: Math.round(perfPlanEstimateMs),
      encodeMs: Math.round(perfEncodeMs),
      writerAddMs: Math.round(perfWriterAddMs),
      utf8Ms: perfSum('utf8Ms'),
      hashMs: perfSum('hashMs'),
      sinkWriteMs: perfSum('sinkWriteMs'),
      closeMs: perfSum('closeMs'),
      finishAndMetadataMs: Math.round(Math.max(0, perfDone - perfLoopEnd))
    };
    const fsSaved = destination.kind === 'file-system';
    return {
      ok: true,
      code: fsSaved ? 'exported' : 'download_ready',
      status: fsSaved ? 'saved' : 'download-ready',
      saved: fsSaved,
      cancelled: false,
      message: fsSaved
        ? (fsSaved && exportMode === 'directory' ? 'saved files and manifest to the selected folder' : 'saved ' + normalizedName + '.csv')
        : 'download files are ready; click a link to initiate the browser download',
      name: normalizedName,
      mode: exportMode,
      export_id: exportId,
      exported_utc: exportedUtc,
      kind: destination.kind,
      frames: framesDone,
      data_rows: dataRowsDone,
      chunks: metaChunks,
      outputs,
      bytes_written: csvBytes,
      total_bytes: Number(actual?.total_bytes ?? csvBytes),
      metadata_bytes: Number(actual?.metadata_bytes ?? 0),
      elapsed_s: Math.round(elapsedS * 1e4) / 1e4,
      experiment_duration_s: actualBase.experiment_duration_s,
      estimate,
      actual,
      metadata: metadataDoc,
      metadata_text: metadataText,
      warnings: [...(plan?.warnings ?? []), ...warnings],
      plan_digest: planDigest(plan),
      perf,
      details: {
        metadata_written_as_file: writeMetadata,
        metadata_available_in_result: metadataDoc !== null,
        fsa_single_file_metadata_note: !canWriteAux && metadataEnabled
          ? 'single-file File System Access destinations cannot create a sibling metadata JSON; metadata is returned in this result'
          : undefined,
      },
    };
  } catch (error) {
    // ---- Failure / cancellation: abort active writers, clean only our own outputs ----
    for (const writer of writers) {
      try { await writer.abort(); } catch { /* best effort */ }
    }
    try { collectWriterState(); } catch { /* ignore */ }
    // Record any already-closed chunks for honest reporting.
    const partialChunks: MetadataChunk[] = [];
    try {
      let idx = 0;
      for (const w of writers) {
        for (const rec of w.recordsSoFar) {
          idx += 1;
          partialChunks.push({ ...rec, index: idx, key_range: rec.key_range ?? { frame_index: [rec.first_frame_index, rec.last_frame_index], seq: [rec.first_seq, rec.last_seq] } });
        }
      }
    } catch { /* ignore */ }
    cancelled = error instanceof ExportCancelledError || isCancelled();
    if (cancelled) {
      failureCode = 'cancelled';
      failureMessage = 'export cancelled by user';
    } else if (error instanceof CsvExportError) {
      failureCode = error.code;
      failureMessage = error.message;
      failureDetails = { ...error.details };
    } else {
      failureCode = errorCodeOf(error, 'internal_error');
      failureMessage = error instanceof Error ? error.message : String(error);
    }
    try {
      if (destination.abort) {
        cleanup = await destination.abort({ createdFiles, closedFiles, activeFile: currentFile || null });
      }
    } catch (cleanupError) {
      cleanup = { cleaned: false, removed: [], failed: [{ name: currentFile || '(unknown)', error: String(cleanupError) }], note: 'cleanup hook failed' };
    }
    const elapsedS = Math.max(0, now() - started) / 1000;
    phase = cancelled ? 'cancelled' : 'failed';
    emit(true);
    return {
      ok: false,
      code: failureCode,
      status: cancelled ? 'cancelled' : 'failed',
      saved: false,
      cancelled,
      message: failureMessage,
      name: normalizedName,
      mode: exportMode,
      export_id: exportId,
      exported_utc: nowIsoSeconds(wallNow()),
      kind: destination.kind,
      frames: framesDone,
      data_rows: dataRowsDone,
      chunks: partialChunks,
      outputs: [],
      bytes_written: bytesWritten,
      total_bytes: bytesWritten,
      metadata_bytes: 0,
      elapsed_s: Math.round(elapsedS * 1e4) / 1e4,
      experiment_duration_s: plan ? (plan.range_resolved.experiment_duration_s === undefined ? null : (plan.range_resolved.experiment_duration_s as number | null)) : null,
      estimate,
      actual: null,
      metadata: null,
      metadata_text: null,
      warnings: [...(plan?.warnings ?? []), ...warnings],
      plan_digest: plan ? planDigest(plan) : null,
      cleanup,
      details: { ...(failureDetails ?? {}), metadata_written_as_file: metadataWritten },
    };
  } finally {
    if (abortListener && options.signal) options.signal.removeEventListener('abort', abortListener);
  }
}

/** Quick check whether a selection would need multiple files for a single-file destination. */
export function willNeedMultipleFiles(plan: ExportPlan): boolean {
  return plan.table_count > 1;
}

/** Convenience: build plan + estimate without writing, for the confirmation page. */
export function prepareCsvExport(options: {
  source: CsvSource;
  selection: SelectionInput | Selection;
  freeBytes?: number | null;
  samples?: number;
  now?: number | Date;
}): { plan: ExportPlan; estimate: Record<string, unknown> } {
  const plan = buildPlan(options.source, options.selection, { now: options.now });
  const builder = new RowBuilder(plan, options.source);
  const estimate = estimateExport(plan, builder, options.source, { freeBytes: options.freeBytes ?? null, samples: options.samples });
  return { plan, estimate };
}

export { metadataFileName, planDigest };
