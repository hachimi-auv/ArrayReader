<template>
  <header class="topbar" role="banner">
    <div class="brand no-select" :title="t('app.title')" @click="openPage('welcome')">
      <span class="brand-mark"><AppIcon name="brand" :size="22" :stroke-width="2" /></span>
      <span class="brand-text">ArrayReader</span>
      <span class="brand-web">WEB</span>
    </div>

    <nav v-if="!compact" class="menubar" role="menubar" :aria-label="t('app.title')" @keydown="onMenubarKeydown">
      <div v-for="group in groups" :key="group.id" class="menu-root" role="none">
        <button
          :id="'menu-btn-' + group.id"
          type="button"
          class="menu-trigger"
          role="menuitem"
          aria-haspopup="menu"
          :aria-expanded="openGroup === group.id"
          :aria-controls="'menu-' + group.id"
          :data-testid="'menu-' + group.id"
          @click.stop="toggleGroup(group.id)"
          @mouseenter="onTriggerHover(group.id)"
          @keydown.arrow-down.prevent="openAndFocus(group.id)"
          @keydown.enter.prevent="openAndFocus(group.id)"
          @keydown.space.prevent="openAndFocus(group.id)"
        >
          {{ t(group.labelKey) }}
        </button>
        <div
          v-if="openGroup === group.id"
          :id="'menu-' + group.id"
          class="menu-dropdown"
          role="menu"
          :aria-labelledby="'menu-btn-' + group.id"
          @click.stop
        >
          <template v-for="cmd in commandsFor(group.id)" :key="cmd.id">
            <button
              type="button"
              class="menu-item"
              role="menuitem"
              :disabled="!isEnabled(cmd)"
              :data-testid="'cmd-' + cmd.id"
              @click="runCommand(cmd)"
            >
              <span class="menu-label">{{ commandLabel(cmd) }}</span>
              <kbd v-if="cmd.shortcut">{{ cmd.shortcut }}</kbd>
            </button>
          </template>
        </div>
      </div>
    </nav>
    <button v-else type="button" class="icon-btn mobile-menu-btn" :aria-label="t('app.name')" data-testid="mobile-menu" @click.stop="mobileMenuOpen = !mobileMenuOpen">
      <AppIcon name="menu" :size="20" />
    </button>

    <button type="button" class="command-search no-select" data-testid="command-search" :title="t('top.search')" @click="openPalette">
      <AppIcon name="search" :size="15" />
      <span class="command-search-text">{{ t('top.search') }}</span>
    </button>

    <div class="top-right no-select">
      <span class="badge source-badge" :class="sourceBadge.class" data-testid="source-badge">
        <AppIcon :name="sourceBadge.icon" :size="12" />
        {{ sourceBadge.label }}
      </span>
      <div class="target-picker">
        <button type="button" class="target-btn" :title="t('top.target')" data-testid="target-picker" @click.stop="targetOpen = !targetOpen">
          <span class="muted target-label">{{ t('top.target') }}</span>
          <span class="target-value ellipsis">{{ targetLabel }}</span>
          <AppIcon name="chevronDown" :size="14" />
        </button>
        <div v-if="targetOpen" class="target-dropdown" role="menu" @click.stop>
          <div class="target-head">{{ t('top.target') }}</div>
          <button
            v-for="b in boards"
            :key="b.id"
            type="button"
            class="target-item"
            :class="{ active: targetMode === 'board' && selectedBoardId === b.id }"
            role="menuitem"
            @click="chooseBoard(b.id)"
          >
            <span class="state-dot" :class="b.state"></span>
            <span class="grow ellipsis">{{ b.label }}</span>
            <span class="badge" :class="b.sourceKind === 'sim' ? 'sim' : 'real'">{{ b.sourceKind === 'sim' ? t('common.simulated') : t('common.real') }}</span>
          </button>
          <button
            v-if="replay.active && replay.meta"
            type="button"
            class="target-item"
            :class="{ active: targetMode === 'replay' }"
            role="menuitem"
            @click="chooseReplay"
          >
            <AppIcon name="history" :size="14" />
            <span class="grow ellipsis">{{ replay.meta.name }}</span>
            <span class="badge replay">{{ replay.demo ? t('top.readonly') : t('top.replay') }}</span>
          </button>
          <div v-if="boards.length === 0 && !replay.active" class="target-empty">{{ t('boards.noCurrent') }}</div>
          <div class="target-actions">
            <button type="button" class="btn small" @click="chooseAddSim">＋ {{ t('sidebar.addSim') }}</button>
            <button type="button" class="btn small" @click="chooseOpenBoards">{{ t('menu.go.boards') }}</button>
          </div>
        </div>
      </div>
      <div class="layout-actions">
        <button type="button" class="icon-btn" :class="{ active: settings.sidebarOpen }" :title="t('top.toggleSidebar')" :aria-label="t('top.toggleSidebar')" :aria-pressed="settings.sidebarOpen" data-testid="toggle-sidebar" @click="toggleSidebar()">
          <AppIcon name="sidebar" :size="18" />
        </button>
        <button type="button" class="icon-btn" :class="{ active: settings.inspectorVisible }" :title="t('top.toggleInspector')" :aria-label="t('top.toggleInspector')" :aria-pressed="settings.inspectorVisible" data-testid="toggle-inspector" @click="toggleInspector()">
          <AppIcon name="inspector" :size="18" />
        </button>
        <button type="button" class="icon-btn" :class="{ active: settings.outputVisible }" :title="t('top.toggleOutput')" :aria-label="t('top.toggleOutput')" :aria-pressed="settings.outputVisible" data-testid="toggle-output" @click="toggleOutput()">
          <AppIcon name="output" :size="18" />
        </button>
      </div>
    </div>

    <div v-if="compact && mobileMenuOpen" class="mobile-menu-backdrop" @click.self="mobileMenuOpen = false">
      <div class="mobile-menu-sheet" role="dialog" aria-modal="true" :aria-label="t('app.name')">
        <div class="row between">
          <strong>{{ t('app.name') }}</strong>
          <button type="button" class="icon-btn" :aria-label="t('common.close')" @click="mobileMenuOpen = false"><AppIcon name="close" :size="18" /></button>
        </div>
        <div class="mobile-menu-search">
          <button type="button" class="command-search w-full" @click="mobileMenuOpen = false; openPalette()">
            <AppIcon name="search" :size="15" /><span>{{ t('top.search') }}</span>
          </button>
        </div>
        <div v-for="group in groups" :key="group.id" class="mobile-group">
          <div class="mobile-group-title">{{ t(group.labelKey) }}</div>
          <button
            v-for="cmd in commandsFor(group.id)"
            :key="cmd.id"
            type="button"
            class="mobile-item"
            :disabled="!isEnabled(cmd)"
            @click="runMobileCommand(cmd)"
          >
            <span>{{ commandLabel(cmd) }}</span>
            <kbd v-if="cmd.shortcut">{{ cmd.shortcut }}</kbd>
          </button>
        </div>
      </div>
    </div>
  </header>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';
import {
  openPage, paletteOpen, settings, toggleInspector, toggleOutput, toggleSidebar, viewport, activeTabId
} from '../app/ui';
import {
  boards, replay, selectedBoardId, targetMode, selectBoard, openReplayTarget, addSimBoard
} from '../app/workbench';
import {
  COMMANDS, commandLabel, executeCommand, isCommandEnabled, type AppCommand, type CommandGroup
} from '../app/commands';
import { openPage as _openPage } from '../app/ui';

const groups: Array<{ id: CommandGroup; labelKey: string }> = [
  { id: 'file', labelKey: 'menu.file' },
  { id: 'edit', labelKey: 'menu.edit' },
  { id: 'view', labelKey: 'menu.view' },
  { id: 'device', labelKey: 'menu.device' },
  { id: 'simulate', labelKey: 'menu.simulate' },
  { id: 'go', labelKey: 'menu.go' },
  { id: 'help', labelKey: 'menu.help' }
];

const openGroup = ref<CommandGroup | null>(null);
const mobileMenuOpen = ref(false);
const targetOpen = ref(false);
const compact = computed(() => viewport.width <= 900);

function commandsFor(group: CommandGroup): AppCommand[] {
  return COMMANDS.filter((c) => c.group === group);
}
function isEnabled(cmd: AppCommand): boolean {
  return isCommandEnabled(cmd);
}
function toggleGroup(group: CommandGroup): void {
  openGroup.value = openGroup.value === group ? null : group;
}
function onTriggerHover(group: CommandGroup): void {
  if (openGroup.value !== null && openGroup.value !== group) openGroup.value = group;
}
function focusFirstItem(group: CommandGroup): void {
  const menu = document.getElementById('menu-' + group) as HTMLElement | null;
  const first = menu?.querySelector<HTMLButtonElement>('button.menu-item:not([disabled])');
  first?.focus();
}
function openAndFocus(group: CommandGroup): void {
  openGroup.value = group;
  requestAnimationFrame(() => focusFirstItem(group));
}
async function runCommand(cmd: AppCommand): Promise<void> {
  openGroup.value = null;
  await executeCommand(cmd);
}
async function runMobileCommand(cmd: AppCommand): Promise<void> {
  mobileMenuOpen.value = false;
  await executeCommand(cmd);
}
function onMenubarKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    const current = openGroup.value;
    openGroup.value = null;
    if (current) (document.getElementById('menu-btn-' + current) as HTMLElement | null)?.focus();
    event.preventDefault();
    event.stopPropagation();
    return;
  }
  if (event.key === 'ArrowRight' || event.key === 'ArrowLeft') {
    const index = groups.findIndex((g) => g.id === openGroup.value);
    if (index < 0) return;
    const next = groups[(index + (event.key === 'ArrowRight' ? 1 : -1) + groups.length) % groups.length]!;
    event.preventDefault();
    openGroup.value = next.id;
    (document.getElementById('menu-btn-' + next.id) as HTMLElement | null)?.focus();
    requestAnimationFrame(() => focusFirstItem(next.id));
    return;
  }
  if (event.key === 'ArrowDown' && openGroup.value) {
    const menu = document.getElementById('menu-' + openGroup.value) as HTMLElement | null;
    const items = Array.from(menu?.querySelectorAll<HTMLButtonElement>('button.menu-item:not([disabled])') ?? []);
    if (items.length === 0) return;
    const current = items.indexOf(document.activeElement as HTMLButtonElement);
    event.preventDefault();
    items[(current + 1 + items.length) % items.length]?.focus();
    return;
  }
  if (event.key === 'ArrowUp' && openGroup.value) {
    const menu = document.getElementById('menu-' + openGroup.value) as HTMLElement | null;
    const items = Array.from(menu?.querySelectorAll<HTMLButtonElement>('button.menu-item:not([disabled])') ?? []);
    if (items.length === 0) return;
    const current = items.indexOf(document.activeElement as HTMLButtonElement);
    event.preventDefault();
    items[(current - 1 + items.length) % items.length]?.focus();
  }
}

function openPalette(): void {
  paletteOpen.value = true;
}

const sourceBadge = computed<{ label: string; class: string; icon: string }>(() => {
  if (targetMode.value === 'replay' && replay.active) {
    if (replay.demo) return { label: t('top.readonly'), class: 'replay', icon: 'lock' };
    return { label: t('top.replay'), class: 'replay', icon: 'history' };
  }
  const board = boards.find((b) => b.id === selectedBoardId.value) ?? boards[0];
  if (!board) return { label: t('top.offline'), class: '', icon: 'circle' };
  if (board.sourceKind === 'sim') return { label: t('common.simulated'), class: 'sim', icon: 'wave' };
  return { label: t('common.real'), class: 'real', icon: 'usb' };
});

const targetLabel = computed<string>(() => {
  if (targetMode.value === 'replay' && replay.meta) return replay.meta.name;
  const board = boards.find((b) => b.id === selectedBoardId.value) ?? boards[0];
  return board ? board.label : t('status.noBoard');
});

function chooseBoard(id: string): void {
  targetOpen.value = false;
  selectBoard(id);
}
function chooseReplay(): void {
  targetOpen.value = false;
  openReplayTarget();
}
function chooseOpenBoards(): void {
  targetOpen.value = false;
  openPage('boards');
}
async function chooseAddSim(): Promise<void> {
  targetOpen.value = false;
  await addSimBoard('l1');
}

function onDocumentClick(event: MouseEvent): void {
  const target = event.target as HTMLElement | null;
  if (!target?.closest('.menu-root')) openGroup.value = null;
  if (!target?.closest('.target-picker')) targetOpen.value = false;
}
function onGlobalKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    if (openGroup.value) {
      openGroup.value = null;
      event.stopPropagation();
    } else if (targetOpen.value) {
      targetOpen.value = false;
    } else if (mobileMenuOpen.value) {
      mobileMenuOpen.value = false;
    }
  }
}
onMounted(() => {
  document.addEventListener('click', onDocumentClick);
  document.addEventListener('keydown', onGlobalKeydown);
});
onBeforeUnmount(() => {
  document.removeEventListener('click', onDocumentClick);
  document.removeEventListener('keydown', onGlobalKeydown);
});
watch(activeTabId, () => {
  openGroup.value = null;
  targetOpen.value = false;
  mobileMenuOpen.value = false;
});
watch(() => viewport.width, (w) => {
  if (w > 900) mobileMenuOpen.value = false;
});
</script>

<style scoped>
.topbar {
  display: flex;
  align-items: center;
  gap: 6px;
  height: var(--topbar-h);
  min-height: var(--topbar-h);
  padding: 0 10px;
  background: var(--top);
  color: var(--text);
  border-bottom: 1px solid color-mix(in srgb, var(--border) 70%, transparent);
  user-select: none;
  z-index: 40;
  position: relative;
}
.brand {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 2px 7px 2px 3px;
  border-radius: var(--radius);
  cursor: pointer;
  flex: 0 0 auto;
}
.brand:hover { background: color-mix(in srgb, var(--panel) 32%, transparent); }
.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 28px;
  height: 28px;
  border-radius: 7px;
  background: color-mix(in srgb, var(--panel) 82%, transparent);
  color: var(--accent);
  border: 1px solid color-mix(in srgb, var(--border) 60%, transparent);
}
.brand-text {
  font-weight: 680;
  font-size: var(--fs-lg);
  letter-spacing: -0.015em;
}
.brand-web {
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.08em;
  padding: 1px 4px;
  border-radius: 3px;
  background: var(--accent);
  color: var(--on-accent);
  align-self: flex-start;
  margin-top: 2px;
}
.menubar {
  display: flex;
  align-items: stretch;
  height: 100%;
  margin-left: 4px;
}
.menu-root {
  position: relative;
  display: flex;
  align-items: center;
}
.menu-trigger {
  background: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius);
  padding: 4px 9px;
  font-size: var(--fs-sm);
  color: var(--text);
  height: 28px;
  white-space: nowrap;
}
.menu-trigger:hover,
.menu-trigger[aria-expanded='true'] {
  background: color-mix(in srgb, var(--panel) 62%, transparent);
  border-color: color-mix(in srgb, var(--border) 50%, transparent);
}
.menu-dropdown {
  position: absolute;
  top: calc(100% + 3px);
  left: 0;
  min-width: 260px;
  max-width: min(380px, 86vw);
  max-height: min(70vh, 560px);
  overflow: auto;
  background: var(--panel);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-pop);
  padding: 5px;
  z-index: 80;
  display: flex;
  flex-direction: column;
  gap: 1px;
}
.menu-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  width: 100%;
  text-align: left;
  padding: 6px 9px;
  border: none;
  background: transparent;
  border-radius: var(--radius-sm);
  font-size: var(--fs-sm);
  color: var(--text);
  min-height: 29px;
}
.menu-item:hover:not(:disabled),
.menu-item:focus-visible {
  background: var(--hover-bg);
}
.menu-item:disabled {
  color: var(--weak);
  opacity: 0.55;
}
.menu-label { flex: 1; }
.menu-item kbd {
  font-size: 10px;
  opacity: 0.85;
}
.command-search {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  margin: 0 auto;
  min-width: min(300px, 28vw);
  max-width: 420px;
  height: 28px;
  padding: 0 14px;
  border-radius: 999px;
  border: 1px solid color-mix(in srgb, var(--border) 80%, var(--panel));
  background: color-mix(in srgb, var(--panel) 92%, transparent);
  color: var(--weak);
  font-size: var(--fs-sm);
  box-shadow: 0 1px 2px rgba(0, 0, 0, 0.06);
}
.command-search:hover {
  border-color: var(--accent);
  color: var(--text);
  background: var(--panel);
}
.command-search-text {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.top-right {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-left: auto;
  flex: 0 0 auto;
}
.source-badge {
  background: color-mix(in srgb, var(--panel) 88%, transparent);
  border-color: color-mix(in srgb, var(--border) 70%, transparent);
}
.state-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--weak);
  flex: 0 0 auto;
}
.state-dot.acquiring, .state-dot.single { background: var(--ok); }
.state-dot.idle { background: var(--ok); }
.state-dot.starting, .state-dot.handshaking { background: var(--warn); }
.state-dot.session_lost, .state-dot.error, .state-dot.rejected { background: var(--error); }
.target-picker { position: relative; }
.target-btn {
  display: flex;
  align-items: center;
  gap: 6px;
  height: 28px;
  max-width: 280px;
  padding: 0 8px;
  border-radius: var(--radius);
  border: 1px solid transparent;
  background: transparent;
  color: var(--text);
  font-size: var(--fs-sm);
}
.target-btn:hover { background: color-mix(in srgb, var(--panel) 55%, transparent); }
.target-label { font-size: var(--fs-xs); }
.target-value { font-weight: 600; max-width: 180px; }
.target-dropdown {
  position: absolute;
  right: 0;
  top: calc(100% + 5px);
  width: 320px;
  max-width: 88vw;
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-pop);
  padding: 6px;
  z-index: 85;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.target-head {
  font-size: var(--fs-xs);
  color: var(--weak);
  padding: 4px 7px 3px;
  font-weight: 600;
}
.target-item {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  min-height: 32px;
  padding: 5px 7px;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text);
  text-align: left;
  font-size: var(--fs-sm);
}
.target-item:hover { background: var(--hover-bg); }
.target-item.active { background: var(--panel-accent); border-color: color-mix(in srgb, var(--accent) 26%, var(--border)); }
.target-empty { padding: 8px 7px; font-size: var(--fs-xs); color: var(--weak); }
.target-actions {
  display: flex;
  gap: 6px;
  padding: 6px 4px 2px;
  border-top: 1px solid var(--border-soft);
  margin-top: 4px;
}
.layout-actions { display: flex; align-items: center; gap: 1px; }
.layout-actions .icon-btn { width: 27px; height: 27px; }
.layout-actions .icon-btn.active { background: color-mix(in srgb, var(--panel) 62%, transparent); color: var(--accent); }
.mobile-menu-btn { color: var(--text); }
.mobile-menu-backdrop {
  position: fixed;
  inset: 0;
  z-index: 900;
  background: color-mix(in srgb, #000 40%, transparent);
  display: flex;
  justify-content: flex-start;
}
.mobile-menu-sheet {
  width: min(340px, 90vw);
  height: 100%;
  overflow: auto;
  background: var(--panel);
  color: var(--text);
  padding: 12px;
  box-shadow: var(--shadow-pop);
}
.mobile-menu-search { margin: 10px 0; }
.mobile-menu-search .command-search { margin: 0; max-width: none; width: 100%; }
.mobile-group { margin-top: 12px; }
.mobile-group-title {
  font-size: var(--fs-xs);
  font-weight: 650;
  color: var(--weak);
  padding: 4px 7px;
}
.mobile-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  min-height: 34px;
  padding: 6px 7px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  text-align: left;
  font-size: var(--fs-sm);
  color: var(--text);
}
.mobile-item:hover:not(:disabled) { background: var(--hover-bg); }
.mobile-item:disabled { opacity: 0.5; }

@media (max-width: 1180px) {
  .command-search { min-width: 190px; }
  .command-search-text { max-width: 150px; }
  .target-label { display: none; }
  .target-value { max-width: 130px; }
}
@media (max-width: 1080px) {
  .brand-text { display: none; }
  .command-search-text { max-width: 110px; }
}
@media (max-width: 900px) {
  .topbar { gap: 3px; padding: 0 6px; }
  .brand { padding-right: 2px; }
  .command-search { min-width: 0; width: 30px; padding: 0; border-radius: 8px; flex: 0 0 30px; }
  .command-search-text { display: none; }
  .source-badge { padding: 1px 5px; }
  .layout-actions .icon-btn:nth-child(2) { display: none; }
  .target-value { max-width: 110px; }
}
@media (max-width: 560px) {
  .brand-web { display: none; }
  .source-badge { display: none; }
  .target-value { max-width: 86px; }
  .layout-actions .icon-btn:nth-child(1) { display: none; }
}
</style>
