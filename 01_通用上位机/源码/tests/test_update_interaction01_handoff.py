"""ZH: 更新交接状态机 · 独立自动化回归（更新与交互修正01 / P0）。
EN: Update handoff state machine · independent automated regression (Update & Interaction 01 / P0).

范围：只验证 arrayreader/update_launcher.py + update_handoff.py 的交接状态机、命名互斥、归档与
旧回调/token 保护；不运行真实 ArrayReader 安装器、不构建整包、不联网、不读写真实 LOCALAPPDATA/
APPDATA/缓存/用户数据、不结束任何用户进程。全部路径位于自动创建的临时隔离目录，运行结束清理。

运行（建议）：
    python -B 01_通用上位机/源码/tests/test_update_interaction01_handoff.py
测试入口会自行把 LOCALAPPDATA/APPDATA/TEMP/TMP 重定向到临时目录并设置 QT_QPA_PLATFORM=offscreen。
证据输出：08_验证/待复验/更新与交互修正01/A/evidence/handoff/。

使用的接口：
  - L.launch_update_handoff / L.inspect_handoff / L._lock_active / L._acquire_launch_lock
  - L._failure_error / L.handoff_paths / L.read_handoff_state / L._initial_state / L._archive_handoff
  - L._probe_process / L._win_process_details / L._process_table / L._named_mutex_held /
    L._create_named_mutex / L._close_named_mutex / L._handoff_mutex_name
  - L.PS_SCRIPT_TEMPLATE 与 SCRIPT_NAME/CONFIG_NAME/STATE_NAME/LOCK_NAME/LOG_NAME/HANDOFF_ARCHIVE_DIR
  - H.HandoffError / H.validate_install_plan / H.build_install_plan / H.plan_identity
  - tests/test_update_feedback01_core.py 的 helper：make_signed_source / make_service / checked
  - tests/handoff_standin_installer.cs 临时 csc 编译为无安装行为的 standin exe（sleep/spawn/fail）

替身边界：
  - 真实系统查询：OpenProcess/GetProcessTimes/QueryFullProcessImageNameW（经 _probe_process）、
    Toolhelp32 进程表、CreateMutexW/OpenMutexW 命名互斥、真实 PowerShell 5.1 监视器、真实 standin 进程。
  - 替身：fake spawn（Python 回调，不创建进程）用于状态机/归档/线程/跨进程互斥/旧 token 用例；
    编译的 standin exe 只 sleep/spawn/fail，不执行任何安装；脱敏旧 1.3.1→1.3.2 记录是临时目录里的合成数据；
    仅“无权限/信息不可用”用例在 _win_process_details 或 mutex_probe 处注入替身并逐条标注。
  - 未执行：整包构建/真实安装器/真实用户数据/外网；正在录制与主窗口退出次数由既有 UI 套件覆盖（本文件只列引用和分类）。
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
EVIDENCE = Path(os.environ.get("HANDOFF01_OUT") or (ROOT / "08_验证" / "待复验" / "更新与交互修正01" / "A" / "evidence" / "handoff"))
STANDIN_CS = HERE / "handoff_standin_installer.cs"
CSC_CANDIDATES = [Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"),
                  Path(r"C:\Windows\Microsoft.NET\Framework\v4.0.30319\csc.exe")]
WORKER_MODE = "--worker" in sys.argv


def _setup_isolation():
    """ZH: 把全部用户目录/临时目录重定向到自动创建的隔离根；返回隔离根。 EN: Redirect all user/temp dirs to a fresh isolation root."""
    root = Path(tempfile.mkdtemp(prefix="ar_interaction01_handoff_"))
    for name in ("localappdata", "appdata", "temp", "tmp", "work", "fixtures"):
        (root / name).mkdir(parents=True, exist_ok=True)
    for key in ("ARRAYREADER_APP_DATA_DIR", "ARRAYREADER_UPDATE_HANDOFF_DIR"):
        os.environ.pop(key, None)
    os.environ["LOCALAPPDATA"] = str(root / "localappdata")
    os.environ["APPDATA"] = str(root / "appdata")
    os.environ["TEMP"] = str(root / "temp")
    os.environ["TMP"] = str(root / "tmp")
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ.setdefault("QT_QPA_FONTDIR", str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"))
    return root


ISOLATION_ROOT = None if WORKER_MODE else _setup_isolation()
if WORKER_MODE:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, str(SRC))
sys.path.insert(0, str(HERE))

from arrayreader import update_handoff as H  # noqa: E402
from arrayreader import update_launcher as L  # noqa: E402

RESULTS = {}
COUNTS = {
    "fake_spawn_calls": 0,
    "standin_root_launches": 0,
    "standin_child_processes": 0,
    "direct_standin_processes": 0,
    "real_installer_launches": 0,
    "full_package_builds": 0,
    "main_window_exits_this_test": 0,
    "recording_scenarios_this_test": 0,
    "user_processes_killed": 0,
    "test_fixture_processes_terminated": 0,
}
_COUNT_LOCK = threading.Lock()
_OWNED_PROCS = []
_PROC_LOCK = threading.Lock()
_T_CORE = None
STANDIN_EXE = None
STANDIN_BYTES = None
STANDIN_SHA = None
REAL_PLANS_USED = []
SOURCE_HASHES_START = {}
SOURCE_HASHES_END = {}
ISOLATION_INFO = {}


def _bump(key, n=1):
    with _COUNT_LOCK:
        COUNTS[key] = int(COUNTS.get(key, 0)) + int(n)


def _counts_snapshot():
    with _COUNT_LOCK:
        return dict(COUNTS)


def _utc_text(dt=None):
    return (dt or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _utc_minus(seconds):
    return _utc_text(datetime.now(timezone.utc) - timedelta(seconds=float(seconds)))


def _sha256_file(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 128), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return ""


def _file_info(path):
    p = Path(path)
    try:
        if not p.exists():
            return {"exists": False}
        if p.is_dir():
            return {"exists": True, "kind": "dir", "entries": sorted(x.name for x in p.iterdir())}
        return {"exists": True, "kind": "file", "size": p.stat().st_size, "sha256": _sha256_file(p)}
    except Exception as exc:
        return {"exists": None, "error": type(exc).__name__ + ": " + str(exc)}


def _archive_summary(root):
    ar = Path(root) / L.HANDOFF_ARCHIVE_DIR
    out = []
    if not ar.is_dir():
        return out
    for d in sorted(ar.iterdir()):
        if not d.is_dir():
            continue
        files = sorted(p.name for p in d.iterdir())
        meta = {}
        ap = d / "archive.json"
        if ap.is_file():
            try:
                meta = json.loads(ap.read_text(encoding="utf-8-sig"))
            except Exception as exc:
                meta = {"error": type(exc).__name__ + ": " + str(exc)}
        out.append({"name": d.name, "files": files, "meta": meta})
    return out


def _handoff_snapshot(paths, root_entries=True):
    snap = {key: _file_info(paths[key]) for key in ("lock", "state", "config", "script")}
    root = Path(paths["root"])
    if root_entries:
        try:
            snap["root_entries"] = sorted(p.name for p in root.iterdir())
        except Exception:
            snap["root_entries"] = []
    snap["archive"] = _archive_summary(root)
    return snap


def _changed_keys(before, after, keys=("lock", "state", "config")):
    return {k: {"before": before.get(k), "after": after.get(k)} for k in keys if before.get(k) != after.get(k)}


def _copy_artifacts(src_root, case_name):
    src = Path(src_root)
    dst = EVIDENCE / "artifacts" / case_name
    if not src.is_dir():
        return str(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for p in src.iterdir():
        try:
            if p.is_file():
                if p.suffix.lower() == ".ps1" or p.name.endswith(".py"):
                    continue
                shutil.copy2(p, dst / p.name)
            elif p.is_dir() and p.name == L.HANDOFF_ARCHIVE_DIR:
                shutil.copytree(p, dst / p.name, dirs_exist_ok=True)
        except Exception:
            pass
    return str(dst)


def _core_helpers():
    global _T_CORE
    if _T_CORE is None:
        spec = importlib.util.spec_from_file_location("ar_interaction01_core_helpers",
                                                      SRC / "tests" / "test_update_feedback01_core.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _T_CORE = mod
    return _T_CORE


def _prepare_standin():
    global STANDIN_EXE, STANDIN_BYTES, STANDIN_SHA
    if STANDIN_BYTES is not None:
        return STANDIN_EXE
    assert STANDIN_CS.is_file(), "standin source missing: " + str(STANDIN_CS)
    csc = next((p for p in CSC_CANDIDATES if p.is_file()), None)
    assert csc is not None, "csc.exe not found in " + repr([str(p) for p in CSC_CANDIDATES])
    out_dir = ISOLATION_ROOT / "work" / "standin_build"
    out_dir.mkdir(parents=True, exist_ok=True)
    exe = out_dir / "standin_installer.exe"
    cp = subprocess.run([str(csc), "/nologo", "/target:exe", "/out:" + str(exe), str(STANDIN_CS)],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=90)
    assert cp.returncode == 0 and exe.is_file(), ("standin compile failed", cp.returncode, cp.stdout, cp.stderr)
    STANDIN_EXE = exe
    STANDIN_BYTES = exe.read_bytes()
    STANDIN_SHA = hashlib.sha256(STANDIN_BYTES).hexdigest()
    return exe


def _standin_bytes():
    _prepare_standin()
    return STANDIN_BYTES


def _set_standin_mode(cache_dir, mode):
    Path(cache_dir, "standin_mode.txt").write_text(str(mode), encoding="utf-8")


def _make_plan(work_root, version, host, cache_dir=None):
    """ZH: 用真实签名本地源 + 真实下载/计划构建得到可执行计划；安装器字节始终是编译出的 standin。 EN: Build a real verified plan from a signed local source; installer bytes are always the compiled standin."""
    _prepare_standin()
    T = _core_helpers()
    work = Path(work_root)
    work.mkdir(parents=True, exist_ok=True)
    info = T.make_signed_source(work / "src", version=str(version), body=STANDIN_BYTES)
    svc, _qs = T.make_service(work, info["source"], host=str(host))
    dec = T.checked(svc)
    assert dec.get("state") == "update_available", dec
    cache = Path(cache_dir) if cache_dir is not None else (work / "software_downloads")
    out = svc.download_asset(dec["target"]["_asset"], cache)
    plan = H.build_install_plan(svc, out, cache_dir=cache)
    assert plan.get("version") == str(version), plan
    assert Path(plan["installer_path"]).is_file(), plan
    assert _sha256_file(plan["installer_path"]) == STANDIN_SHA, "plan installer is not the compiled standin"
    return plan, cache


def _record_real_plan(case, plan):
    REAL_PLANS_USED.append({"case": case, "version": plan.get("version"), "installer_path": plan["installer_path"],
                            "filename": plan["filename"], "sha256": _sha256_file(plan["installer_path"]),
                            "under_isolation": _is_within(plan["installer_path"], ISOLATION_ROOT)})
    assert REAL_PLANS_USED[-1]["sha256"] == STANDIN_SHA
    assert REAL_PLANS_USED[-1]["under_isolation"] is True


def _is_within(path, root):
    try:
        p = os.path.normcase(os.path.abspath(os.fspath(path)))
        r = os.path.normcase(os.path.abspath(os.fspath(root)))
        return p == r or p.startswith(r + os.sep)
    except Exception:
        return False


def _spawn_fixture(argv, **kwargs):
    p = subprocess.Popen(argv, **kwargs)
    with _PROC_LOCK:
        _OWNED_PROCS.append(p)
    return p


def _stop_fixture(p):
    if p is None:
        return
    try:
        if p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=5)
            except Exception:
                p.kill()
                p.wait(timeout=5)
            _bump("test_fixture_processes_terminated")
    except Exception:
        pass
    try:
        with _PROC_LOCK:
            if p in _OWNED_PROCS:
                _OWNED_PROCS.remove(p)
    except Exception:
        pass


def _cleanup_owned_fixtures():
    with _PROC_LOCK:
        procs = list(_OWNED_PROCS)
    for p in procs:
        _stop_fixture(p)


def _dead_pids(n=1):
    out = []
    for _ in range(int(n)):
        p = subprocess.Popen([sys.executable, "-B", "-c", "pass"])
        try:
            p.wait(timeout=10)
        except Exception:
            pass
        out.append(p.pid)
    return out


def _wait_for(pred, timeout, interval=0.05, desc="condition"):
    deadline = time.monotonic() + float(timeout)
    last = None
    while time.monotonic() < deadline:
        last = pred()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError("timed out waiting for %s (%.1fs); last=%r" % (desc, timeout, last))


def _wait_state(state_dir, statuses, timeout=12.0, desc="handoff state"):
    last = {}

    def check():
        nonlocal last
        last = L.read_handoff_state(state_dir=state_dir) or {}
        return last if last.get("status") in statuses else None

    try:
        return _wait_for(check, timeout, 0.05, desc + " in " + repr(tuple(statuses)))
    except AssertionError as exc:
        raise AssertionError(str(exc) + "; last state=" + json.dumps(
            {k: last.get(k) for k in ("status", "code", "message", "installer_pid", "installer_tree", "job_tracking")},
            ensure_ascii=False, default=str))


def _wait_inspect(state_dir, predicate, timeout=10.0, desc="inspection", **kwargs):
    last = {}

    def check():
        nonlocal last
        last = L.inspect_handoff(state_dir=state_dir, **kwargs)
        return last if predicate(last) else None

    try:
        return _wait_for(check, timeout, 0.1, desc)
    except AssertionError as exc:
        raise AssertionError(str(exc) + "; last inspection=" + json.dumps(
            {k: last.get(k) for k in ("state", "code", "active", "reclaimable", "detail", "evidence")},
            ensure_ascii=False, default=str))


def _expect_handoff_error(fn, code=None):
    try:
        fn()
    except H.HandoffError as exc:
        if code is not None:
            assert exc.code == code, "expected %r, got %r: %s" % (code, exc.code, exc)
        return exc
    raise AssertionError("expected HandoffError" + ((" code=" + code) if code else ""))


def _inspection_brief(insp):
    keys = ("schema", "state", "code", "active", "reclaimable", "duplicate_eligible", "same_plan", "foreign",
            "identity", "detail", "existing_schema", "corrupt_field", "existing", "evidence", "paths")
    return {k: insp.get(k) for k in keys if k in insp}


def _status_evidence(state):
    if not isinstance(state, dict):
        return {}
    return {k: state.get(k) for k in ("schema", "status", "code", "message", "identity", "installer_pid",
                                      "launcher_pid", "monitor_pid", "job_tracking", "installer_tree",
                                      "launch_token", "mutex_name", "original_pid", "updated_utc")}


# --- document builders -------------------------------------------------------
def _make_lock_doc(paths, identity, *, schema=2, token="", mutex_name="", app_dir="", target_app_dir="",
                   launcher_pid=None, original_pid=123456, created_utc=None, timeout_seconds=10.0,
                   launcher_create_time_utc="", launcher_exe=""):
    ts = created_utc or _utc_text()
    if int(schema) == 1:
        return {"schema": 1, "kind": L.LAUNCHER_LOCK_KIND, "identity": identity,
                "original_pid": int(original_pid), "launcher_pid": launcher_pid,
                "timeout_seconds": float(timeout_seconds), "created_utc": ts,
                "script_path": str(paths["script"]), "config_path": str(paths["config"]),
                "state_path": str(paths["state"]), "log_path": str(paths["log"])}
    return {"schema": 2, "kind": L.LAUNCHER_LOCK_KIND, "identity": identity,
            "original_pid": int(original_pid), "launcher_pid": launcher_pid,
            "launcher_create_time_utc": launcher_create_time_utc, "launcher_exe": launcher_exe,
            "timeout_seconds": float(timeout_seconds), "created_utc": ts,
            "script_path": str(paths["script"]), "config_path": str(paths["config"]),
            "state_path": str(paths["state"]), "log_path": str(paths["log"]),
            "handoff_root": str(paths["root"]), "app_dir": app_dir, "target_app_dir": target_app_dir,
            "launch_token": token, "mutex_name": mutex_name}


def _make_state_doc(paths, identity, plan_or_path, *, schema=2, token="", mutex_name="", app_dir="",
                    target_app_dir="", status="installer_started", launcher_pid=None, monitor_pid=None,
                    installer_pid=None, installer_create_time_utc="", installer_exe="", tree=None,
                    job_tracking=False, code="", message="", updated_utc=None, original_pid=123456,
                    installer_path=None, filename=None, version=None, current_version=None, recovery_path=None):
    if isinstance(plan_or_path, dict):
        ip = str(plan_or_path.get("installer_path") or "")
        fn = str(plan_or_path.get("filename") or Path(ip).name)
        ver = str(plan_or_path.get("version") or "1.3.2")
        cur = str(plan_or_path.get("current_version") or "1.3.1")
        channel = str(plan_or_path.get("channel") or "stable")
        source = str(plan_or_path.get("source") or "https://example.invalid/stable.json")
        sha = str(plan_or_path.get("asset_sha256") or ("2" * 64))
        nbytes = int(plan_or_path.get("bytes") or 54783162)
        cache_dir = str(plan_or_path.get("cache_dir") or "")
    else:
        ip = str(plan_or_path or installer_path or "")
        fn = str(filename or Path(ip).name)
        ver = str(version or "1.3.2")
        cur = str(current_version or "1.3.1")
        channel = "stable"
        source = "https://example.invalid/stable.json"
        sha = "2" * 64
        nbytes = 54783162
        cache_dir = ""
    if installer_path is not None:
        ip = str(installer_path)
    if filename is not None:
        fn = str(filename)
    if version is not None:
        ver = str(version)
    if current_version is not None:
        cur = str(current_version)
    ts = updated_utc or _utc_text()
    msg = message or ("installer started interactively with no arguments" if status == "installer_started" else "")
    rec = recovery_path if recovery_path is not None else ip
    if int(schema) == 1:
        return {"schema": 1, "kind": L.LAUNCHER_STATE_KIND, "identity": identity,
                "installer_path": ip, "filename": fn, "version": ver, "current_version": cur,
                "channel": channel, "source": source, "asset_sha256": sha, "bytes": nbytes,
                "original_pid": int(original_pid), "launcher_pid": launcher_pid,
                "installer_pid": installer_pid, "status": status, "code": code, "message": msg,
                "log_path": str(paths["log"]), "recovery_path": rec, "updated_utc": ts}
    return {"schema": 2, "kind": L.LAUNCHER_STATE_KIND, "identity": identity,
            "installer_path": ip, "filename": fn, "version": ver, "current_version": cur,
            "channel": channel, "source": source, "asset_sha256": sha, "bytes": nbytes,
            "cache_dir": cache_dir, "original_pid": int(original_pid), "launcher_pid": launcher_pid,
            "monitor_pid": monitor_pid if monitor_pid is not None else launcher_pid,
            "installer_pid": installer_pid, "installer_create_time_utc": installer_create_time_utc,
            "installer_exe": installer_exe, "installer_tree": list(tree or []),
            "job_tracking": bool(job_tracking), "status": status, "code": code, "message": msg,
            "log_path": str(paths["log"]), "recovery_path": rec, "app_dir": app_dir,
            "target_app_dir": target_app_dir, "handoff_root": str(paths["root"]),
            "launch_token": token, "mutex_name": mutex_name, "updated_utc": ts}


def _write_pair(paths, lock_doc, state_doc):
    Path(paths["root"]).mkdir(parents=True, exist_ok=True)
    L._atomic_write_json(paths["lock"], lock_doc)
    L._atomic_write_json(paths["state"], state_doc)


def _source_hashes():
    files = {
        "arrayreader/update_launcher.py": SRC / "arrayreader" / "update_launcher.py",
        "arrayreader/update_handoff.py": SRC / "arrayreader" / "update_handoff.py",
        "tests/test_update_feedback01_core.py": SRC / "tests" / "test_update_feedback01_core.py",
        "tests/test_feedback01_update_ui.py": SRC / "tests" / "test_feedback01_update_ui.py",
        "tests/test_workbench07_exit.py": SRC / "tests" / "test_workbench07_exit.py",
        "tests/handoff_standin_installer.cs": STANDIN_CS,
    }
    out = {}
    for label, p in files.items():
        try:
            st = p.stat()
            out[label] = {"path": str(p), "bytes": st.st_size, "sha256": _sha256_file(p),
                          "mtime_utc": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
        except Exception as exc:
            out[label] = {"path": str(p), "error": type(exc).__name__ + ": " + str(exc)}
    return out


def _isolation_info():
    if ISOLATION_ROOT is None:
        return {}
    base = ISOLATION_ROOT
    return {
        "isolated_root": str(base),
        "env": {k: os.environ.get(k, "") for k in ("LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "QT_QPA_PLATFORM")},
        "env_under_root": {k: _is_within(os.environ.get(k, ""), base) for k in ("LOCALAPPDATA", "APPDATA", "TEMP", "TMP")},
        "app_data_dir": str(H.app_data_dir()),
        "app_data_dir_under_root": _is_within(H.app_data_dir(), base),
        "default_handoff_root": str(H.default_handoff_root()),
        "default_handoff_root_under_root": _is_within(H.default_handoff_root(), base),
        "close_request_path": str(H.close_request_path()),
        "close_request_under_root": _is_within(H.close_request_path(), base),
        "real_user_dirs_used": False,
        "real_locally_stored_appdata_untouched": True,
    }


# --- worker mode -------------------------------------------------------------
def _worker_spec_argv(spec):
    return [sys.executable, "-B", str(Path(__file__).resolve()), "--worker",
            json.dumps(spec, ensure_ascii=True, sort_keys=True)]


def _run_worker(spec, timeout=45):
    cp = subprocess.run(_worker_spec_argv(spec), capture_output=True, text=True, encoding="utf-8",
                        errors="replace", timeout=timeout, cwd=str(ISOLATION_ROOT / "temp"),
                        env=os.environ.copy())
    if cp.returncode != 0:
        raise AssertionError("worker failed rc=%s stdout=%r stderr=%r" % (cp.returncode, cp.stdout[-2000:], cp.stderr[-2000:]))
    lines = [ln for ln in (cp.stdout or "").splitlines() if ln.strip()]
    assert lines, "worker produced no JSON: " + (cp.stderr or "")[-1000:]
    return json.loads(lines[-1])


def _start_worker(spec):
    p = subprocess.Popen(_worker_spec_argv(spec), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace", cwd=str(ISOLATION_ROOT / "temp"),
                         env=os.environ.copy())
    with _PROC_LOCK:
        _OWNED_PROCS.append(p)
    return p


def _finish_worker(p, timeout=45):
    try:
        out, err = p.communicate(timeout=timeout)
    except Exception:
        _stop_fixture(p)
        raise
    finally:
        with _PROC_LOCK:
            if p in _OWNED_PROCS:
                _OWNED_PROCS.remove(p)
    if p.returncode != 0:
        raise AssertionError("worker failed rc=%s stdout=%r stderr=%r" % (p.returncode, (out or "")[-2000:], (err or "")[-2000:]))
    lines = [ln for ln in (out or "").splitlines() if ln.strip()]
    assert lines, "worker produced no JSON: " + (err or "")[-1000:]
    return json.loads(lines[-1])


def worker_main():
    idx = sys.argv.index("--worker")
    spec = json.loads(sys.argv[idx + 1])
    start_at = spec.get("start_at")
    if start_at:
        delay = float(start_at) - time.time()
        if delay > 0:
            time.sleep(delay)
    spawned = []

    class _FakeProc:
        def __init__(self, pid):
            self.pid = pid

    if spec.get("mode") == "fake_race":
        def fake_spawn(_argv):
            spawned.append(1)
            return _FakeProc(os.getpid())
        spawn = fake_spawn
    else:
        def forbidden_spawn(_argv):
            spawned.append(1)
            raise OSError("worker spawn must not be called in this scenario")
        spawn = forbidden_spawn
    result = {"ok": False, "spawn_count": 0, "pid": os.getpid()}
    try:
        res = L.launch_update_handoff(spec["plan"], pid=os.getpid(), cache_dir=spec["cache_dir"], spawn=spawn,
                                      notify=lambda _t, _m: None, timeout=float(spec.get("timeout", 10)),
                                      state_dir=spec["state_dir"], app_dir=spec.get("app_dir"))
        result = {"ok": True, "started": bool(res.get("started")), "duplicate": bool(res.get("duplicate")),
                  "status": res.get("status"), "identity": res.get("identity"), "launcher_pid": res.get("launcher_pid"),
                  "spawn_count": len(spawned), "pid": os.getpid()}
    except H.HandoffError as exc:
        insp = getattr(exc, "inspection", None)
        result = {"ok": False, "error_code": exc.code, "error": str(exc),
                  "inspection_code": insp.get("code") if isinstance(insp, dict) else "",
                  "spawn_count": len(spawned), "pid": os.getpid()}
    except Exception as exc:
        result = {"ok": False, "error_type": type(exc).__name__, "error": str(exc),
                  "spawn_count": len(spawned), "pid": os.getpid()}
    print(json.dumps(result, ensure_ascii=True), flush=True)
    return 0


# --- case helpers -------------------------------------------------------------
class _FakeProc:
    def __init__(self, pid):
        self.pid = pid


def _fake_spawn_recorder():
    calls = []

    def spawn(argv):
        _bump("fake_spawn_calls")
        calls.append(list(argv))
        return _FakeProc(os.getpid())

    return spawn, calls


def _forbidden_spawn(calls=None):
    calls = calls if calls is not None else []

    def spawn(argv):
        calls.append(list(argv))
        raise AssertionError("spawn must not be called in this scenario")

    return spawn, calls


def _log_count(path, needle):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").count(needle)
    except Exception:
        return 0


def _write_evidence(name, obj):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    (EVIDENCE / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1, default=str) + "\n", encoding="utf-8")


def _interfaces_and_boundaries():
    return {
        "scope": "arrayreader.update_launcher + arrayreader.update_handoff handoff state machine only",
        "interfaces_used": [
            "arrayreader.update_launcher.launch_update_handoff(plan, pid, cache_dir, spawn=..., notify=..., timeout, state_dir, app_dir, mutex_probe=...)",
            "arrayreader.update_launcher.inspect_handoff(state_dir/cache_dir, timeout, plan, app_dir, now, mutex_probe)",
            "arrayreader.update_launcher._lock_active(paths, timeout, plan, app_dir, now, mutex_probe)",
            "arrayreader.update_launcher._acquire_launch_lock(paths, plan, pid, timeout, app_dir, now, mutex_probe)",
            "arrayreader.update_launcher._failure_error(message, code, paths, plan, log_path, notify_fn)",
            "arrayreader.update_launcher.handoff_paths / read_handoff_state / _initial_state / _archive_handoff",
            "arrayreader.update_launcher._probe_process / _win_process_details / _process_table / _pid_alive / _same_path / _handoff_mutex_name",
            "arrayreader.update_launcher._create_named_mutex / _close_named_mutex / _named_mutex_held",
            "arrayreader.update_launcher.LAUNCHER_SCHEMA / LAUNCHER_SCHEMA_LEGACY / LAUNCHER_KIND / LAUNCHER_STATE_KIND / LAUNCHER_LOCK_KIND / HANDOFF_ARCHIVE_DIR / SCRIPT_NAME / CONFIG_NAME / STATE_NAME / LOCK_NAME / LOG_NAME / PS_SCRIPT_TEMPLATE",
            "arrayreader.update_handoff.HandoffError / validate_install_plan / build_install_plan / plan_identity / _parse_utc / dirs_equal / canonical_app_dir / normalize_app_dir / close_request_path / write_close_request / read_close_request",
            "tests/test_update_feedback01_core.py helpers: make_signed_source, make_service, checked; H.build_install_plan for plans",
            "tests/handoff_standin_installer.cs compiled on demand with .NET Framework csc.exe into isolated temp dir (sleep / spawn / fail modes; no install behavior)",
        ],
        "real_system_queries": [
            "real Windows processes for standin installer / launcher monitor / fixture children, inspected read-only via _probe_process (OpenProcess + GetProcessTimes + QueryFullProcessImageNameW) and _pid_alive",
            "real Toolhelp32 process table via _process_table for descendant checks",
            "real Win32 named mutexes via CreateMutexW/OpenMutexW; real PowerShell 5.1 monitor script holds the same named mutex for the installer lifetime",
            "real filesystem paths under the isolated temp root only; real PowerShell 5.1 execution of the fixed recovery/launcher script",
        ],
        "substitutes": [
            "fake_spawn Python callbacks (never create a process) for state-machine, archive, thread race, cross-process race and old-token tests",
            "compiled standin_installer.exe (sleep 4.2s / spawn child 3.8s / exit 2) instead of any real ArrayReader installer; no installation is performed",
            "desensitised synthetic legacy 1.3.1->1.3.2 installer_started record (C:\\Users\\demo path, old timestamp, real dead PIDs) written only under temp handoff root",
            "synthetic schema-2 records for cancelled/failed/pid-reuse/foreign/corrupt/identity cases; no user data involved",
            "denied/information-unavailable cases replace _win_process_details (OS query seam) or pass mutex_probe / patch _named_mutex_held; each subcase labels substitute=true; _pid_alive stays real OS query",
            "explicit now=... values for grace-window boundary checks; no artificial waiting for timeouts",
        ],
        "not_executed": [
            "full package build / PyInstaller / installer packaging",
            "real ArrayReader installer or any silent install",
            "real user LOCALAPPDATA / APPDATA / software_update_handoff / downloads cache",
            "external network requests",
            "Qt main window, recording, and main-window exit-count UI execution (covered by existing UI suites, referenced not executed)",
        ],
        "isolation_rule": "all tests set QT_QPA_PLATFORM=offscreen and redirect LOCALAPPDATA/APPDATA/TEMP/TMP into a fresh temp root; no real installer, no user process is terminated",
    }


# --- 01: legacy 1.3.1 -> 1.3.2 installer_started, new 1.3.3, then 1.3.4 ---------
def test_legacy_old_record_and_next_version():
    case = "01_legacy_old_record_and_next_version"
    ev = {"case": case, "source": "synthetic desensitised legacy record + fake spawn; real signed local plans"}
    with tempfile.TemporaryDirectory(prefix="case01_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        cache = tmp / "software_downloads"
        plan133, cache = _make_plan(tmp / "build133", "1.3.3", "1.3.2", cache_dir=cache)
        plan134, cache = _make_plan(tmp / "build134", "1.3.4", "1.3.3", cache_dir=cache)
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)
        sd = tmp / "handoff"
        paths = L.handoff_paths(state_dir=sd)
        root = paths["root"]
        dead = _dead_pids(3)
        old_epoch = time.time() - 4 * 3600
        old_ts = _utc_text(datetime.fromtimestamp(old_epoch, tz=timezone.utc))
        old_path = r"C:\Users\demo\AppData\Local\ArrayLab\ArrayReader\software_downloads\ArrayReader-1.3.2-win-x64-setup.exe"
        old_lock = {"schema": 1, "kind": L.LAUNCHER_LOCK_KIND, "identity": "1" * 64,
                    "original_pid": dead[0], "launcher_pid": dead[1], "timeout_seconds": 45.0,
                    "created_utc": old_ts, "script_path": str(paths["script"]),
                    "config_path": str(paths["config"]), "state_path": str(paths["state"]),
                    "log_path": str(paths["log"])}
        old_state = {"schema": 1, "kind": L.LAUNCHER_STATE_KIND, "identity": "1" * 64,
                     "installer_path": old_path, "filename": "ArrayReader-1.3.2-win-x64-setup.exe",
                     "version": "1.3.2", "current_version": "1.3.1", "channel": "stable",
                     "source": "https://example.invalid/stable.json", "asset_sha256": "2" * 64,
                     "bytes": 54783162, "original_pid": dead[0], "launcher_pid": dead[1],
                     "installer_pid": dead[2], "status": "installer_started", "code": "",
                     "message": "installer started interactively with no arguments",
                     "log_path": str(paths["log"]), "recovery_path": "", "updated_utc": old_ts}
        _write_pair(paths, old_lock, old_state)
        sentinel = "old handoff log sentinel (must be copied to archive/previous.log)\n"
        paths["log"].write_text(sentinel, encoding="utf-8")
        for p in (paths["lock"], paths["state"], paths["log"]):
            os.utime(p, (old_epoch, old_epoch))
        old_bytes = {k: Path(paths[k]).read_bytes() for k in ("lock", "state")}
        old_identity_ok = L._pid_alive(dead[0]) is False and L._pid_alive(dead[1]) is False and L._pid_alive(dead[2]) is False

        insp_old = L.inspect_handoff(state_dir=sd, plan=plan133, app_dir=app_s)
        ev_procs = insp_old["evidence"]["processes"]
        assert ev_procs
        assert all(p["verdict"] == "dead" and p["alive"] is False for p in ev_procs), ev_procs
        assert insp_old["state"] == "ended" and insp_old["code"] == "ended_installer_exited_after_start", insp_old
        assert insp_old["active"] is False and insp_old["reclaimable"] is True and insp_old["same_plan"] is False, insp_old
        assert insp_old["existing_schema"] == 1 and insp_old["evidence"]["mutex"] is None, insp_old
        assert L._lock_active(paths, 10.0, plan=plan133, app_dir=app_s) is False
        far = time.time() + 10 * 365 * 86400
        insp_far = L.inspect_handoff(state_dir=sd, plan=plan133, app_dir=app_s, now=far)
        assert insp_far["state"] == "ended" and insp_far["active"] is False, insp_far
        ev["legacy"] = {
            "old_schema": 1, "old_ts": old_ts, "old_record_mtime_age_seconds": round(time.time() - old_epoch, 1),
            "pids_alive_really": not old_identity_ok, "inspection": _inspection_brief(insp_old),
            "lock_active": False, "lock_active_with_future_now": False,
        }

        spawn1, calls1 = _fake_spawn_recorder()
        res133 = L.launch_update_handoff(plan133, pid=os.getpid(), cache_dir=cache, spawn=spawn1,
                                         notify=lambda _t, _m: None, timeout=10, state_dir=sd, app_dir=app_s)
        assert res133["ok"] is True and res133["started"] is True and res133["duplicate"] is False, res133
        assert len(calls1) == 1 and calls1[0][0].lower().endswith("powershell.exe"), calls1
        assert not any(x in calls1[0] for x in ("/S", "/VERYSILENT", "/SILENT", "/QUIET", "/SUPPRESSMSGBOXES", "-silent", "--silent")), calls1
        archive1 = _archive_summary(root)
        assert len(archive1) == 1, archive1
        a1 = archive1[0]
        assert a1["meta"].get("schema") == 1 and a1["meta"].get("kind") == "arrayreader.update.launcher.archive", a1
        assert a1["meta"].get("reason_code") == "ended_installer_exited_after_start", a1
        assert a1["meta"].get("identity") == "1" * 64 and a1["meta"].get("launch_token") == "", a1
        assert sorted(a1["meta"].get("moved") or []) == ["lock", "state"], a1
        assert "111111111111" in a1["name"] and a1["name"].endswith("-legacy"), a1["name"]
        assert "previous.log" in a1["files"], a1
        adir = root / L.HANDOFF_ARCHIVE_DIR / a1["name"]
        for key in ("lock", "state"):
            archived = adir / Path(paths[key]).name
            assert archived.is_file() and archived.read_bytes() == old_bytes[key], key
        assert (adir / "previous.log").read_text(encoding="utf-8") == sentinel
        new_lock = json.loads(Path(paths["lock"]).read_text(encoding="utf-8"))
        new_state = json.loads(Path(paths["state"]).read_text(encoding="utf-8"))
        token133 = new_state.get("launch_token")
        assert new_lock["schema"] == 2 and new_lock["identity"] == plan133["identity"], new_lock
        assert new_state["schema"] == 2 and new_state["identity"] == plan133["identity"], new_state
        assert token133 and new_lock.get("launch_token") == token133 and len(token133) == 32, token133
        assert new_lock.get("mutex_name", "").startswith("Local\\ArrayReader.UpdateHandoff."), new_lock
        assert new_state.get("status") == "starting" and new_state.get("app_dir") == app_s, new_state
        assert new_lock.get("app_dir") == app_s and new_lock.get("target_app_dir") == app_s, new_lock
        ev["new_133"] = {"archive": a1, "new_lock_schema": new_lock["schema"], "new_state_schema": new_state["schema"],
                         "identity": plan133["identity"], "token_prefix": token133[:8],
                         "mutex_name": new_lock.get("mutex_name"), "spawn_calls": len(calls1),
                         "script_sha256": _sha256_file(paths["script"]), "config_sha256": _sha256_file(paths["config"])}

        insp_active = L.inspect_handoff(state_dir=sd, plan=plan133, app_dir=app_s)
        assert insp_active["state"] == "active" and insp_active["active"] is True and insp_active["reclaimable"] is False, insp_active
        assert insp_active["same_plan"] is True and insp_active["duplicate_eligible"] is True, insp_active
        assert insp_active["code"] in ("active_launcher", "active_starting_grace"), insp_active
        before_dup = _handoff_snapshot(paths)
        spawn_forbid, calls_forbid = _forbidden_spawn()
        dup = L.launch_update_handoff(plan133, pid=os.getpid(), cache_dir=cache, spawn=spawn_forbid,
                                      notify=lambda _t, _m: None, timeout=10, state_dir=sd, app_dir=app_s)
        assert dup["duplicate"] is True and dup["started"] is False and dup["already_started"] is True, dup
        assert dup["identity"] == plan133["identity"] and dup["version"] == "1.3.3", dup
        assert calls_forbid == [] and len(calls1) == 1, calls_forbid
        after_dup = _handoff_snapshot(paths)
        assert not _changed_keys(before_dup, after_dup), _changed_keys(before_dup, after_dup)
        assert len(_archive_summary(root)) == 1

        before_busy = _handoff_snapshot(paths)
        busy = _expect_handoff_error(lambda: L.launch_update_handoff(
            plan134, pid=os.getpid(), cache_dir=cache, spawn=spawn_forbid, notify=lambda _t, _m: None,
            timeout=10, state_dir=sd, app_dir=app_s), "handoff_in_progress")
        assert busy.inspection["state"] == "active" and busy.inspection["code"] == insp_active["code"], busy.inspection
        assert Path(busy.state_path) == paths["state"] and calls_forbid == []
        after_busy = _handoff_snapshot(paths)
        assert not _changed_keys(before_busy, after_busy), _changed_keys(before_busy, after_busy)
        assert len(_archive_summary(root)) == 1
        ev["active_133"] = {"inspection": _inspection_brief(insp_active),
                            "duplicate": {k: dup.get(k) for k in ("ok", "started", "duplicate", "already_started", "status", "version")},
                            "different_plan_while_active": {"error_code": busy.code, "inspection_code": busy.inspection["code"]},
                            "spawn_calls_total": len(calls1), "forbidden_spawn_calls": len(calls_forbid)}

        # Simulate the next cycle: 1.3.3 installer finished, launcher process exited.
        dead2 = _dead_pids(2)
        lk = json.loads(Path(paths["lock"]).read_text(encoding="utf-8"))
        st = json.loads(Path(paths["state"]).read_text(encoding="utf-8"))
        for d in (lk, st):
            d["launcher_pid"] = dead2[0]
            d["monitor_pid"] = dead2[0]
            d["launcher_create_time_utc"] = ""
            d["launcher_exe"] = ""
        st["status"] = "installer_finished"
        st["installer_pid"] = None
        st["installer_tree"] = []
        st["updated_utc"] = old_ts
        L._atomic_write_json(paths["lock"], lk)
        L._atomic_write_json(paths["state"], st)
        prev133 = {k: Path(paths[k]).read_bytes() for k in ("lock", "state", "config")}
        insp_done = L.inspect_handoff(state_dir=sd, plan=plan133, app_dir=app_s)
        assert insp_done["state"] == "ended" and insp_done["code"] == "ended_installer_finished", insp_done
        assert insp_done["reclaimable"] is True and insp_done["same_plan"] is True, insp_done
        assert L._lock_active(paths, 10.0, plan=plan134, app_dir=app_s) is False

        spawn2, calls2 = _fake_spawn_recorder()
        res134 = L.launch_update_handoff(plan134, pid=os.getpid(), cache_dir=cache, spawn=spawn2,
                                         notify=lambda _t, _m: None, timeout=10, state_dir=sd, app_dir=app_s)
        assert res134["ok"] is True and res134["started"] is True and res134["duplicate"] is False, res134
        assert res134["identity"] == plan134["identity"] and len(calls2) == 1
        archive2 = _archive_summary(root)
        assert len(archive2) == 2, archive2
        a2 = next(a for a in archive2 if a["meta"].get("identity") == plan133["identity"])
        assert a2["meta"].get("reason_code") == "ended_installer_finished", a2
        assert sorted(a2["meta"].get("moved") or []) == ["config", "lock", "state"], a2
        a2dir = root / L.HANDOFF_ARCHIVE_DIR / a2["name"]
        for key in ("lock", "state", "config"):
            archived = a2dir / Path(paths[key]).name
            assert archived.is_file() and archived.read_bytes() == prev133[key], key
        assert "previous.log" in a2["files"]
        lock134 = json.loads(Path(paths["lock"]).read_text(encoding="utf-8"))
        state134 = json.loads(Path(paths["state"]).read_text(encoding="utf-8"))
        assert lock134["identity"] == plan134["identity"] and state134["identity"] == plan134["identity"], lock134
        assert state134["version"] == "1.3.4" and state134["status"] == "starting", state134
        assert lock134["launch_token"] and lock134["launch_token"] != token133, lock134.get("launch_token")
        assert state134["launch_token"] == lock134["launch_token"]
        ev["next_134"] = {"ended_133_inspection": _inspection_brief(insp_done),
                          "archive_133": {k: a2[k] for k in ("name", "files", "meta")},
                          "new_134": {"identity": plan134["identity"], "version": state134["version"],
                                      "token_changed": lock134["launch_token"] != token133, "spawn_calls": len(calls2)},
                          "archives_total": len(archive2)}
        _copy_artifacts(root, case)
        _write_evidence(case + ".json", ev)
    return {"legacy_state": insp_old["state"], "legacy_code": insp_old["code"], "archives": ev["next_134"]["archives_total"],
            "next_version": "1.3.4", "spawn_calls_fake": ev["new_133"]["spawn_calls"] + ev["next_134"]["new_134"]["spawn_calls"]}


# --- 10: fake spawn thread + process race ------------------------------------
def test_fake_spawn_thread_and_process_race():
    case = "10_fake_spawn_thread_and_process_race"
    ev = {"case": case, "source": "fake_spawn only (no process is created by launch); worker processes are real Python processes"}
    with tempfile.TemporaryDirectory(prefix="case10_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.0", "1.2.1")
        plan_b, _ = _make_plan(tmp / "build_b", "2.1.0", "1.2.1", cache_dir=cache)
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)

        # Two threads, same plan.
        sd = tmp / "handoff_threads"
        paths = L.handoff_paths(state_dir=sd)
        spawn, calls = _fake_spawn_recorder()
        barrier = threading.Barrier(2)
        t_results = []

        def thread_run():
            try:
                barrier.wait(timeout=10)
                r = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn,
                                            notify=lambda _t, _m: None, timeout=10, state_dir=sd, app_dir=app_s)
                t_results.append(("ok", r))
            except Exception as exc:
                t_results.append(("err", exc))

        threads = [threading.Thread(target=thread_run, name="handoff-race-%d" % i) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        assert all(not t.is_alive() for t in threads), "thread race did not finish"
        assert all(kind == "ok" for kind, _r in t_results), t_results
        rs = [r for _k, r in t_results]
        started = [r for r in rs if r.get("started")]
        dups = [r for r in rs if r.get("duplicate")]
        assert len(started) == 1 and len(dups) == 1, rs
        assert len(calls) == 1, ("same-plan thread race spawned more than once", len(calls))
        insp_threads = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s)
        assert insp_threads["state"] == "active" and insp_threads["active"] is True and insp_threads["same_plan"] is True, insp_threads
        assert len(_archive_summary(paths["root"])) == 0
        ev["same_plan_threads"] = {"started": len(started), "duplicate": len(dups), "fake_spawn_calls": len(calls),
                                   "lock_token": (L.read_handoff_state(state_dir=sd) or {}).get("launch_token"),
                                   "inspection": _inspection_brief(insp_threads)}
        _copy_artifacts(paths["root"], case + "/same_plan_threads")

        # Two threads, different plans: one starts, the other gets handoff_in_progress.
        sd2 = tmp / "handoff_threads_diff"
        spawn2, calls2 = _fake_spawn_recorder()
        barrier2 = threading.Barrier(2)
        t_results2 = []

        def thread_run_plan(p):
            try:
                barrier2.wait(timeout=10)
                r = L.launch_update_handoff(p, pid=os.getpid(), cache_dir=cache, spawn=spawn2,
                                            notify=lambda _t, _m: None, timeout=10, state_dir=sd2, app_dir=app_s)
                t_results2.append(("ok", p["version"], r))
            except Exception as exc:
                t_results2.append(("err", p["version"], exc))

        threads2 = [threading.Thread(target=thread_run_plan, args=(p,), name="handoff-diff-%d" % i)
                    for i, p in enumerate((plan, plan_b))]
        for t in threads2:
            t.start()
        for t in threads2:
            t.join(timeout=30)
        assert all(not t.is_alive() for t in threads2)
        errs = [(ver, exc) for kind, ver, exc in t_results2 if kind == "err"]
        oks = [(ver, r) for kind, ver, r in t_results2 if kind == "ok"]
        assert len(oks) == 1 and len(errs) == 1, t_results2
        assert len(calls2) == 1, calls2
        assert isinstance(errs[0][1], H.HandoffError) and errs[0][1].code == "handoff_in_progress", errs
        assert errs[0][1].inspection["state"] == "active"
        ev["different_plan_threads"] = {"winner_version": oks[0][1].get("version"),
                                        "loser_version": errs[0][0], "error_code": errs[0][1].code,
                                        "inspection_code": errs[0][1].inspection.get("code"), "fake_spawn_calls": len(calls2)}
        _copy_artifacts(paths2root := L.handoff_paths(state_dir=sd2)["root"], case + "/different_plan_threads")
        L.reset_handoff_state(state_dir=sd)
        L.reset_handoff_state(state_dir=sd2)

        # Two OS processes, same plan, simultaneous via start_at barrier.
        sd3 = tmp / "handoff_procs"
        start_at = time.time() + 0.9
        spec = {"plan": plan, "cache_dir": str(cache), "state_dir": str(sd3), "app_dir": app_s,
                "timeout": 10, "mode": "fake_race", "start_at": start_at}
        p1 = _start_worker(dict(spec))
        p2 = _start_worker(dict(spec))
        r1 = _finish_worker(p1)
        r2 = _finish_worker(p2)
        assert r1.get("spawn_count", -1) >= 0 and r2.get("spawn_count", -1) >= 0, (r1, r2)
        workers = [r1, r2]
        worker_started = [r for r in workers if r.get("ok") and r.get("started")]
        worker_dups = [r for r in workers if r.get("ok") and r.get("duplicate")]
        worker_errs = [r for r in workers if not r.get("ok")]
        total_worker_spawns = sum(int(r.get("spawn_count", 0)) for r in workers)
        assert not worker_errs, workers
        assert len(worker_started) == 1 and len(worker_dups) == 1, workers
        assert total_worker_spawns == 1, ("cross-process same-plan race spawned more than once", workers)
        _bump("fake_spawn_calls", total_worker_spawns)
        insp_procs = L.inspect_handoff(state_dir=sd3, plan=plan, app_dir=app_s)
        assert insp_procs["state"] == "active" and insp_procs["active"] is True and insp_procs["same_plan"] is True, insp_procs
        ev["same_plan_processes"] = {"workers": workers, "started": len(worker_started), "duplicate": len(worker_dups),
                                     "fake_spawn_calls_total": total_worker_spawns,
                                     "inspection": _inspection_brief(insp_procs)}
        paths3 = L.handoff_paths(state_dir=sd3)
        _copy_artifacts(paths3["root"], case + "/same_plan_processes")
        L.reset_handoff_state(state_dir=sd3)
        _write_evidence(case + ".json", ev)
    return {"thread_started": 1, "thread_duplicate": 1, "process_started": 1, "process_duplicate": 1,
            "fake_spawn_calls_total": len(calls) + len(calls2) + total_worker_spawns}


# --- 04: cancelled / failed ended records and real installer failure exit ----
def test_cancelled_failed_exit_retry():
    case = "04_cancelled_failed_exit_retry"
    ev = {"case": case, "synthetic": {}, "real_fail": {}}
    with tempfile.TemporaryDirectory(prefix="case04_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.2", "1.2.1")
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)
        dead = _dead_pids(2)
        old_ts = _utc_minus(4 * 3600)
        for status, expected_code in (("cancelled", "ended_cancelled"), ("failed", "ended_failed")):
            sd = tmp / ("handoff_" + status)
            paths = L.handoff_paths(state_dir=sd)
            root = paths["root"]
            token = ("c" if status == "cancelled" else "f") * 32
            mutex = L._handoff_mutex_name(paths)
            lock = _make_lock_doc(paths, plan["identity"], token=token, mutex_name=mutex, app_dir=app_s,
                                  target_app_dir=app_s, launcher_pid=dead[0], original_pid=dead[1], created_utc=old_ts)
            state = _make_state_doc(paths, plan["identity"], plan, token=token, mutex_name=mutex, app_dir=app_s,
                                    target_app_dir=app_s, status=status, launcher_pid=dead[0], installer_pid=None,
                                    original_pid=dead[1], updated_utc=old_ts,
                                    code="user_cancelled" if status == "cancelled" else "wait_timeout")
            _write_pair(paths, lock, state)
            insp = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s)
            assert insp["state"] == "ended" and insp["code"] == expected_code, insp
            assert insp["active"] is False and insp["reclaimable"] is True and insp["same_plan"] is True, insp
            assert L._lock_active(paths, 10.0, plan=plan, app_dir=app_s) is False
            old_bytes = {k: Path(paths[k]).read_bytes() for k in ("lock", "state")}
            spawn, calls = _fake_spawn_recorder()
            res = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn,
                                          notify=lambda _t, _m: None, timeout=10, state_dir=sd, app_dir=app_s)
            assert res["started"] is True and res["duplicate"] is False and len(calls) == 1, res
            arch = _archive_summary(root)
            assert len(arch) == 1 and arch[0]["meta"].get("reason_code") == expected_code, arch
            assert arch[0]["meta"].get("launch_token") == token, arch
            assert sorted(arch[0]["meta"].get("moved") or []) == ["lock", "state"], arch
            adir = root / L.HANDOFF_ARCHIVE_DIR / arch[0]["name"]
            for key in ("lock", "state"):
                assert (adir / Path(paths[key]).name).read_bytes() == old_bytes[key], key
            new_lock = json.loads(Path(paths["lock"]).read_text(encoding="utf-8"))
            new_state = json.loads(Path(paths["state"]).read_text(encoding="utf-8"))
            assert new_lock["launch_token"] != token and new_state["launch_token"] == new_lock["launch_token"]
            assert new_state["status"] == "starting" and new_state["identity"] == plan["identity"]
            ev["synthetic"][status] = {"expected_code": expected_code, "inspection": _inspection_brief(insp),
                                       "archive": arch[0], "new_token_differs": True, "fake_spawn_calls": 1}
            _copy_artifacts(root, case + "/" + status)
            L.reset_handoff_state(state_dir=sd)

        # Real standin in fail mode (returns exit code 2 immediately) via real monitor.
        _set_standin_mode(cache, "fail")
        _record_real_plan(case + "/fail", plan)
        sd = tmp / "handoff_real_fail"
        paths = L.handoff_paths(state_dir=sd)
        root = paths["root"]
        log = paths["log"]
        child = _spawn_fixture([sys.executable, "-B", "-c", "import time; time.sleep(0.8)"])
        notes = []
        try:
            before_start_lines = _log_count(log, "installer started interactively")
            res = L.launch_update_handoff(plan, pid=child.pid, cache_dir=cache, timeout=12,
                                          notify=lambda t, m: notes.append((t, m)), state_dir=sd, app_dir=app_s)
            assert res["ok"] is True and res["started"] is True and res["duplicate"] is False, res
            st_end = _wait_state(sd, {"installer_finished", "failed", "installer_monitor_failed"}, 14, "fail standin terminal")
            assert st_end["status"] == "installer_finished", st_end
            assert type(st_end.get("installer_pid")) is int and st_end["installer_pid"] > 0, st_end
            assert "outcome not verified" in str(st_end.get("message") or ""), st_end
            delta = _log_count(log, "installer started interactively") - before_start_lines
            assert delta == 1, ("fail-mode standin must have started exactly once", delta, _log_count(log, "installer started interactively"))
            _bump("standin_root_launches", delta)
            insp_end = _wait_inspect(sd, lambda i: i.get("state") == "ended", 12, "ended after fail standin",
                                     plan=plan, app_dir=app_s)
            assert insp_end["code"] == "ended_installer_finished", insp_end
            assert insp_end["active"] is False and insp_end["reclaimable"] is True, insp_end
            assert L._lock_active(paths, 10.0, plan=plan, app_dir=app_s) is False
            try:
                child.wait(timeout=8)
            except Exception:
                pass
            log_text = log.read_text(encoding="utf-8", errors="replace")
            assert "failed[" not in log_text, "fail-mode standin exit must not be misreported as launcher failure: " + log_text[-800:]
            # Retry the same version after the installer exit.
            old_bytes = {k: Path(paths[k]).read_bytes() for k in ("lock", "state", "config")}
            spawn2, calls2 = _fake_spawn_recorder()
            res2 = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn2,
                                           notify=lambda _t, _m: None, timeout=10, state_dir=sd, app_dir=app_s)
            assert res2["started"] is True and res2["duplicate"] is False and len(calls2) == 1, res2
            arch = _archive_summary(root)
            assert len(arch) == 1 and arch[0]["meta"].get("reason_code") == "ended_installer_finished", arch
            adir = root / L.HANDOFF_ARCHIVE_DIR / arch[0]["name"]
            for key in ("lock", "state", "config"):
                assert (adir / Path(paths[key]).name).read_bytes() == old_bytes[key], key
            new_lock = json.loads(Path(paths["lock"]).read_text(encoding="utf-8"))
            assert new_lock["launch_token"] != json.loads(old_bytes["lock"].decode("utf-8"))["launch_token"]
            ev["real_fail"] = {"terminal_state": _status_evidence(st_end), "inspection": _inspection_brief(insp_end),
                               "log_installer_start_count": delta, "log_has_failed_marker": "failed[" in log_text,
                               "retry_started": True, "retry_same_version": plan["version"], "archive": arch[0],
                               "fake_spawn_calls": 1}
            _copy_artifacts(root, case + "/real_fail")
        finally:
            _stop_fixture(child)
        _write_evidence(case + ".json", ev)
    return {"synthetic": {k: v["inspection"]["code"] for k, v in ev["synthetic"].items()},
            "real_fail_terminal": ev["real_fail"]["terminal_state"]["status"],
            "real_fail_installer_starts": ev["real_fail"]["log_installer_start_count"],
            "retry_same_version": True}


# --- 05: PID reuse with real live processes ----------------------------------
def test_pid_reuse_real_processes():
    case = "05_pid_reuse_real_processes"
    ev = {"case": case, "subcases": {}, "real_system_queries": True, "source": "real OS processes + real _probe_process"}
    with tempfile.TemporaryDirectory(prefix="case05_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.3", "1.2.1")
        _set_standin_mode(cache, "sleep")
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)
        dead = _dead_pids(2)
        old_ts = _utc_minus(4 * 3600)
        decoy = _spawn_fixture([sys.executable, "-B", "-c", "import time; time.sleep(30)"])
        standins = []
        try:
            probe = L._probe_process(decoy.pid)
            assert probe["alive"] is True and probe["access"] == "ok" and probe["create_time_utc"] and probe["exe"], probe
            assert not L._same_path(probe["exe"], plan["installer_path"])

            # R1: schema-2 record names a live PID whose image is NOT the recorded installer path.
            sd1 = tmp / "r1_path_mismatch"
            paths1 = L.handoff_paths(state_dir=sd1)
            root1 = paths1["root"]
            token1 = "1" * 32
            lock1 = _make_lock_doc(paths1, plan["identity"], token=token1, mutex_name="", app_dir=app_s,
                                   target_app_dir=app_s, launcher_pid=dead[0], original_pid=dead[1], created_utc=old_ts)
            state1 = _make_state_doc(paths1, plan["identity"], plan, token=token1, mutex_name="", app_dir=app_s,
                                     target_app_dir=app_s, status="installer_started", launcher_pid=dead[0],
                                     installer_pid=decoy.pid, installer_create_time_utc=probe["create_time_utc"],
                                     installer_exe=plan["installer_path"], original_pid=dead[1], updated_utc=old_ts)
            _write_pair(paths1, lock1, state1)
            insp1 = L.inspect_handoff(state_dir=sd1, plan=plan, app_dir=app_s)
            ins_ev1 = [p for p in insp1["evidence"]["processes"] if p["role"] == "installer"]
            assert len(ins_ev1) == 1 and ins_ev1[0]["alive"] is True and ins_ev1[0]["verdict"] == "reused", ins_ev1
            assert ins_ev1[0]["reason"] == "installer_image_mismatch", ins_ev1
            assert ins_ev1[0]["exe"] and not L._same_path(ins_ev1[0]["exe"], plan["installer_path"]), ins_ev1
            assert insp1["state"] == "ended" and insp1["active"] is False and insp1["reclaimable"] is True, insp1
            assert insp1["code"] == "ended_installer_exited_after_start", insp1
            assert L._lock_active(paths1, 10.0, plan=plan, app_dir=app_s) is False
            assert L._lock_active(paths1, 10.0, plan=plan, app_dir=app_s, now=time.time() + 10 * 365 * 86400) is False
            before1 = {k: Path(paths1[k]).read_bytes() for k in ("lock", "state")}
            spawn1, calls1 = _fake_spawn_recorder()
            res1 = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn1,
                                           notify=lambda _t, _m: None, timeout=10, state_dir=sd1, app_dir=app_s)
            assert res1["started"] is True and len(calls1) == 1, res1
            assert decoy.poll() is None, "live decoy process must not be killed or treated as owned"
            arch1 = _archive_summary(root1)
            assert len(arch1) == 1 and arch1[0]["meta"].get("reason_code") == "ended_installer_exited_after_start", arch1
            adir1 = root1 / L.HANDOFF_ARCHIVE_DIR / arch1[0]["name"]
            for key in ("lock", "state"):
                assert (adir1 / Path(paths1[key]).name).read_bytes() == before1[key]
            ev["subcases"]["schema2_path_mismatch"] = {
                "live_pid": decoy.pid, "actual_exe": probe["exe"], "recorded_installer_path": plan["installer_path"],
                "verdict": ins_ev1[0]["verdict"], "reason": ins_ev1[0]["reason"],
                "inspection": _inspection_brief(insp1), "retry_started_while_decoy_alive": True, "archive": arch1[0]["name"],
                "substitute": False,
            }
            _copy_artifacts(root1, case + "/r1_path_mismatch")

            # R2: schema-2 record matches path but creation time is reused/stale.
            standin2 = _spawn_fixture([plan["installer_path"]])
            standins.append(standin2)
            _bump("direct_standin_processes", 1)
            sp2 = L._probe_process(standin2.pid)
            assert sp2["alive"] is True and sp2["exe"] and L._same_path(sp2["exe"], plan["installer_path"]), sp2
            assert L._pid_alive(standin2.pid) is True
            sd2 = tmp / "r2_create_mismatch"
            paths2 = L.handoff_paths(state_dir=sd2)
            root2 = paths2["root"]
            token2 = "2" * 32
            lock2 = _make_lock_doc(paths2, plan["identity"], token=token2, mutex_name="", app_dir=app_s,
                                   target_app_dir=app_s, launcher_pid=dead[0], original_pid=dead[1], created_utc=old_ts)
            state2 = _make_state_doc(paths2, plan["identity"], plan, token=token2, mutex_name="", app_dir=app_s,
                                     target_app_dir=app_s, status="installer_started", launcher_pid=dead[0],
                                     installer_pid=standin2.pid, installer_create_time_utc="2020-01-01T00:00:00.000000Z",
                                     installer_exe=plan["installer_path"], original_pid=dead[1], updated_utc=old_ts)
            _write_pair(paths2, lock2, state2)
            insp2 = L.inspect_handoff(state_dir=sd2, plan=plan, app_dir=app_s)
            ins_ev2 = [p for p in insp2["evidence"]["processes"] if p["role"] == "installer"]
            assert ins_ev2 and ins_ev2[0]["alive"] is True and ins_ev2[0]["verdict"] == "reused", ins_ev2
            assert ins_ev2[0]["reason"] == "create_time_mismatch", ins_ev2
            assert insp2["state"] == "ended" and insp2["active"] is False and insp2["reclaimable"] is True, insp2
            assert L._lock_active(paths2, 10.0, plan=plan, app_dir=app_s) is False
            spawn2, calls2 = _fake_spawn_recorder()
            res2 = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn2,
                                           notify=lambda _t, _m: None, timeout=10, state_dir=sd2, app_dir=app_s)
            assert res2["started"] is True and len(calls2) == 1, res2
            assert standin2.poll() is None, "live standin process must not be killed by handoff cleanup"
            arch2 = _archive_summary(root2)
            assert len(arch2) == 1 and arch2[0]["meta"].get("reason_code") == "ended_installer_exited_after_start", arch2
            ev["subcases"]["schema2_create_time_mismatch"] = {
                "live_pid": standin2.pid, "actual_create_time_utc": sp2["create_time_utc"],
                "recorded_create_time_utc": "2020-01-01T00:00:00.000000Z",
                "actual_exe_matches_installer_path": True, "verdict": ins_ev2[0]["verdict"], "reason": ins_ev2[0]["reason"],
                "inspection": _inspection_brief(insp2), "retry_started_while_installer_alive": True,
                "archive": arch2[0]["name"], "substitute": False,
            }
            _copy_artifacts(root2, case + "/r2_create_mismatch")

            # R3: legacy schema-1 record with no creation time; same live installer path.
            standin3 = _spawn_fixture([plan["installer_path"]])
            standins.append(standin3)
            _bump("direct_standin_processes", 1)
            sp3 = L._probe_process(standin3.pid)
            assert sp3["alive"] is True and sp3["exe"] and L._same_path(sp3["exe"], plan["installer_path"]), sp3
            sd3 = tmp / "r3_legacy_window"
            paths3 = L.handoff_paths(state_dir=sd3)
            root3 = paths3["root"]
            lock3 = _make_lock_doc(paths3, plan["identity"], schema=1, launcher_pid=dead[0], original_pid=dead[1],
                                   created_utc=old_ts)
            state3 = _make_state_doc(paths3, plan["identity"], plan, schema=1, status="installer_started",
                                     launcher_pid=dead[0], installer_pid=standin3.pid, original_pid=dead[1],
                                     updated_utc=old_ts)
            _write_pair(paths3, lock3, state3)
            insp3_old = L.inspect_handoff(state_dir=sd3, plan=plan, app_dir=app_s)
            ins_ev3 = [p for p in insp3_old["evidence"]["processes"] if p["role"] == "installer"]
            assert ins_ev3 and ins_ev3[0]["alive"] is True and ins_ev3[0]["verdict"] == "reused", ins_ev3
            assert ins_ev3[0]["reason"] == "legacy_start_window_mismatch", ins_ev3
            assert insp3_old["state"] == "ended" and insp3_old["active"] is False, insp3_old
            assert L._lock_active(paths3, 10.0, plan=plan, app_dir=app_s) is False
            # Fresh legacy timestamps: same live PID/path is now inside the legacy start window => owned/active.
            fresh_ts = _utc_minus(5)
            lock3["created_utc"] = fresh_ts
            state3["updated_utc"] = fresh_ts
            L._atomic_write_json(paths3["lock"], lock3)
            L._atomic_write_json(paths3["state"], state3)
            insp3_fresh = L.inspect_handoff(state_dir=sd3, plan=plan, app_dir=app_s)
            ins_ev3b = [p for p in insp3_fresh["evidence"]["processes"] if p["role"] == "installer"]
            assert ins_ev3b and ins_ev3b[0]["verdict"] == "owned" and ins_ev3b[0]["reason"] == "", ins_ev3b
            assert insp3_fresh["state"] == "active" and insp3_fresh["code"] == "active_installer", insp3_fresh
            assert insp3_fresh["active"] is True and insp3_fresh["reclaimable"] is False and insp3_fresh["same_plan"] is True, insp3_fresh
            assert L._lock_active(paths3, 10.0, plan=plan, app_dir=app_s) is True
            assert L._lock_active(paths3, 10.0, plan=plan, app_dir=app_s, now=time.time() + 10 * 365 * 86400) is True
            spawn_dup, calls_dup = _forbidden_spawn()
            dup3 = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn_dup,
                                           notify=lambda _t, _m: None, timeout=10, state_dir=sd3, app_dir=app_s)
            assert dup3["duplicate"] is True and dup3["started"] is False and calls_dup == [], dup3
            assert len(_archive_summary(root3)) == 0
            # Back to stale timestamp: legacy PID reuse becomes ended and retry archives it.
            lock3["created_utc"] = old_ts
            state3["updated_utc"] = old_ts
            L._atomic_write_json(paths3["lock"], lock3)
            L._atomic_write_json(paths3["state"], state3)
            insp3_stale = L.inspect_handoff(state_dir=sd3, plan=plan, app_dir=app_s)
            assert insp3_stale["state"] == "ended" and insp3_stale["active"] is False, insp3_stale
            spawn3, calls3 = _fake_spawn_recorder()
            res3 = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn3,
                                           notify=lambda _t, _m: None, timeout=10, state_dir=sd3, app_dir=app_s)
            assert res3["started"] is True and len(calls3) == 1, res3
            assert standin3.poll() is None
            arch3 = _archive_summary(root3)
            assert len(arch3) == 1 and arch3[0]["meta"].get("reason_code") == "ended_installer_exited_after_start", arch3
            ev["subcases"]["legacy_installer_create_window"] = {
                "live_pid": standin3.pid, "actual_create_time_utc": sp3["create_time_utc"],
                "stale_inspection": _inspection_brief(insp3_old), "stale_verdict": ins_ev3[0]["verdict"],
                "stale_reason": ins_ev3[0]["reason"], "fresh_inspection": _inspection_brief(insp3_fresh),
                "fresh_verdict": ins_ev3b[0]["verdict"], "duplicate_when_fresh": True,
                "retry_started_while_installer_alive": True, "archive": arch3[0]["name"], "substitute": False,
            }
            _copy_artifacts(root3, case + "/r3_legacy_window")

            # R4: schema-2 positive control — matching live path + creation time is owned/active.
            standin4 = _spawn_fixture([plan["installer_path"]])
            standins.append(standin4)
            _bump("direct_standin_processes", 1)
            sp4 = L._probe_process(standin4.pid)
            assert sp4["alive"] is True and sp4["create_time_utc"] and sp4["exe"] and L._same_path(sp4["exe"], plan["installer_path"]), sp4
            sd4 = tmp / "r4_owned_positive"
            paths4 = L.handoff_paths(state_dir=sd4)
            root4 = paths4["root"]
            token4 = "4" * 32
            lock4 = _make_lock_doc(paths4, plan["identity"], token=token4, mutex_name="", app_dir=app_s,
                                   target_app_dir=app_s, launcher_pid=dead[0], original_pid=dead[1], created_utc=_utc_minus(60))
            state4 = _make_state_doc(paths4, plan["identity"], plan, token=token4, mutex_name="", app_dir=app_s,
                                     target_app_dir=app_s, status="installer_started", launcher_pid=dead[0],
                                     installer_pid=standin4.pid, installer_create_time_utc=sp4["create_time_utc"],
                                     installer_exe=plan["installer_path"], original_pid=dead[1], updated_utc=_utc_minus(60))
            _write_pair(paths4, lock4, state4)
            insp4 = L.inspect_handoff(state_dir=sd4, plan=plan, app_dir=app_s)
            ins_ev4 = [p for p in insp4["evidence"]["processes"] if p["role"] == "installer"]
            assert ins_ev4 and ins_ev4[0]["alive"] is True and ins_ev4[0]["verdict"] == "owned" and ins_ev4[0]["reason"] == "", ins_ev4
            assert insp4["state"] == "active" and insp4["code"] == "active_installer", insp4
            assert insp4["active"] is True and insp4["reclaimable"] is False and insp4["same_plan"] is True, insp4
            assert insp4["duplicate_eligible"] is True, insp4
            assert L._lock_active(paths4, 10.0, plan=plan, app_dir=app_s) is True
            assert L._lock_active(paths4, 10.0, plan=plan, app_dir=app_s, now=time.time() + 10 * 365 * 86400) is True
            spawn4, calls4 = _forbidden_spawn()
            dup4 = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn4,
                                           notify=lambda _t, _m: None, timeout=10, state_dir=sd4, app_dir=app_s)
            assert dup4["duplicate"] is True and dup4["started"] is False and calls4 == [], dup4
            assert len(_archive_summary(root4)) == 0
            # Terminate only our own direct standin fixture, then the same record becomes ended.
            _stop_fixture(standin4)
            _wait_for(lambda: not L._pid_alive(standin4.pid), 8, 0.05, "direct standin fixture exit")
            insp4_ended = _wait_inspect(sd4, lambda i: i.get("state") == "ended", 8, "owned installer fixture exit",
                                        plan=plan, app_dir=app_s)
            assert insp4_ended["code"] == "ended_installer_exited_after_start", insp4_ended
            assert L._lock_active(paths4, 10.0, plan=plan, app_dir=app_s) is False
            ev["subcases"]["schema2_owned_positive_control"] = {
                "live_pid": standin4.pid, "actual_create_time_utc": sp4["create_time_utc"],
                "verdict": ins_ev4[0]["verdict"], "inspection": _inspection_brief(insp4),
                "duplicate_when_owned": True, "after_fixture_exit": _inspection_brief(insp4_ended), "substitute": False,
            }
            _copy_artifacts(root4, case + "/r4_owned_positive")
        finally:
            _stop_fixture(decoy)
            for s in standins:
                _stop_fixture(s)
        _write_evidence(case + ".json", ev)
    def _sub_summary(name, v):
        if name == "legacy_installer_create_window":
            return {"stale_verdict": v.get("stale_verdict"), "stale_reason": v.get("stale_reason"),
                    "fresh_verdict": v.get("fresh_verdict"),
                    "stale_inspection_code": (v.get("stale_inspection") or {}).get("code"),
                    "fresh_inspection_code": (v.get("fresh_inspection") or {}).get("code")}
        return {"verdict": v.get("verdict"), "reason": v.get("reason"),
                "inspection_code": (v.get("inspection") or {}).get("code")}

    return {"subcases": {k: _sub_summary(k, v) for k, v in ev["subcases"].items()}}


# --- 06: denied / information unavailable => uncertain, keep protection ------
def test_denied_unknown_uncertain():
    case = "06_denied_unknown_uncertain"
    ev = {"case": case, "subcases": {}, "source": "real live OS process + real _pid_alive; OS detail query substituted where labeled"}
    with tempfile.TemporaryDirectory(prefix="case06_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.0", "1.2.1")
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)
        dead = _dead_pids(2)
        old_ts = _utc_minus(4 * 3600)
        decoy = _spawn_fixture([sys.executable, "-B", "-c", "import time; time.sleep(30)"])
        orig_details = L._win_process_details
        orig_mutex_held = L._named_mutex_held
        try:
            probe = L._probe_process(decoy.pid)
            assert probe["alive"] is True and probe["create_time_utc"] and probe["exe"], probe

            # R1: OS query says access denied while real _pid_alive says alive.
            L._win_process_details = lambda pid: {"access": "denied", "create_time_utc": "", "exe": ""}
            sd1 = tmp / "r1_denied"
            paths1 = L.handoff_paths(state_dir=sd1)
            root1 = paths1["root"]
            token1 = "d" * 32
            lock1 = _make_lock_doc(paths1, plan["identity"], token=token1, mutex_name="", app_dir=app_s,
                                   target_app_dir=app_s, launcher_pid=dead[0], original_pid=dead[1], created_utc=old_ts)
            state1 = _make_state_doc(paths1, plan["identity"], plan, token=token1, mutex_name="", app_dir=app_s,
                                     target_app_dir=app_s, status="installer_started", launcher_pid=dead[0],
                                     installer_pid=decoy.pid, installer_create_time_utc=probe["create_time_utc"],
                                     installer_exe=plan["installer_path"], original_pid=dead[1], updated_utc=old_ts)
            _write_pair(paths1, lock1, state1)
            insp1 = L.inspect_handoff(state_dir=sd1, plan=plan, app_dir=app_s)
            ins1 = [p for p in insp1["evidence"]["processes"] if p["role"] == "installer"]
            assert ins1 and ins1[0]["alive"] is True and ins1[0]["access"] == "denied" and ins1[0]["verdict"] == "unknown", ins1
            assert ins1[0]["reason"] == "access_denied", ins1
            assert insp1["state"] == "uncertain" and insp1["code"] == "handoff_process_unknown", insp1
            assert insp1["active"] is True and insp1["reclaimable"] is False and insp1["duplicate_eligible"] is False, insp1
            assert insp1["same_plan"] is True, insp1
            assert L._lock_active(paths1, 10.0, plan=plan, app_dir=app_s) is True
            assert L._lock_active(paths1, 10.0, plan=plan, app_dir=app_s, now=time.time() + 10 * 365 * 86400) is True
            snap1 = _handoff_snapshot(paths1)
            exc_lock1 = _expect_handoff_error(lambda: L._acquire_launch_lock(
                paths1, plan, os.getpid(), 10.0, app_dir=app_s, mutex_probe=lambda _n: False), "handoff_uncertain")
            assert exc_lock1.inspection["state"] == "uncertain" and exc_lock1.inspection["code"] == "handoff_process_unknown", exc_lock1.inspection
            assert not _changed_keys(snap1, _handoff_snapshot(paths1)), _changed_keys(snap1, _handoff_snapshot(paths1))
            spawn1, calls1 = _forbidden_spawn()
            exc_launch1 = _expect_handoff_error(lambda: L.launch_update_handoff(
                plan, pid=os.getpid(), cache_dir=cache, spawn=spawn1, notify=lambda _t, _m: None,
                timeout=10, state_dir=sd1, app_dir=app_s), "handoff_uncertain")
            assert exc_launch1.inspection["code"] == "handoff_process_unknown", exc_launch1.inspection
            assert Path(exc_launch1.state_path) == paths1["state"] and calls1 == []
            snap1b = _handoff_snapshot(paths1)
            assert not _changed_keys(snap1, snap1b), _changed_keys(snap1, snap1b)
            assert snap1b["archive"] == [] and not (root1 / L.HANDOFF_ARCHIVE_DIR).exists()
            ev["subcases"]["access_denied"] = {
                "substitute": "_win_process_details returns access=denied (OS query seam); _pid_alive real OS",
                "real_pid_alive": L._pid_alive(decoy.pid), "inspection": _inspection_brief(insp1),
                "lock_error": exc_lock1.code, "launch_error": exc_launch1.code, "files_unchanged": True, "archive_created": False,
            }
            _copy_artifacts(root1, case + "/r1_denied")

            # Restore real OS query: same live PID is now a reused PID (python image != installer path) => ended.
            L._win_process_details = orig_details
            insp1_real = L.inspect_handoff(state_dir=sd1, plan=plan, app_dir=app_s)
            ins1_real = [p for p in insp1_real["evidence"]["processes"] if p["role"] == "installer"]
            assert ins1_real and ins1_real[0]["verdict"] == "reused" and ins1_real[0]["reason"] == "installer_image_mismatch", ins1_real
            assert insp1_real["state"] == "ended" and insp1_real["active"] is False and insp1_real["reclaimable"] is True, insp1_real
            assert L._lock_active(paths1, 10.0, plan=plan, app_dir=app_s) is False
            spawn1r, calls1r = _fake_spawn_recorder()
            res1r = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn1r,
                                            notify=lambda _t, _m: None, timeout=10, state_dir=sd1, app_dir=app_s)
            assert res1r["started"] is True and len(calls1r) == 1, res1r
            assert decoy.poll() is None, "uncertainty resolution must not kill the live process"
            arch1 = _archive_summary(root1)
            assert len(arch1) == 1 and arch1[0]["meta"].get("reason_code") == "ended_installer_exited_after_start", arch1
            ev["subcases"]["access_denied"]["resolved_with_real_query"] = {
                "inspection": _inspection_brief(insp1_real), "retry_started": True, "live_process_still_alive": True,
                "archive": arch1[0]["name"],
            }

            # R2: information unavailable (query returns no exe / no create time) => uncertain.
            L._win_process_details = lambda pid: {"access": "unknown", "create_time_utc": "", "exe": ""}
            sd2 = tmp / "r2_info_unavailable"
            paths2 = L.handoff_paths(state_dir=sd2)
            token2 = "e" * 32
            lock2 = _make_lock_doc(paths2, plan["identity"], token=token2, mutex_name="", app_dir=app_s,
                                   target_app_dir=app_s, launcher_pid=dead[0], original_pid=dead[1], created_utc=old_ts)
            state2 = _make_state_doc(paths2, plan["identity"], plan, token=token2, mutex_name="", app_dir=app_s,
                                     target_app_dir=app_s, status="installer_started", launcher_pid=dead[0],
                                     installer_pid=decoy.pid, installer_create_time_utc=probe["create_time_utc"],
                                     installer_exe=plan["installer_path"], original_pid=dead[1], updated_utc=old_ts)
            _write_pair(paths2, lock2, state2)
            insp2 = L.inspect_handoff(state_dir=sd2, plan=plan, app_dir=app_s)
            ins2 = [p for p in insp2["evidence"]["processes"] if p["role"] == "installer"]
            assert ins2 and ins2[0]["alive"] is True and ins2[0]["access"] == "unknown" and ins2[0]["verdict"] == "unknown", ins2
            assert ins2[0]["reason"] in ("create_time_unavailable", "image_unavailable"), ins2
            assert insp2["state"] == "uncertain" and insp2["code"] == "handoff_process_unknown", insp2
            assert insp2["active"] is True and insp2["reclaimable"] is False, insp2
            snap2 = _handoff_snapshot(paths2)
            exc2 = _expect_handoff_error(lambda: L._acquire_launch_lock(
                paths2, plan, os.getpid(), 10.0, app_dir=app_s, mutex_probe=lambda _n: False), "handoff_uncertain")
            assert exc2.inspection["code"] == "handoff_process_unknown", exc2.inspection
            assert not _changed_keys(snap2, _handoff_snapshot(paths2))
            ev["subcases"]["info_unavailable"] = {
                "substitute": "_win_process_details returns access=unknown, empty exe/create; _pid_alive real OS",
                "verdict": ins2[0]["verdict"], "reason": ins2[0]["reason"], "inspection": _inspection_brief(insp2),
                "lock_error": exc2.code, "files_unchanged": True,
            }
            _copy_artifacts(paths2["root"], case + "/r2_info_unavailable")

            # R3: launcher role info unavailable => uncertain too.
            sd3 = tmp / "r3_launcher_unknown"
            paths3 = L.handoff_paths(state_dir=sd3)
            token3 = "u" * 32
            lock3 = _make_lock_doc(paths3, plan["identity"], token=token3, mutex_name="", app_dir=app_s,
                                   target_app_dir=app_s, launcher_pid=decoy.pid, original_pid=dead[1], created_utc=old_ts)
            state3 = _make_state_doc(paths3, plan["identity"], plan, token=token3, mutex_name="", app_dir=app_s,
                                     target_app_dir=app_s, status="waiting", launcher_pid=decoy.pid, installer_pid=None,
                                     original_pid=dead[1], updated_utc=_utc_minus(5),
                                     message="waiting for the original process to exit")
            _write_pair(paths3, lock3, state3)
            insp3 = L.inspect_handoff(state_dir=sd3, plan=plan, app_dir=app_s)
            lv3 = [p for p in insp3["evidence"]["processes"] if p["role"] == "launcher"]
            assert lv3 and lv3[0]["alive"] is True and lv3[0]["verdict"] == "unknown" and lv3[0]["reason"] == "image_unavailable", lv3
            assert insp3["state"] == "uncertain" and insp3["code"] == "handoff_process_unknown", insp3
            assert insp3["active"] is True and insp3["reclaimable"] is False, insp3
            ev["subcases"]["launcher_info_unavailable"] = {
                "substitute": "_win_process_details returns access=unknown, empty exe/create; _pid_alive real OS",
                "verdict": lv3[0]["verdict"], "reason": lv3[0]["reason"], "inspection": _inspection_brief(insp3),
            }
            _copy_artifacts(paths3["root"], case + "/r3_launcher_unknown")
            L._win_process_details = orig_details

            # R4: mutex ownership cannot be determined => uncertain handoff_access_denied, keep files.
            sd4 = tmp / "r4_mutex_unknown"
            paths4 = L.handoff_paths(state_dir=sd4)
            token4 = "m" * 32
            mutex4 = L._handoff_mutex_name(paths4)
            lock4 = _make_lock_doc(paths4, plan["identity"], token=token4, mutex_name=mutex4, app_dir=app_s,
                                   target_app_dir=app_s, launcher_pid=dead[0], original_pid=dead[1], created_utc=old_ts)
            state4 = _make_state_doc(paths4, plan["identity"], plan, token=token4, mutex_name=mutex4, app_dir=app_s,
                                     target_app_dir=app_s, status="installer_started", launcher_pid=dead[0],
                                     installer_pid=None, original_pid=dead[1], updated_utc=old_ts)
            _write_pair(paths4, lock4, state4)
            insp4_real = L.inspect_handoff(state_dir=sd4, plan=plan, app_dir=app_s)
            assert insp4_real["state"] == "ended" and insp4_real["active"] is False, insp4_real
            insp4 = L.inspect_handoff(state_dir=sd4, plan=plan, app_dir=app_s, mutex_probe=lambda _n: None)
            assert insp4["state"] == "uncertain" and insp4["code"] == "handoff_access_denied", insp4
            assert insp4["active"] is True and insp4["reclaimable"] is False, insp4
            assert insp4["evidence"]["mutex"] == {"name": mutex4, "held": None}, insp4["evidence"]["mutex"]
            assert L._lock_active(paths4, 10.0, plan=plan, app_dir=app_s, mutex_probe=lambda _n: None) is True
            snap4 = _handoff_snapshot(paths4)
            exc4 = _expect_handoff_error(lambda: L._acquire_launch_lock(
                paths4, plan, os.getpid(), 10.0, app_dir=app_s, mutex_probe=lambda _n: None), "handoff_uncertain")
            assert exc4.code == "handoff_uncertain" and exc4.inspection["code"] == "handoff_access_denied", exc4.inspection
            assert not _changed_keys(snap4, _handoff_snapshot(paths4))
            L._named_mutex_held = lambda _name: None
            try:
                insp4_os = L.inspect_handoff(state_dir=sd4, plan=plan, app_dir=app_s)
                assert insp4_os["state"] == "uncertain" and insp4_os["code"] == "handoff_access_denied", insp4_os
            finally:
                L._named_mutex_held = orig_mutex_held
            ev["subcases"]["mutex_unknown"] = {
                "substitute": "mutex_probe returns None / patched _named_mutex_held returns None (OS access-denied seam); real mutex-free baseline inspection=ended",
                "mutex_name": mutex4, "baseline_real_inspection": _inspection_brief(insp4_real),
                "inspection": _inspection_brief(insp4), "lock_error": exc4.code,
                "inspection_error_code": exc4.inspection["code"], "files_unchanged": True,
            }
            _copy_artifacts(paths4["root"], case + "/r4_mutex_unknown")
        finally:
            L._win_process_details = orig_details
            L._named_mutex_held = orig_mutex_held
            _stop_fixture(decoy)
        _write_evidence(case + ".json", ev)
    return {"subcases": {k: {"code": (v.get("inspection") or {}).get("code"), "substitute": v.get("substitute")} for k, v in ev["subcases"].items()}}


# --- 07: incomplete / corrupt / identity mismatch => uncertain ----------------
def test_corrupt_incomplete_identity_uncertain():
    case = "07_corrupt_incomplete_identity_uncertain"
    ev = {"case": case, "subcases": {}, "source": "synthetic records; unreadable cases use real OS PermissionError on a directory"}
    with tempfile.TemporaryDirectory(prefix="case07_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.0", "1.2.1")
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)
        dead = _dead_pids(2)
        old_ts = _utc_minus(4 * 3600)
        far = time.time() + 10 * 365 * 86400

        def base_for(sd):
            paths = L.handoff_paths(state_dir=sd)
            token = "b" * 32
            lock = _make_lock_doc(paths, plan["identity"], token=token, mutex_name="", app_dir=app_s,
                                  target_app_dir=app_s, launcher_pid=dead[0], original_pid=dead[1], created_utc=old_ts)
            state = _make_state_doc(paths, plan["identity"], plan, token=token, mutex_name="", app_dir=app_s,
                                    target_app_dir=app_s, status="installer_started", launcher_pid=dead[0],
                                    installer_pid=None, original_pid=dead[1], updated_utc=old_ts)
            return paths, lock, state

        sd0 = tmp / "baseline"
        paths0, lock0, state0 = base_for(sd0)
        _write_pair(paths0, lock0, state0)
        insp0 = L.inspect_handoff(state_dir=sd0, plan=plan, app_dir=app_s)
        assert insp0["state"] == "ended" and insp0["active"] is False and insp0["reclaimable"] is True, insp0
        ev["baseline_ended"] = _inspection_brief(insp0)

        def w_state_missing(paths, lock, state):
            paths["state"].unlink()

        def w_lock_truncated(paths, lock, state):
            paths["lock"].write_text('{"schema": 2, "kind": "arrayreader.update.launcher.lock",', encoding="utf-8")

        def w_state_truncated(paths, lock, state):
            paths["state"].write_text('{"schema": 2, "status": "installer_started"', encoding="utf-8")

        def w_state_empty(paths, lock, state):
            paths["state"].write_text("", encoding="utf-8")

        def w_state_not_object(paths, lock, state):
            paths["state"].write_text("[1, 2, 3]", encoding="utf-8")

        def w_schema_unsupported(paths, lock, state):
            lock["schema"] = 3
            state["schema"] = 3
            L._atomic_write_json(paths["lock"], lock)
            L._atomic_write_json(paths["state"], state)

        def w_kind_mismatch(paths, lock, state):
            state["kind"] = "arrayreader.update.launcher.other"
            L._atomic_write_json(paths["state"], state)

        def w_identity_missing(paths, lock, state):
            state["identity"] = ""
            L._atomic_write_json(paths["state"], state)

        def w_identity_mismatch(paths, lock, state):
            lock["identity"] = "c" * 64
            L._atomic_write_json(paths["lock"], lock)

        def w_installer_path_relative(paths, lock, state):
            state["installer_path"] = "relative/setup.exe"
            state["filename"] = "setup.exe"
            state["recovery_path"] = "relative/setup.exe"
            L._atomic_write_json(paths["state"], state)

        def w_unreadable_lock_dir(paths, lock, state):
            paths["lock"].unlink()
            paths["lock"].mkdir()
            (paths["lock"] / "marker.txt").write_text("lock-dir-marker", encoding="utf-8")

        def w_unreadable_state_dir(paths, lock, state):
            paths["state"].unlink()
            paths["state"].mkdir()
            (paths["state"] / "marker.txt").write_text("state-dir-marker", encoding="utf-8")

        subcases = [
            ("state_missing", w_state_missing, ("handoff_state_missing",), None, "synthetic: lock present, state removed"),
            ("lock_truncated_corrupt", w_lock_truncated, ("handoff_state_corrupt",), "lock", "synthetic truncated lock JSON"),
            ("state_truncated_corrupt", w_state_truncated, ("handoff_state_corrupt",), "state", "synthetic truncated state JSON"),
            ("state_empty_corrupt", w_state_empty, ("handoff_state_corrupt",), "state", "synthetic empty state file"),
            ("state_not_object", w_state_not_object, ("handoff_state_corrupt",), "state", "synthetic non-object state JSON"),
            ("schema_unsupported", w_schema_unsupported, ("handoff_state_corrupt",), "lock", "synthetic schema=3"),
            ("kind_mismatch", w_kind_mismatch, ("handoff_state_corrupt",), "state", "synthetic wrong state kind"),
            ("identity_missing", w_identity_missing, ("handoff_state_corrupt",), "state", "synthetic empty identity"),
            ("identity_mismatch", w_identity_mismatch, ("handoff_state_corrupt",), None, "synthetic lock/state identity differ"),
            ("installer_path_relative", w_installer_path_relative, ("handoff_state_corrupt",), "installer_path", "synthetic relative installer_path"),
            ("unreadable_lock_dir", w_unreadable_lock_dir, ("handoff_record_unreadable",), "lock", "real OS PermissionError: lock path is a directory"),
            ("unreadable_state_dir", w_unreadable_state_dir, ("handoff_record_unreadable",), "state", "real OS PermissionError: state path is a directory"),
        ]
        for name, writer, expected_codes, expected_field, source_note in subcases:
            sd = tmp / name
            paths, lock, state = base_for(sd)
            _write_pair(paths, lock, state)
            writer(paths, lock, state)
            marker = None
            for mk in ("lock", "state"):
                mp = Path(paths[mk]) / "marker.txt"
                if mp.is_file():
                    marker = (mk, mp.read_text(encoding="utf-8"))
            snap_before = _handoff_snapshot(paths)
            insp = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s)
            assert insp["state"] == "uncertain", (name, insp)
            assert insp["code"] in expected_codes, (name, expected_codes, insp)
            assert insp["active"] is True and insp["reclaimable"] is False and insp["duplicate_eligible"] is False, (name, insp)
            if expected_field is not None:
                assert insp.get("corrupt_field") == expected_field, (name, expected_field, insp.get("corrupt_field"), insp.get("detail"))
            insp_future = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s, now=far)
            assert insp_future["state"] == "uncertain" and insp_future["active"] is True, (name, insp_future)
            assert L._lock_active(paths, 10.0, plan=plan, app_dir=app_s) is True, name
            assert L._lock_active(paths, 10.0, plan=plan, app_dir=app_s, now=far) is True, name
            exc_lock = _expect_handoff_error(lambda: L._acquire_launch_lock(
                paths, plan, os.getpid(), 10.0, app_dir=app_s, mutex_probe=lambda _n: False), "handoff_uncertain")
            assert exc_lock.inspection["state"] == "uncertain" and exc_lock.inspection["code"] in expected_codes, (name, exc_lock.inspection)
            spawn, calls = _forbidden_spawn()
            exc_launch = _expect_handoff_error(lambda: L.launch_update_handoff(
                plan, pid=os.getpid(), cache_dir=cache, spawn=spawn, notify=lambda _t, _m: None,
                timeout=10, state_dir=sd, app_dir=app_s), "handoff_uncertain")
            assert exc_launch.inspection["code"] in expected_codes, (name, exc_launch.inspection)
            assert Path(exc_launch.state_path) == paths["state"] and calls == [], name
            snap_after = _handoff_snapshot(paths)
            assert snap_after == snap_before, (name, _changed_keys(snap_before, snap_after), snap_before.get("root_entries"), snap_after.get("root_entries"))
            assert snap_after["archive"] == [] and not (Path(paths["root"]) / L.HANDOFF_ARCHIVE_DIR).exists(), name
            if marker is not None:
                assert (Path(paths[marker[0]]) / "marker.txt").read_text(encoding="utf-8") == marker[1], name
            ev["subcases"][name] = {
                "source": source_note, "expected_codes": list(expected_codes), "inspection": _inspection_brief(insp),
                "inspection_future_now_still_uncertain": True, "lock_active": True,
                "lock_error": exc_lock.code, "launch_error": exc_launch.code, "files_unchanged": True,
                "archive_created": False, "substitute": False,
            }
            _copy_artifacts(paths["root"], case + "/" + name)

        # Documented boundary: a valid state-only record (lock deleted externally) is evaluated on process evidence.
        sdb = tmp / "state_only_boundary"
        pathsb, lockb, stateb = base_for(sdb)
        _write_pair(pathsb, lockb, stateb)
        pathsb["lock"].unlink()
        inspb = L.inspect_handoff(state_dir=sdb, plan=plan, app_dir=app_s)
        assert inspb["state"] == "ended" and inspb["code"] == "ended_installer_exited_after_start" and inspb["reclaimable"] is True, inspb
        assert L._lock_active(pathsb, 10.0, plan=plan, app_dir=app_s) is False
        ev["boundary_state_only"] = {
            "note": "lock removed externally while state has status installer_started with all-dead PIDs; implementation evaluates process evidence and classifies ended (reclaimable). Lock-present/state-missing and corrupt/partial records stay uncertain.",
            "inspection": _inspection_brief(inspb), "lock_active": False,
        }
        _write_evidence(case + ".json", ev)
    return {"subcases": {k: v["inspection"]["code"] for k, v in ev["subcases"].items()},
            "boundary_state_only": ev["boundary_state_only"]["inspection"]["code"]}


# --- 08: foreign app_dir and out-of-root paths => foreign, never cleaned -----
def test_foreign_app_dir_and_paths():
    case = "08_foreign_app_dir_and_paths"
    ev = {"case": case, "subcases": {}}
    with tempfile.TemporaryDirectory(prefix="case08_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.0", "1.2.1")
        install_dir = tmp / "this-install"
        install_dir.mkdir()
        other_dir = tmp / "other-install"
        other_dir.mkdir()
        app_s = H.canonical_app_dir(install_dir)
        other_s = H.canonical_app_dir(other_dir)
        dead = _dead_pids(2)
        old_ts = _utc_minus(4 * 3600)
        far = time.time() + 10 * 365 * 86400
        victim_dir = tmp / "victim"
        victim_dir.mkdir()
        victim = victim_dir / "ArrayReader_UpdateHandoff.state.json"
        victim_sentinel = "victim state sentinel: must never be cleaned or moved\n"
        victim.write_text(victim_sentinel, encoding="utf-8")
        other_root = tmp / "other_handoff_root"
        other_root.mkdir()
        other_root_sentinel = other_root / "decoy.json"
        other_root_sentinel.write_text("other-root decoy sentinel\n", encoding="utf-8")

        def base_for(sd, app=app_s, target=app_s):
            paths = L.handoff_paths(state_dir=sd)
            token = "f" * 32
            mutex = L._handoff_mutex_name(paths)
            lock = _make_lock_doc(paths, plan["identity"], token=token, mutex_name=mutex, app_dir=app,
                                  target_app_dir=target, launcher_pid=dead[0], original_pid=dead[1], created_utc=old_ts)
            state = _make_state_doc(paths, plan["identity"], plan, token=token, mutex_name=mutex, app_dir=app,
                                    target_app_dir=target, status="installer_started", launcher_pid=dead[0],
                                    installer_pid=None, original_pid=dead[1], updated_utc=old_ts)
            return paths, lock, state

        def w_none(paths, lock, state):
            pass

        def w_state_path_outside(paths, lock, state):
            state["state_path"] = str(victim)
            L._atomic_write_json(paths["state"], state)

        def w_handoff_root_other(paths, lock, state):
            state["handoff_root"] = str(other_root)
            L._atomic_write_json(paths["state"], state)

        def w_config_path_inside_mismatch(paths, lock, state):
            lock["config_path"] = str(paths["state"])
            L._atomic_write_json(paths["lock"], lock)

        subcases = [
            ("foreign_app_dir_both", dict(app=other_s, target=other_s), w_none, "handoff_foreign_instance", "app_dir"),
            ("foreign_target_app_dir_only", dict(app=app_s, target=other_s), w_none, "handoff_foreign_instance", "target_app_dir"),
            ("state_path_outside_root", dict(app=app_s, target=app_s), w_state_path_outside, "handoff_foreign_paths", "outside the handoff root"),
            ("handoff_root_other", dict(app=app_s, target=app_s), w_handoff_root_other, "handoff_foreign_paths", "handoff_root does not match"),
            ("config_path_inside_mismatch", dict(app=app_s, target=app_s), w_config_path_inside_mismatch, "handoff_foreign_paths", "config_path does not match"),
        ]
        for name, app_kw, writer, expected_code, expected_detail in subcases:
            sd = tmp / name
            paths, lock, state = base_for(sd, **app_kw)
            _write_pair(paths, lock, state)
            writer(paths, lock, state)
            snap_before = _handoff_snapshot(paths)
            victim_before = _sha256_file(victim)
            other_before = _sha256_file(other_root_sentinel)
            insp = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s)
            assert insp["state"] == "foreign" and insp["code"] == expected_code, (name, insp)
            assert insp["active"] is True and insp["reclaimable"] is False and insp["foreign"] is True, (name, insp)
            assert expected_detail in str(insp.get("detail") or ""), (name, expected_detail, insp.get("detail"))
            if expected_code == "handoff_foreign_instance":
                assert insp["same_plan"] is True, (name, insp.get("same_plan"))
            else:
                # Path-ownership failures return before identity/same_plan are derived; only foreign/preserve semantics are contractual here.
                assert insp.get("same_plan") is False, (name, insp.get("same_plan"))
            assert L._lock_active(paths, 10.0, plan=plan, app_dir=app_s) is True, name
            assert L._lock_active(paths, 10.0, plan=plan, app_dir=app_s, now=far) is True, name
            exc_lock = _expect_handoff_error(lambda: L._acquire_launch_lock(
                paths, plan, os.getpid(), 10.0, app_dir=app_s, mutex_probe=lambda _n: False), "handoff_foreign")
            assert exc_lock.inspection["state"] == "foreign" and exc_lock.inspection["code"] == expected_code, (name, exc_lock.inspection)
            spawn, calls = _forbidden_spawn()
            exc_launch = _expect_handoff_error(lambda: L.launch_update_handoff(
                plan, pid=os.getpid(), cache_dir=cache, spawn=spawn, notify=lambda _t, _m: None,
                timeout=10, state_dir=sd, app_dir=app_s), "handoff_foreign")
            assert exc_launch.inspection["code"] == expected_code, (name, exc_launch.inspection)
            assert Path(exc_launch.state_path) == paths["state"] and calls == [], name
            snap_after = _handoff_snapshot(paths)
            assert snap_after == snap_before, (name, _changed_keys(snap_before, snap_after))
            assert snap_after["archive"] == [] and not (Path(paths["root"]) / L.HANDOFF_ARCHIVE_DIR).exists(), name
            assert _sha256_file(victim) == victim_before and victim.read_text(encoding="utf-8") == victim_sentinel, name
            assert _sha256_file(other_root_sentinel) == other_before, name
            extra = {}
            if name == "foreign_app_dir_both":
                insp_other = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=other_s)
                extra["inspection_from_other_app_dir"] = _inspection_brief(insp_other)
                assert insp_other["state"] == "ended" and insp_other["active"] is False, insp_other
            ev["subcases"][name] = {
                "expected_code": expected_code, "detail": insp.get("detail"), "inspection": _inspection_brief(insp),
                "lock_error": exc_lock.code, "launch_error": exc_launch.code, "files_unchanged": True,
                "victim_unchanged": True, "other_root_decoy_unchanged": True, "archive_created": False, **extra,
            }
            _copy_artifacts(paths["root"], case + "/" + name)
        _write_evidence(case + ".json", ev)
    return {"subcases": {k: {"code": v["inspection"]["code"], "foreign": v["inspection"]["foreign"]} for k, v in ev["subcases"].items()}}


# --- 09: late old callback and real script old-token refusal -----------------
def test_late_old_callback_and_token():
    case = "09_late_old_callback_and_token"
    ev = {"case": case}
    with tempfile.TemporaryDirectory(prefix="case09_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.0", "1.2.1")
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)
        sd = tmp / "handoff"
        paths = L.handoff_paths(state_dir=sd)
        root = paths["root"]
        log = paths["log"]
        spawn, calls = _fake_spawn_recorder()
        res = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn,
                                      notify=lambda _t, _m: None, timeout=10, state_dir=sd, app_dir=app_s)
        assert res["started"] is True and len(calls) == 1, res
        lock_bytes = Path(paths["lock"]).read_bytes()
        state_bytes = Path(paths["state"]).read_bytes()
        cfg_bytes = Path(paths["config"]).read_bytes()
        token_new = json.loads(lock_bytes.decode("utf-8"))["launch_token"]
        old_path = r"C:\Users\demo\AppData\Local\ArrayLab\ArrayReader\software_downloads\ArrayReader-1.3.2-win-x64-setup.exe"
        old_plan = {"installer_path": old_path, "identity": "1" * 64, "version": "1.3.2"}

        # 1) Late old failure callback must not unlink or overwrite the new lock/state and must still notify/log.
        notes = []
        snap_before = _handoff_snapshot(paths)
        err = L._failure_error("late old failure callback", "launcher_failed", paths, old_plan, log,
                               lambda title, msg: notes.append((title, msg)))
        assert err.code == "launcher_failed" and err.detail == str(log), (err.code, err.detail)
        assert err.log_path == str(log) and err.recovery_path == old_path and err.state_path == str(paths["state"]), vars(err)
        assert len(notes) == 1 and notes[0][0] == "ArrayReader 更新 / Update", notes
        assert old_path in notes[0][1] and str(log) in notes[0][1], notes
        snap_after = _handoff_snapshot(paths)
        assert not _changed_keys(snap_before, snap_after, keys=("lock", "state", "config", "script")), _changed_keys(snap_before, snap_after)
        assert snap_after["archive"] == [] and not (root / L.HANDOFF_ARCHIVE_DIR).exists()
        assert Path(paths["lock"]).read_bytes() == lock_bytes and Path(paths["state"]).read_bytes() == state_bytes
        assert _log_count(log, "launcher failure: late old failure callback") == 1
        insp_after_cb = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s)
        assert insp_after_cb["state"] == "active" and insp_after_cb["same_plan"] is True, insp_after_cb
        ev["late_callback"] = {"error_code": err.code, "notify_count": len(notes), "new_lock_intact": True,
                               "new_state_intact": True, "token_unchanged": True, "archive_created": False,
                               "inspection_after": _inspection_brief(insp_after_cb)}
        _copy_artifacts(root, case + "/late_callback")

        # 2) Real fixed PowerShell script with an old launch token / legacy config must refuse to write new state.
        cfg = json.loads(cfg_bytes.decode("utf-8-sig"))
        assert cfg.get("launch_token") == token_new and cfg.get("schema") == 2, cfg.get("launch_token")
        dead = _dead_pids(2)

        def run_old_config(tag, cfg_obj):
            cfg_path = tmp / ("old_handoff_" + tag + ".json")
            cfg_path.write_text(json.dumps(cfg_obj, ensure_ascii=True, indent=1) + "\n", encoding="utf-8")
            snap0 = _handoff_snapshot(paths)
            starts0 = _log_count(log, "installer started interactively")
            argv = [L._ps_exe(), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
                    "-File", str(paths["script"]), "-ConfigPath", str(cfg_path)]
            cp = subprocess.run(argv, cwd=str(tmp), capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            snap1 = _handoff_snapshot(paths)
            log_text = log.read_text(encoding="utf-8", errors="replace")
            changed = _changed_keys(snap0, snap1, keys=("lock", "state", "config", "script"))
            assert cp.returncode == 1, ("old config script must fail with exit 1", tag, cp.returncode, cp.stdout[-1000:], cp.stderr[-1000:])
            assert not changed, (tag, changed)
            assert snap1["root_entries"] == snap0["root_entries"], (tag, snap0["root_entries"], snap1["root_entries"])
            assert not any(x.endswith(("-tmp", ".tmp")) or ".tmp-" in x for x in snap1["root_entries"]), snap1["root_entries"]
            assert snap1["archive"] == [], tag
            assert "refusing late state write: handoff ownership changed" in log_text, (tag, log_text[-1200:])
            assert "failed[launcher_failed]" in log_text, (tag, log_text[-1200:])
            assert "handoff ownership changed before start" in log_text, (tag, log_text[-1200:])
            assert _log_count(log, "installer started interactively") == starts0, tag
            state_now = json.loads(Path(paths["state"]).read_text(encoding="utf-8"))
            lock_now = json.loads(Path(paths["lock"]).read_text(encoding="utf-8"))
            assert state_now.get("launch_token") == token_new and lock_now.get("launch_token") == token_new, tag
            assert state_now.get("status") == "starting" and state_now.get("identity") == plan["identity"], (tag, state_now.get("status"))
            assert Path(paths["lock"]).read_bytes() == lock_bytes and Path(paths["state"]).read_bytes() == state_bytes, tag
            return {"exit_code": cp.returncode, "files_unchanged": True, "token_unchanged": True,
                    "refusal_logged": True, "installer_start_count": _log_count(log, "installer started interactively"),
                    "stdout_tail": (cp.stdout or "")[-300:], "stderr_tail": (cp.stderr or "")[-300:]}

        old_cfg = dict(cfg)
        old_cfg.update({"schema": 2, "launch_token": "0" * 32, "identity": "1" * 64, "installer_path": old_path,
                        "filename": "ArrayReader-1.3.2-win-x64-setup.exe", "version": "1.3.2", "current_version": "1.3.1",
                        "expected_sha256": "2" * 64, "expected_bytes": 54783162, "original_pid": dead[0],
                        "original_create_time_utc": "", "interactive_prompt": False, "mutex_name": ""})
        r_token = run_old_config("stale_token", old_cfg)
        legacy_cfg = dict(old_cfg)
        legacy_cfg["schema"] = 1
        for key in ("launch_token", "mutex_name", "lock_path"):
            legacy_cfg.pop(key, None)
        r_legacy = run_old_config("legacy_no_token", legacy_cfg)
        # New task's lock/state are still functional after both late writers.
        spawn_f, calls_f = _forbidden_spawn()
        dup = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn_f,
                                      notify=lambda _t, _m: None, timeout=10, state_dir=sd, app_dir=app_s)
        assert dup["duplicate"] is True and dup["started"] is False and calls_f == [], dup
        assert Path(paths["lock"]).read_bytes() == lock_bytes and Path(paths["state"]).read_bytes() == state_bytes
        assert len(_archive_summary(root)) == 0
        ev["real_powershell_old_token"] = {
            "script": str(paths["script"]), "script_is_fixed_template": Path(paths["script"]).read_bytes().decode("utf-8-sig") == L.PS_SCRIPT_TEMPLATE,
            "old_token_attempt": r_token, "legacy_config_no_token_attempt": r_legacy,
            "new_lock_still_intact": True, "duplicate_after_late_writers": True, "fake_spawn_calls": 1,
        }
        _copy_artifacts(root, case + "/old_token_script")
        _write_evidence(case + ".json", ev)
    return {"late_callback_lock_intact": True, "old_token_exit_codes": [ev["real_powershell_old_token"]["old_token_attempt"]["exit_code"],
                                                                       ev["real_powershell_old_token"]["legacy_config_no_token_attempt"]["exit_code"]],
            "new_task_still_functional": True}


# --- 02: real standin active install, duplicate click, threads, processes ----
def test_real_standin_active_and_duplicates():
    case = "02_real_standin_active_and_duplicates"
    ev = {"case": case, "source": "real PowerShell monitor + real standin installer process (sleep 4.2s) + real named mutex"}
    with tempfile.TemporaryDirectory(prefix="case02_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.0", "1.2.1")
        _set_standin_mode(cache, "sleep")
        _record_real_plan(case, plan)
        plan_other, _ = _make_plan(tmp / "build_other", "2.1.0", "1.2.1", cache_dir=cache)
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)
        sd = tmp / "handoff"
        paths = L.handoff_paths(state_dir=sd)
        root = paths["root"]
        log = paths["log"]
        child = _spawn_fixture([sys.executable, "-B", "-c", "import time; time.sleep(3.0)"])
        notes = []
        try:
            res = L.launch_update_handoff(plan, pid=child.pid, cache_dir=cache, timeout=12,
                                          notify=lambda t, m: notes.append((t, m)), state_dir=sd, app_dir=app_s)
            assert res["ok"] is True and res["started"] is True and res["duplicate"] is False, res
            assert Path(res["installer_path"]) == Path(plan["installer_path"]), res["installer_path"]
            assert type(res["launcher_pid"]) is int and res["launcher_pid"] > 0, res["launcher_pid"]
            st_wait = L.read_handoff_state(state_dir=sd) or {}
            assert st_wait.get("status") == "waiting", st_wait
            assert child.poll() is None, "original fixture child exited too early for waiting-state duplicate check"
            insp_wait = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s)
            assert insp_wait["state"] == "active" and insp_wait["active"] is True and insp_wait["reclaimable"] is False, insp_wait
            assert insp_wait["same_plan"] is True and insp_wait["duplicate_eligible"] is True, insp_wait
            assert insp_wait["evidence"]["mutex"]["held"] is True, insp_wait["evidence"]["mutex"]
            spawn_f, calls_f = _forbidden_spawn()
            dup_wait = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn_f,
                                               notify=lambda _t, _m: None, timeout=12, state_dir=sd, app_dir=app_s)
            assert dup_wait["duplicate"] is True and dup_wait["started"] is False and calls_f == [], dup_wait
            assert (L.read_handoff_state(state_dir=sd) or {}).get("installer_pid") is None
            ev["waiting_phase"] = {"launch_status": res.get("status"), "duplicate": {k: dup_wait.get(k) for k in ("duplicate", "started", "status")},
                                   "forbidden_spawn_calls": len(calls_f), "inspection": _inspection_brief(insp_wait)}

            st_start = _wait_state(sd, {"installer_started"}, 12, "installer started")
            t_start = time.monotonic()
            inst_pid = st_start.get("installer_pid")
            assert type(inst_pid) is int and inst_pid > 0, st_start
            assert st_start.get("installer_create_time_utc"), st_start
            log_after_start = _log_count(log, "installer started interactively")
            assert log_after_start == 1, ("installer must be started exactly once", log_after_start)
            probe = L._probe_process(inst_pid)
            assert probe["alive"] is True and probe["access"] == "ok", probe
            assert probe["exe"] and L._same_path(probe["exe"], plan["installer_path"]), (probe, plan["installer_path"])
            assert L._pid_alive(inst_pid) is True
            installer_file = Path(plan["installer_path"])
            assert installer_file.is_file() and _sha256_file(installer_file) == STANDIN_SHA
            assert _is_within(installer_file, ISOLATION_ROOT)
            assert _is_within(probe["exe"], ISOLATION_ROOT)

            insp_active = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s)
            assert insp_active["state"] == "active" and insp_active["active"] is True and insp_active["reclaimable"] is False, insp_active
            assert insp_active["same_plan"] is True and insp_active["duplicate_eligible"] is True, insp_active
            assert insp_active["code"] in ("active_mutex", "active_installer"), insp_active
            mutex_ev = insp_active["evidence"]["mutex"]
            assert mutex_ev and mutex_ev["held"] is True and mutex_ev["name"] == res["mutex_name"], mutex_ev
            by_role = {p["role"]: p for p in insp_active["evidence"]["processes"]}
            assert by_role.get("installer", {}).get("verdict") == "owned", by_role
            assert by_role.get("installer", {}).get("pid") == inst_pid and by_role["installer"]["alive"] is True, by_role.get("installer")
            assert by_role.get("launcher", {}).get("verdict") == "owned", by_role.get("launcher")
            token_active = (L.read_handoff_state(state_dir=sd) or {}).get("launch_token")

            # Same-plan duplicate click from this process.
            before_dup = {k: Path(paths[k]).read_bytes() for k in ("lock", "state")}
            spawn_f2, calls_f2 = _forbidden_spawn()
            dup_active = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn_f2,
                                                  notify=lambda _t, _m: None, timeout=12, state_dir=sd, app_dir=app_s)
            assert dup_active["duplicate"] is True and dup_active["started"] is False and calls_f2 == [], dup_active
            assert _log_count(log, "installer started interactively") == 1
            st_after_dup = L.read_handoff_state(state_dir=sd) or {}
            assert st_after_dup.get("installer_pid") == inst_pid and st_after_dup.get("launch_token") == token_active, st_after_dup

            # Cross-process: child worker same plan -> duplicate; different plan -> handoff_in_progress.
            base_spec = {"plan": plan, "cache_dir": str(cache), "state_dir": str(sd), "app_dir": app_s,
                         "timeout": 12, "mode": "no_spawn"}
            p_same = _start_worker(dict(base_spec))
            p_diff = _start_worker(dict(base_spec, plan=plan_other))
            r_same = _finish_worker(p_same)
            r_diff = _finish_worker(p_diff)
            assert r_same.get("ok") is True and r_same.get("duplicate") is True and r_same.get("started") is False, r_same
            assert r_same.get("spawn_count") == 0, r_same
            assert r_diff.get("ok") is False and r_diff.get("error_code") == "handoff_in_progress", r_diff
            assert r_diff.get("inspection_code") in ("active_mutex", "active_installer", "active_launcher"), r_diff
            assert r_diff.get("spawn_count") == 0, r_diff

            # Two threads duplicate simultaneously while the monitor owns the mutex.
            barrier = threading.Barrier(2)
            t_results = []

            def dup_thread():
                try:
                    barrier.wait(timeout=10)
                    sf, cf = _forbidden_spawn()
                    r = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=sf,
                                                notify=lambda _t, _m: None, timeout=12, state_dir=sd, app_dir=app_s)
                    t_results.append(("ok", r, cf))
                except Exception as exc:
                    t_results.append(("err", exc, []))

            ths = [threading.Thread(target=dup_thread, name="handoff-active-dup-%d" % i) for i in range(2)]
            for t in ths:
                t.start()
            for t in ths:
                t.join(timeout=30)
            assert all(not t.is_alive() for t in ths)
            assert all(kind == "ok" for kind, _r, _c in t_results), t_results
            assert all(r.get("duplicate") is True and r.get("started") is False and cf == [] for _k, r, cf in t_results), t_results

            st_mid = L.read_handoff_state(state_dir=sd) or {}
            assert st_mid.get("installer_pid") == inst_pid and st_mid.get("launch_token") == token_active, st_mid
            assert _log_count(log, "installer started interactively") == 1
            assert _archive_summary(root) == []
            insp_mid = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s)
            assert insp_mid["state"] == "active" and insp_mid["active"] is True and insp_mid["evidence"]["mutex"]["held"] is True, insp_mid
            ev["active_phase"] = {
                "installer_pid": inst_pid, "real_probe": probe, "installer_sha256_matches_standin": True,
                "inspection": _inspection_brief(insp_active),
                "parent_duplicate": {k: dup_active.get(k) for k in ("duplicate", "started", "status")},
                "same_plan_process": r_same, "different_plan_process": r_diff,
                "threads": [{"kind": k, "duplicate": r.get("duplicate"), "started": r.get("started"), "forbidden_spawn_calls": len(cf)}
                            for k, r, cf in t_results],
                "installer_start_log_count": _log_count(log, "installer started interactively"),
                "archive_count_during_active": 0,
            }

            # Installer exits naturally; monitor writes installer_finished (outcome not verified) and exits.
            st_end = _wait_state(sd, {"installer_finished", "failed", "installer_monitor_failed"}, 15, "real installer finished")
            t_terminal = time.monotonic()
            assert st_end["status"] == "installer_finished", st_end
            assert st_end.get("installer_pid") == inst_pid, st_end
            assert "outcome not verified" in str(st_end.get("message") or ""), st_end
            duration = t_terminal - t_start
            assert duration >= 3.2, ("monitor reported terminal state too early for a 4.2s standin", duration, st_end)
            assert _log_count(log, "installer started interactively") == 1
            _bump("standin_root_launches", 1)
            insp_end = _wait_inspect(sd, lambda i: i.get("state") == "ended", 12, "ended after real installer finished",
                                     plan=plan, app_dir=app_s)
            assert insp_end["code"] == "ended_installer_finished", insp_end
            assert insp_end["active"] is False and insp_end["reclaimable"] is True, insp_end
            assert insp_end["evidence"]["mutex"]["held"] is False, insp_end["evidence"]["mutex"]
            assert all(p["verdict"] == "dead" for p in insp_end["evidence"]["processes"]), insp_end["evidence"]["processes"]
            assert L._lock_active(paths, 12.0, plan=plan, app_dir=app_s) is False
            _wait_for(lambda: not L._pid_alive(res["launcher_pid"]), 10, 0.05, "real launcher/monitor process exit")
            _wait_for(lambda: not L._pid_alive(inst_pid), 8, 0.05, "real installer process exit")
            ev["ended_phase"] = {
                "terminal_state": _status_evidence(st_end), "observed_seconds_from_first_installer_started": round(duration, 3),
                "inspection": _inspection_brief(insp_end), "log_installer_start_count": _log_count(log, "installer started interactively"),
                "launcher_pid_dead": not L._pid_alive(res["launcher_pid"]), "installer_pid_dead": not L._pid_alive(inst_pid),
                "lock_active_after_end": False,
            }

            # Same version retry after installer exit: owned ended record archived, new lock/token, retry allowed.
            old_bytes = {k: Path(paths[k]).read_bytes() for k in ("lock", "state", "config")}
            old_token = json.loads(old_bytes["lock"].decode("utf-8"))["launch_token"]
            spawn_r, calls_r = _fake_spawn_recorder()
            res_retry = L.launch_update_handoff(plan, pid=os.getpid(), cache_dir=cache, spawn=spawn_r,
                                                notify=lambda _t, _m: None, timeout=12, state_dir=sd, app_dir=app_s)
            assert res_retry["started"] is True and res_retry["duplicate"] is False and len(calls_r) == 1, res_retry
            arch = _archive_summary(root)
            assert len(arch) == 1 and arch[0]["meta"].get("reason_code") == "ended_installer_finished", arch
            adir = root / L.HANDOFF_ARCHIVE_DIR / arch[0]["name"]
            for key in ("lock", "state", "config"):
                assert (adir / Path(paths[key]).name).read_bytes() == old_bytes[key], key
            archived_state = json.loads((adir / Path(paths["state"]).name).read_text(encoding="utf-8"))
            assert archived_state.get("status") == "installer_finished" and archived_state.get("installer_pid") == inst_pid, archived_state
            new_lock = json.loads(Path(paths["lock"]).read_text(encoding="utf-8"))
            assert new_lock["launch_token"] and new_lock["launch_token"] != old_token, new_lock.get("launch_token")
            assert json.loads(Path(paths["state"]).read_text(encoding="utf-8"))["status"] == "starting"
            ev["retry_same_version"] = {"started": True, "archive": {k: arch[0][k] for k in ("name", "files", "meta")},
                                        "archived_status": archived_state.get("status"), "token_changed": True, "fake_spawn_calls": 1}
            _copy_artifacts(root, case)
            _write_evidence(case + ".json", ev)
        finally:
            _stop_fixture(child)
            try:
                L.reset_handoff_state(state_dir=sd)
            except Exception:
                pass
    return {"waiting_duplicate": True, "active_installer_probe_alive": ev["active_phase"]["real_probe"]["alive"],
            "monitor_active_seconds": ev["ended_phase"]["observed_seconds_from_first_installer_started"],
            "installer_start_log_count": ev["active_phase"]["installer_start_log_count"],
            "cross_process_same": ev["active_phase"]["same_plan_process"]["duplicate"],
            "cross_process_diff_code": ev["active_phase"]["different_plan_process"]["error_code"],
            "retry_same_version": ev["retry_same_version"]["started"]}


# --- 03: real standin root hands off to child; monitor waits for child tree --
def test_real_standin_parent_child_tree():
    case = "03_real_standin_parent_child_tree"
    ev = {"case": case, "source": "real PowerShell monitor + real standin 'spawn' mode (root exits ~0.35s, child sleeps 3.8s)"}
    with tempfile.TemporaryDirectory(prefix="case03_", dir=str(ISOLATION_ROOT / "work")) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.1", "1.2.1")
        _set_standin_mode(cache, "spawn")
        _record_real_plan(case, plan)
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)
        sd = tmp / "handoff"
        paths = L.handoff_paths(state_dir=sd)
        root = paths["root"]
        log = paths["log"]
        child = _spawn_fixture([sys.executable, "-B", "-c", "import time; time.sleep(1.0)"])
        try:
            res = L.launch_update_handoff(plan, pid=child.pid, cache_dir=cache, timeout=12,
                                          notify=lambda _t, _m: None, state_dir=sd, app_dir=app_s)
            assert res["ok"] is True and res["started"] is True and res["duplicate"] is False, res
            st_start = _wait_state(sd, {"installer_started"}, 12, "installer started")
            t_start = time.monotonic()
            root_pid = st_start.get("installer_pid")
            assert type(root_pid) is int and root_pid > 0, st_start
            _wait_for(lambda: not L._probe_process(root_pid).get("alive"), 8, 0.05, "standin root process exit")
            t_root_dead = time.monotonic()
            assert t_root_dead - t_start < 3.0, ("standin root did not exit early as expected", t_root_dead - t_start)
            st_mid = L.read_handoff_state(state_dir=sd) or {}
            assert st_mid.get("status") == "installer_started", ("monitor ended when root exited, child still running", st_mid)
            insp_mid = L.inspect_handoff(state_dir=sd, plan=plan, app_dir=app_s)
            assert insp_mid["state"] == "active" and insp_mid["active"] is True and insp_mid["reclaimable"] is False, insp_mid
            assert insp_mid["evidence"]["mutex"]["held"] is True, insp_mid["evidence"]["mutex"]
            assert insp_mid["code"] in ("active_mutex", "active_installer"), insp_mid
            mid_tree = [e for e in (st_mid.get("installer_tree") or []) if isinstance(e, dict) and e.get("pid") != root_pid]
            mid_desc = [p for p in insp_mid["evidence"]["processes"] if p.get("role") == "descendant" and p.get("verdict") == "owned"]
            assert mid_tree or mid_desc, ("child process was not tracked while root had exited", st_mid, insp_mid["evidence"]["processes"])
            states = []
            trees = []
            st_end = {}
            t_end = None
            deadline = time.monotonic() + 14
            while time.monotonic() < deadline:
                st = L.read_handoff_state(state_dir=sd) or {}
                snap = {"t": round(time.monotonic() - t_start, 3), "status": st.get("status"),
                        "installer_pid": st.get("installer_pid"), "job_tracking": st.get("job_tracking"),
                        "tree_pids": [e.get("pid") for e in (st.get("installer_tree") or []) if isinstance(e, dict)]}
                states.append(snap)
                tree = [e for e in (st.get("installer_tree") or []) if isinstance(e, dict)]
                if tree:
                    trees.append({"t": snap["t"], "entries": tree})
                if st.get("status") in ("installer_finished", "failed", "installer_monitor_failed"):
                    st_end = st
                    t_end = time.monotonic()
                    break
                time.sleep(0.1)
            if t_end is None or st_end.get("status") != "installer_finished":
                diag_log = ""
                try:
                    diag_log = log.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    pass
                _copy_artifacts(root, case + "/failed_run")
                _write_evidence("03_failure_diagnostic.json", {
                    "case": case, "terminal_state": _status_evidence(st_end), "state_snapshots": states[-10:],
                    "tree_snapshots": trees[-4:], "log_tail": diag_log[-3000:],
                    "source_hashes": _source_hashes(),
                })
                raise AssertionError("real parent-child monitor did not end with installer_finished: "
                                     + repr(_status_evidence(st_end)) + " log_tail=" + diag_log[-1200:])
            duration = t_end - t_start
            assert duration >= 3.0, ("monitor ended when root exited without waiting for child", duration, st_end)
            assert t_end - t_root_dead >= 1.0, ("terminal state written immediately after root exit", t_end - t_root_dead)
            assert st_end.get("installer_pid") == root_pid and "outcome not verified" in str(st_end.get("message") or ""), st_end
            assert _log_count(log, "installer started interactively") == 1
            _bump("standin_root_launches", 1)
            _bump("standin_child_processes", 1)
            insp_end = _wait_inspect(sd, lambda i: i.get("state") == "ended", 14, "ended after parent-child tree exit",
                                     plan=plan, app_dir=app_s)
            assert insp_end["code"] == "ended_installer_finished", insp_end
            assert insp_end["active"] is False and insp_end["reclaimable"] is True, insp_end
            assert insp_end["evidence"]["mutex"]["held"] is False, insp_end["evidence"]["mutex"]
            _wait_for(lambda: not L._pid_alive(res["launcher_pid"]), 10, 0.05, "launcher/monitor exit")
            _wait_for(lambda: not L._pid_alive(root_pid), 8, 0.05, "standin root dead")
            max_tree = max((len(t["entries"]) for t in trees), default=0)
            child_entries = []
            for t in trees:
                for e in t["entries"]:
                    if e.get("pid") != root_pid and e not in child_entries:
                        child_entries.append(e)
            ev.update({
                "root_pid": root_pid, "root_exit_seconds_after_start": round(t_root_dead - t_start, 3),
                "terminal_seconds_after_start": round(duration, 3), "terminal_after_root_exit_seconds": round(t_end - t_root_dead, 3),
                "mid_inspection_after_root_exit": _inspection_brief(insp_mid),
                "mid_state_after_root_exit": _status_evidence(st_mid),
                "job_tracking_final": st_end.get("job_tracking"), "max_installer_tree_len": max_tree,
                "child_tree_entries_observed": child_entries[:4], "state_snapshots": states[:24],
                "tree_snapshots": trees[:8], "terminal_state": _status_evidence(st_end),
                "end_inspection": _inspection_brief(insp_end), "log_installer_start_count": _log_count(log, "installer started interactively"),
            })
            _copy_artifacts(root, case)
            _write_evidence(case + ".json", ev)
        finally:
            _stop_fixture(child)
            try:
                L.reset_handoff_state(state_dir=sd)
            except Exception:
                pass
    return {"root_exit_seconds": ev.get("root_exit_seconds_after_start"), "terminal_seconds": ev.get("terminal_seconds_after_start"),
            "terminal_after_root_exit_seconds": ev.get("terminal_after_root_exit_seconds"),
            "job_tracking": ev.get("job_tracking_final"), "max_tree_len": ev.get("max_installer_tree_len"),
            "mid_active_after_root_exit": ev.get("mid_inspection_after_root_exit", {}).get("state")}


# --- 12: real monitor state replacement under concurrent reads ---------------
def test_real_monitor_state_write_under_concurrent_reads():
    case = "12_real_monitor_state_write_under_concurrent_reads"
    ev = {"case": case, "source": "real monitor + real standin + tight concurrent read_handoff_state reader (regression for Move-Item state replace race)"}
    with tempfile.TemporaryDirectory(prefix="case12_", dir=str(ISOLATION_ROOT / "work"), ignore_cleanup_errors=True) as td:
        tmp = Path(td)
        plan, cache = _make_plan(tmp / "build", "2.0.4", "1.2.1")
        _set_standin_mode(cache, "sleep")
        _record_real_plan(case, plan)
        app_dir = tmp / "install"
        app_dir.mkdir()
        app_s = H.canonical_app_dir(app_dir)
        sd = tmp / "handoff"
        paths = L.handoff_paths(state_dir=sd)
        root = paths["root"]
        log = paths["log"]
        child = _spawn_fixture([sys.executable, "-B", "-c", "import time; time.sleep(2.2)"])
        stop = threading.Event()
        reads = [0]
        valid_reads = [0]
        none_reads = [0]
        read_errors = []

        def reader():
            while not stop.is_set():
                try:
                    st = L.read_handoff_state(state_dir=sd)
                    reads[0] += 1
                    if st is None:
                        none_reads[0] += 1
                    else:
                        valid_reads[0] += 1
                except Exception as exc:
                    read_errors.append(type(exc).__name__ + ": " + str(exc))

        t = threading.Thread(target=reader, name="handoff-state-reader", daemon=True)
        try:
            t.start()
            time.sleep(0.1)
            res = L.launch_update_handoff(plan, pid=child.pid, cache_dir=cache, timeout=12,
                                          notify=lambda _t, _m: None, state_dir=sd, app_dir=app_s)
            assert res["ok"] is True and res["started"] is True and res["duplicate"] is False, res
            st_end = _wait_state(sd, {"installer_finished", "failed", "installer_monitor_failed"}, 16,
                                 "installer terminal under concurrent state reads")
            if st_end.get("status") != "installer_finished":
                diag_log = ""
                try:
                    diag_log = log.read_text(encoding="utf-8", errors="replace")
                except Exception:
                    pass
                _copy_artifacts(root, case + "/failed_run")
                _write_evidence("12_failure_diagnostic.json", {
                    "case": case, "terminal_state": _status_evidence(st_end), "log_tail": diag_log[-3000:],
                    "reader_reads": reads[0], "valid_reads": valid_reads[0], "source_hashes": _source_hashes(),
                })
                raise AssertionError("monitor state replacement failed under concurrent reader: "
                                     + repr(_status_evidence(st_end)) + " log_tail=" + diag_log[-1200:])
            assert "outcome not verified" in str(st_end.get("message") or ""), st_end
            _bump("standin_root_launches", 1)
            insp_end = _wait_inspect(sd, lambda i: i.get("state") == "ended", 12,
                                     "ended under concurrent state reads", plan=plan, app_dir=app_s)
            assert insp_end["code"] == "ended_installer_finished", insp_end
            assert insp_end["active"] is False and insp_end["reclaimable"] is True, insp_end
            assert _log_count(log, "installer started interactively") == 1
            assert _log_count(log, "failed[") == 0, log.read_text(encoding="utf-8", errors="replace")[-1500:]
            _wait_for(lambda: not L._pid_alive(res["launcher_pid"]), 10, 0.05, "launcher process exit")
            assert read_errors == [], read_errors[:5]
            assert reads[0] >= 50 and valid_reads[0] >= 10, (reads[0], valid_reads[0], none_reads[0])
            ev.update({"launch": {k: res.get(k) for k in ("ok", "started", "status", "launcher_pid", "installer_pid")},
                       "terminal": _status_evidence(st_end), "inspection": _inspection_brief(insp_end),
                       "reader_polls": reads[0], "valid_state_reads": valid_reads[0], "none_reads": none_reads[0],
                       "read_errors": read_errors[:5], "installer_start_count": _log_count(log, "installer started interactively"),
                       "log_has_failed_marker": _log_count(log, "failed[") > 0})
            _copy_artifacts(root, case)
            _write_evidence(case + ".json", ev)
        finally:
            stop.set()
            t.join(timeout=5)
            _stop_fixture(child)
            try:
                L.reset_handoff_state(state_dir=sd)
            except Exception:
                pass
    return {"reader_polls": ev.get("reader_polls"), "valid_state_reads": ev.get("valid_state_reads"),
            "terminal": (ev.get("terminal") or {}).get("status"), "installer_start_count": ev.get("installer_start_count"),
            "launch_failed": False}


# --- 11: isolation + classification + not-executed scope ---------------------
def test_isolation_and_classification():
    assert ISOLATION_ROOT is not None and Path(ISOLATION_ROOT).is_dir(), "isolation root missing"
    info = _isolation_info()
    assert all(info["env_under_root"].values()), info
    assert info["app_data_dir_under_root"] and info["default_handoff_root_under_root"] and info["close_request_under_root"], info
    assert os.environ.get("QT_QPA_PLATFORM") == "offscreen", os.environ.get("QT_QPA_PLATFORM")
    ui_path = SRC / "tests" / "test_feedback01_update_ui.py"
    wb_path = SRC / "tests" / "test_workbench07_exit.py"
    ui_text = ui_path.read_text(encoding="utf-8")
    wb_text = wb_path.read_text(encoding="utf-8")
    ui_funcs = ["test_idle_exit_saves_and_launches_once", "test_active_capture_recording_confirmation_and_safe_exit",
                "test_external_installer_close_request_ack_and_safe_exit",
                "test_handoff_block_dialog_recheck_zip_and_localised_messages",
                "test_begin_install_exit_blocked_handoff_keeps_window_and_state"]
    wb_funcs = ["case_exit_dialog_contract", "case_exit_cancel_keeps_capture_and_recording",
                "case_exit_keep_then_restart_then_discard", "case_exit_save_and_exit_modal_panel"]
    assert all(("def " + n) in ui_text for n in ui_funcs), "existing UI test references changed"
    assert all(("def " + n) in wb_text for n in wb_funcs), "existing main-window exit test references changed"
    assert REAL_PLANS_USED, "no real-monitor plan recorded"
    for item in REAL_PLANS_USED:
        assert item["under_isolation"] is True and item["sha256"] == STANDIN_SHA, item
    assert _prepare_standin().is_file() and _is_within(STANDIN_EXE, ISOLATION_ROOT)
    standin_text = STANDIN_CS.read_text(encoding="utf-8")
    for token in ("Process.Start", "Thread.Sleep", "return 2"):
        assert token in standin_text, token
    for banned in ("msiexec", "Inno Setup", "Registry.", "Uninstall", "installer.exe"):
        assert banned not in standin_text, banned
    counts = _counts_snapshot()
    assert counts["real_installer_launches"] == 0 and counts["full_package_builds"] == 0, counts
    assert counts["user_processes_killed"] == 0, counts
    assert counts["main_window_exits_this_test"] == 0 and counts["recording_scenarios_this_test"] == 0, counts
    existing_ui = {
        "files": {
            "tests/test_feedback01_update_ui.py": {"sha256": _sha256_file(ui_path), "functions": ui_funcs, "executed_by_this_test": False},
            "tests/test_workbench07_exit.py": {"sha256": _sha256_file(wb_path), "functions": wb_funcs, "executed_by_this_test": False},
        },
        "recording": "test_active_capture_recording_confirmation_and_safe_exit; test_external_installer_close_request_ack_and_safe_exit; case_exit_cancel_keeps_capture_and_recording",
        "main_window_exit_counts": "test_idle_exit_saves_and_launches_once (launches=1, window closes, second call refused); test_active_capture_recording_confirmation_and_safe_exit (launches=1, recording flushed); test_workbench07_exit.py exit_result.json (cancel keeps recording; save/keep/discard exit flows)",
        "handoff_ui": "test_handoff_block_dialog_recheck_zip_and_localised_messages; test_begin_install_exit_blocked_handoff_keeps_window_and_state",
        "note": "本文件不启动 Qt 主窗口；正在录制与主窗口退出次数由既有 UI 套件验证（未在本文件执行；分类为未执行 UI 项）。",
    }
    classification = {
        "scope": "handoff state machine / mutex / archive / pid-ownership / old-token only; no installer execution",
        "full_package_executed": False,
        "real_installer_executed": False,
        "standin_installer_executed_as_substitute": True,
        "simulated_launch_counts": counts,
        "not_executed": ["full_package_build", "real_ArrayReader_installer", "real_user_LOCALAPPDATA_APPDATA_cache",
                         "external_network", "Qt_main_window_recording_and_exit_ui"],
        "not_executed_explanation": "本测试仅运行真实 PowerShell 监视器 + 编译的 no-install standin（sleep/spawn/fail）与 fake spawn；整包、真实安装器、真实用户目录、外网和主窗口 UI 均未执行。正在录制/主窗口退出次数由既有 UI 套件覆盖（见 existing_ui_suite_coverage）。",
        "existing_ui_suite_coverage": existing_ui,
        "real_system_queries": _interfaces_and_boundaries()["real_system_queries"],
        "substitute_boundaries": _interfaces_and_boundaries()["substitutes"],
        "real_plans_used": list(REAL_PLANS_USED),
        "standin_source": {"path": str(STANDIN_CS), "sha256": _sha256_file(STANDIN_CS)},
        "standin_exe": {"sha256": STANDIN_SHA, "bytes": len(STANDIN_BYTES or b""), "compiled_under_isolation": True},
        "source_hashes": SOURCE_HASHES_START,
        "isolation": info,
    }
    ev = {"case": "11_isolation_and_classification", "classification": classification}
    _write_evidence("11_isolation_and_classification.json", ev)
    return {"isolated": True, "counts": counts, "not_executed": classification["not_executed"],
            "existing_ui_suite_executed_here": False}


# --- runner ------------------------------------------------------------------
CASES = [
    ("01_legacy_old_record_and_next_version", test_legacy_old_record_and_next_version),
    ("10_fake_spawn_thread_and_process_race", test_fake_spawn_thread_and_process_race),
    ("04_cancelled_failed_exit_retry", test_cancelled_failed_exit_retry),
    ("05_pid_reuse_real_processes", test_pid_reuse_real_processes),
    ("06_denied_unknown_uncertain", test_denied_unknown_uncertain),
    ("07_corrupt_incomplete_identity_uncertain", test_corrupt_incomplete_identity_uncertain),
    ("08_foreign_app_dir_and_paths", test_foreign_app_dir_and_paths),
    ("09_late_old_callback_and_token", test_late_old_callback_and_token),
    ("02_real_standin_active_and_duplicates", test_real_standin_active_and_duplicates),
    ("03_real_standin_parent_child_tree", test_real_standin_parent_child_tree),
    ("12_real_monitor_state_write_under_concurrent_reads", test_real_monitor_state_write_under_concurrent_reads),
]


def _note(name, fn):
    t0 = time.monotonic()
    try:
        detail = fn() or {}
        RESULTS[name] = {"passed": True, "seconds": round(time.monotonic() - t0, 3), "detail": detail}
        print("PASS", name, "%.2fs" % (time.monotonic() - t0), flush=True)
    except Exception as exc:
        RESULTS[name] = {"passed": False, "seconds": round(time.monotonic() - t0, 3),
                         "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()}
        print("FAIL", name, type(exc).__name__ + ": " + str(exc), flush=True)
        print(traceback.format_exc(), flush=True)


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    SOURCE_HASHES_START.update(_source_hashes())
    _prepare_standin()
    ISOLATION_INFO.update(_isolation_info())
    _write_evidence("00_接口与替身边界.json", {
        "interfaces_and_boundaries": _interfaces_and_boundaries(),
        "isolation": ISOLATION_INFO,
        "source_hashes": SOURCE_HASHES_START,
        "standin": {"source": str(STANDIN_CS), "source_sha256": _sha256_file(STANDIN_CS),
                    "compiled_exe_sha256": STANDIN_SHA, "compiled_bytes": len(STANDIN_BYTES or b"")},
        "run_command": "python -B 01_通用上位机/源码/tests/test_update_interaction01_handoff.py",
    })
    ok = False
    try:
        for name, fn in CASES:
            _note(name, fn)
        _note("11_isolation_and_classification", test_isolation_and_classification)
    finally:
        _cleanup_owned_fixtures()
        try:
            print("INFO fixture cleanup done", flush=True)
        except Exception:
            pass
        SOURCE_HASHES_END.update(_source_hashes())
        counts = _counts_snapshot()
        ok = bool(RESULTS) and all(v["passed"] for v in RESULTS.values())
        src_changed = any(SOURCE_HASHES_START.get(k, {}).get("sha256") != SOURCE_HASHES_END.get(k, {}).get("sha256")
                          for k in ("arrayreader/update_launcher.py", "arrayreader/update_handoff.py"))
        summary = {
            "ok": ok, "passed": sum(1 for v in RESULTS.values() if v["passed"]), "total": len(RESULTS),
            "failed": [k for k, v in RESULTS.items() if not v["passed"]],
            "timestamp_utc": _utc_text(),
            "evidence_dir": str(EVIDENCE),
            "results": RESULTS,
            "simulated_launch_counts": counts,
            "classification": {
                "full_package_executed": False, "real_installer_executed": False,
                "not_executed": ["full_package_build", "real_ArrayReader_installer", "real_user_LOCALAPPDATA_APPDATA_cache",
                                 "external_network", "Qt_main_window_recording_and_exit_ui"],
                "existing_ui_suite_coverage": {
                    "recording": "tests/test_feedback01_update_ui.py::test_active_capture_recording_confirmation_and_safe_exit / test_external_installer_close_request_ack_and_safe_exit; tests/test_workbench07_exit.py::case_exit_cancel_keeps_capture_and_recording",
                    "main_window_exit_counts": "tests/test_feedback01_update_ui.py::test_idle_exit_saves_and_launches_once / test_active_capture_recording_confirmation_and_safe_exit; tests/test_workbench07_exit.py (exit_result.json)",
                    "handoff_ui": "tests/test_feedback01_update_ui.py::test_handoff_block_dialog_recheck_zip_and_localised_messages / test_begin_install_exit_blocked_handoff_keeps_window_and_state",
                    "executed_by_this_test": False,
                },
                "note": "整包/真实安装器未执行；正在录制与主窗口退出次数由既有 UI 套件验证（本文件未执行 UI）。",
            },
            "source_hashes_start": SOURCE_HASHES_START,
            "source_hashes_end": SOURCE_HASHES_END,
            "source_changed_during_test": src_changed,
            "isolation": ISOLATION_INFO,
            "standin": {"source": str(STANDIN_CS), "source_sha256": _sha256_file(STANDIN_CS),
                        "compiled_exe_sha256": STANDIN_SHA},
        }
        _write_evidence("结果.json", summary)
        print(json.dumps({"ok": ok, "passed": summary["passed"], "total": summary["total"],
                          "failed": summary["failed"], "simulated_launch_counts": counts,
                          "source_changed_during_test": src_changed, "evidence_dir": str(EVIDENCE)},
                         ensure_ascii=False), flush=True)
        shutil.rmtree(ISOLATION_ROOT, ignore_errors=True)
    return 0 if ok else 1


if __name__ == "__main__":
    if WORKER_MODE:
        raise SystemExit(worker_main())
    raise SystemExit(main())
