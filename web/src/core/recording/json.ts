// BigInt-preserving JSON parser/serializer for recording index/temps/manifest.
// 保留大整数的 JSON 读写：纳秒时间戳 (e.g. 1700000000000000000) 超出 JS Number 安全整数范围，
// 整数超出 ±2^53-1 时解析为 bigint；序列化 bigint 为原始十进制数字，绝不经过 Number。
// No Node-only APIs; works in browser and Node.

export type JsonLike = null | boolean | number | string | bigint | JsonLike[] | { [key: string]: JsonLike };

const MAX_SAFE = 9007199254740991n;
const NUMBER_RE = /^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/;

/**
 * Parse JSON preserving exact integers: integers inside ±(2^53-1) become number, larger integers
 * become bigint; decimals/exponents stay number. Rejects trailing garbage.
 */
export function parseJsonBigInts(text: string): unknown {
  let i = 0;
  const n = text.length;
  const fail = (msg: string): never => {
    throw new SyntaxError(msg + ' at position ' + i);
  };
  const skipWs = (): void => {
    while (i < n) {
      const c = text.charCodeAt(i);
      if (c === 0x20 || c === 0x09 || c === 0x0a || c === 0x0d) i += 1; else break;
    }
  };
  const parseString = (): string => {
    const start = i;
    i += 1; // opening quote
    while (i < n) {
      const ch = text[i];
      if (ch === '\\') { i += 2; continue; }
      if (ch === '"') {
        i += 1;
        return JSON.parse(text.slice(start, i)) as string;
      }
      i += 1;
    }
    return fail('unterminated string');
  };
  const parseValue = (): unknown => {
    skipWs();
    if (i >= n) return fail('unexpected end of input');
    const ch = text[i];
    if (ch === '{') {
      i += 1;
      const obj: Record<string, unknown> = {};
      skipWs();
      if (text[i] === '}') { i += 1; return obj; }
      for (;;) {
        skipWs();
        if (text[i] !== '"') fail('expected object key');
        const key = parseString();
        skipWs();
        if (text[i] !== ':') fail('expected colon');
        i += 1;
        obj[key] = parseValue();
        skipWs();
        const sep = text[i];
        if (sep === ',') { i += 1; continue; }
        if (sep === '}') { i += 1; return obj; }
        fail('expected comma or }');
      }
    }
    if (ch === '[') {
      i += 1;
      const arr: unknown[] = [];
      skipWs();
      if (text[i] === ']') { i += 1; return arr; }
      for (;;) {
        arr.push(parseValue());
        skipWs();
        const sep = text[i];
        if (sep === ',') { i += 1; continue; }
        if (sep === ']') { i += 1; return arr; }
        fail('expected comma or ]');
      }
    }
    if (ch === '"') return parseString();
    if (text.startsWith('true', i)) { i += 4; return true; }
    if (text.startsWith('false', i)) { i += 5; return false; }
    if (text.startsWith('null', i)) { i += 4; return null; }
    if (ch === '-' || (ch !== undefined && ch >= '0' && ch <= '9')) {
      const m = NUMBER_RE.exec(text.slice(i));
      if (!m) return fail('invalid number');
      const raw = m[0];
      i += raw.length;
      if (raw.includes('.') || raw.includes('e') || raw.includes('E')) return Number(raw);
      const big = BigInt(raw);
      if (big >= -MAX_SAFE && big <= MAX_SAFE) return Number(big);
      return big;
    }
    return fail('unexpected token');
  };
  const value = parseValue();
  skipWs();
  if (i !== n) fail('trailing data');
  return value;
}

function isEmpty(v: unknown): boolean {
  return v === undefined || typeof v === 'function' || typeof v === 'symbol';
}

/**
 * Serialize JSON-like data with bigint support. indent=0 -> compact (like Python separators=(",",":")),
 * indent>0 -> pretty with that many spaces (like Python indent=1/2). Property order is preserved.
 */
export function stringifyJsonBigInts(value: unknown, options: { indent?: number } = {}): string {
  const indent = Math.max(0, Math.trunc(options.indent ?? 0));
  const ser = (v: unknown, depth: number): string | undefined => {
    if (v === null) return 'null';
    if (v === undefined || typeof v === 'function' || typeof v === 'symbol') return undefined;
    if (typeof v === 'bigint') return v.toString();
    if (typeof v === 'number') return Number.isFinite(v) ? String(v) : 'null';
    if (typeof v === 'boolean') return v ? 'true' : 'false';
    if (typeof v === 'string') return JSON.stringify(v);
    if (Array.isArray(v)) {
      const parts: string[] = [];
      for (const item of v) {
        const s = ser(item, depth + 1);
        parts.push(s === undefined ? 'null' : s);
      }
      if (indent === 0) return '[' + parts.join(',') + ']';
      if (parts.length === 0) return '[]';
      const pad = ' '.repeat(indent * (depth + 1));
      const close = ' '.repeat(indent * depth);
      return '[\n' + parts.map((p) => pad + p).join(',\n') + '\n' + close + ']';
    }
    if (typeof v === 'object') {
      const obj = v as Record<string, unknown>;
      const keys = Object.keys(obj).filter((k) => !isEmpty(obj[k]));
      const parts: string[] = [];
      for (const k of keys) {
        const s = ser(obj[k], depth + 1);
        if (s === undefined) continue;
        parts.push(JSON.stringify(k) + (indent > 0 ? ': ' : ':') + s);
      }
      if (indent === 0) return '{' + parts.join(',') + '}';
      if (parts.length === 0) return '{}';
      const pad = ' '.repeat(indent * (depth + 1));
      const close = ' '.repeat(indent * depth);
      return '{\n' + parts.map((p) => pad + p).join(',\n') + '\n' + close + '}';
    }
    return JSON.stringify(String(v));
  };
  return ser(value, 0) ?? 'null';
}

/** Deep clone JSON-like data (preserves bigint; drops undefined object keys). */
export function cloneJsonLike<T>(value: T): T {
  if (value === null || typeof value !== 'object') return value;
  if (Array.isArray(value)) return value.map((x) => cloneJsonLike(x)) as unknown as T;
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(value as Record<string, unknown>)) {
    if (v === undefined) continue;
    out[k] = cloneJsonLike(v);
  }
  return out as T;
}

/** Convert a JSON value to bigint if it is an integer number/bigint/string; otherwise null. */
export function asBigIntOrNull(v: unknown): bigint | null {
  if (typeof v === 'bigint') return v;
  if (typeof v === 'number' && Number.isFinite(v) && Number.isInteger(v)) return BigInt(v);
  if (typeof v === 'string' && /^[+-]?\d+$/.test(v.trim())) {
    try { return BigInt(v.trim()); } catch { return null; }
  }
  return null;
}

/** Convert a JSON value to an integer number if safe; bigint allowed only if within safe range. */
export function asSafeIntOrNull(v: unknown): number | null {
  if (typeof v === 'bigint') return v >= -MAX_SAFE && v <= MAX_SAFE ? Number(v) : null;
  if (typeof v === 'number' && Number.isFinite(v) && Number.isInteger(v)) return v;
  if (typeof v === 'string' && /^[+-]?\d+$/.test(v.trim())) {
    const b = BigInt(v.trim());
    return b >= -MAX_SAFE && b <= MAX_SAFE ? Number(b) : null;
  }
  return null;
}
