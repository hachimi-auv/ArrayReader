"""ZH: 复修01 安装器等待/协议正式回归：waiting、per-PID、8s 版本门控、45s 有界等待、9s/30s 延迟退出、>45s 超时与迟到 ack、declined、UNCONFIRMED、旧版授权/静默与清理。
EN: Rework-01 formal installer wait/protocol regression: waiting, per-PID, 8s version gate, 45s bounded wait, 9s/30s delayed exit, >45s timeout and late ack, declined, UNCONFIRMED, legacy consent/silent and cleanup.
"""
from __future__ import annotations
import json, sys, tempfile, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修01" / "installer" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "installer"))
from installer_state_model import (
    CLOSE_ACK_NAME, CLOSE_ACK_STATUSES, CLOSE_DECLINE_REASONS, CLOSE_KIND_ACK, CLOSE_KIND_REQUEST,
    CLOSE_LEGACY_MAX_VERSION, CLOSE_MAX_WAIT_TICKS, CLOSE_REQUEST_NAME, InstallerFlow, RunningInstance,
    ack_matches, ack_pid_path, build_close_ack, build_close_request, legacy_version_state,
    normalize_destination, parse_close_ack, utc_now_iso,
)
RES = {}


def note(name, fn):
    """ZH: 运行一个复修01 等待/协议用例并记录结果。 EN: Run one rework-01 wait/protocol case and record its result."""
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)


def _existing(td: Path, name):
    """ZH: 创建已有安装目录（含旧 EXE）与隔离数据目录。 EN: Create an existing install folder (with old EXE) and an isolated data folder."""
    app = td / name; app.mkdir(parents=True, exist_ok=True); (app / "ArrayReader.exe").write_bytes(b"MZ old")
    data = td / ("data_" + name); data.mkdir(parents=True, exist_ok=True)
    return app, data


def _assert_clean(data: Path, pids=()):
    """ZH: 断言协议文件已清理：request、共享 ack 与给定目标 PID 的 per-PID ack 均不存在。 EN: Assert protocol cleanup: request, shared ack and per-PID acks for the target PIDs are gone."""
    assert not (data / CLOSE_REQUEST_NAME).exists(), "request left"
    assert not (data / CLOSE_ACK_NAME).exists(), "shared ack left"
    for pid in pids:
        assert not ack_pid_path(data, pid).exists(), "per-PID ack left: " + str(pid)


def test_delayed_waiting_then_9s_and_30s_exit():
    """ZH: 新协议先写 waiting，最终 exiting 延迟 9s/30s 仍不被判旧版或超时；exiting 后需 RM 确认退出；不调用 RmShutdown。 EN: New protocol writes waiting first; final exiting delayed by 9s/30s is neither misjudged as legacy nor timed out; exiting still needs RM exit confirmation; RmShutdown is never called."""
    rows = []
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0)
        for label, delay, min_ticks in (("9s", 36, 37), ("30s", 120, 121)):
            app, data = _existing(td, "wait_" + label)
            inst = RunningInstance(pid=110 if label == "9s" else 130, app_dir=app, version="1.4.0", protocol="new",
                                   response="exiting", waiting=True, waiting_tick=1, final_delay_ticks=delay, exit_delay_ticks=2)
            flow = InstallerFlow(app, data, instances=[inst])
            r = flow.prepare_to_install()
            assert r["ok"] is True and r["result"] == "exited", (label, r)
            assert r["ticks"] >= min_ticks and r["ticks"] <= CLOSE_MAX_WAIT_TICKS, (label, r["ticks"])
            assert r["legacy_close_used"] is False and r["consent_asked"] is False
            att = flow.close_trace["attempts"][0]
            assert att["seen_statuses"] == ["waiting", "exiting"], att["seen_statuses"]
            assert att["ack_sources"] == ["per-pid"], att["ack_sources"]
            assert att["legacy_version_state"] is None, att
            observed = att["observed_acks"]
            assert observed[0]["status"] == "waiting" and observed[0]["tick"] == 1, observed[0]
            assert any(a["status"] == "exiting" and a["tick"] == delay for a in observed), observed
            assert r["ack"]["status"] == "exiting" and r["ack"]["reason"] == ""
            assert not any("legacy_close requested" in e for e in flow.close_events) and not any("close_consent" in e for e in flow.close_events)
            assert not any("legacy_version" in e for e in flow.close_events), flow.close_events
            _assert_clean(data, [inst.pid])
            rows.append({"case": label, "ticks": r["ticks"], "statuses": att["seen_statuses"]})
        return {"cases": rows, "no_legacy": True, "rm_exit_confirmed": True}


def test_45s_timeout_late_ack_and_retry_new_nonce():
    """ZH: 45s 内已见 waiting 但未退出 → timeout（不判旧版）；迟到 ack 被忽略；重试使用新 nonce 并清理旧 request/共享/per-PID ack。 EN: waiting seen within 45s but no exit → timeout (never legacy); late ack is ignored; retries use a new nonce and clean old request/shared/per-PID acks."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0)
        app, data = _existing(td, "late")
        inst = RunningInstance(pid=301, app_dir=app, version="1.4.0", protocol="new", response="exiting",
                               waiting=True, final_delay_ticks=184, exit_delay_ticks=1)
        flow = InstallerFlow(app, data, "english", False, "zh-CN", instances=[inst])
        r = flow.prepare_to_install()
        assert r["ok"] is False and r["result"] == "timeout" and r["ticks"] == 180
        assert r["legacy_close_used"] is False and r["retry_prompt"] is True
        att = flow.close_trace["attempts"][0]
        assert att["seen_statuses"] == ["waiting"] and att["ack"]["status"] == "waiting"
        assert not any("legacy_close requested" in e for e in flow.close_events) and not any("legacy_version" in e for e in flow.close_events)
        _assert_clean(data, [301])
        old_nonce = r["request"]["nonce"]
        written = flow.deliver_late_app_acks()
        assert any(w[0] == "exiting" and w[1] == 301 for w in written), written
        late_doc = json.loads(ack_pid_path(data, 301).read_text(encoding="utf-8"))
        assert late_doc["nonce"] == old_nonce and late_doc["status"] == "exiting"
        assert r["result"] == "timeout" and flow.prepare_result["result"] == "timeout"
        inst.exit_on_retry = True
        r2 = flow.prepare_to_install(retry_decision="retry")
        assert r2["ok"] is True and r2["result"] == "proceed" and inst.running is False
        assert r2["legacy_close_used"] is False and r2["consent_asked"] is False
        _assert_clean(data, [301])
        app2, data2 = _existing(td, "retry")
        stuck = RunningInstance(pid=302, app_dir=app2, version="1.4.0", protocol="new", response="exiting",
                                waiting=True, final_delay_ticks=4, stuck_after_ack=True)
        flow2 = InstallerFlow(app2, data2, "english", False, "zh-CN", instances=[stuck])
        r3 = flow2.prepare_to_install(retry_decision="retry")
        assert r3["ok"] is False and r3["result"] == "timeout" and r3["attempts"] == 6
        attempts = flow2.close_trace["attempts"]
        assert len(attempts) == 6 and all(a["outcome"] == "timeout" for a in attempts)
        nonces = [a["request_doc"]["nonce"] for a in attempts]
        assert len(set(nonces)) == 6 and old_nonce not in nonces
        assert all(a["request_doc"]["pids"] == [302] for a in attempts)
        _assert_clean(data2, [302])
        return {"timeout_ticks": 180, "late_ack_ignored": True, "retry_attempts": 6, "unique_nonces": len(set(nonces)), "late_ack_cleaned_on_retry": True}


def test_declined_immediate_and_silent():
    """ZH: 有效 declined 立即中止（不需要等 45s），不调用旧版关闭、不复制；静默模式同样立即失败；新协议静默 exiting 可正常继续。 EN: A valid declined aborts immediately (no 45s wait), never calls legacy close or copies; silent mode fails immediately too; a new-protocol silent exiting can proceed."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); rows = []
        for reason in ("recording", "firmware_busy", "save_failed"):
            app, data = _existing(td, "declined_" + reason)
            inst = RunningInstance(pid=401, app_dir=app, version="1.4.0", protocol="new", response="declined", reason=reason,
                                   waiting=True, final_delay_ticks=20)
            flow = InstallerFlow(app, data, instances=[inst])
            r = flow.prepare_to_install(consent=True)
            assert r["ok"] is False and r["result"] == "declined" and r["ticks"] == 20, (reason, r)
            assert r["legacy_close_used"] is False and r["ack"]["status"] == "declined" and r["ack"]["reason"] == reason
            assert r["consent_asked"] is False and not any("legacy_close requested" in e for e in flow.close_events)
            assert any("close_ack status=declined" in e for e in flow.close_events)
            _assert_clean(data, [401])
            for action in (flow.ss_install, flow.copy_payload):
                raised = ""
                try: action()
                except RuntimeError: raised = "RuntimeError"
                assert raised == "RuntimeError"
            assert (app / "ArrayReader.exe").read_bytes() == b"MZ old" and flow.frozen_upgrade is None
            rows.append({"reason": reason, "ticks": r["ticks"]})
        app2, data2 = _existing(td, "silent_declined")
        inst2 = RunningInstance(pid=402, app_dir=app2, version="1.4.0", protocol="new", response="declined", reason="capture_active", final_delay_ticks=8)
        flow2 = InstallerFlow(app2, data2, silent=True, instances=[inst2])
        r2 = flow2.prepare_to_install()
        assert r2["ok"] is False and r2["result"] == "declined" and r2["consent_asked"] is False and r2["legacy_close_used"] is False
        _assert_clean(data2, [402])
        app3, data3 = _existing(td, "silent_ok")
        inst3 = RunningInstance(pid=403, app_dir=app3, version="1.4.0", protocol="new", response="exiting", final_delay_ticks=12, exit_delay_ticks=1)
        flow3 = InstallerFlow(app3, data3, silent=True, instances=[inst3])
        r3 = flow3.prepare_to_install()
        assert r3["ok"] is True and r3["result"] == "exited" and r3["consent_asked"] is False
        _assert_clean(data3, [403])
        return {"declined_cases": rows, "immediate": True, "silent_declined": True, "silent_exiting": True}


def test_version_gate_confirmed_legacy_and_unconfirmed():
    """ZH: 只有版本<=1.3.0 才是 confirmed legacy：交互提醒保存/允许取消，授权后仅非强制 RmShutdown；静默失败不关闭；未知/0/不可解析/>1.3.0 走 UNCONFIRMED，不调用 RmShutdown、不改文件。 EN: Only versions <=1.3.0 are confirmed legacy: interactive save warning/cancel and non-forced RmShutdown after consent; silent fails without closing; unknown/zero/unreadable/>1.3.0 go UNCONFIRMED without RmShutdown or file changes."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); rows = []
        for version in ("1.2.2", "1.3.0", "1.3.0.0", "1.3"):
            assert legacy_version_state(version) == "confirmed_legacy", version
            app, data = _existing(td, "legacy_" + version.replace(".", "_"))
            inst = RunningInstance(pid=501, app_dir=app, version=version, protocol="legacy", closes_on_legacy=True)
            flow = InstallerFlow(app, data, instances=[inst])
            r = flow.prepare_to_install(consent=True)
            assert r["ok"] is True and r["result"] == "legacy_exited" and r["ticks"] == 32, (version, r)
            assert r["consent_asked"] is True and r["legacy_close_used"] is True and inst.running is False
            assert any("legacy_version state=confirmed" in e for e in flow.close_events) and any("legacy_close requested" in e for e in flow.close_events)
            _assert_clean(data, [501])
            rows.append({"version": version, "result": "legacy_exited", "ticks": r["ticks"]})
        app, data = _existing(td, "legacy_cancel")
        inst = RunningInstance(pid=502, app_dir=app, version="1.3.0", protocol="legacy", closes_on_legacy=True)
        flow = InstallerFlow(app, data, instances=[inst])
        rc = flow.prepare_to_install(consent=False)
        assert rc["ok"] is False and rc["result"] == "cancelled_by_user" and rc["consent_asked"] is True and rc["legacy_close_used"] is False and inst.running is True
        assert not any("legacy_close requested" in e for e in flow.close_events) and any("close_consent ok=0" in e for e in flow.close_events)
        _assert_clean(data, [502])
        app, data = _existing(td, "legacy_silent")
        inst = RunningInstance(pid=503, app_dir=app, version="1.2.2", protocol="legacy", closes_on_legacy=True)
        flow = InstallerFlow(app, data, silent=True, instances=[inst])
        rs = flow.prepare_to_install()
        assert rs["ok"] is False and rs["result"] == "silent_legacy_blocked" and rs["consent_asked"] is False and rs["legacy_close_used"] is False and inst.running is True
        assert not any("legacy_close requested" in e for e in flow.close_events) and any("silent_legacy_blocked" in e for e in flow.close_events)
        _assert_clean(data, [503])
        unconfirmed = []
        for version, expected_state in ((None, "unknown"), ("", "unknown"), ("garbage", "unknown"), ("0.0.0.0", "unknown"), ("0.9.0", "unknown"), ("1.3.0.1", "newer"), ("1.4.0", "newer"), ("2.0.0", "newer")):
            assert legacy_version_state(version) == expected_state, (version, legacy_version_state(version))
            app, data = _existing(td, "unconf_" + (str(version) or "none").replace(".", "_"))
            inst = RunningInstance(pid=504, app_dir=app, version=version, protocol="legacy", closes_on_legacy=True)
            flow = InstallerFlow(app, data, instances=[inst])
            r = flow.prepare_to_install(consent=True)
            assert r["ok"] is False and r["result"] == "unconfirmed" and r["ticks"] == 32, (version, r)
            assert r["legacy_close_used"] is False and r["consent_asked"] is False and r["retry_prompt"] is True and inst.running is True
            assert not any("legacy_close requested" in e for e in flow.close_events) and not any("close_consent" in e for e in flow.close_events)
            assert any(("legacy_version state=" + expected_state) in e for e in flow.close_events), (version, flow.close_events)
            assert (app / "ArrayReader.exe").read_bytes() == b"MZ old"
            _assert_clean(data, [504])
            unconfirmed.append({"version": version, "state": expected_state})
        app, data = _existing(td, "unconf_silent")
        inst = RunningInstance(pid=505, app_dir=app, version="1.4.0", protocol="legacy")
        flow = InstallerFlow(app, data, silent=True, instances=[inst])
        r = flow.prepare_to_install()
        assert r["ok"] is False and r["result"] == "unconfirmed" and r["retry_prompt"] is False and r["legacy_close_used"] is False and r["consent_asked"] is False
        _assert_clean(data, [505])
        app, data = _existing(td, "unconf_retry")
        inst = RunningInstance(pid=506, app_dir=app, version="1.4.0", protocol="legacy", exit_on_retry=True)
        flow = InstallerFlow(app, data, instances=[inst])
        rr = flow.prepare_to_install(retry_decision="retry")
        assert rr["ok"] is True and rr["result"] == "proceed" and inst.running is False
        assert not any("legacy_close requested" in e for e in flow.close_events)
        _assert_clean(data, [506])
        return {"confirmed_legacy": rows, "cancel_no_close": True, "silent_legacy_blocked": True, "unconfirmed": unconfirmed, "unconfirmed_retry_proceed": True}


def test_waiting_blocks_legacy_gate_even_for_1_3_0():
    """ZH: 即使目标版本<=1.3.0，只要见到 waiting/exiting 就确认新协议，不再进入旧版判定；只 waiting 不退出则 45s 超时。 EN: Even when the target version is <=1.3.0, seeing waiting/exiting confirms the new protocol and skips the legacy gate; waiting-only without exit times out at 45s."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0)
        app, data = _existing(td, "wait_old_exit")
        inst = RunningInstance(pid=601, app_dir=app, version="1.3.0", protocol="new", response="exiting", waiting=True, final_delay_ticks=40, exit_delay_ticks=2)
        flow = InstallerFlow(app, data, instances=[inst])
        r = flow.prepare_to_install()
        assert r["ok"] is True and r["result"] == "exited" and r["legacy_close_used"] is False and r["consent_asked"] is False
        assert not any("legacy_version" in e for e in flow.close_events) and not any("legacy_close requested" in e for e in flow.close_events)
        _assert_clean(data, [601])
        app, data = _existing(td, "wait_old_only")
        inst = RunningInstance(pid=602, app_dir=app, version="1.3.0", protocol="new", response="ignore", waiting=True)
        flow = InstallerFlow(app, data, instances=[inst])
        r = flow.prepare_to_install()
        assert r["ok"] is False and r["result"] == "timeout" and r["ticks"] == 180 and r["legacy_close_used"] is False
        assert any("close_ack status=waiting" in e for e in flow.close_events) and not any("legacy_version" in e for e in flow.close_events)
        _assert_clean(data, [602])
        return {"waiting_beats_legacy": True, "waiting_only_timeout": True}


def test_multi_pid_per_pid_preference_and_shared_fallback():
    """ZH: 多 PID 同目录：请求列出全部 PID，per-PID ack 优先（共享可能被后写者覆盖）；per-PID 缺失才回退共享且 pid 必须匹配；错 PID 共享 ack 被拒绝并归为 UNCONFIRMED。 EN: Multiple same-folder PIDs: the request lists all PIDs and per-PID acks take priority (shared may be overwritten by the last writer); shared is used only when per-PID is absent and must match the PID; a wrong-PID shared ack is rejected and becomes UNCONFIRMED."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0)
        app, data = _existing(td, "multi")
        i1 = RunningInstance(pid=1001, app_dir=app, version="1.4.0", protocol="new", response="exiting", final_delay_ticks=20, exit_delay_ticks=2)
        i2 = RunningInstance(pid=1002, app_dir=app, version="1.4.0", protocol="new", response="exiting", final_delay_ticks=60, exit_delay_ticks=2)
        flow = InstallerFlow(app, data, instances=[i1, i2])
        r = flow.prepare_to_install()
        assert r["ok"] is True and r["result"] == "exited", r
        assert r["request"]["pid"] == 1001 and r["request"]["pids"] == [1001, 1002]
        att = flow.close_trace["attempts"][0]
        assert att["ack_sources"] == ["per-pid"], att["ack_sources"]
        sources = {(a["pid"], a["source"]) for a in att["observed_acks"]}
        assert (1001, "per-pid") in sources and (1002, "per-pid") in sources, sources
        assert all(src != "shared" for _, src in sources)
        _assert_clean(data, [1001, 1002])
        app, data = _existing(td, "shared_fallback")
        inst = RunningInstance(pid=1003, app_dir=app, version="1.4.0", protocol="new", response="exiting", final_delay_ticks=6, exit_delay_ticks=1, write_per_pid=False, mirror_shared=True)
        flow = InstallerFlow(app, data, instances=[inst])
        r = flow.prepare_to_install()
        assert r["ok"] is True and r["result"] == "exited"
        att = flow.close_trace["attempts"][0]
        assert att["ack_sources"] == ["shared"] and att["observed_acks"][0]["source"] == "shared", att
        _assert_clean(data, [1003])
        app, data = _existing(td, "shared_wrong_pid")
        inst = RunningInstance(pid=1004, app_dir=app, version="1.4.0", protocol="new", response="exiting", final_delay_ticks=6, stuck_after_ack=True, write_per_pid=False, mirror_shared=True, shared_pid_override=9999)
        flow = InstallerFlow(app, data, instances=[inst])
        r = flow.prepare_to_install()
        assert r["ok"] is False and r["result"] == "unconfirmed" and r["ticks"] == 32 and r["legacy_close_used"] is False
        assert flow.close_trace["attempts"][0]["ack_sources"] == [] and flow.close_trace["attempts"][0]["ack"] is None
        _assert_clean(data, [1004])
        return {"multi_pids": [1001, 1002], "per_pid_sources": sorted(sources), "shared_fallback": True, "shared_wrong_pid_rejected": True}


def test_ack_validation_strict_and_cleanup_scope():
    """ZH: 严格校验 schema/kind/nonce/目录/PID/status/reason/acked_utc 与时间顺序；清理覆盖开始/结束的 request、共享与目标 per-PID ack，但不误删其他 PID 文件。 EN: Strictly validate schema/kind/nonce/folder/PID/status/reason/acked_utc and ordering; cleanup covers request/shared/target per-PID acks at start and end without deleting other-PID files."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); app, data = _existing(td, "valid")
        req = build_close_request(app, [2001], "nonce-strict", requested_utc=utc_now_iso())
        assert req["requested_utc"].endswith("Z") and ack_pid_path(data, 2001).name == "update_close_ack.2001.json"
        for status, reason in (("waiting", ""), ("exiting", ""), ("declined", "recording")):
            doc = build_close_ack(app, 2001, "nonce-strict", status, reason, acked_utc=req["requested_utc"])
            assert ack_matches(doc, "nonce-strict", app, req["requested_utc"], [2001])
        base = build_close_ack(app, 2001, "nonce-strict", "exiting", "", acked_utc=req["requested_utc"])
        bad = [
            ("wrong nonce", dict(base, nonce="other")), ("wrong dir", dict(base, target_app_dir="/other")),
            ("wrong pid", dict(base, pid=9999)), ("not target pid", dict(base, pid=2002)),
            ("wrong kind", dict(base, kind="x")), ("wrong schema", dict(base, schema=2)),
            ("bad status", dict(base, status="ready")), ("waiting with reason", dict(base, status="waiting", reason="recording")),
            ("declined no reason", dict(base, status="declined", reason="")), ("declined bad reason", dict(base, status="declined", reason="nope")),
            ("acked before request", dict(base, acked_utc="2020-01-01T00:00:00Z")),
            ("bad timestamp format", dict(base, acked_utc="2020-01-01 00:00:00")),
            ("missing Z", dict(base, acked_utc="2099-01-01T00:00:00")),
        ]
        for label, doc in bad:
            assert not ack_matches(doc, "nonce-strict", app, req["requested_utc"], [2001]), label
        for reason in CLOSE_DECLINE_REASONS:
            assert ack_matches(build_close_ack(app, 2001, "nonce-strict", "declined", reason), "nonce-strict", app, req["requested_utc"], [2001]), reason
        app2, data2 = _existing(td, "cleanup")
        other_pid = 8888
        (data2 / CLOSE_REQUEST_NAME).write_text("stale", encoding="utf-8")
        (data2 / CLOSE_ACK_NAME).write_text("stale", encoding="utf-8")
        ack_pid_path(data2, 3001).write_text(json.dumps(build_close_ack(app2, 3001, "old", "declined", "recording")), encoding="utf-8")
        ack_pid_path(data2, other_pid).write_text("unrelated", encoding="utf-8")
        inst = RunningInstance(pid=3001, app_dir=app2, version="1.4.0", protocol="new", response="exiting", final_delay_ticks=6, exit_delay_ticks=1)
        flow = InstallerFlow(app2, data2, instances=[inst])
        r = flow.prepare_to_install()
        assert r["ok"] is True and r["result"] == "exited"
        att = flow.close_trace["attempts"][0]
        assert att["request_doc"]["nonce"] != "old" and att["request_doc"]["pids"] == [3001]
        assert json.loads(att["request_text"])["requested_utc"] == att["request_doc"]["requested_utc"]
        assert att["ack"]["acked_utc"] >= att["request_doc"]["requested_utc"]
        _assert_clean(data2, [3001])
        assert ack_pid_path(data2, other_pid).exists(), "unrelated per-PID file must not be deleted"
        ack_pid_path(data2, other_pid).unlink()
        return {"bad_cases": [b[0] for b in bad], "allowed_reasons": list(CLOSE_DECLINE_REASONS), "requested_utc_consistent": True, "cleanup_scope": "target PIDs + shared + request; unrelated PID untouched"}


def main():
    """ZH: 运行复修01 等待/协议正式用例并写结果 JSON。 EN: Run rework-01 formal wait/protocol cases and write the result JSON."""
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("delayed_waiting_then_9s_and_30s_exit", test_delayed_waiting_then_9s_and_30s_exit),
                     ("45s_timeout_late_ack_and_retry_new_nonce", test_45s_timeout_late_ack_and_retry_new_nonce),
                     ("declined_immediate_and_silent", test_declined_immediate_and_silent),
                     ("version_gate_confirmed_legacy_and_unconfirmed", test_version_gate_confirmed_legacy_and_unconfirmed),
                     ("waiting_blocks_legacy_gate_even_for_1_3_0", test_waiting_blocks_legacy_gate_even_for_1_3_0),
                     ("multi_pid_per_pid_preference_and_shared_fallback", test_multi_pid_per_pid_preference_and_shared_fallback),
                     ("ack_validation_strict_and_cleanup_scope", test_ack_validation_strict_and_cleanup_scope)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "Python 状态模型按 tick 压缩时间并模拟 app ack；未运行安装器、未操作真实实例/设备；真实 Restart Manager/文件版本/原生等待与协议时序待候选机验收。"}
    (OUT / "rework01_installer_wait_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
