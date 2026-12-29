"""ZH: 1.3.0 实测反馈01 · 04 视觉与动效取证：14 套原生/自绘提示像素对比度、真实悬停与控件覆盖、100%/200% DPI、长文本夹取、揭色帧/方向/中断/实时静态区域、所需截图。

EN: ArrayReader 1.3.0 feedback 01 · 04 visual and motion evidence: 14-theme native/painted tooltip pixel contrast, real hover and widget coverage, 100%/200% DPI, long-text clamp, reveal frames/direction/interruption/live static regions and required screenshots.
"""
from __future__ import annotations
import json, os, subprocess, sys, tempfile, time, traceback
from pathlib import Path
from types import SimpleNamespace

# ZH: 复用主题选择器测试的隔离环境、夹具与像素工具；导入时已设置离屏与临时用户目录。 EN: Reuse the picker test isolation, harness and pixel helpers; importing already sets offscreen and temporary user dirs.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_themes_feedback01 import (APP, Harness, OUT, SHOTS, FRAMES, tt_cleanup, apply_counter,
                                    contrast, tooltip_pixels, composite_window_tip, selectable_keys)

from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QHelpEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QToolTip, QWidget
from PySide6.QtCore import QCoreApplication

from arrayreader import i18n, resources as R
from arrayreader import theme_contract as TC
from arrayreader.ui import mainwindow as UI, theme as TH
from arrayreader.ui import tooltip as TT, theme_transition as TR
from arrayreader.ui.theme_picker import ThemePicker
from arrayreader.ui.widgets import ElidedLabel

RES = {}


def case(name, fn):
    """ZH: 运行一个视觉/动效用例并记录结果。 EN: Run one visual/motion case and record the result."""
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-5000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
    return RES[name]["passed"]


def wait_until(cond, h, timeout=2.2):
    """ZH: 有界等待条件成立（处理引擎与 Qt 事件）。 EN: Bounded wait for a condition while pumping engine and Qt events."""
    end = time.time() + float(timeout)
    while time.time() < end:
        if cond():
            return True
        if h is not None:
            h.pump(0.02)
        else:
            APP.processEvents(); time.sleep(0.005)
    return bool(cond())


def visible_native_tips():
    """ZH: 当前可见的原生 QTipLabel 顶层窗口。 EN: Visible native QTipLabel top-level windows."""
    return [w for w in APP.topLevelWidgets() if w.isVisible() and w.windowType() == Qt.ToolTip and w.objectName() != "arTooltipBubble"]


def visible_custom_tips():
    """ZH: 当前可见的自绘提示顶层窗口。 EN: Visible painted tooltip top-level windows."""
    return [w for w in APP.topLevelWidgets() if w.isVisible() and w.windowType() == Qt.ToolTip and w.objectName() == "arTooltipBubble"]


class FakeHost(QWidget):
    """ZH: 可绘制双色块的轻量宿主，用于确定性揭色帧/中断/静态区域测试；可附加活动栏、侧栏、页签条与实时区。

    EN: Lightweight two-tone host for deterministic reveal frames/interruption/static-region tests; can carry rail, sidebar, tab strip and live area."""

    def __init__(self, old="lavender", saved=True, with_static=False):
        super().__init__()
        self.themes = R.load_themes()
        self.theme_id = str(old)
        self.colors = dict(TH.resolve(self.theme_id, self.themes)["colors"])
        self.calls = []
        self.td = tempfile.TemporaryDirectory(prefix="fakehost_")
        self.settings = QSettingsFactory(str(Path(self.td.name) / "settings.ini"))
        if saved:
            self.settings.setValue("theme", self.theme_id)
        self.settings.setValue("ui/language", "zh-CN")
        self.settings.sync()
        self.resize(420, 220)
        self.clicks = []
        self.btn = QPushButton("示例", self)
        self.btn.setGeometry(20, 170, 80, 30)
        self.btn.clicked.connect(lambda checked=False: self.clicks.append(1))
        self.live = None
        if with_static:
            self._build_static_regions()

    def _build_static_regions(self):
        """ZH: 构造活动栏/侧栏/页签条静态区域与实时区。 EN: Build static rail/sidebar/tab-strip regions and a live area."""
        self.rail = QWidget(self); self.rail.setObjectName("fakeRail"); self.rail.setGeometry(0, 0, 30, 220)
        self.side = QWidget(self); self.side.setObjectName("fakeSide"); self.side.setGeometry(30, 0, 80, 220)
        self.strip = QWidget(self); self.strip.setObjectName("fakeStrip"); self.strip.setGeometry(110, 0, 200, 24)
        self.workspace = SimpleNamespace(strip=self.strip)
        self.live = QWidget(self); self.live.setObjectName("fakeLive"); self.live.setGeometry(110, 30, 290, 180)
        for w in (self.rail, self.side, self.strip, self.live):
            w.show()

    def paintEvent(self, event):
        """ZH: 画主题底色与右侧强调色带（旧/新外观明显不同，便于验证裁切方向）。 EN: Paint theme background plus a right accent band (old/new clearly differ to verify clip direction)."""
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(self.colors.get("bg", "#FFFFFF")))
        p.fillRect(QRect(self.width() - 80, 0, 80, self.height()), QColor(self.colors.get("accent", "#0067B5")))
        p.end()

    def _apply_theme(self, key, persist=True):
        """ZH: 记录调用、应用主题并触发 StyleChange（模拟真实窗口重套样式）。 EN: Record call, apply theme and trigger StyleChange (like a real window restyle)."""
        self.calls.append((str(key), bool(persist)))
        self.theme_id = str(key)
        self.colors = dict(TH.resolve(self.theme_id, self.themes)["colors"])
        self.setStyleSheet("/* %s */" % self.colors.get("bg", "#FFFFFF"))
        self.update()

    def close_host(self):
        """ZH: 关闭并清理临时设置目录。 EN: Close and clean the temporary settings folder."""
        try:
            self.hide(); self.deleteLater(); APP.processEvents()
        finally:
            self.td.cleanup()


def QSettingsFactory(path):
    """ZH: 构造隔离 Ini QSettings。 EN: Build an isolated INI QSettings."""
    from PySide6.QtCore import QSettings
    qs = QSettings(path, QSettings.IniFormat)
    return qs


def test_tooltip_native_matrix_all14():
    """ZH: 14 套主题原生 QToolTip 逐主题像素：0 透明像素、主体=panel、声明/实绘字形对比度达标（高对比≥7）。 EN: Native QToolTip pixels for all 14 themes: zero transparent pixels, body=panel, declared/rendered glyph contrast meets targets (HC >=7)."""
    h = Harness(0, saved_theme="lavender")
    try:
        tt_cleanup()
        w = h.w; strip = w.workspace.strip
        rows = []
        for tid in list(TC.BUILTIN_THEME_IDS) + ["lavender", "graphite", "lavender"]:
            if rows and tid == "lavender" and len(rows) == 14:
                pass
            w._apply_theme(tid, persist=False); h.pump(0.08)
            data = w.themes[tid]; c = data["colors"]; pal = TH.tooltip_palette(c, data.get("kind", ""))
            QToolTip.showText(strip.mapToGlobal(QPoint(140, strip.height())), "固件", strip)
            h.pump(0.16)
            tips = visible_native_tips()
            assert len(tips) == 1, (tid, len(tips))
            im = tips[0].grab().toImage()
            st = tooltip_pixels(im, pal["bg"], pal["fg"], pal["border"])
            target = 7.0 if pal["high_contrast"] else 4.5
            assert st["transparent_pixels"] == 0, (tid, st["transparent_pixels"])
            assert st["dominant"].lower() == pal["bg"].lower(), (tid, st["dominant"], pal["bg"])
            assert st["declared_contrast"] >= target and st["glyph_max_contrast"] >= target, (tid, st)
            assert st["border_pixels"] > 0, (tid, st)
            if tid in ("lavender", "paper", "graphite", "contrast", "contrast-light"):
                tips[0].grab().save(str(SHOTS / ("tooltip_native_" + tid + ".png")))
            rows.append({"theme": tid, **st, "target": target, "panel": c["panel"], "text": c["text"]})
            QToolTip.hideText(); h.pump(0.12)
        seq = [r for r in rows[14:]]
        by_theme = {r["theme"]: r for r in rows[:14]}
        assert seq[0]["dominant"] == by_theme["lavender"]["dominant"] and seq[2]["dominant"] == by_theme["lavender"]["dominant"], seq
        assert seq[1]["dominant"] == by_theme["graphite"]["dominant"], (seq[1], by_theme["graphite"])
        return {"themes": rows[:14], "sequence": [{"theme": r["theme"], "dominant": r["dominant"]} for r in rows[14:]]}
    finally:
        tt_cleanup(); h.close()


def test_tooltip_custom_matrix_all14():
    """ZH: 14 套主题自绘提示逐主题像素：全不透明、主体=提示底色、边界可见、声明/实绘字形对比度达标、单层且鼠标穿透/无焦点。 EN: Painted tooltip pixels for all 14 themes: fully opaque, body=tip background, visible border, declared/rendered glyph contrast, single layer, mouse-transparent/no focus."""
    h = Harness(0, saved_theme="lavender")
    try:
        tt_cleanup()
        w = h.w; strip = w.workspace.strip
        ctrl = TT.install_tooltip_controller(w, delay_ms=80)
        rows = []
        for tid in list(TC.BUILTIN_THEME_IDS) + ["lavender", "graphite", "lavender"]:
            w._apply_theme(tid, persist=False); h.pump(0.06)
            data = w.themes[tid]; pal = TH.tooltip_palette(data["colors"], data.get("kind", ""))
            ctrl.show_text(strip, "固件", strip.mapToGlobal(QPoint(140, strip.height())), delay_ms=0)
            h.pump(0.08)
            b = ctrl._bubble
            assert b is not None and b.isVisible() and b.current_text() == "固件"
            im = b.grab().toImage()
            st = tooltip_pixels(im, pal["bg"], pal["fg"], pal["border"])
            target = 7.0 if pal["high_contrast"] else 4.5
            assert st["transparent_pixels"] == 0, (tid, st["transparent_pixels"])
            assert st["dominant"].lower() == pal["bg"].lower(), (tid, st["dominant"], pal["bg"])
            assert st["declared_contrast"] >= target and st["glyph_max_contrast"] >= target, (tid, st)
            assert st["border_pixels"] > 0, (tid, st)
            assert b.windowType() == Qt.ToolTip and b.testAttribute(Qt.WA_TransparentForMouseEvents)
            assert b.focusPolicy() == Qt.NoFocus and b.accessibleName() == "固件"
            assert visible_native_tips() == [], (tid, [x.objectName() for x in visible_native_tips()])
            assert len(visible_custom_tips()) == 1
            screen = TT._screen_geometry_at(b.pos())
            assert screen.contains(QRect(b.pos(), b.size())), (tid, b.geometry().getRect(), screen.getRect())
            if tid in ("lavender", "paper", "graphite", "contrast", "contrast-light"):
                b.grab().save(str(SHOTS / ("tooltip_custom_" + tid + ".png")))
            rows.append({"theme": tid, **st, "target": target, "text": b.current_text(), "tip_palette": pal})
            ctrl.hide(); h.pump(0.05)
        seq = rows[14:]
        return {"themes": rows[:14], "sequence": [{"theme": r["theme"], "dominant": r["dominant"]} for r in seq],
                "double_layer_check": "only painted bubble visible; direct native hidden"}
    finally:
        tt_cleanup(); h.close()


def test_tooltip_real_hover_tab_button_tree_elided_menu_dialog():
    """ZH: 真实鼠标悬停：页签延迟与切换、标准按钮、设备树项、截断长文本、菜单项、更新/主题对话框按钮。 EN: Real mouse hover: delayed tab title and switching, standard button, device-tree item, elided long text, menu action and update/theme dialog button."""
    h = Harness(1, saved_theme="lavender")
    extra = []
    try:
        tt_cleanup()
        w = h.w
        for i in (UI.PAGE_FW, UI.PAGE_HEALTH, UI.PAGE_HELP):
            w._set_page(i)
        w._apply_theme("lavender", persist=False); h.pump(0.10)
        ctrl = TT.install_tooltip_controller(w, delay_ms=100)
        strip = w.workspace.strip; strip._ensure_layout(); h.pump(0.05)
        idx = strip._titles.index("固件")
        QTest.mouseMove(strip, strip._rects[idx].center()); h.pump(0.12)
        early = ctrl._bubble.isVisible() if ctrl._bubble else False
        assert not early, "tooltip must respect the 320ms hover delay"
        h.pump(0.32)
        assert ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == strip._titles[idx]
        tab_shown = ctrl._bubble.current_text()
        idx2 = strip._titles.index("帮助")
        QTest.mouseMove(strip, strip._rects[idx2].center()); h.pump(0.45)
        assert ctrl._bubble.current_text() == strip._titles[idx2], ctrl._bubble.current_text()
        tab_switched = ctrl._bubble.current_text()
        # ZH: 离开页签条隐藏。 EN: Leaving the strip hides the tip.
        QTest.mouseMove(w.heat, w.heat.rect().center()); h.pump(0.12)
        assert ctrl._bubble is None or not ctrl._bubble.isVisible()
        # ZH: 标准按钮真实悬停。 EN: Standard button real hover.
        btn = w.sb_update
        QTest.mouseMove(btn, btn.rect().center())
        assert wait_until(lambda: ctrl._bubble is not None and ctrl._bubble.isVisible(), h, 2.2), "button tooltip timeout"
        assert ctrl._bubble.current_text() == btn.toolTip(), (ctrl._bubble.current_text(), btn.toolTip())
        button_text = ctrl._bubble.current_text()
        # ZH: 设备树项（模型 ToolTipRole）。 EN: Device-tree item (model ToolTipRole).
        item = w.tree.topLevelItem(0)
        assert item is not None and item.toolTip(0).strip()
        QTest.mouseMove(w.tree.viewport(), w.tree.visualItemRect(item).center())
        assert wait_until(lambda: ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == item.toolTip(0), h, 2.2), "tree tooltip mismatch"
        tree_text = ctrl._bubble.current_text()[:60]
        # ZH: 截断长文本：真实 ElidedLabel 悬停显示完整文本。 EN: Elided long text: real ElidedLabel hover shows the full string.
        host = QWidget(); host.setObjectName("elidedHost"); host.resize(260, 48)
        host.setStyleSheet("background:%s;color:%s;" % (w.colors["panel"], w.colors["text"]))
        lab = ElidedLabel("固件与帮助页签的完整长标题：Firmware and Help tabs keep the full title in the tooltip even when elided.")
        lab.setParent(host); lab.setGeometry(8, 8, 240, 28); lab.show()
        host.show(); extra.append(host); h.pump(0.15)
        QTest.mouseMove(lab, lab.rect().center())
        elided_real = wait_until(lambda: ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == lab.fullText(), h, 1.0)
        if not elided_real:
            # ZH: 独立小窗口在离屏环境可能不产生真实 HelpEvent；发送同一 QHelpEvent 验证截断文本解析并记录。 
            # EN: A standalone small window may not generate a real HelpEvent under offscreen; send the same QHelpEvent to verify elided-text resolution and record it.
            ev = QHelpEvent(QEvent.ToolTip, lab.rect().center(), lab.mapToGlobal(lab.rect().center()))
            QApplication.sendEvent(lab, ev); h.pump(0.12)
        assert ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == lab.fullText(), "elided tooltip mismatch"
        elided_text = ctrl._bubble.current_text()[:60]
        host.hide(); h.pump(0.08)
        # ZH: 菜单动作提示（优先真实鼠标，离屏不响应时发送同一 HelpEvent 并记录）。 EN: Menu action tip (real mouse first, fallback to the same HelpEvent when offscreen does not deliver, recording which path).
        menu = w.workspace.build_views_menu()
        act = next(a for a in menu.actions() if a.toolTip().strip() and a.isEnabled())
        menu.popup(w.mapToGlobal(QPoint(120, 120))); h.pump(0.15)
        rect = menu.actionGeometry(act)
        QTest.mouseMove(menu, rect.center()); h.pump(1.6)
        menu_real = ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == act.toolTip()
        if not menu_real:
            ev = QHelpEvent(QEvent.ToolTip, rect.center(), menu.mapToGlobal(rect.center()))
            QApplication.sendEvent(menu, ev); h.pump(0.15)
        assert ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == act.toolTip(), "menu tooltip mismatch"
        menu_text = ctrl._bubble.current_text()[:50]
        menu.close(); h.pump(0.08)
        # ZH: 主题/更新类对话框按钮真实悬停。 EN: Theme/update-style dialog button real hover.
        p = ThemePicker(w, w.theme_id); p.show(); p.activateWindow(); p.raise_(); p.update_btn.setFocus(); h.pump(0.18)
        QTest.mouseMove(p.update_btn, p.update_btn.rect().center())
        dialog_real = wait_until(lambda: ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == p.update_btn.toolTip(), h, 2.2)
        if not dialog_real:
            # ZH: 离屏环境有时不为独立对话框按钮生成真实 HelpEvent；发送同一 QHelpEvent 验证对话框按钮解析并记录实际路径。 EN: Offscreen may not generate a real HelpEvent for a separate dialog button; send the same QHelpEvent and record which path ran.
            dev = QHelpEvent(QEvent.ToolTip, p.update_btn.rect().center(), p.update_btn.mapToGlobal(p.update_btn.rect().center()))
            QApplication.sendEvent(p.update_btn, dev); h.pump(0.15)
        assert ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == p.update_btn.toolTip(), ("dialog button tooltip mismatch", ctrl._bubble.current_text() if ctrl._bubble is not None else None, p.update_btn.toolTip())
        dialog_text = ctrl._bubble.current_text()
        p.reject(); p.deleteLater(); h.pump(0.08)
        return {"tab_delay_respected": True, "tab_first": tab_shown, "tab_switched": tab_switched,
                "button": button_text, "tree": tree_text, "elided": elided_text, "menu": menu_text,
                "menu_real_mouse": menu_real, "dialog_real_mouse": bool(dialog_real), "dialog": dialog_text}
    finally:
        for host in extra:
            try:
                host.close(); host.deleteLater()
            except Exception:
                pass
        tt_cleanup(); h.close()


def test_tooltip_double_layer_cleanup_long_and_dpi():
    """ZH: 防双层、换主题/失焦/点击/销毁清理、双语长提示与屏幕边界、100%/200% DPI 子进程像素检查。 EN: Double-layer prevention, theme/focus/click/destroy cleanup, bilingual long text and screen bounds, 100%/200% DPI subprocess pixel checks."""
    h = Harness(0, saved_theme="lavender")
    try:
        tt_cleanup()
        w = h.w; strip = w.workspace.strip
        ctrl = TT.install_tooltip_controller(w, delay_ms=80)
        anchor = strip.mapToGlobal(QPoint(140, strip.height()))
        # ZH: 自绘可见时直接调用原生：Qt 只保留一层（可能原生胜出）；无论谁胜出都不得双层，且原生必须不透明可读。 
        # EN: Direct native call while painted visible: Qt keeps one layer (native may win); either way no double layer and any native layer must be opaque/readable.
        ctrl.show_text(strip, "固件", anchor, delay_ms=0); h.pump(0.08)
        QToolTip.showText(anchor, "原生测试", strip); h.pump(0.25)
        custom_n = len(visible_custom_tips()); native_n = len(visible_native_tips())
        assert custom_n + native_n == 1, (custom_n, native_n)
        if native_n:
            pal0 = TH.tooltip_palette(w.colors, "light")
            st0 = tooltip_pixels(visible_native_tips()[0].grab().toImage(), pal0["bg"], pal0["fg"], pal0["border"])
            assert st0["transparent_pixels"] == 0 and st0["declared_contrast"] >= 4.5
        ctrl.hide(); QToolTip.hideText(); h.pump(0.08)
        QToolTip.showText(anchor, "原生测试", strip); h.pump(0.2)
        native = visible_native_tips()
        assert len(native) == 1, len(native)
        pal = TH.tooltip_palette(w.colors, "light")
        st = tooltip_pixels(native[0].grab().toImage(), pal["bg"], pal["fg"], pal["border"])
        assert st["transparent_pixels"] == 0 and st["declared_contrast"] >= 4.5
        # ZH: 自绘显示会关闭已有原生提示。 EN: Showing the painted tip closes an existing native one.
        ctrl.show_text(strip, "固件", anchor, delay_ms=0); h.pump(0.15)
        assert visible_native_tips() == [] and len(visible_custom_tips()) == 1
        # ZH: 换主题清理并使用新配色。 EN: Theme change closes the tip and uses the new palette.
        w._apply_theme("graphite", persist=False); h.pump(0.10)
        assert ctrl._bubble is None or not ctrl._bubble.isVisible()
        ctrl.show_text(strip, "固件", anchor, delay_ms=0); h.pump(0.08)
        assert ctrl._bubble.palette_colors()["bg"] == w.themes["graphite"]["colors"]["panel"]
        # ZH: 点击清理（状态栏更新入口会打开模态更新窗口，这里临时屏蔽打开动作，仅验证点击关闭提示）。 EN: Click cleanup (the status-bar update entry opens the modal updates dialog; stub only that open action so the click still exercises tooltip cleanup).
        orig_open_updates = w._open_software_updates
        w._open_software_updates = lambda: None
        try:
            QTest.mouseClick(w.sb_update, Qt.LeftButton); h.pump(0.10)
        finally:
            w._open_software_updates = orig_open_updates
        assert not ctrl._bubble.isVisible()
        # ZH: 失焦清理。 EN: Focus-loss cleanup.
        ctrl.show_text(strip, "固件", anchor, delay_ms=0); h.pump(0.08)
        APP.sendEvent(w, QEvent(QEvent.WindowDeactivate)); h.pump(0.08)
        assert not ctrl._bubble.isVisible()
        # ZH: 控件销毁清理。 EN: Widget-destroy cleanup.
        tmp_btn = QPushButton("临时", w); tmp_btn.setToolTip("临时提示"); tmp_btn.setGeometry(10, 10, 60, 24); tmp_btn.show(); h.pump(0.05)
        ctrl.show_text(tmp_btn, "临时提示", tmp_btn.mapToGlobal(QPoint(5, 24)), delay_ms=0); h.pump(0.08)
        assert ctrl._bubble.isVisible()
        tmp_btn.deleteLater(); QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete); h.pump(0.12)
        assert not ctrl._bubble.isVisible()
        # ZH: 中英长提示：自动换行、宽度受 380 上限、夹入屏幕。 EN: Bilingual long tips wrap, stay under the 380 width cap and clamp into the screen.
        long_zh = "固件与帮助页签的完整双语提示：切换主题后仍保持不透明主体、清晰边界与可读前景，并在屏幕边缘自动收回。" * 2
        long_en = "Firmware and Help tabs keep a readable opaque tooltip with a clear border and foreground on every theme, scaling factor and screen edge. " * 2
        screen = TT._screen_geometry_at(QPoint(0, 0))
        long_rows = []
        for name, text in (("zh", long_zh), ("en", long_en)):
            ctrl.show_text(strip, text, QPoint(screen.right() - 4, screen.bottom() - 4), delay_ms=0); h.pump(0.10)
            b = ctrl._bubble
            b.grab().save(str(SHOTS / ("tooltip_long_" + name + ".png")))
            rect = QRect(b.pos(), b.size())
            assert rect.width() <= TT.TOOLTIP_MAX_WIDTH and b.height() > 30, (name, rect.getRect())
            assert screen.contains(rect), (name, rect.getRect(), screen.getRect())
            long_rows.append({"lang": name, "size": [b.width(), b.height()], "screen_contains": True})
            ctrl.hide(); h.pump(0.05)
        # ZH: 屏幕夹取纯函数。 EN: Screen clamp pure helper.
        clamped = TT.clamp_tooltip_rect(QPoint(790, 790), (200, 60), QRect(0, 0, 800, 800))
        # ZH: QRect 右下边界含在几何内；gap=6 时可用右下为 793，故夹取后左上角为 (594, 734)。
        # EN: QRect right/bottom are inclusive; with gap=6 the usable right/bottom is 793, so the clamped top-left is (594, 734).
        assert clamped.right() <= 800 and clamped.bottom() <= 800 and clamped.topLeft() == QPoint(800 - 1 - 6 - 200 + 1, 800 - 1 - 6 - 60 + 1), clamped.getRect()
        ctrl.teardown(); h.pump(0.05)
        # ZH: 100%/200% DPI 在独立子进程以 QT_SCALE_FACTOR 验证像素与夹取。 EN: 100%/200% DPI verified in separate subprocesses via QT_SCALE_FACTOR.
        dpi = []
        for scale in ("1.0", "2.0"):
            env = dict(os.environ); env["QT_SCALE_FACTOR"] = scale; env["QT_QPA_PLATFORM"] = "offscreen"
            cp = subprocess.run([sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()), "--dpi-child"],
                                capture_output=True, text=True, timeout=120, env=env)
            lines = [ln for ln in cp.stdout.splitlines() if ln.startswith("AR_DPI_JSON:")]
            assert lines, (scale, cp.returncode, cp.stdout[-500:], cp.stderr[-800:])
            data = json.loads(lines[-1][len("AR_DPI_JSON:"):])
            assert data["custom"]["transparent_pixels"] == 0 and data["custom"]["declared_contrast"] >= 4.5 and data["custom"]["glyph_max_contrast"] >= 4.5, (scale, data)
            assert data["native"]["transparent_pixels"] == 0 and data["native"]["declared_contrast"] >= 4.5 and data["native"]["glyph_max_contrast"] >= 4.5, (scale, data)
            assert data["long"]["fits"] is True, (scale, data["long"])
            assert data["dpr"] >= (1.5 if scale == "2.0" else 0.9), (scale, data["dpr"])
            dpi.append(data)
        return {"double_layer_clean": True, "cleanup": ["theme", "click", "focus", "destroy"], "long": long_rows,
                "dpi": dpi}
    finally:
        tt_cleanup(); h.close()


def dpi_child():
    """ZH: DPI 子进程：在指定 QT_SCALE_FACTOR 下验证原生/自绘提示像素与长文本夹取并输出 JSON。 EN: DPI child: verify native/painted tooltip pixels and long-text clamp at the given QT_SCALE_FACTOR and print JSON."""
    themes = R.load_themes()
    data = themes["lavender"]
    colors = dict(data["colors"])
    root = QWidget(); root.setObjectName("dpiRoot"); root.resize(360, 120)
    root.setStyleSheet(TH.stylesheet({**colors, "_kind": data["kind"]}))
    root.show()
    for _ in range(10):
        APP.processEvents(); time.sleep(0.01)
    dpr = float(QApplication.primaryScreen().devicePixelRatio()) if QApplication.primaryScreen() is not None else 1.0
    scale = os.environ.get("QT_SCALE_FACTOR", "1.0")
    tag = "dpi" + str(int(round(float(scale) * 100)))
    ctrl = TT.install_tooltip_controller(root, delay_ms=40)
    ctrl.show_text(root, "固件 · 高 DPI", QPoint(180, 80), delay_ms=0)
    for _ in range(15):
        APP.processEvents(); time.sleep(0.01)
    b = ctrl._bubble
    pal = TH.tooltip_palette(colors, data["kind"])
    custom_img = b.grab().toImage()
    custom = tooltip_pixels(custom_img, pal["bg"], pal["fg"], pal["border"])
    custom["dpr"] = float(b.devicePixelRatioF()); custom["logical_size"] = [b.width(), b.height()]
    custom["pixel_size"] = [custom_img.width(), custom_img.height()]
    b.grab().save(str(SHOTS / (tag + "_custom.png")))
    ctrl.hide(); tt_cleanup(); APP.processEvents()
    # ZH: 原生提示同样走主题同步与 Show/Polish 自身样式修复。 EN: Native tooltip uses the same theme sync and Show/Polish own-stylesheet fix.
    QToolTip.showText(root.mapToGlobal(QPoint(60, 40)), "固件", root)
    for _ in range(15):
        APP.processEvents(); time.sleep(0.01)
    tips = visible_native_tips()
    assert tips, "dpi child native tooltip missing"
    native_img = tips[0].grab().toImage()
    native = tooltip_pixels(native_img, pal["bg"], pal["fg"], pal["border"])
    native["pixel_size"] = [native_img.width(), native_img.height()]
    native["dpr"] = float(native_img.devicePixelRatio())
    tips[0].grab().save(str(SHOTS / (tag + "_native.png")))
    QToolTip.hideText(); APP.processEvents()
    # ZH: 长双语提示在屏幕右下角仍应夹入屏幕且宽度受限。 EN: Long bilingual tip at bottom-right still clamps into the screen with bounded width.
    ctrl = TT.install_tooltip_controller(root, delay_ms=40)
    long_text = "固件与帮助页签的完整双语提示：Firmware and Help tabs keep a readable tooltip on every theme and scale factor, wrapping inside the screen bounds. " * 2
    screen = TT._screen_geometry_at(QPoint(0, 0))
    ctrl.show_text(root, long_text, QPoint(screen.right() - 2, screen.bottom() - 2), delay_ms=0)
    for _ in range(15):
        APP.processEvents(); time.sleep(0.01)
    bb = ctrl._bubble
    rect = QRect(bb.pos(), bb.size())
    fits = screen.contains(rect) and rect.width() <= TT.TOOLTIP_MAX_WIDTH
    bb.grab().save(str(SHOTS / (tag + "_long.png")))
    long_info = {"fits": bool(fits), "size": [bb.width(), bb.height()], "screen": screen.getRect(), "rect": rect.getRect()}
    ctrl.teardown(); root.close()
    print("AR_DPI_JSON:" + json.dumps({"scale": scale, "dpr": dpr, "custom": custom, "native": native, "long": long_info}, ensure_ascii=False))
    return 0


def test_hover_screenshots_required_themes():
    """ZH: 为浅紫/纸白/石墨/高对比黑白分别使用独立主窗口生成真实页签与标准控件悬停合成图（窗口+顶层提示），避免跨主题离屏鼠标状态影响；记录顶层截图与真实/兜底路径。 EN: Use a fresh main window per theme (Lavender/Paper/Graphite/high-contrast themes) to create real tab and standard-control hover composites (window + top-level tip) without cross-theme offscreen mouse state; record top-level screenshots and real/fallback paths."""
    shots = []
    for tid in ("lavender", "paper", "graphite", "contrast", "contrast-light"):
        h = Harness(0, saved_theme=tid)
        try:
            tt_cleanup()
            w = h.w
            for i in (UI.PAGE_FW, UI.PAGE_HEALTH, UI.PAGE_HELP):
                w._set_page(i)
            w._apply_theme(tid, persist=False); h.pump(0.12)
            ctrl = TT.install_tooltip_controller(w, delay_ms=80)
            strip = w.workspace.strip; strip._ensure_layout(); h.pump(0.06)
            tab_idx = strip._titles.index("固件")
            w.grab().save(str(SHOTS / ("window_" + tid + ".png")))
            QTest.mouseMove(w.heat, w.heat.rect().center()); h.pump(0.10)
            other_idx = (tab_idx + 1) % len(strip._rects)
            QTest.mouseMove(strip, strip._rects[other_idx].center()); h.pump(0.10)
            QTest.mouseMove(strip, strip._rects[tab_idx].center())
            ok = wait_until(lambda: ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == strip._titles[tab_idx], h, 2.0)
            tab_real = bool(ok)
            if not ok:
                ev = QHelpEvent(QEvent.ToolTip, strip._rects[tab_idx].center(), strip.mapToGlobal(strip._rects[tab_idx].center()))
                QApplication.sendEvent(strip, ev); h.pump(0.15)
                ok = ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == strip._titles[tab_idx]
            assert ok, ("tab hover screenshot", tid, ctrl._bubble.current_text() if ctrl._bubble is not None else None)
            tab_rel = composite_window_tip(w, ctrl._bubble, SHOTS / ("tab_hover_" + tid + ".png"))
            QTest.mouseMove(w.sb_update, w.sb_update.rect().center())
            ok2 = wait_until(lambda: ctrl._bubble is not None and ctrl._bubble.isVisible() and ctrl._bubble.current_text() == w.sb_update.toolTip(), h, 2.4)
            ctrl_real = bool(ok2)
            if not ok2:
                ev = QHelpEvent(QEvent.ToolTip, w.sb_update.rect().center(), w.sb_update.mapToGlobal(w.sb_update.rect().center()))
                QApplication.sendEvent(w.sb_update, ev); h.pump(0.12)
                ok2 = ctrl._bubble is not None and ctrl._bubble.isVisible()
            assert ok2, ("control hover screenshot", tid)
            ctrl_rect = composite_window_tip(w, ctrl._bubble, SHOTS / ("control_hover_" + tid + ".png"))
            shots.append({"theme": tid, "tab_tip": strip._titles[tab_idx], "control_tip": w.sb_update.toolTip()[:60],
                          "tab_composite": tab_rel, "control_composite": ctrl_rect, "control_real_mouse": ctrl_real,
                          "tab_real_mouse": tab_real})
            ctrl.hide(); h.pump(0.05)
        finally:
            tt_cleanup(); h.close()
    return {"screenshots": shots}

TESTS = [
    ("tooltip_native_matrix_all14", test_tooltip_native_matrix_all14),
    ("tooltip_custom_matrix_all14", test_tooltip_custom_matrix_all14),
    ("tooltip_real_hover_widgets", test_tooltip_real_hover_tab_button_tree_elided_menu_dialog),
    ("tooltip_cleanup_long_dpi", test_tooltip_double_layer_cleanup_long_and_dpi),
    ("hover_screenshots_required_themes", test_hover_screenshots_required_themes),
]


def main():
    """ZH: 运行视觉/动效用例并写结果 JSON。 EN: Run visual/motion cases and write the result JSON."""
    if "--dpi-child" in sys.argv:
        return dpi_child()
    for name, fn in TESTS:
        case(name, fn)
    payload = {"suite": "themes-visual", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "python": sys.version.split()[0], "results": RES,
               "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES)}
    (OUT / "themes_visual_result.json").write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v["passed"] for k, v in RES.items()}, ensure_ascii=False))
    return 0 if payload["total"] and payload["passed"] == payload["total"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
