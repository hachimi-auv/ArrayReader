"""ZH: 1.3.0实测反馈01 安装器源码验收：早期 {app} 探测、始终欢迎页、原生独立复选框/DPI、旧实例 RM+request/ack、日志脱敏、README/languages 与 update_handoff 对齐，并做隔离 ISCC 语法编译。
EN: Feedback-01 installer source acceptance: early {app} probe, always-shown welcome, native independent checkboxes/DPI, running-instance RM+request/ack, sanitized logs, README/languages and update_handoff alignment, plus an isolated ISCC syntax compile.
"""
from __future__ import annotations
import hashlib, json, os, re, shutil, subprocess, sys, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修01" / "installer" / "evidence"
I = SRC / "installer"
RES = {}


def note(name, fn):
    """ZH: 运行一个反馈01 源码验收用例并记录结果。 EN: Run one feedback-01 source acceptance case and record its result."""
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)


def _sections(text):
    """ZH: 按 Inno 节名收集行。 EN: Collect .iss lines by Inno section name."""
    out = {}; cur = None
    for ln in text.splitlines():
        if ln.strip().startswith("[") and ln.strip().endswith("]"):
            cur = ln.strip()[1:-1]; out.setdefault(cur, [])
        elif cur is not None:
            out[cur].append(ln)
    return out


def _body(sec, name):
    """ZH: 返回某节非空非注释行。 EN: Return non-empty, non-comment lines of a section."""
    return [l.strip() for l in sec.get(name, []) if l.strip() and not l.strip().startswith((";", "//"))]


def _fn(code_nc, name):
    """ZH: 提取 [Code] 中一个顶层函数/过程。 EN: Extract one top-level function/procedure from [Code]."""
    m = re.search(r"(?ms)^\s*(?:function|procedure)\s+" + re.escape(name) + r"\b.*?(?=^\s*(?:function|procedure)\s+|\Z)", code_nc)
    return m.group(0) if m else ""


def _messages(sec):
    """ZH: 解析 Messages/CustomMessages 为 zh/en 字典。 EN: Parse Messages/CustomMessages into zh/en dictionaries."""
    std = {}; custom = {}
    for target, name in ((std, "Messages"), (custom, "CustomMessages")):
        for l in _body(sec, name):
            if "=" not in l:
                continue
            k, v = l.split("=", 1); k = k.strip()
            target[k] = v.strip()
    return std, custom


def _load():
    """ZH: 读取并解析真实 .iss 与其源码片段。 EN: Read and parse the real .iss and its source fragments."""
    iss = (I / "ArrayReader.iss").read_text(encoding="utf-8")
    sec = _sections(iss)
    code = "\n".join(sec.get("Code", []))
    code_nc = "\n".join(l for l in code.splitlines() if not l.strip().startswith("//"))
    return iss, sec, code, code_nc


def test_static_checker():
    """ZH: 运行静态检查并保存结果，要求 62 项（以实际用例数为准）全通过及关键用例为真。 EN: Run the static checker and save its result; require all cases to pass and key feedback cases to be true."""
    p = subprocess.run([sys.executable, "-B", str(SRC / "tools" / "check_installer_source.py")], cwd=str(SRC), capture_output=True, text=True, encoding="utf-8")
    data = json.loads(p.stdout)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "check_installer_source.json").write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert p.returncode == 0 and data.get("ok") is True, [k for k, v in data.get("cases", {}).items() if not v]
    required = ("welcome_always_and_no_skip_page", "tasks_no_early_check", "pure_directory_probe", "wizard_dir_value_guarded",
                "no_early_app_expansion", "freeze_at_ssinstall_before_copy", "uses_frozen_upgrade_not_recheck_in_post",
                "native_checkboxes_replace_list", "checkbox_dpi_safe_layout", "stale_language_task_cleared",
                "task_checkbox_summary_consistency", "close_policy_disabled_custom", "restart_manager_target_only",
                "close_protocol_contract", "per_pid_ack_preference", "waiting_and_bounded_wait", "legacy_version_gate",
                "ack_validation_strict", "close_silent_and_legacy_policy", "close_messages_bilingual_and_warnings",
                "log_minimal_no_paths", "readme_feedback01_contract")
    for name in required:
        assert data["cases"].get(name) is True, name
    return {"ok": True, "cases": len(data["cases"]), "required": list(required), "note": data.get("note")}


def test_no_early_app_probe_and_welcome_copy():
    """ZH: 源码层核对：无 ShouldSkipPage/IsUpgrade/[Tasks] Check；{app} 仅在 PrepareToInstall/FreezeUpgradeState 展开；WizardDirValue 仅经初始化守卫读取；欢迎页始终显示且文案对新装/升级均成立。 EN: Source-level check: no ShouldSkipPage/IsUpgrade/[Tasks] Check; {app} expands only in PrepareToInstall/FreezeUpgradeState; WizardDirValue is read only behind the init guard; Welcome always shows with copy valid for fresh and upgrade."""
    iss, sec, code, code_nc = _load()
    for forbidden in ("ShouldSkipPage", "function IsUpgrade", "Check: IsUpgrade", "GetCurrentDir", "SetCurrentDir", "InitializeSetup"):
        assert forbidden not in code_nc, forbidden
    setup = {}
    for l in _body(sec, "Setup"):
        if "=" in l:
            k, v = l.split("=", 1); setup[k.strip()] = v.strip()
    assert setup.get("DisableWelcomePage") == "no" and setup.get("DisableDirPage") == "no"
    tasks_text = "\n".join(_body(sec, "Tasks"))
    assert "Check:" not in tasks_text and "{app}" not in tasks_text
    assert tasks_text.count('Name: "desktopicon"') == 1 and tasks_text.count('Name: "changelanguage"') == 1
    assert "UsePreviousTasks=no" in iss and "UsePreviousAppDir=yes" in iss
    app_calls = code_nc.count("ExpandConstant('{app}')")
    assert app_calls == 2, app_calls
    assert "ExpandConstant('{app}')" in _fn(code_nc, "PrepareToInstall") and "ExpandConstant('{app}')" in _fn(code_nc, "FreezeUpgradeState")
    for name in ("InitializeWizard", "CurPageChanged", "UpdateReadyMemo", "UpdateFinishedText", "RefreshTasksPage", "CurrentWizardDir", "DirectoryHasInstallation"):
        assert "ExpandConstant('{app}')" not in _fn(code_nc, name), name
    assert code_nc.count("WizardDirValue") == 1
    cwd_fn = _fn(code_nc, "CurrentWizardDir")
    assert "if not WizardInitialized then Exit;" in cwd_fn and "WizardDirValue" in cwd_fn
    init_fn = _fn(code_nc, "InitializeWizard")
    assert "WizardInitialized := True;" in init_fn and "WizardDirValue" not in init_fn and "DirectoryHasInstallation" not in init_fn and "CurrentWizardDir" not in init_fn
    probe_fn = _fn(code_nc, "DirectoryHasInstallation")
    assert "Dest := NormalizeDestination(Dir);" in probe_fn and "if Dest = '' then Exit;" in probe_fn and "if not IsAbsoluteDestination(Dest) then Exit;" in probe_fn
    assert "FileExists(AddBackslash(Dest) + 'ArrayReader.exe')" in probe_fn
    assert not any(x in probe_fn for x in ("ExpandConstant", "WizardForm", "WizardDirValue", "GetCurrentDir", "WizardInitialized"))
    std, custom = _messages(sec)
    zh_welcome = std["chinesesimplified.WelcomeLabel2"]; en_welcome = std["english.WelcomeLabel2"]
    assert "更新或修复" in zh_welcome and "保留现有设置" in zh_welcome and "首次启动" not in zh_welcome
    assert "updated or repaired" in en_welcome and "existing settings kept" in en_welcome and "first start" not in en_welcome
    assert "更新或修复默认保留原有软件语言" in std["chinesesimplified.SelectDirLabel3"] and "updates and repairs keep the current app language" in std["english.SelectDirLabel3"]
    assert zh_welcome.count("%n") <= 4 and en_welcome.count("%n") <= 4
    return {"expand_app_calls": app_calls, "wizard_dir_value_calls": 1, "should_skip_page": False, "tasks_check": False, "welcome_always": True, "welcome_zh": zh_welcome}


def test_native_checkboxes_single_set_and_dpi_layout():
    """ZH: 核对原生独立 TNewCheckBox 单套可见选项、隐藏 TasksList、双向任务同步、返回改路径清勾选、摘要/完成/静默/语言交接一致及 DPI 安全边距。 EN: Verify one visible set of native TNewCheckBox controls, hidden TasksList, two-way task sync, destination-change clearing, summary/finished/silent/language consistency and DPI-safe margins."""
    iss, sec, code, code_nc = _load()
    init_fn = _fn(code_nc, "InitializeWizard")
    refresh_fn = _fn(code_nc, "RefreshTasksPage")
    layout_fn = _fn(code_nc, "ComputeTasksLayout")
    update_layout_fn = _fn(code_nc, "UpdateTasksLayout")
    desktop_click = _fn(code_nc, "DesktopCheckClick")
    language_click = _fn(code_nc, "LanguageCheckClick")
    memo_fn = _fn(code_nc, "UpdateReadyMemo")
    finished_fn = _fn(code_nc, "UpdateFinishedText")
    post = code_nc.split("if CurStep <> ssPostInstall then Exit;")[-1]
    assert code_nc.count("TNewCheckBox.Create(WizardForm.SelectTasksPage)") == 2
    assert "TNewCheckListBox.Create" not in code_nc and "TNewCheckListBox" not in code_nc
    assert "WizardForm.TasksList.Visible := False;" in init_fn and "WizardForm.TasksList.TabStop := False;" in init_fn
    assert "OptionsNote := WizardForm.SelectTasksLabel;" in init_fn and "OptionsNote := TNewStaticText.Create" not in code_nc
    assert "OptionsGroupLabel := TNewStaticText.Create(WizardForm.SelectTasksPage);" in init_fn
    assert "DesktopCheck.Caption := CustomMessage('DesktopTask');" in init_fn and "LanguageCheck.Caption := CustomMessage('ChangeLanguageTask');" in init_fn
    assert "DesktopCheck.OnClick := @DesktopCheckClick;" in init_fn and "LanguageCheck.OnClick := @LanguageCheckClick;" in init_fn
    assert "WizardSelectTasks('desktopicon')" in desktop_click and "WizardSelectTasks('!desktopicon')" in desktop_click
    assert "WizardSelectTasks('changelanguage')" in language_click and "WizardSelectTasks('!changelanguage')" in language_click and "if not CurrentUpgrade then" in language_click
    assert "DesktopCheck.Checked := WizardIsTaskSelected('desktopicon');" in refresh_fn
    assert "LanguageCheck.Visible := CurrentUpgrade;" in refresh_fn and "LanguageCheck.Enabled := CurrentUpgrade;" in refresh_fn and "LanguageCheck.TabStop := CurrentUpgrade;" in refresh_fn
    assert "WizardIsTaskSelected('changelanguage')" in refresh_fn
    assert "CurrentUpgrade := DirectoryHasInstallation(Dest);" in refresh_fn and "LastTasksDestination := Dest;" in refresh_fn
    assert "if (LastTasksDestination <> '') and (not SameText(LastTasksDestination, Dest)) then" in refresh_fn
    assert "if not CurrentUpgrade then" in refresh_fn and refresh_fn.count("WizardSelectTasks('!changelanguage');") >= 2
    assert "WizardForm.ActiveControl := DesktopCheck;" in refresh_fn
    assert "OptionsSafeLeft := ScaleX(4);" in init_fn and "OptionsCheckWidth := OptionsPageWidth - (OptionsSafeLeft * 2);" in init_fn
    assert "CheckHeight := ScaleY(17);" in layout_fn and "DesktopCheck.Height := CheckHeight;" in layout_fn and "LanguageCheck.Height := CheckHeight;" in layout_fn
    assert "WizardForm.AdjustLabelHeight(OptionsNote);" in layout_fn
    assert "ComputeTasksLayout(FullNote, False)" in update_layout_fn and "ComputeTasksLayout(ShortNote, False)" in update_layout_fn and "ComputeTasksLayout(ShortNote, True)" in update_layout_fn
    assert "tasks_layout overflow=1" in update_layout_fn
    assert "DesktopSelected := WizardIsTaskSelected('desktopicon');" in memo_fn and "LanguageSelected := UpgradeMode and WizardIsTaskSelected('changelanguage');" in memo_fn
    assert "Dest := CurrentWizardDir;" in memo_fn and "UpgradeMode := DirectoryHasInstallation(Dest);" in memo_fn and "CurrentUpgrade" not in memo_fn
    assert "WizardIsTaskSelected('desktopicon')" in finished_fn and "if FrozenUpgrade then" in finished_fn and "DirectoryHasInstallation" not in finished_fn
    assert "Tasks: desktopicon" in "\n".join(_body(sec, "Icons"))
    assert "FrozenUpgrade and WizardIsTaskSelected('changelanguage')" in post and "not FrozenUpgrade" in post
    assert "TNewCheckBox" in iss and "Caption := ' ' " not in code_nc and "TBitmapImage.Create" not in code_nc
    _, custom = _messages(sec)
    assert custom["chinesesimplified.DesktopTask"].startswith("创建桌面快捷方式") and "&D" in custom["chinesesimplified.DesktopTask"]
    assert custom["english.DesktopTask"] == "Create a &desktop shortcut"
    assert custom["chinesesimplified.ChangeLanguageTask"] == "同时将软件语言更改为「简体中文」" and custom["english.ChangeLanguageTask"] == "Also change the app language to English"
    return {"native_checkbox_count": 2, "tasks_list_hidden": True, "group_label": True, "safe_margin_design": 4, "checkbox_height_design": 17, "sync": "checkbox <-> hidden task <-> summary/Icons/finished/language handoff"}


def test_running_instance_rm_protocol_and_safe_silent():
    """ZH: 核对复修01 旧实例协议：内置关闭关闭、仅 RM 目标 EXE、无强杀/按名、waiting/exiting/declined、per-PID 优先、8s 版本门控（<=1.3.0）、45s 有界等待、UNCONFIRMED、重试/清理、日志无个人路径。 EN: Verify rework01 instance protocol: built-in close disabled, RM targets only the target EXE, no force/process-name kill, waiting/exiting/declined, per-PID preference, 8s version gate (<=1.3.0), 45s bounded wait, UNCONFIRMED, retries/cleanup and sanitized logs."""
    iss, sec, code, code_nc = _load()
    setup = {}
    for l in _body(sec, "Setup"):
        if "=" in l:
            k, v = l.split("=", 1); setup[k.strip()] = v.strip()
    assert setup.get("CloseApplications") == "no" and setup.get("RestartApplications") == "no"
    assert "CloseApplications=force" not in iss and "RestartApplications=yes" not in iss and "AppMutex" not in iss
    run_text = "\n".join(_body(sec, "Run"))
    assert run_text.count("Filename:") == 1 and "postinstall skipifsilent" in run_text and "nowait" in run_text
    for decl in ("RmStartSession", "RmRegisterResources", "RmGetList", "RmShutdown", "RmEndSession"):
        assert decl in code_nc, decl
    query_fn = _fn(code_nc, "QueryTargetProcesses")
    prepare_fn = _fn(code_nc, "PrepareToInstall")
    protocol_fn = _fn(code_nc, "TryCloseViaProtocol")
    ack_fn = _fn(code_nc, "ValidateAckText")
    version_fn = _fn(code_nc, "TargetLegacyVersionState")
    cleanup_fn = _fn(code_nc, "CleanupCloseFiles")
    perpid_fn = _fn(code_nc, "PerPidAckPath")
    assert "Files[0] := AddBackslash(TargetDir) + 'ArrayReader.exe';" in query_fn
    assert "RmRegisterResources(SessionHandle, 1, Files, 0, Apps, 0, Services)" in query_fn
    assert "RmShutdown(SessionHandle, 0, 0)" in prepare_fn
    for forbidden in ("RmForceShutdown", "TerminateProcess", "CreateToolhelp32Snapshot", "taskkill", "FindWindow", "EnumWindows", "GetWindowThreadProcessId", "ShutdownWindows"):
        assert forbidden not in code_nc, forbidden
    assert code_nc.count("RmForceShutdown") == 0 and "force" not in "\n".join(l for l in code_nc.splitlines() if "RmShutdown" in l).lower()
    assert "CLOSE_REQUEST_NAME = 'update_close_request.json';" in code_nc and "CLOSE_ACK_NAME = 'update_close_ack.json';" in code_nc
    assert "CLOSE_ACK_PID_PREFIX = 'update_close_ack.';" in code_nc and "CLOSE_ACK_PID_EXT = '.json';" in code_nc
    assert "CLOSE_KIND_REQUEST = 'arrayreader.update.close';" in code_nc and "CLOSE_KIND_ACK = 'arrayreader.update.close.ack';" in code_nc
    req_fn = _fn(code_nc, "BuildCloseRequestJson")
    for field in ('"schema":1', '"kind":', '"target_app_dir":', '"pid":', '"pids":[', '"nonce":', '"requested_utc":'):
        assert field in req_fn, field
    assert "SaveStringsToUTF8FileWithoutBOM(RequestPath, Lines, False)" in _fn(code_nc, "WriteRequestFile")
    assert "LoadStringsFromFile(FilePath, Lines)" in _fn(code_nc, "ReadTextFile")
    assert "Hex4Value" in code_nc and "Chr(D)" in code_nc
    assert "RequestedUtc := UtcNowIso();" in prepare_fn and "TryCloseViaProtocol(TargetDir, Nonce, RequestedUtc, Pids, Outcome, Detail, ErrorCode)" in prepare_fn
    assert "ValidateAckText(AckText, TargetDir, Nonce, RequestedUtc, AckPid, AckStatus, AckReason)" in protocol_fn
    assert "PerPidPath := PerPidAckPath(DataDir, Pid);" in protocol_fn and "ReadTextFile(PerPidPath, AckText)" in protocol_fn
    assert "AckSource := 'per-pid'" in protocol_fn and "AckSource := 'shared'" in protocol_fn and "(AckPid = Pid)" in protocol_fn
    assert "ReadTextFile(AckPath, AckText)" in protocol_fn
    assert "AckStatus = 'waiting'" in protocol_fn and "AckStatus = 'exiting'" in protocol_fn and "AckStatus = 'declined'" in protocol_fn
    assert "SeenProtocol := True;" in protocol_fn and "if (not SeenProtocol) and (Tick >= CLOSE_ACK_GRACE_TICKS) then" in protocol_fn
    assert "AckKind <> CLOSE_KIND_ACK" in ack_fn and "AckNonce <> Nonce" in ack_fn and "SameText(NormalizeDestination(AckDir), TargetDir)" in ack_fn
    assert "IsUtcZTimestamp(AckAcked)" in ack_fn and "AckAcked < RequestedUtc" in ack_fn and "IsAllowedDeclineReason(AckReason)" in ack_fn
    assert "function IsAllowedDeclineReason" in code_nc and all(("'" + r + "'") in _fn(code_nc, "IsAllowedDeclineReason") for r in ("recording", "device_busy", "save_failed", "user_cancelled", "capture_active", "firmware_busy", "target_changed", "timeout"))
    assert "GetVersionComponents(ExePath, Major, Minor, Revision, Build)" in version_fn and "PackVersionComponents(CLOSE_LEGACY_MAJOR, CLOSE_LEGACY_MINOR, CLOSE_LEGACY_REVISION, CLOSE_LEGACY_BUILD)" in version_fn
    assert "ComparePackedVersion(Packed, LegacyMax) <= 0" in version_fn and "if Major = 0 then Exit;" in version_fn and "GetFileVersion" not in code_nc
    assert "CLOSE_LEGACY_MAJOR = 1;" in code_nc and "CLOSE_LEGACY_MINOR = 3;" in code_nc and "CLOSE_LEGACY_REVISION = 0;" in code_nc and "CLOSE_LEGACY_BUILD = 0;" in code_nc
    assert "Outcome := CLOSE_OUTCOME_DECLINED;" in protocol_fn and "Outcome := CLOSE_OUTCOME_UNCONFIRMED;" in protocol_fn and "Outcome := CLOSE_OUTCOME_CONFIRMED_LEGACY;" in protocol_fn and "Outcome := CLOSE_OUTCOME_TIMEOUT;" in protocol_fn
    assert "CLOSE_POLL_MS = 250;" in code_nc and "CLOSE_ACK_GRACE_TICKS = 32;" in code_nc and "CLOSE_MAX_WAIT_TICKS = 180;" in code_nc and "CLOSE_LEGACY_TICKS = 80;" in code_nc and "MAX_CLOSE_ATTEMPTS = 6;" in code_nc
    assert "CLOSE_EXIT_TICKS" not in code_nc and "for Tick := 1 to CLOSE_MAX_WAIT_TICKS do" in protocol_fn
    assert "function CleanupCloseFiles(var Pids: TProcessIdList): Boolean;" in cleanup_fn and "DeleteFile(PerPidAckPath(DataDir, Pids[I]));" in cleanup_fn
    assert "DeleteFile(AddBackslash(DataDir) + CLOSE_REQUEST_NAME);" in cleanup_fn and "DeleteFile(AddBackslash(DataDir) + CLOSE_ACK_NAME);" in cleanup_fn
    assert "CleanupCloseFiles(Pids);" in protocol_fn and "CleanupCloseFiles(Pids);" in prepare_fn
    assert "for Attempt := 1 to MAX_CLOSE_ATTEMPTS do" in prepare_fn and "attempts_exhausted" in prepare_fn
    assert prepare_fn.index("silent_legacy_blocked") < prepare_fn.index("RmShutdown(SessionHandle, 0, 0)")
    assert prepare_fn.index("result=unconfirmed") < prepare_fn.index("RmShutdown(SessionHandle, 0, 0)")
    assert "RunningInstancesPrompt" not in prepare_fn and "ConsentGiven" not in prepare_fn
    assert "LegacyClosePrompt" in prepare_fn and "MB_OKCANCEL or MB_DEFBUTTON2" in prepare_fn and "LegacyRetryPrompt" in prepare_fn
    assert "UnconfirmedPrompt" in prepare_fn and "UnconfirmedAbort" in prepare_fn and "CloseTimeoutPrompt" in prepare_fn and "CloseDeclined" in prepare_fn and "CloseRequestWriteFailed" in prepare_fn and "CloseFailedTimeout" in prepare_fn
    assert "if UserChoice = idRetry then Continue;" in prepare_fn and "MB_RETRYCANCEL" in prepare_fn
    assert "WaitTargetClear(TargetDir, CLOSE_LEGACY_TICKS, CLOSE_RM_RECHECK_EVERY, ErrorCode)" in prepare_fn
    log_lines = [ln.strip() for ln in code_nc.splitlines() if "Log(" in ln]
    joined = "\n".join(log_lines)
    for forbidden in ("+ TargetDir", "+ Dest", "+ FinalDir", "+ DataDir", "+ CurrentWizardDir", "WizardDirValue", "ExpandConstant", "{app}", "RequestPath", "AckPath", "PerPidPath", "GetUserName"):
        assert forbidden not in joined, forbidden
    assert all((not re.search(r"\bTargetDir\b", ln)) or ("IsAbsoluteDestination(TargetDir)" in ln) for ln in log_lines), log_lines
    assert all((not re.search(r"\bDest\b", ln)) or ("IsAbsoluteDestination(Dest)" in ln) for ln in log_lines), log_lines
    assert all((not re.search(r"\bFinalDir\b", ln)) or ("IsAbsoluteDestination(FinalDir)" in ln) for ln in log_lines), log_lines
    assert not any(re.search(r"\+\s*(?:TargetDir|Dest|FinalDir|DataDir|CurrentWizardDir|RequestPath|AckPath|PerPidPath)\b", ln) for ln in log_lines), log_lines
    assert not any(re.search(r"\b(?:Pids?|AckPid|PerPidPath)\b", ln) for ln in log_lines), log_lines
    for event in ("AR: page_changed", "dir_ready=", "AR: tasks_page", "AR: freeze", "upgrade=", "AR: prepare_install", "AR: close_request", "AR: close_ack", "AR: legacy_close", "AR: ss_install", "AR: ss_post_install", "frozen_upgrade=", "close_ack status=waiting", "close_ack status=declined", "legacy_version state=", "prepare_install legacy_confirmed=1", "prepare_install result=unconfirmed", "prepare_install attempt="):
        assert event in joined, event
    readme = (I / "README.md").read_text(encoding="utf-8")
    for text_token in ("保存", "取消", "旧版", "静默", "强杀", "waiting", "exiting", "declined", "per-PID", "45 秒", "UNCONFIRMED", "confirmed legacy", "1.3.0"):
        assert text_token in iss or text_token in readme, text_token
    return {"close_apps": "no", "restart_apps": "no", "rm_target": "{app}\\ArrayReader.exe only", "force_kill": False, "timings": {"ack_grace_s": 8, "wait_timeout_s": 45, "legacy_wait_s": 20, "max_attempts": 6, "legacy_max_version": "1.3.0"}, "per_pid": True, "waiting": True, "unconfirmed": True, "log_events": len(log_lines)}


def test_readme_languages_and_update_handoff_alignment():
    """ZH: README/languages.json 与复修01 协议一致，并检查 update_handoff.py 交接接口；app 侧新协议由主 Agent 负责，若尚未切换到 waiting/per-PID 则记录 pending 而不失败。 EN: README/languages.json agree with rework01 and the update_handoff.py handoff interface is checked; the app side is owned by the main agent, so an app-side not yet switched to waiting/per-PID is recorded as pending rather than failing."""
    readme = (I / "README.md").read_text(encoding="utf-8")
    langs = json.loads((I / "languages.json").read_text(encoding="utf-8"))
    for token in ("1.3.0实测反馈01", "复修01", "Welcome 始终显示", "TNewCheckBox", "WizardDirValue", "WizardInitialized", "DirectoryHasInstallation",
                  "ssInstall", "CloseApplications=no", "RestartApplications=no", "update_close_request.json", "update_close_ack.json",
                  "update_close_ack.<pid>.json", "arrayreader.update.close.ack", "Restart Manager", "RmForceShutdown", "confirmed legacy",
                  "UNCONFIRMED", "waiting", "exiting", "declined", "per-PID", "8 秒", "45 秒", "20 秒", "250ms",
                  "update_handoff.py", "未运行安装器", "未测项.md", "语法编译", "not inherited from a previous installation",
                  "make_wizard_art.py", "ChineseSimplified.isl", "compiler:Default.isl", "is-6_7_3", "1.3.0"):
        assert token in readme, token
    assert "升级时跳过 Welcome" not in readme and "不运行 ISCC" not in readme and "升级/修复继续按" not in readme
    assert "旧版" in readme and "允许取消" in readme and "保存" in readme and "强杀" in readme and "RmForceShutdown" in readme
    assert "安装器不写 `settings.ini`" in readme and "不改主题/工作区/记录/联网授权" in readme
    cp = langs["close_protocol"]
    assert langs.get("close_ack_pid_file") == "update_close_ack.<pid>.json"
    assert cp["schema"] == 1 and cp["request_kind"] == "arrayreader.update.close" and cp["ack_kind"] == "arrayreader.update.close.ack"
    assert cp["statuses"] == ["waiting", "exiting", "declined"] and cp["ack_grace_seconds"] == 8 and cp["wait_timeout_seconds"] == 45 and cp["legacy_close_wait_seconds"] == 20 and cp["max_close_attempts"] == 6
    assert cp["legacy_max_version"] == "1.3.0" and cp["decline_reasons"] == ["recording", "device_busy", "save_failed", "user_cancelled", "capture_active", "firmware_busy", "target_changed", "timeout"]
    assert cp["requested_utc_format"] == "YYYY-MM-DDTHH:MM:SSZ" and "per-PID" in cp["ack_preference"] and "UNCONFIRMED" in cp["legacy_confirmation"]
    assert "update_handoff.py" in cp["app_side_contract"] and "waiting" in cp["app_side_contract"]
    sys.path.insert(0, str(SRC))
    assert (SRC / "arrayreader" / "update_handoff.py").is_file()
    from arrayreader import update_handoff as UH
    functions = {name: callable(getattr(UH, name, None)) for name in ("write_close_request", "read_close_request", "ack_close_request", "default_target_app_dir", "canonical_app_dir", "dirs_equal")}
    assert all(functions.values()), functions
    app_statuses = tuple(getattr(UH, "CLOSE_ACK_STATUSES", ()))
    app_new_protocol = "waiting" in app_statuses
    if app_new_protocol:
        assert app_statuses == tuple(cp["statuses"]), app_statuses
        assert getattr(UH, "CLOSE_ACK_NAME", "") == "update_close_ack.json"
        assert getattr(UH, "CLOSE_REQUEST_KIND", "") == cp["request_kind"] and getattr(UH, "CLOSE_ACK_KIND", "") == cp["ack_kind"]
    return {"readme_bytes": len(readme.encode("utf-8")), "languages_protocol": cp, "handoff_module": str(UH.__file__), "app_side_new_protocol": app_new_protocol, "handoff_functions": functions, "note": "app-side waiting/per-PID is owned by the main agent; pending is tolerated in installer-only verification"}

def _find_iscc():
    """ZH: 定位本机 ISCC.exe；未找到返回空串（测试将记录 skipped）。 EN: Locate local ISCC.exe; return an empty string when absent (test records skipped)."""
    found = shutil.which("ISCC.exe") or shutil.which("iscc")
    if found:
        return found
    base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Programs" / "Inno Setup 6" / "ISCC.exe"
    return str(base) if base.is_file() else ""


def test_isolated_iscc_syntax_compile():
    """ZH: 仅在 evidence/iscc_syntax_check 内用 dummy 输入编译安装器验证语法；记录产物体积/哈希/日志后删除 dummy 产物与输入，不运行安装器、不写发布目录。 EN: Compile the installer with dummy input only under evidence/iscc_syntax_check to verify syntax; record artifact size/hash/log then remove the dummy artifact and input, never running the installer or writing the release folder."""
    iscc = _find_iscc()
    if not iscc:
        return {"skipped": True, "reason": "ISCC.exe not found"}
    work = OUT / "iscc_syntax_check"
    inp = work / "input"; outdir = work / "output"
    if outdir.exists():
        shutil.rmtree(outdir)
    inp.mkdir(parents=True, exist_ok=True); outdir.mkdir(parents=True, exist_ok=True)
    (inp / "ArrayReader.exe").write_bytes(b"MZ dummy fixture for ISCC syntax check only; never run this installer")
    version = "0.0.0-syntaxcheck"
    cmd = [iscc, "/DARRAYREADER_VERSION=" + version, "/DARRAYREADER_INPUT_DIR=" + str(inp), "/DARRAYREADER_OUTPUT_DIR=" + str(outdir), str(I / "ArrayReader.iss")]
    p = subprocess.run(cmd, cwd=str(I), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=240)
    log_text = "COMMAND: " + " ".join(cmd) + "\nEXIT: " + str(p.returncode) + "\n--- STDOUT ---\n" + p.stdout + "\n--- STDERR ---\n" + p.stderr
    (work / "iscc_compile.log").write_text(log_text, encoding="utf-8")
    assert p.returncode == 0, log_text[-1200:]
    assert "Successful compile" in p.stdout and "Compiler engine version: Inno Setup 6.7.3" in p.stdout
    setup = outdir / ("ArrayReader-" + version + "-win-x64-setup.exe")
    assert setup.is_file(), setup
    data = setup.read_bytes()
    assert data[:2] == b"MZ" and len(data) > 100000
    rel = str(setup.relative_to(OUT)).replace("\\", "/")
    assert rel.startswith("iscc_syntax_check/output/") and "09_发布" not in str(setup)
    assert str(I / "ArrayReader.iss") in log_text and "Successful compile" in p.stdout
    size = len(data); digest = hashlib.sha256(data).hexdigest()
    (work / "NOT_FOR_RELEASE.txt").write_text("Dummy ISCC syntax-check only. The compiled setup and dummy input were deleted after hashing; the log remains as evidence. Never distribute/run these artifacts.\n", encoding="utf-8")
    setup.unlink(); (inp / "ArrayReader.exe").unlink()
    for d in (outdir, inp):
        try:
            d.rmdir()
        except OSError:
            pass
    assert not setup.exists() and not (inp / "ArrayReader.exe").exists()
    return {"skipped": False, "iscc": iscc, "engine": "Inno Setup 6.7.3", "version": version, "command": cmd, "setup": rel, "bytes": size, "sha256": digest, "artifact_removed": True, "dummy_input_removed": True, "not_for_release_note": "iscc_syntax_check/NOT_FOR_RELEASE.txt", "log": str((work / "iscc_compile.log").relative_to(OUT)).replace("\\", "/"), "installer_run": False, "note": "dummy syntax-check artifact and input removed after hashing; log retained; installer not executed"}


def main():
    """ZH: 运行全部反馈01 源码验收用例并写结果 JSON。 EN: Run every feedback-01 source acceptance case and write the result JSON."""
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("static_checker", test_static_checker),
                     ("no_early_app_probe_and_welcome_copy", test_no_early_app_probe_and_welcome_copy),
                     ("native_checkboxes_single_set_and_dpi_layout", test_native_checkboxes_single_set_and_dpi_layout),
                     ("running_instance_rm_protocol_and_safe_silent", test_running_instance_rm_protocol_and_safe_silent),
                     ("readme_languages_and_update_handoff_alignment", test_readme_languages_and_update_handoff_alignment),
                     ("isolated_iscc_syntax_compile", test_isolated_iscc_syntax_compile)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "源码/静态检查 + 隔离 ISCC 语法编译；未运行安装器、未生成候选或发布包；真实安装/升级/原生窗口/旧实例仍待候选机验收。"}
    (OUT / "feedback01_installer_source_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())