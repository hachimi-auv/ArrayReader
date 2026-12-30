<template>
  <BaseModal :open="healthOpen" :title="t('health.title')" size="wide" testid="health-dialog" @close="healthOpen = false">
    <div class="row between gap-8 wrap mb-10">
      <p class="muted small grow">{{ t('health.subtitle') }}</p>
      <select v-if="boards.length > 1" class="select small health-board-select" :value="healthBoardId ?? ''" :aria-label="t('wiring.targetBoard')" data-testid="health-board-select" @change="onBoardSelect">
        <option v-for="b in boards" :key="b.id" :value="b.id">{{ b.label }}</option>
      </select>
      <button type="button" class="btn small" :disabled="!board || refreshing" data-testid="health-refresh" @click="refresh">
        <AppIcon name="refresh" :size="13" /> {{ refreshing ? t('health.fetching') : t('health.refresh') }}
      </button>
    </div>

    <div v-if="!board" class="empty-state"><AppIcon name="help" :size="30" /><span>{{ t('health.noBoard') }}</span></div>
    <template v-else>
      <div class="row gap-6 wrap mb-10">
        <strong>{{ board.label }}</strong>
        <span class="badge" :class="board.sourceKind === 'sim' ? 'sim' : 'real'">{{ board.sourceKind === 'sim' ? t('common.simulated') : t('common.real') }}</span>
        <span v-if="board.info" class="badge mono">{{ board.info.uidShort }}</span>
        <span v-if="board.info && board.info.rows" class="badge mono">{{ board.info.rows }}×{{ board.info.cols }}</span>
      </div>

      <section class="health-section">
        <div class="section-title">{{ t('health.identity') }}</div>
        <div class="info-grid">
          <div class="info-item"><span class="muted xs">{{ t('health.model') }}</span><strong>{{ board.baseName }} (model {{ board.info ? board.info.model : '—' }})</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.uid') }}</span><strong class="mono">{{ board.info ? board.info.uidShort : t('health.notAvailable') }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.boot') }}</span><strong class="mono">{{ board.info ? board.info.boot : '—' }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.role') }}</span><strong>{{ board.role }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.fw') }}</span><strong>{{ board.info ? (board.info.firmwareVersion || t('health.fwUnknown')) : '—' }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.hw') }}</span><strong>{{ board.info ? (board.info.hardwareVersion || t('health.fwUnknown')) : '—' }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.mode') }}</span><strong>{{ board.mode }} · {{ board.direction }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.direction') }}</span><strong>{{ board.info ? (board.info.minor ? 'V1.' + board.info.minor : 'V1') : '—' }} · map {{ board.info ? board.info.mapId : '—' }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.ackMhz') }}</span><strong class="mono">{{ board.session ? formatMhz(board.session.ackMhz) + ' Hz' : '—' }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.stop') }}</span><strong class="mono">{{ board.lastSession?.endReason || board.lastError?.code || '—' }}</strong></div>
        </div>
        <div v-if="board.lastError" class="callout warn small mt-8"><AppIcon name="warning" :size="14" /><span class="grow">{{ board.lastError.code }} · {{ board.lastError.detail || board.lastError.key }}</span></div>
      </section>

      <section class="health-section">
        <div class="section-title">{{ t('health.temp') }}</div>
        <div v-if="board.temps.length === 0" class="muted small">{{ t('health.tempNone') }}</div>
        <div v-else class="table-wrap">
          <table class="data">
            <thead>
              <tr>
                <th>{{ t('health.tempSources') }}</th>
                <th>{{ t('health.status') }}</th>
                <th class="num">{{ t('health.value') }}</th>
                <th class="num">{{ t('health.sampleTime') }}</th>
                <th class="num">{{ t('health.age') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="temp in board.temps" :key="temp.sourceId">
                <td>
                  <span>{{ t(('health.sourceKind.' + temp.kind) as MessageKey, {}) }}</span>
                  <span class="muted xs"> · #{{ temp.sourceId }} / {{ temp.periodMs }} ms</span>
                  <span v-if="temp.simulated || board.sourceKind === 'sim'" class="badge sim">{{ t('health.simulated') }}</span>
                </td>
                <td>{{ t(('health.status.' + temp.status) as MessageKey, {}) }}</td>
                <td class="num mono">{{ temp.centiC !== null && temp.status === 0 ? (temp.centiC / 100).toFixed(2) + ' °C' : '—' }}</td>
                <td class="num mono">{{ temp.sampleUs !== null ? temp.sampleUs + ' µs' : '—' }}</td>
                <td class="num mono">{{ temp.sampleAgeUs !== null ? (temp.sampleAgeUs / 1000).toFixed(1) + ' ms' : '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="muted xs mt-4">{{ t('health.tempSensorNotEquipped') }} · {{ t('common.unknown') }}</div>
      </section>

      <section class="health-section">
        <div class="section-title">{{ t('health.protocol') }} · {{ t('health.counters') }}</div>
        <div class="info-grid">
          <div class="info-item"><span class="muted xs">{{ t('health.rx') }}</span><strong class="mono">{{ board.framesReceived }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.drops') }}</span><strong class="mono">{{ board.droppedFrames }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.badCrc') }}</span><strong class="mono">{{ board.badCrc }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.badHeader') }}</span><strong class="mono">{{ board.badHeader }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.requests') }}</span><strong class="mono">{{ board.lateDuplicates }} / {{ board.invalidFrames }}</strong></div>
          <div class="info-item"><span class="muted xs">{{ t('health.acqStart') }}</span><strong class="mono">{{ board.session ? board.session.sid : '—' }}</strong></div>
          <template v-if="status">
            <div class="info-item"><span class="muted xs">acquired / sent</span><strong class="mono">{{ status.acquired }} / {{ status.sent }}</strong></div>
            <div class="info-item"><span class="muted xs">dropTx / invalidFrame</span><strong class="mono">{{ status.dropTx }} / {{ status.invalidFrame }}</strong></div>
            <div class="info-item"><span class="muted xs">adcOverrun / rxCrcError</span><strong class="mono">{{ status.adcOverrun }} / {{ status.rxCrcError }}</strong></div>
            <div class="info-item"><span class="muted xs">actualMhz</span><strong class="mono">{{ formatMhz(status.actualMhz) }} Hz</strong></div>
          </template>
        </div>
        <div class="muted xs mt-8">{{ t('health.status') }}: {{ status ? ('state ' + status.state + ' · owner ' + status.owner + ' · fault ' + status.fault) : t('health.notAvailable') }}</div>
      </section>
    </template>

    <template #footer>
      <button type="button" class="btn primary" data-testid="health-close" @click="healthOpen = false">{{ t('health.close') }}</button>
    </template>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import AppIcon from './AppIcon.vue';
import BaseModal from './BaseModal.vue';
import { t, type MessageKey } from '../i18n';
import { formatMhz } from '../core/protocol';
import { activeBoard, boards, fetchHealthStatus, findBoard } from '../app/workbench';
import { healthBoardId, healthOpen } from '../app/ui';

const refreshing = ref(false);
const board = computed(() => findBoard(healthBoardId.value) ?? activeBoard.value ?? null);
const status = computed(() => board.value?.statusSnapshot ?? null);

async function refresh(): Promise<void> {
  if (!board.value || refreshing.value) return;
  refreshing.value = true;
  try {
    await fetchHealthStatus(board.value.id);
  } finally {
    refreshing.value = false;
  }
}
function onBoardSelect(event: Event): void {
  healthBoardId.value = (event.target as HTMLSelectElement).value;
  void refresh();
}
watch(
  healthOpen,
  (open) => {
    if (!open) return;
    if (!healthBoardId.value || !findBoard(healthBoardId.value)) healthBoardId.value = activeBoard.value?.id ?? boards[0]?.id ?? null;
    void refresh();
  }
);
</script>

<style scoped>
.health-board-select { width: auto; min-width: 150px; max-width: 260px; }
.health-section { border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); padding: 11px 12px; margin-top: 10px; }
.info-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 9px 14px; }
.info-item { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.info-item strong { font-weight: 580; overflow-wrap: anywhere; }
</style>
