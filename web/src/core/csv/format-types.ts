// Type-only re-exports to avoid runtime cycles between format.ts and types.ts.
export type Measure = 'ohm' | 'code' | 'quality' | 'pressure';
export type QualityCode = 'ok' | 'reserved' | 'saturated' | 'over_range' | 'invalid';
