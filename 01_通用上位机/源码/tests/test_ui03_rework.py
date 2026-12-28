"""ZH: UI优化03 局部返工回归：菜单快照与目标身份、真实菜单点击/STOP 命令、双语顶栏宽度分配与英文方向用语。

EN: UI optimization 03 partial rework regression: menu snapshots/target identity, real menu-click/STOP commands, bilingual top-bar width allocation and English direction copy.
"""
from __future__ import annotations
import json, os, sys, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "UI优化03" / "host" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import Qt, QPoint, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import test_ui01_workspace as T
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import workspace as WS
from arrayreader import protocol as P
from arrayreader import i18n
APP = QApplication.instance() or QApplication([])
RES = {}
TOP_NAMES = ("logo_btn", "search_btn", "badge", "cur_label", "top_version", "main_btn",
             "stop_all_btn", "record_btn", "theme_btn", "help_btn", "top_more_btn")
WIDTHS = (520, 640, 700, 800, 830, 850, 920, 980, 1050, 1093, 1120, 1366)

def note(name, fn):
    "ZH: 运行一个 UI03 用例并记录结果。 EN: Run one UI03 case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)

def _stop_counts(h):
    "ZH: 记录每个端口实际发送的 STOP 命令计数（引擎 cmd_counts）。 EN: Record actual STOP command counts sent by each port (engine cmd_counts)."
    return {pid: int(p.cmd_counts.get(P.STOP, 0)) for pid, p in h.e.ports.items()}

def _stop_delta(before, after):
    "ZH: 计算 STOP 命令计数增量。 EN: Compute STOP command count deltas."
    return {pid: after.get(pid, 0) - before.get(pid, 0) for pid in set(before) | set(after) if after.get(pid, 0) != before.get(pid, 0)}

def _ensure_capture(h, b):
    "ZH: 确保板卡在采集并等待首帧。 EN: Ensure a board is capturing and has produced its first frame."
    if b.state in ("capturing", "waiting_first", "starting"):
        return
    T.start_capture(h, b)

def _tick_until(h, cond, timeout=5.0):
    "ZH: 仅推进引擎直到条件成立（不处理 Qt 事件，适合在菜单事件循环内改变采集状态）。 EN: Advance only the engine until a condition holds (no Qt event processing; suitable for changing capture state inside a menu event loop)."
    end = time.time() + float(timeout)
    while time.time() < end:
        h.e.tick()
        if cond():
            return True
        time.sleep(0.002)
    return bool(cond())

def _start_capture_sync(h, b):
    "ZH: 仅通过引擎启动采集并等待首帧，不泵 Qt 事件。 EN: Start acquisition through the engine only and wait for the first frame without pumping Qt events."
    assert h.e.start_capture(b.key, 2, False, 10000)[0]
    assert _tick_until(h, lambda: b.state == "capturing" and b.session is not None and b.latest_codes is not None, 4.0), (b.key, b.state, b.last_error)

def _stop_board(h, b, stopper=None, process_events=True):
    "ZH: 直接用既有引擎停止并等待板卡离开采集态（用于夹具准备/清理；可传原始未包装函数）。 EN: Stop through the existing engine and wait until the board leaves capture states (fixture setup/cleanup; an unwrapped function may be passed)."
    fn = stopper or h.e.stop_capture
    if b.state in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed") or (b.session is not None and b.session.active):
        ok, _msg = fn(b.key)
        if ok:
            cond = lambda: b.state not in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed")
            waited = h.wait(cond, 5.0) if process_events else _tick_until(h, cond, 5.0)
            assert waited, (b.key, b.state)

def _menu_click_stop_all(w, h, on_menu=None):
    "ZH: 以真实鼠标点击打开停止全部菜单，在菜单事件循环内执行可选变更后点击第一项启用的批量动作；返回菜单清单与结果。 EN: Open Stop All with a real mouse click, optionally mutate state inside the menu event loop, then click the first enabled batch action; return listed copy and outcome."
    seen = {"visible": False, "listed": [], "still": [], "action": None, "mutated": None}
    def interact():
        "ZH: 菜单打开后的事件回调。 EN: Callback after the menu opens."
        menu = getattr(w, "_stop_all_menu", None)
        if menu is None:
            return
        seen["visible"] = bool(menu.isVisible())
        seen["listed"] = [a.text() for a in menu.actions()]
        if on_menu is not None:
            seen["mutated"] = on_menu(menu, seen)
        seen["still"] = [a.text() for a in menu.actions()]
        acts = [a for a in menu.actions() if a.isEnabled() and not a.isSeparator()]
        if acts:
            seen["action"] = acts[0].text()
            QTest.mouseClick(menu, Qt.LeftButton, Qt.NoModifier, menu.actionGeometry(acts[0]).center())
        else:
            menu.close()
    QTimer.singleShot(100, interact)
    assert w.stop_all_btn.isEnabled(), "Stop All button must be enabled for an actionable target"
    QTest.mouseClick(w.stop_all_btn, Qt.LeftButton)
    h.pump(0.5)
    return seen

def test_stop_all_menu_new_board_cancels_then_normal_two_boards():
    "ZH: 真实菜单显示 1 块后新板开始采集：点击动作必须取消、不发 STOP、保留两块采集并提示重开菜单；再次打开正常两板菜单后实际给两板发 STOP 并逐板报告。 EN: Real menu showing one board then a new board starts: clicking must cancel, send no STOP, keep both capturing and show a re-confirm notice; reopening the normal two-board menu must send actual STOP to both with per-board results."
    h = T.Harness(2)
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w.set_language("zh-CN", persist=False); w._select_board(b1.key); w._set_page(UI.PAGE_HEAT)
        T.start_capture(h, b1); w.refresh(); h.pump(0.12)
        assert b2.state == "idle" and b1.state == "capturing"
        orig = h.e.stop_capture; rec_calls = []
        def rec(key, *a, **k):
            "ZH: 记录真实执行路径对引擎 stop_capture 的调用。 EN: Record calls to engine stop_capture made by the real execution path."
            rec_calls.append(key); return orig(key, *a, **k)
        h.e.stop_capture = rec
        ports_before = _stop_counts(h); owners = {b1.key: b1.session.owner_port}
        def add_second(menu, seen):
            "ZH: 菜单保持打开时启动第二块板。 EN: Start the second board while the menu remains open."
            T.start_capture(h, b2)
            seen["when_clicked"] = [b1.state, b2.state]
            seen["still_shown"] = [a.text() for a in menu.actions()]
            owners[b2.key] = b2.session.owner_port
            return {"when_clicked": seen["when_clicked"], "still_shown": seen["still_shown"]}
        first = _menu_click_stop_all(w, h, add_second)
        assert first["visible"] and "1" in first["listed"][0] and any(w.engine.board_display(b1) in x for x in first["listed"]), first
        assert first["mutated"]["when_clicked"] == ["capturing", "capturing"] and first["mutated"]["still_shown"] == first["listed"]
        assert rec_calls == [] and _stop_delta(ports_before, _stop_counts(h)) == {}, (rec_calls, _stop_delta(ports_before, _stop_counts(h)))
        assert b1.state == "capturing" and b2.state == "capturing", (b1.state, b2.state)
        assert w._last_stop_all_result == [] and w._last_stop_all_cancel and w._last_stop_all_cancel["reason"] == "target_or_session_changed"
        assert w._last_stop_all_cancel["notice"] and w._last_stop_all_cancel["notice"] in w.stop_all_btn.toolTip()
        assert len(w._last_stop_all_cancel["snapshot"]) == 1 and len(w._last_stop_all_cancel["current"]) == 2, w._last_stop_all_cancel
        assert w._last_stop_all_cancel["notice"] in w.log.toPlainText()
        cancel_states = [b1.state, b2.state]
        cancel_snapshot = list(w._last_stop_all_cancel["snapshot"])
        cancel_current = list(w._last_stop_all_cancel["current"])
        cancel_calls = list(rec_calls)
        # ZH: 重新打开菜单后快照与当前两板完全匹配，正常停止两板。 EN: Reopened menu now snapshots the matching two-board set and stops both.
        before_ok = _stop_counts(h); calls_before_ok = len(rec_calls)
        second = _menu_click_stop_all(w, h)
        assert second["action"] and "2" in second["listed"][0] and any(w.engine.board_display(b1) in x for x in second["listed"]) and any(w.engine.board_display(b2) in x for x in second["listed"]), second
        assert len(rec_calls) - calls_before_ok == 2 and set(rec_calls[calls_before_ok:]) == {b1.key, b2.key}, rec_calls
        delta = _stop_delta(before_ok, _stop_counts(h))
        assert delta.get(owners[b1.key]) == 1 and delta.get(owners[b2.key]) == 1, (delta, owners)
        assert [r["outcome"] for r in w._last_stop_all_result] == ["requested", "requested"], w._last_stop_all_result
        assert [r["key"] for r in w._last_stop_all_result] == [b1.key, b2.key]
        assert h.wait(lambda: all(b.state not in ("capturing", "waiting_first", "starting", "stopping") for b in (b1, b2)), 5.0)
        return {"listed_before": first["listed"], "still_shown": first["mutated"]["still_shown"], "when_clicked": first["mutated"]["when_clicked"],
                "after_cancel_states": cancel_states, "cancel_snapshot": cancel_snapshot,
                "cancel_current": cancel_current, "cancel_calls": cancel_calls,
                "normal_listed": second["listed"], "normal_calls": rec_calls[calls_before_ok:], "stop_delta": delta,
                "normal_results": w._last_stop_all_result}
    finally:
        try: h.e.stop_capture = orig
        except Exception: pass
        h.close()

def test_stop_all_menu_swap_new_session_and_lost_cancel():
    "ZH: 等数量换板、同板新会话、目标失联三种真实菜单变化：动作全部取消、不向新目标/新会话发 STOP，记录前后清单和设备身份变化。 EN: Same-count board swap, same-board new session and target loss in real menus: every action cancels, sends no STOP to new targets/sessions, and records the before/after lists and identity changes."
    details = {}
    h = T.Harness(2)
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w.set_language("zh-CN", persist=False); w._set_page(UI.PAGE_HEAT)
        orig = h.e.stop_capture; rec_calls = []
        def rec(key, *a, **k):
            "ZH: 记录点击动作实际发出的引擎调用。 EN: Record engine calls made by the clicked action."
            rec_calls.append(key); return orig(key, *a, **k)
        h.e.stop_capture = rec
        # ZH: 等数量换板：菜单打开期间 b1 停止、b2 开始。 EN: Same-count swap: b1 stops and b2 starts while the menu is open.
        w._select_board(b1.key); T.start_capture(h, b1); w.refresh(); h.pump(0.1)
        def swap(menu, seen):
            "ZH: 菜单保持打开时替换为另一块采集中板卡。 EN: Replace with another capturing board while the menu stays open."
            _stop_board(h, b1, orig, process_events=False); _start_capture_sync(h, b2); seen["state_inside"] = [b1.state, b2.state]
            seen["counts_after_mutation"] = _stop_counts(h)
            return seen["state_inside"]
        swap_seen = _menu_click_stop_all(w, h, swap)
        assert swap_seen["mutated"] == ["idle", "capturing"]
        assert rec_calls == [] and b1.state == "idle" and b2.state == "capturing", (rec_calls, b1.state, b2.state)
        assert _stop_delta(swap_seen["counts_after_mutation"], _stop_counts(h)) == {}
        assert w._last_stop_all_result == [] and w._last_stop_all_cancel and w._last_stop_all_cancel["reason"] == "target_or_session_changed"
        assert [x["key"] for x in w._last_stop_all_cancel["snapshot"]] == [b1.key] and [x["key"] for x in w._last_stop_all_cancel["current"]] == [b2.key]
        details["swap"] = {"listed": swap_seen["listed"], "snapshot": w._last_stop_all_cancel["snapshot"], "current": w._last_stop_all_cancel["current"], "calls": list(rec_calls), "states": [b1.state, b2.state]}
        _stop_board(h, b2); rec_calls.clear(); h.pump(0.05)
        # ZH: 同板新会话：菜单打开期间该板启动新会话。 EN: Same board, new session while the menu is open.
        w._select_board(b1.key); T.start_capture(h, b1); w.refresh(); h.pump(0.1)
        old_session = b1.session; old_sid = old_session.sid
        def new_session(menu, seen):
            "ZH: 菜单保持打开时在同一板卡上结束旧会话并启动新会话。 EN: End the old session and start a new one on the same board while the menu stays open."
            _stop_board(h, b1, orig, process_events=False); _start_capture_sync(h, b1); seen["old_sid"] = old_sid; seen["new_sid"] = b1.session.sid; seen["same_session"] = b1.session is old_session
            seen["counts_after_mutation"] = _stop_counts(h)
            return seen
        sess_seen = _menu_click_stop_all(w, h, new_session)
        assert sess_seen["mutated"]["same_session"] is False and b1.session is not old_session
        assert rec_calls == [] and b1.state == "capturing" and _stop_delta(sess_seen["counts_after_mutation"], _stop_counts(h)) == {}
        assert w._last_stop_all_result == [] and w._last_stop_all_cancel["reason"] == "target_or_session_changed"
        assert [x["key"] for x in w._last_stop_all_cancel["snapshot"]] == [x["key"] for x in w._last_stop_all_cancel["current"]] == [b1.key]
        details["same_board_new_session"] = {"listed": sess_seen["listed"], "old_sid": old_sid, "new_sid": b1.session.sid,
                                             "same_session": False, "snapshot": w._last_stop_all_cancel["snapshot"],
                                             "current": w._last_stop_all_cancel["current"], "calls": list(rec_calls), "state": b1.state}
        _stop_board(h, b1); h.pump(0.05)
    finally:
        try: h.e.stop_capture = orig
        except Exception: pass
        h.close()
    h2 = T.Harness(1)
    try:
        w, b = h2.w, h2.boards[0]
        w.set_language("zh-CN", persist=False); w._select_board(b.key); w._set_page(UI.PAGE_HEAT); T.start_capture(h2, b); w.refresh(); h2.pump(0.1)
        def lose(menu, seen):
            "ZH: 菜单保持打开时断开目标板端口。 EN: Disconnect the target board ports while the menu stays open."
            h2.e.disconnect_board(b.key); _tick_until(h2, lambda: b.state not in ("capturing", "waiting_first", "starting"), 2.0); seen["state_inside"] = b.state; return b.state
        lost_seen = _menu_click_stop_all(w, h2, lose)
        assert w._last_stop_all_result == [] and w._last_stop_all_cancel and w._last_stop_all_cancel["reason"] == "target_or_session_changed"
        assert b.state not in ("capturing", "stopping")
        assert any(x["key"] == b.key for x in w._last_stop_all_cancel["snapshot"])
        assert not any(x["key"] == b.key for x in w._last_stop_all_cancel["current"])
        details["lost"] = {"listed": lost_seen["listed"], "state_inside": lost_seen["mutated"], "snapshot": w._last_stop_all_cancel["snapshot"], "current": w._last_stop_all_cancel["current"]}
        return details
    finally:
        h2.close()

def test_stop_all_partial_failure_single_stop_and_unconfirmed_only():
    "ZH: 两板菜单动作部分失败时逐板报告且只停成功板；单板停止仍只停当前板；仅停止中/未确认时不宣称可停止、不调用引擎。 EN: Partial menu failure reports per board and stops only the successful board; Stop Current still stops only the current board; with only stopping/unconfirmed entries no stoppable count or engine call is claimed."
    details = {}
    h = T.Harness(2)
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w.set_language("zh-CN", persist=False); w._select_board(b1.key); w._set_page(UI.PAGE_HEAT)
        T.start_capture(h, b1); T.start_capture(h, b2); w.refresh(); h.pump(0.12)
        orig = h.e.stop_capture; rec_calls = []
        def partial(key, *a, **k):
            "ZH: 对第二块板模拟停止失败，第一块走真实停止。 EN: Simulate a stop failure for the second board while the first follows the real path."
            rec_calls.append(key)
            if key == b2.key: return False, "simulated partial failure"
            return orig(key, *a, **k)
        h.e.stop_capture = partial
        owner1, owner2 = b1.session.owner_port, b2.session.owner_port
        before = _stop_counts(h)
        seen = _menu_click_stop_all(w, h)
        assert seen["action"] and "2" in seen["listed"][0]
        assert rec_calls == [b1.key, b2.key], rec_calls
        outcomes = {r["key"]: r["outcome"] for r in w._last_stop_all_result}
        assert outcomes == {b1.key: "requested", b2.key: "failed"}, w._last_stop_all_result
        assert any("simulated partial failure" in r["message"] for r in w._last_stop_all_result)
        delta = _stop_delta(before, _stop_counts(h))
        assert delta.get(owner1) == 1 and delta.get(owner2, 0) == 0, (delta, owner1, owner2)
        assert h.wait(lambda: b1.state not in ("capturing", "stopping", "starting"), 4.0) and b2.state == "capturing"
        details["partial"] = {"listed": seen["listed"], "calls": list(rec_calls), "stop_delta": delta, "results": w._last_stop_all_result, "states": [b1.state, b2.state]}
        h.e.stop_capture = orig
        # ZH: 单板“停止当前板”仍保持独立。 EN: Single-board Stop Current remains independent.
        T.start_capture(h, b1); w.refresh(); h.pump(0.1)
        rec_calls.clear(); before = _stop_counts(h); owner1 = b1.session.owner_port
        QTest.mouseClick(w.main_btn, Qt.LeftButton); h.pump(0.4)
        assert rec_calls == [], "wrapper is restored, so inspect actual command counters instead"
        delta = _stop_delta(before, _stop_counts(h))
        assert delta.get(owner1) == 1 and "simulated partial failure" not in str(delta), delta
        assert h.wait(lambda: b1.state not in ("capturing", "stopping", "starting"), 4.0) and b2.state == "capturing"
        assert b2.session is not None and b2.session.active
        details["single_stop"] = {"stop_delta": delta, "states": [b1.state, b2.state]}
        # ZH: 仅未确认状态不提供可执行批量动作/数量。 EN: Unconfirmed-only state exposes no executable batch action or stoppable count.
        _stop_board(h, b2); h.pump(0.05)
        b1.state = "stop_unconfirmed"; w.refresh(); h.pump(0.1)
        assert not w.stop_all_btn.isEnabled(), "only report-only targets must not enable Stop All"
        assert "(1)" not in w.stop_all_btn.text() and "(1)" not in w.stop_all_btn.accessibleName(), (w.stop_all_btn.text(), w.stop_all_btn.accessibleName())
        snap = w._stop_all_snapshot()
        assert snap["actionable"] == [] and len(snap["report_only"]) == 1, snap
        menu = w._build_stop_all_menu(); enabled = [a for a in menu.actions() if a.isEnabled() and not a.isSeparator()]
        labels = [a.text() for a in menu.actions() if not a.isSeparator()]
        assert enabled == [] and not any("1 个目标" in x for x in labels), (enabled, labels)
        before = _stop_counts(h); calls_before = len(rec_calls)
        unc = w._stop_all_captures(snap)
        assert [r["outcome"] for r in unc] == ["unconfirmed"] and b1.state == "stop_unconfirmed"
        assert len(rec_calls) == calls_before and _stop_delta(before, _stop_counts(h)) == {}
        details["unconfirmed_only"] = {"labels": labels, "enabled_actions": len(enabled), "button_text": w.stop_all_btn.text(), "results": unc, "calls_delta": len(rec_calls) - calls_before, "stop_delta": _stop_delta(before, _stop_counts(h))}
        return details
    finally:
        try: h.e.stop_capture = orig
        except Exception: pass
        h.close()

def _top_state(w):
    "ZH: 读取顶栏布局完成后的真实控件矩形、文字宽度/所需宽度、重叠和隐藏/更多状态。 EN: Read completed top-bar widget rectangles, text/required widths, overlaps and hidden/More state."
    lay = w.top.layout(); lay.activate()
    items = []
    for name in TOP_NAMES:
        wd = getattr(w, name, None)
        if wd is None or not wd.isVisible(): continue
        p = wd.mapTo(w, QPoint(0, 0)); g = wd.geometry()
        text = wd.text() if hasattr(wd, "text") else ""
        hint = wd.sizeHint().width(); req = min(hint, wd.maximumWidth())
        adv = wd.fontMetrics().horizontalAdvance(text) if text else 0
        items.append({"name": name, "text": text, "window_rect": [p.x(), p.y(), wd.width(), wd.height()],
                      "top_rect": [g.x(), g.y(), g.width(), g.height()], "width": wd.width(), "size_hint_width": hint,
                      "required_width": req, "text_advance": adv, "clipped": bool(wd.width() + 1 < req),
                      "enabled": wd.isEnabled()})
    overlaps = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            a = items[i]["window_rect"]; b = items[j]["window_rect"]
            ax, ay, aw, ah = a; bx, by, bw, bh = b
            if ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah:
                overlaps.append([items[i]["name"], items[j]["name"]])
    outside = [it["name"] for it in items if it["window_rect"][0] < 0 or it["window_rect"][1] < 0 or
               it["window_rect"][0] + it["window_rect"][2] > w.width() or it["window_rect"][1] + it["window_rect"][3] > w.height()]
    hidden = sorted(getattr(w, "top_hidden", set()))
    menu_labels = [a.text() for a in w._build_top_more_menu().actions()] if w.top_more_btn.isVisible() else []
    return {"items": items, "overlaps": overlaps, "outside": outside, "hidden": hidden,
            "top_more_visible": w.top_more_btn.isVisible(), "top_more_menu": menu_labels, "top_width": w.top.width(), "window": [w.width(), w.height()],
            "dpr": round(float(w.devicePixelRatioF()), 3)}

def test_top_bar_measured_widths_bilingual_dual_single_sidebar():
    "ZH: 双语、单/双板采集、侧栏开关、12 个逻辑宽度下，以实际字体/布局矩形验证顶栏无重叠/越界/文字裁切，来源/目标尾号/停止当前板可见，固件短入口、更多菜单与搜索压缩按需生效。 EN: Across 12 logical widths with zh/en, dual/single captures, sidebar on/off, use actual font/layout rectangles to verify no overlap/outside/text clipping, visible source/target tail/Stop Current, short firmware entry, More menu and search compression when needed."
    rows = []; issues = []
    h = T.Harness(2)
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w._select_board(b1.key); w._set_page(UI.PAGE_HEAT)
        T.start_capture(h, b1); T.start_capture(h, b2); h.pump(0.1)
        for mode in ("dual", "single"):
            if mode == "single":
                _stop_board(h, b2); w.refresh(); h.pump(0.08)
            for width in WIDTHS:
                height = 614 if width >= 980 else 480
                for lang in ("zh-CN", "en-US"):
                    for side in (False, True):
                        w.set_language(lang, persist=False)
                        w.resize(width, height); w._side_override = side; w._arrange(); h.pump(0.11)
                        w.refresh(); h.pump(0.04)
                        snap = _top_state(w)
                        row_issues = []
                        if snap["overlaps"]: row_issues.append("overlap")
                        if snap["outside"]: row_issues.append("outside")
                        clipped = [it["name"] for it in snap["items"] if it["clipped"]]
                        if clipped: row_issues.append("clipped:" + ",".join(clipped))
                        names = {it["name"]: it for it in snap["items"]}
                        tail = b1.uid_hex[-4:].upper()
                        for required in ("badge", "cur_label", "main_btn", "search_btn", "stop_all_btn"):
                            if required not in names: row_issues.append("missing:" + required)
                        if "badge" not in names or not names["badge"]["text"].strip(): row_issues.append("badge_text")
                        if tail not in (names.get("cur_label") or {}).get("text", ""): row_issues.append("target_tail_label")
                        if b1.state == "capturing" and tail not in (names.get("main_btn") or {}).get("text", "") and width >= 520:
                            row_issues.append("target_tail_stop")
                        if "main_btn" not in names or names["main_btn"]["clipped"]: row_issues.append("stop_clip")
                        if not side:
                            if "top_version" not in names: row_issues.append("firmware_missing")
                            elif not (names["top_version"]["text"] and "v" in names["top_version"]["text"].lower()): row_issues.append("firmware_short_text")
                            elif w.top_version.toolTip() == "": row_issues.append("firmware_tooltip")
                        if names.get("search_btn", {}).get("text", "") == "":
                            if w.search_btn.icon().isNull() or not w.search_btn.toolTip(): row_issues.append("search_icon")
                        if bool(snap["hidden"]) != bool(snap["top_more_visible"]): row_issues.append("more_visibility")
                        for hidden_name, expected in (("logo", i18n.tr("msg.79cc871ca992")), ("record", w.record_btn.text()), ("theme", i18n.tr("msg.e848ddd48253")), ("help", i18n.tr("msg.bf939021425b"))):
                            if hidden_name in snap["hidden"] and expected not in snap["top_more_menu"]: row_issues.append("more_missing:" + hidden_name)
                        row = {"mode": mode, "width": width, "height": height, "lang": lang, "side": side, "issues": row_issues, **snap}
                        rows.append(row)
                        if row_issues: issues.append(row)
        assert not issues, [{"mode": r["mode"], "width": r["width"], "lang": r["lang"], "side": r["side"], "issues": r["issues"], "overlaps": r["overlaps"], "outside": r["outside"], "items": [(i["name"], i["text"], i["width"], i["required_width"]) for i in r["items"]]} for r in issues[:5]]
        return {"rows": rows, "combinations": len(rows), "issues": issues}
    finally:
        h.close()

def test_english_direction_and_command_copy():
    "ZH: 检查英文 Order/Bank issue/List Issues 修正、同义方向/反向/固定方向提示、简短方向控件文案与完整提示，同时中文键值保持。 EN: Verify corrected English Order/Bank issue/List Issues copy, consistent forward/reverse/fixed-direction wording, concise direction control labels with full tooltips, while Chinese key values stay intact."
    en_zh = i18n.tr("msg.b114b91547d7")
    assert en_zh in ("命令", "Commands")
    h = T.Harness(2)
    try:
        w, b1 = h.w, h.boards[0]
        w._apply_theme("lavender", persist=False); w.set_language("zh-CN", persist=False); w._select_board(b1.key); w._set_page(UI.PAGE_HEAT); T.start_capture(h, b1); h.pump(0.1)
        assert i18n.tr("msg.b114b91547d7") == "命令" and i18n.tr("msg.c92dadaea3a4") == "FWD · 行发列收" and i18n.tr("msg.9026edbc8654") == "REV · 列发行收"
        w.set_language("en-US", persist=False); w.refresh(); h.pump(0.12)
        assert i18n.tr("msg.b114b91547d7") == "Commands"
        assert i18n.tr("msg.c92dadaea3a4") == "FWD · Drive rows, sense columns"
        assert i18n.tr("msg.9026edbc8654") == "REV · Drive columns, sense rows"
        assert "Bank issue" not in json.dumps(i18n._catalogs["en-US"], ensure_ascii=False)
        assert "List Issues" not in json.dumps(i18n._catalogs["en-US"], ensure_ascii=False)
        assert w.dir_combo.itemText(0) == "Row TX / Col RX" and w.dir_combo.itemText(1) == "Col TX / Row RX"
        assert w.dir_combo.toolTip() and ("Drive rows" in w.dir_combo.toolTip() or "Fixed-direction" in w.dir_combo.toolTip() or "FWD" in w.dir_combo.toolTip() or "locked" in w.dir_combo.toolTip()), w.dir_combo.toolTip()
        _stop_board(h, b1); w.refresh(); h.pump(0.1)
        if w.dir_combo.isEnabled():
            w.dir_combo.setCurrentIndex(0); h.pump(0.05); w.refresh(); h.pump(0.05)
            assert "Drive rows, sense columns" in w.dir_combo.toolTip(), w.dir_combo.toolTip()
            w.dir_combo.setCurrentIndex(1); h.pump(0.05); w.refresh(); h.pump(0.05)
            assert "Drive columns, sense rows" in w.dir_combo.toolTip(), w.dir_combo.toolTip()
        else:
            assert "Fixed-direction" in w.dir_combo.toolTip() or "locked" in w.dir_combo.toolTip(), w.dir_combo.toolTip()
        assert i18n.tr("ui.controls.dir.disabled.unidirectional") == "Fixed-direction board: FWD (drive rows, sense columns) only"
        assert i18n.tr("ui.search.short") == "Search" and i18n.tr("ui.top.more") == "More"
        return {"commands": i18n.tr("msg.b114b91547d7"), "fwd": i18n.tr("msg.c92dadaea3a4"), "rev": i18n.tr("msg.9026edbc8654"),
                "combo_items": [w.dir_combo.itemText(0), w.dir_combo.itemText(1)], "combo_tooltip": w.dir_combo.toolTip(), "combo_enabled": bool(w.dir_combo.isEnabled())}
    finally:
        h.close()

def main():
    "ZH: 运行全部 UI优化03 回归并写入结果 JSON。 EN: Run every UI optimization 03 regression and write the result JSON."
    OUT.mkdir(parents=True, exist_ok=True)
    tests = (("stop_all_menu_new_board_cancels_then_normal_two_boards", test_stop_all_menu_new_board_cancels_then_normal_two_boards),
             ("stop_all_menu_swap_new_session_and_lost_cancel", test_stop_all_menu_swap_new_session_and_lost_cancel),
             ("stop_all_partial_failure_single_stop_and_unconfirmed_only", test_stop_all_partial_failure_single_stop_and_unconfirmed_only),
             ("top_bar_measured_widths_bilingual_dual_single_sidebar", test_top_bar_measured_widths_bilingual_dual_single_sidebar),
             ("english_direction_and_command_copy", test_english_direction_and_command_copy))
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": UI.APP_VERSION, "results": RES}
    (OUT / "ui03_rework_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc(); raise SystemExit(1)
