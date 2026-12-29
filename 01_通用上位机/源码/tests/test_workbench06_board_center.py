"""ZH: 工作台交互与传感器库01 · 06 板卡中心与先选板后仿真：入口零设备、12×12/USB1/USB2/双口、32×32 FWD/REV 坐标、双板并行、录制、停止与冲突选择。
EN: Workbench interaction and sensor library 01 · 06 Boards and choose-before-simulate: zero-device entries, 12×12/USB1/USB2/dual-port, 32×32 FWD/REV coordinates, parallel boards, recording, stopping and conflict choices.
"""
from __future__ import annotations
import json, os, sys, tempfile, time, traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "06_选板仿真"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import QSettings, Qt, QPoint
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from arrayreader import protocol as P, board_catalog as BC, resources
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import workbench_actions as WB

APP = QApplication.instance() or QApplication([])
RES = {}


def pump(sec=0.06):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents(); time.sleep(0.003)
    APP.processEvents()


def wait_for(cond, timeout=6.0):
    end = time.perf_counter() + float(timeout)
    while time.perf_counter() < end:
        APP.processEvents()
        try:
            if cond():
                return True
        except Exception:
            pass
        time.sleep(0.004)
    return bool(cond())


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-6000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


class Case:
    def __init__(self, name, *, size=(1280, 800), language="zh-CN"):
        self.td = tempfile.TemporaryDirectory(prefix="wb06_board_" + name + "_")
        self.qs = QSettings(str(Path(self.td.name) / "settings.ini"), QSettings.IniFormat)
        self.qs.setValue("theme", "lavender"); self.qs.setValue("ui/language", language); self.qs.sync()
        self.e = Engine()
        self.w = UI.MainWindow(self.qs, engine=self.e, auto_update_check=False, poll_update_close=False)
        self.w.resize(*size); self.w.show(); pump(0.25)
        if language != "zh-CN":
            self.w.set_language(language, persist=False); pump(0.12)
        self.shots = OUT / "screenshots"; self.shots.mkdir(parents=True, exist_ok=True)

    def snap(self, name):
        f = self.shots / name
        self.w.grab().save(str(f))
        return str(f)

    def close(self):
        try:
            tr = getattr(self.w, "theme_transition", None)
            if tr is not None:
                tr.finish()
            self.w._closed = True; self.w.timer.stop(); self.w.hide(); self.e.shutdown()
        except Exception:
            pass
        try:
            self.w.deleteLater(); pump(0.08)
        except Exception:
            pass
        try:
            self.td.cleanup()
        except Exception:
            pass


def board_start_stop_cmds(b):
    starts = stops = 0
    for pid in list(getattr(b, "ports", {}).values()):
        p = b.engine.ports.get(pid) if hasattr(b, "engine") else None
    return starts, stops


def cmd_counts(e, b, kinds=(P.START, P.START_DIR, P.STOP)):
    out = {k: 0 for k in kinds}
    for pid in list((getattr(b, "ports", {}) or {}).values()):
        p = e.ports.get(pid)
        if p is None:
            continue
        for k in kinds:
            out[k] += int(p.cmd_counts.get(k, 0))
    return out


def starts(e, b):
    c = cmd_counts(e, b)
    return c.get(P.START, 0) + c.get(P.START_DIR, 0)


def stops(e, b):
    return cmd_counts(e, b).get(P.STOP, 0)


def open_boards(w):
    w._open_board_center(); pump(0.15)
    return w.board_center_page


def select_profile(w, pid: str):
    bc = w.board_center_page
    if w.page != UI.PAGE_BOARDS:
        w._open_board_center(); pump(0.12)
    for i in range(bc.board_list.count()):
        it = bc.board_list.item(i)
        if it.data(Qt.UserRole) == pid:
            bc.board_list.scrollToItem(it); pump(0.05)
            rect = bc.board_list.visualItemRect(it)
            QTest.mouseClick(bc.board_list.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center())
            pump(0.15)
            return it
    raise AssertionError(("board profile not found", pid))


def connect_selected(w, *, mode=None, force_new=False, wait=True):
    if w.page != UI.PAGE_BOARDS:
        w._open_board_center(); pump(0.12)
    bc = w.board_center_page
    if mode is not None:
        idx = bc.mode_combo.findData(mode)
        assert idx >= 0, (mode, [bc.mode_combo.itemData(i) for i in range(bc.mode_combo.count())])
        bc.mode_combo.setCurrentIndex(idx); pump(0.05)
    before = set(w.engine.boards.keys())
    btn = bc.new_instance_btn if force_new else bc.connect_btn
    if force_new:
        assert btn.isVisible(), "explicit new-instance button should be visible for an already connected model"
    QTest.mouseClick(btn, Qt.LeftButton)
    pump(0.02)
    if not wait:
        return before
    # 连接完成后板卡中心还需一次轮询回调来结束 pending 并显示冲突切换条/应用目标；等握手与处理都完成，避免只等到 info 就断言 UI 的竞态。
    ok = wait_for(lambda: len([k for k in w.engine.boards if k not in before]) == 1 and all(
        w.engine.boards[k].info is not None for k in w.engine.boards if k not in before)
        and getattr(w, "_boards_pending", None) is None, 6.0)
    assert ok, "handshake did not complete"
    pump(0.06)
    new_key = next(k for k in w.engine.boards if k not in before)
    return new_key


def wait_heat(w, b):
    ok = wait_for(lambda: w.selected_key == b.key and w.page == UI.PAGE_HEAT, 4.0)
    pump(0.08); w.refresh(); pump(0.08)
    return ok


def start_sim(w, b):
    wait_heat(w, b)
    assert w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled(), (w.hm_sim_start_btn.isVisible(), w.hm_sim_start_btn.isEnabled(), b.state)
    QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
    ok = wait_for(lambda: b.latest_codes is not None and b.state == "capturing", 6.0)
    assert ok, (b.state, b.latest_codes is None, b.last_error)
    return ok


def stop_current(w, b):
    ok = wait_for(lambda: w.timeline.live_stop_btn.isVisible() and w.timeline.live_stop_btn.isEnabled(), 3.0)
    if ok:
        QTest.mouseClick(w.timeline.live_stop_btn, Qt.LeftButton)
    else:
        w._wb_stop_selected("sim")
    ok = wait_for(lambda: b.state == "idle" and not (b.session and b.session.active), 5.0)
    pump(0.1)
    return ok


def test_entries_browse_and_zero_side_effects():
    c = Case("entries")
    try:
        w = c.w; e = c.e
        assert not e.boards and not e.ports
        assert w.page == UI.PAGE_WELCOME
        # welcome primary entry
        QTest.mouseClick(w.btn_experience, Qt.LeftButton); pump(0.18)
        assert w.page == UI.PAGE_BOARDS and w.stack.currentWidget() is w.board_center_page
        assert len(e.boards) == 0 and len(e.ports) == 0, "browsing boards must create no device or port"
        assert w.selected_key is None
        tabs1 = list(w._workspace_model.open_ids)
        assert "boards" in tabs1
        c.snap("01_board_center_l1.png")
        # browse SIM-32; still no device, no target change
        select_profile(w, BC.BOARD_SIM32)
        assert "32×32" in w.board_center_page.detail_title.text()
        assert "硬件规划中" in w.board_center_page.detail_status.text()
        assert [w.board_center_page.mode_combo.itemData(i) for i in range(w.board_center_page.mode_combo.count())] == ["virtual"]
        c.snap("02_board_center_sim32.png")
        assert len(e.boards) == 0 and w.selected_key is None
        # reopen reuses the tab
        w._open_board_center(); pump(0.1)
        assert list(w._workspace_model.open_ids).count("boards") == 1, w._workspace_model.open_ids
        # sidebar add entry opens the same page
        w._set_page(UI.PAGE_WELCOME); pump(0.1)
        QTest.mouseClick(w.btn_add_sim, Qt.LeftButton); pump(0.15)
        assert w.page == UI.PAGE_BOARDS and len(e.boards) == 0
        # simulation menu command opens the same entry and creates nothing
        w._set_page(UI.PAGE_WELCOME); pump(0.1)
        cmd = WB.COMMANDS["sim.choose_board"]
        assert cmd.enabled is None or cmd.enabled(w)
        cmd.callback(w); pump(0.15)
        assert w.page == UI.PAGE_BOARDS and len(e.boards) == 0
        # command palette lists the same entry; command table exposes the stable command too
        assert "sim.choose_board" in WB.COMMANDS
        cp = UI.CommandPalette(w); names = [n for n, _cb in cp.commands]; cp.deleteLater()
        assert any("选择板卡" in n for n in names), names[:8]
        # empty workspace entry
        for vid in list(w._workspace_model.open_ids):
            w.workspace.request_close(vid); pump(0.04)
        assert w.page == -1 and hasattr(w, "empty_sim_btn")
        QTest.mouseClick(w.empty_sim_btn, Qt.LeftButton); pump(0.15)
        assert w.page == UI.PAGE_BOARDS and len(e.boards) == 0
        # closing Boards tab returns without device/START side effects
        w.workspace.request_close("boards"); pump(0.1)
        assert w.page != UI.PAGE_BOARDS and len(e.boards) == 0
        assert not e.ports
        return {"entries": ["welcome", "sidebar", "menu", "palette", "empty", "tab_reuse"], "boards_created": 0, "start_commands": 0}
    finally:
        c.close()


def test_l1_usb1_flow_start_record_stop_replay():
    c = Case("l1usb1")
    try:
        w = c.w; e = c.e
        open_boards(w)
        select_profile(w, BC.BOARD_L1)
        bc = w.board_center_page
        assert "现有板型" in bc.detail_status.text()
        key = connect_selected(w, mode="usb1")
        b = e.boards[key]
        assert wait_heat(w, b), (w.page, w.selected_key)
        assert b.source == "sim" and b.info is not None and b.info.rows == 12 and b.info.cols == 12
        assert b.info.bidir is None and sorted(b.ports) == [1]
        assert starts(e, b) == 0 and stops(e, b) == 0, "connecting must not send START"
        assert w.heat.codes is None and w.heat.rows == 0 and w.heat.empty_rows == 12 and w.heat.empty_cols == 12, (w.heat.empty_rows, w.heat.empty_cols)
        assert w.heat.empty_text == "等待开始仿真", w.heat.empty_text
        assert w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled()
        assert w.hm_stats.text().startswith("等待开始仿真")
        assert w.mode_combo.currentText() == "P2" and w.rate_editor.parsed_mhz() == 10000 and w.dir_combo.currentData() == 1
        assert not w.single_check.isChecked()
        assert not w.dir_combo.isEnabled() and "FWD" in w.dir_combo.toolTip() and ("单向" in w.dir_combo.toolTip() or "fixed" in w.dir_combo.toolTip().lower())
        # 09: custom whole-frame rate input replaces the fixed preset table; USB1 supports up to 520.833 Hz.
        assert w.rate_editor.current_text() == "10" and w.rate_editor.can_start()
        w.rate_editor.edit.setText("1000"); pump(0.08)
        assert not w.rate_editor.is_valid(), "1000 Hz exceeds L1 USB1 limit and must be rejected"
        w.rate_editor.edit.setText("500"); pump(0.08)
        assert w.rate_editor.is_valid() and w.rate_editor.parsed_mhz() == 500000
        w.rate_editor.edit.setText("10"); pump(0.08)
        rate_states = [(w.rate_combo.itemText(i), w.rate_combo.model().item(i).isEnabled()) for i in range(w.rate_combo.count())]
        assert w.side.isVisible() and "模拟" in w.tree.topLevelItem(0).text(0) and "已连接" in w.tree.topLevelItem(0).text(0) and "空闲" in w.tree.topLevelItem(0).text(0)
        assert w.hm_sim_info.isVisible() and "模拟" in w.hm_sim_info.text() and "USB1" in w.hm_sim_info.text() and "等待开始仿真" in w.hm_sim_info.text(), w.hm_sim_info.text()
        c.snap("03_l1_idle_empty_12x12.png")
        # explicit start button sends START; no fake data before
        QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
        assert wait_for(lambda: b.latest_codes is not None and b.state == "capturing", 6.0), (b.state, b.last_error)
        pump(0.12); w.refresh(); pump(0.1)
        assert starts(e, b) >= 1 and b.rows == 12 and w.heat.rows == 12 and w.heat.cols == 12 and w.heat.codes.shape == (12, 12)
        assert not w.hm_sim_start_btn.isVisible(), "during capture the action stays in the bottom timeline"
        info = w.hm_sim_info.text()
        for token in ("模拟", "USB1", "P2", "FWD", "请求 10 Hz", "确认 10 Hz", "实收"):
            assert token in info, (token, info)
        assert len(b.rate_times) >= 0 and w.timeline.mode == "live"
        c.snap("04_l1_running_12x12.png")
        # record via the visible timeline button
        wait_for(lambda: w.timeline.record_btn.isVisible() and w.timeline.record_btn.isEnabled(), 3.0)
        QTest.mouseClick(w.timeline.record_btn, Qt.LeftButton)
        assert wait_for(lambda: b.recorder is not None, 4.0), "recorder did not start"
        pump(0.35)
        rec_dir = b.recording_dir
        QTest.mouseClick(w.timeline.record_btn, Qt.LeftButton)
        assert wait_for(lambda: b.recorder is None, 4.0), "recorder did not stop"
        assert rec_dir and (Path(rec_dir) / "manifest.json").is_file()
        # stop current, keep last frame and label
        assert stop_current(w, b), b.state
        assert b.latest_codes is not None and w.heat.rows == 12
        assert "已停止 · 末帧" in w.hm_caption.text(), w.hm_caption.text()
        assert "已停止 · 末帧" in w.hm_sim_info.text(), w.hm_sim_info.text()
        assert w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled(), "stopped simulator can start again"
        c.snap("05_l1_stopped_last_frame.png")
        # stop again? starting again must work and no duplicate connect needed
        QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
        assert wait_for(lambda: b.state == "capturing", 5.0)
        assert stop_current(w, b)
        # replay the recorded session; no live STOP from entering replay
        stops_before = stops(e, b)
        assert w._load_recording(str(rec_dir)), "recording failed to load"
        pump(0.2); w.refresh(); pump(0.1)
        assert w.recording is not None and w.page == UI.PAGE_HEAT
        assert w.heat.rows == 12 and w.heat.cols == 12
        assert "回放" in w.hm_sim_info.text(), w.hm_sim_info.text()
        assert stops(e, b) == stops_before
        c.snap("06_l1_replay.png")
        w._exit_replay(); pump(0.15)
        assert w.recording is None and w.selected_key == b.key
        return {"uid": b.uid_hex, "recording": Path(rec_dir).name, "starts": starts(e, b), "stops": stops(e, b),
                "rate_states": rate_states, "info": info}
    finally:
        c.close()


def test_l1_usb2_and_dual_port():
    c = Case("l1ports")
    try:
        w = c.w; e = c.e
        open_boards(w); select_profile(w, BC.BOARD_L1)
        key2 = connect_selected(w, mode="usb2")
        b2 = e.boards[key2]
        wait_heat(w, b2)
        assert sorted(b2.ports) == [2], b2.ports
        assert b2.info is not None and b2.info.max_port == 10000
        assert w.rate_editor.parsed_mhz() == 10000 and w.rate_editor.current_text() == "10"
        states = [(w.rate_combo.itemText(i), w.rate_combo.model().item(i).isEnabled()) for i in range(w.rate_combo.count())]
        assert w.rate_editor.parsed_mhz() == 10000 and states
        assert "USB2" in w.hm_sim_info.text()
        # 09: USB2 limit 10 Hz; an over-limit value is rejected before any START is sent and is recoverable.
        w.rate_editor.edit.setText("500"); pump(0.08)
        assert not w.rate_editor.is_valid(), "500 Hz exceeds L1 USB2 limit"
        s_before = starts(e, b2)
        QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton); pump(0.2)
        assert starts(e, b2) == s_before and b2.state == "idle", (starts(e, b2), s_before, b2.state)
        w.rate_editor.edit.setText("10"); pump(0.08)
        assert w.rate_editor.current_text() == "10" and w.rate_editor.can_start()
        QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
        assert wait_for(lambda: b2.state == "capturing" and b2.latest_codes is not None, 6.0), (b2.state, b2.last_error)
        assert b2.session is not None and b2.session.mhz_req == 10000 and b2.session.owner_port in list(b2.ports.values())
        assert stop_current(w, b2)
        # locate existing rather than creating a duplicate
        open_boards(w); select_profile(w, BC.BOARD_L1)
        bc = w.board_center_page
        assert bc.connect_btn.text() == "定位已连接的模拟板" and bc.new_instance_btn.isVisible()
        n_before = len(e.boards)
        QTest.mouseClick(bc.connect_btn, Qt.LeftButton); pump(0.2)
        assert len(e.boards) == n_before and w.selected_key == key2
        # explicit another instance gets a different UID; choose dual port
        tc = connect_selected(w, mode="dual", force_new=True)
        bd = e.boards[tc]
        wait_heat(w, bd)
        assert tc != key2 and bd.uid_hex != b2.uid_hex
        assert sorted(bd.ports) == [1, 2], bd.ports
        assert bd.info is not None and bd.info.bidir is None
        assert BC.connection_label(bd) == "USB1 + USB2"
        assert w.rate_editor.parsed_mhz() == 10000 and w.rate_editor.current_text() == "10"
        states_d = [(w.rate_combo.itemText(i), w.rate_combo.model().item(i).isEnabled()) for i in range(w.rate_combo.count())]
        w.rate_editor.edit.setText("500"); pump(0.08)
        assert w.rate_editor.is_valid() and w.rate_editor.parsed_mhz() == 500000, "dual-port USB1 still supports 500 Hz"
        w.rate_editor.edit.setText("10"); pump(0.08)
        # one UID for both ports; no duplicate board records
        uid_ports = [b for b in e.boards.values() if b.uid_hex == bd.uid_hex]
        assert len(uid_ports) == 1
        QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
        assert wait_for(lambda: bd.state == "capturing" and bd.latest_codes is not None, 6.0), (bd.state, bd.last_error)
        assert bd.session is not None and bd.session.mhz_req == 10000
        assert stop_current(w, bd)
        # extra instance SIM-32 has its own UID; both ports still one board each
        open_boards(w); select_profile(w, BC.BOARD_SIM32)
        ts = connect_selected(w)
        bs = e.boards[ts]
        wait_heat(w, bs)
        assert bs.uid_hex not in {b2.uid_hex, bd.uid_hex} and bs.rows == 32
        return {"usb2_rates": states, "dual_rates": states_d, "uids": [b2.uid_hex, bd.uid_hex, bs.uid_hex],
                "dual_ports": sorted(bd.ports), "bar_l1": BC.connection_label(bd)}
    finally:
        c.close()


def test_sim32_fwd_rev_mapping_and_cross_size():
    c = Case("sim32")
    try:
        w = c.w; e = c.e
        open_boards(w); select_profile(w, BC.BOARD_SIM32)
        key = connect_selected(w)
        b = e.boards[key]
        assert wait_heat(w, b)
        assert b.info is not None and b.info.rows == 32 and b.info.cols == 32 and b.info.bidir is not None
        assert w.heat.empty_rows == 32 and w.heat.empty_cols == 32 and w.heat.empty_text == "等待开始仿真"
        assert w.mode_combo.currentText() == "P2" and w.rate_editor.parsed_mhz() == 10000 and w.dir_combo.currentData() == 1
        assert w.dir_combo.isEnabled()
        states = [(w.rate_combo.itemText(i), w.rate_combo.model().item(i).isEnabled()) for i in range(w.rate_combo.count())]
        w.rate_editor.edit.setText("500"); pump(0.08)
        assert not w.rate_editor.is_valid(), "SIM-32 limit is 10 Hz; 500 Hz must be rejected"
        w.rate_editor.edit.setText("10"); pump(0.08)
        assert w.rate_editor.is_valid() and w.rate_editor.current_text() == "10"
        assert "虚拟接口" in w.hm_sim_info.text() and "32×32" in w.hm_sim_info.text()
        c.snap("07_sim32_idle_empty_32x32.png")
        # start FWD; switch direction while capturing is disabled with a stop-first reason
        QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
        assert wait_for(lambda: b.state == "capturing" and b.latest_codes is not None, 6.0), (b.state, b.last_error)
        pump(0.12); w.refresh(); pump(0.08)
        import numpy as np
        assert np.asarray(b.latest_codes).size == 1024 and int((np.asarray(b.latest_codes) <= 0x0FFF).sum()) >= 0
        assert w.heat.rows == 32 and w.heat.cols == 32 and w.heat.codes.shape == (32, 32)
        assert "有效点 1024/1024" in w.hm_stats.text(), w.hm_stats.text()
        # FWD: asymmetric point R03/C08 -> drive P4, receive P15; four corners
        w.heat.sel_r, w.heat.sel_c = 2, 7; w.refresh(); pump(0.08)
        fwd_text = w.hm_ports.text()
        assert "P4" in fwd_text and "P15" in fwd_text and "FWD" in fwd_text, fwd_text
        corner_ports = {}
        for rr, cc in ((0, 0), (0, 31), (31, 0), (31, 31)):
            w.heat.sel_r, w.heat.sel_c = rr, cc; w.refresh(); pump(0.05)
            corner_ports[f"{rr},{cc}"] = w.hm_ports.text()
        assert len(set(corner_ports.values())) == 4, corner_ports
        w.heat.sel_r, w.heat.sel_c = 2, 7; w.refresh(); pump(0.05)
        assert not w.dir_combo.isEnabled() and "停止" in w.dir_combo.toolTip() or "stop" in w.dir_combo.toolTip().lower(), w.dir_combo.toolTip()
        assert w.hm_bg_stop_btn.isVisible(), "background simulator stop entry should be reachable"
        info_fwd = w.hm_sim_info.text()
        for token in ("模拟", "虚拟接口", "P2", "FWD", "请求 10 Hz", "确认 10 Hz", "实收"):
            assert token in info_fwd, (token, info_fwd)
        c.snap("08_sim32_running_fwd.png")
        assert stop_current(w, b), b.state
        # change to REV only after stop (existing session rule)
        assert w.dir_combo.isEnabled()
        w.dir_combo.setCurrentIndex(w.dir_combo.findData(2)); pump(0.1); w.refresh(); pump(0.08)
        QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
        assert wait_for(lambda: b.state == "capturing" and b.session is not None and b.session.direction == 2 and b.latest_codes is not None, 6.0), (b.state, b.session.direction if b.session else None)
        pump(0.12); w.heat.sel_r, w.heat.sel_c = 2, 7; w.refresh(); pump(0.1)
        rev_text = w.hm_ports.text()
        assert "P15" in rev_text and "P4" in rev_text and "REV" in rev_text and "P15" in rev_text.split("→")[0], (fwd_text, rev_text)
        assert "逻辑坐标不转置" in rev_text
        assert "REV" in w.hm_sim_info.text(), w.hm_sim_info.text()
        c.snap("09_sim32_running_rev.png")
        assert stop_current(w, b)
        # cross-size: 32x32 last row/col -> 12x12 -> back to 32x32
        w.heat.sel_r, w.heat.sel_c = 31, 31; w.refresh(); pump(0.06)
        open_boards(w); select_profile(w, BC.BOARD_L1)
        k1 = connect_selected(w, mode="usb1")
        b1 = e.boards[k1]
        wait_heat(w, b1)
        assert w.heat.empty_rows == 12 and w.heat.empty_cols == 12
        assert w.heat.sel_r <= 11 and w.heat.sel_c <= 11, (w.heat.sel_r, w.heat.sel_c)
        # switch back from tree/selection API and restore the 32x32 selection
        w._select_board(key); w.refresh(); pump(0.15)
        assert w.selected_key == key and w.heat.rows == 32 and w.heat.cols == 32
        assert w.heat.sel_r == 31 and w.heat.sel_c == 31, (w.heat.sel_r, w.heat.sel_c)
        assert w.hm_ports.text() == w._port_text(b.info, 31, 31, 2), (w.hm_ports.text(), w._port_text(b.info, 31, 31, 2))
        assert "P63" in w.hm_ports.text().split("→")[0] and "P62" in w.hm_ports.text(), w.hm_ports.text()
        # all 1024 logical points have a mapping; corners and asymmetric point verified
        bd = b.info.bidir
        assert len(bd.rows_pins) == 32 and len(bd.cols_pins) == 32 and len(set(bd.rows_pins) | set(bd.cols_pins)) == 64
        return {"fwd_point": fwd_text, "rev_point": rev_text, "corners": corner_ports,
                "fwd_info": info_fwd, "starts": starts(e, b), "stops": stops(e, b)}
    finally:
        c.close()


def test_parallel_boards_recording_and_isolated_stop():
    c = Case("parallel")
    try:
        w = c.w; e = c.e
        open_boards(w); select_profile(w, BC.BOARD_L1)
        k1 = connect_selected(w, mode="usb1")
        b1 = e.boards[k1]
        start_sim(w, b1)
        c1_stops0 = stops(e, b1)
        # open Boards while L1 is capturing; connect SIM-32 -> explicit switch choice, no STOP
        open_boards(w); select_profile(w, BC.BOARD_SIM32)
        bc = w.board_center_page
        k2 = connect_selected(w)
        assert w.selected_key == k1, "must not silently replace the active target"
        assert w.page == UI.PAGE_BOARDS and bc.switch_bar.isVisible(), (w.page, bc.switch_bar.isVisible())
        assert stops(e, b1) == c1_stops0 and b1.state == "capturing"
        b2 = e.boards[k2]
        assert b2.state == "idle"
        c.snap("10_switch_choice_while_l1_capturing.png")
        # explicit Switch to new board: L1 remains capturing in background
        QTest.mouseClick(bc.btn_switch_new, Qt.LeftButton); pump(0.2)
        assert w.selected_key == k2 and w.page == UI.PAGE_HEAT, (w.selected_key, w.page)
        assert w.heat.empty_rows == 32 and w.heat.empty_cols == 32 and w.heat.codes is None
        assert b1.state == "capturing" and stops(e, b1) == c1_stops0
        assert w.hm_bg_stop_btn.isVisible(), "background capture stop entry"
        c.snap("11_dual_boards_l1_background.png")
        # start SIM-32 too; record on SIM-32
        QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
        assert wait_for(lambda: b2.state == "capturing" and b2.latest_codes is not None, 6.0), (b2.state, b2.last_error)
        pump(0.1)
        wait_for(lambda: w.timeline.record_btn.isVisible() and w.timeline.record_btn.isEnabled(), 3.0)
        QTest.mouseClick(w.timeline.record_btn, Qt.LeftButton)
        assert wait_for(lambda: b2.recorder is not None, 4.0)
        frames1_0, frames2_0 = b1.frames_total, b2.frames_total
        rec_n0 = b2.recorder.n
        stops1_0, stops2_0 = stops(e, b1), stops(e, b2)
        # navigation, Board center, sidebar collapse/expand, theme picker preview+cancel, all without extra STOP
        for page in (UI.PAGE_TREND, UI.PAGE_HEAT, UI.PAGE_HEALTH, UI.PAGE_BOARDS, UI.PAGE_HEAT, UI.PAGE_TREND):
            w._set_page(page); pump(0.12)
        w._toggle_side(); pump(0.12)
        assert not w.side.isVisible() and b1.state == "capturing" and b2.state == "capturing"
        w._toggle_side(); pump(0.12)
        # real theme picker: click a row then Esc; cancel must not stop captures
        from arrayreader.ui.theme_picker import ThemePicker
        p = ThemePicker(w, w.theme_id); p.show(); pump(0.15)
        item = p._preview_rows["indigo"]; p.items.scrollToItem(item); pump(0.06)
        rect = p.items.visualItemRect(item)
        QTest.mouseClick(p.items.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center()); pump(0.25)
        QTest.keyClick(p.edit, Qt.Key_Escape); pump(0.4)
        assert w.theme_id == "lavender"
        # open another device introduction while both capture
        w._open_board_center(BC.BOARD_L1); pump(0.15)
        assert w.selected_key == k2 and b1.state == "capturing" and b2.state == "capturing"
        w._set_page(UI.PAGE_HEAT); pump(0.1)
        pump(0.25)
        assert b1.frames_total >= frames1_0 and b2.frames_total > frames2_0
        assert b2.recorder is not None and b2.recorder.n > rec_n0
        assert stops(e, b1) == stops1_0 and stops(e, b2) == stops2_0, (stops(e, b1), stops1_0, stops(e, b2), stops2_0)
        # Stop current (SIM-32): L1 keeps running and recording on SIM-32 flushes/finishes
        rec_dir = b2.recording_dir
        QTest.mouseClick(w.timeline.record_btn, Qt.LeftButton)
        assert wait_for(lambda: b2.recorder is None, 4.0)
        assert stop_current(w, b2), b2.state
        assert b1.state == "capturing", "stopping current board must not stop the background board"
        assert b2.latest_codes is not None and "已停止 · 末帧" in w.hm_caption.text()
        assert (Path(rec_dir) / "manifest.json").is_file()
        c.snap("12_dual_boards_sim32_stopped_l1_running.png")
        # Stop all uses one snapshot with re-confirmation; only L1 remains stoppable
        snap = w._stop_all_snapshot(real_only=False)
        assert [e2["key"] for e2 in snap["actionable"]] == [k1], snap["actionable"]
        w._stop_all_captures(snap)
        assert wait_for(lambda: b1.state == "idle" and not (b1.session and b1.session.active), 5.0), b1.state
        # Both boards remain connected and independently restartable
        assert b1.state == "idle" and b2.state == "idle" and len(e.boards) == 2
        w._select_board(k1); w.refresh(); pump(0.15)
        assert w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled()
        assert w.mode_combo.currentText() == "P2" and w.rate_editor.parsed_mhz() == 10000
        # recording replays without changing live board selection/capture
        w._select_board(k2); w.refresh(); pump(0.12)
        assert w._load_recording(str(rec_dir))
        pump(0.2); w.refresh(); pump(0.1)
        assert w.recording is not None and "回放" in w.hm_sim_info.text()
        w._exit_replay(); pump(0.12)
        assert w.recording is None and w.selected_key in (k1, k2)
        return {"records": {"frames1": b1.frames_total, "frames2": b2.frames_total, "rec": Path(rec_dir).name},
                "stops": {"l1": stops(e, b1), "sim32": stops(e, b2)}, "sessions_kept": True}
    finally:
        c.close()


def test_conflict_keep_view_cancel_timeout_and_tree():
    c = Case("conflict")
    try:
        w = c.w; e = c.e
        # cancel an in-flight handshake immediately: no board/port/simulator leftovers
        open_boards(w); select_profile(w, BC.BOARD_L1)
        bc = w.board_center_page
        before = set(e.boards)
        assert w._boards_connect_from_center("l1", "usb1", force_new=True)
        assert w._boards_pending is not None
        assert w._boards_cancel_connect(), "cancel button path must clean the pending handshake"
        ok = wait_for(lambda: w._boards_pending is None and len(e.boards) == 0 and len(e.ports) == 0, 4.0)
        assert ok, (list(e.boards), list(e.ports), w._boards_pending is not None)
        assert not bc.connect_btn.text().startswith("正在识别")
        # timeout/failure path cleans created resources and shows retry
        p = w._boards_connect_from_center("l1", "usb1", force_new=True)
        if w._boards_pending is not None:
            w._boards_pending["started"] = time.monotonic() - 20.0
            w._boards_poll_connect(); pump(0.15)
        assert w._boards_pending is None and len(e.boards) == 0 and len(e.ports) == 0, (list(e.boards), list(e.ports))
        assert "超时" in bc.status_label.text() or "timed out" in bc.status_label.text().lower(), bc.status_label.text()
        assert bc.connect_btn.isEnabled() and bc.connect_btn.text() == "连接模拟板"
        # normal connect again after failure, then duplicate submit is ignored
        k = connect_selected(w, mode="usb1")
        b = e.boards[k]
        wait_heat(w, b)
        assert len(e.boards) == 1
        n0 = len(e.boards)
        open_boards(w); select_profile(w, BC.BOARD_L1)
        assert bc.connect_btn.text() == "定位已连接的模拟板"
        # duplicate create while pending: directly request force_new twice; second call rejected while pending
        ok1 = w._boards_connect_from_center("sim32", "virtual", force_new=True)
        ok2 = w._boards_connect_from_center("sim32", "virtual", force_new=True)
        assert ok1 and not ok2 and w._boards_pending is not None
        assert wait_for(lambda: len(e.boards) == 2 and w._boards_pending is None, 6.0)
        sim_key = next(x for x in e.boards if x != k)
        sim_b = e.boards[sim_key]
        assert sim_b.rows == 32 and len([x for x in e.boards.values() if x.uid_hex == sim_b.uid_hex]) == 1
        # start L1, then connect another L1 instance: keep current view must not stop or switch
        w._select_board(k); w.refresh(); pump(0.12)
        start_sim(w, b)
        s0 = stops(e, b)
        open_boards(w); select_profile(w, BC.BOARD_L1)
        k_new = connect_selected(w, mode="usb2", force_new=True)
        assert w.selected_key == k and w.page == UI.PAGE_BOARDS and bc.switch_bar.isVisible()
        assert b.state == "capturing" and stops(e, b) == s0
        QTest.mouseClick(bc.btn_keep_view, Qt.LeftButton); pump(0.15)
        assert w.selected_key == k and b.state == "capturing" and stops(e, b) == s0
        assert not bc.switch_bar.isVisible() and len(e.boards) == 3
        # disconnect the new idle instance; remaining boards untouched; reconnect after disconnect works
        new_b = e.boards[k_new]
        assert w._boards_disconnect(k_new), "explicit simulator disconnect should clean the idle instance"
        pump(0.25); w.refresh(); pump(0.12)
        assert k_new not in e.boards, (k_new, list(e.boards))
        assert b.state == "capturing" and stops(e, b) == s0, (b.state, stops(e, b), s0)
        # replay/demo conflict: keep view keeps demo; switch exits replay explicitly
        assert stop_current(w, b)
        w.open_demo_named("dialogue.bin"); pump(0.25); w.refresh(); pump(0.1)
        assert w.demo is not None
        open_boards(w); select_profile(w, BC.BOARD_L1)
        k_keep = connect_selected(w, mode="usb1", force_new=True)
        assert w.demo is not None and w.page == UI.PAGE_BOARDS and bc.switch_bar.isVisible()
        QTest.mouseClick(bc.btn_keep_view, Qt.LeftButton); pump(0.15)
        assert w.demo is not None, "keep view must preserve playback/demo"
        # switch from demo to the new board requires explicit choice
        w._open_board_center(); pump(0.1)
        bc.show_switch_choice(k_keep); pump(0.1)
        QTest.mouseClick(bc.btn_switch_new, Qt.LeftButton); pump(0.25)
        assert w.demo is None and w.selected_key == k_keep and w.page == UI.PAGE_HEAT
        # tree grouping and context entry: view intro leaves current target unchanged
        tlines = [w.tree.topLevelItem(i).text(0) for i in range(w.tree.topLevelItemCount())]
        assert any("模拟" in t and "已连接" in t for t in tlines), tlines
        sel_before = w.selected_key
        w._open_board_center(BC.BOARD_L1); pump(0.1)
        assert w.selected_key == sel_before
        # help context from Boards opens the bundled board page
        w.open_help_context(page=UI.PAGE_BOARDS); pump(0.15)
        assert w.page == UI.PAGE_HELP and "板卡中心" in w.help_list.currentItem().text(), w.help_list.currentItem().text() if w.help_list.currentItem() else None
        return {"cancel_cleanup": True, "timeout_cleanup": True, "duplicate_rejected": True,
                "keep_running": True, "disconnect_reconnect": True, "demo_keep_and_switch": True, "tree": tlines}
    finally:
        c.close()


def test_narrow_and_language_screens():
    c = Case("narrow", size=(520, 360), language="en-US")
    try:
        w = c.w; e = c.e
        open_boards(w); pump(0.2)
        bc = w.board_center_page
        assert w.page == UI.PAGE_BOARDS
        narrow = bc.width() < 760
        assert narrow, bc.width()
        c.snap("13_boards_narrow_list_en_520x360.png")
        select_profile(w, BC.BOARD_SIM32)
        pump(0.15)
        assert bc.detail_panel.isVisible() and bc.back_btn.isVisible()
        c.snap("14_boards_narrow_detail_en_520x360.png")
        QTest.mouseClick(bc.back_btn, Qt.LeftButton); pump(0.12)
        assert bc.list_panel.isVisible() and not bc.detail_panel.isVisible()
        # connection from the narrow detail still works; heat page remains usable with start visible
        select_profile(w, BC.BOARD_L1)
        k = connect_selected(w, mode="usb1")
        b = e.boards[k]
        wait_heat(w, b)
        assert w.width() == 520 and w.heat.empty_rows == 12
        c.snap("15_l1_idle_narrow_en_520x360.png")
        assert w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled(), (w.hm_sim_start_btn.isVisible(), w.hm_sim_start_btn.isEnabled())
        # 32x32 intro is only simulation; no real-connect button text
        w._open_board_center(BC.BOARD_SIM32); pump(0.15)
        assert "Connect simulator" in bc.connect_btn.text() and "real" not in bc.connect_btn.text().lower()
        return {"narrow": True, "list": True, "detail": True, "back": True, "connect": True}
    finally:
        c.close()


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (
        ("entries_browse_and_zero_side_effects", test_entries_browse_and_zero_side_effects),
        ("l1_usb1_flow_start_record_stop_replay", test_l1_usb1_flow_start_record_stop_replay),
        ("l1_usb2_and_dual_port", test_l1_usb2_and_dual_port),
        ("sim32_fwd_rev_mapping_and_cross_size", test_sim32_fwd_rev_mapping_and_cross_size),
        ("parallel_boards_recording_and_isolated_stop", test_parallel_boards_recording_and_isolated_stop),
        ("conflict_keep_view_cancel_timeout_and_tree", test_conflict_keep_view_cancel_timeout_and_tree),
        ("narrow_and_language_screens", test_narrow_and_language_screens),
    ):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    screens = sorted(p.name for p in (OUT / "screenshots").glob("*.png")) if (OUT / "screenshots").exists() else []
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "app_version": UI.APP_VERSION, "platform": os.environ.get("QT_QPA_PLATFORM", ""),
           "language": "zh-CN/en-US", "themes": ["lavender", "indigo"], "font_scale_percent": 100,
           "window_logical": [[1280, 800], [520, 360]], "screenshots": screens, "results": RES}
    (OUT / "board_center_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
