"""ZH: UI优化02 A2 状态模型回归（反馈01 更新）：始终欢迎/目录页、原生复选框布局边界与不累计、完成页正常/重启/快捷方式分支。
EN: UI optimization 02 A2 state-model regression (updated for feedback 01): always-shown welcome/directory pages, native-checkbox bounds and non-cumulative layout, finished-page normal/restart/shortcut branches.
"""
from __future__ import annotations
import json, re, sys, tempfile, traceback
from pathlib import Path
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "installer" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "installer"))
from installer_state_model import InstallerFlow
RES = {}


def note(name, fn):
    """ZH: 运行一个 A2 返工状态模型用例并记录结果。 EN: Run one A2 rework state-model case and record its result."""
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2200:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)


def _messages():
    """ZH: 从真实 .iss 读取双语自定义/标准消息，供边界模型使用。 EN: Read bilingual custom and standard messages from the real .iss for the bounds model."""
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
    """ZH: 模型/脚本对应显式 DisableWelcomePage=no、DisableDirPage=no、CloseApplications=no、RestartApplications=no：新装/升级均显示欢迎页与目录页，静默无交互页。 EN: Model/script match explicit directives: fresh and upgrade both show welcome and directory, silent has no interactive pages."""
    assert InstallerFlow.PAGE_DIRECTIVES == {"DisableWelcomePage": "no", "DisableDirPage": "no"}
    assert InstallerFlow.CLOSE_POLICY == {"CloseApplications": "no", "RestartApplications": "no"}
    with tempfile.TemporaryDirectory() as td:
        t = Path(td); fresh = t / "fresh"; existing = t / "existing"; existing.mkdir(); (existing / "ArrayReader.exe").write_bytes(b"MZ")
        f = InstallerFlow(fresh, t / "data1", "english", False, "zh-CN")
        g = InstallerFlow(existing, t / "data2", "english", False, "zh-CN")
        s = InstallerFlow(fresh, t / "data3", "english", False, "zh-CN", silent=True)
        pages = ["language", "welcome", "select_dir", "select_tasks", "ready", "installing", "finished"]
        assert f.visible_pages() == pages and g.visible_pages() == pages, (f.visible_pages(), g.visible_pages())
        assert f.welcome_page_enabled() is True and g.welcome_page_enabled() is True
        assert f.should_skip_page("welcome") is False and g.should_skip_page("welcome") is False
        assert f.probe_events == [] and g.probe_events == []
        assert "select_dir" in g.visible_pages() and g.directory_page_enabled() is True and f.directory_page_enabled() is True
        assert s.visible_pages() == []
        f.initialize_wizard(); g.initialize_wizard()
        assert f.probe_events == [] and g.probe_events == []
        assert g.enter_tasks_page() is False and len(g.probe_events) == 1 and g.probe_events[0][0] == "tasks_page"
        before = g.visible_pages(); g.select_destination(t / "another"); assert "select_dir" in before and "select_dir" in g.visible_pages() and g.visible_pages() == before
        return {"fresh_pages": f.visible_pages(), "upgrade_pages": g.visible_pages(), "directives": InstallerFlow.PAGE_DIRECTIVES, "close_policy": InstallerFlow.CLOSE_POLICY}


def test_options_note_bounds_large_font_and_roundtrip():
    """ZH: 选项页说明复用原生顶部标签 + 原生独立复选框：中英、新装/升级、100–250% DPI 下说明/分组/复选框矩形不重叠不越界，左右安全边距相等，连续重算不累计；极端文案回退短提示/紧凑布局。 EN: Options page reuses the native top note plus native independent checkboxes: zh/en, fresh/upgrade and 100–250% DPI keep all rectangles inside the parent without overlap, equal safe side margins, non-cumulative reflow; extreme copy falls back to short note/compact layout."""
    custom, _std = _messages()
    rows = []
    scales = (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5)
    with tempfile.TemporaryDirectory() as td:
        t = Path(td); existing = t / "existing"; existing.mkdir(); (existing / "ArrayReader.exe").write_bytes(b"MZ")
        for lang in ("zh", "en"):
            c = custom[lang]
            for mode in ("fresh", "upgrade"):
                text = (c["LanguageAppNote"] + " " + c["OptionsDesktopNote"]) if mode == "fresh" else c["OptionsUpgradeNote"]
                for scale in scales:
                    flow = InstallerFlow(existing if mode == "upgrade" else t / ("new_" + mode), t / ("data_" + mode), "english", False, "zh-CN")
                    lay = flow.options_page_layout(text, upgrade=(mode == "upgrade"), short_note=c["OptionsShortNote"], font_scale=scale)
                    note_r = lay["note_rect"]; group_r = lay["group_rect"]; desk_r = lay["desktop_rect"]
                    assert lay["parent_height"] == round(237 * scale) and lay["parent_width"] == round(417 * scale)
                    assert note_r["x"] == 0 and note_r["y"] == 0 and note_r["w"] == lay["parent_width"] and note_r["h"] > 0
                    assert lay["left_margin"] == lay["right_margin"] == round(4 * scale) and lay["left_margin"] > 0
                    assert lay["checkbox_height"] == round(17 * scale)
                    assert desk_r["x"] == lay["left_margin"] and desk_r["x"] + desk_r["w"] == lay["parent_width"] - lay["right_margin"]
                    assert desk_r["h"] == lay["checkbox_height"] and desk_r["x"] + desk_r["w"] <= lay["parent_width"]
                    assert note_r["y"] + note_r["h"] <= (group_r["y"] if lay["group_visible"] else desk_r["y"]), (lang, mode, scale, note_r, group_r, desk_r)
                    if lay["group_visible"]:
                        assert group_r["y"] >= note_r["y"] + note_r["h"] and group_r["h"] > 0 and group_r["x"] == lay["left_margin"]
                        assert group_r["y"] + group_r["h"] <= desk_r["y"]
                    else:
                        assert lay["compact_used"] is True and group_r["h"] == 0
                    if mode == "upgrade":
                        lang_r = lay["language_rect"]
                        assert lang_r is not None and lang_r["y"] >= desk_r["y"] + desk_r["h"] and lang_r["h"] == lay["checkbox_height"]
                        assert lang_r["x"] == lay["left_margin"] and lang_r["y"] + lang_r["h"] + round(8 * scale) <= lay["parent_height"]
                    else:
                        assert lay["language_rect"] is None and desk_r["y"] + desk_r["h"] + round(8 * scale) <= lay["parent_height"]
                    assert lay["overflow"] is False and lay["fallback_used"] is False, (lang, mode, scale, lay)
                    assert lay["note_lines"] >= 1 and note_r["h"] % round(14 * scale) == 0
                    rows.append({"lang": lang, "mode": mode, "font_scale": scale, **lay})
            fresh_text = c["LanguageAppNote"] + " " + c["OptionsDesktopNote"]
            flow = InstallerFlow(t / "cycle", t / "cycdata", "english", False, "zh-CN")
            a = flow.options_page_layout(fresh_text, upgrade=False, short_note=c["OptionsShortNote"], font_scale=1.25)
            b = flow.options_page_layout(fresh_text, upgrade=False, short_note=c["OptionsShortNote"], font_scale=1.25)
            assert a == b, (a, b)
            u = flow.options_page_layout(c["OptionsUpgradeNote"], upgrade=True, short_note=c["OptionsShortNote"], font_scale=1.25)
            assert u["language_rect"] is not None and b["language_rect"] is None
            back = flow.options_page_layout(fresh_text, upgrade=False, short_note=c["OptionsShortNote"], font_scale=1.25)
            assert back == a, (a, u, back)
            long_text = "超长安装说明" * 120
            ext = flow.options_page_layout(long_text, upgrade=True, short_note=c["OptionsShortNote"], font_scale=1.0)
            assert ext["fallback_used"] is True and ext["overflow"] is False
            forced = flow.options_page_layout(long_text, upgrade=True, short_note="超长" * 500, font_scale=1.0)
            assert forced["compact_used"] is True and forced["group_visible"] is False
        return {"rows": len(rows), "scales": list(scales), "parent_at_100": {"w": 417, "h": 237}, "min_tasks_note_gap_px": 4, "extreme_long_fallback": True, "compact_fallback": True}


def test_finished_normal_restart_shortcut_and_layout():
    """ZH: 完成页只在正常完成覆盖正文；重启/错误/取消保留原生；未勾选桌面快捷方式不承诺桌面；启动复选框列表矩形不越界且可回退。 EN: Finish body overridden only on normal completion; restart/error/cancel stay native; no desktop promise when unchecked; launch RunList rectangles stay in bounds and can fall back."""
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
        flow = InstallerFlow(Path("x"), Path("y"))
        restart = flow.finished_page_layout(normal_completion=False, needs_restart=True, fresh_body=c["FinishedFreshBody"], fresh_start_body=c["FinishedFreshBodyStart"], upgrade_body=c["FinishedUpgradeBody"])
        assert restart["customized"] is False and restart["restart_prompt_preserved"] is True and restart["body"] == ""
        cancelled = flow.finished_page_layout(normal_completion=False, needs_restart=False, fresh_body=c["FinishedFreshBody"], fresh_start_body=c["FinishedFreshBodyStart"], upgrade_body=c["FinishedUpgradeBody"])
        assert cancelled["customized"] is False and cancelled["body"] == ""
        assert "桌面快捷方式" not in std[lang]["FinishedLabel"] and "desktop shortcut" not in std[lang]["FinishedLabel"].lower()
    extreme = InstallerFlow(Path("x"), Path("y")).finished_page_layout(normal_completion=True, needs_restart=False,
        desktop_shortcut=False, fresh_body=custom["zh"]["FinishedFreshBody"], fresh_start_body=custom["zh"]["FinishedFreshBodyStart"],
        upgrade_body=custom["zh"]["FinishedUpgradeBody"], font_scale=4.0)
    assert extreme["customized"] is False and extreme["label_rect"]["y"] + extreme["label_rect"]["h"] <= extreme["parent_height"]
    return {"rows": rows, "restart_preserved": True, "cancel_untouched": True, "extreme_fallback": not extreme["customized"]}


def main():
    """ZH: 运行全部 UI02 状态模型用例并写入结果 JSON。 EN: Run every UI02 state-model case and write the result JSON."""
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("explicit_pages_and_flow", test_explicit_pages_and_flow),
                     ("options_note_bounds_large_font_and_roundtrip", test_options_note_bounds_large_font_and_roundtrip),
                     ("finished_normal_restart_shortcut_and_layout", test_finished_normal_restart_shortcut_and_layout)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "Python 状态模型仅镜像源码几何/条件；未运行安装器或真实安装器。"}
    (OUT / "ui02_installer_state_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
