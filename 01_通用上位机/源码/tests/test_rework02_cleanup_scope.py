"""ZH: 复修02 安装器清理身份范围回归：开始前陈旧清理与结束/中止/重试按本轮 nonce 限定；旧清理不误删新请求/新回执，.iss 与状态模型一致。
EN: Rework-02 installer cleanup identity-scope regression: pre-round stale cleanup vs end/abort/retry cleanup limited to this round nonce; old cleanup must not delete new request/acks; .iss and state model stay aligned."""
from __future__ import annotations
import json, sys, tempfile, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修02" / "evidence" / "cleanup"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "installer"))
from installer_state_model import (
    CLOSE_ACK_NAME, CLOSE_REQUEST_NAME, InstallerFlow, RunningInstance, ack_pid_path,
    build_close_ack, build_close_request, utc_now_iso,
)
RES = {}

def case(name, fn):
    t0 = __import__("time").perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(__import__("time").perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(__import__("time").perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-3000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
    return RES[name]["passed"]

def _existing(td, name):
    app = td / name; app.mkdir(parents=True, exist_ok=True); (app / "ArrayReader.exe").write_bytes(b"MZ old")
    data = td / ("data_" + name); data.mkdir(parents=True, exist_ok=True)
    return app, data

def test_state_model_cleanup_round_identity():
    with tempfile.TemporaryDirectory(prefix="rw02_cleanup_") as t0:
        td = Path(t0); app, data = _existing(td, "scope")
        flow = InstallerFlow(app, data, instances=[])
        old_nonce = "old-round-0001"; new_nonce = "new-round-0002"
        old_pid, new_pid, unrelated_pid = 3001, 4002, 8888
        old_req = build_close_request(app, [old_pid], old_nonce, requested_utc=utc_now_iso())
        new_req = build_close_request(app, [new_pid], new_nonce, requested_utc=utc_now_iso())
        # ZH: 新请求、新共享回执、新 per-PID 回执已存在；用旧轮 nonce 清理不得删除它们。 EN: A new request, new shared ack and new per-PID ack already exist; old-round cleanup must preserve them.
        (data / CLOSE_REQUEST_NAME).write_text(json.dumps(new_req), encoding="utf-8")
        (data / CLOSE_ACK_NAME).write_text(json.dumps(build_close_ack(app, new_pid, new_nonce, "waiting", "")), encoding="utf-8")
        ack_pid_path(data, new_pid).write_text(json.dumps(build_close_ack(app, new_pid, new_nonce, "waiting", "")), encoding="utf-8")
        ack_pid_path(data, old_pid).write_text(json.dumps(build_close_ack(app, old_pid, old_nonce, "waiting", "")), encoding="utf-8")
        ack_pid_path(data, unrelated_pid).write_text("unrelated", encoding="utf-8")
        removed = flow._cleanup_close_files([old_pid, new_pid], round_nonce=old_nonce)
        assert [Path(x).name for x in removed] == [f"update_close_ack.{old_pid}.json"], removed
        assert (data / CLOSE_REQUEST_NAME).read_text(encoding="utf-8") == json.dumps(new_req), "new request deleted by old cleanup"
        assert json.loads((data / CLOSE_ACK_NAME).read_text(encoding="utf-8"))["nonce"] == new_nonce, "new shared ack deleted by old cleanup"
        assert ack_pid_path(data, new_pid).exists(), "new per-PID ack deleted by old cleanup"
        assert not ack_pid_path(data, old_pid).exists(), "old per-PID ack not cleaned"
        assert ack_pid_path(data, unrelated_pid).read_text(encoding="utf-8") == "unrelated"
        # ZH: 本轮文件全部属于旧 nonce 时全部清理；非本轮/其他 PID 文件保留；无 nonce 的开始前清理仍清陈旧残留。 EN: When all round files belong to the old nonce they are removed; non-round/other-PID files stay; pre-round cleanup without nonce still clears stale leftovers.
        (data / CLOSE_REQUEST_NAME).write_text(json.dumps(old_req), encoding="utf-8")
        (data / CLOSE_ACK_NAME).write_text(json.dumps(build_close_ack(app, old_pid, old_nonce, "exiting", "")), encoding="utf-8")
        ack_pid_path(data, old_pid).write_text(json.dumps(build_close_ack(app, old_pid, old_nonce, "exiting", "")), encoding="utf-8")
        removed = flow._cleanup_close_files([old_pid, new_pid], round_nonce=old_nonce)
        assert len(removed) == 3, removed
        assert not (data / CLOSE_REQUEST_NAME).exists() and not (data / CLOSE_ACK_NAME).exists() and not ack_pid_path(data, old_pid).exists()
        assert ack_pid_path(data, new_pid).exists() and ack_pid_path(data, unrelated_pid).exists()
        removed = flow._cleanup_close_files([unrelated_pid], round_nonce=None)
        assert any(Path(x).name == f"update_close_ack.{unrelated_pid}.json" for x in removed), removed
        assert not ack_pid_path(data, unrelated_pid).exists() and ack_pid_path(data, new_pid).exists()
        return {"old_round_removed": 3, "new_round_preserved": True, "unrelated_preserved_under_scoped": True, "unscoped_stale_cleanup": True}

def test_inno_installer_uses_round_scoped_cleanup():
    src = SRC / "installer"; iss = (src / "ArrayReader.iss").read_text(encoding="utf-8")
    def fn(name):
        marker = "function " + name + "("
        i = iss.find(marker)
        assert i >= 0, "missing " + name
        j = iss.find("\nend;", i)
        return iss[i:j + 5]
    match_fn = fn("FileRoundNonceMatches"); round_fn = fn("CleanupCloseRound")
    assert "JsonStringField(Text, 'nonce', FileNonce)" in match_fn and "Result := (FileNonce = RoundNonce);" in match_fn
    assert "CleanupCloseRound(var Pids: TProcessIdList; const RoundNonce: String): Boolean;" in iss
    for token in ("CLOSE_REQUEST_NAME", "CLOSE_ACK_NAME", "PerPidAckPath(DataDir, Pids[I])", "FileRoundNonceMatches(P, RoundNonce)", "DeleteFile(P)"):
        assert token in round_fn, token
    protocol = iss[iss.find("procedure TryCloseViaProtocol("):iss.find("function PrepareToInstall(")]
    after_write = protocol[protocol.find("Log('AR: close_request written');"):]
    assert "CleanupCloseRound(Pids, Nonce);" in after_write and "CleanupCloseFiles(Pids);" not in after_write, "protocol end cleanup not round-scoped"
    prepare = iss[iss.find("function PrepareToInstall("):iss.find("procedure DesktopCheckClick(")]
    after_try = prepare[prepare.find("TryCloseViaProtocol(TargetDir, Nonce, RequestedUtc, Pids, Outcome, Detail, ErrorCode);"):]
    assert "CleanupCloseRound(Pids, Nonce);" in after_try and "CleanupCloseFiles(Pids);" not in after_try, "prepare end cleanup not round-scoped"
    before_try = prepare[:prepare.find("TryCloseViaProtocol(TargetDir, Nonce, RequestedUtc, Pids, Outcome, Detail, ErrorCode);")]
    assert "CleanupCloseFiles(Pids);" in before_try, "pre-round stale cleanup should remain"
    readme = (src / "README.md").read_text(encoding="utf-8"); langs = json.loads((src / "languages.json").read_text(encoding="utf-8"))
    assert "CleanupCloseRound" in readme and "复修02" in readme and "残余窗口" in readme
    assert "round-identity-scoped cleanup" in langs["close_protocol"]["late_ack_policy"] and "residual" in langs["close_protocol"]["late_ack_policy"]
    return {"inno_round_scoped": True, "start_stale_cleanup_kept": True, "readme_languages_aligned": True}

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("state_model_cleanup_round_identity", test_state_model_cleanup_round_identity),
                     ("inno_installer_uses_round_scoped_cleanup", test_inno_installer_uses_round_scoped_cleanup)):
        case(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "清理范围回归结果.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
