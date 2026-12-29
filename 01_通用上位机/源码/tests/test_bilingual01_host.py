"""ZH: 双语01 上位机核心测试：词表/回退/启动优先级/即时切换/帮助。
EN: Bilingual01 host core tests: catalogs, fallback, startup priority, live switch, help.
"""
from __future__ import annotations
import json, os, re, sys, tempfile, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "双语03" / "host"
sys.path.insert(0, str(SRC))
from arrayreader import i18n
from arrayreader.ui import mainwindow as UI
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, QTemporaryDir, QLocale

app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
res = {}


def note(k, passed, **kw):
    res[k] = {"passed": bool(passed), **kw}
    print(k, json.dumps(res[k], ensure_ascii=False)[:1200], flush=True)


def pump(sec=.15):
    end = time.time() + sec
    while time.time() < end:
        app.processEvents(); time.sleep(.003)


def new_window(settings=None, **kw):
    if settings is None:
        td = QTemporaryDir(); settings = QSettings(td.path() + "/s.ini", QSettings.IniFormat)
    w = UI.MainWindow(settings, **kw); w.resize(1366, 768); w.show(); pump(.15)
    return w


def close_window(w):
    try:
        w._closed = True; w.timer.stop(); w.hide(); w.engine.shutdown(); app.processEvents()
    except Exception:
        pass


def catalog_test():
    z = json.loads((SRC/"arrayreader/i18n_data/zh-CN.json").read_text(encoding="utf-8"))["messages"]
    e = json.loads((SRC/"arrayreader/i18n_data/en-US.json").read_text(encoding="utf-8"))["messages"]
    bad = [k for k in z if i18n.placeholder_names(z[k]) != i18n.placeholder_names(e.get(k, ""))]
    whitelist = {"ui.welcome.language_label", "ui.language.title", "ui.language.set_zh", "ui.settings.language", "ui.language.set_en", "ui.menu.lang.zh"}
    cjk = [k for k in e if re.search("[\u4e00-\u9fff]", e[k]) and k not in whitelist]
    note("catalog_keys_placeholders", set(z) == set(e) and not bad and not cjk,
         keys=len(z), placeholder_bad=bad[:5], cjk_non_whitelist=cjk[:5])


def startup_priority():
    f = i18n.choose_startup_language
    checks = {
      "forced_wins": f(saved="zh-CN", installer="zh-CN", system="zh-CN", forced="en-US") == ("en-US","forced"),
      "saved_wins": f(saved="en-US", installer="zh-CN", system="zh-CN") == ("en-US","saved"),
      "installer_wins_over_system": f(installer="en-US", system="zh-CN") == ("en-US","installer"),
      "override_wins_over_saved": f(override="en-US", saved="zh-CN") == ("en-US","override"),
      "zh_system": f(system="zh_CN") == ("zh-CN","system"),
      "other_zh_system": f(system="zh_TW") == ("zh-CN","system"),
      "en_system": f(system="en_US")[0] == "en-US",
      "unsupported_system": f(system="de_DE")[0] == "en-US",
      "invalid_saved_ignored": f(saved="xx", installer="zh-CN", system="en-US") == ("zh-CN","installer"),
      "invalid_forced_falls_through": f(forced="de-DE", saved="en-US") == ("en-US","saved"),
    }
    note("startup_priority", all(checks.values()), **checks)
    raw, given = i18n.parse_lang_argument(["--demo", "x", "--lang", "en-US"])
    raw2, g2 = i18n.parse_lang_argument(["--lang=zh-CN"])
    note("lang_cli_parse", raw=="en-US" and given and raw2=="zh-CN" and g2, raw=raw, raw2=raw2)


def fallback_test():
    old_cur = i18n.current_language()
    i18n.set_catalogs_for_tests({"a":"中文A"}, {"a":"EN A", "b":"EN B"}, language="zh-CN")
    try:
        got = i18n.tr("b")
        miss = i18n.missing_keys()
        i18n.set_language("en-US"); got_en = i18n.tr("b")
        note("missing_key_falls_back_to_en", got=="EN B" and any("b" in str(x) for x in miss) and got_en=="EN B",
             got=got, got_en=got_en, missing=miss[:5])
    finally:
        i18n.set_catalogs_for_tests({}, {})
        i18n.reload_catalogs(); i18n.set_language(old_cur)


def settings_and_restart():
    td = QTemporaryDir(); path = td.path() + "/s.ini"
    s = QSettings(path, QSettings.IniFormat)
    w = new_window(s); close_window(w)
    a = i18n.current_language()
    w = new_window(s); oldlang = i18n.current_language(); w.set_language("en-US"); pump(.05)
    saved_en = s.value("ui/language") == "en-US"
    # force a temporary zh via startup argument; must not persist | ZH: 用启动参数临时强制中文；不得写入偏好。
    w.set_language("zh-CN"); pump(.05); w.set_language("en-US"); pump(.05)
    close_window(w)
    # language argument overrides saved for this window only | ZH: 语言参数只覆盖本窗口，不改已保存偏好。
    w = new_window(s, language="zh-CN"); cur_forced = i18n.current_language(); close_window(w)
    still_saved = s.value("ui/language") == "en-US"
    w = new_window(s); cur_restart = i18n.current_language(); close_window(w)
    note("settings_saved_and_restart", saved_en and cur_forced=="zh-CN" and still_saved and cur_restart=="en-US",
         initial=a, forced=cur_forced, after_restart=cur_restart, still_saved=still_saved)
    # installer handoff file must be read from the settings directory | ZH: 安装语言意向文件必须从设置目录读取。
    s2 = QSettings(td.path()+"/s2.ini", QSettings.IniFormat)
    (Path(td.path())/"install_language.txt").write_text("en-US\n", encoding="utf-8")
    w2 = new_window(s2); install_lang = i18n.current_language(); src = w2.language_source; close_window(w2)
    s3 = QSettings(td.path()+"/s3.ini", QSettings.IniFormat); s3.setValue("ui/language","zh-CN"); s3.sync()
    w3 = new_window(s3); saved_wins = i18n.current_language(); close_window(w3)
    note("installer_initial_then_saved_priority", install_lang=="en-US" and src=="installer" and saved_wins=="zh-CN",
         install_lang=install_lang, source=src, saved_wins=saved_wins)


def live_switch_and_help():
    td = QTemporaryDir(); s = QSettings(td.path()+"/s.ini", QSettings.IniFormat)
    w = new_window(s); pump(.2)
    w._add_sim_preset("l1_dual"); pump(.8)
    b = w._current_board(); w._select_board(b.key); pump(.1)
    w._set_page(UI.PAGE_HEALTH); pump(.2)
    w.set_language("en-US"); pump(.3)
    ht = w.health_body.text()
    note("live_switch_health_english", "MCU" in ht and ("die" in ht.lower() or "junction" in ht.lower()) and "not equipped" in ht.lower(),
         text=ht[:180])
    # check all page labels after switch: only intentional language names may stay Chinese | ZH: 切换后检查页面标签：仅固定的语言显示名可含中文。
    wl = {"Interface language / 语言", "简体中文", "Language / 语言 · 简体中文"}
    bad=[]
    from PySide6.QtWidgets import QLabel, QAbstractButton
    for cls in (QLabel, QAbstractButton):
        for x in w.findChildren(cls):
            t = x.text()
            if t and re.search("[\u4e00-\u9fff]", t) and t not in wl: bad.append(t[:100])
    note("english_visible_text_no_unexpected_cjk", not bad, bad=bad[:10])

    # help index and content switch, id-preserving | ZH: 帮助索引与正文随语言切换，保持 id 不变。
    w._set_page(UI.PAGE_HELP); pump(.2)
    t0 = w.help_list.item(0).text(); htext = w.help_view.toPlainText()[:120]
    note("help_language_switch", t0 == "ArrayReader Software Guide" and "Array reading software" in htext,
         title=t0, text=htext[:80])
    w.help_search.setText("calibration"); w._filter_help(w.help_search.text()); pump(.05)
    vis = [w.help_list.item(i).text() for i in range(w.help_list.count()) if not w.help_list.item(i).isHidden()]
    note("help_search_english_and_keywords", 0 < len(vis) < w.help_list.count(), visible=vis[:8])
    w.help_search.setText("")
    w.set_language("zh-CN"); pump(.3)
    note("help_back_to_zh_same_id", w.help_list.item(0).text() == "软件使用说明" and "阵列读出软件" in w.help_view.toPlainText()[:200],
         title=w.help_list.item(0).text())
    # command palette commands contain both literal Language and 语言 in both languages
    cp = UI.CommandPalette(w)
    cmds = [x[0] for x in cp.commands]
    ok = any("Language" in x and "语言" in x for x in cmds)
    note("palette_language_both_languages", ok, example=[x for x in cmds if "Language" in x][:4])
    cp.deleteLater()
    dlg = UI.LanguageDialog(w); okdlg = dlg.list.count()==2 and "✓" in dlg.list.item(dlg.list.currentRow()).text()
    dlg.deleteLater()
    note("language_dialog_current_marked", okdlg)
    close_window(w)


def main():
    for fn in (catalog_test, startup_priority, fallback_test, settings_and_restart, live_switch_and_help):
        try:
            fn()
        except Exception as exc:
            res[fn.__name__] = {"passed": False, "error": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-1200:]}
            traceback.print_exc()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT/"bilingual_core_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v.get("passed") for k,v in res.items()}, ensure_ascii=False))
    return 0 if all(v.get("passed") for v in res.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
