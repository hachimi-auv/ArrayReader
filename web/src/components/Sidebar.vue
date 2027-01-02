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
          <!-- V1.1 acquisition strategy, fixed precision profile and experimental confirmation / V1.1 采集策略、精度固定档与实验确认 -->
          <template v-if="isV11">
            <div class="field">
              <label class="field-label" for="strategy-select">{{ t('sidebar.strategy') }}</label>
              <select id="strategy-select" class="select small" data-testid="strategy-select" :value="currentStrategy" :disabled="!canEditStrategy" @change="onStrategySelect">
                <option v-for="opt in strategyOptions" :key="opt.strategy" :value="opt.strategy" :disabled="!opt.available">
                  {{ strategyLabel(opt.strategy) }}{{ opt.available ? '' : ' · ' + strategyReasonText(opt) }}
                </option>
              </select>
            </div>
            <div v-if="currentStrategy === 'precision'" class="field mt-8">
              <label class="field-label" for="profile-select">{{ t('sidebar.profile') }}</label>
              <select id="profile-select" class="select small" data-testid="profile-select" :value="currentProfileId !== null ? String(currentProfileId) : ''" :disabled="!canEditStrategy || precisionProfiles.length === 0" @change="onProfileSelect">
                <option v-if="currentProfileId === null" value="" disabled>{{ t('sidebar.profile') }}</option>
                <option v-for="p in precisionProfiles" :key="p.id" :value="String(p.id)">{{ profileOptionLabel(p) }}</option>
              </select>
            </div>
            <div class="hint" data-testid="profile-hint">{{ profileHint }}</div>
            <div v-if="experimentalState?.unipolar" class="exp-warn small" data-testid="experimental-u-warning">
              <AppIcon name="warning" :size="13" /> {{ t('sidebar.experimentalUWarning') }}
            </div>
            <div v-if="experimentalState && experimentalState.showConfirm" class="exp-confirm" data-testid="experimental-confirm">
              <strong class="small">{{ t('sidebar.experimentalConfirm') }}</strong>
              <label class="check small">
                <input type="checkbox" data-testid="experimental-ack" :checked="experimentalState.ack" @change="onExperimentalAck" />
                <span>{{ t('sidebar.experimentalAck') }}</span>
              </label>
              <div class="muted xs">{{ t('sidebar.experimentalConfirmHint') }}</div>
              <div v-if="!experimentalState.switchOn" class="field-error small">{{ t('sidebar.experimentalSwitchOff') }}</div>
            </div>
          </template>
          <template v-if="!isV11 || currentStrategy === 'low-latency'">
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
          </template>
          <div v-if="board.roleOptions.length > 1" class="field mt-8">
            <span class="field-label">{{ t('sidebar.interface') }}</span>
            <select class="select small" :value="board.role" :disabled="board.sourceKind === 'serial' ? board.state !== 'idle' : (board.state !== 'idle' && board.state !== 'rejected' && board.state !== 'session_lost')" data-testid="role-select" @change="onRoleSelect">
              <option v-for="r in board.roleOptions" :key="r" :value="r">{{ roleName(r) }}</option>
            </select>
          </div>
          <template v-if="!isV11 || currentStrategy === 'low-latency'">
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
          </template>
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
            v-if="board && (board.state === 'acquiring' || board.state === 'single' || board.state === 'rejected')"
            type="button"
            class="btn danger block"
            data-testid="stop-board"
            @click="stopBoard(board!.id)"
          >
            <AppIcon name="stop" :size="14" /> {{ t('sidebar.stopBoard') }}<span class="testid-alias" data-testid="stop-acq" aria-hidden="true"></span>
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

      <!-- V1.1 read-only firmware/identity and profile diagnostics / V1.1 固件身份只读与档位诊断 -->
      <section v-if="isV11 && board && board.info && firmware" class="side-section v11-info-section">
        <template v-if="firmware">
          <div class="side-title-row">
            <h2 class="side-title">{{ t('sidebar.firmwareTitle') }}</h2>
            <span class="badge" :class="firmware.identityConsistent ? 'ok' : 'warn'">{{ fwStatusText(firmware.gateCode, firmware.status) }}</span>
          </div>
          <div class="fw-panel" data-testid="firmware-panel">
            <dl class="kv fw-kv">
              <dt>{{ t('sidebar.firmwareTarget') }}</dt><dd class="mono" data-testid="firmware-target" :data-target="firmware.target ?? 0">{{ fwTargetText(firmware.target) }}</dd>
              <dt>{{ t('sidebar.firmwareObserved') }}</dt><dd class="mono" data-testid="firmware-observed" :data-observed="firmware.observed ?? 0">{{ fwTargetText(firmware.observed) }}</dd>
              <dt>{{ t('sidebar.firmwareStatus') }}</dt><dd data-testid="firmware-status" :data-status="firmware.status ?? 0" :data-gate="firmware.gateCode ?? ''" :data-identity-ok="firmware.identityConsistent ? 'true' : 'false'">{{ fwStatusText(firmware.gateCode, firmware.status) }}</dd>
              <dt>{{ t('sidebar.firmwareLayout') }}</dt><dd class="mono" data-testid="firmware-layout" :data-layout="firmware.layoutId ?? 0">{{ fwLayoutText(firmware.layoutId) }}</dd>
              <dt>{{ t('sidebar.firmwareFlash') }}</dt><dd class="mono">{{ firmware.flashKiB ? firmware.flashKiB + ' KiB' : t('sidebar.firmwareUnknown') }}</dd>
              <dt>{{ t('sidebar.firmwareDevId') }}</dt><dd class="mono">{{ fwHex(firmware.devId) }} / {{ fwHex(firmware.revId) }}</dd>
              <dt>{{ t('sidebar.firmwareApp') }}</dt><dd class="mono">{{ firmware.firmwareVersion || t('sidebar.firmwareUnknown') }}</dd>
              <dt>{{ t('sidebar.firmwareBoot') }}</dt><dd class="mono">{{ firmware.boot }}</dd>
            </dl>
            <div class="fw-rec" :class="firmware.identityConsistent ? 'ok' : 'warn'" data-testid="firmware-recommendation" :data-match="firmware.identityConsistent ? 'true' : 'false'" :data-identity-consistent="firmware.identityConsistent ? 'true' : 'false'" :data-port-conflict="firmware.interfaceConflict ? 'true' : 'false'">
              <AppIcon :name="firmware.identityConsistent ? 'check' : 'warning'" :size="13" />
              <span>{{ fwRecommendationText }}</span>
            </div>
            <div v-if="fwInterfaceNote" class="muted xs mt-4" data-testid="firmware-interface-note">{{ fwInterfaceNote }}</div>
            <div class="muted xs mt-2" data-testid="firmware-package-unverified">{{ t('sidebar.firmwarePackageUnverified') }}</div>
            <div class="muted xs mt-2" data-testid="firmware-limits">{{ t('sidebar.firmwareLimits') }}</div>
            <div class="muted xs mt-2">{{ t('sidebar.firmwareReadOnly') }}</div>
          </div>
        </template>
        <div class="side-title-row mt-10">
          <h2 class="side-title">{{ t('sidebar.profileDiag') }}</h2>
          <button type="button" class="btn link small" data-testid="diag-refresh" :disabled="!canDiagRefresh || diagRefreshing" :title="canDiagRefresh ? t('sidebar.diagRefresh') : t('error.profileUnavailable')" @click="doRefreshDiagnostics">{{ t('sidebar.diagRefresh') }}</button>
        </div>
        <div class="diag-grid" data-testid="profile-diagnostics" :data-remote="diag.remote ? 'true' : 'false'">
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagProfileId') }}</span><span class="mono" data-testid="diag-profile-id" :data-value="diag.profileId">{{ diag.profileId }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagProfileN') }}</span><span class="mono" data-testid="diag-profile-n" :data-value="diag.profileN">{{ diag.profileN }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagProfileMhz') }}</span><span class="mono" data-testid="diag-profile-mhz" :data-value="diag.profileMhz">{{ diag.profileMhz }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagMatrices') }}</span><span class="mono" data-testid="diag-matrices" :data-value="diag.matrices">{{ diag.matrices }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagDiscarded') }}</span><span class="mono" data-testid="diag-discarded" :data-value="diag.discarded">{{ diag.discarded }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagInvalidPoints') }}</span><span class="mono" data-testid="diag-invalid-points" :data-value="diag.invalidPoints">{{ diag.invalidPoints }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagTxHighWater') }}</span><span class="mono" data-testid="diag-tx-high-water" :data-value="diag.txHighWater">{{ diag.txHighWater }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagMaxConvertUs') }}</span><span class="mono" data-testid="diag-max-convert-us" :data-value="diag.maxConvertUs">{{ diag.maxConvertUs }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagRxFps') }}</span><span class="mono" data-testid="diag-rx-fps" :data-value="diag.rx">{{ diag.rx }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagRenderFps') }}</span><span class="mono" data-testid="diag-render-fps" :data-value="diag.render">{{ diag.render }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagDisplaySkipped') }}</span><span class="mono" data-testid="diag-display-skipped" :data-value="diag.skipped">{{ diag.skipped }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagFault') }}</span><span class="mono" data-testid="diag-fault" :data-fault="diag.fault" :data-value="diag.faultText">{{ diag.faultText }}</span></div>
          <div class="diag-row"><span class="muted">{{ t('sidebar.diagIdentity') }}</span><span data-testid="diag-identity" :data-gate="diag.gateCode" :data-value="diag.gateText">{{ diag.gateText }}</span></div>
        </div>
        <div v-if="diagProblem" class="field-error small" data-testid="diag-inconsistent">{{ t('error.profileStatusMismatch', { reason: diagProblem }) }}</div>
        <div v-else-if="diagError" class="field-error small" data-testid="diag-error">{{ t('sidebar.diagError', { reason: diagError }) }}</div>
        <div v-else class="muted xs mt-4">{{ diagUpdatedAt ? t('sidebar.diagUpdated', { time: diagTimeText }) : t('sidebar.diagNever') }}</div>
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
import { t, type MessageKey } from '../i18n';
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
import * as workbenchApi from '../app/workbench';
import { healthBoardId, healthOpen, openPage, settings, toast, toggleSidebar, viewport } from '../app/ui';
import {
  canUseProfiles, classifyProfile, evaluateRateCapability, formatMhz, getSupportedDirections, getSupportedModes,
  identityGate, isUnipolarProfile, profileEntries, profileTiming,
  type AcquisitionStrategy, type ProfileEntry, type ProfileStatus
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

// ---------------------------------------------------------------------------
// Round 8: V1.1 strategy / precision profile / read-only firmware and diagnostics
// 第 8 轮：V1.1 采集策略、精度档位、固件只读与诊断
// ---------------------------------------------------------------------------
type BoardExt = NonNullable<ReturnType<typeof findBoard>> & {
  strategy?: AcquisitionStrategy;
  profileId?: number | null;
  profileEntries?: ProfileEntry[];
  profileStatus?: ProfileStatus | null;
  profileStatusProblem?: string | null;
  profileStatusRemote?: boolean;
  experimentalAck?: boolean;
  renderFps?: number;
  displaySkipped?: number;
  displayTargetHz?: number;
  displayDetectedHz?: number;
};

interface StrategyOptionLike {
  strategy: AcquisitionStrategy;
  available: boolean;
  reasonKey?: string;
  params?: Record<string, string | number>;
}

interface FirmwareReadOnlyLike {
  target: number | null;
  observed: number | null;
  status: number | null;
  layoutId: number | null;
  flashKiB: number | null;
  devId: number | null;
  revId: number | null;
  boot: number | null;
  firmwareVersion: string | null;
  handshakeValid?: boolean;
  identityConsistent: boolean;
  interfaceConflict?: boolean;
  interfaceConflictRole?: number | null;
  gateCode?: string | null;
  packageStatus?: 'not_verified';
  recommendation: 'identity_consistent' | 'verify_on_desktop';
}

interface StartBlockLike {
  key: MessageKey | string;
  params?: Record<string, string | number>;
}

// New workbench APIs are accessed through one optional adapter so the sidebar still type-checks and renders
// while the flow layer is being integrated; once present, the flow helpers are authoritative.
// 通过可选适配器访问新工作台 API：集成期间可编译渲染；flow 提供后以 flow 为准。
const wbApi = workbenchApi as unknown as {
  selectBoardStrategy?: (boardId: string, strategy: AcquisitionStrategy) => Promise<boolean>;
  selectBoardProfile?: (boardId: string, profileId: number) => void;
  acknowledgeExperimental?: (boardId: string, strategy: AcquisitionStrategy, acknowledged?: boolean) => void;
  refreshProfileStatus?: (boardId?: string) => Promise<void>;
  strategyOptionsForBoard?: (board: NonNullable<ReturnType<typeof findBoard>>) => StrategyOptionLike[];
  identityStartBlock?: (board: NonNullable<ReturnType<typeof findBoard>>) => StartBlockLike | null;
  firmwareReadOnlyForBoard?: (board: NonNullable<ReturnType<typeof findBoard>>) => FirmwareReadOnlyLike;
};

function boardExt(): BoardExt | null {
  return (board.value as BoardExt | null) ?? null;
}

const isV11 = computed(() => {
  const info = board.value?.info;
  return Boolean(info && (info.identityPresent || info.profileTablePresent));
});

const currentStrategy = computed<AcquisitionStrategy>(() => boardExt()?.strategy ?? 'low-latency');
const currentProfileId = computed<number | null>(() => boardExt()?.profileId ?? null);
const canEditStrategy = computed(() => {
  const b = board.value;
  return Boolean(b && b.info && b.state === 'idle' && b.admissionOk);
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
function strategyReasonText(opt: StrategyOptionLike): string {
  const key = opt.reasonKey;
  if (key) {
    const text = t(key, opt.params);
    if (text && text !== key) return text;
  }
  return t('sidebar.strategyReason.unavailable');
}

/** Fallback strategy availability derived from INFO + identity gate if the flow helper is not present. */
function fallbackStrategyOptions(b: BoardExt): StrategyOptionLike[] {
  const info = b.info;
  if (!info) return [];
  const gate = identityGate(info);
  const entries = b.profileEntries ?? profileEntries(info);
  const problem = info.profileTableProblem;
  const identityDenied = !gate.canStart;
  const usable = Boolean(gate.canUseProfiles && canUseProfiles(info));
  const tableReasonKey = identityDenied ? 'sidebar.strategyReason.identity' : (problem ? 'sidebar.strategyReason.profileTable' : 'sidebar.strategyReason.notAnnounced');
  const tableParams = !identityDenied && problem ? { reason: problem } : undefined;
  const hasP2 = entries.some((e) => classifyProfile(e) === 'precision');
  const hasF = entries.some((e) => classifyProfile(e) === 'high-speed');
  const hasU = entries.some((e) => classifyProfile(e) === 'extreme');
  const profileOpt = (strategy: AcquisitionStrategy, announced: boolean): StrategyOptionLike => {
    if (identityDenied) return { strategy, available: false, reasonKey: 'sidebar.strategyReason.identity' };
    if (!usable || !announced) return { strategy, available: false, reasonKey: tableReasonKey, params: tableParams };
    if ((strategy === 'high-speed' || strategy === 'extreme') && !settings.experimentalProfiles) {
      return { strategy, available: false, reasonKey: 'sidebar.strategyReason.experimentalDisabled' };
    }
    return { strategy, available: true };
  };
  return [
    profileOpt('precision', usable && hasP2),
    identityDenied
      ? { strategy: 'low-latency', available: false, reasonKey: 'sidebar.strategyReason.identity' }
      : { strategy: 'low-latency', available: true },
    profileOpt('high-speed', usable && hasF),
    profileOpt('extreme', usable && hasU)
  ];
}

const strategyOptions = computed<StrategyOptionLike[]>(() => {
  const b = board.value;
  const ext = boardExt();
  if (!b || !b.info || !ext || !isV11.value) return [];
  if (typeof wbApi.strategyOptionsForBoard === 'function') {
    try {
      const opts = wbApi.strategyOptionsForBoard(b);
      if (Array.isArray(opts) && opts.length > 0) return opts;
    } catch {
      // fall through to local derivation
    }
  }
  return fallbackStrategyOptions(ext);
});

const precisionProfiles = computed<ProfileEntry[]>(() => {
  const entries = boardExt()?.profileEntries ?? [];
  return entries.filter((e) => classifyProfile(e) === 'precision').sort((a, b) => a.actualMhz - b.actualMhz || a.id - b.id);
});

function profileOptionLabel(p: ProfileEntry): string {
  return t('sidebar.profileOption', { hz: formatMhz(p.actualMhz), n: p.n });
}

const experimentalState = computed(() => {
  const st = currentStrategy.value;
  if (!isV11.value || (st !== 'high-speed' && st !== 'extreme')) return null;
  const ext = boardExt();
  const entries = ext?.profileEntries ?? (board.value?.info ? profileEntries(board.value.info) : []);
  const entry = entries.find((e) => classifyProfile(e) === st) ?? null;
  const switchOn = settings.experimentalProfiles;
  const ack = Boolean(ext?.experimentalAck);
  return {
    strategy: st,
    entry,
    switchOn,
    ack,
    // Keep the confirmation visible for F/U (checked once acknowledged) so it can be reviewed or revoked.
    // F/U 选中后始终显示确认框（确认后为已勾选），便于复核或撤销。
    showConfirm: true,
    unipolar: st === 'extreme' || Boolean(entry && isUnipolarProfile(entry))
  };
});

function fmtMs(value: number): string {
  if (!Number.isFinite(value)) return '—';
  // Keep 3 decimals so design values such as 0.984 ms / 0.492 ms are shown exactly; integers/2-decimals stay short.
  // 保留 3 位小数以准确显示 0.984/0.492 ms 等设计值，整数与两位小数保持简短。
  return String(Math.round(value * 1000) / 1000);
}

function identityGateText(code: string, info: NonNullable<NonNullable<ReturnType<typeof findBoard>>['info']>): string {
  if (code === 'unverified') return t('sidebar.block.identityUnverified');
  if (code === 'conflict') return t('sidebar.block.identityConflict');
  if (code === 'invalid') return t('sidebar.block.identityInvalid', { reason: info.identityProblem || 'invalid' });
  if (code === 'layout_unsupported') return t('sidebar.block.layoutUnsupported', { layout: info.identity?.layoutId ?? 0 });
  return '';
}

const profileHint = computed<string>(() => {
  const b = board.value;
  const info = b?.info;
  if (!b || !info || !isV11.value) return '';
  const strategy = currentStrategy.value;
  const gate = identityGate(info);
  if (gate.code === 'unverified' || gate.code === 'conflict' || gate.code === 'invalid' || gate.code === 'layout_unsupported') {
    return identityGateText(gate.code, info);
  }
  if (strategy === 'low-latency') {
    if (b.single) return t('sidebar.profileHint.lowLatencySingle');
    let hz = 0;
    const check = validateBoardRate(b, b.rateText, false);
    if (check.ok && check.mhz) hz = check.mhz;
    else if (b.session?.requestedMhz) hz = b.session.requestedMhz;
    const period = hz > 0 ? 1000 / hz : 0;
    return t('sidebar.profileHint.lowLatency', { period: period > 0 ? fmtMs(period) : '—', hz: hz > 0 ? formatMhz(Math.round(hz)) : '—' });
  }
  const ext = boardExt();
  const entries = ext?.profileEntries ?? profileEntries(info);
  if (strategy === 'precision') {
    const pid = ext?.profileId ?? null;
    const entry = entries.find((e) => e.id === pid && classifyProfile(e) === 'precision') ?? entries.find((e) => classifyProfile(e) === 'precision') ?? null;
    if (!entry) {
      if (!canUseProfiles(info)) {
        return info.profileTableProblem
          ? t('sidebar.profileHint.broken', { reason: info.profileTableProblem })
          : t('sidebar.profileHint.noProfiles');
      }
      return t('sidebar.profileHint.noProfiles');
    }
    const timing = profileTiming(entry);
    let text = t('sidebar.profileHint.precision', {
      n: entry.n, hz: formatMhz(entry.actualMhz), span: fmtMs(timing.spanMs), lag: fmtMs(timing.averageLagMs), first: fmtMs(timing.firstFrameWaitMs)
    });
    if (entry.id === 1 && entry.n === 32) text += ' ' + t('sidebar.profileHint.static');
    else if (entry.n > 1) text += ' ' + t('sidebar.profileHint.multi', { n: entry.n });
    return text;
  }
  const entry = entries.find((e) => classifyProfile(e) === strategy) ?? null;
  if (!entry) {
    if (!canUseProfiles(info)) {
      return info.profileTableProblem
        ? t('sidebar.profileHint.broken', { reason: info.profileTableProblem })
        : t('sidebar.profileHint.noProfiles');
    }
    return t('sidebar.strategyReason.notAnnounced');
  }
  const timing = profileTiming(entry);
  if (strategy === 'high-speed') {
    return t('sidebar.profileHint.highSpeed', { hz: formatMhz(entry.actualMhz), span: fmtMs(timing.spanMs), lag: fmtMs(timing.averageLagMs) });
  }
  return t('sidebar.profileHint.extreme', { hz: formatMhz(entry.actualMhz), span: fmtMs(timing.spanMs), lag: fmtMs(timing.averageLagMs) }) + ' ' + t('sidebar.profileHint.unipolar');
});

const fwTargetText = (target: number | null | undefined): string => {
  if (target === 1) return t('boards.target.h750');
  if (target === 2) return t('boards.target.h743');
  return t('boards.target.unknown');
};
const fwStatusText = (gateCode: string | null | undefined, status: number | null | undefined): string => {
  // Prefer the identity gate: status=1 with contradictory Flash/DEV_ID/REV_ID shows conflict, not consistent.
  // 优先按身份门禁显示：status=1 但 Flash/DEV_ID/REV_ID 矛盾时显示冲突，而非证据一致。
  if (gateCode === 'ok') return t('boards.identity.consistent');
  if (gateCode === 'unverified') return t('boards.identity.unverified');
  if (gateCode === 'conflict') return t('boards.identity.conflict');
  if (gateCode === 'layout_unsupported') return t('boards.identity.layoutUnsupported');
  if (gateCode === 'invalid') return t('boards.identity.invalid');
  if (status === 1) return t('boards.identity.consistent');
  if (status === 2) return t('boards.identity.conflict');
  if (status === 0) return t('boards.identity.unverified');
  return t('boards.identity.invalid');
};
const fwLayoutText = (layoutId: number | null | undefined): string => {
  if (layoutId === 1) return 'layout01';
  return layoutId && layoutId > 0 ? t('sidebar.layoutName', { id: layoutId }) : t('boards.target.unknown');
};
const fwHex = (value: number | null | undefined): string => {
  if (!value || !Number.isFinite(value)) return t('sidebar.firmwareUnknown');
  return '0x' + value.toString(16).toUpperCase().padStart(4, '0');
};

const firmware = computed<FirmwareReadOnlyLike | null>(() => {
  const b = board.value;
  if (!b || !b.info || !isV11.value) return null;
  // Establish a reactive dependency on board.state: runtime-state transitions (handshaking/session_lost/error)
  // must re-evaluate this handshake-bound computed even when b.info still holds the previous INFO object.
  // 显式依赖响应式 board.state：即使 b.info 仍是旧对象，握手中/失联/错误状态变化也必须重新计算并隐藏旧结论。
  if (!['idle', 'rejected', 'acquiring', 'single', 'starting', 'stopping'].includes(b.state)) return null;
  if (typeof wbApi.firmwareReadOnlyForBoard === 'function') {
    try {
      const fw = wbApi.firmwareReadOnlyForBoard(b);
      if (!fw) return null;
      // The panel is bound to a live runtime + established handshake; stale/pre-handshake INFO never shows identity.
      // 面板绑定 live runtime 与已建立握手；陈旧/握手中 INFO 不显示身份结论。
      return fw.handshakeValid === false ? null : fw;
    } catch {
      // fall through to local derivation
    }
  }
  // Fallback when the flow adapter is absent: require an established handshake state before showing identity.
  // 无 flow 适配器时的回退：必须处于已建立握手状态才显示身份。
  const established = b.state === 'idle' || b.state === 'rejected' || b.state === 'acquiring' || b.state === 'single'
    || b.state === 'starting' || b.state === 'stopping';
  if (!established) return null;
  const info = b.info;
  const id = info.identity;
  const gate = identityGate(info);
  const conflict = b.interfaceConflict ?? null;
  const consistent = gate.code === 'ok' && !conflict;
  return {
    target: id?.target ?? null,
    observed: id?.observed ?? null,
    status: id?.status ?? null,
    layoutId: id?.layoutId ?? null,
    flashKiB: id?.flashKiB ?? null,
    devId: id?.devId ?? null,
    revId: id?.revId ?? null,
    boot: info.boot,
    firmwareVersion: info.firmwareVersion,
    handshakeValid: true,
    identityConsistent: consistent,
    interfaceConflict: Boolean(conflict),
    interfaceConflictRole: conflict?.role ?? null,
    gateCode: conflict ? 'conflict' : gate.code,
    packageStatus: 'not_verified',
    recommendation: consistent ? 'identity_consistent' : 'verify_on_desktop'
  };
});

const fwRecommendationText = computed(() => {
  const fw = firmware.value;
  if (fw?.interfaceConflict) return t('sidebar.firmwarePortConflict');
  return fw && fw.identityConsistent ? t('sidebar.firmwareMatch') : t('sidebar.firmwareMismatch');
});

/** Honest connected-interface description + what the read-only web UI can/cannot do (one interface must not imply flashing). */
/** 如实描述已连接接口与只读网页可做/不可做事项（单接口不得暗示接上两根线即可烧录）。 */
const fwInterfaceNote = computed(() => {
  const b = board.value;
  if (!b || !b.info || !isV11.value) return '';
  const ifaces = Array.isArray(b.interfaces) ? b.interfaces : [];
  const roles = (ifaces.length ? ifaces : [{ role: b.role }]).map((iface) => roleName(iface.role)).join(' + ');
  if (b.sourceKind === 'sim') return t('sidebar.firmwareSimInterfaces', { roles });
  const count = ifaces.length || 1;
  if (count <= 1) return t('sidebar.firmwareConnectedSingle', { roles });
  return t('sidebar.firmwareConnectedDual', { n: count, roles, active: roleName(b.role) });
});

// --- Diagnostics (0x09 profile status + live metrics) / 诊断（0x09 档位状态与实时指标）---
const diagError = ref('');
const diagUpdatedAt = ref<number | null>(null);
const diagRefreshing = ref(false);
const diagTimeText = computed(() => (diagUpdatedAt.value ? new Date(diagUpdatedAt.value).toLocaleTimeString() : ''));
const canDiagRefresh = computed(() => {
  const info = board.value?.info;
  return Boolean(info && canUseProfiles(info));
});

function gateText(code: string): string {
  switch (code) {
    case 'ok': return t('sidebar.diagGate.ok');
    case 'legacy': return t('sidebar.diagGate.legacy');
    case 'unverified': return t('sidebar.diagGate.unverified');
    case 'conflict': return t('sidebar.diagGate.conflict');
    case 'invalid': return t('sidebar.diagGate.invalid');
    case 'layout_unsupported': return t('sidebar.diagGate.layout');
    default: return t('sidebar.diagNoProfile');
  }
}

const diagProblem = computed(() => boardExt()?.profileStatusProblem ?? '');

const diag = computed(() => {
  const b = board.value;
  const ext = boardExt();
  const st = ext?.profileStatus ?? null;
  const gate = b?.info ? identityGate(b.info) : null;
  const fault = b?.statusSnapshot?.fault ?? 0;
  const faultText = fault === 0 ? t('fault.0') : 'fault ' + fault + ' · ' + t('fault.' + fault);
  return {
    profileId: st ? String(st.id) : '—',
    profileN: st ? String(st.n) : '—',
    profileMhz: st ? String(st.actualMhz) : '—',
    matrices: st ? String(st.matricesTotal) : '—',
    discarded: st ? String(st.discardedGroups) : '—',
    invalidPoints: st ? String(st.invalidPoints) : '—',
    txHighWater: st ? String(st.txHighWater) : '—',
    maxConvertUs: st ? String(st.maxConvertUs) : '—',
    rx: (b?.effectiveFps ?? 0).toFixed(1),
    render: (Number(ext?.renderFps) || 0).toFixed(1),
    skipped: String(Number(ext?.displaySkipped) || 0),
    fault,
    faultText,
    gateCode: gate?.code ?? 'legacy',
    gateText: gate ? gateText(gate.code) : '—',
    remote: ext?.profileStatusRemote === true
  };
});

let diagTimer: ReturnType<typeof setTimeout> | null = null;
let diagLastKey = '';

async function doRefreshDiagnostics(): Promise<void> {
  const b = board.value;
  if (!b || !b.info || !canUseProfiles(b.info)) return;
  if (diagRefreshing.value) return;
  diagRefreshing.value = true;
  try {
    if (typeof wbApi.refreshProfileStatus === 'function') {
      await wbApi.refreshProfileStatus(b.id);
      if (board.value?.id === b.id) {
        diagUpdatedAt.value = Date.now();
        diagError.value = '';
      }
    }
  } catch (error) {
    diagError.value = error instanceof Error ? error.message : String(error);
  } finally {
    diagRefreshing.value = false;
  }
}

function scheduleDiagnostics(delay = 140): void {
  const b = board.value;
  if (!b || !b.info || !isV11.value || !canUseProfiles(b.info)) return;
  const key = b.id + '|' + b.state + '|' + (b.session?.sid ?? 0);
  if (key === diagLastKey) return;
  diagLastKey = key;
  if (diagTimer) clearTimeout(diagTimer);
  diagTimer = setTimeout(() => {
    diagTimer = null;
    void doRefreshDiagnostics();
  }, delay);
}

watch(
  () => {
    const b = board.value;
    return b ? b.id + '|' + b.state + '|' + (b.session?.sid ?? 0) : '';
  },
  () => scheduleDiagnostics()
);
watch(
  () => board.value?.id ?? '',
  () => {
    diagUpdatedAt.value = null;
    diagError.value = '';
    scheduleDiagnostics(180);
  }
);

async function onStrategySelect(event: Event): Promise<void> {
  const b = board.value;
  const el = event.target as HTMLSelectElement;
  if (!b) return;
  const next = el.value as AcquisitionStrategy;
  const prev = currentStrategy.value;
  if (next === prev) return;
  let ok = true;
  if (typeof wbApi.selectBoardStrategy === 'function') {
    ok = await wbApi.selectBoardStrategy(b.id, next);
  } else {
    (b as BoardExt).strategy = next;
  }
  await nextTick();
  el.value = currentStrategy.value;
  if (!ok) el.value = prev;
}

function onProfileSelect(event: Event): void {
  const b = board.value;
  const el = event.target as HTMLSelectElement;
  if (!b) return;
  const id = Number(el.value);
  if (!Number.isInteger(id) || id <= 0) {
    el.value = currentProfileId.value !== null ? String(currentProfileId.value) : '';
    return;
  }
  if (typeof wbApi.selectBoardProfile === 'function') wbApi.selectBoardProfile(b.id, id);
  else (b as BoardExt).profileId = id;
  el.value = String(currentProfileId.value ?? id);
}

async function onExperimentalAck(event: Event): Promise<void> {
  const b = board.value;
  const el = event.target as HTMLInputElement;
  if (!b) return;
  const checked = el.checked;
  const strategy = currentStrategy.value;
  if (typeof wbApi.acknowledgeExperimental === 'function') {
    wbApi.acknowledgeExperimental(b.id, strategy, checked);
  } else {
    (b as BoardExt).experimentalAck = checked;
  }
  await nextTick();
  if (el.isConnected) el.checked = Boolean(boardExt()?.experimentalAck);
}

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
  return mode === 1 ? 'B' : mode === 2 ? 'P2' : mode === 3 ? 'F' : mode === 4 ? 'U' : '—';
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
  const strategy = currentStrategy.value;
  if (isV11.value) {
    // Identity gate first: unverified/conflict/invalid/layout block every start (legacy START and START_PROFILE).
    // 身份门禁优先：未验证/冲突/非法/布局不支持时新旧 START 均禁止。
    const gate = identityGate(b.info);
    const gateBlock = identityGateText(gate.code, b.info);
    if (gateBlock) return gateBlock;
    if (strategy === 'high-speed' || strategy === 'extreme') {
      if (!settings.experimentalProfiles) return t('sidebar.block.experimentalOff');
      const entries = boardExt()?.profileEntries ?? profileEntries(b.info);
      const entry = entries.find((e) => classifyProfile(e) === strategy);
      if (!canUseProfiles(b.info) || !entry) {
        return t('sidebar.block.profileMissing', { reason: b.info.profileTableProblem || 'not_announced' });
      }
      if (!boardExt()?.experimentalAck) return t('sidebar.block.experimentalUnacked');
    } else if (strategy === 'precision') {
      if (!canUseProfiles(b.info)) {
        return t('sidebar.block.profileMissing', { reason: b.info.profileTableProblem || 'not_announced' });
      }
      const entries = boardExt()?.profileEntries ?? profileEntries(b.info);
      const pid = boardExt()?.profileId ?? null;
      if (!entries.some((e) => e.id === pid && classifyProfile(e) === 'precision')) return t('sidebar.block.profileMismatch');
    }
    if (typeof wbApi.identityStartBlock === 'function') {
      const block = wbApi.identityStartBlock(b);
      if (block) return t(block.key, block.params);
    }
  }
  if (!b.admissionOk) return errorFor(b) || t('error.modeUnsupported');
  const lowLatency = !isV11.value || strategy === 'low-latency';
  if (lowLatency) {
    if (b.single) {
      const check = validateBoardRate(b, b.rateText, true);
      return check.ok ? '' : t(check.errorKey ?? 'error.capsSingle', check.errorParams);
    }
    if (!rateCheck.value.ok) return t(rateCheck.value.errorKey ?? 'error.rateInvalid', rateCheck.value.errorParams);
  } else if (b.single) {
    // Single reads always use legacy START single; never pretend a merged profile applies. / 单次始终走旧 START 单次。
    return t('error.singleProfileIgnored');
  }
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
  // Drawer-internal action: navigate (the narrow drawer yields via the page watcher); never force-expand.
  openPage('sensors');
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
  if (diagTimer) { clearTimeout(diagTimer); diagTimer = null; }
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
.testid-alias { display: inline-block; width: 2px; height: 2px; flex: 0 0 2px; overflow: hidden; opacity: 0.01; vertical-align: middle; }
.exp-confirm {
  margin-top: 8px;
  padding: 7px 8px;
  border: 1px solid color-mix(in srgb, var(--warn) 40%, var(--border));
  border-radius: var(--radius);
  background: color-mix(in srgb, var(--warn) 8%, var(--panel));
  display: flex;
  flex-direction: column;
  gap: 5px;
  line-height: 1.45;
}
.exp-confirm .check { align-items: flex-start; }
.exp-confirm .check input { margin-top: 2px; }
.exp-warn {
  display: flex;
  align-items: flex-start;
  gap: 5px;
  margin-top: 6px;
  padding: 5px 7px;
  border-radius: var(--radius-sm);
  background: var(--warn-bg);
  color: var(--warn);
  line-height: 1.45;
}
.v11-info-section .side-title-row.mt-10 { margin-top: 10px; }
.fw-panel {
  padding: 7px 8px;
  border: 1px solid var(--border-soft);
  border-radius: var(--radius);
  background: color-mix(in srgb, var(--panel) 55%, transparent);
  line-height: 1.45;
}
.fw-kv { grid-template-columns: max-content minmax(0, 1fr); gap: 3px 10px; font-size: var(--fs-xs); }
.fw-kv dd { margin: 0; overflow-wrap: anywhere; }
.fw-rec {
  display: flex;
  gap: 5px;
  align-items: flex-start;
  margin-top: 7px;
  padding: 5px 7px;
  border-radius: var(--radius-sm);
  line-height: 1.45;
  font-size: var(--fs-xs);
}
.fw-rec.ok { color: var(--ok); background: color-mix(in srgb, var(--ok) 10%, transparent); }
.fw-rec.warn { color: var(--warn); background: var(--warn-bg); }
.diag-grid { display: flex; flex-direction: column; gap: 2px; }
.diag-row { display: flex; justify-content: space-between; gap: 8px; font-size: var(--fs-xs); line-height: 1.5; }
.diag-row > span:first-child { color: var(--weak); flex: 0 0 auto; }
.diag-row > span:last-child { text-align: right; overflow-wrap: anywhere; min-width: 0; }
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
