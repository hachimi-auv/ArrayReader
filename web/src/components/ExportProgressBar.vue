<template>
  <Transition name="export-bar">
    <div v-if="exportTask.active" class="export-progress no-select" role="status" aria-live="polite" data-testid="export-progress">
      <div class="row between gap-8">
        <div class="row gap-6 ellipsis">
          <AppIcon name="export" :size="15" />
          <strong>{{ t('csv.progress') }}</strong>
          <span class="mono">{{ progressLabel }}</span>
          <span v-if="exportTask.currentFile" class="muted ellipsis">{{ exportTask.currentFile }}</span>
        </div>
        <div class="row gap-6">
          <span v-if="exportTask.bytesEstimated" class="muted xs">{{ formatBytes(exportTask.bytesWritten) }} / {{ formatBytes(exportTask.bytesEstimated) }}</span>
          <span v-else class="muted xs">{{ formatBytes(exportTask.bytesWritten) }}</span>
          <button type="button" class="btn small" data-testid="export-cancel" @click="cancelExportTask">{{ t('csv.cancel') }}</button>
        </div>
      </div>
      <div class="progress-track">
        <div class="progress-fill" :class="{ indeterminate: indeterminate }" :style="{ width: percent + '%' }"></div>
      </div>
      <div class="row between xs muted mt-4">
        <span>{{ exportTask.message || t('csv.progressPreparing') }}</span>
        <span>{{ t('csv.progressBytes', { size: formatBytes(exportTask.bytesWritten) }) }} · {{ t('csv.writeTime') }} {{ formatDuration(exportTask.elapsedMs / 1000) }}</span>
      </div>
    </div>
  </Transition>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';
import { cancelExportTask, exportTask } from '../app/workbench';
import { formatBytes, formatDuration } from '../core/util/format';

const indeterminate = computed(() => exportTask.framesTotal <= 0 || exportTask.phase === 'planning');
const percent = computed(() => {
  if (indeterminate.value) return 30;
  return Math.max(0, Math.min(100, (exportTask.framesDone / exportTask.framesTotal) * 100));
});
const progressLabel = computed(() => {
  if (indeterminate.value) return exportTask.volumesEstimate ? t('csv.progressUnknown') : t('csv.progressPreparing');
  return t('csv.progressFrames', { done: exportTask.framesDone, total: exportTask.framesTotal }) + (exportTask.volumesEstimate ? ' · ' + t('csv.progressVolume', { i: Math.max(1, exportTask.currentVolume), n: exportTask.volumesEstimate }) : '');
});
</script>

<style scoped>
.export-progress {
  flex: 0 0 auto;
  padding: 7px 12px 6px;
  background: var(--panel-tint);
  border-top: 1px solid color-mix(in srgb, var(--accent) 30%, var(--border));
  font-size: var(--fs-sm);
  z-index: 13;
}
.export-bar-enter-active, .export-bar-leave-active { transition: opacity 0.15s ease; }
.export-bar-enter-from, .export-bar-leave-to { opacity: 0; }
</style>
