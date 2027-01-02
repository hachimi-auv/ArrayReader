<template>
  <div v-if="themePicker.open" class="modal-backdrop theme-backdrop" data-testid="theme-picker" @mousedown.self="onCancel">
    <section
      ref="dialogRef"
      class="modal theme-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="theme-picker-title"
      data-testid="theme-picker-dialog"
      @keydown="onKeydown"
    >
      <header class="modal-header">
        <div>
          <h2 id="theme-picker-title">{{ t('theme.title') }}</h2>
          <p class="hint">{{ t('theme.hint') }}</p>
        </div>
        <button class="icon-btn" type="button" :aria-label="t('common.close')" data-testid="theme-close" @click="onCancel">
          <AppIcon name="close" :size="18" />
        </button>
      </header>
      <div class="modal-body theme-body">
        <div
          ref="gridRef"
          class="theme-grid"
          role="listbox"
          :aria-label="t('theme.title')"
          :aria-activedescendant="'theme-' + themePicker.locked"
          @mousemove="onGridMove"
          @mouseleave="onGridLeave"
          @mouseenter="onGridEnter"
          @focusout="onGridFocusOut"
        >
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
            :data-theme-id="theme.id"
            :data-testid="'theme-card-' + theme.id"
            @focus="onCardFocus(theme.id)"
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
        <span class="left row gap-6 wrap">
          <span v-if="themePicker.preview !== themePicker.locked" class="badge" data-testid="theme-preview-badge">{{ t('theme.previewing', { name: themeName(themePicker.preview) }) }}</span>
          <span class="badge ok" data-testid="theme-locked-badge">{{ t('theme.locked') }} · {{ themeName(themePicker.locked) }}</span>
          <span class="muted xs hide-sm">{{ t('theme.applyShortcut') }}</span>
        </span>
        <button type="button" class="btn" data-testid="theme-cancel" @click="onCancel">{{ t('theme.cancel') }}</button>
        <button type="button" class="btn primary" data-testid="theme-apply" @click="onApply">{{ t('theme.applyNamed', { name: themeName(themePicker.locked) }) }}</button>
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
  restoreThemePicker,
  themeName,
  themePicker,
  toast
} from '../app/ui';
import { THEMES, THEME_HOVER_DELAY_MS, type ThemeDef } from '../app/themes';

const dialogRef = ref<HTMLElement | null>(null);
const gridRef = ref<HTMLElement | null>(null);
const reduceMotion = ref(false);
let previousFocus: HTMLElement | null = null;
let hoverTimer = 0;
let hoverId: string | null = null;
let leaveTimer = 0;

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

function clearPreviewTimer(): void {
  if (hoverTimer) {
    window.clearTimeout(hoverTimer);
    hoverTimer = 0;
  }
}
function cancelLeaveRestore(): void {
  if (leaveTimer) {
    window.clearTimeout(leaveTimer);
    leaveTimer = 0;
  }
}
function cancelPendingPreview(): void {
  clearPreviewTimer();
  cancelLeaveRestore();
  hoverId = null;
}

/**
 * Leaving the preview cards restores the locked theme, but waits a short beat so a click on Apply/Cancel
 * (which necessarily moves the pointer out of the grid) is not preceded by a view transition that could
 * swallow the click. A spurious mouseleave caused by the transition snapshot itself is filtered by coords.
 */
function scheduleLeaveRestore(): void {
  if (leaveTimer) return;
  leaveTimer = window.setTimeout(() => {
    leaveTimer = 0;
    if (themePicker.open) void restoreThemePicker();
  }, 90);
}

/** Hover / keyboard focus only previews, after a short dwell (80–120 ms) so a quick sweep responds once. */
function schedulePreview(id: string): void {
  if (!themePicker.open) return;
  if (hoverId === id) return;
  clearPreviewTimer();
  hoverId = id;
  if (themePicker.preview === id) return;
  hoverTimer = window.setTimeout(() => {
    hoverTimer = 0;
    hoverId = null;
    if (themePicker.open) void previewTheme(id);
  }, THEME_HOVER_DELAY_MS);
}

function onGridMove(event: MouseEvent): void {
  if (!themePicker.open) return;
  cancelLeaveRestore();
  const card = (event.target as HTMLElement | null)?.closest<HTMLElement>('.theme-card');
  // Moving across gaps inside the grid keeps the current preview; only leaving the grid restores the lock.
  if (!card) return;
  const id = card.dataset.themeId || card.id.replace(/^theme-/, '');
  if (id) schedulePreview(id);
}

function onGridEnter(): void {
  cancelLeaveRestore();
}

function onGridLeave(event: MouseEvent): void {
  // Chrome dispatches a spurious mouseleave (relatedTarget=HTML, coordinates still inside the grid) when
  // the View Transition snapshot starts. Ignore only that snapshot leave; a real leave onto the footer,
  // header or backdrop must still restore, even when a fast diagonal move coalesces the event coordinates
  // inside the grid rect (the window-level mousemove tracker below is the safety net for that case).
  const grid = gridRef.value;
  if (grid) {
    const r = grid.getBoundingClientRect();
    const inside = event.clientX >= r.left && event.clientX <= r.right && event.clientY >= r.top && event.clientY <= r.bottom;
    const related = event.relatedTarget as Node | null;
    const snapshotLeave = inside && (related === null || related === document.documentElement || related === document.body);
    if (snapshotLeave) return;
  }
  cancelPendingPreview();
  scheduleLeaveRestore();
}

/**
 * Safety net for the transition snapshot breaking the browser's hover chain: Chrome can mark the grid as
 * already left while a preview is active, so the later real exit may not fire mouseleave. Track real
 * moves against the grid bounds instead: outside the grid cancels a pending dwell and restores the locked
 * theme after the same short grace period; entering a card re-arms through onGridMove.
 */
function onWindowMove(event: MouseEvent): void {
  if (!themePicker.open) return;
  const grid = gridRef.value;
  const target = event.target as Node | null;
  const r = grid?.getBoundingClientRect();
  // During a native View Transition mousemove is dispatched with target <html>, so the target alone would
  // make a move across the cards look like leaving the grid. Coordinates remain real: treat the pointer as
  // inside when either the event target is inside the grid or (clientX, clientY) falls inside its rect.
  const insideByTarget = !!(grid && target && (grid === target || grid.contains(target)));
  const insideByCoords = !!(r && event.clientX >= r.left && event.clientX <= r.right && event.clientY >= r.top && event.clientY <= r.bottom);
  if (insideByTarget || insideByCoords) return;
  if (hoverId === null && themePicker.preview === themePicker.locked) return;
  clearPreviewTimer();
  hoverId = null;
  scheduleLeaveRestore();
}

/**
 * While a native View Transition runs Chrome hit-tests the snapshot layer and dispatches pointer events
 * with target <html>, so a real mouse click on Apply/Cancel/Close/a card/the backdrop during the ~280 ms
 * reveal would otherwise be silently lost (and "confirm during animation" would need a second click).
 * Re-route such clicks to the real control under the pointer. Native clicks on the dialog or backdrop are
 * left untouched, so a control is never activated twice.
 */
function onWindowClick(event: MouseEvent): void {
  if (!themePicker.open) return;
  const target = event.target as Element | null;
  if (target && target !== document.documentElement && target !== document.body) return;
  if (event.detail === 0 && event.clientX === 0 && event.clientY === 0) return;
  const { clientX: x, clientY: y } = event;
  const inRect = (el: Element | null): boolean => {
    if (!el) return false;
    const r = el.getBoundingClientRect();
    return x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
  };
  const hit = (testId: string): HTMLElement | null => {
    const el = document.querySelector<HTMLElement>('[data-testid="' + testId + '"]');
    return inRect(el) ? el : null;
  };
  const apply = hit('theme-apply');
  const cancel = hit('theme-cancel');
  const close = hit('theme-close');
  const card = Array.from(document.querySelectorAll<HTMLElement>('.theme-grid .theme-card')).find((el) => inRect(el)) ?? null;
  const insideDialog = inRect(document.querySelector<HTMLElement>('[data-testid="theme-picker-dialog"]'));
  if (apply) { event.preventDefault(); event.stopPropagation(); apply.click(); return; }
  if (cancel) { event.preventDefault(); event.stopPropagation(); cancel.click(); return; }
  if (close) { event.preventDefault(); event.stopPropagation(); close.click(); return; }
  if (!insideDialog) { event.preventDefault(); event.stopPropagation(); void cancelThemePicker(); return; }
  if (card) { event.preventDefault(); event.stopPropagation(); card.click(); }
}

function onGridFocusOut(event: FocusEvent): void {
  const next = event.relatedTarget as Node | null;
  if (next && gridRef.value?.contains(next)) return;
  cancelPendingPreview();
  scheduleLeaveRestore();
}

function onCardFocus(id: string): void {
  cancelLeaveRestore();
  // Opening the dialog focuses the locked card; no timer/wipe is scheduled when it is already shown.
  schedulePreview(id);
}

async function onClick(id: string): Promise<void> {
  cancelPendingPreview();
  await lockTheme(id);
  const el = document.getElementById('theme-' + id) as HTMLButtonElement | null;
  el?.focus();
  cancelPendingPreview();
}
async function onApply(): Promise<void> {
  cancelPendingPreview();
  const applied = await applyThemePicker();
  if (applied) toast('ok', themeName(themePicker.locked), 2400);
}
async function onCancel(): Promise<void> {
  cancelPendingPreview();
  await cancelThemePicker();
}

function moveFocus(delta: number): void {
  const current = THEMES.findIndex((x) => x.id === themePicker.locked);
  const next = (current + delta + THEMES.length) % THEMES.length;
  const id = THEMES[next]!.id;
  const el = document.getElementById('theme-' + id) as HTMLButtonElement | null;
  el?.focus();
  schedulePreview(id);
}

async function onKeydown(event: KeyboardEvent): Promise<void> {
  if (event.key === 'Escape') {
    event.preventDefault();
    event.stopPropagation();
    await onCancel();
    return;
  }
  const target = event.target as HTMLElement | null;
  const onButton = Boolean(target?.closest('button'));
  if (event.key === 'Enter') {
    // Native buttons (cards/close/Cancel/Apply) keep their own single activation; Enter elsewhere applies the lock.
    if (!onButton) {
      event.preventDefault();
      await onApply();
    }
    return;
  }
  if (event.key === ' ') {
    if (!onButton) event.preventDefault();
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
    const el = document.getElementById('theme-' + id) as HTMLButtonElement | null;
    el?.focus();
    schedulePreview(id);
    return;
  }
  if (event.key === 'End') {
    event.preventDefault();
    const id = THEMES[THEMES.length - 1]!.id;
    const el = document.getElementById('theme-' + id) as HTMLButtonElement | null;
    el?.focus();
    schedulePreview(id);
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
function focusAfterClose(): void {
  if (previousFocus && document.contains(previousFocus)) {
    previousFocus.focus();
  } else {
    // Settings closes when the theme picker opens, so its button is gone; return focus to the settings rail icon.
    const fallback = document.querySelector<HTMLElement>('[data-testid="activity-settings"]');
    if (fallback && fallback.offsetParent !== null) fallback.focus();
  }
  previousFocus = null;
}

watch(
  () => themePicker.open,
  async (open) => {
    cancelPendingPreview();
    if (open) {
      previousFocus = document.activeElement as HTMLElement | null;
      await nextTick();
      const el = document.getElementById('theme-' + themePicker.locked) as HTMLButtonElement | null;
      (el ?? dialogRef.value)?.focus();
    } else {
      focusAfterClose();
    }
  }
);

onMounted(() => {
  media = window.matchMedia('(prefers-reduced-motion: reduce)');
  syncMedia();
  media.addEventListener?.('change', syncMedia);
  window.addEventListener('mousemove', onWindowMove, true);
  window.addEventListener('click', onWindowClick, true);
  if (themePicker.open) void nextTick(() => document.getElementById('theme-' + themePicker.locked)?.focus());
});
onBeforeUnmount(() => {
  clearPreviewTimer();
  cancelLeaveRestore();
  media?.removeEventListener?.('change', syncMedia);
  window.removeEventListener('mousemove', onWindowMove, true);
  window.removeEventListener('click', onWindowClick, true);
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
