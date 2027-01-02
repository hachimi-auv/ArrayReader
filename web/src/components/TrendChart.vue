<template>
  <div
    ref="wrapRef"
    class="trend-chart"
    data-testid="trend-chart"
    :data-samples="chartMeta.samples"
    :data-buckets="chartMeta.buckets"
    :data-gaps="chartMeta.gaps"
    :data-peak-to-peak="chartMeta.peakToPeak ?? ''"
    :data-min="chartMeta.minValue ?? ''"
    :data-max="chartMeta.maxValue ?? ''"
    :data-cap-hz="capHz"
  >
    <div ref="chartRef" class="trend-plot" data-testid="trend-plot"></div>
    <div v-if="chartMeta.samples === 0" class="trend-empty muted small">{{ emptyText }}</div>
  </div>
</template>

<script setup lang="ts">
// TrendChart renders full-rate peak/valley aggregation (TrendPeaks) as a min/max envelope plus the latest
// sample line. Data is aggregated at every received frame (never sampled at the display cadence); chart
// redraws are coalesced and throttled to the effective display cap via rAF + a display-cap deadline.
// 趋势图渲染全速率峰谷聚合（TrendPeaks）：min/max 包络 + 最新值连线。数据按每帧聚合（不按显示节拍抽样）；
// 图表重绘合并请求并按有效显示上限（rAF + 绝对截止时间）节流；主题/尺寸/选点变化立即重绘。
import { onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import uPlot from 'uplot';
import 'uplot/dist/uPlot.min.css';
import { activeWorkbenchThemeId, settings } from '../app/ui';
import { getTheme } from '../app/themes';
import type { TrendPeakSeries, TrendPeaks } from '../core/display';

const props = defineProps<{
  peaks: TrendPeaks;
  /** Bumped by the parent when new full-rate samples were folded in (at most display cadence). / 新样本并入的版本号。 */
  revision: number;
  label: string;
  emptyText: string;
  /** Effective display cap (Hz) used to throttle chart redraws. / 用于节流重绘的有效显示上限。 */
  capHz: number;
}>();

const wrapRef = ref<HTMLElement | null>(null);
const chartRef = ref<HTMLElement | null>(null);
const chartMeta = reactive({ samples: 0, buckets: 0, gaps: 0, peakToPeak: null as number | null, minValue: null as number | null, maxValue: null as number | null });

let plot: uPlot | null = null;
let observer: ResizeObserver | null = null;
let mounted = false;
let pending = false;
let rafHandle = 0;
let timer: ReturnType<typeof setTimeout> | null = null;
let lastRenderAt = -Infinity;
let lastMetaAt = -Infinity;
let plotWidth = 0;
let plotHeight = 0;
let plotThemeId = '';
let plotCapHz = 0;

function capPeriod(): number {
  const cap = Number.isFinite(props.capHz) && props.capHz > 0 ? props.capHz : 60;
  return 1000 / Math.max(1, cap);
}

function cancelPlanned(): void {
  if (rafHandle && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(rafHandle);
  rafHandle = 0;
  if (timer !== null) { clearTimeout(timer); timer = null; }
  pending = false;
}

/**
 * Coalesce render requests and pace redraws to the effective display cap. The first update after idle
 * renders on the next animation frame; subsequent updates wait until the next display-cap slot.
 * 合并重绘请求并按有效显示上限节拍重绘；空闲后的首次更新在下一帧立即绘制，后续更新等待下一节拍。
 */
function scheduleRender(): void {
  if (!mounted || pending) return;
  pending = true;
  const tick = (): void => {
    rafHandle = 0;
    timer = null;
    if (!mounted) { pending = false; return; }
    const now = performance.now();
    const wait = lastRenderAt + capPeriod() - now;
    if (wait > 0.5) {
      timer = setTimeout(tick, Math.ceil(wait));
      return;
    }
    pending = false;
    lastRenderAt = now;
    renderNow();
  };
  if (typeof requestAnimationFrame === 'function') rafHandle = requestAnimationFrame(tick);
  else tick();
}

function renderImmediate(): void {
  cancelPlanned();
  lastRenderAt = -Infinity;
  renderNow();
}

function formatAxisOhm(v: number): string {
  if (!Number.isFinite(v)) return '';
  if (v >= 1_000_000) return (v / 1_000_000).toFixed(1) + 'M';
  if (v >= 1000) return (v / 1000).toFixed(0) + 'k';
  return String(Math.round(v));
}

function updateMeta(series: TrendPeakSeries, force: boolean): void {
  const now = performance.now();
  if (!force && now - lastMetaAt < 250 && chartMeta.samples > 0) return;
  lastMetaAt = now;
  chartMeta.samples = series.sampleCount;
  chartMeta.buckets = series.bucketCount;
  chartMeta.gaps = series.gaps;
  chartMeta.peakToPeak = series.peakToPeak;
  chartMeta.minValue = series.minValue;
  chartMeta.maxValue = series.maxValue;
}

function buildPlot(series: TrendPeakSeries, width: number, height: number): void {
  const host = chartRef.value;
  if (!host) return;
  const themeId = activeWorkbenchThemeId.value;
  const drawTheme = getTheme(themeId);
  const accent = drawTheme.colors.accent;
  const textColor = drawTheme.colors.weak;
  const grid = drawTheme.colors.border;
  if (plot) {
    plot.destroy();
    plot = null;
  }
  if (series.xs.length === 0) {
    plotWidth = width; plotHeight = height; plotThemeId = themeId; plotCapHz = props.capHz;
    return;
  }
  plot = new uPlot(
    {
      width,
      height,
      padding: [8, 8, 4, 4],
      legend: { show: false },
      cursor: { drag: { x: false, y: false, setScale: false }, points: { show: false } },
      scales: { x: { time: false } },
      // High/low band between the max and min envelope series. / 峰谷包络之间的高低温带。
      bands: [{ series: [1, 2], fill: accent + '26' }],
      axes: [
        {
          stroke: textColor,
          grid: { stroke: grid, width: 1 },
          ticks: { stroke: grid, width: 1 },
          font: '10px Inter, sans-serif',
          values: (_u, vals) => vals.map((v) => (Math.abs(v) < 0.05 ? '0' : v.toFixed(1)) + 's')
        },
        {
          stroke: textColor,
          grid: { stroke: grid, width: 1 },
          ticks: { stroke: grid, width: 1 },
          font: '10px Inter, sans-serif',
          size: 58,
          values: (_u, vals) => vals.map((v) => formatAxisOhm(v))
        }
      ],
      series: [
        { label: 'Time (s)' },
        { label: props.label + ' max', stroke: accent, width: 1.5, spanGaps: false, points: { show: false } },
        { label: props.label + ' min', stroke: accent, width: 1.5, spanGaps: false, points: { show: false } },
        { label: props.label, stroke: accent, width: 2.2, fill: accent + '0d', spanGaps: false, points: { show: false } }
      ]
    },
    [series.xs, series.max, series.min, series.last] as uPlot.AlignedData,
    host
  );
  plotWidth = width; plotHeight = height; plotThemeId = themeId; plotCapHz = props.capHz;
}

function renderNow(): void {
  const host = chartRef.value;
  if (!host) return;
  const width = Math.max(120, host.clientWidth || 220);
  const height = 190;
  const peaks = props.peaks;
  const series = peaks.series(width);
  updateMeta(series, series.sampleCount === 0 || chartMeta.samples === 0);
  const themeId = activeWorkbenchThemeId.value;
  const needRebuild = !plot
    || Math.abs(plotWidth - width) > 0.5
    || Math.abs(plotHeight - height) > 0.5
    || plotThemeId !== themeId
    || plotCapHz !== props.capHz;
  if (needRebuild) {
    if (plot) { plot.destroy(); plot = null; }
    buildPlot(series, width, height);
    return;
  }
  if (!plot) return;
  if (Math.abs(plotWidth - width) > 0.5 || Math.abs(plotHeight - height) > 0.5) {
    plot.setSize({ width, height });
    plotWidth = width; plotHeight = height;
  }
  plot.setData([series.xs, series.max, series.min, series.last] as uPlot.AlignedData, true);
}

watch(() => props.revision, () => scheduleRender());
// Selection / board / replay changes assign a fresh TrendPeaks instance: redraw immediately.
watch(() => props.peaks, () => renderImmediate());
watch(() => [props.label, props.capHz], () => renderImmediate());
// Theme preview/commit must repaint synchronously so the view-transition snapshot and committed state match.
// 主题预览/提交需同步重绘，保证视图过渡快照与提交后状态一致。
watch(activeWorkbenchThemeId, () => renderImmediate(), { flush: 'sync' });
watch(
  () => settings.fontScale,
  () => { setTimeout(() => { if (mounted) renderImmediate(); }, 60); }
);

onMounted(() => {
  mounted = true;
  renderImmediate();
  if (wrapRef.value && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(() => {
      if (!mounted) return;
      // Coalesce size updates on the next frame to avoid ResizeObserver loops.
      cancelPlanned();
      rafHandle = requestAnimationFrame(() => { rafHandle = 0; if (!mounted) return; lastRenderAt = -Infinity; renderNow(); });
    });
    observer.observe(wrapRef.value);
  }
});

onBeforeUnmount(() => {
  mounted = false;
  cancelPlanned();
  observer?.disconnect();
  observer = null;
  if (plot) { plot.destroy(); plot = null; }
});
</script>

<style scoped>
.trend-chart {
  position: relative;
  width: 100%;
  min-height: 200px;
  overflow: hidden;
}
.trend-plot {
  width: 100%;
  min-height: 190px;
}
.trend-empty {
  position: absolute;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background: color-mix(in srgb, var(--panel) 70%, transparent);
  text-align: center;
  padding: 12px;
}
:deep(.uplot) { font-family: var(--font-sans) !important; }
:deep(.u-legend) { display: none; }
</style>
