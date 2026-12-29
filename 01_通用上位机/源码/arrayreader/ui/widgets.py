"ZH: 定制绘制的热图和线图（CPU 光栅，无需 OpenGL）。\n\nEN: Custom-painted heatmap and line plots (CPU raster, no OpenGL needed)."
from __future__ import annotations
from ..i18n import tr as _tr

import math
from collections import deque

import numpy as np
from PySide6.QtCore import Qt, QRectF, QPointF, QSize, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QLinearGradient, QPainterPath, QFont, QPalette
from PySide6.QtWidgets import QWidget, QSizePolicy, QLabel

from .. import r16
from .theme import STOPS


def _make_colormap():
    cols = [QColor(s) for s in STOPS]
    arr = []
    for i in range(256):
        f = i / 255.0 * (len(cols) - 1)
        k = min(int(f), len(cols) - 2)
        a, b = cols[k], cols[k + 1]
        t = f - k
        arr.append((round(a.red() + (b.red() - a.red()) * t),
                    round(a.green() + (b.green() - a.green()) * t),
                    round(a.blue() + (b.blue() - a.blue()) * t)))
    return arr


COLORMAP = _make_colormap()


class ElidedLabel(QLabel):
    """ZH: 单行省略标签：保留完整文本与悬停提示，按实际宽度用省略号绘制。

    EN: Single-line elided label: keeps the full text and tooltip while painting an ellipsis to the actual width.
    """

    def __init__(self, text=""):
        super().__init__("")
        self._full_text = ""
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(0)
        self.setText(text)

    def setText(self, text):
        "ZH: 保存完整文本并刷新提示；显示文本不丢信息。 EN: Keep the full text and refresh the tooltip; no information is lost in the displayed text."
        self._full_text = "" if text is None else str(text)
        super().setText(self._full_text)
        self.setToolTip(self._full_text)
        self.update()

    def fullText(self) -> str:
        "ZH: 返回完整未省略文本。 EN: Return the full, unelided text."
        return self._full_text

    def paintEvent(self, event):
        "ZH: 使用主题前景色按当前宽度省略绘制。 EN: Paint using the themed foreground colour and elide to the current width."
        p = QPainter(self)
        try:
            p.setPen(self.palette().color(QPalette.WindowText))
            fm = self.fontMetrics()
            rect = self.contentsRect()
            text = fm.elidedText(self._full_text, Qt.ElideRight, max(1, rect.width()))
            p.drawText(rect, int(self.alignment() | Qt.AlignVCenter), text)
        finally:
            p.end()


class HeatmapWidget(QWidget):
    cellChanged = Signal(int, int)
    resized = Signal()

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        # ZH: 允许热图在日志展开的 520×360 最小窗口内收缩；底部信息按实际高度重排。
        # EN: Let the heatmap shrink inside the 520×360 minimum window with logs expanded; footer info reflows by actual height.
        self.setMinimumSize(220, 72)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.codes = None
        self.rows = 0
        self.cols = 0
        self.sel_r = 0
        self.sel_c = 0
        self.colors = {}
        self.area = QRectF()
        self.scale = "log"
        self.lock_range = False
        self.lo = None
        self.hi = None
        self._img = None
        self._img_key = None
        self.empty_text = _tr("msg.04863e99bfa1")
        self.empty_rows = 0
        self.empty_cols = 0
        self.demo_badge = ""
        self.valid_count = 0
        self.bad_count = 0
        self.bad_in_footer = False
        self.stamp = 0.0
        self.hover = None
        self.zoom = 1.0
        self.view_rect = QRectF()

    # ------------------------------------------------------------------ data | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  数据
    def set_data(self, codes, rows: int, cols: int, stamp=None):
        if codes is None or rows * cols == 0:
            self.codes = None
            self.rows = self.cols = 0
            self.empty_rows = self.empty_cols = 0
            self._img_key = None
            self.update()
            return
        arr = np.asarray(codes, dtype=np.uint16).reshape(rows, cols)
        self.codes = arr
        self.rows, self.cols = rows, cols
        self.sel_r = min(max(0, self.sel_r), rows - 1)
        self.sel_c = min(max(0, self.sel_c), cols - 1)
        self.stamp = stamp or 0.0
        q = r16.quality_codes(arr)
        self.valid_count = int((q == 0).sum())
        self.bad_count = int((q != 0).sum())
        if not self.lock_range:
            self._auto_range()
        self._img_key = None
        self.update()

    def set_empty_grid(self, rows: int, cols: int, text: str | None = None):
        """ZH: 无帧时按真实行列数显示空矩阵占位与等待提示；不填入任何假数据、进度或帧率。 EN: With no frames show an empty matrix skeleton at the real row/column size and a waiting hint; never injects fake data, progress or frame rate."""
        try:
            r, c = int(rows or 0), int(cols or 0)
        except Exception:
            r, c = 0, 0
        if r <= 0 or c <= 0:
            self.empty_rows = self.empty_cols = 0
        else:
            self.empty_rows, self.empty_cols = r, c
        if text is not None:
            self.empty_text = str(text)
        self.update()

    def _auto_range(self):
        if self.codes is None:
            return
        vals = self.codes[self.codes <= r16.MAX_CODE]
        if vals.size == 0:
            self.lo, self.hi = 1.0, 2.0
            return
        ohm = r16.R16_LUT[vals].astype(float)
        lo, hi = float(ohm.min()), float(ohm.max())
        if hi <= lo:
            hi = lo + max(1.0, abs(lo) * 0.05)
        self.lo, self.hi = lo, hi

    def set_scale(self, scale: str):
        if scale not in ("log", "linear"):
            return
        self.scale = scale
        self._img_key = None
        self.update()

    def set_lock(self, locked: bool):
        self.lock_range = bool(locked)
        if not locked:
            self._auto_range()
            self._img_key = None
        self.update()

    def set_zoom(self, zoom: float):
        "ZH: 设置矩阵局部缩放（1–4 倍，以当前选中格为中心）；不改变测量值或色标。 EN: Set matrix zoom (1–4x centred on the selected cell) without changing measurements or the colour scale."
        try:
            z = float(zoom)
        except Exception:
            return
        z = max(1.0, min(4.0, z))
        if abs(z - self.zoom) > 1e-6:
            self.zoom = z
            self.update()

    def zoom_by(self, factor: float):
        "ZH: 按倍率缩放矩阵。 EN: Multiply matrix zoom by a factor."
        self.set_zoom(self.zoom * float(factor))

    def reset_zoom(self):
        "ZH: 恢复适应窗口的 1 倍缩放。 EN: Restore 1x fit-to-window zoom."
        self.set_zoom(1.0)

    def set_theme(self, colors):
        self.colors = colors
        self.update()

    def select(self, r: int, c: int, emit: bool = True):
        if not self.rows:
            return
        r = max(0, min(self.rows - 1, int(r)))
        c = max(0, min(self.cols - 1, int(c)))
        if (r, c) != (self.sel_r, self.sel_c):
            self.sel_r, self.sel_c = r, c
            if emit:
                self.cellChanged.emit(r, c)
        self.update()

    @property
    def selected_index(self) -> int:
        return self.sel_r * self.cols + self.sel_c if self.cols else 0

    def selected_code(self):
        if self.codes is None:
            return None
        return int(self.codes[self.sel_r, self.sel_c])

    # ------------------------------------------------------------------ input | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  输入
    def _plot_contains(self, pos) -> bool:
        "ZH: 判断坐标是否在可见绘图区内（缩放时不含色标与坐标标签）。 EN: Whether a point is in the visible plot area (excluding colour bar and tick labels while zoomed)."
        if self.codes is None:
            return False
        if self.zoom > 1.0001:
            return self.view_rect.contains(pos)
        return self.area.contains(pos)

    def _cell_at(self, pos):
        "ZH: 将控件坐标映射到矩阵格，边缘钳制。 EN: Map widget coordinates to a matrix cell with edge clamping."
        r = int((pos.y() - self.area.top()) * self.rows / self.area.height())
        c = int((pos.x() - self.area.left()) * self.cols / self.area.width())
        return max(0, min(self.rows - 1, r)), max(0, min(self.cols - 1, c))

    def mousePressEvent(self, e):
        if not self._plot_contains(e.position()):
            return
        r, c = self._cell_at(e.position())
        self.select(r, c)

    def mouseDoubleClickEvent(self, e):
        "ZH: 双击热图恢复适应窗口（仅缩放，不改变选点或采集）。 EN: Double-click resets zoom only; selection and capture stay untouched."
        if e.button() == Qt.LeftButton:
            self.reset_zoom()
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def wheelEvent(self, e):
        "ZH: Ctrl+滚轮缩放矩阵；普通滚轮交给父级滚动。 EN: Ctrl+wheel zooms the matrix; a plain wheel scroll is passed to the parent."
        if (e.modifiers() & Qt.ControlModifier) and self.codes is not None:
            d = e.angleDelta().y()
            if d:
                self.zoom_by(1.15 if d > 0 else 1.0 / 1.15)
                e.accept()
                return
        super().wheelEvent(e)

    def keyPressEvent(self, e):
        d = {Qt.Key_Left: (0, -1), Qt.Key_Right: (0, 1), Qt.Key_Up: (-1, 0), Qt.Key_Down: (1, 0)}
        if e.key() in d and self.codes is not None:
            dr, dc = d[e.key()]
            self.select(self.sel_r + dr, self.sel_c + dc)
        else:
            super().keyPressEvent(e)

    # ------------------------------------------------------------------ paint | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  画
    def _build_image(self):
        key = (self.codes.tobytes()[:64], self.rows, self.cols, self.scale,
               round(self.lo or 0, 3), round(self.hi or 0, 3), self.codes.tobytes().__hash__())
        if key == self._img_key and self._img is not None:
            return self._img
        rows, cols = self.rows, self.cols
        buf = bytearray(rows * cols * 3)
        lo, hi = self.lo or 1.0, self.hi or 2.0
        if self.scale == "log" and lo > 0 and hi > 0:
            a, b = math.log10(lo), math.log10(hi)
        else:
            a, b = lo, hi
        for i, code in enumerate(self.codes.ravel()):
            if code > r16.MAX_CODE:
                rgb = (110, 110, 125) if int(code) == r16.INVALID else (150, 120, 100)
                t = None
            else:
                v = float(r16.R16_LUT[code])
                t = (math.log10(v) - a) / (b - a) if self.scale == "log" and v > 0 else (v - a) / (b - a if b != a else 1.0)
                t = 0.0 if t is None or math.isnan(t) else min(1.0, max(0.0, t))
                rgb = COLORMAP[int(round(t * 255))]
            off = i * 3
            buf[off] = rgb[0]
            buf[off + 1] = rgb[1]
            buf[off + 2] = rgb[2]
        img = QImage(bytes(buf), cols, rows, cols * 3, QImage.Format_RGB888).copy()
        self._img = img
        self._img_key = key
        return img

    def paintEvent(self, event):
        q = QPainter(self)
        try:
            self._draw(q)
        finally:
            q.end()

    def resizeEvent(self, event):
        "ZH: 尺寸变化后通知宿主按实际高度重排热图底部信息。 EN: Notify the host after a size change so the heatmap footer can reflow by actual height."
        super().resizeEvent(event)
        self.resized.emit()

    def set_bad_in_footer(self, enabled: bool):
        "ZH: 设置坏点数量是否改由外部独立标签显示；热图内只保留色标、范围与单位，不再向底部外边距借位。 EN: Set whether the bad-pixel count is shown by a separate external label; the widget keeps only the colour bar, range and unit labels and no longer borrows space from the bottom margin."
        enabled = bool(enabled)
        if enabled != self.bad_in_footer:
            self.bad_in_footer = enabled
            self.update()

    def footer_metrics(self):
        "ZH: 返回色标、单位/范围及坏点统计在控件内的绘制矩形，供高度适配与测试核对；紧凑模式不绘制坏点统计。 EN: Return in-widget draw rectangles for the colour bar, unit/range labels and bad-pixel count for height adaptation and tests; compact mode does not paint the bad-pixel count."
        w, h = self.width(), self.height()
        left, top, right_margin = 30, 24, 94
        bottom = 20 if self.bad_in_footer else 34
        availw = max(20, w - left - right_margin)
        availh = max(20, h - top - bottom)
        gx = left + availw + 8
        gh = min(availh, 320.0)
        gy = top + (availh - gh) / 2
        return {
            "bad_in_footer": bool(self.bad_in_footer),
            "left": left, "top": top, "right_margin": right_margin, "bottom": bottom,
            "avail_w": availw, "avail_h": availh, "gx": gx, "gy": gy, "gh": gh,
            "bar": (gx, gy, 10.0, gh),
            "unit": {"text": "Ω" if self.scale == "linear" else "Ω · log", "rect": (gx + 14, gy - 24, 66, 16)},
            "hi": {"text": r16.format_ohm(self.hi) if self.hi is not None else "", "rect": (gx + 14, gy - 6, 66, 18)},
            "lo": {"text": r16.format_ohm(self.lo) if self.lo is not None else "", "rect": (gx + 14, gy + gh - 16, 66, 18)},
            "bad": None if self.bad_in_footer else {"text": _tr("msg.b2a77fafd7ba", _0=self.bad_count), "rect": (gx, gy + gh + 8, 70, 18)},
        }

    def _draw(self, q):
        c = self.colors or {}
        w, h = self.width(), self.height()
        q.fillRect(self.rect(), QColor(c.get("panel", "#ffffff")))
        if self.codes is None:
            if self.empty_rows > 0 and self.empty_cols > 0:
                # ZH: 空矩阵占位：只画与目标尺寸一致的淡网格，不显示读数。 EN: Empty-matrix placeholder: only a faint grid at the target size, no readings.
                left = 30; top = 24; right_margin = 94; bottom = 20 if self.bad_in_footer else 34
                availw = max(20, w - left - right_margin); availh = max(20, h - top - bottom)
                side = max(18.0, min(availw, availh))
                gx = left + (availw - side) / 2.0; gy = top + (availh - side) / 2.0
                q.setPen(QPen(QColor(c.get("border", "#cfcfcf")), 1))
                rows, cols = int(self.empty_rows), int(self.empty_cols)
                for i in range(rows + 1):
                    yy = int(round(gy + i * side / max(1, rows)))
                    q.drawLine(int(round(gx)), yy, int(round(gx + side)), yy)
                for j in range(cols + 1):
                    xx = int(round(gx + j * side / max(1, cols)))
                    q.drawLine(xx, int(round(gy)), xx, int(round(gy + side)))
                q.fillRect(QRectF(gx, gy, side, side).adjusted(2, 2, -2, -2).toRect(), QColor(c.get("panel", "#ffffff")))
            q.setPen(QColor(c.get("weak", "#777777")))
            q.drawText(self.rect(), Qt.AlignCenter, self.empty_text)
            return
        left = 30
        top = 24
        right_margin = 94
        # ZH: 常规模式在控件内为坏点行预留独立底带；紧凑模式改由页脚标签显示，只需保留色标下边距。
        # EN: Regular mode reserves a dedicated bottom band inside the widget for the bad-pixel row; compact mode shows it in the footer label and only keeps the colour-bar bottom margin.
        bottom = 20 if self.bad_in_footer else 34
        availw = max(20, w - left - right_margin)
        availh = max(20, h - top - bottom)
        zoom = max(1.0, min(4.0, float(self.zoom)))
        fit = max(1.0, min(availw / self.cols, availh / self.rows))
        cell = fit * zoom
        aw, ah = cell * self.cols, cell * self.rows
        if zoom <= 1.0001:
            x0 = left + (availw - aw) / 2
            y0 = top + (availh - ah) / 2
        else:
            # ZH: 缩放时以选中格为中心，并保持矩阵覆盖视口、不露出空白边缘。
            # EN: While zoomed, centre on the selected cell and keep the matrix covering the viewport without blank edges.
            x0 = left + availw / 2.0 - (self.sel_c + 0.5) * cell
            y0 = top + availh / 2.0 - (self.sel_r + 0.5) * cell
            x0 = left + (availw - aw) / 2.0 if aw <= availw else min(left, max(left + availw - aw, x0))
            y0 = top + (availh - ah) / 2.0 if ah <= availh else min(top, max(top + availh - ah, y0))
        self.area = QRectF(x0, y0, aw, ah)
        self.view_rect = QRectF(left, top, availw, availh)
        img = self._build_image()
        q.save()
        if zoom > 1.0001:
            q.setClipRect(self.view_rect)
        q.setRenderHint(QPainter.SmoothPixmapTransform, False)
        q.drawImage(self.area, img)

        # sparse grid only for modest matrices (keeps drawing cheap on 100x100) | ZH: 稀疏网格仅适用于适度的矩阵（在 100x100 上绘制成本较低）
        if self.rows <= 32 and self.cols <= 32 and cell >= 8:
            pen = QPen(QColor(c.get("border", "#888888")))
            pen.setWidth(1)
            pen.setColor(QColor(c.get("border", "#888888")).lighter(110))
            q.setPen(pen)
            for i in range(self.rows + 1):
                y = y0 + i * cell
                q.drawLine(QPointF(x0, y), QPointF(x0 + aw, y))
            for j in range(self.cols + 1):
                x = x0 + j * cell
                q.drawLine(QPointF(x, y0), QPointF(x, y0 + ah))

        # invalid cells markers | ZH: 无效细胞标记（随图像一起裁切到视口）
        if self.bad_count:
            q.setPen(QPen(QColor("#ffdddd"), 1))
            for i in range(self.rows):
                for j in range(self.cols):
                    if int(self.codes[i, j]) > r16.MAX_CODE:
                        if cell >= 8:
                            q.drawText(QRectF(x0 + j * cell, y0 + i * cell, cell, cell),
                                       Qt.AlignCenter, "×")

        # selection outline | ZH: 选拔大纲
        sx = x0 + self.sel_c * cell
        sy = y0 + self.sel_r * cell
        sel = QRectF(sx, sy, cell, cell)
        q.setPen(QPen(QColor("#101010"), 3 if cell >= 14 else 2))
        q.drawRect(sel)
        q.setPen(QPen(QColor("#ffffff"), 1))
        q.drawRect(sel)

        # current cell small hint while hovering if any | ZH: 悬停时当前单元格的小提示（如果有）
        if self.hover and 0 <= self.hover[0] < self.rows and 0 <= self.hover[1] < self.cols:
            hr, hc = self.hover
            if (hr, hc) != (self.sel_r, self.sel_c):
                q.setPen(QPen(QColor(c.get("accent", "#4488cc")), 1))
                q.drawRect(QRectF(x0 + hc * cell, y0 + hr * cell, cell, cell))
        q.restore()

        # labels | ZH: 标签（只绘制视口内可见的行列，缩放时跟随矩阵移动）
        q.setPen(QColor(c.get("weak", "#777777")))
        f = QFont(q.font())
        f.setPointSize(8)
        q.setFont(f)
        step_r = max(1, int(math.ceil(26.0 / cell)))
        step_c = max(1, int(math.ceil(30.0 / cell)))
        row_first = max(0, int(math.floor((top - y0) / cell)))
        row_last = min(self.rows - 1, int(math.floor((top + availh - y0) / cell)))
        col_first = max(0, int(math.floor((left - x0) / cell)))
        col_last = min(self.cols - 1, int(math.floor((left + availw - x0) / cell)))
        if row_last >= row_first:
            start_i = (row_first // step_r) * step_r
            for i in range(start_i, row_last + 1, step_r):
                y = y0 + i * cell
                if y + cell >= top and y <= top + availh:
                    q.drawText(QRectF(0, y, 26, cell), Qt.AlignRight | Qt.AlignVCenter, str(i + 1))
        if col_last >= col_first:
            start_j = (col_first // step_c) * step_c
            for j in range(start_j, col_last + 1, step_c):
                x = x0 + j * cell
                if x + cell >= left and x <= left + availw:
                    q.drawText(QRectF(x, 4, max(30.0, cell), 18), Qt.AlignCenter, str(j + 1))

        # color bar independent of app theme | ZH: 颜色条独立于应用程序主题
        gx = left + availw + 8
        gh = min(availh, 320.0)
        gy = top + (availh - gh) / 2
        grad = QLinearGradient(gx, gy + gh, gx, gy)
        for k in range(len(STOPS)):
            grad.setColorAt(k / (len(STOPS) - 1), QColor(STOPS[k]))
        q.fillRect(QRectF(gx, gy, 10, gh), grad)
        q.setPen(QColor(c.get("text", "#222222")))
        q.drawText(QRectF(gx + 14, gy - 24, 66, 16), Qt.AlignLeft, "Ω" if self.scale == "linear" else "Ω · log")
        q.drawText(QRectF(gx + 14, gy - 6, 66, 18), Qt.AlignLeft, r16.format_ohm(self.hi))
        q.drawText(QRectF(gx + 14, gy + gh - 16, 66, 18), Qt.AlignLeft, r16.format_ohm(self.lo))
        if not self.bad_in_footer:
            q.drawText(QRectF(gx, gy + gh + 8, 70, 18), Qt.AlignLeft, _tr("msg.b2a77fafd7ba", _0=self.bad_count))

    def mouseMoveEvent(self, e):
        if self._plot_contains(e.position()):
            r, c = self._cell_at(e.position())
            if self.hover != (r, c):
                self.hover = (r, c)
                self.update()
        elif self.hover is not None:
            self.hover = None
            self.update()
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        "ZH: 鼠标离开时清除悬停格。 EN: Clear the hovered cell when the mouse leaves."
        if self.hover is not None:
            self.hover = None
            self.update()
        super().leaveEvent(e)


class LinePlot(QWidget):
    "ZH: 带有轴和最小/最大标签的小型多系列时间图（CPU Painter）。\n\nEN: Small multi-series time plot with axes and min/max labels (CPU painter)."

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(120)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.series = []
        self.colors = {}
        self.title = ""
        self.unit = ""
        self.empty = _tr("msg.b246458f20c8")

    def set_series(self, series, title="", unit=""):
        # series: list of (label, xs, ys, color or None) | ZH: 系列：列表（标签、xs、ys、颜色或无）
        self.series = list(series)
        self.title = title
        self.unit = unit
        self.update()

    def set_theme(self, colors):
        self.colors = colors
        self.update()

    def paintEvent(self, e):
        q = QPainter(self)
        try:
            self._draw(q)
        finally:
            q.end()

    def _draw(self, q):
        c = self.colors or {}
        w, h = self.width(), self.height()
        q.fillRect(self.rect(), QColor(c.get("panel", "#ffffff")))
        if not self.series or all(len(s[2]) == 0 for s in self.series):
            q.setPen(QColor(c.get("weak", "#777777")))
            q.drawText(self.rect(), Qt.AlignCenter, self.empty)
            return
        left, top, right, bottom = 52, 46, 46, 22
        plot = QRectF(left, top, max(10, w - left - right), max(10, h - top - bottom))
        allvals = [float(v) for s in self.series for v in s[2] if v is not None and not (isinstance(v, float) and math.isnan(v))]
        if not allvals:
            q.setPen(QColor(c.get("weak", "#777777")))
            q.drawText(self.rect(), Qt.AlignCenter, self.empty)
            return
        lo, hi = min(allvals), max(allvals)
        if hi <= lo:
            hi = lo + 1.0
        pad = (hi - lo) * 0.08
        lo -= pad
        hi += pad
        q.setPen(QColor(c.get("border", "#888888")))
        q.drawLine(QPointF(plot.left(), plot.bottom()), QPointF(plot.right(), plot.bottom()))
        q.drawLine(QPointF(plot.left(), plot.top()), QPointF(plot.left(), plot.bottom()))
        q.setPen(QColor(c.get("weak", "#777777")))
        q.drawText(QRectF(left, 2, max(10, w - left - right), 16), Qt.AlignLeft, self.title or self.unit)
        q.drawText(QRectF(w - right, 2, right, 16), Qt.AlignLeft, self.unit)
        q.drawText(QRectF(0, plot.top(), left - 6, 16), Qt.AlignRight, f"{hi:.4g}")
        q.drawText(QRectF(0, plot.bottom() - 16, left - 6, 16), Qt.AlignRight, f"{lo:.4g}")
        pal = [c.get("accent", "#4488cc"), c.get("ok", "#2a8a4a"), c.get("warn", "#b37400"),
               c.get("error", "#cc4444"), "#7a5ac8"]
        for i, s in enumerate(self.series):
            label, xs, ys = s[0], list(s[1]), list(s[2])
            if not xs:
                continue
            col = s[3] if len(s) > 3 and s[3] else pal[i % len(pal)]
            # x range common based on first series / all | ZH: x 系列通用基于第一个系列/所有
            xlo = min(float(x) for x in xs)
            xhi = max(float(x) for x in xs)
            if xhi <= xlo:
                xhi = xlo + 1.0
            path = QPainterPath()
            started = False
            for x, y in zip(xs, ys):
                if y is None or (isinstance(y, float) and math.isnan(y)):
                    started = False
                    continue
                px = plot.left() + (x - xlo) / (xhi - xlo) * plot.width()
                py = plot.bottom() - (float(y) - lo) / (hi - lo) * plot.height()
                if not started:
                    path.moveTo(px, py)
                    started = True
                else:
                    path.lineTo(px, py)
            q.setRenderHint(QPainter.Antialiasing, True)
            q.setPen(QPen(QColor(col), 2))
            q.drawPath(path)
            q.setPen(QColor(col))
            q.drawText(QRectF(plot.left() + 4 + i * 120, 24, 115, 16), Qt.AlignLeft, str(label))
