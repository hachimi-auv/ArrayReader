"""ZH: 悬浮提示：修复原生 QToolTip 的不透明底面/前景/边界，并提供自绘 Qt.ToolTip 控制器。

EN: Tooltips: fix native QToolTip opacity, foreground and border, and provide a self-painted Qt.ToolTip controller.

ZH: 原生 QToolTip 会继承父控件的 QLabel 透明规则，而 QApplication 级样式又压不过它；这里在 Show/Polish 时给
原生提示窗口设置自身样式表与 Inactive/Active 调色板。应用内事件由 TooltipController 接管为自绘 Qt.ToolTip，
保留控件原 toolTip、无障碍名称、延迟、屏幕边界与鼠标穿透。

EN: Native QToolTip inherits the parent widget QLabel transparent rule and application-level QSS cannot override it;
this module sets the native tooltip window stylesheet and Inactive/Active palette on Show/Polish. In-app events are
taken over by TooltipController and painted as a Qt.ToolTip, keeping widget toolTip, accessibility name, delay,
screen bounds and mouse transparency.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPalette, QPen
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QMenu, QTabBar, QToolTip, QWidget)

TOOLTIP_DELAY_MS = 450
TOOLTIP_MAX_WIDTH = 380
TOOLTIP_PAD_X = 9
TOOLTIP_PAD_Y = 5
TOOLTIP_GAP = 8
TOOLTIP_FONT_PX = 13
BUBBLE_OBJECT_NAME = "arTooltipBubble"

# ZH: 没有主题资源时的最小回退色（与 paper 一致）；正常路径总由当前主题派生。
# EN: Minimal fallback colours when no theme exists (same as paper); the normal path always derives from the active theme.
_FALLBACK_COLORS = {
    "bg": "#F3F3F3", "panel": "#FFFFFF", "nav": "#E8E8E8", "top": "#F8F8F8",
    "border": "#CFCFCF", "text": "#232323", "weak": "#535B66", "accent": "#0067B5",
    "onAccent": "#FFFFFF", "selected": "#CFE8FF", "ok": "#176B43", "warn": "#894B00",
    "error": "#B42318", "status": "#0067AC", "onStatus": "#FFFFFF",
}

_ACTIVE_CONTROLLER = None
_NATIVE_STYLER = None
_NATIVE_STYLER_APP = None
_NATIVE_THEME = {"colors": dict(_FALLBACK_COLORS), "kind": "light"}
_NATIVE_SIG = None


def _fallback_palette() -> dict:
    """ZH: 回退提示配色。 EN: Fallback tooltip colours."""
    from .theme import tooltip_palette
    return tooltip_palette(_FALLBACK_COLORS, "light")


def _derive_palette(colors, kind="") -> dict:
    """ZH: 由主题语义色派生提示配色（调用 ui.theme，避免在模块导入期循环依赖）。 EN: Derive tooltip colours via ui.theme to avoid an import cycle at module load."""
    from .theme import tooltip_palette
    return tooltip_palette(colors or _FALLBACK_COLORS, kind or "")


def _alive(obj) -> bool:
    """ZH: 判断 Qt 对象是否仍存活。 EN: Return whether a Qt object is still alive."""
    if obj is None:
        return False
    try:
        import shiboken6
        return bool(shiboken6.isValid(obj))
    except Exception:
        try:
            obj.metaObject()
            return True
        except Exception:
            return False


def _is_tooltip_window(widget) -> bool:
    """ZH: 是否为 Qt.ToolTip 顶层窗口。 EN: Whether the widget is a Qt.ToolTip top-level window."""
    try:
        return isinstance(widget, QWidget) and widget.windowType() == Qt.ToolTip
    except Exception:
        return False


def _is_our_bubble(widget) -> bool:
    """ZH: 是否为自绘提示窗口。 EN: Whether the widget is our painted bubble."""
    try:
        return isinstance(widget, QWidget) and (widget.objectName() == BUBBLE_OBJECT_NAME or bool(widget.property("arTooltip")))
    except Exception:
        return False


def clamp_tooltip_rect(anchor, size, available, gap: int = 6) -> QRect:
    """ZH: 将提示矩形夹在可用屏幕内（优先保持锚点位置，越界时向左/上收回）。 EN: Clamp a tooltip rectangle into the available screen, keeping the anchor where possible and pulling left/up when it would overflow."""
    if isinstance(size, (tuple, list)) and len(size) == 2:
        size = QSize(int(size[0]), int(size[1]))
    elif not isinstance(size, QSize):
        size = QSize(size)
    gap = max(0, int(gap))
    max_w = max(60, int(available.width()) - 2 * gap)
    max_h = max(36, int(available.height()) - 2 * gap)
    w = min(int(size.width()), max_w)
    h = min(int(size.height()), max_h)
    left = int(available.left()) + gap
    top = int(available.top()) + gap
    right = int(available.right()) - gap
    bottom = int(available.bottom()) - gap
    x = max(left, min(int(anchor.x()), right - w + 1))
    y = max(top, min(int(anchor.y()), bottom - h + 1))
    return QRect(x, y, w, h)


def _screen_geometry_at(global_pos) -> QRect:
    """ZH: 取全局坐标所在屏幕可用区域；无屏幕信息时退回主屏/虚拟 800×600。 EN: Available geometry of the screen at a global point; falls back to primary screen or a virtual 800×600."""
    try:
        screen = QGuiApplication.screenAt(QPoint(global_pos)) or QGuiApplication.primaryScreen()
        if screen is not None:
            return QRect(screen.availableGeometry())
    except Exception:
        pass
    return QRect(0, 0, 800, 600)


class TooltipBubble(QWidget):
    """ZH: 自绘 Qt.ToolTip 顶层提示：先整块填充不透明底色，再画 1px 边界与文字，避免圆角/阴影/半透明残边。鼠标穿透且不抢焦点。

    EN: Self-painted Qt.ToolTip top-level bubble: fill the whole rectangle opaque first, then draw a 1px border and text, avoiding translucent corners/shadows. Mouse-transparent and never steals focus."""

    def __init__(self):
        super().__init__(None, Qt.ToolTip | Qt.FramelessWindowHint)
        self.setObjectName(BUBBLE_OBJECT_NAME)
        self.setProperty("arTooltip", True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(False)
        self._tooltip_font_scale = 100
        self.apply_font_scale()
        self._text = ""
        self._palette = _fallback_palette()
        self._anchor = QPoint(0, 0)
        self._max_width = TOOLTIP_MAX_WIDTH
        self._screen = QRect(0, 0, 800, 600)

    def apply_font_scale(self, percent=None) -> None:
        """ZH: 按应用当前字号比例重设提示气泡字体（基准 13 px）；不改正文、位置与配色。 EN: Reset the tooltip bubble font from the active app scale (base 13 px) without changing text, position or palette."""
        try:
            from . import font_scale as _fs
            if percent is None:
                app = QApplication.instance()
                percent = app.property("arFontScalePercent") if app is not None else 100
            pct = _fs.normalize_percent(percent if percent is not None else 100)
            self._tooltip_font_scale = pct
            font = QFont(QApplication.font())
            font.setPixelSize(_fs.scaled_px(TOOLTIP_FONT_PX, pct))
            self.setFont(font)
            self.adjustSize()
        except Exception:
            pass

    def palette_colors(self) -> dict:
        """ZH: 当前提示配色（只读副本）。 EN: Current tooltip colours (read-only copy)."""
        return dict(self._palette)

    def current_text(self) -> str:
        """ZH: 当前显示文本。 EN: Currently displayed text."""
        return self._text

    def _measure(self, text: str, budget: int) -> QSize:
        """ZH: 测量文本尺寸；短文本单行，长/中文/英文长提示按预算换行。 EN: Measure text: short strings stay on one line, long bilingual strings wrap within the budget."""
        fm = QFontMetrics(self.font())
        lines = str(text).splitlines() or [""]
        raw_w = max(fm.horizontalAdvance(line) for line in lines)
        if len(lines) == 1 and raw_w <= budget:
            return QSize(int(raw_w) + 2, int(fm.height()) + 2)
        flags = int(Qt.TextWordWrap | Qt.TextWrapAnywhere | Qt.AlignLeft | Qt.AlignVCenter)
        rect = fm.boundingRect(QRect(0, 0, max(40, int(budget)), 100000), flags, str(text))
        return QSize(min(int(budget), int(rect.width()) + 2), max(int(fm.height()), int(rect.height())) + 2)

    def show_at(self, anchor, text: str, palette: dict) -> None:
        """ZH: 按锚点（期望左上角）显示提示；超出屏幕时自动上移/左移并夹入可用区。 EN: Show at an anchor (desired top-left); flip up/left and clamp into the available screen when overflowing."""
        self._text = str(text or "").strip()
        self._palette = dict(palette or _fallback_palette())
        self._anchor = QPoint(anchor)
        self._screen = _screen_geometry_at(self._anchor)
        max_w = min(TOOLTIP_MAX_WIDTH, max(140, self._screen.width() - 16))
        self._max_width = max_w
        text_size = self._measure(self._text, max_w - 2 * TOOLTIP_PAD_X)
        size = QSize(text_size.width() + 2 * TOOLTIP_PAD_X, text_size.height() + 2 * TOOLTIP_PAD_Y)
        self.setFixedSize(size)
        target = QPoint(self._anchor)
        # ZH: 锚点下方放不下时翻到上方；再统一夹入屏幕可用区。
        # EN: Flip above the anchor when it would overflow below, then clamp into the available screen.
        if target.y() + size.height() > self._screen.bottom() - 6 and target.y() - size.height() - TOOLTIP_GAP >= self._screen.top():
            target.setY(self._anchor.y() - size.height() - TOOLTIP_GAP)
        rect = clamp_tooltip_rect(target, size, self._screen)
        self.setAccessibleName(self._text)
        self.move(rect.topLeft())
        self.show()
        try:
            self.raise_()
        except Exception:
            pass
        self.update()

    def paintEvent(self, event):
        """ZH: 不透明底色 + 1px 边界 + 自动换行文字。 EN: Opaque body + 1px border + wrapped text."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, False)
        pal = self._palette
        painter.fillRect(self.rect(), QColor(pal.get("bg", "#FFFFFF")))
        pen = QPen(QColor(pal.get("border", "#000000")))
        pen.setWidth(1)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(0, 0, max(0, self.width() - 1), max(0, self.height() - 1))
        painter.setPen(QColor(pal.get("fg", "#000000")))
        painter.setFont(self.font())
        inner = QRect(TOOLTIP_PAD_X, TOOLTIP_PAD_Y, max(0, self.width() - 2 * TOOLTIP_PAD_X), max(0, self.height() - 2 * TOOLTIP_PAD_Y))
        flags = int(Qt.TextWordWrap | Qt.TextWrapAnywhere | Qt.AlignLeft | Qt.AlignVCenter)
        painter.drawText(inner, flags, self._text)
        painter.end()


class NativeTooltipStyler(QObject):
    """ZH: 应用级事件过滤器：原生 QTipLabel 显示/打磨时直接写自身样式表与调色板，压过父窗口继承的 QLabel 透明规则。

    EN: Application-level event filter: when a native QTipLabel is shown/polished, write its own stylesheet and palette, overriding the inherited QLabel transparent rule."""

    def __init__(self, app):
        super().__init__(app)
        self._app = app
        self._palette = _fallback_palette()
        try:
            app.installEventFilter(self)
        except Exception:
            pass

    def set_palette(self, palette) -> None:
        """ZH: 更新原生提示配色。 EN: Update the native tooltip colours."""
        self._palette = dict(palette or _fallback_palette())

    def native_stylesheet(self) -> str:
        """ZH: 原生提示专用样式表（QTipLabel 自身设置时 QToolTip 选择器可命中）。 EN: Native tooltip-only stylesheet (the QToolTip selector matches when set directly on QTipLabel)."""
        pal = self._palette
        return ("QToolTip{color:%s;background-color:%s;border:1px solid %s;padding:4px 7px;}"
                % (pal.get("fg", "#000000"), pal.get("bg", "#FFFFFF"), pal.get("border", "#000000")))

    def _style_native(self, widget) -> None:
        """ZH: 给原生提示窗口设置自身样式、调色板与不透明属性一次。 EN: Apply own stylesheet, palette and opaque attributes to a native tooltip window once."""
        pal = self._palette
        qss = self.native_stylesheet()
        try:
            # ZH: QTipLabel 在 Show 后可能被内部重置样式，因此每次 Show/Polish 都比较并重新套用，不能只在首次写入。 
            # EN: QTipLabel may have its stylesheet reset internally after Show, so compare and reapply on every Show/Polish instead of writing only once.
            if widget.styleSheet() != qss:
                widget.setStyleSheet(qss)
            widget.setAttribute(Qt.WA_TranslucentBackground, False)
            qp = widget.palette()
            for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
                qp.setColor(group, QPalette.ToolTipBase, QColor(pal.get("bg", "#FFFFFF")))
                qp.setColor(group, QPalette.ToolTipText, QColor(pal.get("fg", "#000000")))
                qp.setColor(group, QPalette.Window, QColor(pal.get("bg", "#FFFFFF")))
                qp.setColor(group, QPalette.WindowText, QColor(pal.get("fg", "#000000")))
            widget.setPalette(qp)
        except Exception:
            pass

    def eventFilter(self, obj, event):
        """ZH: 捕获原生 Qt.ToolTip 窗口的 Show/Polish 并在绘制前套用当前配色。 EN: Catch Show/Polish of native Qt.ToolTip windows and apply current colours before paint."""
        try:
            if event.type() in (QEvent.Show, QEvent.Polish) and _is_tooltip_window(obj) and not _is_our_bubble(obj):
                self._style_native(obj)
        except Exception:
            pass
        return False


def _ensure_native_styler(app):
    """ZH: 为当前 QApplication 惰性创建/复用原生提示样式过滤器。 EN: Lazily create/reuse the native tooltip styler for the current QApplication."""
    global _NATIVE_STYLER, _NATIVE_STYLER_APP
    if _NATIVE_STYLER is not None and _NATIVE_STYLER_APP is app:
        try:
            _NATIVE_STYLER.parent()
            return _NATIVE_STYLER
        except Exception:
            pass
    _NATIVE_STYLER = NativeTooltipStyler(app)
    _NATIVE_STYLER_APP = app
    return _NATIVE_STYLER


def current_native_palette() -> dict:
    """ZH: 当前原生提示配色（自检/测试用）。 EN: Current native tooltip colours (for self-check/tests)."""
    return dict(_NATIVE_THEME.get("palette") or _fallback_palette())


def sync_native_tooltip(colors, kind="") -> dict:
    """ZH: 同步原生 QToolTip：QToolTip 调色板、QApplication ToolTip 角色（Active/Inactive/Disabled）、原生样式过滤器与可见旧提示清理。

    EN: Sync native QToolTip: QToolTip palette, QApplication ToolTip roles (Active/Inactive/Disabled), the native styler and cleanup of visible stale tips."""
    global _NATIVE_SIG
    pal = _derive_palette(colors, kind)
    _NATIVE_THEME["colors"] = dict(colors or _FALLBACK_COLORS)
    _NATIVE_THEME["kind"] = str(kind or "")
    _NATIVE_THEME["palette"] = dict(pal)
    app = QApplication.instance()
    if app is None:
        return pal
    try:
        _ensure_native_styler(app).set_palette(pal)
    except Exception:
        pass
    sig = (str(kind or ""), pal.get("fg"), pal.get("bg"), pal.get("border"))
    if sig != _NATIVE_SIG:
        _NATIVE_SIG = sig
        try:
            qp = app.palette()
            for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
                qp.setColor(group, QPalette.ToolTipBase, QColor(pal["bg"]))
                qp.setColor(group, QPalette.ToolTipText, QColor(pal["fg"]))
            app.setPalette(qp)
            QToolTip.setPalette(qp)
        except Exception:
            pass
    try:
        QToolTip.hideText()
    except Exception:
        pass
    # ZH: 同步通知已安装的控制器换色并关掉旧提示，避免残留旧主题外观。
    # EN: Notify an installed controller of the new colours and close old tips so no stale themed bubble remains.
    ctrl = _active_controller()
    if ctrl is not None:
        try:
            ctrl.set_theme(colors, kind)
        except Exception:
            pass
    return pal


def sync_tooltip_theme(colors, kind="") -> dict:
    """ZH: theme.stylesheet 在每次换主题时调用的入口，统一同步原生提示与控制器。 EN: Entry called by theme.stylesheet on each theme change to sync native tooltips and the controller."""
    return sync_native_tooltip(colors, kind)


def _active_controller():
    """ZH: 取存活的当前控制器。 EN: Return the live active controller."""
    ctrl = _ACTIVE_CONTROLLER
    if ctrl is not None and _alive(ctrl):
        return ctrl
    return None


class TooltipController(QObject):
    """ZH: 应用内悬浮提示控制器：拦截 QEvent.ToolTip 并显示自绘 Qt.ToolTip；支持页签延迟提示、树项/菜单/截断文本取值、屏幕边界、鼠标穿透、换主题/失焦/销毁清理与防双层。

    EN: In-app tooltip controller: intercepts QEvent.ToolTip and shows a painted Qt.ToolTip; supports delayed tab tips, tree/menu/elided text lookup, screen bounds, mouse transparency, theme/focus/destroy cleanup and no double layers."""

    def __init__(self, host=None, *, app=None, delay_ms: int = TOOLTIP_DELAY_MS):
        super().__init__()
        if app is None and isinstance(host, QApplication):
            app = host
            host = None
        self._app = app or QApplication.instance()
        if self._app is None:
            raise RuntimeError("TooltipController requires a QApplication")
        self._host = host
        self._delay_ms = max(0, int(delay_ms if delay_ms is not None else TOOLTIP_DELAY_MS))
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._show_pending)
        self._pending = None
        self._visible = None
        self._bubble = None
        self._anchor_widget = None
        self._anchor_slot = None
        self._anchor_seq = 0
        self._current_colors = dict(_NATIVE_THEME.get("colors") or _FALLBACK_COLORS)
        self._current_kind = str(_NATIVE_THEME.get("kind") or "light")
        self._app.installEventFilter(self)
        self._seed_from_host()

    def _seed_from_host(self) -> None:
        """ZH: 从主窗口当前 colors/theme_id 读取初值，避免控制器早于首次主题同步时用错配色。 EN: Seed colours from the host colours/theme_id so a controller created before the first theme sync starts correctly."""
        if self._host is None:
            return
        try:
            colors = getattr(self._host, "colors", None)
            if isinstance(colors, dict) and colors:
                self._current_colors = dict(colors)
            self._current_kind = self._host_kind()
        except Exception:
            pass

    def _host_kind(self) -> str:
        """ZH: 由主窗口 theme_id/themes 推断当前 kind；解析失败返回已存 kind。 EN: Infer current kind from host theme_id/themes; fall back to the stored kind."""
        try:
            if self._host is not None:
                from .theme import theme_kind
                kind = theme_kind(getattr(self._host, "theme_id", ""), getattr(self._host, "themes", {}) or {})
                if kind:
                    return kind
        except Exception:
            pass
        return self._current_kind

    def set_host(self, host) -> None:
        """ZH: 绑定/切换主窗口并刷新配色。 EN: Bind/switch the host window and refresh colours."""
        self._host = host
        self._seed_from_host()

    def set_delay(self, ms: int) -> None:
        """ZH: 修改显式提示的延迟毫秒数。 EN: Change the delay in milliseconds for explicit tips."""
        self._delay_ms = max(0, int(ms))

    def set_theme(self, colors, kind="") -> None:
        """ZH: 更新当前提示配色并关闭旧提示（不反向触发原生同步，避免递归）。 EN: Update colours and close old tips without calling native sync back (avoids recursion)."""
        if colors:
            self._current_colors = dict(colors)
        if kind:
            self._current_kind = str(kind)
        self.hide()

    def colors_now(self):
        """ZH: 当前应使用的 (colors, kind)：优先主窗口实时 colors，其次最近同步值，最后回退 paper。 EN: Current (colors, kind): live host colours first, last synced values second, paper fallback last."""
        if self._host is not None:
            try:
                colors = getattr(self._host, "colors", None)
                if isinstance(colors, dict) and colors:
                    return dict(colors), self._host_kind()
            except Exception:
                self._host = None
        return dict(self._current_colors), self._current_kind

    def apply_font_scale(self, percent: int) -> None:
        """ZH: 切换界面字号时同步提示气泡字体。 EN: Keep the tooltip bubble font in sync when the interface scale changes."""
        self._font_scale = percent
        try:
            if self._bubble is not None:
                self._bubble.apply_font_scale(percent)
        except Exception:
            pass

    def _ensure_bubble(self):
        """ZH: 惰性创建唯一自绘提示窗口。 EN: Lazily create the single painted bubble window."""
        if self._bubble is None or not _alive(self._bubble):
            self._bubble = TooltipBubble()
        return self._bubble

    def _cancel_timer(self) -> None:
        """ZH: 取消尚未触发的延迟提示。 EN: Cancel a pending delayed tip."""
        try:
            self._timer.stop()
        except Exception:
            pass
        self._pending = None

    def _detach_anchor(self) -> None:
        """ZH: 解除旧锚点控件的销毁监听，避免已销毁控件误关新提示。 EN: Detach the previous anchor widget destroy hook so a destroyed old widget never closes a newer tip."""
        w = self._anchor_widget; slot = self._anchor_slot
        self._anchor_widget = None; self._anchor_slot = None; self._anchor_seq += 1
        if w is not None and slot is not None:
            try:
                w.destroyed.disconnect(slot)
            except Exception:
                pass

    def _bind_anchor(self, widget) -> None:
        """ZH: 监听当前锚点控件的 destroyed 信号；控件销毁时立即隐藏提示（离屏和真实事件循环均可靠）。 EN: Listen to the current anchor widget's destroyed signal; hide the tip immediately when it is destroyed (reliable in offscreen and real event loops)."""
        self._detach_anchor()
        self._anchor_seq += 1
        token = self._anchor_seq
        def _gone(*_args, t=token):
            if t != self._anchor_seq:
                return
            self._anchor_widget = None; self._anchor_slot = None
            self.hide()
        self._anchor_widget = widget; self._anchor_slot = _gone
        try:
            widget.destroyed.connect(_gone)
        except Exception:
            pass

    def _hide_bubble(self) -> None:
        """ZH: 只隐藏自绘气泡与原生提示。 EN: Hide the painted bubble and any native tip only."""
        self._detach_anchor()
        if self._bubble is not None:
            try:
                self._bubble.hide()
            except Exception:
                self._bubble = None
        self._visible = None
        try:
            QToolTip.hideText()
        except Exception:
            pass

    def hide(self) -> None:
        """ZH: 取消延迟提示并隐藏当前提示。 EN: Cancel pending tips and hide the current tip."""
        self._cancel_timer()
        self._hide_bubble()

    def show_text(self, widget, text, global_pos=None, delay_ms=None) -> None:
        """ZH: 为控件显示提示；global_pos 是期望左上角（如页签底部），延迟默认 450ms，传 0 立即显示。 EN: Show a tip for a widget; global_pos is the desired top-left (e.g. below a tab), default delay 450ms, 0 shows immediately."""
        if widget is None or not _alive(widget):
            return
        text = str(text or "").strip()
        if not text:
            self.hide()
            return
        anchor = None
        if isinstance(global_pos, QPoint):
            anchor = QPoint(global_pos)
        elif isinstance(global_pos, (tuple, list)) and len(global_pos) == 2:
            anchor = QPoint(int(global_pos[0]), int(global_pos[1]))
        delay = self._delay_ms if delay_ms is None else max(0, int(delay_ms))
        self._cancel_timer()
        self._hide_bubble()
        self._pending = {"widget": widget, "text": text, "anchor": anchor}
        if delay <= 0:
            self._show_pending()
        else:
            self._timer.start(delay)

    def _show_pending(self) -> None:
        """ZH: 定时器到点后显示待定提示，并再次隐藏原生提示避免双层。 EN: Show the pending tip when the timer fires, hiding any native tip again to avoid double layers."""
        pending = self._pending
        self._pending = None
        if not pending:
            return
        widget = pending.get("widget")
        if not _alive(widget):
            return
        try:
            colors, kind = self.colors_now()
            palette = _derive_palette(colors, kind)
            bubble = self._ensure_bubble()
            try:
                bubble.apply_font_scale()
            except Exception:
                pass
            anchor = pending.get("anchor")
            if anchor is None:
                anchor = QCursor.pos() + QPoint(12, 20)
            self._hide_native_tooltips()
            bubble.show_at(anchor, pending.get("text", ""), palette)
            self._visible = dict(pending)
            self._visible["palette"] = palette
            self._bind_anchor(widget)
        except Exception:
            self.hide()

    def _hide_native_tooltips(self) -> None:
        """ZH: 关闭所有可见原生 QTipLabel（包括直接 QToolTip.showText 调用），确保自绘提示出现时不会双层。 EN: Close every visible native QTipLabel (including direct QToolTip.showText calls) so the painted bubble never double-layers."""
        try:
            QToolTip.hideText()
        except Exception:
            pass
        try:
            for w in QApplication.topLevelWidgets():
                if _is_tooltip_window(w) and not _is_our_bubble(w):
                    if w.isVisible():
                        w.hide()
        except Exception:
            pass

    def _is_related(self, obj) -> bool:
        """ZH: 判断事件对象是否与待定/当前提示控件相同或互为祖先/子控件。 EN: Whether the event object is the pending/visible widget or an ancestor/descendant of it."""
        for rec in (self._pending, self._visible):
            if not rec:
                continue
            w = rec.get("widget")
            if w is obj:
                return True
            try:
                if isinstance(w, QWidget) and isinstance(obj, QWidget) and (w.isAncestorOf(obj) or obj.isAncestorOf(w)):
                    return True
            except Exception:
                pass
        return False

    def _resolve_tooltip(self, obj, event):
        """ZH: 解析提示文本与锚点：树/列表项、菜单项、页签、普通控件 toolTip（保留截断全文提示）。 EN: Resolve tooltip text and anchor: tree/list items, menu actions, tabs and ordinary widget toolTip (keeps elided full-text tips)."""
        pos = event.pos() if hasattr(event, "pos") else QPoint(0, 0)
        gpos = event.globalPos() if hasattr(event, "globalPos") else QCursor.pos()
        anchor = gpos + QPoint(12, 20)
        text = ""
        try:
            view = None
            if isinstance(obj, QAbstractItemView):
                view = obj
            else:
                parent = obj.parent() if isinstance(obj, QWidget) else None
                if isinstance(parent, QAbstractItemView):
                    view = parent
            if view is not None:
                idx = view.indexAt(pos)
                if idx.isValid():
                    model = view.model()
                    if model is not None:
                        data = model.data(idx, Qt.ToolTipRole)
                        if isinstance(data, str) and data.strip():
                            return data, anchor
        except Exception:
            pass
        try:
            if isinstance(obj, QMenu):
                action = obj.actionAt(pos)
                if action is not None and action.toolTip().strip():
                    return action.toolTip(), anchor
        except Exception:
            pass
        try:
            if isinstance(obj, QTabBar):
                idx = obj.tabAt(pos)
                if idx >= 0 and obj.tabToolTip(idx).strip():
                    return obj.tabToolTip(idx), anchor
        except Exception:
            pass
        try:
            tip = obj.toolTip() if isinstance(obj, QWidget) else ""
            if tip and str(tip).strip():
                text = str(tip)
        except Exception:
            text = ""
        return text, anchor

    def eventFilter(self, obj, event):
        """ZH: 应用级事件过滤器：接管 QEvent.ToolTip，清理失焦/离开/隐藏/销毁/换主题/按键/点击等触发条件。 EN: App-level filter: take over QEvent.ToolTip and clean up on focus loss/leave/hide/destroy/theme change/keys/clicks."""
        try:
            etype = event.type()
        except Exception:
            return False
        if etype == QEvent.Show:
            # ZH: 自绘提示可见时若原生提示也冒出来，立刻隐藏原生，保证不会双层。
            # EN: If a native tip appears while our bubble is visible, hide the native one immediately so layers never duplicate.
            try:
                if _is_tooltip_window(obj) and not _is_our_bubble(obj) and self._bubble is not None and self._bubble.isVisible():
                    obj.hide()
                    QTimer.singleShot(0, self._hide_native_tooltips)
            except Exception:
                pass
            return False
        if etype == QEvent.ToolTip:
            try:
                if not isinstance(obj, QWidget) or _is_our_bubble(obj):
                    return False
                if bool(obj.property("ar_custom_tooltip")):
                    # ZH: 页签条等自管提示的控件自行延迟显示，这里只拦掉原生提示避免重复。
                    # EN: Widgets managing their own tips (e.g. the tab strip) show with their own delay; suppress the native one here to avoid duplicates.
                    return True
                text, anchor = self._resolve_tooltip(obj, event)
                if text:
                    self.show_text(obj, text, anchor, delay_ms=0)
                    return True
                self.hide()
                return False
            except Exception:
                return False
        if etype in (QEvent.Leave, QEvent.Hide, QEvent.Close, QEvent.FocusOut):
            if self._is_related(obj) or (self._host is not None and obj is self._host):
                self.hide()
            return False
        if etype in (QEvent.WindowDeactivate, QEvent.ApplicationDeactivate):
            if self._pending is not None or self._visible is not None:
                self.hide()
            return False
        if etype in (QEvent.MouseButtonPress, QEvent.Wheel):
            if self._pending is not None or self._visible is not None:
                self.hide()
            return False
        if etype == QEvent.KeyPress:
            try:
                if event.key() == Qt.Key_Escape and (self._pending is not None or self._visible is not None):
                    self.hide()
            except Exception:
                pass
            return False
        if etype in (QEvent.StyleChange, QEvent.PaletteChange):
            # ZH: 只对宿主/顶层窗口的样式变化收尾；主窗口 33ms 刷新会对子按钮反复 unpolish/polish，不能因此误关正在悬停的提示。换主题本身由 set_theme/theme.stylesheet 同步关闭。 
            # EN: Only finish on host/top-level window style changes; the 33ms refresh repeatedly unpolishes/polishes child buttons and must not close a hovered tip. Theme changes close it via set_theme/theme.stylesheet sync.
            if obj is self._host or (isinstance(obj, QWidget) and obj.isWindow() and obj is not self._bubble and not _is_our_bubble(obj)):
                self.hide()
            return False
        if etype == QEvent.Destroy:
            if self._is_related(obj) or (self._host is not None and obj is self._host):
                self.hide()
                if obj is self._host:
                    self._host = None
            return False
        return False

    def teardown(self) -> None:
        """ZH: 移除事件过滤器、关闭提示并释放气泡；用于窗口关闭或测试清理。 EN: Remove the event filter, close tips and release the bubble; used on window close or test cleanup."""
        global _ACTIVE_CONTROLLER
        self.hide()
        try:
            self._app.removeEventFilter(self)
        except Exception:
            pass
        if _ACTIVE_CONTROLLER is self:
            _ACTIVE_CONTROLLER = None
        bubble = self._bubble
        self._bubble = None
        if bubble is not None:
            try:
                bubble.deleteLater()
            except Exception:
                pass


def install_tooltip_controller(host=None, *, delay_ms=None):
    """ZH: 安装/复用应用级提示控制器（主窗口启动时调用一次即可）；重复调用会绑定到最新主窗口并刷新配色。 EN: Install/reuse the app-level controller (call once at window startup); repeated calls bind the latest host and refresh colours."""
    global _ACTIVE_CONTROLLER
    ctrl = _active_controller()
    if ctrl is not None:
        if host is not None:
            ctrl.set_host(host)
        if delay_ms is not None:
            ctrl.set_delay(delay_ms)
        return ctrl
    ctrl = TooltipController(host, delay_ms=delay_ms if delay_ms is not None else TOOLTIP_DELAY_MS)
    _ACTIVE_CONTROLLER = ctrl
    return ctrl


def active_controller():
    """ZH: 返回当前已安装控制器或 None。 EN: Return the installed controller or None."""
    return _active_controller()


def show_text(widget, text, global_pos=None, delay_ms=None) -> None:
    """ZH: 显式显示提示（页签悬停等）；无控制器时自动安装，延迟默认 450ms。 EN: Explicitly show a tip (tab hover etc.); installs a controller if needed, default delay 450ms."""
    if widget is None or not _alive(widget):
        return
    host = None
    try:
        top = widget.window()
        if hasattr(top, "colors") and hasattr(top, "themes"):
            host = top
    except Exception:
        host = None
    ctrl = install_tooltip_controller(host)
    ctrl.show_text(widget, text, global_pos, delay_ms)


def hide_text() -> None:
    """ZH: 隐藏当前提示（自绘与原生）。 EN: Hide the current tip (painted and native)."""
    ctrl = _active_controller()
    if ctrl is not None:
        ctrl.hide()
    else:
        try:
            QToolTip.hideText()
        except Exception:
            pass
