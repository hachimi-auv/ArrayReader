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

  <!-- Rate / strategy change -->
  <BaseModal :open="rateDialog.open" :title="rateDialogTitle" testid="rate-dialog" @close="closeRateDialog">
    <div v-if="rateBoard" class="small">
      <strong>{{ rateBoard.label }}</strong>
      <span class="muted"> · {{ rateDialogTitle }}</span>
    </div>
    <p v-if="rateDialog.needsRecordingConfirm" class="callout warn small mt-8" data-testid="rate-recording-warning">
      <AppIcon name="warning" :size="15" /><span class="grow">{{ t('dialog.confirmRateBody', { board: rateBoard ? rateBoard.label : '' })}}{{ rateDialogIsV11 ? ' ' + t('dialog.rateRecordingNote') : '' }}</span>
    </p>
    <label v-if="rateDialogIsV11" class="field mt-10">
      <span>{{ t('dialog.rateStrategy') }}</span>
      <select class="select" :value="rateDialogStrategy" data-testid="rate-dialog-strategy" :disabled="rateDialog.stopping" @change="onRateDialogStrategyChange">
        <option v-for="opt in rateDialogStrategyOptions" :key="opt.strategy" :value="opt.strategy" :disabled="!opt.available">
          {{ strategyLabel(opt.strategy) }}{{ opt.available ? '' : ' · ' + strategyReason(opt) }}
        </option>
      </select>
    </label>
    <label v-if="rateDialogIsV11 && rateDialogStrategy === 'precision'" class="field mt-10">
      <span>{{ t('dialog.rateProfile') }}</span>
      <select class="select" :value="rateDialogProfileId !== null ? String(rateDialogProfileId) : ''" data-testid="rate-dialog-profile" :disabled="rateDialog.stopping || rateDialogProfiles.length === 0" @change="onRateDialogProfileChange">
        <option v-if="rateDialogProfileId === null" value="" disabled>{{ t('dialog.rateProfile') }}</option>
        <option v-for="p in rateDialogProfiles" :key="p.id" :value="String(p.id)">{{ profileOptionLabel(p) }}</option>
      </select>
    </label>
    <div v-if="rateDialogIsV11 && rateDialogStrategy !== 'low-latency'" class="muted xs mt-4" data-testid="rate-dialog-profile-hint">{{ rateDialogProfileHint }}</div>
    <div v-if="rateDialogIsV11 && rateDialogStrategy === 'extreme'" class="callout warn small mt-8" data-testid="rate-dialog-u-warning">
      <AppIcon name="warning" :size="14" /><span class="grow">{{ t('sidebar.experimentalUWarning') }}</span>
    </div>
    <div v-if="rateDialogIsV11 && (rateDialogStrategy === 'high-speed' || rateDialogStrategy === 'extreme')" class="exp-dialog-confirm mt-8" data-testid="rate-dialog-experimental-confirm">
      <div v-if="!settings.experimentalProfiles" class="callout danger small" data-testid="rate-dialog-experimental-off">
        <AppIcon name="alertCircle" :size="14" /><span class="grow">{{ t('sidebar.experimentalSwitchOff') }}</span>
      </div>
      <template v-else>
        <div class="muted xs">{{ t('dialog.rateExperimentalHint') }}</div>
        <label class="check small mt-4">
          <input type="checkbox" :checked="rateDialogExperimentalAck" data-testid="rate-dialog-experimental-ack" :disabled="rateDialog.stopping" @change="onRateDialogExperimentalAck" />
          <span>{{ t('dialog.rateExperimentalAck') }}</span>
        </label>
      </template>
    </div>
    <label v-if="!rateDialogIsV11 || rateDialogStrategy === 'low-latency'" class="field mt-10">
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
    <div v-if="(!rateDialogIsV11 || rateDialogStrategy === 'low-latency') && rateHint" class="muted xs mt-4">{{ rateHint }}</div>
    <div v-if="(!rateDialogIsV11 || rateDialogStrategy === 'low-latency') && ratePresets.length" class="row gap-6 wrap mt-8">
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
    <div v-if="rateInvalidText" class="callout danger small mt-8" data-testid="rate-invalid">
      <AppIcon name="alertCircle" :size="14" /><span class="grow">{{ rateInvalidText }}</span>
    </div>
    <div v-if="rateDialog.error" class="callout danger small mt-8" data-testid="rate-error">
      <AppIcon name="alertCircle" :size="14" /><span class="grow">{{ rateDialog.error }}</span>
    </div>
    <div v-if="rateDialogIsV11 && rateDialogSameSelection" class="muted xs mt-8" data-testid="rate-dialog-same">{{ t('dialog.rateSame') }}</div>
    <div class="muted xs mt-8">{{ rateDialogIsV11 ? t('dialog.rateV11Note') : t('rate.ackNote') }}</div>
    <template #footer>
      <button type="button" class="btn" :disabled="rateDialog.stopping" @click="closeRateDialog">{{ rateDialog.needsRecordingConfirm ? t('dialog.confirmRateCancel') : t('common.cancel') }}</button>
      <button type="button" class="btn primary" :disabled="rateDialog.stopping || !rateCanConfirm" data-testid="rate-confirm" @click="submitRate">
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
import { computed, nextTick, ref } from 'vue';
import AppIcon from './AppIcon.vue';
import BaseModal from './BaseModal.vue';
import { t, type MessageKey } from '../i18n';
import { detectCapabilities } from '../app/capabilities';
import { formatDuration } from '../core/util/format';
import {
  buildRatePresets, canUseProfiles, classifyProfile, formatMhz, identityGate, profileEntries, profileTiming,
  type AcquisitionStrategy, type ProfileEntry
} from '../core/protocol';
import { settings } from '../app/ui';
import * as workbenchApi from '../app/workbench';
import {
  applyRateChange, closeComboChoiceDialog, closeRateDialog, closeRecordStopDialog, closeSaveRecordDialog, closeSerialDialog, closeDiscardDialog, comboChoiceUseRaw, continueUnconfirmedWiringEdit,
  closeOnboarding, closeReconnectDialog, closeSerialControlSwitch, comboChoiceDialog, confirmComboChoice, confirmDiscardOrDelete, confirmRemoveSim, confirmSaveRecord,
  confirmSerialControlSwitch, confirmStopAll, connectRealDevice, discardDialog, findBoard, findRecordingMeta, findSensorRecord,
  fixedReviewMessage, getBoardCapability, lostDialog, onboardingDialog, onboardingManual, onboardingPreset, onboardingRaw,
  openRecordStopDiscard, openRecordStopExport, openRecordStopSave, rateDialog, rateHintForBoard, reconnectBoard,
  profileTableFailureKey, reconnectChange, reconnectDialog, reconnectKeep, reconnectRaw, recordStopDialog, removeSimDialog, saveRecordDialog, selectComboChoice, setComboChoiceAcknowledged,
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
type RateBoardExt = NonNullable<ReturnType<typeof findBoard>> & {
  strategy?: AcquisitionStrategy;
  profileId?: number | null;
  profileEntries?: ProfileEntry[];
  experimentalAck?: boolean;
};
type RateDialogExt = typeof rateDialog & { strategy?: AcquisitionStrategy; profileId?: number | null };
interface DialogStrategyOption { strategy: AcquisitionStrategy; available: boolean; reasonKey?: string; params?: Record<string, string | number>; }
const wbRateApi = workbenchApi as unknown as {
  acknowledgeExperimental?: (boardId: string, strategy: AcquisitionStrategy, acknowledged?: boolean) => void;
};

const rateBoard = computed(() => findBoard(rateDialog.boardId));
const rateBoardExt = computed<RateBoardExt | null>(() => (rateBoard.value as RateBoardExt | null) ?? null);
const rateDialogExt = computed<RateDialogExt>(() => rateDialog as RateDialogExt);
const rateDialogIsV11 = computed(() => {
  const info = rateBoard.value?.info;
  return Boolean(info && (info.identityPresent || info.profileTablePresent));
});
const rateDialogTitle = computed(() => (rateDialogIsV11.value ? t('dialog.rateTitleV11') : t('dialog.confirmRateTitle')));
const rateDialogStrategy = computed<AcquisitionStrategy>(() => rateDialogExt.value.strategy ?? rateBoardExt.value?.strategy ?? 'low-latency');
const rateDialogProfileId = computed<number | null>(() => {
  const ext = rateDialogExt.value;
  if (ext.profileId !== undefined) return ext.profileId;
  return rateBoardExt.value?.profileId ?? null;
});
const rateDialogExperimentalAck = computed(() => Boolean(rateBoardExt.value?.experimentalAck));

const rateDialogProfiles = computed<ProfileEntry[]>(() => {
  const entries = rateBoardExt.value?.profileEntries ?? [];
  return entries.filter((e) => classifyProfile(e) === 'precision').sort((a, b) => a.actualMhz - b.actualMhz || a.id - b.id);
});

const rateDialogStrategyOptions = computed<DialogStrategyOption[]>(() => {
  const b = rateBoardExt.value;
  if (!b?.info) return [];
  const info = b.info;
  const gate = identityGate(info);
  const entries = b.profileEntries ?? profileEntries(info);
  const usable = Boolean(gate.canUseProfiles && canUseProfiles(info));
  const identityDenied = !gate.canStart;
  const problem = info.profileTableProblem;
  const tableKey = identityDenied ? 'sidebar.strategyReason.identity' : (problem ? 'sidebar.strategyReason.profileTable' : 'sidebar.strategyReason.notAnnounced');
  const tableParams = !identityDenied && problem ? { reason: problem } : undefined;
  const hasP2 = entries.some((e) => classifyProfile(e) === 'precision');
  const hasF = entries.some((e) => classifyProfile(e) === 'high-speed');
  const hasU = entries.some((e) => classifyProfile(e) === 'extreme');
  const profileOpt = (strategy: AcquisitionStrategy, announced: boolean): DialogStrategyOption => {
    if (identityDenied) return { strategy, available: false, reasonKey: 'sidebar.strategyReason.identity' };
    if (!usable || !announced) return { strategy, available: false, reasonKey: tableKey, params: tableParams };
    if ((strategy === 'high-speed' || strategy === 'extreme') && !settings.experimentalProfiles) {
      return { strategy, available: false, reasonKey: 'sidebar.strategyReason.experimentalDisabled' };
    }
    return { strategy, available: true };
  };
  return [
    profileOpt('precision', usable && hasP2),
    identityDenied ? { strategy: 'low-latency', available: false, reasonKey: 'sidebar.strategyReason.identity' } : { strategy: 'low-latency', available: true },
    profileOpt('high-speed', usable && hasF),
    profileOpt('extreme', usable && hasU)
  ];
});

const STRATEGY_LABEL_KEYS: Record<AcquisitionStrategy, MessageKey> = {
  precision: 'strategy.precision',
  'low-latency': 'strategy.lowLatency',
  'high-speed': 'strategy.highSpeed',
  extreme: 'strategy.extreme'
};
function strategyLabel(strategy: AcquisitionStrategy): string {
  return t(STRATEGY_LABEL_KEYS[strategy] ?? 'strategy.precision');
}
function strategyReason(opt: DialogStrategyOption): string {
  if (opt.reasonKey) {
    const text = t(opt.reasonKey, opt.params);
    if (text && text !== opt.reasonKey) return text;
  }
  return t('sidebar.strategyReason.unavailable');
}
function profileOptionLabel(p: ProfileEntry): string {
  return t('sidebar.profileOption', { hz: formatMhz(p.actualMhz), n: p.n });
}
function fmtMs(value: number): string {
  return Number.isFinite(value) ? String(Math.round(value * 1000) / 1000) : '—';
}
const rateDialogSelectedEntry = computed<ProfileEntry | null>(() => {
  const b = rateBoardExt.value;
  if (!b?.info) return null;
  const strategy = rateDialogStrategy.value;
  if (strategy === 'low-latency') return null;
  const entries = b.profileEntries ?? profileEntries(b.info);
  if (strategy === 'precision') {
    return entries.find((e) => e.id === rateDialogProfileId.value && classifyProfile(e) === 'precision') ?? null;
  }
  return entries.find((e) => classifyProfile(e) === strategy) ?? null;
});
const rateDialogProfileHint = computed(() => {
  const strategy = rateDialogStrategy.value;
  const b = rateBoard.value;
  const info = b?.info;
  if (!b || !info) return '';
  if (strategy === 'precision') {
    const entry = rateDialogSelectedEntry.value;
    if (!entry) return t('dialog.rateProfileNoOptions');
    const tm = profileTiming(entry);
    let text = t('sidebar.profileHint.precision', { n: entry.n, hz: formatMhz(entry.actualMhz), span: fmtMs(tm.spanMs), lag: fmtMs(tm.averageLagMs), first: fmtMs(tm.firstFrameWaitMs) });
    if (entry.id === 1 && entry.n === 32) text += ' ' + t('sidebar.profileHint.static');
    else if (entry.n > 1) text += ' ' + t('sidebar.profileHint.multi', { n: entry.n });
    return text;
  }
  const entry = rateDialogSelectedEntry.value;
  if (!entry) {
    if (!canUseProfiles(info)) {
      return info.profileTableProblem ? t('sidebar.profileHint.broken', { reason: info.profileTableProblem }) : t('sidebar.profileHint.noProfiles');
    }
    return t('sidebar.strategyReason.notAnnounced');
  }
  const tm = profileTiming(entry);
  return strategy === 'high-speed'
    ? t('sidebar.profileHint.highSpeed', { hz: formatMhz(entry.actualMhz), span: fmtMs(tm.spanMs), lag: fmtMs(tm.averageLagMs) })
    : t('sidebar.profileHint.extreme', { hz: formatMhz(entry.actualMhz), span: fmtMs(tm.spanMs), lag: fmtMs(tm.averageLagMs) }) + ' ' + t('sidebar.profileHint.unipolar');
});
const rateDialogSameSelection = computed(() => {
  const b = rateBoardExt.value;
  if (!b || !rateDialogIsV11.value) return false;
  const strategy = rateDialogStrategy.value;
  if (strategy !== (b.strategy ?? 'low-latency')) return false;
  if (strategy === 'precision') return rateDialogProfileId.value === (b.profileId ?? null);
  return true;
});

// When switching from a profile session back to low-latency, validate the free-form rate against P2 (not the
// profile's mode 3/4, which legacy START does not accept). / 从档位会话切回低延迟时按 P2 校验自由速率，而非档位的 F/U 模式。
const rateEffectiveMode = computed(() => {
  const b = rateBoard.value;
  const ext = rateBoardExt.value;
  if (!b) return 2;
  if (rateDialogIsV11.value && rateDialogStrategy.value === 'low-latency' && ext && ext.strategy !== 'low-latency') {
    return 2;
  }
  return b.mode;
});
const rateCheck = computed(() => {
  const b = rateBoard.value;
  if (!b || !b.info) return null;
  return validateBoardRate({ ...b, mode: rateEffectiveMode.value, single: false }, rateDialog.text, false);
});
const rateHint = computed(() => {
  const b = rateBoard.value;
  if (!b) return '';
  if (rateEffectiveMode.value === b.mode) return rateHintForBoard(b).text;
  return rateHintForBoard({ ...b, mode: rateEffectiveMode.value }).text;
});
const ratePresets = computed(() => {
  const b = rateBoard.value;
  if (!b) return [];
  const mode = rateEffectiveMode.value;
  const cap = mode === b.mode ? getBoardCapability(b, false, b.mode, b.direction) : getBoardCapability({ ...b, mode }, false, mode, b.direction);
  return buildRatePresets(cap?.limit_mhz ?? 0).slice(0, 8);
});
const rateErrorText = computed(() => {
  const check = rateCheck.value;
  if (!check || check.ok) return '';
  return t((check.errorKey ?? 'error.rateInvalid') as MessageKey, check.errorParams);
});
const rateCanConfirm = computed(() => {
  if (!rateDialogIsV11.value) return Boolean(rateCheck.value?.ok);
  const b = rateBoardExt.value;
  if (!b?.info) return false;
  const strategy = rateDialogStrategy.value;
  if (strategy === 'low-latency') return Boolean(rateCheck.value?.ok);
  if (!canUseProfiles(b.info) || !rateDialogSelectedEntry.value) return false;
  if (strategy === 'high-speed' || strategy === 'extreme') {
    return Boolean(settings.experimentalProfiles && rateDialogExperimentalAck.value);
  }
  return true;
});
const rateInvalidText = computed(() => {
  if (!rateDialogIsV11.value || rateDialogStrategy.value === 'low-latency') {
    return rateCheck.value && !rateCheck.value.ok ? rateErrorText.value : '';
  }
  const b = rateBoardExt.value;
  if (!b?.info) return '';
  const strategy = rateDialogStrategy.value;
  if (!canUseProfiles(b.info)) {
    return t(profileTableFailureKey(b.info) as MessageKey) + (b.info.profileTableProblem ? ' (' + b.info.profileTableProblem + ')' : '');
  }
  if (!rateDialogSelectedEntry.value) {
    return strategy === 'precision' ? t('dialog.rateProfileNoOptions') : t('error.profileNotAnnounced');
  }
  if ((strategy === 'high-speed' || strategy === 'extreme') && !settings.experimentalProfiles) return t('sidebar.experimentalSwitchOff');
  if ((strategy === 'high-speed' || strategy === 'extreme') && !rateDialogExperimentalAck.value) return t('error.experimentalRequired');
  return '';
});

function syncRateDialogSelection(): void {
  const ext = rateDialogExt.value;
  const b = rateBoardExt.value;
  if (!b) return;
  if (!ext.strategy) ext.strategy = b.strategy ?? 'low-latency';
  if (ext.strategy === 'precision') {
    const list = rateDialogProfiles.value;
    if (ext.profileId == null || !list.some((p) => p.id === ext.profileId)) ext.profileId = list[0]?.id ?? null;
    const entry = list.find((p) => p.id === ext.profileId);
    if (entry) ext.text = formatMhz(entry.actualMhz);
  } else if (ext.strategy === 'high-speed' || ext.strategy === 'extreme') {
    const entries = b.profileEntries ?? (b.info ? profileEntries(b.info) : []);
    const entry = entries.find((e) => classifyProfile(e) === ext.strategy) ?? null;
    ext.profileId = entry?.id ?? null;
    if (entry) ext.text = formatMhz(entry.actualMhz);
  } else {
    ext.profileId = null;
    if (!ext.text) ext.text = b.session ? formatMhz(b.session.requestedMhz) : (b.rateText || '10');
  }
}

async function onRateDialogStrategyChange(event: Event): Promise<void> {
  const el = event.target as HTMLSelectElement;
  const ext = rateDialogExt.value;
  const next = el.value as AcquisitionStrategy;
  if (next !== 'low-latency' && next !== 'precision' && next !== 'high-speed' && next !== 'extreme') {
    el.value = rateDialogStrategy.value;
    return;
  }
  ext.strategy = next;
  if (next === 'low-latency') {
    const b = rateBoardExt.value;
    ext.text = b?.session ? formatMhz(b.session.requestedMhz) : (b?.rateText || '10');
  }
  syncRateDialogSelection();
  rateDialog.error = '';
  await nextTick();
  el.value = rateDialogStrategy.value;
}

function onRateDialogProfileChange(event: Event): void {
  const el = event.target as HTMLSelectElement;
  const id = Number(el.value);
  if (!Number.isInteger(id) || id <= 0) return;
  rateDialogExt.value.profileId = id;
  syncRateDialogSelection();
  rateDialog.error = '';
}

async function onRateDialogExperimentalAck(event: Event): Promise<void> {
  const el = event.target as HTMLInputElement;
  const b = rateBoard.value;
  if (!b) return;
  const checked = el.checked;
  if (typeof wbRateApi.acknowledgeExperimental === 'function') {
    wbRateApi.acknowledgeExperimental(b.id, rateDialogStrategy.value, checked);
  } else {
    (b as RateBoardExt).experimentalAck = checked;
  }
  await nextTick();
  if (el.isConnected) el.checked = rateDialogExperimentalAck.value;
}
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
  if (!rateCanConfirm.value) return;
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
.exp-dialog-confirm { padding: 7px 9px; border: 1px solid color-mix(in srgb, var(--warn) 40%, var(--border)); border-radius: var(--radius); background: color-mix(in srgb, var(--warn) 8%, var(--panel)); line-height: 1.45; }
.exp-dialog-confirm .check { align-items: flex-start; }
.exp-dialog-confirm .check input { margin-top: 2px; }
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
