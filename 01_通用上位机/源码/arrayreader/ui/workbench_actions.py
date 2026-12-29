"ZH: 工作台命令表、菜单构建与首选项窗口。\n\nEN: Workbench command table, menu builders and the Preferences window."
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QAbstractSpinBox, QApplication, QCheckBox, QComboBox, QDialog,
                               QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPlainTextEdit, QPushButton, QTextEdit, QVBoxLayout,
                               QWidget)

from .. import i18n as _i18n
from ..i18n import tr as _tr
from .workspace import VIEW_PAGE


# ---------------------------------------------------------------------------
# Data model | ZH: 数据模型
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Command:
    """ZH: 一条可复用命令：稳定 ID、双语标签、可用条件/原因、快捷键展示、勾选态与回调。

    EN: One reusable command: stable ID, bilingual label, enablement/reason, shortcut hint, checked state and callback.
    """
    id: str
    label_key: Optional[str] = None
    callback: Optional[Callable[[Any], Any]] = None
    label_fn: Optional[Callable[[Any], str]] = None
    shortcut: str = ""
    enabled: Optional[Callable[[Any], bool]] = None
    reason: Optional[Callable[[Any], str]] = None
    checked: Optional[Callable[[Any], bool]] = None
    checkable: bool = False
    tooltip: Optional[Callable[[Any], str]] = None

    def text(self, win: Any) -> str:
        "ZH: 当前语言/状态下的菜单文字（不含快捷键提示）。 EN: Menu text in the current language/state (without the shortcut hint)."
        if self.label_fn is not None:
            return str(self.label_fn(win))
        return _tr(self.label_key) if self.label_key else self.id

    def display_text(self, win: Any) -> str:
        "ZH: 菜单项显示文字；快捷键只作为可见提示（不使用 Tab，避免 Qt QAction 自动解析并重复注册快捷键）。 EN: Text shown in menus; the shortcut is only a visible hint (no Tab, because Qt would auto-parse it and register a duplicate QAction shortcut)."
        text = self.text(win)
        if self.shortcut:
            text += "  ·  " + self.shortcut
        return text

    def is_enabled(self, win: Any) -> bool:
        try:
            return True if self.enabled is None else bool(self.enabled(win))
        except Exception:
            return False

    def reason_text(self, win: Any) -> str:
        if not self.is_enabled(win):
            try:
                why = self.reason(win) if self.reason is not None else ""
            except Exception:
                why = ""
            return why or _tr("ui.menu.unavailable")
        return ""

    def is_checked(self, win: Any) -> bool:
        try:
            return bool(self.checked(win)) if self.checked is not None else False
        except Exception:
            return False

    def tooltip_text(self, win: Any) -> str:
        try:
            tip = self.tooltip(win) if self.tooltip is not None else ""
        except Exception:
            tip = ""
        tip = tip or self.text(win)
        if self.shortcut:
            tip += "  " + self.shortcut
        why = self.reason_text(win)
        if why:
            tip += " — " + why
        return tip


@dataclass(frozen=True)
class DynamicItem:
    """ZH: 动态子菜单条目（最近记录、设备列表、最近使用、模拟板/示例、倍速）。

    EN: Dynamic submenu entry (recent records, devices, recent views, simulated boards/demos, playback speed).
    """
    label: str
    callback: Optional[Callable[[], Any]] = None
    enabled: bool = True
    checked: bool = False
    tooltip: str = ""


@dataclass(frozen=True)
class SubMenu:
    id: str
    label_key: str
    items: tuple = ()
    dynamic: Optional[Callable[[Any], Sequence[Any]]] = None
    enabled: Optional[Callable[[Any], bool]] = None
    reason: Optional[Callable[[Any], str]] = None
    tooltip: Optional[Callable[[Any], str]] = None

    def is_enabled(self, win: Any) -> bool:
        try:
            return True if self.enabled is None else bool(self.enabled(win))
        except Exception:
            return False

    def reason_text(self, win: Any) -> str:
        if not self.is_enabled(win):
            try:
                why = self.reason(win) if self.reason is not None else ""
            except Exception:
                why = ""
            return why or _tr("ui.menu.unavailable")
        return ""

    def tooltip_text(self, win: Any) -> str:
        try:
            tip = self.tooltip(win) if self.tooltip is not None else ""
        except Exception:
            tip = ""
        tip = tip or _tr(self.label_key)
        why = self.reason_text(win)
        if why:
            tip += " — " + why
        return tip


@dataclass(frozen=True)
class TopMenu:
    id: str
    label_key: str
    items: tuple


# ---------------------------------------------------------------------------
# Shared predicates | ZH: 共享判定
# ---------------------------------------------------------------------------
def replay_open(win: Any) -> bool:
    return getattr(win, "recording", None) is not None or getattr(win, "demo", None) is not None


def _replay_recording(win: Any) -> bool:
    return getattr(win, "recording", None) is not None


def _replay_steppable(win: Any) -> tuple[bool, str]:
    rec = getattr(win, "recording", None)
    if rec is None:
        if getattr(win, "demo", None) is not None:
            return False, _tr("ui.menu.sim.reason.static_demo")
        return False, _tr("ui.menu.sim.reason.no_recording")
    try:
        if int(rec.n) <= 1 or float(rec.duration_s()) <= 0.0:
            return False, _tr("ui.menu.sim.reason.single")
    except Exception:
        return False, _tr("ui.menu.sim.reason.single")
    return True, ""


def _replay_playable(win: Any) -> tuple[bool, str]:
    return _replay_steppable(win)


def _go_live(win: Any) -> None:
    if replay_open(win):
        win._exit_replay()
    elif getattr(getattr(win, "timeline", None), "view_paused", False):
        win.timeline.set_view_paused(False)


def _go_live_guard(win: Any) -> tuple[bool, str]:
    "ZH: 退出回放或恢复被暂停的实时视图；实时运行且未暂停时明确禁用原因。 EN: Exit replay or resume a paused live view; when live and not paused, disable with a clear reason."
    if replay_open(win):
        return True, ""
    tl = getattr(win, "timeline", None)
    if tl is not None and bool(getattr(tl, "view_paused", False)):
        return True, ""
    if tl is not None and tl.live_active():
        return False, _tr("ui.menu.sim.reason.not_paused")
    return False, _tr("ui.menu.sim.reason.no_replay")


def _pause_view_label(win: Any) -> str:
    tl = getattr(win, "timeline", None)
    return _tr("ui.timeline.resume_view") if getattr(tl, "view_paused", False) else _tr("ui.timeline.pause_view")


def _pause_view_guard(win: Any) -> tuple[bool, str]:
    tl = getattr(win, "timeline", None)
    if tl is None:
        return False, _tr("ui.menu.sim.reason.not_running")
    if replay_open(win):
        return False, _tr("ui.menu.sim.reason.no_replay")
    if tl.live_active():
        return True, ""
    return False, _tr("ui.menu.sim.reason.not_running")


def _exit_replay_guard(win: Any) -> tuple[bool, str]:
    if replay_open(win):
        return True, ""
    return False, _tr("ui.menu.sim.reason.no_replay")


def _play_pause_label(win: Any) -> str:
    return _tr("ui.timeline.pause") if getattr(win, "replay_playing", False) else _tr("ui.timeline.play")


def _play_pause_guard(win: Any) -> tuple[bool, str]:
    return _replay_playable(win)


def _edit_guard(win: Any, kind: str):
    return win._wb_edit_guard(kind)


def _edit_reason(win: Any, kind: str):
    return win._wb_edit_guard(kind)[1]


def _edit_cmd(win: Any, kind: str) -> None:
    win._wb_edit(kind)


def _speed_guard(win: Any) -> tuple[bool, str]:
    return _replay_steppable(win)


def _cmd_start_guard(win: Any, kind: Optional[str]) -> tuple[bool, str]:
    return win._wb_start_guard(kind)


def _cmd_stop_guard(win: Any, kind: str) -> tuple[bool, str]:
    return win._wb_stop_guard(kind)


def _cmd_stop(win: Any, kind: str) -> None:
    win._wb_stop_selected(kind)


def _record_guard(win: Any) -> tuple[bool, str]:
    return win._wb_record_guard()


def _record_label(win: Any) -> str:
    return win._wb_record_label()


def _toggle_record(win: Any) -> None:
    win._toggle_record()


def _demo_direction_guard(win: Any) -> tuple[bool, str]:
    "ZH: 仅离线示例且有多个方向/会话时可切换。 EN: Available only for an offline demo with multiple directions/sessions."
    demo = getattr(win, "demo", None)
    if demo is not None and len(getattr(demo, "sessions", []) or []) > 1:
        return True, ""
    return False, _tr("ui.menu.sim.reason.static_demo")


def _timeline_guard(win: Any) -> tuple[bool, str]:
    return win._wb_timeline_guard()


def _recent_records(win: Any) -> list:
    out = []
    lst = getattr(win, "rec_list", None)
    if lst is not None:
        for i in range(lst.count()):
            it = lst.item(i)
            path = it.data(Qt.UserRole)
            if not path:
                continue
            out.append(DynamicItem(it.text(), lambda p=str(path): win._load_recording(p),
                                   tooltip=str(path)))
    if not out:
        out.append(DynamicItem(_tr("ui.menu.file.recent_empty"), None, enabled=False))
    return out


def _recent_devices(win: Any) -> list:
    out = []
    boards = list(getattr(win.engine, "boards", {}).values()) if getattr(win, "engine", None) is not None else []
    for b in boards:
        src = _tr("msg.b63d8b5e42b9") if getattr(b, "source", "") == "sim" else _tr("msg.8669fc9247cd")
        label = win.engine.board_display(b) + " · " + src
        out.append(DynamicItem(label, lambda k=b.key: win._select_board(k),
                               checked=(b.key == getattr(win, "selected_key", None)),
                               tooltip=getattr(b, "uid_hex", "")))
    if not out:
        out.append(DynamicItem(_tr("ui.menu.device.none"), None, enabled=False))
    return out


def _recent_views(win: Any) -> list:
    out = []
    try:
        model = win._workspace_model
        for vid in list(model.mru):
            if vid not in VIEW_PAGE:
                continue
            title = win._workspace_title(vid)
            out.append(DynamicItem(title, lambda v=vid: win._set_page(VIEW_PAGE[v]),
                                   checked=(vid == model.active)))
    except Exception:
        pass
    if not out:
        out.append(DynamicItem(_tr("ui.menu.go.reason.none"), None, enabled=False))
    return out


_SIM_PRESETS = (
    ("msg.521946ca0df8", "l1_usb1"),
    ("msg.081b0b0c8487", "l1_usb2"),
    ("msg.3cab369e23b0", "l1_dual"),
    ("msg.506ed6298441", "l1_b"),
    ("msg.cf53ca709702", "sim23"),
    ("msg.7a3cd59d7ef4", "sim24"),
    ("msg.693fd3baafc9", "sim32"),
    ("ui.menu.sim.preset.sim100", "sim100"),
    ("msg.929e3ef0b559", "l1_old"),
)
_DEMOS = (("msg.5181316d90b6", "dialogue.bin"), ("msg.638b70041b8d", "sim_2x3_both.bin"),
          ("msg.5b1268fc8c6f", "sim_24x40_both.bin"))
_SPEEDS = ("0.25", "0.5", "1", "2", "4", "8")


def _sim_presets(win: Any) -> list:
    return [DynamicItem(_tr(k), lambda p=p: win._add_sim_preset(p)) for k, p in _SIM_PRESETS]


def _sim_demos(win: Any) -> list:
    return [DynamicItem(_tr(k), lambda f=f: win.open_demo_named(f)) for k, f in _DEMOS]


def _sim_speeds(win: Any) -> list:
    out = []
    ok, _why = _speed_guard(win)
    for s in _SPEEDS:
        val = float(s)
        out.append(DynamicItem(s + "×", lambda v=val: win._replay_set_speed(v), enabled=ok,
                               checked=abs(float(getattr(win, "_replay_speed", 1.0)) - val) < 1e-6,
                               tooltip="" if ok else _speed_guard(win)[1]))
    return out


def _lang_entries(win: Any) -> list:
    return [DynamicItem(_i18n.LANGUAGE_NAMES[code], lambda c=code: win.set_language(c, True),
                        checked=(_i18n.current_language() == code))
            for code in _i18n.SUPPORTED_LANGS]


# ---------------------------------------------------------------------------
# Command table | ZH: 命令表（菜单、齿轮、时间轴与命令面板共用）
# ---------------------------------------------------------------------------
def _view_go(name):
    return lambda w: w._wb_goto(name)


def _gesture_guard(win):
    try:
        b = win._current_board() if callable(getattr(win, "_current_board", None)) else None
    except Exception:
        b = None
    if b is None or getattr(b, "info", None) is None:
        return False, _tr("ui.gesture.reason.no_board")
    return True, ""


def _cmd(cid, key, cb=None, **kw):
    return Command(id=cid, label_key=key, callback=cb, **kw)


COMMANDS = [
    # File | ZH: 文件
    _cmd("file.open_record", "ui.menu.file.open_record", lambda w: w._open_record_dialog()),
    _cmd("file.save_recording", "ui.rec.menu.save", lambda w: w._save_recording_command(), shortcut="Ctrl+S",
         tooltip=lambda w: _tr("ui.rec.save.title")
         ),
    _cmd("file.save_as_record", "ui.rec.save_as.title", lambda w: w._save_as_record_command(), shortcut="Ctrl+Shift+S",
         enabled=lambda w: w._can_save_as_record(), reason=lambda w: _tr("ui.rec.save_as.none")),
    _cmd("file.export_csv", "ui.csv.menu", lambda w: w._open_csv_export(),
         enabled=lambda w: w._csv_export_available(), reason=lambda w: w._csv_export_reason(),
         tooltip=lambda w: _tr("ui.csv.menu.tip")),
    _cmd("file.export_point", "ui.menu.file.export_point", lambda w: w._export_point_dialog(),
         enabled=lambda w: w._wb_export_guard("point")[0], reason=lambda w: w._wb_export_guard("point")[1]),
    _cmd("file.export_matrix", "ui.menu.file.export_matrix", lambda w: w._export_matrix_dialog(),
         enabled=lambda w: w._wb_export_guard("matrix")[0], reason=lambda w: w._wb_export_guard("matrix")[1]),
    _cmd("file.export_temp", "ui.menu.file.export_temp", lambda w: w._export_temp_dialog(),
         enabled=lambda w: w._wb_export_guard("temp")[0], reason=lambda w: w._wb_export_guard("temp")[1]),
    _cmd("file.exit", "ui.menu.file.exit", lambda w: w.close()),
    # Preferences / theme / updates | ZH: 首选项、主题、更新
    _cmd("prefs.open", "ui.menu.prefs.open", lambda w: w._open_preferences()),
    _cmd("theme.pick", "ui.menu.prefs.theme_color", lambda w: w._open_theme_picker(),
         shortcut="Ctrl+K Ctrl+T", tooltip=lambda w: _tr("ui.menu.theme.tip")),
    _cmd("updates.settings", "ui.menu.prefs.updates", lambda w: w._open_software_updates()),
    _cmd("updates.check", "ui.menu.gear.check_updates", lambda w: w._open_software_updates(),
         tooltip=lambda w: _tr("ui.menu.updates.tip")),
    _cmd("lang.zh", "ui.menu.lang.zh", lambda w: w.set_language("zh-CN", True),
         checked=lambda w: _i18n.current_language() == "zh-CN"),
    _cmd("lang.en", "ui.menu.lang.en", lambda w: w.set_language("en-US", True),
         checked=lambda w: _i18n.current_language() == "en-US"),
    # Edit | ZH: 编辑
    _cmd("edit.undo", "ui.menu.edit.undo", lambda w: _edit_cmd(w, "undo"), shortcut="Ctrl+Z",
         enabled=lambda w: _edit_guard(w, "undo")[0], reason=lambda w: _edit_reason(w, "undo")),
    _cmd("edit.redo", "ui.menu.edit.redo", lambda w: _edit_cmd(w, "redo"), shortcut="Ctrl+Y",
         enabled=lambda w: _edit_guard(w, "redo")[0], reason=lambda w: _edit_reason(w, "redo")),
    _cmd("edit.cut", "ui.menu.edit.cut", lambda w: _edit_cmd(w, "cut"), shortcut="Ctrl+X",
         enabled=lambda w: _edit_guard(w, "cut")[0], reason=lambda w: _edit_reason(w, "cut")),
    _cmd("edit.copy", "ui.menu.edit.copy", lambda w: _edit_cmd(w, "copy"), shortcut="Ctrl+C",
         enabled=lambda w: _edit_guard(w, "copy")[0], reason=lambda w: _edit_reason(w, "copy")),
    _cmd("edit.paste", "ui.menu.edit.paste", lambda w: _edit_cmd(w, "paste"), shortcut="Ctrl+V",
         enabled=lambda w: _edit_guard(w, "paste")[0], reason=lambda w: _edit_reason(w, "paste")),
    _cmd("edit.select_all", "ui.menu.edit.select_all", lambda w: _edit_cmd(w, "select_all"), shortcut="Ctrl+A",
         enabled=lambda w: _edit_guard(w, "select_all")[0], reason=lambda w: _edit_reason(w, "select_all")),
    _cmd("edit.copy_heat", "ui.menu.edit.copy_heat", lambda w: w._wb_copy_heat(),
         enabled=lambda w: _edit_guard(w, "copy_heat")[0], reason=lambda w: _edit_reason(w, "copy_heat")),
    # View | ZH: 视图
    _cmd("view.palette", "ui.menu.view.palette", lambda w: w._open_palette(), shortcut="Ctrl+Shift+P"),
    _cmd("view.font_increase", "ui.menu.view.font_increase", lambda w: w._font_scale_step(10), shortcut="Ctrl+=",
         enabled=lambda w: w._font_scale_can_step(10), reason=lambda w: _tr("ui.menu.view.font_max"),
         tooltip=lambda w: _tr("ui.menu.view.font_increase_tip")),
    _cmd("view.font_decrease", "ui.menu.view.font_decrease", lambda w: w._font_scale_step(-10), shortcut="Ctrl+-",
         enabled=lambda w: w._font_scale_can_step(-10), reason=lambda w: _tr("ui.menu.view.font_min"),
         tooltip=lambda w: _tr("ui.menu.view.font_decrease_tip")),
    _cmd("view.font_reset", "ui.menu.view.font_reset", lambda w: w._font_scale_reset(), shortcut="Ctrl+0",
         enabled=lambda w: int(getattr(w, "font_scale", 100)) != 100, reason=lambda w: _tr("ui.menu.view.font_default"),
         tooltip=lambda w: _tr("ui.menu.view.font_reset_tip")),
    _cmd("view.heatmap", "ui.menu.view.heatmap", _view_go("heatmap")),
    _cmd("view.trend", "ui.menu.view.trend", _view_go("trend")),
    _cmd("view.records", "ui.menu.view.records", _view_go("records")),
    _cmd("view.calibration", "ui.menu.view.calibration", _view_go("calibration")),
    _cmd("view.health", "ui.menu.view.health", _view_go("health")),
    _cmd("view.toggle_side", "ui.menu.view.toggle_side", lambda w: w._toggle_side(), shortcut="Ctrl+B",
         checkable=True, checked=lambda w: bool(w.side.isVisible())),
    _cmd("view.toggle_output", "ui.menu.view.toggle_output", lambda w: w._toggle_log(), shortcut="Ctrl+J",
         checkable=True, checked=lambda w: bool(w.logframe.isVisible())),
    _cmd("view.toggle_inspector", "ui.menu.view.toggle_inspector", lambda w: w._wb_toggle_inspector(),
         checkable=True, checked=lambda w: w._wb_inspector_checked(),
         tooltip=lambda w: _tr("ui.menu.view.inspector_tip")),
    _cmd("view.toggle_timeline", "ui.menu.view.toggle_timeline", lambda w: w._wb_toggle_timeline(),
         checkable=True, checked=lambda w: w.timeline.isVisible(),
         enabled=lambda w: _timeline_guard(w)[0], reason=lambda w: _timeline_guard(w)[1],
         tooltip=lambda w: _tr("ui.menu.view.timeline_tip")),
    _cmd("view.restore_layout", "ui.menu.view.restore_layout", lambda w: w._restore_default_layout()),
    _cmd("view.restore_session", "ui.menu.view.restore_session", lambda w: w._restore_last_session_workspace()),
    # Device | ZH: 设备
    _cmd("device.connect", "ui.menu.device.connect", lambda w: w._open_device_dialog()),
    _cmd("device.start", "ui.menu.device.start", lambda w: w._wb_start_capture("real"),
         enabled=lambda w: _cmd_start_guard(w, "real")[0], reason=lambda w: _cmd_start_guard(w, "real")[1],
         tooltip=lambda w: _tr("ui.menu.device.start_tip")),
    _cmd("device.stop_current", "ui.menu.device.stop_current", lambda w: _cmd_stop(w, "current"),
         enabled=lambda w: _cmd_stop_guard(w, "current")[0], reason=lambda w: _cmd_stop_guard(w, "current")[1],
         tooltip=lambda w: _tr("ui.menu.device.stop_current_tip")),
    _cmd("device.stop_all", "ui.menu.device.stop_all", lambda w: w._show_stop_all_menu(),
         enabled=lambda w: w._wb_stop_all_guard()[0], reason=lambda w: w._wb_stop_all_guard()[1],
         tooltip=lambda w: _tr("ui.menu.device.stop_all_tip")),
    _cmd("device.record", "ui.menu.device.record", _toggle_record, label_fn=_record_label,
         enabled=lambda w: _record_guard(w)[0], reason=lambda w: _record_guard(w)[1],
         tooltip=lambda w: _tr("ui.timeline.record_tip")),
    _cmd("device.diag_status", "ui.menu.device.diag_status", lambda w: w._request_status(),
         enabled=lambda w: w._wb_has_board(), reason=lambda w: _tr("ui.menu.device.reason.no_board")),
    _cmd("device.diag_info", "ui.menu.device.diag_info", lambda w: w._request_info(),
         enabled=lambda w: w._wb_has_board(), reason=lambda w: _tr("ui.menu.device.reason.no_board")),
    _cmd("device.diag_copy", "ui.menu.device.diag_copy", lambda w: w._copy_diagnostics(),
         enabled=lambda w: w._wb_has_board(), reason=lambda w: _tr("ui.menu.device.reason.no_board")),
    _cmd("device.firmware", "ui.menu.device.firmware", lambda w: w._wb_open_firmware(),
         tooltip=lambda w: _tr("ui.menu.device.firmware_tip")),
    # Wiring / swipe / raw board diagnostic (tasks 10 / 10B / 13) | ZH: 接线/划线/板端诊断
    _cmd("device.wiring", "ui.wiring.menu", lambda w: w._open_wiring_editor(),
         tooltip=lambda w: _tr("ui.wiring.menu.tip")),
    _cmd("device.wiring_gesture", "ui.gesture.menu", lambda w: w._open_gesture_wizard(),
         enabled=lambda w: _gesture_guard(w)[0], reason=lambda w: _gesture_guard(w)[1],
         tooltip=lambda w: _tr("ui.gesture.menu.tip")),
    _cmd("device.board_raw", "ui.board_raw.menu", lambda w: w._open_board_raw_dialog(),
         tooltip=lambda w: _tr("ui.board_raw.menu.tip")),
    # Simulation | ZH: 仿真
    _cmd("sim.choose_board", "ui.board.menu.choose", lambda w: w._open_board_center(),
         tooltip=lambda w: _tr("ui.board.welcome_tip")),
    _cmd("sim.start", "ui.menu.sim.start", lambda w: w._wb_start_capture("sim"),
         enabled=lambda w: _cmd_start_guard(w, "sim")[0], reason=lambda w: _cmd_start_guard(w, "sim")[1],
         tooltip=lambda w: _tr("ui.menu.sim.start_tip")),
    _cmd("sim.play_pause", "ui.menu.sim.play_pause", lambda w: w._toggle_replay_play(), label_fn=_play_pause_label,
         enabled=lambda w: _play_pause_guard(w)[0], reason=lambda w: _play_pause_guard(w)[1],
         tooltip=lambda w: _tr("ui.menu.sim.play_pause_tip")),
    _cmd("sim.switch_direction", "ui.timeline.switch_direction_menu", lambda w: w._demo_toggle_direction(),
         enabled=lambda w: _demo_direction_guard(w)[0], reason=lambda w: _demo_direction_guard(w)[1],
         tooltip=lambda w: _tr("ui.timeline.switch_direction_menu_tip")),
    _cmd("sim.pause_view", "ui.menu.sim.pause_view", lambda w: w.timeline.toggle_view_pause(), label_fn=_pause_view_label,
         enabled=lambda w: _pause_view_guard(w)[0], reason=lambda w: _pause_view_guard(w)[1],
         tooltip=lambda w: _tr("ui.timeline.pause_view_tip")),
    _cmd("sim.stop_generation", "ui.menu.sim.stop_generation", lambda w: _cmd_stop(w, "sim"),
         enabled=lambda w: _cmd_stop_guard(w, "sim")[0], reason=lambda w: _cmd_stop_guard(w, "sim")[1],
         tooltip=lambda w: _tr("ui.menu.sim.stop_generation_tip")),
    _cmd("sim.step_back", "ui.menu.sim.step_back", lambda w: w._replay_step_frame(-1),
         enabled=lambda w: _replay_steppable(w)[0], reason=lambda w: _replay_steppable(w)[1]),
    _cmd("sim.step_forward", "ui.menu.sim.step_forward", lambda w: w._replay_step_frame(1),
         enabled=lambda w: _replay_steppable(w)[0], reason=lambda w: _replay_steppable(w)[1]),
    _cmd("sim.jump_first", "ui.menu.sim.jump_first", lambda w: w._replay_jump("first"),
         enabled=lambda w: _replay_steppable(w)[0], reason=lambda w: _replay_steppable(w)[1]),
    _cmd("sim.jump_last", "ui.menu.sim.jump_last", lambda w: w._replay_jump("last"),
         enabled=lambda w: _replay_steppable(w)[0], reason=lambda w: _replay_steppable(w)[1]),
    _cmd("sim.go_live", "ui.menu.sim.go_live", _go_live,
         enabled=lambda w: _go_live_guard(w)[0], reason=lambda w: _go_live_guard(w)[1],
         tooltip=lambda w: _tr("ui.menu.sim.go_live_tip")),
    _cmd("sim.exit_replay", "ui.menu.sim.exit_replay", lambda w: w._exit_replay(),
         enabled=lambda w: _exit_replay_guard(w)[0], reason=lambda w: _exit_replay_guard(w)[1],
         tooltip=lambda w: _tr("ui.menu.sim.exit_tip")),
    # Go | ZH: 转到
    _cmd("go.prev", "ui.menu.go.prev", lambda w: w._cycle_visual(-1), shortcut="Ctrl+PgUp",
         enabled=lambda w: w._wb_go_guard()[0], reason=lambda w: w._wb_go_guard()[1]),
    _cmd("go.next", "ui.menu.go.next", lambda w: w._cycle_visual(1), shortcut="Ctrl+PgDown",
         enabled=lambda w: w._wb_go_guard()[0], reason=lambda w: w._wb_go_guard()[1]),
    _cmd("go.reopen", "ui.menu.go.reopen", lambda w: w._reopen_closed_view(), shortcut="Ctrl+Shift+T",
         enabled=lambda w: bool(w._workspace_model.closed), reason=lambda w: _tr("ui.menu.go.reason.no_closed")),
    _cmd("go.locate", "ui.menu.go.locate", lambda w: w._wb_locate_point(),
         tooltip=lambda w: _tr("ui.menu.go.locate_tip")),
    # Help | ZH: 帮助
    _cmd("help.context", "ui.menu.help.context", lambda w: w._context_help(), shortcut="F1"),
    _cmd("help.manual", "ui.menu.help.manual", lambda w: w._wb_open_manual()),
    _cmd("help.extensions", "ui.menu.help.extensions", lambda w: w._set_page(9)),
    _cmd("help.updates", "ui.menu.help.updates", lambda w: w._open_software_updates()),
    _cmd("help.about", "ui.menu.help.about", lambda w: w._show_about()),
]
COMMANDS = {c.id: c for c in COMMANDS}

# Submenus shared by the menu bar, gear menu and overflow | ZH: 顶栏、齿轮与溢出菜单共用的子菜单
PREFS_SUBMENU = SubMenu("prefs", "ui.menu.file.prefs", (
    SubMenu("language", "ui.menu.prefs.language", ("lang.zh", "lang.en")),
    SubMenu("theme", "ui.menu.prefs.theme", ("theme.pick",)),
    "-",
    "updates.settings",
))
EXPORT_SUBMENU = SubMenu("export_data", "ui.menu.file.export", (
    "file.export_csv", "-", "file.export_point", "file.export_matrix", "file.export_temp"),
    enabled=lambda w: w._csv_export_available(),
    reason=lambda w: w._csv_export_reason())
RECENT_SUBMENU = SubMenu("recent_records", "ui.menu.file.recent", dynamic=_recent_records)
SWITCH_SUBMENU = SubMenu("devices", "ui.menu.device.switch", dynamic=_recent_devices)
DIAG_SUBMENU = SubMenu("diagnostics", "ui.menu.device.diagnostics", (
    "device.diag_status", "device.diag_info", "device.diag_copy"))
ADD_SIM_SUBMENU = SubMenu("sim_add", "ui.board.adv", dynamic=_sim_presets)
DEMO_SUBMENU = SubMenu("sim_demo", "ui.menu.sim.demo", dynamic=_sim_demos)
SPEED_COMMANDS = tuple("sim.speed." + s.replace(".", "_") for s in _SPEEDS)
for _s, _cid in zip(_SPEEDS, SPEED_COMMANDS):
    _val = float(_s)
    COMMANDS[_cid] = Command(
        id=_cid, label_key=None, label_fn=lambda w, v=_s: v + "×",
        callback=lambda w, v=_val: w._replay_set_speed(v), checkable=True,
        checked=lambda w, v=_val: abs(float(getattr(w, "_replay_speed", 1.0)) - v) < 1e-6,
        enabled=lambda w: _speed_guard(w)[0], reason=lambda w: _speed_guard(w)[1])
SPEED_SUBMENU = SubMenu("sim_speed", "ui.menu.sim.speed", SPEED_COMMANDS,
                        enabled=lambda w: _speed_guard(w)[0], reason=lambda w: _speed_guard(w)[1])
GO_RECENT_SUBMENU = SubMenu("recent_views", "ui.menu.go.recent", dynamic=_recent_views)
APPEARANCE_SUBMENU = SubMenu("appearance", "ui.menu.view.appearance", ("view.font_increase", "view.font_decrease",
                                                                       "view.font_reset", "-", "theme.pick"))

TOP_MENUS = (
    TopMenu("file", "ui.menu.file", ("file.open_record", "file.save_recording", "file.save_as_record", RECENT_SUBMENU, "-", EXPORT_SUBMENU,
                                      "-", PREFS_SUBMENU, "-", "file.exit")),
    TopMenu("edit", "ui.menu.edit", ("edit.undo", "edit.redo", "-", "edit.cut", "edit.copy",
                                      "edit.paste", "edit.select_all", "-", "edit.copy_heat")),
    TopMenu("view", "ui.menu.view", ("view.palette", "-", "view.heatmap", "view.trend",
                                      "view.records", "view.calibration", "view.health", "-",
                                      "view.toggle_side", "view.toggle_output", "view.toggle_inspector",
                                      APPEARANCE_SUBMENU, "view.toggle_timeline", "-", "view.restore_layout",
                                      "view.restore_session")),
    TopMenu("device", "ui.menu.device", ("device.connect", SWITCH_SUBMENU, "-", "device.start",
                                           "device.stop_current", "device.stop_all", "device.record",
                                           "-", "device.wiring", "device.wiring_gesture", "device.board_raw",
                                           "-", DIAG_SUBMENU, "device.firmware")),
    TopMenu("simulation", "ui.menu.simulation", ("sim.choose_board", ADD_SIM_SUBMENU, DEMO_SUBMENU, "-", "sim.start",
                                                   "sim.play_pause", "sim.pause_view", "sim.stop_generation",
                                                   "sim.step_back", "sim.step_forward", "sim.jump_first",
                                                   "sim.jump_last", SPEED_SUBMENU, "-", "sim.go_live",
                                                   "sim.exit_replay")),
    TopMenu("go", "ui.menu.go", (GO_RECENT_SUBMENU, "-", "go.prev", "go.next", "go.reopen",
                                   "-", "go.locate")),
    TopMenu("help", "ui.menu.help", ("help.context", "help.manual", "help.extensions", "-",
                                       "help.updates", "help.about")),
)
TOP_MENU_MAP = {m.id: m for m in TOP_MENUS}


def _collect_submenus(items, out):
    for it in items:
        if isinstance(it, SubMenu):
            out[it.id] = it
            _collect_submenus(it.items, out)


SUBMENUS: dict = {"prefs": PREFS_SUBMENU}
for _m in TOP_MENUS:
    _collect_submenus(_m.items, SUBMENUS)
SUBMENUS.setdefault("language", PREFS_SUBMENU.items[0])

# ZH: 全局快捷键只由 MainWindow._bind_shortcuts 用 QShortcut 注册一次；菜单仅显示提示。
# EN: Global shortcuts are registered once via QShortcut in MainWindow._bind_shortcuts; menus only display the hint.
SHORTCUT_COMMANDS = (
    ("view.palette", "Ctrl+Shift+P"),
    ("file.save_recording", "Ctrl+S"),
    ("file.save_as_record", "Ctrl+Shift+S"),
    ("theme.pick", "Ctrl+K, Ctrl+T"),
    ("view.toggle_side", "Ctrl+B"),
    ("view.toggle_output", "Ctrl+J"),
    ("view.font_increase", "Ctrl+="),
    ("view.font_increase", "Ctrl++"),
    ("view.font_decrease", "Ctrl+-"),
    ("view.font_reset", "Ctrl+0"),
    ("help.context", "F1"),
    ("prefs.open", "Ctrl+,"),
    ("go.prev", "Ctrl+PgUp"),
    ("go.next", "Ctrl+PgDown"),
    ("go.reopen", "Ctrl+Shift+T"),
)


# ---------------------------------------------------------------------------
# Menu construction | ZH: 菜单构建
# ---------------------------------------------------------------------------
def _run(callback, *args) -> None:
    if callback is not None:
        callback(*args)


def make_action(win: Any, cmd: Command) -> QAction:
    "ZH: 依据命令表创建 QAction（不注册快捷键，统一翻译/可用态/原因/勾选/回调）。\n\n    EN: Create a QAction from the command table (no shortcut registration; shared translation/enablement/reason/checked/callback)."
    act = QAction(cmd.display_text(win), win)
    act.setData(cmd.id)
    act.setProperty("command_id", cmd.id)
    if cmd.shortcut:
        # ZH: 不用 QAction 自带的 shortcut 属性，避免与 QShortcut 形成重复注册和 Ambiguous shortcut。
        # EN: Avoid QAction's built-in shortcut property so it never conflicts with the explicit QShortcut registration.
        act.setProperty("wb_shortcut", cmd.shortcut)
    if cmd.checkable:
        act.setCheckable(True)
        act.setChecked(cmd.is_checked(win))
    act.setEnabled(cmd.is_enabled(win))
    tip = cmd.tooltip_text(win)
    act.setToolTip(tip)
    act.setStatusTip(tip)
    if cmd.callback is not None:
        act.triggered.connect(lambda checked=False, c=cmd: _run(c.callback, win))
    return act


def _refresh_action(win: Any, act: QAction, cmd: Command) -> None:
    act.setText(cmd.display_text(win))
    act.setEnabled(cmd.is_enabled(win))
    if cmd.checkable:
        act.setChecked(cmd.is_checked(win))
    tip = cmd.tooltip_text(win)
    act.setToolTip(tip)
    act.setStatusTip(tip)


def _refresh_submenu_action(win: Any, act: QAction, spec: SubMenu) -> None:
    act.setText(_tr(spec.label_key))
    act.setEnabled(spec.is_enabled(win))
    tip = spec.tooltip_text(win)
    act.setToolTip(tip)
    act.setStatusTip(tip)


def _fill_dynamic(win: Any, menu: QMenu, spec: SubMenu) -> None:
    "ZH: 重建动态子菜单（最近记录/设备/最近使用/模拟板/示例/倍速）。\n\n    EN: Rebuild dynamic submenus (recent records/devices/views, simulated boards/demos, playback speed)."
    menu.blockSignals(True)
    try:
        menu.clear()
        items = list(spec.dynamic(win) or []) if spec.dynamic is not None else []
        if not items:
            items = [DynamicItem(_tr("ui.menu.empty"), None, enabled=False)]
        for it in items:
            if it == "-":
                menu.addSeparator()
                continue
            act = QAction(it.label, menu)
            if it.checked:
                act.setCheckable(True)
                act.setChecked(True)
            if not it.enabled:
                act.setEnabled(False)
                if it.tooltip:
                    act.setToolTip(it.tooltip)
            if it.callback is not None:
                act.triggered.connect(lambda checked=False, cb=it.callback: _run(cb))
            if it.tooltip:
                act.setToolTip(it.tooltip)
                act.setStatusTip(it.tooltip)
            menu.addAction(act)
    finally:
        menu.blockSignals(False)


def _populate_items(win: Any, menu: QMenu, items) -> None:
    for item in items:
        if item == "-":
            menu.addSeparator()
            continue
        if isinstance(item, SubMenu):
            sub = QMenu(_tr(item.label_key), menu)
            sub.setToolTipsVisible(True)
            sub.setProperty("wb_submenu_id", item.id)
            _populate_items(win, sub, item.items)
            act = menu.addMenu(sub)
            act.setProperty("wb_submenu_id", item.id)
            _refresh_submenu_action(win, act, item)
            if item.dynamic is not None:
                _fill_dynamic(win, sub, item)
                sub.aboutToShow.connect(lambda w=win, m=sub, sp=item: _fill_dynamic(w, m, sp))
            else:
                sub.aboutToShow.connect(lambda w=win, m=sub: refresh_menu(w, m))
            continue
        cmd = COMMANDS.get(item)
        if cmd is not None:
            menu.addAction(make_action(win, cmd))


def build_menu(win: Any, menu_id: str) -> QMenu:
    "ZH: 构建顶层菜单（文件/编辑/视图/设备/仿真/转到/帮助），供顶栏使用。\n\n    EN: Build a top-level menu (File/Edit/View/Device/Simulation/Go/Help) for the menu bar."
    top = TOP_MENU_MAP[menu_id]
    menu = QMenu(_tr(top.label_key), win)
    menu.setToolTipsVisible(True)
    menu.setProperty("wb_menu_id", menu_id)
    menu.setAccessibleName(_tr(top.label_key).replace("&", ""))
    _populate_items(win, menu, top.items)
    menu.aboutToShow.connect(lambda w=win, m=menu: refresh_menu(w, m))
    return menu


def refresh_menu(win: Any, menu: QMenu) -> None:
    "ZH: 刷新菜单文字、可用条件、原因、勾选态与子菜单。\n\n    EN: Refresh menu labels, enablement, reasons, checked state and submenus."
    mid = menu.property("wb_menu_id")
    sid = menu.property("wb_submenu_id")
    spec = TOP_MENU_MAP.get(mid) if mid else (SUBMENUS.get(sid) if sid else None)
    if spec is not None:
        title = _tr(spec.label_key)
        if menu.title() != title:
            menu.setTitle(title)
    for act in list(menu.actions()):
        sub = act.menu()
        if sub is not None:
            refresh_menu(win, sub)
            sub_id = act.property("wb_submenu_id")
            if sub_id and sub_id in SUBMENUS:
                _refresh_submenu_action(win, act, SUBMENUS[sub_id])
            continue
        cid = act.property("command_id")
        if cid and cid in COMMANDS:
            _refresh_action(win, act, COMMANDS[cid])


def refresh_menu_bar(win: Any) -> None:
    "ZH: 刷新顶栏菜单标题、菜单动作与各菜单状态；语言切换与状态变化时调用。\n\n    EN: Refresh menu-bar titles, actions and menu states; called after language and state changes."
    for top in TOP_MENUS:
        action = getattr(win, "menu_bar_actions", {}).get(top.id)
        menu = getattr(win, "menus", {}).get(top.id)
        if action is not None:
            action.setText(_tr(top.label_key))
        if menu is not None:
            refresh_menu(win, menu)
    for top in TOP_MENUS:
        menu = getattr(win, "menus", {}).get(top.id)
        if menu is not None:
            menu.setAccessibleName(_tr(top.label_key).replace("&", ""))


def build_gear_menu(win: Any) -> QMenu:
    "ZH: 左下管理齿轮的同源菜单：首选项、颜色主题、语言、检查软件更新。\n\n    EN: Shared menu from the bottom-left gear: Preferences, Color Theme, Language and Check for Updates."
    menu = QMenu(win.rail_settings)
    menu.setToolTipsVisible(True)
    menu.addAction(make_action(win, COMMANDS["prefs.open"]))
    menu.addAction(make_action(win, COMMANDS["theme.pick"]))
    lang = QMenu(_tr("ui.menu.prefs.language"), menu)
    lang.setToolTipsVisible(True)
    lang.setProperty("wb_submenu_id", "language")
    _populate_items(win, lang, ("lang.zh", "lang.en"))
    lang.aboutToShow.connect(lambda w=win, m=lang: refresh_menu(w, m))
    menu.addMenu(lang)
    menu.addAction(make_action(win, COMMANDS["updates.check"]))
    return menu


def build_timeline_menu(win: Any) -> QMenu:
    "ZH: 底部时间轴“更多”菜单，复用同一命令表。\n\n    EN: Bottom timeline More menu, reusing the same command table."
    menu = QMenu(win.timeline.more_btn if hasattr(win, "timeline") else win)
    menu.setToolTipsVisible(True)
    menu.addAction(make_action(win, COMMANDS["sim.switch_direction"]))
    menu.addSeparator()
    for cid in ("sim.step_back", "sim.step_forward", "sim.jump_first", "sim.jump_last"):
        menu.addAction(make_action(win, COMMANDS[cid]))
    menu.addSeparator()
    speed = QMenu(_tr("ui.menu.sim.speed"), menu)
    speed.setToolTipsVisible(True)
    speed.setProperty("wb_submenu_id", "sim_speed")
    _populate_items(win, speed, SPEED_COMMANDS)
    speed.aboutToShow.connect(lambda w=win, m=speed: refresh_menu(w, m))
    _refresh_submenu_action(win, menu.addMenu(speed), SPEED_SUBMENU)
    menu.addSeparator()
    for cid in ("sim.pause_view", "sim.stop_generation", "sim.exit_replay", "device.record", "file.save_recording", "file.save_as_record"):
        menu.addAction(make_action(win, COMMANDS[cid]))
    return menu


def build_overflow_menu(win: Any, hidden_ids) -> QMenu:
    "ZH: 窄屏溢出菜单：按顺序列出被收起的尾部菜单与固定首选项入口，不迁移主题按钮。\n\n    EN: Narrow overflow menu: lists hidden tail menus in order plus a fixed Preferences entry, without migrating theme buttons."
    menu = QMenu(win.top_more_btn)
    menu.setToolTipsVisible(True)
    for mid in hidden_ids:
        top = TOP_MENU_MAP.get(mid)
        if top is None:
            continue
        sub = QMenu(_tr(top.label_key), menu)
        sub.setToolTipsVisible(True)
        sub.setProperty("wb_menu_id", mid)
        _populate_items(win, sub, top.items)
        sub.aboutToShow.connect(lambda w=win, m=sub: refresh_menu(w, m))
        menu.addMenu(sub)
    if menu.actions():
        menu.addSeparator()
    menu.addAction(make_action(win, COMMANDS["prefs.open"]))
    return menu


# ---------------------------------------------------------------------------
# Preferences dialog | ZH: 首选项窗口（语言、主题、软件更新设置）
# ---------------------------------------------------------------------------
class PreferencesDialog(QDialog):
    """ZH: 真正首选项窗口：语言即时切换、主题入口（复用 _open_theme_picker）与软件更新设置入口。

    EN: Real Preferences dialog: immediate language switching, Color Theme entry (reusing _open_theme_picker) and Software Update Settings entry.
    """

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.theme_requested = False
        self.updates_requested = False
        self._entry_font_scale = int(getattr(win, "font_scale", 100))
        self._font_pct = self._entry_font_scale
        self._applied = False
        self.setModal(True)
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        self.lang_combo = QComboBox()
        for code in _i18n.SUPPORTED_LANGS:
            self.lang_combo.addItem(_i18n.LANGUAGE_NAMES[code], code)
        idx = self.lang_combo.findData(_i18n.current_language())
        if idx >= 0:
            self.lang_combo.setCurrentIndex(idx)
        self.lang_combo.currentIndexChanged.connect(self._language_changed)
        self.lang_label = QLabel()
        self.lang_combo.setAccessibleName(_tr("ui.prefs.language"))
        form.addRow(self.lang_label, self.lang_combo)
        self.theme_value = QLabel()
        self.theme_value.setWordWrap(True)
        self.theme_row = QWidget()
        tr_lay = QVBoxLayout(self.theme_row)
        tr_lay.setContentsMargins(0, 0, 0, 0)
        tr_lay.setSpacing(4)
        tr_lay.addWidget(self.theme_value)
        self.theme_btn = QPushButton()
        self.theme_btn.clicked.connect(self._choose_theme)
        tr_lay.addWidget(self.theme_btn, 0, Qt.AlignLeft)
        self.theme_label = QLabel()
        form.addRow(self.theme_label, self.theme_row)
        # ZH: 外观字号：即时预览，应用才保存；取消/Esc/关闭恢复进入时的字号。 EN: Appearance font size: live preview, saved only on Apply; Cancel/Esc/close restores the entry scale.
        self.font_row = QWidget()
        fl = QVBoxLayout(self.font_row)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(3)
        frow = QHBoxLayout()
        frow.setContentsMargins(0, 0, 0, 0)
        frow.setSpacing(5)
        self.font_minus = QPushButton("−")
        self.font_minus.setFixedWidth(34)
        self.font_minus.clicked.connect(lambda checked=False: self._step_font(-10))
        frow.addWidget(self.font_minus)
        self.font_value = QLabel("")
        self.font_value.setMinimumWidth(52)
        self.font_value.setAlignment(Qt.AlignCenter)
        frow.addWidget(self.font_value)
        self.font_plus = QPushButton("+")
        self.font_plus.setFixedWidth(34)
        self.font_plus.clicked.connect(lambda checked=False: self._step_font(10))
        frow.addWidget(self.font_plus)
        self.font_reset = QPushButton("")
        self.font_reset.clicked.connect(lambda checked=False: self._preview_font(100))
        frow.addWidget(self.font_reset)
        frow.addStretch(1)
        fl.addLayout(frow)
        self.font_sample = QLabel("")
        self.font_sample.setWordWrap(True)
        fl.addWidget(self.font_sample)
        self.font_label = QLabel()
        form.addRow(self.font_label, self.font_row)
        # ZH: 数据与记录：默认保存位置仅作保存面板起始位置，绝不启用自动保存；取消不记住未确认路径。 EN: Data and recordings: default save location only seeds the save panel and never enables auto-save; cancelled choices are not remembered.
        self.records_row = QWidget()
        rl = QVBoxLayout(self.records_row)
        rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(4)
        rr = QHBoxLayout(); rr.setContentsMargins(0, 0, 0, 0); rr.setSpacing(5)
        self.record_parent_edit = QLineEdit()
        self.record_parent_edit.setPlaceholderText(_tr("ui.prefs.records_hint"))
        try:
            self.record_parent_edit.setText(str(win.settings.value("record/save_parent", "") or ""))
        except Exception:
            pass
        rr.addWidget(self.record_parent_edit, 1)
        self.record_choose_btn = QPushButton()
        self.record_choose_btn.clicked.connect(self._choose_record_parent)
        rr.addWidget(self.record_choose_btn)
        self.record_clear_btn = QPushButton()
        self.record_clear_btn.clicked.connect(lambda checked=False: self.record_parent_edit.setText(""))
        rr.addWidget(self.record_clear_btn)
        rl.addLayout(rr)
        self.record_remember = QCheckBox()
        try:
            self.record_remember.setChecked(str(win.settings.value("record/remember_parent", "0")).lower() in ("1", "true", "yes"))
        except Exception:
            pass
        rl.addWidget(self.record_remember, 0, Qt.AlignLeft)
        self.record_hint = QLabel(); self.record_hint.setWordWrap(True); self.record_hint.setObjectName("tiny")
        rl.addWidget(self.record_hint)
        self.records_label = QLabel()
        form.addRow(self.records_label, self.records_row)
        # ZH: 08：CSV 默认导出位置/记住成功位置与 07 的记录保存位置分离；仅作导出起始位置，不触发导出。
        # EN: 08: CSV default export location / remember-success are separate from 07 recording save location; they only seed the export dialog and never trigger export.
        self.csv_export_row = QWidget()
        cl = QVBoxLayout(self.csv_export_row)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(4)
        cr = QHBoxLayout(); cr.setContentsMargins(0, 0, 0, 0); cr.setSpacing(5)
        self.csv_parent_edit = QLineEdit()
        try:
            self.csv_parent_edit.setText(str(win.settings.value("csv/default_dir", "") or ""))
        except Exception:
            pass
        cr.addWidget(self.csv_parent_edit, 1)
        self.csv_choose_btn = QPushButton()
        self.csv_choose_btn.clicked.connect(self._choose_csv_parent)
        cr.addWidget(self.csv_choose_btn)
        self.csv_clear_btn = QPushButton()
        self.csv_clear_btn.clicked.connect(lambda checked=False: self.csv_parent_edit.setText(""))
        cr.addWidget(self.csv_clear_btn)
        cl.addLayout(cr)
        self.csv_remember = QCheckBox()
        try:
            self.csv_remember.setChecked(str(win.settings.value("csv/remember_dir", "0")).lower() in ("1", "true", "yes"))
        except Exception:
            pass
        cl.addWidget(self.csv_remember, 0, Qt.AlignLeft)
        self.csv_hint = QLabel(); self.csv_hint.setWordWrap(True); self.csv_hint.setObjectName("tiny")
        cl.addWidget(self.csv_hint)
        self.csv_label = QLabel()
        form.addRow(self.csv_label, self.csv_export_row)
        self.updates_value = QLabel()
        self.updates_value.setWordWrap(True)
        self.updates_row = QWidget()
        up_lay = QVBoxLayout(self.updates_row)
        up_lay.setContentsMargins(0, 0, 0, 0)
        up_lay.setSpacing(4)
        up_lay.addWidget(self.updates_value)
        self.updates_btn = QPushButton()
        self.updates_btn.clicked.connect(self._open_updates)
        up_lay.addWidget(self.updates_btn, 0, Qt.AlignLeft)
        self.updates_label = QLabel()
        form.addRow(self.updates_label, self.updates_row)
        lay.addLayout(form)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setObjectName("tiny")
        lay.addWidget(self.hint)
        self.font_hint = QLabel()
        self.font_hint.setWordWrap(True)
        self.font_hint.setObjectName("tiny")
        lay.addWidget(self.font_hint)
        self.entry_hint = QLabel()
        self.entry_hint.setWordWrap(True)
        self.entry_hint.setObjectName("tiny")
        lay.addWidget(self.entry_hint)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = QPushButton()
        self.cancel_btn.clicked.connect(lambda checked=False: self.reject())
        row.addWidget(self.cancel_btn)
        self.apply_btn = QPushButton()
        self.apply_btn.setObjectName("primary")
        self.apply_btn.setDefault(True)
        self.apply_btn.clicked.connect(lambda checked=False: self._apply_font())
        row.addWidget(self.apply_btn)
        self.close_btn = self.apply_btn
        lay.addLayout(row)
        self._retranslate()
        self.resize(520, 390)

    def _theme_name(self) -> str:
        try:
            from .theme import resolve
            data = resolve(self.win.theme_id, self.win.themes)
            if _i18n.current_language() == "en-US":
                return str(data.get("name_en", data.get("name", self.win.theme_id)))
            return str(data.get("name", getattr(self.win, "theme_id", "")))
        except Exception:
            return str(getattr(self.win, "theme_id", ""))

    def _retranslate(self) -> None:
        self.setWindowTitle(_tr("ui.prefs.title"))
        self.lang_label.setText(_tr("ui.prefs.language"))
        self.theme_label.setText(_tr("ui.prefs.theme"))
        self.theme_value.setText(_tr("ui.prefs.theme_hint", _0=self._theme_name()))
        self.theme_btn.setText(_tr("ui.prefs.choose_theme"))
        self.updates_label.setText(_tr("ui.prefs.updates"))
        _uhint = _tr("ui.prefs.updates_hint")
        try:
            _pol = getattr(self.win, "update_policy", None)
            if _pol is not None:
                _s = _pol.summary(); _en = _i18n.current_language() == "en-US"
                _mn = (_s.mode_en if _en else _s.mode_zh) or _s.mode
                _net = _tr("ui.update.policy.network_on") if _s.allow_network else _tr("ui.update.policy.network_off")
                _rs = (_s.reason_en if _en else _s.reason_zh) or ""
                _uhint = _tr("ui.update.policy.effective", _0=_mn, _1=_net, _2=_rs) + "\n" + _uhint
                if getattr(_s, "mode", "") in ("download_ask", "update_on_exit") or bool(getattr(_s, "auto_download", False)):
                    _uhint = _tr("ui.update.policy.capability_not_enabled") + "\n" + _uhint
        except Exception:
            pass
        self.updates_value.setText(_uhint)
        self.updates_btn.setText(_tr("ui.prefs.open_updates"))
        self.hint.setText(_tr("ui.prefs.hint"))
        self.entry_hint.setText(_tr("ui.prefs.entry_hint"))
        self.records_label.setText(_tr("ui.prefs.records"))
        self.record_choose_btn.setText(_tr("ui.prefs.choose_folder"))
        self.record_clear_btn.setText(_tr("ui.prefs.clear_folder"))
        self.record_remember.setText(_tr("ui.prefs.remember_parent"))
        self.record_hint.setText(_tr("ui.prefs.records_hint"))
        self.record_parent_edit.setAccessibleName(_tr("ui.prefs.save_parent"))
        self.csv_label.setText(_tr("ui.csv.prefs.default_dir"))
        self.csv_choose_btn.setText(_tr("ui.prefs.choose_folder"))
        self.csv_clear_btn.setText(_tr("ui.prefs.clear_folder"))
        self.csv_remember.setText(_tr("ui.csv.prefs.remember"))
        self.csv_hint.setText(_tr("ui.csv.prefs.default_dir_hint"))
        self.csv_parent_edit.setAccessibleName(_tr("ui.csv.prefs.default_dir"))
        self.font_label.setText(_tr("ui.prefs.font"))
        self.font_hint.setText(_tr("ui.prefs.font_hint"))
        self.font_sample.setText(_tr("ui.prefs.font.sample"))
        self.font_minus.setToolTip(_tr("ui.prefs.font.decrease")); self.font_minus.setAccessibleName(_tr("ui.prefs.font.decrease"))
        self.font_plus.setToolTip(_tr("ui.prefs.font.increase")); self.font_plus.setAccessibleName(_tr("ui.prefs.font.increase"))
        self.font_reset.setText(_tr("ui.prefs.font.reset"))
        self.apply_btn.setText(_tr("ui.prefs.apply"))
        self.cancel_btn.setText(_tr("ui.prefs.cancel"))
        self.theme_btn.setToolTip(_tr("ui.menu.theme.tip"))
        self.updates_btn.setToolTip(_tr("ui.menu.updates.tip"))
        self._update_font_controls()

    def _language_changed(self, index: int) -> None:
        code = self.lang_combo.itemData(index)
        if not code:
            return
        if self.win.set_language(str(code), True):
            self._retranslate()

    def _update_font_controls(self) -> None:
        try:
            from . import font_scale as _fs
        except Exception:
            _fs = None
        pct = int(self._font_pct)
        self.font_value.setText(f"{pct}%")
        self.font_value.setAccessibleName(_tr("ui.prefs.font") + f" {pct}%")
        if _fs is not None:
            self.font_minus.setEnabled(_fs.can_step(pct, -10))
            self.font_plus.setEnabled(_fs.can_step(pct, 10))
            self.font_reset.setEnabled(pct != 100)

    def _preview_font(self, pct) -> None:
        try:
            from . import font_scale as _fs
            new = _fs.normalize_percent(pct)
        except Exception:
            new = 100
        self._font_pct = int(new)
        if int(getattr(self.win, "font_scale", 100)) != self._font_pct:
            try:
                self.win._set_font_scale(self._font_pct, persist=False)
            except Exception:
                pass
        self._update_font_controls()

    def _step_font(self, delta: int) -> None:
        try:
            from . import font_scale as _fs
            steps = 1 if int(delta) > 0 else (-1 if int(delta) < 0 else 0)
            self._preview_font(_fs.step_percent(self._font_pct, steps))
        except Exception:
            pass

    def _revert_font(self) -> None:
        if int(getattr(self.win, "font_scale", 100)) != self._entry_font_scale:
            try:
                self.win._set_font_scale(self._entry_font_scale, persist=False)
            except Exception:
                pass
        self._font_pct = self._entry_font_scale
        self._update_font_controls()

    def _choose_csv_parent(self) -> None:
        start = self.csv_parent_edit.text().strip() or str(Path.home())
        p = QFileDialog.getExistingDirectory(self, _tr("ui.csv.loc.browse_title"), start)
        if p:
            self.csv_parent_edit.setText(p)

    def _choose_record_parent(self) -> None:
        start = self.record_parent_edit.text().strip() or str(Path.home())
        p = QFileDialog.getExistingDirectory(self, _tr("ui.rec.save.choose_parent_title"), start)
        if p:
            self.record_parent_edit.setText(p)

    def _apply_font(self) -> None:
        try:
            self.win._set_font_scale(self._font_pct, persist=True)
        except Exception:
            pass
        try:
            s = self.win.settings
            parent = self.record_parent_edit.text().strip()
            if parent:
                s.setValue("record/save_parent", parent)
            else:
                s.remove("record/save_parent")
            s.setValue("record/remember_parent", "1" if self.record_remember.isChecked() else "0")
            csv_parent = self.csv_parent_edit.text().strip()
            if csv_parent:
                s.setValue("csv/default_dir", csv_parent)
            else:
                s.remove("csv/default_dir")
            s.setValue("csv/remember_dir", "1" if self.csv_remember.isChecked() else "0")
            s.sync()
        except Exception:
            pass
        self._applied = True
        self.accept()

    def reject(self):
        if not getattr(self, "_applied", False):
            self._revert_font()
        super().reject()

    def closeEvent(self, e):
        if not getattr(self, "_applied", False):
            self._revert_font()
        super().closeEvent(e)

    def _choose_theme(self) -> None:
        self._revert_font()
        self.theme_requested = True
        self._applied = True
        self.accept()

    def _open_updates(self) -> None:
        self._revert_font()
        self.updates_requested = True
        self._applied = True
        self.accept()


# ---------------------------------------------------------------------------
# Small helpers for tests/tools | ZH: 测试与工具助手
# ---------------------------------------------------------------------------
def command(cmd_id: str) -> Optional[Command]:
    return COMMANDS.get(cmd_id)


def menu_names() -> list:
    return [m.id for m in TOP_MENUS]


def shortcut_commands() -> tuple:
    return SHORTCUT_COMMANDS
