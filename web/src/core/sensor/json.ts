// Python-compatible float/JSON formatting and strict JSON helpers.
// ZH: 与 Python 兼容的浮点/JSON 文本化与严格 JSON 工具。
//     关键点：Python repr(float) 的最短往返表示与阈值（exp < -4 或 >= 16 用科学计数法）
//     与 JS 默认 JSON.stringify 不同（如 500.0、1e-05、1e+20），points_digest 必须逐字节一致。
// EN: Python-compatible float repr/JSON text and strict JSON helpers. Python uses the shortest
//     round-tripping decimal with scientific notation outside exponent [-4, 16), unlike JS
//     JSON.stringify; points_digest requires byte-for-byte equality.

import { SensorValidationError } from './errors';
import { isPlainObject } from './types';

export interface PythonJsonOptions {
  sortKeys?: boolean;
  ensureAscii?: boolean;
  /** 'default' = Python ", " / ": " (used by json.dumps default); 'compact' = "," / ":". */
  separators?: 'default' | 'compact';
}

/**
 * ZH: 等价于 Python 3 的 repr(float)（也即 json.dumps 对 float 的默认编码）。
 * EN: Equivalent to Python 3 repr(float) (also json.dumps default float encoding).
 * Throws for non-finite input because Python json.dumps(allow_nan=False) rejects them.
 */
export function pythonFloatRepr(value: number): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new RangeError('pythonFloatRepr requires a finite number');
  }
  if (Object.is(value, -0)) return '-0.0';
  if (value === 0) return '0.0';

  // ZH: toExponential() 无参数即“能唯一往返的最短十进制数字”。 EN: toExponential() without argument gives the shortest round-tripping digits.
  const negative = value < 0;
  const abs = Math.abs(value);
  const raw = abs.toExponential();
  const ePos = raw.indexOf('e');
  const mantissa = raw.slice(0, ePos);
  const exponent = Number.parseInt(raw.slice(ePos + 1), 10);
  const digits = mantissa.replace('.', '');
  let body: string;
  // Python repr rule: scientific notation when decimal exponent < -4 or >= 16. | ZH: Python 在十进制指数 < -4 或 >= 16 时用科学计数法。
  if (exponent < -4 || exponent >= 16) {
    const er = digits.length > 1 ? digits[0]! + '.' + digits.slice(1) : digits;
    const sign = exponent < 0 ? '-' : '+';
    body = er + 'e' + sign + String(Math.abs(exponent)).padStart(2, '0');
  } else if (exponent < 0) {
    body = '0.' + '0'.repeat(-exponent - 1) + digits;
  } else if (exponent + 1 >= digits.length) {
    body = digits + '0'.repeat(exponent + 1 - digits.length) + '.0';
  } else {
    body = digits.slice(0, exponent + 1) + '.' + digits.slice(exponent + 1);
  }
  return (negative ? '-' : '') + body;
}

/** ZH: 字符串 JSON 转义（与 Python json.dumps 的 ensure_ascii 开关兼容）。 EN: JSON string escaping compatible with Python json.dumps ensure_ascii flag. */
export function escapeJsonString(value: string, ensureAscii = false): string {
  let out = '"';
  const bytes = Array.from(value);
  for (const ch of bytes) {
    const cp = ch.codePointAt(0)!;
    if (ch === '"') out += '\\"';
    else if (ch === '\\') out += '\\\\';
    else if (ch === '\b') out += '\\b';
    else if (ch === '\f') out += '\\f';
    else if (ch === '\n') out += '\\n';
    else if (ch === '\r') out += '\\r';
    else if (ch === '\t') out += '\\t';
    else if (cp < 0x20) out += '\\u' + cp.toString(16).padStart(4, '0');
    else if (ensureAscii && cp >= 0x80) {
      if (cp <= 0xffff) out += '\\u' + cp.toString(16).padStart(4, '0');
      else {
        const v = cp - 0x10000;
        out += '\\u' + (0xd800 + (v >> 10)).toString(16).padStart(4, '0');
        out += '\\u' + (0xdc00 + (v & 0x3ff)).toString(16).padStart(4, '0');
      }
    } else out += ch;
  }
  return out + '"';
}

function compareCodePoints(a: string, b: string): number {
  const aa = Array.from(a);
  const bb = Array.from(b);
  const n = Math.min(aa.length, bb.length);
  for (let i = 0; i < n; i++) {
    const ca = aa[i]!.codePointAt(0)!;
    const cb = bb[i]!.codePointAt(0)!;
    if (ca !== cb) return ca < cb ? -1 : 1;
  }
  return aa.length - bb.length;
}

/**
 * ZH: 与 Python json.dumps 语义兼容的序列化（仅用于尺寸估算与规范化比较；所有数字按最短往返格式）。
 * EN: Python-json.dumps-compatible serialization used for byte-size limits and canonical comparisons;
 *     numbers use shortest round-trip formatting.
 */
export function pythonJsonStringify(value: unknown, options: PythonJsonOptions = {}): string {
  const sortKeys = options.sortKeys === true;
  const ensureAscii = options.ensureAscii === true;
  const compact = options.separators === 'compact';
  const itemSep = compact ? ',' : ', ';
  const keySep = compact ? ':' : ': ';

  const walk = (v: unknown, depth: number): string => {
    if (depth > 80) throw new SensorValidationError('invalid_json_value', 'JSON nesting is too deep');
    if (v === null) return 'null';
    if (typeof v === 'boolean') return v ? 'true' : 'false';
    if (typeof v === 'string') return escapeJsonString(v, ensureAscii);
    if (typeof v === 'number') {
      if (!Number.isFinite(v)) throw new SensorValidationError('invalid_json_value', 'Non-finite number in JSON');
      return Number.isInteger(v) ? String(v) : pythonFloatRepr(v);
    }
    if (Array.isArray(v)) return '[' + v.map((item) => walk(item, depth + 1)).join(itemSep) + ']';
    if (isPlainObject(v)) {
      const keys = Object.keys(v);
      if (sortKeys) keys.sort(compareCodePoints);
      return '{' + keys.map((k) => escapeJsonString(k, ensureAscii) + keySep + walk(v[k], depth + 1)).join(itemSep) + '}';
    }
    throw new SensorValidationError('invalid_json_value', 'Unsupported JSON value type: ' + typeof v);
  };
  return walk(value, 0);
}

/** ZH: 字符串的 UTF-8 字节数。 EN: UTF-8 byte length of a string. */
export function utf8ByteLength(text: string): number {
  return new TextEncoder().encode(text).length;
}

/** ZH: 严格 UTF-8 解码（拒绝非法字节），并剥掉开头 BOM（等同 Python utf-8-sig）。 EN: Strict UTF-8 decode rejecting malformed bytes, stripping a leading BOM like Python utf-8-sig. */
export function decodeUtf8Strict(bytes: Uint8Array): string {
  const decoder = new TextDecoder('utf-8', { fatal: true });
  const text = decoder.decode(bytes);
  return text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
}

export interface AssertJsonOptions {
  maxDepth?: number;
}

/** ZH: 深度校验值只包含严格 JSON 可表示的内容（有限数、普通对象、数组、字符串、布尔、null；无 undefined/函数/循环）。 EN: Deep-check that a value is strict JSON (finite numbers, plain objects, arrays, strings, booleans, null; no undefined/functions/cycles). */
export function assertJsonValue(value: unknown, path: string, options: AssertJsonOptions = {}): void {
  const maxDepth = options.maxDepth ?? 80;
  const seen = new Set<object>();
  const walk = (v: unknown, p: string, depth: number): void => {
    if (depth > maxDepth) throw new SensorValidationError('invalid_json_value', 'JSON nesting is too deep', p);
    if (v === null || typeof v === 'string' || typeof v === 'boolean') return;
    if (typeof v === 'number') {
      if (!Number.isFinite(v)) throw new SensorValidationError('invalid_json_value', 'Non-finite number is not strict JSON', p);
      return;
    }
    if (Array.isArray(v)) {
      if (seen.has(v)) throw new SensorValidationError('invalid_json_value', 'Cyclic value is not JSON', p);
      seen.add(v);
      for (let i = 0; i < v.length; i++) {
        if (!(i in v)) throw new SensorValidationError('invalid_json_value', 'Sparse arrays are not JSON', p + '[' + i + ']');
        walk(v[i], p + '[' + i + ']', depth + 1);
      }
      seen.delete(v);
      return;
    }
    if (isPlainObject(v)) {
      if (seen.has(v)) throw new SensorValidationError('invalid_json_value', 'Cyclic value is not JSON', p);
      seen.add(v);
      for (const key of Object.keys(v)) walk(v[key], p + '.' + key, depth + 1);
      seen.delete(v);
      return;
    }
    throw new SensorValidationError('invalid_json_value', 'Unsupported JSON value type: ' + typeof v, p);
  };
  walk(value, path, 0);
}

/** ZH: 校验并深拷贝严格 JSON 值。 EN: Validate and deep-clone a strict JSON value. */
export function cloneJsonStrict<T>(value: T, path: string): T {
  assertJsonValue(value, path);
  const clone = (v: unknown): unknown => {
    if (v === null || typeof v !== 'object') return v;
    if (Array.isArray(v)) return v.map(clone);
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(v as Record<string, unknown>)) out[key] = clone((v as Record<string, unknown>)[key]);
    return out;
  };
  return clone(value) as T;
}

/** ZH: 桌面 _json_clean_dict：普通对象、严格 JSON、按 Python 默认分隔符排序后的字节数不超过 maxBytes，并深拷贝。 EN: Desktop _json_clean_dict: plain object, strict JSON, Python-default-separator sorted size <= maxBytes, deep clone. */
export function jsonCleanDict(raw: unknown, field: string, maxBytes: number, path = ''): Record<string, unknown> {
  if (raw === null || raw === undefined) return {};
  const p = path || field;
  if (!isPlainObject(raw)) throw new SensorValidationError('object_required', 'Expected an object for ' + field, p);
  const size = utf8ByteLength(pythonJsonStringify(raw, { sortKeys: true, ensureAscii: false, separators: 'default' }));
  if (size > maxBytes) throw new SensorValidationError('object_too_large', field + ' exceeds ' + maxBytes + ' bytes', p, { bytes: size, max_bytes: maxBytes });
  return cloneJsonStrict(raw, p);
}

/** ZH: 桌面 _basename：去除目录（Windows/POSIX 分隔符），仅保留文件名。 EN: Desktop _basename: strip directories (both Windows and POSIX separators), keep file name. */
export function basename(value: unknown): string {
  if (value === null || value === undefined) return '';
  const text = String(value).trim();
  if (!text) return '';
  const parts = text.replace(/\\/g, '/').replace(/\/+$/, '').split('/');
  return (parts[parts.length - 1] ?? '').trim();
}

/** ZH: 深度结构相等（对象键顺序无关）。 EN: Deep structural equality (object key order ignored). */
export function jsonDeepEqual(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== typeof b) return false;
  if (a === null || b === null || typeof a !== 'object') return false;
  if (Array.isArray(a) || Array.isArray(b)) {
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    for (let i = 0; i < a.length; i++) if (!jsonDeepEqual(a[i], b[i])) return false;
    return true;
  }
  const ao = a as Record<string, unknown>;
  const bo = b as Record<string, unknown>;
  const ak = Object.keys(ao);
  const bk = Object.keys(bo);
  if (ak.length !== bk.length) return false;
  for (const k of ak) {
    if (!Object.prototype.hasOwnProperty.call(bo, k)) return false;
    if (!jsonDeepEqual(ao[k], bo[k])) return false;
  }
  return true;
}
