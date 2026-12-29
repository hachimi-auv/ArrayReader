"""ZH: Inno Setup 安装向导源码静态检查（不调用 ISCC、不生成安装包）：1.3.0实测反馈01 的早期探测、复选框、旧实例协议、品牌资源与消息完整性。
EN: Static checks for the Inno Setup wizard source (no ISCC call, no installer build): feedback-01 early-probe, checkbox, running-instance protocol, brand resource and message integrity.
"""
from __future__ import annotations
import hashlib, json, re
from pathlib import Path

from PIL import Image

SRC = Path(__file__).resolve().parents[1]
I = SRC / "installer"
iss_bytes = (I / "ArrayReader.iss").read_bytes()
iss = iss_bytes.decode("utf-8")
langs = json.loads((I / "languages.json").read_text(encoding="utf-8"))
readme = (I / "README.md").read_text(encoding="utf-8")
zh_isl = (I / "ChineseSimplified.isl").read_text(encoding="utf-8-sig")
sec = {}; cur = None
for ln in iss.splitlines():
    if ln.strip().startswith("[") and ln.strip().endswith("]"):
        cur = ln.strip()[1:-1]; sec.setdefault(cur, [])
    elif cur is not None:
        sec[cur].append(ln)


def body_lines(name):
    """ZH: 返回某节中非空、非注释行。 EN: Return non-empty, non-comment lines of a section."""
    return [l.strip() for l in sec.get(name, []) if l.strip() and not l.strip().startswith((";", "//"))]


def kv(lines):
    """ZH: 解析 Inno 键值节；只按第一个等号切分。 EN: Parse an Inno key=value section splitting at the first equals sign only."""
    out = {}
    for l in lines:
        if "=" in l:
            k, v = l.split("=", 1); out[k.strip()] = v.strip()
    return out


def sha(path):
    """ZH: 文件 SHA-256。 EN: File SHA-256."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def placeholders(value):
    """ZH: 提取 Inno 消息参数 %1..%9（忽略换行 %n）。 EN: Extract Inno message arguments %1..%9 (ignoring %n line breaks)."""
    return set(re.findall(r"%(\d+)", value))


def isl_keys(text):
    """ZH: 提取 ISL 消息/custom message 键名。 EN: Extract message/custom-message keys from an ISL file."""
    return set(re.findall(r"^([A-Za-z][A-Za-z0-9_]*)\s*=", text, re.M))


code = "\n".join(sec.get("Code", []))
code_nc = "\n".join(l for l in code.splitlines() if not l.strip().startswith("//"))
tasks_lines = body_lines("Tasks")
tasks_text = "\n".join(tasks_lines)
run_text = "\n".join(body_lines("Run"))
icons_text = "\n".join(body_lines("Icons"))
files_text = "\n".join(body_lines("Files"))


def fn(name):
    """ZH: 提取 [Code] 中一个顶层函数/过程源码。 EN: Extract one top-level function/procedure source from [Code]."""
    m = re.search(r"(?ms)^\s*(?:function|procedure)\s+" + re.escape(name) + r"\b.*?(?=^\s*(?:function|procedure)\s+|\Z)", code_nc)
    return m.group(0) if m else ""


post = code_nc.split("if CurStep <> ssPostInstall then Exit;")[-1]
has = lambda s: s in iss
std = kv(body_lines("Messages"))
custom = kv(body_lines("CustomMessages"))
zh_custom = {k.split(".", 1)[1]: v for k, v in custom.items() if k.startswith("chinesesimplified.")}
en_custom = {k.split(".", 1)[1]: v for k, v in custom.items() if k.startswith("english.")}
zh_std = {k.split(".", 1)[1]: v for k, v in std.items() if k.startswith("chinesesimplified.")}
en_std = {k.split(".", 1)[1]: v for k, v in std.items() if k.startswith("english.")}
zh_keys = isl_keys(zh_isl)
zh_custom_refs = set(re.findall(r"\{cm:([A-Za-z0-9_]+)", iss))
custom_calls = set(re.findall(r"CustomMessage\('([^']+)'\)", code_nc))

# ZH: 品牌资源清单与 .iss 引用。 EN: Brand asset manifest and .iss references.
manifest = json.loads((I / "brand" / "resources.json").read_text(encoding="utf-8"))
assets = manifest.get("assets", [])
side = [a for a in assets if a.get("role") == "wizard_side"]
small = [a for a in assets if a.get("role") == "wizard_small"]
setup_lines = []
in_setup = False
for ln in iss.splitlines():
    if ln.strip().startswith("[") and ln.strip().endswith("]"):
        in_setup = ln.strip() == "[Setup]"
    elif in_setup and ln.strip() and not ln.strip().startswith(";"):
        setup_lines.append(ln.strip())
setup = kv(setup_lines)
wizard_side_refs = [x.strip() for x in setup.get("WizardImageFile", "").split(",") if x.strip()]
wizard_small_refs = [x.strip() for x in setup.get("WizardSmallImageFile", "").split(",") if x.strip()]
expected_side = ["brand/" + a["file"] for a in side]
expected_small = ["brand/" + a["file"] for a in small]
norm = lambda x: x.replace("\\", "/")
img_ok = True; img_errors = []
for a in assets:
    p = I / "brand" / a.get("file", "")
    try:
        if not p.is_file() or sha(p) != a.get("sha256"):
            img_ok = False; img_errors.append("sha/missing " + str(a.get("file"))); continue
        with Image.open(p) as im: im.verify()
        with Image.open(p) as im:
            if im.format != "PNG" or list(im.size) != [a.get("width"), a.get("height")]:
                img_ok = False; img_errors.append("format/size " + str(a.get("file")))
    except Exception as exc:
        img_ok = False; img_errors.append(str(a.get("file")) + ": " + type(exc).__name__)
brand_dir_files = sorted(p.name for p in (I / "brand").glob("*.png"))
manifest_files = sorted(a.get("file", "") for a in assets)
generator_text = (I / "tools" / "make_wizard_art.py").read_text(encoding="utf-8")
min_version_docs = "6.5.2" in readme and "6.7.3" in readme and "6.5.2" in iss

# ZH: 反馈01 的关键源码片段。 EN: Key feedback-01 source fragments.
probe_fn = fn("DirectoryHasInstallation")
wizarddir_fn = fn("CurrentWizardDir")
freeze_fn = fn("FreezeUpgradeState")
init_wizard_fn = fn("InitializeWizard")
refresh_fn = fn("RefreshTasksPage")
readymemo_fn = fn("UpdateReadyMemo")
finished_fn = fn("UpdateFinishedText")
prepare_fn = fn("PrepareToInstall")
protocol_fn = fn("TryCloseViaProtocol")
query_fn = fn("QueryTargetProcesses")
cleanup_fn = fn("CleanupCloseFiles")
request_json_fn = fn("BuildCloseRequestJson")
ack_fn = fn("ValidateAckText")
version_fn = fn("TargetLegacyVersionState")
perpid_fn = fn("PerPidAckPath")
read_text_fn = fn("ReadTextFile")
checks_handler_desktop = fn("DesktopCheckClick")
checks_handler_language = fn("LanguageCheckClick")
layout_fn = fn("ComputeTasksLayout")
page_changed_fn = fn("CurPageChanged")
step_fn = fn("CurStepChanged")
log_lines = [ln.strip() for ln in code_nc.splitlines() if "Log(" in ln]
log_joined = "\n".join(log_lines)

cases = {
  "language_dialog_before_welcome": has("ShowLanguageDialog=yes") and has("LanguageDetectionMethod=uilanguage"),
  "two_languages_declared": all(x in iss for x in ('Name: "chinesesimplified"', 'Name: "english"', "ChineseSimplified.isl", "compiler:Default.isl")),
  "language_files_match_script_and_readme": (
      langs.get("schema") == 1 and {x["code"] for x in langs["languages"]} == {"zh-CN", "en-US"} and
      next(x for x in langs["languages"] if x["code"] == "zh-CN")["messages_file"] == "ChineseSimplified.isl" and
      next(x for x in langs["languages"] if x["code"] == "en-US")["messages_file"] == "compiler:Default.isl" and
      "is-6_7_3" in zh_isl and "6.5.0+" in zh_isl and "is-6_7_3" in readme and "ChineseSimplified.isl" in readme and
      "Languages" in readme and "compiler:Default.isl" in readme),
  "per_user_no_admin": has("PrivilegesRequired=lowest") and "{localappdata}\\Programs\\ArrayReader" in iss,
  "no_hardcoded_version_or_legacy_dir": "1.0.0" not in iss and "09_发布" not in iss and "{#ARRAYREADER_VERSION}" in iss and "{#ARRAYREADER_INPUT_DIR}" in iss and "{#ARRAYREADER_OUTPUT_DIR}" in iss,
  "missing_build_defines_are_errors": all("#error ARRAYREADER_%s" % n in iss for n in ("VERSION", "INPUT_DIR", "OUTPUT_DIR")),
  "install_form_marker_installed_only": (I / "install_form.json").is_file() and json.loads((I / "install_form.json").read_text(encoding="utf-8")).get("install_form") == "installer" and 'Source: "install_form.json"; DestDir: "{app}"' in iss,
  "launch_no_lang_argument": "ArrayReader.exe --lang" not in iss and "--lang" not in icons_text,
  "uninstall_standard_messages": "AppId=" in iss and "UninstallDisplayIcon=" in iss,
  "full_source_tree_install": "{#ARRAYREADER_INPUT_DIR}\\*" in iss and "recursesubdirs" in iss,
  "no_admin_other_user": "{userdocuments}" not in iss and "PrivilegesRequired=admin" not in iss,
  "build_wrapper_requires_three_params": all(x in (I / "build_installer.ps1").read_text(encoding="utf-8-sig") for x in ("$Version", "$InputDir", "$OutputDir", "validate_build_input.py")),
  "brand_icon_sources": ("SetupIconFile=..\\assets\\brand\\ArrayReader.ico" in iss) and (I.parent / "assets" / "brand" / "ArrayReader.ico").is_file() and 'IconFilename: "{app}\\ArrayReader.exe"' in iss and 'icon=str(SRC / "assets" / "brand" / "ArrayReader.ico")' in (SRC / "ArrayReader.spec").read_text(encoding="utf-8-sig"),
  "launch_remains_optional_and_silent": "postinstall skipifsilent" in iss and "LaunchApplication" in iss and "nowait" in iss and "RestartApplications=no" in iss,
  "wizard_images_declared_and_relative": [norm(x) for x in wizard_side_refs] == expected_side and [norm(x) for x in wizard_small_refs] == expected_small and len(side) == 7 and len(small) == 7 and all(norm(x).startswith("brand/") and ":" not in x and not x.startswith(("/", "\\")) for x in wizard_side_refs + wizard_small_refs),
  "wizard_image_dpi_sizes": [a.get("dpi_percent") for a in side] == [100, 125, 150, 175, 200, 225, 250] and [a.get("dpi_percent") for a in small] == [100, 125, 150, 175, 200, 225, 250] and (side[0].get("width"), side[0].get("height")) == (202, 386) and small[0].get("width") == 58,
  "wizard_images_readable_and_manifest_matches": bool(assets) and img_ok and brand_dir_files == manifest_files and not img_errors,
  "wizard_generator_and_source": manifest.get("generator") == "installer/tools/make_wizard_art.py" and (I / "tools" / "make_wizard_art.py").is_file() and manifest.get("source_assets", [{}])[0].get("sha256") == sha(SRC / "assets" / "brand" / "smillogo.png") and "smillogo.png" in generator_text and ".text(" not in generator_text,
  "brand_assets_not_in_payload": not any(("brand\\" in l or "wizard_" in l or "brand/" in l) for l in files_text.splitlines() + icons_text.splitlines()) and files_text.count("Source:") == 2,
  "wizard_style_light_modern": any(l.strip() == "WizardStyle=modern" for l in sec.get("Setup", [])) and not any(re.search(r"WizardStyle=.*\b(dynamic|dark|polar|slate|stellar|zircon)\b", l) for l in sec.get("Setup", []) if l.strip() and not l.strip().startswith(";")),
  "minimum_toolchain_documented": min_version_docs,
  "welcome_always_and_no_skip_page": "ShouldSkipPage" not in code_nc and "function IsUpgrade" not in code_nc and setup.get("DisableWelcomePage") == "no" and setup.get("DisableDirPage") == "no" and "WillSkipPage" not in code_nc,
  "welcome_copy_valid_for_fresh_and_upgrade": (
      "更新或修复" in zh_std.get("WelcomeLabel2", "") and "保留现有设置" in zh_std.get("WelcomeLabel2", "") and
      "updated or repaired" in en_std.get("WelcomeLabel2", "") and "existing settings kept" in en_std.get("WelcomeLabel2", "") and
      "首次启动" not in zh_std.get("WelcomeLabel2", "") and "first start" not in en_std.get("WelcomeLabel2", "") and
      "更新或修复默认保留原有软件语言" in zh_std.get("SelectDirLabel3", "") and "updates and repairs keep the current app language" in en_std.get("SelectDirLabel3", "")),
  "tasks_no_early_check": "Check:" not in tasks_text and bool(re.search(r'Name: "desktopicon".*Flags: unchecked', tasks_text)) and bool(re.search(r'Name: "changelanguage".*Flags: unchecked', tasks_text)) and "IsUpgrade" not in code_nc,
  "task_names_unique_and_preserved": tasks_text.count('Name: "desktopicon"') == 1 and tasks_text.count('Name: "changelanguage"') == 1 and "UsePreviousTasks=no" in iss and "not inherited from a previous installation" in readme,
  "pure_directory_probe": (
      bool(probe_fn) and "if Dest = '' then Exit;" in probe_fn and "if not IsAbsoluteDestination(Dest) then Exit;" in probe_fn and
      "AddBackslash(Dest) + 'ArrayReader.exe'" in probe_fn and "FileExists(" in probe_fn and
      not any(x in probe_fn for x in ("ExpandConstant", "WizardForm", "WizardDirValue", "GetCurrentDir", "SaveStringToFile", "SetCurrentDir")) and
      "function IsAbsoluteDestination" in code_nc and "Result := False;" in fn("IsAbsoluteDestination")),
  "wizard_dir_value_guarded": (
      code_nc.count("WizardDirValue") == 1 and "if not WizardInitialized then Exit;" in wizarddir_fn and "WizardDirValue" in wizarddir_fn and
      "WizardInitialized := True;" in init_wizard_fn and "WizardDirValue" not in init_wizard_fn and "DirectoryHasInstallation" not in init_wizard_fn and
      "CurrentWizardDir" not in init_wizard_fn and "CurrentWizardDir" in page_changed_fn and "CurrentWizardDir" in readymemo_fn and
      "DirectoryHasInstallation(CurrentWizardDir)" not in code_nc),
  "no_early_app_expansion": (
      code_nc.count("ExpandConstant('{app}')") == 2 and "ExpandConstant('{app}')" in prepare_fn and "ExpandConstant('{app}')" in freeze_fn and
      "ExpandConstant('{app}')" not in init_wizard_fn and "ExpandConstant('{app}')" not in page_changed_fn and
      "ExpandConstant('{app}')" not in readymemo_fn and "ExpandConstant('{app}')" not in finished_fn and
      "{app}" not in tasks_text and "InitializeSetup" not in code_nc and "GetCurrentDir" not in code_nc and "SetCurrentDir" not in code_nc),
  "freeze_at_ssinstall_before_copy": bool(re.search(r"if CurStep = ssInstall then\s*begin\s*Log\('AR: ss_install dir_ready=1'\);\s*FreezeUpgradeState\(\);\s*Exit;\s*end;", step_fn)) and "FrozenUpgrade := DirectoryHasInstallation(FinalDir);" in freeze_fn and "FinalDir := NormalizeDestination(ExpandConstant('{app}'));" in freeze_fn and "UpgradeStateFrozen := True;" in freeze_fn,
  "uses_frozen_upgrade_not_recheck_in_post": ("FrozenUpgrade" in post) and ("DirectoryHasInstallation" not in post) and ("ExpandConstant('{app}')" not in post) and ("WizardDirValue" not in post) and ("UpgradeStateFrozen" in post) and ("RaiseException('ArrayReader installer: upgrade state was not frozen before copying files')" in post),
  "post_guard_no_swallow": "RaiseException" in post and not re.search(r"\btry\b", code_nc, re.I) and not re.search(r"\bexcept\b", code_nc, re.I) and "if not UpgradeStateFrozen then" in step_fn,
  "fresh_install_language_file": "TryWriteLanguageFile(DataDir, 'install_language.txt', Code, CustomMessage('LanguageWriteFailed'))" in post and "not FrozenUpgrade" in post,
  "upgrade_task_override": "FrozenUpgrade and WizardIsTaskSelected('changelanguage')" in post and "language_override.txt" in post and "LanguageWriteFailedUpgrade" in post,
  "write_failure_warns_not_throws": "if not Result then" in code and "FmtMessage(FailMessage" in code and "MsgBox(" in code and "language_write failed=" in code,
  "write_failure_messages_distinct": "CustomMessage('LanguageWriteFailed')" in post and "CustomMessage('LanguageWriteFailedUpgrade')" in post and bool(zh_custom.get("LanguageWriteFailed")) and bool(en_custom.get("LanguageWriteFailed")) and bool(zh_custom.get("LanguageWriteFailedUpgrade")) and bool(en_custom.get("LanguageWriteFailedUpgrade")) and "原有软件语言" in zh_custom.get("LanguageWriteFailedUpgrade", "") and "current app language" in en_custom.get("LanguageWriteFailedUpgrade", ""),
  "options_note_reuses_native_top_label": "OptionsNote := WizardForm.SelectTasksLabel;" in init_wizard_fn and "OptionsNote := TNewStaticText.Create" not in code_nc and "WizardForm.AdjustLabelHeight(OptionsNote)" in layout_fn and "OptionsNote.Caption := NoteCaption;" in layout_fn,
  "native_checkboxes_replace_list": (
      code_nc.count("TNewCheckBox.Create(WizardForm.SelectTasksPage)") == 2 and "TNewCheckListBox.Create" not in code_nc and
      "WizardForm.TasksList.Visible := False;" in init_wizard_fn and "WizardForm.TasksList.TabStop := False;" in init_wizard_fn and
      "DesktopCheck.OnClick := @DesktopCheckClick;" in init_wizard_fn and "LanguageCheck.OnClick := @LanguageCheckClick;" in init_wizard_fn and
      "WizardSelectTasks('desktopicon')" in checks_handler_desktop and "WizardSelectTasks('!desktopicon')" in checks_handler_desktop and
      "WizardSelectTasks('changelanguage')" in checks_handler_language and "WizardSelectTasks('!changelanguage')" in checks_handler_language and
      "DesktopCheck.Checked := WizardIsTaskSelected('desktopicon');" in refresh_fn and "LanguageCheck.Checked := WizardIsTaskSelected('changelanguage')" in refresh_fn and
      "LanguageCheck.Visible := CurrentUpgrade;" in refresh_fn and "LanguageCheck.Enabled := CurrentUpgrade;" in refresh_fn and "LanguageCheck.TabStop := CurrentUpgrade;" in refresh_fn and
      "WizardForm.ActiveControl := DesktopCheck;" in refresh_fn),
  "checkbox_dpi_safe_layout": (
      "OptionsSafeLeft := ScaleX(4);" in init_wizard_fn and "OptionsCheckWidth := OptionsPageWidth - (OptionsSafeLeft * 2);" in init_wizard_fn and
      "CheckHeight := ScaleY(17);" in layout_fn and "DesktopCheck.Height := ScaleY(17);" in init_wizard_fn and
      "OptionsGroupLabel := TNewStaticText.Create(WizardForm.SelectTasksPage);" in init_wizard_fn and
      "DesktopCheck.Height := CheckHeight;" in layout_fn and "LanguageCheck.Height := CheckHeight;" in layout_fn and
      "DesktopCheck.Width := OptionsCheckWidth;" in init_wizard_fn and "LanguageCheck.Width := OptionsCheckWidth;" in init_wizard_fn and
      "OptionsGroupLabel.AutoSize := True;" in init_wizard_fn and
      "if ComputeTasksLayout(FullNote, False) then Exit;" in fn("UpdateTasksLayout") and "if ComputeTasksLayout(ShortNote, False) then Exit;" in fn("UpdateTasksLayout") and "if ComputeTasksLayout(ShortNote, True) then Exit;" in fn("UpdateTasksLayout") and "tasks_layout overflow=1" in fn("UpdateTasksLayout")),
  "stale_language_task_cleared": (
      "if (LastTasksDestination <> '') and (not SameText(LastTasksDestination, Dest)) then" in refresh_fn and
      "WizardSelectTasks('!changelanguage');" in refresh_fn and "if not CurrentUpgrade then" in refresh_fn and
      "LastTasksDestination := Dest;" in refresh_fn and "CurrentUpgrade := DirectoryHasInstallation(Dest);" in refresh_fn and
      "if not CurrentUpgrade then" in checks_handler_language),
  "task_checkbox_summary_consistency": (
      "DesktopSelected := WizardIsTaskSelected('desktopicon');" in readymemo_fn and "LanguageSelected := UpgradeMode and WizardIsTaskSelected('changelanguage');" in readymemo_fn and
      "UpgradeMode := DirectoryHasInstallation(Dest);" in readymemo_fn and "Dest := CurrentWizardDir;" in readymemo_fn and
      "SummaryModeUpgrade" in readymemo_fn and "SummaryModeFresh" in readymemo_fn and "SummaryShortcutDesktop" in readymemo_fn and "SummaryLangUpgradeKeep" in readymemo_fn and "SummaryLangFresh" in readymemo_fn and
      "WizardIsTaskSelected('desktopicon')" in finished_fn and "FrozenUpgrade" in finished_fn and "Tasks: desktopicon" in icons_text),
  "ready_memo_only_known_facts": "function UpdateReadyMemo" in code_nc and "CurrentWizardDir" in readymemo_fn and "WizardIsTaskSelected" in readymemo_fn and "SummaryTargetLine" in readymemo_fn and "SummaryModeUpgrade" in readymemo_fn and "SummaryLangUpgradeKeep" in readymemo_fn and "FinishedUpgradeBody" in finished_fn and "CurrentUpgrade" not in readymemo_fn,
  "finished_copy_uses_frozen_mode": "procedure UpdateFinishedText" in code_nc and "if FrozenUpgrade then" in finished_fn and "FinishedFreshBody" in finished_fn and "FinishedUpgradeBody" in finished_fn and "DirectoryHasInstallation" not in finished_fn and "WizardDirValue" not in finished_fn,
  "finished_override_normal_only": "procedure UpdateFinishedText" in code_nc and "if WizardForm.YesRadio.Visible or WizardForm.NoRadio.Visible then" in finished_fn and "WizardForm.FinishedLabel.Caption := BodyText + #13#10;" in finished_fn and "WizardForm.AdjustLabelHeight(WizardForm.FinishedLabel);" in finished_fn and "WizardForm.YesRadio.Visible := False" not in code_nc and "WizardForm.NoRadio.Visible := False" not in code_nc and "FinishedRestartLabel=" not in str(std),
  "finished_layout_preserves_launch_checkbox": "WizardForm.IncTopDecHeight(WizardForm.RunList, TargetTop - OldRunTop);" in finished_fn and "if WizardForm.RunList.Height < ScaleY(40) then" in finished_fn and "WizardForm.FinishedLabel.Caption := OldCaption;" in finished_fn and "OldRunTop - WizardForm.RunList.Top" in finished_fn,
  "finished_desktop_shortcut_claimed_only_when_selected": "else if WizardIsTaskSelected('desktopicon') then" in finished_fn and "FinishedFreshBodyStart" in finished_fn and "桌面快捷方式" not in zh_custom.get("FinishedFreshBodyStart", "") and "desktop shortcut" not in en_custom.get("FinishedFreshBodyStart", "").lower() and "桌面快捷方式" not in zh_std.get("FinishedLabel", "") and "desktop shortcut" not in en_std.get("FinishedLabel", "").lower() and "桌面快捷方式" not in zh_custom.get("FinishedUpgradeBody", "") and "desktop shortcut" not in en_custom.get("FinishedUpgradeBody", "").lower(),
  "close_policy_disabled_custom": setup.get("CloseApplications") == "no" and setup.get("RestartApplications") == "no" and "CloseApplications=force" not in iss and "RestartApplications=yes" not in iss and run_text.count("Filename:") == 1 and "skipifsilent" in run_text and "postinstall" in run_text and "nowait" in run_text,
  "restart_manager_target_only": (
      all(x in code_nc for x in ("RmStartSession", "RmRegisterResources", "RmGetList", "RmShutdown", "RmEndSession")) and
      "Files[0] := AddBackslash(TargetDir) + 'ArrayReader.exe';" in query_fn and "RmRegisterResources(SessionHandle, 1, Files, 0, Apps, 0, Services)" in query_fn and
      "RmShutdown(SessionHandle, 0, 0)" in prepare_fn and not any(x in code_nc for x in ("RmForceShutdown", "CreateToolhelp32Snapshot", "TerminateProcess", "taskkill", "GetWindowThreadProcessId", "EnumWindows")) and
      "ReportEvent" not in code_nc and "FindWindow" not in code_nc and "not FileExists(AddBackslash(TargetDir) + 'ArrayReader.exe')" in query_fn),
  "close_protocol_contract": (
      langs.get("close_request_file") == "update_close_request.json" and langs.get("close_ack_file") == "update_close_ack.json" and
      langs.get("close_ack_pid_file") == "update_close_ack.<pid>.json" and
      langs.get("close_protocol", {}).get("request_kind") == "arrayreader.update.close" and langs.get("close_protocol", {}).get("ack_kind") == "arrayreader.update.close.ack" and
      "CLOSE_REQUEST_NAME = 'update_close_request.json';" in code_nc and "CLOSE_ACK_NAME = 'update_close_ack.json';" in code_nc and
      "CLOSE_ACK_PID_PREFIX = 'update_close_ack.';" in code_nc and "CLOSE_ACK_PID_EXT = '.json';" in code_nc and
      "CLOSE_KIND_REQUEST = 'arrayreader.update.close';" in code_nc and "CLOSE_KIND_ACK = 'arrayreader.update.close.ack';" in code_nc and
      all(x in request_json_fn for x in ('"schema":1', '"kind":', '"target_app_dir":', '"pid":', '"pids":[', '"nonce":', '"requested_utc":')) and
      "SaveStringsToUTF8FileWithoutBOM(RequestPath, Lines, False)" in fn("WriteRequestFile") and "LoadStringsFromFile(FilePath, Lines)" in read_text_fn and
      "RequestedUtc := UtcNowIso();" in prepare_fn and "TryCloseViaProtocol(TargetDir, Nonce, RequestedUtc, Pids, Outcome, Detail, ErrorCode)" in prepare_fn and
      "WriteRequestFile(RequestPath, TargetDir, Nonce, RequestedUtc, Pids)" in protocol_fn and "BuildCloseRequestJson(TargetDir, Nonce, RequestedUtc, Pids)" in fn("WriteRequestFile") and
      "ValidateAckText(AckText, TargetDir, Nonce, RequestedUtc, AckPid, AckStatus, AckReason)" in protocol_fn and
      "Hex4Value" in code_nc and "Chr(D)" in code_nc and "JsonStringField(AckText, 'kind', AckKind)" in ack_fn and "JsonStringField(AckText, 'nonce', AckNonce)" in ack_fn and
      "CLOSE_POLL_MS = 250;" in code_nc and "CLOSE_ACK_GRACE_TICKS = 32;" in code_nc and "CLOSE_MAX_WAIT_TICKS = 180;" in code_nc and "CLOSE_LEGACY_TICKS = 80;" in code_nc and "MAX_CLOSE_ATTEMPTS = 6;" in code_nc and
      langs.get("close_protocol", {}).get("ack_grace_seconds") == 8 and langs.get("close_protocol", {}).get("wait_timeout_seconds") == 45 and langs.get("close_protocol", {}).get("legacy_close_wait_seconds") == 20 and langs.get("close_protocol", {}).get("max_close_attempts") == 6 and
      langs.get("close_protocol", {}).get("statuses") == ["waiting", "exiting", "declined"] and langs.get("close_protocol", {}).get("legacy_max_version") == "1.3.0" and
      "Count := TargetProcessCount(TargetDir, ErrorCode);" in protocol_fn and "Count = 0" in protocol_fn and "WaitTargetClear(TargetDir, CLOSE_LEGACY_TICKS, CLOSE_RM_RECHECK_EVERY, ErrorCode)" in prepare_fn),
  "per_pid_ack_preference": (
      "function PerPidAckPath(const DataDir: String; Pid: Integer): String;" in perpid_fn and "CLOSE_ACK_PID_PREFIX + IntToStr(Pid) + CLOSE_ACK_PID_EXT" in perpid_fn and
      "PerPidPath := PerPidAckPath(DataDir, Pid);" in protocol_fn and "ReadTextFile(PerPidPath, AckText)" in protocol_fn and
      "AckSource := 'per-pid'" in protocol_fn and "AckSource := 'shared'" in protocol_fn and "(AckPid = Pid)" in protocol_fn and
      "if ReadTextFile(PerPidPath, AckText) and" in protocol_fn and "JsonStringField(AckText, 'kind', AckKind)" in ack_fn and
      "function CleanupCloseFiles(var Pids: TProcessIdList): Boolean;" in cleanup_fn and "DeleteFile(PerPidAckPath(DataDir, Pids[I]));" in cleanup_fn and
      "DeleteFile(AddBackslash(DataDir) + CLOSE_REQUEST_NAME);" in cleanup_fn and "DeleteFile(AddBackslash(DataDir) + CLOSE_ACK_NAME);" in cleanup_fn and
      "CleanupCloseFiles(Pids);" in protocol_fn and "CleanupCloseFiles(Pids);" in prepare_fn),
  "waiting_and_bounded_wait": (
      "for Tick := 1 to CLOSE_MAX_WAIT_TICKS do" in protocol_fn and "CLOSE_MAX_WAIT_TICKS = 180;" in code_nc and
      "SeenWaiting := False;" in protocol_fn and "SeenProtocol := True;" in protocol_fn and
      "AckStatus = 'waiting'" in protocol_fn and "AckStatus = 'exiting'" in protocol_fn and
      "if (not SeenProtocol) and (Tick >= CLOSE_ACK_GRACE_TICKS) then" in protocol_fn and
      "if SeenProtocol then" in protocol_fn and "Outcome := CLOSE_OUTCOME_TIMEOUT;" in protocol_fn and
      "Sleep(CLOSE_POLL_MS);" in protocol_fn and "TargetProcessCount(TargetDir, ErrorCode)" in protocol_fn and
      "close_ack status=waiting" in protocol_fn and "close_wait result=timeout" in protocol_fn),
  "legacy_version_gate": (
      "function TargetLegacyVersionState(const TargetDir: String): Integer;" in version_fn and
      "GetVersionComponents(ExePath, Major, Minor, Revision, Build)" in version_fn and "PackVersionComponents(CLOSE_LEGACY_MAJOR, CLOSE_LEGACY_MINOR, CLOSE_LEGACY_REVISION, CLOSE_LEGACY_BUILD)" in version_fn and
      "ComparePackedVersion(Packed, LegacyMax) <= 0" in version_fn and "if Major = 0 then Exit;" in version_fn and
      "CLOSE_LEGACY_MAJOR = 1;" in code_nc and "CLOSE_LEGACY_MINOR = 3;" in code_nc and "CLOSE_LEGACY_REVISION = 0;" in code_nc and "CLOSE_LEGACY_BUILD = 0;" in code_nc and
      "GetFileVersion" not in code_nc and "CLOSE_VERSION_UNKNOWN = 0;" in code_nc and "CLOSE_VERSION_LEGACY = 1;" in code_nc and "CLOSE_VERSION_NEWER = 2;" in code_nc and
      "VersionState := TargetLegacyVersionState(TargetDir);" in protocol_fn and "CLOSE_OUTCOME_CONFIRMED_LEGACY" in protocol_fn and "CLOSE_OUTCOME_UNCONFIRMED" in protocol_fn and
      "legacy_version state=confirmed" in protocol_fn and "legacy_version state=newer" in protocol_fn and "legacy_version state=unknown" in protocol_fn),
  "ack_validation_strict": (
      "function ValidateAckText(" in ack_fn and "JsonIntField(AckText, 'schema', SchemaValue)" in ack_fn and "AckKind <> CLOSE_KIND_ACK" in ack_fn and "AckNonce <> Nonce" in ack_fn and
      "SameText(NormalizeDestination(AckDir), TargetDir)" in ack_fn and "JsonIntField(AckText, 'pid', AckPid)" in ack_fn and
      "IsAllowedDeclineReason(AckReason)" in ack_fn and "AckStatus <> 'waiting'" in ack_fn and "AckStatus <> 'declined'" in ack_fn and
      "IsUtcZTimestamp(AckAcked)" in ack_fn and "AckAcked < RequestedUtc" in ack_fn and
      "function IsAllowedDeclineReason" in code_nc and all(("'" + r + "'") in fn("IsAllowedDeclineReason") for r in ("recording", "device_busy", "save_failed", "user_cancelled", "capture_active", "firmware_busy", "target_changed", "timeout"))),
  "close_silent_and_legacy_policy": (
      "LegacyClosePrompt" in prepare_fn and "MB_OKCANCEL or MB_DEFBUTTON2" in prepare_fn and
      "result=silent_legacy_blocked" in prepare_fn and "Result := CustomMessage('SilentInstanceRunning');" in prepare_fn and
      "UnconfirmedPrompt" in prepare_fn and "UnconfirmedAbort" in prepare_fn and "CloseTimeoutPrompt" in prepare_fn and "CloseDeclined" in prepare_fn and "CloseRequestWriteFailed" in prepare_fn and "CloseFailedTimeout" in prepare_fn and "MB_RETRYCANCEL" in prepare_fn and
      "for Attempt := 1 to MAX_CLOSE_ATTEMPTS do" in prepare_fn and "attempts_exhausted" in prepare_fn and
      "if UserChoice = idRetry then Continue;" in prepare_fn and "RmShutdown(SessionHandle, 0, 0)" in prepare_fn and
      "if Outcome = CLOSE_OUTCOME_UNCONFIRMED then" in prepare_fn and "if Outcome = CLOSE_OUTCOME_TIMEOUT then" in prepare_fn and
      prepare_fn.index("result=silent_legacy_blocked") < prepare_fn.index("RmShutdown(SessionHandle, 0, 0)") and
      prepare_fn.index("result=unconfirmed") < prepare_fn.index("RmShutdown(SessionHandle, 0, 0)") and
      "CloseCheckUnavailable" in prepare_fn and "LegacyRetryPrompt" in prepare_fn),
  "close_messages_bilingual_and_warnings": (
      all(bool(zh_custom.get(k)) and bool(en_custom.get(k)) for k in ("LegacyClosePrompt", "WaitingForCloseStatus", "CloseDeclined", "LegacyRetryPrompt", "CloseTimeoutPrompt", "UnconfirmedPrompt", "UnconfirmedAbort", "CloseFailedTimeout", "InstallCancelledByUser", "SilentInstanceRunning", "CloseCheckUnavailable", "CloseRequestWriteFailed")) and
      "RunningInstancesPrompt" not in custom and
      "旧版" in zh_custom.get("LegacyClosePrompt", "") and "保存" in zh_custom.get("LegacyClosePrompt", "") and "取消" in zh_custom.get("LegacyClosePrompt", "") and "1.3.0" in zh_custom.get("LegacyClosePrompt", "") and
      "older ArrayReader" in en_custom.get("LegacyClosePrompt", "") and "save" in en_custom.get("LegacyClosePrompt", "").lower() and "Cancel" in en_custom.get("LegacyClosePrompt", "") and "1.3.0" in en_custom.get("LegacyClosePrompt", "") and
      "无法确认" in zh_custom.get("UnconfirmedPrompt", "") and "cannot be confirmed" in en_custom.get("UnconfirmedPrompt", "") and
      "未确认" in zh_custom.get("UnconfirmedAbort", "") and "unconfirmed" in en_custom.get("UnconfirmedAbort", "").lower() and
      "45 秒" in zh_custom.get("WaitingForCloseStatus", "") and "45 seconds" in en_custom.get("WaitingForCloseStatus", "") and
      "45 秒" in zh_custom.get("CloseTimeoutPrompt", "") and "45 seconds" in en_custom.get("CloseTimeoutPrompt", "") and
      placeholders(zh_custom.get("LegacyClosePrompt", "")) == placeholders(en_custom.get("LegacyClosePrompt", "")) == {"1"} and
      "strong" not in code_nc.lower()),
  "log_minimal_no_paths": (
      all(x not in log_joined for x in ("+ TargetDir", "+ Dest", "+ FinalDir", "+ DataDir", "+ CurrentWizardDir", "WizardDirValue", "ExpandConstant", "{app}", "RequestPath", "AckPath", "PerPidPath", "GetUserName")) and
      all((not re.search(r"\bTargetDir\b", ln)) or ("IsAbsoluteDestination(TargetDir)" in ln) for ln in log_lines) and
      all((not re.search(r"\bDest\b", ln)) or ("IsAbsoluteDestination(Dest)" in ln) for ln in log_lines) and
      all((not re.search(r"\bFinalDir\b", ln)) or ("IsAbsoluteDestination(FinalDir)" in ln) for ln in log_lines) and
      not any(re.search(r"\+\s*(?:TargetDir|Dest|FinalDir|DataDir|CurrentWizardDir|RequestPath|AckPath|PerPidPath)\b", ln) for ln in log_lines) and
      not any(re.search(r"\b(?:Pids?|AckPid|PerPidPath)\b", ln) for ln in log_lines) and
      all(tok in log_joined for tok in ("AR: initialize_wizard", "AR: page_changed", "dir_ready=", "AR: tasks_page", "AR: ready_memo", "AR: freeze", "upgrade=", "AR: ss_install", "AR: ss_post_install", "frozen_upgrade=", "AR: prepare_install", "AR: close_request", "AR: close_ack", "AR: legacy_close", "AR: language_handoff", "close_ack status=waiting", "close_ack status=declined", "legacy_version state=", "prepare_install legacy_confirmed=1", "prepare_install result=unconfirmed", "prepare_install attempt=")) and
      "page=' + IntToStr(CurPageID)" in page_changed_fn and "dir_ready=' + IntToStr(FlagInt(IsAbsoluteDestination(CurrentWizardDir)))" in page_changed_fn and
      "upgrade=' + IntToStr(FlagInt(FrozenUpgrade))" in freeze_fn),
  "no_new_blocking_prompts": "TaskDialog" not in code_nc and "PrepareToInstall" in code_nc and "MsgBox(" in code_nc,
  "custom_messages_used_and_bilingual": set(zh_custom) == set(en_custom) and bool(set(zh_custom) | set(en_custom)) and all((k in zh_custom_refs or k in custom_calls) for k in set(zh_custom) | set(en_custom)) and set(custom_calls) <= set(zh_custom) and (set(zh_custom_refs) <= (set(zh_custom) | zh_keys)),
  "custom_message_placeholders_match": all(placeholders(zh_custom[k]) == placeholders(en_custom.get(k, "")) for k in zh_custom),
  "standard_overrides_paired_and_valid": set(zh_std) == set(en_std) and all(k in zh_keys for k in zh_std) and all(placeholders(zh_std[k]) == placeholders(en_std.get(k, "")) for k in zh_std) and len(zh_std) >= 16,
  "welcome_copy_and_language_scope": "安装 ArrayReader" in zh_std.get("WelcomeLabel1", "") and en_std.get("WelcomeLabel1") == "Install ArrayReader" and "仅为当前用户安装" in zh_std.get("WelcomeLabel2", "") and "Install for the current user only" in en_std.get("WelcomeLabel2", "") and "命令面板" in zh_custom.get("LanguageAppNote", "") and "Command Palette" in en_custom.get("LanguageAppNote", "") and "首次启动将使用本次选择" in zh_custom.get("LanguageAppNote", ""),
  "options_copy_and_labels": (
      "更新或修复" in zh_custom.get("OptionsUpgradeNote", "") and "保留原有软件语言" in zh_custom.get("OptionsUpgradeNote", "") and "keep the current app language" in en_custom.get("OptionsUpgradeNote", "") and
      "桌面快捷方式默认不勾选" in zh_custom.get("OptionsDesktopNote", "") and "desktop shortcut is off by default" in en_custom.get("OptionsDesktopNote", "") and
      zh_custom.get("OptionsGroupShortcuts") == "附加快捷方式：" and en_custom.get("OptionsGroupShortcuts") == "Additional shortcuts:" and
      "创建桌面快捷方式" in zh_custom.get("DesktopTask", "") and "&D" in zh_custom.get("DesktopTask", "") and "desktop shortcut" in en_custom.get("DesktopTask", "") and "&desktop" in en_custom.get("DesktopTask", "") and
      "同时将软件语言更改为" in zh_custom.get("ChangeLanguageTask", "") and "简体中文" in zh_custom.get("ChangeLanguageTask", "") and en_custom.get("ChangeLanguageTask") == "Also change the app language to English" and
      "首选" not in zh_custom.get("OptionsShortNote", "") and "OptionsShortNote" in custom_calls),
  "launch_and_summary_labels": zh_custom.get("LaunchApplication") == "启动 ArrayReader" and en_custom.get("LaunchApplication") == "Launch ArrayReader" and "全新安装" in zh_custom.get("SummaryModeFresh", "") and "Fresh install" == en_custom.get("SummaryModeFresh") and "更新或修复" in zh_custom.get("SummaryModeUpgrade", "") and "Update or repair" in en_custom.get("SummaryModeUpgrade", "") and "首次启动" in zh_custom.get("SummaryLangFresh", "") and "first start" in en_custom.get("SummaryLangFresh", "").lower(),
  "readme_feedback01_contract": all(tok in readme for tok in ("1.3.0实测反馈01", "复修01", "CloseApplications=no", "RestartApplications=no", "TNewCheckBox", "WizardDirValue", "WizardInitialized", "DirectoryHasInstallation", "ssInstall", "update_close_request.json", "update_close_ack.json", "update_close_ack.<pid>.json", "arrayreader.update.close.ack", "Restart Manager", "RmForceShutdown", "waiting", "exiting", "declined", "per-PID", "UNCONFIRMED", "confirmed legacy", "1.3.0", "GetVersionComponents", "8 秒", "45 秒", "20 秒", "250ms", "update_handoff.py", "未运行安装器", "未测项.md", "is-6_7_3", "ChineseSimplified.isl", "compiler:Default.isl", "make_wizard_art.py", "not inherited from a previous installation")),
  "readme_no_contradictory_skip_claim": "升级时跳过 Welcome" not in readme and "升级/修复继续按" not in readme and "不运行 ISCC" not in readme,
  "source_boundary_no_release_writes": "09_发布" not in iss and "09_发布" not in (I / "build_installer.ps1").read_text(encoding="utf-8") and "ISCC" not in (I / "build_installer.ps1").read_text(encoding="utf-8").split("# ZH")[0],
  "manifest_protocol_matches_script": langs.get("close_protocol", {}).get("schema") == 1 and langs.get("close_protocol", {}).get("statuses") == ["waiting", "exiting", "declined"] and langs.get("close_protocol", {}).get("wait_timeout_seconds") == 45 and langs.get("close_protocol", {}).get("ack_grace_seconds") == 8 and langs.get("close_protocol", {}).get("legacy_max_version") == "1.3.0" and "per-PID" in langs.get("close_protocol", {}).get("ack_preference", "") and "update_handoff.py" in langs.get("close_protocol", {}).get("app_side_contract", "") and "RmShutdown" in langs.get("close_protocol", {}).get("legacy_close_policy", "") and "UNCONFIRMED" in langs.get("close_protocol", {}).get("legacy_confirmation", ""),
}

# ZH: 记录 README 中必须与脚本保持一致的动态值，便于测试核对。 EN: Record dynamic values the README must keep in sync with the script for tests.
print(json.dumps({"ok": all(cases.values()), "cases": cases, "notes": {"image_errors": img_errors, "standard_overrides_zh": sorted(zh_std), "custom_message_count": len(zh_custom), "code_expand_app_count": code_nc.count("ExpandConstant('{app}')"), "wizard_dir_value_calls": code_nc.count("WizardDirValue"), "max_close_attempts": 6, "ack_grace_seconds": 8, "wait_timeout_seconds": 45, "legacy_close_wait_seconds": 20, "legacy_max_version": "1.3.0"}, "note": "静态检查，不等于安装实测；未运行安装器；隔离 ISCC 语法编译由独立测试验证。"}, ensure_ascii=False, indent=1))
raise SystemExit(0 if all(cases.values()) else 1)