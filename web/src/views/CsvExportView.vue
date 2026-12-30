<template>
  <div class="page-scroll csv-page" data-testid="csv-page">
    <div class="page-inner csv-inner">
      <div class="page-header">
        <div>
          <h1>{{ t('csv.title') }}</h1>
          <p class="lead">{{ t('csv.subtitle') }}</p>
        </div>
        <div class="row gap-6 wrap">
          <button type="button" class="btn small" @click="openPage('records')"><AppIcon name="records" :size="14" /> {{ t('activity.records') }}</button>
          <button type="button" class="btn small" @click="openPage('heatmap')"><AppIcon name="heatmap" :size="14" /> {{ t('menu.go.heatmap') }}</button>
        </div>
      </div>

      <!-- Source card -->
      <section class="panel csv-card source-card">
        <div class="section-head">
          <h2 class="section-title">{{ t('csv.source') }}</h2>
          <div class="segmented no-select" role="group" :aria-label="t('csv.source')">
            <button type="button" class="seg-btn" :class="{ active: mode === 'current' }" data-testid="csv-mode-current" @click="chooseMode('current')">
              <AppIcon name="lock" :size="13" /> {{ t('csv.source.current') }}
            </button>
            <button type="button" class="seg-btn" :class="{ active: mode === 'recording' }" data-testid="csv-mode-recording" @click="chooseMode('recording')">
              <AppIcon name="records" :size="13" /> {{ t('csv.source.record') }}
            </button>
          </div>
        </div>

        <div v-if="mode === 'current'" class="source-current">
          <template v-if="currentSnapshot">
            <div class="row gap-6 wrap">
              <span class="badge" :class="currentSnapshot.meta.simulated ? 'sim' : 'real'">{{ currentSnapshot.meta.simulated ? t('csv.simulated') : t('csv.real') }}</span>
              <span v-if="csvTarget === 'replay'" class="badge replay">{{ t('top.replay') }}</span>
              <strong>{{ currentSnapshot.label }}</strong>
              <span class="muted small">· {{ t('csv.frozenFrame', { i: currentSnapshot.meta.frameIndex }) }}</span>
              <span class="badge ok">{{ t('common.readOnly') }}</span>
            </div>
            <div class="source-meta muted xs">
              {{ t('csv.freezeNote') }}
              <span v-if="currentSnapshot.meta.sensorRows"> · {{ t('csv.outputDims', { r: String(currentSnapshot.meta.sensorRows ?? ''), c: String(currentSnapshot.meta.sensorCols ?? '') }) }}</span>
              <span v-if="currentSnapshot.meta.columns"> · {{ currentSnapshot.meta.columns }} {{ t('records.columns') === 'Default wide columns' ? 'cols' : '列' }}</span>
            </div>
            <div class="row gap-6 mt-8 wrap">
              <button type="button" class="btn small" data-testid="csv-refreeze" @click="refreezeCurrent"><AppIcon name="refresh" :size="13" /> {{ t('csv.refreeze') }}</button>
              <button type="button" class="btn small" @click="requestCsvExport({ mode: 'current', target: targetForCurrent() })"><AppIcon name="export" :size="13" /> {{ t('csv.mode.current') }}</button>
            </div>
          </template>
          <div v-else class="callout warn small">
            <AppIcon name="warning" :size="15" /><span>{{ currentError || t('csv.currentUnavailable') }}</span>
            <button type="button" class="btn small" @click="openPage('heatmap')">{{ t('menu.go.heatmap') }}</button>
          </div>
        </div>

        <div v-else class="source-recording">
          <label class="field">
            <span class="field-label">{{ t('csv.recordSelect') }}</span>
            <select class="select" :value="recordingId" data-testid="csv-recording-select" :disabled="availableRecordings.length === 0" @change="onRecordingSelect">
              <option v-if="availableRecordings.length === 0" value="">{{ t('csv.noSource') }}</option>
              <option v-for="r in availableRecordings" :key="r.id" :value="r.id">{{ r.status === 'draft' ? '[' + t('record.draft') + '] ' : '[' + t('record.saved') + '] ' }}{{ r.name }} · {{ r.frameCount }}{{ t('common.frames') }} · {{ r.defaultColumns }}{{ t('records.columns') === 'Default wide columns' ? ' cols' : ' 列' }}</option>
            </select>
          </label>
          <template v-if="source && recMeta">
            <div class="row gap-6 wrap mt-8">
              <span class="badge" :class="recMeta.simulated ? 'sim' : 'real'">{{ recMeta.simulated ? t('csv.simulated') : t('csv.real') }}</span>
              <span v-if="recMeta.readOnly" class="badge warn">{{ t('common.readOnly') }}</span>
              <span class="badge">{{ recMeta.status === 'draft' ? t('record.draft') : t('record.saved') }}</span>
              <span class="muted small">{{ t('csv.sourceTime') }} {{ formatDate(recMeta.createdAt) }}</span>
              <span class="muted small">· {{ recMeta.frameCount }} {{ t('common.frames') }} · {{ formatDuration(recMeta.durationSeconds) }}</span>
            </div>
            <div class="source-meta muted xs">
              {{ recMeta.board.label }} · {{ recMeta.mapping ? recMeta.mapping.sensorName + ' · ' + recMeta.mapping.sensorRows + '×' + recMeta.mapping.sensorCols + ' · ' + t('records.frozenMapping') : t('sidebar.unbound') }}
            </div>
          </template>
          <div v-else-if="loading" class="callout info small mt-8"><AppIcon name="refresh" :size="15" /><span>{{ t('records.importing') }}</span></div>
          <div v-else-if="availableRecordings.length === 0" class="callout warn small mt-8">
            <AppIcon name="warning" :size="15" /><span>{{ t('csv.noSource') }}</span>
            <button type="button" class="btn small" @click="openPage('records')">{{ t('activity.records') }}</button>
          </div>
        </div>
      </section>

      <div v-if="!source" class="panel empty-state csv-empty">
        <AppIcon name="export" :size="34" />
        <strong>{{ mode === 'current' ? (currentError || t('csv.currentUnavailable')) : t('csv.noSource') }}</strong>
        <span>{{ t('csv.sourceEmpty') }} · {{ t('csv.readyHint') }}</span>
        <div class="actions">
          <button type="button" class="btn primary small" @click="openPage('heatmap')">{{ t('menu.go.heatmap') }}</button>
          <button type="button" class="btn small" @click="openPage('records')">{{ t('activity.records') }}</button>
        </div>
      </div>

      <div v-else class="csv-layout">
        <!-- Options column -->
        <div class="col gap-12">
          <!-- Content & layout -->
          <section class="panel csv-card">
            <h2 class="section-title">{{ t('csv.content') }}</h2>
            <div class="form-grid csv-form">
              <label class="field">
                <span class="field-label">{{ t('csv.mode') }}</span>
                <select v-model="options.content" class="select" data-testid="csv-content" :disabled="mode === 'current'">
                  <option v-if="mode === 'current'" value="frame">{{ t('csv.mode.current') }}</option>
                  <template v-else>
                    <option value="full_array">{{ t('csv.mode.whole') }}</option>
                    <option value="points">{{ t('csv.content.points') }}</option>
                    <option value="temperature" :disabled="!temperatureAvailable">{{ t('csv.content.temperature') }}</option>
                  </template>
                </select>
              </label>
              <label class="field">
                <span class="field-label">{{ t('csv.layout') }}</span>
                <select v-model="options.layout" class="select" data-testid="csv-layout" :disabled="options.content === 'temperature' || options.content === 'frame'">
                  <option value="wide">{{ t('csv.layout.wide') }}</option>
                  <option value="long">{{ t('csv.layout.long') }}</option>
                </select>
              </label>
              <label class="field">
                <span class="field-label">{{ t('csv.coords') }}</span>
                <select v-model="options.coordSpace" class="select" data-testid="csv-coord" :disabled="options.content === 'temperature' || !mapping">
                  <option value="sensor">{{ mapping ? t('csv.coords.sensor') : t('csv.coords.identity') }}</option>
                  <option value="board">{{ t('csv.coords.board') }}</option>
                </select>
              </label>
              <div class="field">
                <span class="field-label">{{ t('csv.outputDims', { r: outputDims.rows, c: outputDims.cols }) }}</span>
                <div class="callout info small compact-callout">
                  <AppIcon name="info" :size="14" />
                  <span>{{ coordSpaceNote }}</span>
                </div>
              </div>
            </div>
            <div v-if="options.content === 'temperature'" class="callout info small mt-8"><AppIcon name="info" :size="15" /><span>{{ temperatureAvailable ? t('csv.field.temp') + ' · ' + t('csv.rangeNote') : t('csv.tempUnavailable') }}</span></div>
          </section>

          <!-- Points -->
          <section v-if="options.content === 'points'" class="panel csv-card">
            <div class="section-head">
              <h2 class="section-title">{{ t('csv.points') }}</h2>
              <span class="badge" data-testid="csv-points-count">{{ t('csv.selectedPoints', { n: selectedPoints.length }) }}</span>
            </div>
            <p class="muted xs mb-8">{{ t('csv.pointHint') }} {{ t('csv.outputDims', { r: outputDims.rows, c: outputDims.cols }) }}</p>
            <div class="row gap-6 wrap point-pick-row">
              <input v-model="pickRows" class="input small point-pick-input" data-testid="csv-point-rowpick" :placeholder="t('csv.rowPick')" />
              <input v-model="pickCols" class="input small point-pick-input" data-testid="csv-point-colpick" :placeholder="t('csv.colPick')" />
              <button type="button" class="btn small" data-testid="csv-point-add" @click="addRowColSelection">{{ t('csv.rowColAdd') }}</button>
              <button type="button" class="btn small" data-testid="csv-points-all" @click="selectAllPoints">{{ t('csv.selectAll') }}</button>
              <button type="button" class="btn small" data-testid="csv-points-clear" @click="clearPoints">{{ t('csv.points.clear') }}</button>
            </div>
            <div v-if="pickError" class="field-error mt-4">{{ pickError }}</div>
            <div class="point-grid-wrap mt-8">
              <div class="point-grid" :style="{ gridTemplateColumns: 'repeat(' + outputDims.cols + ', minmax(16px, 1fr))' }" data-testid="csv-point-grid">
                <button
                  v-for="cell in pointGrid"
                  :key="cell.key"
                  type="button"
                  class="point-cell"
                  :class="{ selected: selectedSet.has(cell.key), tiny: outputDims.cols > 12 }"
                  :title="cell.label"
                  :data-testid="'csv-point-' + (cell.r + 1) + '-' + (cell.c + 1)"
                  :aria-pressed="selectedSet.has(cell.key)"
                  @click="togglePoint(cell.key)"
                >
                  {{ outputDims.cols <= 12 ? (cell.r + 1) + '.' + (cell.c + 1) : '·' }}
                </button>
              </div>
            </div>
            <div class="callout warn small mt-8" v-if="options.content === 'points' && selectedPoints.length === 0"><AppIcon name="warning" :size="14" /><span>{{ t('csv.points.none') }}</span></div>
          </section>

          <!-- Range & extraction -->
          <section class="panel csv-card">
            <h2 class="section-title">{{ t('csv.range') }}</h2>
            <div class="form-grid csv-form">
              <label class="field">
                <span class="field-label">{{ t('csv.range') }}</span>
                <select v-model="options.rangeMode" class="select" data-testid="csv-range-mode" :disabled="mode === 'current' || options.try10">
                  <option value="all">{{ t('csv.range.all') }}</option>
                  <option value="frames">{{ t('csv.range.range') }}</option>
                  <option value="last">{{ t('csv.range.last') }}</option>
                </select>
              </label>
              <label class="field">
                <span class="field-label">{{ t('csv.range.every') }}</span>
                <select v-model="options.extraction" class="select" data-testid="csv-extraction" :disabled="mode === 'current' || options.try10">
                  <option value="none">{{ t('csv.rangeNote') === 'Original frame numbers are never reordered or auto-downsampled; gaps keep their original numbers.' ? 'No sampling' : '不抽帧' }}</option>
                  <option value="every_n">{{ t('csv.range.interval') }}</option>
                </select>
              </label>
              <template v-if="options.rangeMode === 'frames' && !options.try10 && mode !== 'current'">
                <label class="field">
                  <span class="field-label">{{ t('csv.range.start') }}</span>
                  <input v-model.number="options.startFrame" type="number" min="0" class="input" data-testid="csv-start-frame" />
                </label>
                <label class="field">
                  <span class="field-label">{{ t('csv.range.end') }}</span>
                  <input v-model.number="options.endFrame" type="number" min="0" class="input" data-testid="csv-end-frame" />
                </label>
              </template>
              <label v-if="options.rangeMode === 'last' && !options.try10 && mode !== 'current'" class="field">
                <span class="field-label">{{ t('csv.range.lastN') }}</span>
                <input v-model.number="options.lastSeconds" type="number" min="0.1" step="0.1" class="input" data-testid="csv-last-seconds" />
              </label>
              <label v-if="options.extraction === 'every_n' && mode !== 'current' && !options.try10" class="field">
                <span class="field-label">{{ t('csv.range.every') }}</span>
                <input v-model.number="options.everyN" type="number" min="1" step="1" class="input" data-testid="csv-every-n" />
              </label>
            </div>
            <label class="check small mt-8">
              <input type="checkbox" v-model="options.try10" data-testid="csv-try10" :disabled="mode === 'current'" />
              <span>{{ t('csv.try10') }}</span>
            </label>
            <div class="hint mt-4">{{ options.try10 ? t('csv.try10Active') : t('csv.rangeNote') }}</div>
          </section>

          <!-- Fields -->
          <section class="panel csv-card">
            <h2 class="section-title">{{ t('csv.fields') }}</h2>
            <div class="field-checks">
              <label class="check small" :class="{ disabled: options.content === 'temperature' }">
                <input type="checkbox" v-model="options.measures.ohm" :disabled="options.content === 'temperature'" data-testid="csv-measure-ohm" />
                <span>{{ t('csv.field.ohm') }}</span>
              </label>
              <label class="check small" :class="{ disabled: options.content === 'temperature' }">
                <input type="checkbox" v-model="options.measures.pressure" :disabled="options.content === 'temperature' || !mapping" data-testid="csv-measure-pressure" />
                <span>{{ t('csv.field.pressure') }}</span>
              </label>
              <label class="check small" :class="{ disabled: options.content === 'temperature' }">
                <input type="checkbox" v-model="options.measures.code" :disabled="options.content === 'temperature'" data-testid="csv-measure-code" />
                <span>{{ t('csv.field.code') }}</span>
              </label>
              <label class="check small" :class="{ disabled: options.content === 'temperature' }">
                <input type="checkbox" v-model="options.measures.quality" :disabled="options.content === 'temperature'" data-testid="csv-measure-quality" />
                <span>{{ t('csv.field.quality') }}</span>
              </label>
              <label class="check small" :class="{ disabled: options.content === 'temperature' }">
                <input type="checkbox" v-model="options.includeUnwrapped" :disabled="options.content === 'temperature'" data-testid="csv-unwrap" />
                <span>{{ t('csv.field.unwrap') }}</span>
              </label>
              <label class="check small">
                <input type="checkbox" :checked="true" disabled />
                <span>{{ t('csv.field.metadata') }}</span>
              </label>
            </div>
            <p class="muted xs mt-8">{{ t('csv.field.metaNote') }}</p>
            <div v-if="options.measures.pressure && options.content !== 'temperature' && !hasCurve" class="callout warn small mt-8"><AppIcon name="warning" :size="14" /><span>{{ t('csv.pressureNoCurve') }}</span></div>
            <div v-if="options.content !== 'temperature' && selectedMeasureList.length === 0" class="callout warn small mt-8"><AppIcon name="warning" :size="14" /><span>{{ t('csv.noMeasures') }}</span></div>
          </section>

          <!-- Volume & filename -->
          <section class="panel csv-card">
            <h2 class="section-title">{{ t('csv.estimate') }}</h2>
            <div class="form-grid csv-form">
              <label class="field full">
                <span class="field-label">{{ t('csv.filename') }}</span>
                <input v-model="customName" class="input mono" data-testid="csv-filename" @input="nameTouched = true" />
                <span class="hint">{{ t('csv.sanitized') }} {{ nameError || '' }}</span>
              </label>
              <label class="field">
                <span class="field-label">{{ t('csv.volumes') }}</span>
                <select v-model="options.volumeMode" class="select" data-testid="csv-volume-mode">
                  <option value="auto">{{ destMode === 'download' ? t('csv.volumes.download') : t('csv.volumes.auto') }}</option>
                  <option value="single">{{ t('csv.volumes.single') }}</option>
                </select>
              </label>
              <div class="field">
                <span class="field-label">{{ t('csv.destination') }}</span>
                <div class="dest-toggle no-select">
                  <button type="button" class="seg-btn" :class="{ active: destMode === 'fs' }" :disabled="!fsSupported" data-testid="csv-dest-fs" @click="destMode = 'fs'"><AppIcon name="save" :size="13" /> {{ t('csv.dest.fs') }}</button>
                  <button type="button" class="seg-btn" :class="{ active: destMode === 'download' }" data-testid="csv-dest-download" @click="destMode = 'download'"><AppIcon name="download" :size="13" /> {{ t('csv.dest.download') }}</button>
                </div>
              </div>
            </div>
            <div class="callout info small mt-8">
              <AppIcon name="info" :size="14" />
              <span>{{ destMode === 'fs' ? t('csv.dest.fsDesc') : t('csv.dest.downloadDesc') }}</span>
            </div>
            <div v-if="!fsSupported" class="callout warn small mt-8"><AppIcon name="warning" :size="14" /><span>{{ t('csv.fsUnsupported') }}</span></div>
            <div v-else class="hint mt-8">{{ t('csv.fsNote') }}</div>
            <div class="hint mt-4">{{ destMode === 'download' ? t('csv.browserModeNote') + ' ' + t('csv.volumes.downloadLimit', { mb: 32 }) : t('csv.metaManifest') }}</div>
          </section>
        </div>

        <!-- Summary/preview column -->
        <div class="col gap-12 summary-col">
          <section class="panel csv-card summary-card" data-testid="csv-summary">
            <div class="section-head">
              <h2 class="section-title">{{ t('csv.summary') }}</h2>
              <span class="badge" :class="plan ? 'ok' : 'danger'">{{ plan ? t('csv.readyBadge') : t('error.title') }}</span>
            </div>
            <div v-if="planError" class="callout danger small" data-testid="csv-plan-error"><AppIcon name="alertCircle" :size="15" /><span>{{ t('csv.planError', { reason: planError }) }}</span></div>
            <template v-else-if="plan && estimate">
              <div class="summary-grid">
                <div><span class="muted xs">{{ t('records.frames') }}</span><strong data-testid="csv-frames">{{ plan.output_frames }}</strong></div>
                <div><span class="muted xs">{{ t('csv.rows') }}</span><strong data-testid="csv-rows">{{ plan.data_rows }}</strong></div>
                <div><span class="muted xs">{{ t('records.columns') }}</span><strong data-testid="csv-columns">{{ plan.column_count }}</strong></div>
                <div><span class="muted xs">{{ t('csv.volumes') }}</span><strong data-testid="csv-volumes">{{ estimatedChunks }}</strong></div>
                <div><span class="muted xs">{{ t('csv.size') }}</span><strong data-testid="csv-size">{{ formatBytes(estimatedBytes) }}</strong></div>
                <div><span class="muted xs">{{ t('csv.experimentTime') }}</span><strong data-testid="csv-duration">{{ formatDuration(coveredSeconds) }}</strong></div>
              </div>
              <div class="summary-line small">
                <span>{{ t('csv.summary.frames', { n: plan.output_frames }) }} · {{ t('csv.summary.rows', { n: plan.data_rows }) }} · {{ t('csv.summary.cols', { n: plan.column_count }) }} · {{ t('csv.summary.volumes', { n: estimatedChunks }) }}</span>
              </div>
              <div class="summary-line small muted">{{ t('csv.sizeEstimateOnly') }} {{ t('csv.summary.duration', { t: formatDuration(coveredSeconds) }) }}</div>
              <div v-if="plan.column_count > 2000" class="callout warn small mt-8"><AppIcon name="warning" :size="14" /><span>{{ t('csv.tooManyColumns', { n: plan.column_count }) }}</span></div>
              <div v-for="(w, i) in plan.warnings" :key="i" class="callout warn small mt-6"><AppIcon name="warning" :size="13" /><span>{{ warningText(w) }}</span></div>
              <div class="callout info small mt-8"><AppIcon name="info" :size="14" /><span>{{ t('csv.recordsNotPublished') }} {{ t('csv.metaManifest') }}</span></div>
            </template>
            <div v-else class="muted small">{{ t('csv.noPlan') }}</div>
          </section>

          <!-- Preview -->
          <section class="panel csv-card preview-card">
            <div class="section-head">
              <h2 class="section-title">{{ t('csv.preview') }}</h2>
              <span class="muted xs">{{ t('csv.previewBomNote') }}</span>
            </div>
            <div v-if="previewLoading" class="muted small">{{ t('csv.previewLoading') }}</div>
            <div v-else-if="preview.lines.length === 0" class="empty-state small">{{ t('csv.previewEmpty') }}</div>
            <div v-else class="preview-scroll" data-testid="csv-preview">
              <pre class="preview-pre mono">{{ preview.lines.join('\n') }}</pre>
            </div>
            <div v-if="preview.truncated" class="muted xs mt-4">{{ t('csv.previewTruncated', { n: preview.rowCount }) }}</div>
          </section>

          <!-- Export actions & result -->
          <section class="panel csv-card export-card">
            <h2 class="section-title">{{ t('csv.exportFs') }} / {{ t('csv.exportDownload') }}</h2>
            <div class="hint mb-8">{{ t('csv.readyHint') }}</div>
            <div class="callout info small mb-8" data-testid="csv-download-parts-hint"><AppIcon name="info" :size="14" /><span class="grow">{{ t('csv.downloadPartsHint') }}</span></div>
            <div v-if="singleLargeWarning" class="callout warn small mb-8" data-testid="csv-single-large-warn"><AppIcon name="warning" :size="14" /><span class="grow">{{ t('csv.singleLargeWarn', { size: singleLargeWarning }) }}</span></div>
            <div class="export-actions">
              <button
                type="button"
                class="btn primary large"
                data-testid="csv-export-fs"
                :disabled="!canExport || exportBusy || !fsSupported"
                :title="!fsSupported ? t('csv.fsUnsupported') : ''"
                @click="handleFsExport"
              >
                <AppIcon name="save" :size="16" />
                {{ exportBusy && lastAction === 'fs' ? t('csv.exporting') : (needMultipleFiles ? t('csv.exportDir') : t('csv.exportFs')) }}
              </button>
              <button
                type="button"
                class="btn large"
                data-testid="csv-export-download"
                :disabled="!canExport || exportBusy"
                @click="handleDownloadExport"
              >
                <AppIcon name="download" :size="16" />
                {{ exportBusy && lastAction === 'download' ? t('csv.exporting') : t('csv.exportDownload') }}
              </button>
            </div>
            <div class="export-notes muted xs mt-8">
              <div><AppIcon name="info" :size="12" /> {{ t('csv.savedHint') }}</div>
              <div><AppIcon name="download" :size="12" /> {{ t('csv.downloadHint') }}</div>
            </div>
            <div v-if="exportBusy" class="callout info small mt-8"><AppIcon name="refresh" :size="14" /><span>{{ t('csv.progress') }} · {{ exportTask.framesDone }} / {{ exportTask.framesTotal || '?' }} {{ t('common.frames') }}</span></div>

            <div v-if="lastResult" class="export-result" :class="lastResult.kind" data-testid="csv-result">
              <div class="row gap-8 result-head">
                <AppIcon :name="lastResult.kind === 'saved' || lastResult.kind === 'download' ? 'checkCircle' : lastResult.kind === 'cancelled' ? 'info' : 'alertCircle'" :size="20" />
                <div class="grow">
                  <strong data-testid="csv-result-title">{{ lastResult.title }}</strong>
                  <div class="small" data-testid="csv-result-message">{{ lastResult.message }}</div>
                </div>
              </div>
              <div v-if="lastResult.detail" class="small muted mt-4">{{ lastResult.detail }}</div>
              <div v-if="lastResult.cleanup" class="callout warn small mt-8"><AppIcon name="warning" :size="13" /><span>{{ lastResult.cleanup }}</span></div>
              <div v-if="lastResult.links.length > 0" class="result-links mt-8">
                <div class="muted xs mb-4">{{ t('csv.filesCreated', { n: lastResult.links.length }) }} · {{ t('csv.linkExpires') }}</div>
                <button
                  v-for="link in lastResult.links"
                  :key="link.fileName"
                  type="button"
                  class="btn small result-link"
                  :class="{ primary: link.role === 'csv' }"
                  :data-testid="'csv-link-' + link.role + '-' + link.fileName"
                  @click="link.trigger()"
                >
                  <AppIcon :name="link.role === 'csv' ? 'download' : 'clipboard'" :size="13" />
                  <span class="ellipsis">{{ link.role === 'csv' ? link.fileName : t('csv.part.manifest') + ' (' + link.fileName + ')' }}</span>
                  <span class="muted xs">{{ formatBytes(link.bytes) }}</span>
                </button>
                <div v-if="lastResult.autoTriggered" class="muted xs mt-4">{{ t('csv.successDownload', { name: lastResult.autoTriggered }) }} · {{ t('csv.downloadReminder') }}</div>
              </div>
            </div>
          </section>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, shallowRef, watch } from 'vue';
import AppIcon from '../components/AppIcon.vue';
import { t } from '../i18n';
import { openPage, toast, log } from '../app/ui';
import {
  activeBoard, buildCsvSourceForRecording, buildCurrentCsvSourceForTarget, beginExportTask, csvRequest, defaultCsvNameForSource,
  drafts, exportTask, finishExportTask, getDisplayMapping, replay, requestCsvExport, savedRecords, setExportCancelHandler,
  targetMode, updateExportTask,
  type CurrentCsvBuildResult, type RecordingCsvBuildResult
} from '../app/workbench';
import {
  createBlobDestination, createBlobDownloadLinks, DEFAULT_MAX_CHUNK_BYTES, DEFAULT_MAX_CHUNK_ROWS, DOWNLOAD_MAX_CHUNK_BYTES,
  ExportCancelToken, fileSystemAccessSupported, iterateSelected, iterateSelectedEvents, pickCsvDirectoryDestination,
  pickCsvFileDestination, prepareCsvExport, revokeDownloadLinks, RowBuilder, runCsvExport, tableHeaderColumns,
  triggerDownloadLink, validateExportName,
  type BlobDestination, type CsvDestination, type CsvExportProgress, type CsvExportResult, type CsvSource, type DownloadLink,
  type ExportPlan, type SelectionInput
} from '../core/csv';
import { formatBytes, formatDuration } from '../core/util/format';
import type { RecordingMeta } from '../app/domain';

type Delivery = 'fs' | 'download';
interface PreparedAction {
  selection: SelectionInput;
  plan: ExportPlan;
  estimate: Record<string, unknown>;
  baseName: string;
  fullName: string;
  needDirectory: boolean;
}
interface ResultLinkView {
  fileName: string;
  role: 'csv' | 'metadata' | 'manifest';
  bytes: number;
  trigger: () => void;
}
interface ExportResultView {
  kind: 'saved' | 'download' | 'cancelled' | 'failed';
  title: string;
  message: string;
  detail?: string;
  cleanup?: string;
  links: ResultLinkView[];
  autoTriggered?: string;
}

const mode = ref<'current' | 'recording'>('current');
const recordingId = ref('');
const loading = ref(false);
const currentError = ref('');
const currentSnapshot = shallowRef<CurrentCsvBuildResult | null>(null);
const recMeta = ref<RecordingMeta | null>(null);
const source = shallowRef<CsvSource | null>(null);
const mapping = computed(() => mode.value === 'current' ? (currentSnapshot.value?.meta.mapping ?? null) : (recMeta.value?.mapping ?? null));
const csvTarget = ref<'board' | 'replay'>('board');
const plan = shallowRef<ExportPlan | null>(null);
const estimate = shallowRef<Record<string, unknown> | null>(null);
const planError = ref('');
const previewLoading = ref(false);
const preview = reactive<{ lines: string[]; rowCount: number; truncated: boolean }>({ lines: [], rowCount: 0, truncated: false });
const pickRows = ref('');
const pickCols = ref('');
const pickError = ref('');
const selectedPoints = ref<string[]>([]);
const selectedSet = computed(() => new Set(selectedPoints.value));
const customName = ref('');
const nameTouched = ref(false);
const destMode = ref<Delivery>('download');
const lastResult = shallowRef<ExportResultView | null>(null);
const exportBusy = ref(false);
const lastAction = ref<Delivery | null>(null);
const fsSupported = ref(false);

const options = reactive({
  content: 'full_array' as 'full_array' | 'points' | 'temperature' | 'frame',
  layout: 'wide' as 'wide' | 'long',
  coordSpace: 'sensor' as 'sensor' | 'board',
  rangeMode: 'all' as 'all' | 'frames' | 'last',
  startFrame: 0,
  endFrame: 0,
  lastSeconds: 10,
  extraction: 'none' as 'none' | 'every_n',
  everyN: 2,
  measures: { ohm: true, pressure: false, code: false, quality: false },
  includeUnwrapped: false,
  try10: false,
  volumeMode: 'auto' as 'auto' | 'single'
});

const availableRecordings = computed<RecordingMeta[]>(() => {
  const all = [...savedRecords.value, ...drafts.value];
  return all.sort((a, b) => (b.savedAt ?? b.endedAt ?? b.createdAt).localeCompare(a.savedAt ?? a.endedAt ?? a.createdAt));
});
const temperatureAvailable = computed(() => {
  const s = source.value;
  if (!s) return false;
  try { return s.temperatureAvailable(); } catch { return false; }
});
const hasCurve = computed(() => {
  const cal = source.value?.calibration;
  if (!cal || typeof cal !== 'object') return false;
  const pts = (cal as Record<string, unknown>)['points'];
  return Array.isArray(pts) && pts.length >= 2;
});
const selectedMeasureList = computed(() => ['ohm', 'pressure', 'code', 'quality'].filter((k) => options.measures[k as keyof typeof options.measures]));
const outputDims = computed(() => {
  if (options.content === 'temperature') return { rows: 0, cols: 0 };
  const s = source.value;
  if (!s) return { rows: 0, cols: 0 };
  if (options.coordSpace === 'sensor' && mapping.value) return { rows: mapping.value.sensorRows, cols: mapping.value.sensorCols };
  return { rows: s.rows, cols: s.cols };
});
const coordSpaceNote = computed(() => {
  if (options.content === 'temperature') return t('csv.field.temp');
  if (!mapping.value) return t('csv.coords.identity');
  if (options.coordSpace === 'board') return t('csv.coordsNote', { n: outputDims.value.rows * outputDims.value.cols });
  return t('csv.coords.sensor');
});
const pointGrid = computed(() => {
  const dims = outputDims.value;
  const out: Array<{ key: string; r: number; c: number; label: string }> = [];
  for (let r = 0; r < Math.min(dims.rows, 100); r++) {
    for (let c = 0; c < Math.min(dims.cols, 100); c++) {
      out.push({ key: r + ',' + c, r, c, label: 'R' + (r + 1) + 'C' + (c + 1) });
    }
  }
  return out;
});
const estimatedChunks = computed(() => Number(estimate.value?.['estimated_chunks'] ?? 0));
const estimatedBytes = computed(() => Number(estimate.value?.['estimated_bytes'] ?? 0));
const singleLargeWarning = computed(() => (destMode.value === 'download' && options.volumeMode === 'single' && estimatedBytes.value > 64 * 1024 * 1024 ? formatBytes(estimatedBytes.value) : ''));
const coveredSeconds = computed(() => {
  const p = plan.value;
  if (!p) return 0;
  const rr = p.range_resolved as Record<string, unknown>;
  return Number(rr['covered_duration_s'] ?? rr['experiment_duration_s'] ?? 0);
});
const needMultipleFiles = computed(() => {
  const p = plan.value;
  if (!p) return false;
  return p.table_count > 1 || estimatedChunks.value > 1;
});
const canExport = computed(() => Boolean(source.value && plan.value && !planError.value && !exportBusy.value));
const nameError = computed(() => {
  const n = customName.value.trim();
  if (!n) return t('sensors.editorNameRequired');
  const res = validateExportName(n);
  return res.ok ? '' : res.message;
});

function formatDate(value: string | undefined): string {
  if (!value) return '—';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  const p = (n: number) => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
}
function warningText(w: unknown): string {
  if (!w || typeof w !== 'object') return String(w);
  const rec = w as Record<string, unknown>;
  return String(rec.detail ?? rec.message ?? rec.code ?? JSON.stringify(w));
}
function targetForCurrent(): 'board' | 'replay' {
  return targetMode.value === 'replay' && replay.active ? 'replay' : 'board';
}

// ------------------------------------------------------------------ source setup
function resetOptionsForCurrent(snap: CurrentCsvBuildResult): void {
  options.content = 'frame';
  options.layout = 'wide';
  options.coordSpace = snap.meta.mapping ? 'sensor' : 'board';
  options.rangeMode = 'all';
  options.extraction = 'none';
  options.try10 = false;
  options.volumeMode = 'auto';
  options.measures = { ohm: true, pressure: false, code: false, quality: false };
  options.includeUnwrapped = false;
  selectedPoints.value = [];
  pickRows.value = '';
  pickCols.value = '';
  pickError.value = '';
  customName.value = snap.defaultName;
  nameTouched.value = false;
}

async function refreezeCurrent(): Promise<boolean> {
  try {
    const snap = buildCurrentCsvSourceForTarget({ target: csvTarget.value });
    currentSnapshot.value = snap;
    source.value = snap.source;
    recMeta.value = null;
    currentError.value = '';
    resetOptionsForCurrent(snap);
    await nextTick();
    recalc();
    return true;
  } catch (error) {
    currentError.value = error instanceof Error ? error.message : String(error);
    return false;
  }
}

function resetOptionsForRecording(res: RecordingCsvBuildResult): void {
  options.content = 'full_array';
  options.layout = 'wide';
  options.coordSpace = res.meta.mapping ? 'sensor' : 'board';
  options.rangeMode = 'all';
  options.startFrame = 0;
  options.endFrame = Math.max(0, res.frames.length - 1);
  options.lastSeconds = 10;
  options.extraction = 'none';
  options.everyN = 2;
  options.measures = { ohm: true, pressure: false, code: false, quality: false };
  options.includeUnwrapped = false;
  options.try10 = false;
  options.volumeMode = 'auto';
  selectedPoints.value = [];
  pickRows.value = '';
  pickCols.value = '';
  pickError.value = '';
  customName.value = res.defaultName;
  nameTouched.value = false;
}

async function selectRecording(id: string): Promise<void> {
  recordingId.value = id;
  source.value = null;
  recMeta.value = null;
  currentSnapshot.value = null;
  plan.value = null;
  estimate.value = null;
  planError.value = '';
  preview.lines = [];
  if (!id) return;
  loading.value = true;
  try {
    const res = await buildCsvSourceForRecording(id);
    recMeta.value = res.meta;
    source.value = res.source;
    resetOptionsForRecording(res);
    await nextTick();
    recalc();
  } catch (error) {
    planError.value = error instanceof Error ? error.message : String(error);
  } finally {
    loading.value = false;
  }
}

async function initFromRequest(): Promise<void> {
  cleanupLinks();
  lastResult.value = null;
  planError.value = '';
  const req = csvRequest;
  const target = req.seq > 0 ? req.target : targetForCurrent();
  csvTarget.value = target;
  const wantId = req.recordingId;
  if (req.mode === 'recording') {
    mode.value = 'recording';
    const id = wantId || availableRecordings.value[0]?.id || '';
    if (id) await selectRecording(id);
    else { source.value = null; recMeta.value = null; recordingId.value = ''; }
    return;
  }
  // Requested current frame (or default): try a frozen snapshot first.
  try {
    const snap = buildCurrentCsvSourceForTarget({ target });
    mode.value = 'current';
    currentSnapshot.value = snap;
    source.value = snap.source;
    recMeta.value = null;
    currentError.value = '';
    resetOptionsForCurrent(snap);
    await nextTick();
    recalc();
    return;
  } catch (error) {
    currentError.value = error instanceof Error ? error.message : String(error);
  }
  // No current frame: fall back to an existing recording/draft.
  if (availableRecordings.value.length > 0) {
    mode.value = 'recording';
    await selectRecording(wantId || availableRecordings.value[0]!.id);
  } else {
    mode.value = 'current';
    source.value = null;
    currentSnapshot.value = null;
  }
}

async function chooseMode(next: 'current' | 'recording'): Promise<void> {
  if (exportBusy.value) return;
  if (next === mode.value) return;
  cleanupLinks();
  lastResult.value = null;
  planError.value = '';
  if (next === 'current') {
    mode.value = 'current';
    csvTarget.value = targetForCurrent();
    const ok = await refreezeCurrent();
    if (!ok) {
      source.value = null;
      currentSnapshot.value = null;
    }
  } else {
    mode.value = 'recording';
    const id = recordingId.value || availableRecordings.value[0]?.id || '';
    if (id) await selectRecording(id);
    else { source.value = null; recMeta.value = null; plan.value = null; estimate.value = null; }
  }
}

async function onRecordingSelect(event: Event): Promise<void> {
  const id = (event.target as HTMLSelectElement).value;
  await selectRecording(id);
}

// ------------------------------------------------------------------ selection / plan
function contentForName(): string {
  if (mode.value === 'current') return 'frame';
  if (options.content === 'temperature') return 'temperature';
  if (options.content === 'points') return 'points';
  if (options.try10 || options.rangeMode !== 'all' || options.extraction !== 'none') return 'range';
  return 'full_array';
}

function buildSelection(delivery: Delivery): SelectionInput {
  const isCurrent = mode.value === 'current';
  const content = isCurrent ? 'frame' : options.content;
  const layout = content === 'temperature' ? 'events' : options.layout;
  let range: SelectionInput['range'];
  let extraction: SelectionInput['extraction'];
  if (isCurrent) {
    range = { mode: 'all' };
    extraction = { mode: 'none' };
  } else if (options.try10) {
    range = { mode: 'duration', start_s: 0, duration_s: 10 };
    extraction = { mode: 'none' };
  } else {
    range = options.rangeMode === 'frames'
      ? { mode: 'frames', start_frame: Math.max(0, Math.floor(Number(options.startFrame) || 0)), end_frame: Math.max(0, Math.floor(Number(options.endFrame) || 0)) }
      : options.rangeMode === 'last'
        ? { mode: 'last', seconds: Math.max(0.1, Number(options.lastSeconds) || 0) }
        : { mode: 'all' };
    extraction = options.extraction === 'every_n' ? { mode: 'every_n', every_n: Math.max(1, Math.floor(Number(options.everyN) || 1)) } : { mode: 'none' };
  }
  const chunks: SelectionInput['chunks'] = options.volumeMode === 'single'
    ? { mode: 'single' }
    : {
      mode: 'auto',
      max_bytes: delivery === 'download' ? DOWNLOAD_MAX_CHUNK_BYTES : DEFAULT_MAX_CHUNK_BYTES,
      max_data_rows: DEFAULT_MAX_CHUNK_ROWS
    };
  const sel: SelectionInput = {
    content,
    layout,
    coordinate_space: content === 'temperature' ? 'board' : options.coordSpace,
    include_unwrapped: options.includeUnwrapped,
    metadata: true,
    chunks,
    split_columns: false,
    excel_ack: true,
    frame_index: isCurrent ? (currentSnapshot.value?.meta.frameIndex ?? null) : null,
    range,
    extraction
  };
  if (content !== 'temperature') {
    const measures = ['ohm', 'pressure', 'code', 'quality'].filter((k) => options.measures[k as keyof typeof options.measures]);
    sel.measures = measures;
  }
  if (content === 'points') {
    sel.points = selectedPoints.value.map((key) => {
      const [r, c] = key.split(',').map((v) => Number(v));
      return [r ?? 0, c ?? 0] as [number, number];
    });
  }
  return sel;
}

let recalcTimer: ReturnType<typeof setTimeout> | null = null;
let previewSeq = 0;
function scheduleRecalc(): void {
  if (recalcTimer !== null) clearTimeout(recalcTimer);
  recalcTimer = setTimeout(() => { recalcTimer = null; recalc(); }, 100);
}

function recalc(): void {
  const src = source.value;
  if (!src) { plan.value = null; estimate.value = null; preview.lines = []; return; }
  if (mode.value === 'current' && !currentSnapshot.value) { plan.value = null; return; }
  const delivery = destMode.value;
  try {
    const sel = buildSelection(delivery);
    const prepared = prepareCsvExport({ source: src, selection: sel });
    plan.value = prepared.plan;
    estimate.value = prepared.estimate;
    planError.value = '';
    // Update default filename while user has not manually edited it.
    if (!nameTouched.value) {
      const shortCode = mapping.value ? String((mapping.value as { shortCode?: string }).shortCode ?? '') : '';
      customName.value = defaultCsvNameForSource(src, contentForName(), options.coordSpace, { sensorShort: shortCode });
    }
    buildPreview(prepared.plan, src);
  } catch (error) {
    plan.value = null;
    estimate.value = null;
    planError.value = error instanceof Error ? error.message : String(error);
    preview.lines = [];
  }
}

async function buildPreview(p: ExportPlan, src: CsvSource): Promise<void> {
  const seq = ++previewSeq;
  previewLoading.value = true;
  try {
    const builder = new RowBuilder(p, src);
    const header = tableHeaderColumns(p, 0);
    const lines: string[] = [header.join(',')];
    let rowCount = 0;
    const maxRows = 6;
    if (p.content === 'temperature') {
      for (const hit of iterateSelectedEvents(src, p)) {
        const enc = builder.encodeEvent(hit.event, hit.relNs);
        for (const row of enc.rows) {
          if (rowCount >= maxRows) break;
          lines.push(row); rowCount++;
        }
        if (rowCount >= maxRows) break;
      }
    } else {
      for (const hit of iterateSelected(src, p)) {
        const codes = src.readCodes(hit.entry);
        const encs = builder.encodeFrame(hit.entry, codes, hit.unwrapUs);
        for (const enc of encs) {
          for (const row of enc.rows) {
            if (rowCount >= maxRows) break;
            lines.push(row); rowCount++;
          }
        }
        if (rowCount >= maxRows) break;
      }
    }
    if (seq !== previewSeq) return;
    preview.lines = lines;
    preview.rowCount = rowCount;
    preview.truncated = p.output_frames > maxRows || (p.content === 'temperature' && rowCount >= maxRows);
  } catch (error) {
    if (seq !== previewSeq) return;
    preview.lines = [];
    preview.truncated = false;
    planError.value = error instanceof Error ? error.message : String(error);
  } finally {
    if (seq === previewSeq) previewLoading.value = false;
  }
}

// ------------------------------------------------------------------ point selection
function parseIndexList(text: string, max: number): number[] | null {
  const raw = text.trim();
  if (!raw) return [];
  const out = new Set<number>();
  for (const part of raw.split(/[,，\s]+/).filter(Boolean)) {
    const m = part.match(/^(\d+)(?:\s*[-~–]\s*(\d+))?$/);
    if (!m) return null;
    const a = Number(m[1]);
    const b = m[2] ? Number(m[2]) : a;
    if (!Number.isInteger(a) || !Number.isInteger(b) || a < 1 || b < 1 || a > max || b > max || b < a) return null;
    for (let i = a; i <= b; i++) out.add(i - 1);
  }
  return Array.from(out).sort((x, y) => x - y);
}
function addRowColSelection(): void {
  const dims = outputDims.value;
  const rows = parseIndexList(pickRows.value, dims.rows);
  const cols = parseIndexList(pickCols.value, dims.cols);
  if (rows === null || cols === null || rows.length === 0 || cols.length === 0) {
    pickError.value = t('csv.invalidName', { reason: t('csv.rowPick') }) + ' / ' + t('csv.colPick');
    return;
  }
  pickError.value = '';
  const set = new Set(selectedPoints.value);
  for (const r of rows) for (const c of cols) set.add(r + ',' + c);
  selectedPoints.value = Array.from(set);
}
function togglePoint(key: string): void {
  const set = new Set(selectedPoints.value);
  if (set.has(key)) set.delete(key); else set.add(key);
  selectedPoints.value = Array.from(set);
}
function selectAllPoints(): void {
  selectedPoints.value = pointGrid.value.map((x) => x.key);
}
function clearPoints(): void {
  selectedPoints.value = [];
}

// ------------------------------------------------------------------ actions
function normalizedName(): { ok: boolean; baseName: string; fullName: string; message?: string } {
  const raw = customName.value.trim();
  const res = validateExportName(raw);
  if (!res.ok) return { ok: false, baseName: '', fullName: '', message: res.message };
  const base = raw.toLowerCase().endsWith('.csv') ? raw.slice(0, -4) : raw;
  return { ok: true, baseName: base.trim(), fullName: base.trim() + '.csv' };
}

function prepareForAction(delivery: Delivery): PreparedAction | null {
  const src = source.value;
  if (!src) return null;
  const nm = normalizedName();
  if (!nm.ok) {
    lastResult.value = { kind: 'failed', title: t('error.title'), message: t('csv.failed', { reason: nm.message ?? '' }), links: [] };
    return null;
  }
  try {
    const sel = buildSelection(delivery);
    const prepared = prepareCsvExport({ source: src, selection: sel });
    if (!prepared.plan.output_frames || prepared.plan.output_frames <= 0) {
      lastResult.value = { kind: 'failed', title: t('error.title'), message: t('csv.zeroFrames'), links: [] };
      return null;
    }
    const chunks = Number(prepared.estimate['estimated_chunks'] ?? 0);
    return {
      selection: sel, plan: prepared.plan, estimate: prepared.estimate,
      baseName: nm.baseName, fullName: nm.fullName,
      needDirectory: delivery === 'fs' && (prepared.plan.table_count > 1 || chunks > 1)
    };
  } catch (error) {
    const reason = error instanceof Error ? error.message : String(error);
    lastResult.value = { kind: 'failed', title: t('error.title'), message: t('csv.failed', { reason }), links: [] };
    return null;
  }
}

let activeToken: ExportCancelToken | null = null;
let rawLinks: DownloadLink[] = [];
let activeBlobDest: BlobDestination | null = null;

function cleanupLinks(): void {
  if (rawLinks.length > 0) {
    revokeDownloadLinks(rawLinks);
    rawLinks = [];
  }
  if (activeBlobDest) {
    try { activeBlobDest.dispose(); } catch { /* ignore */ }
    activeBlobDest = null;
  }
}

function makeLinks(dest: BlobDestination): ResultLinkView[] {
  const links = createBlobDownloadLinks(dest);
  rawLinks = links;
  return links.map((l) => ({
    fileName: l.fileName, role: l.role, bytes: l.bytes,
    trigger: () => { triggerDownloadLink(l); toast('ok', t('csv.successDownload', { name: l.fileName }), 2400); }
  }));
}

function cleanupNote(result: CsvExportResult): string | undefined {
  const c = result.cleanup;
  if (!c) return undefined;
  const parts: string[] = [];
  if (c.removed && c.removed.length > 0) parts.push(t('csv.cleanupDone') + ' (' + c.removed.join(', ') + ')');
  if (c.failed && c.failed.length > 0) parts.push(t('csv.cleanupPartial', { names: c.failed.map((f) => f.name).join(', ') }));
  else if (parts.length === 0) parts.push(t('csv.cleanupNone'));
  return parts.join(' · ');
}

function failureResult(result: CsvExportResult, delivery: Delivery): ExportResultView {
  if (result.cancelled || result.code === 'cancelled') {
    return {
      kind: 'cancelled', title: t('error.cancelled'), message: t('csv.noFilesCreated') + ' ' + t('csv.recordsNotPublished'),
      cleanup: cleanupNote(result), links: []
    };
  }
  let prefix = t('csv.failed', { reason: result.message || result.code });
  if (result.code === 'permission_denied') prefix = t('csv.permissionDenied');
  else if (result.code === 'quota_exceeded' || result.code === 'disk_full' || result.code === 'quota') prefix = t('csv.quotaError', { reason: result.message || result.code });
  else if (result.code === 'picker_unavailable') prefix = t('csv.fsUnsupported');
  else if (result.code === 'multiple_volumes_required') prefix = t('csv.exportDir') + ' · ' + t('csv.fsNote');
  if (delivery === 'download' && result.code === 'download_failed') prefix = t('csv.failed', { reason: result.message });
  return {
    kind: 'failed', title: t('error.title'), message: prefix,
    detail: (result.outputs && result.outputs.length > 0 ? t('csv.filesCreated', { n: result.outputs.length }) : t('csv.noFilesCreated')) + (result.message && !prefix.includes(result.message) ? ' · ' + result.message : ''),
    cleanup: cleanupNote(result), links: []
  };
}

async function runExport(destination: CsvDestination, prep: PreparedAction, delivery: Delivery): Promise<{ result: CsvExportResult | null; blobDest: BlobDestination | null }> {
  const src = source.value;
  if (!src) return { result: null, blobDest: null };
  cleanupLinks();
  lastResult.value = null;
  exportBusy.value = true;
  lastAction.value = delivery;
  beginExportTask();
  updateExportTask({ phase: 'planning', message: t('csv.progressPreparing') });
  const token = new ExportCancelToken();
  activeToken = token;
  setExportCancelHandler(() => { token.cancel('user'); });
  let blobDest: BlobDestination | null = null;
  try {
    if (delivery === 'download') {
      blobDest = createBlobDestination();
      activeBlobDest = blobDest;
      destination = blobDest;
    }
    const result = await runCsvExport({
      source: src,
      selection: prep.selection,
      name: prep.baseName,
      destination,
      plan: prep.plan,
      estimate: prep.estimate,
      cancelToken: token,
      progressEvery: 8,
      yieldEvery: 1024,
      hash: true,
      onProgress: (p: CsvExportProgress) => {
        updateExportTask({
          phase: p.phase, framesDone: p.framesDone, framesTotal: p.framesTotal,
          dataRowsDone: p.dataRowsDone, dataRowsTotal: p.dataRowsTotal,
          bytesWritten: p.bytesWritten, bytesEstimated: p.bytesEstimated,
          volumesDone: p.volumesDone, currentVolume: p.currentVolume,
          volumesEstimate: p.volumesEstimate, currentFile: p.currentFile,
          elapsedMs: p.elapsedMs, message: p.message
        });
      }
    });
    finishExportTask({ ok: result.ok, status: result.status, code: result.code, cancelled: result.cancelled, error: result.ok ? undefined : result.message, perf: result.perf ?? null });
    return { result, blobDest };
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    finishExportTask({ ok: false, code: 'exception', error: msg });
    lastResult.value = { kind: 'failed', title: t('error.title'), message: t('csv.failed', { reason: msg }), links: [] };
    return { result: null, blobDest };
  } finally {
    exportBusy.value = false;
    lastAction.value = null;
    setExportCancelHandler(null);
    activeToken = null;
    setTimeout(() => { if (!exportTask.active) { exportTask.message = ''; } }, 300);
  }
}

async function handleDownloadExport(): Promise<void> {
  if (exportBusy.value) return;
  const prep = prepareForAction('download');
  if (!prep) return;
  const { result, blobDest } = await runExport(createBlobDestination(), prep, 'download');
  if (result && blobDest) {
    if (result.ok && result.status === 'download-ready') {
      const links = makeLinks(blobDest);
      const csvLinks = links.filter((l) => l.role === 'csv');
      let autoTriggered: string | undefined;
      if (csvLinks.length === 1) {
        // One real CSV: trigger exactly one browser download; additional manifest/metadata links remain clickable.
        // 单文件自动发起一次真实下载；其余清单保持可点击，不自动连续下载多卷。
        csvLinks[0]!.trigger();
        autoTriggered = csvLinks[0]!.fileName;
      }
      lastResult.value = {
        kind: 'download',
        title: autoTriggered ? t('csv.successDownload', { name: autoTriggered }) : t('csv.successPartsReady'),
        message: autoTriggered
          ? t('csv.downloadNotSaved') + ' ' + t('csv.downloadReminder')
          : t('csv.successPartsReady') + ' · ' + t('csv.filesCreated', { n: links.length }),
        detail: t('csv.successPartsReady') === t('csv.failed', { reason: '' }) ? '' : undefined,
        links
      };
      if (autoTriggered) toast('ok', t('csv.successDownload', { name: autoTriggered }), 4200);
      else toast('ok', t('csv.successPartsReady'), 4200);
      log('info', 'CSV 下载就绪: ' + links.map((l) => l.fileName).join(', ') + ' · ' + result.frames + ' 帧 · ' + result.data_rows + ' 行 · ' + formatBytes(result.bytes_written));
    } else {
      lastResult.value = failureResult(result, 'download');
      log('error', 'CSV export failed: ' + (result.code || result.message));
    }
  }
}

async function handleFsExport(): Promise<void> {
  if (exportBusy.value) return;
  if (!fsSupported.value) {
    lastResult.value = { kind: 'failed', title: t('error.title'), message: t('csv.fsUnsupported'), links: [] };
    return;
  }
  // Build plan and pick the destination directly within the user click; never fallback after cancel.
  // 在用户点击中直接选择位置；取消选择后绝不偷偷转为浏览器下载。
  const prep = prepareForAction('fs');
  if (!prep) return;
  let destination: CsvDestination | null = null;
  try {
    if (prep.needDirectory) {
      destination = await pickCsvDirectoryDestination({ directoryName: prep.baseName });
    } else {
      destination = await pickCsvFileDestination({ suggestedName: prep.fullName });
    }
  } catch (error) {
    const msg = error instanceof Error ? error.message : String(error);
    const name = (error as { name?: string } | null)?.name ?? '';
    lastResult.value = {
      kind: 'failed', title: t('error.title'),
      message: name === 'SecurityError' || name === 'NotAllowedError' || /permission/i.test(msg) ? t('csv.permissionDenied') : t('csv.failed', { reason: msg }),
      links: []
    };
    log('error', 'CSV save picker failed: ' + msg);
    return;
  }
  if (!destination) {
    lastResult.value = { kind: 'cancelled', title: t('common.cancel'), message: t('csv.cancelSelection'), links: [] };
    log('info', t('csv.cancelSelection'));
    return;
  }
  const { result } = await runExport(destination, prep, 'fs');
  if (!result) return;
  if (result.ok && result.status === 'saved') {
    const csvOutputs = (result.outputs || []).filter((o) => o.role === 'csv');
    const manifestOutputs = (result.outputs || []).filter((o) => o.role === 'manifest' || o.role === 'metadata');
    const names = csvOutputs.map((o) => o.fileName);
    const message = names.length === 1
      ? t('csv.successSaved', { name: names[0] ?? '' })
      : t('csv.successFiles', { n: csvOutputs.length, name: names[0] ?? prep.fullName });
    lastResult.value = {
      kind: 'saved',
      title: message,
      message: t('csv.savedHint') + ' ' + t('csv.downloadNotSaved').split('；')[0],
      detail: t('csv.filesCreated', { n: (result.outputs || []).length }) + (manifestOutputs.length ? ' · ' + t('csv.metadataIncluded') : '') + ' · ' + result.frames + ' ' + t('common.frames') + ' · ' + result.data_rows + ' ' + t('csv.rows'),
      links: []
    };
    toast('ok', message, 4200);
    log('info', 'CSV 已保存: ' + names.join(', ') + ' · ' + result.frames + ' 帧 · ' + result.data_rows + ' 行 · ' + formatBytes(result.bytes_written));
  } else {
    lastResult.value = failureResult(result, 'fs');
    log('error', 'CSV save failed: ' + (result.code || result.message));
  }
}

function cancelExport(): void {
  if (activeToken) activeToken.cancel('user');
}

watch(
  () => [options.content, options.layout, options.coordSpace, options.rangeMode, options.startFrame, options.endFrame, options.lastSeconds, options.extraction, options.everyN, options.measures.ohm, options.measures.pressure, options.measures.code, options.measures.quality, options.includeUnwrapped, options.try10, options.volumeMode, selectedPoints.value, destMode.value, mode.value],
  scheduleRecalc,
  { deep: true }
);
watch(
  () => csvRequest.seq,
  () => { void initFromRequest(); }
);
watch(
  () => options.content,
  (c) => {
    if (c === 'temperature') options.layout = 'wide';
    if (c === 'points' && selectedPoints.value.length === 0) selectAllPoints();
    if (c !== 'points') { pickError.value = ''; }
  }
);
watch(
  () => options.coordSpace,
  () => { selectedPoints.value = []; pickError.value = ''; if (options.content === 'points') selectAllPoints(); }
);
watch(
  () => options.try10,
  (v) => { if (v) { options.rangeMode = 'all'; options.extraction = 'none'; } }
);

onMounted(async () => {
  fsSupported.value = fileSystemAccessSupported() && typeof (window as unknown as { showSaveFilePicker?: unknown }).showSaveFilePicker === 'function';
  destMode.value = fsSupported.value ? 'fs' : 'download';
  await initFromRequest();
});
onBeforeUnmount(() => {
  cleanupLinks();
  if (activeToken) activeToken.cancel('leave');
  if (recalcTimer !== null) clearTimeout(recalcTimer);
});
</script>

<style scoped>
.csv-inner { max-width: 1220px; }
.csv-layout { display: grid; grid-template-columns: minmax(0, 1.06fr) minmax(0, 0.94fr); gap: 13px; align-items: start; }
.csv-card { padding: 13px 14px; }
.csv-form { gap: 10px 12px; }
.source-card { margin-bottom: 12px; }
.source-meta { line-height: 1.55; margin-top: 5px; }
.segmented, .dest-toggle { display: inline-flex; padding: 2px; border-radius: var(--radius); background: var(--panel-soft); border: 1px solid var(--border-soft); gap: 2px; flex-wrap: wrap; }
.seg-btn {
  display: inline-flex; align-items: center; gap: 5px; border: none; background: transparent; color: var(--weak);
  padding: 4px 9px; border-radius: var(--radius-sm); font-size: var(--fs-xs); font-weight: 560; min-height: 25px; white-space: nowrap;
}
.seg-btn:hover:not(:disabled) { color: var(--text); background: var(--hover-bg); }
.seg-btn.active { background: var(--panel); color: var(--accent); box-shadow: var(--shadow-panel); }
.seg-btn:disabled { opacity: 0.5; }
.compact-callout { padding: 6px 8px; font-size: var(--fs-xs); }
.point-pick-row { margin-top: 2px; }
.point-pick-input { flex: 1 1 120px; min-width: 90px; }
.point-grid-wrap { max-height: 170px; overflow: auto; border: 1px solid var(--border-soft); border-radius: var(--radius); padding: 5px; background: var(--panel-soft); }
.point-grid { display: grid; gap: 2px; }
.point-cell {
  border: 1px solid var(--border-soft); border-radius: 3px; background: var(--panel); color: var(--weak);
  min-height: 21px; padding: 1px 2px; font-size: 9px; line-height: 1.2; font-variant-numeric: tabular-nums;
}
.point-cell:hover { border-color: var(--accent); color: var(--text); }
.point-cell.selected { background: var(--accent); color: var(--on-accent); border-color: var(--accent); font-weight: 650; }
.point-cell.tiny { min-height: 14px; padding: 0; }
.field-checks { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 7px 10px; }
.export-card .hint { line-height: 1.5; }
.summary-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px 10px; }
.summary-grid > div { display: flex; flex-direction: column; gap: 1px; min-width: 0; }
.summary-grid strong { font-size: var(--fs-lg); font-weight: 650; font-variant-numeric: tabular-nums; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.summary-line { margin-top: 8px; line-height: 1.55; }
.preview-scroll { max-height: 180px; overflow: auto; border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); }
.preview-pre { margin: 0; padding: 8px 9px; font-size: 10.5px; line-height: 1.5; white-space: pre; color: var(--text); }
.export-actions { display: flex; flex-direction: column; gap: 7px; }
.export-actions .btn { justify-content: center; }
.export-notes { display: flex; flex-direction: column; gap: 3px; line-height: 1.5; }
.export-notes > div { display: flex; gap: 4px; align-items: flex-start; }
.export-result { margin-top: 11px; padding: 10px 11px; border-radius: var(--radius); border: 1px solid var(--border); line-height: 1.5; }
.export-result.saved { background: var(--ok-bg); border-color: color-mix(in srgb, var(--ok) 36%, var(--border)); }
.export-result.download { background: var(--panel-tint); border-color: color-mix(in srgb, var(--accent) 34%, var(--border)); }
.export-result.cancelled { background: var(--panel-soft); }
.export-result.failed { background: var(--danger-bg); border-color: color-mix(in srgb, var(--error) 36%, var(--border)); }
.result-head strong { display: block; font-size: var(--fs-md); }
.result-links { display: flex; flex-direction: column; gap: 5px; }
.result-link { justify-content: flex-start; gap: 7px; text-align: left; }
.result-link .ellipsis { flex: 1; min-width: 0; }
.result-link .muted { flex: 0 0 auto; }
@media (max-width: 980px) {
  .csv-layout { grid-template-columns: 1fr; }
  .summary-col { order: -1; }
}
@media (max-width: 620px) {
  .form-grid { grid-template-columns: 1fr; }
  .summary-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .field-checks { grid-template-columns: 1fr; }
  .source-card .section-head { align-items: flex-start; flex-direction: column; }
}
</style>
