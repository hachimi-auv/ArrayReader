<template>
  <div class="page-scroll" data-testid="records-page">
    <div class="page-inner">
      <div class="page-header">
        <div>
          <h1>{{ t('records.title') }}</h1>
          <p class="lead">{{ t('records.subtitle') }}</p>
        </div>
        <div class="row gap-6 wrap">
          <button type="button" class="btn small" @click="openReadOnlyDemo()"><AppIcon name="lock" :size="14" /> {{ t('welcome.readonlyDemo') }}</button>
          <button type="button" class="btn primary small" @click="openPage('heatmap')"><AppIcon name="heatmap" :size="14" /> {{ t('menu.go.heatmap') }}</button>
        </div>
      </div>

      <div class="record-tabs" role="tablist">
        <button type="button" role="tab" class="record-tab" :class="{ active: tab === 'saved' }" :aria-selected="tab === 'saved'" data-testid="rec-tab-saved" @click="tab = 'saved'">
          <AppIcon name="records" :size="15" /> {{ t('records.tab.records') }} <span class="badge">{{ savedRecords.length }}</span>
        </button>
        <button type="button" role="tab" class="record-tab" :class="{ active: tab === 'drafts' }" :aria-selected="tab === 'drafts'" data-testid="rec-tab-drafts" @click="tab = 'drafts'">
          <AppIcon name="edit" :size="15" /> {{ t('records.tab.drafts') }} <span class="badge">{{ drafts.length }}</span>
        </button>
        <button type="button" role="tab" class="record-tab" :class="{ active: tab === 'import' }" :aria-selected="tab === 'import'" data-testid="rec-tab-import" @click="tab = 'import'">
          <AppIcon name="upload" :size="15" /> {{ t('records.tab.import') }}
        </button>
      </div>

      <!-- Saved records -->
      <section v-if="tab === 'saved'" class="tab-panel" role="tabpanel">
        <div v-if="savedRecords.length === 0" class="panel empty-state">
          <AppIcon name="records" :size="32" />
          <strong>{{ t('records.empty') }}</strong>
          <span>{{ t('records.emptyHint') }}</span>
          <div class="actions">
            <button type="button" class="btn primary small" @click="openPage('heatmap')">{{ t('menu.go.heatmap') }}</button>
            <button type="button" class="btn small" @click="tab = 'import'">{{ t('records.tab.import') }}</button>
          </div>
        </div>
        <div v-else class="record-list">
          <article v-for="rec in savedRecords" :key="rec.id" class="record-card panel" :data-testid="'record-' + rec.id">
            <div class="record-main">
              <div class="record-head">
                <span class="record-ic" :class="rec.simulated ? 'sim' : 'real'"><AppIcon :name="rec.readOnly ? 'lock' : 'records'" :size="19" /></span>
                <div class="grow min0">
                  <div class="row gap-6 wrap">
                    <h2 class="record-name ellipsis">{{ rec.name }}</h2>
                    <span class="badge" :class="rec.simulated ? 'sim' : 'real'">{{ rec.simulated ? t('common.simulated') : t('common.real') }}</span>
                    <span v-if="rec.readOnly" class="badge warn">{{ t('common.readOnly') }}</span>
                    <span v-if="rec.imported" class="badge">{{ t('records.tab.import') }}</span>
                    <span class="badge ok">{{ t('record.saved') }}</span>
                  </div>
                  <div class="record-sub muted xs">
                    {{ t('records.savedAt') }} {{ formatDate(rec.savedAt ?? rec.createdAt) }} · {{ rec.frameCount }} {{ t('common.frames') }} · {{ t('records.duration') }} {{ formatDuration(rec.durationSeconds) }} · {{ formatBytes(rec.estimatedBytes) }}
                  </div>
                </div>
              </div>
              <div class="record-meta-grid">
                <div><span class="muted xs">{{ t('records.board') }}</span><strong class="small">{{ rec.board.label }}</strong></div>
                <div><span class="muted xs">{{ t('records.source') }}</span><strong class="small">{{ rec.sourceKind === 'sim' ? t('common.simulated') : rec.sourceKind === 'replay' ? t('common.replay') : t('common.real') }}</strong></div>
                <div><span class="muted xs">{{ t('records.sensor') }}</span><strong class="small">{{ rec.mapping ? rec.mapping.sensorName + ' · ' + rec.mapping.sensorRows + '×' + rec.mapping.sensorCols : t('sidebar.unbound') }}</strong></div>
                <div><span class="muted xs">{{ t('records.defaultCols') }}</span><strong class="small mono" data-testid="record-cols">{{ rec.defaultColumns }} {{ t('records.columns') === 'Default wide columns' ? 'cols' : '列' }}</strong></div>
              </div>
              <div v-if="rec.mapping" class="frozen-map muted xs">
                <AppIcon name="lock" :size="12" />
                <span>{{ t('records.frozenMapping') }}: {{ rec.mapping.comboName || rec.mapping.comboId || '—' }} · {{ rec.mapping.revisionLabel || '—' }} · {{ rec.mapping.rowToSensor.length }}×{{ rec.mapping.colToSensor.length }} {{ t('boards.spec.array') }} → {{ rec.mapping.sensorRows }}×{{ rec.mapping.sensorCols }}</span>
              </div>
              <div v-if="rec.importWarnings?.length" class="callout warn small mt-8">{{ rec.importWarnings.join(' ') }}</div>
              <p class="muted xs mt-8">{{ t('records.replayOpenHint') }} {{ t('csv.recordsNotPublished') }}</p>
            </div>
            <div class="record-actions">
              <button type="button" class="btn primary small" :data-testid="'record-open-' + rec.id" @click="openRecording(rec.id)"><AppIcon name="play" :size="13" /> {{ t('records.openReplay') }}</button>
              <button type="button" class="btn small" :data-testid="'record-export-' + rec.id" @click="requestCsvExport({ mode: 'recording', recordingId: rec.id })"><AppIcon name="export" :size="13" /> {{ t('records.exportCsv') }}</button>
              <button type="button" class="btn small" :data-testid="'record-archive-' + rec.id" @click="exportRecordingArchive(rec.id)"><AppIcon name="download" :size="13" /> {{ t('records.archiveExport') }}</button>
              <button type="button" class="btn small danger-text" :data-testid="'record-delete-' + rec.id" @click="openDeleteSavedRecord(rec.id)"><AppIcon name="trash" :size="13" /> {{ t('records.delete') }}</button>
            </div>
          </article>
        </div>
      </section>

      <!-- Drafts -->
      <section v-else-if="tab === 'drafts'" class="tab-panel" role="tabpanel">
        <div class="callout info small mb-12"><AppIcon name="info" :size="15" /><span>{{ t('record.localOnly') }} · {{ t('record.downloadOnly') }}</span></div>
        <div v-if="drafts.length === 0" class="panel empty-state">
          <AppIcon name="edit" :size="30" />
          <strong>{{ t('records.draftsEmpty') }}</strong>
          <span>{{ t('records.emptyHint') }}</span>
        </div>
        <div v-else class="record-list">
          <article v-for="rec in drafts" :key="rec.id" class="record-card panel" :data-testid="'draft-' + rec.id">
            <div class="record-main">
              <div class="record-head">
                <span class="record-ic"><AppIcon name="edit" :size="19" /></span>
                <div class="grow min0">
                  <div class="row gap-6 wrap">
                    <h2 class="record-name ellipsis">{{ rec.name }}</h2>
                    <span class="badge warn">{{ t('record.draft') }}</span>
                    <span class="badge" :class="rec.simulated ? 'sim' : 'real'">{{ rec.simulated ? t('common.simulated') : t('common.real') }}</span>
                  </div>
                  <div class="record-sub muted xs">{{ t('record.endedAt') }} {{ formatDate(rec.endedAt ?? rec.createdAt) }} · {{ rec.frameCount }} {{ t('common.frames') }} · {{ t('records.duration') }} {{ formatDuration(rec.durationSeconds) }} · {{ formatBytes(rec.estimatedBytes) }}</div>
                </div>
              </div>
              <div class="record-meta-grid">
                <div><span class="muted xs">{{ t('records.board') }}</span><strong class="small">{{ rec.board.label }}</strong></div>
                <div><span class="muted xs">{{ t('records.sensor') }}</span><strong class="small">{{ rec.mapping ? rec.mapping.sensorName + ' · ' + rec.mapping.sensorRows + '×' + rec.mapping.sensorCols : t('sidebar.unbound') }}</strong></div>
                <div><span class="muted xs">{{ t('records.defaultCols') }}</span><strong class="small mono">{{ rec.defaultColumns }}</strong></div>
                <div><span class="muted xs">{{ t('record.notSaved') }}</span><strong class="small">{{ t('record.savedNotice') }}</strong></div>
              </div>
              <p class="muted xs mt-8">{{ t('record.autoSaveIndex') }} {{ t('csv.recordsNotPublished') }}</p>
            </div>
            <div class="record-actions">
              <button type="button" class="btn primary small" :data-testid="'draft-save-' + rec.id" @click="openSaveForDraft(rec.id)"><AppIcon name="save" :size="13" /> {{ t('records.draftSave') }}</button>
              <button type="button" class="btn small" :data-testid="'draft-export-' + rec.id" @click="requestCsvExport({ mode: 'recording', recordingId: rec.id })"><AppIcon name="export" :size="13" /> {{ t('records.draftExport') }}</button>
              <button type="button" class="btn small" @click="openRecording(rec.id)"><AppIcon name="play" :size="13" /> {{ t('records.openReplay') }}</button>
              <button type="button" class="btn small danger-text" :data-testid="'draft-discard-' + rec.id" @click="openDiscardDraft(rec.id)"><AppIcon name="trash" :size="13" /> {{ t('records.draftDiscard') }}</button>
            </div>
          </article>
        </div>
      </section>

      <!-- Import -->
      <section v-else class="tab-panel" role="tabpanel">
        <div class="panel import-panel">
          <h2 class="section-title">{{ t('records.importTitle') }}</h2>
          <p class="small muted leading">{{ t('records.importHelp') }}</p>
          <div class="import-actions">
            <button type="button" class="btn primary" data-testid="import-zip" @click="importRecordingFromPicker({ zipOnly: true })"><AppIcon name="upload" :size="15" /> {{ t('records.importZip') }}</button>
            <button type="button" class="btn" data-testid="import-files" @click="importRecordingFromPicker({})"><AppIcon name="folder" :size="15" /> {{ t('records.importBtn') }}</button>
            <button type="button" class="btn" data-testid="import-folder" @click="importRecordingFromPicker({ directory: true })"><AppIcon name="folder" :size="15" /> {{ t('records.importFolder') }}</button>
          </div>
          <div class="callout warn small mt-12"><AppIcon name="warning" :size="15" /><span>{{ t('records.importedReadOnlyNote') }} {{ t('records.unsupportedArchive', { reason: t('records.importHelp') }) }}</span></div>
          <div class="callout info small mt-8"><AppIcon name="info" :size="15" /><span>{{ t('records.archiveExportHint') }}</span></div>
        </div>
        <div class="panel import-panel mt-12">
          <h2 class="section-title">{{ t('welcome.readonlyDemo') }}</h2>
          <p class="small muted leading">{{ t('tutorial.readonlyNote') }}</p>
          <button type="button" class="btn mt-8" data-testid="import-demo" @click="openReadOnlyDemo()"><AppIcon name="lock" :size="14" /> {{ t('welcome.readonlyDemo') }}</button>
        </div>
      </section>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref } from 'vue';
import AppIcon from '../components/AppIcon.vue';
import { t } from '../i18n';
import { openPage } from '../app/ui';
import {
  drafts, exportRecordingArchive, importRecordingFromPicker, openDeleteSavedRecord, openDiscardDraft,
  openReadOnlyDemo, openRecording, openSaveDraftDialog, requestCsvExport, savedRecords
} from '../app/workbench';
import { formatBytes, formatDuration } from '../core/util/format';

const tab = ref<'saved' | 'drafts' | 'import'>('saved');

function formatDate(value: string | undefined): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  const p = (n: number) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}
function openSaveForDraft(id: string): void {
  openSaveDraftDialog(id);
}
</script>

<style scoped>
.record-tabs { display: flex; gap: 4px; border-bottom: 1px solid var(--border); margin-bottom: 14px; overflow-x: auto; }
.record-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 8px 13px;
  border: none;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: var(--weak);
  font-size: var(--fs-sm);
  font-weight: 560;
  white-space: nowrap;
}
.record-tab:hover { color: var(--text); background: var(--hover-bg); }
.record-tab.active { color: var(--accent); border-bottom-color: var(--accent); }
.record-list { display: flex; flex-direction: column; gap: 10px; }
.record-card { display: flex; gap: 14px; padding: 13px 14px; align-items: flex-start; flex-wrap: wrap; }
.record-main { flex: 1 1 500px; min-width: 0; }
.record-head { display: flex; gap: 10px; align-items: flex-start; }
.record-ic {
  width: 36px; height: 36px; border-radius: 9px; display: inline-flex; align-items: center; justify-content: center;
  background: var(--panel-accent); color: var(--accent); flex: 0 0 auto;
}
.record-ic.real { background: color-mix(in srgb, var(--ok) 14%, var(--panel)); color: var(--ok); }
.record-name { font-size: var(--fs-md); font-weight: 640; line-height: 1.4; min-width: 0; }
.record-sub { margin-top: 3px; line-height: 1.5; }
.record-meta-grid {
  display: grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: 8px 12px;
  margin-top: 10px; padding: 8px 10px; border-radius: var(--radius);
  border: 1px solid var(--border-soft); background: var(--panel-soft);
}
.record-meta-grid > div { min-width: 0; }
.record-meta-grid span { display: block; }
.record-meta-grid strong { display: block; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 560; margin-top: 1px; }
.frozen-map { display: flex; align-items: flex-start; gap: 5px; margin-top: 8px; line-height: 1.5; }
.record-actions { display: flex; flex-direction: column; gap: 6px; flex: 0 0 auto; min-width: 150px; }
.record-actions .btn { justify-content: flex-start; }
.danger-text { color: var(--error); }
.import-panel { padding: 16px; }
.leading { line-height: 1.65; }
.import-actions { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 12px; }
@media (max-width: 900px) {
  .record-meta-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .record-actions { flex-direction: row; flex-wrap: wrap; min-width: 0; }
}
</style>
