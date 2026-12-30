// Time and synthetic-ID helpers (browser + Node, no Node crypto needed).
// ZH: 时间与合成 ID 工具（浏览器与 Node 均可用，无需 Node crypto）。
//     默认使用 Web Crypto 的 randomUUID（现代浏览器/Node 提供）；测试可注入固定生成器。

import { isPlainObject } from './types';

/** ZH: 当前 UTC ISO 时间，格式同桌面 utc_now(): 2026-01-01T00:00:00Z。 EN: Current UTC ISO time in desktop utc_now() format. */
export function utcNowIso(date: Date = new Date()): string {
  return date.toISOString().replace(/\.\d{3}Z$/, 'Z');
}

export interface IdGenerator {
  uuid(): string;
  hex32(): string;
}

function fallbackHex32(): string {
  const bytes = new Uint8Array(16);
  const g = globalThis as { crypto?: { getRandomValues?: (arr: Uint8Array) => Uint8Array } };
  if (g.crypto && typeof g.crypto.getRandomValues === 'function') {
    g.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
  }
  let out = '';
  for (let i = 0; i < bytes.length; i++) out += bytes[i]!.toString(16).padStart(2, '0');
  return out;
}

function fallbackUuid(): string {
  const hex = fallbackHex32();
  // ZH: 合成 UUID v4 形状（第 13 位 4，第 17 位 8..b）。 EN: Synthetic UUID v4 shaped (version 4, variant 8..b).
  const variant = ((Number.parseInt(hex[16]!, 16) & 0x3) | 0x8).toString(16);
  return hex.slice(0, 8) + '-' + hex.slice(8, 12) + '-4' + hex.slice(13, 16) + '-' + variant + hex.slice(17, 20) + '-' + hex.slice(20, 32);
}

export const defaultIdGenerator: IdGenerator = {
  uuid(): string {
    const g = globalThis as { crypto?: { randomUUID?: () => string } };
    if (g.crypto && typeof g.crypto.randomUUID === 'function') return g.crypto.randomUUID();
    return fallbackUuid();
  },
  hex32(): string {
    return fallbackHex32();
  },
};

export interface CoreOptions {
  /** ZH: 固定“当前时间”（测试/夹具可复现）；缺省用真实 UTC 时间。 EN: Fixed "now" for reproducible tests/fixtures; defaults to real UTC time. */
  now?: string;
  /** ZH: 注入 ID 生成器。 EN: Injectable ID generator. */
  ids?: Partial<IdGenerator>;
  /** ZH: 附加生成器的额外状态（如短号分配）。 EN: Extra context for generated short codes. */
  existingShortCodes?: Iterable<string>;
}

export function resolveNow(options?: CoreOptions): string {
  return options?.now ?? utcNowIso();
}

export function resolveIds(options?: CoreOptions): IdGenerator {
  const custom = options?.ids;
  return {
    uuid: custom?.uuid ?? (() => defaultIdGenerator.uuid()),
    hex32: custom?.hex32 ?? (() => defaultIdGenerator.hex32()),
  };
}

/** ZH: 下一个未占用的短号 S01、S02…（对应桌面 next_short_code）。 EN: Next unused short code S01, S02... (desktop next_short_code). */
export function nextShortCode(used: Iterable<string>): string {
  const taken = new Set<string>();
  for (const value of used) taken.add(String(value).toLowerCase());
  let n = 1;
  while (taken.has('s' + String(n).padStart(2, '0'))) n++;
  return 'S' + String(n).padStart(2, '0');
}

/** ZH: 显式短号优先；旧器件无短号时返回稳定只读回退 S-XXXX（不写盘、不作为主键）。 EN: Explicit short code first; legacy devices get a stable read-only fallback S-XXXX (never written, never a key). */
export function deviceShortCode(device: { short_code?: string; device_id?: string } | null | undefined): string {
  if (!device) return '';
  if (device.short_code) return device.short_code;
  const id = String(device.device_id ?? '').replace(/-/g, '').slice(0, 4).toUpperCase();
  return 'S-' + id;
}

/** ZH: 供 UI 检测值是否为空对象。 EN: Small helper to detect empty plain objects (used for optional metadata). */
export function isEmptyObject(value: unknown): boolean {
  return isPlainObject(value) && Object.keys(value).length === 0;
}
