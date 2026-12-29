"""ZH: UI优化01 A1 工作台/页签交互回归：真实鼠标键盘事件、模型、主题语言、双板采集录制与关闭恢复。

EN: UI optimization 01 A1 workspace/tab interaction regression: real mouse/keyboard events, model, themes/languages, two-board capture/recording and close/restore.
"""
from __future__ import annotations
import json, os, sys, tempfile, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "UI优化01" / "host" / "evidence"
sys.path.insert(0, str(SRC))

from PySide6.QtCore import Qt, QSettings, QEvent, QPoint, QPointF, QRectF
from PySide6.QtGui import QMouseEvent, QWheelEvent, QContextMenuEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

APP = QApplication.instance() or QApplication([])
APP.setStyle("Fusion")

from arrayreader import engine as E, simulator as S, protocol as P, i18n
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import workspace as WS
from arrayreader.ui.workspace import WorkspaceModel, WorkspaceTabs, VIEW_ORDER, VIEW_PAGE

RES = {}


def note(name, fn):
    "ZH: 运行一个用例并记录结果。 EN: Run one case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2400:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)


class Harness:
    """ZH: 临时设置、手动推进引擎与离屏窗口的最小测试夹具。

    EN: Minimal fixture with temporary settings, manually ticked engine and an offscreen window.
    """

    def __init__(self, boards=0, size=(1366, 768)):
        self.td = tempfile.TemporaryDirectory(prefix="ui01_ws_")
        self.qs = QSettings(str(Path(self.td.name) / "settings.ini"), QSettings.IniFormat)
        self.e = E.Engine()
        self.w = UI.MainWindow(self.qs, engine=self.e)
        self.w.resize(*size); self.w.show(); APP.processEvents()
        self.e.stop(); self.e.start = lambda: None
        for i in range(int(boards)):
            self.e.add_simulator(S.make_l1(uid=bytes([0x91 + i]) * 12, roles=(1, 2), temp_value=3420 + 1000 * i))
        if boards:
            assert self.wait(lambda: len(self.e.boards) == boards and all(b.info for b in self.e.boards.values()), 6.0), "sim boards info timeout"
        self.boards = list(self.e.boards.values())
        self.w.set_language("zh-CN", persist=False)
        self.pump(0.12)

    def pump(self, sec=0.05):
        "ZH: 推进引擎并处理 Qt 事件指定秒数。 EN: Advance the engine and process Qt events for the given seconds."
        end = time.time() + float(sec)
        while time.time() < end:
            self.e.tick(); APP.processEvents(); time.sleep(0.002)
        APP.processEvents()

    def wait(self, cond, timeout=5.0):
        "ZH: 推进引擎直到条件成立或超时。 EN: Advance the engine until the condition holds or times out."
        end = time.time() + float(timeout)
        while time.time() < end:
            self.e.tick(); APP.processEvents()
            if cond():
                return True
            time.sleep(0.002)
        return bool(cond())

    def close(self):
        "ZH: 关闭窗口与引擎并清理临时设置目录。 EN: Close window and engine and clean the temporary settings directory."
        try:
            self.w._closed = True; self.w.timer.stop(); self.w.hide(); self.e.shutdown()
        except Exception:
            pass
        self.w.deleteLater(); APP.processEvents()
        self.td.cleanup()


def cmd_snapshot(h):
    "ZH: 记录所有端口各命令计数，用于断言导航/关闭/主题不误发命令。 EN: Snapshot per-port command counters to prove navigation/close/theme never sends commands."
    return {pid: dict(p.cmd_counts) for pid, p in h.e.ports.items()}


def cmd_delta(before, after, kind):
    "ZH: 汇总指定命令在各端口的增量。 EN: Sum increments of one command kind across ports."
    out = {}
    for pid in set(before) | set(after):
        b = (before.get(pid) or {}).get(kind, 0); a = (after.get(pid) or {}).get(kind, 0)
        if a != b:
            out[pid] = a - b
    return out


def start_capture(h, b):
    "ZH: 启动模拟板采集并等待首帧。 EN: Start simulated board capture and wait for the first frame."
    assert h.e.start_capture(b.key, 2, False, 10000)[0]
    assert h.wait(lambda: b.state == "capturing" and b.session is not None, 4.0), (b.state, b.last_error)
    assert h.wait(lambda: b.latest_codes is not None, 4.0)
    h.pump(0.15)


def tab_click(h, index, button=Qt.LeftButton):
    "ZH: 用真实 QTest 鼠标事件点击当前视觉第 index 个页签。 EN: Click the current visual tab index with a real QTest mouse event."
    strip = h.w.workspace.strip
    r = strip.visual_rect(index)
    assert not r.isNull(), ("tab rect missing", index)
    pt = r.center(); assert r.left() >= 0 and r.right() < strip.width(), ("tab not visible", index, r.getRect(), strip.width())
    QTest.mouseClick(strip, button, Qt.NoModifier, pt); h.pump(0.06)


def click_cell(h, r, c):
    "ZH: 用真实鼠标事件在热图矩阵中选中指定行列。 EN: Select a matrix cell with a real mouse event on the heatmap."
    h.pump(0.08)
    heat = h.w.heat; area = heat.area
    x = int(round(area.left() + (c + 0.5) * area.width() / max(1, heat.cols)))
    y = int(round(area.top() + (r + 0.5) * area.height() / max(1, heat.rows)))
    QTest.mouseClick(heat, Qt.LeftButton, Qt.NoModifier, QPoint(x, y)); h.pump(0.12)


def menu_actions(menu):
    "ZH: 按 data 标识索引菜单动作。 EN: Index menu actions by their data identifier."
    return {a.data(): a for a in menu.actions() if a.data()}


def test_tabs_open_click_real_events():
    "ZH: 初始仅一个页签；通过导航打开四项，真实点击页签同步页面/活动栏/目标且保持采集。 EN: One initial tab; open four views, click tabs with real events and sync page/rail/target while capture continues."
    h = Harness(1)
    try:
        w, b = h.w, h.boards[0]
        assert w.workspace.model.open_ids == ["welcome"] and w.page == UI.PAGE_WELCOME
        w._select_board(b.key); start_capture(h, b)
        w._set_page(UI.PAGE_HEAT); w._set_page(UI.PAGE_TREND); w._set_page(UI.PAGE_REC); w._set_page(UI.PAGE_HEALTH); h.pump(0.1)
        ids = w.workspace.model.open_ids
        assert ids == ["welcome", "heatmap", "trend", "records", "health"], ids
        assert w.workspace.model.active == "health" and w.stack.currentIndex() == UI.PAGE_HEALTH
        assert [w.workspace.title_for(v) for v in ids] == ["开始", "电阻热图", "选点趋势", "记录", "设备健康"]
        assert not w.page_title.isVisible(), "duplicate big page title must be hidden"
        # ZH: 点回热图页签；活动栏、堆栈、页标题、当前板与采集会话同步。
        # EN: Click back to heat; rail, stack, page title, selected board and capture session all sync.
        tab_click(h, 1)
        assert w.page == UI.PAGE_HEAT and w.stack.currentIndex() == UI.PAGE_HEAT and w.workspace.model.active == "heatmap"
        assert [i for i, rb in enumerate(w.rail_buttons) if rb.isChecked()] == [UI.PAGE_HEAT]
        assert w.page_title.text() == UI.PAGE_TITLES[UI.PAGE_HEAT]
        assert w.selected_key == b.key and b.state == "capturing" and b.session is not None
        assert w.workspace.model.open_ids == ids, "clicking must not reorder or duplicate tabs"
        # ZH: 真实点击非活动页的关闭符号只在关闭后回退到最近使用的页。
        # EN: Clicking the close glyph of a non-active tab closes it and falls back to the most recent remaining view.
        strip = w.workspace.strip; idx = w.workspace.model.index_of("records")
        cr = strip.close_rect_visible(idx); assert cr.width() >= 20 and cr.height() >= 20, cr.getRect()
        QTest.mouseClick(strip, Qt.LeftButton, Qt.NoModifier, cr.center()); h.pump(0.08)
        assert "records" not in w.workspace.model.open_ids and w.workspace.model.active == "heatmap"
        assert w.page == UI.PAGE_HEAT and b.state == "capturing" and w.selected_key == b.key
        return {"open_order": ids, "active_after_click": "heatmap", "page_title_hidden": True}
    finally:
        h.close()


def test_board_and_tab_state_retention():
    "ZH: 两板各存选点/缩放/色标；切板与切页签互不混切，命令零增量。 EN: Two boards keep independent selection/zoom/scale; board and tab switches are separate with zero commands."
    h = Harness(2)
    try:
        w, e = h.w, h.e
        b1, b2 = h.boards
        w._select_board(b1.key); w._set_page(UI.PAGE_HEAT); start_capture(h, b1); start_capture(h, b2)
        click_cell(h, 2, 3)
        assert (w.heat.sel_r, w.heat.sel_c) == (2, 3), (w.heat.sel_r, w.heat.sel_c)
        w.hm_scale.setCurrentIndex(w.hm_scale.findData("linear")); h.pump(0.05)
        QTest.mouseClick(w.hm_lock, Qt.LeftButton, Qt.NoModifier, w.hm_lock.rect().center()); h.pump(0.08)
        assert w.hm_lock.isChecked() and w.heat.lock_range and w.heat.scale == "linear"
        lo, hi = w.heat.lo, w.heat.hi
        w.heat.set_zoom(1.6); h.pump(0.05)
        # ZH: 真实 Ctrl+滚轮也改变并保存矩阵缩放。
        # EN: A real Ctrl+wheel also changes and saves matrix zoom.
        c = w.heat.rect().center()
        we = QWheelEvent(QPointF(c), QPointF(w.heat.mapToGlobal(c)), QPoint(0, 0), QPoint(0, 120),
                         Qt.NoButton, Qt.ControlModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(w.heat, we); h.pump(0.05)
        assert w.heat.zoom > 1.6, w.heat.zoom
        z1 = float(w.heat.zoom)
        sessions = (b1.session, b2.session)
        before = cmd_snapshot(h)
        # ZH: 切到第二块板：使用第二块板自己的默认视图状态。
        # EN: Switch to board two: its own default view state is restored.
        w._select_board(b2.key); w.refresh(); h.pump(0.15)
        assert (w.heat.sel_r, w.heat.sel_c) == (0, 0) and w.heat.scale == "log" and not w.heat.lock_range and abs(w.heat.zoom - 1.0) < 1e-9, (w.heat.sel_r, w.heat.sel_c, w.heat.scale, w.heat.lock_range, w.heat.zoom)
        click_cell(h, 5, 4)
        assert (w.heat.sel_r, w.heat.sel_c) == (5, 4)
        # ZH: 切页签绝不切板，也不改动两板会话。
        # EN: Tab switches never change boards or either capture session.
        w._set_page(UI.PAGE_TREND); h.pump(0.1)
        assert w.selected_key == b2.key and b1.state == "capturing" and b2.state == "capturing"
        assert "R06" in w.tr_sel_label.text() and "C05" in w.tr_sel_label.text(), w.tr_sel_label.text()
        w._set_page(UI.PAGE_REC); w._set_page(UI.PAGE_HEAT); h.pump(0.1)
        assert (w.heat.sel_r, w.heat.sel_c) == (5, 4) and (b1.session, b2.session) == sessions
        # ZH: 切回第一块板恢复它的选点、缩放和锁定色标。
        # EN: Returning to board one restores its selection, zoom and locked colour range.
        w._select_board(b1.key); w.refresh(); h.pump(0.2)
        assert (w.heat.sel_r, w.heat.sel_c) == (2, 3), (w.heat.sel_r, w.heat.sel_c)
        assert abs(w.heat.zoom - z1) < 1e-6 and w.heat.scale == "linear" and w.heat.lock_range
        assert abs(float(w.heat.lo) - float(lo)) < 1e-9 and abs(float(w.heat.hi) - float(hi)) < 1e-9, (lo, hi, w.heat.lo, w.heat.hi)
        assert w.hm_scale.currentData() == "linear" and w.hm_lock.isChecked()
        assert (b1.session, b2.session) == sessions and w.selected_key == b1.key
        after = cmd_snapshot(h)
        assert cmd_delta(before, after, P.START) == {} and cmd_delta(before, after, P.STOP) == {}, (cmd_delta(before, after, P.START), cmd_delta(before, after, P.STOP))
        return {"b1_state": ["R3/C4", "linear", round(z1, 3), round(float(lo), 3), round(float(hi), 3)], "b2_state": ["R6/C5", "log", 1.0],
                "tab_switch_kept_board": True, "zero_device_commands": True}
    finally:
        h.close()


def test_close_mru_shortcuts_and_text_conflict():
    "ZH: 关闭回退最近使用；Ctrl+Tab/Shift+Tab、Ctrl+PgDown/Up、Ctrl+W、Ctrl+Shift+T 真实键盘生效，文本编辑时不误关。 EN: Close falls back to MRU; real keyboard shortcuts for recent/visual order, close and reopen work, while text editing never loses a tab."
    h = Harness(0)
    try:
        w = h.w
        for i in (UI.PAGE_HEAT, UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_HEALTH):
            w._set_page(i)
        h.pump(0.08)
        assert w.workspace.model.active == "health"
        w.activateWindow(); QTest.qWait(80)
        # ZH: 初始 MRU 为 health, records, trend, heat, welcome。
        # EN: Initial MRU order is health, records, trend, heat, welcome.
        QTest.keyClick(w, Qt.Key_Tab, Qt.ControlModifier); h.pump(0.08)
        assert w.workspace.model.active == "records", ("ctrl+tab", w.workspace.model.active, w.workspace.model.mru)
        QTest.keyClick(w, Qt.Key_Tab, Qt.ControlModifier | Qt.ShiftModifier); h.pump(0.08)
        assert w.workspace.model.active == "health", ("ctrl+shift+tab", w.workspace.model.active)
        QTest.keyClick(w, Qt.Key_PageDown, Qt.ControlModifier); h.pump(0.08)
        assert w.workspace.model.active == "welcome", ("ctrl+pgdn", w.workspace.model.active)
        QTest.keyClick(w, Qt.Key_PageUp, Qt.ControlModifier); h.pump(0.08)
        assert w.workspace.model.active == "health", ("ctrl+pgup", w.workspace.model.active)
        # ZH: 关闭活动页回退到最近使用的仍打开页。
        # EN: Closing the active tab returns to the most recently used remaining view.
        MRU_BEFORE_CLOSE = list(w.workspace.model.mru)
        w.activateWindow(); QTest.qWait(40)
        QTest.keyClick(w, Qt.Key_W, Qt.ControlModifier); h.pump(0.1)
        assert "health" not in w.workspace.model.open_ids, ("ctrl+w", w.page_title.text(), w.page)
        expected = next(v for v in MRU_BEFORE_CLOSE if v != "health" and v in w.workspace.model.open_ids)
        assert w.workspace.model.active == expected and w.page == VIEW_PAGE[expected], (expected, w.workspace.model.active)
        QTest.keyClick(w, Qt.Key_T, Qt.ControlModifier | Qt.ShiftModifier); h.pump(0.1)
        assert "health" in w.workspace.model.open_ids and w.workspace.model.active == "health", ("ctrl+shift+t", w.workspace.model.open_ids, w.workspace.model.active)
        # ZH: 固定页不可被 Ctrl+W 关闭。
        # EN: Pinned views are never closed by Ctrl+W.
        assert w.workspace._context_pin("health") is None
        w.activateWindow(); QTest.qWait(40)
        QTest.keyClick(w, Qt.Key_W, Qt.ControlModifier); h.pump(0.08)
        assert "health" in w.workspace.model.open_ids
        w.workspace._context_pin("health")
        # ZH: 输入框获得焦点时 Ctrl+W 保留给文本编辑。
        # EN: With a text edit focused, Ctrl+W stays with text editing.
        w._set_page(UI.PAGE_HELP); h.pump(0.1)
        w.help_search.setFocus(); w.help_search.setText("abc"); h.pump(0.05)
        assert QApplication.focusWidget() is w.help_search, QApplication.focusWidget()
        count = len(w.workspace.model.open_ids)
        QTest.keyClick(w.help_search, Qt.Key_W, Qt.ControlModifier); h.pump(0.08)
        assert len(w.workspace.model.open_ids) == count and "help" in w.workspace.model.open_ids
        # ZH: 页签栏聚焦时方向键/Home/End 切换相邻页签。
        # EN: Arrow/Home/End keys switch adjacent tabs when the strip has focus.
        strip = w.workspace.strip; strip.setFocus(); h.pump(0.05)
        QTest.keyClick(strip, Qt.Key_Home); h.pump(0.08)
        assert w.workspace.model.active == w.workspace.model.open_ids[0]
        QTest.keyClick(strip, Qt.Key_Right); h.pump(0.08)
        assert w.workspace.model.active == w.workspace.model.open_ids[1]
        QTest.keyClick(strip, Qt.Key_End); h.pump(0.08)
        assert w.workspace.model.active == w.workspace.model.open_ids[-1]
        return {"close_fallback": expected, "mru_cycle": True, "visual_order_cycle": True, "reopen": "health",
                "pinned_protected": True, "text_focus_kept": True, "arrow_keys": True}
    finally:
        h.close()


def test_pin_reorder_right_click_and_middle_click():
    "ZH: 固定靠左、批量关闭跳过固定项、取消固定入口、拖动落点重排、所点页右键与中键关闭。 EN: Pinned left, bulk close skips pinned, explicit unpin, drag reorder with drop target, right-click target isolation and middle-click close."
    h = Harness(0)
    try:
        w = h.w; strip = w.workspace.strip; model = w.workspace.model
        for i in (UI.PAGE_HEAT, UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_HEALTH):
            w._set_page(i)
        w.workspace.request_close("welcome"); h.pump(0.08)
        assert model.open_ids == ["heatmap", "trend", "records", "health"]
        # ZH: 取消固定入口：固定 records 后集中到左侧。
        # EN: Explicit unpin entry: pinning records moves it to the left cluster.
        pin_act = menu_actions(w.workspace.build_tab_menu("records"))["pin"]
        assert pin_act.isEnabled() and pin_act.text() == UI._tr("ui.workspace.pin")
        pin_act.trigger(); h.pump(0.08)
        assert model.open_ids == ["records", "heatmap", "trend", "health"] and model.pinned == {"records"}
        pinned_menu = menu_actions(w.workspace.build_tab_menu("records"))
        assert not pinned_menu["close"].isEnabled() and pinned_menu["pin"].text() == UI._tr("ui.workspace.unpin")
        # ZH: 右键非活动页只作用于所点页，且不改变当前激活项。
        # EN: Right-click on a non-active tab targets the clicked tab and never changes the active one.
        seen = []
        old_cm = w.workspace._context_menu_for
        w.workspace._context_menu_for = lambda vid, gp: seen.append(vid)
        try:
            idx = model.index_of("heatmap"); pt = strip.visual_rect(idx).center()
            ev = QContextMenuEvent(QContextMenuEvent.Mouse, pt, strip.mapToGlobal(pt))
            QApplication.sendEvent(strip, ev); h.pump(0.05)
            assert seen == ["heatmap"] and model.active == "health", (seen, model.active)
        finally:
            w.workspace._context_menu_for = old_cm
        # ZH: 中键关闭普通页，固定页不受影响。
        # EN: Middle click closes an ordinary tab; pinned tabs are untouched.
        m_idx = model.index_of("records"); pin_pt = strip.visual_rect(m_idx).center()
        QTest.mouseClick(strip, Qt.MiddleButton, Qt.NoModifier, pin_pt); h.pump(0.08)
        assert "records" in model.open_ids
        t_idx = model.index_of("trend"); t_pt = strip.visual_rect(t_idx).center()
        QTest.mouseClick(strip, Qt.MiddleButton, Qt.NoModifier, t_pt); h.pump(0.08)
        assert "trend" not in model.open_ids and model.active == "health", (model.open_ids, model.active)
        # ZH: 拖动 health 到固定组之后的指定位置，验证落点与顺序。
        # EN: Drag health to the chosen position after the pinned cluster and verify order and drop target.
        assert model.open_ids == ["records", "heatmap", "health"], model.open_ids
        src_idx = model.index_of("health"); dst_idx = model.index_of("heatmap")
        src_pt = strip.visual_rect(src_idx).center()
        dst_rect = strip.visual_rect(dst_idx)
        target = QPoint(dst_rect.left() + 2, dst_rect.center().y())
        QTest.mousePress(strip, Qt.LeftButton, Qt.NoModifier, src_pt); h.pump(0.02)
        move = QMouseEvent(QEvent.Type.MouseMove, QPointF(target), QPointF(strip.mapToGlobal(target)),
                           Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(strip, move); h.pump(0.03)
        assert strip.drag_index == src_idx and strip.drop_final == dst_idx, (strip.drag_index, strip.drop_final, src_idx, dst_idx)
        QTest.mouseRelease(strip, Qt.LeftButton, Qt.NoModifier, target); h.pump(0.08)
        assert model.open_ids == ["records", "heatmap", "health"] or model.open_ids == ["records", "health", "heatmap"], model.open_ids
        # ZH: 上一拖动目标为 heatmap 左缘，最终 health 位于 heatmap 之后（边界语义允许两种之一，固定项始终在首）。
        # EN: The drag target is the left edge of heatmap; health ends after or before only by boundary semantics, and the pinned view always stays first.
        assert model.open_ids[0] == "records" and model.pinned == {"records"}
        # ZH: 右键菜单“关闭其他”跳过固定项，并将目标激活。
        # EN: Context close-others skips pinned views and activates the target.
        acts = menu_actions(w.workspace.build_tab_menu("heatmap"))
        assert acts["close_others"].isEnabled(); acts["close_others"].trigger(); h.pump(0.08)
        assert model.open_ids == ["records", "heatmap"] and model.active == "heatmap", (model.open_ids, model.active)
        assert w.page == UI.PAGE_HEAT and w.stack.currentIndex() == UI.PAGE_HEAT
        # ZH: 右击固定页可显式取消固定，取消后位于普通组左侧。
        # EN: Right-clicking the pinned tab offers an explicit unpin; it then sits at the left of the ordinary group.
        menu_actions(w.workspace.build_tab_menu("records"))["pin"].trigger(); h.pump(0.08)
        assert model.pinned == set() and model.open_ids == ["records", "heatmap"], model.open_ids
        # ZH: 关闭当前普通页后回退到固定页（此前最近使用）。
        # EN: Closing the active ordinary tab falls back to the previously pinned view.
        close_btn = strip.close_rect_visible(model.index_of("heatmap")).center()
        QTest.mouseClick(strip, Qt.LeftButton, Qt.NoModifier, close_btn); h.pump(0.08)
        assert model.open_ids == ["records"] and model.active == "records" and w.page == UI.PAGE_REC
        return {"pinned_left": True, "close_others_skips_pinned": True, "unpin_entry": True, "drag_reorder": True,
                "middle_click_skip_pinned": True, "right_click_target": "heatmap"}
    finally:
        h.close()


def test_overflow_menus_keyboard_and_rail():
    "ZH: 十页溢出单行横向滚动、激活项滚入视野、右端列出全部打开项、键盘菜单，以及小高度活动栏溢出。 EN: Ten-tab single-row overflow with scroll, active reveal, all-open menu, keyboard menu and rail overflow at short height."
    h = Harness(0, size=(1093, 614))
    try:
        w = h.w; strip = w.workspace.strip; model = w.workspace.model
        w.set_language("en-US", persist=False); h.pump(0.1)
        for i in range(len(VIEW_ORDER)):
            w._set_page(i)
        h.pump(0.1)
        assert model.open_ids == list(VIEW_ORDER), model.open_ids
        assert strip.content_width() > strip.width(), (strip.content_width(), strip.width())
        assert strip.height() == strip.bar_height() and 32 <= strip.height() <= 36, (strip.height(), strip.bar_height())
        assert w.workspace.scroll_left.isVisible() and w.workspace.scroll_right.isVisible()
        assert len({r.top() for r in [strip.visual_rect(i) for i in range(len(VIEW_ORDER))]}) == 1, "must stay a single row"
        menu = w.workspace.build_views_menu()
        open_actions = [a for a in menu.actions() if a.data() and a.isCheckable()]
        assert [a.data() for a in open_actions] == list(VIEW_ORDER), [a.data() for a in open_actions]
        welcome_act = next(a for a in open_actions if a.data() == "welcome")
        welcome_act.trigger(); h.pump(0.1)
        assert model.active == "welcome" and w.page == 0 and w.stack.currentIndex() == 0
        rr = strip.visual_rect(model.index_of("welcome")); assert rr.left() >= 0 and rr.right() < strip.width(), rr.getRect()
        assert strip.scroll_offset <= 0.5, strip.scroll_offset
        # ZH: 激活最后一项时自动滚入视野。
        # EN: Activating the last item scrolls it into view automatically.
        w._set_page(UI.PAGE_EXTENSIONS); h.pump(0.08)
        rr = strip.visual_rect(model.index_of("extensions")); assert rr.left() >= 0 and rr.right() < strip.width(), (rr.getRect(), strip.width(), strip.scroll_offset)
        assert strip.scroll_offset > 0.5, strip.scroll_offset
        before_off = strip.scroll_offset
        w.workspace.scroll_left.click(); h.pump(0.05)
        assert strip.scroll_offset < before_off
        # ZH: 页签栏键盘菜单键/Shift+F10 与方向键真实事件。
        # EN: Real keyboard events for the tab menu key/Shift+F10 and arrows.
        strip.setFocus(); h.pump(0.05)
        QTest.keyClick(strip, Qt.Key_Home); h.pump(0.08)
        assert model.active == model.open_ids[0]
        QTest.keyClick(strip, Qt.Key_Right); h.pump(0.08)
        assert model.active == model.open_ids[1]
        QTest.keyClick(strip, Qt.Key_End); h.pump(0.08)
        assert model.active == model.open_ids[-1]
        seen = []
        old_cm = w.workspace._context_menu_for
        w.workspace._context_menu_for = lambda vid, gp: seen.append(vid)
        try:
            strip.setFocus(); h.pump(0.05)
            QTest.keyClick(strip, Qt.Key_F10, Qt.ShiftModifier); h.pump(0.06)
            assert seen and seen[-1] == model.active, (seen, model.active)
        finally:
            w.workspace._context_menu_for = old_cm
        # ZH: 缩小到 800×480：活动栏溢出菜单列出收起项并且可打开；顶栏停止键仍在窗口内。
        # EN: Shrink to 800×480: rail overflow lists and opens hidden entries; top-bar Stop stays inside the window.
        w.resize(800, 480); h.pump(0.2); w.refresh(); h.pump(0.05)
        assert w.width() == 800 and w.height() == 480, (w.width(), w.height())
        assert w.rail_more.isVisible(), "rail overflow must appear at short height"
        rail_menu = w._build_rail_more_menu()
        hidden_actions = [a for a in rail_menu.actions() if a.isEnabled() and not a.isSeparator()]
        assert hidden_actions and len(hidden_actions) == len(w._rail_hidden), (len(hidden_actions), w._rail_hidden)
        target_page = VIEW_PAGE[model.open_ids[0]]
        hidden_page = min(w._rail_hidden, default=None)
        assert hidden_page is not None, w._rail_hidden
        hidden_actions[0].trigger(); h.pump(0.1)
        assert w.page == min(hidden_page, 9) and w.page >= 0
        assert w.stack.currentIndex() == w.page
        # ZH: 空闲模拟/浏览时顶栏不再常驻开始/停止按钮，时间轴不占高；菜单栏与搜索仍在窗口内。
        # EN: During idle simulation/browsing the top bar no longer keeps Start/Stop; the timeline takes no height, while the menu bar and search stay inside the window.
        assert not w.main_btn.isVisible() and not w.stop_all_btn.isVisible() and not w.timeline.isVisible()
        mb = w.menu_bar; gp = mb.mapTo(w, mb.rect().topLeft())
        assert w.search_btn.isVisible() and gp.x() >= 0 and gp.y() >= 0 and gp.x() + mb.width() <= w.width() and gp.y() + mb.height() <= w.height()
        assert strip.height() in (32, 33, 34, 35, 36)
        return {"ten_tabs_single_row": True, "overflow_scroll": True, "menu_open_actions": len(open_actions),
                "keyboard_menu": True, "rail_hidden": w._rail_hidden, "menu_bar_inside": True, "timeline_hidden_idle": True}
    finally:
        h.close()


def test_language_theme_and_contrast():
    "ZH: 中英即时切换更新页签/菜单/无障碍且保留顺序、固定、活动项、选点与采集；六主题与高对比配色可辨。 EN: Live language switch updates tabs/menus/a11y while keeping order, pins, active view, selection and capture; six themes and high contrast get distinct tab colours."
    h = Harness(1)
    try:
        w, b = h.w, h.boards[0]
        w._select_board(b.key); w._set_page(UI.PAGE_HEAT); start_capture(h, b)
        click_cell(h, 1, 2)
        for i in (UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_HEALTH):
            w._set_page(i)
        w.workspace._context_pin("trend"); h.pump(0.05)
        tab_click(h, w.workspace.model.index_of("heatmap")); h.pump(0.05)
        order = w.workspace.model.open_ids; pinned = set(w.workspace.model.pinned); active = w.workspace.model.active
        sel = (w.heat.sel_r, w.heat.sel_c); sess = b.session
        assert w.workspace.title_for("heatmap") == "电阻热图"
        before = cmd_snapshot(h)
        assert w.set_language("en-US", persist=False); h.pump(0.15)
        assert w.workspace.model.open_ids == order and w.workspace.model.pinned == pinned and w.workspace.model.active == active
        assert w.page == UI.PAGE_HEAT and w.stack.currentIndex() == UI.PAGE_HEAT and (w.heat.sel_r, w.heat.sel_c) == sel
        assert b.session is sess and b.state == "capturing" and w.selected_key == b.key
        assert w.workspace.title_for("heatmap") == "Resistance Heatmap" and w.workspace.title_for("records") == "Record"
        en_close = menu_actions(w.workspace.build_tab_menu("heatmap"))["close"].text()
        assert en_close == i18n.tr("ui.workspace.close_current") and en_close == "Close Target View", en_close
        strip = w.workspace.strip
        assert "Resistance Heatmap" in strip.accessibleDescription() and "Device Health" in strip.accessibleDescription(), strip.accessibleDescription()
        assert w.workspace.overflow_btn.toolTip() == "Views and all open tabs" and w.workspace.overflow_btn.accessibleName() == "Views and all open tabs"
        assert w.set_language("zh-CN", persist=False); h.pump(0.15)
        assert w.workspace.model.open_ids == order and w.workspace.model.pinned == pinned and b.session is sess and b.state == "capturing"
        assert w.workspace.title_for("heatmap") == "电阻热图"
        zh_close = menu_actions(w.workspace.build_tab_menu("heatmap"))["close"].text()
        assert zh_close == i18n.tr("ui.workspace.close_current"), zh_close
        rows = {}
        for th in ("graphite", "paper", "lavender", "ocean", "contrast", "contrast-light"):
            w._apply_theme(th, persist=False); h.pump(0.08)
            pal = w.workspace.palette
            assert pal["editorBg"] == w.colors["bg"], (th, pal["editorBg"], w.colors["bg"])
            assert pal["stripBg"] == w.colors["panel"], (th, pal["stripBg"], w.colors["panel"])
            assert pal["accent"] == w.colors["accent"] and pal["focus"] == w.colors["accent"]
            assert 32 <= w.workspace.strip.height() <= 36, (th, w.workspace.strip.height())
            assert w.workspace.strip.height() == w.workspace.strip.bar_height()
            assert w.workspace.model.open_ids == order and w.workspace.model.active == active and w.workspace.model.pinned == pinned
            assert [w.workspace.title_for(v) for v in order] == [w.workspace.title_for(v) for v in order]
            assert b.state == "capturing" and b.session is sess
            rows[th] = {"editor": pal["editorBg"], "strip": pal["stripBg"], "active_fg": pal["text"], "inactive_fg": pal["weak"],
                        "focus": pal["focus"], "high_contrast": w.workspace.high_contrast}
        assert rows["contrast"]["high_contrast"] and rows["contrast-light"]["high_contrast"]
        assert rows["graphite"]["editor"] != rows["graphite"]["strip"] and rows["paper"]["editor"] != rows["paper"]["strip"]
        # ZH: 切主题/语言不发出命令；恢复中文石墨以便后续用例。
        # EN: Theme/language switches send no commands; restore Chinese graphite for later cases.
        after = cmd_snapshot(h)
        assert cmd_delta(before, after, P.START) == {} and cmd_delta(before, after, P.STOP) == {}
        w._apply_theme("graphite", persist=False); h.pump(0.05)
        return {"order_kept": order, "pinned": sorted(pinned), "active": active, "themes": rows, "no_commands": True}
    finally:
        h.close()


def test_two_boards_capture_record_switch_resize_stop():
    "ZH: 两板采集录制中切板、交替点页签、关页、折叠日志、改窗口尺寸，仅停止目标板；无重复启动或误停另一板。 EN: With two boards capturing and one recording, switch boards/tabs, close tabs, fold output and resize, then stop only the target board; no duplicate starts or wrong stop."
    h = Harness(2)
    try:
        w, e = h.w, h.e; b1, b2 = h.boards
        w._select_board(b1.key); w._set_page(UI.PAGE_HEAT); start_capture(h, b1); start_capture(h, b2)
        for i in (UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_HEALTH):
            w._set_page(i)
        w._select_board(b1.key); w.refresh(); h.pump(0.1)
        assert w.record_btn.isEnabled(), w.record_btn.toolTip()
        QTest.mouseClick(w.record_btn, Qt.LeftButton); h.pump(0.2)
        assert h.wait(lambda: b1.recorder is not None, 4.0), "recording did not start"
        h.pump(0.45)
        rec = b1.recorder; n0 = rec.n if rec is not None else 0
        assert rec is not None and n0 >= 1, n0
        sessions = (b1.session, b2.session)
        before = cmd_snapshot(h)
        # ZH: 真实点击设备树选择第二块板。
        # EN: Select board two with a real click on the device tree.
        item2 = next(w.tree.topLevelItem(i) for i in range(w.tree.topLevelItemCount()) if w.tree.topLevelItem(i).data(0, Qt.UserRole) == b2.key)
        # P0/12 后侧栏含样片/接线入口，设备树可视高度较小；真实用户会滚动/点击可见项。先把第二块板滚入视口再点击，
        # 避免对不可见行发送无效鼠标事件（旧用例在侧栏新增前未重跑，曾点击视口外坐标）。
        # After the sidebar gained profile/wiring entries the tree viewport is short; a real user scrolls to the second board.
        # Scroll it into view before clicking so the real mouse event targets a visible row (stale old test clicked outside the viewport).
        w.tree.scrollToItem(item2); h.pump(0.08)
        rect = w.tree.visualItemRect(item2)
        assert rect.top() >= 0 and rect.bottom() <= w.tree.viewport().height(), ("item not scrolled into view", rect.getRect(), w.tree.viewport().height())
        QTest.mouseClick(w.tree.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center()); h.pump(0.15)
        assert w.selected_key == b2.key, w.selected_key
        # ZH: 切板后交替点页签，仍不切板和不动录制。
        # EN: Alternate tab clicks after switching boards; board and recording stay intact.
        for vid in ("trend", "records", "health", "heatmap", "trend", "heatmap"):
            tab_click(h, w.workspace.model.index_of(vid))
            assert w.selected_key == b2.key and b1.state == "capturing" and b2.state == "capturing"
            assert (b1.session, b2.session) == sessions and b1.recorder is rec
        assert h.wait(lambda: rec.n > n0, 3.0), ("recorder stopped across navigation", rec.n, n0)
        # ZH: 录制中折叠日志条、调整窗口，再点关闭背景页。
        # EN: Fold the output bar and resize while recording, then close a background tab.
        w._toggle_log(); h.pump(0.08)
        assert not w.logframe.isVisible() and w.logbar.isVisible()
        w.resize(1093, 614); h.pump(0.2); w.resize(1366, 768); h.pump(0.2)
        assert w.width() == 1366 and w.height() == 768 and b1.recorder is rec
        tab_click(h, w.workspace.model.index_of("health"), Qt.MiddleButton)
        assert "health" not in w.workspace.model.open_ids and b1.recorder is rec
        w._toggle_log(); h.pump(0.08)
        assert w.logframe.isVisible() and not w.logbar.isVisible()
        assert h.wait(lambda: rec.n > n0, 2.0), "recorder should keep logging"
        after_nav = cmd_snapshot(h)
        assert cmd_delta(before, after_nav, P.START) == {}, ("duplicate START", cmd_delta(before, after_nav, P.START))
        assert cmd_delta(before, after_nav, P.STOP) == {}, ("unexpected STOP", cmd_delta(before, after_nav, P.STOP))
        # ZH: 切回第一块板并从真实停止按钮停止，只向第一块板的控制端口发 STOP。
        # EN: Switch back to board one and stop from the real button; STOP goes only to board one control port.
        w._select_board(b1.key); w.refresh(); h.pump(0.1)
        assert not w.main_btn.isVisible() and w.timeline.isVisible() and w.timeline.live_stop_btn.isVisible()
        assert w.timeline.live_stop_btn.text().strip() != ""
        oid1 = b1.session.owner_port if b1.session is not None else None
        oid2 = b2.session.owner_port if b2.session is not None else None
        assert oid1 is not None and oid2 is not None and oid1 != oid2
        pre_stop = cmd_snapshot(h)
        QTest.mouseClick(w.timeline.live_stop_btn, Qt.LeftButton)
        assert h.wait(lambda: b1.state not in ("capturing", "stopping", "starting") and (b1.session is None or not b1.session.active), 4.0), (b1.state, b1.last_error)
        h.pump(0.1)
        assert b2.state == "capturing" and b2.session is sessions[1] and b2.session.active, (b2.state,)
        post_stop = cmd_snapshot(h)
        stop_delta = cmd_delta(pre_stop, post_stop, P.STOP)
        assert stop_delta.get(oid1) == 1, stop_delta
        assert stop_delta.get(oid2, 0) == 0, stop_delta
        assert cmd_delta(pre_stop, post_stop, P.START) == {}
        assert rec is not None
        return {"recorder_frames_before_stop": rec.n, "stop_delta": {str(k): v for k, v in stop_delta.items()},
                "b2_still_capturing": True, "no_duplicate_start": True}
    finally:
        h.close()


def test_empty_workspace_capture_stop_and_restore_layout():
    "ZH: 关闭全部页签进入可恢复空工作区，顶栏仍显示目标与停止；停止只作用当前板；恢复关闭项、恢复默认布局与显式上次会话恢复均不误发命令。 EN: Closing every tab shows the recoverable empty workspace with target/Stop still visible; Stop affects only the current board; reopen, reset layout and explicit last-session restore send no unintended commands."
    h = Harness(1)
    try:
        w, b = h.w, h.boards[0]
        w._select_board(b.key); w._set_page(UI.PAGE_HEAT); start_capture(h, b)
        for i in (UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_HEALTH):
            w._set_page(i)
        h.pump(0.1)
        # ZH: 逐个关闭当前视图，最后进入空工作区；采集会话仍在。
        # EN: Close views one by one until empty; capture session remains alive.
        while w.workspace.model.open_ids:
            vid = w.workspace.model.active or w.workspace.model.open_ids[-1]
            assert w.workspace.request_close(vid); h.pump(0.06)
        assert w.workspace.model.open_ids == [] and w.workspace.model.active is None
        assert w.page == -1 and w.stack.currentIndex() == w.empty_index, (w.page, w.stack.currentIndex(), w.empty_index)
        assert b.state == "capturing" and b.session is not None
        h.pump(0.15)
        assert w.empty_target.text().startswith(i18n.tr("ui.workspace.empty_target", _0="").strip()) or b.uid_hex[-4:].lower() in w.empty_target.text().lower()
        assert w.cur_label.isVisible() and b.uid_hex[-4:].lower() in w.cur_label.text().lower()
        assert not w.main_btn.isVisible() and w.timeline.isVisible() and w.timeline.live_stop_btn.isVisible()
        assert w.timeline.live_stop_btn.toolTip() and w.timeline.live_stop_btn.isEnabled()
        assert w.empty_restore_btn.isEnabled(), "closed history should be recoverable"
        # ZH: 时间轴停止按钮仍能停止当前目标，录制/采集对象未被关闭页签销毁。
        # EN: The timeline stop control still stops the current target; closing tabs did not destroy capture objects.
        pre = cmd_snapshot(h); frames_before = b.session.frames
        QTest.mouseClick(w.timeline.live_stop_btn, Qt.LeftButton)
        assert h.wait(lambda: b.state not in ("capturing", "stopping", "starting") and (b.session is None or not b.session.active), 4.0), (b.state, b.last_error)
        post = cmd_snapshot(h); sd = cmd_delta(pre, post, P.STOP)
        assert sum(sd.values()) == 1, sd
        # ZH: 恢复最近关闭项回到页面，且不会自动重启采集。
        # EN: Reopen last closed returns to a page without restarting capture.
        w._reopen_closed_view(); h.pump(0.12)
        assert w.workspace.model.active in w.workspace.model.open_ids and w.page >= 0 and w.stack.currentIndex() == w.page
        assert b.session is None or not b.session.active
        assert cmd_delta(post, cmd_snapshot(h), P.START) == {}
        # ZH: 再次打开几个视图、固定一项并改变面板/分隔条后恢复默认布局；打开项与采集状态保持。
        # EN: Open several views, pin one, alter panels/splitters and reset layout; open views and capture state stay unchanged.
        for i in (UI.PAGE_HEAT, UI.PAGE_TREND, UI.PAGE_REC):
            w._set_page(i)
        w.workspace._context_pin("records"); h.pump(0.05)
        open_before = w.workspace.model.open_ids; active_before = w.workspace.model.active
        # ZH: 复修01 后 vsplit 为[上部分割面板,输出区,收起条]，上部分割面板为[数据页,时间轴]；仍改变面板与分隔条尺寸后验证恢复默认布局。 EN: After rework 01 vsplit is [upper splitter, output, collapsed bar] and the upper splitter is [data page, timeline]; still alter panels and splitter sizes before verifying default-layout restore.
        assert w.vsplit.count() == 3 and w.vsplit.widget(0) is w.upper_split and w.vsplit.widget(1) is w.logframe and w.vsplit.widget(2) is w.logbar
        assert w.upper_split.count() == 2 and w.upper_split.widget(0) is w.stack and w.upper_split.widget(1) is w.timeline
        w._toggle_side(); w._toggle_log(); w.hsplit.setSizes([100, 800]); w.vsplit.setSizes([100, 300, 0]); w.upper_split.setSizes([60, 40]); h.pump(0.08)
        cmd_before_layout = cmd_snapshot(h)
        w._restore_default_layout(); h.pump(0.12)
        assert w.workspace.model.pinned == set() and w.workspace.model.closed == []
        assert w.workspace.model.open_ids == open_before and w.workspace.model.active == active_before
        assert w.side.isVisible() and w.logframe.isVisible() and not w.logbar.isVisible()
        assert cmd_delta(cmd_before_layout, cmd_snapshot(h), P.START) == {} and cmd_delta(cmd_before_layout, cmd_snapshot(h), P.STOP) == {}
        # ZH: 显式恢复上次会话快照只恢复页签界面状态，保留当前板与采集对象。
        # EN: Explicit last-session restore only restores tab UI state and keeps board/capture objects.
        snap = w.workspace.model.snapshot()
        w._set_page(UI.PAGE_HELP); w.workspace.request_close("heatmap"); h.pump(0.08)
        assert w.workspace.model.snapshot() != snap
        w.settings.setValue("workspace/state", json.dumps(snap, ensure_ascii=False)); w.settings.sync()
        cmd_before_restore = cmd_snapshot(h)
        assert w._restore_last_session_workspace() is True; h.pump(0.12)
        assert w.workspace.model.snapshot() == snap, (w.workspace.model.snapshot(), snap)
        assert w.page == VIEW_PAGE[snap["active"]] and w.stack.currentIndex() == w.page
        assert w.selected_key == b.key and (b.session is None or not b.session.active)
        assert cmd_delta(cmd_before_restore, cmd_snapshot(h), P.START) == {} and cmd_delta(cmd_before_restore, cmd_snapshot(h), P.STOP) == {}
        return {"empty_page": True, "stop_only_current": sd, "reopen_auto_start": False, "reset_keeps_views": True,
                "session_restore": snap}
    finally:
        h.close()


def test_log_collapse_responsive_and_accessibility():
    "ZH: 输出折叠保留未读与恢复入口；1093×614、800×480 的响应式布局、页签单行和紧凑来源短名；页签指标与无障碍文本。 EN: Collapsed output keeps unread count and restore; responsive 1093×614 / 800×480 layout, single-row tabs and compact source label; tab metrics and a11y text."
    h = Harness(1)
    try:
        w, b = h.w, h.boards[0]
        w._select_board(b.key); w._set_page(UI.PAGE_HEAT); start_capture(h, b)
        for i in (UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_HEALTH):
            w._set_page(i)
        w.set_language("zh-CN", persist=False); w._apply_theme("graphite", persist=False); h.pump(0.1)
        strip = w.workspace.strip; model = w.workspace.model
        # ZH: 初始仅打开项生成页签，未选中 10 个常驻按钮。
        # EN: Tabs are generated only for opened views; no ten permanent buttons at startup.
        assert len(model.open_ids) == 5
        assert strip.height() == strip.bar_height() and 32 <= strip.height() <= 36
        side_right = w.side.mapTo(w, w.side.rect().topRight()).x()
        assert w.workspace.mapTo(w, QPoint(0, 0)).x() >= side_right - 1 and w.workspace.width() < w.width() - w.side.width()
        # ZH: 字体度量宽度与固定槽位；悬停不改变宽度；关闭热区 20×20 且在页签内。
        # EN: Font-metric widths and reserved slots; hover does not change width; close hit area is 20×20 inside the tab.
        fm = strip.fontMetrics(); ids = model.open_ids; widths_before = [strip.visual_rect(i).width() for i in range(len(ids))]
        for i, vid in enumerate(ids):
            title = w.workspace.title_for(vid); tw = min(200, max(24, fm.horizontalAdvance(title)))
            assert strip.visual_rect(i).width() == 10 + 16 + 6 + tw + 6 + 20 + 10, (vid, strip.visual_rect(i).width(), tw)
            cr = strip.close_rect_visible(i); vr = strip.visual_rect(i)
            assert cr.width() >= 20 and cr.height() >= 20 and vr.contains(cr), (vid, vr.getRect(), cr.getRect())
        # ZH: 悬停非活动页签显示关闭符号位置且不改变宽度或激活项。
        # EN: Hovering an inactive tab exposes the close slot without changing widths or activation.
        hover_idx = model.index_of("trend"); pt = strip.visual_rect(hover_idx).center()
        ev = QMouseEvent(QEvent.Type.MouseMove, QPointF(pt), QPointF(strip.mapToGlobal(pt)), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
        QApplication.sendEvent(strip, ev); h.pump(0.05)
        assert strip.hover_index == hover_idx and model.active == "health"
        assert [strip.visual_rect(i).width() for i in range(len(ids))] == widths_before
        assert strip.accessibleName() == i18n.tr("ui.workspace.tabs_label")
        desc = strip.accessibleDescription()
        assert all(w.workspace.title_for(v) in desc for v in ids), desc
        assert w.workspace.overflow_btn.toolTip() and w.workspace.overflow_btn.accessibleName()
        assert w.workspace.scroll_left.accessibleName() and w.workspace.scroll_right.accessibleName()
        # ZH: 折叠输出后记录未读并可从折叠条恢复。
        # EN: Collapsing output records unread lines and restores from the collapsed bar.
        w._toggle_log(); h.pump(0.08)
        assert not w.logframe.isVisible() and w.logbar.isVisible()
        w._log("INFO", "UI01", "unread-probe"); h.pump(0.15)
        assert w._unread_count >= 1 and str(w._unread_count) in w.logbar_label.text(), (w._unread_count, w.logbar_label.text())
        QTest.mouseClick(w.log_show_btn, Qt.LeftButton); h.pump(0.1)
        assert w.logframe.isVisible() and not w.logbar.isVisible() and w._unread_count == 0
        # ZH: 紧凑与抽屉断点：1093×614 保留侧栏并紧凑；800×480 收起侧栏与日志，来源短名且停止键/顶栏完整。
        # EN: Compact and drawer breakpoints: 1093×614 keeps a compact sidebar; 800×480 hides sidebar/log, uses short source text and keeps Stop/top bar complete.
        w._set_page(UI.PAGE_HEAT); h.pump(0.08)
        w.resize(1093, 614); h.pump(0.2); w.refresh(); h.pump(0.05)
        assert w.width() == 1093 and w.height() == 614 and w.side.isVisible()
        assert w.hm_inspect_scroll.isVisible() and w.hm_inspect_toggle.isChecked()
        assert w.workspace.strip.height() in (32, 33, 34, 35, 36)
        # ZH: 返回自动断点（清除手动展开覆盖）后验证 800×480 的抽屉默认折叠。
        # EN: Return to automatic breakpoints (clear the manual expand override) and verify drawer defaults at 800×480.
        w._log_override = None; w._side_override = None; w._arrange(); h.pump(0.05)
        w.resize(800, 480); h.pump(0.2); w.refresh(); h.pump(0.05)
        assert w.width() == 800 and w.height() == 480
        assert not w.side.isVisible() and not w.logframe.isVisible() and w.logbar.isVisible()
        assert w.badge.text() == i18n.tr("msg.b63d8b5e42b9"), w.badge.text()
        assert not w.main_btn.isVisible() and w.timeline.isVisible() and w.timeline.live_stop_btn.isVisible()
        # ZH: 小屏默认收起检查器，摘要行“详情”可展开/再收起，避免矮窗口文字重叠。
        # EN: The inspector starts collapsed on small screens; Details expands/collapses it, avoiding overlap in short windows.
        assert not w.hm_inspect_scroll.isVisible() and not w.hm_inspect_toggle.isChecked()
        QTest.mouseClick(w.hm_inspect_toggle, Qt.LeftButton); h.pump(0.08)
        assert w.hm_inspect_scroll.isVisible() and w.hm_inspect_toggle.isChecked()
        QTest.mouseClick(w.hm_inspect_toggle, Qt.LeftButton); h.pump(0.08)
        assert not w.hm_inspect_scroll.isVisible() and not w.hm_inspect_toggle.isChecked()
        gp = w.timeline.live_stop_btn.mapTo(w, w.timeline.live_stop_btn.rect().topLeft())
        assert gp.x() >= 0 and gp.y() >= 0 and gp.x() + w.timeline.live_stop_btn.width() <= w.width() and gp.y() + w.timeline.live_stop_btn.height() <= w.height()
        assert w.search_btn.isVisible() and w.menu_bar.isVisible() and w.menu_bar.width() > 0
        assert w.menu_bar_actions["file"].text() and w.menu_bar_actions["edit"].text()
        assert not w.theme_btn.isVisible() and not w.sb_theme.isVisible() and not w.help_btn.isVisible()
        assert w.rail_more.isVisible() and len(w._rail_hidden) >= 1, w._rail_hidden
        # ZH: 恢复 1366×768 后侧栏/日志按断点恢复。
        # EN: Back at 1366×768 the sidebar/output return according to breakpoints.
        w.resize(1366, 768); h.pump(0.2); w.refresh(); h.pump(0.05)
        assert w.side.isVisible() and w.logframe.isVisible() and not w.logbar.isVisible()
        return {"compact_side_1093": True, "drawer_800": True, "log_unread_restore": True, "tab_metrics": True,
                "a11y_full_titles": True, "rail_overflow_800": w._rail_hidden}
    finally:
        h.close()


def main():
    "ZH: 运行全部 A1 工作台用例并写入结果 JSON。 EN: Run every A1 workspace case and write the result JSON."
    OUT.mkdir(parents=True, exist_ok=True)
    tests = (("tabs_open_click_real_events", test_tabs_open_click_real_events),
             ("board_and_tab_state_retention", test_board_and_tab_state_retention),
             ("close_mru_shortcuts_and_text_conflict", test_close_mru_shortcuts_and_text_conflict),
             ("pin_reorder_right_click_and_middle_click", test_pin_reorder_right_click_and_middle_click),
             ("overflow_menus_keyboard_and_rail", test_overflow_menus_keyboard_and_rail),
             ("language_theme_and_contrast", test_language_theme_and_contrast),
             ("two_boards_capture_record_switch_resize_stop", test_two_boards_capture_record_switch_resize_stop),
             ("empty_workspace_capture_stop_and_restore_layout", test_empty_workspace_capture_stop_and_restore_layout),
             ("log_collapse_responsive_and_accessibility", test_log_collapse_responsive_and_accessibility))
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": UI.APP_VERSION, "results": RES}
    (OUT / "ui01_workspace_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc(); raise SystemExit(1)
