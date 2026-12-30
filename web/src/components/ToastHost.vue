<template>
  <div class="toast-host" :class="{ compact, elevated }" role="status" aria-live="polite" aria-atomic="false" data-testid="toast-host">
    <TransitionGroup name="toast-list">
      <div v-for="item in visibleToasts" :key="item.id" class="toast" :class="item.kind" role="status" data-testid="toast-item">
        <span v-if="compact && hiddenCount > 0" class="toast-more" data-testid="toast-more">+{{ hiddenCount }}</span>
        <AppIcon
          :name="item.kind === 'error' ? 'alertCircle' : item.kind === 'warn' ? 'warning' : item.kind === 'ok' ? 'checkCircle' : 'info'"
          :size="16"
        />
        <span class="grow">{{ item.text }}</span>
        <button type="button" class="icon-btn toast-close" :aria-label="t('common.close')" @click="dismissToast(item.id)">
          <AppIcon name="close" :size="14" />
        </button>
      </div>
    </TransitionGroup>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import AppIcon from './AppIcon.vue';
import { dismissToast, toasts, viewport } from '../app/ui';
import { t } from '../i18n';

// On short/narrow screens (e.g. 520×360) merge advice into a single compact toast so the heatmap and stop controls stay usable.
const compact = computed(() => viewport.short || viewport.width < 640);
const visibleToasts = computed(() => (compact.value ? toasts.slice(-1) : toasts));
const hiddenCount = computed(() => (compact.value ? Math.max(0, toasts.length - 1) : 0));
// Non-critical (info/ok) toasts sit below modal dialogs so they can never cover dialog actions.
// Errors and warnings stay above dialogs; toast content itself is click-through except the close button.
const elevated = computed(() => toasts.some((item) => item.kind === 'error' || item.kind === 'warn'));
</script>

<style scoped>
.toast-close {
  width: 22px;
  height: 22px;
  margin: -2px -3px 0 0;
  flex: 0 0 auto;
}
.toast-list-enter-active,
.toast-list-leave-active {
  transition: opacity 0.16s ease, transform 0.16s ease;
}
.toast-list-enter-from,
.toast-list-leave-to {
  opacity: 0;
  transform: translateY(6px);
}
</style>
