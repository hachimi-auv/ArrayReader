<template>
  <aside class="sidebar no-select" :class="{ open: settings.sidebarOpen }" aria-label="sidebar">
    <div class="sidebar-scroll">
      <!-- Devices header -->
      <section class="side-section devices-head">
        <div class="side-title-row">
          <h2 class="side-title">{{ t('sidebar.devices') }}</h2>
          <span class="muted xs">{{ boards.length }} {{ t('common.sample') === 'Sample' ? 'boards' : '块板卡' }}</span>
        </div>
        <div class="btn-grid">
          <button type="button" class="btn primary small" data-testid="choose-sim-btn" @click="openPage('boards')">
            <AppIcon name="boards" :size="14" /> {{ t('sidebar.chooseSim') }}
          </button>
          <div class="menu-anchor">
            <button type="button" class="btn small w-full" data-testid="add-sim" :aria-expanded="addMenuOpen" @click.stop="addMenuOpen = !addMenuOpen">
              <AppIcon name="plus" :size="14" /> {{ t('sidebar.addSim') }}
            </button>
            <div v-if="addMenuOpen" class="side-pop" role="menu" @click.stop>
              <button type="button" class="side-pop-item" data-testid="add-sim-l1" @click="doAddSim('l1')">
                <span><strong>{{ t('sim.l1.name') }}</strong><br /><span class="muted xs">{{ t('menu.simulate.addL1') }}</span></span>
              </button>
              <button type="button" class="side-pop-item" data-testid="add-sim-32" @click="doAddSim('sim32')">
                <span><strong>{{ t('sim.sim32.name') }}</strong><br /><span class="muted xs">{{ t('menu.simulate.addSim32') }}</span></span>
              </button>
              <button type="button" class="side-pop-item" data-testid="add-sim-dual" @click="doAddDual">
                <span><strong>{{ t('menu.simulate.dual') }}</strong><br /><span class="muted xs">123.456 Hz / 8.125 Hz</span></span>
              </button>
            </div>
          </div>
          <button type="button" class="btn small" data-testid="connect-device" @click="openSerialDialog">
            <AppIcon name="usb" :size="14" /> {{ t('sidebar.connect') }}
          </button>
          <button type="button" class="btn small" data-testid="open-record" @click="openRecordingFromPicker()">
            <AppIcon name="folder" :size="14" /> {{ t('sidebar.openRecord') }}
          </button>
        </div>
        <div class="row gap-6 mt-8">
          <div class="menu-anchor">
            <button type="button" class="btn link small" :aria-expanded="examplesOpen" @click.stop="examplesOpen = !examplesOpen">
              {{ t('sidebar.examples') }} <AppIcon name="chevronDown" :size="12" />
            </button>
            <div v-if="examplesOpen" class="side-pop" role="menu" @click.stop>
              <button type="button" class="side-pop-item" @click="doExample('dual')">{{ t('menu.simulate.dual') }}</button>
              <button type="button" class="side-pop-item" @click="doExample('demo')">{{ t('welcome.readonlyDemo') }}</button>
              <button type="button" class="side-pop-item" @click="doExample('open')">{{ t('sidebar.openRecord') }}</button>
            </div>
          </div>
          <span class="muted xs ellipsis">{{ capabilityLine }}</span>
        </div>
      </section>

      <!-- Device tree -->
      <section class="side-section device-list">
        <div v-if="boards.length === 0 && !replay.active" class="side-empty">
          <AppIcon name="boards" :size="26" />
          <p class="small">{{ t('sidebar.noBoards') }}</p>
          <p class="xs muted">{{ t('sidebar.noBoardsDetail') }}</p>
        </div>
        <template v-for="b in boards" :key="b.id">
          <div
            class="device-card"
            :class="{ selected: targetMode === 'board' && selectedBoardId === b.id }"
            :data-testid="'board-card-' + b.id"
            role="button"
            tabindex="0"
            @click="selectBoard(b.id)"
            @dblclick="selectBoard(b.id, true)"
            @keydown.enter.self="selectBoard(b.id)"
          >
            <div class="device-line">
              <span class="state-dot" :class="b.state"></span>
              <strong class="device-name ellipsis" :title="b.label">{{ b.label }}</strong>
              <span class="badge" :class="b.sourceKind === 'sim' ? 'sim' : 'real'">{{ b.sourceKind === 'sim' ? t('common.simulated') : t('common.real') }}</span>
              <span v-if="b.activeRecordingId" class="badge recording">{{ t('sidebar.recording') }}</span>
            </div>
            <div class="device-sub">
              <span>{{ stateText(b) }}</span>
              <span v-if="b.info">· {{ b.info.firmwareVersion ? t('status.fwVersion', { v: b.info.firmwareVersion }) : t('status.fwUnknown') }}</span>
            </div>
            <div v-if="b.temps.length > 0" class="device-temp">
              <AppIcon name="temp" :size="12" />
              <span v-if="b.temps.some((x) => x.kind === 1 && x.status === 0 && x.centiC !== null)">
                {{ t('sidebar.tempMcU') }} {{ ((b.temps.find((x) => x.kind === 1 && x.status === 0 && x.centiC !== null)!.centiC ?? 0) / 100).toFixed(1) }} °C
              </span>
              <span v-else>{{ t('status.tempNone') }}</span>
              <span v-if="b.sourceKind === 'sim'" class="badge sim">{{ t('common.simulated') }}</span>
              <span class="muted">· {{ t('sidebar.tempNone') }}</span>
            </div>
            <div v-if="b.info && b.state === 'rejected'" class="device-warn small">
              {{ t('common.readOnly') }} · {{ errorFor(b) }}
            </div>
            <!-- Keep port switches at the bottom edge: a click on the card's central area must select the board, not change its interface. -->
            <div v-if="b.info" class="device-ports" :data-testid="'board-interfaces-' + b.id">
              <button
                v-for="iface in b.interfaces"
                :key="iface.role"
                type="button"
                class="port-chip"
                :class="{ active: iface.active, blocked: interfaceChipBlocked(b, iface.role) }"
                :title="roleTitle(iface.role)"
                :data-testid="'interface-chip-' + iface.role"
                @click.stop="onInterfaceChip(b, iface.role)"
              >
                {{ roleName(iface.role) }}<span v-if="iface.active"> · {{ t('sidebar.portActive') }}</span>
              </button>
              <span v-if="b.sourceKind === 'serial'" class="muted xs">{{ b.interfaces.length > 1 ? t('serial.mergedInterfaces', { n: b.interfaces.length }) : (b.role === 1 ? 'CDC' : 'UART 115200') }}</span>
              <span v-else class="muted xs">{{ b.role === 1 ? 'CDC' : 'UART 115200' }}</span>
            </div>
          </div>
          <!-- Selected board quick actions -->
          <div v-if="targetMode === 'board' && selectedBoardId === b.id" class="device-actions">
            <button type="button" class="btn small ghost" data-testid="health-open" @click="openHealth(b.id)">
              <AppIcon name="temp" :size="13" /> {{ t('menu.device.health') }}
            </button>
            <button
              v-if="b.sourceKind === 'sim'"
              type="button"
              class="btn small ghost"
              data-testid="reconnect-board"
              :disabled="b.state === 'acquiring' || b.state === 'single' || b.state === 'starting' || b.state === 'stopping'"
              @click="reconnectBoard(b.id)"
            >
              <AppIcon name="refresh" :size="13" /> {{ t('sidebar.reconnect') }}
            </button>
            <button type="button" class="btn small ghost danger-text" data-testid="remove-board" :disabled="b.state === 'starting' || b.state === 'stopping'" @click="removeOrDisconnect(b)">
              <AppIcon :name="b.sourceKind === 'sim' ? 'trash' : 'plug'" :size="13" />
              {{ b.sourceKind === 'sim' ? t('sidebar.removeSim') : t('sidebar.disconnect') }}
            </button>
          </div>
        </template>

        <div
          v-if="replay.active && replay.meta"
          class="device-card replay-card"
          :class="{ selected: targetMode === 'replay' }"
          role="button"
          tabindex="0"
          data-testid="replay-tree-item"
          @click="openReplayTarget"
          @keydown.enter.self="openReplayTarget"
        >
          <div class="device-line">
            <AppIcon name="history" :size="15" />
            <strong class="device-name ellipsis">{{ replay.meta.name }}</strong>
            <span class="badge replay">{{ replay.demo ? t('top.readonly') : t('top.replay') }}</span>
          </div>
          <div class="device-sub">{{ replay.frames.length }} {{ t('common.frames') }} · {{ replay.meta.defaultColumns }} {{ t('records.columns') }}</div>
        </div>

        <div v-if="boards.length === 0 && replay.active" class="muted xs mt-8">{{ t('sidebar.noBoardsDetail') }}</div>
      </section>

      <!-- Acquisition settings -->
      <section class="side-section acq-section">
        <div class="side-title-row">
          <h2 class="side-title">{{ t('sidebar.acqSettings') }}</h2>
          <span v-if="board && board.state === 'acquiring'" class="badge ok">{{ t('sidebar.acquiring') }}</span>
          <span v-else-if="board && board.state === 'single'" class="badge ok">{{ t('timeline.step') }}</span>
        </div>
        <div v-if="!board || !board.info" class="side-note">{{ t('sidebar.noControllable') }}<template v-if="board && board.state === 'session_lost'"> · {{ t('status.sessionLost') }}</template></div>
        <template v-else>
          <div class="form-row two">
            <label class="field">
              <span class="field-label">{{ t('sidebar.mode') }}</span>
              <select v-model.number="board.mode" class="select small" :disabled="!canEditSettings" data-testid="mode-select" :title="!canEditSettings ? t('sidebar.modeFixed', { mode: modeName(board.mode) }) : ''">
                <option v-for="m in modeOptions" :key="m" :value="m">{{ modeName(m) }}</option>
              </select>
            </label>
            <label class="field">
              <span class="field-label">{{ t('sidebar.direction') }}</span>
              <select v-model.number="board.direction" class="select small" :disabled="!canEditSettings || directionOptions.length <= 1" data-testid="direction-select" :title="directionOptions.length <= 1 ? t('sidebar.fwd') : ''">
                <option v-for="d in directionOptions" :key="d" :value="d">{{ d === 2 ? t('sidebar.revShort') : t('sidebar.fwdShort') }}</option>
              </select>
            </label>
          </div>
          <div v-if="board.roleOptions.length > 1" class="field mt-8">
            <span class="field-label">{{ t('sidebar.interface') }}</span>
            <select class="select small" :value="board.role" :disabled="board.sourceKind === 'serial' ? board.state !== 'idle' : (board.state !== 'idle' && board.state !== 'rejected' && board.state !== 'session_lost')" data-testid="role-select" @change="onRoleSelect">
              <option v-for="r in board.roleOptions" :key="r" :value="r">{{ roleName(r) }}</option>
            </select>
          </div>
          <div class="field mt-8">
            <label class="field-label" for="rate-input">{{ t('sidebar.rate') }}</label>
            <div class="row gap-4">
              <input
                id="rate-input"
                v-model="board.rateText"
                class="input small rate-input"
                :class="{ invalid: showRateError }"
                inputmode="decimal"
                autocomplete="off"
                :disabled="!canEditSettings || board.single"
                :placeholder="t('sidebar.ratePlaceholder')"
                data-testid="rate-input"
                @keydown.enter.prevent="onRateEnter"
              />
              <span class="muted small">{{ t('sidebar.rateUnit') }}</span>
              <select class="select small rate-preset" :disabled="!canEditSettings || board.single || presetOptions.length === 0" :aria-label="t('sidebar.rate')" data-testid="rate-preset" @change="onPresetSelect">
                <option value="">{{ t('sidebar.ratePreset') }}</option>
                <option v-for="p in presetOptions" :key="p.mhz" :value="p.mhz">{{ formatMhz(p.mhz) }} Hz{{ p.kind === 'cap' ? ' (max)' : p.kind === 'recent' ? ' ★' : '' }}</option>
              </select>
            </div>
            <span class="hint">{{ rateHint.text }}</span>
            <span v-if="!board.single && rateCheck.errorKey && board.state !== 'acquiring'" class="field-error" data-testid="rate-error">{{ t(rateCheck.errorKey, rateCheck.errorParams) }}</span>
            <span v-if="!board.single && board.state === 'acquiring' && board.session" class="hint mono">{{ t('controls.requestedAck', { req: formatMhz(board.session.requestedMhz), ack: formatMhz(board.session.ackMhz) }) }} · {{ t('status.effective', { v: board.effectiveFps.toFixed(1) }) }}</span>
          </div>
          <div class="row gap-8 mt-8 wrap">
            <label class="check small">
              <input type="checkbox" :checked="board.single" :disabled="!canEditSettings || !singleAllowed" data-testid="single-toggle" @change="onSingleToggle" />
              <span>{{ t('sidebar.single') }}</span>
            </label>
            <span v-if="!singleAllowed" class="muted xs">{{ t('error.capsSingle') }}</span>
          </div>
          <div class="row gap-6 mt-8 wrap">
            <button
              v-if="board.state === 'acquiring' && !board.single"
              type="button"
              class="btn small w-full"
              data-testid="adjust-rate"
              @click="openRateDialog(board.id)"
            >
              <AppIcon name="edit" :size="13" /> {{ t('sidebar.rateApply') }}
            </button>
            <button type="button" class="btn small" data-testid="rate-estimate" @click="requestCsvExport({ mode: 'current', target: 'board' })">
              <AppIcon name="export" :size="13" /> {{ t('csv.subtitle') === 'Export CSV' ? 'Estimate CSV…' : '预计数据量 / CSV 导出估算…' }}
            </button>
          </div>
        </template>
      </section>

      <!-- Sensor section -->
      <section class="side-section sensor-section">
        <div class="side-title-row">
          <h2 class="side-title">{{ t('sidebar.sensor') }}</h2>
          <button type="button" class="btn link small" :disabled="!board || !board.info" data-testid="open-sensors" @click="openPage('sensors')">{{ t('sidebar.sensorMore') }}</button>
        </div>
        <div v-if="!board || !board.info" class="side-note">{{ t('sidebar.noBoards') }}</div>
        <template v-else>
          <select class="select small" :value="board.binding?.sensorId ?? ''" data-testid="sensor-select" :aria-label="t('sidebar.sensor')" @change="onSensorSelect">
            <option value="">{{ t('sidebar.unbound') }}</option>
            <option v-for="s in sensorOptions" :key="s.id" :value="s.id">{{ sensorLabel(s) }}</option>
          </select>
          <div v-if="board.binding" class="binding-card" data-testid="binding-summary">
            <strong class="small">{{ board.binding.sensorName }}</strong>
            <div class="muted xs">
              {{ board.binding.shortCode }} · {{ board.binding.sensorRows }}×{{ board.binding.sensorCols }} · {{ board.binding.revisionLabel || t('sensors.noCurve') }}<template v-if="board.binding.method"> · {{ board.binding.method }}</template>
            </div>
            <div class="muted xs ellipsis" :title="board.binding.comboName">{{ board.binding.comboName || t('sensors.defaultCombo') }} · {{ mappedPoints(board) }} / {{ board.binding.sensorRows * board.binding.sensorCols }} {{ t('common.points') }}</div>
          </div>
          <div v-else-if="board.rawMode" class="binding-card raw-card" data-testid="raw-summary">
            <strong class="small">{{ t('raw.modeTitle') }}</strong>
            <div class="muted xs">{{ t('raw.summary', { rows: board.info.rows, cols: board.info.cols, points: board.info.rows * board.info.cols }) }}</div>
            <div class="muted xs">{{ t('raw.noPressureSubset') }}</div>
          </div>
          <div v-else class="side-note warn" data-testid="setup-required">{{ t('sensor.setupRequired') }}</div>
          <div v-if="attemptCompatInfo" class="pending-note small" :class="{ 'compat-blocked-note': attemptCompatInfo.blocked }" data-testid="sidebar-compat-note">
            <AppIcon name="warning" :size="13" /> {{ attemptCompatInfo.name }} · {{ attemptCompatInfo.detail }}
          </div>
          <div class="row gap-4 mt-8 wrap">
            <button type="button" class="btn small" data-testid="sensor-new" @click="openNewSensor">{{ t('sidebar.sensorNew') }}</button>
            <button type="button" class="btn small" data-testid="sensor-import" @click="importSensorFromFile">{{ t('sidebar.sensorImport') }}</button>
            <button type="button" class="btn small" data-testid="sensor-export" :disabled="!board.binding" @click="board.binding && exportSensorProfile(board.binding.sensorId)">{{ t('sidebar.sensorExport') }}</button>
          </div>
          <div class="row gap-8 mt-8 wrap">
            <label class="check small" :title="t('sidebar.fixedHint')">
              <input type="checkbox" :checked="board.fixedInstall" :disabled="!board.fixedInstall && (!board.binding || !board.trustedIdentity)" data-testid="fixed-toggle" @change="onFixedToggle($event, board.id)" />
              <span>{{ t('sidebar.fixed') }}</span>
            </label>
            <button v-if="board.binding && hasMultipleCompatibleCombos(board.id, board.binding.sensorId)" type="button" class="btn link small" data-testid="sidebar-change-combo" @click="openComboChooser(board.id, board.binding.sensorId)">{{ t('sidebar.changeCombo') }}</button>
            <button v-if="board.binding" type="button" class="btn link small" @click="unbindBoard(board.id)">{{ t('sidebar.unbind') }}</button>
          </div>
          <div v-if="!board.trustedIdentity" class="pending-note small" data-testid="fixed-untrusted" :title="t('fixed.identityUntrusted')">
            <AppIcon name="warning" :size="13" /> {{ t('fixed.untrustedShort') }}
          </div>
          <div v-if="fixedReviewFor(board)" class="pending-note small" data-testid="fixed-review-note">
            <AppIcon name="warning" :size="13" /> {{ t('fixed.reviewPrefix') }} {{ fixedReviewMessage(fixedReviewFor(board)) }}
          </div>
          <div v-if="fixedStorageNote" class="pending-note small" data-testid="fixed-storage-warning">
            <AppIcon name="warning" :size="13" /> {{ fixedStorageNote }}
          </div>
          <div v-if="isBindingPending(board)" class="pending-note small" data-testid="binding-pending">
            <AppIcon name="info" :size="13" /> {{ t('heatmap.mappingPending') }}
          </div>
        </template>
      </section>

      <!-- Wiring / calibration -->
      <section class="side-section wiring-section">
        <div class="side-title-row">
          <h2 class="side-title">{{ t('sidebar.wiring') }}</h2>
        </div>
        <div class="small muted" data-testid="wiring-status">
          <template v-if="board && displayMapping(board)">{{ t('sidebar.wiringStatus', { rows: displayMapping(board)!.sensorRows, cols: displayMapping(board)!.sensorCols, mapped: mappedInDisplay(board), total: displayMapping(board)!.sensorRows * displayMapping(board)!.sensorCols, combo: displayMapping(board)!.comboName || displayMapping(board)!.shortCode || '—' }) }}</template>
          <template v-else-if="board && board.rawMode">{{ t('sidebar.wiringStatusRaw', { rows: board.info?.rows ?? '?', cols: board.info?.cols ?? '?', points: (board.info?.rows ?? 0) * (board.info?.cols ?? 0) }) }}</template>
          <template v-else-if="board && board.info">{{ t('sidebar.wiringStatusUnconfirmed') }}</template>
          <template v-else>{{ t('sidebar.wiringStatusNone') }}</template>
        </div>
        <div class="row gap-6 mt-8 wrap">
          <button type="button" class="btn small" data-testid="wiring-open" :disabled="!board || !board.info" @click="openPage('wiring')">
            <AppIcon name="wiring" :size="13" /> {{ t('sidebar.wiringBtn') }}
          </button>
          <button type="button" class="btn small" data-testid="calibration-open" :disabled="!board || !board.binding" @click="calibrationOpen = true">
            {{ t('sidebar.calibration') }}
          </button>
        </div>
      </section>

      <!-- Acquisition controls -->
      <section class="side-section controls-section">
        <div class="side-title-row">
          <h2 class="side-title">{{ t('controls.start') }}</h2>
          <span v-if="board && board.state === 'idle'" class="badge ok">{{ t('status.ready') }}</span>
          <span v-else-if="board && board.state === 'session_lost'" class="badge danger">{{ t('status.sessionLost') }}</span>
          <span v-else-if="board && board.state === 'rejected'" class="badge danger">{{ t('common.readOnly') }}</span>
          <span v-else-if="board && (board.state === 'acquiring' || board.state === 'single')" class="badge ok">{{ board.viewPaused ? t('status.paused') : t('sidebar.acquiring') }}</span>
        </div>
        <div v-if="startBlockReason" class="side-note warn small" data-testid="start-block-reason">{{ startBlockReason }}</div>
        <div class="controls-grid">
          <button
            v-if="board && (board.state === 'idle' || board.state === 'error' || board.state === 'rejected')"
            type="button"
            class="btn primary block"
            data-testid="start-acq"
            :disabled="!canStart"
            :title="startBlockReason || ''"
            @click="startAcquisition(board!.id)"
          >
            <AppIcon name="play" :size="15" /> {{ board.single ? t('sidebar.startSingle') : t('sidebar.start') }}
          </button>
          <button
            v-if="board && (board.state === 'acquiring' || board.state === 'single')"
            type="button"
            class="btn danger block"
            data-testid="stop-board"
            @click="stopBoard(board!.id)"
          >
            <AppIcon name="stop" :size="14" /> {{ t('sidebar.stopBoard') }}
          </button>
          <button
            v-if="board && board.state === 'acquiring'"
            type="button"
            class="btn block"
            data-testid="pause-view"
            @click="togglePauseView(board!.id)"
          >
            <AppIcon :name="board.viewPaused ? 'play' : 'pause'" :size="14" />
            {{ board.viewPaused ? t('sidebar.resume') : t('sidebar.pause') }}
          </button>
          <button
            v-if="board && board.state === 'acquiring' && !board.activeRecordingId"
            type="button"
            class="btn block"
            data-testid="record-start"
            :disabled="board.single"
            :title="board.single ? t('record.needAcq') : ''"
            @click="startRecording(board!.id)"
          >
            <AppIcon name="record" :size="13" /> {{ t('sidebar.record') }}
          </button>
          <button
            v-if="board && board.activeRecordingId"
            type="button"
            class="btn block recording-btn"
            data-testid="record-stop"
            @click="stopRecording(board!.id)"
          >
            <AppIcon name="stopRecord" :size="14" /> {{ t('sidebar.stopRecord') }}
          </button>
          <button
            v-if="board && board.state === 'session_lost'"
            type="button"
            class="btn primary block"
            data-testid="lost-reconnect"
            @click="reconnectBoard(board!.id)"
          >
            <AppIcon name="refresh" :size="14" /> {{ t('dialog.reconnect') }}
          </button>
          <button
            v-if="boards.some((b) => b.state === 'acquiring' || b.state === 'single')"
            type="button"
            class="btn block danger-text"
            data-testid="stop-all"
            @click="openStopAllDialog('all')"
          >
            <AppIcon name="stop" :size="13" /> {{ t('sidebar.stopAll') }}
          </button>
        </div>
        <div v-if="recordingMeta" class="recording-card" data-testid="recording-card">
          <div class="row between">
            <span class="badge recording">{{ t('sidebar.recording') }}</span>
            <span class="mono small">{{ recordingElapsed }}</span>
          </div>
          <div class="muted xs mt-4">
            {{ t('sidebar.recMeta', { frames: recordingMeta.frameCount, size: formatBytes(recordingMeta.estimatedBytes), cols: recordingMeta.defaultColumns }) }}
          </div>
          <div class="muted xs">{{ t('record.localOnly') }}</div>
        </div>
        <div v-if="lastDraft && !board?.activeRecordingId" class="draft-note small">
          <AppIcon name="save" :size="13" />
          <span class="grow">{{ t('record.leaveDraftNote') }}</span>
          <button type="button" class="btn link small" @click="openPage('records')">{{ t('record.opens') }}</button>
        </div>
      </section>
    </div>

    <div v-if="board && board.binding" class="side-footer small">
      <div class="ellipsis">
        {{ board.binding.shortCode }} · {{ board.binding.sensorRows }}×{{ board.binding.sensorCols }} · {{ board.binding.comboName || t('sensors.combo') }}
      </div>
      <div class="muted xs ellipsis">{{ board.binding.revisionLabel || t('sensors.noCurve') }} · {{ board.binding.method || '—' }}</div>
    </div>

    <BaseModal :open="calibrationOpen" :title="t('sidebar.calibration')" size="" testid="calibration-dialog" @close="calibrationOpen = false">
      <template v-if="board && board.binding">
        <div class="callout info small mb-12">
          <AppIcon name="info" :size="16" />
          <span>{{ t('sidebar.calibrationNote') }}</span>
        </div>
        <dl class="kv">
          <dt>{{ t('sensors.sample') }}</dt><dd>{{ board.binding.sensorName }} ({{ board.binding.shortCode }})</dd>
          <dt>{{ t('sensors.revision') }}</dt><dd>{{ board.binding.revisionLabel || t('sensors.noCurve') }} · {{ board.binding.method || '—' }}</dd>
          <dt>{{ t('sensors.curveBasis') }}</dt><dd>{{ board.binding.curveBasis || '—' }}</dd>
          <dt>{{ t('sensors.lineResistance') }}</dt><dd>{{ lineResistanceSummary }}</dd>
          <dt>{{ t('sensors.revisions') }}</dt><dd>{{ t('sensors.revisionCount', { n: board.binding.sensorDevice.revisions.length }) }}</dd>
        </dl>
        <div v-if="curvePoints.length > 0" class="table-wrap mt-12">
          <table class="data">
            <thead><tr><th>{{ t('sensors.pointsTable') }}</th></tr></thead>
            <tbody>
              <tr v-for="(p, i) in curvePoints" :key="i"><td class="num">{{ p[0] }} Ω / {{ p[1] }} kPa</td></tr>
            </tbody>
          </table>
        </div>
        <div v-else class="callout mt-12 small">{{ t('sensors.emptyCurve') }}</div>
        <p class="muted xs mt-12">{{ t('sidebar.tareNote') }}</p>
      </template>
      <template #footer>
        <button type="button" class="btn primary" data-autofocus @click="calibrationOpen = false">{{ t('common.close') }}</button>
      </template>
    </BaseModal>
  </aside>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch , nextTick} from 'vue';
import AppIcon from './AppIcon.vue';
import BaseModal from './BaseModal.vue';
import { t } from '../i18n';
import {
  activeBoard, addDualSimulation, addSimBoard, applySensorToBoard, assessCombosForBoard, boardCompatContext, boards, clockTick, compatIssueText, compatLevelText, disconnectSelectedBoard,
  exportSensorProfile, fetchHealthStatus, findBoard, findRecordingMeta, findSensorRecord, getBoardCapability,
  fixedReviewMessage, fixedReviewReasons, fixedStoreState, getDisplayMapping, importRecordingFromPicker, importSensorFromFile,
  hasMultipleCompatibleCombos, isBindingPending, mappingStartError, openComboChooser, openRateDialog,
  openReadOnlyDemo, openRecordingFromPicker, openRemoveSimDialog, openSerialDialog, openStopAllDialog,
  reconnectBoard, replay, requestCsvExport, requestSerialControlSwitch, selectBoard, selectedBoardId, sensorLibrary, setBoardRole, openReplayTarget,
  setBoardSingle, startAcquisition, startRecording, stopBoard, stopRecording, targetMode, togglePauseView,
  toggleFixedForBoard, unbindBoard, validateBoardRate, type UiSensorRecord
} from '../app/workbench';
import { healthBoardId, healthOpen, openPage, settings, toast, toggleSidebar, viewport } from '../app/ui';
import {
  evaluateRateCapability, formatMhz, getSupportedDirections, getSupportedModes
} from '../core/protocol';
import { buildRatePresets } from '../core/protocol/rate';
import { formatBytes, formatDuration } from '../core/util/format';

const addMenuOpen = ref(false);
const examplesOpen = ref(false);
const calibrationOpen = ref(false);
const recentRates = reactive<Record<string, number[]>>({});

function roleName(role: number): string {
  return role === 1 ? t('sidebar.portUsb1') : role === 2 ? t('sidebar.portUsb2') : 'ROLE ' + role;
}
function roleTitle(role: number): string {
  return roleName(role);
}
function interfaceChipBlocked(b: NonNullable<ReturnType<typeof findBoard>>, role: number): boolean {
  if (b.role === role) return false;
  if (b.sourceKind === 'serial') return b.state !== 'idle';
  return b.state !== 'idle' && b.state !== 'rejected' && b.state !== 'session_lost';
}
const fixedStorageNote = computed(() => {
  if (fixedStoreState.readError) return t('fixed.storageReadFailedShort');
  if (fixedStoreState.invalidJson) return t('fixed.storageInvalidShort');
  if (fixedStoreState.writeError || fixedStoreState.removeError) return t('fixed.storageWriteFailedShort');
  if (fixedStoreState.legacyCount > 0) return t('fixed.legacyPresentShort', { n: fixedStoreState.legacyCount });
  return '';
});
function fixedReviewFor(b: NonNullable<ReturnType<typeof findBoard>> | null | undefined): string {
  return b?.identityKey ? fixedReviewReasons[b.identityKey] ?? '' : '';
}
async function onFixedToggle(event: Event, boardId: string): Promise<void> {
  const el = event.target as HTMLInputElement;
  toggleFixedForBoard(boardId);
  // A rejected toggle (storage failure / invalid binding) does not change board.fixedInstall; reset the native checkbox
  // because Vue cannot observe a false -> false state change. 失败时显式把原生勾选框恢复为真实状态。
  await nextTick();
  const b = findBoard(boardId);
  el.checked = Boolean(b?.fixedInstall);
}

const board = computed(() => activeBoard.value as ReturnType<typeof findBoard> | null);
function displayMapping(b: NonNullable<ReturnType<typeof findBoard>> | null | undefined) {
  return getDisplayMapping(b);
}
const capabilityLine = computed(() => {
  if (board.value?.sourceKind === 'serial') return t('common.real');
  if (typeof navigator === 'undefined') return t('sidebar.noSerial');
  if (!window.isSecureContext) return t('sidebar.insecure');
  if (window.__ARRAYREADER_TEST__?.serialMode) return t('common.real');
  return 'serial' in navigator ? t('common.real') : t('sidebar.noSerial');
});

function stateText(b: NonNullable<ReturnType<typeof findBoard>>): string {
  if (b.viewPaused && b.state === 'acquiring') return t('sidebar.paused');
  switch (b.state) {
    case 'idle': return t('sidebar.idle');
    case 'acquiring': return t('sidebar.acquiring');
    case 'single': return t('sidebar.waiting');
    case 'starting': return t('sidebar.connecting');
    case 'stopping': return t('sidebar.connecting');
    case 'handshaking': return t('sidebar.connecting');
    case 'session_lost': return t('sidebar.sessionLost');
    case 'rejected': return t('common.readOnly');
    case 'error': return t('error.title');
    default: return t('sidebar.disconnected');
  }
}
function errorFor(b: NonNullable<ReturnType<typeof findBoard>>): string {
  return b.lastError ? t(b.lastError.key, b.lastError.params) : '';
}

const modeOptions = computed<number[]>(() => {
  const b = board.value;
  if (!b?.info) return [2];
  const modes = getSupportedModes(b.info, b.direction);
  return modes.length > 0 ? modes : [2];
});
const directionOptions = computed<number[]>(() => {
  const info = board.value?.info;
  return info ? getSupportedDirections(info) : [1];
});
function modeName(mode: number): string {
  return mode === 1 ? 'B' : mode === 2 ? 'P2' : mode === 3 ? 'F' : '—';
}

const canEditSettings = computed(() => {
  const b = board.value;
  return Boolean(b && b.info && b.state === 'idle' && b.admissionOk);
});
const singleAllowed = computed(() => {
  const b = board.value;
  if (!b?.info) return false;
  const singleCap = evaluateRateCapability(b.info, b.sourceKind, b.mode, b.direction, true, { boardPresent: true, conflict: b.remoteBusy ? 'remote_busy' : '', controllable: true });
  return singleCap.single_ok;
});
const rateCheck = computed(() => {
  const b = board.value;
  if (!b || !b.info) return { ok: false, mhz: null, errorKey: 'error.noDevice', errorParams: {} };
  return validateBoardRate(b, b.rateText);
});
const showRateError = computed(() => {
  const b = board.value;
  return Boolean(b && b.info && b.state !== 'acquiring' && b.state !== 'single' && !b.single && !rateCheck.value.ok && rateCheck.value.errorKey);
});
const rateHint = computed(() => {
  const b = board.value;
  if (!b?.info) return { maxMhz: 0, allowed: false, text: t('sidebar.rateRangeUnknown') };
  const cap = getBoardCapability(b, false, b.mode, b.direction);
  if (!cap || !getSupportedModes(b.info, b.direction).includes(b.mode)) return { maxMhz: 0, allowed: false, text: t('error.modeUnsupported') };
  return {
    maxMhz: cap.limit_mhz,
    allowed: cap.ok && cap.limit_mhz > 0,
    text: cap.limit_mhz > 0
      ? t('sidebar.rateRange', { min: '0.001', max: formatMhz(cap.limit_mhz), resolution: '0.001' })
      : t('error.rateMaxZero')
  };
});
const presetOptions = computed(() => {
  const b = board.value;
  if (!b?.info || b.single) return [];
  const cap = getBoardCapability(b, false, b.mode, b.direction);
  if (!cap || !getSupportedModes(b.info, b.direction).includes(b.mode) || cap.limit_mhz <= 0) return [];
  return buildRatePresets(cap.limit_mhz, recentRates[b.identityKey] ?? []);
});

const mappedPoints = (b: NonNullable<ReturnType<typeof findBoard>>): number => {
  const m = getDisplayMapping(b);
  if (!m) return 0;
  const r = m.rowToSensor.filter((x) => x !== null).length;
  const c = m.colToSensor.filter((x) => x !== null).length;
  return r * c;
};
const mappedInDisplay = (b: NonNullable<ReturnType<typeof findBoard>>): number => mappedPoints(b);

const startBlockReason = computed(() => {
  const b = board.value;
  if (!b) return t('error.noBoard');
  if (!b.info) return b.state === 'session_lost' ? t('error.ackBadSession') : t('error.noDevice');
  if (b.state === 'rejected') return errorFor(b) || t('serial.identityMismatch', { reason: '' });
  if (b.state === 'session_lost') return t('dialog.lostBody', { board: b.label, reason: errorFor(b) });
  if (b.state !== 'idle') return '';
  if (!b.admissionOk) return errorFor(b) || t('error.modeUnsupported');
  if (b.single) {
    const check = validateBoardRate(b, b.rateText, true);
    return check.ok ? '' : t(check.errorKey ?? 'error.capsSingle', check.errorParams);
  }
  if (!rateCheck.value.ok) return t(rateCheck.value.errorKey ?? 'error.rateInvalid', rateCheck.value.errorParams);
  if (b.binding) {
    const issue = mappingStartError(b);
    if (issue) return t(issue.key as Parameters<typeof t>[0], issue.params);
  } else if (!b.rawMode) {
    return t('error.mappingSetupRequired');
  }
  return '';
});
const canStart = computed(() => Boolean(board.value && board.value.state === 'idle' && !startBlockReason.value));

const recordingMeta = computed(() => board.value?.activeRecordingId ? findRecordingMeta(board.value.activeRecordingId) ?? null : null);
const recordingElapsed = computed(() => {
  void clockTick.value;
  const m = recordingMeta.value;
  if (!m) return '';
  return formatDuration(Math.max(0, (clockTick.value - Date.parse(m.createdAt)) / 1000));
});
const lastDraft = computed(() => board.value?.lastRecordingDraftId ? findRecordingMeta(board.value.lastRecordingDraftId) ?? null : null);

const sensorOptions = computed(() => sensorLibrary.value);
function sensorLabel(s: UiSensorRecord): string {
  const d = s.device;
  const short = d.short_code ? d.short_code + ' · ' : '';
  return short + d.name + ' (' + (d.array_rows ?? '?') + '×' + (d.array_cols ?? '?') + ')';
}

const binding = computed(() => board.value?.binding ?? null);
const attemptSensorId = ref('');
const attemptCompatInfo = computed(() => {
  const b = board.value;
  const id = attemptSensorId.value;
  const rec = id ? findSensorRecord(id) : null;
  if (!b?.info || !rec) return null;
  const ctx = boardCompatContext(b);
  if (!ctx) return null;
  const scan = assessCombosForBoard(rec.device, ctx);
  const relevant = scan.all.filter((c) => c.applicability.level !== 'allowed' || c.applicability.unconfirmedSwipe);
  if (relevant.length === 0) return null;
  const app = relevant[0]!.applicability;
  const models = app.declaredBoardModels.length ? app.declaredBoardModels.join(', ') : t('compat.unrestricted');
  const summary = t('compat.summaryLine', { models, current: app.currentBoardModel, disposition: compatLevelText(app) });
  const issues = app.issues.length ? ' · ' + app.issues.map((i) => compatIssueText(i)).join('；') : '';
  return { name: rec.device.name, blocked: app.blocked, detail: summary + issues };
});
watch(() => board.value?.id, () => { attemptSensorId.value = ''; });
const curvePoints = computed(() => {
  const b = board.value;
  if (!b?.binding) return [];
  const dev = b.binding.sensorDevice;
  const rev = dev.revisions.find((r) => r.revision_id === b.binding!.revisionId) ?? dev.revisions.find((r) => r.revision_id === dev.default_revision_id) ?? dev.revisions[0];
  return rev?.points ?? [];
});
const lineResistanceSummary = computed(() => {
  const dev = board.value?.binding?.sensorDevice;
  const lr = dev?.line_resistances;
  if (!lr) return t('sensors.noLine');
  const rows = lr.rows?.length ?? 0;
  const cols = lr.cols?.length ?? 0;
  return t('sensors.lineResistanceCount', { n: rows + cols }) + ' · ' + (lr.method || '—') + ' · ' + (lr.unit || 'Ω');
});

function selectRoleEvent(role: number): void {
  const b = board.value;
  if (!b || b.role === role) return;
  if (b.sourceKind === 'serial') requestSerialControlSwitch(b.id, role);
  else void setBoardRole(b.id, role);
}
function onRoleSelect(event: Event): void {
  const target = event.target as HTMLSelectElement;
  const role = Number(target.value);
  selectRoleEvent(role);
  // Serial control switching requires an explicit confirmation; keep the displayed value on the effective role.
  if (board.value && board.value.sourceKind === 'serial') target.value = String(board.value.role);
}
async function switchRole(boardId: string, role: number): Promise<void> {
  const b = findBoard(boardId);
  if (!b || b.role === role) return;
  if (b.sourceKind === 'serial') requestSerialControlSwitch(boardId, role);
  else await setBoardRole(boardId, role);
}
function onInterfaceChip(b: NonNullable<ReturnType<typeof findBoard>>, role: number): void {
  // Clicking an interface chip on an unselected board selects that board; switching requires a second, explicit click.
  if (selectedBoardId.value !== b.id) {
    selectBoard(b.id);
    return;
  }
  if (b.role === role) return;
  if (b.sourceKind === 'serial') requestSerialControlSwitch(b.id, role);
  else void switchRole(b.id, role);
}
function onSingleToggle(event: Event): void {
  const b = board.value;
  if (b) setBoardSingle(b.id, (event.target as HTMLInputElement).checked);
}
function onSensorSelect(event: Event): void {
  const b = board.value;
  if (!b) return;
  const id = (event.target as HTMLSelectElement).value;
  if (!id) {
    attemptSensorId.value = '';
    unbindBoard(b.id);
    return;
  }
  attemptSensorId.value = id;
  const res = applySensorToBoard(b.id, id);
  if (!res.ok) {
    (event.target as HTMLSelectElement).value = b.binding?.sensorId ?? '';
    if (!res.needsSetup && !res.needsComboChoice) toast('error', res.error ?? t('wiring.invalidMapping', { reason: '' }), 5000);
  } else {
    attemptSensorId.value = '';
  }
}
function onPresetSelect(event: Event): void {
  const b = board.value;
  if (!b) return;
  const val = (event.target as HTMLSelectElement).value;
  if (!val) return;
  b.rateText = formatMhz(Number(val));
  (event.target as HTMLSelectElement).value = '';
}
function onRateEnter(): void {
  const b = board.value;
  if (!b || b.state !== 'idle') return;
  if (canStart.value) void startAcquisition(b.id);
}
function openNewSensor(): void {
  const b = board.value;
  window.dispatchEvent(new CustomEvent('arrayreader:sensor-new', { detail: { boardId: b?.id ?? '' } }));
  openPage('sensors');
  if (!settings.sidebarOpen) toggleSidebar(true);
}
function openHealth(boardId: string): void {
  healthBoardId.value = boardId;
  healthOpen.value = true;
  void fetchHealthStatus(boardId);
}
function removeOrDisconnect(b: NonNullable<ReturnType<typeof findBoard>>): void {
  if (b.sourceKind === 'sim') openRemoveSimDialog(b.id);
  else void disconnectSelectedBoard();
}
async function doAddSim(kind: 'l1' | 'sim32'): Promise<void> {
  addMenuOpen.value = false;
  await addSimBoard(kind);
}
async function doAddDual(): Promise<void> {
  addMenuOpen.value = false;
  await addDualSimulation();
}
async function doExample(kind: 'dual' | 'demo' | 'open'): Promise<void> {
  examplesOpen.value = false;
  if (kind === 'dual') await addDualSimulation();
  else if (kind === 'demo') await openReadOnlyDemo();
  else await openRecordingFromPicker();
}

function onDocClick(event: MouseEvent): void {
  if (!(event.target as HTMLElement | null)?.closest('.menu-anchor')) {
    addMenuOpen.value = false;
    examplesOpen.value = false;
  }
}
function onGlobalKey(event: KeyboardEvent): void {
  if (event.key === 'Escape' && viewport.narrow && settings.sidebarOpen) {
    toggleSidebar(false);
  }
}

// Track recent rates by board identity for the preset dropdown.
watch(
  () => board.value?.session?.requestedMhz,
  (mhz) => {
    const b = board.value;
    if (!b || !mhz) return;
    const list = recentRates[b.identityKey] ?? [];
    if (!list.includes(mhz)) {
      recentRates[b.identityKey] = [mhz, ...list].slice(0, 8);
    }
  }
);

onMounted(() => {
  document.addEventListener('click', onDocClick);
  document.addEventListener('keydown', onGlobalKey);
  const saved = localStorage.getItem('arrayreader.web.v1.recentRates');
  if (saved) {
    try {
      Object.assign(recentRates, JSON.parse(saved) as Record<string, number[]>);
    } catch { /* ignore */ }
  }
});
onBeforeUnmount(() => {
  document.removeEventListener('click', onDocClick);
  document.removeEventListener('keydown', onGlobalKey);
});
</script>

<style scoped>
.sidebar {
  width: var(--sidebar-w);
  flex: 0 0 var(--sidebar-w);
  background: var(--nav);
  border-right: 1px solid var(--border-soft);
  display: none;
  flex-direction: column;
  min-height: 0;
  z-index: 20;
  user-select: none;
}
.sidebar.open { display: flex; }
.sidebar-scroll {
  flex: 1 1 auto;
  overflow-y: auto;
  overflow-x: hidden;
  padding-bottom: 10px;
}
.side-section {
  padding: 10px 11px 11px;
  border-bottom: 1px solid var(--border-soft);
}
.side-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  margin-bottom: 8px;
}
.side-title {
  font-size: var(--fs-xs);
  font-weight: 650;
  letter-spacing: 0.03em;
  text-transform: uppercase;
  color: var(--weak);
  margin: 0;
}
.btn-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 6px;
}
.menu-anchor { position: relative; }
.side-pop {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  min-width: 250px;
  max-width: 290px;
  background: var(--panel);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow-pop);
  padding: 5px;
  z-index: 60;
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.side-pop-item {
  display: flex;
  align-items: center;
  gap: 7px;
  width: 100%;
  text-align: left;
  padding: 7px 8px;
  border: none;
  border-radius: var(--radius-sm);
  background: transparent;
  color: var(--text);
  font-size: var(--fs-sm);
  line-height: 1.35;
}
.side-pop-item:hover { background: var(--hover-bg); }
.side-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 5px;
  text-align: center;
  padding: 16px 8px;
  color: var(--weak);
  border: 1px dashed var(--border);
  border-radius: var(--radius);
  background: color-mix(in srgb, var(--panel) 45%, transparent);
}
.side-empty p { margin: 0; line-height: 1.5; }
.side-note {
  font-size: var(--fs-xs);
  color: var(--weak);
  line-height: 1.5;
  padding: 5px 7px;
  background: color-mix(in srgb, var(--panel) 52%, transparent);
  border-radius: var(--radius-sm);
}
.side-note.warn { color: var(--warn); background: var(--warn-bg); }
.device-card {
  border: 1px solid transparent;
  border-radius: var(--radius);
  padding: 7px 8px;
  margin-bottom: 5px;
  cursor: pointer;
  background: color-mix(in srgb, var(--panel) 40%, transparent);
  transition: background 0.12s ease, border-color 0.12s ease;
}
.device-card:hover { background: color-mix(in srgb, var(--panel) 72%, transparent); }
.device-card.selected {
  background: var(--panel);
  border-color: color-mix(in srgb, var(--accent) 36%, var(--border));
  box-shadow: var(--shadow-panel);
}
.device-card.replay-card { border-color: color-mix(in srgb, var(--warn) 28%, var(--border)); background: color-mix(in srgb, var(--warn) 7%, var(--panel)); }
.device-line { display: flex; align-items: center; gap: 6px; min-width: 0; }
.device-name { font-size: var(--fs-sm); font-weight: 620; min-width: 0; }
.device-sub {
  margin: 3px 0 0 13px;
  color: var(--weak);
  font-size: var(--fs-xs);
  line-height: 1.45;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.device-ports { display: flex; align-items: center; gap: 4px; margin: 5px 0 0 13px; flex-wrap: wrap; }
.port-chip {
  border: 1px solid var(--border-soft);
  background: var(--panel-soft);
  color: var(--weak);
  font-size: 10px;
  border-radius: 4px;
  padding: 1px 5px;
}
.port-chip.active { background: var(--selected); color: color-mix(in srgb, var(--ok) 80%, var(--text)); border-color: color-mix(in srgb, var(--ok) 30%, var(--border)); font-weight: 600; }
.port-chip:disabled { opacity: 0.6; }
.device-temp { display: flex; align-items: center; gap: 4px; margin: 4px 0 0 13px; font-size: var(--fs-xs); color: var(--weak); flex-wrap: wrap; }
.device-warn { margin: 5px 0 0 13px; color: var(--error); line-height: 1.45; }
.device-actions { display: flex; gap: 3px; flex-wrap: wrap; margin: -1px 0 7px 0; padding: 3px 4px; }
.danger-text { color: var(--error); }
.form-row.two { display: grid; grid-template-columns: 0.8fr 1.2fr; gap: 7px; }
.rate-input { flex: 1 1 80px; min-width: 60px; }
.rate-preset { flex: 0 0 92px; width: 92px; padding-left: 6px; padding-right: 22px; }
.controls-grid { display: flex; flex-direction: column; gap: 6px; }
.recording-card {
  margin-top: 8px;
  padding: 7px 8px;
  border-radius: var(--radius);
  border: 1px solid color-mix(in srgb, var(--error) 34%, var(--border));
  background: var(--danger-bg);
}
.recording-btn { border-color: color-mix(in srgb, var(--error) 50%, var(--border)); color: var(--error); background: var(--danger-bg); }
.draft-note { display: flex; align-items: flex-start; gap: 5px; margin-top: 7px; color: var(--weak); line-height: 1.45; }
.compat-blocked-note { color: var(--error); }
.pending-note { display: flex; gap: 5px; align-items: flex-start; margin-top: 6px; color: var(--warn); line-height: 1.45; }
.binding-card {
  margin-top: 6px;
  padding: 6px 8px;
  border: 1px solid var(--border-soft);
  border-radius: var(--radius);
  background: color-mix(in srgb, var(--panel) 55%, transparent);
  line-height: 1.45;
}
.side-footer {
  flex: 0 0 auto;
  padding: 7px 11px;
  border-top: 1px solid var(--border);
  background: color-mix(in srgb, var(--panel) 46%, var(--nav));
  line-height: 1.45;
}
.kv { display: grid; grid-template-columns: max-content 1fr; gap: 5px 12px; margin: 0; font-size: var(--fs-sm); }
.kv dt { color: var(--weak); }
.kv dd { margin: 0; }
@media (max-width: 980px) {
  .sidebar {
    position: fixed;
    top: var(--topbar-h);
    bottom: var(--status-h);
    left: var(--activity-w);
    width: min(320px, calc(100vw - var(--activity-w)));
    z-index: 45;
    box-shadow: var(--shadow-pop);
    border-right: 1px solid var(--border);
  }
}
@media (max-width: 560px) {
  .sidebar { left: 46px; width: min(300px, calc(100vw - 46px)); }
  .btn-grid { grid-template-columns: 1fr; }
}
</style>
