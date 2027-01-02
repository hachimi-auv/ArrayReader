<template>
  <div class="toast-host" :class="{ compact, 'heatmap-dock': heatmapDock, elevated }" role="status" aria-live="polite" aria-atomic="false" data-testid="toast-host">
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
import { activeTab, dismissToast, toasts, viewport, visibleToastsForBoard } from '../app/ui';
import { activeBoard } from '../app/workbench';
import { t } from '../i18n';

// On short/narrow screens (e.g. 520×360) merge advice into a single compact toast so the heatmap and stop controls stay usable.
// The heatmap page also docks the latest message into the status-bar strip on desktop: a tall toast stack at the
// bottom-right otherwise covers the timeline buttons, inspector and lower hints (rework 01 acceptance evidence).
// 短/窄屏（如 520×360）合并为单条紧凑提示，避免遮挡热图与停止控件；热图页桌面也把最新提示停靠到状态栏条，
// 因为右下角堆叠的提示会盖住时间轴按钮、检查器和下方提示（返修 01 验收证据）。
const onHeatmap = computed(() => activeTab.value.page === 'heatmap');
const compact = computed(() => viewport.short || viewport.width < 640 || onHeatmap.value);
const heatmapDock = computed(() => onHeatmap.value && !viewport.short && viewport.width >= 640);
// Board-scoped session/success hints are only visible on their owning board; switching boards (or an old async task
// finishing after a switch) can never leave the old board's success hint on the new board.
// 板级会话/成功提示仅在所属板显示；切换板或旧异步任务结束后，旧板成功提示不会留在新板。
const scopedBoardId = computed(() => activeBoard.value?.id ?? null);
const boardScopedToasts = computed(() => visibleToastsForBoard(toasts, scopedBoardId.value));
const visibleToasts = computed(() => (compact.value ? boardScopedToasts.value.slice(-1) : boardScopedToasts.value));
const hiddenCount = computed(() => (compact.value ? Math.max(0, boardScopedToasts.value.length - 1) : 0));
// Non-critical (info/ok) toasts sit below modal dialogs so they can never cover dialog actions.
// Errors and warnings stay above dialogs; toast content itself is click-through except the close button.
const elevated = computed(() => boardScopedToasts.value.some((item) => item.kind === 'error' || item.kind === 'warn'));
</script>

<style scoped>
/* Desktop heatmap: dock the compact strip in the main status-bar strip. When the sidebar is laid out
   (>=980px), start right of activity bar + sidebar so the sidebar's bottom card is not covered either. */
.toast-host.heatmap-dock {
  left: 60px;
  max-width: min(360px, calc(100vw - 80px));
}
@media (min-width: 980px) {
  .toast-host.heatmap-dock {
    left: calc(var(--activity-w, 52px) + var(--sidebar-w, 288px) + 12px);
    max-width: min(420px, calc(100vw - var(--activity-w, 52px) - var(--sidebar-w, 288px) - 24px));
  }
}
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
