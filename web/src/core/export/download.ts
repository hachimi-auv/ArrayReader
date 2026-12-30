// Browser download and File System Access helpers.
// 浏览器下载与 File System Access 辅助；所有 API 都需由用户手势触发。

export interface SaveFilePickerLike {
  showSaveFilePicker(options?: {
    suggestedName?: string;
    types?: Array<{ description?: string; accept: Record<string, string[]> }>;
  }): Promise<FileSystemFileHandle>;
}
export interface DirectoryPickerLike {
  showDirectoryPicker(options?: { mode?: 'read' | 'readwrite'; id?: string }): Promise<FileSystemDirectoryHandle>;
}

export class UserCancelledError extends Error {
  constructor(message = 'User cancelled') {
    super(message);
    this.name = 'UserCancelledError';
  }
}

export class PermissionDeniedError extends Error {
  constructor(message = 'Permission denied') {
    super(message);
    this.name = 'PermissionDeniedError';
  }
}

export function isAbortError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false;
  const name = (error as { name?: string }).name;
  const message = (error as { message?: string }).message ?? '';
  return name === 'AbortError' || /abort|cancel/i.test(message);
}

export function isPermissionError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false;
  const name = (error as { name?: string }).name;
  return name === 'NotAllowedError' || name === 'SecurityError' || name === 'PermissionDeniedError';
}

export function isQuotaError(error: unknown): boolean {
  if (!error || typeof error !== 'object') return false;
  const name = (error as { name?: string }).name;
  return name === 'QuotaExceededError' || name === 'NS_ERROR_DOM_QUOTA_REACHED';
}

export function canUseSaveFilePicker(): boolean {
  return typeof window !== 'undefined' && window.isSecureContext && typeof (window as unknown as SaveFilePickerLike).showSaveFilePicker === 'function';
}
export function canUseDirectoryPicker(): boolean {
  return typeof window !== 'undefined' && window.isSecureContext && typeof (window as unknown as DirectoryPickerLike).showDirectoryPicker === 'function';
}

export async function pickSaveFile(suggestedName: string, description = 'CSV file', accept: Record<string, string[]> = { 'text/csv': ['.csv'] }): Promise<FileSystemFileHandle> {
  const picker = window as unknown as SaveFilePickerLike;
  if (!canUseSaveFilePicker()) throw new Error('File System Access is not supported');
  try {
    return await picker.showSaveFilePicker({
      suggestedName,
      types: [{ description, accept }]
    });
  } catch (error) {
    if (isAbortError(error)) throw new UserCancelledError();
    if (isPermissionError(error)) throw new PermissionDeniedError(error instanceof Error ? error.message : String(error));
    throw error;
  }
}

export async function pickDirectory(): Promise<FileSystemDirectoryHandle> {
  const picker = window as unknown as DirectoryPickerLike;
  if (!canUseDirectoryPicker()) throw new Error('Directory picker is not supported');
  try {
    return await picker.showDirectoryPicker({ mode: 'readwrite' });
  } catch (error) {
    if (isAbortError(error)) throw new UserCancelledError();
    if (isPermissionError(error)) throw new PermissionDeniedError(error instanceof Error ? error.message : String(error));
    throw error;
  }
}

export interface TriggeredDownload {
  url: string;
  filename: string;
  revoke: () => void;
}

/**
 * Trigger a real browser download via a temporary blob URL and anchor.
 * 通过临时 Blob URL 与 anchor 发起真实浏览器下载；返回可重下载的 URL。
 */
export function triggerBlobDownload(blob: Blob, filename: string, revokeAfterMs = 5 * 60 * 1000): TriggeredDownload {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = 'noopener';
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  let revoked = false;
  const revoke = () => {
    if (revoked) return;
    revoked = true;
    URL.revokeObjectURL(url);
  };
  if (revokeAfterMs > 0) setTimeout(revoke, revokeAfterMs);
  return { url, filename, revoke };
}

export function triggerTextDownload(text: string, filename: string, mime = 'application/json'): TriggeredDownload {
  const blob = new Blob([text], { type: mime + ';charset=utf-8' });
  return triggerBlobDownload(blob, filename);
}

export function triggerJsonDownload(value: unknown, filename: string): TriggeredDownload {
  return triggerTextDownload(JSON.stringify(value, null, 2), filename, 'application/json');
}

/** Trigger a click on an existing object URL (for re-download links). */
export function clickDownloadUrl(url: string, filename: string): void {
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = 'noopener';
  anchor.style.display = 'none';
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}

export async function createDirectoryIfMissing(parent: FileSystemDirectoryHandle, name: string): Promise<FileSystemDirectoryHandle> {
  try {
    return await parent.getDirectoryHandle(name, { create: true });
  } catch (error) {
    throw error;
  }
}

/** Find a non-existing subdirectory name (never overwrites existing experiments). */
export async function findFreshDirectoryName(parent: FileSystemDirectoryHandle, baseName: string): Promise<string> {
  let candidate = baseName;
  for (let i = 2; i < 1000; i++) {
    let exists = false;
    try {
      await parent.getDirectoryHandle(candidate);
      exists = true;
    } catch (error) {
      if (!error || (error as { name?: string }).name !== 'NotFoundError') throw error;
      exists = false;
    }
    if (!exists) return candidate;
    candidate = baseName + '_' + i;
  }
  return baseName + '_' + Date.now();
}
