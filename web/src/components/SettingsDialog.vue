<template>
  <BaseModal :open="settingsOpen" :title="t('settings.title')" size="wide" testid="settings-dialog" @close="settingsOpen = false">
    <p class="muted small mb-12">{{ t('settings.subtitle') }}</p>

    <div class="settings-grid">
      <!-- Appearance -->
      <section class="settings-card">
        <div class="section-title"><AppIcon name="settings" :size="14" /> {{ t('settings.appearance') }}</div>
        <div class="row between gap-8 wrap">
          <div>
            <div class="small"><strong>{{ t('settings.theme') }}</strong></div>
            <div class="muted xs">{{ t('settings.themeCurrent', { name: themeName(settings.theme) }) }}</div>
          </div>
          <button type="button" class="btn small" data-testid="settings-open-theme" @click="openThemePicker"><AppIcon name="layers" :size="13" /> {{ t('settings.themePicker') }}</button>
        </div>
        <div class="divider"></div>
        <div class="row between gap-8">
          <div>
            <div class="small"><strong>{{ t('settings.fontSize') }}</strong></div>
            <div class="muted xs">{{ t('settings.fontValue', { n: Math.round(settings.fontScale * 100) }) }}</div>
          </div>
          <div class="row gap-6">
            <button type="button" class="btn small" :disabled="settings.fontScale <= 0.9" data-testid="settings-font-smaller" @click="setFontScale(settings.fontScale - 0.05)">− {{ t('settings.fontSmaller') }}</button>
            <button type="button" class="btn small" :disabled="settings.fontScale >= 1.5" data-testid="settings-font-larger" @click="setFontScale(settings.fontScale + 0.05)">+ {{ t('settings.fontLarger') }}</button>
            <button type="button" class="btn small ghost" :disabled="settings.fontScale === 1" @click="setFontScale(1)">{{ t('settings.fontReset') }}</button>
          </div>
        </div>
        <input
          type="range"
          class="font-range"
          min="90"
          max="150"
          step="5"
          :value="Math.round(settings.fontScale * 100)"
          :aria-label="t('settings.fontSize')"
          data-testid="settings-font-range"
          @input="onFontRange"
        />
        <div class="muted xs">{{ t('settings.fontSize') }} 90%–150%</div>
        <div class="divider"></div>
        <label class="field compact">
          <span>{{ t('settings.language') }}</span>
          <select class="select" :value="settings.locale" data-testid="settings-language" @change="onLanguage">
            <option value="zh">{{ t('common.zh') }}</option>
            <option value="en">{{ t('common.en') }}</option>
          </select>
        </label>
        <div class="muted xs mt-4">{{ t('settings.languageHint') }}</div>
      </section>

      <!-- Workbench + local data -->
      <section class="settings-card">
        <div class="section-title"><AppIcon name="heatmap" :size="14" /> {{ t('settings.simulation') }}</div>
        <label class="field compact">
          <span>{{ t('settings.drawFps') }}</span>
          <select class="select" :value="String(settings.drawFps)" data-testid="settings-draw-fps" @change="onDrawFps">
            <option value="30">{{ t('settings.fps30') }}</option>
            <option value="60">{{ t('settings.fps60') }}</option>
          </select>
        </label>
        <div class="muted xs mt-4">{{ t('settings.drawFpsHint') }}</div>
        <label class="check mt-10">
          <input type="checkbox" :checked="settings.outputVisible" data-testid="settings-show-output" @change="onShowOutput" />
          <span>{{ t('settings.showOutput') }}</span>
        </label>
        <div class="divider"></div>
        <div class="section-title"><AppIcon name="save" :size="14" /> {{ t('settings.data') }}</div>
        <div class="muted xs mb-8">{{ t('settings.dataHint') }}</div>
        <div class="row gap-6 wrap">
          <button type="button" class="btn small" :disabled="dataBusy" data-testid="settings-backup" @click="doBackup"><AppIcon name="download" :size="13" /> {{ t('settings.exportBackup') }}</button>
          <button type="button" class="btn small" :disabled="dataBusy" data-testid="settings-restore" @click="pickRestore"><AppIcon name="upload" :size="13" /> {{ t('settings.restoreBackup') }}</button>
          <input ref="restoreInput" type="file" accept=".json,application/json" class="hidden-input" data-testid="settings-restore-file" @change="onRestoreFile" />
        </div>
        <div class="storage-line small mono" data-testid="settings-storage">{{ storageText }}</div>
        <div class="muted xs">{{ t('pwa.cacheInfo') }}</div>
        <div class="muted xs mt-4">{{ t('pwa.updateNote') }}</div>
      </section>
    </div>

    <div class="callout info small mt-12">
      <AppIcon :name="pwaState.online ? 'info' : 'warning'" :size="14" />
      <span class="grow">{{ pwaState.online ? t('pwa.offlineFirstLoad') : t('pwa.offline') }}</span>
      <span v-if="pwaState.offlineReady" class="badge ok">{{ t('pwa.offlineReady') }}</span>
    </div>

    <template #footer>
      <span class="muted xs grow">{{ t('pwa.updateNote') }}</span>
      <button type="button" class="btn primary" data-testid="settings-close" @click="settingsOpen = false">{{ t('settings.close') }}</button>
    </template>
  </BaseModal>

  <BaseModal :open="restoreConfirmOpen" :title="t('settings.restoreTitle')" size="small" testid="restore-confirm-dialog" @close="restoreConfirmOpen = false">
    <p class="small">{{ t('settings.restoreWarning') }}</p>
    <div v-if="restoreFileName" class="muted xs mono mt-8">{{ restoreFileName }}</div>
    <template #footer>
      <button type="button" class="btn" :disabled="dataBusy" data-testid="restore-cancel" @click="restoreConfirmOpen = false">{{ t('common.cancel') }}</button>
      <button type="button" class="btn danger solid" :disabled="dataBusy" data-testid="restore-confirm" @click="confirmRestore"><AppIcon name="upload" :size="14" /> {{ t('settings.restoreBackup') }}</button>
    </template>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, ref, watch } from 'vue';
import AppIcon from './AppIcon.vue';
import BaseModal from './BaseModal.vue';
import { t } from '../i18n';
import {
  openThemePicker, saveSettings, setFontScale, setLanguage, settings, settingsOpen, themeName
} from '../app/ui';
import { exportLocalBackup, restoreLocalBackup } from '../app/workbench';
import { getStorageEstimate } from '../core/storage/db';
import { formatBytes } from '../core/util/format';
import { pwaState } from '../app/pwa';

const restoreInput = ref<HTMLInputElement | null>(null);
const restoreConfirmOpen = ref(false);
const restoreFile = ref<File | null>(null);
const restoreFileName = ref('');
const dataBusy = ref(false);
const storage = ref<{ usage?: number; quota?: number } | null>(null);
const storageLoaded = ref(false);

const storageText = computed(() => {
  if (!storageLoaded.value) return t('health.fetching');
  if (!storage.value || storage.value.usage === undefined || storage.value.quota === undefined) return t('settings.storageUnknown');
  return t('settings.storage', { used: formatBytes(storage.value.usage), quota: formatBytes(storage.value.quota) });
});

async function refreshStorage(): Promise<void> {
  storageLoaded.value = false;
  try {
    storage.value = await getStorageEstimate();
  } catch {
    storage.value = null;
  }
  storageLoaded.value = true;
}

function onFontRange(event: Event): void {
  const value = Number((event.target as HTMLInputElement).value);
  if (Number.isFinite(value)) setFontScale(value / 100);
}
function onLanguage(event: Event): void {
  const value = (event.target as HTMLSelectElement).value;
  if (value === 'zh' || value === 'en') setLanguage(value);
}
function onDrawFps(event: Event): void {
  const value = Number((event.target as HTMLSelectElement).value);
  if (value === 30 || value === 60) {
    settings.drawFps = value;
    saveSettings();
  }
}
function onShowOutput(event: Event): void {
  settings.outputVisible = (event.target as HTMLInputElement).checked;
  saveSettings();
}

async function doBackup(): Promise<void> {
  if (dataBusy.value) return;
  dataBusy.value = true;
  try {
    await exportLocalBackup();
  } finally {
    dataBusy.value = false;
  }
}
function pickRestore(): void {
  if (dataBusy.value) return;
  restoreInput.value?.click();
}
function onRestoreFile(event: Event): void {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0] ?? null;
  input.value = '';
  if (!file) return;
  restoreFile.value = file;
  restoreFileName.value = file.name;
  restoreConfirmOpen.value = true;
}
async function confirmRestore(): Promise<void> {
  const file = restoreFile.value;
  if (!file || dataBusy.value) return;
  dataBusy.value = true;
  try {
    const ok = await restoreLocalBackup(file);
    if (ok) {
      restoreConfirmOpen.value = false;
      restoreFile.value = null;
      restoreFileName.value = '';
      await refreshStorage();
    }
  } finally {
    dataBusy.value = false;
  }
}

watch(
  () => settingsOpen.value,
  async (open) => {
    if (open) {
      restoreConfirmOpen.value = false;
      await nextTick();
      await refreshStorage();
    }
  }
);
onMounted(() => {
  if (settingsOpen.value) void refreshStorage();
});
</script>

<style scoped>
.settings-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; align-items: start; }
.settings-card { border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); padding: 12px 13px; min-width: 0; }
.settings-card .section-title { display: flex; align-items: center; gap: 6px; }
.divider { height: 1px; background: var(--border-soft); margin: 11px 0; }
.font-range { width: 100%; margin: 10px 0 2px; accent-color: var(--accent); }
.field.compact { gap: 4px; }
.field.compact > span { font-size: var(--fs-xs); }
.hidden-input { position: absolute; width: 1px; height: 1px; opacity: 0; pointer-events: none; }
.storage-line { margin: 9px 0 7px; overflow-wrap: anywhere; }
@media (max-width: 760px) {
  .settings-grid { grid-template-columns: 1fr; }
}
</style>
