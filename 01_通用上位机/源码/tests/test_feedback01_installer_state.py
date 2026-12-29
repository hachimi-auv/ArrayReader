"""ZH: 1.3.0实测反馈01 安装器状态/协议回归：无早期探测、原生复选框/任务/摘要/静默一致、DPI 安全边距、ssInstall 冻结、旧实例 request/ack 与 Restart Manager 语义。
EN: Feedback-01 installer state/protocol regression: no early probe, native checkbox/task/summary/silent consistency, DPI-safe margins, ssInstall freeze, running-instance request/ack and Restart Manager semantics.
"""
from __future__ import annotations
import json, os, sys, tempfile, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修01" / "installer" / "evidence"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "installer"))
from installer_state_model import (
    CLOSE_ACK_NAME, CLOSE_ACK_STATUSES, CLOSE_DECLINE_REASONS, CLOSE_KIND_ACK, CLOSE_KIND_REQUEST, CLOSE_REQUEST_NAME,
    InstallerFlow, RunningInstance, ack_matches, ack_pid_path, build_close_ack, build_close_request,
    directory_has_installation, is_absolute_destination, legacy_version_state, normalize_destination,
    parse_close_ack, utc_now_iso,
)
RES = {}


def note(name, fn):
    """ZH: 运行一个反馈01 状态/协议用例并记录结果。 EN: Run one feedback-01 state/protocol case and record its result."""
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-2600:]}
    print(name, RES[name]["passed"], (RES[name].get("error") or ""), flush=True)


def _messages():
    """ZH: 从真实 .iss 读取双语自定义消息。 EN: Read bilingual custom messages from the real .iss."""
    text = (SRC / "installer" / "ArrayReader.iss").read_text(encoding="utf-8")
    out = {"zh": {}, "en": {}}; section = None
    for ln in text.splitlines():
        s = ln.strip()
        if s.startswith("[") and s.endswith("]"):
            section = s[1:-1]; continue
        if section != "CustomMessages" or not s or s.startswith(";") or "=" not in s:
            continue
        key, val = s.split("=", 1)
        for prefix, lang in (("chinesesimplified.", "zh"), ("english.", "en")):
            if key.startswith(prefix):
                out[lang][key.split(".", 1)[1]] = val
    return out


def _existing(td: Path, name="existing"):
    """ZH: 创建已有安装目录（含旧 EXE）与隔离数据目录。 EN: Create an existing install folder (with old EXE) and an isolated data folder."""
    app = td / name; app.mkdir(parents=True, exist_ok=True); (app / "ArrayReader.exe").write_bytes(b"MZ old")
    data = td / ("data_" + name); data.mkdir(parents=True, exist_ok=True)
    return app, data


def test_pure_probe_rejects_empty_relative_and_cwd():
    """ZH: 纯目录判断拒绝空/相对路径且不误查当前工作目录；规范化/绝对路径判定按约定工作。 EN: The pure folder probe rejects empty/relative paths without checking the current working directory; normalization/absolute-path rules match the contract."""
    old = os.getcwd()
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); other = td / "app"; other.mkdir(); (other / "ArrayReader.exe").write_bytes(b"MZ")
        try:
            os.chdir(other)
            for bad in ("", "   ", ".", "..", "ArrayReader", "relative\\dir", "\\relative"):
                assert directory_has_installation(bad) is False, bad
            assert directory_has_installation(str(other)) is True
            assert directory_has_installation(str(other) + "\\") is True
            assert directory_has_installation(str(td / "missing")) is False
        finally:
            os.chdir(old)
        assert is_absolute_destination("C:\\ArrayReader") is True and is_absolute_destination("c:/ArrayReader") is True
        assert is_absolute_destination("\\\\server\\share\\ArrayReader") is True
        assert is_absolute_destination("") is False and is_absolute_destination(".") is False and is_absolute_destination("C:relative") is False
        assert normalize_destination("  C:/a/b/  ") == "C:\\a\\b" and normalize_destination("C:\\") == "C:\\"
        return {"empty_false": True, "relative_false": True, "cwd_untouched_false": True, "absolute_true": True, "normalization": "slashes -> backslash, trailing removed except root"}


def test_no_early_wizard_probe_and_welcome_always():
    """ZH: InitializeWizard 前不探测目录、不读 WizardDirValue；新装/升级/静默的页序一致（交互欢迎页始终显示）；提前调用任务页/摘要/目录值直接报错。 EN: No folder probe or WizardDirValue before InitializeWizard; fresh/upgrade/silent page order agrees (welcome always shows interactively); early tasks/summary/dir calls raise."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); existing, _ = _existing(td); fresh = td / "fresh"
        for app_dir in (fresh, existing):
            flow = InstallerFlow(app_dir, td / ("data_" + app_dir.name))
            assert flow.probe_events == []
            pages = flow.visible_pages()
            assert pages == ["language", "welcome", "select_dir", "select_tasks", "ready", "installing", "finished"]
            assert flow.welcome_page_enabled() is True and all(flow.should_skip_page(p) is False for p in pages)
            assert flow.probe_events == []
            raised = []
            for fn in (flow.wizard_dir_value, flow.enter_tasks_page, flow.ready_summary):
                try:
                    fn()
                except RuntimeError:
                    raised.append(True)
                else:
                    raised.append(False)
            assert raised == [True, True, True], raised
            flow.initialize_wizard()
            assert flow.probe_events == [] and flow.tasks_list_visible is False
            flow.enter_tasks_page()
            assert flow.probe_events and flow.probe_events[0][0] == "tasks_page"
        silent = InstallerFlow(fresh, td / "silent", silent=True)
        assert silent.visible_pages() == [] and silent.welcome_page_enabled() is True
        silent.initialize_wizard(); silent.enter_tasks_page()
        assert silent.probe_events[0][0] == "tasks_page"
        return {"fresh_and_upgrade_pages": "same; welcome always", "pre_init_raises": True, "early_probe_events": 0, "silent_pages": []}


def test_tasks_checkbox_summary_back_and_silent_consistency():
    """ZH: 原生复选框↔隐藏任务↔摘要↔返回改路径↔静默 /TASKS=↔语言交接双向一致；改目录/跨升级目录清掉改语言勾选。 EN: Native checkboxes ↔ hidden tasks ↔ summary ↔ back/destination change ↔ silent /TASKS= ↔ language handoff stay consistent; a folder change or cross-upgrade change clears the change-language check."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); existing, data = _existing(td, "existing"); existing2, _ = _existing(td, "existing2"); fresh = td / "fresh"; fresh.mkdir()
        flow = InstallerFlow(existing, data, "english", False, "zh-CN")
        flow.initialize_wizard(); flow.enter_tasks_page()
        st = flow.checkbox_state()
        assert st["tasks_list_visible"] is False and st["language_checkbox_visible"] is True and st["language_checkbox_enabled"] is True
        assert st["desktop_checkbox_checked"] is False and st["language_checkbox_checked"] is False and st["task_changelanguage"] is False
        assert flow.ready_summary()["mode"] == "upgrade" and flow.ready_summary()["shortcut"] == "start" and flow.ready_summary()["language"] == "keep"
        flow.set_desktop_checkbox(True); flow.set_language_checkbox(True)
        st = flow.checkbox_state()
        assert st["desktop_checkbox_checked"] is True and st["task_desktopicon"] is True and st["language_checkbox_checked"] is True and st["task_changelanguage"] is True
        summ = flow.ready_summary()
        assert summ["desktop"] is True and summ["shortcut"] == "start+desktop" and summ["language"] == "change" and summ["target"] == normalize_destination(existing)
        flow.select_destination(fresh)
        assert flow.enter_tasks_page() is False
        st = flow.checkbox_state()
        assert st["language_checkbox_visible"] is False and st["language_checkbox_enabled"] is False and st["language_checkbox_checked"] is False and st["task_changelanguage"] is False
        assert st["desktop_checkbox_checked"] is True and st["task_desktopicon"] is True
        summ = flow.ready_summary()
        assert summ["mode"] == "fresh" and summ["desktop"] is True and summ["language"] == "fresh" and summ["target"] == normalize_destination(fresh)
        flow.set_language_checkbox(True)
        assert flow.task_selected("changelanguage") is False and flow.checkbox_state()["language_checkbox_checked"] is False
        flow.select_destination(existing)
        assert flow.enter_tasks_page() is False and flow.checkbox_state()["language_checkbox_checked"] is False
        assert flow.ready_summary()["mode"] == "upgrade" and flow.ready_summary()["language"] == "keep"
        flow.set_language_checkbox(True)
        assert flow.ready_summary()["language"] == "change"
        flow.select_destination(existing2)
        assert flow.enter_tasks_page() is False and flow.task_selected("changelanguage") is False
        assert flow.ready_summary()["language"] == "keep"
        flow.select_destination(existing); flow.enter_tasks_page(); flow.set_language_checkbox(True); flow.select_destination(existing)
        assert flow.enter_tasks_page() is True and flow.task_selected("changelanguage") is True
        flow.ss_install(); flow.copy_payload(); flow.ss_post_install()
        assert flow.writes == ["language_override.txt"] and (data / "language_override.txt").read_text(encoding="utf-8").strip() == "en-US"
        fresh_silent = InstallerFlow(td / "fresh_s", td / "data_fs", "chinesesimplified", False, "en-US", silent=True)
        fresh_silent.apply_silent_tasks(["changelanguage", "desktopicon"])
        fresh_silent.ss_install(); fresh_silent.copy_payload(); fresh_silent.ss_post_install()
        assert fresh_silent.writes == ["install_language.txt"] and not (td / "data_fs" / "language_override.txt").exists()
        up_silent = InstallerFlow(existing2, td / "data_us", "english", False, "zh-CN", silent=True)
        up_silent.apply_silent_tasks([])
        up_silent.ss_install(); up_silent.copy_payload(); up_silent.ss_post_install()
        assert up_silent.writes == []
        up_silent2 = InstallerFlow(existing2, td / "data_us2", "english", False, "zh-CN", silent=True)
        up_silent2.apply_silent_tasks(["changelanguage"])
        up_silent2.ss_install(); up_silent2.copy_payload(); up_silent2.ss_post_install()
        assert up_silent2.writes == ["language_override.txt"] and not (td / "data_us2" / "install_language.txt").exists()
        return {"checkbox_task_summary_consistent": True, "fresh_dest_clears_language": True, "upgrade_dest_keeps_desktop": True, "cross_upgrade_change_clears_language": True, "silent_fresh_ignores_language_task": True, "silent_upgrade_explicit_override": True}


def test_options_layout_dpi_safe_margins():
    """ZH: 原生复选框布局在 100–250% DPI 下左右安全边距相等且 >0、高度按 DPI、说明/分组/复选框不重叠不越界；重复计算稳定，极端文案回退短提示/紧凑。 EN: Native checkbox layout at 100–250% DPI keeps equal >0 safe side margins, DPI-scaled height, no note/group/checkbox overlap or overflow; repeated computation is stable and extreme copy falls back to short/compact."""
    msgs = _messages()
    scales = (1.0, 1.25, 1.5, 1.75, 2.0, 2.25, 2.5)
    rows = []
    for lang in ("zh", "en"):
        c = msgs[lang]
        for upgrade in (False, True):
            text = c["OptionsUpgradeNote"] if upgrade else (c["LanguageAppNote"] + " " + c["OptionsDesktopNote"])
            for scale in scales:
                flow = InstallerFlow(Path("C:\\x"), Path("C:\\y"))
                lay = flow.options_page_layout(text, upgrade=upgrade, short_note=c["OptionsShortNote"], font_scale=scale)
                n = lay["note_rect"]; g = lay["group_rect"]; d = lay["desktop_rect"]; l = lay["language_rect"]
                assert lay["parent_width"] == round(417 * scale) and lay["parent_height"] == round(237 * scale)
                assert lay["left_margin"] == lay["right_margin"] == round(4 * scale) > 0
                assert d["x"] == lay["left_margin"] and d["x"] + d["w"] == lay["parent_width"] - lay["right_margin"]
                assert d["h"] == lay["checkbox_height"] == round(17 * scale)
                assert n["y"] + n["h"] <= (g["y"] if lay["group_visible"] else d["y"])
                if lay["group_visible"]:
                    assert g["y"] + g["h"] <= d["y"] and g["x"] == lay["left_margin"]
                if upgrade:
                    assert l is not None and l["y"] >= d["y"] + d["h"] and l["h"] == d["h"] and l["x"] == lay["left_margin"]
                    assert l["y"] + l["h"] + round(8 * scale) <= lay["parent_height"]
                else:
                    assert l is None and d["y"] + d["h"] + round(8 * scale) <= lay["parent_height"]
                assert lay["overflow"] is False and lay["fallback_used"] is False, (lang, upgrade, scale, lay)
                rows.append({"lang": lang, "upgrade": upgrade, "scale": scale, "left": lay["left_margin"], "right": lay["right_margin"], "check_h": lay["checkbox_height"], "bottom_margin": lay["bottom_margin"]})
        fresh_text = c["LanguageAppNote"] + " " + c["OptionsDesktopNote"]
        flow = InstallerFlow(Path("C:\\x"), Path("C:\\y"))
        a = flow.options_page_layout(fresh_text, upgrade=False, short_note=c["OptionsShortNote"], font_scale=1.5)
        b = flow.options_page_layout(fresh_text, upgrade=False, short_note=c["OptionsShortNote"], font_scale=1.5)
        u = flow.options_page_layout(c["OptionsUpgradeNote"], upgrade=True, short_note=c["OptionsShortNote"], font_scale=1.5)
        back = flow.options_page_layout(fresh_text, upgrade=False, short_note=c["OptionsShortNote"], font_scale=1.5)
        assert a == b == back and u["language_rect"] is not None and a["language_rect"] is None
        long_text = "很长的安装说明文本" * 100
        fallback = flow.options_page_layout(long_text, upgrade=True, short_note=c["OptionsShortNote"], font_scale=1.0)
        assert fallback["fallback_used"] is True and fallback["overflow"] is False
        compact = flow.options_page_layout(long_text, upgrade=True, short_note="很长" * 500, font_scale=1.0)
        assert compact["compact_used"] is True and compact["group_visible"] is False
    return {"rows": len(rows), "scales": list(scales), "left_equals_right": True, "no_overlap": True, "non_cumulative": True, "fallback": True, "compact": True}


def test_freeze_at_ssinstall_and_no_postcopy_reprobe():
    """ZH: 新装/升级身份只在 ssInstall 按最终目录冻结；复制后即使新 EXE 出现也不改变身份；ssPostInstall 无冻结状态直接报错；复制后不再探测。 EN: Fresh/upgrade identity freezes only at ssInstall from the final folder; the new EXE never changes it after copy; ssPostInstall raises without frozen state and performs no post-copy probe."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0)
        fresh = td / "fresh"; fdata = td / "fdata"
        f = InstallerFlow(fresh, fdata, "chinesesimplified", False, "en-US")
        f.initialize_wizard(); f.enter_tasks_page()
        assert directory_has_installation(fresh) is False
        f.ss_install()
        assert f.frozen_upgrade is False and f.upgrade_state_frozen is True
        probes_before = list(f.probe_events)
        f.copy_payload()
        assert directory_has_installation(fresh) is True and f.frozen_upgrade is False
        f.ss_post_install()
        assert f.probe_events == probes_before and f.writes == ["install_language.txt"] and f.completed
        existing, edata = _existing(td, "existing")
        e = InstallerFlow(existing, edata, "english", False, "en-US")
        e.initialize_wizard(); e.enter_tasks_page(); e.ss_install(); e.copy_payload()
        assert e.frozen_upgrade is True
        e.ss_post_install()
        assert e.writes == [] and e.completed
        missing = InstallerFlow(td / "never", td / "neverdata", "english", False, "en-US")
        raised = ""
        try:
            missing.ss_post_install()
        except RuntimeError as exc:
            raised = type(exc).__name__
        assert raised == "RuntimeError" and missing.writes == []
        empty = InstallerFlow("", td / "emptydata")
        empty.initialize_wizard(); empty.enter_tasks_page()
        assert empty.probe_events[-1][1] in ("", ".") and directory_has_installation("") is False
        return {"fresh_frozen_false": True, "fresh_exe_after_copy": True, "upgrade_frozen_true": True, "postcopy_probe_count": 0, "missing_freeze_raises": True, "empty_dest_not_cwd": True}


def test_new_protocol_exit_declined_stuck_and_stale_ack():
    """ZH: 新协议实例：先写 waiting，再写 exiting 后 RM 确认退出；declined 立即中止且不走旧版关闭；exiting 后 45s 未退超时且不回退；旧/错 nonce ack 被忽略并清理文件。 EN: New-protocol instance: writes waiting then exiting, and only continues after RM confirms exit; declined aborts immediately without legacy close; an exiting ack that never exits times out at 45s without legacy fallback; stale/wrong-nonce ack is ignored and files are cleaned."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); app, data = _existing(td, "app")
        inst = RunningInstance(pid=4321, app_dir=app, version="1.4.0", protocol="new", response="exiting")
        flow = InstallerFlow(app, data, "english", False, "zh-CN", instances=[inst])
        (data / CLOSE_ACK_NAME).write_text(json.dumps(build_close_ack(app, 999, "stale-nonce", "declined", "recording")), encoding="utf-8")
        (data / CLOSE_REQUEST_NAME).write_text("stale request", encoding="utf-8")
        result = flow.prepare_to_install(consent=True)
        assert result["ok"] is True and result["result"] == "exited" and inst.running is False
        assert result["consent_asked"] is False and result["legacy_close_used"] is False
        trace = flow.close_trace; req = trace["request_doc"]; ack = trace["ack_doc"]
        assert req["schema"] == 1 and req["kind"] == CLOSE_KIND_REQUEST and req["target_app_dir"] == normalize_destination(app)
        assert req["pid"] == 4321 and req["pids"] == [4321] and len(req["nonce"]) >= 16 and req["requested_utc"].endswith("Z")
        assert ack["kind"] == CLOSE_KIND_ACK and ack["nonce"] == req["nonce"] and ack["status"] == "exiting" and ack["reason"] == ""
        assert ack_matches(parse_close_ack(trace["ack_text"]), req["nonce"], app, req["requested_utc"], [4321])
        att = trace["attempts"][0]
        assert "waiting" in att["seen_statuses"] and "exiting" in att["seen_statuses"] and att["ack_sources"] == ["per-pid"]
        assert not (data / CLOSE_REQUEST_NAME).exists() and not (data / CLOSE_ACK_NAME).exists() and not ack_pid_path(data, 4321).exists()
        assert any("prepare_install running=1" in e for e in flow.close_events) and any("close_request written" in e for e in flow.close_events)
        assert any("close_ack status=waiting" in e for e in flow.close_events) and any("close_ack status=exiting" in e for e in flow.close_events) and any("close_wait result=exited" in e for e in flow.close_events)
        assert not any("legacy_close requested" in e for e in flow.close_events) and not any("close_consent" in e for e in flow.close_events)
        flow.ss_install(); flow.copy_payload(); flow.ss_post_install()
        assert flow.frozen_upgrade is True and flow.writes == [] and flow.completed
        app2, data2 = _existing(td, "app2")
        inst2 = RunningInstance(pid=5002, app_dir=app2, version="1.4.0", protocol="new", response="declined", reason="recording")
        flow2 = InstallerFlow(app2, data2, "english", False, "zh-CN", instances=[inst2])
        r2 = flow2.prepare_to_install(consent=True)
        assert r2["ok"] is False and r2["result"] == "declined" and inst2.running is True and r2["legacy_close_used"] is False
        assert r2["ack"]["status"] == "declined" and r2["ack"]["reason"] == "recording"
        assert not (data2 / CLOSE_REQUEST_NAME).exists() and not (data2 / CLOSE_ACK_NAME).exists() and not ack_pid_path(data2, 5002).exists()
        assert any("close_ack status=declined" in e for e in flow2.close_events)
        for action in (flow2.ss_install, flow2.copy_payload):
            raised = ""
            try:
                action()
            except RuntimeError:
                raised = "RuntimeError"
            assert raised == "RuntimeError"
        assert (app2 / "ArrayReader.exe").read_bytes() == b"MZ old" and flow2.frozen_upgrade is None
        app3, data3 = _existing(td, "app3")
        inst3 = RunningInstance(pid=6003, app_dir=app3, version="1.4.0", protocol="new", response="exiting", final_delay_ticks=4, stuck_after_ack=True)
        flow3 = InstallerFlow(app3, data3, "english", False, "zh-CN", instances=[inst3])
        r3 = flow3.prepare_to_install(consent=True)
        assert r3["ok"] is False and r3["result"] == "timeout" and r3["retry_prompt"] is True and inst3.running is True and r3["legacy_close_used"] is False
        assert r3["ticks"] == 180 and any("close_wait result=timeout" in e for e in flow3.close_events) and not any("legacy_close requested" in e for e in flow3.close_events)
        assert not (data3 / CLOSE_REQUEST_NAME).exists() and not (data3 / CLOSE_ACK_NAME).exists() and not ack_pid_path(data3, 6003).exists()
        return {"exiting_verified": True, "request_schema": req, "ack_schema": ack, "declined_aborts": True, "stuck_timeout_no_legacy": True, "stale_ack_ignored": True}

def test_legacy_interactive_silent_consent_and_other_dirs():
    """ZH: 旧版：交互先提醒保存/允许取消，同意后仅非强制 RmShutdown；拒绝/超时中止不复制；静默直接失败不关闭旧版；其他安装目录实例不受影响。 EN: Legacy: interactive mode warns to save and allows cancel, then uses only non-forced RmShutdown after consent; refusal/timeout aborts without copy; silent mode fails without closing legacy; other install-folder instances are untouched."""
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); app, data = _existing(td, "legacy_app"); other_app, _ = _existing(td, "portable_app")
        inst = RunningInstance(pid=7001, app_dir=app, protocol="legacy", closes_on_legacy=True)
        other = RunningInstance(pid=7999, app_dir=other_app, protocol="legacy", closes_on_legacy=True)
        flow = InstallerFlow(app, data, "english", False, "zh-CN", instances=[inst, other])
        r = flow.prepare_to_install(consent=True)
        assert r["ok"] is True and r["result"] == "legacy_exited" and r["consent_asked"] is True and r["legacy_close_used"] is True
        assert inst.running is False and other.running is True
        assert flow.close_trace["matched_pids"] == [7001] and flow.close_trace["other_instances_running"] == [7999]
        assert flow.close_trace["ack_doc"] is None and any("legacy_close requested" in e for e in flow.close_events) and any("legacy_close result=exited" in e for e in flow.close_events)
        flow.ss_install(); flow.copy_payload(); flow.ss_post_install()
        assert flow.frozen_upgrade is True and flow.completed and (app / "ArrayReader.exe").read_bytes() != b"MZ old"
        app2, data2 = _existing(td, "legacy_refuse")
        inst2 = RunningInstance(pid=7002, app_dir=app2, protocol="legacy", closes_on_legacy=False)
        flow2 = InstallerFlow(app2, data2, "english", False, "zh-CN", instances=[inst2])
        r2 = flow2.prepare_to_install(consent=True)
        assert r2["ok"] is False and r2["result"] == "legacy_timeout" and r2["retry_prompt"] is True and inst2.running is True and r2["legacy_close_used"] is True
        assert any("legacy_close result=timeout" in e for e in flow2.close_events)
        app3, data3 = _existing(td, "legacy_cancel")
        inst3 = RunningInstance(pid=7003, app_dir=app3, protocol="legacy", closes_on_legacy=True)
        flow3 = InstallerFlow(app3, data3, "english", False, "zh-CN", instances=[inst3])
        r3 = flow3.prepare_to_install(consent=False)
        assert r3["ok"] is False and r3["result"] == "cancelled_by_user" and r3["consent_asked"] is True and r3["legacy_close_used"] is False and inst3.running is True
        assert not (data3 / CLOSE_REQUEST_NAME).exists() and not (data3 / CLOSE_ACK_NAME).exists()
        assert any("close_consent ok=0" in e for e in flow3.close_events) and not any("legacy_close requested" in e for e in flow3.close_events)
        app4, data4 = _existing(td, "legacy_silent")
        inst4 = RunningInstance(pid=7004, app_dir=app4, protocol="legacy", closes_on_legacy=True)
        flow4 = InstallerFlow(app4, data4, "english", False, "zh-CN", silent=True, instances=[inst4])
        r4 = flow4.prepare_to_install()
        assert r4["ok"] is False and r4["result"] == "silent_legacy_blocked" and r4["consent_asked"] is False and r4["legacy_close_used"] is False and inst4.running is True
        assert not (data4 / CLOSE_REQUEST_NAME).exists() and not (data4 / CLOSE_ACK_NAME).exists()
        assert any("silent_legacy_blocked" in e for e in flow4.close_events) and not any("legacy_close requested" in e for e in flow4.close_events)
        app5, data5 = _existing(td, "new_silent")
        inst5 = RunningInstance(pid=7005, app_dir=app5, protocol="new", response="exiting")
        flow5 = InstallerFlow(app5, data5, "english", False, "zh-CN", silent=True, instances=[inst5])
        r5 = flow5.prepare_to_install()
        assert r5["ok"] is True and r5["result"] == "exited" and r5["consent_asked"] is False and inst5.running is False
        app6, data6 = _existing(td, "new_silent_declined")
        inst6 = RunningInstance(pid=7006, app_dir=app6, protocol="new", response="declined", reason="device_busy")
        flow6 = InstallerFlow(app6, data6, "english", False, "zh-CN", silent=True, instances=[inst6])
        r6 = flow6.prepare_to_install()
        assert r6["ok"] is False and r6["result"] == "declined" and inst6.running is True and not any("legacy_close requested" in e for e in flow6.close_events)
        app7, data7 = _existing(td, "case_dir")
        inst7 = RunningInstance(pid=7007, app_dir=Path(str(app7).upper() + "\\"), protocol="new", response="exiting")
        flow7 = InstallerFlow(app7, data7, "english", False, "zh-CN", instances=[inst7])
        r7 = flow7.prepare_to_install(consent=True)
        assert r7["ok"] is True and r7["result"] == "exited" and flow7.close_trace["request_doc"]["target_app_dir"] == normalize_destination(app7)
        return {"legacy_consent": True, "legacy_close_nonforced": True, "legacy_refuse": True, "consent_cancel_no_close": True, "silent_legacy_blocked": True, "silent_new_exit": True, "silent_declined_aborts": True, "other_dir_untouched": True, "case_insensitive_match": True}


def test_protocol_alignment_with_update_handoff():
    """ZH: 复修01 协议自检：request/ack 字段、waiting/exiting/declined、per-PID 路径、严格 nonce/目录/PID/时间/reason 校验；若 update_handoff.py 已切到 waiting/per-PID 则核对常量，否则记录 pending（app 侧由主 Agent 负责）。 EN: Rework01 protocol self-check: request/ack fields, waiting/exiting/declined, per-PID path, strict nonce/folder/PID/time/reason validation; if update_handoff.py has switched to waiting/per-PID, check constants, otherwise record pending (app side owned by the main agent)."""
    from arrayreader import update_handoff as UH
    with tempfile.TemporaryDirectory() as t0:
        td = Path(t0); app, data = _existing(td, "handoff")
        pid = 4242; nonce = "ui01-test-nonce-123456"
        req = build_close_request(app, [pid], nonce, requested_utc=utc_now_iso())
        assert req["schema"] == 1 and req["kind"] == CLOSE_KIND_REQUEST and req["target_app_dir"] == normalize_destination(app) and req["pid"] == pid and req["pids"] == [pid]
        assert ack_pid_path(data, pid).name == "update_close_ack.4242.json"
        assert CLOSE_ACK_STATUSES == ("waiting", "exiting", "declined")
        for status, reason in (("waiting", ""), ("exiting", ""), ("declined", "recording")):
            ack = build_close_ack(app, pid, nonce, status, reason)
            assert ack_matches(ack, nonce, app, req["requested_utc"], [pid])
            assert ack_matches(parse_close_ack(json.dumps(ack)), nonce, app, req["requested_utc"], [pid])
        base = build_close_ack(app, pid, nonce, "exiting")
        bad_cases = [
            (dict(base, nonce="wrong"), "wrong nonce"), (dict(base, target_app_dir=str(td / "other")), "wrong dir"),
            (dict(base, pid=9999), "wrong pid"), (dict(base, kind="x"), "wrong kind"), (dict(base, schema=2), "wrong schema"),
            (dict(base, status="bogus"), "wrong status"), (dict(base, status="waiting", reason="recording"), "waiting reason"),
            (dict(base, status="declined", reason=""), "declined missing reason"), (dict(base, status="declined", reason="bogus"), "declined bad reason"),
            (dict(base, acked_utc="2020-01-01T00:00:00Z"), "acked before request"), (dict(base, acked_utc="2020-01-01"), "bad utc"),
        ]
        for doc, label in bad_cases:
            assert not ack_matches(doc, nonce, app, req["requested_utc"], [pid]), label
        for reason in CLOSE_DECLINE_REASONS:
            assert ack_matches(build_close_ack(app, pid, nonce, "declined", reason), nonce, app, req["requested_utc"], [pid]), reason
        app_statuses = tuple(getattr(UH, "CLOSE_ACK_STATUSES", ()))
        app_new = "waiting" in app_statuses
        if app_new:
            assert app_statuses == CLOSE_ACK_STATUSES and getattr(UH, "CLOSE_ACK_NAME", "") == CLOSE_ACK_NAME and getattr(UH, "CLOSE_REQUEST_KIND", "") == CLOSE_KIND_REQUEST
        return {"protocol_self_check": True, "statuses": list(CLOSE_ACK_STATUSES), "decline_reasons": list(CLOSE_DECLINE_REASONS), "bad_cases": [b[1] for b in bad_cases], "app_side_new_protocol": app_new, "note": "app-side waiting/per-PID implemented by main agent; pending tolerated here"}

def main():
    """ZH: 运行全部反馈01 状态/协议用例并写结果 JSON。 EN: Run every feedback-01 state/protocol case and write the result JSON."""
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("pure_probe_rejects_empty_relative_and_cwd", test_pure_probe_rejects_empty_relative_and_cwd),
                     ("no_early_wizard_probe_and_welcome_always", test_no_early_wizard_probe_and_welcome_always),
                     ("tasks_checkbox_summary_back_and_silent_consistency", test_tasks_checkbox_summary_back_and_silent_consistency),
                     ("options_layout_dpi_safe_margins", test_options_layout_dpi_safe_margins),
                     ("freeze_at_ssinstall_and_no_postcopy_reprobe", test_freeze_at_ssinstall_and_no_postcopy_reprobe),
                     ("new_protocol_exit_declined_stuck_and_stale_ack", test_new_protocol_exit_declined_stuck_and_stale_ack),
                     ("legacy_interactive_silent_consent_and_other_dirs", test_legacy_interactive_silent_consent_and_other_dirs),
                     ("protocol_alignment_with_update_handoff", test_protocol_alignment_with_update_handoff)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "Python 状态模型压缩了等待时间并模拟实例协议；未运行安装器、未操作真实用户实例；原生 Restart Manager/窗口/协议时序待候选机验收。"}
    (OUT / "feedback01_installer_state_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())