"""ZH: 更新与交互修正01 / A_返修03 · 启动器就绪确认异步化、取消/重试、旧代/矛盾保护与非阻塞复用提示回归。
EN: Update & Interaction 01 / A rework 03 · async launcher readiness confirmation, cancel/retry, old-generation/contradictory protection and non-blocking reuse notices regression.

范围：真实 MainWindow + QApplication 事件循环；默认真实启动路径（spawn=None，通过替换 _default_spawn 为无安装行为的独立 stand-in 进程，保留默认确认分支）；
另有真实 PowerShell 交接脚本取消协议测试。全部使用隔离临时目录；不运行真实安装器、不操作真实用户目录/缓存/设备、不联网、不打包。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
EVIDENCE = ROOT / "08_验证" / "待复验" / "更新与交互修正01" / "A_返修04" / "evidence" / "confirm"
STANDIN = HERE / "handoff_confirm_standin.py"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))
import test_update_interaction01_exit_rework as X  # noqa: E402

T = X.T
L = X.L
UI = X.UI
H = X.H
Qt = T.Qt


def _save_case(name, payload):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    X._atomic_json(EVIDENCE / (name + ".json"), payload)


@contextmanager
def _capture_warnings():
    "ZH: 拦截 QMessageBox.warning 并计数/记录，避免测试弹模态框；用于断言正常复用/准备不产生警告。 EN: Intercept QMessageBox.warning to count/record messages and avoid modal dialogs; used to assert ordinary reuse/preparing produce zero warnings."
    warnings = []
    orig = UI.QMessageBox.warning
    UI.QMessageBox.warning = lambda *a, **k: warnings.append(str(a[-1]) if a else "")
    try:
        yield warnings
    finally:
        UI.QMessageBox.warning = orig


class _Spawner:
    "ZH: 替换 _default_spawn 为独立无安装 stand-in 子进程，保留默认确认逻辑（spawn=None 路径）。 EN: Replace _default_spawn with an independent no-install stand-in process, keeping the default confirmation branch (spawn=None path)."
    def __init__(self, folder, **spec):
        self.folder = Path(folder)
        self.spec_path = self.folder / "standin_spec.json"
        self.spec = dict(spec)
        self.spec.setdefault("src", str(SRC))
        self.spec.setdefault("log", str(self.folder / "standin.log"))
        self.spec.setdefault("installer_marker", str(self.folder / "installer_attempted.json"))
        self.spec.setdefault("parent_exit_marker", str(self.folder / "parent_exit.flag"))
        self.procs = []
        self.spawns = []
        self._orig = None
        self._write_spec()

    def _write_spec(self):
        X._atomic_json(self.spec_path, self.spec)

    def update_spec(self, **updates):
        self.spec.update(updates)
        self._write_spec()

    def install(self):
        self._orig = L._default_spawn
        spawner = self

        def fake_spawn(argv, *, cwd=None):
            spawner.spawns.append(list(argv))
            cfg = argv[argv.index("-ConfigPath") + 1] if "-ConfigPath" in argv else ""
            proc = subprocess.Popen([sys.executable, "-B", str(STANDIN), cfg, str(spawner.spec_path)],
                                    cwd=str(cwd) if cwd else None, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            spawner.procs.append(proc)
            return proc

        L._default_spawn = fake_spawn
        return self

    def restore(self):
        if self._orig is not None:
            L._default_spawn = self._orig
            self._orig = None

    def log_text(self):
        p = Path(self.spec.get("log") or "")
        return p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""

    def marker_exists(self):
        return Path(self.spec.get("installer_marker") or "").is_file()

    def parent_exit(self, *, timeout=5.0):
        "ZH: 模拟原进程退出（测试进程本身不可退出），让 stand-in 执行其归属/取消检查。 EN: Simulate original-process exit (the test process cannot really exit) so the stand-in runs its ownership/cancel checks."
        X._atomic_json(self.spec["parent_exit_marker"], {"at": time.time()})
        T._wait(lambda: self.marker_exists() or all(p.poll() is not None for p in self.procs), timeout)
        T._pump(0.15)
        return self.marker_exists()

    def cleanup(self):
        self.restore()
        try:
            X._atomic_json(self.spec["parent_exit_marker"], {"at": time.time()})
        except Exception:
            pass
        for proc in self.procs:
            try:
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.terminate()
                except Exception:
                    pass
            if proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass


@contextmanager
def _spawner(folder, **spec):
    sp = _Spawner(folder, **spec)
    sp.install()
    try:
        yield sp
    finally:
        sp.cleanup()


def _window(folder):
    qs, svc, plan, path, cache = T._make_plan(folder)
    w = T._win(folder, qs, svc)
    w._set_page(UI.PAGE_HEAT)
    w.settings.setValue("rework3/work_marker", "keep-work")
    w.settings.sync()
    T._pump(0.1)
    return w, plan, cache


def _wait_until(cond, timeout=5.0):
    return T._wait(cond, timeout)


def test_timely_ready_closes_once_and_no_warning():
    "ZH: 默认确认分支：stand-in 及时写 waiting（同 token/身份/父进程/启动器归属）→ 先进入待确认，随后只关闭一次、退出请求 1、close 1、spawn 1、警告 0；工作区保存。 EN: Default confirmation branch: stand-in promptly writes same-token/identity/parent/launcher waiting -> pending first, then exactly one close (1 exit request, 1 close, 1 spawn, 0 warnings); workspace saved."
    with tempfile.TemporaryDirectory(prefix="r3_timely_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="ready_wait", delay=0.15) as sp:
            try:
                ws0 = w._workspace_model.snapshot()
                t0 = time.monotonic()
                entered = w._begin_install_exit(plan)
                begin_elapsed = round(time.monotonic() - t0, 3)
                assert entered is False and w.isVisible(), "pending confirmation must not report exit or close"
                assert begin_elapsed < 0.8, begin_elapsed
                assert w._pending_handoff is not None and w._update_handoff_state == "confirming"
                assert len(sp.spawns) == 1 and warnings == [] and metrics["exit_requests"] == 0
                snap0 = X._assert_overlay(w, "confirming", T.tr("ui.update.handoff.confirming"), label="timely-confirming")
                assert len(snap0["handoff_notice"]) <= 40
                t_before = ticks["n"]; T._pump(0.12); assert ticks["n"] > t_before
                assert _wait_until(lambda: not w.isVisible(), 4.5), "window did not close after trusted readiness"
                T._pump(0.2)
                assert metrics["exit_requests"] == 1 and metrics["close_calls"] == 1, metrics
                assert warnings == [] and len(sp.spawns) == 1, (warnings, sp.spawns)
                info = w._last_handoff_info or {}
                assert info.get("outcome") == "started" and info.get("exit_allowed") is True, info
                assert w._last_handoff_outcome == "started" and w._update_handoff_state == "handoff"
                assert w._pending_handoff is None
                ws_saved, qs_now = X._qs_workspace(folder / "settings.ini")
                assert ws_saved == ws0 and qs_now.value("rework3/work_marker") == "keep-work"
                assert sp.parent_exit(), "stand-in did not observe simulated original exit"
                assert sp.marker_exists(), "ready+owned monitor should write installer marker"
                log = sp.log_text()
                assert "wrote waiting readiness" in log and "wrote installer marker" in log, log
                assert all(p.poll() is not None for p in sp.procs)
                rec = {"begin_elapsed": begin_elapsed, "entered_first": bool(entered), "window_visible_at_begin": True,
                       "exit_requests": metrics["exit_requests"], "close_calls": metrics["close_calls"],
                       "spawn_calls": len(sp.spawns), "warnings": list(warnings), "qt_ticks": ticks["n"],
                       "outcome": info.get("outcome"), "exit_allowed": info.get("exit_allowed"),
                       "record_status": (L.read_handoff_state(cache_dir=cache) or {}).get("status"),
                       "workspace_saved": ws_saved == ws0, "installer_marker": sp.marker_exists(),
                       "real_installer_starts": 0, "boundary": "stand-in child replaces _default_spawn; no real installer"}
                _save_case("timely_ready", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_late_ready_after_initial_timeout_closes_once():
    "ZH: 首次确认时限后仍不退出、进入可恢复待确认并显示简短慢提示；迟到但可信的 waiting 到达后只关闭一次（退出 1/close 1/spawn 1/警告 0）。 EN: After the initial confirmation timeout the window never exits and shows a short slow-pending notice; a late trusted waiting arrival then closes exactly once (1 exit/1 close/1 spawn/0 warnings)."
    with tempfile.TemporaryDirectory(prefix="r3_late_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="ready_wait", delay=3.55, max_wait=12) as sp:
            try:
                ws0 = w._workspace_model.snapshot()
                assert w._begin_install_exit(plan) is False and w.isVisible()
                T._pump(3.25)
                assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
                assert warnings == [] and len(sp.spawns) == 1
                assert w._pending_handoff is not None and w._update_handoff_state == "confirming_slow"
                snap = X._assert_overlay(w, "confirming_slow", T.tr("ui.update.handoff.confirming_slow"), label="late-slow")
                assert len(snap["handoff_notice"]) <= 45 and ticks["n"] >= 50, (snap["handoff_notice"], ticks["n"])
                assert _wait_until(lambda: not w.isVisible(), 5.5), "late trusted readiness did not close window"
                T._pump(0.2)
                assert metrics["exit_requests"] == 1 and metrics["close_calls"] == 1, metrics
                assert warnings == [] and len(sp.spawns) == 1, (warnings, sp.spawns)
                info = w._last_handoff_info or {}
                assert info.get("outcome") == "started" and info.get("exit_allowed") is True
                assert sp.parent_exit() and sp.marker_exists()
                ws_saved, _ = X._qs_workspace(folder / "settings.ini")
                assert ws_saved == ws0
                rec = {"late_delay": 3.55, "visible_at_3_25s": True, "state_at_3_25s": "confirming_slow",
                       "slow_notice": snap["handoff_notice"], "qt_ticks": ticks["n"],
                       "exit_requests": metrics["exit_requests"], "close_calls": metrics["close_calls"],
                       "spawn_calls": len(sp.spawns), "warnings": list(warnings), "outcome": info.get("outcome"),
                       "installer_marker": sp.marker_exists(), "real_installer_starts": 0}
                _save_case("late_ready", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_never_ready_then_failure_and_retry_succeeds():
    "ZH: 从未就绪后 3.65 s 以 7 退出：始终不退出（exit 0/close 0），异步写入 failed 状态/本地化失败提示，工作区保留；随后用同一计划重试及时就绪只关闭一次（总 spawn 2）。 EN: Never ready then exit 7 at 3.65s: never exits (0 exit/0 close), writes failed state and localised failure notice asynchronously, workspace preserved; retrying the same plan with timely readiness closes exactly once (total spawn 2)."
    with tempfile.TemporaryDirectory(prefix="r3_fail_retry_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="fail_exit", delay=3.65, exit_code=7) as sp:
            try:
                ws0 = w._workspace_model.snapshot()
                t0 = time.monotonic()
                assert w._begin_install_exit(plan) is False and w.isVisible()
                T._pump(2.3)
                assert w.isVisible() and warnings == [] and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0
                assert w._update_handoff_state in ("confirming", "confirming_slow")
                assert _wait_until(lambda: w._update_handoff_state == "failed" and len(warnings) == 1, 5.0), (warnings, w._update_handoff_state)
                T._pump(0.2)
                elapsed = round(time.monotonic() - t0, 2)
                assert elapsed >= 3.6, elapsed
                assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
                assert warnings and "更新交接未能启动" in warnings[-1] and "launcher_failed" in warnings[-1], warnings
                info = w._last_handoff_info or {}
                assert info.get("outcome") == "failed" and info.get("exit_allowed") is False
                assert w._last_handoff_outcome == "failed" and w._pending_handoff is None
                record = L.read_handoff_state(cache_dir=cache) or {}
                assert record.get("status") == "failed", record
                assert len(sp.spawns) == 1 and all(p.poll() is not None for p in sp.procs)
                assert not sp.marker_exists(), "never-ready launcher must not install"
                assert w._workspace_model.snapshot() == ws0
                ws_saved, qs_now = X._qs_workspace(folder / "settings.ini")
                assert ws_saved == ws0 and qs_now.value("rework3/work_marker") == "keep-work"
                # Retry the same verified plan with a timely-ready stand-in.
                sp.update_spec(mode="ready_wait", delay=0.12, max_wait=12, exit_code=0)
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: not w.isVisible(), 5.0), "retry did not complete after readiness"
                T._pump(0.2)
                assert metrics["exit_requests"] == 1 and metrics["close_calls"] == 1, metrics
                assert len(sp.spawns) == 2, sp.spawns
                assert len(warnings) == 1, warnings  # retry success adds no warning
                info2 = w._last_handoff_info or {}
                assert info2.get("outcome") == "started" and info2.get("exit_allowed") is True
                assert sp.parent_exit() and sp.marker_exists()
                assert all(p.poll() is not None for p in sp.procs)
                rec = {"first_attempt_outcome": info.get("outcome"), "first_attempt_elapsed": elapsed,
                       "first_warnings": warnings[:1], "first_exit_requests": 0, "first_close_calls": 0,
                       "first_record_status": "failed", "retry_outcome": info2.get("outcome"),
                       "total_spawns": len(sp.spawns), "final_exit_requests": metrics["exit_requests"],
                       "final_close_calls": metrics["close_calls"], "warnings_total": len(warnings),
                       "workspace_preserved_before_retry": True, "installer_marker": sp.marker_exists(),
                       "qt_ticks": ticks["n"], "real_installer_starts": 0}
                _save_case("never_ready_failure_retry", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_early_failure_keeps_window_and_no_close():
    "ZH: 提前失败（0.25 s 退出 7）不退出/不关闭，异步写 failed 并提示；工作区保留。 EN: Early failure (exit 7 at 0.25s) never exits/closes; failed state and notice arrive asynchronously; workspace preserved."
    with tempfile.TemporaryDirectory(prefix="r3_early_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="fail_exit", delay=0.25, exit_code=7) as sp:
            try:
                ws0 = w._workspace_model.snapshot()
                t0 = time.monotonic()
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "failed" and len(warnings) == 1, 3.0), (warnings, w._update_handoff_state)
                T._pump(0.25)
                elapsed = round(time.monotonic() - t0, 2)
                assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
                assert warnings and "launcher_failed" in warnings[-1] and "launcher boom" not in warnings[-1], warnings
                assert (L.read_handoff_state(cache_dir=cache) or {}).get("status") == "failed"
                assert not sp.marker_exists() and len(sp.spawns) == 1
                assert w._workspace_model.snapshot() == ws0
                rec = {"elapsed": elapsed, "exit_requests": 0, "close_calls": 0, "window_visible": True,
                       "warnings": list(warnings), "record_status": "failed", "spawn_calls": 1,
                       "workspace_preserved": True, "qt_ticks": ticks["n"], "real_installer_starts": 0}
                _save_case("early_failure", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_persistent_no_state_pending_cancel_and_retry():
    "ZH: 持久无状态：不退出、保持待确认慢提示（警告 0、可响应）；通过状态栏取消按钮写取消标记后释放窗口（无警告/无退出）；观察取消的 stand-in 退出；同一计划重试及时就绪只关闭一次（总 spawn 2）。 EN: Persistent no-state: never exits, keeps slow pending notice (0 warnings, responsive); cancelling via status-bar control writes cancel marker and releases window (no warning/no exit); cancel-aware stand-in exits; retry with timely readiness closes once (total spawn 2)."
    with tempfile.TemporaryDirectory(prefix="r3_never_cancel_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="never", max_wait=15) as sp:
            try:
                ws0 = w._workspace_model.snapshot()
                assert w._begin_install_exit(plan) is False and w.isVisible()
                T._pump(3.3)
                assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
                assert warnings == [] and w._pending_handoff is not None
                assert w._update_handoff_state == "confirming_slow" and ticks["n"] >= 50
                snap = X._assert_overlay(w, "confirming_slow", T.tr("ui.update.handoff.confirming_slow"), label="never-slow")
                assert len(snap["handoff_notice"]) <= 45
                info0 = dict(w._pending_handoff.get("info") or {})
                token = info0.get("launch_token")
                assert token and len(sp.spawns) == 1
                # Cancel through the existing status-bar/details action.
                bg = w.update_background
                bg._on_cancel_clicked()
                T._pump(0.45)
                assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
                assert warnings == [] and w._pending_handoff is None, (warnings, w._pending_handoff)
                assert w._update_handoff_state == "cancelled"
                snap_c = X._assert_overlay(w, "cancelled", T.tr("ui.update.handoff.cancelled_notice"), label="never-cancelled")
                assert len(snap_c["handoff_notice"]) <= 40
                record = L.read_handoff_state(cache_dir=cache) or {}
                lock = H._read_json(L.handoff_paths(cache_dir=cache)["lock"]) or {}
                assert record.get("status") == "cancelled" and lock.get("cancel_token") == token, (record, lock)
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 2.5), "cancel-aware stand-in did not exit"
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists(), "cancelled launcher must not install on later parent exit"
                ws_after_cancel = (w._workspace_model.snapshot() == ws0)
                # Retry the same plan; old cancelled launcher is gone, new timely-ready run closes once.
                sp.update_spec(mode="ready_wait", delay=0.12, max_wait=12)
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: not w.isVisible(), 5.0), "retry after cancel did not complete"
                T._pump(0.2)
                assert metrics["exit_requests"] == 1 and metrics["close_calls"] == 1, metrics
                assert len(sp.spawns) == 2 and warnings == [], (len(sp.spawns), warnings)
                assert w._last_handoff_info.get("outcome") == "started" and w._last_handoff_info.get("exit_allowed") is True
                assert sp.parent_exit() and sp.marker_exists()
                assert all(p.poll() is not None for p in sp.procs)
                rec = {"pending_state": "confirming_slow", "pending_ticks": ticks["n"], "pending_warnings": 0,
                       "cancel_visible": True, "cancel_exit_requests": 0, "cancel_close_calls": 0,
                       "cancel_warnings": 0, "cancel_notice": snap_c["handoff_notice"], "cancel_token_set": True,
                       "standin_exited_after_cancel": True, "later_parent_exit_installed": False,
                       "retry_outcome": w._last_handoff_info.get("outcome"), "total_spawns": len(sp.spawns),
                       "final_exit_requests": metrics["exit_requests"], "final_close_calls": metrics["close_calls"],
                       "workspace_preserved": ws_after_cancel and w._workspace_model.snapshot() == ws0, "real_installer_starts": 0}
                _save_case("persistent_no_state_cancel_retry", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_window_close_during_pending_cancels_without_later_install():
    "ZH: 待确认期间关闭窗口：closeEvent 先写取消标记再允许关闭（exit 0/close 1），观察取消的 stand-in 退出；之后模拟原进程正常退出也不会安装。 EN: Closing the window while pending: closeEvent writes the cancel marker before allowing close (0 exit/1 close), the cancel-aware stand-in exits, and a later simulated normal parent exit never installs."
    with tempfile.TemporaryDirectory(prefix="r3_close_pending_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="never", max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                T._pump(0.6)
                assert w._pending_handoff is not None and warnings == [] and len(sp.spawns) == 1
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                w.close()
                T._pump(0.45)
                assert not w.isVisible(), "window should close after cancellation was confirmed"
                # ZH: 新的撤回协议先忽略未确认的关窗，启动器确认后再真正关闭，因此 close 调用次数可为 1（同事件确认）或 2（先忽略后确认关闭）；exit 请求必须为 0。 EN: The new withdrawal protocol ignores an unconfirmed close and closes only after launcher confirmation, so close() may be called 1 (confirmed in same event) or 2 times (ignored then confirmed); exit requests must stay 0.
                assert metrics["exit_requests"] == 0 and 1 <= metrics["close_calls"] <= 2, metrics
                assert w._pending_handoff is None and warnings == []
                record = L.read_handoff_state(cache_dir=cache) or {}
                lock = H._read_json(L.handoff_paths(cache_dir=cache)["lock"]) or {}
                assert record.get("status") == "cancelled" and lock.get("cancel_token") == token, (record, lock)
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 2.5), "stand-in did not observe cancel on window close"
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists(), "stale launcher must not install after window close and later normal exit"
                rec = {"window_closed": not w.isVisible(), "exit_requests": metrics["exit_requests"],
                       "close_calls": metrics["close_calls"], "warnings": list(warnings),
                       "record_status": "cancelled", "cancel_token_set": True, "standin_exited": True,
                       "later_parent_exit_installed": False, "qt_ticks": ticks["n"], "real_installer_starts": 0}
                _save_case("window_close_pending", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_old_token_and_contradictory_readiness_never_exit():
    "ZH: 旧代 token / 错误启动器 PID / 错误身份 / 错误父进程的 waiting 都不得授权退出：窗口保持待确认（警告 0、exit 0/close 0），取消后模拟原进程退出也不会安装。 EN: waiting with an old-generation token, wrong launcher PID, wrong identity or wrong parent never authorises exit: the window stays pending (0 warnings, 0 exit/0 close), and cancelling then simulating parent exit never installs."
    results = {}
    for mode in ("old_token", "bad_owner", "bad_identity"):
        name = "contradictory_" + mode
        with tempfile.TemporaryDirectory(prefix="r3_bad_" + mode + "_") as td:
            folder = Path(td)
            w, plan, cache = _window(folder)
            metrics = X._instrument_exit(w)
            timer, ticks = X._tick_timer(20)
            with _capture_warnings() as warnings, _spawner(folder, mode=mode, delay=0.15, hold=12) as sp:
                try:
                    t0 = time.monotonic()
                    assert w._begin_install_exit(plan) is False and w.isVisible()
                    T._pump(1.1)
                    assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
                    assert warnings == [] and w._pending_handoff is not None, (warnings, w._pending_handoff)
                    assert w._update_handoff_state in ("confirming", "confirming_slow")
                    ev = w._last_handoff_check or {}
                    assert ev.get("decision") == "invalid", ev
                    assert "contradictory_readiness" in str(ev.get("reason") or ""), ev
                    assert len(sp.spawns) == 1 and sp.procs and sp.procs[0].poll() is None
                    # Cancel (non-blocking request) and wait for launcher-confirmed cancellation; verify no later install.
                    assert w._cancel_pending_handoff(reason="user_cancel") in (True, False)
                    assert _wait_until(lambda: w._pending_handoff is None, 4.0), (w._update_handoff_state, w._last_handoff_check)
                    T._pump(0.2)
                    assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
                    assert warnings == [] and w._pending_handoff is None
                    assert w._update_handoff_state == "cancelled"
                    assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 2.5), sp.log_text()
                    sp.parent_exit(timeout=2.0)
                    assert not sp.marker_exists(), "contradictory launcher must never install"
                    rec = {"mode": mode, "decision": ev.get("decision"), "reason": ev.get("reason"),
                           "status": ev.get("status"), "visible": True, "exit_requests": 0, "close_calls": 0,
                           "warnings": list(warnings), "confirmed_after_cancel": True, "installer_marker": False,
                           "elapsed_checked": round(time.monotonic() - t0, 2), "real_installer_starts": 0}
                    results[mode] = rec
                    _save_case(name, rec)
                finally:
                    timer.stop()
                    T._close_win(w)
    _save_case("contradictory_summary", {"results": results})
    return results


def test_recheck_pending_stays_safe_then_late_ready_closes_once():
    "ZH: 待确认中点击重新检测：仍就绪不明时保持窗口/慢提示、不退出（警告 0）；随后迟到可信 waiting 到达仍只关闭一次。 EN: Re-check during pending: while readiness is still unknown keep window/slow notice and do not exit (0 warnings); a later trusted waiting still closes exactly once."
    with tempfile.TemporaryDirectory(prefix="r3_recheck_pending_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="ready_wait", delay=3.45, max_wait=12) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                T._pump(0.7)
                res = w._recheck_pending_handoff()
                T._pump(0.25)
                assert res == "pending", res
                assert w.isVisible() and metrics["exit_requests"] == 0 and metrics["close_calls"] == 0, metrics
                assert warnings == [] and w._pending_handoff is not None
                assert w._update_handoff_state == "confirming_slow"
                snap = X._assert_overlay(w, "confirming_slow", T.tr("ui.update.handoff.confirming_slow"), label="recheck-pending")
                assert "Current state" in snap.get("status_accessible", "") or "当前状态" in str((w.update_background.strip().lbl_detail.text() if w.update_background else "")), snap
                assert _wait_until(lambda: not w.isVisible(), 5.5), "late readiness after re-check did not close"
                T._pump(0.2)
                assert metrics["exit_requests"] == 1 and metrics["close_calls"] == 1, metrics
                assert warnings == [] and len(sp.spawns) == 1
                assert w._last_handoff_info.get("outcome") == "started" and sp.parent_exit() and sp.marker_exists()
                rec = {"recheck_result": res, "visible_at_recheck": True, "exit_requests_at_recheck": 0,
                       "close_calls_at_recheck": 0, "warnings": list(warnings), "state_at_recheck": "confirming_slow",
                       "final_exit_requests": metrics["exit_requests"], "final_close_calls": metrics["close_calls"],
                       "spawn_calls": len(sp.spawns), "installer_marker": sp.marker_exists(),
                       "qt_ticks": ticks["n"], "real_installer_starts": 0}
                _save_case("recheck_pending_late_ready", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_p1_reused_and_preparing_use_statusbar_with_zero_warnings():
    "ZH: 普通复用/准备（正常与重试两条路径）不调用 QMessageBox.warning、不写 ERROR；提示进入既有状态栏任务项与详情层（短文案、非模态、可操作）；A 成功只关闭一次，B 复用/重试均不退出、spawn 总数 1。 EN: Ordinary reuse/preparing (both normal and retry paths) never call QMessageBox.warning or log ERROR; notices use the existing status-bar task item/details (short text, non-modal, actionable); A closes once on success; B neither exits on preparing nor on reuse, total spawn 1."
    with tempfile.TemporaryDirectory(prefix="r3_p1_notice_") as td:
        folder = Path(td)
        qs, svc, plan, _path, cache = T._make_plan(folder)
        w_a, w_b, qs_b = X._two_windows(folder, qs, svc)
        metrics_a, metrics_b = X._instrument_exit(w_a), X._instrument_exit(w_b)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="ready_wait", delay=2.15, max_wait=15) as sp:
            try:
                w_a._set_page(UI.PAGE_HEAT); w_a.settings.setValue("rework3/work_marker", "A-keep"); w_a.settings.sync(); T._pump(0.1)
                w_b._set_page(UI.PAGE_TREND); w_b.settings.setValue("rework3/work_marker", "B-keep"); w_b.settings.sync(); T._pump(0.1)
                ws_b0 = w_b._workspace_model.snapshot()
                assert w_a._begin_install_exit(plan) is False and w_a.isVisible()
                T._pump(0.3)
                assert w_a._update_handoff_state == "confirming" and warnings == [] and len(sp.spawns) == 1
                # B requests the same task while A is still preparing -> non-blocking preparing notice, no spawn, no exit.
                b_begin = w_b._begin_install_exit(plan)
                T._pump(0.4)
                assert b_begin is False and w_b.isVisible(), (b_begin, warnings)
                assert warnings == [], ("ordinary preparing must not call QMessageBox.warning", warnings)
                assert w_b._update_handoff_state == "preparing" and w_b._last_handoff_info.get("outcome") == "preparing"
                assert w_b._last_handoff_info.get("exit_allowed") is False
                assert metrics_b["exit_requests"] == 0 and metrics_b["close_calls"] == 0, metrics_b
                assert len(sp.spawns) == 1 and metrics_a["exit_requests"] == 0, (sp.spawns, metrics_a)
                snap_prep = X._assert_overlay(w_b, "preparing", T.tr("ui.update.handoff.preparing"), label="B-preparing")
                assert len(snap_prep["handoff_notice"]) <= 40, snap_prep["handoff_notice"]
                assert T.APP.activeModalWidget() is None and w_b.update_background.strip().windowModality() == Qt.NonModal
                strip_b = w_b.update_background.strip()
                assert strip_b.details_panel.isVisible() and strip_b.btn_retry.isVisible() and strip_b.btn_open_window.isVisible()
                assert T.tr("ui.update.handoff.preparing_detail") in strip_b.lbl_detail.text()
                ws_b_saved, qs_b_now = X._qs_workspace(folder / "settings_b.ini")
                assert ws_b_saved == ws_b0 and qs_b_now.value("rework3/work_marker") == "B-keep"
                # A receives timely readiness and closes once.
                assert _wait_until(lambda: not w_a.isVisible(), 5.0), "A did not close after timely readiness"
                T._pump(0.2)
                assert metrics_a["exit_requests"] == 1 and metrics_a["close_calls"] == 1, metrics_a
                assert warnings == [] and len(sp.spawns) == 1
                assert w_a._last_handoff_info.get("outcome") == "started"
                # Retry path: B retries via the status-bar Retry action -> reused notice, still no warning and no exit.
                bg_b = w_b.update_background
                bg_b._on_retry_clicked()
                T._pump(0.55)
                assert w_b.isVisible() and metrics_b["exit_requests"] == 0 and metrics_b["close_calls"] == 0, metrics_b
                assert warnings == [], ("ordinary reuse after retry must not call QMessageBox.warning", warnings)
                assert w_b._update_handoff_state == "reused" and w_b._last_handoff_info.get("outcome") == "reused"
                assert w_b._last_handoff_info.get("exit_allowed") is False and len(sp.spawns) == 1
                snap_reuse = X._assert_overlay(w_b, "reused", T.tr("ui.update.handoff.reused"), label="B-reused-retry")
                assert len(snap_reuse["handoff_notice"]) <= 40 and "另一个窗口" in snap_reuse["handoff_notice"]
                assert strip_b.details_panel.isVisible() and strip_b.btn_dismiss.isVisible() and strip_b.btn_open_window.isVisible()
                assert T.tr("ui.update.handoff.reused_detail") in strip_b.lbl_detail.text()
                assert T.APP.activeModalWidget() is None and strip_b.windowModality() == Qt.NonModal
                assert w_b._workspace_model.snapshot() == ws_b0 and qs_b_now.value("rework3/work_marker") == "B-keep"
                # Dismissing the non-blocking notice keeps B open and restores the permanent update chip.
                bg_b._on_dismiss_clicked()
                T._pump(0.3)
                assert w_b.isVisible() and metrics_b["exit_requests"] == 0 and metrics_b["close_calls"] == 0
                assert w_b._pending_handoff is None and w_b._install_exit_active is False
                w_b._set_page(UI.PAGE_DIAG); T._pump(0.1); assert w_b.page == UI.PAGE_DIAG and w_b.isVisible()
                assert sp.parent_exit() and sp.marker_exists() and all(p.poll() is not None for p in sp.procs)
                rec = {"normal_preparing": {"warning_calls": 0, "state": "preparing", "notice": snap_prep["handoff_notice"],
                                            "strip_visible": snap_prep["strip_visible"], "details_visible": snap_prep["details_panel_visible"],
                                            "exit_requests": 0, "close_calls": 0, "spawns": 1},
                       "a_success": {"exit_requests": metrics_a["exit_requests"], "close_calls": metrics_a["close_calls"],
                                     "outcome": w_a._last_handoff_info.get("outcome")},
                       "retry_reuse": {"warning_calls": 0, "state": "reused", "notice": snap_reuse["handoff_notice"],
                                       "strip_visible": snap_reuse["strip_visible"], "details_visible": snap_reuse["details_panel_visible"],
                                       "exit_requests": 0, "close_calls": 0, "spawns_total": len(sp.spawns)},
                       "warnings_all": list(warnings), "b_visible_after_dismiss": w_b.isVisible(), "b_interactive": True,
                       "non_modal": True, "installer_marker": sp.marker_exists(), "qt_ticks": ticks["n"],
                       "real_installer_starts": 0}
                _save_case("p1_reused_preparing_notices", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w_a)
                T._close_win(w_b)


def test_monitor_pid_only_launcher_ownership_is_accepted():
    "ZH: 启动器归属兼容：状态只写 monitor_pid（真实脚本 launcher_pid/monitor_pid 同为 $PID）且与 spawn 的启动器 PID 一致时，视为可信就绪并只关闭一次；矛盾/缺失仍不授权由旧代矛盾用例覆盖。 EN: Launcher-ownership compatibility: a state that carries only monitor_pid (the real script writes launcher_pid and monitor_pid as the same $PID) equal to the spawned launcher PID counts as trusted readiness and closes once; contradictory/missing ownership stays refused (covered by old-generation/contradictory cases)."
    with tempfile.TemporaryDirectory(prefix="r3_monitor_only_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="monitor_only", delay=0.12, max_wait=12) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: not w.isVisible(), 5.0), "monitor_pid-only readiness was not accepted"
                T._pump(0.2)
                assert metrics["exit_requests"] == 1 and metrics["close_calls"] == 1 and len(sp.spawns) == 1, metrics
                assert warnings == [] and w._last_handoff_info.get("outcome") == "started"
                assert w._last_handoff_info.get("exit_allowed") is True
                state = L.read_handoff_state(cache_dir=cache) or {}
                assert state.get("status") == "waiting" and "launcher_pid" not in state, state
                assert state.get("monitor_pid") == w._last_handoff_info.get("launcher_pid"), (state.get("monitor_pid"), w._last_handoff_info.get("launcher_pid"))
                assert sp.parent_exit() and sp.marker_exists(), "launcher ownership was valid; marker should be written after parent exit"
                rec = {"accepted_monitor_pid_only": True, "state_keys": sorted(state.keys()),
                       "outcome": w._last_handoff_info.get("outcome"), "exit_requests": metrics["exit_requests"],
                       "close_calls": metrics["close_calls"], "spawns": len(sp.spawns), "warnings": 0,
                       "installer_marker": True, "qt_ticks": ticks["n"], "real_installer_starts": 0}
                _save_case("monitor_pid_only_ownership", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_cancel_while_old_launcher_lingering_stays_withdrawing_then_retry_succeeds():
    "ZH: 取消后旧启动器仍在收尾（linger 2.5s）：确认前保持 withdrawing（不显示已取消、pending 不清、窗口不关、不退出、没有警告），立即重试/重新检测都被拒绝且不双启动；旧启动器退出并确认后才转为已取消，随后重试及时就绪只关闭一次（总 spawn 2）。 EN: After cancel while the old launcher is still winding down (2.5s linger): stay withdrawing until confirmed (not shown cancelled, pending kept, window open, no exit, no warnings); immediate retry/re-check is refused and never double-starts; only after the old launcher exits and confirmation arrives does it become cancelled; a subsequent timely-ready retry closes once (2 spawns total)."
    with tempfile.TemporaryDirectory(prefix="r4_cancel_lingering_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="never", delay=0.05, cancel_linger=2.5, max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0), w._last_handoff_check
                T._pump(0.2)
                bg = w.update_background
                bg._on_cancel_clicked()
                T._pump(0.35)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert warnings == [] and isinstance(w._pending_handoff, dict), (warnings, w._pending_handoff)
                assert w._pending_handoff.get("cancel_requested") is True, w._pending_handoff
                assert sp.procs and sp.procs[0].poll() is None, "old launcher should still be lingering"
                # 确认前绝不显示已取消、不放行第二份任务：立即重试与重新检测都不得关闭/双启动，也不得误报复用。
                before_state = w._update_handoff_state
                assert before_state in ("withdrawing", "withdrawing_slow"), before_state
                assert w._retry_handoff_notice() is False and w.isVisible()
                assert w._recheck_pending_handoff() == "pending", w._last_handoff_check
                T._pump(0.2)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert len(sp.spawns) == 1 and warnings == [], (len(sp.spawns), warnings)
                assert isinstance(w._pending_handoff, dict) and w._pending_handoff.get("cancel_requested") is True
                assert w._update_handoff_state in ("withdrawing", "withdrawing_slow"), w._update_handoff_state
                assert w._update_handoff_state != "cancelled" and w._last_handoff_outcome not in ("cancelled", "started")
                snap_wait = X._assert_overlay(w, w._update_handoff_state, T.tr("ui.update.handoff.withdrawing_slow" if w._update_handoff_state == "withdrawing_slow" else "ui.update.handoff.withdrawing"), label="cancel-lingering-withdrawing")
                assert sp.procs and sp.procs[0].poll() is None, "stand-in should still be lingering while withdrawing"
                # 旧启动器退出并确认取消后才允许转为已取消；不自动关闭/退出。
                assert _wait_until(lambda: w._pending_handoff is None, 5.0), (w._update_handoff_state, w._last_handoff_check)
                T._pump(0.25)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert warnings == [] and w._update_handoff_state == "cancelled", (warnings, w._update_handoff_state)
                assert sp.procs and sp.procs[0].poll() is not None, "old launcher should have exited"
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 4.0), "lingering stand-in did not exit"
                T._pump(0.2)
                lock = H._read_json(L.handoff_paths(cache_dir=cache)["lock"]) or {}
                assert lock.get("cancel_token") == (w._last_handoff_info or {}).get("launch_token"), lock
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists(), "cancelled launcher must not install on later parent exit"
                snap_c = X._assert_overlay(w, "cancelled", T.tr("ui.update.handoff.cancelled_notice"), label="cancel-lingering-confirmed")
                # 确认后才允许重试；旧启动器已退出，重试及时就绪只关闭一次（总 spawn 2）。
                sp.update_spec(mode="ready_wait", delay=0.12, cancel_linger=0.0, max_wait=12)
                assert w._retry_handoff_notice() is False and w.isVisible()
                assert _wait_until(lambda: not w.isVisible(), 5.0), "retry after confirmed cancel did not complete"
                T._pump(0.2)
                assert len(sp.spawns) == 2 and metrics["close_calls"] == 1 and metrics["exit_requests"] == 1, (len(sp.spawns), metrics)
                assert warnings == [] and w._last_handoff_info.get("outcome") == "started" and w._last_handoff_info.get("exit_allowed") is True
                assert sp.parent_exit() and sp.marker_exists()
                rec = {"stage_before_confirm": before_state, "pending_kept_before_confirm": True, "not_cancelled_before_confirm": True,
                       "retry_refused_before_confirm": True, "recheck_result_before_confirm": "pending", "spawns_before_confirm": 1,
                       "withdraw_notice": snap_wait["handoff_notice"], "old_launcher_lingered": True, "old_launcher_exited": True,
                       "confirmed_notice": snap_c["handoff_notice"], "retry_outcome": "started", "total_spawns": 2,
                       "final_close_calls": 1, "final_exit_requests": 1, "warnings": 0, "installer_marker": True,
                       "qt_ticks": ticks["n"], "real_installer_starts": 0}
                _save_case("cancel_lingering_withdrawing", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)

def test_stale_failed_attempt_while_old_launcher_alive_is_not_reused():
    "ZH: 失败状态已写但旧启动器仍在收尾（hold 2.3s）时立即重试：不误报复用/不双启动/不关闭；旧启动器退出后重试成功只关闭一次（总 spawn 2）。 EN: After a failed state was written while the old launcher is still cleaning up (2.3s hold), an immediate retry is not mis-reused and does not double-start or close; after it exits, retry succeeds and closes once (2 spawns total)."
    with tempfile.TemporaryDirectory(prefix="r3_stale_failed_") as td:
        folder = Path(td)
        w, plan, cache = _window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with _capture_warnings() as warnings, _spawner(folder, mode="fail_state", hold=2.3, delay=0.05, max_wait=12) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._pending_handoff is None and w._update_handoff_state == "failed", 4.0), w._last_handoff_check
                T._pump(0.15)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert len(warnings) == 1 and len(sp.spawns) == 1, (warnings, len(sp.spawns))
                assert sp.procs and sp.procs[0].poll() is None, "failed stand-in should still be cleaning up"
                assert w._retry_handoff_notice() is False
                T._pump(0.2)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert len(sp.spawns) == 1 and len(warnings) == 1, (len(sp.spawns), warnings)
                assert w._last_handoff_info.get("outcome") == "preparing" and w._last_handoff_info.get("stale_attempt") is True, w._last_handoff_info
                snap_stale = X._assert_overlay(w, "preparing", T.tr("ui.update.handoff.preparing"), label="stale-failed-preparing")
                assert sp.procs and sp.procs[0].poll() is None, "stand-in should still be holding during stale retry"
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 4.0), "failed stand-in did not exit"
                T._pump(0.15)
                sp.update_spec(mode="ready_wait", hold=0.0, delay=0.12, max_wait=12)
                assert w._retry_handoff_notice() is False and w.isVisible()
                assert _wait_until(lambda: not w.isVisible(), 5.0), "retry after stale exit did not complete"
                T._pump(0.2)
                assert len(sp.spawns) == 2 and metrics["close_calls"] == 1 and metrics["exit_requests"] == 1, (len(sp.spawns), metrics)
                assert len(warnings) == 1 and w._last_handoff_info.get("outcome") == "started" and w._last_handoff_info.get("exit_allowed") is True
                assert sp.parent_exit() and sp.marker_exists()
                rec = {"stale_outcome": "preparing", "stale_attempt": True, "stale_retry_close_calls": 0,
                       "stale_retry_exit_requests": 0, "stale_retry_spawns": 1, "stale_notice": snap_stale["handoff_notice"],
                       "first_failure_warnings": 1, "old_launcher_held": True, "old_launcher_exited": True,
                       "retry_outcome": "started", "total_spawns": 2, "final_close_calls": 1,
                       "final_exit_requests": 1, "installer_marker": True, "qt_ticks": ticks["n"], "real_installer_starts": 0}
                _save_case("stale_failed_not_reused", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_real_powershell_cancel_prevents_later_install():
    "ZH: 真实 PowerShell 交接脚本 + 独立原进程替身：defer 确认得到 pending；等待 waiting 后写取消标记/状态；原进程退出后脚本记录取消并退出，不启动安装器、不遗留进程。 EN: Real PowerShell handoff script + independent decoy original process: deferred confirm returns pending; after waiting, write cancel marker/state; when decoy exits the script logs cancellation and exits without starting any installer or leaving a process."
    with tempfile.TemporaryDirectory(prefix="r3_real_cancel_") as td:
        folder = Path(td)
        qs, svc, plan, _path, cache = T._make_plan(folder)
        state_dir = folder / "handoff_real"
        app = folder / "install"; app.mkdir()
        app_s = H.canonical_app_dir(app)
        decoy = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(30)"])
        launcher_pid = None
        try:
            res = L.launch_update_handoff(plan, pid=decoy.pid, cache_dir=cache, state_dir=state_dir,
                                          app_dir=app_s, defer_confirmation=True, notify=lambda *a: None, timeout=20)
            launcher_pid = res.get("launcher_pid")
            assert res.get("ok") is True and res.get("started") is False and res.get("exit_allowed") is False, res
            assert res.get("outcome") == "confirming" and res.get("pending_confirmation") is True, res
            assert type(launcher_pid) is int and launcher_pid > 0, res
            ready = _wait_until(lambda: (L.read_handoff_state(state_dir=state_dir) or {}).get("status") == "waiting", 15.0)
            assert ready, (L.read_handoff_state(state_dir=state_dir), L._probe_process(launcher_pid))
            state_wait = L.read_handoff_state(state_dir=state_dir) or {}
            assert state_wait.get("launch_token") == res.get("launch_token") and state_wait.get("original_pid") == decoy.pid, state_wait
            cancelled = L.cancel_pending_handoff(res, reason="test_cancel", plan=plan, pid=decoy.pid)
            assert cancelled.get("ok") is True, cancelled
            state_c = L.read_handoff_state(state_dir=state_dir) or {}
            lock = H._read_json(L.handoff_paths(state_dir=state_dir)["lock"]) or {}
            assert state_c.get("status") == "cancelled" and lock.get("cancel_token") == res.get("launch_token"), (state_c, lock)
            decoy.terminate()
            decoy.wait(timeout=5)
            exited = _wait_until(lambda: L._probe_process(launcher_pid).get("alive") is not True, 8.0)
            assert exited, L._probe_process(launcher_pid)
            paths = L.handoff_paths(state_dir=state_dir)
            log = paths["log"].read_text(encoding="utf-8", errors="replace") if paths["log"].is_file() else ""
            assert "installer started interactively" not in log, log
            assert "cancelled" in log or "cancel" in log, log
            after = L.read_handoff_state(state_dir=state_dir) or {}
            assert after.get("status") == "cancelled", after
            rec = {"launch_outcome": res.get("outcome"), "started": res.get("started"),
                   "exit_allowed": res.get("exit_allowed"), "ready_waiting_observed": ready,
                   "cancel_result": cancelled, "script_exited": exited,
                   "installer_started_log_count": log.count("installer started interactively"),
                   "cancel_logged": ("cancelled" in log or "cancel" in log), "record_status": after.get("status"),
                   "launcher_pid": launcher_pid, "real_installer_starts": 0,
                   "boundary": "real PowerShell fixed handoff monitor; decoy original process; no real installer"}
            _save_case("real_powershell_cancel", rec)
            return rec
        finally:
            try:
                if decoy.poll() is None:
                    decoy.terminate()
                    decoy.wait(timeout=3)
            except Exception:
                pass
            try:
                L.reset_handoff_state(cache_dir=cache, state_dir=state_dir)
            except Exception:
                pass


TESTS = [
    ("timely_ready_closes_once_and_no_warning", test_timely_ready_closes_once_and_no_warning),
    ("late_ready_after_initial_timeout_closes_once", test_late_ready_after_initial_timeout_closes_once),
    ("never_ready_then_failure_and_retry_succeeds", test_never_ready_then_failure_and_retry_succeeds),
    ("early_failure_keeps_window_and_no_close", test_early_failure_keeps_window_and_no_close),
    ("persistent_no_state_pending_cancel_and_retry", test_persistent_no_state_pending_cancel_and_retry),
    ("window_close_during_pending_cancels_without_later_install", test_window_close_during_pending_cancels_without_later_install),
    ("old_token_and_contradictory_readiness_never_exit", test_old_token_and_contradictory_readiness_never_exit),
    ("recheck_pending_stays_safe_then_late_ready_closes_once", test_recheck_pending_stays_safe_then_late_ready_closes_once),
    ("p1_reused_and_preparing_use_statusbar_with_zero_warnings", test_p1_reused_and_preparing_use_statusbar_with_zero_warnings),
    ("monitor_pid_only_launcher_ownership_is_accepted", test_monitor_pid_only_launcher_ownership_is_accepted),
    ("cancel_while_old_launcher_lingering_stays_withdrawing_then_retry_succeeds", test_cancel_while_old_launcher_lingering_stays_withdrawing_then_retry_succeeds),
    ("stale_failed_attempt_while_old_launcher_alive_is_not_reused", test_stale_failed_attempt_while_old_launcher_alive_is_not_reused),
    ("real_powershell_cancel_prevents_later_install", test_real_powershell_cancel_prevents_later_install),
]


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    results = {}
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
    failed = [k for k, v in results.items() if not v["passed"]]
    summary = {"passed": sum(1 for v in results.values() if v["passed"]), "total": len(results),
               "failed": failed, "results": results, "real_installer_starts": 0,
               "evidence_dir": str(EVIDENCE)}
    X._atomic_json(EVIDENCE / "confirm_results.json", summary)
    print(json.dumps({"passed": summary["passed"], "total": summary["total"], "failed": summary["failed"]}, ensure_ascii=False), flush=True)
    return 0 if not summary["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
