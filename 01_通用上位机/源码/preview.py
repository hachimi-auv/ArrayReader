"ZH: Array Reader • 离线主题和布局预览。仅本地模拟数据。\n\nEN: Array Reader • off-line theme and layout preview. Only local simulated data."
import math
import os
import sys
import json
from pathlib import Path
from PySide6.QtCore import (Qt, QSettings, QSize, QPointF, QRectF, QTimer, QEvent,
                            QStandardPaths, QTemporaryDir, Signal)
from PySide6.QtGui import (QColor, QIcon, QFont, QKeySequence, QPainter, QPainterPath, QPen,
                           QPixmap, QShortcut, QLinearGradient, QPalette)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
                QPushButton, QLabel, QFrame, QListWidget, QListWidgetItem, QDialog, QLineEdit,
                QPlainTextEdit, QSplitter, QComboBox, QSizePolicy, QTreeWidget, QTreeWidgetItem,
                QScrollArea, QAbstractItemView)
from catalog import load_catalog, load_themes

ICONS={
'logo':'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z',
'devices':'M3 4h14v12H3zM8 16v4M4 20h8M20 9h2v12h-7v-3',
'palette':'M12 3a9 9 0 1 0 0 18c4 0-2-6 3-6h3c6 0 4-12-6-12zM7 11h.5M10 7.5h.5M15 7.5h.5M18 11h.5',
'log':'M3 4h18v16H3zM6 9l3 3-3 3M12 15h5',
'wave':'M2 12h5l3-8 4 16 3-8h5',
'search':'M16 16l5 5M18 10.5a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0',
'map':'M3 5l6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16M15 5v16',
'play':'M7 4l13 8-13 8z',
'pause':'M8 5v14M16 5v14',
'reset':'M4 4v6h6M4 10a8.2 8.2 0 1 1 1 7',
'panel':'M3 4h18v16H3zM10 4v16',
}

def icon(name,color):
    svg=f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="{ICONS[name]}" fill="none" stroke="{color}" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/></svg>'
    pix=QPixmap(64,64)
    pix.fill(Qt.transparent)
    paint=QPainter(pix)
    QSvgRenderer(svg.encode()).render(paint)
    paint.end()
    return QIcon(pix)

def box(parent,vertical=False,margin=0,spacing=0):
    layout=(QVBoxLayout if vertical else QHBoxLayout)(parent)
    layout.setContentsMargins(margin,margin,margin,margin)
    layout.setSpacing(spacing)
    return layout

def widget(name=''):
    w=QFrame()
    w.setObjectName(name)
    return w

def label(text,name=''):
    t=QLabel(text)
    t.setObjectName(name)
    return t

def style(c):
    return """
    QWidget {background:%(bg)s;color:%(text)s;font-family:"Microsoft YaHei UI","Segoe UI";font-size:10pt;}
    QFrame#work,QFrame#details,QFrame#log,QPlainTextEdit,QDialog,QListWidget{background:%(panel)s;}
    QLabel,QPushButton {background:transparent;}
    QFrame#top{background:%(top)s;border-bottom:1px solid %(border)s;}
    QFrame#rail{background:%(nav)s;border-right:1px solid %(border)s;}
    QPushButton{border:1px solid transparent;padding:4px 7px;border-radius:3px;}
    QPushButton:hover,QTreeWidget::item:hover{background:%(selected)s;color:%(text)s;}
    QPushButton:focus,QLineEdit:focus,QComboBox:focus{border:1px solid %(accent)s;}
    QPushButton#railButton{border:0;border-left:2px solid transparent;border-radius:0;padding:0;}
    QPushButton#railButton:checked{border-color:%(accent)s;background:%(selected)s;}
    QPushButton#paletteButton{border:1px solid %(border)s;background:%(panel)s;color:%(weak)s;padding:3px 10px;}
    QPushButton#paletteButton:hover{border-color:%(accent)s;}
    QPushButton#mainAction{background:%(accent)s;color:%(onAccent)s;font-weight:600;padding:4px 12px;}
    QPushButton#mainAction:hover{border:1px solid %(onAccent)s;}
    QPushButton#tab{border:0;border-top:2px solid transparent;border-right:1px solid %(border)s;border-radius:0;padding:7px 16px;}
    QPushButton#tab:checked{background:%(panel)s;border-top-color:%(accent)s;}
    QTreeWidget,QListWidget,QPlainTextEdit,QScrollArea {border:0;outline:0;}
    QTreeWidget::item {padding:5px 1px;}
    QTreeWidget::item:selected,QListWidget::item:selected{background:%(selected)s;color:%(text)s;}
    QListWidget::item {padding:7px;}
    QTreeWidget:focus {border:1px solid %(accent)s;}
    QLineEdit,QComboBox{padding:4px 6px;border:1px solid %(border)s;border-radius:3px;background:%(panel)s;}
    QComboBox QAbstractItemView{selection-background-color:%(selected)s;selection-color:%(text)s;}
    QSplitter::handle {background:%(border)s;}
    QSplitter::handle:hover {background:%(accent)s;}
    QFrame#details {border-left:1px solid %(border)s;}
    QFrame#log{border-top:1px solid %(border)s;}
    QLabel#heading{font-weight:600;font-size:10pt;}
    QLabel#small{color:%(weak)s;font-size:9pt;}
    QLabel#figure{font-family:Consolas;font-weight:600;font-size:18pt;}
    QLabel#badge{color:%(text)s;background:%(selected)s;border:1px solid %(border)s;border-radius:4px;padding:3px 7px;}
    QFrame#status{background:%(status)s;border-top:1px solid %(border)s;}
    QFrame#status QLabel,QFrame#status QPushButton{font-size:9pt;color:%(onStatus)s;padding:2px 5px;}
    QFrame#status QPushButton:hover{color:%(text)s;background:%(selected)s;}
    QPlainTextEdit {font-family:Consolas,"Microsoft YaHei UI";font-size:9pt;}
    QToolTip{color:%(text)s;background:%(panel)s;border:1px solid %(border)s;}
    QDialog{border:1px solid %(border)s;}
    """ % c

# This fixed palette encodes kΩ, independent of the application theme. | ZH: 该固定调色板对 kΩ 进行编码，与应用程序主题无关。.
STOPS=['#35286D','#305398','#177DA3','#22A79A','#69C781','#CDE567','#FFF3A1']
def shade(x):
    f=min(1,max(0,x))*(len(STOPS)-1)
    k=min(int(f),len(STOPS)-2)
    a,b=QColor(STOPS[k]),QColor(STOPS[k+1])
    return QColor(*(round(a.getRgb()[i]+(b.getRgb()[i]-a.getRgb()[i])*(f-k)) for i in range(3)))
LUT=[shade(i/255) for i in range(256)]

class Plot(QWidget):
    changed=Signal()
    def __init__(self):
        super().__init__()
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(140,120)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.colors={}
        self.mode=0
        self.area=QRectF()
        self.history=[]
        self.t=0
        self.dr='FWD'
        self.selection={}
    def setplan(self,p):
        self.cfg=p
        self.r,self.c=p['rows'],p['cols']
        self.i,self.j=self.selection.get(p['id'],(round(self.r*.43),round(self.c*.36)))
        self.grid=[((j+.5)/self.c,(i+.5)/self.r) for i in range(self.r) for j in range(self.c)]
        self.history.clear()
        self.compute()
    def compute(self):
        time=self.t/15
        x0=.35+.047*math.sin(time)
        y0=.43+.05*math.cos(.9*time)
        def sample(x,y):
            a=math.exp(-((x-x0)**2/.033+(y-y0)**2/.062))
            b=.75*math.exp(-((x-.7)**2/.019+(y-.64)**2/.022))
            return round(10-7.7*max(a,b),3)
        self.data=[sample(x,y) for x,y in self.grid]
        self.note()
    def note(self):
        self.val=self.data[self.i*self.c+self.j]
        self.history.append(self.val)
        self.history=self.history[-160:]
        self.changed.emit()
        self.update()
    def select(self,i,j):
        self.i=max(0,min(self.r-1,i))
        self.j=max(0,min(self.c-1,j))
        self.selection[self.cfg['id']]=(self.i,self.j)
        self.history.clear()
        self.note()
    def mousePressEvent(self,e):
        a=self.area
        if self.mode==0 and a.contains(e.position()):
            self.select(int((e.position().y()-a.top())*self.r/a.height()),
                        int((e.position().x()-a.left())*self.c/a.width()))
    def keyPressEvent(self,e):
        d={Qt.Key_Left:(0,-1),Qt.Key_Right:(0,1),Qt.Key_Up:(-1,0),Qt.Key_Down:(1,0)}
        if e.key() in d:
            x,y=d[e.key()]
            self.select(self.i+x,self.j+y)
        else:
            super().keyPressEvent(e)
    def paintEvent(self,event):
        q=QPainter(self)
        try:
            self.draw(q)
        finally:
            q.end()
    def draw(self,q):
        c=self.colors
        if not c or not hasattr(self,'cfg'):return
        w,h=self.width(),self.height()
        q.fillRect(self.rect(),QColor(c['panel']))
        def caption(x,y,text,fg='weak',wid=64):
            q.setPen(QColor(c[fg]))
            q.drawText(QRectF(x-wid/2,y-11,wid,22),Qt.AlignCenter,text)
        if self.mode==2:
            b=self.cfg['board']
            values=[('板型',b['board_id']+'   /   '+b['revision']),('读出方案',self.cfg['scheme']['label']),
                    ('阵列',f'{self.r} 行 × {self.c} 列'),('协议',b['protocol']+'    ·    R16'),
                    ('接线',self.cfg['wiring']),('可选方向','  /  '.join(b['directions'])),
                    ('数据来源','模拟函数    ·    无硬件访问')]
            step=min(42,h/len(values))
            for k,(title,text) in enumerate(values):
                caption(w*.22,step*(k+.5),title,wid=w*.32)
                caption(w*.63,step*(k+.5),text,'text',w*.66)
            return
        if self.mode==1:
            width=w-85
            for m in range(5):
                y=20+(h-65)*m/4
                q.setPen(QColor(c['border']))
                q.drawLine(QPointF(55,y),QPointF(w-24,y))
                caption(28,y,str(10-m*2))
            caption(w/2,h-17,'最近 160 个模拟样本   ·   kΩ',wid=w)
            path=QPainterPath()
            for k,v in enumerate(self.history):
                pt=QPointF(55+width*(160-len(self.history)+k)/159,20+(10-v)*(h-65)/8)
                if k:path.lineTo(pt)
                else:path.moveTo(pt)
            q.setRenderHint(QPainter.Antialiasing)
            q.setPen(QPen(QColor(c['ok']),2))
            q.drawPath(path)
            if self.history:q.drawEllipse(pt,3,3)
            return
        cell=min((w-108)/self.c,(h-53)/self.r)
        left=(w-cell*self.c-40)/2
        top=(h-cell*self.r+9)/2
        a=self.area=QRectF(left,top,cell*self.c,cell*self.r)
        for i in range(self.r):
            y=top+i*cell
            if i%max(1,math.ceil(22/cell))==0:
                caption(left-22,y+cell/2,str(i+1))
            for j in range(self.c):
                x=left+j*cell
                if i==0 and j%max(1,math.ceil(29/cell))==0:caption(x+cell/2,top-16,str(j+1))
                v=self.data[i*self.c+j]
                color=LUT[round((v-2)*255/8)]
                rect=QRectF(x,y,cell-(cell>=10),cell-(cell>=10))
                q.fillRect(rect,color)
                if cell>=41:
                    q.setPen(QColor('#FFFFFF' if v<5.7 else '#111620'))
                    q.drawText(rect,Qt.AlignCenter,f'{v:.1f}')
        x,y=left+self.j*cell,top+self.i*cell
        r=QRectF(x,y,max(4,cell-1),max(4,cell-1))
        for stroke,sz in [('#161616',4),('#FFFFFF',2)]:
            q.setPen(QPen(QColor(stroke),sz))
            q.drawRect(r)
        gx=a.right()+17
        grad=QLinearGradient(gx,a.bottom(),gx,top)
        for k,val in enumerate(STOPS):grad.setColorAt(k/(len(STOPS)-1),QColor(val))
        q.fillRect(QRectF(gx,top,10,a.height()),grad)
        n=4 if a.height()>135 else 2
        for k in range(n+1):caption(gx+29,top+a.height()*k/n,str(10-8*k//n))
        caption(gx+10,top-16,'kΩ')

class Picker(QDialog):
    def __init__(self,win,theme):
        super().__init__(win, Qt.Dialog | Qt.FramelessWindowHint)
        self.win=win
        self.theme=theme
        self.setWindowTitle('颜色主题' if theme else '命令面板')
        self.edit=QLineEdit()
        self.edit.setPlaceholderText('选择颜色主题 · ↑ ↓ 预览，Enter 确定，Esc 取消' if theme else '输入命令名称或关键字')
        self.items=QListWidget()
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.source=win.names() if theme else {key:key for key in win.commands}
        lay=box(self,True,7,5)
        lay.addWidget(self.edit)
        lay.addWidget(self.items)
        self.resize(min(510,win.width()-24),min(344,win.height()-68))
        self.edit.installEventFilter(self)
        self.edit.textChanged.connect(self.filter)
        self.edit.returnPressed.connect(self.confirm)
        self.items.currentItemChanged.connect(self.preview)
        self.items.itemClicked.connect(self.confirm)
        self.items.itemActivated.connect(self.confirm)
        self.choice=None
        self.filter('')
        self.edit.setFocus()
    def eventFilter(self,obj,e):
        if obj==self.edit and e.type()==QEvent.KeyPress and e.key() in (Qt.Key_Up,Qt.Key_Down):
            if self.items.count():
                self.items.setCurrentRow((self.items.currentRow()+(1 if e.key()==Qt.Key_Down else -1))%self.items.count())
            return True
        return super().eventFilter(obj,e)
    def filter(self,s):
        self.items.blockSignals(True)
        self.items.clear()
        cur=0
        for key,n in self.source.items():
            if s.casefold() not in (n+' '+key).casefold():continue
            item=QListWidgetItem(n+('    ✓' if self.theme and key==self.win.current else ''))
            item.setData(Qt.UserRole,key)
            if self.theme:
                co=self.win.resolve(key)['colors']
                px=QPixmap(36,16)
                px.fill(QColor(co['bg']))
                q=QPainter(px)
                for i,k in enumerate(['accent','selected','status']):
                    q.fillRect(i*12,0,12,16,QColor(co[k]))
                q.end()
                item.setIcon(QIcon(px))
            self.items.addItem(item)
            if self.theme and key==self.win.current:cur=self.items.count()-1
        self.items.blockSignals(False)
        if self.items.count():self.items.setCurrentRow(cur)
        elif self.theme:self.win.apply(self.win.current)
    def preview(self,item):
        if self.theme and item:self.win.apply(item.data(Qt.UserRole))
    def confirm(self,*args):
        if self.items.currentItem():
            self.choice=self.items.currentItem().data(Qt.UserRole)
            self.accept()

class Workbench(QMainWindow):
    def __init__(self,settings):
        super().__init__()
        self.setWindowTitle('Array Reader    ·    离线预览')
        self.cfg=settings
        self.themes=load_themes()
        self.profiles=load_catalog()
        self.buttons={}
        self.current=settings.value('theme','system')
        if self.current not in self.names():self.current='system'
        self.playing=False
        self.active=None
        self.sidebar_choice=None
        self.logs_choice=None
        self.old_mode=None
        self.shortcuts=[]
        self.setMinimumSize(560,340)
        self.setCentralWidget(widget())
        main=box(self.centralWidget(),True)
        def bar(parent,name,vertical=False,margin=0,spacing=0):
            frame=widget(name)
            parent.addWidget(frame)
            return frame,box(frame,vertical,margin,spacing)
        def btn(parent,txt,ico,tip,callback,role=''):
            b=QPushButton(txt)
            b.setObjectName(role)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setAutoDefault(False)
            b.clicked.connect(lambda chk=False:callback())
            parent.addWidget(b)
            if ico:self.buttons[b]=ico
            if role=='railButton':b.setFixedSize(45,46); b.setIconSize(QSize(22,22))
            return b
        self.top,top=bar(main,'top',False,5,5)
        self.logo=btn(top,' Array Reader','logo','显示设备与配置',self.toggle_side)
        self.search=btn(top,'搜索命令    Ctrl+Shift+P','search','命令面板  Ctrl+Shift+P',lambda:self.pick(False),'paletteButton')
        top.setStretch(1,1)
        self.themebtn=btn(top,'主题','palette','颜色主题  Ctrl+K Ctrl+T',lambda:self.pick(True))
        self.badge=label('离线模拟','badge')
        top.addWidget(self.badge)
        self.play=btn(top,'播放','play','播放或暂停模拟数据',self.toggle_run,'mainAction')
        body,bodylay=bar(main,'')
        main.setStretch(1,1)
        rail,rl=bar(bodylay,'rail',True)
        self.devices=btn(rl,'','devices','配置资源管理器  Ctrl+B',self.toggle_side,'railButton')
        self.devices.setCheckable(True)
        btn(rl,'','search','命令面板',lambda:self.pick(False),'railButton')
        btn(rl,'','wave','选点趋势',lambda:self.page(1),'railButton')
        btn(rl,'','map','读出配置',lambda:self.page(2),'railButton')
        rl.addStretch()
        btn(rl,'','log','切换输出面板  Ctrl+J',self.toggle_log,'railButton')
        btn(rl,'','palette','颜色主题',lambda:self.pick(True),'railButton')
        self.split=QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(2)
        bodylay.addWidget(self.split,1)
        self.side=widget()
        self.side.setMinimumWidth(165)
        self.side.setMaximumWidth(340)
        side=box(self.side,True,8,5)
        side.addWidget(label('资源管理器','small'))
        self.tree=QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(13)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tree.setMinimumHeight(88)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        side.addWidget(self.tree,1)
        self.items=[]
        roots={}
        for key,p in sorted(self.profiles.items(),key=lambda kv:kv[1]['rows']*kv[1]['cols']):
            title='L1  ·  固定前端' if p['board']['geometry'] else 'SIM  ·  双向前端'
            if title not in roots:
                root=QTreeWidgetItem(self.tree,[title])
                root.setFlags(root.flags() & ~Qt.ItemIsSelectable)
                roots[title]=root
            text=f"{p['title']}    {p['rows']}×{p['cols']}"
            child=QTreeWidgetItem(roots[title],[text])
            child.setToolTip(0,text+'  ·  '+p['scheme']['label'])
            child.setData(0,Qt.UserRole,key)
            self.items.append(child)
        self.tree.expandAll()
        self.tree.currentItemChanged.connect(self.choose)
        self.sideinfo=label('','small')
        self.sideinfo.setWordWrap(True)
        side.addWidget(self.sideinfo)
        self.split.addWidget(self.side)
        right=widget()
        self.split.addWidget(right)
        self.split.setStretchFactor(1,1)
        self.split.setSizes([226,870])
        rightlay=box(right,True)
        tabline,tabs=bar(rightlay,'')
        self.tabs=[]
        for i,n in enumerate(['电阻热图','选点趋势','读出配置']):
            t=btn(tabs,n,None,n,lambda i=i:self.page(i),'tab')
            t.setCheckable(True)
            self.tabs.append(t)
        tabs.addStretch()
        self.dir=btn(tabs,'行发列收',None,'切换模拟扫描方向',self.toggle_dir)
        self.vert=QSplitter(Qt.Vertical)
        self.vert.setHandleWidth(3)
        self.vert.setChildrenCollapsible(False)
        rightlay.addWidget(self.vert,1)
        area=widget('work')
        self.vert.addWidget(area)
        area_l=box(area,True)
        self.crumb=label('','small')
        self.crumb.setMargin(7)
        area_l.addWidget(self.crumb)
        field=QHBoxLayout()
        area_l.addLayout(field,1)
        self.plot=Plot()
        field.addWidget(self.plot,1)
        self.details=widget('details')
        field.addWidget(self.details)
        self.details.setFixedWidth(202)
        dl=box(self.details,True,15,8)
        dl.addWidget(label('检查器   /   选中测点','small'))
        self.coord=label('','heading')
        self.number=label('','figure')
        self.ports=label('','small')
        for v in [self.coord,self.number,self.ports]:dl.addWidget(v)
        dl.addSpacing(13)
        dl.addWidget(label('全阵列范围','small'))
        self.range=label('')
        dl.addWidget(self.range)
        dl.addStretch(1)
        self.help=label('单击热图固定测点\n方向键移动选区\n\nCtrl+K  Ctrl+T  颜色主题\nCtrl+B  切换侧栏\nCtrl+J  切换日志','small')
        dl.addWidget(self.help)
        self.logframe=widget('log')
        self.vert.addWidget(self.logframe)
        logs=box(self.logframe,True,3)
        loghead=QHBoxLayout()
        logs.addLayout(loghead)
        loghead.addWidget(label('  输出  /  离线模拟','small'))
        loghead.addStretch()
        btn(loghead,'清空',None,'清空输出视图',lambda:self.log.clear())
        btn(loghead,'收起',None,'收起输出面板',self.toggle_log)
        self.log=QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMinimumHeight(38)
        self.log.setMaximumBlockCount(120)
        logs.addWidget(self.log)
        self.vert.setStretchFactor(0,1)
        self.vert.setSizes([540,110])
        status,sb=bar(main,'status')
        self.stat=label('')
        self.stat.setMinimumWidth(0)
        self.stat.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        sb.addWidget(self.stat,1)
        self.stheme=btn(sb,'主题',None,'切换颜色主题',lambda:self.pick(True))
        btn(sb,'输出',None,'切换输出',self.toggle_log)
        self.commands={'首选项 · 颜色主题    Ctrl+K Ctrl+T':lambda:self.pick(True),
                       '视图 · 资源管理器    Ctrl+B':self.toggle_side,
                       '视图 · 输出面板    Ctrl+J':self.toggle_log,
                       '视图 · 恢复默认布局':self.restore,
                       '模拟 · 播放 / 暂停':self.toggle_run,
                       '模拟 · 切换方向':self.toggle_dir}
        for i,t in enumerate(self.tabs):self.commands['视图 · '+t.text()]=lambda i=i:self.page(i)
        for item in self.items:self.commands['打开配置 · '+item.text(0)]=lambda item=item:self.tree.setCurrentItem(item)
        for key,cb in [('Ctrl+K, Ctrl+T',lambda:self.pick(True)),('Ctrl+Shift+P',lambda:self.pick(False)),
                       ('Ctrl+B',self.toggle_side),('Ctrl+J',self.toggle_log),('Ctrl+,',lambda:self.pick(True))]:
            shortcut=QShortcut(QKeySequence(key),self)
            shortcut.activated.connect(cb)
            self.shortcuts.append(shortcut)
        self.timer=QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.plot.changed.connect(self.metrics)
        self.plot.setFocus()
        self.tree.setCurrentItem(self.items[0])
        self.page(0)
        self.apply(self.current)
        QApplication.styleHints().colorSchemeChanged.connect(self.system_change)
        self.log.appendPlainText('  [预览]  仅合成演示，不访问串口或 USB。通过颜色主题菜单体验实时预览。')
        room=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1320,int(room.width()*.92)),min(840,int(room.height()*.88)))
        self.arrange()
        self.split.setSizes([224,max(400,self.width()-270)])

    def names(self):
        ids=['graphite','paper','lavender','ocean','contrast','contrast-light']
        order=list(dict.fromkeys(ids+list(self.themes)))
        return {'system':'跟随系统 · 浅色 / 深色',**{key:self.themes[key]['name'] for key in order if key in self.themes}}
    def resolve(self,key):
        if key=='system':
            key='graphite' if QApplication.styleHints().colorScheme()==Qt.ColorScheme.Dark else 'paper'
        return self.themes[key]
    def system_change(self,*args):
        if self.current=='system':QTimer.singleShot(0,lambda:self.apply(self.current))
    def apply(self,key):
        c=self.resolve(key)['colors']
        self.plot.colors=c
        self.setStyleSheet(style(c))
        self.setWindowIcon(icon('logo',c['accent']))
        for b,n in self.buttons.items():
            b.setIcon(icon(n,c['onAccent'] if b==self.play else c['text']))
        self.stheme.setText(self.names()[key].split(' · ')[-1] if key!='system' else '跟随系统')
        self.plot.update()
    def pick(self,theme):
        picker=Picker(self,theme)
        picker.move(self.mapToGlobal(self.rect().topLeft())+QPointF((self.width()-picker.width())/2,38).toPoint())
        picker.exec()
        key=picker.choice
        picker.deleteLater()
        if theme:
            if key:
                self.current=key
                self.cfg.setValue('theme',key)
                self.cfg.sync()
                self.log.appendPlainText('  [外观]  '+self.names()[key])
            self.apply(self.current)
        elif key:
            QTimer.singleShot(0,self.commands[key])
    def choose(self,item,*args):
        if not item or not item.data(0,Qt.UserRole):return
        self.active=self.profiles[item.data(0,Qt.UserRole)]
        p=self.active
        self.plot.dr='FWD'
        self.plot.t=0
        self.plot.setplan(p)
        self.update_dir()
        self.sideinfo.setText(f"{p['board_id']}  /  {p['revision']}\n{p['scheme']['label']}\n\n工作区 · 离线示例")
        self.log.appendPlainText(f"  [配置]  {p['id']}   {p['rows']} × {p['cols']}   {p['scheme']['label']}")
    def update_dir(self):
        can='REV' in self.active['board']['directions']
        self.dir.setEnabled(can)
        self.dir.setText(('行发列收' if self.plot.dr=='FWD' else '列发行收')+('  ⇄' if can else ' · 固定'))
        self.metrics()
    def toggle_dir(self):
        if 'REV' not in self.active['board']['directions']:
            self.log.appendPlainText('  [提示]  当前板固定行驱动，正负极性与方向独立。')
            return
        self.plot.dr='REV' if self.plot.dr=='FWD' else 'FWD'
        self.plot.history.clear()
        self.plot.note()
        self.update_dir()
        self.log.appendPlainText('  [方向]  '+self.dir.text()+'   保留逻辑坐标，趋势重新开始。')
    def metrics(self):
        g=self.plot
        r,c=g.i,g.j
        self.coord.setText(f'R{r+1:02}  /  C{c+1:02}')
        self.number.setText(f'{g.val:.3f} kΩ')
        x,y=g.cfg['rp'][r],g.cfg['cp'][c]
        if g.dr=='REV':x,y=y,x
        self.ports.setText('固定行列    ·    R16' if x is None else f'驱动 P{x}    →    接收 P{y}')
        self.range.setText(f'{min(g.data):.2f} – {max(g.data):.2f} kΩ')
        self.stat.setText(f"  {g.cfg['id']}   |   {g.dr}   |   R{r+1} C{c+1}    {g.val:.3f} kΩ    |    "+('模拟播放中' if self.playing else '模拟已暂停'))
        self.crumb.setText(f"  {g.cfg['title']}   /   {g.r} × {g.c}   /   R{r+1} C{c+1}    {g.val:.3f} kΩ")
    def page(self,index):
        self.plot.mode=index
        for k,t in enumerate(self.tabs):t.setChecked(k==index)
        self.plot.update()
    def toggle_run(self):
        self.playing=not self.playing
        if self.playing:self.timer.start(66)
        else:self.timer.stop()
        self.play.setText('暂停' if self.playing else '播放')
        self.buttons[self.play]='pause' if self.playing else 'play'
        self.play.setIcon(icon(self.buttons[self.play],self.plot.colors['onAccent']))
        self.metrics()
    def tick(self):
        self.plot.t+=1
        self.plot.compute()
    def toggle_side(self):
        self.sidebar_choice=self.side.isHidden()
        self.arrange()
    def toggle_log(self):
        self.logs_choice=self.logframe.isHidden()
        self.arrange()
    def restore(self):
        self.sidebar_choice=None
        self.logs_choice=None
        self.split.setSizes([226,870])
        self.vert.setSizes([540,110])
        self.arrange()
    def resizeEvent(self,e):
        super().resizeEvent(e)
        if hasattr(self,'tabs'):self.arrange()
    def arrange(self):
        width,height=self.width(),self.height()
        small=width<1000 or height<540
        cramped=width<795
        state=(small,cramped,height<650)
        if state!=self.old_mode:
            self.sidebar_choice=None
            self.logs_choice=None
            self.old_mode=state
        side_visible=self.sidebar_choice if self.sidebar_choice is not None else not small
        self.side.setVisible(side_visible)
        self.devices.setChecked(side_visible)
        self.logframe.setVisible(self.logs_choice if self.logs_choice is not None else (height>=650 and width>=900))
        self.details.setVisible(width>1110 and height>=580)
        self.help.setVisible(height>=710)
        self.sideinfo.setVisible(height>=480)
        self.logo.setText(' Array Reader' if not cramped else '')
        self.search.setText('搜索命令    Ctrl+Shift+P' if not cramped else '命令')
        for b,n in zip(self.tabs,['热图','趋势','配置'] if cramped or (small and side_visible) else ['电阻热图','选点趋势','读出配置']):
            b.setText(n)
        self.side.setMaximumWidth(176 if cramped else 340)
        if cramped:self.split.setSizes([169,600])

def launch():
    if '--self-check' in sys.argv:
        os.environ['QT_QPA_PLATFORM']='offscreen'
        os.environ.setdefault('QT_QPA_FONTDIR',str(Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'))
    app=QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setOrganizationName('ArrayLab')
    app.setApplicationName('ArrayReaderPreview')
    selfcheck='--self-check' in sys.argv
    temp=QTemporaryDir() if selfcheck else None
    folder=Path(temp.path() if temp else QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation))
    folder.mkdir(parents=True,exist_ok=True)
    win=Workbench(QSettings(str(folder/'preview.ini'),QSettings.IniFormat))
    win.show()
    if selfcheck:
        app.processEvents()
        for ident in win.names():
            win.apply(ident)
            app.processEvents()
            if win.grab().isNull():return 3
        for item in win.items:
            win.tree.setCurrentItem(item)
            win.tick()
            if win.plot.cfg['id'] != item.data(0,Qt.UserRole):return 4
        win.close()
        return 0
    return app.exec()

if __name__=='__main__':
    sys.exit(launch())
