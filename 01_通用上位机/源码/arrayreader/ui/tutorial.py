"""ZH: 工作台教程 UI 层：非阻塞浮层/聚光、演示示意、主题/字号/语言自适应、宿主入口挂钩与定位回退。

EN: Workbench tutorial UI layer: non-blocking overlay/spotlight, in-memory demo schematics, theme/font/language adaptation, host entry hooks and locate fallbacks.

ZH: 只依赖 PySide6 与引擎 arrayreader.tutorial；不编辑 mainwindow.py/workbench_actions.py/i18n JSON。
EN: Depends only on PySide6 and arrayreader.tutorial; never edits mainwindow.py/workbench_actions.py or i18n JSON.
"""
from __future__ import annotations

import sys
import time
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any, Callable, Iterable, Mapping, Sequence

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent, QPainter, QPainterPath, QPen, QBrush
from PySide6.QtWidgets import (
    QAbstractScrollArea, QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QMenu,
    QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from arrayreader import i18n as _i18n
from arrayreader import tutorial as T
from . import font_scale as FS

APP_VERSION = "1.3.4"


def _tr(key: str, **params: Any) -> str:
    return _i18n.tr(key, **params)


# ---------------------------------------------------------------------------
# Stable target selector map (also documented in LEAD_INTEGRATION.md) | ZH: 稳定目标映射表（LEAD_INTEGRATION 同步说明）
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class TargetSelector:
    "ZH: 目标控件映射：优先稳定 objectName（由集成方赋给控件），再退回现有属性路径；page 仅用于“定位到这里”。 EN: Target mapping: prefer stable objectName (assigned by integrator), then existing attribute paths; page is used only by Locate."
    target_id: str
    label_key: str
    object_names: tuple[str, ...] = ()
    attrs: tuple[str, ...] = ()
    page: str | None = None
    needs_side: bool = False


def _sel(target_id: str, *, object_names=(), attrs=(), page=None, needs_side=False) -> TargetSelector:
    return TargetSelector(target_id=target_id, label_key="ui.tutorial.target.%s.label" % target_id,
                          object_names=tuple(object_names), attrs=tuple(attrs), page=page, needs_side=needs_side)


# ZH: objectName 可由 lead/集成方在真实控件上设置；未设置时退回现有属性路径，因此当前版本不会崩溃。
# EN: The lead/integrator may assign objectNames on real widgets; without them we fall back to existing attributes so current builds never crash.
TARGET_SELECTORS: dict[str, TargetSelector] = {s.target_id: s for s in (
    _sel("welcome.select_board", object_names=("tutorialSelectBoard",), attrs=("welcome_buttons.0", "btn_experience"), page="welcome"),
    _sel("board_center.list", object_names=("tutorialBoardList", "boardList"), attrs=("board_center_page.board_list",), page="boards"),
    _sel("board_center.connect", object_names=("tutorialBoardConnect",), attrs=("board_center_page.connect_btn",), page="boards"),
    _sel("side.rate", object_names=("tutorialRateInput", "rateEdit"), attrs=("rate_editor.edit", "rate_editor", "rate_edit", "rate_input", "frame_rate_edit", "rate_combo"), needs_side=True),
    _sel("side.mode", object_names=("tutorialModeCombo",), attrs=("mode_combo",), needs_side=True),
    _sel("side.wiring", object_names=("tutorialWiringButton",), attrs=("wiring_btn", "btn_wiring", "wiring_button", "wiring_open_btn"), needs_side=True),
    _sel("side.devices", object_names=("tutorialDeviceTree",), attrs=("tree",), needs_side=True),
    _sel("wiring.panel", object_names=("tutorialWiringPanel", "wiringPanel", "wiringEditor"), attrs=("wiring_editor", "wiring_editor_panel", "wiring_panel")),
    _sel("wiring.batch", object_names=("tutorialWiringBatch",), attrs=("wiring_batch_btn", "batch_paste_btn", "wiring_batch")),
    _sel("wiring.preview", object_names=("tutorialWiringPreview", "wiringPreviewPanel", "wiringGrid"), attrs=("wiring_editor.preview_panel", "wiring_preview_btn", "wiring_preview", "preview_wiring_btn")),
    _sel("wiring.gesture", object_names=("tutorialWiringGesture", "gestureWizardPanel", "gestureGuide"), attrs=("gesture_wizard", "wiring_gesture_wizard", "wiring_gesture_btn", "stroke_wiring_btn", "wiring_gesture")),
    _sel("wiring.apply", object_names=("tutorialWiringApply", "wiringApplyBtn"), attrs=("wiring_editor.apply_btn", "wiring_apply_btn", "apply_wiring_btn", "wiring_apply")),
    _sel("wiring.unused", object_names=("tutorialWiringUnused", "wiringUnusedLabel", "wiringConfirmUnusedBtn"), attrs=("wiring_editor.unused_label", "wiring_editor.confirm_unused_btn", "wiring_unused_list", "unused_lines_list", "wiring_unused", "wiring_panel")),
    _sel("heat.start", object_names=("tutorialSimStart",), attrs=("hm_sim_start_btn",), page="heatmap"),
    _sel("heat.view", object_names=("tutorialHeatmap", "tutorialHeatmapView"), attrs=("heat",), page="heatmap"),
    _sel("timeline.record", object_names=("tutorialRecordButton",), attrs=("timeline.record_btn",)),
    _sel("timeline.export", object_names=("tutorialExportButton", "exportCsvButton"), attrs=("timeline.export_btn", "rec_export_btn", "export_csv_btn", "export_btn")),
    _sel("records.records", object_names=("tutorialRecordsList",), attrs=("rec_list",), page="records"),
    _sel("device.stop_all", object_names=("tutorialStopAll",), attrs=("stop_all_btn",)),
    _sel("device.connect_serial", object_names=("tutorialConnectReal",), attrs=("btn_connect_serial",), needs_side=True),
    _sel("device.status", object_names=("tutorialDeviceStatus",), attrs=("sb_state",)),
    _sel("status.rate", object_names=("tutorialRateStatus",), attrs=("sb_items.rate", "sb_state")),
    _sel("help.help", object_names=("tutorialHelpButton",), attrs=("help_context_btn", "help_inline", "help_btn"), page="help"),
    _sel("sensor.panel", object_names=("tutorialSensorPanel",), attrs=("sensor_library_panel",), page="calibration"),
    _sel("sensor.curve", object_names=("sensorCurveChart",), attrs=("sensor_library_panel.library_view.chart",), page="calibration"),
    _sel("sensor.list", object_names=("sensorLibraryList",), attrs=("sensor_library_panel.library_view.list_widget",), page="calibration"),
    _sel("sensor.apply", object_names=("tutorialSensorApply",), attrs=("sensor_library_panel.library_view.apply_btn",), page="calibration"),
    _sel("sensor.selector", object_names=("tutorialSensorSelector", "profileSummaryButton"), attrs=("sensor_profile_panel.selector", "sensor_profile_panel.selector.summary_btn", "sensor_selector", "sensor_combo", "side_sensor_combo")),
    _sel("sensor.binding_card", object_names=("tutorialSensorBinding",), attrs=("sensor_library_panel.binding_card",), page="calibration"),
    _sel("sensor.profile_hint", object_names=("tutorialSensorProfileHint", "profilePromptBar"), attrs=("sensor_profile_panel.prompt_bar", "sensor_profile_hint", "resume_sensor_bar", "sensor_inline_hint")),
    _sel("sensor.fixed_toggle", object_names=("tutorialSensorFixedToggle", "profileFixedCheck"), attrs=("sensor_profile_panel.prompt_bar.fixed_check", "sensor_profile_panel.selector.fixed_check", "sensor_fixed_check", "fixed_mount_check", "fixed_sensor_check")),
    _sel("sensor.resistance_only", object_names=("tutorialResistanceOnly",), attrs=("sensor_profile_panel.prompt_bar.res_btn", "resistance_only_btn", "only_resistance_btn", "sensor_resistance_only_btn", "resistance_only_action")),
    _sel("sensor.change", object_names=("tutorialChangeSensor",), attrs=("sensor_profile_panel.selector.change_btn", "sensor_profile_panel.prompt_bar.change_btn", "change_sensor_btn", "sensor_change_btn", "btn_change_sensor"), needs_side=True),
)}

# ZH: 兼容旧引用；EN: alias kept for tests/tools.
SELECTORS = TARGET_SELECTORS

_PAGE_CONST = {
    "welcome": "PAGE_WELCOME", "heatmap": "PAGE_HEAT", "trend": "PAGE_TREND",
    "calibration": "PAGE_CAL", "records": "PAGE_REC", "health": "PAGE_HEALTH",
    "diag": "PAGE_DIAG", "firmware": "PAGE_FW", "help": "PAGE_HELP",
    "extensions": "PAGE_EXTENSIONS", "boards": "PAGE_BOARDS",
}
_PAGE_FALLBACK = {"welcome": 0, "heatmap": 1, "trend": 2, "calibration": 3, "records": 4,
                  "health": 5, "diag": 6, "firmware": 7, "help": 8, "extensions": 9, "boards": 10}


def page_index(host: Any, name: str | None) -> int | None:
    "ZH: 解析页面名到当前主窗口使用的页号；优先读宿主模块常量，防页序漂移。 EN: Resolve page names to the host window indices, preferring host module constants so ordering stays in sync."
    if not name:
        return None
    const = _PAGE_CONST.get(name)
    if const:
        try:
            mod = sys.modules.get(type(host).__module__)
            val = getattr(mod, const, None) if mod is not None else None
            if isinstance(val, int) and not isinstance(val, bool):
                return val
        except Exception:
            pass
    return _PAGE_FALLBACK.get(name)


# ---------------------------------------------------------------------------
# Host inspection helpers | ZH: 宿主检查辅助
# ---------------------------------------------------------------------------
def host_colors(host: Any) -> dict[str, str]:
    "ZH: 读取主窗口当前主题色并补全回退，供浮层/自绘使用。 EN: Read current host theme colours with fallbacks for overlay/custom painting."
    base = {"bg": "#F2F2F2", "panel": "#FFFFFF", "text": "#222222", "weak": "#5D536C",
            "border": "#CFCFCF", "accent": "#705697", "onAccent": "#FFFFFF",
            "selected": "#E4F6D4", "warn": "#884900", "ok": "#1F6B3A", "error": "#A52A1A"}
    try:
        cur = dict(getattr(host, "colors", {}) or {})
    except Exception:
        cur = {}
    for k, v in cur.items():
        if isinstance(k, str) and isinstance(v, str) and v:
            base[k] = v
    return base


def host_font_scale(host: Any) -> int:
    "ZH: 读取宿主当前应用内字号比例（字重变化时浮层跟随重排）。 EN: Read the host active in-app font percent so the overlay reflows on font changes."
    raw = getattr(host, "font_scale", None)
    if raw is None:
        settings = getattr(host, "settings", None)
        if settings is not None:
            try:
                raw = FS.read_percent(settings)
            except Exception:
                raw = None
    return FS.normalize_percent(raw)


def _blend(c1: str, c2: str, t: float) -> QColor:
    a, b = QColor(c1), QColor(c2)
    if not a.isValid():
        a = QColor("#FFFFFF")
    if not b.isValid():
        b = QColor("#222222")
    t = max(0.0, min(1.0, float(t)))
    return QColor(int(a.red() + (b.red() - a.red()) * t), int(a.green() + (b.green() - a.green()) * t),
                  int(a.blue() + (b.blue() - a.blue()) * t))


def _get_attr_path(obj: Any, path: str) -> Any:
    "ZH: 解析点分属性/列表下标/字典键路径；任何失败返回 None，不抛异常。 EN: Resolve dotted attribute/list-index/dict-key paths; any failure returns None and never raises."
    cur = obj
    for part in str(path or "").split("."):
        if cur is None or part == "":
            return None
        try:
            if isinstance(cur, Mapping):
                if part in cur:
                    cur = cur[part]
                    continue
                return None
            if isinstance(cur, (list, tuple)):
                if part.lstrip("-").isdigit():
                    cur = cur[int(part)]
                    continue
                return None
            if hasattr(cur, part):
                cur = getattr(cur, part)
                continue
            if part.isdigit():
                cur = cur[int(part)]
                continue
            return None
        except Exception:
            return None
    return cur


def _find_object(host: Any, name: str) -> QWidget | None:
    "ZH: 在宿主内按稳定 objectName 找控件，多个匹配时优先当前可见项。 EN: Find a widget by stable objectName under the host; when multiple match, prefer the visible one."
    try:
        found = list(host.findChildren(QWidget, name))
    except Exception:
        found = []
    if not found:
        try:
            w = host.findChild(QWidget, name)
            if w is not None:
                found = [w]
        except Exception:
            pass
    for w in found:
        try:
            if w.isVisible():
                return w
        except Exception:
            pass
    return found[0] if found else None


def resolve_widget(host: Any, target_id: str, selector_map: Mapping[str, TargetSelector] | None = None) -> tuple[QWidget | None, TargetSelector | None]:
    "ZH: 解析目标控件：objectName 优先，再按属性路径回退；不按屏幕坐标或中文文案匹配。 EN: Resolve target widgets: objectName first, then attribute paths; never screen coordinates or localized text."
    smap = selector_map or TARGET_SELECTORS
    sel = smap.get(target_id)
    if sel is None:
        return None, None
    for name in sel.object_names:
        w = _find_object(host, name)
        if w is not None:
            return w, sel
    for attr in sel.attrs:
        w = _get_attr_path(host, attr)
        if isinstance(w, QWidget):
            return w, sel
    return None, sel


@dataclass(frozen=True)
class TargetState:
    "ZH: 目标状态快照：ok/disabled 有可高亮矩形；hidden/offscreen/missing 触发回退说明。 EN: Target snapshot: ok/disabled carry a highlight rect; hidden/offscreen/missing trigger fallback copy."
    target_id: str
    widget: Any
    selector: TargetSelector | None
    status: str
    rect: QRect
    full_rect: QRect
    reason_key: str = ""

    @property
    def available(self) -> bool:
        return self.status in ("ok", "disabled")

    @property
    def needs_fallback(self) -> bool:
        return self.status != "ok"


_REASON_KEYS = {
    "missing": "ui.tutorial.fallback.reason.missing",
    "hidden": "ui.tutorial.fallback.reason.hidden",
    "offscreen": "ui.tutorial.fallback.reason.offscreen",
    "disabled": "ui.tutorial.fallback.reason.disabled",
}


def inspect_widget(host: Any, target_id: str, widget: QWidget | None, selector: TargetSelector | None) -> TargetState:
    "ZH: 判断控件可见/启用/在视口内；被折叠、被页签隐藏或滚出视口都只返回原因与回退，不自动切页或改编辑。 EN: Inspect visibility/enabled/viewport; collapsed, hidden-tab or scrolled-away targets return a reason and fallback only, never auto-navigate or edit."
    if widget is None:
        return TargetState(target_id, None, selector, "missing", QRect(), QRect(), _REASON_KEYS["missing"])
    try:
        visible = bool(widget.isVisible())
    except Exception:
        visible = False
    if not visible:
        return TargetState(target_id, widget, selector, "hidden", QRect(), QRect(), _REASON_KEYS["hidden"])
    try:
        top_left = widget.mapTo(host, QPoint(0, 0))
        full = QRect(top_left, widget.size())
    except Exception:
        return TargetState(target_id, widget, selector, "missing", QRect(), QRect(), _REASON_KEYS["missing"])
    clipped = QRect(full)
    try:
        p = widget.parentWidget()
        guard = 0
        while p is not None and p is not host and guard < 64:
            guard += 1
            area = p
            if isinstance(p, QAbstractScrollArea):
                vp = p.viewport()
                if vp is not None:
                    area = vp
            try:
                if area is not host:
                    pr = QRect(area.mapTo(host, QPoint(0, 0)), area.size())
                    clipped = clipped.intersected(pr)
            except Exception:
                pass
            if clipped.isEmpty():
                break
            p = p.parentWidget()
        clipped = clipped.intersected(host.rect())
    except Exception:
        clipped = QRect(full)
    if clipped.isEmpty() or clipped.width() <= 0 or clipped.height() <= 0:
        return TargetState(target_id, widget, selector, "offscreen", QRect(), full, _REASON_KEYS["offscreen"])
    try:
        enabled = bool(widget.isEnabled())
    except Exception:
        enabled = True
    if not enabled:
        return TargetState(target_id, widget, selector, "disabled", clipped, full, _REASON_KEYS["disabled"])
    return TargetState(target_id, widget, selector, "ok", clipped, full, "")


def inspect_target(host: Any, target_id: str, selector_map: Mapping[str, TargetSelector] | None = None) -> TargetState:
    w, sel = resolve_widget(host, target_id, selector_map)
    return inspect_widget(host, target_id, w, sel)


def resolve_step_target(host: Any, step: T.TutorialStep, selector_map: Mapping[str, TargetSelector] | None = None) -> tuple[TargetState, list[TargetState]]:
    "ZH: 从步骤的多个候选目标中选最合适者：可见可用 > 禁用可见 > 隐藏/滚出 > 缺失；全部缺失仍返回首个映射以便定位打开相关页面。 EN: Pick the best step target: visible+enabled > visible+disabled > hidden/offscreen > missing; when all miss, keep the first mapping so Locate can still open its page."
    states = [inspect_target(host, tid, selector_map) for tid in step.targets]
    if not states:
        return TargetState("", None, None, "missing", QRect(), QRect(), _REASON_KEYS["missing"]), []
    for wanted in ("ok", "disabled", "hidden", "offscreen"):
        for st in states:
            if st.status == wanted:
                return st, states
    for st in states:
        if st.widget is not None:
            return st, states
    return states[0], states


# ---------------------------------------------------------------------------
# Navigation-only locator | ZH: 只做呈现定位，绝不发设备命令/改配置/写记录
# ---------------------------------------------------------------------------
def _ensure_side_visible(host: Any) -> str:
    "ZH: 仅在侧栏当前隐藏时展开侧栏；只影响视图，不切换当前板卡/会话。 EN: Expand the sidebar only when currently hidden; affects view only, never the current board/session."
    side = getattr(host, "side", None)
    if side is None:
        return ""
    try:
        if side.isVisible():
            return ""
    except Exception:
        pass
    toggle = getattr(host, "_toggle_side", None)
    if callable(toggle):
        try:
            toggle()
            return "side:show"
        except Exception:
            pass
    try:
        if hasattr(host, "_side_override") and callable(getattr(host, "_arrange", None)):
            host._side_override = True
            host._arrange()
            return "side:show"
        side.setVisible(True)
        return "side:show"
    except Exception:
        return ""


def _scroll_into_view(widget: QWidget | None) -> bool:
    "ZH: 仅把目标滚入其滚动容器；不修改输入内容或选择状态。 EN: Only scroll a target into its scroll container; never edits inputs or selections."
    if widget is None:
        return False
    try:
        p = widget.parentWidget()
        guard = 0
        while p is not None and guard < 64:
            guard += 1
            if isinstance(p, QAbstractScrollArea):
                p.ensureWidgetVisible(widget, 24, 24)
                return True
            p = p.parentWidget()
    except Exception:
        pass
    return False


def locate_target(host: Any, target_id: str, selector_map: Mapping[str, TargetSelector] | None = None) -> dict:
    "ZH: 定位到这里 的默认实现：只切到目标声明的页面、按需展开侧栏并滚入视口；不调用开始/停止/录制/保存/连接/选板。 EN: Default Locate implementation: only switch to the declared page, expand the sidebar if needed and scroll into view; never starts/stops/records/saves/connects/selects boards."
    smap = selector_map or TARGET_SELECTORS
    sel = smap.get(target_id)
    actions: list[str] = []
    if sel is None:
        return {"ok": False, "target": target_id, "actions": actions}
    if sel.page:
        if sel.page == "boards":
            fn = getattr(host, "_open_board_center", None)
            if callable(fn):
                try:
                    fn()
                    actions.append("page:boards")
                except Exception:
                    pass
        if not actions:
            idx = page_index(host, sel.page)
            set_page = getattr(host, "_set_page", None)
            if idx is not None and callable(set_page):
                try:
                    set_page(idx)
                    actions.append("page:" + sel.page)
                except Exception:
                    pass
    if sel.needs_side:
        act = _ensure_side_visible(host)
        if act:
            actions.append(act)
    app = QApplication.instance()
    if app is not None:
        try:
            app.processEvents()
        except Exception:
            pass
    widget, _ = resolve_widget(host, target_id, smap)
    if _scroll_into_view(widget):
        actions.append("scroll")
    return {"ok": bool(actions), "target": target_id, "actions": actions, "found": widget is not None}


# ---------------------------------------------------------------------------
# Environment probe (read-only) | ZH: 只读运行环境探测
# ---------------------------------------------------------------------------
_RUNNING_STATES = frozenset({"starting", "waiting_first", "capturing", "recording", "stopping"})


def probe_environment(host: Any) -> T.TutorialEnvironment:
    "ZH: 只读探测运行中的板卡与草稿；不触发轮询之外的任何动作，不停止采集。 EN: Read-only probe of running boards and drafts; performs no action beyond reading and never stops capture."
    engine = getattr(host, "engine", None)
    boards = {}
    try:
        boards = dict(getattr(engine, "boards", {}) or {})
    except Exception:
        boards = {}
    sim: list[str] = []
    real: list[str] = []
    labels: dict[str, str] = {}
    active = False
    for key, b in boards.items():
        try:
            source = str(getattr(b, "source", "") or "")
            is_sim = source == "sim" or getattr(b, "model", None) == 0xFF01
            state = str(getattr(b, "state", "") or "")
            session = getattr(b, "session", None)
            running = (state in _RUNNING_STATES or getattr(b, "recorder", None) is not None
                       or bool(getattr(session, "active", False)))
            if not running:
                continue
            active = True
            k = str(key)
            (sim if is_sim else real).append(k)
            try:
                labels[k] = str(engine.board_display(b))
            except Exception:
                labels[k] = k
        except Exception:
            continue
    try:
        if getattr(host, "recording", None) is not None or getattr(host, "demo", None) is not None:
            active = True
    except Exception:
        pass
    drafts = False
    pending_fn = getattr(host, "_pending_draft_infos", None)
    if callable(pending_fn):
        try:
            drafts = bool(pending_fn())
        except Exception:
            drafts = False
    if not drafts:
        try:
            drafts = bool(getattr(host, "_active_recording_drafts", {}) or getattr(host, "_save_panels", {}) or {})
        except Exception:
            drafts = False
    return T.TutorialEnvironment(experiment_active=active, drafts_pending=drafts,
                                 running_sim_boards=tuple(sim), running_real_boards=tuple(real),
                                 board_labels=labels)


# ---------------------------------------------------------------------------
# Spotlight overlay (mouse-transparent) | ZH: 聚光层（鼠标完全穿透，不拦目标/停止键）
# ---------------------------------------------------------------------------
class TutorialSpotlight(QWidget):
    "ZH: 仅绘制的聚光/高亮层：鼠标事件完全穿透，永不抢焦点；用于真实控件的非阻塞高亮。 EN: Paint-only spotlight/highlight layer: mouse events pass through completely and focus is never stolen; non-blocking highlight for real widgets."

    def __init__(self, host: QWidget):
        super().__init__(host)
        self.setObjectName("tutorialSpotlight")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet("background:transparent;border:0;")
        self.colors = host_colors(host)
        self._rect: QRect | None = None
        self._enabled = False
        self.hide()

    def set_state(self, target: TargetState | None, colors: Mapping[str, str] | None = None) -> None:
        self.colors = dict(colors or host_colors(self.parentWidget()))
        self._rect = QRect(target.rect) if (target is not None and target.available and not target.rect.isEmpty()) else None
        self.update()

    def highlight_rect(self) -> QRect:
        "ZH: 当前高亮区域（宿主坐标）；供测试核对与目标/停止键不相交。 EN: Current highlight rect in host coordinates; used by tests to verify no overlap with target/stop."
        return QRect(self._rect) if self._rect is not None else QRect()

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            full = self.rect()
            if self._rect is None or self._rect.isEmpty():
                p.fillRect(full, QColor(0, 0, 0, 36))
                return
            cut = QRectF(self._rect.adjusted(-5, -5, 5, 5))
            hole = QPainterPath()
            hole.setFillRule(Qt.OddEvenFill)
            hole.addRect(QRectF(full))
            hole.addRoundedRect(cut, 9.0, 9.0)
            p.fillPath(hole, QColor(0, 0, 0, 96))
            pen = QPen(QColor(self.colors.get("accent", "#705697")))
            pen.setWidthF(2.5)
            p.setPen(pen)
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(cut, 9.0, 9.0)
        finally:
            p.end()


# ---------------------------------------------------------------------------
# In-memory demo schematics | ZH: 只看演示：纯内存示意图（无设备、无文件、无网络）
# ---------------------------------------------------------------------------
# ZH: 内部示意类型用 k_ 前缀且用只读映射包装，避免 i18n.retranslate_module_globals 把通用词（unused 等）误当显示文案翻译。
# EN: Internal demo kinds use a k_ prefix inside a read-only mapping so i18n.retranslate_module_globals never mistakes generic words (unused, etc.) for display copy.
DEMO_KINDS: Mapping[str, str] = MappingProxyType({
    "choose_board": "k_boards", "connect_sim": "k_connect", "configure_rate": "k_rate",
    "check_wiring": "k_wiring", "view_data": "k_heat", "record_export": "k_record", "finish": "k_stop",
    "real_capabilities": "k_boards", "real_connect": "k_connect", "real_status": "k_connect",
    "real_troubleshoot": "k_help", "real_finish": "k_stop",
    "rate_select": "k_boards", "rate_input": "k_rate", "rate_limits": "k_rate", "rate_ack": "k_rate", "rate_finish": "k_rate",
    "wiring_open": "k_wiring", "wiring_pins": "k_wiring", "wiring_paste": "k_wiring",
    "wiring_preview": "k_wiring", "wiring_draw": "k_wiring", "wiring_finish": "k_wiring",
    "rec_capture": "k_record", "rec_draft": "k_record", "rec_save": "k_record",
    "rec_export": "k_record", "rec_estimate": "k_record", "rec_finish": "k_record",
    "sensor_open": "k_sensor", "sensor_curve": "k_sensor", "sensor_save": "k_sensor",
    "sensor_apply": "k_sensor", "sensor_resistance_only": "k_sensor", "sensor_change": "k_sensor", "sensor_finish": "k_sensor",
    "profile_choose": "k_profile", "profile_poweron": "k_profile", "profile_fixed": "k_profile",
    "profile_resistance_only": "k_profile", "profile_change": "k_profile", "profile_reuse": "k_profile", "profile_finish": "k_profile",
    "small_size": "k_smallsize", "small_template": "k_unused", "small_unused": "k_unused",
    "small_draw": "k_unused", "small_apply": "k_unused", "small_view": "k_heat", "small_finish": "k_heat",
})


class TutorialDemoStage(QWidget):
    "ZH: 教程演示画布：按步骤绘制内存示意，统一标注“教程演示”；不读取真实控件/设备/文件。 EN: Tutorial demo canvas: paints an in-memory schematic per step and always labels it Tutorial demo; never reads real widgets/devices/files."

    def __init__(self, host: QWidget, parent: QWidget | None = None):
        super().__init__(parent if parent is not None else host)
        self.setObjectName("tutorialDemoStage")
        self.setProperty("demoOnly", True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.NoFocus)
        self._host = host
        self.colors = host_colors(host)
        self.pct = host_font_scale(host)
        self.topic_id = T.QUICK_START_ID
        self.step_id = "choose_board"
        self.index = 0
        self.total = 7
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._apply_height()

    def _apply_height(self) -> None:
        self.setFixedHeight(FS.scaled_px(206, self.pct))

    def set_step(self, topic_id: str, step_id: str, index: int = 0, total: int = 1, colors: Mapping[str, str] | None = None, pct: int | None = None) -> None:
        self.topic_id = str(topic_id or T.QUICK_START_ID)
        self.step_id = str(step_id or "")
        self.index = int(index)
        self.total = max(1, int(total))
        self.colors = dict(colors or host_colors(self._host))
        self.pct = FS.normalize_percent(pct if pct is not None else host_font_scale(self._host))
        self._apply_height()
        self.update()

    def caption(self) -> str:
        "ZH: 演示画布的可见标签文本（也用于可访问名与断言）。 EN: Visible label text of the demo canvas (also used for accessible name and assertions)."
        return _tr("ui.tutorial.demo.caption")

    def kind(self) -> str:
        return DEMO_KINDS.get(self.step_id, "k_generic")

    # -- paint helpers --------------------------------------------------------
    def _font(self, size: int, weight=None) -> QFont:
        return FS.font_from(self, size, self.pct, weight=weight)

    def _text(self, p: QPainter, rect: QRect, text: str, size: int = 11, color: str | None = None,
              weight=None, flags=Qt.AlignLeft | Qt.AlignVCenter) -> None:
        p.setFont(self._font(size, weight))
        p.setPen(QColor(color or self.colors.get("text", "#222222")))
        p.drawText(rect, int(flags) | Qt.TextWordWrap, str(text))

    def _box(self, p: QPainter, rect: QRect, fill: str | None = None, border: str | None = None,
             radius: int = 7, width: float = 1.0) -> None:
        p.setBrush(QBrush(QColor(fill or self.colors.get("panel", "#FFFFFF"))))
        p.setPen(QPen(QColor(border or self.colors.get("border", "#CFCFCF")), width))
        p.drawRoundedRect(QRectF(rect), radius, radius)

    def _chip(self, p: QPainter, rect: QRect, text: str, filled: bool = False, size: int = 9) -> None:
        accent = self.colors.get("accent", "#705697")
        if filled:
            self._box(p, rect, accent, accent, radius=rect.height() // 2)
            col = self.colors.get("onAccent", "#FFFFFF")
        else:
            self._box(p, rect, self.colors.get("selected", "#E4F6D4"), self.colors.get("border", "#CFCFCF"), radius=rect.height() // 2)
            col = self.colors.get("text", "#222222")
        self._text(p, rect, text, size, col, flags=Qt.AlignCenter)

    def _note(self, p: QPainter, y: int, text: str, color: str | None = None) -> None:
        self._text(p, QRect(12, y, self.width() - 24, FS.scaled_px(34, self.pct)), text, 10,
                   color or self.colors.get("weak", "#5D536C"))

    def paintEvent(self, event) -> None:
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setRenderHint(QPainter.TextAntialiasing, True)
            c = self.colors
            w, h = self.width(), self.height()
            self._box(p, QRect(0, 0, w, h), c.get("bg", "#F2F2F2"), c.get("border", "#CFCFCF"), radius=8)
            # 中文: 顶部统一“教程演示”标记；英文: uniform Tutorial demo badge on top.
            tag_h = FS.scaled_px(20, self.pct)
            tag_w = FS.scaled_px(58, self.pct)
            self._chip(p, QRect(12, 10, tag_w, tag_h), _tr("ui.tutorial.mode.demo_badge"), True, 9)
            self._text(p, QRect(tag_w + 20, 10, w - tag_w - 32, tag_h), self.caption(), 9,
                       c.get("weak", "#5D536C"), flags=Qt.AlignRight | Qt.AlignVCenter)
            p.setPen(QPen(QColor(c.get("border", "#CFCFCF")), 1))
            p.drawLine(12, 10 + tag_h + 5, w - 12, 10 + tag_h + 5)
            body = QRect(12, 14 + tag_h + 8, w - 24, h - (18 + tag_h + 10))
            kind = self.kind()
            if kind == "k_boards":
                self._paint_boards(p, body)
            elif kind == "k_connect":
                self._paint_connect(p, body)
            elif kind == "k_rate":
                self._paint_rate(p, body)
            elif kind == "k_wiring":
                self._paint_wiring(p, body)
            elif kind == "k_unused":
                self._paint_unused(p, body)
            elif kind == "k_heat":
                self._paint_heat(p, body)
            elif kind == "k_record":
                self._paint_record(p, body)
            elif kind == "k_stop":
                self._paint_stop(p, body)
            elif kind == "k_sensor":
                self._paint_sensor(p, body)
            elif kind == "k_profile":
                self._paint_profile(p, body)
            elif kind == "k_smallsize":
                self._paint_smallsize(p, body)
            elif kind == "k_help":
                self._paint_help(p, body)
            else:
                self._text(p, body, _tr("ui.tutorial.demo.generic"), 11)
        finally:
            p.end()

    def _paint_boards(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        gap = 10
        cw = (r.width() - gap) // 2
        ch = min(r.height() - FS.scaled_px(40, self.pct), FS.scaled_px(112, self.pct))
        first = QRect(r.left(), r.top(), cw, ch)
        second = QRect(r.left() + cw + gap, r.top(), cw, ch)
        self._box(p, first, c.get("selected", "#E4F6D4"), c.get("accent", "#705697"), radius=8, width=2.0)
        self._box(p, second, c.get("panel", "#FFFFFF"), c.get("border", "#CFCFCF"), radius=8)
        self._text(p, QRect(first.left() + 10, first.top() + 8, cw - 20, 24), "12×12 L1", 13, c.get("text"), QFont.Weight.DemiBold)
        self._text(p, QRect(first.left() + 10, first.top() + 34, cw - 20, 32), _tr("ui.tutorial.demo.board_l1_meta"), 10, c.get("weak"))
        self._chip(p, QRect(first.left() + 10, first.bottom() - 28, 62, 20), _tr("ui.tutorial.demo.selected"), True, 9)
        self._text(p, QRect(second.left() + 10, second.top() + 8, cw - 20, 24), "32×32", 13, c.get("text"), QFont.Weight.DemiBold)
        self._text(p, QRect(second.left() + 10, second.top() + 34, cw - 20, 32), _tr("ui.tutorial.demo.board_sim32_meta"), 10, c.get("weak"))
        self._chip(p, QRect(second.left() + 10, second.bottom() - 28, 62, 20), _tr("ui.tutorial.demo.sim_tag"), False, 9)
        self._note(p, first.bottom() + 8, _tr("ui.tutorial.demo.boards_note"))

    def _paint_connect(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        row = QRect(r.left(), r.top(), r.width(), FS.scaled_px(64, self.pct))
        self._box(p, row, c.get("panel", "#FFFFFF"), c.get("border", "#CFCFCF"), radius=8)
        icon = QRect(row.left() + 12, row.top() + 12, 40, 40)
        self._box(p, icon, c.get("selected", "#E4F6D4"), c.get("accent", "#705697"), radius=7, width=1.5)
        self._text(p, icon, "L1", 12, c.get("text"), QFont.Weight.Bold, Qt.AlignCenter)
        self._text(p, QRect(icon.right() + 10, row.top() + 10, row.width() - 190, 24), "L1 · USB1 · " + _tr("ui.tutorial.demo.sim_tag"), 12, c.get("text"), QFont.Weight.DemiBold)
        self._chip(p, QRect(icon.right() + 10, row.top() + 36, 104, 20), _tr("ui.tutorial.demo.connected_idle"), False, 9)
        btn = QRect(row.right() - 112, row.top() + 18, 102, 28)
        self._box(p, btn, c.get("accent", "#705697"), c.get("accent", "#705697"), radius=6)
        self._text(p, btn, _tr("ui.tutorial.demo.connect_btn"), 10, c.get("onAccent", "#FFFFFF"), flags=Qt.AlignCenter)
        self._note(p, row.bottom() + 10, _tr("ui.tutorial.demo.connect_note"))

    def _paint_rate(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        half = (r.width() - 12) // 2
        left = QRect(r.left(), r.top(), half, FS.scaled_px(78, self.pct))
        right = QRect(r.left() + half + 12, r.top(), half, FS.scaled_px(78, self.pct))
        self._box(p, left, c.get("panel", "#FFFFFF"), c.get("border", "#CFCFCF"), radius=8)
        self._box(p, right, c.get("panel", "#FFFFFF"), c.get("border", "#CFCFCF"), radius=8)
        self._text(p, QRect(left.left() + 10, left.top() + 8, half - 20, 20), _tr("ui.tutorial.demo.mode_label"), 9, c.get("weak"))
        self._text(p, QRect(left.left() + 10, left.top() + 34, half - 20, 30), _tr("ui.tutorial.demo.rate_mode"), 13, c.get("text"), QFont.Weight.DemiBold)
        self._text(p, QRect(right.left() + 10, right.top() + 8, half - 20, 20), _tr("ui.tutorial.demo.rate_label"), 9, c.get("weak"))
        field = QRect(right.left() + 10, right.top() + 32, half - 82, 32)
        self._box(p, field, c.get("bg", "#F2F2F2"), c.get("accent", "#705697"), radius=6, width=1.5)
        self._text(p, field, "7.5 Hz", 12, c.get("text"), QFont.Weight.DemiBold, Qt.AlignCenter)
        self._chip(p, QRect(field.right() + 6, field.top() + 5, 56, 22), _tr("ui.tutorial.demo.rate_limit"), False, 8)
        self._note(p, left.bottom() + 10, _tr("ui.tutorial.demo.rate_note"))

    def _paint_wiring(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        gap = 10
        cw = (r.width() - gap) // 2
        ch = FS.scaled_px(108, self.pct)
        for i, (title, desc) in enumerate(((_tr("ui.tutorial.demo.conn1"), _tr("ui.tutorial.demo.wiring_row")),
                                           (_tr("ui.tutorial.demo.conn2"), _tr("ui.tutorial.demo.wiring_col")))):
            box = QRect(r.left() + i * (cw + gap), r.top(), cw, ch)
            self._box(p, box, c.get("panel", "#FFFFFF"), c.get("border", "#CFCFCF"), radius=8)
            self._text(p, QRect(box.left() + 8, box.top() + 6, cw - 16, 20), title, 10, c.get("text"), QFont.Weight.DemiBold)
            pin_y = box.top() + 44
            n = 6
            step = (cw - 20) // n
            for k in range(n):
                cx = box.left() + 12 + k * step + step // 2
                pin = QRect(cx - 8, pin_y - 8, 16, 16)
                active = (k == 4)
                self._box(p, pin, c.get("accent", "#705697") if active else c.get("bg", "#F2F2F2"),
                          c.get("accent", "#705697") if active else c.get("border", "#CFCFCF"), radius=8, width=1.2)
                self._text(p, QRect(cx - 10, pin_y + 12, 20, 14), str(k + 1), 8,
                           c.get("onAccent", "#FFFFFF") if active else c.get("weak", "#5D536C"), flags=Qt.AlignCenter)
            self._text(p, QRect(box.left() + 8, box.bottom() - 26, cw - 16, 22), desc, 10, c.get("accent", "#705697"), QFont.Weight.DemiBold, Qt.AlignCenter)
        self._note(p, r.top() + ch + 8, _tr("ui.tutorial.demo.wiring_note"))

    def _paint_unused(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        rows = 12
        cell = min(14, max(8, (r.width() - 24 - 11 * 4) // rows))
        gap = 4
        for axis in range(2):
            y = r.top() + 6 + axis * (cell + 26)
            self._text(p, QRect(r.left(), y, 46, cell), _tr("ui.tutorial.demo.axis_rows" if axis == 0 else "ui.tutorial.demo.axis_cols"), 9, c.get("weak"))
            for k in range(rows):
                x = r.left() + 48 + k * (cell + gap)
                used = k < 9
                rect = QRect(x, y, cell, cell)
                self._box(p, rect, c.get("accent", "#705697") if used else c.get("bg", "#F2F2F2"),
                          c.get("accent", "#705697") if used else c.get("weak", "#5D536C"), radius=3, width=1.0)
                if not used:
                    p.setPen(QPen(QColor(c.get("weak", "#5D536C")), 1.2))
                    p.drawLine(rect.left() + 2, rect.top() + 2, rect.right() - 2, rect.bottom() - 2)
        y2 = r.top() + 2 * (cell + 26) + 8
        self._text(p, QRect(r.left(), y2, r.width(), FS.scaled_px(46, self.pct)), _tr("ui.tutorial.demo.unused_note"), 10, c.get("text"))

    def _paint_heat(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        n = 9 if self.topic_id == "small_array" else 12
        caption = QRect(r.left(), r.top(), r.width(), 24)
        self._text(p, caption, _tr("ui.tutorial.demo.heat_caption"), 10, c.get("text"), QFont.Weight.DemiBold)
        grid_h = r.height() - FS.scaled_px(64, self.pct)
        side = min(r.width() - 8, grid_h)
        cell = max(3, side // n)
        gx = r.left() + 2
        gy = caption.bottom() + 6
        for i in range(n):
            for j in range(n):
                v = ((i * 7 + j * 13 + 3) % 17) / 16.0
                col = _blend(c.get("bg", "#F2F2F2"), c.get("accent", "#705697"), 0.08 + 0.82 * v)
                p.fillRect(QRect(gx + j * cell, gy + i * cell, cell - 1, cell - 1), col)
        self._text(p, QRect(gx + n * cell + 12, gy, max(40, r.right() - (gx + n * cell + 12)), 30),
                   "9×9 · 81" if n == 9 else "12×12 · 144", 10, c.get("weak"))
        self._note(p, gy + n * cell + 5, _tr("ui.tutorial.demo.heat_note" if n == 9 else "ui.tutorial.demo.heat_pause"))

    def _paint_record(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        labels = (_tr("ui.tutorial.demo.rec_start"), _tr("ui.tutorial.demo.rec_draft"),
                  _tr("ui.tutorial.demo.rec_save"), _tr("ui.tutorial.demo.rec_export"))
        step_h = FS.scaled_px(26, self.pct)
        y = r.top() + 2
        for i, text in enumerate(labels):
            dot = QRect(r.left() + 4, y + 4, 18, 18)
            self._box(p, dot, c.get("accent", "#705697") if i < 3 else c.get("selected", "#E4F6D4"), c.get("accent", "#705697"), radius=9, width=1.2)
            self._text(p, dot, str(i + 1), 8, c.get("onAccent", "#FFFFFF") if i < 3 else c.get("text"), flags=Qt.AlignCenter)
            self._text(p, QRect(r.left() + 30, y, r.width() - 34, 26), text, 11, c.get("text"), QFont.Weight.DemiBold if i == 0 else None)
            y += step_h
        self._note(p, y + 4, _tr("ui.tutorial.demo.rec_note"))

    def _paint_stop(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        gap = 8
        bw = (r.width() - 2 * gap) // 3
        bh = FS.scaled_px(76, self.pct)
        labels = ((_tr("ui.tutorial.demo.stop_local"), _tr("ui.tutorial.demo.stop_local_note")),
                  (_tr("ui.tutorial.demo.stop_disconnect"), _tr("ui.tutorial.demo.stop_disconnect_note")),
                  (_tr("ui.tutorial.demo.stop_all"), _tr("ui.tutorial.demo.stop_all_note")))
        for i, (title, sub) in enumerate(labels):
            box = QRect(r.left() + i * (bw + gap), r.top(), bw, bh)
            self._box(p, box, c.get("panel", "#FFFFFF"), c.get("accent", "#705697") if i == 0 else c.get("border", "#CFCFCF"), radius=8, width=1.6 if i == 0 else 1.0)
            self._text(p, QRect(box.left() + 8, box.top() + 14, bw - 16, 24), title, 11, c.get("text"), QFont.Weight.DemiBold, Qt.AlignCenter)
            self._text(p, QRect(box.left() + 8, box.top() + 42, bw - 16, 28), sub, 8, c.get("weak"), flags=Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap)
        self._note(p, r.top() + bh + 10, _tr("ui.tutorial.demo.stop_note"))

    def _paint_sensor(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        chart = QRect(r.left(), r.top(), int(r.width() * 0.56), FS.scaled_px(104, self.pct))
        self._box(p, chart, c.get("panel", "#FFFFFF"), c.get("border", "#CFCFCF"), radius=8)
        pts = [(0.0, 0.82), (0.16, 0.62), (0.36, 0.42), (0.58, 0.24), (0.8, 0.12), (1.0, 0.06)]
        x0, y0 = chart.left() + 14, chart.top() + 12
        x1, y1 = chart.right() - 14, chart.bottom() - 18
        points = [QPoint(int(x0 + (x1 - x0) * a), int(y1 - (y1 - y0) * b)) for a, b in pts]
        p.setPen(QPen(QColor(c.get("accent", "#705697")), 2.2))
        for k in range(len(points) - 1):
            p.drawLine(points[k], points[k + 1])
        for pt in points:
            p.setBrush(QBrush(QColor(c.get("accent", "#705697"))))
            p.setPen(Qt.NoPen)
            p.drawEllipse(pt, 3, 3)
        self._text(p, QRect(x0, chart.bottom() - 18, x1 - x0, 16), "R (Ω) → P (kPa)", 8, c.get("weak"), flags=Qt.AlignCenter)
        side = QRect(chart.right() + 10, r.top(), r.right() - chart.right() - 10, chart.height())
        self._text(p, QRect(side.left(), side.top(), side.width(), 24), _tr("ui.tutorial.demo.sensor_title"), 10, c.get("text"), QFont.Weight.DemiBold)
        self._chip(p, QRect(side.left(), side.top() + 32, min(side.width(), 120), 22), _tr("ui.tutorial.demo.sensor_chip1"), False, 9)
        self._chip(p, QRect(side.left(), side.top() + 60, min(side.width(), 120), 22), _tr("ui.tutorial.demo.sensor_chip2"), False, 9)
        self._note(p, chart.bottom() + 8, _tr("ui.tutorial.demo.sensor_note"))

    def _paint_profile(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        row = QRect(r.left(), r.top(), r.width(), FS.scaled_px(56, self.pct))
        self._box(p, row, c.get("selected", "#E4F6D4"), c.get("accent", "#705697"), radius=8, width=1.6)
        self._text(p, QRect(row.left() + 10, row.top() + 6, row.width() - 20, 24), _tr("ui.tutorial.demo.profile_combo"), 12, c.get("text"), QFont.Weight.DemiBold)
        self._text(p, QRect(row.left() + 10, row.top() + 30, row.width() - 20, 20), _tr("ui.tutorial.demo.profile_note"), 9, c.get("weak"))
        btn_y = row.bottom() + 12
        labels = ((_tr("ui.tutorial.demo.profile_keep"), True), (_tr("ui.tutorial.demo.profile_change"), False), (_tr("ui.tutorial.demo.profile_resist"), False))
        bw = (r.width() - 16) // 3
        for i, (lab, filled) in enumerate(labels):
            rect = QRect(r.left() + i * (bw + 8), btn_y, bw, FS.scaled_px(28, self.pct))
            self._chip(p, rect, lab, filled, 10)
        self._note(p, btn_y + FS.scaled_px(38, self.pct), _tr("ui.tutorial.demo.profile_caution"))

    def _paint_smallsize(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        self._text(p, QRect(r.left(), r.top(), r.width(), FS.scaled_px(34, self.pct)), _tr("ui.tutorial.demo.small_title"), 12, c.get("text"), QFont.Weight.DemiBold)
        gap = 10
        bw = (r.width() - gap) // 2
        bh = FS.scaled_px(68, self.pct)
        left = QRect(r.left(), r.top() + 40, bw, bh)
        right = QRect(r.left() + bw + gap, r.top() + 40, bw, bh)
        self._box(p, left, c.get("panel", "#FFFFFF"), c.get("border", "#CFCFCF"), radius=8)
        self._box(p, right, c.get("selected", "#E4F6D4"), c.get("accent", "#705697"), radius=8, width=1.8)
        self._text(p, QRect(left.left() + 8, left.top() + 8, bw - 16, 24), _tr("ui.tutorial.demo.small_board"), 11, c.get("text"), QFont.Weight.DemiBold)
        self._text(p, QRect(left.left() + 8, left.top() + 34, bw - 16, 24), "12×12 · 144", 10, c.get("weak"))
        self._text(p, QRect(right.left() + 8, right.top() + 8, bw - 16, 24), _tr("ui.tutorial.demo.small_sensor"), 11, c.get("text"), QFont.Weight.DemiBold)
        self._text(p, QRect(right.left() + 8, right.top() + 34, bw - 16, 24), "9×9 · 81", 10, c.get("accent"), QFont.Weight.DemiBold)
        self._note(p, left.bottom() + 10, _tr("ui.tutorial.demo.small_note"))

    def _paint_help(self, p: QPainter, r: QRect) -> None:
        c = self.colors
        self._text(p, QRect(r.left(), r.top(), r.width(), FS.scaled_px(28, self.pct)), _tr("ui.tutorial.demo.help_title"), 11, c.get("text"), QFont.Weight.DemiBold)
        y = r.top() + 34
        for key in ("ui.tutorial.demo.help_item1", "ui.tutorial.demo.help_item2", "ui.tutorial.demo.help_item3"):
            self._text(p, QRect(r.left() + 4, y, r.width() - 8, FS.scaled_px(24, self.pct)), "• " + _tr(key), 10, c.get("text"))
            y += FS.scaled_px(26, self.pct)
        self._note(p, y + 6, _tr("ui.tutorial.demo.help_note"))


# ---------------------------------------------------------------------------
# Styles shared by card / compact bar / first-run hint | ZH: 主题与字号自适应样式
# ---------------------------------------------------------------------------
def build_panel_qss(colors: Mapping[str, str], pct: int) -> str:
    "ZH: 用宿主当前主题色与应用内字号生成浮层 QSS，不写死颜色或像素。 EN: Build overlay QSS from current host theme colours and in-app font percent; no hard-coded colours or pixels."
    c = dict(colors)
    px = lambda n: FS.scaled_px(n, pct)
    panel = c.get("panel", "#FFFFFF")
    text = c.get("text", "#222222")
    weak = c.get("weak", "#5D536C")
    border = c.get("border", "#CFCFCF")
    accent = c.get("accent", "#705697")
    on_accent = c.get("onAccent", "#FFFFFF")
    bg = c.get("bg", "#F2F2F2")
    selected = c.get("selected", "#E4F6D4")
    ok = c.get("ok", "#1F6B3A")
    warn = c.get("warn", "#884900")
    return "\n".join([
        "QFrame#tutorialCard, QFrame#tutorialCompactBar, QFrame#tutorialFirstRunHint { background:%s; border:1px solid %s; border-radius:10px; }" % (panel, border),
        "QFrame#tutorialCard QLabel, QFrame#tutorialCompactBar QLabel, QFrame#tutorialFirstRunHint QLabel { background:transparent; color:%s; font-size:%dpx; }" % (text, px(12)),
        "QLabel#tutorialTopicTitle { color:%s; font-size:%dpx; font-weight:600; }" % (weak, px(11)),
        "QLabel#tutorialStepTitle, QLabel#tutorialCompactTitle { color:%s; font-size:%dpx; font-weight:600; }" % (text, px(17)),
        "QLabel#tutorialStepBody, QLabel#tutorialCompactBody { color:%s; font-size:%dpx; }" % (text, px(12)),
        "QLabel#tutorialStepHint, QLabel#tutorialCompactHint { color:%s; font-size:%dpx; }" % (weak, px(11)),
        "QLabel#tutorialStepCount, QLabel#tutorialCompactStepCount { color:%s; font-size:%dpx; }" % (weak, px(11)),
        "QLabel#tutorialCompletion { color:%s; font-size:%dpx; }" % (weak, px(10)),
        "QLabel#tutorialCompletion[met=\"true\"] { color:%s; font-weight:600; }" % ok,
        "QLabel#tutorialNotice { color:%s; font-size:%dpx; }" % (weak, px(10)),
        "QLabel#tutorialModeBadge, QLabel#tutorialCompactBadge { background:%s; color:%s; border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; font-weight:600; }" % (selected, text, px(8), px(2), px(7), px(10)),
        "QLabel#tutorialModeBadge[readOnly=\"true\"], QLabel#tutorialCompactBadge[readOnly=\"true\"] { background:%s; color:%s; }" % (warn, on_accent),
        "QFrame#tutorialFallback { background:%s; border:1px solid %s; border-radius:%dpx; }" % (bg, border, px(8)),
        "QLabel#tutorialFallbackReason, QLabel#tutorialCompactFallback { color:%s; font-size:%dpx; }" % (warn, px(11)),
        "QLabel#tutorialInlineHelp, QLabel#tutorialKeysTip { color:%s; font-size:%dpx; }" % (weak, px(10)),
        "QFrame#tutorialCard QPushButton, QFrame#tutorialCompactBar QPushButton, QFrame#tutorialFirstRunHint QPushButton { background:%s; color:%s; border:1px solid %s; border-radius:%dpx; padding:%dpx %dpx; font-size:%dpx; min-height:%dpx; }" % (bg, text, border, px(6), px(4), px(10), px(12), px(24)),
        "QFrame#tutorialCard QPushButton:hover, QFrame#tutorialCompactBar QPushButton:hover, QFrame#tutorialFirstRunHint QPushButton:hover { background:%s; border-color:%s; }" % (selected, accent),
        "QFrame#tutorialCard QPushButton:disabled, QFrame#tutorialCompactBar QPushButton:disabled { color:%s; background:%s; }" % (weak, bg),
        "QFrame#tutorialCard QPushButton#tutorialNext, QFrame#tutorialCard QPushButton#tutorialFinish, QFrame#tutorialCard QPushButton#tutorialLocate, QFrame#tutorialCard QPushButton#tutorialBackToWorkbench, QFrame#tutorialCompactBar QPushButton#tutorialCompactNext, QFrame#tutorialCompactBar QPushButton#tutorialCompactLocate, QFrame#tutorialCompactBar QPushButton#tutorialCompactBack, QFrame#tutorialFirstRunHint QPushButton#tutorialFirstRunStart { background:%s; color:%s; border-color:%s; font-weight:600; }" % (accent, on_accent, accent),
        "QFrame#tutorialCard QPushButton:disabled, QFrame#tutorialCompactBar QPushButton:disabled, QFrame#tutorialFirstRunHint QPushButton:disabled { background:%s; color:%s; border-color:%s; font-weight:400; }" % (bg, weak, border),
        "QFrame#tutorialCard QPushButton#tutorialLocate:disabled, QFrame#tutorialCompactBar QPushButton#tutorialCompactLocate:disabled { background:%s; color:%s; border-color:%s; font-weight:400; }" % (bg, weak, border),
        "QFrame#tutorialCard QPushButton#tutorialClose, QFrame#tutorialCompactBar QPushButton#tutorialCompactClose { background:transparent; border:0; color:%s; padding:%dpx; }" % (weak, px(4)),
        "QFrame#tutorialCard QPushButton#tutorialModeDemo:checked, QFrame#tutorialCard QPushButton#tutorialModeFollow:checked, QFrame#tutorialCompactBar QPushButton#tutorialCompactModeDemo:checked, QFrame#tutorialCompactBar QPushButton#tutorialCompactModeFollow:checked { background:%s; color:%s; border-color:%s; font-weight:600; }" % (accent, on_accent, accent),
        "QFrame#tutorialFirstRunHint { border-radius:%dpx; }" % px(10),
    ])


def _mk_button(text: str, name: str) -> QPushButton:
    "ZH: 教程按钮全部 NoFocus，点击不抢正在编辑控件的焦点。 EN: All tutorial buttons use NoFocus so clicking never steals focus from an input being edited."
    b = QPushButton(text)
    b.setObjectName(name)
    b.setFocusPolicy(Qt.NoFocus)
    b.setAutoDefault(False)
    b.setDefault(False)
    return b


# ---------------------------------------------------------------------------
# Step card (normal layout) | ZH: 步骤说明卡（常规布局）
# ---------------------------------------------------------------------------
class TutorialCard(QFrame):
    "ZH: 非阻塞步骤卡：短说明、步骤数、上一步/下一步/跳过/完成/结束、模式切换、演示画布与定位回退。 EN: Non-blocking step card: short copy, step count, prev/next/skip/finish/end, mode toggle, demo canvas and locate fallback."

    def __init__(self, controller: "TutorialController"):
        super().__init__(controller.host)
        self.controller = controller
        self.host = controller.host
        self.setObjectName("tutorialCard")
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Maximum)
        self.colors = host_colors(self.host)
        self.pct = host_font_scale(self.host)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(7)
        self._lay = lay
        head = QHBoxLayout()
        head.setSpacing(6)
        self.badge = QLabel("")
        self.badge.setObjectName("tutorialModeBadge")
        head.addWidget(self.badge, 0, Qt.AlignVCenter)
        self.topic_label = QLabel("")
        self.topic_label.setObjectName("tutorialTopicTitle")
        self.topic_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        head.addWidget(self.topic_label, 1)
        self.step_count = QLabel("")
        self.step_count.setObjectName("tutorialStepCount")
        head.addWidget(self.step_count, 0)
        self.close_btn = _mk_button("", "tutorialClose")
        self.close_btn.clicked.connect(self.controller.request_close)
        head.addWidget(self.close_btn, 0)
        lay.addLayout(head)
        self.title = QLabel("")
        self.title.setObjectName("tutorialStepTitle")
        self.title.setWordWrap(True)
        lay.addWidget(self.title)
        self.body = QLabel("")
        self.body.setObjectName("tutorialStepBody")
        self.body.setWordWrap(True)
        lay.addWidget(self.body)
        self.hint = QLabel("")
        self.hint.setObjectName("tutorialStepHint")
        self.hint.setWordWrap(True)
        lay.addWidget(self.hint)
        self.completion = QLabel("")
        self.completion.setObjectName("tutorialCompletion")
        self.completion.setWordWrap(True)
        lay.addWidget(self.completion)
        self.demo = TutorialDemoStage(self.host, self)
        lay.addWidget(self.demo)
        self.notice = QLabel("")
        self.notice.setObjectName("tutorialNotice")
        self.notice.setWordWrap(True)
        lay.addWidget(self.notice)
        self.fallback = QFrame()
        self.fallback.setObjectName("tutorialFallback")
        fb = QVBoxLayout(self.fallback)
        fb.setContentsMargins(9, 8, 9, 8)
        fb.setSpacing(5)
        self.fallback_reason = QLabel("")
        self.fallback_reason.setObjectName("tutorialFallbackReason")
        self.fallback_reason.setWordWrap(True)
        fb.addWidget(self.fallback_reason)
        self.fallback_inline = QLabel("")
        self.fallback_inline.setObjectName("tutorialInlineHelp")
        self.fallback_inline.setWordWrap(True)
        fb.addWidget(self.fallback_inline)
        loc_row = QHBoxLayout()
        loc_row.setSpacing(6)
        self.locate_btn = _mk_button("", "tutorialLocate")
        self.locate_btn.clicked.connect(self.controller.locate_current)
        loc_row.addWidget(self.locate_btn, 0)
        loc_row.addStretch(1)
        fb.addLayout(loc_row)
        lay.addWidget(self.fallback)
        self.mode_row = QHBoxLayout()
        self.mode_row.setSpacing(6)
        self.mode_demo = _mk_button("", "tutorialModeDemo")
        self.mode_demo.setCheckable(True)
        self.mode_demo.clicked.connect(lambda: self.controller.set_mode(T.MODE_DEMO))
        self.mode_follow = _mk_button("", "tutorialModeFollow")
        self.mode_follow.setCheckable(True)
        self.mode_follow.clicked.connect(lambda: self.controller.set_mode(T.MODE_FOLLOW))
        self.mode_row.addWidget(self.mode_demo, 0)
        self.mode_row.addWidget(self.mode_follow, 0)
        self.mode_row.addStretch(1)
        lay.addLayout(self.mode_row)
        self.keys_tip = QLabel("")
        self.keys_tip.setObjectName("tutorialKeysTip")
        self.keys_tip.setWordWrap(True)
        lay.addWidget(self.keys_tip)
        foot = QHBoxLayout()
        foot.setSpacing(6)
        self.prev_btn = _mk_button("", "tutorialPrev")
        self.prev_btn.clicked.connect(self.controller.prev)
        self.skip_btn = _mk_button("", "tutorialSkipStep")
        self.skip_btn.clicked.connect(self.controller.skip_step)
        self.next_btn = _mk_button("", "tutorialNext")
        self.next_btn.clicked.connect(self.controller.next)
        self.finish_btn = _mk_button("", "tutorialFinish")
        self.finish_btn.clicked.connect(self.controller.finish)
        self.again_btn = _mk_button("", "tutorialAgain")
        self.again_btn.clicked.connect(self.controller.again)
        self.back_btn = _mk_button("", "tutorialBackToWorkbench")
        self.back_btn.clicked.connect(self.controller.back_to_workbench)
        for b in (self.prev_btn, self.skip_btn):
            foot.addWidget(b, 0)
        foot.addStretch(1)
        for b in (self.next_btn, self.finish_btn, self.again_btn, self.back_btn):
            foot.addWidget(b, 0)
        lay.addLayout(foot)
        self.apply_style(self.colors, self.pct)
        self.hide()

    def apply_style(self, colors: Mapping[str, str], pct: int) -> None:
        self.colors = dict(colors)
        self.pct = FS.normalize_percent(pct)
        self.setStyleSheet(build_panel_qss(self.colors, self.pct))
        for w in self.findChildren(QLabel):
            w.style().unpolish(w); w.style().polish(w)

    def _set_met(self, met: bool) -> None:
        self.completion.setProperty("met", "true" if met else "false")
        self.completion.style().unpolish(self.completion)
        self.completion.style().polish(self.completion)

    def render(self, v: Mapping[str, Any]) -> None:
        "ZH: 按控制器给出的纯展示数据刷新卡片；不触发任何宿主动作。 EN: Refresh the card from controller-provided presentation data only; triggers no host action."
        c = self.colors
        finished = bool(v.get("finished"))
        mode = str(v.get("mode") or T.MODE_DEMO)
        read_only = bool(v.get("read_only"))
        badge_text = str(v.get("badge") or "")
        if self.badge.text() != badge_text:
            self.badge.setText(badge_text)
        self.badge.setProperty("readOnly", "true" if read_only else "false")
        self.badge.style().unpolish(self.badge); self.badge.style().polish(self.badge)
        self.topic_label.setText(str(v.get("topic_title") or ""))
        self.step_count.setText(str(v.get("step_count") or ""))
        self.title.setText(str(v.get("step_title") or ""))
        self.body.setText(str(v.get("body") or ""))
        self.body.setVisible(bool(str(v.get("body") or "").strip()))
        hint = str(v.get("hint") or "")
        self.hint.setText(hint)
        self.hint.setVisible(bool(hint.strip()) and not finished)
        done = str(v.get("done") or "")
        met = bool(v.get("completion_met"))
        self.completion.setText(str(v.get("completion_text") or ""))
        self.completion.setVisible(bool(done.strip()) and not finished)
        self._set_met(met)
        demo_visible = bool(v.get("demo_visible")) and not finished
        self.demo.setVisible(demo_visible)
        if demo_visible:
            self.demo.set_step(str(v.get("topic_id") or T.QUICK_START_ID), str(v.get("step_id") or ""),
                               int(v.get("index") or 0), int(v.get("total") or 1), c, self.pct)
            self.demo.setAccessibleName(_tr("ui.tutorial.demo.caption"))
        notice = str(v.get("notice") or "")
        self.notice.setText(notice)
        self.notice.setVisible((not finished) and bool(notice.strip()))
        fb_visible = bool(v.get("fallback_visible")) and not finished
        self.fallback.setVisible(fb_visible)
        if fb_visible:
            self.fallback_reason.setText(str(v.get("fallback_reason") or ""))
            self.fallback_inline.setText(str(v.get("fallback_inline") or ""))
            loc_visible = bool(v.get("locate_visible"))
            self.locate_btn.setVisible(loc_visible)
            self.locate_btn.setText(str(v.get("locate_text") or ""))
            self.locate_btn.setEnabled(bool(v.get("locate_enabled")))
            self.locate_btn.setToolTip(str(v.get("locate_tip") or ""))
        for b in (self.mode_demo, self.mode_follow):
            b.setVisible(not finished)
        self.mode_demo.setText(_tr("ui.tutorial.mode.demo"))
        self.mode_follow.setText(_tr("ui.tutorial.mode.follow"))
        self.mode_demo.setChecked(mode == T.MODE_DEMO)
        self.mode_follow.setChecked(mode == T.MODE_FOLLOW)
        self.keys_tip.setText(str(v.get("keys_tip") or ""))
        self.keys_tip.setVisible(not finished)
        self.close_btn.setText(_tr("ui.tutorial.button.end"))
        self.close_btn.setToolTip(_tr("ui.tutorial.button.end_tip"))
        self.prev_btn.setText(_tr("ui.tutorial.button.prev"))
        self.skip_btn.setText(_tr("ui.tutorial.button.skip_step"))
        self.next_btn.setText(_tr("ui.tutorial.button.next"))
        self.finish_btn.setText(_tr("ui.tutorial.button.finish"))
        self.again_btn.setText(_tr("ui.tutorial.button.again"))
        self.back_btn.setText(_tr("ui.tutorial.button.back"))
        self.prev_btn.setVisible(not finished)
        self.prev_btn.setEnabled(bool(v.get("can_prev")))
        is_last = bool(v.get("is_last"))
        self.skip_btn.setVisible((not finished) and (not is_last))
        self.skip_btn.setEnabled((not finished) and (not is_last))
        self.next_btn.setVisible((not finished) and (not is_last))
        self.next_btn.setEnabled((not finished) and (not is_last))
        self.finish_btn.setVisible((not finished) and is_last)
        self.again_btn.setVisible(finished or is_last)
        self.back_btn.setVisible(finished or is_last)
        self.locate_btn.setText(_tr("ui.tutorial.fallback.locate"))


# ---------------------------------------------------------------------------
# Compact bottom step bar for tiny windows | ZH: 极小窗口底部步骤条（可收起）
# ---------------------------------------------------------------------------
class TutorialCompactBar(QFrame):
    "ZH: 极小窗口（默认 <680×420 逻辑像素）使用的底部步骤条；可收起为单行，展开显示说明/回退/模式。 EN: Bottom step bar for tiny windows (default <680×420 logical px); collapses to one row and expands to show copy/fallback/modes."

    def __init__(self, controller: "TutorialController"):
        super().__init__(controller.host)
        self.controller = controller
        self.host = controller.host
        self.setObjectName("tutorialCompactBar")
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.colors = host_colors(self.host)
        self.pct = host_font_scale(self.host)
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 6, 10, 6)
        root.setSpacing(6)
        row = QHBoxLayout()
        row.setSpacing(5)
        self.badge = QLabel("")
        self.badge.setObjectName("tutorialCompactBadge")
        row.addWidget(self.badge, 0)
        self.title = QLabel("")
        self.title.setObjectName("tutorialCompactTitle")
        self.title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        row.addWidget(self.title, 1)
        self.step_count = QLabel("")
        self.step_count.setObjectName("tutorialCompactStepCount")
        row.addWidget(self.step_count, 0)
        self.prev_btn = _mk_button("", "tutorialCompactPrev")
        self.prev_btn.clicked.connect(self.controller.prev)
        row.addWidget(self.prev_btn, 0)
        self.next_btn = _mk_button("", "tutorialCompactNext")
        self.next_btn.clicked.connect(self.controller.next_or_finish)
        row.addWidget(self.next_btn, 0)
        self.expand_btn = _mk_button("", "tutorialCompactExpand")
        self.expand_btn.clicked.connect(self.controller.toggle_compact_expanded)
        row.addWidget(self.expand_btn, 0)
        self.close_btn = _mk_button("", "tutorialCompactClose")
        self.close_btn.clicked.connect(self.controller.request_close)
        row.addWidget(self.close_btn, 0)
        root.addLayout(row)
        self.body_wrap = QWidget()
        self.body_wrap.setObjectName("tutorialCompactBodyWrap")
        bl = QVBoxLayout(self.body_wrap)
        bl.setContentsMargins(0, 2, 0, 0)
        bl.setSpacing(5)
        self.body = QLabel("")
        self.body.setObjectName("tutorialCompactBody")
        self.body.setWordWrap(True)
        bl.addWidget(self.body)
        self.hint = QLabel("")
        self.hint.setObjectName("tutorialCompactHint")
        self.hint.setWordWrap(True)
        bl.addWidget(self.hint)
        self.fallback_reason = QLabel("")
        self.fallback_reason.setObjectName("tutorialCompactFallback")
        self.fallback_reason.setWordWrap(True)
        bl.addWidget(self.fallback_reason)
        self.locate_btn = _mk_button("", "tutorialCompactLocate")
        self.locate_btn.clicked.connect(self.controller.locate_current)
        bl.addWidget(self.locate_btn, 0, Qt.AlignLeft)
        mrow = QHBoxLayout()
        mrow.setSpacing(5)
        self.mode_demo = _mk_button("", "tutorialCompactModeDemo")
        self.mode_demo.setCheckable(True)
        self.mode_demo.clicked.connect(lambda: self.controller.set_mode(T.MODE_DEMO))
        self.mode_follow = _mk_button("", "tutorialCompactModeFollow")
        self.mode_follow.setCheckable(True)
        self.mode_follow.clicked.connect(lambda: self.controller.set_mode(T.MODE_FOLLOW))
        self.skip_btn = _mk_button("", "tutorialCompactSkip")
        self.skip_btn.clicked.connect(self.controller.skip_step)
        self.again_btn = _mk_button("", "tutorialCompactAgain")
        self.again_btn.clicked.connect(self.controller.again)
        self.back_btn = _mk_button("", "tutorialCompactBack")
        self.back_btn.clicked.connect(self.controller.back_to_workbench)
        mrow.addWidget(self.mode_demo, 0)
        mrow.addWidget(self.mode_follow, 0)
        mrow.addSpacing(4)
        mrow.addWidget(self.skip_btn, 0)
        mrow.addWidget(self.again_btn, 0)
        mrow.addWidget(self.back_btn, 0)
        mrow.addStretch(1)
        bl.addLayout(mrow)
        self.keys_tip = QLabel("")
        self.keys_tip.setObjectName("tutorialKeysTip")
        self.keys_tip.setWordWrap(True)
        bl.addWidget(self.keys_tip)
        root.addWidget(self.body_wrap)
        self.apply_style(self.colors, self.pct)
        self.hide()

    def apply_style(self, colors: Mapping[str, str], pct: int) -> None:
        self.colors = dict(colors)
        self.pct = FS.normalize_percent(pct)
        self.setStyleSheet(build_panel_qss(self.colors, self.pct))
        for w in self.findChildren(QLabel):
            w.style().unpolish(w); w.style().polish(w)

    def render(self, v: Mapping[str, Any]) -> None:
        finished = bool(v.get("finished"))
        mode = str(v.get("mode") or T.MODE_DEMO)
        read_only = bool(v.get("read_only"))
        self.badge.setText(str(v.get("badge") or ""))
        self.badge.setProperty("readOnly", "true" if read_only else "false")
        self.badge.style().unpolish(self.badge); self.badge.style().polish(self.badge)
        self.title.setText(str(v.get("step_title") or ""))
        self.step_count.setText(str(v.get("step_count") or ""))
        is_last = bool(v.get("is_last"))
        self.body.setText(str(v.get("body") or ""))
        self.hint.setText(str(v.get("hint") or ""))
        self.hint.setVisible(bool(str(v.get("hint") or "").strip()) and not finished)
        self.fallback_reason.setText(str(v.get("fallback_reason") or ""))
        fb_visible = bool(v.get("fallback_visible")) and not finished
        self.fallback_reason.setVisible(fb_visible)
        self.locate_btn.setVisible(fb_visible and bool(v.get("locate_visible")))
        self.locate_btn.setEnabled(bool(v.get("locate_enabled")))
        self.locate_btn.setText(_tr("ui.tutorial.fallback.locate"))
        self.locate_btn.setToolTip(str(v.get("locate_tip") or ""))
        self.mode_demo.setText(_tr("ui.tutorial.mode.demo"))
        self.mode_follow.setText(_tr("ui.tutorial.mode.follow"))
        self.mode_demo.setChecked(mode == T.MODE_DEMO)
        self.mode_follow.setChecked(mode == T.MODE_FOLLOW)
        self.mode_demo.setVisible(not finished)
        self.mode_follow.setVisible(not finished)
        self.skip_btn.setText(_tr("ui.tutorial.button.skip_step"))
        self.skip_btn.setVisible((not finished) and (not is_last))
        self.again_btn.setText(_tr("ui.tutorial.button.again"))
        self.again_btn.setVisible(finished or is_last)
        self.back_btn.setText(_tr("ui.tutorial.button.back"))
        self.back_btn.setVisible(finished or is_last)
        self.keys_tip.setText(str(v.get("keys_tip") or ""))
        self.close_btn.setText(_tr("ui.tutorial.button.end"))
        self.close_btn.setToolTip(_tr("ui.tutorial.button.end_tip"))
        self.prev_btn.setText(_tr("ui.tutorial.button.prev"))
        self.prev_btn.setVisible(not finished)
        self.prev_btn.setEnabled(bool(v.get("can_prev")))
        self.next_btn.setText(_tr("ui.tutorial.button.finish") if is_last else _tr("ui.tutorial.button.next"))
        self.next_btn.setVisible(not finished)
        expanded = bool(self.controller.compact_expanded)
        self.expand_btn.setText(_tr("ui.tutorial.compact.collapse") if expanded else _tr("ui.tutorial.compact.expand"))
        self.body_wrap.setVisible(expanded)


# ---------------------------------------------------------------------------
# Close warning (simulated session still running) | ZH: 关闭提醒：模拟会话仍在运行
# ---------------------------------------------------------------------------
class TutorialCloseDialog(QDialog):
    "ZH: 只提醒并让用户明确选择返回模拟板/退出不停止/取消；从不自动 STOP，不触碰其他板卡。 EN: Warn only and let the user explicitly return to the simulated board, exit without stopping, or cancel; never auto-STOPs or touches other boards."
    returnRequested = Signal(str)
    exitRequested = Signal()

    def __init__(self, host: QWidget, env: T.TutorialEnvironment, running_keys: Sequence[str], controller: "TutorialController"):
        super().__init__(host)
        self.setObjectName("tutorialCloseDialog")
        self.setWindowTitle(_tr("ui.tutorial.close.running_title"))
        self.setModal(True)
        self._controller = controller
        self.env = env
        self.running_keys = tuple(running_keys)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        title = QLabel(_tr("ui.tutorial.close.running_title"))
        title.setStyleSheet("font-weight:600;font-size:15px;")
        lay.addWidget(title)
        names = "、".join(env.label(k) for k in self.running_keys) if self.running_keys else ""
        body = QLabel(_tr("ui.tutorial.close.running_body", _0=names))
        body.setWordWrap(True)
        lay.addWidget(body)
        self.return_buttons: list[QPushButton] = []
        for i, key in enumerate(self.running_keys):
            if len(self.running_keys) == 1:
                text = _tr("ui.tutorial.close.return_board")
            else:
                text = _tr("ui.tutorial.close.return_board_named", _0=env.label(key))
            b = QPushButton(text)
            b.setObjectName("tutorialReturnBoard" if i == 0 else "tutorialReturnBoard_%d" % i)
            b.clicked.connect(lambda checked=False, k=key: self._pick_return(k))
            lay.addWidget(b)
            self.return_buttons.append(b)
        self.exit_btn = QPushButton(_tr("ui.tutorial.close.exit_keep"))
        self.exit_btn.setObjectName("tutorialExitKeep")
        self.exit_btn.clicked.connect(self._pick_exit)
        lay.addWidget(self.exit_btn)
        self.cancel_btn = QPushButton(_tr("ui.tutorial.close.cancel"))
        self.cancel_btn.setObjectName("tutorialCancelClose")
        self.cancel_btn.clicked.connect(self.reject)
        lay.addWidget(self.cancel_btn)
        self.decision = "cancel"
        self.resize(min(460, max(340, int(host.width()) - 40)), self.sizeHint().height())

    def _pick_return(self, key: str) -> None:
        self.decision = "return"
        self.returnRequested.emit(str(key))
        self.accept()

    def _pick_exit(self) -> None:
        self.decision = "exit"
        self.exitRequested.emit()
        self.accept()

    def reject(self) -> None:
        if self.decision == "cancel":
            pass
        super().reject()


# ---------------------------------------------------------------------------
# First-run non-blocking hint | ZH: 首次进入非阻塞提示（不弹模态、不抢焦点）
# ---------------------------------------------------------------------------
class TutorialFirstRunHint(QFrame):
    "ZH: 首次进入的非模态小提示：不抢焦点、不阻塞启动/更新/恢复草稿/连接；开始或跳过都持久化，入口永远保留。 EN: Non-modal first-run hint: never steals focus or blocks startup/update/draft recovery/connect; starting or skipping persists, entries stay forever."
    startRequested = Signal()
    skipRequested = Signal()

    def __init__(self, host: QWidget):
        super().__init__(host)
        self.host = host
        self.setObjectName("tutorialFirstRunHint")
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.NoFocus)
        self.colors = host_colors(host)
        self.pct = host_font_scale(host)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 10, 8)
        lay.setSpacing(8)
        self.icon = QLabel("?")
        self.icon.setObjectName("tutorialHintIcon")
        self.icon.setFixedWidth(FS.scaled_px(16, self.pct))
        lay.addWidget(self.icon, 0, Qt.AlignTop)
        self.text = QLabel("")
        self.text.setObjectName("tutorialHintText")
        self.text.setWordWrap(True)
        lay.addWidget(self.text, 1)
        self.start_btn = _mk_button("", "tutorialFirstRunStart")
        self.start_btn.clicked.connect(self.startRequested.emit)
        lay.addWidget(self.start_btn, 0)
        self.skip_btn = _mk_button("", "tutorialFirstRunSkip")
        self.skip_btn.clicked.connect(self.skipRequested.emit)
        lay.addWidget(self.skip_btn, 0)
        self.apply_style()
        self.hide()

    def apply_style(self) -> None:
        self.colors = host_colors(self.host)
        self.pct = host_font_scale(self.host)
        self.setStyleSheet(build_panel_qss(self.colors, self.pct))
        c = self.colors
        self.setStyleSheet(self.styleSheet() + "\nQLabel#tutorialHintIcon { background:%s; color:%s; border-radius:%dpx; font-weight:700; font-size:%dpx; padding:%dpx; }" % (
            c.get("accent", "#705697"), c.get("onAccent", "#FFFFFF"), FS.scaled_px(9, self.pct), FS.scaled_px(11, self.pct), FS.scaled_px(2, self.pct)))
        for w in self.findChildren(QLabel):
            w.style().unpolish(w); w.style().polish(w)

    def prepare(self, welcome: bool) -> None:
        self.apply_style()
        if welcome:
            self.text.setText(_tr("ui.tutorial.first_run.welcome"))
            self.start_btn.setText(_tr("ui.tutorial.first_run.start"))
            self.skip_btn.setText(_tr("ui.tutorial.first_run.skip"))
        else:
            self.text.setText(_tr("ui.tutorial.first_run.non_welcome"))
            self.start_btn.setText(_tr("ui.tutorial.first_run.open"))
            self.skip_btn.setText(_tr("ui.tutorial.first_run.dismiss"))
        self.start_btn.setToolTip(_tr("ui.tutorial.first_run.start_tip"))
        self.skip_btn.setToolTip(_tr("ui.tutorial.first_run.skip_tip"))
        self.adjustSize()

    def show_without_activating(self) -> None:
        "ZH: 显示但不激活窗口/不 setFocus；仅 raise 保证可见。 EN: Show without activating the window or calling setFocus; only raise to stay visible."
        try:
            self.show()
            self.raise_()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Controller | ZH: 教程控制器（会话、浮层、定位、关闭策略、键盘、语言/字号/主题刷新）
# ---------------------------------------------------------------------------
COMPACT_WIDTH = 680
COMPACT_HEIGHT = 500
CARD_MARGIN = 10
TICK_MS = 160
ENV_POLL_MS = 700


def default_completion_probe(host: Any, signal: str) -> bool:
    "ZH: 保守的真实状态完成探测（只读）；不确定的动作返回 False，由用户自行下一步或点击完成。 EN: Conservative read-only completion probe; uncertain actions return False so the user decides Next/Finish."
    try:
        engine = getattr(host, "engine", None)
        boards = list((getattr(engine, "boards", {}) or {}).values())
        page = getattr(host, "page", None)
        if signal == "board_chosen":
            return bool(getattr(host, "selected_key", None)) or page == page_index(host, "boards")
        if signal == "sim_connected":
            return any((str(getattr(b, "source", "")) == "sim" or getattr(b, "model", None) == 0xFF01)
                       and getattr(b, "info", None) is not None for b in boards)
        if signal == "real_connected":
            return any(str(getattr(b, "source", "")) != "sim" and getattr(b, "model", None) != 0xFF01
                       and getattr(b, "info", None) is not None for b in boards)
        if signal == "rate_configured":
            combo = getattr(host, "rate_combo", None)
            return bool(getattr(host, "selected_key", None)) and combo is not None and bool(combo.isEnabled())
        if signal == "data_visible":
            heat = getattr(host, "heat", None)
            return bool(any(getattr(b, "latest_codes", None) is not None for b in boards)
                        or (heat is not None and getattr(heat, "codes", None) is not None))
        if signal in ("real_status_checked",):
            return any(str(getattr(b, "source", "")) != "sim" and getattr(b, "info", None) is not None for b in boards)
    except Exception:
        return False
    return False


def default_return_to_board(host: Any, key: str) -> bool:
    "ZH: 显式返回指定模拟板：只切换选中与数据页，不发设备命令、不停止任何板、不触碰其他板。 EN: Explicitly return to the chosen simulated board: only selects it and opens the data page; sends no device command, stops nothing and never touches other boards."
    try:
        if key not in (getattr(getattr(host, "engine", None), "boards", {}) or {}):
            return False
        sel = getattr(host, "_select_board", None)
        if callable(sel):
            sel(key)
        idx = page_index(host, "heatmap")
        set_page = getattr(host, "_set_page", None)
        if idx is not None and callable(set_page):
            set_page(idx)
        refresh = getattr(host, "refresh", None)
        if callable(refresh):
            refresh()
        return True
    except Exception:
        return False


def _find_layout_with_widget(layout: Any, widget: QWidget) -> Any:
    "ZH: 递归查找直接包含目标控件的布局，用于把教程按钮插到选板按钮旁而不改 mainwindow。 EN: Recursively find the layout directly containing a widget so the Tutorial button can sit beside Select board without editing mainwindow."
    if layout is None:
        return None
    try:
        for i in range(layout.count()):
            item = layout.itemAt(i)
            if item is None:
                continue
            if item.widget() is widget:
                return layout
            sub = item.layout()
            if sub is not None:
                hit = _find_layout_with_widget(sub, widget)
                if hit is not None:
                    return hit
    except Exception:
        return None
    return None


def _menu_anchor(host: QWidget, anchor: Any = None) -> QPoint:
    try:
        if isinstance(anchor, QWidget):
            return anchor.mapToGlobal(QPoint(0, anchor.height() + 2))
        return host.mapToGlobal(QPoint(24, max(48, host.height() // 3)))
    except Exception:
        return QPoint(24, 48)


class TutorialController(QObject):
    "ZH: 教程总控：持有引擎会话与浮层，负责启动/推进/定位/关闭、键盘与重排；下一步/跳过永不调用宿主真实动作。 EN: Tutorial orchestrator: owns the engine session and overlay; handles start/advance/locate/close, keyboard and relayout; Next/Skip never invoke real host actions."

    opened = Signal(str)
    closed = Signal(str)
    stepChanged = Signal(int, str)
    modeChanged = Signal(str)
    finished = Signal(str)
    returnToBoardRequested = Signal(str)
    firstRunSkipped = Signal()
    languageChanged = Signal(str)

    def __init__(self, host: QWidget, *, settings: Any = None, storage: Any = None,
                 selector_map: Mapping[str, TargetSelector] | None = None,
                 environment_probe: Callable[[Any], Any] | None = None,
                 locator: Callable[[Any, str], Any] | None = None,
                 return_to_board: Callable[[str], Any] | None = None,
                 completion_probe: Callable[[Any, str], bool] | None = None,
                 auto_advance: bool = False, timer_ms: int = TICK_MS,
                 env_poll_ms: int = ENV_POLL_MS, compact_width: int = COMPACT_WIDTH,
                 compact_height: int = COMPACT_HEIGHT):
        super().__init__(host)
        self.host = host
        self.settings = settings if settings is not None else getattr(host, "settings", None)
        if isinstance(storage, T.TutorialStorage):
            self.storage = storage
        elif storage is not None:
            self.storage = T.TutorialStorage(storage)
        elif self.settings is not None:
            self.storage = T.TutorialStorage(self.settings)
        else:
            self.storage = T.TutorialStorage({})
        self.session = T.TutorialSession(self.storage)
        self.selector_map = selector_map or TARGET_SELECTORS
        self.environment_probe = environment_probe or probe_environment
        self.locator = locator
        self.return_to_board_cb = return_to_board
        self.completion_probe = completion_probe or default_completion_probe
        self.auto_advance = bool(auto_advance)
        self.timer_ms = max(50, int(timer_ms))
        self.env_poll_ms = max(100, int(env_poll_ms))
        self.compact_width = int(compact_width)
        self.compact_height = int(compact_height)
        self.active = False
        self.compact = False
        self.compact_expanded = False
        self.hooks: "TutorialEntryHooks | None" = None
        self.close_dialog: TutorialCloseDialog | None = None
        self.entry_menu: QMenu | None = None
        self.last_view: dict[str, Any] = {}
        self.last_environment = T.TutorialEnvironment()
        self.last_target: TargetState | None = None
        self.last_targets: list[TargetState] = []
        self.last_locate: dict[str, Any] = {}
        self.last_error = ""
        self.card_rect = QRect()
        self.bar_rect = QRect()
        self._prior_focus: Any = None
        self._app: QApplication | None = None
        self._timer = QTimer(self)
        self._timer.setInterval(self.timer_ms)
        self._timer.timeout.connect(self._tick)
        self._last_lang = _i18n.current_language()
        self._last_pct = host_font_scale(host)
        self._last_theme = self._theme_sig()
        self._last_env_time = 0.0
        self._env_dirty = True
        self._refresh_pending = False
        self._watched: set[int] = set()
        self._locate_attempted = False
        self._auto_advanced: set[tuple[str, int]] = set()
        self.spotlight = TutorialSpotlight(host)
        self.card = TutorialCard(self)
        self.compact_bar = TutorialCompactBar(self)
        self._sync_styles(force=True)

    # -- properties -----------------------------------------------------------
    @property
    def mode(self) -> str:
        return self.session.mode

    @property
    def topic(self) -> T.TutorialTopic:
        return self.session.topic

    @property
    def index(self) -> int:
        return self.session.index

    @property
    def read_only(self) -> bool:
        return self.session.read_only

    def current_step(self) -> T.TutorialStep:
        return self.session.step

    def entries(self) -> tuple[T.TutorialTopic, ...]:
        "ZH: 永远可用的专题入口（与完成/跳过无关）。 EN: Always-available topic entries (independent of completion/skip)."
        return self.session.entries()

    def _theme_sig(self) -> tuple:
        try:
            return (getattr(self.host, "theme_id", None), tuple(sorted(host_colors(self.host).items())))
        except Exception:
            return ()

    def _sync_styles(self, force: bool = False) -> None:
        colors = host_colors(self.host)
        pct = host_font_scale(self.host)
        if force or pct != self._last_pct or self._theme_sig() != self._last_theme:
            self._last_pct = pct
            self._last_theme = self._theme_sig()
            self.card.apply_style(colors, pct)
            self.compact_bar.apply_style(colors, pct)
            self.spotlight.colors = dict(colors)
            if self.hooks is not None:
                try:
                    self.hooks.apply_style()
                except Exception:
                    pass

    # -- lifecycle ------------------------------------------------------------
    def start(self, topic_id: str = T.QUICK_START_ID, *, from_start: bool = False,
              mode: str | None = None, anchor: Any = None) -> bool:
        "ZH: 启动/恢复专题：先探测宿主运行状态，再写最小进度；默认只看演示，不触碰真实控件。 EN: Start/resume a topic: probe host state first, then write minimal progress; defaults to demo and never touches real widgets."
        if mode in T.MODES:
            self.session.set_mode(mode)
        env = self._probe_env()
        self.session.apply_environment(env)
        self.session.start(topic_id, from_start=from_start, mode=self.session.mode)
        self.storage.dismiss_first_run()
        self._locate_attempted = False
        self._auto_advanced.clear()
        self._env_dirty = False
        self._last_env_time = time.monotonic()
        if not self.active:
            self._prior_focus = QApplication.focusWidget()
            self.active = True
            self.compact_expanded = False
            self._install_app_filter()
            self.spotlight.show()
            self.card.show()
            self.compact_bar.show()
            self._timer.start()
        if self.hooks is not None:
            try:
                self.hooks.on_tutorial_opened()
            except Exception:
                pass
        self.refresh(environment=False, force=True)
        if self.hooks is not None:
            try:
                self.hooks.reposition_hint()
            except Exception:
                pass
        self.opened.emit(self.session.topic_id)
        return True

    def resume_or_start(self, mode: str | None = None) -> bool:
        "ZH: 优先继续未完成进度，否则从快速上手第 1 步开始。 EN: Resume incomplete progress first, otherwise start Quick start at step 1."
        if mode in T.MODES:
            self.session.set_mode(mode)
        info = self.storage.resume_info()
        if info is not None:
            return self.start(info.topic_id, from_start=False, mode=self.session.mode)
        return self.start(T.QUICK_START_ID, from_start=True, mode=self.session.mode)

    def _probe_env(self) -> T.TutorialEnvironment:
        try:
            env = self.environment_probe(self.host) if callable(self.environment_probe) else probe_environment(self.host)
            if isinstance(env, T.TutorialEnvironment):
                return env
            if isinstance(env, Mapping):
                return T.TutorialEnvironment(
                    experiment_active=bool(env.get("experiment_active")),
                    drafts_pending=bool(env.get("drafts_pending")),
                    running_sim_boards=tuple(env.get("running_sim_boards") or ()),
                    running_real_boards=tuple(env.get("running_real_boards") or ()),
                    board_labels=dict(env.get("board_labels") or {}),
                )
        except Exception as exc:
            self.last_error = "environment_probe: " + type(exc).__name__ + ": " + str(exc)
        return T.TutorialEnvironment()

    def _refresh_environment(self) -> T.TutorialEnvironment:
        env = self._probe_env()
        self.last_environment = env
        self.session.apply_environment(env)
        self._last_env_time = time.monotonic()
        self._env_dirty = False
        return env

    def set_mode(self, mode: str) -> bool:
        "ZH: 切换演示/跟着操作；进入跟着操作前重新探测实验/草稿，条件不满足时自动只读讲解。 EN: Switch Demo/Follow; re-probes experiment/drafts before Follow and automatically becomes read-only when needed."
        if mode not in T.MODES:
            return False
        changed = self.session.mode != mode
        self.session.set_mode(mode)
        if mode == T.MODE_FOLLOW:
            self._refresh_environment()
        self.compact_expanded = False
        self._locate_attempted = False
        self._auto_advanced.clear()
        self.refresh(environment=True, force=True)
        if changed:
            self.modeChanged.emit(mode)
        return True

    def prev(self) -> bool:
        if not self.active or self.session.finished:
            return False
        moved = self.session.prev()
        if moved:
            self._locate_attempted = False
            self.refresh(environment=True, force=True)
            self.stepChanged.emit(self.session.index, self.session.step.id)
        return moved

    def next(self) -> bool:
        "ZH: 下一步只推进讲解并保存步骤，绝不代替用户点击/采集/保存/丢弃。 EN: Next only advances the explanation and saves the step; it never clicks, starts capture, saves or discards for the user."
        if not self.active or self.session.finished:
            return False
        moved = self.session.next()
        if moved:
            self._locate_attempted = False
            self.refresh(environment=True, force=True)
            self.stepChanged.emit(self.session.index, self.session.step.id)
        return moved

    def next_or_finish(self) -> bool:
        if self.session.is_last:
            return self.finish()
        return self.next()

    def skip_step(self) -> bool:
        if not self.active or self.session.finished:
            return False
        if self.session.is_last:
            return self.finish()
        moved = self.session.skip_step()
        if moved:
            self._locate_attempted = False
            self.refresh(environment=True, force=True)
            self.stepChanged.emit(self.session.index, self.session.step.id)
        return moved

    def finish(self) -> bool:
        if not self.active or self.session.finished:
            return False
        self.session.finish()
        self._locate_attempted = False
        self.refresh(environment=False, force=True)
        self.finished.emit(self.session.topic_id)
        return True

    def again(self) -> QMenu | None:
        "ZH: 再学一项：打开专题菜单；不自动开始、不触碰实验。 EN: Learn another: opens the topic menu; starts nothing automatically and never touches experiments."
        return self.open_entry(anchor=self.card if self.card.isVisible() else self.compact_bar, popup=True)

    def back_to_workbench(self) -> None:
        "ZH: 返回工作台：只关闭教程浮层；不切换板卡/页面、不停止采集。 EN: Back to workbench: closes the overlay only; switches no board/page and stops no capture."
        self.force_close("back-to-workbench")

    def toggle_compact_expanded(self) -> bool:
        self.compact_expanded = not self.compact_expanded
        self.refresh(environment=False, force=True)
        return self.compact_expanded

    # -- locating -------------------------------------------------------------
    def locate_current(self) -> bool:
        "ZH: 定位到这里：只读或只改视图定位，不取消编辑/不切板/不改变实验；只读时不做任何导航。 EN: Locate: navigation-only, never cancels edits, switches boards or changes experiments; does nothing while read-only."
        if not self.active or self.session.finished or self.session.mode != T.MODE_FOLLOW:
            self.last_locate = {"ok": False, "blocked": "inactive-or-demo"}
            return False
        self._refresh_environment()
        if self.session.read_only:
            self._locate_attempted = False
            self.last_locate = {"ok": False, "blocked": "read-only", "reason_key": self.session.policy.reason_key}
            self.refresh(environment=False, force=True)
            return False
        target = self.last_target
        target_id = target.target_id if target is not None and target.target_id else (self.session.step.targets[0] if self.session.step.targets else "")
        if not target_id:
            self.last_locate = {"ok": False, "blocked": "no-target"}
            return False
        self._locate_attempted = True
        try:
            if self.locator is not None:
                res = self.locator(self.host, target_id)
                if isinstance(res, Mapping):
                    out = dict(res)
                else:
                    out = {"ok": bool(res), "target": target_id}
            else:
                out = locate_target(self.host, target_id, self.selector_map)
        except Exception as exc:
            out = {"ok": False, "target": target_id, "error": type(exc).__name__ + ": " + str(exc)}
        self.last_locate = out
        QTimer.singleShot(0, lambda: self.refresh(environment=False, force=True) if self.active else None)
        self.refresh(environment=False, force=True)
        return bool(out.get("ok"))

    # -- menus / palette ------------------------------------------------------
    def build_entry_menu(self) -> QMenu:
        "ZH: 构建“使用教程”菜单：有未完成进度时提供“继续上次”，每个专题都可从头启动；入口不依赖是否完成。 EN: Build the Tutorial menu: Resume appears only for incomplete progress; every topic is startable from the beginning; entries never depend on completion."
        menu = QMenu(self.host)
        menu.setObjectName("tutorialEntryMenu")
        info = self.storage.resume_info()
        if info is not None:
            title = _tr(info.title_key)
            act = menu.addAction(_tr("ui.tutorial.entry.resume_item", _0=title, _1=info.step + 1, _2=info.total))
            act.setObjectName("tutorialEntryResume")
            act.setData({"tutorial_action": "resume", "topic": info.topic_id})
            act.triggered.connect(lambda checked=False, t=info.topic_id: self.start(t, from_start=False, mode=T.MODE_DEMO))
            menu.addSeparator()
        saved = self.storage.load_progress()
        for topic in T.list_topics():
            label = _tr(topic.title_key)
            if saved is not None and saved.topic == topic.id:
                text = _tr("ui.tutorial.entry.restart_topic", _0=label)
            else:
                text = _tr("ui.tutorial.entry.start_topic", _0=label)
            act = menu.addAction(text)
            act.setObjectName("tutorialEntry_" + topic.id)
            act.setToolTip(_tr(topic.summary_key))
            act.setData({"tutorial_action": "start", "topic": topic.id})
            act.triggered.connect(lambda checked=False, t=topic.id: self.start(t, from_start=True, mode=T.MODE_DEMO))
        return menu

    def open_entry(self, anchor: Any = None, popup: bool = True) -> QMenu | None:
        "ZH: 打开统一入口菜单（欢迎页/帮助/命令面板/再学一项共用）；不直接开始任何采集动作。 EN: Open the unified entry menu (welcome/help/palette/learn-another share it); performs no capture action."
        menu = self.build_entry_menu()
        self.entry_menu = menu
        if popup:
            try:
                menu.popup(_menu_anchor(self.host, anchor))
            except Exception:
                pass
        return menu

    def palette_entries(self) -> list[tuple[str, Callable[[], Any]]]:
        "ZH: 命令面板条目：继续上次（若有）、快速上手、选择专题；与欢迎页/帮助菜单同一控制器。 EN: Command-palette entries: resume (if any), Quick start, choose topic; same controller as welcome/Help."
        out: list[tuple[str, Callable[[], Any]]] = []
        info = self.storage.resume_info()
        if info is not None:
            out.append((_tr("ui.tutorial.entry.palette_resume", _0=_tr(info.title_key), _1=info.step + 1, _2=info.total),
                        lambda t=info.topic_id: self.start(t, from_start=False, mode=T.MODE_DEMO)))
        out.append((_tr("ui.tutorial.entry.palette_quick"), lambda: self.start(T.QUICK_START_ID, from_start=True, mode=T.MODE_DEMO)))
        out.append((_tr("ui.tutorial.entry.palette_more"), lambda: self.open_entry(popup=True)))
        return out

    # -- refresh / paint ------------------------------------------------------
    def _check_completion(self) -> bool:
        if self.session.mode != T.MODE_FOLLOW or self.session.finished:
            return False
        step = self.session.step
        try:
            if callable(self.completion_probe):
                ok = bool(self.completion_probe(self.host, step.completion_signal))
            else:
                ok = False
        except Exception:
            ok = False
        if ok:
            self.session.note_completion(step.completion_signal, True)
        return ok

    def _build_view(self, target: TargetState | None) -> dict[str, Any]:
        s = self.session
        topic = s.topic
        step = s.step
        finished = bool(s.finished)
        mode = s.mode
        read_only = s.read_only
        demo = mode == T.MODE_DEMO
        topic_title = _tr(topic.title_key)
        step_title = _tr(step.title_key) if not finished else _tr("ui.tutorial.completion.title")
        body = _tr(step.body_key) if not finished else _tr("ui.tutorial.completion.body", _0=topic_title)
        hint = "" if finished else _tr(step.hint_key)
        done = "" if finished else _tr(step.done_key)
        completion_met = bool(not finished and mode == T.MODE_FOLLOW and self._check_completion())
        if demo:
            badge = _tr("ui.tutorial.mode.demo_badge")
            notice = "" if finished else _tr("ui.tutorial.notice.demo")
        elif read_only:
            badge = _tr("ui.tutorial.mode.readonly_badge")
            notice = "" if finished else _tr(s.policy.reason_key)
        else:
            badge = _tr("ui.tutorial.mode.follow_badge")
            notice = "" if finished else _tr("ui.tutorial.notice.follow")
        step_count = _tr("ui.tutorial.card.step_count_done", _0=str(s.total)) if finished else _tr("ui.tutorial.card.step_count", _0=str(s.index + 1), _1=str(s.total))
        fallback_visible = False
        fallback_reason = ""
        fallback_inline = ""
        locate_visible = False
        locate_enabled = False
        locate_tip = ""
        if (not finished) and mode == T.MODE_FOLLOW and target is not None and target.status != "ok":
            fallback_visible = True
            sel = target.selector
            label = _tr(sel.label_key) if sel is not None else _tr("ui.tutorial.target.unknown")
            fallback_reason = _tr(target.reason_key, _0=label)
            if target.status == "disabled":
                fallback_inline = _tr("ui.tutorial.fallback.disabled_hint")
            else:
                fallback_inline = _tr("ui.tutorial.fallback.inline_help")
                if self._locate_attempted:
                    fallback_reason = fallback_reason + " " + _tr("ui.tutorial.fallback.locate_missing_after")
                possible = bool(self.locator) or (sel is not None and (bool(sel.page) or bool(sel.needs_side)))
                locate_visible = possible
                locate_enabled = possible and not read_only
                if read_only:
                    fallback_inline = fallback_inline + " " + _tr("ui.tutorial.fallback.readonly_hint")
                    locate_tip = _tr("ui.tutorial.fallback.readonly_locate_tip")
                else:
                    locate_tip = _tr("ui.tutorial.fallback.locate_tip")
        completion_text = _tr("ui.tutorial.card.completion", _0=done) if done else ""
        if completion_text and completion_met:
            completion_text = completion_text + "  ✓ " + _tr("ui.tutorial.card.completion_met")
        return {
            "topic_id": s.topic_id, "topic_title": topic_title, "step_id": step.id,
            "step_title": step_title, "body": body, "hint": hint, "done": done,
            "completion_text": completion_text, "completion_met": completion_met,
            "step_count": step_count, "badge": badge, "mode": mode, "read_only": read_only,
            "notice": notice, "demo_visible": demo and not finished,
            "fallback_visible": fallback_visible, "fallback_reason": fallback_reason,
            "fallback_inline": fallback_inline, "locate_visible": locate_visible,
            "locate_enabled": locate_enabled, "locate_tip": locate_tip,
            "can_prev": (not finished) and s.index > 0, "is_last": s.is_last, "finished": finished,
            "step_title_finished": _tr("ui.tutorial.completion.title"),
            "finished_title": _tr("ui.tutorial.completion.title"),
            "finished_body": _tr("ui.tutorial.completion.body", _0=topic_title),
            "keys_tip": _tr("ui.tutorial.card.keys_tip"),
            "index": s.index, "total": s.total,
        }

    def refresh(self, *, environment: bool = True, force: bool = False) -> None:
        "ZH: 重新解析语言/字号/主题/目标/环境并重排；所有异常被捕获并记录到 last_error，绝不向宿主抛出。 EN: Re-resolve language/font/theme/target/environment and relayout; all exceptions are captured in last_error and never escape to the host."
        if not self.active or self.host is None:
            return
        try:
            if environment:
                self._refresh_environment()
            self._sync_styles(force=force)
            lang = _i18n.current_language()
            if lang != self._last_lang:
                self._last_lang = lang
                self._retranslate_all()
            W, H = int(self.host.width()), int(self.host.height())
            self.compact = ((W < self.compact_width) or (H < self.compact_height)
                             or (H < 620 and self._last_pct >= 140))
            target: TargetState | None = None
            if self.session.mode == T.MODE_FOLLOW and not self.session.finished:
                target, states = resolve_step_target(self.host, self.session.step, self.selector_map)
                self.last_targets = states
            else:
                self.last_targets = []
            self.last_target = target
            self._remember_watched(target)
            view = self._build_view(target)
            self.last_view = view
            self.card.render(view)
            self.compact_bar.render(view)
            self._apply_overlay_visibility(target)
            self._layout_widgets()
            self._maybe_auto_advance(view)
        except Exception:
            import traceback as _tb
            self.last_error = _tb.format_exc()[-4000:]

    def _remember_watched(self, target: TargetState | None) -> None:
        self._watched = set()
        try:
            if self.host is not None:
                self._watched.add(id(self.host))
            w = target.widget if target is not None else None
            guard = 0
            while w is not None and guard < 64:
                self._watched.add(id(w))
                w = w.parentWidget()
                guard += 1
            side = getattr(self.host, "side", None)
            if side is not None:
                self._watched.add(id(side))
        except Exception:
            pass

    def _apply_overlay_visibility(self, target: TargetState | None) -> None:
        follow = self.session.mode == T.MODE_FOLLOW
        colors = host_colors(self.host)
        if follow and not self.session.finished:
            self.spotlight.set_state(target if (target is not None and target.available) else None, colors)
            self.spotlight.show()
        else:
            self.spotlight.hide()
        if self.compact:
            self.card.hide()
            self.compact_bar.show()
            self.compact_bar.raise_()
        else:
            self.compact_bar.hide()
            self.card.show()
            self.card.raise_()
        if self.spotlight.isVisible():
            self.spotlight.raise_()
            if self.compact:
                self.compact_bar.raise_()
            else:
                self.card.raise_()

    def _critical_rects(self) -> list[QRect]:
        out: list[QRect] = []
        for path in ("stop_all_btn", "hm_bg_stop_btn", "main_btn", "timeline.live_stop_btn"):
            w = _get_attr_path(self.host, path)
            if not isinstance(w, QWidget):
                continue
            try:
                if not w.isVisible():
                    continue
                out.append(QRect(w.mapTo(self.host, QPoint(0, 0)), w.size()).intersected(self.host.rect()))
            except Exception:
                continue
        return out

    @staticmethod
    def _overlap(a: QRect, b: QRect) -> int:
        if a.isEmpty() or b.isEmpty():
            return 0
        it = a.intersected(b)
        return max(0, it.width()) * max(0, it.height())

    def _top_inset(self) -> int:
        "ZH: 主窗口顶栏高度（含搜索/停止键），让卡片默认落在顶栏下方，不遮菜单或停止按钮。 EN: Host top-bar bottom (incl. search/stop controls) so the card defaults below the top bar and never covers menus or stop controls."
        try:
            top = getattr(self.host, "top", None)
            if isinstance(top, QWidget) and top.isVisible():
                r = QRect(top.mapTo(self.host, QPoint(0, 0)), top.size())
                return max(CARD_MARGIN, min(int(self.host.height() * 0.35), r.bottom() + 6))
        except Exception:
            pass
        return CARD_MARGIN

    def _choose_card_pos(self, w: int, h: int, target: QRect, criticals: list[QRect], demo: bool, min_y: int | None = None) -> QPoint:
        "ZH: 选不遮目标/停止键/顶栏/窗口边缘的位置；实在无法两全时优先不遮停止键并最小化对目标的覆盖。 EN: Choose a spot avoiding target, stop controls, top bar and window edges; when unavoidable, prioritise avoiding stop controls and minimise target overlap."
        W, H = max(1, int(self.host.width())), max(1, int(self.host.height()))
        margin = CARD_MARGIN
        top_y = max(margin, int(min_y if min_y is not None else margin))
        gap = 12
        cands: list[QPoint] = []
        if not target.isEmpty():
            y_r = max(top_y, min(H - h - margin, target.top()))
            cands.append(QPoint(target.right() + gap, y_r))
            cands.append(QPoint(target.left() - gap - w, y_r))
            x_b = max(margin, min(W - w - margin, target.left()))
            cands.append(QPoint(x_b, target.bottom() + gap))
            cands.append(QPoint(x_b, target.top() - gap - h))
        y_center = max(top_y, min(H - h - margin, top_y + (H - top_y - h) // 2))
        cands.extend([
            QPoint(W - w - margin, y_center),
            QPoint(W - w - margin, H - h - margin),
            QPoint(W - w - margin, top_y),
            QPoint(margin, H - h - margin),
            QPoint(margin, top_y),
            QPoint(max(margin, (W - w) // 2), max(top_y, (H - h) // 2)),
        ])
        def score(pt: QPoint) -> int:
            r = QRect(pt.x(), pt.y(), w, h)
            s = 0
            if not target.isEmpty():
                s += 9000 * self._overlap(r, target.adjusted(-6, -6, 6, 6))
            for cr in criticals:
                s += 30000 * self._overlap(r, cr.adjusted(-6, -6, 6, 6))
            if r.left() < margin or r.top() < top_y or r.right() > W - margin or r.bottom() > H - margin:
                s += 100000000
            # ZH: 同分时偏好右侧/顶部，尽量不遮左侧工作区；EN: tie-break toward the right/top to keep the left work area visible.
            s += max(0, W - (pt.x() + w)) * 2 + max(0, pt.y())
            return s
        best = min(cands, key=score)
        x = max(margin, min(W - w - margin, best.x()))
        y = max(top_y, min(H - h - margin, best.y()))
        return QPoint(x, y)

    def _layout_widgets(self) -> None:
        W, H = max(1, int(self.host.width())), max(1, int(self.host.height()))
        margin = CARD_MARGIN
        top_inset = self._top_inset()
        avail_h = max(120, H - top_inset - margin)
        try:
            self.spotlight.setGeometry(self.host.rect())
            self.spotlight.update()
        except Exception:
            pass
        criticals = self._critical_rects()
        if self.compact:
            bar = self.compact_bar
            bw = max(200, W - 12)
            bar.setFixedWidth(bw)
            try:
                bar.layout().activate()
                bar.adjustSize()
            except Exception:
                pass
            bh = min(max(40, bar.sizeHint().height()), max(60, H - 16))
            bx, by = 6, max(4, H - bh - 6)
            bar.setGeometry(bx, by, bw, bh)
            self.bar_rect = QRect(bx, by, bw, bh)
            self.card_rect = QRect()
            if self.spotlight.isVisible():
                self.spotlight.raise_()
            bar.raise_()
        else:
            card = self.card
            demo = self.session.mode == T.MODE_DEMO and not self.session.finished
            try:
                card.demo.setFixedHeight(FS.scaled_px(206, card.pct))
                card.demo.setVisible(bool(demo))
            except Exception:
                pass
            base_w = 430 if demo else 392
            cw = min(base_w, max(280, W - 2 * margin))
            card.setFixedWidth(cw)
            try:
                card.layout().activate()
                card.adjustSize()
            except Exception:
                pass
            ch = min(max(120, card.sizeHint().height()), avail_h)
            # ZH: 矮窗口/大字号时优先压缩演示画布，避免文字被裁切；仍放不下则隐藏画布。
            # EN: Compress the demo canvas first in short windows/large fonts; hide it if still too tall.
            if demo and card.sizeHint().height() > avail_h:
                overflow = card.sizeHint().height() - avail_h
                try:
                    demo_h = max(FS.scaled_px(120, card.pct), card.demo.height() - overflow - 6)
                    card.demo.setFixedHeight(demo_h)
                    card.layout().activate(); card.adjustSize()
                    if card.sizeHint().height() > avail_h:
                        card.demo.hide(); card.layout().activate(); card.adjustSize()
                    ch = min(max(120, card.sizeHint().height()), avail_h)
                except Exception:
                    pass
            if ch >= avail_h and W > 700 and cw < 560:
                cw = min(560, W - 2 * margin)
                card.setFixedWidth(cw)
                try:
                    card.layout().activate()
                    card.adjustSize()
                except Exception:
                    pass
                ch = min(max(120, card.sizeHint().height()), avail_h)
            target = QRect()
            if self.last_target is not None and self.last_target.available:
                target = QRect(self.last_target.rect)
            pt = self._choose_card_pos(cw, ch, target, criticals, demo, min_y=top_inset)
            card.setGeometry(pt.x(), pt.y(), cw, ch)
            self.card_rect = QRect(pt.x(), pt.y(), cw, ch)
            self.bar_rect = QRect()
            if self.spotlight.isVisible():
                self.spotlight.raise_()
            card.raise_()

    def _maybe_auto_advance(self, view: Mapping[str, Any]) -> None:
        if not self.auto_advance:
            return
        if self.session.mode != T.MODE_FOLLOW or self.session.read_only or self.session.finished:
            return
        if not bool(view.get("completion_met")):
            return
        key = (self.session.topic_id, self.session.index)
        if key in self._auto_advanced:
            return
        self._auto_advanced.add(key)
        QTimer.singleShot(0, self._deferred_auto_next)

    def _deferred_auto_next(self) -> None:
        if self.active and not self.session.finished and not self.session.is_last:
            self.next()

    def _tick(self) -> None:
        if not self.active:
            return
        try:
            if not self.host.isVisible():
                return
            now = time.monotonic()
            due = self._env_dirty or (now - self._last_env_time >= self.env_poll_ms / 1000.0)
            self.refresh(environment=due)
            if self.hooks is not None:
                self.hooks.reposition_hint()
        except Exception:
            import traceback as _tb
            self.last_error = _tb.format_exc()[-4000:]

    def _deferred_refresh(self) -> None:
        self._refresh_pending = False
        if self.active:
            self.refresh(environment=False, force=True)

    def _schedule_refresh(self) -> None:
        if self._refresh_pending:
            return
        self._refresh_pending = True
        QTimer.singleShot(0, self._deferred_refresh)

    # -- keyboard / event filter ---------------------------------------------
    def _install_app_filter(self) -> None:
        app = QApplication.instance()
        self._app = app
        if app is not None:
            try:
                app.installEventFilter(self)
            except Exception:
                pass

    def _remove_app_filter(self) -> None:
        if self._app is not None:
            try:
                self._app.removeEventFilter(self)
            except Exception:
                pass
        self._app = None

    @staticmethod
    def _editable_focus() -> bool:
        try:
            from PySide6.QtWidgets import (QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit)
            fw = QApplication.focusWidget()
            if fw is None:
                return False
            if isinstance(fw, QLineEdit):
                return True
            if isinstance(fw, (QPlainTextEdit, QTextEdit)):
                return not fw.isReadOnly()
            if isinstance(fw, QAbstractSpinBox):
                return True
            if isinstance(fw, QComboBox):
                return bool(fw.isEditable())
        except Exception:
            return False
        return False

    def eventFilter(self, obj: Any, ev: QEvent) -> bool:
        "ZH: 键盘：Esc 退出、左右键/Alt+左右切换步骤；编辑控件内不劫持方向键。几何/滚轮/显示事件触发重排。 EN: Keyboard: Esc exits, arrows/Alt+arrows change steps; never hijacks arrows while editing. Geometry/wheel/show events trigger relayout."
        try:
            et = ev.type()
            if self.active:
                if et == QEvent.Type.KeyPress:
                    return self._handle_key(ev)
                if et in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide,
                          QEvent.Type.LayoutRequest, QEvent.Type.WindowStateChange, QEvent.Type.FontChange,
                          QEvent.Type.PaletteChange, QEvent.Type.StyleChange, QEvent.Type.ParentChange,
                          QEvent.Type.Wheel, QEvent.Type.LanguageChange):
                    if id(obj) in self._watched:
                        self._schedule_refresh()
        except Exception:
            pass
        return False

    def _handle_key(self, ev: QKeyEvent) -> bool:
        try:
            if QApplication.activeModalWidget() is not None:
                return False
            if QApplication.activePopupWidget() is not None:
                return False
            if self.close_dialog is not None and self.close_dialog.isVisible():
                return False
            if self.entry_menu is not None and self.entry_menu.isVisible():
                return False
            key = ev.key()
            mods = ev.modifiers()
            if key == Qt.Key_Escape:
                self.request_close()
                return True
            if key in (Qt.Key_Left, Qt.Key_Right):
                alt = bool(mods & Qt.AltModifier)
                if self._editable_focus() and not alt:
                    return False
                if key == Qt.Key_Left:
                    self.prev()
                else:
                    self.next()
                return True
        except Exception:
            return False
        return False

    # -- close warning --------------------------------------------------------
    def request_close(self) -> str:
        "ZH: 关闭请求：若跟着操作且模拟会话仍在运行，仅显示提醒并等待明确选择（返回模拟板/退出不停止/取消）；绝不自动 STOP。 EN: Close request: if Follow and a simulated session is running, only warn and wait for an explicit choice (return/exit without stopping/cancel); never auto-STOP."
        if not self.active:
            return "inactive"
        self.refresh(environment=True, force=True)
        plan = T.close_plan(self.session.mode, self.last_environment)
        if plan.needs_warning:
            if self.close_dialog is not None and self.close_dialog.isVisible():
                return "warning"
            try:
                self.close_dialog = TutorialCloseDialog(self.host, self.last_environment, plan.running_sim_boards, self)
                self.close_dialog.returnRequested.connect(self._on_close_return)
                self.close_dialog.exitRequested.connect(self._on_close_exit)
                self.close_dialog.finished.connect(self._on_close_dialog_finished)
                self.close_dialog.open()
            except Exception as exc:
                self.last_error = "close-dialog: " + type(exc).__name__ + ": " + str(exc)
                return "warning"
            return "warning"
        self.force_close("user")
        return "closed"

    def _on_close_dialog_finished(self, *a: Any) -> None:
        dlg = self.close_dialog
        if dlg is not None:
            try:
                dlg.deleteLater()
            except Exception:
                pass
        self.close_dialog = None

    def _on_close_return(self, key: str) -> None:
        try:
            if callable(self.return_to_board_cb):
                self.return_to_board_cb(str(key))
            else:
                default_return_to_board(self.host, str(key))
        except Exception:
            pass
        self.returnToBoardRequested.emit(str(key))
        self.force_close("return-to-board")

    def _on_close_exit(self) -> None:
        self.force_close("exit-keep-running")

    def force_close(self, reason: str = "closed") -> None:
        "ZH: 收起教程（不停止采集/录制、不写记录、不发命令）；保留最小进度供继续。 EN: Hide the tutorial (never stops capture/recording, writes records or sends commands); minimal progress remains for Resume."
        try:
            if self.entry_menu is not None:
                try:
                    self.entry_menu.close()
                except Exception:
                    pass
                self.entry_menu = None
            if self.close_dialog is not None:
                try:
                    self.close_dialog.close()
                except Exception:
                    pass
                self.close_dialog = None
            self._remove_app_filter()
            self._timer.stop()
            for w in (self.spotlight, self.card, self.compact_bar):
                try:
                    w.hide()
                except Exception:
                    pass
            was_active = self.active
            self.active = False
            self._watched = set()
            self._locate_attempted = False
            if was_active:
                self.closed.emit(str(reason))
        except Exception:
            import traceback as _tb
            self.last_error = _tb.format_exc()[-4000:]

    # -- language / hooks -----------------------------------------------------
    def _retranslate_all(self) -> None:
        if self.hooks is not None:
            try:
                self.hooks.retranslate()
            except Exception:
                pass
        if self.entry_menu is not None and self.entry_menu.isVisible():
            try:
                self.entry_menu.close()
            except Exception:
                pass
        self.languageChanged.emit(_i18n.current_language())

    def palette_entries_for_host(self) -> list[tuple[str, Callable[[], Any]]]:
        return self.palette_entries()


# ---------------------------------------------------------------------------
# Entry hooks: welcome button, Help menu, Help page, palette, first-run hint | ZH: 入口挂钩
# ---------------------------------------------------------------------------
class TutorialEntryHooks(QObject):
    "ZH: 宿主入口挂钩：欢迎页常驻按钮、帮助菜单、帮助页按钮、命令面板条目、首次非阻塞提示；全部共享同一控制器。 EN: Host entry hooks: persistent welcome button, Help menu, Help page button, palette entries and first-run non-blocking hint; all share one controller."

    def __init__(self, host: QWidget, controller: TutorialController, *, with_welcome: bool = True,
                 with_help_menu: bool = True, with_help_page: bool = True, patch_palette: bool = True,
                 with_hint: bool = True):
        super().__init__(host)
        self.host = host
        self.controller = controller
        self._with_welcome = bool(with_welcome)
        self._with_help_menu = bool(with_help_menu)
        self._with_help_page = bool(with_help_page)
        self._patch_palette = bool(patch_palette)
        self._with_hint = bool(with_hint)
        self.welcome_button: QPushButton | None = None
        self.help_action: Any = None
        self.help_page_button: QPushButton | None = None
        self.hint: TutorialFirstRunHint | None = None
        self._installed = False
        self._orig_collect: Any = None
        self._palette_cls: Any = None
        self._hint_retry = 0
        self._host_filter = False

    def install(self) -> "TutorialEntryHooks":
        if self._installed:
            return self
        self._installed = True
        self.controller.hooks = self
        if self._with_welcome:
            self._install_welcome_button()
        if self._with_help_menu:
            self._install_help_menu()
        if self._with_help_page:
            self._install_help_page_button()
        if self._patch_palette:
            self._install_palette()
        if self._with_hint:
            self._install_hint()
        try:
            self.host.installEventFilter(self)
            self._host_filter = True
        except Exception:
            self._host_filter = False
        try:
            QTimer.singleShot(0, self.show_first_run_hint)
        except Exception:
            pass
        return self

    def _install_welcome_button(self) -> None:
        try:
            layout = getattr(self.host, "welcome_layout", None)
            buttons = list(getattr(self.host, "welcome_buttons", []) or [])
            target_layout = _find_layout_with_widget(layout, buttons[0]) if (layout is not None and buttons) else None
            btn = QPushButton(_tr("ui.tutorial.entry.welcome"))
            btn.setObjectName("tutorialWelcomeBtn")
            btn.setProperty("tutorialEntry", "welcome")
            btn.setToolTip(_tr("ui.tutorial.entry.welcome_tip"))
            btn.setAccessibleName(_tr("ui.tutorial.entry.welcome"))
            btn.setFocusPolicy(Qt.NoFocus)
            btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            btn.clicked.connect(lambda checked=False: self.controller.open_entry(anchor=self.welcome_button))
            if target_layout is not None and buttons:
                try:
                    idx = target_layout.indexOf(buttons[0])
                    target_layout.insertWidget(idx + 1, btn)
                except Exception:
                    target_layout.addWidget(btn)
            elif layout is not None:
                layout.insertWidget(0, btn)
            else:
                btn.setParent(self.host)
                btn.hide()
            self.welcome_button = btn
        except Exception:
            self.welcome_button = None

    def _help_menu(self) -> QMenu | None:
        try:
            menus = getattr(self.host, "menus", None)
            if isinstance(menus, Mapping):
                menu = menus.get("help")
                if isinstance(menu, QMenu):
                    return menu
            menu = getattr(self.host, "help_menu", None)
            return menu if isinstance(menu, QMenu) else None
        except Exception:
            return None

    def _install_help_menu(self) -> None:
        try:
            menu = self._help_menu()
            if menu is None:
                return
            from PySide6.QtGui import QAction
            act = QAction(_tr("ui.tutorial.entry.help_action"), self.host)
            act.setObjectName("tutorialHelpAction")
            act.setToolTip(_tr("ui.tutorial.entry.welcome_tip"))
            act.triggered.connect(lambda checked=False: self.controller.open_entry(anchor=None))
            acts = menu.actions()
            if acts:
                menu.insertAction(acts[0], act)
                menu.insertSeparator(acts[0])
            else:
                menu.addAction(act)
            self.help_action = act
        except Exception:
            self.help_action = None

    def _install_help_page_button(self) -> None:
        try:
            context_btn = getattr(self.host, "help_context_btn", None)
            parent = context_btn.parentWidget() if isinstance(context_btn, QWidget) else None
            page_layout = parent.layout() if parent is not None else None
            layout = _find_layout_with_widget(page_layout, context_btn) if (page_layout is not None and isinstance(context_btn, QWidget)) else None
            btn = QPushButton(_tr("ui.tutorial.entry.help_page"))
            btn.setObjectName("tutorialHelpButton")
            btn.setToolTip(_tr("ui.tutorial.entry.welcome_tip"))
            btn.setAccessibleName(_tr("ui.tutorial.entry.help_page"))
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(lambda checked=False: self.controller.open_entry(anchor=self.help_page_button))
            if layout is not None and isinstance(context_btn, QWidget):
                idx = layout.indexOf(context_btn)
                if isinstance(layout, QHBoxLayout) and idx >= 0:
                    layout.insertWidget(idx + 1, btn)
                else:
                    layout.addWidget(btn)
            else:
                btn.setParent(self.host)
                btn.hide()
            self.help_page_button = btn
        except Exception:
            self.help_page_button = None

    def _install_palette(self) -> None:
        "ZH: 运行时包装 CommandPalette._collect 以追加教程条目（不改 mainwindow.py）；lead 也可按 LEAD_INTEGRATION 显式接入。 EN: Wrap CommandPalette._collect at runtime to append tutorial entries without editing mainwindow.py; the lead may also wire it explicitly per LEAD_INTEGRATION."
        try:
            mod = sys.modules.get(type(self.host).__module__)
            cls = getattr(mod, "CommandPalette", None) if mod is not None else None
            if cls is None:
                return
            if not getattr(cls, "_tutorial_hooks_patched", False):
                orig = cls._collect
                def _collect_with_tutorial(win_self, _orig=orig):
                    cmds = list(_orig(win_self))
                    win = getattr(win_self, "win", None)
                    ctrl = getattr(win, "tutorial_controller", None) if win is not None else None
                    if ctrl is None:
                        ctrl = getattr(win_self, "tutorial_controller", None)
                    if isinstance(ctrl, TutorialController):
                        try:
                            cmds.extend(ctrl.palette_entries())
                        except Exception:
                            pass
                    return cmds
                cls._collect = _collect_with_tutorial
                cls._tutorial_hooks_patched = True
            self._palette_cls = cls
        except Exception:
            pass

    def _install_hint(self) -> None:
        try:
            hint = TutorialFirstRunHint(self.host)
            hint.startRequested.connect(self._on_hint_start)
            hint.skipRequested.connect(self._on_hint_skip)
            self.hint = hint
            self.controller.opened.connect(self._on_controller_opened)
            self.controller.languageChanged.connect(lambda *_: self.reposition_hint())
        except Exception:
            self.hint = None

    def _welcome_page(self) -> bool:
        try:
            if not hasattr(self.host, "page"):
                return True
            page = getattr(self.host, "page", None)
            if page is None:
                return True
            return page == page_index(self.host, "welcome")
        except Exception:
            return True

    def show_first_run_hint(self) -> bool:
        "ZH: 首次进入显示一次非阻塞提示；若启动/更新/草稿/连接对话框正开着则稍后再试，绝不抢焦点或阻塞。 EN: Show the non-blocking first-run hint once; if startup/update/draft/connect dialogs are open retry later, never steal focus or block."
        if self.hint is None or self.controller.storage.first_run_done():
            return False
        if self.controller.active:
            return False
        try:
            if not self.host.isVisible():
                return False
            if QApplication.activeModalWidget() is not None:
                if self._hint_retry < 10:
                    self._hint_retry += 1
                    QTimer.singleShot(900, self.show_first_run_hint)
                return False
            self.hint.prepare(self._welcome_page())
            self.hint.show_without_activating()
            self.reposition_hint()
            return True
        except Exception:
            return False

    def reposition_hint(self) -> None:
        hint = self.hint
        if hint is None:
            return
        try:
            if not hint.isVisible():
                return
            W, H = max(1, int(self.host.width())), max(1, int(self.host.height()))
            hint.setMaximumWidth(max(240, W - 20))
            hint.adjustSize()
            w = min(max(260, hint.sizeHint().width()), max(240, W - 20))
            hint.setFixedWidth(w)
            try:
                hint.layout().activate()
                hint.adjustSize()
            except Exception:
                pass
            h = max(36, hint.sizeHint().height())
            bottom = 30 if getattr(self.host, "statusbar", None) is not None else 10
            x = max(8, (W - w) // 2)
            y = max(8, H - h - bottom)
            hint.setGeometry(x, y, w, h)
            hint.raise_()
        except Exception:
            pass

    def _on_hint_start(self) -> None:
        try:
            if self.hint is not None:
                self.hint.hide()
            self.controller.storage.dismiss_first_run()
            if self._welcome_page():
                self.controller.start(T.QUICK_START_ID, from_start=False, mode=T.MODE_DEMO)
            else:
                self.controller.open_entry(anchor=self.hint)
        except Exception:
            pass

    def _on_hint_skip(self) -> None:
        try:
            self.controller.storage.dismiss_first_run()
            if self.hint is not None:
                self.hint.hide()
            self.controller.firstRunSkipped.emit()
        except Exception:
            pass

    def _on_controller_opened(self, *a: Any) -> None:
        try:
            if self.hint is not None and self.hint.isVisible():
                self.hint.hide()
            self.controller.storage.dismiss_first_run()
        except Exception:
            pass

    def on_tutorial_opened(self) -> None:
        self._on_controller_opened()

    def retranslate(self) -> None:
        try:
            if self.welcome_button is not None:
                self.welcome_button.setText(_tr("ui.tutorial.entry.welcome"))
                self.welcome_button.setToolTip(_tr("ui.tutorial.entry.welcome_tip"))
                self.welcome_button.setAccessibleName(_tr("ui.tutorial.entry.welcome"))
            if self.help_action is not None:
                self.help_action.setText(_tr("ui.tutorial.entry.help_action"))
                self.help_action.setToolTip(_tr("ui.tutorial.entry.welcome_tip"))
            if self.help_page_button is not None:
                self.help_page_button.setText(_tr("ui.tutorial.entry.help_page"))
                self.help_page_button.setToolTip(_tr("ui.tutorial.entry.welcome_tip"))
            if self.hint is not None and self.hint.isVisible():
                self.hint.prepare(self._welcome_page())
                self.reposition_hint()
        except Exception:
            pass

    def apply_style(self) -> None:
        try:
            if self.hint is not None:
                if self.hint.isVisible():
                    self.hint.prepare(self._welcome_page())
                else:
                    self.hint.apply_style()
                self.reposition_hint()
        except Exception:
            pass

    def eventFilter(self, obj: Any, ev: QEvent) -> bool:
        try:
            if obj is self.host and ev.type() in (QEvent.Type.Show, QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.WindowStateChange):
                if ev.type() == QEvent.Type.Show:
                    QTimer.singleShot(0, self.show_first_run_hint)
                self.reposition_hint()
        except Exception:
            pass
        return False

    def uninstall(self) -> None:
        try:
            if self.welcome_button is not None:
                self.welcome_button.setParent(None)
                self.welcome_button.deleteLater()
            if self.help_action is not None:
                menu = self._help_menu()
                if menu is not None:
                    menu.removeAction(self.help_action)
                self.help_action.deleteLater()
            if self.help_page_button is not None:
                self.help_page_button.setParent(None)
                self.help_page_button.deleteLater()
            if self.hint is not None:
                self.hint.hide()
                self.hint.deleteLater()
            if self._host_filter:
                try:
                    self.host.removeEventFilter(self)
                except Exception:
                    pass
            self._installed = False
            self.welcome_button = None
            self.help_action = None
            self.help_page_button = None
            self.hint = None
            if self.controller.hooks is self:
                self.controller.hooks = None
        except Exception:
            pass


def create_tutorial(host: QWidget, **kwargs: Any) -> TutorialController:
    "ZH: 仅创建控制器与浮层（不挂入口）；适合自定义宿主或测试。 EN: Create controller and overlay only (no entry hooks); for custom hosts/tests."
    return TutorialController(host, **kwargs)


def install_entry_hooks(host: QWidget, controller: TutorialController | None = None, *,
                        with_welcome: bool = True, with_help_menu: bool = True, with_help_page: bool = True,
                        patch_palette: bool = True, with_hint: bool = True, **kwargs: Any) -> TutorialEntryHooks:
    "ZH: 挂载宿主入口（欢迎页/帮助菜单/帮助页/命令面板/首次提示）并保存到 host.tutorial_controller / host.tutorial_hooks；幂等。可逐项关闭以便 lead 用原生控件替代注入。 EN: Install host entries (welcome/Help/Help page/palette/first-run hint) and store on host.tutorial_controller / host.tutorial_hooks; idempotent. Each entry can be disabled when the lead prefers native widgets over injection."
    existing = getattr(host, "tutorial_controller", None)
    if controller is None and isinstance(existing, TutorialController):
        controller = existing
    if controller is None:
        controller = TutorialController(host, **kwargs)
    hooks = getattr(host, "tutorial_hooks", None)
    if not isinstance(hooks, TutorialEntryHooks) or hooks.controller is not controller:
        hooks = TutorialEntryHooks(host, controller, with_welcome=with_welcome, with_help_menu=with_help_menu,
                                   with_help_page=with_help_page, patch_palette=patch_palette,
                                   with_hint=with_hint).install()
    try:
        host.tutorial_controller = controller
        host.tutorial_hooks = hooks
        host.tutorial_host = hooks
    except Exception:
        pass
    return hooks


install_tutorial_host = install_entry_hooks


def uninstall_entry_hooks(host: QWidget) -> None:
    hooks = getattr(host, "tutorial_hooks", None)
    if isinstance(hooks, TutorialEntryHooks):
        try:
            hooks.controller.force_close("uninstall")
        except Exception:
            pass
        hooks.uninstall()
    for name in ("tutorial_hooks", "tutorial_host", "tutorial_controller"):
        try:
            if hasattr(host, name):
                delattr(host, name)
        except Exception:
            pass


def open_tutorial(host: QWidget, topic_id: str = T.QUICK_START_ID, *, from_start: bool = False,
                  mode: str | None = None, **kwargs: Any) -> TutorialController:
    "ZH: 便捷入口：确保已挂载，然后直接开始/恢复指定专题。 EN: Convenience entry: ensure hooks are installed, then start/resume the chosen topic."
    hooks = install_entry_hooks(host, **kwargs)
    hooks.controller.start(topic_id, from_start=from_start, mode=mode)
    return hooks.controller


__all__ = [
    "TargetSelector", "TARGET_SELECTORS", "SELECTORS", "TargetState", "TutorialSpotlight",
    "TutorialDemoStage", "TutorialCard", "TutorialCompactBar", "TutorialCloseDialog",
    "TutorialFirstRunHint", "TutorialController", "TutorialEntryHooks", "create_tutorial",
    "install_entry_hooks", "install_tutorial_host", "uninstall_entry_hooks", "open_tutorial",
    "host_colors", "host_font_scale", "page_index", "resolve_widget", "inspect_target", "inspect_widget",
    "resolve_step_target", "locate_target", "probe_environment", "default_completion_probe",
    "default_return_to_board", "build_panel_qss", "DEMO_KINDS",
]



