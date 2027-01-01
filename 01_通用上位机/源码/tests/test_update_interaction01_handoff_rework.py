"""ZH: 更新与交互修正01 / A_返修02 · P0-1 并发发布同步屏障回归。
EN: Update & Interaction 01 / A rework 02 · P0-1 publication-window barrier regression.

范围：用独立 Python 进程和文件屏障卡在第一方的不同发布阶段（未写锁、锁已写未发布 config/state、
状态已写未启动、启动失败、启动确认、上一代终态尚在），验证同计划只创建一次任务、等待方只复用或收到明确失败；
并检验不同目标、持久损坏、异主、权限不足、PID 复用、晚写与 GUI 事件循环响应。
全部使用临时隔离目录；fake spawn 不创建安装进程；不运行真实安装器、不联网、不读写真实用户缓存/配置。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
WORKER_MODE = "--barrier-worker" in sys.argv
EVIDENCE = ROOT / "08_验证" / "待复验" / "更新与交互修正01" / "A_返修04" / "evidence" / "barrier"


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


# ---------------------------------------------------------------------------
# Worker (independent process) mode
# ---------------------------------------------------------------------------
def _worker_main():
    idx = sys.argv.index("--barrier-worker")
    spec = json.loads(sys.argv[idx + 1])
    sys.path.insert(0, str(SRC))
    from arrayreader import update_handoff as H
    from arrayreader import update_launcher as L

    plan = _read_json(spec["plan_path"])
    cache = spec["cache_dir"]
    state_dir = spec["state_dir"]
    app_dir = spec["app_dir"]
    mode = spec["mode"]
    role = spec.get("role", "first")
    ready_file = spec.get("ready_file")
    release_file = spec.get("release_file")
    finish_file = spec.get("finish_file")
    result_file = spec.get("result_file")
    paths = L.handoff_paths(state_dir=state_dir)
    spawn_calls = []
    signaled = [False]

    def barrier():
        if signaled[0]:
            return
        signaled[0] = True
        if ready_file:
            _atomic_json(ready_file, {"pid": os.getpid(), "mode": mode, "at": time.time()})
        if release_file:
            end = time.monotonic() + float(spec.get("barrier_timeout", 30.0))
            while time.monotonic() < end:
                if Path(release_file).is_file():
                    return
                time.sleep(0.01)
            raise RuntimeError("barrier timed out waiting for release: " + str(release_file))

    def wait_finish():
        if not finish_file:
            return
        end = time.monotonic() + 20.0
        while time.monotonic() < end:
            if Path(finish_file).is_file():
                return
            time.sleep(0.01)

    class _FakeProc:
        def __init__(self, pid):
            self.pid = pid

    def ok_spawn(argv):
        spawn_calls.append(list(argv))
        return _FakeProc(os.getpid())

    def barrier_spawn(argv):
        spawn_calls.append(list(argv))
        barrier()
        if mode == "spawn_fail":
            raise OSError("barrier-injected spawn failure (no process created)")
        return _FakeProc(os.getpid())

    def forbidden_spawn(argv):
        spawn_calls.append(list(argv))
        raise RuntimeError("waiter must never spawn in this scenario")

    result = {"role": role, "mode": mode, "pid": os.getpid(), "state_dir": str(state_dir),
              "app_dir": str(app_dir), "spawn_count": 0, "started": False, "duplicate": False,
              "outcome": "", "error_code": "", "error": "", "ok": False}

    if mode == "hold_only":
        mutex_name = L._handoff_mutex_name(paths)
        handle, created, err, denied = L._create_named_mutex(mutex_name)
        result.update({"ok": bool(handle and created), "held": bool(handle), "created": bool(created),
                       "denied": bool(denied), "mutex_error": str(err or "")})
        try:
            if handle and created:
                barrier()
                if release_file:
                    end = time.monotonic() + 30.0
                    while time.monotonic() < end:
                        if Path(release_file).is_file():
                            break
                        time.sleep(0.01)
        finally:
            if handle:
                try:
                    L._close_named_mutex(handle)
                except Exception:
                    pass
        if result_file:
            _atomic_json(result_file, result)
        print(json.dumps(result, ensure_ascii=True), flush=True)
        return 0

    if role == "waiter":
        spawn = forbidden_spawn
        confirm_timeout = 0.0
        mutex_probe = (lambda _n: None) if spec.get("mutex_probe") == "denied" else None
    else:
        confirm_timeout = float(spec.get("confirm_timeout", 0.0))
        mutex_probe = None
        if mode in ("before_spawn", "spawn_fail"):
            spawn = barrier_spawn
        else:
            spawn = ok_spawn
        if mode == "before_lock":
            orig_acquire = L._acquire_launch_lock

            def wrapped_acquire(*a, **k):
                barrier()
                return orig_acquire(*a, **k)

            L._acquire_launch_lock = wrapped_acquire
        elif mode in ("before_config", "before_state"):
            orig_write = L._atomic_write_json
            target = os.path.normcase(os.path.abspath(str(paths["config" if mode == "before_config" else "state"])))

            def wrapped_write(path, obj, *a, **k):
                try:
                    hit = os.path.normcase(os.path.abspath(str(path))) == target
                except Exception:
                    hit = False
                if hit:
                    barrier()
                return orig_write(path, obj, *a, **k)

            L._atomic_write_json = wrapped_write
        elif mode in ("before_confirm", "confirm_fail"):
            def fake_confirm(paths_, proc, confirm_timeout_, plan_, pid_, log_path_, notify_fn_):
                barrier()
                st = dict(H._read_json(paths_["state"]) or {})
                if mode == "confirm_fail":
                    st.update({"status": "failed", "code": "launcher_confirm_failed",
                               "message": "barrier-injected confirmation failure", "updated_utc": L._utc_now_text()})
                    L._atomic_write_json(paths_["state"], st)
                    raise L._failure_error("barrier-injected confirmation failure", "launcher_failed", paths_, plan_, log_path_, notify_fn_)
                st.update({"status": "waiting", "launcher_pid": getattr(proc, "pid", None),
                           "monitor_pid": getattr(proc, "pid", None),
                           "message": "monitor confirmed waiting (barrier substitute)",
                           "updated_utc": L._utc_now_text()})
                L._atomic_write_json(paths_["state"], st)
                return st

            L._confirm_launcher_started = fake_confirm

    started_wall = time.time()
    t0 = time.monotonic()
    try:
        res = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn,
                                      notify=lambda _t, _m: None, timeout=float(spec.get("timeout", 10.0)),
                                      state_dir=state_dir, app_dir=app_dir, confirm_timeout=confirm_timeout,
                                      mutex_probe=mutex_probe)
        result.update({"ok": True, "started": bool(res.get("started")), "duplicate": bool(res.get("duplicate")),
                       "outcome": str(res.get("outcome") or ""), "exit_allowed": res.get("exit_allowed"),
                       "already_started": res.get("already_started"), "status": str(res.get("status") or ""),
                       "launcher_pid": res.get("launcher_pid"),
                       "result": {k: res.get(k) for k in ("ok", "started", "duplicate", "already_started", "outcome",
                                                          "reused", "preparing", "exit_allowed", "status", "stage",
                                                          "launcher_pid", "waited_seconds")}})
    except H.HandoffError as exc:
        insp = getattr(exc, "inspection", None) or {}
        result.update({"ok": False, "error_type": "HandoffError", "error_code": str(exc.code),
                       "error": str(exc), "inspection_state": str(insp.get("state") or ""),
                       "inspection_code": str(insp.get("code") or ""),
                       "previous_code": str(getattr(exc, "previous_code", "") or "")})
    except Exception as exc:
        result.update({"ok": False, "error_type": type(exc).__name__, "error_code": type(exc).__name__,
                       "error": str(exc)})
    result["spawn_count"] = len(spawn_calls)
    result["elapsed"] = round(time.monotonic() - t0, 3)
    result["started_wall"] = started_wall
    result["finished_wall"] = time.time()
    if result_file:
        _atomic_json(result_file, result)
    if role != "waiter":
        wait_finish()
    print(json.dumps(result, ensure_ascii=True), flush=True)
    return 0


if WORKER_MODE:
    try:
        raise SystemExit(_worker_main())
    except SystemExit:
        raise
    except Exception as _exc:
        print(json.dumps({"ok": False, "error_type": type(_exc).__name__, "error": str(_exc),
                          "trace": traceback.format_exc()[-2000:]}, ensure_ascii=True), flush=True)
        raise SystemExit(1)


# ---------------------------------------------------------------------------
# Parent orchestration (imports the existing handoff harness only after worker guard)
# ---------------------------------------------------------------------------
import importlib.util  # noqa: E402

spec0 = importlib.util.spec_from_file_location("ar_handoff_base_for_rework", SRC / "tests" / "test_update_interaction01_handoff.py")
BASE = importlib.util.module_from_spec(spec0)
spec0.loader.exec_module(BASE)
from arrayreader import update_handoff as H  # noqa: E402
from arrayreader import update_launcher as L  # noqa: E402

ISOLATION_ROOT = BASE.ISOLATION_ROOT
WORK = ISOLATION_ROOT / "work" / "rework_barrier"
WORK.mkdir(parents=True, exist_ok=True)
BASE._prepare_standin()


def _start_worker(spec, cwd=None):
    argv = [sys.executable, "-B", str(Path(__file__).resolve()), "--barrier-worker",
            json.dumps(spec, ensure_ascii=True, sort_keys=True)]
    return subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", errors="replace", cwd=str(cwd or (ISOLATION_ROOT / "temp")),
                            env=os.environ.copy())


def _finish_worker(p, timeout=30):
    try:
        out, err = p.communicate(timeout=timeout)
    except Exception:
        p.kill()
        out, err = p.communicate()
        raise
    lines = [ln for ln in (out or "").splitlines() if ln.strip()]
    data = {}
    if lines:
        try:
            data = json.loads(lines[-1])
        except Exception:
            data = {"raw_tail": (out or "")[-1200:]}
    if err and not data:
        data = {"stderr_tail": err[-1200:]}
    return data, out, err


def _prepopulate_ended(sd, app_s, plan):
    paths = L.handoff_paths(state_dir=sd)
    dead = BASE._dead_pids(2)
    old = BASE._utc_minus(4 * 3600)
    token = "e" * 32
    mutex = L._handoff_mutex_name(paths)
    lock = BASE._make_lock_doc(paths, plan["identity"], schema=2, token=token, mutex_name=mutex,
                               app_dir=app_s, target_app_dir=app_s, created_utc=old)
    state = BASE._make_state_doc(paths, plan["identity"], plan, schema=2, token=token, mutex_name=mutex,
                                 app_dir=app_s, target_app_dir=app_s, status="failed", code="launcher_spawn_failed",
                                 message="previous generation failed before rework barrier test",
                                 updated_utc=old, original_pid=dead[1], launcher_pid=None, installer_pid=None)
    BASE._write_pair(paths, lock, state)
    return {Path(paths[k]).name: Path(paths[k]).read_bytes() for k in ("lock", "state")}, paths


def _archive_bytes(paths):
    root = Path(paths["root"]) / L.HANDOFF_ARCHIVE_DIR
    out = {}
    if root.is_dir():
        for d in sorted(root.iterdir()):
            if d.is_dir():
                out[d.name] = {p.name: p.read_bytes() for p in d.iterdir() if p.is_file()}
    return out


def _save_case(name, payload, sd):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    _atomic_json(EVIDENCE / (name + ".json"), payload)
    dst = EVIDENCE / "artifacts" / name
    if dst.exists():
        shutil.rmtree(dst, ignore_errors=True)
    dst.mkdir(parents=True, exist_ok=True)
    paths = L.handoff_paths(state_dir=sd)
    for key in ("lock", "state", "config"):
        p = Path(paths[key])
        if p.is_file():
            try:
                shutil.copy2(p, dst / p.name)
            except Exception:
                pass
    arc = Path(paths["root"]) / L.HANDOFF_ARCHIVE_DIR
    if arc.is_dir():
        try:
            shutil.copytree(arc, dst / L.HANDOFF_ARCHIVE_DIR, dirs_exist_ok=True)
        except Exception:
            pass


def _case_dirs(name):
    d = WORK / name
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    sd = d / "state"
    sd.mkdir()
    app = d / "install"
    app.mkdir()
    return d, sd, app, H.canonical_app_dir(app)


PLAN_A = PLAN_B = CACHE = PLAN_A_PATH = PLAN_B_PATH = None


def _run_started_case(name, stage, *, prepopulate=False, hold=0.75, confirm_timeout=0.0,
                      waiter_plan_path=None, expect_waiter_waiting=True):
    d, sd, app, app_s = _case_dirs(name)
    old_bytes = {}
    if prepopulate:
        old_bytes, _paths = _prepopulate_ended(sd, app_s, PLAN_A)
    ready = d / "ready.json"
    release = d / "release.json"
    finish = d / "finish.json"
    first_result = d / "first_result.json"
    waiter_result = d / "waiter_result.json"
    spec_first = {"mode": stage, "role": "first", "plan_path": str(PLAN_A_PATH), "cache_dir": str(CACHE),
                  "state_dir": str(sd), "app_dir": str(app_s), "ready_file": str(ready),
                  "release_file": str(release), "finish_file": str(finish), "result_file": str(first_result),
                  "confirm_timeout": float(confirm_timeout), "timeout": 10.0, "src": str(SRC)}
    p_first = _start_worker(spec_first)
    _wait_file(ready, 20, "first-party barrier ready")
    spec_waiter = {"mode": "waiter", "role": "waiter", "plan_path": str(waiter_plan_path or PLAN_A_PATH),
                   "cache_dir": str(CACHE), "state_dir": str(sd), "app_dir": str(app_s),
                   "result_file": str(waiter_result), "timeout": 10.0, "src": str(SRC)}
    p_waiter = _start_worker(spec_waiter)
    time.sleep(float(hold))
    waiter_alive_before_release = bool(p_waiter.poll() is None)
    if expect_waiter_waiting:
        assert waiter_alive_before_release, "waiter returned before the first party was released"
    _atomic_json(release, {"go": True, "at": time.time()})
    _wait_file(first_result, 20, "first-party result after release")
    first = _read_json(first_result)
    state_after_first = L.read_handoff_state(state_dir=sd) or {}
    lock_after_first = H._read_json(L.handoff_paths(state_dir=sd)["lock"]) or {}
    _atomic_json(finish, {"go": True})
    first_out, _fo, _fe = _finish_worker(p_first, timeout=25)
    waiter_out, _wo, _we = _finish_worker(p_waiter, timeout=25)
    if waiter_result.is_file():
        waiter = _read_json(waiter_result)
    else:
        waiter = waiter_out
    archive = _archive_bytes(L.handoff_paths(state_dir=sd))
    record = {"case": name, "stage": stage, "prepopulate_ended": bool(prepopulate),
              "hold_seconds": float(hold), "confirm_timeout": float(confirm_timeout),
              "waiter_alive_before_release": waiter_alive_before_release,
              "first": first, "waiter": waiter,
              "first_stdout_tail": (first_out.get("error") or "")[:300],
              "state_after_first": {k: state_after_first.get(k) for k in
                                    ("status", "code", "launcher_pid", "launch_token", "identity")},
              "lock_stage_after_first": lock_after_first.get("stage"),
              "archive_names": list(archive.keys()),
              "old_record_archived_exact": bool(old_bytes) and any(
                  all(archive[n].get(k) == v for k, v in old_bytes.items()) for n in archive),
              "total_fake_spawn_calls": int(first.get("spawn_count", 0)) + int(waiter.get("spawn_count", 0))}
    _save_case(name, record, sd)
    return record


def _assert_reused_case(rec, *, first_spawns=1):
    first, waiter = rec["first"], rec["waiter"]
    assert first.get("ok") is True and first.get("started") is True and first.get("duplicate") is False, first
    assert waiter.get("ok") is True and waiter.get("started") is False and waiter.get("duplicate") is True, waiter
    assert waiter.get("outcome") == "reused", waiter
    assert waiter.get("exit_allowed") is False, waiter
    assert first.get("spawn_count") == first_spawns and waiter.get("spawn_count") == 0, (first, waiter)
    assert rec["total_fake_spawn_calls"] == first_spawns, rec["total_fake_spawn_calls"]
    assert rec["waiter_alive_before_release"] is True
    waited = float((waiter.get("result") or {}).get("waited_seconds") or waiter.get("elapsed") or 0)
    assert waited >= 0.20, waiter
    assert rec["state_after_first"].get("status") in ("starting", "waiting", "installer_started"), rec["state_after_first"]


def _run_hold_waiter_case(name, *, corrupt=False, denied=False):
    d, sd, app, app_s = _case_dirs(name)
    paths = L.handoff_paths(state_dir=sd)
    old_bytes = {}
    if corrupt:
        dead = BASE._dead_pids(2)
        token = "c" * 32
        mutex = L._handoff_mutex_name(paths)
        lock = BASE._make_lock_doc(paths, PLAN_A["identity"], schema=2, token=token, mutex_name=mutex,
                                   app_dir=app_s, target_app_dir=app_s, created_utc=BASE._utc_minus(3600))
        L._atomic_write_json(paths["lock"], lock)
        Path(paths["state"]).write_text("{broken persistent corruption", encoding="utf-8")
        old_bytes = {"lock": Path(paths["lock"]).read_bytes(), "state": Path(paths["state"]).read_bytes()}
    elif denied:
        token = "d" * 32
        mutex = L._handoff_mutex_name(paths)
        lock = BASE._make_lock_doc(paths, PLAN_A["identity"], schema=2, token=token, mutex_name=mutex,
                                   app_dir=app_s, target_app_dir=app_s, created_utc=BASE._utc_text())
        state = BASE._make_state_doc(paths, PLAN_A["identity"], PLAN_A, schema=2, token=token, mutex_name=mutex,
                                     app_dir=app_s, target_app_dir=app_s, status="starting",
                                     original_pid=BASE._dead_pids(1)[0], updated_utc=BASE._utc_text())
        BASE._write_pair(paths, lock, state)
        old_bytes = {"lock": Path(paths["lock"]).read_bytes(), "state": Path(paths["state"]).read_bytes()}
    ready = d / "peer_ready.json"
    release = d / "peer_release.json"
    peer_res = d / "peer_result.json"
    spec_peer = {"mode": "hold_only", "role": "peer", "plan_path": str(PLAN_A_PATH), "cache_dir": str(CACHE),
                 "state_dir": str(sd), "app_dir": str(app_s), "ready_file": str(ready),
                 "release_file": str(release), "result_file": str(peer_res), "src": str(SRC)}
    p_peer = _start_worker(spec_peer)
    _wait_file(ready, 20, "hold-only peer ready")
    waiter_result = d / "waiter_result.json"
    spec_waiter = {"mode": "waiter", "role": "waiter", "plan_path": str(PLAN_A_PATH), "cache_dir": str(CACHE),
                   "state_dir": str(sd), "app_dir": str(app_s), "result_file": str(waiter_result),
                   "timeout": 10.0, "src": str(SRC)}
    if denied:
        spec_waiter["mutex_probe"] = "denied"
    p_waiter = _start_worker(spec_waiter)
    waiter_out, _wo, _we = _finish_worker(p_waiter, timeout=25)
    waiter = _read_json(waiter_result) if waiter_result.is_file() else waiter_out
    _atomic_json(release, {"go": True})
    peer_out, _po, _pe = _finish_worker(p_peer, timeout=25)
    peer = _read_json(peer_res) if peer_res.is_file() else peer_out
    new_bytes = {}
    for key in ("lock", "state"):
        p = Path(paths[key])
        if p.is_file():
            new_bytes[key] = p.read_bytes()
    record = {"case": name, "corrupt": bool(corrupt), "denied_probe": bool(denied), "peer": peer, "waiter": waiter,
              "record_bytes_unchanged": old_bytes == new_bytes,
              "archive_names": list(_archive_bytes(paths).keys())}
    _save_case(name, record, sd)
    return record


def _run_direct_case(name, plan_path, *, prepopulate=None, app_dir_override=None, spawn_ok=True):
    d, sd, app, app_s = _case_dirs(name)
    paths = L.handoff_paths(state_dir=sd)
    target_app_s = app_s
    old_bytes = {}
    if prepopulate == "foreign":
        other = d / "other_install"
        other.mkdir(parents=True, exist_ok=True)
        foreign_app_s = H.canonical_app_dir(other)
        token = "f" * 32
        mutex = L._handoff_mutex_name(paths)
        lock = BASE._make_lock_doc(paths, PLAN_A["identity"], schema=2, token=token, mutex_name=mutex,
                                   app_dir=foreign_app_s, target_app_dir=foreign_app_s, created_utc=BASE._utc_minus(3600))
        state = BASE._make_state_doc(paths, PLAN_A["identity"], PLAN_A, schema=2, token=token, mutex_name=mutex,
                                     app_dir=foreign_app_s, target_app_dir=foreign_app_s, status="installer_started",
                                     original_pid=BASE._dead_pids(1)[0], updated_utc=BASE._utc_minus(3600))
        BASE._write_pair(paths, lock, state)
        old_bytes = {"lock": Path(paths["lock"]).read_bytes(), "state": Path(paths["state"]).read_bytes()}
    result_file = d / "first_result.json"
    finish = d / "finish.json"
    spec = {"mode": "direct", "role": "first", "plan_path": str(plan_path), "cache_dir": str(CACHE),
            "state_dir": str(sd), "app_dir": str(target_app_s), "finish_file": str(finish),
            "result_file": str(result_file), "timeout": 10.0, "src": str(SRC)}
    p = _start_worker(spec)
    _wait_file(result_file, 25, "direct worker result")
    res = _read_json(result_file)
    _atomic_json(finish, {"go": True})
    out, _o, _e = _finish_worker(p, timeout=25)
    record = {"case": name, "prepopulate": prepopulate, "result": res,
              "archive_names": list(_archive_bytes(paths).keys()),
              "record_bytes_unchanged": bool(old_bytes) and all(
                  Path(paths[k]).is_file() and Path(paths[k]).read_bytes() == v for k, v in old_bytes.items())}
    _save_case(name, record, sd)
    return record


def run_all():
    global PLAN_A, PLAN_B, CACHE, PLAN_A_PATH, PLAN_B_PATH
    out = {"suite": "P0-1 publication barrier (rework 02)", "cases": {}, "started_utc": BASE._utc_text()}
    build = WORK / "build_a"
    PLAN_A, CACHE = BASE._make_plan(build, "2.0.0", "1.2.1")
    PLAN_B, _cache_b = BASE._make_plan(WORK / "build_b", "2.1.0", "1.2.1", cache_dir=CACHE)
    plans_dir = WORK / "plans"
    plans_dir.mkdir(parents=True, exist_ok=True)
    PLAN_A_PATH = plans_dir / "plan_a.json"
    PLAN_B_PATH = plans_dir / "plan_b.json"
    _atomic_json(PLAN_A_PATH, PLAN_A)
    _atomic_json(PLAN_B_PATH, PLAN_B)

    cases = []
    r = _run_started_case("before_lock_empty", "before_lock")
    _assert_reused_case(r)
    cases.append(r["case"])

    r = _run_started_case("before_lock_previous_ended_state", "before_lock", prepopulate=True)
    _assert_reused_case(r)
    assert r["old_record_archived_exact"] is True and len(r["archive_names"]) == 1, r
    cases.append(r["case"])

    for name, stage in (("before_config_lock_only", "before_config"),
                        ("before_state_config_written", "before_state"),
                        ("before_spawn_state_prepared", "before_spawn")):
        r = _run_started_case(name, stage)
        _assert_reused_case(r)
        cases.append(r["case"])

    r = _run_started_case("confirm_window_then_success", "before_confirm", hold=0.75, confirm_timeout=5.0)
    _assert_reused_case(r)
    assert r["state_after_first"].get("status") == "waiting", r["state_after_first"]
    assert r["lock_stage_after_first"] == "confirmed", r["lock_stage_after_first"]
    assert float((r["waiter"].get("result") or {}).get("waited_seconds") or 0) >= 0.25, r["waiter"]
    cases.append(r["case"])

    # Launch failure: first attempt fails once; waiter gets explicit failure and never auto-retries; later retry succeeds.
    r = _run_started_case("spawn_failure_then_retry", "spawn_fail", hold=0.75)
    first, waiter = r["first"], r["waiter"]
    assert first.get("ok") is False and first.get("error_code") == "launcher_spawn_failed" and first.get("spawn_count") == 1, first
    assert waiter.get("ok") is False and waiter.get("error_code") == "handoff_previous_failed" and waiter.get("spawn_count") == 0, waiter
    assert waiter.get("elapsed", 0) >= 0.20, waiter
    assert r["waiter_alive_before_release"] is True
    sd = WORK / "spawn_failure_then_retry" / "state"
    app_s = H.canonical_app_dir(WORK / "spawn_failure_then_retry" / "install")
    retry_res = WORK / "spawn_failure_then_retry" / "retry_result.json"
    retry_finish = WORK / "spawn_failure_then_retry" / "retry_finish.json"
    spec_retry = {"mode": "direct", "role": "first", "plan_path": str(PLAN_A_PATH), "cache_dir": str(CACHE),
                  "state_dir": str(sd), "app_dir": str(app_s), "finish_file": str(retry_finish),
                  "result_file": str(retry_res), "timeout": 10.0, "src": str(SRC)}
    p_retry = _start_worker(spec_retry)
    _wait_file(retry_res, 25, "retry result after failed launch")
    retry = _read_json(retry_res)
    _atomic_json(retry_finish, {"go": True})
    _finish_worker(p_retry, timeout=25)
    assert retry.get("ok") is True and retry.get("started") is True and retry.get("spawn_count") == 1, retry
    r["retry_after_failure"] = retry
    r["total_task_attempts"] = 2
    _save_case("spawn_failure_then_retry", r, sd)
    cases.append(r["case"])

    r = _run_started_case("confirm_failure", "confirm_fail", hold=0.75, confirm_timeout=5.0)
    first, waiter = r["first"], r["waiter"]
    assert first.get("ok") is False and first.get("error_code") == "launcher_failed" and first.get("spawn_count") == 1, first
    assert waiter.get("ok") is False and waiter.get("error_code") == "handoff_previous_failed" and waiter.get("spawn_count") == 0, waiter
    assert r["waiter_alive_before_release"] is True
    cases.append(r["case"])

    r = _run_started_case("different_target_during_preparation", "before_spawn", hold=0.75,
                          waiter_plan_path=PLAN_B_PATH, expect_waiter_waiting=False)
    assert r["first"].get("ok") is True and r["first"].get("started") is True and r["first"].get("spawn_count") == 1, r["first"]
    assert r["waiter"].get("ok") is False and r["waiter"].get("error_code") == "handoff_in_progress", r["waiter"]
    assert r["waiter"].get("spawn_count") == 0 and r["total_fake_spawn_calls"] == 1, r
    cases.append(r["case"])

    r = _run_hold_waiter_case("persistent_corrupt_with_peer_hold", corrupt=True)
    assert r["peer"].get("ok") is True and r["peer"].get("created") is True, r["peer"]
    assert r["waiter"].get("ok") is False and r["waiter"].get("error_code") == "handoff_uncertain", r["waiter"]
    assert r["waiter"].get("spawn_count") == 0 and r["waiter"].get("elapsed", 0) >= 1.8, r["waiter"]
    assert r["record_bytes_unchanged"] is True and r["archive_names"] == [], r
    cases.append(r["case"])

    r = _run_hold_waiter_case("denied_probe_with_peer_hold", denied=True)
    assert r["peer"].get("ok") is True and r["peer"].get("created") is True, r["peer"]
    assert r["waiter"].get("ok") is False, r["waiter"]
    assert r["waiter"].get("error_code") in ("handoff_uncertain", "handoff_access_denied"), r["waiter"]
    assert r["waiter"].get("inspection_code") == "handoff_access_denied", r["waiter"]
    assert r["waiter"].get("spawn_count") == 0 and r["waiter"].get("elapsed", 0) >= 1.8, r["waiter"]
    assert r["record_bytes_unchanged"] is True and r["archive_names"] == [], r
    cases.append(r["case"])

    r = _run_direct_case("foreign_record_preserved", PLAN_A_PATH, prepopulate="foreign")
    res = r["result"]
    assert res.get("ok") is False and res.get("error_code") == "handoff_foreign" and res.get("spawn_count") == 0, res
    assert r["record_bytes_unchanged"] is True and r["archive_names"] == [], r
    cases.append(r["case"])

    # PID reuse safety: live unrelated process reusing recorded installer PID must not be treated as owned/killed.
    decoy = subprocess.Popen([sys.executable, "-B", "-c", "import time; time.sleep(45)"])
    try:
        probe = L._probe_process(decoy.pid)
        assert probe.get("alive") is True and probe.get("access") == "ok", probe
        d, sd, app, app_s = _case_dirs("pid_reuse_live_decoy")
        paths = L.handoff_paths(state_dir=sd)
        dead = BASE._dead_pids(2)
        old = BASE._utc_minus(4 * 3600)
        token = "9" * 32
        mutex = L._handoff_mutex_name(paths)
        lock = BASE._make_lock_doc(paths, PLAN_A["identity"], schema=2, token=token, mutex_name=mutex,
                                   app_dir=app_s, target_app_dir=app_s, launcher_pid=dead[0],
                                   original_pid=dead[1], created_utc=old)
        state = BASE._make_state_doc(paths, PLAN_A["identity"], PLAN_A, schema=2, token=token, mutex_name=mutex,
                                     app_dir=app_s, target_app_dir=app_s, status="installer_started",
                                     launcher_pid=dead[0], installer_pid=decoy.pid,
                                     installer_create_time_utc=probe.get("create_time_utc") or "",
                                     installer_exe=PLAN_A["installer_path"], original_pid=dead[1], updated_utc=old)
        BASE._write_pair(paths, lock, state)
        old_bytes = {Path(paths[k]).name: Path(paths[k]).read_bytes() for k in ("lock", "state")}
        result_file = d / "direct_result.json"
        finish = d / "finish.json"
        spec = {"mode": "direct", "role": "first", "plan_path": str(PLAN_A_PATH), "cache_dir": str(CACHE),
                "state_dir": str(sd), "app_dir": str(app_s), "finish_file": str(finish),
                "result_file": str(result_file), "timeout": 10.0, "src": str(SRC)}
        pdir = _start_worker(spec)
        _wait_file(result_file, 25, "pid-reuse direct result")
        res = _read_json(result_file)
        _atomic_json(finish, {"go": True})
        _finish_worker(pdir, timeout=25)
        arch = _archive_bytes(paths)
        rec = {"case": "pid_reuse_live_decoy", "decoy_pid": decoy.pid, "decoy_alive_after": decoy.poll() is None,
               "probe": probe, "result": res, "archive_names": list(arch.keys()),
               "old_record_archived_exact": any(all(arch[n].get(k) == v for k, v in old_bytes.items()) for n in arch)}
        assert res.get("ok") is True and res.get("started") is True and res.get("spawn_count") == 1, res
        assert decoy.poll() is None, "live decoy must not be killed"
        assert rec["old_record_archived_exact"] is True, rec
        _save_case("pid_reuse_live_decoy", rec, sd)
        cases.append("pid_reuse_live_decoy")
    finally:
        try:
            decoy.terminate()
            decoy.wait(timeout=10)
        except Exception:
            try:
                decoy.kill()
            except Exception:
                pass

    # Late old failure callback must not touch the active new record or create an archive.
    d, sd, app, app_s = _case_dirs("late_old_callback_no_effect")
    result_file = d / "first_result.json"
    finish = d / "finish.json"
    spec = {"mode": "direct", "role": "first", "plan_path": str(PLAN_A_PATH), "cache_dir": str(CACHE),
            "state_dir": str(sd), "app_dir": str(app_s), "finish_file": str(finish),
            "result_file": str(result_file), "timeout": 10.0, "src": str(SRC)}
    pdir = _start_worker(spec)
    _wait_file(result_file, 25, "late-callback active task")
    res = _read_json(result_file)
    paths = L.handoff_paths(state_dir=sd)
    before = {k: Path(paths[k]).read_bytes() for k in ("lock", "state", "config")}
    notes = []
    old_plan = {"installer_path": r"C:\Users\demo\AppData\Local\ArrayLab\ArrayReader\demo.exe",
                "identity": "1" * 64, "version": "1.3.2"}
    err = L._failure_error("late old failure callback (barrier rework)", "launcher_failed", paths, old_plan, paths["log"],
                           lambda title, msg: notes.append((title, msg)))
    after = {k: Path(paths[k]).read_bytes() for k in ("lock", "state", "config")}
    insp = L.inspect_handoff(state_dir=sd, plan=PLAN_A, app_dir=app_s)
    rec = {"case": "late_old_callback_no_effect", "task_started": bool(res.get("started")), "callback_code": err.code,
           "notify_count": len(notes), "files_unchanged": before == after,
           "archive_names": list(_archive_bytes(paths).keys()),
           "inspection": {k: insp.get(k) for k in ("state", "code", "same_plan", "active")}}
    _atomic_json(finish, {"go": True})
    _finish_worker(pdir, timeout=25)
    assert res.get("started") is True and err.code == "launcher_failed" and len(notes) == 1, rec
    assert rec["files_unchanged"] is True and rec["archive_names"] == [], rec
    assert insp.get("state") == "active" and insp.get("same_plan") is True, insp
    _save_case("late_old_callback_no_effect", rec, sd)
    cases.append("late_old_callback_no_effect")

    out["cases_passed"] = cases
    out["total"] = len(cases)
    out["finished_utc"] = BASE._utc_text()
    out["evidence_dir"] = str(EVIDENCE)
    out["real_installer_starts"] = 0
    out["note"] = "All spawns are fake Python callbacks; barrier workers are independent Python processes; no installer runs."
    _atomic_json(EVIDENCE / "barrier_results.json", out)
    return out


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    results = {}
    t0 = time.monotonic()
    try:
        out = run_all()
        results = {"ok": True, "cases_passed": out["cases_passed"], "elapsed": round(time.monotonic() - t0, 2)}
    except Exception as exc:
        results = {"ok": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc(),
                   "elapsed": round(time.monotonic() - t0, 2)}
        print(traceback.format_exc(), flush=True)
    finally:
        try:
            shutil.rmtree(ISOLATION_ROOT, ignore_errors=True)
        except Exception:
            pass
    _atomic_json(EVIDENCE / "run_summary.json", results)
    print(json.dumps(results, ensure_ascii=False), flush=True)
    return 0 if results.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
