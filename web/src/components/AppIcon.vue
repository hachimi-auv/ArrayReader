<template>
  <svg
    class="app-icon"
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    :stroke-width="strokeWidth"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    focusable="false"
  >
    <path v-for="(d, i) in paths" :key="i" :d="d" :fill="filledNames.has(name) ? 'currentColor' : 'none'" />
  </svg>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import { ICON_PATHS } from './icons';

const props = withDefaults(defineProps<{ name: string; size?: number; strokeWidth?: number }>(), {
  size: 20,
  strokeWidth: 1.7
});
const paths = computed(() => ICON_PATHS[props.name] ?? ICON_PATHS.dot!);
const filledNames = new Set(['record', 'play', 'stop', 'dot']);
</script>

<style scoped>
.app-icon {
  display: inline-block;
  flex: 0 0 auto;
  vertical-align: middle;
}
</style>
