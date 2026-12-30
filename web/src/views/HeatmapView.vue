<template>
  <div class="heatmap-view" data-testid="heatmap-page">
    <!-- Empty: no live board and no replay -->
    <div v-if="!dataAvailable" class="heatmap-empty">
      <div class="empty-art"><AppIcon name="heatmap" :size="42" :stroke-width="1.4" /></div>
      <h2>{{ t('heatmap.noBoard') }}</h2>
      <p class="muted small">{{ t('heatmap.noBoardDesc') }}</p>
      <div class="row gap-8 wrap center">
        <button type="button" class="btn primary" @click="openPage('boards')"><AppIcon name="boards" :size="15" /> {{ t('heatmap.goBoards') }}</button>
        <button type="button" class="btn" @click="openPage('tutorial')"><AppIcon name="tutorial" :size="15" /> {{ t('tutorial.title') }}</button>
      </div>
    </div>

    <template v-else>
      <!-- Toolbar -->
      <div class="heatmap-toolbar no-select" data-testid="heatmap-toolbar">
        <div class="toolbar-left">
          <span v-if="isReplayView" class="badge replay"><AppIcon name="history" :size="12" /> {{ replay.demo ? t('top.readonly') : t('top.replay') }}</span>
          <span v-if="liveBoard && liveBoard.viewPaused && !isReplayView" class="badge warn"><AppIcon name="pause" :size="12" /> {{ t('status.paused') }}</span>
          <span v-if="recordingMeta" class="badge recording">{{ t('sidebar.recording') }} {{ recordingMeta.frameCount }}</span>
          <span class="metric" data-testid="heatmap-valid">{{ t('heatmap.mapped', { valid: stats.okCount, total: stats.total }) }}</span>
          <span v-if="stats.okCount > 0" class="metric">{{ t('heatmap.peak', { v: formatOhms(stats.max) }) }}</span>
          <span v-if="!isReplayView && liveBoard && (liveBoard.state === 'acquiring' || liveBoard.state === 'single')" class="metric">{{ t('heatmap.effective', { v: liveBoard.effectiveFps.toFixed(1) }) }}</span>
          <span v-if="dropped > 0" class="metric warn" data-testid="heatmap-dropped"><AppIcon name="warning" :size="13" /> {{ t('heatmap.dropped', { n: dropped }) }}</span>
          <span v-if="isReplayView && replay.meta" class="metric">{{ replay.meta.defaultColumns }} {{ t('records.columns') === 'Default wide columns' ? 'cols' : '列' }}</span>
          <span v-if="liveBoard && isBindingPending(liveBoard) && !isReplayView" class="metric warn" data-testid="heatmap-pending"><AppIcon name="info" :size="13" /> {{ t('wiring.pendingBinding') }}</span>
          <span v-if="liveBoard && liveBoard.rawMode && !liveBoard.binding && !isReplayView" class="badge warn" data-testid="heatmap-raw-mode"><AppIcon name="wave" :size="12" /> {{ t('raw.badge', { rows: boardRows, cols: boardCols, points: boardRows * boardCols }) }}</span>
          <span v-if="liveBoard && liveBoard.state === 'session_lost' && !isReplayView" class="badge danger">{{ t('status.sessionLost') }}</span>
          <span v-if="liveBoard && liveBoard.state === 'rejected' && !isReplayView" class="badge danger">{{ t('common.readOnly') }}</span>
        </div>
        <div class="toolbar-right">
          <button v-if="simAcquiring > 0" type="button" class="btn small danger" data-testid="stop-all-sim" @click="openStopAllDialog('sim')">
            <AppIcon name="stop" :size="13" /> {{ t('heatmap.stopAll', { n: simAcquiring }) }}
          </button>
          <select v-model="displayMode" class="select small toolbar-select" :aria-label="t('heatmap.displayMode')" data-testid="heatmap-display-mode">
            <option value="sensor" :disabled="!mapping">{{ t('heatmap.viewSensor') }}</option>
            <option value="board">{{ t('heatmap.viewBoard') }}</option>
          </select>
          <select v-model="colorMode" class="select small toolbar-select color-select" :aria-label="t('heatmap.color')" data-testid="heatmap-color-mode">
            <option value="log">{{ t('heatmap.colorLog') }}</option>
            <option value="linear">{{ t('heatmap.colorLinear') }}</option>
          </select>
          <label class="check small toolbar-check" :title="t('heatmap.lockRange')">
            <input type="checkbox" v-model="lockRange" data-testid="heatmap-lock-range" @change="onLockRangeChange" />
            <span>{{ t('heatmap.lockRange') }}</span>
          </label>
          <button type="button" class="icon-btn" :title="t('heatmap.rotate')" :aria-label="t('heatmap.rotate')" data-testid="heatmap-rotate" @click="rotateView">
            <AppIcon name="rotate" :size="17" />
          </button>
          <button type="button" class="icon-btn" :class="{ active: mirror }" :title="t('heatmap.mirror')" :aria-label="t('heatmap.mirror')" data-testid="heatmap-mirror" @click="mirror = !mirror; scheduleDraw()">
            <AppIcon name="mirror" :size="17" />
          </button>
          <button type="button" class="icon-btn" :title="t('heatmap.resetView')" :aria-label="t('heatmap.resetView')" @click="resetView">
            <AppIcon name="refresh" :size="16" />
          </button>
          <button type="button" class="icon-btn" :class="{ active: settings.inspectorVisible }" :title="settings.inspectorVisible ? t('heatmap.hideInspector') : t('heatmap.showInspector')" :aria-label="t('heatmap.inspector')" data-testid="heatmap-inspector-toggle" @click="toggleInspector()">
            <AppIcon name="inspector" :size="17" />
          </button>
        </div>
      </div>

      <!-- Body: canvas + legend + inspector -->
      <div class="heatmap-body">
        <div class="canvas-column">
          <div class="canvas-panel">
            <div class="canvas-stage">
              <div ref="boxRef" class="canvas-box" tabindex="0" role="application" :aria-label="t('heatmap.inspector')" @keydown="onCanvasKeydown" @click="onCanvasClick" @mousemove="onCanvasMove" @mouseleave="hover.show = false">
                <canvas ref="canvasRef" data-testid="heatmap-canvas"></canvas>
                <div v-if="hover.show" ref="tooltipRef" class="cell-tooltip" :style="{ left: hover.x + 'px', top: hover.y + 'px' }" role="tooltip" data-testid="heatmap-tooltip">
                  <strong>{{ hover.title }}</strong>
                  <span v-for="(line, i) in hover.lines" :key="i">{{ line }}</span>
                </div>
                <div v-if="!frame" class="canvas-overlay" data-testid="heatmap-waiting">
                  <AppIcon name="wave" :size="26" />
                  <strong>{{ waitingText }}</strong>
                  <span class="muted xs">{{ waitingHint }}</span>
                </div>
                <div v-else-if="isReplayView && replay.loading" class="canvas-overlay">
                  <AppIcon name="refresh" :size="24" /><strong>{{ t('records.importing') }}</strong>
                </div>
              </div>
              <div class="heatmap-legend" :aria-label="t('heatmap.legendLog')">
                <div class="legend-title">{{ colorMode === 'log' ? t('heatmap.legendLog') : t('heatmap.legendLinear') }}</div>
                <div class="legend-body">
                  <div class="legend-gradient" :style="{ background: legendGradient }"></div>
                  <div class="legend-labels mono">
                    <span>{{ stats.okCount > 0 ? formatOhms(legendMax) : '—' }}</span>
                    <span>{{ stats.okCount > 0 ? formatOhms(legendMin) : '—' }}</span>
                  </div>
                </div>
                <div class="legend-bad muted xs">{{ t('heatmap.bad') }} {{ stats.badCount }}</div>
                <div class="legend-hint muted xs">{{ t('heatmap.hoverHint') }}</div>
              </div>
            </div>
            <div v-if="liveBoard && liveBoard.state === 'rejected' && !isReplayView" class="heatmap-banner danger">
              <AppIcon name="alertCircle" :size="15" />
              <span class="grow">{{ errorForBoard(liveBoard) }}</span>
              <button type="button" class="btn small" @click="openPage('boards')">{{ t('menu.go.boards') }}</button>
            </div>
          </div>
        </div>

        <!-- Inspector -->
        <aside v-if="showInspector" class="inspector" data-testid="heatmap-inspector">
          <div class="inspector-head">
            <div class="row gap-6">
              <button v-if="inspectorTab === 'trend'" type="button" class="icon-btn" :title="t('heatmap.trendBack')" @click="inspectorTab = 'point'"><AppIcon name="arrowLeft" :size="16" /></button>
              <strong>{{ inspectorTab === 'trend' ? t('heatmap.trendTitle') : t('heatmap.inspector') }}</strong>
            </div>
            <button type="button" class="icon-btn" :title="t('common.close')" :aria-label="t('heatmap.hideInspector')" @click="toggleInspector(false)"><AppIcon name="close" :size="16" /></button>
          </div>

          <div v-if="inspectorTab === 'point'" class="inspector-scroll">
            <template v-if="selCell">
              <div class="selected-card">
                <div class="row between">
                  <span class="badge" :class="selCell.decoded.quality === 'ok' ? 'ok' : selCell.decoded.quality === 'invalid' || selCell.decoded.quality === 'overrange' || selCell.decoded.quality === 'saturated' ? 'danger' : 'warn'">{{ t(qualityKey(selCell.decoded.quality)) }}</span>
                  <span class="muted xs mono">{{ selCell.decoded.quality }}</span>
                </div>
                <div class="selected-point">
                  <span>{{ sensorMode ? 'R' + pad(selCell.sr ?? 0) + ' / C' + pad(selCell.sc ?? 0) : 'R' + pad(selCell.br + 1) + ' / C' + pad(selCell.bc + 1) }}</span>
                </div>
                <div class="selected-value" data-testid="selected-value">
                  {{ selCell.decoded.ohms !== null ? formatOhmsValue(selCell.decoded.ohms) : '—' }}
                </div>
                <div class="sel-meta">
                  <div><span class="muted">{{ t('heatmap.code') }}</span><span class="mono">{{ selCell.rawCode }} / 0x{{ selCell.rawCode.toString(16).padStart(4, '0').toUpperCase() }}</span></div>
                  <div><span class="muted">{{ t('heatmap.sensorR') }}</span><span>{{ selCell.sr !== null && selCell.sc !== null ? 'R' + pad(selCell.sr) + ' / C' + pad(selCell.sc) : t('wiring.unconnected') }}</span></div>
                  <div><span class="muted">{{ t('heatmap.boardR') }}</span><span>R{{ pad(selCell.br + 1) }} / C{{ pad(selCell.bc + 1) }}</span></div>
                  <div><span class="muted">{{ t('heatmap.pressure') }}</span><span>{{ pressureText }}</span></div>
                  <div><span class="muted">{{ t('inspector.session') }}</span><span class="mono">sid {{ sessionSid ?? '—' }} · {{ directionLabel }}</span></div>
                  <div><span class="muted">{{ t('inspector.seq') }}</span><span class="mono">seq {{ frame?.seq ?? '—' }} · t<sub>us</sub> {{ frame?.deviceUsRaw ?? '—' }}</span></div>
                  <div><span class="muted">{{ t('inspector.hostTime') }}</span><span class="mono">{{ hostTimeText }}</span></div>
                </div>
              </div>
              <div v-if="selCell.decoded.quality !== 'ok'" class="callout warn small mt-8">
                <AppIcon name="warning" :size="14" /><span>{{ selCell.decoded.reason || t('heatmap.noData') }}</span>
              </div>
              <button type="button" class="btn w-full mt-10" data-testid="btn-trend" @click="inspectorTab = 'trend'">
                {{ t('heatmap.trendBtn') }}
              </button>
            </template>
            <div v-else class="empty-state inspector-empty">
              <AppIcon name="inspector" :size="24" />
              <span>{{ t('heatmap.clickCell') }}</span>
            </div>

            <div class="inspector-section">
              <div class="section-title">{{ t('heatmap.fullRange') }}</div>
              <div class="stats-grid">
                <div><span class="muted xs">{{ t('heatmap.min') }}</span><strong>{{ formatOhms(stats.min) }}</strong></div>
                <div><span class="muted xs">{{ t('heatmap.max') }}</span><strong>{{ formatOhms(stats.max) }}</strong></div>
                <div><span class="muted xs">{{ t('heatmap.avg') }}</span><strong>{{ formatOhms(stats.avg) }}</strong></div>
                <div><span class="muted xs">{{ t('heatmap.bad') }}</span><strong>{{ stats.badCount }}</strong></div>
              </div>
              <div class="quality-list">
                <div class="q-row"><span class="q-dot ok"></span><span>{{ t('heatmap.qualityOk') }}</span><strong class="mono">{{ stats.quality.ok }}</strong></div>
                <div class="q-row"><span class="q-dot reserved"></span><span>{{ t('heatmap.qualityReserved') }}</span><strong class="mono">{{ stats.quality.reserved }}</strong></div>
                <div class="q-row"><span class="q-dot saturated"></span><span>{{ t('heatmap.qualitySaturated') }}</span><strong class="mono">{{ stats.quality.saturated }}</strong></div>
                <div class="q-row"><span class="q-dot overrange"></span><span>{{ t('heatmap.qualityOverrange') }}</span><strong class="mono">{{ stats.quality.overrange }}</strong></div>
                <div class="q-row"><span class="q-dot invalid"></span><span>{{ t('heatmap.qualityInvalid') }}</span><strong class="mono">{{ stats.quality.invalid }}</strong></div>
              </div>
            </div>

            <div class="inspector-section">
              <div class="section-title">{{ t('sidebar.temp') }}</div>
              <div v-if="tempSummary" class="temp-summary">
                <div class="row gap-6"><AppIcon name="temp" :size="15" /><strong>{{ tempSummary.label }}</strong><span v-if="tempSummary.simulated" class="badge sim">{{ t('common.simulated') }}</span></div>
                <div class="temp-value mono">{{ tempSummary.value }}</div>
                <div class="muted xs">{{ tempSummary.detail }}</div>
              </div>
              <div v-else class="muted small">{{ tempEmptyText }}</div>
            </div>

            <div class="inspector-section">
              <div class="section-title">{{ t('inspector.mappingTitle') }}</div>
              <template v-if="mapping">
                <div class="small">
                  {{ t('inspector.mappingSummary', { br: mapping.boardRows, bc: mapping.boardCols, sr: mapping.sensorRows, sc: mapping.sensorCols, points: mapping.sensorRows * mapping.sensorCols }) }}
                </div>
                <div class="muted xs mt-4">{{ mapping.sensorName }} · {{ mapping.comboName || mapping.comboId || '—' }} · {{ mapping.revisionLabel || '—' }}</div>
                <div class="map-strings mono xs mt-8">
                  <div><span class="muted">{{ t('inspector.mappingRow') }}</span> {{ boardArrayText(mapping.rowToSensor) }}</div>
                  <div><span class="muted">{{ t('inspector.mappingCol') }}</span> {{ boardArrayText(mapping.colToSensor) }}</div>
                </div>
              </template>
              <div v-else-if="liveBoard && liveBoard.rawMode" class="callout warn small" data-testid="inspector-raw"><AppIcon name="wave" :size="13" /><span class="grow">{{ t('raw.inspector', { rows: boardRows, cols: boardCols, points: boardRows * boardCols }) }}</span></div>
              <div v-else class="muted small">{{ t('inspector.noMapping') }}</div>
              <div v-if="isReplayView && replay.meta" class="callout info small mt-8">
                <AppIcon name="lock" :size="13" /><span>{{ t('heatmap.replayFrozen') }}</span>
              </div>
            </div>
          </div>

          <div v-else class="inspector-scroll trend-pane">
            <div class="trend-head">
              <strong>{{ selPointLabel }}</strong>
              <span v-if="selCell" class="mono">{{ selCell.decoded.ohms !== null ? formatOhmsValue(selCell.decoded.ohms) : '—' }}</span>
            </div>
            <TrendChart
              v-if="selCell"
              :frames="trendFrames"
              :mapping="mapping"
              :board-row="selCell.br"
              :board-col="selCell.bc"
              :board-cols="boardCols"
              :label="selPointLabel"
              :empty-text="t('heatmap.trendNoData')"
            />
            <div v-else class="empty-state"><span>{{ t('heatmap.clickCell') }}</span></div>
            <p class="muted xs mt-8">{{ t('heatmap.trendHint', { n: trendFrames.length }) }}</p>
            <div class="callout info small mt-8"><AppIcon name="info" :size="13" /><span>{{ isReplayView ? t('heatmap.replayFrozen') : t('heatmap.frozen') }}</span></div>
            <button type="button" class="btn w-full mt-10" @click="inspectorTab = 'point'">{{ t('heatmap.trendBack') }}</button>
          </div>
        </aside>
      </div>

      <!-- Timeline and controls -->
      <div class="heatmap-timeline no-select" :class="{ replay: isReplayView }">
        <template v-if="isReplayView && replay.meta">
          <div class="timeline-row">
            <div class="row gap-6 timeline-label">
              <AppIcon name="history" :size="15" />
              <strong class="small">{{ replay.demo ? t('top.readonly') : t('timeline.replay') }}</strong>
            </div>
            <div class="row gap-4">
              <button type="button" class="icon-btn" :disabled="replay.index <= 0" :title="t('timeline.prev')" :aria-label="t('timeline.prev')" data-testid="replay-prev" @click="stepReplay(-1)"><AppIcon name="arrowLeft" :size="16" /></button>
              <button type="button" class="icon-btn play-btn" :title="replay.playing ? t('timeline.pause') : t('timeline.play')" :aria-label="replay.playing ? t('timeline.pause') : t('timeline.play')" data-testid="replay-play" @click="toggleReplayPlay">
                <AppIcon :name="replay.playing ? 'pause' : 'play'" :size="17" />
              </button>
              <button type="button" class="icon-btn" :disabled="replay.index >= replay.frames.length - 1" :title="t('timeline.next')" :aria-label="t('timeline.next')" data-testid="replay-next" @click="stepReplay(1)"><AppIcon name="arrowRight" :size="16" /></button>
            </div>
            <div class="replay-scrub">
              <input
                type="range"
                class="replay-slider"
                min="0"
                :max="Math.max(0, replay.frames.length - 1)"
                step="1"
                :value="replay.index"
                :aria-label="t('timeline.scrub')"
                data-testid="timeline-scrub"
                @input="onScrub"
              />
              <div class="scrub-meta mono xs">
                <span data-testid="replay-frame">{{ t('timeline.frame', { i: replay.index + 1, n: replay.frames.length }) }}</span>
                <span>{{ formatDuration(replay.meta.durationSeconds) }}</span>
                <span>{{ formatClockTime(replayFrameRel) }}</span>
              </div>
            </div>
            <div class="row gap-6 replay-actions">
              <select class="select small speed-select" :value="replay.speed" :aria-label="t('timeline.speed')" data-testid="replay-speed" @change="onSpeedChange">
                <option :value="0.25">0.25×</option><option :value="0.5">0.5×</option><option :value="1">1×</option><option :value="2">2×</option><option :value="4">4×</option><option :value="8">8×</option>
              </select>
              <button type="button" class="btn small" data-testid="replay-exit" @click="exitReplay"><AppIcon name="close" :size="13" /> {{ t('timeline.exitReplay') }}</button>
            </div>
          </div>
          <div v-if="replay.demo" class="timeline-note small"><AppIcon name="lock" :size="13" /> {{ t('tutorial.readonlyNote') }}</div>
        </template>

        <template v-else-if="liveBoard">
          <div class="timeline-row">
            <div class="row gap-6 timeline-label">
              <span class="live-dot" :class="{ active: liveBoard.state === 'acquiring' || liveBoard.state === 'single' }"></span>
              <strong class="small">{{ liveBoard.viewPaused ? t('status.paused') : t('timeline.live') }}</strong>
            </div>
            <div class="live-track" :aria-label="t('timeline.window')">
              <div class="live-track-axis">
                <span v-for="n in 11" :key="n" class="tick" :class="{ major: n === 1 || n === 11 }"></span>
              </div>
              <div class="live-track-labels muted xs"><span>{{ t('timeline.window') }}</span><span>{{ t('timeline.buffer', { n: bufferCount, range: bufferRange }) }}</span></div>
            </div>
            <div class="row gap-6 timeline-controls">
              <button v-if="canStart" type="button" class="btn primary small" data-testid="live-start" :disabled="Boolean(startBlock)" :title="startBlock" @click="startAcquisition(liveBoard!.id)">
                <AppIcon name="play" :size="13" /> {{ liveBoard.single ? t('controls.single') : t('controls.start') }}
              </button>
              <template v-if="liveBoard.state === 'acquiring' || liveBoard.state === 'single'">
                <button type="button" class="btn small" data-testid="live-pause" :disabled="liveBoard.state !== 'acquiring'" @click="togglePauseView(liveBoard!.id)">
                  <AppIcon :name="liveBoard.viewPaused ? 'play' : 'pause'" :size="13" /> {{ liveBoard.viewPaused ? t('controls.resume') : t('controls.pause') }}
                </button>
                <button v-if="liveBoard.activeRecordingId" type="button" class="btn small danger" data-testid="live-stop-record" @click="stopRecording(liveBoard!.id)"><AppIcon name="stopRecord" :size="13" /> {{ t('controls.stopRecord') }}</button>
                <button v-else type="button" class="btn small" data-testid="live-record" :disabled="liveBoard.state !== 'acquiring' || liveBoard.single" @click="startRecording(liveBoard!.id)"><AppIcon name="record" :size="12" /> {{ t('controls.record') }}</button>
                <button type="button" class="btn danger small" data-testid="live-stop" @click="stopBoard(liveBoard!.id)"><AppIcon name="stop" :size="12" /> {{ t('controls.stopBoard') }}</button>
              </template>
              <button v-if="liveBoard.state === 'session_lost'" type="button" class="btn primary small" data-testid="live-reconnect" @click="reconnectBoard(liveBoard!.id)"><AppIcon name="refresh" :size="13" /> {{ t('dialog.reconnect') }}</button>
              <button v-if="boardsBusy > 0" type="button" class="btn small danger" data-testid="live-stop-all" @click="openStopAllDialog('all')"><AppIcon name="stop" :size="12" /> {{ t('controls.stopAll') }}</button>
            </div>
          </div>
          <div class="timeline-note small muted">
            <span v-if="liveBoard.state === 'acquiring' && liveBoard.viewPaused"><AppIcon name="pause" :size="12" /> {{ t('heatmap.frozen') }}</span>
            <span v-else-if="liveBoard.state === 'idle' && liveBoard.info"><AppIcon name="info" :size="12" /> {{ t('sidebar.idle') }} · {{ t('sidebar.portAuth') }}</span>
            <span v-else-if="liveBoard.state === 'session_lost'"><AppIcon name="alertCircle" :size="12" /> {{ t('dialog.lostBody', { board: liveBoard.label, reason: errorForBoard(liveBoard) }) }}</span>
            <span v-else-if="liveBoard.info"><AppIcon name="info" :size="12" /> {{ t('sidebar.portAuth') }}</span>
          </div>
        </template>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import AppIcon from '../components/AppIcon.vue';
import TrendChart from '../components/TrendChart.vue';
import { t } from '../i18n';
import { openPage, settings, toggleInspector } from '../app/ui';
import {
  activeBoard, boards, currentReplayFrame, exitReplay, findRecordingMeta, findRuntime, getDisplayMapping,
  isBindingPending, mappingStartError, openStopAllDialog, reconnectBoard, replay, seekReplayFrame, setBoardViewMode, setReplaySpeed,
  setSelectedCell, startAcquisition, startRecording, stepReplay, stopBoard, stopRecording, targetMode,
  toggleReplayPlay, togglePauseView, validateBoardRate
} from '../app/workbench';
import { decodeResistance, R16_INVALID, type ResistanceQuality } from '../core/protocol';
import { estimatePressure, type SensorDevice } from '../core/sensor';
import { formatDuration, formatOhms, formatOhmsValue } from '../core/util/format';
import type { FrozenMapping, StoredFrame } from '../app/domain';

interface GridCell {
  gridRow: number;
  gridCol: number;
  br: number;
  bc: number;
  sr: number | null;
  sc: number | null;
  rawCode: number;
  decoded: ReturnType<typeof decodeResistance>;
}

const canvasRef = ref<HTMLCanvasElement | null>(null);
const boxRef = ref<HTMLElement | null>(null);
const colorMode = ref<'log' | 'linear'>('log');
const lockRange = ref(false);
const lockedMin = ref<number | null>(null);
const lockedMax = ref<number | null>(null);
const rotation = ref<0 | 90 | 180 | 270>(0);
const mirror = ref(false);
const inspectorTab = ref<'point' | 'trend'>('point');
const replayViewMode = ref<'sensor' | 'board'>('sensor');
const replaySel = reactive({ row: 0, col: 0 });
const hover = reactive({ show: false, x: 0, y: 0, px: 0, py: 0, title: '', lines: [] as string[] });
const tooltipRef = ref<HTMLElement | null>(null);
let layout = { cell: 0, gap: 1, ox: 0, oy: 0, dispRows: 0, dispCols: 0, gridRows: 0, gridCols: 0 };
let canvasObserver: ResizeObserver | null = null;
let raf = 0;

const isReplayView = computed(() => targetMode.value === 'replay' && replay.active);
const liveBoard = computed(() => activeBoard.value);
const dataAvailable = computed(() => isReplayView.value ? Boolean(replay.meta) : Boolean(liveBoard.value));
const frame = computed<StoredFrame | null>(() => isReplayView.value ? currentReplayFrame.value : (liveBoard.value?.displayFrame ?? liveBoard.value?.latestFrame ?? null));
const mapping = computed<FrozenMapping | null>(() => isReplayView.value ? (replay.meta?.mapping ?? null) : getDisplayMapping(liveBoard.value));
const boardRows = computed(() => isReplayView.value ? (replay.meta?.board.rows ?? 0) : (liveBoard.value?.info?.rows ?? 0));
const boardCols = computed(() => isReplayView.value ? (replay.meta?.board.cols ?? 0) : (liveBoard.value?.info?.cols ?? 0));
const viewMode = computed<'sensor' | 'board'>({
  get: () => isReplayView.value ? replayViewMode.value : (liveBoard.value?.viewMode ?? 'sensor'),
  set: (v) => {
    if (isReplayView.value) replayViewMode.value = v;
    else if (liveBoard.value) setBoardViewMode(liveBoard.value.id, v);
  }
});
const displayMode = computed<'sensor' | 'board'>({
  // Raw board-only mode always presents board coordinates; the sensor-coordinate option is unavailable until a mapping exists.
  get: () => (sensorMode.value ? 'sensor' : 'board'),
  set: (v) => { viewMode.value = v; }
});
const sensorMode = computed(() => viewMode.value === 'sensor' && mapping.value !== null);
const gridRows = computed(() => sensorMode.value ? mapping.value!.sensorRows : boardRows.value);
const gridCols = computed(() => sensorMode.value ? mapping.value!.sensorCols : boardCols.value);
const showInspector = computed(() => settings.inspectorVisible && (isReplayView.value || !liveBoard.value || liveBoard.value.info !== null));

const invRow = computed<number[]>(() => {
  const m = mapping.value;
  const inv: number[] = [];
  if (!m) return inv;
  m.rowToSensor.forEach((target, bi) => { if (target !== null) inv[target - 1] = bi; });
  return inv;
});
const invCol = computed<number[]>(() => {
  const m = mapping.value;
  const inv: number[] = [];
  if (!m) return inv;
  m.colToSensor.forEach((target, bi) => { if (target !== null) inv[target - 1] = bi; });
  return inv;
});

const gridCells = computed<Array<GridCell | null>>(() => {
  const rows = gridRows.value;
  const cols = gridCols.value;
  const f = frame.value;
  const m = mapping.value;
  const bCols = boardCols.value;
  const out: Array<GridCell | null> = new Array(rows * cols).fill(null);
  if (!f || rows === 0 || cols === 0) return out;
  if (sensorMode.value) {
    const invR = invRow.value;
    const invC = invCol.value;
    for (let sr = 0; sr < rows; sr++) {
      const br = invR[sr];
      if (br === undefined) continue;
      for (let sc = 0; sc < cols; sc++) {
        const bc = invC[sc];
        if (bc === undefined) continue;
        const flat = br * bCols + bc;
        if (flat < 0 || flat >= f.codes.length) continue;
        const rawCode = f.codes[flat]!;
        out[sr * cols + sc] = { gridRow: sr, gridCol: sc, br, bc, sr: sr + 1, sc: sc + 1, rawCode, decoded: decodeResistance(rawCode) };
      }
    }
  } else {
    for (let br = 0; br < rows; br++) {
      for (let bc = 0; bc < cols; bc++) {
        const flat = br * bCols + bc;
        if (flat < 0 || flat >= f.codes.length) continue;
        const rawCode = f.codes[flat]!;
        const srTarget = m ? m.rowToSensor[br] : null;
        const scTarget = m ? m.colToSensor[bc] : null;
        out[br * cols + bc] = {
          gridRow: br, gridCol: bc, br, bc,
          sr: srTarget === null || srTarget === undefined ? null : srTarget,
          sc: scTarget === null || scTarget === undefined ? null : scTarget,
          rawCode, decoded: decodeResistance(rawCode)
        };
      }
    }
  }
  return out;
});

const stats = computed(() => {
  let min = Infinity, max = -Infinity, sum = 0, ok = 0;
  const quality: Record<ResistanceQuality, number> = { ok: 0, reserved: 0, saturated: 0, overrange: 0, invalid: 0 };
  for (const c of gridCells.value) {
    if (!c) continue;
    quality[c.decoded.quality]++;
    if (c.decoded.quality === 'ok' && c.decoded.ohms !== null) {
      min = Math.min(min, c.decoded.ohms);
      max = Math.max(max, c.decoded.ohms);
      sum += c.decoded.ohms;
      ok++;
    }
  }
  return {
    okCount: ok,
    badCount: quality.reserved + quality.saturated + quality.overrange + quality.invalid,
    total: gridRows.value * gridCols.value,
    min: ok > 0 ? min : null,
    max: ok > 0 ? max : null,
    avg: ok > 0 ? sum / ok : null,
    quality
  };
});

const legendMin = computed(() => lockRange.value && lockedMin.value !== null ? lockedMin.value : (stats.value.min ?? 0));
const legendMax = computed(() => lockRange.value && lockedMax.value !== null ? lockedMax.value : (stats.value.max ?? 1));
const legendGradient = computed(() => {
  const stops: string[] = [];
  for (let i = 0; i <= 10; i++) stops.push(colorFor(i / 10) + ' ' + i * 10 + '%');
  return 'linear-gradient(to top, ' + stops.join(', ') + ')';
});

function colorFor(tv: number): string {
  const stops: Array<[number, [number, number, number]]> = [
    [0, [27, 42, 107]], [0.28, [20, 104, 140]], [0.52, [28, 154, 118]], [0.76, [178, 204, 70]], [1, [250, 224, 62]]
  ];
  const v = Math.max(0, Math.min(1, tv));
  let a = stops[0]!, b = stops[stops.length - 1]!;
  for (let i = 0; i < stops.length - 1; i++) {
    if (v >= stops[i]![0] && v <= stops[i + 1]![0]) { a = stops[i]!; b = stops[i + 1]!; break; }
  }
  const f = (v - a[0]) / Math.max(1e-9, b[0] - a[0]);
  const r = Math.round(a[1][0] + (b[1][0] - a[1][0]) * f);
  const g = Math.round(a[1][1] + (b[1][1] - a[1][1]) * f);
  const bl = Math.round(a[1][2] + (b[1][2] - a[1][2]) * f);
  return 'rgb(' + r + ',' + g + ',' + bl + ')';
}

function colorForCell(cell: GridCell | null, cellPx: number, ctx: CanvasRenderingContext2D, x: number, y: number): void {
  if (!cell) {
    // Unconnected channel: subtle hatch, never treated as a bad point.
    ctx.fillStyle = 'rgba(120,110,140,0.08)';
    ctx.fillRect(x, y, cellPx, cellPx);
    return;
  }
  if (cell.decoded.quality === 'ok' && cell.decoded.ohms !== null) {
    const min = legendMin.value;
    const max = legendMax.value;
    let tv = 0.5;
    if (max <= min) tv = 0.5;
    else if (colorMode.value === 'log') {
      const lo = Math.log10(Math.max(min, 1e-6));
      const hi = Math.log10(Math.max(max, 1e-6));
      tv = (Math.log10(Math.max(cell.decoded.ohms, 1e-6)) - lo) / Math.max(1e-9, hi - lo);
    } else {
      tv = (cell.decoded.ohms - min) / Math.max(1e-9, max - min);
    }
    ctx.fillStyle = colorFor(tv);
    ctx.fillRect(x, y, cellPx, cellPx);
  } else {
    // Invalid / reserved / saturated / over-range: distinct neutral hatch, code stays available in inspector.
    ctx.fillStyle = 'rgba(140,130,150,0.26)';
    ctx.fillRect(x, y, cellPx, cellPx);
    ctx.strokeStyle = cell.decoded.quality === 'invalid' ? 'rgba(165,42,26,0.85)' : 'rgba(136,73,0,0.85)';
    ctx.lineWidth = Math.max(1, cellPx * 0.055);
    ctx.beginPath();
    ctx.moveTo(x + cellPx * 0.22, y + cellPx * 0.78);
    ctx.lineTo(x + cellPx * 0.78, y + cellPx * 0.22);
    ctx.moveTo(x + cellPx * 0.22, y + cellPx * 0.22);
    ctx.lineTo(x + cellPx * 0.78, y + cellPx * 0.78);
    ctx.stroke();
  }
}

// Display transform: mirror then rotate. Grid coords are unrotated; display is screen posture only.
function forward(r: number, c: number): { dr: number; dc: number } {
  const rows = gridRows.value;
  const cols = gridCols.value;
  let rr = r;
  let cc = mirror.value ? cols - 1 - c : c;
  if (rotation.value === 90) return { dr: cc, dc: rows - 1 - rr };
  if (rotation.value === 180) return { dr: rows - 1 - rr, dc: cols - 1 - cc };
  if (rotation.value === 270) return { dr: cols - 1 - cc, dc: rr };
  return { dr: rr, dc: cc };
}
function inverse(dr: number, dc: number): { r: number; c: number } {
  const rows = gridRows.value;
  const cols = gridCols.value;
  let rr = dr;
  let cc = dc;
  if (rotation.value === 90) { rr = rows - 1 - dc; cc = dr; }
  else if (rotation.value === 180) { rr = rows - 1 - dr; cc = cols - 1 - dc; }
  else if (rotation.value === 270) { rr = dc; cc = cols - 1 - dr; }
  if (mirror.value) cc = cols - 1 - cc;
  return { r: rr, c: cc };
}
function displayDims(): { rows: number; cols: number } {
  const r = gridRows.value;
  const c = gridCols.value;
  return rotation.value === 90 || rotation.value === 270 ? { rows: c, cols: r } : { rows: r, cols: c };
}

const selectedBoard = computed<{ row: number; col: number }>(() => {
  if (isReplayView.value) return { row: replaySel.row, col: replaySel.col };
  const b = liveBoard.value;
  return { row: b?.selectedRow ?? 0, col: b?.selectedCol ?? 0 };
});
const selectedGrid = computed<{ row: number; col: number } | null>(() => {
  const m = mapping.value;
  const { row, col } = selectedBoard.value;
  if (sensorMode.value && m) {
    const sr = m.rowToSensor[row];
    const sc = m.colToSensor[col];
    if (sr === null || sr === undefined || sc === null || sc === undefined) return null;
    return { row: sr - 1, col: sc - 1 };
  }
  return { row, col };
});
const selCell = computed<GridCell | null>(() => {
  const g = selectedGrid.value;
  if (!g) return null;
  const idx = g.row * gridCols.value + g.col;
  return gridCells.value[idx] ?? null;
});
const selPointLabel = computed(() => {
  const c = selCell.value;
  if (!c) return '—';
  return sensorMode.value ? 'R' + pad(c.sr ?? 0) + ' / C' + pad(c.sc ?? 0) : 'R' + pad(c.br + 1) + ' / C' + pad(c.bc + 1);
});

const sessionSid = computed(() => {
  if (isReplayView.value) return replay.meta?.session.sid ?? null;
  const b = liveBoard.value;
  return (b?.session ?? b?.lastSession)?.sid ?? null;
});
const directionLabel = computed(() => {
  if (isReplayView.value) return replay.meta?.session.direction ?? 'FWD';
  return liveBoard.value?.direction === 2 ? 'REV' : 'FWD';
});
const hostTimeText = computed(() => {
  const f = frame.value;
  if (!f) return '—';
  return '+' + (f.hostRelUs / 1e6).toFixed(3) + ' s';
});
const pressureText = computed(() => {
  const c = selCell.value;
  const m = mapping.value;
  if (!c || !m || c.decoded.quality !== 'ok' || c.decoded.ohms === null) return t('heatmap.pressureNone');
  const device = m.sensorDevice as SensorDevice | null;
  if (!device || !m.revisionId) return t('heatmap.pressureNone');
  try {
    const res = estimatePressure(device, m.revisionId, c.decoded.ohms, { frameDirection: directionLabel.value });
    if (res.reason === 'ok' && res.pressure_kpa !== null) return res.pressure_kpa.toFixed(2) + ' kPa';
    return t('heatmap.pressureNone');
  } catch {
    return t('heatmap.pressureNone');
  }
});
const qualityKey = (q: ResistanceQuality) => q === 'ok' ? 'heatmap.qualityOk' : q === 'reserved' ? 'heatmap.qualityReserved' : q === 'saturated' ? 'heatmap.qualitySaturated' : q === 'overrange' ? 'heatmap.qualityOverrange' : 'heatmap.qualityInvalid';

const dropped = computed(() => {
  if (isReplayView.value) return 0;
  void liveBoard.value?.viewEpoch;
  return liveBoard.value?.droppedFrames ?? 0;
});
const simAcquiring = computed(() => boards.filter((b) => b.sourceKind === 'sim' && (b.state === 'acquiring' || b.state === 'single')).length);
const boardsBusy = computed(() => boards.filter((b) => b.state === 'acquiring' || b.state === 'single').length);
const recordingMeta = computed(() => liveBoard.value?.activeRecordingId ? findRecordingMeta(liveBoard.value.activeRecordingId) ?? null : null);
const liveSession = computed(() => liveBoard.value?.session ?? null);
const bufferCount = computed(() => {
  const b = liveBoard.value;
  const rt = b ? findRuntime(b.id) : undefined;
  return rt ? rt.getRecentFrames(6000).length : 0;
});
const bufferRange = computed(() => {
  const b = liveBoard.value;
  const rt = b ? findRuntime(b.id) : undefined;
  const ring = rt ? rt.getRecentFrames(6000) : [];
  if (ring.length === 0) return '—';
  return (ring[0]!.hostRelUs / 1e6).toFixed(1) + '–' + (ring[ring.length - 1]!.hostRelUs / 1e6).toFixed(1) + ' s';
});
const waitingText = computed(() => {
  if (isReplayView.value) return t('records.importing');
  const b = liveBoard.value;
  if (!b) return t('heatmap.noFrame');
  if (b.state === 'rejected') return t('common.readOnly');
  if (b.state === 'single') return t('heatmap.noFrameSingle');
  if (b.state === 'session_lost') return t('status.sessionLost');
  return t('heatmap.noFrame');
});
const waitingHint = computed(() => {
  const b = liveBoard.value;
  if (!isReplayView.value && b && b.state === 'idle') return t('sidebar.waiting');
  if (!isReplayView.value && b && (b.state === 'acquiring' || b.state === 'single')) return t('sidebar.waiting');
  return '';
});

const startBlock = computed(() => {
  const b = liveBoard.value;
  if (!b) return t('error.noBoard');
  if (b.state !== 'idle') return '';
  if (!b.info) return t('error.noDevice');
  if (!b.admissionOk) return b.lastError ? t(b.lastError.key, b.lastError.params) : t('error.modeUnsupported');
  const mapIssue = mappingStartError(b);
  if (mapIssue) return t(mapIssue.key as Parameters<typeof t>[0], mapIssue.params);
  if (b.single) {
    const c = validateBoardRate(b, b.rateText, true);
    return c.ok ? '' : t(c.errorKey ?? 'error.capsSingle', c.errorParams);
  }
  const c = validateBoardRate(b, b.rateText);
  return c.ok ? '' : t(c.errorKey ?? 'error.rateInvalid', c.errorParams);
});
const canStart = computed(() => Boolean(liveBoard.value && liveBoard.value.state === 'idle' && liveBoard.value.info));

// Temperature summary
const tempSummary = computed<{ label: string; value: string; detail: string; simulated: boolean } | null>(() => {
  if (isReplayView.value) {
    const meta = replay.meta;
    if (!meta) return null;
    const lastTemps = replay.temps.filter((x) => x.status === 0);
    const mcu = lastTemps.filter((x) => x.sourceKind === 1).slice(-1)[0];
    if (mcu) return { label: t('health.sourceKind.1'), value: (mcu.centiC / 100).toFixed(1) + ' °C', detail: meta.simulated ? t('health.simulated') : t('records.frozenMapping'), simulated: meta.simulated };
    if (meta.tempSources.length === 0) return null;
    return null;
  }
  const b = liveBoard.value;
  if (!b || !b.info) return null;
  if (b.info.tempSources.length === 0) return null;
  const mcu = b.temps.find((x) => x.kind === 1 && x.status === 0 && x.centiC !== null);
  if (mcu) {
    return {
      label: t('health.sourceKind.1'),
      value: ((mcu.centiC ?? 0) / 100).toFixed(1) + ' °C',
      detail: (mcu.simulated ? t('health.simulated') + ' · ' : '') + t('inspector.tempAge', { age: formatDuration((mcu.sampleAgeUs ?? 0) / 1e6) }),
      simulated: mcu.simulated
    };
  }
  const any = b.temps.find((x) => x.centiC !== null && x.status === 0);
  if (any) return { label: t('health.sourceKind.' + any.kind), value: ((any.centiC ?? 0) / 100).toFixed(1) + ' °C', detail: any.simulated ? t('health.simulated') : '', simulated: any.simulated };
  return null;
});
const tempEmptyText = computed(() => {
  if (isReplayView.value) return replay.meta?.tempSources.length ? t('health.notAvailable') : t('health.tempNone');
  const b = liveBoard.value;
  if (!b || !b.info) return t('health.notAvailable');
  return b.info.tempSources.length === 0 ? t('status.tempNone') : t('health.notAvailable');
});

const trendFrames = computed<StoredFrame[]>(() => {
  if (isReplayView.value) {
    return replay.frames.slice(Math.max(0, replay.index - 159), replay.index + 1);
  }
  const b = liveBoard.value;
  const rt = b ? findRuntime(b.id) : undefined;
  if (!rt) return [];
  const ring = rt.getRecentFrames(6000);
  const display = b?.displayFrame ?? rt.latest;
  const filtered = display ? ring.filter((f) => f.index <= display.index) : ring;
  return filtered.slice(-160);
});

const replayFrameRel = computed(() => {
  if (!replay.meta || replay.frames.length === 0) return 0;
  return Math.max(0, replay.timeUs / 1e6);
});

function pad(n: number): string {
  return String(n).padStart(2, '0');
}
function formatClockTime(sec: number): string {
  const s = Math.max(0, sec);
  const m = Math.floor(s / 60);
  return String(m).padStart(2, '0') + ':' + (s % 60).toFixed(2).padStart(5, '0');
}
function errorForBoard(b: NonNullable<typeof activeBoard.value>): string {
  return b.lastError ? t(b.lastError.key, b.lastError.params) : '';
}
function boardArrayText(arr: Array<number | null>): string {
  return arr.map((v) => (v === null ? '·' : String(v))).join(' ');
}

function onLockRangeChange(): void {
  if (lockRange.value) {
    if (stats.value.min !== null && stats.value.max !== null) {
      lockedMin.value = stats.value.min;
      lockedMax.value = stats.value.max;
    }
  } else {
    lockedMin.value = null;
    lockedMax.value = null;
  }
  scheduleDraw();
}
function rotateView(): void {
  rotation.value = ((rotation.value + 90) % 360) as 0 | 90 | 180 | 270;
  scheduleDraw();
}
function resetView(): void {
  rotation.value = 0;
  mirror.value = false;
  lockRange.value = false;
  lockedMin.value = null;
  lockedMax.value = null;
  colorMode.value = 'log';
  scheduleDraw();
}

function ensureReplaySelection(): void {
  const m = mapping.value;
  if (!m) { replaySel.row = 0; replaySel.col = 0; return; }
  if (m.rowToSensor[replaySel.row] === null || m.rowToSensor[replaySel.row] === undefined || m.colToSensor[replaySel.col] === null || m.colToSensor[replaySel.col] === undefined) {
    outer: for (let r = 0; r < m.rowToSensor.length; r++) {
      if (m.rowToSensor[r] === null) continue;
      for (let c = 0; c < m.colToSensor.length; c++) {
        if (m.colToSensor[c] === null) continue;
        replaySel.row = r;
        replaySel.col = c;
        break outer;
      }
    }
  }
}

function updateSelection(br: number, bc: number): void {
  if (isReplayView.value) {
    replaySel.row = Math.max(0, Math.min(boardRows.value - 1, br));
    replaySel.col = Math.max(0, Math.min(boardCols.value - 1, bc));
  } else if (liveBoard.value) {
    setSelectedCell(liveBoard.value.id, br, bc);
  }
  scheduleDraw();
}

// ------------------------------------------------------------------ axis label density
interface HeatmapAxisDebug {
  canvasWidth: number;
  canvasHeight: number;
  cellPx: number;
  gapPx: number;
  originX: number;
  originY: number;
  dispRows: number;
  dispCols: number;
  labelFontPx: number;
  minLabelGapPx: number;
  colStep: number;
  rowStep: number;
  colLabels: number[];
  rowLabels: number[];
  colMinGapPx: number | null;
  rowMinGapPx: number | null;
  colOverlap: boolean;
  rowOverlap: boolean;
}

/**
 * Pick axis indices to label: regular step chosen from cell size, first index always, and the last
 * index always (dropping its closest regular neighbour when that would violate minGapPx).
 * This is purely visual; cell hit-testing continues to use the unchanged layout cell/origin.
 */
function axisLabelIndices(count: number, step: number, cellPx: number, minGapPx: number): number[] {
  if (count <= 0) return [];
  const last = count - 1;
  const s = Math.max(1, Math.floor(step));
  const out: number[] = [];
  for (let i = 0; i < count; i += s) out.push(i);
  if (out[out.length - 1] !== last) {
    while (out.length > 1 && (last - out[out.length - 1]!) * cellPx < minGapPx) out.pop();
    const tail = out[out.length - 1]!;
    if ((last - tail) * cellPx >= minGapPx) out.push(last);
    else out[out.length - 1] = last; // grid narrower than one label gap: keep the end index
  }
  return out;
}

function minAdjacentGap(indices: number[], cellPx: number): number | null {
  if (indices.length < 2) return null;
  let min = Infinity;
  for (let i = 1; i < indices.length; i++) min = Math.min(min, (indices[i]! - indices[i - 1]!) * cellPx);
  return min === Infinity ? null : min;
}

function publishHeatmapDebug(info: Omit<HeatmapAxisDebug, 'colOverlap' | 'rowOverlap'>): void {
  const w = window as unknown as { __ARRAYREADER_TEST__?: { debug?: boolean }; __ARRAYREADER_HEATMAP_DEBUG__?: HeatmapAxisDebug };
  if (!w.__ARRAYREADER_TEST__?.debug) return;
  w.__ARRAYREADER_HEATMAP_DEBUG__ = {
    ...info,
    colOverlap: info.colMinGapPx !== null && info.colMinGapPx < info.labelFontPx,
    rowOverlap: info.rowMinGapPx !== null && info.rowMinGapPx < info.labelFontPx
  };
}

// ------------------------------------------------------------------ canvas drawing
function draw(): void {
  const canvas = canvasRef.value;
  const box = boxRef.value;
  if (!canvas || !box) return;
  const dpr = window.devicePixelRatio || 1;
  const w = Math.max(1, box.clientWidth);
  const h = Math.max(1, box.clientHeight);
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext('2d');
  if (!ctx) return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  const styles = getComputedStyle(document.documentElement);
  const panel = styles.getPropertyValue('--panel').trim() || '#fff';
  const textColor = styles.getPropertyValue('--weak').trim() || '#666';
  const borderColor = styles.getPropertyValue('--border').trim() || '#ccc';
  const accent = styles.getPropertyValue('--accent').trim() || '#705697';
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = panel;
  ctx.fillRect(0, 0, w, h);

  const dims = displayDims();
  const rows = dims.rows;
  const cols = dims.cols;
  if (rows <= 0 || cols <= 0) return;
  const padL = 30, padT = 24, padR = 8, padB = 8;
  const cell = Math.max(2, Math.floor(Math.min((w - padL - padR) / cols, (h - padT - padB) / rows)));
  const gridW = cell * cols;
  const gridH = cell * rows;
  const ox = padL + Math.max(0, Math.floor((w - padL - padR - gridW) / 2));
  const oy = padT + Math.max(0, Math.floor((h - padT - padB - gridH) / 2));
  const gap = cell >= 8 ? 1 : 0;
  layout = { cell, gap, ox, oy, dispRows: rows, dispCols: cols, gridRows: gridRows.value, gridCols: gridCols.value };

  // Background cells and values
  for (let dr = 0; dr < rows; dr++) {
    for (let dc = 0; dc < cols; dc++) {
      const inv = inverse(dr, dc);
      const idx = inv.r * gridCols.value + inv.c;
      const cellData = gridCells.value[idx] ?? null;
      const x = ox + dc * cell;
      const y = oy + dr * cell;
      colorForCell(cellData, cell - gap, ctx, x, y);
    }
  }
  // Subtle grid lines
  ctx.strokeStyle = panel;
  ctx.lineWidth = gap;
  for (let dr = 0; dr <= rows; dr++) {
    ctx.beginPath();
    ctx.moveTo(ox, oy + dr * cell);
    ctx.lineTo(ox + gridW, oy + dr * cell);
    ctx.stroke();
  }
  for (let dc = 0; dc <= cols; dc++) {
    ctx.beginPath();
    ctx.moveTo(ox + dc * cell, oy);
    ctx.lineTo(ox + dc * cell, oy + gridH);
    ctx.stroke();
  }
  // Outer border
  ctx.strokeStyle = borderColor;
  ctx.lineWidth = 1;
  ctx.strokeRect(ox + 0.5, oy + 0.5, gridW - 1, gridH - 1);

  // Axis labels: density adapts to cell size so 10px digits never stack on top of each other
  // in a short 520×360 canvas. First and last index stay labelled without overlapping.
  const labelFontPx = 10;
  const minLabelGapPx = 11;
  ctx.fillStyle = textColor;
  ctx.font = labelFontPx + 'px "Inter Variable", "Microsoft YaHei UI", sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  const colBaseStep = cols <= 12 ? 1 : cols <= 16 ? 2 : Math.max(4, Math.ceil(cols / 8));
  const rowBaseStep = rows <= 12 ? 1 : rows <= 16 ? 2 : Math.max(4, Math.ceil(rows / 8));
  const colStep = Math.max(colBaseStep, Math.ceil(minLabelGapPx / Math.max(1, cell)));
  const rowStep = Math.max(rowBaseStep, Math.ceil(minLabelGapPx / Math.max(1, cell)));
  const colLabels = axisLabelIndices(cols, colStep, cell, minLabelGapPx);
  const rowLabels = axisLabelIndices(rows, rowStep, cell, minLabelGapPx);
  for (const dc of colLabels) ctx.fillText(String(dc + 1), ox + dc * cell + cell / 2, oy - 11);
  ctx.textAlign = 'right';
  for (const dr of rowLabels) ctx.fillText(String(dr + 1), ox - 6, oy + dr * cell + cell / 2 + 1);
  publishHeatmapDebug({
    canvasWidth: w,
    canvasHeight: h,
    cellPx: cell,
    gapPx: gap,
    originX: ox,
    originY: oy,
    dispRows: rows,
    dispCols: cols,
    labelFontPx,
    minLabelGapPx,
    colStep,
    rowStep,
    colLabels: colLabels.map((i) => i + 1),
    rowLabels: rowLabels.map((i) => i + 1),
    colMinGapPx: minAdjacentGap(colLabels, cell),
    rowMinGapPx: minAdjacentGap(rowLabels, cell)
  });

  // Selected cell
  const sg = selectedGrid.value;
  if (sg) {
    const disp = forward(sg.row, sg.col);
    if (disp.dr >= 0 && disp.dr < rows && disp.dc >= 0 && disp.dc < cols) {
      const x = ox + disp.dc * cell;
      const y = oy + disp.dr * cell;
      ctx.strokeStyle = panel;
      ctx.lineWidth = Math.max(2, cell * 0.12);
      ctx.strokeRect(x + 1, y + 1, cell - 2, cell - 2);
      ctx.strokeStyle = accent;
      ctx.lineWidth = Math.max(1.5, cell * 0.075);
      ctx.strokeRect(x + 1, y + 1, cell - 2, cell - 2);
    }
  }
}

function scheduleDraw(): void {
  if (raf) cancelAnimationFrame(raf);
  raf = requestAnimationFrame(() => { raf = 0; draw(); });
}

function cellAtEvent(event: MouseEvent): { dr: number; dc: number; cell: GridCell | null; inv: { r: number; c: number } } | null {
  const box = boxRef.value;
  if (!box || !layout.cell) return null;
  const rect = box.getBoundingClientRect();
  const x = event.clientX - rect.left;
  const y = event.clientY - rect.top;
  const dc = Math.floor((x - layout.ox) / layout.cell);
  const dr = Math.floor((y - layout.oy) / layout.cell);
  if (dr < 0 || dr >= layout.dispRows || dc < 0 || dc >= layout.dispCols) return null;
  const inv = inverse(dr, dc);
  const idx = inv.r * gridCols.value + inv.c;
  return { dr, dc, cell: gridCells.value[idx] ?? null, inv };
}

function onCanvasClick(event: MouseEvent): void {
  const hit = cellAtEvent(event);
  if (!hit || !hit.cell) return;
  updateSelection(hit.cell.br, hit.cell.bc);
  boxRef.value?.focus({ preventScroll: true });
}

function onCanvasMove(event: MouseEvent): void {
  const hit = cellAtEvent(event);
  if (!hit) { hover.show = false; return; }
  const box = boxRef.value;
  if (!box) return;
  const rect = box.getBoundingClientRect();
  const c = hit.cell;
  if (!c) {
    hover.title = t('wiring.unconnected');
    hover.lines = [t('heatmap.qualityMissing')];
  } else if (c.decoded.ohms === null) {
    hover.title = 'R' + (c.br + 1) + '/C' + (c.bc + 1) + ' · code ' + c.rawCode;
    hover.lines = [t(qualityKey(c.decoded.quality)), c.decoded.reason || t('heatmap.noData')];
  } else {
    hover.title = (sensorMode.value ? 'R' + (c.sr ?? 0) + '/C' + (c.sc ?? 0) + ' ← ' : '') + 'R' + (c.br + 1) + '/C' + (c.bc + 1);
    hover.lines = [formatOhmsValue(c.decoded.ohms), t('heatmap.code') + ' ' + c.rawCode + ' · ' + c.decoded.quality];
  }
  // Viewport coordinates: the popup is position:fixed so it can flip above/left of the cursor and
  // escape the canvas overflow clip when a 520×360 / 150% canvas is too short to hold the detail.
  hover.px = event.clientX;
  hover.py = event.clientY;
  hover.x = event.clientX + 12;
  hover.y = event.clientY + 12;
  hover.show = true;
  void nextTick(positionHover);
}

function positionHover(): void {
  if (!hover.show) return;
  const tip = tooltipRef.value;
  if (!tip) return;
  const tw = tip.offsetWidth;
  const th = tip.offsetHeight;
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const margin = 6;
  const gap = 12;
  // Never cover the stop controls, even when flipping the popup upward/downward on a tiny screen.
  const stops: Array<{ left: number; right: number; top: number; bottom: number }> = [];
  for (const el of Array.from(document.querySelectorAll('[data-testid="live-stop"], [data-testid="live-stop-all"], [data-testid="stop-all-sim"]')) as HTMLElement[]) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) stops.push({ left: r.left, right: r.right, top: r.top, bottom: r.bottom });
  }
  const clamp = (v: number, min: number, max: number): number => Math.max(min, Math.min(v, max));
  const hitsStop = (l: number, t: number): boolean => stops.some((r) => l < r.right + 2 && l + tw > r.left - 2 && t < r.bottom + 2 && t + th > r.top - 2);
  const tryPlace = (l0: number, t0: number): { l: number; t: number } | null => {
    const l = clamp(l0, margin, Math.max(margin, vw - tw - margin));
    const t = clamp(t0, margin, Math.max(margin, vh - th - margin));
    return hitsStop(l, t) ? null : { l, t };
  };
  const preferred = [
    tryPlace(hover.px + gap, hover.py + gap),
    tryPlace(hover.px + gap, hover.py - th - gap),
    tryPlace(hover.px - tw - gap, hover.py + gap),
    tryPlace(hover.px - tw - gap, hover.py - th - gap),
    tryPlace(hover.px - tw / 2, hover.py - th - gap)
  ].filter((x): x is { l: number; t: number } => x !== null);
  let chosen = preferred[0];
  if (!chosen) {
    const minStopTop = stops.length ? Math.min(...stops.map((r) => r.top)) : vh;
    const l = clamp(hover.px - tw / 2, margin, Math.max(margin, vw - tw - margin));
    let t = clamp(minStopTop - th - 4, margin, Math.max(margin, vh - th - margin));
    if (hitsStop(l, t)) t = margin;
    chosen = { l, t };
  }
  hover.x = Math.round(chosen.l);
  hover.y = Math.round(chosen.t);
}

function onCanvasKeydown(event: KeyboardEvent): void {
  const keys = ['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'];
  if (!keys.includes(event.key)) return;
  event.preventDefault();
  const sg = selectedGrid.value;
  if (!sg) {
    if (gridCells.value.length > 0) {
      const first = gridCells.value.find((c) => c !== null);
      if (first) updateSelection(first.br, first.bc);
    }
    return;
  }
  const disp = forward(sg.row, sg.col);
  let dr = disp.dr;
  let dc = disp.dc;
  if (event.key === 'ArrowLeft') dc--;
  if (event.key === 'ArrowRight') dc++;
  if (event.key === 'ArrowUp') dr--;
  if (event.key === 'ArrowDown') dr++;
  const dims = displayDims();
  if (dr < 0 || dr >= dims.rows || dc < 0 || dc >= dims.cols) return;
  const inv = inverse(dr, dc);
  const cell = gridCells.value[inv.r * gridCols.value + inv.c];
  if (!cell) return;
  updateSelection(cell.br, cell.bc);
}

function onScrub(event: Event): void {
  const v = Number((event.target as HTMLInputElement).value);
  seekReplayFrame(v);
}
function onSpeedChange(event: Event): void {
  setReplaySpeed(Number((event.target as HTMLSelectElement).value));
}

watch(
  () => [gridCells.value, selectedGrid.value?.row, selectedGrid.value?.col, colorMode.value, lockRange.value, lockedMin.value, lockedMax.value, rotation.value, mirror.value, viewMode.value, settings.theme],
  scheduleDraw
);
watch(
  () => frame.value?.index,
  () => scheduleDraw()
);
watch(
  () => [replay.meta?.id, replay.active],
  () => {
    if (isReplayView.value) {
      replayViewMode.value = mapping.value ? 'sensor' : 'board';
      ensureReplaySelection();
      inspectorTab.value = 'point';
      scheduleDraw();
    }
  },
  { immediate: true }
);
watch(
  () => liveBoard.value?.id,
  () => { inspectorTab.value = 'point'; scheduleDraw(); }
);
watch(
  () => liveBoard.value?.binding,
  () => { ensureReplaySelection(); scheduleDraw(); }
);
watch(showInspector, () => setTimeout(scheduleDraw, 50));

onMounted(() => {
  scheduleDraw();
  if (boxRef.value && typeof ResizeObserver !== 'undefined') {
    canvasObserver = new ResizeObserver(() => scheduleDraw());
    canvasObserver.observe(boxRef.value);
  }
  // Initial selection for replay / live binding.
  ensureReplaySelection();
});
onBeforeUnmount(() => {
  canvasObserver?.disconnect();
  canvasObserver = null;
  if (raf) cancelAnimationFrame(raf);
  const w = window as unknown as { __ARRAYREADER_HEATMAP_DEBUG__?: HeatmapAxisDebug };
  if (w.__ARRAYREADER_HEATMAP_DEBUG__) delete w.__ARRAYREADER_HEATMAP_DEBUG__;
});
</script>

<style scoped>
.heatmap-view {
  height: 100%;
  min-height: 0;
  display: flex;
  flex-direction: column;
  background: var(--bg);
  overflow: hidden;
}
.heatmap-empty {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 9px;
  text-align: center;
  padding: 24px;
}
.empty-art {
  width: 84px; height: 84px; border-radius: 20px; display: flex; align-items: center; justify-content: center;
  background: var(--panel-accent); color: var(--accent);
}
.heatmap-empty h2 { font-size: var(--fs-xl); }
.heatmap-empty p { max-width: 420px; line-height: 1.6; }
.heatmap-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 6px 11px;
  background: var(--panel);
  border-bottom: 1px solid var(--border-soft);
  flex-wrap: wrap;
  flex: 0 0 auto;
  min-height: 40px;
}
.toolbar-left { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; min-width: 0; }
.toolbar-right { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; justify-content: flex-end; }
.metric {
  display: inline-flex; align-items: center; gap: 4px; font-size: var(--fs-xs); color: var(--weak);
  padding: 2px 4px; white-space: nowrap;
}
.metric.warn { color: var(--warn); font-weight: 600; }
.toolbar-select { width: auto; min-width: 80px; max-width: 190px; height: 26px; padding-top: 2px; padding-bottom: 2px; font-size: var(--fs-xs); }
.color-select { width: 98px; }
.toolbar-check { font-size: var(--fs-xs); align-items: center; white-space: nowrap; }
.toolbar-check input { margin-top: 0; }
.heatmap-body { flex: 1 1 auto; min-height: 0; display: flex; overflow: hidden; }
.canvas-column { flex: 1 1 auto; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.canvas-panel { flex: 1; min-height: 0; display: flex; flex-direction: column; }
.canvas-stage { flex: 1; min-height: 0; display: flex; align-items: stretch; padding: 7px 8px 4px 8px; gap: 4px; }
.canvas-box {
  position: relative;
  flex: 1 1 auto;
  min-width: 0;
  min-height: 180px;
  background: var(--panel);
  border: 1px solid var(--border-soft);
  border-radius: var(--radius);
  overflow: hidden;
  cursor: crosshair;
  outline: none;
}
.canvas-box:focus-visible { box-shadow: var(--focus-visible); border-color: var(--focus-ring); }
.canvas-box canvas { display: block; width: 100%; height: 100%; }
.canvas-overlay {
  position: absolute; inset: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px;
  background: color-mix(in srgb, var(--panel) 82%, transparent);
  color: var(--weak); text-align: center; padding: 14px; backdrop-filter: blur(1px);
}
.canvas-overlay strong { color: var(--text); font-size: var(--fs-md); }
.cell-tooltip {
  /* Fixed so a short canvas's overflow:hidden cannot clip the popup; JS flips/clamps it inside the viewport and away from stop controls. */
  position: fixed; z-index: 1100; pointer-events: none;
  background: var(--panel); color: var(--text); border: 1px solid var(--border);
  border-radius: var(--radius); box-shadow: var(--shadow-pop); padding: 6px 8px;
  display: flex; flex-direction: column; gap: 2px; font-size: var(--fs-xs); line-height: 1.45;
  max-width: min(240px, calc(100vw - 12px));
  overflow-wrap: anywhere;
}
.cell-tooltip strong { font-size: var(--fs-xs); font-weight: 650; }
.heatmap-legend {
  flex: 0 0 56px; width: 56px; display: flex; flex-direction: column; align-items: center;
  padding: 4px 0 2px; gap: 3px;
}
.legend-title { font-size: 10px; color: var(--weak); white-space: nowrap; text-align: center; }
.legend-body { flex: 1; min-height: 80px; width: 100%; display: flex; flex-direction: column; align-items: center; gap: 2px; padding: 2px 0; }
.legend-gradient { width: 11px; flex: 1 1 auto; min-height: 60px; border-radius: 3px; border: 1px solid var(--border-soft); }
.legend-labels { display: flex; flex-direction: column; justify-content: space-between; align-items: center; width: 100%; font-size: 9px; color: var(--weak); line-height: 1.2; gap: 16px; margin-top: -2px; }
.legend-labels span { white-space: nowrap; }
.legend-bad { font-size: 9px; text-align: center; }
.legend-hint { display: none; }
.heatmap-banner {
  display: flex; align-items: center; gap: 8px; margin: 0 8px 5px; padding: 7px 9px; border-radius: var(--radius);
  font-size: var(--fs-sm);
}
.heatmap-banner.danger { background: var(--danger-bg); border: 1px solid color-mix(in srgb, var(--error) 34%, var(--border)); color: var(--error); }
.inspector {
  flex: 0 0 var(--inspector-w);
  width: var(--inspector-w);
  border-left: 1px solid var(--border);
  background: var(--panel);
  display: flex;
  flex-direction: column;
  min-height: 0;
  min-width: 0;
}
.inspector-head {
  display: flex; align-items: center; justify-content: space-between; gap: 8px;
  padding: 7px 9px; border-bottom: 1px solid var(--border-soft); font-size: var(--fs-sm); flex: 0 0 auto;
  min-height: 38px;
}
.inspector-scroll { flex: 1 1 auto; overflow: auto; padding: 10px 10px 16px; min-height: 0; }
.selected-card { padding: 10px; border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); }
.selected-point { margin-top: 8px; font-size: var(--fs-sm); font-weight: 600; color: var(--weak); letter-spacing: 0.01em; }
.selected-value { font-size: var(--fs-2xl); font-weight: 680; letter-spacing: -0.02em; line-height: 1.18; margin: 2px 0 8px; font-variant-numeric: tabular-nums; }
.sel-meta { display: flex; flex-direction: column; gap: 4px; font-size: var(--fs-xs); }
.sel-meta > div { display: flex; justify-content: space-between; gap: 10px; align-items: baseline; }
.sel-meta .muted { flex: 0 0 auto; }
.sel-meta span:last-child { text-align: right; word-break: break-word; }
.inspector-empty { padding: 18px 8px; }
.inspector-section { margin-top: 13px; padding-top: 11px; border-top: 1px solid var(--border-soft); }
.stats-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 7px 8px; }
.stats-grid > div { display: flex; flex-direction: column; gap: 1px; }
.stats-grid strong { font-size: var(--fs-sm); font-weight: 600; font-variant-numeric: tabular-nums; }
.quality-list { margin-top: 9px; display: flex; flex-direction: column; gap: 3px; }
.q-row { display: flex; align-items: center; gap: 6px; font-size: var(--fs-xs); color: var(--weak); }
.q-row strong { margin-left: auto; color: var(--text); font-weight: 560; }
.q-dot { width: 8px; height: 8px; border-radius: 2px; flex: 0 0 auto; }
.q-dot.ok { background: #2c9a76; }
.q-dot.reserved { background: #c69a52; }
.q-dot.saturated { background: #c2772e; }
.q-dot.overrange { background: #b65c3c; }
.q-dot.invalid { background: #a52a1a; }
.temp-summary { display: flex; flex-direction: column; gap: 3px; }
.temp-value { font-size: var(--fs-xl); font-weight: 650; }
.map-strings { display: flex; flex-direction: column; gap: 3px; line-height: 1.5; word-break: break-word; }
.map-strings .muted { display: inline-block; margin-right: 4px; }
.trend-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px; font-size: var(--fs-sm); }
.trend-pane { display: flex; flex-direction: column; }
.heatmap-timeline {
  flex: 0 0 auto;
  border-top: 1px solid var(--border);
  background: var(--panel);
  padding: 6px 10px 5px;
}
.timeline-row { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
.timeline-label { flex: 0 0 auto; min-width: 84px; gap: 5px; }
.live-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--weak); }
.live-dot.active { background: var(--ok); box-shadow: 0 0 0 3px color-mix(in srgb, var(--ok) 22%, transparent); animation: pulse 1.5s infinite; }
.live-track { flex: 1 1 150px; min-width: 110px; display: flex; flex-direction: column; gap: 2px; }
.live-track-axis {
  height: 15px;
  display: flex;
  align-items: flex-end;
  justify-content: space-between;
  border-bottom: 1px solid var(--border-soft);
  padding: 0 2px;
}
.tick { width: 1px; height: 5px; background: var(--border); }
.tick.major { height: 10px; background: var(--weak); }
.live-track-labels { display: flex; justify-content: space-between; gap: 8px; line-height: 1.3; }
.timeline-controls { flex: 0 0 auto; flex-wrap: wrap; gap: 5px; }
.timeline-note {
  display: flex; align-items: flex-start; gap: 5px; margin-top: 5px; line-height: 1.45;
  color: var(--weak); padding: 0 1px; font-size: var(--fs-xs);
}
.replay-scrub { flex: 1 1 240px; min-width: 130px; display: flex; flex-direction: column; gap: 1px; }
.replay-slider { width: 100%; accent-color: var(--accent); height: 20px; cursor: pointer; }
.scrub-meta { display: flex; justify-content: space-between; gap: 8px; color: var(--weak); }
.replay-actions { flex: 0 0 auto; }
.speed-select { width: 72px; }
.play-btn { background: var(--panel-accent); color: var(--accent); border: 1px solid color-mix(in srgb, var(--accent) 30%, var(--border)); border-radius: 50%; }
@media (max-width: 1040px) {
  .inspector { flex-basis: 250px; width: 250px; }
  .heatmap-legend { flex-basis: 48px; width: 48px; }
}
@media (max-width: 900px) {
  .heatmap-view .inspector { display: none; }
  .heatmap-toolbar { padding: 5px 7px; }
  .heatmap-toolbar .toolbar-check span { display: none; }
  .toolbar-select { max-width: 150px; }
  .timeline-label { min-width: 60px; }
}
@media (max-width: 600px) {
  .heatmap-legend { display: none; }
  .canvas-stage { padding: 4px 5px 2px; }
  .heatmap-toolbar { gap: 4px; }
  .toolbar-left .metric:nth-of-type(n+3) { display: none; }
  .toolbar-right { gap: 2px; }
  .color-select { width: 86px; }
  .timeline-copy { display: none; }
  .heatmap-timeline { padding: 5px 6px 4px; }
}

/* Short screens (e.g. 520×360): prioritise a usable heatmap and reachable stop controls. */
@media (max-height: 560px) {
  .heatmap-toolbar {
    padding: 3px 6px;
    gap: 4px;
    min-height: 0;
    flex-wrap: wrap;
  }
  .toolbar-left { gap: 4px; flex-wrap: wrap; flex: 0 1 auto; }
  /* Compact metric chips are hidden on short screens; status badges (raw mode / pending / replay) keep the key state visible. */
  .toolbar-left .metric { display: none; }
  .toolbar-right { flex-wrap: wrap; gap: 3px; flex: 0 1 auto; }
  .toolbar-right select:not([data-testid="heatmap-display-mode"]),
  .toolbar-right .toolbar-check,
  .toolbar-right .icon-btn { display: none; }
  .toolbar-select { height: 24px; min-width: 66px; max-width: 128px; font-size: 10px; }
  .heatmap-timeline { padding: 3px 6px; }
  .timeline-row { flex-wrap: wrap; gap: 5px; row-gap: 3px; }
  .timeline-label, .live-track, .timeline-note, .timeline-copy { display: none; }
  .timeline-controls { flex-wrap: wrap; gap: 4px; max-width: 100%; }
  .timeline-controls .btn { padding: 3px 6px; font-size: var(--fs-xs); min-height: 26px; }
  .canvas-stage { padding: 3px 4px 2px; }
  .canvas-box { min-height: 72px; }
  .heatmap-body { min-height: 72px; }
  .inspector { display: none; }
}

/* 520×360-class tiny screens: keep the toolbar to two compact rows and the stop controls on a
   single row, and let the canvas absorb any slack (never the stop controls). */
@media (max-width: 600px) and (max-height: 560px) {
  .heatmap-toolbar { padding: 2px 5px; gap: 2px 4px; }
  .toolbar-left { gap: 3px; }
  .toolbar-right { gap: 3px; }
  .heatmap-toolbar .badge {
    font-size: min(13px, var(--fs-xs));
    line-height: 1.3;
    padding: 1px 5px;
    gap: 3px;
    max-width: 100%;
  }
  .heatmap-toolbar .badge .app-icon { width: 11px; height: 11px; }
  .heatmap-toolbar .btn.small {
    min-height: 24px;
    padding: 2px 6px;
    gap: 4px;
    font-size: min(14px, var(--fs-xs));
    line-height: 1.2;
  }
  .heatmap-toolbar .btn.small .app-icon { width: 12px; height: 12px; }
  .heatmap-toolbar .toolbar-select {
    height: 24px;
    min-height: 0;
    min-width: 54px;
    max-width: 180px;
    padding: 1px 20px 1px 5px;
    font-size: min(13px, var(--fs-xs));
    line-height: 1.2;
    background-position: right 4px center;
    background-size: 11px;
  }
  /* The body may shrink below the canvas min-height so a wrapped toolbar can never push the
     timeline below .heatmap-view's overflow:hidden edge. */
  .heatmap-body { min-height: 0; }
  .canvas-stage { padding: 2px 3px; }
  /* Borderless box (inset hairline instead) so border-box and content-box geometry coincide:
     the shared click/hover helpers derive cell size from getBoundingClientRect(), while draw()
     uses clientWidth/clientHeight. With a 1px outer border these can differ by one cell at
     certain canvas heights (e.g. 520×360 zh 100%), shifting R12/C12 hits by a row/column. */
  .canvas-box {
    min-height: 40px;
    border: 0;
    box-shadow: inset 0 0 0 1px var(--border-soft);
  }
  .heatmap-timeline { padding: 2px 5px; }
  .timeline-row { flex-wrap: wrap; gap: 3px; row-gap: 2px; }
  .timeline-controls { flex-wrap: wrap; gap: 3px; max-width: 100%; }
  .timeline-controls .btn.small {
    min-height: 24px;
    padding: 2px 6px;
    gap: 4px;
    font-size: min(16px, var(--fs-xs));
    line-height: 1.2;
  }
  .timeline-controls .btn.small .app-icon { width: 13px; height: 13px; }
}
</style>
