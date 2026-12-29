"""ZH: 工作台交互与传感器库01 · 03 字号与下拉控件可读性：预设/设置/非法回退、从基准缩放与 20 次连续增减无累计、
QSS 代表字号与资源、真实 QComboBox/QMenu/QToolButton/QPushButton 的槽位/箭头/快捷键/勾选/子菜单测量、520 宽菜单、
中英浅深 100%/150% 截图与不修改模型值。

EN: Workbench interaction and sensor library 01 · 03 font scale and dropdown readability: presets/settings/invalid fallback,
base-relative scaling with 20 consecutive steps and no accumulation, representative QSS fonts/assets, real QComboBox/QMenu/
QToolButton/QPushButton slot/arrow/shortcut/check/submenu measurements, a 520-wide menu, zh/en light/dark 100%/150%
screenshots and no model mutation.
"""
from __future__ import annotations
import json, os, re, sys, tempfile, time, traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "03_字号与下拉"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import QPoint, QRect, QSettings, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtWidgets import (QApplication, QComboBox, QMenu, QPushButton, QSizePolicy,
                               QToolButton, QVBoxLayout, QWidget)
from arrayreader import i18n
from arrayreader.version import APP_VERSION
from arrayreader.ui import theme as TH, font_scale as FS, dropdowns as DD

APP = QApplication.instance() or QApplication([])
try:
    APP.setStyle("Fusion")
except Exception:
    pass
RES = {}
THEMES = TH.load_all()
BORDERLESS = {"welcomeAction", "demoMenu"}

ZH_ITEMS = [
    "FWD · 行发列收", "REV · 反向", "采集模式：P2 行发列收", "速率：1000 Hz",
    "标定方法：单调 PCHIP（电导 G=1/R）", "更新通道：稳定版 Stable",
]
EN_ITEMS = [
    "FWD · Row Tx Col Rx", "REV", "Capture mode: P2 row-Tx col-Rx", "Rate: 1000 Hz",
    "Calibration: Monotonic PCHIP (G=1/R)", "Update channel: Stable",
]
ZH_LONG = [
    "FWD · 行发列收",
    "中文最长选项：采集模式与速率 · 1000 Hz",
    "一个超级长的选项文本用于测试展开列表宽度限制是否保持在可用屏幕内",
]
EN_LONG = [
    "FWD · Row Tx Col Rx",
    "Longest option: capture mode and rate · 1000 Hz",
    "An extra long option text to verify the expanded list stays within the available screen",
]


def pump(sec=0.06):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents(); time.sleep(0.002)
    APP.processEvents()


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-5000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


def theme_colors(theme_id):
    data = dict(THEMES[theme_id])
    colors = dict(data["colors"])
    colors["_kind"] = data.get("kind", "")
    return colors, data.get("kind", "")


def make_widget(theme_id, pct, size=(768, 600)):
    colors, kind = theme_colors(theme_id)
    w = QWidget()
    w.setObjectName("wb03Root")
    w.setStyleSheet(TH.stylesheet(colors, font_scale=pct))
    w.resize(*size)
    lay = QVBoxLayout(w)
    lay.setContentsMargins(11, 11, 11, 11)
    lay.setSpacing(8)
    return w, colors, kind


# ---------------------------------------------------------------------------
# Pixel helpers | ZH: 实际绘制像素测量
# ---------------------------------------------------------------------------
def ink_runs(image, logical_w, logical_h, bg, x0, x1, y0, y1, threshold=28):
    """ZH: 扫描逻辑矩形内的实际非背景像素列，返回合并后的连续列段；兼容 DPR 缩放图。 EN: Scan actual non-background pixel columns in a logical rect, returning merged column runs; DPR-aware."""
    sx = image.width() / float(max(1, logical_w))
    sy = image.height() / float(max(1, logical_h))
    cols = []
    for x in range(max(0, int(x0)), min(int(logical_w), int(x1) + 1)):
        ix0 = max(0, int(round(x * sx))); ix1 = min(image.width() - 1, max(ix0, int(round((x + 1) * sx)) - 1))
        hit = False
        for y in range(max(0, int(y0)), min(int(logical_h), int(y1) + 1)):
            iy = min(image.height() - 1, max(0, int(round(y * sy))))
            for ix in range(ix0, ix1 + 1):
                c = QColor(image.pixel(ix, iy))
                if abs(c.red() - bg.red()) + abs(c.green() - bg.green()) + abs(c.blue() - bg.blue()) > threshold:
                    hit = True; break
            if hit:
                break
        if hit:
            cols.append(x)
    runs = []
    for x in cols:
        if runs and x == runs[-1][1] + 1:
            runs[-1][1] = x
        else:
            runs.append([x, x])
    return runs


def runs_text(runs):
    return " ".join(str(a) if a == b else "%d-%d" % (a, b) for a, b in runs)


def xml_attr(text, name):
    m = re.search(r"%s=\"([^\"]+)\"" % re.escape(name), text)
    return m.group(1) if m else ""


def check_combo_pixels(widget_img, w, combo, measured, colors):
    """ZH: 实际像素验证组合框文字与箭头交界：箭头存在、位于独立箭头区、文字与箭头墨迹间隔 >=6。 EN: Pixel-verify combo text/arrow boundary: arrow present in its independent zone and ink gap >=6."""
    bg = QColor(colors["panel"])
    pos = combo.mapTo(w, QPoint(0, 0))
    g = combo.geometry()
    x0 = pos.x(); y0 = pos.y(); cw = g.width(); ch = g.height()
    arr = measured["arrow_rect"]; edit = measured["text_rect"]
    ax = x0 + arr[0]; ay = y0 + arr[1]; aw = arr[2]; ah = arr[3]
    runs = ink_runs(widget_img, w.width(), w.height(), bg, x0 + 2, x0 + cw - 3, y0 + 2, y0 + ch - 3)
    arrow_runs = [r for r in runs if r[1] >= ax - 2 and r[0] <= ax + aw + 2]
    text_runs = [r for r in runs if r[1] < ax - 2]
    assert arrow_runs, ("combo arrow ink missing", combo.objectName(), measured["size"], runs_text(runs), arr)
    assert text_runs, ("combo text ink missing", combo.objectName(), runs_text(runs))
    arrow_left = min(r[0] for r in arrow_runs)
    text_right = max(r[1] for r in text_runs)
    gap = arrow_left - text_right - 1
    assert gap >= 6, ("combo text/arrow ink gap < 6", gap, text_right, arrow_left, runs_text(runs))
    assert measured["gap_ok"] and measured["text_arrow_gap"] >= 6, measured
    for r in arrow_runs:
        assert r[0] >= ax - 2 and r[1] <= ax + aw + 2, ("arrow ink outside independent zone", r, arr)
    return {"arrow_ink": runs_text(arrow_runs), "text_right": text_right, "arrow_left": arrow_left, "ink_gap": gap}


def arrow_color_distance(image, logical_w, logical_h, rect, target, bg):
    sx = image.width() / float(max(1, logical_w)); sy = image.height() / float(max(1, logical_h))
    best = 10 ** 9
    for y in range(int(rect[1]) - 1, int(rect[1] + rect[3]) + 2):
        for x in range(int(rect[0]) - 1, int(rect[0] + rect[2]) + 2):
            ix = min(image.width() - 1, max(0, int(round(x * sx))))
            iy = min(image.height() - 1, max(0, int(round(y * sy))))
            c = QColor(image.pixel(ix, iy))
            if abs(c.red() - bg.red()) + abs(c.green() - bg.green()) + abs(c.blue() - bg.blue()) <= 24:
                continue
            d = abs(c.red() - target.red()) + abs(c.green() - target.green()) + abs(c.blue() - target.blue())
            best = min(best, d)
    return best


def check_button_pixels(widget_img, w, button, measured, colors, bg_color=None):
    """ZH: 实际像素验证按钮文字/图标与 menu-indicator 的独立留位与 >=6 间隔。 EN: Pixel-verify the button text/icon and independent menu-indicator zone with a >=6 gap."""
    bg = bg_color or QColor(colors["panel"])
    pos = button.mapTo(w, QPoint(0, 0))
    g = button.geometry()
    x0 = pos.x(); y0 = pos.y(); bw = g.width(); bh = g.height()
    ind = measured["indicator_rect"]
    ix = x0 + ind[0]; iy = y0 + ind[1]; iw = ind[2]; ih = ind[3]
    runs = ink_runs(widget_img, w.width(), w.height(), bg, x0 + 2, x0 + bw - 3, y0 + 2, y0 + bh - 3)
    arrow_runs = [r for r in runs if r[1] >= ix - 2 and r[0] <= ix + iw + 2]
    content_runs = [r for r in runs if r[1] < ix - 2]
    assert arrow_runs, ("button menu indicator ink missing", measured["text"], measured["size_hint"], runs_text(runs), ind)
    assert content_runs, ("button content ink missing", measured["text"], runs_text(runs))
    arrow_left = min(r[0] for r in arrow_runs)
    content_right = max(r[1] for r in content_runs)
    gap = arrow_left - content_right - 1
    assert gap >= 6, ("button content/indicator ink gap < 6", measured["text"], gap, content_right, arrow_left, runs_text(runs))
    assert measured["gap_ok"] and measured["indicator_gap"] >= 6, measured
    return {"arrow_ink": runs_text(arrow_runs), "gap": gap}


def classify_menu_runs(runs, entry):
    """ZH: 把菜单项实际墨迹列按勾选/图标槽、文本区、快捷键区、子菜单箭头区归类。 EN: Classify actual menu-item ink columns into leading check/icon, text, shortcut and submenu-arrow regions."""
    row = entry["item_rect"]
    leading_end = row[0] + entry["leading_slot"]
    arrow = entry["arrow_rect"]; shortcut = entry["shortcut_rect"]
    def overlaps(r, rect, pad=2):
        if rect[2] <= 0 or rect[3] <= 0:
            return False
        return r[1] >= rect[0] - pad and r[0] <= rect[0] + rect[2] + pad
    out = {"leading": [], "text": [], "shortcut": [], "arrow": []}
    for r in runs:
        if overlaps(r, arrow):
            out["arrow"].append(r)
        elif overlaps(r, shortcut):
            out["shortcut"].append(r)
        elif r[1] < leading_end:
            out["leading"].append(r)
        else:
            out["text"].append(r)
    return out


def check_menu_pixels(menu_img, menu, mrep, colors):
    """ZH: 用实际像素检查菜单每个动作的勾选/图标、主文本、快捷键、子菜单箭头是否各自独立且留出间隔。 EN: Use actual pixels to check every menu action keeps leading check/icon, text, shortcut and submenu arrow separate with gaps."""
    bg = QColor(colors["panel"])
    counts = {"check": 0, "icon": 0, "shortcut": 0, "submenu": 0, "both": 0, "text": 0, "separator": 0}
    details = []
    for entry in mrep["actions"]:
        if entry.get("separator"):
            r = entry["item_rect"]
            if r[2] > 0:
                counts["separator"] += 1
                sruns = ink_runs(menu_img, menu.width(), menu.height(), bg, max(2, r[0] + 2), min(menu.width() - 3, r[0] + r[2] - 2), r[1] + 1, r[1] + r[3] - 1)
                assert sruns, ("separator ink missing", r)
                span = max(x[1] for x in sruns) - min(x[0] for x in sruns) + 1
                assert span >= int(menu.width() * 0.4), ("separator span too small", span, menu.width())
            continue
        row = entry["item_rect"]
        x0 = max(2, row[0] + 1); x1 = min(menu.width() - 3, row[0] + row[2] - 2)
        runs = ink_runs(menu_img, menu.width(), menu.height(), bg, x0, x1, row[1] + 2, row[1] + row[3] - 3)
        assert runs, ("menu item ink missing", entry["text"])
        groups = classify_menu_runs(runs, entry)
        assert groups["text"], ("menu item text ink missing", entry["text"], runs_text(runs))
        counts["text"] += 1
        leading_ok = bool(entry["checkable"] or entry["has_icon"])
        if leading_ok:
            assert groups["leading"], ("leading check/icon ink missing", entry["text"], runs_text(runs), groups)
            gap_lead = min(r[0] for r in groups["text"]) - max(r[1] for r in groups["leading"]) - 1
            assert gap_lead >= 6, ("leading slot/text ink gap < 6", entry["text"], gap_lead, groups)
            if entry["has_icon"]:
                counts["icon"] += 1
            if entry["checkable"]:
                counts["check"] += 1
        else:
            assert not groups["leading"], ("plain item has unexpected leading ink", entry["text"], groups["leading"])
        text_end = max(r[1] for r in groups["text"])
        if entry["shortcut"]:
            assert groups["shortcut"], ("shortcut ink missing", entry["text"], runs_text(runs), entry["shortcut_rect"])
            counts["shortcut"] += 1
            shortcut_start = min(r[0] for r in groups["shortcut"])
            assert shortcut_start - text_end - 1 >= 6, ("text/shortcut ink gap < 6", entry["text"], text_end, shortcut_start, groups)
        else:
            assert not groups["shortcut"], ("unexpected shortcut ink", entry["text"], groups["shortcut"])
        if entry["has_submenu"]:
            assert groups["arrow"], ("submenu arrow ink missing", entry["text"], runs_text(runs), entry["arrow_rect"])
            counts["submenu"] += 1
            arrow_start = min(r[0] for r in groups["arrow"])
            prev_end = max(r[1] for r in groups["shortcut"]) if groups["shortcut"] else text_end
            assert arrow_start - prev_end - 1 >= 6, ("text/shortcut and arrow ink gap < 6", entry["text"], prev_end, arrow_start, groups)
            if entry["shortcut"]:
                counts["both"] += 1
        else:
            assert not groups["arrow"], ("unexpected submenu arrow ink", entry["text"], groups["arrow"])
        details.append({"text": entry["text"], "ink": runs_text(runs)})
    assert counts["check"] >= 1 and counts["icon"] >= 1 and counts["shortcut"] >= 1 and counts["submenu"] >= 1 and counts["both"] >= 1, counts
    return counts


# ---------------------------------------------------------------------------
# Tests | ZH: 测试项
# ---------------------------------------------------------------------------
def test_font_scale_presets_settings_invalid():
    assert tuple(FS.FONT_SCALE_PRESETS) == (90, 100, 110, 120, 130, 140, 150)
    assert FS.DEFAULT_FONT_SCALE == 100 and FS.SETTINGS_KEY == "ui/font_scale"
    for value, expected in ((90, 90), (100, 100), (150, 150), ("120", 120), ("130%", 130), (" 140 % ", 140), (120.0, 120), (" 110 ", 110)):
        assert FS.parse_percent(value) == expected, (value, expected)
    for bad in (None, "", "   ", "abc", "95", 95, 80, 160, 200, -10, "120.5", 120.5, True, False, "nan", "inf", [], {}):
        assert FS.parse_percent(bad) is None, bad
        assert FS.normalize_percent(bad) == 100, bad
    assert FS.normalize_percent(None, 130) == 130
    assert FS.normalize_percent(None, 95) == 100
    assert FS.read_percent(None) == 100
    with tempfile.TemporaryDirectory(prefix="wb03_settings_") as td:
        path = os.path.join(td, "settings.ini")
        qs = QSettings(path, QSettings.IniFormat)
        assert FS.read_percent(qs) == 100, "missing must fall back to 100"
        assert FS.write_percent(qs, 150) == 150 and FS.read_percent(qs) == 150
        qs2 = QSettings(path, QSettings.IniFormat)
        assert FS.read_percent(qs2) == 150, "restart must keep 150"
        for invalid in ("abc", 95, 200, "-10", "", True):
            qs2.setValue(FS.SETTINGS_KEY, invalid); qs2.sync()
            assert FS.read_percent(QSettings(path, QSettings.IniFormat)) == 100, ("invalid fallback", invalid)
        qs3 = QSettings(path, QSettings.IniFormat)
        assert FS.write_percent(qs3, 95) == 100
        assert int(QSettings(path, QSettings.IniFormat).value(FS.SETTINGS_KEY)) == 100
        assert FS.write_percent(qs3, "130%") == 130 and FS.read_percent(qs3) == 130
        assert FS.write_percent(qs3, "110") == 110 and FS.read_percent(QSettings(path, QSettings.IniFormat)) == 110
        assert FS.write_percent(qs3, 100) == 100
        assert FS.step_percent(100, 1) == 110 and FS.step_percent(100, -1) == 90
        assert FS.step_percent(150, 1) == 150 and FS.step_percent(90, -1) == 90
        assert FS.step_percent(100, 2) == 120 and FS.step_percent(100, -2) == 90
        assert FS.can_step(100, 1) and FS.can_step(100, -1)
        assert not FS.can_step(150, 1) and not FS.can_step(90, -1)
        assert not FS.can_step(100, 0)
        return {"presets": list(FS.FONT_SCALE_PRESETS), "settings_key": FS.SETTINGS_KEY,
                "invalid_fallback": 100, "restart_value": 150, "invalid_write_normalized": 100}


def test_scaled_helpers_and_no_cumulative():
    table = {90: {13: 12, 15: 14, 12: 11, 11: 10, 24: 22, 17: 15, 16: 14, 14: 13, 20: 18},
             100: {13: 13, 15: 15, 12: 12, 11: 11, 24: 24, 17: 17, 16: 16, 14: 14, 20: 20},
             110: {13: 14, 15: 17, 12: 13, 11: 12, 24: 26, 17: 19, 16: 18, 14: 15, 20: 22},
             120: {13: 16, 15: 18, 12: 14, 11: 13, 24: 29, 17: 20, 16: 19, 14: 17, 20: 24},
             130: {13: 17, 15: 20, 12: 16, 11: 14, 24: 31, 17: 22, 16: 21, 14: 18, 20: 26},
             140: {13: 18, 15: 21, 12: 17, 11: 15, 24: 34, 17: 24, 16: 22, 14: 20, 20: 28},
             150: {13: 20, 15: 23, 12: 18, 11: 17, 24: 36, 17: 26, 16: 24, 14: 21, 20: 30}}
    for pct, row in table.items():
        for base, expected in row.items():
            assert FS.scaled_px(base, pct) == expected, (base, pct, expected, FS.scaled_px(base, pct))
    assert FS.scaled_px(0, 150) == 0 and FS.scaled_px(1, 150) == 2
    assert FS.scaled_px(13, 95) == 13, "invalid percent must fall back to 100"
    assert FS.scaled_px(13, 200) == 13
    for bad in (-1, "abc", None):
        try:
            FS.scaled_px(bad, 150)
        except ValueError:
            pass
        else:
            raise AssertionError("scaled_px must reject invalid base: %r" % (bad,))
    assert FS.scaled_size((24, 14), 150) == QSize(36, 21)
    assert FS.scaled_size(QSize(24, 14), 90) == QSize(22, 13)
    font = FS.scaled_font(13, 150)
    assert font.pixelSize() == 20 and not font.pointSizeF() > 0, (font.pixelSize(), font.pointSizeF())
    w = QWidget(); font2 = FS.font_from(w, 13, 90); assert font2.pixelSize() == 12; w.deleteLater()
    sample = "A{font-size:13px;min-height:20px;} B{font-size:12px;min-height:0px;} C{font-size:24px;min-height:0;}"
    q150 = FS.scale_stylesheet(sample, 150); q90 = FS.scale_stylesheet(sample, 90)
    assert "font-size:20px;min-height:30px" in q150 and "font-size:18px;min-height:0px" in q150 and "font-size:36px;min-height:0;" in q150
    assert "font-size:12px;min-height:18px" in q90 and "font-size:11px;min-height:0px" in q90 and "font-size:22px;min-height:0;" in q90
    assert FS.scale_stylesheet(q150, 100) == q150 and FS.scale_stylesheet(sample, 100) == sample
    colors, _kind = theme_colors("lavender")
    q100a = TH.stylesheet(colors, 100)
    q150a = TH.stylesheet(colors, 150)
    q90a = TH.stylesheet(colors, 90)
    q100b = TH.stylesheet(colors, 100)
    assert q100a == q100b
    assert "QWidget {background:#F2F2F2;color:#30283E;font-family:\"Segoe UI\",\"Microsoft YaHei UI\",\"Segoe UI Emoji\";font-size:13px;}" in q100a
    assert "font-size:20px;" in q150a and "font-size:12px;" in q90a
    assert q150a == TH.stylesheet(colors, 150) and q90a == TH.stylesheet(colors, 90)
    # 20 consecutive zoom steps, each recomputed from the original base; no accumulation.
    current = 100; history = []
    for _ in range(20):
        current = FS.step_percent(current, 1)
        history.append(current)
        assert FS.scaled_px(13, current) == table[current][13]
        qq = TH.stylesheet(colors, current)
        assert ("font-size:%dpx;" % table[current][13]) in qq
    assert current == 150 and history[:7] == [110, 120, 130, 140, 150, 150, 150]
    for _ in range(20):
        current = FS.step_percent(current, -1)
        assert FS.scaled_px(13, current) == table[current][13]
        qq = TH.stylesheet(colors, current)
        assert ("font-size:%dpx;" % table[current][13]) in qq
    assert current == 90
    current = FS.step_percent(current, 1)
    assert current == 100 and TH.stylesheet(colors, current) == q100a
    repeated = [TH.stylesheet(colors, 150) for _ in range(20)]
    assert all(q == repeated[0] for q in repeated)
    return {"table": {str(k): v for k, v in table.items()}, "zoom_steps": 20, "end_after_20_up": 150,
            "end_after_20_down": 90, "restored_100_identical": True, "repeated_150_identical": True}


def test_qss_representative_font_sizes_and_assets():
    assert len(THEMES) == 14, len(THEMES)
    colors, _kind = theme_colors("lavender")
    base_qss = TH.stylesheet(colors, font_scale=100)
    assert base_qss == TH.stylesheet(colors)
    base_sizes = [int(x) for x in re.findall(r"font-size:(\d+)px", base_qss)]
    assert len(base_sizes) == 21 and sorted(set(base_sizes)) == [11, 12, 13, 15, 16, 17, 24], base_sizes
    base_heights = [int(x) for x in re.findall(r"min-height:(\d+)px", base_qss)]
    assert base_heights == [20, 20, 24, 24], base_heights
    assert base_qss.count("min-height:0;") >= 4
    for pct in FS.FONT_SCALE_PRESETS:
        q = TH.stylesheet(colors, font_scale=pct)
        sizes = [int(x) for x in re.findall(r"font-size:(\d+)px", q)]
        heights = [int(x) for x in re.findall(r"min-height:(\d+)px", q)]
        assert len(sizes) == len(base_sizes), (pct, len(sizes))
        assert [FS.scaled_px(v, pct) for v in base_sizes] == sizes, (pct, sizes)
        assert [FS.scaled_px(v, pct) for v in base_heights] == heights, (pct, heights)
        assert q.count("min-height:0;") == base_qss.count("min-height:0;")
    expected_sets = {90: [10, 11, 12, 14, 15, 22], 100: [11, 12, 13, 15, 16, 17, 24],
                     150: [17, 18, 20, 23, 24, 26, 36]}
    for pct, expected in expected_sets.items():
        q = TH.stylesheet(colors, font_scale=pct)
        got = sorted(set(int(x) for x in re.findall(r"font-size:(\d+)px", q)))
        assert got == expected, (pct, got, expected)
    q100 = TH.stylesheet(colors, 100); q150 = TH.stylesheet(colors, 150); q90 = TH.stylesheet(colors, 90)
    assert "QWidget {background:#F2F2F2;color:#30283E;font-family:\"Segoe UI\",\"Microsoft YaHei UI\",\"Segoe UI Emoji\";font-size:13px;}" in q100
    assert "QLabel#heading{font-weight:600;font-size:15px;}" in q100
    assert "QLabel#figure{font-family:Consolas,\"Cascadia Mono\",\"Microsoft YaHei UI\";font-weight:600;font-size:24px;}" in q100
    assert "QLabel#heading{font-weight:600;font-size:23px;}" in q150
    assert "QLabel#figure{font-family:Consolas,\"Cascadia Mono\",\"Microsoft YaHei UI\";font-weight:600;font-size:36px;}" in q150
    assert "font-size:18px;" in q150 and "font-size:17px;" in q150 and "font-size:24px;" in q150
    assert "font-size:12px;" in q90 and "font-size:22px;" in q90
    assert "min-height:30px;" in q150 and "min-height:18px;" in q90
    assert "QComboBox{padding:2px 6px 2px 8px;}" in q100 and "width:24px;border:0;background:transparent;}" in q100
    assert "QComboBox{padding:3px 9px 3px 12px;}" in q150 and "width:36px;border:0;background:transparent;}" in q150
    assert "QComboBox::down-arrow:disabled" in q100 and "QComboBox:disabled::down-arrow" not in q100
    assert "QComboBox::drop-down:disabled { border:0; }" in q100 and "QComboBox:disabled::drop-down" not in q100
    assert "QMenu::item{padding:5px 20px 5px 6px;" in q100 and "QMenu::item{padding:8px 30px 8px 9px;" in q150
    assert "QMenu::indicator{width:18px;height:18px;}" in q100 and "QMenu::indicator{width:27px;height:27px;}" in q150
    assert "QMenu::right-arrow{width:10px;height:10px;margin-right:4px;}" in q100
    assert "QMenu::right-arrow{width:15px;height:15px;margin-right:6px;}" in q150
    assert "QMenu::separator{height:1px;" in q100 and "QMenu::separator{height:2px;" in q150
    assert "QPushButton::menu-indicator,QToolButton::menu-indicator{subcontrol-origin:padding;subcontrol-position:right center;width:12px;height:12px;right:4px;}" in q100
    assert "width:18px;height:18px;right:6px;" in q150
    assert "QAbstractItemView::item{padding:4px 8px;min-height:24px;}" in q100
    assert "QAbstractItemView::item{padding:6px 12px;min-height:36px;}" in q150
    asset_dir = Path(tempfile.gettempdir()) / "arrayreader_ui_assets"
    urls = re.findall(r"url\(\"([^\"]+)\"\)", q150)
    assert len(urls) == 6, urls
    checked = 0
    for theme_id, data in THEMES.items():
        c = data["colors"]
        kind = data.get("kind", "")
        assert TH.contrast_ratio(c["text"], c["panel"]) >= 4.5, (theme_id, "text/panel")
        assert TH.contrast_ratio(c["weak"], c["panel"]) >= 4.5, (theme_id, "weak/panel")
        q = TH.stylesheet(dict(c, _kind=kind), font_scale=150)
        us = re.findall(r"url\(\"([^\"]+)\"\)", q)
        assert len(us) == 6, (theme_id, len(us))
        for u in us:
            p = Path(u)
            assert p.exists(), (theme_id, u)
            assert "arrayreader_ui_assets" in u.replace("\\", "/"), u
            svg = p.read_text(encoding="utf-8")
            assert "<svg" in svg and "stroke=\"#" in svg
        accent_hex = "#%02x%02x%02x" % tuple(int(c["accent"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
        text_hex_t = "#%02x%02x%02x" % tuple(int(c["text"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
        expected_accent_arrow = accent_hex if TH.contrast_ratio(c["accent"], c["panel"]) >= 4.5 else text_hex_t
        accent_arrow = re.search(r"QToolButton#demoMenu::menu-indicator,QPushButton#link::menu-indicator\{image:url\(\"([^\"]+)\"\)", q)
        assert accent_arrow, theme_id
        accent_svg = Path(accent_arrow.group(1)).read_text(encoding="utf-8")
        assert ("stroke=\"%s\"" % expected_accent_arrow) in accent_svg, (theme_id, expected_accent_arrow, accent_svg)
        checked += 1
    # Enabled arrow uses text colour; disabled arrow uses weak colour.
    q100_lav = TH.stylesheet(colors, 100)
    text_hex = "#%02x%02x%02x" % tuple(int(colors["text"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    weak_hex = "#%02x%02x%02x" % tuple(int(colors["weak"].lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    down_url = re.search(r"QComboBox::down-arrow\{image:url\(\"([^\"]+)\"\)", q100_lav).group(1)
    dis_url = re.search(r"QComboBox::down-arrow:disabled\{image:url\(\"([^\"]+)\"\)", q100_lav).group(1)
    assert ('stroke="%s"' % text_hex) in Path(down_url).read_text(encoding="utf-8")
    assert ('stroke="%s"' % weak_hex) in Path(dis_url).read_text(encoding="utf-8")
    assert Path(down_url).parent == asset_dir
    # apply_stylesheet old/new signatures
    w = QWidget(); TH.apply_stylesheet(w, colors); assert w.styleSheet() == q100_lav
    TH.apply_stylesheet(w, colors, font_scale=150); assert w.styleSheet() == q150
    w.deleteLater(); pump(0.02)
    return {"themes": len(THEMES), "font_sizes": expected_sets, "min_height_px_base": base_heights,
            "assets_checked_per_theme": checked, "urls_at_150": len(urls), "down_arrow_text_color": text_hex,
            "down_arrow_disabled_color": weak_hex}


def test_combobox_real_measure_render():
    details = []; row_heights = {}; screenshots = []
    for pct in (100, 150):
        for lang in ("zh-CN", "en-US"):
            lang_short = "zh" if lang == "zh-CN" else "en"
            items = ZH_ITEMS if lang == "zh-CN" else EN_ITEMS
            long_items = ZH_LONG if lang == "zh-CN" else EN_LONG
            for theme_id in ("lavender", "graphite"):
                w, colors, kind = make_widget(theme_id, pct)
                lay = w.layout()
                normal = QComboBox(); normal.setObjectName("comboNormal")
                for i, text in enumerate(items):
                    normal.addItem(text, {"value": "v%d" % i, "index": i})
                normal.setCurrentIndex(4 if len(items) > 4 else 0)
                lay.addWidget(normal)
                editable = QComboBox(); editable.setObjectName("comboEditable"); editable.setEditable(True)
                editable.addItem("FWD", 1); editable.addItem("REV", 2); editable.setCurrentIndex(0)
                lay.addWidget(editable)
                disabled = QComboBox(); disabled.setObjectName("comboDisabled")
                disabled.addItem("FWD · 行发列收" if lang == "zh-CN" else "FWD · Row Tx Col Rx", 1)
                disabled.addItem("REV", 2); disabled.setEnabled(False)
                lay.addWidget(disabled)
                compact = QComboBox(); compact.setObjectName("comboCompactLong")
                for i, text in enumerate(long_items):
                    compact.addItem(text, "long%d" % i)
                compact.setCurrentIndex(0); compact.setFixedWidth(110)
                lay.addWidget(compact)
                extreme_text = (ZH_LONG[2] if lang == "zh-CN" else EN_LONG[2]) * 3
                extreme = QComboBox(); extreme.setObjectName("comboExtreme")
                extreme.addItem(long_items[0], "short"); extreme.addItem(extreme_text, "extreme")
                extreme.setFixedWidth(110); lay.addWidget(extreme)
                # Menu-bearing buttons in the same theme/widget.
                menu = QMenu(w)
                menu.addAction("打开记录" if lang == "zh-CN" else "Open Record")
                menu.addAction("仿真 Simulation" if lang == "zh-CN" else "Simulation")
                tb = QToolButton(); tb.setText("添加模拟板" if lang == "zh-CN" else "Add simulated board")
                tb.setPopupMode(QToolButton.InstantPopup); tb.setMenu(menu); tb.setObjectName("comboToolButton")
                lay.addWidget(tb, 0, Qt.AlignLeft)
                pb = QPushButton("仿真 Simulation" if lang == "zh-CN" else "Simulation")
                pb.setObjectName("comboPushButton"); pb.setMenu(menu); pb.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
                lay.addWidget(pb, 0, Qt.AlignLeft)
                welcome = QToolButton(); welcome.setObjectName("welcomeAction")
                welcome.setText("添加模拟板" if lang == "zh-CN" else "Add simulated board")
                welcome.setIcon(TH.icon("chip", colors["text"])); welcome.setIconSize(QSize(18, 18))
                welcome.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                welcome.setPopupMode(QToolButton.InstantPopup); welcome.setMenu(menu)
                lay.addWidget(welcome, 0, Qt.AlignLeft)
                demo = QToolButton(); demo.setObjectName("demoMenu")
                demo.setText("示例… Examples" if lang == "zh-CN" else "Examples…")
                demo.setPopupMode(QToolButton.InstantPopup); demo.setMenu(menu)
                lay.addWidget(demo, 0, Qt.AlignLeft)
                lay.addStretch(1)
                w.show(); pump(0.08)
                # Snapshot the model before any helper runs.
                combos = [normal, editable, disabled, compact, extreme]
                snapshot = {}
                for c in combos:
                    snapshot[id(c)] = (c.count(), c.currentIndex(),
                                       [(c.itemText(i), c.itemData(i), c.itemIcon(i).isNull()) for i in range(c.count())])
                DD.refresh_dropdown_layouts(w, pct, fit=None, include_menus=True, include_buttons=True)
                for c in (normal, editable, disabled):
                    DD.apply_combo_layout(c, pct, fit="current")
                for c in (compact, extreme):
                    DD.apply_combo_layout(c, pct, fit=None)
                pump(0.08)
                pb.setFixedWidth(pb.sizeHint().width()); pump(0.04)
                img = w.grab().toImage().convertToFormat(QImage.Format_RGB32)
                state_path = SCREEN / ("combo_state_%s_%s_%d.png" % (lang_short, theme_id, pct))
                w.grab().save(str(state_path)); screenshots.append(state_path.name)
                # Pixel check each visible combo.
                for c in (normal, editable, disabled):
                    m = DD.measure_combo(c, pct)
                    assert m["gap_ok"] and m["text_arrow_gap"] >= 6, (lang, theme_id, pct, c.objectName(), m)
                    assert not m["text_arrow_overlap"] and not m["current_clipped"], m
                    px = check_combo_pixels(img, w, c, m, colors)
                    details.append({"pct": pct, "lang": lang, "theme": theme_id, "control": c.objectName(),
                                    "gap": m["text_arrow_gap"], "arrow_zone": m["arrow_zone_width"],
                                    "font_px": m["font_px"], "size": m["size"], "ink_gap": px["ink_gap"]})
                # Enabled vs disabled arrow colour (text vs weak) from real pixels.
                m_norm = DD.measure_combo(normal, pct); m_dis = DD.measure_combo(disabled, pct)
                pos_n = normal.mapTo(w, QPoint(0, 0)); pos_d = disabled.mapTo(w, QPoint(0, 0))
                rn = QRect(pos_n.x() + m_norm["arrow_rect"][0], pos_n.y() + m_norm["arrow_rect"][1], m_norm["arrow_rect"][2], m_norm["arrow_rect"][3])
                rd = QRect(pos_d.x() + m_dis["arrow_rect"][0], pos_d.y() + m_dis["arrow_rect"][1], m_dis["arrow_rect"][2], m_dis["arrow_rect"][3])
                bg_panel = QColor(colors["panel"]); text_c = QColor(colors["text"]); weak_c = QColor(colors["weak"])
                d_norm_text = arrow_color_distance(img, w.width(), w.height(), (rn.x(), rn.y(), rn.width(), rn.height()), text_c, bg_panel)
                d_norm_weak = arrow_color_distance(img, w.width(), w.height(), (rn.x(), rn.y(), rn.width(), rn.height()), weak_c, bg_panel)
                d_dis_weak = arrow_color_distance(img, w.width(), w.height(), (rd.x(), rd.y(), rd.width(), rd.height()), weak_c, bg_panel)
                d_dis_text = arrow_color_distance(img, w.width(), w.height(), (rd.x(), rd.y(), rd.width(), rd.height()), text_c, bg_panel)
                assert d_norm_text <= d_norm_weak + 2, ("enabled arrow not text colour", theme_id, d_norm_text, d_norm_weak)
                assert d_dis_weak <= d_dis_text + 2, ("disabled arrow not weak colour", theme_id, d_dis_weak, d_dis_text)
                # Button pixels including tight QPushButton hint width and borderless welcome/demo styles.
                btn_bgs = {"comboToolButton": QColor(colors["panel"]), "comboPushButton": QColor(colors["panel"]),
                           "welcomeAction": QColor(colors["bg"]), "demoMenu": QColor(colors["bg"])}
                for b in (tb, pb, welcome, demo):
                    mb = DD.measure_button(b, pct)
                    assert mb["gap_ok"] and mb["indicator_gap"] >= 6, (lang, theme_id, pct, b.objectName(), mb)
                    assert mb["fits"], (lang, theme_id, pct, b.objectName(), mb)
                    px = check_button_pixels(img, w, b, mb, colors, btn_bgs.get(b.objectName()))
                    details.append({"pct": pct, "lang": lang, "theme": theme_id, "control": b.objectName() or "toolbutton",
                                    "gap": mb["indicator_gap"], "ink_gap": px["gap"], "fits": mb["fits"],
                                    "required": mb["required_width"], "effective": mb["effective_width"]})
                # Expanded popup of the compact long combo: wider than collapsed, bounded by the available screen.
                avail = DD.available_screen_rect(compact)
                mc = DD.measure_combo(compact, pct)
                assert compact.width() == 110, ("compact width changed", compact.width())
                assert mc["popup_desired_width"] > compact.width() + 80, mc
                assert mc["popup_width"] <= avail.width() and mc["popup_fits"], mc
                compact.showPopup(); pump(0.12)
                view = compact.view(); popup_win = view.window()
                pgeo = popup_win.geometry()
                assert pgeo.width() > compact.width(), ("popup not wider than collapsed", pgeo.getRect(), compact.width())
                assert pgeo.width() <= avail.width() + 1, ("popup wider than available screen", pgeo.getRect(), avail.getRect())
                assert pgeo.left() >= avail.left() - 1 and pgeo.right() <= avail.right() + 1, ("popup off-screen", pgeo.getRect(), avail.getRect())
                pop_img = popup_win.grab(); pop_path = SCREEN / ("combo_expanded_%s_%s_%d.png" % (lang_short, theme_id, pct))
                pop_img.save(str(pop_path)); screenshots.append(pop_path.name)
                rows = [view.sizeHintForRow(i) for i in range(compact.count())]
                assert all(h > 0 for h in rows), rows
                row_heights.setdefault(pct, []).extend(rows)
                assert view.model().rowCount() == compact.count()
                view.window().hide(); compact.hidePopup(); pump(0.06)
                # Extreme content must clamp to the available screen and keep the full stored text.
                me = DD.measure_combo(extreme, pct)
                assert me["clipped_items"], me["clipped_items"]
                extreme.showPopup(); pump(0.12)
                ewin = extreme.view().window(); egeo = ewin.geometry()
                assert egeo.width() <= avail.width() + 1 and egeo.left() >= avail.left() - 1 and egeo.right() <= avail.right() + 1, (egeo.getRect(), avail.getRect())
                if pct == 150:
                    epath = SCREEN / ("combo_clamped_%s_%s.png" % (lang_short, theme_id))
                    ewin.grab().save(str(epath)); screenshots.append(epath.name)
                ewin.hide(); extreme.hidePopup(); pump(0.06)
                # Verify the model was never changed and no trailing spaces were appended.
                for c in combos:
                    after = (c.count(), c.currentIndex(),
                             [(c.itemText(i), c.itemData(i), c.itemIcon(i).isNull()) for i in range(c.count())])
                    assert after == snapshot[id(c)], ("combo model mutated", c.objectName(), snapshot[id(c)], after)
                for c in combos:
                    for i in range(c.count()):
                        assert not c.itemText(i).endswith(" "), (c.objectName(), i)
                details.append({"pct": pct, "lang": lang, "theme": theme_id, "popup_width": pgeo.width(),
                                "popup_avail": avail.width(), "row_heights": rows, "extreme_clipped": me["clipped_items"],
                                "model_unchanged": True})
                w.hide(); w.deleteLater(); pump(0.05)
    assert min(row_heights[150]) > min(row_heights[100]), (row_heights[100][:3], row_heights[150][:3])
    return {"configs": 8, "details": details, "row_height_min": {str(k): min(v) for k, v in row_heights.items()},
            "screenshots": screenshots}


def test_real_widget_scale_sequence_no_drift():
    w, colors, kind = make_widget("lavender", 100, size=(640, 180))
    combo = QComboBox(); combo.setObjectName("sequenceCombo")
    for i, text in enumerate(ZH_ITEMS):
        combo.addItem(text, {"value": "seq%d" % i, "index": i})
    combo.setCurrentIndex(4)
    w.layout().addWidget(combo)
    compact = QComboBox(); compact.setObjectName("sequenceCompact")
    for i, text in enumerate(ZH_LONG):
        compact.addItem(text, "long%d" % i)
    compact.setFixedWidth(110); w.layout().addWidget(compact)
    w.layout().addStretch(1)
    w.show(); pump(0.08)
    def apply(pct):
        w.setStyleSheet(TH.stylesheet(colors, pct)); pump(0.03)
        DD.apply_combo_layout(combo, pct, fit="current")
        DD.apply_combo_layout(compact, pct, fit=None)
        pump(0.06)
        m = DD.measure_combo(combo, pct); mc = DD.measure_combo(compact, pct)
        return {"percent": pct, "font_px": m["font_px"], "gap": m["text_arrow_gap"], "gap_ok": m["gap_ok"],
                "arrow_zone": m["arrow_zone_width"], "required": m["required_width"], "min_width": combo.minimumWidth(),
                "popup_width": m["popup_width"], "current_clipped": m["current_clipped"], "fits": m["fits_current"],
                "compact_width": compact.width(), "compact_popup": mc["popup_width"],
                "items": [(combo.itemText(i), combo.itemData(i)) for i in range(combo.count())],
                "current": combo.currentIndex()}
    base = apply(100)
    seq = {}
    for pct in (150, 90, 100):
        seq[pct] = apply(pct)
    assert seq[100] == base, ("100->150->90->100 drifted", base, seq[100])
    assert base["font_px"] == 13 and base["arrow_zone"] == 24 and base["gap"] == 6 and base["gap_ok"], base
    assert seq[150]["font_px"] == 20 and seq[150]["arrow_zone"] == 36 and seq[150]["gap"] == 9, seq[150]
    assert seq[90]["font_px"] == 12 and seq[90]["arrow_zone"] == 22 and seq[90]["gap"] == 6, seq[90]
    history = []
    current = 100
    for _ in range(20):
        current = FS.step_percent(current, 1); history.append(current)
        r = apply(current)
        assert r["gap"] >= 6 and r["gap_ok"] and not r["current_clipped"] and r["fits"], (current, r)
        assert r["min_width"] == min(r["required"], DD.available_screen_rect(combo).width()), (current, r)
        assert r["compact_width"] == 110, (current, r["compact_width"])
        assert r["items"] == base["items"] and r["current"] == base["current"]
    for _ in range(20):
        current = FS.step_percent(current, -1)
        r = apply(current)
        assert r["gap"] >= 6 and r["gap_ok"] and r["fits"], (current, r)
        assert r["items"] == base["items"] and r["current"] == base["current"]
    assert current == 90
    final = apply(100)
    assert final == base, ("20 zoom steps drifted", base, final)
    w.hide(); w.deleteLater(); pump(0.04)
    return {"sequence": {"100": base, "150": seq[150], "90": seq[90], "back_100": final},
            "zoom_steps": 40, "min_gap": 6, "history_start": history[:3], "history_end": history[-3:]}


def build_slot_menu(w, colors, lang):
    zh = lang == "zh-CN"
    m = QMenu(w); m.setObjectName("wb03SlotMenu")
    m.addAction("打开记录" if zh else "Open Record")
    m.addAction("长菜单项：采集模式与速率" if zh else "Long item: mode and rate")
    chk = m.addAction("仿真 Simulation" if zh else "Simulation"); chk.setCheckable(True); chk.setChecked(True)
    icon_act = m.addAction(TH.icon("records", colors["text"]), "设备健康" if zh else "Device health")
    icon_chk = m.addAction(TH.icon("calib", colors["text"]), "标定曲线" if zh else "Calibration curve")
    icon_chk.setCheckable(True); icon_chk.setChecked(True)
    sub = QMenu("子菜单 Submenu" if zh else "Submenu", m); sub.setObjectName("wb03SlotSub"); sub.addAction("子项" if zh else "Child")
    m.addMenu(sub)
    m.addSeparator()
    sc = m.addAction("打开命令面板" if zh else "Open Palette"); sc.setShortcut("Ctrl+Shift+P")
    sub2 = QMenu("速度" if zh else "Speed", m); sub2.setObjectName("wb03SlotSub2"); sub2.addAction("子项" if zh else "Child")
    both = m.addMenu(sub2); both.setShortcut("Ctrl+K")
    return m


def snapshot_menu(menu):
    return [(a.text(), a.shortcut().toString(), bool(a.isCheckable()), bool(a.isChecked()),
             a.menu() is not None, bool(a.isSeparator())) for a in menu.actions()]


def test_menu_real_slots_and_520():
    details = []; screenshots = []
    for pct in (100, 150):
        for lang in ("zh-CN", "en-US"):
            lang_short = "zh" if lang == "zh-CN" else "en"
            for theme_id in ("lavender", "graphite"):
                w, colors, kind = make_widget(theme_id, pct, size=(700, 420))
                menu = build_slot_menu(w, colors, lang)
                w.show(); pump(0.06)
                before = snapshot_menu(menu)
                applied = DD.apply_menu_layout(menu, pct, max_width=520)
                assert applied["preferred_width"] <= 520, (pct, lang, theme_id, applied["preferred_width"], applied["required_width"])
                assert not applied["clamped"], applied
                menu.popup(QPoint(30, 30)); pump(0.12)
                menu.setActiveAction(None); pump(0.05)
                mrep = DD.measure_menu(menu, pct, max_width=520)
                assert menu.width() <= 520 and menu.width() >= 200, (pct, lang, theme_id, menu.width())
                assert mrep["fits"] and not mrep["clamped"] and mrep["clipped_items"] == 0 and mrep["bounds_clipped"] == 0, (pct, lang, theme_id, {k: mrep[k] for k in ("preferred_width", "actual_size", "clipped_items", "bounds_clipped", "overlap_count", "fits")})
                assert mrep["overlap_count"] == 0, (pct, lang, theme_id, mrep["overlaps"])
                assert mrep["geometry_source"] == "actual", mrep["geometry_source"]
                for e in mrep["actions"]:
                    if e.get("separator"):
                        continue
                    assert not e["overlap"] and not e["clipped"] and not e["outside_menu"], (e["text"], e)
                    r = e["item_rect"]
                    assert r[0] >= 0 and r[0] + r[2] <= menu.width() + 1, (e["text"], r, menu.width())
                    ar = e["arrow_rect"]
                    if e["has_submenu"]:
                        assert ar[2] > 0 and ar[0] + ar[2] <= menu.width() - 2, (e["text"], ar, menu.width())
                    sr = e["shortcut_rect"]
                    if e["shortcut"]:
                        assert sr[2] > 0 and sr[0] + sr[2] <= menu.width() - 2, (e["text"], sr, menu.width())
                img = menu.grab().toImage().convertToFormat(QImage.Format_RGB32)
                counts = check_menu_pixels(img, menu, mrep, colors)
                # Selected/keyboard-active state: check and text must stay legible on the selected background.
                sel_action = next(a for a in menu.actions()
                                  if a.isCheckable() and not a.menu() and ("仿真" in a.text() or a.text() == "Simulation"))
                sel_entry = next(e for e in mrep["actions"] if not e.get("separator") and e["text"] == sel_action.text())
                menu.setActiveAction(sel_action); pump(0.06)
                sel_img = menu.grab().toImage().convertToFormat(QImage.Format_RGB32)
                sel_row = menu.actionGeometry(sel_action)
                sel_runs = ink_runs(sel_img, menu.width(), menu.height(), QColor(colors["selected"]),
                                    2, menu.width() - 3, sel_row.y() + 2, sel_row.y() + sel_row.height() - 3)
                assert sel_runs, ("selected item ink missing", sel_action.text())
                sel_groups = classify_menu_runs(sel_runs, sel_entry)
                assert sel_groups["leading"] and sel_groups["text"], ("selected check/text ink missing", sel_action.text(), sel_runs)
                sel_gap = min(r[0] for r in sel_groups["text"]) - max(r[1] for r in sel_groups["leading"]) - 1
                assert sel_gap >= 6, ("selected check/text gap < 6", sel_gap, sel_groups)
                menu.setActiveAction(None); pump(0.04)
                assert snapshot_menu(menu) == before, ("menu model mutated", before, snapshot_menu(menu))
                path = SCREEN / ("menu_520_%s_%s_%d.png" % (lang_short, theme_id, pct))
                menu.grab().save(str(path)); screenshots.append(path.name)
                details.append({"pct": pct, "lang": lang, "theme": theme_id, "width": menu.width(),
                                "preferred": mrep["preferred_width"], "required": mrep["required_width"],
                                "counts": counts, "overlaps": mrep["overlap_count"], "clipped": mrep["clipped_items"],
                                "bounds_clipped": mrep["bounds_clipped"], "selected_gap": sel_gap,
                                "model_unchanged": True})
                menu.hide(); w.hide(); w.deleteLater(); pump(0.05)
    # Overflow clamp: stays on-screen and exposes full text via tooltip without changing action text.
    over_details = []
    for pct in (100, 150):
        for lang in ("zh-CN", "en-US"):
            lang_short = "zh" if lang == "zh-CN" else "en"
            w, colors, kind = make_widget("lavender", pct, size=(700, 360))
            menu = QMenu(w); menu.setObjectName("wb03OverflowMenu")
            base_text = ("超长菜单项名称用于验证在五百二十像素宽度限制下菜单不脱离屏幕且完整文本可悬停访问" if lang == "zh-CN"
                         else "An extra long menu item used to verify the menu stays on screen within 520px and full text stays available on hover")
            for i in range(3):
                menu.addAction(base_text + " %d" % (i + 1))
            menu.addAction("普通项" if lang == "zh-CN" else "Plain item")
            w.show(); pump(0.06)
            before = snapshot_menu(menu)
            applied = DD.apply_menu_layout(menu, pct, max_width=520)
            assert applied["clamped"] and applied["preferred_width"] > 520, (pct, lang, applied["preferred_width"])
            menu.popup(QPoint(24, 24)); pump(0.12); menu.setActiveAction(None); pump(0.05)
            mrep = DD.measure_menu(menu, pct, max_width=520)
            screen_avail = QGuiApplication.primaryScreen().availableGeometry()
            assert menu.width() <= 520, (menu.width(), 520)
            assert (menu.geometry().left() >= screen_avail.left() and menu.geometry().right() <= screen_avail.right()
                    and menu.geometry().top() >= screen_avail.top() and menu.geometry().bottom() <= screen_avail.bottom()), (menu.geometry().getRect(), screen_avail.getRect())
            assert mrep["clamped"] and mrep["clipped_items"] > 0, mrep
            assert snapshot_menu(menu) == before, (before, snapshot_menu(menu))
            assert menu.toolTipsVisible(), "overflow menu must expose tooltips"
            for a in menu.actions():
                if a.isSeparator():
                    continue
                assert a.toolTip() == a.text(), (a.text(), a.toolTip())
            if pct == 150:
                path = SCREEN / ("menu_overflow_520_%s_%d.png" % (lang_short, pct))
                menu.grab().save(str(path)); screenshots.append(path.name)
            # A one-off max_width=520 must not stick after a later refresh without max_width.
            menu.hide(); pump(0.04)
            DD.apply_menu_layout(menu, pct, max_width=None)
            menu.popup(QPoint(24, 24)); pump(0.12); menu.setActiveAction(None); pump(0.04)
            avail2 = DD.available_screen_rect(menu)
            assert menu.width() > 520, ("stale max_width=520 remained", pct, lang, menu.width())
            assert menu.width() <= avail2.width() + 1, ("screen clamp missing after reset", menu.width(), avail2.width())
            over_details.append({"pct": pct, "lang": lang, "width": menu.width(), "preferred": mrep["preferred_width"],
                                 "clamped": bool(mrep["clamped"]), "clipped": mrep["clipped_items"],
                                 "bounds_clipped": mrep["bounds_clipped"], "tooltips_visible": bool(menu.toolTipsVisible()),
                                 "text_unchanged": True, "max_width_reset_width": menu.width()})
            menu.hide(); w.hide(); w.deleteLater(); pump(0.05)
    return {"fits_520_configs": len(details), "details": details, "overflow": over_details, "screenshots": screenshots}


def test_restart_theme_language_retention():
    with tempfile.TemporaryDirectory(prefix="wb03_retention_") as td:
        path = os.path.join(td, "settings.ini")
        qs = QSettings(path, QSettings.IniFormat)
        assert FS.write_percent(qs, 130) == 130
        assert FS.read_percent(QSettings(path, QSettings.IniFormat)) == 130, "restart keeps ui/font_scale"
        light_qss = TH.stylesheet(theme_colors("lavender")[0], font_scale=130)
        dark_qss = TH.stylesheet(theme_colors("graphite")[0], font_scale=130)
        light_sizes = re.findall(r"font-size:(\d+)px", light_qss)
        dark_sizes = re.findall(r"font-size:(\d+)px", dark_qss)
        assert light_sizes == dark_sizes, (light_sizes, dark_sizes)
        assert "font-size:17px;" in light_qss and "font-size:31px;" in light_qss
        assert FS.read_percent(QSettings(path, QSettings.IniFormat)) == 130, "theme change must not alter font scale"
        old_lang = i18n.current_language()
        try:
            assert i18n.set_language("en-US")
            en_qss = TH.stylesheet(theme_colors("lavender")[0], font_scale=130)
            assert re.findall(r"font-size:(\d+)px", en_qss) == light_sizes
            assert FS.read_percent(QSettings(path, QSettings.IniFormat)) == 130, "language change must not alter font scale"
        finally:
            i18n.set_language(old_lang)
        qs2 = QSettings(path, QSettings.IniFormat)
        assert FS.read_percent(qs2) == 130
        assert FS.write_percent(qs2, 150) == 150
        assert FS.read_percent(QSettings(path, QSettings.IniFormat)) == 150
        assert FS.write_percent(qs2, 90) == 90
        assert FS.read_percent(QSettings(path, QSettings.IniFormat)) == 90
        assert FS.write_percent(qs2, 100) == 100
        assert FS.read_percent(QSettings(path, QSettings.IniFormat)) == 100
        return {"settings_key": FS.SETTINGS_KEY, "restart_130": 130, "theme_kept_sizes": True,
                "language_kept_sizes": True, "restart_150": 150, "restart_90": 90, "restart_100": 100}


def main():
    global SCREEN
    OUT.mkdir(parents=True, exist_ok=True)
    SCREEN = OUT / "screenshots"; SCREEN.mkdir(parents=True, exist_ok=True)
    for name, fn in (
        ("font_scale_presets_settings_invalid", test_font_scale_presets_settings_invalid),
        ("scaled_helpers_and_no_cumulative", test_scaled_helpers_and_no_cumulative),
        ("qss_representative_font_sizes_and_assets", test_qss_representative_font_sizes_and_assets),
        ("combobox_real_measure_render", test_combobox_real_measure_render),
        ("real_widget_scale_sequence_no_drift", test_real_widget_scale_sequence_no_drift),
        ("menu_real_slots_and_520", test_menu_real_slots_and_520),
        ("restart_theme_language_retention", test_restart_theme_language_retention),
    ):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    screen = QGuiApplication.primaryScreen()
    out = {
        "ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
        "app_version": APP_VERSION, "platform": os.environ.get("QT_QPA_PLATFORM", ""),
        "language": "zh-CN/en-US", "themes": ["lavender", "graphite"],
        "font_scale_presets": list(FS.FONT_SCALE_PRESETS), "font_scale_percent": 100,
        "settings_key": FS.SETTINGS_KEY,
        "dpi": {"logical_dpi": round(float(screen.logicalDotsPerInch()), 2) if screen else None,
                "device_pixel_ratio": float(screen.devicePixelRatio()) if screen else None,
                "qt_scale_factor": os.environ.get("QT_SCALE_FACTOR", "")},
        "screen_available": list(screen.availableGeometry().getRect()) if screen else None,
        "window_logical": [768, 600],
        "screenshots": sorted(p.name for p in SCREEN.glob("*.png")),
        "results": RES,
    }
    (OUT / "font_dropdown_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
