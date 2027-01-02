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
          <span v-if="!isReplayView && liveBoard && liveBoard.info && acqSummaryText" class="metric" data-testid="heatmap-acq-summary" :data-strategy="liveBoard.strategy" :data-profile-id="profileSummary?.profileId ?? ''" :data-n="profileSummary?.n ?? 0" :data-mhz="profileSummary?.actualMhz ?? 0" :data-mode="profileSummary?.modeName ?? ''">{{ acqSummaryText }}</span>
          <span v-if="!isReplayView && liveBoard && liveBoard.info && renderStatsText" class="metric" data-testid="heatmap-render-stats" :data-render-fps="Math.round(displaySnapshot.renderFps)" :data-target-hz="Math.round(displaySnapshot.targetHz)" :data-detected-hz="Math.round(displaySnapshot.detectedHz)" :data-skipped="displaySnapshot.skipped">{{ renderStatsText }}</span>
          <span v-if="dropped > 0" class="metric warn" data-testid="heatmap-dropped"><AppIcon name="warning" :size="13" /> {{ t('heatmap.dropped', { n: dropped }) }}</span>
          <span v-if="isReplayView && replay.meta" class="metric">{{ replay.meta.defaultColumns }} {{ t('records.columns') === 'Default wide columns' ? 'cols' : '列' }}</span>
          <span v-if="liveBoard && bindingPending && !isReplayView" class="metric warn" data-testid="heatmap-pending"><AppIcon name="info" :size="13" /> {{ t('wiring.pendingBinding') }}</span>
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
              :peaks="trendPeaksRef"
              :revision="trendRevision"
              :label="selPointLabel"
              :empty-text="t('heatmap.trendNoData')"
              :cap-hz="trendCapHz"
            />
            <div v-else class="empty-state"><span>{{ t('heatmap.clickCell') }}</span></div>
            <p class="muted xs mt-8">{{ t('heatmap.trendHint', { n: trendSampleCount }) }}</p>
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
// Display architecture / 显示架构：
// - The rAF DisplayPipeline is the only per-frame driver: its draw sink paints the canvas synchronously with the
//   latest frame (one paint per displayed frame) and writes board.displayFrame/stats; Vue text (inspector, toolbar,
//   legend) is refreshed from a throttled snapshot (~10 Hz), so received frames never force a full Vue tree update.
// - 显示管线是每帧唯一驱动：draw sink 同步绘制最新帧 canvas（每个显示节拍只画一次）并写 board 显示字段；
//   Vue 文本（检查器/工具条/图例）约 10Hz 从快照刷新，收帧不会触发整棵 Vue 更新。
// - No new frame and no interaction/theme/mapping/resize change -> no canvas repaint.
//   无新帧且无交互/主题/映射/尺寸变化时不重绘 canvas。
// - Trend uses TrendPeaks fed at full rate by pipeline.subscribePublish (ring backfill), rendered by TrendChart
//   with coalesced redraws throttled to the effective display cap.
//   趋势由全速率 publish 订阅（及 ring 回填）喂给 TrendPeaks，TrendChart 合并重绘并节流到有效显示上限。
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue';
import AppIcon from '../components/AppIcon.vue';
import TrendChart from '../components/TrendChart.vue';
import { t } from '../i18n';
import { activeWorkbenchThemeId, openPage, settings, toggleInspector } from '../app/ui';
import { getTheme } from '../app/themes';
import {
  activeBoard, boards, currentReplayFrame, exitReplay, findRecordingMeta, findRuntime, getDisplayMapping,
  isBindingPending, mappingStartError, openStopAllDialog, profileSummaryForBoard, reconnectBoard, replay, seekReplayFrame,
  setBoardViewMode, setReplaySpeed, setSelectedCell, startAcquisition, startRecording, stepReplay, stopBoard, stopRecording,
  targetMode, toggleReplayPlay, togglePauseView, validateBoardRate
} from '../app/workbench';
import { decodeOhms, decodeResistance, type ResistanceQuality } from '../core/protocol';
import { estimatePressure, type SensorDevice } from '../core/sensor';
import { formatDuration, formatOhms, formatOhmsValue } from '../core/util/format';
import type { FrozenMapping, StoredFrame } from '../app/domain';
import {
  TrendPeaks, effectiveDisplayCap, getBoardDisplayPipeline, getDetectedDisplayHz,
  type DisplayDrawEvent, type DisplayPipeline
} from '../core/display';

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
interface DecodedFlat {
  rawCode: number;
  decoded: ReturnType<typeof decodeResistance>;
}
interface StatsResult {
  okCount: number;
  badCount: number;
  total: number;
  min: number | null;
  max: number | null;
  avg: number | null;
  quality: Record<ResistanceQuality, number>;
}
interface DisplayInfoSnapshot {
  renderFps: number;
  skipped: number;
  targetHz: number;
  detectedHz: number;
}
interface UiSnapshot {
  frame: StoredFrame | null;
  mapping: FrozenMapping | null;
  gridCells: Array<GridCell | null>;
  stats: StatsResult;
  bindingPending: boolean;
  dropped: number;
  bufferCount: number;
  bufferRange: string;
  display: DisplayInfoSnapshot;
}
interface DrawContext {
  mapping: FrozenMapping | null;
  sensorMode: boolean;
  gridRows: number;
  gridCols: number;
  boardRows: number;
  boardCols: number;
}
interface GeometryCache {
  key: string;
  cell: number;
  gap: number;
  ox: number;
  oy: number;
  rows: number;
  cols: number;
  colLabels: number[];
  rowLabels: number[];
  colStep: number;
  rowStep: number;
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
let geometryCache: GeometryCache | null = null;
let canvasObserver: ResizeObserver | null = null;
let raf = 0;
let paintRequested = false;
let uiTimer: ReturnType<typeof setInterval> | null = null;
let lastUiRefreshAt = 0;
let lastUiSignature = '';

// Non-reactive display frame state: pipeline draw events update this and paint the canvas directly.
// 非响应式显示帧状态：管线 draw 事件更新它并直接绘制 canvas。
let drawFrame: StoredFrame | null = null;
let drawFrameSig = '';
let attachedBoardId: string | null = null;
let attachedPipeline: DisplayPipeline<StoredFrame> | null = null;
let pipelineDrawUnsub: (() => void) | null = null;

// ------------------------------------------------------------------ trend state
const TREND_BUCKET_MS = 20;
const TREND_WINDOW_MS = 10000;
const TREND_MAX_BUCKETS = 3000;
function newTrendPeaks(): TrendPeaks {
  return new TrendPeaks({ bucketMs: TREND_BUCKET_MS, windowMs: TREND_WINDOW_MS, maxBuckets: TREND_MAX_BUCKETS });
}
const trendPeaksRef = shallowRef<TrendPeaks>(newTrendPeaks());
const trendRevision = ref(0);
const trendSampleCount = ref(0);
let trendMode: 'none' | 'live' | 'replay' = 'none';
let trendPublishUnsub: (() => void) | null = null;
let trendDirty = false;
let trendLastRingIndex: number | null = null;
let trendCellFlat = -1;

// ------------------------------------------------------------------ derived UI state
function emptyQuality(): Record<ResistanceQuality, number> {
  return { ok: 0, reserved: 0, saturated: 0, overrange: 0, invalid: 0 };
}
function emptyStats(total = 0): StatsResult {
  return { okCount: 0, badCount: 0, total, min: null, max: null, avg: null, quality: emptyQuality() };
}
const EMPTY_DISPLAY: DisplayInfoSnapshot = { renderFps: 0, skipped: 0, targetHz: 0, detectedHz: 0 };
const snapshot = shallowRef<UiSnapshot>({
  frame: null, mapping: null, gridCells: [], stats: emptyStats(), bindingPending: false, dropped: 0, bufferCount: 0, bufferRange: '—', display: { ...EMPTY_DISPLAY }
});

const isReplayView = computed(() => targetMode.value === 'replay' && replay.active);
const liveBoard = computed(() => activeBoard.value);
const dataAvailable = computed(() => isReplayView.value ? Boolean(replay.meta) : Boolean(liveBoard.value));
const frame = computed<StoredFrame | null>(() => snapshot.value.frame);
const mapping = computed<FrozenMapping | null>(() => snapshot.value.mapping);
const gridCells = computed<Array<GridCell | null>>(() => snapshot.value.gridCells);
const stats = computed<StatsResult>(() => snapshot.value.stats);
const bindingPending = computed(() => snapshot.value.bindingPending);
const dropped = computed(() => snapshot.value.dropped);
const bufferCount = computed(() => snapshot.value.bufferCount);
const bufferRange = computed(() => snapshot.value.bufferRange);
const displaySnapshot = computed(() => snapshot.value.display);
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

const profileSummary = computed(() => (!isReplayView.value && liveBoard.value ? profileSummaryForBoard(liveBoard.value) : null));

function strategyName(strategy: string): string {
  return t(('strategy.' + strategy) as Parameters<typeof t>[0]);
}
function formatMhzText(mhz: number): string {
  if (!Number.isFinite(mhz) || mhz <= 0) return '—';
  const hz = mhz / 1000;
  if (Number.isInteger(hz)) return String(hz);
  return hz.toFixed(3).replace(/0+$/, '').replace(/\.$/, '');
}
const acqSummaryText = computed(() => {
  const s = profileSummary.value;
  if (!s) return '';
  if (s.entry || s.strategy === 'low-latency') {
    return t('heatmap.acqSummary', {
      strategy: strategyName(s.strategy),
      mode: s.modeName || 'P2',
      hz: formatMhzText(s.actualMhz),
      n: s.n > 0 ? s.n : 1
    });
  }
  return strategyName(s.strategy);
});
const renderStatsText = computed(() => {
  if (isReplayView.value || !liveBoard.value || !liveBoard.value.info) return '';
  const d = displaySnapshot.value;
  if (d.targetHz <= 0) return '';
  return t('heatmap.renderStats', { fps: Math.round(d.renderFps), cap: Math.round(d.targetHz), skipped: d.skipped });
});

const invRow = computed<number[]>(() => inverseMap(mapping.value?.rowToSensor ?? []));
const invCol = computed<number[]>(() => inverseMap(mapping.value?.colToSensor ?? []));

function inverseMap(targets: Array<number | null>): number[] {
  const inv: number[] = [];
  targets.forEach((target, bi) => { if (target !== null) inv[target - 1] = bi; });
  return inv;
}

// ------------------------------------------------------------------ decode / stats (cached per frame)
const decodeCache = new WeakMap<object, DecodedFlat[]>();
function decodedFlat(f: StoredFrame): DecodedFlat[] {
  const cached = decodeCache.get(f);
  if (cached) return cached;
  const codes = f.codes;
  const out: DecodedFlat[] = new Array(codes.length);
  for (let i = 0; i < codes.length; i++) {
    const rawCode = codes[i]!;
    out[i] = { rawCode, decoded: decodeResistance(rawCode) };
  }
  decodeCache.set(f, out);
  return out;
}

function computeStats(cells: Array<GridCell | null>, total: number): StatsResult {
  let min = Infinity;
  let max = -Infinity;
  let sum = 0;
  let ok = 0;
  const quality = emptyQuality();
  for (const c of cells) {
    if (!c) continue;
    quality[c.decoded.quality]++;
    if (c.decoded.quality === 'ok' && c.decoded.ohms !== null) {
      const v = c.decoded.ohms;
      if (v < min) min = v;
      if (v > max) max = v;
      sum += v;
      ok++;
    }
  }
  return {
    okCount: ok,
    badCount: quality.reserved + quality.saturated + quality.overrange + quality.invalid,
    total,
    min: ok > 0 ? min : null,
    max: ok > 0 ? max : null,
    avg: ok > 0 ? sum / ok : null,
    quality
  };
}

function buildCells(f: StoredFrame | null, ctx: DrawContext): { cells: Array<GridCell | null>; stats: StatsResult } {
  const rows = ctx.gridRows;
  const cols = ctx.gridCols;
  const bCols = ctx.boardCols;
  const out: Array<GridCell | null> = new Array(Math.max(0, rows * cols)).fill(null);
  if (!f || rows === 0 || cols === 0) return { cells: out, stats: emptyStats(rows * cols) };
  const flat = decodedFlat(f);
  const m = ctx.mapping;
  if (ctx.sensorMode && m) {
    const invR = inverseMap(m.rowToSensor);
    const invC = inverseMap(m.colToSensor);
    for (let sr = 0; sr < rows; sr++) {
      const br = invR[sr];
      if (br === undefined) continue;
      for (let sc = 0; sc < cols; sc++) {
        const bc = invC[sc];
        if (bc === undefined) continue;
        const boardFlat = br * bCols + bc;
        const d = flat[boardFlat];
        if (!d) continue;
        out[sr * cols + sc] = { gridRow: sr, gridCol: sc, br, bc, sr: sr + 1, sc: sc + 1, rawCode: d.rawCode, decoded: d.decoded };
      }
    }
  } else {
    for (let br = 0; br < rows; br++) {
      for (let bc = 0; bc < cols; bc++) {
        const boardFlat = br * bCols + bc;
        const d = flat[boardFlat];
        if (!d) continue;
        const srTarget = m ? m.rowToSensor[br] : null;
        const scTarget = m ? m.colToSensor[bc] : null;
        out[br * cols + bc] = {
          gridRow: br, gridCol: bc, br, bc,
          sr: srTarget === null || srTarget === undefined ? null : srTarget,
          sc: scTarget === null || scTarget === undefined ? null : scTarget,
          rawCode: d.rawCode, decoded: d.decoded
        };
      }
    }
  }
  return { cells: out, stats: computeStats(out, rows * cols) };
}

function currentDrawContext(): DrawContext {
  const rep = isReplayView.value;
  const b = liveBoard.value;
  const board = rep ? replay.meta?.board : b?.info;
  const rows = board?.rows ?? 0;
  const cols = board?.cols ?? 0;
  const mappingNow = rep ? (replay.meta?.mapping ?? null) : getDisplayMapping(b);
  const vm = rep ? replayViewMode.value : (b?.viewMode ?? 'sensor');
  const sensor = vm === 'sensor' && mappingNow !== null;
  return {
    mapping: mappingNow,
    sensorMode: sensor,
    gridRows: sensor ? mappingNow!.sensorRows : rows,
    gridCols: sensor ? mappingNow!.sensorCols : cols,
    boardRows: rows,
    boardCols: cols
  };
}

function currentFrameForDisplay(): StoredFrame | null {
  if (isReplayView.value) return drawFrame ?? currentReplayFrame.value;
  return drawFrame ?? liveBoard.value?.displayFrame ?? liveBoard.value?.latestFrame ?? null;
}

function frameSig(f: StoredFrame | null): string {
  if (!f) return 'none';
  return f.index + ':' + f.seq + ':' + f.hostEpochUs;
}

// ------------------------------------------------------------------ throttled Vue snapshot
function refreshUi(force = false): void {
  const rep = isReplayView.value;
  const b = liveBoard.value;
  if (!rep && !b) {
    if (force || lastUiSignature !== 'empty') {
      lastUiSignature = 'empty';
      snapshot.value = { frame: null, mapping: null, gridCells: [], stats: emptyStats(), bindingPending: false, dropped: 0, bufferCount: 0, bufferRange: '—', display: { ...EMPTY_DISPLAY } };
    }
    return;
  }
  const ctx = currentDrawContext();
  const f = currentFrameForDisplay();
  const fSig = frameSig(f);
  const m = ctx.mapping;
  const mappingKey = m
    ? [m.sensorId, m.mappingFingerprint ?? '', m.boardRows, m.boardCols, m.sensorRows, m.sensorCols, m.rowToSensor.join(','), m.colToSensor.join(',')].join('|')
    : 'none';
  const pipeline = !rep && b ? getBoardDisplayPipeline<StoredFrame>(b.id) : null;
  let display: DisplayInfoSnapshot;
  if (pipeline) {
    const s = pipeline.getSummary();
    display = { renderFps: s.renderFps, skipped: s.displaySkipped, targetHz: s.targetHz, detectedHz: s.detectedHz };
  } else if (!rep && b) {
    display = {
      renderFps: b.renderFps ?? 0,
      skipped: b.displaySkipped ?? 0,
      targetHz: b.displayTargetHz > 0 ? b.displayTargetHz : effectiveDisplayCap(settings.displayRefresh, getDetectedDisplayHz()),
      detectedHz: b.displayDetectedHz > 0 ? b.displayDetectedHz : getDetectedDisplayHz()
    };
  } else {
    display = { ...EMPTY_DISPLAY };
  }
  const droppedNow = rep ? 0 : (b?.droppedFrames ?? 0);
  const pendingNow = rep || !b ? false : isBindingPending(b);
  let bufferCountNow = 0;
  let bufferRangeNow = '—';
  if (!rep && b) {
    const rt = findRuntime(b.id);
    if (rt) {
      const ring = rt.getRecentFrames(6000);
      bufferCountNow = ring.length;
      if (ring.length > 0) bufferRangeNow = (ring[0]!.hostRelUs / 1e6).toFixed(1) + '–' + (ring[ring.length - 1]!.hostRelUs / 1e6).toFixed(1) + ' s';
    }
  }
  const recMeta = !rep && b?.activeRecordingId ? findRecordingMeta(b.activeRecordingId) : null;
  const prof = !rep && b ? profileSummaryForBoard(b) : null;
  const sig = [
    rep ? 'replay' : 'live', b?.id ?? '', b?.state ?? '', b?.info?.key ?? '', b?.info?.boot ?? '', b?.info?.uidHex ?? '',
    rep ? (replay.meta?.id ?? '') : '', rep ? replay.index : '', rep ? replay.timeUs : '',
    fSig, mappingKey, ctx.sensorMode ? 'sensor' : 'board', ctx.gridRows, ctx.gridCols, ctx.boardRows, ctx.boardCols,
    b?.viewPaused ? '1' : '0', b?.activeRecordingId ?? '', recMeta?.frameCount ?? 0,
    droppedNow, pendingNow ? '1' : '0', bufferCountNow, bufferRangeNow,
    Math.round(display.renderFps * 10), display.skipped, Math.round(display.targetHz), Math.round(display.detectedHz),
    prof ? [prof.strategy, prof.profileId ?? '', prof.actualMhz, prof.n, prof.modeName, prof.available ? '1' : '0'].join(':') : ''
  ].join('|');
  if (!force && sig === lastUiSignature) return;
  lastUiSignature = sig;
  const { cells, stats: st } = buildCells(f, ctx);
  snapshot.value = {
    frame: f, mapping: m, gridCells: cells, stats: st,
    bindingPending: pendingNow, dropped: droppedNow, bufferCount: bufferCountNow, bufferRange: bufferRangeNow, display
  };
}

function refreshUiThrottled(): void {
  const now = performance.now();
  if (now - lastUiRefreshAt < 100) return;
  lastUiRefreshAt = now;
  refreshUi();
}

// ------------------------------------------------------------------ geometry helpers
function forwardRC(r: number, c: number, rows: number, cols: number): { dr: number; dc: number } {
  let rr = r;
  let cc = mirror.value ? cols - 1 - c : c;
  if (rotation.value === 90) return { dr: cc, dc: rows - 1 - rr };
  if (rotation.value === 180) return { dr: rows - 1 - rr, dc: cols - 1 - cc };
  if (rotation.value === 270) return { dr: cols - 1 - cc, dc: rr };
  return { dr: rr, dc: cc };
}
function inverseRC(dr: number, dc: number, rows: number, cols: number): { r: number; c: number } {
  let rr = dr;
  let cc = dc;
  if (rotation.value === 90) { rr = rows - 1 - dc; cc = dr; }
  else if (rotation.value === 180) { rr = rows - 1 - dr; cc = cols - 1 - dc; }
  else if (rotation.value === 270) { rr = dc; cc = cols - 1 - dr; }
  if (mirror.value) cc = cols - 1 - cc;
  return { r: rr, c: cc };
}
function displayDims(rows: number, cols: number): { rows: number; cols: number } {
  return rotation.value === 90 || rotation.value === 270 ? { rows: cols, cols: rows } : { rows, cols };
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

const simAcquiring = computed(() => boards.filter((b) => b.sourceKind === 'sim' && (b.state === 'acquiring' || b.state === 'single')).length);
const boardsBusy = computed(() => boards.filter((b) => b.state === 'acquiring' || b.state === 'single').length);
const recordingMeta = computed(() => liveBoard.value?.activeRecordingId ? findRecordingMeta(liveBoard.value.activeRecordingId) ?? null : null);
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

// Temperature summary / 温度摘要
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

// ------------------------------------------------------------------ trend pipeline (full-rate aggregation)
function currentTrendSelection(): { flat: number } | null {
  const rep = isReplayView.value;
  const b = liveBoard.value;
  const board = rep ? replay.meta?.board : b?.info;
  const rows = board?.rows ?? 0;
  const cols = board?.cols ?? 0;
  if (rows <= 0 || cols <= 0) return null;
  const br = rep ? replaySel.row : (b?.selectedRow ?? 0);
  const bc = rep ? replaySel.col : (b?.selectedCol ?? 0);
  if (br < 0 || br >= rows || bc < 0 || bc >= cols) return null;
  return { flat: br * cols + bc };
}

function pushTrendFrame(f: StoredFrame): void {
  if (trendCellFlat < 0) return;
  const code = f.codes[trendCellFlat];
  const ohms = code === undefined ? Number.NaN : decodeOhms(code);
  trendPeaksRef.value.push(f.hostRelUs / 1000, Number.isFinite(ohms) ? ohms : null);
}

function onTrendPublish(f: StoredFrame): void {
  if (trendMode !== 'live' || trendCellFlat < 0) return;
  pushTrendFrame(f);
  trendDirty = true;
}

function stopTrendSubscription(): void {
  trendPublishUnsub?.();
  trendPublishUnsub = null;
  trendDirty = false;
}

function rebuildReplayTrend(): void {
  const peaks = trendPeaksRef.value;
  peaks.reset();
  const sel = currentTrendSelection();
  if (!sel) return;
  trendCellFlat = sel.flat;
  const frames = replay.frames;
  if (frames.length === 0) return;
  const idx = Math.min(frames.length - 1, Math.max(0, replay.index));
  const latestUs = Math.max(frames[idx]!.hostRelUs, replay.timeUs || 0);
  const minUs = latestUs - TREND_WINDOW_MS * 1000;
  const start = Math.max(0, idx - 6000 + 1);
  for (let i = start; i <= idx; i++) {
    const f = frames[i]!;
    if (f.hostRelUs < minUs) continue;
    pushTrendFrame(f);
  }
}

function startTrend(): void {
  stopTrendSubscription();
  trendPeaksRef.value = newTrendPeaks();
  trendSampleCount.value = 0;
  trendCellFlat = -1;
  trendLastRingIndex = null;
  const sel = currentTrendSelection();
  if (!sel) { trendMode = 'none'; trendRevision.value++; return; }
  trendCellFlat = sel.flat;
  if (isReplayView.value) {
    trendMode = 'replay';
    rebuildReplayTrend();
    trendSampleCount.value = trendPeaksRef.value.sampleCount;
    trendRevision.value++;
    return;
  }
  trendMode = 'live';
  const b = liveBoard.value;
  const rt = b ? findRuntime(b.id) : undefined;
  if (rt) {
    const ring = rt.getRecentFrames(6000);
    for (const f of ring) { pushTrendFrame(f); }
    if (ring.length > 0) trendLastRingIndex = ring[ring.length - 1]!.index;
  }
  const pipeline = b ? getBoardDisplayPipeline<StoredFrame>(b.id) : null;
  if (pipeline) trendPublishUnsub = pipeline.subscribePublish((f) => onTrendPublish(f));
  trendSampleCount.value = trendPeaksRef.value.sampleCount;
  trendDirty = false;
  trendRevision.value++;
}

function stopTrend(): void {
  stopTrendSubscription();
  trendMode = 'none';
  trendCellFlat = -1;
  trendLastRingIndex = null;
  trendPeaksRef.value = newTrendPeaks();
  trendSampleCount.value = 0;
}

// Fallback when no display pipeline is registered (e.g. legacy harness): read new ring frames at ~10 Hz.
// 无显示管线注册时的回退：约 10Hz 读取 ring 新帧，仍保证全速率样本被聚合。
function ingestTrendFallback(): void {
  if (trendMode !== 'live' || trendPublishUnsub || trendCellFlat < 0) return;
  const b = liveBoard.value;
  const rt = b ? findRuntime(b.id) : undefined;
  if (!rt) return;
  const ring = rt.getRecentFrames(6000);
  let pushed = 0;
  for (const f of ring) {
    if (trendLastRingIndex !== null && f.index <= trendLastRingIndex) continue;
    pushTrendFrame(f);
    pushed++;
  }
  if (ring.length > 0) trendLastRingIndex = ring[ring.length - 1]!.index;
  if (pushed > 0) {
    trendDirty = false;
    trendSampleCount.value = trendPeaksRef.value.sampleCount;
    trendRevision.value++;
  }
}

const trendCapHz = computed(() => {
  const b = liveBoard.value;
  if (b && b.displayTargetHz > 0) return b.displayTargetHz;
  return effectiveDisplayCap(settings.displayRefresh, getDetectedDisplayHz());
});

// ------------------------------------------------------------------ display pipeline attachment
function handlePipelineDraw(event: DisplayDrawEvent<StoredFrame>): void {
  if (isReplayView.value) return;
  const board = liveBoard.value;
  if (!board || board.id !== attachedBoardId) return;
  if (board.viewPaused) return;
  drawFrame = event.frame;
  drawFrameSig = frameSig(event.frame);
  // Paint synchronously inside the pipeline rAF: one canvas paint per displayed frame, no extra rAF hop.
  paintCanvas();
  if (trendMode === 'live' && trendDirty) {
    trendDirty = false;
    trendSampleCount.value = trendPeaksRef.value.sampleCount;
    trendRevision.value++;
  }
  refreshUiThrottled();
}

function syncDisplaySubscription(): void {
  const board = liveBoard.value;
  const id = board?.id ?? null;
  const pipeline = id ? getBoardDisplayPipeline<StoredFrame>(id) : null;
  if (attachedBoardId === id && attachedPipeline === pipeline) return;
  pipelineDrawUnsub?.();
  pipelineDrawUnsub = null;
  attachedBoardId = id;
  attachedPipeline = pipeline;
  drawFrame = null;
  drawFrameSig = '';
  if (pipeline) {
    pipelineDrawUnsub = pipeline.subscribeDraw((event) => handlePipelineDraw(event));
    const last = pipeline.lastDrawnFrame;
    if (last && !isReplayView.value) {
      drawFrame = last;
      drawFrameSig = frameSig(last);
      paintCanvas();
    }
  } else {
    const f = board?.displayFrame ?? board?.latestFrame ?? null;
    if (f && !isReplayView.value) {
      drawFrame = f;
      drawFrameSig = frameSig(f);
      paintCanvas();
    }
  }
  if (inspectorTab.value === 'trend') startTrend();
}

function fallbackFramePoll(): void {
  if (attachedPipeline || isReplayView.value) return;
  const b = liveBoard.value;
  const next = b?.displayFrame ?? b?.latestFrame ?? null;
  const sig = frameSig(next);
  if (sig === drawFrameSig) return;
  drawFrame = next;
  drawFrameSig = sig;
  paintCanvas();
}

// ------------------------------------------------------------------ interactions
function onLockRangeChange(): void {
  if (lockRange.value) {
    refreshUi(true);
    if (stats.value.min !== null && stats.value.max !== null) {
      lockedMin.value = stats.value.min;
      lockedMax.value = stats.value.max;
    }
  } else {
    lockedMin.value = null;
    lockedMax.value = null;
  }
  refreshUi(true);
  requestPaint();
}
function rotateView(): void {
  rotation.value = ((rotation.value + 90) % 360) as 0 | 90 | 180 | 270;
  refreshUi(true);
  requestPaint();
}
function resetView(): void {
  rotation.value = 0;
  mirror.value = false;
  lockRange.value = false;
  lockedMin.value = null;
  lockedMax.value = null;
  colorMode.value = 'log';
  refreshUi(true);
  requestPaint();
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
  refreshUi(true);
  requestPaint();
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

const LABEL_FONT_PX = 10;
const MIN_LABEL_GAP_PX = 11;

function computeGeometry(w: number, h: number, rows: number, cols: number): GeometryCache {
  const key = [w, h, rows, cols, rotation.value].join('|');
  if (geometryCache && geometryCache.key === key) return geometryCache;
  const padL = 30, padT = 24, padR = 8, padB = 8;
  const cell = Math.max(2, Math.floor(Math.min((w - padL - padR) / cols, (h - padT - padB) / rows)));
  const gridW = cell * cols;
  const gridH = cell * rows;
  const ox = padL + Math.max(0, Math.floor((w - padL - padR - gridW) / 2));
  const oy = padT + Math.max(0, Math.floor((h - padT - padB - gridH) / 2));
  const gap = cell >= 8 ? 1 : 0;
  const colBaseStep = cols <= 12 ? 1 : cols <= 16 ? 2 : Math.max(4, Math.ceil(cols / 8));
  const rowBaseStep = rows <= 12 ? 1 : rows <= 16 ? 2 : Math.max(4, Math.ceil(rows / 8));
  const colStep = Math.max(colBaseStep, Math.ceil(MIN_LABEL_GAP_PX / Math.max(1, cell)));
  const rowStep = Math.max(rowBaseStep, Math.ceil(MIN_LABEL_GAP_PX / Math.max(1, cell)));
  const colLabels = axisLabelIndices(cols, colStep, cell, MIN_LABEL_GAP_PX);
  const rowLabels = axisLabelIndices(rows, rowStep, cell, MIN_LABEL_GAP_PX);
  geometryCache = { key, cell, gap, ox, oy, rows, cols, colLabels, rowLabels, colStep, rowStep };
  return geometryCache;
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

// ------------------------------------------------------------------ colour LUT (cached once)
const COLOR_STOPS: Array<[number, [number, number, number]]> = [
  [0, [27, 42, 107]], [0.28, [20, 104, 140]], [0.52, [28, 154, 118]], [0.76, [178, 204, 70]], [1, [250, 224, 62]]
];
function interpolateColor(tv: number): string {
  const v = Math.max(0, Math.min(1, tv));
  let a = COLOR_STOPS[0]!;
  let b = COLOR_STOPS[COLOR_STOPS.length - 1]!;
  for (let i = 0; i < COLOR_STOPS.length - 1; i++) {
    if (v >= COLOR_STOPS[i]![0] && v <= COLOR_STOPS[i + 1]![0]) { a = COLOR_STOPS[i]!; b = COLOR_STOPS[i + 1]!; break; }
  }
  const f = (v - a[0]) / Math.max(1e-9, b[0] - a[0]);
  const r = Math.round(a[1][0] + (b[1][0] - a[1][0]) * f);
  const g = Math.round(a[1][1] + (b[1][1] - a[1][1]) * f);
  const bl = Math.round(a[1][2] + (b[1][2] - a[1][2]) * f);
  return 'rgb(' + r + ',' + g + ',' + bl + ')';
}
const COLOR_LUT: string[] = (() => {
  const lut = new Array<string>(256);
  for (let i = 0; i < 256; i++) lut[i] = interpolateColor(i / 255);
  return lut;
})();
function colorFor(tv: number): string {
  const v = Math.max(0, Math.min(1, tv));
  return COLOR_LUT[Math.round(v * 255)] ?? COLOR_LUT[0]!;
}

function colorForCell(cell: GridCell | null, cellPx: number, ctx: CanvasRenderingContext2D, x: number, y: number, min: number, max: number): void {
  if (!cell) {
    // Unconnected channel: subtle hatch, never treated as a bad point. / 未连接通道：淡斜纹，不当作坏点。
    ctx.fillStyle = 'rgba(120,110,140,0.08)';
    ctx.fillRect(x, y, cellPx, cellPx);
    return;
  }
  if (cell.decoded.quality === 'ok' && cell.decoded.ohms !== null) {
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

const legendMin = computed(() => lockRange.value && lockedMin.value !== null ? lockedMin.value : (stats.value.min ?? 0));
const legendMax = computed(() => lockRange.value && lockedMax.value !== null ? lockedMax.value : (stats.value.max ?? 1));
const legendGradient = computed(() => {
  const stops: string[] = [];
  for (let i = 0; i <= 10; i++) stops.push(colorFor(i / 10) + ' ' + i * 10 + '%');
  return 'linear-gradient(to top, ' + stops.join(', ') + ')';
});

// ------------------------------------------------------------------ canvas drawing
function paintCanvas(): void {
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
  const ctx2d = canvas.getContext('2d');
  if (!ctx2d) return;
  ctx2d.setTransform(dpr, 0, 0, dpr, 0, 0);
  // Read the workbench preview theme directly (not the committed root), so canvas colours follow a preview
  // and are updated synchronously before the View Transition captures its new snapshot.
  const drawTheme = getTheme(activeWorkbenchThemeId.value);
  const panel = drawTheme.colors.panel;
  const textColor = drawTheme.colors.weak;
  const borderColor = drawTheme.colors.border;
  const accent = drawTheme.colors.accent;
  ctx2d.clearRect(0, 0, w, h);
  ctx2d.fillStyle = panel;
  ctx2d.fillRect(0, 0, w, h);

  const drawCtx = currentDrawContext();
  const dims = displayDims(drawCtx.gridRows, drawCtx.gridCols);
  const rows = dims.rows;
  const cols = dims.cols;
  if (rows <= 0 || cols <= 0) return;
  const geo = computeGeometry(w, h, rows, cols);
  const cell = geo.cell;
  const gap = geo.gap;
  const ox = geo.ox;
  const oy = geo.oy;
  layout = { cell, gap, ox, oy, dispRows: rows, dispCols: cols, gridRows: drawCtx.gridRows, gridCols: drawCtx.gridCols };
  const displayFrame = currentFrameForDisplay();
  const { cells, stats: paintStats } = buildCells(displayFrame, drawCtx);
  const min = lockRange.value && lockedMin.value !== null ? lockedMin.value : (paintStats.min ?? 0);
  const max = lockRange.value && lockedMax.value !== null ? lockedMax.value : (paintStats.max ?? 1);

  // Background cells and values / 背景单元与数值
  for (let dr = 0; dr < rows; dr++) {
    for (let dc = 0; dc < cols; dc++) {
      const inv = inverseRC(dr, dc, drawCtx.gridRows, drawCtx.gridCols);
      const idx = inv.r * drawCtx.gridCols + inv.c;
      const cellData = cells[idx] ?? null;
      colorForCell(cellData, cell - gap, ctx2d, ox + dc * cell, oy + dr * cell, min, max);
    }
  }
  // Subtle grid lines / 细网格线
  ctx2d.strokeStyle = panel;
  ctx2d.lineWidth = gap;
  const gridW = cell * cols;
  const gridH = cell * rows;
  for (let dr = 0; dr <= rows; dr++) {
    ctx2d.beginPath();
    ctx2d.moveTo(ox, oy + dr * cell);
    ctx2d.lineTo(ox + gridW, oy + dr * cell);
    ctx2d.stroke();
  }
  for (let dc = 0; dc <= cols; dc++) {
    ctx2d.beginPath();
    ctx2d.moveTo(ox + dc * cell, oy);
    ctx2d.lineTo(ox + dc * cell, oy + gridH);
    ctx2d.stroke();
  }
  // Outer border / 外框
  ctx2d.strokeStyle = borderColor;
  ctx2d.lineWidth = 1;
  ctx2d.strokeRect(ox + 0.5, oy + 0.5, gridW - 1, gridH - 1);

  // Axis labels: density adapts to cell size so 10px digits never stack on top of each other
  // in a short 520×360 canvas. First and last index stay labelled without overlapping.
  ctx2d.fillStyle = textColor;
  ctx2d.font = LABEL_FONT_PX + 'px "Inter Variable", "Microsoft YaHei UI", sans-serif';
  ctx2d.textAlign = 'center';
  ctx2d.textBaseline = 'middle';
  for (const dc of geo.colLabels) ctx2d.fillText(String(dc + 1), ox + dc * cell + cell / 2, oy - 11);
  ctx2d.textAlign = 'right';
  for (const dr of geo.rowLabels) ctx2d.fillText(String(dr + 1), ox - 6, oy + dr * cell + cell / 2 + 1);
  publishHeatmapDebug({
    canvasWidth: w,
    canvasHeight: h,
    cellPx: cell,
    gapPx: gap,
    originX: ox,
    originY: oy,
    dispRows: rows,
    dispCols: cols,
    labelFontPx: LABEL_FONT_PX,
    minLabelGapPx: MIN_LABEL_GAP_PX,
    colStep: geo.colStep,
    rowStep: geo.rowStep,
    colLabels: geo.colLabels.map((i) => i + 1),
    rowLabels: geo.rowLabels.map((i) => i + 1),
    colMinGapPx: minAdjacentGap(geo.colLabels, cell),
    rowMinGapPx: minAdjacentGap(geo.rowLabels, cell)
  });

  // Selected cell / 选中单元
  const selBoardCell = isReplayView.value ? { row: replaySel.row, col: replaySel.col } : { row: liveBoard.value?.selectedRow ?? 0, col: liveBoard.value?.selectedCol ?? 0 };
  let sg: { row: number; col: number } | null = null;
  if (drawCtx.sensorMode && drawCtx.mapping) {
    const sr = drawCtx.mapping.rowToSensor[selBoardCell.row];
    const sc = drawCtx.mapping.colToSensor[selBoardCell.col];
    if (sr !== null && sr !== undefined && sc !== null && sc !== undefined) sg = { row: sr - 1, col: sc - 1 };
  } else {
    sg = selBoardCell;
  }
  if (sg) {
    const disp = forwardRC(sg.row, sg.col, drawCtx.gridRows, drawCtx.gridCols);
    if (disp.dr >= 0 && disp.dr < rows && disp.dc >= 0 && disp.dc < cols) {
      const x = ox + disp.dc * cell;
      const y = oy + disp.dr * cell;
      ctx2d.strokeStyle = panel;
      ctx2d.lineWidth = Math.max(2, cell * 0.12);
      ctx2d.strokeRect(x + 1, y + 1, cell - 2, cell - 2);
      ctx2d.strokeStyle = accent;
      ctx2d.lineWidth = Math.max(1.5, cell * 0.075);
      ctx2d.strokeRect(x + 1, y + 1, cell - 2, cell - 2);
    }
  }
}

function requestPaint(): void {
  paintRequested = true;
  if (raf) return;
  raf = requestAnimationFrame(() => {
    raf = 0;
    if (!paintRequested) return;
    paintRequested = false;
    paintCanvas();
  });
}

// Keep the old helper name used by template buttons. / 保留模板按钮调用的旧辅助名。
function scheduleDraw(): void {
  requestPaint();
}

// ------------------------------------------------------------------ hit testing / hover
function cellForBoardRC(br: number, bc: number): GridCell | null {
  const f = currentFrameForDisplay();
  if (!f) return null;
  const ctx = currentDrawContext();
  const flat = br * ctx.boardCols + bc;
  if (flat < 0 || flat >= f.codes.length) return null;
  const rawCode = f.codes[flat]!;
  const decoded = decodeResistance(rawCode);
  if (ctx.sensorMode && ctx.mapping) {
    const srT = ctx.mapping.rowToSensor[br];
    const scT = ctx.mapping.colToSensor[bc];
    const sr = srT === null || srT === undefined ? null : srT;
    const sc = scT === null || scT === undefined ? null : scT;
    return { gridRow: sr !== null ? sr - 1 : 0, gridCol: sc !== null ? sc - 1 : 0, br, bc, sr, sc, rawCode, decoded };
  }
  return { gridRow: br, gridCol: bc, br, bc, sr: null, sc: null, rawCode, decoded };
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
  const inv = inverseRC(dr, dc, layout.gridRows, layout.gridCols);
  // In sensor coordinates, inverseRC yields unrotated SENSOR grid indices; convert them back to board
  // row/col through the active mapping before reading the board-order frame codes. (Board mode uses the
  // grid indices directly.) / 传感器坐标下 inverseRC 得到的是未旋转的样片网格行列，须经当前映射反查板端行列；
  // 板端坐标模式直接使用网格行列。
  const ctx = currentDrawContext();
  if (ctx.sensorMode && ctx.mapping) {
    const invR = inverseMap(ctx.mapping.rowToSensor);
    const invC = inverseMap(ctx.mapping.colToSensor);
    const br = invR[inv.r];
    const bc = invC[inv.c];
    if (br === undefined || bc === undefined) return null;
    return { dr, dc, cell: cellForBoardRC(br, bc), inv: { r: br, c: bc } };
  }
  return { dr, dc, cell: cellForBoardRC(inv.r, inv.c), inv };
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
  const c = hit.cell;
  const ctxNow = currentDrawContext();
  if (!c) {
    hover.title = t('wiring.unconnected');
    hover.lines = [t('heatmap.qualityMissing')];
  } else if (c.decoded.ohms === null) {
    hover.title = 'R' + (c.br + 1) + '/C' + (c.bc + 1) + ' · code ' + c.rawCode;
    hover.lines = [t(qualityKey(c.decoded.quality)), c.decoded.reason || t('heatmap.noData')];
  } else {
    hover.title = (ctxNow.sensorMode ? 'R' + (c.sr ?? 0) + '/C' + (c.sc ?? 0) + ' ← ' : '') + 'R' + (c.br + 1) + '/C' + (c.bc + 1);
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
    const cellsNow = gridCells.value;
    if (cellsNow.length > 0) {
      const first = cellsNow.find((c) => c !== null);
      if (first) updateSelection(first.br, first.bc);
    }
    return;
  }
  const dims = displayDims(gridRows.value, gridCols.value);
  const disp = forwardRC(sg.row, sg.col, gridRows.value, gridCols.value);
  let dr = disp.dr;
  let dc = disp.dc;
  if (event.key === 'ArrowLeft') dc--;
  if (event.key === 'ArrowRight') dc++;
  if (event.key === 'ArrowUp') dr--;
  if (event.key === 'ArrowDown') dr++;
  if (dr < 0 || dr >= dims.rows || dc < 0 || dc >= dims.cols) return;
  const inv = inverseRC(dr, dc, gridRows.value, gridCols.value);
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

// ------------------------------------------------------------------ watchers
watch(activeWorkbenchThemeId, () => paintCanvas(), { flush: 'sync' });
watch(
  () => [colorMode.value, lockRange.value, lockedMin.value, lockedMax.value, rotation.value, mirror.value, viewMode.value, gridRows.value, gridCols.value],
  () => { requestPaint(); refreshUi(true); }
);
watch(
  () => [liveBoard.value?.selectedRow, liveBoard.value?.selectedCol, replaySel.row, replaySel.col],
  () => { requestPaint(); refreshUiThrottled(); }
);
watch(
  () => [liveBoard.value?.binding, liveBoard.value?.info?.key, liveBoard.value?.info?.boot, replay.meta?.mapping, replay.meta?.id],
  () => { refreshUi(true); requestPaint(); }
);
watch(
  () => [replay.meta?.id, replay.active, replay.index, currentReplayFrame.value ? frameSig(currentReplayFrame.value) : 'none'],
  () => {
    if (isReplayView.value) {
      const f = currentReplayFrame.value;
      drawFrame = f;
      drawFrameSig = frameSig(f);
      paintCanvas();
      refreshUi(true);
      if (inspectorTab.value === 'trend') {
        if (trendMode !== 'replay') startTrend();
        else { rebuildReplayTrend(); trendSampleCount.value = trendPeaksRef.value.sampleCount; trendRevision.value++; }
      }
    } else {
      drawFrame = null;
      drawFrameSig = '';
      syncDisplaySubscription();
      paintCanvas();
      refreshUi(true);
      if (inspectorTab.value === 'trend') startTrend();
    }
  },
  { immediate: true }
);
watch(
  () => [replay.meta?.id, replay.active],
  () => {
    if (isReplayView.value) {
      replayViewMode.value = mapping.value ? 'sensor' : 'board';
      ensureReplaySelection();
      inspectorTab.value = 'point';
      requestPaint();
    }
  },
  { immediate: true }
);
watch(
  () => liveBoard.value?.id,
  () => {
    inspectorTab.value = 'point';
    syncDisplaySubscription();
    drawFrame = null;
    drawFrameSig = '';
    refreshUi(true);
    requestPaint();
  }
);
watch(
  () => [liveBoard.value?.session?.sid ?? null, liveBoard.value?.lastSession?.sid ?? null],
  () => { if (trendMode === 'live' && inspectorTab.value === 'trend') startTrend(); }
);
watch(
  () => [liveBoard.value?.selectedRow, liveBoard.value?.selectedCol, replaySel.row, replaySel.col, liveBoard.value?.id, replay.meta?.id, isReplayView.value],
  () => { if (inspectorTab.value === 'trend') startTrend(); }
);
watch(inspectorTab, (tab) => { if (tab === 'trend') startTrend(); else stopTrend(); });
watch(showInspector, () => { setTimeout(() => requestPaint(), 50); });
watch(
  () => liveBoard.value?.viewPaused,
  () => { if (inspectorTab.value === 'trend' && liveBoard.value && !liveBoard.value.viewPaused) refreshUi(true); }
);

onMounted(() => {
  syncDisplaySubscription();
  refreshUi(true);
  paintCanvas();
  if (boxRef.value && typeof ResizeObserver !== 'undefined') {
    canvasObserver = new ResizeObserver(() => requestPaint());
    canvasObserver.observe(boxRef.value);
  }
  ensureReplaySelection();
  if (inspectorTab.value === 'trend') startTrend();
  uiTimer = setInterval(() => {
    syncDisplaySubscription();
    fallbackFramePoll();
    ingestTrendFallback();
    refreshUi();
  }, 100);
});
onBeforeUnmount(() => {
  canvasObserver?.disconnect();
  canvasObserver = null;
  if (raf) cancelAnimationFrame(raf);
  if (uiTimer !== null) { clearInterval(uiTimer); uiTimer = null; }
  pipelineDrawUnsub?.();
  pipelineDrawUnsub = null;
  stopTrendSubscription();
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
