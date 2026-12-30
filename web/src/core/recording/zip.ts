// ZIP transport helpers built on fflate, with explicit limits and extraction guards.
// 多卷记录运输用 ZIP：fflate 创建/解包；解包前检查条目数、展开体积、压缩比、路径穿越/绝对路径/重名/加密/ZIP64，
// 解包后核对实际大小与 CRC32。大文件不得整体塞入 ZIP：调用方应分卷或提高/跳过 ZIP 路径。

import { unzipSync, zipSync } from 'fflate';

export class ZipGuardError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;
  constructor(code: string, message?: string, details: Record<string, unknown> = {}) {
    super(message && message !== code ? code + ': ' + message : code);
    this.name = 'ZipGuardError';
    this.code = code;
    this.details = details;
  }
}

export interface ZipLimits {
  maxEntries: number;
  maxExpandedBytes: number;
  maxEntryBytes: number;
  /** Declared uncompressed/compressed ratio guard; 0 disables the ratio check. */
  maxCompressionRatio: number;
}

export const DEFAULT_ZIP_LIMITS: ZipLimits = {
  maxEntries: 128,
  maxExpandedBytes: 256 * 1024 * 1024,
  maxEntryBytes: 256 * 1024 * 1024,
  maxCompressionRatio: 200,
};

export interface ZipCreationLimits {
  maxEntries: number;
  maxTotalBytes: number;
  compressionLevel: 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9;
  /** Fixed mtime for deterministic archives (default 2020-01-01T00:00:00Z). */
  mtime?: Date;
}

export const DEFAULT_ZIP_CREATION_LIMITS: ZipCreationLimits = {
  maxEntries: 64,
  maxTotalBytes: 64 * 1024 * 1024,
  compressionLevel: 6,
};

// IEEE CRC-32 (ZIP polynomial 0xEDB88320).
let crcTable: Uint32Array | null = null;
function crc32Table(): Uint32Array {
  if (crcTable === null) {
    const t = new Uint32Array(256);
    for (let i = 0; i < 256; i++) {
      let c = i;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      t[i] = c >>> 0;
    }
    crcTable = t;
  }
  return crcTable;
}

export function crc32(data: Uint8Array): number {
  const t = crc32Table();
  let c = 0xffffffff;
  for (let i = 0; i < data.length; i++) c = (t[(c ^ (data[i] ?? 0)) & 0xff] ?? 0) ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

const utf8Encoder = new TextEncoder();
const utf8Decoder = new TextDecoder('utf-8', { fatal: false });

/** Validate/normalise an archive path; rejects absolute paths, drive letters, traversal and NUL. */
export function normalizeZipPath(rawName: string): string {
  if (rawName.includes('\u0000')) throw new ZipGuardError('unsafe_zip_path', 'archive entry name contains NUL', { name: rawName });
  if (rawName.includes('\\')) throw new ZipGuardError('unsafe_zip_path', 'archive entry name must use forward slashes (backslash is not allowed)', { name: rawName });
  const name = rawName;
  if (name.startsWith('/')) throw new ZipGuardError('unsafe_zip_path', 'absolute archive entry path is not allowed', { name: rawName });
  if (/^[A-Za-z]:/.test(name)) throw new ZipGuardError('unsafe_zip_path', 'drive-qualified archive entry path is not allowed', { name: rawName });
  const isDir = name.endsWith('/');
  const parts = name.split('/');
  const out: string[] = [];
  for (const part of parts) {
    if (part === '') continue;
    if (part === '.' || part === '..') {
      throw new ZipGuardError('unsafe_zip_path', 'archive entry path traversal is not allowed', { name: rawName });
    }
    out.push(part);
  }
  if (out.length === 0) throw new ZipGuardError('unsafe_zip_path', 'archive entry name is empty', { name: rawName });
  return out.join('/') + (isDir ? '/' : '');
}

export interface ZipEntryInfo {
  name: string;
  isDirectory: boolean;
  method: number;
  compressedSize: number;
  uncompressedSize: number;
  crc32: number;
  flags: number;
  headerOffset: number;
}

export interface ZipInspection {
  entries: ZipEntryInfo[];
  totalUncompressed: number;
  totalCompressed: number;
  maxRatio: number;
}

const SIG_EOCD = 0x06054b50;
const SIG_CENTRAL = 0x02014b50;

function readU16(view: DataView, off: number): number {
  return view.getUint16(off, true);
}
function readU32(view: DataView, off: number): number {
  return view.getUint32(off, true);
}

/**
 * Parse the ZIP central directory and enforce entry-count / expanded-size / ratio / path guards
 * BEFORE any decompression. Supports stored (0) and deflate (8); rejects encrypted and ZIP64.
 */
export function inspectZip(zipBytes: Uint8Array, limitsInput: Partial<ZipLimits> = {}): ZipInspection {
  const limits: ZipLimits = { ...DEFAULT_ZIP_LIMITS, ...limitsInput };
  if (!(zipBytes instanceof Uint8Array) || zipBytes.length < 22) throw new ZipGuardError('invalid_zip', 'data is too short to be a ZIP archive');
  const view = new DataView(zipBytes.buffer, zipBytes.byteOffset, zipBytes.byteLength);
  // Locate EOCD scanning backwards (max comment 65535 + 22).
  let eocd = -1;
  const minPos = Math.max(0, zipBytes.length - 22 - 65535);
  for (let pos = zipBytes.length - 22; pos >= minPos; pos--) {
    if (readU32(view, pos) === SIG_EOCD) {
      const commentLen = readU16(view, pos + 20);
      if (pos + 22 + commentLen === zipBytes.length) { eocd = pos; break; }
    }
  }
  if (eocd < 0) throw new ZipGuardError('invalid_zip', 'ZIP end-of-central-directory record not found');
  const diskNo = readU16(view, eocd + 4);
  const cdDisk = readU16(view, eocd + 6);
  if (diskNo !== 0 || cdDisk !== 0) throw new ZipGuardError('zip_multi_disk_unsupported', 'multi-disk ZIP archives are not supported');
  const entriesTotal = readU16(view, eocd + 10);
  let cdSize = readU32(view, eocd + 12);
  let cdOffset = readU32(view, eocd + 16);
  if (entriesTotal === 0xffff || cdSize === 0xffffffff || cdOffset === 0xffffffff) {
    throw new ZipGuardError('zip64_unsupported', 'ZIP64 archives are not supported (size/count limits are below 4 GiB)');
  }
  if (entriesTotal > limits.maxEntries) {
    throw new ZipGuardError('zip_too_many_entries', 'ZIP contains ' + entriesTotal + ' entries; limit is ' + limits.maxEntries, { entries: entriesTotal, limit: limits.maxEntries });
  }
  if (cdOffset + cdSize > zipBytes.length) throw new ZipGuardError('invalid_zip', 'central directory exceeds archive length');
  const entries: ZipEntryInfo[] = [];
  let totalUncompressed = 0;
  let totalCompressed = 0;
  let maxRatio = 0;
  let p = cdOffset;
  const end = cdOffset + cdSize;
  const seen = new Set<string>();
  for (let idx = 0; idx < entriesTotal; idx++) {
    if (p + 46 > end || readU32(view, p) !== SIG_CENTRAL) throw new ZipGuardError('invalid_zip', 'bad central directory entry at index ' + idx);
    const flags = readU16(view, p + 8);
    const method = readU16(view, p + 10);
    const crc = readU32(view, p + 16);
    const compSize = readU32(view, p + 20);
    const uncompSize = readU32(view, p + 24);
    const nameLen = readU16(view, p + 28);
    const extraLen = readU16(view, p + 30);
    const commentLen = readU16(view, p + 32);
    const diskStart = readU16(view, p + 34);
    const localOffset = readU32(view, p + 42);
    if (p + 46 + nameLen + extraLen + commentLen > end) throw new ZipGuardError('invalid_zip', 'truncated central directory entry');
    if (flags & 0x0001) throw new ZipGuardError('zip_encrypted_unsupported', 'encrypted ZIP entries are not supported', { index: idx });
    if (diskStart !== 0) throw new ZipGuardError('zip_multi_disk_unsupported', 'multi-disk ZIP entries are not supported');
    if (compSize === 0xffffffff || uncompSize === 0xffffffff || localOffset === 0xffffffff) {
      throw new ZipGuardError('zip64_unsupported', 'ZIP64 entries are not supported');
    }
    if (method !== 0 && method !== 8) {
      throw new ZipGuardError('zip_unsupported_compression', 'unsupported ZIP compression method ' + method + ' (only store/deflate allowed)', { method });
    }
    const rawName = utf8Decoder.decode(zipBytes.subarray(p + 46, p + 46 + nameLen));
    const norm = normalizeZipPath(rawName);
    if (rawName !== norm && rawName.replace(/\\/g, '/') !== norm) {
      throw new ZipGuardError('unsafe_zip_path', 'archive entry name is not in canonical form', { name: rawName });
    }
    if (seen.has(norm.replace(/\/$/, ''))) {
      throw new ZipGuardError('zip_duplicate_entry', 'duplicate archive entry name ' + JSON.stringify(norm));
    }
    seen.add(norm.replace(/\/$/, ''));
    const isDir = norm.endsWith('/');
    if (!isDir) {
      if (uncompSize > limits.maxEntryBytes) {
        throw new ZipGuardError('zip_entry_too_large', 'ZIP entry ' + JSON.stringify(norm) + ' expands to ' + uncompSize + ' bytes; per-entry limit is ' + limits.maxEntryBytes, { name: norm, size: uncompSize, limit: limits.maxEntryBytes });
      }
      totalUncompressed += uncompSize;
      totalCompressed += compSize;
      if (totalUncompressed > limits.maxExpandedBytes) {
        throw new ZipGuardError('zip_expanded_too_large', 'ZIP expands to more than ' + limits.maxExpandedBytes + ' bytes', { total: totalUncompressed, limit: limits.maxExpandedBytes });
      }
      if (limits.maxCompressionRatio > 0 && uncompSize > 0) {
        const ratio = uncompSize / Math.max(1, compSize);
        maxRatio = Math.max(maxRatio, ratio);
        if (ratio > limits.maxCompressionRatio) {
          throw new ZipGuardError('zip_compression_ratio_too_high', 'ZIP entry ' + JSON.stringify(norm) + ' has compression ratio ' + ratio.toFixed(1) + ':1; limit is ' + limits.maxCompressionRatio + ':1', { name: norm, ratio, limit: limits.maxCompressionRatio });
        }
      }
    }
    entries.push({ name: norm, isDirectory: isDir, method, compressedSize: compSize, uncompressedSize: uncompSize, crc32: crc, flags, headerOffset: localOffset });
    p += 46 + nameLen + extraLen + commentLen;
  }
  return { entries, totalUncompressed, totalCompressed, maxRatio };
}

export interface ExtractZipOptions extends Partial<ZipLimits> {
  /** Verify CRC-32 of every extracted file (default true). */
  verifyCrc?: boolean;
}

/**
 * Safely extract a ZIP archive to a map of normalised relative path -> bytes.
 * Guards are applied to the central directory before decompression; afterwards actual sizes and
 * CRC-32 are verified. Directory entries are omitted from the result.
 */
export function extractZipArchive(zipBytes: Uint8Array, options: ExtractZipOptions = {}): Record<string, Uint8Array> {
  const inspection = inspectZip(zipBytes, options);
  const allowed = new Set(inspection.entries.filter((e) => !e.isDirectory).map((e) => e.name));
  let unzipped: Record<string, Uint8Array>;
  try {
    unzipped = unzipSync(zipBytes, {
      filter: (file) => allowed.has(normalizeZipPath(file.name)),
    });
  } catch (error) {
    if (error instanceof ZipGuardError) throw error;
    throw new ZipGuardError('zip_corrupt', 'ZIP decompression failed: ' + (error instanceof Error ? error.message : String(error)));
  }
  const out: Record<string, Uint8Array> = {};
  let totalActual = 0;
  for (const entry of inspection.entries) {
    if (entry.isDirectory) continue;
    const data = unzipped[entry.name];
    if (!(data instanceof Uint8Array)) throw new ZipGuardError('zip_corrupt', 'ZIP entry missing after extraction: ' + entry.name);
    if (data.length !== entry.uncompressedSize) {
      throw new ZipGuardError('zip_size_mismatch', 'ZIP entry ' + JSON.stringify(entry.name) + ' declared ' + entry.uncompressedSize + ' bytes but expanded to ' + data.length);
    }
    totalActual += data.length;
    if (totalActual > (options.maxExpandedBytes ?? DEFAULT_ZIP_LIMITS.maxExpandedBytes)) {
      throw new ZipGuardError('zip_expanded_too_large', 'ZIP expanded size exceeded the limit');
    }
    if (options.verifyCrc !== false && crc32(data) !== entry.crc32) {
      throw new ZipGuardError('zip_crc_mismatch', 'ZIP entry ' + JSON.stringify(entry.name) + ' failed CRC-32 verification');
    }
    out[entry.name] = data;
  }
  return out;
}

export interface CreateZipOptions extends Partial<ZipCreationLimits> {
  /** Fixed mtime for deterministic output; defaults to 2020-01-01T00:00:00Z. */
  mtime?: Date;
}

/**
 * Create a ZIP from named files (string values are UTF-8 encoded). Guards total entry count and
 * total uncompressed size so the caller never builds an unbounded archive in memory.
 */
export function createZipArchive(files: Record<string, Uint8Array | string>, options: CreateZipOptions = {}): Uint8Array {
  const limits: ZipCreationLimits = { ...DEFAULT_ZIP_CREATION_LIMITS, ...options };
  const names = Object.keys(files);
  if (names.length === 0) throw new ZipGuardError('empty_zip', 'cannot create a ZIP with no entries');
  if (names.length > limits.maxEntries) {
    throw new ZipGuardError('zip_too_many_entries', 'refusing to create a ZIP with ' + names.length + ' entries; limit is ' + limits.maxEntries);
  }
  const input: Record<string, Uint8Array> = {};
  let total = 0;
  const seen = new Set<string>();
  for (const rawName of names) {
    const norm = normalizeZipPath(rawName);
    if (norm.endsWith('/')) throw new ZipGuardError('unsafe_zip_path', 'file entries must not end with a slash: ' + JSON.stringify(rawName));
    const normCheck = norm.replace(/\/$/, '');
    if (seen.has(normCheck)) throw new ZipGuardError('zip_duplicate_entry', 'duplicate ZIP entry name ' + JSON.stringify(norm));
    seen.add(normCheck);
    const value = files[rawName];
    const bytes = typeof value === 'string' ? utf8Encoder.encode(value) : value;
    if (!(bytes instanceof Uint8Array)) throw new ZipGuardError('invalid_input', 'ZIP entry ' + JSON.stringify(rawName) + ' must be a string or Uint8Array');
    total += bytes.length;
    if (total > limits.maxTotalBytes) {
      throw new ZipGuardError('zip_too_large', 'refusing to create a ZIP larger than ' + limits.maxTotalBytes + ' bytes in memory (total input ' + total + ' bytes); split volumes or use a folder/ZIP-per-volume strategy', { total, limit: limits.maxTotalBytes });
    }
    input[norm] = bytes;
  }
  const mtime = options.mtime ?? new Date(Date.UTC(2020, 0, 1, 0, 0, 0));
  const level = limits.compressionLevel;
  return zipSync(input, { level, mtime });
}

/** Convenience: zip a set of multi-volume CSV parts + manifest for local transport (bounded size!). */
export function createVolumeZip(
  files: Array<{ name: string; bytes: Uint8Array | string }>,
  options: CreateZipOptions = {},
): Uint8Array {
  const map: Record<string, Uint8Array | string> = {};
  for (const f of files) map[f.name] = f.bytes;
  return createZipArchive(map, options);
}

/** Safe extraction wrapper returning paths + bytes sorted by name (for recording archive import). */
export function extractZipEntries(zipBytes: Uint8Array, options: ExtractZipOptions = {}): Array<{ name: string; bytes: Uint8Array }> {
  const map = extractZipArchive(zipBytes, options);
  return Object.keys(map).sort().map((name) => ({ name, bytes: map[name] as Uint8Array }));
}

export { utf8Encoder as zipUtf8Encoder };
