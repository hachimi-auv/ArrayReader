<template>
  <div class="page-scroll sensors-page" data-testid="sensors-page">
    <div class="page-inner sensors-inner">
      <div class="page-header">
        <div>
          <h1>{{ t('sensors.title') }}</h1>
          <p class="lead">{{ t('sensors.subtitle') }}</p>
        </div>
        <div class="row gap-6 wrap">
          <button type="button" class="btn small" data-testid="library-sensor-import" @click="importSensorFromFile">
            <AppIcon name="upload" :size="14" /> {{ t('sensors.import') }}
          </button>
          <button type="button" class="btn small" data-testid="library-sensor-new" @click="openEditorNew">
            <AppIcon name="plus" :size="14" /> {{ t('sensors.new') }}
          </button>
          <button type="button" class="btn small" data-testid="library-sensor-export" :disabled="!selected" @click="doExport">
            <AppIcon name="download" :size="14" /> {{ t('sensors.export') }}
          </button>
        </div>
      </div>

      <div class="sensor-layout">
        <aside class="panel sensor-list" :aria-label="t('sensors.library')">
          <div class="list-search">
            <AppIcon name="search" :size="14" />
            <input v-model="query" class="input small" :placeholder="t('sensors.searchPlaceholder')" :aria-label="t('common.search')" data-testid="sensor-search" />
          </div>
          <div class="list-scroll">
            <div v-for="group in groups" :key="group.id" class="list-group">
              <div class="group-head">
                <span>{{ group.label }}</span>
                <span class="badge">{{ group.items.length }}</span>
              </div>
              <button
                v-for="s in group.items"
                :key="s.id"
                type="button"
                class="sensor-item"
                :class="{ active: selectedId === s.id }"
                :data-testid="'sensor-item-' + s.id"
                :title="s.device.name"
                @click="selectedId = s.id"
              >
                <span class="item-icon"><AppIcon name="sensors" :size="16" /></span>
                <span class="item-main">
                  <strong class="ellipsis">{{ s.device.name }}</strong>
                  <span class="muted xs ellipsis">{{ dimsLabel(s) }} · {{ s.device.revisions.length }} {{ t('sensors.revision') }} · {{ s.device.combos.length }} {{ t('sensors.combos') }}</span>
                </span>
                <span v-if="s.device.short_code" class="badge mono">{{ s.device.short_code }}</span>
              </button>
              <div v-if="group.items.length === 0" class="muted xs empty-line">{{ t('common.none') }}</div>
            </div>
            <div v-if="query && !filteredBuiltins.length && !filteredLocals.length" class="empty-state compact">
              <AppIcon name="search" :size="22" />
              <span class="muted small">{{ t('common.none') }}</span>
            </div>
          </div>
          <div class="list-foot muted xs">{{ t('sensors.builtinNotice') }}</div>
        </aside>

        <section class="panel sensor-detail" data-testid="sensor-detail">
          <template v-if="selected">
            <header class="detail-head">
              <div class="detail-title">
                <div class="row gap-6 wrap">
                  <h2 class="ellipsis" :title="selected.device.name">{{ selected.device.name }}</h2>
                  <span class="badge" :class="selected.builtin ? 'sim' : 'ok'">{{ selected.builtin ? t('sensors.builtin') : t('sensors.local') }}</span>
                  <span v-if="selected.device.short_code" class="badge mono">{{ selected.device.short_code }}</span>
                  <span v-if="selected.builtin" class="badge warn"><AppIcon name="lock" :size="11" /> {{ t('sensors.readonly') }}</span>
                </div>
                <div class="muted xs detail-sub">
                  {{ dimsLabel(selected) }} · {{ t('sensors.profileVersion') }} {{ selected.device.profile_version }} · {{ selected.device.device_id }}
                </div>
              </div>
              <div class="detail-actions">
                <button type="button" class="btn small" data-testid="sensor-duplicate" @click="doDuplicate">
                  <AppIcon name="copy" :size="13" /> {{ t('sensors.duplicate') }}
                </button>
                <button type="button" class="btn small" data-testid="sensor-edit" :disabled="selected.builtin" :title="selected.builtin ? t('sensors.builtinNotice') : t('sensors.edit')" @click="openEditorEdit">
                  <AppIcon name="edit" :size="13" /> {{ t('sensors.edit') }}
                </button>
                <button type="button" class="btn small danger" data-testid="sensor-delete" :disabled="selected.builtin" :title="selected.builtin ? t('sensors.builtinNotice') : t('sensors.delete')" @click="deleteOpen = true">
                  <AppIcon name="trash" :size="13" /> {{ t('sensors.delete') }}
                </button>
              </div>
            </header>

            <div class="detail-tabs no-select" role="tablist">
              <button type="button" role="tab" class="detail-tab" :class="{ active: activeTab === 'overview' }" :aria-selected="activeTab === 'overview'" data-testid="sensor-tab-overview" @click="activeTab = 'overview'">{{ t('sensors.detailTabOverview') }}</button>
              <button type="button" role="tab" class="detail-tab" :class="{ active: activeTab === 'revisions' }" :aria-selected="activeTab === 'revisions'" data-testid="sensor-tab-revisions" @click="activeTab = 'revisions'">{{ t('sensors.detailTabRevisions') }} <span class="badge">{{ selected.device.revisions.length }}</span></button>
              <button type="button" role="tab" class="detail-tab" :class="{ active: activeTab === 'combos' }" :aria-selected="activeTab === 'combos'" data-testid="sensor-tab-combos" @click="activeTab = 'combos'">{{ t('sensors.detailTabCombos') }} <span class="badge">{{ selected.device.combos.length }}</span></button>
            </div>

            <!-- Overview -->
            <div v-if="activeTab === 'overview'" class="detail-body" data-testid="sensor-overview">
              <div class="info-grid">
                <div class="info-item"><span class="muted xs">{{ t('sensors.model') }}</span><strong>{{ selected.device.model || '—' }}</strong></div>
                <div class="info-item"><span class="muted xs">{{ t('sensors.batch') }}</span><strong>{{ selected.device.batch || '—' }}</strong></div>
                <div class="info-item"><span class="muted xs">{{ t('sensors.editorSerial') }}</span><strong class="mono">{{ selected.device.serial || '—' }}</strong></div>
                <div class="info-item"><span class="muted xs">{{ t('sensors.shortCode') }}</span><strong class="mono">{{ selected.device.short_code || '—' }}</strong></div>
                <div class="info-item"><span class="muted xs">{{ t('sensors.profileVersion') }}</span><strong>{{ selected.device.profile_version }}</strong></div>
                <div class="info-item"><span class="muted xs">{{ t('common.rows') }} × {{ t('common.cols') }}</span><strong>{{ dimsLabel(selected) }}</strong></div>
                <div class="info-item"><span class="muted xs">{{ t('sensors.adapter') }}</span><strong>{{ selected.device.adapter || t('sensors.noAdapter') }}</strong></div>
                <div class="info-item"><span class="muted xs">{{ t('sensors.createdAt') }}</span><strong class="mono xs">{{ selected.device.created_utc || '—' }}</strong></div>
                <div class="info-item"><span class="muted xs">{{ t('sensors.updatedAt') }}</span><strong class="mono xs">{{ selected.device.updated_utc || '—' }}</strong></div>
                <div class="info-item"><span class="muted xs">{{ t('sensors.deviceId') }}</span><strong class="mono xs break">{{ selected.device.device_id }}</strong></div>
              </div>
              <div v-if="selected.device.notes" class="notes-box">{{ selected.device.notes }}</div>

              <div class="apply-box">
                <div class="section-title"><AppIcon name="link" :size="14" /> {{ t('sensors.applyTitle') }}</div>
                <div class="apply-row">
                  <label class="apply-target">
                    <span class="muted xs">{{ t('wiring.targetBoard') }}</span>
                    <select v-model="applyBoardId" class="select small" :disabled="eligibleBoards.length === 0" :aria-label="t('wiring.targetBoard')" data-testid="sensor-apply-board">
                      <option v-if="eligibleBoards.length === 0" value="">{{ t('sensors.noBoard') }}</option>
                      <option v-for="b in eligibleBoards" :key="b.id" :value="b.id">{{ b.label }}{{ b.state === 'acquiring' || b.state === 'single' ? ' · ' + t('sidebar.recording') : '' }}</option>
                    </select>
                  </label>
                  <button type="button" class="btn small primary" data-testid="sensor-apply" :disabled="!targetBoard" @click="applyNow">
                    <AppIcon name="check" :size="13" /> {{ applyComboFirst ? t('sensors.applyComboFirst') : t('sensors.apply') }}
                  </button>
                  <button v-if="targetBoard && selected && hasMultipleCompatibleCombos(targetBoard.id, selected.id)" type="button" class="btn small" data-testid="sensor-change-combo" @click="openComboChooser(targetBoard.id, selected.id)">
                    <AppIcon name="wiring" :size="13" /> {{ t('sensors.changeCombo') }}
                  </button>
                  <button v-if="targetBoard && targetBoard.binding" type="button" class="btn small" @click="openPage('wiring')">
                    <AppIcon name="wiring" :size="13" /> {{ t('wiring.title') }}
                  </button>
                </div>
                <div v-if="eligibleBoards.length === 0" class="muted small mt-4">{{ t('sensors.applyNoBoard') }}</div>
                <div v-else-if="applyMultiCombo" class="callout info small mt-8" data-testid="sensor-apply-combo-hint"><AppIcon name="info" :size="14" /><span class="grow">{{ t('sensors.multiComboHint') }}</span></div>
                <div v-else-if="applyNeedsSetup" class="callout info small mt-8" data-testid="sensor-apply-setup-hint"><AppIcon name="info" :size="14" /><span class="grow">{{ t('sensors.needsWiringSetupHint') }}</span></div>
                <div v-else-if="applyPending" class="callout warn small mt-8" data-testid="sensor-apply-pending"><AppIcon name="warning" :size="14" /><span class="grow">{{ t('sensors.applyWhileAcquiring') }}</span></div>
                <div v-if="applyBlockedHint" class="callout danger small mt-8" data-testid="sensor-apply-blocked-hint"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ applyBlockedHint }}</span></div>
                <div v-else-if="applyReviewHint" class="callout warn small mt-8" data-testid="sensor-apply-review-hint"><AppIcon name="warning" :size="14" /><span class="grow">{{ applyReviewHint }}</span></div>
                <div v-if="applyError" class="callout danger small mt-8" data-testid="sensor-apply-error"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ applyError }}</span></div>
                <div class="bound-line small">
                  <span class="muted">{{ t('sensors.usedBy') }}:</span>
                  <template v-if="boundBoards.length">
                    <span v-for="b in boundBoards" :key="b.id" class="badge">{{ b.label }}</span>
                  </template>
                  <span v-else class="muted">{{ t('sensors.unbound') }}</span>
                </div>
                <div class="muted xs mt-8">{{ t('sensors.applyBody', { name: selected.device.name, rev: defaultRevisionLabel, combo: defaultComboLabel, board: targetBoard ? targetBoard.label : '—' }) }}</div>
              </div>

              <div class="two-col">
                <div class="sub-card">
                  <div class="section-title">{{ t('sensors.lineResistance') }}</div>
                  <template v-if="selected.device.line_resistances">
                    <div class="muted xs mb-4">{{ selected.device.line_resistances.method || t('common.notSet') }} · {{ selected.device.line_resistances.terminals || t('common.notSet') }} · {{ t('sensors.lineResistanceCount', { n: selected.device.line_resistances.rows.length + selected.device.line_resistances.cols.length }) }}</div>
                    <div class="map-line"><span class="muted xs">{{ t('sensors.lineRows') }}</span><span class="mono xs break">{{ lineText(selected.device.line_resistances.rows) }}</span></div>
                    <div class="map-line"><span class="muted xs">{{ t('sensors.lineCols') }}</span><span class="mono xs break">{{ lineText(selected.device.line_resistances.cols) }}</span></div>
                    <div class="muted xs mt-8">{{ t('sensors.tempCompNone') }}</div>
                  </template>
                  <div v-else class="muted small">{{ t('sensors.noLine') }}</div>
                </div>
                <div class="sub-card">
                  <div class="section-title">{{ t('sensors.zeroLoad') }}</div>
                  <template v-if="selected.device.zero_load">
                    <div class="small">{{ t('sensors.zeroLoadSummary', { state: selected.device.zero_load.state, n: selected.device.zero_load.versions.length }) }}</div>
                    <div v-for="v in selected.device.zero_load.versions" :key="v.version_id" class="zero-row xs">
                      <span class="mono">{{ v.version_id }}</span>
                      <span class="badge">{{ v.label || v.version_id }}</span>
                      <span class="muted">{{ v.baseline.length }} {{ t('common.points') }} · auto_subtract = false</span>
                    </div>
                  </template>
                  <div v-else class="muted small">{{ t('sensors.zeroLoadNone') }}</div>
                </div>
              </div>
            </div>

            <!-- Revisions -->
            <div v-else-if="activeTab === 'revisions'" class="detail-body" data-testid="sensor-revisions">
              <div v-if="!selected.device.revisions.length" class="callout info small"><AppIcon name="info" :size="15" /><span class="grow">{{ t('sensors.noCurve') }}</span></div>
              <template v-else>
                <div class="rev-list no-select">
                  <button
                    v-for="rev in selected.device.revisions"
                    :key="rev.revision_id"
                    type="button"
                    class="rev-btn"
                    :class="{ active: selectedRevisionId === rev.revision_id }"
                    :data-testid="'sensor-rev-' + rev.revision_id"
                    @click="selectedRevisionId = rev.revision_id"
                  >
                    <strong>{{ rev.label || rev.display_version }}</strong>
                    <span class="badge">{{ rev.method }}</span>
                    <span class="muted xs">{{ t('sensors.pointCount', { n: rev.points.length }) }}</span>
                  </button>
                </div>
                <template v-if="selectedRevision">
                  <div class="info-grid compact">
                    <div class="info-item"><span class="muted xs">{{ t('sensors.revision') }}</span><strong class="mono xs break">{{ selectedRevision.revision_id }}</strong></div>
                    <div class="info-item"><span class="muted xs">{{ t('sensors.method') }}</span><strong>{{ selectedRevision.method }}</strong></div>
                    <div class="info-item"><span class="muted xs">{{ t('sensors.direction') }}</span><strong>{{ selectedRevision.direction_code }} ({{ selectedRevision.direction_raw }})</strong></div>
                    <div class="info-item"><span class="muted xs">{{ t('sensors.inputUnits') }}</span><strong>{{ selectedRevision.input_unit_r }} / {{ selectedRevision.input_unit_p }}</strong></div>
                    <div class="info-item"><span class="muted xs">{{ t('sensors.usable') }}</span><strong class="xs">{{ usableText(selectedRevision) }}</strong></div>
                    <div class="info-item"><span class="muted xs">{{ t('sensors.createdAt') }}</span><strong class="mono xs">{{ selectedRevision.created_utc || '—' }}</strong></div>
                    <div class="info-item span-2"><span class="muted xs">{{ t('sensors.digest') }}</span><strong class="mono xs break">{{ selectedRevision.data_digest }}</strong></div>
                    <div v-if="selectedRevision.notes" class="info-item span-2"><span class="muted xs">{{ t('common.more') }}</span><strong class="xs">{{ selectedRevision.notes }}</strong></div>
                  </div>
                  <div class="section-title mt-12">{{ t('sensors.pointsPreview', { n: selectedRevision.points.length }) }}</div>
                  <div class="table-wrap points-wrap">
                    <table class="data points-table">
                      <thead><tr><th class="num">#</th><th class="num">{{ t('sensors.pointsTable') }}</th></tr></thead>
                      <tbody>
                        <tr v-for="(pt, i) in previewPoints" :key="i">
                          <td class="num mono muted">{{ i + 1 }}</td>
                          <td class="num mono">{{ pt[0] }} Ω , {{ pt[1] }} kPa</td>
                        </tr>
                      </tbody>
                    </table>
                  </div>
                  <div v-if="previewTruncated" class="muted xs mt-4">{{ t('sensors.showingPoints', { n: previewLimit, total: selectedRevision.points.length }) }}</div>
                </template>
              </template>
            </div>

            <!-- Combos -->
            <div v-else class="detail-body" data-testid="sensor-combos">
              <div v-if="targetBoard && targetCtx" class="callout info small mb-8" data-testid="sensor-compat-summary">
                <AppIcon name="info" :size="14" /><span class="grow">{{ t('sensors.compatSummary') }} · {{ targetBoard.label }} ({{ targetCtx.model }} · {{ targetCtx.modelLabel }})<template v-if="compatCounts">{{ ' · ' + compatCounts }}</template></span>
              </div>
              <div v-if="!comboViews.length" class="callout info small"><AppIcon name="info" :size="15" /><span class="grow">{{ t('sensors.noAdapter') }}</span></div>
              <div v-for="cv in comboViews" :key="cv.combo.combo_id" class="combo-card">
                <div class="combo-head">
                  <strong>{{ cv.combo.name || cv.combo.combo_id }}</strong>
                  <span v-if="cv.isDefault" class="badge ok">{{ t('sensors.defaultCombo') }}</span>
                  <span class="badge">{{ cv.combo.curve_basis }}</span>
                </div>
                <div class="info-grid compact">
                  <div class="info-item"><span class="muted xs">{{ t('sensors.comboId') }}</span><strong class="mono xs break">{{ cv.combo.combo_id }}</strong></div>
                  <div class="info-item"><span class="muted xs">{{ t('sensors.comboRevision') }}</span><strong class="mono xs break">{{ cv.combo.revision_id }}</strong></div>
                  <div class="info-item"><span class="muted xs">{{ t('sensors.wiringPreset') }}</span><strong class="xs">{{ cv.combo.wiring.name || '—' }}</strong><span class="muted xs mono">{{ cv.combo.wiring.preset_id || '—' }} · {{ cv.combo.wiring.source }}</span></div>
                  <div class="info-item"><span class="muted xs">{{ t('sensors.confirmed') }}</span><strong class="xs">{{ cv.combo.wiring.confirmed ? t('sensors.confirmed') : t('sensors.unconfirmed') }} · {{ cv.combo.wiring.coordinate_system }}</strong></div>
                  <div class="info-item"><span class="muted xs">{{ t('sensors.comboAdapter') }}</span><strong class="xs">{{ cv.combo.adapter || cv.combo.wiring.adapter || t('sensors.noAdapter') }}</strong></div>
                  <div class="info-item"><span class="muted xs">{{ t('sensors.pathSeries') }}</span><strong class="xs">{{ cv.combo.path.status }}{{ cv.combo.path.equivalent_series_ohm !== null ? ' · ' + cv.combo.path.equivalent_series_ohm + ' Ω' : '' }}</strong></div>
                  <div class="info-item"><span class="muted xs">{{ t('sensors.compensation') }}</span><strong class="xs">{{ cv.combo.compensation.enabled ? cv.combo.compensation.model_id : t('common.none') }}</strong></div>
                  <div v-if="cv.combo.note" class="info-item"><span class="muted xs">{{ t('sensors.comboNote') }}</span><strong class="xs">{{ cv.combo.note }}</strong></div>
                </div>
                <div v-if="compatFor(cv.combo)" class="compat-card-line xs" :class="compatFor(cv.combo)!.blocked ? 'err-text' : (compatFor(cv.combo)!.level === 'review' ? 'compat-review-text' : 'muted')" :data-testid="'sensor-compat-' + cv.combo.combo_id">
                  <div class="row gap-6 wrap">
                    <span class="badge" :class="compatFor(cv.combo)!.blocked ? 'danger' : (compatFor(cv.combo)!.level === 'review' ? 'warn' : 'ok')">{{ compatLevelText(compatFor(cv.combo)!) }}</span>
                    <span>{{ t('sensors.compatCardLine', { models: compatFor(cv.combo)!.declaredBoardModels.length ? compatFor(cv.combo)!.declaredBoardModels.join(', ') : t('compat.unrestricted'), current: compatFor(cv.combo)!.currentBoardModel, disposition: compatLevelText(compatFor(cv.combo)!) }) }}</span>
                  </div>
                  <div v-if="compatFor(cv.combo)!.issues.length" class="compat-issues-xs">{{ compatFor(cv.combo)!.issues.map((i) => compatIssueText(i)).join('；') }}</div>
                </div>
                <div v-if="cv.mapping" class="mapping-box">
                  <div class="muted xs mb-4">{{ t('wiring.boardLabel', { board: cv.combo.wiring.name || t('common.unknown'), rows: cv.mapping.boardRows, cols: cv.mapping.boardCols }) }} → {{ t('wiring.sensorLabel', { name: selected.device.name, rows: cv.mapping.sensorRows, cols: cv.mapping.sensorCols }) }}</div>
                  <div class="map-line"><span class="muted xs">{{ t('sensors.mappingRows') }} (R1…R{{ cv.mapping.boardRows }})</span><span class="mono xs break">{{ fmtMap(cv.mapping.rows) }}</span></div>
                  <div class="map-line"><span class="muted xs">{{ t('sensors.mappingCols') }} (C1…C{{ cv.mapping.boardCols }})</span><span class="mono xs break">{{ fmtMap(cv.mapping.cols) }}</span></div>
                </div>
                <div v-else class="muted xs mt-8">{{ t('sensors.noAdapter') }}</div>
              </div>
            </div>
          </template>
          <div v-else class="detail-empty">
            <AppIcon name="sensors" :size="30" />
            <span class="muted">{{ t('sensors.empty') }}</span>
          </div>
        </section>
      </div>

      <div class="callout info small mt-16"><AppIcon name="lock" :size="14" /><span class="grow">{{ t('sensors.exportNote') }}</span></div>
    </div>

    <!-- Editor modal -->
    <BaseModal :open="editorOpen" :title="editorMode === 'edit' ? t('sensors.editorEditTitle') : t('sensors.editorTitle')" size="wide" testid="sensor-editor" @close="editorOpen = false">
      <div class="form-grid">
        <label class="field">
          <span>{{ t('sensors.editorName') }} *</span>
          <input v-model="editor.name" class="input" data-testid="sensor-editor-name" autocomplete="off" />
        </label>
        <label class="field">
          <span>{{ t('sensors.editorShortCode') }}</span>
          <input v-model="editor.shortCode" class="input mono" placeholder="S06" data-testid="sensor-editor-shortcode" autocomplete="off" />
        </label>
        <label class="field">
          <span>{{ t('sensors.editorModel') }}</span>
          <input v-model="editor.model" class="input" data-testid="sensor-editor-model" autocomplete="off" />
        </label>
        <label class="field">
          <span>{{ t('sensors.editorBatch') }}</span>
          <input v-model="editor.batch" class="input" data-testid="sensor-editor-batch" autocomplete="off" />
        </label>
        <label class="field">
          <span>{{ t('sensors.editorSerial') }}</span>
          <input v-model="editor.serial" class="input" data-testid="sensor-editor-serial" autocomplete="off" />
        </label>
        <div class="field">
          <span>{{ t('common.rows') }} × {{ t('common.cols') }}</span>
          <div class="row gap-6">
            <input v-model.number="editor.rows" type="number" min="1" max="1000" class="input" :aria-label="t('common.rows')" data-testid="sensor-editor-rows" />
            <span class="muted">×</span>
            <input v-model.number="editor.cols" type="number" min="1" max="1000" class="input" :aria-label="t('common.cols')" data-testid="sensor-editor-cols" />
          </div>
        </div>
        <label class="field full">
          <span>{{ t('sensors.editorNotes') }}</span>
          <input v-model="editor.notes" class="input" data-testid="sensor-editor-notes" autocomplete="off" />
        </label>
      </div>
      <div v-if="editorMode === 'edit'" class="callout info small mt-12"><AppIcon name="info" :size="14" /><span class="grow">{{ t('sensors.editorExistingNotice') }}</span></div>
      <div class="curve-editor">
        <div class="row between gap-8 wrap">
          <strong>{{ t('sensors.editorCurve') }}</strong>
          <span class="muted xs">{{ t('sensors.editorCurveHint') }}</span>
        </div>
        <div class="row gap-10 wrap mt-8">
          <label class="inline-field">
            <span class="muted xs">{{ t('sensors.curveBasis') }}</span>
            <select v-model="editor.method" class="select small" data-testid="sensor-editor-method">
              <option value="linear">linear</option>
              <option value="pchip">pchip</option>
            </select>
          </label>
          <label class="inline-field">
            <span class="muted xs">{{ t('sensors.editorRevId') }}</span>
            <input v-model="editor.revisionId" class="input small mono" placeholder="rev-1" data-testid="sensor-editor-revid" autocomplete="off" />
          </label>
          <label v-if="editorMode === 'edit'" class="check">
            <input v-model="editor.createNewRevision" type="checkbox" data-testid="sensor-editor-newrev" />
            <span>{{ t('sensors.editorRevId') }} +</span>
          </label>
        </div>
        <textarea
          v-model="editor.pointsText"
          class="textarea mono points-input"
          rows="6"
          spellcheck="false"
          :placeholder="'2000, 1000\n10000, 500\n100000, 50'"
          data-testid="sensor-editor-points"
        ></textarea>
        <div v-if="editorMode === 'edit' && !editor.createNewRevision" class="muted xs">{{ t('sensors.editorNewRevHint') }}</div>
      </div>
      <div v-if="editorError" class="callout danger small mt-12" data-testid="sensor-editor-error"><AppIcon name="alertCircle" :size="14" /><span class="grow">{{ editorError }}</span></div>
      <template #footer>
        <label v-if="eligibleBoards.length" class="check">
          <input v-model="editorApply" type="checkbox" data-testid="sensor-editor-apply" />
          <span>{{ t('sensors.applyAfterSave') }}</span>
        </label>
        <span class="grow"></span>
        <button type="button" class="btn" @click="editorOpen = false">{{ t('common.cancel') }}</button>
        <button type="button" class="btn primary" data-testid="sensor-editor-save" :disabled="editorSaving" @click="saveEditor">
          <AppIcon name="save" :size="14" /> {{ editorApply && targetBoard ? t('sensors.saveApply') : t('sensors.save') }}
        </button>
      </template>
    </BaseModal>

    <!-- Delete confirm -->
    <BaseModal :open="deleteOpen" :title="t('sensors.delete')" size="small" testid="sensor-delete-dialog" @close="deleteOpen = false">
      <p class="small">{{ t('sensors.deleteConfirm', { name: selected ? selected.device.name : '' }) }}</p>
      <template #footer>
        <button type="button" class="btn" @click="deleteOpen = false">{{ t('common.cancel') }}</button>
        <button type="button" class="btn danger solid" data-testid="sensor-delete-confirm" @click="confirmDelete">
          <AppIcon name="trash" :size="14" /> {{ t('sensors.delete') }}
        </button>
      </template>
    </BaseModal>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue';
import AppIcon from '../components/AppIcon.vue';
import BaseModal from '../components/BaseModal.vue';
import { t } from '../i18n';
import { openPage } from '../app/ui';
import {
  applySensorToBoard, boardCompatContext, boards, buildSensorBindingPreview, compatIssueText, compatLevelText, deleteLocalSensor, duplicateSensor, exportSensorProfile, findSensorRecord,
  hasMultipleCompatibleCombos, importSensorFromFile, isBindingPending, localSensors, openComboChooser, parseCurvePointsText, saveSensorFromEditor,
  selectedBoardId, sensorLibrary, type SensorEditorInput, type UiSensorRecord
} from '../app/workbench';
import { mappingForCombo } from '../core/sensor/builtin';
import { evaluateComboApplicability, type ComboApplicability } from '../core/sensor';
import type { SensorCombo, SensorDevice, SensorRevision } from '../core/sensor/types';

interface ComboMappingView {
  rows: Array<number | null>;
  cols: Array<number | null>;
  boardRows: number;
  boardCols: number;
  sensorRows: number;
  sensorCols: number;
}

const query = ref('');
const selectedId = ref('');
const activeTab = ref<'overview' | 'revisions' | 'combos'>('overview');
const selectedRevisionId = ref('');
const previewLimit = 500;
const deleteOpen = ref(false);
const applyBoardId = ref('');
const applyError = ref('');
const editorOpen = ref(false);
const editorMode = ref<'new' | 'edit'>('new');
const editorError = ref('');
const editorSaving = ref(false);
const editorApply = ref(false);

const editor = reactive({
  sensorId: '',
  name: '',
  model: '',
  batch: '',
  serial: '',
  shortCode: '',
  rows: 12,
  cols: 12,
  notes: '',
  pointsText: '',
  method: 'linear' as 'linear' | 'pchip',
  revisionId: 'rev-1',
  createNewRevision: false
});

const selected = computed<UiSensorRecord | null>(() => findSensorRecord(selectedId.value) ?? null);
const eligibleBoards = computed(() => boards.filter((b) => b.info !== null));
const targetBoard = computed(() => eligibleBoards.value.find((b) => b.id === applyBoardId.value) ?? null);
const applyPending = computed(() => (targetBoard.value ? isBindingPending(targetBoard.value) : false));
const boundBoards = computed(() => (selected.value ? boards.filter((b) => b.binding?.sensorId === selected.value!.id) : []));

function matches(record: UiSensorRecord, q: string): boolean {
  if (!q) return true;
  const d = record.device;
  return [d.name, d.short_code, d.model, d.batch, d.serial, d.device_id, d.notes].some((v) => String(v || '').toLowerCase().includes(q));
}
const filteredBuiltins = computed(() => sensorLibrary.value.filter((s) => s.builtin && matches(s, query.value.trim().toLowerCase())));
const filteredLocals = computed(() => localSensors.filter((s) => matches(s, query.value.trim().toLowerCase())));
const groups = computed(() => [
  { id: 'builtin', label: t('sensors.builtin'), items: filteredBuiltins.value },
  { id: 'local', label: t('sensors.local'), items: filteredLocals.value }
]);

watch(
  () => sensorLibrary.value.map((s) => s.id).join('|'),
  (ids) => {
    const list = ids ? ids.split('|') : [];
    if (!list.includes(selectedId.value)) selectedId.value = list[0] ?? '';
  },
  { immediate: true }
);
watch(
  () => localSensors.length,
  (n, o) => {
    if (n > o) {
      const last = localSensors[n - 1];
      if (last) selectedId.value = last.id;
    }
  }
);
watch(
  () => eligibleBoards.value.map((b) => b.id).join('|'),
  (ids) => {
    const list = ids ? ids.split('|') : [];
    if (!list.includes(applyBoardId.value)) {
      applyBoardId.value = selectedBoardId.value && list.includes(selectedBoardId.value) ? selectedBoardId.value : (list[0] ?? '');
    }
  },
  { immediate: true }
);
watch(selectedBoardId, (id) => {
  if (id && eligibleBoards.value.some((b) => b.id === id)) applyBoardId.value = id;
});
watch(
  selected,
  (rec) => {
    applyError.value = '';
    const dev = rec?.device;
    if (!dev) {
      selectedRevisionId.value = '';
      return;
    }
    const def = dev.revisions.find((r) => r.revision_id === dev.default_revision_id) ?? dev.revisions[0];
    selectedRevisionId.value = def?.revision_id ?? '';
  },
  { immediate: true }
);

const selectedRevision = computed<SensorRevision | null>(() => {
  const dev = selected.value?.device;
  if (!dev) return null;
  return dev.revisions.find((r) => r.revision_id === selectedRevisionId.value) ?? dev.revisions[0] ?? null;
});
const previewPoints = computed(() => (selectedRevision.value ? selectedRevision.value.points.slice(0, previewLimit) : []));
const previewTruncated = computed(() => (selectedRevision.value ? selectedRevision.value.points.length > previewLimit : false));
const defaultRevisionLabel = computed(() => {
  const dev = selected.value?.device;
  if (!dev) return '—';
  const rev = dev.revisions.find((r) => r.revision_id === dev.default_revision_id) ?? dev.revisions[0];
  return rev ? (rev.label || rev.display_version) : t('sensors.noCurve');
});
const defaultComboLabel = computed(() => {
  const dev = selected.value?.device;
  if (!dev) return '—';
  const combo = dev.combos.find((c) => c.revision_id === dev.default_revision_id) ?? dev.combos[0];
  return combo ? (combo.name || combo.combo_id) : t('sensors.noAdapter');
});
const applyPreview = computed(() => {
  const b = targetBoard.value;
  const s = selected.value;
  if (!b || !s) return null;
  return buildSensorBindingPreview(b.id, s.id);
});
const applyNeedsSetup = computed(() => Boolean(applyPreview.value?.needsSetup));
const applyMultiCombo = computed(() => Boolean(applyPreview.value?.needsComboChoice || applyPreview.value?.blocked || applyPreview.value?.needsReview || applyPreview.value?.needsConfirm));
const applyComboFirst = computed(() => Boolean(applyPreview.value?.needsComboChoice || applyPreview.value?.blocked || applyPreview.value?.needsReview || applyPreview.value?.needsConfirm));
// Round 4: per-combo applicability and apply hints for the currently selected target board.
const targetCtx = computed(() => (targetBoard.value ? boardCompatContext(targetBoard.value) : null));
const comboCompatMap = computed(() => {
  const dev = selected.value?.device;
  const ctx = targetCtx.value;
  const out = new Map<string, ComboApplicability>();
  if (!dev || !ctx) return out;
  for (const combo of dev.combos) out.set(combo.combo_id, evaluateComboApplicability(dev, combo, ctx));
  return out;
});
const compatFor = (combo: SensorCombo): ComboApplicability | null => comboCompatMap.value.get(combo.combo_id) ?? null;
const compatCounts = computed(() => {
  const all = Array.from(comboCompatMap.value.values());
  if (!all.length) return '';
  const blocked = all.filter((a) => a.level === 'blocked').length;
  const review = all.filter((a) => a.level !== 'blocked' && (a.level === 'review' || a.unconfirmedSwipe)).length;
  const allowed = all.length - blocked - review;
  const parts: string[] = [];
  parts.push(t('compat.level.allowed') + ' ' + allowed);
  if (review) parts.push(t('compat.level.review') + ' ' + review);
  if (blocked) parts.push(t('compat.level.blocked') + ' ' + blocked);
  return parts.join(' · ');
});
const applyBlockedHint = computed(() => {
  const p = applyPreview.value;
  if (!p || !targetCtx.value) return '';
  if (!p.blocked && !p.needsComboChoice) return '';
  const all = Array.from(comboCompatMap.value.values()).filter((a) => a.blocked);
  if (!all.length) return '';
  const first = all[0]!;
  const models = first.declaredBoardModels.length ? first.declaredBoardModels.join(', ') : t('compat.unrestricted');
  return t('sensors.compatBlockedHint', { current: first.currentBoardModel, models });
});
const applyReviewHint = computed(() => {
  const p = applyPreview.value;
  if (!p) return '';
  if (p.needsReview || p.needsConfirm) return t('sensors.compatReviewHint');
  return '';
});
const comboViews = computed(() => {
  const dev = selected.value?.device;
  if (!dev) return [];
  return dev.combos.map((combo, i) => ({
    combo,
    isDefault: combo.revision_id === dev.default_revision_id,
    mapping: comboMappingFor(dev, combo, i)
  }));
});

function dimsLabel(record: UiSensorRecord): string {
  const d = record.device;
  if (d.array_rows && d.array_cols) return d.array_rows + '×' + d.array_cols;
  const combo = d.combos[0];
  const snap = combo?.wiring?.snapshot as Record<string, unknown> | null | undefined;
  const r = Number(snap?.['sensor_rows'] ?? 0);
  const c = Number(snap?.['sensor_cols'] ?? 0);
  if (r && c) return r + '×' + c;
  return t('common.unknown');
}
function usableText(rev: SensorRevision): string {
  return t('sensors.usableRange', {
    rmin: rev.usable_range.resistance_ohm[0], rmax: rev.usable_range.resistance_ohm[1],
    pmin: rev.usable_range.pressure_kpa[0], pmax: rev.usable_range.pressure_kpa[1]
  });
}
function lineText(items: Array<{ ohm: number }>): string {
  if (!items.length) return '—';
  return items.map((it) => Number(it.ohm.toFixed(4)) + ' Ω').join(', ');
}
function fmtMap(arr: Array<number | null>): string {
  return arr.map((v) => (v === null ? '—' : String(v))).join(' ');
}
function comboMappingFor(dev: SensorDevice, combo: SensorCombo, index: number): ComboMappingView | null {
  const snap = (combo.wiring && combo.wiring.snapshot ? combo.wiring.snapshot : null) as Record<string, unknown> | null;
  const br = Number(snap?.['board_rows'] ?? 0) || Number(dev.array_rows ?? 0) || 12;
  const bc = Number(snap?.['board_cols'] ?? 0) || Number(dev.array_cols ?? 0) || 12;
  const sr = Number(snap?.['sensor_rows'] ?? dev.array_rows ?? 0);
  const sc = Number(snap?.['sensor_cols'] ?? dev.array_cols ?? 0);
  if (!sr || !sc) return null;
  if (snap && Array.isArray(snap['row_to_sensor']) && Array.isArray(snap['col_to_sensor'])) {
    return {
      rows: snap['row_to_sensor'] as Array<number | null>, cols: snap['col_to_sensor'] as Array<number | null>,
      boardRows: br, boardCols: bc, sensorRows: sr, sensorCols: sc
    };
  }
  if (snap && Array.isArray(snap['channels'])) {
    const rows: Array<number | null> = Array.from({ length: br }, () => null);
    const cols: Array<number | null> = Array.from({ length: bc }, () => null);
    for (const rawCh of snap['channels'] as Array<Record<string, unknown>>) {
      const b = Number(rawCh['board']);
      const group = String(rawCh['group'] ?? '');
      const state = String(rawCh['state'] ?? '');
      if (!Number.isInteger(b) || b < 1) continue;
      const target = state === 'mapped' && typeof rawCh['target'] === 'number' ? (rawCh['target'] as number) : null;
      if (group === 'row' && b <= br) rows[b - 1] = target;
      else if (group === 'col' && b <= bc) cols[b - 1] = target;
    }
    if (rows.some((v) => v !== null) || cols.some((v) => v !== null)) {
      return { rows, cols, boardRows: br, boardCols: bc, sensorRows: sr, sensorCols: sc };
    }
  }
  try {
    const m = mappingForCombo(dev, index, br, bc);
    if (m) return { rows: m.row_to_sensor, cols: m.col_to_sensor, boardRows: m.boardRows, boardCols: m.boardCols, sensorRows: m.sensorRows, sensorCols: m.sensorCols };
  } catch {
    // Surface no mapping below rather than inventing one.
  }
  return null;
}

function doExport(): void {
  if (!selected.value) return;
  exportSensorProfile(selected.value.id);
}
async function doDuplicate(): Promise<void> {
  if (!selected.value) return;
  const rec = await duplicateSensor(selected.value.id);
  if (rec) selectedId.value = rec.id;
}
async function confirmDelete(): Promise<void> {
  if (!selected.value) return;
  const id = selected.value.id;
  deleteOpen.value = false;
  await deleteLocalSensor(id);
}
function applyNow(): void {
  if (!selected.value || !targetBoard.value) return;
  applyError.value = '';
  const res = applySensorToBoard(targetBoard.value.id, selected.value.id);
  if (!res.ok && !res.needsSetup && !res.needsComboChoice) applyError.value = res.error ?? '';
}

function openEditorNew(): void {
  const r = targetBoard.value?.info?.rows ?? 12;
  const c = targetBoard.value?.info?.cols ?? 12;
  Object.assign(editor, {
    sensorId: '', name: '', model: '', batch: '', serial: '', shortCode: '', rows: r, cols: c, notes: '',
    pointsText: '', method: 'linear', revisionId: 'rev-1', createNewRevision: true
  });
  editorMode.value = 'new';
  editorApply.value = false;
  editorError.value = '';
  editorOpen.value = true;
}
function openEditorEdit(): void {
  const rec = selected.value;
  if (!rec || rec.builtin) return;
  const dev = rec.device;
  const rev = dev.revisions.find((r) => r.revision_id === dev.default_revision_id) ?? dev.revisions[0];
  Object.assign(editor, {
    sensorId: rec.id,
    name: dev.name,
    model: dev.model,
    batch: dev.batch,
    serial: dev.serial,
    shortCode: dev.short_code,
    rows: dev.array_rows ?? 12,
    cols: dev.array_cols ?? 12,
    notes: dev.notes,
    pointsText: rev ? rev.points.map((p) => p[0] + ', ' + p[1]).join('\n') : '',
    method: (rev?.method === 'pchip' ? 'pchip' : 'linear') as 'linear' | 'pchip',
    revisionId: 'rev-' + (dev.revisions.length + 1),
    createNewRevision: dev.revisions.length === 0
  });
  editorMode.value = 'edit';
  editorApply.value = false;
  editorError.value = '';
  editorOpen.value = true;
}
async function saveEditor(): Promise<void> {
  editorError.value = '';
  if (!editor.name.trim()) {
    editorError.value = t('sensors.editorNameRequired');
    return;
  }
  const rows = Number(editor.rows);
  const cols = Number(editor.cols);
  if (!Number.isInteger(rows) || !Number.isInteger(cols) || rows < 1 || cols < 1 || rows > 1000 || cols > 1000) {
    editorError.value = t('sensors.editorRowsRange');
    return;
  }
  const willCreateCurve = editorMode.value === 'new' || editor.createNewRevision;
  if (willCreateCurve && editor.pointsText.trim()) {
    const parsed = parseCurvePointsText(editor.pointsText);
    if (!parsed.ok) {
      editorError.value = t('sensors.editorPointsInvalid', { line: parsed.error ?? '' });
      return;
    }
  }
  editorSaving.value = true;
  try {
    const input: SensorEditorInput = {
      sensorId: editorMode.value === 'edit' ? selected.value?.id : undefined,
      name: editor.name,
      model: editor.model,
      batch: editor.batch,
      serial: editor.serial,
      shortCode: editor.shortCode,
      rows,
      cols,
      notes: editor.notes,
      pointsText: editor.pointsText,
      method: editor.method,
      revisionId: editor.revisionId,
      createNewRevision: editor.createNewRevision
    };
    const applyId = editorApply.value && targetBoard.value ? targetBoard.value.id : undefined;
    const rec = await saveSensorFromEditor(input, applyId);
    if (rec) {
      editorOpen.value = false;
      selectedId.value = rec.id;
    } else {
      editorError.value = t('sensors.editorSaveFailed');
    }
  } finally {
    editorSaving.value = false;
  }
}

function onNewEvent(): void {
  openEditorNew();
}
onMounted(() => window.addEventListener('arrayreader:sensor-new', onNewEvent));
onBeforeUnmount(() => window.removeEventListener('arrayreader:sensor-new', onNewEvent));
</script>

<style scoped>
.sensors-inner { max-width: 1320px; }
.sensor-layout { display: grid; grid-template-columns: 306px minmax(0, 1fr); gap: 14px; align-items: start; }
.sensor-list { display: flex; flex-direction: column; overflow: hidden; max-height: calc(100vh - 250px); min-height: 360px; }
.list-search { display: flex; align-items: center; gap: 7px; padding: 9px 10px; border-bottom: 1px solid var(--border-soft); color: var(--weak); }
.list-search .input { border-color: var(--border-soft); background: var(--panel-soft); }
.list-scroll { overflow: auto; padding: 8px; min-height: 120px; }
.list-group + .list-group { margin-top: 10px; padding-top: 10px; border-top: 1px solid var(--border-soft); }
.group-head { display: flex; align-items: center; justify-content: space-between; padding: 2px 4px 6px; font-size: var(--fs-xs); font-weight: 650; color: var(--weak); letter-spacing: 0.02em; }
.sensor-item { display: flex; align-items: center; gap: 8px; width: 100%; text-align: left; padding: 7px 8px; border: 1px solid transparent; border-radius: var(--radius); background: transparent; color: var(--text); }
.sensor-item:hover { background: var(--hover-bg); }
.sensor-item.active { background: var(--panel-accent); border-color: color-mix(in srgb, var(--accent) 34%, var(--border)); }
.item-icon { display: inline-flex; align-items: center; justify-content: center; width: 26px; height: 26px; border-radius: 6px; background: var(--panel-soft); color: var(--accent); flex: 0 0 auto; }
.item-main { display: flex; flex-direction: column; min-width: 0; flex: 1; gap: 1px; }
.item-main strong { font-size: var(--fs-sm); font-weight: 600; }
.empty-line { padding: 4px 6px; }
.list-foot { padding: 8px 10px; border-top: 1px solid var(--border-soft); background: var(--panel-soft); line-height: 1.45; }
.empty-state.compact { display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 18px 8px; }
.sensor-detail { min-height: 420px; padding: 0; overflow: hidden; }
.detail-head { display: flex; gap: 10px; align-items: flex-start; justify-content: space-between; padding: 13px 15px 10px; flex-wrap: wrap; }
.detail-title { min-width: 0; flex: 1 1 240px; }
.detail-title h2 { font-size: var(--fs-lg); font-weight: 650; margin: 0; overflow-wrap: anywhere; }
.detail-sub { margin-top: 3px; overflow-wrap: anywhere; }
.detail-actions { display: flex; gap: 5px; flex-wrap: wrap; }
.detail-tabs { display: flex; gap: 2px; padding: 0 12px; border-bottom: 1px solid var(--border-soft); overflow-x: auto; }
.detail-tab { border: none; background: transparent; color: var(--weak); padding: 8px 10px 9px; font-size: var(--fs-sm); font-weight: 600; border-bottom: 2px solid transparent; white-space: nowrap; display: inline-flex; align-items: center; gap: 5px; min-height: 34px; }
.detail-tab:hover { color: var(--text); }
.detail-tab.active { color: var(--accent); border-bottom-color: var(--accent); }
.detail-body { padding: 13px 15px 16px; }
.detail-empty { display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 10px; min-height: 380px; color: var(--weak); padding: 24px; text-align: center; }
.info-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(168px, 1fr)); gap: 10px 16px; }
.info-grid.compact { grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 8px 14px; }
.info-item { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.info-item strong { font-weight: 580; overflow-wrap: anywhere; }
.info-item.span-2 { grid-column: 1 / -1; }
.break { overflow-wrap: anywhere; word-break: break-word; }
.notes-box { margin-top: 12px; padding: 9px 11px; border-left: 3px solid var(--accent); background: var(--panel-soft); border-radius: 0 var(--radius-sm) var(--radius-sm) 0; font-size: var(--fs-sm); white-space: pre-wrap; overflow-wrap: anywhere; }
.section-title { display: flex; align-items: center; gap: 6px; font-size: var(--fs-xs); font-weight: 650; color: var(--weak); letter-spacing: 0.03em; text-transform: uppercase; margin-bottom: 7px; }
.apply-box { margin-top: 14px; padding: 11px 12px; border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); }
.apply-row { display: flex; align-items: flex-end; gap: 8px; flex-wrap: wrap; }
.apply-target { display: flex; flex-direction: column; gap: 3px; flex: 1 1 200px; max-width: 320px; }
.bound-line { display: flex; align-items: center; gap: 5px; flex-wrap: wrap; margin-top: 9px; }
.two-col { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 14px; }
.sub-card { padding: 11px 12px; border: 1px solid var(--border-soft); border-radius: var(--radius); min-width: 0; }
.map-line { display: flex; flex-direction: column; gap: 1px; margin-top: 5px; min-width: 0; }
.zero-row { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-top: 5px; }
.rev-list { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 11px; }
.rev-btn { display: inline-flex; align-items: center; gap: 6px; border: 1px solid var(--border); border-radius: var(--radius); background: var(--panel); color: var(--text); padding: 5px 9px; min-height: 30px; font-size: var(--fs-sm); }
.rev-btn:hover { background: var(--hover-bg); }
.rev-btn.active { border-color: var(--accent); background: var(--panel-accent); box-shadow: 0 0 0 1px color-mix(in srgb, var(--accent) 30%, transparent); }
.points-wrap { max-height: 330px; overflow: auto; margin-top: 4px; }
.points-table { width: 100%; }
.points-table td, .points-table th { padding: 4px 10px; }
.combo-card { padding: 11px 12px; border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); }
.combo-card + .combo-card { margin-top: 10px; }
.combo-head { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-bottom: 8px; }
.combo-head strong { font-size: var(--fs-sm); }
.mapping-box { margin-top: 9px; padding-top: 8px; border-top: 1px dashed var(--border-soft); }
.curve-editor { margin-top: 12px; padding: 11px 12px; border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); }
.inline-field { display: flex; align-items: center; gap: 6px; }
.inline-field .select, .inline-field .input { width: auto; min-width: 108px; }
.points-input { margin-top: 8px; min-height: 118px; resize: vertical; line-height: 1.55; font-size: var(--fs-sm); }
@media (max-width: 980px) {
  .sensor-layout { grid-template-columns: 1fr; }
  .sensor-list { max-height: 280px; min-height: 0; }
  .sensor-detail { min-height: 0; }
}
.compat-card-line { margin-top: 8px; padding: 6px 8px; border: 1px solid var(--border-soft); border-radius: var(--radius); background: var(--panel-soft); line-height: 1.5; }
.compat-review-text { color: var(--warn); }
.compat-issues-xs { margin-top: 3px; color: var(--warn); overflow-wrap: anywhere; }
@media (max-width: 680px) {
  .two-col { grid-template-columns: 1fr; }
  .detail-head { padding: 11px 11px 8px; }
  .detail-body { padding: 11px; }
  .detail-tabs { padding: 0 6px; }
  .info-grid, .info-grid.compact { grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); }
  .apply-target { max-width: none; }
}
</style>
