<template>
  <div v-if="themePicker.open" class="modal-backdrop theme-backdrop" @mousedown.self="onCancel">
    <section
      ref="dialogRef"
      class="modal theme-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="theme-picker-title"
      @keydown="onKeydown"
    >
      <header class="modal-header">
        <div>
          <h2 id="theme-picker-title">{{ t('theme.title') }}</h2>
          <p class="hint">{{ t('theme.hint') }}</p>
        </div>
        <button class="icon-btn" type="button" :aria-label="t('common.close')" @click="onCancel">
          <AppIcon name="close" :size="18" />
        </button>
      </header>
      <div class="modal-body theme-body">
        <div class="theme-grid" role="listbox" :aria-label="t('theme.title')" :aria-activedescendant="'theme-' + themePicker.locked">
          <button
            v-for="(theme, idx) in THEMES"
            :id="'theme-' + theme.id"
            :key="theme.id"
            type="button"
            role="option"
            class="theme-card"
            :class="{ active: themePicker.preview === theme.id, locked: themePicker.locked === theme.id }"
            :aria-selected="themePicker.locked === theme.id"
            :tabindex="themePicker.locked === theme.id ? 0 : -1"
            @mouseenter="onHover(theme.id)"
            @mouseleave="onLeave"
            @focus="onFocus(theme.id)"
            @click="onClick(theme.id)"
          >
            <span
              class="theme-swatch"
              :style="{
                background: theme.colors.panel,
                borderColor: theme.colors.border,
                color: theme.colors.text
              }"
            >
              <span class="swatch-top" :style="{ background: theme.colors.top }">
                <span class="swatch-dot" :style="{ background: theme.colors.accent }"></span>
                <span class="swatch-lines" :style="{ background: theme.colors.text }"></span>
              </span>
              <span class="swatch-main">
                <span class="swatch-nav" :style="{ background: theme.colors.nav, borderColor: theme.colors.border }"></span>
                <span class="swatch-content">
                  <span class="swatch-chart" :style="{ background: theme.colors.selected, borderColor: theme.colors.border }">
                    <span :style="{ background: theme.colors.accent, width: '56%' }"></span>
                    <span :style="{ background: theme.colors.ok, width: '78%' }"></span>
                    <span :style="{ background: theme.colors.warn, width: '38%' }"></span>
                  </span>
                  <span class="swatch-btn" :style="{ background: theme.colors.accent, color: theme.colors.onAccent }">{{ locale === 'en' ? 'Apply' : '应用' }}</span>
                </span>
              </span>
            </span>
            <span class="theme-meta">
              <span class="theme-name">{{ locale === 'en' ? theme.name_en : theme.name }}</span>
              <span class="theme-kind">{{ kindLabel(theme) }}</span>
            </span>
            <span v-if="themePicker.locked === theme.id" class="theme-check" aria-hidden="true">
              <AppIcon name="check" :size="14" />
            </span>
          </button>
        </div>
        <p v-if="reduceMotion" class="callout info small mt-12">{{ t('theme.reducedMotion') }}</p>
      </div>
      <footer class="modal-footer">
        <span class="left row gap-6">
          <span class="badge" v-if="themePicker.preview !== themePicker.original">{{ locale === 'en' ? 'Preview' : '预览中' }} · {{ themeName(themePicker.preview) }}</span>
          <span class="badge ok" v-else>{{ themeName(themePicker.locked) }}</span>
          <span class="muted xs hide-sm">{{ t('theme.applyShortcut') }}</span>
        </span>
        <button type="button" class="btn" data-testid="theme-cancel" @click="onCancel">{{ t('theme.cancel') }}</button>
        <button type="button" class="btn primary" data-testid="theme-apply" @click="onApply">{{ t('theme.apply') }}</button>
      </footer>
    </section>
  </div>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import AppIcon from './AppIcon.vue';
import { t, locale } from '../i18n';
import {
  applyThemePicker,
  cancelThemePicker,
  getFocusable,
  lockTheme,
  previewTheme,
  themeName,
  themePicker,
  toast
} from '../app/ui';
import { THEMES, type ThemeDef } from '../app/themes';

const dialogRef = ref<HTMLElement | null>(null);
const reduceMotion = ref(false);
let previousFocus: HTMLElement | null = null;

function kindLabel(theme: ThemeDef): string {
  if (locale.value === 'en') {
    if (theme.kind === 'hc-light') return 'High contrast light';
    if (theme.kind === 'hc-dark') return 'High contrast dark';
    return theme.kind === 'dark' ? 'Dark' : 'Light';
  }
  if (theme.kind === 'hc-light') return '高对比 · 浅';
  if (theme.kind === 'hc-dark') return '高对比 · 深';
  return theme.kind === 'dark' ? '深色' : '浅色';
}

async function onHover(id: string): Promise<void> {
  await previewTheme(id);
}
async function onFocus(id: string): Promise<void> {
  if (themePicker.preview !== id) await previewTheme(id);
}
async function onLeave(): Promise<void> {
  if (themePicker.preview !== themePicker.locked) await lockTheme(themePicker.locked);
}
async function onClick(id: string): Promise<void> {
  await lockTheme(id);
  const el = document.getElementById('theme-' + id);
  el?.focus();
}
async function onApply(): Promise<void> {
  await applyThemePicker();
  toast('ok', themeName(themePicker.locked), 2400);
}
async function onCancel(): Promise<void> {
  await cancelThemePicker();
}

function moveFocus(delta: number): void {
  const current = THEMES.findIndex((x) => x.id === themePicker.locked);
  const next = (current + delta + THEMES.length) % THEMES.length;
  const id = THEMES[next]!.id;
  const el = document.getElementById('theme-' + id);
  el?.focus();
  void previewTheme(id);
}

async function onKeydown(event: KeyboardEvent): Promise<void> {
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    await onCancel();
    return;
  }
  if (event.key === 'Enter') {
    event.preventDefault();
    await onApply();
    return;
  }
  if (event.key === 'ArrowRight' || event.key === 'ArrowDown') {
    event.preventDefault();
    moveFocus(1);
    return;
  }
  if (event.key === 'ArrowLeft' || event.key === 'ArrowUp') {
    event.preventDefault();
    moveFocus(-1);
    return;
  }
  if (event.key === 'Home') {
    event.preventDefault();
    const id = THEMES[0]!.id;
    document.getElementById('theme-' + id)?.focus();
    void previewTheme(id);
    return;
  }
  if (event.key === 'End') {
    event.preventDefault();
    const id = THEMES[THEMES.length - 1]!.id;
    document.getElementById('theme-' + id)?.focus();
    void previewTheme(id);
    return;
  }
  if (event.key === 'Tab') {
    const focusables = getFocusable(dialogRef.value);
    if (focusables.length === 0) return;
    const first = focusables[0]!;
    const last = focusables[focusables.length - 1]!;
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
}

let media: MediaQueryList | null = null;
function syncMedia(): void {
  reduceMotion.value = media?.matches ?? false;
}

watch(
  () => themePicker.open,
  async (open) => {
    if (open) {
      previousFocus = document.activeElement as HTMLElement | null;
      await nextTick();
      const el = document.getElementById('theme-' + themePicker.locked);
      (el ?? dialogRef.value)?.focus();
    } else if (previousFocus && document.contains(previousFocus)) {
      previousFocus.focus();
      previousFocus = null;
    }
  }
);

onMounted(() => {
  media = window.matchMedia('(prefers-reduced-motion: reduce)');
  syncMedia();
  media.addEventListener?.('change', syncMedia);
  if (themePicker.open) void nextTick(() => document.getElementById('theme-' + themePicker.locked)?.focus());
});
onBeforeUnmount(() => {
  media?.removeEventListener?.('change', syncMedia);
});
</script>

<style scoped>
.theme-modal {
  width: min(840px, 100%);
}
.hint {
  margin-top: 4px;
  color: var(--weak);
  font-size: var(--fs-xs);
  line-height: 1.5;
  max-width: 650px;
}
.theme-body {
  background: var(--bg);
}
.theme-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 11px;
}
@media (max-width: 800px) {
  .theme-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}
@media (max-width: 560px) {
  .theme-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
.theme-card {
  position: relative;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 7px;
  padding: 8px;
  border-radius: var(--radius);
  border: 2px solid var(--border-soft);
  background: var(--panel);
  text-align: left;
  transition: border-color 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease;
}
.theme-card:hover,
.theme-card:focus-visible {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 16%, transparent);
}
.theme-card.locked {
  border-color: var(--accent);
  box-shadow: 0 0 0 3px color-mix(in srgb, var(--accent) 20%, transparent);
}
.theme-swatch {
  display: flex;
  flex-direction: column;
  height: 92px;
  border-radius: 5px;
  border: 1px solid;
  overflow: hidden;
  pointer-events: none;
}
.swatch-top {
  height: 20px;
  display: flex;
  align-items: center;
  gap: 5px;
  padding: 0 6px;
}
.swatch-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.swatch-lines {
  height: 3px;
  width: 28px;
  border-radius: 2px;
  opacity: 0.45;
}
.swatch-main {
  flex: 1;
  display: flex;
  min-height: 0;
}
.swatch-nav {
  width: 18px;
  border-right: 1px solid;
  margin: 4px 0 4px 4px;
  border-radius: 2px;
}
.swatch-content {
  flex: 1;
  padding: 6px 6px 5px 8px;
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 5px;
}
.swatch-chart {
  border: 1px solid;
  border-radius: 3px;
  padding: 5px;
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-height: 32px;
}
.swatch-chart span {
  height: 5px;
  border-radius: 3px;
  display: block;
}
.swatch-btn {
  align-self: flex-end;
  font-size: 7px;
  padding: 1px 5px;
  border-radius: 3px;
  line-height: 1.4;
}
.theme-meta {
  display: flex;
  flex-direction: column;
  gap: 1px;
  padding: 0 1px;
  min-width: 0;
}
.theme-name {
  font-size: var(--fs-sm);
  font-weight: 600;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.theme-kind {
  font-size: var(--fs-xs);
  color: var(--weak);
}
.theme-check {
  position: absolute;
  top: 12px;
  right: 12px;
  width: 20px;
  height: 20px;
  border-radius: 50%;
  background: var(--accent);
  color: var(--on-accent);
  display: flex;
  align-items: center;
  justify-content: center;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.25);
}
.hide-sm {
  display: inline;
}
@media (max-width: 720px) {
  .hide-sm {
    display: none;
  }
}
</style>
