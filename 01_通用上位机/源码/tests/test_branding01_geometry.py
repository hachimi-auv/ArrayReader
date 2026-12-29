"""ZH: 标识01 几何矩阵：3尺寸 x 6主题 x 2语言 x 4缩放，检查SMIL横标/顶栏符号/不重叠/窄窗。
EN: 标识01 geometry matrix: 3 sizes x 6 themes x 2 languages x 4 scales, checking SMIL wordmark/top symbol/no overlap/narrow.
NOTE: QT_SCALE_FACTOR offscreen only, never a real Windows mixed-DPI test.
Usage: python -B test_branding01_geometry.py <scale>
"""
from __future__ import annotations
import json, os, sys, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen"); os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE=Path(__file__).resolve().parent; SRC=HERE.parent; ROOT=SRC.parents[1]
OUT=ROOT/"08_验证"/"待复验"/"标识01"/"host"/"evidence"
sys.path.insert(0,str(SRC))
from arrayreader import engine as E, simulator as S
from arrayreader import brand_contract as BC
from arrayreader.ui import mainwindow as UI
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, QTemporaryDir, QPoint, QRect
scale=sys.argv[1] if len(sys.argv)>1 else os.environ.get("QT_SCALE_FACTOR","1")
app=QApplication.instance() or QApplication([]); app.setStyle("Fusion")
SIZES=[(911,512),(1366,768),(1920,1080)]; THEMES=["graphite","paper","lavender","ocean","contrast","contrast-light"]; LANGS=["zh-CN","en-US"]
SHOT={("1366x768","en-US","lavender",1.25),("911x512","en-US","paper",1.0),("1366x768","en-US","graphite",1.0),("1366x768","zh-CN","graphite",1.0),("1920x1080","en-US","contrast",1.0),("1920x1080","zh-CN","ocean",2.0),("1366x768","en-US","contrast-light",1.5)}
def pump(sec=.05):
    end=time.time()+sec
    while time.time()<end: app.processEvents(); time.sleep(.003)
def wr(w,widget):
    p=widget.mapTo(w,QPoint(0,0)); return QRect(p.x(),p.y(),widget.width(),widget.height())
def main():
    td=QTemporaryDir(); qs=QSettings(td.path()+"/s.ini",QSettings.IniFormat); e=E.Engine(); w=UI.MainWindow(qs,engine=e); w.show(); pump(.15)
    e.add_simulator(S.make_l1(uid=bytes([94])*12,roles=(1,2),temp_value=3420))
    end=time.time()+4
    while time.time()<end and not (e.boards and next(iter(e.boards.values())).info):
        e.tick(); app.processEvents(); time.sleep(.002)
    b=next(iter(e.boards.values())); w._select_board(b.key); w._set_page(UI.PAGE_HEAT); e.start_capture(b.key,2,False,10000)
    end=time.time()+3
    while time.time()<end and b.state!="capturing": e.tick(); app.processEvents(); time.sleep(.002)
    pump(.2); rows=[]; fails=[]
    for (sw,sh) in SIZES:
        w.resize(sw,sh); pump(.1)
        for th in THEMES:
            w._apply_theme(th,persist=False); w._set_page(UI.PAGE_HEAT); pump(.02)
            for lg in LANGS:
                w.set_language(lg); pump(.03)
                crit=[w.logo_btn,w.menu_bar,w.search_btn,w.badge,w.cur_label,w.timeline.live_stop_btn]; inside=all(b.isVisible() and wr(w,b).left()>=0 and wr(w,b).top()>=0 and wr(w,b).right()<=w.width() and wr(w,b).bottom()<=w.height() for b in crit)
                mb=w.timeline.live_stop_btn; pg=wr(w,mb)
                w._set_page(UI.PAGE_WELCOME); pump(.03)
                lbs=[w.language_buttons[c] for c in ("zh-CN","en-US")]
                lang_in=all(lb.isVisible() and lb.width()>0 and wr(w,lb).right()<=w.width() for lb in lbs)
                wm=w.welcome_wordmark; t=w.welcome_title; st=w.welcome_subtitle
                expect=BC.wordmark_for_background(w.colors.get("bg","#fff"))
                wm_ok=(wm.isVisible() and wm.property("brand_asset")==expect and wm.pixmap() is not None and not wm.pixmap().isNull()
                       and 95<=wm.width()<=132 and wm.height()>0 and 1.8<=wm.width()/max(1,wm.height())<=3.2)
                wmr=wr(w,wm); tr=wr(w,t); sr=wr(w,st)
                no_overlap=not wmr.intersects(tr) and not wmr.intersects(sr) and wmr.right()<=w.width() and wmr.top()>=0
                # ZH: 新顶栏用 30×30 小品牌图标（无文字），与可展开菜单栏并列，不遮挡品牌菜单；欢迎页仍保留完整 ArrayReader 标题/横标。 EN: The new top bar uses a 30x30 compact brand icon (no text) next to the expandable menu bar without covering it; the welcome page still keeps the full ArrayReader title/wordmark.
                top_ok=(not w.logo_btn.icon().isNull() and w.logo_btn.iconSize().height()==22 and w.logo_btn.text().strip()==""
                        and wr(w,w.logo_btn).top()>=0 and wr(w,w.logo_btn).right()<=w.width()
                        and not wr(w,w.logo_btn).intersects(wr(w,w.menu_bar)) and not wr(w,w.menu_bar).intersects(wr(w,w.search_btn)))
                title_ok=(not t.wordWrap() and t.text()=="ArrayReader" and t.isVisible())
                dpr=float(w.devicePixelRatioF()); ok=inside and lang_in and wm_ok and no_overlap and top_ok and title_ok and w.width()==sw and w.height()==sh and b.state=="capturing"
                row={"size":"%dx%d"%(sw,sh),"theme":th,"lang":lg,"dpr":dpr,"ok":ok,"wordmark":wm.property("brand_asset"),"wordmark_logical":(wm.width(),wm.height()),
                     "wordmark_expected":expect,"inside":inside,"lang_in":lang_in,"wm_ok":wm_ok,"no_overlap":no_overlap,"top_ok":top_ok,"title_ok":title_ok,"stop_text":mb.text()}
                rows.append(row)
                if not ok: fails.append(row)
                if (("%dx%d"%(sw,sh)),lg,th,float(scale)) in SHOT:
                    w.grab().save(str(OUT/("branding_geometry_%dx%d_%s_%s_s%s.png"%(sw,sh,lg,th,scale))))
                w._set_page(UI.PAGE_HEAT); pump(.01)
# narrow integration states at scale current: hide below 760, still visible at 760 (100/120 policies); ensure title present | ZH: 当前缩放下窄窗状态：760 以下隐藏，760 仍显示（100/120 策略）；确认标题存在。
    narrow={}
    for nw,nh in [(520,360),(759,512),(760,512)]:
        w.resize(nw,nh); w._set_page(UI.PAGE_WELCOME); pump(.05)
        narrow["%dx%d"%(nw,nh)]={"mark_visible":bool(w.welcome_wordmark.isVisible()),"mark_width":w.welcome_wordmark.width(),"title":w.welcome_title.text(),"title_visible":bool(w.welcome_title.isVisible()),"logo_icon_ok":not w.logo_btn.icon().isNull(),"logo_text":w.logo_btn.text().strip()}
    narrow_ok=(narrow["520x360"]["mark_visible"]==False and narrow["520x360"]["title_visible"] and narrow["520x360"]["logo_icon_ok"]
               and narrow["759x512"]["mark_visible"]==False and narrow["760x512"]["mark_visible"]==True)
    if not narrow_ok: fails.append({"narrow":narrow})
    out={"scale":scale,"qt_scale_factor":os.environ.get("QT_SCALE_FACTOR"),"sizes":SIZES,"themes":THEMES,"langs":LANGS,"combinations":len(rows),"ok":not fails,"fails":fails[:10],"narrow":narrow,"rows":rows}
    OUT.mkdir(parents=True,exist_ok=True); (OUT/("branding_geometry_scale_%s.json"%scale)).write_text(json.dumps(out,ensure_ascii=False,indent=1),encoding="utf-8")
    print("scale",scale,"combos",len(rows),"ok",not fails,"dpr",rows[0]["dpr"],"narrow",narrow_ok,"fails",fails[:1]); return 0 if not fails else 1
if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception: traceback.print_exc(); raise SystemExit(1)
