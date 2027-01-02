<template>
  <div
    class="app-shell"
    :style="{
      '--sidebar-w': settings.sidebarWidth + 'px',
      '--inspector-w': settings.inspectorWidth + 'px',
      '--output-height': settings.outputHeight + 'px'
    }"
  >
    <!-- Only this workbench wrapper previews a candidate theme. Modals, the theme picker, its backdrop
         and other app-level overlays stay outside the scope on the committed root theme. -->
    <div
      class="workbench-theme-scope"
      data-testid="workbench-theme-scope"
      :data-theme="workbenchThemeId"
      :data-theme-kind="workbenchThemeKind"
      :style="workbenchThemeStyle"
    >
    <TopMenu />

    <!-- App-level banners: offline, new version, install. / 应用级横幅：离线、新版本、安装。 -->
    <div v-if="showOffline || showUpdate || showInstall" class="app-banners" data-testid="app-banners">
      <div v-if="showOffline" class="app-banner warn" role="status" data-testid="offline-banner">
        <AppIcon name="warning" :size="15" />
        <span class="grow">{{ t('pwa.offline') }}</span>
        <span class="muted xs">{{ t('pwa.cacheInfo') }}</span>
      </div>
      <div v-if="showUpdate" class="app-banner info" role="status" data-testid="update-banner">
        <AppIcon name="refresh" :size="15" />
        <span class="grow">{{ busyForUpdate ? t('pwa.updateBlocked') : t('pwa.updateReady') }}</span>
        <button type="button" class="btn small primary" :disabled="busyForUpdate || pwaState.updateApplying" :title="busyForUpdate ? t('pwa.updateBlocked') : ''" data-testid="update-now" @click="applyUpdate">
          {{ pwaState.updateApplying ? t('pwa.updateApplying') : t('pwa.updateNow') }}
        </button>
        <button type="button" class="btn small" :disabled="pwaState.updateApplying" data-testid="update-later" @click="dismissUpdate">{{ t('pwa.updateLater') }}</button>
      </div>
      <div v-if="showInstall" class="app-banner install" role="region" :aria-label="t('pwa.installTitle')" data-testid="install-banner">
        <AppIcon name="download" :size="15" />
        <span class="grow"><strong>{{ t('pwa.installTitle') }}</strong> · {{ t('pwa.installBody') }}</span>
        <button type="button" class="btn small primary" data-testid="install-app" @click="promptInstall">{{ t('pwa.install') }}</button>
        <button type="button" class="btn small" data-testid="install-dismiss" @click="dismissInstall">{{ t('pwa.installDismiss') }}</button>
      </div>
    </div>

    <div class="app-body">
      <ActivityBar />
      <div v-if="viewport.narrow && settings.sidebarOpen" class="sidebar-backdrop" data-testid="sidebar-backdrop" @click="toggleSidebar(false)"></div>
      <Sidebar />

      <div class="main-col">
        <!-- Tabs / 多标签 -->
        <div class="tabbar no-select" role="tablist" :aria-label="t('app.name')">
          <div class="tabs-scroll">
            <div v-for="tab in tabs" :key="tab.id" class="tab" :class="{ active: tab.id === activeTabId }" role="presentation">
              <button
                type="button"
                role="tab"
                class="tab-btn"
                :aria-selected="tab.id === activeTabId"
                :tabindex="tab.id === activeTabId ? 0 : -1"
                :title="tabLabel(tab)"
                :data-testid="'tab-' + tab.id"
                @click="onTabClick(tab.id)"
              >
                <AppIcon :name="pageIcon(tab.page)" :size="14" />
                <span class="tab-title ellipsis">{{ tabLabel(tab) }}</span>
                <span v-if="tab.page === 'heatmap' && boards.length" class="tab-count">{{ boards.length }}</span>
                <span v-if="tab.page === 'export' && exportTask.active" class="tab-rec-dot" :title="t('csv.progress')"></span>
              </button>
              <button
                v-if="!tab.pinned"
                type="button"
                class="tab-close"
                :aria-label="t('tabs.close') + ': ' + tabLabel(tab)"
                :title="t('tabs.close')"
                :data-testid="'tab-close-' + tab.id"
                @click.stop="closeTab(tab.id)"
              >
                <AppIcon name="close" :size="12" />
              </button>
            </div>
          </div>
          <div class="tabbar-actions">
            <button type="button" class="icon-btn" :title="t('top.search')" :aria-label="t('top.search')" data-testid="open-palette" @click="paletteOpen = true">
              <AppIcon name="search" :size="16" />
            </button>
          </div>
        </div>

        <!-- Workspace / 工作区 -->
        <div class="view-host" :data-page="activePage">
          <div v-if="!ready" class="boot-splash" data-testid="boot-splash">
            <AppIcon name="brand" :size="34" :stroke-width="1.6" />
            <strong>ArrayReader Web</strong>
            <span class="muted small">{{ t('app.subtitle') }} · {{ t('health.fetching') }}</span>
          </div>
          <KeepAlive v-else include="CsvExportView">
            <component :is="currentView" :key="activePage" />
          </KeepAlive>
        </div>

        <ExportProgressBar />
        <OutputPanel />
        <StatusBar />
      </div>
    </div>
    </div>

    <ToastHost />
    <ThemePicker />
    <CommandPalette />
    <WorkbenchDialogs />
    <SensorImportDialog />
    <SettingsDialog />
    <HealthDialog />
    <ShortcutsDialog :open="shortcutsOpen" @close="shortcutsOpen = false" />
    <CapabilitiesDialog :open="capabilitiesOpen" @close="capabilitiesOpen = false" />
    <AboutDialog :open="aboutOpen" @close="aboutOpen = false" />
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, watch, type Component } from 'vue';
import { t } from './i18n';
import { applyInitialPreferences, baseModalOpenCount, closeTab, openPage, paletteOpen, settings, settingsOpen, shortcutsOpen, capabilitiesOpen, aboutOpen, toggleInspector, toggleOutput, toggleSidebar, tabs, activeTab, activeTabId, activateTab, tabLabel, viewport, updateViewport, themePicker, cancelThemePicker, getLastNavigationSource, log } from './app/ui';
import { getTheme, themeCssVars, themeColorScheme } from './app/themes';
import { shouldAutoCloseDrawer } from './app/navigation';
import { initialize, isBusyForReload, ready, boards, exportTask, serialDialog, stopAllDialog, rateDialog, recordStopDialog, saveRecordDialog, discardDialog, removeSimDialog, lostDialog, onboardingDialog, comboChoiceDialog, reconnectDialog, serialControlSwitch, sensorImportPreview } from './app/workbench';
import { initPwa, pwaState, applyUpdate, dismissUpdate, promptInstall, dismissInstall } from './app/pwa';
import TopMenu from './components/TopMenu.vue';
import ActivityBar from './components/ActivityBar.vue';
import Sidebar from './components/Sidebar.vue';
import StatusBar from './components/StatusBar.vue';
import OutputPanel from './components/OutputPanel.vue';
import ExportProgressBar from './components/ExportProgressBar.vue';
import ToastHost from './components/ToastHost.vue';
import ThemePicker from './components/ThemePicker.vue';
import CommandPalette from './components/CommandPalette.vue';
import WorkbenchDialogs from './components/WorkbenchDialogs.vue';
import SensorImportDialog from './components/SensorImportDialog.vue';
import SettingsDialog from './components/SettingsDialog.vue';
import HealthDialog from './components/HealthDialog.vue';
import ShortcutsDialog from './components/ShortcutsDialog.vue';
import CapabilitiesDialog from './components/CapabilitiesDialog.vue';
import AboutDialog from './components/AboutDialog.vue';
import WelcomeView from './views/WelcomeView.vue';
import BoardCenterView from './views/BoardCenterView.vue';
import HeatmapView from './views/HeatmapView.vue';
import SensorLibraryView from './views/SensorLibraryView.vue';
import WiringView from './views/WiringView.vue';
import RecordsView from './views/RecordsView.vue';
import CsvExportView from './views/CsvExportView.vue';
import TutorialView from './views/TutorialView.vue';
import type { PageId } from './app/ui';

const VIEWS: Record<PageId, Component> = {
  welcome: WelcomeView,
  boards: BoardCenterView,
  heatmap: HeatmapView,
  sensors: SensorLibraryView,
  wiring: WiringView,
  records: RecordsView,
  export: CsvExportView,
  tutorial: TutorialView
};
const PAGE_ICONS: Record<PageId, string> = {
  welcome: 'brand', boards: 'boards', heatmap: 'heatmap', sensors: 'sensors', wiring: 'wiring',
  records: 'records', export: 'export', tutorial: 'tutorial'
};

const activePage = computed<PageId>(() => activeTab.value?.page ?? 'welcome');
const workbenchThemeId = computed(() => themePicker.shown);
const workbenchThemeKind = computed(() => getTheme(workbenchThemeId.value).kind);
const workbenchThemeStyle = computed<Record<string, string>>(() => ({
  ...themeCssVars(workbenchThemeId.value),
  colorScheme: themeColorScheme(workbenchThemeId.value)
}));
const currentView = computed<Component>(() => VIEWS[activePage.value] ?? WelcomeView);
const busyForUpdate = computed(() => isBusyForReload());
const showOffline = computed(() => !pwaState.online);
const showUpdate = computed(() => pwaState.updateReady && !pwaState.updateDismissed);
const showInstall = computed(() => pwaState.installAvailable && !settings.installDismissed);

function pageIcon(page: PageId): string {
  return PAGE_ICONS[page] ?? 'dot';
}

function onTabClick(id: string): void {
  activateTab(id);
  if (viewport.narrow && settings.sidebarOpen) toggleSidebar(false);
}

function isEditableTarget(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || !el.tagName) return false;
  const tag = el.tagName;
  return tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || el.isContentEditable === true;
}
function anyOverlayOpen(): boolean {
  // Reactive check of every dialog state (BaseModal instances register through baseModalOpenCount).
  // DOM lookups lag behind Vue's next tick, which previously let Ctrl+B slip through right after closing Settings.
  return baseModalOpenCount.value > 0
    || paletteOpen.value
    || settingsOpen.value
    || shortcutsOpen.value
    || capabilitiesOpen.value
    || aboutOpen.value
    || themePicker.open
    || serialDialog.open
    || stopAllDialog.open
    || rateDialog.open
    || recordStopDialog.open
    || saveRecordDialog.open
    || discardDialog.open
    || removeSimDialog.open
    || lostDialog.open
    || onboardingDialog.open
    || comboChoiceDialog.open
    || reconnectDialog.open
    || serialControlSwitch.open
    || sensorImportPreview.open;
}

// Non-Escape shortcuts are queued for one task and re-checked against the live overlay state.
// A click that closes a dialog and the keydown of an immediately following shortcut can be
// delivered in either order by the browser (and by automation input queues). Re-checking on the
// next task makes close-then-shortcut deterministic in both orders, without a fixed delay or
// letting a shortcut leak through a modal that is genuinely still open.
function scheduleShortcut(event: KeyboardEvent, action: () => void): void {
  if (isEditableTarget(event.target)) return;
  event.preventDefault();
  setTimeout(() => {
    if (isEditableTarget(document.activeElement) || anyOverlayOpen()) return;
    action();
  }, 0);
}

function onGlobalKeydown(event: KeyboardEvent): void {
  if (event.defaultPrevented) return;
  if (event.key === 'Escape') {
    // The theme picker is a custom modal (not BaseModal): handle it even if focus left the dialog.
    if (themePicker.open) {
      event.preventDefault();
      void cancelThemePicker();
      return;
    }
    if (anyOverlayOpen()) return;
    if (viewport.narrow && settings.sidebarOpen) {
      event.preventDefault();
      toggleSidebar(false);
    }
    return;
  }
  if (event.key === 'F1') {
    scheduleShortcut(event, () => openPage('tutorial'));
    return;
  }
  const mod = event.ctrlKey || event.metaKey;
  if (mod && event.shiftKey && event.code === 'KeyP') {
    scheduleShortcut(event, () => { paletteOpen.value = true; });
    return;
  }
  if (!mod || event.altKey || event.shiftKey) return;
  let action: (() => void) | null = null;
  switch (event.code) {
    case 'KeyB':
      action = () => toggleSidebar();
      break;
    case 'KeyJ':
      action = () => toggleOutput();
      break;
    case 'KeyI':
      action = () => toggleInspector();
      break;
    case 'Comma':
      action = () => { settingsOpen.value = true; };
      break;
    default:
      // Deliberately do not intercept Ctrl+W/Q/S/T/N, zoom, refresh or other browser-reserved keys.
      return;
  }
  scheduleShortcut(event, action);
}

function onResize(): void {
  updateViewport();
}

function onBeforeUnload(event: BeforeUnloadEvent): void {
  if (isBusyForReload()) {
    event.preventDefault();
    event.returnValue = '';
  }
}

function onVisibilityChange(): void {
  if (document.visibilityState === 'hidden') {
    log('info', 'Page hidden at ' + new Date().toISOString() + ' · background throttling may pause UI drawing (heartbeat continues while the page is allowed to run).');
  } else {
    log('info', 'Page visible again at ' + new Date().toISOString());
    updateViewport();
  }
}

function applyDocumentLanguage(): void {
  document.documentElement.lang = settings.locale === 'zh' ? 'zh-CN' : 'en';
  document.title = t('app.title');
}

watch(() => settings.locale, () => applyDocumentLanguage());
watch(activePage, () => {
  // Icon-rail navigation leaves the sidebar open/closed state untouched (desktop and narrow drawer);
  // tabs, shortcuts, palette, sidebar items and workbench actions still yield the narrow drawer.
  if (shouldAutoCloseDrawer(viewport.narrow, settings.sidebarOpen, getLastNavigationSource())) toggleSidebar(false);
});

onMounted(async () => {
  applyDocumentLanguage();
  window.addEventListener('resize', onResize, { passive: true });
  window.addEventListener('keydown', onGlobalKeydown);
  window.addEventListener('beforeunload', onBeforeUnload);
  document.addEventListener('visibilitychange', onVisibilityChange);
  updateViewport();
  initPwa();
  await initialize();
});

onBeforeUnmount(() => {
  window.removeEventListener('resize', onResize);
  window.removeEventListener('keydown', onGlobalKeydown);
  window.removeEventListener('beforeunload', onBeforeUnload);
  document.removeEventListener('visibilitychange', onVisibilityChange);
});
</script>

<style scoped>
.app-shell {
  height: 100%;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg);
  color: var(--text);
}
.workbench-theme-scope {
  flex: 1 1 auto;
  min-height: 0;
  display: flex;
  flex-direction: column;
  overflow: hidden;
  background: var(--bg);
  color: var(--text);
}
.app-banners { flex: 0 0 auto; position: relative; z-index: 39; }
.app-banner {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  padding: 5px 12px;
  min-height: 32px;
  font-size: var(--fs-sm);
  line-height: 1.4;
  background: var(--panel-tint);
  border-bottom: 1px solid var(--border);
}
.app-banner.warn { background: var(--warn-bg); color: var(--warn); }
.app-banner.install { background: var(--panel-accent); }
.app-banner .grow { min-width: 160px; flex: 1 1 200px; }
.app-body { flex: 1 1 auto; min-height: 0; display: flex; overflow: hidden; position: relative; }
.main-col { flex: 1 1 auto; min-width: 0; min-height: 0; display: flex; flex-direction: column; overflow: hidden; }
.view-host { flex: 1 1 auto; min-height: 0; position: relative; overflow: hidden; background: var(--bg); }
.tabbar {
  height: var(--tabs-h);
  min-height: var(--tabs-h);
  flex: 0 0 auto;
  display: flex;
  align-items: stretch;
  background: var(--panel);
  border-bottom: 1px solid var(--border);
  z-index: 10;
}
.tabs-scroll { flex: 1 1 auto; min-width: 0; display: flex; align-items: stretch; overflow-x: auto; overflow-y: hidden; scrollbar-width: thin; }
.tab { display: flex; align-items: center; position: relative; border-right: 1px solid var(--border-soft); background: var(--panel); color: var(--weak); max-width: 230px; flex: 0 0 auto; }
.tab:hover { color: var(--text); }
.tab.active { background: var(--bg); color: var(--text); }
.tab.active::after { content: ''; position: absolute; left: 0; right: 0; bottom: -1px; height: 2px; background: var(--accent); z-index: 1; }
.tab-btn { display: flex; align-items: center; gap: 6px; height: 100%; min-width: 0; border: none; background: transparent; color: inherit; padding: 0 5px 0 10px; font-size: var(--fs-sm); font-weight: 560; }
.tab.active .tab-btn .app-icon { color: var(--accent); }
.tab-title { max-width: 148px; }
.tab-count { display: inline-flex; align-items: center; justify-content: center; min-width: 16px; height: 16px; padding: 0 4px; border-radius: 8px; background: var(--panel-accent); color: var(--accent); font-size: 10px; font-weight: 650; }
.tab-rec-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--accent); animation: tabPulse 1.2s infinite; }
@keyframes tabPulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.35; } }
.tab-close { display: inline-flex; align-items: center; justify-content: center; width: 22px; height: 22px; flex: 0 0 auto; margin-right: 4px; border: none; border-radius: 4px; background: transparent; color: var(--weak); }
.tab-close:hover { background: var(--hover-bg); color: var(--text); }
.tabbar-actions { display: flex; align-items: center; gap: 2px; flex: 0 0 auto; padding: 0 5px; border-left: 1px solid var(--border-soft); }
.sidebar-backdrop { position: fixed; inset: var(--topbar-h) 0 var(--status-h) var(--activity-w); background: rgba(0, 0, 0, 0.3); z-index: 44; }
@media (max-width: 700px) {
  .sidebar-backdrop { left: 46px; }
}
.boot-splash { height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; color: var(--weak); }
.boot-splash strong { font-size: var(--fs-lg); letter-spacing: -0.01em; color: var(--text); }
@media (max-width: 800px) {
  .tab { max-width: 168px; }
  .tab-title { max-width: 100px; }
  .tab-count { display: none; }
}
@media (max-width: 560px) {
  .tab { max-width: 128px; }
  .tab-title { max-width: 68px; }
  .app-banner { padding: 5px 8px; font-size: var(--fs-xs); }
}
@media (prefers-reduced-motion: reduce) {
  .tab-rec-dot { animation: none; }
}
</style>
