"""ZH: 工作台交互01 · 活动栏点击与侧栏收放回归（按 更新与交互修正01 · P1 四格规则更新）：展开/收起两态下当前页只收放、点其他有效页只导航并保持原侧栏状态；含空工作区首次点击保持原状态、扩展中心、溢出菜单、键盘、抽屉、宽度记忆与采集不受影响。
EN: Workbench interaction 01 · activity-rail click and sidebar toggle regression (updated to the P1 four-state rule): in both expanded and collapsed states the current page only toggles the sidebar and another valid page only navigates while keeping the prior sidebar state; also covers empty workspace first click keeping state, extensions, overflow menu, keyboard, drawer, width memory and capture isolation.
"""
from __future__ import annotations
import json, os, sys, tempfile, time, traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = Path(os.environ.get("WB01_OUT") or (ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "01_左侧导航"))
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import QSettings, QPoint, QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from arrayreader import protocol as P, simulator as sim
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader.ui.workspace import VIEW_PAGE

APP = QApplication.instance() or QApplication([])
RES = {}


def pump(sec=0.08):
    end = time.time() + sec
    while time.time() < end:
        QApplication.processEvents(); time.sleep(0.005)


def wait_for(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        QApplication.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.01)
    return False


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3), "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-3000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


class Case:
    def __init__(self, name, *, size=(1440, 850), boards=0, capture=False):
        self.tmp = tempfile.TemporaryDirectory(prefix="wb01_rail_" + name + "_")
        self.folder = Path(self.tmp.name)
        self.qs = QSettings(str(self.folder / "settings.ini"), QSettings.IniFormat)
        self.e = Engine()
        self.w = UI.MainWindow(self.qs, engine=self.e, auto_update_check=False, poll_update_close=False)
        self.w.resize(*size); self.w.show(); pump(0.2)
        self.w._activate_page_orig = self.w._activate_page
        self.activations = []
        def counted(i):
            self.activations.append(i)
            return self.w._activate_page_orig(i)
        self.w._activate_page = counted
        self.board = None
        if boards:
            before = set(self.e.boards)
            self.e.add_simulator(sim.make_l1(roles=(1,)))
            assert wait_for(lambda: any(k not in before for k in self.e.boards), 5.0), "sim board timeout"
            self.board = next(self.e.boards[k] for k in self.e.boards if k not in before)
            assert wait_for(lambda: self.board.info is not None, 5.0), "sim info timeout"
            self.w._select_board(self.board.key); pump(0.12)
        if capture:
            w = self.w
            w._set_page(UI.PAGE_HEAT); w._main_action(); pump(0.1)
            assert wait_for(lambda: self.board.state == "capturing" and self.board.session is not None, 5.0), "capture did not start"
            self.port = self.e.ports.get(self.board.session.owner_port)
            self.sess = self.board.session
        else:
            self.port = None; self.sess = None

    def stops(self):
        if self.port is None:
            return 0
        return int(self.port.cmd_counts.get(P.STOP, 0))

    def close(self):
        try:
            if self.board is not None and self.board.state in ("capturing", "waiting_first", "starting"):
                self.e.stop_capture(self.board.key); pump(0.2)
            self.w._closed = True
            self.w.close(); self.w.deleteLater(); pump(0.08)
            self.e.stop()
        except Exception:
            pass
        try:
            self.tmp.cleanup()
        except Exception:
            pass


def click_rail(c, page, button=Qt.LeftButton, mods=Qt.NoModifier):
    btns = list(c.w.rail_buttons) + [c.w.rail_extensions]
    b = btns[page]
    assert b.isVisible() and b.isEnabled(), ("rail button not actionable", page, b.isVisible(), b.isEnabled())
    QTest.mouseClick(b, button, mods)
    pump(0.12)


def test_all_table_combinations():
    c = Case("table")
    try:
        w = c.w
        assert w.page == UI.PAGE_WELCOME
        assert w.side.isVisible() is True, "wide window should show sidebar by default"
        # expanded + other page -> navigate, sidebar stays expanded
        open0 = set(w._workspace_model.open_ids)
        click_rail(c, UI.PAGE_TREND)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is True, (w.page, w.side.isVisible())
        assert set(w._workspace_model.open_ids) == open0 | {"trend"}, w._workspace_model.open_ids
        # expanded + current page -> collapse only; page/tabs/MRU untouched
        act0 = len(c.activations); open1 = list(w._workspace_model.open_ids); mru0 = list(w._workspace_model.mru)
        click_rail(c, UI.PAGE_TREND)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is False, (w.page, w.side.isVisible())
        assert len(c.activations) == act0, ("current rail click must not reactivate page", c.activations)
        assert list(w._workspace_model.open_ids) == open1 and list(w._workspace_model.mru) == mru0
        assert [i for i, b in enumerate(w.rail_buttons) if b.isChecked()] == [UI.PAGE_TREND]
        # collapsed + other page -> navigate, sidebar stays collapsed (P1 four-state rule)
        click_rail(c, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False, (w.page, w.side.isVisible())
        assert w._workspace_model.active == "heatmap"
        # collapsed + current page -> expand without reactivation
        click_rail(c, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True, (w.page, w.side.isVisible())
        # expanded + current page -> collapse again without reactivation
        click_rail(c, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False
        act1 = len(c.activations); mru1 = list(w._workspace_model.mru)
        open1b = list(w._workspace_model.open_ids)
        click_rail(c, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True
        assert len(c.activations) == act1 and list(w._workspace_model.mru) == mru1 and list(w._workspace_model.open_ids) == open1b
        # Ctrl+B collapses; central tabs keep it collapsed; current rail icon expands without navigation
        w._toggle_side(); pump(0.1)
        assert w.side.isVisible() is False
        w._set_page(UI.PAGE_TREND); pump(0.1)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is False, "central tab navigation must keep collapsed sidebar"
        act2 = len(c.activations)
        click_rail(c, UI.PAGE_TREND)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is True
        assert len(c.activations) == act2, "expanding current page must not reactivate"
        # extensions center behaves like a page entry
        click_rail(c, UI.PAGE_EXTENSIONS)
        assert w.page == UI.PAGE_EXTENSIONS and w.side.isVisible() is True, (w.page, w.side.isVisible())
        assert w.rail_extensions.isChecked() and [i for i, b in enumerate(w.rail_buttons) if b.isChecked()] == []
        click_rail(c, UI.PAGE_EXTENSIONS)
        assert w.page == UI.PAGE_EXTENSIONS and w.side.isVisible() is False and w.rail_extensions.isChecked()
        # hints on current page
        assert "展开" in w.rail_extensions.toolTip() or "expand" in w.rail_extensions.toolTip().lower(), w.rail_extensions.toolTip()
        return {"page": w.page, "side": w.side.isVisible(), "tabs": list(w._workspace_model.open_ids)}
    finally:
        c.close()


def test_empty_workspace_and_disabled():
    c = Case("empty")
    try:
        w = c.w
        for vid in list(w._workspace_model.open_ids):
            w.workspace.request_close(vid); pump(0.05)
        assert w.page == -1, w.page
        assert [i for i, b in enumerate(w.rail_buttons) if b.isChecked()] == []
        # ensure sidebar collapsed then click any available page icon -> open target, keep sidebar collapsed
        if w.side.isVisible():
            w._toggle_side(); pump(0.1)
        click_rail(c, UI.PAGE_REC)
        assert w.page == UI.PAGE_REC and w.side.isVisible() is False, (w.page, w.side.isVisible())
        assert "records" in w._workspace_model.open_ids and w._workspace_model.active == "records"
        # empty workspace while expanded: first click opens the target and keeps the sidebar expanded
        for vid in list(w._workspace_model.open_ids):
            w.workspace.request_close(vid); pump(0.05)
        pump(0.15)
        assert w.page == -1, w.page
        w._toggle_side(); pump(0.1)
        assert w.side.isVisible() is True
        click_rail(c, UI.PAGE_TREND)
        assert w.page == UI.PAGE_TREND and w.side.isVisible() is True, (w.page, w.side.isVisible())
        # disabled entry changes nothing
        w.rail_buttons[UI.PAGE_TREND].setEnabled(False)
        state0 = (w.page, w.side.isVisible(), list(w._workspace_model.open_ids), list(w._workspace_model.mru))
        QTest.mouseClick(w.rail_buttons[UI.PAGE_TREND], Qt.LeftButton); pump(0.1)
        state1 = (w.page, w.side.isVisible(), list(w._workspace_model.open_ids), list(w._workspace_model.mru))
        assert state0 == state1, (state0, state1)
        return {"empty_open": True, "disabled_noop": True}
    finally:
        c.close()


def test_keyboard_space_enter_and_overflow():
    c = Case("keyboard", size=(1440, 620))
    try:
        w = c.w
        w._set_page(UI.PAGE_HEAT); pump(0.1)
        if not w.side.isVisible():
            w._toggle_side(); pump(0.1)
        btn = w.rail_buttons[UI.PAGE_HEAT]
        w.activateWindow(); btn.setFocus(); pump(0.08)
        before = w.side.isVisible()
        QTest.keyClick(btn, Qt.Key_Space); pump(0.15)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() != before, (before, w.side.isVisible(), w.page)
        after_space = w.side.isVisible()
        QTest.keyClick(btn, Qt.Key_Return); pump(0.15)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() != after_space, (after_space, w.side.isVisible())
        assert [i for i, b in enumerate(w.rail_buttons) if b.isChecked()] == [UI.PAGE_HEAT]
        # overflow menu: choose a hidden page entry while collapsed -> navigate and stay collapsed; menu items share rail rule
        w.resize(1440, 370); pump(0.25); w._arrange_rail(); pump(0.1)
        assert w._rail_hidden, "short window should overflow some rail entries"
        target = next((p for p in w._rail_hidden if p != w.page), None)
        assert target is not None, w._rail_hidden
        if not w.side.isVisible():
            w._toggle_side(); pump(0.1)
        if w.side.isVisible():
            w._toggle_side(); pump(0.1)
        menu = w._build_rail_more_menu()
        acts = {a.data(): a for a in menu.actions()} if menu.actions() and menu.actions()[0].data() is not None else None
        # actions have no data; find by text matching PAGE_TITLES or WORKSPACE_TITLES
        title = UI.PAGE_TITLES[target]
        act = next((a for a in menu.actions() if a.text() == title), None)
        assert act is not None, ([a.text() for a in menu.actions()], title)
        act.trigger(); pump(0.15)
        assert w.page == target and w.side.isVisible() is False, (target, w.page, w.side.isVisible())
        return {"space_toggle": True, "enter_toggle": True, "overflow_target": target}
    finally:
        c.close()


def test_drawer_width_memory_and_capture_isolation():
    c = Case("capture", capture=True, boards=1)
    try:
        w = c.w; b = c.board
        stop0 = c.stops(); sess = c.sess; port0 = dict(b.ports)
        for page in (UI.PAGE_TREND, UI.PAGE_HEAT, UI.PAGE_TREND):
            click_rail(c, page); click_rail(c, page)
        w.set_language("en-US", persist=False); pump(0.15)
        assert w.side.isVisible() is False
        click_rail(c, UI.PAGE_HEAT)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and b.state == "capturing", (w.page, w.side.isVisible(), b.state)
        w.set_language("zh-CN", persist=False); pump(0.15)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False and b.state == "capturing"
        assert b.session is sess and sess.active and dict(b.ports) == port0 and c.stops() == stop0, (c.stops(), stop0, b.state)
        # width memory: expand current HEAT, widen/narrow sidebar via splitter, collapse, re-expand
        click_rail(c, UI.PAGE_HEAT); assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True
        w.hsplit.setSizes([320, max(500, w.hsplit.width() - 320)]); pump(0.2)
        w._arrange(); pump(0.05)
        saved = int(w._side_last_width)
        click_rail(c, UI.PAGE_HEAT); assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False
        click_rail(c, UI.PAGE_HEAT); assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True
        assert abs(int(w.side.width()) - saved) <= 8, (w.side.width(), saved)
        assert b.state == "capturing" and c.stops() == stop0
        # narrow window manual expand -> drawer overlay with visible close, no squeeze of session
        w.resize(800, 500); pump(0.3); w._arrange(); pump(0.15)
        if w.side.isVisible():
            click_rail(c, UI.PAGE_HEAT); pump(0.15)
        click_rail(c, UI.PAGE_HEAT); pump(0.15)
        assert w.side.isVisible() is True and w._side_drawer_active is True, (w.side.isVisible(), w._side_drawer_active)
        assert w.side.parent() is w.split_host, w.side.parent()
        assert w.side_drawer_close.isVisible() is True
        assert b.state == "capturing" and c.stops() == stop0
        QTest.mouseClick(w.side_drawer_close, Qt.LeftButton); pump(0.15)
        assert w.side.isVisible() is False and w._side_drawer_active is False, (w.side.isVisible(), w._side_drawer_active)
        # wide again -> normal splitter; manual preference remains visible
        w.resize(1440, 850); pump(0.3); w._arrange(); pump(0.15)
        assert w.side.isVisible() is True and w.side.parent() is w.hsplit and w._side_drawer_active is False
        # very narrow: rail hidden but Ctrl+B/restore opens drawer with close button
        w.resize(600, 480); pump(0.3); w._arrange(); pump(0.15)
        assert w.rail.isVisible() is False
        if w.side.isVisible():
            w._toggle_side(); pump(0.1)
        w._toggle_side(); pump(0.2)
        assert w.side.isVisible() is True and w._side_drawer_active is True and w.side_drawer_close.isVisible()
        assert b.state == "capturing" and c.stops() == stop0
        QTest.mouseClick(w.side_drawer_close, Qt.LeftButton); pump(0.15)
        assert w.side.isVisible() is False
        # reset layout clears manual override
        w.resize(1440, 850); pump(0.3); w._restore_default_layout(); pump(0.15)
        assert w._side_override is None and w.side.isVisible() is True and b.state == "capturing" and c.stops() == stop0
        return {"stops_extra": c.stops() - stop0, "session_same": b.session is sess, "saved_width": saved, "drawer": True}
    finally:
        c.close()


def test_screenshots_and_language_hints():
    c = Case("shots")
    try:
        w = c.w; w.resize(1440, 850); pump(0.25)
        shots = OUT / "screenshots"; shots.mkdir(parents=True, exist_ok=True)
        w._set_page(UI.PAGE_TREND); pump(0.15)
        if w.side.isVisible():
            pass
        w.grab().save(str(shots / "rail_expanded_trend.png"))
        click_rail(c, UI.PAGE_TREND); pump(0.12)
        assert w.side.isVisible() is False
        w.grab().save(str(shots / "rail_collapsed_trend.png"))
        click_rail(c, UI.PAGE_HEAT); pump(0.15)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is False, (w.page, w.side.isVisible())
        w.grab().save(str(shots / "rail_switched_heat_collapsed.png"))
        click_rail(c, UI.PAGE_HEAT); pump(0.15)
        assert w.page == UI.PAGE_HEAT and w.side.isVisible() is True, (w.page, w.side.isVisible())
        w.grab().save(str(shots / "rail_switched_heat_expanded.png"))
        assert "收起" in w.rail_buttons[UI.PAGE_HEAT].toolTip() or "collapse" in w.rail_buttons[UI.PAGE_HEAT].toolTip().lower(), w.rail_buttons[UI.PAGE_HEAT].toolTip()
        w.set_language("en-US", persist=False); pump(0.15)
        assert "collapse" in w.rail_buttons[UI.PAGE_HEAT].toolTip().lower() or "expand" in w.rail_buttons[UI.PAGE_HEAT].toolTip().lower(), w.rail_buttons[UI.PAGE_HEAT].toolTip()
        return {"screenshots": [p.name for p in shots.glob("rail_*.png")]}
    finally:
        c.close()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    only = [s for s in os.environ.get("WB01_ONLY", "").split(",") if s]
    for name, fn in (
        ("all_table_combinations", test_all_table_combinations),
        ("empty_workspace_and_disabled", test_empty_workspace_and_disabled),
        ("keyboard_space_enter_and_overflow", test_keyboard_space_enter_and_overflow),
        ("drawer_width_memory_and_capture_isolation", test_drawer_width_memory_and_capture_isolation),
        ("screenshots_and_language_hints", test_screenshots_and_language_hints),
    ):
        if only and name not in only and not any(name.startswith(o) for o in only):
            continue
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": UI.APP_VERSION, "platform": os.environ.get("QT_QPA_PLATFORM", ""), "results": RES}
    (OUT / "rail_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
