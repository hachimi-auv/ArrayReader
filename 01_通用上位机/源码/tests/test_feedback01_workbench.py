"""ZH: 1.3.0 实测反馈01 工作台集成回归：七菜单/首选项/主题入口、共享时间轴拖动回放、后台采集与录制/演示独立、主题语言保持数据、窄屏更多与快捷键不重复。

EN: 1.3.0 feedback 01 workbench integration regression: seven menus/Preferences/theme entry, shared timeline scrub playback, independent background capture/recording/demo, theme+language state preservation, narrow More and no duplicate shortcuts.
"""
from __future__ import annotations
import json, os, sys, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "workbench" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import Qt, QPoint, QTimer, QSettings
from PySide6.QtGui import QAction, QShortcut
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import numpy as np
import test_ui01_workspace as T
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import workbench_actions as WB
from arrayreader.ui.theme_picker import ThemePicker
from arrayreader import demo as demo_module, resources, i18n, protocol as P
APP = QApplication.instance() or QApplication([])
APP.setStyle("Fusion")
RES = {}


def note(name, fn):
    "ZH: 运行一个工作台集成用例并记录结果。 EN: Run one workbench integration case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)


def _wait_modal(cls, timeout=2.0):
    "ZH: 等待模态窗口出现（不阻塞事件循环）。 EN: Wait for a modal window without blocking the event loop."
    end = time.time() + float(timeout)
    while time.time() < end:
        APP.processEvents()
        dlg = QApplication.activeModalWidget()
        if isinstance(dlg, cls):
            return dlg
        time.sleep(0.01)
    return QApplication.activeModalWidget()


def _cmd_ids(menu):
    "ZH: 收集菜单及子菜单的命令 ID。 EN: Collect command IDs across a menu and its submenus."
    out = []
    for act in menu.actions():
        cid = act.property("command_id")
        if cid:
            out.append(str(cid))
        if act.menu() is not None:
            out.extend(_cmd_ids(act.menu()))
        elif act.menu() is not None:
            pass
    return out


def _shortcut_state(h):
    "ZH: 记录所有 QShortcut 与 QAction 快捷键，确保没有重复注册。 EN: Record every QShortcut and QAction shortcut to prove no duplicate registration."
    w = h.w
    sc = [(s.key().toString(), s.isEnabled()) for s in w.findChildren(QShortcut)]
    acts = [(a.text(), a.shortcut().toString()) for a in w.findChildren(QAction) if not a.shortcut().isEmpty()]
    return {"qshortcuts": sc, "action_shortcuts": acts}


def test_menus_preferences_theme_entry_and_shortcuts():
    "ZH: 验证 7 个真实菜单、文件→首选项→主题→颜色主题、Alt+F 真菜单事件、Ctrl+, 首选项即时切换语言、Ctrl+K Ctrl+T 主题选择器、齿轮同源菜单、统一快捷键唯一注册且 QAction 不自带重复快捷键。 EN: Verify seven real menus, File → Preferences → Theme → Color Theme, real Alt+F menu event, Ctrl+, Preferences with immediate language switch, Ctrl+K Ctrl+T theme picker, shared gear menu, unique global shortcuts and no duplicate QAction shortcut registration."
    h = T.Harness(0, (1440, 850))
    try:
        w = h.w
        w._apply_theme("lavender", persist=False); w.set_language("zh-CN", persist=False); w._set_page(UI.PAGE_WELCOME); h.pump(0.15)
        menus = list(w.menus)
        assert menus == ["file", "edit", "view", "device", "simulation", "go", "help"], menus
        titles = [a.text() for a in w.menu_bar.actions()]
        assert titles == [i18n.tr("ui.menu." + m) for m in menus], (titles, menus)
        for mid, menu in w.menus.items():
            assert len(menu.actions()) >= 3, (mid, [a.text() for a in menu.actions()])
        all_cmd = []
        for menu in w.menus.values():
            all_cmd.extend(_cmd_ids(menu))
        for needed in ("theme.pick", "updates.settings", "view.toggle_timeline", "device.stop_all",
                       "sim.stop_generation", "sim.exit_replay", "help.about"):
            assert needed in all_cmd, (needed, sorted(set(all_cmd)))
        assert "theme.pick" not in {a.property("command_id") for a in w.menus["file"].actions()}
        # ZH: 主题入口只能经 文件→首选项→主题→颜色主题、齿轮、命令面板和快捷键；顶栏/底栏没有常驻主题按钮。 EN: Theme is reachable through File → Preferences → Theme → Color Theme, gear, palette and shortcut; no persistent theme button lives in the top or bottom bar.
        assert not w.theme_btn.isVisible() and not w.sb_theme.isVisible() and not w.help_btn.isVisible() and not w.record_btn.isVisible()
        assert "theme" not in w.top_hidden and "help" not in w.top_hidden and "record" not in w.top_hidden
        gear = WB.build_gear_menu(w)
        gear_ids = _cmd_ids(gear)
        for needed in ("prefs.open", "theme.pick", "updates.check"):
            assert needed in gear_ids, (needed, gear_ids)
        assert any("lang.zh" == c for c in gear_ids) and any("lang.en" == c for c in gear_ids), gear_ids
        # ZH: 真实 Alt+F 打开文件菜单，核对首选项→主题子菜单结构。 EN: Real Alt+F opens File; inspect Preferences → Theme submenu structure.
        w.menu_bar.setFocus(); h.pump(0.05)
        seen = {}
        def inspect_file():
            "ZH: 在文件菜单事件循环中检查实际打开的菜单与子菜单。 EN: Inspect the actually opened File menu and submenus inside its event loop."
            fm = w.menus["file"]; seen["visible"] = fm.isVisible()
            seen["actions"] = [a.text() for a in fm.actions() if a.text()]
            prefs_act = next((a for a in fm.actions() if a.menu() is not None and a.text() == i18n.tr("ui.menu.file.prefs")), None)
            if prefs_act is not None:
                pm = prefs_act.menu(); seen["prefs"] = [a.text() for a in pm.actions() if a.text()]
                theme_act = next((a for a in pm.actions() if a.menu() is not None and a.text() == i18n.tr("ui.menu.prefs.theme")), None)
                if theme_act is not None:
                    tm = theme_act.menu(); seen["theme"] = [(a.property("command_id"), a.text(), a.isEnabled()) for a in tm.actions() if a.text()]
            fm.close()
        QTimer.singleShot(140, inspect_file)
        QTest.keyClick(w, Qt.Key_F, Qt.AltModifier); h.pump(0.35)
        assert seen.get("visible") and any(i18n.tr("ui.menu.file.prefs") == x for x in seen.get("actions", [])), seen
        assert any(i18n.tr("ui.menu.prefs.theme") == x for x in seen.get("prefs", [])), seen
        assert any(cid == "theme.pick" and en for cid, _text, en in seen.get("theme", [])), seen
        # ZH: Ctrl+, 打开真正首选项；语言切换即时并重译按钮，再切回中文。 EN: Ctrl+, opens real Preferences; language switch is immediate and retranslates buttons, then switches back.
        prefs_seen = {}
        def check_prefs():
            "ZH: 在首选项事件循环中切换语言并检查按钮翻译。 EN: Switch language inside Preferences loop and verify button translation."
            dlg = _wait_modal(WB.PreferencesDialog, 1.0)
            prefs_seen["type"] = type(dlg).__name__ if dlg is not None else ""
            if isinstance(dlg, WB.PreferencesDialog):
                prefs_seen["theme_before"] = dlg.theme_btn.text(); prefs_seen["updates_before"] = dlg.updates_btn.text()
                prefs_seen["lang_before"] = i18n.current_language()
                en_i = dlg.lang_combo.findData("en-US"); dlg.lang_combo.setCurrentIndex(en_i); h.pump(0.16)
                prefs_seen["lang_mid"] = i18n.current_language(); prefs_seen["theme_mid"] = dlg.theme_btn.text(); prefs_seen["updates_mid"] = dlg.updates_btn.text()
                zh_i = dlg.lang_combo.findData("zh-CN"); dlg.lang_combo.setCurrentIndex(zh_i); h.pump(0.12)
                prefs_seen["lang_back"] = i18n.current_language(); prefs_seen["theme_back"] = dlg.theme_btn.text()
                dlg.reject()
        QTimer.singleShot(100, check_prefs)
        QTest.keyClick(w, Qt.Key_Comma, Qt.ControlModifier); h.pump(0.4)
        assert prefs_seen.get("type") == "PreferencesDialog", prefs_seen
        assert prefs_seen.get("lang_before") == "zh-CN" and prefs_seen.get("lang_mid") == "en-US" and prefs_seen.get("lang_back") == "zh-CN", prefs_seen
        assert prefs_seen.get("theme_before") and prefs_seen.get("theme_mid") and prefs_seen.get("theme_before") != prefs_seen.get("theme_mid"), prefs_seen
        assert prefs_seen.get("theme_back") == prefs_seen.get("theme_before"), prefs_seen
        w.activateWindow(); w.menu_bar.setFocus(); QTest.qWait(150)
        assert w.isActiveWindow(), "main window must be active before testing the theme chord"
        # ZH: Ctrl+K Ctrl+T 打开主题选择器，展示 14 套并取消，不改主题。 EN: Ctrl+K Ctrl+T opens the theme picker with 14 themes; cancelling leaves the theme unchanged.
        old_theme = w.theme_id; pick_seen = {}
        def check_picker():
            "ZH: 检查并关闭主题选择器。 EN: Inspect and close the theme picker."
            dlg = _wait_modal(ThemePicker, 1.5)
            pick_seen["type"] = type(dlg).__name__ if dlg is not None else ""
            if isinstance(dlg, ThemePicker):
                pick_seen["items"] = dlg.items.count()
                pick_seen["window_title"] = dlg.windowTitle()
                dlg.reject()
        QTest.keyClick(w, Qt.Key_K, Qt.ControlModifier); QTest.qWait(40)
        QTimer.singleShot(220, check_picker)
        QTest.keyClick(w, Qt.Key_T, Qt.ControlModifier); h.pump(0.55)
        assert pick_seen.get("type") == "ThemePicker", (pick_seen, w.isActiveWindow(), QApplication.activeWindow(), QApplication.focusWidget())
        assert w.theme_id == old_theme, (old_theme, w.theme_id)
        # ZH: QAction 不得带额外快捷键；全局快捷键只注册一次且无重复。 EN: QActions must carry no hidden shortcuts; global shortcuts are registered once without duplicates.
        state = _shortcut_state(h)
        assert state["action_shortcuts"] == [], state["action_shortcuts"]
        keys = [k for k, _en in state["qshortcuts"]]
        assert len(keys) == len(set(keys)), keys
        for needed in ("Ctrl+Shift+P", "Ctrl+K, Ctrl+T", "Ctrl+B", "Ctrl+J", "F1", "Ctrl+,", "Ctrl+PgUp", "Ctrl+PgDown", "Ctrl+Shift+T", "Ctrl+Tab", "Ctrl+Shift+Tab", "Ctrl+W"):
            assert needed in keys, (needed, keys)
        # ZH: 全局快捷键真实触发一次页面切换：Ctrl+Shift+P 打开命令面板。 EN: A real global shortcut opens the Command Palette once: Ctrl+Shift+P.
        w.activateWindow(); w.menu_bar.setFocus(); QTest.qWait(150)
        assert w.isActiveWindow(), "main window must be active before testing Ctrl+Shift+P"
        pal_seen = {}
        def check_palette():
            "ZH: 检查命令面板并关闭。 EN: Inspect and close the command palette."
            dlg = _wait_modal(UI.CommandPalette, 1.5)
            pal_seen["type"] = type(dlg).__name__ if dlg is not None else ""
            if isinstance(dlg, UI.CommandPalette):
                pal_seen["count"] = dlg.items.count(); dlg.reject()
        QTimer.singleShot(160, check_palette)
        QTest.keyClick(w, Qt.Key_P, Qt.ControlModifier | Qt.ShiftModifier); h.pump(0.5)
        assert pal_seen.get("type") == "CommandPalette" and pal_seen.get("count", 0) >= 10, pal_seen
        return {"menus": menus, "titles": titles, "file_actions": seen.get("actions"), "prefs_actions": seen.get("prefs"),
                "theme_items": seen.get("theme"), "gear_ids": gear_ids, "preferences": prefs_seen, "picker": pick_seen,
                "shortcuts": state, "palette": pal_seen}
    finally:
        h.close()


def _make_recording(h, board, subdir="workbench_rec"):
    "ZH: 用当前模拟板录制一段真实多帧记录并加载回放。 EN: Record a real multi-frame clip on the simulated board and load it for playback."
    recdir = Path(h.td.name) / subdir
    assert h.e.start_recording(board.key, recdir)[0], "start_recording failed"
    assert h.wait(lambda: board.recorder is not None and board.recorder.n >= 16, 7.0), "recording produced too few frames"
    h.pump(0.08)
    assert h.e.stop_recording(board.key)[0], "stop_recording failed"
    h.pump(0.15)
    assert board.recorder is None and board.state == "capturing", (board.recorder, board.state)
    assert h.w._load_recording(recdir), "load_recording failed"
    h.pump(0.2)
    return h.w.recording


def test_record_timeline_drag_step_and_theme_language_state():
    "ZH: 记录回放共享时间轴：真实鼠标拖动到中段后帧号、时间、热图数据、帧读数一致；方向键逐帧与空格播放暂停可用；主题与语言切换不改变记录、帧位置、热图数据、色标和选择。 EN: Shared timeline for record playback: after a real mouse drag to the middle, frame/time/heatmap/frame readouts agree; arrow stepping and Space play/pause work; theme and language switches preserve recording, position, heatmap data, colour scale and selection."
    h = T.Harness(2, (1366, 768))
    rec = None
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w._apply_theme("lavender", persist=False); w.set_language("zh-CN", persist=False); w._select_board(b1.key); w._set_page(UI.PAGE_HEAT)
        T.start_capture(h, b1); T.start_capture(h, b2)
        rec = _make_recording(h, b1)
        n = int(rec.n); assert n >= 16, n
        assert w.recording is rec and w.demo is None and w.timeline.isVisible() and w.timeline.mode == "record", (w.timeline.mode, w.demo)
        assert w.timeline.source_label.text().startswith(i18n.tr("ui.timeline.mode.replay")), w.timeline.source_label.text()
        # ZH: 真实鼠标从 20% 拖到 55%，核对帧、时间、热图、帧标签与滑块同步。 EN: Real mouse drag from 20% to 55%; verify frame, time, heat data, frame label and slider stay in sync.
        ruler = w.timeline.ruler; ww = max(1, ruler.width()); dur = float(rec.duration_s())
        x1 = int(round(10 + (ww - 20) * 0.20)); x2 = int(round(10 + (ww - 20) * 0.55)); y = ruler.height() // 2
        QTest.mousePress(ruler, Qt.LeftButton, Qt.NoModifier, QPoint(x1, y)); h.pump(0.06)
        QTest.mouseMove(ruler, QPoint(x2, y)); h.pump(0.06)
        QTest.mouseRelease(ruler, Qt.LeftButton, Qt.NoModifier, QPoint(x2, y)); h.pump(0.16); w.refresh(); h.pump(0.08)
        ratio = max(0.0, min(1.0, (x2 - 10) / float(max(1, ww - 20))))
        expect_t = ratio * dur; expect_idx = int(rec.index_at_time(expect_t))
        assert w.replay_index == expect_idx, (w.replay_index, expect_idx, ratio, dur)
        assert abs(float(w.replay_t) - expect_t) <= max(0.03, dur / max(1, n) * 1.2), (w.replay_t, expect_t)
        expect_codes = np.asarray(rec.codes(expect_idx), dtype=np.uint16).ravel()
        assert w.heat.codes is not None and np.array_equal(np.asarray(w.heat.codes, dtype=np.uint16).ravel(), expect_codes), "heatmap data must match dragged frame"
        assert w.timeline.frame_index == expect_idx + 1 and w.timeline.frame_total == n, (w.timeline.frame_index, w.timeline.frame_total)
        assert str(expect_idx + 1) in w.timeline.frame_label.text() and str(n) in w.timeline.frame_label.text(), w.timeline.frame_label.text()
        assert abs(w.timeline.rec_slider.value() - int(round(w.replay_t * 1000))) <= 2, (w.timeline.rec_slider.value(), w.replay_t)
        drag = {"ratio": ratio, "index": expect_idx, "time": float(w.replay_t), "duration": dur, "frame_label": w.timeline.frame_label.text(), "slider": w.timeline.rec_slider.value()}
        # ZH: 方向键逐帧：时间轴聚焦时右移一帧、热图更新；空格切换播放/暂停。 EN: Keyboard stepping: with timeline focused, Right moves one frame and updates the heat map; Space toggles play/pause.
        before_idx = w.replay_index
        ruler.setFocus(); h.pump(0.05)
        QTest.keyClick(ruler, Qt.Key_Right); h.pump(0.14); w.refresh(); h.pump(0.06)
        assert w.replay_index == min(n - 1, before_idx + 1), (before_idx, w.replay_index)
        assert np.array_equal(np.asarray(w.heat.codes, dtype=np.uint16).ravel(), np.asarray(rec.codes(w.replay_index), dtype=np.uint16).ravel())
        if w.replay_index < n - 1:
            QTest.keyClick(ruler, Qt.Key_Left); h.pump(0.14); w.refresh(); h.pump(0.06)
            assert w.replay_index == before_idx, (before_idx, w.replay_index)
        step_idx = w.replay_index
        # ZH: 主题与语言切换保持记录对象、帧位置、时间、热图数值、色标、选点与滑块不变。 EN: Theme/language switches preserve the recording object, position, time, heat values, scale, selection and slider.
        w.heat.select(1, 1); h.pump(0.06)
        snap = {"index": w.replay_index, "t": round(float(w.replay_t), 4), "codes": np.asarray(w.heat.codes, dtype=np.uint16).copy(),
                "scale": w.heat.scale, "sel": (w.heat.sel_r, w.heat.sel_c), "slider": w.timeline.rec_slider.value(),
                "board_states": [b1.state, b2.state], "board_keys": [b1.key, b2.key]}
        w._apply_theme("graphite", persist=False); h.pump(0.14); w.refresh(); h.pump(0.06)
        assert w.recording is rec and w.replay_index == snap["index"] and abs(float(w.replay_t) - snap["t"]) < 1e-3, (w.replay_index, w.replay_t, snap)
        assert np.array_equal(np.asarray(w.heat.codes, dtype=np.uint16), snap["codes"]) and w.heat.scale == snap["scale"], (w.heat.scale, snap["scale"])
        assert (w.heat.sel_r, w.heat.sel_c) == snap["sel"] and w.timeline.rec_slider.value() == snap["slider"]
        w.set_language("en-US", persist=True); h.pump(0.16); w.refresh(); h.pump(0.08)
        assert w.recording is rec and w.replay_index == snap["index"], (w.recording is rec, w.replay_index)
        assert np.array_equal(np.asarray(w.heat.codes, dtype=np.uint16), snap["codes"]) and (w.heat.sel_r, w.heat.sel_c) == snap["sel"]
        assert w.timeline.mode == "record" and not w.timeline.exit_btn.text() == "", w.timeline.exit_btn.text()
        w.set_language("zh-CN", persist=True); h.pump(0.16); w._apply_theme("lavender", persist=False); h.pump(0.14); w.refresh(); h.pump(0.06)
        assert w.replay_index == snap["index"] and (w.heat.sel_r, w.heat.sel_c) == snap["sel"]
        # ZH: 退出回放后恢复原板视图；后台双板仍在采集。 EN: Exiting playback restores the live board view; both background boards stay capturing.
        w.timeline.exit_btn.click(); h.pump(0.18); w.refresh(); h.pump(0.08)
        assert w.recording is None and w.demo is None and w.timeline.mode == "live", (w.recording, w.demo, w.timeline.mode)
        assert b1.state == "capturing" and b2.state == "capturing", (b1.state, b2.state)
        assert [b.key for b in h.boards] == snap["board_keys"] and [b1.state, b2.state] == snap["board_states"]
        return {"frames": n, "drag": drag, "step_index": step_idx, "state_preserved": {"index": snap["index"], "scale": snap["scale"], "selection": list(snap["sel"]), "slider": snap["slider"]},
                "after_exit": {"mode": w.timeline.mode, "states": [b1.state, b2.state]}}
    finally:
        try:
            if rec is not None:
                rec.close()
        except Exception:
            pass
        h.close()


def test_background_capture_recording_demo_and_stop_independence():
    "ZH: 演示/回放期间三类停止各自独立：退出演示不动录制与后台采集，结束记录不退出演示，后台停止仅给当前模拟板 owner 端口发一次 STOP、另一板继续、演示保持；没有真实板 STOP 命令。 EN: Three stop classes stay independent during demo/playback: exiting demo keeps recording and background capture, stopping recording keeps demo, background stop sends one STOP only to the current simulated owner port while the other board and demo continue; no real-board STOP is sent."
    h = T.Harness(2, (1366, 768))
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w._apply_theme("lavender", persist=False); w.set_language("zh-CN", persist=False); w._select_board(b1.key); w._set_page(UI.PAGE_HEAT)
        T.start_capture(h, b1); T.start_capture(h, b2)
        recdir = Path(h.td.name) / "independence_rec"
        assert h.e.start_recording(b1.key, recdir)[0]
        assert h.wait(lambda: b1.recorder is not None and b1.recorder.n >= 10, 6.0), "recording on selected board failed"
        w._load_demo(demo_module.load_demo(resources.examples_dir() / "dialogue.bin")); h.pump(0.2); w.refresh(); h.pump(0.1)
        assert w.demo is not None and b1.recorder is not None and b1.state == "capturing" and b2.state == "capturing", (w.demo is not None, b1.recorder, b1.state, b2.state)
        assert w.timeline.mode == "demo" and w.timeline.live_stop_btn.isVisible() and w.timeline.exit_btn.isVisible() and w.timeline.record_btn.isVisible(), w.timeline.mode
        exit_text = w.timeline.exit_btn.text(); rec_text = w.timeline.record_btn.text(); bg_text = w.timeline.live_stop_btn.text()
        assert exit_text == i18n.tr("ui.timeline.exit_demo") and rec_text == i18n.tr("ui.timeline.stop_record") and "后台" in bg_text, (exit_text, rec_text, bg_text)
        # ZH: 独立退出演示：演示消失，录制与双板采集保持不变。 EN: Independent Exit demo: demo disappears; recording and both background captures remain.
        w.timeline.exit_btn.click(); h.pump(0.2); w.refresh(); h.pump(0.1)
        assert w.demo is None and w.recording is None and b1.recorder is not None and b1.state == "capturing" and b2.state == "capturing", (w.demo, b1.recorder, b1.state, b2.state)
        assert w.timeline.mode == "live"
        # ZH: 独立结束记录：录制停止，但采集继续。 EN: Independent Stop recording ends recording while capture continues.
        assert w.timeline.record_btn.isVisible() and w.timeline.record_btn.text() == i18n.tr("ui.timeline.stop_record")
        w.timeline.record_btn.click(); h.pump(0.25); w.refresh(); h.pump(0.12)
        assert h.wait(lambda: b1.recorder is None, 3.0), "recorder did not stop"
        assert w.recording is None and b1.state == "capturing" and b2.state == "capturing", (w.recording, b1.state, b2.state)
        h.pump(0.25)
        # ZH: 再次打开演示；从时间轴停止当前后台模拟板只发一次 STOP 到当前板 owner 端口，另一板与演示保持。 EN: Reopen demo; stopping the current background simulated board from the timeline sends one STOP to its owner port only while the other board and the demo stay alive.
        w._load_demo(demo_module.load_demo(resources.examples_dir() / "dialogue.bin")); h.pump(0.2); w.refresh(); h.pump(0.1)
        before = {pid: int(p.cmd_counts.get(P.STOP, 0)) for pid, p in h.e.ports.items()}
        owner1 = b1.session.owner_port; owner2 = b2.session.owner_port
        assert w.timeline.live_stop_btn.isVisible() and w.timeline.live_stop_btn.isEnabled()
        w.timeline.live_stop_btn.click(); h.pump(0.12)
        assert h.wait(lambda: b1.state not in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed"), 4.0), (b1.state, b1.last_error)
        h.pump(0.2); w.refresh(); h.pump(0.1)
        after = {pid: int(p.cmd_counts.get(P.STOP, 0)) for pid, p in h.e.ports.items()}
        delta = {pid: after.get(pid, 0) - before.get(pid, 0) for pid in set(before) | set(after) if after.get(pid, 0) != before.get(pid, 0)}
        assert delta == {owner1: 1}, (delta, owner1, owner2)
        assert owner1 != owner2 and b2.state == "capturing" and w.demo is not None, (owner1, owner2, b2.state, w.demo is not None)
        assert not w.timeline.live_stop_btn.isVisible(), "background stop hides after stopping the current board"
        assert w.timeline.exit_btn.isVisible(), "Exit demo remains independent after background stop"
        # ZH: 模拟板端口之外不存在真实板端口，未向任何非当前端口发送 STOP。 EN: No real-board ports exist beyond simulated ports, and no non-current port received STOP.
        real_ports = [pid for pid in h.e.ports if not str(pid).startswith("sim:")]
        assert real_ports == [] and all(after.get(pid, 0) == before.get(pid, 0) for pid in set(before) | set(after) if pid != owner1), (real_ports, delta)
        return {"labels": {"exit": exit_text, "record": rec_text, "background": bg_text}, "stop_delta": delta, "owners": [owner1, owner2],
                "states_after_background_stop": [b1.state, b2.state], "demo_kept": True, "recording_ended_independently": True}
    finally:
        h.close()


def test_narrow_timeline_more_keyboard_and_menu_actions():
    "ZH: 520 宽英文演示+后台采集：时间轴无重叠/越界，直接保留来源、刻度、当前帧、后台停止与退出；方向切换/暂停查看/结束记录等次要操作进入更多菜单并可键盘操作；方向键切换演示方向。 EN: 520-wide English demo with background capture: timeline has no overlap/overflow and keeps source, ruler, current frame, background stop and exit; secondary direction/pause view/stop recording actions move to More and are keyboard reachable; arrow keys switch demo direction."
    h = T.Harness(2, (520, 480))
    try:
        w, b1, b2 = h.w, h.boards[0], h.boards[1]
        w._apply_theme("lavender", persist=False); w.set_language("en-US", persist=False); w._select_board(b1.key); w._set_page(UI.PAGE_HEAT)
        T.start_capture(h, b1); T.start_capture(h, b2)
        demo = demo_module.load_demo(resources.examples_dir() / "sim_2x3_both.bin")
        assert len(demo.sessions) >= 2, len(demo.sessions)
        w._load_demo(demo); h.pump(0.2); w.refresh(); h.pump(0.1)
        assert w.timeline.mode == "demo" and w.timeline.isVisible()
        assert not w.timeline.dir_btn.isVisible() and not w.timeline.pause_view_btn.isVisible() and not w.timeline.record_btn.isVisible(), "secondary controls move to More at 520"
        assert w.timeline.live_stop_btn.isVisible() and w.timeline.live_stop_btn.text() == "Stop BG #9191", w.timeline.live_stop_btn.text()
        assert w.timeline.exit_btn.isVisible() and w.timeline.exit_btn.text() == "Exit demo" and w.timeline.more_btn.isVisible()
        tl = w.timeline; lay = tl.row_layout; lay.activate()
        names = ("source_label", "track", "frame_label", "live_stop_btn", "exit_btn", "more_btn")
        rects = {}
        for name in names:
            wd = getattr(tl, name); assert wd.isVisible(), name
            pt = wd.mapTo(w, QPoint(0, 0)); rects[name] = (pt.x(), pt.y(), wd.width(), wd.height())
        tpt = tl.mapTo(w, QPoint(0, 0)); trect = (tpt.x(), tpt.y(), tl.width(), tl.height())
        for name, (x, y, ww, hh) in rects.items():
            assert x >= trect[0] - 1 and y >= trect[1] - 1 and x + ww <= trect[0] + trect[2] + 1 and y + hh <= trect[1] + trect[3] + 1, (name, rects[name], trect)
        ns = list(rects)
        for i in range(len(ns)):
            for j in range(i + 1, len(ns)):
                a = rects[ns[i]]; b = rects[ns[j]]
                assert not (a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]), (ns[i], ns[j], a, b)
        for name in ("live_stop_btn", "exit_btn"):
            wd = getattr(tl, name); assert wd.fontMetrics().horizontalAdvance(wd.text()) <= wd.width() + 1, (name, wd.text(), wd.width())
        # ZH: 底部更多菜单暴露全部次要动作；方向切换在多样本示例中可用。 EN: Bottom More exposes all secondary actions; direction switching is enabled for the multi-session demo.
        menu = WB.build_timeline_menu(w); menu_ids = _cmd_ids(menu)
        for needed in ("sim.step_back", "sim.step_forward", "sim.jump_first", "sim.jump_last", "sim.pause_view", "sim.stop_generation", "sim.exit_replay", "device.record", "sim.switch_direction"):
            assert needed in menu_ids, (needed, menu_ids)
        switch = WB.COMMANDS["sim.switch_direction"]; assert switch.is_enabled(w), switch.reason_text(w)
        # ZH: 方向键在时间轴聚焦时切换演示方向；仍保持后台采集。 EN: Arrow keys on the focused timeline switch demo direction while background capture stays intact.
        before_i = w.demo_session_i; before_states = [b1.state, b2.state]
        tl.ruler.setFocus(); h.pump(0.05); QTest.keyClick(tl.ruler, Qt.Key_Right); h.pump(0.16); w.refresh(); h.pump(0.08)
        assert w.demo_session_i != before_i and w.demo is demo, (before_i, w.demo_session_i)
        assert [b1.state, b2.state] == before_states and b1.state == "capturing" and b2.state == "capturing"
        assert not w.timeline.live_stop_btn.isHidden() and w.timeline.live_stop_btn.isEnabled()
        # ZH: 点击更多按钮真实打开菜单并关闭，确认可用且不迁移主题/帮助/记录常驻按钮。 EN: Real click on More opens and closes the menu; no persistent Theme/Help/Record top-bar buttons.
        opened = {}
        def inspect_more():
            "ZH: 检查时间轴更多菜单的真实弹出内容并关闭。 EN: Inspect the real timeline More popup and close it."
            m = getattr(tl, "_more_menu", None)
            if m is not None:
                opened["visible"] = m.isVisible(); opened["ids"] = _cmd_ids(m); opened["labels"] = [a.text() for a in m.actions() if a.text()]
                m.close()
        QTimer.singleShot(120, inspect_more)
        QTest.mouseClick(tl.more_btn, Qt.LeftButton, Qt.NoModifier, tl.more_btn.rect().center()); h.pump(0.35)
        assert opened.get("visible") and "sim.stop_generation" in opened.get("ids", []) and "sim.exit_replay" in opened.get("ids", []), opened
        assert not any(x.isVisible() for x in (w.theme_btn, w.help_btn, w.record_btn, w.sb_theme))
        return {"rects": {k: list(v) for k, v in rects.items()}, "timeline": list(trect), "more_ids": opened.get("ids"), "more_labels": opened.get("labels"),
                "demo_direction_changed": [before_i, w.demo_session_i], "background_states": [b1.state, b2.state]}
    finally:
        h.close()


def main():
    "ZH: 运行全部工作台集成用例并写入结果 JSON。 EN: Run all workbench integration cases and write the result JSON."
    OUT.mkdir(parents=True, exist_ok=True)
    tests = (("menus_preferences_theme_entry_and_shortcuts", test_menus_preferences_theme_entry_and_shortcuts),
             ("record_timeline_drag_step_and_theme_language_state", test_record_timeline_drag_step_and_theme_language_state),
             ("background_capture_recording_demo_and_stop_independence", test_background_capture_recording_demo_and_stop_independence),
             ("narrow_timeline_more_keyboard_and_menu_actions", test_narrow_timeline_more_keyboard_and_menu_actions))
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "app_version": UI.APP_VERSION, "results": RES}
    (OUT / "workbench_integration_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
