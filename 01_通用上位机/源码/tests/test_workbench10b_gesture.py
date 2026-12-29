"""ZH: 工作台交互与传感器库01 · 10B 划线自动识别接线（续作）：算法/模拟手势指标、12×12/32×32/非方阵/3 循环/
轴互换/小阵列 13、嵌入式向导 UI（中英/窄窗）、Engine 原始帧宿主协议与临时会话、独立 L 形核对、手工修正与重做、
未接/轴互换显式确认、重放、保存预设与取消证据。仅离屏 Qt + 模拟板/临时目录；不接真实设备/安装器/网络。

EN: Workbench interaction and sensor library 01 · 10B swipe wiring recognition (resume): algorithm/simulated
gesture metrics, 12x12/32x32/non-square/3-cycle/axis swap/small array 13, embeddable wizard UI (zh/en/narrow),
Engine raw-frame host protocol + own temporary session, independent L check, manual fix + redo, explicit
unused/axis-swap confirmations, replay, save preset and cancel evidence.  Offscreen Qt + simulated boards/temp dirs only."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import traceback
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "工作台交互与传感器库01" / "10B_划线识别"
EVIDENCE = OUT
SHOTS = OUT / "screenshots"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from arrayreader import array_geometry as G
from arrayreader import i18n as I18N
from arrayreader import protocol as P
from arrayreader import simulator as S
from arrayreader import wiring_gesture as WG
from arrayreader.engine import Engine
from arrayreader.i18n import set_language, tr as _tr
from arrayreader.ui import wiring_gesture_wizard as WZ
from arrayreader.ui.wiring_gesture_wizard import (
    EngineGestureHost, GestureHost, GestureWizardDialog, GestureWizardPanel, ManualMappingDialog,
    STATE_ABORTED, STATE_APPLIED, STATE_BASELINE, STATE_CANCELLED, STATE_CHECK, STATE_RESULT,
    STATE_SETUP, STATE_SWIPE_H, STATE_SWIPE_V, format_channel_list, parse_channel_list,
    unused_of, validate_sensor_target,
)

APP = QApplication.instance() or QApplication([])
try:
    APP.setStyle("Fusion")
except Exception:
    pass

RES = {}
CONN_R = [1, 2, 3, 4, 5, 7, 8, 10, 12]
CONN_C = [1, 2, 4, 5, 6, 7, 9, 10, 12]
UNUSED_R = [6, 9, 11]
UNUSED_C = [3, 8, 11]


def pump(sec=0.06):
    "ZH: 处理 Qt 事件若干秒（离屏）。 EN: Process Qt events for a short period (offscreen)."
    end = time.perf_counter() + float(sec)
    while time.perf_counter() < end:
        APP.processEvents()
        time.sleep(0.002)
    APP.processEvents()


def note(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-7000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


def snap(widget, name):
    SHOTS.mkdir(parents=True, exist_ok=True)
    widget.repaint()
    APP.processEvents()
    p = SHOTS / name
    ok = widget.grab().save(str(p))
    assert ok and p.exists() and p.stat().st_size > 1000, (name, ok)
    return str(p)


def small_truth(seed=0, rows=12, cols=12, conn_r=None, conn_c=None, *, axis_swap=False):
    cr = list(CONN_R if conn_r is None else conn_r)
    cc = list(CONN_C if conn_c is None else conn_c)
    return WG._small_truth(rows, cols, cr, cc, seed, axis_swap=axis_swap)


# ---------------------------------------------------------------------------
# Scripted host + engine-like frame delivery | ZH: 脚本化宿主与原始帧投递
# ---------------------------------------------------------------------------
class ScriptedHost(GestureHost):
    """ZH: 与 EngineGestureHost 同协议的脚本化宿主；用于精确驱动向导状态机并统计 START/STOP/应用/预设。
    EN: Scripted host with the same protocol as EngineGestureHost; precisely drives the wizard state machine
    and counts START/STOP/apply/preset side effects."""

    def __init__(self, *, rows=12, cols=12, rate_hz=100.0, sid=77, generation=7, key="sim:gesture",
                 label="L1", source="sim", recommended_rate_hz=None):
        self.key = str(key)
        self.label = str(label)
        self.rows, self.cols = int(rows), int(cols)
        self.rate_hz = float(rate_hz)
        self.sid = int(sid)
        self.next_sid = int(sid)
        self.generation = int(generation)
        self.source = str(source)
        self.session_active = False
        self.state = "idle"
        self.recording = False
        self.locked = ""
        self.recommended_rate_hz = recommended_rate_hz
        self.callbacks: list = []
        self.starts: list = []
        self.stops: list = []
        self.applied: list = []
        self.presets: list = []
        self.notifications: list = []
        self.board_changes = 0
        self.apply_ok = True
        self.apply_message = "applied ok"
        self.preset_ok = True
        self.stop_ok = True

    def snapshot(self) -> dict:
        active = bool(self.session_active)
        rec = self.recommended_rate_hz if self.recommended_rate_hz is not None else self.rate_hz
        return {"available": True, "board_key": self.key, "label": self.label, "source": self.source,
                "rows": self.rows, "cols": self.cols,
                "rate_hz": self.rate_hz if active else 0.0, "state": self.state,
                "session_active": active, "session_sid": self.sid if active else None,
                "session_mhz": int(round(self.rate_hz * 1000.0)) if active else 0,
                "generation": self.generation, "direction": 1, "recording": bool(self.recording),
                "locked_reason": self.locked, "recommended_rate_hz": rec,
                "can_reuse": bool(active and self.state == "capturing"),
                "config_rate_hz": rec}

    def subscribe(self, callback) -> bool:
        if not callable(callback):
            return False
        self.callbacks.append(callback)
        return True

    def unsubscribe(self, callback) -> bool:
        try:
            self.callbacks.remove(callback)
            return True
        except ValueError:
            return False

    def start_capture(self, rate_hz: float) -> tuple:
        if self.recording:
            return False, _tr("ui.gesture.error.recording_busy")
        if self.session_active or self.state != "idle":
            return False, _tr("ui.gesture.error.board_busy", state=self.state)
        if self.locked:
            return False, self.locked
        self.rate_hz = float(rate_hz)
        self.next_sid += 1
        self.sid = int(self.next_sid)
        self.session_active = True
        self.state = "capturing"
        self.starts.append(float(rate_hz))
        return True, ""

    def stop_capture(self, sid: int) -> tuple:
        self.stops.append(int(sid))
        if not self.session_active or int(sid) != int(self.sid):
            return False, _tr("ui.gesture.error.not_owned")
        if not self.stop_ok:
            return False, "stop failed"
        self.session_active = False
        self.state = "idle"
        return True, ""

    def apply_candidate(self, candidate) -> tuple:
        if not self.apply_ok:
            return False, "apply refused"
        self.applied.append(candidate.to_dict())
        return True, self.apply_message

    def save_preset(self, candidate, name: str) -> tuple:
        if not self.preset_ok:
            return False, "preset refused"
        self.presets.append((str(name), candidate.to_dict()))
        return True, "saved " + str(name)

    def notify(self, level: str, text: str):
        self.notifications.append((str(level), str(text)))

    # ---- external stream / identity simulation | ZH: 外部连续流与身份变化模拟
    def external_start(self, rate_hz=100.0, sid=55):
        self.rate_hz = float(rate_hz)
        self.sid = int(sid)
        self.session_active = True
        self.state = "capturing"

    def disconnect(self):
        self.session_active = False
        self.state = "idle"

    def change_board(self):
        self.board_changes += 1
        self.key = f"{self.key.split(':change')[0]}:change{self.board_changes}"

    def deliver(self, wizard, frames, *, sid=None, generation=None, board_key=None, direction=1, mhz=None):
        """ZH: 以 Engine 监听器签名 cb(board, session, codes, frame, now_mono, wall) 投递模拟帧。
        EN: Deliver simulated frames with the Engine listener signature cb(board, session, codes, frame, now_mono, wall)."""
        n = 0
        use_sid = int(self.sid if sid is None else sid)
        use_gen = int(self.generation if generation is None else generation)
        key = str(self.key if board_key is None else board_key)
        mhz_val = int(round(self.rate_hz * 1000.0)) if mhz is None else int(mhz)
        board = SimpleNamespace(key=key, info=SimpleNamespace(rows=self.rows, cols=self.cols),
                                source=self.source, state=self.state, session=None, recorder=None,
                                alias=self.label, conflict="", readonly_reason="", rate_change=None)
        for f in frames:
            session = SimpleNamespace(sid=use_sid, owner_generation=use_gen, direction=int(direction),
                                      mhz_ack=mhz_val, mhz_req=mhz_val, frames=n + 1, active=True)
            frame = SimpleNamespace(seq=int(f.seq), us=int(f.device_us), sid=use_sid, kind=P.DATA)
            codes = np.asarray(f.codes).reshape(-1)
            for cb in list(self.callbacks):
                cb(board, session, codes, frame, float(f.recv_mono), float(f.recv_wall))
            n += 1
        return n


def make_wizard(host, **kwargs):
    w = GestureWizardPanel(host, **kwargs)
    w.resize(1100, 860)
    w.show()
    pump(0.05)
    return w


def drive_flow(w, host, sim, *, skip_check=False, check_motion="l", poll_each=True):
    "ZH: 驱动一次完整识别流程（基线→横→竖→核对）；返回每阶段状态。 EN: Drive a full flow (baseline -> h -> v -> check); returns states per stage."
    states = {}
    host.deliver(w, sim.baseline_frames());
    if poll_each: w.poll(); APP.processEvents()
    states["after_baseline"] = w.state
    host.deliver(w, sim.swipe_frames("horizontal"));
    if poll_each: w.poll(); APP.processEvents()
    states["after_h"] = w.state
    host.deliver(w, sim.swipe_frames("vertical"));
    if poll_each: w.poll(); APP.processEvents()
    states["after_v"] = w.state
    if not skip_check and w.state == STATE_CHECK:
        host.deliver(w, sim.check_frames(check_motion));
        if poll_each: w.poll(); APP.processEvents()
    states["after_check"] = w.state
    return states


# ---------------------------------------------------------------------------
# 1. Algorithm: reference targets and edge cases | ZH: 算法参考目标与边界
# ---------------------------------------------------------------------------
def test_algorithm_reference_and_edge_cases():
    out = {}
    # 12x12 @100Hz 2s: full correct + auto + independent check
    for seed in range(3):
        r = WG.evaluate_scenario("ref_12x12_100hz_2s", seed)
        assert r["meets_expectation"], r["expectation_failures"]
        assert r["correct"] and r["auto_applicable"] and r["check_passed"] and r["wrong_auto_apply"] == 0, (seed, r["reasons"], r["check_reasons"])
    # 32x32 @10Hz 2s: too fast -> spacing/too_fast rejection, never auto
    for seed in range(2):
        r = WG.evaluate_scenario("ref_32x32_10hz_2s", seed)
        assert r["meets_expectation"], r["expectation_failures"]
        assert r["auto_applicable"] is False and r["wrong_auto_apply"] == 0
        assert any(c in r["reasons"] for c in ("spacing", "too_fast", "samples")), r["reasons"]
    # 32x32 @10Hz 13s: full correct + auto
    for seed in range(2):
        r = WG.evaluate_scenario("ref_32x32_10hz_13s", seed)
        assert r["meets_expectation"], r["expectation_failures"]
        assert r["correct"] and r["auto_applicable"] and r["check_passed"]
    # missing column: rejected 30/30 in metrics; here deterministic seed check
    for seed in range(2):
        r = WG.evaluate_scenario("ref_12x12_missing_column", seed)
        assert r["meets_expectation"], r["expectation_failures"]
        assert r["auto_applicable"] is False and r["mapping_complete"] is False
        assert "missing_channels" in r["reasons"], r["reasons"]
    # non-self-inverse 3-cycle: passing order inverted, not index-as-mapping
    r = WG.evaluate_scenario("cycle3_12x12", 0)
    assert r["correct"] and r["auto_applicable"], (r["reasons"], r["check_reasons"])
    cycle3_mapping = dict(r["primary_mapping"])
    assert r["primary_mapping"]["col_to_sensor"][:3] == [2, 3, 1], r["primary_mapping"]["col_to_sensor"][:3]
    assert r["primary_mapping"]["row_to_sensor"][:3] == [3, 1, 2], r["primary_mapping"]["row_to_sensor"][:3]
    # FWD / REV: protocol already places REV; no second transpose
    r = WG.evaluate_scenario("direction_rev_12x12", 0)
    assert r["correct"] and r["auto_applicable"] and r["truth"]["axis_swap"] is False
    # full reverse + pose rotation cycle (0/90/180/270)
    r = WG.evaluate_scenario("full_reverse_12x12", 0)
    assert r["correct"] and r["auto_applicable"]
    pose = []
    for seed in range(4):
        r = WG.evaluate_scenario("pose_rotation_cycle", seed)
        assert r["correct"] and r["auto_applicable"], (seed, r["reasons"], r["check_reasons"], r["expectation_failures"])
        assert r["axis_swap"] == bool(r["truth"]["axis_swap"]), (seed, r["axis_swap"], r["truth"]["axis_swap"])
        pose.append({"seed": seed, "rotation": r["rotation"], "axis_swap": r["axis_swap"], "correct": r["correct"]})
    # axis swap candidate requires explicit confirmation (auto_unconfirmed must be 0)
    r = WG.evaluate_scenario("axis_swap_12x12", 0)
    assert r["correct"] and r["auto_applicable"] and r["axis_swap"] is True
    assert r["auto_unconfirmed"] == 0, "unconfirmed axis-swap candidate must not auto-apply"
    # wrong motion direction: training mirrored; independent check must fail (no green)
    r = WG.evaluate_scenario("wrong_motion_direction_12x12", 0)
    assert r["check_passed"] is False and r["auto_applicable"] is False and r["wrong_auto_apply"] == 0
    assert "check_axis_reversed" in r["check_reasons"], r["check_reasons"]
    # retry agree / conflict: both candidates kept on conflict; no channel-number tie-break
    r = WG.evaluate_scenario("retry_reverse_agree_12x12", 0)
    assert r["correct"] and r["auto_applicable"] and r["merge_status"].get("horizontal") == "agree" and r["retries_used"] == 1
    r = WG.evaluate_scenario("retry_conflict_12x12", 0, collect_details=True)
    assert r["auto_applicable"] is False and r["merge_status"].get("horizontal") == "conflict" and r["wrong_auto_apply"] == 0
    # primary mapping + alternative keep both orders; conflict is never tie-broken by channel number
    assert len((r.get("candidate_detail") or {}).get("alternatives") or []) >= 1, "conflict must keep the other candidate order"
    # wrap-around device clock/seq
    r = WG.evaluate_scenario("wrap_clock_12x12", 0)
    assert r["correct"] and r["auto_applicable"]
    # old non-identity preset: changed lines reported
    r = WG.evaluate_scenario("old_preset_12x12", 0)
    assert r["correct"] and r["auto_applicable"] and int((r.get("changed") or {}).get("total", 0)) >= 1
    # ambiguous/fault cases block auto-apply
    blocked = {}
    for name in ("two_fingers_x_12x12", "backtrack_12x12", "synced_pair_12x12", "wide_contact_12x12",
                 "local_dropout_burst_12x12", "wrong_axis_swipe_12x12", "missed_edge_12x12", "late_start_edges_12x12"):
        r = WG.evaluate_scenario(name, 0)
        assert r["meets_expectation"], (name, r["expectation_failures"])
        assert r["auto_applicable"] is False and r["wrong_auto_apply"] == 0, (name, r["auto_applicable"], r["reasons"])
        blocked[name] = {"auto": r["auto_applicable"], "reasons": r["reasons"][:8]}
    # baseline rejection cases report positions/reasons
    baseline = {}
    for name, code in (("baseline_bad_line", "baseline_bad_lines"), ("baseline_jitter", "baseline_jitter"),
                       ("baseline_drift", "baseline_unstable"), ("baseline_constant_pressure", "baseline_pressure_suspect"),
                       ("baseline_too_short", "baseline_too_short"), ("baseline_few_frames", "baseline_frames")):
        r = WG.evaluate_scenario(name, 0)
        assert r["meets_expectation"], (name, r["expectation_failures"])
        assert r["baseline_ok"] is False and code in r["baseline_reasons"], (name, r["baseline_reasons"])
        baseline[name] = r["baseline_reasons"]
    # high-R baseline: conservative bound + warning, still correct
    for name in ("high_R_baseline_30pct", "high_R_baseline_all"):
        r = WG.evaluate_scenario(name, 0)
        assert r["meets_expectation"], (name, r["expectation_failures"])
        assert r["baseline_ok"] and "baseline_over_range" in r["baseline_warnings"] and r["correct"]
    # random drop 10%: no wrong auto apply regardless of outcome
    for seed in range(3):
        r = WG.evaluate_scenario("random_dropout_10pct_12x12", seed)
        assert r["wrong_auto_apply"] == 0, (seed, r["reasons"])
    out.update({"cycle3": cycle3_mapping, "pose": pose, "blocked": blocked, "baseline": baseline})
    return out


# ---------------------------------------------------------------------------
# 2. 13 small-array support + manual/geometry/guidance | ZH: 大板接小阵列与手工/几何/指引
# ---------------------------------------------------------------------------
def test_small_array_13_support():
    out = {}
    # known sets: correct + auto after independent check; exact unused rows/cols
    for seed in range(2):
        r = WG.evaluate_scenario("small_9x9_known_12x12", seed)
        assert r["meets_expectation"], (seed, r["expectation_failures"])
        assert r["correct"] and r["auto_applicable"] and r["check_passed"]
        assert r["sensor_rows"] == 9 and r["sensor_cols"] == 9
        assert r["unused_rows"] == UNUSED_R and r["unused_cols"] == UNUSED_C
        assert r["unused_required"] is False and r["unused_confirmed"] is True
        assert r["wrong_auto_apply"] == 0
    known = {"unused_rows": UNUSED_R, "unused_cols": UNUSED_C, "wrong": 0}
    # unknown active set: candidate correct, but NEVER auto-applied until user confirms unused
    for seed in range(2):
        r = WG.evaluate_scenario("small_9x9_unknown_12x12", seed)
        assert r["meets_expectation"], (seed, r["expectation_failures"])
        assert r["correct"] is True and r["check_passed"] is True
        assert r["auto_applicable"] is False and r["auto_unconfirmed"] is False, "must not silently choose strongest 9"
        assert "unused_unconfirmed" in r["reasons"], r["reasons"]
        assert r["unused_required"] is True and r["unused_confirmed"] is False
        assert r["auto_after_unused_confirm"] is True and r["wrong_auto_after_unused_confirm"] == 0
        assert r["unused_rows"] == UNUSED_R and r["unused_cols"] == UNUSED_C
    unknown = {"auto_before_confirm": False, "auto_after_confirm": True}
    # missing connected column -> missing_channels, no auto even after unwanted confirmation
    for seed in range(2):
        r = WG.evaluate_scenario("small_9x9_unknown_missing_col", seed)
        assert r["meets_expectation"], (seed, r["expectation_failures"])
        assert r["auto_applicable"] is False and r["mapping_complete"] is False and r["correct"] is False
        assert "missing_channels" in r["reasons"], r["reasons"]
        assert r["auto_after_unused_confirm"] is False and r["wrong_auto_after_unused_confirm"] == 0
    # ghost on an unused channel (unknown set) -> extra_channels blocks; never picked as connected
    for seed in range(2):
        r = WG.evaluate_scenario("small_9x9_unknown_extra_ghost", seed)
        assert r["meets_expectation"], (seed, r["expectation_failures"])
        assert r["auto_applicable"] is False and r["wrong_auto_apply"] == 0
        assert "extra_channels" in r["reasons"], r["reasons"]
        assert r["auto_after_unused_confirm"] is False
    # ghost on unused channel with KNOWN sets: connected mapping right, but auto blocked; no auto-rebind
    for seed in range(2):
        r = WG.evaluate_scenario("small_9x9_known_ghost_unused", seed)
        assert r["meets_expectation"], (seed, r["expectation_failures"])
        assert r["auto_applicable"] is False and r["auto_after_unused_confirm"] is False
        assert "extra_channels" in r["reasons"], r["reasons"]
        assert r["unused_rows"] == UNUSED_R and r["unused_cols"] == UNUSED_C
    ghost = "extra_channels blocks both unknown and known sets"
    # unused channels over-range at baseline: warning only (not in connected diagnostics); mapping + confirm still work
    for seed in range(2):
        r = WG.evaluate_scenario("small_9x9_unknown_unused_overrange", seed)
        assert r["meets_expectation"], (seed, r["expectation_failures"])
        assert r["baseline_ok"] is True and "baseline_over_range" in r["baseline_warnings"]
        assert r["correct"] and r["auto_applicable"] is False and r["auto_after_unused_confirm"] is True
    over = {"baseline_warnings": ["baseline_over_range"], "auto_before": False, "auto_after": True}
    # whole-axis swap on small array: swapped dims, unused sets, requires swap + unused confirmations
    for seed in range(2):
        r = WG.evaluate_scenario("small_9x9_axis_swap_12x12", seed)
        assert r["meets_expectation"], (seed, r["expectation_failures"])
        assert r["correct"] is True and r["axis_swap"] is True and r["sensor_rows"] == 9 and r["sensor_cols"] == 9
        assert r["auto_applicable"] is False and r["auto_after_unused_confirm"] is True
        assert r["unused_rows"] == UNUSED_R and r["unused_cols"] == UNUSED_C
    swap = {"axis_swap": True, "auto_before": False, "auto_after": True}
    # non-square small sensor 8x10 with known sets: sensor size preserved
    for seed in range(2):
        r = WG.evaluate_scenario("small_8x10_known_12x12", seed)
        assert r["meets_expectation"], (seed, r["expectation_failures"])
        assert r["correct"] and r["auto_applicable"] and r["sensor_rows"] == 8 and r["sensor_cols"] == 10
        assert r["unused_rows"] == [1, 3, 6, 11] and r["unused_cols"] == [7, 11]
    out.update({"known": known, "unknown": unknown, "ghost": ghost, "overrange": over, "swap": swap,
                "nonsquare": [8, 10], "wrong_auto_after_unused_confirm": 0})
    return out


def test_guidance_geometry_manual_and_queues():
    out = {}
    # frame-rate guidance formulas (10B section 2 / 13 actual crossed lines)
    assert WG.recommended_swipe_seconds(12, 100.0) == 2
    assert WG.recommended_swipe_seconds(12, 10.0) == 5
    assert WG.recommended_swipe_seconds(32, 10.0) == 13
    assert WG.recommended_swipe_seconds(9, 100.0) == 2 and WG.recommended_swipe_seconds(9, 10.0) == 4
    assert WG.recommended_check_seconds(12, 12, 100.0) == 2
    assert WG.recommended_check_seconds(9, 9, 10.0) == 8 and WG.recommended_check_seconds(12, 12, 10.0) == 10
    out["guidance"] = {"12@100": 2, "12@10": 5, "32@10": 13, "9@100": 2, "9@10": 4, "check9@10": 8}
    # channel list parsing / formatting / target validation
    assert parse_channel_list("1-5, 7,8,10,12", 12) == tuple(CONN_R)
    assert parse_channel_list("9-12", 12) == (9, 10, 11, 12)
    assert format_channel_list(CONN_R, "R") == "R1-R5, R7-R8, R10, R12"
    assert unused_of(CONN_C, 12) == tuple(UNUSED_C)
    for bad in ("0", "13", "1,1", "a"):
        try:
            parse_channel_list(bad, 12)
            raise AssertionError("bad list accepted: " + bad)
        except ValueError:
            pass
    assert validate_sensor_target(12, 12, 9, 9, CONN_R, CONN_C)[0] is True
    assert validate_sensor_target(12, 12, 13, 8)[0] is False, "13x8 must be rejected per axis on 12x12"
    assert validate_sensor_target(12, 12, 9, 9, CONN_R[:-1], CONN_C)[0] is False
    assert validate_sensor_target(12, 12, 9, 9, CONN_R, CONN_C[:-1])[0] is False
    # truth + candidate + manual dict + geometry adapters + apply_to_matrix
    truth = small_truth(1)
    sim = WG.GestureSimulator(truth, WG.GestureSimConfig(rate_hz=100.0), seed=3)
    policy = WG.build_connection_policy(12, 12, connected_rows=CONN_R, connected_cols=CONN_C)
    rec = WG.SwipeRecognizer(12, 12, board_key=sim.cfg.board_key, generation=sim.cfg.generation,
                             sid=sim.cfg.sid, direction=sim.cfg.direction, config=WG.DEFAULT_CONFIG, policy=policy)
    rec.start()
    for fr in sim.baseline_frames():
        rec.feed_frame(fr)
    bs = rec.baseline_status()
    assert bs["ok"] and bs["frames"] >= 10 and bs["duration_s"] >= 1.0, bs
    arm = rec.begin_swipe("horizontal")
    assert arm["ok"] and arm["target_seconds"] == 2, arm
    rec.cancel_swipe()
    assert rec.begin_swipe("horizontal")["ok"]
    for fr in sim.swipe_frames("horizontal"):
        rec.feed_frame(fr)
    rec.begin_swipe("vertical")
    for fr in sim.swipe_frames("vertical"):
        rec.feed_frame(fr)
    cand = WG.assemble_candidate(rec.last_horizontal, rec.last_vertical, board_rows=12, board_cols=12,
                                 policy=policy, baseline_report=bs["report"])
    assert cand.mapping_complete and cand.training_ok and cand.unused_required is False
    doc = cand.to_dict()
    assert doc["board_size"] == {"rows": 12, "cols": 12} and doc["sensor_size"] == {"rows": 9, "cols": 9}
    assert doc["unused_rows"] == UNUSED_R and doc["unused_cols"] == UNUSED_C
    assert doc["row_to_sensor"] == list(truth.row_to_sensor) and doc["col_to_sensor"] == list(truth.col_to_sensor)
    manual = WG.candidate_from_mapping_dict(doc, previous_mapping=None)
    assert manual.manual and manual.mapping_complete and manual.auto_applicable is False
    assert manual.unused_rows == cand.unused_rows and manual.unused_cols == cand.unused_cols
    rand = np.arange(12 * 12, dtype=np.int64).reshape(12, 12)
    assert np.array_equal(manual.apply_to_matrix(rand), truth.apply_to_matrix(rand)), "apply_to_matrix must map small array like truth"
    assert np.array_equal(cand.apply_to_matrix(rand), truth.apply_to_matrix(rand))
    geo = G.geometry_from_wiring_candidate(cand)
    geo2 = G.geometry_from_wiring_candidate(doc)
    assert geo.sensor_rows == 9 and geo.sensor_cols == 9 and tuple(geo.unused_rows) == tuple(UNUSED_R) and tuple(geo.unused_cols) == tuple(UNUSED_C)
    assert geo.fingerprint == geo2.fingerprint and geo.row_to_sensor == truth.row_to_sensor
    # capacity error from shared geometry validator (13x8 on 12x12)
    bad = {"board_rows": 12, "board_cols": 12, "sensor_rows": 13, "sensor_cols": 8,
           "row_to_sensor": list(range(1, 13)), "col_to_sensor": list(range(1, 9))}
    an = G.analyze_geometry_spec(bad)
    assert an["ok"] is False and any(c.startswith("capacity_exceeded") for c in an.get("codes", [])), an.get("codes")
    # check independence: training frames cannot be reused as the independent L check
    train_run = rec.last_horizontal_run
    assert train_run is not None
    fake_check = replace(train_run, kind=WG.KIND_CHECK, axis=WG.AXIS_CHECK)
    chk = WG.verify_l_path(fake_check, cand, rec._baseline_model)
    assert chk.passed is False and "check_not_independent" in [r.get("code") for r in chk.reasons], chk.reasons
    # check bound to candidate fingerprint: changing mapping invalidates an old check
    from dataclasses import replace as _replace
    other = _replace(cand, row_to_sensor=tuple(reversed(cand.row_to_sensor)))
    chk_old = WG.CheckResult(passed=True, independent=True, candidate_fingerprint=cand.fingerprint())
    assert cand.auto_applicable is False  # check still required
    rebound = WG.candidate_set_check(cand, chk_old)
    assert rebound.auto_applicable is True  # valid binding + full board/small known sets
    mism = WG.candidate_set_check(other, chk_old)
    assert mism.check_passed is False and mism.auto_applicable is False, "old check must not bind to changed mapping"
    # live guidance: too-fast warning at 100Hz when swiping 1s instead of 2s; coverage; release hint data
    truth2 = WG.GestureTruth.from_permutations(12, 12, WG._perm(9, 12, 1), WG._perm(9, 12, 2))
    sim_fast = WG.GestureSimulator(truth2, WG.GestureSimConfig(rate_hz=100.0, swipe_seconds=1.0), seed=3)
    rec_fast = WG.SwipeRecognizer(12, 12, board_key=sim_fast.cfg.board_key, generation=sim_fast.cfg.generation,
                                  sid=sim_fast.cfg.sid, direction=sim_fast.cfg.direction)
    rec_fast.start()
    for fr in sim_fast.baseline_frames():
        rec_fast.feed_frame(fr)
    assert rec_fast.begin_swipe("horizontal")["ok"]
    hframes = sim_fast.swipe_frames("horizontal")
    for fr in hframes[:80]:
        rec_fast.feed_frame(fr)
    live = rec_fast.live_status()
    assert live["contact"] and live["too_fast"] is True, live
    assert live["target_seconds"] == 2 and live["primary_detected"] >= 8 and live["primary_total"] == 12, live
    out["live_fast"] = {"detected": live["primary_detected"], "total": live["primary_total"], "too_fast": live["too_fast"], "target": live["target_seconds"]}
    for fr in hframes[80:]:
        rec_fast.feed_frame(fr)
    res_h = rec_fast.last_horizontal
    assert res_h is not None and res_h.too_fast is True and "too_fast" in res_h.blockers, res_h.blockers
    # queue overflow is reported (not silent) and recognizer counts dropped frames
    q = WG.FrameQueue(2)
    ok1 = [q.push(i) for i in range(4)]
    assert ok1 == [True, True, False, False] and q.snapshot()["dropped_overflow"] == 2 and q.snapshot()["overflow_events"] == 2
    rec_q = WG.SwipeRecognizer(12, 12, board_key=sim_fast.cfg.board_key, generation=sim_fast.cfg.generation,
                               sid=sim_fast.cfg.sid, direction=sim_fast.cfg.direction, auto_process=False, queue_capacity=2)
    rec_q.start()
    for fr in sim_fast.baseline_frames()[:5]:
        rec_q.submit(fr)
    evs = rec_q.drain_events()
    assert any(e.get("type") == "overflow" for e in evs), evs
    assert rec_q.counters["dropped_overflow"] == 3 and rec_q.queue.snapshot()["dropped_overflow"] == 3
    rec_q.process_pending()
    assert rec_q.baseline_status()["frames"] == 2
    out["queue"] = {"capacity": 2, "dropped": 3, "overflow_events": rec_q.counters["queue_overflow_events"]}
    out["manual_roundtrip"] = {"unused_rows": manual.unused_rows, "unused_cols": manual.unused_cols, "geometry_ok": True}
    return out


# ---------------------------------------------------------------------------
# 3. Wizard UI full flow | ZH: 向导完整流程
# ---------------------------------------------------------------------------
def _sim_random(seed=5, rows=12, cols=12, truth=None, **over):
    tr = truth if truth is not None else WG.GestureTruth.from_permutations(rows, cols, WG._perm(seed, rows, 1), WG._perm(seed, cols, 2))
    return tr, WG.GestureSimulator(tr, WG.GestureSimConfig(rate_hz=100.0, **over), seed=seed + 1)


def _scroll_to(w, widget):
    w.scroll.ensureWidgetVisible(widget)
    APP.processEvents()


def test_wizard_full_flow_apply_cancel_replay():
    set_language("zh-CN")
    truth, sim = _sim_random(5)
    host = ScriptedHost(rate_hz=100.0, sid=77)
    w = make_wizard(host, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    applied_events, cancelled_events, finished_events = [], [], []
    w.applied.connect(applied_events.append)
    w.cancelled.connect(lambda: cancelled_events.append(1))
    w.finished.connect(finished_events.append)
    try:
        assert w.state == STATE_SETUP and w.board_rows == 12 and w.board_cols == 12
        assert w.start_btn.isEnabled() and not w.reuse_btn.isEnabled()
        assert w.guide.mode == "idle"
        snap(w, "10b_01_setup_zh.png")
        # baseline requires >= 1 s and >= 10 frames; no swipe before that
        ok, msg = w.start()
        assert ok and w.state == STATE_BASELINE and w.owns_session and host.starts == [100.0], (ok, msg, host.starts)
        base = sim.baseline_frames()
        assert len(base) >= 110
        host.deliver(w, base[:50]); w.poll(); pump(0.02)
        assert w.state == STATE_BASELINE, "0.5 s baseline must not be ready"
        host.deliver(w, base[50:]); w.poll(); pump(0.02)
        assert w.state == STATE_SWIPE_H, w.state
        assert w.guide.mode == "horizontal" and "左边缘" in w.prompt_label.text(), w.prompt_label.text()
        assert w.binding is not None and w.binding["sid"] == host.sid and w.owned_sid == host.sid
        assert w.binding["generation"] == host.generation and w.binding["board_key"] == host.key
        assert "有效覆盖" in w.live_label.text() and "建议 2 秒" in w.live_label.text(), w.live_label.text()
        # mid-swipe: live coverage, progress and moving guide; screenshot
        hframes = sim.swipe_frames("horizontal")
        vframes = sim.swipe_frames("vertical")
        cframes = sim.check_frames("l")
        host.deliver(w, hframes[:100]); w.poll(); pump(0.02)
        assert w.state == STATE_SWIPE_H
        live_mid = w.result_summary()
        assert "有效覆盖" in w.live_label.text() and "实收 100 Hz" in w.live_label.text(), w.live_label.text()
        assert 0.25 < w.guide.progress < 0.75, w.guide.progress
        assert w.warn_label.text() == "" or "抬手" in w.warn_label.text(), w.warn_label.text()
        w.scroll.verticalScrollBar().setValue(0); pump(0.03)
        snap(w, "10b_02_guidance_horizontal_zh.png")
        host.deliver(w, hframes[100:]); w.poll(); pump(0.02)
        assert w.state == STATE_SWIPE_V and w.guide.mode == "vertical", w.state
        assert "上边缘" in w.prompt_label.text(), w.prompt_label.text()
        host.deliver(w, vframes); w.poll(); pump(0.02)
        assert w.state == STATE_CHECK and w.guide.mode == "check", w.state
        assert "L 形" in w.prompt_label.text(), w.prompt_label.text()
        cand_pre = w.candidate
        assert cand_pre is not None and cand_pre.training_ok and cand_pre.mapping_complete and cand_pre.has_conflict is False
        assert cand_pre.check_passed is False and w.apply_btn.isEnabled() is False, "apply must be blocked before independent check"
        assert "核对" in w._apply_block_reason(), w._apply_block_reason()
        w.scroll.verticalScrollBar().setValue(0); pump(0.03)
        snap(w, "10b_03_guidance_check_zh.png")
        host.deliver(w, cframes); w.poll(); pump(0.03)
        assert w.state == STATE_RESULT and w.guide.mode == "idle", w.state
        s = w.result_summary()
        assert s["check_passed"] is True and s["auto_applicable"] is True, (s["check_passed"], s["auto_applicable"], s["apply_block_reason"])
        assert w.apply_btn.isEnabled() and w.save_preset_btn.isEnabled()
        assert s["candidate"]["row_to_sensor"] == list(truth.row_to_sensor) and s["candidate"]["col_to_sensor"] == list(truth.col_to_sensor)
        assert s["candidate"]["check_passed"] is True and s["candidate"]["auto_applicable"] is True
        assert "核对通过" in w.check_label.text(), w.check_label.text()
        assert "横向（列）" in s["orders"]["board"] and "C" in s["orders"]["board"]
        assert "S1←C" in s["orders"]["recognized"] and "S1←R" in s["orders"]["recognized"], s["orders"]["recognized"]
        assert len(s["row_chips"]) == 12 and len(s["col_chips"]) == 12
        assert all(k == "confirmed" for k in s["row_kinds"] + s["col_kinds"]), (s["row_kinds"], s["col_kinds"])
        assert s["candidate"]["changed"]["total"] >= 1, "asymmetric mapping must report changed lines"
        _scroll_to(w, w.result_card); pump(0.03)
        snap(w, "10b_04_result_pass_zh.png")
        # save preset (only allowed once evidence + check pass)
        okp, msgp = w.save_preset("P-10B-asymmetric")
        assert okp and host.presets and host.presets[0][0] == "P-10B-asymmetric", msgp
        # replay from reduced time series: guide enters replay, advances, restores prompt
        w.REPLAY_SPEED = 10.0
        rp = w.start_replay("horizontal")
        assert rp["started"] and rp["frames"] >= 200 and w.guide.mode == "replay", rp
        pump(0.06)
        assert w.replay_state()["active"] or w.replay_state()["index"] > 0
        _scroll_to(w, w.guide)
        snap(w, "10b_05_replay_mid_zh.png")
        pump(0.65)
        assert w.replay_state()["active"] is False and w.guide.mode == "idle", w.replay_state()
        assert "识别与核对结果" in w.prompt_label.text()
        # apply through the real button: stops own temp session and calls host.apply_candidate once
        QTest.mouseClick(w.apply_btn, Qt.LeftButton); pump(0.08)
        assert w.state == STATE_APPLIED and len(host.applied) == 1 and len(applied_events) == 1
        assert host.stops == [host.sid], (host.stops, host.sid)
        assert host.applied[0]["row_to_sensor"] == list(truth.row_to_sensor)
        assert host.applied[0]["check_passed"] is True and host.applied[0]["auto_applicable"] is True
        assert w._listening is False and w.cancel_btn.isEnabled() is False
        assert w.msg_label.text() == "applied ok"
        # cancel path on a fresh wizard: keeps original mapping, stops own session, never applies
        host2 = ScriptedHost(rate_hz=100.0, sid=20)
        w2 = make_wizard(host2, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
        w2.applied.connect(applied_events.append)
        w2.cancelled.connect(lambda: cancelled_events.append(2))
        truth2, sim2 = _sim_random(6)
        assert w2.start()[0] and w2.state == STATE_BASELINE
        host2.deliver(w2, sim2.baseline_frames()); w2.poll(); pump(0.02)
        assert w2.state == STATE_SWIPE_H
        res = w2.cancel()
        assert res["outcome"] == "cancelled" and w2.state == STATE_CANCELLED
        assert host2.applied == [] and len(host2.presets) == 0
        assert host2.stops == [host2.sid], (host2.stops, host2.sid)
        assert cancelled_events and w2._listening is False
        assert host2.session_active is False and host2.state == "idle"
        return {"applied": True, "applied_events": len(applied_events), "stop_sids": [host.sid, host2.sid],
                "orders": s["orders"], "changed": s["candidate"]["changed"], "preset": "P-10B-asymmetric",
                "replay_frames": rp["frames"], "check_reasons": s["candidate"]["check"]["reasons"]}
    finally:
        w.close(); w2.close() if "w2" in locals() else None


def test_wizard_check_failure_retry_conflict_and_manual():
    set_language("zh-CN")
    out = {}
    # (a) mirrored L check fails: no green, apply blocked; redo proper check passes
    truth, sim = _sim_random(6)
    host = ScriptedHost(rate_hz=100.0, sid=30)
    w = make_wizard(host, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        assert w.start()[0]
        states = drive_flow(w, host, sim, check_motion="l_mirrored")
        assert states["after_baseline"] == STATE_SWIPE_H and states["after_h"] == STATE_SWIPE_V and states["after_v"] == STATE_CHECK
        assert w.state == STATE_RESULT
        s = w.result_summary()
        assert s["check_passed"] is False and s["auto_applicable"] is False
        assert w.apply_btn.isEnabled() is False and w.save_preset_btn.isEnabled() is False
        assert "核对未通过" in w.check_label.text(), w.check_label.text()
        cr = [str(r.get("code") if isinstance(r, dict) else r) for r in (s["candidate"]["check"]["reasons"] or [])]
        assert any(c.startswith("check_") for c in cr), cr
        assert "核对" in w._apply_block_reason() or "证据" in w._apply_block_reason(), w._apply_block_reason()
        assert w.redo_check_btn.isEnabled() and w.manual_btn.isEnabled()
        _scroll_to(w, w.result_card); pump(0.03)
        snap(w, "10b_06_check_failed_zh.png")
        # redo check with the correct asymmetric L path
        ok, msg = w.redo_check()
        assert ok and w.state == STATE_CHECK, (ok, msg, w.state)
        host.deliver(w, sim.check_frames("l")); w.poll(); pump(0.03)
        s2 = w.result_summary()
        assert s2["check_passed"] is True and s2["auto_applicable"] is True and w.state == STATE_RESULT
        assert w.apply_btn.isEnabled() is True
        res = w.cancel()
        assert res["outcome"] == "cancelled" and host.applied == [] and host.stops == [host.sid]
    finally:
        w.close()
    out["check_failed_then_redo_pass"] = True
    # (b) one-axis reverse retry conflict: both candidates kept, no green, apply blocked
    truth, sim = _sim_random(7)
    host = ScriptedHost(rate_hz=100.0, sid=40)
    w = make_wizard(host, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        assert w.start()[0]
        drive_flow(w, host, sim)
        assert w.state == STATE_RESULT and w.result_summary()["auto_applicable"] is True
        ok, msg = w.retry_axis("horizontal", reverse=True)
        assert ok and w.state == STATE_SWIPE_H, (ok, msg, w.state)
        # claimed reverse, but user moved forward -> merge conflict
        host.deliver(w, sim.swipe_frames("horizontal", reverse=False)); w.poll(); pump(0.03)
        assert w.state == STATE_RESULT
        s = w.result_summary()
        cand = s["candidate"]
        assert cand["has_conflict"] is True and s["auto_applicable"] is False and w.apply_btn.isEnabled() is False
        assert len(cand["alternatives"]) >= 1, "conflict must keep the other candidate order"
        assert "冲突" in w.alt_label.text() and not w.alt_label.isHidden(), w.alt_label.text()
        assert w.manual_btn.isEnabled() and w.retry_h_btn.isEnabled()
        # manual fix with the truth mapping -> requires a new check; check passes; apply enabled
        okm = w.apply_manual_candidate({"board_rows": 12, "board_cols": 12, "sensor_rows": 12, "sensor_cols": 12,
                                        "row_to_sensor": list(truth.row_to_sensor),
                                        "col_to_sensor": list(truth.col_to_sensor)})
        assert okm and w.state == STATE_CHECK, (okm, w.state, w.msg_label.text())
        host.deliver(w, sim.check_frames("l")); w.poll(); pump(0.03)
        s2 = w.result_summary()
        assert s2["check_passed"] is True and s2["auto_applicable"] is True
        assert s2["candidate"]["manual"] is True and w.apply_btn.isEnabled() is True
        ok_apply, msg_apply = w.apply()
        assert ok_apply and len(host.applied) == 1 and host.applied[0]["manual"] is True
        assert host.stops == [host.sid]
    finally:
        w.close()
    out["conflict_then_manual_check_apply"] = True
    # (c) missing column: chips highlight missing; apply blocked; retry/manual available
    truth, sim = _sim_random(8, dead_cols=(4,))
    host = ScriptedHost(rate_hz=100.0, sid=50)
    w = make_wizard(host, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        assert w.start()[0]
        states = drive_flow(w, host, sim)
        assert states["after_v"] == STATE_RESULT and w.state == STATE_RESULT, (states, w.state)
        s = w.result_summary()
        assert s["candidate"]["mapping_complete"] is False and s["auto_applicable"] is False
        assert "missing_channels" in s["candidate"]["reasons"], s["candidate"]["reasons"]
        assert w.apply_btn.isEnabled() is False and w.retry_h_btn.isEnabled() and w.manual_btn.isEnabled()
        assert s["col_kinds"][4] == "missing", (s["col_kinds"], s["col_chips"])
        assert "C5" in s["candidate"]["manual_review"][0]["board_label"] or any(x["board"] == 5 for x in s["candidate"]["manual_review"])
        assert s["check_passed"] is False and "L 形" in w.check_label.text()
    finally:
        w.close()
    out["missing_column_highlight"] = "col C5 kind=missing"
    # (d) manual mapping dialog: rejects invalid duplicate, accepts valid small mapping
    dlg = ManualMappingDialog(None, board_rows=12, board_cols=12, sensor_rows=9, sensor_cols=9)
    try:
        dlg.rows_edit.setText("1,1," + ",".join(["3"] * 10))
        dlg.cols_edit.setText(",".join(str(i) for i in range(1, 10)) + ",x,x,x")
        dlg._accept()
        assert dlg.candidate is None and dlg.hint.text() != "", "invalid duplicate mapping must be rejected"
        dlg.rows_edit.setText("1,2,x,3,4,5,x,6,7,x,8,9")
        dlg.cols_edit.setText("1,2,x,3,4,5,6,x,7,8,x,9")
        dlg._accept()
        assert dlg.candidate is not None and dlg.candidate.mapping_complete
        assert dlg.candidate.unused_rows == (3, 7, 10) and dlg.candidate.unused_cols == (3, 8, 11)
    finally:
        dlg.close()
    out["manual_dialog"] = True
    return out


def test_wizard_small_array_unknown_confirm_swap_and_capacity():
    set_language("zh-CN")
    out = {}
    # (a) unknown active sets: unused chips unconfirmed; apply blocked until explicit confirm
    truth = small_truth(5)
    sim = WG.GestureSimulator(truth, WG.GestureSimConfig(rate_hz=100.0), seed=6)
    host = ScriptedHost(rate_hz=100.0, sid=60)
    w = make_wizard(host, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        w.small_cb.setChecked(True); pump(0.02)
        assert w.target_rows_spin.value() == 9 and w.target_cols_spin.value() == 9
        w.active_combo.setCurrentIndex(1); pump(0.02)
        assert "未知" in w.active_combo.currentText() and "绝不静默" in w.set_hint.text(), w.set_hint.text()
        assert w.rows_edit.isEnabled() is False
        ok, msg = w.start()
        assert ok, msg
        states = drive_flow(w, host, sim)
        assert states["after_v"] == STATE_CHECK and w.state == STATE_RESULT, (states, w.state)
        s = w.result_summary()
        cand = s["candidate"]
        assert cand["sensor_rows"] == 9 and cand["sensor_cols"] == 9 and cand["unused_rows"] == UNUSED_R and cand["unused_cols"] == UNUSED_C
        assert cand["unused_required"] is True and cand["unused_confirmed"] is False
        assert s["auto_applicable"] is False and w.apply_btn.isEnabled() is False
        assert "未接" in w._apply_block_reason(), w._apply_block_reason()
        for idx in (5, 8, 10):
            assert s["row_kinds"][idx] == "unconfirmed", (idx, s["row_kinds"][idx])
        for idx in (2, 7, 10):
            assert s["col_kinds"][idx] == "unconfirmed", (idx, s["col_kinds"][idx])
        assert "候选未用" in w.unused_label.text() and "需你确认" in w.unused_label.text(), w.unused_label.text()
        assert w.confirm_unused_btn.isVisible() and w.confirm_unused_btn.isEnabled()
        _scroll_to(w, w.result_card); pump(0.03)
        snap(w, "10b_07_small_unknown_unconfirmed_zh.png")
        # apply attempt before confirm refused, no host side effects
        ok_early, msg_early = w.apply()
        assert ok_early is False and host.applied == [] and "未接" in msg_early, (ok_early, msg_early)
        assert w.confirm_unused(True) is True
        s2 = w.result_summary()
        assert s2["candidate"]["auto_applicable"] is True and w.apply_btn.isEnabled() is True
        assert all(k != "unconfirmed" for k in s2["row_kinds"] + s2["col_kinds"])
        ok_apply, msg_apply = w.apply()
        assert ok_apply, msg_apply
        assert len(host.applied) == 1 and host.applied[0]["unused_rows"] == UNUSED_R and host.applied[0]["unused_cols"] == UNUSED_C
        assert host.applied[0]["sensor_rows"] == 9 and host.applied[0]["sensor_cols"] == 9 and host.stops == [host.sid]
    finally:
        w.close()
    out["unknown_unused_confirm"] = {"unused_rows": UNUSED_R, "unused_cols": UNUSED_C}
    # (b) known non-square 8x10 sets: dims + unused preserved; apply after check
    truth2 = small_truth(2, conn_r=[2, 4, 5, 7, 8, 9, 10, 12], conn_c=[1, 2, 3, 4, 5, 6, 8, 9, 10, 12])
    sim2 = WG.GestureSimulator(truth2, WG.GestureSimConfig(rate_hz=100.0), seed=3)
    host2 = ScriptedHost(rate_hz=100.0, sid=70)
    w2 = make_wizard(host2, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        w2.small_cb.setChecked(True); pump(0.02)
        w2.target_rows_spin.setValue(8); w2.target_cols_spin.setValue(10)
        w2.rows_edit.setText("2,4,5,7,8,9,10,12")
        w2.cols_edit.setText("1,2,3,4,5,6,8,9,10,12")
        pump(0.02)
        assert "已选行 8/8" in w2.set_hint.text() and "列 10/10" in w2.set_hint.text(), w2.set_hint.text()
        assert "余下 6 根" in w2.set_hint.text(), w2.set_hint.text()
        ok, msg = w2.start()
        assert ok, msg
        drive_flow(w2, host2, sim2)
        s = w2.result_summary()
        assert s["check_passed"] is True and s["auto_applicable"] is True
        cand = s["candidate"]
        assert cand["sensor_rows"] == 8 and cand["sensor_cols"] == 10
        assert cand["unused_rows"] == [1, 3, 6, 11] and cand["unused_cols"] == [7, 11]
        assert cand["unused_required"] is False and cand["unused_confirmed"] is True
        assert w2.apply_btn.isEnabled() is True
        ok_apply, _ = w2.apply()
        assert ok_apply and host2.applied[0]["sensor_size"] == {"rows": 8, "cols": 10}
    finally:
        w2.close()
    out["known_8x10"] = [8, 10]
    # (c) small axis-swap: swap + unused confirmations are both required
    truth3 = small_truth(0, axis_swap=True)
    sim3 = WG.GestureSimulator(truth3, WG.GestureSimConfig(rate_hz=100.0), seed=1)
    host3 = ScriptedHost(rate_hz=100.0, sid=80)
    w3 = make_wizard(host3, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        w3.small_cb.setChecked(True); pump(0.02)
        w3.active_combo.setCurrentIndex(1); pump(0.02)
        assert w3.start()[0]
        drive_flow(w3, host3, sim3)
        s = w3.result_summary()
        cand = s["candidate"]
        assert cand["axis_swap"] is True and cand["axis_swap_confirmed"] is False
        assert cand["unused_required"] is True and cand["unused_confirmed"] is False
        assert s["auto_applicable"] is False and w3.apply_btn.isEnabled() is False
        assert w3.confirm_swap_btn.isVisible() and w3.confirm_unused_btn.isVisible()
        assert "轴互换" in w3._apply_block_reason(), w3._apply_block_reason()
        w3.confirm_unused(True)
        assert w3.result_summary()["auto_applicable"] is False, "axis swap still unconfirmed"
        assert "轴互换" in w3.axis_swap_label.text() and "待你核对" in w3.axis_swap_label.text(), w3.axis_swap_label.text()
        assert w3.confirm_axis_swap(True) is True
        s2 = w3.result_summary()
        assert s2["candidate"]["axis_swap_confirmed"] is True and s2["auto_applicable"] is True
        assert w3.apply_btn.isEnabled() is True
        assert "已确认" in w3.axis_swap_label.text()
        ok_apply, msg_apply = w3.apply()
        assert ok_apply, msg_apply
        assert host3.applied[0]["axis_swap"] is True and host3.applied[0]["sensor_rows"] == 9 and host3.applied[0]["sensor_cols"] == 9
    finally:
        w3.close()
    out["small_axis_swap"] = True
    # (d) invalid target: 13x8 on 12x12 refused; mismatched known set refused; no session started
    host4 = ScriptedHost(rate_hz=100.0, sid=90)
    w4 = make_wizard(host4, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        w4.small_cb.setChecked(True); pump(0.02)
        w4.target_rows_spin.setValue(13); w4.target_cols_spin.setValue(8); pump(0.02)
        w4.active_combo.setCurrentIndex(1); pump(0.02)
        ok, msg = w4.start()
        assert ok is False and host4.starts == [] and w4.state == STATE_SETUP
        assert "超过" in msg or "容量" in msg or "范围" in msg, msg
        w4.target_rows_spin.setValue(9); w4.target_cols_spin.setValue(9)
        w4.active_combo.setCurrentIndex(0); w4.rows_edit.setText(",".join(str(i) for i in range(1, 9))); w4.cols_edit.setText(",".join(str(i) for i in range(1, 10)))
        pump(0.02)
        ok2, msg2 = w4.start()
        assert ok2 is False and host4.starts == [], (ok2, msg2)
        assert "不一致" in msg2 or "已接行" in msg2, msg2
    finally:
        w4.close()
    out["invalid_targets_refused"] = True
    return out


# ---------------------------------------------------------------------------
# 4. Bilingual + narrow screenshots | ZH: 中英与窄窗截图
# ---------------------------------------------------------------------------
def test_wizard_bilingual_narrow_screenshots():
    out = {}
    set_language("zh-CN")
    truth, sim = _sim_random(9)
    host = ScriptedHost(rate_hz=100.0, sid=100)
    w = make_wizard(host, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        assert w.start()[0]
        drive_flow(w, host, sim)
        assert w.state == STATE_RESULT and w.apply_btn.isEnabled()
        _scroll_to(w, w.result_card); pump(0.03)
        snap(w, "10b_04_result_pass_zh.png")
        # 520x360 narrow: wrapping action bar keeps cancel/apply reachable; no horizontal scroll
        w.resize(520, 360); pump(0.12)
        assert w.width() == 520 and w.height() == 360
        assert w.apply_btn.isVisible() and w.cancel_btn.isVisible(), "apply/cancel must stay visible at 520x360"
        hmax = w.scroll.horizontalScrollBar().maximum()
        assert hmax == 0, ("narrow horizontal scroll needed", hmax)
        _scroll_to(w, w.result_card); pump(0.05)
        snap(w, "10b_08_result_narrow_520x360_zh.png")
        w.resize(800, 480); pump(0.10)
        _scroll_to(w, w.result_card); pump(0.04)
        snap(w, "10b_09_result_800x480_zh.png")
        w.cancel()
    finally:
        w.close()
    # narrow setup screen
    host_n, _ = ScriptedHost(rate_hz=100.0, sid=101), None
    wn = make_wizard(host_n, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        wn.resize(520, 360); pump(0.12)
        assert wn.start_btn.isVisible() and wn.setup_card.isVisible()
        assert wn.scroll.horizontalScrollBar().maximum() == 0
        snap(wn, "10b_10_setup_narrow_520x360_zh.png")
    finally:
        wn.close()
    # English: fresh wizard after set_language; no ui.gesture.* missing keys
    set_language("en-US")
    I18N.reset_diagnostics()
    truth_en, sim_en = _sim_random(10)
    host_en = ScriptedHost(rate_hz=100.0, sid=110)
    we = make_wizard(host_en, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        assert "Choose the target size" in we.prompt_label.text(), we.prompt_label.text()
        assert "Start recognition capture" in we.start_btn.text()
        snap(we, "10b_11_setup_en.png")
        assert we.start()[0]
        host_en.deliver(we, sim_en.baseline_frames()); we.poll(); pump(0.02)
        assert we.state == STATE_SWIPE_H and "left edge" in we.prompt_label.text(), we.prompt_label.text()
        host_en.deliver(we, sim_en.swipe_frames("horizontal")); we.poll(); pump(0.02)
        assert "top edge" in we.prompt_label.text(), we.prompt_label.text()
        host_en.deliver(we, sim_en.swipe_frames("vertical")); we.poll(); pump(0.02)
        assert "L-shaped path" in we.prompt_label.text(), we.prompt_label.text()
        host_en.deliver(we, sim_en.check_frames("l")); we.poll(); pump(0.03)
        s = we.result_summary()
        assert we.state == STATE_RESULT and s["check_passed"] and s["auto_applicable"]
        assert "Board order" in we.order_board_title.text() and "Recognized" in we.order_recog_title.text()
        assert "Independent check passed" in we.check_label.text(), we.check_label.text()
        assert "Apply to this board" in we.apply_btn.text()
        _scroll_to(we, we.result_card); pump(0.03)
        snap(we, "10b_12_result_pass_en.png")
        missing = [k for k in I18N.missing_keys() if str(k[1]).startswith("ui.gesture.")]
        assert missing == [], ("missing gesture i18n keys", missing[:20])
        we.cancel()
    finally:
        we.close()
        set_language("zh-CN")
    out["languages"] = ["zh-CN", "en-US"]
    out["narrow"] = {"520x360": True, "800x480": True, "horizontal_scroll": 0}
    return out


# ---------------------------------------------------------------------------
# 5. Reuse / abort / locked semantics | ZH: 复用、 中止与锁定语义
# ---------------------------------------------------------------------------
def test_wizard_reuse_abort_and_locked():
    set_language("zh-CN")
    out = {}
    truth, sim = _sim_random(11)
    # (a) read-only reuse of an existing continuous stream: never starts/stops/re-rates it
    host = ScriptedHost(rate_hz=100.0, sid=55)
    host.external_start(rate_hz=100.0, sid=55)
    w = make_wizard(host, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        assert w.reuse_btn.isEnabled() and w.reuse_btn.isVisible()
        assert "只读复用" in w.setup_msg.text(), w.setup_msg.text()
        ok, msg = w.start(reuse=True)
        assert ok and w.owns_session is False and w.owned_sid == 55, (ok, msg, w.owned_sid)
        assert host.starts == [], "reuse must not START"
        assert w.state == STATE_BASELINE
        host.deliver(w, sim.baseline_frames()); w.poll(); pump(0.02)
        assert w.state == STATE_SWIPE_H and w.binding["sid"] == 55
        res = w.cancel()
        assert res["outcome"] == "cancelled" and host.stops == [], "reuse must never STOP"
        assert host.session_active is True and host.state == "capturing", "external session must keep running"
        assert w._listening is False
    finally:
        w.close()
    out["reuse"] = {"starts": 0, "stops": 0, "external_kept_running": True}
    # (b) own start refused while a session/stream is active
    host_b = ScriptedHost(rate_hz=100.0, sid=56)
    host_b.external_start(rate_hz=100.0, sid=56)
    wb = make_wizard(host_b, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        ok, msg = wb.start()
        assert ok is False and wb.state == STATE_SETUP and host_b.starts == []
        assert "正在采集" in msg or "busy" in msg.lower(), msg
        assert "已有连续流" in wb.setup_msg.text(), wb.setup_msg.text()
    finally:
        wb.close()
    # (c) recording lock: temp recognition session refused
    host_c = ScriptedHost(rate_hz=100.0, sid=57)
    host_c.recording = True
    wc = make_wizard(host_c, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
    try:
        ok, msg = wc.start()
        assert ok is False and host_c.starts == [] and "录制" in msg, (ok, msg)
    finally:
        wc.close()
    out["busy_and_recording_refused"] = True
    # (d) sid change: abort this round, never stop a session that is no longer ours
    def _started_wizard(sid_base=120):
        h = ScriptedHost(rate_hz=100.0, sid=sid_base)
        ww = make_wizard(h, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
        assert ww.start()[0]
        h.deliver(ww, sim.baseline_frames()); ww.poll(); pump(0.02)
        assert ww.state == STATE_SWIPE_H and ww.binding is not None
        return h, ww
    h, ww = _started_wizard(120)
    try:
        owned = ww.owned_sid
        h.sid = owned + 100
        ww.poll(); pump(0.02)
        assert ww.state == STATE_ABORTED, ww.state
        assert ww.last_abort["reason"] == "sid_changed" and h.stops == [], (ww.last_abort, h.stops)
        assert ww.candidate is None and ww._listening is False and h.applied == []
        assert "sid" in ww.msg_label.text(), ww.msg_label.text()
    finally:
        ww.close()
    out["sid_changed"] = {"aborted": True, "stopped": False}
    # (e) board change: abort this round, do not stop on the new board identity
    h, ww = _started_wizard(130)
    try:
        h.change_board()
        ww.poll(); pump(0.02)
        assert ww.state == STATE_ABORTED and ww.last_abort["reason"] == "board_changed", ww.last_abort
        assert h.stops == [], "must not stop on a different board key"
        assert ww._listening is False
    finally:
        ww.close()
    out["board_changed"] = {"aborted": True, "stopped": False}
    # (f) rate change: abort and stop the still-owned temp session
    h, ww = _started_wizard(140)
    try:
        owned = ww.owned_sid
        h.rate_hz = 25.0
        ww.poll(); pump(0.02)
        assert ww.state == STATE_ABORTED and ww.last_abort["reason"] == "rate_changed", ww.last_abort
        assert h.stops == [owned], (h.stops, owned)
        assert h.session_active is False
    finally:
        ww.close()
    out["rate_changed"] = {"aborted": True, "stopped_owned": True}
    # (g) disconnect: abort; no STOP is sent to a session that is already gone; wizard can restart
    h, ww = _started_wizard(150)
    try:
        h.disconnect()
        ww.poll(); pump(0.02)
        assert ww.state == STATE_ABORTED and ww.last_abort["reason"] == "disconnected", ww.last_abort
        assert h.stops == [], "no STOP after disconnect"
        # restartable from aborted state (setup card restored, fresh temp session)
        ww.small_cb.setChecked(False); pump(0.02)
        ok, msg = ww.start()
        assert ok and ww.state == STATE_BASELINE, (ok, msg, ww.state)
        ww.cancel()
    finally:
        ww.close()
    out["disconnected"] = {"aborted": True, "restartable": True}
    # (h) binding-change frame on the callback thread aborts round without touching other boards
    h, ww = _started_wizard(160)
    try:
        wrong = sim.swipe_frames("horizontal")[:1]
        h.sid = 999   # a different session now owns the board; our old sid is not ours to stop
        h.deliver(ww, wrong, sid=999)
        ww.poll(); pump(0.02)
        assert ww.state == STATE_ABORTED and ww.last_abort["reason"] == "binding_changed", ww.last_abort
        assert h.stops == [], "foreign sid frame must not trigger stop"
    finally:
        ww.close()
    out["foreign_frame"] = {"aborted": True, "stopped": False}
    return out


# ---------------------------------------------------------------------------
# 6. Real Engine + VirtualBoard listener / temp session / reuse | ZH: 真实 Engine 宿主联调
# ---------------------------------------------------------------------------
class FakeClock:
    def __init__(self, t=1000.0, base_us=1_000_000_000):
        self.t0, self.t, self.base_us, self.us = float(t), float(t), int(base_us), int(base_us)
    def sync(self):
        self.us = self.base_us + int(round((self.t - self.t0) * 1_000_000.0))
        return self.us
    def tick(self, engine, dt=0.01):
        self.t += float(dt); self.sync(); engine.tick(self.t); return self.t


def bind_clock(board, clock):
    board.now = lambda: clock.us
    return board


def enable_wire(board):
    board.wire = []
    board.out_frames = []
    orig_feed, orig_send, orig_take = board.feed, board._send, board.take_output
    def feed(port_index, data, now_us=None):
        try:
            fr = P.unpack_frame(bytes(data))
            board.wire.append((board.roles[port_index], fr))
        except Exception:
            board.wire.append(("raw", bytes(data)))
        return orig_feed(port_index, data, now_us)
    def send(port_index, frame, now):
        board.out_frames.append((board.roles[port_index], frame))
        return orig_send(port_index, frame, now)
    def take_output(port_index):
        data = orig_take(port_index)
        if data:
            try:
                st = P.Stream(); st.data_len = board.data_len
                for fr in st.feed(bytes(data)):
                    board.out_frames.append((board.roles[port_index], fr))
            except Exception:
                pass
        return data
    board.feed, board._send, board.take_output = feed, send, take_output
    return board


def boot_boards(*boards):
    clock = FakeClock()
    engine = Engine()
    for board in boards:
        bind_clock(board, clock)
        engine.add_simulator(board)
    for _ in range(800):
        clock.tick(engine, 0.01)
        if len(engine.boards) >= len(boards) and all(b.info is not None for b in engine.boards.values()):
            break
    assert len(engine.boards) == len(boards), (len(engine.boards), len(boards))
    keys = []
    for board in boards:
        uid_hex = board.uid.hex().upper()
        keys.append(next(k for k, b in engine.boards.items() if b.uid_hex == uid_hex))
    return engine, clock, keys, [engine.boards[k] for k in keys]


def drive_engine(engine, clock, seconds, step=0.01, until=None):
    end = clock.t + float(seconds)
    while clock.t < end:
        clock.tick(engine, step)
        APP.processEvents()
        if until is not None and until():
            return True
    return bool(until()) if until is not None else True


def board_frames(board, kind):
    return [fr for _role, fr in (getattr(board, "wire", []) or []) if getattr(fr, "kind", None) == kind]


def test_engine_host_real_engine_listener_start_stop_reuse():
    set_language("zh-CN")
    truth_const = WG.GestureTruth.from_permutations(12, 12, WG._perm(1, 12, 1), WG._perm(1, 12, 2))
    sim_const = WG.GestureSimulator(truth_const, WG.GestureSimConfig(rate_hz=100.0), seed=2)
    const_codes = sim_const.baseline_frames()[0].codes.reshape(12, 12).copy()
    board_a = enable_wire(S.make_l1(uid=bytes([0x61]) * 12, roles=(1,)))
    board_b = enable_wire(S.make_l1(uid=bytes([0x62]) * 12, roles=(1,)))
    board_a._matrix = lambda phase: const_codes.copy()
    board_b._matrix = lambda phase: const_codes.copy()
    engine, clock, keys, recs = boot_boards(board_a, board_b)
    key_a, key_b = keys[0], keys[1]
    br_a, br_b = recs[0], recs[1]
    w = None
    w2 = None
    w3 = None
    w4 = None
    try:
        assert br_a.state == "idle" and br_b.state == "idle"
        assert engine.data_listeners == []
        host = EngineGestureHost(engine, key_a, label="L1", recommended_rate_hz=100.0)
        snap0 = host.snapshot()
        assert snap0["available"] and snap0["rows"] == 12 and snap0["cols"] == 12 and snap0["recommended_rate_hz"] == 100.0
        w = make_wizard(host, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
        ok, msg = w.start(100.0)
        assert ok, msg
        assert w.state == STATE_BASELINE and w.owns_session is True
        assert len(engine.data_listeners) == 1 and engine.data_listeners[0] == w.on_engine_frame
        # real Engine START + real VirtualBoard DATA frames -> listener -> recognizer baseline (>=1 s, >=10 frames)
        ready = drive_engine(engine, clock, 2.6, 0.01, until=lambda: (w.poll(), w.state == STATE_SWIPE_H)[1])
        assert ready, (w.state, br_a.state, br_a.frames_total, w.msg_label.text())
        assert br_a.state == "capturing" and br_a.session is not None and br_a.session.active
        assert w.binding is not None and w.binding["sid"] == br_a.session.sid and w.owned_sid == br_a.session.sid
        bs = w.recognizer.baseline_status()
        assert bs["ok"] and bs["frames"] >= 10 and bs["duration_s"] >= 1.0, {k: bs[k] for k in ("frames", "duration_s", "ok")}
        assert w.guide.mode == "horizontal" and "左边缘" in w.prompt_label.text()
        assert br_a.recorder is None and br_a.recording_dir is None, "temporary session must not record"
        assert br_b.state == "idle" and board_frames(board_b, P.START) == [] and board_frames(board_b, P.STOP) == [], "other board untouched"
        starts_a = board_frames(board_a, P.START)
        assert len(starts_a) == 1 and board_frames(board_a, P.STOP) == []
        sp = P.START_STRUCT.unpack(starts_a[0].payload)
        assert sp[4] == 100000, ("START payload mhz", sp)
        snap(w, "10b_13_engine_baseline_zh.png")
        owned_sid = int(br_a.session.sid)
        res = w.cancel()
        assert res["outcome"] == "cancelled" and res["stop"]["stopped"] is True, res
        idle = drive_engine(engine, clock, 1.5, 0.01, until=lambda: br_a.state == "idle" and not (br_a.session and br_a.session.active))
        assert idle, (br_a.state, br_a.last_error)
        stops_a = board_frames(board_a, P.STOP)
        assert len(stops_a) == 1 and stops_a[0].sid == owned_sid and owned_sid != 0, [s.sid for s in stops_a]
        assert len(board_frames(board_a, P.START)) == 1, "cancel must not START anything"
        assert engine.data_listeners == [], "listener must be removed"
        assert br_b.state == "idle" and board_frames(board_b, P.START) == [] and board_frames(board_b, P.STOP) == []
        # reuse existing continuous stream read-only: never START/STOP/re-rate it; cancel leaves it running
        ok_ext, msg_ext = engine.start_capture(key_a, mode=2, single=False, mhz=100000, direction=1)
        assert ok_ext, msg_ext
        assert drive_engine(engine, clock, 1.0, 0.01, until=lambda: br_a.state == "capturing" and br_a.latest_codes is not None)
        starts_before = len(board_frames(board_a, P.START))
        stops_before = len(board_frames(board_a, P.STOP))
        host2 = EngineGestureHost(engine, key_a, label="L1", recommended_rate_hz=100.0)
        assert host2.snapshot()["can_reuse"] is True
        w2 = make_wizard(host2, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
        ok2, msg2 = w2.start(reuse=True)
        assert ok2 and w2.owns_session is False and w2.owned_sid == br_a.session.sid, (ok2, msg2)
        assert len(board_frames(board_a, P.START)) == starts_before, "reuse must not send START"
        fed = drive_engine(engine, clock, 0.5, 0.01, until=lambda: (w2.poll(), w2.recognizer is not None and w2.recognizer.counters["baseline_frames"] >= 10)[1])
        assert fed and w2.recognizer is not None and w2.recognizer.counters["baseline_frames"] >= 10
        res2 = w2.cancel()
        assert res2["outcome"] == "cancelled" and res2["stop"].get("stopped") is False, res2
        assert len(board_frames(board_a, P.STOP)) == stops_before, "reuse cancel must not send STOP"
        assert br_a.state == "capturing" and br_a.session is not None and br_a.session.active, "external stream keeps running"
        assert engine.data_listeners == []
        # busy: own start refused while external stream active
        host3 = EngineGestureHost(engine, key_a, label="L1", recommended_rate_hz=100.0)
        w3 = make_wizard(host3, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
        ok3, msg3 = w3.start()
        assert ok3 is False and "正在采集" in msg3, (ok3, msg3)
        assert len(board_frames(board_a, P.START)) == starts_before
        # stop external session normally, then recording lock check
        engine.stop_capture(key_a)
        assert drive_engine(engine, clock, 1.5, 0.01, until=lambda: br_a.state == "idle" and not (br_a.session and br_a.session.active))
        assert len(board_frames(board_a, P.STOP)) == stops_before + 1
        br_a.recorder = SimpleNamespace(n=0)
        host4 = EngineGestureHost(engine, key_a, label="L1", recommended_rate_hz=100.0)
        w4 = make_wizard(host4, board_rows=12, board_cols=12, source="sim", rate_hz=100.0)
        ok4, msg4 = w4.start()
        assert ok4 is False and "录制" in msg4, (ok4, msg4)
        br_a.recorder = None
        # missing board host
        host5 = EngineGestureHost(engine, "no-such-board")
        assert host5.snapshot()["available"] is False
        w5 = GestureWizardPanel(host5, board_rows=12, board_cols=12, rate_hz=100.0)
        ok5, msg5 = w5.start()
        assert ok5 is False and w5.state == STATE_SETUP
        w5.close()
        return {"listener_calls_frame_rate": 100, "baseline_ready": True, "baseline_frames": bs["frames"],
                "start_payload_mhz": sp[4], "owned_stop_sid": owned_sid, "stops": 1,
                "reuse": {"starts": 0, "stops": 0, "external_running": True},
                "other_board_untouched": True, "no_recorder": True, "recording_refused": True, "busy_refused": True}
    finally:
        for x in (w, w2, w3, w4):
            if x is not None:
                try: x.close()
                except Exception: pass
        try:
            engine.shutdown()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 7. Lead MainWindow integration smoke | ZH: Lead MainWindow 入口联调冒烟
# ---------------------------------------------------------------------------
def test_mainwindow_entry_integration_smoke():
    """ZH: 核对 lead 已接入的 MainWindow 入口/宿主：侧栏按钮 gestureOpenBtn、_open_gesture_wizard、真实 Engine 临时会话、无录制、取消 STOP 与 _gesture_dialog 清理。
    EN: Check lead MainWindow entry/host: sidebar button gestureOpenBtn, _open_gesture_wizard, real Engine temp session, no recording, cancel STOP and _gesture_dialog cleanup."""
    set_language("zh-CN")
    from PySide6.QtCore import QSettings
    from arrayreader.ui import mainwindow as UI
    root = Path(tempfile.mkdtemp(prefix="wb10b_mw_"))
    qs = QSettings(str(root / "settings.ini"), QSettings.IniFormat)
    qs.setValue("theme", "lavender"); qs.setValue("ui/language", "zh-CN"); qs.setValue("ui/font_scale", 100); qs.sync()
    engine = Engine()
    w = UI.MainWindow(qs, engine=engine, auto_update_check=False, poll_update_close=False, software_service=None)
    w.resize(1280, 800); w.show(); pump(0.25)
    try:
        btn = getattr(w, "wiring_gesture_btn", None)
        assert btn is not None and btn.objectName() == "gestureOpenBtn", "lead sidebar gesture entry missing"
        engine.add_simulator(S.make_l1(uid=bytes([0x71]) * 12, roles=(1,)))
        for _ in range(120):
            pump(0.05)
            if engine.boards and all(b.info is not None for b in engine.boards.values()):
                break
        key, br = next(iter(engine.boards.items()))
        assert w.selected_key == key, (w.selected_key, key)
        snap(w, "10b_14_mainwindow_entry_zh.png")
        dlg = w._open_gesture_wizard(); pump(0.22)
        assert dlg is not None and dlg.isVisible(), "lead _open_gesture_wizard must open the wizard dialog"
        panel = dlg.panel
        assert panel.state == STATE_SETUP and type(panel.host).__name__ == "EngineGestureHost"
        assert panel.board_rows == 12 and panel.board_cols == 12 and panel.source == "sim"
        assert abs(float(panel.rate_spin.value()) - 100.0) < 0.01, "L1 12x12 default rate should be 100 Hz"
        ok, msg = panel.start()
        assert ok, msg
        for _ in range(80):
            pump(0.05)
            if br.state == "capturing" and br.session is not None and br.session.active:
                break
        assert br.state == "capturing" and br.recorder is None, (br.state, br.last_error)
        pump(0.35); panel.poll()
        assert panel.owned_sid == br.session.sid and panel.recognizer is not None
        assert panel._listening is True and len(engine.data_listeners) == 1
        res = panel.cancel(); pump(0.2)
        assert res["outcome"] == "cancelled" and res["stop"]["stopped"] is True, res
        for _ in range(80):
            pump(0.05)
            if br.state == "idle":
                break
        assert br.state == "idle" and br.recorder is None, br.state
        assert getattr(w, "_gesture_dialog", None) is None, "lead cleanup must clear _gesture_dialog after cancel"
        assert engine.data_listeners == []
        return {"button": "gestureOpenBtn", "dialog_opened": True, "rate_default": 100.0,
                "temp_session_owned": True, "temp_session_stopped": True, "lead_cleanup": True,
                "no_recorder": True}
    finally:
        try:
            if getattr(w, "_gesture_dialog", None) is not None:
                w._gesture_dialog.panel.cancel()
            w._closed = True; w.timer.stop(); w.hide(); engine.shutdown(); pump(0.06)
            w.deleteLater(); pump(0.06)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Main | ZH: 结果汇总与证据 JSON
# ---------------------------------------------------------------------------
def main():
    OUT.mkdir(parents=True, exist_ok=True)
    SHOTS.mkdir(parents=True, exist_ok=True)
    only = {s.strip() for s in os.environ.get("WB10B_ONLY", "").split(",") if s.strip()}
    tests = (
        ("algorithm_reference_and_edge_cases", test_algorithm_reference_and_edge_cases),
        ("small_array_13_support", test_small_array_13_support),
        ("guidance_geometry_manual_and_queues", test_guidance_geometry_manual_and_queues),
        ("wizard_full_flow_apply_cancel_replay", test_wizard_full_flow_apply_cancel_replay),
        ("wizard_check_failure_retry_conflict_and_manual", test_wizard_check_failure_retry_conflict_and_manual),
        ("wizard_small_array_unknown_confirm_swap_and_capacity", test_wizard_small_array_unknown_confirm_swap_and_capacity),
        ("wizard_bilingual_narrow_screenshots", test_wizard_bilingual_narrow_screenshots),
        ("wizard_reuse_abort_and_locked", test_wizard_reuse_abort_and_locked),
        ("engine_host_real_engine_listener_start_stop_reuse", test_engine_host_real_engine_listener_start_stop_reuse),
        ("mainwindow_entry_integration_smoke", test_mainwindow_entry_integration_smoke),
    )
    for name, fn in tests:
        if only and name not in only:
            continue
        note(name, fn)
    ok = all(v["passed"] for v in RES.values()) and bool(RES)
    screens = sorted(p.name for p in SHOTS.glob("*.png"))
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "platform": os.environ.get("QT_QPA_PLATFORM", ""), "python": sys.version.split()[0],
           "numpy": np.__version__, "pyside": getattr(__import__("PySide6"), "__version__", "?"),
           "languages": ["zh-CN", "en-US"], "window_sizes": [[1100, 860], [800, 480], [520, 360]],
           "simulation_only": True, "screenshots": screens, "screenshots_dir": str(SHOTS),
           "results": RES}
    text = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    (EVIDENCE / "workbench10b_gesture_result.json").write_text(text, encoding="utf-8")
    if OUT != EVIDENCE:
        (OUT / "workbench10b_gesture_result.json").write_text(text, encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"],
                      "failed": [k for k, v in RES.items() if not v["passed"]], "screenshots": len(screens)}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
