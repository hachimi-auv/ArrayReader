"""ZH: UI优化02 A2 状态模型回归：显式欢迎/目录页、选项页顶部说明边界与累计安全、完成页正常/重启/快捷方式分支。

EN: UI optimization 02 A2 state-model regression: explicit welcome/directory pages, options top-note bounds and non-cumulative reflow, finished-page normal/restart/shortcut branches.
"""
from __future__ import annotations
import json, re, sys, tempfile, traceback
from pathlib import Path
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "UI优化02" / "installer"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "installer"))
from installer_state_model import InstallerFlow
RES = {}

def note(name, fn):
    "ZH: 运行一个 A2 返工状态模型用例并记录结果。 EN: Run one A2 rework state-model case and record its result."
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2200:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)

def _messages():
    "ZH: 从真实 .iss 读取双语自定义/标准消息，供边界模型使用。 EN: Read bilingual custom and standard messages from the real .iss for the bounds model."
    text = (SRC / "installer" / "ArrayReader.iss").read_text(encoding="utf-8")
    custom = {n: {} for n in ("zh", "en")}
    std = {n: {} for n in ("zh", "en")}
    section = None
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1]; continue
        if not s or s.startswith(";") or "=" not in s:
            continue
        if section not in ("Messages", "CustomMessages"):
            continue
        key, val = s.split("=", 1)
        if key.startswith("chinesesimplified."):
            lang, name = "zh", key.split(".", 1)[1]
        elif key.startswith("english."):
            lang, name = "en", key.split(".", 1)[1]
        else:
            continue
        (std if section == "Messages" else custom)[lang][name] = val
    return custom, std

def test_explicit_pages_and_flow():
    "ZH: 模型/脚本对应显式 DisableWelcomePage=no、DisableDirPage=no：新装含欢迎页、升级跳过欢迎但仍含安装位置，静默无交互页。 EN: Model/script explicit directives: fresh includes welcome, upgrade skips welcome yet keeps Select Directory, silent has no interactive pages."
    assert InstallerFlow.PAGE_DIRECTIVES == {"DisableWelcomePage": "no", "DisableDirPage": "no"}
    with tempfile.TemporaryDirectory() as td:
        t = Path(td); fresh = t / "fresh"; existing = t / "existing"; existing.mkdir(); (existing / "ArrayReader.exe").write_bytes(b"MZ")
        f = InstallerFlow(fresh, t / "data1", "english", False, "zh-CN")
        g = InstallerFlow(existing, t / "data2", "english", False, "zh-CN")
        s = InstallerFlow(fresh, t / "data3", "english", False, "zh-CN", silent=True)
        assert f.visible_pages() == ["language", "welcome", "select_dir", "select_tasks", "ready", "installing", "finished"], f.visible_pages()
        assert g.visible_pages() == ["language", "select_dir", "select_tasks", "ready", "installing", "finished"], g.visible_pages()
        assert "welcome" in f.visible_pages() and "welcome" not in g.visible_pages()
        assert "select_dir" in g.visible_pages() and g.directory_page_enabled() is True and f.directory_page_enabled() is True
        assert f.welcome_page_enabled() is True and g.welcome_page_enabled() is False and s.visible_pages() == []
        # ZH: 升级返回安装位置并改选目录后，页面集合与目录页保持稳定。 EN: Returning to installation location and changing folders keeps the directory page and page set stable.
        before = g.visible_pages(); g.select_destination(t / "another"); assert "select_dir" in before and "select_dir" in g.visible_pages()
        return {"fresh_pages": f.visible_pages(), "upgrade_pages": g.visible_pages(), "directives": InstallerFlow.PAGE_DIRECTIVES}

def test_options_note_bounds_large_font_and_roundtrip():
    "ZH: 选项页说明复用顶部标签的模型：中英/新装升级/字体放大时父页面 237、说明与任务列表矩形不越界不重叠；连续与返回改目录重算不累计缩短；极端字体回退原生基准。 EN: Options top-label bounds model: zh/en, fresh/upgrade and larger fonts keep all rectangles inside parent height 237 without overlap; repeated and round-trip reflows are non-cumulative; extreme fonts fall back to native baseline."
    custom, _std = _messages()
    rows = []
    with tempfile.TemporaryDirectory() as td:
        t = Path(td); existing = t / "existing"; existing.mkdir(); (existing / "ArrayReader.exe").write_bytes(b"MZ")
        for lang in ("zh", "en"):
            c = custom[lang]
            for mode in ("fresh", "upgrade"):
                text = (c["LanguageAppNote"] + " " + c["OptionsDesktopNote"]) if mode == "fresh" else c["OptionsUpgradeNote"]
                for scale in (1.0, 1.25, 1.5, 2.0, 4.0):
                    flow = InstallerFlow(existing if mode == "upgrade" else t / ("new_" + mode), t / ("data_" + mode), "english", False, "zh-CN")
                    lay = flow.options_page_layout(text, font_scale=scale)
                    label = lay["label_rect"]; tasks = lay["tasks_rect"]
                    assert lay["parent_height"] == 237
                    assert label["y"] == 0 and label["x"] == 0 and label["w"] == 417 and label["h"] > 0
                    assert tasks["x"] == 0 and tasks["w"] == 417
                    assert label["y"] + label["h"] <= tasks["y"], (lang, mode, scale, label, tasks)
                    assert tasks["y"] >= 0 and tasks["y"] + tasks["h"] <= lay["parent_height"], (lang, mode, scale, tasks)
                    assert tasks["h"] >= 48 or lay["fallback_used"], (lang, mode, scale, tasks)
                    if scale <= 1.5:
                        assert not lay["fallback_used"], ("expected measured layout to fit through 150%", lang, mode, scale, lay)
                    rows.append({"lang": lang, "mode": mode, "font_scale": scale, **lay})
            # ZH: 连续重算与 新装→升级→返回新装 不累计缩短。 EN: Repeated and fresh→upgrade→fresh reflows do not accumulate shrinking.
            fresh_text = c["LanguageAppNote"] + " " + c["OptionsDesktopNote"]
            flow = InstallerFlow(t / "cycle", t / "cycdata", "english", False, "zh-CN")
            a = flow.options_page_layout(fresh_text, font_scale=1.25)
            b = flow.options_page_layout(fresh_text, font_scale=1.25)
            assert a == b, (a, b)
            flow.app_dir = existing
            u = flow.options_page_layout(c["OptionsUpgradeNote"], font_scale=1.25)
            assert u["tasks_rect"]["h"] != a["tasks_rect"]["h"] or c["OptionsUpgradeNote"] == fresh_text
            flow.app_dir = t / "cycle"
            back = flow.options_page_layout(fresh_text, font_scale=1.25)
            assert back == a, (a, u, back)
        extreme = [r for r in rows if r["font_scale"] == 4.0 and r["fallback_used"]]
        assert extreme, "extreme font scenario must exercise safe baseline fallback"
        return {"rows": rows, "extreme_fallback_count": len(extreme), "parent_height": 237, "min_tasks_height": 48}

def test_finished_normal_restart_shortcut_and_layout():
    "ZH: 完成页只在正常完成覆盖正文；重启/错误/取消保留原生；未勾选桌面快捷方式不承诺桌面；启动复选框列表矩形不越界且可回退。 EN: Finish body overridden only on normal completion; restart/error/cancel stay native; no desktop promise when unchecked; launch RunList rectangles stay in bounds and can fall back."
    custom, std = _messages()
    rows = []
    for lang in ("zh", "en"):
        c = custom[lang]
        for upgrade in (False, True):
            for desktop in (False, True):
                for scale in (1.0, 1.25, 1.5, 2.0):
                    flow = InstallerFlow(Path("x"), Path("y"))
                    lay = flow.finished_page_layout(normal_completion=True, needs_restart=False, upgrade=upgrade,
                        desktop_shortcut=desktop, fresh_body=c["FinishedFreshBody"], fresh_start_body=c["FinishedFreshBodyStart"],
                        upgrade_body=c["FinishedUpgradeBody"], font_scale=scale)
                    if lay["customized"]:
                        if upgrade:
                            assert lay["body"] == c["FinishedUpgradeBody"]
                        elif desktop:
                            assert lay["body"] == c["FinishedFreshBody"]
                        else:
                            assert lay["body"] == c["FinishedFreshBodyStart"]
                            assert "桌面快捷方式" not in lay["body"] and "desktop shortcut" not in lay["body"].lower()
                        lr = lay["label_rect"]; rr = lay["runlist_rect"]
                        assert lr["y"] + lr["h"] <= rr["y"] + 1e-9, (lang, upgrade, desktop, scale, lr, rr)
                        assert rr["y"] >= 0 and rr["y"] + rr["h"] <= lay["parent_height"], (lang, upgrade, desktop, scale, rr)
                        assert rr["h"] >= 40 and lay["launch_checkbox_visible"] is True
                        assert lay["launch_checkbox_top"] == rr["y"]
                    rows.append({"lang": lang, "upgrade": upgrade, "desktop": desktop, "scale": scale, "customized": lay["customized"], "body": lay["body"], "label": lay["label_rect"], "runlist": lay["runlist_rect"]})
        # ZH: 重启/错误/取消保护：不得覆盖原生重启提示。 EN: Restart/error/cancel protection: native restart prompt is never overwritten.
        flow = InstallerFlow(Path("x"), Path("y"))
        restart = flow.finished_page_layout(normal_completion=False, needs_restart=True, fresh_body=c["FinishedFreshBody"], fresh_start_body=c["FinishedFreshBodyStart"], upgrade_body=c["FinishedUpgradeBody"])
        assert restart["customized"] is False and restart["restart_prompt_preserved"] is True and restart["body"] == ""
        cancelled = flow.finished_page_layout(normal_completion=False, needs_restart=False, fresh_body=c["FinishedFreshBody"], fresh_start_body=c["FinishedFreshBodyStart"], upgrade_body=c["FinishedUpgradeBody"])
        assert cancelled["customized"] is False and cancelled["body"] == ""
        # ZH: 标准完成消息也不在未选择任务时承诺桌面快捷方式。 EN: Standard finished copy must not promise the desktop shortcut either.
        assert "桌面快捷方式" not in std[lang]["FinishedLabel"] and "desktop shortcut" not in std[lang]["FinishedLabel"].lower()
    extreme = InstallerFlow(Path("x"), Path("y")).finished_page_layout(normal_completion=True, needs_restart=False,
        desktop_shortcut=False, fresh_body=custom["zh"]["FinishedFreshBody"], fresh_start_body=custom["zh"]["FinishedFreshBodyStart"],
        upgrade_body=custom["zh"]["FinishedUpgradeBody"], font_scale=4.0)
    assert extreme["customized"] is False and extreme["label_rect"]["y"] + extreme["label_rect"]["h"] <= extreme["parent_height"]
    return {"rows": rows, "restart_preserved": True, "cancel_untouched": True, "extreme_fallback": not extreme["customized"]}

def main():
    "ZH: 运行全部 UI优化02 A2 状态模型用例并写入结果 JSON。 EN: Run every UI02 A2 state-model case and write the result JSON."
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("explicit_pages_and_flow", test_explicit_pages_and_flow),
                     ("options_note_bounds_large_font_and_roundtrip", test_options_note_bounds_large_font_and_roundtrip),
                     ("finished_normal_restart_shortcut_and_layout", test_finished_normal_restart_shortcut_and_layout)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "Python 状态模型仅镜像源码几何/条件；未运行 ISCC 或真实安装器。"}
    (OUT / "ui02_installer_state_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1

if __name__ == "__main__":
    raise SystemExit(main())
