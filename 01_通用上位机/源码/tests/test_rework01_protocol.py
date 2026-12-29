"""ZH: 复修01 close request/ack 协议正式回归：waiting 即时应答、per-PID 回执互不覆盖、共享镜像回退、字段/新鲜度/PID 校验、多 PID 与迟到确认边界。
EN: Rework 01 formal close request/ack regression: immediate waiting, per-PID acks isolated from shared-mirror overwrites, shared fallback, field/freshness/PID validation, multi-PID and late-ack boundaries."""
from __future__ import annotations
import json, os, sys, tempfile, threading, time, traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent; SRC = HERE.parent; ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修01" / "protocol" / "evidence"
sys.path.insert(0, str(SRC))
from arrayreader import update_handoff as H

RES = {}

def case(name, fn):
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3), "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-4000:]}
        print("FAIL", name, RES[name]["error"], flush=True)
    return RES[name]["passed"]

def expect_code(fn, code):
    try:
        fn()
    except H.HandoffError as exc:
        assert exc.code == code, (exc.code, code, str(exc))
        return exc.code
    raise AssertionError("expected HandoffError %s" % code)

def write_doc(path, doc):
    Path(path).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="rework01_proto_") as td:
        tmp = Path(td)
        app_dir = tmp / "appdata"; app_dir.mkdir()
        target = tmp / "Target Dir" / "ArrayReader"; target.mkdir(parents=True)
        tstr = str(target)
        base_dt = datetime(2026, 6, 1, 0, 0, 0, tzinfo=timezone.utc)
        def at(sec): return base_dt + timedelta(seconds=sec)
        shared = {"app_dir": str(app_dir), "target_app_dir": tstr}

        def waiting_immediate_and_files():
            req = H.write_close_request(pid=1234, pids=[1234, 5678], nonce="proto-wait-01", requested_utc="2026-06-01T00:00:00Z", **shared)
            got = H.read_close_request(pid=1234, target_app_dir=tstr, now=at(2), max_age_seconds=8.0, app_dir=str(app_dir))
            assert got and got["nonce"] == "proto-wait-01" and got["pids"] == [1234, 5678], got
            ack = H.ack_close_request(got, "waiting", pid=1234, acked_utc="2026-06-01T00:00:01Z", app_dir=str(app_dir))
            assert ack["status"] == "waiting" and ack["reason"] == "" and ack["pid"] == 1234, ack
            assert ack["requested_utc"] == "2026-06-01T00:00:00Z" and ack["pids"] == [1234, 5678], ack
            own = Path(H.close_ack_path(str(app_dir), 1234)); mirror = Path(H.close_ack_path(str(app_dir)))
            assert own.is_file() and mirror.is_file() and own.name == "update_close_ack.1234.json", (own, mirror)
            own_doc = json.loads(own.read_text(encoding="utf-8")); mirror_doc = json.loads(mirror.read_text(encoding="utf-8"))
            assert own_doc == mirror_doc == ack and own.read_bytes()[:3] != b"\xef\xbb\xbf", (own_doc, mirror_doc)
            # Handled once acknowledged; this instance must not handle the same nonce twice. | ZH: 已确认后不再重复处理同一 nonce。
            assert H.read_close_request(pid=1234, target_app_dir=tstr, now=at(3), max_age_seconds=8.0, app_dir=str(app_dir)) is None
            # Other target PID has not acknowledged yet and still sees its request. | ZH: 另一目标 PID 尚未确认，仍能看到自己的请求。
            assert H.read_close_request(pid=5678, target_app_dir=tstr, now=at(3), max_age_seconds=8.0, app_dir=str(app_dir))["nonce"] == "proto-wait-01"
            assert H.read_close_ack(app_dir=str(app_dir), target_app_dir=tstr, nonce="proto-wait-01", pid=1234, now=at(3))["status"] == "waiting"
            assert H.read_close_ack(app_dir=str(app_dir), target_app_dir=tstr, nonce="proto-wait-01", pid=5678, now=at(3)) is None
            return {"waiting_ack_written": True, "per_pid_file": own.name, "shared_mirror": True, "read_after_waiting": False}
        assert case("waiting_immediate_and_files", waiting_immediate_and_files)

        def per_pid_isolation_under_shared_overwrite():
            H.write_close_request(pid=1234, pids=[1234, 5678], nonce="multi-per-pid", requested_utc="2026-06-01T00:10:00Z", **shared)
            req = H.read_close_request(pid=1234, target_app_dir=tstr, now=at(602), max_age_seconds=300.0, app_dir=str(app_dir))
            H.ack_close_request(req, "waiting", pid=1234, acked_utc="2026-06-01T00:10:01Z", app_dir=str(app_dir))
            req2 = H.read_close_request(pid=5678, target_app_dir=tstr, now=at(602), max_age_seconds=300.0, app_dir=str(app_dir))
            ack2 = H.ack_close_request(req2, "declined", "recording", pid=5678, acked_utc="2026-06-01T00:10:02Z", app_dir=str(app_dir))
            # 5678 wrote last, so the shared mirror now belongs to 5678; 1234 per-PID waiting must survive. | ZH: 5678 最后写入共享镜像；1234 的专属 waiting 必须保留。
            mirror = json.loads(Path(H.close_ack_path(str(app_dir))).read_text(encoding="utf-8"))
            assert mirror["pid"] == 5678 and ack2["status"] == "declined", mirror
            a1234 = H.read_close_ack(app_dir=str(app_dir), target_app_dir=tstr, nonce="multi-per-pid", pid=1234, now=at(603))
            a5678 = H.read_close_ack(app_dir=str(app_dir), target_app_dir=tstr, nonce="multi-per-pid", pid=5678, now=at(603))
            assert a1234["pid"] == 1234 and a1234["status"] == "waiting", a1234
            assert a5678["pid"] == 5678 and a5678["status"] == "declined" and a5678["reason"] == "recording", a5678
            all_acks = H.read_close_acks(app_dir=str(app_dir), target_app_dir=tstr, nonce="multi-per-pid", pids=[1234, 5678], now=at(603))
            assert set(all_acks) == {1234, 5678} and all_acks[1234]["status"] == "waiting" and all_acks[5678]["status"] == "declined", all_acks
            final_only = H.read_close_acks(app_dir=str(app_dir), target_app_dir=tstr, nonce="multi-per-pid", pids=[1234, 5678], now=at(603), include_waiting=False)
            assert set(final_only) == {5678}, final_only
            # 1234 finishes; sharing the mirror again must not erase 5678 per-PID declined. | ZH: 1234 随后收尾覆盖共享镜像，不得抹去 5678 的专属 declined。
            req = H.write_close_request(pid=1234, pids=[1234, 5678], nonce="multi-per-pid-2", requested_utc="2026-06-01T00:11:00Z", **shared)
            got = H.read_close_request(pid=1234, target_app_dir=tstr, now=at(662), max_age_seconds=300.0, app_dir=str(app_dir))
            H.ack_close_request(got, "exiting", pid=1234, acked_utc="2026-06-01T00:11:01Z", app_dir=str(app_dir))
            assert H.read_close_ack(app_dir=str(app_dir), target_app_dir=tstr, nonce="multi-per-pid-2", pid=5678, now=at(663)) is None
            # Another instance overwriting the shared mirror must not suppress this instance's own request. | ZH: 其他实例覆盖共享镜像不得抑制本实例的请求。
            H.write_close_request(pid=1234, pids=[1234, 5678], nonce="multi-other-suppress", requested_utc="2026-06-01T00:12:00Z", **shared)
            got_other = H.read_close_request(pid=5678, target_app_dir=tstr, now=at(722), max_age_seconds=300.0, app_dir=str(app_dir))
            H.ack_close_request(got_other, "waiting", pid=5678, acked_utc="2026-06-01T00:12:01Z", app_dir=str(app_dir))
            assert json.loads(Path(H.close_ack_path(str(app_dir))).read_text(encoding="utf-8"))["pid"] == 5678
            assert H.read_close_request(pid=1234, target_app_dir=tstr, now=at(723), max_age_seconds=300.0, app_dir=str(app_dir))["nonce"] == "multi-other-suppress"
            assert H.read_close_request(pid=5678, target_app_dir=tstr, now=at(723), max_age_seconds=300.0, app_dir=str(app_dir)) is None
            return {"per_pid_priority": True, "shared_overwrite_isolated": True, "mirror_owner": mirror["pid"], "final_only": sorted(final_only)}
        assert case("per_pid_isolation_under_shared_overwrite", per_pid_isolation_under_shared_overwrite)

        def shared_mirror_fallback_only_for_matching_pid():
            d = tmp / "fallback"; d.mkdir()
            H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fallback01", status="exiting", pid=7001, acked_utc="2026-06-01T00:20:01Z", requested_utc="2026-06-01T00:20:00Z")
            Path(H.close_ack_path(str(d), 7001)).unlink()
            a = H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fallback01", pid=7001, now=at(1202))
            assert a and a["pid"] == 7001 and a["status"] == "exiting", a
            assert H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fallback01", pid=7002, now=at(1202)) is None
            acks = H.read_close_acks(app_dir=str(d), target_app_dir=tstr, nonce="fallback01", pids=[7002], now=at(1202))
            assert acks == {}, acks
            return {"mirror_fallback_matching_pid": True, "mirror_other_pid_rejected": True}
        assert case("shared_mirror_fallback_only_for_matching_pid", shared_mirror_fallback_only_for_matching_pid)

        def freshness_nonce_target_pid_and_time_validation():
            d = tmp / "validate"; d.mkdir()
            H.write_close_request(app_dir=str(d), target_app_dir=tstr, pid=8100, nonce="fresh01", requested_utc="2026-06-01T00:30:00Z")
            assert H.read_close_request(app_dir=str(d), target_app_dir=tstr, pid=8100, now=at(1807.5), max_age_seconds=8.0)["nonce"] == "fresh01"
            assert H.read_close_request(app_dir=str(d), target_app_dir=tstr, pid=8100, now=at(1808.5), max_age_seconds=8.0) is None
            assert H.read_close_request(app_dir=str(d), target_app_dir=str(tmp / "Elsewhere"), pid=8100, now=at(1802), max_age_seconds=8.0) is None
            assert H.read_close_request(app_dir=str(d), target_app_dir=tstr, pid=8101, now=at(1802), max_age_seconds=8.0) is None
            ack = H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fresh01", status="waiting", pid=8100, acked_utc="2026-06-01T00:30:01Z", requested_utc="2026-06-01T00:30:00Z")
            own_path = Path(H.close_ack_path(str(d), 8100))
            base = json.loads(own_path.read_text(encoding="utf-8"))
            assert H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fresh01", pid=8100, now=at(1802))["status"] == "waiting"
            assert H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="other", pid=8100, now=at(1802)) is None
            assert H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fresh01", pid=8100, now=at(1802), requested_utc="2026-06-01T00:30:05Z") is None
            assert H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fresh01", pid=8100, now=at(1802), pids=[8100])["status"] == "waiting"
            assert H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fresh01", now=at(1802), pids=[9999]) is None
            variants = {
                "wrong_kind": dict(base, kind="arrayreader.update.close"),
                "wrong_schema": dict(base, schema=2),
                "wrong_nonce": dict(base, nonce="different"),
                "wrong_target": dict(base, target_app_dir=str(tmp / "Other Target")),
                "pid_as_string": dict(base, pid="8100"),
                "waiting_with_reason": dict(base, reason="recording"),
                "declined_without_reason": dict(base, status="declined", reason=""),
                "exiting_with_reason": dict(base, status="exiting", reason="recording"),
                "bad_status": dict(base, status="done"),
                "bad_acked_utc": dict(base, acked_utc="not-a-time"),
                "stale_acked_utc": dict(base, acked_utc="2026-06-01T00:20:00Z", requested_utc="2026-06-01T00:20:00Z"),
                "before_request": dict(base, requested_utc="2026-06-01T00:30:00Z", acked_utc="2026-06-01T00:29:59Z"),
                "mismatched_requested_utc": dict(base, requested_utc="2026-06-01T00:30:05Z", acked_utc="2026-06-01T00:30:06Z"),
                "requested_utc_invalid": dict(base, requested_utc="bad", acked_utc="2026-06-01T00:30:01Z"),
            }
            rejected = {}
            for name, doc in variants.items():
                write_doc(own_path, doc); write_doc(H.close_ack_path(str(d)), doc)
                now = at(1802) if name != "stale_acked_utc" else at(2600)
                res = H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fresh01", pid=8100, now=now,
                                       requested_utc="2026-06-01T00:30:00Z")
                rejected[name] = res is None
                assert res is None, (name, res)
            # Wrong PID inside the per-PID file must not be accepted, nor may it fall through to a shared ack with another PID. | ZH: 专属文件内 PID 错误必须拒绝，也不得回退到其他 PID 的共享回执。
            wrong_pid_doc = dict(base, pid=8101, status="exiting")
            write_doc(own_path, wrong_pid_doc); write_doc(H.close_ack_path(str(d)), wrong_pid_doc)
            rejected["wrong_ack_pid"] = H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="fresh01", pid=8100, now=at(1802)) is None
            assert rejected["wrong_ack_pid"]
            return {"fresh_8s_cutoff": True, "rejected": rejected}
        assert case("freshness_nonce_target_pid_and_time_validation", freshness_nonce_target_pid_and_time_validation)

        def write_ack_validation_errors():
            d = tmp / "errors"; d.mkdir()
            codes = {}
            codes["waiting_with_reason"] = expect_code(lambda: H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="e1", status="waiting", reason="x", pid=9001), "bad_close_ack")
            codes["exiting_with_reason"] = expect_code(lambda: H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="e1", status="exiting", reason="x", pid=9001), "bad_close_ack")
            codes["declined_without_reason"] = expect_code(lambda: H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="e1", status="declined", reason="", pid=9001), "bad_close_ack")
            codes["bad_status"] = expect_code(lambda: H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="e1", status="done", pid=9001), "bad_close_ack")
            codes["long_reason"] = expect_code(lambda: H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="e1", status="declined", reason="x" * 201, pid=9001), "bad_close_ack")
            codes["pid_zero"] = expect_code(lambda: H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="e1", status="exiting", pid=0), "bad_close_ack")
            codes["pid_bool"] = expect_code(lambda: H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="e1", status="exiting", pid=True), "bad_close_ack")
            codes["bad_requested_utc"] = expect_code(lambda: H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="e1", status="exiting", pid=9001, requested_utc="bad"), "bad_close_ack")
            codes["bad_pids"] = expect_code(lambda: H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="e1", status="exiting", pid=9001, pids=[1, "x"]), "bad_close_ack")
            return {"codes": codes}
        assert case("write_ack_validation_errors", write_ack_validation_errors)

        def wait_helper_waiting_final_timeout_and_late():
            d = tmp / "waiter"; d.mkdir()
            real = datetime.now(timezone.utc).replace(microsecond=0)
            def ts(sec):
                return (real + timedelta(seconds=sec)).strftime("%Y-%m-%dT%H:%M:%SZ")
            # waiting alone must time out for final-only waiters but be visible to include_waiting. | ZH: 仅 waiting 对默认只等最终状态者应超时，但 include_waiting 应可见。
            req_ts = ts(-2)
            H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="waiting-only", status="waiting", pid=9200, acked_utc=ts(-1), requested_utc=req_ts)
            t0 = time.monotonic()
            assert H.wait_for_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="waiting-only", pids=[9200], timeout=0.25, poll=0.05, requested_utc=req_ts) is None
            assert time.monotonic() - t0 < 1.0
            seen = H.wait_for_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="waiting-only", pids=[9200], timeout=0.25, poll=0.05, include_waiting=True, requested_utc=req_ts)
            assert seen and seen["status"] == "waiting", seen
            # delayed final after waiting: a second ack replaces per-PID waiting and is returned by a final-only waiter. | ZH: waiting 后延迟最终确认：新回执替换专属 waiting，并由只等最终状态者返回。
            H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="waiting-only", status="exiting", pid=9200, acked_utc=ts(0), requested_utc=req_ts)
            final = H.wait_for_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="waiting-only", pids=[9200], timeout=0.25, poll=0.05, requested_utc=req_ts)
            assert final and final["status"] == "exiting", final
            # multi-PID priority: declined beats exiting/waiting. | ZH: 多 PID 优先级：declined 高于 exiting/waiting。
            mreq = ts(-2)
            H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="multi-prio", status="waiting", pid=9301, acked_utc=ts(-1), requested_utc=mreq)
            H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="multi-prio", status="exiting", pid=9302, acked_utc=ts(0), requested_utc=mreq)
            H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="multi-prio", status="declined", reason="save_failed", pid=9303, acked_utc=ts(0), requested_utc=mreq)
            prio = H.wait_for_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="multi-prio", pids=[9301, 9302, 9303], timeout=0.25, poll=0.05, requested_utc=mreq)
            assert prio and prio["status"] == "declined" and prio["pid"] == 9303, prio
            # timeout then late ack: helper already returned None; late ack does not retroactively become the result. | ZH: 超时后迟到回执：辅助函数已返回 None，迟到回执不得回溯改变结果。
            late_out = {}
            lreq = ts(-5)
            def later():
                time.sleep(0.35)
                H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="late-ack", status="exiting", pid=9400, requested_utc=lreq)
            th = threading.Thread(target=later, daemon=True); th.start()
            late_out["timeout_result"] = H.wait_for_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="late-ack", pids=[9400], timeout=0.2, poll=0.05, requested_utc=lreq)
            th.join(2)
            assert late_out["timeout_result"] is None
            late_out["late_ack_visible_afterwards"] = (H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="late-ack", pid=9400, requested_utc=lreq) or {}).get("status")
            assert late_out["late_ack_visible_afterwards"] == "exiting"
            # Old nonce ack must not satisfy a new request. | ZH: 旧 nonce 回执不得满足新请求。
            H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="old-nonce", status="exiting", pid=9500, acked_utc=ts(0), requested_utc=ts(-1))
            assert H.wait_for_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="new-nonce", pids=[9500], timeout=0.2, poll=0.05) is None
            return dict(multi_pid_priority="declined>exiting>waiting", timeout_returns_none=True, late_ack=late_out)
        assert case("wait_helper_waiting_final_timeout_and_late", wait_helper_waiting_final_timeout_and_late)

        def shared_backward_compatible_read_and_wait():
            d = tmp / "compat"; d.mkdir()
            H.write_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="compat01", status="exiting", pid=9600)
            a = H.read_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="compat01")
            assert a and a["pid"] == 9600 and a["status"] == "exiting", a
            acks = H.read_close_acks(app_dir=str(d), target_app_dir=tstr, nonce="compat01")
            assert set(acks) == {9600} and acks[9600]["status"] == "exiting", acks
            waited = H.wait_for_close_ack(app_dir=str(d), target_app_dir=tstr, nonce="compat01", timeout=0.2, poll=0.05)
            assert waited and waited["status"] == "exiting", waited
            return {"shared_only_read": True, "discovered_per_pid": list(acks)}
        assert case("shared_backward_compatible_read_and_wait", shared_backward_compatible_read_and_wait)

    out = {"ok": all(v["passed"] for v in RES.values()), "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES}
    (OUT / "协议回归结果.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": out["ok"], "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if out["ok"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
