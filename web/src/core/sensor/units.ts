// Resistance / pressure unit detection and conversion, ported from desktop calibration.py.
// ZH: 电阻/压力单位识别与换算，移植自桌面 calibration.py。
//     规则：M=兆、m=毫、k=千，前缀大小写必须明确；全小写 mω/mohm/mpa/mbar 等按歧义拒绝；
//     不支持的前缀/单位明确拒绝，绝不静默按 Ω/Pa 处理。存储单位电阻保留 Ω/kΩ/MΩ/mΩ，压力统一 kPa。

import { UnitError } from './errors';

export type UnitKind = 'resistance' | 'pressure';

export interface UnitDetection {
  kind: UnitKind;
  raw: string;
  /** ZH: 换算到 Ω（电阻）或 kPa（压力）的倍率；problem 非空时为 null。 EN: Scale to Ω / kPa; null when problem is set. */
  scale: number | null;
  /** ZH: 存储/显示单位（压力固定 kPa）。 EN: Storage/display unit (pressure always kPa). */
  unit: string | null;
  /** ZH: 原始输入单位标签（如 MPa/mPa）。 EN: Original input label (e.g. MPa/mPa). */
  label: string;
  problem: 'ambiguous' | 'unsupported' | null;
}

interface Candidate {
  scale: number | null;
  unit: string | null;
  label: string | null;
  token: string;
  ambiguous: boolean;
}

const CN_R_PREFIXES: ReadonlyArray<readonly [string, number | null, string | null]> = [
  ['千兆欧', null, null], ['兆欧', 1_000_000.0, 'MΩ'], ['千欧', 1_000.0, 'kΩ'], ['毫欧', 0.001, 'mΩ'],
  ['吉欧', null, null], ['太欧', null, null], ['纳欧', null, null], ['微欧', null, null],
  ['皮欧', null, null], ['百欧', null, null], ['十欧', null, null],
];

const CN_P_PREFIXES: ReadonlyArray<readonly [string, number | null, string | null, string]> = [
  ['千兆帕', null, null, 'GPa'], ['兆帕', 1000.0, 'kPa', 'MPa'], ['千帕', 1.0, 'kPa', 'kPa'],
  ['百帕', 0.1, 'kPa', 'hPa'], ['毫帕', 0.000001, 'kPa', 'mPa'], ['吉帕', null, null, 'GPa'],
  ['太帕', null, null, 'TPa'], ['微帕', null, null, 'µPa'], ['纳帕', null, null, 'nPa'],
  ['皮帕', null, null, 'pPa'],
  ['兆巴', 100000000.0, 'kPa', 'Mbar'], ['千巴', 100000.0, 'kPa', 'kbar'],
  ['百巴', 10000.0, 'kPa', 'hbar'], ['十巴', 1000.0, 'kPa', '10bar'],
  ['毫巴', 0.1, 'kPa', 'mbar'], ['厘巴', 0.01, 'kPa', 'cbar'],
  ['吉巴', null, null, 'Gbar'], ['太巴', null, null, 'Tbar'], ['微巴', null, null, 'µbar'],
  ['纳巴', null, null, 'nbar'], ['皮巴', null, null, 'pbar'],
];

const EN_R_SPELLED: Readonly<Record<string, readonly [number | null, string | null]>> = {
  megaohm: [1_000_000.0, 'MΩ'], megohm: [1_000_000.0, 'MΩ'],
  kiloohm: [1_000.0, 'kΩ'], kilohm: [1_000.0, 'kΩ'],
  milliohm: [0.001, 'mΩ'],
  gigaohm: [null, null], teraohm: [null, null], microohm: [null, null],
  nanoohm: [null, null], picoohm: [null, null],
};

const EN_P_SPELLED: Readonly<Record<string, readonly [number | null, string | null, string | null]>> = {
  megapascal: [1000.0, 'kPa', 'MPa'], kilopascal: [1.0, 'kPa', 'kPa'], hectopascal: [0.1, 'kPa', 'hPa'],
  millipascal: [0.000001, 'kPa', 'mPa'], decipascal: [0.01, 'kPa', 'dPa'], pascal: [0.001, 'kPa', 'Pa'],
  gigapascal: [null, null, null], terapascal: [null, null, null], micropascal: [null, null, null],
  nanopascal: [null, null, null], picopascal: [null, null, null],
  megabar: [100000000.0, 'kPa', 'Mbar'], kilobar: [100000.0, 'kPa', 'kbar'],
  hectobar: [10000.0, 'kPa', 'hbar'], millibar: [0.1, 'kPa', 'mbar'],
  gigabar: [null, null, null], bar: [100.0, 'kPa', 'bar'],
};

const EN_R_SPELLED_RE = /(?<![a-z])(megaohm|megohm|kiloohm|kilohm|milliohm|gigaohm|teraohm|microohm|nanoohm|picoohm)/g;
const EN_P_SPELLED_RE = /(?<![a-z])(megapascal|kilopascal|hectopascal|millipascal|decipascal|gigapascal|terapascal|micropascal|nanopascal|picopascal|megabar|kilobar|hectobar|millibar|gigabar|bar|pascal)/g;
const R_UNIT_SYMBOL_RE = /(?<![A-Za-zµμ])([A-Za-zµμ]{0,2})[\s_\-]*(Ω|ω|[Oo][Hh][Mm][Ss]?)/g;
const P_UNIT_SYMBOL_RE = /(?<![A-Za-zµμ])([A-Za-zµμ]{0,2})[\s_\-]*([Pp][Aa]|[Bb][Aa][Rr])/g;

/** ZH: 桌面 _unit_text：None -> ""；U+2126 OHM SIGN 归一为 Ω。 EN: Desktop _unit_text: None -> "", U+2126 OHM SIGN normalized to Ω. */
function unitText(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'boolean') return value ? 'True' : 'False';
  return String(value).replace(/\u2126/g, 'Ω');
}

function replaceAll(text: string, token: string): string {
  return text.split(token).join('');
}

function collectCandidates(raw: string, kind: UnitKind): Candidate[] {
  const out: Candidate[] = [];
  const compact = raw.replace(/[\s_\-]+/g, '');
  const low = compact.toLowerCase();
  if (kind === 'resistance') {
    let rest = compact;
    for (const [token, scale, unit] of CN_R_PREFIXES) {
      if (rest.includes(token)) {
        out.push({ scale, unit, label: unit, token, ambiguous: false });
        rest = replaceAll(rest, token);
      }
    }
    if (rest.includes('欧')) {
      out.push({ scale: 1.0, unit: 'Ω', label: 'Ω', token: '欧', ambiguous: false });
      rest = replaceAll(rest, '欧');
    }
    if (rest.includes('欧')) out.push({ scale: null, unit: null, label: null, token: '欧', ambiguous: false });
    for (const m of low.matchAll(EN_R_SPELLED_RE)) {
      const entry = EN_R_SPELLED[m[1]!]!;
      out.push({ scale: entry[0], unit: entry[1], label: entry[1], token: m[1]!, ambiguous: false });
    }
    for (const m of raw.matchAll(R_UNIT_SYMBOL_RE)) {
      const pre = m[1] ?? '';
      const unitRaw = m[2]!;
      const token = pre + unitRaw;
      if (pre === '') out.push({ scale: 1.0, unit: 'Ω', label: 'Ω', token, ambiguous: false });
      else if (pre === 'k' || pre === 'K') out.push({ scale: 1000.0, unit: 'kΩ', label: 'kΩ', token, ambiguous: false });
      else if (pre === 'M') out.push({ scale: 1_000_000.0, unit: 'MΩ', label: 'MΩ', token, ambiguous: false });
      else if (pre === 'm') {
        // ZH: 全小写 mω/mohm 无法区分 MΩ 与 mΩ → 歧义；mΩ/mOhm 才表示毫欧。 EN: all-lowercase mω/mohm is ambiguous; mΩ/mOhm means milli.
        // ZH: Python str.isupper() 把希腊大写 Ω 视为大写，因此 mΩ 是毫欧、mω 才是歧义。 EN: Python isupper() treats Greek capital Ω as uppercase, so mΩ is milli while mω is ambiguous.
        if (/[A-Z]/.test(unitRaw) || unitRaw.includes('Ω')) out.push({ scale: 0.001, unit: 'mΩ', label: 'mΩ', token, ambiguous: false });
        else out.push({ scale: null, unit: null, label: null, token, ambiguous: true });
      } else out.push({ scale: null, unit: null, label: null, token, ambiguous: false });
    }
  } else {
    let rest = compact;
    for (const [token, scale, unit, label] of CN_P_PREFIXES) {
      if (rest.includes(token)) {
        out.push({ scale, unit, label: scale !== null ? label : null, token, ambiguous: false });
        rest = replaceAll(rest, token);
      }
    }
    if (rest.includes('帕')) {
      out.push({ scale: 0.001, unit: 'kPa', label: 'Pa', token: '帕', ambiguous: false });
      rest = replaceAll(rest, '帕');
    }
    if (rest.includes('巴')) {
      out.push({ scale: 100.0, unit: 'kPa', label: 'bar', token: '巴', ambiguous: false });
      rest = replaceAll(rest, '巴');
    }
    for (const m of low.matchAll(EN_P_SPELLED_RE)) {
      const entry = EN_P_SPELLED[m[1]!]!;
      out.push({ scale: entry[0], unit: entry[1], label: entry[0] !== null ? entry[2] : null, token: m[1]!, ambiguous: false });
    }
    for (const m of raw.matchAll(P_UNIT_SYMBOL_RE)) {
      const pre = m[1] ?? '';
      const unitRaw = m[2]!;
      const token = pre + unitRaw;
      const isPa = unitRaw.toLowerCase() === 'pa';
      const base = isPa ? 0.001 : 100.0;
      const baseLabel = isPa ? 'Pa' : 'bar';
      if (pre === '') out.push({ scale: base, unit: 'kPa', label: baseLabel, token, ambiguous: false });
      else if (pre === 'k' || pre === 'K') out.push({ scale: 1000.0 * base, unit: 'kPa', label: 'k' + baseLabel, token, ambiguous: false });
      else if (pre === 'h' || pre === 'H') out.push({ scale: 100.0 * base, unit: 'kPa', label: 'h' + baseLabel, token, ambiguous: false });
      else if (pre === 'M') out.push({ scale: 1_000_000.0 * base, unit: 'kPa', label: 'M' + baseLabel, token, ambiguous: false });
      else if (pre === 'm') {
        // ZH: 全小写 mpa/mbar 无法区分 MPa/Mbar 与 mPa/mbar → 歧义。 EN: all-lowercase mpa/mbar is ambiguous.
        if (/[A-Z]/.test(unitRaw)) out.push({ scale: 0.001 * base, unit: 'kPa', label: 'm' + baseLabel, token, ambiguous: false });
        else out.push({ scale: null, unit: null, label: null, token, ambiguous: true });
      } else out.push({ scale: null, unit: null, label: null, token, ambiguous: false });
    }
  }
  return out;
}

/**
 * ZH: 识别电阻/压力单位文本，区分可用、歧义（全小写 m 前缀、多写法冲突）与不支持。
 * EN: Detect a resistance/pressure unit, distinguishing usable, ambiguous (all-lowercase m prefix, conflicting spellings) and unsupported.
 */
export function detectUnit(text: unknown, kind: UnitKind = 'resistance'): UnitDetection {
  const raw = unitText(text);
  const k: UnitKind = kind === 'pressure' ? 'pressure' : 'resistance';
  const cands = collectCandidates(raw, k);
  if (cands.length === 0) return { kind: k, raw, scale: null, unit: null, label: '', problem: 'unsupported' };
  if (cands.some((c) => c.ambiguous)) return { kind: k, raw, scale: null, unit: null, label: '', problem: 'ambiguous' };
  const valid = cands.filter((c) => c.scale !== null);
  const invalid = cands.filter((c) => c.scale === null);
  if (invalid.length > 0) {
    return { kind: k, raw, scale: null, unit: null, label: '', problem: cands.length > 1 ? 'ambiguous' : 'unsupported' };
  }
  const scales = new Set(valid.map((c) => Number(c.scale!.toFixed(12))));
  if (scales.size > 1) return { kind: k, raw, scale: null, unit: null, label: '', problem: 'ambiguous' };
  const first = valid[0]!;
  return { kind: k, raw, scale: first.scale, unit: first.unit, label: first.label ?? '', problem: null };
}

/** ZH: 与桌面 _resolve_unit 相同：歧义/不支持抛 UnitError；返回带非空 scale/unit 的结果。 EN: Same as desktop _resolve_unit: throws UnitError on ambiguity/unsupported; returns a detection with non-null scale/unit. */
export function resolveUnit(header: unknown, kind: UnitKind, override?: string | null): UnitDetection & { scale: number; unit: string } {
  const text = override !== null && override !== undefined && override !== '' ? override : header;
  const det = detectUnit(text, kind);
  if (det.problem === 'ambiguous') throw new UnitError(kind, det.raw, 'ambiguous');
  if (det.problem) throw new UnitError(kind, det.raw, 'unsupported');
  return det as UnitDetection & { scale: number; unit: string };
}

function requireNumber(value: unknown, what: string): number {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    throw new RangeError(what + ' must be a finite number');
  }
  return value;
}

/** ZH: 将给定单位的电阻值换算为 Ω。 EN: Convert a resistance value in the given unit to Ω. */
export function resistanceToOhm(value: number, unit: unknown = 'Ω'): number {
  const det = resolveUnit(unit, 'resistance');
  return requireNumber(value, 'resistance') * det.scale;
}

/** ZH: 将 Ω 值换算为指定电阻单位。 EN: Convert Ω into the requested resistance unit. */
export function resistanceFromOhm(ohm: number, unit: unknown = 'Ω'): number {
  const det = resolveUnit(unit, 'resistance');
  return requireNumber(ohm, 'resistance') / det.scale;
}

/** ZH: 将给定单位的压力值换算为 kPa。 EN: Convert a pressure value in the given unit to kPa. */
export function pressureToKpa(value: number, unit: unknown = 'kPa'): number {
  const det = resolveUnit(unit, 'pressure');
  return requireNumber(value, 'pressure') * det.scale;
}

/** ZH: 将 kPa 值换算为指定压力单位。 EN: Convert kPa into the requested pressure unit. */
export function pressureFromKpa(kpa: number, unit: unknown = 'kPa'): number {
  const det = resolveUnit(unit, 'pressure');
  return requireNumber(kpa, 'pressure') / det.scale;
}

/** ZH: 供测试/研究记录使用：列出常用单位识别结果。 EN: Exposed for research/tests: unit text helper. */
export function normalizeUnitText(value: unknown): string {
  return unitText(value);
}
