"""ZH: 1.3.0 实测反馈01 复修01 布局几何回归：页签→数据页→共享时间轴→输出/收起条→状态栏的顺序与可见性，欢迎页隐藏时间轴，输出区拖动，520 英文原生溢出按钮可见/点击/键盘打开，以及刻度不叠字。

EN: 1.3.0 feedback 01 rework 01 layout geometry regression: top-down order and visibility of tabs, data page, shared timeline, output/collapsed bar and status bar; welcome-page timeline hiding; output resizing; visible/clickable/keyboard-open native overflow button at 520 English; and non-overlapping timeline ticks.
"""
from __future__ import annotations
import json, os, sys, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修01" / "layout" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolButton, QMenu
import test_ui01_workspace as T
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import theme as TH
from arrayreader.ui import timeline as TL
from arrayreader import demo as demo_module, resources, i18n
APP = QApplication.instance() or QApplication([])
APP.setStyle("Fusion")
RES = {}
GEO_AFTER = []


def note(name, fn):
    "ZH: 运行一个用例并记录结果。 EN: Run one case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)


def _shots():
    "ZH: 截图目录按运行时 OUT 解析，便于包装器重定向。 EN: Resolve the screenshot directory from runtime OUT so the wrapper can redirect it."
    p = Path(OUT) / "screenshots"; p.mkdir(parents=True, exist_ok=True); return p


def _rect(w, wd):
    "ZH: 控件在窗口坐标中的 [x,y,w,h]；不可见返回 None。 EN: Widget rectangle [x,y,w,h] in window coordinates, or None when hidden."
    if wd is None or not wd.isVisible(): return None
    p = wd.mapTo(w, QPoint(0, 0)); g = wd.geometry(); return [p.x(), p.y(), g.width(), g.height()]


def _bounds(w, wd):
    "ZH: 控件在窗口坐标中的 [top,bottom]（含端点）。 EN: Widget [top,bottom] bounds in window coordinates (inclusive)."
    r = _rect(w, wd); return None if r is None else [r[1], r[1] + r[3] - 1]


def _overlap(a, b):
    "ZH: 两个矩形是否相交。 EN: Whether two rectangles intersect."
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]


def _set_log(w, h, opened):
    "ZH: 将输出面板置于展开或收起状态并等待布局。 EN: Put the output panel into expanded or collapsed state and wait for layout."
    if bool(w.logframe.isVisible()) != bool(opened):
        w._toggle_log(); h.pump(0.22)
    w.refresh(); h.pump(0.1)
    assert bool(w.logframe.isVisible()) is bool(opened) and bool(w.logbar.isVisible()) is (not opened), (w.logframe.isVisible(), w.logbar.isVisible(), opened)


def _apply(w, width, height, lang):
    "ZH: 设置语言与窗口尺寸并等待真实布局。 EN: Set language and window size and wait for real layout."
    w.set_language(lang, persist=False); w.resize(width, height); APP.processEvents(); time.sleep(0.18); APP.processEvents()


def _assert_order(w, h, tag, opened, expect_timeline=True, expect_mode=None):
    "ZH: 断言页签→数据页→共享时间轴→输出/收起条→状态栏严格顺序、可见性与窗口内边界；返回几何记录。 EN: Assert strict top-down order, visibility and in-window bounds for tabs, data page, shared timeline, output/collapsed bar and status bar; return geometry row."
    w.refresh(); h.pump(0.08)
    assert w.workspace.isVisible() and w.stack.isVisible() and w.statusbar.isVisible(), (tag, "primary regions must be visible")
    assert bool(w.logframe.isVisible()) is bool(opened) and bool(w.logbar.isVisible()) is (not opened), (tag, w.logframe.isVisible(), w.logbar.isVisible(), opened)
    tabs = _bounds(w, w.workspace); page = _bounds(w, w.stack); status = _bounds(w, w.statusbar)
    out_wd = w.logframe if opened else w.logbar; out = _bounds(w, out_wd)
    assert tabs and page and out and status, (tag, tabs, page, out, status)
    assert tabs[1] < page[0], (tag, "tabs must be above data page", tabs, page)
    assert page[1] < out[0], (tag, "data page must be above output/collapsed bar", page, out)
    assert out[1] < status[0], (tag, "output/collapsed bar must be above status bar", out, status)
    tl = None
    if expect_timeline:
        assert w.timeline.isVisible(), (tag, "timeline must be visible")
        tl = _bounds(w, w.timeline)
        assert page[1] < tl[0], (tag, "timeline must be below data page", page, tl)
        assert tl[1] < out[0], (tag, "timeline must be above output/collapsed bar", tl, out)
        assert tl[1] - tl[0] + 1 >= 28, (tag, "timeline keeps its content height", tl)
        assert tl[1] - tl[0] + 1 <= 60, (tag, "timeline must not stretch", tl)
    else:
        assert not w.timeline.isVisible(), (tag, "timeline must hide without a task")
        assert page[1] < out[0], (tag, "page must directly precede output", page, out)
    if expect_mode is not None:
        assert w.timeline.mode == expect_mode, (tag, w.timeline.mode, expect_mode)
    for name, rect in (("tabs", tabs), ("page", page), ("timeline", tl), ("output", out), ("status", status)):
        if rect is None: continue
        assert rect[0] >= 0 and rect[1] < w.height(), (tag, name, "outside window", rect, w.height())
    assert page[1] - page[0] + 1 >= 72, (tag, "data page must keep usable height", page)
    return {"tag": tag, "window": [w.width(), w.height()], "lang": i18n.current_language(), "mode": w.timeline.mode,
            "opened": bool(opened), "shown": bool(w.timeline.isVisible()), "tabs": tabs, "page": page,
            "timeline": tl, "output": out, "status": status}


def _make_recording(h, b, subdir):
    "ZH: 录制一段真实多帧记录并加载回放。 EN: Record a real multi-frame clip and load it for playback."
    recdir = Path(h.td.name) / subdir
    assert h.e.start_recording(b.key, recdir)[0], "start_recording failed"
    assert h.wait(lambda: b.recorder is not None and b.recorder.n >= 16, 7.0), "recording produced too few frames"
    h.pump(0.08); assert h.e.stop_recording(b.key)[0], "stop_recording failed"; h.pump(0.15)
    assert b.recorder is None and b.state == "capturing", (b.recorder, b.state)
    assert h.w._load_recording(recdir), "load_recording failed"; h.pump(0.22)
    return h.w.recording


def test_four_geometry_groups_1440_520_live_log_and_stretch():
    "ZH: 把 review/evidence/geometry.py 的四组坐标转为正式断言：1440×850 中文与 520×360 英文实时、输出开/关，页签→数据页→时间轴→输出/收起条→状态栏严格有序；另验证窗口增高只由数据页吸收、时间轴不伸展。 EN: Convert the four geometry.py coordinate groups into formal assertions: 1440x850 Chinese and 520x360 English live, output open/closed, strict tabs/page/timeline/output/status order; also verify extra height is absorbed by the data page while the timeline does not stretch."
    h = T.Harness(1, (1440, 850))
    try:
        w, b = h.w, h.boards[0]
        w._apply_theme("lavender", persist=False); w._select_board(b.key); w._set_page(UI.PAGE_HEAT); T.start_capture(h, b); h.pump(0.25)
        rows = {}
        for width, height, lang in ((1440, 850, "zh-CN"), (520, 360, "en-US")):
            _apply(w, width, height, lang)
            for opened in (True, False):
                _set_log(w, h, opened)
                tag = "%dx%d_%s_log_%s" % (width, height, lang, "open" if opened else "closed")
                row = _assert_order(w, h, tag, opened, expect_timeline=True, expect_mode="live")
                assert row["page"][1] - row["page"][0] + 1 >= (220 if width == 1440 else 90), (tag, row["page"])
                ext = w.menu_bar.findChild(QToolButton, "qt_menubar_ext_button")
                overflow = [(o.objectName(), list(o.geometry().getRect())) for o in w.menu_bar.findChildren(QToolButton) if o.isVisible()]
                geo = {"tag": tag, "window": [w.width(), w.height()], "mode": w.timeline.mode, "shown": bool(w.timeline.isVisible()),
                       "opened": bool(w.logframe.isVisible()), "page": row["page"], "timeline": row["timeline"], "output": row["output"],
                       "tabs": row["tabs"], "status": row["status"], "passed": True, "overflow": overflow,
                       "overflow_button": ({"text": ext.text(), "rect": list(ext.geometry().getRect()), "visible": ext.isVisible()} if ext is not None else None)}
                rows[(width, lang, opened)] = geo
                if (width, lang) in ((1440, "zh-CN"), (520, "en-US")):
                    w.grab().save(str(Path(OUT) / ("geometry_after_%d_%s.png" % (width, 1 if opened else 0))))
        ordered = [rows[(1440, "zh-CN", True)], rows[(1440, "zh-CN", False)], rows[(520, "en-US", True)], rows[(520, "en-US", False)]]
        GEO_AFTER.extend(ordered)
        (Path(OUT) / "geometry_after.json").write_text(json.dumps(GEO_AFTER, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # ZH: 窗口增高 100 px 只应增加数据页高度，时间轴保持内容高度。 EN: Growing the window by 100 px must only grow the data page; the timeline keeps its content height.
        _apply(w, 1440, 850, "zh-CN"); _set_log(w, h, True)
        before = _assert_order(w, h, "stretch_before", True, expect_timeline=True, expect_mode="live")
        old_page = before["page"][1] - before["page"][0] + 1; old_tl = before["timeline"][1] - before["timeline"][0] + 1
        w.resize(1440, 950); APP.processEvents(); time.sleep(0.25); w.refresh(); h.pump(0.1)
        after = _assert_order(w, h, "stretch_after", True, expect_timeline=True, expect_mode="live")
        new_page = after["page"][1] - after["page"][0] + 1; new_tl = after["timeline"][1] - after["timeline"][0] + 1
        assert new_page >= old_page + 80, ("data page must absorb extra height", old_page, new_page)
        assert abs(new_tl - old_tl) <= 1, ("timeline must not stretch with window", old_tl, new_tl)
        w.resize(1440, 850); APP.processEvents(); time.sleep(0.2)
        return {"geometry_rows": ordered, "stretch": {"page_before": old_page, "page_after": new_page, "timeline_before": old_tl, "timeline_after": new_tl}}
    finally:
        h.close()


def _mode_grid(h, w, tag, mode, opened_both=True):
    "ZH: 对四种尺寸/语言与输出开/关逐一断言顺序与模式。 EN: Assert order and mode across four size/language combinations and both output states."
    rows = []
    for width, height, lang in ((1440, 850, "zh-CN"), (1440, 850, "en-US"), (520, 360, "en-US"), (520, 360, "zh-CN")):
        _apply(w, width, height, lang)
        for opened in (True, False):
            _set_log(w, h, opened)
            t = "%s_%dx%d_%s_log_%s" % (tag, width, height, lang, "open" if opened else "closed")
            row = _assert_order(w, h, t, opened, expect_timeline=True, expect_mode=mode)
            assert row["page"][1] - row["page"][0] + 1 >= 80, (t, row["page"])
            rows.append(row)
    return rows


def test_heat_trend_record_demo_modes_order():
    "ZH: 实时热图、实时趋势、记录回放、离线演示四种状态，在 1440×850/520×360、中英、输出开/关下均满足页签→数据页→时间轴→输出/收起条→状态栏顺序与可见性。 EN: Live heatmap, live trend, record playback and offline demo all satisfy tabs/page/timeline/output/status order and visibility at 1440x850/520x360, zh/en and output open/closed."
    h = T.Harness(2, (1440, 850)); rec = None
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w._apply_theme("lavender", persist=False); w._select_board(b1.key); w._set_page(UI.PAGE_HEAT)
        T.start_capture(h, b1); T.start_capture(h, b2); h.pump(0.2)
        state = {}
        state["live_heat"] = _mode_grid(h, w, "live_heat", "live")
        w._set_page(UI.PAGE_TREND); h.pump(0.2)
        assert w.page == UI.PAGE_TREND and w.stack.currentWidget().isVisible()
        assert w.recording is None and w.demo is None and w.timeline.mode == "live"
        state["live_trend"] = _mode_grid(h, w, "live_trend", "live")
        w._set_page(UI.PAGE_HEAT); h.pump(0.15)
        rec = _make_recording(h, b1, "rework01_geometry_rec")
        assert w.recording is rec and w.demo is None and w.timeline.mode == "record", (w.recording, w.demo, w.timeline.mode)
        state["record"] = _mode_grid(h, w, "record", "record")
        w._exit_replay(); h.pump(0.2); w.refresh(); h.pump(0.08)
        try:
            rec.close()
        except Exception:
            pass
        rec = None
        w._load_demo(demo_module.load_demo(resources.examples_dir() / "dialogue.bin")); h.pump(0.24); w.refresh(); h.pump(0.1)
        assert w.demo is not None and w.recording is None and w.timeline.mode == "demo", (w.demo is not None, w.recording, w.timeline.mode)
        state["demo"] = _mode_grid(h, w, "demo", "demo")
        assert b1.state == "capturing" and b2.state == "capturing", (b1.state, b2.state)
        return {"states": {k: len(v) for k, v in state.items()}, "first": {k: v[0] for k, v in state.items()}}
    finally:
        try:
            if rec is not None: rec.close()
        except Exception:
            pass
        h.close()


def test_welcome_hides_timeline_and_background_stop_remains():
    "ZH: 欢迎页无任务时时间轴隐藏且不占高；双尺寸/中英/输出开合下仍有序；后台采集运行时切到欢迎页时间轴保留独立停止，停止后无任务再次隐藏。 EN: Timeline hides and takes no height on a no-task welcome page; stays ordered at both sizes/languages/output states; with background capture the timeline keeps its independent stop on welcome and hides again after stopping."
    h0 = T.Harness(0, (1440, 850))
    try:
        w = h0.w
        w._apply_theme("lavender", persist=False); w._set_page(UI.PAGE_WELCOME); h0.pump(0.18)
        rows = []
        for width, height, lang in ((1440, 850, "zh-CN"), (520, 360, "en-US")):
            _apply(w, width, height, lang)
            for opened in (True, False):
                _set_log(w, h0, opened)
                row = _assert_order(w, h0, "welcome_%dx%d_%s_%s" % (width, height, lang, "open" if opened else "closed"), opened, expect_timeline=False)
                assert w.upper_split.height() == w.stack.height() or abs(w.upper_split.height() - w.stack.height()) <= 2, ("hidden timeline must not reserve upper height", w.upper_split.height(), w.stack.height())
                rows.append(row)
                if width == 1440 and lang == "zh-CN" and opened:
                    w.grab().save(str(_shots() / "01_welcome_1440x850_zh_lavender_timeline_hidden.png"))
    finally:
        h0.close()
    h = T.Harness(1, (1440, 850))
    try:
        w, b = h.w, h.boards[0]
        w._apply_theme("lavender", persist=False); w._select_board(b.key); w._set_page(UI.PAGE_HEAT); T.start_capture(h, b); h.pump(0.2)
        w._set_page(UI.PAGE_WELCOME); h.pump(0.22); w.refresh(); h.pump(0.1)
        assert w.page == UI.PAGE_WELCOME and w.timeline.isVisible() and w.timeline.mode == "live" and w.timeline.live_stop_btn.isVisible()
        _assert_order(w, h, "welcome_with_background_1440", True, expect_timeline=True, expect_mode="live")
        _apply(w, 520, 360, "en-US"); _set_log(w, h, False)
        row = _assert_order(w, h, "welcome_with_background_520_en", False, expect_timeline=True, expect_mode="live")
        assert w.timeline.live_stop_btn.isVisible() and w.timeline.live_stop_btn.isEnabled()
        assert b.state == "capturing"
        w.timeline.live_stop_btn.click(); h.pump(0.12)
        assert h.wait(lambda: b.state not in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed"), 4.0), (b.state, b.last_error)
        h.pump(0.25); w.refresh(); h.pump(0.1)
        assert not w.timeline.isVisible(), "timeline must hide again when welcome has no task"
        row_after = _assert_order(w, h, "welcome_after_stop_520_en", False, expect_timeline=False)
        return {"background_row": row, "after_stop": row_after}
    finally:
        h.close()


def test_output_splitter_structure_and_drag():
    "ZH: 结构断言 vsplit=[上部分割面板, logframe, logbar]、upper_split=[stack, timeline]；真实鼠标拖动输出区手柄改变输出高度，数据页/时间轴保持顺序且时间轴不伸缩。 EN: Assert structure vsplit=[upper splitter, logframe, logbar] and upper_split=[stack, timeline]; a real mouse drag on the output handle changes output height while order stays valid and the timeline does not stretch."
    h = T.Harness(1, (1440, 850))
    try:
        w, b = h.w, h.boards[0]
        w._apply_theme("lavender", persist=False); w._select_board(b.key); w._set_page(UI.PAGE_HEAT); T.start_capture(h, b); h.pump(0.22)
        _set_log(w, h, True)
        assert w.vsplit.count() == 3 and w.vsplit.widget(0) is w.upper_split and w.vsplit.widget(1) is w.logframe and w.vsplit.widget(2) is w.logbar
        assert w.upper_split.count() == 2 and w.upper_split.widget(0) is w.stack and w.upper_split.widget(1) is w.timeline
        before = _assert_order(w, h, "drag_before", True, expect_timeline=True, expect_mode="live")
        old = {"log": w.logframe.height(), "upper": w.upper_split.height(), "tl": w.timeline.height(), "page": w.stack.height()}
        handle = w.vsplit.handle(1)
        assert handle is not None and handle.isVisible(), "output splitter handle must be present"
        center = handle.rect().center()
        QTest.mousePress(handle, Qt.LeftButton, Qt.NoModifier, center); h.pump(0.1)
        for dy in (-15, -30, -45, -60):
            QTest.mouseMove(handle, center + QPoint(0, dy)); h.pump(0.06)
        QTest.mouseRelease(handle, Qt.LeftButton, Qt.NoModifier, center + QPoint(0, -60)); h.pump(0.2)
        after = _assert_order(w, h, "drag_after", True, expect_timeline=True, expect_mode="live")
        new = {"log": w.logframe.height(), "upper": w.upper_split.height(), "tl": w.timeline.height(), "page": w.stack.height()}
        assert new["log"] >= old["log"] + 30, ("dragging output handle up must expand output", old, new)
        assert new["upper"] <= old["upper"] - 30, ("output expansion must shrink upper workspace", old, new)
        assert abs(new["tl"] - old["tl"]) <= 1, ("timeline height must stay at content height", old, new)
        assert new["page"] < old["page"], ("data page yields height to output", old, new)
        w.grab().save(str(_shots() / "02_output_dragged_1440x850_zh_lavender.png"))
        return {"before": old, "after": new, "structure": {"vsplit": [w.vsplit.widget(i).objectName() for i in range(3)], "upper": [w.upper_split.widget(i).objectName() for i in range(2)]}}
    finally:
        h.close()


def _popup_snapshot(w, h):
    "ZH: 读取当前真实弹出菜单的标题并等待事件。 EN: Read the titles of the currently open real popup menu and wait for events."
    h.pump(0.18)
    p = QApplication.activePopupWidget()
    if not isinstance(p, QMenu) or not p.isVisible(): return None
    out = {"labels": [a.text() for a in p.actions()], "rect": list(p.geometry().getRect()), "visible": p.isVisible()}
    return out


def _close_popup(h):
    "ZH: 关闭当前弹出菜单。 EN: Close the current popup menu."
    p = QApplication.activePopupWidget()
    if p is not None: p.close(); h.pump(0.08)


def test_overflow_button_520_english_visible_clickable_keyboard():
    "ZH: 520×360 英文下原生 qt_menubar_ext_button 为清晰可见的省略号（≥24×24、有主题文字/边框像素、对比度达标），位于菜单栏内且不与搜索等重叠；真实鼠标点击与 Tab 聚焦后 Space/Enter/Down 都能弹出被收起的 View/Device/Simulation/Go/Help，Alt+V 助记符仍可打开 View；1440 宽中英菜单全部直接可见且溢出按钮隐藏。 EN: At 520x360 English the native qt_menubar_ext_button is a clearly visible ellipsis (>=24x24, themed text/border pixels, contrast target) inside the menu bar without overlapping search; real mouse click and Tab+Space/Enter/Down open the collapsed View/Device/Simulation/Go/Help; Alt+V mnemonic still opens View; at 1440 wide all menus are directly visible in zh/en and the overflow button hides."
    h = T.Harness(1, (520, 360))
    try:
        w, b = h.w, h.boards[0]
        w._apply_theme("lavender", persist=False); w._select_board(b.key); w._set_page(UI.PAGE_HEAT); T.start_capture(h, b); h.pump(0.22)
        _apply(w, 520, 360, "en-US"); w.refresh(); h.pump(0.1)
        ext = w.menu_bar.findChild(QToolButton, "qt_menubar_ext_button")
        assert ext is not None and ext.isVisible(), "native overflow button must exist and be visible at 520"
        er = _rect(w, ext); mb = _rect(w, w.menu_bar); top = _rect(w, w.top)
        assert er[2] >= 24 and er[3] >= 24, ("overflow button must be click-sized", er)
        assert ext.text() == "…", ("overflow button must show an ellipsis", ext.text())
        assert int(ext.focusPolicy()) & int(Qt.TabFocus.value) or int(ext.focusPolicy()) == int(Qt.StrongFocus.value), ("overflow button must be keyboard focusable", ext.focusPolicy())
        assert ext.toolTip() and ext.accessibleName(), "overflow button needs tooltip and accessible name"
        assert er[0] >= mb[0] - 1 and er[0] + er[2] <= mb[0] + mb[2] + 1 and er[1] >= top[1] and er[1] + er[3] <= top[1] + top[3] + 1, ("overflow inside menu bar/top bar", er, mb, top)
        for other in (w.logo_btn, w.search_btn, w.badge, w.cur_label, w.side_toggle_btn, w.output_toggle_btn):
            orr = _rect(w, other)
            if orr is not None: assert not _overlap(er, orr), ("overflow overlaps top-bar control", other.objectName(), er, orr)
        # ZH: 可见助记符检查：File/Edit 在溢出按钮左侧，其余菜单进入真实弹出菜单。 EN: Visible mnemonic checks: File/Edit before overflow; hidden ones are in the real popup menu.
        ext_left = ext.geometry().x()
        for mid in ("file", "edit"):
            g = w.menu_bar.actionGeometry(w.menu_bar_actions[mid]); assert g.width() > 0 and g.right() < ext_left, (mid, g, ext_left)
        hidden_expected = [i18n.tr("ui.menu." + m).lstrip("&") for m in ("view", "device", "simulation", "go", "help")]
        popup = _popup_snapshot(w, h)
        assert popup is None, "no menu should be open before interaction"
        QTest.mouseClick(ext, Qt.LeftButton, Qt.NoModifier, ext.rect().center()); h.pump(0.22)
        p = QApplication.activePopupWidget()
        assert isinstance(p, QMenu) and p.isVisible(), "clicking overflow must open a real QMenu"
        click_labels = [a.text() for a in p.actions()]
        assert click_labels == ["&" + i18n.tr("ui.menu." + m) for m in ("view", "device", "simulation", "go", "help")] or [a.lstrip("&") for a in click_labels] == hidden_expected, ("clicked overflow menu actions", click_labels, hidden_expected)
        # ZH: 合成截图保存真实弹出菜单（离屏桌面无法直接抓取顶层弹窗）。 EN: Composite the real popup into a screenshot (offscreen cannot capture top-level popups directly).
        base = w.grab(); pnt = QPainter(base)
        try:
            pnt.drawPixmap(w.mapFromGlobal(p.mapToGlobal(QPoint(0, 0))), p.grab())
        finally:
            pnt.end()
        base.save(str(_shots() / "03_overflow_menu_520x360_en_lavender.png"))
        p.close(); h.pump(0.1)
        # ZH: 键盘路径：从搜索框 Tab 可达溢出按钮；Space/Return/Down 打开同一菜单。 EN: Keyboard: Tab from search reaches the overflow button; Space, Return and Down open the same menu.
        w.search_btn.setFocus(); h.pump(0.08); QTest.keyClick(w.search_btn, Qt.Key_Tab); h.pump(0.1)
        assert QApplication.focusWidget() is ext, ("Tab from search must reach overflow button", type(QApplication.focusWidget()).__name__ if QApplication.focusWidget() else None)
        key_results = {}
        for key, name in ((Qt.Key_Space, "space"), (Qt.Key_Return, "return"), (Qt.Key_Down, "down")):
            ext.setFocus(); h.pump(0.08); QTest.keyClick(ext, key); h.pump(0.2)
            pp = QApplication.activePopupWidget()
            assert isinstance(pp, QMenu) and pp.isVisible(), ("%s must open overflow menu" % name)
            labels = [a.text().lstrip("&") for a in pp.actions()]
            assert labels == hidden_expected, (name, labels, hidden_expected)
            key_results[name] = labels; pp.close(); h.pump(0.1)
        # ZH: 被收起菜单仍可由原有 Alt 助记符打开。 EN: Hidden menus still reachable by their original Alt mnemonics.
        QTest.keyClick(w, Qt.Key_V, Qt.AltModifier); h.pump(0.22)
        vp = QApplication.activePopupWidget(); assert isinstance(vp, QMenu) and vp.isVisible(), "Alt+V must open View at 520"
        alt_labels = [a.text() for a in vp.actions()]; assert any("Command Palette" in t or "命令面板" in t for t in alt_labels), alt_labels
        vp.close(); h.pump(0.1)
        # ZH: 主题可见性：每个测试主题下检查渲染的省略号/边框像素与对比度目标。 EN: Theme visibility: rendered ellipsis + border pixels + contrast target in every tested theme.
        theme_rows = []
        for tid in ("lavender", "graphite", "contrast-light", "contrast", "ocean"):
            w._apply_theme(tid, persist=False); h.pump(0.16); w.refresh(); h.pump(0.08)
            ext = w.menu_bar.findChild(QToolButton, "qt_menubar_ext_button")
            assert ext is not None and ext.isVisible() and ext.width() >= 24 and ext.height() >= 24 and ext.text() == "…", (tid, ext.geometry().getRect() if ext else None, ext.text() if ext else None)
            img = ext.grab().toImage(); c = w.colors; fg = QColor(c.get("text", "#222222")); bg = QColor(c.get("panel", "#FFFFFF")); bd = QColor(c.get("border", "#CCCCCC"))
            def _dist(a, b): return abs(a.red() - b.red()) + abs(a.green() - b.green()) + abs(a.blue() - b.blue())
            fg_n = bd_n = 0
            for yy in range(img.height()):
                for xx in range(img.width()):
                    px = img.pixelColor(xx, yy)
                    if _dist(px, fg) <= 120: fg_n += 1
                    if _dist(px, bd) <= 80: bd_n += 1
            contrast = TH.contrast_ratio(c.get("text"), c.get("panel"))
            assert fg_n >= 3, (tid, "ellipsis text pixels missing", fg_n)
            assert bd_n >= 40, (tid, "themed border pixels missing", bd_n)
            assert contrast >= (7.0 if str(w.themes[tid].get("kind", "")).startswith("hc") else 4.5), (tid, contrast)
            theme_rows.append({"theme": tid, "size": [img.width(), img.height()], "text_pixels": fg_n, "border_pixels": bd_n, "contrast": round(contrast, 2), "text": ext.text()})
        w._apply_theme("lavender", persist=False); h.pump(0.16)
        # ZH: 520 中文同样保留可见省略号与可点击弹出菜单。 EN: 520 Chinese also keeps a visible ellipsis and clickable popup.
        _apply(w, 520, 360, "zh-CN"); w.refresh(); h.pump(0.1)
        ext_zh = w.menu_bar.findChild(QToolButton, "qt_menubar_ext_button")
        assert ext_zh is not None and ext_zh.isVisible() and ext_zh.width() >= 24 and ext_zh.height() >= 24 and ext_zh.text() == "…"
        QTest.mouseClick(ext_zh, Qt.LeftButton, Qt.NoModifier, ext_zh.rect().center()); h.pump(0.2)
        pp = QApplication.activePopupWidget(); assert isinstance(pp, QMenu) and pp.visibleRegion().boundingRect().width() > 0, "520 zh overflow must open a real menu"
        zh_labels = [a.text().lstrip("&") for a in pp.actions()]; pp.close(); h.pump(0.1)
        # ZH: 宽屏保持七个菜单全部直接可见并隐藏溢出按钮。 EN: Wide screens keep all seven menus directly visible and hide the overflow button.
        wide = {}
        for width, height, lang in ((1440, 850, "zh-CN"), (1440, 850, "en-US")):
            _apply(w, width, height, lang); w.refresh(); h.pump(0.1)
            ext_w = w.menu_bar.findChild(QToolButton, "qt_menubar_ext_button")
            assert ext_w is not None and not ext_w.isVisible(), ("wide screen must not show overflow button", lang, ext_w.isVisible() if ext_w else None)
            vis = []
            for act in w.menu_bar.actions():
                g = w.menu_bar.actionGeometry(act); assert g.width() > 0 and g.left() >= 0 and g.right() <= w.menu_bar.width(), (lang, act.text(), g, w.menu_bar.width()); vis.append([act.text().lstrip("&"), list(g.getRect())])
            vis.sort(key=lambda x: x[1][0])
            for i in range(len(vis)):
                for j in range(i + 1, len(vis)):
                    a, b2 = vis[i][1], vis[j][1]
                    assert not (a[0] < b2[0] + b2[2] and b2[0] < a[0] + a[2] and a[1] < b2[1] + b2[3] and b2[1] < a[1] + a[3]), (lang, vis[i], vis[j])
            assert len(vis) == 7, (lang, vis)
            wide[lang] = vis
        return {"overflow_button": {"rect": er, "text": ext.text() if ext else "…", "tooltip": ext.toolTip() if ext else ""}, "click": click_labels, "keyboard": key_results, "alt_v": alt_labels, "themes": theme_rows, "zh_520_popup": zh_labels, "wide": wide}
    finally:
        h.close()


class _RecordingPainter(QPainter):
    "ZH: 测试用 QPainter 子类，记录时间轴刻度实际绘制的文字与位置后转交父类绘制。 EN: Test QPainter subclass that records actually drawn timeline tick text/positions before delegating to the base painter."
    def __init__(self, target):
        super().__init__(target); self.texts = []; self.font_rec = None; self._holder = getattr(self, "_holder", None); _RECORD_PAINTERS.append(self)
    def setFont(self, f): self.font_rec = QFont(f); return super().setFont(f)
    def drawText(self, *args):
        if len(args) >= 2 and hasattr(args[0], "x") and isinstance(args[1], str):
            self.texts.append((args[1], float(args[0].x()), float(args[0].y())))
        elif len(args) >= 3 and isinstance(args[2], str):
            self.texts.append((args[2], float(args[0]), float(args[1])))
        return super().drawText(*args)


_RECORD_PAINTERS = []


def _capture_ruler_texts(ruler):
    "ZH: 触发一次真实 paintEvent，返回刻度文字、字体度量和相对矩形。 EN: Trigger a real paintEvent and return tick text, font metrics and relative boxes."
    global _RECORD_PAINTERS
    _RECORD_PAINTERS = []
    orig = TL.QPainter; TL.QPainter = _RecordingPainter
    try:
        ruler.grab()
    finally:
        TL.QPainter = orig
    assert _RECORD_PAINTERS, "ruler paintEvent was not captured"
    p = _RECORD_PAINTERS[-1]
    fm = QFontMetrics(p.font_rec or ruler.font())
    boxes = []
    for text, x, y in p.texts:
        wd = fm.horizontalAdvance(text); boxes.append({"text": text, "left": round(x, 2), "right": round(x + wd, 2), "y": round(y, 2)})
    return boxes, (p.font_rec.pointSize() if p.font_rec else ruler.font().pointSize())


def _timeline_child_problems(w):
    "ZH: 收集时间轴可见控件重叠、越界或文字裁切问题。 EN: Collect overlap, out-of-bounds and clipped-text problems among visible timeline controls."
    tl = w.timeline; names = ("source_label", "track", "frame_label", "time_label", "rate_label", "speed_label", "rec_speed", "dir_btn", "pause_view_btn", "live_stop_btn", "record_btn", "exit_btn", "more_btn", "play_btn", "prev_btn", "next_btn", "first_btn", "last_btn")
    items = []
    for name in names:
        wd = getattr(tl, name, None)
        if wd is None or not wd.isVisible(): continue
        r = _rect(w, wd); text = wd.text() if hasattr(wd, "text") else ""
        adv = wd.fontMetrics().horizontalAdvance(text) if text else 0
        clipped = bool(name not in ("source_label", "time_label", "frame_label") and text and adv > wd.width() + 1)
        items.append({"name": name, "rect": r, "text": text, "clipped": clipped})
    tr = _rect(w, tl); trb = [tr[0], tr[1], tr[0] + tr[2], tr[1] + tr[3]]
    problems = []
    for it in items:
        x, y, ww, hh = it["rect"]
        if x < tr[0] - 1 or y < tr[1] - 1 or x + ww > tr[0] + tr[2] + 1 or y + hh > tr[1] + tr[3] + 1: problems.append("outside:" + it["name"])
        if it["clipped"]: problems.append("clipped:" + it["name"])
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a, b = items[i]["rect"], items[j]["rect"]
            if _overlap(a, b): problems.append("overlap:%s,%s" % (items[i]["name"], items[j]["name"]))
    return problems, items


def test_timeline_ticks_do_not_overlap_live_record_demo():
    "ZH: 实时/记录/演示三模式在 1440×850、520×360、中英下，通过真实 paintEvent 记录刻度文字并断言互不重叠、位于刻度尺内且至少绘制预期标签；同时核对时间轴可见控件不重叠/不越界/不裁切。 EN: For live, record and demo at 1440x850, 520x360 and zh/en, capture actual painted tick text via a real paintEvent and assert no overlaps, in-ruler bounds and expected labels drawn; also verify visible timeline controls do not overlap, overflow or clip."
    h = T.Harness(2, (1440, 850)); rec = None
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w._apply_theme("lavender", persist=False); w._select_board(b1.key); w._set_page(UI.PAGE_HEAT); T.start_capture(h, b1); T.start_capture(h, b2); h.pump(0.22)
        rows = []
        def _render(mode, tag):
            for width, height, lang in ((1440, 850, "zh-CN"), (1440, 850, "en-US"), (520, 360, "en-US"), (520, 360, "zh-CN")):
                _apply(w, width, height, lang); w.refresh(); h.pump(0.08)
                ruler = w.timeline.ruler; assert ruler.isVisible(), (tag, width, lang, "ruler must be visible")
                boxes, pts = _capture_ruler_texts(ruler)
                if mode == "demo" and ruler.width() < 240:
                    assert boxes == [], (tag, width, lang, "demo ruler below its label threshold must omit labels", boxes)
                else:
                    assert boxes, (tag, width, lang, "no tick labels painted")
                for i in range(len(boxes)):
                    a = boxes[i]; assert a["left"] >= -0.5 and a["right"] <= ruler.width() + 0.5, (tag, width, lang, "tick outside ruler", a, ruler.width())
                    for j in range(i + 1, len(boxes)):
                        b = boxes[j]; assert a["right"] + 0.5 < b["left"] or b["right"] + 0.5 < a["left"], (tag, width, lang, "tick labels overlap", a, b)
                texts = [b["text"] for b in boxes]
                if mode == "record": assert len(boxes) >= 2, (tag, width, lang, texts)
                elif mode == "live": assert any("s" in t for t in texts) or any("头" in t or "Live" in t for t in texts), (tag, width, lang, texts)
                elif mode == "demo" and ruler.width() >= 240: assert boxes, (tag, width, lang, texts)
                probs, items = _timeline_child_problems(w)
                assert not probs, (tag, width, lang, probs, items)
                rows.append({"mode": mode, "size": [width, height], "lang": lang, "ticks": boxes, "font_pt": pts, "controls_ok": True})
        _render("live", "live")
        rec = _make_recording(h, b1, "rework01_ticks_rec")
        assert w.timeline.mode == "record"
        _render("record", "record")
        w._exit_replay(); h.pump(0.2); w.refresh(); h.pump(0.08)
        try: rec.close()
        except Exception: pass
        rec = None
        w._load_demo(demo_module.load_demo(resources.examples_dir() / "dialogue.bin")); h.pump(0.24); w.refresh(); h.pump(0.1)
        assert w.timeline.mode == "demo"
        _render("demo", "demo")
        return {"rows": rows}
    finally:
        try:
            if rec is not None: rec.close()
        except Exception:
            pass
        h.close()


def main():
    "ZH: 运行复修01布局几何回归并写入结果 JSON。 EN: Run rework 01 layout geometry regressions and write the result JSON."
    Path(OUT).mkdir(parents=True, exist_ok=True); _shots()
    tests = (("four_geometry_groups_1440_520_live_log_and_stretch", test_four_geometry_groups_1440_520_live_log_and_stretch),
             ("heat_trend_record_demo_modes_order", test_heat_trend_record_demo_modes_order),
             ("welcome_hides_timeline_and_background_stop_remains", test_welcome_hides_timeline_and_background_stop_remains),
             ("output_splitter_structure_and_drag", test_output_splitter_structure_and_drag),
             ("overflow_button_520_english_visible_clickable_keyboard", test_overflow_button_520_english_visible_clickable_keyboard),
             ("timeline_ticks_do_not_overlap_live_record_demo", test_timeline_ticks_do_not_overlap_live_record_demo))
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "app_version": UI.APP_VERSION,
           "geometry_after": GEO_AFTER, "results": RES}
    (Path(OUT) / "rework01_geometry_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc(); raise SystemExit(1)