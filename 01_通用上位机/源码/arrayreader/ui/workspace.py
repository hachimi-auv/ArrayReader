"""ZH: VS Code 式工作区页签：稳定视图 ID 的打开项模型与可绘制页签栏。

EN: VS Code style workspace tabs: an open-view model keyed by stable view IDs and a custom painted tab strip.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QPoint, QPointF, QRect, QRectF, QSize, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (QWidget, QPushButton, QToolButton, QMenu, QHBoxLayout, QVBoxLayout,
                               QApplication, QSizePolicy)

from ..i18n import tr as _tr
from .theme import _mix_hex, icon as theme_icon, tab_palette
from . import tooltip as _tooltip

# ZH: 活动栏按钮、卡片与页签的几何常量；布局、命中区、溢出计算和绘制共用这一尺寸来源。
# EN: Shared geometry constants for rail buttons, cards and tabs; layout, hit testing, overflow and painting use this single size source.
RAIL_BUTTON_WIDTH = 44
RAIL_BUTTON_HEIGHT = 43
RAIL_ICON_SIZE = 23
RAIL_BUTTON_GAP = 1
RAIL_PITCH = RAIL_BUTTON_HEIGHT + RAIL_BUTTON_GAP
RAIL_CARD_WIDTH = 46
RAIL_CARD_MARGIN_X = 1
RAIL_CARD_MARGIN_Y = 4
RAIL_HOVER_SIZE = 32
RAIL_HOVER_RADIUS = 4
CARD_RADIUS = 8
TAB_RADIUS = 7
TAB_FLARE = 5
# ZH: 页签悬停停留多久后显示完整标题提示（交给 TooltipController 自绘，避免原生 QToolTip 透明）。 
# EN: How long a tab must be hovered before the full-title tip appears (painted by TooltipController to avoid the transparent native QToolTip).
TAB_TOOLTIP_DELAY_MS = 320

# ZH: 视图按页面索引顺序给出稳定 ID；模型、样式与持久化均不使用翻译文字或可重排索引。
# EN: Views are given stable IDs in page index order; model, styling and persistence never use translated text or reorderable indices.
class _ViewOrder:
    """ZH: 稳定视图 ID 的有序只读序列；刻意不继承 tuple/list/dict，避免即时重译扫描把路由键当显示文案替换。

    EN: Ordered read-only sequence of stable view IDs; deliberately not a tuple/list/dict so live retranslation never treats routing keys as display text.
    """

    def __init__(self, ids):
        self._ids = tuple(ids)

    def __iter__(self):
        return iter(self._ids)

    def __len__(self):
        return len(self._ids)

    def __getitem__(self, index):
        return self._ids[index]

    def __contains__(self, value):
        return value in self._ids

    def index(self, value):
        return self._ids.index(value)

    def __repr__(self):
        return repr(self._ids)


VIEW_ORDER = _ViewOrder(("welcome", "heatmap", "trend", "calibration", "records", "health",
                         "diagnostics", "firmware", "help", "extensions", "boards"))
VIEW_PAGE = {vid: i for i, vid in enumerate(VIEW_ORDER)}


def view_icon(vid: str) -> str:
    "ZH: 返回稳定视图 ID 对应的线性图标名（字面量放在函数内，避免成为可重译模块变量）。 EN: Return the line icon name for a stable view ID (literal kept inside the function so it is never a retranslatable module variable)."
    return {"welcome": "logo", "heatmap": "map", "trend": "wave", "calibration": "calib",
            "records": "records", "health": "temp", "diagnostics": "log", "firmware": "shield",
            "help": "help", "extensions": "extensions", "boards": "chip"}.get(vid, "logo")


class RailButton(QPushButton):
    """ZH: 自绘活动栏按钮：44×43 命中区、32×32 圆角悬停底、细竖线选中标记和清楚的焦点/禁用态。

    EN: Custom-painted activity button: 44×43 hit area, 32×32 rounded hover background, thin selected bar and clear focus/disabled states.
    """

    def __init__(self, icon_name: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("railButton")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover, True)
        # ZH: 通知提示控制器本控件自行延迟显示页签标题，避免原生/自绘双层提示。 
        # EN: Tell the tooltip controller this widget shows tab titles with its own delay, preventing native/painted double tips.
        self.setProperty("ar_custom_tooltip", True)
        self.setMouseTracking(True)
        self._icon_name = str(icon_name or "")
        self.setProperty("icon_name", self._icon_name)
        self._theme = {}
        self._high_contrast = False
        self._hovered = False
        self.setFixedSize(RAIL_BUTTON_WIDTH, RAIL_BUTTON_HEIGHT)
        self.setIconSize(QSize(RAIL_ICON_SIZE, RAIL_ICON_SIZE))

    def sizeHint(self):
        "ZH: 返回与固定尺寸一致的推荐尺寸，样式装载后不依赖 QSS 最小高度。 EN: Return the same preferred size as the fixed geometry; style loading never relies on QSS minimum height."
        return QSize(RAIL_BUTTON_WIDTH, RAIL_BUTTON_HEIGHT)

    def minimumSizeHint(self):
        "ZH: 最小推荐尺寸即完整命中区，防止样式表把按钮压扁。 EN: Minimum preferred size is the full hit area so style sheets cannot squeeze the button."
        return QSize(RAIL_BUTTON_WIDTH, RAIL_BUTTON_HEIGHT)

    def set_icon_name(self, icon_name: str) -> None:
        "ZH: 更新逻辑图标名，主题重载时由此重绘。 EN: Set the logical icon name used when themes repaint."
        self._icon_name = str(icon_name or "")
        self.setProperty("icon_name", self._icon_name)
        self.update()

    def apply_theme(self, colors, high_contrast: bool = False) -> None:
        "ZH: 保存主题语义色供自绘使用，不改测量色图。 EN: Store semantic theme colours for custom painting without touching measurement maps."
        self._theme = dict(colors or {})
        self._high_contrast = bool(high_contrast)
        self.update()

    def enterEvent(self, event):
        "ZH: 进入按钮时显示局部悬停底。 EN: Show the local hover background when the pointer enters."
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def mouseMoveEvent(self, event):
        "ZH: 鼠标在本按钮上移动时也保持局部悬停底（除原生 enter 事件外兼容真实指针/测试移动）。 EN: Keep the local hover background on mouse moves over the button, complementing native enter events for real pointers and tests."
        if self.isEnabled() and not self._hovered:
            self._hovered = True
            self.update()
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        "ZH: 离开按钮时清除悬停底。 EN: Clear the hover background when the pointer leaves."
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        "ZH: 活动栏按钮由 Space 或 Enter 触发一次且不进自动重复，和鼠标点击同源。 EN: Rail buttons activate once on Space or Enter (auto-repeat ignored), through the same click path as the mouse."
        if event.key() in (Qt.Key_Space, Qt.Key_Return, Qt.Key_Enter):
            if not event.isAutoRepeat():
                self.click()
            event.accept()
            return
        super().keyPressEvent(event)

    def paintEvent(self, event):
        "ZH: 绘制局部圆角底、图标与选中竖线；不使用整行 QSS 色块。 EN: Paint the local rounded background, icon and selected bar; never a full-row QSS colour block."
        colors = self._theme
        if not colors:
            colors = {"text": "#222222", "weak": "#666666", "accent": "#0067B5",
                      "selected": "#CFE8FF", "nav": "#EDEDF5", "border": "#CFCFCF"}
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        vr = QRectF((w - RAIL_HOVER_SIZE) / 2.0, (h - RAIL_HOVER_SIZE) / 2.0,
                    RAIL_HOVER_SIZE, RAIL_HOVER_SIZE)
        enabled = self.isEnabled()
        hovered = enabled and (self._hovered or self.underMouse())
        checked = self.isChecked()
        accent = QColor(colors.get("accent", "#0067B5"))
        if checked:
            if self._high_contrast:
                p.setBrush(QColor(colors.get("selected", "#CFE8FF")))
            else:
                tint = QColor(accent)
                tint.setAlpha(46)
                p.setBrush(tint)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(vr, RAIL_HOVER_RADIUS, RAIL_HOVER_RADIUS)
            p.setBrush(accent if enabled else QColor(colors.get("weak", "#666666")))
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(2.0, (h - 20) / 2.0, 2.0, 20.0), 1.0, 1.0)
        elif hovered:
            if self._high_contrast:
                p.setBrush(QColor(colors.get("selected", "#CFE8FF")))
            else:
                tint = QColor(accent)
                tint.setAlpha(24)
                p.setBrush(tint)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(vr, RAIL_HOVER_RADIUS, RAIL_HOVER_RADIUS)
        if self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(accent, 2.0 if self._high_contrast else 1.5))
            p.drawRoundedRect(vr.adjusted(-2.0, -2.0, 2.0, 2.0), RAIL_HOVER_RADIUS + 2, RAIL_HOVER_RADIUS + 2)
        if enabled:
            if checked:
                ink = accent
            elif hovered:
                ink = QColor(colors.get("text", "#222222"))
            else:
                ink = QColor(_mix_hex(colors.get("text", "#222222"), colors.get("weak", "#666666"), 0.35))
        else:
            ink = QColor(colors.get("weak", "#666666"))
        icon_name = self._icon_name or str(self.property("icon_name") or "logo")
        pm = theme_icon(icon_name, ink.name(), 64).pixmap(QSize(RAIL_ICON_SIZE, RAIL_ICON_SIZE))
        p.drawPixmap(int(round((w - RAIL_ICON_SIZE) / 2.0)), int(round((h - RAIL_ICON_SIZE) / 2.0)), pm)
        p.end()

class WorkspaceModel:
    """ZH: 打开项模型：页签顺序与堆栈下标分离；固定项集中在左侧；关闭历史按视图 ID 保存。

    EN: Open-view model: tab order is independent of stack indices; pinned views stay on the left; close history is keyed by view ID.
    """

    def __init__(self, view_ids=VIEW_ORDER):
        self.view_ids = tuple(view_ids)
        self._order: list[str] = []
        self.pinned: set[str] = set()
        self.active: str | None = None
        self.mru: list[str] = []
        self.closed: list[dict] = []

    @property
    def open_ids(self) -> list[str]:
        "ZH: 返回视觉顺序的已打开视图 ID 副本。 EN: Return a copy of open view IDs in visual order."
        return list(self._order)

    def is_open(self, vid: str) -> bool:
        "ZH: 指定视图是否已打开。 EN: Whether a view is open."
        return vid in self._order

    def index_of(self, vid: str) -> int:
        "ZH: 已打开视图的视觉顺序索引，未打开返回 -1。 EN: Visual index of an open view, or -1."
        return self._order.index(vid) if vid in self._order else -1

    def pinned_count(self) -> int:
        "ZH: 左侧固定视图数量。 EN: Number of pinned views on the left."
        return sum(1 for v in self._order if v in self.pinned)

    def _touch_mru(self, vid: str) -> None:
        # ZH: 最近使用列表只保留仍打开的视图，最新在前。
        # EN: The MRU list only keeps open views, newest first.
        if vid in self.mru:
            self.mru.remove(vid)
        self.mru.insert(0, vid)

    def _pick_active(self) -> str | None:
        # ZH: 关闭当前项后回退到最近使用且仍打开的项。
        # EN: After closing the active view fall back to the most recently used view still open.
        for v in self.mru:
            if v in self._order:
                return v
        return self._order[0] if self._order else None

    def activate(self, vid: str) -> bool:
        "ZH: 首次激活打开并追加到末尾，重复激活只聚焦；不改设备、不发命令。 EN: First activation opens at the end; repeated activation only focuses; never switches boards or sends commands."
        if vid not in self.view_ids:
            return False
        if vid not in self._order:
            self._order.append(vid)
        self.active = vid
        self._touch_mru(vid)
        return True

    def _remember_close(self, vid: str, idx: int) -> None:
        # ZH: 记录关闭时的视觉位置用于 Ctrl+Shift+T 恢复。
        # EN: Remember the visual position at close time for Ctrl+Shift+T restore.
        self.closed.append({"id": vid, "index": int(idx)})
        if len(self.closed) > 40:
            del self.closed[:20]

    def close(self, vid: str) -> bool:
        "ZH: 关闭普通页（固定项不可直接关闭）；关闭只移除视图入口，不销毁页面或采集对象。 EN: Close an ordinary tab (pinned tabs cannot be closed directly); closing only removes the view entry and destroys no page or capture object."
        if vid not in self._order or vid in self.pinned:
            return False
        idx = self._order.index(vid)
        self._remember_close(vid, idx)
        self._order.remove(vid)
        if vid in self.mru:
            self.mru.remove(vid)
        if self.active == vid or self.active not in self._order:
            self.active = self._pick_active()
        return True

    def close_others(self, vid: str) -> list[str]:
        "ZH: 关闭除目标外的普通页；固定项保持打开。 EN: Close ordinary tabs except the target; pinned tabs stay open."
        if vid not in self._order:
            return []
        closed = []
        for other in list(self._order):
            if other != vid and other not in self.pinned and self.close(other):
                closed.append(other)
        if vid in self._order:
            self.active = vid
            self._touch_mru(vid)
        return closed

    def close_right(self, vid: str) -> list[str]:
        "ZH: 关闭目标右侧的普通页；固定项跳过。 EN: Close ordinary tabs to the right of the target; pinned tabs are skipped."
        if vid not in self._order:
            return []
        idx = self._order.index(vid)
        closed = []
        for other in list(self._order[idx + 1:]):
            if other not in self.pinned and self.close(other):
                closed.append(other)
        return closed

    def pin(self, vid: str) -> bool:
        "ZH: 固定某页并移到左侧固定组末尾。 EN: Pin a view and move it to the end of the left pinned cluster."
        if vid not in self._order or vid in self.pinned:
            return False
        self.pinned.add(vid)
        self._order.remove(vid)
        # ZH: 移除后再计算其余固定项数量，把新固定页放到固定组末尾。
        # EN: Count the other pinned views after removal and place the newly pinned view at the end of the pinned cluster.
        self._order.insert(self.pinned_count(), vid)
        return True

    def unpin(self, vid: str) -> bool:
        "ZH: 解除固定并移到普通组最左侧。 EN: Unpin a view and move it to the left edge of the ordinary group."
        if vid not in self.pinned:
            return False
        self.pinned.discard(vid)
        if vid in self._order:
            self._order.remove(vid)
            self._order.insert(self.pinned_count(), vid)
        return True

    def reorder(self, vid: str, target_index: int) -> bool:
        "ZH: 按最终视觉下标重排，固定组与普通组互不跨越。 EN: Reorder to a final visual index without crossing the pinned/ordinary boundary."
        if vid not in self._order:
            return False
        n = len(self._order)
        pc = self.pinned_count()
        old = self._order.index(vid)
        try:
            target = int(target_index)
        except Exception:
            return False
        if vid in self.pinned:
            target = max(0, min(max(0, pc - 1), target))
        else:
            target = max(pc, min(n - 1, target))
        if target == old:
            return False
        self._order.pop(old)
        self._order.insert(target, vid)
        return True

    def restore_closed(self) -> str | None:
        "ZH: 恢复最近关闭的视图并激活；已打开或无效项跳过。 EN: Restore and activate the most recently closed view, skipping invalid or already open entries."
        while self.closed:
            rec = self.closed.pop()
            vid = rec.get("id")
            if vid not in self.view_ids or vid in self._order:
                continue
            idx = int(rec.get("index") or 0)
            pc = self.pinned_count()
            idx = max(pc, min(len(self._order), idx))
            self._order.insert(idx, vid)
            self.active = vid
            self._touch_mru(vid)
            return vid
        return None

    def snapshot(self) -> dict:
        "ZH: 只含无副作用界面状态的快照（稳定 ID）。 EN: Snapshot of harmless UI state only (stable IDs)."
        return {"open": list(self._order), "active": self.active,
                "pinned": [v for v in self._order if v in self.pinned]}

    def restore_snapshot(self, data) -> bool:
        "ZH: 从快照恢复打开项、固定项与当前项；不触发任何导航命令或硬件操作。 EN: Restore open/pinned/active entries from a snapshot without navigation commands or hardware actions."
        if not isinstance(data, dict):
            return False
        ids = [v for v in (data.get("open") or []) if isinstance(v, str) and v in self.view_ids]
        pinned = [v for v in (data.get("pinned") or []) if v in ids]
        active = data.get("active")
        if not ids:
            self._order, self.pinned, self.active, self.mru = [], set(), None, []
            return True
        ordered = []
        for v in ids:
            if v in pinned and v not in ordered:
                ordered.append(v)
        for v in ids:
            if v not in ordered:
                ordered.append(v)
        self._order = ordered
        self.pinned = set(pinned)
        self.active = active if active in ordered else ordered[0]
        self.mru = [self.active] + [v for v in reversed(ordered) if v != self.active]
        self.closed = []
        return True

    def clear_history(self) -> None:
        "ZH: 清空关闭历史（恢复默认布局时使用，不影响打开项）。 EN: Clear close history (used by reset layout; open views are untouched)."
        self.closed = []


class _TabStrip(QWidget):
    """ZH: 自绘单行页签：活动/悬停关闭符号占固定槽位、固定图标、落点线和键盘焦点。

    EN: Custom single-row tab strip: reserved close slot for active/hover tabs, pin glyph, drop indicator and keyboard focus ring.
    """

    def __init__(self, owner: "WorkspaceTabs"):
        super().__init__(owner)
        self.owner = owner
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_Hover, True)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.scroll_offset = 0.0
        self.hover_index = -1
        self.hover_close = -1
        self.close_armed = -1
        self.press_index = -1
        self.press_pos = QPoint()
        self.drag_index = -1
        self.drop_boundary = -1
        self.drop_final = -1
        self._metrics_key = None
        self._rects: list[QRect] = []
        self._close_rects: list[QRect] = []
        self._text_rects: list[QRect] = []
        self._titles: list[str] = []
        self._widths: list[int] = []
        self.setFixedHeight(self.bar_height())

    def bar_height(self) -> int:
        "ZH: 依字体度量取 32–36 逻辑像素。 EN: 32–36 logical pixels from font metrics."
        h = self.fontMetrics().height() + 16
        return int(max(32, min(36, h)))

    def update_metrics(self) -> None:
        "ZH: 字体或语言变化后刷新栏高与布局缓存。 EN: Refresh bar height and layout cache after font/language changes."
        self.setFixedHeight(self.bar_height())
        self._metrics_key = None
        self.updateGeometry()
        self.update()

    def _title(self, vid: str) -> str:
        # ZH: 标题来自当前语言的稳定页面名称，悬停与无障碍使用完整文本。
        # EN: Titles come from current-language page names; hover and accessibility use the full text.
        return str(self.owner.title_for(vid))

    def _ensure_layout(self) -> None:
        # ZH: 计算每个页签的自然宽度（上限 200 逻辑像素）和固定槽位，文字优先省略而非挤压。
        # EN: Compute natural tab widths (capped at 200 logical pixels) and reserved slots; text elides instead of squeezing.
        self.ensurePolished()
        model = self.owner.model
        ids = model.open_ids
        titles = [self._title(v) for v in ids]
        # ZH: 样式表应用后的实际字体 key 参与布局缓存，避免字宽变化后省略号误截断英文。
        # EN: Include the polished font key in the layout cache so an applied stylesheet font never causes false English elision.
        key = (tuple(ids), tuple(v for v in ids if v in model.pinned), tuple(titles), self.bar_height(),
               self.fontMetrics().height(), self.font().key(), self.owner.palette_version)
        if key == self._metrics_key:
            return
        self._metrics_key = key
        fm = self.fontMetrics()
        rects, close_rects, text_rects, widths = [], [], [], []
        x = 0
        h = self.bar_height()
        for vid, title in zip(ids, titles):
            tw = min(200, max(24, fm.horizontalAdvance(title)))
            # ZH: 左内边距 10 + 16 图标 + 6 间距 + 文本 + 6 + 20 关闭槽 + 10 右内边距。
            # EN: 10 left pad + 16 icon + 6 gap + text + 6 + 20 close slot + 10 right pad.
            w = 10 + 16 + 6 + tw + 6 + 20 + 10
            rect = QRect(int(round(x)), 0, int(w), h)
            text_rect = QRect(rect.x() + 32, 0, int(tw), h)
            close_rect = QRect(rect.x() + w - 10 - 20, (h - 20) // 2, 20, 20)
            rects.append(rect); text_rects.append(text_rect); close_rects.append(close_rect); widths.append(int(w))
            x += w
        self._rects, self._close_rects, self._text_rects, self._widths = rects, close_rects, text_rects, widths
        self._titles = titles
        self._clamp_offset()

    def content_width(self) -> int:
        "ZH: 所有页签的总像素宽度。 EN: Total pixel width of all tabs."
        self._ensure_layout()
        return sum(self._widths)

    def _max_offset(self) -> float:
        return float(max(0, self.content_width() - max(1, self.width())))

    def _clamp_offset(self) -> None:
        # ZH: 横向滚动偏移限制在内容范围内。
        # EN: Keep horizontal scroll offset within the content range.
        self.scroll_offset = max(0.0, min(self.scroll_offset, self._max_offset()))

    def ensure_visible(self, vid: str) -> None:
        "ZH: 激活项自动滚入可视区。 EN: Scroll the active tab into view automatically."
        self._ensure_layout()
        model = self.owner.model
        if vid not in model.open_ids:
            return
        i = model.open_ids.index(vid)
        if i >= len(self._rects):
            return
        r = self._rects[i]
        view_w = max(1, self.width())
        if r.x() < self.scroll_offset:
            self.scroll_offset = float(r.x())
        elif r.x() + r.width() > self.scroll_offset + view_w:
            self.scroll_offset = float(r.x() + r.width() - view_w)
        self._clamp_offset()
        self.owner.update_scroll_buttons()
        self.update()

    def scroll_by(self, dx: float) -> None:
        "ZH: 按像素横向滚动页签栏。 EN: Scroll the tab strip horizontally by pixels."
        self.scroll_offset += float(dx)
        self._clamp_offset()
        self.owner.update_scroll_buttons()
        self.update()

    def index_at(self, pos) -> int:
        "ZH: 命中测试：返回坐标下的页签索引，不修改激活项。 EN: Hit test: tab index under a point without changing activation."
        self._ensure_layout()
        x = float(pos.x()) + self.scroll_offset
        if pos.y() < 0 or pos.y() >= self.height():
            return -1
        for i, r in enumerate(self._rects):
            if r.x() <= x < r.right() + 1:
                return i
        return -1

    def visual_rect(self, index: int) -> QRect:
        "ZH: 页签在控件内的当前可见矩形（含滚动偏移）。 EN: Current visible tab rectangle in widget coordinates including scroll offset."
        self._ensure_layout()
        if not (0 <= index < len(self._rects)):
            return QRect()
        r = self._rects[index]
        return QRect(int(round(r.x() - self.scroll_offset)), r.y(), r.width(), r.height())

    def close_rect_visible(self, index: int) -> QRect:
        "ZH: 关闭热区的可见矩形，尺寸至少 20×20。 EN: Visible close hit rectangle, at least 20×20."
        r = self.visual_rect(index)
        if r.isNull():
            return QRect()
        cr = self._close_rects[index]
        return QRect(int(round(cr.x() - self.scroll_offset)), cr.y(), cr.width(), cr.height())

    def _request_close(self, vid: str) -> None:
        # ZH: 关闭只走模型的普通页关闭路径，不激活该页。
        # EN: Closing goes through the model ordinary-close path and never activates the tab.
        if self.owner.model.close(vid):
            self.owner.after_model_change()

    def _begin_drag(self, index: int) -> None:
        # ZH: 开始拖动并给出初始落点；固定组与普通组边界由模型约束。
        # EN: Start dragging with an initial drop target; the model enforces pinned/ordinary boundaries.
        self.drag_index = index
        self.drop_boundary = index
        self.drop_final = index
        self.setCursor(Qt.ClosedHandCursor)
        self.update()

    def _update_drop(self, x: float) -> None:
        # ZH: 根据各页签中心计算插入边界，再换算成移动后的最终下标。
        # EN: Compute the insertion boundary from tab centers, then convert to the final index after removing the dragged tab.
        self._ensure_layout()
        model = self.owner.model
        ids = model.open_ids
        if not (0 <= self.drag_index < len(ids)):
            return
        cx = float(x) + self.scroll_offset
        boundary = 0
        for r in self._rects:
            if cx > r.x() + r.width() / 2.0:
                boundary += 1
            else:
                break
        final = boundary - 1 if boundary > self.drag_index else boundary
        n = len(ids)
        pc = model.pinned_count()
        vid = ids[self.drag_index]
        if vid in model.pinned:
            final = max(0, min(max(0, pc - 1), final))
        else:
            final = max(pc, min(n - 1, final))
        self.drop_boundary = boundary
        self.drop_final = final
        self.update()

    def _finish_mouse(self) -> None:
        # ZH: 清除按下/拖动临时状态，避免下一次点击误用旧落点。
        # EN: Clear press/drag state so a later click cannot reuse a stale drop target.
        self.press_index = -1
        self.close_armed = -1
        self.drag_index = -1
        self.drop_boundary = -1
        self.drop_final = -1
        self.setCursor(Qt.ArrowCursor)
        self.update()

    def mousePressEvent(self, e):
        "ZH: 左键按下准备点击或拖动，中键立即关闭普通页。 EN: Left press arms click/drag; middle press closes an ordinary tab immediately."
        if e.button() == Qt.MiddleButton:
            idx = self.index_at(e.position())
            if idx >= 0:
                vid = self.owner.model.open_ids[idx]
                if vid not in self.owner.model.pinned:
                    self._request_close(vid)
            e.accept()
            return
        if e.button() == Qt.LeftButton:
            idx = self.index_at(e.position())
            if idx < 0:
                self._finish_mouse()
                e.accept()
                return
            vid = self.owner.model.open_ids[idx]
            if self.close_rect_visible(idx).contains(e.position().toPoint()) and vid not in self.owner.model.pinned:
                self.close_armed = idx
                e.accept()
                return
            self.press_index = idx
            self.press_pos = e.position().toPoint()
            self._begin_drag_ready = True
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        "ZH: 悬停更新关闭符号与提示；按住左键超过拖动阈值后显示落点线。 EN: Hover updates close glyphs/tooltips; holding left past the drag threshold shows a drop line."
        pos = e.position().toPoint()
        idx = self.index_at(e.position())
        model = self.owner.model
        if idx != self.hover_index:
            self.hover_index = idx
            if idx >= 0:
                title = self._titles[idx] if idx < len(self._titles) else self._title(model.open_ids[idx])
                # ZH: 换主题/悬停切换由控制器统一处理读数与清理，页签只更新延迟提示内容。 
                # EN: The controller handles theme/cleanup and reading; the strip only updates the delayed tip content.
                _tooltip.show_text(self, title, self.mapToGlobal(QPoint(pos.x(), self.height())), delay_ms=TAB_TOOLTIP_DELAY_MS)
            else:
                _tooltip.hide_text()
            self.update()
        if (e.buttons() & Qt.LeftButton) and self.press_index >= 0 and self.close_armed < 0:
            d = pos - self.press_pos
            if self.drag_index < 0 and (abs(d.x()) >= QApplication.startDragDistance() or abs(d.y()) >= QApplication.startDragDistance()):
                self._begin_drag(self.press_index)
            if self.drag_index >= 0:
                self._update_drop(e.position().x())
                if e.position().x() < 24 and self.scroll_offset > 0:
                    self.scroll_by(-14)
                    self._update_drop(e.position().x())
                elif e.position().x() > self.width() - 24 and self.scroll_offset < self._max_offset():
                    self.scroll_by(14)
                    self._update_drop(e.position().x())
        hc = -1
        if idx >= 0 and idx < len(self._titles):
            vid = model.open_ids[idx]
            if vid not in model.pinned and self.close_rect_visible(idx).contains(pos):
                hc = idx
        if hc != self.hover_close:
            self.hover_close = hc
            self.setCursor(Qt.PointingHandCursor if hc >= 0 else (Qt.ClosedHandCursor if self.drag_index >= 0 else Qt.ArrowCursor))
            self.update()
        e.accept()

    def mouseReleaseEvent(self, e):
        "ZH: 释放左键：确认关闭、提交重排或激活页签。 EN: Release left button: confirm close, commit reorder or activate the tab."
        if e.button() != Qt.LeftButton:
            e.accept()
            return
        model = self.owner.model
        ids = model.open_ids
        idx = self.index_at(e.position())
        changed = False
        if self.close_armed >= 0:
            if idx == self.close_armed and 0 <= idx < len(ids):
                vid = ids[idx]
                if vid not in model.pinned and model.close(vid):
                    changed = True
            self._finish_mouse()
            if changed:
                self.owner.after_model_change()
            e.accept()
            return
        if self.drag_index >= 0:
            drag = self.drag_index
            final = self.drop_final
            if 0 <= drag < len(ids) and final >= 0 and final != drag:
                changed = model.reorder(ids[drag], final)
            self._finish_mouse()
            if changed:
                self.owner.after_model_change()
            e.accept()
            return
        if self.press_index >= 0 and idx == self.press_index and 0 <= idx < len(ids):
            vid = ids[idx]
            self._finish_mouse()
            self.owner.viewRequested.emit(vid)
            e.accept()
            return
        self._finish_mouse()
        e.accept()

    def mouseDoubleClickEvent(self, e):
        "ZH: 双击只会激活页签，不改变缩放或设备状态。 EN: Double click only activates the tab; zoom and device state stay untouched."
        if e.button() == Qt.LeftButton:
            idx = self.index_at(e.position())
            if idx >= 0:
                self.owner.viewRequested.emit(self.owner.model.open_ids[idx])
            e.accept()
            return
        super().mouseDoubleClickEvent(e)

    def leaveEvent(self, e):
        "ZH: 鼠标离开时清除悬停态。 EN: Clear hover state when the mouse leaves."
        self.hover_index = -1
        self.hover_close = -1
        _tooltip.hide_text()
        self.update()
        super().leaveEvent(e)

    def contextMenuEvent(self, e):
        "ZH: 右键在点击位置处理所点页签，不激活它，也不切换设备。 EN: Right-click acts on the tab under the pointer without activating it or switching devices."
        idx = self.index_at(e.pos())
        if idx >= 0:
            vid = self.owner.model.open_ids[idx]
            self.owner._context_menu_for(vid, e.globalPos())
            e.accept()
            return
        super().contextMenuEvent(e)

    def wheelEvent(self, e):
        "ZH: 滚轮横向滚动页签栏，不改变激活项或设备。 EN: Wheel scrolls the tab strip horizontally without changing the active view or device."
        d = e.angleDelta()
        dx = d.x() if abs(d.x()) >= abs(d.y()) else d.y()
        if dx:
            self.scroll_by(-dx * 0.6)
            e.accept()
        else:
            super().wheelEvent(e)

    def keyPressEvent(self, e):
        "ZH: 页签栏聚焦时方向键/Home/End 切换相邻页，Shift+F10 或菜单键打开右键菜单。 EN: With focus on the strip, arrows/Home/End switch adjacent views; Shift+F10 or the Menu key opens the tab menu."
        model = self.owner.model
        ids = model.open_ids
        if not ids:
            super().keyPressEvent(e)
            return
        key = e.key()
        if key in (Qt.Key_F10,) and (e.modifiers() & Qt.ShiftModifier):
            self.owner.open_keyboard_menu()
            e.accept()
            return
        if key == Qt.Key_Menu:
            self.owner.open_keyboard_menu()
            e.accept()
            return
        if key == Qt.Key_Escape and self.drag_index >= 0:
            self._finish_mouse()
            e.accept()
            return
        cur = model.active if model.active in ids else ids[0]
        pos = ids.index(cur) if cur in ids else 0
        target = None
        if key in (Qt.Key_Left, Qt.Key_Right):
            step = -1 if key == Qt.Key_Left else 1
            target = ids[(pos + step) % len(ids)]
        elif key == Qt.Key_Home:
            target = ids[0]
        elif key == Qt.Key_End:
            target = ids[-1]
        elif key in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            target = cur
        if target is not None:
            self.owner.viewRequested.emit(target)
            e.accept()
            return
        super().keyPressEvent(e)

    def focusInEvent(self, e):
        "ZH: 获得键盘焦点时重绘焦点环。 EN: Repaint the focus ring when keyboard focus arrives."
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        "ZH: 失去键盘焦点时重绘。 EN: Repaint when keyboard focus leaves."
        super().focusOutEvent(e)
        self.update()

    def resizeEvent(self, e):
        "ZH: 尺寸变化时钳制滚动并让激活项保持可见。 EN: Clamp scrolling and keep the active tab visible on resize."
        super().resizeEvent(e)
        self._metrics_key = None
        self._ensure_layout()
        self.owner.update_scroll_buttons()

    def _tab_shape(self, vr: QRect) -> QPainterPath:
        "ZH: 活动页签轮廓：顶部圆角、垂直边与底部向外扩展的反向圆弧。 EN: Active tab outline with rounded top corners, vertical sides and outward bottom flares."
        x, y, w, h = float(vr.x()), float(vr.y()), float(vr.width()), float(vr.height())
        r, f = float(TAB_RADIUS), float(TAB_FLARE)
        left_flare = f if x > 0.5 else 0.0
        right_flare = f if x + w < self.width() - 0.5 else 0.0
        path = QPainterPath()
        path.moveTo(x + r, y)
        path.lineTo(x + w - r, y)
        path.quadTo(x + w, y, x + w, y + r)
        path.lineTo(x + w, y + h - f)
        path.quadTo(x + w, y + h, x + w + right_flare, y + h)
        path.lineTo(x - left_flare, y + h)
        path.quadTo(x, y + h, x, y + h - f)
        path.lineTo(x, y + r)
        path.quadTo(x, y, x + r, y)
        path.closeSubpath()
        return path

    def _hover_shape(self, vr: QRect) -> QPainterPath:
        "ZH: 非活动页签的悬停顶圆角形状，底边保持开放以融入底带。 EN: Rounded-top hover shape for inactive tabs with an open bottom merging into the band."
        x, y, w = float(vr.x() + 2), 2.0, float(vr.width() - 4)
        h, r = float(self.height() - 2), 6.0
        path = QPainterPath()
        path.moveTo(x, y + h)
        path.lineTo(x, y + r)
        path.quadTo(x, y, x + r, y)
        path.lineTo(x + w - r, y)
        path.quadTo(x + w, y, x + w, y + r)
        path.lineTo(x + w, y + h)
        path.closeSubpath()
        return path

    def paintEvent(self, e):
        "ZH: 自绘页签栏：抗锯齿圆角、底带融合、活动页签外扩圆弧、高对比边界、关闭/固定槽位、落点、滚动裁切与焦点。 EN: Paint the strip with antialiased rounded corners, band blending, active-tab outward bottom flares, high-contrast borders, close/pin slots, drop hint, scroll clipping and focus."
        self._ensure_layout()
        pal = self.owner.palette
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            model = self.owner.model
            ids = model.open_ids
            h = self.height()
            w = self.width()
            active_window = self.window().isActiveWindow() if self.window() is not None else True
            focus_here = self.hasFocus()
            fm = self.fontMetrics()
            hc = bool(self.owner.high_contrast)
            # ZH: 裁切到卡片顶部圆角；右侧仍有工具按钮时不把接缝一侧切成圆角。
            # EN: Clip to the card top corners and keep the seam square when toolbar buttons sit on the right.
            parent = self.parentWidget()
            right_round = TAB_RADIUS if (parent is not None and abs(parent.width() - w) < 1) else 0
            clip = QPainterPath()
            clip.moveTo(0, h)
            clip.lineTo(0, TAB_RADIUS)
            clip.quadTo(0, 0, TAB_RADIUS, 0)
            clip.lineTo(w - right_round, 0)
            if right_round:
                clip.quadTo(w, 0, w, right_round)
            clip.lineTo(w, h)
            clip.closeSubpath()
            p.setClipPath(clip)
            active_idx = next((i for i, vid in enumerate(ids) if vid == model.active), -1)
            # ZH: 先画非活动页签的悬停底和细分隔，再画活动页签，保证外扩圆弧不被相邻色块盖住。
            # EN: Paint inactive hovers and subtle separators first, then the active tab so its flare is never covered by neighbouring fills.
            for i, (vid, r) in enumerate(zip(ids, self._rects)):
                vr = QRect(int(round(r.x() - self.scroll_offset)), r.y(), r.width(), r.height())
                if vr.right() < 0 or vr.left() > w:
                    continue
                if i != active_idx and i == self.hover_index:
                    p.fillPath(self._hover_shape(vr), QColor(pal["hoverBg"]))
            for i in range(1, len(ids)):
                if i == active_idx or (i - 1) == active_idx or i == self.hover_index or (i - 1) == self.hover_index:
                    continue
                vr = QRect(int(round(self._rects[i].x() - self.scroll_offset)), 0, self._rects[i].width(), h)
                if vr.right() < 0 or vr.left() > w:
                    continue
                p.setPen(QPen(QColor(pal["separator"]), 1))
                p.drawLine(vr.left(), 9, vr.left(), h - 9)
            # ZH: 在活动页签之前画底带下沿；活动页签的下沿和反向圆弧以内容底色覆盖它，形成无缝连接。
            # EN: Draw the band edge before the active tab; the active fill and flares cover it so content connects seamlessly.
            p.setPen(QPen(QColor(pal["border"] if hc else pal["separator"]), 1))
            p.drawLine(0, h - 1, w, h - 1)
            if 0 <= active_idx < len(ids):
                ar = self._rects[active_idx]
                avr = QRect(int(round(ar.x() - self.scroll_offset)), ar.y(), ar.width(), ar.height())
                apath = self._tab_shape(avr)
                p.fillPath(apath, QColor(pal["editorBg"]))
                if hc:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(pal["border"]), 1.5))
                    p.drawPath(apath)
            for i, (vid, r) in enumerate(zip(ids, self._rects)):
                vr = QRect(int(round(r.x() - self.scroll_offset)), r.y(), r.width(), r.height())
                if vr.right() < 0 or vr.left() > w:
                    continue
                active = vid == model.active
                hovered = i == self.hover_index
                pinned = vid in model.pinned
                p.save()
                p.setClipRect(vr)
                ink = QColor(pal["text"] if (active or hovered) else pal["weak"])
                if not active_window and active:
                    ink = QColor(pal["activeTextInactive"])
                icon_name = view_icon(vid)
                pm = theme_icon(icon_name, ink.name(), 64).pixmap(QSize(16, 16))
                ix = vr.x() + 10
                if ix + 16 > 0 and ix < w:
                    p.drawPixmap(ix, (h - 16) // 2, pm)
                tr_ = self._text_rects[i]
                text_rect = QRect(int(round(tr_.x() - self.scroll_offset)), 0, tr_.width(), h)
                title = self._titles[i] if i < len(self._titles) else self._title(vid)
                elided = fm.elidedText(title, Qt.ElideRight, max(1, text_rect.width() + 1))
                p.setPen(ink)
                p.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter, elided)
                slot = self.close_rect_visible(i)
                if pinned:
                    pin_ink = QColor(pal["accent"] if active else pal["weak"])
                    pin_pm = theme_icon("pin", pin_ink.name(), 64).pixmap(QSize(16, 16))
                    p.drawPixmap(slot.x() + 2, (h - 16) // 2, pin_pm)
                elif active or hovered or self.close_armed == i:
                    if self.hover_close == i or self.close_armed == i:
                        p.setPen(Qt.NoPen)
                        p.setBrush(QColor(pal["closeHoverBg"]))
                        p.drawRoundedRect(QRectF(slot).adjusted(1.5, 1.5, -1.5, -1.5), 4.0, 4.0)
                        glyph = QColor(pal["text"])
                    else:
                        glyph = QColor(pal["weak"] if not active else pal["text"])
                    p.setPen(QPen(glyph, 1.4, Qt.SolidLine, Qt.RoundCap))
                    c = QRectF(slot).center()
                    p.drawLine(QPointF(c.x() - 4.5, c.y() - 4.5), QPointF(c.x() + 4.5, c.y() + 4.5))
                    p.drawLine(QPointF(c.x() + 4.5, c.y() - 4.5), QPointF(c.x() - 4.5, c.y() + 4.5))
                p.restore()
                if focus_here and active:
                    p.setBrush(Qt.NoBrush)
                    p.setPen(QPen(QColor(pal["focus"]), 2 if hc else 1))
                    p.drawRoundedRect(QRectF(vr).adjusted(2.5, 3.0, -2.5, -3.5), 5.0, 5.0)
            if not ids:
                p.setPen(QColor(pal["weak"]))
                p.drawText(self.rect().adjusted(12, 0, -8, 0), Qt.AlignLeft | Qt.AlignVCenter, _tr("ui.workspace.no_tabs"))
            if self.drag_index >= 0 and self.drop_boundary >= 0 and self.drop_final != self.drag_index:
                x = 0.0
                if self.drop_boundary < len(self._rects):
                    x = self._rects[self.drop_boundary].x()
                elif self._rects:
                    x = self._rects[-1].x() + self._rects[-1].width()
                vx = int(round(x - self.scroll_offset))
                vx = max(1, min(w - 2, vx))
                p.fillRect(QRect(vx, 3, 2, h - 6), QColor(pal["accent"]))
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(pal["accent"]))
                p.drawPolygon(QPolygonF([QPointF(vx - 4, 3), QPointF(vx + 6, 3), QPointF(vx + 1, 8)]))
        finally:
            p.end()

class WorkspaceTabs(QWidget):
    """ZH: 编辑器页签栏容器：页签条、左右滚动按钮和全部打开项菜单。

    EN: Editor tab bar container: tab strip, left/right scroll buttons and the all-open-views menu.
    """

    viewRequested = Signal(str)
    stateChanged = Signal()

    def __init__(self, model: WorkspaceModel, parent=None, *, title_for=None):
        super().__init__(parent)
        self.model = model
        self.title_for = title_for or (lambda vid: vid)
        self.palette = tab_palette({})
        self.high_contrast = False
        self.palette_version = 0
        self._last_menu = None
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.strip = _TabStrip(self)
        lay.addWidget(self.strip, 1)
        self.scroll_left = self._tool("chevron_left", "ui.workspace.scroll_left")
        self.scroll_right = self._tool("chevron_right", "ui.workspace.scroll_right")
        self.overflow_btn = self._tool("more", "ui.workspace.views_menu")
        lay.addWidget(self.scroll_left)
        lay.addWidget(self.scroll_right)
        lay.addWidget(self.overflow_btn)
        self.scroll_left.clicked.connect(lambda: self.strip.scroll_by(-160))
        self.scroll_right.clicked.connect(lambda: self.strip.scroll_by(160))
        self.overflow_btn.clicked.connect(self._show_views_menu)
        self.scroll_left.setVisible(False)
        self.scroll_right.setVisible(False)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.retranslate()
        self.setFocusProxy(self.strip)

    def _tool(self, icon_name: str, tip_key: str) -> QToolButton:
        # ZH: 页签栏工具按钮统一 32 逻辑像素宽、与栏同高，仅图标并用双语名称与提示。
        # EN: Tab toolbar buttons are 32 logical pixels wide and strip-high, icon-only with bilingual names and tooltips.
        b = QToolButton()
        b.setObjectName("workspaceTool")
        b.setAutoRaise(True)
        b.setFocusPolicy(Qt.TabFocus)
        b.setFixedWidth(30)
        b.setProperty("icon_name", icon_name)
        b.setProperty("tip_key", tip_key)
        b.setIconSize(QSize(16, 16))
        b.setToolButtonStyle(Qt.ToolButtonIconOnly)
        return b

    def paintEvent(self, e):
        "ZH: 绘制页签栏顶部圆角底带；中央内容底色由工作区卡片统一提供，避免方形子控件盖住外圆角。 EN: Paint the rounded top band of the tab bar; the central content colour comes from the workspace card so square children never cover outer corners."
        pal = self.palette
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.Antialiasing, True)
            w, h = float(self.width()), float(self.height())
            r = float(TAB_RADIUS)
            path = QPainterPath()
            path.moveTo(0, h)
            path.lineTo(0, r)
            path.quadTo(0, 0, r, 0)
            path.lineTo(w - r, 0)
            path.quadTo(w, 0, w, r)
            path.lineTo(w, h)
            path.closeSubpath()
            p.fillPath(path, QColor(pal["stripBg"]))
            if self.high_contrast:
                p.setPen(QPen(QColor(pal["border"]), 1))
                p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        finally:
            p.end()

    def set_theme(self, colors, kind: str = "") -> None:
        "ZH: 从 UI 主题语义色派生页签配色（旧主题自动回退），不改测量色标。 EN: Derive tab colours from UI theme semantics (older themes fall back) without touching measurement colormaps."
        self.palette = tab_palette(colors or {}, kind or "")
        self.high_contrast = str(kind or "").startswith("hc")
        self.palette_version += 1
        self.strip.setStyleSheet("background:transparent;")
        self.strip._metrics_key = None
        self.strip.update_metrics()
        self._refresh_tool_icons()
        self.strip.update()
        self.retranslate()

    def _refresh_tool_icons(self) -> None:
        # ZH: 每个工具按钮的图标跟随主题并保持 16 逻辑像素。
        # EN: Each tool button icon follows the theme at 16 logical pixels.
        for b in (self.scroll_left, self.scroll_right, self.overflow_btn):
            name = b.property("icon_name") or "more"
            b.setIcon(theme_icon(name, self.palette.get("weak", "#888888"), 16))
            b.setIconSize(QSize(16, 16))

    def retranslate(self) -> None:
        "ZH: 语言切换后刷新提示、无障碍名称与菜单（下次打开时按新语言重建）。 EN: Refresh tooltips, accessible names and menus (rebuilt in the new language on next open) after a language switch."
        for b in (self.scroll_left, self.scroll_right, self.overflow_btn):
            key = b.property("tip_key")
            text = _tr(key) if key else ""
            b.setToolTip(text)
            b.setAccessibleName(text)
        self.strip.setAccessibleName(_tr("ui.workspace.tabs_label"))
        self.strip.update_metrics()
        self._update_a11y()
        self._last_menu = None
        self._refresh_tool_icons()

    def _update_a11y(self) -> None:
        # ZH: 将完整标题列表和当前目标写入无障碍描述，避免省略文本丢失信息。
        # EN: Put the full title list and current target into the accessible description so elided text loses no information.
        model = self.model
        titles = [str(self.title_for(v)) for v in model.open_ids]
        active = str(self.title_for(model.active)) if model.active else _tr("ui.workspace.none_active")
        self.strip.setAccessibleDescription(_tr("ui.workspace.a11y", _0=_tr("ui.workspace.tabs_label"),
                                                _1=" | ".join(titles) or _tr("ui.workspace.no_tabs"), _2=active))
        self.strip.setToolTip(active)

    def refresh(self) -> None:
        "ZH: 模型变化后重绘页签并更新滚动按钮与无障碍描述。 EN: Repaint tabs and refresh scroll buttons/a11y after model changes."
        self.strip._metrics_key = None
        self.strip._ensure_layout()
        active = self.model.active
        if active:
            self.strip.ensure_visible(active)
        self.strip._clamp_offset()
        self.update_scroll_buttons()
        self._update_a11y()
        self.strip.update()

    def activate(self, vid: str) -> bool:
        "ZH: 导航入口调用：打开或聚焦页签并滚入可视区。 EN: Called by the navigation entry: open or focus a tab and scroll it into view."
        ok = self.model.activate(vid)
        if ok:
            self.refresh()
        return ok

    def restore_last_closed(self) -> str | None:
        "ZH: 恢复最近关闭项并请求统一导航入口激活；无历史返回 None。 EN: Restore the most recently closed view and request activation via the unified navigation entry; None without history."
        vid = self.model.restore_closed()
        if vid:
            self.refresh()
            self.viewRequested.emit(vid)
        return vid

    def request_close(self, vid: str) -> bool:
        "ZH: 通过模型关闭普通页并通知主窗口收尾；固定页或未打开页返回 False。 EN: Close an ordinary view through the model and notify the window; pinned or closed views return False."
        if self.model.close(vid):
            self.after_model_change()
            return True
        return False

    def after_model_change(self) -> None:
        "ZH: 关闭/重排/固定后的统一收尾：刷新页签并通知主窗口同步当前内容。 EN: Common tail for close/reorder/pin: refresh tabs and ask the window to sync current content."
        self.refresh()
        self.stateChanged.emit()

    def update_scroll_buttons(self) -> None:
        "ZH: 内容超出时显示左右滚动按钮并按偏移禁用方向。 EN: Show scroll buttons when content overflows and disable directions by offset."
        self.strip._ensure_layout()
        over = self.strip.content_width() > self.strip.width() + 1
        self.scroll_left.setVisible(bool(over))
        self.scroll_right.setVisible(bool(over))
        self.scroll_left.setEnabled(bool(over) and self.strip.scroll_offset > 0.5)
        self.scroll_right.setEnabled(bool(over) and self.strip.scroll_offset < self.strip._max_offset() - 0.5)

    def build_views_menu(self) -> QMenu:
        "ZH: 右端菜单列出全部打开项（含固定标记与当前标记）及尚未打开的全部视图。 EN: Right-end menu listing every open view (with pinned/active marks) plus every closed view."
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        model = self.model
        open_ids = model.open_ids
        if open_ids:
            for vid in open_ids:
                title = str(self.title_for(vid))
                label = title
                if vid in model.pinned:
                    label = _tr("ui.workspace.pinned_prefix") + " · " + title
                act = menu.addAction(theme_icon(view_icon(vid), self.palette.get("text", "#222222"), 16), label)
                act.setCheckable(True)
                act.setChecked(vid == model.active)
                act.setToolTip(title)
                act.setData(vid)
                act.triggered.connect(lambda checked=False, v=vid: self.viewRequested.emit(v))
        else:
            info = menu.addAction(_tr("ui.workspace.no_tabs"))
            info.setEnabled(False)
        menu.addSeparator()
        sub = menu.addMenu(_tr("ui.workspace.open_other"))
        closed = [v for v in model.view_ids if v not in open_ids]
        for vid in closed:
            title = str(self.title_for(vid))
            act = sub.addAction(theme_icon(view_icon(vid), self.palette.get("weak", "#888888"), 16), title)
            act.setData(vid)
            act.triggered.connect(lambda checked=False, v=vid: self.viewRequested.emit(v))
        if not closed:
            none = sub.addAction(_tr("ui.workspace.all_open"))
            none.setEnabled(False)
        if model.closed:
            menu.addSeparator()
            restore = menu.addAction(_tr("ui.workspace.restore_closed"))
            restore.triggered.connect(self._restore_from_menu)
        return menu

    def _restore_from_menu(self) -> None:
        # ZH: 菜单恢复关闭项同样经统一导航入口激活。
        # EN: Restoring from the menu also activates through the unified navigation entry.
        self.restore_last_closed()

    def _show_views_menu(self) -> None:
        # ZH: 弹出右端菜单并保留引用避免测试/对象生命周期误删。
        # EN: Pop up the right-end menu and keep a reference so tests and object lifetimes behave predictably.
        menu = self.build_views_menu()
        self._last_menu = menu
        menu.exec(self.overflow_btn.mapToGlobal(QPoint(0, self.overflow_btn.height())))
        menu.deleteLater()

    def build_tab_menu(self, vid: str) -> QMenu:
        "ZH: 右键菜单作用于所点页签：关闭当前目标页、关闭其他/右侧（跳过固定项）、固定与取消固定、恢复关闭项。 EN: Tab context menu acting on the clicked tab: close target, close others/right (skipping pinned), pin/unpin and reopen closed."
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        model = self.model
        ids = model.open_ids
        is_pinned = vid in model.pinned
        idx = model.index_of(vid)
        close = menu.addAction(_tr("ui.workspace.close_current"))
        close.setEnabled(vid in ids and not is_pinned)
        if is_pinned:
            close.setToolTip(_tr("ui.workspace.close_pinned_hint"))
        close.setData("close")
        close.triggered.connect(lambda: self._context_close(vid))
        others = menu.addAction(_tr("ui.workspace.close_others"))
        others.setEnabled(any(v != vid and v not in model.pinned for v in ids))
        others.setData("close_others")
        others.triggered.connect(lambda: self._context_close_others(vid))
        right = menu.addAction(_tr("ui.workspace.close_right"))
        right.setEnabled(idx >= 0 and any(v not in model.pinned for v in ids[idx + 1:]))
        right.setData("close_right")
        right.triggered.connect(lambda: self._context_close_right(vid))
        menu.addSeparator()
        pin = menu.addAction(_tr("ui.workspace.unpin") if is_pinned else _tr("ui.workspace.pin"))
        pin.setEnabled(vid in ids)
        pin.setData("pin")
        pin.triggered.connect(lambda: self._context_pin(vid))
        if model.closed:
            menu.addSeparator()
            restore = menu.addAction(_tr("ui.workspace.restore_closed"))
            restore.setData("restore")
            restore.triggered.connect(self._restore_from_menu)
        return menu

    def _context_close(self, vid: str) -> None:
        # ZH: 页签右键“关闭当前目标页”只移除所点页入口。
        # EN: Context "close current target" only removes the clicked view entry.
        if self.model.close(vid):
            self.after_model_change()

    def _context_close_others(self, vid: str) -> None:
        # ZH: 关闭其他时保留固定项与目标页。
        # EN: Close others keeps pinned views and the clicked target.
        if self.model.close_others(vid):
            self.after_model_change()

    def _context_close_right(self, vid: str) -> None:
        # ZH: 关闭右侧时跳过固定项。
        # EN: Close right skips pinned views.
        if self.model.close_right(vid):
            self.after_model_change()

    def _context_pin(self, vid: str) -> None:
        # ZH: 切换固定状态后页签重新排到固定组/普通组左侧。
        # EN: Toggle pin state and regroup the tab into pinned/ordinary cluster.
        changed = self.model.unpin(vid) if vid in self.model.pinned else self.model.pin(vid)
        if changed:
            self.after_model_change()

    def _context_menu_for(self, vid: str, global_pos: QPoint) -> None:
        # ZH: 构造并弹出所点页签的右键菜单（测试可替换本方法避免模态等待）。
        # EN: Build and pop up the clicked tab menu (tests may replace this method to avoid modal waits).
        menu = self.build_tab_menu(vid)
        menu.setProperty("target_view", vid)
        self._last_menu = menu
        menu.exec(global_pos)
        menu.deleteLater()

    def open_keyboard_menu(self) -> None:
        "ZH: 页签栏键盘菜单键在活动页签下方打开同一右键菜单。 EN: The tab strip keyboard menu key opens the same tab menu under the active tab."
        model = self.model
        vid = model.active or (model.open_ids[0] if model.open_ids else None)
        if not vid:
            return
        idx = model.index_of(vid)
        r = self.strip.visual_rect(idx)
        self._context_menu_for(vid, self.strip.mapToGlobal(r.center() if not r.isNull() else QPoint(8, self.strip.height())))

    def event(self, e):
        "ZH: 窗口激活状态变化时重绘失焦/聚焦配色。 EN: Repaint inactive/active window colours when activation changes."
        res = super().event(e)
        if e.type() in (e.Type.WindowActivate, e.Type.WindowDeactivate, e.Type.ActivationChange):
            self.strip.update()
        return res
