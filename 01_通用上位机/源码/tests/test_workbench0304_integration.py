"""ZH: 工作台交互与传感器库01 · 03/04 主窗口端到端集成：字号快捷键/首选项/重启、下拉与采集不变性，以及传感器库无板导入→删源→重启→应用→录制→v1/v2→两板→归档→回放与录制/回放锁、断连重连。
EN: Workbench interaction and sensor library 01 · 03/04 real MainWindow end-to-end integration: font shortcuts/preferences/restart, dropdowns and capture invariance, plus sensor library no-board import → source deleted → restart → apply → record → v1/v2 → two boards → archive → replay and recording/replay locks, disconnect/reconnect.
"""
from __future__ import annotations
import copy, json, os, sys, tempfile, time, traceback
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "集成"
SHOTS = OUT / "screenshots"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from PySide6.QtCore import QPoint, QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from arrayreader import calibration as C
from arrayreader import i18n as I18N
from arrayreader import recorder as REC
from arrayreader import sensor_library as SL
from arrayreader.engine import Engine
from arrayreader.i18n import tr
from arrayreader.ui import dropdowns as DD
from arrayreader.ui import font_scale as FS
from arrayreader.ui import mainwindow as UI
from arrayreader.ui import workbench_actions as WB

APP = QApplication.instance() or QApplication([])
RES = {}
REQUIRED_ROWS = [(100, 0.05), (10, 0.5), (2, 1)]
REQUIRED_POINTS = [(100000.0, 50.0), (10000.0, 500.0), (2000.0, 1000.0)]


def pump(sec=0.06):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.003)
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
        time.sleep(0.005)
    try:
        return bool(cond())
    except Exception:
        return False


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
        return detail
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc),
                     "trace": traceback.format_exc()[-6000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
        return None


def shot(widget, name):
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / name
    assert widget.grab().save(str(path)) and path.exists() and path.stat().st_size > 1000, "screenshot failed: " + name
    return str(path.relative_to(OUT))


def write_csv(path, rows=None, r_head="resistance_kΩ", p_head="pressure_MPa"):
    rows = rows or REQUIRED_ROWS
    lines = [f"{r_head},{p_head}"] + [f"{r},{p}" for r, p in rows]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return Path(path)


def make_window(qs, size=(1280, 800)):
    e = Engine()
    w = UI.MainWindow(qs, engine=e, auto_update_check=False, poll_update_close=False)
    w.resize(*size)
    w.show()
    pump(0.25)
    return w, e


def close_window(w, e):
    try:
        w._closed = True
        w.timer.stop()
        for panel in list(getattr(w, "_save_panels", {}).values()):
            try:
                panel.close()
            except Exception:
                pass
        try:
            w._close_recording_handle()
        except Exception:
            pass
        w.hide()
        e.shutdown()
    except Exception:
        pass
    try:
        w.deleteLater()
    except Exception:
        pass
    pump(0.12)


def case_font_shortcuts_preferences_and_restart():
    with tempfile.TemporaryDirectory(prefix="wb0304_font_") as td:
        root = Path(td)
        qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        qs.setValue("theme", "lavender")
        qs.setValue("ui/language", "zh-CN")
        qs.sync()
        w, e = make_window(qs)
        try:
            w.set_language("zh-CN", persist=False)
            w.activateWindow()
            w.menu_bar.setFocus()
            pump(0.15)
            assert w.font_scale == 100 and w.theme_id == "lavender"
            assert w.statusbar.height() == 24 and w.logbar.height() == 26, (w.statusbar.height(), w.logbar.height())
            assert w.side.maximumWidth() == 360, w.side.maximumWidth()
            base_qss = w.styleSheet()
            base_title = w.welcome_title.styleSheet()
            assert "22pt" in base_title, base_title
            seq = []
            for expected in (110, 120, 130, 140, 150):
                QTest.keyClick(w, Qt.Key_Equal, Qt.ControlModifier)
                pump(0.22)
                seq.append(w.font_scale)
                assert w.font_scale == expected, (expected, w.font_scale)
                assert str(w.settings.value(FS.SETTINGS_KEY)) == str(expected), (expected, w.settings.value(FS.SETTINGS_KEY))
            assert w.statusbar.height() == FS.scaled_px(24, 150) and w.logbar.height() == FS.scaled_px(26, 150)
            assert w.side.maximumWidth() == FS.scaled_px(360, 150)
            assert "33pt" in w.welcome_title.styleSheet(), w.welcome_title.styleSheet()
            QTest.keyClick(w, Qt.Key_Equal, Qt.ControlModifier)
            pump(0.15)
            assert w.font_scale == 150 and str(w.settings.value(FS.SETTINGS_KEY)) == "150"
            assert not WB.COMMANDS["view.font_increase"].enabled(w)
            for expected in (140, 130, 120, 110, 100, 90):
                QTest.keyClick(w, Qt.Key_Minus, Qt.ControlModifier)
                pump(0.22)
                assert w.font_scale == expected, (expected, w.font_scale)
                assert str(w.settings.value(FS.SETTINGS_KEY)) == str(expected)
            QTest.keyClick(w, Qt.Key_Minus, Qt.ControlModifier)
            pump(0.15)
            assert w.font_scale == 90 and str(w.settings.value(FS.SETTINGS_KEY)) == "90"
            assert w.statusbar.height() == FS.scaled_px(24, 90)
            QTest.keyClick(w, Qt.Key_0, Qt.ControlModifier)
            pump(0.3)
            assert w.font_scale == 100 and str(w.settings.value(FS.SETTINGS_KEY)) == "100"
            assert w.styleSheet() == base_qss, "QSS drift after 100->150->90->100"
            assert w.welcome_title.styleSheet() == base_title
            w._set_page(UI.PAGE_HELP)
            pump(0.12)
            w.help_search.setFocus()
            pump(0.08)
            assert w.help_search is w.focusWidget(), type(w.focusWidget()).__name__
            QTest.keyClick(w.help_search, Qt.Key_Equal, Qt.ControlModifier)
            pump(0.2)
            assert w.font_scale == 100 and str(w.settings.value(FS.SETTINGS_KEY)) == "100"
            w.activateWindow()
            w.menu_bar.setFocus()
            pump(0.1)
            dlg = WB.PreferencesDialog(w)
            dlg.show()
            pump(0.25)
            try:
                assert dlg.font_value.text() == "100%"
                assert dlg.font_minus.isEnabled() and dlg.font_plus.isEnabled() and not dlg.font_reset.isEnabled(), (dlg.font_minus.isEnabled(), dlg.font_plus.isEnabled(), dlg.font_reset.isEnabled())
                QTest.mouseClick(dlg.font_plus, Qt.LeftButton)
                pump(0.18)
                QTest.mouseClick(dlg.font_plus, Qt.LeftButton)
                pump(0.18)
                assert w.font_scale == 120 and dlg.font_value.text() == "120%", (w.font_scale, dlg.font_value.text())
                assert str(w.settings.value(FS.SETTINGS_KEY)) == "100"
                assert w.statusbar.height() == FS.scaled_px(24, 120)
                QTest.mouseClick(dlg.cancel_btn, Qt.LeftButton)
                pump(0.3)
                assert w.font_scale == 100 and str(w.settings.value(FS.SETTINGS_KEY)) == "100"
                assert not dlg.isVisible()
                assert w.styleSheet() == base_qss, "cancel did not restore exact 100% QSS"
            finally:
                dlg.deleteLater()
                pump(0.05)
            dlg2 = WB.PreferencesDialog(w)
            dlg2.show()
            pump(0.22)
            try:
                for _ in range(3):
                    QTest.mouseClick(dlg2.font_plus, Qt.LeftButton)
                    pump(0.14)
                assert w.font_scale == 130 and dlg2.font_value.text() == "130%"
                assert str(w.settings.value(FS.SETTINGS_KEY)) == "100", "preview must not write settings"
                QTest.mouseClick(dlg2.apply_btn, Qt.LeftButton)
                pump(0.3)
                assert w.font_scale == 130 and str(w.settings.value(FS.SETTINGS_KEY)) == "130"
                assert not dlg2.isVisible()
            finally:
                dlg2.deleteLater()
                pump(0.05)
            w.set_language("en-US", persist=True)
            pump(0.25)
            w._apply_theme("paper", persist=True)
            pump(0.25)
            assert w.font_scale == 130 and str(w.settings.value(FS.SETTINGS_KEY)) == "130"
            assert w.theme_id == "paper" and I18N.current_language() == "en-US", (w.theme_id, I18N.current_language())
            qss130 = w.styleSheet()
            title130 = w.welcome_title.styleSheet()
            assert w.statusbar.height() == FS.scaled_px(24, 130)
            shot(w, "03_font130_en_paper.png")
        finally:
            close_window(w, e)
        w2, e2 = make_window(qs)
        try:
            w2.set_language("en-US", persist=False)
            pump(0.2)
            assert w2.font_scale == 130 and w2.theme_id == "paper"
            assert I18N.current_language() == "en-US"
            assert str(w2.settings.value(FS.SETTINGS_KEY)) == "130"
            assert w2.statusbar.height() == FS.scaled_px(24, 130)
            assert w2.welcome_title.styleSheet() == title130
            assert w2.styleSheet() == qss130, "restart QSS differs from persisted 130% QSS"
            w2.activateWindow()
            w2.menu_bar.setFocus()
            pump(0.12)
            QTest.keyClick(w2, Qt.Key_0, Qt.ControlModifier)
            pump(0.3)
            assert w2.font_scale == 100 and str(w2.settings.value(FS.SETTINGS_KEY)) == "100"
            qss100 = w2.styleSheet()
        finally:
            close_window(w2, e2)
        w3, e3 = make_window(qs)
        try:
            w3.set_language("en-US", persist=False)
            pump(0.2)
            assert w3.font_scale == 100 and w3.statusbar.height() == 24
            assert w3.styleSheet() == qss100, "reset QSS does not survive restart"
            assert w3.welcome_title.styleSheet() == base_title
        finally:
            close_window(w3, e3)
        return {"shortcut_sequence": seq, "qss_no_drift": True, "editable_guard": True,
                "prefs_cancel_restores": True, "prefs_apply": 130, "restart_font": 130,
                "restart_theme": "paper", "restart_language": "en-US"}


def case_font_dropdowns_and_capture_invariance():
    with tempfile.TemporaryDirectory(prefix="wb0304_dd_") as td:
        qs = QSettings(str(Path(td) / "settings.ini"), QSettings.IniFormat)
        qs.setValue("theme", "lavender")
        qs.setValue("ui/language", "zh-CN")
        qs.sync()
        w, e = make_window(qs)
        try:
            w.set_language("zh-CN", persist=False)
            w._set_page(UI.PAGE_HEAT)
            pump(0.1)
            w._add_sim_preset("l1_usb1")
            assert wait_for(lambda: len(e.boards) == 1 and all(b.info for b in e.boards.values()), 6.0), "sim info timeout"
            b = next(iter(e.boards.values()))
            w._select_board(b.key)
            w._set_page(UI.PAGE_HEAT)
            w.refresh()
            pump(0.2)
            assert wait_for(lambda: w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled(), 3.0)
            QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
            assert wait_for(lambda: b.state == "capturing" and b.latest_codes is not None, 6.0), b.state
            pump(0.3)
            sess = b.session
            baseline = {"sid": sess.sid, "mhz": sess.mhz_req, "direction": sess.direction,
                        "rate_items": [w.rate_combo.itemData(i) for i in range(w.rate_combo.count())],
                        "rate_cur": w.rate_combo.currentData(), "dir_cur": w.dir_combo.currentData(),
                        "mode_cur": w.mode_combo.currentData()}
            frames0 = b.frames_total
            # ZH: 快捷键本身在用例 1 完整覆盖；这里直接设置同一字号路径，聚焦验证采集期间缩放不改变会话/速率/方向且采集不停。 EN: Shortcut keys are covered in case 1; set the same font path directly here to focus on capture invariance while scaling.
            w._set_font_scale(150, persist=True)
            pump(0.25)
            assert w.font_scale == 150 and str(w.settings.value(FS.SETTINGS_KEY)) == "150"
            assert b.state == "capturing" and b.session is sess and sess.active, (b.state, b.session is sess)
            assert sess.mhz_req == baseline["mhz"] and sess.direction == baseline["direction"] and sess.sid == baseline["sid"]
            assert [w.rate_combo.itemData(i) for i in range(w.rate_combo.count())] == baseline["rate_items"]
            assert w.rate_combo.currentData() == baseline["rate_cur"] and w.dir_combo.currentData() == baseline["dir_cur"]
            assert w.mode_combo.currentData() == baseline["mode_cur"]
            assert w.recording is None and w.demo is None
            assert wait_for(lambda: b.frames_total > frames0, 3.0), "capture stalled during font scaling"
            for combo in (w.rate_combo, w.dir_combo, w.mode_combo, w.hm_scale, w.log_filter):
                m = DD.measure_combo(combo, 150)
                assert m["gap_ok"] and m["text_arrow_gap"] >= 6, (combo.objectName(), m)
                assert not m["text_arrow_overlap"] and not m["current_clipped"], (combo.objectName(), m)
                assert m["popup_fits"], (combo.objectName(), m)
            w.rate_combo.showPopup()
            pump(0.15)
            view = w.rate_combo.view()
            assert view.isVisible() and view.model().rowCount() == w.rate_combo.count()
            fm = w.rate_combo.fontMetrics()
            rh = [view.visualRect(view.model().index(i, 0)).height() for i in range(w.rate_combo.count())]
            assert min(rh) >= fm.height(), (rh, fm.height())
            scr = QGuiApplication.primaryScreen().availableGeometry()
            top = view.mapToGlobal(QPoint(0, 0))
            assert top.y() >= scr.top() - 1 and top.y() + view.height() <= scr.bottom() + 1, (top.y(), view.height(), scr.bottom())
            w.rate_combo.hidePopup()
            pump(0.1)
            assert w.rate_combo.currentData() == baseline["rate_cur"]
            menus_report = {}
            for act in w.menu_bar.actions():
                menu = act.menu()
                if menu is None:
                    continue
                rep = DD.measure_menu(menu, 150)
                size = rep.get("actual_size") or [menu.width(), menu.height()]
                menus_report[act.text()] = {"fits": bool(rep.get("fits")), "clipped": int(rep.get("clipped_items", 0) or 0),
                                            "overlaps": int(rep.get("overlap_count", 0) or 0), "width": int(size[0])}
                assert not rep.get("overlap_count"), (act.text(), rep.get("overlaps"))
                assert not rep.get("clipped_items"), (act.text(), rep.get("clipped_items"), rep.get("preferred_width"))
            assert menus_report, "no menubar menus found"
            shot(w, "03_font150_capture_menus.png")
            w.resize(520, 380)
            pump(0.35)
            assert w.font_scale == 150 and b.state == "capturing" and b.session is sess
            w.dir_combo.showPopup()
            pump(0.15)
            v2 = w.dir_combo.view()
            assert v2.isVisible() and v2.model().rowCount() == w.dir_combo.count()
            top2 = v2.mapToGlobal(QPoint(0, 0))
            assert top2.x() >= scr.left() - 1 and top2.x() + v2.width() <= scr.right() + 1, (top2.x(), v2.width(), scr.width())
            assert top2.y() >= scr.top() - 1 and top2.y() + v2.height() <= scr.bottom() + 1
            w.dir_combo.hidePopup()
            pump(0.1)
            file_menu = w.menu_bar.actions()[0].menu()
            if file_menu is not None:
                file_menu.popup(QPoint(10, 10))
                pump(0.15)
                assert file_menu.geometry().left() >= scr.left() and file_menu.geometry().right() <= scr.right() + 1, file_menu.geometry().getRect()
                assert file_menu.width() <= 520, file_menu.width()
                file_menu.hide()
                pump(0.08)
            shot(w, "03_font150_520.png")
            assert b.state == "capturing" and b.session is sess
        finally:
            try:
                w._wb_stop_selected("sim")
            except Exception:
                pass
            close_window(w, e)
        return {"font": 150, "capture_invariant": True, "rate_items": baseline["rate_items"],
                "dropdown_real_popup": True, "menus": menus_report}


def case_sensor_library_end_to_end():
    with tempfile.TemporaryDirectory(prefix="wb0304_lib_") as td:
        root = Path(td)
        lib_root = root / "lib"
        saved_dir = root / "records"
        saved_dir.mkdir()
        qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        qs.setValue("theme", "lavender")
        qs.setValue("ui/language", "zh-CN")
        qs.sync()
        source_dir = root / "src"
        source_dir.mkdir()
        csv_path = write_csv(source_dir / "sample_a.csv")
        dev_name = "薄膜阵列 12×12 · 样片 A"
        real_default = SL.default_library_dir
        SL.default_library_dir = lambda: lib_root
        detail = {}
        try:
            w, e = make_window(qs)
            try:
                w.set_language("zh-CN", persist=False)
                w._set_page(UI.PAGE_CAL)
                pump(0.2)
                panel = w.sensor_library_panel
                lib = panel.library
                assert Path(lib.root) == lib_root, (lib.root, lib_root)
                assert lib.search_devices("", include_archived=True) == []
                assert tr("ui.sensor_lib.binding_no_board") in panel.binding_card.board_label.text(), panel.binding_card.board_label.text()
                dlg = panel.view.import_curve_dialog(csv_path)
                dlg.show()
                pump(0.18)
                dlg.name_edit.setText(dev_name)
                pump(0.1)
                res = dlg.save(apply=False, conflict_choice="new")
                pump(0.15)
                assert res.ok and res.status == "created", (res.status, res.message)
                did = res.device.device_id
                dlg.close()
                dlg.deleteLater()
                pump(0.1)
                found = lib.search_devices("样片 A")
                assert len(found) == 1 and found[0].device_id == did
                csv_path.unlink()
                source_dir.rmdir()
                assert not csv_path.exists()
                dev0 = lib.get_device(did)
                v1 = dev0.default_revision_id
                snap = lib.snapshot_for(did)
                assert snap["points"] == [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]], snap["points"]
                assert snap["device_name"] == dev_name and snap["version"] == "v1"
                assert not e.boards, "no board may be created by import"
                assert lib.references(did) == []
                shot(w, "04_library_import_no_board.png")
            finally:
                close_window(w, e)
            w2, e2 = make_window(qs)
            try:
                w2.set_language("zh-CN", persist=False)
                w2._set_page(UI.PAGE_CAL)
                pump(0.25)
                panel2 = w2.sensor_library_panel
                lib2 = panel2.library
                ctl2 = panel2.controller
                assert Path(lib2.root) == lib_root
                found = lib2.search_devices("样片 A")
                assert len(found) == 1 and found[0].device_id == did, found
                panel2.view.select_device(did)
                pump(0.15)
                w2._add_sim_preset("l1_usb1")
                assert wait_for(lambda: len(e2.boards) == 1 and all(b.info for b in e2.boards.values()), 6.0)
                b1 = next(iter(e2.boards.values()))
                w2._select_board(b1.key)
                w2._set_page(UI.PAGE_CAL)
                w2.refresh()
                pump(0.25)
                panel2.view.select_device(did)
                pump(0.15)
                assert tr("ui.sensor_lib.binding_unbound") in panel2.binding_card.binding_label.text()
                with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes) as questioned:
                    ar = panel2.view.apply_selected(b1.key)
                pump(0.2)
                assert ar.ok and ar.applied, (ar.ok, ar.message)
                assert questioned.call_count == 1, questioned.call_count
                snap1 = e2.calibrations.get(b1.key)
                assert snap1 and snap1["device_id"] == did and snap1["version"] == "v1", snap1
                assert snap1["device_name"] == dev_name and snap1["points"][0] == [100000.0, 50.0]
                assert snap1["source"] == "sample_a.csv"
                assert "v1" in w2.cal_summary.text() and "已绑定曲线" in w2.cal_summary.text(), w2.cal_summary.text()
                assert len(lib2.references(did)) == 1
                shot(w2, "04_library_bound_l1_v1.png")
                w2._set_page(UI.PAGE_HEAT)
                w2._select_board(b1.key)
                w2.refresh()
                pump(0.2)
                assert wait_for(lambda: w2.hm_sim_start_btn.isVisible() and w2.hm_sim_start_btn.isEnabled(), 3.0)
                QTest.mouseClick(w2.hm_sim_start_btn, Qt.LeftButton)
                assert wait_for(lambda: b1.state == "capturing" and b1.latest_codes is not None, 6.0), b1.state
                w2._toggle_record()
                pump(0.15)
                assert b1.recorder is not None
                pump(0.55)
                w2._toggle_record()
                assert wait_for(lambda: b1.recorder is None and bool(w2._save_panels), 5.0), (b1.recorder, list(w2._save_panels))
                panel_save = next(iter(w2._save_panels.values()))
                pump(0.15)
                panel_save.parent_edit.setText(str(saved_dir))
                panel_save.name_edit.setText("薄膜录制_v1")
                pump(0.15)
                assert panel_save.save_btn.isEnabled(), panel_save.status.text()
                shot(w2, "04_save_panel_v1.png")
                QTest.mouseClick(panel_save.save_btn, Qt.LeftButton)
                assert wait_for(lambda: w2._last_recording_save is not None and getattr(w2._last_recording_save, "ok", False), 8.0), getattr(w2._last_recording_save, "status", None)
                rec_path = Path(w2._last_recording_save.target_path)
                assert rec_path.is_dir() and (rec_path / "manifest.json").is_file()
                assert rec_path.parent == saved_dir, rec_path
                rec1 = REC.Recording(rec_path)
                assert rec1.n > 0 and rec1.manifest["calibration"]["version"] == "v1"
                assert rec1.manifest["calibration"]["device_name"] == dev_name
                recent = w2.recording_store.read_recent_index().entries
                assert len(recent) == 1 and Path(recent[0]["path"]) == rec_path, recent
                v2dev = lib2.add_revision(did, SL.make_revision([(100000.0, 60.0), (10000.0, 510.0), (2000.0, 1010.0)],
                                                             method="linear", direction="load", input_unit_r="kΩ",
                                                             input_unit_p="MPa", source_name="sample_b.csv",
                                                             display_version="v2"))
                v2 = v2dev.revision_by_display("v2").revision_id
                panel2.refresh(True)
                pump(0.2)
                panel2.view.select_device(did)
                pump(0.15)
                idx2 = panel2.view.revision_combo.findData(v2)
                assert idx2 >= 0
                panel2.view.revision_combo.setCurrentIndex(idx2)
                pump(0.15)
                assert panel2.view.current_revision().revision_id == v2
                ar2 = panel2.view.apply_selected(b1.key, confirm=False)
                pump(0.15)
                assert ar2.ok, ar2.message
                snap2 = e2.calibrations.get(b1.key)
                assert snap2["version"] == "v2" and snap2["method"] == "linear" and snap2["points"][0] == [100000.0, 60.0], snap2
                rec1b = REC.Recording(rec_path)
                assert rec1b.manifest["calibration"]["version"] == "v1" and rec1b.manifest["calibration"]["points"][0] == [100000.0, 50.0], "saved record calibration was mutated"
                w2._add_sim_preset("sim32")
                assert wait_for(lambda: len(e2.boards) == 2 and all(b.info for b in e2.boards.values()), 6.0)
                b2 = next(b for k, b in e2.boards.items() if k != b1.key)
                panel2.refresh(True)
                pump(0.2)
                panel2.view.select_device(did)
                pump(0.12)
                idx1 = panel2.view.revision_combo.findData(v1)
                assert idx1 >= 0
                panel2.view.revision_combo.setCurrentIndex(idx1)
                pump(0.15)
                assert panel2.view.current_revision().revision_id == v1
                ar3 = panel2.view.apply_selected(b2.key, confirm=False)
                pump(0.15)
                assert ar3.ok, ar3.message
                snap_b2 = e2.calibrations.get(b2.key)
                assert snap_b2["version"] == "v1" and snap_b2["device_id"] == did
                assert e2.calibrations[b1.key]["version"] == "v2" and e2.calibrations[b2.key]["version"] == "v1"
                assert e2.calibrations[b1.key]["points"][0] == [100000.0, 60.0] and snap_b2["points"][0] == [100000.0, 50.0]
                e2.calibrations[b1.key]["points"][0][1] = 999.0
                assert e2.calibrations[b2.key]["points"][0][1] == 50.0 and lib2.snapshot_for(did, v1)["points"][0][1] == 50.0
                e2.calibrations[b1.key]["points"][0][1] = 60.0
                refs = lib2.references(did)
                assert len(refs) == 2, refs
                w2._set_page(UI.PAGE_CAL)
                w2._select_board(b2.key)
                w2.refresh()
                pump(0.2)
                panel2.binding_card.refresh()
                pump(0.1)
                shot(w2, "04_two_boards_v1_v2.png")
                archived = lib2.archive_device(did)
                assert archived.archived
                ctl2.reload_library()
                panel2.refresh(True)
                pump(0.2)
                assert e2.calibrations[b1.key]["version"] == "v2" and e2.calibrations[b2.key]["version"] == "v1"
                assert len(lib2.references(did)) == 2
                try:
                    lib2.delete_device(did, confirm=True)
                    raise AssertionError("referenced archived device deletion must be refused")
                except SL.DeviceReferencedError:
                    pass
                assert lib2.get_device(did) is not None
                w2._select_board(b1.key)
                w2._set_page(UI.PAGE_HEAT)
                w2.refresh()
                pump(0.15)
                w2._wb_stop_selected("sim")
                assert wait_for(lambda: b1.state == "idle" and not (b1.session and b1.session.active), 6.0), b1.state
                w2._set_page(UI.PAGE_REC)
                pump(0.2)
                w2._refresh_recent_records()
                pump(0.12)
                item = None
                for i in range(w2.rec_list.count()):
                    it = w2.rec_list.item(i)
                    payload = it.data(Qt.UserRole)
                    if isinstance(payload, (list, tuple)) and len(payload) == 2 and payload[0] == "recent" and Path(str(payload[1])) == rec_path:
                        item = it
                        break
                assert item is not None, [w2.rec_list.item(i).text() for i in range(w2.rec_list.count())]
                w2._recent_record_activated(item)
                pump(0.25)
                assert w2.recording is not None and Path(w2.recording.path) == rec_path, w2.recording
                rs = w2._active_calibration_snapshot()
                assert rs and rs["version"] == "v1" and rs["device_name"] == dev_name, rs
                assert "v1" in w2.cal_summary.text(), w2.cal_summary.text()
                w2._set_page(UI.PAGE_CAL)
                pump(0.15)
                shot(w2, "04_replay_old_v1_after_archive.png")
                detail = {"device_id": did, "v1": v1, "v2": v2, "record_path": str(rec_path),
                          "record_frames": rec1.n, "recent": 1, "references": len(refs),
                          "archived": True, "replay_version": rs["version"], "source_deleted": True}
            finally:
                close_window(w2, e2)
        finally:
            SL.default_library_dir = real_default
        return detail


def case_locks_reconnect_and_legacy_guard():
    with tempfile.TemporaryDirectory(prefix="wb0304_lock_") as td:
        root = Path(td)
        lib_root = root / "lib"
        qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
        qs.setValue("theme", "lavender")
        qs.setValue("ui/language", "zh-CN")
        qs.sync()
        real_default = SL.default_library_dir
        SL.default_library_dir = lambda: lib_root
        try:
            w, e = make_window(qs)
            try:
                w.set_language("zh-CN", persist=False)
                w._set_page(UI.PAGE_CAL)
                pump(0.2)
                panel = w.sensor_library_panel
                ctl = panel.controller
                card = panel.binding_card
                lib = panel.library
                csv0 = write_csv(root / "legacy_src.csv")
                curve0 = C.parse_calibration(csv0).curve
                sr = ctl.save_curve(curve0, "锁定样片", notify=False)
                assert sr.ok and sr.device is not None and sr.revision is not None, (sr.status, sr.message)
                did = sr.device.device_id
                v1 = sr.device.default_revision_id
                dev_v2 = lib.add_revision(did, SL.make_revision([(100000.0, 70.0), (10000.0, 520.0), (2000.0, 1020.0)],
                                                             method="pchip", direction="load", input_unit_r="kΩ",
                                                             input_unit_p="MPa", source_name="v2.csv", display_version="v2"))
                v2 = dev_v2.revision_by_display("v2").revision_id
                w._add_sim_preset("l1_usb1")
                assert wait_for(lambda: len(e.boards) == 1 and all(b.info for b in e.boards.values()), 6.0)
                b1 = next(iter(e.boards.values()))
                w._add_sim_preset("sim32")
                assert wait_for(lambda: len(e.boards) == 2 and all(b.info for b in e.boards.values()), 6.0)
                b2 = next(b for k, b in e.boards.items() if k != b1.key)
                w._select_board(b1.key)
                w._set_page(UI.PAGE_CAL)
                w.refresh()
                pump(0.25)
                panel.view.select_device(did)
                pump(0.12)
                panel.refresh(True)
                panel.view.select_device(did)
                pump(0.12)
                idx1 = panel.view.revision_combo.findData(v1)
                assert idx1 >= 0
                panel.view.revision_combo.setCurrentIndex(idx1)
                pump(0.12)
                ar0 = panel.view.apply_selected(b1.key, confirm=False)
                assert ar0.ok and e.calibrations[b1.key]["version"] == "v1", ar0.message
                before = copy.deepcopy(e.calibrations[b1.key])
                w._set_page(UI.PAGE_HEAT)
                w._select_board(b1.key)
                w.refresh()
                pump(0.2)
                assert wait_for(lambda: w.hm_sim_start_btn.isVisible() and w.hm_sim_start_btn.isEnabled(), 3.0)
                QTest.mouseClick(w.hm_sim_start_btn, Qt.LeftButton)
                assert wait_for(lambda: b1.state == "capturing" and b1.latest_codes is not None, 6.0), b1.state
                w._toggle_record()
                pump(0.15)
                assert b1.recorder is not None
                w._set_page(UI.PAGE_CAL)
                w.refresh()
                pump(0.25)
                assert card.lock_label.isVisible() and "录制" in card.lock_label.text(), card.lock_label.text()
                assert not card.unbind_btn.isEnabled()
                res_locked = ctl.apply(did, v2, b1.key, confirm=False, notify=False)
                assert not res_locked.ok and res_locked.message and e.calibrations[b1.key] == before, res_locked
                unb = ctl.unbind(b1.key, confirm=False, notify=False)
                assert not unb.get("ok") and e.calibrations[b1.key] == before, unb
                res_b2 = ctl.apply(did, v2, b2.key, confirm=False, notify=False)
                assert res_b2.ok and e.calibrations[b2.key]["version"] == "v2", res_b2.message
                csv2 = write_csv(root / "legacy_other.csv", [(100000, 80), (10000, 530), (2000, 1030)],
                                 r_head="resistance_ohm", p_head="pressure_kPa")
                assert w._import_calibration_path(csv2) is False and e.calibrations[b1.key] == before
                assert tr("ui.sensor_lib.lock_recording") in w.cal_msg.text(), w.cal_msg.text()
                w._clear_curve()
                assert e.calibrations[b1.key] == before
                w.cal_method.setCurrentIndex(w.cal_method.findData("linear"))
                pump(0.1)
                assert e.calibrations[b1.key]["method"] == "pchip", e.calibrations[b1.key]
                w._set_page(UI.PAGE_HEAT)
                w.refresh()
                pump(0.15)
                w._toggle_record()
                assert wait_for(lambda: b1.recorder is None and bool(w._save_panels), 5.0)
                sp = next(iter(w._save_panels.values()))
                pump(0.12)
                saved = root / "saved"
                saved.mkdir(exist_ok=True)
                sp.parent_edit.setText(str(saved))
                sp.name_edit.setText("锁测试_v1")
                pump(0.1)
                QTest.mouseClick(sp.save_btn, Qt.LeftButton)
                assert wait_for(lambda: w._last_recording_save is not None and getattr(w._last_recording_save, "ok", False), 8.0)
                rec_path = Path(w._last_recording_save.target_path)
                assert wait_for(lambda: not w._save_panels, 2.0)
                w._select_board(b1.key)
                w._set_page(UI.PAGE_HEAT)
                w.refresh()
                pump(0.12)
                w._wb_stop_selected("sim")
                assert wait_for(lambda: b1.state == "idle" and not (b1.session and b1.session.active), 6.0), b1.state
                w._set_page(UI.PAGE_CAL)
                w.refresh()
                pump(0.25)
                assert not card.lock_label.isVisible()
                idx2 = panel.view.revision_combo.findData(v2)
                assert idx2 >= 0
                panel.view.revision_combo.setCurrentIndex(idx2)
                pump(0.15)
                ar1 = panel.view.apply_selected(b1.key, confirm=False)
                assert ar1.ok and e.calibrations[b1.key]["version"] == "v2", ar1.message
                w._load_recording(rec_path)
                pump(0.25)
                assert w.recording is not None
                w._select_board(b1.key)
                w._set_page(UI.PAGE_CAL)
                w.refresh()
                pump(0.25)
                assert card.lock_label.isVisible() and "回放" in card.lock_label.text(), card.lock_label.text()
                assert not card.unbind_btn.isEnabled()
                replay_before = copy.deepcopy(e.calibrations[b1.key])
                res_replay = ctl.apply(did, v2, b1.key, confirm=False, notify=False)
                assert not res_replay.ok and e.calibrations[b1.key] == replay_before, res_replay
                assert w._import_calibration_path(csv2) is False and e.calibrations[b1.key] == replay_before
                assert tr("ui.sensor_lib.lock_replay") in w.cal_msg.text(), w.cal_msg.text()
                w._clear_curve()
                assert e.calibrations[b1.key] == replay_before
                w._exit_replay()
                pump(0.25)
                assert w.recording is None
                w._select_board(b1.key)
                w._set_page(UI.PAGE_CAL)
                w.refresh()
                pump(0.25)
                assert not card.lock_label.isVisible()
                ar2 = panel.view.apply_selected(b1.key, confirm=False)
                assert ar2.ok and e.calibrations[b1.key]["version"] == "v2", ar2.message
                assert w._boards_disconnect(b2.key) is True
                assert wait_for(lambda: b2.key not in e.boards, 3.0)
                w._select_board(b1.key)
                w._set_page(UI.PAGE_CAL)
                panel.refresh(True)
                pump(0.25)
                targets = [t.key for t in ctl.targets()]
                assert b2.key not in targets and b1.key in targets, targets
                gone = ctl.apply(did, v2, b2.key, confirm=False, notify=False)
                assert not gone.ok, gone
                assert len(lib.references(did)) >= 1
                w._add_sim_preset("sim32")
                assert wait_for(lambda: len(e.boards) == 2 and all(b.info for b in e.boards.values()), 6.0)
                b3 = next(b for k, b in e.boards.items() if k != b1.key)
                w._select_board(b3.key)
                w._set_page(UI.PAGE_CAL)
                panel.refresh(True)
                pump(0.3)
                reconnect = {"old_key": b2.key, "new_key": b3.key, "same_key": b3.key == b2.key,
                             "engine_binding_present": bool(e.calibrations.get(b3.key)),
                             "last_used_visible": bool(card.last_used_label.isVisible()),
                             "follow_enabled": bool(card.follow_btn.isEnabled())}
                if card.last_used_label.isVisible() and card.follow_btn.isEnabled():
                    with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
                        fr = card.follow_last_used()
                    pump(0.2)
                    assert fr is not None and fr.ok, getattr(fr, "message", None)
                    reconnect["confirmed_last_used"] = True
                else:
                    panel.view.select_device(did)
                    pump(0.12)
                    i1 = panel.view.revision_combo.findData(v1)
                    assert i1 >= 0
                    panel.view.revision_combo.setCurrentIndex(i1)
                    pump(0.15)
                    ar3 = panel.view.apply_selected(b3.key, confirm=False)
                    pump(0.15)
                    assert ar3.ok, ar3.message
                    reconnect["explicit_apply"] = True
                assert e.calibrations.get(b3.key) is not None
                assert e.calibrations.get(b1.key) is not None
                assert w._boards_disconnect(b3.key) is True
                w._select_board(b1.key)
                w._set_page(UI.PAGE_CAL)
                w.refresh()
                pump(0.2)
                shot(w, "04_locks_and_reconnect.png")
                return {"record_path": str(rec_path), "recording_lock": True, "replay_lock": True,
                        "legacy_guards": True, "idle_board_editable": True, "reconnect": reconnect}
            finally:
                close_window(w, e)
        finally:
            SL.default_library_dir = real_default


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    tests = [
        ("font_shortcuts_preferences_and_restart", case_font_shortcuts_preferences_and_restart),
        ("font_dropdowns_and_capture_invariance", case_font_dropdowns_and_capture_invariance),
        ("sensor_library_end_to_end", case_sensor_library_end_to_end),
        ("locks_reconnect_and_legacy_guard", case_locks_reconnect_and_legacy_guard),
    ]
    for name, fn in tests:
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "integration_0304_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
