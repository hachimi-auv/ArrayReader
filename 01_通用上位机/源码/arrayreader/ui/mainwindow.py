"ZH: ArrayReader 主工作台窗口。\n\n所有板配置文件的一个通用窗口。  这里没有硬件写入：真实\n会话仅发送协议读取命令；从未提供固件安装\n对于没有经过验证的更新功能的主板。\n\nEN: ArrayReader main workbench window.\n\nOne generic window for all board profiles.  No hardware writes here: real\nsessions send protocol read commands only; firmware install is never offered\nfor a board without verified update capability."
from __future__ import annotations
from ..i18n import tr as _tr
from .. import i18n as _i18n

import html
import json
import math
import os
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path

import numpy as np

from PySide6.QtCore import (Qt, QTimer, QSettings, QPointF, QRectF, QSize, QUrl,
                            QStandardPaths, QEvent, QLocale)
from PySide6.QtGui import (QAction, QColor, QFont, QKeySequence, QShortcut, QPainter,
                           QPixmap, QImage, QGuiApplication, QDesktopServices)
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QPushButton, QLabel, QFrame, QSplitter, QTreeWidget, QTreeWidgetItem,
    QPlainTextEdit, QComboBox, QCheckBox, QSlider, QStackedWidget, QScrollArea, QListWidget,
    QListWidgetItem, QFileDialog, QDialog, QLineEdit, QTableWidget, QTableWidgetItem,
    QTextBrowser, QDoubleSpinBox, QSpinBox, QToolButton, QMenu, QHeaderView,
    QAbstractItemView, QFormLayout, QSizePolicy)

from .. import protocol as P
from .. import r16
from .. import resources
from .. import demo as demo_module
from .. import firmware as F
from .. import calibration as calib
from ..semver import parse_semver
from .. import recorder as recmod
from .. import simulator as simmod
from ..engine import Engine, BoardRecord, TempState
from ..firmware_service import FirmwareService
from .theme import (load_all as load_themes, theme_names, resolve, icon,
                    stylesheet as theme_qss)
from .widgets import HeatmapWidget, LinePlot
from ..version import APP_NAME, APP_VERSION, PROTOCOL_VERSION, ORGANIZATION


# ZH: 构造函数若收到 tr() 的带消息-ID 字符串则记录显式绑定；普通用户字符串不会。
# EN: Constructors record an explicit binding only when given a message-ID-tagged tr() string; plain user text never binds.
def _record_ctor_text(widget, kind, args, kwargs):
    for a in list(args) + list(kwargs.values()):
        _i18n.record_translated_binding(widget, kind, None, a)


class _BoundQLabel(QLabel):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _record_ctor_text(self, "text", args, kwargs)


class _BoundQPushButton(QPushButton):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _record_ctor_text(self, "text", args, kwargs)


class _BoundQCheckBox(QCheckBox):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _record_ctor_text(self, "text", args, kwargs)


QLabel = _BoundQLabel
QPushButton = _BoundQPushButton
QCheckBox = _BoundQCheckBox

PAGE_WELCOME, PAGE_HEAT, PAGE_TREND, PAGE_CAL, PAGE_REC, PAGE_HEALTH, PAGE_DIAG, PAGE_FW, PAGE_HELP = range(9)
PAGE_NAMES = [_tr("msg.79cc871ca992"), _tr("msg.bc43f84d3913"), _tr("msg.376df657e6c7"), _tr("msg.a2ae3ee8e5d2"), _tr("msg.9058a1c2c59e"), _tr("msg.28ff5ffe95bb"), _tr("msg.e0b478941707"), _tr("msg.77cbfc012be0"), _tr("msg.adf465ebf0e6")]
PAGE_TITLES = [_tr("msg.79cc871ca992"), _tr("msg.66606228cf51"), _tr("msg.d261a2c42b5c"), _tr("msg.992ad26bdbfa"), _tr("msg.014a69a35799"), _tr("msg.de62d2da5d06"),
               _tr("msg.e0b478941707"), _tr("msg.7cd8dfb23fa9"), _tr("msg.adf465ebf0e6")]

STATE_CN = {
    "idle": _tr("msg.c51d50bc7305"), "starting": _tr("msg.7e0798ca5201"), "waiting_first": _tr("msg.296088b7cb72"),
    "capturing": _tr("msg.b5de8dcb9458"), "stopping": _tr("msg.5ca83fba6dc0"), "stop_unconfirmed": _tr("msg.42ef8b15a878"),
    "lost": _tr("msg.dba858337545"), "disconnected": _tr("msg.3ed4150b7e9e"),
}
TEMP_STATUS_CN = {0: _tr("msg.ad385d382a9a"), 1: _tr("msg.fb0309dda465"), 2: _tr("msg.38093d864b7e"), 3: _tr("msg.92ef5e7e19e1"), 4: _tr("msg.3f576cf3135a"),
                  5: _tr("msg.f62884129e00"), 6: _tr("msg.1354374f768e"), -1: _tr("msg.1895545a3c86")}
TEMP_KIND_NAME = {1: _tr("msg.c8b5d759d78d"), 2: _tr("msg.8f4d904f89f6"), 3: _tr("msg.e9863004f345"), 4: _tr("msg.31bfce0c0b64"), 5: _tr("msg.a2f2c9ecfff2")}


def fmt_time(ts=None) -> str:
    return datetime.fromtimestamp(ts if ts else time.time()).strftime("%H:%M:%S")


def fmt_age(sec: float) -> str:
    if sec is None:
        return "—"
    if sec < 1.5:
        return _tr("msg.1ea4b1380c79", _0=sec)
    if sec < 120:
        return _tr("msg.76fd4c1dac68", _0=sec)
    return _tr("msg.be445534b585", _0=sec / 60)


def short_uid(uid_hex: str) -> str:
    return uid_hex[-4:] if uid_hex else "----"


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None, *, engine: Engine | None = None,
                 firmware_service: FirmwareService | None = None, language: str | None = None):
        super().__init__()
        self.settings = settings if settings is not None else QSettings(
            QSettings.IniFormat)
        # ZH: 首个窗口创建前解析语言，避免闪出另一种语言。
        # EN: Resolve language before the first window exists so no wrong-language flash occurs.
        saved_lang = str(self.settings.value('ui/language', '') or '')
        ov = self._read_language_override()
        chosen_lang, self.language_source = _i18n.choose_startup_language(
            saved=saved_lang, installer=self._read_installer_language(),
            system=QLocale.system().name(), forced=language, override=ov)
        _i18n.set_language(chosen_lang)
        if self.language_source == 'override' and language is None:
            # ZH: 升级时勾选“同时修改应用语言”的明确意愿 → 写为显式偏好并消费一次性文件。
            # EN: Explicit installer upgrade choice → persist as saved preference, consume one-shot file.
            self.settings.setValue('ui/language', chosen_lang); self.settings.sync()
            try:
                p = self._install_language_file().with_name('language_override.txt')
                if p.is_file(): p.unlink()
            except Exception:
                pass
        self.themes = load_themes()
        self._theme_resource_warning = ""
        self._theme_resource_problem = None
        self._theme_resource_errors = list(getattr(resources, "THEME_LOAD_ERRORS", []))
        if not self.themes:
            # ZH: 资源缺失时使用编译进程序的最小主题（不再是同色占位），并明确提示。
            # EN: With missing resources use compiled-in minimal themes (not all-grey placeholders) and warn.
            from . import theme as theme_mod
            self.themes = theme_mod.minimal_themes()
            self._theme_resource_problem = ("missing", 0)
            self._theme_resource_warning = _tr("ui.theme.fallback_missing")
        elif len(self.themes) < 6:
            self._theme_resource_problem = ("partial", len(self.themes))
            self._theme_resource_warning = _tr("ui.theme.fallback_partial", _0=len(self.themes))
        elif self._theme_resource_errors:
            self._theme_resource_problem = ("errors", len(self._theme_resource_errors))
            self._theme_resource_warning = _tr("ui.theme.fallback_errors", _0=", ".join(self._theme_resource_errors))
        self.theme_id = str(self.settings.value("theme", "system") or "system")
        if self.theme_id not in self.themes and self.theme_id != "system":
            self.theme_id = "system"
        self.colors = {}
        self.engine = engine or Engine()
        cache_root = Path(QStandardPaths.writableLocation(QStandardPaths.AppLocalDataLocation)
                          or (Path.home() / ".arrayreader"))
        self.fw = firmware_service or FirmwareService(cache_root / "firmware")
        self.page = PAGE_WELCOME
        self.selected_key = None
        self.capture_settings = {}
        self.curve = None
        self._auto_check_serial = None
        self._auto_check_attempt = 0.0
        self._board_profiles = self._load_board_profiles()
        self.demo = None
        self.demo_session_i = 0
        self.recording = None
        self.replay_t = 0.0
        self.replay_playing = False
        self.replay_last = 0.0
        self.replay_index = 0
        self._tree_sig = None
        self._last_log_no = 0
        self._log_lines = []
        self._draw_times = deque(maxlen=300)
        self._tick_n = 0
        self._closed = False
        self._help_entries = []
        self._help_loaded = False
        self._help_current_id = None
        self._force_tree = True
        self._last_fw_ctx_sig = None
        self._replay_speed = 1.0
        self._pending_arrow = False
        _i18n.begin_binding_capture()
        self._build_ui()
        if self._theme_resource_warning:
            self._log("WARN", _tr("msg.e848ddd48253"), self._theme_resource_warning)
        self._restore_settings()
        self._bind_shortcuts()
        self._apply_theme(self.theme_id, persist=False)
        self._load_help_index()
        self._refresh_fw_view()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(33)
        self.engine.start()
        self._set_page(PAGE_WELCOME if not self.engine.boards else PAGE_HEAT)
        self.refresh()
        self._text_bindings = _i18n.end_binding_capture()

    # ------------------------------------------------------------------ UI helpers | ZH: ------------------------------------------------------------------ UI 助手
    def _btn(self, parent, text="", ico=None, tip="", callback=None, role="", checkable=False):
        b = QPushButton(text)
        if role:
            b.setObjectName(role)
        b.setToolTip(tip or text)
        b.setAccessibleName(tip or text)
        b.setAutoDefault(False)
        if checkable:
            b.setCheckable(True)
        if ico:
            b.setProperty("icon_name", ico)
            b.setIcon(icon(ico, self.colors.get("text", "#222222")))
            b.setIconSize(QSize(18, 18))
        if callback is not None:
            b.clicked.connect(lambda checked=False: callback())
        if parent is not None:
            parent.addWidget(b)
        return b

    def _label(self, text="", name=""):
        lab = QLabel(text)
        if name:
            lab.setObjectName(name)
        return lab

    def _box(self, parent=None, vertical=True, margin=0, spacing=0):
        lay = QVBoxLayout(parent) if vertical else QHBoxLayout(parent)
        lay.setContentsMargins(margin, margin, margin, margin)
        lay.setSpacing(spacing)
        return lay

    # ------------------------------------------------------------------ build top-level | ZH: ------------------------------------------------------------------ 打造顶级
    def _sync_language_buttons(self):
        # ZH: 欢迎页的语言按钮用 ✓ 明确标出当前项。
        # EN: The welcome-page language buttons mark the active language with a check mark.
        for code, btn in getattr(self, "language_buttons", {}).items():
            on = code == _i18n.current_language()
            btn.setChecked(on)
            btn.setText(_i18n.LANGUAGE_NAMES[code] + (" ✓" if on else ""))

    def _build_ui(self):
        self.setWindowTitle(_tr("msg.8ed7a436a8cd", _0=APP_VERSION))
        self.setMinimumSize(520, 360)
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- top bar | ZH: ---- 顶栏
        self.top = QFrame()
        self.top.setObjectName("top")
        top = QHBoxLayout(self.top)
        top.setContentsMargins(8, 5, 8, 5)
        top.setSpacing(5)
        self.logo_btn = QPushButton(" ArrayReader")
        self.logo_btn.setFlat(True)
        self.logo_btn.setToolTip(_tr("msg.7b4e49131017"))
        self.logo_btn.clicked.connect(lambda: self._set_page(PAGE_WELCOME))
        top.addWidget(self.logo_btn)
        self.badge = self._label(_tr("msg.211357d22f4d"), "badge")
        self.badge.setToolTip(_tr("msg.694ddcdc9a62"))
        top.addWidget(self.badge)
        self.search_btn = self._btn(top, _tr("msg.f339b6438fd1"), "search",
                                    _tr("msg.c566fd18de95"), lambda: self._open_palette(), "paletteButton")
        top.addStretch(1)
        self.cur_label = self._label("", "small")
        top.addWidget(self.cur_label)
        self.top_version = QPushButton("")
        self.top_version.setObjectName("link")
        self.top_version.setToolTip(_tr("msg.fc7efc13c657"))
        self.top_version.clicked.connect(self._open_current_fw_center)
        self.top_version.setVisible(False)
        self.top_version.setMaximumWidth(230)
        top.addWidget(self.top_version)
        self.main_btn = self._btn(top, _tr("msg.79cc871ca992"), "play", _tr("msg.3d1d2d6aefc5"), self._main_action, "mainAction")
        self.record_btn = self._btn(top, _tr("msg.9058a1c2c59e"), "record", _tr("msg.02b32285aa34"), self._toggle_record)
        self.theme_btn = self._btn(top, _tr("msg.e848ddd48253"), "palette", _tr("msg.9656266a95ee"), self._open_theme_picker)
        self.help_btn = self._btn(top, _tr("msg.bf939021425b"), "help", _tr("msg.d96a96b619b4"), self._context_help)
        outer.addWidget(self.top)

        # ---- body | ZH:  -  -  身体
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        # activity rail | ZH: 活动轨道
        self.rail = QFrame()
        self.rail.setObjectName("rail")
        self.rail.setFixedWidth(46)
        rl = QVBoxLayout(self.rail)
        rl.setContentsMargins(0, 4, 0, 4)
        rl.setSpacing(1)
        self.rail_buttons = []
        rail_icons = ["logo", "map", "wave", "calib", "records", "temp", "log", "shield", "help"]
        rail_tips = [_tr("msg.21ffed0040a2"), _tr("msg.66606228cf51"), _tr("msg.d261a2c42b5c"), _tr("msg.992ad26bdbfa"), _tr("msg.014a69a35799"),
                     _tr("msg.770bc7341ab1"), _tr("msg.e0b478941707"), _tr("msg.7cd8dfb23fa9"), _tr("msg.bf939021425b")]
        for i, (ic, tip) in enumerate(zip(rail_icons, rail_tips)):
            b = QPushButton()
            b.setObjectName("railButton")
            b.setCheckable(True)
            b.setFixedSize(44, 42)
            b.setIcon(icon(ic, self.colors.get("text", "#222222")))
            b.setIconSize(QSize(21, 21))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda i=i: self._set_page(i))
            rl.addWidget(b)
            self.rail_buttons.append(b)
        rl.addStretch(1)
        self.rail_settings = QPushButton()
        self.rail_settings.setObjectName("railButton")
        self.rail_settings.setFixedSize(44, 42)
        self.rail_settings.setIcon(icon("settings", self.colors.get("text", "#222222")))
        self.rail_settings.setIconSize(QSize(20, 20))
        self.rail_settings.setToolTip(_tr("msg.07ea2267ad15"))
        self.rail_settings.clicked.connect(self._open_theme_picker)
        rl.addWidget(self.rail_settings)
        body.addWidget(self.rail)

        # main horizontal splitter (side + right) | ZH: 主水平分离器（侧面+右侧）
        self.hsplit = QSplitter(Qt.Horizontal)
        self.hsplit.setHandleWidth(2)
        self.hsplit.setChildrenCollapsible(False)
        body.addWidget(self.hsplit, 1)
        self._build_sidebar()

        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(0)
        self.hsplit.addWidget(right)
        self.hsplit.setStretchFactor(1, 1)

        header = QHBoxLayout()
        header.setContentsMargins(10, 4, 8, 3)
        self.page_title = self._label(PAGE_TITLES[0], "heading")
        header.addWidget(self.page_title)
        self.page_sub = self._label("", "small")
        self.page_sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        header.addWidget(self.page_sub, 1)
        self.help_inline = self._btn(header, _tr("msg.9be774c9f42e"), None, _tr("msg.335eb79e60ab"), self._context_help, "link")
        rlay.addLayout(header)

        self.vsplit = QSplitter(Qt.Vertical)
        self.vsplit.setHandleWidth(3)
        self.vsplit.setChildrenCollapsible(False)
        rlay.addWidget(self.vsplit, 1)

        self.stack = QStackedWidget()
        self.vsplit.addWidget(self.stack)
        self._build_pages()
        self._build_log_panel()
        self.vsplit.setStretchFactor(0, 1)
        self.vsplit.setSizes([560, 120])

        self._build_statusbar()
        outer.addWidget(self.statusbar)

    # ------------------------------------------------------------------ sidebar | ZH: ------------------------------------------------------------------ 侧边栏
    def _build_sidebar(self):
        self.side = QWidget()
        self.side.setMinimumWidth(215)
        self.side.setMaximumWidth(360)
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(8, 4, 8, 6)
        sl.setSpacing(4)
        sl.addWidget(self._label(_tr("msg.01f2c16cda65"), "small"))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(12)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tree.setMinimumHeight(80)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.currentItemChanged.connect(self._tree_selected)
        self.tree.viewport().installEventFilter(self)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._tree_context_menu)
        sl.addWidget(self.tree, 1)

        row = QHBoxLayout()
        self.btn_experience = QPushButton(_tr("msg.32486aa113e6"))
        self.btn_experience.setObjectName("primary")
        self.btn_experience.setToolTip(_tr("msg.61b42af9cfe2"))
        self.btn_experience.clicked.connect(self._experience_offline)
        row.addWidget(self.btn_experience)
        self.btn_add_sim = QToolButton()
        self.btn_add_sim.setText(_tr("msg.3afa04ba8d4e"))
        self.btn_add_sim.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.btn_add_sim)
        for label, preset in ((_tr("msg.521946ca0df8"), "l1_usb1"), (_tr("msg.081b0b0c8487"), "l1_usb2"),
                              (_tr("msg.3cab369e23b0"), "l1_dual"), (_tr("msg.506ed6298441"), "l1_b"),
                              (_tr("msg.cf53ca709702"), "sim23"), (_tr("msg.7a3cd59d7ef4"), "sim24"),
                              (_tr("msg.693fd3baafc9"), "sim32"), ("SIM · 100×100", "sim100"),
                              (_tr("msg.929e3ef0b559"), "l1_old")):
            act = menu.addAction(label)
            act.triggered.connect(lambda checked=False, p=preset: self._add_sim_preset(p))
        self.btn_add_sim.setMenu(menu)
        row.addWidget(self.btn_add_sim)
        sl.addLayout(row)

        row2 = QHBoxLayout()
        self.btn_connect_serial = QPushButton(_tr("msg.3666ebc46463"))
        self.btn_connect_serial.setToolTip(_tr("msg.cbfa5db3c521"))
        self.btn_connect_serial.clicked.connect(self._open_device_dialog)
        row2.addWidget(self.btn_connect_serial)
        self.btn_open_record = QPushButton(_tr("msg.6b24219aab3a"))
        self.btn_open_record.clicked.connect(self._open_record_dialog)
        row2.addWidget(self.btn_open_record)
        sl.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(self._label(_tr("msg.b7518ad52fb7"), "small"))
        for nm, fn in ((_tr("msg.5181316d90b6"), "dialogue.bin"), (_tr("msg.638b70041b8d"), "sim_2x3_both.bin"),
                       (_tr("msg.5b1268fc8c6f"), "sim_24x40_both.bin")):
            b = QPushButton(nm)
            b.setObjectName("link")
            b.setToolTip(_tr("msg.c46897c4eeef") + fn + _tr("msg.59cb97b40780"))
            b.clicked.connect(lambda checked=False, f=fn: self.open_demo_named(f))
            row3.addWidget(b)
        sl.addLayout(row3)
        self.side_info = self._label(_tr("msg.999955a9ec32"), "tiny")
        self.side_info.setWordWrap(True)
        sl.addWidget(self.side_info)
        sl.addWidget(self._label(_tr("msg.c67aa9f06d5c"), "small"))
        form = QGridLayout()
        form.setHorizontalSpacing(4)
        form.addWidget(QLabel(_tr("msg.ed0eea8f20ba")), 0, 0)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("P2", 2)
        self.mode_combo.addItem("B", 1)
        self.mode_combo.addItem("F", 3)
        form.addWidget(self.mode_combo, 0, 1)
        form.addWidget(QLabel(_tr("msg.8ec7c4ba74fa")), 0, 2)
        self.rate_combo = QComboBox()
        for hz in ("1", "10", "100", "500", "1000"):
            self.rate_combo.addItem(hz + " Hz", int(hz) * 1000)
        self.rate_combo.setCurrentIndex(3)
        form.addWidget(self.rate_combo, 0, 3)
        self.single_check = QCheckBox(_tr("msg.fe8c4f4db264"))
        form.addWidget(self.single_check, 1, 0, 1, 2)
        self.dir_combo = QComboBox()
        self.dir_combo.addItem(_tr("msg.c92dadaea3a4"), 1)
        self.dir_combo.addItem(_tr("msg.9026edbc8654"), 2)
        self.dir_combo.currentIndexChanged.connect(self._dir_changed)
        form.addWidget(self.dir_combo, 1, 2, 1, 2)
        sl.addLayout(form)
        self.sim_hint = self._label("", "tiny")
        self.sim_hint.setWordWrap(True)
        sl.addWidget(self.sim_hint)
        self.hsplit.addWidget(self.side)
        self.hsplit.setStretchFactor(1, 1)
        self.hsplit.setSizes([248, 1000])

    # ------------------------------------------------------------------ log + status | ZH: ------------------------------------------------------------------ 日志+状态
    def _build_log_panel(self):
        self.logframe = QFrame()
        self.logframe.setObjectName("log")
        ll = QVBoxLayout(self.logframe)
        ll.setContentsMargins(4, 2, 4, 2)
        ll.setSpacing(1)
        head = QHBoxLayout()
        head.addWidget(self._label(_tr("msg.ded698ae1e7e"), "small"))
        self.log_filter = QComboBox()
        self.log_filter.addItems([_tr("msg.778fc8f99453"), _tr("msg.7da9db841b34")])
        self.log_filter.currentIndexChanged.connect(self._rebuild_log_view)
        head.addWidget(self.log_filter)
        head.addStretch(1)
        self.log_unread = self._label("", "tiny")
        head.addWidget(self.log_unread)
        for text, tip, cb in ((_tr("msg.4edd1d00875d"), _tr("msg.8f0e75da63ef"), self._copy_log),
                              (_tr("msg.84fcd70d4280"), _tr("msg.8cc29e850a05"), self._clear_log),
                              (_tr("msg.188896795f1d"), _tr("msg.1bc914a3714a"), self._export_log),
                              (_tr("msg.5d5815647c76"), _tr("msg.c1ec11ca03a9"), self._toggle_log)):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(lambda checked=False, c=cb: c())
            head.addWidget(b)
        ll.addLayout(head)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(4000)
        self.log.setMinimumHeight(28)
        ll.addWidget(self.log, 1)
        self.vsplit.addWidget(self.logframe)
        self.log_choice = None

    def _build_statusbar(self):
        self.statusbar = QFrame()
        self.statusbar.setObjectName("status")
        sb = QHBoxLayout(self.statusbar)
        sb.setContentsMargins(4, 0, 4, 0)
        sb.setSpacing(2)
        self.sb_items = {}
        for name in ("board", "proto", "mode", "request", "rate", "recv", "draw", "gap", "record"):
            lab = QLabel("—")
            lab.setObjectName("sb_" + name)
            sb.addWidget(lab)
            self.sb_items[name] = lab
        sb.addStretch(1)
        self.sb_temp = QPushButton(_tr("msg.689ec7aa8099"))
        self.sb_temp.setFlat(True)
        self.sb_temp.setToolTip(_tr("msg.296ca7eaf617"))
        self.sb_temp.clicked.connect(lambda: self._set_page(PAGE_HEALTH))
        sb.addWidget(self.sb_temp)
        self.sb_state = QLabel(_tr("msg.b796f2d4ca85"))
        sb.addWidget(self.sb_state)
        self.sb_theme = QPushButton(_tr("msg.e848ddd48253"))
        self.sb_theme.setFlat(True)
        self.sb_theme.clicked.connect(self._open_theme_picker)
        sb.addWidget(self.sb_theme)
        self.statusbar.setFixedHeight(24)

    # ------------------------------------------------------------------ page builders are below (part 2) | ZH: ------------------------------------------------------------------ 页面构建器如下（第 2 部分）

    # ------------------------------------------------------------------ PAGE BUILDERS | ZH: ------------------------------------------------------------------ 页面构建器
    def _build_pages(self):
        self.stack.addWidget(self._build_welcome())
        self.stack.addWidget(self._build_heatmap_page())
        self.stack.addWidget(self._build_trend_page())
        self.stack.addWidget(self._build_calibration_page())
        self.stack.addWidget(self._build_records_page())
        self.stack.addWidget(self._build_health_page())
        self.stack.addWidget(self._build_diagnostics_page())
        self.stack.addWidget(self._build_firmware_page())
        self.stack.addWidget(self._build_help_page())

    def _build_welcome(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(32, 22, 32, 22)
        lay.addStretch(1)
        t = self._label("ArrayReader", "heading")
        t.setStyleSheet("font-size:22pt;font-weight:600;background:transparent;")
        lay.addWidget(t)
        lay.addWidget(self._label(_tr("msg.785b9a42802c"), "small"))
        intro = self._label(_tr("msg.18ca3608bfc3"), "")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        grid = QGridLayout()
        grid.setSpacing(8)
        opts = [(_tr("msg.32486aa113e6"), _tr("msg.dfdf0854e06f"), self._experience_offline, "primary"),
                (_tr("msg.aa6f706b0571"), _tr("msg.d0386f8d96bb"), self._open_device_dialog, "paletteButton"),
                (_tr("msg.1fd3294031cd"), _tr("msg.67b2b59e0f63"), self._open_record_dialog, "paletteButton"),
                (_tr("msg.adf465ebf0e6"), _tr("msg.5c67468e2e7d"), lambda: self._set_page(PAGE_HELP), "paletteButton")]
        self.welcome_buttons = []
        for i, (title, desc, cb, role) in enumerate(opts):
            b = QPushButton(f"{title}\n{desc}")
            _i18n.record_composite_binding(b, "text", None, title, desc)
            b.setObjectName(role)
            b.setMinimumHeight(62)
            b.clicked.connect(lambda checked=False, c=cb: c())
            grid.addWidget(b, i // 2, i % 2)
            self.welcome_buttons.append(b)
        lay.addLayout(grid)
        lay.addWidget(self._label(_tr("msg.9950ff540d34"), "small"))
        row = QHBoxLayout()
        for label, fn in ((_tr("msg.d8edadf36364"), "dialogue.bin"),
                          (_tr("msg.61655f20651d"), "sim_2x3_both.bin"),
                          (_tr("msg.c0f3bdb78951"), "sim_24x40_both.bin")):
            b = QPushButton(label)
            b.setToolTip(_tr("msg.d268aa4ea4fa") + fn)
            b.clicked.connect(lambda checked=False, f=fn: self.open_demo_named(f))
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        note = self._label(_tr("msg.17ea95bda99d"), "small")
        note.setWordWrap(True)
        lay.addWidget(note)
        lrow = QHBoxLayout()
        lrow.addWidget(self._label(_tr("ui.welcome.language_label"), "small"))
        self.language_buttons = {}
        for code in _i18n.SUPPORTED_LANGS:
            lb = QPushButton(_i18n.LANGUAGE_NAMES[code])
            lb.setObjectName("link")
            lb.setCheckable(True)
            lb.setAccessibleName(_i18n.LANGUAGE_NAMES[code])
            lb.clicked.connect(lambda checked=False, c=code: self.set_language(c, True))
            lrow.addWidget(lb)
            self.language_buttons[code] = lb
        lrow.addStretch(1)
        lay.addLayout(lrow)
        self._sync_language_buttons()
        lay.addStretch(1)
        return w

    def _build_heatmap_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        v.setSpacing(3)
        bar = QHBoxLayout()
        self.hm_mode_label = self._label("", "badgeOk")
        self.hm_mode_label.setVisible(False)
        bar.addWidget(self.hm_mode_label)
        self.hm_dir_btn = QPushButton(_tr("msg.e365563c360c"))
        self.hm_dir_btn.setToolTip(_tr("msg.9ff71b0a57c8"))
        self.hm_dir_btn.clicked.connect(self._demo_toggle_direction)
        self.hm_dir_btn.setVisible(False)
        bar.addWidget(self.hm_dir_btn)
        self.hm_exit_btn = QPushButton(_tr("msg.f039f08e89d5"))
        self.hm_exit_btn.clicked.connect(self._exit_replay)
        self.hm_exit_btn.setVisible(False)
        bar.addWidget(self.hm_exit_btn)
        bar.addStretch(1)
        v.addLayout(bar)
        self.hm_stats = self._label(_tr("msg.77666972ba6d"), "small")
        self.hm_stats.setWordWrap(True)
        v.addWidget(self.hm_stats)
        body = QHBoxLayout()
        body.setSpacing(0)
        self.heat = HeatmapWidget()
        self.heat.cellChanged.connect(self._heat_cell_changed)
        body.addWidget(self.heat, 1)
        det = QFrame()
        det.setObjectName("details")
        det.setMinimumWidth(190)
        det.setMaximumWidth(260)
        dl = QVBoxLayout(det)
        dl.setContentsMargins(12, 8, 8, 8)
        dl.setSpacing(3)
        dl.addWidget(self._label(_tr("msg.59621bf03b6d"), "small"))
        self.hm_coord = self._label("R— / C—", "heading")
        dl.addWidget(self.hm_coord)
        self.hm_value = self._label("—", "figure")
        self.hm_value.setWordWrap(True)
        dl.addWidget(self.hm_value)
        self.hm_meta = self._label(_tr("msg.2f1b8df28ebc"), "small")
        self.hm_meta.setWordWrap(True)
        dl.addWidget(self.hm_meta)
        self.hm_ports = self._label("—", "small")
        self.hm_ports.setWordWrap(True)
        dl.addWidget(self.hm_ports)
        self.hm_time = self._label("—", "tiny")
        self.hm_time.setWordWrap(True)
        dl.addWidget(self.hm_time)
        self.hm_pressure = self._label(_tr("msg.c2a8705381df"), "small")
        self.hm_pressure.setWordWrap(True)
        dl.addWidget(self.hm_pressure)
        dl.addSpacing(7)
        dl.addWidget(self._label(_tr("msg.a32313c3e0ee"), "small"))
        self.hm_range = self._label("—", "small")
        self.hm_range.setWordWrap(True)
        dl.addWidget(self.hm_range)
        dl.addWidget(self._label(_tr("msg.32669b763dd0"), "small"))
        self.hm_quality = self._label("—", "tiny")
        self.hm_quality.setWordWrap(True)
        dl.addWidget(self.hm_quality)
        dl.addStretch(1)
        b = QPushButton(_tr("msg.b39f529ae4ee"))
        b.clicked.connect(lambda: self._set_page(PAGE_TREND))
        dl.addWidget(b)
        self.hm_help = self._label(_tr("msg.0ed294b03d62"), "tiny")
        dl.addWidget(self.hm_help)
        body.addWidget(det)
        v.addLayout(body, 1)
        controls = QHBoxLayout()
        controls.addWidget(QLabel(_tr("msg.8f07b9fd9783")))
        self.hm_scale = QComboBox()
        self.hm_scale.addItem(_tr("msg.b415a39feb9a"), "log")
        self.hm_scale.addItem(_tr("msg.7db5dfeec0c3"), "linear")
        self.hm_scale.currentIndexChanged.connect(
            lambda i: self.heat.set_scale(self.hm_scale.itemData(i) or "log"))
        controls.addWidget(self.hm_scale)
        self.hm_lock = QCheckBox(_tr("msg.ccec570bfdba"))
        self.hm_lock.toggled.connect(self.heat.set_lock)
        controls.addWidget(self.hm_lock)
        controls.addStretch(1)
        self.hm_caption = self._label("", "tiny")
        controls.addWidget(self.hm_caption)
        v.addLayout(controls)
        return page

    def _build_trend_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        self.tr_sel_label = self._label(_tr("msg.a5aed04f25c4"), "heading")
        v.addWidget(self.tr_sel_label)
        self.tr_plot = LinePlot()
        self.tr_plot.setMinimumHeight(210)
        v.addWidget(self.tr_plot, 2)
        self.tr_info = self._label("", "small")
        self.tr_info.setWordWrap(True)
        v.addWidget(self.tr_info)
        v.addWidget(self._label(_tr("msg.e8dd1bebad12"), "small"))
        self.tr_temp_plot = LinePlot()
        self.tr_temp_plot.setMinimumHeight(130)
        v.addWidget(self.tr_temp_plot, 1)
        return page

    def _build_calibration_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        v.addWidget(self._label(_tr("msg.8e628abeb363"), "heading"))
        desc = self._label(_tr("msg.ed76f6b4d296"), "small")
        desc.setWordWrap(True)
        v.addWidget(desc)
        row = QHBoxLayout()
        for text, cb in ((_tr("msg.82b64d7d2a54"), self._import_calibration_dialog),
                         (_tr("msg.7a378e7ad08a"), self._export_curve_dialog),
                         (_tr("msg.a42ba5e02129"), self._clear_curve)):
            b = QPushButton(text)
            b.clicked.connect(cb)
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(QLabel(_tr("msg.05df4280de65")))
        self.cal_method = QComboBox()
        self.cal_method.addItem(_tr("msg.25a3aba295f1"), "pchip")
        self.cal_method.addItem(_tr("msg.0198949a9ce5"), "linear")
        row.addWidget(self.cal_method)
        self.cal_method.currentIndexChanged.connect(self._cal_method_changed)
        v.addLayout(row)
        self.cal_summary = self._label(_tr("msg.2b01a67352be"), "heading")
        self.cal_summary.setWordWrap(True)
        v.addWidget(self.cal_summary)
        self.cal_msg = self._label("", "small")
        self.cal_msg.setWordWrap(True)
        v.addWidget(self.cal_msg)
        self.cal_detail = QPlainTextEdit()
        self.cal_detail.setReadOnly(True)
        self.cal_detail.setMinimumHeight(100)
        v.addWidget(self.cal_detail, 1)
        v.addWidget(self._label(_tr("msg.d6dccd200755"), "tiny"))
        return page

    def _build_records_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        v.addWidget(self._label(_tr("msg.10a07ff49261"), "heading"))
        row = QHBoxLayout()
        b = QPushButton(_tr("msg.f077fff10e94"))
        b.clicked.connect(self._open_record_dialog)
        row.addWidget(b)
        b = QPushButton(_tr("msg.bd0dfb65309e"))
        b.clicked.connect(self._refresh_recent_records)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.rec_list = QListWidget()
        self.rec_list.setMaximumHeight(92)
        self.rec_list.itemDoubleClicked.connect(self._recent_record_activated)
        v.addWidget(self.rec_list)
        self.rec_info = self._label(_tr("msg.2ba90f28ebcd"), "small")
        self.rec_info.setWordWrap(True)
        v.addWidget(self.rec_info)
        row = QHBoxLayout()
        self.rec_play_btn = QPushButton(_tr("msg.21925350deba"))
        self.rec_play_btn.setEnabled(False)
        self.rec_play_btn.clicked.connect(self._toggle_replay_play)
        row.addWidget(self.rec_play_btn)
        self.rec_slider = QSlider(Qt.Horizontal)
        self.rec_slider.setRange(0, 1000)
        self.rec_slider.setEnabled(False)
        self.rec_slider.valueChanged.connect(self._replay_slider_changed)
        row.addWidget(self.rec_slider, 1)
        self.rec_time = self._label("0.000 / 0.000 s", "small")
        row.addWidget(self.rec_time)
        row.addWidget(QLabel(_tr("msg.e7d160e94d70")))
        self.rec_speed = QComboBox()
        for i, s in enumerate(("0.25", "0.5", "1", "2", "4", "8")):
            self.rec_speed.addItem(s + "×", float(s))
        self.rec_speed.setCurrentIndex(2)
        self.rec_speed.currentIndexChanged.connect(
            lambda i: setattr(self, "_replay_speed", self.rec_speed.itemData(i) or 1.0))
        row.addWidget(self.rec_speed)
        v.addLayout(row)
        row = QHBoxLayout()
        for text, cb, tip in (
                (_tr("msg.a04806901756"), self._export_point_dialog, _tr("msg.1e6811a2ac28")),
                (_tr("msg.5fa404cfe6fc"), self._export_matrix_dialog, _tr("msg.29b40488672f")),
                (_tr("msg.91ba522f6cd2"), self._export_temp_dialog, _tr("msg.b5806b2b0506"))):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(cb)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.rec_msg = self._label("", "small")
        self.rec_msg.setWordWrap(True)
        v.addWidget(self.rec_msg)
        v.addStretch(1)
        return page

    def _build_health_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        self.health_title = self._label(_tr("msg.de62d2da5d06"), "heading")
        v.addWidget(self.health_title)
        self.health_body = self._label(_tr("msg.ba1403455672"), "")
        self.health_body.setWordWrap(True)
        self.health_body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.health_body)
        self.health_plot = LinePlot()
        self.health_plot.setMinimumHeight(140)
        v.addWidget(self.health_plot, 1)
        row = QHBoxLayout()
        self.hw_alert_enable = QCheckBox(_tr("msg.ab8080e1ff40"))
        row.addWidget(self.hw_alert_enable)
        row.addWidget(QLabel(_tr("msg.a05320e189cb")))
        self.hw_threshold = QDoubleSpinBox()
        self.hw_threshold.setRange(-50, 200)
        self.hw_threshold.setDecimals(1)
        self.hw_threshold.setSuffix(" °C")
        self.hw_threshold.setValue(60.0)
        row.addWidget(self.hw_threshold)
        row.addWidget(QLabel(_tr("msg.25722a979262")))
        self.hw_duration = QSpinBox()
        self.hw_duration.setRange(1, 600)
        self.hw_duration.setSuffix(" s")
        self.hw_duration.setValue(5)
        row.addWidget(self.hw_duration)
        row.addWidget(QLabel(_tr("msg.72c980bd53f2")))
        self.hw_hyst = QDoubleSpinBox()
        self.hw_hyst.setRange(0, 20)
        self.hw_hyst.setSuffix(" °C")
        self.hw_hyst.setValue(1.0)
        row.addWidget(self.hw_hyst)
        row.addStretch(1)
        v.addLayout(row)
        self.hw_alert_label = self._label(_tr("msg.f2134caa39dc"), "small")
        self.hw_alert_label.setWordWrap(True)
        v.addWidget(self.hw_alert_label)
        self.health_extra = self._label("", "tiny")
        self.health_extra.setWordWrap(True)
        v.addWidget(self.health_extra)
        return page

    def _build_diagnostics_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        v.addWidget(self._label(_tr("msg.e0b478941707"), "heading"))
        row = QHBoxLayout()
        for text, cb in ((_tr("msg.3dd48602ad9b"), self._request_status),
                         (_tr("msg.023cc368be53"), self._request_info),
                         (_tr("msg.06b9a740c1db"), self._copy_diagnostics)):
            b = QPushButton(text)
            b.clicked.connect(cb)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.diag_table = QTableWidget(0, 7)
        self.diag_table.setHorizontalHeaderLabels([_tr("msg.6cbb7335b5b5"), "role", _tr("msg.ae0a7afecee1"), _tr("msg.b2cff903255c"), _tr("msg.168596afcf5a"), _tr("msg.1864e5906fd1"), _tr("msg.bf1fc37dcae1")])
        self.diag_table.verticalHeader().setVisible(False)
        self.diag_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.diag_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.diag_table.setSelectionMode(QAbstractItemView.NoSelection)
        self.diag_table.setMaximumHeight(150)
        v.addWidget(self.diag_table)
        self.diag_text = QPlainTextEdit()
        self.diag_text.setReadOnly(True)
        v.addWidget(self.diag_text, 1)
        return page

    def _build_firmware_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        self.fw_device_label = self._label(_tr("msg.7cd8dfb23fa9"), "heading")
        self.fw_device_label.setWordWrap(True)
        v.addWidget(self.fw_device_label)
        row = QHBoxLayout()
        self.fw_online = QCheckBox(_tr("msg.44c4fd32db53"))
        row.addWidget(self.fw_online)
        self.fw_source = QLineEdit()
        self.fw_source.setPlaceholderText(_tr("msg.6e32b003d70d"))
        row.addWidget(self.fw_source, 1)
        self.fw_save = QPushButton(_tr("msg.7a4188f451d1"))
        self.fw_save.clicked.connect(self._fw_save_and_check)
        row.addWidget(self.fw_save)
        self.fw_import = QPushButton(_tr("msg.9b87cfc8665b"))
        self.fw_import.clicked.connect(self._fw_import_catalog)
        row.addWidget(self.fw_import)
        v.addLayout(row)
        self.fw_status = self._label(_tr("msg.e2f40e260970"), "small")
        self.fw_status.setWordWrap(True)
        v.addWidget(self.fw_status)
        self.fw_table = QTableWidget(0, 5)
        self.fw_table.setHorizontalHeaderLabels([_tr("msg.989d1affa089"), _tr("msg.f3c5b9d1e6e5"), _tr("msg.fb93054b6de0"), _tr("msg.62e951a692ff"), _tr("msg.f3ea6d345e2a")])
        self.fw_table.verticalHeader().setVisible(False)
        self.fw_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.fw_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.fw_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
        self.fw_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.fw_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeToContents)
        self.fw_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.fw_table.setSelectionMode(QAbstractItemView.NoSelection)
        v.addWidget(self.fw_table, 1)
        self.fw_notes = QTextBrowser()
        self.fw_notes.setMaximumHeight(190)
        self.fw_notes.setOpenExternalLinks(False)
        v.addWidget(self.fw_notes)
        return page

    def _build_help_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        row = QHBoxLayout()
        self.help_search = QLineEdit()
        self.help_search.setPlaceholderText(_tr("msg.a83ef3f9f399"))
        self.help_search.textChanged.connect(self._filter_help)
        row.addWidget(self.help_search, 1)
        self.help_context_btn = QPushButton(_tr("msg.d5e99b8f9412"))
        self.help_context_btn.clicked.connect(lambda: self.open_help_context())
        row.addWidget(self.help_context_btn)
        v.addLayout(row)
        split = QHBoxLayout()
        self.help_list = QListWidget()
        self.help_list.setMaximumWidth(240)
        self.help_list.currentItemChanged.connect(self._help_selected)
        split.addWidget(self.help_list)
        self.help_view = QTextBrowser()
        self.help_view.setOpenExternalLinks(False)
        self.help_view.setOpenLinks(False)
        self.help_view.anchorClicked.connect(self._help_anchor)
        split.addWidget(self.help_view, 1)
        v.addLayout(split, 1)
        self.help_footer = self._label(_tr("msg.9f6bd38be810"), "tiny")
        v.addWidget(self.help_footer)
        return page

    # ------------------------------------------------------------------ settings, theme, navigation | ZH: ------------------------------------------------------------------ 设置、主题、导航
    def _restore_settings(self):
        s = self.settings
        try:
            g = s.value("geometry")
            if g is not None:
                self.restoreGeometry(g)
            else:
                scr = QGuiApplication.primaryScreen()
                if scr is not None:
                    av = scr.availableGeometry()
                    self.resize(max(640, min(1440, int(av.width() * 0.92))),
                                max(420, min(900, int(av.height() * 0.90))))
        except Exception:
            self.resize(1280, 780)
        if self.width() < 600:
            self.resize(1280, 780)
        online = str(s.value("online", "0")).lower() in ("1", "true", "yes")
        src = str(s.value("source_url", "") or "")
        self.fw_online.setChecked(online)
        self.fw_source.setText(src)
        try:
            self.fw.configure(source_url=src or None, online=online)
        except Exception:
            pass
        for key, default in (("temp_alert_on", "0"), ("temp_alert_c", "60"),
                             ("temp_alert_s", "5"), ("temp_alert_hyst", "1")):
            pass
        self.hw_alert_enable.setChecked(str(s.value("temp_alert_on", "0")).lower() in ("1", "true"))
        try:
            self.hw_threshold.setValue(float(s.value("temp_alert_c", 60)))
            self.hw_duration.setValue(int(s.value("temp_alert_s", 5)))
            self.hw_hyst.setValue(float(s.value("temp_alert_hyst", 1.0)))
        except Exception:
            pass
        self.hw_alert_enable.toggled.connect(self._save_alert_settings)
        for w in (self.hw_threshold, self.hw_hyst):
            w.valueChanged.connect(self._save_alert_settings)
        self.hw_duration.valueChanged.connect(self._save_alert_settings)
        self._side_override = None
        self._log_override = None

    def _save_alert_settings(self, *a):
        s = self.settings
        s.setValue("temp_alert_on", "1" if self.hw_alert_enable.isChecked() else "0")
        s.setValue("temp_alert_c", self.hw_threshold.value())
        s.setValue("temp_alert_s", self.hw_duration.value())
        s.setValue("temp_alert_hyst", self.hw_hyst.value())
        s.sync()

    def _bind_shortcuts(self):
        self.shortcuts = []
        for seq, cb in (("Ctrl+Shift+P", self._open_palette),
                        ("Ctrl+K, Ctrl+T", self._open_theme_picker),
                        ("Ctrl+B", self._toggle_side),
                        ("Ctrl+J", self._toggle_log),
                        ("F1", self._context_help),
                        ("Ctrl+,", self._open_theme_picker)):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(cb)
            self.shortcuts.append(sc)

    def _shortcut_in_textbox(self):
        fw = QApplication.focusWidget()
        return isinstance(fw, (QLineEdit, QPlainTextEdit, QTextBrowser)) or \
               (hasattr(fw, "parent") and fw is not None and isinstance(fw.parent(), (QLineEdit, QPlainTextEdit)))

    def _apply_theme(self, key: str, persist: bool = True):
        if key not in self.themes and key != "system":
            key = "system"
        self.theme_id = key
        data = resolve(key, self.themes)
        c = data.get("colors", {})
        self.colors = c
        self.setStyleSheet(theme_qss(c))
        for b in self.findChildren(QPushButton):
            ic = b.property("icon_name")
            if ic:
                on_acc = b.objectName() in ("mainAction", "primary", "danger")
                b.setIcon(icon(ic, c.get("onAccent", "#ffffff") if on_acc else c.get("text", "#222222")))
        for w in (self.heat, self.tr_plot, self.tr_temp_plot, self.health_plot):
            try:
                w.set_theme(c)
            except Exception:
                pass
        self.sb_theme.setText(_tr("msg.2c6616edbc70") + str(data.get("name_en", data.get("name", key)) if _i18n.current_language() == "en-US" else data.get("name", key)))
        if persist:
            self.settings.setValue("theme", key)
            self.settings.sync()
        self.update()

    def _open_theme_picker(self):
        old = self.theme_id
        dlg = ThemePicker(self, self.theme_id)
        dlg.exec()
        if dlg.choice:
            self._apply_theme(dlg.choice)
        else:
            self._apply_theme(old, persist=False)
        dlg.deleteLater()

    def _install_language_file(self):
        try:
            fn = self.settings.fileName()
            return Path(fn).with_name("install_language.txt") if fn else None
        except Exception:
            return None

    def _read_installer_language(self):
        p = self._install_language_file()
        try:
            if p is not None and p.is_file():
                return p.read_text(encoding="utf-8").strip()[:32]
        except Exception:
            pass
        return None

    def _read_language_override(self):
        try:
            p = self._install_language_file().with_name("language_override.txt")
            if p.is_file():
                return p.read_text(encoding="utf-8").strip()[:32]
        except Exception:
            pass
        return None

    def set_language(self, lang: str, persist: bool = True) -> bool:
        """ZH: 同一窗口即时切换语言；不重建窗口、不清状态、不下发设备命令。
        EN: Switch language live in the same window; no rebuild, no state reset, no device command."""
        norm = _i18n.normalize_language(lang)
        if norm is None:
            return False
        old = _i18n.current_language()
        if not _i18n.set_language(norm):
            return False
        if persist:
            self.settings.setValue("ui/language", norm)
            self.settings.sync()
        if old != norm:
            self._after_language_changed(old)
        return True

    def _after_language_changed(self, old_lang: str) -> None:
        # ZH: 只更新呈现：模块级显示词表 → 已显示控件文字 → 派生内容按新语言刷新。
        # EN: Presentation only: module display tables → widget text → derived content refresh.
        _i18n.retranslate_module_globals(old_lang)
        if self._theme_resource_problem:
            kind, n = self._theme_resource_problem
            self._theme_resource_warning = (_tr("ui.theme.fallback_missing") if kind == "missing"
                                              else (_tr("ui.theme.fallback_errors", _0=", ".join(self._theme_resource_errors)) if kind == "errors"
                                                    else _tr("ui.theme.fallback_partial", _0=n)))
        # ZH: 只重放 UI 构建时由 tr() 消息 ID 显式绑定的静态文案；不按显示文本遍历表格/选项/用户数据。
        # EN: Replay only explicit message-ID static bindings captured while building the UI; never look up display text.
        try:
            _i18n.apply_bindings(getattr(self, '_text_bindings', []))
        except Exception:
            pass
        # ZH: 清空签名缓存使树/固件表/诊断按新语言重新生成。
        # EN: Drop signature caches so tree/firmware/diagnostics regenerate in the new language.
        self._tree_sig = None
        self._last_fw_sig = None
        self._diag_sig = None
        self._last_fw_ctx_sig = None
        self._mode_sig = None
        self._help_loaded = False
        try:
            self._load_help_index()
        except Exception:
            pass
        try:
            self._apply_theme(self.theme_id, persist=False)
        except Exception:
            pass
        self._sync_language_buttons()
        self.refresh()

    def _switch_language_dialog(self) -> None:
        """ZH: 设置对话框里的语言入口。 EN: Language entry in the settings dialog."""
        dlg = LanguageDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def _open_palette(self):
        dlg = CommandPalette(self)
        dlg.exec()
        dlg.deleteLater()

    def _toggle_side(self):
        self._side_override = not self.side.isVisible()
        self._arrange()

    def _toggle_log(self):
        self._log_override = not self.logframe.isVisible()
        self._arrange()

    def _arrange(self):
        if not hasattr(self, "side"):
            return
        if not hasattr(self, 'sb_items'):
            return
        small = self.width() < 900 or self.height() < 560
        self.side.setVisible(self._side_override if self._side_override is not None else not small)
        if hasattr(self, "top_version"):
            try:
                self.top_version.setVisible((not self.side.isVisible()) and self._current_board() is not None)
            except Exception:
                pass
        if self._log_override is None:
            self.logframe.setVisible(self.height() >= 520)
        else:
            self.logframe.setVisible(self._log_override)
        cramped = self.width() < 830
        self.page_sub.setVisible(not cramped)
        self.cur_label.setVisible(self.width() >= 980)
        self.search_btn.setText(_tr("msg.b114b91547d7") if cramped else _tr("msg.f339b6438fd1"))
        self.help_btn.setText("F1" if cramped else _tr("msg.bf939021425b"))
        self.theme_btn.setVisible(self.width() >= 700)
        self.sb_theme.setVisible(self.width() >= 760)
        for nm in ("proto", "mode", "request", "draw", "gap", "rate"):
            self.sb_items[nm].setVisible(self.width() >= 1000)
        self.sb_items["record"].setVisible(self.width() >= 760)
        self.rail.setVisible(self.width() >= 620)
        self.hsplit.setSizes([240, max(300, self.width() - 300)])

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "side"):
            self._arrange()

    def _set_page(self, i: int):
        if not (0 <= i < self.stack.count()):
            return
        self.page = i
        self.stack.setCurrentIndex(i)
        self.page_title.setText(PAGE_TITLES[i])
        for k, b in enumerate(self.rail_buttons):
            b.setChecked(k == i)
        if i == PAGE_HELP:
            self._load_help_index()
        if i == PAGE_FW:
            self._force_fw_refresh = True
        if i == PAGE_REC:
            self._refresh_recent_records()
        self.refresh()

    # ------------------------------------------------------------------ board helpers | ZH: ------------------------------------------------------------------ 董事会帮手
    def _current_board(self):
        if self.selected_key:
            b = self.engine.boards.get(self.selected_key)
            if b is not None:
                return b
        if self.engine.boards:
            first = next(iter(self.engine.boards.values()))
            self.selected_key = first.key
            return first
        return None

    @staticmethod
    def _load_board_profiles():
        out = {}
        try:
            for path in resources.boards_dir().rglob("*.json"):
                try:
                    data = json.loads(path.read_text(encoding="utf-8-sig"))
                except Exception:
                    continue
                if isinstance(data, dict) and "model" in data and "revision" in data:
                    out[(data.get("model"), data.get("revision"))] = data
        except Exception:
            pass
        return out

    def _device_dict(self, b: BoardRecord):
        info = b.info
        if info is None:
            return {}
        profile = self._board_profiles.get((b.model, info.hw_revision)) or {}
        schemes = profile.get("schemes") or []
        scheme = schemes[0] if len(schemes) == 1 else None
        return {
            "model": b.model, "board_id": "L1" if b.model == 1 else ("SIM" if b.model == 0xFF01 else None),
            "hw_revision": info.hw_revision, "rows": info.rows, "cols": info.cols,
            "map_id": info.map_id, "protocol_major": 1, "host_version": APP_VERSION,
            "boot": info.boot, "app_version": info.app_version,
            "version_state": info.version_state, "version_problem": info.version_problem,
            "conflict": b.conflict or "", "source": b.source, "update_ready": False,
            "update_channels": [], "calibration_schema": None,
            # From the board registry (03_板卡/**/board.json), never guessed.
            "processor": profile.get("processor"), "scheme": scheme,
            "schemes": list(schemes), "directions": profile.get("directions"),
            # INFO.boot is a session identifier, not a bootloader version. | ZH: INFO.boot 是会话标识符，而不是引导加载程序版本。
            "bootloader_version": profile.get("bootloader_version"),
            "layout_id": profile.get("layout_id"),
        }

    def _version_decision(self, b: BoardRecord):
        return F.evaluate_version(self._device_dict(b), self.fw.version_context())

    def _version_line(self, b: BoardRecord) -> str:
        return self._version_decision(b).text

    def _board_short(self, b: BoardRecord) -> str:
        if b.alias:
            return b.alias
        return f"L1 #{b.uid_hex[-4:]}" if b.model == 1 else f"SIM#{b.uid_hex[-4:]}"

    def _select_board(self, key):
        if key == self.selected_key:
            return
        if self.selected_key:
            self._save_capture_controls(self.selected_key)
        self.selected_key = key
        self._controls_key = key
        self._load_capture_controls(key)

    def _save_capture_controls(self, key):
        self.capture_settings[key] = (self.mode_combo.currentData(), self.rate_combo.currentData(),
                                      self.single_check.isChecked(), self.dir_combo.currentData())

    def _load_capture_controls(self, key):
        b = self.engine.boards.get(key)
        if b is None:
            return
        st = self.capture_settings.get(key)
        info = b.info
        if st is None:
            # default: highest rate allowed by the first present role, at least 10 Hz | ZH: 默认值：第一个出现的角色允许的最高速率，至少 10 Hz
            default_mhz = 500000
            if info is not None:
                if b.ports.get(1) is None and b.ports.get(2) is not None:
                    default_mhz = min(10000, info.max_port or 10000)
                else:
                    default_mhz = min(500000, info.max_port or 500000)
            st = (2, default_mhz, False, 1)
        mode, mhz, single, direction = st
        di = self.dir_combo.findData(direction)
        self.dir_combo.setCurrentIndex(di if di >= 0 else 0)
        self._refresh_mode_options(b)
        idx = self.mode_combo.findData(mode)
        if idx >= 0 and self.mode_combo.model().item(idx).isEnabled():
            self.mode_combo.setCurrentIndex(idx)
        idx = self.rate_combo.findData(mhz)
        if idx < 0:
            self.rate_combo.setCurrentIndex(3)
        else:
            self.rate_combo.setCurrentIndex(idx)
        self.single_check.setChecked(bool(single))

    def _allowed_modes(self, b):
        "ZH: 当前接口（角色）实际通告当前方向的模式。\n\nEN: Modes the CURRENT interface (role) actually advertises for the current direction."
        if b is None:
            return ()
        try:
            port = self.engine._board_control_port(b)
        except Exception:
            port = None
        if port is None or port.info is None:
            return ()
        info = port.info
        direction = int(self.dir_combo.currentData() or 1)
        if info.bidir is not None:
            try:
                allowed = {m for m, d, mhz in info.bidir.limits if d == direction and mhz > 0}
            except Exception:
                allowed = set()
        elif info.mode_table:
            allowed = {m for m, mhz in info.mode_table if mhz > 0}
        elif info.model == 1:
            allowed = {P.MODE_P2}
        else:
            allowed = set()
        return tuple(sorted(allowed))

    def _dir_changed(self, *a):
        self._mode_sig = None
        self._refresh_mode_options(self._current_board())

    def _refresh_mode_options(self, b):
        "ZH: 禁用当前设备/接口未宣布的模式（每个方向）。\n\nEN: Disable modes that the current device/interface does not announce (per direction)."
        allowed = self._allowed_modes(b)
        port = None
        try:
            port = self.engine._board_control_port(b) if b is not None else None
        except Exception:
            pass
        sig = (b.key if b is not None else None, allowed,
               int(self.dir_combo.currentData() or 1), getattr(port, "id", None),
               getattr(port, "generation", None))
        if sig == getattr(self, "_mode_sig", None):
            return
        self._mode_sig = sig
        cur = self.mode_combo.currentData()
        self.mode_combo.blockSignals(True)
        self.mode_combo.clear()
        modes = [P.MODE_P2, P.MODE_B, P.MODE_F] + sorted(m for m in allowed if m not in (1, 2, 3))
        for m in modes:
            self.mode_combo.addItem(P.MODE_NAMES.get(m, str(m)), m)
            if m not in allowed:
                it = self.mode_combo.model().item(self.mode_combo.count() - 1)
                if it is not None:
                    it.setEnabled(False)
        pick = cur if cur in allowed else (P.MODE_P2 if P.MODE_P2 in allowed else
                                            (allowed[0] if allowed else None))
        if pick is not None:
            idx = self.mode_combo.findData(pick)
            if idx >= 0:
                self.mode_combo.setCurrentIndex(idx)
        self.mode_combo.blockSignals(False)
        if b is None:
            self.mode_combo.setToolTip(_tr("msg.9ea14bcae3fe"))
        else:
            words = ", ".join(P.MODE_NAMES.get(m, str(m)) for m in allowed) or _tr("msg.72077749f794")
            self.mode_combo.setToolTip(_tr("msg.260ea837a55e", _0=words))

    def _tree_selected(self, cur, prev):
        if cur is None:
            return
        key = cur.data(0, Qt.UserRole)
        if key:
            self._select_board(key)
            self.refresh()

    def _tree_context_menu(self, pos):
        it = self.tree.itemAt(pos)
        if it is None:
            return
        key = it.data(0, Qt.UserRole)
        if not key:
            return
        b = self.engine.boards.get(key)
        if b is None:
            return
        menu = QMenu(self)
        menu.addAction(_tr("msg.7213f5e85f60"), lambda: QGuiApplication.clipboard().setText(b.uid_hex))
        menu.addAction(_tr("msg.023cc368be53"), lambda: self.engine.request_info(key))
        menu.addAction(_tr("msg.aae3bfe02cd8"), lambda: self.engine.request_status(key))
        menu.addAction(_tr("msg.f5bbdeb58d5c"), lambda: self._device_help(b))
        menu.addAction(_tr("msg.f4e08d9207ff"), lambda: self._fw_for_board(b))
        if b.ports:
            menu.addSeparator()
            menu.addAction(_tr("msg.2d96712d94ca"), lambda: self.engine.disconnect_board(key))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _device_help(self, b):
        self._set_page(PAGE_HELP)
        self.open_help_context(device=b)

    def _fw_for_board(self, b):
        self._select_board(b.key)
        self._set_page(PAGE_FW)
        self._force_fw_refresh = True
        self.refresh()

    # ------------------------------------------------------------------ simulators and demos | ZH: ------------------------------------------------------------------ 模拟器和演示
    def _add_sim_preset(self, preset: str):
        self._log("INFO", _tr("msg.b63d8b5e42b9"), _tr("msg.3e1bcd5f96ed", _0=preset))
        made = []
        try:
            if preset == "l1_usb1":
                made.append(self.engine.add_simulator(simmod.make_l1(roles=(1,))))
            elif preset == "l1_usb2":
                made.append(self.engine.add_simulator(simmod.make_l1(roles=(2,))))
            elif preset == "l1_dual":
                made.append(self.engine.add_simulator(simmod.make_l1(roles=(1, 2))))
            elif preset == "l1_b":
                uid = simmod._uid_from_text("L1-B")
                made.append(self.engine.add_simulator(simmod.make_l1(uid=uid, roles=(1,),
                                                                     app_version="1.3.0")))
            elif preset == "l1_old":
                made.append(self.engine.add_simulator(simmod.make_l1(
                    uid=simmod._uid_from_text("L1-OLD"), roles=(1,), minor=0,
                    with_temp=False, app_version=None, hw_revision=None)))
            elif preset == "sim23":
                made.append(self.engine.add_simulator(simmod.make_bidir("2x3")))
            elif preset == "sim24":
                made.append(self.engine.add_simulator(simmod.make_bidir("24x40")))
            elif preset == "sim32":
                made.append(self.engine.add_simulator(simmod.make_bidir("32x32_interleaved")))
            elif preset == "sim100":
                made.append(self.engine.add_simulator(simmod.make_bidir("100x100")))
        except Exception as exc:
            self._log("ERROR", _tr("msg.b63d8b5e42b9"), str(exc))
            return None
        return made

    def _experience_offline(self):
        self._add_sim_preset("l1_dual")
        self._add_sim_preset("sim24")
        self._set_page(PAGE_HEAT)
        self._log("INFO", _tr("msg.32486aa113e6"), _tr("msg.056a0e75b598"))

    def open_demo_named(self, fn):
        path = resources.examples_dir() / fn
        try:
            d = demo_module.load_demo(path)
        except Exception as exc:
            self._log("ERROR", _tr("msg.b7518ad52fb7"), _tr("msg.74a10a8a4110", _0=fn, _1=exc))
            return
        self._load_demo(d)

    def _load_demo(self, d):
        self.recording = None
        self.demo = d
        self.demo_session_i = 0
        self.heat.set_data(d.sessions[0].codes, d.rows, d.cols)
        self._set_page(PAGE_HEAT)
        self._log("INFO", _tr("msg.b7518ad52fb7"), _tr("msg.c0cd7cb4b941", _0=d.title, _1=d.rows, _2=d.cols, _3=len(d.sessions)))

    def _demo_toggle_direction(self):
        if self.demo is None or len(self.demo.sessions) < 2:
            return
        self.demo_session_i = (self.demo_session_i + 1) % len(self.demo.sessions)
        s = self.demo.sessions[self.demo_session_i]
        self.heat.set_data(s.codes, self.demo.rows, self.demo.cols)
        self._log("INFO", _tr("msg.b7518ad52fb7"), _tr("msg.002e0558e1bc", _0=s.direction_name, _1=s.sid))

    def _exit_replay(self):
        self.demo = None
        self.recording = None
        self.replay_playing = False
        self.rec_play_btn.setText(_tr("msg.21925350deba"))
        self.rec_slider.setEnabled(False)
        self.rec_play_btn.setEnabled(False)
        self.refresh()

    # ------------------------------------------------------------------ capture actions | ZH: ------------------------------------------------------------------ 捕捉动作
    def _main_action(self):
        b = self._current_board()
        if b is None:
            self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("msg.fe4fb92312c3"))
            return
        if self.demo is not None or self.recording is not None:
            # Replay/demo is a read-only data context.  Only stopping an | ZH: 重播/演示是只读数据上下文。  只停止一个
            # already-running background capture is allowed (and must name it). | ZH: 允许已经运行的后台捕获（并且必须为其命名）。
            if b is not None and b.state in ("capturing", "waiting_first", "starting",
                                             "stopping", "stop_unconfirmed"):
                ok, msg = self.engine.stop_capture(b.key)
                if not ok and msg:
                    self._log("WARN", _tr("msg.c3f8933d77a3"), msg)
            else:
                self._log("WARN", _tr("msg.cbc0400939b3"), _tr("msg.ebcb0e72c3b4"))
            return
        if b.state in ("capturing", "waiting_first", "starting"):
            ok, msg = self.engine.stop_capture(b.key)
            if not ok and msg:
                self._log("WARN", _tr("msg.c3f8933d77a3"), msg)
            return
        if b.state in ("stopping", "stop_unconfirmed"):
            self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("msg.20f7c8b5779e"))
            return
        mode = int(self.mode_combo.currentData() or 2)
        mhz = int(self.rate_combo.currentData() or 500000)
        single = self.single_check.isChecked()
        direction = int(self.dir_combo.currentData() or 1)
        self._save_capture_controls(b.key)
        ok, msg = self.engine.start_capture(b.key, mode=mode, single=single, mhz=mhz, direction=direction)
        if not ok:
            self._log("WARN", _tr("msg.c3f8933d77a3"), _tr("msg.fbe9f209d3f4") + msg)

    def _toggle_record(self):
        b = self._current_board()
        if b is None:
            return
        if b.recorder is not None:
            ok, path = self.engine.stop_recording(b.key)
            if ok:
                self._log("INFO", _tr("msg.9058a1c2c59e"), _tr("msg.90d4441ba76d", _0=path))
        else:
            if b.session is None or not b.session.active:
                self._log("WARN", _tr("msg.9058a1c2c59e"), _tr("msg.9a50cde521bd"))
                return
            ok, path = self.engine.start_recording(b.key)
            if ok:
                self._log("INFO", _tr("msg.9058a1c2c59e"), _tr("msg.041344254b0b", _0=path))

    def _heat_cell_changed(self, r, c):
        b = self._current_board()
        if b is not None and b.latest_codes is not None:
            b.selected_index = r * b.cols + c
        self.refresh()

    def _request_status(self):
        b = self._current_board()
        if b is not None:
            self.engine.request_status(b.key)

    def _request_info(self):
        b = self._current_board()
        if b is not None:
            self.engine.request_info(b.key)

    # ------------------------------------------------------------------ log helpers | ZH: ------------------------------------------------------------------ 日志助手
    def _log(self, level, source, text):
        try:
            self.engine.log(level, source, text)
        except Exception:
            pass

    def _append_log_text(self, ev):
        self._log_lines.append((ev.level, ev.source, ev.text, ev.wall))
        if len(self._log_lines) > 2000:
            del self._log_lines[:500]
        if self.log_filter.currentIndex() == 1 and ev.level not in ("WARN", "ERROR"):
            return
        self.log.appendPlainText(self._fmt_log(ev))

    @staticmethod
    def _fmt_log(ev):
        return f"{fmt_time(ev.wall)}  [{ev.level}] {ev.source}: {ev.text}"

    def _refresh_log(self):
        new = self.engine.events_since(self._last_log_no)
        if not new:
            return
        for ev in new:
            self._last_log_no = max(self._last_log_no, ev.no)
            self._append_log_text(ev)
        if self.logframe.isHidden() or self.log_unread.text():
            self.log_unread.setText(_tr("msg.7208582ee4b4", _0=len(new)))

    def _rebuild_log_view(self, *a):
        self.log.clear()
        for level, source, text, wall in self._log_lines:
            if self.log_filter.currentIndex() == 1 and level not in ("WARN", "ERROR"):
                continue
            class _E:  # noqa: simple namespace | ZH: noqa：简单命名空间
                pass
            e = _E()
            e.level, e.source, e.text, e.wall = level, source, text, wall
            self.log.appendPlainText(self._fmt_log(e))

    def _copy_log(self):
        QGuiApplication.clipboard().setText(self.log.toPlainText())
        self._log("INFO", _tr("msg.ded698ae1e7e"), _tr("msg.361985385c64"))

    def _clear_log(self):
        self.log.clear()
        self._log_lines.clear()
        self._log("INFO", _tr("msg.ded698ae1e7e"), _tr("msg.13dd6e11c616"))

    def _export_log(self):
        p, _ = QFileDialog.getSaveFileName(self, _tr("msg.1bc914a3714a"), str(Path.home() / "arrayreader_log.txt"),
                                           _tr("msg.ae040eac164f"))
        if not p:
            return
        Path(p).write_text(self.log.toPlainText(), encoding="utf-8-sig")
        self._log("INFO", _tr("msg.ded698ae1e7e"), _tr("msg.d0bd8a64f4a1", _0=p))

    # ------------------------------------------------------------------ calibration | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  校准
    def _import_calibration_dialog(self):
        p, _ = QFileDialog.getOpenFileName(self, _tr("msg.0f684775d111"), str(Path.home()),
                                           _tr("msg.1b5bfe7191a9"))
        if p:
            self._import_calibration_path(p)

    @staticmethod
    def _curve_snapshot(curve, method):
        "ZH: 写入清单的不可变快照（无实时 Curve 对象）。\n\nEN: Immutable-ish snapshot written to the manifest (no live Curve object)."
        return {"sensor_id": curve.sensor_id, "version": curve.version,
                "source": curve.source, "unit_r": curve.unit_r, "unit_p": curve.unit_p,
                "direction": curve.direction, "created": curve.created,
                "notes": curve.notes, "method": method,
                "points": [[float(r), float(pp)] for r, pp in curve.points]}

    @staticmethod
    def _curve_from_snapshot(snap):
        try:
            pts = [(float(x[0]), float(x[1])) for x in (snap or {}).get("points", [])]
            if len(pts) < 2:
                return None
            return calib.Curve(snap.get("sensor_id", "?"), snap.get("version", "?"),
                               snap.get("source", ""), snap.get("unit_r", "ohm"),
                               snap.get("unit_p", "kPa"), snap.get("direction", _tr("msg.86f9195e25e4")),
                               pts, snap.get("created", ""), snap.get("notes", ""))
        except Exception:
            return None

    def _active_calibration_snapshot(self):
        "ZH: 回放使用录制的快照； live 使用所选板的绑定。\n\nEN: Replay uses the recorded snapshot; live uses the binding of the selected board."
        if self.recording is not None:
            return (self.recording.manifest or {}).get("calibration")
        if self.demo is not None:
            return None
        if self.selected_key:
            return self.engine.calibrations.get(self.selected_key)
        return None

    def _refresh_calibration_view(self):
        snap = self._active_calibration_snapshot()
        if not snap:
            if self.recording is not None:
                self.cal_summary.setText(_tr("msg.688d1417a050"))
            elif self.demo is not None:
                self.cal_summary.setText(_tr("msg.46bee4c6f0e6"))
            else:
                cur_b = self._current_board()
                self.cal_summary.setText(_tr("msg.2b01a67352be") if cur_b is not None
                                         else _tr("msg.041f74241751"))
            self.cal_detail.clear()
            return
        curve = self._curve_from_snapshot(snap)
        if curve is None:
            self.cal_summary.setText(_tr("msg.dc35a6ead0ba"))
            self.cal_detail.clear()
            return
        lo, hi = curve.resistance_range()
        plo, phi = curve.pressure_range()
        method = snap.get("method", "pchip")
        prefix = _tr("msg.5a0cebc5500a") if self.recording is not None else _tr("msg.4cf1efb22d16")
        self.cal_summary.setText(_tr("msg.0a6edcc5ba5d", _0=prefix, _1=curve.sensor_id, _2=curve.version, _3=curve.n, _4=curve.direction, _5='PCHIP' if method == 'pchip' else _tr("msg.0198949a9ce5")))
        lines = [_tr("msg.7d55dd8d7257", _0=curve.source),
                 _tr("msg.5164c18e1b94", _0=curve.unit_r, _1=curve.unit_p),
                 _tr("msg.b764a52a287e", _0=lo, _1=hi, _2=plo, _3=phi, _4=curve.unit_p),
                 _tr("msg.267d33deeef3", _0=_tr("msg.5432da4115c8") if method == 'pchip' else _tr("msg.0198949a9ce5")),
                 _tr("msg.41800ee0abd7"), ""]
        for r, pp in sorted(curve.points)[:8]:
            lines.append(f"  {r:.3f} Ω → {pp:.3f} kPa")
        if curve.n > 8:
            lines.append("  …")
        self.cal_detail.setPlainText("\n".join(lines))

    def _import_calibration_path(self, path):
        try:
            imp = calib.parse_calibration(path)
        except Exception as exc:
            self.cal_msg.setText(_tr("msg.aeec838ca4d3") + str(exc))
            self._log("WARN", _tr("msg.a2ae3ee8e5d2"), _tr("msg.aeec838ca4d3") + str(exc))
            return False
        if not self.selected_key:
            self.cal_msg.setText(_tr("msg.40547a2bcab3"))
            return False
        method = self.cal_method.currentData() or "pchip"
        snapshot = self._curve_snapshot(imp.curve, method)
        # Bind ONLY to this board (board_key); another board stays unbound. | ZH: 仅绑定到该板（board_key）；另一块板保持不受约束。
        self.engine.set_calibration(self.selected_key, snapshot)
        self.curve = imp.curve
        self.cal_msg.setText("；".join(imp.warnings) or _tr("msg.0a3267253a95"))
        self._refresh_calibration_view()
        self._log("INFO", _tr("msg.a2ae3ee8e5d2"), _tr("msg.3ddfb9670077", _0=self._board_short(self._current_board()), _1=imp.curve.sensor_id, _2=imp.curve.n))
        self.refresh()
        return True

    def _clear_curve(self):
        if self.selected_key:
            self.engine.set_calibration(self.selected_key, None)
        self.curve = None
        self.cal_msg.setText("")
        self._refresh_calibration_view()
        self.refresh()

    def _cal_method_changed(self, *a):
        # Changing the method updates only the selected board's live binding. | ZH: 更改方法只会更新所选板的实时绑定。
        if self.recording is not None or self.demo is not None or not self.selected_key:
            return
        snap = self.engine.calibrations.get(self.selected_key)
        if snap:
            snap = dict(snap)
            snap["method"] = self.cal_method.currentData() or "pchip"
            self.engine.set_calibration(self.selected_key, snap)
            self._refresh_calibration_view()

    def _export_curve_dialog(self):
        snap = self._active_calibration_snapshot()
        curve = self._curve_from_snapshot(snap)
        if curve is None:
            self.cal_msg.setText(_tr("msg.d2c785ece69f"))
            return
        p, _ = QFileDialog.getSaveFileName(self, _tr("msg.08a961924bc1"), str(Path.home() / "curve.csv"),
                                           "CSV (*.csv)")
        if p:
            calib.save_curve_csv(curve, p)
            self._log("INFO", _tr("msg.a2ae3ee8e5d2"), _tr("msg.cf7109acbec8", _0=p))

    def _current_pressure(self, code, ohm):
        snap = self._active_calibration_snapshot()
        if not snap:
            return _tr("msg.c2a8705381df")
        if code is None:
            return _tr("msg.dd5f168e096e")
        if code > r16.MAX_CODE:
            return _tr("msg.baebe35dcbf8")
        curve = self._curve_from_snapshot(snap)
        if curve is None:
            return _tr("msg.c2a8705381df")
        method = snap.get("method", self.cal_method.currentData() or "pchip")
        v, reason = calib.pressure_for_resistance(curve, float(ohm), method)
        if v is None:
            return _tr("msg.6f40995178fd", _0=reason or _tr("msg.24176352a2cb"))
        tag = _tr("msg.2f1b6529ec6b") if self.recording is not None else f"{curve.sensor_id} / {curve.version}"
        return _tr("msg.4558a1c7e110", _0=v, _1=curve.unit_p, _2=tag)

    # ------------------------------------------------------------------ firmware center actions | ZH: ------------------------------------------------------------------ 固件中心操作
    def _fw_save_and_check(self):
        url = self.fw_source.text().strip()
        online = self.fw_online.isChecked()
        self.settings.setValue("source_url", url)
        self.settings.setValue("online", "1" if online else "0")
        self.settings.sync()
        self.fw.configure(source_url=url or None, online=online)
        if url:
            if url.lower().startswith("https://") and not online:
                self._log("INFO", _tr("msg.77cbfc012be0"), _tr("msg.3c815ae43b58"))
            else:
                self.fw.check_async(manual=True)
        else:
            self._log("INFO", _tr("msg.77cbfc012be0"), _tr("msg.5823096fdf41"))
        self._force_fw_refresh = True
        self._tree_sig = None
        self.refresh()

    def _fw_import_catalog(self):
        p, _ = QFileDialog.getOpenFileName(self, _tr("msg.4dfd0d07661f"), str(Path.home()),
                                           _tr("msg.fa78fa753dc3"))
        if p:
            self._fw_import_catalog_path(p)

    def _fw_import_catalog_path(self, p):
        try:
            self.fw.configure(source_url=p, online=False)
            self.fw_source.setText(p)
            self.settings.setValue("source_url", p)
            self.settings.setValue("online", "0")
            self.fw_online.setChecked(False)
            self.fw.import_catalog_file(p)
            self._log("INFO", _tr("msg.77cbfc012be0"), _tr("msg.dcb6cb870722", _0=p))
            self._auto_check_serial = None
            self._force_fw_refresh = True
            self._tree_sig = None
            self.refresh()
            return True
        except Exception as exc:
            self._log("WARN", _tr("msg.77cbfc012be0"), _tr("msg.399ee93d8003", _0=exc))
            self._force_fw_refresh = True
            self.refresh()
            return False

    def _fw_download(self, device, target):
        "ZH: 下载+验证在工作线程中运行； UI线程立即返回。\n\nEN: Download+verify runs in a worker thread; the UI thread returns at once."
        ver = str(target.get("version") or "?")
        cur = self.fw.download_state.get(ver) or {}
        if cur.get("state") == "downloading":
            return
        self.fw.download_state[ver] = {"state": "downloading", "error": "", "ok": False}
        self._force_fw_refresh = True
        self.refresh()

        def work(dd=dict(device), tt=dict(target), vv=ver):
            try:
                res = self.fw.download_target(dd, tt)
            except Exception as exc:
                res = {"ok": False, "state": "failed", "error": str(exc)}
                self.fw.download_state[vv] = res
            try:
                if res.get("ok"):
                    self._log("INFO", _tr("msg.77cbfc012be0"), _tr("msg.5626f7940e4a", _0=vv, _1=res.get('path')))
                else:
                    self._log("WARN", _tr("msg.77cbfc012be0"), _tr("msg.e3baa2c10d26", _0=res.get('error', '')))
            except Exception:
                pass

        threading.Thread(target=work, name="FirmwareDownload", daemon=True).start()

    # ------------------------------------------------------------------ refresh engine | ZH: ------------------------------------------------------------------ 刷新引擎
    def _set_object(self, btn, name):
        if btn.objectName() != name:
            btn.setObjectName(name)
        btn.style().unpolish(btn)
        btn.style().polish(btn)
        btn.update()

    def _set_btn_icon(self, btn, name, on_accent=False):
        btn.setProperty("icon_name", name)
        btn.setIcon(icon(name, self.colors.get("onAccent", "#ffffff") if on_accent
                         else self.colors.get("text", "#222222")))

    def refresh(self):
        if self._closed:
            return
        try:
            with self.engine.lock:
                boards = list(self.engine.boards.values())
                if self.selected_key not in self.engine.boards:
                    self.selected_key = boards[0].key if boards else None
            b = self.engine.boards.get(self.selected_key) if self.selected_key else None
            self._refresh_log()
            self._refresh_tree(boards)
            self._refresh_top(b)
            self._maybe_auto_fw_check()
            if self.page == PAGE_CAL:
                self._refresh_calibration_view()
            if self.recording is not None and self.replay_playing:
                now = time.monotonic()
                dt = max(0.0, now - (self.replay_last or now))
                self.replay_last = now
                dur = self.recording.duration_s()
                self.replay_t = min(dur, self.replay_t + dt * self._replay_speed)
                self._set_replay_index(self.recording.index_at_time(self.replay_t), False)
                if self.replay_t >= dur and dur > 0:
                    self.replay_playing = False
                    self.rec_play_btn.setText(_tr("msg.21925350deba"))
            if self.page == PAGE_HEAT:
                self._refresh_heat(b)
            elif self.page == PAGE_TREND:
                self._refresh_trend(b)
            elif self.page == PAGE_HEALTH:
                self._refresh_health(b)
            elif self.page == PAGE_DIAG:
                self._refresh_diag(b)
            elif self.page == PAGE_FW:
                self._refresh_fw_view()
            self._refresh_statusbar(b)
            self._tick_n += 1
        except Exception as exc:
            try:
                self._log("ERROR", _tr("msg.3c4065adbc5f"), f"{type(exc).__name__}: {exc}")
            except Exception:
                pass

    # ------------------------------------------------------------------ tree | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  树
    def _refresh_tree(self, boards):
        sig = []
        for b in boards:
            vd = self._version_decision(b)
            cs = self.engine.calibrations.get(b.key) or {}
            sig.append((b.key, b.info_serial, b.state, vd.text, len(b.ports), b.conflict,
                        b.last_error, len(b.temps), tuple(sorted((r, t.effective_status(time.monotonic()))
                                                                  for r, t in b.temps.items())),
                        cs.get("sensor_id"), cs.get("version"), cs.get("method")))
        sig = tuple(sig) + (tuple((p.id, p.label, p.tx_frames, p.rx_frames)
                                   for p in self.engine.ports.values() if p.board_key is None),)
        if sig == self._tree_sig:
            return
        self._tree_sig = sig
        self.tree.blockSignals(True)
        self.tree.clear()
        cur = None
        for b in boards:
            vd = self._version_decision(b)
            info = b.info
            line1 = f"{self.engine.board_display(b)} · {STATE_CN.get(b.state, b.state)}"
            if b.conflict:
                line1 += _tr("msg.e68472657ae0")
            line2 = vd.text
            it = QTreeWidgetItem([line1 + "\n" + line2])
            it.setData(0, Qt.UserRole, b.key)
            it.setSizeHint(0, QSize(0, 46))
            it.setToolTip(0, _tr("msg.f54435cdf4e8", _0=self.engine.board_display(b), _1=b.uid_hex, _2=vd.text, _3=vd.detail or '', _4=b.last_error or '—', _5=_tr("msg.b63d8b5e42b9") if b.source == 'sim' else _tr("msg.edd09e15daa5")))
            self.tree.addTopLevelItem(it)
            for role, pid in sorted(b.ports.items()):
                p = self.engine.ports.get(pid)
                cit = QTreeWidgetItem([f"{P.ROLE_NAMES.get(role, role)} · {p.label if p else '—'} · role {role}"])
                cit.setData(0, Qt.UserRole + 1, None)
                it.addChild(cit)
            if b.conflict:
                it.addChild(QTreeWidgetItem(["⚠ " + b.conflict]))
            if b.readonly_reason:
                it.addChild(QTreeWidgetItem([_tr("msg.081853a4d8c8") + b.readonly_reason]))
            if info is not None and info.bidir is not None:
                it.addChild(QTreeWidgetItem([_tr("msg.63607d53274d", _0=info.bidir.profile_id, _1=info.bidir.profile_rev)]))
            cs = self.engine.calibrations.get(b.key)
            if cs:
                it.addChild(QTreeWidgetItem([_tr("msg.318511b8b9d3", _0=cs.get('sensor_id'), _1=cs.get('version'), _2=cs.get('method', 'pchip'), _3=cs.get('direction', ''))]))
            else:
                it.addChild(QTreeWidgetItem([_tr("msg.cfdb59fe2544")]))
            if b.key == self.selected_key:
                cur = it
        for p in self.engine.ports.values():
            if p.board_key is None:
                wit = QTreeWidgetItem([_tr("msg.80c8ee21c859", _0=p.label)])
                wit.setFlags(wit.flags() & ~Qt.ItemIsSelectable)
                wit.setSizeHint(0, QSize(0, 42))
                self.tree.addTopLevelItem(wit)
        self.tree.expandAll()
        if cur is not None:
            self.tree.setCurrentItem(cur)
        self.tree.blockSignals(False)
        self.side_info.setText(_tr("msg.5b66261aa50e", _0=len(boards), _1=len(self.engine.ports), _2=_tr("msg.78bfa43dd156") if all(b.source == 'sim' for b in boards) else _tr("msg.3d232221ac72")))
        if self.selected_key and getattr(self, '_controls_key', None) != self.selected_key:
            self._controls_key = self.selected_key
            self._load_capture_controls(self.selected_key)

    def _refresh_top(self, b):
        if self.demo is not None:
            badge, style = _tr("msg.67f1db6e19f2"), "badgeWarn"
        elif self.recording is not None:
            badge, style = _tr("msg.4f0637adba1f"), "badgeWarn"
        elif b is not None:
            badge = _tr("msg.6437cfa33f3a") if b.source == "sim" else _tr("msg.8669fc9247cd")
            style = "badgeWarn" if b.source == "sim" else "badgeOk"
        else:
            badge, style = _tr("msg.211357d22f4d"), "badge"
        self.badge.setText(badge)
        self._set_object(self.badge, style)
        if b is not None:
            self.cur_label.setText(f"{self.engine.board_display(b)} · {short_uid(b.uid_hex)}")
        else:
            self.cur_label.setText(_tr("msg.8c8350da7605"))
        short = self._board_short(b) if b is not None else ""
        active = b is not None and b.state in ("capturing", "waiting_first", "starting")
        replay = self.demo is not None or self.recording is not None
        if replay:
            if active:
                # Still offer a target-labelled stop for a background capture. | ZH: 仍然提供带有目标标记的停止点以进行背景捕获。
                self.main_btn.setText(_tr("msg.a6754bde283e") + short + _tr("msg.b81b85b75d1e"))
                self._set_object(self.main_btn, "danger")
                self._set_btn_icon(self.main_btn, "stop", True)
            else:
                self.main_btn.setText(_tr("msg.05258cb0c6b4") + (_tr("msg.b7518ad52fb7") if self.demo is not None else _tr("msg.747545e4a7a0")))
                self._set_object(self.main_btn, "mainAction")
                self._set_btn_icon(self.main_btn, "play", True)
        elif active:
            self.main_btn.setText(_tr("msg.a6754bde283e") + short)
            self._set_object(self.main_btn, "danger")
            self._set_btn_icon(self.main_btn, "stop", True)
        elif b is not None and b.state in ("stopping", "stop_unconfirmed"):
            self.main_btn.setText(_tr("msg.09d830c13177") + short)
            self._set_object(self.main_btn, "danger")
            self._set_btn_icon(self.main_btn, "stop", True)
        else:
            self.main_btn.setText(_tr("msg.d4b764ec9e33") + short if b is not None else _tr("msg.79cc871ca992"))
            self._set_object(self.main_btn, "mainAction")
            self._set_btn_icon(self.main_btn, "play", True)
        rec_on = b is not None and b.recorder is not None
        self.record_btn.setText(_tr("msg.9aa72a2a599b") if rec_on else _tr("msg.9058a1c2c59e"))
        self.record_btn.setEnabled(not replay and b is not None and (rec_on or (b.session is not None and b.session.active)))
        # direction combo only editable for simulated bidirectional board | ZH: 方向组合仅可编辑模拟双向板
        bi = b.info.bidir is not None if b is not None and b.info is not None else False
        self.dir_combo.setEnabled(not replay and bool(bi) and b.source == "sim")
        self.single_check.setEnabled(not replay and b is not None)
        self.mode_combo.setEnabled(not replay)
        self.rate_combo.setEnabled(not replay)
        self._refresh_mode_options(b)
        # Small-screen banner: current running version remains an entry even | ZH: 小屏横幅：当前运行版本仍为条目
        # when the device sidebar is collapsed. | ZH: 当设备侧边栏折叠时。
        if b is not None:
            vtxt = self._version_decision(b).text
            self.top_version.setText(vtxt)
            self.top_version.setToolTip(vtxt + _tr("msg.2c62d69229fd"))
        self.top_version.setVisible(b is not None and not self.side.isVisible())

    def _refresh_statusbar(self, b):
        if self.demo is not None:
            fresh = self.demo.sessions[self.demo_session_i]
            self.sb_items["board"].setText(_tr("msg.b26852beccbd") + self.demo.name)
            self.sb_items["proto"].setText(_tr("msg.5184c7d94dfa"))
            self.sb_items["mode"].setText(_tr("msg.493226a91a1f") + fresh.direction_name)
            self.sb_items["request"].setText("—")
            self.sb_items["rate"].setText("—")
            self.sb_items["recv"].setText("—")
            self.sb_items["gap"].setText("—")
            self.sb_items["record"].setText(_tr("msg.be20dfe5af03"))
            self.sb_state.setText(_tr("msg.ef66b95df508"))
        elif self.recording is not None:
            r = self.recording
            self.sb_items["board"].setText(_tr("msg.1bcac3d38e94") + Path(r.path).name)
            self.sb_items["proto"].setText(_tr("msg.c844d0e6ba8b") + str(r.manifest.get("app_version", "")))
            self.sb_items["mode"].setText((r.manifest.get("session") or {}).get("direction", "—"))
            self.sb_items["request"].setText("—")
            self.sb_items["rate"].setText("—")
            self.sb_items["recv"].setText(_tr("msg.1af3094f6d62") + str(self.replay_index))
            self.sb_items["gap"].setText("—")
            self.sb_items["record"].setText(_tr("msg.4f0637adba1f"))
            self.sb_state.setText(_tr("msg.8aea5cfc7258", _0=self.replay_t))
        elif b is None:
            self.sb_items["board"].setText(_tr("msg.8c8350da7605"))
            for k in ("proto", "mode", "request", "rate", "recv", "gap", "record"):
                self.sb_items[k].setText("—")
            self.sb_state.setText(_tr("msg.ecc263c35c9c"))
        else:
            info = b.info
            self.sb_items["board"].setText(self.engine.board_display(b))
            self.sb_items["proto"].setText(_tr("msg.007b35eb08ce", _0=info.minor if info else 0))
            s = b.session
            if s is not None and s.active:
                self.sb_items["mode"].setText(f"{P.MODE_NAMES.get(s.mode, '—')} · "
                                              f"{_tr("msg.6fe4ab9915ff") if s.single else str(round(s.mhz_ack / 1000, 1)) + ' Hz'}")
                self.sb_items["request"].setText(_tr("msg.86a42d1ce900") + (_tr("msg.6fe4ab9915ff") if s.single else f"{s.mhz_req / 1000:g} Hz"))
                self.sb_items["rate"].setText(_tr("msg.1cef5845c140") + (_tr("msg.6fe4ab9915ff") if s.single else f"{s.mhz_ack / 1000:g} Hz"))
            else:
                # Follow the current selection for the idle hint (never hard-code P2). | ZH: 遵循空闲提示的当前选择（切勿硬编码 P2）。
                md = self.mode_combo.currentData()
                self.sb_items["mode"].setText((P.MODE_NAMES.get(md, str(md)) if md is not None
                                                else "—") + _tr("msg.b72f90a8e8a3"))
                req_hz = int(self.rate_combo.currentData() or 0)
                self.sb_items["request"].setText(_tr("msg.86a42d1ce900") + (_tr("msg.6fe4ab9915ff") if self.single_check.isChecked()
                                                         else f"{req_hz / 1000:g} Hz"))
                self.sb_items["rate"].setText(_tr("msg.1d6913cbb1cc"))
            self.sb_items["recv"].setText(_tr("msg.6072568db0b1", _0=len(b.rate_times)))
            self.sb_items["draw"].setText(_tr("msg.e7b1b87a9047", _0=self._draw_rate()))
            self.sb_items["gap"].setText(_tr("msg.b85f07554570", _0=b.gaps_total))
            self.sb_items["record"].setText((_tr("msg.6cbce4c95d34") + str(b.recorder.n)) if b.recorder is not None
                                            else (_tr("msg.f1b46a8c5d6c") if b.session is None or not b.session.active else _tr("msg.0502d01f0f6e")))
            if b.session is not None and b.state in ("capturing", "waiting_first", "idle") and b.latest_codes is not None:
                age = time.monotonic() - b.latest_host
                self.sb_state.setText((STATE_CN.get(b.state, b.state) + _tr("msg.89d0de57d3f6", _0=fmt_age(age))))
            else:
                self.sb_state.setText(STATE_CN.get(b.state, b.state))
        # temp short entry (never use online temperature while replaying) | ZH: 温度短条目（回放时切勿使用在线温度）
        # ZH: 用 hit 布尔量代替“温度 —”显示文案作判据，切换语言不影响状态。
        # EN: Use a hit boolean instead of the displayed “temperature —” text as a predicate.
        text = _tr("msg.689ec7aa8099")
        hit = False
        if self.recording is not None:
            for s0 in self._replay_temp_sources():
                if s0.get("status") == 0 and s0.get("value_centi") is not None:
                    text = (_tr("msg.f4838ac5a7f9", _0=TEMP_KIND_NAME.get(s0.get('kind'), _tr("msg.d3bea9efb1b9")), _1=s0['value_centi'] / 100))
                    hit = True
                    break
            if not hit:
                text = _tr("msg.f7d54686135e")
        elif self.demo is not None:
            text = _tr("msg.6a2337fc7b5d")
        elif b is not None:
            now = time.monotonic()
            srcs = b.info.temp_sources if b.info else ()
            offline = b.state in ("lost", "disconnected") or not b.ports
            if offline:
                text = _tr("msg.c4f184f7b32a")
            elif not srcs:
                text = _tr("msg.3dceb27264ec")
            else:
                for d in srcs:
                    st = b.temps.get(d.source_id)
                    if st is not None and st.effective_status(now) == 0 and st.value_centi is not None:
                        text = f"{TEMP_KIND_NAME.get(d.kind, _tr("msg.d3bea9efb1b9"))} {st.value_centi / 100:.1f} °C"
                        hit = True
                        break
                if not hit:
                    for d in srcs:
                        st = b.temps.get(d.source_id)
                        if st is not None and st.ever_valid and st.last_valid_value_centi is not None:
                            la = st.last_valid_age_us(now) or 0
                            text = (_tr("msg.60e78b0f6a2b", _0=TEMP_KIND_NAME.get(d.kind, _tr("msg.d3bea9efb1b9")), _1=st.last_valid_value_centi / 100, _2=la / 1e6))
                            hit = True
                            break
                if not hit:
                    for d in srcs:
                        st = b.temps.get(d.source_id)
                        if st is not None and st.status != -1:
                            text = f"{TEMP_KIND_NAME.get(d.kind, _tr("msg.d3bea9efb1b9"))} {TEMP_STATUS_CN.get(st.status, st.status)}"
                            break
        self.sb_temp.setText(text)
        self.sb_temp.setToolTip(text + _tr("msg.da1c46083342"))
        self.sb_state.setText(self.sb_state.text())

    def _draw_rate(self):
        now = time.monotonic()
        while self._draw_times and now - self._draw_times[0] > 1.0:
            self._draw_times.popleft()
        self._draw_times.append(now)
        return float(len(self._draw_times))

    # ------------------------------------------------------------------ heatmap | ZH: ------------------------------------------------------------------ 热图
    def _replay_view(self):
        if self.demo is not None:
            s = self.demo.sessions[self.demo_session_i]
            return {"kind": "demo", "codes": s.codes, "rows": self.demo.rows, "cols": self.demo.cols,
                    "direction": s.direction, "sid": s.sid, "label": _tr("msg.67f1db6e19f2"),
                    "info": self.demo.info}
        if self.recording is not None:
            i = self.replay_index
            sess = self.recording.manifest.get("session") or {}
            try:
                dcode = int(sess.get("direction_code") or 1)
            except Exception:
                dcode = 1
            return {"kind": "record", "codes": self.recording.codes(i), "rows": self.recording.rows,
                    "cols": self.recording.cols, "direction": dcode, "sid": None,
                    "label": _tr("msg.4f0637adba1f"), "info": None, "index": i}
        return None

    def _refresh_heat(self, b):
        view = self._replay_view()
        if view is not None:
            codes, rows, cols = view["codes"], view["rows"], view["cols"]
            self.hm_mode_label.setVisible(True)
            self.hm_exit_btn.setVisible(True)
            if view["kind"] == "demo":
                s = self.demo.sessions[self.demo_session_i]
                self.hm_mode_label.setText(_tr("msg.84db972ad38f", _0=self.demo_session_i + 1, _1=len(self.demo.sessions), _2=s.direction_name, _3=s.sid))
                other = self.demo.sessions[(self.demo_session_i + 1) % len(self.demo.sessions)]
                self.hm_dir_btn.setVisible(len(self.demo.sessions) > 1)
                self.hm_dir_btn.setText(_tr("msg.37ad1376adfe", _0=other.direction_name, _1=other.sid))
            else:
                self.hm_mode_label.setText(_tr("msg.bc3127040fba", _0=Path(self.recording.path).name, _1=self.replay_index))
                self.hm_dir_btn.setVisible(False)
            dkey = ("demo", self.demo.name, self.demo_session_i) if view["kind"] == "demo" else \
                   ("record", id(self.recording), self.replay_index)
            if getattr(self, "_heat_key", None) != dkey:
                self._heat_key = dkey
                self.heat.set_data(codes, rows, cols)
                qc = r16.quality_codes(np.asarray(codes, dtype=np.uint16))
                self._qcounts = np.bincount(qc, minlength=5).tolist()
        else:
            self.hm_mode_label.setVisible(False)
            self.hm_dir_btn.setVisible(False)
            self.hm_exit_btn.setVisible(False)
            if b is not None and b.latest_codes is not None and b.rows > 0:
                dkey = ("live", b.key, b.latest_seq, id(b.latest_codes))
                if getattr(self, "_heat_key", None) != dkey:
                    self._heat_key = dkey
                    self.heat.set_data(b.latest_codes, b.rows, b.cols)
                    qc = r16.quality_codes(b.latest_codes)
                    self._qcounts = np.bincount(qc, minlength=5).tolist()
            elif getattr(self, "_heat_key", None) is not None:
                self._heat_key = None
                self.heat.set_data(None, 0, 0)
                self._qcounts = [0] * 5
            self.hm_caption.setText("")
        rows, cols = self.heat.rows, self.heat.cols
        codes = self.heat.codes
        if self.heat.codes is None:
            self.hm_stats.setText(_tr("msg.a041fe6128e3"))
            self.hm_coord.setText("R— / C—")
            self.hm_value.setText("—")
            self.hm_meta.setText(_tr("msg.2f1b8df28ebc"))
            self.hm_ports.setText("—")
            self.hm_time.setText("—")
            self.hm_pressure.setText(_tr("msg.c2a8705381df"))
            self.hm_range.setText("—")
            self.hm_quality.setText("—")
            return
        assert rows * cols == self.heat.codes.size
        r, c = self.heat.sel_r, self.heat.sel_c
        code = int(self.heat.codes[r, c])
        q = r16.quality_of(code)
        ohm = float(r16.R16_LUT[code])
        good = code <= r16.MAX_CODE
        self.hm_coord.setText(f"R{r + 1:02} / C{c + 1:02}")
        self.hm_value.setText(r16.format_ohm(ohm) if good else "—")
        self.hm_meta.setText(_tr("msg.af9252681cb4", _0=code, _1=r16.QUALITY_LABEL[q]))
        self.hm_time.setText(self._heat_time_text(b, view))
        self.hm_pressure.setText(self._current_pressure(code, ohm))
        # port role from wiring information (never guessed from COM names) | ZH: 来自接线信息的端口角色（从未从 COM 名称中猜出）
        info = view["info"] if view is not None else (b.info if b is not None else None)
        self.hm_ports.setText(self._port_text(info, r, c, view["direction"] if view else (b.session.direction if b and b.session else 1)))
        qc = self._qcounts
        self._refresh_heat_stats(b, view, codes, rows, cols, qc)
        # marker when invalid | ZH: 标记无效时
        self.hm_caption.setText(_tr("msg.6461ca0d710d", _0=rows, _1=cols, _2=_tr("msg.b63d8b5e42b9") if (view is None and b is not None and b.source == 'sim') or (view and view['kind']=='demo') else (_tr("msg.8669fc9247cd") if view is None else _tr("msg.be78b2058534"))))

    def _refresh_heat_stats(self, b, view, codes, rows, cols, qc):
        valid = int(qc[0])
        total = rows * cols
        ohm = r16.R16_LUT[np.asarray(codes, dtype=np.uint16)]
        okv = ohm[np.isfinite(ohm)]
        peak = float(okv.max()) if okv.size else float("nan")
        lo = float(okv.min()) if okv.size else float("nan")
        avg = float(okv.mean()) if okv.size else float("nan")
        fps = 0.0
        gaps = 0
        if view is None and b is not None:
            fps = float(len(b.rate_times))
            gaps = b.gaps_total
        self.hm_stats.setText(_tr("msg.4127b70954f8", _0=valid, _1=total, _2=r16.format_ohm(peak), _3=fps, _4=gaps))
        self.hm_range.setText(_tr("msg.7776542d7a93", _0=r16.format_ohm(lo), _1=r16.format_ohm(peak), _2=r16.format_ohm(avg)))
        labels = (_tr("msg.ad385d382a9a"), _tr("msg.6a453c4f2a68"), _tr("msg.a0ff816aaed7"), _tr("msg.e965d8d91936"), _tr("msg.eb645ab4619f"))
        self.hm_quality.setText(" · ".join(f"{labels[i]} {qc[i]}" for i in range(5) if i < len(labels)))

    def _heat_time_text(self, b, view):
        if view is not None:
            if view["kind"] == "demo":
                s = self.demo.sessions[self.demo_session_i]
                return _tr("msg.3e97689853e1", _0=s.t_us)
            idx = self.recording.index[self.replay_index]
            return (_tr("msg.5ccb039fa89a", _0=self.replay_t, _1=self.recording.duration_s(), _2=idx['seq'], _3=idx['us']))
        if b is not None and b.latest_codes is not None:
            return (_tr("msg.44cb1891316a", _0=b.latest_seq, _1=b.latest_us, _2=fmt_age(time.monotonic() - b.latest_host)))
        return "—"

    @staticmethod
    def _port_text(info, r, c, direction):
        if info is None:
            return "—"
        bd = getattr(info, "bidir", None)
        if bd is not None:
            try:
                rp = bd.rows_pins[r]
                cp = bd.cols_pins[c]
                if direction == 2:
                    return _tr("msg.0d07199955f5", _0=cp, _1=rp)
                return _tr("msg.53d1b695269a", _0=rp, _1=cp)
            except Exception:
                return _tr("msg.062bb2cabfbd")
        if getattr(info, "model", None) == 1:
            return _tr("msg.c71c82a28120") if False else _tr("msg.deb603603ac5")
        return _tr("msg.1abbf1aa3608")

    # ------------------------------------------------------------------ trend | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  趋势
    def _temp_series(self, b):
        out = []
        now = time.monotonic()
        for sid, hist in b.temp_hist.items():
            if not hist:
                continue
            t0 = hist[0][0]
            xs = [t - t0 for t, _, _ in hist]
            ys = [(v / 100.0 if (st == 0 and v is not None) else None) for _, v, st in hist]
            st = b.temps.get(sid)
            nm = TEMP_KIND_NAME.get(st.kind if st else 0, _tr("msg.888da21e637a", _0=sid))
            out.append((f"{nm} #{sid}", xs, ys, None))
        return out

    def _refresh_trend(self, b):
        r, c = self.heat.sel_r, self.heat.sel_c
        if self.heat.codes is None:
            self.tr_sel_label.setText(_tr("msg.a5aed04f25c4"))
            self.tr_plot.set_series([], _tr("msg.d261a2c42b5c"), "Ω")
            self.tr_info.setText(_tr("msg.144e9f2f52a5"))
            self.tr_temp_plot.set_series([], _tr("msg.402620e1284e"), "°C")
            return
        self.tr_sel_label.setText(_tr("msg.619eaa995201", _0=r + 1, _1=c + 1, _2=self.hm_value.text()))
        view = self._replay_view()
        if view is not None and view["kind"] == "demo":
            self.tr_plot.set_series([], _tr("msg.4517d2d11152"), "Ω")
            self.tr_info.setText(_tr("msg.5234cf2dcdbd"))
        elif view is not None and view["kind"] == "record":
            rec = self.recording
            i = self.replay_index
            lo = max(0, i - 400)
            idx = r * rec.cols + c
            import struct
            xs = []
            ys = []
            for j in range(lo, i + 1):
                payload = rec.payload(j)
                code = struct.unpack_from("<H", payload, 2 * idx)[0]
                xs.append(float(rec.time_seconds()[j]))
                ys.append(float(r16.R16_LUT[code]) if code <= r16.MAX_CODE else None)
            self.tr_plot.set_series([(f"R{r + 1}C{c + 1}", xs, ys, None)],
                                    _tr("msg.f5319e87e4fc", _0=len(xs)), "Ω")
            self.tr_info.setText(_tr("msg.2886cd410140", _0=self.replay_t, _1=rec.duration_s(), _2=(rec.manifest.get('board') or {}).get('app_version', '?')))
        else:
            hist = list(b.recent) if b is not None else []
            if not hist:
                self.tr_plot.set_series([], _tr("msg.d261a2c42b5c"), "Ω")
                self.tr_info.setText(_tr("msg.3fbb0b80f465"))
            else:
                idx = r * b.cols + c
                first = hist[0][0]
                xs = [((u - first) & 0xFFFFFFFF) / 1e6 for u, _, _ in hist]
                ys = []
                for _, _, codes in hist:
                    code = int(codes[idx])
                    ys.append(float(r16.R16_LUT[code]) if code <= r16.MAX_CODE else None)
                self.tr_plot.set_series([(f"R{r + 1}C{c + 1}", xs, ys, None)],
                                        _tr("msg.79a88efb4a51", _0=len(xs)), "Ω")
                self.tr_info.setText(_tr("msg.3a11dd9f982a", _0=len(xs), _1=xs[-1] - xs[0], _2=self.hm_value.text(), _3=b.gaps_total))
        if b is not None:
            self.tr_temp_plot.set_series(self._temp_series(b), _tr("msg.a58f23424be1"), "°C")
        else:
            self.tr_temp_plot.set_series([], _tr("msg.402620e1284e"), "°C")

    # ------------------------------------------------------------------ health | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  健康
    def _replay_temp_sources(self):
        "ZH: 仅记录当前回放时间的温度条目。\n\nEN: Temperature entries for the current replay time from the recording only."
        rec = self.recording
        if rec is None:
            return []
        srcs = list((rec.info or {}).get("temp_sources") or [])
        try:
            base = rec.index[0]["recv_mono_ns"]
        except Exception:
            return []
        evs = []
        for ev in rec.temps:
            try:
                tt = (ev.get("recv_mono_ns", 0) - base) / 1e9
            except Exception:
                continue
            if tt <= self.replay_t + 1e-9:
                evs.append((tt, ev))
        if evs:
            boot = evs[-1][1].get("boot")
            evs = [(tt, e) for tt, e in evs if e.get("boot", boot) == boot]
        newest = {}
        for tt, ev in reversed(evs):
            for en in ev.get("entries", []):
                sid = en.get("source_id")
                if sid not in newest:
                    newest[sid] = (tt, ev, en)
        if not srcs:
            ids = {}
            for tt, ev in evs:
                for en in ev.get("entries", []):
                    ids.setdefault(en.get("source_id"), en.get("kind", 0))
            srcs = [{"id": k, "kind": v, "period_ms": 1000} for k, v in ids.items()]
        out = []
        for d in srcs:
            sid = d.get("id")
            hit = newest.get(sid)
            if not hit:
                out.append({"source_id": sid, "kind": d.get("kind", 0), "status": -1,
                            "value_centi": None, "age_us": None,
                            "period_ms": d.get("period_ms", 1000)})
                continue
            tt, ev, en = hit
            st = en.get("status", 0)
            val = en.get("value_centi")
            age_us = en.get("age_us", 0) or 0
            lim = max(3_000_000, int(d.get("period_ms", 1000)) * 3000)
            if st == 0:
                age_us = age_us + max(0.0, (self.replay_t - tt) * 1e6)
                if age_us > lim:
                    st = 6
                    val = None
            out.append({"source_id": sid, "kind": d.get("kind", 0), "status": st,
                        "value_centi": val if st == 0 else None,
                        "age_us": int(age_us) if st == 0 else None,
                        "period_ms": d.get("period_ms", 1000)})
        return out

    def _replay_temp_series(self):
        rec = self.recording
        if rec is None:
            return []
        try:
            base = rec.index[0]["recv_mono_ns"]
        except Exception:
            return []
        kinds = {d.get("id"): d.get("kind") for d in ((rec.info or {}).get("temp_sources") or [])}
        data = {}
        for ev in rec.temps:
            try:
                tt = (ev.get("recv_mono_ns", 0) - base) / 1e9
            except Exception:
                continue
            if tt > self.replay_t + 1e-9:
                break
            for en in ev.get("entries", []):
                sid = en.get("source_id")
                data.setdefault(sid, [[], []])
                data[sid][0].append(tt)
                data[sid][1].append(en.get("value_centi") / 100.0 if en.get("status") == 0
                                      and en.get("value_centi") is not None else None)
        out = []
        for sid, (xs, ys) in data.items():
            nm = TEMP_KIND_NAME.get(kinds.get(sid), _tr("msg.888da21e637a", _0=sid))
            out.append((f"{nm} #{sid}", xs, ys, None))
        return out

    def _refresh_health_history(self):
        rec = self.recording
        srcs = self._replay_temp_sources()
        self.health_title.setText(_tr("msg.12ef1af0bf28"))
        lines = [_tr("msg.4c034091e671", _0=self.replay_t, _1=rec.duration_s())]
        if not srcs:
            lines.append(_tr("msg.feb8a89bcef6"))
        for s0 in srcs:
            nm = TEMP_KIND_NAME.get(s0.get("kind"), _tr("msg.888da21e637a", _0=s0.get('source_id')))
            st = s0.get("status", -1)
            if st == 0 and s0.get("value_centi") is not None:
                lines.append(_tr("msg.569b142feaf1", _0=nm, _1=s0['value_centi'] / 100, _2=(s0.get('age_us') or 0) / 1e6))
            elif st == 6:
                lines.append(_tr("msg.d612f192dc9e", _0=nm))
            elif st == -1:
                lines.append(_tr("msg.b097797c732f", _0=nm))
            else:
                lines.append(f"{nm}    {TEMP_STATUS_CN.get(st, str(st))}")
        if not any(s0.get("kind") == 2 for s0 in srcs):
            lines.append(_tr("msg.f524b44bfaa8"))
        lines.append("")
        lines.append(_tr("msg.277c95c08c3b"))
        self.health_body.setText("\n".join(lines))
        self.health_plot.set_series(self._replay_temp_series(), _tr("msg.f7e9e336338c"), "°C")
        self.hw_alert_label.setText(_tr("msg.b5fe3b7b7042"))
        self.health_extra.setText(_tr("msg.2d5965ba67be", _0=Path(rec.path).name))

    def _health_html(self, rows):
        weak = (self.colors or {}).get("weak", "#888888")
        out = []
        for text, is_weak in rows:
            t = html.escape(text)
            if is_weak:
                out.append('<span style="color:' + weak + '">' + t + '</span>')
            else:
                out.append(t)
        return "<br>".join(out)

    def _refresh_health(self, b):
        now = time.monotonic()
        if self.recording is not None:
            self._refresh_health_history()
            return
        if b is None or b.info is None:
            self.health_title.setText(_tr("msg.de62d2da5d06"))
            self.health_body.setText(_tr("msg.ba1403455672"))
            self.health_plot.set_series([], _tr("msg.402620e1284e"), "°C")
            return
        info = b.info
        self.health_title.setText(_tr("msg.5596e21b14e3", _0=self.engine.board_display(b), _1=info.rows, _2=info.cols))
        rows = []
        offline = b.state in ("lost", "disconnected") or not b.ports
        if offline:
            rows.append((_tr("msg.f28ca65a2ca6"), True))
        if not info.temp_sources:
            rows.append((_tr("msg.66a5f0f356ee"), False))
        else:
            for d in info.temp_sources:
                nm = TEMP_KIND_NAME.get(d.kind, _tr("msg.888da21e637a", _0=d.source_id))
                st = b.temps.get(d.source_id)
                if offline:
                    if st is not None and st.ever_valid and st.last_valid_value_centi is not None:
                        la = st.last_valid_age_us(now) or 0
                        rows.append((_tr("msg.4ec8c8cb5b10", _0=nm, _1=st.last_valid_value_centi / 100, _2=la / 1e6), True))
                    else:
                        rows.append((_tr("msg.88580f960a61", _0=nm), True))
                    continue
                if st is None or st.status == -1:
                    rows.append((_tr("msg.1f0ff3df2c4f", _0=nm), False))
                    continue
                eff = st.effective_status(now)
                if eff == 0:
                    rows.append((_tr("msg.569b142feaf1", _0=nm, _1=st.value_centi / 100, _2=(st.age_us(now) or 0) / 1e6), False))
                elif eff == 6:
                    if st.ever_valid and st.last_valid_value_centi is not None:
                        la = st.last_valid_age_us(now) or 0
                        rows.append((_tr("msg.7c2c027517a2", _0=nm, _1=st.last_valid_value_centi / 100, _2=la / 1e6), True))
                    else:
                        rows.append((_tr("msg.74ee2d608dad", _0=nm), True))
                else:
                    rows.append((f"{nm}    {TEMP_STATUS_CN.get(eff, str(eff))}", False))
            if not any(d.kind == 2 for d in info.temp_sources):
                rows.append((_tr("msg.f524b44bfaa8"), False))
        rows.append(("", False))
        rows.append((_tr("msg.2beb34aa3439"), False))
        self.health_body.setText(self._health_html(rows))
        self.health_plot.set_series(self._temp_series(b), _tr("msg.e34594eab647"), "°C")
        # simple threshold hint with duration and hysteresis (advisory only) | ZH: 带有持续时间和迟滞的简单阈值提示（仅供参考）
        alert = ""
        if self.hw_alert_enable.isChecked():
            th = self.hw_threshold.value()
            dur = self.hw_duration.value()
            hyst = self.hw_hyst.value()
            if not hasattr(self, "_alert_since"):
                self._alert_since = {}
            for d in info.temp_sources:
                st = b.temps.get(d.source_id)
                key = (b.key, d.source_id)
                if st is not None and st.effective_status(now) == 0 and st.value_centi is not None:
                    v = st.value_centi / 100.0
                    if v >= th:
                        self._alert_since.setdefault(key, now)
                        if now - self._alert_since[key] >= dur:
                            alert = _tr("msg.ff96ce05e43c", _0=TEMP_KIND_NAME.get(d.kind, _tr("msg.d3bea9efb1b9")), _1=v, _2=th, _3=dur)
                    elif v < th - hyst:
                        self._alert_since.pop(key, None)
        self.hw_alert_label.setText(alert or (_tr("msg.96db310c62d8") if self.hw_alert_enable.isChecked()
                                               else _tr("msg.f2134caa39dc")))
        self.health_extra.setText(_tr("msg.0949cc347e60", _0=_tr("msg.d9b464bcd013") if b.session and b.session.active else _tr("msg.fa5b43170c2b"), _1=_tr("msg.b63d8b5e42b9") if b.source == 'sim' else _tr("msg.edd09e15daa5")))

    # ------------------------------------------------------------------ diagnostics | ZH: ------------------------------------------------------------------ 诊断
    def _diagnose_text(self, b):
        lines = [_tr("msg.c0f3fd3a58fa", _0=APP_VERSION, _1=PROTOCOL_VERSION)]
        if b is None:
            lines.append(_tr("msg.b4dbfaf99e21"))
            return "\n".join(lines)
        info = b.info
        lines.append(_tr("msg.a737b8220892", _0=self.engine.board_display(b), _1=b.uid_hex[-4:], _2=b.source, _3=b.model))
        if info:
            lines.append(_tr("msg.2216c8fec651", _0=info.app_version or _tr("msg.d9c32a4c3dda"), _1=info.hw_revision or _tr("msg.d9c32a4c3dda"), _2=info.minor, _3=info.rows, _4=info.cols, _5=info.map_id, _6=info.fmt, _7=info.caps))
            lines.append(_tr("msg.9079aaf774a9", _0=info.max_acq, _1=info.max_port, _2=[(d.source_id, d.kind, d.period_ms) for d in info.temp_sources]))
            if info.version_problem:
                lines.append(_tr("msg.e0875b31939d") + info.version_problem)
            if info.temp_problem:
                lines.append(_tr("msg.0a97c0e3db5b") + info.temp_problem)
            if info.bidir_problem:
                lines.append(_tr("msg.954524a2a13e") + info.bidir_problem)
        if b.conflict:
            lines.append(_tr("msg.4150629442bf") + b.conflict)
        if b.readonly_reason:
            lines.append(_tr("msg.081853a4d8c8") + b.readonly_reason)
        lines.append(_tr("msg.ff544cd467d0", _0=b.state, _1=b.last_stop_reason or '—', _2=b.last_error or '—'))
        s = b.session
        if s is not None:
            lines.append(_tr("msg.8520bc654f46", _0=s.sid, _1=s.boot, _2=s.mode, _3=s.mhz_req, _4=s.mhz_ack, _5=s.direction, _6=s.frames, _7=s.gaps, _8=s.duplicates, _9=s.old))
        lines.append(_tr("msg.f7c887d8a10b", _0=b.frames_total, _1=b.gaps_total, _2=b.duplicates_total, _3=b.old_total, _4=sum(p.parser.bad_crc for p in self.engine.ports.values() if p.board_key == b.key)))
        lines.append(_tr("msg.0ae353659bcf", _0=b.temp_error or '—'))
        if b.status:
            lines.append("STATUS: " + json_dumps_simple(b.status))
        lines.append("")
        lines.append(_tr("msg.5c09a0dfcb17"))
        for pid, p in self.engine.ports.items():
            if p.board_key == b.key:
                lines.append(f"  {pid} · role {p.role} · {p.label} · tx {p.tx_frames} · rx {p.rx_frames} · "
                             f"crc {p.parser.bad_crc} · tx_bytes {p.tx_bytes} · rx_bytes {p.rx_bytes} · "
                             f"pending {(p.pending.req.tag if p.pending else '—')} · queue {len(p.queue)}")
        lines.append("")
        lines.append(_tr("msg.a20251580444"))
        return "\n".join(lines)

    def _refresh_diag(self, b):
        ports = list(self.engine.ports.values())
        sig = tuple((p.id, p.tx_frames, p.rx_frames, p.parser.bad_crc, p.tx_bytes, p.rx_bytes,
                     p.role, p.label, p.board_key) for p in ports) + (b.key if b else None, b.state if b else None,
                                                                      b.frames_total if b else 0, b.gaps_total if b else 0,
                                                                      b.latest_seq if b else None)
        if sig == getattr(self, "_diag_sig", None):
            return
        self._diag_sig = sig
        self.diag_table.setRowCount(len(ports))
        for i, p in enumerate(ports):
            for j, v in enumerate((p.id, str(p.role or "—"), p.label, str(p.tx_frames), str(p.rx_frames),
                                   str(p.parser.bad_crc), f"{p.tx_bytes}/{p.rx_bytes}")):
                self.diag_table.setItem(i, j, QTableWidgetItem(v))
        self.diag_text.setPlainText(self._diagnose_text(b))

    def _copy_diagnostics(self):
        QGuiApplication.clipboard().setText(self.diag_text.toPlainText())
        self._log("INFO", _tr("msg.e0b478941707"), _tr("msg.7c1522257de5"))

    # ------------------------------------------------------------------ firmware center view | ZH: ------------------------------------------------------------------ 固件中心视图
    def _wiring_guidance(self, b):
        parts = []
        if b is None:
            parts.append(_tr("msg.e9c4940393a6"))
            parts.append(_tr("msg.e54f57ed2e25"))
            parts.append(_tr("msg.c28017b0acef"))
        else:
            roles = set(b.ports.keys())
            info = b.info
            has_caps = False
            if roles == {1}:
                parts.append(_tr("msg.17b7218c5f8f"))
            elif roles == {2}:
                parts.append(_tr("msg.041d56ec9b3a"))
                parts.append(_tr("msg.3585bcf0dad1"))
                parts.append(_tr("msg.c7500d4b7f83"))
            elif roles == {1, 2}:
                parts.append(_tr("msg.56ad4ab413b1"))
            if b.conflict:
                parts.append("⚠ " + b.conflict + _tr("msg.0158a3313d73"))
            if info is not None and info.model == 1:
                parts.append(_tr("msg.ebf1c877dd6b"))
                parts.append(_tr("msg.bd7b52ae1eee"))
            parts.append(_tr("msg.331c682416f9"))
            if b.state in ("capturing", "waiting_first", "stopping", "stop_unconfirmed"):
                parts.append(_tr("msg.1b0abc44fb03"))
        parts.append(_tr("msg.bc92b7c761ee"))
        return "<br>".join("<p>• " + p.replace("&", "&amp;").replace("<", "&lt;") + "</p>" for p in parts)

    def _refresh_fw_view(self, force=False):
        b = self._current_board()
        ctx = self.fw.version_context()
        cat = ctx.get("catalog")
        dev = self._device_dict(b) if b is not None else {}
        dlsig = tuple(sorted((str(k), str(v.get("state")), bool(v.get("ok")))
                             for k, v in self.fw.download_state.items()))
        sig = (b.key if b else None, b.app_version if b else None, dev.get("version_state"),
               b.conflict if b else None, ctx.get("checking"), id(cat) if cat is not None else None,
               ctx.get("error"), ctx.get("cached"), ctx.get("expired"), self.fw.source_url, dlsig)
        if not force and sig == getattr(self, "_last_fw_sig", None) and not getattr(self, "_force_fw_refresh", False):
            return
        self._last_fw_sig = sig
        self._force_fw_refresh = False
        if b is None:
            self.fw_device_label.setText(_tr("msg.236c8b898c3a"))
        else:
            self.fw_device_label.setText(
                _tr("msg.9102a6db69ce", _0=self.engine.board_display(b), _1=b.app_version or _tr("msg.d9c32a4c3dda"), _2=b.hw_revision or _tr("msg.d9c32a4c3dda"), _3=b.rows, _4=b.cols))
        if not self.fw.source_url:
            status = _tr("msg.21512f3ca548")
        elif ctx.get("checking"):
            status = _tr("msg.1885344bcd47")
        elif ctx.get("error"):
            status = _tr("msg.3e24260b58c5", _0=ctx.get('error'), _1=ctx.get('error_detail', ''))
        elif cat is not None:
            status = (_tr("msg.6755458e2f89", _0=cat.get('source_id'), _1=cat.get('generation'), _2=cat.get('expires_utc'), _3=_tr("msg.3652b5ace356") if ctx.get('cached') else _tr("msg.26c8a8eaccb4"))
                      + (_tr("msg.a2288d3b4cc3") if ctx.get("expired") else ""))
        else:
            status = _tr("msg.d00e1179209f")
        self.fw_status.setText(status)
        # The table is populated even without a connected device: browsing and | ZH: 即使没有连接的设备，该表也会被填充：浏览和
        # caching signed packages is allowed; installation stays disabled. | ZH: 允许缓存签名包；安装保持禁用状态。
        self.fw_table.setRowCount(0)
        if cat is not None:
            choices = F.version_choices(dev, cat)
            valid = [c for c in choices if parse_semver(str(c["target"].get("version", ""))) is not None]
            bad = [c for c in choices if c not in valid]
            valid.sort(key=lambda c: parse_semver(c["target"]["version"]), reverse=True)
            choices = valid + bad
            self.fw_table.setRowCount(len(choices))
            for i, ch in enumerate(choices):
                t = ch["target"]
                self.fw_table.setItem(i, 0, QTableWidgetItem("v" + str(t.get("version"))))
                self.fw_table.setItem(i, 1, QTableWidgetItem(str(t.get("channel"))))
                if b is None:
                    comp = _tr("msg.b9098d1ad684")
                elif ch["compatible"]:
                    comp = _tr("msg.1fdb19c4eaa5") + (_tr("msg.f6b458f623b1") if t.get("version") == b.app_version else "")
                else:
                    comp = _tr("msg.2ceb49d2e989") + "；".join(ch["reasons"])
                self.fw_table.setItem(i, 2, QTableWidgetItem(comp))
                st = []
                dl = self.fw.download_state.get(str(t.get("version")), {})
                dstate = dl.get("state")
                if ch["revoked"]:
                    st.append(_tr("msg.c05f5feb66a0"))
                if b is not None and t.get("version") == b.app_version:
                    st.append(_tr("msg.25e74dceac64"))
                elif t.get("recommended"):
                    st.append(_tr("msg.a238ac8651c7"))
                if ch["may_write"]:
                    st.append(_tr("msg.b0367937593c"))
                elif ch["compatible"]:
                    st.append(_tr("msg.04897d198329"))
                if dstate == "downloading":
                    st.append(_tr("msg.65188d08a262"))
                elif dl.get("ok"):
                    st.append(_tr("msg.3b42fd05d0cc"))
                elif dstate == "failed":
                    st.append(_tr("msg.e0dab22b1a28"))
                self.fw_table.setItem(i, 3, QTableWidgetItem(" · ".join(st)))
                btn = QPushButton(_tr("msg.d1d9936544e0") if dl.get("ok") else
                                  (_tr("msg.65188d08a262") if dstate == "downloading" else _tr("msg.19f1c08251e9")))
                # Browse/cache works without a connected device; installation stays disabled. | ZH: 浏览/缓存无需连接设备即可工作；安装保持禁用状态。
                btn.setEnabled(bool(t.get("asset")) and not ch["revoked"]
                               and dstate != "downloading" and not dl.get("ok"))
                btn.clicked.connect(lambda checked=False, dd=dict(dev), tt=dict(t): self._fw_download(dd, tt))
                self.fw_table.setCellWidget(i, 4, btn)
        self.fw_notes.setHtml(self._wiring_guidance(b))

    # ------------------------------------------------------------------ playback / records | ZH: ------------------------------------------------------------------ 回放/记录
    def _open_record_dialog(self):
        p = QFileDialog.getExistingDirectory(self, _tr("msg.3f59b9c141fc"), str(Path.home()))
        if p:
            self._load_recording(p)

    def _load_recording(self, path):
        try:
            rec = recmod.Recording(path)
            if rec.schema != recmod.SCHEMA:
                self.rec_msg.setText(_tr("msg.2ea2b1890a0d"))
                self._log("WARN", _tr("msg.9058a1c2c59e"), _tr("msg.f8c1336b8ff8") + str(rec.schema))
                return False
            if rec.n == 0 or rec.rows == 0:
                raise ValueError(_tr("msg.39c249bb6629"))
        except Exception as exc:
            self.rec_msg.setText(_tr("msg.2b05f4b464f3") + str(exc))
            self._log("ERROR", _tr("msg.9058a1c2c59e"), _tr("msg.2b05f4b464f3") + str(exc))
            return False
        self.demo = None
        self.recording = rec
        self.replay_t = 0.0
        self.replay_index = 0
        self.replay_playing = False
        self.rec_play_btn.setText(_tr("msg.21925350deba"))
        self.rec_play_btn.setEnabled(rec.duration_s() > 0)
        self.rec_slider.setEnabled(True)
        self.rec_slider.blockSignals(True)
        self.rec_slider.setRange(0, max(1, int(rec.duration_s() * 1000)))
        self.rec_slider.setValue(0)
        self.rec_slider.blockSignals(False)
        self.rec_info.setText(
            _tr("msg.c1870a5d0965", _0=Path(rec.path).name, _1=rec.rows, _2=rec.cols, _3=rec.n, _4=rec.duration_s(), _5=rec.manifest.get('end_reason') or '—', _6=(rec.manifest.get('board') or {}).get('app_version', _tr("msg.d9c32a4c3dda")), _7=_tr("msg.b63d8b5e42b9") if (rec.manifest.get('board') or {}).get('source') == 'sim' else _tr("msg.9058a1c2c59e")))
        if getattr(rec, "incomplete", False):
            self.rec_msg.setText(_tr("msg.dbd70db2548c"))
        else:
            self.rec_msg.setText(_tr("msg.4e29771dadf2"))
        self._heat_key = None
        self._set_page(PAGE_HEAT)
        self._log("INFO", _tr("msg.9058a1c2c59e"), _tr("msg.a4e941ec932c", _0=rec.path, _1=rec.n))
        return True

    def _set_replay_index(self, idx, from_slider=True):
        if self.recording is None:
            return
        idx = max(0, min(self.recording.n - 1, int(idx)))
        self.replay_index = idx
        self._heat_key = None
        if idx < self.recording.n:
            t = float(self.recording.time_seconds()[idx])
            if from_slider:
                self.replay_t = t
            self.rec_slider.blockSignals(True)
            self.rec_slider.setValue(max(0, min(self.rec_slider.maximum(), int(round(self.replay_t * 1000)))))
            self.rec_slider.blockSignals(False)
        self.rec_time.setText(f"{self.replay_t:.3f} / {self.recording.duration_s():.3f} s")

    def _replay_slider_changed(self, val):
        if self.recording is None:
            return
        dur = self.recording.duration_s()
        self.replay_t = (val / float(max(1, self.rec_slider.maximum()))) * dur
        self._set_replay_index(self.recording.index_at_time(self.replay_t), from_slider=False)
        self.rec_time.setText(f"{self.replay_t:.3f} / {dur:.3f} s")

    def _toggle_replay_play(self):
        if self.recording is None:
            return
        self.replay_playing = not self.replay_playing
        self.replay_last = time.monotonic()
        self.rec_play_btn.setText(_tr("msg.130448bce675") if self.replay_playing else _tr("msg.21925350deba"))

    def _refresh_recent_records(self):
        self.rec_list.clear()
        roots = [Path.home() / "ArrayReader_记录"]
        rr = str(self.settings.value("record_root", "") or "")
        if rr:
            roots.insert(0, Path(rr))
        found = []
        for root in roots:
            if not root.exists():
                continue
            for p in root.iterdir():
                if p.is_dir() and (p / "manifest.json").exists():
                    found.append(p)
        found.sort(key=lambda p: (p / "manifest.json").stat().st_mtime, reverse=True)
        for p in found[:30]:
            it = QListWidgetItem(f"{p.name}  ·  {p.parent}")
            it.setData(Qt.UserRole, str(p))
            self.rec_list.addItem(it)
        if not found:
            it = QListWidgetItem(_tr("msg.bd7171c8eb99"))
            it.setFlags(it.flags() & ~Qt.ItemIsSelectable)
            self.rec_list.addItem(it)

    def _recent_record_activated(self, item):
        p = item.data(Qt.UserRole)
        if p:
            self._load_recording(p)

    def _export_guard(self):
        if self.recording is None:
            self.rec_msg.setText(_tr("msg.de973ea85c30"))
            return False
        return True

    def _export_point_dialog(self):
        if not self._export_guard():
            return
        r, c = self.heat.sel_r, self.heat.sel_c
        p, _ = QFileDialog.getSaveFileName(self, _tr("msg.c16e1978cc6f"),
                                           str(Path.home() / f"point_R{r + 1}C{c + 1}.csv"), "CSV (*.csv)")
        if p:
            recmod.export_point_csv(self.recording, r, c, p)
            self.rec_msg.setText(_tr("msg.cd98284b3471", _0=p))
            self.recording = recmod.Recording(self.recording.path)

    def _export_matrix_dialog(self):
        if not self._export_guard():
            return
        p, _ = QFileDialog.getSaveFileName(self, _tr("msg.a66965d195b1"),
                                           str(Path.home() / f"matrix_frame{self.replay_index}.csv"), "CSV (*.csv)")
        if p:
            recmod.export_matrix_csv(self.recording, self.replay_index, p)
            self.rec_msg.setText(_tr("msg.4557ac7a1d6b", _0=p))
            self.recording = recmod.Recording(self.recording.path)

    def _export_temp_dialog(self):
        if not self._export_guard():
            return
        p, _ = QFileDialog.getSaveFileName(self, _tr("msg.c17d9e3a1e74"),
                                           str(Path.home() / "temperatures.csv"), "CSV (*.csv)")
        if p:
            recmod.export_temp_csv(self.recording, p)
            self.rec_msg.setText(_tr("msg.e21381902dba", _0=p))

    # ------------------------------------------------------------------ help | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  帮助
    def _load_help_index(self):
        if self._help_loaded:
            return
        self._help_loaded = True
        man = resources.manual_dir()
        idx_path = man / "帮助索引.json"
        entries = []
        if idx_path.exists():
            try:
                doc = json.loads(idx_path.read_text(encoding="utf-8-sig"))
                entries = doc.get("entries", [])
            except Exception:
                entries = []
        if not entries:
            for p in sorted(man.glob("*.md")):
                entries.append({"title": p.stem, "file": p.name, "contexts": [], "keywords": []})
        lang = _i18n.current_language()
        self._help_entries = []
        for e in entries:
            e = dict(e)
            tr = (e.get("i18n") or {}).get(lang) or {}
            e["_title"] = tr.get("title") or e.get("title") or Path(e.get("file", "")).stem
            e["_summary"] = tr.get("summary") or e.get("summary", "")
            e["_keywords"] = list(tr.get("keywords") or e.get("keywords") or [])
            rel = tr.get("file") or e.get("file", "")
            fp = man / rel
            fallback = False
            if not fp.exists() and lang != "zh-CN":
                # ZH: 当前语言缺页 → 完整英文 → 原文（记录回退）。
                # EN: Missing page: try full English, then the original text (recording the fallback).
                fp = man / e.get("file", "")
                fallback = True
            if not fp.exists():
                continue
            e["_path"] = str(fp)
            e["_fallback"] = fallback
            self._help_entries.append(e)
        # ZH: 重建列表时先阻断 currentItemChanged，避免清表过程的临时信号改错当前 id。
        # EN: Block currentItemChanged while rebuilding the list so transient clear signals cannot change the id.
        saved_help_id = getattr(self, "_help_current_id", None)
        self.help_list.blockSignals(True)
        self.help_list.clear()
        for e in self._help_entries:
            it = QListWidgetItem(e.get("_title", Path(e["file"]).stem))
            it.setData(Qt.UserRole, e["_path"])
            it.setData(Qt.UserRole + 1, e.get("id"))
            it.setData(Qt.UserRole + 2, " ".join(e.get("_keywords", [])))
            it.setToolTip(e.get("_summary", ""))
            self.help_list.addItem(it)
        row = 0
        for i, e in enumerate(self._help_entries):
            if e.get("id") == saved_help_id:
                row = i
                break
        if self._help_entries:
            self.help_list.setCurrentRow(row)
        self.help_list.blockSignals(False)
        if self._help_entries:
            self._help_selected(self.help_list.currentItem())
        fallback = bool(self._help_entries and self._help_entries[row].get("_fallback"))
        try:
            self.help_footer.setText(_tr("ui.help.fallback_original") if fallback
                                     else _tr("msg.9f6bd38be810"))
        except Exception:
            pass

    def _help_selected(self, cur, prev=None):
        if cur is None:
            return
        p = Path(cur.data(Qt.UserRole))
        self._help_current_id = cur.data(Qt.UserRole + 1)
        try:
            text = p.read_text(encoding="utf-8-sig")
        except Exception as exc:
            self.help_view.setPlainText(_tr("msg.9458ac05d9dc") + str(exc))
            return
        self.help_view.setMarkdown(text)
        self._help_current = p

    def _filter_help(self, text):
        t = text.strip().lower()
        for i in range(self.help_list.count()):
            it = self.help_list.item(i)
            hay = (it.text() + " " + str(it.data(Qt.UserRole + 2) or "")).lower()
            p = Path(it.data(Qt.UserRole))
            if t and not (t in hay or (p.exists() and t in p.read_text(encoding="utf-8-sig").lower())):
                it.setHidden(True)
            else:
                it.setHidden(False)

    def _help_anchor(self, url: QUrl):
        s = url.toString()
        if s.startswith("#"):
            return
        if s.startswith("file:"):
            p = Path(QUrl(s).toLocalFile())
        else:
            base = getattr(self, "_help_current", None) or (resources.manual_dir() / "01_软件使用说明.md")
            p = (base.parent / s.split("#")[0]).resolve()
        if p.exists() and p.suffix.lower() == ".md":
            try:
                self.help_view.setMarkdown(p.read_text(encoding="utf-8-sig"))
                self._help_current = p
            except Exception:
                pass

    def open_help_context(self, page=None, device=None):
        self._load_help_index()
        ctx = None
        if device is not None:
            ctx = "device_l1" if device.model == 1 else ("device_sim" if device.model == 0xFF01 else "device_unknown")
        else:
            p = self.page if page is None else page
            ctx = {PAGE_WELCOME: "software", PAGE_HEAT: "heatmap", PAGE_TREND: "trend",
                   PAGE_CAL: "calibration", PAGE_REC: "records", PAGE_HEALTH: "temperature",
                   PAGE_DIAG: "errors", PAGE_FW: "firmware", PAGE_HELP: "software"}.get(p, "software")
        if self.page != PAGE_HELP:
            self._set_page(PAGE_HELP)
        for i, e in enumerate(self._help_entries):
            if ctx in e.get("contexts", []):
                self.help_list.setCurrentRow(i)
                self._help_selected(self.help_list.currentItem())
                return
        if self._help_entries:
            self.help_list.setCurrentRow(0)

    def _context_help(self):
        self._load_help_index()
        self.open_help_context()
        self._log("INFO", _tr("msg.adf465ebf0e6"), _tr("msg.e206defdc8a5"))

    # ------------------------------------------------------------------ close | ZH:  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  -  关闭
    def _open_current_fw_center(self):
        b = self._current_board()
        if b is not None:
            self._fw_for_board(b)

    def eventFilter(self, obj, ev):
        "ZH: 单击设备行的下（版本）行可打开其固件中心。\n\nEN: Single click on the lower (version) line of a device row opens its firmware center."
        try:
            if obj is self.tree.viewport() and ev.type() == QEvent.MouseButtonRelease and ev.button() == Qt.LeftButton:
                pos = ev.position().toPoint() if hasattr(ev, "position") else ev.pos()
                item = self.tree.itemAt(pos)
                if item is not None:
                    key = item.data(0, Qt.UserRole)
                    if key:
                        rect = self.tree.visualItemRect(item)
                        if pos.y() > rect.top() + rect.height() // 2:
                            b = self.engine.boards.get(key)
                            if b is not None:
                                self._fw_for_board(b)
        except Exception:
            pass
        return super().eventFilter(obj, ev)

    def _maybe_auto_fw_check(self):
        "ZH: 有效信息后：如果允许在线并且配置了源，则启动一个\n        合并后台目录检查。  永远不会阻止用户界面，永远不会自动开始下载。\n\nEN: After valid INFO: if online is allowed and a source is configured, start one\n        merged background catalog check.  Never blocks UI, never auto-starts downloads."
        try:
            fw = self.fw
            if not fw.source_url or not fw.online or fw.checking:
                return
            b = self._current_board()
            if b is None or b.info is None:
                return
            serial = (b.key, b.info_serial, b.info.boot, b.info.app_version)
            if serial == self._auto_check_serial:
                return
            nowm = time.monotonic()
            if fw.last_check and (time.time() - fw.last_check) < 12 * 3600:
                self._auto_check_serial = serial
                return
            if nowm - self._auto_check_attempt < 20.0:
                return
            self._auto_check_serial = serial
            self._auto_check_attempt = nowm
            fw.check_async(manual=False)
        except Exception:
            pass

    def closeEvent(self, e):
        try:
            self.timer.stop()
        except Exception:
            pass
        self._closed = True
        try:
            self.settings.setValue("geometry", self.saveGeometry())
            self.settings.sync()
        except Exception:
            pass
        try:
            self.engine.shutdown()
        except Exception:
            pass
        super().closeEvent(e)

    # ------------------------------------------------------------------ serial device dialog | ZH: ------------------------------------------------------------------ 串行设备对话框
    def _open_device_dialog(self):
        dlg = DeviceDialog(self)
        dlg.exec()
        if dlg.result() == QDialog.Accepted:
            dev = dlg.chosen()
            baud = int(dlg.baud.currentData() or 115200)
            if dev:
                ok, info = self.engine.connect_serial(dev, baud)
                if ok:
                    self._log("INFO", _tr("msg.edd09e15daa5"), _tr("msg.548c13594986", _0=dev, _1=baud))
                else:
                    self._log("ERROR", _tr("msg.edd09e15daa5"), _tr("msg.df8c37a3db70", _0=dev, _1=info))
            else:
                self._log("WARN", _tr("msg.edd09e15daa5"), _tr("msg.2a6d623d0c24"))
        dlg.deleteLater()


def json_dumps_simple(d):
    try:
        return json.dumps(d, ensure_ascii=False, default=str)
    except Exception:
        return str(d)


# ---------------------------------------------------------------------------
# Dialogs: language choice, theme picker (live preview), command palette, serial port chooser | ZH: 对话框：语言选择、主题选择器（实时预览）、命令选项板、串行端口选择器
# ---------------------------------------------------------------------------
class LanguageDialog(QDialog):
    """ZH: 设置中的语言选择；固定显示“简体中文 / English”，当前项带 ✓，键盘可选。
    EN: Language selection from settings. Fixed labels 简体中文 / English; active item has ✓; keyboard usable."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(_tr("ui.language.title"))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        hint = QLabel(_tr("ui.language.hint"))
        hint.setWordWrap(True)
        lay.addWidget(hint)
        self.list = QListWidget()
        cur = 0
        for i, code in enumerate(_i18n.SUPPORTED_LANGS):
            name = _i18n.LANGUAGE_NAMES[code]
            it = QListWidgetItem(name + ("    ✓" if code == _i18n.current_language() else ""))
            it.setData(Qt.UserRole, code)
            self.list.addItem(it)
            if code == _i18n.current_language():
                cur = i
        self.list.setCurrentRow(cur)
        self.list.itemActivated.connect(self.choose)
        self.list.itemClicked.connect(self.choose)
        lay.addWidget(self.list, 1)
        self.resize(380, 220)
        self.list.setFocus()

    def choose(self, item):
        if item is not None:
            self.win.set_language(item.data(Qt.UserRole), True)
            self.accept()


class ThemePicker(QDialog):
    def __init__(self, win, current):
        super().__init__(win, Qt.Dialog | Qt.FramelessWindowHint)
        self.win = win
        self.current = current
        self.choice = None
        self.setWindowTitle(_tr("msg.493a43b98cf7"))
        self.setModal(True)
        names = theme_names(win.themes)
        order = [k for k in ("system", "graphite", "paper", "lavender", "ocean",
                             "contrast", "contrast-light") if k in names]
        self.names = {k: names[k] for k in order}
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(_tr("msg.07ad36e179a8"))
        self.items = QListWidget()
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(7, 7, 7, 7)
        lay.setSpacing(5)
        lay.addWidget(self.edit)
        lay.addWidget(self.items)
        self.resize(min(510, max(320, win.width() - 24)), min(344, max(200, win.height() - 68)))
        self.edit.textChanged.connect(self.filter)
        self.edit.returnPressed.connect(self.confirm)
        self.items.currentItemChanged.connect(self.preview)
        self.items.itemClicked.connect(self.confirm)
        self.items.itemActivated.connect(self.confirm)
        self.filter("")
        self.edit.setFocus()

    def eventFilter(self, obj, e):
        if obj == self.edit and e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Up, Qt.Key_Down):
            if self.items.count():
                d = 1 if e.key() == Qt.Key_Down else -1
                self.items.setCurrentRow((self.items.currentRow() + d) % self.items.count())
            return True
        return super().eventFilter(obj, e)

    def filter(self, s):
        self.items.blockSignals(True)
        self.items.clear()
        cur = 0
        for key, name in self.names.items():
            if s.casefold() not in (name + " " + key).casefold():
                continue
            it = QListWidgetItem(name + ("    ✓" if key == self.current else ""))
            it.setData(Qt.UserRole, key)
            self.items.addItem(it)
            if key == self.current:
                cur = self.items.count() - 1
        self.items.blockSignals(False)
        if self.items.count():
            self.items.setCurrentRow(cur)
        else:
            self.win._apply_theme(self.current, persist=False)

    def preview(self, item, prev=None):
        if item is not None:
            self.win._apply_theme(item.data(Qt.UserRole), persist=False)

    def confirm(self, *a):
        if self.items.currentItem() is not None:
            self.choice = self.items.currentItem().data(Qt.UserRole)
            self.accept()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(e)


class CommandPalette(QDialog):
    def __init__(self, win):
        super().__init__(win, Qt.Dialog | Qt.FramelessWindowHint)
        self.win = win
        self.choice = None
        self.setWindowTitle(_tr("msg.5c28d848278b"))
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(_tr("msg.52dd1d9c01fd"))
        self.items = QListWidget()
        self.items.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(7, 7, 7, 7)
        lay.setSpacing(5)
        lay.addWidget(self.edit)
        lay.addWidget(self.items)
        self.resize(min(540, max(340, win.width() - 24)), min(380, max(200, win.height() - 68)))
        self.commands = self._collect()
        self.edit.textChanged.connect(self.filter)
        self.edit.returnPressed.connect(self.confirm)
        self.items.itemClicked.connect(self.confirm)
        self.items.itemActivated.connect(self.confirm)
        self.filter("")
        self.edit.setFocus()

    def _collect(self):
        w = self.win
        cmds = []
        for i, n in enumerate(PAGE_NAMES):
            cmds.append((_tr("msg.216db2d90b09", _0=n), lambda i=i: w._set_page(i)))
        cmds += [
            (_tr("msg.985be15301f4"), w._open_theme_picker),
            (_tr("ui.settings.language"), w._switch_language_dialog),
            (_tr("ui.language.set_zh"), lambda: w.set_language("zh-CN")),
            (_tr("ui.language.set_en"), lambda: w.set_language("en-US")),
            (_tr("msg.901cb4d3c6c4"), w._toggle_side),
            (_tr("msg.f804e4bf2cb2"), w._toggle_log),
            (_tr("msg.583686f8a947"), lambda: (setattr(w, "_side_override", None),
                                         setattr(w, "_log_override", None), w._arrange())),
            (_tr("msg.2ec2c8ab677d"), w._experience_offline),
            (_tr("msg.109b17c9b017"), lambda: w._add_sim_preset("l1_usb1")),
            (_tr("msg.98f6675fc1d3"), lambda: w._add_sim_preset("l1_usb2")),
            (_tr("msg.72a3b0e648ac"), lambda: w._add_sim_preset("l1_dual")),
            (_tr("msg.41b480ee7189"), lambda: w._add_sim_preset("l1_b")),
            (_tr("msg.a35ee09c91ab"), lambda: w._add_sim_preset("l1_old")),
            (_tr("msg.40365160063b"), lambda: w._add_sim_preset("sim23")),
            (_tr("msg.698c6d9a4895"), lambda: w._add_sim_preset("sim24")),
            (_tr("msg.10ff9ae4cc08"), lambda: w._add_sim_preset("sim32")),
            (_tr("msg.38f08b2fb0af"), lambda: w._add_sim_preset("sim100")),
            (_tr("msg.cc14857e7e65"), lambda: w.open_demo_named("dialogue.bin")),
            (_tr("msg.9312929bda75"), lambda: w.open_demo_named("sim_2x3_both.bin")),
            (_tr("msg.2bccd63f1d3f"), lambda: w.open_demo_named("sim_24x40_both.bin")),
            (_tr("msg.9bbbf8a2d0ae"), w._open_device_dialog),
            (_tr("msg.f828193e2b12"), w._open_record_dialog),
            (_tr("msg.6efefaeb50ec"), lambda: w._set_page(PAGE_FW)),
            (_tr("msg.7210d02e5d33"), w._fw_save_and_check),
            (_tr("msg.4a3fb0cbd338"), w._fw_import_catalog),
            (_tr("msg.9225045734f9"), w._request_status),
            (_tr("msg.ee2f74c24e36"), w._request_info),
            (_tr("msg.d25f30613d36"), w._copy_diagnostics),
            (_tr("msg.03c687a1d363"), w._context_help),
            (_tr("msg.4489120d32b8"), lambda: (w._set_page(PAGE_HELP), w.help_search.setText(_tr("msg.b859c7be7501")))),
            (_tr("msg.5b84cbedeb25"), lambda: w.open_help_context(page=PAGE_FW)),
            (_tr("msg.b008efdd73e3"), lambda: w.open_help_context(page=PAGE_HEALTH)),
            (_tr("msg.b871383bbe0f"), lambda: w.open_help_context(page=PAGE_CAL)),
            (_tr("msg.ca6c0c0252e4"), lambda: w.open_help_context(device=w._current_board())),
        ]
        for b in list(w.engine.boards.values()):
            cmds.append((_tr("msg.a6001ab47674", _0=w.engine.board_display(b)), lambda k=b.key: w._select_board(k)))
        return cmds

    def filter(self, s):
        self.items.clear()
        sf = s.casefold().strip()
        for name, cb in self.commands:
            if sf and sf not in name.casefold():
                continue
            it = QListWidgetItem(name)
            it.setData(Qt.UserRole, cb)
            self.items.addItem(it)
        if self.items.count():
            self.items.setCurrentRow(0)

    def confirm(self, *a):
        it = self.items.currentItem()
        if it is not None:
            self.choice = it.data(Qt.UserRole)
            self.accept()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(e)


class DeviceDialog(QDialog):
    "ZH: 手动串行端口选择器。  仅打开所选端口。\n\nEN: Manual serial port picker.  Only the chosen port is opened."

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle(_tr("msg.df6693fc7101"))
        self.resize(560, 360)
        lay = QVBoxLayout(self)
        info = QLabel(_tr("msg.55b5012f5cee"))
        info.setWordWrap(True)
        lay.addWidget(info)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel(_tr("msg.917c91b6a360")))
        self.baud = QComboBox()
        for v in (115200, 230400, 460800, 921600):
            self.baud.addItem(str(v), v)
        row.addWidget(self.baud)
        row.addWidget(QLabel(_tr("msg.a29e7d2a5d0e")))
        self.manual = QLineEdit()
        self.manual.setPlaceholderText(_tr("msg.870657714d98"))
        row.addWidget(self.manual)
        b_refresh = QPushButton(_tr("msg.bd82e40e45a0"))
        b_refresh.clicked.connect(self.refresh)
        row.addWidget(b_refresh)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addStretch(1)
        b_cancel = QPushButton(_tr("msg.4d0b4688c787"))
        b_cancel.clicked.connect(self.reject)
        row2.addWidget(b_cancel)
        b_ok = QPushButton(_tr("msg.fb86edf720cb"))
        b_ok.setObjectName("primary")
        b_ok.clicked.connect(self.accept)
        row2.addWidget(b_ok)
        lay.addLayout(row2)
        self.refresh()

    def refresh(self):
        from .transport import list_serial_ports
        self.list.clear()
        ports = list_serial_ports()
        if not ports:
            it = QListWidgetItem(_tr("msg.c9e8adf7b101"))
            it.setFlags(it.flags() & ~Qt.ItemIsSelectable)
            self.list.addItem(it)
        for p in ports:
            text = f"{p['device']}  ·  {p['description']}  ·  {p['hwid']}"
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, p["device"])
            self.list.addItem(it)
        self._ports = ports

    def chosen(self):
        m = self.manual.text().strip()
        if m:
            return m
        it = self.list.currentItem()
        if it is not None and it.data(Qt.UserRole):
            return it.data(Qt.UserRole)
        return None
