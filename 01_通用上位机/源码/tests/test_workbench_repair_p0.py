"""ZH: 主验收01 P0 复修回归：映射来源统一、旧帧快照、冲突阻止与回滚（仅模拟板/临时目录/离屏 Qt）。
EN: Main acceptance 01 P0 repair regression: single mapping source, old-frame snapshots, conflict blocking and rollback (simulated boards, temp user dirs, offscreen Qt only)."""
from __future__ import annotations
import copy, hashlib, json, os, sys, tempfile, time, traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# ZH: 独立临时用户目录（包装器也会设置；直接运行时也不触碰真实用户数据）。
# EN: Independent temp user dirs (the wrapper sets these too; direct runs never touch real user data).
_USERTMP = tempfile.TemporaryDirectory(prefix="ar_p0_user_", ignore_cleanup_errors=True)
_UBASE = Path(_USERTMP.name)
for _k in "USERPROFILE HOME APPDATA LOCALAPPDATA TMP TEMP XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME".split():
    _sub = _UBASE / _k
    _sub.mkdir(parents=True, exist_ok=True)
    os.environ[_k] = str(_sub)
os.chdir(_UBASE)

import numpy as np
from PySide6.QtCore import QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader import sensor_library as SL, sensor_profiles as SP, csv_export as CX
from arrayreader import recording_store as RS, board_catalog as BC, protocol as P, simulator as simmod
from arrayreader import array_geometry as AG, wiring_map as WM, i18n as I18N
from arrayreader.ui.mainwindow_wiring_host import MainWindowWiringHost

APP = QApplication.instance() or QApplication([])
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "主验收01" / "复修01" / "P0_映射来源"
SCREEN = OUT / "screenshots"
RES = {"ok": False, "steps": {}, "version": "1.3.1", "task": "主验收01 P0 复修回归"}

ROWS_S09 = [2, 9, 4, 7, 1, None, 5, 6, None, 8, None, 3]
COLS_S09 = [5, 2, None, 7, 8, 3, 6, None, 1, 9, None, 4]


def pump(s=0.05):
    end = time.perf_counter() + s
    while time.perf_counter() < end:
        APP.processEvents(); time.sleep(0.003)
    APP.processEvents()


def wait(fn, timeout=8.0):
    end = time.perf_counter() + timeout
    while time.perf_counter() < end:
        APP.processEvents()
        try:
            if fn(): return True
        except Exception:
            pass
        time.sleep(0.01)
    return False


def note(key, detail=None):
    RES["steps"][key] = {"ok": True, "detail": detail or {}}


def shot(w, name):
    try:
        SCREEN.mkdir(parents=True, exist_ok=True)
        p = SCREEN / name
        if w.grab().save(str(p)):
            return p.name
    except Exception:
        pass
    return ""


def hash_dir(p):
    h = hashlib.sha256(); p = Path(p)
    for f in sorted(x for x in p.rglob("*") if x.is_file()):
        h.update(str(f.relative_to(p)).encode("utf-8")); h.update(b"\0"); h.update(f.read_bytes()); h.update(b"\0")
    return h.hexdigest()


def board_cfg(b):
    obj = getattr(b, "wiring_map_applied", None)
    return {
        "profile": copy.deepcopy(getattr(b, "sensor_profile_snapshot", None)),
        "short": getattr(b, "sensor_profile_short", ""),
        "active": bool(getattr(b, "sensor_profile_active", False)),
        "applied": (obj.fingerprint() if hasattr(obj, "fingerprint") else str(obj)) if obj is not None else None,
        "applied_snap": copy.deepcopy(getattr(b, "wiring_applied_snapshot", None)),
        "active_snap": copy.deepcopy(getattr(b, "wiring_active", None)),
        "pending": copy.deepcopy(getattr(b, "wiring_pending", None)),
        "sensor_wiring": copy.deepcopy(getattr(b, "sensor_wiring", None)),
        "sensor_geometry": copy.deepcopy(getattr(b, "sensor_geometry", None)),
        "wiring_geometry": copy.deepcopy(getattr(b, "wiring_geometry", None)),
        "sensor_size": copy.deepcopy(getattr(b, "sensor_size", None)),
        "sensor_path": copy.deepcopy(getattr(b, "sensor_path", None)),
        "sensor_compensation": copy.deepcopy(getattr(b, "sensor_compensation", None)),
        "sensor_zero_load": copy.deepcopy(getattr(b, "sensor_zero_load", None)),
        "sensor_line_resistances": copy.deepcopy(getattr(b, "sensor_line_resistances", None)),
        "temporary_tare": copy.deepcopy(getattr(b, "temporary_tare", None)),
    }


def cfg_json(b):
    return json.dumps(board_cfg(b), ensure_ascii=False, sort_keys=True, default=str)


def state_sig(b, e, key):
    return json.dumps({"cfg": board_cfg(b), "cal": copy.deepcopy(e.calibrations.get(key))}, ensure_ascii=False, sort_keys=True, default=str)


def cmd_count(e, b, kind):
    n = 0
    for pid in list((getattr(b, "ports", {}) or {}).values()):
        port = e.ports.get(pid)
        if port is not None:
            n += int(getattr(port, "cmd_counts", {}).get(kind, 0))
    return n


def main():
    OUT.mkdir(parents=True, exist_ok=True); SCREEN.mkdir(parents=True, exist_ok=True)
    I18N.set_language("zh-CN")
    root = Path(tempfile.mkdtemp(prefix="ar_p0_", dir=str(_UBASE)))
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

    def connect_selected(mode):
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

    def set_rate(text):
        w.rate_editor.edit.setText(str(text)); pump(0.08)
        w.rate_editor.edit.editingFinished.emit(); pump(0.08)

    select_profile(BC.BOARD_L1)
    k1 = connect_selected("usb1")
    b1 = e.boards[k1]
    assert b1.rows == 12 and b1.cols == 12 and b1.source == "sim"
    assert wait(lambda: w.selected_key == k1, 3.0)
    pump(0.3)
    mgr = w.sensor_profile_panel.controller.manager
    host = w.sensor_profile_panel.controller.host
    mgr.sync_connections(); pump(0.2)
    preset_dir = root / "presets"

    def preset_files():
        return sorted(str(x.relative_to(preset_dir)) for x in preset_dir.rglob("*") if x.is_file()) if preset_dir.exists() else []

    def record_dirs():
        ws = root / "ws"
        return sorted(str(x) for x in ws.rglob("manifest.json")) if ws.exists() else []

    def open_nested(newdlg, action=None, *, timeout=14.0):
        box = {"done": False, "err": "", "ok": None, "source": "", "confirmed": False, "snap": None, "pre": None, "post": None}
        deadline = time.monotonic() + timeout
        def poll():
            dlg = getattr(w, "_wiring_dialog", None)
            if dlg is None or not dlg.isVisible():
                if time.monotonic() < deadline:
                    QTimer.singleShot(80, poll)
                return
            try:
                box["pre"] = cfg_json(b1)
                if getattr(dlg, "profile_pick", False) is not True:
                    raise AssertionError("nested profile-pick dialog expected")
                if action is not None:
                    action(dlg)
                else:
                    box["ok"] = dlg.use_wiring()
                box["source"] = str(getattr(dlg, "result_source", ""))
                box["confirmed"] = bool(getattr(dlg, "result_confirmed", False))
                box["snap"] = copy.deepcopy(dlg.result_snapshot())
                box["post"] = cfg_json(b1)
            except Exception as exc:
                box["err"] = f"{type(exc).__name__}: {exc}"
                try: dlg.reject()
                except Exception: pass
            finally:
                box["done"] = True
        QTimer.singleShot(80, poll)
        wr = newdlg.open_wiring()
        pump(0.2)
        if not box["done"]:
            g = getattr(w, "_wiring_dialog", None)
            if g is not None:
                try: g.reject()
                except Exception: pass
            return {"wr": wr, "err": "nested dialog did not finish"}
        if box["err"]:
            return {"wr": wr, "err": box["err"]}
        return {"wr": wr, **box}

    def create_profile(name, rows, cols, *, route="manual", edit=None, expect_source="manual"):
        pf0 = preset_files(); rd0 = record_dirs()
        d = w.sensor_profile_panel.open_new_sensor(modal=False); pump(0.2)
        d.name_edit.setText(name); d.rows_spin.setValue(rows); d.cols_spin.setValue(cols)
        {"manual": d.wi_manual, "swipe": d.wi_swipe, "default": d.wi_default}[route].setChecked(True)
        pump(0.12)
        def act(dlg):
            panel = dlg.panel
            assert (panel.draft.sensor_rows, panel.draft.sensor_cols) == (rows, cols), ("draft size", panel.draft.sensor_rows, panel.draft.sensor_cols)
            tgt = panel.current_target()
            assert tgt is not None and tgt.key == k1, ("target", getattr(tgt, "key", None))
            assert getattr(tgt, "sensor_rows", None) == rows and getattr(tgt, "sensor_cols", None) == cols, ("target size", tgt.sensor_rows, tgt.sensor_cols)
            assert panel.profile_pick is True and dlg.pick_mode == route
            if edit is not None:
                edit(panel, dlg)
                pump(0.15)
            ok = dlg.use_wiring()
            assert ok is True, ("use_wiring failed", getattr(dlg, "last_error", ""))
        box = open_nested(d, act)
        assert box.get("err") == "", box.get("err")
        wr = box.get("wr")
        assert isinstance(wr, dict), wr
        assert wr.get("confirmed") is True and wr.get("source") == expect_source, (wr.get("source"), expect_source)
        assert box["pre"] == box["post"], "nested pick must not change board config before final save"
        snap = box.get("snap") or {}
        assert (snap.get("sensor_rows"), snap.get("sensor_cols")) == (rows, cols), ("result snapshot size", snap.get("sensor_rows"), snap.get("sensor_cols"))
        geom = SP.combo_geometry(None, {"wiring": wr, "geometry": wr.get("geometry") or {}})
        assert (geom.get("sensor_rows"), geom.get("sensor_cols")) == (rows, cols), ("wiring geometry", geom.get("sensor_rows"), geom.get("sensor_cols"))
        assert preset_files() == pf0, ("preset files changed during pick", preset_files(), pf0)
        assert record_dirs() == rd0, ("records changed during pick", record_dirs(), rd0)
        res = d.save_and_apply(); pump(0.35)
        assert getattr(res, "ok", False), (getattr(res, "code", None), getattr(res, "message", None), d.message_label.text())
        if d.isVisible(): d.reject()
        pump(0.2)
        return wr, res

    def create_default_profile(name, rows, cols):
        d = w.sensor_profile_panel.open_new_sensor(modal=False); pump(0.2)
        d.name_edit.setText(name); d.rows_spin.setValue(rows); d.cols_spin.setValue(cols)
        d.wi_default.setChecked(True); pump(0.12)
        res = d.save_and_apply(); pump(0.35)
        assert getattr(res, "ok", False), (getattr(res, "code", None), getattr(res, "message", None), d.message_label.text())
        if d.isVisible(): d.reject()
        pump(0.2)
        return res

    def start_capture():
        w._set_page(UI.PAGE_HEAT); pump(0.05)
        set_rate("20")
        w._main_action(); pump(0.3)
        ok = wait(lambda: b1.state == "capturing" and b1.latest_codes is not None, 8.0)
        assert ok, (b1.state, getattr(b1, "last_error", ""))
        pump(0.35)

    def stop_capture():
        w._main_action(); pump(0.3)
        ok = wait(lambda: b1.state == "idle" and (b1.session is None or not b1.session.active), 8.0)
        assert ok, (b1.state, getattr(b1, "last_error", ""))
        pump(0.3)

    def record_once(label, seconds=0.55):
        recdir = root / ("rec_" + label)
        ok, msg = e.start_recording(k1, directory=str(recdir)); assert ok, msg
        pump(seconds)
        ok2, msg2 = e.stop_recording(k1); assert ok2, msg2
        pump(0.35)
        return recdir

    def validate_record(label, recdir, *, short, rows, cols, expect_cols, expect_rows=None):
        mp = json.loads((Path(recdir) / "manifest.json").read_text(encoding="utf-8"))
        assert mp.get("wiring"), list(mp.keys())
        assert int(mp["wiring"]["sensor_rows"]) == rows and int(mp["wiring"]["sensor_cols"]) == cols, (mp["wiring"].get("sensor_rows"), mp["wiring"].get("sensor_cols"))
        assert int(mp["sensor_context"]["mapping"]["sensor_rows"]) == rows
        assert int(mp["sensor_context"]["mapping"]["sensor_cols"]) == cols
        sc_w = mp["sensor_context"].get("wiring") or {}
        if isinstance(sc_w, dict) and "sensor_rows" not in sc_w:
            sc_w = sc_w.get("snapshot") or sc_w.get("geometry") or {}
        assert int(sc_w.get("sensor_rows") or 0) == rows, ("sensor_context.wiring", sc_w.get("sensor_rows"))
        assert int(sc_w.get("sensor_cols") or 0) == cols, ("sensor_context.wiring", sc_w.get("sensor_cols"))
        if short:
            assert mp["sensor_profile"]["profile"]["short_code"] == short, mp["sensor_profile"]["profile"].get("short_code")
            assert mp["sensor_context"]["profile"]["short_code"] == short
            assert int(mp["sensor_profile"]["profile"]["rows"]) == rows and int(mp["sensor_profile"]["profile"]["cols"]) == cols
        if expect_rows is not None:
            assert list(mp["wiring"].get("row_to_sensor") or []) == list(expect_rows), (list(mp["wiring"].get("row_to_sensor") or []), list(expect_rows))
        tdir = root / ("csv_" + label); tdir.mkdir(parents=True, exist_ok=True)
        res = CX.export_csv(CX.open_record_source(str(recdir)), CX.Selection(content="full_array", layout="wide"), target_dir=str(tdir), name=label)
        assert getattr(res, "ok", False) and res.csv_paths, (getattr(res, "code", None), getattr(res, "message", None))
        csvp = Path(res.csv_paths[0])
        lines = csvp.read_text(encoding="utf-8-sig").splitlines()
        header = lines[0].split(",")
        assert len(header) == expect_cols, (label, len(header), expect_cols)
        ohm_idx = {h: i for i, h in enumerate(header) if h.endswith("_ohm")}
        exp_names = [f"R{r:02d}C{c:02d}_ohm" for r in range(1, rows + 1) for c in range(1, cols + 1)]
        assert len(ohm_idx) == rows * cols and all(n in ohm_idx for n in exp_names), (len(ohm_idx), rows * cols)
        assert header[-1] == exp_names[-1], (header[-1], exp_names[-1])
        src = CX.open_record_source(str(recdir)); entries = list(src.iter_index()); assert entries
        data_lines = [ln for ln in lines[1:] if ln.strip()]
        assert len(data_lines) == len(entries), (len(data_lines), len(entries))
        geo = AG.geometry_for_board(b1.info, mp["wiring"], expected_sensor=(rows, cols))
        corners = [(0, 0), (0, cols - 1), (rows - 1, 0), (rows - 1, cols - 1)]
        checked = 0; last_cells = None
        for i, (ln, ent) in enumerate(zip(data_lines, entries)):
            cells = ln.split(",")
            codes = src.read_codes(ent).reshape(b1.rows, b1.cols)
            ohms = geo.sensor_ohms(codes)
            for r in range(rows):
                for c in range(cols):
                    exp = CX.format_ohm(ohms[r, c]); got = cells[ohm_idx[f"R{r+1:02d}C{c+1:02d}_ohm"]]
                    assert got == exp, (label, i, r + 1, c + 1, got, exp)
                    checked += 1
            for r, c in corners:
                assert cells[ohm_idx[f"R{r+1:02d}C{c+1:02d}_ohm"]] == CX.format_ohm(ohms[r, c])
            last_cells = cells
        return {"frames": len(entries), "columns": len(header), "ohm_columns": len(ohm_idx), "ohm_cells_checked": checked,
                "last_header": header[-1], "last_frame_ohm_corner_R1C1": last_cells[ohm_idx["R01C01_ohm"]],
                "last_frame_ohm_corner_last": last_cells[ohm_idx[exp_names[-1]]], "manifest_short": short}

    try:
        # 1. S01 9x9 via nested manual pick + save; no board change before final save
        wr9, res9 = create_profile("S01", 9, 9, route="manual")
        assert getattr(b1, "sensor_profile_short", "") == "S01"
        assert w._sensor_size_for_b(b1) == (9, 9), w._sensor_size_for_b(b1)
        assert getattr(b1, "wiring_map_applied", None) is None
        act9 = copy.deepcopy(getattr(b1, "wiring_active", None))
        assert act9 and act9.get("sensor_rows") == 9 and act9.get("sensor_cols") == 9
        note("p0_nested_manual_9x9_pick_then_save", {"wr_source": wr9.get("source"), "confirmed": wr9.get("confirmed"), "short": b1.sensor_profile_short, "active_sensor": [act9["sensor_rows"], act9["sensor_cols"]], "board_unchanged_before_save": True})
        start_capture()
        geo = w._geometry_for_b(b1)
        assert (geo.sensor_rows, geo.sensor_cols) == (9, 9) and (w.heat.rows, w.heat.cols) == (9, 9)
        assert int(np.asarray(b1.latest_codes).size) == 144, ("raw codes must still be the full 12x12 board", np.asarray(b1.latest_codes).shape)
        assert b1.wiring_active["row_to_sensor"] == [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, None]
        shot(w, "p0_s01_9x9_heat.png")
        recdir9 = record_once("s01_9x9")
        stop_capture()
        d9 = validate_record("s01_9x9", recdir9, short="S01", rows=9, cols=9, expect_cols=86, expect_rows=list(b1.wiring_active["row_to_sensor"]))
        h9 = hash_dir(recdir9)
        note("s01_9x9_capture_record_csv_values", {**d9, "heat": [w.heat.rows, w.heat.cols], "corners_checked": True})
        # 2. resistance-only: clear profile atomically, old frame keeps 9x9 snapshot; current-frame export conflict; next START board identity 12x12
        out_r = mgr.resistance_only(k1); pump(0.35)
        assert out_r.ok, (out_r.code, out_r.message)
        assert getattr(b1, "sensor_profile_snapshot", None) is None and getattr(b1, "sensor_profile_short", "") == ""
        assert w._sensor_size_for_b(b1) is None, w._sensor_size_for_b(b1)
        assert getattr(b1, "wiring_map_applied", None) is None and getattr(b1, "wiring_applied_snapshot", None) is None
        pend = getattr(b1, "wiring_pending", None)
        assert isinstance(pend, dict) and pend.get("kind") == "identity", pend
        active_before = copy.deepcopy(b1.wiring_active)
        assert active_before and (active_before.get("sensor_rows"), active_before.get("sensor_cols")) == (9, 9)
        assert (w._geometry_for_b(b1).sensor_rows, w._geometry_for_b(b1).sensor_cols) == (9, 9)
        assert (w.heat.rows, w.heat.cols) == (9, 9)
        err_old = w.csv_export_current_frame_error(k1)
        assert err_old, "current-frame export must flag stale 9x9 last frame vs 12x12 identity configuration"
        hooks = CX.ExportHooks(documents_dir=lambda: str(root), open_folder=lambda p: True)
        cd = UI.open_csv_export_dialog(w, parent=w, prefill={"content": "frame", "layout": "wide"}, hooks=hooks)
        assert cd is not None
        assert wait(lambda: cd._last_error_text or cd.preview_ready(), 8.0), "CSV preview did not settle"
        assert "上一会话末帧" in (cd._last_error_text or "") or "上一会话末帧" in cd.mapping_label.text(), (cd._last_error_text, cd.mapping_label.text())
        assert not cd.preview_ready() and not cd.export_btn.isEnabled(), ("conflict should block export", cd.preview_ready(), cd.export_btn.isEnabled())
        assert cd._start_export() is False
        shot(cd, "p0_current_frame_conflict.png")
        cd.close(); pump(0.2)
        note("resistance_only_old_frame_kept_and_export_blocked", {"pending_kind": pend.get("kind"), "active_sensor": [active_before["sensor_rows"], active_before["sensor_cols"]], "export_error": err_old[:160], "csv_preview_blocked": True})
        start_capture()
        geo = w._geometry_for_b(b1)
        assert (geo.sensor_rows, geo.sensor_cols) == (12, 12) and (w.heat.rows, w.heat.cols) == (12, 12)
        assert b1.wiring_active["row_to_sensor"] == list(range(1, 13)), b1.wiring_active.get("row_to_sensor")
        assert w._sensor_size_for_b(b1) is None
        assert w.csv_export_current_frame_error(k1) == ""
        shot(w, "p0_onlyR_12x12_heat.png")
        recdir_r = record_once("onlyR_12x12")
        stop_capture()
        dr = validate_record("onlyR_12x12", recdir_r, short="", rows=12, cols=12, expect_cols=149, expect_rows=list(range(1, 13)))
        note("resistance_only_next_start_identity_12x12_record_csv", {**dr, "heat": [w.heat.rows, w.heat.cols]})
        # 3. S02 12x12 default (dialog) after onlyR; fresh start must show 12x12 / 149 columns
        res2 = create_default_profile("S02", 12, 12)
        assert getattr(b1, "sensor_profile_short", "") == "S02", b1.sensor_profile_short
        assert w._sensor_size_for_b(b1) == (12, 12)
        assert getattr(b1, "wiring_map_applied", None) is None
        old12 = copy.deepcopy(b1.wiring_active)
        assert old12 and (old12.get("sensor_rows"), old12.get("sensor_cols")) == (12, 12)
        start_capture()
        geo = w._geometry_for_b(b1)
        assert (geo.sensor_rows, geo.sensor_cols) == (12, 12) and (w.heat.rows, w.heat.cols) == (12, 12)
        assert b1.wiring_active["row_to_sensor"] == list(range(1, 13)), b1.wiring_active.get("row_to_sensor")
        shot(w, "p0_s02_12x12_after_onlyR.png")
        recdir_s02 = record_once("s02_12x12")
        stop_capture()
        d_s02 = validate_record("s02_12x12", recdir_s02, short="S02", rows=12, cols=12, expect_cols=149, expect_rows=list(range(1, 13)))
        note("s02_12x12_after_onlyR_record_csv", {**d_s02, "heat": [w.heat.rows, w.heat.cols]})
        # 4. S03 12x12 same-size reordered mapping via manual nested editor (reverse rows): stale same-size current-frame export must be blocked; next START freezes reversed mapping
        def _rev(panel, dlg):
            panel.btn_row_rev.click()
        wr3, res3 = create_profile("S03", 12, 12, route="manual", edit=_rev)
        assert getattr(b1, "sensor_profile_short", "") == "S03"
        assert w._sensor_size_for_b(b1) == (12, 12)
        assert getattr(b1, "wiring_map_applied", None) is None
        assert b1.wiring_active == old12, "same-size reorder must not relabel the old 12x12 identity frame"
        err_reorder = w.csv_export_current_frame_error(k1)
        assert err_reorder, "same-size reordered mapping must flag stale current frame (size alone is insufficient)"
        assert "12×12" in err_reorder and "12×12" in err_reorder
        cd2 = UI.open_csv_export_dialog(w, parent=w, prefill={"content": "frame", "layout": "wide"}, hooks=hooks)
        assert cd2 is not None and wait(lambda: cd2._last_error_text or cd2.preview_ready(), 8.0)
        assert not cd2.preview_ready() and not cd2.export_btn.isEnabled(), "same-size stale mapping must block current-frame export"
        assert "12×12" in (cd2._last_error_text or "") or "上一会话" in (cd2._last_error_text or "")
        shot(cd2, "p0_same_size_reorder_conflict.png")
        cd2.close(); pump(0.2)
        start_capture()
        geo = w._geometry_for_b(b1)
        rev_rows = [12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
        assert (geo.sensor_rows, geo.sensor_cols) == (12, 12) and (w.heat.rows, w.heat.cols) == (12, 12)
        assert b1.wiring_active["row_to_sensor"] == rev_rows, b1.wiring_active.get("row_to_sensor")
        assert list(geo.sensor_row_to_board) == list(rev_rows), geo.sensor_row_to_board
        shot(w, "p0_s03_reversed_12x12.png")
        recdir_s03 = record_once("s03_reversed")
        stop_capture()
        d_s03 = validate_record("s03_reversed", recdir_s03, short="S03", rows=12, cols=12, expect_cols=149, expect_rows=rev_rows)
        note("s03_same_size_reordered_12x12_record_csv", {**d_s03, "stale_export_error": err_reorder[:140], "reversed_rows": rev_rows})
        # 5. S04 9x9 custom subset via library API; switching back from reversed 12x12 must freeze 9x9 subset and export 86 cols
        lib = w.sensor_library
        dev4 = lib.create_profile("S04 9x9 subset", rows=9, cols=9, model="M1", batch="B9", display_version="v1")
        wm4 = WM.WiringMap.from_1based(ROWS_S09, COLS_S09, board="l1_v1_mini", sensor_rows=9, sensor_cols=9, name="9x9 subset", mapping_id="wp_s09b", mapping_version=1, source="manual", unused_confirmed=True)
        w09b = wm4.snapshot()
        dev4, c04 = lib.add_combo(dev4.device_id, name="9x9 subset", revision_id=dev4.default_revision_id,
                                  wiring=SP.build_wiring_ref(w09b, preset_id="wp_s09b", preset_version=1, name="9x9 subset", source="manual", geometry=w09b, confirmed=True), geometry=w09b)
        out04 = mgr.apply_combo(k1, dev4.device_id, c04["combo_id"]); pump(0.35)
        assert out04.ok, (out04.code, out04.message)
        assert getattr(b1, "sensor_profile_short", "") == "S04"
        assert w._sensor_size_for_b(b1) == (9, 9)
        old12b = copy.deepcopy(b1.wiring_active)
        assert old12b and old12b.get("row_to_sensor") == rev_rows, "old 12x12 reversed frame must stay until next START"
        assert w.csv_export_current_frame_error(k1), "9x9 profile vs old 12x12 frame must block current-frame export"
        start_capture()
        geo = w._geometry_for_b(b1)
        assert (geo.sensor_rows, geo.sensor_cols) == (9, 9) and (w.heat.rows, w.heat.cols) == (9, 9)
        assert b1.wiring_active["row_to_sensor"] == ROWS_S09, b1.wiring_active.get("row_to_sensor")
        assert b1.wiring_active["col_to_sensor"] == COLS_S09
        shot(w, "p0_s04_9x9_subset.png")
        recdir_s04 = record_once("s04_9x9_subset")
        stop_capture()
        d_s04 = validate_record("s04_9x9_subset", recdir_s04, short="S04", rows=9, cols=9, expect_cols=86, expect_rows=ROWS_S09)
        note("s04_9x9_subset_after_12x12_reordered_record_csv", {**d_s04, "heat": [w.heat.rows, w.heat.cols]})
        # 6. S05 9x9 default after S04 custom 9x9: same-size different mapping stale guard; then S06 12x12 direct swap
        wr5, res5 = create_profile("S05", 9, 9, route="manual")
        assert getattr(b1, "sensor_profile_short", "") == "S05"
        old9 = copy.deepcopy(b1.wiring_active)
        assert old9 and old9.get("row_to_sensor") == ROWS_S09, "old 9x9 subset frame must stay until next START"
        assert w.csv_export_current_frame_error(k1), "same-size logical_first vs old custom 9x9 must block current-frame export"
        start_capture()
        geo = w._geometry_for_b(b1)
        assert (geo.sensor_rows, geo.sensor_cols) == (9, 9) and (w.heat.rows, w.heat.cols) == (9, 9)
        assert b1.wiring_active["row_to_sensor"] == [1, 2, 3, 4, 5, 6, 7, 8, 9, None, None, None]
        stop_capture()
        note("s05_same_size_9x9_stale_guard_and_switch", {"stale_export_blocked_before_start": True})
        res6 = create_default_profile("S06", 12, 12)
        assert getattr(b1, "sensor_profile_short", "") == "S06"
        assert getattr(b1, "wiring_map_applied", None) is None
        old9b = copy.deepcopy(b1.wiring_active)
        assert old9b and (old9b.get("sensor_rows"), old9b.get("sensor_cols")) == (9, 9)
        assert w.csv_export_current_frame_error(k1), "12x12 profile vs old 9x9 frame must block current-frame export"
        start_capture()
        geo = w._geometry_for_b(b1)
        assert (geo.sensor_rows, geo.sensor_cols) == (12, 12) and (w.heat.rows, w.heat.cols) == (12, 12)
        assert b1.wiring_active["row_to_sensor"] == list(range(1, 13))
        recdir_s06 = record_once("s06_12x12")
        stop_capture()
        d_s06 = validate_record("s06_12x12", recdir_s06, short="S06", rows=12, cols=12, expect_cols=149, expect_rows=list(range(1, 13)))
        shot(w, "p0_s06_12x12_direct_swap.png")
        note("s06_9x9_to_12x12_direct_swap_record_csv", {**d_s06, "heat": [w.heat.rows, w.heat.cols]})
        # 7. reconnect the same simulator (same UID); no stale mapping may survive and next START must be consistent 12x12
        def ensure_s06_active():
            if getattr(b1, "sensor_profile_short", "") == "S06" and w._sensor_size_for_b(b1) == (12, 12):
                return
            d6 = getattr(res6, "saved_profile", None); c6 = getattr(res6, "saved_combo", None) or {}
            assert d6 is not None and c6.get("combo_id"), "S06 saved combo unavailable for reconnect/guard restore"
            out = mgr.apply_combo(k1, d6.device_id, c6["combo_id"]); assert out.ok, (out.code, out.message)
            pump(0.35)
        old_uid = bytes.fromhex(b1.uid_hex)
        pid0 = next(iter(b1.ports.values()))
        e.disconnect_port(pid0, "p0 reconnect test"); pump(0.35)
        ev_disc = mgr.sync_connections(); pump(0.3)
        vb_new = simmod.make_l1(uid=old_uid, roles=(1,))
        e.add_simulator(vb_new)
        ok_re = wait(lambda: bool(getattr(b1, "ports", {})) and getattr(b1, "info", None) is not None and getattr(b1, "state", "") not in ("disconnected",), 8.0)
        assert ok_re, ("reconnect failed", getattr(b1, "state", ""), list(getattr(b1, "ports", {}).values()))
        pump(0.25)
        ev_rec = mgr.sync_connections(); pump(0.4)
        prompt = mgr.prompt_for(k1)
        used_prompt = False
        if prompt is not None:
            outp = mgr.use_prompt(k1); assert outp.ok, (outp.code, outp.message); pump(0.35); used_prompt = True
        ensure_s06_active()
        assert getattr(b1, "wiring_map_applied", None) is None
        assert getattr(b1, "wiring_applied_snapshot", None) is None
        assert getattr(b1, "sensor_profile_short", "") == "S06" and w._sensor_size_for_b(b1) == (12, 12)
        assert w._geometry_for_b(b1).sensor_rows in (9, 12)
        start_capture()
        geo = w._geometry_for_b(b1)
        assert (geo.sensor_rows, geo.sensor_cols) == (12, 12) and (w.heat.rows, w.heat.cols) == (12, 12)
        assert b1.wiring_active["row_to_sensor"] == list(range(1, 13))
        shot(w, "p0_reconnect_12x12.png")
        stop_capture()
        note("reconnect_same_uid_no_stale_mapping", {"prompt": prompt is not None, "used_prompt": used_prompt, "events_disc": [str(x.get("type")) for x in (ev_disc if isinstance(ev_disc, list) else [])][:8], "events_rec": [str(x.get("type")) for x in (ev_rec if isinstance(ev_rec, list) else [])][:8]})
        # 8. START/recording guards: inconsistent profile/applied/active mappings must fail loudly with no START/record dir
        ensure_s06_active()
        assert b1.state == "idle"
        bad9 = WM.WiringMap.logical_first(WM.L1_FACTS, 9, 9, name="stale-9x9", mapping_id="p0_bad", mapping_version=1).snapshot()
        old_applied = getattr(b1, "wiring_map_applied", None)
        old_applied_snap = getattr(b1, "wiring_applied_snapshot", None)
        starts0 = cmd_count(e, b1, P.START)
        b1.wiring_map_applied = None; b1.wiring_applied_snapshot = copy.deepcopy(bad9)
        ok_s, msg_s = e.start_capture(k1, mode=2, single=False, mhz=20000, direction=1)
        assert ok_s is False, "mismatched applied 9x9 vs profile 12x12 must block START"
        assert ("不一致" in msg_s) or ("mismatch" in msg_s.lower()), msg_s
        assert b1.state == "idle" and cmd_count(e, b1, P.START) == starts0, "blocked START must send no START command"
        b1.wiring_map_applied = old_applied; b1.wiring_applied_snapshot = old_applied_snap
        old_snap = copy.deepcopy(getattr(b1, "sensor_profile_snapshot", None))
        bad_nomap = copy.deepcopy(old_snap) if old_snap else {"profile": {"rows": 9, "cols": 9, "short_code": "BAD"}, "sensor_rows": 9, "sensor_cols": 9}
        if isinstance(bad_nomap.get("profile"), dict):
            bad_nomap["profile"]["rows"] = 9; bad_nomap["profile"]["cols"] = 9
        bad_nomap["sensor_rows"] = 9; bad_nomap["sensor_cols"] = 9
        bad_nomap["wiring"] = {}; bad_nomap["geometry"] = {}
        b1.sensor_profile_snapshot = bad_nomap
        starts1 = cmd_count(e, b1, P.START)
        ok_s2, msg_s2 = e.start_capture(k1, mode=2, single=False, mhz=20000, direction=1)
        assert ok_s2 is False and ("未配置对应接线" in msg_s2 or "mapping" in msg_s2.lower()), (ok_s2, msg_s2)
        assert b1.state == "idle" and cmd_count(e, b1, P.START) == starts1
        b1.sensor_profile_snapshot = old_snap
        # recording guard: valid capture then corrupt active snapshot to stale 9x9
        start_capture()
        good_active = copy.deepcopy(b1.wiring_active)
        b1.wiring_active = copy.deepcopy(bad9)
        recbad = root / "rec_bad_guard"
        ok_bad, msg_bad = e.start_recording(k1, directory=str(recbad))
        assert ok_bad is False and (("不一致" in msg_bad) or ("mismatch" in msg_bad.lower())), (ok_bad, msg_bad)
        assert getattr(b1, "recorder", None) is None and not (recbad / "manifest.json").exists(), "bad recording must not create writer/manifest"
        b1.wiring_active = good_active
        rec_ok = root / "rec_after_guard"
        ok_rec, msg_rec = e.start_recording(k1, directory=str(rec_ok)); assert ok_rec, msg_rec
        pump(0.35)
        ok_stop, msg_stop = e.stop_recording(k1); assert ok_stop, msg_stop; pump(0.25)
        stop_capture()
        note("start_and_recording_conflict_guards", {"start_mismatch": msg_s[:140], "start_missing_mapping": msg_s2[:140], "recording_mismatch": msg_bad[:140], "no_start_sent": True, "no_manifest_created": True})
        # 9. host apply/clear validation and rollback under injected failure
        ensure_s06_active()
        assert getattr(b1, "state", "") == "idle"
        sig0 = state_sig(b1, e, k1)
        orig_clear = host._clear_caches
        def _boom(_key, _reason):
            raise RuntimeError("injected_clear_failure")
        host._clear_caches = _boom
        try:
            okc, msgc = host.clear_active_config(k1, reason="p0_injected")
        finally:
            host._clear_caches = orig_clear
        assert okc is False and "injected_clear_failure" in msgc, (okc, msgc)
        assert state_sig(b1, e, k1) == sig0, "clear failure must roll back complete profile/mapping/calibration state"
        snap_now = copy.deepcopy(getattr(b1, "sensor_profile_snapshot", None))
        assert isinstance(snap_now, dict) and snap_now, "profile snapshot required for apply rollback test"
        host._clear_caches = _boom
        try:
            oka, msga = host.apply_profile_candidate(k1, copy.deepcopy(snap_now))
        finally:
            host._clear_caches = orig_clear
        assert oka is False and "injected_clear_failure" in msga, (oka, msga)
        assert state_sig(b1, e, k1) == sig0, "apply failure must roll back complete profile/mapping/calibration state"
        bad_snap = copy.deepcopy(snap_now)
        bad_snap.setdefault("profile", {})["rows"] = 9; bad_snap["profile"]["cols"] = 9
        okb, msgb = host.apply_profile_candidate(k1, bad_snap)
        assert okb is False, ("profile 9x9 with mapping 12x12 must be rejected", okb, msgb)
        assert state_sig(b1, e, k1) == sig0, "invalid candidate must not mutate board state"
        note("host_apply_clear_validation_and_rollback", {"clear_injected": msgc[:80], "apply_injected": msga[:80], "invalid_rejected": msgb[:140]})
        # 10. old 9x9 record stays read-only; replay + export still use its own frozen snapshot after all swaps
        assert hash_dir(recdir9) == h9, "old record files must never be modified by later swaps"
        w._load_recording(str(recdir9), add_recent=False); pump(0.35)
        w._set_page(UI.PAGE_HEAT); w.refresh(); pump(0.35)
        assert w.recording is not None and (w.heat.rows, w.heat.cols) == (9, 9)
        rgeo = w._geometry_for_b(b1, view=w._replay_view())
        assert (rgeo.sensor_rows, rgeo.sensor_cols) == (9, 9) and list(rgeo.sensor_row_to_board) == list(range(1, 10))
        w._exit_replay(); pump(0.3)
        d9_later = validate_record("s01_9x9_later", recdir9, short="S01", rows=9, cols=9, expect_cols=86)
        assert hash_dir(recdir9) == h9, "record export/replay must not modify old record files"
        note("old_record_readonly_replay_after_swaps", {**d9_later, "hash_unchanged": True})
        RES["ok"] = True
    except Exception:
        RES["error"] = traceback.format_exc()[-4000:]
        traceback.print_exc()
    finally:
        try:
            w._closed = True; w.timer.stop(); w.close(); pump(0.3)
        except Exception:
            pass
        try:
            e.shutdown()
        except Exception:
            pass
        try:
            RESULT_PATH = OUT / "result.json"
            RESULT_PATH.write_text(json.dumps(RES, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
    ok = bool(RES.get("ok"))
    print("P0_REPAIR_REG" + ("_OK" if ok else "_FAIL"), json.dumps({"steps": list(RES["steps"].keys()), "error": (RES.get("error") or "")[:500]}, ensure_ascii=False), flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
