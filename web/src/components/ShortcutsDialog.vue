<template>
  <BaseModal :open="open" :title="t('shortcuts.title')" testid="shortcuts-dialog" @close="emit('close')">
    <p class="muted small mb-12">{{ t('shortcuts.subtitle') }}</p>
    <div class="table-wrap">
      <table class="data">
        <thead><tr><th>{{ t('common.enabled') }}</th><th>{{ t('shortcuts.title') }}</th><th></th></tr></thead>
        <tbody>
          <tr v-for="row in rows" :key="row.key">
            <td><kbd>{{ row.keys }}</kbd></td>
            <td>{{ t(row.label) }}</td>
            <td><span v-if="row.reserved" class="badge warn">{{ t('shortcuts.browserReserved') }}</span></td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="callout warn small mt-12">
      <AppIcon name="warning" :size="16" />
      <span>{{ t('shortcuts.noteBrowser') }}</span>
    </div>
    <template #footer>
      <button type="button" class="btn primary" data-autofocus @click="emit('close')">{{ t('shortcuts.close') }}</button>
    </template>
  </BaseModal>
</template>

<script setup lang="ts">
import BaseModal from './BaseModal.vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';

defineProps<{ open: boolean }>();
const emit = defineEmits<{ (e: 'close'): void }>();
const rows = [
  { key: 'palette', keys: 'Ctrl+Shift+P', label: 'shortcuts.commandPalette', reserved: true },
  { key: 'sidebar', keys: 'Ctrl+B', label: 'shortcuts.sidebar', reserved: false },
  { key: 'output', keys: 'Ctrl+J', label: 'shortcuts.output', reserved: false },
  { key: 'settings', keys: 'Ctrl+,', label: 'shortcuts.settings', reserved: false },
  { key: 'inspector', keys: 'Ctrl+I', label: 'shortcuts.inspector', reserved: false },
  { key: 'tutorial', keys: 'F1', label: 'shortcuts.tutorial', reserved: true },
  { key: 'escape', keys: 'Esc', label: 'shortcuts.escape', reserved: false },
  { key: 'arrows', keys: '← ↑ → ↓', label: 'shortcuts.arrow', reserved: false },
  { key: 'theme', keys: 'Ctrl+K Ctrl+T', label: 'theme.title', reserved: false }
];
</script>
