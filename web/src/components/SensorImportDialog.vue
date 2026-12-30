<template>
  <BaseModal :open="sensorImportPreview.open" :title="t('sensors.importTitle')" size="wide" testid="sensor-import-dialog" :persistent="sensorImportPreview.busy" @close="closeSensorImportPreview">
    <div v-if="preview" data-testid="sensor-import-preview">
      <div class="muted xs mb-8">{{ sensorImportPreview.fileName }}</div>
      <div class="info-grid">
        <div class="info-item"><span class="muted xs">{{ t('sensors.editorName') }}</span><strong>{{ preview.parsed.device.name }}</strong></div>
        <div class="info-item"><span class="muted xs">{{ t('sensors.shortCode') }}</span><strong class="mono">{{ preview.parsed.device.short_code || '—' }}</strong></div>
        <div class="info-item"><span class="muted xs">{{ t('sensors.model') }}</span><strong>{{ preview.parsed.device.model || '—' }}</strong></div>
        <div class="info-item"><span class="muted xs">{{ t('sensors.batch') }}</span><strong>{{ preview.parsed.device.batch || '—' }}</strong></div>
        <div class="info-item"><span class="muted xs">{{ t('common.rows') }} × {{ t('common.cols') }}</span><strong>{{ preview.parsed.device.array_rows || '—' }} × {{ preview.parsed.device.array_cols || '—' }}</strong></div>
        <div class="info-item"><span class="muted xs">{{ t('sensors.revisions') }}</span><strong>{{ preview.parsed.device.revisions.length }}</strong></div>
        <div class="info-item"><span class="muted xs">{{ t('sensors.combos') }}</span><strong>{{ preview.parsed.device.combos.length }}</strong></div>
        <div class="info-item"><span class="muted xs">{{ t('sensors.lineResistance') }}</span><strong>{{ preview.parsed.device.line_resistances ? t('sensors.lineResistanceCount', { n: preview.parsed.device.line_resistances.rows.length + preview.parsed.device.line_resistances.cols.length }) : t('sensors.noLine') }}</strong></div>
        <div class="info-item"><span class="muted xs">{{ t('sensors.digest') }}</span><strong class="xs" :class="preview.digestOk ? 'ok-text' : 'err-text'" data-testid="sensor-import-digest">{{ preview.digestOk ? t('sensors.digestOk') : t('sensors.digestBad', { expected: 'points_digest', actual: 'mismatch' }) }}</strong></div>
        <div class="info-item"><span class="muted xs">schema</span><strong class="mono xs">{{ preview.parsed.source_kind }}</strong></div>
      </div>
      <div class="callout info small mt-12"><AppIcon name="info" :size="14" /><span class="grow">{{ t('sensors.importPreviewNote') }}</span></div>
      <div v-if="preview.conflict" class="callout warn small mt-8" data-testid="sensor-import-conflict">
        <AppIcon name="warning" :size="15" />
        <span class="grow">{{ t('sensors.importConflict', { name: preview.conflict.device.name }) }}</span>
      </div>
      <div v-if="sensorImportPreview.error" class="callout danger small mt-8"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ sensorImportPreview.error }}</span></div>
    </div>
    <template #footer>
      <button type="button" class="btn" :disabled="sensorImportPreview.busy" data-testid="sensor-import-cancel" @click="closeSensorImportPreview">{{ t('sensors.importCancel') }}</button>
      <template v-if="preview && preview.conflict">
        <button type="button" class="btn" :disabled="sensorImportPreview.busy" data-testid="sensor-import-keep" @click="keepExisting">{{ t('sensors.importKeep') }}</button>
        <button type="button" class="btn primary" :disabled="sensorImportPreview.busy" data-testid="sensor-import-new" @click="importNew"><AppIcon name="plus" :size="14" /> {{ t('sensors.importAsNew') }}</button>
      </template>
      <button v-else type="button" class="btn primary" :disabled="sensorImportPreview.busy || !preview || !preview.digestOk" data-testid="sensor-import-confirm" @click="confirmImport">
        <AppIcon name="check" :size="14" /> {{ t('sensors.importConfirm') }}
      </button>
    </template>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import AppIcon from './AppIcon.vue';
import BaseModal from './BaseModal.vue';
import { t } from '../i18n';
import { closeSensorImportPreview, confirmSensorImport, sensorImportPreview } from '../app/workbench';

const preview = computed(() => sensorImportPreview.preview);

async function keepExisting(): Promise<void> {
  await confirmSensorImport('keep');
}
async function importNew(): Promise<void> {
  await confirmSensorImport('new');
}
async function confirmImport(): Promise<void> {
  if (!preview.value || !preview.value.digestOk) return;
  await confirmSensorImport('new');
}
</script>

<style scoped>
.info-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px 16px; }
.info-item { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.info-item strong { font-weight: 580; overflow-wrap: anywhere; }
.ok-text { color: var(--ok); }
.err-text { color: var(--error); }
</style>
