<template>
  <!-- Serial connection -->
  <BaseModal :open="serialDialog.open" :title="t('serial.permissionTitle')" testid="serial-dialog" :persistent="serialDialog.busy" @close="closeSerialDialog">
    <div class="steps">
      <div class="step"><span class="step-no">1</span><span>{{ t('serial.step1') }}</span></div>
      <div class="step"><span class="step-no">2</span><span>{{ t('serial.step2') }}</span></div>
      <div class="step"><span class="step-no">3</span><span>{{ t('serial.step3') }}</span></div>
    </div>
    <div class="callout small mt-12" :class="serialSupported ? 'info' : 'warn'">
      <AppIcon :name="serialSupported ? 'usb' : 'warning'" :size="15" />
      <span class="grow">{{ serialSupportText }}</span>
    </div>
    <div v-if="serialDialog.errorText" class="callout small mt-8" :class="serialDialog.errorKind === 'cancelled' ? 'info' : 'danger'" data-testid="serial-error">
      <AppIcon :name="serialDialog.errorKind === 'cancelled' ? 'info' : 'alertCircle'" :size="15" />
      <span class="grow">{{ serialDialog.errorText }}</span>
    </div>
    <div class="muted xs mt-10">{{ t('serial.wait') }}</div>
    <div class="muted xs mt-4">{{ t('serial.realWarning') }}</div>
    <template #footer>
      <button type="button" class="btn" :disabled="serialDialog.busy" data-testid="serial-cancel" @click="closeSerialDialog">{{ t('serial.cancel') }}</button>
      <button type="button" class="btn primary" :disabled="serialDialog.busy || !serialSupported" data-testid="serial-connect" @click="connectRealDevice">
        <AppIcon name="usb" :size="14" /> {{ serialDialog.busy ? t('serial.connecting') : (serialDialog.errorKind ? t('serial.pickAgain') : t('serial.pick')) }}
      </button>
    </template>
  </BaseModal>

  <!-- Stop all -->
  <BaseModal :open="stopAllDialog.open" :title="t('dialog.stopAllTitle')" testid="stop-all-dialog" @close="stopAllDialog.open = false">
    <p class="small">{{ t('dialog.stopAllBody') }}</p>
    <ul class="target-list">
      <li v-for="target in stopAllDialog.targets" :key="target.boardId">
        <span>{{ t('dialog.stopAllList', { board: target.label, sid: target.sid, state: stateLabel(target.boardId) }) }}</span>
        <span v-if="target.recordingName" class="rec-line">{{ t('dialog.stopAllRecording', { name: target.recordingName }) }}</span>
      </li>
    </ul>
    <div v-if="stopAllDialog.notice" class="callout warn small mt-8" data-testid="stop-all-notice"><AppIcon name="warning" :size="14" /><span class="grow">{{ stopAllDialog.notice }}</span></div>
    <div class="muted xs mt-8">{{ t('dialog.stopAllNote') }}</div>
    <template #footer>
      <button type="button" class="btn" @click="stopAllDialog.open = false">{{ t('common.cancel') }}</button>
      <button type="button" class="btn danger solid" data-testid="stop-all-confirm" @click="confirmStopAll"><AppIcon name="stop" :size="14" /> {{ t('dialog.stopAllConfirm') }}</button>
    </template>
  </BaseModal>

  <!-- Rate change -->
  <BaseModal :open="rateDialog.open" :title="t('dialog.confirmRateTitle')" testid="rate-dialog" @close="closeRateDialog">
    <div v-if="rateBoard" class="small">
      <strong>{{ rateBoard.label }}</strong>
      <span class="muted"> · {{ t('dialog.confirmRateTitle') }}</span>
    </div>
    <p v-if="rateDialog.needsRecordingConfirm" class="callout warn small mt-8" data-testid="rate-recording-warning">
      <AppIcon name="warning" :size="15" /><span class="grow">{{ t('dialog.confirmRateBody', { board: rateBoard ? rateBoard.label : '' }) }}</span>
    </p>
    <label class="field mt-10">
      <span>{{ t('sidebar.rate') }} ({{ t('sidebar.rateUnit') }})</span>
      <input
        v-model="rateDialog.text"
        class="input mono"
        inputmode="decimal"
        autocomplete="off"
        :aria-label="t('sidebar.rate')"
        data-testid="rate-dialog-input"
        :disabled="rateDialog.stopping"
        @keydown.enter.prevent="submitRate"
      />
    </label>
    <div v-if="rateHint" class="muted xs mt-4">{{ rateHint }}</div>
    <div v-if="ratePresets.length" class="row gap-6 wrap mt-8">
      <span class="muted xs">{{ t('sidebar.ratePreset') }}</span>
      <button
        v-for="preset in ratePresets"
        :key="preset.mhz"
        type="button"
        class="chip clickable"
        :class="{ active: rateDialog.text.trim() === formatMhz(preset.mhz) }"
        :data-testid="'rate-preset-' + formatMhz(preset.mhz)"
        @click="rateDialog.text = formatMhz(preset.mhz)"
      >{{ formatMhz(preset.mhz) }} {{ t('sidebar.rateUnit') }}</button>
    </div>
    <div v-if="rateCheck && !rateCheck.ok" class="callout danger small mt-8" data-testid="rate-invalid">
      <AppIcon name="alertCircle" :size="14" /><span class="grow">{{ rateErrorText }}</span>
    </div>
    <div v-if="rateDialog.error" class="callout danger small mt-8" data-testid="rate-error">
      <AppIcon name="alertCircle" :size="14" /><span class="grow">{{ rateDialog.error }}</span>
    </div>
    <div class="muted xs mt-8">{{ t('rate.ackNote') }}</div>
    <template #footer>
      <button type="button" class="btn" :disabled="rateDialog.stopping" @click="closeRateDialog">{{ rateDialog.needsRecordingConfirm ? t('dialog.confirmRateCancel') : t('common.cancel') }}</button>
      <button type="button" class="btn primary" :disabled="rateDialog.stopping || !rateCheck || !rateCheck.ok" data-testid="rate-confirm" @click="submitRate">
        <AppIcon name="wave" :size="14" /> {{ rateDialog.stopping ? t('sidebar.connecting') : (rateDialog.needsRecordingConfirm ? t('dialog.confirmRateConfirm') : t('sidebar.rateApply')) }}
      </button>
    </template>
  </BaseModal>

  <!-- Recording stopped -->
  <BaseModal :open="recordStopDialog.open" :title="t('record.stopTitle')" testid="record-stop-dialog" @close="closeRecordStopDialog">
    <p class="small" data-testid="record-stop-summary">{{ t('record.stopSummary', { board: stopBoard ? stopBoard.label : '', frames: stopMeta ? stopMeta.frameCount : 0, duration: formatDuration(stopMeta ? stopMeta.durationSeconds : 0) }) }}</p>
    <div class="callout info small mt-8"><AppIcon name="lock" :size="14" /><span class="grow">{{ t('record.downloadOnly') }}</span></div>
    <div class="muted xs mt-8">{{ t('record.leaveDraftNote') }}</div>
    <template #footer>
      <button type="button" class="btn danger ghost" data-testid="record-stop-discard" @click="openRecordStopDiscard"><AppIcon name="trash" :size="13" /> {{ t('record.discard') }}</button>
      <span class="grow"></span>
      <button type="button" class="btn" data-testid="record-stop-later" @click="closeRecordStopDialog">{{ t('record.later') }}</button>
      <button type="button" class="btn" data-testid="record-stop-export" @click="openRecordStopExport"><AppIcon name="export" :size="14" /> {{ t('record.export') }}</button>
      <button type="button" class="btn primary" data-testid="record-stop-save" @click="openRecordStopSave"><AppIcon name="save" :size="14" /> {{ t('record.save') }}</button>
    </template>
  </BaseModal>

  <!-- Save record -->
  <BaseModal :open="saveRecordDialog.open" :title="t('record.saveDialogTitle')" testid="save-record-dialog" @close="closeSaveRecordDialog">
    <label class="field">
      <span>{{ t('record.nameLabel') }}</span>
      <input v-model="saveRecordDialog.name" class="input" :placeholder="t('record.namePlaceholder')" data-testid="save-record-name" autocomplete="off" @keydown.enter.prevent="doSaveRecord" />
    </label>
    <label class="field mt-10">
      <span>{{ t('record.notesLabel') }}</span>
      <textarea v-model="saveRecordDialog.notes" class="textarea" rows="3" data-testid="save-record-notes"></textarea>
    </label>
    <div class="callout info small mt-8"><AppIcon name="info" :size="14" /><span class="grow">{{ t('record.saveDialogHint') }}</span></div>
    <template #footer>
      <button type="button" class="btn" :disabled="saveBusy" @click="closeSaveRecordDialog">{{ t('common.cancel') }}</button>
      <button type="button" class="btn primary" :disabled="saveBusy" data-testid="save-record-confirm" @click="doSaveRecord"><AppIcon name="save" :size="14" /> {{ t('record.save') }}</button>
    </template>
  </BaseModal>

  <!-- Discard / delete -->
  <BaseModal :open="discardDialog.open" :title="discardDialog.isSavedRecord ? t('records.delete') : t('dialog.discardTitle')" size="small" testid="discard-dialog" @close="closeDiscardDialog">
    <p class="small">{{ discardDialog.isSavedRecord ? t('records.deleteConfirm', { name: discardMeta ? discardMeta.name : '' }) : t('record.discardConfirm') }}</p>
    <template #footer>
      <button type="button" class="btn" data-testid="discard-cancel" @click="closeDiscardDialog">{{ t('common.cancel') }}</button>
      <button type="button" class="btn danger solid" data-testid="discard-confirm" @click="confirmDiscardOrDelete"><AppIcon name="trash" :size="14" /> {{ discardDialog.isSavedRecord ? t('records.delete') : t('record.discard') }}</button>
    </template>
  </BaseModal>

  <!-- Remove simulator -->
  <BaseModal :open="removeSimDialog.open" :title="t('dialog.removeSimTitle')" size="small" testid="remove-sim-dialog" @close="removeSimDialog.open = false">
    <p class="small">{{ t('dialog.removeSimBody', { board: removeSimDialog.label }) }}</p>
    <template #footer>
      <button type="button" class="btn" @click="removeSimDialog.open = false">{{ t('common.cancel') }}</button>
      <button type="button" class="btn danger solid" data-testid="remove-sim-confirm" @click="confirmRemoveSim"><AppIcon name="trash" :size="14" /> {{ t('dialog.removeSimTitle') }}</button>
    </template>
  </BaseModal>

  <!-- Session lost -->
  <BaseModal :open="lostDialog.open" :title="t('dialog.lostTitle')" testid="lost-dialog" @close="lostDialog.open = false">
    <p class="small">{{ t('dialog.lostBody', { board: lostDialog.label, reason: lostReason }) }}</p>
    <div v-if="lostDialog.detail" class="callout warn small mono break mt-8">{{ lostDialog.detail }}</div>
    <div class="muted xs mt-8">{{ t('record.leaveDraftNote') }}</div>
    <template #footer>
      <button type="button" class="btn" data-testid="lost-close" @click="lostDialog.open = false">{{ t('common.close') }}</button>
      <button type="button" class="btn primary" data-testid="lost-reconnect" @click="doReconnectLost"><AppIcon name="refresh" :size="14" /> {{ t('dialog.reconnect') }}</button>
    </template>
  </BaseModal>

  <!-- Mapping setup (first use / unsupported sample) -->
  <BaseModal :open="onboardingDialog.open" :title="t('onboarding.title')" size="wide" testid="onboarding-dialog" @close="closeOnboarding">
    <p class="small" data-testid="onboarding-body">{{ onboardingBoard ? t('onboarding.body', { board: onboardingBoard.label, rows: onboardingBoard.info?.rows ?? '?', cols: onboardingBoard.info?.cols ?? '?' }) : '' }}</p>
    <div v-if="onboardingSensor" class="callout info small mt-8" data-testid="onboarding-sensor">
      <AppIcon name="sensors" :size="14" /><span class="grow">{{ t('onboarding.sensor', { name: onboardingSensor.device.name, rows: onboardingSensor.device.array_rows ?? '?', cols: onboardingSensor.device.array_cols ?? '?' }) }}</span>
    </div>
    <div v-if="onboardingDialog.reason" class="callout warn small mt-8" data-testid="onboarding-reason">
      <AppIcon name="warning" :size="14" /><span class="grow">{{ onboardingReasonText }}</span>
    </div>
    <p class="small mt-10"><strong>{{ t('onboarding.choose') }}</strong></p>
    <div class="onboarding-options mt-8">
      <button type="button" class="onboarding-option" data-testid="onboarding-manual" @click="onboardingManual">
        <AppIcon name="wiring" :size="18" />
        <strong>{{ t('onboarding.manual') }}</strong>
        <span class="muted xs">{{ t('onboarding.manualHint') }}</span>
      </button>
      <button type="button" class="onboarding-option" data-testid="onboarding-preset" @click="onboardingPreset">
        <AppIcon name="download" :size="18" />
        <strong>{{ t('onboarding.preset') }}</strong>
        <span class="muted xs">{{ t('onboarding.presetHint') }}</span>
      </button>
      <button type="button" class="onboarding-option" data-testid="onboarding-raw" @click="onboardingRaw">
        <AppIcon name="wave" :size="18" />
        <strong>{{ t('onboarding.raw') }}</strong>
        <span class="muted xs">{{ t('onboarding.rawHint', { rows: onboardingBoard?.info?.rows ?? '?', cols: onboardingBoard?.info?.cols ?? '?' }) }}</span>
      </button>
    </div>
    <div class="callout info small mt-10" data-testid="onboarding-note"><AppIcon name="info" :size="14" /><span class="grow">{{ t('onboarding.noInference') }}</span></div>
    <template #footer>
      <button type="button" class="btn" data-testid="onboarding-cancel" @click="closeOnboarding">{{ t('common.cancel') }}</button>
    </template>
  </BaseModal>

  <!-- Round 3/4: explicit wiring combo choice, applicability review, swipe confirmation and blocked info -->
  <BaseModal :open="comboChoiceDialog.open" :title="comboDialogTitle" size="wide" testid="combo-choice-dialog" @close="closeComboChoiceDialog">
    <p class="small" data-testid="combo-choice-body">{{ comboDialogPrefix }} · {{ comboDialogBody }}</p>
    <div v-if="comboChoiceDialog.kind === 'blocked'" class="callout danger small mt-8" data-testid="combo-choice-blocked-note">
      <AppIcon name="alertCircle" :size="14" /><span class="grow">{{ comboDialogBlockedDetail }}</span>
    </div>
    <div v-else-if="comboChoiceDialog.kind === 'review' || comboChoiceDialog.kind === 'confirm'" class="callout warn small mt-8" data-testid="combo-choice-hint">
      <AppIcon name="warning" :size="14" /><span class="grow">{{ comboDialogHint }}</span>
    </div>
    <div v-else class="callout info small mt-8" data-testid="combo-choice-hint"><AppIcon name="info" :size="14" /><span class="grow">{{ comboDialogHint }}</span></div>
    <div class="combo-choice-grid mt-10" role="radiogroup" :aria-label="comboDialogTitle">
      <button
        v-for="c in comboChoiceDialog.choices"
        :key="c.comboId"
        type="button"
        class="combo-choice-card"
        :class="{ selected: c.comboId === comboChoiceDialog.selectedComboId, blocked: c.blocked }"
        role="radio"
        :aria-checked="c.comboId === comboChoiceDialog.selectedComboId"
        :aria-disabled="c.blocked"
        :disabled="c.blocked"
        :data-testid="'combo-choice-' + c.comboId"
        @click="selectComboChoice(c.comboId)"
      >
        <div class="row between gap-8">
          <strong>{{ c.comboName }}</strong>
          <span class="row gap-4 wrap">
            <span v-if="c.comboId === currentComboId" class="badge ok">{{ t('combo.currentBadge') }}</span>
            <span class="badge" :class="levelBadgeClass(c)" :data-testid="'combo-choice-level-' + c.comboId">{{ c.disposition }}</span>
          </span>
        </div>
        <div class="muted xs mono break">{{ c.comboId }}</div>
        <div class="combo-meta xs">
          <span>{{ t('combo.revision') }}: {{ c.revisionLabel || c.revisionId || t('sensors.noCurve') }}</span>
          <span>{{ t('combo.adapter') }}: {{ c.adapter || t('sensors.noAdapter') }}</span>
        </div>
        <div class="muted xs">
          {{ t('combo.unusedRows') }}: {{ c.unusedBoardRows.length ? 'R' + c.unusedBoardRows.join(',R') : t('combo.unusedNone') }} ·
          {{ t('combo.unusedCols') }}: {{ c.unusedBoardCols.length ? 'C' + c.unusedBoardCols.join(',C') : t('combo.unusedNone') }}
        </div>
        <div class="muted xs">
          {{ t('combo.coordPreview') }}: <span v-for="(p, pi) in c.samplePoints" :key="p.label" class="mono">{{ pi ? ' · ' : '' }}{{ p.label }}→{{ p.board }}</span>
        </div>
        <div class="xs" :class="c.differsFromFirst ? 'combo-diff' : 'muted'">{{ c.differsFromFirst ? t('combo.diffSummary', { rows: c.diffRows, cols: c.diffCols }) : t('combo.diffNone') }}</div>
        <div class="xs combo-compat-line" :class="c.blocked ? 'err-text' : (c.level === 'review' ? 'combo-review' : 'muted')" :data-testid="'combo-choice-compat-' + c.comboId">
          {{ t('compat.summaryLine', { models: c.declaredBoardModels.length ? c.declaredBoardModels.join(', ') : t('compat.unrestricted'), current: c.currentBoardModel, disposition: c.disposition }) }}
        </div>
        <ul v-if="c.issues.length" class="combo-issues xs" :data-testid="'combo-choice-issues-' + c.comboId">
          <li v-for="issue in c.issues" :key="issue.code + issue.message" :class="issue.severity === 'block' ? 'err-text' : 'combo-review'">{{ issue.message }}</li>
        </ul>
      </button>
    </div>
    <div v-if="selectedCombo" class="combo-preview mt-10" data-testid="combo-choice-preview">
      <div class="row between gap-8">
        <strong>{{ t('combo.preview') }} · {{ selectedCombo.comboName }}</strong>
        <span class="badge">{{ selectedCombo.revisionLabel || selectedCombo.revisionId || t('sensors.noCurve') }} · {{ selectedCombo.curveBasis }}</span>
      </div>
      <div class="muted xs mt-4">{{ t('combo.previewHint') }}</div>
      <div v-if="selectedCombo.coordinateDiffs.length" class="mt-6">
        <div v-for="d in selectedCombo.coordinateDiffs" :key="d.label" class="xs mono" data-testid="combo-diff-line">{{ t('combo.diffCoordinate', { label: d.label, board: d.board, first: d.first }) }}</div>
      </div>
      <div class="combo-map mt-6">
        <div class="combo-map-line"><span class="muted xs">{{ t('combo.mappingRows', { rows: selectedCombo.boardRows }) }}</span><span class="mono xs break">{{ fmtComboMap(selectedCombo.rowToSensor) }}</span></div>
        <div class="combo-map-line"><span class="muted xs">{{ t('combo.mappingCols', { cols: selectedCombo.boardCols }) }}</span><span class="mono xs break">{{ fmtComboMap(selectedCombo.colToSensor) }}</span></div>
      </div>
      <div class="muted xs mt-4" data-testid="combo-choice-s11">{{ selectedCombo.samplePoints.map((p) => p.label + '→' + p.board).join(' · ') }}</div>
    </div>
    <div v-else class="muted small mt-8" data-testid="combo-choice-empty">{{ comboDialogEmptyText }}</div>
    <label v-if="selectedCombo && selectedCombo.needsAck" class="check small mt-8 combo-ack" data-testid="combo-choice-ack-label">
      <input type="checkbox" :checked="comboChoiceDialog.acknowledged" data-testid="combo-choice-ack" @change="onComboAck" />
      <span>{{ selectedCombo.unconfirmedSwipe ? t('combo.ackUnconfirmed') : t('combo.ackReview') }}</span>
    </label>
    <div v-if="selectedCombo && selectedCombo.unconfirmedSwipe" class="mt-8">
      <button type="button" class="btn small" data-testid="combo-choice-edit" @click="continueUnconfirmedWiringEdit"><AppIcon name="wiring" :size="13" /> {{ t('combo.editDraft') }}</button>
    </div>
    <div v-if="comboChoiceDialog.error" class="callout danger small mt-8" data-testid="combo-choice-error"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ comboChoiceDialog.error }}</span></div>
    <template #footer>
      <button type="button" class="btn" data-testid="combo-choice-cancel" @click="closeComboChoiceDialog">{{ t('common.cancel') }}</button>
      <button v-if="comboChoiceDialog.kind !== 'choose'" type="button" class="btn" data-testid="combo-choice-raw" @click="comboChoiceUseRaw"><AppIcon name="wave" :size="14" /> {{ t('combo.useRaw') }}</button>
      <span class="grow"></span>
      <button type="button" class="btn primary" data-testid="combo-choice-confirm" :disabled="!canConfirmCombo" @click="doConfirmComboChoice"><AppIcon name="check" :size="14" /> {{ selectedCombo?.unconfirmedSwipe ? t('combo.confirmEdit') : t('combo.confirm') }}</button>
    </template>
  </BaseModal>

  <!-- Reconnect: keep last confirmed / change sample / raw only -->
  <BaseModal :open="reconnectDialog.open" :title="t('reconnect.title')" testid="reconnect-dialog" @close="closeReconnectDialog">
    <p class="small">{{ t('reconnect.body', { board: reconnectDialog.label }) }}</p>
    <div v-if="reconnectSummary" class="callout info small mt-8" data-testid="reconnect-summary">
      <AppIcon name="sensors" :size="14" /><span class="grow">{{ reconnectSummary }}</span>
    </div>
    <div v-if="reconnectDialog.mode === 'review'" class="callout warn small mt-8" data-testid="reconnect-review-reason">
      <AppIcon name="warning" :size="14" /><span class="grow">{{ t('reconnect.reviewPrefix') }} {{ fixedReviewMessage(reconnectDialog.reasonKey || 'fixed.review.invalid') }}</span>
    </div>
    <div v-if="reconnectDialog.fixedReview" class="callout info small mt-8" data-testid="reconnect-fixed-hint">
      <AppIcon name="lock" :size="14" /><span class="grow">{{ t('reconnect.fixedReviewHint') }}</span>
    </div>
    <div class="muted xs mt-8">{{ t('reconnect.noAutoStart') }}</div>
    <template #footer>
      <button type="button" class="btn" data-testid="reconnect-raw" @click="reconnectRaw"><AppIcon name="wave" :size="14" /> {{ t('reconnect.raw') }}</button>
      <button type="button" class="btn" data-testid="reconnect-change" @click="reconnectChange"><AppIcon name="sensors" :size="14" /> {{ t('reconnect.change') }}</button>
      <span class="grow"></span>
      <button type="button" class="btn" data-testid="reconnect-cancel" @click="closeReconnectDialog">{{ t('common.cancel') }}</button>
      <button type="button" class="btn primary" data-testid="reconnect-keep" :disabled="!reconnectDialog.keepAvailable" @click="reconnectKeep"><AppIcon name="check" :size="14" /> {{ t('reconnect.keep') }}</button>
    </template>
  </BaseModal>

  <!-- Serial control switch (idle only) -->
  <BaseModal :open="serialControlSwitch.open" :title="t('serial.switchTitle')" size="small" testid="serial-switch-dialog" :persistent="serialControlSwitch.busy" @close="closeSerialControlSwitch">
    <p class="small">{{ t('serial.switchBody', { board: serialControlSwitch.label, from: roleLabel(serialControlSwitch.fromRole), to: roleLabel(serialControlSwitch.toRole) }) }}</p>
    <div class="callout info small mt-8"><AppIcon name="info" :size="14" /><span class="grow">{{ t('serial.switchNote') }}</span></div>
    <div v-if="serialControlSwitch.error" class="callout danger small mt-8" data-testid="serial-switch-error"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ serialControlSwitch.error }}</span></div>
    <template #footer>
      <button type="button" class="btn" :disabled="serialControlSwitch.busy" data-testid="serial-switch-cancel" @click="closeSerialControlSwitch">{{ t('common.cancel') }}</button>
      <button type="button" class="btn primary" :disabled="serialControlSwitch.busy" data-testid="serial-switch-confirm" @click="confirmSerialControlSwitch"><AppIcon name="swap" :size="14" /> {{ t('serial.switchConfirm') }}</button>
    </template>
  </BaseModal>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue';
import AppIcon from './AppIcon.vue';
import BaseModal from './BaseModal.vue';
import { t, type MessageKey } from '../i18n';
import { detectCapabilities } from '../app/capabilities';
import { formatDuration } from '../core/util/format';
import { buildRatePresets, formatMhz } from '../core/protocol';
import {
  applyRateChange, closeComboChoiceDialog, closeRateDialog, closeRecordStopDialog, closeSaveRecordDialog, closeSerialDialog, closeDiscardDialog, comboChoiceUseRaw, continueUnconfirmedWiringEdit,
  closeOnboarding, closeReconnectDialog, closeSerialControlSwitch, comboChoiceDialog, confirmComboChoice, confirmDiscardOrDelete, confirmRemoveSim, confirmSaveRecord,
  confirmSerialControlSwitch, confirmStopAll, connectRealDevice, discardDialog, findBoard, findRecordingMeta, findSensorRecord,
  fixedReviewMessage, getBoardCapability, lostDialog, onboardingDialog, onboardingManual, onboardingPreset, onboardingRaw,
  openRecordStopDiscard, openRecordStopExport, openRecordStopSave, rateDialog, rateHintForBoard, reconnectBoard,
  reconnectChange, reconnectDialog, reconnectKeep, reconnectRaw, recordStopDialog, removeSimDialog, saveRecordDialog, selectComboChoice, setComboChoiceAcknowledged,
  serialControlSwitch, serialDialog, stopAllDialog, validateBoardRate
} from '../app/workbench';

const caps = detectCapabilities();
const testHook = (window as unknown as { __ARRAYREADER_TEST__?: { serialMode?: string } }).__ARRAYREADER_TEST__;
const serialSupported = Boolean(caps.serial || testHook?.serialMode);
const serialSupportText = computed(() => {
  if (!caps.secureContext) return t('serial.insecure');
  if (!serialSupported) return t('serial.unsupported');
  return t('serial.ready');
});

const saveBusy = ref(false);

const onboardingBoard = computed(() => (onboardingDialog.open ? findBoard(onboardingDialog.boardId) : null));
const onboardingSensor = computed(() => (onboardingDialog.open && onboardingDialog.sensorId ? findSensorRecord(onboardingDialog.sensorId) : null));
const comboBoard = computed(() => (comboChoiceDialog.open ? findBoard(comboChoiceDialog.boardId) : null));
const comboSensor = computed(() => (comboChoiceDialog.open && comboChoiceDialog.sensorId ? findSensorRecord(comboChoiceDialog.sensorId) : null));
const currentComboId = computed(() => (comboBoard.value && comboBoard.value.binding && comboBoard.value.binding.sensorId === comboChoiceDialog.sensorId ? comboBoard.value.binding.comboId : ''));
const comboNameParams = computed(() => ({
  name: comboSensor.value?.device.name ?? '',
  board: comboBoard.value?.label ?? '',
  rows: comboBoard.value?.info?.rows ?? '?',
  cols: comboBoard.value?.info?.cols ?? '?',
  n: comboChoiceDialog.choices.length
}));
const comboDialogPrefix = computed(() => (comboChoiceDialog.mode === 'switch' ? t('combo.modeSwitch') : t('combo.modeApply')));
const comboDialogTitle = computed(() => {
  switch (comboChoiceDialog.kind) {
    case 'blocked': return t('combo.blockedTitle');
    case 'review': return t('combo.reviewTitle');
    case 'confirm': return t('combo.confirmTitle');
    case 'mixed': return t('combo.mixedTitle');
    default: return t('combo.title');
  }
});
const comboDialogBody = computed(() => {
  const p = comboNameParams.value;
  switch (comboChoiceDialog.kind) {
    case 'blocked': return t('combo.blockedBody', p);
    case 'review': return t('combo.reviewBody', p);
    case 'confirm': return t('combo.confirmBody', p);
    case 'mixed': return t('combo.mixedBody', p);
    default: return t('combo.body', p);
  }
});
const comboDialogHint = computed(() => {
  switch (comboChoiceDialog.kind) {
    case 'blocked': return t('combo.level.blockedHint');
    case 'review': return t('combo.reviewHint');
    case 'confirm': return t('combo.unconfirmedHint');
    default: return t('combo.chooseFirstHint');
  }
});
const comboDialogEmptyText = computed(() => {
  if (comboChoiceDialog.kind === 'blocked') return comboDialogBlockedDetail.value;
  return t('combo.needPick');
});
const comboBlockedChoice = computed(() => comboChoiceDialog.choices.find((c) => c.blocked) ?? null);
const comboDialogBlockedDetail = computed(() => {
  const c = comboBlockedChoice.value;
  if (!c) return '';
  return t('combo.compatBlockedDetail', {
    disposition: c.disposition,
    models: c.declaredBoardModels.length ? c.declaredBoardModels.join(', ') : t('compat.unrestricted'),
    current: c.currentBoardModel,
    reasons: c.issues.map((i) => i.message).join('；')
  });
});
const selectedCombo = computed(() => comboChoiceDialog.choices.find((c) => c.comboId === comboChoiceDialog.selectedComboId) ?? null);
const canConfirmCombo = computed(() => {
  const c = selectedCombo.value;
  if (!c || c.blocked) return false;
  if (c.needsAck && !comboChoiceDialog.acknowledged) return false;
  return true;
});
function levelBadgeClass(c: { level: string; unconfirmedSwipe: boolean; blocked: boolean }): string {
  if (c.blocked) return 'danger';
  if (c.unconfirmedSwipe) return 'warn';
  if (c.level === 'review') return 'warn';
  return 'ok';
}
function onComboAck(event: Event): void {
  setComboChoiceAcknowledged((event.target as HTMLInputElement).checked);
}
async function doConfirmComboChoice(): Promise<void> {
  await confirmComboChoice();
}
function fmtComboMap(arr: Array<number | null>): string {
  return arr.map((v) => (v === null ? '-' : String(v))).join(', ');
}
const onboardingReasonText = computed(() => {
  const reason = onboardingDialog.reason;
  if (!reason) return '';
  const key = 'onboarding.reason.' + reason;
  const text = t(key as MessageKey);
  return text === key ? t('onboarding.reason.none') : text;
});
const reconnectSummary = computed(() => {
  const binding = reconnectDialog.keepBinding;
  if (!binding || reconnectDialog.mode === 'review') return '';
  const rows = binding.rowToSensor.map((v) => (v === null ? '-' : String(v))).join(',');
  const cols = binding.colToSensor.map((v) => (v === null ? '-' : String(v))).join(',');
  return t('reconnect.summary', {
    name: binding.sensorName, rows: binding.sensorRows, cols: binding.sensorCols,
    revision: binding.revisionLabel || t('sensors.noCurve'), combo: binding.comboName || '—',
    mappings: t('reconnect.mappingLines', { rows, cols })
  });
});
function roleLabel(role: number): string {
  return role === 1 ? 'USB1' : role === 2 ? 'USB2' : 'ROLE ' + role;
}

const stopMeta = computed(() => (recordStopDialog.open ? findRecordingMeta(recordStopDialog.draftId) : null));
const stopBoard = computed(() => (recordStopDialog.open ? findBoard(recordStopDialog.boardId) : null));
const discardMeta = computed(() => (discardDialog.open ? findRecordingMeta(discardDialog.draftId) : null));
const rateBoard = computed(() => findBoard(rateDialog.boardId));
const rateCheck = computed(() => {
  const b = rateBoard.value;
  if (!b || !b.info) return null;
  return validateBoardRate({ ...b, single: false }, rateDialog.text, false);
});
const rateHint = computed(() => (rateBoard.value ? rateHintForBoard(rateBoard.value).text : ''));
const ratePresets = computed(() => {
  const b = rateBoard.value;
  if (!b) return [];
  const cap = getBoardCapability(b, false, b.mode, b.direction);
  return buildRatePresets(cap?.limit_mhz ?? 0).slice(0, 8);
});
const rateErrorText = computed(() => {
  const check = rateCheck.value;
  if (!check || check.ok) return '';
  return t((check.errorKey ?? 'error.rateInvalid') as MessageKey, check.errorParams);
});
const lostReason = computed(() => {
  const key = lostDialog.errorKey || 'error.pingTimeout';
  try {
    return t(key as MessageKey, lostDialog.errorParams);
  } catch {
    return key;
  }
});

function stateLabel(boardId: string): string {
  const b = findBoard(boardId);
  if (!b) return t('common.unknown');
  if (b.state === 'acquiring') return t('status.acquiring');
  if (b.state === 'single') return t('timeline.step');
  if (b.state === 'starting' || b.state === 'handshaking') return t('sidebar.connecting');
  if (b.state === 'stopping') return t('controls.stopBoard');
  return b.state;
}

async function submitRate(): Promise<void> {
  if (!rateCheck.value?.ok) return;
  await applyRateChange(rateDialog.needsRecordingConfirm);
}

async function doSaveRecord(): Promise<void> {
  if (saveBusy.value) return;
  saveBusy.value = true;
  try {
    await confirmSaveRecord(saveRecordDialog.name, saveRecordDialog.notes);
  } finally {
    saveBusy.value = false;
  }
}

async function doReconnectLost(): Promise<void> {
  const ok = await reconnectBoard(lostDialog.boardId);
  if (ok) lostDialog.open = false;
}
</script>

<style scoped>
.steps { display: flex; flex-direction: column; gap: 7px; }
.step { display: flex; align-items: flex-start; gap: 8px; font-size: var(--fs-sm); line-height: 1.5; }
.step-no { display: inline-flex; align-items: center; justify-content: center; width: 20px; height: 20px; flex: 0 0 auto; border-radius: 50%; background: var(--panel-accent); color: var(--accent); font-size: var(--fs-xs); font-weight: 650; }
.target-list { margin: 9px 0 0; padding: 9px 12px 9px 26px; border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); max-height: 220px; overflow: auto; }
.target-list li { font-size: var(--fs-sm); line-height: 1.55; }
.target-list li + li { margin-top: 5px; }
.rec-line { display: block; color: var(--warn); font-size: var(--fs-xs); }
.break { overflow-wrap: anywhere; }
.combo-choice-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
.combo-choice-card { display: flex; flex-direction: column; align-items: stretch; gap: 4px; text-align: left; border: 1px solid var(--border); border-radius: var(--radius); background: var(--panel-soft); color: var(--text); padding: 9px 10px; cursor: pointer; min-width: 0; }
.combo-choice-card:hover { border-color: var(--accent); }
.combo-choice-card.selected { border-color: var(--accent); box-shadow: 0 0 0 2px color-mix(in srgb, var(--accent) 28%, transparent); background: var(--panel); }
.combo-choice-card.blocked { opacity: 0.72; cursor: not-allowed; background: var(--panel); }
.combo-choice-card.blocked:hover { border-color: var(--border); }
.combo-issues { margin: 4px 0 0; padding-left: 16px; display: flex; flex-direction: column; gap: 2px; line-height: 1.45; }
.combo-review { color: var(--warn); }
.combo-compat-line { margin-top: 2px; line-height: 1.45; overflow-wrap: anywhere; }
.combo-ack { align-items: flex-start; }
.combo-ack input { margin-top: 2px; }
.combo-meta { display: flex; flex-wrap: wrap; gap: 4px 10px; color: var(--weak); }
.combo-diff { color: var(--warn); }
.combo-preview { border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); padding: 9px 10px; }
.combo-map { display: flex; flex-direction: column; gap: 4px; }
.combo-map-line { display: flex; flex-direction: column; gap: 1px; }
@media (max-width: 760px) { .combo-choice-grid { grid-template-columns: 1fr; } }
</style>
