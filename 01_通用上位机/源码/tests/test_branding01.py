"""ZH: 标识01 功能/回归测试：SMIL 素材、背景选版、缓存、缺失/损坏回退、冻结目录、DPR、语言与状态。
EN: 标识01 functional/regression tests: SMIL assets, background variant, cache, missing/corrupt fallback, frozen dir, DPR, language and state.
"""
from __future__ import annotations
import hashlib, json, os, shutil, subprocess, sys, tempfile, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE=Path(__file__).resolve().parent; SRC=HERE.parent; ROOT=SRC.parents[1]; OUT=ROOT/"08_验证"/"待复验"/"标识01"/"host"
sys.path.insert(0,str(SRC)); sys.path.insert(0,str(HERE))
from arrayreader import resources as R, brand_contract as BC
from arrayreader.ui import branding as B
from arrayreader import i18n
from arrayreader.ui import mainwindow as UI, theme as TH
from arrayreader import engine as E, simulator as S
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, QTemporaryDir, Qt
app=QApplication.instance() or QApplication([]); app.setStyle("Fusion")
res={}
def note(n,ok,**kw): res[n]={"passed":bool(ok),**kw}
def close(w):
    try: w._closed=True; w.timer.stop(); w.hide(); w.engine.shutdown()
    except Exception: pass
def qsettings(td): return QSettings(str(td)+"/s.ini",QSettings.IniFormat)
def makewin(td):
    qs=qsettings(td); qs.setValue("ui/language","zh-CN"); qs.setValue("theme","paper"); qs.sync()
    w=UI.MainWindow(qs); w.resize(1366,768); w.show(); app.processEvents(); return w

def basics():
    d=R.brand_dir(); missing=BC.missing_brand_files(d)
    note("brand_files_present_and_required_contract",(not missing) and len(BC.REQUIRED_BRAND_FILES)==4,dir=str(d),missing=missing)
    got_variants={k:BC.wordmark_for_background(v["colors"]["bg"]) for k,v in TH.load_all().items()}
    exp_variants={"graphite":"smillogo2-w.png","paper":"smillogo2-b.png","lavender":"smillogo2-b.png","ocean":"smillogo2-w.png","contrast":"smillogo2-w.png","contrast-light":"smillogo2-b.png",
                  "celadon":"smillogo2-b.png","dune":"smillogo2-b.png","glacier":"smillogo2-b.png","rosewood":"smillogo2-b.png",
                  "indigo":"smillogo2-w.png","pine":"smillogo2-w.png","ember":"smillogo2-w.png","polar":"smillogo2-w.png"}
    note("wordmark_by_actual_background_all_six", got_variants==exp_variants and len(got_variants)==14, variants=got_variants)
    note("wordmark_color_switch_is_threshold_not_name", BC.wordmark_for_background("#ffffff")=="smillogo2-b.png" and BC.wordmark_for_background("#000000")=="smillogo2-w.png")
    # application icon loads before any main window | ZH: 应用图标在任何主窗口前加载。
    icon=B.application_icon(); note("app_icon_loads_from_brand_dir",(not icon.isNull()) and BC.BRAND_APP_ICON in [p.name for p in R.brand_dir().glob("*.ico")], sizes=sorted((s.width(),s.height()) for s in icon.availableSizes()))
    ok=B.set_application_icon(app); note("application_set_window_icon",ok and not app.windowIcon().isNull())
    from PIL import Image, ImageChops
    ico=Image.open(R.brand_dir()/BC.BRAND_APP_ICON); got=sorted(x[0] for x in ico.ico.sizes())
    sym=Image.open(R.brand_dir()/BC.BRAND_SYMBOL).convert("RGBA"); bbox=sym.getchannel("A").getbbox(); cr=sym.crop(bbox); side=max(cr.size); sq=Image.new("RGBA",(side,side),(0,0,0,0)); sq.alpha_composite(cr,((side-cr.width)//2,(side-cr.height)//2))
    same_small=all(ImageChops.difference(ico.ico.getimage((z,z)).convert("RGBA"),sq.resize((z,z),Image.Resampling.LANCZOS)).getbbox() is None for z in (16,32))
    base0=Image.open(R.brand_dir()/"smillogo-wordmark-base.ico"); base=base0.convert("RGBA"); same_large=all(ImageChops.difference(ico.ico.getimage((z,z)).convert("RGBA"),base0.ico.getimage((z,z)).convert("RGBA")).getbbox() is None for z in (48,64,128,256))
    note("app_icon_exact_six_sizes_with_derived_small_and_source_large",got==[16,32,48,64,128,256] and same_small and same_large, sizes=got, same_small=same_small, same_large=same_large)
    c=B.BrandImageCache(); p=c.pixmap(BC.BRAND_SYMBOL,height=22,dpr=1.0,theme_key="t1"); p2=c.pixmap(BC.BRAND_SYMBOL,height=22,dpr=1.0,theme_key="t1"); p3=c.pixmap(BC.BRAND_SYMBOL,height=22,dpr=1.25,theme_key="t1")
    note("brand_cache_dpr_scaling_and_reuse", p is not None and p is p2 and c.scale_count==2 and p.width()==16 and p.height()==22 and abs(p3.devicePixelRatio()-1.25)<1e-6 and p3.width()==20,
         scale_count=c.scale_count,load_count=c.load_count,size1=(p.width(),p.height()),size125=(p3.width(),p3.height()),dpr125=p3.devicePixelRatio())
    import test_bilingual03_validator as V3
    import validate_build_input as VBI
    with tempfile.TemporaryDirectory() as td0:
        cand=V3.make_candidate(Path(td0)/"cand")
        good=VBI.validate_resources(cand)
        (cand/"_internal"/"resources"/"brand"/"smillogo.png").unlink()
        bad=VBI.validate_resources(cand)
        note("validator_reports_missing_brand_file", good["resource_checks"].get("brand_files") is True and bad["resource_checks"]["brand_files"] is False and any("smillogo.png" in e for e in bad["errors"]), errors=[e for e in bad["errors"] if "brand" in e][:1])

def window_basic():
    with tempfile.TemporaryDirectory() as td:
        w=makewin(td); w.show(); app.processEvents()
        # after init: both images loaded from source dir, no absent failure | ZH: 初始化后：两张图已从源码目录加载，无缺失失败。
        i0=w.logo_btn.icon(); asset=w.welcome_wordmark.property("brand_asset"); wm=w.welcome_wordmark
        ok=(not i0.isNull() and w.logo_btn.iconSize().height()==22 and w.logo_btn.text().strip()=="" and bool(w.logo_btn.toolTip()) and asset=="smillogo2-b.png" and wm.isVisible()
            and wm.width()==120 and wm.pixmap().devicePixelRatio()==w.devicePixelRatioF() and not w._brand_cache.failures)
        note("window_top_symbol_and_welcome_wordmark_initial",ok,asset=asset,wm_size=(wm.width(),wm.height()),icon_size=(w.logo_btn.iconSize().width(),w.logo_btn.iconSize().height()),failures=w._brand_cache.failures)
        load0=w._brand_cache.load_count; scale0=w._brand_cache.scale_count
        for _ in range(200): w.refresh()
        app.processEvents()
        note("brand_cache_not_touched_by_refresh_loop", w._brand_cache.load_count==load0 and w._brand_cache.scale_count==scale0, load0=load0,after_load=w._brand_cache.load_count,scale0=scale0,after_scale=w._brand_cache.scale_count)
        # theme switches and expected variant; top icon stays | ZH: 主题切换并检查预期版本；顶栏图标保持。
        mapping={}; okall=True
        for th in ("graphite","paper","lavender","ocean","contrast","contrast-light"):
            w._apply_theme(th,persist=False); app.processEvents(); mapping[th]=w.welcome_wordmark.property("brand_asset")
            exp=BC.wordmark_for_background(w.colors.get("bg")); okall &= (mapping[th]==exp and w.welcome_wordmark.isVisible() and not w.logo_btn.icon().isNull())
        note("theme_switch_changes_wordmark_by_background_not_id",okall and mapping=={"graphite":"smillogo2-w.png","paper":"smillogo2-b.png","lavender":"smillogo2-b.png","ocean":"smillogo2-w.png","contrast":"smillogo2-w.png","contrast-light":"smillogo2-b.png"}, mapping=mapping)
        # ZH: 模拟系统主题在深/浅之间切换：仍按解析后实际背景色选择横标（不是看 theme id）。
        # EN: Simulate the OS theme flipping dark/light: still choose from the resolved actual background (not theme id).
        orig_resolve=UI.resolve
        try:
            UI.resolve=lambda key,themes: themes["graphite"] if key=="system" else orig_resolve(key,themes)
            w._apply_theme("system",persist=False); app.processEvents(); dark_asset=w.welcome_wordmark.property("brand_asset")
            UI.resolve=lambda key,themes: themes["paper"] if key=="system" else orig_resolve(key,themes)
            w._apply_theme("system",persist=False); app.processEvents(); light_asset=w.welcome_wordmark.property("brand_asset")
            note("system_theme_switch_updates_wordmark_from_actual_bg", dark_asset=="smillogo2-w.png" and light_asset=="smillogo2-b.png" and w.theme_id=="system", dark=dark_asset, light=light_asset)
        finally: UI.resolve=orig_resolve
        # language round trips: static brand stable, tooltip bilingual, 20 toggles no new decoding
        w._apply_theme("paper",persist=False); w.set_language("zh-CN"); app.processEvents(); zh_tip=w.logo_btn.toolTip(); before=w.welcome_wordmark.property("brand_asset"); lc=w._brand_cache.load_count; sc=w._brand_cache.scale_count
        for i in range(20): w.set_language("en-US" if i%2==0 else "zh-CN", persist=False); app.processEvents()
        w.set_language("en-US",persist=False); app.processEvents(); en_tip=w.logo_btn.toolTip()
        note("language_switch_never_changes_brand_or_redecodes",w.welcome_wordmark.property("brand_asset")==before and w.logo_btn.text().strip()=="" and zh_tip!=en_tip and w._brand_cache.load_count==lc and w._brand_cache.scale_count==sc,
             asset=before,zh_tip=zh_tip,en_tip=en_tip,loads=w._brand_cache.load_count,scales=w._brand_cache.scale_count)
        # nav + focus | ZH: 导航与焦点。
        w._set_page(UI.PAGE_HELP); w.logo_btn.click(); app.processEvents(); nav=w.page==UI.PAGE_WELCOME
        fp=int(w.logo_btn.focusPolicy().value) if hasattr(w.logo_btn.focusPolicy(),'value') else int(w.logo_btn.focusPolicy())
        note("top_logo_keeps_click_navigation_and_keyboard_focus",nav and fp!=0 and w.logo_btn.isVisible(), page=w.page, focus_policy=fp)
        close(w)

def missing_corrupt():
    orig=R.brand_dir
    try:
        with tempfile.TemporaryDirectory() as td0:
            td=Path(td0); empty=td/"empty"; empty.mkdir(); R.brand_dir=lambda: empty
            w=UI.MainWindow(qsettings(td)); w.show(); app.processEvents()
            log=w.log.toPlainText()
            ok=(w.logo_btn.text().strip()=="" and w.logo_btn.icon().isNull() and not w.welcome_wordmark.isVisible() and bool(w._brand_cache.failures) and ("标识" in log or "Brand" in log) and w.welcome_title.text()=="ArrayReader")
            note("missing_assets_keep_text_clickable_and_logged",ok,missing=len(w._brand_cache.failures),log_excerpt=log[-200:],icon_null=w.logo_btn.icon().isNull(),wordmark_visible=w.welcome_wordmark.isVisible())
            # click still works while missing | ZH: 缺图时点击仍可回欢迎页。
            w._set_page(UI.PAGE_HELP); w.logo_btn.click(); app.processEvents(); note("missing_assets_still_click_to_welcome",w.page==UI.PAGE_WELCOME)
            close(w)
        R.brand_dir=orig
        with tempfile.TemporaryDirectory() as td0:
            td=Path(td0); bad=td/"brand"; shutil.copytree(R.brand_dir(),bad); (bad/"smillogo.png").write_bytes(b"not a png")
            R.brand_dir=lambda: bad
            w=UI.MainWindow(qsettings(td)); w.resize(1366,768); w.show(); app.processEvents()
            note("corrupt_symbol_is_skipped_with_diagnostics", w.logo_btn.text().strip()=="" and w.logo_btn.icon().isNull() and any("smillogo.png" in x for x in w._brand_cache.failures) and w.welcome_wordmark.isVisible())
            close(w)
    finally: R.brand_dir=orig

def frozen_check():
    import sys
    oldf=getattr(sys,"frozen",None); oldm=getattr(sys,"_MEIPASS",None)
    try:
        with tempfile.TemporaryDirectory() as td0:
            td=Path(td0); dest=td/"resources"/"brand"; dest.mkdir(parents=True)
            for f in (SRC/"assets"/"brand").iterdir():
                if f.is_file(): shutil.copyfile(f,dest/f.name)
            sys.frozen=True; sys._MEIPASS=str(td)
            ok=(R.brand_dir()==dest and not BC.missing_brand_files(dest))
            c=B.BrandImageCache(); p=c.pixmap(BC.BRAND_SYMBOL,height=22)
            note("simulated_frozen_resources_brand_dir",ok and p is not None and not p.isNull(),brand_dir=str(R.brand_dir()))
    finally:
        if oldf is None: sys.__dict__.pop("frozen",None)
        else: sys.frozen=oldf
        if oldm is None: sys.__dict__.pop("_MEIPASS",None)
        else: sys._MEIPASS=oldm

def other_cwd_and_mirror():
    # ZH: 从临时 cwd 导入原源码：资源路径不依赖 cwd。
    with tempfile.TemporaryDirectory() as td0:
        code="import sys; sys.path.insert(0,"+repr(str(SRC))+"); from PySide6.QtWidgets import QApplication; from PySide6.QtCore import QSettings,QTemporaryDir; app=QApplication([]); from arrayreader.ui import mainwindow as UI; td=QTemporaryDir(); w=UI.MainWindow(QSettings(td.path()+'/s.ini',QSettings.IniFormat)); w.resize(1366,768); w.show(); app.processEvents(); print(bool(w.logo_btn.icon().isNull()), w.welcome_wordmark.property('brand_asset'), w.welcome_wordmark.width()); w._closed=True; w.timer.stop(); w.hide(); w.engine.shutdown()"
        env=dict(os.environ); env["QT_QPA_PLATFORM"]="offscreen"; env["PYTHONIOENCODING"]="utf-8"
        q=subprocess.run([sys.executable,"-B","-c",code],cwd=td0,env=env,capture_output=True,text=True,timeout=120)
        note("other_cwd_import_works",q.returncode==0 and "False smillogo2-b.png 120" in q.stdout,stdout=q.stdout[-200:],stderr=q.stderr[-200:])
    # ZH: 只复制所需资源的独立 mirror（无 08_验证/09_发布/dist/旧项目）
    with tempfile.TemporaryDirectory() as td0:
        m=Path(td0)/"mirror"
        for rel in ("01_通用上位机/主题","10_用户手册","02_通信与协议/examples","03_板卡","04_读出方案","05_配置组合","11_固件分发"):
            srcp=ROOT/rel; dstp=m/rel
            if srcp.exists(): shutil.copytree(srcp,dstp)
        (m/"01_通用上位机"/"源码").mkdir(parents=True)
        s2=m/"01_通用上位机"/"源码"
        for n in ("arrayreader","main.py","assets"):
            if (SRC/n).is_dir(): shutil.copytree(SRC/n,s2/n)
            else: shutil.copyfile(SRC/n,s2/n)
        # no tests/dist/build/README; only minimum source+resources. | ZH: 无 tests/dist/build/README；仅最小源码+资源。
        code="import sys; sys.path.insert(0,"+repr(str(s2))+"); from PySide6.QtWidgets import QApplication; from PySide6.QtCore import QSettings,QTemporaryDir; app=QApplication([]); from arrayreader.ui import mainwindow as UI; from arrayreader import resources as R; td=QTemporaryDir(); w=UI.MainWindow(QSettings(td.path()+'/s.ini',QSettings.IniFormat)); w.resize(1366,768); w.show(); app.processEvents(); print(R.brand_dir()); print(bool(w.logo_btn.icon().isNull()), w.welcome_wordmark.property('brand_asset'), w.welcome_wordmark.width()); w._closed=True; w.timer.stop(); w.hide(); w.engine.shutdown()"
        env=dict(os.environ); env["QT_QPA_PLATFORM"]="offscreen"; env["PYTHONIOENCODING"]="utf-8"
        q=subprocess.run([sys.executable,"-B","-c",code],cwd=td0,env=env,capture_output=True,text=True,timeout=120)
        note("independent_minimal_mirror_loads_brand",q.returncode==0 and "False smillogo2-b.png 120" in q.stdout and str(m).lower() in q.stdout.lower(),stdout=q.stdout[-250:],stderr=q.stderr[-250:])

def capture_state_roundtrip():
    with tempfile.TemporaryDirectory() as td0:
        td=Path(td0); e=E.Engine(); qs=qsettings(td); qs.setValue("ui/language","zh-CN"); qs.setValue("theme","paper"); qs.sync()
        w=UI.MainWindow(qs,engine=e); w.resize(1366,768); w.show(); app.processEvents(); e.stop()
        e.add_simulator(S.make_l1(uid=bytes([96])*12,roles=(1,2),temp_value=3420))
        end=time.time()+4
        while time.time()<end and not (e.boards and next(iter(e.boards.values())).info): e.tick(); app.processEvents(); time.sleep(.002)
        b=next(iter(e.boards.values())); w._select_board(b.key); w._set_page(UI.PAGE_HEAT); e.start_capture(b.key,2,False,10000)
        end=time.time()+3
        while time.time()<end and b.state!="capturing": e.tick(); app.processEvents(); time.sleep(.002)
        end=time.time()+2
        while time.time()<end and b.latest_codes is None: e.tick(); app.processEvents(); time.sleep(.002)
        w.heat.select(2,3,emit=False)
        before=(b.state,b.session.sid,b.session.owner_port,w.heat.sel_r,w.heat.sel_c,{p:dict(v.cmd_counts) for p,v in e.ports.items()},w.welcome_wordmark.property("brand_asset"))
        w.set_language("en-US"); app.processEvents(); w.set_language("zh-CN"); app.processEvents()
        after=(b.state,b.session.sid,b.session.owner_port,w.heat.sel_r,w.heat.sel_c,{p:dict(v.cmd_counts) for p,v in e.ports.items()},w.welcome_wordmark.property("brand_asset"))
        note("capture_switch_no_restart_selection_or_commands",before==after,before_state=before[0],sid=before[1],sel=(w.heat.sel_r,w.heat.sel_c),state=w.page)
        e.stop_capture(b.key); e.shutdown(); close(w)

def main():
    for f in (basics,window_basic,missing_corrupt,frozen_check,other_cwd_and_mirror,capture_state_roundtrip):
        try: f()
        except Exception as exc:
            res[f.__name__+"_EXCEPTION"]={"passed":False,"error":type(exc).__name__+": "+str(exc),"trace":traceback.format_exc()[-1200:]}; traceback.print_exc()
    OUT.mkdir(parents=True,exist_ok=True); (OUT/"branding_core_result.json").write_text(json.dumps(res,ensure_ascii=False,indent=1),encoding="utf-8")
    print(json.dumps({k:v["passed"] for k,v in res.items()},ensure_ascii=False)); return 0 if res and all(v.get("passed") for v in res.values()) else 1

if __name__=="__main__": raise SystemExit(main())
