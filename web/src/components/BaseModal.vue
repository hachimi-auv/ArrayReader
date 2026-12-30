<template>
  <Teleport to="body">
    <div
      v-if="open"
      class="modal-backdrop"
      :data-testid="testid || 'modal-backdrop'"
      @mousedown.self="onBackdrop"
    >
      <section
        ref="dialogRef"
        class="modal"
        :class="[size, { 'modal-persistent': persistent }]"
        role="dialog"
        aria-modal="true"
        :aria-labelledby="titleId"
        tabindex="-1"
        @keydown="onKeydown"
      >
        <header class="modal-header">
          <div class="modal-title-wrap">
            <slot name="eyebrow" />
            <h2 :id="titleId">{{ title }}</h2>
          </div>
          <button
            v-if="!persistent"
            type="button"
            class="icon-btn"
            :aria-label="t('common.close')"
            :data-testid="testid ? testid + '-close' : undefined"
            @click="emit('close')"
          >
            <AppIcon name="close" :size="18" />
          </button>
        </header>
        <div class="modal-body" :class="bodyClass">
          <slot />
        </div>
        <footer v-if="$slots.footer" class="modal-footer">
          <slot name="footer" />
        </footer>
      </section>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';
import { baseModalOpenCount, getFocusable } from '../app/ui';

const props = withDefaults(
  defineProps<{
    open: boolean;
    title: string;
    size?: 'small' | 'wide' | '';
    persistent?: boolean;
    closeOnBackdrop?: boolean;
    testid?: string;
    bodyClass?: string;
  }>(),
  { size: '', persistent: false, closeOnBackdrop: true, testid: '', bodyClass: '' }
);
const emit = defineEmits<{ (e: 'close'): void }>();

const dialogRef = ref<HTMLElement | null>(null);
const titleId = 'modal-title-' + Math.random().toString(36).slice(2, 9);
let previousFocus: HTMLElement | null = null;
let countedOpen = false;
function setCounted(open: boolean): void {
  if (open === countedOpen) return;
  countedOpen = open;
  baseModalOpenCount.value = Math.max(0, baseModalOpenCount.value + (open ? 1 : -1));
}

function onBackdrop(): void {
  if (props.closeOnBackdrop && !props.persistent) emit('close');
}

function onKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape' && !props.persistent) {
    event.preventDefault();
    event.stopPropagation();
    emit('close');
    return;
  }
  if (event.key === 'Tab') {
    const list = getFocusable(dialogRef.value);
    if (list.length === 0) {
      event.preventDefault();
      return;
    }
    const first = list[0]!;
    const last = list[list.length - 1]!;
    if (event.shiftKey && (document.activeElement === first || document.activeElement === dialogRef.value)) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
  }
}

watch(
  () => props.open,
  async (open) => {
    setCounted(open);
    if (open) {
      previousFocus = document.activeElement as HTMLElement | null;
      await nextTick();
      const list = getFocusable(dialogRef.value);
      const preferred = dialogRef.value?.querySelector<HTMLElement>('[data-autofocus]');
      (preferred ?? list[0] ?? dialogRef.value)?.focus();
    } else if (previousFocus && document.contains(previousFocus)) {
      previousFocus.focus();
      previousFocus = null;
    }
  },
  // 'sync' keeps the shared modal counter accurate in the same tick as the close click:
  // an immediate keyboard shortcut must see the dialog as closed without waiting for a render flush.
  { immediate: true, flush: 'sync' }
);

onBeforeUnmount(() => {
  setCounted(false);
  if (previousFocus && document.contains(previousFocus)) previousFocus.focus();
});
</script>

<style scoped>
.modal-title-wrap {
  min-width: 0;
}
.modal-title-wrap h2 {
  line-height: 1.35;
}
</style>
