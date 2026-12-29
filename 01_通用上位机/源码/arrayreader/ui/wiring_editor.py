"""ZH: 端口接线映射编辑器（10 + 13 小阵列适配）：可嵌入面板/对话框 + 可替换宿主。
    - WiringTarget / WiringEditorHost / SimpleWiringHost：宿主抽象（板卡、当前目标、预览帧、应用回调、预设库、
      可选按压核对数据源、10B 划线识别入口）；编辑器绝不自动 START/STOP、不写记录、不碰硬件。
    - SensorGridPreview：传感器/板端只读网格预览（高亮整行/整列、点击反查两根线、悬浮显示原始与映射后坐标）。
    - WiringPasteDialog / ElectricalTemplateDialog / WiringApplyConfirmDialog / PressCheckDialog /
      WiringPresetManagerDialog：整排粘贴预览、电气脚起始与反序、提交前差异/错误确认、按压核对与逐线清单、
      预设管理（保存/复制/重命名/删除/导入导出/已应用状态）。
    - WiringEditorPanel / WiringEditorDialog：左侧连接器与引脚表 + 右侧网格；窄窗“接线表 / 预览”两页；
      底部取消/另存为预设/应用到本板始终可见；草稿只是草稿，切换目标不会自动应用。

EN: Port wiring mapping editor (10 + 13 small-array support): embeddable panel/dialog + replaceable host.
    - WiringTarget / WiringEditorHost / SimpleWiringHost: host abstraction (boards, current target,
      preview frame, apply callback, preset store, optional press-check provider, 10B swipe entry);
      the editor never auto START/STOPs, writes records, or touches hardware.
    - SensorGridPreview: sensor/board read-only grid preview (row/column highlight, click reverse-lookup
      of two wires, hover original -> mapped coordinates).
    - WiringPasteDialog / ElectricalTemplateDialog / WiringApplyConfirmDialog / PressCheckDialog /
      WiringPresetManagerDialog: paste preview, electrical pin start/reverse, pre-commit diff/errors
      confirmation, press check + per-wire checklist, preset manager (save/copy/rename/delete/import/
      export/applied state).
    - WiringEditorPanel / WiringEditorDialog: left connector/pin table + right grid; narrow "Wires /
      Preview" tabs; bottom Cancel / Save as preset / Apply always visible; draft only, switching target
      never auto-applies.
"""
from __future__ import annotations

import copy
import math
import re
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import numpy as np

from PySide6.QtCore import QEvent, QItemSelectionModel, QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeySequence, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog,
    QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox,
    QSplitter, QTabWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from ..i18n import tr as _tr
from .. import r16
from .. import wiring_map as WM
from ..wiring_map import (
    UNDETERMINED, LINE_MAPPED, LINE_UNUSED, LINE_UNDETERMINED, WiringError, LintReport,
    WiringMap, MappingDraft, WiringPreset, WiringPresetStore,
)

# ---------------------------------------------------------------------------
# Default palette (used when standalone / tests; embedded app stylesheet overrides) | ZH: 默认调色板
# ---------------------------------------------------------------------------
DEFAULT_COLORS = {
    "bg": "#F3F3F3", "panel": "#FFFFFF", "border": "#CFCFCF", "text": "#232323",
    "weak": "#535B66", "accent": "#0067B5", "onAccent": "#FFFFFF", "selected": "#CFE8FF",
    "ok": "#176B43", "warn": "#894B00", "error": "#B42318", "status": "#0067AC",
    "nav": "#E8E8E8", "top": "#F8F8F8",
}


def _rgb(value: str) -> tuple:
    s = str(value or "").strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    try:
        return int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except Exception:
        return 128, 128, 128


def _hex(rgb: tuple) -> str:
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(v)))) for v in rgb)


def _mix(a: str, b: str, t: float) -> str:
    ra, rb = _rgb(a), _rgb(b)
    t = max(0.0, min(1.0, float(t)))
    return _hex(tuple(ra[i] + (rb[i] - ra[i]) * t for i in range(3)))


def _luminance(value: str) -> float:
    r, g, b = _rgb(value)
    def lin(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def _readable_on(bg: str, colors: Mapping) -> str:
    cands = [colors.get("text", "#232323"), colors.get("onAccent", "#FFFFFF")]
    bg_l = _luminance(bg)
    def ratio(c):
        l1, l2 = max(_luminance(c), bg_l), min(_luminance(c), bg_l)
        return (l1 + 0.05) / (l2 + 0.05)
    return max(cands, key=ratio)


def _pump(ms: int = 40):
    app = QApplication.instance()
    if app is None:
        return
    end = time.perf_counter() + ms / 1000.0
    while time.perf_counter() < end:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


# ---------------------------------------------------------------------------
# Host abstraction | ZH: 宿主抽象
# ---------------------------------------------------------------------------
@dataclass
class WiringTarget:
    "ZH: 编辑器的目标板卡描述（由 MainWindow/Engine 适配器提供）。 EN: Target board description for the editor (provided by the MainWindow/Engine adapter)."
    key: str = ""
    label: str = "L1"
    board_id: str = WM.BOARD_L1
    model: int | None = 1
    rows: int = 12
    cols: int = 12
    revision: str | None = None
    interfaces: tuple = ()
    profile_id: str | None = None
    profile_rev: int | None = None
    map_id: int | None = 1
    sensor_rows: int | None = None
    sensor_cols: int | None = None
    sensor_short_id: str = ""
    source: str = "real"
    uid_hex: str = ""
    session_key: str = ""
    session_active: bool = False
    recording: bool = False
    locked_reason: str = ""
    applied: WiringMap | None = None
    applied_preset_id: str = ""
    applied_preset_version: int = 0
    recommendation: dict = field(default_factory=dict)

    def facts(self) -> WM.BoardFacts:
        "ZH: 目标板卡事实（按板型/尺寸核对，P/脚位未声明保持未知）。 EN: Target board facts (resolved by board id/size; undeclared P/pins stay unknown)."
        return WM.board_facts_for_target({
            "board_id": self.board_id, "model": self.model, "rows": self.rows, "cols": self.cols,
            "interfaces": list(self.interfaces) if self.interfaces else None,
            "profile_id": self.profile_id, "profile_rev": self.profile_rev, "map_id": self.map_id,
            "revision": self.revision,
        })

    def display_name(self) -> str:
        fid = self.facts()
        return f"{self.label} · {fid.rows}×{fid.cols}" if self.label else f"{fid.label} · {fid.rows}×{fid.cols}"

    def compat_dict(self) -> dict:
        return {"board_id": self.board_id, "model": self.model, "rows": self.rows, "cols": self.cols,
                "revision": self.revision, "interfaces": list(self.interfaces) if self.interfaces else None,
                "profile_id": self.profile_id, "profile_rev": self.profile_rev, "map_id": self.map_id,
                "sensor_rows": self.sensor_rows, "sensor_cols": self.sensor_cols,
                "source": self.source, "uid_hex": self.uid_hex}


@dataclass
class PreviewFrame:
    "ZH: 预览原始帧（板端原始尺寸）：source ∈ synthetic|frozen|live；synthetic 为非对称合成标记。 EN: Preview raw frame (board raw size): source in synthetic|frozen|live; synthetic = asymmetric markers."
    codes: Any
    source: str = "synthetic"
    label: str = ""
    captured_utc: str = ""

    @property
    def synthetic(self) -> bool:
        return self.source == "synthetic"


def synthetic_marker_frame(rows: int, cols: int) -> np.ndarray:
    "ZH: 非对称合成标记帧（非实测）：code = 100*(r+1)+(c+1)，每格唯一可辨。 EN: Asymmetric synthetic marker frame (not measured): code = 100*(r+1)+(c+1), unique per cell."
    r = np.arange(1, int(rows) + 1, dtype=np.int32)[:, None]
    c = np.arange(1, int(cols) + 1, dtype=np.int32)[None, :]
    return (100 * r + c).astype(np.int32)


class WiringEditorHost:
    """ZH: 编辑器与主窗口之间的显式宿主接口（默认实现见 SimpleWiringHost；MainWindow 适配器见
    LEAD_INTEGRATION.md）。编辑器只读宿主数据；仅在用户确认“应用到本板”后调用 apply_mapping。
    EN: Explicit host interface between editor and main window (see SimpleWiringHost and
    LEAD_INTEGRATION.md for the MainWindow adapter). The editor only reads host data and calls
    apply_mapping after the user confirms Apply to this board."""

    def __init__(self, store: WiringPresetStore | None = None):
        self._store = store

    # -- boards / target ------------------------------------------------------
    def boards(self) -> list:
        return []

    def current_target_key(self) -> str | None:
        return None

    def template_boards(self) -> list:
        "ZH: 无板时可用于编辑模板的板卡事实列表（默认 L1/SIM32）。 EN: Board facts usable for template editing when no board is connected (default L1/SIM32)."
        return [WM.L1_FACTS, WM.SIM32_FACTS]

    def preset_store(self) -> WiringPresetStore:
        if self._store is None:
            self._store = WiringPresetStore()
        return self._store

    # -- data providers -------------------------------------------------------
    def preview_frame(self, target: WiringTarget | None) -> PreviewFrame | None:
        "ZH: 可选：返回已冻结帧/当前原始帧的只读副本（板端原始尺寸）；None 则编辑器用非对称合成标记。 EN: Optional: return a frozen/current raw frame (board raw size, read-only copy); None -> editor uses asymmetric synthetic markers."
        return None

    def applied_map(self, target: WiringTarget | None) -> WiringMap | None:
        return target.applied if target is not None else None

    def press_check_provider(self, target: WiringTarget | None):
        "ZH: 可选：返回只读原始帧提供函数 () -> ndarray(BR,BC) 或 None；编辑器绝不借此启动/停止采集。 EN: Optional: return a read-only raw frame provider () -> ndarray(BR,BC) or None; the editor never starts/stops capture through it."
        return None

    def gesture_available(self) -> bool:
        return callable(getattr(self, "open_gesture_wizard", None))

    def open_gesture_wizard(self, editor, target: WiringTarget | None):
        "ZH: 可选 10B 入口：由 lead 接入划线向导弹窗；向导候选需调用 editor.load_gesture_candidate() 或宿主自己的确认流程。 EN: Optional 10B entry: lead wires the swipe wizard; the wizard candidate must call editor.load_gesture_candidate() or its own confirmation flow."
        return None

    # -- apply ----------------------------------------------------------------
    def apply_mapping(self, target: WiringTarget, mapping: WiringMap, snapshot: dict) -> tuple:
        """ZH: 原子应用映射到目标板；返回 (ok, message)。要求：校验目标仍为同一会话/连接代次；运行中只登记
        下一次手动开始生效，绝不隐式 STOP；录制/回放/忙时拒绝；不修改旧帧与其它板；不改写记录。
        EN: Atomically apply to the target; returns (ok, message). Must verify target session/generation;
        while capturing only register for the next manual start and never implicitly STOP; reject while
        recording/replay/busy; never alter old frames or other boards; never rewrite records."""
        return False, _tr("ui.wiring.host.not_configured")

    def notify(self, level: str, text: str):
        return None

    def sensor_recommendation(self, target: WiringTarget | None) -> dict:
        "ZH: 可选：当前目标关联的传感器样片（用于预设的独立推荐搭配，绝不与曲线混存）。 EN: Optional: sensor sample paired with the target (separate recommendation; never mixed with curves)."
        return target.recommendation if target is not None else {}


class SimpleWiringHost(WiringEditorHost):
    "ZH: 独立/测试用宿主：内存保存已应用映射；可注入预览帧、按压帧序列、应用回调与 10B 钩子。 EN: Standalone/test host: in-memory applied mappings; injectable preview frames, press frames, apply callback and 10B hook."

    def __init__(self, boards: Sequence[WiringTarget] | None = None, *, store: WiringPresetStore | None = None,
                 current_key: str | None = None, preview_provider: Callable | None = None,
                 apply_callback: Callable | None = None, press_provider: Callable | None = None,
                 gesture_hook: Callable | None = None, template_boards: Sequence[WM.BoardFacts] | None = None):
        super().__init__(store=store)
        self._boards = list(boards or [])
        self._current_key = current_key if current_key is not None else (self._boards[0].key if self._boards else None)
        self._preview_provider = preview_provider
        self._apply_callback = apply_callback
        self._press_provider = press_provider
        self._gesture_hook = gesture_hook
        self._template_boards = list(template_boards) if template_boards is not None else None
        self.applied_calls: list = []
        self.applied: dict = {}
        for b in self._boards:
            if b.applied is not None:
                self.applied[b.key] = b.applied

    def boards(self) -> list:
        return list(self._boards)

    def current_target_key(self) -> str | None:
        return self._current_key

    def set_current_target(self, key: str | None):
        self._current_key = key

    def template_boards(self) -> list:
        return list(self._template_boards) if self._template_boards is not None else [WM.L1_FACTS, WM.SIM32_FACTS]

    def preview_frame(self, target):
        if callable(self._preview_provider):
            try:
                res = self._preview_provider(target)
                if isinstance(res, PreviewFrame):
                    return res
                if res is not None:
                    return PreviewFrame(codes=res, source="frozen", label=_tr("ui.wiring.preview.frozen"))
            except Exception:
                return None
        return None

    def applied_map(self, target):
        if target is None:
            return None
        return self.applied.get(target.key, target.applied)

    def press_check_provider(self, target):
        return self._press_provider

    def gesture_available(self) -> bool:
        return callable(self._gesture_hook)

    def open_gesture_wizard(self, editor, target):
        if callable(self._gesture_hook):
            return self._gesture_hook(editor, target)
        return None

    def apply_mapping(self, target, mapping, snapshot):
        if target is None:
            return False, _tr("ui.wiring.host.no_target")
        if target.locked_reason:
            return False, target.locked_reason
        if target.recording:
            return False, _tr("ui.wiring.host.recording_locked")
        self.applied[target.key] = mapping
        target.applied = mapping
        self.applied_calls.append({"key": target.key, "mapping": mapping.snapshot(), "snapshot": snapshot})
        if callable(self._apply_callback):
            try:
                res = self._apply_callback(target, mapping, snapshot)
                if isinstance(res, tuple):
                    return bool(res[0]), str(res[1] if len(res) > 1 else "")
            except Exception as exc:
                return False, str(exc)
        return True, _tr("ui.wiring.host.applied_ok", target=target.display_name())

    def notify(self, level, text):
        return None



# ---------------------------------------------------------------------------
# Flow layout for wrapping quick action buttons | ZH: 自动换行的快捷操作布局
# ---------------------------------------------------------------------------
from PySide6.QtWidgets import QLayout, QStyle  # noqa: E402


class FlowLayout(QLayout):
    "ZH: 按可用宽度自动换行的按钮布局（窄窗/大字号下快捷操作不溢出）。 EN: Wrapping button layout (quick actions never overflow in narrow windows/large fonts)."

    def __init__(self, parent=None, margin: int = 0, spacing: int = 6):
        super().__init__(parent)
        self._items: list = []
        self._spacing = int(spacing)
        self.setContentsMargins(margin, margin, margin, margin)

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):
        return Qt.Orientations(Qt.Orientation(0))

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._do_layout(QRectF(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._do_layout(QRectF(rect), False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect, test_only):
        m = self.contentsMargins()
        x = rect.x() + m.left()
        y = rect.y() + m.top()
        line_h = 0
        right = rect.right() - m.right()
        for item in self._items:
            w = item.sizeHint()
            if x + w.width() > right and line_h > 0:
                x = rect.x() + m.left()
                y += line_h + self._spacing
                line_h = 0
            if not test_only:
                item.setGeometry(QRectF(x, y, w.width(), w.height()).toRect())
            x += w.width() + self._spacing
            line_h = max(line_h, w.height())
        return int(y + line_h + m.bottom() - rect.y())


# ---------------------------------------------------------------------------
# Sensor / board grid preview | ZH: 传感器/板端网格预览
# ---------------------------------------------------------------------------
class SensorGridPreview(QWidget):
    """ZH: 网格预览：显示传感器坐标（含姿态）或板端原始只读诊断；高亮选中板端线对应的整行/整列；
    点击反查两根线；悬浮显示原始与映射后坐标。仅绘制，不读设备、不改数据。
    EN: Grid preview: shows sensor coordinates (with pose) or read-only board raw diagnostics;
    highlights the full row/column for a selected board line; clicking reverse-looks-up two wires;
    hovering shows original and mapped coordinates. Painting only: no device reads, no mutation."""
    cellClicked = Signal(int, int)
    cellHovered = Signal(int, int)
    hoverLeft = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("wiringGrid")
        self.setMouseTracking(True)
        self.setMinimumSize(250, 250)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.StrongFocus)
        self._matrix = None
        self._mapping: WiringMap | None = None
        self._mode = "sensor"
        self._synthetic = False
        self._colors = dict(DEFAULT_COLORS)
        self._highlight_lines: list = []
        self._hover = None
        self._cells: list = []
        self._rows = 0
        self._cols = 0
        self._cell_rects: dict = {}
        self._origin = (0.0, 0.0)
        self._cell_size = 0.0
        self._font_scale = 100
        self._empty_text = _tr("ui.wiring.preview.empty")

    # -- data ----------------------------------------------------------------
    def set_colors(self, colors: Mapping | None):
        self._colors = dict(DEFAULT_COLORS)
        if colors:
            for k in DEFAULT_COLORS:
                if k in colors:
                    self._colors[k] = colors[k]
        self.update()

    def set_font_scale(self, percent: int):
        self._font_scale = int(percent or 100)
        self.update()

    def set_data(self, matrix, mapping: WiringMap, mode: str = "sensor", *, synthetic: bool = False,
                 highlight_lines: Sequence | None = None):
        "ZH: 设置显示矩阵：sensor 模式为已含姿态的显示矩阵 (DR,DC)；board 模式为原始板端矩阵 (BR,BC)。 EN: Set displayed matrix: sensor mode is the posed display matrix (DR,DC); board mode is raw board matrix (BR,BC)."
        m = mapping
        self._mapping = m
        self._mode = "board" if str(mode) == "board" else "sensor"
        self._synthetic = bool(synthetic)
        arr = np.asarray(matrix)
        self._matrix = arr
        self._rows, self._cols = int(arr.shape[0]), int(arr.shape[1]) if arr.ndim >= 2 else 0
        if highlight_lines is not None:
            self._highlight_lines = [(str(g), int(i)) for g, i in highlight_lines]
        cells = []
        if self._mode == "sensor" and m is not None:
            for dr in range(self._rows):
                for dc in range(self._cols):
                    sensor = m.display_to_sensor(dr, dc)
                    board = None if sensor is None else m.sensor_to_board(sensor[0], sensor[1])
                    code = arr[dr, dc] if arr.ndim == 2 else None
                    used = board is not None
                    if used and self._synthetic:
                        text = f"{int(board[0]) + 1}·{int(board[1]) + 1}"
                    elif used:
                        text = _cell_value_text(code)
                    else:
                        text = "—"
                    cells.append({"dr": dr, "dc": dc, "br": None if board is None else int(board[0]),
                                  "bc": None if board is None else int(board[1]),
                                  "sr": None if sensor is None else int(sensor[0]),
                                  "sc": None if sensor is None else int(sensor[1]),
                                  "used": used, "code": code, "text": text})
        elif self._mode == "board" and m is not None:
            for i in range(self._rows):
                for j in range(self._cols):
                    board = m.board_to_sensor(i, j)
                    used = board is not None
                    code = arr[i, j] if arr.ndim == 2 else None
                    if used and self._synthetic:
                        text = f"{int(board[0]) + 1}·{int(board[1]) + 1}"
                    elif used:
                        text = _cell_value_text(code)
                    else:
                        text = "—"
                    cells.append({"dr": i, "dc": j, "br": i, "bc": j,
                                  "sr": None if board is None else int(board[0]),
                                  "sc": None if board is None else int(board[1]),
                                  "used": used, "code": code, "text": text})
        self._cells = cells
        self._compute_value_range()
        self._layout_cells()
        self.update()

    def _compute_value_range(self):
        self._vmin = None
        self._vmax = None
        if self._synthetic or self._matrix is None:
            return
        vals = []
        for cell in self._cells:
            if not cell["used"]:
                continue
            try:
                c = int(cell["code"])
            except Exception:
                continue
            if 0 <= c <= r16.MAX_CODE:
                try:
                    o = r16.decode_ohms(c)
                    if math.isfinite(o):
                        vals.append(o)
                except Exception:
                    pass
        if vals:
            self._vmin, self._vmax = min(vals), max(vals)

    def set_highlight_lines(self, lines: Sequence | None):
        self._highlight_lines = [(str(g), int(i)) for g, i in (lines or [])]
        self.update()

    def highlight_lines(self) -> list:
        return list(self._highlight_lines)

    def _cell_highlighted(self, cell: dict) -> bool:
        if not self._highlight_lines:
            return False
        br, bc = cell.get("br"), cell.get("bc")
        for g, idx in self._highlight_lines:
            if g == "row" and br is not None and int(br) == idx:
                return True
            if g == "col" and bc is not None and int(bc) == idx:
                return True
        return False

    def highlighted_cells(self) -> list:
        "ZH: 当前高亮的显示格 (dr, dc) 列表（供测试/无障碍状态断言）。 EN: Currently highlighted display cells (dr, dc) for tests/accessibility assertions."
        return [(c["dr"], c["dc"]) for c in self._cells if self._cell_highlighted(c)]

    def cell_meta(self, dr: int, dc: int) -> dict | None:
        for c in self._cells:
            if c["dr"] == dr and c["dc"] == dc:
                return c
        return None

    # -- geometry ------------------------------------------------------------
    def _margins(self) -> tuple:
        fs = max(7.0, 10.0 * self._font_scale / 100.0)
        return (fs * 2.1, fs * 1.9, 4.0, 4.0)

    def _layout_cells(self):
        left, top, right, bottom = self._margins()
        w = max(1.0, self.width() - left - right)
        h = max(1.0, self.height() - top - bottom)
        rows = max(1, self._rows)
        cols = max(1, self._cols)
        cell = max(4.0, min(w / cols, h / rows))
        gw, gh = cell * cols, cell * rows
        ox = left + (w - gw) / 2.0
        oy = top + (h - gh) / 2.0
        self._origin = (ox, oy)
        self._cell_size = cell
        rects = {}
        for c in self._cells:
            rects[(c["dr"], c["dc"])] = QRectF(ox + c["dc"] * cell, oy + c["dr"] * cell, cell, cell)
        self._cell_rects = rects

    def cell_rect(self, dr: int, dc: int) -> QRectF:
        if not self._cell_rects:
            self._layout_cells()
        return self._cell_rects.get((int(dr), int(dc)), QRectF())

    def cell_center(self, dr: int, dc: int):
        r = self.cell_rect(dr, dc)
        return r.center().toPoint()

    def cell_at(self, pos) -> tuple | None:
        x, y = float(pos.x()), float(pos.y())
        if self._cell_size <= 0:
            self._layout_cells()
        ox, oy = self._origin
        if x < ox or y < oy:
            return None
        dc = int((x - ox) // self._cell_size)
        dr = int((y - oy) // self._cell_size)
        if 0 <= dr < self._rows and 0 <= dc < self._cols:
            return (dr, dc)
        return None

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_cells()

    def sizeHint(self):
        return QSize(440, 420)

    # -- painting ------------------------------------------------------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        c = self._colors
        p.fillRect(self.rect(), QColor(c["panel"]))
        self._layout_cells()
        if self._mapping is None or not self._cells:
            p.setPen(QPen(QColor(c["weak"])))
            f = QFont(self.font())
            f.setPixelSize(max(10, int(12 * self._font_scale / 100.0)))
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self._empty_text)
            p.end()
            return
        cell = self._cell_size
        fs = max(6.0, min(15.0, cell * 0.29))
        f = QFont(self.font())
        f.setPixelSize(max(6, int(round(fs))))
        p.setFont(f)
        fm = QFontMetrics(f)
        left, top, right, bottom = self._margins()
        # Axis labels | ZH: 行列标签与左上角标记
        ax_f = QFont(f)
        ax_f.setPixelSize(max(6, int(round(max(7.0, min(11.0, cell * 0.26))))))
        p.setFont(ax_f)
        afm = QFontMetrics(ax_f)
        ox, oy = self._origin
        gw, gh = cell * self._cols, cell * self._rows
        # top-left marker (triangle) | ZH: 左上角标记
        tri = QPolygonF([QPointF(ox, oy), QPointF(ox - 8, oy), QPointF(ox, oy - 8)])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(c["accent"]))
        p.drawPolygon(tri)
        # column labels C1.. | ZH: 列标签
        p.setPen(QPen(QColor(c["weak"])))
        for dc in range(self._cols):
            x = ox + dc * cell
            p.drawText(QRectF(x, oy - afm.height() - 2, cell, afm.height()), Qt.AlignCenter, f"C{dc + 1}")
        for dr in range(self._rows):
            y = oy + dr * cell
            p.drawText(QRectF(0, y, ox - 4, cell), Qt.AlignRight | Qt.AlignVCenter, f"R{dr + 1}")
        # cells | ZH: 单元格
        for meta in self._cells:
            rect = self._cell_rects.get((meta["dr"], meta["dc"]))
            if rect is None:
                continue
            rect = rect.adjusted(0.6, 0.6, -0.6, -0.6)
            used = bool(meta["used"])
            highlighted = self._cell_highlighted(meta)
            hovered = self._hover == (meta["dr"], meta["dc"])
            fill = c["panel"]
            if not used:
                fill = _mix(c["panel"], c["bg"], 0.75)
            elif not self._synthetic and self._mode == "sensor" and self._vmin is not None and self._vmax is not None and self._vmax > self._vmin:
                try:
                    code = int(meta["code"])
                    ohm = r16.decode_ohms(code) if 0 <= code <= r16.MAX_CODE else math.nan
                except Exception:
                    ohm = math.nan
                if math.isfinite(ohm):
                    t = (ohm - self._vmin) / (self._vmax - self._vmin)
                    fill = _mix(c["panel"], c["accent"], 0.08 + 0.42 * max(0.0, min(1.0, t)))
                else:
                    fill = _mix(c["panel"], c["error"], 0.22)
            elif not used:
                fill = _mix(c["panel"], c["bg"], 0.75)
            if highlighted:
                fill = _mix(fill, c["accent"], 0.42)
            if highlighted:
                fill = _mix(fill, c["accent"], 0.42)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(fill))
            p.drawRoundedRect(rect, 2.5, 2.5)
            border = c["border"]
            width = 0.8
            if highlighted:
                border = c["accent"]
                width = 2.0
            if hovered:
                border = c["accent"]
                width = max(width, 1.8)
            p.setPen(QPen(QColor(border), width))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(rect, 2.5, 2.5)
            text = str(meta["text"])
            if fm.horizontalAdvance(text) > rect.width() - 2 and len(text) > 2:
                if len(text) >= 5 and "·" in text:
                    text = text.replace("·", "")
                while len(text) > 1 and fm.horizontalAdvance(text) > rect.width() - 1:
                    text = text[:-1]
            if not used:
                tcol = c["weak"]
            elif highlighted:
                tcol = _readable_on(fill, c)
            else:
                tcol = _readable_on(fill, c)
            p.setPen(QPen(QColor(tcol)))
            p.drawText(rect, Qt.AlignCenter, text)
        p.end()

    # -- mouse ---------------------------------------------------------------
    def mouseMoveEvent(self, event):
        hit = self.cell_at(event.position())
        if hit != self._hover:
            self._hover = hit
            self.update()
            if hit is not None:
                self.cellHovered.emit(int(hit[0]), int(hit[1]))
            else:
                self.hoverLeft.emit()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self._hover = None
        self.update()
        self.hoverLeft.emit()
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            hit = self.cell_at(event.position())
            if hit is not None:
                self.cellClicked.emit(int(hit[0]), int(hit[1]))
        super().mousePressEvent(event)


def _cell_value_text(code) -> str:
    "ZH: 真实帧按 R16 解码显示简短阻值；无效/保留码显示质量标记（绝不当作 0 Ω）。 EN: Real frames show short resistance via R16; invalid/reserved codes show quality tokens (never zero ohm)."
    try:
        c = int(code)
    except Exception:
        return str(code)[:4]
    if 0 <= c <= r16.MAX_CODE:
        try:
            ohm = r16.decode_ohms(c)
            if ohm < 1000:
                return f"{ohm:.1f}".replace(".0", "") + "Ω"
            if ohm < 1_000_000:
                return f"{ohm / 1000:.2f}".rstrip("0").rstrip(".") + "k"
            return f"{ohm / 1_000_000:.2f}".rstrip("0").rstrip(".") + "M"
        except Exception:
            return str(c)
    q = r16.quality_of(c) if 0 <= c <= 0xFFFF else "invalid"
    return {"reserved": "RSV", "saturated": "SAT", "over_range": "OVR", "invalid": "INV"}.get(q, "?")


# ---------------------------------------------------------------------------
# Paste dialog | ZH: 整排粘贴预览对话框
# ---------------------------------------------------------------------------
class WiringPasteDialog(QDialog):
    """ZH: 按电气脚 1 开始或按板端逻辑通道粘贴一整排：先显示差异与错误位置，整表校验通过后才可应用，
    绝不部分提交。EN: Paste a whole row/column by electrical pin order or board logical channels: shows
    diff and error locations first and only applies when the whole table validates (never partial)."""

    def __init__(self, editor, group: str, *, initial_text: str = "", input_mode: str | None = None,
                 parent=None):
        super().__init__(parent if parent is not None else editor)
        self.editor = editor
        self.draft = editor.draft
        self.group = "col" if str(group).startswith("c") else "row"
        self.result = None
        self.setObjectName("wiringPasteDialog")
        self._title_key = "ui.wiring.paste.title_row" if self.group == "row" else "ui.wiring.paste.title_col"
        self.setWindowTitle(_tr(self._title_key))
        self.resize(620, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        title = QLabel(_tr(self._title_key))
        title.setObjectName("heading")
        lay.addWidget(title)
        hint = QLabel(_tr("ui.wiring.paste.hint", group=_tr("ui.wiring.group." + self.group)))
        hint.setWordWrap(True)
        hint.setObjectName("small")
        lay.addWidget(hint)
        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        form.addWidget(QLabel(_tr("ui.wiring.paste.mode")), 0, 0)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem(_tr("ui.wiring.paste.mode_electrical"), "electrical_pin")
        self.mode_combo.addItem(_tr("ui.wiring.paste.mode_logical"), "board_logical")
        avail, _reason = self.draft.electrical_pin_available()
        if not avail:
            self.mode_combo.model().item(0).setEnabled(False)
            self.mode_combo.setItemText(0, _tr("ui.wiring.paste.mode_electrical_unavailable"))
            self.mode_combo.setCurrentIndex(1)
        if input_mode:
            idx = self.mode_combo.findData("electrical_pin" if input_mode in ("electrical_pin", "electrical", "pin") else "board_logical")
            if idx >= 0 and (idx != 0 or avail):
                self.mode_combo.setCurrentIndex(idx)
        form.addWidget(self.mode_combo, 0, 1)
        form.addWidget(QLabel(_tr("ui.wiring.paste.base")), 1, 0)
        self.base_combo = QComboBox()
        self.base_combo.addItem(_tr("ui.wiring.paste.base_one"), 1)
        self.base_combo.addItem(_tr("ui.wiring.paste.base_zero"), 0)
        form.addWidget(self.base_combo, 1, 1)
        form.addWidget(QLabel(_tr("ui.wiring.paste.start_pin")), 2, 0)
        self.start_spin = QSpinBox()
        self.start_spin.setRange(1, max(1, self.draft.dim(self.group)))
        self.start_spin.setValue(1)
        form.addWidget(self.start_spin, 2, 1)
        form.addWidget(QLabel(_tr("ui.wiring.paste.order")), 3, 0)
        self.order_combo = QComboBox()
        self.order_combo.addItem(_tr("ui.wiring.paste.order_asc"), False)
        self.order_combo.addItem(_tr("ui.wiring.paste.order_desc"), True)
        form.addWidget(self.order_combo, 3, 1)
        lay.addLayout(form)
        self.expected_label = QLabel("")
        self.expected_label.setWordWrap(True)
        self.expected_label.setObjectName("small")
        lay.addWidget(self.expected_label)
        self.text_edit = QPlainTextEdit()
        self.text_edit.setObjectName("wiringPasteText")
        self.text_edit.setPlaceholderText(_tr("ui.wiring.paste.placeholder"))
        self.text_edit.setPlainText(str(initial_text or ""))
        self.text_edit.setMinimumHeight(110)
        lay.addWidget(self.text_edit, 1)
        prev_lbl = QLabel(_tr("ui.wiring.paste.preview_title"))
        prev_lbl.setObjectName("small")
        lay.addWidget(prev_lbl)
        self.preview_text = QPlainTextEdit()
        self.preview_text.setObjectName("wiringPastePreview")
        self.preview_text.setReadOnly(True)
        self.preview_text.setMinimumHeight(110)
        lay.addWidget(self.preview_text, 1)
        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self.preview_btn = QPushButton(_tr("ui.wiring.paste.check"))
        self.preview_btn.setObjectName("wiringPasteCheckBtn")
        self.apply_btn = QPushButton(_tr("ui.wiring.paste.apply"))
        self.apply_btn.setObjectName("primary")
        self.apply_btn.setEnabled(False)
        self.cancel_btn = QPushButton(_tr("ui.wiring.common.cancel"))
        btn_row.addWidget(self.preview_btn)
        btn_row.addWidget(self.cancel_btn)
        btn_row.addWidget(self.apply_btn)
        lay.addLayout(btn_row)
        self.mode_combo.currentIndexChanged.connect(self._mode_changed)
        self.base_combo.currentIndexChanged.connect(self.preview)
        self.start_spin.valueChanged.connect(self.preview)
        self.order_combo.currentIndexChanged.connect(self.preview)
        self.text_edit.textChanged.connect(self.preview)
        self.preview_btn.clicked.connect(self.preview)
        self.apply_btn.clicked.connect(self.apply)
        self.cancel_btn.clicked.connect(self.reject)
        self._mode_changed()
        self.preview()

    def _mode(self) -> str:
        return str(self.mode_combo.currentData() or "board_logical")

    def _base(self) -> int:
        try:
            return int(self.base_combo.currentData())
        except Exception:
            return 1

    def _mode_changed(self, *_):
        electrical = self._mode() == "electrical_pin"
        self.start_spin.setEnabled(electrical)
        self.order_combo.setEnabled(electrical)
        self.preview()

    def _expected(self) -> int:
        return WM._expected_used_for_group(self.group, self.draft.sensor_rows, self.draft.sensor_cols, self.draft.axis_swap)

    def preview(self, *_):
        exp = self._expected()
        self.expected_label.setText(_tr("ui.wiring.paste.expected", n=exp, rows=self.draft.board_rows,
                                        cols=self.draft.board_cols, group=_tr("ui.wiring.group." + self.group)))
        self.result = self.draft.preview_paste(
            self.group, self.text_edit.toPlainText(), input_mode=self._mode(), base=self._base(),
            start_pin=int(self.start_spin.value()), descending=bool(self.order_combo.currentData()))
        lines = []
        res = self.result
        lines.append(_tr("ui.wiring.paste.summary", mode=_tr("ui.wiring.paste.mode_" + res.input_mode),
                         base=res.base, expected=res.expected))
        if res.changes:
            lines.append(_tr("ui.wiring.paste.diff_title"))
            for ch in res.changes:
                lines.append(f"  {ch['where']}: {ch['old']} → {ch['new']}")
        errors = [i for i in res.issues if i.severity == "error"]
        warns = [i for i in res.issues if i.severity != "error"]
        if errors:
            lines.append(_tr("ui.wiring.paste.errors_title", n=len(errors)))
            for i in errors:
                loc = f"[{i.where}] " if i.where else ""
                lines.append(f"  {loc}{i.text()}")
        if warns:
            lines.append(_tr("ui.wiring.paste.warnings_title", n=len(warns)))
            for i in warns:
                lines.append(f"  {i.text()}")
        if res.ok:
            lines.append(_tr("ui.wiring.paste.ok_no_change") if not res.changes else _tr("ui.wiring.paste.ok_ready"))
        self.preview_text.setPlainText("\n".join(lines))
        self.apply_btn.setEnabled(bool(res.ok))
        return res

    def apply(self):
        res = self.draft.apply_paste(
            self.group, self.text_edit.toPlainText(), input_mode=self._mode(), base=self._base(),
            start_pin=int(self.start_spin.value()), descending=bool(self.order_combo.currentData()))
        self.result = res
        if not res.ok:
            self.preview()
            return False
        if hasattr(self.editor, "_after_draft_change"):
            self.editor._after_draft_change()
        self.accept()
        return True


# ---------------------------------------------------------------------------
# Electrical pin template dialog | ZH: 电气脚起始与反序模板
# ---------------------------------------------------------------------------
class ElectricalTemplateDialog(QDialog):
    "ZH: 按连接器电气脚号连续接入：选择行/列起始脚与反序；仅在脚位资料与硬件修订核对后可用。 EN: Connector electrical-pin continuous access: choose row/col start pins and reverse; only with verified pin facts and hardware revision."

    def __init__(self, editor, parent=None):
        super().__init__(parent if parent is not None else editor)
        self.editor = editor
        self.draft = editor.draft
        self.setObjectName("wiringElectricalDialog")
        self.setWindowTitle(_tr("ui.wiring.electrical.title"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        title = QLabel(_tr("ui.wiring.electrical.title"))
        title.setObjectName("heading")
        lay.addWidget(title)
        hint = QLabel(_tr("ui.wiring.electrical.hint"))
        hint.setWordWrap(True)
        hint.setObjectName("small")
        lay.addWidget(hint)
        form = QGridLayout()
        self.row_start = QSpinBox()
        self.row_start.setRange(1, max(1, self.draft.board_rows))
        self.col_start = QSpinBox()
        self.col_start.setRange(1, max(1, self.draft.board_cols))
        self.row_rev = QCheckBox(_tr("ui.wiring.electrical.reverse"))
        self.col_rev = QCheckBox(_tr("ui.wiring.electrical.reverse"))
        form.addWidget(QLabel(_tr("ui.wiring.electrical.row_start")), 0, 0)
        form.addWidget(self.row_start, 0, 1)
        form.addWidget(self.row_rev, 0, 2)
        form.addWidget(QLabel(_tr("ui.wiring.electrical.col_start")), 1, 0)
        form.addWidget(self.col_start, 1, 1)
        form.addWidget(self.col_rev, 1, 2)
        lay.addLayout(form)
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.summary, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.apply_btn = QPushButton(_tr("ui.wiring.electrical.apply"))
        self.apply_btn.setObjectName("primary")
        self.cancel_btn = QPushButton(_tr("ui.wiring.common.cancel"))
        row.addWidget(self.cancel_btn)
        row.addWidget(self.apply_btn)
        lay.addLayout(row)
        for w in (self.row_start, self.col_start):
            w.valueChanged.connect(self._update)
        for w in (self.row_rev, self.col_rev):
            w.toggled.connect(self._update)
        self.apply_btn.clicked.connect(self.apply)
        self.cancel_btn.clicked.connect(self.reject)
        self._update()

    def _update(self, *_):
        try:
            s = self._summary_text()
            self.summary.setText(s)
            self.apply_btn.setEnabled(True)
        except WiringError as exc:
            self.summary.setText(_tr("ui.wiring.electrical.invalid") + " " + str(exc))
            self.apply_btn.setEnabled(False)

    def _summary_text(self) -> str:
        avail, reason = self.draft.electrical_pin_available()
        if not avail:
            raise WiringError(reason)
        sr, sc = self.draft.sensor_rows, self.draft.sensor_cols
        n_row = WM._expected_used_for_group("row", sr, sc, self.draft.axis_swap)
        n_col = WM._expected_used_for_group("col", sr, sc, self.draft.axis_swap)
        rt = WM.electrical_pin_targets(self.draft.board, "row", n_row, start_pin=int(self.row_start.value()),
                                       descending=bool(self.row_rev.isChecked()))
        ct = WM.electrical_pin_targets(self.draft.board, "col", n_col, start_pin=int(self.col_start.value()),
                                       descending=bool(self.col_rev.isChecked()))
        built_row = self.draft.apply_template("electrical_pin_continuous", sensor_rows=sr, sensor_cols=sc,
                                              row_start_pin=int(self.row_start.value()),
                                              col_start_pin=int(self.col_start.value()),
                                              row_descending=bool(self.row_rev.isChecked()),
                                              col_descending=bool(self.col_rev.isChecked()), keep_locked=False) \
            if False else None
        row_pairs = [f"{WM.line_label('row', i)}→{WM.sensor_line_label('row', v, self.draft.axis_swap)}"
                     for i, v in enumerate(rt) if v is not None]
        col_pairs = [f"{WM.line_label('col', j)}→{WM.sensor_line_label('col', v, self.draft.axis_swap)}"
                     for j, v in enumerate(ct) if v is not None]
        unused = [WM.line_label("row", i) for i, v in enumerate(rt) if v is None] + \
                 [WM.line_label("col", j) for j, v in enumerate(ct) if v is None]
        lines = [
            _tr("ui.wiring.electrical.summary_row", text=", ".join(row_pairs)),
            _tr("ui.wiring.electrical.summary_col", text=", ".join(col_pairs)),
            _tr("ui.wiring.electrical.summary_unused", text=", ".join(unused) if unused else "—"),
            _tr("ui.wiring.electrical.summary_note"),
        ]
        return "\n".join(lines)

    def apply(self):
        try:
            self.editor.apply_template("electrical_pin_continuous",
                                       row_start_pin=int(self.row_start.value()),
                                       col_start_pin=int(self.col_start.value()),
                                       row_descending=bool(self.row_rev.isChecked()),
                                       col_descending=bool(self.col_rev.isChecked()),
                                       keep_locked=False)
        except WiringError as exc:
            self.summary.setText(_tr("ui.wiring.electrical.invalid") + " " + str(exc))
            return False
        self.accept()
        return True


class SwapLinesDialog(QDialog):
    "ZH: 指定两根板端线互换传感器目标（支持跨行/列组内互换；跨组只交换目标号无物理意义时由校验阻止）。 EN: Swap the sensor targets of two specified board lines (within one group; validation blocks invalid cross-role results)."

    def __init__(self, editor, parent=None):
        super().__init__(parent if parent is not None else editor)
        self.editor = editor
        self.draft = editor.draft
        self.setObjectName("wiringSwapDialog")
        self.setWindowTitle(_tr("ui.wiring.swap.title"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        title = QLabel(_tr("ui.wiring.swap.title"))
        title.setObjectName("heading")
        lay.addWidget(title)
        hint = QLabel(_tr("ui.wiring.swap.hint"))
        hint.setWordWrap(True)
        hint.setObjectName("small")
        lay.addWidget(hint)
        form = QGridLayout()
        self.group_combo = QComboBox()
        self.group_combo.addItem(_tr("ui.wiring.group.row"), "row")
        self.group_combo.addItem(_tr("ui.wiring.group.col"), "col")
        self.a_combo = QComboBox()
        self.b_combo = QComboBox()
        form.addWidget(QLabel(_tr("ui.wiring.field.group")), 0, 0)
        form.addWidget(self.group_combo, 0, 1)
        form.addWidget(QLabel(_tr("ui.wiring.swap.line_a")), 1, 0)
        form.addWidget(self.a_combo, 1, 1)
        form.addWidget(QLabel(_tr("ui.wiring.swap.line_b")), 2, 0)
        form.addWidget(self.b_combo, 2, 1)
        lay.addLayout(form)
        row = QHBoxLayout()
        row.addStretch(1)
        self.apply_btn = QPushButton(_tr("ui.wiring.swap.apply"))
        self.apply_btn.setObjectName("primary")
        self.cancel_btn = QPushButton(_tr("ui.wiring.common.cancel"))
        row.addWidget(self.cancel_btn)
        row.addWidget(self.apply_btn)
        lay.addLayout(row)
        self.group_combo.currentIndexChanged.connect(self._fill)
        self.apply_btn.clicked.connect(self.apply)
        self.cancel_btn.clicked.connect(self.reject)
        self._fill()

    def _fill(self, *_):
        group = str(self.group_combo.currentData() or "row")
        dim = self.draft.dim(group)
        self.a_combo.clear()
        self.b_combo.clear()
        for i in range(dim):
            label = f"{WM.line_label(group, i)} → {self.draft.describe_target(group, self.draft.targets(group)[i])}"
            self.a_combo.addItem(label, i)
            self.b_combo.addItem(label, i)
        if dim > 1:
            self.b_combo.setCurrentIndex(1)
        self._update_btn()

    def _update_btn(self, *_):
        self.apply_btn.setEnabled(self.a_combo.currentIndex() != self.b_combo.currentIndex())

    def apply(self):
        group = str(self.group_combo.currentData() or "row")
        a = int(self.a_combo.currentData())
        b = int(self.b_combo.currentData())
        if a == b:
            return False
        self.editor.swap_lines(group, a, b)
        self.accept()
        return True


# ---------------------------------------------------------------------------
# Pre-commit confirm dialog | ZH: 提交前差异/错误确认
# ---------------------------------------------------------------------------
def _diff_lines(diff: Sequence[Mapping]) -> list:
    out = []
    for d in diff:
        kind = d.get("kind")
        if kind in ("target", "wire_name"):
            out.append(f"{d.get('where', '')}: {d.get('old', '')} → {d.get('new', '')}")
        else:
            out.append(f"{d.get('where', '')}: {d.get('old', '')} → {d.get('new', '')}")
    return out


class WiringApplyConfirmDialog(QDialog):
    "ZH: 应用前确认：列出目标、逐线差异、错误/警告与运行中提示；错误时禁止确认。 EN: Pre-apply confirmation: target, per-line diff, errors/warnings and active-session note; Apply is disabled on errors."

    def __init__(self, preview: Mapping, parent=None):
        super().__init__(parent)
        self.preview = dict(preview)
        self.setObjectName("wiringApplyConfirmDialog")
        self.setWindowTitle(_tr("ui.wiring.apply_confirm.title"))
        self.resize(620, 480)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        title = QLabel(_tr("ui.wiring.apply_confirm.title"))
        title.setObjectName("heading")
        lay.addWidget(title)
        self.target_label = QLabel(preview.get("target_text", ""))
        self.target_label.setWordWrap(True)
        lay.addWidget(self.target_label)
        self.summary_label = QLabel(preview.get("summary_text", ""))
        self.summary_label.setWordWrap(True)
        lay.addWidget(self.summary_label)
        self.diff_text = QPlainTextEdit()
        self.diff_text.setObjectName("wiringApplyDiff")
        self.diff_text.setReadOnly(True)
        self.diff_text.setPlainText(preview.get("diff_text", ""))
        lay.addWidget(self.diff_text, 1)
        self.error_label = QLabel(preview.get("errors_text", ""))
        self.error_label.setWordWrap(True)
        self.error_label.setObjectName("wiringApplyErrors")
        if preview.get("errors_text"):
            self.error_label.setStyleSheet("color: %s;" % DEFAULT_COLORS["error"])
        lay.addWidget(self.error_label)
        self.warning_label = QLabel(preview.get("warnings_text", ""))
        self.warning_label.setWordWrap(True)
        self.warning_label.setObjectName("small")
        lay.addWidget(self.warning_label)
        self.session_label = QLabel(preview.get("session_text", ""))
        self.session_label.setWordWrap(True)
        self.session_label.setObjectName("small")
        lay.addWidget(self.session_label)
        row = QHBoxLayout()
        row.addStretch(1)
        self.cancel_btn = QPushButton(_tr("ui.wiring.common.cancel"))
        self.confirm_btn = QPushButton(_tr("ui.wiring.apply_confirm.confirm"))
        self.confirm_btn.setObjectName("primary")
        self.confirm_btn.setEnabled(bool(preview.get("ok")))
        row.addWidget(self.cancel_btn)
        row.addWidget(self.confirm_btn)
        lay.addLayout(row)
        self.cancel_btn.clicked.connect(self.reject)
        self.confirm_btn.clicked.connect(self.accept)

    def diff_lines(self) -> list:
        return _diff_lines(self.preview.get("diff") or [])

    def can_apply(self) -> bool:
        return bool(self.preview.get("ok"))



# ---------------------------------------------------------------------------
# Press check + per-wire checklist (read-only, no auto start/stop/write) | ZH: 按压核对与逐线清单
# ---------------------------------------------------------------------------
class PressCheckDialog(QDialog):
    """ZH: 按压核对：使用宿主提供的只读原始帧（若可用）比较基线与按压后电导变化，仅核对候选映射在该点是否
    一致；变化不明显、多点串扰、无效码均提示无法判断。绝不自动启动/停止采集、不自动写入映射、不凭角点推断
    任意乱序。无设备时仍可使用逐线检查清单（人工核对，不写设备）。
    EN: Press check: compares baseline vs pressed conductance change using a read-only raw frame from the
    host (when available) and only checks whether the candidate mapping agrees at that point; weak
    change/crosstalk/invalid codes are inconclusive. Never auto starts/stops capture, never auto writes
    the mapping, and never infers arbitrary order from corner points. The per-wire checklist works with
    no device (manual review only, no device writes)."""

    EXPECT_PRESETS = (("tl", "ui.wiring.press.tl"), ("tr", "ui.wiring.press.tr"),
                      ("bl", "ui.wiring.press.bl"), ("br", "ui.wiring.press.br"), ("custom", "ui.wiring.press.custom"))

    def __init__(self, editor, parent=None):
        super().__init__(parent if parent is not None else editor)
        self.editor = editor
        self.host = editor.host
        self.target = editor.current_target()
        self.draft = editor.draft
        self.mapping: WiringMap | None = None
        self.baseline_codes = None
        self.last_result: dict | None = None
        self.last_frame = None
        self._checklist_rows: list = []
        self.setObjectName("wiringPressDialog")
        self.setWindowTitle(_tr("ui.wiring.press.title"))
        self.resize(680, 600)
        self.provider = self.host.press_check_provider(self.target) if self.target is not None else None
        try:
            if self.draft.lint().ok:
                self.mapping = self.draft.build_map(source="press_check")
        except Exception:
            self.mapping = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(7)
        title = QLabel(_tr("ui.wiring.press.title"))
        title.setObjectName("heading")
        lay.addWidget(title)
        note = QLabel(_tr("ui.wiring.press.note"))
        note.setWordWrap(True)
        note.setObjectName("wiringPressNote")
        lay.addWidget(note)
        self.data_note = QLabel("")
        self.data_note.setWordWrap(True)
        self.data_note.setObjectName("small")
        lay.addWidget(self.data_note)
        form = QGridLayout()
        form.setHorizontalSpacing(8)
        form.setVerticalSpacing(6)
        form.addWidget(QLabel(_tr("ui.wiring.press.expected")), 0, 0)
        self.expected_combo = QComboBox()
        for code, key in self.EXPECT_PRESETS:
            self.expected_combo.addItem(_tr(key), code)
        form.addWidget(self.expected_combo, 0, 1)
        self.row_spin = QSpinBox()
        self.row_spin.setRange(1, max(1, self.draft.sensor_rows))
        self.row_spin.setValue(1)
        self.col_spin = QSpinBox()
        self.col_spin.setRange(1, max(1, self.draft.sensor_cols))
        self.col_spin.setValue(1)
        form.addWidget(QLabel(_tr("ui.wiring.press.custom_rc")), 1, 0)
        rc_box = QHBoxLayout()
        rc_box.addWidget(self.row_spin)
        rc_box.addWidget(QLabel("×"))
        rc_box.addWidget(self.col_spin)
        rc_box.addStretch(1)
        form.addLayout(rc_box, 1, 1)
        lay.addLayout(form)
        btn_row = QHBoxLayout()
        self.baseline_btn = QPushButton(_tr("ui.wiring.press.capture_baseline"))
        self.baseline_btn.setObjectName("wiringPressBaselineBtn")
        self.check_btn = QPushButton(_tr("ui.wiring.press.check"))
        self.check_btn.setObjectName("wiringPressCheckBtn")
        self.check_btn.setEnabled(False)
        btn_row.addWidget(self.baseline_btn)
        btn_row.addWidget(self.check_btn)
        btn_row.addStretch(1)
        lay.addLayout(btn_row)
        self.status_label = QLabel("")
        self.status_label.setObjectName("wiringPressStatus")
        self.status_label.setWordWrap(True)
        lay.addWidget(self.status_label)
        self.log = QPlainTextEdit()
        self.log.setObjectName("wiringPressLog")
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(110)
        lay.addWidget(self.log)
        cl_head = QLabel(_tr("ui.wiring.checklist.title"))
        cl_head.setObjectName("heading")
        lay.addWidget(cl_head)
        self.checklist_summary = QLabel("")
        self.checklist_summary.setObjectName("wiringChecklistSummary")
        lay.addWidget(self.checklist_summary)
        self.checklist = QTableWidget(0, 4)
        self.checklist.setObjectName("wiringChecklist")
        self.checklist.setHorizontalHeaderLabels([_tr("ui.wiring.table.channel"), _tr("ui.wiring.table.connector_pin"),
                                                  _tr("ui.wiring.table.target"), _tr("ui.wiring.checklist.checked")])
        self.checklist.verticalHeader().setVisible(False)
        self.checklist.setSelectionMode(QAbstractItemView.NoSelection)
        self.checklist.horizontalHeader().setStretchLastSection(False)
        self.checklist.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.checklist.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.checklist.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.checklist.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.checklist.setMinimumHeight(150)
        lay.addWidget(self.checklist, 1)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        self.close_btn = QPushButton(_tr("ui.wiring.common.close"))
        bottom.addWidget(self.close_btn)
        lay.addLayout(bottom)
        # fill checklist | ZH: 填充逐线核对清单（无设备也可用）
        for desc in self.draft.line_descriptions():
            r = self.checklist.rowCount()
            self.checklist.insertRow(r)
            ch = QTableWidgetItem(desc["channel"])
            conn = desc["connector"] or "—"
            if desc["pin"] is not None:
                conn = f"{conn} · {_tr('ui.wiring.table.pin', n=desc['pin'])}"
            elif desc["p_port"] is not None:
                conn = f"P{desc['p_port']}"
            self.checklist.setItem(r, 0, ch)
            self.checklist.setItem(r, 1, QTableWidgetItem(conn))
            tgt = desc["sensor_label"] or _tr("ui.wiring.state." + ("unused" if desc["state"] == LINE_UNUSED else "undetermined"))
            if desc["wire_name"]:
                tgt = f"{tgt} · {desc['wire_name']}"
            self.checklist.setItem(r, 2, QTableWidgetItem(tgt))
            cb = QCheckBox()
            cb.setAccessibleName(_tr("ui.wiring.checklist.checked_for", where=desc["channel"]))
            cb.toggled.connect(self._update_checklist_summary)
            holder = QWidget()
            hl = QHBoxLayout(holder)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.setAlignment(Qt.AlignCenter)
            hl.addWidget(cb)
            self.checklist.setCellWidget(r, 3, holder)
            self._checklist_rows.append({"group": desc["group"], "index": desc["index"], "cb": cb})
        self._update_checklist_summary()
        # provider availability | ZH: 只读数据源可用性
        if self.mapping is None:
            self.data_note.setText(_tr("ui.wiring.press.mapping_invalid"))
            self.baseline_btn.setEnabled(False)
            self.check_btn.setEnabled(False)
        elif self.provider is None:
            self.data_note.setText(_tr("ui.wiring.press.no_provider"))
            self.baseline_btn.setEnabled(False)
            self.check_btn.setEnabled(False)
        else:
            self.data_note.setText(_tr("ui.wiring.press.provider_ready"))
        self.baseline_btn.clicked.connect(self.capture_baseline)
        self.check_btn.clicked.connect(self.check_expected)
        self.close_btn.clicked.connect(self.accept)
        self.expected_combo.currentIndexChanged.connect(self._expected_changed)
        self._expected_changed()

    def _expected_changed(self, *_):
        custom = str(self.expected_combo.currentData() or "tl") == "custom"
        self.row_spin.setEnabled(custom)
        self.col_spin.setEnabled(custom)

    def expected_rc(self) -> tuple:
        "ZH: 预计传感器位置（零基）。 EN: Expected sensor position (0-based)."
        code = str(self.expected_combo.currentData() or "tl")
        sr, sc = self.draft.sensor_rows, self.draft.sensor_cols
        if code == "tl":
            return (0, 0)
        if code == "tr":
            return (0, sc - 1)
        if code == "bl":
            return (sr - 1, 0)
        if code == "br":
            return (sr - 1, sc - 1)
        return (int(self.row_spin.value()) - 1, int(self.col_spin.value()) - 1)

    def _read_frame(self):
        if not callable(self.provider):
            return None
        try:
            res = self.provider()
            if isinstance(res, Mapping):
                res = res.get("codes")
            if res is None:
                return None
            arr = np.asarray(res)
            if arr.ndim != 2 or tuple(arr.shape) != (self.draft.board_rows, self.draft.board_cols):
                self._log(_tr("ui.wiring.press.frame_shape", actual=str(tuple(arr.shape)),
                              expected=f"{self.draft.board_rows}x{self.draft.board_cols}"))
                return None
            return np.array(arr, copy=True)
        except Exception as exc:
            self._log(_tr("ui.wiring.press.read_error", detail=str(exc)))
            return None

    def _log(self, text: str):
        self.log.appendPlainText(str(text))

    def capture_baseline(self):
        "ZH: 采集基线（未按压帧，只读；不启动采集）。 EN: Capture baseline (unpressed frame, read-only; never starts capture)."
        frame = self._read_frame()
        if frame is None:
            self.status_label.setText(_tr("ui.wiring.press.baseline_failed"))
            return False
        self.baseline_codes = frame
        self.check_btn.setEnabled(self.mapping is not None and self.provider is not None)
        self.status_label.setText(_tr("ui.wiring.press.baseline_ok"))
        self._log(_tr("ui.wiring.press.baseline_ok"))
        return True

    def check_expected(self):
        "ZH: 读取当前只读帧并与基线比较；只返回核对结论，不写映射、不触发采集。 EN: Read the current read-only frame and compare with baseline; returns a verdict only, never writes the mapping or triggers capture."
        if self.mapping is None or self.baseline_codes is None:
            self.status_label.setText(_tr("ui.wiring.press.need_baseline"))
            return None
        frame = self._read_frame()
        if frame is None:
            self.status_label.setText(_tr("ui.wiring.press.baseline_failed"))
            return None
        self.last_frame = frame
        exp = self.expected_rc()
        res = WM.evaluate_press_check(self.baseline_codes, frame, self.mapping, exp)
        self.last_result = res
        self.status_label.setText(self._verdict_text(res))
        self._log(self._verdict_text(res))
        return res

    def _verdict_text(self, res: Mapping) -> str:
        st = res.get("status")
        exp = res.get("expected_sensor") or [0, 0]
        best = res.get("best_sensor")
        best_t = "—" if best is None else f"R{best[0] + 1}C{best[1] + 1}"
        exp_t = f"R{exp[0] + 1}C{exp[1] + 1}"
        if st == "match":
            return _tr("ui.wiring.press.verdict_match", expected=exp_t, best=best_t)
        if st == "mismatch":
            return _tr("ui.wiring.press.verdict_mismatch", expected=exp_t, best=best_t)
        reason = str(res.get("reason") or "")
        return _tr("ui.wiring.press.verdict_inconclusive", expected=exp_t, reason=reason)

    def _update_checklist_summary(self, *_):
        rows = self._checklist_rows
        n = sum(1 for r in rows if r["cb"].isChecked())
        self.checklist_summary.setText(_tr("ui.wiring.checklist.summary", checked=n, total=len(rows)))

    # -- checklist API (tests / accessibility) | ZH: 清单 API
    def set_checked(self, row: int, checked: bool = True):
        if 0 <= int(row) < len(self._checklist_rows):
            self._checklist_rows[int(row)]["cb"].setChecked(bool(checked))
            self._update_checklist_summary()

    def checked_count(self) -> int:
        return sum(1 for r in self._checklist_rows if r["cb"].isChecked())

    def checklist_count(self) -> int:
        return len(self._checklist_rows)


# ---------------------------------------------------------------------------
# Preset manager dialog | ZH: 预设管理对话框
# ---------------------------------------------------------------------------
class WiringPresetManagerDialog(QDialog):
    """ZH: 预设管理器：名称/板型/尺寸/连接器/修改时间/已应用状态；载入草稿、复制、重命名、删除、
    导入/导出完整 JSON。预设只是可复用模板，载入后仍需在编辑器内明确“应用到本板”。
    EN: Preset manager: name/board/size/connector/modified/applied state; load to draft, copy,
    rename, delete, import/export full JSON. A preset is a reusable template; after loading it still
    needs an explicit Apply to this board in the editor."""

    def __init__(self, editor, parent=None):
        super().__init__(parent if parent is not None else editor)
        self.editor = editor
        self.host = editor.host
        self.store = self.host.preset_store()
        self._presets: list = []
        self.last_message = ""
        self.last_export_path = ""
        self.text_prompt_hook: Callable | None = None
        self.confirm_hook: Callable | None = None
        self.open_path_hook: Callable | None = None
        self.save_path_hook: Callable | None = None
        self.setObjectName("wiringPresetManager")
        self.setWindowTitle(_tr("ui.wiring.presets.title"))
        self.resize(860, 520)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        title = QLabel(_tr("ui.wiring.presets.title"))
        title.setObjectName("heading")
        lay.addWidget(title)
        self.context_label = QLabel("")
        self.context_label.setWordWrap(True)
        self.context_label.setObjectName("small")
        lay.addWidget(self.context_label)
        self.table = QTableWidget(0, 5)
        self.table.setObjectName("wiringPresetTable")
        self.table.setHorizontalHeaderLabels([_tr("ui.wiring.presets.col_name"), _tr("ui.wiring.presets.col_board"),
                                              _tr("ui.wiring.presets.col_connector"), _tr("ui.wiring.presets.col_modified"),
                                              _tr("ui.wiring.presets.col_applied")])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)
        self.hint_label = QLabel(_tr("ui.wiring.presets.hint"))
        self.hint_label.setWordWrap(True)
        self.hint_label.setObjectName("small")
        lay.addWidget(self.hint_label)
        row = QHBoxLayout()
        self.load_btn = QPushButton(_tr("ui.wiring.presets.load"))
        self.load_btn.setObjectName("primary")
        self.copy_btn = QPushButton(_tr("ui.wiring.presets.copy"))
        self.rename_btn = QPushButton(_tr("ui.wiring.presets.rename"))
        self.delete_btn = QPushButton(_tr("ui.wiring.presets.delete"))
        self.import_btn = QPushButton(_tr("ui.wiring.presets.import"))
        self.export_btn = QPushButton(_tr("ui.wiring.presets.export"))
        self.refresh_btn = QPushButton(_tr("ui.wiring.presets.refresh"))
        self.close_btn = QPushButton(_tr("ui.wiring.common.close"))
        for b in (self.load_btn, self.copy_btn, self.rename_btn, self.delete_btn, self.import_btn,
                  self.export_btn, self.refresh_btn):
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self.load_btn.clicked.connect(self.load_selected)
        self.copy_btn.clicked.connect(self.copy_selected)
        self.rename_btn.clicked.connect(lambda: self.rename_selected())
        self.delete_btn.clicked.connect(lambda: self.delete_selected())
        self.import_btn.clicked.connect(lambda: self.import_file())
        self.export_btn.clicked.connect(lambda: self.export_selected())
        self.refresh_btn.clicked.connect(self.refresh)
        self.close_btn.clicked.connect(self.accept)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.itemDoubleClicked.connect(lambda *_: self.load_selected())
        self.refresh()

    # -- helpers -------------------------------------------------------------
    def _target(self):
        return self.editor.current_target()

    def _applied_text(self, preset: WiringPreset) -> str:
        ok, text = self.editor.applied_state_for_preset(preset)
        return text

    def _connector_text(self, preset: WiringPreset) -> str:
        compat = preset.compat or {}
        mapping = preset.mapping or {}
        rc = (mapping.get("row_connector") or {})
        cc = (mapping.get("col_connector") or {})
        names = "/".join(str(n) for n in (rc.get("name"), cc.get("name")) if n) or "—"
        unused_r = compat.get("unused_board_rows") or []
        unused_c = compat.get("unused_board_cols") or []
        unused = []
        if unused_r:
            unused.append(_tr("ui.wiring.group.row") + " " + " ".join(f"R{int(i)}" for i in unused_r))
        if unused_c:
            unused.append(_tr("ui.wiring.group.col") + " " + " ".join(f"C{int(i)}" for i in unused_c))
        return names + (" · " + _tr("ui.wiring.presets.unused") + " " + ", ".join(unused) if unused else "")

    def _modified_text(self, preset: WiringPreset) -> str:
        s = str(preset.modified_utc or "")
        return s.replace("T", " ").rstrip("Z")[:19] or "—"

    def refresh(self):
        "ZH: 重新读取预设库并刷新表格（已应用状态随当前目标更新）。 EN: Reload the preset store and refresh the table (applied state follows the current target)."
        self._presets = self.store.list()
        target = self._target()
        applied = self.editor.applied_map_display(target)
        self.context_label.setText(_tr("ui.wiring.presets.context", target=(target.display_name() if target else _tr("ui.wiring.target.none")),
                                       applied=applied))
        self.table.setRowCount(0)
        for pr in self._presets:
            r = self.table.rowCount()
            self.table.insertRow(r)
            compat = pr.compat or {}
            board_txt = f"{compat.get('board_id', '')} · {compat.get('board_rows', '?')}×{compat.get('board_cols', '?')} → {compat.get('sensor_rows', '?')}×{compat.get('sensor_cols', '?')}"
            values = [pr.name, board_txt, self._connector_text(pr), self._modified_text(pr), self._applied_text(pr)]
            for c, val in enumerate(values):
                item = QTableWidgetItem(str(val))
                item.setData(Qt.UserRole, pr.id)
                if c in (1, 3, 4):
                    item.setTextAlignment(Qt.AlignCenter)
                if c == 4 and val and val != "—":
                    f = item.font()
                    f.setBold(True)
                    item.setFont(f)
                item.setToolTip(_tr("ui.wiring.presets.tooltip", id=pr.id, version=pr.version,
                                    notes=(pr.notes or "—")))
                self.table.setItem(r, c, item)
        self._update_buttons()

    def _selected_row(self) -> int:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if rows:
            return rows[0].row()
        return self.table.currentRow()

    def selected_preset(self) -> WiringPreset | None:
        r = self._selected_row()
        if 0 <= r < len(self._presets):
            return self._presets[r]
        return None

    def select_preset(self, pid: str) -> bool:
        for r, pr in enumerate(self._presets):
            if pr.id == pid:
                self.table.selectRow(r)
                return True
        return False

    def _update_buttons(self, *_):
        has = self.selected_preset() is not None
        for b in (self.load_btn, self.copy_btn, self.rename_btn, self.delete_btn, self.export_btn):
            b.setEnabled(has)

    def _message(self, text: str, error: bool = False):
        self.last_message = str(text)
        self.hint_label.setText(str(text))
        if error:
            self.hint_label.setStyleSheet("color: %s;" % DEFAULT_COLORS["error"])
        else:
            self.hint_label.setStyleSheet("")

    def _ask_text(self, title: str, label: str, default: str = "") -> str | None:
        if callable(self.text_prompt_hook):
            return self.text_prompt_hook(title, label, default)
        text, ok = QInputDialog.getText(self, title, label, QLineEdit.Normal, default)
        return text if ok else None

    def _confirm(self, title: str, text: str) -> bool:
        if callable(self.confirm_hook):
            return bool(self.confirm_hook(title, text))
        return QMessageBox.question(self, title, text) == QMessageBox.Yes

    # -- actions -------------------------------------------------------------
    def load_selected(self):
        "ZH: 将选中预设载入编辑器草稿（不直接应用）；随后由用户在编辑器内确认应用到本板。 EN: Load the selected preset into the editor draft (no direct apply); the user confirms Apply to this board in the editor."
        pr = self.selected_preset()
        if pr is None:
            return False
        ok = self.editor.load_preset_to_draft(pr.id)
        if ok:
            self.accept()
        return ok

    def copy_selected(self):
        pr = self.selected_preset()
        if pr is None:
            return None
        try:
            new = self.store.copy(pr.id)
        except WiringError as exc:
            self._message(str(exc), error=True)
            return None
        self.refresh()
        self.select_preset(new.id)
        self._message(_tr("ui.wiring.presets.copied", name=new.name))
        return new

    def rename_selected(self, new_name: str | None = None, unique: bool = True):
        pr = self.selected_preset()
        if pr is None:
            return None
        if new_name is None:
            new_name = self._ask_text(_tr("ui.wiring.presets.rename"), _tr("ui.wiring.presets.name_label"), pr.name)
        if new_name is None or not str(new_name).strip():
            return None
        try:
            new = self.store.rename(pr.id, str(new_name), unique_name=unique)
        except WiringError as exc:
            self._message(str(exc), error=True)
            return None
        self.refresh()
        self.select_preset(new.id)
        self._message(_tr("ui.wiring.presets.renamed", name=new.name))
        return new

    def delete_selected(self, confirm: bool | None = None):
        pr = self.selected_preset()
        if pr is None:
            return False
        if confirm is None:
            confirm = self._confirm(_tr("ui.wiring.presets.delete"), _tr("ui.wiring.presets.delete_confirm", name=pr.name))
        if not confirm:
            return False
        ok = self.store.delete(pr.id)
        self.refresh()
        if ok:
            self._message(_tr("ui.wiring.presets.deleted", name=pr.name))
        return ok

    def import_file(self, path: Any = None, *, on_conflict: str = "rename", on_duplicate: str = "warn"):
        "ZH: 导入完整 JSON 预设/快照；默认 id 冲突重命名、重复内容警告但不覆盖已有预设。 EN: Import a full JSON preset/snapshot; by default id conflicts are renamed and duplicate content warns without overwriting existing presets."
        if path is None:
            if callable(self.open_path_hook):
                path = self.open_path_hook()
            else:
                path, _f = QFileDialog.getOpenFileName(self, _tr("ui.wiring.presets.import"), "", "JSON (*.json);;*.*")
            if not path:
                return None
        try:
            outcome = self.store.import_file(path, on_conflict=on_conflict, on_duplicate=on_duplicate)
        except WiringError as exc:
            self._message(str(exc), error=True)
            return None
        self.refresh()
        if outcome.preset is not None:
            self.select_preset(outcome.preset.id)
        self._message(_tr("ui.wiring.presets.imported", name=(outcome.preset.name if outcome.preset else ""),
                          action=outcome.action))
        return outcome

    def import_text(self, text: str, *, on_conflict: str = "rename", on_duplicate: str = "warn"):
        try:
            outcome = self.store.import_text(text, on_conflict=on_conflict, on_duplicate=on_duplicate)
        except WiringError as exc:
            self._message(str(exc), error=True)
            return None
        self.refresh()
        if outcome.preset is not None:
            self.select_preset(outcome.preset.id)
        self._message(_tr("ui.wiring.presets.imported", name=(outcome.preset.name if outcome.preset else ""),
                          action=outcome.action))
        return outcome

    def export_selected(self, path: Any = None):
        pr = self.selected_preset()
        if pr is None:
            return None
        if path is None:
            if callable(self.save_path_hook):
                path = self.save_path_hook(pr.name)
            else:
                path, _f = QFileDialog.getSaveFileName(self, _tr("ui.wiring.presets.export"),
                                                       self._safe_name(pr.name) + ".json", "JSON (*.json);;*.*")
            if not path:
                return None
        try:
            p = self.store.export_file(pr.id, path)
        except Exception as exc:
            self._message(str(exc), error=True)
            return None
        self.last_export_path = str(p)
        self._message(_tr("ui.wiring.presets.exported", path=str(p)))
        return p

    @staticmethod
    def _safe_name(name: str) -> str:
        s = re.sub(r"[^A-Za-z0-9_.\-\u4e00-\u9fff]+", "_", str(name or "preset")).strip("_")
        return s[:60] or "preset"



# ---------------------------------------------------------------------------
# Main editor panel | ZH: 编辑器主面板
# ---------------------------------------------------------------------------
class WiringEditorPanel(QWidget):
    """ZH: 可嵌入的端口接线映射编辑器面板。草稿只存在于编辑器中；切换目标板不会自动应用或改写已应用映射；
    只有用户明确确认“应用到本板”后才调用 host.apply_mapping。编辑器绝不自动 START/STOP，也不改写记录。
    EN: Embeddable port wiring mapping editor panel. The draft lives only in the editor; switching target
    never auto-applies or rewrites the applied mapping; host.apply_mapping is called only after the user
    explicitly confirms Apply to this board. The editor never auto START/STOPs or rewrites records."""

    applied = Signal(object)
    cancelled = Signal()
    draftChanged = Signal()
    _COMPACT_WIDTH = 900

    def __init__(self, host: WiringEditorHost | None = None, parent=None, *, draft: MappingDraft | None = None):
        super().__init__(parent)
        self.host = host if host is not None else SimpleWiringHost()
        self.store = self.host.preset_store()
        self._colors = dict(DEFAULT_COLORS)
        self._font_scale = 100
        self._targets: list = []
        self._template_boards: list = []
        self._target_key: str | None = None
        self._template_key: str | None = None
        self._draft_source_label = ""
        self._draft_target_key: str | None = None
        self._selected_lines: list = []
        self._row_models: list = []
        self._table_widgets: dict = {}
        self._row_lint: dict = {}
        self._row_meta: dict = {}
        self._last_valid_map: WiringMap | None = None
        self._last_valid_key: tuple = ()
        self._preview_map: WiringMap | None = None
        self._preview_map_fallback = False
        self._preview_frame: PreviewFrame | None = None
        self._updating = True
        self._compact: bool | None = None
        self._lint_cache: LintReport = LintReport()
        self._diff_cache: list = []
        self._last_preview: dict | None = None
        self.last_error = ""
        self.last_message = ""
        self.last_preset: WiringPreset | None = None
        self.apply_confirm_hook: Callable | None = None
        # confirm_apply_hook is the canonical name used by apply_to_board; apply_confirm_hook is kept as an alias. | ZH: confirm_apply_hook 为应用确认主钩子，保留 apply_confirm_hook 别名。
        self.confirm_apply_hook: Callable | None = None
        self.name_prompt_hook: Callable | None = None
        self.name_conflict_hook: Callable | None = None
        self.swap_prompt_hook: Callable | None = None
        self.import_path_hook: Callable | None = None
        self.export_path_hook: Callable | None = None
        # Nested profile-pick mode (P1): only the explicit Use button returns a result; Apply/host never called.
        # ZH: 嵌套“选接线”模式（P1）：只有显式“使用这份接线”按钮返回结果；绝不调用应用/宿主。
        self.profile_pick = False
        self.pick_mode = "manual"
        self._pick_dialog = None
        self.profile_use_btn = None
        self.result_payload: dict | None = None
        self.result_source = ""
        self.result_confirmed = False
        # Gesture-confirmation provenance (P1): only a marked, verified swipe candidate may be used as swipe.
        # ZH: 划线来源标记（P1）：只有经向导核对确认并标记的候选才能以 swipe/confirmed 返回。
        self._gesture_draft = False
        self._gesture_clean = False
        self._gesture_confirmed: dict | None = None
        self._gesture_confirmed_fp = ""
        self.setObjectName("wiringEditor")
        self.setMinimumSize(480, 360)
        self._build_ui()
        self._setup_targets()
        self._init_draft(draft)
        self._apply_texts()
        self._apply_responsive(force=True)
        self._refresh_all()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self._scroll = QScrollArea()
        self._scroll.setObjectName("wiringScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._content = QWidget()
        self._content.setObjectName("wiringContent")
        self._cl = QVBoxLayout(self._content)
        self._cl.setContentsMargins(12, 10, 12, 8)
        self._cl.setSpacing(7)
        self._scroll.setWidget(self._content)
        root.addWidget(self._scroll, 1)

        # Header | ZH: 标题与目标
        head = QHBoxLayout()
        self.title_label = QLabel(_tr("ui.wiring.title"))
        self.title_label.setObjectName("heading")
        head.addWidget(self.title_label, 0)
        head.addStretch(1)
        self.presets_btn = QPushButton(_tr("ui.wiring.presets.manage"))
        self.presets_btn.setObjectName("wiringPresetManagerBtn")
        head.addWidget(self.presets_btn)
        self._cl.addLayout(head)
        self.target_bar = QWidget()
        self.target_flow = FlowLayout(self.target_bar, margin=0, spacing=6)
        self.target_caption = QLabel(_tr("ui.wiring.target.label"))
        self.target_combo = QComboBox()
        self.target_combo.setObjectName("wiringTargetCombo")
        self.target_combo.setMinimumWidth(190)
        self.load_applied_btn = QPushButton(_tr("ui.wiring.target.load_applied"))
        self.load_applied_btn.setObjectName("wiringLoadAppliedBtn")
        self.adopt_btn = QPushButton(_tr("ui.wiring.target.adopt"))
        self.adopt_btn.setObjectName("wiringAdoptBtn")
        for w in (self.target_caption, self.target_combo, self.load_applied_btn, self.adopt_btn):
            self.target_flow.addWidget(w)
        self._cl.addWidget(self.target_bar)
        self.applied_label = QLabel("")
        self.applied_label.setObjectName("wiringAppliedLabel")
        self.applied_label.setWordWrap(True)
        self._cl.addWidget(self.applied_label)
        self.notice_label = QLabel("")
        self.notice_label.setObjectName("wiringNoticeLabel")
        self.notice_label.setWordWrap(True)
        self._cl.addWidget(self.notice_label)

        # Quick actions | ZH: 快速操作
        self.quick_bar = QWidget()
        self.quick_flow = FlowLayout(self.quick_bar, margin=0, spacing=6)
        self.btn_default = QPushButton(_tr("ui.wiring.action.default_order"))
        self.btn_row_rev = QPushButton(_tr("ui.wiring.action.row_reverse"))
        self.btn_col_rev = QPushButton(_tr("ui.wiring.action.col_reverse"))
        self.btn_swap = QPushButton(_tr("ui.wiring.action.swap_pair"))
        self.btn_paste_row = QPushButton(_tr("ui.wiring.action.paste_row"))
        self.btn_paste_col = QPushButton(_tr("ui.wiring.action.paste_col"))
        self.btn_undo = QPushButton(_tr("ui.wiring.action.undo"))
        self.btn_redo = QPushButton(_tr("ui.wiring.action.redo"))
        self.btn_reset = QPushButton(_tr("ui.wiring.action.reset"))
        self.btn_rotate = QPushButton(_tr("ui.wiring.action.rotate"))
        self.btn_mirror = QPushButton(_tr("ui.wiring.action.mirror"))
        self.btn_pose_reset = QPushButton(_tr("ui.wiring.action.pose_reset"))
        self.btn_electrical = QPushButton(_tr("ui.wiring.action.electrical"))
        self.btn_gesture = QPushButton(_tr("ui.wiring.action.gesture"))
        self.btn_press = QPushButton(_tr("ui.wiring.action.press"))
        self.btn_import_csv = QPushButton(_tr("ui.wiring.action.import_csv"))
        self.btn_export_csv = QPushButton(_tr("ui.wiring.action.export_csv"))
        self.pin_source_caption = QLabel(_tr("ui.wiring.field.pin_source"))
        self.pin_source_combo = QComboBox()
        self.pin_source_combo.setObjectName("wiringPinSourceCombo")
        self.pin_source_combo.addItem(_tr("ui.wiring.pin_source.logical"), "logical_first")
        self.pin_source_combo.addItem(_tr("ui.wiring.pin_source.electrical"), "electrical_pin_continuous")
        self.quick_widgets = [self.btn_default, self.btn_row_rev, self.btn_col_rev, self.btn_swap,
                              self.btn_paste_row, self.btn_paste_col, self.btn_undo, self.btn_redo,
                              self.btn_reset, self.btn_rotate, self.btn_mirror, self.btn_pose_reset,
                              self.btn_electrical, self.btn_gesture, self.btn_press,
                              self.btn_import_csv, self.btn_export_csv,
                              self.pin_source_caption, self.pin_source_combo]
        for w in self.quick_widgets:
            self.quick_flow.addWidget(w)
        self._cl.addWidget(self.quick_bar)

        # Board strip | ZH: 板卡与样片尺寸
        self.size_bar = QWidget()
        self.size_flow = FlowLayout(self.size_bar, margin=0, spacing=6)
        self.board_info_label = QLabel("")
        self.board_info_label.setObjectName("wiringBoardInfo")
        self.sensor_caption = QLabel(_tr("ui.wiring.size.caption"))
        self.sensor_rows_spin = QSpinBox()
        self.sensor_rows_spin.setObjectName("wiringSensorRowsSpin")
        self.sensor_cols_spin = QSpinBox()
        self.sensor_cols_spin.setObjectName("wiringSensorColsSpin")
        self.size_x = QLabel("×")
        self.capacity_label = QLabel("")
        self.capacity_label.setObjectName("small")
        self.confirm_unused_btn = QPushButton(_tr("ui.wiring.unused.confirm"))
        self.confirm_unused_btn.setObjectName("wiringConfirmUnusedBtn")
        for w in (self.board_info_label, self.sensor_caption, self.sensor_rows_spin, self.size_x,
                  self.sensor_cols_spin, self.capacity_label, self.confirm_unused_btn):
            self.size_flow.addWidget(w)
        self._cl.addWidget(self.size_bar)
        self.unused_label = QLabel("")
        self.unused_label.setObjectName("wiringUnusedLabel")
        self.unused_label.setWordWrap(True)
        self.unused_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._cl.addWidget(self.unused_label)

        # Body: wire table + preview | ZH: 接线表 + 预览（窄窗为两页）
        self._body = QWidget()
        self._body_grid = QGridLayout(self._body)
        self._body_grid.setContentsMargins(0, 0, 0, 0)
        self._body_grid.setHorizontalSpacing(8)
        self._body_grid.setVerticalSpacing(0)
        self.table_panel = self._build_table_panel()
        self.preview_panel = self._build_preview_panel()
        self.tabs = QTabWidget()
        self.tabs.setObjectName("wiringTabs")
        self.tabs.setDocumentMode(True)
        self._tabs_attached = False
        self._body_grid.addWidget(self.table_panel, 0, 0)
        self._body_grid.addWidget(self.preview_panel, 0, 1)
        self._body_grid.setColumnStretch(0, 6)
        self._body_grid.setColumnStretch(1, 5)
        self._cl.addWidget(self._body, 1)

        # Review | ZH: 差异与校验
        self.review_title = QLabel(_tr("ui.wiring.review.title"))
        self.review_title.setObjectName("small")
        self._cl.addWidget(self.review_title)
        self.review_text = QPlainTextEdit()
        self.review_text.setObjectName("wiringReviewText")
        self.review_text.setReadOnly(True)
        self.review_text.setMaximumHeight(96)
        self.review_text.setMinimumHeight(48)
        self._cl.addWidget(self.review_text)

        # Bottom bar (always visible) | ZH: 底部操作栏（始终可见）
        self.bottom_bar = QWidget()
        self.bottom_bar.setObjectName("wiringBottomBar")
        self.bottom_bar.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        bl = QHBoxLayout(self.bottom_bar)
        bl.setContentsMargins(12, 7, 12, 9)
        bl.setSpacing(8)
        self.status_label = QLabel("")
        self.status_label.setObjectName("wiringStatusLabel")
        self.status_label.setWordWrap(True)
        self.status_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bl.addWidget(self.status_label, 1)
        self.cancel_btn = QPushButton(_tr("ui.wiring.common.cancel"))
        self.cancel_btn.setObjectName("wiringCancelBtn")
        self.save_preset_btn = QPushButton(_tr("ui.wiring.action.save_preset"))
        self.save_preset_btn.setObjectName("wiringSavePresetBtn")
        self.apply_btn = QPushButton(_tr("ui.wiring.action.apply"))
        self.apply_btn.setObjectName("wiringApplyBtn")
        self.apply_btn.setProperty("primary", True)
        bl.addWidget(self.cancel_btn)
        bl.addWidget(self.save_preset_btn)
        bl.addWidget(self.apply_btn)
        root.addWidget(self.bottom_bar)

        # Wiring | ZH: 信号连接
        self.target_combo.currentIndexChanged.connect(self._on_target_changed)
        self.load_applied_btn.clicked.connect(self.load_applied_into_draft)
        self.adopt_btn.clicked.connect(self.adopt_draft_for_target)
        self.presets_btn.clicked.connect(self.open_preset_manager)
        self.btn_default.clicked.connect(lambda: self._act("logical_first"))
        self.btn_row_rev.clicked.connect(self._on_reverse_rows)
        self.btn_col_rev.clicked.connect(self._on_reverse_cols)
        self.btn_swap.clicked.connect(self.open_swap_dialog)
        self.btn_paste_row.clicked.connect(lambda: self.open_paste_dialog("row"))
        self.btn_paste_col.clicked.connect(lambda: self.open_paste_dialog("col"))
        self.btn_undo.clicked.connect(self.undo)
        self.btn_redo.clicked.connect(self.redo)
        self.btn_reset.clicked.connect(self.reset_default)
        self.btn_rotate.clicked.connect(self.rotate_cw)
        self.btn_mirror.clicked.connect(self.mirror_horizontal)
        self.btn_pose_reset.clicked.connect(self.reset_pose)
        self.btn_electrical.clicked.connect(self.open_electrical_dialog)
        self.btn_gesture.clicked.connect(self._on_gesture_clicked)
        self.btn_press.clicked.connect(self.open_press_check)
        self.btn_import_csv.clicked.connect(self._on_import_csv_clicked)
        self.btn_export_csv.clicked.connect(self._on_export_csv_clicked)
        self.pin_source_combo.currentIndexChanged.connect(self._on_pin_source_changed)
        self.sensor_rows_spin.valueChanged.connect(self._on_size_spin_changed)
        self.sensor_cols_spin.valueChanged.connect(self._on_size_spin_changed)
        self.confirm_unused_btn.clicked.connect(self.confirm_unused_list)
        self.cancel_btn.clicked.connect(self._on_cancel_clicked)
        self.save_preset_btn.clicked.connect(self._on_save_preset_clicked)
        self.apply_btn.clicked.connect(lambda: self.apply_to_board())
        self.grid.cellClicked.connect(self._on_grid_clicked)
        self.grid.cellHovered.connect(self._on_grid_hover)
        self.grid.hoverLeft.connect(self._on_grid_hover_left)
        self.table.itemSelectionChanged.connect(self._on_table_selection)
        self.filter_combo.currentIndexChanged.connect(self._on_view_option_changed)
        self.sort_combo.currentIndexChanged.connect(self._on_view_option_changed)
        self.jump_btn.clicked.connect(self.jump_to)
        self.jump_edit.returnPressed.connect(self.jump_to)
        self.preview_mode_combo.currentIndexChanged.connect(self._on_preview_mode_changed)

    def _build_table_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("wiringTablePanel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        bar = QWidget()
        flow = FlowLayout(bar, margin=0, spacing=5)
        self.filter_caption = QLabel(_tr("ui.wiring.filter.label"))
        self.filter_combo = QComboBox()
        self.filter_combo.setObjectName("wiringFilterCombo")
        self.filter_combo.addItem(_tr("ui.wiring.filter.all"), "all")
        self.filter_combo.addItem(_tr("ui.wiring.group.row"), "row")
        self.filter_combo.addItem(_tr("ui.wiring.group.col"), "col")
        self.sort_caption = QLabel(_tr("ui.wiring.sort.label"))
        self.sort_combo = QComboBox()
        self.sort_combo.setObjectName("wiringSortCombo")
        self.sort_combo.addItem(_tr("ui.wiring.sort.channel"), "channel")
        self.sort_combo.addItem(_tr("ui.wiring.sort.pin"), "pin")
        self.jump_caption = QLabel(_tr("ui.wiring.jump.label"))
        self.jump_edit = QLineEdit()
        self.jump_edit.setObjectName("wiringJumpEdit")
        self.jump_edit.setPlaceholderText(_tr("ui.wiring.jump.placeholder"))
        self.jump_edit.setMaximumWidth(150)
        self.jump_btn = QPushButton(_tr("ui.wiring.jump.go"))
        self.jump_btn.setObjectName("wiringJumpBtn")
        for w in (self.filter_caption, self.filter_combo, self.sort_caption, self.sort_combo,
                  self.jump_caption, self.jump_edit, self.jump_btn):
            flow.addWidget(w)
        lay.addWidget(bar)
        self.table = QTableWidget(0, 6)
        self.table.setObjectName("wiringWireTable")
        self.table.setHorizontalHeaderLabels([_tr("ui.wiring.table.channel"), _tr("ui.wiring.table.connector_pin"),
                                              _tr("ui.wiring.table.p_port"), _tr("ui.wiring.table.target"),
                                              _tr("ui.wiring.table.wire_name"), _tr("ui.wiring.table.status")])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setWordWrap(False)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(4, QHeaderView.Stretch)
        hh.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(250)
        self.table.installEventFilter(self)
        lay.addWidget(self.table, 1)
        self.table_hint = QLabel(_tr("ui.wiring.table.hint"))
        self.table_hint.setObjectName("small")
        self.table_hint.setWordWrap(True)
        lay.addWidget(self.table_hint)
        return panel

    def _build_preview_panel(self) -> QWidget:
        panel = QWidget()
        panel.setObjectName("wiringPreviewPanel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        bar = QWidget()
        flow = FlowLayout(bar, margin=0, spacing=5)
        self.preview_caption = QLabel(_tr("ui.wiring.preview.title"))
        self.preview_mode_combo = QComboBox()
        self.preview_mode_combo.setObjectName("wiringPreviewMode")
        self.preview_mode_combo.addItem(_tr("ui.wiring.preview.mode_sensor"), "sensor")
        self.preview_mode_combo.addItem(_tr("ui.wiring.preview.mode_board"), "board")
        for w in (self.preview_caption, self.preview_mode_combo):
            flow.addWidget(w)
        lay.addWidget(bar)
        self.preview_source_label = QLabel("")
        self.preview_source_label.setObjectName("wiringPreviewSource")
        self.preview_source_label.setWordWrap(True)
        self.preview_source_label.setObjectName("small")
        lay.addWidget(self.preview_source_label)
        self.grid = SensorGridPreview()
        self.grid.setObjectName("wiringGrid")
        self.grid.setMinimumHeight(260)
        lay.addWidget(self.grid, 1)
        self.selected_label = QLabel(_tr("ui.wiring.preview.select_hint"))
        self.selected_label.setObjectName("wiringSelectedLabel")
        self.selected_label.setWordWrap(True)
        lay.addWidget(self.selected_label)
        self.hover_label = QLabel(_tr("ui.wiring.preview.hover_hint"))
        self.hover_label.setObjectName("wiringHoverLabel")
        self.hover_label.setWordWrap(True)
        self.hover_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.hover_label)
        self.lookup_label = QLabel("")
        self.lookup_label.setObjectName("wiringLookupLabel")
        self.lookup_label.setWordWrap(True)
        self.lookup_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.lookup_label)
        return panel

    # ------------------------------------------------------------------ lifecycle / targets
    def _setup_targets(self):
        self._updating = True
        self.target_combo.clear()
        self._targets = list(self.host.boards())
        self._template_boards = list(self.host.template_boards()) if not self._targets else []
        if self._targets:
            cur = self.host.current_target_key()
            if cur is None:
                self.target_combo.addItem(_tr("ui.wiring.target.none"), None)
            for b in self._targets:
                self.target_combo.addItem(b.display_name(), b.key)
            self._target_key = cur
            idx = self.target_combo.findData(cur)
            if idx >= 0:
                self.target_combo.setCurrentIndex(idx)
            else:
                self._target_key = None
                self.target_combo.setCurrentIndex(0)
        else:
            for f in self._template_boards:
                self.target_combo.addItem(_tr("ui.wiring.target.template", label=f.label, rows=f.rows, cols=f.cols),
                                          "__template__:" + f.board_id)
            self.target_combo.setCurrentIndex(0)
            self._template_key = str(self.target_combo.currentData())
            self._target_key = None
        self._updating = False

    def _template_facts(self) -> WM.BoardFacts:
        if self._template_boards:
            for f in self._template_boards:
                if "__template__:" + f.board_id == self._template_key:
                    return f
            return self._template_boards[0]
        return WM.L1_FACTS

    def current_target(self) -> WiringTarget | None:
        if not self._target_key:
            return None
        for b in self._targets:
            if b.key == self._target_key:
                return b
        return None

    def _init_draft(self, draft: MappingDraft | None):
        target = self.current_target()
        self._reset_gesture_state()
        if draft is not None:
            self.draft = draft
            self._draft_target_key = target.key if target else None
            self._draft_source_label = _tr("ui.wiring.source.supplied")
            self._selected_lines = []
            self._last_valid_map = None
            return
        self.draft, self._draft_source_label = self._new_draft_for_target()
        self._draft_target_key = target.key if target is not None else None
        self._selected_lines = []
        self._last_valid_map = None
        self._last_valid_key = ()

    def _template_revision(self, facts: WM.BoardFacts) -> str | None:
        "ZH: 模板编辑时允许按已核对的第一适用修订使用电气脚模板（L1=V1-mini，SIM32=virtual）。 EN: Template editing may use electrical-pin templates with the first qualified revision (L1=V1-mini, SIM32=virtual)."
        revs = list(getattr(facts, "qualified_revisions", ()) or ())
        return str(revs[0]) if revs else None

    def _default_base_map(self, target: WiringTarget | None, facts: WM.BoardFacts) -> WiringMap:
        "ZH: 当前目标无已应用映射时的默认基线：目标声明了样片尺寸则按板端逻辑前 N 路（其余确认未接），否则全尺寸恒等。 EN: Default baseline when no mapping is applied: logical first-N when the target declares a sensor size (rest confirmed unused), else full-size identity."
        sr = int(target.sensor_rows) if (target is not None and target.sensor_rows) else int(facts.rows)
        sc = int(target.sensor_cols) if (target is not None and target.sensor_cols) else int(facts.cols)
        if (sr, sc) == (int(facts.rows), int(facts.cols)):
            return WiringMap.identity(board=facts, source="default_identity")
        return WiringMap.logical_first(facts, sr, sc, source="default_template")

    def _new_draft_for_target(self) -> tuple:
        "ZH: 为当前目标（或模板）构造草稿：已应用映射优先；否则按目标样片尺寸生成默认顺序（9×9 用逻辑前 9 路，12×12 用恒等）。 EN: Build a draft for the current target (or template): applied mapping wins; otherwise default order honoring declared sensor size (logical first-9 for 9×9, identity for 12×12)."
        target = self.current_target()
        if target is not None:
            facts = target.facts()
            base = self.host.applied_map(target)
            if base is not None and (base.board_rows, base.board_cols) == (facts.rows, facts.cols):
                return (MappingDraft(facts, base=base, board_revision=target.revision or base.board_revision),
                        _tr("ui.wiring.source.current_applied"))
            try:
                dm = self._default_base_map(target, facts)
                src = (_tr("ui.wiring.source.default_identity")
                       if (dm.sensor_rows, dm.sensor_cols) == (facts.rows, facts.cols)
                       else _tr("ui.wiring.source.default_order"))
                return (MappingDraft(facts, base=dm, board_revision=target.revision), src)
            except Exception:
                return (MappingDraft(facts, board_revision=target.revision), _tr("ui.wiring.source.default_identity"))
        facts = self._template_facts()
        return (MappingDraft(facts, board_revision=self._template_revision(facts)),
                _tr("ui.wiring.source.template", label=facts.label))

    def _compat_target_for_template(self, facts: WM.BoardFacts) -> dict:
        "ZH: 模板模式下与预设做兼容性核对的目标字典（按已核对修订；不限制样片尺寸）。 EN: Target dict for preset compatibility in template mode (verified revision; no sensor-size constraint)."
        d = facts.to_dict()
        d["revision"] = self._template_revision(facts)
        d["sensor_rows"] = None
        d["sensor_cols"] = None
        return d

    def _reset_gesture_state(self):
        "ZH: 清除划线来源/确认标记（切换草稿、载入预设、取消、换目标时调用）。 EN: Clear swipe-source and confirmation marks (draft load, preset, cancel, target switch)."
        self._gesture_draft = False
        self._gesture_clean = False
        self._gesture_confirmed = None
        self._gesture_confirmed_fp = ""
        self._gesture_loaded_fp = ""

    @property
    def gesture_confirmed(self) -> bool:
        "ZH: 当前草稿是否带有有效的已核对划线标记。 EN: Whether the current draft carries a valid confirmed-swipe mark."
        return bool(self._gesture_confirmed and self._gesture_clean)

    def _is_gesture_confirmed_for(self, fingerprint: str) -> bool:
        """ZH: 该映射指纹是否与已核对划线标记一致。 EN: Whether a mapping fingerprint matches the confirmed-swipe mark."""
        return bool(self._gesture_confirmed and self._gesture_clean
                    and str(self._gesture_confirmed.get("mapping_fingerprint") or "") == str(fingerprint))

    def clear_gesture_confirmation(self):
        "ZH: 撤销划线候选确认标记与来源（取消/手工编辑/向导中止时由宿主或编辑器调用）。 EN: Revoke the swipe-candidate confirmation mark/source (cancel, manual edit, wizard abort)."
        self._reset_gesture_state()
        return True

    def mark_gesture_confirmed(self, candidate: Any = None) -> bool:
        """ZH: 向导独立核对并由用户确认后，由宿主/向导调用，把当前草稿标记为“该已核对划线候选”。
        只有该标记有效且无人手工改动时，嵌套选接线的 swipe 模式才返回 source=swipe、confirmed=True；
        候选不一致或草稿已被手工编辑则拒绝并清除标记。
        EN: Called by the host/wizard after the independent check and explicit user confirmation to mark
        the current draft as that verified swipe candidate.  Only with a valid mark and no manual edits may
        nested pick (swipe) return source=swipe, confirmed=True; mismatch or manual edits reject and clear."""
        self._gesture_confirmed = None
        self._gesture_confirmed_fp = ""
        if not self._gesture_draft:
            self.last_error = _tr("ui.wiring.pick.no_candidate")
            return False
        if candidate is None and not self._gesture_clean:
            self.last_error = _tr("ui.wiring.pick.no_candidate")
            return False
        try:
            m = self._build_apply_map()
        except Exception as exc:
            self.last_error = _tr("ui.wiring.pick.invalid", _0=str(exc))
            return False
        fp = m.fingerprint()
        cand_fp = ""
        if candidate is not None:
            try:
                cm = WM.mapping_from_gesture_candidate(candidate, board=self.draft.board,
                                                        confirm_unused=True, source="gesture")
            except WM.WiringError as exc:
                self.last_error = str(exc)
                return False
            cm_fp = cm.fingerprint()
            loaded_fp = str(getattr(self, "_gesture_loaded_fp", "") or "")
            if cm_fp != fp and not (self._gesture_clean and loaded_fp and cm_fp == loaded_fp):
                self.last_error = _tr("ui.wiring.pick.no_candidate")
                return False
            if callable(getattr(candidate, "fingerprint", None)):
                try:
                    cand_fp = str(candidate.fingerprint())
                except Exception:
                    cand_fp = ""
            elif isinstance(candidate, dict):
                cand_fp = str(candidate.get("fingerprint") or "")
            self._gesture_clean = True
        self._gesture_confirmed = {"mapping_fingerprint": fp, "candidate_fingerprint": cand_fp,
                                   "target_key": (self.current_target().key if self.current_target() is not None else None)}
        self._gesture_confirmed_fp = fp
        self.last_error = ""
        return True

    def _on_target_changed(self, index: int):
        if self._updating or index < 0:
            return
        self._reset_gesture_state()
        data = self.target_combo.itemData(index)
        if isinstance(data, str) and data.startswith("__template__:"):
            # Template switch: templates are not applied to any board; reset draft to fresh template identity.
            self._template_key = data
            facts = self._template_facts()
            self._target_key = None
            self.draft = MappingDraft(facts, board_revision=self._template_revision(facts))
            self._draft_source_label = _tr("ui.wiring.source.template", label=facts.label)
            self._draft_target_key = None
            self._selected_lines = []
            self._last_valid_map = None
            self._after_draft_change()
            return
        self._target_key = data if data else None
        # IMPORTANT: no auto-apply, no auto-load of target's applied map, no draft rewrite. | ZH: 切换目标绝不自动应用/套用草稿
        self._refresh_all()

    def adopt_draft_for_target(self):
        "ZH: 明确把当前草稿指定给当前目标板（切换目标后需显式确认；仍会做完整兼容与校验）。 EN: Explicitly associate the current draft with the current target (required after switching target; full validation still applies)."
        target = self.current_target()
        if target is None:
            return False
        self._draft_target_key = target.key
        self._draft_source_label = _tr("ui.wiring.source.draft")
        self._reset_gesture_state()
        self._refresh_all()
        return True

    def load_applied_into_draft(self):
        "ZH: 将当前目标已应用的映射载入草稿（放弃草稿编辑；不改变已应用映射）。 EN: Load the current target's applied mapping into the draft (discards draft edits; does not change applied mapping)."
        target = self.current_target()
        if target is None:
            return False
        self.draft, self._draft_source_label = self._new_draft_for_target()
        self._draft_target_key = target.key
        self._reset_gesture_state()
        self._selected_lines = []
        self._last_valid_map = None
        self._after_draft_change()
        return True

    def _on_size_spin_changed(self, *_):
        if self._updating:
            return
        sr, sc = int(self.sensor_rows_spin.value()), int(self.sensor_cols_spin.value())
        try:
            res = self.draft.set_sensor_size(sr, sc)
        except WiringError as exc:
            self._show_error(str(exc))
            self._refresh_all()
            return
        if res.get("invalidated"):
            self._show_error(_tr("ui.wiring.size.invalidated", n=res["invalidated"]))
        else:
            self._show_error("")
        self._after_draft_change()

    def _on_pin_source_changed(self, *_):
        if self._updating:
            return
        kind = str(self.pin_source_combo.currentData() or "logical_first")
        try:
            self.apply_template(kind)
        except WiringError:
            pass
        self._refresh_all()

    def confirm_unused_list(self):
        "ZH: 一次确认当前未接清单（不逐根弹窗）；确认后未接项方可保存/应用。 EN: Confirm the unused list in one action (no per-line dialogs); unused lines must be confirmed before saving/applying."
        if self.draft.unused_summary()["unused_count"] <= 0:
            return False
        self.draft.unused_confirmed = True
        self._draft_source_label = self._draft_source_label
        self._after_draft_change()
        return True

    def _apply_responsive(self, force: bool = False):
        if not hasattr(self, "tabs") or not hasattr(self, "_body_grid"):
            return
        compact = self.width() < self._COMPACT_WIDTH
        if not force and compact == self._compact:
            return
        self._compact = compact
        if compact:
            if not self._tabs_attached:
                for w in (self.table_panel, self.preview_panel):
                    self._body_grid.removeWidget(w)
                self.tabs.addTab(self.table_panel, _tr("ui.wiring.tab.table"))
                self.tabs.addTab(self.preview_panel, _tr("ui.wiring.tab.preview"))
                self._body_grid.addWidget(self.tabs, 0, 0, 1, 2)
                self._tabs_attached = True
            self._body_grid.setColumnStretch(0, 1)
            self._body_grid.setColumnStretch(1, 0)
            self.tabs.show()
            self._body.setMinimumHeight(400)
            # ZH: 窄窗两页由 QTabWidget 自行管理可见性（只显示当前页）；不要对两个页面都调用 show()，
            # 否则非当前页会覆盖在当前页之上（观测到的几何重叠/两页同时可见）。
            # EN: In narrow two-tab mode QTabWidget owns page visibility (current page only); do not
            # show() both pages or the non-current page overlays the current one (observed overlap).
            cur = self.tabs.currentIndex()
            self.tabs.setCurrentIndex(cur if cur >= 0 else 0)
        else:
            if self._tabs_attached:
                for w in (self.preview_panel, self.table_panel):
                    idx = self.tabs.indexOf(w)
                    if idx >= 0:
                        self.tabs.removeTab(idx)
                self._body_grid.removeWidget(self.tabs)
                self._tabs_attached = False
                self._body_grid.addWidget(self.table_panel, 0, 0)
                self._body_grid.addWidget(self.preview_panel, 0, 1)
            self.tabs.hide()
            self._body_grid.setColumnStretch(0, 6)
            self._body_grid.setColumnStretch(1, 5)
            self._body.setMinimumHeight(340)
            self.table_panel.show()
            self.preview_panel.show()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_responsive()

    def eventFilter(self, obj, event):
        if obj is self.table and event.type() == QEvent.KeyPress and hasattr(self, "draft"):
            if event.matches(QKeySequence.Paste):
                self._paste_from_clipboard()
                return True
        return super().eventFilter(obj, event)

    def _paste_from_clipboard(self):
        cb = QApplication.clipboard()
        text = cb.text() if cb is not None else ""
        group = "row"
        if self._selected_lines:
            group = self._selected_lines[0][0]
        elif self._target_key:
            group = "row"
        self.open_paste_dialog(group, initial_text=text)

    # ------------------------------------------------------------------ text / theme
    def _apply_texts(self):
        self.title_label.setText(_tr("ui.wiring.title"))
        if self.profile_pick:
            self.title_label.setText(_tr("ui.wiring.pick.title"))
        self.presets_btn.setText(_tr("ui.wiring.presets.manage"))
        self.target_caption.setText(_tr("ui.wiring.target.label"))
        self.load_applied_btn.setText(_tr("ui.wiring.target.load_applied"))
        self.adopt_btn.setText(_tr("ui.wiring.target.adopt"))
        self.btn_default.setText(_tr("ui.wiring.action.default_order"))
        self.btn_row_rev.setText(_tr("ui.wiring.action.row_reverse"))
        self.btn_col_rev.setText(_tr("ui.wiring.action.col_reverse"))
        self.btn_swap.setText(_tr("ui.wiring.action.swap_pair"))
        self.btn_paste_row.setText(_tr("ui.wiring.action.paste_row"))
        self.btn_paste_col.setText(_tr("ui.wiring.action.paste_col"))
        self.btn_undo.setText(_tr("ui.wiring.action.undo"))
        self.btn_redo.setText(_tr("ui.wiring.action.redo"))
        self.btn_reset.setText(_tr("ui.wiring.action.reset"))
        self.btn_rotate.setText(_tr("ui.wiring.action.rotate"))
        self.btn_mirror.setText(_tr("ui.wiring.action.mirror"))
        self.btn_pose_reset.setText(_tr("ui.wiring.action.pose_reset"))
        self.btn_electrical.setText(_tr("ui.wiring.action.electrical"))
        self.btn_gesture.setText(_tr("ui.wiring.action.gesture"))
        self.btn_press.setText(_tr("ui.wiring.action.press"))
        self.btn_import_csv.setText(_tr("ui.wiring.action.import_csv"))
        self.btn_export_csv.setText(_tr("ui.wiring.action.export_csv"))
        self.pin_source_caption.setText(_tr("ui.wiring.field.pin_source"))
        self.pin_source_combo.setItemText(0, _tr("ui.wiring.pin_source.logical"))
        self.pin_source_combo.setItemText(1, _tr("ui.wiring.pin_source.electrical"))
        self.sensor_caption.setText(_tr("ui.wiring.size.caption"))
        self.confirm_unused_btn.setText(_tr("ui.wiring.unused.confirm"))
        self.filter_caption.setText(_tr("ui.wiring.filter.label"))
        self.filter_combo.setItemText(0, _tr("ui.wiring.filter.all"))
        self.filter_combo.setItemText(1, _tr("ui.wiring.group.row"))
        self.filter_combo.setItemText(2, _tr("ui.wiring.group.col"))
        self.sort_caption.setText(_tr("ui.wiring.sort.label"))
        self.sort_combo.setItemText(0, _tr("ui.wiring.sort.channel"))
        self.sort_combo.setItemText(1, _tr("ui.wiring.sort.pin"))
        self.jump_caption.setText(_tr("ui.wiring.jump.label"))
        self.jump_edit.setPlaceholderText(_tr("ui.wiring.jump.placeholder"))
        self.jump_btn.setText(_tr("ui.wiring.jump.go"))
        self.table.setHorizontalHeaderLabels([_tr("ui.wiring.table.channel"), _tr("ui.wiring.table.connector_pin"),
                                              _tr("ui.wiring.table.p_port"), _tr("ui.wiring.table.target"),
                                              _tr("ui.wiring.table.wire_name"), _tr("ui.wiring.table.status")])
        self.table_hint.setText(_tr("ui.wiring.table.hint"))
        self.preview_caption.setText(_tr("ui.wiring.preview.title"))
        self.preview_mode_combo.setItemText(0, _tr("ui.wiring.preview.mode_sensor"))
        self.preview_mode_combo.setItemText(1, _tr("ui.wiring.preview.mode_board"))
        self.review_title.setText(_tr("ui.wiring.review.title"))
        self.cancel_btn.setText(_tr("ui.wiring.common.cancel"))
        self.save_preset_btn.setText(_tr("ui.wiring.action.save_preset"))
        self.apply_btn.setText(_tr("ui.wiring.action.apply"))
        if getattr(self, "profile_use_btn", None) is not None:
            self.profile_use_btn.setText(_tr("ui.wiring.pick.use"))
        self.selected_label.setText(_tr("ui.wiring.preview.select_hint"))
        self.hover_label.setText(_tr("ui.wiring.preview.hover_hint"))
        self.grid._empty_text = _tr("ui.wiring.preview.empty")
        self.target_combo.setItemText(0, self.target_combo.itemText(0)) if self.target_combo.count() == 0 else None
        self._apply_responsive(force=True)
        if self._tabs_attached:
            self.tabs.setTabText(0, _tr("ui.wiring.tab.table"))
            self.tabs.setTabText(1, _tr("ui.wiring.tab.preview"))

    def retranslate_ui(self):
        "ZH: 语言切换后即时重译编辑器静态文本并刷新表格/校验（宿主可调用）。 EN: Re-translate static editor texts and refresh table/lint after a language switch (callable by host)."
        self._apply_texts()
        self._refresh_all()

    def apply_theme(self, colors: Mapping | None = None, font_scale: int = 100):
        "ZH: 独立使用/截图时应用主题与字号（嵌入主窗口时跟随应用样式）；网格同步调色板。 EN: Apply theme/font scale for standalone/screenshot use (embedded mode follows the app stylesheet); grid palette is synced."
        if colors:
            self._colors = dict(DEFAULT_COLORS)
            for k in DEFAULT_COLORS:
                if k in colors:
                    self._colors[k] = colors[k]
        self._font_scale = int(font_scale or 100)
        try:
            from . import theme as _theme
            _theme.apply_stylesheet(self, self._colors, font_scale=self._font_scale)
        except Exception:
            pass
        self.grid.set_colors(self._colors)
        self.grid.set_font_scale(self._font_scale)
        self._refresh_all()

    # ------------------------------------------------------------------ refresh pipeline
    def _compute_lint(self) -> LintReport:
        target = self.current_target()
        if target is not None:
            facts = target.facts()
            # ZH: 板卡协议 profile 仅对声明了 profile 的板（如 SIM32 32x32_interleaved）有意义；
            # 宿主可能把当前传感器样片 ID 放在 target.profile_id（12 集成），L1 无协议 profile 时
            # 不应据此报 profile_mismatch。只有草稿/板卡自身声明了协议 profile 才传递目标 profile 做核对。
            # EN: The protocol profile only applies to boards that declare one (SIM32 32x32_interleaved);
            # a host may put the sensor profile id in target.profile_id (task 12). For boards without a
            # protocol profile (L1) that must not raise profile_mismatch, so only pass target profile when
            # the draft/board itself declares one.
            has_proto_profile = self.draft.board.profile_id is not None
            # ZH: 选接线模式下样片尺寸由草稿决定（新建样片可不同于本板已应用/当前档案尺寸），
            # 不把当前目标的样片尺寸当作硬约束；正常编辑模式仍做目标样片尺寸核对。
            # EN: In profile-pick mode the draft defines the new sensor size (it may differ from the
            # board's current applied/profile size), so the target's sensor size is not a hard constraint;
            # normal editing still checks target sensor size.
            t_sr = None if self.profile_pick else target.sensor_rows
            t_sc = None if self.profile_pick else target.sensor_cols
            return self.draft.lint(target_board=facts, target_revision=target.revision,
                                   target_profile_id=(target.profile_id if has_proto_profile else None),
                                   target_profile_rev=(target.profile_rev if has_proto_profile else None),
                                   target_map_id=target.map_id, target_model=target.model,
                                   target_sensor_rows=t_sr, target_sensor_cols=t_sc)
        return self.draft.lint()

    def _diff_base(self):
        target = self.current_target()
        if target is not None:
            base = self.host.applied_map(target)
            if base is not None:
                return base
            facts = target.facts()
            try:
                return self._default_base_map(target, facts)
            except Exception:
                return None
        return None

    def _compute_diff(self) -> list:
        return self.draft.diff(self._diff_base())

    def _after_draft_change(self):
        # Manual edits / undo / templates invalidate any swipe-confirmation mark (P1 source provenance).
        # ZH: 手工编辑/撤销/模板会撤销划线确认标记，避免错误地以 swipe 来源返回。
        if self._gesture_confirmed is not None or self._gesture_clean:
            self._gesture_confirmed = None
            self._gesture_confirmed_fp = ""
            self._gesture_clean = False
        self._selected_lines = [ln for ln in self._selected_lines if 0 <= ln[1] < self.draft.dim(ln[0])]
        self._refresh_all()
        self.draftChanged.emit()

    def _refresh_all(self):
        self._updating = True
        try:
            self._lint_cache = self._compute_lint()
            self._diff_cache = self._compute_diff()
            self._build_row_lint()
            self._sync_size_controls()
            self._rebuild_table()
            self._update_texts_state()
            self._update_review()
            self._update_controls()
            self._update_preview()
            self._apply_selection_highlight()
        finally:
            self._updating = False

    def _build_row_lint(self):
        out: dict = {}
        for issue in self._lint_cache.issues:
            if issue.line is not None and issue.group in ("row", "col"):
                key = (issue.group, int(issue.line))
                out.setdefault(key, []).append(issue)
        self._row_lint = out

    def _sync_size_controls(self):
        cap_r = self.draft.board_cols if self.draft.axis_swap else self.draft.board_rows
        cap_c = self.draft.board_rows if self.draft.axis_swap else self.draft.board_cols
        self.sensor_rows_spin.setRange(1, max(1, cap_r))
        self.sensor_cols_spin.setRange(1, max(1, cap_c))
        self.sensor_rows_spin.setValue(int(self.draft.sensor_rows))
        self.sensor_cols_spin.setValue(int(self.draft.sensor_cols))
        self.capacity_label.setText(_tr("ui.wiring.size.capacity", rows=cap_r, cols=cap_c))

    def _filter_group(self) -> str:
        return str(self.filter_combo.currentData() or "all")

    def _sort_mode(self) -> str:
        return str(self.sort_combo.currentData() or "channel")

    def _ordered_models(self) -> list:
        flt = self._filter_group()
        facts = self.draft.board
        out = []
        for group in ("row", "col"):
            if flt != "all" and flt != group:
                continue
            dim = self.draft.dim(group)
            conn = facts.connector(group)
            entries = list(range(dim))
            if self._sort_mode() == "pin":
                def key(i):
                    if conn.pin_known and len(conn.pins) == dim:
                        return (0, int(conn.pins[i]), i)
                    if conn.p_known and len(conn.p_ports) == dim and conn.p_ports[i] is not None:
                        return (1, int(conn.p_ports[i]), i)
                    return (2, i, i)
                entries.sort(key=key)
            out.extend((group, i) for i in entries)
        return out

    def _target_combo_label(self, group: str, value) -> str:
        if value == UNDETERMINED:
            return _tr("ui.wiring.state.undetermined")
        if value is None:
            return _tr("ui.wiring.state.unused")
        return WM.sensor_line_label(group, int(value), self.draft.axis_swap)

    @staticmethod
    def _encode_combo_value(v):
        if v == UNDETERMINED:
            return "__undetermined__"
        if v is None:
            return "__unused__"
        return int(v)

    @staticmethod
    def _decode_combo_value(v):
        if v == "__undetermined__":
            return UNDETERMINED
        if v == "__unused__":
            return None
        try:
            return int(v)
        except Exception:
            return UNDETERMINED

    def _rebuild_table(self):
        old_updating = self._updating
        self._updating = True
        try:
            self.table.setUpdatesEnabled(False)
            self.table.clearContents()
            self._table_widgets = {}
            self._row_meta = {}
            models = self._ordered_models()
            self._row_models = models
            descs = {(d["group"], d["index"]): d for d in self.draft.line_descriptions()}
            self.table.setRowCount(len(models))
            for r, (group, idx) in enumerate(models):
                cap = self.draft.sensor_capacity(group)
                d = descs.get((group, idx), {})
                self._row_meta[(group, idx)] = d
                channel_item = QTableWidgetItem(str(d.get("channel", WM.line_label(group, idx))))
                channel_item.setToolTip(_tr("ui.wiring.table.channel_tip", where=WM.line_label(group, idx)))
                f = channel_item.font()
                f.setBold(True)
                channel_item.setFont(f)
                self.table.setItem(r, 0, channel_item)
                conn_name = d.get("connector") or "—"
                pin = d.get("pin")
                if pin is not None:
                    conn_txt = f"{conn_name} · {_tr('ui.wiring.table.pin', n=pin)}"
                else:
                    conn_txt = conn_name
                conn_item = QTableWidgetItem(conn_txt)
                conn_item.setToolTip(d.get("connector") or "")
                self.table.setItem(r, 1, conn_item)
                pp = d.get("p_port")
                pp_item = QTableWidgetItem("" if pp is None else f"P{int(pp)}")
                pp_item.setTextAlignment(Qt.AlignCenter)
                if pp is None:
                    pp_item.setToolTip(_tr("ui.wiring.table.p_port_unknown_tip"))
                self.table.setItem(r, 2, pp_item)
                # target combo | ZH: 目标下拉
                combo = QComboBox()
                combo.setObjectName(f"wiringTarget_{group}_{idx}")
                combo.setAccessibleName(_tr("ui.wiring.table.target_for", where=WM.line_label(group, idx)))
                for t in range(cap):
                    combo.addItem(WM.sensor_line_label(group, t, self.draft.axis_swap), t)
                combo.addItem(_tr("ui.wiring.state.unused"), "__unused__")
                combo.addItem(_tr("ui.wiring.state.undetermined"), "__undetermined__")
                cur_val = self.draft.targets(group)[idx]
                want = self._encode_combo_value(cur_val)
                for k in range(combo.count()):
                    if combo.itemData(k) == want:
                        combo.setCurrentIndex(k)
                        break
                combo.currentIndexChanged.connect(
                    lambda _i, g=group, ix=idx, cb=combo: self._on_target_combo(g, ix, cb))
                self.table.setCellWidget(r, 3, combo)
                # wire name edit | ZH: 自定义线名
                edit = QLineEdit()
                edit.setObjectName(f"wiringWireName_{group}_{idx}")
                edit.setText(str(d.get("wire_name") or ""))
                edit.setPlaceholderText("—")
                edit.setAccessibleName(_tr("ui.wiring.table.wire_name_for", where=WM.line_label(group, idx)))
                edit.editingFinished.connect(lambda g=group, ix=idx, e=edit: self._on_wire_name_finished(g, ix, e))
                self.table.setCellWidget(r, 4, edit)
                # status | ZH: 状态
                st_item = QTableWidgetItem(self._status_for(group, idx))
                st_item.setTextAlignment(Qt.AlignCenter)
                issues = self._row_lint.get((group, idx), [])
                if issues:
                    st_item.setToolTip("\n".join(i.text() for i in issues))
                    errs = [i for i in issues if i.severity == "error"]
                    col = self._colors["error"] if errs else self._colors["warn"]
                else:
                    state = self.draft.line_state(group, idx)
                    col = {"mapped": self._colors["ok"], "unused": self._colors["weak"],
                           "undetermined": self._colors["warn"]}.get(state, self._colors["text"])
                st_item.setForeground(QColor(col))
                self.table.setItem(r, 5, st_item)
                self._table_widgets[(group, idx)] = {"combo": combo, "edit": edit, "status": st_item,
                                                     "channel": channel_item}
                self.table.setRowHeight(r, 30)
            self._restore_selection()
            self.table.setUpdatesEnabled(True)
        finally:
            self._updating = old_updating

    def _target_combo_capacity(self) -> int:
        if self.draft.axis_swap:
            return self.draft.sensor_cols if True else self.draft.sensor_rows
        # capacity per row/col differs; caller adds items per group, so pass max and trim below
        return int(self.draft.sensor_cols if self.draft.axis_swap else self.draft.sensor_rows)

    def _status_for(self, group: str, idx: int) -> str:
        issues = self._row_lint.get((group, idx), [])
        errs = [i for i in issues if i.severity == "error"]
        if errs:
            return _tr("ui.wiring.status.error")
        if issues:
            return _tr("ui.wiring.status.warning")
        state = self.draft.line_state(group, idx)
        return _tr("ui.wiring.status." + state)

    def _restore_selection(self):
        sm = self.table.selectionModel()
        if sm is None:
            return
        self.table.blockSignals(True)
        sm.clearSelection()
        first = True
        for r, model in enumerate(self._row_models):
            if model in self._selected_lines:
                idx = self.table.model().index(r, 0)
                self.table.selectionModel().select(idx, QItemSelectionModel.Select | QItemSelectionModel.Rows)
                if first:
                    self.table.setCurrentCell(r, 0)
                    first = False
        self.table.blockSignals(False)

    def _on_view_option_changed(self, *_):
        if self._updating:
            return
        self._updating = True
        try:
            self._rebuild_table()
            self._update_controls()
        finally:
            self._updating = False

    def _on_preview_mode_changed(self, *_):
        if self._updating:
            return
        self._update_preview()

    def _update_texts_state(self):
        target = self.current_target()
        facts = target.facts() if target is not None else self.draft.board
        # applied state | ZH: 已应用状态
        self.applied_label.setText(_tr("ui.wiring.applied.label", text=self.applied_map_display(target)))
        # notice / target switch | ZH: 目标与草稿来源提示
        if target is None:
            if self._targets:
                text = _tr("ui.wiring.notice.no_target")
            else:
                text = _tr("ui.wiring.notice.template_only")
            color = self._colors["weak"]
        elif self._draft_target_key != target.key:
            src = self._draft_source_label or _tr("ui.wiring.source.draft")
            text = _tr("ui.wiring.notice.target_switched", target=target.display_name(),
                       source=src, board=f"{self.draft.board.label} {self.draft.board_rows}×{self.draft.board_cols}")
            color = self._colors["warn"]
        else:
            text = ""
            color = self._colors["weak"]
        if self.profile_pick:
            note = _tr("ui.wiring.pick.note")
            if text:
                text = text + " " + note
            else:
                text = note
                color = self._colors["status"]
        self.notice_label.setText(text)
        self.notice_label.setStyleSheet("color: %s;" % color)
        # board info / unused summary | ZH: 板卡与未接摘要
        short_id = (target.sensor_short_id if target is not None else "") or _tr("ui.wiring.sample.generic")
        self.board_info_label.setText(_tr("ui.wiring.board_info", board=facts.label, rows=facts.rows, cols=facts.cols,
                                          sample=short_id, sr=self.draft.sensor_rows, sc=self.draft.sensor_cols,
                                          points=int(self.draft.sensor_rows) * int(self.draft.sensor_cols)))
        summary = self.draft.unused_summary()
        parts = []
        if summary["unused_count"] or summary["undetermined_count"]:
            parts.append(_tr("ui.wiring.unused.line", used_rows=summary["used_rows"], expected_rows=summary["expected_rows"],
                             used_cols=summary["used_cols"], expected_cols=summary["expected_cols"],
                             unused=summary["unused_count"]))
            if summary["unused"]:
                parts.append(_tr("ui.wiring.unused.list", channels=", ".join(summary["unused"])))
            if summary["undetermined"]:
                parts.append(_tr("ui.wiring.unused.undetermined", channels=", ".join(summary["undetermined"])))
            parts.append(_tr("ui.wiring.unused.confirmed") if self.draft.unused_confirmed
                         else _tr("ui.wiring.unused.pending"))
        else:
            parts.append(_tr("ui.wiring.unused.none", rows=facts.rows, cols=facts.cols))
        self.unused_label.setText("；".join(parts))
        self.confirm_unused_btn.setEnabled(bool(summary["unused_count"] and not summary["undetermined_count"]
                                                and not self.draft.unused_confirmed))
        self.confirm_unused_btn.setVisible(bool(summary["unused_count"]))

    def _update_review(self):
        lint = self._lint_cache
        diff = self._diff_cache
        target = self.current_target()
        lines = []
        if lint.ok:
            lines.append(_tr("ui.wiring.review.lint_ok", warn=len(lint.warnings)))
        else:
            lines.append(_tr("ui.wiring.review.lint_errors", n=len(lint.errors)))
        for i in lint.errors:
            loc = f"[{i.where}] " if i.where else ""
            lines.append(f"  {loc}{i.text()}")
        for i in lint.warnings:
            loc = f"[{i.where}] " if i.where else ""
            lines.append(f"  ⚠ {loc}{i.text()}")
        if target is None:
            lines.append(_tr("ui.wiring.review.no_target"))
        elif self._draft_target_key != target.key:
            lines.append(_tr("ui.wiring.review.other_target"))
        else:
            base = self.host.applied_map(target)
            if diff:
                lines.append(_tr("ui.wiring.review.diff_title", n=len(diff)))
                for d in diff[:40]:
                    lines.append(f"  {d.get('where', '')}: {d.get('old', '')} → {d.get('new', '')}")
                if len(diff) > 40:
                    lines.append(_tr("ui.wiring.review.diff_more", n=len(diff) - 40))
            elif base is None:
                lines.append(_tr("ui.wiring.review.no_applied_identity"))
            else:
                lines.append(_tr("ui.wiring.review.same_as_applied"))
        self.review_text.setPlainText("\n".join(lines))

    def _update_controls(self):
        target = self.current_target()
        lint = self._lint_cache
        diff = self._diff_cache
        applied = self.host.applied_map(target) if target is not None else None
        summary = self.draft.unused_summary()
        electrical_ok, electrical_reason = self.draft.electrical_pin_available()
        # buttons | ZH: 按钮可用性
        self.btn_undo.setEnabled(self.draft.can_undo)
        self.btn_redo.setEnabled(self.draft.can_redo)
        self.btn_electrical.setEnabled(electrical_ok)
        self.btn_electrical.setToolTip("" if electrical_ok else _tr("ui.wiring.tip.electrical_unavailable", reason=electrical_reason))
        gesture_ok = False
        try:
            gesture_ok = bool(self.host.gesture_available())
        except Exception:
            gesture_ok = False
        self.btn_gesture.setEnabled(gesture_ok)
        self.btn_gesture.setToolTip("" if gesture_ok else _tr("ui.wiring.tip.gesture_unavailable"))
        self.save_preset_btn.setEnabled(bool(lint.ok and not summary["undetermined_count"]) and not self.profile_pick)
        can_apply = bool(target is not None and self._draft_target_key == target.key and not target.locked_reason
                         and not target.recording and lint.ok and (bool(diff) or applied is None))
        if self.profile_pick:
            can_apply = False
        self.apply_btn.setEnabled(can_apply)
        if self.profile_pick:
            self.apply_btn.setToolTip(_tr("ui.wiring.host.profile_nested_no_apply"))
        elif target is None:
            self.apply_btn.setToolTip(_tr("ui.wiring.tip.apply_no_target"))
        elif self._draft_target_key != target.key:
            self.apply_btn.setToolTip(_tr("ui.wiring.tip.apply_other_target"))
        elif target.locked_reason:
            self.apply_btn.setToolTip(target.locked_reason)
        elif target.recording:
            self.apply_btn.setToolTip(_tr("ui.wiring.host.recording_locked"))
        elif not lint.ok:
            self.apply_btn.setToolTip(_tr("ui.wiring.tip.apply_invalid"))
        elif not diff and applied is not None:
            self.apply_btn.setToolTip(_tr("ui.wiring.tip.apply_no_change"))
        else:
            self.apply_btn.setToolTip("")
        self.adopt_btn.setVisible(bool(target is not None and self._draft_target_key != target.key))
        self.adopt_btn.setEnabled(bool(target is not None and self._draft_target_key != target.key))
        self.load_applied_btn.setEnabled(target is not None)
        # pin source combo | ZH: 脚号基准下拉
        want_idx = 1 if self.draft.pin_source == WM.PIN_SOURCE_ELECTRICAL else 0
        self.pin_source_combo.setCurrentIndex(want_idx)
        self.pin_source_combo.model().item(1).setEnabled(electrical_ok)
        self.btn_default.setEnabled(True)
        # status line | ZH: 状态行
        if lint.errors:
            first = lint.errors[0]
            text = _tr("ui.wiring.status.errors", n=len(lint.errors), detail=first.text())
            color = self._colors["error"]
        elif target is None:
            text = _tr("ui.wiring.status.no_target")
            color = self._colors["weak"]
        elif self._draft_target_key != target.key:
            text = _tr("ui.wiring.status.other_target", target=target.display_name())
            color = self._colors["warn"]
        elif target.locked_reason:
            text = target.locked_reason
            color = self._colors["warn"]
        elif target.recording:
            text = _tr("ui.wiring.host.recording_locked")
            color = self._colors["warn"]
        elif applied is None and not diff:
            text = _tr("ui.wiring.status.identity_ready")
            color = self._colors["ok"]
        elif not diff:
            text = _tr("ui.wiring.status.same_as_applied")
            color = self._colors["ok"]
        else:
            text = _tr("ui.wiring.status.pending_changes", n=len(diff))
            if target.session_active:
                text += " · " + _tr("ui.wiring.host.next_session_note")
            color = self._colors["ok"]
        if self.profile_pick and target is not None and self._draft_target_key == target.key and not lint.errors:
            if any(v == WM.UNDETERMINED for v in self.draft.row_targets + self.draft.col_targets):
                text = _tr("ui.wiring.pick.invalid", _0=_tr("ui.wiring.state.undetermined"))
                color = self._colors["error"]
            else:
                text = _tr("ui.wiring.pick.ready")
                color = self._colors["ok"]
        self.status_label.setText(text)
        self.status_label.setStyleSheet("color: %s;" % color)
        self.status_label.setToolTip(text)

    # ------------------------------------------------------------------ preview
    def _preview_mapping(self) -> tuple:
        lint = self._lint_cache
        key = (self.draft.board.board_id, self.draft.board_rows, self.draft.board_cols)
        fallback = False
        m = None
        if lint.ok and not any(v == UNDETERMINED for v in self.draft.row_targets + self.draft.col_targets):
            try:
                m = self.draft.build_map(source="preview")
                self._last_valid_map = m
                self._last_valid_key = key
            except WiringError:
                m = None
        if m is None:
            fallback = True
            if self._last_valid_map is not None and self._last_valid_key == key:
                m = self._last_valid_map
            else:
                target = self.current_target()
                base = self.host.applied_map(target) if target is not None else None
                if base is not None and (base.board_rows, base.board_cols) == (self.draft.board_rows, self.draft.board_cols):
                    m = base
                else:
                    try:
                        m = WiringMap.identity(board=self.draft.board, source="preview_fallback")
                    except Exception:
                        m = None
        return m, fallback

    def _preview_frame_load(self) -> PreviewFrame:
        target = self.current_target()
        br, bc = self.draft.board_rows, self.draft.board_cols
        if target is not None:
            try:
                fr = self.host.preview_frame(target)
            except Exception:
                fr = None
            if isinstance(fr, PreviewFrame):
                try:
                    arr = np.asarray(fr.codes)
                    if arr.ndim == 2 and tuple(arr.shape) == (br, bc):
                        label = fr.label or _tr("ui.wiring.preview.frozen" if fr.source == "frozen" else "ui.wiring.preview.live")
                        return PreviewFrame(codes=np.array(arr, copy=True), source=fr.source, label=label,
                                            captured_utc=fr.captured_utc)
                except Exception:
                    pass
        return PreviewFrame(codes=WM_wiring_synthetic(br, bc) if False else synthetic_marker_frame(br, bc),
                            source="synthetic", label=_tr("ui.wiring.preview.synthetic"))

    def _update_preview(self):
        m, fallback = self._preview_mapping()
        self._preview_map = m
        self._preview_map_fallback = fallback
        frame = self._preview_frame_load()
        self._preview_frame = frame
        mode = str(self.preview_mode_combo.currentData() or "sensor")
        target = self.current_target()
        short_id = (target.sensor_short_id if target is not None else "") or _tr("ui.wiring.sample.generic")
        if m is None:
            self.grid.set_data(np.zeros((1, 1)), WiringMap.identity(1, 1), "sensor", synthetic=True)
            self.preview_source_label.setText(_tr("ui.wiring.preview.unavailable"))
            return
        try:
            if mode == "board":
                matrix = np.asarray(frame.codes).copy()
                self.grid.set_data(matrix, m, "board", synthetic=frame.synthetic,
                                   highlight_lines=self._selected_lines)
            else:
                sensor_codes = m.apply_codes(np.asarray(frame.codes))
                display_codes = m.apply_pose(sensor_codes)
                self.grid.set_data(display_codes, m, "sensor", synthetic=frame.synthetic,
                                   highlight_lines=self._selected_lines)
        except Exception as exc:
            self.preview_source_label.setText(_tr("ui.wiring.preview.unavailable") + " " + str(exc))
            return
        if frame.synthetic:
            if mode == "board":
                src = _tr("ui.wiring.preview.source_synth_board", sample=short_id)
            else:
                src = _tr("ui.wiring.preview.source_synth_sensor", sample=short_id)
        else:
            label = frame.label or _tr("ui.wiring.preview.frozen")
            when = f" · {frame.captured_utc}" if frame.captured_utc else ""
            src = _tr("ui.wiring.preview.source_frame", label=label, when=when)
            if mode == "board":
                src += " · " + _tr("ui.wiring.preview.board_readonly")
        if fallback:
            src += " · " + _tr("ui.wiring.preview.fallback_map")
        if self.draft.axis_swap or not self.draft.pose.is_identity:
            src += " · " + _tr("ui.wiring.preview.pose_note")
        self.preview_source_label.setText(src)
        self.grid.set_colors(self._colors)
        self.grid.set_font_scale(self._font_scale)

    # ------------------------------------------------------------------ selection / hover / lookup
    def _apply_selection_highlight(self):
        self.grid.set_highlight_lines(self._selected_lines)
        if not self._selected_lines:
            self.selected_label.setText(_tr("ui.wiring.preview.select_hint"))
            return
        parts = []
        for group, idx in self._selected_lines[:2]:
            d = self._row_meta.get((group, idx))
            if d is None:
                descs = {(x["group"], x["index"]): x for x in self.draft.line_descriptions()}
                d = descs.get((group, idx), {})
            chan = WM.line_label(group, idx)
            conn = d.get("connector") or "—"
            pin = d.get("pin")
            ct = f"{conn} · {_tr('ui.wiring.table.pin', n=pin)}" if pin is not None else (f"P{d.get('p_port')}" if d.get("p_port") is not None else conn)
            tgt = self._target_combo_label(group, self.draft.targets(group)[idx])
            parts.append(_tr("ui.wiring.preview.line_desc", channel=chan, connector=ct, target=tgt))
        self.selected_label.setText(_tr("ui.wiring.preview.selected", text="；".join(parts)))

    def _on_table_selection(self):
        if self._updating:
            return
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedRows()})
        lines = []
        for r in rows:
            if 0 <= r < len(self._row_models) and self._row_models[r] not in lines:
                lines.append(self._row_models[r])
        self._selected_lines = lines
        self._updating = True
        try:
            self._apply_selection_highlight()
        finally:
            self._updating = False
        self.lookup_label.setText("")

    def select_wires(self, lines: Sequence):
        "ZH: 选中指定板端线（可多选，用于反查两根线/测试），同步表格选择与网格高亮。 EN: Select board lines (multi-select for reverse lookup/tests), syncing table selection and grid highlight."
        wanted = [(str(g), int(i)) for g, i in lines if int(i) >= 0]
        self._selected_lines = []
        for g, i in wanted:
            if 0 <= i < self.draft.dim(g):
                self._selected_lines.append((g, i))
        self._updating = True
        try:
            self._restore_selection()
            self._apply_selection_highlight()
        finally:
            self._updating = False
        first = self._selected_lines[0] if self._selected_lines else None
        if first:
            row = self.row_for_line(first[0], first[1])
            if row >= 0:
                self.table.scrollToItem(self.table.item(row, 0))

    def row_for_line(self, group: str, index: int) -> int:
        try:
            return self._row_models.index((group, int(index)))
        except ValueError:
            return -1

    def target_combo_for(self, group: str, index: int):
        w = self._table_widgets.get((group, int(index)))
        return w["combo"] if w else None

    def wire_edit_for(self, group: str, index: int):
        w = self._table_widgets.get((group, int(index)))
        return w["edit"] if w else None

    def _on_target_combo(self, group: str, index: int, combo: QComboBox):
        if self._updating:
            return
        value = self._decode_combo_value(combo.currentData())
        try:
            res = self.draft.set_target(group, index, value, swap_with_owner=False)
            self._selected_lines = [(group, index)]
            self._show_error("")
            if res.get("swapped"):
                pass
            self._after_draft_change()
            return
        except WM.TargetOccupied as exc:
            # offer swap with original owner | ZH: 目标已占用 -> 与原占用端口互换
            try:
                ask = self.swap_prompt_hook(group, index, exc.target, exc.owner) if callable(self.swap_prompt_hook) \
                    else self._default_swap_prompt(group, index, exc.target, exc.owner)
            except Exception:
                ask = False
            if not ask:
                self._show_error(_tr("ui.wiring.swap.cancelled", target=WM.sensor_line_label(group, exc.target, self.draft.axis_swap),
                                     owner=WM.line_label(group, exc.owner)))
                self._refresh_all()
                return
            try:
                self.draft.set_target(group, index, value, swap_with_owner=True)
                self._selected_lines = [(group, index), (group, exc.owner)]
                self._show_error("")
            except WiringError as e2:
                self._show_error(str(e2))
            self._after_draft_change()
            return
        except WiringError as exc:
            self._show_error(str(exc))
            self._refresh_all()
            return

    def _default_swap_prompt(self, group: str, line: int, target: int, owner: int) -> bool:
        text = _tr("ui.wiring.swap_prompt.text", line=WM.line_label(group, line),
                   target=WM.sensor_line_label(group, target, self.draft.axis_swap),
                   owner=WM.line_label(group, owner))
        return QMessageBox.question(self, _tr("ui.wiring.swap_prompt.title"), text,
                                    QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes

    def _on_wire_name_finished(self, group: str, index: int, edit: QLineEdit):
        if self._updating:
            return
        changed = self.draft.set_wire_name(group, index, edit.text())
        if changed:
            self._selected_lines = [(group, index)]
            self._after_draft_change()

    def swap_lines(self, group: str, a: int, b: int):
        "ZH: 互换两根线的目标（单步撤销）；越界/锁定时抛错。 EN: Swap two lines' targets (single undo step); raises on range/lock errors."
        try:
            res = self.draft.swap_board_targets(group, int(a), int(b))
        except WiringError as exc:
            self._show_error(str(exc))
            self._refresh_all()
            raise
        self._selected_lines = [(group, int(a)), (group, int(b))]
        self._after_draft_change()
        return res

    def _on_grid_hover(self, dr: int, dc: int):
        m = self._preview_map
        if m is None:
            return
        mode = str(self.preview_mode_combo.currentData() or "sensor")
        target = self.current_target()
        pins_row = self.draft.board.row_connector.pins
        pins_col = self.draft.board.col_connector.pins
        if mode == "board":
            board = (int(dr), int(dc))
            sensor = m.board_to_sensor(dr, dc)
        else:
            sensor = m.display_to_sensor(dr, dc)
            board = None if sensor is None else m.sensor_to_board(sensor[0], sensor[1])
        if board is None or sensor is None:
            text = _tr("ui.wiring.preview.hover_unused", dr=dr + 1, dc=dc + 1)
            if mode == "sensor":
                text = _tr("ui.wiring.preview.hover_show", dr=dr + 1, dc=dc + 1) + text
            self.hover_label.setText(text)
            self.grid.setToolTip(text)
            return
        bi, bj = int(board[0]), int(board[1])
        sr, sc = int(sensor[0]), int(sensor[1])
        conn = []
        if self.draft.board.row_connector.pin_known and bi < len(pins_row):
            conn.append(f"{self.draft.board.row_connector.name}·{_tr('ui.wiring.table.pin', n=pins_row[bi])}")
        if self.draft.board.col_connector.pin_known and bj < len(pins_col):
            conn.append(f"{self.draft.board.col_connector.name}·{_tr('ui.wiring.table.pin', n=pins_col[bj])}")
        conn_txt = ("（" + " / ".join(conn) + "）") if conn else ""
        if mode == "sensor":
            text = _tr("ui.wiring.preview.hover_sensor", dr=dr + 1, dc=dc + 1, br=bi + 1, bc=bj + 1,
                       conn=conn_txt, sr=sr + 1, sc=sc + 1)
        else:
            text = _tr("ui.wiring.preview.hover_board", br=bi + 1, bc=bj + 1, conn=conn_txt, sr=sr + 1, sc=sc + 1)
        self.hover_label.setText(text)
        self.grid.setToolTip(text)

    def _on_grid_hover_left(self):
        self.hover_label.setText(_tr("ui.wiring.preview.hover_hint"))
        self.grid.setToolTip("")

    def _on_grid_clicked(self, dr: int, dc: int):
        m = self._preview_map
        if m is None:
            return
        mode = str(self.preview_mode_combo.currentData() or "sensor")
        if mode == "board":
            board = (int(dr), int(dc))
            sensor = m.board_to_sensor(dr, dc)
        else:
            sensor = m.display_to_sensor(dr, dc)
            board = None if sensor is None else m.sensor_to_board(sensor[0], sensor[1])
        if board is None or sensor is None:
            self.lookup_label.setText(_tr("ui.wiring.preview.lookup_unused", dr=dr + 1, dc=dc + 1))
            self.select_wires([])
            return
        bi, bj = int(board[0]), int(board[1])
        sr, sc = int(sensor[0]), int(sensor[1])
        # make sure both wires are visible (filter = all) | ZH: 反查前先切到全部，确保两根线可见
        if self._filter_group() != "all":
            self._updating = True
            try:
                self.filter_combo.setCurrentIndex(0)
                self._rebuild_table()
            finally:
                self._updating = False
        lines = [("row", bi), ("col", bj)]
        self._selected_lines = lines
        self._updating = True
        try:
            self._restore_selection()
            self._apply_selection_highlight()
        finally:
            self._updating = False
        row = self.row_for_line("row", bi)
        col = self.row_for_line("col", bj)
        if row >= 0:
            self.table.scrollToItem(self.table.item(row, 0))
        descs = {(x["group"], x["index"]): x for x in self.draft.line_descriptions()}
        dr_d = descs.get(("row", bi), {})
        dc_d = descs.get(("col", bj), {})
        r_pin = dr_d.get("pin")
        c_pin = dc_d.get("pin")
        r_conn = (dr_d.get("connector") or "—") + ((" · " + _tr("ui.wiring.table.pin", n=r_pin)) if r_pin is not None else "")
        c_conn = (dc_d.get("connector") or "—") + ((" · " + _tr("ui.wiring.table.pin", n=c_pin)) if c_pin is not None else "")
        target_r = self._target_combo_label("row", self.draft.targets("row")[bi])
        target_c = self._target_combo_label("col", self.draft.targets("col")[bj])
        self.lookup_label.setText(_tr(
            "ui.wiring.preview.lookup_result", dr=dr + 1, dc=dc + 1,
            row=WM.line_label("row", bi), row_conn=r_conn, row_target=target_r,
            col=WM.line_label("col", bj), col_conn=c_conn, col_target=target_c,
            sr=sr + 1, sc=sc + 1))

    def jump_to(self):
        "ZH: 按 R5 / C9 / FPC2-5 / P12 / 数字跳转到对应线并高亮；只改变显示与选择。 EN: Jump to a line by R5/C9/FPC2-5/P12/number and highlight it (display/selection only)."
        text = self.jump_edit.text().strip().upper().replace(" ", "")
        if not text:
            return False
        target = None
        m = re.fullmatch(r"([RC])0*(\d+)", text)
        if m:
            group = "row" if m.group(1) == "R" else "col"
            idx = int(m.group(2)) - 1
            if 0 <= idx < self.draft.dim(group):
                target = (group, idx)
        if target is None:
            m = re.fullmatch(r"(FPC[12])[-·_:]?0*(\d+)", text)
            if m:
                conn_name = m.group(1)
                pin = int(m.group(2))
                for group in ("row", "col"):
                    conn = self.draft.board.connector(group)
                    if conn.name.upper() == conn_name and conn.pin_known and pin in conn.pins:
                        target = (group, list(conn.pins).index(pin))
                        break
        if target is None:
            m = re.fullmatch(r"P0*(\d+)", text)
            if m:
                pp = int(m.group(1))
                for group in ("row", "col"):
                    conn = self.draft.board.connector(group)
                    if conn.p_known and pp in conn.p_ports:
                        target = (group, list(conn.p_ports).index(pp))
                        break
        if target is None:
            m = re.fullmatch(r"0*(\d+)", text)
            if m:
                flt = self._filter_group()
                if flt == "col":
                    group = "col"
                elif flt == "row":
                    group = "row"
                else:
                    group = "row"
                idx = int(m.group(1)) - 1
                if 0 <= idx < self.draft.dim(group):
                    target = (group, idx)
        if target is None:
            self._show_error(_tr("ui.wiring.jump.not_found", text=self.jump_edit.text().strip()))
            return False
        group, idx = target
        if self._filter_group() not in ("all", group):
            self._updating = True
            try:
                self.filter_combo.setCurrentIndex(0)
                self._rebuild_table()
            finally:
                self._updating = False
        self.select_wires([(group, idx)])
        self._show_error("")
        return True

    # ------------------------------------------------------------------ draft actions
    def _show_error(self, text: str):
        self.last_error = str(text or "")
        if self.last_error:
            self.last_message = self.last_error
            self.status_label.setText(self.last_error)
            self.status_label.setStyleSheet("color: %s;" % self._colors["error"])
            self.status_label.setToolTip(self.last_error)

    def _act(self, kind: str, **kw):
        try:
            res = self.draft.apply_template(kind, **kw)
        except WiringError as exc:
            self._show_error(str(exc))
            self._refresh_all()
            raise
        self._show_error("")
        self._selected_lines = []
        self._after_draft_change()
        return res

    def apply_template(self, kind: str = "logical_first", **kw):
        return self._act(kind, **kw)

    def apply_electrical_template(self, *, start_pin: int = 1, descending: bool = False,
                                  row_start_pin: int | None = None, col_start_pin: int | None = None,
                                  row_descending: bool | None = None, col_descending: bool | None = None):
        "ZH: 电气脚连续模板（start + reverse）；未核对脚位/修订时抛错并显示原因。 EN: Electrical pin continuous template (start + reverse); raises with reason when pins/revision are unverified."
        return self._act("electrical_pin_continuous", start_pin=start_pin, descending=descending,
                         row_start_pin=row_start_pin, col_start_pin=col_start_pin,
                         row_descending=row_descending, col_descending=col_descending)

    def _on_reverse_rows(self):
        if self.draft.reverse_rows():
            self._show_error("")
            self._after_draft_change()

    def _on_reverse_cols(self):
        if self.draft.reverse_cols():
            self._show_error("")
            self._after_draft_change()

    def undo(self):
        if self.draft.undo():
            self._show_error("")
            self._after_draft_change()
            return True
        return False

    def redo(self):
        if self.draft.redo():
            self._show_error("")
            self._after_draft_change()
            return True
        return False

    def reset_default(self):
        if self.draft.reset_default():
            self._show_error("")
            self._selected_lines = []
            self._after_draft_change()
            return True
        return False

    def rotate_cw(self):
        if self.draft.rotate_cw():
            self._show_error("")
            self._after_draft_change()
            return True
        return False

    def mirror_horizontal(self):
        if self.draft.mirror_horizontal():
            self._show_error("")
            self._after_draft_change()
            return True
        return False

    def reset_pose(self):
        if self.draft.reset_pose():
            self._show_error("")
            self._after_draft_change()
            return True
        return False

    def apply_paste(self, group: str, text: str, **kw):
        "ZH: 整排粘贴（原子；失败不修改草稿）并刷新；返回 PasteResult。 EN: Whole-row/column paste (atomic; no change on failure) + refresh; returns PasteResult."
        res = self.draft.apply_paste(group, text, **kw)
        if res.ok:
            self._show_error("")
            self._selected_lines = []
            self._after_draft_change()
        else:
            self._show_error(res.message)
            self._refresh_all()
        return res

    def import_csv_text(self, text: str, **kw):
        "ZH: 导入 CSV 模板（整体校验通过才提交，否则不修改草稿）；返回 CsvImportResult。 EN: Import a CSV template (atomic; no change on failure); returns CsvImportResult."
        res = self.draft.apply_csv(text, **kw)
        if res.ok:
            self._show_error("")
            self._selected_lines = []
            self._after_draft_change()
        else:
            self._show_error(res.message)
            self._refresh_all()
        return res

    def _on_import_csv_clicked(self):
        if callable(self.import_path_hook):
            path = self.import_path_hook()
        else:
            path, _f = QFileDialog.getOpenFileName(self, _tr("ui.wiring.action.import_csv"), "", "CSV (*.csv);;*.*")
        if not path:
            return
        try:
            text = Path(path).read_text(encoding="utf-8-sig")
        except Exception as exc:
            self._show_error(str(exc))
            return
        res = self.import_csv_text(text)
        if not res.ok:
            self._show_error(res.message)

    def _on_export_csv_clicked(self):
        text = WM.csv_template_text(self.draft.board, self._preview_map if self._preview_map is not None else None)
        if callable(self.export_path_hook):
            path = self.export_path_hook("wiring_template.csv")
        else:
            path, _f = QFileDialog.getSaveFileName(self, _tr("ui.wiring.action.export_csv"), "wiring_template.csv", "CSV (*.csv);;*.*")
        if not path:
            return
        try:
            Path(path).write_text(text, encoding="utf-8")
        except Exception as exc:
            self._show_error(str(exc))
            return
        self._show_error("")
        self.last_message = _tr("ui.wiring.csv_template.exported", path=str(path))

    def export_csv_template_text(self) -> str:
        return WM.csv_template_text(self.draft.board, self._preview_map if self._preview_map is not None else None)

    # ------------------------------------------------------------------ presets
    def applied_map_display(self, target: WiringTarget | None) -> str:
        if target is None:
            return _tr("ui.wiring.applied.no_target")
        applied = self.host.applied_map(target)
        if applied is None:
            facts = target.facts()
            return _tr("ui.wiring.applied.default_identity", rows=facts.rows, cols=facts.cols)
        name = ""
        try:
            pr = self.store.get(applied.mapping_id)
            if pr is not None:
                name = pr.name
        except Exception:
            name = ""
        if name:
            used = _tr("ui.wiring.applied.preset", name=name, version=applied.mapping_version)
        else:
            used = _tr("ui.wiring.applied.map", id=applied.mapping_id, version=applied.mapping_version)
        extra = _tr("ui.wiring.applied.sensor", rows=applied.sensor_rows, cols=applied.sensor_cols)
        if applied.sensor_size == applied.board_size:
            extra = _tr("ui.wiring.applied.full")
        if not applied.is_identity:
            extra += " · " + _tr("ui.wiring.applied.non_identity")
        if applied.has_unused:
            extra += " · " + _tr("ui.wiring.applied.unused", n=len(applied.unused_rows) + len(applied.unused_cols))
        return used + " · " + extra

    def applied_state_for_preset(self, preset: WiringPreset) -> tuple:
        "ZH: 预设相对当前目标的已应用状态：(是否当前已应用, 显示文本)。 EN: Applied state of a preset for the current target: (applied_now, display text)."
        target = self.current_target()
        applied = self.host.applied_map(target) if target is not None else None
        if applied is None:
            return False, "—"
        try:
            same = applied.fingerprint() == preset.to_map().fingerprint()
        except Exception:
            same = False
        if same:
            if applied.mapping_id == preset.id and int(applied.mapping_version) == int(preset.version):
                return True, _tr("ui.wiring.presets.applied")
            return True, _tr("ui.wiring.presets.applied_content")
        if applied.mapping_id == preset.id:
            if int(applied.mapping_version) > int(preset.version):
                return False, _tr("ui.wiring.presets.applied_modified", version=applied.mapping_version)
            return False, _tr("ui.wiring.presets.applied_old", version=applied.mapping_version)
        return False, "—"

    def open_preset_manager(self):
        dlg = WiringPresetManagerDialog(self, self)
        dlg.exec()
        self._refresh_all()
        return dlg

    def preset_manager_dialog(self) -> WiringPresetManagerDialog:
        "ZH: 创建（不 exec）预设管理对话框，供测试/嵌入使用。 EN: Create (without exec) a preset manager dialog for tests/embedding."
        return WiringPresetManagerDialog(self, self)

    def load_preset_to_draft(self, preset_id: str) -> bool:
        "ZH: 载入预设到草稿（不直接应用）；先按板型/尺寸/修订/样片尺寸做兼容性核对，不兼容时拒绝并说明原因。 EN: Load a preset into the draft (never auto-applied); checks board/size/revision/sensor compatibility first and refuses incompatibles with a reason."
        pr = self.store.get(preset_id)
        if pr is None:
            self._show_error(_tr("ui.wiring.presets.not_found", id=preset_id))
            return False
        try:
            m = pr.to_map()
        except Exception as exc:
            self._show_error(_tr("ui.wiring.presets.corrupt", detail=str(exc)))
            return False
        target = self.current_target()
        facts = target.facts() if target is not None else self._template_facts()
        compat_target = target.compat_dict() if target is not None else self._compat_target_for_template(facts)
        report = pr.compat_issues(compat_target)
        if not report.ok:
            first = report.first_error()
            self._show_error(_tr("ui.wiring.presets.incompatible", name=pr.name,
                                  detail=(first.text() if first is not None else "")))
            self._refresh_all()
            return False
        if target is not None:
            rev = target.revision if target.revision is not None else m.board_revision
        else:
            rev = m.board_revision or self._template_revision(facts)
        try:
            self.draft = MappingDraft(facts, base=m, board_revision=rev)
        except Exception as exc:
            self._show_error(_tr("ui.wiring.presets.corrupt", detail=str(exc)))
            self._refresh_all()
            return False
        self._draft_target_key = target.key if target is not None else None
        self._draft_source_label = _tr("ui.wiring.source.preset", name=pr.name, version=pr.version)
        self._reset_gesture_state()
        self._selected_lines = []
        self._last_valid_map = None
        self._last_valid_key = ()
        self._show_error("")
        self._refresh_all()
        self.draftChanged.emit()
        return True

    def load_gesture_candidate(self, candidate: Any, *, confirm_unused: bool | None = None,
                               confirmed: bool = False) -> bool:
        """ZH: 10B 划线识别候选入口：候选需完整且（小阵列时）显式确认未接清单；载入为草稿（不自动应用）。
        EN: 10B swipe candidate entry: candidate must be complete and (for small arrays) have unused
        confirmed; loads as a draft (never auto-applied). confirmed=True marks the loaded draft as the
        wizard-verified candidate (equivalent to a following mark_gesture_confirmed(candidate)); it only
        proves provenance for nested profile-pick and still never applies anything."""
        target = self.current_target()
        try:
            m = WM.mapping_from_gesture_candidate(candidate, board=self.draft.board,
                                                  confirm_unused=confirm_unused, source="gesture")
        except WiringError as exc:
            self._show_error(str(exc))
            self._refresh_all()
            return False
        prev = self.draft
        old_row_t, old_col_t = list(prev.row_targets), list(prev.col_targets)
        old_names_r, old_names_c = list(prev.row_wire_names), list(prev.col_wire_names)
        new_draft = MappingDraft(m.board, base=m, board_revision=prev.board_revision,
                                 locked_rows=prev.locked_rows, locked_cols=prev.locked_cols)
        # ZH: 补划不得改写锁定的手工项；把候选里占用该目标的线移到锁定线原来的候选目标，
        # 以保持整组双射（单条锁定线不会凭空制造重复目标）。两条锁定线互相冲突、或锁定目标
        # 未定/越界时保留原值，由校验定位错误。
        # EN: Locked manual lines survive a re-swipe; the candidate owner of the locked target
        # is moved to the locked line's old candidate target so the bijection stays complete
        # (one locked line never creates a duplicate). Conflicting locks or undetermined/
        # out-of-range locked targets are kept and located by lint.
        for _group, _locked, _old, _new in (
                ("row", prev.locked_rows, old_row_t, new_draft.row_targets),
                ("col", prev.locked_cols, old_col_t, new_draft.col_targets)):
            _dim = new_draft.board_rows if _group == "row" else new_draft.board_cols
            for i in sorted(_locked):
                if i >= _dim:
                    continue
                want = _old[i]
                cur = _new[i]
                if want == cur:
                    continue
                if isinstance(want, int) and not isinstance(want, bool):
                    owner = None
                    for k, v in enumerate(_new):
                        if k != i and isinstance(v, int) and not isinstance(v, bool) and v == want:
                            owner = k
                            break
                    if owner is not None and owner not in _locked:
                        _new[owner] = cur
                _new[i] = want
        if len(old_names_r) == new_draft.board_rows:
            new_draft.row_wire_names = old_names_r
        if len(old_names_c) == new_draft.board_cols:
            new_draft.col_wire_names = old_names_c
        new_draft.unused_confirmed = bool(m.unused_confirmed)
        new_draft._undo = [prev._capture()]
        new_draft._redo = []
        self.draft = new_draft
        self._draft_target_key = target.key if target is not None else None
        self._draft_source_label = _tr("ui.wiring.source.gesture")
        self._gesture_draft = True
        self._gesture_clean = True
        self._gesture_confirmed = None
        self._gesture_confirmed_fp = ""
        try:
            self._gesture_loaded_fp = new_draft.build_map(source="gesture").fingerprint()
        except Exception:
            self._gesture_loaded_fp = ""
        self._selected_lines = []
        self._last_valid_map = None
        self._last_valid_key = ()
        self._show_error("")
        self._refresh_all()
        self.draftChanged.emit()
        if confirmed:
            self.mark_gesture_confirmed(candidate)
        return True

    def _on_gesture_clicked(self):
        target = self.current_target()
        try:
            res = self.host.open_gesture_wizard(self, target)
        except Exception as exc:
            self._show_error(str(exc))
            return
        if isinstance(res, dict) or hasattr(res, "to_dict"):
            if not isinstance(res, WiringMap):
                self.load_gesture_candidate(res)
            else:
                self.draft = MappingDraft(res.board, base=res, board_revision=res.board_revision)
                self._draft_target_key = target.key if target else None
                self._draft_source_label = _tr("ui.wiring.source.gesture")
                self._refresh_all()

    def save_as_preset(self, name: str | None = None, *, tags: Any = None, notes: str | None = None,
                       overwrite: bool = False, unique_name: bool = False,
                       recommendation: Mapping | None = None):
        """ZH: 将当前草稿另存为命名预设（草稿校验必须通过；名称冲突默认拒绝，overwrite=True 才更新已有预设）。
        预设保存映射本身（含尺寸/未接清单/脚位事实/姿态/版本），传感器推荐搭配独立保存。
        EN: Save the current draft as a named preset (draft lint must pass; name conflicts are refused
        unless overwrite=True). The preset stores the mapping itself (size/unused/pin facts/pose/version);
        the sensor recommendation pairing is stored separately."""
        if not self._lint_cache.ok or not self.draft.lint().ok:
            self._show_error(_tr("ui.wiring.presets.save_invalid", detail=(self.draft.lint().first_error().text()
                                                                           if self.draft.lint().first_error() else "")))
            return None
        if name is None:
            if callable(self.name_prompt_hook):
                name = self.name_prompt_hook()
            else:
                name = self._default_name_prompt()
            if name is None or not str(name).strip():
                return None
        name = str(name).strip()
        rec = dict(recommendation or {})
        target = self.current_target()
        if target is not None:
            try:
                sr = self.host.sensor_recommendation(target) or {}
            except Exception:
                sr = {}
            for k, v in sr.items():
                rec.setdefault(k, v)
            if target.sensor_short_id and not rec.get("sensor_short_id"):
                rec["sensor_short_id"] = target.sensor_short_id
        try:
            draft_lint = self.draft.lint()
            if not draft_lint.ok:
                raise WiringError("mapping_invalid", issues=draft_lint.errors)
            m = self.draft.build_map(name=name, tags=(tags if tags is not None else self.draft.tags),
                                     notes=(notes if notes is not None else self.draft.notes),
                                     recommendation=rec, source="editor")
            existing = [p for p in self.store.list() if p.name.lower() == name.lower()]
            if existing and not overwrite:
                raise WM.PresetConflictError("preset_name_conflict", f"preset name exists: {name}",
                                             existing_id=existing[0].id, existing_name=existing[0].name)
            if existing and overwrite:
                pr = self.store.update(existing[0].id, name=name, mapping=m,
                                       tags=(tags if tags is not None else self.draft.tags),
                                       notes=(notes if notes is not None else self.draft.notes),
                                       recommendation=rec)
            else:
                pr = self.store.create(name, m, tags=(tags if tags is not None else self.draft.tags),
                                       notes=(notes if notes is not None else self.draft.notes),
                                       recommendation=rec, unique_name=unique_name)
        except WiringError as exc:
            self._show_error(str(exc))
            self._refresh_all()
            return None
        self.last_preset = pr
        self.draft.set_metadata(name=pr.name, mapping_id=pr.id, mapping_version=pr.version,
                                tags=pr.tags, notes=pr.notes, recommendation=pr.recommendation,
                                created_utc=pr.created_utc, modified_utc=pr.modified_utc)
        self.draft.mark_clean()
        self._draft_source_label = _tr("ui.wiring.source.preset", name=pr.name, version=pr.version)
        self._show_error("")
        self._refresh_all()
        return pr

    def _default_name_prompt(self):
        default = self.draft.name or _tr("ui.wiring.preset.default_name")
        text, ok = QInputDialog.getText(self, _tr("ui.wiring.presets.save_title"),
                                        _tr("ui.wiring.presets.name_label"), QLineEdit.Normal, default)
        return text if ok else None

    def _on_save_preset_clicked(self):
        name = self.name_prompt_hook() if callable(self.name_prompt_hook) else self._default_name_prompt()
        if name is None or not str(name).strip():
            return
        name = str(name).strip()
        overwrite = False
        try:
            existing = [p for p in self.store.list() if p.name.lower() == name.lower()]
        except Exception:
            existing = []
        if existing:
            if callable(self.name_conflict_hook):
                overwrite = bool(self.name_conflict_hook(name, existing[0]))
            else:
                ans = QMessageBox.question(
                    self, _tr("ui.wiring.presets.save_title"),
                    _tr("ui.wiring.presets.overwrite_confirm", name=name, version=existing[0].version),
                    QMessageBox.Yes | QMessageBox.No)
                overwrite = ans == QMessageBox.Yes
            if not overwrite:
                return
        self.save_as_preset(name, overwrite=overwrite)

    # ------------------------------------------------------------------ apply / cancel
    def set_profile_pick(self, enabled: bool = True, pick_mode: str = "manual", dialog: Any = None):
        """ZH: 进入/退出嵌套“选接线”模式（由 WiringEditorDialog 调用）：隐藏并禁用“应用到本板”，
        显示明确“使用这份接线”按钮；选接线模式绝不调用 host.apply_mapping。
        EN: Enter/leave nested profile-pick mode (called by WiringEditorDialog): hides/disables Apply to
        board and shows the explicit Use-this-wiring button; pick mode never calls host.apply_mapping."""
        self.profile_pick = bool(enabled)
        self.pick_mode = "swipe" if str(pick_mode) == "swipe" else "manual"
        self._pick_dialog = dialog
        btn = getattr(self, "profile_use_btn", None)
        if self.profile_pick:
            self.apply_btn.setVisible(False)
            self.apply_btn.setEnabled(False)
            self.save_preset_btn.setVisible(False)
            self.save_preset_btn.setEnabled(False)
            if btn is not None:
                btn.setVisible(True)
                btn.setEnabled(True)
        else:
            self.apply_btn.setVisible(True)
            self.save_preset_btn.setVisible(True)
            if btn is not None:
                btn.setVisible(False)
        self._apply_texts()
        self._refresh_all()
        return True

    def _build_apply_map(self) -> WiringMap:
        "ZH: 构造待应用映射；若在已应用映射基础上编辑且沿用同一映射 ID，则版本号 +1（避免预设管理器误判已应用）。 EN: Build the mapping to apply; editing an applied mapping with the same ID bumps its version so the preset manager never reports stale content as applied."
        target = self.current_target()
        applied = None
        if target is not None:
            try:
                applied = self.host.applied_map(target)
            except Exception:
                applied = None
        m = self.draft.build_map(name=(self.draft.name or ""), source="editor")
        if applied is not None and m.mapping_id == applied.mapping_id and m.fingerprint() != applied.fingerprint():
            cur = max(int(self.draft.mapping_version or 1), int(applied.mapping_version or 1))
            m = self.draft.build_map(name=(self.draft.name or ""), source="editor", mapping_version=cur + 1)
        return m

    def prepare_apply(self) -> dict:
        "ZH: 构造提交预览（目标、校验、差异、候选快照与是否可应用），不调用宿主。 EN: Build the commit preview (target, lint, diff, candidate snapshot, applicability) without calling the host."
        self._lint_cache = self._compute_lint()
        self._diff_cache = self._compute_diff()
        target = self.current_target()
        lint = self._lint_cache
        diff = self._diff_cache
        reasons = []
        if target is None:
            reasons.append("no_target")
        else:
            if self._draft_target_key != target.key:
                reasons.append("draft_other_target")
            if target.locked_reason:
                reasons.append("target_locked")
            if target.recording:
                reasons.append("recording_locked")
        errors = [i for i in lint.errors]
        warnings = [i for i in lint.warnings]
        ok = bool(target is not None and self._draft_target_key == target.key and not target.locked_reason
                  and not target.recording and lint.ok)
        candidate = None
        if ok:
            try:
                candidate = self._build_apply_map()
            except WiringError as exc:
                errors.extend(exc.issues)
                ok = False
        diff_lines = _diff_lines(diff)
        err_lines = [f"[{i.where}] {i.text()}" if i.where else i.text() for i in errors]
        warn_lines = [f"[{i.where}] {i.text()}" if i.where else i.text() for i in warnings]
        target_text = _tr("ui.wiring.apply_confirm.target", target=(target.display_name() if target else _tr("ui.wiring.target.none")),
                          source=(self._draft_source_label or _tr("ui.wiring.source.draft")),
                          board=f"{self.draft.board.label} {self.draft.board_rows}×{self.draft.board_cols}",
                          sensor=f"{self.draft.sensor_rows}×{self.draft.sensor_cols}")
        if diff:
            summary = _tr("ui.wiring.apply_confirm.summary_changes", n=len(diff), errors=len(errors))
        else:
            summary = _tr("ui.wiring.apply_confirm.summary_same", errors=len(errors))
        session_text = ""
        if target is not None:
            if target.session_active:
                session_text = _tr("ui.wiring.apply_confirm.session_active") + " " + _tr("ui.wiring.host.next_session_note")
            if target.locked_reason:
                session_text += (" " if session_text else "") + target.locked_reason
            if reasons:
                session_text += (" " if session_text else "") + _tr("ui.wiring.apply_confirm.blocked_reasons",
                                                                   reasons=", ".join(reasons))
        preview = {
            "ok": ok, "target": target, "target_key": (target.key if target else None),
            "target_text": target_text, "source_label": self._draft_source_label,
            "summary_text": summary, "diff": diff, "diff_text": "\n".join(diff_lines) if diff_lines else _tr("ui.wiring.apply_confirm.no_diff"),
            "errors": [i.to_dict() | {"message": i.text()} for i in errors],
            "errors_text": ("\n".join(err_lines) if err_lines else ""),
            "warnings": [i.to_dict() | {"message": i.text()} for i in warnings],
            "warnings_text": ("\n".join(warn_lines) if warn_lines else ""),
            "session_text": session_text, "reasons": reasons, "lint_ok": lint.ok,
            "session_note": _tr("ui.wiring.host.next_session_note") if (target is not None and target.session_active) else "",
            "_map": candidate,
        }
        self._last_preview = preview
        return preview

    def _default_confirm_apply(self, preview: Mapping) -> bool:
        dlg = WiringApplyConfirmDialog(preview, self)
        return dlg.exec() == QDialog.Accepted

    def apply_to_board(self, confirm: bool | None = None) -> bool:
        """ZH: 应用到本板：先完整校验；不通过不调用宿主；需要确认时弹出差异/错误确认（测试可替换
        confirm_apply_hook 或传 confirm=True/False）。仅调用 host.apply_mapping 一次，原子提交。
        EN: Apply to this board: full validation first; host is never called when invalid; opens a
        diff/error confirmation (tests may replace confirm_apply_hook or pass confirm=True/False).
        Calls host.apply_mapping exactly once atomically."""
        if self.profile_pick:
            msg = _tr("ui.wiring.host.profile_nested_no_apply")
            self._show_error(msg)
            self._refresh_all()
            self._show_error(msg)
            return False
        preview = self.prepare_apply()
        self._refresh_all()
        if not preview["ok"]:
            if preview["errors"]:
                self._show_error(_tr("ui.wiring.status.errors", n=len(preview["errors"]),
                                     detail=preview["errors"][0].get("message", "")))
            elif preview.get("session_text"):
                self._show_error(preview["session_text"])
            else:
                self._show_error(_tr("ui.wiring.tip.apply_no_target"))
            return False
        if confirm is None:
            hook = self.confirm_apply_hook if callable(self.confirm_apply_hook) else self.apply_confirm_hook
            if callable(hook):
                confirm = bool(hook(preview))
            else:
                confirm = bool(self._default_confirm_apply(preview))
        if not confirm:
            return False
        target = preview["target"]
        m = preview.get("_map")
        if m is None:
            m = self._build_apply_map()
        now = WM.now_utc()
        snap = m.snapshot(frozen_utc=now)
        snap["frozen_utc"] = now
        try:
            ok, msg = self.host.apply_mapping(target, m, snap)
        except Exception as exc:
            ok, msg = False, str(exc)
        if not ok:
            self._show_error(msg or _tr("ui.wiring.host.apply_failed"))
            self._refresh_all()
            return False
        self._reset_gesture_state()
        self.draft.set_metadata(mapping_id=m.mapping_id, mapping_version=int(m.mapping_version),
                                name=(m.name or self.draft.name), source="editor",
                                modified_utc=m.modified_utc or now)
        self.draft.mark_clean()
        self._draft_target_key = target.key
        self._draft_source_label = _tr("ui.wiring.source.current_applied")
        self._show_error("")
        self._refresh_all()
        self.applied.emit(m)
        return True

    def cancel(self):
        """ZH: 取消编辑：放弃草稿更改，恢复到当前目标的已应用映射（或按样片尺寸的默认顺序/模板默认），绝不调用宿主应用。
        EN: Cancel editing: discard draft changes and restore the current target's applied mapping (or
        the sensor-size-aware default order/template default); never calls host apply."""
        target = self.current_target()
        if target is not None:
            self.draft, self._draft_source_label = self._new_draft_for_target()
            self._draft_target_key = target.key
        else:
            facts = self._template_facts()
            self.draft = MappingDraft(facts, board_revision=self._template_revision(facts))
            self._draft_source_label = _tr("ui.wiring.source.template", label=facts.label)
            self._draft_target_key = None
        self._selected_lines = []
        self._last_valid_map = None
        self._last_valid_key = ()
        self._reset_gesture_state()
        self._show_error("")
        self._refresh_all()
        self.cancelled.emit()
        return True

    def _on_cancel_clicked(self):
        self.cancel()

    # ------------------------------------------------------------------ dialog openers
    def open_gesture(self):
        "ZH: 公开入口：请求宿主打开 10B 划线向导（绝不自动应用；候选需用户核对后经 load_gesture_candidate 进入草稿）。 EN: Public entry: ask the host to open the 10B swipe wizard (never auto-applies; a candidate enters the draft only after user review via load_gesture_candidate)."
        return self._on_gesture_clicked()

    def result_snapshot(self) -> dict | None:
        """ZH: 供 12 样片保存/宿主取用的当前自包含映射快照：当前目标的草稿校验通过时优先草稿（即使尚未应用），否则退回已应用映射；不可用时 None（不应用、不写库）。
        EN: Self-contained mapping snapshot for sensor-profile save/host use: the current target's valid draft wins (even before Apply), else the applied mapping; None when unavailable (never applies or writes)."""
        if self.profile_pick:
            dlg = self._pick_dialog
            if dlg is not None and hasattr(dlg, "result_snapshot"):
                return dlg.result_snapshot()
            return None
        target = self.current_target()
        if target is not None and self._draft_target_key == target.key and self._lint_cache.ok:
            try:
                return self.draft.build_map(name=(self.draft.name or ""), source="editor").snapshot()
            except Exception:
                pass
        applied = self.host.applied_map(target) if target is not None else None
        if applied is not None:
            try:
                return applied.snapshot()
            except Exception:
                return None
        return None

    def open_paste_dialog(self, group: str, initial_text: str = ""):
        dlg = WiringPasteDialog(self, group, initial_text=initial_text, parent=self)
        dlg.exec()
        self._refresh_all()
        return dlg

    def open_electrical_dialog(self):
        dlg = ElectricalTemplateDialog(self, parent=self)
        dlg.exec()
        self._refresh_all()
        return dlg

    def open_swap_dialog(self):
        dlg = SwapLinesDialog(self, parent=self)
        dlg.exec()
        self._refresh_all()
        return dlg

    def open_press_check(self):
        dlg = PressCheckDialog(self, parent=self)
        dlg.exec()
        return dlg

    def press_check_dialog(self) -> PressCheckDialog:
        "ZH: 创建（不 exec）按压核对对话框，供测试/嵌入使用。 EN: Create (without exec) a press-check dialog for tests/embedding."
        return PressCheckDialog(self, parent=self)


# ---------------------------------------------------------------------------
# Dialog wrapper | ZH: 对话框包装
# ---------------------------------------------------------------------------
class WiringEditorDialog(QDialog):
    """ZH: 独立对话框：内嵌 WiringEditorPanel；取消/Esc/X/直接关闭会先放弃草稿再关闭（不调用宿主应用）。
    嵌套“选接线”模式（profile_pick=True, pick_mode="manual"|"swipe"）隐藏并发禁用“应用到本板”，
    只提供明确“使用这份接线”按钮（objectName=wiringProfileUseBtn）：仅当用户点击该按钮、当前草稿校验通过且
    能形成完整映射时，才返回独立自包含快照（result_payload/result_source/result_confirmed、result_snapshot()/result()）；
    取消、Esc、X、直接关闭、无效草稿、未点击使用、swipe 模式尚无已核对候选（未调用 mark_gesture_confirmed）
    一律不产生确认结果。pick 模式绝不调用 host.apply_mapping，也不写记录/预设。
    EN: Standalone dialog wrapping WiringEditorPanel; Cancel/Esc/X/close discards the draft first and never calls
    host apply.  Nested profile-pick mode (profile_pick=True, pick_mode="manual"|"swipe") hides and disables
    Apply to board and offers only the explicit Use-this-wiring button (objectName=wiringProfileUseBtn).  A
    confirmed result (independent self-contained snapshot via result_payload/result_source/result_confirmed,
    result_snapshot()/result()) is produced only when that button is clicked, the draft validates and forms a
    complete mapping.  Cancel, Esc, window X, closing without Use, invalid drafts and swipe mode without a
    verified candidate mark (mark_gesture_confirmed) never produce a confirmed result.  Pick mode never calls
    host.apply_mapping and never writes records or presets."""

    def __init__(self, host: WiringEditorHost | None = None, parent=None, *, draft: MappingDraft | None = None,
                 profile_pick: bool = False, pick_mode: str = "manual"):
        super().__init__(parent)
        self.profile_pick = bool(profile_pick)
        self.pick_mode = "swipe" if str(pick_mode) == "swipe" else "manual"
        self.result_payload: dict | None = None
        self.result_source = ""
        self.result_confirmed = False
        self.last_error = ""
        self._closing = False
        self.use_btn = None
        self.setObjectName("wiringEditorDialog")
        self.setWindowTitle(_tr("ui.wiring.pick.title") if self.profile_pick else _tr("ui.wiring.title"))
        self.resize(1280, 840)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.panel = WiringEditorPanel(host, self, draft=draft)
        lay.addWidget(self.panel)
        if self.profile_pick:
            self.use_btn = QPushButton(_tr("ui.wiring.pick.use"))
            self.use_btn.setObjectName("wiringProfileUseBtn")
            self.use_btn.setProperty("primary", True)
            self.use_btn.setAutoDefault(False)
            self.use_btn.setDefault(False)
            self.panel.profile_use_btn = self.use_btn
            bl = self.panel.bottom_bar.layout()
            idx = bl.indexOf(self.panel.apply_btn)
            if idx >= 0:
                bl.insertWidget(idx, self.use_btn)
            else:
                bl.addWidget(self.use_btn)
            self.use_btn.clicked.connect(self.use_wiring)
            self.panel.set_profile_pick(True, self.pick_mode, self)
        try:
            self.panel.cancel_btn.clicked.disconnect(self.panel._on_cancel_clicked)
        except Exception:
            pass
        self.panel.cancel_btn.clicked.connect(self.reject)

    # -- result / provenance ------------------------------------------------
    def _clear_result(self):
        self.result_payload = None
        self.result_source = ""
        self.result_confirmed = False
        panel = getattr(self, "panel", None)
        if panel is not None:
            panel.result_payload = None
            panel.result_source = ""
            panel.result_confirmed = False

    @property
    def gesture_confirmed(self) -> bool:
        return bool(self.panel.gesture_confirmed)

    def mark_gesture_confirmed(self, candidate: Any = None) -> bool:
        "ZH: 宿主/向导在独立 L 形核对通过且用户确认后调用，标记当前草稿为该已核对划线候选；只有该标记存在且草稿未被手工改动时，swipe 选接线才返回 source=swipe、confirmed=True。 EN: Called by host/wizard after the independent L-path check and explicit user confirmation; only with this mark (and no manual edits) does swipe pick return source=swipe, confirmed=True."
        return self.panel.mark_gesture_confirmed(candidate)

    def clear_gesture_confirmation(self):
        return self.panel.clear_gesture_confirmation()

    def result_snapshot(self) -> dict | None:
        "ZH: 仅当用户点击“使用这份接线”且草稿校验通过时返回独立自包含快照；否则 None（取消/Esc/X/未点击/无效/未确认候选）。 EN: Independent self-contained snapshot only after Use was clicked on a valid draft; otherwise None (cancel/Esc/X/not clicked/invalid/unconfirmed candidate)."""
        if self.result_confirmed and isinstance(self.result_payload, dict):
            return copy.deepcopy(self.result_payload)
        return None

    def result(self) -> dict | None:
        "ZH: 选接线结果字典 {snapshot, source, confirmed, pick_mode}；未确认时 None。 EN: Pick result dict {snapshot, source, confirmed, pick_mode}; None unless confirmed."""
        snap = self.result_snapshot()
        if snap is None:
            return None
        return {"snapshot": snap, "source": self.result_source, "confirmed": True,
                "pick_mode": self.pick_mode}

    def _pick_fail(self, msg: str) -> bool:
        self.last_error = str(msg or "")
        self._clear_result()
        try:
            self.panel._refresh_all()
            self.panel._show_error(self.last_error)
        except Exception:
            pass
        return False

    def use_wiring(self) -> bool:
        """ZH: “使用这份接线”动作（仅 pick 模式）：校验当前草稿（完整映射、无未定、目标归属）后，
        由草稿生成独立自包含 snapshot 并接受对话框；绝不调用 host.apply_mapping/预设/记录。
        手动模式始终 source=manual；swipe 模式仅当存在匹配的已核对划线标记时 source=swipe。
        EN: Use-this-wiring action (pick mode only): validates the current draft (complete mapping, no
        undetermined lines, owns target), builds an independent self-contained snapshot from the draft and
        accepts the dialog; never calls host.apply_mapping/presets/records.  Manual mode is always
        source=manual; swipe mode requires a matching confirmed-swipe mark."""
        if not self.profile_pick:
            return self.panel.apply_to_board()
        self._clear_result()
        self.last_error = ""
        panel = self.panel
        target = panel.current_target()
        if target is None:
            return self._pick_fail(_tr("ui.wiring.pick.unavailable", _0=_tr("ui.wiring.target.none")))
        if panel._draft_target_key != target.key:
            return self._pick_fail(_tr("ui.wiring.pick.unavailable", _0=_tr("ui.wiring.tip.apply_other_target")))
        try:
            panel._lint_cache = panel._compute_lint()
            panel._diff_cache = panel._compute_diff()
        except Exception as exc:
            return self._pick_fail(_tr("ui.wiring.pick.unavailable", _0=str(exc)))
        if not panel._lint_cache.ok:
            first = panel._lint_cache.first_error()
            detail = first.text() if first is not None else ""
            return self._pick_fail(_tr("ui.wiring.pick.invalid", _0=detail))
        if any(v == WM.UNDETERMINED for v in panel.draft.row_targets + panel.draft.col_targets):
            return self._pick_fail(_tr("ui.wiring.pick.invalid", _0=_tr("ui.wiring.state.undetermined")))
        try:
            m = panel._build_apply_map()
        except Exception as exc:
            return self._pick_fail(_tr("ui.wiring.pick.invalid", _0=str(exc)))
        if any(v == WM.UNDETERMINED for v in list(m.row_to_sensor) + list(m.col_to_sensor)):
            return self._pick_fail(_tr("ui.wiring.pick.invalid", _0=_tr("ui.wiring.state.undetermined")))
        if self.pick_mode == "swipe":
            if not panel._is_gesture_confirmed_for(m.fingerprint()):
                return self._pick_fail(_tr("ui.wiring.pick.no_candidate"))
            source = "swipe"
        else:
            source = "manual"
        snap = m.snapshot(frozen_utc=WM.now_utc())
        self.result_payload = snap
        self.result_source = source
        self.result_confirmed = True
        panel.result_payload = snap
        panel.result_source = source
        panel.result_confirmed = True
        panel._show_error("")
        self.accept()
        return True

    # -- dialog lifecycle ---------------------------------------------------
    def accept(self):
        if self.profile_pick and not self.result_confirmed:
            self._clear_result()
            return
        super().accept()

    def done(self, r):
        if self.profile_pick and (int(r) != int(QDialog.Accepted) or not self.result_confirmed):
            self._clear_result()
        super().done(r)

    def reject(self):
        self._clear_result()
        if not self._closing:
            self._closing = True
            try:
                self.panel.cancel()
            finally:
                self._closing = False
        super().reject()

    def closeEvent(self, event):
        self._clear_result()
        try:
            self.panel.cancel()
        except Exception:
            pass
        super().closeEvent(event)

    def retranslate_ui(self):
        self.setWindowTitle(_tr("ui.wiring.pick.title") if self.profile_pick else _tr("ui.wiring.title"))
        self.panel.retranslate_ui()
        if self.use_btn is not None:
            self.use_btn.setText(_tr("ui.wiring.pick.use"))


def open_wiring_editor(host: WiringEditorHost | None = None, parent=None, *, modal: bool = True, **kwargs):
    "ZH: 打开接线编辑器对话框的便捷入口；返回对话框（modal=False 时调用 show() 或由调用方管理）。 EN: Convenience entry to open the wiring editor dialog; returns the dialog (call show()/manage when modal=False)."
    dlg = WiringEditorDialog(host, parent, **kwargs)
    if modal:
        dlg.exec()
    else:
        dlg.show()
    return dlg


def WM_wiring_synthetic(rows: int, cols: int):
    return synthetic_marker_frame(rows, cols)


__all__ = [
    "WiringTarget", "PreviewFrame", "synthetic_marker_frame", "WiringEditorHost", "SimpleWiringHost",
    "SensorGridPreview", "FlowLayout", "WiringPasteDialog", "ElectricalTemplateDialog",
    "SwapLinesDialog", "WiringApplyConfirmDialog", "PressCheckDialog", "WiringPresetManagerDialog",
    "WiringEditorPanel", "WiringEditorDialog", "open_wiring_editor", "DEFAULT_COLORS",
]
