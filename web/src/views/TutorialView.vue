<template>
  <div class="page-scroll tutorial-page" data-testid="tutorial-page">
    <div class="page-inner">
      <div class="page-header">
        <div>
          <h1>{{ t('tutorial.title') }}</h1>
          <p class="lead">{{ t('tutorial.subtitle') }}</p>
        </div>
        <div class="row gap-6 wrap">
          <button type="button" class="btn small" data-testid="tutorial-demo" @click="openReadOnlyDemo()"><AppIcon name="lock" :size="14" /> {{ replay.active && replay.demo ? t('tutorial.closeDemo') : t('tutorial.openDemo') }}</button>
          <button type="button" class="btn small primary" @click="practice"><AppIcon name="play" :size="13" /> {{ t('tutorial.practice') }}</button>
          <button type="button" class="btn small" data-testid="tutorial-skip" @click="skip">{{ t('tutorial.skip') }}</button>
        </div>
      </div>

      <div class="callout info small mb-12">
        <AppIcon name="lock" :size="15" />
        <span class="grow">{{ t('tutorial.readonlyNote') }}</span>
        <span v-if="replay.active && replay.demo" class="badge replay">{{ t('top.readonly') }}</span>
      </div>

      <div class="tutorial-layout">
        <aside class="tutorial-topics panel">
          <div class="topic-head">
            <strong>{{ t('tutorial.title') }}</strong>
            <span class="muted xs">{{ topics.length }} · {{ totalSteps }}</span>
          </div>
          <button
            v-for="(topic, i) in topics"
            :key="topic.id"
            type="button"
            class="topic-btn"
            :class="{ active: i === topicIndex }"
            @click="selectTopic(i)"
          >
            <span class="topic-num">{{ i + 1 }}</span>
            <span class="grow">
              <span class="topic-title">{{ localized(topic.title) }}</span>
              <span class="topic-sub muted xs">{{ topic.steps.length }} {{ t('tutorial.steps') === 'Steps' ? 'steps' : '步' }}</span>
            </span>
            <AppIcon v-if="doneTopics.has(topic.id)" name="checkCircle" :size="15" />
          </button>
          <div class="topic-progress">
            <div class="row between xs muted"><span>{{ t('tutorial.title') }}</span><span>{{ doneCount }} / {{ totalSteps }}</span></div>
            <div class="progress-track mt-4"><div class="progress-fill" :style="{ width: progressPercent + '%' }"></div></div>
          </div>
        </aside>

        <main class="tutorial-main">
          <section class="panel topic-panel">
            <div class="topic-banner">
              <div class="row gap-6 wrap">
                <span class="badge">{{ t('tutorial.step', { n: topicIndex + 1, total: topics.length }) }}</span>
                <span class="badge" :class="doneTopics.has(topic.id) ? 'ok' : ''">{{ localized(topic.title) }}</span>
              </div>
              <h2>{{ localized(topic.title) }}</h2>
              <p class="small muted leading">{{ localized(topic.summary) }}</p>
            </div>
            <div class="topic-steps">
              <article v-for="(step, si) in topic.steps" :key="step.id" class="step-card" :class="{ done: doneSteps.has(step.id) }" :data-testid="'tutorial-step-' + step.id">
                <div class="step-head">
                  <span class="step-index">{{ si + 1 }}</span>
                  <h3 class="grow">{{ localized(step.title) }}</h3>
                  <label class="check small done-check">
                    <input type="checkbox" :checked="doneSteps.has(step.id)" @change="toggleStep(step.id)" />
                    <span>{{ doneSteps.has(step.id) ? t('common.done') : t('common.confirm') }}</span>
                  </label>
                </div>
                <p class="step-body">{{ localized(step.body) }}</p>
                <div v-if="localized(step.hint)" class="step-hint">
                  <AppIcon name="info" :size="13" />
                  <span>{{ localized(step.hint) }}</span>
                </div>
                <div class="step-completion">
                  <AppIcon name="checkCircle" :size="13" />
                  <span>{{ localized(step.completion) }}</span>
                </div>
              </article>
            </div>
            <div class="topic-footer">
              <button type="button" class="btn small" :disabled="topicIndex === 0" @click="selectTopic(topicIndex - 1)">
                <AppIcon name="arrowLeft" :size="13" /> {{ t('tutorial.prev') }}
              </button>
              <span class="muted xs">{{ t('tutorial.step', { n: topicIndex + 1, total: topics.length }) }}</span>
              <button v-if="topicIndex < topics.length - 1" type="button" class="btn primary small" data-testid="tutorial-next-topic" @click="nextTopic">
                {{ t('tutorial.next') }} <AppIcon name="arrowRight" :size="13" />
              </button>
              <button v-else type="button" class="btn primary small" data-testid="tutorial-finish" @click="finish">
                <AppIcon name="check" :size="13" /> {{ t('tutorial.finish') }}
              </button>
            </div>
          </section>
        </main>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue';
import AppIcon from '../components/AppIcon.vue';
import { t, locale } from '../i18n';
import { openPage, saveSettings, settings, toast } from '../app/ui';
import tutorialData from '../data/tutorials.json';
import { addSimBoard, openReadOnlyDemo, replay } from '../app/workbench';

interface Bi { zh: string; en: string }
interface TStep { id: string; title: Bi; body: Bi; hint: Bi; completion: Bi }
interface TTopic { id: string; title: Bi; summary: Bi; steps: TStep[] }

const topics = tutorialData.topics as unknown as TTopic[];
const topicIndex = ref(0);
const stepDone = reactive(new Set<string>());
const doneSteps = computed(() => stepDone);
const topic = computed(() => topics[topicIndex.value] ?? topics[0]!);
const allStepIds = computed(() => topics.flatMap((x) => x.steps.map((s) => s.id)));
const doneCount = computed(() => stepDone.size);
const progressPercent = computed(() => allStepIds.value.length ? Math.round((doneCount.value / allStepIds.value.length) * 100) : 0);
const totalSteps = computed(() => allStepIds.value.length);
const doneTopics = computed(() => {
  const set = new Set<string>();
  for (const tp of topics) {
    if (tp.steps.every((s) => stepDone.has(s.id))) set.add(tp.id);
  }
  return set;
});
const tutorialSteps = computed(() => topic.value.steps.length);

function localized(text: Bi): string {
  return locale.value === 'en' ? text.en : text.zh;
}
function selectTopic(i: number): void {
  topicIndex.value = Math.max(0, Math.min(topics.length - 1, i));
  document.querySelector('.tutorial-main')?.scrollIntoView({ block: 'start', behavior: 'smooth' });
}
function nextTopic(): void {
  if (topicIndex.value < topics.length - 1) selectTopic(topicIndex.value + 1);
}
function toggleStep(id: string): void {
  if (stepDone.has(id)) stepDone.delete(id);
  else stepDone.add(id);
}
function skip(): void {
  settings.tutorialSeen = true;
  saveSettings();
  toast('info', t('welcome.skipTutorial'), 2200);
  openPage('welcome');
}
function finish(): void {
  settings.tutorialSeen = true;
  saveSettings();
  toast('ok', t('tutorial.completed'), 3200);
  openPage('welcome');
}
async function practice(): Promise<void> {
  settings.tutorialSeen = true;
  saveSettings();
  await addSimBoard('l1');
}
watch(
  () => replay.active && replay.demo,
  (isDemo) => { if (isDemo) toast('info', t('tutorial.demoOpened'), 2600); }
);
</script>

<style scoped>
.tutorial-layout { display: grid; grid-template-columns: 250px minmax(0, 1fr); gap: 14px; align-items: start; }
.tutorial-topics { padding: 9px; position: sticky; top: 0; }
.topic-head { display: flex; align-items: center; justify-content: space-between; padding: 5px 7px 8px; font-size: var(--fs-sm); }
.topic-btn {
  display: flex; align-items: center; gap: 8px; width: 100%; text-align: left;
  padding: 7px 7px; border: 1px solid transparent; border-radius: var(--radius);
  background: transparent; color: var(--text); margin-bottom: 2px;
}
.topic-btn:hover { background: var(--hover-bg); }
.topic-btn.active { background: var(--panel-accent); border-color: color-mix(in srgb, var(--accent) 30%, var(--border)); }
.topic-num {
  width: 22px; height: 22px; flex: 0 0 auto; border-radius: 50%;
  display: inline-flex; align-items: center; justify-content: center;
  background: var(--panel-soft); color: var(--weak); font-size: var(--fs-xs); font-weight: 650;
}
.topic-btn.active .topic-num { background: var(--accent); color: var(--on-accent); }
.topic-title { display: block; font-size: var(--fs-sm); font-weight: 560; line-height: 1.35; }
.topic-sub { display: block; margin-top: 1px; }
.topic-progress { padding: 10px 7px 4px; border-top: 1px solid var(--border-soft); margin-top: 6px; }
.topic-panel { padding: 0; overflow: hidden; }
.topic-banner { padding: 15px 17px 13px; background: var(--panel-tint); border-bottom: 1px solid var(--border-soft); }
.topic-banner h2 { margin: 8px 0 5px; font-size: var(--fs-xl); }
.leading { line-height: 1.6; }
.topic-steps { padding: 12px 15px 4px; display: flex; flex-direction: column; gap: 10px; }
.step-card {
  border: 1px solid var(--border-soft); border-radius: var(--radius); padding: 11px 12px;
  background: var(--panel); transition: border-color 0.12s ease;
}
.step-card.done { border-color: color-mix(in srgb, var(--ok) 34%, var(--border)); background: color-mix(in srgb, var(--ok) 4%, var(--panel)); }
.step-head { display: flex; align-items: flex-start; gap: 8px; }
.step-index {
  width: 23px; height: 23px; border-radius: 6px; background: var(--panel-accent); color: var(--accent);
  display: inline-flex; align-items: center; justify-content: center; font-size: var(--fs-xs); font-weight: 650; flex: 0 0 auto;
}
.step-head h3 { font-size: var(--fs-md); font-weight: 620; line-height: 1.45; margin: 1px 0 0; }
.done-check { flex: 0 0 auto; align-items: center; }
.step-body { margin: 7px 0 0 31px; font-size: var(--fs-sm); line-height: 1.65; }
.step-hint {
  display: flex; gap: 5px; align-items: flex-start; margin: 8px 0 0 31px;
  padding: 6px 8px; border-radius: var(--radius-sm); background: var(--panel-soft); color: var(--weak); font-size: var(--fs-xs); line-height: 1.5;
}
.step-completion { display: flex; gap: 5px; align-items: flex-start; margin: 7px 0 0 31px; color: color-mix(in srgb, var(--ok) 80%, var(--text)); font-size: var(--fs-xs); line-height: 1.45; }
.topic-footer { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 11px 15px 13px; border-top: 1px solid var(--border-soft); margin-top: 10px; }
@media (max-width: 900px) {
  .tutorial-layout { grid-template-columns: 1fr; }
  .tutorial-topics { position: static; display: flex; flex-wrap: wrap; gap: 4px; }
  .topic-head { width: 100%; }
  .topic-btn { width: auto; flex: 1 1 200px; }
  .topic-progress { width: 100%; }
}
@media (max-width: 560px) {
  .step-body, .step-hint, .step-completion { margin-left: 0; }
  .step-head { flex-wrap: wrap; }
}
</style>
