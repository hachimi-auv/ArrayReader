<template>
  <BaseModal :open="open" :title="t('about.title')" size="small" testid="about-dialog" @close="emit('close')">
    <div class="about-hero">
      <img :src="brandSrc" alt="SMIL" class="brand-img" />
      <div>
        <h3>ArrayReader Web</h3>
        <p class="muted small">{{ t('app.subtitle') }}</p>
      </div>
    </div>
    <dl class="kv">
      <dt>{{ t('about.version') }}</dt><dd class="mono">{{ APP_VERSION }}</dd>
      <dt>{{ t('about.desktopRef') }}</dt><dd class="mono">{{ DESKTOP_REF_VERSION }} · {{ DESKTOP_REF_DATE }}</dd>
      <dt>{{ t('about.protocol') }}</dt><dd class="mono">V1.0 / V1.1 draft</dd>
    </dl>
    <div class="divider"></div>
    <p class="small leading">{{ t('about.independent') }}</p>
    <p class="small leading">{{ t('about.offline') }}</p>
    <p class="small leading">{{ t('about.brand') }}</p>
    <div class="callout info small mt-12">
      <AppIcon name="info" :size="15" />
      <span>{{ t('about.license') }}: <code>web/THIRD_PARTY_NOTICES.md</code> · Inter (SIL OFL 1.1) · SMIL/ArrayReader brand assets from desktop reference (only for this project).</span>
    </div>
    <template #footer>
      <button type="button" class="btn primary" data-autofocus @click="emit('close')">{{ t('about.close') }}</button>
    </template>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import BaseModal from './BaseModal.vue';
import AppIcon from './AppIcon.vue';
import { t } from '../i18n';
import { APP_VERSION, DESKTOP_REF_DATE, DESKTOP_REF_VERSION } from '../app/ui';
import { getTheme, applyThemeVars } from '../app/themes';
import { settings } from '../app/ui';

defineProps<{ open: boolean }>();
const emit = defineEmits<{ (e: 'close'): void }>();
// Brand wordmark selection uses the current theme kind; SMIL mark is theme-neutral.
const brandSrc = computed(() => {
  const kind = getTheme(settings.theme).kind;
  const dark = kind === 'dark' || kind === 'hc-dark';
  return (import.meta.env.BASE_URL || '/') + 'assets/brand/' + (dark ? 'smillogo2-w.png' : 'smillogo2-b.png');
});
</script>

<style scoped>
.about-hero {
  display: flex;
  align-items: center;
  gap: 14px;
  margin-bottom: 12px;
}
.brand-img {
  height: 42px;
  width: auto;
  object-fit: contain;
}
.kv {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 5px 14px;
  margin: 0;
  font-size: var(--fs-sm);
}
.kv dt {
  color: var(--weak);
}
.kv dd {
  margin: 0;
  text-align: right;
}
.leading {
  line-height: 1.6;
  margin-bottom: 6px;
}
</style>
