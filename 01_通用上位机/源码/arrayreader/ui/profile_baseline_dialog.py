"""ZH: 12 复修 · 线阻/无载基线/临时调零独立对话框（不修改 mainwindow/sensor_profile_ui/host）。
    用户路径：逐行/逐列编辑端到端线阻（仅记录、未补偿）→ 另存/恢复/撤销 R₀ 基线（范围、逐点或显式无载当前帧）
    → 临时调零（当前帧或手动偏移）/撤销（仅派生压力，不写设备、不扣线阻、不写 R₀；录制/CSV 快照冻结并标注）。
    EN: 12 rework · standalone line-resistance / zero-load-baseline / temporary-tare dialog (never edits mainwindow,
    sensor_profile_ui or host). User path: per-row/per-col end-to-end line resistance (record only, uncompensated) →
    save/restore/remove R₀ baseline (range, per-point or explicit no-load current frame) → temporary tare (current
    frame or manual offset) / undo (derived pressure only; no device write, no line-R subtraction, no R₀ change;
    recording/CSV snapshots frozen and annotated).
"""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any, Mapping

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QRadioButton, QScrollArea, QSizePolicy,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from arrayreader import sensor_library as SL
from arrayreader import sensor_profiles as SP
from arrayreader.i18n import tr as _i18n_tr


def _t(key: str, /, **params) -> str:
    return str(_i18n_tr(key, **params))


def _fmt_num(value, digits: int = 3) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return "—"
    text = f"{num:.{digits}f}".rstrip("0").rstrip(".")
    return text or "0"


class ProfileBaselineDialog(QDialog):
    """ZH: 线阻/无载基线/临时调零完整用户路径对话框。通过现有 ProfileController（或带 manager/library/host/active_key 的适配对象）操作，
    所有业务经 ProfileSessionManager 原子更新库、活动快照与宿主；不直接写设备、不改曲线点/原始帧。
    EN: Complete user-path dialog for line resistance / zero-load baseline / temporary tare. Operates through the
    existing ProfileController (or adapter with manager/library/host/active_key); all business goes through
    ProfileSessionManager atomically updating library, active snapshot and host; never writes devices or changes
    curve points/raw frames."""

    changed = Signal()
    message = Signal(str, str)

    def __init__(self, controller, parent=None, *, board_key: str | None = None):
        super().__init__(parent)
        self.controller = controller
        self.manager = controller.manager
        self.library = getattr(controller, "library", None) or getattr(self.manager, "lib", None)
        self.host = getattr(controller, "host", None) or getattr(self.manager, "host", None)
        self.board_key = board_key
        self._key = board_key
        self._target = None
        self._conn = None
        self._dev = None
        self._snap = None
        self._baseline_ids: list[str] = []
        self._baseline_preview: dict | None = None
        self._tare_preview: dict | None = None
        self.last_outcome = None
        self.setObjectName("profileBaselineDialog")
        self.setWindowTitle(_t("ui.profile.baseline.title"))
        self.resize(1000, 800)
        self._build()
        self.retranslate_ui()
        self.refresh()

    # ------------------------------------------------------------------ build
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)
        self.title = QLabel("")
        self.title.setObjectName("heading")
        self.title.setWordWrap(True)
        root.addWidget(self.title)
        self.board_label = QLabel("")
        self.board_label.setObjectName("baselineHeaderLabel")
        self.board_label.setWordWrap(True)
        root.addWidget(self.board_label)
        self.policy_label = QLabel("")
        self.policy_label.setObjectName("baselinePolicyLabel")
        self.policy_label.setWordWrap(True)
        self.policy_label.setStyleSheet("color: #475569;")
        root.addWidget(self.policy_label)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("baselineTabs")
        self.line_tab = self._build_line_tab()
        self.baseline_tab = self._build_baseline_tab()
        self.tare_tab = self._build_tare_tab()
        self.tabs.addTab(self.line_tab, "")
        self.tabs.addTab(self.baseline_tab, "")
        self.tabs.addTab(self.tare_tab, "")
        root.addWidget(self.tabs, 1)
        self.message_label = QLabel("")
        self.message_label.setObjectName("baselineMessageLabel")
        self.message_label.setWordWrap(True)
        self.message_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.message_label)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.close_btn = QPushButton("")
        self.close_btn.setObjectName("closeBaselineButton")
        self.close_btn.clicked.connect(self.close)
        bottom.addWidget(self.close_btn)
        root.addLayout(bottom)

    def _build_line_tab(self) -> QWidget:
        page = QWidget()
        page.setObjectName("lineResistanceTab")
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(6)
        self.line_state_label = QLabel("")
        self.line_state_label.setObjectName("lineResistanceStateLabel")
        self.line_state_label.setWordWrap(True)
        v.addWidget(self.line_state_label)
        self.line_hint_label = QLabel("")
        self.line_hint_label.setObjectName("lineResistanceHintLabel")
        self.line_hint_label.setWordWrap(True)
        self.line_hint_label.setStyleSheet("color: #475569;")
        v.addWidget(self.line_hint_label)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        self.line_method_label = QLabel("")
        self.line_terminals_label = QLabel("")
        self.line_source_label = QLabel("")
        self.line_note_label = QLabel("")
        self.line_method_edit = QLineEdit()
        self.line_method_edit.setObjectName("lineMethodEdit")
        self.line_terminals_edit = QLineEdit()
        self.line_terminals_edit.setObjectName("lineTerminalsEdit")
        self.line_source_edit = QLineEdit()
        self.line_source_edit.setObjectName("lineSourceEdit")
        self.line_note_edit = QLineEdit()
        self.line_note_edit.setObjectName("lineNoteEdit")
        form.addRow(self.line_method_label, self.line_method_edit)
        form.addRow(self.line_terminals_label, self.line_terminals_edit)
        form.addRow(self.line_source_label, self.line_source_edit)
        form.addRow(self.line_note_label, self.line_note_edit)
        v.addLayout(form)
        self.line_subtabs = QTabWidget()
        self.line_subtabs.setObjectName("lineSubTabs")
        self.rows_table = self._make_line_table("lineRowsTable")
        self.cols_table = self._make_line_table("lineColsTable")
        self.line_subtabs.addTab(self.rows_table, "")
        self.line_subtabs.addTab(self.cols_table, "")
        v.addWidget(self.line_subtabs, 1)
        btns = QHBoxLayout()
        self.fill20_btn = QPushButton("")
        self.fill20_btn.setObjectName("fill20Button")
        self.fill20_btn.clicked.connect(lambda: self.fill_lines(20.0))
        btns.addWidget(self.fill20_btn)
        self.fill_unknown_btn = QPushButton("")
        self.fill_unknown_btn.setObjectName("fillUnknownButton")
        self.fill_unknown_btn.clicked.connect(self.fill_lines_unknown)
        btns.addWidget(self.fill_unknown_btn)
        btns.addStretch(1)
        self.clear_line_btn = QPushButton("")
        self.clear_line_btn.setObjectName("clearLineResistancesButton")
        self.clear_line_btn.clicked.connect(self.clear_line_resistances)
        btns.addWidget(self.clear_line_btn)
        self.save_line_btn = QPushButton("")
        self.save_line_btn.setObjectName("saveLineResistancesButton")
        self.save_line_btn.setProperty("role", "primary")
        self.save_line_btn.clicked.connect(self.save_line_resistances)
        btns.addWidget(self.save_line_btn)
        v.addLayout(btns)
        self.line_save_status = QLabel("")
        self.line_save_status.setObjectName("lineSaveStatusLabel")
        self.line_save_status.setWordWrap(True)
        v.addWidget(self.line_save_status)
        return page

    def _make_line_table(self, object_name: str) -> QTableWidget:
        table = QTableWidget(0, 5)
        table.setObjectName(object_name)
        table.setSelectionBehavior(QTableWidget.SelectRows)
        table.setEditTriggers(QTableWidget.NoEditTriggers)
        table.verticalHeader().setVisible(False)
        table.setMinimumHeight(260)
        return table

    def _build_baseline_tab(self) -> QWidget:
        page = QWidget()
        page.setObjectName("baselineTab")
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(6)
        self.baseline_state_label = QLabel("")
        self.baseline_state_label.setObjectName("baselineStateLabel")
        self.baseline_state_label.setWordWrap(True)
        v.addWidget(self.baseline_state_label)
        self.baseline_hint_label = QLabel("")
        self.baseline_hint_label.setObjectName("baselineHintLabel")
        self.baseline_hint_label.setWordWrap(True)
        self.baseline_hint_label.setStyleSheet("color: #475569;")
        v.addWidget(self.baseline_hint_label)
        self.baseline_table = QTableWidget(0, 6)
        self.baseline_table.setObjectName("baselineVersionTable")
        self.baseline_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.baseline_table.setSelectionMode(QTableWidget.SingleSelection)
        self.baseline_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.baseline_table.verticalHeader().setVisible(False)
        self.baseline_table.setMinimumHeight(150)
        self.baseline_table.itemSelectionChanged.connect(self._baseline_selection_changed)
        v.addWidget(self.baseline_table, 1)
        vbtns = QHBoxLayout()
        self.restore_baseline_btn = QPushButton("")
        self.restore_baseline_btn.setObjectName("restoreBaselineButton")
        self.restore_baseline_btn.clicked.connect(lambda: self.restore_baseline())
        vbtns.addWidget(self.restore_baseline_btn)
        self.remove_baseline_btn = QPushButton("")
        self.remove_baseline_btn.setObjectName("removeBaselineButton")
        self.remove_baseline_btn.clicked.connect(lambda: self.remove_baseline())
        vbtns.addWidget(self.remove_baseline_btn)
        vbtns.addStretch(1)
        v.addLayout(vbtns)
        save_group = QGroupBox("")
        self.baseline_save_group = save_group
        fv = QVBoxLayout(save_group)
        self.baseline_from_frame_check = QCheckBox("")
        self.baseline_from_frame_check.setObjectName("baselineFromFrameCheck")
        self.baseline_from_frame_check.toggled.connect(self._baseline_mode_changed)
        fv.addWidget(self.baseline_from_frame_check)
        range_row = QHBoxLayout()
        self.baseline_min_label = QLabel("")
        range_row.addWidget(self.baseline_min_label)
        self.baseline_min_spin = QDoubleSpinBox()
        self.baseline_min_spin.setObjectName("baselineMinSpin")
        self.baseline_min_spin.setRange(0.0, 1e9)
        self.baseline_min_spin.setDecimals(2)
        self.baseline_min_spin.setValue(90000.0)
        range_row.addWidget(self.baseline_min_spin)
        self.baseline_max_label = QLabel("")
        range_row.addWidget(self.baseline_max_label)
        self.baseline_max_spin = QDoubleSpinBox()
        self.baseline_max_spin.setObjectName("baselineMaxSpin")
        self.baseline_max_spin.setRange(0.0, 1e9)
        self.baseline_max_spin.setDecimals(2)
        self.baseline_max_spin.setValue(110000.0)
        range_row.addWidget(self.baseline_max_spin)
        self.baseline_preview_btn = QPushButton("")
        self.baseline_preview_btn.setObjectName("baselinePreviewButton")
        self.baseline_preview_btn.clicked.connect(self.preview_baseline)
        range_row.addWidget(self.baseline_preview_btn)
        range_row.addStretch(1)
        fv.addLayout(range_row)
        self.baseline_preview_label = QLabel("")
        self.baseline_preview_label.setObjectName("baselinePreviewLabel")
        self.baseline_preview_label.setWordWrap(True)
        fv.addWidget(self.baseline_preview_label)
        meta_form = QFormLayout()
        self.baseline_label_label = QLabel("")
        self.baseline_applicability_label = QLabel("")
        self.baseline_label_edit = QLineEdit()
        self.baseline_label_edit.setObjectName("baselineLabelEdit")
        self.baseline_applicability_edit = QLineEdit()
        self.baseline_applicability_edit.setObjectName("baselineApplicabilityEdit")
        meta_form.addRow(self.baseline_label_label, self.baseline_label_edit)
        meta_form.addRow(self.baseline_applicability_label, self.baseline_applicability_edit)
        fv.addLayout(meta_form)
        self.baseline_explicit_check = QCheckBox("")
        self.baseline_explicit_check.setObjectName("baselineExplicitCheck")
        fv.addWidget(self.baseline_explicit_check)
        save_btns = QHBoxLayout()
        save_btns.addStretch(1)
        self.save_baseline_btn = QPushButton("")
        self.save_baseline_btn.setObjectName("saveBaselineButton")
        self.save_baseline_btn.setProperty("role", "primary")
        self.save_baseline_btn.clicked.connect(self._save_baseline_clicked)
        save_btns.addWidget(self.save_baseline_btn)
        fv.addLayout(save_btns)
        v.addWidget(save_group)
        self.baseline_save_status = QLabel("")
        self.baseline_save_status.setObjectName("baselineSaveStatusLabel")
        self.baseline_save_status.setWordWrap(True)
        v.addWidget(self.baseline_save_status)
        return page

    def _build_tare_tab(self) -> QWidget:
        page = QWidget()
        page.setObjectName("tareTab")
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(6)
        self.tare_state_label = QLabel("")
        self.tare_state_label.setObjectName("tareStateLabel")
        self.tare_state_label.setWordWrap(True)
        v.addWidget(self.tare_state_label)
        self.tare_hint_label = QLabel("")
        self.tare_hint_label.setObjectName("tareHintLabel")
        self.tare_hint_label.setWordWrap(True)
        self.tare_hint_label.setStyleSheet("color: #475569;")
        v.addWidget(self.tare_hint_label)
        mode_group = QGroupBox("")
        self.tare_mode_group = mode_group
        mv = QVBoxLayout(mode_group)
        self._tare_mode_btns = QButtonGroup(self)
        self.tare_current_radio = QRadioButton("")
        self.tare_current_radio.setObjectName("tareCurrentRadio")
        self.tare_current_radio.setChecked(True)
        self.tare_manual_radio = QRadioButton("")
        self.tare_manual_radio.setObjectName("tareManualRadio")
        self._tare_mode_btns.addButton(self.tare_current_radio, 0)
        self._tare_mode_btns.addButton(self.tare_manual_radio, 1)
        self.tare_current_radio.toggled.connect(self._tare_mode_changed)
        mv.addWidget(self.tare_current_radio)
        mv.addWidget(self.tare_manual_radio)
        offset_row = QHBoxLayout()
        offset_row.addSpacing(20)
        self.tare_offset_spin = QDoubleSpinBox()
        self.tare_offset_spin.setObjectName("tareOffsetSpin")
        self.tare_offset_spin.setRange(-1000000.0, 1000000.0)
        self.tare_offset_spin.setDecimals(3)
        self.tare_offset_spin.setSuffix(" kPa")
        offset_row.addWidget(self.tare_offset_spin)
        self.tare_preview_btn = QPushButton("")
        self.tare_preview_btn.setObjectName("tarePreviewButton")
        self.tare_preview_btn.clicked.connect(self.preview_tare)
        offset_row.addWidget(self.tare_preview_btn)
        offset_row.addStretch(1)
        mv.addLayout(offset_row)
        self.tare_preview_label = QLabel("")
        self.tare_preview_label.setObjectName("tarePreviewLabel")
        self.tare_preview_label.setWordWrap(True)
        mv.addWidget(self.tare_preview_label)
        label_row = QHBoxLayout()
        label_row.addSpacing(20)
        self.tare_label_label = QLabel("")
        label_row.addWidget(self.tare_label_label)
        self.tare_label_edit = QLineEdit()
        self.tare_label_edit.setObjectName("tareLabelEdit")
        label_row.addWidget(self.tare_label_edit, 1)
        mv.addLayout(label_row)
        self.tare_explicit_check = QCheckBox("")
        self.tare_explicit_check.setObjectName("tareExplicitCheck")
        mv.addWidget(self.tare_explicit_check)
        btns = QHBoxLayout()
        btns.addStretch(1)
        self.undo_tare_btn = QPushButton("")
        self.undo_tare_btn.setObjectName("undoTareButton")
        self.undo_tare_btn.clicked.connect(self.undo_tare)
        btns.addWidget(self.undo_tare_btn)
        self.apply_tare_btn = QPushButton("")
        self.apply_tare_btn.setObjectName("applyTareButton")
        self.apply_tare_btn.setProperty("role", "primary")
        self.apply_tare_btn.clicked.connect(self._apply_tare_clicked)
        btns.addWidget(self.apply_tare_btn)
        mv.addLayout(btns)
        v.addWidget(mode_group)
        self.tare_save_status = QLabel("")
        self.tare_save_status.setObjectName("tareSaveStatusLabel")
        self.tare_save_status.setWordWrap(True)
        v.addWidget(self.tare_save_status)
        v.addStretch(1)
        return page

    # ------------------------------------------------------------------ labels / i18n
    def retranslate_ui(self):
        self.setWindowTitle(_t("ui.profile.baseline.title"))
        self.title.setText(_t("ui.profile.baseline.title"))
        self.policy_label.setText(_t("ui.profile.baseline.policy"))
        self.tabs.setTabText(0, _t("ui.profile.baseline.tab.line"))
        self.tabs.setTabText(1, _t("ui.profile.baseline.tab.baseline"))
        self.tabs.setTabText(2, _t("ui.profile.baseline.tab.tare"))
        self.line_subtabs.setTabText(0, _t("ui.profile.baseline.line.rows_tab"))
        self.line_subtabs.setTabText(1, _t("ui.profile.baseline.line.cols_tab"))
        self.line_method_label.setText(_t("ui.profile.baseline.line.method"))
        self.line_terminals_label.setText(_t("ui.profile.baseline.line.terminals"))
        self.line_source_label.setText(_t("ui.profile.baseline.line.source"))
        self.line_note_label.setText(_t("ui.profile.baseline.line.note"))
        self.line_method_edit.setPlaceholderText(_t("ui.profile.baseline.line.method_ph"))
        self.line_terminals_edit.setPlaceholderText(_t("ui.profile.baseline.line.terminals_ph"))
        self.line_source_edit.setPlaceholderText(_t("ui.profile.baseline.line.source_ph"))
        self.line_note_edit.setPlaceholderText(_t("ui.profile.baseline.line.note_ph"))
        self.line_hint_label.setText(_t("ui.profile.baseline.line.hint"))
        self.rows_table.setHorizontalHeaderLabels([
            _t("ui.profile.baseline.col.line"), _t("ui.profile.baseline.col.state"),
            _t("ui.profile.baseline.col.ohm"), _t("ui.profile.baseline.col.method"),
            _t("ui.profile.baseline.col.terminals")])
        self.cols_table.setHorizontalHeaderLabels([
            _t("ui.profile.baseline.col.line"), _t("ui.profile.baseline.col.state"),
            _t("ui.profile.baseline.col.ohm"), _t("ui.profile.baseline.col.method"),
            _t("ui.profile.baseline.col.terminals")])
        self.fill20_btn.setText(_t("ui.profile.baseline.line.fill20"))
        self.fill_unknown_btn.setText(_t("ui.profile.baseline.line.fill_unknown"))
        self.clear_line_btn.setText(_t("ui.profile.baseline.line.clear"))
        self.save_line_btn.setText(_t("ui.profile.baseline.line.save"))
        self.baseline_hint_label.setText(_t("ui.profile.baseline.baseline.hint"))
        self.baseline_table.setHorizontalHeaderLabels([
            _t("ui.profile.baseline.col.label"), _t("ui.profile.baseline.col.version_id"),
            _t("ui.profile.baseline.col.acquired"), _t("ui.profile.baseline.col.range"),
            _t("ui.profile.baseline.col.source"), _t("ui.profile.baseline.col.active")])
        self.restore_baseline_btn.setText(_t("ui.profile.baseline.baseline.restore"))
        self.remove_baseline_btn.setText(_t("ui.profile.baseline.baseline.remove"))
        self.baseline_save_group.setTitle(_t("ui.profile.baseline.baseline.save_group"))
        self.baseline_min_label.setText(_t("ui.profile.baseline.baseline.min"))
        self.baseline_max_label.setText(_t("ui.profile.baseline.baseline.max"))
        self.baseline_label_label.setText(_t("ui.profile.baseline.field.label"))
        self.baseline_applicability_label.setText(_t("ui.profile.baseline.field.applicability"))
        self.baseline_from_frame_check.setText(_t("ui.profile.baseline.baseline.from_frame"))
        self.baseline_preview_btn.setText(_t("ui.profile.baseline.baseline.preview"))
        self.baseline_label_edit.setPlaceholderText(_t("ui.profile.baseline.baseline.label_ph"))
        self.baseline_applicability_edit.setPlaceholderText(_t("ui.profile.baseline.baseline.applicability_ph"))
        self.baseline_explicit_check.setText(_t("ui.profile.baseline.baseline.explicit"))
        self.save_baseline_btn.setText(_t("ui.profile.baseline.baseline.save"))
        self.tare_hint_label.setText(_t("ui.profile.baseline.tare.hint"))
        self.tare_label_label.setText(_t("ui.profile.baseline.field.label"))
        self.tare_mode_group.setTitle(_t("ui.profile.baseline.tare.mode_group"))
        self.tare_current_radio.setText(_t("ui.profile.baseline.tare.current"))
        self.tare_manual_radio.setText(_t("ui.profile.baseline.tare.manual"))
        self.tare_preview_btn.setText(_t("ui.profile.baseline.tare.preview"))
        self.tare_label_edit.setPlaceholderText(_t("ui.profile.baseline.tare.label_ph"))
        self.tare_explicit_check.setText(_t("ui.profile.baseline.tare.explicit"))
        self.undo_tare_btn.setText(_t("ui.profile.baseline.tare.undo"))
        self.apply_tare_btn.setText(_t("ui.profile.baseline.tare.apply"))
        self.close_btn.setText(_t("ui.profile.baseline.close"))
        if self._dev is not None:
            self._populate_lines(self._dev)
            self._refresh_baseline(self._dev)
        self.line_subtabs.setTabText(0, _t("ui.profile.baseline.line.rows_tab"))
        self.line_subtabs.setTabText(1, _t("ui.profile.baseline.line.cols_tab"))
        self._refresh_header()
        self._refresh_tare()
        self._retranslate_table_row_widgets()

    def _retranslate_table_row_widgets(self):
        # Re-label per-line method/terminals placeholders and state combos after language change.
        for group, table in (("rows", self.rows_table), ("cols", self.cols_table)):
            for row in range(table.rowCount()):
                combo = table.cellWidget(row, 1)
                if combo is not None:
                    combo.blockSignals(True)
                    combo.setItemText(0, _t("ui.profile.baseline.state.unknown"))
                    combo.setItemText(1, _t("ui.profile.baseline.state.measured"))
                    combo.blockSignals(False)
                for col in (3, 4):
                    edit = table.cellWidget(row, col)
                    if isinstance(edit, QLineEdit):
                        edit.setPlaceholderText(_t("ui.profile.baseline.line.method_ph") if col == 3 else _t("ui.profile.baseline.line.terminals_ph"))

    # ------------------------------------------------------------------ resolve / refresh
    def _resolve_key(self):
        return self.board_key or self.controller.active_key()

    def _set_message(self, text: str, *, error: bool = False):
        self.message_label.setText(text or "")
        self.message_label.setStyleSheet("color: #b91c1c;" if error else "color: #166534;")
        if text:
            self.message.emit("warn" if error else "info", text)

    def _error_text(self, out) -> str:
        "ZH: 把宿主/原子应用的失败统一显示为“应用失败，未更改本板配置：<原因>”，同时保留原始原因。 EN: Show host/atomic apply failures uniformly as “Apply failed; board configuration was not changed: <reason>” while keeping the raw reason."
        msg = str(getattr(out, "message", "") or getattr(out, "code", "") or "")
        code = str(getattr(out, "code", "") or "")
        if code in ("apply_failed", "clear_failed", "tare_failed"):
            return _t("sensor.profile.baseline.apply_failed", _0=msg)
        return msg

    def refresh(self):
        key = self._resolve_key()
        self._key = key
        self._target = self.manager.target(key) if key else None
        self._conn = self.manager._conns.get(key) if key else None
        self._dev = None
        self._snap = None
        if self._target is not None and self._conn is not None:
            did = self._conn.active_device_id or ""
            if not did and isinstance(self._conn.active_snapshot, Mapping):
                did = str((self._conn.active_snapshot.get("profile") or {}).get("device_id") or "")
            if did:
                self._dev = self.library.get_device(did) if self.library is not None else None
            if self._conn.active_snapshot is not None:
                self._snap = copy.deepcopy(self._conn.active_snapshot)
            elif self._dev is not None:
                try:
                    self._snap = self.manager.frozen_snapshot_for(key)
                except Exception:
                    self._snap = None
        self._refresh_header()
        has_dev = self._dev is not None and self._target is not None
        self.tabs.setTabEnabled(0, has_dev)
        self.tabs.setTabEnabled(1, has_dev)
        has_curve = bool(self._snap and self._snap.get("curve"))
        self.tabs.setTabEnabled(2, bool(has_dev and has_curve))
        if has_dev:
            self._populate_lines(self._dev)
            self._refresh_baseline(self._dev)
        else:
            self.rows_table.setRowCount(0)
            self.cols_table.setRowCount(0)
            self.baseline_table.setRowCount(0)
            self._baseline_ids = []
            self.line_state_label.setText(_t("ui.profile.baseline.no_sample"))
            self.baseline_state_label.setText(_t("ui.profile.baseline.no_sample"))
        self._refresh_tare()

    def _refresh_header(self):
        key = self._key
        if not key or self._target is None or self._conn is None:
            self.board_label.setText(_t("ui.profile.baseline.no_board"))
            return
        prof = (self._snap or {}).get("profile") or {}
        if self._dev is None or not prof.get("short_code"):
            self.board_label.setText(_t("ui.profile.baseline.header_board", _0=self._target.label) + "  " + _t("ui.profile.baseline.header_sample_none"))
            return
        curve = (self._snap or {}).get("curve")
        curve_txt = (_t("ui.profile.curve.version", _0=((self._snap or {}).get("derived") or {}).get("curve_version", ""))
                     if curve else _t("ui.profile.curve.resistance_only"))
        rows = prof.get("rows") or "?"
        cols = prof.get("cols") or "?"
        self.board_label.setText(
            _t("ui.profile.baseline.header_board", _0=self._target.label) + "  " +
            _t("ui.profile.baseline.header_sample", _0=prof.get("short_code"), _1=prof.get("name") or "", _2=rows, _3=cols) + "  " +
            _t("ui.profile.baseline.header_curve", _0=curve_txt))

    def _populate_lines(self, dev: SL.Device):
        rows_n = self._sensor_size(dev, 0)
        cols_n = self._sensor_size(dev, 1)
        doc = dev.line_resistances or {}
        rows_entries = {int(e["line"]): e for e in (doc.get("rows") or []) if isinstance(e, Mapping) and e.get("line")}
        cols_entries = {int(e["line"]): e for e in (doc.get("cols") or []) if isinstance(e, Mapping) and e.get("line")}
        if doc.get("method"):
            self.line_method_edit.setText(str(doc.get("method") or ""))
        if doc.get("terminals"):
            self.line_terminals_edit.setText(str(doc.get("terminals") or ""))
        if doc.get("source"):
            self.line_source_edit.setText(str(doc.get("source") or ""))
        if doc.get("note"):
            self.line_note_edit.setText(str(doc.get("note") or ""))
        self._populate_line_table(self.rows_table, rows_n, rows_entries, "R")
        self._populate_line_table(self.cols_table, cols_n, cols_entries, "C")
        self.line_state_label.setText(self._line_state_text(dev))
        lr = dev.line_resistances or {}
        if lr.get("state") == "recorded":
            self.line_save_status.setText(_t("ui.profile.baseline.line.status_recorded", _0=len(lr.get("rows") or []), _1=len(lr.get("cols") or [])))
        else:
            self.line_save_status.setText(_t("ui.profile.baseline.line.status_unknown"))
        self._update_line_buttons()

    def _sensor_size(self, dev: SL.Device, axis: int) -> int:
        val = dev.array_rows if axis == 0 else dev.array_cols
        if not val:
            prof = (self._snap or {}).get("profile") or {}
            val = prof.get("rows") if axis == 0 else prof.get("cols")
        if not val:
            geom = (self._snap or {}).get("geometry") or {}
            val = geom.get("sensor_rows") if axis == 0 else geom.get("sensor_cols")
        try:
            return max(0, int(val or 0))
        except (TypeError, ValueError):
            return 0

    def _populate_line_table(self, table: QTableWidget, count: int, entries: Mapping, prefix: str):
        table.setRowCount(count)
        for i in range(1, count + 1):
            row = i - 1
            label = QTableWidgetItem(f"{prefix}{i}")
            label.setFlags(label.flags() & ~Qt.ItemIsEditable)
            table.setItem(row, 0, label)
            combo = QTableWidgetItem()
            combo.setFlags(combo.flags() & ~Qt.ItemIsEditable)
            table.setItem(row, 1, combo)
            status = QComboBox()
            status.setObjectName("lineStatusCombo")
            status.addItem(_t("ui.profile.baseline.state.unknown"), "unknown")
            status.addItem(_t("ui.profile.baseline.state.measured"), "measured")
            entry = entries.get(i)
            spin = QDoubleSpinBox()
            spin.setObjectName("lineOhmSpin")
            spin.setRange(0.0, 1e9)
            spin.setDecimals(3)
            spin.setSuffix(" Ω")
            spin.setValue(float(entry.get("ohm", 20.0)) if entry else 20.0)
            spin.setEnabled(entry is not None)
            status.setCurrentIndex(1 if entry is not None else 0)
            status.currentIndexChanged.connect(lambda _idx, s=spin, c=status: s.setEnabled(c.currentData() == "measured"))
            table.setCellWidget(row, 1, status)
            table.setCellWidget(row, 2, spin)
            m_edit = QLineEdit(str(entry.get("method") or "") if entry else "")
            m_edit.setObjectName("lineRowMethodEdit" if prefix == "R" else "lineColMethodEdit")
            m_edit.setPlaceholderText(_t("ui.profile.baseline.line.method_ph"))
            table.setCellWidget(row, 3, m_edit)
            t_edit = QLineEdit(str(entry.get("terminals") or "") if entry else "")
            t_edit.setObjectName("lineRowTerminalsEdit" if prefix == "R" else "lineColTerminalsEdit")
            t_edit.setPlaceholderText(_t("ui.profile.baseline.line.terminals_ph"))
            table.setCellWidget(row, 4, t_edit)
        table.resizeColumnsToContents()
        table.setColumnWidth(3, max(table.columnWidth(3), 120))
        table.setColumnWidth(4, max(table.columnWidth(4), 140))

    def _line_state_text(self, dev: SL.Device) -> str:
        lr = dev.line_resistances or {}
        if lr.get("state") == "recorded":
            return _t("ui.profile.baseline.line.state_recorded", _0=len(lr.get("rows") or []), _1=len(lr.get("cols") or []))
        return _t("ui.profile.baseline.line.state_unknown")

    def _update_line_buttons(self):
        has = self._dev is not None
        self.save_line_btn.setEnabled(has)
        self.clear_line_btn.setEnabled(has and bool((self._dev.line_resistances or {}).get("state") == "recorded"))
        self.fill20_btn.setEnabled(has)
        self.fill_unknown_btn.setEnabled(has)

    # ---- line R operations (tests + UI) ----
    def _line_table(self, group: str) -> QTableWidget:
        return self.rows_table if group in ("rows", "row", "R", "r") else self.cols_table

    def set_line_value(self, group: str, line: int, ohm: float | None = None, *, measured: bool = True,
                       method: str = "", terminals: str = ""):
        "ZH: 测试/程序化逐线编辑入口：group=rows|cols，line 1 基；measured=False 表示未测。 EN: Programmatic per-line edit helper: group=rows|cols, 1-based line; measured=False means unknown."""
        table = self._line_table(group)
        row = int(line) - 1
        if row < 0 or row >= table.rowCount():
            raise IndexError("line out of range")
        combo = table.cellWidget(row, 1)
        spin = table.cellWidget(row, 2)
        m_edit = table.cellWidget(row, 3)
        t_edit = table.cellWidget(row, 4)
        combo.blockSignals(True)
        combo.setCurrentIndex(1 if measured else 0)
        combo.blockSignals(False)
        spin.setEnabled(bool(measured))
        if measured and ohm is not None:
            spin.setValue(float(ohm))
        if method:
            m_edit.setText(str(method))
        if terminals:
            t_edit.setText(str(terminals))

    def line_values(self) -> dict:
        "ZH: 读取界面当前逐线编辑值（用于断言）。 EN: Read current per-line edit values from the UI (for assertions)."""
        out = {"rows": {}, "cols": {}}
        for group, table in (("rows", self.rows_table), ("cols", self.cols_table)):
            for row in range(table.rowCount()):
                combo = table.cellWidget(row, 1)
                spin = table.cellWidget(row, 2)
                m_edit = table.cellWidget(row, 3)
                t_edit = table.cellWidget(row, 4)
                if combo is not None and combo.currentData() == "measured":
                    out[group][row + 1] = {"ohm": float(spin.value()), "method": m_edit.text().strip(),
                                            "terminals": t_edit.text().strip()}
        return out

    def _line_entries(self, group: str) -> list[dict]:
        table = self._line_table(group)
        entries = []
        for row in range(table.rowCount()):
            combo = table.cellWidget(row, 1)
            spin = table.cellWidget(row, 2)
            m_edit = table.cellWidget(row, 3)
            t_edit = table.cellWidget(row, 4)
            if combo is not None and combo.currentData() == "measured":
                entries.append({"line": row + 1, "ohm": float(spin.value()),
                                "method": m_edit.text().strip(), "terminals": t_edit.text().strip()})
        return entries

    def fill_lines(self, ohm: float = 20.0):
        for group, table in (("rows", self.rows_table), ("cols", self.cols_table)):
            for row in range(table.rowCount()):
                combo = table.cellWidget(row, 1)
                spin = table.cellWidget(row, 2)
                combo.blockSignals(True)
                combo.setCurrentIndex(1)
                combo.blockSignals(False)
                spin.setValue(float(ohm))
                spin.setEnabled(True)

    def fill_lines_unknown(self):
        for table in (self.rows_table, self.cols_table):
            for row in range(table.rowCount()):
                combo = table.cellWidget(row, 1)
                spin = table.cellWidget(row, 2)
                combo.blockSignals(True)
                combo.setCurrentIndex(0)
                combo.blockSignals(False)
                spin.setEnabled(False)

    def save_line_resistances(self):
        self.last_outcome = None
        if self._dev is None:
            self._set_message(_t("ui.profile.baseline.no_sample"), error=True)
            return None
        rows = self._line_entries("rows")
        cols = self._line_entries("cols")
        if not rows and not cols:
            self._set_message(_t("sensor.profile.baseline.line_data_required"), error=True)
            return None
        out = self.manager.update_line_resistances(
            self._key, rows=rows, cols=cols,
            method=self.line_method_edit.text().strip(), terminals=self.line_terminals_edit.text().strip(),
            source=self.line_source_edit.text().strip(), note=self.line_note_edit.text().strip())
        self.last_outcome = out
        if out.ok:
            self._set_message(_t("ui.profile.baseline.line.saved", _0=len(rows), _1=len(cols)))
            self._after_mutation()
        else:
            self._set_message(self._error_text(out), error=True)
        return out

    def clear_line_resistances(self):
        self.last_outcome = None
        if self._dev is None:
            self._set_message(_t("ui.profile.baseline.no_sample"), error=True)
            return None
        out = self.manager.clear_line_resistances(self._key)
        self.last_outcome = out
        if out.ok:
            self._set_message(_t("ui.profile.baseline.line.cleared"))
            for edit in (self.line_method_edit, self.line_terminals_edit, self.line_source_edit, self.line_note_edit):
                edit.setText("")
            self._after_mutation()
        else:
            self._set_message(self._error_text(out), error=True)
        return out

    # ---- zero-load baseline ----
    def _refresh_baseline(self, dev: SL.Device):
        zl = dev.zero_load or {}
        versions = [v for v in (zl.get("versions") or []) if isinstance(v, Mapping)]
        active_id = str(zl.get("active_version_id") or "")
        self._baseline_ids = [str(v.get("version_id") or "") for v in versions]
        if zl.get("state") == "recorded":
            active = next((v for v in versions if v.get("version_id") == active_id), None)
            self.baseline_state_label.setText(_t("ui.profile.baseline.baseline.state_recorded",
                                                  _0=len(versions), _1=(active or {}).get("label") or (active or {}).get("version_id") or "—"))
            self.baseline_save_status.setText(_t("ui.profile.baseline.baseline.status_recorded",
                                                 _0=(active or {}).get("label") or (active or {}).get("version_id") or "—",
                                                 _1=len(versions)))
        else:
            self.baseline_state_label.setText(_t("ui.profile.baseline.baseline.state_unknown"))
            self.baseline_save_status.setText(_t("ui.profile.baseline.baseline.status_unknown"))
        self.baseline_table.blockSignals(True)
        self.baseline_table.setRowCount(len(versions))
        selected = -1
        for i, v in enumerate(versions):
            rng = v.get("range_ohm")
            base_pts = len(v.get("baseline") or [])
            if rng:
                range_txt = f"{_fmt_num(rng[0])}–{_fmt_num(rng[1])} Ω"
            elif base_pts:
                range_txt = _t("ui.profile.baseline.baseline.points", _0=base_pts)
            else:
                range_txt = "—"
            if base_pts and rng:
                range_txt += " · " + _t("ui.profile.baseline.baseline.points", _0=base_pts)
            vals = [str(v.get("label") or ""), str(v.get("version_id") or ""),
                    str(v.get("acquired_utc") or ""), range_txt, str(v.get("source") or ""),
                    _t("ui.profile.baseline.yes") if v.get("version_id") == active_id else ""]
            for c, val in enumerate(vals):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                self.baseline_table.setItem(i, c, item)
            if v.get("version_id") == active_id:
                selected = i
        self.baseline_table.blockSignals(False)
        if versions:
            self.baseline_table.selectRow(selected if selected >= 0 else 0)
        self.baseline_table.resizeColumnsToContents()
        self._update_baseline_buttons()
        self._baseline_mode_changed()

    def _baseline_selection_changed(self):
        self._update_baseline_buttons()

    def _update_baseline_buttons(self):
        has = self._dev is not None and len(self._baseline_ids) > 0
        self.restore_baseline_btn.setEnabled(has)
        self.remove_baseline_btn.setEnabled(has)
        self.save_baseline_btn.setEnabled(self._dev is not None)
        self.baseline_preview_btn.setEnabled(self._dev is not None)

    def _baseline_mode_changed(self, *_a):
        from_frame = bool(getattr(self, "baseline_from_frame_check", None) and self.baseline_from_frame_check.isChecked())
        for w in (getattr(self, "baseline_min_spin", None), getattr(self, "baseline_max_spin", None)):
            if w is not None:
                w.setEnabled(not from_frame)

    def _selected_version_id(self) -> str:
        row = self.baseline_table.currentRow() if hasattr(self, "baseline_table") else -1
        if 0 <= row < len(self._baseline_ids):
            return self._baseline_ids[row]
        return ""

    def select_baseline_version(self, version_id: str) -> bool:
        if version_id in self._baseline_ids:
            row = self._baseline_ids.index(version_id)
            self.baseline_table.selectRow(row)
            return True
        return False

    def preview_baseline(self):
        if self._dev is None:
            return None
        sample = self.manager.capture_zero_load_sample(self._key)
        self._baseline_preview = sample
        if sample.get("ok"):
            rng = sample.get("range_ohm") or [0, 0]
            self.baseline_preview_label.setText(_t("ui.profile.baseline.baseline.preview_ok",
                                                    _0=sample.get("valid_count", 0), _1=sample.get("invalid_count", 0),
                                                    _2=_fmt_num(rng[0]), _3=_fmt_num(rng[1])))
        else:
            self.baseline_preview_label.setText(str(sample.get("message") or sample.get("code") or ""))
        return sample

    def save_baseline_range(self, min_ohm: float, max_ohm: float, *, label: str = "", applicability: str = "",
                            explicit: bool | None = None):
        self.last_outcome = None
        if self._dev is None:
            self._set_message(_t("ui.profile.baseline.no_sample"), error=True)
            return None
        if explicit is None:
            explicit = self.baseline_explicit_check.isChecked()
        lo, hi = float(min_ohm), float(max_ohm)
        if hi < lo:
            self._set_message(_t("ui.profile.baseline.baseline.invalid_range"), error=True)
            return None
        out = self.manager.save_zero_load_baseline(
            self._key, range_ohm=[lo, hi], label=label or self.baseline_label_edit.text().strip(),
            applicability=applicability or self.baseline_applicability_edit.text().strip(),
            explicit_no_pressure=bool(explicit))
        self.last_outcome = out
        if out.ok:
            self._set_message(out.message or _t("ui.profile.baseline.baseline.saved"))
            self._after_mutation()
        else:
            self._set_message(self._error_text(out), error=True)
        return out

    def save_baseline_from_frame(self, *, label: str = "", applicability: str = "", explicit: bool | None = None):
        self.last_outcome = None
        if self._dev is None:
            self._set_message(_t("ui.profile.baseline.no_sample"), error=True)
            return None
        if explicit is None:
            explicit = self.baseline_explicit_check.isChecked()
        out = self.manager.save_zero_load_baseline(
            self._key, from_current_frame=True, label=label or self.baseline_label_edit.text().strip(),
            applicability=applicability or self.baseline_applicability_edit.text().strip(),
            explicit_no_pressure=bool(explicit))
        self.last_outcome = out
        if out.ok:
            self._set_message(out.message or _t("ui.profile.baseline.baseline.saved"))
            self._after_mutation()
        else:
            self._set_message(self._error_text(out), error=True)
        return out

    def _save_baseline_clicked(self):
        if self.baseline_from_frame_check.isChecked():
            return self.save_baseline_from_frame()
        return self.save_baseline_range(self.baseline_min_spin.value(), self.baseline_max_spin.value())

    def restore_baseline(self, version_id: str | None = None):
        self.last_outcome = None
        vid = version_id or self._selected_version_id()
        if not vid:
            self._set_message(_t("ui.profile.baseline.baseline.select_version"), error=True)
            return None
        out = self.manager.restore_zero_load_baseline(self._key, vid)
        self.last_outcome = out
        if out.ok:
            self._set_message(out.message or _t("ui.profile.baseline.baseline.restored"))
            self._after_mutation()
        else:
            self._set_message(self._error_text(out), error=True)
        return out

    def remove_baseline(self, version_id: str | None = None):
        self.last_outcome = None
        vid = version_id or self._selected_version_id()
        if not vid:
            self._set_message(_t("ui.profile.baseline.baseline.select_version"), error=True)
            return None
        out = self.manager.remove_zero_load_baseline(self._key, vid)
        self.last_outcome = out
        if out.ok:
            self._set_message(out.message or _t("ui.profile.baseline.baseline.removed"))
            self._after_mutation()
        else:
            self._set_message(self._error_text(out), error=True)
        return out

    # ---- temporary tare ----
    def _tare_mode_changed(self, *_a):
        manual = bool(getattr(self, "tare_manual_radio", None) and self.tare_manual_radio.isChecked())
        if hasattr(self, "tare_offset_spin"):
            self.tare_offset_spin.setEnabled(manual)
        if hasattr(self, "tare_preview_btn"):
            self.tare_preview_btn.setEnabled(not manual and self._dev is not None)

    def _refresh_tare(self):
        has_dev = self._dev is not None
        has_curve = bool(self._snap and self._snap.get("curve"))
        tare = None
        if isinstance(self._snap, Mapping):
            try:
                tare = SP.normalize_tare(self._snap.get("tare")) if self._snap.get("tare") else SP.tare_inactive()
            except Exception:
                tare = SP.tare_inactive()
        if tare is None:
            tare = SP.tare_inactive()
        if not has_dev:
            self.tare_state_label.setText(_t("ui.profile.baseline.no_sample"))
        elif not has_curve:
            self.tare_state_label.setText(_t("sensor.profile.baseline.no_curve_for_tare"))
        elif tare.get("active"):
            if tare.get("mode") == "current_frame":
                self.tare_state_label.setText(_t("ui.profile.baseline.tare.state_current",
                                                   _0=len(tare.get("point_offsets_kpa") or {}),
                                                   _1=tare.get("invalid_count", 0),
                                                   _2=_fmt_num(tare.get("median_pressure_offset_kpa") or 0),
                                                   _3=tare.get("captured_utc") or "—"))
            else:
                self.tare_state_label.setText(_t("ui.profile.baseline.tare.state_manual",
                                                   _0=_fmt_num(tare.get("pressure_offset_kpa") or 0),
                                                   _1=tare.get("captured_utc") or "—"))
        else:
            self.tare_state_label.setText(_t("ui.profile.baseline.tare.state_inactive"))
        self.tare_save_status.setText(_t("ui.profile.baseline.tare.status_active") if (has_dev and has_curve and tare.get("active"))
                                      else _t("ui.profile.baseline.tare.status_inactive"))
        active = bool(tare.get("active"))
        for w in (self.apply_tare_btn, self.tare_explicit_check, self.tare_current_radio, self.tare_manual_radio, self.tare_offset_spin):
            if w is not None:
                w.setEnabled(bool(has_dev and has_curve))
        self.undo_tare_btn.setEnabled(bool(has_dev and has_curve and active))
        self.tare_preview_btn.setEnabled(bool(has_dev and has_curve and self.tare_current_radio.isChecked()))
        self._tare_mode_changed()

    def preview_tare(self):
        if self._dev is None:
            return None
        prev = self.manager.preview_temporary_tare(self._key)
        self._tare_preview = prev
        if prev.get("ok"):
            self.tare_preview_label.setText(_t("ui.profile.baseline.tare.preview_ok",
                                                _0=prev.get("valid_count", 0), _1=prev.get("invalid_count", 0),
                                                _2=_fmt_num(prev.get("min") or 0), _3=_fmt_num(prev.get("max") or 0),
                                                _4=_fmt_num(prev.get("median") or 0)))
        else:
            self.tare_preview_label.setText(str(prev.get("message") or prev.get("code") or ""))
        return prev

    def apply_tare_current(self, *, explicit: bool | None = None, label: str = ""):
        self.last_outcome = None
        if self._dev is None:
            self._set_message(_t("ui.profile.baseline.no_sample"), error=True)
            return None
        if explicit is None:
            explicit = self.tare_explicit_check.isChecked()
        out = self.manager.apply_temporary_tare(self._key, explicit_no_pressure=bool(explicit), mode="current",
                                                label=label or self.tare_label_edit.text().strip())
        self.last_outcome = out
        if out.ok:
            self._set_message(out.message or _t("sensor.profile.baseline.tare_applied"))
            self._after_mutation()
        else:
            self._set_message(self._error_text(out), error=True)
        return out

    def apply_tare_manual(self, offset: float | None = None, *, explicit: bool | None = None, label: str = ""):
        self.last_outcome = None
        if self._dev is None:
            self._set_message(_t("ui.profile.baseline.no_sample"), error=True)
            return None
        if explicit is None:
            explicit = self.tare_explicit_check.isChecked()
        val = self.tare_offset_spin.value() if offset is None else float(offset)
        out = self.manager.apply_temporary_tare(self._key, explicit_no_pressure=bool(explicit), mode="manual",
                                                pressure_offset_kpa=val, label=label or self.tare_label_edit.text().strip())
        self.last_outcome = out
        if out.ok:
            self._set_message(out.message or _t("sensor.profile.baseline.tare_applied"))
            self._after_mutation()
        else:
            self._set_message(self._error_text(out), error=True)
        return out

    def _apply_tare_clicked(self):
        if self.tare_manual_radio.isChecked():
            return self.apply_tare_manual()
        return self.apply_tare_current()

    def undo_tare(self):
        self.last_outcome = None
        if self._dev is None:
            self._set_message(_t("ui.profile.baseline.no_sample"), error=True)
            return None
        out = self.manager.undo_temporary_tare(self._key)
        self.last_outcome = out
        if out.ok:
            self._set_message(out.message or _t("sensor.profile.baseline.tare_undone"))
            self._after_mutation()
        else:
            self._set_message(self._error_text(out), error=True)
        return out

    # ------------------------------------------------------------------ after mutation
    def _after_mutation(self):
        self.refresh()
        try:
            self.controller.changed.emit()
        except Exception:
            pass
        try:
            if hasattr(self.controller, "sync"):
                self.controller.sync()
        except Exception:
            pass
        self.changed.emit()

    def status_texts(self) -> dict:
        "ZH: 汇总界面当前可见状态文本（测试/证据）。 EN: Summary of current visible status labels (tests/evidence)."""
        return {"header": self.board_label.text(), "line": self.line_state_label.text(),
                "line_status": self.line_save_status.text(), "baseline": self.baseline_state_label.text(),
                "baseline_status": self.baseline_save_status.text(), "tare": self.tare_state_label.text(),
                "tare_status": self.tare_save_status.text(), "message": self.message_label.text()}

    def to_state(self) -> dict:
        "ZH: 当前对话框关联的样片/快照关键状态（测试/证据）。 EN: Key sample/snapshot state associated with the dialog (tests/evidence)."""
        dev = self._dev
        snap = self._snap or {}
        return {"board_key": self._key, "short_code": (snap.get("profile") or {}).get("short_code") if snap else "",
                "line_resistances": copy.deepcopy(dev.line_resistances) if dev else {},
                "zero_load": copy.deepcopy(dev.zero_load) if dev else {},
                "tare": copy.deepcopy(snap.get("tare") or SP.tare_inactive()),
                "derived": copy.deepcopy(snap.get("derived") or {})}


def open_profile_baseline_dialog(controller, parent=None, *, board_key: str | None = None, modal: bool = False):
    """ZH: 打开“线阻、R₀ 基线与临时调零”对话框（默认非模态）；返回对话框。 EN: Open the “line R, R₀ baseline & temporary tare” dialog (non-modal by default); returns the dialog."""
    dlg = ProfileBaselineDialog(controller, parent, board_key=board_key)
    if modal:
        dlg.exec()
    else:
        dlg.show()
    return dlg


def make_baseline_button(controller, parent=None, *, text: str | None = None) -> QPushButton:
    """ZH: 生成可放入现有 sensor_profile_panel/校准页的按钮；点击打开对话框并保留引用（parent 需为稳定控件）。 EN: Build a button for the existing sensor_profile_panel/calibration page; clicking opens the dialog and keeps a reference (parent must be a stable widget)."""
    btn = QPushButton(text if text is not None else _t("ui.profile.baseline.open_button"))
    btn.setObjectName("openProfileBaselineButton")
    btn.setToolTip(_t("ui.profile.baseline.open_tip"))
    def _open(_checked=False):
        btn._baseline_dialog = open_profile_baseline_dialog(controller, parent or btn, modal=False)
    btn.clicked.connect(_open)
    return btn


def make_baseline_action(controller, parent=None, *, text: str | None = None) -> QAction:
    """ZH: 生成可加入菜单/命令面板的 QAction；保持对话框引用在 parent 上。 EN: Build a QAction for menus/command palette; keeps the dialog reference on parent."""
    act = QAction(text if text is not None else _t("ui.profile.baseline.open_action"), parent)
    act.setObjectName("actionOpenProfileBaseline")
    def _open(_checked=False):
        dlg = open_profile_baseline_dialog(controller, parent, modal=False)
        try:
            setattr(parent, "_baseline_dialog", dlg)
        except Exception:
            pass
    act.triggered.connect(_open)
    return act
