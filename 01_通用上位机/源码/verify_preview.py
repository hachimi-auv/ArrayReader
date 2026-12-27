"ZH: 无头预览检查。不打开硬件。可选的 --shots 仅写入预览 PNG。\n\nEN: Headless preview checks. Does not open hardware. Optional --shots writes only preview PNGs."
import os
from pathlib import Path
import sys
os.environ['QT_QPA_PLATFORM']='offscreen'
os.environ.setdefault('QT_QPA_FONTDIR',str(Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'))
from preview import QApplication, Workbench, QSettings, QTemporaryDir, QTimer, Qt, Picker, LUT
from PySide6.QtTest import QTest
from catalog import BASE

def check():
    app=QApplication([])
    app.setStyle('Fusion')
    tmp=QTemporaryDir()
    assert tmp.isValid()
    ini=QSettings(tmp.path()+'/test.ini',QSettings.IniFormat)
    w=Workbench(ini)
    w.show()
    app.processEvents()
    snapshots=BASE/'08_验证'/'界面预览'
    save='--shots' in sys.argv
    if save:snapshots.mkdir(exist_ok=True)
    target=[c.name() for c in LUT]
    cases=[(1280,805,'graphite',0),(1093,554,'paper',1),(905,462,'lavender',2),
           (1190,725,'ocean',3),(1920,970,'contrast',0),(854,425,'contrast-light',1),
           (1152,650,'system',0)]
    for width,height,theme,index in cases:
        w.resize(width,height)
        w.tree.setCurrentItem(w.items[index])
        w.current=theme
        w.apply(theme)
        app.processEvents()
        assert w.width()==width and w.height()==height
        for ctrl in (w.themebtn,w.play,w.stat,w.dir,w.plot,w.search):
            assert ctrl.isVisible() and w.rect().contains(ctrl.mapTo(w,ctrl.rect().bottomRight()))
        assert w.plot.cfg is w.active and w.plot.area.width()>0
        assert [c.name() for c in LUT]==target
        snap=w.grab()
        if save and index in range(4) and theme not in ('system','contrast','contrast-light'):
            assert snap.save(str(snapshots/(theme+'.png')))
        QTest.mouseClick(w.plot,Qt.LeftButton,pos=w.plot.area.center().toPoint())
        assert abs(w.plot.i-w.plot.r//2)<=1 and abs(w.plot.j-w.plot.c//2)<=1
        w.toggle_dir()
        assert w.plot.dr==('FWD' if index==0 else 'REV')
        w.toggle_dir()
        assert w.plot.dr=='FWD'
        for page in (1,2,0):
            w.page(page)
            app.processEvents()
            assert not w.grab().isNull()
        print('OK',width,height,theme,w.active['id'])
    w.current='paper'
    w.apply('paper')
    w.plot.setFocus()
    w.activateWindow()
    app.processEvents()
    hits=[]
    def interact(confirm):
        p=app.activeModalWidget()
        if not isinstance(p,Picker):
            if p:p.reject()
            return
        try:
            p.edit.setText('深海')
            app.processEvents()
            hits.append(w.plot.colors==w.themes['ocean']['colors'])
            QTest.keyClick(p.edit,Qt.Key_Return if confirm else Qt.Key_Escape)
        finally:
            if p.isVisible():p.reject()
    for confirm in (False,True):
        w.activateWindow()
        w.plot.setFocus()
        app.processEvents()
        QTimer.singleShot(80,lambda ok=confirm:interact(ok))
        QTest.keyClick(w,Qt.Key_K,Qt.ControlModifier)
        QTest.keyClick(w,Qt.Key_T,Qt.ControlModifier)
        app.processEvents()
        assert w.current==('ocean' if confirm else 'paper')
        assert w.plot.colors==w.resolve(w.current)['colors']
    assert hits==[True,True] and ini.value('theme')=='ocean'
    w.activateWindow()
    app.processEvents()
    for key,item in [(Qt.Key_B,w.side),(Qt.Key_J,w.logframe)]:
        before=item.isHidden()
        QTest.keyClick(w,key,Qt.ControlModifier)
        app.processEvents()
        assert before!=item.isHidden()
    w.close()
    instance=Workbench(ini)
    assert instance.current=='ocean'
    instance.close()
    print('OK keyboard preview + cancel + commit + restore, side panel, logs, heatmap palette')

if __name__=='__main__':
    check()
