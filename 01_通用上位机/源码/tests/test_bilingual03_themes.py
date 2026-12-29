"""ZH: 双语03 主题结构测试（更新到 14 套内置主题）：共享契约、可选提示色、分组顺序、旧六套兼容、缺套/损坏跳过、保存主题坏、全失效 paper/graphite 回退。
EN: Bilingual03 theme structure tests (updated to 14 built-in themes): shared contract, optional tooltip colours, group order, legacy six compatibility, missing/corrupt skip, corrupt saved theme and all-invalid paper/graphite fallback.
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
    expected=list(TC.BUILTIN_THEME_IDS)
    actual=[]
    for tid in expected:
        p=src_themes/(tid+".json")
        if p.is_file(): actual.append(json.loads(p.read_text(encoding="utf-8-sig")))
    good=(len(expected)==14 and len(actual)==14 and all(TC.validate_theme(d,expected_id=d["id"])==[] for d in actual))
    note("theme_contract_fourteen_valid",good,n=len(actual),expected=len(expected))
    loaded=R.load_themes()
    note("theme_load_order_matches_groups",list(loaded)==expected and not R.THEME_LOAD_ERRORS and not R.THEME_MISSING, order=list(loaded))
    groups=TH.theme_groups(loaded)
    note("theme_groups_system_light_dark_hc", [g for g,_ in groups]==["system","light","dark","hc"] and [len(v) for _,v in groups]==[1,6,6,2] and [x for _,v in groups for x in v][1:]==expected, groups=[(g,len(v)) for g,v in groups])
    base=dict(actual[0])
    missing=dict(base); missing.pop("colors"); errs_m=TC.validate_theme(missing,expected_id=base["id"])
    empty=dict(base); empty["colors"]={}; errs_e=TC.validate_theme(empty,expected_id=base["id"])
    onemiss=json.loads(json.dumps(base)); onemiss["colors"].pop("accent",None); errs_o=TC.validate_theme(onemiss,expected_id=base["id"])
    wrong=json.loads(json.dumps(base)); wrong["colors"]["bg"]=123; wrong["colors"]["accent"]="red"; errs_w=TC.validate_theme(wrong,expected_id=base["id"])
    note("theme_contract_rejects_missing_colors", any("colors" in e for e in errs_m), errors=errs_m[:2])
    note("theme_contract_rejects_empty_colors", any("bg" in e for e in errs_e), n=len(errs_e))
    note("theme_contract_rejects_missing_one_key", any("accent" in e for e in errs_o), errors=errs_o[:2])
    note("theme_contract_rejects_wrong_type_and_format", any("bg" in e for e in errs_w) and any("accent" in e for e in errs_w), errors=errs_w[:4])
    # ZH: 可选提示色键：合法 #RRGGBB 接受、坏格式拒绝；旧六套无提示键仍有效。 EN: Optional tooltip keys: valid #RRGGBB accepted, bad format rejected; legacy six without them stay valid.
    opt=json.loads(json.dumps(base)); opt["colors"]["tooltipBg"]="#000000"; opt["colors"]["tooltipFg"]="#FFFFFF"; opt["colors"]["tooltipBorder"]="#FFFFFF"
    badopt=json.loads(json.dumps(base)); badopt["colors"]["tooltipBg"]="black"; badopt["colors"]["tooltipFg"]="#GGGGGG"
    note("theme_optional_tooltip_keys_valid", TC.validate_theme(opt,expected_id=opt["id"])==[])
    note("theme_optional_tooltip_keys_reject_bad_hex", any("tooltipBg" in e for e in TC.validate_theme(badopt,expected_id=badopt["id"])) and any("tooltipFg" in e for e in TC.validate_theme(badopt,expected_id=badopt["id"])))
    pals={tid: TH.tooltip_palette(d.get("colors",{}),d.get("kind","")) for tid,d in loaded.items()}
    contrast_ok=all(p["contrast"]>=(7.0 if p["high_contrast"] else 4.5) and all(len(p[k])==7 for k in ("bg","fg","border")) for p in pals.values())
    hc_ok=all(p["contrast"]>=7.0 for p in pals.values() if p["high_contrast"]) and sum(1 for p in pals.values() if p["high_contrast"])==2
    note("theme_tooltip_palette_contrast_all", contrast_ok and hc_ok, min_contrast=round(min(p["contrast"] for p in pals.values()),2), hc=[(k,p["contrast"]) for k,p in pals.items() if p["high_contrast"]])
    # ZH: 可选覆盖色若对比不足会被校正到目标；高对比强制黑白极值。 EN: Optional overrides that miss target contrast are corrected; high contrast falls back to black/white extremes.
    weak_pal=TH.tooltip_palette({**base["colors"],"panel":"#808080","text":"#999999","tooltipBg":"#808080","tooltipFg":"#999999"},"light")
    weak_hc=TH.tooltip_palette({**base["colors"],"tooltipBg":"#808080","tooltipFg":"#999999"},"hc-dark")
    note("theme_tooltip_override_contrast_enforced", weak_pal["contrast"]>=4.5 and weak_hc["contrast"]>=7.0, normal=weak_pal, high_contrast=weak_hc)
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
                loaded_bad=R.load_themes(); errs=list(R.THEME_LOAD_ERRORS)
                qs=QSettings(str(td/(nm+".ini")),QSettings.IniFormat); qs.setValue("theme","paper"); qs.sync()
                w=UI.MainWindow(qs); w.show(); app.processEvents()
                ok=(len(loaded_bad)==13 and errs and w._theme_resource_warning and len(w.themes)==13 and w.theme_id=="system" and bool(w.colors))
                note("theme_runtime_skips_"+nm,ok,loaded=len(loaded_bad),errors=errs[:1],saved_theme_fallback=w.theme_id)
                close(w)
            finally: R.themes_dir=orig
        # ZH: 14 套齐全：MainWindow 正常启动、无主题警告。 EN: All 14 valid: MainWindow starts normally with no theme warning.
        R.themes_dir=orig
        loaded_all=R.load_themes(); qs=QSettings(str(td/"all.ini"),QSettings.IniFormat); qs.setValue("ui/language","zh-CN"); w=UI.MainWindow(qs); w.show(); app.processEvents()
        note("theme_runtime_fourteen_valid",len(loaded_all)==14 and not R.THEME_LOAD_ERRORS and w._theme_resource_warning=="",n=len(loaded_all),warning=w._theme_resource_warning); close(w)
        # ZH: 旧六套 schema=1 兼容：仅放旧六套仍能加载/启动并明确记录缺失的 8 套。 EN: Legacy six schema=1 compatibility: only old six still load/start and missing eight are recorded.
        tdir=td/"legacy6"; tdir.mkdir()
        for name in TC.LEGACY_THEME_IDS: shutil.copyfile(src_themes/(name+".json"),tdir/(name+".json"))
        R.themes_dir=lambda: tdir
        try:
            loaded_old=R.load_themes(); old_missing=list(R.THEME_MISSING)
            qs=QSettings(str(td/"legacy6.ini"),QSettings.IniFormat); qs.setValue("ui/language","zh-CN"); qs.setValue("theme","lavender"); qs.sync()
            w=UI.MainWindow(qs); w.show(); app.processEvents()
            note("theme_legacy_six_still_load",len(loaded_old)==6 and not list(R.THEME_LOAD_ERRORS) and len(old_missing)==8 and w.theme_id=="lavender" and bool(w.colors), missing=old_missing, loaded=len(loaded_old), warning=w._theme_resource_warning)
            close(w)
        finally: R.themes_dir=orig
        # ZH: 缺失单个新主题（polar）：记录缺失项，不误报损坏；仍以其余 13 套启动。 EN: Missing one new theme (polar): recorded missing, not corrupt; starts with the other 13.
        tdir=td/"missingone"; tdir.mkdir()
        for p in src_themes.glob("*.json"):
            if p.name!="polar.json": shutil.copyfile(p,tdir/p.name)
        R.themes_dir=lambda: tdir
        try:
            loaded_m=R.load_themes(); errs_m=list(R.THEME_LOAD_ERRORS); missing_m=list(R.THEME_MISSING)
            summary=R.theme_load_summary(loaded_m)
            qs=QSettings(str(td/"missingone.ini"),QSettings.IniFormat); qs.setValue("ui/language","zh-CN"); qs.setValue("theme","polar"); qs.sync()
            w=UI.MainWindow(qs); w.show(); app.processEvents()
            note("theme_missing_new_builtin_isolated",len(loaded_m)==13 and not errs_m and missing_m==["polar"] and summary["complete"] is False and summary["missing"]==["polar"] and w.theme_id=="system" and bool(w.colors), loaded=len(loaded_m), missing=missing_m, warning=w._theme_resource_warning)
            note("theme_missing_new_builtin_warns", bool(w._theme_resource_warning), warning=w._theme_resource_warning)
            close(w)
        finally: R.themes_dir=orig
        # ZH: 已保存主题损坏：13 套可用，ocean 失效后回退 system 并告警。 EN: Saved theme corrupt: 13 valid, ocean invalid falls back to system with a warning.
        tdir=td/"savedcorrupt"; tdir.mkdir()
        for p in src_themes.glob("*.json"): shutil.copyfile(p,tdir/p.name)
        (tdir/"ocean.json").write_text("{broken json",encoding="utf-8")
        R.themes_dir=lambda: tdir
        try:
            qs=QSettings(str(td/"savedcorrupt.ini"),QSettings.IniFormat); qs.setValue("theme","ocean"); qs.setValue("ui/language","zh-CN"); qs.sync()
            w=UI.MainWindow(qs); w.show(); app.processEvents()
            note("theme_saved_theme_corrupt_falls_back",len(w.themes)==13 and w.theme_id=="system" and w._theme_resource_warning!="" and bool(w.colors),
                 themes=len(w.themes), theme_id=w.theme_id, warning=w._theme_resource_warning[:120])
            close(w)
        finally: R.themes_dir=orig
        # ZH: 14 套全部无效 → 内置 paper/graphite 两张最小主题回退。 EN: All 14 invalid -> built-in two-theme paper/graphite fallback.
        tdir=td/"allbad"; tdir.mkdir()
        for p in src_themes.glob("*.json"): (tdir/p.name).write_text('{"schema":1,"id":"'+p.stem+'"}',encoding="utf-8")
        R.themes_dir=lambda: tdir
        try:
            loaded_bad=R.load_themes(); errs=list(R.THEME_LOAD_ERRORS); qs=QSettings(str(td/"allbad.ini"),QSettings.IniFormat); qs.setValue("ui/language","zh-CN")
            w=UI.MainWindow(qs); w.show(); app.processEvents()
            note("theme_all_invalid_uses_builtin_two",loaded_bad=={} and len(errs)==14 and len(w.themes)==2 and w._theme_resource_warning!="" and set(w.themes)=={"paper","graphite"} and w.colors.get("bg"), loaded=len(loaded_bad), errors=len(errs), themes=len(w.themes))
            close(w)
        finally: R.themes_dir=orig
    OUT.mkdir(parents=True,exist_ok=True); (OUT/"bilingual03_themes_result.json").write_text(json.dumps(res,ensure_ascii=False,indent=1),encoding="utf-8")
    print(json.dumps({k:v["passed"] for k,v in res.items()},ensure_ascii=False)); return 0 if res and all(v["passed"] for v in res.values()) else 1

if __name__=="__main__": raise SystemExit(main())