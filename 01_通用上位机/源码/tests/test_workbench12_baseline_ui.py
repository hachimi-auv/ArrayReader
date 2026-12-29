"""ZH: 12 复修 · 内阻（逐行列线阻）与无载（R₀ 基线/临时调零/撤销/另存/恢复）完整用户路径验收。
    覆盖：真实 SensorLibrary + ProfileSessionManager + MemoryProfileHost 的线阻/R0/tare API；
    离屏真实对话框（逐行列编辑、另存/恢复/撤销基线、临时调零/撤销、显式无压确认、状态与说明）；
    压力不扣 20Ω、R0 不相减、tare 仅派生压力；录制/回放/CSV 冻结与标注；原子失败回滚、录制锁定、
    旧 12 套件 19/19 与旧 04 23/23 回归（另见同证据目录 _regression）。
    EN: 12 rework · full user-path acceptance for line resistance and zero-load (R₀ baseline / temporary tare /
    undo / save / restore). Covers real SensorLibrary + ProfileSessionManager + MemoryProfileHost APIs and
    offscreen real dialog (per-line editing, baseline save/restore/remove, tare/undo, explicit no-pressure
    confirmation, status/notes); pressure never deducts 20 Ω, R₀ never subtracted, tare affects derived
    pressure only; recording/replay/CSV freeze and annotation; atomic rollback, recording lock; old 12 suite
    19/19 and old 04 23/23 regressions in _regression.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import platform
import struct
import sys
import tempfile
import time
import traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
DEFAULT_OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "主验收01" / "复修01" / "12_线阻与调零"
OUT = DEFAULT_OUT
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from PySide6 import __version__ as PYSIDE_VERSION
from PySide6.QtGui import QFont
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QWidget

from arrayreader import calibration as C
from arrayreader import csv_export as CSVX
from arrayreader import i18n as I18N
from arrayreader import recorder as REC
from arrayreader import sensor_library as SL
from arrayreader import sensor_profiles as SP
from arrayreader.protocol import DATA as P_DATA, Frame
from arrayreader.ui import profile_baseline_dialog as BD
from arrayreader.ui import sensor_profile_ui as UI

import test_workbench12_profile as OLD

APP = QApplication.instance() or QApplication([])
RES: dict = {}
CASES: list = []
WIDGETS: list = []


def case(name):
    def deco(fn):
        CASES.append((name, fn))
        return fn
    return deco


def pump(sec=0.06):
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.004)
    APP.processEvents()


def track(w):
    WIDGETS.append(w)
    return w


def close_tracked():
    for w in list(WIDGETS):
        try:
            w.close()
        except Exception:
            pass
    pump(0.04)
    for w in list(WIDGETS):
        try:
            w.deleteLater()
        except Exception:
            pass
    WIDGETS.clear()
    pump(0.02)


def shot(widget, name):
    d = Path(OUT) / "screenshots"
    d.mkdir(parents=True, exist_ok=True)
    p = d / name
    ok = widget.grab().save(str(p))
    assert ok and p.exists() and p.stat().st_size > 800, "screenshot failed: " + name
    return name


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


def setup(tmpdir: Path, *, fixed: bool = False):
    "ZH: 真实库 + MemoryProfileHost + 应用 S01 的隔离会话。 EN: Isolated session with real library + MemoryProfileHost + applied S01."""
    lib = SL.SensorLibrary(tmpdir / "lib")
    s = OLD.seed_library(lib)
    A = OLD.make_board("boardA", "A1B2", "A 板")
    host = SP.MemoryProfileHost([A])
    host.set_raw_frame("boardA", OLD.raw_frames())
    mgr = SP.ProfileSessionManager(lib, host)
    mgr.sync_connections()
    out = mgr.apply_combo("boardA", s["s01"].device_id, s["c01"]["combo_id"], set_fixed=fixed)
    assert out.ok, (out.code, out.message)
    mgr.drain_events()
    return lib, s, A, host, mgr


def setup_ui(tmpdir: Path, *, fixed: bool = False, apply: bool = True):
    """ZH: 对话框验收：面板控制器自己的 manager 负责应用（与真实用户路径一致，不另建第二个 manager）。 EN: Dialog acceptance: the panel controller's own manager applies the profile (same as the real user path; no second manager)."""
    lib = SL.SensorLibrary(tmpdir / "lib")
    s = OLD.seed_library(lib)
    A = OLD.make_board("boardA", "A1B2", "A 板")
    host = SP.MemoryProfileHost([A])
    host.set_raw_frame("boardA", OLD.raw_frames())
    panel = track(UI.SensorProfilePanel(lib, host, auto_sync=False))
    panel.resize(820, 640)
    panel.show()
    panel.sync()
    pump(0.08)
    mgr = panel.controller.manager
    if apply:
        out = mgr.apply_combo("boardA", s["s01"].device_id, s["c01"]["combo_id"], set_fixed=fixed)
        assert out.ok, (out.code, out.message)
        mgr.drain_events()
        panel.refresh()
        pump(0.05)
    else:
        mgr.unbind("boardA")
        panel.refresh()
        pump(0.05)
    dlg = track(BD.ProfileBaselineDialog(panel.controller))
    dlg.show()
    pump(0.12)
    return lib, s, A, host, mgr, panel, dlg


# =========================================================================== API cases
@case("line_resistance_api_edit_and_no_compensation")
def case_line_resistance_api_edit_and_no_compensation():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12b_line_") as td:
        lib, s, A, host, mgr = setup(Path(td), fixed=True)
        s01 = s["s01"]
        dev0 = lib.get_device(s01.device_id)
        old_zl = copy.deepcopy(dev0.zero_load)
        old_curve = copy.deepcopy(mgr.frozen_snapshot_for("boardA")["curve"]["points"])
        raw0 = copy.deepcopy(A.raw_frame)
        codes0 = copy.deepcopy(A.raw_codes)
        cmds0 = list(host.commands)
        scope = SL.board_scope("L1", "A1B2", simulated=True)
        fx0 = copy.deepcopy(lib.get_fixed(scope))
        p0 = host.pressure_at("boardA", 1, 1)
        assert abs(p0[0] - 500.0) < 1e-6 and abs(p0[1] - 10000.0) < 1e-9, p0
        rows_entries = [{"line": 1, "ohm": 20.0, "method": "4-wire", "terminals": "FPC2 pin5"},
                        {"line": 2, "ohm": 0.0}, {"line": 3, "ohm": 25.5}]
        cols_entries = [{"line": 1, "ohm": 20.0, "method": "multimeter", "terminals": "FPC1 pin1"},
                        {"line": 12, "ohm": 18.0}]
        out = mgr.update_line_resistances("boardA", rows=rows_entries, cols=cols_entries,
                                          method="4-wire", terminals="FPC1/FPC2",
                                          source="bench_20261229.txt", note="manual per-line measurement")
        assert out.ok and out.applied, (out.code, out.message)
        assert "line_resistances_updated" in [e.get("type") for e in mgr.drain_events()]
        dev = lib.get_device(s01.device_id)
        lr = dev.line_resistances
        assert lr["state"] == "recorded" and [e["line"] for e in lr["rows"]] == [1, 2, 3]
        assert lr["rows"][0]["method"] == "4-wire" and lr["rows"][0]["terminals"] == "FPC2 pin5"
        assert lr["rows"][1]["ohm"] == 0.0 and lr["rows"][1]["method"] == "4-wire"  # measured 0 Ω distinct from unknown
        assert [e["line"] for e in lr["cols"]] == [1, 12] and lr["cols"][0]["method"] == "multimeter"
        assert lr["cols"][0]["ohm"] == 20.0 and lr["cols"][1]["ohm"] == 18.0
        assert lr["method"] == "4-wire" and lr["terminals"] == "FPC1/FPC2" and lr["source"] == "bench_20261229.txt"
        assert lr["measured_utc"] and "manual per-line" in lr["note"]
        snap = mgr.frozen_snapshot_for("boardA")
        assert snap["line_resistances"] == lr and snap["calibration"]["line_resistances"] == lr
        assert snap["compensation"]["enabled"] is False and snap["compensation"]["active"] is False
        assert snap["derived"]["line_resistance_applied"] is False
        assert snap["semantics"]["line_resistance"] == "recorded_only_unless_validated_model"
        assert snap["zero_load"] == old_zl and snap["curve"]["points"] == old_curve
        p1 = host.pressure_at("boardA", 1, 1)
        assert abs(p1[0] - 500.0) < 1e-6 and abs(p1[1] - 10000.0) < 1e-9, p1  # 20 Ω line R never deducted
        assert A.raw_frame == raw0 and A.raw_codes == codes0 and host.commands == cmds0
        summary = SP.snapshot_summary(snap)
        assert summary["line_resistances"]["row_count"] == 3 and summary["line_resistances"]["col_count"] == 2
        assert summary["line_resistances"]["applied"] is False and summary["line_resistances"]["unit"] == "Ω"
        assert summary["line_resistances"]["rows"][0]["ohm"] == 20.0
        assert summary["compensation"]["enabled"] is False and summary["zero_load"]["state"] == "recorded"
        # fixed authorization fingerprint refreshed to the new full profile version (same board/sample)
        fx = lib.get_fixed(scope)
        assert fx is not None and fx["fingerprint"]["profile"]["device_digest"] == SL.device_content_digest(dev)
        assert fx["fingerprint"]["profile"]["device_digest"] != fx0["fingerprint"]["profile"]["device_digest"]
        assert "自动沿用" in mgr.status_for("boardA").text() and mgr.status_for("boardA").mode == "fixed_auto"
        assert lib.get_profile_active(scope)["combo_id"] == s["c01"]["combo_id"]
        # invalid line data rejected without touching library/snapshot/pressure
        for bad in ({"rows": [{"line": 13, "ohm": 20.0}]}, {"rows": [{"line": 1, "ohm": -1.0}]},
                    {"cols": [{"line": 0, "ohm": 2.0}]}, {"rows": [{"line": 1, "ohm": 20.0}, {"line": 1, "ohm": 21.0}]}):
            b = mgr.update_line_resistances("boardA", **bad)
            assert not b.ok and b.code == "invalid_line_resistance", (bad, b.code, b.message)
        assert lib.get_device(s01.device_id).line_resistances == lr
        assert mgr.frozen_snapshot_for("boardA")["line_resistances"] == lr
        # only measured lines are stored; unknown lines stay absent; method falls back to global
        out2 = mgr.update_line_resistances("boardA", rows={1: 30.0}, cols={2: 40.0}, method="2-wire", terminals="T1")
        assert out2.ok
        lr2 = lib.get_device(s01.device_id).line_resistances
        assert [e["line"] for e in lr2["rows"]] == [1] and [e["line"] for e in lr2["cols"]] == [2]
        assert lr2["rows"][0]["ohm"] == 30.0 and lr2["rows"][0]["method"] == "2-wire" and lr2["rows"][0]["terminals"] == "T1"
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # clear -> unknown; pressure unchanged; summary says unknown
        out3 = mgr.clear_line_resistances("boardA")
        assert out3.ok and lib.get_device(s01.device_id).line_resistances == {}
        snap3 = mgr.frozen_snapshot_for("boardA")
        assert snap3["line_resistances"] == {} and snap3["semantics"]["line_resistance"] == "recorded_only_unless_validated_model"
        assert SP.snapshot_summary(snap3)["line_resistances"]["state"] == "unknown"
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # injected host apply failure -> library rolled back, snapshot unchanged, pressure unchanged
        host.fail_next_apply = True
        fail = mgr.update_line_resistances("boardA", rows={1: 20.0})
        assert not fail.ok and fail.code == "apply_failed" and "injected" in fail.message
        assert lib.get_device(s01.device_id).line_resistances == {}
        assert mgr.frozen_snapshot_for("boardA")["line_resistances"] == {}
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # recording lock: active edits blocked, library/snapshot untouched
        A.recording = True
        locked = mgr.update_line_resistances("boardA", rows={1: 20.0})
        A.recording = False
        assert not locked.ok and locked.code == "recording_locked" and "录制" in locked.message
        assert lib.get_device(s01.device_id).line_resistances == {}
        # no active sample after unbind -> clear refusal
        assert mgr.unbind("boardA").ok
        no_prof = mgr.update_line_resistances("boardA", rows={1: 20.0})
        assert not no_prof.ok and no_prof.code == "no_active_profile"
        return {"line_rows": [1, 2, 3], "line_cols": [1, 12], "measured_zero_kept": True,
                "pressure_before": p0[0], "pressure_after": p1[0], "raw_resistance": p1[1],
                "compensation_enabled": False, "fixed_refreshed": True, "invalid_rejected": True,
                "clear_ok": True, "atomic_rollback": True, "recording_locked": True, "no_profile_refused": True}


@case("zero_load_baseline_api_save_restore_remove")
def case_zero_load_baseline_api_save_restore_remove():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12b_r0_") as td:
        lib, s, A, host, mgr = setup(Path(td), fixed=True)
        s01 = s["s01"]
        scope = SL.board_scope("L1", "A1B2", simulated=True)
        raw0 = copy.deepcopy(A.raw_frame)
        p0 = host.pressure_at("boardA", 1, 1)
        assert abs(p0[0] - 500.0) < 1e-6 and abs(p0[1] - 10000.0) < 1e-9, p0
        dev0 = lib.get_device(s01.device_id)
        old_vid = dev0.zero_load["active_version_id"]
        assert dev0.zero_load["state"] == "recorded" and len(dev0.zero_load["versions"]) == 1
        # explicit no-pressure required
        noex = mgr.save_zero_load_baseline("boardA", range_ohm=[90000, 110000])
        assert not noex.ok and noex.code == "explicit_required"
        assert len(lib.get_device(s01.device_id).zero_load["versions"]) == 1
        # save manual range baseline (append + activate)
        out = mgr.save_zero_load_baseline("boardA", range_ohm=[80000, 120000], explicit_no_pressure=True,
                                          label="20C range", applicability="20-25C, mounted")
        assert out.ok, (out.code, out.message)
        assert "zero_load_baseline_saved" in [e.get("type") for e in mgr.drain_events()]
        dev1 = lib.get_device(s01.device_id)
        versions = dev1.zero_load["versions"]
        assert len(versions) == 2 and versions[0]["version_id"] == old_vid  # old version kept, not overwritten
        v_range = versions[-1]
        assert v_range["version_id"] == dev1.zero_load["active_version_id"]
        assert v_range["range_ohm"] == [80000.0, 120000.0] and v_range["explicit"] is True
        assert v_range["units"] == "Ω" and v_range["auto_subtract"] is False
        assert v_range["applicability"] == "20-25C, mounted" and v_range["label"] == "20C range"
        snap = mgr.frozen_snapshot_for("boardA")
        assert snap["zero_load"] == dev1.zero_load and snap["calibration"]["zero_load"] == dev1.zero_load
        p1 = host.pressure_at("boardA", 1, 1)
        assert abs(p1[0] - 500.0) < 1e-6 and abs(p1[1] - 10000.0) < 1e-9, p1  # R0 never subtracted / no pressure change
        assert A.raw_frame == raw0
        summary = SP.snapshot_summary(snap)["zero_load"]
        assert summary["state"] == "recorded" and summary["version_count"] == 2
        assert summary["active_label"] == "20C range" and summary["active_source"] == "explicit_no_pressure_acquisition"
        assert summary["auto_subtract"] is False and summary["range_ohm"] == [80000.0, 120000.0]
        fx = lib.get_fixed(scope)
        assert fx is not None and fx["fingerprint"]["profile"]["device_digest"] == SL.device_content_digest(dev1)
        assert "自动沿用" in mgr.status_for("boardA").text()
        # preview + save per-point baseline from current frame with explicit no-load confirmation
        raw_bad = copy.deepcopy(OLD.raw_frames())
        raw_bad[5][5] = -5.0  # S01 mapping board(6,6) -> sensor(6,6): invalid/overrange point
        host.set_raw_frame("boardA", raw_bad)
        sample = mgr.capture_zero_load_sample("boardA")
        assert sample["ok"] and sample["valid_count"] == 143 and sample["invalid_count"] == 1
        assert sample["overrange"] is True and len(sample["baseline"]) == 143
        assert sample["range_ohm"][0] > 0 and sample["range_ohm"][1] == 10000.0
        assert not any(e["sensor_row"] == 6 and e["sensor_col"] == 6 for e in sample["baseline"])
        out_frame = mgr.save_zero_load_baseline("boardA", from_current_frame=True, explicit_no_pressure=True,
                                                label="frame baseline", applicability="no load")
        assert out_frame.ok, (out_frame.code, out_frame.message)
        dev2 = lib.get_device(s01.device_id)
        v_frame = dev2.zero_load["versions"][-1]
        assert v_frame["version_id"] == dev2.zero_load["active_version_id"]
        assert len(v_frame["baseline"]) == 143 and v_frame["overrange"] is True
        assert v_frame["range_ohm"] == sample["range_ohm"]
        assert "143" in v_frame["note"] and "1" in v_frame["note"]
        assert v_frame["source"] == "explicit_current_frame_baseline"
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6  # R0 not subtracted even with baseline data
        # save manual per-point baseline without activating (old active stays)
        out_pt = mgr.save_zero_load_baseline(
            "boardA", explicit_no_pressure=True, activate=False, label="point baseline",
            baseline=[{"sensor_row": 1, "sensor_col": 1, "r_ohm": 100000.0, "r_min": 95000.0, "r_max": 105000.0}])
        assert out_pt.ok
        dev3 = lib.get_device(s01.device_id)
        assert len(dev3.zero_load["versions"]) == 4 and dev3.zero_load["active_version_id"] == v_frame["version_id"]
        # restore previously saved version (old bench baseline) -> active id changes, pressure unchanged
        restored = mgr.restore_zero_load_baseline("boardA", old_vid)
        assert restored.ok and "zero_load_baseline_restored" in [e.get("type") for e in mgr.drain_events()]
        dev4 = lib.get_device(s01.device_id)
        assert dev4.zero_load["active_version_id"] == old_vid and len(dev4.zero_load["versions"]) == 4
        assert mgr.frozen_snapshot_for("boardA")["zero_load"]["active_version_id"] == old_vid
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # restore missing -> error; library untouched
        miss = mgr.restore_zero_load_baseline("boardA", "z-missing")
        assert not miss.ok and miss.code == "version_missing"
        # remove non-active version; remove active -> fallback; remove all -> unknown
        out_rm = mgr.remove_zero_load_baseline("boardA", out_pt.snapshot["zero_load"]["versions"][-1]["version_id"])
        assert out_rm.ok and len(lib.get_device(s01.device_id).zero_load["versions"]) == 3
        assert lib.get_device(s01.device_id).zero_load["active_version_id"] == old_vid
        out_rm_active = mgr.remove_zero_load_baseline("boardA", old_vid)
        assert out_rm_active.ok
        dev5 = lib.get_device(s01.device_id)
        assert len(dev5.zero_load["versions"]) == 2 and dev5.zero_load["active_version_id"] != old_vid
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # atomic rollback on host apply failure
        host.fail_next_apply = True
        fail = mgr.save_zero_load_baseline("boardA", range_ohm=[1, 2], explicit_no_pressure=True, label="should fail")
        assert not fail.ok and fail.code == "apply_failed"
        dev6 = lib.get_device(s01.device_id)
        assert len(dev6.zero_load["versions"]) == 2  # rolled back, no orphan version
        assert mgr.frozen_snapshot_for("boardA")["zero_load"] == dev6.zero_load
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # recording lock
        A.recording = True
        locked = mgr.save_zero_load_baseline("boardA", range_ohm=[3, 4], explicit_no_pressure=True)
        A.recording = False
        assert not locked.ok and locked.code == "recording_locked"
        assert len(lib.get_device(s01.device_id).zero_load["versions"]) == 2
        # remove remaining versions -> unknown state; pressure still 500
        for vid in [v["version_id"] for v in dev6.zero_load["versions"]]:
            rm = mgr.remove_zero_load_baseline("boardA", vid)
            assert rm.ok
        dev7 = lib.get_device(s01.device_id)
        assert dev7.zero_load == {} and mgr.frozen_snapshot_for("boardA")["zero_load"] == {}
        assert SP.snapshot_summary(mgr.frozen_snapshot_for("boardA"))["zero_load"]["state"] == "unknown"
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # no active sample after unbind
        assert mgr.unbind("boardA").ok
        no_prof = mgr.save_zero_load_baseline("boardA", range_ohm=[5, 6], explicit_no_pressure=True)
        assert not no_prof.ok and no_prof.code == "no_active_profile"
        return {"versions": [1, 2, 4], "manual_range_saved": True, "frame_baseline_points": 143,
                "invalid_marked": True, "restored_version": old_vid, "removed_to_unknown": True,
                "pressure_unchanged": True, "auto_subtract": False, "atomic_rollback": True, "recording_locked": True}


@case("temporary_tare_api_derived_only_and_frozen_replay")
def case_temporary_tare_api_derived_only_and_frozen_replay():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12b_tare_") as td:
        root = Path(td)
        lib, s, A, host, mgr = setup(root)
        s01 = s["s01"]
        raw0 = copy.deepcopy(A.raw_frame)
        curve0 = copy.deepcopy(mgr.frozen_snapshot_for("boardA")["curve"]["points"])
        lr0 = copy.deepcopy(lib.get_device(s01.device_id).line_resistances)
        zl0 = copy.deepcopy(lib.get_device(s01.device_id).zero_load)
        snap0 = mgr.frozen_snapshot_for("boardA")
        assert snap0["tare"]["active"] is False and snap0["derived"]["tare_active"] is False
        p11 = host.pressure_at("boardA", 1, 1)
        p1212 = host.pressure_at("boardA", 12, 12)
        assert abs(p11[0] - 500.0) < 1e-6 and abs(p1212[0] - 1000.0) < 1e-6, (p11, p1212)
        # explicit no-pressure confirmation required; invalid manual offset rejected
        noex = mgr.apply_temporary_tare("boardA", mode="current")
        assert not noex.ok and noex.code == "explicit_required"
        bad = mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="manual")
        assert not bad.ok and bad.code == "invalid_offset"
        assert host.pressure_at("boardA", 1, 1)[0] == 500.0
        # capture current-frame tare: per-point pressure offsets; derived pressure becomes 0, raw/curve/R0/line R unchanged
        out = mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="current", label="bench tare")
        assert out.ok, (out.code, out.message)
        assert "temporary_tare" in [e.get("type") for e in mgr.drain_events()]
        snap = out.snapshot
        tare = snap["tare"]
        assert tare["active"] is True and tare["mode"] == "current_frame" and tare["explicit_no_pressure"] is True
        assert tare["applied_to"] == "derived_pressure_only" and tare["raw_resistance_unmodified"] is True
        assert tare["writes_device"] is False and tare["line_resistance_subtracted"] is False and tare["zero_load_touched"] is False
        assert tare["pressure_offset_kpa"] == 0.0 and len(tare["point_offsets_kpa"]) == 3
        assert tare["point_offsets_kpa"]["R1C1"] == 500.0 and tare["point_offsets_kpa"]["R12C12"] == 1000.0
        assert tare["invalid_count"] == 141 and tare["median_pressure_offset_kpa"] == 500.0
        assert tare["baseline_ohm"]["R1C1"] == 10000.0 and tare["baseline_ohm"]["R12C12"] == 2000.0
        assert snap["calibration"]["tare"] == tare and snap["curve"]["tare"] == tare
        assert snap["derived"]["tare_active"] is True and snap["derived"]["tare_point_count"] == 3
        assert snap["derived"]["tare_pressure_offset_kpa"] == 0.0 and snap["derived"]["tare_ohm"] == 10000.0
        assert "derived_pressure_only" in snap["semantics"]["tare"] and snap["semantics"]["zero_load_auto_subtract"] is False
        assert snap["curve"]["points"] == curve0 and snap["zero_load"] == zl0 and snap["line_resistances"] == lr0
        assert A.raw_frame == raw0 and host.resistance_at("boardA", 1, 1) == 10000.0
        assert host.pressure_at("boardA", 1, 1) == (0.0, 10000.0, "")
        assert host.pressure_at("boardA", 12, 12) == (0.0, 2000.0, "")
        assert host.pressure_at("boardA", 2, 2)[0] is None  # no curve pressure at that point -> stays None, no fake zero
        assert host.current_pressures("boardA")[(1, 1)] == (500.0, 10000.0, "")  # un-tared preview
        assert abs(SP.snapshot_pressure(snap, 10000.0, point=(1, 1))[0]) < 1e-6
        assert abs(SP.snapshot_pressure(snap, 10000.0, point=(1, 1), apply_tare=False)[0] - 500.0) < 1e-6
        assert host.commands == [] and lib.get_device(s01.device_id).zero_load == zl0  # no device/auto-zero/R0 writes
        summary = SP.snapshot_summary(snap)["tare"]
        assert summary["active"] is True and summary["mode"] == "current_frame" and summary["point_offset_count"] == 3
        assert summary["applied_to"] == "derived_pressure_only" and summary["writes_device"] is False
        assert summary["csv_pressure_columns"] == "curve_only_not_tare_adjusted"
        assert "frozen" in summary["frozen_note"].lower()
        # manual offset tare: global pressure offset 50 kPa -> 450 / 950; raw R unchanged
        out_man = mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="manual", pressure_offset_kpa=50.0,
                                           label="manual 50")
        assert out_man.ok and out_man.snapshot["tare"]["mode"] == "manual"
        assert out_man.snapshot["tare"]["pressure_offset_kpa"] == 50.0 and out_man.snapshot["tare"]["point_offsets_kpa"] == {}
        assert host.pressure_at("boardA", 1, 1) == (450.0, 10000.0, "")
        assert host.pressure_at("boardA", 12, 12) == (950.0, 2000.0, "")
        assert A.raw_frame == raw0
        # undo restores un-tared derived pressure; idempotent second undo
        undone = mgr.undo_temporary_tare("boardA")
        assert undone.ok and undone.code == "tare_undone"
        assert "temporary_tare_undone" in [e.get("type") for e in mgr.drain_events()]
        assert host.pressure_at("boardA", 1, 1) == (500.0, 10000.0, "")
        assert host.pressure_at("boardA", 12, 12) == (1000.0, 2000.0, "")
        snap_undone = mgr.frozen_snapshot_for("boardA")
        assert snap_undone["tare"]["active"] is False and snap_undone["derived"]["tare_active"] is False
        assert snap_undone["calibration"]["tare"]["active"] is False
        assert SP.snapshot_summary(snap_undone)["tare"]["active"] is False
        again = mgr.undo_temporary_tare("boardA")
        assert again.ok and again.code == "no_tare" and host.pressure_at("boardA", 1, 1)[0] == 500.0
        # ---- recording freeze: snapshot at capture start carries tare; later changes/undo never alter the frozen copy
        assert mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="current", label="frozen tare").ok
        provider = mgr.recording_snapshot_provider()
        frozen = provider("boardA")["sensor_profile"]
        assert frozen["tare"]["active"] is True and frozen["tare"]["mode"] == "current_frame"
        assert frozen["profile"]["content_digest"] and frozen["combo"]["combo_id"] == s["c01"]["combo_id"]
        frozen_digest = SP.snapshot_digest(frozen)
        rec_dir = root / "rec_tare"
        ctx = {"app_version": "test-12b", "board": {"key": "boardA", "model": 1, "uid_hex": "A1B2", "source": "sim", "board_id": "L1"},
               "session": {"sid": 9, "boot": 1, "mode": 2, "single": False, "mhz_req": 100000, "mhz_ack": 100000, "direction": "FWD"},
               "info_by_role": {}, "calibration": copy.deepcopy(frozen["calibration"]),
               "components": {"sensor_profile": copy.deepcopy(frozen), "board_id": "L1"}}
        writer = REC.RecordingWriter(rec_dir, ctx)
        payload = struct.pack("<144H", *([1000] * 144))
        for i in range(2):
            writer.add_frame(Frame(P_DATA, sid=9, seq=i, us=i * 10000, payload=payload), 1_000_000 + i, 1_700_000_000_000_000_000 + i * 10_000_000)
        writer.close("test done")
        manifest = json.loads((rec_dir / "manifest.json").read_text(encoding="utf-8"))
        cal = manifest["calibration"]
        assert manifest["status"] == "complete" and manifest["counts"]["frames"] == 2
        assert cal["tare"]["active"] is True and cal["tare"]["point_offsets_kpa"]["R1C1"] == 500.0
        assert cal["points"] == [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]]
        assert manifest["components"]["sensor_profile"]["tare"]["active"] is True
        assert SP.snapshot_digest(manifest["components"]["sensor_profile"]) == frozen_digest
        # replay from manifest calibration only (no live board/library needed): tare reapplied; pressure 0 at R1C1
        replay_snap = SP.snapshot_from_calibration(cal, host.board_targets()[0])
        assert replay_snap["tare"]["active"] is True and replay_snap["legacy"] is True
        assert abs(SP.snapshot_pressure(replay_snap, 10000.0, point=(1, 1))[0]) < 1e-6
        pm = CSVX.PressureModel(cal)
        assert pm.present and pm.summary["version"] == "v2"
        pm_text = list(pm.text)
        # change live tare after capture: undo, then manual 25 -> 475; frozen manifest/replay must stay unchanged
        assert mgr.undo_temporary_tare("boardA").ok and host.pressure_at("boardA", 1, 1)[0] == 500.0
        assert mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="manual", pressure_offset_kpa=25.0).ok
        assert host.pressure_at("boardA", 1, 1)[0] == 475.0
        assert SP.snapshot_digest(frozen) == frozen_digest
        manifest2 = json.loads((rec_dir / "manifest.json").read_text(encoding="utf-8"))
        assert manifest2["calibration"] == cal and manifest2["components"]["sensor_profile"] == manifest["components"]["sensor_profile"]
        assert abs(SP.snapshot_pressure(replay_snap, 10000.0, point=(1, 1))[0]) < 1e-6
        assert CSVX.PressureModel(cal).text == pm_text
        assert SP.snapshot_pressure(frozen, 10000.0, point=(1, 1))[0] == 0.0
        assert SP.snapshot_summary(frozen)["tare"]["active"] is True
        # atomic failure while tare active: host apply failure -> snapshot/tare unchanged (still manual 25)
        before = mgr.frozen_snapshot_for("boardA")
        host.fail_next_apply = True
        fail = mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="manual", pressure_offset_kpa=10.0)
        assert not fail.ok and fail.code == "apply_failed"
        after = mgr.frozen_snapshot_for("boardA")
        assert after["tare"]["pressure_offset_kpa"] == 25.0 and host.pressure_at("boardA", 1, 1)[0] == 475.0
        # recording lock for tare and undo
        A.recording = True
        locked = mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="manual", pressure_offset_kpa=5.0)
        locked_undo = mgr.undo_temporary_tare("boardA")
        A.recording = False
        assert not locked.ok and locked.code == "recording_locked" and not locked_undo.ok and locked_undo.code == "recording_locked"
        assert mgr.frozen_snapshot_for("boardA")["tare"]["pressure_offset_kpa"] == 25.0
        # resistance-only (no curve): tare not available; switching sample clears tare
        assert mgr.apply_combo("boardA", s["s02"].device_id, s["c02"]["combo_id"]).ok
        assert mgr.frozen_snapshot_for("boardA")["tare"]["active"] is False
        no_curve = mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="manual", pressure_offset_kpa=10.0)
        assert not no_curve.ok and no_curve.code == "no_curve_for_tare"
        assert host.pressure_at("boardA", 1, 1)[0] is None
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        assert host.pressure_at("boardA", 1, 1)[0] == 500.0  # re-applying profile starts un-tared, never auto-zeroed
        assert mgr.frozen_snapshot_for("boardA")["tare"]["active"] is False
        return {"tare_current_points": 3, "derived_499_0": True, "manual_offset_50": [450.0, 950.0],
                "undo_restores": [500.0, 1000.0], "raw_resistance_unchanged": True, "zero_load_unchanged": True,
                "frozen_snapshot_digest": frozen_digest, "manifest_tare_annotated": True,
                "replay_pressure_with_frozen_tare": 0.0, "post_capture_changes_ignored": True,
                "atomic_rollback": True, "recording_locked": True, "no_curve_refused": True,
                "reapply_not_auto_zeroed": True}


@case("ui_line_resistance_per_row_col_edit")
def case_ui_line_resistance_per_row_col_edit():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12b_ui_line_") as td:
        lib, s, A, host, mgr, panel, dlg = setup_ui(Path(td))
        s01 = s["s01"]
        raw0 = copy.deepcopy(A.raw_frame)
        assert dlg.objectName() == "profileBaselineDialog"
        assert dlg.windowTitle() == "线阻、R₀ 基线与临时调零", dlg.windowTitle()
        assert dlg.tabs.count() == 3 and dlg.tabs.tabText(0) == "逐行列线阻" and dlg.tabs.tabText(2) == "临时调零 (tare)"
        assert dlg.tabs.isTabEnabled(0) and dlg.tabs.isTabEnabled(1) and dlg.tabs.isTabEnabled(2)
        assert "S01" in dlg.board_label.text() and "样片 A" in dlg.board_label.text() and "12×12" in dlg.board_label.text()
        assert "曲线 v2" in dlg.board_label.text(), dlg.board_label.text()
        assert "不参与压力换算" in dlg.policy_label.text() and "不会扣 20 Ω" in dlg.policy_label.text()
        assert "临时调零只影响派生压力" in dlg.policy_label.text() and "冻结并标注" in dlg.policy_label.text()
        # per row/col tables populated from the sample (seed has 12+12 lines recorded at 20 Ω)
        assert dlg.rows_table.rowCount() == 12 and dlg.cols_table.rowCount() == 12
        assert dlg.rows_table.objectName() == "lineRowsTable" and dlg.cols_table.objectName() == "lineColsTable"
        assert "已记录 12 行 / 12 列" in dlg.line_state_label.text()
        assert dlg.line_subtabs.tabText(0) == "行线（R1…RN）" and dlg.line_subtabs.tabText(1) == "列线（C1…CN）"
        # edit individually: row1=20 with per-line method/terminals, row2=0.0 (measured zero), row3=unknown; col1=10.5
        dlg.set_line_value("rows", 1, 20.0, method="4-wire", terminals="FPC2 pin5")
        dlg.set_line_value("rows", 2, 0.0)
        dlg.set_line_value("rows", 3, measured=False)
        dlg.set_line_value("cols", 1, 10.5, method="multimeter", terminals="FPC1 pin1")
        vals = dlg.line_values()
        assert vals["rows"][1]["ohm"] == 20.0 and vals["rows"][2]["ohm"] == 0.0 and 3 not in vals["rows"]
        assert vals["cols"][1]["ohm"] == 10.5 and len(vals["cols"]) == 12
        dlg.line_method_edit.setText("4-wire")
        dlg.line_source_edit.setText("ui_bench.txt")
        dlg.line_note_edit.setText("edited in dialog")
        assert dlg.save_line_btn.objectName() == "saveLineResistancesButton"
        shot(dlg, "10_baseline_line_zh.png")
        dlg.save_line_btn.click()
        pump(0.15)
        out = dlg.last_outcome
        assert out is not None and out.ok, (out and out.code, out and out.message)
        dev = lib.get_device(s01.device_id)
        lr = dev.line_resistances
        assert lr["state"] == "recorded" and [e["line"] for e in lr["rows"]] == list(range(1, 13))[:2] + list(range(4, 13))
        assert lr["rows"][0]["ohm"] == 20.0 and lr["rows"][0]["method"] == "4-wire" and lr["rows"][0]["terminals"] == "FPC2 pin5"
        assert lr["rows"][1]["ohm"] == 0.0 and lr["rows"][1]["method"] == "4-wire"  # measured 0 Ω, global method fallback
        assert 3 not in [e["line"] for e in lr["rows"]]  # unknown omitted, never stored as 0 Ω
        assert lr["cols"][0]["line"] == 1 and lr["cols"][0]["ohm"] == 10.5 and lr["cols"][0]["method"] == "multimeter"
        assert lr["cols"][0]["terminals"] == "FPC1 pin1" and len(lr["cols"]) == 12
        assert lr["source"] == "ui_bench.txt" and lr["note"] == "edited in dialog" and lr["measured_utc"]
        assert "已保存线阻：11 行 / 12 列" in dlg.line_save_status.text(), dlg.line_save_status.text()
        assert "仅记录" in dlg.message_label.text() and "未补偿" in dlg.message_label.text(), dlg.message_label.text()
        # snapshot + pressure + raw frame: 20 Ω line R and 0 Ω are recorded only, never deducted
        snap = mgr.frozen_snapshot_for("boardA")
        assert snap["line_resistances"]["rows"][0]["ohm"] == 20.0 and snap["compensation"]["enabled"] is False
        assert snap["derived"]["line_resistance_applied"] is False
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6 and abs(host.pressure_at("boardA", 1, 1)[1] - 10000.0) < 1e-9
        assert A.raw_frame == raw0 and host.commands == []
        assert "S01" in panel.selector.summary_btn.text() and panel.chip.label.text() != ""  # existing panel still consistent
        # clear record via UI -> unknown; pressure unchanged
        dlg.clear_line_btn.click()
        pump(0.12)
        out_clear = dlg.last_outcome
        assert out_clear is not None and out_clear.ok
        assert lib.get_device(s01.device_id).line_resistances == {}
        assert "未记录" in dlg.line_state_label.text() and dlg.line_save_status.objectName() == "lineSaveStatusLabel"
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # fill-all-20 shortcut + save -> every row/col recorded; still pressure 500 (no deduction)
        dlg.fill20_btn.click()
        pump(0.06)
        vals20 = dlg.line_values()
        assert len(vals20["rows"]) == 12 and len(vals20["cols"]) == 12 and vals20["rows"][1]["ohm"] == 20.0
        dlg.save_line_btn.click()
        pump(0.12)
        assert dlg.last_outcome.ok and len(lib.get_device(s01.device_id).line_resistances["rows"]) == 12
        assert len(lib.get_device(s01.device_id).line_resistances["cols"]) == 12
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        assert abs(host.pressure_at("boardA", 12, 12)[0] - 1000.0) < 1e-6
        # host apply failure -> message, library and dialog/snapshot rolled back to previous 12x20 record
        before_doc = copy.deepcopy(lib.get_device(s01.device_id).line_resistances)
        dlg.set_line_value("rows", 1, 33.0)
        host.fail_next_apply = True
        dlg.save_line_btn.click()
        pump(0.12)
        assert dlg.last_outcome is not None and not dlg.last_outcome.ok and dlg.last_outcome.code == "apply_failed"
        assert "失败" in dlg.message_label.text() or "failed" in dlg.message_label.text().lower()
        assert lib.get_device(s01.device_id).line_resistances == before_doc
        assert mgr.frozen_snapshot_for("boardA")["line_resistances"] == before_doc
        # recording lock: save refused, library/snapshot unchanged
        A.recording = True
        dlg.save_line_btn.click()
        pump(0.1)
        A.recording = False
        assert dlg.last_outcome is not None and not dlg.last_outcome.ok and dlg.last_outcome.code == "recording_locked"
        assert "录制" in dlg.message_label.text()
        assert lib.get_device(s01.device_id).line_resistances == before_doc
        # no active sample -> dialog disables edits and explains; opening via helper button works
        assert mgr.unbind("boardA").ok
        panel.refresh()
        pump(0.08)
        dlg2 = track(BD.ProfileBaselineDialog(panel.controller))
        dlg2.show()
        pump(0.12)
        assert not dlg2.tabs.isTabEnabled(0) and not dlg2.tabs.isTabEnabled(1) and not dlg2.tabs.isTabEnabled(2)
        assert "未应用样片" in dlg2.board_label.text() or "未应用样片" in dlg2.line_state_label.text()
        assert not dlg2.save_line_btn.isEnabled()
        shot(dlg2, "11_baseline_no_sample_zh.png")
        btn = BD.make_baseline_button(panel.controller, panel)
        assert btn.objectName() == "openProfileBaselineButton"
        track(btn)
        btn.click()
        pump(0.12)
        assert hasattr(btn, "_baseline_dialog") and btn._baseline_dialog.isVisible()
        track(btn._baseline_dialog)
        act = BD.make_baseline_action(panel.controller, panel)
        assert act.objectName() == "actionOpenProfileBaseline"
        act.trigger()
        pump(0.1)
        assert hasattr(panel, "_baseline_dialog") and panel._baseline_dialog.isVisible()
        track(panel._baseline_dialog)
        return {"tabs": 3, "rows": 12, "cols": 12, "saved_rows": 11, "measured_zero_distinct": True,
                "pressure": 500.0, "raw_resistance": 10000.0, "compensation": False, "clear_ok": True,
                "fill20_all_recorded": True, "atomic_failure_rollback": True, "recording_locked": True,
                "no_sample_disabled": True, "button_and_action_open": True,
                "screenshots": ["10_baseline_line_zh.png", "11_baseline_no_sample_zh.png"]}


@case("ui_zero_load_baseline_save_restore_remove")
def case_ui_zero_load_baseline_save_restore_remove():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12b_ui_r0_") as td:
        lib, s, A, host, mgr, panel, dlg = setup_ui(Path(td))
        s01 = s["s01"]
        assert dlg.baseline_table.rowCount() == 1
        old_vid = lib.get_device(s01.device_id).zero_load["active_version_id"]
        assert "已记录 1 个版本" in dlg.baseline_state_label.text() and "bench" in dlg.baseline_state_label.text()
        # preview current frame (read-only)
        dlg.baseline_preview_btn.click()
        pump(0.1)
        assert "144 个有效点" in dlg.baseline_preview_label.text() and "1001–10000 Ω" in dlg.baseline_preview_label.text()
        # explicit no-pressure checkbox is required
        dlg.baseline_min_spin.setValue(90000.0)
        dlg.baseline_max_spin.setValue(110000.0)
        dlg.baseline_label_edit.setText("manual range UI")
        dlg.baseline_applicability_edit.setText("20-25C, mounted")
        assert dlg.baseline_explicit_check.isChecked() is False
        dlg.save_baseline_btn.click()
        pump(0.1)
        assert dlg.last_outcome is not None and not dlg.last_outcome.ok and dlg.last_outcome.code == "explicit_required"
        assert "确认" in dlg.message_label.text() and dlg.baseline_table.rowCount() == 1
        assert len(lib.get_device(s01.device_id).zero_load["versions"]) == 1
        # confirm and save manual range baseline -> appended + activated
        dlg.baseline_explicit_check.setChecked(True)
        dlg.save_baseline_btn.click()
        pump(0.15)
        assert dlg.last_outcome is not None and dlg.last_outcome.ok, (dlg.last_outcome and dlg.last_outcome.code)
        dev = lib.get_device(s01.device_id)
        assert len(dev.zero_load["versions"]) == 2 and dlg.baseline_table.rowCount() == 2
        v_range = dev.zero_load["versions"][-1]
        assert v_range["range_ohm"] == [90000.0, 110000.0] and v_range["label"] == "manual range UI"
        assert v_range["applicability"] == "20-25C, mounted" and v_range["explicit"] is True
        assert dev.zero_load["active_version_id"] == v_range["version_id"]
        assert "已记录 2 个版本" in dlg.baseline_state_label.text() and "manual range UI" in dlg.baseline_state_label.text()
        assert "manual range UI" in dlg.baseline_save_status.text() and "2 个版本" in dlg.baseline_save_status.text()
        assert dlg.baseline_table.item(1, 5).text() == "当前"
        # R₀ not used in pressure: still 500 at raw 10000 Ω, raw frame unchanged
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        assert abs(host.pressure_at("boardA", 1, 1)[1] - 10000.0) < 1e-9
        dlg.tabs.setCurrentIndex(1)
        pump(0.08)
        shot(dlg, "12_baseline_r0_zh.png")
        # invalid manual range is rejected inline
        bad_range = dlg.save_baseline_range(1000.0, 100.0, explicit=True)
        assert bad_range is None and "范围无效" in dlg.message_label.text()
        assert dlg.baseline_table.rowCount() == 2
        # capture from current frame with one invalid/over-range point: preview + save new per-point version
        raw_bad = copy.deepcopy(OLD.raw_frames())
        raw_bad[5][5] = -5.0  # S01 board(6,6)->sensor(6,6) invalid
        host.set_raw_frame("boardA", raw_bad)
        dlg.baseline_from_frame_check.setChecked(True)
        pump(0.06)
        assert not dlg.baseline_min_spin.isEnabled() and not dlg.baseline_max_spin.isEnabled()
        dlg.baseline_preview_btn.click()
        pump(0.1)
        assert "143 个有效点" in dlg.baseline_preview_label.text() and "1 个无效/超量程点" in dlg.baseline_preview_label.text()
        dlg.baseline_label_edit.setText("frame baseline UI")
        dlg.save_baseline_btn.click()
        pump(0.15)
        assert dlg.last_outcome is not None and dlg.last_outcome.ok, (dlg.last_outcome and dlg.last_outcome.code)
        dev2 = lib.get_device(s01.device_id)
        v_frame = dev2.zero_load["versions"][-1]
        assert len(dev2.zero_load["versions"]) == 3 and dlg.baseline_table.rowCount() == 3
        assert len(v_frame["baseline"]) == 143 and v_frame["overrange"] is True and v_frame["label"] == "frame baseline UI"
        assert "143 点逐点基线" in dlg.baseline_table.item(2, 3).text(), dlg.baseline_table.item(2, 3).text()
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6  # R0 baseline never subtracted
        assert A.raw_frame == raw_bad
        # restore old baseline by selecting row and clicking restore
        assert dlg.select_baseline_version(old_vid)
        dlg.restore_baseline_btn.click()
        pump(0.15)
        assert dlg.last_outcome is not None and dlg.last_outcome.ok
        dev3 = lib.get_device(s01.device_id)
        assert dev3.zero_load["active_version_id"] == old_vid and len(dev3.zero_load["versions"]) == 3
        assert "bench" in dlg.baseline_state_label.text()
        assert "已恢复" in dlg.message_label.text()
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        # remove the per-point frame version (non-active) via UI; active/old stays; then remove active -> fallback
        assert dlg.select_baseline_version(v_frame["version_id"])
        dlg.remove_baseline_btn.click()
        pump(0.12)
        assert dlg.last_outcome is not None and dlg.last_outcome.ok
        assert len(lib.get_device(s01.device_id).zero_load["versions"]) == 2 and dlg.baseline_table.rowCount() == 2
        assert lib.get_device(s01.device_id).zero_load["active_version_id"] == old_vid
        assert abs(host.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        return {"manual_range_saved": True, "explicit_required": True, "frame_points": 143, "overrange_marked": True,
                "restored": old_vid, "removed": True, "pressure": 500.0, "raw_unchanged": True,
                "screenshots": ["12_baseline_r0_zh.png"]}


@case("ui_temporary_tare_apply_undo_and_status")
def case_ui_temporary_tare_apply_undo_and_status():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12b_ui_tare_") as td:
        lib, s, A, host, mgr, panel, dlg = setup_ui(Path(td))
        s01 = s["s01"]
        raw0 = copy.deepcopy(A.raw_frame)
        zl0 = copy.deepcopy(lib.get_device(s01.device_id).zero_load)
        lr0 = copy.deepcopy(lib.get_device(s01.device_id).line_resistances)
        assert dlg.tabs.isTabEnabled(2) and dlg.tare_current_radio.isChecked()
        assert "未启用" in dlg.tare_state_label.text() and "派生压力 = 曲线压力" in dlg.tare_state_label.text()
        # preview current frame (read-only, no tare yet)
        dlg.tare_preview_btn.click()
        pump(0.1)
        assert "3 个有效点" in dlg.tare_preview_label.text() and "141 个无效点" in dlg.tare_preview_label.text()
        assert "500–1000 kPa" in dlg.tare_preview_label.text() and "中位 500 kPa" in dlg.tare_preview_label.text()
        assert dlg.tare_explicit_check.isChecked() is False
        assert host.pressure_at("boardA", 1, 1) == (500.0, 10000.0, "")
        # explicit confirmation required
        dlg.apply_tare_btn.click()
        pump(0.1)
        assert dlg.last_outcome is not None and not dlg.last_outcome.ok and dlg.last_outcome.code == "explicit_required"
        assert "确认" in dlg.message_label.text() and host.pressure_at("boardA", 1, 1)[0] == 500.0
        # confirm + apply current-frame tare -> derived pressure 0 at valid points; raw/line R/R0/curve untouched
        dlg.tare_explicit_check.setChecked(True)
        dlg.tare_label_edit.setText("dialog bench tare")
        dlg.apply_tare_btn.click()
        pump(0.15)
        assert dlg.last_outcome is not None and dlg.last_outcome.ok, (dlg.last_outcome and dlg.last_outcome.code, dlg.last_outcome and dlg.last_outcome.message)
        assert host.pressure_at("boardA", 1, 1) == (0.0, 10000.0, "")
        assert host.pressure_at("boardA", 12, 12) == (0.0, 2000.0, "")
        assert host.pressure_at("boardA", 2, 2)[0] is None
        assert A.raw_frame == raw0 and host.resistance_at("boardA", 1, 1) == 10000.0
        assert lib.get_device(s01.device_id).zero_load == zl0 and lib.get_device(s01.device_id).line_resistances == lr0
        assert host.commands == []
        assert "当前帧逐点" in dlg.tare_state_label.text() and "3 个偏移" in dlg.tare_state_label.text()
        assert "中位偏移 500 kPa" in dlg.tare_state_label.text() and "仅影响派生压力" in dlg.tare_state_label.text()
        assert "冻结并标注" in dlg.tare_save_status.text() and "不写设备" in dlg.tare_save_status.text()
        assert "仅影响派生压力" in dlg.message_label.text() and "不写 R₀" in dlg.message_label.text()
        assert dlg.undo_tare_btn.isEnabled()
        snap = mgr.frozen_snapshot_for("boardA")
        assert snap["tare"]["active"] is True and snap["tare"]["point_offsets_kpa"]["R1C1"] == 500.0
        assert snap["calibration"]["tare"]["active"] is True
        assert snap["curve"]["points"] == [[100000.0, 50.0], [10000.0, 500.0], [2000.0, 1000.0]]
        assert "冻结并标注" in dlg.policy_label.text()
        dlg.tabs.setCurrentIndex(2)
        pump(0.08)
        shot(dlg, "13_baseline_tare_zh.png")
        # manual offset mode: 50 kPa -> 450/950; then undo -> 500/1000
        dlg.tare_manual_radio.setChecked(True)
        pump(0.06)
        assert dlg.tare_offset_spin.isEnabled() and not dlg.tare_preview_btn.isEnabled()
        dlg.tare_offset_spin.setValue(50.0)
        dlg.apply_tare_btn.click()
        pump(0.15)
        assert dlg.last_outcome is not None and dlg.last_outcome.ok
        assert host.pressure_at("boardA", 1, 1) == (450.0, 10000.0, "")
        assert host.pressure_at("boardA", 12, 12) == (950.0, 2000.0, "")
        assert "手动偏移 50 kPa" in dlg.tare_state_label.text(), dlg.tare_state_label.text()
        assert A.raw_frame == raw0
        pump(0.06)
        shot(dlg, "14_baseline_tare_manual_zh.png")
        dlg.undo_tare_btn.click()
        pump(0.15)
        assert dlg.last_outcome is not None and dlg.last_outcome.ok and dlg.last_outcome.code == "tare_undone"
        assert host.pressure_at("boardA", 1, 1) == (500.0, 10000.0, "")
        assert host.pressure_at("boardA", 12, 12) == (1000.0, 2000.0, "")
        assert "未启用" in dlg.tare_state_label.text() and not dlg.undo_tare_btn.isEnabled()
        assert "已撤销临时调零" in dlg.message_label.text()
        assert A.raw_frame == raw0 and lib.get_device(s01.device_id).zero_load == zl0
        # recording lock: apply/undo refused while recording; status unchanged
        dlg.tare_current_radio.setChecked(True)
        pump(0.05)
        A.recording = True
        dlg.apply_tare_btn.click()
        pump(0.1)
        A.recording = False
        assert dlg.last_outcome is not None and not dlg.last_outcome.ok and dlg.last_outcome.code == "recording_locked"
        assert "录制" in dlg.message_label.text() and host.pressure_at("boardA", 1, 1)[0] == 500.0
        assert "未启用" in dlg.tare_state_label.text()
        # resistance-only sample: tare tab disabled with explanation; line/baseline tabs remain editable
        assert mgr.apply_combo("boardA", s["s02"].device_id, s["c02"]["combo_id"]).ok
        dlg.refresh()
        pump(0.1)
        assert not dlg.tabs.isTabEnabled(2)
        assert "仅电阻" in dlg.tare_state_label.text() and "不能临时调零" in dlg.tare_state_label.text()
        assert dlg.tabs.isTabEnabled(0) and dlg.tabs.isTabEnabled(1)
        assert "仅电阻" in dlg.board_label.text() and "S02" in dlg.board_label.text()
        assert host.pressure_at("boardA", 1, 1)[0] is None
        # switching back to S01 clears tare automatically (never auto-zeroed)
        assert mgr.apply_combo("boardA", s01.device_id, s["c01"]["combo_id"]).ok
        dlg.refresh()
        pump(0.1)
        assert dlg.tabs.isTabEnabled(2) and "未启用" in dlg.tare_state_label.text()
        assert host.pressure_at("boardA", 1, 1) == (500.0, 10000.0, "")
        return {"preview_valid": 3, "preview_invalid": 141, "explicit_required": True,
                "current_tare_pressure": 0.0, "manual_tare_pressure": 450.0, "undo_pressure": 500.0,
                "raw_resistance": 10000.0, "zero_load_unchanged": True, "line_r_unchanged": True,
                "recording_locked": True, "resistance_only_tare_disabled": True, "reapply_not_zeroed": True,
                "screenshots": ["13_baseline_tare_zh.png", "14_baseline_tare_manual_zh.png"]}


@case("host_minimal_fallback_manual_paths_and_legacy")
def case_host_minimal_fallback_manual_paths_and_legacy():
    I18N.set_language("zh-CN")
    with tempfile.TemporaryDirectory(prefix="wb12b_min_") as td:
        root = Path(td)
        # A) minimal host without current_resistances/current_pressures (current real MainWindowProfileHost state):
        #    manual range baseline / manual tare offset fallback work; frame-capture paths explain availability honestly.
        class MinimalHost(SP.MemoryProfileHost):
            def current_resistances(self, board_key):
                return None
            def current_pressures(self, board_key):
                return None
        lib = SL.SensorLibrary(root / "lib_min")
        s = OLD.seed_library(lib)
        A = OLD.make_board("boardA", "A1B2", "A 板")
        host = MinimalHost([A])
        host.set_raw_frame("boardA", OLD.raw_frames())
        mgr = SP.ProfileSessionManager(lib, host)
        mgr.sync_connections()
        assert mgr.apply_combo("boardA", s["s01"].device_id, s["c01"]["combo_id"]).ok
        sample = mgr.capture_zero_load_sample("boardA")
        assert not sample["ok"] and sample["code"] == "no_current_data"
        prev = mgr.preview_temporary_tare("boardA")
        assert not prev["ok"] and prev["code"] == "host_capture_unavailable"
        cap = mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="current")
        assert not cap["ok"] if isinstance(cap, dict) else (not cap.ok and cap.code == "host_capture_unavailable")
        # manual range baseline and manual tare still work (zero new host methods required beyond apply_profile_candidate)
        out_r0 = mgr.save_zero_load_baseline("boardA", range_ohm=[90000, 110000], explicit_no_pressure=True, label="manual on minimal host")
        assert out_r0.ok, (out_r0.code, out_r0.message)
        assert len(lib.get_device(s["s01"].device_id).zero_load["versions"]) == 2
        out_tare = mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="manual", pressure_offset_kpa=50.0)
        assert out_tare.ok and host.pressure_at("boardA", 1, 1) == (450.0, 10000.0, "")
        assert lib.get_device(s["s01"].device_id).zero_load["versions"][-1]["range_ohm"] == [90000.0, 110000.0]
        assert host.pressure_at("boardA", 1, 1)[1] == 10000.0 and A.raw_frame == OLD.raw_frames()
        assert mgr.undo_temporary_tare("boardA").ok and host.pressure_at("boardA", 1, 1)[0] == 500.0
        assert host.temporary_tare is None if hasattr(host, "temporary_tare") else True  # legacy scalar field cleared
        # B) legacy curve-only binding applied through the manager: line R / R0 / tare user paths also work and keep legacy flag
        lib2 = SL.SensorLibrary(root / "lib_legacy")
        legacy = lib2.create_device("旧版曲线样片", [SL.make_revision(OLD.PTS_V2, display_version="v1")],
                                    array_rows=12, array_cols=12, model="M1")
        scope = SL.board_scope("L1", "A1B2", simulated=True)
        lib2.record_binding(scope, legacy.device_id, legacy.default_revision_id, board_model="L1",
                            board_uid="A1B2", board_label="A 板", simulated=True)
        B = OLD.make_board("boardA", "A1B2", "A 板")
        host2 = SP.MemoryProfileHost([B])
        host2.set_raw_frame("boardA", OLD.raw_frames())
        mgr2 = SP.ProfileSessionManager(lib2, host2)
        evs = mgr2.sync_connections()
        assert "prompt" in [e.get("type") for e in evs]
        assert mgr2.use_prompt("boardA").ok
        assert mgr2.frozen_snapshot_for("boardA")["legacy"] is True
        out_lr = mgr2.update_line_resistances("boardA", rows={1: 20.0, 2: 25.0}, method="4-wire", terminals="FPC")
        assert out_lr.ok, (out_lr.code, out_lr.message)
        snap_l = mgr2.frozen_snapshot_for("boardA")
        assert snap_l["legacy"] is True and snap_l["line_resistances"]["rows"][0]["ohm"] == 20.0
        assert abs(host2.pressure_at("boardA", 1, 1)[0] - 500.0) < 1e-6
        out_r0 = mgr2.save_zero_load_baseline("boardA", range_ohm=[90000, 110000], explicit_no_pressure=True, label="legacy baseline")
        assert out_r0.ok and mgr2.frozen_snapshot_for("boardA")["legacy"] is True
        assert len(lib2.get_device(legacy.device_id).zero_load["versions"]) == 1
        out_t = mgr2.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="manual", pressure_offset_kpa=25.0)
        assert out_t.ok and host2.pressure_at("boardA", 1, 1) == (475.0, 10000.0, "")
        assert mgr2.undo_temporary_tare("boardA").ok and host2.pressure_at("boardA", 1, 1)[0] == 500.0
        assert lib2.get_fixed(scope) is None  # legacy binding never becomes fixed install
        # C) dialog on minimal host: preview explains unavailable; manual tare still applies via UI
        A2 = OLD.make_board("boardA", "A1B2", "A 板")
        host3 = MinimalHost([A2])
        host3.set_raw_frame("boardA", OLD.raw_frames())
        lib3 = SL.SensorLibrary(root / "lib_ui_min")
        s3 = OLD.seed_library(lib3)
        panel = track(UI.SensorProfilePanel(lib3, host3, auto_sync=False))
        panel.resize(820, 640)
        panel.show()
        panel.sync()
        pump(0.08)
        assert panel.controller.manager.apply_combo("boardA", s3["s01"].device_id, s3["c01"]["combo_id"]).ok
        panel.refresh()
        dlg = track(BD.ProfileBaselineDialog(panel.controller))
        dlg.show()
        pump(0.12)
        dlg.tare_preview_btn.click()
        pump(0.1)
        assert "宿主未提供当前帧压力数据" in dlg.tare_preview_label.text(), dlg.tare_preview_label.text()
        dlg.tare_explicit_check.setChecked(True)
        dlg.tare_manual_radio.setChecked(True)
        dlg.tare_offset_spin.setValue(50.0)
        dlg.apply_tare_btn.click()
        pump(0.12)
        assert dlg.last_outcome is not None and dlg.last_outcome.ok
        assert host3.pressure_at("boardA", 1, 1) == (450.0, 10000.0, "")
        assert "手动偏移 50 kPa" in dlg.tare_state_label.text()
        dlg.undo_tare_btn.click()
        pump(0.12)
        assert host3.pressure_at("boardA", 1, 1)[0] == 500.0
        return {"minimal_host_manual_range": True, "minimal_host_manual_tare": True,
                "minimal_host_frame_capture_explained": True, "legacy_line_r": True, "legacy_r0": True,
                "legacy_tare": True, "legacy_not_fixed": True, "dialog_manual_fallback": True}


@case("ui_i18n_language_narrow_font_objectnames")
def case_ui_i18n_language_narrow_font_objectnames():
    import re
    I18N.reload_catalogs()
    I18N.set_language("zh-CN")
    files = [SRC / "arrayreader" / "sensor_profiles.py", SRC / "arrayreader" / "ui" / "profile_baseline_dialog.py"]
    pat = re.compile(r"[\"\']((?:ui|sensor)\.profile\.baseline\.[A-Za-z0-9_.]+)[\"\']")
    used = set()
    for f in files:
        used |= set(pat.findall(f.read_text(encoding="utf-8")))
    zh = json.loads((SRC / "arrayreader" / "i18n_data" / "zh-CN.json").read_text(encoding="utf-8"))["messages"]
    en = json.loads((SRC / "arrayreader" / "i18n_data" / "en-US.json").read_text(encoding="utf-8"))["messages"]
    missing = sorted(k for k in used if k not in zh or k not in en or not zh[k] or not en[k])
    assert not missing, missing
    bad_ph = [k for k in used if I18N.placeholder_names(zh[k]) != I18N.placeholder_names(en[k])]
    assert bad_ph == [], bad_ph
    cjk = [k for k in used if any("\u4e00" <= ch <= "\u9fff" for ch in en[k])]
    assert cjk == [], cjk
    all_new = sorted(k for k in zh if k.startswith(("ui.profile.baseline.", "sensor.profile.baseline.")))
    assert all(k in en for k in all_new), [k for k in all_new if k not in en][:5]
    def visible_texts(w):
        out = []
        for cls in (QLabel, QPushButton):
            for child in w.findChildren(cls):
                try:
                    if child.isVisible() and child.text():
                        out.append(child.text())
                except Exception:
                    pass
        return out

    def all_tab_texts(w):
        "ZH: 依次切到每个标签页收集可见标签/按钮文本（只有当前页的控件 isVisible() 为真）。 EN: Visit each tab to collect visible label/button texts (only the current tab's widgets report isVisible())."
        out = []
        idx = w.tabs.currentIndex()
        for i in range(w.tabs.count()):
            w.tabs.setCurrentIndex(i)
            pump(0.05)
            out.extend(visible_texts(w))
        w.tabs.setCurrentIndex(idx)
        pump(0.05)
        return out
    with tempfile.TemporaryDirectory(prefix="wb12b_ui_i18n_") as td:
        lib, s, A, host, mgr, panel, dlg = setup_ui(Path(td))
        # apply current tare + add baseline version so all tabs show active statuses
        assert mgr.apply_temporary_tare("boardA", explicit_no_pressure=True, mode="current", label="i18n tare").ok
        assert mgr.save_zero_load_baseline("boardA", range_ohm=[90000, 110000], explicit_no_pressure=True, label="i18n range").ok
        dlg.refresh()
        pump(0.12)
        zh_texts = all_tab_texts(dlg)
        joined = "\n".join(zh_texts)
        assert "线阻、R₀ 基线与临时调零" in joined and "保存线阻（仅记录）" in joined
        assert "另存为新基线版本" in joined and "应用临时调零" in joined and "撤销调零" in joined
        assert not any("[ui.profile" in t or "[sensor.profile" in t for t in zh_texts), zh_texts
        assert dlg.line_method_label.text() == "默认测法" and dlg.line_terminals_label.text() == "默认引出端"
        assert dlg.line_source_label.text() == "来源" and dlg.line_note_label.text() == "备注"
        assert dlg.baseline_label_label.text() == "标签" and dlg.baseline_applicability_label.text() == "适用条件"
        assert dlg.baseline_min_label.text() == "最小电阻 (Ω)" and dlg.baseline_max_label.text() == "最大电阻 (Ω)"
        assert dlg.tare_label_label.text() == "标签"
        assert dlg.line_subtabs.tabText(0) == "行线（R1…RN）" and dlg.line_subtabs.tabText(1) == "列线（C1…CN）"
        dlg.tabs.setCurrentIndex(1)
        pump(0.08)
        shot(dlg, "20_baseline_zh.png")
        # English retranslate: labels change, data values/short code/values unchanged
        I18N.set_language("en-US")
        dlg.retranslate_ui()
        pump(0.12)
        en_texts = all_tab_texts(dlg)
        en_joined = "\n".join(en_texts)
        assert "Line resistance, R₀ baseline & temporary tare" in en_joined
        assert "Save line R (record only)" in en_joined or "Save line R" in en_joined
        assert "Save as new baseline version" in en_joined and "Apply temporary tare" in en_joined and "Undo tare" in en_joined
        assert not any("[ui.profile" in t or "[sensor.profile" in t for t in en_texts)
        assert dlg.line_method_label.text() == "Default method" and dlg.line_terminals_label.text() == "Default terminals"
        assert dlg.line_source_label.text() == "Source" and dlg.line_note_label.text() == "Notes"
        assert dlg.baseline_label_label.text() == "Label" and dlg.baseline_applicability_label.text() == "Applicability"
        assert dlg.baseline_min_label.text() == "Min resistance (Ω)" and dlg.baseline_max_label.text() == "Max resistance (Ω)"
        assert dlg.tare_label_label.text() == "Label"
        assert dlg.line_subtabs.tabText(0) == "Row lines (R1…RN)" and dlg.line_subtabs.tabText(1) == "Column lines (C1…CN)"
        assert dlg.tabs.tabText(0) == "Per-row/col line resistance" and dlg.tabs.tabText(2) == "Temporary tare"
        assert "S01" in dlg.board_label.text() and "curves" not in dlg.line_state_label.text()
        assert "125.5" not in dlg.line_state_label.text()
        assert dlg.rows_table.cellWidget(0, 2).value() == 20.0 if dlg.rows_table.cellWidget(0, 2) else True
        dlg.tabs.setCurrentIndex(2)
        pump(0.08)
        shot(dlg, "21_baseline_en.png")
        # narrow window 560x420 (zh)
        I18N.set_language("zh-CN")
        dlg.retranslate_ui()
        dlg.tabs.setCurrentIndex(0)
        dlg.resize(560, 420)
        pump(0.15)
        narrow = visible_texts(dlg)
        assert not any("[ui.profile" in t or "[sensor.profile" in t for t in narrow)
        assert dlg.tabs.isVisible() and dlg.tabs.count() == 3
        shot(dlg, "22_baseline_narrow_zh.png")
        # 13pt font (font scaling compatibility): no crash, no missing keys
        font = QFont(dlg.font())
        font.setPointSize(13)
        dlg.setFont(font)
        for cls in (QLabel, QPushButton):
            for child in dlg.findChildren(cls):
                try:
                    child.setFont(font)
                except Exception:
                    pass
        dlg.tabs.setCurrentIndex(2)
        dlg.resize(1000, 820)
        pump(0.15)
        font_texts = visible_texts(dlg)
        assert not any("[ui.profile" in t or "[sensor.profile" in t for t in font_texts)
        shot(dlg, "23_baseline_font13_zh.png")
        # objectNames documented for lead/tutorial
        assert dlg.objectName() == "profileBaselineDialog"
        for name in ("baselineTabs", "lineRowsTable", "lineColsTable", "saveLineResistancesButton",
                     "clearLineResistancesButton", "fill20Button", "baselineVersionTable", "restoreBaselineButton",
                     "removeBaselineButton", "saveBaselineButton", "baselineExplicitCheck", "tareExplicitCheck",
                     "applyTareButton", "undoTareButton", "tarePreviewButton", "tareStateLabel", "baselineMessageLabel"):
            assert dlg.findChild(QWidget, name) is not None, name
        return {"keys_used": len(used), "all_new_keys": len(all_new), "missing_keys": 0, "placeholder_mismatch": 0,
                "english_no_cjk": True, "zh_ok": True, "en_ok": True, "narrow_ok": True, "font13_ok": True,
                "objectnames_ok": True,
                "screenshots": ["20_baseline_zh.png", "21_baseline_en.png", "22_baseline_narrow_zh.png", "23_baseline_font13_zh.png"]}


# __MORE_CASES__

def main():
    I18N.reload_catalogs()
    I18N.set_language("zh-CN")
    Path(OUT).mkdir(parents=True, exist_ok=True)
    (Path(OUT) / "screenshots").mkdir(parents=True, exist_ok=True)
    for name, fn in CASES:
        note(name, fn)
        try:
            close_tracked()
        except Exception:
            pass
    failed = [k for k, v in RES.items() if not v["passed"]]
    env = {"python": platform.python_version(), "pyside6": PYSIDE_VERSION,
           "platform": platform.platform(), "qt_qpa_platform": os.environ.get("QT_QPA_PLATFORM", ""),
           "language": I18N.current_language(), "real_desktop": False,
           "test_mode": "isolated temp dirs; no real devices/installer/network/user data"}
    fps = {}
    for rel in ("arrayreader/sensor_profiles.py", "arrayreader/ui/profile_baseline_dialog.py",
                "arrayreader/sensor_library.py", "arrayreader/ui/sensor_profile_ui.py",
                "arrayreader/ui/sensor_library_host.py", "arrayreader/i18n_data/zh-CN.json",
                "arrayreader/i18n_data/en-US.json", "tests/test_workbench12_baseline_ui.py",
                "tests/test_workbench12_profile.py", "tests/test_workbench04_sensor_library.py"):
        try:
            fps[rel] = hashlib.sha256((SRC / rel).read_bytes()).hexdigest()[:16]
        except Exception:
            fps[rel] = "missing"
    result = {"ok": not failed, "passed": len(RES) - len(failed), "total": len(RES),
              "failed": failed, "cases": RES, "environment": env, "source_fingerprints": fps,
              "screenshots": sorted(p.name for p in (Path(OUT) / "screenshots").glob("*.png"))}
    (Path(OUT) / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    (Path(OUT) / "source_fingerprints.json").write_text(json.dumps(fps, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"ok": result["ok"], "passed": result["passed"], "total": result["total"],
                      "failed": failed, "screenshots": result["screenshots"]}, ensure_ascii=False))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
