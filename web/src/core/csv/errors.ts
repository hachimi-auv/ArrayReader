// Stable-code errors for CSV export / download orchestration.
// 带稳定 code 的 CSV 导出错误；界面按 code 本地化，绝不依赖自由文本。
// Core is browser + Node compatible (no Node-only APIs).

export class CsvExportError extends Error {
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(code: string, message?: string, details?: Record<string, unknown>) {
    const text = message && message !== code ? code + ': ' + message : code;
    super(text);
    this.name = 'CsvExportError';
    this.code = code || 'error';
    this.details = details ? { ...details } : {};
  }
}

export function isCsvExportError(value: unknown): value is CsvExportError {
  return value instanceof CsvExportError;
}

/** Convert any thrown value into a stable code; DOM/FS errors are classified for the UI. */
export function errorCodeOf(error: unknown, fallback = 'error'): string {
  if (error instanceof CsvExportError) return error.code;
  if (error && typeof error === 'object') {
    const name = String((error as { name?: unknown }).name ?? '');
    switch (name) {
      case 'AbortError':
        return 'cancelled';
      case 'NotAllowedError':
      case 'SecurityError':
        return 'permission_denied';
      case 'NotFoundError':
      case 'InvalidModificationError':
        return 'target_unavailable';
      case 'QuotaExceededError':
        return 'quota_exceeded';
      case 'NoModificationAllowedError':
        return 'write_permission_denied';
      case 'TypeError':
        return fallback;
      default:
        break;
    }
    const msg = String((error as { message?: unknown }).message ?? '').toLowerCase();
    if (msg.includes('quota')) return 'quota_exceeded';
    if (msg.includes('no space') || msg.includes('disk full') || msg.includes('enospc')) return 'disk_full';
    if (msg.includes('permission') || msg.includes('denied') || msg.includes('eacces')) return 'write_permission_denied';
    if (msg.includes('not found') || msg.includes('enoent')) return 'target_unavailable';
  }
  return fallback;
}
