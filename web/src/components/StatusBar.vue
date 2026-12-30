<template>
  <footer class="statusbar no-select" role="contentinfo" data-testid="statusbar">
    <div class="status-left">
      <span class="status-source" :class="source.kind" :data-source-kind="source.kind" data-testid="status-source">
        <AppIcon :name="source.icon" :size="13" />
        {{ source.label }}
      </span>
      <span class="status-item ellipsis" :title="targetTitle">{{ targetLabel }}</span>
      <span class="status-sep"></span>
      <span class="status-item" data-testid="status-state" :data-board-state="board ? board.state : ''" :data-replay="isReplay ? '1' : '0'">{{ stateLabel }}</span>
      <span v-if="elapsedText" class="status-item mono hide-sm" data-testid="status-elapsed">{{ elapsedText }}</span>
      <span v-if="recordingText" class="status-item rec mono" data-testid="status-recording">
        <span class="rec-dot"></span>{{ recordingText }}
      </span>
      <span v-if="dropped > 0" class="status-item warn mono" data-testid="status-dropped">
        <AppIcon name="warning" :size="12" /> {{ t('status.dropped', { n: dropped }) }}
      </span>
    </div>
    <div class="status-right">
      <span v-if="modeRateText" class="status-item mono hide-md">{{ modeRateText }}</span>
      <span v-if="drawFpsText" class="status-item mono hide-md">{{ drawFpsText }}</span>
      <span v-if="tempText" class="status-item mono hide-sm" :title="t('health.temp')">{{ tempText }}</span>
      <span class="status-item mono hide-sm">{{ protocolText }}</span>
      <span v-if="firmwareText" class="status-item mono hide-md">{{ firmwareText }}</span>
      <span class="status-item mono">{{ webText }}</span>
      <button type="button" class="status-btn" :title="t('menu.device.health')" :aria-label="t('menu.device.health')" data-testid="status-health" @click="openHealth">
        <AppIcon name="temp" :size="13" />
      </button>
    </div>
  </footer>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';
import { APP_VERSION, healthBoardId, healthOpen, PROTOCOL_VERSION } from '../app/ui';
import {
  activeBoard, clockTick, fetchHealthStatus, findRecordingMeta, replay, targetMode
} from '../app/workbench';
import { formatDuration, formatMhz } from '../core/util/format';

const board = computed(() => activeBoard.value);
const isReplay = computed(() => targetMode.value === 'replay' && replay.active);
const replayMeta = computed(() => isReplay.value ? replay.meta : null);

const source = computed(() => {
  if (isReplay.value) {
    return replay.demo
      ? { label: t('top.readonly'), kind: 'replay', icon: 'lock' }
      : { label: t('top.replay'), kind: 'replay', icon: 'history' };
  }
  const b = board.value;
  if (!b) return { label: t('top.offline'), kind: 'offline', icon: 'circle' };
  if (b.sourceKind === 'sim') return { label: t('common.simulated'), kind: 'sim', icon: 'wave' };
  return { label: t('common.real'), kind: 'serial', icon: 'usb' };
});

const targetLabel = computed(() => {
  if (isReplay.value && replayMeta.value) return replayMeta.value.name;
  return board.value?.label ?? t('status.noBoard');
});
const targetTitle = computed(() => targetLabel.value);

const stateLabel = computed(() => {
  if (isReplay.value) return replay.playing ? t('timeline.play') : t('timeline.replay');
  const b = board.value;
  if (!b) return t('status.offline');
  if (b.viewPaused && (b.state === 'acquiring' || b.state === 'single')) return t('status.paused');
  switch (b.state) {
    case 'acquiring': return t('status.acquiring');
    case 'single': return t('timeline.step');
    case 'idle': return t('status.idle');
    case 'starting': return t('sidebar.connecting');
    case 'stopping': return t('controls.stopBoard');
    case 'handshaking': return t('sidebar.connecting');
    case 'session_lost': return t('status.sessionLost');
    case 'rejected': return t('common.readOnly');
    case 'error': return t('error.title');
    default: return t('status.offline');
  }
});

const elapsedText = computed(() => {
  void board.value?.viewEpoch;
  void clockTick.value;
  if (isReplay.value) return '';
  const b = board.value;
  const s = b?.session;
  if (!b || !s) return '';
  if (b.state !== 'acquiring' && b.state !== 'single') return '';
  return t('status.elapsed', { t: formatDuration(Math.max(0, (performance.now() - s.startedMonoMs) / 1000)) });
});

const recordingText = computed(() => {
  void clockTick.value;
  if (isReplay.value) return '';
  const recId = board.value?.activeRecordingId;
  if (!recId) return '';
  const meta = findRecordingMeta(recId);
  if (!meta) return '';
  const dur = Math.max(0, (clockTick.value - Date.parse(meta.createdAt)) / 1000);
  return t('status.recTimer', { t: formatDuration(dur), n: meta.frameCount });
});

const dropped = computed(() => {
  void board.value?.viewEpoch;
  if (isReplay.value) return 0;
  return board.value?.droppedFrames ?? 0;
});

const modeRateText = computed(() => {
  if (isReplay.value) {
    const s = replayMeta.value?.session;
    return s ? 'P2 · ' + replayMeta.value?.session.direction + ' · ' + formatMhz(s.requestedMhz) + ' Hz' : '';
  }
  const b = board.value;
  if (!b || !b.info) return '';
  const s = b.session ?? b.lastSession;
  const mode = b.mode === 1 ? 'B' : b.mode === 2 ? 'P2' : b.mode === 3 ? 'F' : '—';
  const dir = b.direction === 2 ? 'REV' : 'FWD';
  if (!s || (b.state !== 'acquiring' && b.state !== 'single')) return mode + ' · ' + dir;
  const req = formatMhz(s.requestedMhz);
  const ack = formatMhz(s.ackMhz);
  const actual = b.effectiveFps > 0 ? b.effectiveFps.toFixed(1) : '—';
  return mode + ' · ' + dir + ' · ' + t('status.requested', { v: req }) + ' · ' + t('status.ack', { v: ack }) + ' · ' + t('status.effective', { v: actual });
});

const drawFpsText = computed(() => {
  if (isReplay.value) return '';
  const b = board.value;
  if (!b || (b.state !== 'acquiring' && b.state !== 'single')) return '';
  return t('status.drawFps', { n: Math.round(b.drawFps || 0) });
});

const tempText = computed(() => {
  if (isReplay.value) return t('status.tempNone');
  const b = board.value;
  if (!b || !b.info) return '';
  if (b.info.tempSources.length === 0) return t('status.tempNone');
  const mcu = b.temps.find((x) => x.kind === 1 && x.status === 0);
  if (mcu && mcu.centiC !== null) return t('status.temp', { v: (mcu.centiC / 100).toFixed(1) + ' °C' });
  const any = b.temps[0];
  if (any && any.centiC !== null && any.status === 0) return t('status.temp', { v: (any.centiC / 100).toFixed(1) + ' °C' });
  return t('status.tempNone');
});

const protocolText = computed(() => {
  if (isReplay.value) return t('status.protocol', { v: PROTOCOL_VERSION });
  const info = board.value?.info;
  return t('status.protocol', { v: info ? '1.' + info.minor : PROTOCOL_VERSION });
});

const firmwareText = computed(() => {
  if (isReplay.value) return replayMeta.value?.board.firmwareVersion ? t('status.fwVersion', { v: replayMeta.value.board.firmwareVersion }) : '';
  const info = board.value?.info;
  if (!info) return '';
  return info.firmwareVersion ? t('status.fwVersion', { v: info.firmwareVersion }) : t('status.fwUnknown');
});

const webText = computed(() => t('status.webVersion', { v: APP_VERSION }));

function openHealth(): void {
  const b = board.value;
  healthBoardId.value = b?.id ?? null;
  healthOpen.value = true;
  if (b) void fetchHealthStatus(b.id);
}
</script>

<style scoped>
.statusbar {
  height: var(--status-h);
  min-height: var(--status-h);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 0 9px;
  background: var(--status);
  color: var(--on-status);
  font-size: var(--fs-xs);
  line-height: 1;
  overflow: hidden;
  z-index: 30;
}
.status-left, .status-right {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
  overflow: hidden;
  white-space: nowrap;
}
.status-right { flex: 0 0 auto; }
.status-source {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 6px;
  border-radius: 4px;
  background: color-mix(in srgb, var(--on-status) 16%, transparent);
  font-weight: 600;
  flex: 0 0 auto;
}
.status-source.sim { background: color-mix(in srgb, var(--selected) 86%, var(--status)); color: var(--text); }
.status-source.serial { background: color-mix(in srgb, var(--accent) 30%, var(--status)); }
.status-source.replay { background: color-mix(in srgb, var(--warn) 40%, var(--status)); color: var(--on-status); }
.status-item {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
}
.status-item.warn { color: color-mix(in srgb, var(--warn) 70%, #fff); font-weight: 700; }
.status-sep {
  width: 1px;
  height: 12px;
  background: color-mix(in srgb, var(--on-status) 28%, transparent);
  flex: 0 0 auto;
}
.status-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 20px;
  border-radius: 4px;
  border: 1px solid transparent;
  background: transparent;
  color: inherit;
  padding: 0;
}
.status-btn:hover { background: color-mix(in srgb, var(--on-status) 18%, transparent); }
.rec { font-weight: 600; }
.rec-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: #ff8b8b;
  animation: pulse 1.3s infinite;
}
@media (max-width: 900px) { .hide-md { display: none; } }
@media (max-width: 640px) { .hide-sm { display: none; } .status-right { gap: 4px; } .status-left { gap: 5px; } }
</style>
