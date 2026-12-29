"ZH: 工作台的主题数据、语义颜色和 Qt 样式表。\n\n颜色仅来自 JSON 主题文件；测量颜色图保持不变\n独立于应用程序主题固定。\n\nEN: Theme data, semantic colours and Qt stylesheet for the workbench.\n\nColours come only from the JSON theme files; the measurement colormap stays\nfixed independently of the application theme."
from __future__ import annotations
from ..i18n import tr as _tr

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .. import resources

from ..theme_contract import (BUILTIN_THEME_COUNT, BUILTIN_THEME_GROUPS, BUILTIN_THEME_IDS,
                              COLOR_KEYS, SYSTEM_THEME_ID, group_for, is_high_contrast_kind)

ICONS = {
    "logo": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    "devices": "M3 4h14v12H3zM8 16v4M4 20h8M20 9h2v12h-7v-3",
    "palette": "M12 3a9 9 0 1 0 0 18c4 0-2-6 3-6h3c6 0 4-12-6-12zM7 11h.5M10 7.5h.5M15 7.5h.5M18 11h.5",
    "log": "M3 4h18v16H3zM6 9l3 3-3 3M12 15h5",
    "wave": "M2 12h5l3-8 4 16 3-8h5",
    "search": "M16 16l5 5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0",
    "map": "M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16M15 5v16",
    "play": "M7 4l13 8-13 8z",
    "pause": "M8 5v14M16 5v14",
    "stop": "M6 6h12v12H6z",
    "stop_all": "M5 5h8v8H5zM11 11h8v8h-8z",
    "record": "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16z",
    "reset": "M4 4v6h6M4 10a8.2 8.2 0 1 1 1 7",
    "panel": "M3 4h18v16H3zM10 4v16",
    "help": "M9 9a3 3 0 1 1 5 2c-2 1-2 1-2 3M12 17v1",
    "temp": "M12 3v11a4 4 0 1 0 0 8a4 4 0 0 0 0-8z",
    "folder": "M3 6h7l2 2h9v11H3z",
    "download": "M12 3v12M7 10l5 5 5-5M4 20h16",
    "refresh": "M20 11a8 8 0 1 0 2 5M20 4v7h-7",
    "check": "M4 12l5 5L20 6",
    "chip": "M7 7h10v10H7z M9 2v3 M15 2v3 M9 19v3 M15 19v3 M2 9h3 M2 15h3 M19 9h3 M19 15h3",
    "shield": "M12 3l8 3v6c0 5-4 8-8 9-4-1-8-4-8-9V6z",
    "calib": "M4 19l4-4M7 12l5 5M13 4l7 7-9 5-3-3z",
    "records": "M5 3h14v18H5zM8 7h8M8 11h8M8 15h5",
    "settings": "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM12 2v3M12 19v3M2 12h3M19 12h3",
    "chevron": "M8 5l6 7-6 7",
    "chevron_left": "M16 5l-6 7 6 7",
    "chevron_right": "M8 5l6 7-6 7",
    "more": "M4 12h2M11 12h2M18 12h2",
    "pin": "M9 3h6l-1 6 4 3v2h-5v7l-1 1-1-1v-7H6v-2l4-3z",
    "arrow": "M4 12h16M13 5l7 7-7 7",
    "close": "M5 5l14 14M19 5L5 19",
    "extensions": "M4 4h6v6H4zM4 14h6v6H4zM14 4h6v6h-6zM17 13v8M13 17h8",
}


def icon(name, color, size=64):
    path = ICONS.get(name, ICONS["logo"])
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{path}" fill="none" stroke="{color}" stroke-width="1.8" '
           f'stroke-linejoin="round" stroke-linecap="round"/></svg>')
    pix = QPixmap(size, size)
    pix.fill(Qt.transparent)
    paint = QPainter(pix)
    QSvgRenderer(svg.encode()).render(paint)
    paint.end()
    return QIcon(pix)


STOPS = ["#35286D", "#305398", "#177DA3", "#22A79A", "#69C781", "#CDE567", "#FFF3A1"]


def shade(x):
    from PySide6.QtGui import QColor
    f = min(1, max(0, x)) * (len(STOPS) - 1)
    k = min(int(f), len(STOPS) - 2)
    a, b = QColor(STOPS[k]), QColor(STOPS[k + 1])
    return QColor(*(round(a.getRgb()[i] + (b.getRgb()[i] - a.getRgb()[i]) * (f - k)) for i in range(3)))


def _mix_hex(a, b, t):
    # ZH: 按比例混合两个主题颜色，用于派生输入框/提示框边框，保证所有主题都有可辨识边界。 
    # EN: Blend two theme colours for derived input/tooltip borders so every theme keeps a discernible edge.
    def _rgb(value):
        text = str(value or "").lstrip("#")
        if len(text) == 3:
            text = "".join(ch * 2 for ch in text)
        if len(text) != 6:
            return None
        try:
            return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
        except Exception:
            return None
    ra, rb = _rgb(a), _rgb(b)
    if ra is None or rb is None:
        return a
    return "#%02x%02x%02x" % tuple(round(ra[i] + (rb[i] - ra[i]) * t) for i in range(3))


def _rgb_tuple(value):
    """ZH: 解析 #RRGGBB 为 0-255 三元组；无效返回 None。 EN: Parse #RRGGBB into an RGB 0-255 tuple; None when invalid."""
    text = str(value or "").lstrip("#")
    if len(text) == 3:
        text = "".join(ch * 2 for ch in text)
    if len(text) != 6:
        return None
    try:
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return None


def relative_luminance(value) -> float:
    """ZH: WCAG 相对亮度；无效颜色按黑色处理。 EN: WCAG relative luminance; invalid colours fall back to black."""
    rgb = _rgb_tuple(value) or (0, 0, 0)

    def _lin(c):
        s = c / 255.0
        return s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def contrast_ratio(fg, bg) -> float:
    """ZH: WCAG 对比度（1-21）。 EN: WCAG contrast ratio (1-21)."""
    la, lb = relative_luminance(fg), relative_luminance(bg)
    hi, lo = max(la, lb), min(la, lb)
    return (hi + 0.05) / (lo + 0.05)


def tooltip_palette(colors, kind="") -> dict:
    """ZH: 由 panel/text/border 派生不透明提示底色、前景与边界；支持可选 tooltipBg/Fg/Border，并保证目标对比度（普通 4.5、高对比 7）。旧 schema=1 无提示键可直接使用。

    EN: Derive an opaque tooltip background, foreground and border from panel/text/border; optional tooltipBg/Fg/Border are honoured while enforcing target contrast (4.5 normal, 7 high contrast). Legacy schema=1 themes without tooltip keys work unchanged."""
    c = dict(colors or {})
    hc = is_high_contrast_kind(kind or c.get("_kind", ""))
    target = 7.0 if hc else 4.5
    bg = str(c.get("tooltipBg") or c.get("panel") or ("#000000" if hc else "#FFFFFF"))
    fg = str(c.get("tooltipFg") or c.get("text") or ("#FFFFFF" if hc else "#000000"))
    if _rgb_tuple(bg) is None:
        bg = "#000000" if hc else "#FFFFFF"
    if _rgb_tuple(fg) is None:
        fg = "#FFFFFF" if _rgb_tuple(bg) != (255, 255, 255) else "#000000"
    ratio = contrast_ratio(fg, bg)
    # ZH: 可选前景若达不到目标，改用黑白中对比度更高者；高对比仍不足时退回黑白极值，绝不牺牲可读性。
    # EN: When an optional foreground misses the target, switch to whichever of black/white contrasts more; if high contrast still falls short, fall back to the black/white extremes without sacrificing readability.
    if ratio < target:
        fg = max(("#000000", "#FFFFFF"), key=lambda x: contrast_ratio(x, bg))
        ratio = contrast_ratio(fg, bg)
        if ratio < target and hc:
            # ZH: 高对比覆盖色在中灰底上无法达标时，强制回到黑白极值（21:1）。 EN: If a high-contrast override cannot reach the target on a mid-grey, fall back to the black/white extremes (21:1).
            bg, fg = "#FFFFFF", "#000000"
            ratio = 21.0
    border = str(c.get("tooltipBorder") or _mix_hex(c.get("border", "#888888"), c.get("weak", c.get("text", "#888888")), 0.45))
    if _rgb_tuple(border) is None:
        border = fg
    # ZH: 非文字边界目标 2.2:1；不足时向文字色靠拢，避免提示框边界消失。 EN: Non-text boundary targets 2.2:1; blend toward the foreground so the frame never disappears.
    try:
        if contrast_ratio(border, bg) < 2.2:
            border = _mix_hex(border, fg, 0.6)
            if contrast_ratio(border, bg) < 2.2:
                border = fg
    except Exception:
        border = fg
    return {"bg": bg, "fg": fg, "border": border, "contrast": round(ratio, 2),
            "target": target, "high_contrast": hc}


THEME_GROUP_LABEL_KEYS = {
    "system": "ui.theme.group.system",
    "light": "ui.theme.group.light",
    "dark": "ui.theme.group.dark",
    "hc": "ui.theme.group.hc",
}


def theme_group_label(group: str) -> str:
    """ZH: 主题分组标题的本地化文本。 EN: Localized label for a theme group."""
    return _tr(THEME_GROUP_LABEL_KEYS.get(str(group), "ui.theme.group.light"))


def theme_groups(themes):
    """ZH: 按“跟随系统、浅色、深色、高对比”返回已验证主题的分组和顺序；内置清单来自 theme_contract，额外有效主题按 kind 追加在组末。

    EN: Return validated themes grouped and ordered as follow-system, light, dark and high-contrast; the built-in list comes from theme_contract and extra valid themes append by kind."""
    themes = dict(themes or {})
    builtin = set(BUILTIN_THEME_IDS)
    extras = {tid: data for tid, data in themes.items() if tid not in builtin and isinstance(data, dict)}
    out = [("system", [SYSTEM_THEME_ID])]
    for group, ids in BUILTIN_THEME_GROUPS:
        members = [tid for tid in ids if tid in themes]
        members += sorted(tid for tid, data in extras.items()
                          if group_for(tid, data.get("kind", "")) == group)
        if members:
            out.append((group, members))
    return out


def ordered_theme_ids(themes) -> list:
    """ZH: 按选择器顺序返回全部已加载主题 ID（含 system 与额外有效主题）。 EN: Return all loaded theme IDs in picker order, including system and extra valid themes."""
    ids = [SYSTEM_THEME_ID]
    for _group, members in theme_groups(themes):
        ids += [m for m in members if m != SYSTEM_THEME_ID]
    return ids


def theme_kind(theme_id, themes) -> str:
    """ZH: 取主题 kind；system 先解析为当前系统偏好再返回。 EN: Return a theme's kind; system resolves to the current system preference first."""
    if theme_id == SYSTEM_THEME_ID:
        try:
            data = resolve(theme_id, themes)
            return str((data or {}).get("kind", ""))
        except Exception:
            return ""
    data = (themes or {}).get(theme_id) or {}
    return str(data.get("kind", ""))




def tab_palette(c, kind=""):
    """ZH: 从现有 UI 主题语义色派生页签配色，兼容没有专用页签键的旧主题并保证高对比可辨。

    EN: Derive tab colours from existing UI theme semantics, compatible with older themes lacking tab keys and legible in high contrast.
    """
    c = dict(c or {})
    editor = c.get("bg", "#181818")
    strip = c.get("panel", "#1F1F1F")
    text = c.get("text", "#E1E1E1")
    weak = c.get("weak", "#B1B1B1")
    border = c.get("border", "#363636")
    accent = c.get("accent", "#0078D4")
    selected = c.get("selected", "#094771")
    error = c.get("error", "#FF8686")
    hc = str(kind or "").startswith("hc")
    return {
        "editorBg": editor, "stripBg": strip, "border": border,
        "text": text, "weak": weak, "accent": accent,
        "hoverBg": selected if hc else _mix_hex(strip, selected, 0.55),
        "hoverLine": border,
        "separator": border if hc else _mix_hex(border, strip, 0.35),
        "focus": accent,
        "closeHoverBg": _mix_hex(strip, error, 0.45),
        "accentInactive": accent if hc else _mix_hex(accent, border, 0.55),
        "activeTextInactive": text if hc else _mix_hex(text, weak, 0.35),
    }

def stylesheet(c):
    # ZH: 统一控件字号/内边距/边框，禁用态用中性底色和实线边框代替虚线；输入框边框由主题色派生以保持可辨识。
    # EN: Unify font sizes, padding and borders; disabled controls use neutral fills and solid borders instead of dashed outlines; input borders are derived from theme colours for clear visibility.
    c = dict(c)
    _kind = str(c.get("_kind", ""))
    _tip = tooltip_palette(c, _kind)
    c["tooltipBg"], c["tooltipFg"], c["tooltipBorder"] = _tip["bg"], _tip["fg"], _tip["border"]
    c["inputBorder"] = _mix_hex(c.get("border", "#8A8A8A"), c.get("weak", "#888888"), 0.45)
    c["checkBorder"] = _mix_hex(c["inputBorder"], c.get("text", "#222222"), 0.28)
    _hc = is_high_contrast_kind(c.get("_kind", ""))
    c["windowBg"] = _mix_hex(c.get("bg", "#F2F2F2"), c.get("border", "#CFCFCF"), 0.28)
    c["cardBorderWidth"] = "2px" if _hc else "1px"
    c["topBorderRule"] = ("border-bottom:2px solid %s;" % c.get("border", "#CFCFCF")) if _hc else ""
    # ZH: 主题样式生成时同步原生 QToolTip 与提示控制器；不直接依赖 Qt，纯函数测试无 QApplication 时安全跳过。
    # EN: Sync the native QToolTip and tooltip controller when a theme stylesheet is built; Qt is optional so pure tests without QApplication skip safely.
    try:
        from . import tooltip as _tooltip
        _tooltip.sync_tooltip_theme(c, _kind)
    except Exception:
        pass
    return """
    QWidget {background:%(bg)s;color:%(text)s;font-family:"Segoe UI","Microsoft YaHei UI","Segoe UI Emoji";font-size:13px;}
    QWidget#root {background:%(windowBg)s;}
    QWidget#workspaceCard{background:%(bg)s;border:%(cardBorderWidth)s solid %(border)s;border-radius:8px;}
    QWidget#workspaceTabs,QWidget#splitHost{background:transparent;}
    QStackedWidget#workspaceStack,QWidget[workspacePage="true"]{background:transparent;}
    QFrame#work,QFrame#details,QFrame#log,QPlainTextEdit,QDialog,QListWidget,QTextBrowser,QTableWidget{background:%(panel)s;}
    QFrame#log{background:transparent;border-top:1px solid %(border)s;}
    QLabel,QCheckBox,QRadioButton {background:transparent;}
    /* ZH: 未勾选方框使用与主题文字混合后的实线边框，浅色/深色下都清楚可见；勾选态保留原生对勾。 EN: Unchecked boxes use a solid border mixed with theme text so they stay visible in light/dark; checked state keeps the native tick. */
    QCheckBox::indicator:unchecked {width:14px;height:14px;border:1px solid %(checkBorder)s;border-radius:2px;background:%(panel)s;}
    QCheckBox::indicator:unchecked:hover {border:1px solid %(accent)s;}
    QCheckBox::indicator:unchecked:disabled {border:1px solid %(border)s;background:%(panel)s;}
    QFrame#top{background:%(top)s;%(topBorderRule)s}
    QFrame#rail{background:%(nav)s;border:1px solid %(border)s;border-radius:8px;}
    QFrame#rail[merged="true"]{border-top-right-radius:0;border-bottom-right-radius:0;border-right:0;}
    QWidget#sidePanel{background:%(nav)s;border:1px solid %(border)s;border-radius:8px;}
    QWidget#sidePanel[merged="true"]{border-top-left-radius:0;border-bottom-left-radius:0;border-left:0;}
    QPushButton,QToolButton{background:%(panel)s;color:%(text)s;border:1px solid %(border)s;padding:3px 8px;border-radius:4px;min-height:20px;}
    QPushButton:hover,QToolButton:hover,QTreeWidget::item:hover,QListWidget::item:hover{background:%(selected)s;color:%(text)s;border-color:%(inputBorder)s;}
    QPushButton:pressed,QToolButton:pressed{background:%(selected)s;}
    QPushButton:focus,QToolButton:focus,QLineEdit:focus,QComboBox:focus,QSpinBox:focus,QDoubleSpinBox:focus{border:1px solid %(accent)s;}
    QPushButton#logoButton{border:0;background:transparent;padding:0 4px;min-height:0;}
    QPushButton#railButton{border:0;border-radius:0;padding:0;background:transparent;}
    QPushButton#paletteButton{border:1px solid %(border)s;background:%(panel)s;color:%(text)s;padding:3px 10px;border-radius:6px;}
    QToolButton#stopAll{border:1px solid %(error)s;background:%(panel)s;color:%(error)s;padding:3px 7px;border-radius:4px;}
    QToolButton#stopAll:hover{background:%(selected)s;border-color:%(error)s;}
    QToolButton#stopAll:disabled{background:%(panel)s;color:%(weak)s;border-color:%(border)s;}
    QToolButton#sideRestore{border:0;background:transparent;color:%(weak)s;padding:0 7px;min-height:0;border-radius:5px;}
    QToolButton#sideRestore:hover{background:%(selected)s;color:%(text)s;}
    QToolButton#sideRestore:focus{border:1px solid %(accent)s;}
    QPushButton#paletteButton:hover{border-color:%(accent)s;}
    QPushButton#mainAction{background:%(accent)s;color:%(onAccent)s;border:1px solid %(accent)s;font-weight:600;padding:3px 10px;}
    QPushButton#mainAction:hover{border:1px solid %(onAccent)s;background:%(accent)s;}
    QPushButton#danger{background:%(error)s;color:%(onAccent)s;border:1px solid %(error)s;font-weight:600;padding:3px 10px;}
    QPushButton#danger:hover{border:1px solid %(onAccent)s;background:%(error)s;}
    QPushButton#primary{background:%(accent)s;color:%(onAccent)s;border:1px solid %(accent)s;padding:3px 9px;}
    QPushButton#primary:hover{border:1px solid %(onAccent)s;background:%(accent)s;}
    QPushButton#tab{border:0;border-top:2px solid transparent;border-right:1px solid %(border)s;border-radius:0;padding:6px 14px;background:transparent;}
    QPushButton#tab:checked{background:%(panel)s;border-top-color:%(accent)s;}
    QPushButton#link{border:0;background:transparent;color:%(accent)s;padding:1px 2px;text-align:left;min-height:0;}
    QPushButton#link:hover{background:transparent;text-decoration:underline;}
    QTreeWidget,QListWidget,QPlainTextEdit,QTextBrowser,QScrollArea,QTableWidget {border:0;outline:0;}
    QTreeWidget::item {padding:4px 1px;}
    QTreeWidget::item:selected,QListWidget::item:selected{background:%(selected)s;color:%(text)s;}
    QListWidget::item {padding:6px;}
    QLineEdit,QComboBox,QSpinBox,QDoubleSpinBox{padding:2px 6px;min-height:20px;border:1px solid %(inputBorder)s;border-radius:5px;background:%(panel)s;color:%(text)s;}
    QMenu{background:%(panel)s;border:1px solid %(inputBorder)s;border-radius:6px;padding:4px;}
    QMenu::item{padding:5px 12px;border-radius:4px;background:transparent;}
    QMenu::item:selected{background:%(selected)s;color:%(text)s;}
    QMenu::separator{height:1px;background:%(border)s;margin:4px 6px;}
    QLineEdit:hover,QComboBox:hover,QSpinBox:hover,QDoubleSpinBox:hover{border-color:%(accent)s;}
    QComboBox QAbstractItemView{background:%(panel)s;border:1px solid %(inputBorder)s;selection-background-color:%(selected)s;selection-color:%(text)s;outline:0;}
    QSplitter#hsplit,QSplitter#vsplit{background:transparent;}
    QSplitter#hsplit::handle{background:transparent;width:4px;}
    QSplitter#hsplit::handle:hover{background:%(accent)s;}
    QSplitter#vsplit::handle{background:%(border)s;}
    QSplitter#vsplit::handle:hover{background:%(accent)s;}
    QFrame#details {border-left:1px solid %(border)s;}
    QFrame#log{border-top:1px solid %(border)s;background:transparent;}
    QFrame#card{border:1px solid %(border)s;border-radius:4px;background:%(panel)s;}
    QLabel#heading{font-weight:600;font-size:15px;}
    QLabel#small{color:%(weak)s;font-size:12px;}
    QLabel#tiny{color:%(weak)s;font-size:11px;}
    QLabel#figure{font-family:Consolas,"Cascadia Mono","Microsoft YaHei UI";font-weight:600;font-size:24px;}
    QLabel#figureSmall{font-family:Consolas,"Cascadia Mono","Microsoft YaHei UI";font-weight:600;font-size:17px;}
    QLabel#badge{color:%(text)s;background:%(selected)s;border:1px solid %(border)s;border-radius:3px;padding:2px 6px;}
    QPushButton:disabled,QToolButton:disabled, QPushButton#mainAction:disabled, QPushButton#danger:disabled, QPushButton#primary:disabled, QPushButton#paletteButton:disabled { background:%(panel)s; color:%(weak)s; border:1px solid %(border)s; }
    QPushButton#link:disabled { background:transparent; color:%(weak)s; border:0; }
    QPushButton#tab:disabled { background:transparent; color:%(weak)s; border:0; border-right:1px solid %(border)s; }
    QPushButton#logoButton:disabled { background:transparent; border:0; }
    QComboBox:disabled, QLineEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled { background:%(panel)s; color:%(weak)s; border:1px solid %(border)s; }
    QComboBox:disabled::drop-down { border:0; }
    QCheckBox:disabled, QRadioButton:disabled, QLabel:disabled { color:%(weak)s; }
    QTreeWidget:disabled, QListWidget:disabled { color:%(weak)s; }
    QLabel#badgeWarn{color:%(warn)s;background:%(selected)s;border:1px solid %(border)s;border-radius:3px;padding:2px 6px;}
    QLabel#badgeErr{color:%(error)s;background:%(selected)s;border:1px solid %(border)s;border-radius:3px;padding:2px 6px;}
    QLabel#badgeOk{color:%(ok)s;background:%(selected)s;border:1px solid %(border)s;border-radius:3px;padding:2px 6px;}
    QFrame#status{background:%(status)s;border-top:1px solid %(border)s;}
    QFrame#status QLabel,QFrame#status QPushButton{font-size:12px;color:%(onStatus)s;padding:2px 5px;min-height:0;}
    QFrame#status QPushButton{background:transparent;border:0;}
    QFrame#status QPushButton:hover{color:%(text)s;background:%(selected)s;}
    QPlainTextEdit {font-family:Consolas,"Cascadia Mono","Microsoft YaHei UI";font-size:12px;}
    QTableWidget {gridline-color:%(border)s;selection-background-color:%(selected)s;selection-color:%(text)s;}
    QHeaderView::section{background:%(top)s;color:%(weak)s;border:0;border-right:1px solid %(border)s;padding:4px;}
    QToolTip{color:%(tooltipFg)s;background-color:%(tooltipBg)s;border:1px solid %(tooltipBorder)s;padding:4px 7px;}
    QDialog{border:1px solid %(border)s;}
    QScrollBar:vertical{background:%(bg)s;width:10px;margin:0;}
    QScrollBar::handle:vertical{background:%(border)s;min-height:24px;border-radius:4px;}
    QSlider::groove:horizontal{height:4px;background:%(border)s;}
    QSlider::handle:horizontal{background:%(accent)s;width:12px;margin:-5px 0;border-radius:5px;}
    QLabel#summary{font-weight:600;font-size:12px;}
    QLabel#panelTab{font-weight:600;font-size:12px;color:%(text)s;border-bottom:2px solid %(accent)s;padding:2px 8px;}
    QToolButton#workspaceTool{border:0;border-radius:0;background:transparent;padding:0;min-height:0;}
    QToolButton#workspaceTool:hover{background:%(selected)s;}
    QToolButton#workspaceTool:focus{border:1px solid %(accent)s;}
    QToolButton#workspaceTool:disabled{background:transparent;border:0;color:%(weak)s;}
    QFrame#logBar{background:transparent;border-top:1px solid %(border)s;}
    QWidget#emptyWorkspace{background:transparent;}
    QLabel#section{font-weight:600;font-size:11px;color:%(weak)s;padding-top:4px;background:transparent;}
    QToolButton#demoMenu{border:0;background:transparent;color:%(accent)s;padding:1px 2px;min-height:0;}
    QToolButton#demoMenu:hover{background:transparent;text-decoration:underline;}
    QToolButton#linkIcon{border:0;background:transparent;padding:0;min-height:0;}
    QToolButton#linkIcon:hover{background:%(selected)s;}
    QToolButton#detailsToggle{border:0;background:transparent;color:%(weak)s;padding:1px 4px;min-height:0;}
    QToolButton#detailsToggle:hover{color:%(text)s;background:%(selected)s;}
    QPushButton#welcomeAction,QToolButton#welcomeAction{border:0;background:transparent;color:%(text)s;text-align:left;padding:6px 8px;border-radius:5px;font-size:13px;}
    QPushButton#welcomeAction:hover,QToolButton#welcomeAction:hover{background:%(selected)s;color:%(text)s;border:0;}
    QPushButton#welcomeAction:focus,QToolButton#welcomeAction:focus{border:1px solid %(accent)s;}
    QListWidget#welcomeRecent{background:%(panel)s;border:1px solid %(border)s;border-radius:6px;padding:4px;}
    QListWidget#welcomeRecent::item{border-radius:4px;padding:6px;}
    QScrollArea#detailsScroll{background:%(panel)s;border:0;}
    /* ZH: 主题选择器/工作台预览沿用全局主题；行控件透明以显示选中底色。 EN: Theme picker and preview follow the global theme; rows stay transparent so selection shows through. */
    QListWidget#themeList{background:%(panel)s;border:1px solid %(border)s;border-radius:6px;padding:4px;}
    QListWidget#themeList::item{border-radius:5px;padding:0;margin:1px 0;}
    QListWidget#themeList::item:selected{background:%(selected)s;color:%(text)s;}
    QListWidget#themeList::item:hover{background:%(selected)s;}
    QWidget#themeRow,QWidget#themeRow QLabel{background:transparent;}
    QLabel#themeRowTitle{color:%(text)s;font-weight:600;font-size:13px;}
    QLabel#themeRowEn{color:%(weak)s;font-size:11px;}
    QLabel#themeRowMark{color:%(accent)s;font-weight:600;font-size:12px;}
    QLabel#themeGroup{color:%(weak)s;font-weight:600;font-size:11px;padding:7px 5px 3px 5px;background:transparent;}
    QLabel#themeHint{color:%(weak)s;font-size:12px;background:transparent;}
    QLabel#themeStatus{color:%(text)s;font-size:12px;background:transparent;}
    QFrame#themeHeader{background:%(top)s;border-bottom:1px solid %(border)s;}
    QLabel#themeTitle{font-weight:600;font-size:15px;color:%(text)s;background:transparent;}
    QFrame#themePreviewCard{background:%(panel)s;border:1px solid %(border)s;border-radius:8px;}
    QLabel#themePreviewTitle{color:%(weak)s;font-size:12px;font-weight:600;background:transparent;}
    QPushButton#themeClose{border:0;background:transparent;color:%(weak)s;padding:2px 8px;min-height:0;font-size:16px;}
    QPushButton#themeClose:hover{background:%(selected)s;color:%(text)s;}
    QPushButton#themeTry{border:1px solid %(accent)s;background:%(panel)s;color:%(text)s;padding:3px 10px;border-radius:5px;}
    QPushButton#themeTry:hover{background:%(selected)s;}
    QPushButton#themeTry:disabled{background:%(panel)s;color:%(weak)s;border-color:%(border)s;}
    """ % c


def apply_stylesheet(widget, colors):
    widget.setStyleSheet(stylesheet(colors))



_DARK_MIN = {'bg':'#181818','panel':'#1F1F1F','nav':'#181818','top':'#181818','border':'#363636','text':'#E1E1E1','weak':'#B1B1B1','accent':'#0078D4','onAccent':'#FFFFFF','selected':'#094771','ok':'#67D49C','warn':'#F3C277','error':'#FF8686','status':'#0071B9','onStatus':'#FFFFFF'}
_LIGHT_MIN = {'bg':'#F3F3F3','panel':'#FFFFFF','nav':'#E8E8E8','top':'#F8F8F8','border':'#CFCFCF','text':'#232323','weak':'#535B66','accent':'#0067B5','onAccent':'#FFFFFF','selected':'#CFE8FF','ok':'#176B43','warn':'#894B00','error':'#B42318','status':'#0067AC','onStatus':'#FFFFFF'}


def minimal_themes():
    """ZH: 主题资源缺失时的内置最小主题（深/浅两张）。EN: Built-in minimal dark/light themes when theme files are missing."""
    return {
        "graphite": {"schema": 1, "id": "graphite", "kind": "dark", "name": "深色 · 石墨（内置最小）",
                     "name_en": "Dark · Graphite (built-in minimal)", "colors": dict(_DARK_MIN)},
        "paper": {"schema": 1, "id": "paper", "kind": "light", "name": "浅色 · 纸白（内置最小）",
                  "name_en": "Light · Paper (built-in minimal)", "colors": dict(_LIGHT_MIN)},
    }


def load_all():
    return resources.load_themes()


def theme_names(themes):
    # ZH: 主题显示名随当前语言；颜色数据不变。
    # EN: Theme display names follow the current language; colors are untouched.
    from .. import i18n as _i18n
    en = _i18n.current_language() == "en-US"
    return {"system": _tr("msg.2d270c77e6ef"),
            **{k: (v.get("name_en", v.get("name", k)) if en else v.get("name", k))
               for k, v in themes.items()}}


def resolve(theme_id, themes):
    if not themes:
        themes = minimal_themes()
    if theme_id == "system":
        from PySide6.QtWidgets import QApplication
        prefer = "graphite" if QApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark else "paper"
        theme_id = prefer if prefer in themes else next(iter(themes))
    if theme_id not in themes:
        for cand in ("paper", "graphite"):
            if cand in themes:
                theme_id = cand
                break
        else:
            theme_id = next(iter(themes))
    return themes[theme_id]
