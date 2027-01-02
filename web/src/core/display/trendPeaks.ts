// Full-rate trend peak/valley aggregation. Every received sample is folded into a fixed time bucket
// that keeps min/max/first/last/count, so high-rate transients are never lost when the chart renders
// slower than the data source. Rendering merges buckets into pixel columns without dropping extrema.
// 全速率趋势峰谷聚合：每个样本按时间桶保留 min/max/first/last/count，避免按显示节拍抽样吞掉峰谷；
// 渲染时把时间桶合并到像素列并保留极值。

export interface TrendPeaksOptions {
  /** Time bucket width in ms. / 时间桶宽度 ms（默认 20）。 */
  bucketMs?: number;
  /** Rolling window kept in ms; 0 disables time pruning. / 保留窗口 ms；0 表示不按时间裁剪（默认 10000）。 */
  windowMs?: number;
  /** Hard cap of buckets kept. / 最多保留桶数（默认 3000）。 */
  maxBuckets?: number;
}

export interface TrendPeakBucket {
  /** Bucket start/end time in ms. / 桶起止时间 ms。 */
  t0Ms: number;
  t1Ms: number;
  min: number;
  max: number;
  first: number;
  last: number;
  count: number;
}

export interface TrendPeakColumn {
  /** Pixel column index within the requested width. / 请求宽度内的像素列索引。 */
  index: number;
  t0Ms: number;
  t1Ms: number;
  min: number;
  max: number;
  first: number;
  last: number;
  count: number;
}

export interface TrendPeakSeries {
  /** Column centre times in seconds relative to originMs. / 列中心时间（相对 originMs 的秒）。 */
  xs: number[];
  min: Array<number | null>;
  max: Array<number | null>;
  first: Array<number | null>;
  last: Array<number | null>;
  counts: number[];
  minMs: number;
  maxMs: number;
  originMs: number;
  bucketCount: number;
  sampleCount: number;
  minValue: number | null;
  maxValue: number | null;
  /** max(max) - min(min) across the window; 0 when empty. / 窗口内峰峰值；空时为 0。 */
  peakToPeak: number | null;
  /** Number of empty pixel columns (gaps). / 空像素列（缺口）数。 */
  gaps: number;
}

export interface TrendPeaksSummary {
  sampleCount: number;
  bucketCount: number;
  minMs: number | null;
  maxMs: number | null;
  minValue: number | null;
  maxValue: number | null;
  peakToPeak: number | null;
  bucketMs: number;
  windowMs: number;
}

interface InternalBucket {
  index: number;
  t0Ms: number;
  min: number;
  max: number;
  first: number;
  last: number;
  count: number;
}

function clampWidth(widthPx: number): number {
  const w = Math.floor(Number(widthPx));
  if (!Number.isFinite(w)) return 120;
  return Math.max(1, Math.min(4096, w));
}

export class TrendPeaks {
  readonly bucketMs: number;
  readonly windowMs: number;
  readonly maxBuckets: number;
  private readonly bucketsByIndex = new Map<number, InternalBucket>();
  private latestTMs: number | null = null;
  private versionValue = 0;
  private validSamples = 0;
  private invalidSamples = 0;
  private outOfWindowSamples = 0;
  private minValueSeen: number | null = null;
  private maxValueSeen: number | null = null;

  constructor(options: TrendPeaksOptions = {}) {
    const bucketMs = Number(options.bucketMs ?? 20);
    this.bucketMs = Number.isFinite(bucketMs) && bucketMs >= 1 ? Math.min(60000, Math.round(bucketMs * 1000) / 1000) : 20;
    const windowMs = Number(options.windowMs ?? 10000);
    this.windowMs = Number.isFinite(windowMs) && windowMs >= 0 ? windowMs : 10000;
    const maxBuckets = Number(options.maxBuckets ?? 3000);
    this.maxBuckets = Number.isFinite(maxBuckets) && maxBuckets >= 8 ? Math.floor(maxBuckets) : 3000;
  }

  /** Monotonic change counter; useful to skip chart redraws. / 递增变更计数，用于跳过无变化重绘。 */
  get version(): number {
    return this.versionValue;
  }

  /** Valid samples incorporated since creation/reset. / 已纳入的有效样本数。 */
  get sampleCount(): number {
    return this.validSamples;
  }

  get invalidSampleCount(): number {
    return this.invalidSamples;
  }

  get outOfWindowSampleCount(): number {
    return this.outOfWindowSamples;
  }

  get size(): number {
    return this.bucketsByIndex.size;
  }

  /**
   * Fold one sample into its time bucket. Non-finite values/time are counted as invalid and ignored.
   * Null/NaN values never create a bucket, so gaps stay visible instead of becoming fake zeros.
   * 将单个样本并入时间桶；非有限值/时间记为无效并忽略；null/NaN 不建桶以保留缺口。
   */
  push(tMs: number, value: number | null | undefined): boolean {
    if (!Number.isFinite(tMs) || value === null || value === undefined || !Number.isFinite(value)) {
      this.invalidSamples++;
      return false;
    }
    const t = tMs as number;
    const v = value as number;
    if (this.latestTMs === null || t > this.latestTMs) this.latestTMs = t;
    const index = Math.floor(t / this.bucketMs);
    // Drop samples far behind the newest sample (outside the rolling window).
    if (this.windowMs > 0) {
      const minAllowed = Math.floor((this.latestTMs - this.windowMs) / this.bucketMs);
      if (index < minAllowed) {
        this.outOfWindowSamples++;
        return false;
      }
    }
    let bucket = this.bucketsByIndex.get(index);
    if (!bucket) {
      bucket = { index, t0Ms: index * this.bucketMs, min: v, max: v, first: v, last: v, count: 1 };
      this.bucketsByIndex.set(index, bucket);
    } else {
      if (v < bucket.min) bucket.min = v;
      if (v > bucket.max) bucket.max = v;
      bucket.last = v;
      bucket.count++;
    }
    this.validSamples++;
    if (this.minValueSeen === null || v < this.minValueSeen) this.minValueSeen = v;
    if (this.maxValueSeen === null || v > this.maxValueSeen) this.maxValueSeen = v;
    this.versionValue++;
    this.prune();
    return true;
  }

  /** Fold a batch of samples in chronological order. / 批量并入样本（按时间顺序）。 */
  pushMany(samples: Iterable<{ tMs: number; value: number | null }>): number {
    let accepted = 0;
    for (const s of samples) if (this.push(s.tMs, s.value)) accepted++;
    return accepted;
  }

  reset(): void {
    this.bucketsByIndex.clear();
    this.latestTMs = null;
    this.versionValue = 0;
    this.validSamples = 0;
    this.invalidSamples = 0;
    this.outOfWindowSamples = 0;
    this.minValueSeen = null;
    this.maxValueSeen = null;
  }

  private prune(): void {
    const latest = this.latestTMs;
    if (latest !== null && this.windowMs > 0) {
      const minAllowed = Math.floor((latest - this.windowMs) / this.bucketMs);
      for (const [key, bucket] of this.bucketsByIndex) {
        if (key < minAllowed) this.bucketsByIndex.delete(key);
        else if (bucket.index < minAllowed) this.bucketsByIndex.delete(key);
      }
    }
    if (this.bucketsByIndex.size > this.maxBuckets) {
      const keys = Array.from(this.bucketsByIndex.keys()).sort((a, b) => a - b);
      const drop = keys.length - this.maxBuckets;
      for (let i = 0; i < drop; i++) this.bucketsByIndex.delete(keys[i]!);
    }
  }

  /** Sorted copies of all retained buckets. / 按时间排序的桶副本。 */
  buckets(): TrendPeakBucket[] {
    const list = Array.from(this.bucketsByIndex.values()).sort((a, b) => a.index - b.index);
    return list.map((b) => ({ t0Ms: b.t0Ms, t1Ms: b.t0Ms + this.bucketMs, min: b.min, max: b.max, first: b.first, last: b.last, count: b.count }));
  }

  summary(): TrendPeaksSummary {
    const list = this.bucketsByIndex.size > 0 ? Array.from(this.bucketsByIndex.values()).sort((a, b) => a.index - b.index) : [];
    const first = list[0];
    const last = list[list.length - 1];
    let minValue: number | null = null;
    let maxValue: number | null = null;
    for (const b of list) {
      if (minValue === null || b.min < minValue) minValue = b.min;
      if (maxValue === null || b.max > maxValue) maxValue = b.max;
    }
    return {
      sampleCount: this.validSamples,
      bucketCount: list.length,
      minMs: first ? first.t0Ms : null,
      maxMs: last ? last.t0Ms + this.bucketMs : null,
      minValue,
      maxValue,
      peakToPeak: minValue !== null && maxValue !== null ? maxValue - minValue : null,
      bucketMs: this.bucketMs,
      windowMs: this.windowMs
    };
  }

  /**
   * Column layout on the bucket slot grid: one output column per bucket slot while the slots fit, otherwise
   * merge several adjacent slots into one pixel column. Slot-aligned mapping avoids artificial gaps when the
   * bucket width is coarser than a pixel column; missing slots stay null (true gaps).
   * 列布局基于时间桶槽位网格：槽位数不超过宽度时每槽一列（桶宽大于像素宽也不会产生假缺口）；否则相邻槽合并；
   * 真正缺失的槽位保持 null 缺口。
   */
  private slotLayout(widthPx: number, range: { minMs?: number; maxMs?: number } = {}): {
    list: InternalBucket[];
    startSlot: number;
    endSlot: number;
    totalSlots: number;
    totalCols: number;
    minMs: number;
    maxMs: number;
    colWidth: number;
  } | null {
    const list = Array.from(this.bucketsByIndex.values()).sort((a, b) => a.index - b.index);
    if (list.length === 0) return null;
    const width = clampWidth(widthPx);
    const minMsRaw = range.minMs ?? list[0]!.t0Ms;
    const maxMsRaw = range.maxMs ?? list[list.length - 1]!.t0Ms + this.bucketMs;
    const startSlot = Math.floor(minMsRaw / this.bucketMs);
    const endSlot = Math.max(startSlot, Math.ceil(Math.max(maxMsRaw, minMsRaw + this.bucketMs) / this.bucketMs) - 1);
    const totalSlots = endSlot - startSlot + 1;
    const totalCols = Math.max(1, Math.min(width, totalSlots));
    const minMs = startSlot * this.bucketMs;
    const maxMs = (endSlot + 1) * this.bucketMs;
    return { list, startSlot, endSlot, totalSlots, totalCols, minMs, maxMs, colWidth: (maxMs - minMs) / totalCols };
  }

  /**
   * Merge time buckets into at most widthPx pixel columns, keeping min/max in each column.
   * 合并时间桶到至多 widthPx 个像素列，每列保留 min/max。
   */
  columns(widthPx: number, range: { minMs?: number; maxMs?: number } = {}): TrendPeakColumn[] {
    const layout = this.slotLayout(widthPx, range);
    if (!layout) return [];
    const merged = new Map<number, TrendPeakColumn>();
    for (const b of layout.list) {
      if (b.index < layout.startSlot || b.index > layout.endSlot) continue;
      const idx = Math.min(layout.totalCols - 1, Math.floor(((b.index - layout.startSlot) * layout.totalCols) / layout.totalSlots));
      const t0 = layout.minMs + idx * layout.colWidth;
      const existing = merged.get(idx);
      if (!existing) {
        merged.set(idx, { index: idx, t0Ms: t0, t1Ms: t0 + layout.colWidth, min: b.min, max: b.max, first: b.first, last: b.last, count: b.count });
      } else {
        if (b.min < existing.min) existing.min = b.min;
        if (b.max > existing.max) existing.max = b.max;
        // Buckets are iterated in time order: the later bucket supplies the last value.
        existing.last = b.last;
        existing.count += b.count;
      }
    }
    return Array.from(merged.values()).sort((a, b) => a.index - b.index);
  }

  /**
   * uPlot-friendly series: one point per output column; empty columns become null gaps.
   * 适合 uPlot 的序列：每列一个点；空列为 null 缺口。
   */
  series(widthPx: number, options: { originMs?: number; minMs?: number; maxMs?: number } = {}): TrendPeakSeries {
    const empty: TrendPeakSeries = {
      xs: [], min: [], max: [], first: [], last: [], counts: [],
      minMs: 0, maxMs: 0, originMs: options.originMs ?? 0,
      bucketCount: 0, sampleCount: this.validSamples,
      minValue: null, maxValue: null, peakToPeak: null,
      gaps: 0
    };
    const layout = this.slotLayout(widthPx, options);
    if (!layout) return empty;
    const total = layout.totalCols;
    const originMs = options.originMs ?? layout.minMs;
    const xs: number[] = new Array(total);
    const min: Array<number | null> = new Array(total).fill(null);
    const max: Array<number | null> = new Array(total).fill(null);
    const first: Array<number | null> = new Array(total).fill(null);
    const last: Array<number | null> = new Array(total).fill(null);
    const counts: number[] = new Array(total).fill(0);
    for (let i = 0; i < total; i++) xs[i] = (layout.minMs + (i + 0.5) * layout.colWidth - originMs) / 1000;
    const cols = this.columns(widthPx, options);
    for (const c of cols) {
      if (c.index < 0 || c.index >= total) continue;
      min[c.index] = c.min;
      max[c.index] = c.max;
      first[c.index] = c.first;
      last[c.index] = c.last;
      counts[c.index] = c.count;
    }
    let gaps = 0;
    let minValue: number | null = null;
    let maxValue: number | null = null;
    for (let i = 0; i < total; i++) {
      const lo = min[i] ?? null;
      const hi = max[i] ?? null;
      if (lo === null || hi === null) { gaps++; continue; }
      if (minValue === null || lo < minValue) minValue = lo;
      if (maxValue === null || hi > maxValue) maxValue = hi;
    }
    return {
      xs, min, max, first, last, counts,
      minMs: layout.minMs, maxMs: layout.maxMs, originMs,
      bucketCount: layout.list.length,
      sampleCount: this.validSamples,
      minValue,
      maxValue,
      peakToPeak: minValue !== null && maxValue !== null ? maxValue - minValue : null,
      gaps
    };
  }
}
