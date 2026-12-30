<template>
  <section class="output-area no-select" :class="{ collapsed: !settings.outputVisible }" aria-label="output">
    <template v-if="settings.outputVisible">
      <div class="output-head">
        <div class="row gap-6 output-title">
          <AppIcon name="output" :size="15" />
          <strong>{{ t('output.title') }}</strong>
          <span class="badge">{{ filtered.length }}</span>
        </div>
        <div class="output-tools">
          <select v-model="level" class="select small output-level" :aria-label="t('output.filterAll')" data-testid="output-level">
            <option value="all">{{ t('output.filterAll') }}</option>
            <option value="info">{{ t('output.level.info') }}</option>
            <option value="warn">{{ t('output.level.warn') }}</option>
            <option value="error">{{ t('output.level.error') }}</option>
          </select>
          <input v-model="search" class="input small output-search" :placeholder="t('output.filterPlaceholder')" :aria-label="t('common.filter')" />
          <button type="button" class="btn small ghost" :title="t('output.copy')" @click="copyLog">{{ t('output.copy') }}</button>
          <button type="button" class="btn small ghost" :title="t('output.export')" @click="exportLog">{{ t('output.export') }}</button>
          <button type="button" class="btn small ghost" :title="t('output.clear')" @click="clear">{{ t('output.clear') }}</button>
          <button type="button" class="icon-btn output-collapse" :title="t('output.collapse')" :aria-label="t('output.collapse')" data-testid="output-collapse" @click="toggleOutput(false)">
            <AppIcon name="chevronDown" :size="16" />
          </button>
        </div>
      </div>
      <div ref="listRef" class="output-list mono" role="log" aria-live="off" data-testid="output-list">
        <div v-if="filtered.length === 0" class="output-empty muted">{{ t('output.empty') }}</div>
        <div v-for="entry in filtered" :key="entry.id" class="output-row" :class="entry.level">
          <span class="output-time">{{ formatTime(entry.time) }}</span>
          <span class="output-tag">[{{ levelText(entry.level) }}]</span>
          <span class="output-text">{{ entry.text }}</span>
        </div>
      </div>
    </template>
    <button v-else type="button" class="output-collapsed-bar" :title="t('output.expand')" data-testid="output-expand" @click="toggleOutput(true)">
      <AppIcon name="output" :size="14" />
      <span>{{ t('output.title') }}</span>
      <span class="badge">{{ outputLog.length }}</span>
      <span class="muted">{{ t('output.collapsed') }}</span>
      <AppIcon name="chevronRight" :size="14" class="grow-end" />
    </button>
  </section>
</template>

<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';
import { clearLog, log, outputLog, settings, toast, toggleOutput } from '../app/ui';
import { triggerTextDownload } from '../core/export/download';
import { timestampForFilename } from '../core/util/format';

const level = ref<'all' | 'info' | 'warn' | 'error'>('all');
const search = ref('');
const listRef = ref<HTMLElement | null>(null);

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase();
  return outputLog.filter((e) => (level.value === 'all' || e.level === level.value) && (!q || e.text.toLowerCase().includes(q))).slice(-240);
});

function levelText(lv: string): string {
  return lv === 'warn' ? t('output.level.warn') : lv === 'error' ? t('output.level.error') : t('output.level.info');
}
function formatTime(ms: number): string {
  const d = new Date(ms);
  const p = (n: number) => String(n).padStart(2, '0');
  return p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}
async function copyLog(): Promise<void> {
  const text = filtered.value.map((e) => formatTime(e.time) + ' [' + levelText(e.level) + '] ' + e.text).join('\n');
  try {
    await navigator.clipboard.writeText(text);
    toast('ok', t('output.copied'), 2200);
  } catch {
    const ta = document.createElement('textarea');
    ta.value = text;
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand('copy'); toast('ok', t('output.copied'), 2200); } catch { toast('warn', t('output.copied'), 2200); }
    ta.remove();
  }
}
function exportLog(): void {
  const text = outputLog.map((e) => new Date(e.time).toISOString() + ' [' + levelText(e.level) + '] ' + e.text).join('\n') + '\n';
  triggerTextDownload(text, 'ArrayReader_Web_output_' + timestampForFilename() + '.log', 'text/plain');
  toast('ok', t('output.exported'), 2400);
}
function clear(): void {
  clearLog();
  log('info', t('output.empty'));
}

watch(
  () => filtered.value.length,
  async () => {
    await nextTick();
    if (listRef.value) listRef.value.scrollTop = listRef.value.scrollHeight;
  }
);
</script>

<style scoped>
.output-area {
  flex: 0 0 auto;
  background: var(--panel);
  border-top: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  min-height: 0;
  z-index: 12;
}
.output-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 4px 8px;
  min-height: 32px;
  border-bottom: 1px solid var(--border-soft);
  background: var(--panel-soft);
}
.output-title { font-size: var(--fs-sm); flex: 0 0 auto; gap: 5px; }
.output-tools { display: flex; align-items: center; gap: 4px; min-width: 0; flex-wrap: wrap; justify-content: flex-end; }
.output-level { width: 78px; }
.output-search { width: 130px; }
.output-collapse { width: 24px; height: 24px; }
.output-list {
  height: calc(var(--output-height, 112px) - 33px);
  min-height: 40px;
  overflow: auto;
  padding: 4px 8px 6px;
  font-size: var(--fs-xs);
  line-height: 1.55;
  background: var(--panel);
  color: var(--text);
}
.output-empty { padding: 10px 4px; }
.output-row {
  display: flex;
  gap: 7px;
  align-items: flex-start;
  white-space: pre-wrap;
  word-break: break-word;
  padding: 1px 0;
}
.output-time { color: var(--weak); flex: 0 0 auto; font-variant-numeric: tabular-nums; }
.output-tag { flex: 0 0 auto; color: var(--weak); }
.output-row.warn .output-tag, .output-row.warn .output-text { color: var(--warn); }
.output-row.error .output-tag, .output-row.error .output-text { color: var(--error); }
.output-row.error .output-text { font-weight: 560; }
.output-text { min-width: 0; }
.output-collapsed-bar {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  min-height: 28px;
  padding: 4px 10px;
  border: none;
  background: var(--panel-soft);
  color: var(--text);
  font-size: var(--fs-xs);
  text-align: left;
}
.output-collapsed-bar:hover { background: var(--hover-bg); }
.grow-end { margin-left: auto; }
@media (max-width: 760px) {
  .output-search { width: 90px; }
  .output-tools .btn.ghost { padding: 2px 5px; }
}
/* Short screens: keep the collapsed output strip to a single slim row so the heatmap and stop controls keep their height. */
@media (max-height: 560px) {
  .output-collapsed-bar {
    min-height: 22px;
    padding: 2px 7px;
    gap: 4px;
    font-size: 10px;
    white-space: nowrap;
    overflow: hidden;
  }
  .output-collapsed-bar .muted { display: none; }
  .output-collapsed-bar .badge { flex: 0 0 auto; }
  .output-collapsed-bar span:not(.badge) { white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
}
</style>
