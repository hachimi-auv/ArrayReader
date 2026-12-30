<template>
  <Teleport to="body">
    <div v-if="paletteOpen" class="palette-backdrop" data-testid="command-palette" @mousedown.self="close">
      <section class="palette" role="dialog" aria-modal="true" :aria-label="t('palette.commands')">
        <div class="palette-input-row">
          <AppIcon name="search" :size="17" />
          <input
            ref="inputRef"
            v-model="query"
            class="palette-input"
            type="text"
            role="combobox"
            aria-autocomplete="list"
            :aria-expanded="true"
            :aria-controls="'palette-list'"
            :placeholder="t('palette.placeholder')"
            :aria-label="t('palette.placeholder')"
            autocomplete="off"
            spellcheck="false"
            data-testid="palette-input"
            @keydown="onKeydown"
          />
          <kbd>Esc</kbd>
        </div>
        <div id="palette-list" class="palette-list" role="listbox">
          <template v-for="section in sections" :key="section.id">
            <div class="palette-section">{{ section.label }}</div>
            <button
              v-for="(cmd, idx) in section.items"
              :id="'palette-item-' + cmd.id"
              :key="cmd.id"
              type="button"
              role="option"
              class="palette-item"
              :class="{ active: activeIndex === flatIndex(section, idx), disabled: !isCommandEnabled(cmd) }"
              :aria-selected="activeIndex === flatIndex(section, idx)"
              :data-testid="'palette-item-' + cmd.id"
              @mousemove="activeIndex = flatIndex(section, idx)"
              @click="run(cmd)"
            >
              <span class="palette-icon"><AppIcon :name="iconFor(cmd.group)" :size="15" /></span>
              <span class="palette-label ellipsis">{{ commandLabel(cmd) }}</span>
              <span class="palette-group muted xs">{{ groupLabel(cmd.group) }}</span>
              <kbd v-if="cmd.shortcut">{{ cmd.shortcut }}</kbd>
              <span v-if="!isCommandEnabled(cmd)" class="badge warn">{{ t('common.disabled') }}</span>
            </button>
          </template>
          <div v-if="sections.length === 0" class="empty-state compact" data-testid="palette-empty">
            <AppIcon name="search" :size="24" />
            <span>{{ t('palette.empty') }}</span>
          </div>
        </div>
        <div class="palette-hint">
          <span>{{ t('palette.hint') }}</span>
          <span class="muted xs">{{ sections.length ? flat.length + ' ' + t('palette.commands') : '' }}</span>
        </div>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';
import {
  COMMANDS, commandLabel, executeCommand, isCommandEnabled, searchCommands, type AppCommand, type CommandGroup
} from '../app/commands';
import { paletteOpen } from '../app/ui';

interface PaletteSection { id: string; label: string; items: AppCommand[] }

const RECENT_KEY = 'arrayreader.web.v1.paletteRecent';
const query = ref('');
const activeIndex = ref(0);
const inputRef = ref<HTMLInputElement | null>(null);
let recentIds: string[] = loadRecent();

function loadRecent(): string[] {
  try {
    const raw = localStorage.getItem(RECENT_KEY);
    const parsed = raw ? (JSON.parse(raw) as unknown) : [];
    if (Array.isArray(parsed)) return parsed.filter((x): x is string => typeof x === 'string').slice(0, 8);
  } catch {
    // ignore malformed local palette history
  }
  return [];
}
function storeRecent(cmd: AppCommand): void {
  recentIds = [cmd.id, ...recentIds.filter((id) => id !== cmd.id)].slice(0, 8);
  try {
    localStorage.setItem(RECENT_KEY, JSON.stringify(recentIds));
  } catch {
    // ignore storage failures
  }
}

const sections = computed<PaletteSection[]>(() => {
  const q = query.value.trim();
  if (q) {
    return [{ id: 'commands', label: t('palette.commands'), items: searchCommands(q) }];
  }
  const out: PaletteSection[] = [];
  const recent = recentIds
    .map((id) => COMMANDS.find((c) => c.id === id))
    .filter((c): c is AppCommand => Boolean(c));
  if (recent.length) out.push({ id: 'recent', label: t('palette.recent'), items: recent });
  const pages = COMMANDS.filter((c) => c.group === 'go');
  if (pages.length) out.push({ id: 'pages', label: t('palette.navigate'), items: pages });
  const others = COMMANDS.filter((c) => c.group !== 'go');
  if (others.length) out.push({ id: 'commands', label: t('palette.commands'), items: others });
  return out;
});
const flat = computed(() => sections.value.flatMap((s) => s.items));

function flatIndex(section: PaletteSection, index: number): number {
  let base = 0;
  for (const s of sections.value) {
    if (s.id === section.id) return base + index;
    base += s.items.length;
  }
  return index;
}

const groupLabels: Record<CommandGroup, string> = {
  file: 'menu.file', edit: 'menu.edit', view: 'menu.view', device: 'menu.device',
  simulate: 'menu.simulate', go: 'menu.go', help: 'menu.help'
};
function groupLabel(group: CommandGroup): string {
  return t(groupLabels[group] as Parameters<typeof t>[0]);
}
const groupIcons: Record<CommandGroup, string> = {
  file: 'folder', edit: 'edit', view: 'eye', device: 'plug', simulate: 'wave', go: 'arrowRight', help: 'help'
};
function iconFor(group: CommandGroup): string {
  return groupIcons[group] ?? 'dot';
}

function close(): void {
  paletteOpen.value = false;
}
async function run(cmd: AppCommand): Promise<void> {
  storeRecent(cmd);
  close();
  await executeCommand(cmd);
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    close();
    return;
  }
  if (event.key === 'ArrowDown') {
    event.preventDefault();
    if (flat.value.length) activeIndex.value = (activeIndex.value + 1) % flat.value.length;
    scrollActive();
    return;
  }
  if (event.key === 'ArrowUp') {
    event.preventDefault();
    if (flat.value.length) activeIndex.value = (activeIndex.value - 1 + flat.value.length) % flat.value.length;
    scrollActive();
    return;
  }
  if (event.key === 'Enter') {
    event.preventDefault();
    const cmd = flat.value[activeIndex.value];
    if (cmd) void run(cmd);
  }
}
function scrollActive(): void {
  const cmd = flat.value[activeIndex.value];
  if (!cmd) return;
  void nextTick(() => {
    const el = document.getElementById('palette-item-' + cmd.id);
    el?.scrollIntoView({ block: 'nearest' });
  });
}

watch(query, () => {
  activeIndex.value = 0;
});
watch(paletteOpen, async (open) => {
  if (open) {
    query.value = '';
    activeIndex.value = 0;
    recentIds = loadRecent();
    document.body.classList.add('modal-open');
    await nextTick();
    inputRef.value?.focus();
  } else {
    document.body.classList.remove('modal-open');
  }
});
onBeforeUnmount(() => {
  document.body.classList.remove('modal-open');
});
</script>

<style scoped>
.palette-backdrop {
  position: fixed;
  inset: 0;
  z-index: 1300;
  background: color-mix(in srgb, #000 32%, transparent);
  display: flex;
  align-items: flex-start;
  justify-content: center;
  padding: 64px 16px 24px;
}
.palette {
  width: min(680px, 100%);
  max-height: min(72vh, 620px);
  display: flex;
  flex-direction: column;
  background: var(--panel);
  color: var(--text);
  border: 1px solid var(--border);
  border-radius: var(--radius-lg);
  box-shadow: var(--shadow-pop);
  overflow: hidden;
  animation: palette-in 0.12s ease-out;
}
@keyframes palette-in {
  from { opacity: 0; transform: translateY(-6px) scale(0.99); }
  to { opacity: 1; transform: none; }
}
@media (prefers-reduced-motion: reduce) {
  .palette { animation: none; }
}
.palette-input-row {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 11px 13px;
  border-bottom: 1px solid var(--border-soft);
  color: var(--weak);
  flex: 0 0 auto;
}
.palette-input {
  flex: 1 1 auto;
  min-width: 0;
  border: none;
  outline: none;
  background: transparent;
  color: var(--text);
  font-size: var(--fs-lg);
  font-family: var(--font-sans);
  padding: 2px 0;
}
.palette-input::placeholder { color: var(--weak); opacity: 0.8; }
.palette-list {
  overflow-y: auto;
  padding: 6px;
  min-height: 80px;
  flex: 1 1 auto;
}
.palette-section {
  padding: 8px 9px 4px;
  font-size: var(--fs-xs);
  font-weight: 650;
  color: var(--weak);
  letter-spacing: 0.03em;
  text-transform: uppercase;
}
.palette-item {
  display: flex;
  align-items: center;
  gap: 9px;
  width: 100%;
  text-align: left;
  padding: 8px 9px;
  border: 1px solid transparent;
  border-radius: var(--radius);
  background: transparent;
  color: var(--text);
  font-size: var(--fs-sm);
  min-height: 36px;
}
.palette-item.active {
  background: var(--panel-accent);
  border-color: color-mix(in srgb, var(--accent) 32%, var(--border));
}
.palette-item.disabled { opacity: 0.62; }
.palette-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  flex: 0 0 auto;
  border-radius: 6px;
  background: var(--panel-soft);
  color: var(--accent);
}
.palette-label { flex: 1 1 auto; min-width: 0; font-weight: 520; }
.palette-group { flex: 0 0 auto; }
.palette-hint {
  display: flex;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 12px;
  border-top: 1px solid var(--border-soft);
  background: var(--panel-soft);
  font-size: var(--fs-xs);
  color: var(--weak);
  flex: 0 0 auto;
}
.empty-state.compact { padding: 24px 10px; }
@media (max-width: 560px) {
  .palette-backdrop { padding: 18px 8px 12px; }
  .palette-group { display: none; }
}
</style>
