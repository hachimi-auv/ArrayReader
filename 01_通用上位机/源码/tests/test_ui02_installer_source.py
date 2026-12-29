"""ZH: UI优化02 A2 独立源码复核（反馈01 更新）：扩展静态检查、原生复选框布局/完成页保护/旧实例策略与 README 同步。
EN: UI optimization 02 A2 independent source review (updated for feedback 01): expanded static checks, native-checkbox layout/finished protection/running-instance policy and README sync.
"""
from __future__ import annotations
import json, re, subprocess, sys, traceback
from pathlib import Path
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修01" / "installer" / "evidence"
I = SRC / "installer"
RES = {}


def note(name, fn):
    """ZH: 运行一个 UI02 源码复核用例并记录结果。 EN: Run one UI02 source-review case and record its result."""
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2000:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)


def test_static_checker_expanded():
    """ZH: 运行扩展后的静态检查并要求早期探测、复选框、旧实例、完成页等新断言全部通过。 EN: Run the expanded static checker and require all early-probe, checkbox, instance and finished-page assertions to pass."""
    p = subprocess.run([sys.executable, "-B", str(SRC / "tools" / "check_installer_source.py")], cwd=str(SRC), capture_output=True, text=True, encoding="utf-8")
    data = json.loads(p.stdout)
    created = OUT / "check_installer_source.json"
    created.parent.mkdir(parents=True, exist_ok=True)
    created.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert p.returncode == 0 and data.get("ok") is True, [k for k, v in data.get("cases", {}).items() if not v]
    required = ("welcome_always_and_no_skip_page", "tasks_no_early_check", "pure_directory_probe", "wizard_dir_value_guarded",
                "no_early_app_expansion", "freeze_at_ssinstall_before_copy", "uses_frozen_upgrade_not_recheck_in_post",
                "options_note_reuses_native_top_label", "native_checkboxes_replace_list", "checkbox_dpi_safe_layout",
                "finished_override_normal_only", "finished_layout_preserves_launch_checkbox",
                "finished_desktop_shortcut_claimed_only_when_selected", "close_policy_disabled_custom",
                "restart_manager_target_only", "close_protocol_contract", "per_pid_ack_preference", "waiting_and_bounded_wait", "legacy_version_gate", "ack_validation_strict", "close_silent_and_legacy_policy", "log_minimal_no_paths")
    for name in required:
        assert data["cases"].get(name) is True, name
    return {"returncode": p.returncode, "cases": len(data["cases"]), "required_new_cases": list(required), "note": data.get("note")}


def test_iss_source_guards():
    """ZH: 直接检查 .iss 的始终欢迎页、原生独立复选框隐藏列表/DPI 边距、完成页重启守卫/快捷方式条件/启动列表回退布局以及无早期 {app} 探测。 EN: Directly verify always-shown Welcome, native independent checkboxes with hidden list/DPI margins, finished restart guard/shortcut condition/RunList fallback layout, and no early {app} probe in the .iss."""
    iss = (I / "ArrayReader.iss").read_text(encoding="utf-8")
    code_nc = "\n".join(l for l in iss.split("[Code]", 1)[-1].splitlines() if not l.strip().startswith("//"))
    for token in ("DisableWelcomePage=no", "DisableDirPage=no", "CloseApplications=no", "RestartApplications=no",
                  "OptionsNote := WizardForm.SelectTasksLabel;", "WizardForm.TasksList.Visible := False;",
                  "WizardForm.TasksList.TabStop := False;", "WizardForm.AdjustLabelHeight(OptionsNote);",
                  "OptionsSafeLeft := ScaleX(4);", "OptionsCheckWidth := OptionsPageWidth - (OptionsSafeLeft * 2);",
                  "CheckHeight := ScaleY(17);", "OptionsGroupLabel := TNewStaticText.Create(WizardForm.SelectTasksPage);",
                  "DesktopCheck.OnClick := @DesktopCheckClick;", "LanguageCheck.OnClick := @LanguageCheckClick;",
                  "WizardForm.ActiveControl := DesktopCheck;", "WizardIsTaskSelected('desktopicon')",
                  "FinishedFreshBodyStart", "WizardForm.AdjustLabelHeight(WizardForm.FinishedLabel);",
                  "WizardForm.IncTopDecHeight(WizardForm.RunList, TargetTop - OldRunTop);", "ScaleY(40)",
                  "WizardForm.FinishedLabel.Caption := OldCaption;", "OldRunTop - WizardForm.RunList.Top"):
        assert token in iss, token
    assert "ShouldSkipPage" not in code_nc and "IsUpgrade" not in code_nc
    assert "Check:" not in "\n".join(ln for ln in iss.split("[Tasks]", 1)[1].split("[Files]", 1)[0].splitlines() if not ln.strip().startswith(";"))
    assert "TasksListBaseTop" not in iss and "WizardForm.TasksList.Top :=" not in iss
    assert "TNewCheckListBox.Create" not in iss and iss.count("TNewCheckBox.Create(WizardForm.SelectTasksPage)") == 2
    assert "DesktopCheck.Caption := CustomMessage('DesktopTask');" in iss and "LanguageCheck.Caption := CustomMessage('ChangeLanguageTask');" in iss
    assert "OptionsNote := TNewStaticText.Create" not in iss
    assert "DisableWelcomePage=auto" not in iss and "DisableDirPage=auto" not in iss
    assert "FinishedRestartLabel=" not in iss and "FinishedFreshHeading" not in iss and "FinishedUpgradeHeading" not in iss
    code = iss.split("[Code]", 1)[-1]
    fn = code[code.index("procedure UpdateFinishedText;"):code.index("procedure InitializeWizard;")]
    guard = fn.index("if WizardForm.YesRadio.Visible or WizardForm.NoRadio.Visible")
    override = fn.index("WizardForm.FinishedLabel.Caption :=")
    assert guard < override, "restart guard must precede the finished body override"
    assert "WizardForm.YesRadio.Visible := True" not in code and "WizardForm.NoRadio.Visible := True" not in code
    assert code.count("ExpandConstant('{app}')") == 2
    return {"guards": True, "native_checkboxes": 2, "native_list_hidden": True, "no_early_probe": True, "restart_guard_before_override": True}


def test_readme_and_stage_boundary():
    """ZH: README 同步记录反馈01 的始终欢迎页/原生复选框/旧实例协议/未测边界，且不再声称升级跳过欢迎页或本轮不运行 ISCC。 EN: README documents feedback-01 always-welcome/native checkboxes/instance protocol/untested boundaries and no longer claims upgrade welcome skipping or no ISCC run this round."""
    readme = (I / "README.md").read_text(encoding="utf-8")
    for token in ("1.3.0 实测反馈01", "复修01", "TNewCheckBox", "TasksList", "WizardDirValue", "WizardInitialized", "DirectoryHasInstallation",
                  "CloseApplications=no", "RestartApplications=no", "Restart Manager", "RmShutdown", "update_close_request.json",
                  "update_close_ack.json", "update_close_ack.<pid>.json", "arrayreader.update.close.ack", "waiting", "exiting", "declined",
                  "per-PID", "UNCONFIRMED", "confirmed legacy", "1.3.0", "250ms", "8 秒", "45 秒", "20 秒", "未运行安装器",
                  "未测项.md", "语法编译", "not inherited from a previous installation", "make_wizard_art.py"):
        assert token in readme, token
    assert "升级时跳过 Welcome" not in readme and "不运行 ISCC" not in readme and "升级/修复继续按" not in readme
    assert "旧版" in readme and "不强杀" in readme and "RmForceShutdown" in readme
    assert "安装器不写 `settings.ini`" in readme
    return {"readme_tokens": True, "no_native_build_claim": True, "no_skip_welcome_claim": True, "protocol": "waiting/exiting/declined; per-PID; 45s; UNCONFIRMED"}


def main():
    """ZH: 运行全部反馈01 源码复核并写入结果 JSON。 EN: Run all feedback-01 source-review cases and write the result JSON."""
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("static_checker_expanded", test_static_checker_expanded),
                     ("iss_source_guards", test_iss_source_guards),
                     ("readme_and_stage_boundary", test_readme_and_stage_boundary)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "仅源码静态与复核；未运行安装器、未生成候选/发布包；隔离 ISCC 语法编译见 test_feedback01_installer_source.py。"}
    (OUT / "ui02_installer_source_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
