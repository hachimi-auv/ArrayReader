"""ZH: 安装器升级准备阶段 QueryTargetProcesses 越界返修回归：真实 .iss/静态契约、Python Restart Manager 模型、PrepareToInstall 异常门控与 0/1/3 占用真实 Inno 探针。
EN: Installer Preparing-stage QueryTargetProcesses out-of-range repair regression: real .iss/static contract, Python Restart Manager model, PrepareToInstall exception gate and a real Inno probe for 0/1/3 occupants.
"""
from __future__ import annotations
import hashlib, json, os, re, shutil, subprocess, sys, tempfile, time, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "安装器越界01" / "host" / "evidence" / "query_target_processes"
I = SRC / "installer"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(SRC / "installer"))
from installer_state_model import (
    CLOSE_LEGACY_MAX_VERSION, InstallerFlow, RM_ERROR_INVALID_DATA, RM_ERROR_MORE_DATA, RM_ERROR_SUCCESS,
    RM_QUERY_EXCEPTION_CODE, RM_QUERY_MAX_ATTEMPTS, RM_QUERY_MAX_RECORDS, RunningInstance, UpdatePreferenceFlow,
    close_check_message_key, directory_has_installation, is_absolute_destination, legacy_version_state,
    normalize_destination, query_target_processes, utc_now_iso,
)

RES = {}


def note(name, fn):
    """ZH: 运行一个越界返修用例并记录结果、耗时与错误栈。 EN: Run one out-of-range repair case and record result, duration and traceback."""
    t0 = time.perf_counter()
    try:
        detail = fn() or {}
        RES[name] = {"passed": True, "seconds": round(time.perf_counter() - t0, 3), "detail": detail}
        print("PASS", name, RES[name]["seconds"], flush=True)
    except Exception as exc:
        RES[name] = {"passed": False, "seconds": round(time.perf_counter() - t0, 3),
                     "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-3000:]}
        print("FAIL", name, RES[name]["error"], flush=True)


class ScriptedRM:
    """ZH: Restart Manager 四 API 的可脚本替身，用于 Python 模型测试（不调用真实 DLL）。 EN: Scriptable double for the four Restart Manager APIs for Python model tests (never calls the real DLL)."""

    def __init__(self, *, start=(0, 4242), register=0, lists=None, end_rc=0):
        """ZH: start=(rc, handle)、register=rc、lists=依次返回的 (rc, needed, have, records) 或异常、end_rc=结束返回码。 EN: start=(rc, handle), register=rc, lists=sequential (rc, needed, have, records) tuples or exceptions, end_rc=end return code."""
        self.start = start
        self.register = register
        self.lists = list(lists or [])
        self.end_rc = end_rc
        self.calls = {"start": 0, "register": [], "get_list": [], "end": []}
        self.ended = []

    def start_session(self, flags, key):
        """ZH: 模拟 RmStartSession。 EN: Simulate RmStartSession."""
        self.calls["start"] += 1
        if isinstance(self.start, Exception):
            raise self.start
        return self.start

    def register_resources(self, handle, files):
        """ZH: 模拟 RmRegisterResources。 EN: Simulate RmRegisterResources."""
        self.calls["register"].append({"handle": handle, "files": list(files)})
        if isinstance(self.register, Exception):
            raise self.register
        return int(self.register)

    def get_list(self, handle, needed, have):
        """ZH: 模拟 RmGetList：记录输入的容量 have 并依次返回脚本结果。 EN: Simulate RmGetList: record input capacity have and return scripted results in order."""
        if not self.lists:
            raise RuntimeError("ScriptedRM list script exhausted")
        item = self.lists.pop(0)
        self.calls["get_list"].append({"handle": handle, "needed_in": needed, "have_in": have})
        if isinstance(item, Exception):
            raise item
        return item

    def end_session(self, handle):
        """ZH: 模拟 RmEndSession 并记录关闭的句柄。 EN: Simulate RmEndSession and record ended handles."""
        self.calls["end"].append(handle)
        self.ended.append(handle)
        if isinstance(self.end_rc, Exception):
            raise self.end_rc
        return int(self.end_rc)


def _app_with_placeholder(td, name="app"):
    """ZH: 在隔离临时目录放置不可执行占位 ArrayReader.exe，模拟“已安装且已退出”。 EN: Put a non-executable placeholder ArrayReader.exe in an isolated temp folder to model installed-and-exited."""
    app = Path(td) / name
    app.mkdir(parents=True, exist_ok=True)
    (app / "ArrayReader.exe").write_bytes(b"placeholder-not-executable")
    return app


def _empty_query():
    """ZH: 模拟真实 RM 查询成功的零占用结果。 EN: Model a successful real RM query with zero occupants."""
    return {"ok": True, "pids": [], "error_code": 0, "error_kind": "none", "session_open": False}


def test_source_contract_and_static_checker():
    """ZH: 运行静态检查器并核对关键新用例，确保 QueryTargetProcesses 使用 Have/有符号索引、异常阻断且不再按 Needed 越界。 EN: Run the static checker and require key new cases, ensuring QueryTargetProcesses uses Have/signed indices, blocks exceptions and no longer overruns using Needed."""
    p = subprocess.run([sys.executable, "-B", str(SRC / "tools" / "check_installer_source.py")], cwd=str(SRC), capture_output=True, text=True, encoding="utf-8", timeout=120)
    data = json.loads(p.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "check_installer_source.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    required = ("query_target_processes_have_and_signed_index", "query_more_data_bounded_and_error_codes",
                "query_session_ownership_and_cleanup", "query_exception_blocks_not_idle", "post_guard_no_swallow",
                "query_fix_readme_languages_contract")
    assert p.returncode == 0 and data.get("ok") is True, [k for k, v in data.get("cases", {}).items() if not v]
    for name in required:
        assert data["cases"].get(name) is True, name
    return {"static_cases": len(data["cases"]), "required_new_cases": list(required), "checker": "tools/check_installer_source.py"}


def test_model_zero_one_many_and_have():
    """ZH: Python 模型覆盖真实 RM 0/1/3 条记录、Have<Needed、缺失/相对目标与空列表短路；验证只用 Have 写 PIDs 且空成功结束会话。 EN: Python model covers 0/1/3 records, Have<Needed, missing/relative targets and empty-list short-circuit; verify only Have fills PIDs and empty success ends the session."""
    with tempfile.TemporaryDirectory(prefix="ar_query_model_") as td:
        app = _app_with_placeholder(td)
        # ZH: 0 条：Have=0/Needed=0 成功空列表，不进入任何循环并立刻结束会话。
        # EN: Zero records: Have=0/Needed=0 succeeds empty, enters no loop and ends the session immediately.
        rm = ScriptedRM(lists=[(RM_ERROR_SUCCESS, 0, 0, [])])
        r = query_target_processes(str(app), rm)
        assert r["ok"] is True and r["pids"] == [] and r["attempts"] == 1 and r["requests"][0]["allocated"] == 1, r
        assert r["session_open"] is False and rm.ended == [4242], (r, rm.ended)
        # ZH: 1 条与 3 条：成功非空保留会话供调用方结束；只取 Have 个 PID。
        # EN: One and three records: non-empty success keeps the session for the caller; only Have PIDs are taken.
        # ZH: 1 条直接成功；3 条时首轮容量 1 必须返回 MORE_DATA，再按 Needed=3 扩容成功（与真实 RmGetList 一致）。
        # EN: One record succeeds directly; three records require ERROR_MORE_DATA at capacity 1, then succeed after growing to Needed=3 (matching real RmGetList).
        for expected, script in (([111], [(RM_ERROR_SUCCESS, 1, 1, [111])]),
                                 ([201, 202, 203], [(RM_ERROR_MORE_DATA, 3, 1, []), (RM_ERROR_SUCCESS, 3, 3, [201, 202, 203])])):
            rm = ScriptedRM(lists=script)
            r = query_target_processes(str(app), rm)
            assert r["ok"] is True and r["pids"] == expected and r["session_open"] is True and rm.ended == [], r
            assert r["session_handle"] == 4242 and r["error_kind"] == "none"
            rm.end_session(r["session_handle"])
            assert rm.ended == [4242]
        # ZH: 成功但进程在枚举期间退出：Needed=3、Have=2，只返回实际填充的 2 个 PID，绝不按 Needed 取 3 个。
        # EN: Processes exit during enumeration: Needed=3, Have=2; return only the 2 actually filled PIDs, never 3 from Needed.
        rm = ScriptedRM(lists=[(RM_ERROR_MORE_DATA, 3, 0, []), (RM_ERROR_SUCCESS, 3, 2, [301, 302])])
        r = query_target_processes(str(app), rm)
        assert r["ok"] is True and r["pids"] == [301, 302] and r["attempts"] == 2 and r["session_open"] is True, r
        assert [x["allocated"] for x in r["requests"]] == [1, 3], r["requests"]
        rm.end_session(r["session_handle"])
        # ZH: 缺失文件（全新安装式）与相对路径直接成功空列表，不启动 RM 会话。
        # EN: Missing file (fresh-install-like) and relative paths succeed empty without starting an RM session.
        missing = Path(td) / "fresh" / "ArrayReader"
        rm = ScriptedRM(lists=[])
        r = query_target_processes(str(missing), rm)
        assert r["ok"] is True and r["pids"] == [] and rm.calls["start"] == 0 and rm.ended == [], r
        rm = ScriptedRM(lists=[])
        r = query_target_processes("relative\\ArrayReader", rm)
        assert r["ok"] is True and r["pids"] == [] and rm.calls["start"] == 0, r
    return {"zero": "Have=0 closed", "one": "Have=1", "many": "Have=3", "have_less_than_needed": "2 of 3 used", "fresh_missing": "no session"}


def test_model_more_data_counts_limits_and_inconsistent():
    """ZH: 模型覆盖 MORE_DATA 计数变化/多轮扩容、重试上限、Needed=0/超上限、Have>容量与记录不足等不一致情况，以及所有失败都会结束会话。 EN: Model covers MORE_DATA count changes/repeated growth, retry limit, Needed=0/oversize, Have>capacity and short records, and session cleanup on every failure."""
    with tempfile.TemporaryDirectory(prefix="ar_query_more_") as td:
        app = _app_with_placeholder(td)
        # ZH: 计数变化：第一次 Needed=2→第二次 Needed=5→第三次成功 Have=5；容量序列 1,2,5。
        # EN: Count changes: Needed=2 then Needed=5 then success Have=5; capacity sequence 1,2,5.
        rm = ScriptedRM(lists=[(RM_ERROR_MORE_DATA, 2, 1, []), (RM_ERROR_MORE_DATA, 5, 2, []), (RM_ERROR_SUCCESS, 5, 5, [1, 2, 3, 4, 5])])
        r = query_target_processes(str(app), rm)
        assert r["ok"] is True and r["pids"] == [1, 2, 3, 4, 5] and r["attempts"] == 3, r
        assert [x["allocated"] for x in r["requests"]] == [1, 2, 5] and [x["have"] for x in r["requests"]] == [1, 2, 5], r["requests"]
        assert r["session_open"] is True
        rm.end_session(r["session_handle"])
        # ZH: 重试上限：始终 MORE_DATA 且 Needed 不增长时最多查询 RM_QUERY_MAX_ATTEMPTS 次，失败关闭会话。
        # EN: Retry limit: MORE_DATA forever without growth stops at RM_QUERY_MAX_ATTEMPTS and closes the session.
        rm = ScriptedRM(lists=[(RM_ERROR_MORE_DATA, 1, 0, [])] * (RM_QUERY_MAX_ATTEMPTS + 1))
        r = query_target_processes(str(app), rm)
        assert r["ok"] is False and r["error_kind"] == "retry_limit" and r["error_code"] == RM_ERROR_MORE_DATA and r["attempts"] == RM_QUERY_MAX_ATTEMPTS, r
        assert rm.ended == [4242] and r["session_open"] is False and len(rm.calls["get_list"]) == RM_QUERY_MAX_ATTEMPTS
        # ZH: MORE_DATA 却 Needed=0 或 Needed>RM_QUERY_MAX_RECORDS：数据不一致错误 13，关闭会话。
        # EN: MORE_DATA with Needed=0 or Needed>RM_QUERY_MAX_RECORDS: inconsistent data error 13, session closed.
        for bad_needed in (0, RM_QUERY_MAX_RECORDS + 1):
            rm = ScriptedRM(lists=[(RM_ERROR_MORE_DATA, bad_needed, 0, [])])
            r = query_target_processes(str(app), rm)
            assert r["ok"] is False and r["error_code"] == RM_ERROR_INVALID_DATA and r["error_kind"] == "inconsistent" and rm.ended == [4242], (bad_needed, r)
        # ZH: 成功但 Have>Allocated（1）或 Have 超过返回记录数：同样判为不一致，不越界读。
        # EN: Success with Have>Allocated (1) or Have beyond returned records: inconsistent, never read out of bounds.
        for item in ((RM_ERROR_SUCCESS, 2, 3, [1, 2, 3]), (RM_ERROR_SUCCESS, 1, 1, [])):
            rm = ScriptedRM(lists=[item])
            r = query_target_processes(str(app), rm)
            assert r["ok"] is False and r["error_code"] == RM_ERROR_INVALID_DATA and r["pids"] == [] and rm.ended == [4242], (item, r)
    return {"growth": [1, 2, 5], "retry_limit": RM_QUERY_MAX_ATTEMPTS, "inconsistent_code": RM_ERROR_INVALID_DATA}


def test_model_query_failures_and_exceptions():
    """ZH: 模型覆盖 RmStartSession/RegisterResources/RmGetList 返回失败码与抛异常：ok=False、错误码保留或为异常码 12200、会话全部关闭；异常绝不当空闲。 EN: Model covers RmStartSession/RegisterResources/RmGetList failure codes and exceptions: ok=False, error code preserved or 12200 and sessions all closed; exceptions never become idle."""
    with tempfile.TemporaryDirectory(prefix="ar_query_fail_") as td:
        app = _app_with_placeholder(td)
        # ZH: RmStartSession 失败（返回码 5）：无会话需要结束。
        # EN: RmStartSession failure (code 5): no session to end.
        rm = ScriptedRM(start=(5, 0), lists=[])
        r = query_target_processes(str(app), rm)
        assert r["ok"] is False and r["error_code"] == 5 and r["error_kind"] == "api" and rm.ended == [] and r["session_open"] is False, r
        # ZH: RmStartSession 抛异常：异常码 12200，不访问 get_list。
        # EN: RmStartSession raises: exception code 12200 and get_list is never called.
        rm = ScriptedRM(start=RuntimeError("start boom"), lists=[])
        r = query_target_processes(str(app), rm)
        assert r["ok"] is False and r["error_code"] == RM_QUERY_EXCEPTION_CODE and r["error_kind"] == "exception" and "start boom" in (r["exception"] or "") and rm.calls["get_list"] == [], r
        # ZH: 注册失败（87）与注册异常：会话必须结束且句柄清零。
        # EN: Register failure (87) and register exception: the session must end and the handle be cleared.
        for reg, expect_kind, expect_code in ((87, "api", 87), (ValueError("register boom"), "exception", RM_QUERY_EXCEPTION_CODE)):
            rm = ScriptedRM(register=reg, lists=[])
            r = query_target_processes(str(app), rm)
            assert r["ok"] is False and r["error_kind"] == expect_kind and r["error_code"] == expect_code and rm.ended == [4242] and r["session_open"] is False, (reg, r)
        # ZH: 查询失败（87）与 Out Of Range 异常：结束会话并返回失败；异常不转成空列表。
        # EN: GetList failure (87) and Out Of Range exception: end session and return failure; never turns into an empty list.
        rm = ScriptedRM(lists=[(87, 0, 0, [])])
        r = query_target_processes(str(app), rm)
        assert r["ok"] is False and r["error_code"] == 87 and r["error_kind"] == "api" and rm.ended == [4242] and r["pids"] == [], r
        rm = ScriptedRM(lists=[RuntimeError("Out Of Range")])
        r = query_target_processes(str(app), rm)
        assert r["ok"] is False and r["error_code"] == RM_QUERY_EXCEPTION_CODE and r["error_kind"] == "exception" and "Out Of Range" in (r["exception"] or "") and rm.ended == [4242] and r["pids"] == [], r
        assert close_check_message_key(5) == "CloseCheckUnavailable" and close_check_message_key(13) == "CloseCheckInconsistent" and close_check_message_key(12200) == "CloseCheckException"
    return {"start_fail": 5, "register_fail": 87, "list_fail": 87, "exception_code": RM_QUERY_EXCEPTION_CODE, "all_failures_closed": True}


def test_prepare_gate_blocks_exception_and_retry_cancel():
    """ZH: InstallerFlow 查询门控：异常/失败/不一致返回可理解阻断提示并可重试或取消；静默直接阻断；重试成功仅在显式重试后继续；不写请求/不改安装目录。 EN: InstallerFlow query gate: exception/failure/inconsistency return understandable blocking prompts with Retry/Cancel; silent blocks immediately; Retry proceeds only on explicit retry; no request files or install-folder changes."""
    with tempfile.TemporaryDirectory(prefix="ar_query_gate_") as td:
        app = Path(td) / "app" / "ArrayReader"
        data = Path(td) / "data"
        # ZH: 异常 + 默认取消：阻断并给 CloseCheckException，最终按 InstallCancelledByUser；不允许进入 ssInstall。
        # EN: Exception + default cancel: blocked with CloseCheckException, final InstallCancelledByUser; ssInstall must not pass.
        def raised():
            raise IndexError("Out Of Range in query")
        f = InstallerFlow(app, data, process_query=raised)
        f.initialize_wizard()
        r = f.prepare_to_install(retry_decision="cancel")
        assert r["ok"] is False and r["result"] == "cancelled_by_user" and r["dialog_message_key"] == "CloseCheckException" and r["message_key"] == "InstallCancelledByUser" and r["retry_prompt"] and r["can_retry"] and r["blocked"], r
        assert r["attempts"] == 1 and r["error_code"] == RM_QUERY_EXCEPTION_CODE and "Out Of Range" in (r["exception"] or ""), r
        assert f.blocked is True and not data.exists() and not app.exists(), (f.blocked, data.exists(), app.exists())
        try:
            f.ss_install()
            raise AssertionError("ss_install must be blocked after query exception")
        except RuntimeError as exc:
            assert "PrepareToInstall did not allow installation" in str(exc)
        # ZH: 静默模式：不弹出重试/取消，返回可理解的 CloseCheckException 阻断说明。
        # EN: Silent mode: no Retry/Cancel dialog, returns the understandable CloseCheckException block message.
        f = InstallerFlow(app, data, silent=True, process_query=raised)
        r = f.prepare_to_install(retry_decision="retry")
        assert r["ok"] is False and r["result"] == "close_check_failed" and r["message_key"] == "CloseCheckException" and r["dialog_message_key"] == "CloseCheckException" and r["retry_prompt"] is False and r["can_retry"] is False and r["blocked"], r
        # ZH: API 失败与数据不一致分别给出 CloseCheckUnavailable / CloseCheckInconsistent，并保留重试/取消。
        # EN: API failure and inconsistent data yield CloseCheckUnavailable / CloseCheckInconsistent with Retry/Cancel.
        for q, key in ((lambda: {"ok": False, "error_code": 5, "error_kind": "api"}, "CloseCheckUnavailable"),
                       (lambda: {"ok": False, "error_code": 13, "error_kind": "inconsistent"}, "CloseCheckInconsistent")):
            f = InstallerFlow(app, data, process_query=q)
            r = f.prepare_to_install(retry_decision="cancel")
            assert r["ok"] is False and r["dialog_message_key"] == key and r["message_key"] == "InstallCancelledByUser" and r["retry_prompt"] and r["blocked"], (key, r)
        # ZH: 先异常、用户选择重试、第二次成功：只有显式 Retry 才继续，且不残留 blocked。
        # EN: Exception first, user Retry, second succeeds: only explicit Retry continues and leaves no blocked state.
        calls = {"n": 0}
        def flaky():
            calls["n"] += 1
            if calls["n"] == 1:
                return {"ok": False, "error_code": RM_QUERY_EXCEPTION_CODE, "error_kind": "exception", "exception": "transient"}
            return _empty_query()
        f = InstallerFlow(app, data, process_query=flaky)
        r = f.prepare_to_install(retry_decision="retry")
        assert r["ok"] is True and r["result"] == "proceed" and calls["n"] == 2 and f.blocked is False and f.last_process_query["ok"] is True, (r, calls)
        # ZH: 一直失败且用户持续重试：达 MAX_CLOSE_ATTEMPTS 后按 attempts_exhausted/CloseFailedTimeout 阻断。
        # EN: Always failing with repeated Retry: after MAX_CLOSE_ATTEMPTS blocks as attempts_exhausted/CloseFailedTimeout.
        f = InstallerFlow(app, data, process_query=raised)
        r = f.prepare_to_install(retry_decision="retry")
        assert r["ok"] is False and r["result"] == "attempts_exhausted" and r["message_key"] == "CloseFailedTimeout" and r["attempts"] == 6 and r["blocked"], r
    return {"retry": 6, "cancel": "InstallCancelledByUser", "silent": "CloseCheckException", "api": "CloseCheckUnavailable", "inconsistent": "CloseCheckInconsistent"}


def test_fresh_installed_exited_and_settings_keep_change():
    """ZH: 模型覆盖全新安装、已安装且已退出、升级保留设置与显式修改设置（白名单交接），不写 settings.ini。 EN: Model covers fresh install, installed-and-exited, upgrade keeping settings and explicit change (whitelisted handoff), never writing settings.ini."""
    with tempfile.TemporaryDirectory(prefix="ar_query_flow_") as td:
        td = Path(td)
        # ZH: 全新安装：无旧 EXE、查询返回空，ssInstall 冻结为 fresh，语言交接写 install_language.txt，更新设置默认不写。
        # EN: Fresh install: no old EXE, query empty, ssInstall freezes fresh, language handoff writes install_language.txt and default update prefs write nothing.
        app = td / "fresh" / "ArrayReader"
        data = td / "fresh" / "data"
        f = InstallerFlow(app, data, process_query=_empty_query)
        f.initialize_wizard()
        assert f.prepare_to_install()["ok"] is True
        f.ss_install(); f.copy_payload(); f.ss_post_install()
        assert f.frozen_upgrade is False and f.completed is True and (data / "install_language.txt").is_file(), f.writes
        pref = UpdatePreferenceFlow(data, existing=False)
        pref.enter_page(str(app), existing=False)
        assert pref.freeze()["write"] is False and pref.post_install() is None and pref.writes == []
        pref2 = UpdatePreferenceFlow(td / "fresh_update", existing=False)
        pref2.enter_page(str(app), existing=False); pref2.select_mode("download_ask"); pref2.freeze(); doc = pref2.post_install()
        assert doc is not None and doc["mode"] == "download_ask" and doc["allow_network"] is True
        # ZH: 已安装且已退出：有旧 EXE、无占用、查询为空；PrepareToInstall 继续，升级身份冻结为 upgrade，原语言保留；升级默认不写更新交接，显式更改才写。
        # EN: Installed-and-exited: old EXE present, no occupants, empty query; PrepareToInstall proceeds and freezes upgrade, keeping language; upgrade writes no update handoff by default and only writes on explicit change.
        app2 = _app_with_placeholder(td, "installed")
        data2 = td / "installed_data"
        f2 = InstallerFlow(app2, data2, process_query=_empty_query)
        f2.initialize_wizard()
        assert f2.prepare_to_install()["ok"] is True
        f2.ss_install(); f2.copy_payload(); f2.ss_post_install()
        assert f2.frozen_upgrade is True and f2.completed is True and f2.writes == [], (f2.frozen_upgrade, f2.writes)
        keep = UpdatePreferenceFlow(data2, existing=True)
        snap = keep.enter_page(str(app2), existing=True)
        assert snap["existing"] is True and snap["change_choice"] is False and keep.freeze()["write"] is False and keep.post_install() is None and keep.writes == []
        change = UpdatePreferenceFlow(td / "installed_update_change", existing=True)
        change.enter_page(str(app2), existing=True); change.set_change_choice(True); change.select_mode("check_startup"); change.freeze(); doc2 = change.post_install()
        assert doc2 is not None and doc2["mode"] == "check_startup" and doc2["allow_network"] is True and doc2["explicit"] is True
        assert not any(p.name == "settings.ini" for p in td.rglob("settings.ini")), "model must never write settings.ini"
    return {"fresh": "frozen fresh", "installed_exited": "frozen upgrade", "keep": "no handoff", "change": "check_startup handoff", "settings_ini_written": False}


def test_occupied_then_normal_exit_model():
    """ZH: 模型覆盖占用后正常退出：新协议等待 exiting 退出后继续，旧版经用户确认非强制关闭后继续；取消/拒绝保持阻断不覆盖。 EN: Model covers occupied then normal exit: new protocol waits for exiting then proceeds; legacy closes normally after consent; cancel/decline keeps blocking without overwrite."""
    with tempfile.TemporaryDirectory(prefix="ar_query_occupied_") as td:
        td = Path(td)
        # ZH: 新协议：waiting→exiting→退出；PrepareToInstall 返回 exited，清理协议文件，随后 ssInstall 继续。
        # EN: New protocol: waiting then exiting then exit; PrepareToInstall returns exited, cleans protocol files and ssInstall proceeds.
        app = _app_with_placeholder(td, "new_app")
        data = td / "new_data"
        inst = RunningInstance(pid=7001, app_dir=app, version="1.3.2", protocol="new", response="exiting", waiting=True, final_delay_ticks=2, exit_delay_ticks=2)
        flow = InstallerFlow(app, data, instances=[inst])
        flow.initialize_wizard()
        res = flow.prepare_to_install()
        assert res["ok"] is True and res["result"] == "exited" and inst.running is False and flow.blocked is False, res
        assert not (data / "update_close_request.json").exists() and not (data / "update_close_ack.7001.json").exists(), [p.name for p in data.glob("*")]
        flow.ss_install(); flow.copy_payload(); flow.ss_post_install()
        assert flow.frozen_upgrade is True and flow.completed is True and flow.writes == []
        # ZH: 旧版：交互确认后非强制关闭；legacy 等待后继续，且不写语言文件。
        # EN: Legacy: non-forced close after interactive consent; proceeds after legacy wait and writes no language file.
        app2 = _app_with_placeholder(td, "legacy_app")
        data2 = td / "legacy_data"
        leg = RunningInstance(pid=7002, app_dir=app2, version="1.2.2", protocol="legacy", closes_on_legacy=True)
        flow2 = InstallerFlow(app2, data2, instances=[leg])
        res2 = flow2.prepare_to_install(consent=True)
        assert res2["ok"] is True and res2["result"] == "legacy_exited" and res2["consent_asked"] is True and res2["legacy_close_used"] is True and leg.running is False, res2
        flow2.ss_install(); flow2.copy_payload(); flow2.ss_post_install()
        assert flow2.frozen_upgrade is True and flow2.completed is True and flow2.writes == []
        # ZH: 旧版未授权/拒绝：阻断，ssInstall 抛错，不修改现有文件。
        # EN: Legacy without consent/declined: blocked, ssInstall raises and existing files remain untouched.
        app3 = _app_with_placeholder(td, "cancel_app")
        data3 = td / "cancel_data"
        leg3 = RunningInstance(pid=7003, app_dir=app3, version="1.2.2", protocol="legacy", closes_on_legacy=True)
        flow3 = InstallerFlow(app3, data3, instances=[leg3])
        res3 = flow3.prepare_to_install(consent=False)
        assert res3["ok"] is False and res3["result"] == "cancelled_by_user" and leg3.running is True and flow3.blocked is True, res3
        before = (app3 / "ArrayReader.exe").read_bytes()
        try:
            flow3.ss_install()
            raise AssertionError("ss_install must be blocked after declined consent")
        except RuntimeError:
            pass
        assert (app3 / "ArrayReader.exe").read_bytes() == before
    return {"new_protocol": "exited", "legacy": "legacy_exited", "cancel": "blocked/unchanged"}


def _top_fn(lines, name):
    """ZH: 从 [Code] 行中提取一个顶层 function/procedure，供真实 Inno 探针使用；保持与源码逐字一致。 EN: Extract one top-level function/procedure from [Code] lines for the real Inno probe, keeping source text verbatim."""
    start = next((i for i, l in enumerate(lines) if re.match(r"^(function|procedure)\s+" + re.escape(name) + r"\b", l)), None)
    assert start is not None, "function missing: " + name
    end = start + 1
    while end < len(lines) and not re.match(r"^(function|procedure)\s+", lines[end]):
        end += 1
    return "\n".join(lines[start:end]).rstrip()


def _find_iscc():
    """ZH: 定位本机 Inno Setup 6 ISCC.exe：PATH、显式环境变量、原 LOCALAPPDATA 与常见安装位置；找不到返回空串（本测试要求真实引擎必须运行）。 EN: Locate the local Inno Setup 6 ISCC.exe from PATH, an explicit env var, the original LOCALAPPDATA and common install locations; return an empty string when missing (this test requires the real engine to run)."""
    candidates = [os.environ.get("ARRAYREADER_ISCC", ""), shutil.which("ISCC.exe") or "", shutil.which("iscc") or ""]
    for base_env in ("LOCALAPPDATA", "ARRAYREADER_ORIG_LOCALAPPDATA"):
        base = os.environ.get(base_env, "")
        if base:
            candidates.append(str(Path(base) / "Programs" / "Inno Setup 6" / "ISCC.exe"))
    for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", "")):
        if base:
            candidates.append(str(Path(base) / "Inno Setup 6" / "ISCC.exe"))
    candidates += [r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe", r"C:\Program Files\Inno Setup 6\ISCC.exe"]
    for cand in candidates:
        if cand and Path(cand).is_file():
            return str(cand)
    return ""


def _read_log(path):
    """ZH: 读取 Inno /LOG（UTF-8 或带 BOM 的 UTF-16），返回文本。 EN: Read an Inno /LOG file (UTF-8 or BOM-marked UTF-16) and return text."""
    raw = Path(path).read_bytes()
    if raw.startswith(b"\xff\xfe") or raw.startswith(b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    return raw.decode("utf-8-sig", errors="replace")


def test_real_inno_engine_query_probe():
    """ZH: 从真实 ArrayReader.iss 提取 IsAbsoluteDestination/EndRmSession/QueryTargetProcesses，编译隔离最小 Inno 探针并运行真实 Restart Manager：空/无 EXE/1/3 占用与退出归零；InitializeSetup 返回 False，不安装、不写真实配置。 EN: Extract IsAbsoluteDestination/EndRmSession/QueryTargetProcesses from the real ArrayReader.iss, compile an isolated minimal Inno probe and run real Restart Manager: empty/no-EXE/1/3 occupants and zero after exit; InitializeSetup returns False, no install, no real settings."""
    iscc = _find_iscc()
    assert iscc, "ISCC.exe not found: real Inno engine probe is required (set PATH or ARRAYREADER_ISCC); do not accept a skipped real-engine probe"
    work = OUT / "real_inno_probe"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True, exist_ok=True)
    iss = (I / "ArrayReader.iss").read_text(encoding="utf-8")
    code = re.split(r"(?m)^\[Code\]\s*$", iss, maxsplit=1)[1]
    lines = code.splitlines()
    consts = "\n".join("  %s = %s;" % (m.group(1), m.group(2)) for m in re.finditer(r"(?m)^  ((?:RM_|RW_MAX_)[A-Z0-9_]+) = ([^;]+);", code))
    t0 = code.index("  TSessionKey = ")
    t1 = code.index("  TProcessIdList = array of DWORD;") + len("  TProcessIdList = array of DWORD;")
    types = code[t0:t1]
    externals = "\n".join(_top_fn(lines, n) for n in ("RmStartSession", "RmRegisterResources", "RmGetList", "RmEndSession"))
    funcs = "\n\n".join(_top_fn(lines, n) for n in ("IsAbsoluteDestination", "EndRmSession", "QueryTargetProcesses"))
    wrapper = "\n".join([
        "function InitializeSetup(): Boolean;",
        "var H, Err: DWORD; Ps: TProcessIdList; Ok: Boolean;",
        "begin",
        "  Result := False;",
        "  H := 0;",
        "  try",
        "    try",
        "      Ok := QueryTargetProcesses(ExpandConstant('{src}\\sample'), Ps, H, Err);",
        "      Log('probe finished success=' + IntToStr(Ord(Ok)) + ' count=' + IntToStr(GetArrayLength(Ps)) + ' rc=' + IntToStr(Err));",
        "    except",
        "      Log('probe exception: ' + GetExceptionMessage);",
        "    end;",
        "  finally",
        "    if H <> 0 then RmEndSession(H);",
        "  end;",
        "end;"])
    setup = "\n".join([
        "[Setup]", "AppName=ArrayReaderQueryProbe", "AppVersion=0.0.0", "CreateAppDir=no", "Uninstallable=no",
        "PrivilegesRequired=lowest", "UsePreviousAppDir=no", "CloseApplications=no", "RestartApplications=no",
        "OutputDir=" + str(work), "OutputBaseFilename=ArrayReaderQueryProbe", "DisableDirPage=yes", "DisableProgramGroupPage=yes"])
    probe_iss = setup + "\n[Code]\nconst\n" + consts + "\ntype\n" + types + "\n" + externals + "\n\n" + funcs + "\n\n" + wrapper + "\n"
    (work / "probe.iss").write_text(probe_iss, encoding="utf-8")
    cp = subprocess.run([iscc, str(work / "probe.iss")], cwd=str(work), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
    (work / "iscc_compile.log").write_text((cp.stdout or "") + "\n--- STDERR ---\n" + (cp.stderr or ""), encoding="utf-8")
    assert cp.returncode == 0, ((cp.stdout or "") + (cp.stderr or ""))[-1500:]
    probe = work / "ArrayReaderQueryProbe.exe"
    assert probe.is_file(), probe
    probe_bytes = probe.stat().st_size
    probe_sha256 = hashlib.sha256(probe.read_bytes()).hexdigest()
    sample = work / "sample"
    sample.mkdir(parents=True, exist_ok=True)
    placeholder = sample / "ArrayReader.exe"
    placeholder.write_bytes(b"placeholder-not-executable; query probe only")
    helper = "import sys; f=open(sys.argv[1], 'rb'); print('READY', flush=True); sys.stdin.readline(); f.close()"

    def run_probe(tag):
        """ZH: 运行隔离探针并解析 /LOG；返回成功位、计数与错误码。 EN: Run the isolated probe and parse /LOG; return success flag, count and error code."""
        log = work / ("probe-" + tag + ".log")
        if log.exists():
            log.unlink()
        rp = subprocess.run([str(probe), "/SILENT", "/LOG=" + str(log)], cwd=str(work), capture_output=True, timeout=60)
        text = _read_log(log)
        m = re.search(r"probe finished success=(\d+) count=(\d+) rc=(\d+)", text)
        assert m is not None, (tag, text[-1200:])
        assert "probe exception:" not in text, (tag, text[-1200:])
        assert "InitializeSetup returned False; aborting." in text, (tag, text[-1000:])
        assert rp.returncode == 1, (tag, rp.returncode)
        return {"success": int(m.group(1)), "count": int(m.group(2)), "rc": int(m.group(3)), "log": log.name, "exit": rp.returncode}

    holders = []

    def start_holders(n):
        """ZH: 启动 n 个只读持有占位文件的 Python 子进程，READY 后返回；这些进程只用于真实 Restart Manager 检测。 EN: Start n Python helpers holding the placeholder file read-only and wait for READY; they only serve real Restart Manager detection."""
        ps = []
        for _ in range(n):
            p = subprocess.Popen([sys.executable, "-c", helper, str(placeholder)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            ps.append(p)
        for p in ps:
            line = p.stdout.readline().strip() if p.stdout is not None else ""
            assert line == "READY", line
        return ps

    def stop_holders(ps):
        """ZH: 让助手进程正常退出（关闭文件句柄），超时再兜底终止。 EN: Let helper processes exit normally (closing file handles), with a fallback termination on timeout."""
        for p in ps:
            try:
                if p.stdin is not None:
                    p.stdin.write("exit\n"); p.stdin.flush()
            except Exception:
                pass
        for p in ps:
            try:
                p.wait(timeout=6)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
                p.wait(timeout=5)

    try:
        out = {}
        out["empty"] = run_probe("empty")
        assert out["empty"]["success"] == 1 and out["empty"]["count"] == 0 and out["empty"]["rc"] == 0, out["empty"]
        placeholder.unlink()
        out["no_exe"] = run_probe("no-exe")
        assert out["no_exe"]["success"] == 1 and out["no_exe"]["count"] == 0 and out["no_exe"]["rc"] == 0, out["no_exe"]
        placeholder.write_bytes(b"placeholder-not-executable; query probe only")
        for n in (1, 3):
            hs = start_holders(n)
            holders.extend(hs)
            time.sleep(0.4)
            got = run_probe("occupied-%d" % n)
            out["occupied_%d" % n] = got
            assert got["success"] == 1 and got["count"] == n and got["rc"] == 0, (n, got)
            stop_holders(hs)
            holders = [p for p in holders if p not in hs]
            time.sleep(0.3)
            after = run_probe("after-exit-%d" % n)
            out["after_exit_%d" % n] = after
            assert after["success"] == 1 and after["count"] == 0 and after["rc"] == 0, (n, after)
    finally:
        if holders:
            stop_holders(holders)
        shutil.rmtree(sample, ignore_errors=True)
        try:
            probe.unlink()
        except OSError:
            pass
    assert not probe.exists(), "dummy probe executable must be removed from evidence"
    summary = {"engine": "inno_setup_6_7_3_real_probe", "results": out, "probe_bytes": probe_bytes, "probe_sha256": probe_sha256,
               "artifact_removed": True, "note": "probe InitializeSetup returns False by design; no files/install/release generated; dummy probe executable removed after hashing, logs and probe.iss kept"}
    (OUT / "real_probe_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return {"engine": "inno_setup_6_7_3_real_probe", "iscc": iscc, "results": out, "probe_bytes": probe_bytes, "probe_sha256": probe_sha256, "artifact_removed": True, "note": summary["note"]}


def main():
    """ZH: 运行全部越界返修回归并写结果 JSON；区分 Python 模型与真实 Inno 探针。 EN: Run all out-of-range repair regressions and write result JSON, separating the Python model from the real Inno probe."""
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("source_contract_and_static_checker", test_source_contract_and_static_checker),
                     ("model_zero_one_many_and_have", test_model_zero_one_many_and_have),
                     ("model_more_data_counts_limits_and_inconsistent", test_model_more_data_counts_limits_and_inconsistent),
                     ("model_query_failures_and_exceptions", test_model_query_failures_and_exceptions),
                     ("prepare_gate_blocks_exception_and_retry_cancel", test_prepare_gate_blocks_exception_and_retry_cancel),
                     ("fresh_installed_exited_and_settings_keep_change", test_fresh_installed_exited_and_settings_keep_change),
                     ("occupied_then_normal_exit_model", test_occupied_then_normal_exit_model),
                     ("real_inno_engine_query_probe", test_real_inno_engine_query_probe)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES),
           "engine_scope": {"python_model": "installer_state_model.query_target_processes / InstallerFlow / UpdatePreferenceFlow (no real install)",
                            "real_inno": "ISCC-compiled minimal probe from real ArrayReader.iss functions + Windows Restart Manager (InitializeSetup returns False; no install)"},
           "results": RES,
           "note": "未运行真实安装器/候选包；1.3.1/1.3.2 升级与同版修复、/LOG、偏好与前后版本证据待发布流程在隔离用户/VM 验证。现有 1.3.2 安装包未改。"}
    (OUT / "query_target_processes_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
