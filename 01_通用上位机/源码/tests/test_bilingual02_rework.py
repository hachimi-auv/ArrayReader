"""ZH: 双语02 返修自测：A01 安装生命周期、A02 参数化校验、A04 主题缺失、A05 动态文本安全。
EN: Bilingual02 rework tests: A01 installer lifecycle, A02 parameter validation, A04 theme resilience, A05 dynamic-text safety.
"""
from __future__ import annotations
import json, os, sys, time, tempfile, shutil, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "双语03" / "host"
sys.path.insert(0, str(SRC)); sys.path.insert(0, str(SRC / "installer")); sys.path.insert(0, str(SRC / "tools"))
from installer_state_model import InstallerFlow
from arrayreader import i18n, resources
from arrayreader.version import APP_VERSION
from arrayreader.ui import mainwindow as UI, theme as TH
from PySide6.QtWidgets import QApplication, QTableWidget, QTableWidgetItem, QComboBox, QLabel
from PySide6.QtCore import QSettings, QTemporaryDir

app = QApplication.instance() or QApplication([])
res = {}
def note(name, ok, **detail):
    res[name] = {"passed": bool(ok), **detail}


def close_win(w):
    try:
        w._closed = True; w.timer.stop(); w.hide(); w.engine.shutdown()
    except Exception:
        pass


def a01():
    with tempfile.TemporaryDirectory() as td0:
        td = Path(td0)
        # fresh install, system en-US but user chooses Chinese => installer intent must be Chinese. | ZH: 全新安装：系统英文但用户选择中文 → 安装意向必须是中文。
        app_dir = td / "Programs" / "ArrayReader"; data = td / "LocalAppData" / "ArrayLab" / "ArrayReader"
        f = InstallerFlow(app_dir, data, "chinesesimplified", False, "en-US")
        pre = f.is_upgrade_task_page()
        f.ss_install(); frozen = f.frozen_upgrade
        f.copy_payload(); exe_after_copy = (app_dir / "ArrayReader.exe").is_file()
        f.ss_post_install()
        intent = (data / "install_language.txt").read_text(encoding="utf-8").strip()
        chosen = i18n.choose_startup_language(saved="", installer=intent, system="en-US")
        note("a01_fresh_opposite_system_frozen_before_copy",
             (not pre) and (frozen is False) and exe_after_copy and intent == "zh-CN" and chosen == ("zh-CN", "installer"),
             pre_taskpage_is_upgrade=pre, frozen_upgrade=frozen, exe_after_copy=exe_after_copy,
             install_language=intent, startup=chosen)

        # same for user choosing English on a Chinese system | ZH: 中文系统上用户选择英文的同一情况。
        app_dir2 = td / "Programs2" / "ArrayReader"; data2 = td / "data2"
        f2 = InstallerFlow(app_dir2, data2, "english", False, "zh-CN")
        f2.ss_install(); f2.copy_payload(); f2.ss_post_install()
        intent2 = (data2 / "install_language.txt").read_text(encoding="utf-8").strip()
        note("a01_fresh_english_on_chinese_system", intent2 == "en-US" and i18n.choose_startup_language(saved="", installer=intent2, system="zh-CN") == ("en-US", "installer"), install_language=intent2)

        # ordinary upgrade: existing exe present at ssInstall, but Chinese preference saved. User does NOT check task. | ZH: 普通升级：ssInstall 时旧 EXE 已在、已存中文偏好，且用户不勾选任务。
        f3 = InstallerFlow(app_dir, data, "english", False, "en-US")
        taskpage = f3.is_upgrade_task_page()
        f3.ss_install(); frozen3 = f3.frozen_upgrade
        f3.copy_payload(); f3.ss_post_install()
        chosen3 = i18n.choose_startup_language(saved="zh-CN", installer=intent, override=None, system="en-US")
        note("a01_upgrade_default_keeps_saved_preference",
             taskpage and frozen3 is True and f3.writes == [] and intent == "zh-CN" and chosen3 == ("zh-CN", "saved"),
             frozen=frozen3, writes=f3.writes, startup=chosen3)

        # explicit upgrade override: task checked => one-shot override; app priority override wins and is consumed below | ZH: 显式升级覆盖：勾选任务 → 一次性 override；应用优先采用并在下方消费。.
        f4 = InstallerFlow(app_dir, data, "english", True, "en-US")
        f4.ss_install(); f4.copy_payload(); f4.ss_post_install()
        ovp = data / "language_override.txt"
        ov = ovp.read_text(encoding="utf-8").strip() if ovp.exists() else ""
        chosen4 = i18n.choose_startup_language(saved="zh-CN", installer=intent, override=ov, system="en-US")
        note("a01_upgrade_explicit_override_one_shot",
             ov == "en-US" and chosen4 == ("en-US", "override") and f4.writes == ["language_override.txt"],
             override=ov, startup=chosen4, writes=f4.writes)

        # real MainWindow consumes the one-shot override once, persists and deletes it; second start uses saved. | ZH: 实际 MainWindow 消费一次性 override 并删除它；第二次启动读取已保存偏好。
        settings = QSettings(str(data / "settings.ini"), QSettings.IniFormat)
        settings.setValue("ui/language", "zh-CN"); settings.sync()
        w = UI.MainWindow(settings); w.show(); app.processEvents()
        first = (i18n.current_language(), w.language_source, settings.value("ui/language"), ovp.exists())
        close_win(w)
        w = UI.MainWindow(settings); w.show(); app.processEvents()
        second = (i18n.current_language(), w.language_source, settings.value("ui/language"), ovp.exists())
        close_win(w)
        note("a01_override_consumed_then_saved", first == ("en-US", "override", "en-US", False) and second[0] == "en-US" and second[1] == "saved" and second[3] is False,
             first=first, second=second)

        # cancel before install: no ssInstall/ssPostInstall call => no file, existing data untouched. | ZH: 安装前取消：未调用 ssInstall/ssPostInstall → 不写文件、不动现有数据。
        data_c = td / "data_cancel"; f5 = InstallerFlow(td / "cancelapp", data_c, "english", False, "zh-CN")
        pre5 = f5.is_upgrade_task_page()
        note("a01_cancel_writes_nothing", (not pre5) and not data_c.exists() and f5.writes == [],
             data_exists=data_c.exists(), writes=f5.writes)

        # frozen directory chosen before ssInstall: start at other path, set final dir then freeze -> upgrade True. | ZH: 冻结目录在 ssInstall 前改为最终目录，再冻结 → 升级=True。
        chosen_dir = td / "chosen_existing"; chosen_dir.mkdir(); (chosen_dir / "ArrayReader.exe").write_bytes(b"MZ old")
        f6 = InstallerFlow(td / "not_final", td / "data6", "english", False, "zh-CN")
        f6.app_dir = chosen_dir; f6.ss_install(); f7 = f6.frozen_upgrade
        note("a01_final_directory_frozen_at_ssinstall", f7 is True, frozen=f7)

        # write failure: data path is a file => ForceDirectories/SaveStringToFile fails; warn, do not crash. | ZH: 写入失败：数据路径是文件 → 创建目录/写文件失败，警告但不崩溃。
        blocker = td / "blocker"; blocker.write_text("not a directory", encoding="utf-8")
        f8 = InstallerFlow(td / "app8", blocker, "chinesesimplified", False, "en-US")
        f8.ss_install(); f8.copy_payload()
        crashed = False
        try: f8.ss_post_install()
        except Exception: crashed = True
        note("a01_write_failure_warns_without_crash", (not crashed) and len(f8.warnings) == 1 and not f8.writes,
             warnings=f8.warnings, crashed=crashed)


def make_valid_candidate(root: Path):
    exe = root / "ArrayReader.exe"; exe.parent.mkdir(parents=True); exe.write_bytes(b"MZ fixture")
    r = root / "_internal" / "resources"
    r.mkdir(parents=True, exist_ok=True)
    (r / "build_info.json").write_text(json.dumps({"schema": 1, "product": "ArrayReader", "version": APP_VERSION}), encoding="utf-8")
    (r / "i18n").mkdir(parents=True)
    (r / "i18n" / "zh-CN.json").write_text(json.dumps({"schema": 1, "messages": {"a": "甲"}}, ensure_ascii=False), encoding="utf-8")
    (r / "i18n" / "en-US.json").write_text(json.dumps({"schema": 1, "messages": {"a": "A"}}, ensure_ascii=False), encoding="utf-8")
    # ZH: 合法候选必须带齐 14 套内置主题（直接复制权威主题目录）。 EN: A valid candidate must ship all 14 built-in themes (copy the authoritative theme folder).
    shutil.copytree(ROOT / "01_通用上位机" / "主题", r / "themes")
    man = r / "manual"
    shutil.copytree(ROOT / "10_用户手册", man)
    shutil.copytree(SRC / "assets" / "brand", r / "brand")
    shutil.copytree(SRC / "resources" / "software", r / "software")
    # ZH: 更新扩展01起，合法候选还须由内置清单带齐板卡/方案/配置/示例。 EN: Since Update/Extensions 01 a valid candidate must also ship manifest-registered boards/schemes/profiles/examples.
    shutil.copyfile(SRC / "arrayreader" / "builtin_manifest.json", r / "builtin_manifest.json")
    bman = json.loads((SRC / "arrayreader" / "builtin_manifest.json").read_text(encoding="utf-8"))
    def _cp(srcf, dstf):
        dstf.parent.mkdir(parents=True, exist_ok=True); shutil.copyfile(srcf, dstf)
    for ent in bman.get("boards", []): _cp(ROOT / "03_板卡" / ent["path"], r / "boards" / ent["path"])
    for name in bman.get("schemes", []): _cp(ROOT / "04_读出方案" / name, r / "schemes" / name)
    for name in bman.get("profiles", []): _cp(ROOT / "05_配置组合" / name, r / "profiles" / name)
    for name in bman.get("demos", []): _cp(ROOT / "02_通信与协议" / "examples" / name, r / "examples" / name)
    for pf in (ROOT / "02_通信与协议" / "examples").glob("*.json"): _cp(pf, r / "examples" / pf.name)
    for pf in (ROOT / "02_通信与协议" / "examples" / "profiles").glob("*.json"): _cp(pf, r / "examples" / "profiles" / pf.name)
    return root


def a02():
    import validate_build_input as V
    with tempfile.TemporaryDirectory() as td0:
        td = Path(td0); cand = make_valid_candidate(td / "cand")
        good = V.validate(APP_VERSION, cand)
        note("a02_valid_fake_candidate_accepted", good["ok"], checks=good["checks"])
        # each required piece missing rejects | ZH: 必需件每缺一件都应拒绝。
        for nm, rel in (("exe", "ArrayReader.exe"), ("i18n", "_internal/resources/i18n/en-US.json"),
                        ("theme", "_internal/resources/themes/ocean.json"), ("help", "_internal/resources/manual/en-US/software.md")):
            c2 = td / ("cut_" + nm); shutil.copytree(cand, c2); (c2 / rel).unlink()
            rr = V.validate(APP_VERSION, c2)
            note("a02_missing_%s_rejected" % nm, not rr["ok"], errors=rr["errors"][:2])
        # missing bilingual catalog (old legacy candidate) must be rejected; use real historical dist read-only. | ZH: 缺双语词表的旧候选必须拒绝；仅只读检查历史 dist。
        old = SRC / "dist" / "ArrayReader"
        if old.is_dir():
            before = (old / "ArrayReader.exe").stat().st_mtime_ns
            rr = V.validate(APP_VERSION, old); after = (old / "ArrayReader.exe").stat().st_mtime_ns
            note("a02_legacy_dist_rejected_readonly", (not rr["ok"]) and before == after, errors=rr["errors"][:3], untouched=before == after)
        ps = (SRC / "build.ps1").read_text(encoding="utf-8-sig")
        paras = ("[Parameter(Mandatory=$true)][string]$Version" in ps and "[Parameter(Mandatory=$true)][string]$InputDir" in ps and "[Parameter(Mandatory=$true)][string]$OutputDir" in ps)
        no_default_version = "$version = '1.0.0'" not in ps and "09_发布\\上位机\\$version" not in ps
        note("a02_build_script_has_mandatory_independent_params", paras and no_default_version and "validate_build_input.py" in ps, params=paras, no_default=no_default_version)


def _theme_backup():
    return dict(themes_dir=resources.themes_dir)


def _restore_theme(orig):
    resources.themes_dir = orig


def a04():
    import arrayreader.resources as R
    orig = R.themes_dir
    src_themes = R.themes_dir()
    with tempfile.TemporaryDirectory() as td0:
        td = Path(td0)
        # ZH: 标准 14 套内置主题（1.3.0 旧六套 + 新增八套）。 EN: Standard 14 built-in themes (legacy six from 1.3.0 plus eight new).
        try:
            got = TH.load_all()
            note("a04_standard_fourteen", len(got) == 14 and not R.THEME_LOAD_ERRORS, n=len(got))
        finally: pass
        # zero themes -> builtin minimal, no crash, clear warning | ZH: 零主题 → 内置最小主题、不崩溃、明确警告。
        empty = td / "empty"; empty.mkdir()
        R.themes_dir = lambda: empty
        try:
            assert TH.load_all() == {}
            w = UI.MainWindow(QSettings(str(td / "zero.ini"), QSettings.IniFormat)); w.show(); app.processEvents()
            z = (len(w.themes), w._theme_resource_warning, w._theme_resource_warning != "", w.colors.get("bg") if w.colors else "")
            w._apply_theme("system", persist=False); w.set_language("en-US"); app.processEvents()
            z2 = (len(w.themes), w._theme_resource_warning, "Theme" in w._theme_resource_warning)
            close_win(w)
            note("a04_zero_themes_fallback_and_warning", z[0] == 2 and z[2] and z2[0] == 2 and z2[2], first=z, after_switch=z2)
        finally:
            R.themes_dir = orig
        # exactly one theme + missing saved theme selection | ZH: 仅一个主题且已存主题选择缺失。
        one = td / "one"; one.mkdir(); shutil.copyfile(src_themes / "ocean.json", one / "ocean.json")
        R.themes_dir = lambda: one
        try:
            qs = QSettings(str(td / "one.ini"), QSettings.IniFormat); qs.setValue("theme", "contrast"); qs.sync()
            w = UI.MainWindow(qs); w.show(); app.processEvents()
            o = (len(w.themes), w._theme_resource_warning != "", w.theme_id, bool(w.colors))
            w._apply_theme("system", persist=False); w._apply_theme("ocean", persist=False); app.processEvents()
            close_win(w)
            note("a04_one_theme_no_crash_fallback", o[0] == 1 and o[1] and o[3], details=o)
        finally: R.themes_dir = orig
        # ZH: 14 套有效主题中损坏一个（额外 broken.json）→ 跳过并记录/警告，仍可启动。 EN: One corrupt file alongside 14 valid themes is skipped/recorded with a warning and startup continues.
        bad = td / "bad"; bad.mkdir()
        for f in src_themes.glob("*.json"): shutil.copyfile(f, bad / f.name)
        (bad / "broken.json").write_text("{not json", encoding="utf-8")
        R.themes_dir = lambda: bad
        try:
            got = TH.load_all(); errs = list(R.THEME_LOAD_ERRORS)
            w = UI.MainWindow(QSettings(str(td / "bad.ini"), QSettings.IniFormat)); w.show(); app.processEvents()
            b = (len(got), len(errs), w._theme_resource_warning != "", w._theme_resource_warning)
            close_win(w)
            note("a04_corrupt_json_skipped_warns", b[0] == 14 and b[1] == 1 and b[2], details=b[:2])
        finally: R.themes_dir = orig


def a05():
    # ZH: 审查者的组件级反例：先有词条“采集”并用同名用户值，再 capture/apply；值必须保持。
    # EN: Reviewer component repro: render "采集", put same-named user values, capture/apply; values must stay.
    i18n.set_language("zh-CN")
    key = next(k for k, v in i18n._catalogs["zh-CN"].items() if v == "采集")
    label = i18n.tr(key)
    tbl = QTableWidget(1, 1); tbl.setItem(0, 0, QTableWidgetItem("采集"))
    combo = QComboBox(); combo.addItem("采集", "custom")
    snap = i18n.capture_bindings(tbl)
    old = i18n.current_language()
    n = i18n.retranslate_widget_tree(tbl, old); n2 = i18n.retranslate_widget_tree(combo, old)
    i18n.set_language("en-US"); i18n.apply_bindings(snap); app.processEvents()
    note("a05_preset_user_values_survive_disabled_text_capture", snap == [] and len(label) > 0, capture_len=len(snap))
    note("a05_generic_api_does_not_touch_user_values",
         n == 0 and n2 == 0 and tbl.item(0,0).text() == "采集" and combo.itemText(0) == "采集" and combo.itemData(0) == "custom",
         capture_len=len(snap), n=n, table=tbl.item(0,0).text(), combo=combo.itemText(0))
    # ZH: 显式消息-ID 绑定：tr() 结果带 ID，经 setText hook 记录，静态标签能即时切换。
    # EN: Explicit message-ID binding: tr() carries the ID, setText hook records it, static label switches.
    i18n.set_language("zh-CN"); i18n.begin_binding_capture()
    lbl = QLabel(); lbl.setText(i18n.tr("msg.9058a1c2c59e"))
    binds = i18n.end_binding_capture()
    i18n.set_language("en-US"); ch = i18n.apply_bindings(binds)
    note("a05_explicit_message_id_binding_changes_static_label",
         len(binds) == 1 and binds[0]["parts"][0][0] == "msg.9058a1c2c59e" and lbl.text() != "记录" and ch == 1,
         label=lbl.text(), changed=ch, ids=[b["parts"][0][0] for b in binds])
    i18n.set_language("zh-CN")

    # Actual window: device alias + QTableWidgetItem + QComboBox user entry all equal to catalog words. | ZH: 实际窗口：设备别名、用户表格值、下拉条目都设为词条同名词。
    td = QTemporaryDir(); qs = QSettings(td.path() + "/s.ini", QSettings.IniFormat)
    w = UI.MainWindow(qs); w.resize(1366,768); w.show(); app.processEvents()
    e = w.engine; e.stop()
    from arrayreader import simulator as S
    e.add_simulator(S.make_l1(uid=bytes([95])*12, roles=(1,2), temp_value=3420))
    end = time.time()+4
    while time.time() < end and not (e.boards and next(iter(e.boards.values())).info):
        e.tick(); app.processEvents(); time.sleep(.002)
    b = next(iter(e.boards.values())); w._select_board(b.key); w._set_page(UI.PAGE_HEAT)
    e.start_capture(b.key, 2, False, 10000)
    end = time.time()+3
    while time.time() < end and b.state != "capturing": e.tick(); app.processEvents(); time.sleep(.002)
    end = time.time()+2
    while time.time() < end and not (b.latest_codes is not None): e.tick(); app.processEvents(); time.sleep(.002)
    b.alias = "采集"; w._tree_sig = None; w.refresh()
    w.heat.select(2, 3, emit=False)
    w.diag_table.setRowCount(1); w.diag_table.setItem(0,0,QTableWidgetItem("采集"))
    usercombo = QComboBox(w); usercombo.addItem("采集", "user-data"); usercombo.show()
    before = (b.state, b.session.sid if b.session else None, w.heat.sel_r, w.heat.sel_c,
              {pid:dict(p.cmd_counts) for pid,p in e.ports.items()}, w.selected_key)
    got=[]
    for lg in ("en-US", "zh-CN"):
        w.set_language(lg); app.processEvents()
        got.append((b.state, b.session.sid if b.session else None, w.heat.sel_r, w.heat.sel_c,
                    {pid:dict(p.cmd_counts) for pid,p in e.ports.items()}, w.selected_key,
                    w.tree.topLevelItem(0).text(0) if w.tree.topLevelItemCount() else "",
                    w.diag_table.item(0,0).text() if w.diag_table.item(0,0) else "",
                    usercombo.itemText(0), usercombo.itemData(0)))
    ok = all(g[:6] == before and "采集" in g[6] and g[7] == "采集" and g[8] == "采集" and g[9] == "user-data" for g in got)
    note("a05_device_user_table_combo_selection_commands_survive_roundtrip", ok,
         before_state=before[0], sel=(w.heat.sel_r,w.heat.sel_c), alias_seen=got[0][6][:80], diag=got[0][7], combo=got[0][8])
    e.stop_capture(b.key); e.shutdown(); close_win(w); usercombo.deleteLater()


def main():
    for fn in (a01, a02, a04, a05):
        try: fn()
        except Exception as exc:
            res[fn.__name__ + "_EXCEPTION"] = {"passed": False, "error": type(exc).__name__ + ": " + str(exc), "trace": traceback.format_exc()[-1500:]}
            traceback.print_exc()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "bilingual02_rework_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k:v.get("passed") for k,v in res.items()}, ensure_ascii=False))
    return 0 if res and all(v.get("passed") for v in res.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
