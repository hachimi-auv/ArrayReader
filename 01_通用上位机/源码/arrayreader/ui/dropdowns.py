"""ZH: 下拉与菜单的统一测量/布局辅助：为 QComboBox、QToolButton/QPushButton 与 QMenu 计算文本、图标、
箭头、勾选槽、快捷键与子菜单箭头的独立留位，计算可用屏幕内的展开宽度，并提供刷新与诊断报告。

EN: Unified measurement/layout helpers for dropdowns and menus: compute independent slots for text,
icons, arrows, check marks, shortcuts and submenu arrows on QComboBox, QToolButton/QPushButton and QMenu,
compute expanded widths bounded by the available screen, and provide refresh plus diagnostics reports.

ZH: 所有数字都来自 BASE_LAYOUT 的原始基准值并经 font_scale.scaled_px 重新计算；辅助函数绝不向控件
文字追加空格、不调用 setItemText/setCurrentText/action.setText 截断存储值，只调整留位、宽度与提示。
EN: Every number is derived from the BASE_LAYOUT original bases via font_scale.scaled_px; helpers never
append spaces to widget text, never call setItemText/setCurrentText/action.setText to truncate stored
values, and only adjust reserved space, widths and tooltips.
"""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QFontMetrics, QGuiApplication, QIcon
from PySide6.QtWidgets import (QComboBox, QMenu, QPushButton, QStyle, QStyleOptionComboBox,
                               QToolButton, QWidget)

from . import font_scale as _fs

PROPERTY_HAS_MENU = "hasMenu"
PROPERTY_POPUP_WIDTH = "arDropdownPopupWidth"
PROPERTY_BASE_MIN_WIDTH = "arDropdownBaseMinWidth"
PROPERTY_MANAGED_MIN_WIDTH = "arDropdownManagedMin"
PROPERTY_MENU_MAX_WIDTH = "arMenuMaxWidth"
PROPERTY_FIT = "arDropdownFit"

# ZH: 100% 时的原始设计基准（逻辑像素）；主题 QSS 与测量共用同一组基准，避免两边各写一套数字。
# EN: Original design bases at 100% (logical px); theme QSS and measurement share these bases so no second set of numbers drifts.
BASE_LAYOUT = {
    # QComboBox: right drop-down zone, arrow glyph, gap, paddings and expanded list rows
    "combo_arrow_zone": 24,
    "combo_arrow_icon": 12,
    "combo_arrow_gap": 6,
    "combo_pad_left": 8,
    "combo_pad_y": 2,
    "combo_icon": 16,
    "combo_icon_gap": 6,
    "combo_popup_pad": 2,
    "combo_item_pad_v": 4,
    "combo_item_pad_h": 8,
    "combo_item_min_height": 24,
    # QMenu: outer padding, item padding, leading check/icon slot, right shortcut space and arrow zone
    "menu_pad": 4,
    "menu_item_pad_v": 5,
    "menu_item_gap_left": 6,
    "menu_check_slot": 18,
    "menu_icon": 16,
    "menu_arrow_icon": 10,
    "menu_arrow_margin": 4,
    "menu_shortcut_gap": 6,
    "menu_separator_h": 1,
    "menu_separator_v_margin": 4,
    "menu_separator_h_margin": 6,
    # QToolButton/QPushButton: menu-indicator glyph, right offset and gap after the content box
    "button_arrow_icon": 12,
    "button_arrow_right": 4,
    "button_arrow_gap": 6,
    "button_icon_gap": 4,
    "button_pad_x": 8,
    # Screen/viewport margin used when clamping expanded popups and menus
    "screen_margin": 8,
}

# ZH: 无边框/透明按钮的 objectName；仅用于诊断时把 indicator 位置算准（QSS 边框为 0）。
# EN: Borderless/transparent button object names; used only to compute indicator geometry accurately in diagnostics (QSS border is 0).
_BORDERLESS_BUTTONS = {
    "logoButton", "railButton", "sideRestore", "workspaceTool", "detailsToggle",
    "linkIcon", "demoMenu", "welcomeAction", "link",
}

MIN_TEXT_ARROW_GAP = 6


def _resolve_percent(widget, percent) -> int:
    """ZH: 显式比例优先；否则读控件记录的 fontScalePercent（未记录回退 100%）。
    EN: Explicit percent wins; otherwise read the widget's recorded fontScalePercent (fallback 100%)."""
    if percent is not None:
        return _fs.normalize_percent(percent)
    return _fs.widget_percent(widget, _fs.DEFAULT_FONT_SCALE)


def layout_metrics(percent=_fs.DEFAULT_FONT_SCALE) -> dict:
    """ZH: 返回 100% 原始基准按比例缩放后的全部布局尺寸（包含派生值）。
    EN: Return every layout dimension scaled from its 100% original base (including derived values)."""
    pct = _fs.normalize_percent(percent)
    m = {key: _fs.scaled_px(value, pct) for key, value in BASE_LAYOUT.items()}
    # ZH: 文字与箭头的间隔不得随缩小跌破 6 逻辑像素；放大时继续按比例增大。
    # EN: Text/arrow gaps never shrink below 6 logical pixels at reduced scales; they keep growing when enlarged.
    m["combo_arrow_gap"] = max(MIN_TEXT_ARROW_GAP, m["combo_arrow_gap"])
    m["menu_shortcut_gap"] = max(MIN_TEXT_ARROW_GAP, m["menu_shortcut_gap"])
    m["button_arrow_gap"] = max(MIN_TEXT_ARROW_GAP, m["button_arrow_gap"])
    m["combo_pad_right"] = m["combo_arrow_gap"]
    # ZH: 1px 边框 ×2 + 左内边距 + 文本与箭头间隔 + 箭头独立区 = 组合框文字区之外的总占位。
    # EN: 2px borders + left padding + text/arrow gap + independent arrow zone = chrome outside the combo text area.
    m["combo_chrome"] = 2 + m["combo_pad_left"] + m["combo_arrow_gap"] + m["combo_arrow_zone"]
    m["combo_popup_chrome"] = 2 + 2 * m["combo_popup_pad"] + 2 * m["combo_item_pad_h"]
    m["menu_arrow_zone"] = m["menu_arrow_icon"] + m["menu_arrow_margin"]
    m["menu_item_pad_right"] = m["menu_arrow_zone"] + m["menu_shortcut_gap"]
    m["button_arrow_zone"] = m["button_arrow_icon"] + m["button_arrow_right"]
    m["button_pad_right_menu"] = m["button_arrow_zone"] + m["button_arrow_gap"]
    m["min_text_arrow_gap"] = MIN_TEXT_ARROW_GAP
    return m


def _rect_tuple(rect) -> tuple:
    try:
        return (int(rect.x()), int(rect.y()), int(rect.width()), int(rect.height()))
    except Exception:
        return (0, 0, 0, 0)


def _as_rect(value) -> QRect:
    if isinstance(value, QRect):
        return QRect(value)
    if isinstance(value, (tuple, list)) and len(value) == 4:
        return QRect(int(value[0]), int(value[1]), int(value[2]), int(value[3]))
    return QRect()


def available_screen_rect(widget=None, margin=None) -> QRect:
    """ZH: 取控件所在屏幕的可用区域（扣除任务栏与安全边距）；隐藏控件/无屏幕时回退主屏或 800×600。
    EN: Available geometry of the widget's screen (minus taskbar and safety margin); hidden widgets/no screens fall back to primary or 800x600."""
    screen = None
    try:
        if widget is not None:
            screen = widget.screen()
        if screen is None:
            pos = QPoint(0, 0)
            if widget is not None:
                try:
                    pos = widget.mapToGlobal(widget.rect().center())
                except Exception:
                    pos = QPoint(0, 0)
            screen = QGuiApplication.screenAt(pos)
        if screen is None:
            screen = QGuiApplication.primaryScreen()
    except Exception:
        screen = None
    base = QRect(screen.availableGeometry()) if screen is not None else QRect(0, 0, 800, 600)
    try:
        gap = int(BASE_LAYOUT["screen_margin"] if margin is None else margin)
    except Exception:
        gap = 8
    gap = max(0, gap)
    gap = min(gap, max(0, base.width() // 2 - 1), max(0, base.height() // 2 - 1))
    rect = base.adjusted(gap, gap, -gap, -gap)
    if rect.width() < 80 or rect.height() < 60:
        rect = base
    return rect


def _iter_widgets(root, cls):
    """ZH: 收集 root 自身及其后代中属于 cls 的控件（去重，保持树顺序）。 EN: Collect root itself and descendants of cls (deduplicated, tree order)."""
    if root is None:
        return []
    out = []
    seen = set()
    try:
        if isinstance(root, cls):
            out.append(root)
            seen.add(id(root))
        for w in root.findChildren(cls):
            if id(w) not in seen:
                out.append(w)
                seen.add(id(w))
    except Exception:
        pass
    return out


def _mnemonic_text(text) -> str:
    """ZH: 去掉菜单 & 助记符后测量可见文字（&& 表示字面 &）；不修改原文本。
    EN: Strip menu & mnemonics before measuring visible text (&& is a literal &); the original text is never modified."""
    raw = str(text or "")
    return raw.replace("&&", "\x00").replace("&", "").replace("\x00", "&")


def _icon_size_for(widget, fallback: int) -> int:
    try:
        size = widget.iconSize()
        if size.isValid() and size.width() > 0:
            return int(size.width())
    except Exception:
        pass
    return int(fallback)


def _enum_int(value, default: int = 0) -> int:
    """ZH: 兼容 PySide6 枚举与普通 int（6.12 起枚举不再支持直接 int()）。 EN: Accept both PySide6 enums and plain ints (enums are not int()-convertible since 6.12)."""
    try:
        return int(value)
    except Exception:
        try:
            return int(value.value)
        except Exception:
            return int(default)


# ---------------------------------------------------------------------------
# QComboBox | ZH: 组合框测量与布局
# ---------------------------------------------------------------------------
def _combo_rects(combo: QComboBox, m: dict) -> tuple:
    """ZH: 优先用当前 style 的 subControlRect 取真实编辑区/箭头区；QSS 未生效或无效时按基准布局回退。
    EN: Prefer the current style's subControlRect for real edit/arrow regions; fall back to base layout when QSS is not active or invalid."""
    width, height = int(combo.width()), int(combo.height())
    arrow = QRect()
    edit = QRect()
    try:
        opt = QStyleOptionComboBox()
        opt.initFrom(combo)
        opt.editable = combo.isEditable()
        opt.currentText = combo.currentText()
        idx = combo.currentIndex()
        opt.icon = combo.itemIcon(idx) if idx >= 0 else QIcon()
        style = combo.style()
        arrow = style.subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxArrow, combo)
        edit = style.subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, combo)
    except Exception:
        arrow, edit = QRect(), QRect()
    if not arrow.isValid() or arrow.width() <= 0:
        arrow = QRect(width - 1 - m["combo_arrow_zone"], 1, m["combo_arrow_zone"], max(0, height - 2))
    if not edit.isValid() or edit.width() <= 0:
        edit = QRect(1 + m["combo_pad_left"], 1 + m["combo_pad_y"],
                     max(0, width - m["combo_chrome"]), max(0, height - 2 - 2 * m["combo_pad_y"]))
    return arrow, edit


def measure_combo(combo: QComboBox, percent=None, available=None) -> dict:
    """ZH: 测量组合框当前项与最长项文字/图标宽度、箭头独立区、正文与箭头间距及可用屏内展开宽度；只读不改模型。
    EN: Measure current and longest item text/icon widths, the independent arrow zone, text/arrow gap and expanded width within the available screen; read-only, never mutates the model."""
    pct = _resolve_percent(combo, percent)
    m = layout_metrics(pct)
    avail = _as_rect(available) if available is not None else available_screen_rect(combo)
    font = combo.font()
    fm = QFontMetrics(font)
    icon_size = _icon_size_for(combo, m["combo_icon"])
    count = combo.count()
    current = combo.currentIndex()
    items = []
    max_popup_item = 0
    longest_required = 0
    for i in range(count):
        text = combo.itemText(i)
        text_w = int(fm.horizontalAdvance(text))
        has_icon = not combo.itemIcon(i).isNull()
        icon_w = icon_size if has_icon else 0
        gap = m["combo_icon_gap"] if has_icon and text else 0
        content_w = text_w + icon_w + gap
        required = content_w + m["combo_chrome"]
        popup_required = content_w + m["combo_popup_chrome"]
        max_popup_item = max(max_popup_item, popup_required)
        longest_required = max(longest_required, required)
        items.append({"index": i, "text": text, "text_width": text_w, "icon_width": icon_w,
                      "icon_gap": gap, "required_width": required, "popup_required_width": popup_required,
                      "has_data": combo.itemData(i) is not None, "selected": i == current})
    cur_text = combo.currentText() if current >= 0 else ""
    cur_text_w = int(fm.horizontalAdvance(cur_text))
    cur_icon_w = icon_size if current >= 0 and not combo.itemIcon(current).isNull() else 0
    cur_gap = m["combo_icon_gap"] if cur_icon_w and cur_text else 0
    cur_content_w = cur_text_w + cur_icon_w + cur_gap
    current_required = cur_content_w + m["combo_chrome"]
    longest_required = max(longest_required, current_required)
    if count == 0:
        max_popup_item = cur_content_w + m["combo_popup_chrome"]
    arrow, edit = _combo_rects(combo, m)
    actual_w = int(combo.width())
    popup_desired = max(actual_w, max_popup_item, current_required + max(0, m["combo_popup_chrome"] - m["combo_chrome"]))
    limit = max(1, int(avail.width()))
    popup_width = max(1, min(int(popup_desired), limit))
    clipped_items = [it["index"] for it in items if it["popup_required_width"] > popup_width]
    if current >= 0 and cur_content_w + m["combo_popup_chrome"] > popup_width and current not in clipped_items:
        clipped_items.append(current)
    gap = int(arrow.x()) - (int(edit.x()) + int(edit.width()))
    overlap = (int(edit.x()) + int(edit.width())) > int(arrow.x())
    gap_ok = gap >= MIN_TEXT_ARROW_GAP
    current_clipped = cur_content_w > int(edit.width()) + 1
    longest_clipped = longest_required > actual_w + 1
    return {
        "kind": "combo",
        "object_name": combo.objectName(),
        "percent": pct,
        "size": [actual_w, int(combo.height())],
        "size_hint": [int(combo.sizeHint().width()), int(combo.sizeHint().height())],
        "current_index": current,
        "current_text": cur_text,
        "font_px": int(font.pixelSize()) if font.pixelSize() > 0 else None,
        "items": items,
        "current_required_width": current_required,
        "longest_required_width": longest_required,
        "required_width": current_required,
        "arrow_rect": _rect_tuple(arrow),
        "text_rect": _rect_tuple(edit),
        "arrow_zone_width": int(arrow.width()),
        "arrow_zone_expected": m["combo_arrow_zone"],
        "text_arrow_gap": gap,
        "gap_ok": gap_ok,
        "text_arrow_overlap": overlap,
        "current_clipped": current_clipped,
        "longest_clipped": longest_clipped,
        "fits_current": actual_w + 1 >= current_required,
        "fits_longest": actual_w + 1 >= longest_required,
        "popup_desired_width": int(popup_desired),
        "popup_width": int(popup_width),
        "available_width": int(avail.width()),
        "available_rect": _rect_tuple(avail),
        "popup_fits": not clipped_items,
        "clipped_items": clipped_items,
        "editable": bool(combo.isEditable()),
        "enabled": bool(combo.isEnabled()),
        "view_min_width": int(combo.view().minimumWidth()) if combo.view() is not None else 0,
    }


def _install_combo_hook(combo: QComboBox, percent, fit):
    hook = getattr(combo, "_ar_dropdown_hook", None)
    if hook is not None:
        try:
            hook.percent = _fs.normalize_percent(percent)
            hook.fit = fit
            hook.watch_view()
            return hook
        except Exception:
            pass
    try:
        hook = _ComboPopupHook(combo, percent, fit)
        combo._ar_dropdown_hook = hook
        return hook
    except Exception:
        return None


def apply_combo_layout(combo: QComboBox, percent=None, *, fit=None, available=None) -> dict:
    """ZH: 应用组合框布局：设置可用屏内展开宽度、可选最小宽度与缩放标记；fit 为 'current'/'longest'/None。
    EN: Apply combo layout: set expanded width within screen, optional minimum width and scale tag; fit is 'current'/'longest'/None."""
    pct = _resolve_percent(combo, percent)
    _fs.set_widget_percent(combo, pct)
    if fit is True:
        fit = "current"
    elif fit is False:
        fit = None
    if fit not in ("current", "longest"):
        fit = None
    avail = _as_rect(available) if available is not None else available_screen_rect(combo)
    measured = measure_combo(combo, pct, avail)
    # ZH: 记住调用前的原始最小宽度，之后缩放只从该基准与当前文字重新计算，避免 150% 的最小宽度残留到 90%。
    # EN: Remember the original minimum width once; later scales recompute from that base and current text so a 150% minimum never leaks into 90%.
    base_min = combo.property(PROPERTY_BASE_MIN_WIDTH)
    if base_min is None:
        base_min = int(combo.minimumWidth())
        combo.setProperty(PROPERTY_BASE_MIN_WIDTH, int(base_min))
    else:
        try:
            base_min = int(base_min)
        except Exception:
            base_min = 0
    managed = bool(combo.property(PROPERTY_MANAGED_MIN_WIDTH))
    if fit in ("current", "longest"):
        target = measured["current_required_width"] if fit == "current" else measured["longest_required_width"]
        target = max(base_min, min(int(target), int(avail.width())))
        combo.setMinimumWidth(target)
        combo.setProperty(PROPERTY_MANAGED_MIN_WIDTH, True)
        measured["applied_min_width"] = int(target)
    else:
        if managed:
            combo.setMinimumWidth(base_min)
        combo.setProperty(PROPERTY_MANAGED_MIN_WIDTH, False)
        measured["applied_min_width"] = int(combo.minimumWidth())
    view = combo.view()
    if view is not None:
        view.setMinimumWidth(int(measured["popup_width"]))
        view.setProperty(PROPERTY_POPUP_WIDTH, int(measured["popup_width"]))
    combo.setProperty(PROPERTY_POPUP_WIDTH, int(measured["popup_width"]))
    combo.setProperty(PROPERTY_FIT, fit or "")
    _install_combo_hook(combo, pct, fit)
    measured["view_min_width"] = int(view.minimumWidth()) if view is not None else 0
    measured["fit"] = fit or ""
    return measured


class _ComboPopupHook(QObject):
    """ZH: 组合框事件钩子：字体/语言/显示变化时重算布局，弹出容器超出可用屏时夹回屏内；不修改模型。
    EN: Combo event hook: recompute layout on font/language/show changes and clamp the popup container into the available screen; never mutates the model."""

    def __init__(self, combo, percent, fit):
        super().__init__(combo)
        self.combo = combo
        self.percent = _fs.normalize_percent(percent)
        self.fit = fit
        self._observed = None
        self._busy = False
        try:
            combo.installEventFilter(self)
        except Exception:
            pass
        self.watch_view()

    def watch_view(self):
        try:
            view = self.combo.view()
            win = view.window() if view is not None else None
            if win is not None and win is not self._observed and win is not self.combo:
                win.installEventFilter(self)
                self._observed = win
        except Exception:
            pass

    def _clamp_popup(self):
        win = self._observed
        if win is None or self._busy:
            return
        try:
            avail = available_screen_rect(self.combo)
            target = int(self.combo.property(PROPERTY_POPUP_WIDTH) or 0)
            width = int(win.width())
            if target <= 0:
                target = min(width, int(avail.width()))
            target = max(1, min(target, int(avail.width())))
            if width > target or width > int(avail.width()):
                self._busy = True
                try:
                    win.resize(target, int(win.height()))
                    x = int(win.x())
                    if x + target - 1 > avail.right():
                        x = int(avail.right()) - target + 1
                    if x < avail.left():
                        x = int(avail.left())
                    if x != win.x():
                        win.move(x, int(win.y()))
                finally:
                    self._busy = False
        except Exception:
            pass

    def eventFilter(self, obj, event):
        if self._busy:
            return False
        try:
            etype = event.type()
            if obj is self.combo and etype in (QEvent.FontChange, QEvent.LanguageChange, QEvent.Show, QEvent.StyleChange):
                self._busy = True
                self.watch_view()
                try:
                    apply_combo_layout(self.combo, self.percent, fit=self.fit)
                finally:
                    self._busy = False
            elif obj is self._observed and etype in (QEvent.Show, QEvent.Resize):
                self._clamp_popup()
            elif obj is self.combo and etype == QEvent.Destroy:
                self._observed = None
        except Exception:
            pass
        return False


# ---------------------------------------------------------------------------
# QToolButton / QPushButton | ZH: 按钮菜单指示留位
# ---------------------------------------------------------------------------
def _button_style_parts(button, m: dict) -> dict:
    """ZH: 解析按钮的文字/图标是否可见、左右内边距与边框；仅用于测量，不改变控件样式。
    EN: Resolve whether text/icon are visible plus left/right padding and border; measurement only, never restyles the widget."""
    is_tool = isinstance(button, QToolButton)
    has_menu = button.menu() is not None
    has_icon = not button.icon().isNull()
    text = button.text()
    if is_tool:
        st = button.toolButtonStyle()
        if has_icon:
            icon_visible = st != Qt.ToolButtonTextOnly
            text_visible = bool(text) and st in (Qt.ToolButtonTextBesideIcon, Qt.ToolButtonTextUnderIcon)
        else:
            icon_visible = False
            text_visible = bool(text)
        try:
            prop = bool(button.property(PROPERTY_HAS_MENU))
            mode = _enum_int(button.popupMode(), 0)
        except Exception:
            prop, mode = False, 0
        menu_padding_active = prop or mode in (1, 2)
    else:
        icon_visible = has_icon
        text_visible = bool(text)
        prop = bool(button.property(PROPERTY_HAS_MENU))
        menu_padding_active = prop
    border = 0 if button.objectName() in _BORDERLESS_BUTTONS else 1
    pad_left = m["button_pad_x"]
    pad_right = m["button_pad_right_menu"] if (has_menu and menu_padding_active) else m["button_pad_x"]
    return {
        "is_tool": is_tool, "has_menu": has_menu, "menu_padding_active": bool(menu_padding_active),
        "has_icon": has_icon, "icon_visible": bool(icon_visible), "text_visible": bool(text_visible),
        "text": _mnemonic_text(text), "border": border, "pad_left": pad_left, "pad_right": pad_right,
    }


def measure_button(button, percent=None) -> dict:
    """ZH: 测量按钮文字/图标占用与右侧菜单指示独立区，判断文字是否可能压到箭头；只读。
    EN: Measure button text/icon usage and the independent right menu-indicator zone to detect potential text/arrow overlap; read-only."""
    pct = _resolve_percent(button, percent)
    m = layout_metrics(pct)
    info = _button_style_parts(button, m)
    fm = QFontMetrics(button.font())
    text_w = int(fm.horizontalAdvance(info["text"])) if info["text_visible"] else 0
    icon_w = _icon_size_for(button, m["menu_icon"]) if info["icon_visible"] else 0
    gap = m["button_icon_gap"] if icon_w and text_w else 0
    content_w = icon_w + gap + text_w
    required = info["border"] * 2 + info["pad_left"] + content_w + info["pad_right"]
    actual_w = int(button.width())
    hint_w = int(button.sizeHint().width())
    effective_w = actual_w if button.isVisible() and actual_w > 0 else hint_w
    height = int(button.height()) if button.height() > 0 else int(button.sizeHint().height())
    arrow_icon = m["button_arrow_icon"]
    arrow_right = m["button_arrow_right"]
    indicator_x = effective_w - info["border"] - arrow_right - arrow_icon
    indicator_y = (height - arrow_icon) // 2
    content_right = effective_w - info["border"] - info["pad_right"]
    indicator_rect = QRect(indicator_x, indicator_y, arrow_icon, arrow_icon)
    gap_px = indicator_x - content_right
    overlap = indicator_x < content_right
    gap_ok = gap_px >= MIN_TEXT_ARROW_GAP
    return {
        "kind": "button",
        "object_name": button.objectName(),
        "class": type(button).__name__,
        "percent": pct,
        "text": info["text"],
        "has_menu": info["has_menu"],
        "menu_padding_active": info["menu_padding_active"],
        "font_px": int(button.font().pixelSize()) if button.font().pixelSize() > 0 else None,
        "text_width": text_w,
        "icon_width": icon_w,
        "content_width": content_w,
        "pad_left": info["pad_left"],
        "pad_right": info["pad_right"],
        "border": info["border"],
        "required_width": required,
        "actual_width": actual_w,
        "effective_width": effective_w,
        "size_hint": [hint_w, int(button.sizeHint().height())],
        "indicator_rect": _rect_tuple(indicator_rect),
        "content_right": content_right,
        "indicator_gap": gap_px,
        "gap_ok": gap_ok,
        "overlap": overlap,
        "fits": effective_w + 1 >= required,
        "popup_mode": _enum_int(button.popupMode(), 0) if isinstance(button, QToolButton) else None,
    }


def apply_button_layout(button, percent=None) -> dict:
    """ZH: 为带菜单的按钮标记 hasMenu 属性并刷新样式，使 QSS 为 menu-indicator 留出独立右侧区域；不改文字。
    EN: Tag menu-bearing buttons with hasMenu and repolish so QSS reserves an independent right zone for menu-indicator; text is untouched."""
    pct = _resolve_percent(button, percent)
    _fs.set_widget_percent(button, pct)
    desired = button.menu() is not None
    try:
        current = button.property(PROPERTY_HAS_MENU)
        if bool(current) != desired or current is None:
            button.setProperty(PROPERTY_HAS_MENU, bool(desired))
            try:
                button.style().unpolish(button)
                button.style().polish(button)
                button.update()
            except Exception:
                pass
    except Exception:
        pass
    return measure_button(button, pct)


# ---------------------------------------------------------------------------
# QMenu | ZH: 菜单项与子菜单留位
# ---------------------------------------------------------------------------
def _measure_menu_item(menu: QMenu, action, item_rect: QRect | None, m: dict, fm: QFontMetrics, icon_size: int,
                       actual_menu_width: int = 0, max_text_width: int = 0, max_shortcut_width: int = 0) -> dict:
    """ZH: 计算单个菜单项的勾选/图标槽、文本区、快捷键区与子菜单箭头区，并判断相交风险。
    EN: Compute one menu item's check/icon slot, text area, shortcut area and submenu arrow area, and flag intersection risks."""
    text = action.text()
    visible_text = _mnemonic_text(text)
    text_w = int(fm.horizontalAdvance(visible_text))
    shortcut = action.shortcut().toString() if not action.isSeparator() else ""
    shortcut_w = int(fm.horizontalAdvance(shortcut)) if shortcut else 0
    has_submenu = action.menu() is not None
    has_icon = not action.icon().isNull()
    checkable = bool(action.isCheckable())
    leading_slot = m["menu_check_slot"]
    icon_w = icon_size if has_icon else 0
    icon_fits = icon_w <= leading_slot
    effective_leading = max(leading_slot, icon_w)
    gap_left = m["menu_item_gap_left"]
    pad_right = m["menu_item_pad_right"]
    arrow_icon = m["menu_arrow_icon"]
    arrow_margin = m["menu_arrow_margin"]
    arrow_zone = m["menu_arrow_zone"]
    shortcut_gap = m["menu_shortcut_gap"]
    item_h = int(fm.height()) + 2 * m["menu_item_pad_v"]
    # ZH: Qt 菜单按列排版：快捷键左对齐在“最长文本 + 间隔”之后的公共列，子菜单箭头仍右对齐；不能按单项右对齐计算快捷键位置。
    # EN: Qt lays menus out in columns: shortcuts are left-aligned in a shared column after max text + gap, while submenu arrows stay right-aligned; shortcut placement must not be computed per item from the right edge.
    column_text = max(max_text_width, text_w)
    has_shortcut_column = max_shortcut_width > 0
    required_item_w = effective_leading + gap_left + column_text + pad_right
    if has_shortcut_column:
        required_item_w += shortcut_gap + max_shortcut_width
    required_menu_w = required_item_w + 2 * (1 + m["menu_pad"])
    estimated = item_rect is None or not item_rect.isValid() or item_rect.width() <= 0 or item_rect.height() <= 0
    if estimated:
        rect = QRect(1 + m["menu_pad"], 1 + m["menu_pad"], required_item_w, item_h)
    else:
        rect = QRect(item_rect)
    item_right = rect.x() + rect.width()
    leading_rect = QRect(rect.x(), rect.y() + max(0, (rect.height() - leading_slot) // 2), leading_slot, leading_slot)
    text_x = rect.x() + effective_leading + gap_left
    text_column_start = rect.x() + effective_leading + gap_left
    shortcut_column_x = text_column_start + column_text + shortcut_gap if has_shortcut_column else 0
    if shortcut:
        shortcut_x = shortcut_column_x
        shortcut_rect = QRect(shortcut_x, rect.y() + m["menu_item_pad_v"], shortcut_w, max(0, rect.height() - 2 * m["menu_item_pad_v"]))
    else:
        shortcut_rect = QRect()
    if has_shortcut_column:
        text_right_limit = shortcut_column_x - shortcut_gap
    else:
        text_right_limit = item_right - pad_right
    if has_submenu:
        arrow_x = item_right - arrow_margin - arrow_icon
        arrow_rect = QRect(arrow_x, rect.y() + max(0, (rect.height() - arrow_icon) // 2), arrow_icon, arrow_icon)
        text_limit_with_arrow = min(text_right_limit, arrow_x - shortcut_gap)
    else:
        arrow_rect = QRect()
        text_limit_with_arrow = text_right_limit
    text_available_w = max(0, text_limit_with_arrow - text_x)
    text_rect = QRect(text_x, rect.y() + m["menu_item_pad_v"], text_available_w, max(0, rect.height() - 2 * m["menu_item_pad_v"]))
    text_overflow = text_w > text_available_w + 1
    leading_text_overlap = text_x < rect.x() + leading_slot
    text_shortcut_overlap = bool(shortcut) and text_x + text_w > shortcut_rect.x() + 1
    shortcut_arrow_overlap = bool(shortcut and has_submenu) and (shortcut_rect.x() + shortcut_rect.width() > arrow_rect.x() + 1)
    text_arrow_overlap = has_submenu and text_x + text_w > arrow_rect.x() + 1
    item_content_overlap = required_item_w > rect.width() + 1
    # ZH: 被 maxWidth 夹窄的 QMenu 会保留按原始 sizeHint 算出的 action 矩形（超出菜单右边界）；显式标出，避免误报“全部通过”。
    # EN: A QMenu clamped by maxWidth keeps action rects laid out at the original sizeHint (beyond the menu edge); flag it so diagnostics never report a false all-clear.
    outside_menu = bool(actual_menu_width > 0 and rect.x() + rect.width() > actual_menu_width + 1)
    clipped = bool(text_overflow or outside_menu)
    return {
        "text": text,
        "shortcut": shortcut,
        "checkable": checkable,
        "checked": bool(action.isChecked()),
        "has_icon": has_icon,
        "icon_width": icon_w,
        "has_submenu": has_submenu,
        "icon_fits_leading": icon_fits,
        "leading_slot": leading_slot,
        "leading_rect": _rect_tuple(leading_rect),
        "text_width": text_w,
        "shortcut_width": shortcut_w,
        "text_rect": _rect_tuple(text_rect),
        "shortcut_rect": _rect_tuple(shortcut_rect),
        "arrow_rect": _rect_tuple(arrow_rect),
        "item_rect": _rect_tuple(rect),
        "geometry_estimated": estimated,
        "required_item_width": required_item_w,
        "required_menu_width": required_menu_w,
        "text_available_width": text_available_w,
        "text_overflow": text_overflow,
        "leading_text_overlap": leading_text_overlap,
        "text_shortcut_overlap": text_shortcut_overlap,
        "shortcut_arrow_overlap": shortcut_arrow_overlap,
        "text_arrow_overlap": text_arrow_overlap,
        "item_content_overlap": item_content_overlap,
        "outside_menu": outside_menu,
        "clipped": clipped,
        "overlap": bool(leading_text_overlap or text_shortcut_overlap or shortcut_arrow_overlap or text_arrow_overlap or item_content_overlap),
    }


def measure_menu(menu: QMenu, percent=None, *, available=None, max_width=None) -> dict:
    """ZH: 测量菜单全部动作的独立区域与总宽，比较菜单实际宽度/可用屏上限；不修改动作文本与模型。
    EN: Measure every menu action's independent regions and required width, compare with actual width/available-screen limit; never edits action text or models."""
    pct = _resolve_percent(menu, percent)
    m = layout_metrics(pct)
    try:
        menu.ensurePolished()
    except Exception:
        pass
    avail = _as_rect(available) if available is not None else available_screen_rect(menu)
    fm = QFontMetrics(menu.font())
    icon_size = _icon_size_for(menu, m["menu_icon"])
    visible = False
    try:
        visible = bool(menu.isVisible())
    except Exception:
        visible = False
    entries = []
    max_item_required = 0
    actual_menu_width = int(menu.width()) if visible else 0
    actions = list(menu.actions())
    text_widths = [int(fm.horizontalAdvance(_mnemonic_text(a.text()))) for a in actions if not a.isSeparator()]
    shortcut_widths = [int(fm.horizontalAdvance(a.shortcut().toString())) for a in actions
                       if not a.isSeparator() and a.shortcut().toString()]
    max_text_width = max(text_widths) if text_widths else 0
    max_shortcut_width = max(shortcut_widths) if shortcut_widths else 0
    for action in actions:
        item_rect = None
        if visible:
            try:
                geom = menu.actionGeometry(action)
                if geom.isValid() and geom.width() > 0 and geom.height() > 0:
                    item_rect = geom
            except Exception:
                item_rect = None
        if action.isSeparator():
            sep_h = m["menu_separator_h"]
            entries.append({"separator": True, "geometry_estimated": item_rect is None,
                            "item_rect": _rect_tuple(item_rect) if item_rect is not None else (0, 0, 0, 0),
                            "required_height": sep_h + 2 * m["menu_separator_v_margin"],
                            "overlap": False})
            continue
        info = _measure_menu_item(menu, action, item_rect, m, fm, icon_size, actual_menu_width,
                                  max_text_width, max_shortcut_width)
        max_item_required = max(max_item_required, info["required_menu_width"])
        entries.append(info)
    required_w = max_item_required
    try:
        hint = menu.sizeHint()
        hint_w, hint_h = int(hint.width()), int(hint.height())
    except Exception:
        hint_w, hint_h = 0, 0
    actual_w = int(menu.width()) if visible else hint_w
    actual_h = int(menu.height()) if visible else hint_h
    limit = int(avail.width())
    if max_width is not None:
        try:
            limit = min(limit, int(max_width))
        except Exception:
            pass
    preferred_w = max(required_w, hint_w)
    clipped_items = [e for e in entries if not e.get("separator") and
                     (e.get("clipped") or e.get("required_menu_width", 0) > limit + 1)]
    bounds_clipped = [e for e in entries if not e.get("separator") and e.get("outside_menu")]
    if not visible and preferred_w > limit + 1:
        # ZH: 隐藏菜单按 Qt 的列宽排版在弹出时会被 maxWidth 夹窄，右侧内容可能超出菜单边界；隐藏态保守标记所有项。
        # EN: A hidden menu uses Qt's column layout when popped up and may be clamped by maxWidth; conservatively mark all items as clipped while hidden.
        bound_items = [e for e in entries if not e.get("separator")]
        bounds_clipped = list(bound_items)
        clipped_items = list(bound_items)
    overlaps = [e for e in entries if e.get("overlap")]
    return {
        "kind": "menu",
        "title": menu.title(),
        "object_name": menu.objectName(),
        "percent": pct,
        "visible": visible,
        "font_px": int(menu.font().pixelSize()) if menu.font().pixelSize() > 0 else None,
        "icon_size": icon_size,
        "actions": entries,
        "action_count": len(entries),
        "required_width": required_w,
        "preferred_width": preferred_w,
        "size_hint": [hint_w, hint_h],
        "actual_size": [actual_w, actual_h],
        "available_width": int(avail.width()),
        "available_rect": _rect_tuple(avail),
        "limit_width": limit,
        "overflow": preferred_w > limit + 1,
        "clamped": bool(preferred_w > limit + 1),
        "width_fits": actual_w <= limit + 1,
        "fits": bool(actual_w <= limit + 1 and not clipped_items),
        "clipped_items": len(clipped_items),
        "bounds_clipped": len(bounds_clipped),
        "overlap_count": len(overlaps),
        "overlaps": overlaps,
        "geometry_source": "actual" if visible else "estimated",
        "tooltips_visible": bool(menu.toolTipsVisible()),
    }


def _install_menu_hook(menu: QMenu, percent, max_width):
    def _on_about_to_show():
        try:
            if bool(menu.property("_ar_menu_applying")):
                return
            pct = _fs.normalize_percent(menu.property(_fs.PROPERTY_FONT_SCALE) or percent)
            limit = menu.property(PROPERTY_MENU_MAX_WIDTH)
            # ZH: 属性为空表示“仅按可用屏夹紧”；不复用首次调用的 max_width，避免一次 520 限制永久残留。
            # EN: An empty property means "clamp to the available screen only"; do not reuse the first call's max_width so a one-off 520 limit never sticks.
            apply_menu_layout(menu, pct, max_width=(int(limit) if limit not in (None, "") else None))
        except Exception:
            pass
    if not bool(menu.property("_ar_menu_hooked")):
        try:
            menu.aboutToShow.connect(_on_about_to_show)
            menu.setProperty("_ar_menu_hooked", True)
        except Exception:
            pass


def apply_menu_layout(menu: QMenu, percent=None, *, max_width=None, available=None) -> dict:
    """ZH: 应用菜单布局：按可用屏/上限夹住宽，溢出项确保全量悬停提示；不改动作文本或模型（Qt 菜单图标尺寸由样式决定，不由字体比例放大）。
    EN: Apply menu layout: clamp width to available screen/limit and ensure full-text tooltips on overflow; never edits action text or models (Qt menu icon size comes from the style and is not scaled with the font)."""
    pct = _resolve_percent(menu, percent)
    _fs.set_widget_percent(menu, pct)
    avail = _as_rect(available) if available is not None else available_screen_rect(menu)
    measured = measure_menu(menu, pct, available=avail, max_width=max_width)
    limit = int(measured["limit_width"])
    preferred = int(measured["preferred_width"])
    menu.setProperty("_ar_menu_applying", True)
    try:
        if preferred > limit + 1:
            menu.setMinimumWidth(limit)
            menu.setMaximumWidth(limit)
        else:
            menu.setMaximumWidth(16777215)
            menu.setMinimumWidth(min(preferred, limit))
    finally:
        menu.setProperty("_ar_menu_applying", False)
    menu.setProperty(PROPERTY_MENU_MAX_WIDTH, int(max_width) if max_width is not None else "")
    menu.setProperty(PROPERTY_FIT, "clamped" if preferred > limit + 1 else "preferred")
    tooltips_added = []
    if preferred > limit + 1:
        try:
            menu.setToolTipsVisible(True)
        except Exception:
            pass
        for action, entry in zip([a for a in menu.actions() if not a.isSeparator()],
                                 [e for e in measured["actions"] if not e.get("separator")]):
            try:
                # ZH: Qt 菜单列宽按“最长文本 + 最长快捷键”排版，夹窄后右侧箭头/快捷键可能被裁；所有无提示动作补全量悬停，动作文本与存储值保持不变。
                # EN: Qt lays menu columns out as max text + max shortcut, so clamping can clip right arrows/shortcuts; give every action without a tooltip its full text while keeping action text/storage untouched.
                if not action.toolTip():
                    action.setToolTip(action.text())
                    tooltips_added.append(action.text())
            except Exception:
                pass
    _install_menu_hook(menu, pct, max_width)
    measured["clamped"] = bool(preferred > limit + 1)
    measured["applied_limit"] = limit
    measured["applied_min_width"] = int(menu.minimumWidth())
    measured["applied_max_width"] = int(menu.maximumWidth())
    measured["tooltips_added"] = tooltips_added
    return measured


# ---------------------------------------------------------------------------
# Refresh / diagnostics | ZH: 刷新与诊断
# ---------------------------------------------------------------------------
def _iter_buttons(root):
    out = []
    seen = set()
    for cls in (QPushButton, QToolButton):
        for w in _iter_widgets(root, cls):
            if id(w) not in seen:
                out.append(w)
                seen.add(id(w))
    return out


def refresh_dropdown_layouts(root, percent=None, *, fit="current", include_menus=True,
                             include_combos=True, include_buttons=True) -> dict:
    """ZH: 统一刷新：标记按钮 hasMenu、设置组合框可用屏展开宽与可选最小宽、缩放菜单图标并夹住菜单宽；返回报告。
    EN: Unified refresh: tag button hasMenu, set combo popup/min widths, scale menu icons and clamp menu widths; returns a report."""
    pct = _resolve_percent(root, percent)
    try:
        _fs.set_widget_percent(root, pct)
    except Exception:
        pass
    report = {"percent": pct, "fit": (fit or ""), "combos": [], "buttons": [], "menus": [],
              "overlaps": 0, "gap_violations": 0, "clamped": 0, "bounds_clipped": 0, "popup_clipped": 0}
    if include_combos:
        for combo in _iter_widgets(root, QComboBox):
            try:
                item = apply_combo_layout(combo, pct, fit=fit)
                report["combos"].append(item)
                report["overlaps"] += 1 if item.get("text_arrow_overlap") else 0
                report["gap_violations"] += 1 if not item.get("gap_ok", True) else 0
                report["popup_clipped"] += 1 if not item.get("popup_fits", True) else 0
            except Exception as exc:
                report["combos"].append({"error": type(exc).__name__ + ": " + str(exc)})
    if include_buttons:
        for button in _iter_buttons(root):
            try:
                if button.menu() is None and not bool(button.property(PROPERTY_HAS_MENU)):
                    continue
                item = apply_button_layout(button, pct)
                report["buttons"].append(item)
                report["overlaps"] += 1 if item.get("overlap") else 0
                report["gap_violations"] += 1 if not item.get("gap_ok", True) else 0
            except Exception as exc:
                report["buttons"].append({"error": type(exc).__name__ + ": " + str(exc)})
    if include_menus:
        for menu in _iter_widgets(root, QMenu):
            try:
                item = apply_menu_layout(menu, pct)
                report["menus"].append(item)
                report["overlaps"] += int(item.get("overlap_count", 0))
                report["clamped"] += 1 if item.get("clamped") else 0
                report["bounds_clipped"] += int(item.get("bounds_clipped", 0))
            except Exception as exc:
                report["menus"].append({"error": type(exc).__name__ + ": " + str(exc)})
    return report


def diagnose_dropdowns(root, percent=None, *, include_menus=True, include_combos=True, include_buttons=True) -> dict:
    """ZH: 只读诊断：遍历真实控件，报告每个组合框/按钮/菜单的槽位、间距、溢出与相交计数（不修改布局）。
    EN: Read-only diagnostics: walk real widgets and report per-combo/button/menu slots, gaps, overflow and overlap counts without changing layout."""
    pct = _resolve_percent(root, percent)
    report = {"percent": pct, "combos": [], "buttons": [], "menus": [],
              "summary": {"combos": 0, "buttons": 0, "menus": 0, "overlaps": 0, "gap_violations": 0,
                          "menu_clamped": 0, "menu_overflow": 0, "menu_bounds_clipped": 0,
                          "combo_popup_clipped": 0}}
    if include_combos:
        for combo in _iter_widgets(root, QComboBox):
            item = measure_combo(combo, pct)
            report["combos"].append(item)
            report["summary"]["combos"] += 1
            report["summary"]["overlaps"] += 1 if item.get("text_arrow_overlap") else 0
            report["summary"]["gap_violations"] += 1 if not item.get("gap_ok", True) else 0
            report["summary"]["combo_popup_clipped"] += 1 if not item.get("popup_fits", True) else 0
    if include_buttons:
        for button in _iter_buttons(root):
            if button.menu() is None and not bool(button.property(PROPERTY_HAS_MENU)):
                continue
            item = measure_button(button, pct)
            report["buttons"].append(item)
            report["summary"]["buttons"] += 1
            report["summary"]["overlaps"] += 1 if item.get("overlap") else 0
            report["summary"]["gap_violations"] += 1 if not item.get("gap_ok", True) else 0
    if include_menus:
        for menu in _iter_widgets(root, QMenu):
            item = measure_menu(menu, pct)
            report["menus"].append(item)
            report["summary"]["menus"] += 1
            report["summary"]["overlaps"] += int(item.get("overlap_count", 0))
            report["summary"]["menu_clamped"] += 1 if item.get("clamped") else 0
            report["summary"]["menu_overflow"] += 1 if item.get("overflow") else 0
            report["summary"]["menu_bounds_clipped"] += int(item.get("bounds_clipped", 0))
    return report


# ZH: 语义别名：安装钩子与刷新是同一入口；诊断也可按 controls 命名调用。
# EN: Semantic aliases: hook installation is the same entry as refresh; diagnostics also available as controls_report.
install_dropdown_hooks = refresh_dropdown_layouts
diagnostics_report = diagnose_dropdowns

__all__ = [
    "BASE_LAYOUT", "PROPERTY_HAS_MENU", "PROPERTY_POPUP_WIDTH", "PROPERTY_MENU_MAX_WIDTH",
    "layout_metrics", "available_screen_rect",
    "measure_combo", "apply_combo_layout",
    "measure_button", "apply_button_layout",
    "measure_menu", "apply_menu_layout",
    "refresh_dropdown_layouts", "install_dropdown_hooks",
    "diagnose_dropdowns", "diagnostics_report",
]
