"""ZH: 09 可嵌入的整帧率编辑控件：标签“整帧率”+ 可编辑下拉 + Hz 单位、实时校验、
    能力上限/限制来源/帧周期、超限保留与“改用 X Hz”、L1 定时模型预览与邻近值一键选取、
    单次置灰保留、运行中“调整帧率…”待应用值、ACK 等待/确认回显与主题/字号/双语适配。

EN: Embeddable 09 frame-rate editor: "Frame rate" label + editable combo + Hz unit, live
    validation, capability limit/source/frame period, over-limit preservation with "Use X Hz",
    L1 timer-model preview with one-click nearby values, greyed single mode retaining the
    continuous value, capturing "Adjust frame rate..." pending edits, ACK waiting/confirmed
    readout, and theme/font/bilingual support.

ZH: 本控件不直接发送任何设备命令；只发出 confirmed / validityChanged / rateChangeRequested 信号。
    “调整帧率…”确认对话框与 STOP→ACK→复核→START 由主窗口调用 engine.request_rate_change /
    confirm_rate_change / cancel_rate_change 完成，避免 UI 绕过协议状态机。
EN: This widget never sends device commands; it only emits confirmed / validityChanged /
    rateChangeRequested. The confirm dialog and STOP→ACK→revalidate→START flow stay in the main
    window via engine.request_rate_change / confirm_rate_change / cancel_rate_change so UI never
    bypasses the protocol state machine.
"""
from __future__ import annotations

import json
from typing import Optional

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from .. import i18n as _i18n
from .. import protocol as P
from .. import rate_config as RC
from ..i18n import tr as _tr
from . import font_scale as FS

RATE_SETTINGS_KEY = "ui/rate/preferences"


# ---------------------------------------------------------------------------
# QSettings helpers | ZH: 偏好的 QSettings 读写（由主窗口在构造编辑器前调用）
# ---------------------------------------------------------------------------
def load_rate_preferences(settings) -> RC.RatePreferences:
    """ZH: 从 QSettings 读取稳定偏好与最近值；缺失/损坏回退空白偏好，不改设置。 EN: Read stable preferences/recent values from QSettings; missing/broken falls back to empty without writing."""
    if settings is None:
        return RC.RatePreferences()
    try:
        raw = settings.value(RATE_SETTINGS_KEY, "")
    except Exception:
        raw = ""
    return RC.RatePreferences.from_dict(raw)


def save_rate_preferences(settings, prefs) -> bool:
    """ZH: 把偏好字典写入 QSettings（仅稳定键与最近值；会话键永不落盘）。 EN: Persist preferences to QSettings (stable keys and recent values only; session keys never hit disk)."""
    if settings is None:
        return False
    try:
        doc = prefs.to_dict() if isinstance(prefs, RC.RatePreferences) else RC.RatePreferences.from_dict(prefs).to_dict()
        settings.setValue(RATE_SETTINGS_KEY, json.dumps(doc, ensure_ascii=False, sort_keys=True))
        settings.sync()
        return True
    except Exception:
        return False


def attach_rate_preferences(engine, settings) -> RC.RatePreferences:
    """ZH: 推荐集成入口：构造 MainWindow/RateEditor 之前调用，恢复偏好并把 START ACK 成功后的请求值写回 QSettings。 EN: Recommended integration entry: call before constructing the editor to restore preferences and persist requests after successful START ACK."""
    prefs = load_rate_preferences(settings)
    if engine is not None:
        engine.rate_preferences = prefs
        engine.rate_preference_callback = lambda doc: save_rate_preferences(settings, RC.RatePreferences.from_dict(doc))
    return prefs


# ---------------------------------------------------------------------------
# Keyboard/paste helpers | ZH: 键盘/粘贴辅助
# ---------------------------------------------------------------------------
class _RateLineEdit(QLineEdit):
    """ZH: 编辑框：Enter 仅确认、Up/Down 步进、Escape 还原、滚轮忽略、聚焦/首次点击全选。 EN: Line edit: Enter confirms only, Up/Down step, Escape reverts, wheel ignored, select-all on focus/first click."""

    def __init__(self, owner):
        super().__init__(owner)
        self._owner = owner

    def keyPressEvent(self, e):
        if self._owner._handle_edit_key(e):
            return
        super().keyPressEvent(e)

    def wheelEvent(self, e):
        e.ignore()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        if e.reason() != Qt.MouseFocusReason:
            QTimer.singleShot(0, self.selectAll)

    def mousePressEvent(self, e):
        was_focus = self.hasFocus()
        super().mousePressEvent(e)
        if not was_focus:
            self.selectAll()


class _RateCombo(QComboBox):
    """ZH: 可编辑下拉：滚轮不误改、Enter/Up/Down 走编辑器逻辑、打开前刷新候选。 EN: Editable combo: wheel never edits, Enter/Up/Down use editor logic, candidates refresh before popup."""

    def __init__(self, owner):
        super().__init__(owner)
        self._owner = owner

    def wheelEvent(self, e):
        e.ignore()

    def keyPressEvent(self, e):
        if self._owner._handle_combo_key(e):
            return
        super().keyPressEvent(e)

    def showPopup(self):
        self._owner._before_popup()
        super().showPopup()


# ---------------------------------------------------------------------------
# RateEditor | ZH: 整帧率编辑控件
# ---------------------------------------------------------------------------
class RateEditor(QWidget):
    """ZH: 整帧率编辑控件。信号：confirmed(int mHz) 用户确认值；validityChanged(bool, str) 当前文本是否可开始；
    rateChangeRequested(int mHz) 采集中点击“调整帧率…”（待主机确认后调用 engine 换速）。

    EN: Frame-rate editor. Signals: confirmed(int mHz) user-confirmed value; validityChanged(bool, str)
    whether the current text can start; rateChangeRequested(int mHz) when "Adjust frame rate..." is
    clicked during capture (host confirms and calls engine rate change).
    """

    confirmed = Signal(int)
    validityChanged = Signal(bool, str)
    rateChangeRequested = Signal(int)

    def __init__(self, parent=None, *, prefs: Optional[RC.RatePreferences] = None):
        super().__init__(parent)
        self._prefs = prefs if prefs is not None else RC.RatePreferences()
        self._cap: Optional[RC.RateCapability] = None
        self._stable_key: Optional[str] = None
        self._session_key: Optional[str] = None
        self._context_sig = None
        self._default_mhz: Optional[int] = None
        self._needs_default = True
        self._confirmed_mhz: Optional[int] = None
        self._dirty = False
        self._value_mhz: Optional[int] = None
        self._parse_error: Optional[RC.RateInputError] = None
        self._over_limit = False
        self._single = False
        self._capturing = False
        self._host_enabled = True
        self._host_reason_key = ""
        self._host_reason_params: dict = {}
        self._session: Optional[dict] = None
        self._rate_change: Optional[dict] = None
        self._last_sid = None
        self._timer_models: dict = {"effective": None, "l1_preview": None}
        self._sim_preview = False
        self._updating = False
        self._lang = _i18n.current_language()
        self._font_scale = FS.DEFAULT_FONT_SCALE
        self._colors: dict = {}
        self._preset_sig = None
        self._neighbor_sig = None
        self._neighbor_buttons: list = []
        self._last_validity = None
        self._state_cache: dict = {}
        self._build_ui()
        self._rebuild_items()
        self._refresh_all()

    # ------------------------------------------------------------------ construction | ZH: 构造
    def _build_ui(self):
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self._lay = lay
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(5)
        self.title_label = QLabel(_tr("ui.rate.label"))
        self.title_label.setObjectName("rateTitle")
        self.title_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        row.addWidget(self.title_label)
        self.combo = _RateCombo(self)
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.NoInsert)
        self.combo.setMaxVisibleItems(14)
        # ZH: 禁用可编辑下拉的自动补全，避免输入 500 被补成“500 Hz”而无法解析。
        # EN: Disable editable-combo auto-completion so typing 500 is not completed to "500 Hz" and rejected by the parser.
        try:
            self.combo.setCompleter(None)
        except Exception:
            pass
        self.combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.combo.setMinimumWidth(78)
        self.edit = _RateLineEdit(self)
        self.edit.setObjectName("rateEdit")
        self.edit.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.edit.setClearButtonEnabled(False)
        self.combo.setLineEdit(self.edit)
        # ZH: setLineEdit 会重建默认补全器，必须在替换行编辑后再禁用一次。
        # EN: setLineEdit recreates the default completer, so disable it again after replacing the line edit.
        try:
            self.combo.setCompleter(None)
        except Exception:
            pass
        self.edit.textEdited.connect(self._on_text_edited)
        self.combo.activated.connect(self._on_activated)
        row.addWidget(self.combo, 1)
        self.unit_label = QLabel(_tr("ui.rate.unit"))
        self.unit_label.setObjectName("rateUnit")
        self.unit_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        row.addWidget(self.unit_label)
        lay.addLayout(row)

        self.adjust_btn = QPushButton(_tr("ui.rate.adjust"))
        self.adjust_btn.setObjectName("paletteButton")
        self.adjust_btn.setAutoDefault(False)
        self.adjust_btn.setDefault(False)
        self.adjust_btn.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.adjust_btn.clicked.connect(self._on_adjust_clicked)
        self.adjust_btn.setVisible(False)
        lay.addWidget(self.adjust_btn, 0, Qt.AlignLeft)

        self.error_label = QLabel("")
        self.error_label.setObjectName("rateError")
        self.error_label.setWordWrap(True)
        self.error_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.error_label.setVisible(False)
        lay.addWidget(self.error_label)

        self.over_label = QLabel("")
        self.over_label.setObjectName("rateOverLimit")
        self.over_label.setWordWrap(True)
        self.over_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.over_label.setVisible(False)
        lay.addWidget(self.over_label)
        self.use_cap_btn = QPushButton("")
        self.use_cap_btn.setObjectName("paletteButton")
        self.use_cap_btn.setAutoDefault(False)
        self.use_cap_btn.setDefault(False)
        self.use_cap_btn.clicked.connect(self._on_use_cap_clicked)
        self.use_cap_btn.setVisible(False)
        lay.addWidget(self.use_cap_btn, 0, Qt.AlignLeft)

        self.state_label = QLabel("")
        self.state_label.setObjectName("rateState")
        self.state_label.setWordWrap(True)
        self.state_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.state_label.setVisible(False)
        lay.addWidget(self.state_label)

        self.range_label = QLabel("")
        self.range_label.setObjectName("rateRange")
        self.range_label.setWordWrap(True)
        self.range_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        lay.addWidget(self.range_label)

        self.preview_label = QLabel("")
        self.preview_label.setObjectName("ratePreview")
        self.preview_label.setWordWrap(True)
        self.preview_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        lay.addWidget(self.preview_label)

        self.timer_toggle = QCheckBox(_tr("ui.rate.timer.toggle"))
        self.timer_toggle.setObjectName("rateTimerToggle")
        self.timer_toggle.setToolTip(_tr("ui.rate.timer.toggle_tip"))
        self.timer_toggle.setAccessibleName(_tr("ui.rate.timer.toggle_tip"))
        self.timer_toggle.setVisible(False)
        self.timer_toggle.toggled.connect(self._on_timer_toggled)
        lay.addWidget(self.timer_toggle)

        self.neighbor_label = QLabel(_tr("ui.rate.neighbors"))
        self.neighbor_label.setObjectName("rateNeighbors")
        self.neighbor_label.setWordWrap(True)
        self.neighbor_label.setVisible(False)
        lay.addWidget(self.neighbor_label)
        self.neighbor_box = QWidget(self)
        self.neighbor_box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.neighbor_grid = QGridLayout(self.neighbor_box)
        self.neighbor_grid.setContentsMargins(0, 0, 0, 0)
        self.neighbor_grid.setHorizontalSpacing(4)
        self.neighbor_grid.setVerticalSpacing(3)
        self.neighbor_grid.setColumnStretch(0, 1)
        self.neighbor_grid.setColumnStretch(1, 1)
        self.neighbor_box.setVisible(False)
        lay.addWidget(self.neighbor_box)

        self.ack_label = QLabel("")
        self.ack_label.setObjectName("rateAck")
        self.ack_label.setWordWrap(True)
        self.ack_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.ack_label.setVisible(False)
        lay.addWidget(self.ack_label)

        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.setFocusProxy(self.combo)
        self.setAccessibleName(_tr("ui.rate.input_accessible"))

    # ------------------------------------------------------------------ public context API | ZH: 公开上下文接口
    def set_context(self, *, stable_key: Optional[str] = None, session_key: Optional[str] = None,
                    prefs: Optional[RC.RatePreferences] = None, default_mhz: Optional[int] = None) -> None:
        """ZH: 设定当前板/口/模式/方向上下文；切换上下文时恢复稳定偏好，否则进入首次默认值路径（USB2 不继承 USB1）。 EN: Set current board/port/mode/direction context; a context switch restores the stable preference or enters the first-use default path (USB2 never inherits USB1)."""
        if prefs is not None:
            self._prefs = prefs
        if isinstance(default_mhz, int) and not isinstance(default_mhz, bool) and default_mhz > 0:
            self._default_mhz = default_mhz
        sig = (stable_key, session_key, id(self._prefs))
        if sig == self._context_sig:
            return
        old = self._context_sig
        self._context_sig = sig
        self._stable_key = stable_key
        self._session_key = session_key
        if old is None:
            # ZH: 首次上下文：若有已保存偏好则恢复，否则等待能力到达后套用首次默认值。
            # EN: First context: restore a saved preference when present, otherwise wait for capability to apply the first-use default.
            if self._confirmed_mhz is None and not self._dirty:
                stored = self._prefs.lookup(stable_key, session_key) if self._prefs is not None else None
                if stored is not None:
                    self._set_text_value(stored, confirm=True, dirty=False)
                    self._needs_default = False
                else:
                    self._needs_default = True
            else:
                self._needs_default = False
        else:
            self._cap = None
            self._session = None
            self._rate_change = None
            self._last_sid = None
            self._capturing = False
            self._timer_models = {"effective": None, "l1_preview": None}
            self._sim_preview = False
            self._parse_error = None
            self._value_mhz = None
            self._over_limit = False
            self._neighbor_sig = None
            stored = self._prefs.lookup(stable_key, session_key) if self._prefs is not None else None
            if stored is not None:
                self._set_text_value(stored, confirm=True, dirty=False)
                self._needs_default = False
            else:
                self._set_text_value(None, confirm=False, dirty=False)
                self._confirmed_mhz = None
                self._needs_default = True
            self._preset_sig = None
        self._refresh_all()

    def set_capability(self, capability) -> None:
        """ZH: 更新共享能力快照；上限收窄时保留原值并显示超限，上限为 0 时禁用且不提供正数回退。 EN: Update shared capability snapshot; a narrowed limit preserves the value and shows over-limit, and a zero limit disables without any positive fallback."""
        cap = self._coerce_capability(capability)
        self._cap = cap
        if cap is not None:
            if self._needs_default or (self._confirmed_mhz is None and not self._dirty and not self.edit.text().strip()):
                if cap.continuous_ok and cap.limit_mhz > 0:
                    default = self._default_mhz
                    if not isinstance(default, int) or isinstance(default, bool) or default <= 0:
                        default = min(RC.DEFAULT_RATE_MHZ, cap.limit_mhz)
                    default = RC.clamp_rate_mhz(default, cap.limit_mhz)
                    self._set_text_value(default, confirm=True, dirty=False)
                    self._needs_default = False
                elif cap.status in ("zero_limit", "continuous_disabled", "mode_unsupported",
                                    "direction_unsupported", "no_board", "no_handshake"):
                    self._needs_default = cap.status in ("no_board", "no_handshake")
        self._refresh_all()

    def set_timer_models(self, effective, l1_preview=None) -> None:
        """ZH: 设置实际定时模型与可选的模拟 L1 预览模型（均来自共享识别；未知传 None）。 EN: Set the effective timer model and optional simulated L1 preview model (both from shared detection; None when unknown)."""
        self._timer_models = {"effective": effective, "l1_preview": l1_preview}
        eligible = bool(effective is not None and getattr(effective, "kind", "") == "sim_passthrough"
                        and l1_preview is not None and getattr(l1_preview, "kind", "") == "l1_v1mini")
        if not eligible:
            self._sim_preview = False
        self._neighbor_sig = None
        self._refresh_all()

    def set_single(self, single: bool) -> None:
        """ZH: 单次读取：置灰并保留连续值（单次命令传 0）。 EN: Single read: grey out while retaining the continuous value (single command sends 0)."""
        s = bool(single)
        if s != self._single:
            self._single = s
            self._refresh_all()

    def set_disabled(self, enabled: bool, reason_key: str = "", reason_params: Optional[dict] = None) -> None:
        """ZH: 主机门控（未选板/回放/退出保护等）；禁用时保留文本与原因。 EN: Host gate (no board/replay/exit protection etc.); preserves text and reason while disabled."""
        e = bool(enabled)
        rk = str(reason_key or "")
        rp = dict(reason_params or {})
        if e == self._host_enabled and rk == self._host_reason_key and rp == self._host_reason_params:
            return
        self._host_enabled = e
        self._host_reason_key = rk
        self._host_reason_params = rp
        self._refresh_all()

    def set_session(self, status: Optional[dict], *, capturing: Optional[bool] = None) -> None:
        """ZH: 同步会话/ACK 状态（engine.rate_status）；新 sid 或等待 ACK 时同步当前值，单次不覆盖连续值。 EN: Sync session/ACK status (engine.rate_status); new sid or waiting ACK syncs the value, and single never overwrites the continuous value."""
        if status is None:
            self._session = None
            self._rate_change = None
            if capturing is not None:
                self._capturing = bool(capturing)
            self._refresh_all()
            return
        st = dict(status)
        self._session = st
        if "rate_change" in st:
            self._rate_change = dict(st["rate_change"]) if isinstance(st.get("rate_change"), dict) else None
        if capturing is not None:
            self._capturing = bool(capturing)
        elif "state" in st:
            self._capturing = st.get("state") in ("capturing", "waiting_first")
        sid = st.get("sid")
        waiting = bool(st.get("waiting_ack"))
        single_session = bool(st.get("single"))
        if waiting and not single_session:
            pend = st.get("pending_mhz")
            if isinstance(pend, int) and pend > 0 and not self._dirty:
                self._set_text_value(pend, confirm=True, dirty=False)
                self._last_sid = None
        elif sid is not None and sid != self._last_sid and not single_session:
            self._last_sid = sid
            req = st.get("mhz_req")
            if isinstance(req, int) and req > 0:
                if not self._dirty or not self.edit.hasFocus():
                    self._set_text_value(req, confirm=True, dirty=False)
        self._refresh_all()

    def set_capturing(self, active: bool, status: Optional[dict] = None) -> None:
        """ZH: 切换采集中模式（可编辑待应用值并显示“调整帧率…”）；可同时传入最新状态。 EN: Toggle capturing mode (pending edits and "Adjust frame rate..." visible); may include the latest status."""
        if status is not None:
            self.set_session(status, capturing=bool(active))
            return
        self._capturing = bool(active)
        self._refresh_all()

    def set_rate_change(self, status: Optional[dict]) -> None:
        """ZH: 单独同步换速状态快照（engine.rate_change_status）。 EN: Sync a rate-change state snapshot (engine.rate_change_status)."""
        self._rate_change = dict(status) if isinstance(status, dict) else None
        self._refresh_all()

    def sync_from_engine(self, engine, board_key: str, *, mode: int, direction: int,
                         single: bool = False, enabled: bool = True,
                         reason_key: str = "", reason_params: Optional[dict] = None,
                         capturing: Optional[bool] = None) -> None:
        """ZH: 从 engine 一次同步上下文/能力/定时模型/会话/换速/门控；主窗口每次 refresh 可直接调用（仅更新变化内容）。 EN: One-call sync of context/capability/timer models/session/rate-change/host gate from engine; the main window may call this on every refresh (only changed content updates)."""
        try:
            ctx = engine.rate_preference_context(board_key, mode, direction)
            prefs = getattr(engine, "rate_preferences", None)
            self.set_context(stable_key=ctx.get("stable_key"), session_key=ctx.get("session_key"),
                             prefs=prefs)
            cap = engine.rate_capability(board_key, mode, direction, single=False)
            self.set_capability(cap)
            models = engine.rate_timer_models(board_key, mode)
            self.set_timer_models(models.get("effective"), models.get("l1_preview"))
            status = engine.rate_status(board_key, mode, direction)
            is_cap = capturing
            if is_cap is None:
                is_cap = status.get("state") in ("capturing", "waiting_first")
            self.set_disabled(bool(enabled), reason_key, reason_params)
            self.set_single(bool(single))
            self.set_session(status, capturing=bool(is_cap))
        except Exception:
            # ZH: 同步失败不得破坏用户文本或抛出到刷新循环。 EN: A sync failure must never clobber user text or escape into the refresh loop.
            self._refresh_all()

    # ------------------------------------------------------------------ state helpers | ZH: 状态辅助
    @staticmethod
    def _coerce_capability(capability) -> Optional[RC.RateCapability]:
        if capability is None or isinstance(capability, RC.RateCapability):
            return capability
        if isinstance(capability, dict):
            order = ("ok", "continuous_ok", "single_ok", "rate_required", "status", "reason_key",
                     "params", "limit_mhz", "limit_source", "mode", "direction", "single",
                     "role", "source", "port_id", "info_serial", "generation", "boot",
                     "info_max_acq", "info_max_port", "mode_limit_mhz", "bidir_limit_mhz")
            kwargs = {k: capability[k] for k in order if k in capability}
            try:
                return RC.RateCapability(**kwargs)
            except Exception:
                return None
        return None

    def _host_reason_text(self) -> str:
        key = self._host_reason_key
        if not key:
            return ""
        try:
            return _tr(key, **self._host_reason_params)
        except Exception:
            try:
                return _tr(key)
            except Exception:
                return key

    def _cap_reason_text(self) -> str:
        cap = self._cap
        if cap is None:
            return _tr("ui.rate.disabled.no_handshake")
        status = cap.status
        if status == "zero_limit":
            return _tr("ui.rate.disabled.zero")
        if status == "continuous_disabled":
            return _tr("ui.rate.disabled.continuous")
        if status == "mode_unsupported":
            return _tr("ui.rate.disabled.mode")
        if status == "direction_unsupported":
            return _tr("ui.rate.disabled.direction")
        if status == "no_board":
            return _tr("ui.rate.disabled.no_board")
        if status == "no_handshake":
            return _tr("ui.rate.disabled.no_handshake")
        if status == "conflict":
            return _tr("ui.rate.disabled.conflict")
        if status == "readonly":
            why = (cap.params or {}).get("reason", "") if isinstance(cap.params, dict) else ""
            return _tr("ui.rate.disabled.readonly", reason=why or _tr("ui.rate.reason.readonly", reason=""))
        if status == "not_controllable":
            return _tr("ui.rate.disabled.not_controllable")
        if status == "single_unsupported":
            return _tr("ui.rate.reason.single_unsupported")
        if not cap.single_ok and status == "ok":
            return _tr("ui.rate.reason.single_unsupported")
        key = cap.reason_key or "ui.rate.disabled.not_controllable"
        try:
            return _tr(key, **(cap.params or {}))
        except Exception:
            try:
                return _tr(key)
            except Exception:
                return key

    def _session_req_mhz(self) -> Optional[int]:
        st = self._session or {}
        if st.get("single"):
            return None
        if self._single:
            return None
        if st.get("waiting_ack"):
            p = st.get("pending_mhz")
            return int(p) if isinstance(p, int) and p > 0 else None
        if st.get("session_present") or st.get("sid") is not None:
            r = st.get("mhz_req")
            if isinstance(r, int) and r > 0:
                return int(r)
        return None

    def _parse_current(self):
        text = self.edit.text() if hasattr(self, "edit") else ""
        self._parse_error = None
        self._value_mhz = None
        try:
            val = RC.parse_rate_text(text, lang=self._lang)
        except RC.RateInputError as exc:
            self._parse_error = exc
            return None
        self._value_mhz = val
        return val

    def _limit_source_text(self, cap: Optional[RC.RateCapability]) -> str:
        if cap is None:
            return "—"
        src = cap.limit_source or ""
        key = "ui.rate.limit." + src
        if src in ("max_acq", "max_port", "mode", "bidir"):
            return _tr(key)
        return src or "—"

    # ------------------------------------------------------------------ input commit/step | ZH: 输入确认/步进
    def _set_text_value(self, mhz, *, confirm: bool = False, dirty: bool = False) -> None:
        if isinstance(mhz, int) and not isinstance(mhz, bool) and mhz > 0:
            text = RC.format_mhz(mhz)
        elif mhz is None:
            text = ""
        else:
            text = str(mhz)
        self._updating = True
        try:
            self.edit.setText(text)
            self.edit.setCursorPosition(len(text))
        finally:
            self._updating = False
        if confirm:
            self._confirmed_mhz = int(mhz) if isinstance(mhz, int) and not isinstance(mhz, bool) and mhz > 0 else None
            self._dirty = False
        else:
            self._dirty = bool(dirty)

    def _on_text_edited(self, _text: str) -> None:
        if self._updating:
            return
        self._dirty = True
        self._refresh_all()

    def _handle_edit_key(self, e) -> bool:
        key = e.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self._on_enter()
            return True
        if key == Qt.Key_Up:
            self._step_key(+1, e.modifiers())
            return True
        if key == Qt.Key_Down:
            self._step_key(-1, e.modifiers())
            return True
        if key == Qt.Key_Escape:
            if self._confirmed_mhz is not None:
                self._set_text_value(self._confirmed_mhz, confirm=True, dirty=False)
                self._refresh_all()
            return True
        return False

    def _handle_combo_key(self, e) -> bool:
        key = e.key()
        if key in (Qt.Key_Return, Qt.Key_Enter):
            self._on_enter()
            return True
        if key == Qt.Key_Up:
            self._step_key(+1, e.modifiers())
            return True
        if key == Qt.Key_Down:
            self._step_key(-1, e.modifiers())
            return True
        return False

    def _on_enter(self) -> None:
        # ZH: 回车只确认输入，不触发开始采集/仿真。 EN: Enter only confirms the input and never starts capture/simulation.
        if not self._state_cache.get("interactive", False):
            return
        if self.commit_input():
            self._refresh_all()

    def _step_key(self, direction: int, mods) -> None:
        st = self._state_cache
        if not st.get("interactive", False):
            return
        cap = self._cap
        if cap is None or not cap.continuous_ok or cap.limit_mhz <= 0:
            return
        mods = mods or Qt.NoModifier
        if mods & Qt.ControlModifier:
            delta = 100
        elif mods & Qt.ShiftModifier:
            delta = 10000
        else:
            delta = 1000
        base = self._value_mhz if isinstance(self._value_mhz, int) and self._value_mhz > 0 else (
            self._confirmed_mhz if isinstance(self._confirmed_mhz, int) and self._confirmed_mhz > 0 else cap.limit_mhz)
        new = RC.step_rate_mhz(base, direction * delta, cap.limit_mhz)
        if new <= 0:
            return
        self._set_text_value(new, confirm=True, dirty=False)
        self._confirmed_mhz = new
        self._dirty = False
        self._refresh_all()
        self.confirmed.emit(int(new))

    def _on_activated(self, index: int) -> None:
        if self._updating or index < 0:
            return
        data = self.combo.itemData(index)
        if isinstance(data, int) and not isinstance(data, bool) and data > 0:
            self._set_text_value(data, confirm=True, dirty=False)
            self._refresh_all()
            self.confirmed.emit(int(data))

    def _on_neighbor(self, mhz: int) -> None:
        if not isinstance(mhz, int) or mhz <= 0:
            return
        cap = self._cap
        if cap is not None and cap.continuous_ok and cap.limit_mhz > 0 and mhz > cap.limit_mhz:
            return
        self._set_text_value(mhz, confirm=True, dirty=False)
        self._refresh_all()
        self.confirmed.emit(int(mhz))

    def _on_use_cap_clicked(self) -> None:
        cap = self._cap
        if cap is None or not cap.continuous_ok or cap.limit_mhz <= 0:
            return
        self._set_text_value(cap.limit_mhz, confirm=True, dirty=False)
        self._refresh_all()
        self.confirmed.emit(int(cap.limit_mhz))

    def _on_adjust_clicked(self) -> None:
        st = self._state_cache
        if not st.get("adjust_enabled", False):
            return
        val = self._value_mhz
        if not isinstance(val, int) or val <= 0:
            return
        self.rateChangeRequested.emit(int(val))

    def _on_timer_toggled(self, checked: bool) -> None:
        self._sim_preview = bool(checked)
        self._neighbor_sig = None
        self._refresh_all()

    def _before_popup(self) -> None:
        self._rebuild_items()

    # ------------------------------------------------------------------ text API | ZH: 文本/开始 API
    def current_text(self) -> str:
        return self.edit.text()

    def parsed_mhz(self) -> Optional[int]:
        "ZH: 当前文本解析得到的正整数 mHz（即使超限）；非法返回 None。 EN: Positive integer mHz parsed from current text (even when over-limit); None when invalid."
        return self._value_mhz if isinstance(self._value_mhz, int) and self._value_mhz > 0 else None

    def current_mhz(self) -> Optional[int]:
        "ZH: 当前可用的已校验 mHz（等于 parsed_mhz 且未超限/未禁用）；否则 None。 EN: Current usable validated mHz (parsed and not over-limit/disabled); None otherwise."
        return self._value_mhz if self._state_cache.get("valid") else None

    def confirmed_mhz(self) -> Optional[int]:
        return self._confirmed_mhz

    def is_valid(self) -> bool:
        return bool(self._state_cache.get("valid", False))

    def can_start(self) -> bool:
        return bool(self._state_cache.get("can_start", False))

    def validation_code(self) -> str:
        return str(self._state_cache.get("error_code", ""))

    def start_value(self, single: Optional[bool] = None):
        """ZH: 主窗口开始采集前调用：返回 (ok, 发送 mHz, 错误文案)。连续模式自动提交当前有效文本；
        单次模式忽略速率并返回 0，同时保留连续值。绝不直接发送命令。

        EN: Called by the main window before starting capture: returns (ok, mHz to send, error text).
        Continuous mode commits the current valid text; single ignores the rate and returns 0 while
        retaining the continuous value. Never sends any command itself.
        """
        single_eff = self._single if single is None else bool(single)
        if not self._host_enabled:
            return False, None, self._host_reason_text() or _tr("ui.rate.disabled.no_handshake")
        cap = self._cap
        if cap is None:
            return False, None, _tr("ui.rate.reason.no_handshake")
        if single_eff:
            if cap.single_ok:
                return True, 0, ""
            key = "ui.rate.reason.single_unsupported"
            if cap.status not in ("ok", "zero_limit", "continuous_disabled"):
                key = cap.reason_key or key
            try:
                return False, None, _tr(key, **(cap.params or {}))
            except Exception:
                return False, None, _tr(key)
        if not cap.continuous_ok or cap.limit_mhz <= 0:
            return False, None, self._cap_reason_text()
        parsed = self._parse_current()
        if self._parse_error is not None:
            return False, None, _tr(self._parse_error.key)
        if parsed is None:
            return False, None, _tr("ui.rate.error.format")
        if parsed > cap.limit_mhz:
            return False, None, _tr("ui.rate.error.over_limit")
        changed = self._confirmed_mhz != parsed or self._dirty
        self._confirmed_mhz = parsed
        self._dirty = False
        self._refresh_all()
        if changed:
            self.confirmed.emit(int(parsed))
        return True, int(parsed), ""

    def commit_input(self) -> bool:
        "ZH: 确认当前输入（Enter/下拉/按钮）；有效且未超限才写入 confirmed 并发出信号。 EN: Commit current input (Enter/dropdown/button); writes confirmed and emits only when valid and within limit."
        if not self._state_cache.get("interactive", False):
            return False
        if self._parse_error is not None or self._value_mhz is None:
            return False
        cap = self._cap
        if cap is not None and (not cap.continuous_ok or self._value_mhz > cap.limit_mhz):
            return False
        self._confirmed_mhz = int(self._value_mhz)
        self._dirty = False
        self._refresh_all()
        self.confirmed.emit(int(self._confirmed_mhz))
        return True

    # ------------------------------------------------------------------ presets/neighbors | ZH: 候选与邻近值
    def _rebuild_items(self) -> None:
        cap = self._cap
        cap_mhz = int(cap.limit_mhz) if (cap is not None and cap.continuous_ok and cap.limit_mhz > 0) else 0
        recent = self._prefs.recent_values() if self._prefs is not None else []
        presets = RC.build_presets(cap_mhz, recent)
        sig = (tuple((p.mhz, p.kind) for p in presets),)
        if sig == self._preset_sig:
            return
        self._preset_sig = sig
        text = self.edit.text()
        cursor = self.edit.cursorPosition()
        self._updating = True
        try:
            self.combo.clear()
            for p in presets:
                label = RC.format_mhz(p.mhz) + " Hz"
                if p.kind == "cap":
                    label += _tr("ui.rate.preset.cap_suffix")
                elif p.kind == "recent":
                    label += _tr("ui.rate.preset.recent_suffix")
                self.combo.addItem(label, p.mhz)
            self.combo.setCurrentIndex(-1)
            self.edit.setText(text)
            self.edit.setCursorPosition(min(len(text), max(0, cursor)))
            self.edit.setPlaceholderText(_tr("ui.rate.placeholder"))
        finally:
            self._updating = False

    def _clear_neighbors(self) -> None:
        for b in self._neighbor_buttons:
            try:
                self.neighbor_grid.removeWidget(b)
                b.deleteLater()
            except Exception:
                pass
        self._neighbor_buttons = []
        self.neighbor_box.setVisible(False)
        self.neighbor_label.setVisible(False)

    def _render_neighbors(self, model, parsed, cap) -> None:
        cap_mhz = int(cap.limit_mhz) if (cap is not None and cap.continuous_ok and cap.limit_mhz > 0) else 0
        values = []
        if model is not None and getattr(model, "quantized", False) and parsed:
            for v in model.neighbors(parsed, span=2):
                if cap_mhz > 0 and v > cap_mhz:
                    continue
                if v > 0 and v not in values:
                    values.append(v)
        values = values[:4]
        sig = (getattr(model, "kind", ""), getattr(model, "tick_us", 0), getattr(model, "ticks_per_frame", 0),
               getattr(model, "fw_version", ""), parsed, cap_mhz, tuple(values), self._lang, self._font_scale)
        if sig == self._neighbor_sig:
            return
        self._neighbor_sig = sig
        self._clear_neighbors()
        if not values:
            return
        self.neighbor_label.setText(_tr("ui.rate.neighbors"))
        self.neighbor_label.setVisible(True)
        self.neighbor_box.setVisible(True)
        h = FS.scaled_px(24, self._font_scale)
        for i, v in enumerate(values):
            b = QPushButton(RC.format_mhz(v) + " Hz")
            b.setObjectName("link")
            b.setAutoDefault(False)
            b.setDefault(False)
            b.setMinimumHeight(h)
            b.setToolTip(_tr("ui.rate.neighbor_tip", hz=RC.format_mhz(v)))
            b.setAccessibleName(_tr("ui.rate.neighbor_tip", hz=RC.format_mhz(v)))
            b.clicked.connect(lambda checked=False, val=v: self._on_neighbor(val))
            self.neighbor_grid.addWidget(b, i // 2, i % 2)
            self._neighbor_buttons.append(b)

    # ------------------------------------------------------------------ refresh | ZH: 刷新
    def _set_label(self, label: QLabel, text: str) -> None:
        if label.text() != text:
            label.setText(text)
        if label.toolTip() != text:
            label.setToolTip(text)

    def _refresh_all(self) -> None:
        cap = self._cap
        host_disabled = not self._host_enabled
        single = self._single
        rc = self._rate_change or {}
        rc_phase = str(rc.get("phase") or "")
        rc_busy = rc_phase in ("stopping", "starting", "transition")
        cap_ok = bool(cap is not None and cap.continuous_ok and cap.limit_mhz > 0)
        single_ok = bool(cap is not None and cap.single_ok)
        parsed = self._parse_current()
        over_limit = bool(parsed is not None and cap_ok and parsed > cap.limit_mhz)
        self._over_limit = over_limit
        if host_disabled:
            disabled_reason = self._host_reason_text()
            interactive = False
        elif rc_busy:
            disabled_reason = _tr("ui.rate.disabled.stopping")
            interactive = False
        elif single:
            disabled_reason = self._cap_reason_text() if (cap is not None and not cap.single_ok) else ""
            interactive = False
        elif cap is None:
            disabled_reason = _tr("ui.rate.disabled.no_handshake")
            interactive = False
        elif not cap.continuous_ok or cap.limit_mhz <= 0:
            disabled_reason = self._cap_reason_text()
            interactive = False
        else:
            disabled_reason = ""
            interactive = True
        error_code = ""
        error_text = ""
        if interactive:
            if self._parse_error is not None:
                error_code = self._parse_error.code
                error_text = _tr(self._parse_error.key)
            elif over_limit:
                error_code = "over_limit"
                error_text = _tr("ui.rate.error.over_limit")
            elif rc_phase == "failed":
                error_code = "change_failed"
                error_text = _tr("ui.rate.change.failed",
                                 error=rc.get("error_message") or _tr("ui.rate.change.cancelled"))
        valid = bool(
            (not host_disabled and single and single_ok)
            or (interactive and not error_code and parsed is not None and cap_ok and not over_limit)
        )
        # 注：单次可开始仅取决于 caps.bit0/声明（single_ok）；连续取决于当前值有效。
        can_start = bool(not host_disabled and ((single and single_ok) or (not single and interactive and valid)))
        # 输入可编辑：交互且连续（采集中仍可编辑为待应用值）。
        input_enabled = bool(interactive)
        session_req = self._session_req_mhz()
        adjust_visible = bool(self._capturing and not host_disabled and not single and cap_ok
                              and rc_phase not in ("stopping", "starting", "transition"))
        same_as_session = bool(parsed is not None and session_req is not None and parsed == session_req)
        adjust_enabled = bool(adjust_visible and interactive and valid and parsed is not None
                              and rc_phase not in RC.RATE_CHANGE_ACTIVE_PHASES and not same_as_session)
        if adjust_enabled:
            adjust_tip = _tr("ui.rate.adjust_tip")
        elif adjust_visible and same_as_session:
            adjust_tip = _tr("ui.rate.adjust_same")
        else:
            adjust_tip = _tr("ui.rate.adjust_tip") if adjust_visible else _tr("ui.rate.adjust")
        use_cap_visible = bool(interactive and over_limit and cap_ok and cap.limit_mhz > 0)
        # 状态文案
        state_text = ""
        if disabled_reason:
            state_text = disabled_reason
        elif single:
            val = parsed if parsed is not None else (self._confirmed_mhz if isinstance(self._confirmed_mhz, int) and self._confirmed_mhz > 0 else None)
            state_text = _tr("ui.rate.single.note", value=RC.format_mhz(val) if val else "—")
        elif rc_phase in ("stopping", "starting", "transition"):
            state_text = _tr("ui.rate.change.waiting")
        elif rc_phase == "pending":
            state_text = _tr("ui.rate.change.pending", hz=rc.get("requested_text") or RC.format_mhz(parsed or 0))
        elif rc_phase == "cancelled":
            state_text = _tr("ui.rate.change.cancelled")
        elif rc_phase == "done":
            state_text = _tr("ui.rate.change.done",
                             ack=rc.get("new_mhz_ack_text") or RC.format_mhz(rc.get("new_mhz_ack", 0)),
                             old_sid=rc.get("old_sid"), new_sid=rc.get("new_sid"))
        elif self._capturing and interactive and parsed is not None and session_req is not None and parsed != session_req:
            state_text = _tr("ui.rate.change.pending", hz=RC.format_mhz(parsed))
        # 帧周期取值：优先当前有效未超限输入，其次超限时上限，再其次已确认/上限
        if parsed is not None and not over_limit:
            period_mhz = parsed
        elif over_limit and cap_ok:
            period_mhz = cap.limit_mhz
        elif isinstance(self._confirmed_mhz, int) and self._confirmed_mhz > 0 and not (cap_ok and self._confirmed_mhz > cap.limit_mhz):
            period_mhz = self._confirmed_mhz
        elif cap_ok:
            period_mhz = cap.limit_mhz
        else:
            period_mhz = 0
        # 范围/限制来源/帧周期
        if cap is not None and cap.continuous_ok and cap.limit_mhz > 0:
            range_text = _tr("ui.rate.range_line",
                             cap=RC.format_mhz(cap.limit_mhz),
                             source=self._limit_source_text(cap),
                             period=RC.format_frame_period(period_mhz))
        elif cap is not None and (cap.limit_mhz <= 0 or cap.status == "zero_limit"):
            src = self._limit_source_text(cap) if (cap.limit_source or cap.status == "zero_limit") else "—"
            range_text = _tr("ui.rate.range_zero", source=src)
        elif cap is not None and cap.status in ("mode_unsupported", "direction_unsupported", "continuous_disabled"):
            range_text = _tr("ui.rate.range_forbidden")
        elif cap is not None and cap.status in ("no_board", "no_handshake"):
            range_text = _tr("ui.rate.range_unavailable")
        else:
            range_text = _tr("ui.rate.range_unknown")
        # 定时模型与预览
        eff = self._timer_models.get("effective")
        prev = self._timer_models.get("l1_preview")
        sim_eligible = bool(eff is not None and getattr(eff, "kind", "") == "sim_passthrough"
                            and prev is not None and getattr(prev, "kind", "") == "l1_v1mini")
        if not sim_eligible:
            self._sim_preview = False
        chosen = eff
        if self._sim_preview and sim_eligible:
            chosen = prev
        preview_text = ""
        if chosen is None or parsed is None:
            preview_text = _tr("ui.rate.preview.unknown")
        else:
            pv = chosen.preview(parsed)
            if pv is None:
                preview_text = _tr("ui.rate.preview.unknown")
            elif getattr(chosen, "kind", "") == "sim_passthrough":
                preview_text = _tr("ui.rate.preview.sim", req=RC.format_mhz(parsed))
            else:
                key = "ui.rate.preview.l1_sim" if (getattr(chosen, "source", "") == "sim_preview" or self._sim_preview) else "ui.rate.preview.l1"
                preview_text = _tr(key,
                                   mode=P.MODE_NAMES.get(chosen.mode, str(chosen.mode)),
                                   tick=chosen.tick_us, ticks=chosen.ticks_per_frame,
                                   fw=chosen.fw_version or "—", hw=chosen.hw_revision or "—",
                                   req=RC.format_mhz(parsed),
                                   expected=RC.format_mhz(pv.get("expected_ack_mhz", 0)))
        # ACK 等待/确认回显
        ack_text = ""
        st = self._session
        if st is not None:
            if rc_phase in ("stopping", "starting", "transition"):
                req = rc.get("requested_text") or st.get("pending_mhz_text") or "—"
                ack_text = _tr("ui.rate.ack_waiting", req=req)
            elif st.get("waiting_ack"):
                req = st.get("pending_mhz_text") or st.get("mhz_req_text") or RC.format_mhz(parsed or 0)
                ack_text = _tr("ui.rate.ack_waiting", req=req or "—")
            elif st.get("single"):
                val = RC.format_mhz(parsed) if parsed is not None else (
                    RC.format_mhz(self._confirmed_mhz) if isinstance(self._confirmed_mhz, int) and self._confirmed_mhz > 0 else "—")
                ack_text = _tr("ui.rate.ack_single", value=val)
            elif st.get("session_present") and st.get("sid") is not None:
                req = st.get("mhz_req_text") or "—"
                ack = st.get("mhz_ack_text") or "—"
                if req != "—" and ack != "—":
                    ack_text = _tr("ui.rate.ack_line", req=req, ack=ack)
        # 应用控件
        state = {
            "interactive": interactive, "valid": valid, "can_start": can_start,
            "error_code": error_code, "error_text": error_text, "over_limit": over_limit,
            "adjust_visible": adjust_visible, "adjust_enabled": adjust_enabled,
            "use_cap_visible": use_cap_visible, "input_enabled": input_enabled,
            "state_text": state_text, "ack_text": ack_text,
        }
        self._state_cache = state
        self._rebuild_items()
        # 文本/编辑框
        self.combo.setEnabled(input_enabled)
        self.edit.setReadOnly(not input_enabled)
        placeholder = _tr("ui.rate.placeholder")
        if self.edit.placeholderText() != placeholder:
            self.edit.setPlaceholderText(placeholder)
        acc = _tr("ui.rate.input_accessible")
        if error_text:
            acc += " — " + error_text
        elif state_text:
            acc += " — " + state_text
        if self.edit.accessibleName() != acc:
            self.edit.setAccessibleName(acc)
        self.combo.setToolTip(error_text or state_text or range_text)
        self.combo.setAccessibleName(acc)
        # 标题/单位
        self._set_label(self.title_label, _tr("ui.rate.label"))
        self._set_label(self.unit_label, _tr("ui.rate.unit"))
        # 错误/超限
        self._set_label(self.error_label, error_text)
        self.error_label.setVisible(bool(error_text))
        self._set_label(self.over_label, _tr("ui.rate.over_limit_detail", value=RC.format_mhz(parsed or 0),
                                             cap=RC.format_mhz(cap.limit_mhz if cap is not None else 0)) if over_limit else "")
        self.over_label.setVisible(bool(over_limit))
        self.use_cap_btn.setText(_tr("ui.rate.use_cap", hz=RC.format_mhz(cap.limit_mhz)) if (cap is not None and cap.limit_mhz > 0) else "")
        self.use_cap_btn.setToolTip(_tr("ui.rate.use_cap", hz=RC.format_mhz(cap.limit_mhz)) if (cap is not None and cap.limit_mhz > 0) else "")
        self.use_cap_btn.setVisible(use_cap_visible)
        # 状态、范围、预览
        self._set_label(self.state_label, state_text)
        self.state_label.setVisible(bool(state_text))
        self._set_label(self.range_label, range_text)
        self._set_label(self.preview_label, preview_text)
        # 调整按钮
        self.adjust_btn.setText(_tr("ui.rate.adjust"))
        self.adjust_btn.setToolTip(adjust_tip)
        self.adjust_btn.setAccessibleName(adjust_tip)
        self.adjust_btn.setVisible(adjust_visible)
        self.adjust_btn.setEnabled(adjust_enabled)
        # 定时模型开关
        self.timer_toggle.blockSignals(True)
        self.timer_toggle.setChecked(bool(self._sim_preview))
        self.timer_toggle.blockSignals(False)
        self.timer_toggle.setText(_tr("ui.rate.timer.toggle"))
        self.timer_toggle.setToolTip(_tr("ui.rate.timer.toggle_tip"))
        self.timer_toggle.setAccessibleName(_tr("ui.rate.timer.toggle_tip"))
        self.timer_toggle.setVisible(sim_eligible)
        self.timer_toggle.setEnabled(bool(sim_eligible and not host_disabled))
        # 邻近值
        self._render_neighbors(chosen, parsed if parsed is not None else None, cap)
        # ACK
        self._set_label(self.ack_label, ack_text)
        self.ack_label.setVisible(bool(ack_text))
        # 有效性信号
        sig = (valid, error_code)
        if sig != self._last_validity:
            self._last_validity = sig
            self.validityChanged.emit(bool(valid), str(error_code))

    def _refresh_presets_if_needed(self) -> None:
        self._rebuild_items()

    # ------------------------------------------------------------------ theme/font/i18n | ZH: 主题/字号/双语
    def apply_theme(self, colors: dict) -> None:
        """ZH: 应用主题颜色到标题/错误/超限/状态/范围/预览/ACK 文本（控件本体沿用全局 QSS）。 EN: Apply theme colours to title/error/over-limit/state/range/preview/ACK text (the control chrome follows global QSS)."""
        self._colors = dict(colors or {})
        c = self._colors
        text = c.get("text", "#222222")
        weak = c.get("weak", c.get("text", "#666666"))
        accent = c.get("accent", text)
        error = c.get("error") or c.get("warn") or "#B3261E"
        specs = (
            (self.title_label, text, "font-weight:600;"),
            (self.unit_label, text, ""),
            (self.error_label, error, ""),
            (self.over_label, error, ""),
            (self.state_label, weak, ""),
            (self.range_label, weak, ""),
            (self.preview_label, weak, ""),
            (self.neighbor_label, weak, ""),
            (self.ack_label, accent, ""),
        )
        for w, color, extra in specs:
            css = f"color:{color};background:transparent;{extra}"
            if w.styleSheet() != css:
                w.setStyleSheet(css)
        self._neighbor_sig = None
        self._refresh_all()

    def apply_font_scale(self, percent: int) -> None:
        """ZH: 按应用内字号缩放组合框/按钮最小高度（不累乘，始终从基准值计算）。 EN: Scale combo/button minimum heights from base values for the in-app font scale (never multiplicative)."""
        pct = FS.normalize_percent(percent)
        self._font_scale = pct
        h = FS.scaled_px(26, pct)
        for w in (self.combo, self.adjust_btn, self.use_cap_btn):
            w.setMinimumHeight(h)
        self.edit.setMinimumHeight(FS.scaled_px(22, pct))
        for b in self._neighbor_buttons:
            b.setMinimumHeight(FS.scaled_px(24, pct))
        self._neighbor_sig = None
        self._refresh_all()

    def retranslate(self) -> None:
        """ZH: 语言切换时刷新全部固定文案与状态/预览/候选项（保留用户输入与数据）。 EN: Refresh all static copy plus state/preview/candidates on language change (preserving user input and data)."""
        self._lang = _i18n.current_language()
        self._set_label(self.title_label, _tr("ui.rate.label"))
        self._set_label(self.unit_label, _tr("ui.rate.unit"))
        self.timer_toggle.setText(_tr("ui.rate.timer.toggle"))
        self.timer_toggle.setToolTip(_tr("ui.rate.timer.toggle_tip"))
        self.timer_toggle.setAccessibleName(_tr("ui.rate.timer.toggle_tip"))
        self._set_label(self.neighbor_label, _tr("ui.rate.neighbors"))
        self._neighbor_sig = None
        self._preset_sig = None
        self._last_validity = None
        self._refresh_all()
        self._rebuild_items()

    def resizeEvent(self, e):
        super().resizeEvent(e)

    # ------------------------------------------------------------------ introspection | ZH: 测试/调试辅助
    def state_snapshot(self) -> dict:
        "ZH: 当前渲染状态快照（供测试/主窗口诊断）。 EN: Current rendered-state snapshot (for tests/main-window diagnostics)."
        return dict(self._state_cache)

    def current_session_requested(self) -> Optional[int]:
        return self._session_req_mhz()
