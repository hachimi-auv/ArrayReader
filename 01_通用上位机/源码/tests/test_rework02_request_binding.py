"""ZH: 复修02 外部关闭请求与旧确认绑定回归：请求撤销/替换/目标 PID 变化后旧确认失效、专用复核、迟到拒绝、撤销重试、新一轮仍含本 PID、停止/等待/提交前失效、一轮只退出一次及 9s/30s 仍可确认。
EN: Rework 02 external close-request binding regression: old confirmation invalidation after withdrawal/replacement/target-PID change, dedicated liveness inspection, late refusal, withdraw-then-retry, new round still containing this PID, invalidation during stop/wait/pre-commit, exactly-one exit per round and valid confirmation at 9s/30s."""
from __future__ import annotations
import json, os, sys, tempfile, time, traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修02" / "evidence" / "formal"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(HERE))
from PySide6.QtCore import QSettings, QTimer
from PySide6.QtWidgets import QApplication
from arrayreader import update_handoff as UH, protocol as P, simulator as sim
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
        try:
            dlg = QApplication.activeModalWidget()
            if dlg is not None: dlg.reject()
        except Exception:
            pass
    return RES[name]["passed"]

def _new_case(td, name, *, boards=1, record=True):
    folder = Path(td) / name; folder.mkdir(parents=True)
    qs, svc, plan, _path, _cache = T._make_plan(folder)
    e = Engine()
    w = UI.MainWindow(qs, engine=e, software_service=svc, auto_update_check=False, poll_update_close=True)
    errors = []; launches = []; closes = []
    w._show_install_error = lambda msg: errors.append(str(msg))
    w._launch_update_handoff = lambda p: (launches.append(p) or {"ok": True, "started": True})
    orig_close = w._close_for_update
    def counted_close():
        closes.append(1)
        return orig_close()
    w._close_for_update = counted_close
    app_dir = folder / "appdata"; app_dir.mkdir()
    target = folder / "install"; target.mkdir()
    w._update_close_app_dir = str(app_dir); w._update_close_target_dir = str(target)
    w.resize(1100, 760); w.show(); T._pump(0.15)
    c = {"folder": folder, "qs": qs, "svc": svc, "plan": plan, "e": e, "w": w, "errors": errors,
         "launches": launches, "closes": closes, "app_dir": app_dir, "target": target, "boards": [], "board_ports": {}}
    for i in range(int(boards)):
        before = set(e.boards)
        e.add_simulator(sim.make_l1(uid=bytes([0x90 + i]) * 12, roles=(1, 2)))
        assert T._wait(lambda: any(k not in before and b.info is not None for k, b in e.boards.items()), 5.0), "board info timeout"
        b = [b for k, b in e.boards.items() if k not in before][0]
        c["boards"].append(b); w._select_board(b.key); w._set_page(UI.PAGE_HEAT)
        assert e.start_capture(b.key, 2, False, 10000)[0] and T._wait(lambda: b.state == "capturing", 4.0), "capture start failed"
        c["board_ports"][id(b)] = e.ports.get(b.session.owner_port)
        if record:
            assert e.start_recording(b.key, folder / ("record-%d" % i))[0]; T._pump(0.28)
            assert b.recorder is not None and b.recorder.n > 0, "recorder not ready"
    return c

def _close(c):
    w = c["w"]; e = c["e"]
    try:
        if getattr(w, "_update_close_timer", None) is not None:
            w._update_close_timer.stop()
    except Exception:
        pass
    try:
        for b in list(e.boards.values()):
            if b.state in ("capturing", "waiting_first", "starting"):
                e.stop_capture(b.key)
        T._pump(0.3)
    except Exception:
        pass
    T._close_win(w)

def _write_req(c, nonce, *, pids=None, pid=None):
    own = os.getpid()
    return UH.write_close_request(app_dir=str(c["app_dir"]), target_app_dir=str(c["target"]),
                                  pid=(own if pid is None else pid),
                                  pids=(list(pids) if pids is not None else [own]), nonce=nonce)

def _read_ack(c, pid=None):
    path = UH.close_ack_path(str(c["app_dir"]), pid) if pid is not None else UH.close_ack_path(str(c["app_dir"]))
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except Exception:
        return None

def _clear_protocol(c):
    for f in c["app_dir"].glob("update_close*.json"):
        f.unlink()

def _other_declined(c, nonce):
    return UH.write_close_ack(nonce=nonce, status="declined", reason="user_cancelled",
                              app_dir=str(c["app_dir"]), target_app_dir=str(c["target"]), pid=100000000)

def _stops(c, b):
    port = (c.get("board_ports") or {}).get(id(b))
    if port is None:
        sess = getattr(b, "session", None)
        port_id = getattr(sess, "owner_port", None)
        port = c["e"].ports.get(port_id) if port_id is not None else None
    return int(port.cmd_counts.get(P.STOP, 0)) if port is not None else 0

def _refresh_still_recording(c, b):
    rw = getattr(b, "recorder", None)
    assert rw is not None and not getattr(rw, "closed", False), "recorder missing/closed"
    n0 = int(getattr(rw, "n", 0)); T._pump(0.35)
    assert b.recorder is rw and not getattr(rw, "closed", False), "recorder changed/closed"
    assert int(getattr(rw, "n", 0)) > n0, ("recorder stopped writing", n0, getattr(rw, "n", 0))

class _Driver:
    "ZH: 在模态确认框嵌套事件循环中按固定节拍推进测试状态机；记录动作结果与异常。 EN: Advance a test state machine on a timer inside the modal dialog nested loop; records results and exceptions."
    def __init__(self, fn, interval=25):
        self.fn = fn; self.done = False; self.error = None; self.ticks = 0
        self.timer = QTimer(); self.timer.setInterval(interval); self.timer.timeout.connect(self._tick)
        self.timer.start()
    def _tick(self):
        if self.done:
            return
        self.ticks += 1
        try:
            if self.fn(self) is True:
                self.done = True; self.timer.stop()
        except Exception as exc:
            self.error = type(exc).__name__ + ": " + str(exc) + "\n" + traceback.format_exc()[-2000:]
            self.done = True; self.timer.stop()
            try:
                dlg = QApplication.activeModalWidget()
                if dlg is not None: dlg.reject()
            except Exception:
                pass
    def wait(self, timeout=10.0):
        ok = T._wait(lambda: self.done, timeout)
        self.timer.stop()
        if self.error:
            raise AssertionError(self.error)
        assert ok and self.done, "driver timeout"

def _start_request(c, nonce, fn, *, pids=None, pid=None, interval=25):
    drv = _Driver(fn, interval=interval)
    _write_req(c, nonce, pids=pids, pid=pid)
    c["w"]._poll_update_close_request()
    return drv

def test_current_request_inspection_ignores_acceptance_window_and_waiting_ack():
    with tempfile.TemporaryDirectory(prefix="rw02_proto_") as td:
        tmp = Path(td); app_dir = tmp / "appdata"; app_dir.mkdir(); target = tmp / "install"; target.mkdir()
        base = datetime(2026, 6, 1, 0, 0, 0, tzinfo=timezone.utc)
        def at(sec): return base + timedelta(seconds=sec)
        req = UH.write_close_request(app_dir=str(app_dir), target_app_dir=str(target), pid=1234, pids=[1234, 5678],
                                     nonce="rw02-proto", requested_utc="2026-06-01T00:00:00Z")
        for seconds in (9, 30):
            status, cur = UH.inspect_close_request_current(app_dir=str(app_dir), target_app_dir=str(target), pid=1234, now=at(seconds))
            assert status == "valid" and cur and cur["nonce"] == "rw02-proto", (seconds, status, cur)
            assert UH.read_close_request(app_dir=str(app_dir), target_app_dir=str(target), pid=1234, now=at(seconds), max_age_seconds=8.0) is None
        ident = UH.close_request_identity(req)
        ack = UH.ack_close_request(req, "waiting", app_dir=str(app_dir), pid=1234, acked_utc="2026-06-01T00:00:01Z")
        assert ack["status"] == "waiting"
        assert UH.read_close_request(app_dir=str(app_dir), target_app_dir=str(target), pid=1234, now=at(9), max_age_seconds=60.0) is None, "waiting ack must dedupe initial acceptance"
        status, cur = UH.inspect_close_request_current(app_dir=str(app_dir), target_app_dir=str(target), pid=1234, now=at(30))
        assert status == "valid" and UH.close_request_identity(cur) == ident, (status, cur)
        # ZH: 不同 PID/目标/nonce/时间或缺失文件必须被专用检查区分。 EN: PID/target/nonce/time differences and missing files must be distinguished by the dedicated inspector.
        req_other = UH.write_close_request(app_dir=str(app_dir), target_app_dir=str(target), pid=9999, pids=[9999],
                                           nonce="rw02-other", requested_utc="2026-06-01T00:00:00Z")
        assert UH.inspect_close_request_current(app_dir=str(app_dir), target_app_dir=str(target), pid=1234, now=at(9))[0] == "other_pid"
        assert UH.inspect_close_request_current(app_dir=str(app_dir), target_app_dir=str(tmp / "Other"), pid=1234, now=at(9))[0] == "foreign_target"
        req_new = UH.write_close_request(app_dir=str(app_dir), target_app_dir=str(target), pid=1234, pids=[1234, 9999],
                                         nonce="rw02-new-round", requested_utc="2026-06-01T00:00:02Z")
        status, cur = UH.inspect_close_request_current(app_dir=str(app_dir), target_app_dir=str(target), pid=1234, now=at(9))
        assert status == "valid" and cur["nonce"] == "rw02-new-round" and UH.close_request_identity(cur) != ident
        UH.close_request_path(app_dir).unlink()
        assert UH.inspect_close_request_current(app_dir=str(app_dir), target_app_dir=str(target), pid=1234, now=at(9))[0] == "missing"
        return {"inspect_valid_at_9s_30s": True, "read_close_request_8s_limit_and_waiting_dedupe_kept": True,
                "identity_changes": True, "other_pid_foreign_target_missing": True}

def test_three_review_scenarios_auto_dismiss_and_no_stale_ack():
    with tempfile.TemporaryDirectory(prefix="rw02_three_") as td:
        out = {}
        for scenario in ("normal", "withdrawn", "superseded"):
            c = _new_case(td, scenario, boards=1, record=True); w = c["w"]; b = c["boards"][0]; e = c["e"]
            st = {"old": None, "waiting": None, "dialog": None}; stop_initial = _stops(c, b)
            try:
                other = 100000000
                pids = [os.getpid()] if scenario == "normal" else [os.getpid(), other]
                nonce = "rw02-" + scenario
                def drive(drv):
                    dlg = QApplication.activeModalWidget()
                    if st["old"] is None:
                        if dlg is None:
                            return False
                        if not isinstance(dlg, UI.UpdateReadyDialog):
                            return False
                        st["old"] = dlg; st["dialog"] = type(dlg).__name__; st["waiting"] = _read_ack(c)
                        if scenario == "normal":
                            dlg.btn_install.click()
                        else:
                            _other_declined(c, nonce)
                            _clear_protocol(c)
                            if scenario == "superseded":
                                _write_req(c, "new-round", pids=[other], pid=other)
                        return False
                    if scenario == "normal":
                        return not w.isVisible()
                    return QApplication.activeModalWidget() is None
                drv = _start_request(c, nonce, drive, pids=pids)
                drv.wait(10.0)
                T._pump(0.25)
                if scenario == "normal":
                    assert T._wait(lambda: not w.isVisible(), 5.0), "normal request did not exit"
                    T._pump(0.35)
                    ack = _read_ack(c); per = _read_ack(c, os.getpid())
                    assert st["waiting"] and st["waiting"]["status"] == "waiting" and st["waiting"]["nonce"] == nonce, st
                    assert ack and ack["status"] == "exiting" and ack["nonce"] == nonce, ack
                    assert per and per["status"] == "exiting" and per["nonce"] == nonce, per
                    assert c["closes"] == [1] and _stops(c, b) - stop_initial == 1 and not c["errors"], (c["closes"], c["errors"])
                    assert b.recorder is None and b.state in ("idle", "disconnected", "lost")
                    out[scenario] = {"waiting": "waiting", "ack": "exiting", "stops": 1, "closes": 1, "visible": False}
                else:
                    assert st["waiting"] and st["waiting"]["status"] == "waiting", st
                    assert T._wait(lambda: bool(c["errors"]) and not w._update_close_prompting, 3.0), c["errors"]
                    assert w.isVisible() and b.state == "capturing" and not c["closes"], (w.isVisible(), b.state, c["closes"])
                    ack = _read_ack(c); per = _read_ack(c, os.getpid())
                    assert ack is None and per is None, ("stale ack written", ack, per)
                    assert _stops(c, b) - stop_initial == 0, "unexpected STOP after invalidation"
                    _refresh_still_recording(c, b)
                    assert any("失效" in msg for msg in c["errors"]), c["errors"]
                    if scenario == "withdrawn":
                        assert "撤销" in c["errors"][-1], c["errors"]
                    out[scenario] = {"waiting": "waiting", "ack": None, "stale_exiting": False, "stops": 0,
                                     "visible": True, "state": b.state, "recording": True, "dialog_dismissed": True}
            finally:
                _close(c)
        return out

def test_late_refusal_and_new_round_still_containing_self():
    with tempfile.TemporaryDirectory(prefix="rw02_late_") as td:
        c = _new_case(td, "late_refusal", boards=1, record=True); w = c["w"]; b = c["boards"][0]
        st = {"old": None, "new": None, "old_waiting": None, "round2_waiting": None, "after_late_ack": "unset", "old_errors": []}; stop0 = _stops(c, b)
        try:
            def drive(drv):
                dlg = QApplication.activeModalWidget()
                if st["old"] is None:
                    if dlg is None or not isinstance(dlg, UI.UpdateReadyDialog):
                        return False
                    st["old"] = dlg; st["old_waiting"] = _read_ack(c)
                    # ZH: 暂停自动监督轮询，制造“清理/替换已发生、旧弹窗尚未撤下时用户迟到拒绝”的竞态。 EN: Pause the supervision timer to model a late refusal while cleanup/replacement has happened but the old dialog is not yet auto-dismissed.
                    w._update_close_timer.stop()
                    _clear_protocol(c)
                    _write_req(c, "rw02-late-round2", pids=[os.getpid()])
                    dlg.btn_later.click()
                    return False
                if not st.get("invalidated"):
                    if w._update_close_prompting or w._install_exit_in_progress:
                        return False
                    st["invalidated"] = True; st["old_errors"] = list(c["errors"]); st["after_late_ack"] = _read_ack(c)
                    assert w.isVisible() and b.state == "capturing" and b.recorder is not None, (w.isVisible(), b.state, b.recorder)
                    w._update_close_timer.start(500); w._poll_update_close_request()
                    return False
                if st["new"] is None:
                    if dlg is not None and dlg is not st["old"] and isinstance(dlg, UI.UpdateReadyDialog):
                        st["new"] = dlg; st["round2_waiting"] = _read_ack(c); st["invalid_errors"] = list(c["errors"]); dlg.btn_install.click()
                    return False
                return not w.isVisible()
            drv = _start_request(c, "rw02-late-round1", drive, pids=[os.getpid(), 100000000])
            drv.wait(12.0); T._pump(0.25)
            assert T._wait(lambda: not w.isVisible(), 6.0), "new valid round did not exit"
            T._pump(0.65)
            assert st["old_waiting"] and st["old_waiting"]["status"] == "waiting" and st["old_waiting"]["nonce"] == "rw02-late-round1"
            assert st["invalidated"] and st["old_errors"] and "失效" in st["old_errors"][-1], st["old_errors"]
            assert st["after_late_ack"] is None, ("late refusal must not write an ack", st["after_late_ack"])
            assert st["round2_waiting"] and st["round2_waiting"]["status"] == "waiting" and st["round2_waiting"]["nonce"] == "rw02-late-round2", st["round2_waiting"]
            ack = _read_ack(c); per = _read_ack(c, os.getpid())
            assert ack and ack["status"] == "exiting" and ack["nonce"] == "rw02-late-round2", ack
            assert per and per["status"] == "exiting" and per["nonce"] == "rw02-late-round2", per
            assert c["closes"] == [1] and _stops(c, b) - stop0 == 1, (c["closes"], _stops(c, b) - stop0)
            assert b.recorder is None and c["errors"] == st["old_errors"], (b.recorder, c["errors"], st["old_errors"])
            return {"late_refusal_ack": None, "old_errors": st["old_errors"], "round2_waiting": True,
                    "final_ack": "exiting/rw02-late-round2", "stops": 1, "closes": 1}
        finally:
            _close(c)

def test_late_install_click_before_poll_invalidates_without_stop():
    with tempfile.TemporaryDirectory(prefix="rw02_click_") as td:
        c = _new_case(td, "late_click", boards=1, record=True); w = c["w"]; b = c["boards"][0]
        st = {"old": None, "waiting": None}; stop0 = _stops(c, b)
        try:
            def drive(drv):
                dlg = QApplication.activeModalWidget()
                if st["old"] is None:
                    if dlg is None or not isinstance(dlg, UI.UpdateReadyDialog):
                        return False
                    st["old"] = dlg; st["waiting"] = _read_ack(c)
                    w._update_close_timer.stop()  # ZH: 阻止自动撤下，验证确认返回时的同步复核。 EN: Prevent auto-dismiss to verify the synchronous check at confirmation return.
                    _clear_protocol(c)
                    dlg.btn_install.click()
                    return False
                return bool(c["errors"]) and not w._update_close_prompting and QApplication.activeModalWidget() is None
            drv = _start_request(c, "rw02-click-stale", drive, pids=[os.getpid(), 100000000])
            drv.wait(10.0); T._pump(0.3)
            assert st["waiting"] and st["waiting"]["status"] == "waiting"
            assert w.isVisible() and b.state == "capturing" and not c["closes"], (w.isVisible(), b.state, c["closes"])
            assert _stops(c, b) - stop0 == 0, "stale install click must not send STOP"
            assert _read_ack(c) is None and _read_ack(c, os.getpid()) is None, "stale click must not write ack"
            _refresh_still_recording(c, b)
            assert any("失效" in msg for msg in c["errors"]), c["errors"]
            return {"stops": 0, "ack": None, "visible": True, "state": b.state, "recording": True, "errors": c["errors"][-1][:120]}
        finally:
            _close(c)

def test_withdraw_then_retry_valid_round_exits_once():
    with tempfile.TemporaryDirectory(prefix="rw02_retry_") as td:
        c = _new_case(td, "withdraw_retry", boards=1, record=True); w = c["w"]; b = c["boards"][0]
        st = {"old": None, "new": None, "waiting": None, "round2_waiting": None}; stop0 = _stops(c, b)
        try:
            def drive(drv):
                dlg = QApplication.activeModalWidget()
                if st["old"] is None:
                    if dlg is None or not isinstance(dlg, UI.UpdateReadyDialog):
                        return False
                    st["old"] = dlg; st["waiting"] = _read_ack(c)
                    _other_declined(c, "rw02-retry-round1")
                    _clear_protocol(c)
                    return False
                if not st.get("invalidated"):
                    if w._update_close_prompting or not c["errors"]:
                        return False
                    st["invalidated"] = True; st["invalid_errors"] = list(c["errors"])
                    # ZH: 撤销后确认旧回执为空、目标保持采集/录制；随后写入真正指向本机的新一轮。 EN: After withdrawal, confirm no old ack and targets keep capturing/recording; then write a fresh round that truly targets this instance.
                    assert _read_ack(c) is None and _read_ack(c, os.getpid()) is None, "withdrawn request left an ack"
                    assert w.isVisible() and b.state == "capturing" and b.recorder is not None
                    _write_req(c, "rw02-retry-round2", pids=[os.getpid()])
                    w._poll_update_close_request()
                    return False
                if st["new"] is None:
                    if dlg is not None and dlg is not st["old"] and isinstance(dlg, UI.UpdateReadyDialog):
                        st["new"] = dlg; st["round2_waiting"] = _read_ack(c); st["invalid_errors"] = list(c["errors"]); dlg.btn_install.click()
                    return False
                return not w.isVisible()
            drv = _start_request(c, "rw02-retry-round1", drive, pids=[os.getpid(), 100000000])
            drv.wait(12.0); T._pump(0.25)
            assert T._wait(lambda: not w.isVisible(), 6.0), "retry round did not exit"
            T._pump(0.65)
            assert st["waiting"] and st["waiting"]["nonce"] == "rw02-retry-round1"
            assert st["invalidated"] and any("撤销" in msg for msg in st["invalid_errors"]), st["invalid_errors"]
            assert st["round2_waiting"] and st["round2_waiting"]["status"] == "waiting" and st["round2_waiting"]["nonce"] == "rw02-retry-round2"
            ack = _read_ack(c); per = _read_ack(c, os.getpid())
            assert ack and ack["status"] == "exiting" and ack["nonce"] == "rw02-retry-round2", ack
            assert per and per["status"] == "exiting" and per["nonce"] == "rw02-retry-round2", per
            assert c["closes"] == [1] and _stops(c, b) - stop0 == 1 and c["errors"] == st["invalid_errors"], (c["closes"], c["errors"], st["invalid_errors"])
            assert b.recorder is None and b.state in ("idle", "disconnected", "lost")
            return {"withdraw_errors": st["invalid_errors"], "round2_waiting": True, "final_ack": "exiting/rw02-retry-round2",
                    "stops": 1, "closes": 1, "exit_once": True}
        finally:
            _close(c)

def test_invalidation_during_stop_wait_and_before_exiting():
    with tempfile.TemporaryDirectory(prefix="rw02_phase_") as td:
        out = {}
        # Stop/wait phase: two targets; after the first STOP the request is withdrawn; second target must stay untouched. | ZH: 两目标：首个 STOP 后请求被清理，第二目标不得再停止。
        c = _new_case(td, "stop_phase", boards=2, record=True); w = c["w"]; b1, b2 = c["boards"]; e = c["e"]
        stop1_0 = _stops(c, b1); stop2_0 = _stops(c, b2); hook = {"done": False}; orig_stop = e.stop_capture
        st = {"old": None}
        try:
            def stop_then_withdraw(key):
                res = orig_stop(key)
                if not hook["done"]:
                    hook["done"] = True; _clear_protocol(c)
                return res
            e.stop_capture = stop_then_withdraw
            def drive(drv):
                dlg = QApplication.activeModalWidget()
                if st["old"] is None:
                    if dlg is None or not isinstance(dlg, UI.UpdateReadyDialog): return False
                    st["old"] = dlg; dlg.btn_install.click(); return False
                return bool(c["errors"]) and not w._update_close_prompting and not w._install_exit_in_progress
            drv = _start_request(c, "rw02-stop-withdraw", drive, pids=[os.getpid(), 100000000])
            drv.wait(12.0); T._pump(0.35)
            assert hook["done"], "no STOP occurred before withdrawal hook"
            assert w.isVisible() and not c["closes"], (w.isVisible(), c["closes"])
            d1 = _stops(c, b1) - stop1_0; d2 = _stops(c, b2) - stop2_0
            assert (d1, d2) == (1, 0), ("remaining target received STOP", d1, d2)
            assert b1.state in ("idle", "stopping", "disconnected", "lost") and b2.state == "capturing", (b1.state, b2.state)
            _refresh_still_recording(c, b2)
            assert _read_ack(c) is None and _read_ack(c, os.getpid()) is None, "invalidated stop/wait round wrote an ack"
            assert any("失效" in msg for msg in c["errors"]), c["errors"]
            out["stop_phase"] = {"stops_first": d1, "stops_second": d2, "second_state": b2.state, "second_recording": True,
                                 "visible": w.isVisible(), "ack": None}
        finally:
            e.stop_capture = orig_stop; _close(c)
        # Before exiting: remove request after persistence; no exiting ack, window stays, stopped target is not restarted. | ZH: 保存后、写 exiting 前失效：无 exiting 回执、保留窗口、已停目标不重启。
        c = _new_case(td, "save_phase", boards=1, record=True); w = c["w"]; b = c["boards"][0]
        stop0 = _stops(c, b); st = {"old": None}; orig_persist = w._persist_exit_state; hooks = {"saved": 0}
        try:
            def save_then_withdraw():
                res = orig_persist(); hooks["saved"] += 1; _clear_protocol(c); return res
            w._persist_exit_state = save_then_withdraw
            def drive(drv):
                dlg = QApplication.activeModalWidget()
                if st["old"] is None:
                    if dlg is None or not isinstance(dlg, UI.UpdateReadyDialog): return False
                    st["old"] = dlg; dlg.btn_install.click(); return False
                return bool(c["errors"]) and not w._update_close_prompting and not w._install_exit_in_progress
            drv = _start_request(c, "rw02-save-withdraw", drive, pids=[os.getpid(), 100000000])
            drv.wait(12.0); T._pump(0.35)
            assert hooks["saved"] == 1, hooks
            assert w.isVisible() and not c["closes"] and not w._install_exit_active, (w.isVisible(), c["closes"], w._install_exit_active)
            assert _stops(c, b) - stop0 == 1, "STOP count changed after invalidation"
            assert b.state in ("idle", "disconnected", "lost") and b.recorder is None, (b.state, b.recorder)
            assert _read_ack(c) is None and _read_ack(c, os.getpid()) is None, "exiting/pre-commit invalidation wrote an ack"
            assert any("失效" in msg for msg in c["errors"]), c["errors"]
            assert "workspace/state" in [str(k) for k in c["qs"].allKeys()], c["qs"].allKeys()
            out["before_exiting"] = {"saves": hooks["saved"], "ack": None, "visible": True, "stopped_state": b.state,
                                     "restarted": False, "stops": 1}
        finally:
            w._persist_exit_state = orig_persist; _close(c)
        return out

def test_invalid_external_request_does_not_affect_internal_install():
    with tempfile.TemporaryDirectory(prefix="rw02_internal_") as td:
        c = _new_case(td, "internal", boards=0, record=False); w = c["w"]
        try:
            stale = UH.write_close_request(app_dir=str(c["app_dir"]), target_app_dir=str(c["target"]), pid=100000000,
                                           pids=[100000000], nonce="rw02-stale-other")
            T._pump(0.7)
            assert w.isVisible() and QApplication.activeModalWidget() is None and not c["errors"]
            assert _read_ack(c) is None and _read_ack(c, os.getpid()) is None, "invalid stale request received an ack"
            assert w._begin_install_exit(c["plan"]) is True, c["errors"]
            assert T._wait(lambda: not w.isVisible(), 5.0), "internal install exit did not close"
            T._pump(0.35)
            assert len(c["launches"]) == 1 and not c["errors"], (c["launches"], c["errors"])
            assert _read_ack(c) is None and _read_ack(c, os.getpid()) is None, "internal install must not write external ack"
            assert UH.close_request_path(c["app_dir"]).is_file(), "stale external request should be left for installer cleanup"
            return {"internal_launches": 1, "external_ack": None, "stale_request_preserved": True, "visible": False}
        finally:
            _close(c)

def test_valid_request_can_still_confirm_at_9s_and_30s():
    with tempfile.TemporaryDirectory(prefix="rw02_slowok_") as td:
        out = {}
        for delay in (9.0, 30.0):
            c = _new_case(td, "slow_%d" % int(delay), boards=1, record=True); w = c["w"]; b = c["boards"][0]
            st = {"old": None, "t0": 0.0, "waiting": None, "clicked": False}; stop0 = _stops(c, b)
            try:
                def drive(drv):
                    dlg = QApplication.activeModalWidget()
                    if st["old"] is None:
                        if dlg is None or not isinstance(dlg, UI.UpdateReadyDialog):
                            return False
                        st["old"] = dlg; st["t0"] = time.monotonic(); st["waiting"] = _read_ack(c)
                        return False
                    if not st["clicked"]:
                        if time.monotonic() < st["t0"] + delay:
                            if dlg is not st["old"]:
                                raise AssertionError("confirmed dialog dismissed before %.0fs" % delay)
                            ack = _read_ack(c)
                            if not ack or ack.get("status") != "waiting":
                                raise AssertionError(("waiting ack changed before %.0fs" % delay, ack))
                            return False
                        valid, why, _detail = w._accepted_external_close_valid()
                        st["valid_at_delay"] = (valid, why); st["elapsed"] = round(time.monotonic() - st["t0"], 3)
                        st["clicked"] = True; dlg.btn_install.click()
                        return False
                    return not w.isVisible()
                drv = _start_request(c, "rw02-slow-%d" % int(delay), drive, pids=[os.getpid()], interval=50)
                drv.wait(delay + 15.0); T._pump(0.35)
                assert st["waiting"] and st["waiting"]["status"] == "waiting", st["waiting"]
                assert st["valid_at_delay"] == (True, ""), st["valid_at_delay"]
                assert st["elapsed"] >= delay - 0.05, st["elapsed"]
                ack = _read_ack(c)
                assert ack and ack["status"] == "exiting" and ack["nonce"] == "rw02-slow-%d" % int(delay), ack
                assert c["closes"] == [1] and _stops(c, b) - stop0 == 1 and not c["errors"], (c["closes"], c["errors"])
                assert b.recorder is None and b.state in ("idle", "disconnected", "lost")
                out["%ds" % int(delay)] = {"valid_at_delay": True, "elapsed": st["elapsed"], "waiting": "waiting", "final_ack": "exiting", "stops": 1}
            finally:
                _close(c)
        return out

def test_clear_own_ack_is_round_identity_scoped():
    with tempfile.TemporaryDirectory(prefix="rw02_clear_") as td:
        tmp = Path(td); app_dir = tmp / "appdata"; app_dir.mkdir(); target = tmp / "install"; target.mkdir(); own = os.getpid()
        base = "2026-06-01T00:00:00Z"
        old_req = UH.write_close_request(app_dir=str(app_dir), target_app_dir=str(target), pid=own, pids=[own],
                                        nonce="rw02-old", requested_utc=base)
        UH.ack_close_request(old_req, "waiting", app_dir=str(app_dir), pid=own, acked_utc="2026-06-01T00:00:01Z")
        # ZH: 新轮同 PID 新 nonce 回执覆盖共享/专属文件后，旧轮清理不得删除新回执。 EN: After a new round with the same PID and a new nonce overwrites shared/per-PID acks, old-round cleanup must not delete the new acks.
        new_req = UH.write_close_request(app_dir=str(app_dir), target_app_dir=str(target), pid=own, pids=[own],
                                         nonce="rw02-new", requested_utc="2026-06-01T00:00:02Z")
        UH.ack_close_request(new_req, "waiting", app_dir=str(app_dir), pid=own, acked_utc="2026-06-01T00:00:03Z")
        removed = UH.clear_close_ack_for_round(old_req, app_dir=str(app_dir))
        assert removed == [], removed
        assert UH.read_close_ack(app_dir=str(app_dir), target_app_dir=str(target), nonce="rw02-new", pid=own, now=datetime(2026, 6, 1, 0, 0, 4, tzinfo=timezone.utc))["status"] == "waiting"
        assert UH.close_ack_path(str(app_dir), own).is_file() and UH.close_ack_path(str(app_dir)).is_file()
        # ZH: 旧轮回执与共享镜像都属于本轮时删除；其他 PID 的共享回执不删。 EN: When old per-PID and shared acks both belong to the old round they are removed; a shared ack from another PID is left untouched.
        UH.ack_close_request(old_req, "waiting", app_dir=str(app_dir), pid=own, acked_utc="2026-06-01T00:00:01Z")
        removed = UH.clear_close_ack_for_round(old_req, app_dir=str(app_dir))
        assert len(removed) == 2 and not UH.close_ack_path(str(app_dir), own).exists() and not UH.close_ack_path(str(app_dir)).exists(), removed
        UH.ack_close_request(old_req, "waiting", app_dir=str(app_dir), pid=own, acked_utc="2026-06-01T00:00:01Z")
        UH.write_close_ack(nonce="rw02-other", status="waiting", app_dir=str(app_dir), target_app_dir=str(target), pid=100000000, acked_utc="2026-06-01T00:00:05Z")
        removed = UH.clear_close_ack_for_round(old_req, app_dir=str(app_dir))
        assert len(removed) == 1 and not UH.close_ack_path(str(app_dir), own).exists(), removed
        shared = _read_ack({"app_dir": app_dir})
        assert shared and shared["pid"] == 100000000 and shared["nonce"] == "rw02-other", shared
        return {"new_round_preserved": True, "old_round_removed": 2, "other_pid_shared_preserved": True}

def test_changed_target_pid_same_nonce_invalidates_and_new_round_self_exits_once():
    with tempfile.TemporaryDirectory(prefix="rw02_pidchange_") as td:
        c = _new_case(td, "pid_change", boards=1, record=True); w = c["w"]; b = c["boards"][0]
        st = {"old": None, "new": None, "old_waiting": None, "round2_waiting": None, "invalid_errors": []}; stop0 = _stops(c, b)
        try:
            def drive(drv):
                dlg = QApplication.activeModalWidget()
                if st["old"] is None:
                    if dlg is None or not isinstance(dlg, UI.UpdateReadyDialog): return False
                    st["old"] = dlg; st["old_waiting"] = _read_ack(c)
                    # ZH: 同 nonce、同 requested_utc，仅修改目标 PID 列表且仍包含本 PID；旧确认必须失效，旧回执清理不得删除新轮回执。 EN: Keep the same nonce/requested_utc and change only target PIDs while still including this PID; the old confirmation must be invalid and old-round ack cleanup must not delete the new round ack.
                    old_doc = json.loads(UH.close_request_path(c["app_dir"]).read_text(encoding="utf-8-sig"))
                    _write_req(c, old_doc["nonce"], pids=[os.getpid(), 100000002], pid=old_doc["pid"])
                    req_path = UH.close_request_path(c["app_dir"])
                    doc = json.loads(req_path.read_text(encoding="utf-8-sig")); doc["requested_utc"] = old_doc["requested_utc"]
                    UH._atomic_write_json(req_path, doc, compact=True, ascii_safe=False)
                    return False
                if st["new"] is None:
                    if dlg is not None and dlg is not st["old"] and isinstance(dlg, UI.UpdateReadyDialog):
                        st["new"] = dlg; st["round2_waiting"] = _read_ack(c); st["invalid_errors"] = list(c["errors"]); dlg.btn_install.click()
                    return False
                return not w.isVisible()
            drv = _start_request(c, "rw02-pid-change", drive, pids=[os.getpid(), 100000000])
            drv.wait(12.0); T._pump(0.35)
            assert T._wait(lambda: not w.isVisible(), 6.0), "new target-PID round did not exit"
            T._pump(0.65)
            assert st["old_waiting"] and st["old_waiting"]["status"] == "waiting" and st["old_waiting"]["pids"] == [os.getpid(), 100000000]
            assert st["round2_waiting"] and st["round2_waiting"]["status"] == "waiting" and st["round2_waiting"]["nonce"] == "rw02-pid-change" and st["round2_waiting"]["pids"] == [os.getpid(), 100000002], st["round2_waiting"]
            ack = _read_ack(c); per = _read_ack(c, os.getpid())
            assert ack and ack["status"] == "exiting" and ack["nonce"] == "rw02-pid-change" and ack["pids"] == [os.getpid(), 100000002], ack
            assert per and per["status"] == "exiting" and per["pids"] == [os.getpid(), 100000002], per
            assert c["closes"] == [1] and _stops(c, b) - stop0 == 1 and c["errors"] == st.get("invalid_errors") and "失效" in " ".join(c["errors"]), (c["closes"], c["errors"], st.get("invalid_errors"))
            assert b.recorder is None and b.state in ("idle", "disconnected", "lost")
            return {"same_nonce_new_pids": True, "round2_waiting": True, "final_ack_pids": ack["pids"], "stops": 1, "closes": 1}
        finally:
            _close(c)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cases = [
        ("current_request_inspection_ignores_acceptance_window_and_waiting_ack", test_current_request_inspection_ignores_acceptance_window_and_waiting_ack),
        ("three_review_scenarios_auto_dismiss_and_no_stale_ack", test_three_review_scenarios_auto_dismiss_and_no_stale_ack),
        ("late_refusal_and_new_round_still_containing_self", test_late_refusal_and_new_round_still_containing_self),
        ("late_install_click_before_poll_invalidates_without_stop", test_late_install_click_before_poll_invalidates_without_stop),
        ("withdraw_then_retry_valid_round_exits_once", test_withdraw_then_retry_valid_round_exits_once),
        ("invalidation_during_stop_wait_and_before_exiting", test_invalidation_during_stop_wait_and_before_exiting),
        ("invalid_external_request_does_not_affect_internal_install", test_invalid_external_request_does_not_affect_internal_install),
        ("valid_request_can_still_confirm_at_9s_and_30s", test_valid_request_can_still_confirm_at_9s_and_30s),
        ("clear_own_ack_is_round_identity_scoped", test_clear_own_ack_is_round_identity_scoped),
        ("changed_target_pid_same_nonce_invalidates_and_new_round_self_exits_once", test_changed_target_pid_same_nonce_invalidates_and_new_round_self_exits_once),
    ]
    for name, fn in cases:
        case(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "请求绑定回归结果.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
