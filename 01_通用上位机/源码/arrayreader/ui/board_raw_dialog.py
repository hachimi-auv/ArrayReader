"""ZH: 板端原始阵列只读诊断视图/对话框：12x12 原始码/质量，未接格灰显且不算坏点，坏点/未接异常读数有明确标签；
不发送 START/STOP、不录制、不写映射。供主窗口“查看板端 12×12”入口嵌入；可独立离屏测试与截图。

EN: Read-only raw board array diagnostic view/dialog: 12x12 raw codes/quality, unused cells greyed and never bad points,
with explicit labels for bad points and unexpected unused readings; it sends no START/STOP, records nothing and writes no mapping.
Embeddable from the main window's "View raw board 12×12" entry; independently testable offscreen with screenshots.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from .. import r16
from ..array_geometry import (ArrayGeometry, BoardDiagnostic, CELL_UNUSED, CELL_UNUSED_ACTIVE, CELL_USED_BAD,
                              CELL_USED_OK, STATE_UNUSED)
from ..i18n import tr as _tr
from .theme import STOPS


def _build_colormap():
    """ZH: 由主题色标构造 256 级 RGB 查找表（与热图一致），仅用于已接正常点。 EN: Build the 256-step RGB lookup table from theme stops (same as heatmap), used only for wired ok points."""
    cols = [QColor(s) for s in STOPS]
    out = []
    steps = max(1, len(cols) - 1)
    for i in range(256):
        f = i / 255.0 * steps
        k = min(int(f), steps - 1)
        a, b = cols[k], cols[k + 1]
        t = f - k
        out.append((round(a.red() + (b.red() - a.red()) * t),
                    round(a.green() + (b.green() - a.green()) * t),
                    round(a.blue() + (b.blue() - a.blue()) * t)))
    return out


COLORMAP = _build_colormap()
QUALITY_KEYS = {
    "ok": "ui.board_raw.q_ok", "reserved": "ui.board_raw.q_reserved", "saturated": "ui.board_raw.q_saturated",
    "over_range": "ui.board_raw.q_over_range", "invalid": "ui.board_raw.q_invalid",
}


def _qcolor(value, fallback: str = "#808080") -> QColor:
    """ZH: 安全构造 QColor。 EN: Safely construct a QColor."""
    c = QColor(str(value or fallback))
    return c if c.isValid() else QColor(fallback)


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    """ZH: 两色线性混合。 EN: Linear mix of two colours."""
    t = max(0.0, min(1.0, float(t)))
    return QColor(round(a.red() + (b.red() - a.red()) * t),
                  round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def _luminance(c: QColor) -> float:
    """ZH: 简单亮度（选前景黑/白）。 EN: Simple luminance (picks black/white foreground)."""
    return 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()


def _local_qss(colors) -> str:
    """ZH: 只读诊断页自带的轻量主题样式（不依赖主窗口 QSS，离屏截图与嵌入都一致）。 EN: Lightweight theme style bundled with the diagnostic page (independent of main-window QSS; consistent offscreen and embedded)."""
    c = dict(colors or {})
    panel = c.get("panel", "#FFFFFF")
    bg = c.get("bg", "#F2F2F2")
    text = c.get("text", "#222222")
    weak = c.get("weak", "#666666")
    border = c.get("border", "#CCCCCC")
    accent = c.get("accent", "#4488CC")
    warn = c.get("warn", "#B26A00")
    error = c.get("error", "#A52A1A")
    ok = c.get("ok", "#1F6B3A")
    return (
        "QWidget#brRoot { background: " + str(panel) + "; color: " + str(text) + "; }"
        "QDialog#brDialog { background: " + str(panel) + "; color: " + str(text) + "; }"
        "QLabel#brTitle { color: " + str(text) + "; font-size: 15px; font-weight: 600; }"
        "QLabel#brSubtitle { color: " + str(weak) + "; }"
        "QLabel#brBadge { color: " + str(accent) + "; border: 1px solid " + str(border) + "; border-radius: 4px; padding: 2px 8px; background: " + str(bg) + "; }"
        "QFrame#brCard { background: " + str(panel) + "; border: 1px solid " + str(border) + "; border-radius: 6px; }"
        "QLabel#brHeading { color: " + str(text) + "; font-weight: 600; }"
        "QLabel#brText { color: " + str(text) + "; }"
        "QLabel#brSmall { color: " + str(weak) + "; }"
        "QLabel#brWarn { color: " + str(warn) + "; }"
        "QLabel#brError { color: " + str(error) + "; }"
        "QLabel#brOk { color: " + str(ok) + "; }"
        "QPushButton { background: " + str(panel) + "; color: " + str(text) + "; border: 1px solid " + str(border) + "; padding: 4px 12px; border-radius: 4px; }"
        "QPushButton:focus { border: 1px solid " + str(accent) + "; }"
    )


class BoardRawMatrixWidget(QWidget):
    """ZH: 10x10 … 12x12 板端原始矩阵只读绘制：已接正常按逻辑色标着色，坏点标×，未接格灰显并画斜线；支持鼠标/方向键选格。
    EN: Read-only painter for the raw board matrix: wired ok points use the logical colour scale, bad points show a cross, unused cells are greyed and hatched; mouse/arrow-key selection."""

    cellSelected = Signal(int, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(360, 300)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.diag = None
        self.colors = {}
        self.sel_r = 0
        self.sel_c = 0
        self.hover = None
        self.area = QRectF()
        self.cell = 0.0
        self.empty_text = _tr("ui.board_raw.empty")
        self._range = (1.0, 2.0)

    @property
    def geometry(self):
        """ZH: 当前诊断对应的几何（无数据时为 None）。 EN: Geometry behind the current diagnostic (None without data)."""
        return self.diag.geometry if self.diag is not None else None

    def set_theme(self, colors):
        """ZH: 更新主题颜色。 EN: Update theme colours."""
        self.colors = dict(colors or {})
        self.update()

    def set_data(self, geometry, raw_codes=None):
        """ZH: 设置几何与原始帧（或直接设置诊断快照/清空）；保留当前选点并钳制到新尺寸。 EN: Set geometry and raw frame (or a BoardDiagnostic / None); keeps the selection clamped to the new size."""
        if geometry is None:
            self.clear()
            return
        if isinstance(geometry, BoardDiagnostic):
            diag = geometry
        else:
            geo = geometry if isinstance(geometry, ArrayGeometry) else ArrayGeometry.from_spec(geometry)
            diag = geo.board_diagnostic(raw_codes) if raw_codes is not None else None
        self.set_diagnostic(diag)

    def set_diagnostic(self, diag):
        """ZH: 直接设置诊断快照（None 为清空）。 EN: Set the diagnostic snapshot directly (None clears)."""
        self.diag = diag
        if diag is not None:
            self.sel_r = min(max(0, self.sel_r), diag.row_count - 1)
            self.sel_c = min(max(0, self.sel_c), diag.col_count - 1)
            self._range = diag.geometry.colormap_range(diag.board_codes.reshape(-1))
        else:
            self.hover = None
        self.update()

    def clear(self, text: str | None = None):
        """ZH: 清空矩阵（可给空态文本）。 EN: Clear the matrix (optional empty-state text)."""
        self.diag = None
        self.hover = None
        if text is not None:
            self.empty_text = str(text)
        self.update()

    def set_empty_text(self, text: str):
        """ZH: 设置空态提示。 EN: Set empty-state text."""
        self.empty_text = str(text or "")
        self.update()

    def select(self, r: int, c: int, emit: bool = True):
        """ZH: 选择板端格（0 基），可控制是否发信号。 EN: Select a board cell (0-based), optionally emitting the signal."""
        if self.diag is None:
            return
        r = max(0, min(self.diag.row_count - 1, int(r)))
        c = max(0, min(self.diag.col_count - 1, int(c)))
        if (r, c) != (self.sel_r, self.sel_c):
            self.sel_r, self.sel_c = r, c
            if emit:
                self.cellSelected.emit(r, c)
        self.update()

    def selected_cell(self):
        """ZH: 当前选中格的诊断信息字典（无数据为 None）。 EN: Diagnostic dict for the selected cell (None without data)."""
        if self.diag is None:
            return None
        return self.diag.cell(self.sel_r + 1, self.sel_c + 1)

    def cell_status(self, r: int, c: int) -> str:
        """ZH: 指定格状态（used_ok/used_bad/unused/unused_active）。 EN: Status of a cell (used_ok/used_bad/unused/unused_active)."""
        if self.diag is None:
            return ""
        return str(self.diag.cell(r + 1, c + 1)["status"])

    def _color_t(self, ohm) -> float:
        """ZH: 电阻 → 0..1 色标位置（对数为主，非法返回 0）。 EN: Resistance -> 0..1 colour position (log scale when positive, 0 otherwise)."""
        try:
            v = float(ohm)
        except Exception:
            return 0.0
        lo, hi = self._range
        if not (math.isfinite(v) and v > 0 and lo > 0 and hi > lo):
            return 0.0
        a, b = math.log10(lo), math.log10(hi)
        t = (math.log10(v) - a) / (b - a) if b != a else 0.0
        return max(0.0, min(1.0, t))

    def cell_fill(self, r: int, c: int) -> QColor:
        """ZH: 某格填充色（测试与绘制共用）：未接恒为灰色；坏点为错误色混合；已接正常按逻辑色标。 EN: Fill colour of a cell (shared by painting and tests): unused is always grey, bad uses a mix of the error colour, wired ok uses the logical colour scale."""
        colors = self.colors or {}
        panel = _qcolor(colors.get("panel"), "#FFFFFF")
        weak = _qcolor(colors.get("weak"), "#666666")
        error = _qcolor(colors.get("error"), "#A52A1A")
        if self.diag is None:
            return panel
        cell = self.diag.cell(r + 1, c + 1)
        if not cell["used"]:
            base = _mix(panel, weak, 0.42)
            if cell["status"] == CELL_UNUSED_ACTIVE:
                base = _mix(base, _qcolor(colors.get("warn"), "#B26A00"), 0.18)
            return base
        if cell["status"] == CELL_USED_BAD:
            return _mix(panel, error, 0.58)
        rgb = COLORMAP[int(round(self._color_t(cell.get("ohm")) * 255))]
        return QColor(rgb[0], rgb[1], rgb[2])

    def cell_rect(self, r: int, c: int) -> QRectF:
        """ZH: 第 r 行第 c 列（0 基）格的控件矩形（测试点击/像素采样用）。 EN: Widget rectangle of cell (r, c) 0-based (for test clicks/pixel sampling)."""
        if self.diag is None:
            return QRectF()
        return QRectF(self.area.left() + c * self.cell, self.area.top() + r * self.cell, self.cell, self.cell)

    def _grid_metrics(self):
        """ZH: 计算矩阵区域与格宽（行/列标签留白）。 EN: Compute matrix area and cell size (reserving row/col label margins)."""
        left, top, right, bottom = 78, 50, 14, 14
        availw = max(20.0, self.width() - left - right)
        availh = max(20.0, self.height() - top - bottom)
        rows = self.diag.row_count if self.diag is not None else 0
        cols = self.diag.col_count if self.diag is not None else 0
        if rows <= 0 or cols <= 0:
            return QRectF(), 0.0
        cell = min(availw / cols, availh / rows)
        w, h = cell * cols, cell * rows
        x0 = left + (availw - w) / 2.0
        y0 = top + (availh - h) / 2.0
        return QRectF(x0, y0, w, h), cell

    def _cell_at(self, pos):
        """ZH: 控件坐标 → 0 基板端格（边缘钳制）。 EN: Widget coordinates -> 0-based board cell (edge clamped)."""
        if self.diag is None or self.cell <= 0:
            return 0, 0
        r = int((pos.y() - self.area.top()) / self.cell)
        c = int((pos.x() - self.area.left()) / self.cell)
        return max(0, min(self.diag.row_count - 1, r)), max(0, min(self.diag.col_count - 1, c))

    def mousePressEvent(self, e):
        """ZH: 左键点击选中格；只改变只读查看选点。 EN: Left click selects a cell; only changes the read-only inspection selection."""
        if self.diag is not None and e.button() == Qt.LeftButton and self.area.contains(e.position()):
            r, c = self._cell_at(e.position())
            self.select(r, c)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        """ZH: 悬停高亮提示。 EN: Hover highlight."""
        if self.diag is not None and self.area.contains(e.position()):
            hit = self._cell_at(e.position())
            if hit != self.hover:
                self.hover = hit
                self.update()
        elif self.hover is not None:
            self.hover = None
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        """ZH: 离开时清除悬停。 EN: Clear hover on leave."""
        if self.hover is not None:
            self.hover = None
            self.update()
        super().leaveEvent(e)

    def keyPressEvent(self, e):
        """ZH: 方向键移动选点（只读查看）。 EN: Arrow keys move the inspection selection (read-only)."""
        moves = {Qt.Key_Left: (0, -1), Qt.Key_Right: (0, 1), Qt.Key_Up: (-1, 0), Qt.Key_Down: (1, 0)}
        if self.diag is not None and e.key() in moves:
            dr, dc = moves[e.key()]
            self.select(self.sel_r + dr, self.sel_c + dc)
            e.accept()
            return
        super().keyPressEvent(e)

    def paintEvent(self, event):
        """ZH: 绘制矩阵、灰显未接、标记坏点/异常未接、行列标签与选中框。 EN: Paint the matrix, grey unused cells, mark bad/active-unused cells, axis labels and selection."""
        q = QPainter(self)
        try:
            self._draw(q)
        finally:
            q.end()

    def _draw(self, q: QPainter):
        """ZH: 实际绘制实现。 EN: Actual painting implementation."""
        colors = self.colors or {}
        panel = _qcolor(colors.get("panel"), "#FFFFFF")
        text = _qcolor(colors.get("text"), "#222222")
        weak = _qcolor(colors.get("weak"), "#666666")
        border = _qcolor(colors.get("border"), "#CCCCCC")
        accent = _qcolor(colors.get("accent"), "#4488CC")
        warn = _qcolor(colors.get("warn"), "#B26A00")
        q.fillRect(self.rect(), panel)
        if self.diag is None:
            q.setPen(weak)
            q.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.empty_text)
            return
        self.area, self.cell = self._grid_metrics()
        cell = self.cell
        diag = self.diag
        small = QFont(q.font())
        small.setPointSize(7)
        tiny = QFont(q.font())
        tiny.setPointSize(6)
        for r in range(diag.row_count):
            for c in range(diag.col_count):
                rect = self.cell_rect(r, c)
                data = diag.cell(r + 1, c + 1)
                fill = self.cell_fill(r, c)
                q.fillRect(rect, fill)
                if not data["used"]:
                    # ZH: 未接格画斜线并保留原始码（灰显，可查）。 EN: Unused cells get hatching and keep the raw code (greyed, inspectable).
                    pen = QPen(_mix(weak, panel, 0.45))
                    pen.setWidthF(1.0)
                    q.setPen(pen)
                    q.drawLine(rect.topLeft(), rect.bottomRight())
                    q.drawLine(rect.topRight(), rect.bottomLeft())
                    if cell >= 22:
                        q.setFont(tiny)
                        q.setPen(_mix(weak, panel, 0.15))
                        q.drawText(rect.adjusted(1, 1, -1, -1), Qt.AlignCenter, str(data["code"]))
                    if data["status"] == CELL_UNUSED_ACTIVE:
                        pen2 = QPen(warn)
                        pen2.setWidthF(2.0)
                        q.setPen(pen2)
                        q.drawRect(rect.adjusted(1, 1, -1, -1))
                else:
                    fg = QColor(20, 20, 20) if _luminance(fill) > 140 else QColor(245, 245, 245)
                    if data["bad"]:
                        q.setFont(small)
                        q.setPen(QColor(255, 235, 225))
                        if cell >= 18:
                            q.drawText(rect, Qt.AlignCenter, "×")
                    elif cell >= 22:
                        q.setFont(tiny)
                        q.setPen(fg)
                        q.drawText(rect, Qt.AlignCenter, str(data["code"]))
        # grid | ZH: 网格
        q.setPen(QPen(_mix(border, panel, 0.25), 1.0))
        for r in range(diag.row_count + 1):
            y = self.area.top() + r * cell
            q.drawLine(int(self.area.left()), int(y), int(self.area.right()), int(y))
        for c in range(diag.col_count + 1):
            x = self.area.left() + c * cell
            q.drawLine(int(x), int(self.area.top()), int(x), int(self.area.bottom()))
        # labels | ZH: 行列标签（板端编号 + 映射到的传感器线/未接）
        q.setFont(small)
        for r in range(diag.row_count):
            info = diag.row_labels[r] if r < len(diag.row_labels) else {"label": f"R{r + 1}", "used": False}
            y = self.area.top() + r * cell
            q.setPen(text if info.get("used") else weak)
            q.drawText(QRectF(0, y, 30, cell), Qt.AlignRight | Qt.AlignVCenter, str(info.get("label", f"R{r + 1}")))
            sub = ("→" + str(info.get("sensor_label"))) if info.get("used") and info.get("sensor_label") else _tr("ui.board_raw.unused_short")
            q.setPen(weak)
            q.drawText(QRectF(33, y, 45, cell), Qt.AlignLeft | Qt.AlignVCenter, sub)
        for c in range(diag.col_count):
            info = diag.col_labels[c] if c < len(diag.col_labels) else {"label": f"C{c + 1}", "used": False}
            x = self.area.left() + c * cell
            q.setPen(text if info.get("used") else weak)
            q.drawText(QRectF(x, 2, cell, 18), Qt.AlignCenter, str(info.get("label", f"C{c + 1}")))
            sub = ("→" + str(info.get("sensor_label"))) if info.get("used") and info.get("sensor_label") else _tr("ui.board_raw.unused_short")
            q.setPen(weak)
            q.drawText(QRectF(x, 20, cell, 16), Qt.AlignCenter, sub)
        if diag.geometry.axis_swap:
            q.setPen(warn)
            q.drawText(QRectF(4, self.area.top(), 70, 16), Qt.AlignLeft | Qt.AlignVCenter, _tr("ui.board_raw.swap_short"))
        # selected row/column header bars make the read-only selection obvious | ZH: 选中行/列头部标记让只读选点更醒目
        q.fillRect(QRectF(0, self.area.top() + self.sel_r * cell + 2, 5, max(4.0, cell - 4)), accent)
        q.fillRect(QRectF(self.area.left() + self.sel_c * cell + 2, 4, max(4.0, cell - 4), 5), accent)
        # hover / selection | ZH: 悬停与选中框
        if self.hover is not None and self.hover != (self.sel_r, self.sel_c):
            hr, hc = self.hover
            pen = QPen(_mix(accent, panel, 0.25))
            pen.setWidthF(1.0)
            q.setPen(pen)
            q.drawRect(self.cell_rect(hr, hc).adjusted(1, 1, -1, -1))
        sel = self.cell_rect(self.sel_r, self.sel_c)
        pen2 = QPen(QColor(255, 255, 255) if _luminance(accent) < 150 else QColor(15, 15, 15))
        pen2.setWidthF(5.0)
        q.setPen(pen2)
        q.drawRect(sel.adjusted(1.5, 1.5, -1.5, -1.5))
        pen = QPen(accent)
        pen.setWidthF(4.0)
        q.setPen(pen)
        q.drawRect(sel.adjusted(2.5, 2.5, -2.5, -2.5))


class BoardRawDiagnosticWidget(QWidget):
    """ZH: 只读板端诊断面板：矩阵 + 图例 + 选中格原始读数/质量/映射 + 未接/坏点/复查说明；可作页面嵌入主窗口。
    EN: Read-only board diagnostic panel: matrix + legend + selected cell raw code/quality/mapping + unused/bad/review notes; embeddable as a page in the main window."""

    def __init__(self, parent=None, *, geometry=None, raw_codes=None, board_label: str = "L1",
                 sensor_label: str = "", theme_colors=None):
        super().__init__(parent)
        self.setObjectName("brRoot")
        self.read_only = True
        self.commands = ()
        self.board_label = str(board_label or "L1")
        self.sensor_label = str(sensor_label or "")
        self.colors = dict(theme_colors or {})
        self._geo = None
        self._diag = None
        self._legend_swatches = {}
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(8)
        head = QHBoxLayout()
        head.setSpacing(8)
        self.title_label = QLabel("")
        self.title_label.setObjectName("brTitle")
        head.addWidget(self.title_label)
        head.addStretch(1)
        self.badge_label = QLabel("")
        self.badge_label.setObjectName("brBadge")
        head.addWidget(self.badge_label)
        root.addLayout(head)
        self.subtitle_label = QLabel("")
        self.subtitle_label.setObjectName("brSubtitle")
        self.subtitle_label.setWordWrap(True)
        root.addWidget(self.subtitle_label)
        body = QHBoxLayout()
        body.setSpacing(12)
        left = QVBoxLayout()
        left.setSpacing(6)
        self.matrix_title = QLabel("")
        self.matrix_title.setObjectName("brHeading")
        left.addWidget(self.matrix_title)
        self.matrix = BoardRawMatrixWidget(self)
        left.addWidget(self.matrix, 1)
        legend_wrap = QFrame(self)
        legend_wrap.setObjectName("brCard")
        legend_lay = QVBoxLayout(legend_wrap)
        legend_lay.setContentsMargins(8, 6, 8, 6)
        legend_lay.setSpacing(4)
        self.legend_title = QLabel("")
        self.legend_title.setObjectName("brHeading")
        legend_lay.addWidget(self.legend_title)
        self.legend_labels = {}
        for key in ("used", "bad", "unused", "unused_active"):
            row = QHBoxLayout()
            row.setSpacing(6)
            sw = QLabel("")
            sw.setFixedSize(14, 14)
            row.addWidget(sw)
            lab = QLabel("")
            lab.setObjectName("brSmall")
            lab.setWordWrap(True)
            row.addWidget(lab, 1)
            legend_lay.addLayout(row)
            self._legend_swatches[key] = sw
            self.legend_labels[key] = lab
        left.addWidget(legend_wrap)
        body.addLayout(left, 1)
        self.detail_card = QFrame(self)
        self.detail_card.setObjectName("brCard")
        self.detail_card.setMinimumWidth(260)
        self.detail_card.setMaximumWidth(380)
        dl = QVBoxLayout(self.detail_card)
        dl.setContentsMargins(10, 8, 10, 8)
        dl.setSpacing(5)
        self.inspect_title = QLabel("")
        self.inspect_title.setObjectName("brHeading")
        dl.addWidget(self.inspect_title)
        self.detail_board = QLabel("")
        self.detail_board.setObjectName("brText")
        self.detail_board.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dl.addWidget(self.detail_board)
        self.detail_mapping = QLabel("")
        self.detail_mapping.setObjectName("brText")
        self.detail_mapping.setWordWrap(True)
        dl.addWidget(self.detail_mapping)
        self.detail_code = QLabel("")
        self.detail_code.setObjectName("brText")
        self.detail_code.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dl.addWidget(self.detail_code)
        self.detail_ohm = QLabel("")
        self.detail_ohm.setObjectName("brText")
        dl.addWidget(self.detail_ohm)
        self.detail_note = QLabel("")
        self.detail_note.setObjectName("brSmall")
        self.detail_note.setWordWrap(True)
        dl.addWidget(self.detail_note)
        self.detail_review = QLabel("")
        self.detail_review.setObjectName("brWarn")
        self.detail_review.setWordWrap(True)
        dl.addWidget(self.detail_review)
        self.pick_hint = QLabel("")
        self.pick_hint.setObjectName("brSmall")
        self.pick_hint.setWordWrap(True)
        dl.addWidget(self.pick_hint)
        dl.addSpacing(4)
        self.summary_label = QLabel("")
        self.summary_label.setObjectName("brText")
        self.summary_label.setWordWrap(True)
        dl.addWidget(self.summary_label)
        self.review_label = QLabel("")
        self.review_label.setObjectName("brWarn")
        self.review_label.setWordWrap(True)
        dl.addWidget(self.review_label)
        self.axis_note = QLabel("")
        self.axis_note.setObjectName("brWarn")
        self.axis_note.setWordWrap(True)
        dl.addWidget(self.axis_note)
        self.stats_note = QLabel("")
        self.stats_note.setObjectName("brSmall")
        self.stats_note.setWordWrap(True)
        dl.addWidget(self.stats_note)
        self.readonly_note = QLabel("")
        self.readonly_note.setObjectName("brSmall")
        self.readonly_note.setWordWrap(True)
        dl.addWidget(self.readonly_note)
        dl.addStretch(1)
        body.addWidget(self.detail_card, 0)
        root.addLayout(body, 1)
        self.status_label = QLabel("")
        self.status_label.setObjectName("brSmall")
        self.status_label.setWordWrap(True)
        root.addWidget(self.status_label)
        self.matrix.cellSelected.connect(self._on_cell_selected)
        self.apply_theme(self.colors)
        self.retranslate()
        if geometry is not None:
            self.set_data(geometry, raw_codes)
        else:
            self.matrix.clear()
            self.update_detail()
            self.update_summary()

    @property
    def geometry(self):
        """ZH: 当前几何（无数据为 None）。 EN: Current geometry (None without data)."""
        return self._geo

    @property
    def diag(self):
        """ZH: 当前诊断快照（无帧为 None）。 EN: Current diagnostic snapshot (None without a frame)."""
        return self._diag

    def command_names(self) -> tuple:
        """ZH: 本页可发出的采集/写映射命令为空（只读）。 EN: Acquisition/mapping-write commands issued by this page: none (read-only)."""
        return tuple(self.commands)

    def apply_theme(self, colors):
        """ZH: 应用主题颜色（面板 QSS、矩阵、图例色块）。 EN: Apply theme colours (panel QSS, matrix, legend swatches)."""
        self.colors = dict(colors or {})
        self.setStyleSheet(_local_qss(self.colors))
        self.matrix.set_theme(self.colors)
        c = self.colors
        panel = _qcolor(c.get("panel"), "#FFFFFF")
        weak = _qcolor(c.get("weak"), "#666666")
        border = _qcolor(c.get("border"), "#CCCCCC")
        error = _qcolor(c.get("error"), "#A52A1A")
        warn = _qcolor(c.get("warn"), "#B26A00")
        unused = _mix(panel, weak, 0.42)
        swatches = {
            "used": (QColor(*COLORMAP[150]), border),
            "bad": (_mix(panel, error, 0.58), border),
            "unused": (unused, border),
            "unused_active": (_mix(unused, warn, 0.22), warn),
        }
        for key, (fill, edge) in swatches.items():
            sw = self._legend_swatches.get(key)
            if sw is not None:
                sw.setStyleSheet(f"background: {fill.name()}; border: 1px solid {edge.name()};")
        self.update_summary()

    def set_theme(self, colors):
        """ZH: apply_theme 的别名。 EN: Alias of apply_theme."""
        self.apply_theme(colors)

    def set_data(self, geometry, raw_codes=None, *, board_label: str | None = None, sensor_label: str | None = None):
        """ZH: 设置几何与原始帧（可传 BoardDiagnostic；raw_codes=None 显示空态）。 EN: Set geometry and raw frame (BoardDiagnostic accepted; raw_codes=None shows empty state)."""
        if board_label is not None:
            self.board_label = str(board_label or "L1")
        if sensor_label is not None:
            self.sensor_label = str(sensor_label or "")
        if geometry is None:
            self._geo = None
            self._diag = None
            self.matrix.clear()
        elif isinstance(geometry, BoardDiagnostic):
            self._diag = geometry
            self._geo = geometry.geometry
            self.matrix.set_diagnostic(geometry)
        else:
            geo = geometry if isinstance(geometry, ArrayGeometry) else ArrayGeometry.from_spec(geometry)
            self._geo = geo
            if raw_codes is None:
                self._diag = None
                self.matrix.clear()
            else:
                self._diag = geo.board_diagnostic(raw_codes)
                self.matrix.set_diagnostic(self._diag)
        self.retranslate()

    def _on_cell_selected(self, r: int, c: int):
        """ZH: 矩阵选点变化 → 刷新右侧详情（只读，不触发采集）。 EN: Matrix selection changed -> refresh right-side details (read-only, no acquisition side effects)."""
        self.update_detail()

    def retranslate(self):
        """ZH: 重新渲染全部文案（语言切换时调用）。 EN: Re-render all texts (called on language change)."""
        self.title_label.setText(_tr("ui.board_raw.title"))
        self.badge_label.setText(_tr("ui.board_raw.badge"))
        self.legend_title.setText(_tr("ui.board_raw.legend_title"))
        self.legend_labels["used"].setText(_tr("ui.board_raw.legend_used"))
        self.legend_labels["bad"].setText(_tr("ui.board_raw.legend_bad"))
        self.legend_labels["unused"].setText(_tr("ui.board_raw.legend_unused"))
        self.legend_labels["unused_active"].setText(_tr("ui.board_raw.legend_unused_active"))
        self.inspect_title.setText(_tr("ui.board_raw.inspect_title"))
        self.pick_hint.setText(_tr("ui.board_raw.pick_hint"))
        self.matrix.set_empty_text(_tr("ui.board_raw.empty"))
        self.update_summary()
        self.update_detail()

    def _quality_text(self, cell) -> str:
        """ZH: 质量枚举 → 当前语言文案。 EN: Quality enum -> current-language text."""
        key = QUALITY_KEYS.get(str(cell.get("quality")), "ui.board_raw.q_invalid")
        return str(_tr(key))

    def update_detail(self):
        """ZH: 刷新选中格详情（板端坐标、逻辑点或未接、原码/质量/电阻、坏点/未接/复查说明）。 EN: Refresh selected-cell details (board coordinate, logical point or unused, raw code/quality/ohm, bad/unused/review notes)."""
        cell = self.matrix.selected_cell()
        if cell is None:
            self.detail_board.setText("—")
            self.detail_mapping.setText("")
            self.detail_code.setText("")
            self.detail_ohm.setText("")
            self.detail_note.setText("")
            self.detail_note.setObjectName("brSmall")
            self.detail_review.setText("")
            self.detail_review.setVisible(False)
            self._repolish(self.detail_note)
            return
        self.detail_board.setText(_tr("ui.board_raw.cell_board", row=cell["board_row"], col=cell["board_col"]))
        qtext = self._quality_text(cell)
        self.detail_code.setText(_tr("ui.board_raw.raw_code", code=cell["code"], quality=qtext))
        if cell.get("ohm") is not None:
            self.detail_ohm.setText(_tr("ui.board_raw.ohm", ohm=r16.format_ohm(cell["ohm"])))
            self.detail_ohm.setVisible(True)
        else:
            self.detail_ohm.setText("")
            self.detail_ohm.setVisible(False)
        if cell["used"]:
            self.detail_mapping.setText(_tr("ui.board_raw.cell_sensor", row=cell["sensor_row"], col=cell["sensor_col"]))
            if cell["bad"]:
                self.detail_note.setText(_tr("ui.board_raw.cell_bad"))
                self.detail_note.setObjectName("brError")
            else:
                self.detail_note.setText(_tr("ui.board_raw.cell_ok"))
                self.detail_note.setObjectName("brSmall")
        else:
            self.detail_mapping.setText(_tr("ui.board_raw.cell_unused"))
            if cell["status"] == CELL_UNUSED_ACTIVE:
                self.detail_note.setText(_tr("ui.board_raw.cell_unused_active"))
                self.detail_note.setObjectName("brWarn")
            else:
                self.detail_note.setText(_tr("ui.board_raw.cell_unused"))
                self.detail_note.setObjectName("brSmall")
        self._repolish(self.detail_note)
        self.detail_review.setText(_tr("ui.board_raw.cell_review") if cell["review_suggested"] else "")
        self.detail_review.setVisible(bool(cell["review_suggested"]))

    def _repolish(self, widget):
        """ZH: 对象名变化后重新应用 QSS。 EN: Re-apply QSS after the object name changed."""
        try:
            widget.style().unpolish(widget)
            widget.style().polish(widget)
        except Exception:
            pass

    def update_summary(self):
        """ZH: 刷新标题、副标题、摘要、未接复查、轴交换说明与只读提示。 EN: Refresh title, subtitle, summary, unused review, axis-swap note and read-only notes."""
        geo = self._geo
        diag = self._diag
        if geo is None:
            self.subtitle_label.setText(_tr("ui.board_raw.empty"))
            self.matrix_title.setText("")
            self.summary_label.setText("")
            self.review_label.setVisible(False)
            self.axis_note.setVisible(False)
            self.stats_note.setText("")
            self.readonly_note.setText(_tr("ui.board_raw.note_readonly"))
            self.status_label.setText("")
            return
        board_dim = f"{geo.board_rows}×{geo.board_cols}"
        sensor_dim = f"{geo.sensor_rows}×{geo.sensor_cols}"
        sensor_display = (self.sensor_label + " " + sensor_dim).strip() if self.sensor_label else sensor_dim
        self.subtitle_label.setText(_tr("ui.board_raw.subtitle", board=board_dim, sensor=sensor_display, points=geo.sensor_points))
        self.matrix_title.setText(_tr("ui.board_raw.matrix_title", board=board_dim))
        if diag is not None:
            summary = diag.summary()
            self.summary_label.setText(_tr("ui.board_raw.summary", board_points=summary["board_points"],
                                           used=summary["used_cells"], unused=summary["unused_cells"],
                                           logical=summary["logical_points"], ok=summary["logical_ok"],
                                           bad=summary["logical_bad"]))
            self.review_label.setText(_tr("ui.board_raw.review_suggested", count=summary["unused_ok_count"]))
            self.review_label.setVisible(bool(summary["review_suggested"]))
            self.status_label.setText(_tr("ui.board_raw.status_bar", used=summary["used_cells"],
                                          unused=summary["unused_cells"], bad=summary["logical_bad"]))
        else:
            self.summary_label.setText("")
            self.review_label.setVisible(False)
            self.status_label.setText(_tr("ui.board_raw.status_bar", used=geo.sensor_points, unused=geo.unused_points, bad=0))
        self.axis_note.setText(_tr("ui.board_raw.axis_swap_note"))
        self.axis_note.setVisible(bool(geo.axis_swap))
        self.stats_note.setText(_tr("ui.board_raw.note_unused", unused=geo.unused_points, board=board_dim))
        self.readonly_note.setText(_tr("ui.board_raw.note_readonly"))

    def cell_detail_text(self, board_row: int, board_col: int) -> dict:
        """ZH: 读取某板端格（一基）的详情文本快照（测试用，不改变选点）。 EN: Text snapshot for a board cell (1-based) (for tests; does not change selection)."""
        if self._diag is None:
            return {}
        cell = self._diag.cell(board_row, board_col)
        return {"cell": cell, "mapping": _tr("ui.board_raw.cell_sensor", row=cell["sensor_row"], col=cell["sensor_col"]) if cell["used"] else _tr("ui.board_raw.cell_unused"),
                "board": _tr("ui.board_raw.cell_board", row=cell["board_row"], col=cell["board_col"]),
                "code": _tr("ui.board_raw.raw_code", code=cell["code"], quality=self._quality_text(cell))}


class BoardRawDialog(QDialog):
    """ZH: “查看板端 12×12”只读诊断对话框：包装 BoardRawDiagnosticWidget，仅提供关闭按钮；无 START/STOP/录制/映射写入。
    EN: Read-only "View raw board 12×12" diagnostic dialog wrapping BoardRawDiagnosticWidget; only a Close button; no START/STOP, recording or mapping writes."""

    def __init__(self, parent=None, *, geometry=None, raw_codes=None, board_label: str = "L1",
                 sensor_label: str = "", theme_colors=None):
        super().__init__(parent)
        self.setObjectName("brDialog")
        self._theme_colors = dict(theme_colors or {})
        self.setWindowTitle(_tr("ui.board_raw.title"))
        self.setModal(False)
        self.read_only = True
        self.commands = ()
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)
        self.view = BoardRawDiagnosticWidget(self, geometry=None, board_label=board_label,
                                             sensor_label=sensor_label, theme_colors=theme_colors)
        lay.addWidget(self.view, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        self.close_btn = QPushButton(_tr("ui.board_raw.close"))
        self.close_btn.setObjectName("brCloseBtn")
        self.close_btn.clicked.connect(self.close)
        row.addWidget(self.close_btn)
        lay.addLayout(row)
        self.resize(1120, 780)
        self.setMinimumSize(780, 540)
        if self._theme_colors:
            self.setStyleSheet(_local_qss(self._theme_colors))
        if geometry is not None:
            self.set_data(geometry, raw_codes)

    @property
    def matrix(self):
        """ZH: 内部矩阵控件。 EN: Inner matrix widget."""
        return self.view.matrix

    @property
    def geometry(self):
        """ZH: 当前几何。 EN: Current geometry."""
        return self.view.geometry

    @property
    def diag(self):
        """ZH: 当前诊断快照。 EN: Current diagnostic snapshot."""
        return self.view.diag

    def set_data(self, geometry, raw_codes=None, *, board_label: str | None = None, sensor_label: str | None = None):
        """ZH: 更新对话框数据并刷新只读视图。 EN: Update dialog data and refresh the read-only view."""
        self.view.set_data(geometry, raw_codes, board_label=board_label, sensor_label=sensor_label)

    def set_theme_colors(self, colors):
        """ZH: 应用主题颜色（对话框与视图）。 EN: Apply theme colours (dialog and view)."""
        self._theme_colors = dict(colors or {})
        self.setStyleSheet(_local_qss(self._theme_colors))
        self.view.apply_theme(self._theme_colors)

    def retranslate(self):
        """ZH: 重新渲染标题与关闭按钮（语言切换时调用）。 EN: Re-render title and close button (on language change)."""
        self.setWindowTitle(_tr("ui.board_raw.title"))
        self.close_btn.setText(_tr("ui.board_raw.close"))
        self.view.retranslate()

    def command_names(self) -> tuple:
        """ZH: 本对话框可发出的采集/写映射命令为空（只读）。 EN: Acquisition/mapping-write commands emitted by this dialog: none (read-only)."""
        return tuple(self.commands)


def open_board_raw_dialog(parent, geometry, raw_codes=None, *, board_label: str = "L1", sensor_label: str = "",
                          theme_colors=None, show: bool = True):
    """ZH: 打开只读板端诊断对话框的便捷入口；不触碰任何采集会话、映射或记录。 EN: Convenience entry to open the read-only board diagnostic dialog; touches no acquisition session, mapping or recording."""
    dlg = BoardRawDialog(parent, geometry=geometry, raw_codes=raw_codes, board_label=board_label,
                         sensor_label=sensor_label, theme_colors=theme_colors)
    if show:
        dlg.show()
    return dlg


__all__ = ["BoardRawMatrixWidget", "BoardRawDiagnosticWidget", "BoardRawDialog", "open_board_raw_dialog", "COLORMAP"]