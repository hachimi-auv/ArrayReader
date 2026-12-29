import os, sys, tempfile, time, traceback, json, shutil
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
SRC = str(Path(__file__).resolve().parents[1])
BASE = os.environ.get("ARRAYREADER_WORKBENCH_EVIDENCE", str(Path(__file__).resolve().parents[3] / "08_验证" / "待复验" / "工作台交互与传感器库01"))
sys.path.insert(0, SRC)
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader import sensor_library as SL, sensor_profiles as SP, calibration as C, csv_export as CX
from arrayreader import wiring_map as WM, board_catalog as BC, protocol as P, simulator as simmod
from arrayreader import i18n as I18N
APP = QApplication.instance() or QApplication([])
E2E_ROOT = Path(BASE) / "集成" / "e2e"
OUT = E2E_ROOT / "_run"
SHOTS = E2E_ROOT / "screenshots"; SHOTS.mkdir(parents=True, exist_ok=True)
RESULT_PATH = E2E_ROOT / "e2e_result.json"
RES = {"steps": {}, "ok": False}
def pump(s=0.05):
    e = time.perf_counter() + s
    while time.perf_counter() < e:
        APP.processEvents(); time.sleep(0.003)
    APP.processEvents()
def wait(fn, timeout=8.0):
    t = time.perf_counter() + timeout
    while time.perf_counter() < t:
        APP.processEvents()
        try:
            if fn(): return True
        except Exception: pass
        time.sleep(0.01)
    return False
def shot(w, name):
    try:
        p = SHOTS / name
        w.grab().save(str(p))
        return p.name
    except Exception:
        return ""
def stop_count(e, b):
    n = 0
    try:
        for pid in list((getattr(b, "ports", {}) or {}).values()):
            port = e.ports.get(pid)
            if port is not None:
                n += int(port.cmd_counts.get(P.STOP, 0))
    except Exception:
        pass
    return n
ROWS_S09 = [2, 9, 4, 7, 1, None, 5, 6, None, 8, None, 3]
COLS_S09 = [5, 2, None, 7, 8, 3, 6, None, 1, 9, None, 4]
PTS = [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)]
def select_profile(w, pid):
    bc = w.board_center_page
    if w.page != UI.PAGE_BOARDS:
        w._open_board_center(); pump(0.15)
    for i in range(bc.board_list.count()):
        it = bc.board_list.item(i)
        if it.data(Qt.UserRole) == pid:
            bc.board_list.scrollToItem(it); pump(0.05)
            rect = bc.board_list.visualItemRect(it)
            QTest.mouseClick(bc.board_list.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center()); pump(0.15)
            return it
    raise AssertionError(("profile not found", pid))
def connect_selected(w, mode):
    if w.page != UI.PAGE_BOARDS:
        w._open_board_center(); pump(0.12)
    bc = w.board_center_page
    idx = bc.mode_combo.findData(mode)
    assert idx >= 0, (mode, [bc.mode_combo.itemData(i) for i in range(bc.mode_combo.count())])
    bc.mode_combo.setCurrentIndex(idx); pump(0.06)
    before = set(w.engine.boards.keys())
    QTest.mouseClick(bc.connect_btn, Qt.LeftButton); pump(0.05)
    ok = wait(lambda: len([k for k in w.engine.boards if k not in before]) == 1 and all(w.engine.boards[k].info is not None for k in w.engine.boards if k not in before) and getattr(w, "_boards_pending", None) is None, 8.0)
    assert ok, "handshake did not complete"
    pump(0.1)
    return next(k for k in w.engine.boards if k not in before)
def set_rate(w, text):
    w.rate_editor.edit.setText(str(text)); pump(0.08)
    w.rate_editor.edit.editingFinished.emit(); pump(0.08)
def main():
    td = tempfile.TemporaryDirectory(prefix="e2e_", ignore_cleanup_errors=True)
    root = Path(td.name)
    os.environ["ARRAYREADER_WIRING_PRESETS"] = str(root / "presets")
    SL.default_library_dir = lambda: root / "lib"
    qs = QSettings(str(root / "s.ini"), QSettings.IniFormat); qs.setValue("theme", "lavender"); qs.setValue("ui/language", "zh-CN"); qs.sync()
    from arrayreader import recording_store as RS
    store = RS.RecordingStore(workspace_root=str(root / "ws"), recent_index_path=str(root / "recent.json"))
    e = Engine()
    w = UI.MainWindow(qs, engine=e, software_service=None, auto_update_check=False, poll_update_close=False, recording_store=store)
    w.resize(1280, 860); w.show(); pump(0.4)
    from arrayreader.ui.tutorial import install_entry_hooks
    _tut_hooks = install_entry_hooks(w, locator=w._tutorial_locator)
    pump(0.4)
    try:
        # 1. welcome / tutorial / no-board rate lock
        ctrl = getattr(w, "tutorial_controller", None)
        assert ctrl is not None and w.page == UI.PAGE_WELCOME
        assert w.findChild(object, "tutorialWelcomeBtn") is not None and w.findChild(object, "tutorialHelpAction") is not None
        ctrl.start("quick_start"); pump(0.2)
        assert ctrl.active, "tutorial did not start"
        ctrl.force_close("skip"); pump(0.1)
        entries = ctrl.entries(); assert len(entries) == 8, len(entries)
        ctrl.start("quick_start"); pump(0.15); ctrl.force_close("done")
        assert not w.rate_editor.can_start() and not w.rate_editor.is_valid()
        assert w.main_btn.isEnabled() is False
        w._main_action(); pump(0.1)
        assert len(e.boards) == 0
        shot(w, "01_welcome_tutorial_no_board.png")
        RES["steps"]["welcome_tutorial_no_board_rate"] = {"ok": True, "topic_count": len(entries), "tutorial_keys": [k for k in qs.allKeys() if k.startswith("ui/tutorial/")]}
        # 2. board center L1 USB1, rate 123.456
        select_profile(w, BC.BOARD_L1)
        assert "12×12" in w.board_center_page.detail_title.text() or "12×12" in w.board_center_page.detail_status.text()
        k1 = connect_selected(w, "usb1")
        b1 = e.boards[k1]
        assert b1.rows == 12 and b1.cols == 12 and b1.source == "sim"
        assert wait(lambda: w.selected_key == k1, 3.0)
        pump(0.3)
        set_rate(w, "123.456")
        assert w.rate_editor.parsed_mhz() == 123456, (w.rate_editor.current_text(), w.rate_editor.parsed_mhz())
        w._main_action(); pump(0.6)
        ok = wait(lambda: b1.state == "capturing" and b1.session is not None and b1.latest_codes is not None, 8.0)
        assert ok, (b1.state, getattr(b1, "last_error", ""))
        assert int(b1.session.mhz_req) == 123456
        assert int(b1.session.mhz_ack) == 123456
        RES["steps"]["board_center_l1_rate"] = {"ok": True, "key": k1, "mhz_req": int(b1.session.mhz_req), "mhz_ack": int(b1.session.mhz_ack), "rate_text": w.rate_editor.current_text()}
        # stop before profile/wiring
        w._main_action(); assert wait(lambda: b1.state == "idle" and b1.session is not None and not b1.session.active, 6.0)
        pump(0.3)
        # P0：首次无档案会话为 12×12 恒等；停止后保留的末帧快照就是这次会话的快照，之后换片/应用新映射不得改写旧帧归属。
        # P0: the first profile-less session is 12x12 identity; the stopped last-frame snapshot is that session's snapshot and must never be re-labelled by later profile/mapping changes.
        old_active_initial = json.loads(json.dumps(b1.wiring_active))
        assert (old_active_initial.get("sensor_rows"), old_active_initial.get("sensor_cols")) == (12, 12)
        assert old_active_initial.get("row_to_sensor") == list(range(1, 13))
        # 3. 9x9 sensor profile + exact mapping; apply through profile manager (12)
        lib = w.sensor_library
        dev = lib.create_profile("小阵列 S09", rows=9, cols=9, model="M1", batch="B9", curve=C.Curve("cal-s09", "v1", "sample.csv", "Ω", "kPa", "load", list(PTS), "", ""), display_version="v1")
        wm = WM.WiringMap.from_1based(ROWS_S09, COLS_S09, board="l1_v1_mini", sensor_rows=9, sensor_cols=9, name="9x9 转接 1", mapping_id="wp_s09", mapping_version=1, source="manual", unused_confirmed=True)
        w09 = wm.snapshot()
        d09, c09 = lib.add_combo(dev.device_id, name="9x9 转接", revision_id=dev.default_revision_id, wiring=SP.build_wiring_ref(w09, preset_id="wp_s09", preset_version=1, name="9x9 转接 1", source="manual", geometry=w09, confirmed=True), geometry=w09)
        mgr = w.sensor_profile_panel.controller.manager; mgr.sync_connections(); pump(0.15)
        out = mgr.apply_combo(k1, dev.device_id, c09["combo_id"]); assert out.ok, (out.code, out.message)
        pump(0.4)
        assert getattr(b1, "sensor_profile_short", "") == "S01" and w._sensor_size_for_b(b1) == (9, 9)
        assert w.sensor_profile_panel.controller.status().short_code == "S01"
        assert w._open_wiring_editor() is not None; pump(0.5)
        editor = w._wiring_dialog; panel = editor.panel
        assert panel.current_target() is not None and panel.current_target().key == k1
        assert panel.current_target().sensor_rows == 9 and panel.current_target().sensor_cols == 9
        assert panel.prepare_apply()["ok"]
        shot(editor, "02_wiring_editor_9x9.png")
        # invalid draft (duplicate target) must be rejected before host apply
        panel.load_applied_into_draft(); pump(0.1)
        panel.draft.row_targets[0] = panel.draft.row_targets[1]
        prep_bad = panel.prepare_apply(); assert prep_bad["ok"] is False and prep_bad["errors"], prep_bad
        assert panel.apply_to_board(confirm=True) is False
        # restore and reverse rows: valid changed mapping; apply while idle -> effective immediately (no old frames? old frames exist from earlier session -> old mapping stays displayed until next START)
        panel.load_applied_into_draft(); pump(0.1)
        assert panel.draft.reverse_rows()
        prep_ok = panel.prepare_apply(); assert prep_ok["ok"], prep_ok.get("errors")
        panel.confirm_apply_hook = lambda pv: True
        assert panel.apply_to_board() is True, panel.last_error
        pump(0.3)
        rev_rows = list(panel.draft.row_targets)
        assert b1.wiring_map_applied is not None and b1.wiring_applied_snapshot is not None
        # P0 修正后的语义：旧末帧来自更早的 12×12 恒等会话，因此应用 9×9 档案与随后编辑反向映射后，wiring_active 仍是 12×12 恒等快照；
        # 只有下一次手动 START 才冻结新的 9×9 反向映射。旧断言要求旧帧变成 9×9 恰好是 P0 的“旧映射被重贴到旧帧”问题。
        # Corrected P0 semantics: the old last frame came from the earlier 12x12 identity session, so after applying the 9x9 profile and then editing a reversed mapping, wiring_active stays the 12x12 identity snapshot; only the next manual START freezes the new reversed 9x9 mapping. The old assertion expected old frames to become 9x9, which was exactly the P0 stale-relabel bug.
        assert b1.wiring_active == old_active_initial, ("old frames must keep their original snapshot", b1.wiring_active.get("row_to_sensor"))
        editor.close(); pump(0.3)
        # start: engine freezes applied reversed mapping at session start
        w._main_action(); pump(0.5)
        assert wait(lambda: b1.state == "capturing" and b1.latest_codes is not None, 8.0)
        pump(0.4)
        assert b1.wiring_active["row_to_sensor"] == [None if v is None else int(v) + 1 for v in rev_rows]
        geo = w._geometry_for_b(b1); assert (geo.sensor_rows, geo.sensor_cols) == (9, 9)
        assert w.heat.rows == 9 and w.heat.cols == 9
        assert "9×9" in w.hm_caption.text() or "9x9" in w.hm_caption.text()
        shot(w, "03_heat_9x9_mapped.png")
        RES["steps"]["profile_wiring_reject_confirm_freeze"] = {"ok": True, "short": getattr(b1, "sensor_profile_short", ""), "sensor": [geo.sensor_rows, geo.sensor_cols], "reversed_row_to_sensor": b1.wiring_active["row_to_sensor"], "bad_draft_errors": len(prep_bad["errors"])}
        # 4. current frame CSV export (9x9 -> 86 columns) via dialog; host mapping injection applies only to current frame
        outdir = root / "csv_current"; outdir.mkdir()
        docs = root / "docs"; docs.mkdir()
        hooks = CX.ExportHooks(documents_dir=lambda: str(docs), open_folder=lambda p: True)
        dlg = UI.open_csv_export_dialog(w, parent=w, prefill={"content": "frame", "layout": "wide"}, hooks=hooks)
        assert dlg is not None and wait(lambda: dlg.preview_ready(), 10.0), getattr(dlg, "_last_error_text", "")
        assert dlg.current_plan() is not None and dlg.current_plan().column_count == 86, dlg.current_plan().column_count
        assert "9×9" in dlg.mapping_label.text() and "86" in dlg.mapping_label.text(), dlg.mapping_label.text()
        dlg.parent_edit.setText(str(outdir)); dlg.name_edit.setText("e2e_current")
        assert wait(lambda: dlg.preview_ready(), 8.0)
        assert dlg._start_export()
        assert wait(lambda: not dlg.is_exporting(), 25.0)
        shot(dlg, "04_csv_current_frame_9x9.png")
        csv0 = next(outdir.glob("e2e_current*.csv"))
        hdr0 = csv0.read_text(encoding="utf-8").splitlines()[0].split(",")
        assert len(hdr0) == 86, len(hdr0)
        dlg.close(); pump(0.2)
        RES["steps"]["csv_current_frame_9x9"] = {"ok": True, "columns": len(hdr0), "csv": csv0.name, "mapping_label": dlg.mapping_label.text()[:80]}
        # 5. record on L1: manifest freezes wiring + sensor_context + sensor_profile; csv record export 86 columns; replay after board/library change uses record snapshot
        recdir = root / "rec_l1"
        okr, msg = e.start_recording(k1, directory=str(recdir)); assert okr, msg
        pump(1.2)
        before_stop = stop_count(e, b1)
        okstop, msg = e.stop_recording(k1); assert okstop, msg; pump(0.5)
        assert stop_count(e, b1) == before_stop, "stopping recording must not send STOP"
        mp = json.loads((recdir / "manifest.json").read_text(encoding="utf-8"))
        assert mp.get("wiring") and mp.get("sensor_context") and mp.get("sensor_profile"), list(mp.keys())
        assert mp["sensor_context"]["mapping"]["sensor_rows"] == 9
        assert mp["sensor_context"]["profile"]["short_code"] == "S01"
        assert mp["sensor_profile"]["profile"]["short_code"] == "S01"
        assert mp["wiring"]["row_to_sensor"] == b1.wiring_active["row_to_sensor"]
        csrc = CX.open_record_source(str(recdir))
        csvrec = root / "csv_rec"; csvrec.mkdir()
        res = CX.export_csv(csrc, CX.Selection(content="full_array", layout="wide"), target_dir=str(csvrec), name="e2e_record")
        assert getattr(res, "ok", False) and res.csv_paths
        hdr1 = Path(res.csv_paths[0]).read_text(encoding="utf-8").splitlines()[0].split(",")
        assert len(hdr1) == 86, len(hdr1)
        meta1 = json.dumps(res.metadata, ensure_ascii=False) if hasattr(res, "metadata") else ""
        # stop capture and apply unrelated mapping + different sensor profile; replay must keep record 9x9 snapshot
        w._main_action(); assert wait(lambda: b1.state == "idle", 6.0); pump(0.3)
        from arrayreader.ui.mainwindow_wiring_host import MainWindowWiringHost
        m_new = WM.WiringMap.logical_first(WM.L1_FACTS, 9, 9, name="new-9x9-logical", mapping_id="wp_new", mapping_version=1)
        okap, msgap = w._apply_wiring_mapping(MainWindowWiringHost(w)._target_for(k1), m_new, m_new.snapshot())
        assert okap, msgap
        # freeze the new live mapping in a live session; replay must still use the recorded mapping
        w._main_action(); assert wait(lambda: b1.state == "capturing" and b1.latest_codes is not None, 8.0); pump(0.4)
        assert b1.wiring_active["row_to_sensor"] == [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, None], b1.wiring_active.get("row_to_sensor")
        assert w._load_recording(str(recdir), add_recent=False) is True; pump(0.3)
        w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.4)
        assert w.recording is not None and w.heat.rows == 9 and w.heat.cols == 9, (w.heat.rows, w.heat.cols)
        rgeo = w._geometry_for_b(b1, view=w._replay_view())
        _exp = [None] * 9
        for _br, _sr in enumerate(mp["wiring"]["row_to_sensor"], start=1):
            if _sr: _exp[int(_sr) - 1] = _br
        assert rgeo.sensor_rows == 9 and list(rgeo.sensor_row_to_board) == _exp, (rgeo.sensor_row_to_board, _exp)
        assert _exp != [1, 2, 3, 4, 5, 6, 7, 8, 9]
        assert b1.wiring_active["row_to_sensor"] == [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, None]
        shot(w, "05_replay_old_9x9_snapshot.png")
        w._exit_replay(); pump(0.3)
        w._main_action(); assert wait(lambda: b1.state == "idle", 6.0); pump(0.2)
        RES["steps"]["record_snapshot_csv_replay_independence"] = {"ok": True, "manifest_keys": ["wiring", "sensor_context", "sensor_profile"], "csv_columns": len(hdr1), "manifest_sensor_rows": mp["sensor_context"]["mapping"]["sensor_rows"], "frames": mp.get("counts", {}).get("frames")}
        # 6. dual SIM-32 boards @ 8.125 Hz, record one, independent stop, no extra STOP
        sim_keys = []
        for _i in range(2):
            before = set(e.boards.keys())
            vb = simmod.make_bidir("32x32_interleaved", uid=w._boards_unique_uid())
            e.add_simulator(vb)
            assert wait(lambda: len([k for k in e.boards if k not in before]) == 1 and all(e.boards[k].info is not None for k in e.boards if k not in before), 8.0)
            sim_keys.append(next(k for k in e.boards if k not in before))
        s1, s2 = sim_keys; bA, bB = e.boards[s1], e.boards[s2]
        w._select_board(s1); pump(0.3); set_rate(w, "8.125")
        w._main_action(); pump(0.5); assert wait(lambda: bA.state == "capturing" and bA.latest_codes is not None, 8.0)
        w._select_board(s2); pump(0.3); set_rate(w, "8.125")
        w._main_action(); pump(0.5); assert wait(lambda: bB.state == "capturing" and bB.latest_codes is not None, 8.0)
        assert int(bA.session.mhz_req) == 8125 and int(bB.session.mhz_req) == 8125
        assert int(bA.session.mhz_ack) == 8125 and int(bB.session.mhz_ack) == 8125
        fA0, fB0 = bA.frames_total, bB.frames_total
        w._toggle_record(); assert wait(lambda: bB.recorder is not None and bB.recorder.n > 0, 6.0)
        pump(0.8)
        assert bB.recorder is not None and bA.recorder is None, "recording must only target the selected board"
        stops_before_end_rec = stop_count(e, bB)
        w._toggle_record(); pump(0.5)
        assert wait(lambda: bB.recorder is None, 5.0)
        assert stop_count(e, bB) == stops_before_end_rec, "ending recording must not send STOP"
        assert bA.state == "capturing" and bB.state == "capturing"
        assert bA.frames_total > fA0 and bB.frames_total > fB0
        # close save panel via "later" (discard pending draft, never publish); no formal/recent record
        for pid, sp in list(getattr(w, "_save_panels", {}).items()):
            try:
                if not getattr(sp, "_closed_done", False):
                    sp._finish("later")
                else:
                    sp.close()
            except Exception as exc:
                print("close panel warning", pid, exc, flush=True)
        pump(0.4)
        assert len(store.read_recent_index().entries) == 0
        print("STEP6 panel closed, drafts", list(getattr(w, "_active_recording_drafts", {}).keys()), flush=True)
        shot(w, "06_dual_sim32_8_125.png")
        # stop only s2; s1 must keep capturing
        stopsA0 = stop_count(e, bA)
        print("STEP6 stopping s2", bB.state, flush=True)
        w._main_action(); assert wait(lambda: bB.state == "idle", 6.0), ("s2 stop", bB.state, getattr(bB, "last_error", ""))
        assert bA.state == "capturing" and stop_count(e, bA) == stopsA0
        print("STEP6 s2 stopped; stopping s1", bA.state, flush=True)
        w._select_board(s1); print("STEP6 selected s1", flush=True); pump(0.2); print("STEP6 calling main_action s1", flush=True)
        w._main_action(); print("STEP6 main_action s1 returned", flush=True); assert wait(lambda: bA.state == "idle", 6.0), ("s1 stop", bA.state, getattr(bA, "last_error", ""))
        print("STEP6 s1 idle", flush=True)
        RES["steps"]["dual_sim32_8_125_independent_record_stop"] = {"ok": True, "mhz_req": [int(bA.session.mhz_req) if bA.session else 8125, int(bB.session.mhz_req) if bB.session else 8125], "frames_delta": [bA.frames_total - fA0, bB.frames_total - fB0], "no_extra_stop_on_record_end": True}
        # 6b. SIM-32 wiring editor target must use the board protocol profile (32x32_interleaved/1), not INFO raw numbers or sensor IDs
        w._select_board(s1); pump(0.35)
        _ed = w._open_wiring_editor(); pump(0.45)
        assert _ed is not None and _ed.panel.current_target() is not None and _ed.panel.current_target().key == s1
        assert _ed.panel.current_target().profile_id == "32x32_interleaved" and _ed.panel.current_target().profile_rev == 1, (_ed.panel.current_target().profile_id, _ed.panel.current_target().profile_rev)
        _prep32 = _ed.panel.prepare_apply(); assert _prep32["ok"], _prep32.get("errors")
        _ed.close(); pump(0.35)
        RES["steps"]["sim32_wiring_editor_profile"] = {"ok": True, "profile_id": "32x32_interleaved", "profile_rev": 1}
        # 7. page switch / sidebar / font / theme preview cancel stays consistent; data above timeline
        for pg in (UI.PAGE_HEAT, UI.PAGE_TREND, UI.PAGE_REC, UI.PAGE_CAL, UI.PAGE_HEAT):
            print("STEP7 page", pg, flush=True); w._set_page(pg); pump(0.12)
        print("STEP7 pages done", flush=True)
        side_before = w.side.isVisible(); w._toggle_side(); pump(0.15)
        assert w.side.isVisible() != side_before
        w._toggle_side(); pump(0.15)
        fs0 = int(getattr(w, "font_scale", 100)); w._font_scale_step(10); pump(0.2); assert int(w.font_scale) == fs0 + 10
        w._font_scale_reset(); pump(0.2); assert int(w.font_scale) == 100
        # 02 主题试色/取消由 test_workbench02_theme 与旧 picker 套件覆盖；此处仅做主题回切确认（不进入交互式试色）
        print("STEP7 theme apply start", flush=True)
        theme0 = w.theme_id
        w._apply_theme("graphite", persist=False); print("STEP7 graphite applied", flush=True); pump(0.35); assert w.theme_id == "graphite"
        w._apply_theme(theme0, persist=False); print("STEP7 theme restored", flush=True); pump(0.35); assert w.theme_id == theme0
        RES["steps"]["page_side_font_theme_cancel"] = {"ok": True, "theme": w.theme_id, "font": int(w.font_scale)}
        RES["ok"] = True
        print("STEP7 done; writing result", flush=True)
        RESULT_PATH.write_text(json.dumps(RES, ensure_ascii=False, indent=2), encoding="utf-8")
        print("E2E_OK", json.dumps(RES["steps"], ensure_ascii=False)[:400], flush=True)
    finally:
        try:
            RES["error"] = None if RES.get("ok") else "failed"
            RESULT_PATH.write_text(json.dumps(RES, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
        try:
            for sp in list(getattr(w, "_save_panels", {}).values()):
                try:
                    if not getattr(sp, "_closed_done", False):
                        sp._finish("later")
                    else:
                        sp.close()
                except Exception: pass
            pump(0.3)
            try:
                w._closed = True
                w.timer.stop()
            except Exception: pass
            w.close(); pump(0.4)
        except Exception: pass
        try:
            shutil.rmtree(root / "lib", ignore_errors=True)
        except Exception: pass
if __name__ == "__main__":
    try:
        main()
    except Exception:
        traceback.print_exc(); RES["error"] = traceback.format_exc()[-3000:]; RES["ok"] = False
        try: RESULT_PATH.write_text(json.dumps(RES, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception: pass
        sys.exit(2)
