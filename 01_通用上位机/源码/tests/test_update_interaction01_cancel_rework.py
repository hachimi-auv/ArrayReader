"""ZH: 更新与交互修正01 / A_返修04 · 取消一致性回归：独立取消信号、启动器确认、文件占用/权限不足/锁读失败、迟到 waiting/旧代写回、撤回时关窗、超时、真实 PowerShell+C# 替身。
EN: Update & Interaction 01 / A rework 04 · cancellation consistency regression: independent cancel signal, launcher ack, file-hold/permission/lock-read failures, late waiting/old-generation writeback, close during withdrawal, timeout, real PowerShell + C# stand-in.

边界：Python 场景使用真实 MainWindow + QApplication 事件循环 + 测试专用 stand-in（不运行安装器）；真实 PowerShell 场景使用固定脚本 + 测试 C# 替身（sleep/fail，无安装行为）。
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
EVIDENCE = ROOT / "08_验证" / "待复验" / "更新与交互修正01" / "A_返修04" / "evidence" / "cancel"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))
import test_update_interaction01_confirm_rework as C  # noqa: E402

T, X, L, H = C.T, C.X, C.L, C.H


def _save_case(name, payload):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    X._atomic_json(EVIDENCE / (name + ".json"), payload)


def _wait_until(cond, timeout=5.0):
    return T._wait(cond, timeout)


def _paths_for(cache):
    return L.handoff_paths(cache_dir=cache)


def _read_status(state_dir):
    return (L.read_handoff_state(state_dir=state_dir) or {}).get("status")


def _record_ui(w, metrics, sp, warnings, *, token=None, extra=None):
    info = w._last_handoff_info or {}
    token = token or info.get("launch_token") or (w._pending_handoff or {}).get("info", {}).get("launch_token")
    rec = {
        "ui_state": w._update_handoff_state,
        "ui_notice": w._update_handoff_notice_text,
        "visible": w.isVisible(),
        "pending": isinstance(w._pending_handoff, dict),
        "exit_requests": metrics["exit_requests"],
        "close_calls": metrics["close_calls"],
        "warnings": list(warnings),
        "spawns": len(sp.spawns),
        "launcher_alive": bool(sp.procs and sp.procs[0].poll() is None),
        "installer_marker": bool(sp.marker_exists()),
        "token": token,
        "real_installer_starts": 0,
    }
    if isinstance(extra, dict):
        rec.update(extra)
    return rec


def test_lock_held_cancel_nonblocking_waits_for_confirmation():
    "ZH: lock 只读占用时点击取消：点击快速返回（不在 UI 线程做约 2 秒重试），独立取消信号写入；启动器确认前保持 withdrawing（不显示已取消/不关窗/不退出），lock 释放后补写 lock cancel_token 与 cancelled 状态；启动器退出/确认后才显示已取消，parent 退出不安装。 EN: Cancel click while lock is held read-only: click returns quickly (no ~2s UI-thread retry loop), independent cancel signal is written; stays withdrawing until launcher confirms (not cancelled, no close/exit); after lock release lock cancel_token and cancelled state are persisted; only after launcher exits/ack shows cancelled; later parent exit never installs."
    with tempfile.TemporaryDirectory(prefix="r4_lock_held_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="never", cancel_linger=2.0, max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0), w._last_handoff_check
                T._pump(0.25)
                paths = _paths_for(cache)
                lock, state = Path(paths["lock"]), Path(paths["state"])
                assert lock.is_relative_to(folder) and state.is_relative_to(folder)
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                t0 = time.monotonic()
                with lock.open("rb"):
                    w.update_background._on_cancel_clicked()
                    dt = time.monotonic() - t0
                assert dt < 0.8, dt
                T._pump(0.2)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert warnings == [] and isinstance(w._pending_handoff, dict), (warnings, w._pending_handoff)
                assert w._pending_handoff.get("cancel_requested") is True
                assert w._update_handoff_state in ("withdrawing", "withdrawing_slow"), w._update_handoff_state
                assert w._update_handoff_state != "cancelled" and w._last_handoff_outcome not in ("cancelled", "started")
                assert sp.procs and sp.procs[0].poll() is None, "stand-in should still be lingering"
                sig = Path((w._pending_handoff.get("info") or {}).get("cancel_path") or "")
                assert sig.is_file() and sig.is_relative_to(folder), sig
                wait_rec = _record_ui(w, metrics, sp, warnings, token=token, extra={"cancel_token_saved_while_lock_held": (H._read_json(lock) or {}).get("cancel_token") == token})
                # lock 释放后，异步短重试应补写 lock cancel_token 与 cancelled 状态；启动器仍 linger，UI 不得提前显示已取消。
                assert _wait_until(lambda: (H._read_json(lock) or {}).get("cancel_token") == token, 3.0), (H._read_json(lock), w._last_handoff_check)
                assert (H._read_json(state) or {}).get("status") == "cancelled"
                T._pump(0.2)
                assert w.isVisible() and isinstance(w._pending_handoff, dict) and w._update_handoff_state in ("withdrawing", "withdrawing_slow"), w._update_handoff_state
                assert warnings == [] and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0
                # 启动器退出后才确认取消。
                assert _wait_until(lambda: w._pending_handoff is None, 6.0), (w._update_handoff_state, w._last_handoff_check)
                T._pump(0.25)
                assert warnings == [] and w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert w._update_handoff_state == "cancelled"
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 3.0)
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists(), "cancelled launcher must not install on later normal exit"
                rec = _record_ui(w, metrics, sp, warnings, token=token, extra={
                    "click_seconds": round(dt, 3), "withdraw_notice": wait_rec["ui_notice"], "withdraw_state": wait_rec["ui_state"],
                    "lock_cancel_token_saved_after_release": True, "final_record": (H._read_json(state) or {}).get("status"),
                    "launcher_ack": (H._read_json(_paths_for(cache)["lock"]) or {}).get("cancel_token") == token,
                    "confirmed_only_after_launcher_exit": True, "qt_ticks": ticks["n"]})
                _save_case("lock_held_cancel", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_state_held_cancel_recovers_and_persists_terminal_state():
    "ZH: state 只读占用时点击取消：独立信号仍送达，启动器确认（ack+退出）后显示已取消；释放后异步补写 cancelled 状态与 lock cancel_token；不退出/不安装。 EN: Cancel click while state is held read-only: independent signal still delivered; after launcher ack+exit it shows cancelled; after release the cancelled state and lock cancel_token are persisted asynchronously; no exit/install."
    with tempfile.TemporaryDirectory(prefix="r4_state_held_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="never", max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.25)
                paths = _paths_for(cache)
                lock, state = Path(paths["lock"]), Path(paths["state"])
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                t0 = time.monotonic()
                with state.open("rb"):
                    w.update_background._on_cancel_clicked()
                    dt = time.monotonic() - t0
                assert dt < 0.8, dt
                T._pump(0.2)
                assert warnings == [] and w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert _wait_until(lambda: w._pending_handoff is None, 5.0), (w._update_handoff_state, w._last_handoff_check)
                assert w._update_handoff_state == "cancelled"
                assert _wait_until(lambda: (H._read_json(lock) or {}).get("cancel_token") == token, 3.0), H._read_json(lock)
                assert _wait_until(lambda: (H._read_json(state) or {}).get("status") == "cancelled", 4.0), H._read_json(state)
                assert warnings == [] and w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 3.0)
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists()
                rec = _record_ui(w, metrics, sp, warnings, token=token, extra={
                    "click_seconds": round(dt, 3), "final_record": (H._read_json(state) or {}).get("status"),
                    "lock_cancel_token_saved": (H._read_json(lock) or {}).get("cancel_token") == token, "qt_ticks": ticks["n"]})
                _save_case("state_held_cancel", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_both_lock_and_state_held_signal_still_delivers_and_recovers():
    "ZH: lock 与 state 同时只读占用：取消信号仍独立送达，启动器退出/确认后显示已取消（不退出/不安装）；释放后补写 lock cancel_token 与 cancelled 状态。 EN: Both lock and state held read-only: cancel signal still independently delivered; after launcher exit/ack it shows cancelled (no exit/install); after release lock cancel_token and cancelled state are persisted."
    with tempfile.TemporaryDirectory(prefix="r4_both_held_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="never", cancel_linger=0.8, max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.25)
                paths = _paths_for(cache)
                lock, state = Path(paths["lock"]), Path(paths["state"])
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                t0 = time.monotonic()
                with lock.open("rb"), state.open("rb"):
                    w.update_background._on_cancel_clicked()
                    dt = time.monotonic() - t0
                assert dt < 0.8, dt
                T._pump(0.2)
                assert warnings == [] and w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert _wait_until(lambda: w._pending_handoff is None, 5.0), (w._update_handoff_state, w._last_handoff_check)
                assert w._update_handoff_state == "cancelled"
                assert _wait_until(lambda: (H._read_json(lock) or {}).get("cancel_token") == token, 3.0), H._read_json(lock)
                assert _wait_until(lambda: (H._read_json(state) or {}).get("status") == "cancelled", 4.0), H._read_json(state)
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 4.0)
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists()
                rec = _record_ui(w, metrics, sp, warnings, token=token, extra={
                    "click_seconds": round(dt, 3), "final_record": (H._read_json(state) or {}).get("status"),
                    "lock_cancel_token_saved": (H._read_json(lock) or {}).get("cancel_token") == token, "qt_ticks": ticks["n"]})
                _save_case("both_held_cancel", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_permission_denied_cancel_keeps_protection_then_retry_succeeds():
    "ZH: 取消信号/状态/lock 写入全部失败（模拟权限不足）：不得报告已取消或失败终止/停止跟踪；窗口保持 withdrawing_slow、可重试；恢复后重试取消成功、启动器退出、parent 退出不安装。 EN: All cancel writes fail (simulated permission denied): never report cancelled/final failure or stop tracking; window stays withdrawing_slow with retry; after restore, retry cancels successfully, launcher exits and later parent exit never installs."
    with tempfile.TemporaryDirectory(prefix="r4_perm_denied_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        orig_quick, orig_atomic = L._quick_write_json, L._atomic_write_json
        def _deny_quick(*a, **k):
            return False
        def _deny_atomic(*a, **k):
            raise PermissionError("simulated access denied")
        with C._capture_warnings() as warnings, C._spawner(folder, mode="never", max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.25)
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                L._quick_write_json, L._atomic_write_json = _deny_quick, _deny_atomic
                t0 = time.monotonic()
                w.update_background._on_cancel_clicked()
                dt = time.monotonic() - t0
                assert dt < 0.8, dt
                T._pump(0.35)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert warnings == [] and isinstance(w._pending_handoff, dict), (warnings, w._pending_handoff)
                assert w._pending_handoff.get("cancel_requested") is True
                assert w._update_handoff_state == "withdrawing_slow", (w._update_handoff_state, w._last_handoff_check)
                assert w._update_handoff_state != "cancelled" and w._last_handoff_outcome not in ("cancelled", "failed", "started")
                assert (w._pending_handoff.get("last_cancel_result") or {}).get("requested") is False
                assert sp.procs and sp.procs[0].poll() is None, "old launcher should still be waiting"
                snap_wait = X._assert_overlay(w, "withdrawing_slow", T.tr("ui.update.handoff.withdrawing_slow"), label="perm-denied-withdrawing-slow")
                # 重试撤回在写入仍失败时不得放行第二份任务、不得关闭/退出。
                w.update_background._on_retry_clicked()
                T._pump(0.25)
                assert w.isVisible() and isinstance(w._pending_handoff, dict) and len(sp.spawns) == 1
                assert w._update_handoff_state == "withdrawing_slow" and warnings == []
                assert metrics["close_calls"] == 0 and metrics["exit_requests"] == 0
                wait_rec = _record_ui(w, metrics, sp, warnings, token=token, extra={"notice": snap_wait["handoff_notice"]})
                L._quick_write_json, L._atomic_write_json = orig_quick, orig_atomic
                # 恢复后重试取消：写入信号/lock/state，启动器退出确认，最后已取消；parent 退出不安装。
                w.update_background._on_retry_clicked()
                assert _wait_until(lambda: w._pending_handoff is None, 6.0), (w._update_handoff_state, w._last_handoff_check)
                T._pump(0.3)
                assert w.isVisible() and warnings == [] and w._update_handoff_state == "cancelled", (warnings, w._update_handoff_state)
                assert metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                paths = _paths_for(cache)
                assert _wait_until(lambda: (H._read_json(paths["lock"]) or {}).get("cancel_token") == token, 3.0), H._read_json(paths["lock"])
                assert (H._read_json(paths["state"]) or {}).get("status") == "cancelled", H._read_json(paths["state"])
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 4.0)
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists()
                rec = _record_ui(w, metrics, sp, warnings, token=token, extra={
                    "click_seconds": round(dt, 3), "while_denied": wait_rec, "final_record": (H._read_json(paths["state"]) or {}).get("status"),
                    "retry_after_restore_succeeded": True, "qt_ticks": ticks["n"]})
                _save_case("permission_denied_cancel_then_retry", rec)
                return rec
            finally:
                L._quick_write_json, L._atomic_write_json = orig_quick, orig_atomic
                timer.stop()
                T._close_win(w)


def test_lock_unreadable_is_not_ownership_changed_and_ack_confirms():
    "ZH: lock 读取失败（模拟权限不足）不能被当作已换主/安全解除：保持 withdrawing，独立信号与启动器 ack 确认后转为已取消；不覆盖 lock/state，不退出/不安装。 EN: Lock read failure (simulated access denied) is never treated as ownership takeover/safe release: stay withdrawing; after independent signal and launcher ack confirmation it becomes cancelled; no lock/state overwrite, no exit/install."
    with tempfile.TemporaryDirectory(prefix="r4_lock_unreadable_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        orig_inspect = L._inspect_read_json
        def _fake_inspect(path, *a, **k):
            try:
                if str(path).replace("\\", "/").endswith("ArrayReader_UpdateHandoff.lock"):
                    return ("unreadable", None, "simulated access denied")
            except Exception:
                pass
            return orig_inspect(path, *a, **k)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="never", cancel_linger=1.2, max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.25)
                L._inspect_read_json = _fake_inspect
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                w.update_background._on_cancel_clicked()
                T._pump(0.3)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert warnings == [] and isinstance(w._pending_handoff, dict), (warnings, w._pending_handoff)
                assert w._pending_handoff.get("cancel_requested") is True
                assert w._update_handoff_state in ("withdrawing", "withdrawing_slow"), w._update_handoff_state
                assert w._update_handoff_state != "cancelled" and w._last_handoff_outcome not in ("cancelled", "started")
                chk = w._last_handoff_check or {}
                assert chk.get("lock_read") == "unreadable", chk
                assert "ownership_changed" not in str(chk.get("reason") or "") and chk.get("decision") == "pending", chk
                assert sp.procs and sp.procs[0].poll() is None, "launcher should still be lingering"
                assert _wait_until(lambda: w._pending_handoff is None, 6.0), (w._update_handoff_state, w._last_handoff_check)
                T._pump(0.2)
                assert warnings == [] and w.isVisible() and w._update_handoff_state == "cancelled"
                assert metrics["close_calls"] == 0 and metrics["exit_requests"] == 0
                conf = w._last_handoff_check or {}
                assert conf.get("decision") == "confirmed" and conf.get("launcher_alive") is False, conf
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 3.0)
                paths = _paths_for(cache)
                assert Path(paths["lock"]).is_file() and (H._read_json(paths["lock"]) or {}).get("launch_token") == token
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists()
                rec = _record_ui(w, metrics, sp, warnings, token=token, extra={
                    "withdraw_check": chk, "confirmed_check": conf, "notice": w._update_handoff_notice_text,
                    "final_record": (H._read_json(paths["state"]) or {}).get("status"), "qt_ticks": ticks["n"]})
                _save_case("lock_unreadable_cancel", rec)
                return rec
            finally:
                L._inspect_read_json = orig_inspect
                timer.stop()
                T._close_win(w)


def test_late_waiting_after_cancel_never_restores_task_or_closes():
    "ZH: 点取消后旧启动器仍写下 waiting（迟到/旧代写回）：撤回意图优先，窗口不关闭/不退出/不显示已取消；模拟 parent 退出时启动器拒绝安装并退出，确认后才显示已取消，最终记录 cancelled、marker 无。 EN: After cancel the old launcher still writes late waiting: withdrawal intent wins; window does not close/exit or show cancelled; when the parent is simulated exiting the launcher refuses to install and exits; only then cancelled is shown, final record cancelled and no marker."
    with tempfile.TemporaryDirectory(prefix="r4_late_waiting_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="late_ready_after_cancel", delay=0.45, max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.15)
                w.update_background._on_cancel_clicked()
                # 等待旧启动器写下迟到 waiting（它在 delay 后无视取消直接写 waiting，直到 parent 退出才复核）。
                T._pump(0.65)
                paths = _paths_for(cache)
                assert "wrote late waiting after cancel" in sp.log_text(), sp.log_text()
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert warnings == [] and isinstance(w._pending_handoff, dict), (warnings, w._pending_handoff)
                assert w._pending_handoff.get("cancel_requested") is True
                assert w._update_handoff_state in ("withdrawing", "withdrawing_slow"), w._update_handoff_state
                assert w._update_handoff_state != "cancelled" and w._last_handoff_outcome not in ("cancelled", "started")
                assert sp.procs and sp.procs[0].poll() is None and not sp.marker_exists()
                snap_wait = X._assert_overlay(w, w._update_handoff_state, T.tr("ui.update.handoff.withdrawing_slow" if w._update_handoff_state == "withdrawing_slow" else "ui.update.handoff.withdrawing"), label="late-waiting-withdrawing")
                # 模拟 parent 退出：启动器看到取消/归属仍拒绝安装并写 ack 后退出；UI 只有在此后才确认取消。
                assert sp.parent_exit(timeout=4.0) is False, "late waiting launcher must refuse install after cancel"
                assert not sp.marker_exists()
                assert _wait_until(lambda: w._pending_handoff is None, 5.0), (w._update_handoff_state, w._last_handoff_check)
                T._pump(0.3)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert warnings == [] and w._update_handoff_state == "cancelled"
                assert _wait_until(lambda: (H._read_json(paths["state"]) or {}).get("status") == "cancelled", 3.0), H._read_json(paths["state"])
                rec = _record_ui(w, metrics, sp, warnings, token=(w._last_handoff_info or {}).get("launch_token"), extra={
                    "late_waiting_observed": True, "withdraw_notice": snap_wait["handoff_notice"],
                    "final_record": (H._read_json(paths["state"]) or {}).get("status"), "later_parent_exit_installed": False, "qt_ticks": ticks["n"]})
                _save_case("late_waiting_after_cancel", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_old_token_writeback_during_withdraw_does_not_fake_confirmation():
    "ZH: 撤回中旧代把 state 写成旧 token 的 waiting：不覆盖异主 state、不据此关闭/显示已取消；启动器 ack+退出确认后才取消；lock 保留本代 token；parent 退出不安装。 EN: During withdrawal an old generation writes state with an old-token waiting: never overwrite foreign state or close/show cancelled from that; only launcher ack+exit confirms cancellation; lock keeps this generation token; later parent exit never installs."
    with tempfile.TemporaryDirectory(prefix="r4_old_writeback_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="never", cancel_linger=1.5, max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.25)
                paths = _paths_for(cache)
                lock, state = Path(paths["lock"]), Path(paths["state"])
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                w.update_background._on_cancel_clicked()
                T._pump(0.25)
                assert _wait_until(lambda: (H._read_json(lock) or {}).get("cancel_token") == token, 3.0)
                # 旧代/外部写入旧 token 的 waiting（只改临时 state；lock 仍为本代）。
                old = H._read_json(state) or {}
                old.update({"launch_token": "0" * 32, "status": "waiting", "message": "old-generation writeback"})
                L._atomic_write_json(state, old)
                T._pump(0.35)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert warnings == [] and isinstance(w._pending_handoff, dict), (warnings, w._pending_handoff)
                assert w._update_handoff_state in ("withdrawing", "withdrawing_slow"), w._update_handoff_state
                assert w._update_handoff_state != "cancelled" and w._last_handoff_outcome not in ("cancelled", "started")
                assert (H._read_json(state) or {}).get("launch_token") == "0" * 32, "foreign old-token state must not be overwritten"
                assert sp.procs and sp.procs[0].poll() is None
                assert _wait_until(lambda: w._pending_handoff is None, 6.0), (w._update_handoff_state, w._last_handoff_check)
                T._pump(0.35)
                assert warnings == [] and w.isVisible() and w._update_handoff_state == "cancelled"
                assert metrics["close_calls"] == 0 and metrics["exit_requests"] == 0
                conf = w._last_handoff_check or {}
                assert conf.get("decision") == "confirmed" and conf.get("ack_valid") is True and conf.get("launcher_alive") is False, conf
                assert (H._read_json(lock) or {}).get("launch_token") == token
                assert (H._read_json(state) or {}).get("launch_token") == "0" * 32
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 4.0)
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists()
                rec = _record_ui(w, metrics, sp, warnings, token=token, extra={
                    "old_token_state_preserved": True, "confirmed_check": conf, "final_ui_state": w._update_handoff_state,
                    "later_parent_exit_installed": False, "qt_ticks": ticks["n"]})
                _save_case("old_token_writeback_during_withdraw", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_cancel_then_close_waits_for_confirmation_and_never_installs():
    "ZH: 点取消后立即关窗：确认前窗口保持打开（不显示已取消/不退出）；启动器退出确认后才真正关闭（close 1 次有效，exit 0）；之后模拟 parent 退出不安装。 EN: Clicking cancel then closing immediately: window stays open before confirmation (not cancelled/no exit); after launcher exit/confirmation it actually closes (one effective close, 0 exits); later simulated parent exit never installs."
    with tempfile.TemporaryDirectory(prefix="r4_cancel_then_close_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="never", cancel_linger=1.6, max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.25)
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                w.update_background._on_cancel_clicked()
                T._pump(0.25)
                assert isinstance(w._pending_handoff, dict) and w._pending_handoff.get("cancel_requested") is True
                assert w.isVisible() and w._update_handoff_state in ("withdrawing", "withdrawing_slow"), w._update_handoff_state
                w.close()
                T._pump(0.35)
                assert w.isVisible(), "window must stay open while withdrawal is unconfirmed"
                assert isinstance(w._pending_handoff, dict) and w._pending_handoff.get("cancel_after_close") is True
                assert metrics["exit_requests"] == 0 and metrics["close_calls"] == 1, metrics
                assert warnings == [] and w._update_handoff_state in ("withdrawing", "withdrawing_slow"), w._update_handoff_state
                snap_wait = X._assert_overlay(w, w._update_handoff_state, T.tr("ui.update.handoff.withdrawing_slow" if w._update_handoff_state == "withdrawing_slow" else "ui.update.handoff.withdrawing"), label="cancel-then-close-withdrawing")
                assert _wait_until(lambda: not w.isVisible(), 6.0), (w._update_handoff_state, w._last_handoff_check, metrics)
                T._pump(0.3)
                assert metrics["exit_requests"] == 0 and 1 <= metrics["close_calls"] <= 2, metrics
                assert warnings == [] and w._pending_handoff is None
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 4.0)
                paths = _paths_for(cache)
                assert _wait_until(lambda: (H._read_json(paths["state"]) or {}).get("status") == "cancelled", 3.0), H._read_json(paths["state"])
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists()
                rec = {"ui_notice_before_close": snap_wait["handoff_notice"], "window_closed_after_confirm": not w.isVisible(),
                       "exit_requests": metrics["exit_requests"], "close_calls": metrics["close_calls"], "warnings": list(warnings),
                       "pending": w._pending_handoff is not None, "final_record": (H._read_json(paths["state"]) or {}).get("status"),
                       "spawns": len(sp.spawns), "launcher_alive": bool(sp.procs and sp.procs[0].poll() is None),
                       "later_parent_exit_installed": False, "real_installer_starts": 0, "token": token, "qt_ticks": ticks["n"]}
                _save_case("cancel_then_close", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_timeout_with_lock_and_state_held_fails_only_after_confirmation():
    "ZH: lock 与 state 同时占用时触发待确认超时：启动器收到独立信号并退出/确认后才按 failed（launcher_not_ready）结束；窗口保持、exit 0/close 0、工作区保留；释放后补写 failed 记录，parent 退出不安装。 EN: Pending timeout while both lock and state are held: only after the launcher receives the independent signal, exits and confirms does it finish as failed (launcher_not_ready); window stays, exit 0/close 0, workspace preserved; after release the failed record is persisted and later parent exit never installs."
    with tempfile.TemporaryDirectory(prefix="r4_timeout_held_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="never", max_wait=15) as sp:
            try:
                ws0 = w._workspace_model.snapshot()
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.25)
                paths = _paths_for(cache)
                lock, state = Path(paths["lock"]), Path(paths["state"])
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                w._pending_handoff["max_deadline"] = time.monotonic() - 0.01
                with lock.open("rb"), state.open("rb"):
                    w._poll_handoff_confirmation()
                T._pump(0.2)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                # 若 ack+退出确认已到，可在文件仍占用时完成 failed（确认后才失败，不会显示 cancelled/开始新任务）；否则保持 withdrawing。
                if isinstance(w._pending_handoff, dict):
                    assert warnings == [] and w._pending_handoff.get("cancel_requested") is True, (warnings, w._pending_handoff)
                    assert w._pending_handoff.get("cancel_reason") == "confirmation_timeout"
                    assert w._update_handoff_state in ("withdrawing", "withdrawing_slow"), w._update_handoff_state
                    snap_wait = X._assert_overlay(w, w._update_handoff_state, T.tr("ui.update.handoff.withdrawing_slow" if w._update_handoff_state == "withdrawing_slow" else "ui.update.handoff.withdrawing"), label="timeout-held-withdrawing")
                else:
                    assert len(warnings) == 1 and "launcher_not_ready" in warnings[0], warnings
                    assert w._update_handoff_state == "failed", w._update_handoff_state
                    snap_wait = {"handoff_notice": w._update_handoff_notice_text}
                assert _wait_until(lambda: w._pending_handoff is None, 6.0), (w._update_handoff_state, w._last_handoff_check)
                T._pump(0.5)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert len(warnings) == 1 and "launcher_not_ready" in warnings[0], warnings
                assert w._update_handoff_state == "failed" and w._pending_handoff is None
                assert w._install_exit_in_progress is False
                assert w._workspace_model.snapshot() == ws0
                assert _wait_until(lambda: (H._read_json(state) or {}).get("status") == "failed", 4.0), H._read_json(state)
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 4.0)
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists(), "timed-out launcher must not install on later normal exit"
                rec = {"withdraw_notice": snap_wait["handoff_notice"], "warnings": list(warnings), "ui_state": w._update_handoff_state,
                       "visible": w.isVisible(), "pending": w._pending_handoff is not None, "exit_requests": metrics["exit_requests"],
                       "close_calls": metrics["close_calls"], "workspace_preserved": w._workspace_model.snapshot() == ws0,
                       "final_record": (H._read_json(state) or {}).get("status"), "spawns": len(sp.spawns),
                       "launcher_alive": bool(sp.procs and sp.procs[0].poll() is None), "later_parent_exit_installed": False,
                       "token": token, "real_installer_starts": 0, "qt_ticks": ticks["n"]}
                _save_case("timeout_held_cancel", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


# --------------------------------------------------------------------------- real PowerShell + C# stand-in (test-only, no install)
def _real_base(name):
    import test_update_interaction01_handoff as B  # lazy: sets its own isolated env root
    B._prepare_standin()
    base = Path(tempfile.mkdtemp(prefix="r4_cancel_ps_" + name + "_", dir=str(B.ISOLATION_ROOT / "work")))
    return B, base


def _real_launch(B, base, *, timeout=18.0, mode="sleep"):
    app = base / "install"
    app.mkdir(parents=True, exist_ok=True)
    state_dir = base / "state"
    plan, cache = B._make_plan(base / "build", "2.0.0", "1.2.1")
    exe = Path(plan["installer_path"])
    assert exe.is_relative_to(base) and exe.read_bytes() == B.STANDIN_BYTES and B.STANDIN_BYTES
    B._set_standin_mode(cache, mode)
    paths = L.handoff_paths(state_dir=state_dir)
    assert Path(paths["lock"]).is_relative_to(base)
    decoy = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(30)"])
    res = L.launch_update_handoff(plan, pid=decoy.pid, cache_dir=cache, state_dir=state_dir,
                                  app_dir=H.canonical_app_dir(app), notify=lambda *a: None, timeout=timeout,
                                  defer_confirmation=True)
    log = Path(paths["log"])
    end = time.monotonic() + 8.0
    while _read_status(state_dir) != "waiting" and time.monotonic() < end:
        time.sleep(0.04)
    assert _read_status(state_dir) == "waiting", (_read_status(state_dir), L._probe_process(res.get("launcher_pid")))
    return res, decoy, state_dir, paths, log, plan, cache


def test_real_powershell_cancel_with_lock_held_never_starts_standin():
    "ZH: 真实 PowerShell 固定脚本 + 测试 C# 替身（sleep，无安装行为）：等待 waiting 后只读占用 lock 并调用取消 API；独立取消信号/ack 使脚本在原进程仍存活时退出，实际启动替身次数为 0、状态 cancelled、无安装器证据；随后原进程退出仍不启动。 EN: Real fixed PowerShell script + test C# stand-in (sleep, no install): after waiting, hold lock read-only and call cancel API; independent cancel signal/ack makes the script exit while the original process is still alive; stand-in start count 0, state cancelled, no installer evidence; later original-process exit still does not start it."
    B, base = _real_base("lock_held")
    decoy = None
    try:
        res, decoy, sd, paths, log, plan, cache = _real_launch(B, base, mode="sleep")
        token = res.get("launch_token")
        with open(paths["lock"], "rb"):
            ans = L.cancel_pending_handoff(res, reason="user_cancel", plan=plan, pid=decoy.pid)
        assert ans.get("requested") is True and ans.get("ok") is True, ans
        assert ans.get("cancel_token_saved") is not True  # property not in result; lock deliberately held
        assert decoy.poll() is None, "decoy original process must still be alive at cancel"
        ok = C._wait_until(lambda: L.check_cancel_confirmation(res, plan=plan, pid=decoy.pid).get("decision") == "confirmed", 10.0)
        conf = L.check_cancel_confirmation(res, plan=plan, pid=decoy.pid)
        assert ok, (conf, L._probe_process(res.get("launcher_pid")))
        assert conf.get("ack_valid") is True and conf.get("launcher_alive") is False, conf
        assert decoy.poll() is None, "launcher must exit on cancel while original process still alive"
        ack = H._read_json(Path(res.get("cancel_ack_path") or "")) or {}
        assert ack.get("status") == "cancelled" and ack.get("installer_started") is False, ack
        assert _read_status(sd) == "cancelled", _read_status(sd)
        log_text = log.read_text("utf-8-sig", errors="replace") if log.is_file() else ""
        assert "installer started interactively" not in log_text, log_text
        assert _wait_until(lambda: L._probe_process(res.get("launcher_pid")).get("alive") is not True, 8.0)
        decoy.terminate(); decoy.wait(timeout=5)
        time.sleep(0.8)
        log_text = log.read_text("utf-8-sig", errors="replace") if log.is_file() else ""
        assert log_text.count("installer started interactively") == 0, log_text
        assert _read_status(sd) == "cancelled", _read_status(sd)
        rec = {"case": "real_powershell_cancel_lock_held", "api_ok": ans.get("ok"), "code": ans.get("code"),
               "signal_saved": Path(res.get("cancel_path") or "").is_file(), "ack_saved": bool(ack),
               "cancel_token_in_lock": (H._read_json(paths["lock"]) or {}).get("cancel_token") == token,
               "after_cancel": _read_status(sd), "after_parent_exit": _read_status(sd),
               "standin_started": log_text.count("installer started interactively"),
               "installer_started_state_ever": "installer_started" in (log_text or ""),
               "launcher_alive": L._probe_process(res.get("launcher_pid")).get("alive"), "real_installers": 0}
        _save_case("real_powershell_cancel_lock_held", rec)
        return rec
    finally:
        try:
            if decoy is not None and decoy.poll() is None:
                decoy.terminate(); decoy.wait(timeout=3)
        except Exception:
            pass


def test_real_powershell_normal_exit_starts_standin_once_and_late_cancel_cannot_stop_it():
    "ZH: 真实 PowerShell + C# 替身正常授权路径：原进程退出后启动替身恰好 1 次，记录 installer_started/finished；安装器已启动后再取消只能返回 already_started/started，不写取消 ack、不声称已停止，日志启动次数仍为 1。 EN: Real PowerShell + C# stand-in normal authorised path: after the original process exits the stand-in starts exactly once, recording installer_started/finished; cancelling after the installer started only returns already_started/started, writes no cancel ack, never claims stopped, and the launch count stays 1."
    B, base = _real_base("normal")
    decoy = None
    try:
        res, decoy, sd, paths, log, plan, cache = _real_launch(B, base, mode="sleep")
        decoy.terminate(); decoy.wait(timeout=5)
        assert C._wait_until(lambda: _read_status(sd) == "installer_started", 12.0), (_read_status(sd), L._probe_process(res.get("launcher_pid")))
        late = L.cancel_pending_handoff(res, reason="user_cancel", plan=plan, pid=decoy.pid)
        assert late.get("started") is True and late.get("code") == "already_started", late
        assert late.get("confirmed") is False and late.get("requested") is False, late
        assert not Path(res.get("cancel_ack_path") or "").is_file(), "must not write cancel ack after installer started"
        assert C._wait_until(lambda: _read_status(sd) == "installer_finished", 18.0), (_read_status(sd), L._probe_process(res.get("launcher_pid")))
        assert C._wait_until(lambda: L._probe_process(res.get("launcher_pid")).get("alive") is not True, 8.0)
        log_text = log.read_text("utf-8-sig", errors="replace") if log.is_file() else ""
        starts = log_text.count("installer started interactively")
        assert starts == 1, (starts, log_text[-1200:])
        after = H._read_json(paths["state"]) or {}
        assert after.get("status") == "installer_finished", after.get("status")
        rec = {"case": "real_powershell_normal_exit", "standin_started": starts, "after_finish": after.get("status"),
               "late_cancel_code": late.get("code"), "late_cancel_started": late.get("started"),
               "late_cancel_ack": Path(res.get("cancel_ack_path") or "").is_file(),
               "cancel_signal": Path(res.get("cancel_path") or "").is_file(),
               "launcher_alive": L._probe_process(res.get("launcher_pid")).get("alive"), "real_installers": 0}
        _save_case("real_powershell_normal_exit", rec)
        return rec
    finally:
        try:
            if decoy is not None and decoy.poll() is None:
                decoy.terminate(); decoy.wait(timeout=3)
        except Exception:
            pass


def test_real_powershell_timeout_without_readiness_never_starts_standin():
    "ZH: 真实 PowerShell 在未获确认（原进程不退出、脚本等待超时）时：只写 failed/wait_timeout 并退出，实际启动替身次数为 0；随后原进程退出仍不启动。 EN: Real PowerShell without confirmation (original process does not exit; script wait timeout): writes failed/wait_timeout and exits with stand-in start count 0; later original-process exit does not start it."
    B, base = _real_base("timeout")
    decoy = None
    try:
        res, decoy, sd, paths, log, plan, cache = _real_launch(B, base, timeout=2.0, mode="sleep")
        ok = C._wait_until(lambda: _read_status(sd) == "failed", 12.0)
        assert ok, (_read_status(sd), L._probe_process(res.get("launcher_pid")))
        assert C._wait_until(lambda: L._probe_process(res.get("launcher_pid")).get("alive") is not True, 8.0)
        assert decoy.poll() is None, "decoy original process intentionally still alive"
        after = H._read_json(paths["state"]) or {}
        assert after.get("code") == "wait_timeout", after.get("code")
        log_text = log.read_text("utf-8-sig", errors="replace") if log.is_file() else ""
        assert log_text.count("installer started interactively") == 0, log_text[-1200:]
        decoy.terminate(); decoy.wait(timeout=5)
        time.sleep(0.8)
        log_text = log.read_text("utf-8-sig", errors="replace") if log.is_file() else ""
        assert log_text.count("installer started interactively") == 0, log_text[-1200:]
        assert _read_status(sd) == "failed", _read_status(sd)
        rec = {"case": "real_powershell_timeout", "final_record": _read_status(sd), "code": after.get("code"),
               "standin_started": log_text.count("installer started interactively"),
               "launcher_alive": L._probe_process(res.get("launcher_pid")).get("alive"), "real_installers": 0}
        _save_case("real_powershell_timeout", rec)
        return rec
    finally:
        try:
            if decoy is not None and decoy.poll() is None:
                decoy.terminate(); decoy.wait(timeout=3)
        except Exception:
            pass


def test_state_only_cancelled_text_does_not_confirm_without_marker_or_ack():
    "ZH: 只有 state JSON 写着 cancelled（同 token，无取消信号、无 lock cancel_token、无 ack）不能当取消确认：窗口保持待确认、不显示已取消/不退出；真正取消后仍正确确认且不安装。 EN: A cancelled JSON text in state alone (same token, no cancel signal/lock cancel_token/ack) is not cancellation confirmation: stay pending without cancelled/exit; a real cancel afterwards still confirms correctly and never installs."
    with tempfile.TemporaryDirectory(prefix="r4_state_text_only_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="never", cancel_linger=0.8, max_wait=15) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.25)
                paths = _paths_for(cache)
                lock, state = Path(paths["lock"]), Path(paths["state"])
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                doc = H._read_json(state) or {}
                doc.update({"status": "cancelled", "code": "fake_cancelled_text", "message": "text only", "launch_token": token})
                L._atomic_write_json(state, doc)
                T._pump(0.55)
                assert w.isVisible() and metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                assert warnings == [] and isinstance(w._pending_handoff, dict), (warnings, w._pending_handoff)
                assert w._pending_handoff.get("cancel_requested") is not True
                assert w._update_handoff_state in ("confirming", "confirming_slow"), w._update_handoff_state
                assert w._update_handoff_state != "cancelled" and w._last_handoff_outcome not in ("cancelled", "started")
                assert not (H._read_json(lock) or {}).get("cancel_token"), "no cancel marker should exist"
                info = w._pending_handoff.get("info") or {}
                assert not Path(info.get("cancel_path") or "").exists() and not Path(info.get("cancel_ack_path") or "").exists()
                assert sp.procs and sp.procs[0].poll() is None
                fake_rec = _record_ui(w, metrics, sp, warnings, token=token, extra={"state_text_only": True})
                # 真正撤回后才确认取消；parent 退出不安装。
                w.update_background._on_cancel_clicked()
                assert _wait_until(lambda: w._pending_handoff is None, 5.0), (w._update_handoff_state, w._last_handoff_check)
                T._pump(0.25)
                assert warnings == [] and w.isVisible() and w._update_handoff_state == "cancelled"
                assert metrics["close_calls"] == 0 and metrics["exit_requests"] == 0
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 4.0)
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists()
                rec = _record_ui(w, metrics, sp, warnings, token=token, extra={
                    "state_text_only_before": fake_rec, "final_record": (H._read_json(state) or {}).get("status"),
                    "qt_ticks": ticks["n"]})
                _save_case("state_only_cancelled_text", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)


def test_legacy_lock_cancel_token_without_ack_still_confirms_via_marker_and_exit():
    "ZH: 旧协议兼容：只写 lock cancel_token + state cancelled、启动器退出但不写 ack（模拟旧版启动器）：仍可凭本代取消标记 + 启动器退出 + 无安装器证据确认取消，不误报换主、不退出/不安装。 EN: Legacy compatibility: only lock cancel_token + cancelled state, launcher exits without write_ack (old launcher): confirmation still works from this generation cancel marker + dead launcher + no installer evidence; no false ownership change, no exit/install."
    with tempfile.TemporaryDirectory(prefix="r4_legacy_cancel_") as td:
        folder = Path(td)
        w, plan, cache = C._window(folder)
        metrics = X._instrument_exit(w)
        timer, ticks = X._tick_timer(20)
        with C._capture_warnings() as warnings, C._spawner(folder, mode="ready_wait", delay=4.5, max_wait=16, write_ack=False) as sp:
            try:
                assert w._begin_install_exit(plan) is False and w.isVisible()
                assert _wait_until(lambda: w._update_handoff_state == "confirming" and len(sp.spawns) == 1, 4.0)
                T._pump(0.25)
                paths = _paths_for(cache)
                lock, state = Path(paths["lock"]), Path(paths["state"])
                token = (w._pending_handoff.get("info") or {}).get("launch_token")
                lk = H._read_json(lock) or {}
                lk.update({"cancel_token": token, "confirmation": "cancelled", "cancel_requested": True})
                L._atomic_write_json(lock, lk)
                st = H._read_json(state) or {}
                st.update({"status": "cancelled", "code": "legacy_cancelled", "message": "legacy cancel"})
                L._atomic_write_json(state, st)
                assert _wait_until(lambda: sp.procs and sp.procs[0].poll() is not None, 4.0), sp.log_text()
                info = w._pending_handoff.get("info") or {} if isinstance(w._pending_handoff, dict) else {}
                assert not Path(info.get("cancel_ack_path") or "").exists(), "old launcher wrote no ack"
                assert _wait_until(lambda: w.isVisible() and w._pending_handoff is None, 6.0), (w._update_handoff_state, w._last_handoff_check)
                T._pump(0.3)
                assert warnings == [] and w._update_handoff_state == "cancelled"
                assert metrics["close_calls"] == 0 and metrics["exit_requests"] == 0, metrics
                conf = w._last_handoff_check or {}
                assert conf.get("decision") == "confirmed" and conf.get("ack_valid") is False and conf.get("launcher_alive") is False, conf
                assert conf.get("reason") == "cancel_marker_launcher_exited", conf
                assert _wait_until(lambda: (H._read_json(state) or {}).get("status") == "cancelled", 3.0)
                sp.parent_exit(timeout=2.0)
                assert not sp.marker_exists()
                rec = _record_ui(w, metrics, sp, warnings, token=token, extra={
                    "legacy_ack_absent": True, "confirmed_check": conf, "final_record": (H._read_json(state) or {}).get("status"),
                    "later_parent_exit_installed": False, "qt_ticks": ticks["n"]})
                _save_case("legacy_lock_cancel_no_ack", rec)
                return rec
            finally:
                timer.stop()
                T._close_win(w)

TESTS = [
    ("lock_held_cancel_nonblocking_waits_for_confirmation", test_lock_held_cancel_nonblocking_waits_for_confirmation),
    ("state_held_cancel_recovers_and_persists_terminal_state", test_state_held_cancel_recovers_and_persists_terminal_state),
    ("both_lock_and_state_held_signal_still_delivers_and_recovers", test_both_lock_and_state_held_signal_still_delivers_and_recovers),
    ("permission_denied_cancel_keeps_protection_then_retry_succeeds", test_permission_denied_cancel_keeps_protection_then_retry_succeeds),
    ("lock_unreadable_is_not_ownership_changed_and_ack_confirms", test_lock_unreadable_is_not_ownership_changed_and_ack_confirms),
    ("late_waiting_after_cancel_never_restores_task_or_closes", test_late_waiting_after_cancel_never_restores_task_or_closes),
    ("old_token_writeback_during_withdraw_does_not_fake_confirmation", test_old_token_writeback_during_withdraw_does_not_fake_confirmation),
    ("cancel_then_close_waits_for_confirmation_and_never_installs", test_cancel_then_close_waits_for_confirmation_and_never_installs),
    ("timeout_with_lock_and_state_held_fails_only_after_confirmation", test_timeout_with_lock_and_state_held_fails_only_after_confirmation),
    ("state_only_cancelled_text_does_not_confirm_without_marker_or_ack", test_state_only_cancelled_text_does_not_confirm_without_marker_or_ack),
    ("legacy_lock_cancel_token_without_ack_still_confirms_via_marker_and_exit", test_legacy_lock_cancel_token_without_ack_still_confirms_via_marker_and_exit),
    ("real_powershell_cancel_with_lock_held_never_starts_standin", test_real_powershell_cancel_with_lock_held_never_starts_standin),
    ("real_powershell_normal_exit_starts_standin_once_and_late_cancel_cannot_stop_it", test_real_powershell_normal_exit_starts_standin_once_and_late_cancel_cannot_stop_it),
    ("real_powershell_timeout_without_readiness_never_starts_standin", test_real_powershell_timeout_without_readiness_never_starts_standin),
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
                             "trace": traceback.format_exc()[-6000:]}
            print("FAIL", name, type(exc).__name__ + ": " + str(exc), flush=True)
            print(traceback.format_exc(), flush=True)
    failed = [k for k, v in results.items() if not v["passed"]]
    summary = {"passed": sum(1 for v in results.values() if v["passed"]), "total": len(results),
               "failed": failed, "results": results, "real_installer_starts": 0, "evidence_dir": str(EVIDENCE)}
    X._atomic_json(EVIDENCE / "cancel_results.json", summary)
    print(json.dumps({"passed": summary["passed"], "total": summary["total"], "failed": summary["failed"]}, ensure_ascii=False), flush=True)
    return 0 if not summary["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
