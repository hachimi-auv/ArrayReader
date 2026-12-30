<template>
  <div ref="wrapRef" class="trend-chart" data-testid="trend-chart">
    <div ref="chartRef" class="trend-plot"></div>
    <div v-if="points === 0" class="trend-empty muted small">{{ emptyText }}</div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import uPlot from 'uplot';
import 'uplot/dist/uPlot.min.css';
import { decodeOhms, encodeResistance } from '../core/protocol';
import type { FrozenMapping, StoredFrame } from '../app/domain';
import { settings, themeName } from '../app/ui';

const props = defineProps<{
  frames: StoredFrame[];
  mapping: FrozenMapping | null;
  boardRow: number;
  boardCol: number;
  boardCols: number;
  label: string;
  emptyText: string;
}>();

const wrapRef = ref<HTMLElement | null>(null);
const chartRef = ref<HTMLElement | null>(null);
let plot: uPlot | null = null;
let observer: ResizeObserver | null = null;

const points = computed(() => {
  if (!props.frames.length) return 0;
  let n = 0;
  for (const f of props.frames) {
    const idx = props.boardRow * props.boardCols + props.boardCol;
    if (idx >= 0 && idx < f.codes.length) n++;
  }
  return n;
});

const samples = computed(() => {
  const base = props.frames[0]?.hostRelUs ?? 0;
  const xs: number[] = [];
  const ys: Array<number | null> = [];
  for (const f of props.frames) {
    const idx = props.boardRow * props.boardCols + props.boardCol;
    const code = idx >= 0 && idx < f.codes.length ? f.codes[idx]! : 0xffff;
    const ohms = decodeOhms(code);
    xs.push((f.hostRelUs - base) / 1e6);
    ys.push(Number.isFinite(ohms) ? ohms : null);
  }
  return { xs, ys };
});

function cssVar(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback;
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}

function buildPlot(): void {
  if (!chartRef.value) return;
  const host = chartRef.value;
  const width = Math.max(120, host.clientWidth || 220);
  const height = 190;
  const accent = cssVar('--accent', '#705697');
  const text = cssVar('--weak', '#5d536c');
  const grid = cssVar('--border', '#d5ccdf');
  const panel = cssVar('--panel', '#ffffff');
  const { xs, ys } = samples.value;
  if (plot) {
    plot.destroy();
    plot = null;
  }
  if (xs.length === 0) return;
  plot = new uPlot(
    {
      width,
      height,
      padding: [8, 8, 4, 4],
      legend: { show: false },
      cursor: { drag: { x: false, y: false, setScale: false }, points: { show: false } },
      scales: { x: { time: false } },
      axes: [
        {
          stroke: text,
          grid: { stroke: grid, width: 1 },
          ticks: { stroke: grid, width: 1 },
          font: '10px Inter, sans-serif',
          values: (_u, vals) => vals.map((v) => v.toFixed(1) + 's')
        },
        {
          stroke: text,
          grid: { stroke: grid, width: 1 },
          ticks: { stroke: grid, width: 1 },
          font: '10px Inter, sans-serif',
          size: 58,
          values: (_u, vals) => vals.map((v) => formatAxisOhm(v))
        }
      ],
      series: [
        { label: 'Time (s)' },
        {
          label: props.label,
          stroke: accent,
          fill: accent + '18',
          width: 2,
          spanGaps: false,
          points: { show: false }
        }
      ]
    },
    [xs, ys],
    host
  );
  void panel;
}

function formatAxisOhm(v: number): string {
  if (!Number.isFinite(v)) return '';
  if (v >= 1_000_000) return (v / 1_000_000).toFixed(1) + 'M';
  if (v >= 1000) return (v / 1000).toFixed(0) + 'k';
  return String(Math.round(v));
}

function scheduleBuild(): void {
  void nextTick(() => requestAnimationFrame(() => buildPlot()));
}

watch(
  () => [samples.value.xs.length, samples.value.xs[samples.value.xs.length - 1], samples.value.ys[samples.value.ys.length - 1], props.label, props.boardRow, props.boardCol, settings.theme],
  scheduleBuild
);
watch(
  () => settings.fontScale,
  () => setTimeout(buildPlot, 60)
);

onMounted(() => {
  scheduleBuild();
  if (wrapRef.value && typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(() => scheduleBuild());
    observer.observe(wrapRef.value);
  }
});
onBeforeUnmount(() => {
  observer?.disconnect();
  observer = null;
  if (plot) {
    plot.destroy();
    plot = null;
  }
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
