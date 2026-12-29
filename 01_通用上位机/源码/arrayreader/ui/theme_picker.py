"""ZH: 颜色主题选择器：可搜索、按“跟随系统/浅色/深色/高对比”分组、带缩略图与工作台预览；悬停/方向键/搜索只更新面板预览，明确“全窗试色”才临时套用整窗，Esc/失焦/关闭/转软件更新均还原；确认只提交一次。

EN: Colour theme picker: searchable, grouped as follow-system/light/dark/high-contrast, with thumbnails and a workbench preview; hover/arrows/search update only the panel preview, an explicit Try-on action temporarily applies the whole window, Esc/focus loss/close/Software Updates restore the original, and confirming commits once.

ZH: 用户变更：不提供动效选择器或重播入口；切换动效固定由 ui.theme_transition 的向右揭色实现。
EN: User change: no motion selector or replay entry; the fixed left-to-right reveal lives in ui.theme_transition."""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from ..i18n import tr as _tr
from .. import i18n as _i18n
from .. import resources
from ..theme_contract import SYSTEM_THEME_ID, is_high_contrast_kind
from .theme import (icon as theme_icon, minimal_themes, ordered_theme_ids, resolve, shade,
                    theme_group_label, theme_groups, theme_names, tooltip_palette)

HOVER_DWELL_MS = 250
KEY_COALESCE_MS = 45
COMPACT_WIDTH = 780
WIDE_MIN_WIDTH_FALLBACK = 769
WIDE_MIN_HEIGHT_FALLBACK = 432


def _color(value, fallback="#808080") -> QColor:
    """ZH: 安全解析主题颜色；无效时回退。 EN: Parse a theme colour safely with a fallback."""
    color = QColor(str(value or ""))
    return color if color.isValid() else QColor(fallback)


def _elide(text: str, font: QFont, width: int) -> str:
    """ZH: 按可用像素省略长文本。 EN: Elide long text to the available pixels."""
    try:
        return QFontMetrics(font).elidedText(str(text), Qt.ElideRight, max(8, int(width)))
    except Exception:
        return str(text)


class ThemeSwatch(QWidget):
    """ZH: 主题缩略图：用主题数据画出活动栏、页签、面板、强调色与状态栏；system 行左右拼接浅色纸张与深色石墨。

    EN: Theme thumbnail: paints activity rail, tabs, panel, accent and status bar from theme data; the system row splits paper and graphite."""

    def __init__(self, theme_id: str, data: dict, alt_data: dict | None = None, size=(58, 38), parent=None):
        super().__init__(parent)
        self.theme_id = str(theme_id or "")
        self.data = dict(data or {})
        self.alt_data = dict(alt_data) if alt_data else None
        self.setFixedSize(int(size[0]), int(size[1]))
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAccessibleName(self.theme_id)

    def set_sizes(self, size) -> None:
        """ZH: 紧凑/常规模式调整缩略图尺寸。 EN: Resize the swatch for compact/regular mode."""
        self.setFixedSize(int(size[0]), int(size[1]))
        self.update()

    def _paint_one(self, painter: QPainter, rect: QRect, data: dict) -> None:
        """ZH: 在指定矩形内画一套主题的缩略色块。 EN: Paint one theme thumbnail inside the given rect."""
        colors = dict(data.get("colors") or {})
        panel = _color(colors.get("panel"), "#FFFFFF")
        top = _color(colors.get("top"), colors.get("bg", "#DDDDDD"))
        nav = _color(colors.get("nav"), colors.get("bg", "#CCCCCC"))
        border = _color(colors.get("border"), "#888888")
        accent = _color(colors.get("accent"), "#0067B5")
        selected = _color(colors.get("selected"), accent)
        status = _color(colors.get("status"), accent)
        w, h = rect.width(), rect.height()
        if w <= 0 or h <= 0:
            return
        painter.save()
        painter.setClipRect(rect)
        painter.fillRect(rect, panel)
        top_h = max(5, int(h * 0.26))
        rail_w = max(8, int(w * 0.24))
        status_h = max(4, int(h * 0.17))
        painter.fillRect(QRect(rect.left(), rect.top(), w, top_h), top)
        painter.fillRect(QRect(rect.left(), rect.top() + top_h, rail_w, h - top_h - status_h), nav)
        painter.fillRect(QRect(rect.left(), rect.bottom() - status_h + 1, w, status_h), status)
        painter.fillRect(QRect(rect.left() + 2, rect.top() + top_h + 2, rail_w - 4, max(2, int((h - top_h - status_h) * 0.24))), selected)
        painter.fillRect(QRect(rect.left() + rail_w + 2, rect.top() + top_h + 2, max(4, int(w * 0.42)), max(2, int(h * 0.22))), border)
        painter.fillRect(QRect(rect.left() + rail_w + 2, rect.top() + top_h + 2, max(3, int(w * 0.42)), 2), accent)
        painter.fillRect(QRect(rect.right() - max(5, int(w * 0.18)), rect.top() + top_h + 2, max(5, int(w * 0.18)), max(3, int(h * 0.22))), accent)
        painter.restore()

    def paintEvent(self, event):
        """ZH: 画圆角底板、缩略内容与描边。 EN: Paint rounded frame, miniature content and border."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        rect = self.rect()
        path = QPainterPath()
        path.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), 4.0, 4.0)
        painter.setClipPath(path)
        if self.alt_data is not None:
            half = rect.width() // 2
            self._paint_one(painter, QRect(rect.left(), rect.top(), half, rect.height()), self.data)
            self._paint_one(painter, QRect(rect.left() + half, rect.top(), rect.width() - half, rect.height()), self.alt_data)
            painter.fillRect(QRect(rect.left() + half - 1, rect.top(), 2, rect.height()), _color((self.data.get("colors") or {}).get("border"), "#888888"))
        else:
            self._paint_one(painter, rect, self.data)
        painter.setClipping(False)
        colors = dict(self.data.get("colors") or {})
        painter.setPen(QPen(_color(colors.get("border"), "#888888"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 4.0, 4.0)
        painter.end()


class ThemeRow(QWidget):
    """ZH: 主题行：缩略图 + 当前语言名称 + 另一语言名称 + 已应用/预览标记；鼠标事件穿透给列表以保留点击/悬停语义。

    EN: Theme row: thumbnail + localized name + other-language name + applied/preview markers; mouse events pass through to the list so click/hover semantics stay intact."""

    def __init__(self, theme_id: str, data: dict, primary: str, secondary: str, alt_data: dict | None = None,
                 swatch_size=(58, 38), parent=None):
        super().__init__(parent)
        self.theme_id = str(theme_id or "")
        self.setObjectName("themeRow")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self._applied = False
        self._preview = False
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._primary = str(primary or theme_id)
        self._secondary = str(secondary or "")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 5, 7, 5)
        lay.setSpacing(9)
        self.swatch = ThemeSwatch(theme_id, data, alt_data, size=swatch_size)
        lay.addWidget(self.swatch, 0, Qt.AlignVCenter)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(1)
        self.title_label = QLabel(self._primary)
        self.title_label.setObjectName("themeRowTitle")
        self.title_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.title_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.en_label = QLabel(self._secondary)
        self.en_label.setObjectName("themeRowEn")
        self.en_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.en_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        texts.addWidget(self.title_label)
        texts.addWidget(self.en_label)
        lay.addLayout(texts, 1)
        self.mark_label = QLabel("")
        self.mark_label.setObjectName("themeRowMark")
        self.mark_label.setAlignment(Qt.AlignCenter)
        self.mark_label.setMinimumWidth(24)
        self.mark_label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        lay.addWidget(self.mark_label, 0, Qt.AlignVCenter)
        self.set_state(False, False)

    def set_swatch_size(self, size) -> None:
        """ZH: 紧凑模式切换缩略图尺寸。 EN: Switch swatch size for compact mode."""
        try:
            self.swatch.set_sizes(size)
        except Exception:
            pass

    def set_state(self, applied: bool, preview: bool) -> None:
        """ZH: 更新已应用勾选与预览焦点，并写入无障碍描述。 EN: Update the applied check and preview focus, and write the accessible description."""
        self._applied = bool(applied)
        self._preview = bool(preview)
        self.mark_label.setText("✓" if self._applied else (_tr("ui.theme.previewing") if self._preview else ""))
        parts = [self._primary]
        if self._secondary:
            parts.append(self._secondary)
        if self._applied:
            parts.append(_tr("ui.theme.applied_badge"))
        if self._preview:
            parts.append(_tr("ui.theme.preview_badge"))
        self.setAccessibleName(" · ".join(parts))
        self.setProperty("applied", self._applied)
        self.setProperty("preview", self._preview)
        try:
            self.style().unpolish(self)
            self.style().polish(self)
            self.update()
        except Exception:
            pass


class WorkbenchPreview(QWidget):
    """ZH: 较大工作台预览：完全由主题数据与固定示例绘制（按钮、文字、选中项、提示框样例、固定色标微型热图、状态栏），不读取真实设备/路径/数据。

    EN: Larger workbench preview painted solely from theme data and fixed samples (buttons, text, selected row, tooltip sample, fixed-colormap mini heatmap, status bar); never reads real devices/paths/data."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._key = ""
        self._data = {}
        self._resolved = ""
        self.setObjectName("themePreviewPane")
        # ZH: 预览内容按宽度自适应绘制，最小宽度 420 会反向撑大选择器并卡住动态缩小；降低到 200 并配合同步最小尺寸约束。
        # EN: The preview paints adaptively; a 420 minimum used to widen the dialog and stall dynamic shrinking, so lower it to 200 with synchronized minimum-size constraints.
        self.setMinimumSize(200, 230)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._tooltip_rect = QRect()
        self._tooltip_palette = {}
        self._paint_report = {"size": [0, 0], "embedded_texts": [], "tooltip_sample_drawn": False, "tooltip_sample_rect": []}
        self._accessible_hint = ""
        self._sample_heat = []
        for r in range(12):
            row = []
            for c in range(12):
                a = math.exp(-((c - 3.8) ** 2 + (r - 5.7) ** 2) / 12.0) + 0.72 * math.exp(-((c - 8.0) ** 2 + (r - 3.0) ** 2) / 6.0)
                idx = min(9, int(9 * (a + 0.05 * math.sin(c + 3 * r))))
                row.append(shade(max(0.0, min(1.0, idx / 9.0))))
            self._sample_heat.append(row)
        self.sync_hint_accessibility()

    def current_key(self) -> str:
        """ZH: 当前预览的主题键。 EN: Current preview theme key."""
        return self._key

    def sample_tooltip_palette(self) -> dict:
        """ZH: 预览提示框样例使用的配色（供像素测试）。 EN: Colours used by the preview tooltip sample (for pixel tests)."""
        return dict(self._tooltip_palette)

    def tooltip_sample_rect(self) -> QRect:
        """ZH: 最近一次绘制的提示框样例矩形。 EN: Rect of the last painted tooltip sample."""
        return QRect(self._tooltip_rect)

    def paint_report(self) -> dict:
        """ZH: 最近一次绘制的嵌入文本可读性报告（仅完整可读时才绘制；测试/取证用）。 EN: Readability report of the last paint for embedded texts (drawn only when fully readable; for tests/evidence)."""
        report = dict(self._paint_report)
        report["embedded_texts"] = [dict(x) for x in self._paint_report.get("embedded_texts", [])]
        report["size"] = list(self._paint_report.get("size", [0, 0]))
        report["tooltip_sample_rect"] = list(self._paint_report.get("tooltip_sample_rect", []))
        return report

    def sync_hint_accessibility(self, hint: str | None = None) -> None:
        """ZH: 给预览控件写入完整 hint 的 tooltip 与无障碍描述，避免截断的内嵌文本成为唯一提示。 EN: Give the preview widget the complete hint as tooltip and accessible description so truncated embedded text is never the only cue."""
        hint = _tr("ui.theme.picker.hint") if hint is None else str(hint)
        if hint == getattr(self, "_accessible_hint", None):
            return
        self._accessible_hint = str(hint)
        title = _tr("ui.theme.preview.title")
        self.setAccessibleName(title)
        self.setAccessibleDescription(str(hint))
        self.setToolTip(str(hint))

    def _text_fit(self, report: dict, name: str, text: str, font: QFont, rect: QRect) -> tuple[bool, dict]:
        """ZH: 记录一条嵌入文本是否宽高都完整可读。 EN: Record whether one embedded text fits both width and height."""
        fm = QFontMetrics(font)
        needed_w = int(fm.horizontalAdvance(str(text)))
        needed_h = int(fm.height())
        available_w = int(rect.width())
        available_h = int(rect.height())
        fits = needed_w <= available_w and needed_h <= available_h
        entry = {"name": name, "text": str(text), "needed_width": needed_w, "available_width": available_w,
                 "needed_height": needed_h, "available_height": available_h, "drawn": bool(fits),
                 "rect": [int(rect.x()), int(rect.y()), available_w, available_h]}
        report["embedded_texts"].append(entry)
        return bool(fits), entry

    def _draw_fit(self, painter: QPainter, report: dict, name: str, text: str, font: QFont,
                  rect: QRect, color: QColor, flags: int = int(Qt.AlignVCenter | Qt.AlignLeft)) -> bool:
        """ZH: 仅当文本完整可读时绘制；否则跳过，绝不画截断标题/提示。 EN: Draw only when the whole text fits; otherwise skip it and never paint a truncated title/hint."""
        fits, _entry = self._text_fit(report, name, text, font, rect)
        if not fits:
            return False
        painter.setPen(color)
        painter.setFont(font)
        painter.drawText(rect, int(flags), str(text))
        return True

    def set_theme(self, key: str, data: dict, resolved_id: str = "") -> None:
        """ZH: 设置预览主题数据并重绘。 EN: Set preview theme data and repaint."""
        self._key = str(key or "")
        self._data = dict(data or {})
        self._resolved = str(resolved_id or "")
        self.update()

    def _font(self, px: int, bold: bool = False, mono: bool = False) -> QFont:
        """ZH: 生成预览用字体。 EN: Build a preview font."""
        font = QFont(self.font())
        if mono:
            font.setFamily("Consolas")
            font.setStyleHint(QFont.Monospace)
        font.setPixelSize(int(px))
        font.setBold(bool(bold))
        return font

    def _button(self, painter: QPainter, rect: QRect, text: str, bg: QColor, fg: QColor, border: QColor | None = None) -> bool:
        """ZH: 画示例按钮；文本完整可读时才画文字，否则整枚按钮跳过。 EN: Paint a sample button; paint its label only when fully readable, otherwise skip the button."""
        return self._button_report(painter, rect, text, bg, fg, border, name="sample_button", report=self._paint_report)

    def _button_report(self, painter: QPainter, rect: QRect, text: str, bg: QColor, fg: QColor,
                       border: QColor | None, *, name: str, report: dict) -> bool:
        """ZH: 带绘制报告的示例按钮。 EN: Sample button with a paint report entry."""
        inner = rect.adjusted(4, 0, -4, 0)
        font = self._font(11, bold=True)
        fits, _entry = self._text_fit(report, name, text, font, inner)
        if not fits:
            return False
        painter.setPen(QPen(border if border is not None else bg, 1))
        painter.setBrush(bg)
        painter.drawRoundedRect(rect.adjusted(0, 0, -1, -1), 4.0, 4.0)
        painter.setPen(fg)
        painter.setFont(font)
        painter.drawText(rect, int(Qt.AlignCenter), str(text))
        return True

    def paintEvent(self, event):
        """ZH: 按主题数据绘制固定工作台示意。 EN: Paint the fixed workbench mock from theme data."""
        if not self._data:
            return
        w, h = self.width(), self.height()
        report = {"size": [w, h], "embedded_texts": [], "tooltip_sample_drawn": False, "tooltip_sample_rect": []}
        self._paint_report = report
        self._tooltip_rect = QRect()
        self.sync_hint_accessibility()
        c = dict(self._data.get("colors") or {})
        kind = str(self._data.get("kind", ""))
        hc = is_high_contrast_kind(kind)
        bg = _color(c.get("bg"), "#F2F2F2")
        panel = _color(c.get("panel"), "#FFFFFF")
        nav = _color(c.get("nav"), "#E8E8E8")
        top = _color(c.get("top"), "#F8F8F8")
        border = _color(c.get("border"), "#CCCCCC")
        text = _color(c.get("text"), "#222222")
        weak = _color(c.get("weak"), "#666666")
        accent = _color(c.get("accent"), "#0067B5")
        on_acc = _color(c.get("onAccent"), "#FFFFFF")
        selected = _color(c.get("selected"), "#CFE8FF")
        status = _color(c.get("status"), accent)
        on_status = _color(c.get("onStatus"), "#FFFFFF")
        ok = _color(c.get("ok"), "#176B43")
        tip = tooltip_palette(c, kind)
        self._tooltip_palette = dict(tip)
        tip_bg, tip_fg, tip_border = _color(tip["bg"]), _color(tip["fg"]), _color(tip["border"])
        painter = QPainter(self)
        painter.fillRect(self.rect(), bg)
        painter.setPen(Qt.NoPen)
        top_h = 34
        status_h = 24
        pad = 6
        painter.fillRect(QRect(0, 0, w, top_h), top)
        painter.setPen(QPen(border, 1))
        painter.drawLine(0, top_h - 1, w, top_h - 1)
        self._draw_fit(painter, report, "brand", "ArrayReader", self._font(12, bold=True), QRect(10, 0, 110, top_h), text)
        # ZH: 顶栏强调按钮与普通按钮；深色浅强调色用 onAccent 前景，不假设白字。
        # EN: Top-bar accent and ordinary buttons; light accents on dark themes use onAccent instead of assuming white text.
        # ZH: 嵌入提示仅在完整可读时绘制；否则不画截断文本，由顶部可换行 hint 与 tooltip/无障碍描述承载完整提示。
        # EN: The embedded hint is drawn only when fully readable; otherwise it is omitted and the full hint lives in the wrap-enabled top label and the tooltip/accessible description.
        badge_text = _tr("ui.theme.preview.badge")
        badge_font = self._font(11, bold=True)
        badge_need = int(QFontMetrics(badge_font).horizontalAdvance(badge_text))
        badge_room = max(0, w - 122 - 10)
        badge_w = min(max(98, badge_need + 20), badge_room)
        badge_rect = QRect()
        badge_drawn = False
        if badge_w >= 40:
            badge_rect = QRect(w - badge_w - 10, 6, badge_w, 22)
            badge_drawn = self._button_report(painter, badge_rect, badge_text, accent, on_acc, accent, name="badge", report=report)
        else:
            self._text_fit(report, "badge", badge_text, badge_font, QRect(0, 0, 0, 0))
        hint_right = (badge_rect.left() - 8) if badge_drawn else (w - 10)
        hint_rect = QRect(122, 0, max(0, hint_right - 122), top_h)
        self._draw_fit(painter, report, "top_embedded_hint", _tr("ui.theme.picker.hint"), self._font(10), hint_rect, weak)
        body_top = top_h + pad
        body_bottom = h - status_h - pad
        rail_w = 34
        tree_w = 108 if w >= 520 else 0
        board_x = pad + rail_w + 6 + (tree_w + 6 if tree_w else 0)
        board_w = max(60, w - board_x - pad)
        board_h = max(60, body_bottom - body_top)
        # ZH: 活动栏与选中项。 EN: Activity rail and selected entry.
        rail_rect = QRect(pad, body_top, rail_w, board_h)
        painter.setPen(QPen(border, 1))
        painter.setBrush(nav)
        painter.drawRoundedRect(rail_rect.adjusted(0, 0, -1, -1), 6.0, 6.0)
        icon_names = ("devices", "wave", "records", "extensions", "settings")
        for i, nm in enumerate(icon_names):
            iy = rail_rect.top() + 8 + i * 30
            if iy + 20 > rail_rect.bottom() - 2:
                break
            cell = QRect(rail_rect.left() + 3, iy, rail_w - 6, 24)
            if i == 0:
                painter.setPen(Qt.NoPen)
                painter.setBrush(selected)
                painter.drawRoundedRect(cell, 4.0, 4.0)
            try:
                ic = theme_icon(nm, accent.name() if i == 0 else weak.name(), 32)
                ic.paint(painter, QRect(cell.center().x() - 8, cell.center().y() - 8, 16, 16))
            except Exception:
                painter.fillRect(QRect(cell.center().x() - 5, cell.center().y() - 5, 10, 10), accent if i == 0 else weak)
        # ZH: 左侧树示例（选中行 + 两行弱文字）。 EN: Sidebar tree sample (selected row + two muted lines).
        if tree_w:
            tree_rect = QRect(pad + rail_w + 6, body_top, tree_w, board_h)
            painter.setPen(QPen(border, 1))
            painter.setBrush(panel)
            painter.drawRoundedRect(tree_rect.adjusted(0, 0, -1, -1), 6.0, 6.0)
            self._draw_fit(painter, report, "tree_title", "12 × 12", self._font(11, bold=True), QRect(tree_rect.left() + 7, tree_rect.top() + 6, tree_w - 14, 18), text)
            sel_rect = QRect(tree_rect.left() + 5, tree_rect.top() + 28, tree_w - 10, 22)
            painter.setPen(Qt.NoPen)
            painter.setBrush(selected)
            painter.drawRoundedRect(sel_rect, 4.0, 4.0)
            self._draw_fit(painter, report, "tree_selected", _tr("ui.theme.preview.selected"), self._font(11, bold=True), sel_rect.adjusted(6, 0, -4, 0), text)
            self._draw_fit(painter, report, "tree_rate", "P2 · 500 Hz", self._font(10), QRect(tree_rect.left() + 10, tree_rect.top() + 56, tree_w - 16, 16), weak)
            self._draw_fit(painter, report, "tree_addr", "R06 / C07", self._font(10), QRect(tree_rect.left() + 10, tree_rect.top() + 74, tree_w - 16, 16), weak)
        # ZH: 主面板：页签条 + 微型热图 + 读数 + 示例按钮。 EN: Main panel: tab strip + mini heatmap + reading + sample buttons.
        board_rect = QRect(board_x, body_top, board_w, board_h)
        painter.setPen(QPen(border, 1))
        painter.setBrush(bg)
        painter.drawRoundedRect(board_rect.adjusted(0, 0, -1, -1), 6.0, 6.0)
        tab_h = 26
        tab_rect = QRect(board_rect.left() + 1, board_rect.top() + 1, board_rect.width() - 2, tab_h)
        painter.fillRect(tab_rect, nav)
        tab_font = self._font(11, bold=True)
        tab_text = _tr("ui.theme.preview.tab")
        tab_need = int(QFontMetrics(tab_font).horizontalAdvance(tab_text))
        active_tab_w = min(124, max(70, int(board_rect.width() * 0.44), tab_need + 20), max(40, tab_rect.width() - 12))
        active_tab = QRect(tab_rect.left() + 4, tab_rect.top(), active_tab_w, tab_h - 1)
        painter.fillRect(active_tab, bg)
        painter.fillRect(QRect(active_tab.left(), active_tab.top(), active_tab.width(), 2), accent)
        self._draw_fit(painter, report, "tab_title", tab_text, tab_font, active_tab.adjusted(8, 0, -4, 0), text)
        more_rect = QRect(active_tab.right() + 8, tab_rect.top(), max(0, tab_rect.right() - active_tab.right() - 8), tab_h)
        self._draw_fit(painter, report, "tab_more", "•••", self._font(11), more_rect, weak)
        inner = QRect(board_rect.left() + 7, board_rect.top() + tab_h + 7, board_rect.width() - 14, board_rect.height() - tab_h - 14)
        read_w = min(128, max(84, int(inner.width() * 0.38)))
        heat_side = max(48, min(inner.width() - read_w - 12, inner.height() - 58))
        heat_rect = QRect(inner.left(), inner.top(), heat_side, heat_side)
        painter.setPen(QPen(border, 1))
        painter.setBrush(panel)
        painter.drawRoundedRect(inner.adjusted(0, 0, -1, -1), 5.0, 5.0)
        cell = max(1.0, (heat_side - 11) / 12.0)
        for r in range(12):
            for col in range(12):
                cell_rect = QRectF(heat_rect.left() + col * cell + 1, heat_rect.top() + r * cell + 1, max(1.0, cell - 1.0), max(1.0, cell - 1.0)).toRect()
                painter.fillRect(cell_rect, self._sample_heat[r][col])
        sel_rect = QRect(heat_rect.left() + int(6 * cell) + 1, heat_rect.top() + int(5 * cell) + 1, max(2, int(cell)), max(2, int(cell)))
        painter.setPen(QPen(QColor("#FFFFFF"), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(sel_rect)
        painter.setPen(QPen(QColor("#000000"), 1))
        painter.drawRect(sel_rect.adjusted(-1, -1, 1, 1))
        read_x = heat_rect.right() + 10
        read_rect = QRect(read_x, inner.top() + 2, max(60, inner.right() - read_x - 4), inner.height() - 4)
        if read_rect.width() >= 64:
            self._draw_fit(painter, report, "read_label", _tr("ui.theme.preview.value"), self._font(10), QRect(read_rect.left(), read_rect.top(), read_rect.width(), 16), weak)
            self._draw_fit(painter, report, "read_value", "8.260 kΩ", self._font(17, bold=True, mono=True), QRect(read_rect.left(), read_rect.top() + 18, read_rect.width(), 26), text)
            self._draw_fit(painter, report, "read_applied", "● " + _tr("ui.theme.applied_badge"), self._font(10), QRect(read_rect.left(), read_rect.top() + 46, read_rect.width(), 16), ok)
            spark_rect = QRect(read_rect.left(), read_rect.top() + 66, read_rect.width(), 26)
            points = [(0.0, 0.72), (0.12, 0.62), (0.24, 0.68), (0.36, 0.48), (0.48, 0.56), (0.60, 0.22), (0.72, 0.32), (0.84, 0.18), (1.0, 0.34)]
            painter.setPen(QPen(accent, 1.6))
            prev = None
            for px, py in points:
                pt = QPoint(int(spark_rect.left() + px * spark_rect.width()), int(spark_rect.top() + py * spark_rect.height()))
                if prev is not None:
                    painter.drawLine(prev, pt)
                prev = pt
            btn_y = spark_rect.bottom() + 9
            btn_h = 22
            if btn_y + btn_h < read_rect.bottom():
                button_text = _tr("ui.theme.preview.button")
                button_need = int(QFontMetrics(self._font(11, bold=True)).horizontalAdvance(button_text))
                bw = min(94, max(52, read_rect.width() - 4, button_need + 8))
                bw = min(bw, max(0, read_rect.width()))
                self._button_report(painter, QRect(read_rect.left(), btn_y, bw, btn_h), button_text, panel, text, border, name="sample_button", report=report)
        # ZH: 提示框样例（不透明底、边界、前景），最后画在最上层，供像素测试取样。
        # EN: Tooltip sample (opaque body, border, foreground) painted last on top so pixel tests can sample it.
        tip_text = _tr("ui.theme.preview.tooltip")
        tip_font = self._font(11)
        tip_need = int(QFontMetrics(tip_font).horizontalAdvance(tip_text))
        tip_w = min(200, max(120, board_rect.width() - 24, tip_need + 14))
        tip_h = 30
        tip_rect = QRect(board_rect.right() - tip_w - 10, board_rect.bottom() - tip_h - 10, tip_w, tip_h)
        tip_rect = tip_rect.intersected(board_rect.adjusted(4, 4, -4, -4))
        tip_inner = tip_rect.adjusted(8, 0, -6, 0)
        tip_fits, tip_entry = self._text_fit(report, "tooltip_sample", tip_text, tip_font, tip_inner)
        if tip_rect.height() < 22:
            tip_fits = False
            tip_entry["drawn"] = False
        if tip_fits:
            painter.setPen(Qt.NoPen)
            painter.setBrush(tip_bg)
            painter.drawRect(tip_rect)
            painter.setPen(QPen(tip_border, 1))
            painter.setBrush(Qt.NoBrush)
            painter.drawRect(tip_rect.adjusted(0, 0, -1, -1))
            painter.setPen(tip_fg)
            painter.setFont(tip_font)
            painter.drawText(tip_inner, int(Qt.AlignVCenter | Qt.AlignLeft), tip_text)
            self._tooltip_rect = QRect(tip_rect)
            report["tooltip_sample_drawn"] = True
            report["tooltip_sample_rect"] = list(tip_rect.getRect())
        else:
            self._tooltip_rect = QRect()
        # ZH: 底部状态栏示例（onStatus 前景）。 EN: Bottom status-bar sample (onStatus foreground).
        painter.setPen(Qt.NoPen)
        painter.setBrush(status)
        painter.drawRect(QRect(0, h - status_h, w, status_h))
        self._draw_fit(painter, report, "status", _tr("ui.theme.preview.status"), self._font(10), QRect(10, h - status_h, w - 20, status_h), on_status)
        painter.end()


class ThemePicker(QDialog):
    """ZH: 主题选择器：悬停 250 ms / 单击 / 方向键在实际工作台揭色试色，单击锁定，Enter/应用确认保存一次，取消/Esc/失焦/关闭/转更新统一反向揭回原主题。

    EN: Theme picker: 250 ms hover / single click / arrow keys reveal the candidate on the real workbench; click locks, Enter/Apply commits once, and cancel/Esc/focus loss/close/updates reverse-reveal the original."""

    def __init__(self, win, current):
        super().__init__(win, Qt.Dialog | Qt.FramelessWindowHint)
        self.win = win
        self._themes = dict(getattr(win, "themes", None) or minimal_themes())
        names = theme_names(self._themes)
        self.current = str(current or SYSTEM_THEME_ID)
        if self.current not in self._themes and self.current != SYSTEM_THEME_ID:
            self.current = SYSTEM_THEME_ID
        self.names = {key: names.get(key, key) for key in ordered_theme_ids(self._themes)}
        self.choice = None
        self.update_requested = False
        self.commit_count = 0
        self._committed = False
        self._closing = False
        self._was_active = False
        self._trial_key = None
        self._preview_key = self.current if self.current in self.names else SYSTEM_THEME_ID
        self._rows = []
        self._preview_rows = {}
        self._hover_key = None
        self._locked_key = None
        self._previewing = False
        self._mouse_over_list = False
        self._last_mouse_pos = None
        self._hover_suppress_until = 0.0
        self._ime_until = 0.0
        self._key_pending_key = None
        self._no_match = False
        self._error_message = ""
        self.window_committed = False
        self.preview_cancel_requested = False
        self._ready = False
        self._compact = False
        self._compact_min = QSize(0, 0)
        self._wide_min = QSize(0, 0)
        self._minima_ready = False
        self._layout_lang = _i18n.current_language()
        self.setWindowTitle(_tr("msg.493a43b98cf7"))
        self.setAccessibleName(_tr("msg.493a43b98cf7"))
        self.setModal(True)
        self.setObjectName("themePicker")
        self._build_ui()
        self.filter("")
        self._ready = True
        self._measure_layout_minimums()
        # ZH: 显式最小尺寸跟随紧凑模式，宽窗时可一步缩到紧凑阈值以下；否则 Qt 会先用 769 的宽窗布局下限卡住再切换。
        # EN: Explicit minimum size follows compact mode so a wide dialog can shrink below the compact threshold in one step; otherwise Qt clamps to the 769 wide-layout floor before switching.
        self.setMinimumSize(0, 0)
        self.resize(min(940, max(380, int(getattr(win, "width", lambda: 960)()) - 40)),
                    min(650, max(300, int(getattr(win, "height", lambda: 720)()) - 60)))
        self._apply_compact_layout()
        self._sync_accessible_hints()
        self.edit.setFocus()

    # ZH: 构建界面。 EN: Build the interface.
    def _build_ui(self) -> None:
        """ZH: 创建头部、搜索框、分组列表、工作台预览、状态与按钮。 EN: Create header, search box, grouped list, workbench preview, status and buttons."""
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.header = QFrame()
        self.header.setObjectName("themeHeader")
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(12, 7, 8, 7)
        hl.setSpacing(8)
        self.title_label = QLabel(_tr("msg.493a43b98cf7"))
        self.title_label.setObjectName("themeTitle")
        hl.addWidget(self.title_label)
        hl.addStretch(1)
        self.close_btn = QPushButton("×")
        self.close_btn.setObjectName("themeClose")
        self.close_btn.setAutoDefault(False)
        self.close_btn.setDefault(False)
        self.close_btn.setToolTip(_tr("ui.theme.close_tip"))
        self.close_btn.setAccessibleName(_tr("ui.theme.close_tip"))
        self.close_btn.clicked.connect(lambda checked=False: self.reject())
        hl.addWidget(self.close_btn)
        root.addWidget(self.header)
        body = QWidget()
        body.setObjectName("themeBody")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(10, 8, 10, 10)
        lay.setSpacing(6)
        self.hint_label = QLabel(_tr("ui.theme.picker.hint"))
        self.hint_label.setObjectName("themeHint")
        self.hint_label.setWordWrap(True)
        lay.addWidget(self.hint_label)
        self.edit = QLineEdit()
        self.edit.setObjectName("themeSearch")
        self.edit.setPlaceholderText(_tr("ui.theme.search_placeholder"))
        self.edit.setClearButtonEnabled(True)
        self.edit.setAccessibleName(_tr("ui.theme.search_placeholder"))
        self.edit.textChanged.connect(self._on_search_changed)
        self.edit.installEventFilter(self)
        lay.addWidget(self.edit)
        content = QWidget()
        content.setObjectName("themeContent")
        cl = QHBoxLayout(content)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(9)
        self.items = QListWidget()
        self.items.setObjectName("themeList")
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.items.setMouseTracking(True)
        self.items.viewport().setMouseTracking(True)
        self.items.setSelectionMode(QListWidget.SingleSelection)
        self.items.setUniformItemSizes(False)
        self.items.setMinimumWidth(300)
        self.items.setAccessibleName(_tr("msg.493a43b98cf7"))
        self.items.currentItemChanged.connect(self.preview)
        self.items.itemClicked.connect(self._on_item_clicked)
        self.items.itemActivated.connect(self._on_item_clicked)
        self.items.itemDoubleClicked.connect(self._on_item_clicked)
        self.items.itemEntered.connect(self._on_item_entered)
        self.items.installEventFilter(self)
        self.items.viewport().installEventFilter(self)
        cl.addWidget(self.items, 1)
        self.preview_card = QFrame()
        self.preview_card.setObjectName("themePreviewCard")
        self.preview_card.setMinimumWidth(440)
        pl = QVBoxLayout(self.preview_card)
        pl.setContentsMargins(8, 7, 8, 8)
        pl.setSpacing(5)
        self.preview_title = QLabel(_tr("ui.theme.preview.title"))
        self.preview_title.setObjectName("themePreviewTitle")
        self.preview_title.setAccessibleName(_tr("ui.theme.preview.title"))
        self.preview_title.setAccessibleDescription(_tr("ui.theme.picker.hint"))
        self.preview_title.setToolTip(_tr("ui.theme.picker.hint"))
        pl.addWidget(self.preview_title)
        self.preview_pane = WorkbenchPreview()
        self.preview_pane.sync_hint_accessibility(_tr("ui.theme.picker.hint"))
        pl.addWidget(self.preview_pane, 1)
        cl.addWidget(self.preview_card, 0)
        lay.addWidget(content, 1)
        self.status_label = QLabel("")
        self.status_label.setObjectName("themeStatus")
        self.status_label.setWordWrap(True)
        self.status_label.setMinimumHeight(18)
        lay.addWidget(self.status_label)
        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(7)
        self.cancel_btn = QPushButton(_tr("ui.theme.cancel"))
        self.cancel_btn.setObjectName("paletteButton")
        self.cancel_btn.setAutoDefault(False)
        self.cancel_btn.setDefault(False)
        self.cancel_btn.setToolTip(_tr("ui.theme.close_tip"))
        self.cancel_btn.clicked.connect(lambda checked=False: self.reject())
        actions.addWidget(self.cancel_btn)
        actions.addStretch(1)
        # ZH: 软件更新入口降为次级链接，与主按钮应用主题分开。
        # EN: Software updates stay a secondary link, separated from the primary Apply action.
        self.update_btn = QPushButton(_tr("ui.update.settings_entry"))
        self.update_btn.setObjectName("paletteButton")
        self.update_btn.setAutoDefault(False)
        self.update_btn.setDefault(False)
        self.update_btn.setToolTip(_tr("ui.update.chip.tip"))
        self.update_btn.setAccessibleName(_tr("ui.update.settings_entry"))
        self.update_btn.setAccessibleDescription(_tr("ui.update.trust.tip"))
        self.update_btn.clicked.connect(self._request_updates)
        actions.addWidget(self.update_btn)
        self.apply_btn = QPushButton(_tr("ui.theme.apply"))
        self.apply_btn.setObjectName("themeTry")
        self.apply_btn.setAutoDefault(False)
        self.apply_btn.setDefault(False)
        self.apply_btn.setToolTip(_tr("ui.theme.apply_same_tip"))
        self.apply_btn.setAccessibleName(_tr("ui.theme.apply"))
        self.apply_btn.clicked.connect(lambda checked=False: self.confirm())
        actions.addWidget(self.apply_btn)
        # ZH: 旧测试/工具仍可通过 try_btn 找到同一个“应用主题”主按钮；界面不再有“全窗试色”开关。 EN: Legacy tests/tools can still find the same primary Apply button through try_btn; the UI has no try-on switch.
        self.try_btn = self.apply_btn
        lay.addLayout(actions)
        root.addWidget(body, 1)
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(HOVER_DWELL_MS)
        self._hover_timer.timeout.connect(self._on_hover_timeout)
        self._key_timer = QTimer(self)
        self._key_timer.setSingleShot(True)
        self._key_timer.setInterval(KEY_COALESCE_MS)
        self._key_timer.timeout.connect(self._on_key_timeout)
        self.body = body
        self.content = content

    # ZH: 名称与搜索辅助。 EN: Name and search helpers.
    def _display_names(self, key: str):
        """ZH: 返回 (当前语言名称, 另一语言名称)；system 的第二项为解析后实际主题的另一语言名。 EN: Return (localized name, other-language name); for system the second is the resolved theme name in the other language."""
        en = _i18n.current_language() == "en-US"
        if key == SYSTEM_THEME_ID:
            primary = self.names.get(SYSTEM_THEME_ID, _tr("msg.2d270c77e6ef"))
            try:
                data = resolve(SYSTEM_THEME_ID, self._themes)
            except Exception:
                data = {}
            other = (data.get("name") if en else data.get("name_en")) or ""
            return primary, str(other)
        data = self._themes.get(key) or {}
        primary = (data.get("name_en") if en else data.get("name")) or self.names.get(key, key)
        other = (data.get("name") if en else data.get("name_en")) or key
        return str(primary), str(other)

    def _resolved_key(self, key: str) -> str:
        """ZH: 将 system 解析为当前系统偏好的具体主题键。 EN: Resolve system to the concrete theme key for the current system preference."""
        try:
            data = resolve(key, self._themes)
            return str(data.get("id", key)) if isinstance(data, dict) else key
        except Exception:
            return key

    def _preview_data(self, key: str):
        """ZH: 取预览数据与实际解析键。 EN: Get preview data and resolved concrete key."""
        try:
            data = resolve(key, self._themes)
        except Exception:
            data = {}
        resolved = str(data.get("id", key)) if isinstance(data, dict) else key
        return data if isinstance(data, dict) else {}, resolved

    def _search_blob(self, key: str) -> str:
        """ZH: 搜索匹配文本：中英名称、ID、分组名；system 还包含解析后的主题名。 EN: Search blob: both names, ID and group label; system also includes the resolved theme names."""
        primary, other = self._display_names(key)
        try:
            group = theme_group_label(self._group_of(key))
        except Exception:
            group = ""
        parts = [primary, other, key, group]
        if key == SYSTEM_THEME_ID:
            try:
                data = resolve(key, self._themes)
                parts += [str(data.get("name", "")), str(data.get("name_en", "")), str(data.get("id", ""))]
            except Exception:
                pass
        return " ".join(parts).casefold()

    def _group_of(self, key: str) -> str:
        """ZH: 返回主题在分组清单中的组键。 EN: Return the group key of a theme in the grouped list."""
        for group, members in theme_groups(self._themes):
            if key in members:
                return group
        return "light"

    # ZH: 列表刷新与预览。 EN: List refresh and preview.
    def _make_group_item(self, group: str) -> QListWidgetItem:
        """ZH: 创建不可选的分组标题项。 EN: Create a non-selectable group header item."""
        it = QListWidgetItem()
        it.setFlags(Qt.NoItemFlags)
        it.setData(Qt.UserRole, None)
        it.setSizeHint(QSize(0, 27))
        label = QLabel(theme_group_label(group))
        label.setObjectName("themeGroup")
        label.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        return it, label

    def _make_theme_item(self, key: str) -> tuple:
        """ZH: 创建可选主题项与其行控件。 EN: Create a selectable theme item and its row widget."""
        primary, other = self._display_names(key)
        it = QListWidgetItem()
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable)
        it.setData(Qt.UserRole, key)
        it.setToolTip(primary + (" / " + other if other else ""))
        it.setSizeHint(QSize(0, 54))
        data, resolved = self._preview_data(key)
        alt = None
        if key == SYSTEM_THEME_ID:
            try:
                # ZH: 跟随系统缩略图左侧浅色纸张、右侧深色石墨；预览数据本身按系统偏好解析。 EN: System thumbnail splits paper (light) and graphite (dark); preview data itself resolves by system preference.
                data = resolve("paper", self._themes)
                alt = resolve("graphite", self._themes)
            except Exception:
                alt = None
        row = ThemeRow(key, data, primary, other, alt_data=alt, swatch_size=(58, 38) if not self._compact else (44, 30))
        row.setMinimumHeight(46 if self._compact else 52)
        return it, row

    def _on_search_changed(self, s):
        """ZH: 搜索文本变化：过滤候选；若正在试色则先按取消流程反向还原原主题，再更新面板候选。 EN: Search text change: rebuild candidates and, if previewing, reverse back to the original before updating the panel candidate."""
        self.filter(s)

    def _set_preview_panel(self, key: str) -> None:
        data, resolved = self._preview_data(key)
        try:
            self.preview_pane.set_theme(key, data, resolved)
        except Exception:
            pass

    def _select_row_only(self, key: str) -> None:
        row = self._preview_rows.get(key)
        self.items.blockSignals(True)
        try:
            if row is not None:
                self.items.setCurrentItem(row)
                self.items.scrollToItem(row)
            else:
                self.items.setCurrentItem(None)
                self.items.clearSelection()
        finally:
            self.items.blockSignals(False)

    def _cancel_preview_to_origin(self, *, reset_panel: bool = True) -> None:
        """ZH: 取消试色并反向恢复原主题；不写设置，重置锁定与待触发悬停。 EN: Cancel the preview and reverse-restore the original mode; never writes settings and clears locks/pending hover."""
        was_previewing = bool(self._previewing or self._locked_key is not None or self._trial_key is not None)
        self.hover_stop()
        try:
            self._key_timer.stop()
        except Exception:
            pass
        self._key_pending_key = None
        self._locked_key = None
        self._previewing = False
        self._trial_key = None
        self._error_message = ""
        if was_previewing:
            self.preview_cancel_requested = True
            try:
                handler = getattr(self.win, "_cancel_theme_preview", None)
                if callable(handler):
                    handler(self.current)
                elif hasattr(self.win, "_apply_theme") and getattr(self.win, "theme_id", self.current) != self.current:
                    self.win._apply_theme(self.current, persist=False)
            except Exception:
                pass
        self._preview_key = self.current
        if reset_panel:
            self._select_row_only(self.current)
            self._set_preview_panel(self.current)
        self._refresh_marks()
        self._update_try_button()
        self._update_status()

    def _on_item_clicked(self, item):
        """ZH: 单击候选立即预览并锁定；双击/激活也只锁定，不绕过确认。 EN: Single click previews and locks immediately; double-click/activation only locks and never bypasses confirmation."""
        if self._closing or self._committed:
            return
        if not isinstance(item, QListWidgetItem):
            item = self.items.currentItem()
        key = item.data(Qt.UserRole) if isinstance(item, QListWidgetItem) else None
        if not key:
            return
        self._apply_candidate(str(key), lock=True)

    def _apply_candidate(self, key: str, *, lock: bool = False) -> bool:
        """ZH: 把候选真正揭到工作台（不落盘）；key 等于原主题时走反向取消，已锁定且重复点击不重启过渡。 EN: Reveal the candidate on the workbench without persisting; choosing the original cancels in reverse and repeated activation of a locked row never restarts the transition."""
        if self._closing or self._committed or key not in self.names:
            return False
        self.hover_stop()
        try:
            self._key_timer.stop()
        except Exception:
            pass
        self._key_pending_key = None
        if key == self.current:
            if self._previewing or self._locked_key is not None or self._trial_key is not None:
                self._cancel_preview_to_origin()
            else:
                self._preview_key = self.current
                self._locked_key = self.current if lock else None
                self._select_row_only(self.current)
                self._set_preview_panel(self.current)
                self._refresh_marks()
                self._update_try_button()
                self._update_status()
            return True
        displayed = getattr(self.win, "theme_id", None)
        if self._previewing and self._preview_key == key and (displayed is None or displayed == key):
            if lock:
                self._locked_key = key
            self._refresh_marks()
            self._update_try_button()
            self._update_status()
            return True
        self._locked_key = key if lock else None
        self._preview_key = key
        self._no_match = False
        self._error_message = ""
        self._select_row_only(key)
        self._set_preview_panel(key)
        self._previewing = True
        self._trial_key = key
        self.preview_cancel_requested = False
        self._ime_until = 0.0
        error = ""
        try:
            handler = getattr(self.win, "_preview_theme_candidate", None)
            if callable(handler):
                summary = handler(key, origin_key=self.current) or {}
                if not summary.get("applied", False):
                    error = str(summary.get("error") or summary.get("reason") or _tr("ui.theme.preview_failed"))
            elif hasattr(self.win, "_apply_theme"):
                self.win._apply_theme(key, persist=False)
            else:
                error = _tr("ui.theme.preview_failed")
        except Exception as exc:
            error = type(exc).__name__ + ": " + str(exc)
        if error:
            self._error_message = error
            self._previewing = False
            self._trial_key = None
        self._refresh_marks()
        self._update_try_button()
        self._update_status()
        return not error

    def filter(self, s):
        """ZH: 按名称/ID/分组筛选并重建列表；筛选改变时撤销未确认的试色，无匹配则候选与面板回到原主题并禁用应用。 EN: Filter by name/ID/group and rebuild the list; changing the filter cancels an uncommitted preview, and an empty match set resets candidate/panel to the original and disables Apply."""
        query = str(s or "").strip().casefold()
        self.hover_stop()
        try:
            self._key_timer.stop()
        except Exception:
            pass
        self._key_pending_key = None
        if self._ready and (self._previewing or self._locked_key is not None or self._trial_key is not None):
            self._cancel_preview_to_origin(reset_panel=False)
        self._locked_key = None
        self._previewing = False
        self._trial_key = None
        self._error_message = ""
        self._rows = []
        self._preview_rows = {}
        self.items.blockSignals(True)
        self.items.clear()
        matched = []
        for group, members in theme_groups(self._themes):
            hits = [key for key in members if not query or query in self._search_blob(key)]
            if not hits:
                continue
            item, label = self._make_group_item(group)
            self.items.addItem(item)
            self.items.setItemWidget(item, label)
            for key in hits:
                item, row = self._make_theme_item(key)
                self.items.addItem(item)
                self.items.setItemWidget(item, row)
                self._rows.append(row)
                self._preview_rows[key] = item
                matched.append(key)
        self.items.blockSignals(False)
        if matched:
            self._no_match = False
            if not query and self.current in matched:
                target = self.current
            else:
                target = matched[0]
            self._preview_key = target
            self._select_row_only(target)
            self._set_preview_panel(target)
        else:
            self._no_match = True
            self._preview_key = self.current
            self.items.blockSignals(True)
            try:
                self.items.setCurrentItem(None)
                self.items.clearSelection()
            finally:
                self.items.blockSignals(False)
            self._set_preview_panel(self.current)
        self._refresh_marks()
        self._update_try_button()
        self._update_status()

    def preview(self, item, prev=None):
        """ZH: 列表当前项变化只更新面板候选与状态，不套整窗；真正揭色由悬停停留、单击或方向键锁定触发。 EN: Current-item changes update only the panel candidate and status, never the whole window; actual reveals are triggered by hover dwell, click, or coalesced arrow keys."""
        if item is None or not isinstance(item, QListWidgetItem):
            return
        key = item.data(Qt.UserRole)
        if not key or key not in self.names:
            return
        self._preview_key = str(key)
        self._set_preview_panel(self._preview_key)
        self._refresh_marks()
        self._update_try_button()
        self._update_status()

    def _refresh_marks(self) -> None:
        """ZH: 刷新每行的已保存勾选与候选/预览标记。 EN: Refresh each row saved check and candidate/preview marker."""
        for i in range(self.items.count()):
            it = self.items.item(i)
            key = it.data(Qt.UserRole) if it is not None else None
            row = self.items.itemWidget(it) if it is not None else None
            if isinstance(row, ThemeRow) and key:
                row.set_state(key == self.current, key == self._preview_key and key != self.current)

    def _display_for(self, key: str) -> str:
        """ZH: 状态行显示的本地化名称（system 附带当前解析主题）。 EN: Localized name for the status line (system includes the resolved theme)."""
        primary, _other = self._display_names(key)
        if key == SYSTEM_THEME_ID:
            resolved = self._resolved_key(key)
            data = self._themes.get(resolved) or {}
            en = _i18n.current_language() == "en-US"
            rname = (data.get("name_en") if en else data.get("name")) or resolved
            return primary + " · " + _tr("ui.theme.system_current", _0=rname)
        return primary

    def _update_status(self) -> None:
        """ZH: 底部状态明确显示当前已保存主题与界面预览候选，以及保存失败原因。 EN: Bottom status clearly shows the saved original, the displayed preview candidate, and any save failure."""
        if self._no_match:
            self.status_label.setText(_tr("ui.theme.no_match"))
            return
        applied_name = self._display_for(self.current)
        preview_name = self._display_for(self._preview_key)
        if self._preview_key and self._preview_key != self.current:
            text = _tr("ui.theme.status.preview", _0=applied_name, _1=preview_name)
        else:
            text = _tr("ui.theme.status.current", _0=applied_name)
        if self._error_message:
            text = _tr("ui.theme.save_failed", _0=self._error_message) + " · " + text
        self.status_label.setText(text)

    def _update_try_button(self) -> None:
        """ZH: 应用按钮仅在界面候选不同于已保存模式时可用，并明确目标；不保存不变更。 EN: Apply is enabled only when the displayed candidate differs from the saved mode and names its target; nothing is saved by merely displaying."""
        available = bool(self._preview_key) and self._preview_key != self.current and not self._no_match
        target = self._display_for(self._preview_key) if self._preview_key else ""
        btn = getattr(self, "apply_btn", None) or getattr(self, "try_btn", None)
        if btn is None:
            return
        btn.setText(_tr("ui.theme.apply"))
        btn.setEnabled(bool(available))
        btn.setToolTip((_tr("ui.theme.apply_tip") + " · " + target) if available else _tr("ui.theme.apply_same_tip"))
        btn.setAccessibleName(_tr("ui.theme.apply") + ((" · " + target) if target else ""))
        btn.setProperty("trial", bool(self._previewing))

    def preview_key(self) -> str:
        """ZH: 当前面板预览主题键（测试/取证用）。 EN: Current panel preview theme key (for tests/evidence)."""
        return str(self._preview_key or "")

    def trial_key(self) -> str:
        """ZH: 当前临时套用全窗的主题键，未试色时为 None（测试/取证用）。 EN: Theme key temporarily applied to the window, or None (for tests/evidence)."""
        return None if self._trial_key is None else str(self._trial_key)

    def is_trial_active(self) -> bool:
        """ZH: 是否正在全窗试色。 EN: Whether whole-window try-on is active."""
        return self._trial_key is not None

    def is_compact(self) -> bool:
        """ZH: 当前是否处于紧凑布局（测试/取证用）。 EN: Whether the compact layout is active (for tests/evidence)."""
        return bool(self._compact)

    def compact_minimum(self) -> QSize:
        """ZH: 紧凑布局真实最小尺寸（测试/取证用）。 EN: Real compact-layout minimum size (for tests/evidence)."""
        return QSize(self._compact_min)

    def wide_layout_minimum(self) -> QSize:
        """ZH: 宽窗布局真实最小尺寸（测试/取证用）。 EN: Real wide-layout minimum size (for tests/evidence)."""
        return QSize(self._wide_min)

    # ZH: 试色取消与确认。 EN: Preview cancel and confirmation.
    def _toggle_try_on(self):
        """ZH: 兼容旧调用：在当前候选上锁并试色，不落盘；不再有独立“全窗试色”开关。 EN: Legacy helper: lock and preview the current candidate without persisting; there is no separate Try-on switch."""
        if self._closing or self._committed:
            return
        key = self._preview_key
        if key and key != self.current:
            self._apply_candidate(str(key), lock=True)

    def _restore_original(self) -> None:
        """ZH: 取消试色并反向恢复打开时的原主题（含 system），不写设置。 EN: Cancel any preview and reverse-restore the original mode from open (including system) without writing settings."""
        self._cancel_preview_to_origin()

    def _reset_preview_to_current(self) -> None:
        """ZH: 失焦/取消时撤销试色并把面板候选与列表选择还原为已保存主题。 EN: Cancel any preview on focus loss/cancel and reset panel candidate/list selection to the saved theme."""
        self._cancel_preview_to_origin()

    def _on_deactivated(self) -> None:
        """ZH: 窗口失焦：撤销待触发悬停并反向还原试色与原选择，面板保持打开；子控件焦点与输入法候选窗不触发。 EN: Window deactivation cancels pending hover and reverse-restores preview and selection, keeping the panel open; child focus and IME windows do not trigger it."""
        if self._committed or self._closing or not self.isVisible():
            return
        self._reset_preview_to_current()
        self._error_message = ""
        self._update_status()

    def _request_updates(self):
        """ZH: 取消试色（反向还原）并关闭选择器，再请求主窗口打开同一个软件更新流程。 EN: Cancel preview (reverse restore), close the picker and request the single software-update flow."""
        if self._committed:
            self.update_requested = True
            self.choice = None
            return
        if not self._closing:
            self._closing = True
            self._cancel_preview_to_origin()
        self.update_requested = True
        self.choice = None
        self.preview_cancel_requested = True
        self.hover_stop()
        self.accept()

    def confirm(self, *a):
        """ZH: 仅确认界面显示的候选：主窗口只写一次设置并结束同一过渡；写入失败保持打开可重试，不误报已保存。 EN: Commit only the candidate shown by the picker: the window persists once and finishes the same transition; write failures keep it open for retry and never claim success."""
        if self._committed or self._closing:
            return False
        key = str(self._preview_key or "")
        if not key or key not in self.names:
            return False
        if key == self.current and not self._previewing:
            # ZH: 原主题已经显示：不播放空动画，主按钮禁用。 EN: Original already shown: no empty animation and Apply is disabled.
            self._update_try_button()
            self._update_status()
            return False
        self.hover_stop()
        try:
            self._key_timer.stop()
        except Exception:
            pass
        self._key_pending_key = None
        handler = getattr(self.win, "_commit_theme_choice", None)
        if callable(handler):
            try:
                ok, msg = handler(key)
            except Exception as exc:
                ok, msg = False, type(exc).__name__ + ": " + str(exc)
            if not ok:
                self._error_message = str(msg or _tr("ui.theme.preview_failed"))
                self._update_try_button()
                self._update_status()
                return False
            self.window_committed = True
        self._committed = True
        self._closing = True
        self.choice = key
        self.commit_count += 1
        self._error_message = ""
        self.accept()
        return True

    def hover_stop(self) -> None:
        """ZH: 停止悬停计时器（不改变已经显示的预览）。 EN: Stop the hover dwell timer without changing an already shown preview."""
        try:
            self._hover_timer.stop()
        except Exception:
            pass
        self._hover_key = None

    def _hover_arm(self, item) -> None:
        """ZH: 鼠标实际停在候选行才开始 250 ms 停留；已锁定、已显示或分组标题不启动。 EN: Arm the 250 ms dwell only for a row under a real mouse; locked, already-shown and header rows do not start it."""
        if self._closing or self._committed or self._locked_key is not None:
            self.hover_stop()
            return
        if not isinstance(item, QListWidgetItem):
            self.hover_stop()
            return
        key = item.data(Qt.UserRole)
        if not key:
            self.hover_stop()
            return
        key = str(key)
        if key == self._preview_key and (self._previewing or key == self.current):
            self.hover_stop()
            return
        if self._hover_key == key and self._hover_timer.isActive():
            return
        self._hover_key = key
        self._hover_timer.start()

    def _on_viewport_mouse_move(self, event) -> None:
        """ZH: 只有真实鼠标在候选列表内移动才武装悬停；程序重排/滚轮后的合成移动不会触发。 EN: Only a real mouse move inside the candidate list arms hover; synthetic moves after reflow/wheel never do."""
        try:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        except Exception:
            return
        self._mouse_over_list = True
        if time.monotonic() < self._hover_suppress_until:
            return
        point = (int(pos.x()), int(pos.y()))
        if self._last_mouse_pos == point:
            return
        self._last_mouse_pos = point
        item = self.items.itemAt(pos)
        self._hover_arm(item)

    def _on_item_entered(self, item):
        """ZH: 列表项进入事件只作为鼠标移动的补充；没有真实鼠标在列表内时不武装悬停。 EN: Item-entered supplements real mouse movement; it never arms hover without a real pointer inside the list."""
        if not self._mouse_over_list:
            return
        if time.monotonic() < self._hover_suppress_until:
            return
        self._hover_arm(item)

    def _on_hover_timeout(self) -> None:
        """ZH: 停留到点后试色并显示候选；锁定或鼠标已离开则不抢占。 EN: After the dwell reveal the candidate; a locked row or a pointer outside the list is never overridden."""
        key = self._hover_key
        self._hover_key = None
        if not key or self._locked_key is not None or not self._mouse_over_list:
            return
        if not self.isVisible() or self._committed or self._closing:
            return
        item = self._preview_rows.get(key)
        if item is not None:
            self._apply_candidate(str(key), lock=False)

    def _on_key_timeout(self) -> None:
        """ZH: 方向键短暂合并结束：锁定并预览最后停留的一项。 EN: End of arrow-key coalescing: lock and preview the last row."""
        key = self._key_pending_key
        self._key_pending_key = None
        if not key or self._closing or self._committed or not self.isVisible():
            return
        if self._preview_rows.get(key) is not None:
            self._apply_candidate(str(key), lock=True)

    # ZH: 键盘与窗口事件。 EN: Keyboard and window events.
    def _move_selection(self, delta: int) -> bool:
        """ZH: 方向键只移动选择；短暂合并重复按键后由定时器锁定并预览最后一项，避免逐项连环揭色。 EN: Arrow keys only move selection; a short coalescing timer locks and previews the final row, avoiding a reveal for every intermediate key."""
        rows = [self.items.item(i) for i in range(self.items.count()) if self.items.item(i).data(Qt.UserRole)]
        if not rows:
            return False
        current = self.items.currentItem()
        idx = rows.index(current) if current in rows else -1
        target = rows[(idx + int(delta)) % len(rows)]
        self.items.blockSignals(True)
        try:
            self.items.setCurrentItem(target)
            self.items.scrollToItem(target)
        finally:
            self.items.blockSignals(False)
        key = target.data(Qt.UserRole)
        if key:
            self._key_pending_key = str(key)
            self._key_timer.start()
        return True

    def eventFilter(self, obj, e):
        """ZH: 搜索框/列表的上下键、Enter、Esc，输入法事件保护，真实鼠标移动/离开/滚轮与悬停停留控制。 EN: Up/Down/Enter/Esc for search and list, IME guard, and real mouse move/leave/wheel hover control."""
        try:
            etype = e.type()
            if obj is self.edit:
                if etype == QEvent.InputMethod:
                    self._ime_until = time.monotonic() + 0.18
                    return False
                if etype == QEvent.KeyPress:
                    if e.key() in (Qt.Key_Up, Qt.Key_Down):
                        self._move_selection(1 if e.key() == Qt.Key_Down else -1)
                        return True
                    if e.key() == Qt.Key_Escape:
                        self.reject()
                        return True
                    if e.key() in (Qt.Key_Return, Qt.Key_Enter):
                        if time.monotonic() < self._ime_until:
                            return True
                        self.confirm()
                        return True
            if obj is self.items and etype == QEvent.KeyPress:
                if e.key() in (Qt.Key_Up, Qt.Key_Down):
                    self._move_selection(1 if e.key() == Qt.Key_Down else -1)
                    return True
                if e.key() in (Qt.Key_Return, Qt.Key_Enter):
                    self.confirm()
                    return True
                if e.key() == Qt.Key_Escape:
                    self.reject()
                    return True
            if obj is self.items.viewport():
                if etype == QEvent.MouseButtonDblClick:
                    # ZH: 双击也只锁定并预览，绝不提交确认；拦截后也避免列表默认激活绕过。 EN: Double-click only locks/previews and never commits; consuming it also stops default activation from bypassing confirmation.
                    try:
                        pos = e.position().toPoint() if hasattr(e, "position") else e.pos()
                        item = self.items.itemAt(pos)
                    except Exception:
                        item = None
                    if item is not None:
                        self._on_item_clicked(item)
                    return True
                if etype == QEvent.MouseMove:
                    self._on_viewport_mouse_move(e)
                elif etype == QEvent.Enter:
                    self._mouse_over_list = True
                elif etype == QEvent.Leave:
                    self._mouse_over_list = False
                    self._last_mouse_pos = None
                    self.hover_stop()
                elif etype == QEvent.Wheel:
                    self.hover_stop()
                    self._hover_suppress_until = time.monotonic() + 0.25
                    self._last_mouse_pos = None
            elif obj is self.items and etype == QEvent.Wheel:
                self.hover_stop()
                self._hover_suppress_until = time.monotonic() + 0.25
                self._last_mouse_pos = None
        except Exception:
            pass
        return super().eventFilter(obj, e)

    def keyPressEvent(self, e):
        """ZH: 对话框级 Esc 取消、Enter 确认一次；方向键同样合并选择候选。 EN: Dialog-level Esc cancels and Enter confirms once; arrows also coalesce candidate selection."""
        if e.key() == Qt.Key_Escape:
            self.reject()
            return
        if e.key() in (Qt.Key_Up, Qt.Key_Down):
            self._move_selection(1 if e.key() == Qt.Key_Down else -1)
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self.confirm():
                return
            return
        super().keyPressEvent(e)

    def event(self, e):
        """ZH: 监听窗口失焦/激活以取消试色并还原选择。 EN: Watch window deactivation/activation to cancel try-on and restore the selection."""
        try:
            if e.type() == QEvent.WindowDeactivate:
                self._on_deactivated()
            elif e.type() == QEvent.WindowActivate:
                self._was_active = True
            elif e.type() == QEvent.ActivationChange and self._was_active and not self.isActiveWindow():
                self._on_deactivated()
        except Exception:
            pass
        return super().event(e)

    def _begin_cancel(self) -> None:
        """ZH: 取消流程只启动一次：撤销悬停并反向还原原主题，不写设置。 EN: Start the cancel flow once: drop pending hover and reverse-restore the original, never writing settings."""
        if self._committed or self._closing:
            return
        self._closing = True
        self._cancel_preview_to_origin()
        self._error_message = ""
        self._update_status()

    def reject(self):
        """ZH: 取消/关闭/Esc：与失焦、转更新同一取消流程，反向揭回原主题后关闭，不写设置。 EN: Cancel/close/Esc: same cancel flow as focus loss and updates, reverse-revealing the original before closing without writing settings."""
        self._begin_cancel()
        self.choice = None if not self._committed else self.choice
        self.hover_stop()
        try:
            self._key_timer.stop()
        except Exception:
            pass
        super().reject()

    def closeEvent(self, e):
        """ZH: 窗口关闭按钮/Alt+F4：与取消一致地反向还原，不保存预览。 EN: Window close button/Alt+F4: reverse-restore exactly like cancel and never save the preview."""
        self._begin_cancel()
        self.choice = None if not self._committed else self.choice
        self.hover_stop()
        try:
            self._key_timer.stop()
        except Exception:
            pass
        super().closeEvent(e)

    def resizeEvent(self, e):
        """ZH: 尺寸变化时在双栏预览与窄屏紧凑列表之间切换。 EN: Switch between two-column preview and narrow compact list on resize."""
        super().resizeEvent(e)
        self._apply_compact_layout()

    def _apply_compact_layout(self) -> None:
        """ZH: 宽度小于 780 逻辑像素时隐藏大预览并应用紧凑最小尺寸；宽窗时恢复预览并按布局真实最小高度兜底，保证单次动态缩放可跨过阈值。 EN: Below 780 logical pixels hide the large preview and apply compact minimums; in wide mode restore it and guard the real layout minimum height so a single dynamic resize can cross the threshold."""
        compact = self.width() < COMPACT_WIDTH
        if compact != self._compact or self.preview_card.isHidden() != compact:
            self._compact = compact
            self._set_layout_mode(compact)
        cmin = self._compact_min if self._compact_min.width() > 0 and self._compact_min.height() > 0 else QSize(240, 232)
        if not compact:
            self._refresh_wide_minimum()
        wmin = self._wide_min if self._wide_min.width() > 0 and self._wide_min.height() > 0 else QSize(WIDE_MIN_WIDTH_FALLBACK, WIDE_MIN_HEIGHT_FALLBACK)
        # ZH: 显式最小尺寸始终取紧凑下限，避免宽窗 769 下限拦截缩窄；宽窗的最小高度在下面用 resize 兜底。
        # EN: Explicit minimum size always uses the compact floor so the 769 wide floor cannot block narrowing; wide minimum height is enforced by resize below.
        self.setMinimumSize(cmin.width(), cmin.height())
        target_w = max(self.width(), cmin.width())
        target_h = max(self.height(), cmin.height())
        if not compact:
            target_w = max(target_w, wmin.width())
            target_h = max(target_h, wmin.height())
        if target_w != self.width() or target_h != self.height():
            self.resize(target_w, target_h)

    def _set_layout_mode(self, compact: bool) -> None:
        """ZH: 应用紧凑/宽窗布局：预览卡片、列表最小宽度与行缩略图尺寸。 EN: Apply compact/wide layout: preview card, list minimum width and row swatches."""
        self.preview_card.setVisible(not compact)
        self.items.setMinimumWidth(0 if compact else 300)
        for row in list(self._rows):
            try:
                row.set_swatch_size((44, 30) if compact else (58, 38))
                row.setMinimumHeight(46 if compact else 52)
            except Exception:
                pass

    def _measure_layout_mode(self, compact: bool) -> QSize:
        """ZH: 在指定模式下激活布局并取真实最小尺寸（含顶部可换行 hint 与底部动作行）。 EN: Activate the layout in the given mode and read its real minimum size (including the wrapped top hint and action row)."""
        self._set_layout_mode(compact)
        lay = self.layout()
        if lay is not None:
            lay.activate()
        hint = self.minimumSizeHint()
        lay_min = lay.minimumSize() if lay is not None else QSize(0, 0)
        return QSize(max(1, hint.width(), lay_min.width()), max(1, hint.height(), lay_min.height()))

    def _measure_layout_minimums(self) -> None:
        """ZH: 记录紧凑/宽窗两种真实最小尺寸；窗口最小宽度只取紧凑下限，使宽窗能一步缩入紧凑模式。 EN: Record real compact/wide minimum sizes; the window minimum width only uses the compact floor so a wide window can shrink into compact mode in one step."""
        self._compact_min = self._measure_layout_mode(True)
        self._set_layout_mode(False)
        self._refresh_wide_minimum()
        self._compact = False
        self._layout_lang = _i18n.current_language()

    def _wide_minimum_width(self) -> int:
        """ZH: 宽窗布局最小宽度 = 列表最小宽 + 间距 + 预览卡片最小宽 + 正文左右边距（与布局组件保持一致）。 EN: Wide-layout minimum width = list minimum + spacing + preview-card minimum + body horizontal margins (derived from the live layout components)."""
        try:
            lay = self.content.layout()
            spacing = int(lay.spacing()) if lay is not None else 9
            body_lay = self.body.layout()
            margins = body_lay.contentsMargins() if body_lay is not None else None
            margins_w = int(margins.left() + margins.right()) if margins is not None else 20
            total = int(self.items.minimumWidth()) + spacing + int(self.preview_card.minimumWidth()) + margins_w
            return max(total, int(self._compact_min.width()) if self._compact_min.width() > 0 else 0)
        except Exception:
            return WIDE_MIN_WIDTH_FALLBACK

    def _refresh_wide_minimum(self) -> None:
        """ZH: 更新宽窗真实最小尺寸：宽度由布局组件求和，高度在窗口显示后取布局真实最小高度并保留保守下限。 EN: Refresh the real wide minimum: width is derived from layout components; height uses the real layout minimum once shown and keeps a conservative floor."""
        width = self._wide_minimum_width()
        height = WIDE_MIN_HEIGHT_FALLBACK
        try:
            hint = self.minimumSizeHint()
            if self.isVisible():
                height = max(height, int(hint.height()))
            elif self._wide_min.height() > 0:
                height = max(height, int(self._wide_min.height()))
        except Exception:
            pass
        self._wide_min = QSize(max(1, width), max(1, height))

    def _sync_accessible_hints(self) -> None:
        """ZH: 同步顶部可换行 hint 与预览标题/控件的完整 tooltip 与无障碍描述。 EN: Keep the wrapped top hint and the preview title/widget complete tooltip and accessible description in sync."""
        hint = _tr("ui.theme.picker.hint")
        title = _tr("ui.theme.preview.title")
        self.hint_label.setText(hint)
        self.hint_label.setAccessibleDescription(hint)
        self.preview_title.setText(title)
        self.preview_title.setAccessibleName(title)
        self.preview_title.setAccessibleDescription(hint)
        self.preview_title.setToolTip(hint)
        self.preview_pane.sync_hint_accessibility(hint)

    def done(self, r):
        """ZH: accept/reject/close/转更新统一收尾：先停止悬停与按键合并计时再结束对话框。 EN: Unified close finalization for accept/reject/close/update handoff: stop hover and key-coalescing timers before ending the dialog."""
        self.hover_stop()
        try:
            self._key_timer.stop()
        except Exception:
            pass
        super().done(r)

    def hideEvent(self, e):
        """ZH: 隐藏时停止悬停计时，避免关闭后残留延迟预览。 EN: Stop the hover timer on hide so no delayed preview remains after closing."""
        self.hover_stop()
        super().hideEvent(e)

    def _position_near_host(self) -> None:
        """ZH: 将浮层放在宿主窗口上方居中，并限制在可用屏幕内；尺寸与紧凑阈值保持原布局。 EN: Place the floating picker near the top centre of the host, clamped to the available screen; size and compact thresholds stay unchanged."""
        host = self.parentWidget()
        if host is None:
            return
        try:
            origin = host.mapToGlobal(QPoint(0, 0))
            x = origin.x() + max(0, (host.width() - self.width()) // 2)
            y = origin.y() + min(56, max(8, host.height() // 10))
            screen = QGuiApplication.screenAt(QPoint(x, y)) or QGuiApplication.primaryScreen()
            if screen is not None:
                av = screen.availableGeometry()
                x = max(av.left() + 8, min(x, av.right() - self.width() - 8))
                y = max(av.top() + 8, min(y, av.bottom() - self.height() - 8))
            self.move(x, y)
        except Exception:
            pass

    def showEvent(self, e):
        """ZH: 首次显示时刷新语言相关最小尺寸/完整提示与紧凑布局，放到宿主上方，并把焦点放到搜索框（不自动试色）。 EN: On first show refresh language-dependent minimums/complete hints and compact layout, place near the host top, and focus the search box without auto-previewing."""
        super().showEvent(e)
        if not self._minima_ready or self._layout_lang != _i18n.current_language():
            self._measure_layout_minimums()
            self._minima_ready = True
        self._sync_accessible_hints()
        self._apply_compact_layout()
        try:
            self._position_near_host()
            self.edit.setFocus()
        except Exception:
            pass
