<template>
  <nav class="activity-bar" :aria-label="t('app.name')">
    <div class="activity-main">
      <button
        v-for="item in primaryItems"
        :key="item.page"
        type="button"
        class="activity-btn"
        :class="{ active: isActive(item.page) }"
        :title="t(item.labelKey) + (isActive(item.page) ? ' · ' + t('common.more') : '')"
        :aria-label="t(item.labelKey)"
        :aria-pressed="isActive(item.page)"
        :data-testid="'activity-' + item.page"
        @click="activate(item.page)"
      >
        <AppIcon :name="item.icon" :size="21" :stroke-width="1.65" />
      </button>
      <div v-if="compact" class="more-wrap">
        <button
          type="button"
          class="activity-btn"
          :class="{ active: secondaryActive }"
          :title="t('activity.more')"
          :aria-label="t('activity.more')"
          :aria-expanded="moreOpen"
          data-testid="activity-more"
          @click.stop="moreOpen = !moreOpen"
        >
          <AppIcon name="more" :size="21" />
        </button>
        <div v-if="moreOpen" class="more-pop" role="menu" @click.stop>
          <button
            v-for="item in secondaryItems"
            :key="item.page"
            type="button"
            class="more-item"
            :class="{ active: isActive(item.page) }"
            role="menuitem"
            :data-testid="'activity-' + item.page"
            @click="activate(item.page)"
          >
            <AppIcon :name="item.icon" :size="19" />
            <span>{{ t(item.labelKey) }}</span>
          </button>
        </div>
      </div>
    </div>
    <div class="activity-bottom">
      <button type="button" class="activity-btn" :title="t('activity.help')" :aria-label="t('activity.help')" data-testid="activity-help" @click="openHelp">
        <AppIcon name="help" :size="21" :stroke-width="1.65" />
      </button>
      <button type="button" class="activity-btn" :title="t('activity.settings')" :aria-label="t('activity.settings')" data-testid="activity-settings" @click="openSettings">
        <AppIcon name="settings" :size="21" :stroke-width="1.65" />
      </button>
    </div>
  </nav>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';
import { activeTab, openPage, settings, toggleSidebar, viewport, type PageId } from '../app/ui';
import { activityClickDecision, helpClickDecision } from '../app/navigation';

interface ActivityItem { page: PageId; labelKey: string; icon: string }

const primaryAll: ActivityItem[] = [
  { page: 'boards', labelKey: 'activity.boards', icon: 'boards' },
  { page: 'heatmap', labelKey: 'activity.heatmap', icon: 'heatmap' },
  { page: 'sensors', labelKey: 'activity.sensors', icon: 'sensors' },
  { page: 'wiring', labelKey: 'activity.wiring', icon: 'wiring' },
  { page: 'records', labelKey: 'activity.records', icon: 'records' },
  { page: 'export', labelKey: 'activity.export', icon: 'export' },
  { page: 'tutorial', labelKey: 'activity.tutorial', icon: 'tutorial' }
];
const compact = computed(() => viewport.height < 590 || viewport.width < 720);
const primaryItems = computed(() => compact.value ? primaryAll.slice(0, 3) : primaryAll);
const secondaryItems = computed(() => primaryAll.slice(3));
const secondaryActive = computed(() => secondaryItems.value.some((i) => isActive(i.page)));
const moreOpen = ref(false);

function isActive(page: PageId): boolean {
  return activeTab.value?.page === page;
}

function activate(page: PageId): void {
  moreOpen.value = false;
  // Round 7: decision uses the real active page (active tab), never a remembered last-clicked icon.
  // Current icon: toggle the sidebar once. Any other icon: navigate only — never write sidebarOpen,
  // including in the narrow overlay drawer.
  const decision = activityClickDecision(activeTab.value?.page, page);
  if (!decision.navigate) {
    if (decision.toggleSidebar) toggleSidebar(!settings.sidebarOpen);
    return;
  }
  openPage(page, { source: 'activity' });
}

function openHelp(): void {
  moreOpen.value = false;
  // Help navigates to the tutorial page, so it follows the same active-page rule as the tutorial icon.
  const decision = helpClickDecision(activeTab.value?.page);
  if (!decision.navigate) {
    if (decision.toggleSidebar) toggleSidebar(!settings.sidebarOpen);
    return;
  }
  openPage('tutorial', { source: 'activity' });
}

function openSettings(): void {
  openSettingsDialog();
}
import { settingsOpen } from '../app/ui';
function openSettingsDialog(): void {
  settingsOpen.value = true;
}

function onDocClick(event: MouseEvent): void {
  if (!(event.target as HTMLElement | null)?.closest('.more-wrap')) moreOpen.value = false;
}
onMounted(() => document.addEventListener('click', onDocClick));
onBeforeUnmount(() => document.removeEventListener('click', onDocClick));
watch(compact, (c) => { if (!c) moreOpen.value = false; });
</script>

<style scoped>
.activity-bar {
  width: var(--activity-w);
  flex: 0 0 var(--activity-w);
  background: var(--nav);
  border-right: 1px solid var(--border-soft);
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  align-items: center;
  padding: 6px 0 8px;
  /* Keep the icon rail and its More popover above the narrow drawer backdrop/sidebar so rail and
     drawer-internal actions stay distinct (Round 7). */
  position: relative;
  z-index: 60;
  user-select: none;
}
.activity-main {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  width: 100%;
}
.activity-bottom {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
}
.activity-btn {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 42px;
  height: 42px;
  border-radius: 9px;
  border: none;
  background: transparent;
  color: var(--weak);
  transition: background 0.12s ease, color 0.12s ease;
}
.activity-btn:hover {
  background: var(--hover-bg);
  color: var(--text);
}
.activity-btn.active {
  background: var(--panel-accent);
  color: var(--accent);
}
.activity-btn.active::before {
  content: '';
  position: absolute;
  left: -5px;
  top: 10px;
  bottom: 10px;
  width: 3px;
  border-radius: 0 3px 3px 0;
  background: var(--accent);
}
.more-wrap { position: relative; }
.more-pop {
  position: absolute;
  left: calc(100% + 6px);
  top: -4px;
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-pop);
  padding: 5px;
  min-width: 170px;
  z-index: 70;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.more-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 9px;
  min-height: 34px;
  border: none;
  background: transparent;
  color: var(--text);
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  text-align: left;
}
.more-item:hover { background: var(--hover-bg); }
.more-item.active { background: var(--panel-accent); color: var(--accent); }
@media (max-width: 700px) {
  .activity-bar { width: 46px; flex-basis: 46px; }
  .activity-btn { width: 38px; height: 38px; }
}
</style>
