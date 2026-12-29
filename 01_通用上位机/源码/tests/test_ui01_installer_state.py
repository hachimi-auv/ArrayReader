"""ZH: UI优化01 A2 安装生命周期状态模型测试（反馈01 更新）：欢迎页始终显示、新装/升级保留、明确改语言、返回改目录、取消、静默、路径异常与设置不变。
EN: UI optimization 01 A2 installer lifecycle state-model tests (updated for feedback 01): always-shown welcome, fresh install, upgrade keep, explicit language change, destination round-trip, cancel, silent, path anomalies and untouched settings.
"""
from __future__ import annotations
import json, sys, tempfile, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "installer"))
from installer_state_model import InstallerFlow

OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "installer" / "evidence"
RES = {}


def note(name, fn):
    """ZH: 运行一个状态模型用例并记录结果。 EN: Run one state-model case and record its result."""
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-1800:]}


def make_existing(td: Path, name="app"):
    """ZH: 创建已有安装目录与带主题/工作区/记录/联网设置的隔离用户数据。 EN: Create an existing install folder and isolated user data with theme/workspace/records/network settings."""
    app = td / name
    app.mkdir(parents=True, exist_ok=True)
    (app / "ArrayReader.exe").write_bytes(b"MZ old")
    data = td / ("data_" + name)
    data.mkdir(parents=True, exist_ok=True)
    (data / "settings.ini").write_text("[General]\ntheme=graphite\nui/language=zh-CN\nworkspace/state={\"open\":[\"heatmap\"]}\nrecords_dir=kept\nsoftware_updates/allow_network=false\ntemp_alert_on=0\n", encoding="utf-8")
    (data / "theme-note.txt").write_text("user theme kept", encoding="utf-8")
    return app, data


def setup_bytes(data: Path):
    """ZH: 记录用户设置与保留数据字节，安装流结束后比较。 EN: Snapshot user settings/kept files bytes to compare after an install flow."""
    return {p.name: p.read_bytes() for p in data.iterdir() if p.is_file() and p.suffix in (".ini", ".txt")}


def test_fresh_install_language_and_settings():
    """ZH: 新装：始终显示欢迎页；仅写 install_language.txt，zh/en 选择生效，不改其它设置。 EN: Fresh install: welcome always shows; only install_language.txt is written, zh/en choice applies and other settings stay untouched."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0)
        app = td / "Programs" / "ArrayReader"; data = td / "LocalAppData" / "ArrayLab" / "ArrayReader"
        data.mkdir(parents=True)
        (data / "settings.ini").write_text("theme=lavender\nsoftware_updates/allow_network=false\n", encoding="utf-8")
        before = setup_bytes(data)
        f = InstallerFlow(app, data, "chinesesimplified", False, "en-US")
        assert f.visible_pages() == ["language", "welcome", "select_dir", "select_tasks", "ready", "installing", "finished"], f.visible_pages()
        assert f.welcome_page_enabled() is True and f.should_skip_page("welcome") is False
        f.initialize_wizard()
        assert not f.language_task_visible() and f.enter_tasks_page() is False
        assert f.checkbox_state()["tasks_list_visible"] is False and f.checkbox_state()["language_checkbox_visible"] is False
        f.ss_install(); f.copy_payload(); f.ss_post_install()
        assert f.frozen_upgrade is False and f.writes == ["install_language.txt"], f.writes
        assert (data / "install_language.txt").read_text(encoding="utf-8").strip() == "zh-CN"
        assert not (data / "language_override.txt").exists()
        after = setup_bytes(data); after.pop("install_language.txt", None)
        assert after == before, (after, before)
        assert f.completed and (app / "install_language.txt").exists() is False
        app2 = td / "Programs2" / "ArrayReader"; data2 = td / "data2"
        f2 = InstallerFlow(app2, data2, "english", False, "zh-CN")
        f2.initialize_wizard(); f2.enter_tasks_page()
        f2.ss_install(); f2.copy_payload(); f2.ss_post_install()
        assert (data2 / "install_language.txt").read_text(encoding="utf-8").strip() == "en-US" and f2.writes == ["install_language.txt"]
        return {"pages_fresh": f.visible_pages(), "zh_install_language": "zh-CN", "en_install_language": "en-US", "settings_untouched": True}


def test_upgrade_keep_and_explicit_change():
    """ZH: 升级：欢迎页仍显示；默认不写任何语言文件并保留设置；只有明确改语言写 override 且不写 install_language。 EN: Upgrade: welcome still shows; defaults to no language file and keeps settings; only explicit change writes override and never install_language."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); app, data = make_existing(td); before = setup_bytes(data)
        f = InstallerFlow(app, data, "english", False, "en-US")
        assert f.language_task_visible() is True
        assert f.visible_pages() == ["language", "welcome", "select_dir", "select_tasks", "ready", "installing", "finished"], f.visible_pages()
        f.initialize_wizard()
        assert f.enter_tasks_page() is False
        assert f.checkbox_state()["language_checkbox_visible"] is True
        f.ss_install(); f.copy_payload(); f.ss_post_install()
        assert f.frozen_upgrade is True and f.writes == [] and setup_bytes(data) == before
        assert not (data / "install_language.txt").exists() and not (data / "language_override.txt").exists()
        f2 = InstallerFlow(app, data, "english", True, "en-US")
        f2.initialize_wizard(); assert f2.enter_tasks_page() is True
        f2.ss_install(); f2.copy_payload(); f2.ss_post_install()
        assert f2.writes == ["language_override.txt"], f2.writes
        assert (data / "language_override.txt").read_text(encoding="utf-8").strip() == "en-US"
        assert not (data / "install_language.txt").exists()
        after = setup_bytes(data); after.pop("language_override.txt", None)
        assert after == before
        return {"upgrade_keep_writes": f.writes, "upgrade_change_writes": f2.writes, "pages_upgrade": f2.visible_pages(), "settings_untouched": True}


def test_destination_roundtrip_and_no_stale_check():
    """ZH: 升级→全新→升级往返：到非升级目录时清除改语言残留，返回升级保持未勾选，摘要依据最终目录；所有流程欢迎页都在。 EN: Upgrade→fresh→upgrade round-trip clears a leftover language check on a fresh destination, returns unchecked to an upgrade, bases the summary on the final folder; welcome shows throughout."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); existing, data = make_existing(td, "existing"); fresh = td / "fresh_empty"; fresh.mkdir()
        f = InstallerFlow(existing, data, "english", True, "en-US")
        f.initialize_wizard()
        assert f.language_task_visible() and f.enter_tasks_page() is True
        assert "welcome" in f.visible_pages()
        assert f.ready_summary()["mode"] == "upgrade" and f.ready_summary()["language"] == "change"
        f.select_destination(fresh)
        assert f.enter_tasks_page() is False and not f.language_task_visible()
        assert "welcome" in f.visible_pages()
        assert f.ready_summary()["mode"] == "fresh" and f.ready_summary()["language"] == "fresh"
        f.ss_install(); f.copy_payload(); f.ss_post_install()
        assert f.frozen_upgrade is False and f.writes == ["install_language.txt"], (f.frozen_upgrade, f.writes)
        assert not (data / "language_override.txt").exists()
        fresh_start = td / "fresh_start"; fresh_start.mkdir()
        data_rt = td / "data_roundtrip"
        f2 = InstallerFlow(fresh_start, data_rt, "english", True, "en-US")
        f2.initialize_wizard(); f2.enter_tasks_page()
        assert f2.change_language_task is False
        f2.select_destination(existing)
        assert f2.language_task_visible() and f2.enter_tasks_page() is False
        assert "welcome" in f2.visible_pages()
        assert f2.ready_summary()["mode"] == "upgrade" and f2.ready_summary()["language"] == "keep"
        f2.ss_install(); f2.copy_payload(); f2.ss_post_install()
        assert f2.frozen_upgrade is True and f2.writes == [], f2.writes
        assert not (data_rt / "install_language.txt").exists() and not (data_rt / "language_override.txt").exists()
        data_rt2 = td / "data_roundtrip2"
        f2b = InstallerFlow(fresh_start, data_rt2, "english", True, "en-US")
        f2b.initialize_wizard(); f2b.enter_tasks_page(); f2b.select_destination(existing); f2b.enter_tasks_page(); f2b.set_language_checkbox(True)
        assert f2b.change_language_task is True and f2b.ready_summary()["language"] == "change"
        f2b.ss_install(); f2b.copy_payload(); f2b.ss_post_install()
        assert f2b.frozen_upgrade is True and f2b.writes == ["language_override.txt"]
        assert not (data_rt2 / "install_language.txt").exists()
        fresh2 = td / "fresh2"; data2 = td / "data2"
        f3 = InstallerFlow(fresh2, data2, "chinesesimplified", True, "en-US")
        f3.initialize_wizard(); f3.enter_tasks_page()
        assert f3.change_language_task is False
        f3.ss_install(); f3.copy_payload(); f3.ss_post_install()
        assert f3.frozen_upgrade is False and f3.writes == ["install_language.txt"]
        return {"upgrade_fresh_upgrade_task_final": False, "fresh_ignores_stale_flag": True, "summary_path_switch": True, "welcome_always": True}


def test_cancel_silent_and_path_anomalies():
    """ZH: 取消不写文件；静默无交互页且语言行为不变；目标为文件/长中文路径与升级写失败均有明确结果。 EN: Cancel writes nothing; silent has no interactive pages and unchanged language behaviour; destination-as-file, long Chinese paths and upgrade write failures have defined outcomes."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0)
        app = td / "cancelapp"; data = td / "canceldata"
        f = InstallerFlow(app, data, "english", True, "en-US")
        f.cancel()
        assert f.cancelled is True
        f.ss_install(); f.copy_payload(); f.ss_post_install()
        assert not app.exists() and not data.exists() and f.writes == [] and not f.completed
        sapp = td / "silentapp"; sdata = td / "silentdata"
        sf = InstallerFlow(sapp, sdata, "chinesesimplified", False, "en-US", silent=True)
        assert sf.visible_pages() == [], sf.visible_pages()
        sf.ss_install(); sf.copy_payload(); sf.ss_post_install()
        assert sf.writes == ["install_language.txt"] and sf.completed
        eapp, edata = make_existing(td, "silent_old"); before = setup_bytes(edata)
        sg = InstallerFlow(eapp, edata, "english", False, "zh-CN", silent=True)
        assert sg.visible_pages() == []
        sg.ss_install(); sg.copy_payload(); sg.ss_post_install()
        assert sg.writes == [] and setup_bytes(edata) == before
        sg2 = InstallerFlow(eapp, edata, "english", True, "zh-CN", silent=True)
        sg2.ss_install(); sg2.copy_payload(); sg2.ss_post_install()
        assert sg2.writes == ["language_override.txt"] and (edata / "language_override.txt").read_text(encoding="utf-8").strip() == "en-US"
        blocker = td / "destination_is_a_file"; blocker.write_text("x", encoding="utf-8")
        bdata = td / "blocked_data"
        bf = InstallerFlow(blocker, bdata, "chinesesimplified", False, "en-US")
        bf.ss_install(); raised = ""
        try:
            bf.copy_payload()
        except OSError as exc:
            raised = type(exc).__name__
        assert raised and not bdata.exists() and bf.writes == [] and not bf.completed
        long_app = td / "长 路径 与 空格" / "安装 位置 ArrayReader"; long_data = td / "用户 数据 目录"
        lf = InstallerFlow(long_app, long_data, "chinesesimplified", False, "en-US")
        lf.ss_install(); lf.copy_payload(); lf.ss_post_install()
        assert lf.writes == ["install_language.txt"] and (long_data / "install_language.txt").read_text(encoding="utf-8").strip() == "zh-CN"
        eapp2, _ = make_existing(td, "write_fail_old"); blocker_data = td / "data_blocker"; blocker_data.write_text("not a directory", encoding="utf-8")
        wf = InstallerFlow(eapp2, blocker_data, "english", True, "en-US")
        wf.ss_install(); wf.copy_payload(); wf.ss_post_install()
        assert wf.writes == [] and len(wf.warnings) == 1 and wf.warnings[0].startswith("language_override.txt"), wf.warnings
        return {"cancel_writes": [], "silent_pages": [], "blocked_destination_error": raised, "long_path_handoff": True, "upgrade_write_warning": wf.warnings}


def main():
    """ZH: 运行全部安装状态模型用例并写结果 JSON。 EN: Run every installer state-model case and write the result JSON."""
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("fresh_install_language_and_settings", test_fresh_install_language_and_settings),
                     ("upgrade_keep_and_explicit_change", test_upgrade_keep_and_explicit_change),
                     ("destination_roundtrip_and_no_stale_check", test_destination_roundtrip_and_no_stale_check),
                     ("cancel_silent_and_path_anomalies", test_cancel_silent_and_path_anomalies)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "Python 状态模型仅镜像页面/冻结/写文件顺序；未运行安装器或真实安装器；旧实例协议覆盖见 test_feedback01_installer_state.py。"}
    (OUT / "ui01_installer_state_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
