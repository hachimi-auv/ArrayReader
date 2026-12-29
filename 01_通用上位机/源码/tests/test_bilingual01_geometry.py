"""ZH: 中英 x 六主题 x 三种逻辑尺寸 x 四种 QT_SCALE_FACTOR 的离屏几何扫描。
EN: Offscreen geometry sweep: two languages x six themes x three logical sizes x four QT_SCALE_FACTOR values.
NOTE: QT_SCALE_FACTOR is an offscreen multiplier, NOT a real Windows mixed-DPI measurement.
Usage: python -B test_bilingual01_geometry.py <scale>   (env QT_SCALE_FACTOR is set by caller).
"""
from __future__ import annotations
import json, os, sys, time, traceback
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")
HERE = Path(__file__).resolve().parent
SRC = HERE.parent
ROOT = SRC.parents[1]
OUT = ROOT / "08_验证" / "待复验" / "双语03" / "host"
sys.path.insert(0, str(SRC))
from arrayreader import engine as E, simulator as S, i18n
from arrayreader.ui import mainwindow as UI
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QSettings, QTemporaryDir

scale = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("QT_SCALE_FACTOR", "1")
app = QApplication.instance() or QApplication([])
app.setStyle("Fusion")
SIZES = [(911,512),(1366,768),(1920,1080)]
THEMES = ["graphite","paper","lavender","ocean","contrast","contrast-light"]
LANGS = ["zh-CN","en-US"]
# ZH: 代表性截图（英文长文案；包含停止键、语言入口与状态栏）。
# EN: Representative screenshots with long English copy (stop button, language entry, status bar).
SHOT = {("1366x768","en-US","lavender",1.25), ("911x512","en-US","paper",1.0),
        ("1366x768","en-US","graphite",1.0), ("1366x768","zh-CN","graphite",1.0),
        ("1920x1080","en-US","contrast",1.0), ("1920x1080","zh-CN","ocean",2.0),
        ("1366x768","en-US","contrast-light",1.5)}

def pump(sec=.05):
    end=time.time()+sec
    while time.time()<end: app.processEvents(); time.sleep(.003)

def main():
    td=QTemporaryDir(); qs=QSettings(td.path()+"/s.ini", QSettings.IniFormat)
    e=E.Engine(); w=UI.MainWindow(qs, engine=e); w.show(); pump(.15)
    e.add_simulator(S.make_l1(uid=bytes([94])*12, roles=(1,2), temp_value=3420))
    end=time.time()+4
    while time.time()<end and not (w.engine.boards and next(iter(w.engine.boards.values())).info):
        e.tick(); app.processEvents(); time.sleep(.002)
    b=next(iter(e.boards.values())); w._select_board(b.key); w._set_page(UI.PAGE_HEAT)
    e.start_capture(b.key, 2, False, 10000)
    end=time.time()+3
    while time.time()<end and b.state != "capturing": e.tick(); app.processEvents(); time.sleep(.002)
    pump(.2)
    rows=[]; fails=[]
    for (sw,sh) in SIZES:
        w.resize(sw,sh); pump(.1)
        for th in THEMES:
            w._apply_theme(th, persist=False); w._set_page(UI.PAGE_HEAT); pump(.02)
            for lg in LANGS:
                w.set_language(lg); pump(.03)
                # ZH: 新工作台的模拟停止入口在底部时间轴，顶栏仅保留品牌/菜单/搜索/来源目标；两者都必须在窗口内。 EN: Simulation Stop now lives in the bottom timeline; the top bar keeps brand/menu/search/source-target; both must stay inside the window.
                mb=w.timeline.live_stop_btn; g=mb.geometry(); p=mb.mapTo(w, mb.rect().topLeft())
                top_widgets=[w.logo_btn,w.menu_bar,w.search_btn,w.badge,w.cur_label]
                top_inside=all(tw.isVisible() and tw.mapTo(w, tw.rect().topLeft()).x()>=0 and tw.mapTo(w, tw.rect().topLeft()).x()+tw.width()<=w.width() for tw in top_widgets)
                legacy_hidden=all(not getattr(w,n).isVisible() for n in ("main_btn","stop_all_btn","record_btn","theme_btn","help_btn","sb_theme"))
                inside = w.timeline.isVisible() and mb.isVisible() and p.x() >= 0 and p.y() >= 0 and p.x()+g.width() <= w.width() and p.y()+g.height() <= w.height() and top_inside and legacy_hidden
                # language selector: test on welcome page without starting/stopping the capture | ZH: 在欢迎页测语言入口，不启动或停止采集。
                w._set_page(UI.PAGE_WELCOME); pump(.01)
                lbs=[w.language_buttons[c] for c in ("zh-CN","en-US")]
                lang_in = all(lb.isVisible() and lb.width()>0 and lb.mapTo(w, lb.rect().topLeft()).x()+lb.width() <= w.width() for lb in lbs)
                w._set_page(UI.PAGE_HEAT); pump(.01)
                red_ok = mb.objectName()=="danger" and mb.text().strip() != "" and w.timeline.isVisible()
                dpr = float(w.devicePixelRatioF())
                ok = inside and lang_in and red_ok and w.width()==sw and w.height()==sh and b.state=="capturing"
                rows.append({"size":"%dx%d"%(sw,sh),"theme":th,"lang":lg,"dpr":dpr,
                             "button_inside":inside,"lang_entry_inside":lang_in,"stop_danger":red_ok,"ok":ok,
                             "main_text":mb.text()[:40]})
                if not ok: fails.append(rows[-1])
                if (("%dx%d"%(sw,sh)), lg, th, float(scale)) in SHOT:
                    fn=OUT/"evidence"/("geometry_%dx%d_%s_%s_s%s.png"%(sw,sh,lg,th,scale))
                    w.grab().save(str(fn))
    out={"scale":scale,"qt_scale_factor":os.environ.get("QT_SCALE_FACTOR"),"sizes":SIZES,"themes":THEMES,"langs":LANGS,
         "combinations":len(rows),"ok":not fails,"fails":fails[:10],"rows":rows}
    p=OUT/"evidence"/("geometry_scale_%s.json"%scale)
    p.write_text(json.dumps(out,ensure_ascii=False,indent=1),encoding="utf-8")
    print("scale",scale,"combos",len(rows),"ok",not fails,"dpr",rows[0]["dpr"],"fails",fails[:2])
    w._closed=True; w.timer.stop(); w.hide(); e.shutdown()
    return 0 if not fails else 1

if __name__=="__main__":
    try: raise SystemExit(main())
    except Exception:
        traceback.print_exc(); raise SystemExit(1)
