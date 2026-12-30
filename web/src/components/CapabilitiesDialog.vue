<template>
  <BaseModal :open="open" :title="t('capabilities.title')" size="wide" testid="capabilities-dialog" @close="emit('close')">
    <p class="muted small mb-12" data-testid="capabilities-subtitle">{{ t('capabilities.subtitle') }}</p>
    <div class="cap-grid" data-testid="capabilities-grid">
      <div
        v-for="row in view.rows"
        :key="row.key"
        class="cap-card panel-flat"
        :data-testid="'capabilities-card-' + row.key"
        :data-capability="row.key"
        :data-ok="row.ok ? 'true' : 'false'"
      >
        <div class="row between">
          <strong class="small">{{ t(row.labelKey) }}</strong>
          <span class="badge" :class="row.ok ? 'ok' : 'danger'" :data-testid="'capabilities-status-' + row.key">
            <AppIcon :name="row.ok ? 'check' : 'close'" :size="12" />
            {{ row.ok ? t('capabilities.available') : t('capabilities.unavailable') }}
          </span>
        </div>
        <p class="muted xs mt-4" :data-testid="'capabilities-hint-' + row.key">{{ t(row.hintKey) }}</p>
      </div>
    </div>
    <!-- Only warnings that actually apply: insecure context shows a single environment warning (no browser-blame). -->
    <div v-if="view.warnings.length" class="cap-warnings" data-testid="capabilities-warnings">
      <div v-for="w in view.warnings" :key="w" class="callout warn small mt-8" :data-testid="'capabilities-warning-' + w">
        <AppIcon name="alertCircle" :size="16" />
        <span class="grow">{{ t(capabilityWarningMessageKey(w)) }}</span>
      </div>
    </div>
    <div v-if="view.showAuthNote" class="callout info small mt-12" data-testid="capabilities-auth-note">
      <AppIcon name="usb" :size="16" />
      <span class="grow">{{ t('capabilities.authNote') }}</span>
    </div>
    <details class="diag mt-12" data-testid="capabilities-diagnostics-details">
      <summary class="small muted">{{ t('capabilities.browser') }} / {{ t('capabilities.diag') }}</summary>
      <pre class="diag-pre mono xs" data-testid="capabilities-diagnostics">{{ caps.userAgent }}
{{ diagLine }}
{{ diagApis }}</pre>
    </details>
    <template #footer>
      <button type="button" class="btn primary" data-autofocus data-testid="capabilities-close" @click="emit('close')">{{ t('capabilities.close') }}</button>
    </template>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import BaseModal from './BaseModal.vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';
import {
  apiProbeLabel, capabilityPresentation, capabilityWarningMessageKey, detectCapabilities
} from '../app/capabilities';

const props = defineProps<{ open: boolean }>();
const emit = defineEmits<{ (e: 'close'): void }>();
// Re-probe every time the dialog opens (same mechanism as before); never cache capability results.
const caps = ref(detectCapabilities());
watch(() => props.open, (v) => { if (v) caps.value = detectCapabilities(); });

// Every badge, hint and warning is derived from the probed state; cards never render unconditional failure copy.
const view = computed(() => capabilityPresentation(caps.value));
const diagLine = computed(() => t('capabilities.diagLine', {
  protocol: caps.value.protocol,
  secure: caps.value.secureContext ? t('capabilities.yes') : t('capabilities.no'),
  language: caps.value.language,
  online: caps.value.online ? t('capabilities.yes') : t('capabilities.no')
}));
const diagApis = computed(() => t('capabilities.diagApis', {
  serial: apiProbeLabel(caps.value.serialApi),
  save: apiProbeLabel(caps.value.fileSaveApi),
  dir: apiProbeLabel(caps.value.directoryPickerApi)
}));
</script>

<style scoped>
.cap-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 9px;
}
@media (max-width: 640px) {
  .cap-grid { grid-template-columns: 1fr; }
}
.cap-card {
  padding: 10px 11px;
}
.cap-warnings {
  display: flex;
  flex-direction: column;
}
.diag summary {
  cursor: pointer;
}
.diag-pre {
  margin: 7px 0 0;
  padding: 8px;
  background: var(--panel-soft);
  border-radius: var(--radius);
  white-space: pre-wrap;
  word-break: break-word;
  line-height: 1.5;
}
</style>

