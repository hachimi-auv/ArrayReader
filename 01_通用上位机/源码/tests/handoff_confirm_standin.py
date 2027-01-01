"""Test-only stand-in for the fixed PowerShell handoff monitor (no installer is ever executed).

It models readiness/failure/cancel/ownership checks so the production MainWindow + default-spawn
confirmation branch can be tested without running a real installer. It writes only under the
temporary handoff root passed via the launcher config, plus spec-provided marker files.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path


def _atomic_write(path, obj):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp-%d-%d" % (os.getpid(), int(time.time() * 1000) % 100000))
    tmp.write_text(json.dumps(obj, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    last = None
    for _ in range(120):
        try:
            os.replace(tmp, p)
            return True
        except OSError as exc:
            last = exc
            if not (isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33)):
                raise
            time.sleep(0.025)
    try:
        tmp.unlink(missing_ok=True)
    except OSError:
        pass
    raise last if last is not None else OSError("replace failed")


def _read(path):
    try:
        obj = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def main():
    config = _read(sys.argv[1])
    spec = _read(sys.argv[2])
    src = str(spec.get("src") or "")
    if src and src not in sys.path:
        sys.path.insert(0, src)
    try:
        from arrayreader.update_launcher import _pid_alive  # noqa: E402
    except Exception:
        def _pid_alive(pid):
            try:
                os.kill(int(pid), 0)
                return True
            except Exception:
                return False
    state_path = str(config.get("state_path") or "")
    lock_path = str(config.get("lock_path") or "")
    log_path = str(spec.get("log") or config.get("log_path") or "")
    token = str(config.get("launch_token") or "")
    handoff_root = str(config.get("handoff_root") or "")
    cancel_path = str(config.get("cancel_path") or "")
    cancel_ack_path = str(config.get("cancel_ack_path") or "")
    if not cancel_path and handoff_root and token:
        cancel_path = str(Path(handoff_root) / ("ArrayReader_UpdateHandoff.cancel." + token + ".json"))
    if not cancel_ack_path and handoff_root and token:
        cancel_ack_path = str(Path(handoff_root) / ("ArrayReader_UpdateHandoff.cancel_ack." + token + ".json"))
    launcher_pid = os.getpid()
    original_pid = int(config.get("original_pid") or 0)
    marker = str(spec.get("installer_marker") or "")
    parent_marker = str(spec.get("parent_exit_marker") or "")
    mode = str(spec.get("mode") or "ready_wait")
    delay = float(spec.get("delay") or 0.0)
    max_wait = float(spec.get("max_wait") or 20.0)
    started = time.monotonic()

    def log(msg):
        if not log_path:
            return
        try:
            with open(log_path, "a", encoding="utf-8") as f:
                f.write("[standin %s] %s\n" % (time.strftime("%H:%M:%S"), msg))
        except Exception:
            pass

    def lock_now():
        # ZH: 读取 lock 时若遇到原子替换窗口（Windows 共享冲突）短暂重试，避免把一次读失败误当作“换主”而退出/不写 marker。 EN: Retry briefly when reading lock hits an atomic-replace window (Windows sharing conflict), so one failed read is not mistaken for ownership takeover and never makes the stand-in exit without its marker.
        if not lock_path:
            return {}
        for _ in range(8):
            doc = _read(lock_path)
            if doc:
                return doc
            try:
                if not Path(lock_path).exists():
                    return {}
            except Exception:
                pass
            time.sleep(0.02)
        return {}

    def owned():
        lk = lock_now()
        return bool(token and str(lk.get("launch_token") or "") == token
                    and lk.get("launcher_pid") in (None, launcher_pid))

    def cancel_signal_present():
        if not cancel_path:
            return False
        try:
            return Path(cancel_path).exists()
        except Exception:
            return True

    def cancelled():
        lk = lock_now()
        if token and str(lk.get("cancel_token") or "") == token:
            return True
        return bool(token and cancel_signal_present())

    def write_cancel_ack(reason):
        if str(spec.get("write_ack", "1")).strip().lower() in ("0", "false", "no"):
            return False
        if not cancel_ack_path:
            return False
        try:
            doc = {"schema": 1, "kind": "arrayreader.update.launcher.cancel_ack",
                   "identity": str(config.get("identity") or ""), "launch_token": token,
                   "launcher_pid": launcher_pid, "monitor_pid": launcher_pid,
                   "original_pid": original_pid, "status": "cancelled", "installer_started": False,
                   "reason": str(reason or "cancelled_by_owner"),
                   "ack_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                   "log_path": log_path}
            p = Path(cancel_ack_path)
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_name(p.name + ".tmp-%d" % os.getpid())
            tmp.write_text(json.dumps(doc, ensure_ascii=False, sort_keys=True), encoding="utf-8")
            last = None
            for _ in range(8):
                try:
                    os.replace(tmp, p)
                    return True
                except OSError as exc:
                    last = exc
                    if not (isinstance(exc, PermissionError) or getattr(exc, "winerror", None) in (5, 32, 33)):
                        break
                    time.sleep(0.02)
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            log("cancel ack write failed: " + type(last).__name__ + ": " + str(last))
            return False
        except Exception as exc:
            log("cancel ack write failed: " + type(exc).__name__ + ": " + str(exc))
            return False

    def cancel_exit(reason):
        ok = write_cancel_ack(reason)
        log("cancelled; installer not started; ack_written=%s" % ok)
        return 0

    def parent_exited():
        if parent_marker and Path(parent_marker).is_file():
            return True
        return bool(original_pid > 0 and not _pid_alive(original_pid))

    def state_doc(status, *, code="", message="", launcher_pid_override=None, original_pid_override=None,
                  identity_override=None, token_override=None, installer_pid=None):
        return {
            "schema": 2, "kind": "arrayreader.update.launcher.state",
            "identity": identity_override if identity_override is not None else str(config.get("identity") or ""),
            "installer_path": str(config.get("installer_path") or ""),
            "filename": str(config.get("filename") or ""),
            "version": str(config.get("version") or ""),
            "current_version": str(config.get("current_version") or ""),
            "channel": str(config.get("channel") or ""),
            "source": str(config.get("source") or ""),
            "asset_sha256": str(config.get("expected_sha256") or ""),
            "bytes": int(config.get("expected_bytes") or 0),
            "cache_dir": str(config.get("cache_dir") or ""),
            "original_pid": int(original_pid_override if original_pid_override is not None else original_pid),
            "launcher_pid": int(launcher_pid_override if launcher_pid_override is not None else launcher_pid),
            "monitor_pid": int(launcher_pid_override if launcher_pid_override is not None else launcher_pid),
            "installer_pid": installer_pid,
            "installer_tree": [],
            "job_tracking": False,
            "status": status, "code": code, "message": message,
            "log_path": str(config.get("log_path") or ""),
            "recovery_path": str(config.get("installer_path") or ""),
            "app_dir": str(config.get("app_dir") or ""),
            "target_app_dir": str(config.get("target_app_dir") or ""),
            "handoff_root": str(config.get("handoff_root") or ""),
            "launch_token": token_override if token_override is not None else token,
            "mutex_name": str(config.get("mutex_name") or ""),
            "updated_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }

    log("start mode=%s delay=%s token=%s launcher_pid=%s" % (mode, delay, token[:8], launcher_pid))
    if delay > 0:
        end = time.monotonic() + delay
        while time.monotonic() < end:
            if mode in ("never", "ready_wait", "monitor_only") and cancelled():
                return cancel_exit("cancelled_during_initial_delay")
            if mode in ("never", "ready_wait", "monitor_only") and not owned():
                log("ownership change during initial delay; exit")
                return 0
            time.sleep(0.02)
    if mode == "fail_exit":
        log("failing by exit code %s without readiness state" % spec.get("exit_code", 7))
        return int(spec.get("exit_code", 7))
    if mode == "fail_state":
        _atomic_write(state_path, state_doc("failed", code=str(spec.get("code") or "launcher_failed"),
                                          message=str(spec.get("message") or "standin launcher failure")))
        log("wrote failed state")
        hold = float(spec.get("hold") or 0.0)
        if hold > 0:
            # ZH: 模拟失败后启动器尚未退出（收尾中）的短暂窗口，用于验证旧失败尝试不会被误复用/双启动。 EN: Model a failed launcher that has not exited yet (cleanup window), to verify a stale failed attempt is not mis-reused/double-started.
            end = time.monotonic() + hold
            while time.monotonic() < end:
                if cancelled():
                    return cancel_exit("cancelled_after_failed_state")
                if parent_exited():
                    log("failed-state standin: parent exited while still alive; no install (correct)")
                    return 1
                time.sleep(0.03)
            log("failed-state standin cleanup hold elapsed; exiting")
        return 1
    if mode == "cancelled_state":
        _atomic_write(state_path, state_doc("cancelled", code="cancelled_by_owner", message="standin cancelled"))
        log("wrote cancelled state")
        return 0
    if mode in ("old_token", "bad_owner", "bad_identity"):
        if mode == "old_token":
            _atomic_write(state_path, state_doc("waiting", message="old-generation waiting",
                                              token_override=str(spec.get("bad_token") or ("0" * 32))))
            log("wrote waiting with old token")
        elif mode == "bad_owner":
            _atomic_write(state_path, state_doc("waiting", message="wrong launcher ownership",
                                              launcher_pid_override=int(spec.get("bad_launcher_pid") or (launcher_pid + 99999)),
                                              original_pid_override=spec.get("bad_original_pid")))
            log("wrote waiting with wrong launcher/original ownership")
        else:
            _atomic_write(state_path, state_doc("waiting", message="wrong identity",
                                              identity_override=str(spec.get("bad_identity") or ("f" * 64))))
            log("wrote waiting with wrong identity")
        hold = float(spec.get("hold") or 0.0)
        if hold > 0:
            end = time.monotonic() + hold
            while time.monotonic() < end:
                if cancelled():
                    return cancel_exit("cancelled_during_contradictory_hold")
                if not owned():
                    log("contradictory standin observed ownership change; exit")
                    return 0
                if parent_exited():
                    log("contradictory standin: parent exited; would install unexpectedly")
                    if marker:
                        _atomic_write(marker, {"installer": "unexpected-contradictory", "pid": os.getpid()})
                    return 0
                time.sleep(0.03)
            return 0
        return 0
    if mode == "never":
        end = time.monotonic() + max_wait
        while time.monotonic() < end:
            if cancelled():
                write_cancel_ack("cancelled_never_ready")
                linger = float(spec.get("cancel_linger") or 0.0)
                if linger > 0:
                    log("never-ready standin cancelled; lingering %.2fs to model cleanup" % linger)
                    ling_end = time.monotonic() + linger
                    while time.monotonic() < ling_end:
                        if parent_exited():
                            log("never-ready standin: parent exited during cancel linger; exit without install")
                            return 0
                        time.sleep(0.03)
                log("never-ready standin cancelled; installer not started")
                return 0
            if not owned():
                log("never-ready standin observed ownership change; exit without install")
                return 0
            if parent_exited():
                log("never-ready standin: parent exited but no readiness was ever reported; exit without install")
                return 0
            time.sleep(0.03)
        log("never-ready standin max_wait elapsed")
        return 0
    if mode == "late_ready_after_cancel":
        # Ignore cancellation and write a late waiting state, then prove ownership/cancel checks prevent install.
        _atomic_write(state_path, state_doc("waiting", message="late waiting written after cancel"))
        log("wrote late waiting after cancel")
        end = time.monotonic() + max_wait
        while time.monotonic() < end:
            if parent_exited():
                lk = lock_now()
                if cancelled() or str(lk.get("launch_token") or "") != token:
                    if cancelled():
                        write_cancel_ack("cancelled_late_waiting")
                    log("late waiting refused: cancel marker or ownership changed; no installer")
                    return 0
                if marker:
                    _atomic_write(marker, {"installer": "unexpected-late", "pid": os.getpid()})
                log("late waiting would install (unexpected)")
                return 0
            if not owned() and not cancelled():
                log("late waiting observed ownership replacement; exit")
                return 0
            time.sleep(0.03)
        return 0
    # ready_wait (default): report waiting, then wait for original exit unless cancelled/ownership changed.
    if cancelled():
        return cancel_exit("cancelled_before_readiness")
    if not owned():
        log("not owner at readiness write; exit without state")
        return 1
    ready_doc = state_doc("waiting", message="standin waiting for original process")
    if mode == "monitor_only":
        ready_doc.pop("launcher_pid", None)
        ready_doc["monitor_pid"] = launcher_pid
    _atomic_write(state_path, ready_doc)
    log("wrote waiting readiness" + (" (monitor_pid only)" if mode == "monitor_only" else ""))
    end = time.monotonic() + max_wait
    while time.monotonic() < end:
        if cancelled():
            write_cancel_ack("cancelled_after_readiness")
            linger = float(spec.get("cancel_linger") or 0.0)
            if linger > 0:
                log("cancelled after readiness; lingering %.2fs to model cleanup" % linger)
                ling_end = time.monotonic() + linger
                while time.monotonic() < ling_end:
                    if parent_exited():
                        log("parent exited during cancel linger; refuse install")
                        return 0
                    time.sleep(0.03)
            log("cancelled after readiness; exit without install")
            return 0
        if not owned():
            log("ownership changed after readiness; exit without install")
            return 0
        if parent_exited():
            if cancelled() or not owned():
                if cancelled():
                    write_cancel_ack("cancelled_before_install_after_parent_exit")
                log("parent exited after cancel/ownership change; refuse install")
                return 0
            if marker:
                _atomic_write(marker, {"installer": "standin-noop", "pid": os.getpid(), "token": token})
                log("parent exited while ready and owned; wrote installer marker (no real installer)")
            return 0
        time.sleep(0.03)
    log("ready standin max_wait elapsed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())