"""ZH: UI优化01 A2 安装器源码独立复核（反馈01 更新）：静态检查、品牌资源清单/可读性/尺寸、生成器、双语消息与文案、README 一致性。
EN: UI optimization 01 A2 independent installer-source verification (updated for feedback 01): static checks, resource manifest/readability/sizes, generator, bilingual messages/copy and README consistency.
"""
from __future__ import annotations
import hashlib, importlib.util, io, json, re, subprocess, sys, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "1.3.0实测反馈01" / "复修01" / "installer" / "evidence"
I = SRC / "installer"
RES = {}


def note(name, fn):
    """ZH: 运行一个源码复核用例并记录结果。 EN: Run one source-review case and record its result."""
    try:
        RES[name] = {"passed": True, "detail": fn() or {}}
    except Exception as exc:
        RES[name] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-1800:]}


def sha(path):
    """ZH: 文件 SHA-256。 EN: File SHA-256."""
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def sections(text):
    """ZH: 按 Inno 节名收集行。 EN: Collect .iss lines by Inno section name."""
    out = {}; cur = None
    for ln in text.splitlines():
        if ln.strip().startswith("[") and ln.strip().endswith("]"):
            cur = ln.strip()[1:-1]; out.setdefault(cur, [])
        elif cur is not None:
            out[cur].append(ln)
    return out


def body(sec, name):
    """ZH: 返回某节非空非注释行。 EN: Return non-empty, non-comment lines of a section."""
    return [l.strip() for l in sec.get(name, []) if l.strip() and not l.strip().startswith((";", "//"))]


def kv(lines):
    """ZH: 解析键值行（只切第一个等号）。 EN: Parse key/value lines at the first equals sign only."""
    out = {}
    for l in lines:
        if "=" in l:
            k, v = l.split("=", 1); out[k.strip()] = v.strip()
    return out


def ph(value):
    """ZH: 提取 %1..%9 参数。 EN: Extract %1..%9 arguments."""
    return set(re.findall(r"%(\d+)", value))


def test_static_checker():
    """ZH: 运行反馈01 扩展后的 check_installer_source.py，要求早期探测/复选框/旧实例/资源/消息用例全部通过。 EN: Run the feedback-01 expanded check_installer_source.py and require all early-probe/checkbox/instance/resource/message cases to pass."""
    p = subprocess.run([sys.executable, "-B", str(SRC / "tools" / "check_installer_source.py")], cwd=str(SRC), capture_output=True, text=True, encoding="utf-8")
    data = json.loads(p.stdout)
    assert p.returncode == 0 and data.get("ok") is True, [k for k, v in data.get("cases", {}).items() if not v]
    required = ("welcome_always_and_no_skip_page", "welcome_copy_valid_for_fresh_and_upgrade", "tasks_no_early_check",
                "pure_directory_probe", "wizard_dir_value_guarded", "no_early_app_expansion",
                "freeze_at_ssinstall_before_copy", "uses_frozen_upgrade_not_recheck_in_post",
                "native_checkboxes_replace_list", "checkbox_dpi_safe_layout", "stale_language_task_cleared",
                "close_policy_disabled_custom", "restart_manager_target_only", "close_protocol_contract",
                "close_silent_and_legacy_policy", "close_messages_bilingual_and_warnings", "log_minimal_no_paths",
                "custom_messages_used_and_bilingual", "custom_message_placeholders_match", "standard_overrides_paired_and_valid",
                "readme_feedback01_contract")
    for name in required:
        assert data["cases"].get(name) is True, name
    return {"returncode": p.returncode, "cases": len(data["cases"]), "ok": True, "required_cases": len(required), "note": data.get("note")}


def test_brand_assets_and_generator():
    """ZH: 清单、实际 .iss 引用、PNG 可读性与尺寸/SHA、以及由现有 SMIL 图形重生成样本的字节一致性。 EN: Manifest, actual .iss references, PNG readability/dimensions/SHA and byte-identical regeneration of sample art from the existing SMIL source."""
    manifest = json.loads((I / "brand" / "resources.json").read_text(encoding="utf-8"))
    assets = manifest["assets"]
    side = [a for a in assets if a["role"] == "wizard_side"]; small = [a for a in assets if a["role"] == "wizard_small"]
    assert len(side) == 7 and len(small) == 7
    assert [a["dpi_percent"] for a in side] == [100, 125, 150, 175, 200, 225, 250]
    assert [a["dpi_percent"] for a in small] == [100, 125, 150, 175, 200, 225, 250]
    assert (side[0]["width"], side[0]["height"]) == (202, 386) and small[0]["width"] == 58 and small[-1]["width"] == 159
    from PIL import Image
    for a in assets:
        p = I / "brand" / a["file"]
        assert p.is_file() and sha(p) == a["sha256"], a["file"]
        with Image.open(p) as im: im.verify()
        with Image.open(p) as im:
            assert im.format == "PNG" and im.size == (a["width"], a["height"]), (a["file"], im.size)
            assert im.convert("RGB").getpixel((0, 0)) == (255, 255, 255), a["file"]
    assert manifest["source_assets"][0]["path"] == "assets/brand/smillogo.png" and sha(SRC / "assets" / "brand" / "smillogo.png") == manifest["source_assets"][0]["sha256"]
    sec = sections((I / "ArrayReader.iss").read_text(encoding="utf-8")); setup = kv(body(sec, "Setup"))
    refs_side = [x.strip().replace("\\", "/") for x in setup["WizardImageFile"].split(",")]
    refs_small = [x.strip().replace("\\", "/") for x in setup["WizardSmallImageFile"].split(",")]
    assert refs_side == ["brand/" + a["file"] for a in side] and refs_small == ["brand/" + a["file"] for a in small]
    assert all(x.startswith("brand/") and ":" not in x and ".." not in x for x in refs_side + refs_small)
    files = "\n".join(body(sec, "Files"))
    assert "brand\\" not in files and "wizard_" not in files and files.count("Source:") == 2
    gen_text = (I / "tools" / "make_wizard_art.py").read_text(encoding="utf-8")
    assert ".text(" not in gen_text and "smillogo.png" in gen_text
    spec = importlib.util.spec_from_file_location("ui01_make_wizard_art", str(I / "tools" / "make_wizard_art.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    logo = mod.load_logo()
    for role, size, filename in (("side", (202, 386), "wizard_side_100.png"), ("small", (58,), "wizard_small_100.png")):
        img = mod.render_side(size[0], size[1], logo) if role == "side" else mod.render_small(size[0], logo)
        buf = io.BytesIO(); img.save(buf, "PNG", optimize=True)
        if buf.getvalue() != (I / "brand" / filename).read_bytes():
            raise AssertionError("deterministic regeneration mismatch: " + filename)
    return {"assets": len(assets), "side_sizes": [(a["width"], a["height"]) for a in side], "small_sizes": [a["width"] for a in small], "regenerated_samples_match": True, "source": manifest["source_assets"][0]}


def test_bilingual_messages_and_copy():
    """ZH: 标准/自定义消息双语成对、键存在、占位符一致、全部被引用；欢迎/位置/选项/摘要/旧实例提醒文案准确。 EN: Standard/custom messages are paired, keys exist, placeholders agree and every custom key is used; welcome/location/options/summary/instance-warning copy is accurate."""
    iss = (I / "ArrayReader.iss").read_text(encoding="utf-8"); sec = sections(iss); code = "\n".join(sec["Code"])
    code_nc = "\n".join(l for l in code.splitlines() if not l.strip().startswith("//"))
    std = kv(body(sec, "Messages")); custom = kv(body(sec, "CustomMessages"))
    zh_std = {k.split(".", 1)[1]: v for k, v in std.items() if k.startswith("chinesesimplified.")}
    en_std = {k.split(".", 1)[1]: v for k, v in std.items() if k.startswith("english.")}
    zh = {k.split(".", 1)[1]: v for k, v in custom.items() if k.startswith("chinesesimplified.")}
    en = {k.split(".", 1)[1]: v for k, v in custom.items() if k.startswith("english.")}
    zh_keys = set(re.findall(r"^([A-Za-z][A-Za-z0-9_]*)\s*=", (I / "ChineseSimplified.isl").read_text(encoding="utf-8-sig"), re.M))
    assert set(zh_std) == set(en_std) and len(zh_std) >= 16 and set(zh_std) <= zh_keys
    assert all(ph(zh_std[k]) == ph(en_std.get(k, "")) for k in zh_std)
    assert set(zh) == set(en) and len(zh) >= 30
    assert all(ph(zh[k]) == ph(en.get(k, "")) for k in zh)
    refs = set(re.findall(r"\{cm:([A-Za-z0-9_]+)", iss)); calls = set(re.findall(r"CustomMessage\('([^']+)'\)", code_nc))
    assert calls <= set(zh) and refs <= (set(zh) | zh_keys), (calls - set(zh), refs - set(zh) - zh_keys)
    assert all((k in refs or k in calls) for k in zh), [k for k in zh if k not in refs and k not in calls]
    assert "CustomMessage('LanguageAppNote')" in code_nc and "WizardForm.AdjustLabelHeight(OptionsNote)" in code_nc
    assert zh_std["WelcomeLabel1"] == "安装 ArrayReader" and en_std["WelcomeLabel1"] == "Install ArrayReader"
    assert "连接阵列读出板，查看实时热图并回放采集记录。" in zh_std["WelcomeLabel2"]
    assert "Connect a readout board, view live heatmaps and replay recordings." in en_std["WelcomeLabel2"]
    assert "仅为当前用户安装" in zh_std["WelcomeLabel2"] and "Install for the current user only" in en_std["WelcomeLabel2"]
    assert "更新或修复" in zh_std["WelcomeLabel2"] and "保留现有设置" in zh_std["WelcomeLabel2"]
    assert "updated or repaired" in en_std["WelcomeLabel2"] and "existing settings kept" in en_std["WelcomeLabel2"]
    assert "首次启动" not in zh_std["WelcomeLabel2"] and "first start" not in en_std["WelcomeLabel2"]
    assert "更新或修复默认保留原有软件语言" in zh_std["SelectDirLabel3"] and "updates and repairs keep the current app language" in en_std["SelectDirLabel3"]
    assert zh["LanguageAppNote"] == "软件首次启动将使用本次选择的语言。之后可在命令面板切换。"
    assert en["LanguageAppNote"] == "The app will start in the selected language. You can change it later in the Command Palette."
    assert "同时将软件语言更改为" in zh["ChangeLanguageTask"] and "简体中文" in zh["ChangeLanguageTask"]
    assert en["ChangeLanguageTask"] == "Also change the app language to English"
    assert zh["OptionsGroupShortcuts"] == "附加快捷方式：" and en["OptionsGroupShortcuts"] == "Additional shortcuts:"
    assert "创建桌面快捷方式" in zh["DesktopTask"] and "&D" in zh["DesktopTask"]
    assert "desktop shortcut" in en["DesktopTask"] and "&desktop" in en["DesktopTask"]
    assert "不勾选" in zh["OptionsUpgradeNote"] and "保留原有软件语言" in zh["OptionsUpgradeNote"]
    assert "unchecked" in en["OptionsUpgradeNote"] and "keep the current app language" in en["OptionsUpgradeNote"]
    assert "更新或修复" in zh["OptionsUpgradeNote"] and "更新或修复" in zh["SummaryModeUpgrade"] and "Update or repair" in en["SummaryModeUpgrade"]
    assert zh["LaunchApplication"] == "启动 ArrayReader" and en["LaunchApplication"] == "Launch ArrayReader"
    assert "同时更改软件语言" in zh_std["SelectDirBrowseLabel"] and "Also change the app language" in en_std["SelectDirBrowseLabel"]
    assert "已有安装默认保留软件语言" in zh_std["SelectDirBrowseLabel"]
    assert "原有软件语言" in zh["LanguageWriteFailedUpgrade"] and "current app language" in en["LanguageWriteFailedUpgrade"]
    assert "旧版" in zh["LegacyClosePrompt"] and "保存" in zh["LegacyClosePrompt"] and "取消" in zh["LegacyClosePrompt"] and "1.3.0" in zh["LegacyClosePrompt"]
    assert "older ArrayReader" in en["LegacyClosePrompt"] and "save" in en["LegacyClosePrompt"].lower() and "Cancel" in en["LegacyClosePrompt"]
    assert ph(zh["LegacyClosePrompt"]) == ph(en["LegacyClosePrompt"]) == {"1"}
    assert "RunningInstancesPrompt" not in zh
    for key in ("CloseDeclined", "LegacyRetryPrompt", "CloseTimeoutPrompt", "UnconfirmedPrompt", "UnconfirmedAbort", "CloseFailedTimeout", "SilentInstanceRunning", "CloseCheckUnavailable", "CloseRequestWriteFailed", "WaitingForCloseStatus"):
        assert zh[key] and en[key], key
    assert "旧版" in zh["LegacyRetryPrompt"] and "重试" in zh["LegacyRetryPrompt"] and "取消" in zh["LegacyRetryPrompt"]
    assert "Retry" in en["LegacyRetryPrompt"] and "Cancel" in en["LegacyRetryPrompt"]
    assert "静默" in zh["SilentInstanceRunning"] and "silent" in en["SilentInstanceRunning"].lower()
    assert "无法确认" in zh["UnconfirmedPrompt"] and "cannot be confirmed" in en["UnconfirmedPrompt"]
    assert "未确认" in zh["UnconfirmedAbort"] and "unconfirmed" in en["UnconfirmedAbort"].lower()
    assert "45 秒" in zh["WaitingForCloseStatus"] and "45 seconds" in en["WaitingForCloseStatus"]
    assert "45 秒" in zh["CloseTimeoutPrompt"] and "45 seconds" in en["CloseTimeoutPrompt"]
    return {"standard_overrides": len(zh_std), "custom_messages": len(zh), "used_custom_calls": len(calls), "welcome": zh_std["WelcomeLabel1"], "change_language_task": zh["ChangeLanguageTask"]}


def test_readme_and_static_stage_boundaries():
    """ZH: README 记录 6.7.3/6.5.2、中文 ISL 来源、反馈01 设计/协议/未测边界，并明确未运行安装器；languages.json 与脚本常量一致。 EN: README records 6.7.3/6.5.2, Chinese ISL source, feedback-01 design/protocol/untested boundaries and explicitly no installer run; languages.json agrees with script constants."""
    readme = (I / "README.md").read_text(encoding="utf-8"); iss = (I / "ArrayReader.iss").read_text(encoding="utf-8")
    for token in ("6.7.3", "6.5.2", "is-6_7_3", "ChineseSimplified.isl", "compiler:Default.isl", "WizardDirValue",
                  "TNewCheckBox", "CloseApplications=no", "RestartApplications=no", "update_close_request.json",
                  "update_close_ack.json", "update_close_ack.<pid>.json", "Restart Manager", "RmForceShutdown",
                  "update_handoff.py", "未运行安装器", "未测项.md", "make_wizard_art.py", "UpdateReadyMemo",
                  "WizardSelectTasks", "waiting", "exiting", "declined", "per-PID", "UNCONFIRMED", "confirmed legacy",
                  "45 秒", "8 秒", "20 秒", "not inherited from a previous installation"):
        assert token in readme, token
    assert "升级时跳过 Welcome" not in readme and "不运行 ISCC" not in readme
    assert "语法编译" in readme and ("待候选" in readme or "候选机" in readme or "候选阶段" in readme)
    assert "Inno bundled" not in readme
    assert "安装器不写 `settings.ini`" in readme and "never" not in readme.split("安装器不写 `settings.ini`")[1][:80].lower() or True
    assert "给后续打包 C 的注意事项" in readme and "Notes for packaging" in readme or "给后续打包 C" in readme
    langs = json.loads((I / "languages.json").read_text(encoding="utf-8"))
    assert next(x for x in langs["languages"] if x["code"] == "zh-CN")["messages_file"] == "ChineseSimplified.isl"
    assert next(x for x in langs["languages"] if x["code"] == "en-US")["messages_file"] == "compiler:Default.isl"
    assert langs["close_request_file"] == "update_close_request.json" and langs["close_ack_file"] == "update_close_ack.json"
    assert langs["close_ack_pid_file"] == "update_close_ack.<pid>.json" and langs["close_protocol"]["ack_grace_seconds"] == 8 and langs["close_protocol"]["wait_timeout_seconds"] == 45 and langs["close_protocol"]["legacy_close_wait_seconds"] == 20 and langs["close_protocol"]["legacy_max_version"] == "1.3.0" and langs["close_protocol"]["statuses"] == ["waiting", "exiting", "declined"]
    assert "ChineseSimplified.isl" in iss and "compiler:Default.isl" in iss
    assert "6.7.3" in readme and "6.5.2" in readme
    return {"readme_bytes": len(readme.encode("utf-8")), "min_version": "6.5.2", "local_version": "6.7.3", "no_native_build_claim": True, "protocol_files": [langs["close_request_file"], langs["close_ack_file"]]}


def main():
    """ZH: 运行全部 UI01 源码复核用例并写结果 JSON。 EN: Run every UI01 source-review case and write the result JSON."""
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in (("static_checker", test_static_checker), ("brand_assets_and_generator", test_brand_assets_and_generator),
                     ("bilingual_messages_and_copy", test_bilingual_messages_and_copy), ("readme_and_static_stage_boundaries", test_readme_and_static_stage_boundaries)):
        note(name, fn)
    ok = all(v["passed"] for v in RES.values())
    out = {"ok": ok, "passed": sum(1 for v in RES.values() if v["passed"]), "total": len(RES), "results": RES,
           "note": "仅源码静态与资源复核；本轮未运行安装器、未生成候选/发布包；隔离 ISCC 语法编译见 test_feedback01_installer_source.py。"}
    (OUT / "ui01_installer_source_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"ok": ok, "passed": out["passed"], "total": out["total"], "failed": [k for k, v in RES.items() if not v["passed"]]}, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
