<template>
  <div class="page-scroll wiring-page" data-testid="wiring-page">
    <div class="page-inner wiring-inner">
      <div class="page-header">
        <div>
          <h1>{{ t('wiring.title') }}</h1>
          <p class="lead">{{ t('wiring.subtitle') }}</p>
        </div>
        <div class="row gap-6 wrap">
          <button type="button" class="btn small" @click="openPage('sensors')"><AppIcon name="sensors" :size="14" /> {{ t('wiring.openSensors') }}</button>
          <button type="button" class="btn small" @click="openPage('heatmap')"><AppIcon name="heatmap" :size="14" /> {{ t('menu.go.heatmap') }}</button>
        </div>
      </div>

      <div v-if="eligibleBoards.length === 0" class="empty-state panel" data-testid="wiring-empty">
        <AppIcon name="wiring" :size="34" />
        <strong>{{ t('wiring.noBoard') }}</strong>
        <div class="actions">
          <button type="button" class="btn primary" @click="openPage('boards')"><AppIcon name="boards" :size="14" /> {{ t('heatmap.goBoards') }}</button>
        </div>
      </div>

      <template v-else>
        <!-- Target and apply -->
        <section class="panel target-card">
          <div class="target-row">
            <label class="target-field">
              <span class="muted xs">{{ t('wiring.targetBoard') }}</span>
              <select ref="boardSelectRef" class="select" :value="boardId" :aria-label="t('wiring.targetBoard')" data-testid="wiring-board-select" @change="onBoardSelect">
                <option v-for="b in eligibleBoards" :key="b.id" :value="b.id">{{ b.label }} · {{ b.sourceKind === 'sim' ? t('common.simulated') : t('common.real') }}</option>
              </select>
            </label>
            <div v-if="board" class="target-info">
              <div v-if="binding" class="small">
                <strong data-testid="wiring-effective">{{ t('wiring.sensorLabel', { name: binding.sensorDevice.name, rows: binding.sensorRows, cols: binding.sensorCols }) }}</strong>
                <span class="muted"> · {{ t('wiring.boardLabel', { board: board.label, rows: boardRows, cols: boardCols }) }}</span>
              </div>
              <div v-else-if="board.rawMode" class="small" data-testid="wiring-effective-raw"><strong>{{ t('raw.modeTitle') }}</strong> <span class="muted">· {{ t('raw.summary', { rows: boardRows, cols: boardCols, points: boardRows * boardCols }) }}</span></div>
              <div v-else class="muted small" data-testid="wiring-effective-none">{{ t('wiring.noEffective') }}</div>
              <div class="row gap-6 wrap mt-4">
                <span class="badge" :class="dirty ? 'warn' : 'ok'" data-testid="wiring-dirty">{{ dirty ? t('wiring.draftDirty') : t('wiring.draftClean') }}</span>
                <span v-if="validation.ok" class="badge ok" data-testid="wiring-valid"><AppIcon name="check" :size="11" /> {{ t('wiring.mapComplete') }}</span>
                <span v-if="pending" class="badge warn">{{ t('wiring.pendingBinding') }}</span>
              </div>
            </div>
            <span class="grow"></span>
            <button type="button" class="btn primary" :disabled="!validation.ok || draftBlocked" :title="draftBlocked ? t('wiring.compatBlocked', { reasons: compatIssueList }) : (validation.ok ? '' : t('wiring.incomplete', stats))" data-testid="wiring-apply" @click="requestApply">
              <AppIcon name="check" :size="15" /> {{ t('wiring.apply') }}
            </button>
            <button type="button" class="btn" data-testid="wiring-cancel" @click="cancelDraft">{{ t('wiring.cancelDraft') }}</button>
          </div>
          <div v-if="board" class="draft-target-row mt-8">
            <label class="field grow">
              <span class="muted xs">{{ t('wiring.draftTarget') }}</span>
              <select v-model="draftSampleId" class="select small" :aria-label="t('wiring.draftTarget')" data-testid="wiring-sensor-select" @change="onDraftSensorChange">
                <option value="">{{ t('wiring.chooseSample') }}</option>
                <option v-for="s in sensorLibrary" :key="s.id" :value="s.id">{{ sensorOptionLabel(s) }}</option>
              </select>
            </label>
            <div v-if="sensor" class="draft-target-meta small" data-testid="wiring-draft-target">
              <strong>{{ sensor.device.name }}</strong>
              <span class="muted"> · {{ sensorRows }}×{{ sensorCols }}</span>
              <div class="muted xs">{{ t('wiring.draftTargetHint') }}</div>
            </div>
            <div v-else class="draft-target-meta muted small" data-testid="wiring-draft-target-empty">{{ t('wiring.chooseSampleHint') }}</div>
          </div>
          <div v-if="pending" class="callout warn small mt-8" data-testid="wiring-pending"><AppIcon name="warning" :size="14" /><span class="grow">{{ t('wiring.pendingNotice') }}</span></div>
          <div v-if="board && !binding && sensor" class="callout info small mt-8" data-testid="wiring-no-binding">
            <AppIcon name="info" :size="14" /><span class="grow">{{ t('wiring.noBindingHint') }}</span>
            <button type="button" class="btn small" @click="cancelDraft">{{ t('wiring.cancelDraft') }}</button>
          </div>
          <div v-if="board && !binding && !sensor" class="callout info small mt-8" data-testid="wiring-no-sensor">
            <AppIcon name="info" :size="14" /><span class="grow">{{ t('wiring.noSensorHint') }}</span>
            <button type="button" class="btn small" @click="openPage('sensors')">{{ t('wiring.openSensors') }}</button>
          </div>
          <div v-if="draftCompat" class="callout small mt-8" :class="draftBlocked ? 'danger' : (draftNeedsAck ? 'warn' : 'info')" data-testid="wiring-compat-notice">
            <AppIcon :name="draftBlocked ? 'alertCircle' : (draftNeedsAck ? 'warning' : 'info')" :size="14" />
            <span class="grow">
              {{ t('wiring.compatNotice', { disposition: compatDisposition, models: compatModels, current: draftCompat.currentBoardModel }) }}
              <template v-if="draftCompat.issues.length"><br />{{ compatIssueList }}</template>
              <template v-if="draftBlocked"><br />{{ t('wiring.compatBlockedHint') }}</template>
            </span>
          </div>
        </section>

        <template v-if="sensor">
          <!-- Toolbar -->
          <section class="panel actions-card" :aria-label="t('wiring.actions')">
            <div class="action-group">
              <button type="button" class="btn small" :disabled="!canUndo" data-testid="wiring-undo" @click="undo"><AppIcon name="undo" :size="13" /> {{ t('wiring.undo') }}</button>
              <button type="button" class="btn small" :disabled="!canRedo" data-testid="wiring-redo" @click="redo"><AppIcon name="redo" :size="13" /> {{ t('wiring.redo') }}</button>
              <span class="vdivider"></span>
              <button type="button" class="btn small" data-testid="wiring-reverse-rows" @click="reverseRowsDraft">{{ t('wiring.reverseRows') }}</button>
              <button type="button" class="btn small" data-testid="wiring-reverse-cols" @click="reverseColsDraft">{{ t('wiring.reverseCols') }}</button>
              <button type="button" class="btn small" data-testid="wiring-swap" @click="openSwap"><AppIcon name="swap" :size="13" /> {{ t('wiring.swap') }}</button>
              <button type="button" class="btn small" data-testid="wiring-paste" @click="openPaste"><AppIcon name="clipboard" :size="13" /> {{ t('wiring.paste') }}</button>
              <span class="vdivider"></span>
              <button type="button" class="btn small" data-testid="wiring-reload" @click="resetDraft"><AppIcon name="refresh" :size="13" /> {{ t('wiring.reloadDraft') }}</button>
            </div>
            <div class="muted xs mt-8">{{ t('wiring.draftHint', { rows: boardRows, cols: boardCols }) }}</div>
          </section>

          <div class="validation-bar" :class="validation.ok ? 'ok' : 'bad'" data-testid="wiring-validation" role="status">
            <AppIcon :name="validation.ok ? 'checkCircle' : 'alertCircle'" :size="15" />
            <span v-if="validation.ok">{{ t('wiring.statusMapped', stats) }} · {{ t('wiring.valid') }}</span>
            <span v-else>{{ t('wiring.incomplete', stats) }}</span>
          </div>

          <div class="wiring-grid">
            <!-- Mapping editor -->
            <section class="panel map-panel">
              <div class="section-title">{{ t('wiring.actions') }}</div>
              <div class="map-columns">
                <div class="map-col">
                  <div class="map-head">
                    <span>{{ t('wiring.mapRows') }}</span>
                    <span class="badge mono">{{ rowMapped }}/{{ boardRows }}</span>
                  </div>
                  <div class="line-list">
                    <label v-for="(v, i) in rowDraft" :key="'row' + i" class="line-item">
                      <span class="line-label mono">R{{ i + 1 }}</span>
                      <AppIcon name="arrowRight" :size="11" />
                      <select
                        class="select small"
                        :value="v === null ? '' : String(v)"
                        :aria-label="'R' + (i + 1)"
                        :data-testid="'row-map-' + (i + 1)"
                        @change="onRowChange(i, $event)"
                      >
                        <option value="">{{ t('wiring.unconnected') }}</option>
                        <option v-for="n in sensorRows" :key="n" :value="String(n)">S{{ n }}</option>
                      </select>
                    </label>
                  </div>
                </div>
                <div class="map-col">
                  <div class="map-head">
                    <span>{{ t('wiring.mapCols') }}</span>
                    <span class="badge mono">{{ colMapped }}/{{ boardCols }}</span>
                  </div>
                  <div class="line-list">
                    <label v-for="(v, i) in colDraft" :key="'col' + i" class="line-item">
                      <span class="line-label mono">C{{ i + 1 }}</span>
                      <AppIcon name="arrowRight" :size="11" />
                      <select
                        class="select small"
                        :value="v === null ? '' : String(v)"
                        :aria-label="'C' + (i + 1)"
                        :data-testid="'col-map-' + (i + 1)"
                        @change="onColChange(i, $event)"
                      >
                        <option value="">{{ t('wiring.unconnected') }}</option>
                        <option v-for="n in sensorCols" :key="n" :value="String(n)">S{{ n }}</option>
                      </select>
                    </label>
                  </div>
                </div>
              </div>
            </section>

            <!-- Presets -->
            <section class="panel preset-panel" data-testid="wiring-preset-panel">
              <div class="section-title">{{ t('wiring.presetTools') }}</div>
              <label class="field">
                <span>{{ t('wiring.presets') }}</span>
                <select ref="presetSelectRef" v-model="selectedPresetKey" class="select" :aria-label="t('wiring.presets')" data-testid="wiring-preset-select">
                  <option value="">{{ t('wiring.presetSelect') }}</option>
                  <option v-for="opt in presetOptions" :key="opt.key" :value="opt.key">{{ presetLabel(opt) }}</option>
                </select>
              </label>
              <div class="row gap-6 wrap mt-8">
                <button type="button" class="btn small primary" :disabled="!selectedPresetKey" data-testid="wiring-preset-load" @click="loadSelectedPreset">
                  <AppIcon name="download" :size="13" /> {{ t('wiring.loadPreset') }}
                </button>
                <button type="button" class="btn small" :disabled="!validation.ok" data-testid="wiring-preset-save" @click="openSavePreset">
                  <AppIcon name="save" :size="13" /> {{ t('wiring.savePreset') }}
                </button>
                <button type="button" class="btn small" data-testid="wiring-preset-import" @click="doImportPreset">
                  <AppIcon name="upload" :size="13" /> {{ t('wiring.importPreset') }}
                </button>
                <button type="button" class="btn small" :disabled="!validation.ok" data-testid="wiring-preset-export" @click="doExportPreset">
                  <AppIcon name="download" :size="13" /> {{ t('wiring.exportPreset') }}
                </button>
              </div>
              <div v-if="!presetOptions.length" class="muted xs mt-8">{{ t('wiring.noPresets') }}</div>
              <div class="muted xs mt-8">{{ t('wiring.importHint') }}</div>
              <div v-if="presetMessage" class="callout info small mt-8">{{ presetMessage }}</div>
            </section>
          </div>

          <!-- Preview -->
          <section class="panel preview-panel">
            <div class="preview-head">
              <div class="section-title">{{ t('wiring.previewSampleTitle') }}</div>
              <span class="muted xs">{{ t('wiring.previewNote') }}</span>
            </div>
            <div v-if="sensorRows && sensorCols" class="preview-grid" :style="gridStyle(sensorPreviewCols)" data-testid="wiring-sensor-preview">
              <div class="gh corner">R/C</div>
              <div v-for="c in sensorPreviewCols" :key="'sc' + c" class="gh">C{{ c }}</div>
              <template v-for="row in sensorMatrix" :key="'sr' + row.r">
                <div class="gh">R{{ row.r }}</div>
                <div v-for="cell in row.cells" :key="'s' + cell.r + '-' + cell.c" class="cell" :class="{ unmapped: !cell.mapped }" :title="cell.title" :data-testid="'sensor-preview-' + cell.r + '-' + cell.c">{{ cell.label }}</div>
              </template>
            </div>
            <div v-if="sensorTruncated" class="muted xs mt-4">{{ t('wiring.previewCap', { n: previewCap }) }}</div>
            <div class="lookup-row">
              <span class="muted xs lookup-label">{{ t('wiring.reverseLookup') }}</span>
              <input v-model="lookupText" class="input small mono lookup-input" :placeholder="t('wiring.reverseLookupPlaceholder')" :aria-label="t('wiring.reverseLookup')" data-testid="wiring-lookup-input" />
              <span class="small lookup-result" :class="{ ok: lookupState.ok, err: !lookupState.ok && !lookupState.empty }" data-testid="wiring-lookup-result">{{ lookupState.text || t('wiring.lookupPrompt') }}</span>
            </div>
            <div class="soft-hr"></div>
            <div class="preview-head">
              <div class="section-title">{{ t('wiring.previewRaw') }}</div>
              <span class="muted xs">{{ t('wiring.previewBoardNote2') }}</span>
            </div>
            <div v-if="boardRows && boardCols" class="preview-grid raw" :style="gridStyle(boardPreviewCols)" data-testid="wiring-board-preview">
              <div class="gh corner">R/C</div>
              <div v-for="c in boardPreviewCols" :key="'bc' + c" class="gh">C{{ c }}</div>
              <template v-for="row in boardMatrix" :key="'br' + row.r">
                <div class="gh">R{{ row.r }}</div>
                <div v-for="cell in row.cells" :key="'b' + cell.r + '-' + cell.c" class="cell" :class="{ unmapped: !cell.mapped }" :title="cell.title" :data-testid="'board-preview-' + cell.r + '-' + cell.c">{{ cell.label }}</div>
              </template>
            </div>
            <div v-if="boardTruncated" class="muted xs mt-4">{{ t('wiring.previewCap', { n: previewCap }) }}</div>
          </section>

          <div class="callout info small mt-12" data-testid="wiring-gesture-note"><AppIcon name="info" :size="14" /><span class="grow">{{ t('wiring.gestureUnavailable') }}</span></div>
        </template>
      </template>
    </div>

    <!-- Board switch while dirty -->
    <BaseModal :open="switchOpen" :title="t('wiring.boardSwitchDirtyTitle')" size="small" testid="wiring-switch-dialog" @close="cancelSwitch">
      <p class="small">{{ t('wiring.dirtyConfirm') }}</p>
      <template #footer>
        <button type="button" class="btn" data-testid="wiring-switch-cancel" @click="cancelSwitch">{{ t('common.cancel') }}</button>
        <button type="button" class="btn danger solid" data-testid="wiring-switch-confirm" @click="confirmSwitch">{{ t('wiring.unsavedExit') }}</button>
      </template>
    </BaseModal>

    <!-- Paste -->
    <BaseModal :open="pasteOpen" :title="t('wiring.pasteTitle')" size="wide" testid="wiring-paste-dialog" @close="pasteOpen = false">
      <label class="field">
        <span>{{ t('wiring.pasteRows', { n: boardRows }) }}</span>
        <input v-model="pasteRows" class="input mono" :placeholder="t('wiring.pasteExample')" data-testid="wiring-paste-rows" autocomplete="off" />
      </label>
      <label class="field mt-10">
        <span>{{ t('wiring.pasteCols', { n: boardCols }) }}</span>
        <input v-model="pasteCols" class="input mono" :placeholder="t('wiring.pasteExample')" data-testid="wiring-paste-cols" autocomplete="off" />
      </label>
      <div class="muted xs mt-8">{{ t('wiring.pasteExample') }} · {{ t('wiring.unconnected') }} = “-”</div>
      <div v-if="pasteError" class="callout danger small mt-8" data-testid="wiring-paste-error"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ pasteError }}</span></div>
      <template #footer>
        <button type="button" class="btn" @click="pasteOpen = false">{{ t('common.cancel') }}</button>
        <button type="button" class="btn primary" data-testid="wiring-paste-apply" @click="applyPaste"><AppIcon name="clipboard" :size="14" /> {{ t('wiring.pasteApply') }}</button>
      </template>
    </BaseModal>

    <!-- Swap -->
    <BaseModal :open="swapOpen" :title="t('wiring.swapTitle')" size="small" testid="wiring-swap-dialog" @close="swapOpen = false">
      <div class="row gap-6 wrap">
        <button type="button" class="btn small" :class="{ primary: swapGroup === 'row' }" data-testid="wiring-swap-group-row" @click="setSwapGroup('row')">{{ t('wiring.swapRow') }}</button>
        <button type="button" class="btn small" :class="{ primary: swapGroup === 'col' }" data-testid="wiring-swap-group-col" @click="setSwapGroup('col')">{{ t('wiring.swapCol') }}</button>
      </div>
      <div class="row gap-10 mt-12">
        <label class="field grow">
          <span>{{ t('wiring.swapFirst') }}</span>
          <select v-model.number="swapA" class="select" data-testid="wiring-swap-a">
            <option v-for="n in swapCount" :key="n" :value="n">{{ (swapGroup === 'row' ? 'R' : 'C') + n }}</option>
          </select>
        </label>
        <label class="field grow">
          <span>{{ t('wiring.swapSecond') }}</span>
          <select v-model.number="swapB" class="select" data-testid="wiring-swap-b">
            <option v-for="n in swapCount" :key="n" :value="n">{{ (swapGroup === 'row' ? 'R' : 'C') + n }}</option>
          </select>
        </label>
      </div>
      <div v-if="swapError" class="callout danger small mt-8" data-testid="wiring-swap-error"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ swapError }}</span></div>
      <template #footer>
        <button type="button" class="btn" @click="swapOpen = false">{{ t('common.cancel') }}</button>
        <button type="button" class="btn primary" data-testid="wiring-swap-confirm" @click="doSwap"><AppIcon name="swap" :size="14" /> {{ t('wiring.swapDo') }}</button>
      </template>
    </BaseModal>

    <!-- Save preset -->
    <BaseModal :open="presetOpen" :title="t('wiring.savePresetTitle')" size="small" testid="wiring-preset-dialog" @close="presetOpen = false">
      <label class="field">
        <span>{{ t('wiring.presetName') }}</span>
        <input v-model="presetName" class="input" :placeholder="t('wiring.presetNamePlaceholder')" data-testid="wiring-preset-name" autocomplete="off" @keydown.enter.prevent="savePresetConfirm" />
      </label>
      <div class="muted xs mt-8">{{ t('wiring.presetSaveHint') }}</div>
      <div v-if="presetError" class="callout danger small mt-8" data-testid="wiring-preset-error"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ presetError }}</span></div>
      <template #footer>
        <button type="button" class="btn" @click="presetOpen = false">{{ t('common.cancel') }}</button>
        <button type="button" class="btn primary" data-testid="wiring-preset-save-confirm" @click="savePresetConfirm"><AppIcon name="save" :size="14" /> {{ t('wiring.savePresetDo') }}</button>
      </template>
    </BaseModal>

    <!-- Apply confirm -->
    <BaseModal :open="applyOpen" :title="t('wiring.applyConfirmTitle')" testid="wiring-apply-dialog" @close="applyOpen = false">
      <p class="small">{{ t('wiring.applyConfirmBody', { rows: sensorRows, cols: sensorCols, board: applyTargetLabel }) }}</p>
      <div class="callout info small mt-8"><AppIcon name="info" :size="14" /><span class="grow">{{ t('wiring.applyConfirmNote') }}</span></div>
      <div class="small mt-8">{{ t('wiring.applySummary', { rows: sensorRows, cols: sensorCols, rm: rowMapped, rt: boardRows, cm: colMapped, ct: boardCols }) }}</div>
      <label v-if="canSaveToCombo" class="check mt-8">
        <input v-model="applySaveToCombo" type="checkbox" data-testid="wiring-apply-save-combo" />
        <span>{{ t('wiring.applySaveCombo') }}</span>
      </label>
      <div v-if="draftCompat" class="callout small mt-8" :class="draftBlocked ? 'danger' : (draftNeedsAck ? 'warn' : 'info')" data-testid="wiring-apply-compat">
        <AppIcon :name="draftBlocked ? 'alertCircle' : (draftNeedsAck ? 'warning' : 'info')" :size="14" />
        <span class="grow">
          {{ t('compat.summaryLine', { models: compatModels, current: draftCompat.currentBoardModel, disposition: compatDisposition }) }}
          <template v-if="draftCompat.issues.length"><br />{{ compatIssueList }}</template>
        </span>
      </div>
      <label v-if="draftNeedsAck" class="check mt-8" data-testid="wiring-apply-ack-label">
        <input v-model="applyAck" type="checkbox" data-testid="wiring-apply-ack" />
        <span>{{ draftUnconfirmed ? t('combo.ackUnconfirmed') : t('combo.ackReview') }}</span>
      </label>
      <div v-if="pending" class="callout warn small mt-8"><AppIcon name="warning" :size="14" /><span class="grow">{{ t('wiring.pendingNotice') }}</span></div>
      <div v-if="applyError" class="callout danger small mt-8" data-testid="wiring-apply-error"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ applyError }}</span></div>
      <template #footer>
        <button type="button" class="btn" data-testid="wiring-apply-cancel" @click="applyOpen = false">{{ t('wiring.cancel') }}</button>
        <button type="button" class="btn primary" data-testid="wiring-apply-confirm" :disabled="draftBlocked || (draftNeedsAck && !applyAck)" @click="confirmApply"><AppIcon name="check" :size="14" /> {{ t('wiring.applyBtn') }}</button>
      </template>
    </BaseModal>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import AppIcon from '../components/AppIcon.vue';
import BaseModal from '../components/BaseModal.vue';
import { t } from '../i18n';
import { openPage, toast } from '../app/ui';
import {
  applyWiringMapping, assessWiringDraft, boards, clearMappingIntent, compatIssueText, compatLevelText, exportWiringPresetForMapping, findBoard, findSensorRecord,
  importWiringPresetFromFile, isBindingPending, localSensors, mappingIntent, saveWiringPreset, selectedBoardId,
  sensorLibrary, validateMappingDraft, wiringPresetList
} from '../app/workbench';
import { buildMapping, identityMapping, type SensorCombo, type WiringMapping } from '../core/sensor';
import { mappingForCombo, parsePresetRecord, presetByName } from '../core/sensor/builtin';

interface DraftSnapshot {
  rows: Array<number | null>;
  cols: Array<number | null>;
}
interface PresetOption {
  key: string;
  name: string;
  mapping: WiringMapping;
  presetId?: string;
}

const PREVIEW_CAP = 16;
const previewCap = PREVIEW_CAP;

const boardId = ref('');
const draftSampleId = ref('');
const boardSelectRef = ref<HTMLSelectElement | null>(null);
const presetSelectRef = ref<HTMLSelectElement | null>(null);
const rowDraft = ref<Array<number | null>>([]);
const colDraft = ref<Array<number | null>>([]);
const history = ref<DraftSnapshot[]>([]);
const histIndex = ref(0);
let suppressHistory = false;

const selectedPresetKey = ref('');
const loadedPresetId = ref('');
const loadedPresetName = ref('');
const presetMessage = ref('');

const switchOpen = ref(false);
const pendingBoardId = ref('');
const pasteOpen = ref(false);
const pasteRows = ref('');
const pasteCols = ref('');
const pasteError = ref('');
const swapOpen = ref(false);
const swapGroup = ref<'row' | 'col'>('row');
const swapA = ref(1);
const swapB = ref(2);
const swapError = ref('');
const presetOpen = ref(false);
const presetName = ref('');
const presetError = ref('');
const applyOpen = ref(false);
const applyTargetId = ref('');
const applyTargetSensorId = ref('');
const applyTargetLabel = ref('');
const applySaveToCombo = ref(false);
const applyAck = ref(false);
const applyError = ref('');
const lookupText = ref('');

const eligibleBoards = computed(() => boards.filter((b) => b.info !== null));
const board = computed(() => findBoard(boardId.value) ?? null);
const binding = computed(() => board.value?.binding ?? null);
const sensor = computed(() => findSensorRecord(draftSampleId.value) ?? null);
const boardRows = computed(() => board.value?.info?.rows ?? 0);
const boardCols = computed(() => board.value?.info?.cols ?? 0);
const sensorRows = computed(() => sensor.value?.device.array_rows ?? 0);
const sensorCols = computed(() => sensor.value?.device.array_cols ?? 0);
const pending = computed(() => (board.value ? isBindingPending(board.value) : false));
const canSaveToCombo = computed(() => {
  const bind = binding.value;
  if (!bind) return false;
  // A combo snapshot can only be written for a locally created/imported sample (built-ins are read-only).
  return Boolean(bind.comboId) && bind.sensorId === draftSampleId.value && localSensors.some((s) => s.id === bind.sensorId);
});

const rowMapped = computed(() => rowDraft.value.filter((v) => v !== null).length);
const colMapped = computed(() => colDraft.value.filter((v) => v !== null).length);
const stats = computed(() => ({
  rm: rowMapped.value, rt: boardRows.value, cm: colMapped.value, ct: boardCols.value,
  points: sensorRows.value * sensorCols.value,
  rowMissing: boardRows.value - rowMapped.value, colMissing: boardCols.value - colMapped.value
}));
const validation = computed(() => {
  if (!board.value || !board.value.info) return { ok: false, error: t('wiring.noBoard') };
  if (!sensor.value) return { ok: false, error: t('wiring.chooseSample') };
  return validateMappingDraft(rowDraft.value, colDraft.value, sensorRows.value, sensorCols.value, boardRows.value, boardCols.value);
});
// Round 4: applicability of the current draft (base combo or declared combo matching this mapping).
const draftAssessment = computed(() => {
  if (!board.value?.info || !sensor.value) return null;
  const m = draftMapping();
  if (!m) return null;
  return assessWiringDraft(boardId.value, draftSampleId.value, m);
});
const draftCompat = computed(() => draftAssessment.value?.applicability ?? null);
const draftBlocked = computed(() => Boolean(draftCompat.value?.blocked));
const draftUnconfirmed = computed(() => Boolean(draftCompat.value?.unconfirmedSwipe));
const draftNeedsAck = computed(() => Boolean(draftCompat.value && (draftCompat.value.level === 'review' || draftCompat.value.unconfirmedSwipe)));
const compatDisposition = computed(() => (draftCompat.value ? compatLevelText(draftCompat.value) : ''));
const compatModels = computed(() => (draftCompat.value?.declaredBoardModels.length ? draftCompat.value.declaredBoardModels.join(', ') : t('compat.unrestricted')));
const compatIssueList = computed(() => (draftCompat.value ? draftCompat.value.issues.map((i) => compatIssueText(i)).join('；') : ''));

const dirty = computed(() => {
  if (!sensor.value) return false;
  const bind = binding.value;
  if (bind && bind.sensorId === draftSampleId.value && signature(rowDraft.value, colDraft.value) === signature(bind.rowToSensor, bind.colToSensor)) return false;
  if (!bind && rowDraft.value.every((v) => v === null) && colDraft.value.every((v) => v === null)) return false;
  return true;
});
const canUndo = computed(() => histIndex.value > 0);
const canRedo = computed(() => histIndex.value < history.value.length - 1);
const swapCount = computed(() => (swapGroup.value === 'row' ? boardRows.value : boardCols.value));

const reverseRows = computed(() => {
  const arr = new Array<number>(sensorRows.value + 1).fill(0);
  rowDraft.value.forEach((v, i) => {
    if (v !== null && v >= 1 && v <= sensorRows.value && arr[v] === 0) arr[v] = i + 1;
  });
  return arr;
});
const reverseCols = computed(() => {
  const arr = new Array<number>(sensorCols.value + 1).fill(0);
  colDraft.value.forEach((v, i) => {
    if (v !== null && v >= 1 && v <= sensorCols.value && arr[v] === 0) arr[v] = i + 1;
  });
  return arr;
});
const sensorPreviewCols = computed(() => Math.min(sensorCols.value, previewCap));
const sensorPreviewRows = computed(() => Math.min(sensorRows.value, previewCap));
const boardPreviewCols = computed(() => Math.min(boardCols.value, previewCap));
const boardPreviewRows = computed(() => Math.min(boardRows.value, previewCap));
const sensorTruncated = computed(() => sensorRows.value > previewCap || sensorCols.value > previewCap);
const boardTruncated = computed(() => boardRows.value > previewCap || boardCols.value > previewCap);

const sensorMatrix = computed(() => {
  const rows: Array<{ r: number; cells: Array<{ r: number; c: number; label: string; mapped: boolean; title: string }> }> = [];
  for (let r = 1; r <= sensorPreviewRows.value; r++) {
    const cells = [];
    for (let c = 1; c <= sensorPreviewCols.value; c++) {
      const br = reverseRows.value[r] ?? 0;
      const bc = reverseCols.value[c] ?? 0;
      const mapped = br > 0 && bc > 0;
      cells.push({
        r, c, mapped,
        label: mapped ? 'R' + br + '/C' + bc : '—',
        title: mapped ? 'S' + r + '/C' + c + ' ← R' + br + '/C' + bc : 'S' + r + '/C' + c + ' · ' + t('wiring.unconnected')
      });
    }
    rows.push({ r, cells });
  }
  return rows;
});
const boardMatrix = computed(() => {
  const rows: Array<{ r: number; cells: Array<{ r: number; c: number; label: string; mapped: boolean; title: string }> }> = [];
  for (let br = 1; br <= boardPreviewRows.value; br++) {
    const cells = [];
    for (let bc = 1; bc <= boardPreviewCols.value; bc++) {
      const sr = rowDraft.value[br - 1];
      const sc = colDraft.value[bc - 1];
      const mapped = sr !== null && sr !== undefined && sc !== null && sc !== undefined;
      cells.push({
        r: br, c: bc, mapped,
        label: mapped ? 'S' + sr + '/' + sc : '—',
        title: mapped ? 'R' + br + '/C' + bc + ' → S' + sr + '/C' + sc : 'R' + br + '/C' + bc + ' · ' + t('wiring.unconnected')
      });
    }
    rows.push({ r: br, cells });
  }
  return rows;
});

const lookupState = computed(() => {
  const raw = lookupText.value.trim();
  if (!raw) return { text: '', ok: false, empty: true };
  const m = raw.match(/^R?\s*(\d+)\s*[,，/\s]\s*C?\s*(\d+)$/i);
  if (!m) return { text: t('wiring.reverseLookupInvalid'), ok: false, empty: false };
  const sr = Number(m[1]);
  const sc = Number(m[2]);
  if (!Number.isInteger(sr) || !Number.isInteger(sc) || sr < 1 || sc < 1 || sr > sensorRows.value || sc > sensorCols.value) {
    return { text: t('wiring.reverseLookupInvalid'), ok: false, empty: false };
  }
  const br = reverseRows.value[sr] ?? 0;
  const bc = reverseCols.value[sc] ?? 0;
  if (!br || !bc) return { text: t('wiring.reverseLookupNone', { r: sr, c: sc }), ok: false, empty: false };
  return { text: t('wiring.reverseLookupResult', { r: sr, c: sc, br, bc }), ok: true, empty: false };
});

const presetOptions = computed<PresetOption[]>(() => {
  const b = board.value;
  if (!b || !b.info || !sensor.value) return [];
  const br = boardRows.value;
  const bc = boardCols.value;
  const sr = sensorRows.value;
  const sc = sensorCols.value;
  const out: PresetOption[] = [];
  const seen = new Set<string>();
  function add(name: string, mapping: WiringMapping, key: string, presetId?: string): void {
    if (mapping.boardRows !== br || mapping.boardCols !== bc) return;
    if (mapping.sensorRows !== sr || mapping.sensorCols !== sc) return;
    const sig = signature(mapping.row_to_sensor, mapping.col_to_sensor);
    if (seen.has(sig)) return;
    seen.add(sig);
    out.push({ key, name, mapping, presetId });
  }
  if (br === 12 && bc === 12 && sr === 12 && sc === 12) {
    const id12 = presetByName('identity12');
    if (id12) add(t('wiring.presetIdentity'), id12, 'identity12');
  }
  if (br === 12 && bc === 12 && sr === 9 && sc === 9) {
    const sub = presetByName('subset9x9');
    if (sub) add(t('wiring.presetS09'), sub, 'subset9x9');
  }
  if (br === 32 && bc === 32 && sr === 32 && sc === 32) {
    const id32 = presetByName('identity32');
    if (id32) add(t('wiring.presetIdentity'), id32, 'identity32');
  }
  if (br === sr && bc === sc) {
    add(t('wiring.identityBoard'), identityMapping(br, bc, { boardId: b.identityKey, profileId: null, mappingId: 'identity-' + br + 'x' + bc }), 'identityBoard');
  }
  for (const rec of wiringPresetList.value) {
    const parsed = parsePresetRecord(rec);
    if (!parsed) continue;
    add(parsed.name || rec.name, parsed.mapping, 'preset:' + rec.id, rec.id);
  }
  return out;
});

function signature(rows: Array<number | null>, cols: Array<number | null>): string {
  return rows.map((v) => (v === null || v === undefined ? '-' : String(v))).join(',') + '|' + cols.map((v) => (v === null || v === undefined ? '-' : String(v))).join(',');
}
function presetLabel(opt: PresetOption): string {
  return opt.name + ' · ' + t('wiring.presetDimsShort', {
    r: opt.mapping.boardRows, c: opt.mapping.boardCols, sr: opt.mapping.sensorRows, sc: opt.mapping.sensorCols
  });
}
function gridStyle(cols: number): Record<string, string> {
  return {
    gridTemplateColumns: '30px repeat(' + Math.max(1, cols) + ', minmax(0, 1fr))',
    maxWidth: 30 + Math.max(1, cols) * 56 + 'px'
  };
}

function clearPresetProvenance(): void {
  loadedPresetId.value = '';
  loadedPresetName.value = '';
}

function snapshotState(): DraftSnapshot {
  return { rows: [...rowDraft.value], cols: [...colDraft.value] };
}
function applySnapshot(snap: DraftSnapshot): void {
  suppressHistory = true;
  rowDraft.value = [...snap.rows];
  colDraft.value = [...snap.cols];
  nextTick(() => { suppressHistory = false; });
}
function pushHistory(): void {
  if (suppressHistory) return;
  const snap = snapshotState();
  const cur = history.value[histIndex.value];
  if (cur && signature(cur.rows, cur.cols) === signature(snap.rows, snap.cols)) return;
  history.value = history.value.slice(0, histIndex.value + 1);
  history.value.push(snap);
  histIndex.value = history.value.length - 1;
}
function setDraft(rows: Array<number | null>, cols: Array<number | null>): void {
  suppressHistory = true;
  rowDraft.value = [...rows];
  colDraft.value = [...cols];
  const snap: DraftSnapshot = { rows: [...rows], cols: [...cols] };
  history.value = history.value.slice(0, histIndex.value + 1);
  history.value.push(snap);
  histIndex.value = history.value.length - 1;
  nextTick(() => { suppressHistory = false; });
}

function blankDraftForTarget(): void {
  const rows: Array<number | null> = Array.from({ length: boardRows.value }, () => null);
  const cols: Array<number | null> = Array.from({ length: boardCols.value }, () => null);
  suppressHistory = true;
  rowDraft.value = rows;
  colDraft.value = cols;
  history.value = [{ rows: [...rows], cols: [...cols] }];
  histIndex.value = 0;
  clearPresetProvenance();
  selectedPresetKey.value = '';
  presetMessage.value = '';
  applyError.value = '';
  nextTick(() => { suppressHistory = false; });
}

function loadApplied(): void {
  const b = board.value;
  const bind = binding.value;
  const rows = bind ? [...bind.rowToSensor] : Array.from({ length: b?.info?.rows ?? 0 }, () => null);
  const cols = bind ? [...bind.colToSensor] : Array.from({ length: b?.info?.cols ?? 0 }, () => null);
  suppressHistory = true;
  rowDraft.value = rows;
  colDraft.value = cols;
  history.value = [{ rows: [...rows], cols: [...cols] }];
  histIndex.value = 0;
  clearPresetProvenance();
  selectedPresetKey.value = '';
  presetMessage.value = '';
  applyError.value = '';
  nextTick(() => { suppressHistory = false; });
}

function sensorOptionLabel(rec: { device: { name: string; short_code?: string | null; array_rows?: number | null; array_cols?: number | null; combos?: unknown[] } }): string {
  const d = rec.device;
  const short = d.short_code ? d.short_code + ' · ' : '';
  const comboCount = Array.isArray(d.combos) ? d.combos.length : 0;
  return short + d.name + ' (' + (d.array_rows ?? '?') + '×' + (d.array_cols ?? '?') + ')' + (comboCount === 0 ? ' · ' + t('wiring.noDeclaredComboShort') : '');
}

function bindingSignatureKey(): string {
  const bind = binding.value;
  return boardId.value + '|' + (bind
    ? [bind.sensorId, bind.revisionId ?? '', bind.comboId ?? '', bind.mappingId ?? '', signature(bind.rowToSensor, bind.colToSensor)].join('~')
    : '');
}

let suppressBindingSyncKey = '';

/** Draft target follows the effective binding unless a user draft / onboarding intent says otherwise. */
function syncTargetFromEffective(): void {
  const b = board.value;
  if (b?.binding && findSensorRecord(b.binding.sensorId)) {
    draftSampleId.value = b.binding.sensorId;
    loadApplied();
  } else {
    draftSampleId.value = '';
    blankDraftForTarget();
  }
}

/** Load an unconfirmed swipe draft into the editor so the user can inspect/correct it (never auto-adopts it). */
function loadPendingSwipeDraft(): boolean {
  const b = board.value;
  const s = sensor.value;
  if (!b?.info || !s) return false;
  const dev = s.device;
  for (let i = 0; i < dev.combos.length; i++) {
    const combo = dev.combos[i]!;
    if (combo.wiring?.source !== 'swipe' || combo.wiring?.confirmed === true) continue;
    const m = mappingForCombo(dev, i, b.info.rows, b.info.cols);
    if (!m) continue;
    setDraft(m.row_to_sensor, m.col_to_sensor);
    loadedPresetId.value = '';
    loadedPresetName.value = '';
    selectedPresetKey.value = '';
    presetMessage.value = t('wiring.unconfirmedLoaded');
    return true;
  }
  return false;
}

function consumeMappingIntent(): void {
  if (!mappingIntent.nonce) {
    syncTargetFromEffective();
    return;
  }
  const intentBoard = findBoard(mappingIntent.boardId);
  const sensorId = mappingIntent.sensorId;
  const mode = mappingIntent.mode;
  if (!intentBoard || !intentBoard.info) {
    clearMappingIntent();
    syncTargetFromEffective();
    return;
  }
  const previousKey = bindingSignatureKey();
  boardId.value = intentBoard.id;
  clearMappingIntent();
  const target = sensorId && findSensorRecord(sensorId) ? sensorId : '';
  if (target) {
    draftSampleId.value = target;
    if (!loadPendingSwipeDraft()) blankDraftForTarget();
  } else if (intentBoard.binding && findSensorRecord(intentBoard.binding.sensorId)) {
    draftSampleId.value = intentBoard.binding.sensorId;
    loadApplied();
  } else {
    draftSampleId.value = '';
    blankDraftForTarget();
  }
  // Suppress the immediate binding-watcher sync caused by selecting the intent board.
  suppressBindingSyncKey = bindingSignatureKey();
  nextTick(() => { if (suppressBindingSyncKey) suppressBindingSyncKey = ''; });
  if (mode === 'preset') {
    nextTick(() => {
      presetSelectRef.value?.focus();
      presetMessage.value = target ? t('wiring.choosePresetHint') : t('wiring.choosePresetSampleFirst');
    });
  }
}

function onDraftSensorChange(): void {
  const b = board.value;
  if (b?.binding && b.binding.sensorId === draftSampleId.value) {
    loadApplied();
    return;
  }
  if (!loadPendingSwipeDraft()) blankDraftForTarget();
}

/** Cancel the draft / onboarding intent. Never touches the effective binding or the active session. */
function cancelDraft(): void {
  clearMappingIntent();
  const b = board.value;
  if (b?.binding && findSensorRecord(b.binding.sensorId)) {
    draftSampleId.value = b.binding.sensorId;
    loadApplied();
  } else {
    draftSampleId.value = '';
    blankDraftForTarget();
  }
  toast('info', t('wiring.draftCancelled'), 2600);
}

function undo(): void {
  if (!canUndo.value) return;
  histIndex.value -= 1;
  applySnapshot(history.value[histIndex.value]!);
  clearPresetProvenance();
}
function redo(): void {
  if (!canRedo.value) return;
  histIndex.value += 1;
  applySnapshot(history.value[histIndex.value]!);
  clearPresetProvenance();
}
function resetDraft(): void {
  const b = board.value;
  if (b?.binding && b.binding.sensorId === draftSampleId.value) loadApplied();
  else blankDraftForTarget();
}

function onRowChange(i: number, ev: Event): void {
  const raw = (ev.target as HTMLSelectElement).value;
  rowDraft.value[i] = raw === '' ? null : Number(raw);
  clearPresetProvenance();
}
function onColChange(i: number, ev: Event): void {
  const raw = (ev.target as HTMLSelectElement).value;
  colDraft.value[i] = raw === '' ? null : Number(raw);
  clearPresetProvenance();
}
function reverseRowsDraft(): void {
  setDraft([...rowDraft.value].reverse(), [...colDraft.value]);
  clearPresetProvenance();
}
function reverseColsDraft(): void {
  setDraft([...rowDraft.value], [...colDraft.value].reverse());
  clearPresetProvenance();
}

function draftMapping(): WiringMapping | null {
  const b = board.value;
  if (!b || !b.info || !sensor.value) return null;
  if (!validation.value.ok) return null;
  try {
    return buildMapping({
      boardRows: boardRows.value,
      boardCols: boardCols.value,
      row_to_sensor: rowDraft.value,
      col_to_sensor: colDraft.value,
      sensorRows: sensorRows.value,
      sensorCols: sensorCols.value,
      axisSwap: false,
      boardId: b.identityKey,
      profileId: null,
      mappingId: loadedPresetId.value ? 'preset-' + loadedPresetId.value : 'manual',
      mappingVersion: 1
    });
  } catch {
    return null;
  }
}

// Board selection: target switch with a dirty-draft guard.
function restoreBoardSelect(): void {
  nextTick(() => {
    if (boardSelectRef.value) boardSelectRef.value.value = boardId.value;
  });
}
function onBoardSelect(ev: Event): void {
  const next = (ev.target as HTMLSelectElement).value;
  if (next === boardId.value) return;
  if (!next) {
    restoreBoardSelect();
    return;
  }
  if (dirty.value) {
    pendingBoardId.value = next;
    switchOpen.value = true;
    return;
  }
  boardId.value = next;
}
function cancelSwitch(): void {
  switchOpen.value = false;
  pendingBoardId.value = '';
  restoreBoardSelect();
}
function confirmSwitch(): void {
  if (pendingBoardId.value) boardId.value = pendingBoardId.value;
  switchOpen.value = false;
  pendingBoardId.value = '';
}

// Presets
function loadSelectedPreset(): void {
  const opt = presetOptions.value.find((o) => o.key === selectedPresetKey.value);
  if (!opt) return;
  setDraft(opt.mapping.row_to_sensor, opt.mapping.col_to_sensor);
  loadedPresetId.value = opt.presetId ?? opt.key;
  loadedPresetName.value = opt.name;
  presetMessage.value = t('wiring.loadedPreset', { name: opt.name });
  toast('info', t('wiring.loadedPreset', { name: opt.name }), 3000);
}
function openSavePreset(): void {
  if (!validation.value.ok) {
    toast('warn', t('wiring.presetIncomplete'), 3200);
    return;
  }
  const base = loadedPresetName.value || ((board.value?.label ?? 'ArrayReader') + ' ' + t('wiring.exportDefaultName'));
  presetName.value = base;
  presetError.value = '';
  presetOpen.value = true;
}
function savePresetConfirm(): void {
  presetError.value = '';
  const name = presetName.value.trim();
  if (!name) {
    presetError.value = t('wiring.savePresetInvalidName');
    return;
  }
  const mapping = draftMapping();
  if (!mapping) {
    presetError.value = t('wiring.presetIncomplete');
    return;
  }
  const rec = saveWiringPreset(name, mapping, boardId.value);
  if (!rec) {
    presetError.value = t('wiring.invalidMapping', { reason: t('wiring.presetIncomplete') });
    return;
  }
  presetOpen.value = false;
  selectedPresetKey.value = 'preset:' + rec.id;
  loadedPresetId.value = rec.id;
  loadedPresetName.value = rec.name;
  presetMessage.value = t('wiring.savePresetSaved', { name: rec.name });
}
function doExportPreset(): void {
  if (!validation.value.ok) {
    toast('warn', t('wiring.presetIncomplete'), 3200);
    return;
  }
  const mapping = draftMapping();
  if (!mapping) return;
  const name = loadedPresetName.value || ((board.value?.label ?? 'ArrayReader') + ' ' + t('wiring.exportDefaultName'));
  exportWiringPresetForMapping(name, mapping, boardId.value);
}
async function doImportPreset(): Promise<void> {
  const res = await importWiringPresetFromFile();
  if (!res) return;
  const m = res.mapping;
  if (m.boardRows !== boardRows.value || m.boardCols !== boardCols.value || m.sensorRows !== sensorRows.value || m.sensorCols !== sensorCols.value) {
    toast('warn', t('wiring.importedMismatch', { name: res.name }), 4200);
    return;
  }
  setDraft(m.row_to_sensor, m.col_to_sensor);
  loadedPresetId.value = res.record.id;
  loadedPresetName.value = res.name;
  selectedPresetKey.value = 'preset:' + res.record.id;
  presetMessage.value = t('wiring.importedPresetLoaded', { name: res.name });
  toast('ok', t('wiring.importedPresetLoaded', { name: res.name }), 3200);
}

// Paste
function openPaste(): void {
  pasteRows.value = rowDraft.value.map((v) => (v === null ? '-' : String(v))).join(', ');
  pasteCols.value = colDraft.value.map((v) => (v === null ? '-' : String(v))).join(', ');
  pasteError.value = '';
  pasteOpen.value = true;
}
function parseMappingLine(text: string, length: number, max: number): { ok: boolean; values?: Array<number | null>; error?: 'count' | 'range'; count: number } {
  const trimmed = text.trim().replace(/[,，;；\s]+$/g, '');
  let tokens: string[];
  if (trimmed === '') tokens = [];
  else if (/[,，;；]/.test(trimmed)) tokens = trimmed.split(/[,，;；]/).map((s) => s.trim());
  else tokens = trimmed.split(/\s+/);
  const count = tokens.length;
  if (count !== length) return { ok: false, error: 'count', count };
  const values: Array<number | null> = [];
  let rangeBad = false;
  for (const tok of tokens) {
    const clean = tok.trim();
    if (clean === '' || clean === '-' || clean === '—' || clean === '–' || clean.toLowerCase() === 'null') {
      values.push(null);
      continue;
    }
    const n = Number(clean);
    if (!Number.isInteger(n) || n < 1 || n > max) {
      rangeBad = true;
      values.push(null);
      continue;
    }
    values.push(n);
  }
  if (rangeBad) return { ok: false, error: 'range', count };
  return { ok: true, values, count };
}
function applyPaste(): void {
  pasteError.value = '';
  const rowsRes = parseMappingLine(pasteRows.value, boardRows.value, sensorRows.value);
  const colsRes = parseMappingLine(pasteCols.value, boardCols.value, sensorCols.value);
  if (rowsRes.error === 'count' || colsRes.error === 'count') {
    pasteError.value = t('wiring.pasteCountMismatch', {
      r: boardRows.value, c: boardCols.value, rn: rowsRes.count, cn: colsRes.count
    });
    return;
  }
  if (rowsRes.error === 'range' || colsRes.error === 'range') {
    pasteError.value = t('wiring.pasteRange', { rmax: sensorRows.value, cmax: sensorCols.value });
    return;
  }
  setDraft(rowsRes.values!, colsRes.values!);
  clearPresetProvenance();
  pasteOpen.value = false;
}

// Swap
function openSwap(): void {
  swapGroup.value = 'row';
  swapA.value = 1;
  swapB.value = Math.min(2, Math.max(1, boardRows.value));
  swapError.value = '';
  swapOpen.value = true;
}
function setSwapGroup(group: 'row' | 'col'): void {
  swapGroup.value = group;
  swapA.value = 1;
  swapB.value = Math.min(2, Math.max(1, swapCount.value));
  swapError.value = '';
}
function doSwap(): void {
  const a = Number(swapA.value);
  const b = Number(swapB.value);
  if (a === b) {
    swapError.value = t('wiring.swapSame');
    return;
  }
  const rows = [...rowDraft.value];
  const cols = [...colDraft.value];
  if (swapGroup.value === 'row') {
    const tmp = rows[a - 1] ?? null;
    rows[a - 1] = rows[b - 1] ?? null;
    rows[b - 1] = tmp;
  } else {
    const tmp = cols[a - 1] ?? null;
    cols[a - 1] = cols[b - 1] ?? null;
    cols[b - 1] = tmp;
  }
  setDraft(rows, cols);
  clearPresetProvenance();
  swapOpen.value = false;
}

// Apply
function requestApply(): void {
  if (!validation.value.ok || !board.value || !sensor.value || draftBlocked.value) return;
  applyTargetId.value = boardId.value;
  applyTargetSensorId.value = draftSampleId.value;
  applyTargetLabel.value = board.value.label + ' · ' + sensor.value.device.name;
  applySaveToCombo.value = false;
  applyAck.value = false;
  applyError.value = '';
  applyOpen.value = true;
}
function confirmApply(): void {
  applyError.value = '';
  if (!board.value || !sensor.value || boardId.value !== applyTargetId.value || draftSampleId.value !== applyTargetSensorId.value) {
    applyError.value = t('wiring.applyConflict');
    return;
  }
  if (!validation.value.ok) {
    applyError.value = t('wiring.incomplete', stats.value);
    return;
  }
  const mapping = draftMapping();
  if (!mapping) {
    applyError.value = t('wiring.invalidMapping', { reason: '' });
    return;
  }
  if (draftNeedsAck.value && !applyAck.value) {
    applyError.value = t('combo.ackRequired');
    return;
  }
  const res = applyWiringMapping(boardId.value, mapping, {
    saveToCombo: applySaveToCombo.value && canSaveToCombo.value,
    presetId: loadedPresetId.value || undefined,
    sensorId: draftSampleId.value,
    mappingId: loadedPresetId.value ? 'preset-' + loadedPresetId.value : 'manual',
    allowReview: applyAck.value,
    confirmWiring: applyAck.value
  });
  if (!res.ok) {
    applyError.value = res.error ?? t('wiring.invalidMapping', { reason: '' });
    return;
  }
  applyOpen.value = false;
  loadApplied();
}

watch(
  () => eligibleBoards.value.map((b) => b.id).join('|'),
  (ids) => {
    const list = ids ? ids.split('|') : [];
    if (!list.includes(boardId.value)) {
      boardId.value = selectedBoardId.value && list.includes(selectedBoardId.value) ? selectedBoardId.value : (list[0] ?? '');
    }
  },
  { immediate: true }
);
watch(
  () => mappingIntent.nonce,
  (nonce) => {
    if (nonce) consumeMappingIntent();
  },
  { immediate: true }
);
watch(
  () => bindingSignatureKey(),
  (key) => {
    if (key && key === suppressBindingSyncKey) {
      suppressBindingSyncKey = '';
      return;
    }
    if (mappingIntent.nonce) return;
    syncTargetFromEffective();
  },
  { immediate: true }
);
watch(() => signature(rowDraft.value, colDraft.value), () => pushHistory());
// Menu / command-palette undo-redo events reuse the same draft history (no duplicate command dispatch).
// 菜单与命令面板的撤销/重做复用同一份草稿历史，避免重复派发命令。
function onUndoEvent(): void { undo(); }
function onRedoEvent(): void { redo(); }
onMounted(() => {
  window.addEventListener('arrayreader:wiring-undo', onUndoEvent);
  window.addEventListener('arrayreader:wiring-redo', onRedoEvent);
});
onBeforeUnmount(() => {
  window.removeEventListener('arrayreader:wiring-undo', onUndoEvent);
  window.removeEventListener('arrayreader:wiring-redo', onRedoEvent);
});
watch(
  () => presetOptions.value.map((o) => o.key).join('|'),
  (keys) => {
    if (selectedPresetKey.value && !keys.split('|').includes(selectedPresetKey.value)) selectedPresetKey.value = '';
  },
  { immediate: true }
);
</script>

<style scoped>
.wiring-inner { max-width: 1320px; }
.target-card { padding: 12px 14px; }
.target-row { display: flex; align-items: flex-end; gap: 12px; flex-wrap: wrap; }
.target-field { display: flex; flex-direction: column; gap: 3px; min-width: 220px; flex: 0 1 300px; }
.target-info { min-width: 0; flex: 1 1 260px; }
.actions-card { padding: 10px 12px; margin-top: 12px; }
.action-group { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; }
.validation-bar { display: flex; align-items: flex-start; gap: 7px; margin-top: 11px; padding: 8px 11px; border-radius: var(--radius); border: 1px solid var(--border); font-size: var(--fs-sm); line-height: 1.45; }
.validation-bar.ok { background: color-mix(in srgb, var(--ok, var(--accent)) 8%, var(--panel)); border-color: color-mix(in srgb, var(--ok, var(--accent)) 36%, var(--border)); }
.validation-bar.bad { background: color-mix(in srgb, var(--warning, #c88a1e) 9%, var(--panel)); border-color: color-mix(in srgb, var(--warning, #c88a1e) 42%, var(--border)); }
.validation-bar .app-icon { margin-top: 1px; flex: 0 0 auto; }
.wiring-grid { display: grid; grid-template-columns: minmax(0, 1.45fr) minmax(0, 1fr); gap: 12px; margin-top: 12px; align-items: start; }
.map-panel, .preset-panel, .preview-panel { padding: 12px 13px; }
.map-columns { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.map-col { min-width: 0; }
.map-head { display: flex; align-items: center; justify-content: space-between; gap: 6px; font-size: var(--fs-sm); font-weight: 600; margin-bottom: 6px; }
.line-list { display: flex; flex-direction: column; gap: 3px; max-height: 460px; overflow: auto; padding-right: 3px; }
.line-item { display: flex; align-items: center; gap: 5px; min-width: 0; }
.line-label { width: 32px; flex: 0 0 auto; text-align: right; font-size: var(--fs-xs); color: var(--weak); }
.line-item .select { min-width: 0; flex: 1; flex-basis: 70px; font-size: var(--fs-xs); min-height: 26px; padding: 2px 6px; }
.line-item .app-icon { color: var(--weak); flex: 0 0 auto; }
.preset-panel .field > span { font-size: var(--fs-xs); }
.preset-panel .select { font-size: var(--fs-sm); }
.preview-head { display: flex; align-items: baseline; gap: 10px; flex-wrap: wrap; margin-bottom: 2px; }
.preview-head .section-title { margin-bottom: 0; }
.preview-grid { display: grid; gap: 2px; width: 100%; margin-top: 7px; }
.preview-grid .gh { text-align: center; color: var(--weak); font-size: 9px; padding: 2px 0; font-family: var(--font-mono); }
.preview-grid .cell { display: flex; align-items: center; justify-content: center; min-height: 26px; min-width: 0; padding: 1px; border: 1px solid var(--border-soft); border-radius: 3px; background: var(--panel-soft); font-family: var(--font-mono); font-size: 9px; white-space: nowrap; overflow: hidden; }
.preview-grid.raw .cell { background: color-mix(in srgb, var(--accent) 4%, var(--panel)); }
.preview-grid .cell.unmapped { opacity: 0.5; border-style: dashed; }
.lookup-row { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; margin-top: 10px; }
.lookup-label { flex: 0 0 auto; }
.lookup-input { width: 170px; flex: 0 1 170px; }
.lookup-result { color: var(--weak); overflow-wrap: anywhere; }
.lookup-result.ok { color: var(--ok, var(--accent)); font-weight: 560; }
.lookup-result.err { color: var(--warning, #b27400); }
.soft-hr { height: 1px; background: var(--border-soft); margin: 13px 0 11px; }
@media (max-width: 1080px) {
  .wiring-grid { grid-template-columns: 1fr; }
  .line-list { max-height: 300px; }
}
@media (max-width: 680px) {
  .map-columns { grid-template-columns: 1fr; }
  .target-field { flex-basis: 100%; }
  .preview-grid .cell { min-height: 23px; font-size: 8px; }
  .preview-grid .gh { font-size: 8px; }
  .target-card, .map-panel, .preset-panel, .preview-panel { padding: 10px; }
  .actions-card { padding: 8px; }
}
.draft-target-row { display: flex; gap: 12px; align-items: flex-end; flex-wrap: wrap; }
.draft-target-row .field { min-width: 220px; flex: 0 1 360px; }
.draft-target-meta { flex: 1 1 240px; min-width: 0; }
</style>
