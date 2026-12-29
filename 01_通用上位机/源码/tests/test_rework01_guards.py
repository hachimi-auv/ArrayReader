"""ZH: 复修01 双退出路径正式回归：固件忙/实际任务、确认绑定会话、多板/录制漂移、保存失败、等待回执、超时与迟到确认、提交前复核。
EN: Rework 01 formal regression for both exit paths: firmware busy/real tasks, session-bound confirmation, multi-board/recording drift, save failure, waiting ack, timeout/late confirmation and pre-commit rechecks."""
from __future__ import annotations
import json, os, sys, tempfile, time, traceback
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修01" / "guards" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication
from arrayreader import update_handoff as UH, recorder as recmod, simulator as sim
from arrayreader.engine import Engine
from arrayreader.ui import mainwindow as UI
import test_feedback01_update_ui as T

RES = {}

def case(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-4000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
    return RES[name]["passed"]

def _add_board(e, w, uid, roles=(1, 2)):
    before = set(e.boards)
    e.add_simulator(sim.make_l1(uid=bytes([uid]) * 12, roles=roles))
    assert T._wait(lambda: any(k not in before and b.info is not None for k, b in e.boards.items()), 5.0), "board info timeout"
    b = [b for k, b in e.boards.items() if k not in before][0]
    w._select_board(b.key); w._set_page(UI.PAGE_HEAT)
    return b

def _new_case(td, name, *, active=False, record=False, idle_board=False):
    folder = Path(td) / name; folder.mkdir(parents=True)
    qs, svc, plan, _path, _cache = T._make_plan(folder)
    e = Engine(); w = T._win(folder, qs, svc, engine=e)
    errors = []; launches = []
    w._show_install_error = lambda msg: errors.append(str(msg))
    w._launch_update_handoff = lambda p: (launches.append(p) or {"ok": True, "started": True})
    app_dir = folder / "appdata"; target = folder / "install"; target.mkdir(parents=True, exist_ok=True)
    w._update_close_app_dir = str(app_dir); w._update_close_target_dir = str(target)
    c = {"folder": folder, "qs": qs, "svc": svc, "plan": plan, "e": e, "w": w, "errors": errors,
         "launches": launches, "app_dir": app_dir, "target": target, "b": None}
    if active or idle_board:
        c["b"] = _add_board(e, w, 0x90 + len(folder.name) % 20)
    if active:
        b = c["b"]
        assert e.start_capture(b.key, 2, False, 10000)[0] and T._wait(lambda: b.state == "capturing", 4.0), "capture start failed"
        if record:
            assert e.start_recording(b.key, folder / "record")[0]; T._pump(0.3)
            assert b.recorder is not None and b.recorder.n > 0
    return c

def _close(c):
    e = c["e"]; w = c["w"]
    try:
        for b in list(e.boards.values()):
            if b.state in ("capturing", "waiting_first", "starting"):
                e.stop_capture(b.key)
        T._pump(0.25)
    except Exception:
        pass
    T._close_win(w)

def _write_req(c, nonce):
    return UH.write_close_request(app_dir=str(c["app_dir"]), target_app_dir=str(c["target"]),
                                  pid=os.getpid(), pids=[os.getpid()], nonce=nonce)

def _read_ack(c, pid=None):
    path = UH.close_ack_path(str(c["app_dir"]), pid) if pid is not None else UH.close_ack_path(str(c["app_dir"]))
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return None

def _wait_ack(c, pred, timeout=3.0):
    ok = T._wait(lambda: (lambda a: a is not None and pred(a))(_read_ack(c)), timeout)
    assert ok, ("ack timeout", _read_ack(c), c["errors"])
    return _read_ack(c)

def _write_bad_settings(c):
    block = c["folder"] / "regular-file"; block.write_bytes(b"test")
    qs = QSettings(str(block / "config.ini"), QSettings.IniFormat)
    qs.setValue("probe", 1); qs.sync()
    c["w"].settings = qs
    return block

def _restart_session(c, *, record=False, recdir=None):
    e = c["e"]; b = c["b"]
    assert e.start_capture(b.key, 2, False, 10000)[0] or b.state in ("capturing", "waiting_first", "starting")
    e.stop_capture(b.key)
    assert T._wait(lambda: b.state in ("idle", "disconnected", "lost") and b.recorder is None, 4.0), b.state
    before_sid = getattr(getattr(b, "session", None), "sid", None)
    assert e.start_capture(b.key, 2, False, 10000)[0] and T._wait(lambda: b.state == "capturing", 4.0)
    assert b.session is not None and b.session.sid != before_sid
    if record:
        rd = recdir or (c["folder"] / ("replacement-record-%d" % int(time.time() * 1000)))
        assert e.start_recording(b.key, rd)[0]; T._pump(0.3)
    calls = []
    current = e.stop_capture
    def guarded_stop(key):
        calls.append(key)
        return current(key)
    e.stop_capture = guarded_stop
    return b.session.sid, calls

def _dialog_class(action=None, *, final_choice="install", delay=0.0, ignore_reject=False):
    """ZH: 返回可注入动作的确认框替身类；测试超时后可模拟迟到点击。 EN: Return a confirmation-double class with an injectable action; can simulate a late click after timeout."""
    class Dialog:
        def __init__(self, parent, **kw):
            self.choice = "later"; self.rejected = False; self.kw = kw
        def exec(self):
            if action is not None:
                action()
            if delay:
                end = time.monotonic() + delay
                while time.monotonic() < end:
                    QApplication.processEvents(); time.sleep(0.005)
            self.choice = final_choice
            return 1
        def reject(self):
            self.rejected = True
            if not ignore_reject:
                self.choice = "later"
        def deleteLater(self):
            pass
    return Dialog

def _install_dialog(c, dialog):
    w = c["w"]; orig = UI.UpdateReadyDialog; UI.UpdateReadyDialog = dialog
    try:
        return w._confirm_install_ready(None, c["plan"])
    finally:
        UI.UpdateReadyDialog = orig

def test_firmware_stages_and_actual_tasks_block_both_entries():
    with tempfile.TemporaryDirectory(prefix="rw01_fw_") as td:
        c = _new_case(td, "fw"); w = c["w"]
        try:
            stages = ["downloading", "preparing", "verifying", "writing", "installing"]
            seen = {}
            for i, state in enumerate(stages):
                w.fw.download_state = {"9.9.9": {"state": state}}
                n = len(c["errors"]); launches0 = len(c["launches"])
                assert w._begin_install_exit(c["plan"]) is False, state
                assert len(c["launches"]) == launches0 and w.isVisible() and not w._install_exit_in_progress
                assert any("固件" in m for m in c["errors"][n:]), c["errors"][n:]
                nonce = "fw-stage-%d" % i
                n = len(c["errors"])
                _write_req(c, nonce); w._poll_update_close_request(); T._pump(0.35)
                ack = _wait_ack(c, lambda a: a.get("nonce") == nonce)
                assert ack["status"] == "declined" and ack["reason"] == "firmware_busy", ack
                per = _read_ack(c, os.getpid())
                assert per and per["status"] == "declined" and per["reason"] == "firmware_busy", per
                assert w.isVisible() and not w._install_exit_in_progress and len(c["launches"]) == launches0
                assert len(c["errors"]) > n and "固件" in c["errors"][-1], c["errors"]
                seen[state] = ack["reason"]
            # Task object / stage attribute, not only download_state. | ZH: 除 download_state 外也检查实际任务与阶段属性。
            class BusyTask:
                def is_alive(self): return True
            w.fw.download_state = {}
            w.fw.active_task = BusyTask()
            assert w._begin_install_exit(c["plan"]) is False and w.isVisible(), "active_task must block internal exit"
            _write_req(c, "fw-task-1"); w._poll_update_close_request(); T._pump(0.35)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "fw-task-1")
            assert ack["status"] == "declined" and ack["reason"] == "firmware_busy", ack
            del w.fw.active_task
            w.fw.install_state = "writing"
            assert w._begin_install_exit(c["plan"]) is False and w.isVisible(), "install_state=writing must block"
            _write_req(c, "fw-state-1"); w._poll_update_close_request(); T._pump(0.35)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "fw-state-1")
            assert ack["status"] == "declined" and ack["reason"] == "firmware_busy", ack
            w.fw.install_state = ""
            # Finished/failed/cached firmware states are not busy. | ZH: 已完成/失败/缓存状态不算忙。
            w.fw.download_state = {"1": {"state": "cached"}, "2": {"state": "failed"}, "3": {"state": "verified"}}
            busy, detail = w._firmware_busy()
            assert busy is False, detail
            return {"stages_blocked_both": seen, "active_task_blocked": True, "install_state_blocked": True, "terminal_states_not_busy": True}
        finally:
            _close(c)

def test_settings_save_failure_blocks_both_entries_and_success_saves_once():
    with tempfile.TemporaryDirectory(prefix="rw01_save_") as td:
        out = {}
        # External save failure. | ZH: 外部关闭保存失败。
        c = _new_case(td, "ext_bad"); w = c["w"]
        try:
            block = _write_bad_settings(c)
            assert str(w.settings.status()) == "Status.AccessError", w.settings.status()
            _write_req(c, "save-ext-bad"); w._poll_update_close_request(); T._pump(0.4)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "save-ext-bad")
            assert ack["status"] == "declined" and ack["reason"] == "save_failed", ack
            per = _read_ack(c, os.getpid())
            assert per and per["status"] == "declined" and per["reason"] == "save_failed", per
            assert w.isVisible() and not w._install_exit_in_progress and not c["launches"]
            assert c["errors"] and "保存" in c["errors"][-1] and "AccessError" in c["errors"][-1], c["errors"]
            assert not (block / "config.ini").exists()
            out["external_bad"] = {"ack": ack["status"] + "/" + ack["reason"], "visible": w.isVisible()}
        finally:
            _close(c)
        # Internal save failure. | ZH: 内部安装保存失败。
        c = _new_case(td, "int_bad"); w = c["w"]
        try:
            block = _write_bad_settings(c)
            count = {"n": 0}; orig = w._persist_exit_state
            def wrapped():
                count["n"] += 1; return orig()
            w._persist_exit_state = wrapped
            assert w._begin_install_exit(c["plan"]) is False
            assert count["n"] == 1 and not c["launches"] and w.isVisible() and not w._install_exit_in_progress
            assert c["errors"] and "保存" in c["errors"][-1] and "AccessError" in c["errors"][-1], c["errors"]
            assert not (block / "config.ini").exists() and not w._install_exit_active
            out["internal_bad"] = {"saves": count["n"], "launches": len(c["launches"]), "visible": w.isVisible()}
        finally:
            _close(c)
        # Normal internal exit calls persistence exactly once. | ZH: 正常内部收尾只持久化一次。
        c = _new_case(td, "int_ok"); w = c["w"]
        try:
            count = {"n": 0}; ws_count = {"n": 0}
            orig = w._persist_exit_state
            def wrapped():
                count["n"] += 1; return orig()
            w._persist_exit_state = wrapped
            orig_ws = w._save_workspace_state
            def ws_wrap():
                ws_count["n"] += 1; return orig_ws()
            w._save_workspace_state = ws_wrap
            assert w._begin_install_exit(c["plan"]) is True, c["errors"]
            assert T._wait(lambda: not w.isVisible(), 4.0), "internal normal exit did not close"
            T._pump(0.25)
            assert count["n"] == 1 and ws_count["n"] == 0 and len(c["launches"]) == 1 and not c["errors"], (count, ws_count, c["launches"], c["errors"])
            out["internal_ok"] = {"persist_calls": count["n"], "legacy_save_calls": ws_count["n"], "launches": len(c["launches"])}
        finally:
            _close(c)
        # Normal external idle exit calls persistence exactly once and writes exiting. | ZH: 正常外部空闲收尾只持久化一次并写 exiting。
        c = _new_case(td, "ext_ok"); w = c["w"]
        try:
            count = {"n": 0}; ws_count = {"n": 0}
            orig = w._persist_exit_state
            def wrapped():
                count["n"] += 1; return orig()
            w._persist_exit_state = wrapped
            orig_ws = w._save_workspace_state
            def ws_wrap():
                ws_count["n"] += 1; return orig_ws()
            w._save_workspace_state = ws_wrap
            _write_req(c, "save-ext-ok"); w._poll_update_close_request()
            assert T._wait(lambda: not w.isVisible(), 4.0), "external normal exit did not close"
            T._pump(0.25)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "save-ext-ok")
            assert ack["status"] == "exiting" and ack["reason"] == "", ack
            assert count["n"] == 1 and ws_count["n"] == 0 and not c["errors"], (count, ws_count, c["errors"])
            out["external_ok"] = {"persist_calls": count["n"], "legacy_save_calls": ws_count["n"], "ack": ack["status"]}
        finally:
            _close(c)
        return out

def test_confirmation_bound_to_session_and_roster_both_entries():
    with tempfile.TemporaryDirectory(prefix="rw01_session_") as td:
        out = {}
        # External: session changes inside the confirmation dialog. | ZH: 外部：确认框内会话切换。
        c = _new_case(td, "ext_swap", active=True); w = c["w"]; b = c["b"]
        orig_dialog = UI.UpdateReadyDialog
        try:
            offered = b.session.sid; state = {}
            def swap():
                state["new_sid"], state["stop_calls"] = _restart_session(c)
                state["new_capture"] = b.state == "capturing" and b.recorder is None
            UI.UpdateReadyDialog = _dialog_class(swap, final_choice="install")
            _write_req(c, "session-ext-swap"); w._poll_update_close_request(); T._pump(0.8)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "session-ext-swap")
            assert ack["status"] == "declined" and ack["reason"] == "target_changed", ack
            assert state["new_capture"] and state["new_sid"] != offered and b.state == "capturing", (state, b.state)
            assert state["stop_calls"] == [] and w.isVisible() and not w._install_exit_in_progress, state
            assert c["errors"], "target change reason must be visible"
            out["external_dialog_swap"] = {"offered": offered, "actual": b.session.sid, "ack": ack["status"] + "/" + ack["reason"]}
        finally:
            UI.UpdateReadyDialog = orig_dialog
            _close(c)
        # Internal: session changes inside the confirmation dialog. | ZH: 内部：确认框内会话切换。
        c = _new_case(td, "int_swap", active=True); w = c["w"]; b = c["b"]
        try:
            offered = b.session.sid; state = {}
            def swap():
                state["new_sid"], state["stop_calls"] = _restart_session(c)
            choice = _install_dialog(c, _dialog_class(swap, final_choice="install"))
            assert choice == "later" and w._pending_update_exit is None, (choice, w._pending_update_exit)
            assert state["new_sid"] != offered and state["stop_calls"] == [] and b.state == "capturing", state
            assert w.isVisible() and not c["launches"] and c["errors"], (w.isVisible(), c["launches"], c["errors"])
            out["internal_dialog_swap"] = {"offered": offered, "actual": b.session.sid, "choice": choice}
        finally:
            _close(c)
        # Internal: change after confirmation but before _begin_install_exit must still refuse. | ZH: 确认后、开始退出前变化仍须拒绝。
        c = _new_case(td, "int_pending", active=True); w = c["w"]; b = c["b"]
        try:
            offered = b.session.sid
            choice = _install_dialog(c, _dialog_class(None, final_choice="install"))
            assert choice == "install" and w._pending_update_exit is not None, choice
            new_sid, stop_calls = _restart_session(c)
            assert w._begin_install_exit(c["plan"]) is False
            assert new_sid != offered and stop_calls == [] and b.state == "capturing" and w.isVisible()
            assert w._pending_update_exit is None and not c["launches"] and c["errors"]
            out["internal_pending_drift"] = {"offered": offered, "actual": b.session.sid, "begin_allowed": False}
        finally:
            _close(c)
        # External multi-board roster change during confirmation: new board must never be stopped. | ZH: 外部多板名单变化，新板不得被停止。
        c = _new_case(td, "ext_board", active=True); w = c["w"]; b = c["b"]
        orig_dialog = UI.UpdateReadyDialog
        try:
            state = {}
            def add_board():
                state["b2"] = _add_board(c["e"], w, 0x77)
            before = set(c["e"].boards)
            calls = []; orig = c["e"].stop_capture
            def count_stop(key):
                calls.append(key); return orig(key)
            c["e"].stop_capture = count_stop
            UI.UpdateReadyDialog = _dialog_class(add_board, final_choice="install")
            _write_req(c, "session-ext-board"); w._poll_update_close_request(); T._pump(0.8)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "session-ext-board")
            assert ack["status"] == "declined" and ack["reason"] == "target_changed", ack
            assert calls == [] and b.state == "capturing" and state["b2"].state == "idle", (calls, b.state, state["b2"].state)
            assert w.isVisible() and c["errors"]
            out["external_board_added"] = {"boards": len(c["e"].boards), "stop_calls": calls, "ack": ack["status"] + "/" + ack["reason"]}
        finally:
            UI.UpdateReadyDialog = orig_dialog
            _close(c)
        # Internal multi-board roster change inside confirmation. | ZH: 内部多板名单变化。
        c = _new_case(td, "int_board", active=True); w = c["w"]; b = c["b"]
        try:
            state = {}
            def add_board():
                state["b2"] = _add_board(c["e"], w, 0x78)
            choice = _install_dialog(c, _dialog_class(add_board, final_choice="install"))
            assert choice == "later" and w._pending_update_exit is None and w.isVisible()
            assert b.state == "capturing" and state["b2"].state == "idle" and not c["launches"] and c["errors"]
            out["internal_board_added"] = {"boards": len(c["e"].boards), "choice": choice}
        finally:
            _close(c)
        return out

def test_drift_during_stop_and_save_aborts_both_entries():
    with tempfile.TemporaryDirectory(prefix="rw01_drift_") as td:
        out = {}
        # External stop-phase drift: old session stops, a new session+recording starts during STOP; never stop it. | ZH: 外部停止阶段漂移。
        c = _new_case(td, "ext_stop", active=True); w = c["w"]; b = c["b"]
        orig_dialog = UI.UpdateReadyDialog
        try:
            state = {}; orig = c["e"].stop_capture
            UI.UpdateReadyDialog = _dialog_class(None, final_choice="install")
            def drifting_stop(key):
                res = orig(key)
                if key == b.key and not state.get("done"):
                    state["done"] = True
                    assert T._wait(lambda: b.state in ("idle", "disconnected", "lost"), 4.0)
                    assert c["e"].start_capture(b.key, 2, False, 10000)[0] and T._wait(lambda: b.state == "capturing", 4.0)
                    assert c["e"].start_recording(b.key, c["folder"] / "replacement-stop")[0]; T._pump(0.3)
                    state["new_sid"] = b.session.sid; state["rec"] = b.recorder
                return res
            c["e"].stop_capture = drifting_stop
            _write_req(c, "drift-ext-stop"); w._poll_update_close_request(); T._pump(1.0)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "drift-ext-stop")
            assert ack["status"] == "declined" and ack["reason"] == "target_changed", ack
            assert state.get("done") and b.state == "capturing" and b.recorder is state["rec"], (state, b.state, b.recorder)
            assert b.session.sid == state["new_sid"] and w.isVisible() and not w._install_exit_in_progress
            assert c["errors"] and not (ack.get("status") == "exiting"), ack
            out["external_stop_drift"] = {"new_sid": state["new_sid"], "ack": ack["status"] + "/" + ack["reason"], "new_capture_preserved": True}
        finally:
            UI.UpdateReadyDialog = orig_dialog
            _close(c)
        # Internal stop-phase drift. | ZH: 内部停止阶段漂移。
        c = _new_case(td, "int_stop", active=True); w = c["w"]; b = c["b"]
        try:
            state = {}; orig = c["e"].stop_capture
            def drifting_stop(key):
                res = orig(key)
                if key == b.key and not state.get("done"):
                    state["done"] = True
                    assert T._wait(lambda: b.state in ("idle", "disconnected", "lost"), 4.0)
                    assert c["e"].start_capture(b.key, 2, False, 10000)[0] and T._wait(lambda: b.state == "capturing", 4.0)
                    assert c["e"].start_recording(b.key, c["folder"] / "replacement-stop-int")[0]; T._pump(0.3)
                    state["new_sid"] = b.session.sid; state["rec"] = b.recorder
                return res
            c["e"].stop_capture = drifting_stop
            assert w._begin_install_exit(c["plan"]) is False
            assert state.get("done") and b.state == "capturing" and b.recorder is state["rec"] and b.session.sid == state["new_sid"]
            assert w.isVisible() and not w._install_exit_in_progress and not c["launches"] and c["errors"]
            out["internal_stop_drift"] = {"new_sid": state["new_sid"], "launches": len(c["launches"]), "new_capture_preserved": True}
        finally:
            _close(c)
        # Stop request failure aborts instead of pretending success. | ZH: 停止请求失败应中止而非假装成功。
        c = _new_case(td, "int_stop_fail", active=True); w = c["w"]; b = c["b"]
        try:
            orig = c["e"].stop_capture
            def failing_stop(key):
                if key == b.key:
                    return False, "simulated stop transport failure"
                return orig(key)
            c["e"].stop_capture = failing_stop
            assert w._begin_install_exit(c["plan"]) is False and not c["launches"] and w.isVisible()
            assert c["errors"] and "停止" in c["errors"][-1], c["errors"]
            out["internal_stop_failure"] = {"error": c["errors"][-1][:120]}
        finally:
            _close(c)
        # External save-phase drift: idle request, new capture starts while saving. | ZH: 外部保存阶段漂移。
        c = _new_case(td, "ext_save", idle_board=True); w = c["w"]; b = c["b"]
        try:
            state = {}; orig = w._persist_exit_state
            def drifting_save():
                res = orig()
                if not state.get("done"):
                    state["done"] = True
                    assert c["e"].start_capture(b.key, 2, False, 10000)[0] and T._wait(lambda: b.state == "capturing", 4.0)
                    state["new_sid"] = b.session.sid
                return res
            w._persist_exit_state = drifting_save
            _write_req(c, "drift-ext-save"); w._poll_update_close_request(); T._pump(0.8)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "drift-ext-save")
            assert ack["status"] == "declined" and ack["reason"] == "target_changed", ack
            assert state.get("done") and b.state == "capturing" and b.session.sid == state["new_sid"] and w.isVisible()
            assert c["errors"] and not w._install_exit_active
            out["external_save_drift"] = {"new_sid": state["new_sid"], "ack": ack["status"] + "/" + ack["reason"], "new_capture_preserved": True}
        finally:
            _close(c)
        # Internal save-phase drift. | ZH: 内部保存阶段漂移。
        c = _new_case(td, "int_save", idle_board=True); w = c["w"]; b = c["b"]
        try:
            state = {}; orig = w._persist_exit_state
            def drifting_save():
                res = orig()
                if not state.get("done"):
                    state["done"] = True
                    assert c["e"].start_capture(b.key, 2, False, 10000)[0] and T._wait(lambda: b.state == "capturing", 4.0)
                    state["new_sid"] = b.session.sid
                return res
            w._persist_exit_state = drifting_save
            assert w._begin_install_exit(c["plan"]) is False
            assert state.get("done") and b.state == "capturing" and b.session.sid == state["new_sid"]
            assert not c["launches"] and w.isVisible() and not w._install_exit_in_progress and c["errors"]
            out["internal_save_drift"] = {"new_sid": state["new_sid"], "launches": 0, "new_capture_preserved": True}
        finally:
            _close(c)
        return out

def test_waiting_ack_timeout_and_late_confirmation():
    with tempfile.TemporaryDirectory(prefix="rw01_wait_") as td:
        out = {}
        c = _new_case(td, "ext_timeout", active=True, record=True); w = c["w"]; b = c["b"]
        orig_dialog = UI.UpdateReadyDialog
        try:
            assert abs(w._update_close_confirm_timeout - 35.0) < 1e-6 and abs(w._update_close_total_timeout - 43.0) < 1e-6
            assert abs(w._update_close_request_max_age - 8.0) < 1e-6
            w._update_close_confirm_timeout = 0.25; w._update_close_total_timeout = 5.0
            seen = {}; state = {}
            calls = []; orig_stop = c["e"].stop_capture
            def count_stop(key):
                calls.append(key); return orig_stop(key)
            c["e"].stop_capture = count_stop
            dlg_holder = {}
            class LateDialog:
                def __init__(self, parent, **kw):
                    self.choice = "later"; self.rejected = False; dlg_holder["dlg"] = self
                def exec(self):
                    T._pump(0.12)
                    seen["ack_during"] = _read_ack(c)
                    seen["per_pid_during"] = _read_ack(c, os.getpid())
                    end = time.monotonic() + 0.4
                    while time.monotonic() < end:
                        QApplication.processEvents(); time.sleep(0.005)
                    # Simulate a late click after the dialog was auto-rejected. | ZH: 模拟自动撤销后的迟到点击。
                    self.choice = "install"
                    return 1
                def reject(self):
                    self.rejected = True
                def deleteLater(self):
                    pass
            UI.UpdateReadyDialog = LateDialog
            _write_req(c, "wait-ext-late"); w._poll_update_close_request(); T._pump(0.85)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "wait-ext-late")
            assert seen["ack_during"] and seen["ack_during"]["status"] == "waiting" and seen["ack_during"]["nonce"] == "wait-ext-late", seen
            assert seen["per_pid_during"] and seen["per_pid_during"]["status"] == "waiting", seen
            assert dlg_holder["dlg"].rejected is True, "auto timeout must reject the dialog"
            assert ack["status"] == "declined" and ack["reason"] == "timeout", ack
            assert calls == [] and b.state == "capturing" and b.recorder is not None, (calls, b.state, b.recorder)
            assert w.isVisible() and not w._install_exit_in_progress and c["errors"], (w.isVisible(), c["errors"])
            assert "超时" in c["errors"][-1], c["errors"]
            out["late_confirmation"] = {"waiting_during": seen["ack_during"]["status"], "rejected": True, "ack": ack["status"] + "/" + ack["reason"], "stop_calls": calls}
        finally:
            UI.UpdateReadyDialog = orig_dialog
            _close(c)
        # Real UpdateReadyDialog auto-reject path. | ZH: 真实确认框自动撤销路径。
        c = _new_case(td, "ext_real_timeout", active=True); w = c["w"]; b = c["b"]
        try:
            w._update_close_confirm_timeout = 0.25; w._update_close_total_timeout = 5.0
            _write_req(c, "wait-ext-real"); w._poll_update_close_request(); T._pump(0.7)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "wait-ext-real")
            assert ack["status"] == "declined" and ack["reason"] == "timeout", ack
            assert b.state == "capturing" and w.isVisible() and c["errors"]
            out["real_dialog_timeout"] = {"ack": ack["status"] + "/" + ack["reason"], "capture_preserved": True}
        finally:
            _close(c)
        # Slow (still before timeout) confirmation: waiting ack is written first, later accept exits. | ZH: 慢速但在超时前确认：先写 waiting，后接受并退出。
        # Blocking dialog that never processes events past its timeout: the deadline check after exec must still reject it. | ZH: 阻塞事件循环超过确认时限的替身：exec 返回后仍须按时限拒绝。
        c = _new_case(td, "ext_block_timeout", active=True); w = c["w"]; b = c["b"]
        try:
            w._update_close_confirm_timeout = 0.25; w._update_close_total_timeout = 5.0
            class BlockingDialog:
                def __init__(self, parent, **kw):
                    self.choice = "later"; self.rejected = False
                def exec(self):
                    time.sleep(0.75)
                    self.choice = "install"
                    return 1
                def reject(self):
                    self.rejected = True
                def deleteLater(self):
                    pass
            UI.UpdateReadyDialog = BlockingDialog
            _write_req(c, "wait-ext-block"); w._poll_update_close_request(); T._pump(1.1)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "wait-ext-block")
            assert ack["status"] == "declined" and ack["reason"] == "timeout", ack
            assert b.state == "capturing" and w.isVisible() and c["errors"]
            assert "超时" in c["errors"][-1], c["errors"]
            out["blocking_dialog_timeout"] = {"ack": ack["status"] + "/" + ack["reason"], "capture_preserved": True}
        finally:
            UI.UpdateReadyDialog = orig_dialog; _close(c)
        c = _new_case(td, "ext_slow_ok", active=True, record=True); w = c["w"]; b = c["b"]
        orig_dialog = UI.UpdateReadyDialog
        try:
            seen = {}
            def slow_action():
                T._pump(0.25)
                seen["ack_during"] = _read_ack(c)
            UI.UpdateReadyDialog = _dialog_class(slow_action, final_choice="install", delay=0.55)
            _write_req(c, "wait-ext-slow"); w._poll_update_close_request(); T._pump(1.3)
            assert T._wait(lambda: not w.isVisible(), 4.0), "slow confirmation did not close"
            T._pump(0.25)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "wait-ext-slow")
            assert seen["ack_during"] and seen["ack_during"]["status"] == "waiting", seen
            assert ack["status"] == "exiting" and not c["errors"], (ack, c["errors"])
            assert b.recorder is None and b.state in ("idle", "disconnected", "lost")
            out["slow_accept"] = {"waiting_during": seen["ack_during"]["status"], "final": ack["status"], "seconds": ">0.8"}
        finally:
            UI.UpdateReadyDialog = orig_dialog
            _close(c)
        return out

def test_firmware_is_rechecked_after_confirmation_and_before_commit():
    with tempfile.TemporaryDirectory(prefix="rw01_fwrecheck_") as td:
        out = {}
        # External: firmware becomes busy during confirmation -> decline before any STOP. | ZH: 外部确认期间固件变忙，应在 STOP 前拒绝。
        c = _new_case(td, "ext_during", active=True); w = c["w"]; b = c["b"]
        orig_dialog = UI.UpdateReadyDialog
        try:
            state = {}
            def mark_busy():
                w.fw.download_state = {"9.9.9": {"state": "preparing"}}
            calls = []; orig = c["e"].stop_capture
            def count_stop(key):
                calls.append(key); return orig(key)
            c["e"].stop_capture = count_stop
            UI.UpdateReadyDialog = _dialog_class(mark_busy, final_choice="install")
            _write_req(c, "fw-ext-after-confirm"); w._poll_update_close_request(); T._pump(0.8)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "fw-ext-after-confirm")
            assert ack["status"] == "declined" and ack["reason"] == "firmware_busy", ack
            assert calls == [] and b.state == "capturing" and w.isVisible() and c["errors"]
            out["external_after_confirm"] = {"ack": ack["status"] + "/" + ack["reason"], "stop_calls": calls}
        finally:
            UI.UpdateReadyDialog = orig_dialog
            _close(c)
        # Internal: firmware becomes busy inside confirmation -> returns later before STOP. | ZH: 内部确认期间固件变忙，STOP 前返回稍后。
        c = _new_case(td, "int_during", active=True); w = c["w"]; b = c["b"]
        try:
            def mark_busy():
                w.fw.download_state = {"9.9.9": {"state": "verifying"}}
            calls = []; orig = c["e"].stop_capture
            def count_stop(key):
                calls.append(key); return orig(key)
            c["e"].stop_capture = count_stop
            choice = _install_dialog(c, _dialog_class(mark_busy, final_choice="install"))
            assert choice == "later" and w._pending_update_exit is None and calls == [] and b.state == "capturing" and w.isVisible() and c["errors"]
            out["internal_after_confirm"] = {"choice": choice, "stop_calls": calls}
        finally:
            _close(c)
        # External: firmware becomes busy during save -> decline before exiting. | ZH: 外部保存期间固件变忙，提交前拒绝退出。
        c = _new_case(td, "ext_commit", idle_board=True); w = c["w"]
        try:
            orig = w._persist_exit_state
            def busy_save():
                res = orig(); w.fw.download_state = {"9.9.9": {"state": "installing"}}; return res
            w._persist_exit_state = busy_save
            _write_req(c, "fw-ext-before-commit"); w._poll_update_close_request(); T._pump(0.8)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "fw-ext-before-commit")
            assert ack["status"] == "declined" and ack["reason"] == "firmware_busy", ack
            assert w.isVisible() and not w._install_exit_active and c["errors"]
            out["external_before_commit"] = {"ack": ack["status"] + "/" + ack["reason"]}
        finally:
            _close(c)
        # Internal: firmware becomes busy during save -> abort, no launch, window stays. | ZH: 内部保存期间固件变忙，中止且不启动安装器。
        c = _new_case(td, "int_commit", idle_board=True); w = c["w"]
        try:
            orig = w._persist_exit_state; count = {"n": 0}
            def busy_save():
                count["n"] += 1; res = orig(); w.fw.download_state = {"9.9.9": {"state": "installing"}}; return res
            w._persist_exit_state = busy_save
            assert w._begin_install_exit(c["plan"]) is False
            assert count["n"] == 1 and not c["launches"] and w.isVisible() and not w._install_exit_active
            assert c["errors"] and "固件" in c["errors"][-1] and not w._install_exit_in_progress
            out["internal_before_commit"] = {"saves": count["n"], "launches": len(c["launches"]), "error": c["errors"][-1][:100]}
        finally:
            _close(c)
        return out

def test_target_identity_dimensions_and_action_locks():
    with tempfile.TemporaryDirectory(prefix="rw01_identity_") as td:
        out = {}
        orig_dialog = UI.UpdateReadyDialog
        # External: boot changes inside confirmation. | ZH: 外部确认期间启动标识变化。
        c = _new_case(td, "ext_boot", active=True); w = c["w"]; b = c["b"]; orig_boot = b.boot
        try:
            def mutate_boot():
                b.boot = (orig_boot or 0) + 1
            UI.UpdateReadyDialog = _dialog_class(mutate_boot, final_choice="install")
            _write_req(c, "identity-boot"); w._poll_update_close_request(); T._pump(0.7)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "identity-boot")
            assert ack["status"] == "declined" and ack["reason"] == "target_changed", ack
            assert b.state == "capturing" and w.isVisible() and c["errors"]
            out["boot_changed"] = ack["status"] + "/" + ack["reason"]
        finally:
            UI.UpdateReadyDialog = orig_dialog; b.boot = orig_boot; _close(c)
        # External: connection generation changes inside confirmation. | ZH: 外部确认期间连接代次变化。
        c = _new_case(td, "ext_port", active=True); w = c["w"]; b = c["b"]
        port_pid = sorted((b.ports or {}).values())[0]; port = c["e"].ports.get(port_pid); orig_gen = port.generation
        try:
            def mutate_port():
                port.generation += 1
            UI.UpdateReadyDialog = _dialog_class(mutate_port, final_choice="install")
            _write_req(c, "identity-port"); w._poll_update_close_request(); T._pump(0.7)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "identity-port")
            assert ack["status"] == "declined" and ack["reason"] == "target_changed", ack
            assert b.state == "capturing" and w.isVisible() and c["errors"]
            out["port_generation_changed"] = ack["status"] + "/" + ack["reason"]
        finally:
            UI.UpdateReadyDialog = orig_dialog; port.generation = orig_gen; _close(c)
        # External: recorder replaced inside confirmation; new recording must stay open. | ZH: 外部确认期间录制器更换，新录制必须保持打开。
        c = _new_case(td, "ext_recreplace", active=True, record=True); w = c["w"]; b = c["b"]; e = c["e"]
        state = {}; calls = []; orig_stop = e.stop_capture
        def count_stop(key):
            calls.append(key); return orig_stop(key)
        e.stop_capture = count_stop
        try:
            def replace_recording():
                ok, path = e.stop_recording(b.key); assert ok, path
                ok, path = e.start_recording(b.key, c["folder"] / "replacement-dialog"); assert ok, path
                T._pump(0.3); state["rec"] = b.recorder
            UI.UpdateReadyDialog = _dialog_class(replace_recording, final_choice="install")
            _write_req(c, "identity-recording"); w._poll_update_close_request(); T._pump(0.9)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "identity-recording")
            assert ack["status"] == "declined" and ack["reason"] == "target_changed", ack
            assert calls == [] and b.state == "capturing" and b.recorder is state["rec"] and not state["rec"].closed
            assert w.isVisible() and c["errors"]
            out["recording_replaced"] = ack["status"] + "/" + ack["reason"]
        finally:
            UI.UpdateReadyDialog = orig_dialog; e.stop_capture = orig_stop; _close(c)
        # External: conflicting actions during confirmation are blocked. | ZH: 外部确认期间冲突操作被阻止。
        c = _new_case(td, "ext_lock", active=True); w = c["w"]; b = c["b"]; e = c["e"]
        orig_dev = UI.DeviceDialog; opened = []; state = {}
        class FakeDeviceDialog:
            def __init__(self, parent): opened.append(1); self.baud = None
            def exec(self): return 0
            def result(self): return 0
        try:
            UI.DeviceDialog = FakeDeviceDialog
            def exercise():
                n0 = len(e.boards)
                w._main_action(); w._toggle_record(); w._add_sim_preset("l1_b")
                w._fw_download({}, {"version": "9.9.9"}); w._open_device_dialog()
                g1 = w._wb_start_guard("sim"); g2 = w._wb_record_guard()
                state.update(boards=len(e.boards), board_count_before=n0, board_state=b.state,
                             recorder=b.recorder is not None, downloaded="9.9.9" in w.fw.download_state,
                             opened=len(opened), guards=(bool(g1[0]), bool(g2[0])))
            UI.UpdateReadyDialog = _dialog_class(exercise, final_choice="later")
            _write_req(c, "identity-lock"); w._poll_update_close_request(); T._pump(0.8)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "identity-lock")
            assert ack["status"] == "declined" and ack["reason"] == "user_cancelled", ack
            assert state["boards"] == state["board_count_before"] == 1 and state["board_state"] == "capturing", state
            assert state["recorder"] is False and state["downloaded"] is False and state["opened"] == 0 and state["guards"] == (False, False), state
            assert b.state == "capturing" and b.recorder is None and w.isVisible() and c["errors"]
            out["blocked_during_confirmation"] = state
        finally:
            UI.UpdateReadyDialog = orig_dialog; UI.DeviceDialog = orig_dev; _close(c)
        # Internal: conflicting actions during locked handoff (save step) are blocked and exit still succeeds. | ZH: 内部锁定交接（保存阶段）冲突操作被阻止且仍成功退出。
        c = _new_case(td, "int_lock", idle_board=True); w = c["w"]; b = c["b"]; e = c["e"]
        orig_dev = UI.DeviceDialog; opened = []; state = {}; orig_save = w._persist_exit_state
        try:
            UI.DeviceDialog = FakeDeviceDialog
            def guarded_save():
                n0 = len(e.boards)
                w._main_action(); w._toggle_record(); w._add_sim_preset("l1_b")
                w._fw_download({}, {"version": "9.9.9"}); w._open_device_dialog()
                g1 = w._wb_start_guard("sim"); g2 = w._wb_record_guard()
                state.update(boards=len(e.boards), board_count_before=n0, board_state=b.state,
                             recorder=b.recorder is not None, downloaded="9.9.9" in w.fw.download_state,
                             opened=len(opened), guards=(bool(g1[0]), bool(g2[0])), locked=bool(w._install_exit_in_progress))
                return orig_save()
            w._persist_exit_state = guarded_save
            assert w._begin_install_exit(c["plan"]) is True, c["errors"]
            assert T._wait(lambda: not w.isVisible(), 4.0), "locked handoff did not close"
            T._pump(0.25)
            assert state["boards"] == state["board_count_before"] == 1 and state["board_state"] == "idle", state
            assert state["recorder"] is False and state["downloaded"] is False and state["opened"] == 0 and state["guards"] == (False, False), state
            assert state["locked"] is True and len(c["launches"]) == 1 and not c["errors"], (state, c["errors"])
            out["blocked_during_handoff"] = state
        finally:
            UI.DeviceDialog = orig_dev; _close(c)
        return out

def test_unconfirmed_and_timeouts_abort_safely():
    with tempfile.TemporaryDirectory(prefix="rw01_timeout_") as td:
        out = {}
        orig_dialog = UI.UpdateReadyDialog
        # External request when a target is already stop_unconfirmed -> decline device_busy immediately. | ZH: 目标已停止未确认时外部立即拒绝。
        c = _new_case(td, "ext_unconf", active=True); w = c["w"]; b = c["b"]
        try:
            b.state = "stop_unconfirmed"
            _write_req(c, "unconf-ext"); w._poll_update_close_request(); T._pump(0.5)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "unconf-ext")
            assert ack["status"] == "declined" and ack["reason"] == "device_busy", ack
            assert w.isVisible() and not w._install_exit_in_progress and c["errors"]
            out["external_stop_unconfirmed"] = ack["status"] + "/" + ack["reason"]
        finally:
            b.state = "capturing"; _close(c)
        # External: total timeout while waiting for stop -> decline timeout, stay open, never exit. | ZH: 外部等待停止期间总超时，拒绝并保持运行。
        c = _new_case(td, "ext_timeout_wait", active=True); w = c["w"]; b = c["b"]; e = c["e"]
        orig_stop = e.stop_capture
        try:
            e.stop_capture = lambda key: (True, "")
            w._update_close_total_timeout = 0.7; w._update_close_confirm_timeout = 5.0
            UI.UpdateReadyDialog = _dialog_class(None, final_choice="install")
            _write_req(c, "timeout-ext-wait"); w._poll_update_close_request(); T._pump(1.3)
            ack = _wait_ack(c, lambda a: a.get("nonce") == "timeout-ext-wait")
            assert ack["status"] == "declined" and ack["reason"] == "timeout", ack
            assert b.state == "capturing" and w.isVisible() and not w._install_exit_active and c["errors"]
            assert "超时" in c["errors"][-1], c["errors"]
            out["external_total_timeout"] = ack["status"] + "/" + ack["reason"]
        finally:
            UI.UpdateReadyDialog = orig_dialog; e.stop_capture = orig_stop; _close(c)
        # Internal: stop timeout aborts without launcher or close. | ZH: 内部停止超时，不启动安装器也不关闭窗口。
        c = _new_case(td, "int_timeout_wait", active=True); w = c["w"]; b = c["b"]; e = c["e"]
        orig_stop = e.stop_capture
        try:
            e.stop_capture = lambda key: (True, "")
            w._exit_stop_timeout = 0.35
            assert w._begin_install_exit(c["plan"]) is False
            assert len(c["launches"]) == 0 and w.isVisible() and not w._install_exit_in_progress and c["errors"]
            assert "超时" in c["errors"][-1], c["errors"]
            out["internal_stop_timeout"] = c["errors"][-1][:100]
        finally:
            e.stop_capture = orig_stop; _close(c)
        return out


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cases = [
        ("firmware_stages_and_actual_tasks_block_both_entries", test_firmware_stages_and_actual_tasks_block_both_entries),
        ("settings_save_failure_blocks_both_entries_and_success_saves_once", test_settings_save_failure_blocks_both_entries_and_success_saves_once),
        ("confirmation_bound_to_session_and_roster_both_entries", test_confirmation_bound_to_session_and_roster_both_entries),
        ("drift_during_stop_and_save_aborts_both_entries", test_drift_during_stop_and_save_aborts_both_entries),
        ("waiting_ack_timeout_and_late_confirmation", test_waiting_ack_timeout_and_late_confirmation),
        ("firmware_is_rechecked_after_confirmation_and_before_commit", test_firmware_is_rechecked_after_confirmation_and_before_commit),
        ("target_identity_dimensions_and_action_locks", test_target_identity_dimensions_and_action_locks),
        ("unconfirmed_and_timeouts_abort_safely", test_unconfirmed_and_timeouts_abort_safely),
    ]
    for name, fn in cases:
        case(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "退出保护回归结果.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
