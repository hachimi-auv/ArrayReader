"""ZH: UI优化02 A1 返工回归：活动栏真实几何、圆角工作台、多板停止全部与 Ctrl+Tab 循环语义。

EN: UI optimization 02 A1 rework regression: measured rail geometry, rounded workbench, multi-board Stop All and Ctrl+Tab cycle semantics.
"""
from __future__ import annotations
import json, os, sys, tempfile, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "UI优化02" / "host" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import Qt, QPoint, QPointF, QEvent, QSize
from PySide6.QtGui import QPainterPath
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import test_ui01_workspace as T
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import workspace as WS
from arrayreader.ui.workspace import VIEW_PAGE
import arrayreader.resources as R
from arrayreader import demo as demo_module
APP = QApplication.instance() or QApplication([])
THEMES = ("lavender", "graphite", "paper", "ocean", "contrast", "contrast-light")
RES = {}

def note(name, fn):
    "ZH: 运行一个返工用例并记录结果。 EN: Run one rework case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)

def _rect(widget, root):
    "ZH: 返回控件在窗口坐标系中的实际矩形。 EN: Return the widget actual rectangle in window coordinates."
    p = widget.mapTo(root, QPoint(0, 0))
    return {"x": p.x(), "y": p.y(), "w": widget.width(), "h": widget.height(),
            "right": p.x() + widget.width() - 1, "bottom": p.y() + widget.height() - 1}

def _rail_snapshot(w, page_names):
    "ZH: 记录活动栏实际几何、图标框、中心距、更多和底部设置位置。 EN: Record actual rail geometry, icon boxes, center pitch, More and bottom Settings positions."
    entries = []
    for page, b in enumerate(w._rail_page_buttons):
        r = _rect(b, w)
        ic = b.iconSize()
        entries.append({"page": page, "name": page_names[page], "visible": b.isVisible(), "rect": r,
                        "icon_box": {"x": r["x"] + (r["w"] - ic.width()) // 2, "y": r["y"] + (r["h"] - ic.height()) // 2,
                                     "w": ic.width(), "h": ic.height()},
                        "center_y": r["y"] + r["h"] / 2.0, "checked": b.isChecked(), "enabled": b.isEnabled()})
    visible = [e for e in entries if e["visible"]]
    ys = sorted(e["center_y"] for e in visible)
    pitches = [round(b - a, 3) for a, b in zip(ys, ys[1:])]
    gaps = sorted(e["rect"]["y"] for e in visible)
    return {"rail": _rect(w.rail, w), "buttons": entries, "pitches": pitches,
            "pitch_uniform": all(abs(p - 44.0) < 0.01 for p in pitches) if len(pitches) > 1 else True,
            "row_deltas": [gaps[i + 1] - gaps[i] for i in range(len(gaps) - 1)],
            "more": {**_rect(w.rail_more, w), "visible": w.rail_more.isVisible()},
            "settings": _rect(w.rail_settings, w),
            "hidden": list(getattr(w, "_rail_hidden", [])),
            "more_menu_actions": len([a for a in w._build_rail_more_menu().actions() if not a.isSeparator()])}

def test_rail_geometry_theme_language_sizes():
    "ZH: 六主题×中英×1366×768/800×480 下量取活动栏实际矩形与图标框，校验 44 中心距、最小命中 40、底部不相撞、更多入口及当前页保留。 EN: Measure actual rail/icon rectangles for all six themes in Chinese/English at both sizes; assert 44 pitch, hit height >=40, no Settings collision, More entry and active-view retention."
    rows = []
    for size in ((1366, 768), (800, 480)):
        h = T.Harness(0, size)
        try:
            w = h.w
            w._set_page(UI.PAGE_HEAT); h.pump(0.1)
            for lang in ("zh-CN", "en-US"):
                assert w.set_language(lang, persist=False); h.pump(0.1)
                for th in THEMES:
                    w._apply_theme(th, persist=False); w._set_page(UI.PAGE_HEAT); h.pump(0.08)
                    w._arrange_rail(); h.pump(0.06)
                    snap = _rail_snapshot(w, UI.PAGE_TITLES)
                    rail = snap["rail"]
                    assert 44 <= rail["w"] <= 48, (size, lang, th, rail)
                    visible_entries = [e for e in snap["buttons"] if e["visible"]]
                    assert visible_entries, (size, lang, th)
                    for e in visible_entries:
                        assert e["rect"]["w"] == 44 and e["rect"]["h"] >= 40, (size, lang, th, e)
                        assert e["icon_box"]["w"] == 23 and e["icon_box"]["h"] == 23, (size, lang, th, e)
                        assert e["rect"]["x"] >= 0 and e["rect"]["x"] + e["rect"]["w"] <= rail["w"] + rail["x"], (size, lang, th, e)
                    assert w.rail_extensions.iconSize() == QSize(23, 23)
                    assert snap["pitch_uniform"], (size, lang, th, snap["pitches"])
                    for delta in snap["row_deltas"]:
                        assert delta == 44, (size, lang, th, snap["row_deltas"])
                    visible_priority = [p for p in w._rail_priority if p in {e["page"] for e in visible_entries}]
                    by_y = [e["page"] for e in sorted(visible_entries, key=lambda x: x["center_y"])]
                    assert by_y == visible_priority, (size, lang, th, by_y, visible_priority)
                    assert visible_priority[:3] == [1, 2, 4], (size, lang, th, visible_priority)
                    assert snap["settings"]["h"] >= 40 and snap["settings"]["w"] == 44, (size, lang, th, snap["settings"])
                    for e in visible_entries:
                        assert e["rect"]["bottom"] < snap["settings"]["y"], (size, lang, th, e["page"], e["rect"], snap["settings"])
                    if snap["more"]["visible"]:
                        assert snap["more"]["h"] >= 40 and snap["more"]["bottom"] < snap["settings"]["y"], (snap["more"], snap["settings"])
                    assert snap["more"]["visible"] == bool(snap["hidden"]), (size, lang, th, snap["hidden"], snap["more"])
                    assert snap["more_menu_actions"] == len(snap["hidden"]), (size, lang, th, snap["more_menu_actions"], snap["hidden"])
                    if w.page in range(10):
                        assert w.page not in snap["hidden"], (size, lang, th, w.page, snap["hidden"])
                    if size == (800, 480):
                        assert snap["hidden"], (size, lang, th)
                    else:
                        assert not snap["hidden"], (size, lang, th, snap["hidden"])
                    rows.append({"size": list(size), "lang": lang, "theme": th, **snap})
            if size == (800, 480):
                hidden = list(w._rail_hidden)
                assert hidden
                target = hidden[0]
                w._set_page(target); h.pump(0.1)
                assert w.page == target and target not in w._rail_hidden, (target, w._rail_hidden)
                assert w._rail_page_buttons[target].isVisible()
        finally:
            h.close()
    return {"combinations": len(rows), "rows": rows}

def _tab_center_pixel(strip, vr):
    "ZH: 从真实页签抓图读取活动页签顶部中心像素，用于确认普通主题没有通栏强调色顶线。 EN: Read the active tab top-center pixel from a real strip grab to confirm normal themes have no full-width accent top line."
    pm = strip.grab(); img = pm.toImage()
    if img.isNull():
        raise AssertionError("strip grab failed")
    sx = img.width() / max(1, strip.width()); sy = img.height() / max(1, strip.height())
    return img.pixelColor(int((vr.center().x()) * sx), int(2 * sy)).name().lower()

def test_rounded_workbench_regions_and_tab_contours():
    "ZH: 两种侧栏状态的圆角外形：4px 外缝/共享直边、中央卡片、鼠标恢复入口、首/中/单页签路径、无普通主题顶线、高对比和欢迎页真实左右两组内容。 EN: Rounded workbench in both sidebar states: 4px outer gaps/shared straight edge, central card, mouse restore entry, first/middle/single tab paths, no normal-theme top accent, high contrast and real two-group welcome content."
    h = T.Harness(1, (1366, 768))
    try:
        w, b = h.w, h.boards[0]
        w.set_language("zh-CN", persist=False); w._apply_theme("lavender", persist=False); h.pump(0.15)
        w._select_board(b.key); w._set_page(UI.PAGE_HEAT); h.pump(0.1)
        for i in (UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_HEALTH):
            w._set_page(i)
        w.workspace.request_close("welcome"); w._set_page(UI.PAGE_HEAT); h.pump(0.15)
        w._side_override = True; w._log_override = True; w._arrange(); h.pump(0.15)
        rail = _rect(w.rail, w); side = _rect(w.side, w); card = _rect(w.workspace_card, w)
        top = _rect(w.top, w); sb = _rect(w.statusbar, w)
        assert side["x"] == rail["right"] + 1, (rail, side)
        assert card["x"] - (side["right"] + 1) == 4, (side, card)
        assert card["y"] - (top["bottom"] + 1) == 4, (top, card)
        assert sb["y"] - (card["bottom"] + 1) == 4, (card, sb)
        assert rail["x"] == 4 and card["right"] + 1 + 4 == w.width(), (rail, card, w.width())
        assert w.rail.property("merged") is True and w.side.property("merged") is True
        assert w.stack.widget(UI.PAGE_HEAT).property("workspacePage") is True
        qss = w.styleSheet()
        assert "border-radius:8px" in qss and '[merged="true"]' in qss
        assert "QPushButton#railButton" in qss and "min-height:0" not in qss.split("QPushButton#railButton", 1)[1].split("}", 1)[0]
        # ZH: 首项、中间、单页签路径与抓图。 EN: First, middle and single-tab paths plus rendered pixels.
        strip = w.workspace.strip; model = w.workspace.model; pal = w.workspace.palette
        first_rect = strip.visual_rect(model.index_of("heatmap")); first_path = strip._tab_shape(first_rect)
        assert isinstance(first_path, QPainterPath) and first_path.boundingRect().left() >= first_rect.left() - 0.1, first_path.boundingRect()
        pix = _tab_center_pixel(strip, first_rect)
        assert pix == pal["editorBg"].lower(), (pix, pal["editorBg"])
        w.workspace.model.activate("records"); w.workspace.refresh(); h.pump(0.1)
        mid_i = model.index_of("records"); mid_rect = strip.visual_rect(mid_i); mid_path = strip._tab_shape(mid_rect)
        _low = mid_rect.y() + mid_rect.height() - 0.05
        assert mid_path.contains(QPointF(mid_rect.left() - 2.0, _low)), (mid_rect, mid_path.boundingRect())
        assert mid_path.contains(QPointF(mid_rect.right() + 2.0, _low)), (mid_rect, mid_path.boundingRect())
        assert strip.height() in (32, 33, 34, 35, 36) and strip.height() == strip.bar_height()
        assert strip._hover_shape(mid_rect) is not None
        # ZH: 高对比主题保留边界配色与显式页签轮廓。 EN: High contrast keeps boundary colours and explicit tab outline.
        w._apply_theme("contrast", persist=False); h.pump(0.12)
        assert w.workspace.high_contrast is True and w.workspace.palette["border"] == w.colors["border"]
        assert strip.grab().width() > 0
        w._apply_theme("lavender", persist=False); h.pump(0.12)
        # ZH: 侧栏收起：独立圆角活动栏、中央卡片左移 4px 窄缝、出现可点击鼠标恢复入口。 EN: Sidebar collapsed: standalone rounded rail, central card shifts left with a 4px gap, clickable mouse restore entry appears.
        w._side_override = False; w._arrange(); h.pump(0.15)
        assert not w.side.isVisible() and w.rail.isVisible()
        assert w.rail.property("merged") is False and w.side.property("merged") is False
        card2 = _rect(w.workspace_card, w); rail2 = _rect(w.rail, w)
        assert card2["x"] - (rail2["right"] + 1) == 4, (rail2, card2)
        assert card2["x"] < card["x"], (card, card2)
        assert w.side_restore_btn.isVisible() and w.side_restore_btn.toolTip()
        QTest.mouseClick(w.side_restore_btn, Qt.LeftButton); h.pump(0.15)
        assert w.side.isVisible() and w.side.property("merged") is True
        assert w.workspace_card.mapTo(w, QPoint(0, 0)).x() == card["x"]
        # ZH: 欢迎页真实两组内容与动作；单页签渲染安全。 EN: Welcome two real content groups/actions and safe single-tab rendering.
        w._set_page(UI.PAGE_WELCOME); h.pump(0.12)
        texts = [btn.text() for btn in w.welcome_buttons]
        assert all(t.strip() for t in texts) and len(texts) == 5, texts
        joined = " | ".join([w.welcome_start_label.text(), w.welcome_recent_label.text()] + texts)
        for word in ("开始", "打开记录", "连接设备", "添加模拟设备", "最近记录"):
            assert word in joined, (word, joined)
        assert w.welcome_wordmark.isVisible() and w.welcome_title.text() == "ArrayReader"
        assert w.welcome_recent.count() >= 1
        for vid in list(w.workspace.model.open_ids):
            if vid != "welcome":
                w.workspace.request_close(vid)
        h.pump(0.12)
        assert w.workspace.model.open_ids == ["welcome"]
        strip_single = w.workspace.strip; single_path = strip_single._tab_shape(strip_single.visual_rect(0))
        assert isinstance(single_path, QPainterPath) and not strip_single.grab().isNull()
        return {"gaps": {"top": card["y"] - (top["bottom"] + 1), "left": card["x"] - (side["right"] + 1), "bottom": sb["y"] - (card["bottom"] + 1)},
                "merged_expanded": True, "merged_collapsed": False, "restore_clicked": True, "tab_height": strip.height(),
                "welcome_actions": texts, "welcome_recent_count": w.welcome_recent.count()}
    finally:
        h.close()

def _port_counts(h):
    "ZH: 记录端口命令计数。 EN: Snapshot per-port command counters."
    return {pid: dict(p.cmd_counts) for pid, p in h.e.ports.items()}

def test_stop_all_double_single_partial_replay_and_small():
    "ZH: 停止全部独立于停止当前板：双板、单板、小屏、关闭最后页、部分失败、未确认与回放无命令；列出目标/数量且不调用独立录制停止。 EN: Stop All separated from Stop Current: two boards, single board, small screen, closed last tab, partial failure, unconfirmed and replay-no-command; lists targets/count and never calls independent stop-recording."
    details = {}
    h = T.Harness(2, (1366, 768))
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w._select_board(b1.key); w._set_page(UI.PAGE_HEAT); T.start_capture(h, b1); T.start_capture(h, b2)
        w.refresh(); h.pump(0.1)
        assert [kind for kind, _b in w._stop_all_targets()] == ["stop", "stop"]
        assert not w.stop_all_btn.isVisible() and not w.main_btn.isVisible(), "simulated capture protection belongs to the timeline, not the top bar"
        assert w._wb_stop_all_guard()[0]
        menu = w._build_stop_all_menu(real_only=False)
        labels = [a.text() for a in menu.actions() if not a.isSeparator()]
        enabled = [a for a in menu.actions() if not a.isSeparator() and a.isEnabled()]
        assert len(enabled) == 1 and "2" in enabled[0].text(), labels
        assert "2" in labels[0] and any(w.engine.board_display(b1) in x for x in labels) and any(w.engine.board_display(b2) in x for x in labels), labels
        stop_rec_calls = []
        orig_stop_recording = h.e.stop_recording
        h.e.stop_recording = lambda *a, **k: (stop_rec_calls.append(a), orig_stop_recording(*a, **k))[1]
        enabled[0].trigger(); h.pump(0.1)
        assert [r["outcome"] for r in w._last_stop_all_result] == ["requested", "requested"], w._last_stop_all_result
        assert not stop_rec_calls, "Stop All must not call stop_recording"
        assert h.wait(lambda: all(x.state not in ("capturing", "waiting_first", "starting", "stopping") for x in (b1, b2)), 5.0), [(b1.state, b2.state)]
        details["double_board"] = {"labels": labels, "results": w._last_stop_all_result}
        # ZH: 单板 + 空闲板 + 小屏；空闲板不产生停止命令。 EN: Single active board + idle board + small window; idle ports see no STOP.
        T.start_capture(h, b1); h.pump(0.1); w.resize(800, 480); w._arrange(); h.pump(0.15)
        assert not w.stop_all_btn.isVisible()
        assert w._wb_stop_all_guard()[0] and len(w._stop_all_snapshot()["actionable"]) == 1
        menu_small = w._build_stop_all_menu(real_only=False)
        acts_small = [a for a in menu_small.actions() if a.isEnabled() and not a.isSeparator()]
        assert len(acts_small) == 1 and "1" in acts_small[0].text() and w._wb_stop_all_guard()[0], [a.text() for a in menu_small.actions()]
        idle_before = {pid: dict(h.e.ports[pid].cmd_counts) for pid in b2.ports.values()}
        res = w._stop_all_captures(); h.pump(0.1)
        assert len(res) == 1 and res[0]["key"] == b1.key and res[0]["outcome"] == "requested", res
        idle_after = {pid: dict(h.e.ports[pid].cmd_counts) for pid in b2.ports.values()}
        assert idle_before == idle_after, (idle_before, idle_after)
        details["single_small_idle_untouched"] = res
        w.resize(1366, 768); h.pump(0.15)
        assert h.wait(lambda: b1.state not in ("capturing", "stopping", "starting"), 4.0), b1.state
        # ZH: 关闭最后页后保留顶栏入口并用停止全部停止双板。 EN: After closing the last tab, top-bar entry remains and Stop All stops both boards.
        T.start_capture(h, b1); T.start_capture(h, b2); h.pump(0.1)
        while w.workspace.model.open_ids:
            vid = w.workspace.model.active or w.workspace.model.open_ids[-1]
            assert w.workspace.request_close(vid); h.pump(0.05)
        assert w.page == -1 and w._wb_stop_all_guard()[0]
        menu_closed = w._build_stop_all_menu(real_only=False)
        acts_closed = [a for a in menu_closed.actions() if a.isEnabled() and not a.isSeparator()]
        assert len(acts_closed) == 1 and "2" in acts_closed[0].text(), [a.text() for a in menu_closed.actions()]
        acts_closed[0].trigger(); h.pump(0.12)
        res_empty = w._last_stop_all_result
        assert [r["outcome"] for r in res_empty] == ["requested", "requested"], res_empty
        assert h.wait(lambda: all(x.state not in ("capturing", "stopping", "starting") for x in (b1, b2)), 5.0)
        details["last_tab_closed_stop_all"] = res_empty
        # ZH: 部分失败与未确认：失败被报告，未确认只报告不发命令。 EN: Partial failure and unconfirmed: failure reported, unconfirmed only reported without another command.
        T.start_capture(h, b1); T.start_capture(h, b2); h.pump(0.1)
        orig_stop = h.e.stop_capture; calls = []
        def partial_stop(key, *a, **k):
            "ZH: 模拟一个板卡停止失败。 EN: Simulate one board stop failure."
            calls.append(key)
            if key == b2.key:
                return False, "simulated stop failure"
            return orig_stop(key, *a, **k)
        h.e.stop_capture = partial_stop
        partial = w._stop_all_captures(); h.pump(0.08)
        assert len(partial) == 2 and {r["outcome"] for r in partial} == {"requested", "failed"}, partial
        assert any("simulated stop failure" in r["message"] for r in partial)
        h.e.stop_capture = orig_stop
        h.pump(0.1); assert h.wait(lambda: b1.state not in ("capturing", "stopping", "starting"), 4.0)
        # ZH: 未确认状态不再重复向引擎发送 STOP。 EN: Unconfirmed state is not sent another engine STOP.
        b1.state = "stop_unconfirmed"; calls.clear()
        def counting_stop(key, *a, **k):
            "ZH: 记录是否错误地向未确认板卡重发停止。 EN: Record whether an unconfirmed board receives another stop."
            calls.append(key); return orig_stop(key, *a, **k)
        h.e.stop_capture = counting_stop
        unc = w._stop_all_captures(); h.pump(0.05)
        assert any(r["key"] == b1.key and r["outcome"] == "unconfirmed" for r in unc), unc
        assert b1.key not in calls, calls
        h.e.stop_capture = orig_stop
        details["partial_and_unconfirmed"] = {"partial": partial, "unconfirmed": unc}
        b1.state = "idle"; h.pump(0.05)
        # ZH: 回放上下文无采集目标时不向设备发命令。 EN: Replay context without active captures sends no device commands.
        w._load_demo(demo_module.load_demo(R.examples_dir() / "dialogue.bin")); h.pump(0.12)
        assert w.demo is not None
        deltas = {}
        pre = _port_counts(h)
        res_replay = w._stop_all_captures()
        post = _port_counts(h)
        for pid in set(pre) | set(post):
            if pre.get(pid) != post.get(pid):
                deltas[pid] = {"before": pre.get(pid), "after": post.get(pid)}
        assert res_replay == [] and deltas == {}, (res_replay, deltas)
        assert w.demo is not None
        details["replay_no_commands"] = {"results": res_replay, "command_deltas": deltas}
        return details
    finally:
        h.close()

def _complete_tab(w, h, shift=False):
    "ZH: 模拟一次完整快捷键（含 Ctrl 松开）。 EN: Simulate one complete shortcut including Ctrl release."
    QTest.keyClick(w, Qt.Key_Tab, Qt.ControlModifier | (Qt.ShiftModifier if shift else Qt.NoModifier)); h.pump(0.08)

def test_mru_cycle_release_focus_and_input_guard():
    "ZH: Ctrl+Tab 以按住 Ctrl 为一个循环：完整快捷键在最近两页往返，按住多次 Tab 遍历多页，松开/失焦立即结束，保留反向与输入框 Ctrl+W 保护。 EN: Ctrl+Tab cycle lives while Ctrl is held: complete shortcuts toggle the recent two, held repeated Tab traverses several pages, release/deactivation ends it immediately, reverse and text-input Ctrl+W protection stay."
    h = T.Harness(1)
    try:
        w = h.w
        for i in (UI.PAGE_HEAT, UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_HEALTH):
            w._set_page(i)
        h.pump(0.08); w.activateWindow(); QTest.qWait(80)
        _complete_tab(w, h)
        assert w.workspace.model.active == "records", w.workspace.model.active
        assert w._mru_cycle is None, "Ctrl release must end the cycle"
        _complete_tab(w, h)
        assert w.workspace.model.active == "health", ("recent-two round trip", w.workspace.model.active)
        _complete_tab(w, h)
        assert w.workspace.model.active == "records" and w._mru_cycle is None
        _complete_tab(w, h, shift=True)
        assert w.workspace.model.active == "health", ("reverse recent-two", w.workspace.model.active)
        # ZH: 按住 Ctrl 连按 Tab 遍历近期多页。 EN: Hold Ctrl and press Tab repeatedly to traverse multiple recent pages.
        w._set_page(UI.PAGE_HEALTH); h.pump(0.08)
        open_ids = list(w.workspace.model.open_ids)
        assert open_ids == ["welcome", "heatmap", "trend", "records", "health"], open_ids
        mru0 = list(w.workspace.model.mru); assert mru0[0] == "health", mru0
        QTest.keyPress(w, Qt.Key_Control); h.pump(0.02)
        seen = []
        for _ in range(3):
            QTest.keyPress(w, Qt.Key_Tab, Qt.ControlModifier); h.pump(0.08)
            seen.append(w.workspace.model.active)
            assert w._mru_cycle is not None, "held Ctrl must keep the cycle alive"
        assert seen == mru0[1:4], (seen, mru0)
        assert len(set(seen)) == 3 and w.page == VIEW_PAGE[seen[-1]]
        QTest.keyRelease(w, Qt.Key_Control); h.pump(0.06)
        assert w._mru_cycle is None, "Ctrl key release must end the held cycle"
        # ZH: 失焦/应用失活事件也结束循环。 EN: Window deactivation/application deactivate ends the cycle too.
        QTest.keyPress(w, Qt.Key_Control)
        QTest.keyPress(w, Qt.Key_Tab, Qt.ControlModifier); h.pump(0.06)
        assert w._mru_cycle is not None
        APP.sendEvent(w, QEvent(QEvent.WindowDeactivate)); h.pump(0.02)
        assert w._mru_cycle is None, "window deactivation must end the held cycle"
        QTest.keyRelease(w, Qt.Key_Control); QTest.keyRelease(w, Qt.Key_Tab, Qt.NoModifier); h.pump(0.02)
        # ZH: 反向单次快捷键和输入框 Ctrl+W 保护保持。 EN: Single reverse shortcut and text-input Ctrl+W protection remain.
        _complete_tab(w, h, shift=True)
        assert w.workspace.model.active in ("health", "heatmap", "trend", "records", "welcome")
        w._set_page(UI.PAGE_HELP); h.pump(0.1)
        w.help_search.setFocus(); w.help_search.setText("abc"); h.pump(0.05)
        count = len(w.workspace.model.open_ids)
        QTest.keyClick(w.help_search, Qt.Key_W, Qt.ControlModifier); h.pump(0.08)
        assert len(w.workspace.model.open_ids) == count and "help" in w.workspace.model.open_ids
        return {"complete_two_way": ["health", "records", "health", "records", "health"],
                "held_sequence": seen, "released_reset": True, "deactivate_reset": True, "reverse": True, "input_guard": True}
    finally:
        h.close()

def main():
    "ZH: 运行全部 UI优化02 A1 返工用例并写入结果 JSON。 EN: Run every UI02 A1 rework case and write the result JSON."
    OUT.mkdir(parents=True, exist_ok=True)
    tests = (("rail_geometry_theme_language_sizes", test_rail_geometry_theme_language_sizes),
             ("rounded_workbench_regions_and_tab_contours", test_rounded_workbench_regions_and_tab_contours),
             ("stop_all_double_single_partial_replay_and_small", test_stop_all_double_single_partial_replay_and_small),
             ("mru_cycle_release_focus_and_input_guard", test_mru_cycle_release_focus_and_input_guard))
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": UI.APP_VERSION, "results": RES}
    (OUT / "ui02_rework_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc(); raise SystemExit(1)
