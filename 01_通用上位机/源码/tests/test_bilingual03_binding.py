"""ZH: 双语03 显式消息-ID 绑定测试：预设用户值、同名替换、排序、动态插入、真实静态标题切换。
EN: Bilingual03 explicit message-ID binding tests: preset user values, same-name replace, sort, dynamic insert, real static-title switching.
"""
from __future__ import annotations
import json, os, sys, tempfile, time
from pathlib import Path
os.environ.setdefault("QT_QPA_PLATFORM","offscreen"); os.environ.setdefault("QT_QPA_FONTDIR",r"C:\Windows\Fonts")
HERE=Path(__file__).resolve().parent; SRC=HERE.parent; ROOT=SRC.parents[1]; OUT=ROOT/"08_验证"/"待复验"/"双语03"/"host"
sys.path.insert(0,str(SRC))
from arrayreader import i18n as I
from arrayreader.ui import mainwindow as UI
from PySide6.QtWidgets import QApplication, QLabel, QComboBox, QTableWidget, QTableWidgetItem
from PySide6.QtCore import QSettings, Qt, QTemporaryDir
app=QApplication.instance() or QApplication([])
res={}
def note(name,ok,**kw): res[name]={"passed":bool(ok),**kw}
def close(w):
    try: w._closed=True; w.timer.stop(); w.hide(); w.engine.shutdown()
    except Exception: pass

def main():
    I.set_language("zh-CN")
    key=next(k for k,v in I._catalogs["zh-CN"].items() if v=="采集")
    rendered=I.tr(key)  # must exist, but is plain ID-tagged now | ZH: 词条存在；现在是带消息 ID 的 str 子类。
    tbl=QTableWidget(1,1); it=QTableWidgetItem("采集"); it.setData(Qt.UserRole,"custom"); tbl.setItem(0,0,it)
    cb=QComboBox(); cb.addItem("采集","custom")
    snap=I.capture_bindings(tbl)  # old display-text API intentionally returns no records | ZH: 旧显示文本 API 有意返回空记录。
    I.set_language("en-US"); I.apply_bindings(snap); app.processEvents()
    note("binding_preset_user_values_never_translated",
         snap==[] and it.text()=="采集" and cb.itemText(0)=="采集" and cb.itemData(0)=="custom" and str(rendered)=="采集",
         capture_len=len(snap),table=it.text(),combo=cb.itemText(0),data=cb.itemData(0))
    I.set_language("zh-CN")
    # message-ID tagged setter calls are captured explicitly and switch | ZH: 带消息 ID 的 setter 调用被显式捕获并随语言切换。
    I.begin_binding_capture()
    lbl=QLabel(); lbl.setText(I.tr("msg.9058a1c2c59e"))
    cc=QComboBox(); cc.addItem(I.tr("msg.9058a1c2c59e"),"x")
    th=QTableWidget(0,2); th.setHorizontalHeaderLabels([I.tr("msg.9058a1c2c59e"),"plain"])
    binds=I.end_binding_capture()
    I.set_language("en-US"); ch=I.apply_bindings(binds); app.processEvents()
    want=I._catalogs["en-US"]["msg.9058a1c2c59e"]
    ids=[b["parts"][0][0] for b in binds]
    note("binding_explicit_id_setters_switch_static",
         len(binds)==3 and ch==3 and lbl.text()==want and cc.itemText(0)==want and th.horizontalHeaderItem(0).text()==want and th.horizontalHeaderItem(1).text()=="plain" and all("msg." in x for x in ids),
         changed=ch,binds=len(binds),ids=ids,label=lbl.text())
    I.set_language("zh-CN")

    td=QTemporaryDir(); qs=QSettings(td.path()+"/s.ini",QSettings.IniFormat); qs.setValue("ui/language","zh-CN"); qs.sync()
    w=UI.MainWindow(qs); w.show(); app.processEvents()
    n0=len(w._text_bindings)
    page_before=w.page_title.text(); rec_before=w.record_btn.text()
    # after-init same-name replacement, should not be overwritten by stale binding | ZH: 初始化后同名替换：不得被旧绑定覆盖。
    w.page_title.setText("采集")
    # dynamic option inserted after capture (same text as a catalog entry) | ZH: 捕获后动态插入与词条同名的选项。
    w.hm_scale.addItem("采集","dynamic-user"); dyn_i=w.hm_scale.count()-1
    t2=QTableWidget(3,1,w); t2.setItem(0,0,QTableWidgetItem("采集")); t2.setItem(1,0,QTableWidgetItem("记录")); t2.setItem(2,0,QTableWidgetItem("采集"))
    t2.sortItems(0,Qt.DescendingOrder); order=[t2.item(i,0).text() for i in range(3)]
    w.set_language("en-US"); app.processEvents()
    static_switched = w.record_btn.text()!=rec_before and any(ord(c)>127 for c in rec_before) and w.record_btn.text()==I._catalogs["en-US"]["msg.9058a1c2c59e"]
    order2=[t2.item(i,0).text() for i in range(3)]
    note("binding_after_init_same_name_replacement_survives",
         w.page_title.text()=="采集" and page_before!=w.page_title.text() and w.page_title.text()!="Start",
         before=page_before, after=w.page_title.text())
    note("binding_dynamic_insert_same_name_survives", w.hm_scale.itemText(dyn_i)=="采集" and w.hm_scale.itemData(dyn_i)=="dynamic-user",
         dynamic_index=dyn_i,item=w.hm_scale.itemText(dyn_i))
    note("binding_sorted_table_values_survive", order==order2 and all(x in ("采集","记录") for x in order2), order=order, after=order2)
    note("binding_real_static_title_switched", static_switched and n0>50 and all(p.get("parts") for p in w._text_bindings),
         binding_count=n0, before=rec_before, after=w.record_btn.text())
    close(w)
    OUT.mkdir(parents=True,exist_ok=True); (OUT/"bilingual03_binding_result.json").write_text(json.dumps(res,ensure_ascii=False,indent=1),encoding="utf-8")
    print(json.dumps({k:v["passed"] for k,v in res.items()},ensure_ascii=False)); return 0 if res and all(v["passed"] for v in res.values()) else 1

if __name__=="__main__": raise SystemExit(main())
