"""ZH: 双语03 主题结构测试：共享契约、缺 colors/空字典/少键/类型错、损坏跳过、保存主题坏、全失效回退。
EN: Bilingual03 theme structure tests: shared contract, missing/empty/missing-key/wrong-type, corrupt skip, corrupt saved theme, all-invalid fallback.
"""
from __future__ import annotations
import json, os, shutil, sys, tempfile
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM","offscreen"); os.environ.setdefault("QT_QPA_FONTDIR",r"C:\Windows\Fonts")
HERE=Path(__file__).resolve().parent; SRC=HERE.parent; ROOT=SRC.parents[1]; OUT=ROOT/"08_验证"/"待复验"/"双语03"/"host"
sys.path.insert(0,str(SRC)); sys.path.insert(0,str(SRC/"tools"))
from arrayreader import resources as R
from arrayreader import theme_contract as TC
from arrayreader.ui import mainwindow as UI, theme as TH
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings
app=QApplication.instance() or QApplication([])
res={}
def note(name,ok,**kw): res[name]={"passed":bool(ok),**kw}
def close(w):
    try: w._closed=True; w.timer.stop(); w.hide(); w.engine.shutdown()
    except Exception: pass

def main():
    src_themes=R.themes_dir(); orig=R.themes_dir
    actual=[json.loads(p.read_text(encoding="utf-8-sig")) for p in sorted(src_themes.glob("*.json"))]
    good=all(TC.validate_theme(d,expected_id=d["id"])==[] for d in actual) and len(actual)==6
    note("theme_contract_six_valid",good,n=len(actual))
    base=dict(actual[0])
    missing=dict(base); missing.pop("colors"); errs_m=TC.validate_theme(missing,expected_id=base["id"])
    empty=dict(base); empty["colors"]={}; errs_e=TC.validate_theme(empty,expected_id=base["id"])
    onemiss=json.loads(json.dumps(base)); onemiss["colors"].pop("accent",None); errs_o=TC.validate_theme(onemiss,expected_id=base["id"])
    wrong=json.loads(json.dumps(base)); wrong["colors"]["bg"]=123; wrong["colors"]["accent"]="red"; errs_w=TC.validate_theme(wrong,expected_id=base["id"])
    note("theme_contract_rejects_missing_colors", any("colors" in e for e in errs_m), errors=errs_m[:2])
    note("theme_contract_rejects_empty_colors", any("bg" in e for e in errs_e), n=len(errs_e))
    note("theme_contract_rejects_missing_one_key", any("accent" in e for e in errs_o), errors=errs_o[:2])
    note("theme_contract_rejects_wrong_type_and_format", any("bg" in e for e in errs_w) and any("accent" in e for e in errs_w), errors=errs_w[:4])
    with tempfile.TemporaryDirectory() as td0:
        td=Path(td0)
        cases={"no_colors":{"schema":1,"id":"paper","name":"纸白","name_en":"Paper","kind":"light"},
               "empty_colors":{"schema":1,"id":"paper","name":"纸白","name_en":"Paper","kind":"light","colors":{}},
               "one_missing":{"schema":1,"id":"paper","name":"纸白","name_en":"Paper","kind":"light","colors":{k:v for k,v in actual[0]["colors"].items() if k!="accent"}},
               "wrong_type":{"schema":1,"id":"paper","name":"纸白","name_en":"Paper","kind":"light","colors":{**actual[0]["colors"],"bg":7}}}
        for nm,bad in cases.items():
            tdir=td/nm; tdir.mkdir()
            for p in src_themes.glob("*.json"): shutil.copyfile(p,tdir/p.name)
            (tdir/"paper.json").write_text(json.dumps(bad,ensure_ascii=False),encoding="utf-8")
            R.themes_dir=lambda tdir=tdir: tdir
            try:
                loaded=R.load_themes(); errs=list(R.THEME_LOAD_ERRORS)
                qs=QSettings(str(td/(nm+".ini")),QSettings.IniFormat); qs.setValue("theme","paper"); qs.sync()
                w=UI.MainWindow(qs); w.show(); app.processEvents()
                ok=(len(loaded)==5 and errs and w._theme_resource_warning and len(w.themes)==5 and w.theme_id=="system" and bool(w.colors))
                note("theme_runtime_skips_"+nm,ok,loaded=len(loaded),errors=errs[:1],saved_theme_fallback=w.theme_id)
                close(w)
            finally: R.themes_dir=orig
        # six valid: MainWindow normally starts, no theme warning | ZH: 六个有效主题：MainWindow 正常启动、无主题警告。
        R.themes_dir=orig
        loaded=R.load_themes(); qs=QSettings(str(td/"six.ini"),QSettings.IniFormat); qs.setValue("ui/language","zh-CN"); w=UI.MainWindow(qs); w.show(); app.processEvents()
        note("theme_runtime_six_valid",len(loaded)==6 and not R.THEME_LOAD_ERRORS and w._theme_resource_warning=="",n=len(loaded),warning=w._theme_resource_warning); close(w)
        # saved theme corrupt: five valid, saved ocean now invalid, no crash, warning, fallback | ZH: 已保存主题损坏：五个有效，ocean 失效，不崩溃、给警告并回退。
        tdir=td/"savedcorrupt"; tdir.mkdir()
        for p in src_themes.glob("*.json"): shutil.copyfile(p,tdir/p.name)
        (tdir/"ocean.json").write_text("{broken json",encoding="utf-8")
        R.themes_dir=lambda: tdir
        try:
            qs=QSettings(str(td/"savedcorrupt.ini"),QSettings.IniFormat); qs.setValue("theme","ocean"); qs.setValue("ui/language","zh-CN"); qs.sync()
            w=UI.MainWindow(qs); w.show(); app.processEvents()
            note("theme_saved_theme_corrupt_falls_back",len(w.themes)==5 and w.theme_id=="system" and w._theme_resource_warning!="" and bool(w.colors),
                 themes=len(w.themes), theme_id=w.theme_id, warning=w._theme_resource_warning[:120])
            close(w)
        finally: R.themes_dir=orig
        # all six invalid -> built-in two thematic fallback | ZH: 六个主题全失效 → 内置两主题回退。
        tdir=td/"allbad"; tdir.mkdir()
        for p in src_themes.glob("*.json"): (tdir/p.name).write_text('{"schema":1,"id":"'+p.stem+'"}',encoding="utf-8")
        R.themes_dir=lambda: tdir
        try:
            loaded=R.load_themes(); errs=list(R.THEME_LOAD_ERRORS); qs=QSettings(str(td/"allbad.ini"),QSettings.IniFormat); qs.setValue("ui/language","zh-CN")
            w=UI.MainWindow(qs); w.show(); app.processEvents()
            note("theme_all_invalid_uses_builtin_two",loaded=={} and len(errs)==6 and len(w.themes)==2 and w._theme_resource_warning!="" and w.colors.get("bg"), loaded=len(loaded), errors=len(errs), themes=len(w.themes))
            close(w)
        finally: R.themes_dir=orig
    OUT.mkdir(parents=True,exist_ok=True); (OUT/"bilingual03_themes_result.json").write_text(json.dumps(res,ensure_ascii=False,indent=1),encoding="utf-8")
    print(json.dumps({k:v["passed"] for k,v in res.items()},ensure_ascii=False)); return 0 if res and all(v["passed"] for v in res.values()) else 1

if __name__=="__main__": raise SystemExit(main())
