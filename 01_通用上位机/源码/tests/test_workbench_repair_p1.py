"""ZH: 主验收01 P1 复修回归（真实主窗口 + 真实 NewSensorDialog/WiringEditorDialog/GestureWizardDialog）：
嵌套“使用这份接线”是唯一确认，取消/Esc/X/未点击/无候选/父窗口取消均不产生确认、不改本板；
9×9 向导按实际尺寸与已知/未知通道预填；划线仅经核对+用户确认才记 swipe；手工独立可用；无额外记录/预设。
EN: Main acceptance 01 P1 repair regression (real MainWindow + NewSensorDialog/WiringEditorDialog/GestureWizardDialog):
nested Use-this-wiring is the only confirmation; cancel/Esc/X/no click/no candidate/parent cancel never confirm or change
the board; 9x9 wizard prefills actual size and known/unknown sets; swipe source only after verified + user-confirmed candidate;
manual path works; no extra records/presets. Only simulated board, temp dirs, offscreen Qt."""
from __future__ import annotations
import copy, json, os, sys, tempfile, time, traceback
from dataclasses import replace
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

_USERTMP = tempfile.TemporaryDirectory(prefix="ar_p1_user_", ignore_cleanup_errors=True)
_UBASE = Path(_USERTMP.name)
for _k in "USERPROFILE HOME APPDATA LOCALAPPDATA TMP TEMP XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME".split():
    _sub = _UBASE / _k
    _sub.mkdir(parents=True, exist_ok=True)
    os.environ[_k] = str(_sub)
os.chdir(_UBASE)

from PySide6.QtCore import QSettings, QStandardPaths, Qt, QTimer
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
from arrayreader import sensor_library as SL, sensor_profiles as SP
from arrayreader import recording_store as RS, board_catalog as BC, i18n as I18N
from arrayreader import wiring_map as WM
from arrayreader import wiring_gesture as WG
from arrayreader.ui import wiring_gesture_wizard as GW

APP = QApplication.instance() or QApplication([])
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "主验收01" / "复修01" / "P1_取消与向导预填"
SCREEN = OUT / "screenshots"
RES = {"ok": False, "cases": {}, "version": "1.3.1", "task": "主验收01 P1 复修回归"}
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


def shot(w, name):
    try:
        SCREEN.mkdir(parents=True, exist_ok=True)
        p = SCREEN / name
        if w.grab().save(str(p)):
            return p.name
    except Exception:
        pass
    return ""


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
    }


def cfg_json(b):
    return json.dumps(board_cfg(b), ensure_ascii=False, sort_keys=True, default=str)


def main():
    OUT.mkdir(parents=True, exist_ok=True); SCREEN.mkdir(parents=True, exist_ok=True)
    I18N.set_language("zh-CN")
    root = Path(tempfile.mkdtemp(prefix="ar_p1_", dir=str(_UBASE)))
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
    lib = w.sensor_library
    mgr.sync_connections(); pump(0.2)
    preset_dir = root / "presets"

    def preset_files():
        return sorted(str(x.relative_to(preset_dir)) for x in preset_dir.rglob("*") if x.is_file()) if preset_dir.exists() else []

    def record_dirs():
        ws = root / "ws"
        return sorted(str(x) for x in ws.rglob("manifest.json")) if ws.exists() else []

    def dev_count():
        return len(lib.list_devices())

    def leftovers():
        return {"editor": getattr(w, "_wiring_dialog", None) is not None, "gesture": getattr(w, "_gesture_dialog", None) is not None}

    def cleanup_dialogs():
        for name in ("_gesture_dialog", "_wiring_dialog"):
            dl = getattr(w, name, None)
            if dl is not None:
                try: dl.reject()
                except Exception: pass
        pump(0.1)

    def open_new(name, rows, cols, route):
        d = w.sensor_profile_panel.open_new_sensor(modal=False); pump(0.2)
        d.name_edit.setText(name); d.rows_spin.setValue(rows); d.cols_spin.setValue(cols)
        {"manual": d.wi_manual, "swipe": d.wi_swipe}[route].setChecked(True)
        pump(0.1)
        return d

    def run_flow(d, handler, *, require_gesture=False, timeout=16.0):
        box = {"done": False, "err": "", "info": None}
        deadline = time.monotonic() + timeout
        def poll():
            ed = getattr(w, "_wiring_dialog", None)
            g = getattr(w, "_gesture_dialog", None)
            ready = bool(ed is not None and ed.isVisible())
            if ready and require_gesture:
                ready = bool(g is not None and g.isVisible())
            if not ready:
                if time.monotonic() < deadline:
                    QTimer.singleShot(70, poll)
                return
            try:
                box["info"] = handler(ed, g)
            except Exception as exc:
                box["err"] = f"{type(exc).__name__}: {exc}\n" + traceback.format_exc()[-900:]
                for dl in (getattr(w, "_gesture_dialog", None), getattr(w, "_wiring_dialog", None)):
                    if dl is not None:
                        try: dl.reject()
                        except Exception: pass
            finally:
                box["done"] = True
        QTimer.singleShot(70, poll)
        wr = d.open_wiring()
        pump(0.25)
        if not box["done"]:
            cleanup_dialogs()
            box["err"] = box["err"] or "flow handler did not run before timeout"
        return wr, box

    def make_candidate(rows1, cols1, *, sensor_rows=9, sensor_cols=9, check_passed=True):
        doc = {"board_rows": 12, "board_cols": 12, "sensor_rows": sensor_rows, "sensor_cols": sensor_cols,
               "row_to_sensor": list(rows1), "col_to_sensor": list(cols1),
               "connected_rows": [i + 1 for i, v in enumerate(rows1) if v is not None],
               "connected_cols": [i + 1 for i, v in enumerate(cols1) if v is not None],
               "axis_swap": False, "axis_swap_confirmed": True}
        cand = WG.candidate_from_mapping_dict(doc)
        return replace(cand, check_passed=bool(check_passed), auto_applicable=bool(check_passed),
                       training_ok=True, mapping_complete=True, has_conflict=False,
                       unused_required=True, unused_confirmed=True, size_provisional=False)

    def case(name, fn):
        try:
            detail = fn() or {}
            RES["cases"][name] = {"passed": True, "detail": detail}
            print("PASS " + name, flush=True)
        except Exception as exc:
            RES["cases"][name] = {"passed": False, "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-1800:]}
            print("FAIL " + name + " " + f"{type(exc).__name__}: {exc}", flush=True)
            traceback.print_exc()
            cleanup_dialogs()
            for nm in ("_wiring_dialog", "_gesture_dialog"):
                try: setattr(w, nm, None)
                except Exception: pass

    def case_a_swipe_setup_cancel():
        d = open_new("cancelSwipe12", 12, 12, "swipe")
        cfg0 = cfg_json(b1); frames0 = b1.frames_total; dev0 = dev_count(); rec0 = record_dirs(); pre0 = preset_files()
        got = {}
        def h(ed, g):
            assert ed.panel.profile_pick is True and ed.pick_mode == "swipe"
            assert (ed.panel.draft.sensor_rows, ed.panel.draft.sensor_cols) == (12, 12)
            assert ed.panel.gesture_confirmed is False
            assert g is not None and g.isVisible()
            gp = g.panel
            assert gp.state == GW.STATE_SETUP, gp.state
            cfg = gp.target_config()
            assert cfg["target_rows"] == 12 and cfg["target_cols"] == 12 and cfg["full_board"] is True, cfg
            assert gp.candidate is None and getattr(gp, "owns_session", False) is False
            assert b1.state == "idle" and b1.frames_total == frames0, "no-contact setup page must not start capture"
            assert cfg_json(b1) == cfg0
            got["gesture_target"] = [cfg["target_rows"], cfg["target_cols"]]
            got["state"] = gp.state
            shot(g, "p1_swipe12_setup_before_cancel.png")
            g.reject(); pump(0.25)
            assert getattr(w, "_gesture_dialog", None) is None
            assert ed.use_wiring() is False, "swipe without verified candidate must not be confirmed"
            assert ed.result_confirmed is False and ed.result_snapshot() is None
            shot(ed, "p1_swipe12_editor_after_cancel.png")
            ed.panel.cancel_btn.click(); pump(0.2)
        wr, box = run_flow(d, h, require_gesture=True)
        assert box["done"] and not box["err"], box
        assert wr is None, ("cancel must return None", wr)
        assert not leftovers()["editor"] and not leftovers()["gesture"], leftovers()
        assert "已取消接线选择" in d.message_label.text(), d.message_label.text()
        assert cfg_json(b1) == cfg0 and b1.frames_total == frames0, "cancel must not change board/config/frames"
        res = d.save_and_apply(); pump(0.2)
        assert not getattr(res, "ok", False), "save must be blocked without a confirmed wiring ref"
        assert cfg_json(b1) == cfg0 and dev_count() == dev0 and record_dirs() == rec0 and preset_files() == pre0
        if d.isVisible(): d.reject()
        pump(0.15)
        return {**got, "wr": None, "save_blocked": True, "board_unchanged": True}

    def case_a2_manual_cancel_close():
        d = open_new("cancelManual12", 12, 12, "manual")
        cfg0 = cfg_json(b1); dev0 = dev_count(); rec0 = record_dirs(); pre0 = preset_files()
        def h(ed, g):
            assert g is None or not g.isVisible()
            assert (ed.panel.draft.sensor_rows, ed.panel.draft.sensor_cols) == (12, 12)
            ed.close(); pump(0.25)
        wr, box = run_flow(d, h)
        assert box["done"] and not box["err"], box
        assert wr is None and not leftovers()["editor"]
        assert "已取消接线选择" in d.message_label.text(), d.message_label.text()
        assert cfg_json(b1) == cfg0 and dev_count() == dev0 and record_dirs() == rec0 and preset_files() == pre0
        res = d.save_and_apply(); pump(0.2)
        assert not getattr(res, "ok", False)
        if d.isVisible(): d.reject()
        pump(0.15)
        return {"manual_cancel_close": True, "wr": None}

    def case_b_manual_9x9():
        d = open_new("manual9", 9, 9, "manual")
        cfg0 = cfg_json(b1); dev0 = dev_count(); rec0 = record_dirs(); pre0 = preset_files()
        def h(ed, g):
            assert g is None or not g.isVisible()
            assert (ed.panel.draft.sensor_rows, ed.panel.draft.sensor_cols) == (9, 9)
            tgt = ed.panel.current_target()
            assert tgt is not None and tgt.key == k1 and tgt.sensor_rows == 9 and tgt.sensor_cols == 9, (getattr(tgt, "key", None), getattr(tgt, "sensor_rows", None))
            assert cfg_json(b1) == cfg0
            ok = ed.use_wiring(); assert ok is True, ed.last_error
            assert ed.result_source == "manual" and ed.result_confirmed is True
            snap = ed.result_snapshot(); assert snap and snap["sensor_rows"] == 9 and snap["sensor_cols"] == 9
            assert cfg_json(b1) == cfg0, "Use must not change board before final save"
        wr, box = run_flow(d, h)
        assert box["done"] and not box["err"], box
        assert isinstance(wr, dict) and wr.get("source") == "manual" and wr.get("confirmed") is True, wr
        geom = SP.combo_geometry(None, {"wiring": wr, "geometry": wr.get("geometry") or {}})
        assert (geom.get("sensor_rows"), geom.get("sensor_cols")) == (9, 9), geom
        assert cfg_json(b1) == cfg0, "manual pick must not change board before final save"
        res = d.save_and_apply(); pump(0.35)
        assert getattr(res, "ok", False), (getattr(res, "code", None), getattr(res, "message", None), d.message_label.text())
        assert getattr(b1, "sensor_profile_short", "") == "S01" and w._sensor_size_for_b(b1) == (9, 9)
        if d.isVisible(): d.reject()
        pump(0.2)
        assert preset_files() == pre0 and record_dirs() == rec0
        w._set_page(UI.PAGE_HEAT); pump(0.05); set_rate("20")
        w._main_action(); pump(0.3)
        assert wait(lambda: b1.state == "capturing" and b1.latest_codes is not None, 8.0), (b1.state, getattr(b1, "last_error", ""))
        pump(0.35)
        assert (w.heat.rows, w.heat.cols) == (9, 9) and w._geometry_for_b(b1).sensor_rows == 9
        shot(w, "p1_manual_9x9_heat.png")
        w._main_action(); pump(0.3)
        assert wait(lambda: b1.state == "idle", 8.0)
        pump(0.25)
        assert record_dirs() == rec0 and preset_files() == pre0
        return {"wr_source": "manual", "confirmed": True, "short": b1.sensor_profile_short, "sensor": [9, 9], "heat": [w.heat.rows, w.heat.cols]}

    def case_c_swipe_retry_and_confirm():
        d = open_new("swipe9ok", 9, 9, "swipe")
        cfg0 = cfg_json(b1); frames0 = b1.frames_total; rec0 = record_dirs(); pre0 = preset_files(); dev0 = dev_count()
        got = {}
        def h(ed, g):
            assert ed.panel.profile_pick is True and ed.pick_mode == "swipe"
            assert (ed.panel.draft.sensor_rows, ed.panel.draft.sensor_cols) == (9, 9)
            assert g is not None and g.isVisible() and g.panel.state == GW.STATE_SETUP
            gp = g.panel
            cfg = gp.target_config()
            assert cfg["target_rows"] == 9 and cfg["target_cols"] == 9 and cfg["active_mode"] == "known", cfg
            assert tuple(cfg["known_rows"]) == tuple(range(1, 10)) and tuple(cfg["known_cols"]) == tuple(range(1, 10)), (cfg["known_rows"], cfg["known_cols"])
            assert gp.rows_edit.text() == "1-9" and gp.cols_edit.text() == "1-9", (gp.rows_edit.text(), gp.cols_edit.text())
            got["wizard_target"] = [gp.target_rows, gp.target_cols]
            got["wizard_known"] = [list(cfg["known_rows"]), list(cfg["known_cols"])]
            shot(g, "p1_swipe9_wizard_prefill.png")
            rows1 = list(range(1, 10)) + [None, None, None]
            cols1 = list(range(1, 10)) + [None, None, None]
            # 1) unverified candidate must be blocked and produce no mark/confirmation (error retry)
            bad = make_candidate(rows1, cols1, check_passed=False)
            gp.candidate = bad
            ok_bad, msg_bad = gp.apply(); assert ok_bad is False, ("unverified candidate must be blocked", msg_bad)
            assert getattr(w, "_gesture_dialog", None) is g and g.isVisible(), "blocked apply must keep wizard open"
            assert ed.panel.gesture_confirmed is False
            assert ed.use_wiring() is False, "blocked candidate must not confirm swipe"
            got["blocked_retry"] = True
            # 2) corrected/verified candidate + explicit user confirmation (apply) marks swipe
            good = make_candidate(rows1, cols1, check_passed=True)
            gp.candidate = good
            ok_good, msg_good = gp.apply(); assert ok_good is True, msg_good
            pump(0.3)
            assert getattr(w, "_gesture_dialog", None) is None, "applied wizard must close"
            assert ed.panel.gesture_confirmed is True, "verified+confirmed candidate must mark editor"
            ok_use = ed.use_wiring(); assert ok_use is True, ed.last_error
            assert ed.result_source == "swipe" and ed.result_confirmed is True
            snap = ed.result_snapshot(); assert snap and snap["sensor_rows"] == 9 and snap["sensor_cols"] == 9
            assert cfg_json(b1) == cfg0, "swipe confirmation/USE must not change board before final save"
            assert b1.frames_total == frames0, "nested wizard confirmation must not start recording/capture"
        wr, box = run_flow(d, h, require_gesture=True)
        assert box["done"] and not box["err"], box
        assert isinstance(wr, dict) and wr.get("source") == "swipe" and wr.get("confirmed") is True, wr
        assert cfg_json(b1) == cfg0 and dev_count() == dev0 and record_dirs() == rec0 and preset_files() == pre0
        res = d.save_and_apply(); pump(0.35)
        assert getattr(res, "ok", False), (getattr(res, "code", None), getattr(res, "message", None), d.message_label.text())
        assert getattr(b1, "sensor_profile_short", "") == "S02" and w._sensor_size_for_b(b1) == (9, 9)
        if d.isVisible(): d.reject()
        pump(0.2)
        assert preset_files() == pre0 and record_dirs() == rec0
        return {**got, "wr_source": wr.get("source"), "confirmed": wr.get("confirmed"), "short": b1.sensor_profile_short}

    def case_d_known_9x9_prefill():
        d = open_new("known9", 9, 9, "manual")
        cfg0 = cfg_json(b1); dev0 = dev_count(); rec0 = record_dirs(); pre0 = preset_files()
        got = {}
        def h(ed, g):
            panel = ed.panel
            panel.draft.row_targets = [None if v is None else v - 1 for v in ROWS_S09]
            panel.draft.col_targets = [None if v is None else v - 1 for v in COLS_S09]
            panel._refresh_all()
            panel.open_gesture(); pump(0.45)
            gg = getattr(w, "_gesture_dialog", None)
            assert gg is not None and gg.isVisible(), "gesture wizard did not open from manual editor"
            cfg = gg.panel.target_config()
            assert cfg["target_rows"] == 9 and cfg["target_cols"] == 9 and cfg["active_mode"] == "known", cfg
            assert cfg["board_rows"] == 12 and cfg["full_board"] is False
            assert tuple(cfg["known_rows"]) == (1, 2, 3, 4, 5, 7, 8, 10, 12), cfg["known_rows"]
            assert tuple(cfg["known_cols"]) == (1, 2, 4, 5, 6, 7, 9, 10, 12), cfg["known_cols"]
            assert gg.panel.rows_edit.text() == "1-5, 7-8, 10, 12", gg.panel.rows_edit.text()
            assert gg.panel.cols_edit.text() == "1-2, 4-7, 9-10, 12", gg.panel.cols_edit.text()
            assert gg.panel.small_cb.isChecked() and gg.panel.target_rows_spin.value() == 9 and gg.panel.target_cols_spin.value() == 9
            assert gg.panel.rows_edit.isEnabled() and gg.panel.cols_edit.isEnabled()
            plan = gg.panel._resolve_target()
            pol = plan["policy"].to_dict()
            assert plan["known"] is True and plan["rows"] == 9 and plan["cols"] == 9
            assert list(pol["connected_rows"]) == [1, 2, 3, 4, 5, 7, 8, 10, 12], pol["connected_rows"]
            assert list(pol["connected_cols"]) == [1, 2, 4, 5, 6, 7, 9, 10, 12], pol["connected_cols"]
            assert pol["active_set_known"] is True and pol["unused_confirmed"] is True
            assert ed.panel.gesture_confirmed is False
            got["cfg"] = {"target": [cfg["target_rows"], cfg["target_cols"]], "active": cfg["active_mode"], "known_rows": list(cfg["known_rows"]), "known_cols": list(cfg["known_cols"]), "rows_edit": gg.panel.rows_edit.text(), "cols_edit": gg.panel.cols_edit.text()}
            shot(gg, "p1_known9_wizard_prefill.png")
            gg.reject(); pump(0.25)
            assert getattr(w, "_gesture_dialog", None) is None
            ed.reject(); pump(0.2)
        wr, box = run_flow(d, h)
        assert box["done"] and not box["err"], box
        assert wr is None and not leftovers()["editor"] and not leftovers()["gesture"], (wr, leftovers())
        assert "已取消接线选择" in d.message_label.text(), d.message_label.text()
        assert cfg_json(b1) == cfg0 and dev_count() == dev0 and record_dirs() == rec0 and preset_files() == pre0
        res = d.save_and_apply(); pump(0.2)
        assert not getattr(res, "ok", False)
        if d.isVisible(): d.reject()
        pump(0.15)
        return {**got, "wr": None, "board_unchanged": True}

    def case_e_unknown_9x9_prefill():
        d = open_new("unknown9", 9, 9, "manual")
        cfg0 = cfg_json(b1); dev0 = dev_count(); rec0 = record_dirs(); pre0 = preset_files()
        got = {}
        def h(ed, g):
            panel = ed.panel
            rt = [k if k < 9 else None for k in range(12)]
            ct = [k if k < 9 else None for k in range(12)]
            rt[5] = WM.UNDETERMINED; ct[2] = WM.UNDETERMINED
            for k in (9, 10, 11):
                rt[k] = WM.UNDETERMINED; ct[k] = WM.UNDETERMINED
            panel.draft.row_targets = rt
            panel.draft.col_targets = ct
            panel._refresh_all()
            panel.open_gesture(); pump(0.45)
            gg = getattr(w, "_gesture_dialog", None)
            assert gg is not None and gg.isVisible(), "gesture wizard did not open for unknown draft"
            cfg = gg.panel.target_config()
            assert cfg["target_rows"] == 9 and cfg["target_cols"] == 9, cfg
            assert cfg["active_mode"] == "unknown", cfg
            assert cfg["known_rows"] is None and cfg["known_cols"] is None, cfg
            assert gg.panel.active_combo.currentData() == "unknown"
            assert gg.panel.rows_edit.text() == "" and gg.panel.cols_edit.text() == "", (gg.panel.rows_edit.text(), gg.panel.cols_edit.text())
            assert gg.panel.rows_edit.isEnabled() is False and gg.panel.cols_edit.isEnabled() is False
            plan = gg.panel._resolve_target()
            assert plan["known"] is False and plan["connected_rows"] is None and plan["connected_cols"] is None
            pol = plan["policy"].to_dict()
            assert pol["connected_rows"] is None and pol["connected_cols"] is None
            assert pol["active_set_known"] is False and pol["unused_confirmed"] is False
            assert gg.panel.target_rows_spin.value() == 9 and gg.panel.target_cols_spin.value() == 9 and gg.panel.small_cb.isChecked()
            assert ed.panel.gesture_confirmed is False
            got["cfg"] = {"target": [cfg["target_rows"], cfg["target_cols"]], "active": cfg["active_mode"], "known_rows": cfg["known_rows"], "known_cols": cfg["known_cols"], "rows_edit": gg.panel.rows_edit.text(), "cols_edit": gg.panel.cols_edit.text()}
            shot(gg, "p1_unknown9_wizard_prefill.png")
            gg.reject(); pump(0.25)
            ed.reject(); pump(0.2)
        wr, box = run_flow(d, h)
        assert box["done"] and not box["err"], box
        assert wr is None and not leftovers()["editor"] and not leftovers()["gesture"], (wr, leftovers())
        assert "已取消接线选择" in d.message_label.text(), d.message_label.text()
        assert cfg_json(b1) == cfg0 and dev_count() == dev0 and record_dirs() == rec0 and preset_files() == pre0
        res = d.save_and_apply(); pump(0.2)
        assert not getattr(res, "ok", False)
        if d.isVisible(): d.reject()
        pump(0.15)
        return {**got, "wr": None, "no_silent_first_n": True, "board_unchanged": True}

    def case_f_parent_cancel():
        d = open_new("parentCancel9", 9, 9, "swipe")
        cfg0 = cfg_json(b1); frames0 = b1.frames_total; dev0 = dev_count(); rec0 = record_dirs(); pre0 = preset_files()
        def h(ed, g):
            assert g is not None and g.isVisible() and g.panel.state == GW.STATE_SETUP
            try:
                d.reject()
            except Exception:
                pass
            pump(0.2)
            ed2 = getattr(w, "_wiring_dialog", None)
            if ed2 is not None:
                try: ed2.reject()
                except Exception: pass
            g2 = getattr(w, "_gesture_dialog", None)
            if g2 is not None:
                try: g2.reject()
                except Exception: pass
            pump(0.25)
        wr, box = run_flow(d, h, require_gesture=True)
        assert box["done"] and not box["err"], box
        assert wr is None, ("parent cancel must yield no confirmed result", wr)
        assert not leftovers()["editor"] and not leftovers()["gesture"], leftovers()
        assert cfg_json(b1) == cfg0 and b1.frames_total == frames0, "parent cancel must not change board/config/frames"
        assert dev_count() == dev0 and record_dirs() == rec0 and preset_files() == pre0
        assert not d.isVisible(), "parent dialog must be closed after parent cancel"
        res = d.save_and_apply(); pump(0.2)
        assert not getattr(res, "ok", False), "parent-cancelled dialog must not save/apply"
        assert cfg_json(b1) == cfg0 and dev_count() == dev0
        return {"wr": None, "parent_closed": True, "board_unchanged": True}

    case("p1_swipe_setup_cancel_no_confirm_no_board_change", case_a_swipe_setup_cancel)
    case("p1_manual_cancel_close_no_result", case_a2_manual_cancel_close)
    case("p1_manual_9x9_independent_and_save", case_b_manual_9x9)
    case("p1_swipe_retry_then_verified_confirm_marks_swipe", case_c_swipe_retry_and_confirm)
    case("p1_known_9x9_subset_wizard_prefill_then_cancel", case_d_known_9x9_prefill)
    case("p1_unknown_9x9_subset_wizard_prefill_no_first_n", case_e_unknown_9x9_prefill)
    case("p1_parent_cancel_safe", case_f_parent_cancel)

    try:
        w._closed = True; w.timer.stop(); w.close(); pump(0.3)
    except Exception:
        pass
    try:
        e.shutdown()
    except Exception:
        pass
    passed = sum(1 for v in RES["cases"].values() if v.get("passed"))
    RES["passed"] = passed; RES["total"] = len(RES["cases"])
    RES["ok"] = bool(passed == len(RES["cases"]) and RES["cases"])
    try:
        (OUT / "result.json").write_text(json.dumps(RES, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    print("P1_REPAIR_REG" + ("_OK" if RES["ok"] else "_FAIL"), json.dumps({"passed": passed, "total": len(RES["cases"]), "failed": [k for k, v in RES["cases"].items() if not v.get("passed")]}, ensure_ascii=False), flush=True)
    return 0 if RES["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
