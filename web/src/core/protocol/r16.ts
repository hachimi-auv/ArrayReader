// R16 resistance code table shared by simulator, recordings, heatmap and CSV.
// R16 电阻码表：六段量化、保留码、饱和/超量程/无效码，与桌面 r16.py 逐码一致。
export const SEGMENTS = [
  { base: 0, start: 0, step: 0.125 },
  { base: 32000, start: 4000, step: 1 },
  { base: 53000, start: 25000, step: 25 },
  { base: 56000, start: 100000, step: 250 },
  { base: 59600, start: 1_000_000, step: 2500 },
  { base: 63200, start: 10_000_000, step: 50000 }
] as const;

export const R16_MAX_CODE = 65000;
export const R16_MAX_OHMS = 100_000_000;
export const R16_SATURATED = 0xfffd;
export const R16_OVER_RANGE = 0xfffe;
export const R16_INVALID = 0xffff;
export const R16_MAX_RAW = 0xffff;

export type ResistanceQuality = 'ok' | 'reserved' | 'saturated' | 'overrange' | 'invalid';

export interface DecodedResistance {
  code: number;
  quality: ResistanceQuality;
  ohms: number | null;
  reason: string;
}

/** Build the 65,536-entry LUT once. Valid entries hold ohms; all others are NaN. */
export const R16_LUT: Float64Array = (() => {
  const lut = new Float64Array(65536);
  lut.fill(Number.NaN);
  for (let code = 0; code <= R16_MAX_CODE; code++) {
    let chosen: (typeof SEGMENTS)[number] = SEGMENTS[0]!;
    for (let i = SEGMENTS.length - 1; i >= 0; i--) {
      if (code >= SEGMENTS[i]!.base) {
        chosen = SEGMENTS[i]!;
        break;
      }
    }
    lut[code] = chosen.start + (code - chosen.base) * chosen.step;
  }
  return lut;
})();

export function encodeResistance(ohms: number | null | undefined): number {
  if (ohms === null || ohms === undefined || !Number.isFinite(ohms) || ohms < 0) return R16_INVALID;
  if (ohms > R16_MAX_OHMS) return R16_OVER_RANGE;
  for (let i = SEGMENTS.length - 1; i >= 0; i--) {
    const seg = SEGMENTS[i]!;
    if (ohms >= seg.start) {
      return seg.base + Math.floor((ohms - seg.start) / seg.step + 0.5);
    }
  }
  return R16_INVALID;
}

export function resistanceQuality(code: number): ResistanceQuality {
  if (!Number.isInteger(code) || code < 0 || code > 0xffff) return 'invalid';
  if (code <= R16_MAX_CODE) return 'ok';
  if (code === R16_SATURATED) return 'saturated';
  if (code === R16_OVER_RANGE) return 'overrange';
  if (code === R16_INVALID) return 'invalid';
  return 'reserved';
}

/** Decode to ohms; NaN for reserved and special codes (desktop decode_ohms semantics). */
export function decodeOhms(code: number): number {
  if (!Number.isInteger(code) || code < 0 || code > 0xffff) return Number.NaN;
  return R16_LUT[code]!;
}

/** Decode preserving raw code and explicit quality/reason for UI and CSV. */
export function decodeResistance(code: number): DecodedResistance {
  const safeCode = Number.isInteger(code) ? (code & 0xffff) : R16_INVALID;
  const quality = resistanceQuality(code);
  if (quality === 'ok') return { code: safeCode, quality, ohms: R16_LUT[safeCode]!, reason: '' };
  const reasons: Record<Exclude<ResistanceQuality, 'ok'>, string> = {
    reserved: 'reserved R16 code',
    saturated: 'front-end saturated (0xFFFD)',
    overrange: 'over hardware calibrated range (0xFFFE)',
    invalid: 'invalid or missing sample (0xFFFF)'
  };
  return { code: safeCode, quality, ohms: null, reason: reasons[quality] };
}

/** Convert an entire frame's uint16 codes to descriptors (no fake values for special codes). */
export function decodeMatrix(codes: Uint16Array | number[]): DecodedResistance[] {
  const out: DecodedResistance[] = new Array(codes.length);
  for (let i = 0; i < codes.length; i++) out[i] = decodeResistance(codes[i]!);
  return out;
}

export function qualityI18nKey(quality: ResistanceQuality | 'unconnected'): string {
  switch (quality) {
    case 'ok': return 'heatmap.qualityOk';
    case 'reserved': return 'heatmap.qualityReserved';
    case 'saturated': return 'heatmap.qualitySaturated';
    case 'overrange': return 'heatmap.qualityOverrange';
    case 'invalid': return 'heatmap.qualityInvalid';
    case 'unconnected': return 'heatmap.qualityMissing';
  }
}
