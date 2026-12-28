"""ZH: Inno Setup 安装向导源码静态检查（不调用 ISCC、不生成安装包）：行为、页面、品牌资源与消息完整性。
EN: Static checks for the Inno Setup wizard source (does not call ISCC or build an installer): behaviour, pages, brand resources and message integrity.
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
    "ZH: 返回某节中非空、非注释行。 EN: Return non-empty, non-comment lines of a section."
    return [l.strip() for l in sec.get(name, []) if l.strip() and not l.strip().startswith((";", "//"))]


def kv(lines):
    "ZH: 解析 Inno 键值节；只按第一个等号切分。 EN: Parse an Inno key=value section splitting at the first equals sign only."
    out = {}
    for l in lines:
        if "=" in l:
            k, v = l.split("=", 1); out[k.strip()] = v.strip()
    return out


def sha(path):
    "ZH: 文件 SHA-256。 EN: File SHA-256."
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def placeholders(value):
    "ZH: 提取 Inno 消息参数 %1..%9（忽略换行 %n）。 EN: Extract Inno message arguments %1..%9 (ignoring %n line breaks)."
    return set(re.findall(r"%(\d+)", value))


def isl_keys(text):
    "ZH: 提取 ISL 消息/custom message 键名。 EN: Extract message/custom-message keys from an ISL file."
    return set(re.findall(r"^([A-Za-z][A-Za-z0-9_]*)\s*=", text, re.M))


code = "\n".join(sec.get("Code", []))
code_nc = "\n".join(l for l in code.splitlines() if not l.strip().startswith("//"))
post = code_nc.split("if CurStep <> ssPostInstall then exit;")[-1]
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
            img_ok = False; img_errors.append("sha/missing " + str(a.get("file")))
            continue
        with Image.open(p) as im:
            im.verify()
        with Image.open(p) as im:
            if im.format != "PNG" or list(im.size) != [a.get("width"), a.get("height")]:
                img_ok = False; img_errors.append("format/size " + str(a.get("file")))
    except Exception as exc:
        img_ok = False; img_errors.append(str(a.get("file")) + ": " + type(exc).__name__)
brand_dir_files = sorted(p.name for p in (I / "brand").glob("*.png"))
manifest_files = sorted(a.get("file", "") for a in assets)
files_text = "\n".join(body_lines("Files"))
icons_text = "\n".join(body_lines("Icons"))
generator_text = (I / "tools" / "make_wizard_art.py").read_text(encoding="utf-8")
min_version_docs = "6.5.2" in readme and "6.7.3" in readme and "6.5.2" in iss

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
  "freeze_at_ssinstall_before_copy": bool(re.search(r"if CurStep = ssInstall then\s*begin\s*FreezeUpgradeState\(\);\s*exit;", code_nc)),
  "uses_frozen_upgrade_not_recheck_in_post": ("FrozenUpgrade" in post) and ("IsUpgrade" not in post) and ("UpgradeStateFrozen" in code_nc),
  "fresh_install_language_file": "TryWriteLanguageFile(DataDir, 'install_language.txt', Code, CustomMessage('LanguageWriteFailed'))" in post and "not FrozenUpgrade" in post,
  "upgrade_task_override": "FrozenUpgrade and WizardIsTaskSelected('changelanguage')" in post and "language_override.txt" in post and "LanguageWriteFailedUpgrade" in post,
  "write_failure_warns_not_throws": "if not Result then" in code and "FmtMessage(FailMessage" in code and "MsgBox(" in code,
  "write_failure_messages_distinct": "CustomMessage('LanguageWriteFailed')" in post and "CustomMessage('LanguageWriteFailedUpgrade')" in post and
      bool(zh_custom.get("LanguageWriteFailed")) and bool(en_custom.get("LanguageWriteFailed")) and
      bool(zh_custom.get("LanguageWriteFailedUpgrade")) and bool(en_custom.get("LanguageWriteFailedUpgrade")) and
      "原有软件语言" in zh_custom.get("LanguageWriteFailedUpgrade", "") and "current app language" in en_custom.get("LanguageWriteFailedUpgrade", ""),
  "override_task_unchecked_and_only_upgrade": bool(re.search(r'Name: "changelanguage".*Flags: unchecked; Check: IsUpgrade', iss)),
  "desktop_task_unchecked_not_inherited": has("UsePreviousTasks=no") and bool(re.search(r'Name: "desktopicon".*Flags: unchecked', iss)) and "not inherited from a previous installation" in readme,
  "install_form_marker_installed_only": (I / "install_form.json").is_file() and json.loads((I / "install_form.json").read_text(encoding="utf-8")).get("install_form") == "installer" and 'Source: "install_form.json"; DestDir: "{app}"' in iss,
  "launch_no_lang_argument": "ArrayReader.exe --lang" not in iss and "--lang" not in icons_text,
  "uninstall_standard_messages": "AppId=" in iss and "UninstallDisplayIcon=" in iss,
  "full_source_tree_install": "{#ARRAYREADER_INPUT_DIR}\\*" in iss and "recursesubdirs" in iss,
  "no_admin_other_user": "{userdocuments}" not in iss and "PrivilegesRequired=admin" not in iss,
  "build_wrapper_requires_three_params": all(x in (I / "build_installer.ps1").read_text(encoding="utf-8-sig") for x in ("$Version", "$InputDir", "$OutputDir", "validate_build_input.py")),
  "brand_icon_sources": ("SetupIconFile=..\\assets\\brand\\ArrayReader.ico" in iss) and (I.parent / "assets" / "brand" / "ArrayReader.ico").is_file() and 'IconFilename: "{app}\\ArrayReader.exe"' in iss and 'icon=str(SRC / "assets" / "brand" / "ArrayReader.ico")' in (SRC / "ArrayReader.spec").read_text(encoding="utf-8-sig"),
  "launch_remains_optional_and_silent": "postinstall skipifsilent" in iss and "LaunchApplication" in iss and "nowait" in iss,
  "wizard_images_declared_and_relative": [norm(x) for x in wizard_side_refs] == expected_side and [norm(x) for x in wizard_small_refs] == expected_small and len(side) == 7 and len(small) == 7 and all(norm(x).startswith("brand/") and ":" not in x and not x.startswith(("/", "\\")) for x in wizard_side_refs + wizard_small_refs),
  "wizard_image_dpi_sizes": [a.get("dpi_percent") for a in side] == [100, 125, 150, 175, 200, 225, 250] and [a.get("dpi_percent") for a in small] == [100, 125, 150, 175, 200, 225, 250] and (side[0].get("width"), side[0].get("height")) == (202, 386) and small[0].get("width") == 58,
  "wizard_images_readable_and_manifest_matches": bool(assets) and img_ok and brand_dir_files == manifest_files and not img_errors,
  "wizard_generator_and_source": manifest.get("generator") == "installer/tools/make_wizard_art.py" and (I / "tools" / "make_wizard_art.py").is_file() and manifest.get("source_assets", [{}])[0].get("sha256") == sha(SRC / "assets" / "brand" / "smillogo.png") and "smillogo.png" in generator_text and ".text(" not in generator_text,
  "brand_assets_not_in_payload": not any(("brand\\" in l or "wizard_" in l or "brand/" in l) for l in files_text.splitlines() + icons_text.splitlines()) and files_text.count("Source:") == 2,
  "wizard_style_light_modern": any(l.strip() == "WizardStyle=modern" for l in sec.get("Setup", [])) and not any(re.search(r"WizardStyle=.*\b(dynamic|dark|polar|slate|stellar|zircon)\b", l) for l in sec.get("Setup", []) if l.strip() and not l.strip().startswith(";")),
  "minimum_toolchain_documented": min_version_docs,
  "upgrade_skips_welcome": "function ShouldSkipPage" in code_nc and "PageID = wpWelcome" in code_nc and "IsUpgrade" in code_nc and setup.get("DisableWelcomePage") == "no" and setup.get("DisableDirPage") == "no",
  "explicit_welcome_and_dir_pages": setup.get("DisableWelcomePage") == "no" and setup.get("DisableDirPage") == "no" and "DisableWelcomePage=auto" not in iss and "DisableDirPage=auto" not in iss,
  "options_note_reuses_native_top_label": "TNewStaticText.Create" not in code_nc and "OptionsNote := WizardForm.SelectTasksLabel;" in code_nc and "NativeTasksLabel := OptionsNote.Caption;" in code_nc and "TasksListBaseTop := WizardForm.TasksList.Top;" in code_nc and "NoteBaseHeight := OptionsNote.Height;" in code_nc,
  "options_note_reflow_from_baseline_guarded": "NewTop := TasksListBaseTop + (OptionsNote.Height - NoteBaseHeight);" in code_nc and "NewHeight := TasksListBaseHeight - (OptionsNote.Height - NoteBaseHeight);" in code_nc and "if (NewHeight < ScaleY(48))" in code_nc and "WizardForm.SelectTasksPage.ClientHeight" in code_nc and "RestoreTasksLayoutFromBaseline;" in code_nc and "WizardForm.TasksList.Top := NewTop;" in code_nc and "WizardForm.TasksList.Height := NewHeight;" in code_nc,
  "fresh_options_note_uses_language_app_note": "CustomMessage('LanguageAppNote')" in code_nc and "OptionsDesktopNote" in code_nc and bool(zh_custom.get("LanguageAppNote")) and bool(en_custom.get("LanguageAppNote")),
  "upgrade_options_note_keeps_settings_and_language": bool(zh_custom.get("OptionsUpgradeNote")) and bool(en_custom.get("OptionsUpgradeNote")) and "更新或修复" in zh_custom["OptionsUpgradeNote"] and "更新或修复" in zh_custom["SummaryModeUpgrade"] and "保留原有软件语言" in zh_custom["OptionsUpgradeNote"] and "keep the current app language" in en_custom["OptionsUpgradeNote"],
  "tasks_note_measured_native": "TNewStaticText" in code_nc and "OptionsNote" in code_nc and "WizardForm.AdjustLabelHeight(OptionsNote)" in code_nc and "WizardForm.TasksList" in code_nc,
  "stale_language_task_cleared": "WizardSelectTasks('!changelanguage')" in code_nc and "procedure CurPageChanged" in code_nc and "if not IsUpgrade then" in code_nc,
  "ready_memo_only_known_facts": "function UpdateReadyMemo" in code_nc and "WizardDirValue" in code_nc and "SummaryTargetLine" in code_nc and "SummaryLangUpgradeKeep" in code_nc and "SummaryModeUpgrade" in code_nc and "FinishedUpgradeBody" in code_nc,
  "finished_copy_uses_frozen_mode": "procedure UpdateFinishedText" in code_nc and "if FrozenUpgrade then" in code_nc and "FinishedFreshBody" in code_nc and "FinishedUpgradeBody" in code_nc,
  "finished_override_normal_only": "procedure UpdateFinishedText" in code_nc and "if WizardForm.YesRadio.Visible or WizardForm.NoRadio.Visible then" in code_nc and "WizardForm.FinishedLabel.Caption := BodyText + #13#10;" in code_nc and "WizardForm.AdjustLabelHeight(WizardForm.FinishedLabel);" in code_nc and "WizardForm.YesRadio.Visible := False" not in code_nc and "WizardForm.NoRadio.Visible := False" not in code_nc and "FinishedRestartLabel=" not in str(std),
  "finished_layout_preserves_launch_checkbox": "WizardForm.IncTopDecHeight(WizardForm.RunList, TargetTop - OldRunTop);" in code_nc and "if WizardForm.RunList.Height < ScaleY(40) then" in code_nc and "WizardForm.FinishedLabel.Caption := OldCaption;" in code_nc and "OldRunTop - WizardForm.RunList.Top" in code_nc,
  "finished_desktop_shortcut_claimed_only_when_selected": "else if WizardIsTaskSelected('desktopicon') then" in code_nc and "FinishedFreshBodyStart" in code_nc and "桌面快捷方式" not in zh_custom.get("FinishedFreshBodyStart", "") and "desktop shortcut" not in en_custom.get("FinishedFreshBodyStart", "").lower() and "桌面快捷方式" not in zh_std.get("FinishedLabel", "") and "desktop shortcut" not in en_std.get("FinishedLabel", "").lower() and "桌面快捷方式" not in zh_custom.get("FinishedUpgradeBody", "") and "desktop shortcut" not in en_custom.get("FinishedUpgradeBody", "").lower(),
  "no_new_blocking_prompts": "NextButtonClick" not in code_nc and "PrepareToInstall" not in code_nc and "TaskDialog" not in code and code_nc.count("MsgBox(") == 1,
  "custom_messages_used_and_bilingual": set(zh_custom) == set(en_custom) and bool(set(zh_custom) | set(en_custom)) and all((k in zh_custom_refs or k in custom_calls) for k in set(zh_custom) | set(en_custom)) and set(custom_calls) <= set(zh_custom) and (set(zh_custom_refs) <= (set(zh_custom) | zh_keys)),
  "custom_message_placeholders_match": all(placeholders(zh_custom[k]) == placeholders(en_custom.get(k, "")) for k in zh_custom),
  "standard_overrides_paired_and_valid": set(zh_std) == set(en_std) and all(k in zh_keys for k in zh_std) and all(placeholders(zh_std[k]) == placeholders(en_std.get(k, "")) for k in zh_std) and len(zh_std) >= 16,
  "welcome_copy_and_language_scope": "安装 ArrayReader" in zh_std.get("WelcomeLabel1", "") and en_std.get("WelcomeLabel1") == "Install ArrayReader" and "仅为当前用户安装" in zh_std.get("WelcomeLabel2", "") and "Install for the current user only" in en_std.get("WelcomeLabel2", "") and "命令面板" in zh_std.get("WelcomeLabel2", "") and "Command Palette" in en_std.get("WelcomeLabel2", "") and "首次启动将使用本次选择" in zh_custom.get("LanguageAppNote", "") and "Command Palette" in en_custom.get("LanguageAppNote", ""),
  "launch_and_change_language_labels": zh_custom.get("LaunchApplication") == "启动 ArrayReader" and en_custom.get("LaunchApplication") == "Launch ArrayReader" and "简体中文" in zh_custom.get("ChangeLanguageTask", "") and "English" in en_custom.get("ChangeLanguageTask", "") and "保留原有软件语言" in zh_custom.get("OptionsUpgradeNote", "") and "keep the current app language" in en_custom.get("OptionsUpgradeNote", ""),
}
out = {"ok": all(cases.values()), "cases": cases, "notes": {"image_errors": img_errors, "standard_overrides_zh": sorted(zh_std), "custom_message_count": len(zh_custom)}, "note": "静态检查，不等于安装实测；未运行 ISCC。"}
print(json.dumps(out, ensure_ascii=False, indent=1))
raise SystemExit(0 if out["ok"] else 1)
