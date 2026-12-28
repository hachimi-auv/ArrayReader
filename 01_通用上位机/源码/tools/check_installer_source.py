"""ZH: Inno Setup 安装向导源码静态检查（不调用 ISCC、不生成安装包）。
EN: Static checks for the Inno Setup wizard source (does not call ISCC or build an installer).
"""
from __future__ import annotations
import json, re
from pathlib import Path
SRC = Path(__file__).resolve().parents[1]
I = SRC / "installer"
iss = (I / "ArrayReader.iss").read_text(encoding="utf-8")
langs = json.loads((I / "languages.json").read_text(encoding="utf-8"))
sec = {}; cur = None
for ln in iss.splitlines():
    if ln.strip().startswith("[") and ln.strip().endswith("]"):
        cur = ln.strip()[1:-1]; sec.setdefault(cur, [])
    elif cur is not None:
        sec[cur].append(ln)
code = "\n".join(sec.get("Code", []))
code_nc = "\n".join(l for l in code.splitlines() if not l.strip().startswith("//"))
post = code_nc.split("if CurStep <> ssPostInstall then exit;")[-1]
has = lambda s: s in iss
cases = {
  "language_dialog_before_welcome": has("ShowLanguageDialog=yes") and has("LanguageDetectionMethod=uilanguage"),
  "two_languages_declared": all(x in iss for x in ('Name: "chinesesimplified"', 'Name: "english"', "ChineseSimplified.isl", "compiler:Default.isl")),
  "per_user_no_admin": has("PrivilegesRequired=lowest") and "{localappdata}\\Programs\\ArrayReader" in iss,
  "no_hardcoded_version_or_legacy_dir": "1.0.0" not in iss and "09_发布" not in iss and "{#ARRAYREADER_VERSION}" in iss and "{#ARRAYREADER_INPUT_DIR}" in iss and "{#ARRAYREADER_OUTPUT_DIR}" in iss,
  "missing_build_defines_are_errors": all("#error ARRAYREADER_%s" % n in iss for n in ("VERSION", "INPUT_DIR", "OUTPUT_DIR")),
  "freeze_at_ssinstall_before_copy": bool(re.search(r"if CurStep = ssInstall then\s*begin\s*FreezeUpgradeState\(\);\s*exit;", code_nc)),
  "uses_frozen_upgrade_not_recheck_in_post": ("FrozenUpgrade" in post) and ("IsUpgrade" not in post) and ("UpgradeStateFrozen" in code_nc),
  "fresh_install_language_file": "TryWriteLanguageFile(DataDir, 'install_language.txt', Code)" in post and "not FrozenUpgrade" in post,
  "upgrade_task_override": "FrozenUpgrade and WizardIsTaskSelected('changelanguage')" in post and "language_override.txt" in post,
  "write_failure_warns_not_throws": "if not Result then" in code and "LanguageWriteFailed" in iss and "MsgBox(" in code,
  "override_task_unchecked_and_only_upgrade": bool(re.search(r'Name: "changelanguage".*Flags: unchecked; Check: IsUpgrade', iss)),
  "desktop_task_unchecked_not_inherited": has("UsePreviousTasks=no") and bool(re.search(r'Name: "desktopicon".*Flags: unchecked', iss)),
  "install_form_marker_installed_only": (I / "install_form.json").is_file() and json.loads((I / "install_form.json").read_text(encoding="utf-8")).get("install_form") == "installer" and 'Source: "install_form.json"; DestDir: "{app}"' in iss,
  "launch_no_lang_argument": "ArrayReader.exe --lang" not in iss and "--lang" not in "\n".join(x for x in sec.get("Icons", []) if not x.strip().startswith(";")),
  "languages_json": langs.get("schema")==1 and {x["code"] for x in langs["languages"]}=={"zh-CN","en-US"},
  "uninstall_standard_messages": "AppId=" in iss and "UninstallDisplayIcon=" in iss,
  "full_source_tree_install": "{#ARRAYREADER_INPUT_DIR}\\*" in iss and "recursesubdirs" in iss,
  "no_admin_other_user": "{userdocuments}" not in iss and "PrivilegesRequired=admin" not in iss,
  "build_wrapper_requires_three_params": all(x in (I / "build_installer.ps1").read_text(encoding="utf-8-sig") for x in ("$Version", "$InputDir", "$OutputDir", "validate_build_input.py")),
  "brand_icon_sources": ("SetupIconFile=..\\assets\\brand\\ArrayReader.ico" in iss) and (I.parent / "assets" / "brand" / "ArrayReader.ico").is_file() and "IconFilename: \"{app}\\ArrayReader.exe\"" in iss and "icon=str(SRC / \"assets\" / \"brand\" / \"ArrayReader.ico\")" in (SRC / "ArrayReader.spec").read_text(encoding="utf-8-sig"),
}
out = {"ok": all(cases.values()), "cases": cases, "note": "静态检查，不等于安装实测；未运行 ISCC。"}
print(json.dumps(out, ensure_ascii=False, indent=1))
raise SystemExit(0 if out["ok"] else 1)
