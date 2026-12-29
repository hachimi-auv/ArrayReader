"ZH: 工作台底部共享时间轴：真实记录回放、模拟/实板实时运行与静态离线示例。\n\nEN: Shared bottom timeline for the workbench: real recording playback, live simulated/real runs and static offline demos."
from __future__ import annotations

import bisect
import math
import time
from collections import deque
from pathlib import Path

from PySide6.QtCore import Qt, QPointF, QRectF, QSize, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPainterPath
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
                               QSizePolicy, QSlider, QToolButton, QVBoxLayout, QWidget)

from ..i18n import tr as _tr
from .theme import icon
from .widgets import ElidedLabel


LIVE_WINDOW_S = 10.0


def _fmt_sec(value: float) -> str:
    "ZH: 时间刻度格式（短时长保留两位小数，>=10s 一位，>=60s 用分:秒）。 EN: Time-tick formatting (two decimals under 10 s, one from 10 s, m:ss above 60 s)."
    try:
        v = max(0.0, float(value))
    except Exception:
        return "0.00s"
    if v >= 60.0:
        return "%d:%04.1f" % (int(v // 60), v % 60)
    if v >= 10.0:
        return "%.1fs" % v
    return "%.2fs" % v


def _nice_step(span: float, target: int = 4) -> float:
    if span <= 0:
        return 1.0
    raw = span / max(1, int(target))
    mag = 10.0 ** math.floor(math.log10(max(raw, 1e-9)))
    for m in (1.0, 2.0, 2.5, 5.0, 10.0):
        if raw <= m * mag:
            return m * mag
    return 10.0 * mag


def _clamp(v, lo, hi):
    return max(lo, min(hi, v))


def _limit_frames(session, board):
    for obj in (session, board):
        if obj is None:
            continue
        for attr in ("target_frames", "limit_frames", "total_frames", "max_frames"):
            try:
                v = getattr(obj, attr, None)
            except Exception:
                v = None
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                return int(v)
    return None


def _limit_seconds(session, board):
    for obj in (session, board):
        if obj is None:
            continue
        for attr in ("limit_s", "duration_limit_s", "target_duration_s", "max_duration_s"):
            try:
                v = getattr(obj, attr, None)
            except Exception:
                v = None
            if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0:
                return float(v)
    return None


# ---------------------------------------------------------------------------
# Ruler | ZH: 刻度时间尺、播放头、悬停预览
# ---------------------------------------------------------------------------
class TimelineRuler(QWidget):
    """ZH: 时间轴标尺：记录模式带刻度与可拖动播放头；实时模式滚动窗口/实时头；示例模式列会话方向。

    EN: Timeline ruler: calibrated seekable playhead for recordings, a rolling window/live head for live runs and session markers for demos.
    """

    seekRequested = Signal(float)
    stepRequested = Signal(int)
    jumpRequested = Signal(str)
    playPauseRequested = Signal()
    demoSessionRequested = Signal(int)

    def __init__(self, owner, parent=None):
        super().__init__(parent)
        self.owner = owner
        self.setObjectName("timelineRuler")
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setMinimumHeight(26)
        self.setMaximumHeight(28)
        self.setMinimumWidth(60)
        self.mode = "idle"
        self.duration = 0.0
        self.times: list = []
        self.replay_t = 0.0
        self.frame_index = 0
        self.frame_total = 0
        self.demo_sessions: list = []
        self.demo_index = 0
        self.live_offsets: list = []
        self.live_segments: list = []
        self.live_window = LIVE_WINDOW_S
        self.progress = None
        self.paused = False
        self.live_frames = 0
        self.colors: dict = {}
        self.hover_text = ""
        self.hover_pos = None
        self.hover_time = None
        self.hover_frame = None
        self._drag = False

    # -- state | ZH: 状态 ----------------------------------------------------------
    def set_record(self, times, duration, replay_t, index, total):
        self.mode = "record"
        self.times = list(times or [])
        self.duration = max(0.0, float(duration or 0.0))
        self.replay_t = max(0.0, float(replay_t or 0.0))
        self.frame_index = int(index or 0)
        self.frame_total = int(total or 0)
        self.live_offsets = []
        self.live_segments = []
        self.progress = None
        self.paused = False
        self.update()

    def set_demo(self, sessions, index):
        self.mode = "demo"
        self.demo_sessions = list(sessions or [])
        self.demo_index = int(index or 0)
        self.times = []
        self.duration = 0.0
        self.replay_t = 0.0
        self.frame_index = 0
        self.frame_total = 0
        self.live_offsets = []
        self.live_segments = []
        self.progress = None
        self.paused = False
        self.update()

    def set_live(self, offsets, window, progress, paused, frames, single=False):
        self.mode = "live"
        self.live_offsets = list(offsets or [])
        self.live_window = max(0.5, float(window or LIVE_WINDOW_S))
        self.progress = progress
        self.paused = bool(paused)
        self.live_frames = int(frames or 0)
        self.times = []
        self.duration = 0.0
        self.demo_sessions = []
        self.single = bool(single)
        self.update()

    def set_live_segments(self, segments):
        "ZH: 实时时间轴分段（每次成功 START/换速一段；停止后数据仍保留在引擎中）。 EN: Live timeline segments (one per successful START/rate change; retained in the engine after stop)."
        self.live_segments = list(segments or [])
        self.update()

    def set_idle(self):
        self.mode = "idle"
        self.times = []
        self.demo_sessions = []
        self.live_offsets = []
        self.live_segments = []
        self.progress = None
        self.paused = False
        self.update()

    def set_colors(self, colors):
        self.colors = dict(colors or {})
        self.update()

    def set_paused(self, paused: bool):
        self.paused = bool(paused)
        self.update()

    def clear_hover(self):
        self.hover_text = ""
        self.hover_pos = None
        self.hover_time = None
        self.hover_frame = None
        self.setToolTip("")
        self.update()

    # -- geometry | ZH: 几何 -------------------------------------------------------
    def _pad(self):
        return 10.0

    def _ratio_at(self, x: float) -> float:
        w = max(1.0, self.width() - 2 * self._pad())
        return _clamp((x - self._pad()) / w, 0.0, 1.0)

    def _x_at(self, ratio: float) -> float:
        return self._pad() + _clamp(ratio, 0.0, 1.0) * max(1.0, self.width() - 2 * self._pad())

    def _axis_y(self):
        return float(self.height() - 8)

    # -- paint | ZH: 绘制 ----------------------------------------------------------
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        c = self.colors or {}
        weak = QColor(c.get("weak", "#6B6775"))
        text = QColor(c.get("text", "#333333"))
        accent = QColor(c.get("accent", "#705697"))
        border = QColor(c.get("border", "#CFCFCF"))
        warn = QColor(c.get("warn", "#9A5B00"))
        panel = QColor(c.get("panel", "#FFFFFF"))
        w = float(self.width())
        h = float(self.height())
        axis = self._axis_y()
        pad = self._pad()
        pct = int(getattr(self, "_font_scale", 100) or 100)
        font = QFont(self.font())
        font.setPointSizeF(8.0 * pct / 100.0)
        p.setFont(font)
        fm = QFontMetrics(font)
        # ZH: 刻度文字按实际宽度避让，窄屏不叠字。 EN: Tick labels avoid each other by measured width so narrow timelines never overlap text.
        used_labels = []
        def _label(x, lab, align="center"):
            tw = fm.horizontalAdvance(lab)
            if align == "left":
                tx = _clamp(x, 1.0, max(1.0, w - tw - 1.0))
            elif align == "right":
                tx = _clamp(x - tw, 1.0, max(1.0, w - tw - 1.0))
            else:
                tx = _clamp(x - tw / 2.0, 1.0, max(1.0, w - tw - 1.0))
            for l, r in used_labels:
                if tx < r + 3.0 and tx + tw > l - 3.0:
                    return False
            used_labels.append((tx, tx + tw))
            p.drawText(QPointF(tx, axis - 6.0), lab)
            return True
        p.setPen(QPen(border, 1.0))
        p.drawLine(QPointF(pad, axis), QPointF(w - pad, axis))
        if self.mode == "record":
            dur = self.duration
            if dur > 0 and self.times:
                n = len(self.times)
                # ZH: 真实帧位置小刻度（不等间隔/缺帧按实际时间戳落点）。 EN: Real frame dots use actual timestamps, exposing uneven spacing and missing frames.
                if n <= 300:
                    p.setPen(QPen(QColor(border.red(), border.green(), border.blue(), 150), 1.0))
                    for t in self.times:
                        x = self._x_at(float(t) / dur)
                        p.drawLine(QPointF(x, axis - 2.0), QPointF(x, axis + 2.0))
                step = _nice_step(dur, 4)
                p.setPen(QPen(weak, 1.0))
                v = 0.0
                while v <= dur + 1e-9:
                    x = self._x_at(v / dur)
                    p.drawLine(QPointF(x, axis - 4.0), QPointF(x, axis + 3.0))
                    _label(x, _fmt_sec(v), "center")
                    v += step
                if dur - (v - step) > step * 0.25:
                    x = self._x_at(1.0)
                    _label(x, _fmt_sec(dur), "right")
                x = self._x_at(self.replay_t / dur)
                p.setPen(QPen(accent, 2.0))
                p.drawLine(QPointF(x, 4.0), QPointF(x, h - 2.0))
                p.setBrush(accent)
                path = QPainterPath()
                path.moveTo(x, 4.0)
                path.lineTo(x - 4.5, 0.5)
                path.lineTo(x + 4.5, 0.5)
                path.closeSubpath()
                p.drawPath(path)
                p.drawEllipse(QPointF(x, axis), 4.5, 4.5)
                p.setBrush(Qt.NoBrush)
                # ZH: 拖动热区提示（不可见，仅焦点/键盘）。 EN: Drag affordance is visual; keyboard focus draws outline.
                if self.hasFocus():
                    p.setPen(QPen(accent, 1.0, Qt.DotLine))
                    p.drawRoundedRect(QRectF(1.0, 1.0, w - 2.0, h - 2.0), 4.0, 4.0)
            else:
                label = _tr("ui.timeline.no_playback_range")
                p.setPen(QPen(weak, 1.0))
                tw = fm.horizontalAdvance(label)
                p.drawText(QPointF(max(pad, (w - tw) / 2.0), axis - 5.0), fm.elidedText(label, Qt.ElideRight, int(max(20.0, w - 2 * pad))))
        elif self.mode == "demo":
            sessions = self.demo_sessions
            count = max(1, len(sessions))
            p.setPen(QPen(border, 1.0))
            for i in range(count):
                x = pad + (i + 0.5) * max(1.0, w - 2 * pad) / count
                active = i == self.demo_index
                p.setPen(QPen(accent if active else weak, 2.0 if active else 1.0))
                p.drawLine(QPointF(x, axis - 6.0), QPointF(x, axis + 4.0))
                p.setBrush(accent if active else panel)
                p.drawEllipse(QPointF(x, axis), 4.5 if active else 3.2, 4.5 if active else 3.2)
                p.setBrush(Qt.NoBrush)
                if len(sessions) > 1 and w >= 300:
                    name = getattr(sessions[i], "direction_name", "") if i < len(sessions) else ""
                    label = "%s · %d/%d" % (name, i + 1, len(sessions))
                    p.setPen(QPen(text if active else weak, 1.0))
                    _label(x, label, "center")
            if len(sessions) <= 1 and w >= 240:
                # ZH: 单会话时方向已在帧读数中；此处只标静态，窄屏省略避免与标记/文字重叠。 EN: For a single session the direction already appears in the frame readout; only Static is shown here and omitted on narrow widths to avoid collisions.
                p.setPen(QPen(weak, 1.0))
                _label(w - pad, _tr("ui.timeline.static_single"), "right")
        elif self.mode == "live":
            window = self.live_window
            head_x = pad + max(1.0, w - 2 * pad)
            # ZH: 实时头固定在右端；滚动窗口只显示最近 10 秒，不表示总时长。 EN: The live head sits at the right edge; the rolling window only shows the last 10 s and never claims a total.
            # ZH: 先画刻度线；文字按宽度避让，暂停查看徽标替代左侧窗口标签，避免与刻度叠字。 EN: Draw tick marks first; labels avoid collision by width, and the paused badge replaces the left window label so nothing overlaps.
            for frac, lab in ((1.0, _tr("ui.timeline.live_head")), (0.5, "-" + _fmt_sec(window / 2.0)), (0.0, "-" + _fmt_sec(window))):
                x = pad + frac * max(1.0, w - 2 * pad)
                p.setPen(QPen(weak, 1.0))
                p.drawLine(QPointF(x, axis - 4.0), QPointF(x, axis + 3.0))
            p.setPen(QPen(warn if self.paused else weak, 1.0))
            if self.paused:
                _label(pad, _tr("ui.timeline.live_paused_badge"), "left")
            else:
                _label(pad, "-" + _fmt_sec(window), "left")
                if w >= 160:
                    _label(pad + 0.5 * max(1.0, w - 2 * pad), "-" + _fmt_sec(window / 2.0), "center")
            p.setPen(QPen(weak, 1.0))
            _label(w - pad, _tr("ui.timeline.live_head"), "right")
            p.setPen(QPen(accent, 1.2))
            for off in self.live_offsets:
                if off < -window or off > 0.2:
                    continue
                x = pad + _clamp((off + window) / window, 0.0, 1.0) * max(1.0, w - 2 * pad)
                p.drawLine(QPointF(x, axis - 5.0), QPointF(x, axis + 3.0))
            if self.progress is not None:
                gw = max(1.0, w - 2 * pad)
                bar = QRectF(pad, axis - 3.0, gw * _clamp(float(self.progress), 0.0, 1.0), 5.0)
                p.fillRect(bar, accent)
                p.setPen(QPen(border, 1.0))
                p.drawRect(QRectF(pad, axis - 3.0, gw, 5.0))
                pct = int(round(_clamp(float(self.progress), 0.0, 1.0) * 100))
                lab = "%d%%" % pct
                p.setPen(QPen(text, 1.0))
                p.drawText(QPointF(_clamp(head_x - fm.horizontalAdvance(lab) - 2.0, 1.0, max(1.0, w - 20.0)), axis - 8.0), lab)
            # ZH: 09 时间轴分段：每次成功 START/换速一段；在 10 s 实时窗口内画分段刻度，换速/重启用虚线+标签标明新会话。 EN: 09 timeline segments: one per successful START/rate change; draw markers inside the 10 s live window and label rate-change/restart as a new session.
            try:
                _now = time.monotonic()
                _cur_idx = max((int(seg.get("index", i)) for i, seg in enumerate(self.live_segments)), default=-1)
                for _i, _seg in enumerate(self.live_segments):
                    _st = _seg.get("started_at")
                    if not isinstance(_st, (int, float)):
                        continue
                    _off = float(_st) - _now
                    if _off < -window - 0.15 or _off > 0.25:
                        continue
                    _x = pad + _clamp((_off + window) / window, 0.0, 1.0) * max(1.0, w - 2 * pad)
                    _is_cur = int(_seg.get("index", _i)) == _cur_idx
                    p.setPen(QPen(accent if _is_cur else warn, 1.5, Qt.DashLine))
                    p.drawLine(QPointF(_x, 5.0), QPointF(_x, axis + 3.0))
                    try:
                        _mhz = int(_seg.get("mhz_ack") or 0)
                        _rate = ("%g" % (_mhz / 1000.0)) + " Hz" if _mhz else "—"
                    except Exception:
                        _rate = "—"
                    _kind = str(_seg.get("kind", ""))
                    if _kind in ("rate_change", "restart") and w >= 280:
                        _lab = _tr("ui.timeline.segment.rate_change" if _kind == "rate_change" else "ui.timeline.segment.new_session",
                                   sid=int(_seg.get("sid", 0) or 0), rate=_rate)
                        p.setPen(QPen(accent if _is_cur else warn, 1.0))
                        _label(_clamp(_x + 4.0, 1.0, w - 1.0), _lab, "left")
                p.setPen(QPen(accent, 1.2))
            except Exception:
                pass
            # ZH: 实时头标记；暂停查看用警告色标出但生成未停。 EN: Live-head marker; paused view uses warning colour while generation continues.
            p.setPen(QPen(warn if self.paused else accent, 2.2))
            p.drawLine(QPointF(head_x, 4.0), QPointF(head_x, h - 2.0))
            p.setBrush(warn if self.paused else accent)
            p.drawEllipse(QPointF(head_x, axis), 4.5, 4.5)
            p.setBrush(Qt.NoBrush)

        else:
            label = _tr("ui.timeline.idle")
            p.setPen(QPen(weak, 1.0))
            p.drawText(QPointF(pad, axis - 5.0), label)
        # hover bubble | ZH: 悬停时间/帧预览
        if self.hover_text and self.hover_pos is not None:
            lab = self.hover_text
            tw = fm.horizontalAdvance(lab) + 12
            th = fm.height() + 4
            hx = _clamp(self.hover_pos - tw / 2.0, 1.0, max(1.0, w - tw - 1.0))
            hy = _clamp(axis + 2.0, 1.0, max(1.0, h - th - 1.0))
            p.fillRect(QRectF(hx, hy, tw, th), panel)
            p.setPen(QPen(border, 1.0))
            p.drawRect(QRectF(hx, hy, tw, th))
            p.setPen(QPen(text, 1.0))
            p.drawText(QPointF(hx + 6.0, hy + fm.ascent() + 2.0), lab)
        p.end()

    # -- hover | ZH: 悬停 ----------------------------------------------------------
    def _hover_at(self, x: float) -> str:
        if self.mode == "record" and self.duration > 0 and self.times:
            ratio = self._ratio_at(x)
            t = ratio * self.duration
            idx = _clamp(bisect.bisect_right(self.times, t) - 1, 0, len(self.times) - 1)
            self.hover_time = t
            self.hover_frame = idx
            return _tr("ui.timeline.hover_frame", _0=idx + 1, _1=("%.3f" % t))
        if self.mode == "demo" and self.demo_sessions:
            ratio = self._ratio_at(x)
            count = len(self.demo_sessions)
            idx = int(_clamp(ratio * count, 0, count - 1))
            self.hover_frame = idx
            s = self.demo_sessions[idx]
            return _tr("ui.timeline.hover_demo", _0=getattr(s, "direction_name", ""), _1=idx + 1)
        if self.mode == "live":
            ratio = self._ratio_at(x)
            off = (ratio - 1.0) * self.live_window
            self.hover_time = off
            return _tr("ui.timeline.hover_live", _0=self.live_frames, _1=("%.1f" % off))
        return ""

    def mousePressEvent(self, e):
        self.setFocus(Qt.MouseFocusReason)
        if self.mode == "record" and self.duration > 0:
            self._drag = True
            self.seekRequested.emit(self._ratio_at(e.position().x()))
            e.accept()
            return
        if self.mode == "demo" and self.demo_sessions:
            count = len(self.demo_sessions)
            idx = int(_clamp(self._ratio_at(e.position().x()) * count, 0, count - 1))
            self.demoSessionRequested.emit(idx)
            e.accept()
            return
        e.ignore()

    def mouseMoveEvent(self, e):
        if self._drag and self.mode == "record" and self.duration > 0:
            self.seekRequested.emit(self._ratio_at(e.position().x()))
        txt = self._hover_at(e.position().x())
        self.hover_text = txt
        self.hover_pos = float(e.position().x())
        if txt:
            self.setToolTip(txt)
        self.update()
        if self.owner is not None:
            self.owner.hover_text = txt
        e.accept()

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False
            if self.mode == "record" and self.duration > 0:
                self.seekRequested.emit(self._ratio_at(e.position().x()))
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def leaveEvent(self, e):
        self.clear_hover()
        if self.owner is not None:
            self.owner.hover_text = ""
        super().leaveEvent(e)

    def keyPressEvent(self, e):
        if not self.owner.handle_key(e):
            super().keyPressEvent(e)


class ReplaySlider(QSlider):
    """ZH: 复用既有 rec_slider；左/右/Home/End/Space 按帧步进而非 1ms 抖动。 EN: Keeps the existing rec_slider; Left/Right/Home/End/Space step frames instead of 1 ms jitter."""

    def __init__(self, owner, parent=None):
        super().__init__(Qt.Horizontal, parent)
        self.owner = owner

    def keyPressEvent(self, e):
        if self.owner is not None and self.owner.handle_key(e):
            return
        super().keyPressEvent(e)


# ---------------------------------------------------------------------------
# Timeline widget | ZH: 共享时间轴控件
# ---------------------------------------------------------------------------
class TimelineWidget(QFrame):
    """ZH: 中央工作区底部共享时间轴，唯一时间源为 MainWindow.refresh；本控件不创建定时器。

    EN: Shared bottom timeline for the central workspace; MainWindow.refresh is its only clock and this widget creates no timer.
    """

    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.setObjectName("timelineBar")
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setProperty("timeline", True)
        self.mode = "idle"
        self.view_paused = False
        self.hover_text = ""
        self.frame_index = 0
        self.frame_total = 0
        self.current_time = 0.0
        self.duration_s = 0.0
        self.source_text = ""
        self.note_text = ""
        self.progress = None
        self._colors = {}
        self._kind = ""
        self._frozen = None
        self._syncing = False
        self._compact = False
        self._tight = False
        self._visibility_held = False
        self._live_cache = {"key": None, "sid": None, "rate": 0.0}
        self._live_key = None
        self._build_ui()
        self.refresh_state()

    # -- construction | ZH: 构造 ---------------------------------------------------
    def _tool(self, icon_name, tip, cb=None, text=""):
        b = QToolButton()
        b.setObjectName("linkIcon")
        b.setProperty("icon_name", icon_name)
        b.setIcon(icon(icon_name, self._icon_color()))
        b.setIconSize(QSize(16, 16))
        b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon if text else Qt.ToolButtonIconOnly)
        b.setText(text)
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.StrongFocus)
        b.setFixedHeight(26)
        if cb is not None:
            b.clicked.connect(lambda checked=False: cb())
        return b

    def _icon_color(self):
        return self._colors.get("text", "#222222")

    def _build_ui(self):
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 3, 8, 4)
        lay.setSpacing(4)
        self.row_layout = lay
        self.source_label = ElidedLabel("")
        self.source_label.setObjectName("small")
        self.source_label.setMinimumWidth(36)
        self.source_label.setMaximumWidth(250)
        self.source_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        lay.addWidget(self.source_label, 0)
        self.first_btn = self._tool("chevron_left", _tr("ui.timeline.first"), lambda: self._jump("first"))
        self.prev_btn = self._tool("chevron_left", _tr("ui.timeline.prev"), lambda: self._step(-1))
        self.play_btn = self._tool("play", _tr("ui.timeline.play"), self._play_pause)
        self.play_btn.setObjectName("replayPlay")
        self.next_btn = self._tool("chevron_right", _tr("ui.timeline.next"), lambda: self._step(1))
        self.last_btn = self._tool("chevron_right", _tr("ui.timeline.last"), lambda: self._jump("last"))
        for b in (self.first_btn, self.prev_btn, self.play_btn, self.next_btn, self.last_btn):
            lay.addWidget(b)
        self.track = QWidget()
        self.track.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.track.setMinimumWidth(70)
        tl = QVBoxLayout(self.track)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(0)
        self.ruler = TimelineRuler(self, self.track)
        tl.addWidget(self.ruler)
        self.rec_slider = ReplaySlider(self, self.track)
        self.rec_slider.setRange(0, 1000)
        self.rec_slider.setValue(0)
        self.rec_slider.setFixedHeight(14)
        self.rec_slider.setToolTip(_tr("ui.timeline.rewind_tip"))
        self.rec_slider.setAccessibleName(_tr("ui.timeline.ruler_accessible"))
        tl.addWidget(self.rec_slider)
        lay.addWidget(self.track, 1)
        self.frame_label = QLabel("")
        self.frame_label.setObjectName("small")
        self.frame_label.setMinimumWidth(0)
        self.frame_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        lay.addWidget(self.frame_label)
        self.time_label = ElidedLabel("")
        self.time_label.setObjectName("small")
        self.time_label.setMinimumWidth(46)
        self.time_label.setMaximumWidth(170)
        self.time_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        lay.addWidget(self.time_label)
        self.rate_label = QLabel("")
        self.rate_label.setObjectName("tiny")
        lay.addWidget(self.rate_label)
        self.speed_label = QLabel(_tr("ui.timeline.speed"))
        self.speed_label.setObjectName("small")
        lay.addWidget(self.speed_label)
        self.rec_speed = QComboBox()
        for s in ("0.25", "0.5", "1", "2", "4", "8"):
            self.rec_speed.addItem(s + "×", float(s))
        self.rec_speed.setCurrentIndex(2)
        self.rec_speed.setToolTip(_tr("ui.timeline.speed_tip"))
        self.rec_speed.setAccessibleName(_tr("ui.timeline.speed"))
        self.rec_speed.setFixedHeight(26)
        lay.addWidget(self.rec_speed)
        self.dir_btn = QPushButton("")
        self.dir_btn.setObjectName("paletteButton")
        self.dir_btn.setAutoDefault(False)
        self.dir_btn.setFixedHeight(26)
        lay.addWidget(self.dir_btn)
        self.pause_view_btn = QPushButton("")
        self.pause_view_btn.setObjectName("paletteButton")
        self.pause_view_btn.setAutoDefault(False)
        self.pause_view_btn.setFixedHeight(26)
        self.pause_view_btn.setToolTip(_tr("ui.timeline.pause_view_tip"))
        lay.addWidget(self.pause_view_btn)
        self.live_stop_btn = QPushButton("")
        self.live_stop_btn.setObjectName("danger")
        self.live_stop_btn.setAutoDefault(False)
        self.live_stop_btn.setFixedHeight(26)
        lay.addWidget(self.live_stop_btn)
        self.record_btn = QPushButton("")
        self.record_btn.setObjectName("paletteButton")
        self.record_btn.setAutoDefault(False)
        self.record_btn.setFixedHeight(26)
        self.record_btn.setProperty("icon_name", "record")
        self.record_btn.setIcon(icon("record", self._icon_color()))
        self.record_btn.setIconSize(QSize(14, 14))
        self.record_btn.setToolTip(_tr("ui.timeline.record_tip"))
        lay.addWidget(self.record_btn)
        self.exit_btn = QPushButton("")
        self.exit_btn.setObjectName("paletteButton")
        self.exit_btn.setAutoDefault(False)
        self.exit_btn.setFixedHeight(26)
        lay.addWidget(self.exit_btn)
        self.more_btn = self._tool("more", _tr("ui.timeline.more_tip"), self._show_more)
        self.more_btn.setObjectName("linkIcon")
        lay.addWidget(self.more_btn)
        # connect shared controls | ZH: 复用既有主窗口回放方法
        self.rec_slider.valueChanged.connect(self._slider_changed)
        self.rec_speed.currentIndexChanged.connect(self._speed_changed)
        self.rec_play_btn = self.play_btn
        self.rec_time = self.time_label
        for attr, val in (("rec_slider", self.rec_slider), ("rec_speed", self.rec_speed),
                          ("rec_play_btn", self.play_btn), ("rec_time", self.time_label)):
            try:
                setattr(self.win, attr, val)
            except Exception:
                pass
        self.ruler.seekRequested.connect(self._seek_ratio)
        self.ruler.demoSessionRequested.connect(self._demo_session)
        self.pause_view_btn.clicked.connect(self.toggle_view_pause)
        self.live_stop_btn.clicked.connect(self._stop_live)
        self.record_btn.clicked.connect(self._toggle_record)
        self.exit_btn.clicked.connect(self._exit_or_live)
        self.dir_btn.clicked.connect(self._switch_direction)
        self.setVisible(False)

    # -- shared control callbacks | ZH: 共享控制回调 --------------------------------------
    def _slider_changed(self, value):
        if self._syncing:
            return
        try:
            self.win._replay_slider_changed(value)
        except Exception:
            pass

    def _speed_changed(self, index):
        data = self.rec_speed.itemData(index)
        try:
            self.win._replay_speed = float(data or 1.0)
        except Exception:
            self.win._replay_speed = 1.0
        self.refresh_state()

    def _seek_ratio(self, ratio):
        try:
            self.win._replay_seek_ratio(float(ratio))
        except Exception:
            pass

    def _demo_session(self, index):
        try:
            self.win._demo_set_session(int(index))
        except Exception:
            pass

    def _step(self, delta):
        try:
            self.win._replay_step_frame(int(delta))
        except Exception:
            pass

    def _jump(self, where):
        try:
            self.win._replay_jump(str(where))
        except Exception:
            pass

    def _play_pause(self):
        try:
            self.win._toggle_replay_play()
        except Exception:
            pass

    def _switch_direction(self):
        try:
            self.win._demo_toggle_direction()
        except Exception:
            pass

    def _toggle_record(self):
        try:
            self.win._toggle_record()
        except Exception:
            pass

    def _stop_live(self):
        b = self._current_board()
        if b is None:
            return
        kind = "sim" if getattr(b, "source", "") == "sim" else "real"
        try:
            self.win._wb_stop_selected(kind)
        except Exception:
            pass

    def _exit_or_live(self):
        try:
            if self.win.recording is not None or self.win.demo is not None:
                self.win._exit_replay()
            elif self.view_paused:
                self.set_view_paused(False)
        except Exception:
            pass

    def _background_capture_info(self):
        "ZH: 回放/演示期间的独立后台采集停止信息；仿真或真实板均可，仅当前板，不退出回放。 EN: Independent background-stop info during replay/demo; works for simulated or real current board and never exits playback."
        if self.mode not in ("record", "demo"):
            return None
        b = self._current_board()
        if b is None:
            return None
        state = getattr(b, "state", "")
        if state not in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed"):
            return None
        s = getattr(b, "session", None)
        if state not in ("stopping", "stop_unconfirmed") and not (s is not None and getattr(s, "active", False)):
            return None
        win = self.win
        variants = getattr(win, "_main_bg_variants", None)
        btn = getattr(win, "main_btn", None)
        if variants and getattr(win, "_main_bg_state", None):
            compact = _tr("ui.capture.stop_bg_short_tight", _0=("#" + str(getattr(b, "uid_hex", ""))[-4:].upper()))
            return variants.get("full", ""), variants.get("short", ""), compact, (btn.toolTip() if btn is not None else "")
        tail = "#" + str(getattr(b, "uid_hex", ""))[-4:].upper()
        full = _tr("msg.a6754bde283e") + tail + _tr("msg.b81b85b75d1e")
        short = _tr("ui.capture.stop_bg_short", _0=tail)
        try:
            tip = _tr("ui.capture.stop_bg_tip", _0=win.engine.board_display(b))
        except Exception:
            tip = full
        compact = _tr("ui.capture.stop_bg_short_tight", _0=tail)
        return full, short, compact, tip

    def _apply_background_stop_ui(self):
        "ZH: 按窄屏实测选用后台停止短/长标签，并保留完整目标提示；状态只读当前板。 EN: Pick the short/long background-stop label for narrow widths and keep the full target tooltip; only the current board is addressed."
        info = self._background_capture_info()
        if info is None:
            return False
        full, short, compact, tip = info
        text = compact if (self._tight or self.width() < 650) else full
        if not text:
            text = full or short
        self.live_stop_btn.setText(text)
        self.live_stop_btn.setToolTip(tip or text)
        self.live_stop_btn.setAccessibleName(tip or text)
        state = getattr(self._current_board(), "state", "")
        self.live_stop_btn.setEnabled(state in ("capturing", "waiting_first", "starting"))
        return True
    def _show_more(self):
        try:
            from .workbench_actions import build_timeline_menu
            menu = build_timeline_menu(self.win)
            self._more_menu = menu
            menu.exec(self.more_btn.mapToGlobal(self.more_btn.rect().bottomLeft()))
            menu.deleteLater()
        except Exception:
            pass

    def _current_board(self):
        try:
            return self.win._current_board()
        except Exception:
            return None

    # -- keyboard | ZH: 键盘 -------------------------------------------------------
    def handle_key(self, e) -> bool:
        "ZH: 仅聚焦时间轴/滑块时处理方向键等；不抢输入框与热图方向键。 EN: Only handles keys when the timeline/ruler/slider is focused; never steals arrows from input boxes or the heatmap."
        if self.mode == "record" and self.win.recording is not None:
            if e.key() in (Qt.Key_Left, Qt.Key_Right):
                self._step(-1 if e.key() == Qt.Key_Left else 1)
                return True
            if e.key() == Qt.Key_Home:
                self._jump("first")
                return True
            if e.key() == Qt.Key_End:
                self._jump("last")
                return True
            if e.key() == Qt.Key_Space:
                self._play_pause()
                return True
        elif self.mode == "demo" and self.win.demo is not None:
            if e.key() in (Qt.Key_Left, Qt.Key_Right):
                self._step_demo(-1 if e.key() == Qt.Key_Left else 1)
                return True
        return False

    def _step_demo(self, step):
        try:
            d = self.win.demo
            if d is None or len(d.sessions) < 2:
                return
            n = len(d.sessions)
            self.win._demo_set_session((self.win.demo_session_i + step) % n)
        except Exception:
            pass

    # -- mode helpers | ZH: 模式辅助 ---------------------------------------------------
    def live_active(self) -> bool:
        if self.mode != "live":
            return False
        b = self._current_board()
        s = getattr(b, "session", None) if b is not None else None
        return bool(s is not None and getattr(s, "active", False) and getattr(b, "state", "") in ("capturing", "waiting_first", "starting"))

    def task_active(self) -> bool:
        return self.mode in ("record", "demo", "live")

    def toggle_view_pause(self):
        if self.mode != "live" or not self.live_active():
            return
        self.set_view_paused(not self.view_paused)

    def set_view_paused(self, paused: bool):
        if self.mode != "live":
            self.view_paused = False
            self._frozen = None
            return
        paused = bool(paused)
        if paused and not self.view_paused:
            self._frozen = {
                "source": self.source_text, "frame": self.frame_label.text(), "time": self.time_label.text(),
                "rate": self.rate_label.text(), "note": self.note_text, "progress": self.progress,
                "slider": int(self.rec_slider.value()),
                "ruler": (list(self.ruler.live_offsets), self.ruler.progress, self.ruler.live_frames),
            }
        self.view_paused = paused
        if not paused:
            self._frozen = None
        self.ruler.set_paused(paused)
        self.refresh_state()
        try:
            self.win._log("INFO", _tr("ui.timeline.mode.live_sim" if self._is_sim() else "ui.timeline.mode.live_real"),
                          _tr("ui.timeline.paused_log") if paused else _tr("ui.timeline.resumed_log"))
        except Exception:
            pass

    def _is_sim(self) -> bool:
        b = self._current_board()
        return bool(b is not None and getattr(b, "source", "") == "sim")

    def _visible_for(self, mode: str, page) -> bool:
        override = getattr(self.win, "_timeline_override", None)
        if override is False:
            return False
        if mode in ("record", "demo", "live"):
            return True
        if override is True and page != 0:
            return True
        return False

    def apply_font_scale(self, percent: int) -> None:
        """ZH: 按原始基准缩放时间轴自绘刻度字与固定高度控件；100% 保持原值，不改数据/回放位置。 EN: Scale timeline-painted tick text and fixed-height controls from their baselines; 100% preserves original values and never changes data or replay position."""
        from . import font_scale as _fs
        pct = _fs.normalize_percent(percent)
        self._font_scale = pct
        h = max(22, int(round(26 * pct / 100.0)))
        for name in ("first_btn", "prev_btn", "play_btn", "next_btn", "last_btn", "dir_btn", "pause_view_btn", "live_stop_btn", "record_btn", "exit_btn", "rec_speed", "more_btn"):
            b = getattr(self, name, None)
            if b is not None and hasattr(b, "setFixedHeight"):
                b.setFixedHeight(h)
        try:
            self.rec_slider.setFixedHeight(max(12, int(round(14 * pct / 100.0))))
        except Exception:
            pass
        self._apply_compact()
        self.update()

    def _apply_compact(self):
        w = max(0, int(self.width()))
        self._compact = w < 900
        self._tight = w < 650
        self.source_label.setMaximumWidth(96 if self._tight else (150 if self._compact else 250))
        self._apply_mode_ui()

    def _apply_mode_ui(self):
        mode = self.mode
        compact, tight = self._compact, self._tight
        rec = mode == "record"
        demo = mode == "demo"
        live = mode == "live"
        idle = mode == "idle"
        # transport | ZH: 回放首/末帧与倍速在窄屏收进更多
        self.play_btn.setVisible(rec)
        self.prev_btn.setVisible(rec and not tight)
        self.next_btn.setVisible(rec and not tight)
        self.first_btn.setVisible(rec and not compact)
        self.last_btn.setVisible(rec and not compact)
        self.speed_label.setVisible(rec and not compact)
        self.rec_speed.setVisible(rec and not compact)
        self.rate_label.setVisible(live and not tight)
        self.time_label.setVisible((rec and not tight) or (live and not tight) or (demo and not compact))
        # ZH: 中窄屏把方向切换移到底部更多；宽屏保留直接按钮。 EN: Move direction switching into bottom More on compact widths; keep the direct button at wide widths.
        self.dir_btn.setVisible(demo and not compact)
        b = self._current_board()
        s = getattr(b, "session", None) if b is not None else None
        can_pause = live and self.live_active()
        bg_stop = (mode in ("record", "demo")) and self._background_capture_info() is not None
        can_stop = (live and s is not None and getattr(b, "state", "") in ("capturing", "waiting_first", "starting", "stopping")) or bg_stop
        # ZH: 极窄时暂停查看/记录收进底部“更多”，把宽度让给来源、刻度与独立停止入口。 EN: At very narrow widths Pause View/Record move into bottom More so source, ruler and the independent Stop keep their width.
        self.pause_view_btn.setVisible(can_pause and not tight)
        self.live_stop_btn.setVisible(can_stop)
        if bg_stop:
            self._apply_background_stop_ui()
        rec_on = bool(b is not None and getattr(b, "recorder", None) is not None)
        rec_session = bool(s is not None and getattr(s, "active", False))
        show_rec = rec_on or (rec_session and not (self.win.recording is not None or self.win.demo is not None))
        self.record_btn.setVisible(show_rec and not tight)
        self.exit_btn.setVisible(rec or demo)
        self.speed_label.setVisible(rec and not compact and not tight)
        self.more_btn.setVisible(not idle)
        self.source_label.setVisible(not idle or not tight)
        self.frame_label.setVisible(not idle)
        self.ruler.setVisible(not idle or getattr(self.win, "_timeline_override", None) is True)
        if idle and getattr(self.win, "_timeline_override", None) is True:
            self.frame_label.setVisible(True)
            self.more_btn.setVisible(False)
            self.ruler.setVisible(False)
        # ZH: 极窄时只保留可拖动的刻度尺，收起重复滑块以腾出热图高度。 EN: At very narrow widths keep the draggable ruler and hide the duplicate slider to leave height for the heat map.
        self.rec_slider.setVisible(not idle and not tight)
        self.track.setVisible(not idle)
        self.first_btn.setText("")

    # -- refresh | ZH: 刷新 --------------------------------------------------------
    def refresh_state(self):
        "ZH: 由既有 33ms 刷新驱动，刷新模式/可见性/读数/控件；不另起定时器。 EN: Driven by the existing 33 ms refresh; updates mode, visibility, readouts and controls without starting another timer."
        win = self.win
        rec = getattr(win, "recording", None)
        demo = getattr(win, "demo", None)
        b = self._current_board()
        s = getattr(b, "session", None) if b is not None else None
        mode = "idle"
        if rec is not None:
            mode = "record"
        elif demo is not None:
            mode = "demo"
        elif b is not None and s is not None:
            state = getattr(b, "state", "")
            active = bool(getattr(s, "active", False))
            if active or state in ("stopping", "stop_unconfirmed"):
                mode = "live"
            else:
                completed = (state not in ("lost", "disconnected") and (bool(getattr(s, "single", False))
                             or _limit_frames(s, b) is not None or _limit_seconds(s, b) is not None)
                             and int(getattr(s, "frames", 0) or 0) > 0)
                if completed:
                    mode = "live"
        prev_mode = self.mode
        prev_key = getattr(self, "_live_key", None)
        self.mode = mode
        page = self.win.page if hasattr(self.win, "page") else 0
        want_visible = self._visible_for(mode, page)
        if want_visible != self.isVisible():
            self.setVisible(want_visible)
        if not want_visible:
            return
        if mode != "live" or (self._live_key or None) not in (None, getattr(b, "key", None)):
            if mode != "live" or self._live_key != getattr(b, "key", None):
                self.view_paused = False
                self._frozen = None
        self._live_key = getattr(b, "key", None) if mode == "live" else None
        self._apply_compact()
        if mode == "record" and rec is not None:
            self._update_record(rec)
        elif mode == "demo" and demo is not None:
            self._update_demo(demo)
        elif mode == "live" and b is not None:
            self._update_live(b, s)
        else:
            self._update_idle()

    def _set_play_icon(self, name, tip):
        self.play_btn.setProperty("icon_name", name)
        self.play_btn.setIcon(icon(name, self._icon_color()))
        self.play_btn.setToolTip(tip)
        self.play_btn.setAccessibleName(tip)
        self.play_btn.setText(tip)

    def _update_record(self, rec):
        win = self.win
        n = int(getattr(rec, "n", 0) or 0)
        idx = int(_clamp(int(getattr(win, "replay_index", 0) or 0), 0, max(0, n - 1)))
        dur = float(rec.duration_s()) if n else 0.0
        t = float(_clamp(float(getattr(win, "replay_t", 0.0) or 0.0), 0.0, max(0.0, dur)))
        times = [float(x) for x in rec.time_seconds()] if n else []
        missing = 0
        try:
            seqs = [int(r.get("seq", i)) for i, r in enumerate(rec.index)]
            if len(seqs) >= 2 and seqs[-1] >= seqs[0]:
                missing = max(0, seqs[-1] - seqs[0] + 1 - len(seqs))
        except Exception:
            missing = 0
        playable = n > 1 and dur > 0.0
        self.play_btn.setEnabled(playable)
        self.first_btn.setEnabled(playable)
        self.last_btn.setEnabled(playable)
        self.prev_btn.setEnabled(playable and idx > 0)
        self.next_btn.setEnabled(playable and idx < n - 1)
        playing = bool(getattr(win, "replay_playing", False))
        self._set_play_icon("pause" if playing else "play", _tr("ui.timeline.pause") if playing else _tr("ui.timeline.play"))
        if n <= 1 or dur <= 0.0:
            self.play_btn.setToolTip(_tr("ui.timeline.no_playback_range"))
            self.play_btn.setAccessibleName(_tr("ui.timeline.no_playback_range"))
        self.rec_slider.blockSignals(True)
        self.rec_slider.setRange(0, max(1, int(round(dur * 1000.0))))
        self.rec_slider.setValue(int(round(_clamp(t, 0.0, max(0.0, dur)) * 1000.0)))
        self.rec_slider.setEnabled(playable)
        self.rec_slider.blockSignals(False)
        self.rec_slider.setToolTip(_tr("ui.timeline.rewind_tip") if playable else _tr("ui.timeline.no_playback_range"))
        self._syncing = True
        try:
            want = self.rec_speed.findData(float(getattr(win, "_replay_speed", 1.0)))
            if want >= 0 and want != self.rec_speed.currentIndex():
                self.rec_speed.setCurrentIndex(want)
            self.rec_speed.setEnabled(playable)
            self.rec_speed.setToolTip(_tr("ui.timeline.speed_tip") if playable else _tr("ui.timeline.no_playback_range"))
        finally:
            self._syncing = False
        self.source_text = _tr("ui.timeline.mode.replay") + " · " + Path(str(getattr(rec, "path", ""))).name
        self.source_label.setText(self.source_text)
        self.source_label.setToolTip(self.source_text)
        self.frame_label.setText(_tr("ui.timeline.frame", _0=idx + 1, _1=max(1, n)))
        self.time_label.setText("%.3f / %.3f s" % (t, dur))
        self.time_label.setToolTip(self.time_label.text())
        self.rate_label.setText("")
        self.rate_label.setVisible(False)
        note = _tr("ui.timeline.missing", _0=missing) if missing else ""
        if n <= 1 or dur <= 0.0:
            note = _tr("ui.timeline.no_playback_range")
        self.note_text = note
        self.source_label.setToolTip(self.source_text + ((" — " + note) if note else ""))
        self.exit_btn.setText(_tr("ui.timeline.exit_replay"))
        self.exit_btn.setToolTip(_tr("ui.timeline.exit_tip"))
        self.exit_btn.setAccessibleName(_tr("ui.timeline.exit_replay"))
        self.exit_btn.setVisible(True)
        self.rec_slider.setAccessibleName(_tr("ui.timeline.ruler_accessible"))
        self.record_btn.setText(_tr("ui.timeline.stop_record") if self._recorder_active() else _tr("ui.timeline.record"))
        self.record_btn.setToolTip(_tr("ui.timeline.record_tip"))
        self.record_btn.setAccessibleName(self.record_btn.text())
        self.ruler.set_record(times, dur, t, idx, n)
        self.frame_index = idx + 1 if n else 0
        self.frame_total = n
        self.current_time = t
        self.duration_s = dur
        self.progress = (t / dur) if dur > 0 else None
        self._apply_mode_ui()
        self._apply_compact()

    def _update_demo(self, demo):
        win = self.win
        sessions = list(getattr(demo, "sessions", []) or [])
        count = max(1, len(sessions))
        i = int(_clamp(int(getattr(win, "demo_session_i", 0) or 0), 0, count - 1))
        s = sessions[i] if sessions else None
        name = getattr(s, "direction_name", "") if s is not None else ""
        t_us = int(getattr(s, "t_us", 0) or 0) if s is not None else 0
        self.source_text = _tr("ui.timeline.mode.demo") + " · " + str(getattr(demo, "name", ""))
        self.source_label.setText(self.source_text)
        self.source_label.setToolTip(self.source_text)
        if self._compact:
            # ZH: 中窄屏帧读数直接给出方向+静态，避免与刻度文字重复并保证静态可见。 EN: On compact/narrow widths the frame readout directly shows direction+Static, avoiding duplicate ruler text and keeping static visible.
            self.frame_label.setText((name + " · " if name else "") + _tr("ui.timeline.static_short"))
        else:
            self.frame_label.setText(_tr("ui.timeline.demo_count", _0=i + 1, _1=count, _2=name))
        self.time_label.setText(_tr("ui.timeline.demo_frame", _0=("%.3f" % (t_us / 1e6))))
        self.time_label.setToolTip(self.time_label.text())
        self.rate_label.setText("")
        self.rate_label.setVisible(False)
        self.note_text = _tr("ui.timeline.static_note")
        self.source_label.setToolTip(self.source_text + " — " + self.note_text)
        for b in (self.first_btn, self.prev_btn, self.play_btn, self.next_btn, self.last_btn):
            b.setEnabled(False)
        self._set_play_icon("play", _tr("ui.timeline.no_playback_range"))
        self.play_btn.setEnabled(False)
        self.rec_slider.blockSignals(True)
        self.rec_slider.setRange(0, max(1, count - 1))
        self.rec_slider.setValue(i)
        self.rec_slider.setEnabled(False)
        self.rec_slider.blockSignals(False)
        self.rec_slider.setToolTip(_tr("ui.timeline.static_note"))
        self.rec_slider.setAccessibleName(_tr("ui.timeline.static_note"))
        self.rec_speed.setEnabled(False)
        self.rec_speed.setToolTip(_tr("ui.timeline.static_note"))
        other = sessions[(i + 1) % count] if sessions and len(sessions) > 1 else None
        if other is not None:
            self.dir_btn.setText(_tr("ui.timeline.switch_direction", _0=getattr(other, "direction_name", "")))
            self.dir_btn.setToolTip(_tr("ui.timeline.switch_tip"))
            self.dir_btn.setVisible(True)
        else:
            self.dir_btn.setText("")
            self.dir_btn.setVisible(False)
        self.exit_btn.setText(_tr("ui.timeline.exit_demo"))
        self.exit_btn.setToolTip(_tr("ui.timeline.exit_demo_tip"))
        self.exit_btn.setAccessibleName(_tr("ui.timeline.exit_demo"))
        self.exit_btn.setVisible(True)
        self.record_btn.setText(_tr("ui.timeline.stop_record") if self._recorder_active() else _tr("ui.timeline.record"))
        self.ruler.set_demo(sessions, i)
        self.frame_index = 1
        self.frame_total = 1
        self.current_time = t_us / 1e6
        self.duration_s = 0.0
        self.progress = None
        self._apply_mode_ui()

    def _recorder_active(self) -> bool:
        b = self._current_board()
        return bool(b is not None and getattr(b, "recorder", None) is not None)

    def _update_live(self, b, s):
        win = self.win
        state = getattr(b, "state", "")
        active = bool(s is not None and getattr(s, "active", False))
        sim = getattr(b, "source", "") == "sim"
        frames = int(getattr(s, "frames", 0) or 0) if s is not None else int(getattr(b, "frames_in_session", 0) or 0)
        now = time.monotonic()
        started = float(getattr(s, "started_at", 0.0) or 0.0) if s is not None else 0.0
        end_at = getattr(s, "end_at", None) if s is not None else None
        if active:
            elapsed = max(0.0, now - started) if started else 0.0
            rate = float(len(getattr(b, "rate_times", []) or []))
            self._live_cache = {"key": getattr(b, "key", None), "sid": getattr(s, "sid", None), "rate": rate}
        else:
            elapsed = max(0.0, float(end_at) - started) if (end_at is not None and started) else 0.0
            if self._live_cache.get("key") == getattr(b, "key", None) and self._live_cache.get("sid") == getattr(s, "sid", None):
                rate = float(self._live_cache.get("rate", 0.0))
            else:
                rate = (frames / elapsed) if elapsed > 0.1 else 0.0
        single = bool(s is not None and getattr(s, "single", False))
        limit_n = _limit_frames(s, b)
        limit_s = _limit_seconds(s, b)
        progress = None
        if single:
            progress = 1.0 if frames >= 1 else 0.0
        elif limit_n is not None:
            progress = _clamp(frames / float(limit_n), 0.0, 1.0)
        elif limit_s is not None:
            progress = _clamp(elapsed / float(limit_s), 0.0, 1.0)
        # rolling offsets from real frame arrival timestamps | ZH: 用真实帧时间计算滚动窗口位置
        offsets = []
        try:
            latest = getattr(b, "latest_us", None)
            recent = list(getattr(b, "recent", []) or [])
            if latest is not None and recent:
                for u, _seq, _codes in recent:
                    d = ((int(latest) - int(u)) & 0xFFFFFFFF) / 1e6
                    if d <= LIVE_WINDOW_S + 0.05:
                        offsets.append(-d)
        except Exception:
            offsets = []
        offsets.sort()
        if self.view_paused and self._frozen is not None:
            fz = self._frozen
            self.source_text = fz.get("source", self.source_text)
            self.source_label.setText(self.source_text)
            self.frame_label.setText(fz.get("frame", self.frame_label.text()))
            self.time_label.setText(fz.get("time", self.time_label.text()))
            self.rate_label.setText(fz.get("rate", self.rate_label.text()))
            self.note_text = fz.get("note", self.note_text)
            self.progress = fz.get("progress", self.progress)
            self.rec_slider.blockSignals(True)
            self.rec_slider.setRange(0, 1000)
            self.rec_slider.setValue(int(fz.get("slider", 1000)))
            self.rec_slider.blockSignals(False)
            self.rec_slider.setEnabled(False)
            ro = fz.get("ruler")
            if ro is not None:
                self.ruler.set_live(ro[0], LIVE_WINDOW_S, ro[1], True, self.ruler.live_frames, single=self.ruler.single if hasattr(self.ruler, "single") else False)
            self._update_live_controls(b, s, sim, active, state)
            self._apply_mode_ui()
            return
        source_kind = _tr("ui.timeline.mode.live_sim") if sim else _tr("ui.timeline.mode.live_real")
        self.source_text = source_kind + " · " + win.engine.board_display(b)
        self.source_label.setText(self.source_text)
        tip = self.source_text + " · " + getattr(b, "uid_hex", "")
        if not active:
            tip += " · " + _tr("ui.timeline.mode.stopped")
        self.source_label.setToolTip(tip)
        if single:
            if frames >= 1 and not active:
                self.frame_label.setText(_tr("ui.timeline.single_done", _0=frames))
            else:
                self.frame_label.setText(_tr("ui.timeline.limited_progress", _0=frames, _1=1))
            note = _tr("ui.timeline.single_note")
        elif limit_n is not None:
            self.frame_label.setText(_tr("ui.timeline.limited_progress", _0=frames, _1=limit_n))
            note = _tr("ui.timeline.limited_note")
        elif limit_s is not None:
            self.frame_label.setText(_tr("ui.timeline.live_frames", _0=frames))
            note = _tr("ui.timeline.limited_time_note", _0=("%.1f" % elapsed), _1=("%.1f" % limit_s))
        else:
            self.frame_label.setText(_tr("ui.timeline.live_frames", _0=frames))
            note = _tr("ui.timeline.rewind_disabled", _0=int(LIVE_WINDOW_S))
        self.time_label.setText(_tr("ui.timeline.live_elapsed", _0=("%.1f" % elapsed)))
        self.rate_label.setText(_tr("ui.timeline.live_rate", _0=("%.1f" % rate)))
        self.rate_label.setToolTip(self.rate_label.text())
        self.time_label.setToolTip(self.time_label.text())
        self.note_text = note
        self.source_label.setToolTip(self.source_label.toolTip() + " — " + note)
        self.progress = progress
        self.rec_slider.blockSignals(True)
        self.rec_slider.setRange(0, 1000)
        self.rec_slider.setValue(1000 if progress is None else int(round(progress * 1000)))
        self.rec_slider.setEnabled(False)
        self.rec_slider.blockSignals(False)
        self.rec_slider.setToolTip(note)
        self.rec_slider.setAccessibleName(note)
        self.ruler.set_live(offsets, LIVE_WINDOW_S, progress, bool(self.view_paused), frames, single=single)
        try:
            _segs = list(getattr(b, "rate_segments", []) or [])
            if not _segs and b is not None:
                _fn = getattr(getattr(self.win, "engine", None), "timeline_segments", None)
                if callable(_fn):
                    _segs = list(_fn(b.key) or [])
            self.ruler.set_live_segments(_segs)
        except Exception:
            self.ruler.set_live_segments([])
        self.frame_index = frames
        self.frame_total = 1 if single else limit_n
        self.current_time = elapsed
        self.duration_s = limit_s if limit_s is not None else None
        self._update_live_controls(b, s, sim, active, state)
        self._apply_mode_ui()

    def _update_live_controls(self, b, s, sim, active, state):
        if sim:
            self.live_stop_btn.setText(_tr("ui.timeline.stop_generation"))
            self.live_stop_btn.setToolTip(_tr("ui.timeline.stop_generation_tip"))
            self.live_stop_btn.setAccessibleName(_tr("ui.timeline.stop_generation_tip"))
        else:
            self.live_stop_btn.setText(_tr("ui.timeline.stop_real"))
            self.live_stop_btn.setToolTip(_tr("ui.timeline.stop_real_tip"))
            self.live_stop_btn.setAccessibleName(_tr("ui.timeline.stop_real_tip"))
        enabled = bool(active and state in ("capturing", "waiting_first", "starting"))
        self.live_stop_btn.setEnabled(enabled)
        if not enabled:
            self.live_stop_btn.setToolTip(self.live_stop_btn.toolTip() + " — " + (_tr("ui.timeline.stop_stopping") if state == "stopping" else _tr("ui.menu.device.reason.not_capturing")))
        self.pause_view_btn.setText(_tr("ui.timeline.resume_view") if self.view_paused else _tr("ui.timeline.pause_view"))
        self.pause_view_btn.setToolTip(_tr("ui.timeline.pause_view_tip"))
        self.pause_view_btn.setAccessibleName(self.pause_view_btn.text())
        rec_on = bool(b is not None and getattr(b, "recorder", None) is not None)
        self.record_btn.setText(_tr("ui.timeline.stop_record") if rec_on else _tr("ui.timeline.record"))
        self.record_btn.setToolTip(_tr("ui.timeline.record_tip"))
        self.record_btn.setAccessibleName(self.record_btn.text())
        self.record_btn.setVisible((rec_on or (active and self.win.recording is None and self.win.demo is None)) and not self._tight)

    def _update_idle(self):
        self.source_text = _tr("ui.timeline.idle")
        self.source_label.setText(self.source_text)
        self.frame_label.setText(_tr("ui.timeline.idle_hint"))
        self.frame_label.setToolTip(_tr("ui.timeline.idle_hint"))
        self.time_label.setText("")
        self.rate_label.setText("")
        self.note_text = _tr("ui.timeline.idle_hint")
        self.ruler.set_idle()
        for w in (self.first_btn, self.prev_btn, self.play_btn, self.next_btn, self.last_btn, self.dir_btn,
                  self.pause_view_btn, self.live_stop_btn, self.record_btn, self.exit_btn):
            w.setVisible(False)
        self.rec_slider.setEnabled(False)
        self.rec_slider.setToolTip(_tr("ui.timeline.idle_hint"))
        self.speed_label.setVisible(False)
        self.rec_speed.setVisible(False)
        self.time_label.setVisible(False)
        self.rate_label.setVisible(False)
        self.frame_label.setVisible(True)
        self.more_btn.setVisible(False)
        self.frame_index = 0
        self.frame_total = 0
        self.current_time = 0.0
        self.duration_s = 0.0
        self.progress = None

    # -- localization / theme | ZH: 本地化/主题 ------------------------------------------
    def retranslate(self):
        for b, key in ((self.first_btn, "ui.timeline.first"), (self.prev_btn, "ui.timeline.prev"),
                       (self.next_btn, "ui.timeline.next"), (self.last_btn, "ui.timeline.last")):
            b.setToolTip(_tr(key))
            b.setAccessibleName(_tr(key))
        self.speed_label.setText(_tr("ui.timeline.speed"))
        self.rec_speed.setToolTip(_tr("ui.timeline.speed_tip"))
        self.rec_speed.setAccessibleName(_tr("ui.timeline.speed"))
        self.more_btn.setToolTip(_tr("ui.timeline.more_tip"))
        self.more_btn.setAccessibleName(_tr("ui.timeline.more_tip"))
        self.pause_view_btn.setToolTip(_tr("ui.timeline.pause_view_tip"))
        self.record_btn.setToolTip(_tr("ui.timeline.record_tip"))
        self._apply_compact()
        self.refresh_state()

    def apply_theme(self, colors, kind=""):
        self._colors = dict(colors or {})
        self._kind = str(kind or "")
        c = self._colors
        top = c.get("top", c.get("panel", "#F2F2F2"))
        panel = c.get("panel", top)
        border = c.get("border", "#CFCFCF")
        text = c.get("text", "#333333")
        weak = c.get("weak", "#6B6775")
        accent = c.get("accent", "#705697")
        self.setStyleSheet(
            "QFrame#timelineBar{background:%s;border-top:1px solid %s;}" % (top, border)
            + "QFrame#timelineBar QLabel{background:transparent;color:%s;}" % text
            + "QFrame#timelineBar QLabel#small{color:%s;}" % weak
            + "QFrame#timelineBar QLabel#tiny{color:%s;}" % weak
            + "QWidget#timelineRuler{background:transparent;}"
        )
        self.ruler.set_colors(c)
        for b in (self.first_btn, self.prev_btn, self.play_btn, self.next_btn, self.last_btn, self.more_btn):
            ic = b.property("icon_name")
            if ic:
                b.setIcon(icon(ic, text))
        self.record_btn.setIcon(icon("record", text))
        self.update()

    # -- events | ZH: 事件 ---------------------------------------------------------
    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply_compact()

    def showEvent(self, e):
        super().showEvent(e)
        self._apply_compact()

