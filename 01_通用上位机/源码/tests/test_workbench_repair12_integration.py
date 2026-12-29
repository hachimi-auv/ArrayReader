"""ZH: 主验收01 其他缺口2 回归（真实主窗口）：12 线阻/无载基线/临时调零入口→对话框→保存→热图压力与原始电阻→撤销/恢复→录制冻结与回放。
仅模拟板、临时用户目录、离屏 Qt；未验证补偿保持关闭，线阻只记录不扣减，调零只影响派生压力。
EN: Main acceptance 01 gap-2 regression (real MainWindow): 12 line-R/R0 baseline/temporary tare entry, dialog, save,
heat pressure vs raw resistance, undo/restore, recording freeze and replay. Simulated board, temp dirs, offscreen Qt only;
compensation stays off, line R is record-only, tare only affects derived pressure."""
from __future__ import annotations
import copy, hashlib, json, os, re, sys, tempfile, time, traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
if str(SRC) not in sys.path: sys.path.insert(0, str(SRC))
_USERTMP = tempfile.TemporaryDirectory(prefix="ar_12ui_user_", ignore_cleanup_errors=True)
_UBASE = Path(_USERTMP.name)
for _k in "USERPROFILE HOME APPDATA LOCALAPPDATA TMP TEMP XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME".split():
    _sub = _UBASE / _k; _sub.mkdir(parents=True, exist_ok=True); os.environ[_k] = str(_sub)
os.chdir(_UBASE)

from PySide6.QtCore import QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader import sensor_library as SL, sensor_profiles as SP, calibration as C, csv_export as CX
from arrayreader import recording_store as RS, board_catalog as BC, protocol as P, i18n as I18N, r16
from arrayreader import array_geometry as AG

APP = QApplication.instance() or QApplication([])
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "主验收01" / "复修01" / "12_线阻与调零" / "主窗口集成"
SCREEN = OUT / "screenshots"
RES = {"ok": False, "steps": {}, "version": "1.3.1", "task": "主验收01 其他缺口2 主窗口集成回归"}
PTS = [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)]


def pump(s=0.05):
    end = time.perf_counter() + s
    while time.perf_counter() < end: APP.processEvents(); time.sleep(0.003)
    APP.processEvents()


def wait(fn, timeout=8.0):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        APP.processEvents()
        try:
            if fn(): return True
        except Exception: pass
        time.sleep(0.01)
    return False


def shot(w, name):
    try:
        SCREEN.mkdir(parents=True, exist_ok=True)
        p = SCREEN / name
        if w.grab().save(str(p)): return p.name
    except Exception: pass
    return ""


def hash_file(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def note(key, detail):
    RES["steps"][key] = {"ok": True, "detail": detail}


def main():
    OUT.mkdir(parents=True, exist_ok=True); SCREEN.mkdir(parents=True, exist_ok=True)
    I18N.set_language("zh-CN")
    root = Path(tempfile.mkdtemp(prefix="ar_12ui_", dir=str(_UBASE)))
    os.environ["ARRAYREADER_WIRING_PRESETS"] = str(root / "presets")
    SL.default_library_dir = lambda: root / "lib"
    QStandardPaths.setTestModeEnabled(True)
    qs = QSettings(str(root / "s.ini"), QSettings.IniFormat)
    qs.setValue("theme", "lavender"); qs.setValue("ui/language", "zh-CN"); qs.sync()
    store = RS.RecordingStore(workspace_root=str(root / "ws"), recent_index_path=str(root / "recent.json"))
    e = Engine()
    w = UI.MainWindow(qs, engine=e, software_service=None, auto_update_check=False, poll_update_close=False, recording_store=store)
    w.resize(1280, 860); w.show(); pump(0.4)

    def select_profile(pid):
        bc = w.board_center_page
        if w.page != UI.PAGE_BOARDS: w._open_board_center(); pump(0.15)
        for i in range(bc.board_list.count()):
            it = bc.board_list.item(i)
            if it.data(Qt.UserRole) == pid:
                bc.board_list.scrollToItem(it); pump(0.05)
                rect = bc.board_list.visualItemRect(it)
                QTest.mouseClick(bc.board_list.viewport(), Qt.LeftButton, Qt.NoModifier, rect.center()); pump(0.15)
                return it
        raise AssertionError(("profile not found", pid))

    def connect_selected(mode):
        if w.page != UI.PAGE_BOARDS: w._open_board_center(); pump(0.12)
        bc = w.board_center_page
        idx = bc.mode_combo.findData(mode); assert idx >= 0
        bc.mode_combo.setCurrentIndex(idx); pump(0.06)
        before = set(w.engine.boards.keys())
        QTest.mouseClick(bc.connect_btn, Qt.LeftButton); pump(0.05)
        ok = wait(lambda: len([k for k in w.engine.boards if k not in before]) == 1 and all(w.engine.boards[k].info is not None for k in w.engine.boards if k not in before) and getattr(w, "_boards_pending", None) is None, 8.0)
        assert ok, "handshake did not complete"
        pump(0.1)
        return next(k for k in w.engine.boards if k not in before)

    select_profile(BC.BOARD_L1)
    k1 = connect_selected("usb1"); b1 = e.boards[k1]
    assert b1.rows == 12 and b1.cols == 12 and b1.source == "sim"
    assert wait(lambda: w.selected_key == k1, 3.0); pump(0.3)
    mgr = w.sensor_profile_panel.controller.manager
    lib = w.sensor_library
    mgr.sync_connections(); pump(0.2)

    def current_point():
        w.refresh(); pump(0.12)
        rr, cc = int(w.heat.sel_r), int(w.heat.sel_c)
        code = int(w.heat.codes[rr, cc]); ohm = float(r16.R16_LUT[code])
        snap = copy.deepcopy(b1.sensor_profile_snapshot)
        p_t, _r = SP.snapshot_pressure(snap, ohm, point=(rr + 1, cc + 1), apply_tare=True) if snap else (None, "")
        p_u, _r2 = SP.snapshot_pressure(snap, ohm, point=(rr + 1, cc + 1), apply_tare=False) if snap else (None, "")
        return {"r": rr, "c": cc, "code": code, "ohm": ohm, "snap": snap, "p": p_t, "p_untared": p_u,
                "raw_text": r16.format_ohm(ohm), "raw_actual": w.hm_value.text(), "press_text": w.hm_pressure.text()}
    try:
        curve = C.Curve("cal-s12", "v1", "sample.csv", "Ω", "kPa", "load", list(PTS), "", "")
        dev = lib.create_profile("S12 baseline", rows=12, cols=12, model="M1", batch="B12", curve=curve, display_version="v1")
        d12, c12 = lib.add_combo(dev.device_id, name="默认接线", revision_id=dev.default_revision_id, wiring=SP.default_wiring_ref(source="default"))
        out0 = mgr.apply_combo(k1, dev.device_id, c12["combo_id"]); pump(0.35)
        assert out0.ok, (out0.code, out0.message)
        assert getattr(b1, "sensor_profile_short", "") == "S01" and w._sensor_size_for_b(b1) == (12, 12)
        # 开采集，读取当前帧压力/原始电阻
        w._set_page(UI.PAGE_HEAT); pump(0.05)
        w.rate_editor.edit.setText("20"); pump(0.08); w.rate_editor.edit.editingFinished.emit(); pump(0.08)
        w._main_action(); pump(0.3)
        assert wait(lambda: b1.state == "capturing" and b1.latest_codes is not None, 8.0), (b1.state, getattr(b1, "last_error", ""))
        pump(0.45)
        w.heat.sel_r = 0; w.heat.sel_c = 0
        w.refresh(); pump(0.3)
        base = current_point()
        code0 = base["code"]; ohm0 = base["ohm"]; p0 = base["p"]
        assert p0 is not None and f"{p0:.2f}" in base["press_text"], (p0, base["press_text"])
        assert base["raw_actual"] == base["raw_text"]
        assert abs(float(p0) - float(base["p_untared"])) < 1e-9
        note("baseline_before", {"code": code0, "ohm": ohm0, "pressure_kpa": round(float(p0), 3), "pressure_text": base["press_text"], "raw_text": base["raw_text"]})
        # 入口按钮 → 真实对话框
        panel = w.sensor_profile_panel
        btn = getattr(panel, "baseline_btn", None)
        assert btn is not None and btn.objectName() == "openProfileBaselineButton" and btn.isVisible(), "12 baseline entry button missing"
        btn.click(); pump(0.35)
        dlg = getattr(btn, "_baseline_dialog", None)
        assert dlg is not None and dlg.isVisible() and dlg.objectName() == "profileBaselineDialog"
        assert dlg._key == k1 and dlg.manager is mgr
        shot(dlg, "s12_baseline_dialog_zh.png")
        note("entry_button_opens_dialog", {"objectName": dlg.objectName(), "board_key": dlg._key, "short": getattr(b1, "sensor_profile_short", "")})
        # 逐行/列线阻：保存后库/快照/板属性更新；原始电阻与压力不变；补偿保持关闭
        dlg.set_line_value("rows", 1, 20.0, method="4-wire", terminals="T1")
        dlg.set_line_value("cols", 12, 20.0)
        outl = dlg.save_line_resistances(); pump(0.25)
        assert outl is not None and outl.ok, (getattr(outl, "code", None), getattr(outl, "message", None))
        snap_l = copy.deepcopy(b1.sensor_profile_snapshot)
        lr = snap_l.get("line_resistances") or {}
        assert lr.get("state") == "recorded", lr
        assert any(int(e.get("line")) == 1 and abs(float(e.get("ohm")) - 20.0) < 1e-9 for e in (lr.get("rows") or [])), lr.get("rows")
        assert any(int(e.get("line")) == 12 and abs(float(e.get("ohm")) - 20.0) < 1e-9 for e in (lr.get("cols") or [])), lr.get("cols")
        assert (snap_l.get("compensation") or {}).get("enabled") is False, "compensation must remain off"
        summ_l = SP.snapshot_summary(snap_l)
        assert (summ_l.get("line_resistances") or {}).get("applied") is False, summ_l.get("line_resistances")
        assert (summ_l.get("compensation") or {}).get("enabled") is False or summ_l.get("compensation") is None
        assert getattr(b1, "sensor_line_resistances", {}).get("state") == "recorded"
        cur = current_point()
        assert cur["raw_actual"] == cur["raw_text"], "line resistance records must not change raw resistance readout"
        assert f"{cur['p']:.2f}" in cur["press_text"], (cur["p"], cur["press_text"])
        assert abs(float(cur["p"]) - float(cur["p_untared"])) < 1e-9, "line resistance must not be subtracted from pressure"
        shot(dlg, "s12_line_resistances_saved.png")
        note("line_resistance_edit_save_record_only", {"line_state": lr.get("state"), "row1_ohm": 20.0, "col12_ohm": 20.0, "compensation_enabled": False, "pressure_unchanged": True, "raw_unchanged": True})
        # R0 基线：另存两版→恢复旧版→删除新版；压力与原始电阻不变
        outb1 = dlg.save_baseline_range(9500, 10500, label="R0 one", explicit=True); pump(0.25)
        assert outb1 is not None and outb1.ok, (getattr(outb1, "code", None), getattr(outb1, "message", None))
        zl1 = copy.deepcopy((b1.sensor_profile_snapshot or {}).get("zero_load") or {}); id1 = zl1.get("active_version_id")
        assert id1 and zl1.get("active_version_id") == id1
        assert (SP.snapshot_summary(b1.sensor_profile_snapshot).get("zero_load") or {}).get("auto_subtract") is False
        outb2 = dlg.save_baseline_range(9000, 11000, label="R0 two", explicit=True); pump(0.25)
        assert outb2 is not None and outb2.ok, (getattr(outb2, "code", None), getattr(outb2, "message", None))
        zl2 = copy.deepcopy((b1.sensor_profile_snapshot or {}).get("zero_load") or {}); id2 = zl2.get("active_version_id")
        assert id2 and id2 != id1 and len(zl2.get("versions") or []) == 2, (id1, id2, len(zl2.get("versions") or []))
        outr = dlg.restore_baseline(id1); pump(0.25)
        assert outr is not None and outr.ok, (getattr(outr, "code", None), getattr(outr, "message", None))
        zl3 = copy.deepcopy((b1.sensor_profile_snapshot or {}).get("zero_load") or {})
        assert zl3.get("active_version_id") == id1, zl3.get("active_version_id")
        outrm = dlg.remove_baseline(id2); pump(0.25)
        assert outrm is not None and outrm.ok, (getattr(outrm, "code", None), getattr(outrm, "message", None))
        zl4 = copy.deepcopy((b1.sensor_profile_snapshot or {}).get("zero_load") or {})
        assert len(zl4.get("versions") or []) == 1 and zl4.get("active_version_id") == id1
        cur = current_point()
        assert cur["raw_actual"] == cur["raw_text"], "R0 baseline versions must not change raw resistance"
        assert abs(float(cur["p"]) - float(cur["p_untared"])) < 1e-9, "R0 baseline must not be subtracted from pressure"
        assert f"{cur['p']:.2f}" in cur["press_text"]
        assert dlg.baseline_table.rowCount() == 1, dlg.baseline_table.rowCount()
        shot(dlg, "s12_baseline_versions.png")
        note("zero_load_baseline_save_restore_remove", {"versions_after_save": 2, "restored": id1, "removed": id2, "remaining": 1, "pressure_unchanged": True, "auto_subtract": False})
        # 手工临时调零 50 kPa：派生压力 -50、原始电阻不变；撤销恢复
        dlg.tare_manual_radio.setChecked(True); pump(0.08)
        outtm = dlg.apply_tare_manual(50.0, explicit=True, label="manual 50"); pump(0.3)
        assert outtm is not None and outtm.ok, (getattr(outtm, "code", None), getattr(outtm, "message", None))
        snap_t = copy.deepcopy(b1.sensor_profile_snapshot); tare = snap_t.get("tare") or {}
        assert tare.get("active") is True and tare.get("mode") == "manual" and abs(float(tare.get("pressure_offset_kpa") or 0) - 50.0) < 1e-9, tare
        assert tare.get("raw_resistance_unmodified") is True and tare.get("writes_device") is False and tare.get("line_resistance_subtracted") is False and tare.get("zero_load_touched") is False
        assert (b1.temporary_tare or {}).get("active") is True, "board temporary_tare doc not updated"
        cur = current_point()
        p_tared = cur["p"]
        assert p_tared is not None and cur["p_untared"] is not None
        assert abs((cur["p_untared"] - p_tared) - 50.0) < 1e-6, (cur["p_untared"], p_tared)
        assert f"{p_tared:.2f}" in cur["press_text"], (p_tared, cur["press_text"])
        assert cur["raw_actual"] == cur["raw_text"], "tare must not change raw resistance"
        shot(dlg, "s12_tare_manual_active.png")
        outu = dlg.undo_tare(); pump(0.3)
        assert outu is not None and outu.ok, (getattr(outu, "code", None), getattr(outu, "message", None))
        snap_u = copy.deepcopy(b1.sensor_profile_snapshot)
        assert (snap_u.get("tare") or {}).get("active") is False
        cur = current_point()
        assert cur["raw_actual"] == cur["raw_text"], "undo tare must keep raw"
        assert abs(float(cur["p"]) - float(cur["p_untared"])) < 1e-9
        assert f"{cur['p']:.2f}" in cur["press_text"], "undo tare must restore pressure"
        note("temporary_tare_manual_apply_and_undo", {"offset_kpa": 50.0, "curve_kpa": round(float(cur["p_untared"]), 2), "tared_kpa": round(float(p_tared), 2), "raw_unchanged": True, "undo_restores": True, "board_tare_doc": True})
        # 当前帧临时调零：先停止采集以固定末帧（同一帧捕获偏移，选点压力应回到 ~0）；撤销恢复；随后重新开始采集做录制冻结。
        w._main_action(); pump(0.3); assert wait(lambda: b1.state == "idle", 6.0), b1.state; pump(0.25)
        cur = current_point(); p_untared_fixed = cur["p_untared"]
        dlg.tare_current_radio.setChecked(True); pump(0.08)
        prev = dlg.preview_tare()
        assert isinstance(prev, dict) and prev.get("ok") and int(prev.get("valid_count") or 0) >= 100, prev
        outtc = dlg.apply_tare_current(explicit=True, label="frame tare"); pump(0.35)
        assert outtc is not None and outtc.ok, (getattr(outtc, "code", None), getattr(outtc, "message", None))
        snap_c = copy.deepcopy(b1.sensor_profile_snapshot); tarec = snap_c.get("tare") or {}
        assert tarec.get("active") is True and tarec.get("mode") == "current_frame" and tarec.get("point_offsets_kpa"), tarec
        cur = current_point()
        p_zero = cur["p"]
        assert p_zero is not None and abs(p_zero) < 0.01, p_zero
        assert f"{p_zero:.2f}" in cur["press_text"], (p_zero, cur["press_text"])
        assert cur["raw_actual"] == cur["raw_text"]
        outu2 = dlg.undo_tare(); pump(0.3)
        assert outu2 is not None and outu2.ok
        cur = current_point()
        assert cur["raw_actual"] == cur["raw_text"]
        assert p_untared_fixed is not None and abs(float(cur["p"]) - float(p_untared_fixed)) < 1e-6, (cur["p"], p_untared_fixed)
        assert f"{cur['p']:.2f}" in cur["press_text"]
        note("temporary_tare_current_frame_apply_and_undo", {"valid_count": int(prev.get("valid_count") or 0), "selected_pressure_after": round(float(p_zero), 3), "raw_unchanged": True, "undo_restores": True})
        # 重新开始采集，为录制冻结做准备
        w._main_action(); pump(0.3); assert wait(lambda: b1.state == "capturing" and b1.latest_codes is not None, 8.0), b1.state; pump(0.35)
        # 录制冻结：带 50 kPa 调零录制；录制后撤销；manifest 不变；回放仍按冻结快照调零
        outtm2 = dlg.apply_tare_manual(50.0, explicit=True, label="freeze 50"); pump(0.3)
        assert outtm2 is not None and outtm2.ok
        recdir = root / "rec_tare"; recdir.mkdir(parents=True, exist_ok=True)
        okr, msg = e.start_recording(k1, directory=str(recdir)); assert okr, msg
        pump(0.65)
        oks, msgs = e.stop_recording(k1); assert oks, msgs; pump(0.35)
        mp = json.loads((recdir / "manifest.json").read_text(encoding="utf-8"))
        mps = mp.get("sensor_profile") or {}
        mtare = mps.get("tare") or {}
        assert mtare.get("active") is True and abs(float(mtare.get("pressure_offset_kpa") or 0) - 50.0) < 1e-9, mtare
        mpath = recdir / "manifest.json"; h_m = hash_file(mpath)
        outu3 = dlg.undo_tare(); pump(0.3)
        assert outu3 is not None and outu3.ok
        assert (copy.deepcopy(b1.sensor_profile_snapshot).get("tare") or {}).get("active") is False
        cur = current_point()
        assert cur["raw_actual"] == cur["raw_text"]
        assert abs(float(cur["p"]) - float(cur["p_untared"])) < 1e-9
        assert f"{cur['p']:.2f}" in cur["press_text"], "live pressure should return after undo"
        assert hash_file(mpath) == h_m, "frozen manifest must not change after tare undo"
        w._load_recording(str(recdir), add_recent=False); pump(0.35)
        w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.4)
        assert w.recording is not None and (w.heat.rows, w.heat.cols) == (12, 12), (w.heat.rows, w.heat.cols)
        rr, cc = int(w.heat.sel_r), int(w.heat.sel_c)
        code_r = int(w.heat.codes[rr, cc]); ohm_r = float(r16.R16_LUT[code_r])
        pr_adj, _r1 = SP.snapshot_pressure(mps, ohm_r, point=(rr + 1, cc + 1), apply_tare=True)
        pr_raw, _r2 = SP.snapshot_pressure(mps, ohm_r, point=(rr + 1, cc + 1), apply_tare=False)
        assert pr_adj is not None and pr_raw is not None and abs((pr_raw - pr_adj) - 50.0) < 1e-6, (pr_raw, pr_adj)
        rtxt = w._current_pressure(code_r, ohm_r, point=(rr + 1, cc + 1))
        assert f"{pr_adj:.2f}" in rtxt, (pr_adj, rtxt)
        assert "冻结" in rtxt or "录制" in rtxt or "回放" in rtxt or _r1 is not None
        shot(w, "s12_replay_frozen_tare.png")
        w._exit_replay(); pump(0.3)
        assert hash_file(mpath) == h_m
        note("recording_freeze_and_replay_tare", {"manifest_tare": {"active": mtare.get("active"), "mode": mtare.get("mode"), "offset": mtare.get("pressure_offset_kpa")}, "manifest_unchanged_after_undo": True, "replay_point": [rr + 1, cc + 1], "replay_raw_kpa": round(float(pr_raw), 2), "replay_tared_kpa": round(float(pr_adj), 2), "replay_text": rtxt})
        # 关闭对话框；录制锁已解除；结果写入
        dlg.close(); pump(0.2)
        RES["ok"] = True
    except Exception:
        RES["error"] = traceback.format_exc()[-4000:]
        traceback.print_exc()
    finally:
        try:
            w._closed = True; w.timer.stop(); w.close(); pump(0.3)
        except Exception: pass
        try: e.shutdown()
        except Exception: pass
        try: (OUT / "result.json").write_text(json.dumps(RES, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception: pass
    ok = bool(RES.get("ok"))
    print("S12_UI_REG" + ("_OK" if ok else "_FAIL"), json.dumps({"steps": list(RES["steps"].keys()), "error": (RES.get("error") or "")[:400]}, ensure_ascii=False), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
