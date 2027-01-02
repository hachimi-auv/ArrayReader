<template>
  <div class="page-scroll welcome-page" data-testid="welcome-page">
    <div class="page-inner welcome-inner">
      <div v-if="!settings.tutorialSeen" class="callout info first-run" data-testid="first-run-hint">
        <AppIcon name="info" :size="17" />
        <div class="grow">
          <strong>{{ t('welcome.firstRun') }}</strong>
        </div>
        <div class="row gap-6 wrap">
          <button type="button" class="btn small primary" data-testid="welcome-tutorial" @click="openPage('tutorial')">{{ t('welcome.tutorial') }}</button>
          <button type="button" class="btn small" data-testid="welcome-skip-tutorial" @click="skipTutorial">{{ t('welcome.skipTutorial') }}</button>
        </div>
      </div>

      <div class="welcome-hero">
        <div class="welcome-copy">
          <div class="eyebrow">{{ t('welcome.tagline') }}</div>
          <h1>{{ t('welcome.title') }}</h1>
          <p class="intro">{{ t('welcome.intro') }}</p>
          <div class="version-line small muted">{{ t('app.version', { version: APP_VERSION, desktop: DESKTOP_REF_VERSION, protocol: PROTOCOL_VERSION }) }}</div>
        </div>
        <div class="welcome-brand">
          <img :src="brandSrc" alt="SMIL" class="smil-logo" />
          <div class="muted xs">{{ t('welcome.offlineHint') }}</div>
        </div>
      </div>

      <div class="welcome-grid">
        <div class="col gap-14">
          <section class="panel start-panel">
            <div class="section-head">
              <h2 class="section-title">{{ t('welcome.start') }}</h2>
              <button type="button" class="btn link small" @click="skipTutorial">{{ t('welcome.replayTutorial') }}</button>
            </div>
            <div class="start-actions">
              <button type="button" class="start-btn primary" data-testid="welcome-choose-sim" @click="openPage('boards')">
                <span class="start-icon"><AppIcon name="boards" :size="19" /></span>
                <span class="grow"><strong>{{ t('welcome.chooseSim') }}</strong><span class="sub">{{ t('boards.subtitle') }}</span></span>
                <AppIcon name="chevronRight" :size="16" />
              </button>
              <button type="button" class="start-btn" data-testid="welcome-tutorial-btn" @click="openPage('tutorial')">
                <span class="start-icon"><AppIcon name="tutorial" :size="19" /></span>
                <span class="grow"><strong>{{ t('welcome.tutorial') }}</strong><span class="sub">{{ t('tutorial.subtitle') }}</span></span>
                <AppIcon name="chevronRight" :size="16" />
              </button>
              <button type="button" class="start-btn" data-testid="welcome-open-record" @click="openRecordingFromPicker()">
                <span class="start-icon"><AppIcon name="folder" :size="19" /></span>
                <span class="grow"><strong>{{ t('welcome.openRecord') }}</strong><span class="sub">{{ t('records.importHelp') }}</span></span>
                <AppIcon name="chevronRight" :size="16" />
              </button>
              <button type="button" class="start-btn" data-testid="welcome-connect" @click="openSerialDialog(); openPage('boards')">
                <span class="start-icon"><AppIcon name="usb" :size="19" /></span>
                <span class="grow"><strong>{{ t('welcome.connect') }}</strong><span class="sub">{{ t('serial.step3') }}</span></span>
                <AppIcon name="chevronRight" :size="16" />
              </button>
              <button type="button" class="start-btn" data-testid="welcome-sensors" @click="openPage('sensors')">
                <span class="start-icon"><AppIcon name="sensors" :size="19" /></span>
                <span class="grow"><strong>{{ t('welcome.sensors') }}</strong><span class="sub">{{ t('sensors.subtitle') }}</span></span>
                <AppIcon name="chevronRight" :size="16" />
              </button>
            </div>
            <details class="advanced">
              <summary>{{ t('welcome.advanced') }}</summary>
              <div class="row gap-6 wrap mt-8">
                <button type="button" class="btn small" @click="addDualSimulation()">{{ t('menu.simulate.dual') }}</button>
                <button type="button" class="btn small" data-testid="welcome-readonly-demo" @click="openReadOnlyDemo()">{{ t('welcome.readonlyDemo') }}</button>
                <button type="button" class="btn small" @click="addSimBoard('l1')">{{ t('menu.device.addL1') }}</button>
                <button type="button" class="btn small" @click="addSimBoard('sim32')">{{ t('menu.device.addSim32') }}</button>
              </div>
              <p class="muted xs mt-8">{{ t('welcome.readonlyNote') }}</p>
            </details>
          </section>

          <section class="panel steps-panel">
            <h2 class="section-title">{{ t('welcome.steps') }}</h2>
            <ol class="welcome-steps">
              <li v-for="i in 5" :key="i" class="step-row">
                <span class="step-num">{{ i }}</span>
                <span>{{ t('welcome.step' + i) }}</span>
              </li>
            </ol>
            <div class="callout info small mt-12">
              <AppIcon name="info" :size="15" />
              <span>{{ t('welcome.versionNote') }} {{ t('welcome.v11Note') }}</span>
            </div>
          </section>
        </div>

        <div class="col gap-14">
          <section class="panel recent-panel">
            <div class="section-head">
              <h2 class="section-title">{{ t('welcome.recent') }}</h2>
              <button type="button" class="btn link small" @click="openPage('records')">{{ t('activity.records') }}</button>
            </div>
            <div v-if="recentRecords.length === 0" class="empty-state recent-empty">
              <AppIcon name="records" :size="28" />
              <strong>{{ t('welcome.recentEmpty') }}</strong>
              <span>{{ t('welcome.recentHint') }}</span>
            </div>
            <div v-else class="recent-list">
              <button
                v-for="rec in recentRecords"
                :key="rec.id"
                type="button"
                class="recent-row"
                :data-testid="'recent-record-' + rec.id"
                @click="openRecording(rec.id)"
              >
                <span class="recent-icon"><AppIcon name="history" :size="17" /></span>
                <span class="grow">
                  <strong class="ellipsis">{{ rec.name }}</strong>
                  <span class="muted xs">{{ rec.frameCount }} {{ t('common.frames') }} · {{ rec.defaultColumns }} {{ t('records.columns') }} · {{ formatDuration(rec.durationSeconds) }}</span>
                </span>
                <span class="badge" :class="rec.simulated ? 'sim' : 'real'">{{ rec.simulated ? t('common.simulated') : t('common.real') }}</span>
                <AppIcon name="chevronRight" :size="15" />
              </button>
            </div>
          </section>
          <section class="panel info-panel">
            <div class="info-art"><AppIcon name="heatmap" :size="34" /></div>
            <div>
              <h3>{{ t('welcome.tagline') }}</h3>
              <p class="small muted mt-4">{{ t('welcome.intro') }}</p>
              <p class="small mt-8">{{ t('welcome.offlineHint') }}</p>
            </div>
          </section>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue';
import AppIcon from '../components/AppIcon.vue';
import { t, locale } from '../i18n';
import {
  APP_VERSION, DESKTOP_REF_VERSION, PROTOCOL_VERSION, openPage, saveSettings, settings, toast
} from '../app/ui';
import {
  addDualSimulation, addSimBoard, openReadOnlyDemo, openRecording, openSerialDialog,
  openRecordingFromPicker, recentRecords
} from '../app/workbench';
import { formatDuration } from '../core/util/format';
import { getTheme } from '../app/themes';

const brandSrc = computed(() => {
  // Choose the SMIL wordmark by actual background luminance (not theme name).
  // 按实际背景亮度选择横标，而不是主题名称。
  const bg = getTheme(settings.theme).colors.bg;
  const r = parseInt(bg.slice(1, 3), 16) || 0;
  const g = parseInt(bg.slice(3, 5), 16) || 0;
  const b = parseInt(bg.slice(5, 7), 16) || 0;
  const luminance = (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  return (import.meta.env.BASE_URL || '/') + 'assets/brand/' + (luminance >= 0.5 ? 'smillogo2-b.png' : 'smillogo2-w.png');
});

function skipTutorial(): void {
  if (!settings.tutorialSeen) {
    settings.tutorialSeen = true;
    saveSettings();
    toast('info', t('welcome.skipTutorial'), 2200);
  } else {
    openPage('tutorial');
  }
}
</script>

<style scoped>
.welcome-page { padding-top: 22px; }
.welcome-inner { max-width: 1160px; }
.first-run { margin-bottom: 14px; align-items: center; }
.welcome-hero {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 24px;
  margin-bottom: 20px;
}
.eyebrow {
  font-size: var(--fs-xs);
  font-weight: 650;
  letter-spacing: 0.08em;
  text-transform: uppercase;
  color: var(--accent);
}
.welcome-copy h1 {
  font-size: var(--fs-3xl);
  line-height: 1.05;
  margin: 5px 0 8px;
  letter-spacing: -0.03em;
}
.intro {
  max-width: 660px;
  line-height: 1.65;
  color: var(--text);
  font-size: var(--fs-md);
}
.version-line { margin-top: 8px; }
.welcome-brand { display: flex; flex-direction: column; align-items: flex-end; gap: 8px; flex: 0 0 auto; }
.smil-logo { height: 58px; width: auto; object-fit: contain; max-width: 220px; }
.welcome-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.15fr) minmax(0, 0.85fr);
  gap: 16px;
  align-items: start;
}
.start-panel, .steps-panel, .recent-panel, .info-panel { padding: 15px 16px; }
.start-actions { display: flex; flex-direction: column; gap: 6px; }
.start-btn {
  display: flex;
  align-items: center;
  gap: 11px;
  width: 100%;
  padding: 9px 11px;
  border: 1px solid var(--border-soft);
  border-radius: var(--radius);
  background: var(--panel);
  color: var(--text);
  text-align: left;
  transition: border-color 0.12s ease, background 0.12s ease, transform 0.12s ease;
}
.start-btn:hover { border-color: var(--accent); background: var(--hover-bg); }
.start-btn:active { transform: translateY(0.5px); }
.start-btn.primary {
  border-color: color-mix(in srgb, var(--accent) 46%, var(--border));
  background: color-mix(in srgb, var(--accent) 9%, var(--panel));
}
.start-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 36px;
  height: 36px;
  border-radius: 8px;
  background: var(--panel-accent);
  color: var(--accent);
  flex: 0 0 auto;
}
.start-btn strong { display: block; font-size: var(--fs-md); font-weight: 620; }
.start-btn .sub {
  display: block;
  margin-top: 2px;
  color: var(--weak);
  font-size: var(--fs-xs);
  line-height: 1.4;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.advanced { margin-top: 11px; }
.advanced summary { cursor: pointer; color: var(--weak); font-size: var(--fs-sm); }
.welcome-steps { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.step-row { display: flex; align-items: center; gap: 9px; font-size: var(--fs-sm); line-height: 1.4; }
.step-num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 50%;
  background: var(--panel-accent);
  color: var(--accent);
  font-size: var(--fs-xs);
  font-weight: 650;
  flex: 0 0 auto;
}
.recent-empty { padding: 22px 12px; }
.recent-list { display: flex; flex-direction: column; gap: 3px; }
.recent-row {
  display: flex;
  align-items: center;
  gap: 8px;
  border: 1px solid transparent;
  background: transparent;
  border-radius: var(--radius);
  padding: 7px 6px;
  text-align: left;
  color: var(--text);
  width: 100%;
}
.recent-row:hover { background: var(--hover-bg); border-color: var(--border-soft); }
.recent-row strong { display: block; font-size: var(--fs-sm); font-weight: 600; }
.recent-row .xs { display: block; margin-top: 1px; }
.recent-icon {
  display: inline-flex;
  width: 29px;
  height: 29px;
  align-items: center;
  justify-content: center;
  border-radius: 7px;
  background: var(--panel-soft);
  color: var(--weak);
  flex: 0 0 auto;
}
.info-panel { display: flex; gap: 11px; align-items: flex-start; }
.info-art {
  width: 58px;
  height: 58px;
  border-radius: 12px;
  background: var(--panel-accent);
  color: var(--accent);
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
}
.info-panel h3 { margin: 0; font-size: var(--fs-md); }
@media (max-width: 960px) {
  .welcome-grid { grid-template-columns: 1fr; }
  .welcome-hero { flex-direction: column; gap: 12px; }
  .welcome-brand { align-items: flex-start; flex-direction: row; align-items: center; gap: 12px; }
  .smil-logo { height: 40px; }
}
@media (max-width: 680px) {
  .welcome-copy h1 { font-size: var(--fs-2xl); }
  .first-run { flex-wrap: wrap; }
  .start-btn .sub { white-space: normal; }
  .recent-row .badge { display: none; }
}
</style>
