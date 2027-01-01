"""ZH: 更新与交互修正01 / A_返修02 · P0-2 主窗口真实事件循环下的重复请求退出与双实例交接回归。
EN: Update & Interaction 01 / A rework 02 · P0-2 duplicate-request exit and two-instance handoff regression on the real main-window event loop.

范围：真实 MainWindow + QApplication 事件循环；真实 update_launcher 结果分类；双实例替身使用真实启动器与 fake spawn
（同一测试进程内两个窗口共享 PID，属替身边界；不启动真实安装器、不读写真实用户目录/缓存/进程/板卡、不联网、不打包）。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
WORKER_MODE = "--ui-first-worker" in sys.argv
EVIDENCE = ROOT / "08_验证" / "待复验" / "更新与交互修正01" / "A_返修04" / "evidence" / "exit_ui"


def _atomic_json(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp-%d-%d" % (os.getpid(), int(time.time() * 1000) % 100000))
    tmp.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True, default=str), encoding="utf-8")
    os.replace(tmp, p)


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _wait_file(path, timeout, desc):
    end = time.monotonic() + float(timeout)
    while time.monotonic() < end:
        if Path(path).is_file():
            return Path(path)
        time.sleep(0.01)
    raise AssertionError("timed out waiting for %s (%.1fs): %s" % (desc, timeout, path))


def _ui_first_worker_main():
    """First party paused after lock+config are written but before state (publication window)."""
    idx = sys.argv.index("--ui-first-worker")
    spec = _read_json(sys.argv[idx + 1])
    sys.path.insert(0, str(SRC))
    from arrayreader import update_handoff as H
    from arrayreader import update_launcher as L

    plan = _read_json(spec["plan_path"])
    state_dir = spec["state_dir"]
    cache = spec["cache_dir"]
    app_dir = spec["app_dir"]
    ready = spec["ready_file"]
    release = spec["release_file"]
    finish = spec["finish_file"]
    result_file = spec["result_file"]
    paths = L.handoff_paths(state_dir=state_dir)
    target = os.path.normcase(os.path.abspath(str(paths["state"])))
    orig_write = L._atomic_write_json
    signaled = [False]

    def wrapped_write(path, obj, *a, **k):
        try:
            hit = os.path.normcase(os.path.abspath(str(path))) == target
        except Exception:
            hit = False
        if hit and not signaled[0]:
            signaled[0] = True
            _atomic_json(ready, {"pid": os.getpid(), "stage": "before_state", "at": time.time()})
            end = time.monotonic() + 30.0
            while time.monotonic() < end:
                if Path(release).is_file():
                    break
                time.sleep(0.01)
        return orig_write(path, obj, *a, **k)

    L._atomic_write_json = wrapped_write
    spawn_calls = []

    class _FakeProc:
        def __init__(self, pid):
            self.pid = pid

    def spawn(argv):
        spawn_calls.append(list(argv))
        return _FakeProc(os.getpid())

    result = {"role": "first", "mode": "before_state", "pid": os.getpid(), "ok": False, "started": False,
              "spawn_count": 0}
    t0 = time.monotonic()
    try:
        res = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn,
                                      notify=lambda *a: None, timeout=10.0, state_dir=state_dir, app_dir=app_dir)
        result.update({"ok": True, "started": bool(res.get("started")), "duplicate": bool(res.get("duplicate")),
                       "outcome": res.get("outcome"), "status": res.get("status"),
                       "launcher_pid": res.get("launcher_pid"), "spawn_count": len(spawn_calls)})
    except H.HandoffError as exc:
        insp = getattr(exc, "inspection", None) or {}
        result.update({"ok": False, "error_code": exc.code, "error": str(exc),
                       "inspection_state": insp.get("state"), "inspection_code": insp.get("code"),
                       "spawn_count": len(spawn_calls)})
    except Exception as exc:
        result.update({"ok": False, "error_code": type(exc).__name__, "error": str(exc),
                       "spawn_count": len(spawn_calls)})
    result["elapsed"] = round(time.monotonic() - t0, 3)
    _atomic_json(result_file, result)
    end = time.monotonic() + 20.0
    while time.monotonic() < end and not Path(finish).is_file():
        time.sleep(0.01)
    print(json.dumps(result, ensure_ascii=True), flush=True)
    return 0


if WORKER_MODE:
    raise SystemExit(_ui_first_worker_main())


os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))
import importlib.util  # noqa: E402

spec0 = importlib.util.spec_from_file_location("ar_feedback_ui_helpers_for_rework", HERE / "test_feedback01_update_ui.py")
T = importlib.util.module_from_spec(spec0)
spec0.loader.exec_module(T)
from PySide6.QtCore import QSettings, QTimer  # noqa: E402
from arrayreader import update_handoff as H  # noqa: E402
from arrayreader import update_launcher as L  # noqa: E402
from arrayreader.ui import mainwindow as UI  # noqa: E402
from arrayreader.ui import update_dialogs as UD  # noqa: E402
from arrayreader.update_handoff import HandoffError  # noqa: E402
from arrayreader.version import APP_VERSION  # noqa: E402


class _FakeProc:
    def __init__(self, pid):
        self.pid = pid


def _instrument_exit(w):
    metric = {"exit_requests": 0, "close_calls": 0, "exit_request_times": [], "close_times": []}
    orig_cfu = w._close_for_update

    def counted_cfu():
        metric["exit_requests"] += 1
        metric["exit_request_times"].append(time.monotonic())
        return orig_cfu()

    w._close_for_update = counted_cfu
    orig_close = w.close

    def counted_close(*a, **k):
        metric["close_calls"] += 1
        metric["close_times"].append(time.monotonic())
        return orig_close(*a, **k)

    w.close = counted_close
    return metric


def _tick_timer(interval=20):
    ticks = {"n": 0}
    timer = QTimer()
    timer.setInterval(int(interval))

    def tick():
        ticks["n"] += 1

    timer.timeout.connect(tick)
    timer.start()
    return timer, ticks


def _new_service(folder, qs_name, cat, cache_name):
    folder = Path(folder)
    qs = QSettings(str(folder / qs_name), QSettings.IniFormat)
    off = {"stable": {"url": str(cat), "launched": True}, "beta": {"url": "", "launched": False}}
    svc = T.S.SoftwareUpdateService(qs, folder / cache_name, host_version=APP_VERSION, trust=T.TRUST,
                                    platform_info=T.PINST, protocol="1.0", official_sources=off)
    svc.check_async(manual=True)
    assert svc.wait_check(5.0), (svc.error, svc.checking)
    dec = svc.decision()
    assert dec.get("state") == "update_available", dec
    return qs, svc


def _two_windows(folder, qs, svc):
    folder = Path(folder)
    cat = folder / "source" / "stable.json"
    qs_b, svc_b = _new_service(folder, "settings_b.ini", cat, "swcache_b")
    w_a = T._win(folder, qs, svc)
    w_b = T._win(folder, qs_b, svc_b)
    return w_a, w_b, qs_b


def _forbidden_spawn(rec, who="forbidden"):
    def spawn(argv):
        rec.append({"who": who, "argv": list(argv)})
        raise AssertionError("spawn must not be called: " + who)

    return spawn


def _success_spawn(rec, who="success"):
    def spawn(argv):
        rec.append({"who": who, "argv": list(argv)})
        return _FakeProc(os.getpid())

    return spawn


def _fail_spawn(rec, who="fail"):
    def spawn(argv):
        rec.append({"who": who, "argv": list(argv)})
        raise OSError("standin spawn failure for rework UI test (no process created)")

    return spawn


def _fail_then_success_spawn(fail_rec, success_rec):
    state = {"n": 0}

    def spawn(argv):
        state["n"] += 1
        if state["n"] == 1:
            fail_rec.append({"call": 1, "who": "A-first", "argv": list(argv)})
            raise OSError("standin spawn failure for rework UI test (no process created)")
        if state["n"] == 2:
            success_rec.append({"call": 2, "who": "B-retry", "argv": list(argv)})
            return _FakeProc(os.getpid())
        raise AssertionError("unexpected extra spawn call " + str(state["n"]))

    return spawn


def _patch_launcher(spawn, calls, state_dir, app_s):
    """Patch the real launcher entry so the production MainWindow._launch_update_handoff (including wait_tick wiring) is exercised."""
    orig = L.launch_update_handoff

    def launch(plan, *, pid=None, cache_dir=None, wait_tick=None, **kwargs):
        calls.append({"identity": str(plan.get("identity") or ""), "version": str(plan.get("version") or ""),
                      "wait_tick": callable(wait_tick)})
        return orig(plan, pid=os.getpid() if pid is None else pid,
                    cache_dir=cache_dir or plan.get("cache_dir"), state_dir=state_dir, app_dir=app_s,
                    spawn=spawn, notify=lambda *a: None, timeout=10.0, wait_tick=wait_tick)

    L.launch_update_handoff = launch

    def restore():
        L.launch_update_handoff = orig

    return restore


def _qs_workspace(qs_file):
    qs = QSettings(str(qs_file), QSettings.IniFormat)
    raw = qs.value("workspace/state", "")
    if not raw:
        return None, qs
    try:
        return json.loads(str(raw)), qs
    except Exception:
        return None, qs


def _save_case(name, payload):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    _atomic_json(EVIDENCE / (name + ".json"), payload)


def _assert_overlay(w, state, expected_text, *, details=True, label=""):
    "ZH: 断言主窗口普通复用/准备/待确认提示显示在既有状态栏任务项与详情层，而不是模态警告；返回快照便于证据记录。 EN: Assert ordinary reuse/preparing/pending notice is shown in the existing status-bar task item and details instead of a modal warning; returns the snapshot for evidence."
    bg = getattr(w, "update_background", None)
    assert bg is not None, (label, "coordinator missing")
    snap = bg.snapshot()
    assert snap.get("handoff_state") == state, (label, snap.get("handoff_state"), state)
    assert snap.get("handoff_notice") == expected_text, (label, snap.get("handoff_notice"), expected_text)
    assert snap.get("strip_visible") is True, (label, snap)
    assert snap.get("status_item_parent_is_statusbar") is True, (label, snap)
    if details:
        assert snap.get("details_panel_visible") is True, (label, snap)
    strip = bg.strip()
    assert strip.lbl_summary.text() == expected_text, (label, strip.lbl_summary.text(), expected_text)
    return snap


def test_handoff_outcome_matrix():
    "ZH: 统一结果分类矩阵：仅确认 started 允许退出；duplicate/preparing/reused/失败/取消均不退出。 EN: Unified outcome matrix: only confirmed started may exit; duplicate/preparing/reused/failure/cancel never exit."
    with tempfile.TemporaryDirectory(prefix="rework_outcome_") as td:
        folder = Path(td)
        _qs, _svc, plan, _path, _cache = T._make_plan(folder)
        paths = L.handoff_paths(state_dir=folder / "state")
        preparing = L._duplicate_result(plan, paths, {"status": "starting", "launcher_pid": None})
        reused = L._duplicate_result(plan, paths, {"status": "waiting", "launcher_pid": 4242},
                                     lock={"stage": "confirmed", "launcher_pid": 4242})
        cases = [
            ("real_started", {"ok": True, "started": True, "duplicate": False, "outcome": "started", "exit_allowed": True}, "started"),
            ("legacy_started", {"ok": True, "started": True}, "started"),
            ("preparing_duplicate", preparing, "preparing"),
            ("reused_duplicate", reused, "reused"),
            ("started_but_no_exit", {"ok": True, "started": True, "exit_allowed": False}, "preparing"),
            ("unconfirmed", {"ok": True, "started": False}, "preparing"),
            ("pending_confirm", {"ok": True, "started": False, "outcome": "confirming", "exit_allowed": False,
                                 "pending_confirmation": True, "confirmation_pending": True}, "confirming"),
            ("started_but_refused_outcome", {"ok": True, "started": True, "outcome": "started", "exit_allowed": False}, "preparing"),
            ("started_false_with_started_outcome", {"ok": True, "started": False, "outcome": "started"}, "preparing"),
            ("pending_flag_overrides_started", {"ok": True, "started": True, "outcome": "started",
                                                "exit_allowed": True, "pending_confirmation": True}, "confirming"),
            ("confirming_outcome_only", {"ok": True, "started": False, "outcome": "confirming", "exit_allowed": True}, "confirming"),
            ("previous_failed", {"ok": True, "started": False, "outcome": "previous_failed"}, "previous_failed"),
            ("cancelled", {"ok": True, "started": False, "outcome": "cancelled"}, "cancelled"),
            ("failed", {"ok": False, "error": "x"}, "failed"),
            ("none", None, "failed"),
            ("non_dict_legacy", {"ok": True, "result": True}, "failed"),
        ]
        out = {}
        for name, info, expected in cases:
            got = UI.MainWindow._handoff_outcome(info)
            assert got == expected, (name, got, expected)
            out[name] = got
        assert UI.MainWindow._handoff_outcome(preparing) == "preparing" and preparing.get("exit_allowed") is False
        assert UI.MainWindow._handoff_outcome(reused) == "reused" and reused.get("exit_allowed") is False
        conflict_prev = HandoffError("prev failed", "handoff_previous_failed")
        conflict_prev.inspection = {"state": "ended", "code": "ended_failed"}
        assert UI.MainWindow._is_handoff_conflict_error(conflict_prev) is False
        for code in ("handoff_in_progress", "handoff_uncertain", "handoff_foreign", "handoff_access_denied",
                     "handoff_archive_failed", "handoff_mutex_unavailable", "handoff_archive_unsafe"):
            assert UI.MainWindow._is_handoff_conflict_error(HandoffError("x", code)) is True, code
        assert UI.MainWindow._is_handoff_conflict_error(HandoffError("x", "launcher_spawn_failed")) is False
        msg = UI.MainWindow._handoff_outcome_message(None, "preparing", {"status": "starting", "launcher_pid": None})
        assert msg == T.tr("ui.update.handoff.preparing") and msg, msg
        for outcome, key in (("reused", "ui.update.handoff.reused"), ("preparing", "ui.update.handoff.preparing"),
                             ("previous_failed", "ui.update.handoff.previous_failed"),
                             ("confirming", "ui.update.handoff.confirming"),
                             ("confirming_slow", "ui.update.handoff.confirming_slow"),
                             ("cancelled", "ui.update.handoff.cancelled_notice"),
                             ("cancelled_notice", "ui.update.handoff.cancelled_notice")):
            assert UI.MainWindow._handoff_outcome_message(None, outcome) == T.tr(key), outcome
        rec = {"matrix": out, "previous_failed_has_inspection_but_not_conflict": True,
               "localised_keys": [k for k in ("ui.update.handoff.reused", "ui.update.handoff.preparing",
                                              "ui.update.handoff.previous_failed", "ui.update.handoff.confirming",
                                              "ui.update.handoff.cancelled_notice")]}
        _save_case("outcome_matrix", rec)
        return rec


def test_duplicate_preparing_does_not_exit_window_real_loop():
    "ZH: 主验收注入 starting 无 launcher_pid 的 duplicate：真实事件循环下窗口保持、退出请求 0、close 0、本地化提示、可交互、工作区保留；未确认启动的旧式返回同样不退出。 EN: Injecting the main-acceptance starting duplicate without launcher_pid: on the real event loop the window stays, exit requests 0, close 0, localised notice, still interactive, workspace preserved; legacy unconfirmed returns also never exit."
    with tempfile.TemporaryDirectory(prefix="rework_dup_") as td:
        folder = Path(td)
        qs, svc, plan, _path, cache = T._make_plan(folder)
        w = T._win(folder, qs, svc)
        errors = []
        metrics = _instrument_exit(w)
        launches = []
        warnings = []
        w._show_install_error = lambda msg: errors.append(str(msg))
        orig_warning = UI.QMessageBox.warning
        UI.QMessageBox.warning = lambda *a, **k: warnings.append(str(a[-1]) if a else "")
        timer, ticks = _tick_timer(20)
        try:
            w._set_page(UI.PAGE_HEAT)
            T._pump(0.1)
            ws_before = w._workspace_model.snapshot()
            ws_saved_before, _ = _qs_workspace(folder / "settings.ini")
            assert ws_saved_before is not None, "workspace must be saved before handoff attempt"
            sd = folder / "injected_state"
            paths = L.handoff_paths(state_dir=sd)
            dup = L._duplicate_result(plan, paths, {"status": "starting", "launcher_pid": None})
            assert dup["outcome"] == "preparing" and dup["exit_allowed"] is False, dup
            w._launch_update_handoff = lambda p, **k: (launches.append(dict(p)) or dict(dup))
            ticks0 = ticks["n"]
            begin = w._begin_install_exit(plan)
            T._pump(0.45)
            ticks_after = ticks["n"] - ticks0
            assert begin is False, "duplicate/preparing must never report success"
            assert w.isVisible(), "window must remain visible after preparing duplicate"
            assert w._install_exit_active is False and w._install_exit_in_progress is False
            assert w._update_handoff_state == "preparing" and w._update_handoff_notice_text == T.tr("ui.update.handoff.preparing")
            assert w._last_handoff_info and w._last_handoff_info.get("outcome") == "preparing"
            assert w._last_handoff_info.get("exit_allowed") is False
            assert errors == [] and warnings == [], (errors, warnings)
            snap1 = _assert_overlay(w, "preparing", T.tr("ui.update.handoff.preparing"), label="preparing-injected")
            assert "准备" in snap1["handoff_notice"] and len(snap1["handoff_notice"]) <= 40
            assert metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
            assert len(launches) == 1 and launches[0].get("identity") == plan.get("identity")
            assert ticks_after >= 5, ("event loop must keep ticking", ticks_after)
            assert w._workspace_model.snapshot() == ws_before, "workspace model must not be lost"
            ws_saved_after, qs_now = _qs_workspace(folder / "settings.ini")
            assert ws_saved_after == ws_before, (ws_saved_after, ws_before)
            w._set_page(UI.PAGE_TREND)
            T._pump(0.08)
            assert w.page == UI.PAGE_TREND and w.isVisible(), "window must stay interactive"
            # Legacy ok=True, started=False (no outcome flags) must also not exit.
            w._launch_update_handoff = lambda p, **k: (launches.append(dict(p)) or {"ok": True, "started": False})
            assert w._begin_install_exit(plan) is False
            T._pump(0.25)
            assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0
            assert len(launches) == 2 and errors == [] and warnings == [], (launches, errors, warnings)
            assert w._update_handoff_state == "preparing"
            _assert_overlay(w, "preparing", T.tr("ui.update.handoff.preparing"), label="preparing-legacy")
            # started=True but exit_allowed=False is not permission to exit either.
            w._launch_update_handoff = lambda p, **k: (launches.append(dict(p)) or {"ok": True, "started": True, "exit_allowed": False})
            assert w._begin_install_exit(plan) is False
            T._pump(0.25)
            assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0
            assert len(launches) == 3 and errors == [] and warnings == [], (launches, errors, warnings)
            _assert_overlay(w, "preparing", T.tr("ui.update.handoff.preparing"), label="preparing-no-exit")
            rec = {"injected_outcome": dup["outcome"], "duplicate_begin": bool(begin),
                   "window_visible": w.isVisible(), "exit_requests": metrics["exit_requests"],
                   "close_calls": metrics["close_calls"], "launches": len(launches),
                   "qt_ticks_during_pump": ticks_after, "errors": list(errors), "warning_calls": len(warnings),
                   "statusbar_strip_visible": snap1["strip_visible"], "details_visible": snap1["details_panel_visible"],
                   "handoff_state": w._update_handoff_state, "handoff_notice": w._update_handoff_notice_text,
                   "workspace_preserved": ws_saved_after == ws_before,
                   "legacy_started_false_stays_open": True, "started_true_exit_allowed_false_stays_open": True,
                   "real_installer_starts": 0}
            _save_case("duplicate_preparing_not_exit", rec)
            return rec
        finally:
            UI.QMessageBox.warning = orig_warning
            timer.stop()
            T._close_win(w)


def test_single_window_real_launch_success_exits_once():
    "ZH: 本窗口通过真实启动器+替身 spawn 成功交接时仍正常退出一次（退出请求 1、实际 close 1、spawn 1）。 EN: A real-launcher/fake-spawn handoff by this window still exits once (1 exit request, 1 actual close, 1 spawn)."
    with tempfile.TemporaryDirectory(prefix="rework_single_ok_") as td:
        folder = Path(td)
        qs, svc, plan, _path, cache = T._make_plan(folder)
        w = T._win(folder, qs, svc)
        errors = []
        metrics = _instrument_exit(w)
        w._show_install_error = lambda msg: errors.append(str(msg))
        sd = folder / "handoff_state"
        app = folder / "install"
        app.mkdir()
        app_s = H.canonical_app_dir(app)
        spawn_rec = []
        calls = []
        restore = _patch_launcher(_success_spawn(spawn_rec, "single"), calls, sd, app_s)
        try:
            w._set_page(UI.PAGE_HEAT)
            T._pump(0.1)
            ws_before = w._workspace_model.snapshot()
            begin = w._begin_install_exit(plan)
            assert begin is True, errors
            assert T._wait(lambda: not w.isVisible(), 3.0), "window must close after started handoff"
            T._pump(0.15)
            assert metrics["exit_requests"] == 1 and metrics["close_calls"] == 1, metrics
            assert len(calls) == 1 and len(spawn_rec) == 1, (calls, spawn_rec)
            assert not errors, errors
            assert w._last_handoff_info and w._last_handoff_info.get("outcome") == "started"
            ws_saved, _ = _qs_workspace(folder / "settings.ini")
            assert ws_saved == ws_before, (ws_saved, ws_before)
            rec = {"begin": True, "visible_after": w.isVisible(), "exit_requests": metrics["exit_requests"],
                   "close_calls": metrics["close_calls"], "spawn_calls": len(spawn_rec),
                   "outcome": w._last_handoff_info.get("outcome"), "errors": list(errors),
                   "workspace_saved": ws_saved == ws_before, "real_installer_starts": 0}
            _save_case("single_window_real_success_exits_once", rec)
            return rec
        finally:
            restore()
            T._close_win(w)


def test_two_window_first_failure_second_retries():
    "ZH: 双实例端到端替身（真实启动器+fake spawn）：首方 spawn 失败后窗口保持可用、工作不丢；第二窗口仍可用，重试成功只启动一次并关闭一次；之后首方再试只复用、不退出。 EN: Two-instance end-to-end double (real launcher + fake spawn): when the first party's spawn fails its window stays usable with work intact; the second window remains usable, retries successfully, starts once and closes once; a later retry from the first only reuses and never exits."
    with tempfile.TemporaryDirectory(prefix="rework_pathA_") as td:
        folder = Path(td)
        qs, svc, plan, _path, cache = T._make_plan(folder)
        w_a, w_b, qs_b = _two_windows(folder, qs, svc)
        errors_a, errors_b = [], []
        warnings_a = []
        metrics_a, metrics_b = _instrument_exit(w_a), _instrument_exit(w_b)
        w_a._show_install_error = lambda msg: errors_a.append(str(msg))
        w_b._show_install_error = lambda msg: errors_b.append(str(msg))
        orig_warning = UI.QMessageBox.warning
        UI.QMessageBox.warning = lambda *a, **k: warnings_a.append(str(a[-1]) if a else "")
        sd = folder / "handoff_state"
        app = folder / "install"
        app.mkdir()
        app_s = H.canonical_app_dir(app)
        fail_rec = []
        success_rec = []
        calls_all = []
        restore = _patch_launcher(_fail_then_success_spawn(fail_rec, success_rec), calls_all, sd, app_s)
        timer, ticks = _tick_timer(20)
        try:
            w_a._set_page(UI.PAGE_HEAT)
            w_a.settings.setValue("rework/work_marker", "A-work-keep")
            w_a.settings.sync()
            T._pump(0.1)
            ws_a_before = w_a._workspace_model.snapshot()
            w_b._set_page(UI.PAGE_TREND)
            w_b.settings.setValue("rework/work_marker", "B-work-keep")
            w_b.settings.sync()
            T._pump(0.1)
            ws_b_before = w_b._workspace_model.snapshot()
            ticks0 = ticks["n"]
            a_begin1 = w_a._begin_install_exit(plan)
            T._pump(0.35)
            assert a_begin1 is False and w_a.isVisible(), (a_begin1, errors_a)
            assert w_a._install_exit_active is False and w_a._install_exit_in_progress is False
            assert w_a._update_handoff_state == "failed" and errors_a, (w_a._update_handoff_state, errors_a)
            assert errors_a[-1] == T.tr("ui.update.handoff.failed", _0="launcher_spawn_failed"), errors_a
            assert "launcher_spawn_failed" in errors_a[-1] and "OSError" not in errors_a[-1]
            assert metrics_a["exit_requests"] == 0 and metrics_a["close_calls"] == 0, metrics_a
            assert len(fail_rec) == 1 and len(calls_all) == 1, (fail_rec, calls_all)
            state_failed = L.read_handoff_state(state_dir=sd) or {}
            assert state_failed.get("status") == "failed", state_failed
            assert w_a._workspace_model.snapshot() == ws_a_before, "A workspace lost after failed launch"
            ws_a_saved, qs_a_now = _qs_workspace(folder / "settings.ini")
            a_ws_after_failure = (ws_a_saved == ws_a_before)
            assert a_ws_after_failure and qs_a_now.value("rework/work_marker") == "A-work-keep"
            assert w_b.isVisible() and not errors_b and not success_rec and len(fail_rec) == 1
            assert metrics_b["exit_requests"] == 0 and metrics_b["close_calls"] == 0, metrics_b
            assert w_b._workspace_model.snapshot() == ws_b_before
            # A remains interactive after the failure.
            w_a._set_page(UI.PAGE_DIAG)
            T._pump(0.1)
            assert w_a.page == UI.PAGE_DIAG and w_a.isVisible()
            w_a._set_page(UI.PAGE_HEAT)
            T._pump(0.05)
            # B retries the same verified plan and succeeds; only B exits.
            b_begin = w_b._begin_install_exit(plan)
            assert b_begin is True, errors_b
            assert T._wait(lambda: not w_b.isVisible(), 4.0), "B did not close after successful retry"
            T._pump(0.2)
            assert metrics_b["exit_requests"] == 1 and metrics_b["close_calls"] == 1, metrics_b
            assert len(success_rec) == 1 and len(calls_all) == 2, (success_rec, calls_all)
            assert len(fail_rec) == 1, fail_rec
            assert w_a.isVisible() and metrics_a["exit_requests"] == 0 and metrics_a["close_calls"] == 0, metrics_a
            assert w_a._update_handoff_state == "failed" and w_a._update_handoff_state != "handoff"
            ws_b_saved, qs_b_now = _qs_workspace(folder / "settings_b.ini")
            assert ws_b_saved == ws_b_before, "B workspace not saved before successful exit"
            assert qs_b_now.value("rework/work_marker") == "B-work-keep"
            ws_a_saved2, qs_a_now2 = _qs_workspace(folder / "settings.ini")
            assert qs_a_now2.value("rework/work_marker") == "A-work-keep" and w_a.isVisible()
            assert L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s).get("state") == "active"
            # A retries while B's started task is active: only reuse, no spawn, no exit, no work loss.
            a_begin2 = w_a._begin_install_exit(plan)
            T._pump(0.35)
            assert a_begin2 is False and w_a.isVisible(), (a_begin2, errors_a)
            assert metrics_a["exit_requests"] == 0 and metrics_a["close_calls"] == 0, metrics_a
            assert len(fail_rec) == 1 and len(success_rec) == 1 and len(calls_all) == 3, (fail_rec, success_rec, calls_all)
            assert w_a._update_handoff_state == "reused" and w_a._last_handoff_info.get("outcome") == "reused"
            assert w_a._last_handoff_info.get("exit_allowed") is False
            assert errors_a == [T.tr("ui.update.handoff.failed", _0="launcher_spawn_failed")], errors_a
            snap_a_reuse = _assert_overlay(w_a, "reused", T.tr("ui.update.handoff.reused"), label="A-reuse-after-B")
            assert len(snap_a_reuse["handoff_notice"]) <= 40 and "复用" not in snap_a_reuse["handoff_notice"]
            assert w_a.isVisible() and qs_a_now2.value("rework/work_marker") == "A-work-keep"
            w_a._set_page(UI.PAGE_TREND)
            T._pump(0.1)
            assert w_a.page == UI.PAGE_TREND and w_a.isVisible()
            ticks_after = ticks["n"] - ticks0
            assert ticks_after >= 5, ticks_after
            rec = {"path": "first_failure_second_retry", "a_begin_first": bool(a_begin1),
                   "a_visible_after_failure": True, "a_interactive_after_failure": True,
                   "a_errors": list(errors_a), "b_errors": list(errors_b),
                   "a_handoff_state": w_a._update_handoff_state, "a_handoff_notice": w_a._update_handoff_notice_text,
                   "a_overlay_strip_visible": snap_a_reuse["strip_visible"],
                   "a_overlay_details_visible": snap_a_reuse["details_panel_visible"],
                   "warning_calls_a_with_show_install_error_stub": len(warnings_a),
                   "a_metrics": {k: metrics_a[k] for k in ("exit_requests", "close_calls")},
                   "b_metrics": {k: metrics_b[k] for k in ("exit_requests", "close_calls")},
                   "a_spawn_attempts": len(fail_rec), "b_spawn_successes": len(success_rec),
                   "b_begin": bool(b_begin), "b_visible_after": w_b.isVisible(),
                   "a_begin_retry_after_b_started": bool(a_begin2), "a_visible_after_retry": w_a.isVisible(),
                   "a_workspace_preserved_after_failure": a_ws_after_failure,
                   "a_final_page": w_a.page, "a_marker_kept": qs_a_now2.value("rework/work_marker") == "A-work-keep",
                   "b_workspace_saved": ws_b_saved == ws_b_before,
                   "qt_ticks_during_test": ticks_after, "real_installer_starts": 0,
                   "boundary": "two windows share one test process PID; fake spawn returns that PID; real installer not run"}
            _save_case("two_window_first_failure_second_retries", rec)
            return rec
        finally:
            UI.QMessageBox.warning = orig_warning
            restore()
            timer.stop()
            T._close_win(w_a)
            T._close_win(w_b)


def test_two_window_reuse_second_stays_open():
    "ZH: 双实例端到端替身（同一任务复用）：首方成功交接退出一次；第二窗口对同一计划只复用其进度，保持打开、退出请求 0、close 0，提示本地化，工作区保留且可交互；成功 spawn 总数 1。 EN: Two-instance reuse path: first window launches successfully and exits once; the second only reuses the same task, stays open with 0 exit requests / 0 closes, localised notice, workspace preserved and interactive; total successful spawns 1."
    with tempfile.TemporaryDirectory(prefix="rework_pathB_") as td:
        folder = Path(td)
        qs, svc, plan, _path, cache = T._make_plan(folder)
        w_a, w_b, qs_b = _two_windows(folder, qs, svc)
        errors_a, errors_b = [], []
        warnings_a = []
        metrics_a, metrics_b = _instrument_exit(w_a), _instrument_exit(w_b)
        w_a._show_install_error = lambda msg: errors_a.append(str(msg))
        w_b._show_install_error = lambda msg: errors_b.append(str(msg))
        orig_warning = UI.QMessageBox.warning
        UI.QMessageBox.warning = lambda *a, **k: warnings_a.append(str(a[-1]) if a else "")
        sd = folder / "handoff_state"
        app = folder / "install"
        app.mkdir()
        app_s = H.canonical_app_dir(app)
        success_a, spawn_b = [], []
        calls_all = []
        restore = _patch_launcher(_success_spawn(success_a, "A"), calls_all, sd, app_s)
        timer, ticks = _tick_timer(20)
        try:
            w_a._set_page(UI.PAGE_HEAT)
            w_a.settings.setValue("rework/work_marker", "A-work-keep")
            w_a.settings.sync()
            T._pump(0.1)
            w_b._set_page(UI.PAGE_TREND)
            w_b.settings.setValue("rework/work_marker", "B-work-keep")
            w_b.settings.sync()
            T._pump(0.1)
            ws_b_before = w_b._workspace_model.snapshot()
            a_begin = w_a._begin_install_exit(plan)
            assert a_begin is True, errors_a
            assert T._wait(lambda: not w_a.isVisible(), 4.0), "A did not close after successful start"
            T._pump(0.15)
            assert metrics_a["exit_requests"] == 1 and metrics_a["close_calls"] == 1, metrics_a
            assert len(success_a) == 1 and len(calls_all) == 1, (success_a, calls_all)
            assert w_b.isVisible() and metrics_b["exit_requests"] == 0 and metrics_b["close_calls"] == 0
            ticks0 = ticks["n"]
            b_begin = w_b._begin_install_exit(plan)
            T._pump(0.5)
            ticks_after = ticks["n"] - ticks0
            assert b_begin is False, "reuse must never report this window started/exited"
            assert w_b.isVisible(), "reuse must keep the second window open"
            assert w_b._install_exit_active is False and w_b._install_exit_in_progress is False
            assert metrics_b["exit_requests"] == 0 and metrics_b["close_calls"] == 0, metrics_b
            assert len(success_a) == 1 and len(spawn_b) == 0, (success_a, spawn_b)
            assert len(calls_all) == 2, calls_all
            assert w_b._update_handoff_state == "reused"
            info = w_b._last_handoff_info or {}
            assert info.get("outcome") == "reused" and info.get("exit_allowed") is False, info
            assert info.get("launcher_pid") == os.getpid(), info
            assert errors_b == [] and warnings_a == [], (errors_b, warnings_a)
            snap_b = _assert_overlay(w_b, "reused", T.tr("ui.update.handoff.reused"), label="B-reused")
            assert "另一个窗口" in snap_b["handoff_notice"] and len(snap_b["handoff_notice"]) <= 40
            assert ticks_after >= 5, ticks_after
            ws_b_saved, qs_b_now = _qs_workspace(folder / "settings_b.ini")
            assert ws_b_saved == ws_b_before, (ws_b_saved, ws_b_before)
            assert qs_b_now.value("rework/work_marker") == "B-work-keep"
            assert w_b._workspace_model.snapshot() == ws_b_before
            w_b._set_page(UI.PAGE_DIAG)
            T._pump(0.1)
            assert w_b.page == UI.PAGE_DIAG and w_b.isVisible(), "reuse window must stay interactive"
            rec = {"path": "same_task_reuse", "a_begin": bool(a_begin), "a_visible_after": w_a.isVisible(),
                   "a_metrics": {k: metrics_a[k] for k in ("exit_requests", "close_calls")},
                   "b_begin": bool(b_begin), "b_visible_after": w_b.isVisible(),
                   "b_metrics": {k: metrics_b[k] for k in ("exit_requests", "close_calls")},
                   "spawn_success_a": len(success_a), "spawn_b": len(spawn_b),
                   "errors_b": list(errors_b), "warning_calls_a_with_stub": len(warnings_a),
                   "b_handoff_state": w_b._update_handoff_state,
                   "b_handoff_notice": w_b._update_handoff_notice_text,
                   "b_overlay_strip_visible": snap_b["strip_visible"],
                   "b_overlay_details_visible": snap_b["details_panel_visible"],
                   "b_last_outcome": info.get("outcome"), "b_exit_allowed": info.get("exit_allowed"),
                   "b_waited_seconds": info.get("waited_seconds"),
                   "b_workspace_saved": ws_b_saved == ws_b_before, "b_interactive": True,
                   "qt_ticks_during_second": ticks_after, "real_installer_starts": 0,
                   "boundary": "two windows share one test process PID; fake spawn returns that PID; real installer not run"}
            _save_case("two_window_reuse_second_stays_open", rec)
            return rec
        finally:
            UI.QMessageBox.warning = orig_warning
            restore()
            timer.stop()
            T._close_win(w_a)
            T._close_win(w_b)


def test_recheck_paths_do_not_exit_or_loop():
    "ZH: 重检重试路径：重新检测后复用/准备不退出；重检遇到前次失败返回明确失败且不循环；前次失败带 inspection 也不误走保护循环；活动冲突关闭保持窗口。 EN: Re-check retry paths: reuse/preparing never exits; a previous failure after Re-check returns explicit failure without looping; previous_failed carrying inspection is not misrouted into the protection loop; closing an active conflict keeps the window."
    with tempfile.TemporaryDirectory(prefix="rework_recheck_") as td:
        folder = Path(td)
        qs, svc, plan, _path, cache = T._make_plan(folder)
        w = T._win(folder, qs, svc)
        errors = []
        metrics = _instrument_exit(w)
        w._show_install_error = lambda msg: errors.append(str(msg))
        sd = folder / "dup_state"
        dup = L._duplicate_result(plan, L.handoff_paths(state_dir=sd), {"status": "starting", "launcher_pid": None})
        seen = []
        choices = []

        class FakeBlock:
            def __init__(self, parent, *, inspection=None, message="", technical="", title=None):
                self.inspection = dict(inspection or {})
                self.message = message
                self.technical = technical
                self.choice = choices.pop(0) if choices else "close"
                seen.append(self)

            def exec(self):
                return 1

            def deleteLater(self):
                pass

        orig_dialog = UD.HandoffBlockedDialog
        UD.HandoffBlockedDialog = FakeBlock
        calls = {"n": 0}
        resolve_called = [0]
        orig_resolve = w._resolve_update_handoff_block
        try:
            # 1) Re-check retry returns preparing duplicate -> no exit, localised preparing notice.
            def launch_preparing(p, **k):
                calls["n"] += 1
                if calls["n"] == 1:
                    exc = HandoffError("protected handoff", "handoff_uncertain")
                    exc.inspection = {"state": "uncertain", "code": "handoff_state_corrupt", "active": True,
                                      "reclaimable": False, "detail": "synthetic uncertain"}
                    raise exc
                return dict(dup)

            choices[:] = ["recheck"]
            seen.clear()
            errors.clear()
            calls["n"] = 0
            w._launch_update_handoff = launch_preparing
            begin1 = w._begin_install_exit(plan)
            T._pump(0.3)
            assert begin1 is False and w.isVisible(), (begin1, errors)
            assert calls["n"] == 2 and len(seen) == 1, (calls, len(seen))
            assert w._update_handoff_state == "preparing" and w._last_handoff_info.get("outcome") == "preparing"
            assert errors == [], errors
            snap_preparing = _assert_overlay(w, "preparing", T.tr("ui.update.handoff.preparing"), label="recheck-preparing")
            assert len(snap_preparing["handoff_notice"]) <= 40
            assert metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
            # 2) Re-check hits previous_failed -> explicit failure, dialog shown only once, no loop/exit.
            def launch_prev_failed(p, **k):
                calls["n"] += 1
                if calls["n"] == 1:
                    exc = HandoffError("protected handoff", "handoff_uncertain")
                    exc.inspection = {"state": "uncertain", "code": "handoff_state_corrupt"}
                    raise exc
                exc2 = HandoffError("concurrent attempt ended", "handoff_previous_failed")
                exc2.inspection = {"state": "ended", "code": "ended_failed", "active": False}
                raise exc2

            choices[:] = ["recheck"]
            seen.clear()
            errors.clear()
            calls["n"] = 0
            w._launch_update_handoff = launch_prev_failed
            begin2 = w._begin_install_exit(plan)
            T._pump(0.3)
            assert begin2 is False and w.isVisible(), (begin2, errors)
            assert calls["n"] == 2 and len(seen) == 1, (calls, len(seen))
            assert w._update_handoff_state == "previous_failed"
            assert errors and errors[-1] == T.tr("ui.update.handoff.previous_failed"), errors
            assert metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
            # 3) Direct previous_failed with .inspection must NOT enter the conflict/protection loop.
            def guard_resolve(exc, fresh):
                resolve_called[0] += 1
                raise AssertionError("handoff_previous_failed must not enter _resolve_update_handoff_block")

            w._resolve_update_handoff_block = guard_resolve
            errors.clear()
            ctx = {"n": 0}

            def launch_prev_direct(p, **k):
                ctx["n"] += 1
                exc = HandoffError("concurrent attempt ended before launch", "handoff_previous_failed")
                exc.inspection = {"state": "ended", "code": "ended_failed", "active": False}
                raise exc

            w._launch_update_handoff = launch_prev_direct
            begin3 = w._begin_install_exit(plan)
            T._pump(0.3)
            assert begin3 is False and w.isVisible(), (begin3, errors)
            assert resolve_called[0] == 0, resolve_called
            assert w._update_handoff_state == "previous_failed"
            assert errors and errors[-1] == T.tr("ui.update.handoff.previous_failed"), errors
            assert metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
            w._resolve_update_handoff_block = orig_resolve
            # 4) Active conflict, user closes protection dialog -> blocked, window kept, no duplicate modal.
            choices[:] = ["close"]
            seen.clear()
            errors.clear()

            def launch_active(p, **k):
                exc = HandoffError("another handoff active", "handoff_in_progress")
                exc.inspection = {"state": "active", "code": "active_installer", "active": True,
                                  "reclaimable": False, "existing": {"status": "installer_started"}}
                raise exc

            w._launch_update_handoff = launch_active
            begin4 = w._begin_install_exit(plan)
            T._pump(0.3)
            assert begin4 is False and w.isVisible(), (begin4, errors)
            assert len(seen) == 1 and w._update_handoff_state == "blocked" and w._update_handoff_notice_text
            assert "另一个更新交接" in w._update_handoff_notice_text and errors == [], (errors, w._update_handoff_notice_text)
            assert metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
            rec = {"recheck_preparing": {"begin": bool(begin1), "launches": 2, "dialogs": 1, "state": "preparing"},
                   "recheck_previous_failed": {"begin": bool(begin2), "launches": 2, "dialogs": 1},
                   "direct_previous_failed_resolve_calls": resolve_called[0],
                   "active_close_blocked": {"begin": bool(begin4), "dialogs": 1, "errors": list(errors)},
                   "window_visible": w.isVisible(), "exit_requests": metrics["exit_requests"],
                   "close_calls": metrics["close_calls"], "errors_tail": list(errors),
                   "real_installer_starts": 0}
            _save_case("recheck_paths", rec)
            return rec
        finally:
            UD.HandoffBlockedDialog = orig_dialog
            w._resolve_update_handoff_block = orig_resolve
            T._close_win(w)


def test_gui_event_loop_responsive_during_peer_publication_wait():
    "ZH: 第一方独立进程卡在“锁/参数已写、state 未写”的发布窗口；第二窗口在真实主线程调用真实启动器等待，QTimer 在等待期间持续跳动、约 0.75 秒后释放并复用任务，窗口保持打开且只启动一次。 EN: An independent first-party process is paused after lock/config are written but before state; a second window calls the real launcher on its main thread; QTimers keep ticking during the wait, a timed release at ~0.75s lets it reuse the task, the window stays open and only one spawn occurs."
    with tempfile.TemporaryDirectory(prefix="rework_guiwait_") as td:
        folder = Path(td)
        qs, svc, plan, _path, cache = T._make_plan(folder)
        plan_path = folder / "plan.json"
        _atomic_json(plan_path, plan)
        sd = folder / "state"
        app = folder / "install"
        app.mkdir()
        app_s = H.canonical_app_dir(app)
        d = folder / "barrier"
        d.mkdir()
        ready, release, finish, first_result = d / "ready.json", d / "release.json", d / "finish.json", d / "first_result.json"
        spec = {"plan_path": str(plan_path), "cache_dir": str(cache), "state_dir": str(sd), "app_dir": str(app_s),
                "ready_file": str(ready), "release_file": str(release), "finish_file": str(finish),
                "result_file": str(first_result)}
        spec_path = d / "spec.json"
        _atomic_json(spec_path, spec)
        argv = [sys.executable, "-B", str(Path(__file__).resolve()), "--ui-first-worker", str(spec_path)]
        worker = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                  encoding="utf-8", errors="replace", cwd=str(folder), env=os.environ.copy())
        timer = None
        release_timer = None
        w = None
        restore = None
        try:
            _wait_file(ready, 25, "first-party publication barrier ready")
            assert not L.handoff_paths(state_dir=sd)["state"].exists(), "state must not be published before release"
            w = T._win(folder, qs, svc)
            errors = []
            metrics = _instrument_exit(w)
            w._show_install_error = lambda msg: errors.append(str(msg))
            forbidden = []
            calls = []
            restore = _patch_launcher(_forbidden_spawn(forbidden, "B"), calls, sd, app_s)
            w._set_page(UI.PAGE_HEAT)
            T._pump(0.1)
            ws_before = w._workspace_model.snapshot()
            timer, ticks = _tick_timer(20)
            ticks0 = ticks["n"]
            release_at = [0.0]

            def do_release():
                release_at[0] = time.monotonic()
                _atomic_json(release, {"go": True, "at": time.time()})

            release_timer = threading.Timer(0.75, do_release)
            release_timer.daemon = True
            release_timer.start()
            t0 = time.monotonic()
            begin = w._begin_install_exit(plan)
            elapsed = time.monotonic() - t0
            ticks_during = ticks["n"] - ticks0
            timer.stop()
            assert begin is False and w.isVisible(), (begin, errors)
            assert 0.55 <= elapsed <= 1.9, ("wait should be released by timer, not the 2s gate", elapsed)
            assert ticks_during >= 8, ("GUI event loop did not keep ticking during publication wait", ticks_during)
            info = w._last_handoff_info or {}
            assert info.get("outcome") == "reused" and info.get("exit_allowed") is False, info
            assert float(info.get("waited_seconds") or 0) >= 0.45, info
            assert errors == [], errors
            snap_wait = _assert_overlay(w, "reused", T.tr("ui.update.handoff.reused"), label="gui-wait-reused")
            assert metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
            assert w._update_handoff_state == "reused" and w.isVisible()
            assert not forbidden and len(calls) == 1, (forbidden, calls)
            ws_saved, _ = _qs_workspace(folder / "settings.ini")
            assert ws_saved == ws_before
            _wait_file(first_result, 15, "first-party result after release")
            first = _read_json(first_result)
            _atomic_json(finish, {"go": True})
            out, err = worker.communicate(timeout=20)
            assert first.get("ok") is True and first.get("started") is True and first.get("spawn_count") == 1, first
            state = L.read_handoff_state(state_dir=sd) or {}
            lock = H._read_json(L.handoff_paths(state_dir=sd)["lock"]) or {}
            assert state.get("status") == "starting", state
            assert lock.get("stage") == "launched" and lock.get("launcher_pid") == first.get("pid"), lock
            assert calls and calls[0].get("wait_tick") is True, calls
            rec = {"begin": bool(begin), "elapsed": round(elapsed, 3), "qt_ticks_during_wait": ticks_during,
                   "release_at_seconds": round(release_at[0] - t0, 3), "waited_seconds": info.get("waited_seconds"),
                   "outcome": info.get("outcome"), "window_visible": w.isVisible(),
                   "exit_requests": metrics["exit_requests"], "close_calls": metrics["close_calls"],
                   "second_window_spawn_calls": len(forbidden), "first_party": first,
                   "errors": list(errors), "workspace_saved": ws_saved == ws_before,
                   "overlay_strip_visible": snap_wait["strip_visible"],
                   "overlay_details_visible": snap_wait["details_panel_visible"],
                   "real_installer_starts": 0,
                   "boundary": "first party separate Python process with fake spawn; second window in GUI process; real installer not run"}
            _save_case("gui_event_loop_during_wait", rec)
            return rec
        finally:
            if timer is not None:
                timer.stop()
            if release_timer is not None:
                release_timer.cancel()
            try:
                _atomic_json(release, {"go": True, "cleanup": True})
                _atomic_json(finish, {"go": True, "cleanup": True})
            except Exception:
                pass
            try:
                worker.communicate(timeout=8)
            except Exception:
                try:
                    worker.kill()
                except Exception:
                    pass
            if restore is not None:
                restore()
            if w is not None:
                T._close_win(w)


TESTS = [
    ("handoff_outcome_matrix", test_handoff_outcome_matrix),
    ("duplicate_preparing_does_not_exit_window_real_loop", test_duplicate_preparing_does_not_exit_window_real_loop),
    ("single_window_real_launch_success_exits_once", test_single_window_real_launch_success_exits_once),
    ("two_window_first_failure_second_retries", test_two_window_first_failure_second_retries),
    ("two_window_reuse_second_stays_open", test_two_window_reuse_second_stays_open),
    ("recheck_paths_do_not_exit_or_loop", test_recheck_paths_do_not_exit_or_loop),
    ("gui_event_loop_responsive_during_peer_publication_wait", test_gui_event_loop_responsive_during_peer_publication_wait),
]


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    results = {}
    print("tests runner argv:", sys.argv, flush=True)
    for name, fn in TESTS:
        t0 = time.monotonic()
        try:
            detail = fn() or {}
            results[name] = {"passed": True, "seconds": round(time.monotonic() - t0, 2), "detail": detail}
            print("PASS", name, results[name]["seconds"], flush=True)
        except Exception as exc:
            results[name] = {"passed": False, "seconds": round(time.monotonic() - t0, 2),
                             "error": type(exc).__name__ + ": " + str(exc),
                             "trace": traceback.format_exc()[-5000:]}
            print("FAIL", name, type(exc).__name__ + ": " + str(exc), flush=True)
            print(traceback.format_exc(), flush=True)
    summary = {"passed": sum(1 for v in results.values() if v["passed"]), "total": len(results),
               "failed": [k for k, v in results.items() if not v["passed"]], "results": results,
               "real_installer_starts": 0, "evidence_dir": str(EVIDENCE)}
    _atomic_json(EVIDENCE / "exit_ui_results.json", summary)
    print(json.dumps({"passed": summary["passed"], "total": summary["total"], "failed": summary["failed"]}, ensure_ascii=False), flush=True)
    return 0 if not summary["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
