"ZH: 定制绘制的热图和线图（CPU 光栅，无需 OpenGL）。\n\nEN: Custom-painted heatmap and line plots (CPU raster, no OpenGL needed)."
from __future__ import annotations
from ..i18n import tr as _tr

import math
from collections import deque

import numpy as np
from PySide6.QtCore import Qt, QRectF, QPointF, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPen, QLinearGradient, QPainterPath, QFont
from PySide6.QtWidgets import QWidget, QSizePolicy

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


class HeatmapWidget(QWidget):
    cellChanged = Signal(int, int)

    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(220, 180)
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
        self.demo_badge = ""
        self.valid_count = 0
        self.bad_count = 0
        self.stamp = 0.0
        self.hover = None

    # ------------------------------------------------------------------ data | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  数据
    def set_data(self, codes, rows: int, cols: int, stamp=None):
        if codes is None or rows * cols == 0:
            self.codes = None
            self.rows = self.cols = 0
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
    def mousePressEvent(self, e):
        if self.codes is None or not self.area.contains(e.position()):
            return
        r = int((e.position().y() - self.area.top()) * self.rows / self.area.height())
        c = int((e.position().x() - self.area.left()) * self.cols / self.area.width())
        self.select(r, c)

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

    def _draw(self, q):
        c = self.colors or {}
        w, h = self.width(), self.height()
        q.fillRect(self.rect(), QColor(c.get("panel", "#ffffff")))
        if self.codes is None:
            q.setPen(QColor(c.get("weak", "#777777")))
            q.drawText(self.rect(), Qt.AlignCenter, self.empty_text)
            return
        left = 30
        top = 24
        right_margin = 78
        bottom = 20
        availw = max(20, w - left - right_margin)
        availh = max(20, h - top - bottom)
        cell = max(1.0, min(availw / self.cols, availh / self.rows))
        aw, ah = cell * self.cols, cell * self.rows
        x0 = left + (availw - aw) / 2
        y0 = top + (availh - ah) / 2
        self.area = QRectF(x0, y0, aw, ah)
        img = self._build_image()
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

        # labels | ZH: 标签
        q.setPen(QColor(c.get("weak", "#777777")))
        f = QFont(q.font())
        f.setPointSize(8)
        q.setFont(f)
        step_r = max(1, int(math.ceil(26.0 / cell)))
        step_c = max(1, int(math.ceil(30.0 / cell)))
        for i in range(0, self.rows, step_r):
            q.drawText(QRectF(0, y0 + i * cell, 26, cell), Qt.AlignRight | Qt.AlignVCenter, str(i + 1))
        for j in range(0, self.cols, step_c):
            q.drawText(QRectF(x0 + j * cell, 4, max(30.0, cell), 18), Qt.AlignCenter, str(j + 1))

        # invalid cells markers | ZH: 无效细胞标记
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

        # color bar independent of app theme | ZH: 颜色条独立于应用程序主题
        gx = self.area.right() + 18
        gh = min(self.area.height(), 320.0)
        gy = y0 + (ah - gh) / 2
        grad = QLinearGradient(gx, gy + gh, gx, gy)
        for k in range(len(STOPS)):
            grad.setColorAt(k / (len(STOPS) - 1), QColor(STOPS[k]))
        q.fillRect(QRectF(gx, gy, 10, gh), grad)
        q.setPen(QColor(c.get("text", "#222222")))
        q.drawText(QRectF(gx + 14, gy - 24, 66, 16), Qt.AlignLeft, "Ω" if self.scale == "linear" else "Ω · log")
        q.drawText(QRectF(gx + 14, gy - 6, 66, 18), Qt.AlignLeft, r16.format_ohm(self.hi))
        q.drawText(QRectF(gx + 14, gy + gh - 16, 66, 18), Qt.AlignLeft, r16.format_ohm(self.lo))
        q.drawText(QRectF(gx, gy + gh + 8, 70, 18), Qt.AlignLeft, _tr("msg.b2a77fafd7ba", _0=self.bad_count))

        # current cell small hint while hovering if any | ZH: 悬停时当前单元格的小提示（如果有）
        if self.hover and 0 <= self.hover[0] < self.rows and 0 <= self.hover[1] < self.cols:
            hr, hc = self.hover
            if (hr, hc) != (self.sel_r, self.sel_c):
                q.setPen(QPen(QColor(c.get("accent", "#4488cc")), 1))
                q.drawRect(QRectF(x0 + hc * cell, y0 + hr * cell, cell, cell))

    def mouseMoveEvent(self, e):
        if self.codes is not None and self.area.contains(e.position()):
            r = int((e.position().y() - self.area.top()) * self.rows / self.area.height())
            c = int((e.position().x() - self.area.left()) * self.cols / self.area.width())
            if 0 <= r < self.rows and 0 <= c < self.cols:
                self.hover = (r, c)
                self.update()
        super().mouseMoveEvent(e)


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
