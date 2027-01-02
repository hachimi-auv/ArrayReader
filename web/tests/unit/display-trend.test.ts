// Unit tests: TrendPeaks full-rate min/max aggregation, bucket pruning, pixel columns and gaps.
// 单测：趋势全速率峰谷聚合、时间桶裁剪、像素列与缺口。
import { describe, expect, it } from 'vitest';
import { TrendPeaks } from '../../src/core/display';

describe('TrendPeaks: bucket min/max aggregation', () => {
  it('keeps min, max, first, last and count per time bucket', () => {
    const peaks = new TrendPeaks({ bucketMs: 100, windowMs: 0, maxBuckets: 100 });
    peaks.push(0, 10);
    peaks.push(10, 1000); // transient peak
    peaks.push(20, 5);    // transient valley
    peaks.push(30, 20);
    peaks.push(100, 42);
    peaks.push(150, 43);
    const buckets = peaks.buckets();
    expect(buckets).toHaveLength(2);
    expect(buckets[0]).toMatchObject({ t0Ms: 0, t1Ms: 100, min: 5, max: 1000, first: 10, last: 20, count: 4 });
    expect(buckets[1]).toMatchObject({ t0Ms: 100, t1Ms: 200, min: 42, max: 43, first: 42, last: 43, count: 2 });
    expect(peaks.sampleCount).toBe(6);
    expect(peaks.size).toBe(2);
    const summary = peaks.summary();
    expect(summary).toMatchObject({ sampleCount: 6, bucketCount: 2, minMs: 0, maxMs: 200, minValue: 5, maxValue: 1000, peakToPeak: 995 });
  });

  it('merges buckets into pixel columns without losing extrema (columns and series)', () => {
    const peaks = new TrendPeaks({ bucketMs: 10, windowMs: 0, maxBuckets: 1000 });
    // 10 buckets of 10 ms = 100 ms, mapped to 5 pixel columns (20 ms each).
    const values: Array<[number, number]> = [
      [1, 10], [2, 500], [12, 11], [22, 9], [32, 12], [42, 800], [52, 13], [62, 14], [72, 7], [82, 15], [92, 16]
    ];
    for (const [t, v] of values) peaks.push(t, v);
    const cols = peaks.columns(5);
    expect(cols).toHaveLength(5);
    // Buckets at 0-10, 10-20, 20-30, ... merge into 20 ms pixel columns; first/last follow bucket time order.
    expect(cols[0]).toMatchObject({ index: 0, t0Ms: 0, t1Ms: 20, min: 10, max: 500, first: 10, last: 11, count: 3 });
    expect(cols[1]).toMatchObject({ index: 1, t0Ms: 20, t1Ms: 40, min: 9, max: 12, first: 9, last: 12, count: 2 });
    expect(cols[2]).toMatchObject({ index: 2, t0Ms: 40, t1Ms: 60, min: 13, max: 800, first: 800, last: 13, count: 2 });
    expect(cols[3]).toMatchObject({ index: 3, t0Ms: 60, t1Ms: 80, min: 7, max: 14, first: 14, last: 7, count: 2 });
    expect(cols[4]).toMatchObject({ index: 4, t0Ms: 80, t1Ms: 100, min: 15, max: 16, first: 15, last: 16, count: 2 });
    const series = peaks.series(5);
    expect(series.xs).toHaveLength(5);
    expect(series.min).toEqual([10, 9, 13, 7, 15]);
    expect(series.max).toEqual([500, 12, 800, 14, 16]);
    expect(series.last).toEqual([11, 12, 13, 7, 16]);
    expect(series.first).toEqual([10, 9, 800, 14, 15]);
    expect(series.counts).toEqual([3, 2, 2, 2, 2]);
    expect(series.minValue).toBe(7);
    expect(series.maxValue).toBe(800);
    expect(series.peakToPeak).toBe(793);
    expect(series.gaps).toBe(0);
    expect(series.xs[0]).toBeCloseTo(0.01, 6); // 10 ms column centre in seconds
  });

  it('does not swallow a single-sample spike or dip at high source rates', () => {
    // 2000 Hz for 2 s => 4000 samples; 200 px chart over 10 s window => 50 ms/px => 100 samples/px.
    const peaks = new TrendPeaks({ bucketMs: 20, windowMs: 10000, maxBuckets: 3000 });
    let spike = 0; let dip = 0;
    for (let i = 0; i < 4000; i++) {
      const tMs = i * 0.5;
      let v = 1000 + Math.sin(i / 50) * 5;
      if (i === 1001) { v = 123456; spike = i; } // one-sample high transient
      if (i === 2501) { v = 1; dip = i; }         // one-sample low transient
      peaks.push(tMs, v);
    }
    expect(peaks.sampleCount).toBe(4000);
    const series = peaks.series(200, { originMs: 0 });
    expect(series.sampleCount).toBe(4000);
    expect(Math.max(...series.max.filter((v): v is number => v !== null))).toBe(123456);
    expect(Math.min(...series.min.filter((v): v is number => v !== null))).toBe(1);
    expect(series.peakToPeak).toBe(123455);
    // A naive display-rate sampling (60 Hz = every ~33rd sample) would miss both transients; peak buckets retain them.
    const naiveSamples: number[] = [];
    for (let i = 0; i < 4000; i += 33) naiveSamples.push(i);
    expect(naiveSamples.includes(spike)).toBe(false);
    expect(naiveSamples.includes(dip)).toBe(false);
    // Bucket width 20 ms = 40 samples at 2 kHz, so the spike and dip each live in their own bucket.
    expect(peaks.buckets().some((b) => b.max === 123456)).toBe(true);
    expect(peaks.buckets().some((b) => b.min === 1)).toBe(true);
  });

  it('preserves peaks when the chart width shrinks below the bucket resolution', () => {
    const peaks = new TrendPeaks({ bucketMs: 10, windowMs: 0, maxBuckets: 500 });
    for (let i = 0; i < 100; i++) peaks.push(i * 10, 100 + i);
    const wide = peaks.series(100);
    const narrow = peaks.series(8);
    expect(Math.max(...(wide.max as number[]))).toBe(199);
    expect(Math.min(...(wide.min as number[]))).toBe(100);
    expect(Math.max(...(narrow.max as number[]))).toBe(199);
    expect(Math.min(...(narrow.min as number[]))).toBe(100);
    expect(narrow.xs).toHaveLength(8);
    expect(narrow.gaps).toBe(0);
  });
});

describe('TrendPeaks: window pruning, invalid values and gaps', () => {
  it('keeps only the rolling window and tracks out-of-window samples', () => {
    const peaks = new TrendPeaks({ bucketMs: 10, windowMs: 1000, maxBuckets: 5000 });
    for (let i = 0; i <= 3000; i += 10) peaks.push(i, i);
    const buckets = peaks.buckets();
    expect(buckets[buckets.length - 1]!.t0Ms).toBe(3000);
    expect(buckets[0]!.t0Ms).toBeGreaterThanOrEqual(2000);
    expect(buckets.length).toBeLessThanOrEqual(102);
    expect(peaks.summary().minValue).toBeGreaterThanOrEqual(2000);
    // An old sample outside the window is ignored, not inserted.
    const before = peaks.size;
    expect(peaks.push(100, 5)).toBe(false);
    expect(peaks.outOfWindowSampleCount).toBe(1);
    expect(peaks.size).toBe(before);
    expect(peaks.summary().maxValue).toBe(3000);
  });

  it('ignores null/NaN values so gaps remain visible instead of fake zeros', () => {
    const peaks = new TrendPeaks({ bucketMs: 100, windowMs: 0, maxBuckets: 100 });
    expect(peaks.push(0, 10)).toBe(true);
    expect(peaks.push(50, null)).toBe(false);
    expect(peaks.push(60, Number.NaN)).toBe(false);
    expect(peaks.push(Number.NaN, 5)).toBe(false);
    expect(peaks.push(300, 20)).toBe(true);
    expect(peaks.sampleCount).toBe(2);
    expect(peaks.invalidSampleCount).toBe(3);
    // Bucket 2 (200..300) has data; empty middle buckets are gaps in the series.
    const series = peaks.series(4, { minMs: 0, maxMs: 400 });
    expect(series.xs).toHaveLength(4);
    // Pixel column 0 (0-100 ms) holds t=0; column 3 (300-400 ms) holds t=300; columns 1-2 are gaps.
    expect(series.max[0]).toBe(10);
    expect(series.max[1]).toBeNull();
    expect(series.max[2]).toBeNull();
    expect(series.max[3]).toBe(20);
    expect(series.gaps).toBe(2);
  });

  it('handles out-of-order samples inside the window and empty state safely', () => {
    const empty = new TrendPeaks();
    expect(empty.series(100).xs).toEqual([]);
    expect(empty.columns(100)).toEqual([]);
    expect(empty.summary().minMs).toBeNull();
    const peaks = new TrendPeaks({ bucketMs: 100, windowMs: 0, maxBuckets: 100 });
    peaks.push(250, 30);
    peaks.push(210, 10);
    peaks.push(280, 20);
    peaks.push(150, 999);
    const buckets = peaks.buckets();
    expect(buckets.map((b) => b.t0Ms)).toEqual([100, 200]);
    const second = buckets[1]!;
    expect(second).toMatchObject({ min: 10, max: 30, first: 30, last: 20, count: 3 });
    // Width is clamped to at least 1 column and at most 4096; output columns never exceed bucket slots
    // (slot-aligned mapping avoids artificial pixel gaps).
    expect(peaks.series(0).xs).toHaveLength(1);
    expect(peaks.series(100000).xs.length).toBe(2);
    expect(peaks.series(100000).xs.length).toBeLessThanOrEqual(4096);
  });

  it('caps bucket memory with maxBuckets and resets cleanly', () => {
    const peaks = new TrendPeaks({ bucketMs: 10, windowMs: 0, maxBuckets: 20 });
    for (let i = 0; i < 100; i++) peaks.push(i * 10, i);
    expect(peaks.size).toBe(20);
    const buckets = peaks.buckets();
    expect(buckets[0]!.t0Ms).toBe(800);
    expect(buckets[buckets.length - 1]!.t0Ms).toBe(990);
    const v = peaks.version;
    peaks.push(1000, 500);
    expect(peaks.version).toBeGreaterThan(v);
    peaks.reset();
    expect(peaks.size).toBe(0);
    expect(peaks.sampleCount).toBe(0);
    expect(peaks.version).toBe(0);
    expect(peaks.summary().minValue).toBeNull();
    expect(peaks.push(5, 7)).toBe(true);
    expect(peaks.buckets()).toHaveLength(1);
  });

  it('supports a fixed range / origin and returns sampleCount and bucketCount', () => {
    const peaks = new TrendPeaks({ bucketMs: 100, windowMs: 0, maxBuckets: 100 });
    for (let i = 0; i < 10; i++) peaks.push(i * 100 + 50, i);
    const series = peaks.series(10, { minMs: 0, maxMs: 1000, originMs: 0 });
    expect(series.minMs).toBe(0);
    expect(series.maxMs).toBe(1000);
    expect(series.originMs).toBe(0);
    expect(series.xs[0]).toBeCloseTo(0.05, 6);
    expect(series.xs[9]).toBeCloseTo(0.95, 6);
    expect(series.bucketCount).toBe(10);
    expect(series.sampleCount).toBe(10);
    // Default origin is the window minimum so the chart starts at 0 s; only bucket slots inside the range are kept.
    const windowed = peaks.series(10, { minMs: 500, maxMs: 1000 });
    expect(windowed.xs).toHaveLength(5);
    expect(windowed.xs[0]).toBeCloseTo(0.05, 6);
    expect(Math.max(...(windowed.last as number[]))).toBe(9);
  });
});
