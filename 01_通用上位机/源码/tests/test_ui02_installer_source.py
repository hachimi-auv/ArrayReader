"""ZH: UI优化02 A2 独立源码复核：扩展静态检查、默认指令、选项页边界/完成页保护与 README 同步。

EN: UI optimization 02 A2 independent source review: expanded static checks, default directives, options bounds/finish protection and README sync.
"""
from __future__ import annotations
import json, re, subprocess, sys, traceback
from pathlib import Path
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "UI优化02" / "installer"
I = SRC / "installer"
RES = {}

def note(name, fn):
    "ZH: 运行一个 UI02 源码复核用例并记录结果。 EN: Run one UI02 source-review case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2000:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)

def test_static_checker_expanded():
    "ZH: 运行扩展后的静态检查并要求默认指令缺失、说明越界、重启覆盖等新断言全部可检出。 EN: Run the expanded static checker and require new assertions for missing directives, note overflow and restart overwrite to all pass."
    p = subprocess.run([sys.executable, "-B", str(SRC / "tools" / "check_installer_source.py")], cwd=str(SRC), capture_output=True, text=True, encoding="utf-8")
    data = json.loads(p.stdout)
    created = OUT / "check_installer_source.json"
    created.parent.mkdir(parents=True, exist_ok=True)
    created.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert p.returncode == 0 and data.get("ok") is True, [k for k, v in data.get("cases", {}).items() if not v]
    required = ("explicit_welcome_and_dir_pages", "options_note_reuses_native_top_label",
                "options_note_reflow_from_baseline_guarded", "finished_override_normal_only",
                "finished_layout_preserves_launch_checkbox", "finished_desktop_shortcut_claimed_only_when_selected")
    for name in required:
        assert data["cases"].get(name) is True, name
    return {"returncode": p.returncode, "cases": len(data["cases"]), "required_new_cases": list(required),
            "note": data.get("note")}

def test_iss_source_guards():
    "ZH: 直接检查 .iss 的显式页面指令、选项页原生标签复用/基准重算、完成页重启守卫/快捷方式条件/启动列表回退布局。 EN: Directly verify explicit page directives, native top-label reuse/baseline reflow, finish restart guard/shortcut condition/RunList fallback layout in the .iss."
    iss = (I / "ArrayReader.iss").read_text(encoding="utf-8")
    for token in ("DisableWelcomePage=no", "DisableDirPage=no", "OptionsNote := WizardForm.SelectTasksLabel;",
                  "NativeTasksLabel := OptionsNote.Caption;", "NoteBaseHeight := OptionsNote.Height;",
                  "WizardForm.AdjustLabelHeight(OptionsNote);", "TasksListBaseTop + (OptionsNote.Height - NoteBaseHeight)",
                  "TasksListBaseHeight - (OptionsNote.Height - NoteBaseHeight)", "ScaleY(48)",
                  "WizardForm.SelectTasksPage.ClientHeight", "RestoreTasksLayoutFromBaseline;",
                  "if WizardForm.YesRadio.Visible or WizardForm.NoRadio.Visible then",
                  "WizardIsTaskSelected('desktopicon')", "FinishedFreshBodyStart",
                  "WizardForm.AdjustLabelHeight(WizardForm.FinishedLabel);",
                  "WizardForm.IncTopDecHeight(WizardForm.RunList, TargetTop - OldRunTop);", "ScaleY(40)",
                  "WizardForm.FinishedLabel.Caption := OldCaption;", "OldRunTop - WizardForm.RunList.Top"):
        assert token in iss, token
    assert "TNewStaticText.Create" not in iss
    assert "DisableWelcomePage=auto" not in iss and "DisableDirPage=auto" not in iss
    assert "FinishedRestartLabel=" not in iss and "FinishedFreshHeading" not in iss and "FinishedUpgradeHeading" not in iss
    code = iss.split("[Code]", 1)[-1]
    fn = code[code.index("procedure UpdateFinishedText;"):code.index("procedure InitializeWizard;")]
    guard = fn.index("if WizardForm.YesRadio.Visible or WizardForm.NoRadio.Visible")
    override = fn.index("WizardForm.FinishedLabel.Caption :=")
    assert guard < override, "restart guard must precede the finished body override"
    assert "WizardForm.YesRadio.Visible := True" not in code and "WizardForm.NoRadio.Visible := True" not in code
    return {"guards": True, "no_new_static_text_control": True, "restart_guard_before_override": True}

def test_readme_and_old_stage_boundary():
    "ZH: README 同步记录显式指令、选项页复用顶部说明、完成页正常/重启/快捷方式分支，并明确本轮未编译/未安装。 EN: README documents explicit directives, reuse of the native top note, normal/restart/shortcut finish branches, and explicit no-build/no-install boundaries."
    readme = (I / "README.md").read_text(encoding="utf-8")
    for token in ("UI优化02", "DisableWelcomePage=no", "DisableDirPage=no", "SelectTasksLabel", "顶部说明",
                  "YesRadio/NoRadio", "FinishedFreshBodyStart", "IncTopDecHeight(RunList", "ScaleY(40)",
                  "not inherited from a previous installation", "不运行 ISCC", "设计预览"):
        assert token in readme, token
    assert "任务列表下方动态说明" not in readme and "below the native task list" not in readme.lower()
    assert "未运行 ISCC" in readme or "没有运行 ISCC" in readme
    return {"readme_tokens": True, "no_native_build_claim": True}

def main():
    "ZH: 运行全部 UI优化02 A2 源码复核并写入结果 JSON。 EN: Run all UI02 A2 source-review cases and write the result JSON."
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("static_checker_expanded", test_static_checker_expanded),
                     ("iss_source_guards", test_iss_source_guards),
                     ("readme_and_old_stage_boundary", test_readme_and_old_stage_boundary)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "仅源码静态与复核；未运行 ISCC、未生成安装包、未安装或升级。"}
    (OUT / "ui02_installer_source_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
