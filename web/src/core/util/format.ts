// Locale-independent numeric, time and size formatting helpers.
// 与界面语言无关的数字、时间与大小格式化辅助函数。

export function clamp(value: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, value));
}

/** Format a millihz integer/float deterministically, at most 3 decimals. */
export function formatMhz(mhz: number | null | undefined, digits?: number): string {
  if (mhz === null || mhz === undefined || !Number.isFinite(mhz)) return '—';
  const hz = mhz / 1000;
  if (digits !== undefined) return hz.toFixed(digits);
  // Show up to 3 decimals without trailing zeros; stable decimal dot.
  const fixed = hz.toFixed(3).replace(/\.?0+$/, '');
  return fixed === '' || fixed === '-0' ? '0' : fixed;
}

export function formatOhms(ohms: number | null | undefined): string {
  if (ohms === null || ohms === undefined || !Number.isFinite(ohms)) return '—';
  const abs = Math.abs(ohms);
  if (abs >= 1_000_000) return (ohms / 1_000_000).toFixed(2) + ' MΩ';
  if (abs >= 1000) return (ohms / 1000).toFixed(abs >= 10_000 ? 1 : 2) + ' kΩ';
  return ohms.toFixed(abs >= 100 ? 0 : 1) + ' Ω';
}

export function formatOhmsValue(ohms: number | null | undefined): string {
  if (ohms === null || ohms === undefined || !Number.isFinite(ohms)) return '—';
  if (ohms >= 1_000_000) return (ohms / 1_000_000).toFixed(2) + ' MΩ';
  if (ohms >= 1000) return (ohms / 1000).toFixed(2) + ' kΩ';
  return ohms.toFixed(1) + ' Ω';
}

export function formatPressure(kpa: number | null | undefined): string {
  if (kpa === null || kpa === undefined || !Number.isFinite(kpa)) return '—';
  return kpa.toFixed(2) + ' kPa';
}

export function formatBytes(bytes: number | null | undefined): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes < 0) return '—';
  if (bytes < 1024) return bytes + ' B';
  if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + ' KiB';
  if (bytes < 1024 * 1024 * 1024) return (bytes / 1024 / 1024).toFixed(1) + ' MiB';
  return (bytes / 1024 / 1024 / 1024).toFixed(2) + ' GiB';
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return '—';
  if (seconds < 60) return seconds.toFixed(1) + ' s';
  const total = Math.floor(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) return h + ':' + String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
  return m + ':' + String(s).padStart(2, '0');
}

export function formatDurationLong(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return '—';
  if (seconds < 60) return seconds.toFixed(1) + ' s';
  const total = Math.floor(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const parts: string[] = [];
  if (h) parts.push(h + ' h');
  if (m) parts.push(m + ' min');
  if (s || parts.length === 0) parts.push(s + ' s');
  return parts.join(' ');
}

export function formatAge(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return '—';
  if (seconds < 1) return Math.round(seconds * 1000) + ' ms';
  if (seconds < 60) return seconds.toFixed(1) + ' s';
  return formatDurationLong(seconds);
}

/** Zero-based point → one-based R01/C01 identifiers, stable regardless of locale. */
export function pointId(row: number, col: number, pad = 2): string {
  return 'R' + String(row + 1).padStart(pad, '0') + 'C' + String(col + 1).padStart(pad, '0');
}

export function shortPoint(row: number, col: number): string {
  return 'R' + (row + 1) + 'C' + (col + 1);
}

export function sanitizeFilenamePart(value: string, fallback = 'x'): string {
  // Remove Windows-illegal chars and control characters, collapse whitespace, avoid trailing dots/spaces.
  const cleaned = value
    .normalize('NFC')
    .replace(/[<>:"/\\|?*\u0000-\u001f]/g, '_')
    .replace(/\s+/g, '_')
    .replace(/[. ]+$/g, '')
    .replace(/_+/g, '_')
    .replace(/^_+|_+$/g, '');
  return cleaned || fallback;
}

export function timestampForFilename(date = new Date()): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return (
    date.getFullYear() +
    p(date.getMonth() + 1) +
    p(date.getDate()) +
    '_' +
    p(date.getHours()) +
    p(date.getMinutes()) +
    p(date.getSeconds())
  );
}

export function formatClock(date: Date): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return p(date.getHours()) + ':' + p(date.getMinutes()) + ':' + p(date.getSeconds());
}
