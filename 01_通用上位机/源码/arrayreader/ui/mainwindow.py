"""ArrayReader main workbench window.

One generic window for all board profiles.  No hardware writes here: real
sessions send protocol read commands only; firmware install is never offered
for a board without verified update capability.
"""
from __future__ import annotations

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
                            QStandardPaths, QEvent)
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

PAGE_WELCOME, PAGE_HEAT, PAGE_TREND, PAGE_CAL, PAGE_REC, PAGE_HEALTH, PAGE_DIAG, PAGE_FW, PAGE_HELP = range(9)
PAGE_NAMES = ["开始", "热图", "趋势", "标定", "记录", "健康", "诊断", "固件", "帮助"]
PAGE_TITLES = ["开始", "电阻热图", "选点趋势", "压力标定", "记录与回放", "设备健康",
               "诊断", "固件中心", "帮助"]

STATE_CN = {
    "idle": "待采集", "starting": "启动中", "waiting_first": "已启动，等待首帧",
    "capturing": "采集中", "stopping": "停止待确认", "stop_unconfirmed": "停止未确认",
    "lost": "数据流中断", "disconnected": "已断开",
}
TEMP_STATUS_CN = {0: "有效", 1: "初始化中", 2: "未接入", 3: "采样故障", 4: "校准异常",
                  5: "超范围", 6: "已过期", -1: "等待读数"}
TEMP_KIND_NAME = {1: "MCU 结温", 2: "传感器温度", 3: "AFE/PCB 温度", 4: "环境温度", 5: "FPGA 结温"}


def fmt_time(ts=None) -> str:
    return datetime.fromtimestamp(ts if ts else time.time()).strftime("%H:%M:%S")


def fmt_age(sec: float) -> str:
    if sec is None:
        return "—"
    if sec < 1.5:
        return f"{sec:.1f} s 前"
    if sec < 120:
        return f"{sec:.0f} s 前"
    return f"{sec / 60:.1f} min 前"


def short_uid(uid_hex: str) -> str:
    return uid_hex[-4:] if uid_hex else "----"


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings | None = None, *, engine: Engine | None = None,
                 firmware_service: FirmwareService | None = None):
        super().__init__()
        self.settings = settings if settings is not None else QSettings(
            QSettings.IniFormat)
        self.themes = load_themes()
        if not self.themes:
            from .ui import theme as theme_mod
            self.themes = {k: {"name": k, "colors": {k2: "#808080" for k2 in theme_mod.COLOR_KEYS},
                               "kind": "light", "id": k}
                           for k in ("graphite", "paper")}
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
        self._force_tree = True
        self._last_fw_ctx_sig = None
        self._replay_speed = 1.0
        self._pending_arrow = False
        self._build_ui()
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

    # ------------------------------------------------------------------ UI helpers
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

    # ------------------------------------------------------------------ build top-level
    def _build_ui(self):
        self.setWindowTitle(f"ArrayReader  ·  阵列读出工作台  {APP_VERSION}")
        self.setMinimumSize(520, 360)
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- top bar
        self.top = QFrame()
        self.top.setObjectName("top")
        top = QHBoxLayout(self.top)
        top.setContentsMargins(8, 5, 8, 5)
        top.setSpacing(5)
        self.logo_btn = QPushButton(" ArrayReader")
        self.logo_btn.setFlat(True)
        self.logo_btn.setToolTip("返回开始页")
        self.logo_btn.clicked.connect(lambda: self._set_page(PAGE_WELCOME))
        top.addWidget(self.logo_btn)
        self.badge = self._label("离线", "badge")
        self.badge.setToolTip("数据来源标记（实测 / 模拟 / 历史 / 演示）")
        top.addWidget(self.badge)
        self.search_btn = self._btn(top, "搜索命令  Ctrl+Shift+P", "search",
                                    "命令面板 Ctrl+Shift+P", lambda: self._open_palette(), "paletteButton")
        top.addStretch(1)
        self.cur_label = self._label("", "small")
        top.addWidget(self.cur_label)
        self.top_version = QPushButton("")
        self.top_version.setObjectName("link")
        self.top_version.setToolTip("当前运行固件版本 · 点击打开本板固件中心")
        self.top_version.clicked.connect(self._open_current_fw_center)
        self.top_version.setVisible(False)
        self.top_version.setMaximumWidth(230)
        top.addWidget(self.top_version)
        self.main_btn = self._btn(top, "开始", "play", "开始或停止当前板采集", self._main_action, "mainAction")
        self.record_btn = self._btn(top, "记录", "record", "开始或结束原始记录", self._toggle_record)
        self.theme_btn = self._btn(top, "主题", "palette", "颜色主题  Ctrl+K Ctrl+T", self._open_theme_picker)
        self.help_btn = self._btn(top, "帮助 F1", "help", "打开当前页帮助 (F1)", self._context_help)
        outer.addWidget(self.top)

        # ---- body
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        # activity rail
        self.rail = QFrame()
        self.rail.setObjectName("rail")
        self.rail.setFixedWidth(46)
        rl = QVBoxLayout(self.rail)
        rl.setContentsMargins(0, 4, 0, 4)
        rl.setSpacing(1)
        self.rail_buttons = []
        rail_icons = ["logo", "map", "wave", "calib", "records", "temp", "log", "shield", "help"]
        rail_tips = ["开始页", "电阻热图", "选点趋势", "压力标定", "记录与回放",
                     "设备健康 (温度)", "诊断", "固件中心", "帮助 F1"]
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
        self.rail_settings.setToolTip("首选项 / 颜色主题  Ctrl+,")
        self.rail_settings.clicked.connect(self._open_theme_picker)
        rl.addWidget(self.rail_settings)
        body.addWidget(self.rail)

        # main horizontal splitter (side + right)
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
        self.help_inline = self._btn(header, "F1 本页帮助", None, "打开当前页离线帮助", self._context_help, "link")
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

    # ------------------------------------------------------------------ sidebar
    def _build_sidebar(self):
        self.side = QWidget()
        self.side.setMinimumWidth(215)
        self.side.setMaximumWidth(360)
        sl = QVBoxLayout(self.side)
        sl.setContentsMargins(8, 4, 8, 6)
        sl.setSpacing(4)
        sl.addWidget(self._label("设备", "small"))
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
        self.btn_experience = QPushButton("离线体验")
        self.btn_experience.setObjectName("primary")
        self.btn_experience.setToolTip("添加模拟 L1 与 SIM 24×40，不访问串口")
        self.btn_experience.clicked.connect(self._experience_offline)
        row.addWidget(self.btn_experience)
        self.btn_add_sim = QToolButton()
        self.btn_add_sim.setText("添加模拟 ▾")
        self.btn_add_sim.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self.btn_add_sim)
        for label, preset in (("L1 · 仅 USB1", "l1_usb1"), ("L1 · 仅 USB2", "l1_usb2"),
                              ("L1 · 同板双口", "l1_dual"), ("L1 · 第二块（v1.3.0）", "l1_b"),
                              ("SIM · 2×3 双向", "sim23"), ("SIM · 24×40 双向", "sim24"),
                              ("SIM · 32×32 交错", "sim32"), ("SIM · 100×100", "sim100"),
                              ("L1 · 旧固件 无版本/温度", "l1_old")):
            act = menu.addAction(label)
            act.triggered.connect(lambda checked=False, p=preset: self._add_sim_preset(p))
        self.btn_add_sim.setMenu(menu)
        row.addWidget(self.btn_add_sim)
        sl.addLayout(row)

        row2 = QHBoxLayout()
        self.btn_connect_serial = QPushButton("连接设备…")
        self.btn_connect_serial.setToolTip("手动选择串口并握手（不会扫描其他端口）")
        self.btn_connect_serial.clicked.connect(self._open_device_dialog)
        row2.addWidget(self.btn_connect_serial)
        self.btn_open_record = QPushButton("打开记录…")
        self.btn_open_record.clicked.connect(self._open_record_dialog)
        row2.addWidget(self.btn_open_record)
        sl.addLayout(row2)

        row3 = QHBoxLayout()
        row3.addWidget(self._label("演示", "small"))
        for nm, fn in (("V1 对话", "dialogue.bin"), ("2×3 双向", "sim_2x3_both.bin"),
                       ("24×40 双向", "sim_24x40_both.bin")):
            b = QPushButton(nm)
            b.setObjectName("link")
            b.setToolTip("打开离线演示 " + fn + "（合成样例，不访问设备）")
            b.clicked.connect(lambda checked=False, f=fn: self.open_demo_named(f))
            row3.addWidget(b)
        sl.addLayout(row3)
        self.side_info = self._label("离线 · 不访问串口", "tiny")
        self.side_info.setWordWrap(True)
        sl.addWidget(self.side_info)
        sl.addWidget(self._label("采集设置", "small"))
        form = QGridLayout()
        form.setHorizontalSpacing(4)
        form.addWidget(QLabel("模式"), 0, 0)
        self.mode_combo = QComboBox()
        self.mode_combo.addItem("P2", 2)
        self.mode_combo.addItem("B", 1)
        self.mode_combo.addItem("F", 3)
        form.addWidget(self.mode_combo, 0, 1)
        form.addWidget(QLabel("速率"), 0, 2)
        self.rate_combo = QComboBox()
        for hz in ("1", "10", "100", "500", "1000"):
            self.rate_combo.addItem(hz + " Hz", int(hz) * 1000)
        self.rate_combo.setCurrentIndex(3)
        form.addWidget(self.rate_combo, 0, 3)
        self.single_check = QCheckBox("单次读取")
        form.addWidget(self.single_check, 1, 0, 1, 2)
        self.dir_combo = QComboBox()
        self.dir_combo.addItem("FWD · 行发列收", 1)
        self.dir_combo.addItem("REV · 列发行收", 2)
        self.dir_combo.currentIndexChanged.connect(self._dir_changed)
        form.addWidget(self.dir_combo, 1, 2, 1, 2)
        sl.addLayout(form)
        self.sim_hint = self._label("", "tiny")
        self.sim_hint.setWordWrap(True)
        sl.addWidget(self.sim_hint)
        self.hsplit.addWidget(self.side)
        self.hsplit.setStretchFactor(1, 1)
        self.hsplit.setSizes([248, 1000])

    # ------------------------------------------------------------------ log + status
    def _build_log_panel(self):
        self.logframe = QFrame()
        self.logframe.setObjectName("log")
        ll = QVBoxLayout(self.logframe)
        ll.setContentsMargins(4, 2, 4, 2)
        ll.setSpacing(1)
        head = QHBoxLayout()
        head.addWidget(self._label("输出", "small"))
        self.log_filter = QComboBox()
        self.log_filter.addItems(["全部", "仅警告与错误"])
        self.log_filter.currentIndexChanged.connect(self._rebuild_log_view)
        head.addWidget(self.log_filter)
        head.addStretch(1)
        self.log_unread = self._label("", "tiny")
        head.addWidget(self.log_unread)
        for text, tip, cb in (("复制", "复制输出内容", self._copy_log),
                              ("清空", "仅清空视图，不影响记录", self._clear_log),
                              ("导出", "导出日志文本", self._export_log),
                              ("收起", "收起输出面板 Ctrl+J", self._toggle_log)):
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
        self.sb_temp = QPushButton("温度 —")
        self.sb_temp.setFlat(True)
        self.sb_temp.setToolTip("打开设备健康")
        self.sb_temp.clicked.connect(lambda: self._set_page(PAGE_HEALTH))
        sb.addWidget(self.sb_temp)
        self.sb_state = QLabel("就绪")
        sb.addWidget(self.sb_state)
        self.sb_theme = QPushButton("主题")
        self.sb_theme.setFlat(True)
        self.sb_theme.clicked.connect(self._open_theme_picker)
        sb.addWidget(self.sb_theme)
        self.statusbar.setFixedHeight(24)

    # ------------------------------------------------------------------ page builders are below (part 2)

    # ------------------------------------------------------------------ PAGE BUILDERS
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
        lay.addWidget(self._label("阵列读出工作台  ·  通用 Windows 上位机", "small"))
        intro = self._label("一个窗口覆盖多板、双接口、温度、标定、记录回放与固件目录。\n"
                            "数据来源全程有文字标识；不连接硬件也可以离线体验与回放。\n"
                            "程序不会自动开始采集、自动下载或自动写入设备。", "")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        grid = QGridLayout()
        grid.setSpacing(8)
        opts = [("离线体验", "添加模拟设备（不访问串口）", self._experience_offline, "primary"),
                ("连接设备", "手动选择串口并只读握手", self._open_device_dialog, "paletteButton"),
                ("打开记录", "打开 .ardrec 记录目录回放", self._open_record_dialog, "paletteButton"),
                ("帮助", "离线手册、错误码与支持矩阵", lambda: self._set_page(PAGE_HELP), "paletteButton")]
        self.welcome_buttons = []
        for i, (title, desc, cb, role) in enumerate(opts):
            b = QPushButton(f"{title}\n{desc}")
            b.setObjectName(role)
            b.setMinimumHeight(62)
            b.clicked.connect(lambda checked=False, c=cb: c())
            grid.addWidget(b, i // 2, i % 2)
            self.welcome_buttons.append(b)
        lay.addLayout(grid)
        lay.addWidget(self._label("打开演示（共享离线样例，合成数据）", "small"))
        row = QHBoxLayout()
        for label, fn in (("V1 对话 · 12×12", "dialogue.bin"),
                          ("双向 2×3", "sim_2x3_both.bin"),
                          ("双向 24×40", "sim_24x40_both.bin")):
            b = QPushButton(label)
            b.setToolTip("播放 " + fn)
            b.clicked.connect(lambda checked=False, f=fn: self.open_demo_named(f))
            row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        note = self._label("提示：Ctrl+K 再 Ctrl+T 切换主题；Ctrl+Shift+P 命令面板；"
                           "Ctrl+B 侧栏；Ctrl+J 输出面板；F1 当前页帮助。", "small")
        note.setWordWrap(True)
        lay.addWidget(note)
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
        self.hm_dir_btn = QPushButton("切换方向")
        self.hm_dir_btn.setToolTip("切换演示中的 FWD / REV 单次会话")
        self.hm_dir_btn.clicked.connect(self._demo_toggle_direction)
        self.hm_dir_btn.setVisible(False)
        bar.addWidget(self.hm_dir_btn)
        self.hm_exit_btn = QPushButton("退出回放 / 演示")
        self.hm_exit_btn.clicked.connect(self._exit_replay)
        self.hm_exit_btn.setVisible(False)
        bar.addWidget(self.hm_exit_btn)
        bar.addStretch(1)
        v.addLayout(bar)
        self.hm_stats = self._label("有效点 — · 峰值 — · 实收帧率 — · 缺帧 —", "small")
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
        dl.addWidget(self._label("检查器 / 选中测点", "small"))
        self.hm_coord = self._label("R— / C—", "heading")
        dl.addWidget(self.hm_coord)
        self.hm_value = self._label("—", "figure")
        self.hm_value.setWordWrap(True)
        dl.addWidget(self.hm_value)
        self.hm_meta = self._label("原码 — · 质量 —", "small")
        self.hm_meta.setWordWrap(True)
        dl.addWidget(self.hm_meta)
        self.hm_ports = self._label("—", "small")
        self.hm_ports.setWordWrap(True)
        dl.addWidget(self.hm_ports)
        self.hm_time = self._label("—", "tiny")
        self.hm_time.setWordWrap(True)
        dl.addWidget(self.hm_time)
        self.hm_pressure = self._label("压力：未绑定曲线", "small")
        self.hm_pressure.setWordWrap(True)
        dl.addWidget(self.hm_pressure)
        dl.addSpacing(7)
        dl.addWidget(self._label("全阵列范围", "small"))
        self.hm_range = self._label("—", "small")
        self.hm_range.setWordWrap(True)
        dl.addWidget(self.hm_range)
        dl.addWidget(self._label("质量码计数", "small"))
        self.hm_quality = self._label("—", "tiny")
        self.hm_quality.setWordWrap(True)
        dl.addWidget(self.hm_quality)
        dl.addStretch(1)
        b = QPushButton("查看选点趋势 →")
        b.clicked.connect(lambda: self._set_page(PAGE_TREND))
        dl.addWidget(b)
        self.hm_help = self._label("单击选格 · 方向键移动\n原始色标与主题无关", "tiny")
        dl.addWidget(self.hm_help)
        body.addWidget(det)
        v.addLayout(body, 1)
        controls = QHBoxLayout()
        controls.addWidget(QLabel("色标"))
        self.hm_scale = QComboBox()
        self.hm_scale.addItem("对数 Ω", "log")
        self.hm_scale.addItem("线性 Ω", "linear")
        self.hm_scale.currentIndexChanged.connect(
            lambda i: self.heat.set_scale(self.hm_scale.itemData(i) or "log"))
        controls.addWidget(self.hm_scale)
        self.hm_lock = QCheckBox("锁定范围")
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
        self.tr_sel_label = self._label("选中测点：—", "heading")
        v.addWidget(self.tr_sel_label)
        self.tr_plot = LinePlot()
        self.tr_plot.setMinimumHeight(210)
        v.addWidget(self.tr_plot, 2)
        self.tr_info = self._label("", "small")
        self.tr_info.setWordWrap(True)
        v.addWidget(self.tr_info)
        v.addWidget(self._label("本板温度趋势（独立时间轴，断点留空）", "small"))
        self.tr_temp_plot = LinePlot()
        self.tr_temp_plot.setMinimumHeight(130)
        v.addWidget(self.tr_temp_plot, 1)
        return page

    def _build_calibration_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        v.addWidget(self._label("电阻 → 压强标定曲线", "heading"))
        desc = self._label("原始测量永远是 R16 电阻码。压力只在导入并核对曲线后作为派生结果显示；"
                           "覆盖范围之外标“未标定”，不做外推。", "small")
        desc.setWordWrap(True)
        v.addWidget(desc)
        row = QHBoxLayout()
        for text, cb in (("导入 CSV/XLSX 曲线…", self._import_calibration_dialog),
                         ("导出当前曲线…", self._export_curve_dialog),
                         ("解除绑定", self._clear_curve)):
            b = QPushButton(text)
            b.clicked.connect(cb)
            row.addWidget(b)
        row.addStretch(1)
        row.addWidget(QLabel("插值"))
        self.cal_method = QComboBox()
        self.cal_method.addItem("单调 PCHIP（电导 G=1/R）", "pchip")
        self.cal_method.addItem("分段线性", "linear")
        row.addWidget(self.cal_method)
        self.cal_method.currentIndexChanged.connect(self._cal_method_changed)
        v.addLayout(row)
        self.cal_summary = self._label("未绑定传感器曲线 — 仅显示 Ω", "heading")
        self.cal_summary.setWordWrap(True)
        v.addWidget(self.cal_summary)
        self.cal_msg = self._label("", "small")
        self.cal_msg.setWordWrap(True)
        v.addWidget(self.cal_msg)
        self.cal_detail = QPlainTextEdit()
        self.cal_detail.setReadOnly(True)
        self.cal_detail.setMinimumHeight(100)
        v.addWidget(self.cal_detail, 1)
        v.addWidget(self._label("曲线需要 CSV/XLSX 含电阻与压力列及单位（如 resistance_ohm, pressure_kpa），"
                               "电阻必须 > 0，压力必须随电导单调。同一文件含加载/卸载两个方向时拒绝导入，"
                               "请先按方向拆分。", "tiny"))
        return page

    def _build_records_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(8, 4, 8, 4)
        v.addWidget(self._label("记录与时间同步回放", "heading"))
        row = QHBoxLayout()
        b = QPushButton("打开记录目录…")
        b.clicked.connect(self._open_record_dialog)
        row.addWidget(b)
        b = QPushButton("刷新最近记录")
        b.clicked.connect(self._refresh_recent_records)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.rec_list = QListWidget()
        self.rec_list.setMaximumHeight(92)
        self.rec_list.itemDoubleClicked.connect(self._recent_record_activated)
        v.addWidget(self.rec_list)
        self.rec_info = self._label("未打开记录。打开记录目录或上方演示样例开始离线回放。", "small")
        self.rec_info.setWordWrap(True)
        v.addWidget(self.rec_info)
        row = QHBoxLayout()
        self.rec_play_btn = QPushButton("播放")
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
        row.addWidget(QLabel("倍速"))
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
                ("导出选中点 CSV…", self._export_point_dialog, "原始码 + Ω + 质量码"),
                ("导出当前帧矩阵 CSV…", self._export_matrix_dialog, "当前回放帧的全部码与解码"),
                ("导出温度 CSV…", self._export_temp_dialog, "独立温度事件流")):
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
        self.health_title = self._label("设备健康", "heading")
        v.addWidget(self.health_title)
        self.health_body = self._label("尚未选择设备。", "")
        self.health_body.setWordWrap(True)
        self.health_body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        v.addWidget(self.health_body)
        self.health_plot = LinePlot()
        self.health_plot.setMinimumHeight(140)
        v.addWidget(self.health_plot, 1)
        row = QHBoxLayout()
        self.hw_alert_enable = QCheckBox("启用温度提示阈值")
        row.addWidget(self.hw_alert_enable)
        row.addWidget(QLabel("阈值"))
        self.hw_threshold = QDoubleSpinBox()
        self.hw_threshold.setRange(-50, 200)
        self.hw_threshold.setDecimals(1)
        self.hw_threshold.setSuffix(" °C")
        self.hw_threshold.setValue(60.0)
        row.addWidget(self.hw_threshold)
        row.addWidget(QLabel("持续"))
        self.hw_duration = QSpinBox()
        self.hw_duration.setRange(1, 600)
        self.hw_duration.setSuffix(" s")
        self.hw_duration.setValue(5)
        row.addWidget(self.hw_duration)
        row.addWidget(QLabel("回差"))
        self.hw_hyst = QDoubleSpinBox()
        self.hw_hyst.setRange(0, 20)
        self.hw_hyst.setSuffix(" °C")
        self.hw_hyst.setValue(1.0)
        row.addWidget(self.hw_hyst)
        row.addStretch(1)
        v.addLayout(row)
        self.hw_alert_label = self._label("默认只记录；不开自动停机，不用结温自动做压力补偿。", "small")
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
        v.addWidget(self._label("诊断", "heading"))
        row = QHBoxLayout()
        for text, cb in (("读取状态 (GET_STATUS)", self._request_status),
                         ("重新读取 INFO", self._request_info),
                         ("复制脱敏诊断信息", self._copy_diagnostics)):
            b = QPushButton(text)
            b.clicked.connect(cb)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        self.diag_table = QTableWidget(0, 7)
        self.diag_table.setHorizontalHeaderLabels(["端口", "role", "标签", "TX 帧", "RX 帧", "CRC 错", "TX/RX 字节"])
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
        self.fw_device_label = self._label("固件中心", "heading")
        self.fw_device_label.setWordWrap(True)
        v.addWidget(self.fw_device_label)
        row = QHBoxLayout()
        self.fw_online = QCheckBox("允许联网检查更新")
        row.addWidget(self.fw_online)
        self.fw_source = QLineEdit()
        self.fw_source.setPlaceholderText("发布源 URL（https://…/catalog-v1.json 或本地文件路径）；留空 = 未配置")
        row.addWidget(self.fw_source, 1)
        self.fw_save = QPushButton("保存并检查")
        self.fw_save.clicked.connect(self._fw_save_and_check)
        row.addWidget(self.fw_save)
        self.fw_import = QPushButton("导入离线目录…")
        self.fw_import.clicked.connect(self._fw_import_catalog)
        row.addWidget(self.fw_import)
        v.addLayout(row)
        self.fw_status = self._label("未配置更新源。没有正式发布源时，只读取本次 INFO 的版本。", "small")
        self.fw_status.setWordWrap(True)
        v.addWidget(self.fw_status)
        self.fw_table = QTableWidget(0, 5)
        self.fw_table.setHorizontalHeaderLabels(["版本", "通道", "兼容性", "状态", "操作"])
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
        self.help_search.setPlaceholderText("搜索离线帮助 / 错误码 / 关键字…")
        self.help_search.textChanged.connect(self._filter_help)
        row.addWidget(self.help_search, 1)
        self.help_context_btn = QPushButton("当前设备帮助")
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
        self.help_footer = self._label("帮助内容来自随包离线手册；不加载远程资源或脚本。", "tiny")
        v.addWidget(self.help_footer)
        return page

    # ------------------------------------------------------------------ settings, theme, navigation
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
        self.sb_theme.setText("主题: " + str(data.get("name", key)))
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
        self.search_btn.setText("命令" if cramped else "搜索命令  Ctrl+Shift+P")
        self.help_btn.setText("F1" if cramped else "帮助 F1")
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

    # ------------------------------------------------------------------ board helpers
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
            # INFO.boot is a session identifier, not a bootloader version.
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
            # default: highest rate allowed by the first present role, at least 10 Hz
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
        """Modes the CURRENT interface (role) actually advertises for the current direction."""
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
        """Disable modes that the current device/interface does not announce (per direction)."""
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
            self.mode_combo.setToolTip("选择设备后按该接口 INFO 声明开放模式")
        else:
            words = ", ".join(P.MODE_NAMES.get(m, str(m)) for m in allowed) or "无"
            self.mode_combo.setToolTip(f"该端口当前声明可用的模式：{words}；未开放项已禁用")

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
        menu.addAction("复制 UID", lambda: QGuiApplication.clipboard().setText(b.uid_hex))
        menu.addAction("重新读取 INFO", lambda: self.engine.request_info(key))
        menu.addAction("读取状态 GET_STATUS", lambda: self.engine.request_status(key))
        menu.addAction("打开本板使用卡 / 帮助", lambda: self._device_help(b))
        menu.addAction("打开本板固件中心", lambda: self._fw_for_board(b))
        if b.ports:
            menu.addSeparator()
            menu.addAction("断开此设备", lambda: self.engine.disconnect_board(key))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _device_help(self, b):
        self._set_page(PAGE_HELP)
        self.open_help_context(device=b)

    def _fw_for_board(self, b):
        self._select_board(b.key)
        self._set_page(PAGE_FW)
        self._force_fw_refresh = True
        self.refresh()

    # ------------------------------------------------------------------ simulators and demos
    def _add_sim_preset(self, preset: str):
        self._log("INFO", "模拟", f"添加模拟设备：{preset}（不访问串口）")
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
            self._log("ERROR", "模拟", str(exc))
            return None
        return made

    def _experience_offline(self):
        self._add_sim_preset("l1_dual")
        self._add_sim_preset("sim24")
        self._set_page(PAGE_HEAT)
        self._log("INFO", "离线体验", "已添加模拟 L1（双口）与 SIM 24×40；点“开始”后才会收到合成帧。")

    def open_demo_named(self, fn):
        path = resources.examples_dir() / fn
        try:
            d = demo_module.load_demo(path)
        except Exception as exc:
            self._log("ERROR", "演示", f"无法读取 {fn}: {exc}")
            return
        self._load_demo(d)

    def _load_demo(self, d):
        self.recording = None
        self.demo = d
        self.demo_session_i = 0
        self.heat.set_data(d.sessions[0].codes, d.rows, d.cols)
        self._set_page(PAGE_HEAT)
        self._log("INFO", "演示", f"已载入 {d.title}（{d.rows}×{d.cols}，{len(d.sessions)} 个会话，合成样例）")

    def _demo_toggle_direction(self):
        if self.demo is None or len(self.demo.sessions) < 2:
            return
        self.demo_session_i = (self.demo_session_i + 1) % len(self.demo.sessions)
        s = self.demo.sessions[self.demo_session_i]
        self.heat.set_data(s.codes, self.demo.rows, self.demo.cols)
        self._log("INFO", "演示", f"切换到 {s.direction_name} · sid {s.sid} · 逻辑矩阵为板端还原结果")

    def _exit_replay(self):
        self.demo = None
        self.recording = None
        self.replay_playing = False
        self.rec_play_btn.setText("播放")
        self.rec_slider.setEnabled(False)
        self.rec_play_btn.setEnabled(False)
        self.refresh()

    # ------------------------------------------------------------------ capture actions
    def _main_action(self):
        b = self._current_board()
        if b is None:
            self._log("WARN", "采集", "没有可操作的设备：请先添加模拟设备或连接串口")
            return
        if self.demo is not None or self.recording is not None:
            # Replay/demo is a read-only data context.  Only stopping an
            # already-running background capture is allowed (and must name it).
            if b is not None and b.state in ("capturing", "waiting_first", "starting",
                                             "stopping", "stop_unconfirmed"):
                ok, msg = self.engine.stop_capture(b.key)
                if not ok and msg:
                    self._log("WARN", "采集", msg)
            else:
                self._log("WARN", "演示/回放", "当前为只读数据上下文：不启动采集，不更改设备配置")
            return
        if b.state in ("capturing", "waiting_first", "starting"):
            ok, msg = self.engine.stop_capture(b.key)
            if not ok and msg:
                self._log("WARN", "采集", msg)
            return
        if b.state in ("stopping", "stop_unconfirmed"):
            self._log("WARN", "采集", "停止尚未确认；请等待设备应答后再操作")
            return
        mode = int(self.mode_combo.currentData() or 2)
        mhz = int(self.rate_combo.currentData() or 500000)
        single = self.single_check.isChecked()
        direction = int(self.dir_combo.currentData() or 1)
        self._save_capture_controls(b.key)
        ok, msg = self.engine.start_capture(b.key, mode=mode, single=single, mhz=mhz, direction=direction)
        if not ok:
            self._log("WARN", "采集", "未开始：" + msg)

    def _toggle_record(self):
        b = self._current_board()
        if b is None:
            return
        if b.recorder is not None:
            ok, path = self.engine.stop_recording(b.key)
            if ok:
                self._log("INFO", "记录", f"已结束并保存：{path}")
        else:
            if b.session is None or not b.session.active:
                self._log("WARN", "记录", "请先开始采集，再开始记录")
                return
            ok, path = self.engine.start_recording(b.key)
            if ok:
                self._log("INFO", "记录", f"开始记录原始帧 → {path}")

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

    # ------------------------------------------------------------------ log helpers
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
            self.log_unread.setText(f"新 {len(new)}")

    def _rebuild_log_view(self, *a):
        self.log.clear()
        for level, source, text, wall in self._log_lines:
            if self.log_filter.currentIndex() == 1 and level not in ("WARN", "ERROR"):
                continue
            class _E:  # noqa: simple namespace
                pass
            e = _E()
            e.level, e.source, e.text, e.wall = level, source, text, wall
            self.log.appendPlainText(self._fmt_log(e))

    def _copy_log(self):
        QGuiApplication.clipboard().setText(self.log.toPlainText())
        self._log("INFO", "输出", "已复制输出文本")

    def _clear_log(self):
        self.log.clear()
        self._log_lines.clear()
        self._log("INFO", "输出", "已清空输出视图（记录文件不受影响）")

    def _export_log(self):
        p, _ = QFileDialog.getSaveFileName(self, "导出日志文本", str(Path.home() / "arrayreader_log.txt"),
                                           "文本 (*.txt)")
        if not p:
            return
        Path(p).write_text(self.log.toPlainText(), encoding="utf-8-sig")
        self._log("INFO", "输出", f"日志已导出：{p}")

    # ------------------------------------------------------------------ calibration
    def _import_calibration_dialog(self):
        p, _ = QFileDialog.getOpenFileName(self, "导入压力标定曲线", str(Path.home()),
                                           "标定表 (*.csv *.xlsx *.xlsm);;所有文件 (*)")
        if p:
            self._import_calibration_path(p)

    @staticmethod
    def _curve_snapshot(curve, method):
        """Immutable-ish snapshot written to the manifest (no live Curve object)."""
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
                               snap.get("unit_p", "kPa"), snap.get("direction", "未标注"),
                               pts, snap.get("created", ""), snap.get("notes", ""))
        except Exception:
            return None

    def _active_calibration_snapshot(self):
        """Replay uses the recorded snapshot; live uses the binding of the selected board."""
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
                self.cal_summary.setText("回放：录制时未绑定传感器曲线 — 仅显示 Ω")
            elif self.demo is not None:
                self.cal_summary.setText("演示：仅提供合成电阻，无传感器曲线")
            else:
                cur_b = self._current_board()
                self.cal_summary.setText("未绑定传感器曲线 — 仅显示 Ω" if cur_b is not None
                                         else "未选择设备")
            self.cal_detail.clear()
            return
        curve = self._curve_from_snapshot(snap)
        if curve is None:
            self.cal_summary.setText("曲线快照无效 — 仅显示 Ω")
            self.cal_detail.clear()
            return
        lo, hi = curve.resistance_range()
        plo, phi = curve.pressure_range()
        method = snap.get("method", "pchip")
        prefix = "回放录制曲线" if self.recording is not None else "已绑定曲线"
        self.cal_summary.setText(f"{prefix} · {curve.sensor_id} / {curve.version} · {curve.n} 点 · "
                                 f"{curve.direction} · {'PCHIP' if method == 'pchip' else '分段线性'}")
        lines = [f"来源：{curve.source}",
                 f"电阻单位：{curve.unit_r}  压力单位：{curve.unit_p}",
                 f"电阻范围：{lo:.1f} – {hi:.1f} Ω  压力范围：{plo:.3f} – {phi:.3f} {curve.unit_p}",
                 f"换算：G = 1/R → {('单调 PCHIP' if method == 'pchip' else '分段线性')} → 压力",
                 "覆盖范围外：未标定（不外推）", ""]
        for r, pp in sorted(curve.points)[:8]:
            lines.append(f"  {r:.3f} Ω → {pp:.3f} kPa")
        if curve.n > 8:
            lines.append("  …")
        self.cal_detail.setPlainText("\n".join(lines))

    def _import_calibration_path(self, path):
        try:
            imp = calib.parse_calibration(path)
        except Exception as exc:
            self.cal_msg.setText("导入失败：" + str(exc))
            self._log("WARN", "标定", "导入失败：" + str(exc))
            return False
        if not self.selected_key:
            self.cal_msg.setText("请先选择一台设备，再绑定曲线。")
            return False
        method = self.cal_method.currentData() or "pchip"
        snapshot = self._curve_snapshot(imp.curve, method)
        # Bind ONLY to this board (board_key); another board stays unbound.
        self.engine.set_calibration(self.selected_key, snapshot)
        self.curve = imp.curve
        self.cal_msg.setText("；".join(imp.warnings) or "校验通过：单位、单调性与重复点检查通过。")
        self._refresh_calibration_view()
        self._log("INFO", "标定", f"已为 {self._board_short(self._current_board())} 绑定曲线 "
                                   f"{imp.curve.sensor_id} ({imp.curve.n} 点)")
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
        # Changing the method updates only the selected board's live binding.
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
            self.cal_msg.setText("当前没有曲线可导出。")
            return
        p, _ = QFileDialog.getSaveFileName(self, "导出曲线 CSV", str(Path.home() / "curve.csv"),
                                           "CSV (*.csv)")
        if p:
            calib.save_curve_csv(curve, p)
            self._log("INFO", "标定", f"曲线已导出：{p}")

    def _current_pressure(self, code, ohm):
        snap = self._active_calibration_snapshot()
        if not snap:
            return "压力：未绑定曲线"
        if code is None:
            return "压力：—"
        if code > r16.MAX_CODE:
            return "压力：—（质量码无效，不能换算）"
        curve = self._curve_from_snapshot(snap)
        if curve is None:
            return "压力：未绑定曲线"
        method = snap.get("method", self.cal_method.currentData() or "pchip")
        v, reason = calib.pressure_for_resistance(curve, float(ohm), method)
        if v is None:
            return f"压力：{reason or '未标定'}"
        tag = "回放·录制曲线" if self.recording is not None else f"{curve.sensor_id} / {curve.version}"
        return f"压力：{v:.2f} {curve.unit_p}（{tag}）"

    # ------------------------------------------------------------------ firmware center actions
    def _fw_save_and_check(self):
        url = self.fw_source.text().strip()
        online = self.fw_online.isChecked()
        self.settings.setValue("source_url", url)
        self.settings.setValue("online", "1" if online else "0")
        self.settings.sync()
        self.fw.configure(source_url=url or None, online=online)
        if url:
            if url.lower().startswith("https://") and not online:
                self._log("INFO", "固件", "联网检查已关闭：仅使用本地已验证缓存，不发外部请求")
            else:
                self.fw.check_async(manual=True)
        else:
            self._log("INFO", "固件", "未配置更新源：仅显示本次 INFO 的实读版本")
        self._force_fw_refresh = True
        self._tree_sig = None
        self.refresh()

    def _fw_import_catalog(self):
        p, _ = QFileDialog.getOpenFileName(self, "导入离线签名目录快照", str(Path.home()),
                                           "JSON (*.json);;所有文件 (*)")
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
            self._log("INFO", "固件", f"已导入离线目录快照：{p}")
            self._auto_check_serial = None
            self._force_fw_refresh = True
            self._tree_sig = None
            self.refresh()
            return True
        except Exception as exc:
            self._log("WARN", "固件", f"离线目录导入失败：{exc}")
            self._force_fw_refresh = True
            self.refresh()
            return False

    def _fw_download(self, device, target):
        """Download+verify runs in a worker thread; the UI thread returns at once."""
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
                    self._log("INFO", "固件", f"已下载并校验 v{vv} → {res.get('path')}（仅缓存，未写入设备）")
                else:
                    self._log("WARN", "固件", f"下载失败：{res.get('error', '')}")
            except Exception:
                pass

        threading.Thread(target=work, name="FirmwareDownload", daemon=True).start()

    # ------------------------------------------------------------------ refresh engine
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
                    self.rec_play_btn.setText("播放")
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
                self._log("ERROR", "界面", f"{type(exc).__name__}: {exc}")
            except Exception:
                pass

    # ------------------------------------------------------------------ tree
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
                line1 += " · 只读"
            line2 = vd.text
            it = QTreeWidgetItem([line1 + "\n" + line2])
            it.setData(0, Qt.UserRole, b.key)
            it.setSizeHint(0, QSize(0, 46))
            it.setToolTip(0, f"{self.engine.board_display(b)}\nUID {b.uid_hex}\n{vd.text}\n"
                             f"{vd.detail or ''}\n调用：{b.last_error or '—'}\n来源：{'模拟' if b.source == 'sim' else '串口'}")
            self.tree.addTopLevelItem(it)
            for role, pid in sorted(b.ports.items()):
                p = self.engine.ports.get(pid)
                cit = QTreeWidgetItem([f"{P.ROLE_NAMES.get(role, role)} · {p.label if p else '—'} · role {role}"])
                cit.setData(0, Qt.UserRole + 1, None)
                it.addChild(cit)
            if b.conflict:
                it.addChild(QTreeWidgetItem(["⚠ " + b.conflict]))
            if b.readonly_reason:
                it.addChild(QTreeWidgetItem(["只读：" + b.readonly_reason]))
            if info is not None and info.bidir is not None:
                it.addChild(QTreeWidgetItem([f"双向草案 · profile {info.bidir.profile_id} rev {info.bidir.profile_rev}"]))
            cs = self.engine.calibrations.get(b.key)
            if cs:
                it.addChild(QTreeWidgetItem([f"曲线：{cs.get('sensor_id')} {cs.get('version')} · "
                                             f"{cs.get('method', 'pchip')} · {cs.get('direction', '')}"]))
            else:
                it.addChild(QTreeWidgetItem(["传感器 / 曲线：未绑定"]))
            if b.key == self.selected_key:
                cur = it
        for p in self.engine.ports.values():
            if p.board_key is None:
                wit = QTreeWidgetItem([f"{p.label} · 等待设备应答\n端口存在，尚未收到有效 INFO · 不显示历史版本"])
                wit.setFlags(wit.flags() & ~Qt.ItemIsSelectable)
                wit.setSizeHint(0, QSize(0, 42))
                self.tree.addTopLevelItem(wit)
        self.tree.expandAll()
        if cur is not None:
            self.tree.setCurrentItem(cur)
        self.tree.blockSignals(False)
        self.side_info.setText(f"{len(boards)} 台设备 · 端口 {len(self.engine.ports)} · "
                               f"{'离线模拟，无串口访问' if all(b.source == 'sim' for b in boards) else '含串口设备'}")
        if self.selected_key and getattr(self, '_controls_key', None) != self.selected_key:
            self._controls_key = self.selected_key
            self._load_capture_controls(self.selected_key)

    def _refresh_top(self, b):
        if self.demo is not None:
            badge, style = "演示 · 离线合成", "badgeWarn"
        elif self.recording is not None:
            badge, style = "历史回放", "badgeWarn"
        elif b is not None:
            badge = "模拟 · 非实测" if b.source == "sim" else "实测"
            style = "badgeWarn" if b.source == "sim" else "badgeOk"
        else:
            badge, style = "离线", "badge"
        self.badge.setText(badge)
        self._set_object(self.badge, style)
        if b is not None:
            self.cur_label.setText(f"{self.engine.board_display(b)} · {short_uid(b.uid_hex)}")
        else:
            self.cur_label.setText("无设备")
        short = self._board_short(b) if b is not None else ""
        active = b is not None and b.state in ("capturing", "waiting_first", "starting")
        replay = self.demo is not None or self.recording is not None
        if replay:
            if active:
                # Still offer a target-labelled stop for a background capture.
                self.main_btn.setText("停止 · " + short + "（后台采集）")
                self._set_object(self.main_btn, "danger")
                self._set_btn_icon(self.main_btn, "stop", True)
            else:
                self.main_btn.setText("只读 · " + ("演示" if self.demo is not None else "回放"))
                self._set_object(self.main_btn, "mainAction")
                self._set_btn_icon(self.main_btn, "play", True)
        elif active:
            self.main_btn.setText("停止 · " + short)
            self._set_object(self.main_btn, "danger")
            self._set_btn_icon(self.main_btn, "stop", True)
        elif b is not None and b.state in ("stopping", "stop_unconfirmed"):
            self.main_btn.setText("停止确认中 · " + short)
            self._set_object(self.main_btn, "danger")
            self._set_btn_icon(self.main_btn, "stop", True)
        else:
            self.main_btn.setText("开始 · " + short if b is not None else "开始")
            self._set_object(self.main_btn, "mainAction")
            self._set_btn_icon(self.main_btn, "play", True)
        rec_on = b is not None and b.recorder is not None
        self.record_btn.setText("结束记录" if rec_on else "记录")
        self.record_btn.setEnabled(not replay and b is not None and (rec_on or (b.session is not None and b.session.active)))
        # direction combo only editable for simulated bidirectional board
        bi = b.info.bidir is not None if b is not None and b.info is not None else False
        self.dir_combo.setEnabled(not replay and bool(bi) and b.source == "sim")
        self.single_check.setEnabled(not replay and b is not None)
        self.mode_combo.setEnabled(not replay)
        self.rate_combo.setEnabled(not replay)
        self._refresh_mode_options(b)
        # Small-screen banner: current running version remains an entry even
        # when the device sidebar is collapsed.
        if b is not None:
            vtxt = self._version_decision(b).text
            self.top_version.setText(vtxt)
            self.top_version.setToolTip(vtxt + " · 点击打开本板固件中心")
        self.top_version.setVisible(b is not None and not self.side.isVisible())

    def _refresh_statusbar(self, b):
        if self.demo is not None:
            fresh = self.demo.sessions[self.demo_session_i]
            self.sb_items["board"].setText("演示 · " + self.demo.name)
            self.sb_items["proto"].setText("协议 1.0/1.1 样例")
            self.sb_items["mode"].setText("单次 · " + fresh.direction_name)
            self.sb_items["request"].setText("—")
            self.sb_items["rate"].setText("—")
            self.sb_items["recv"].setText("—")
            self.sb_items["gap"].setText("—")
            self.sb_items["record"].setText("离线演示")
            self.sb_state.setText("演示数据（合成）")
        elif self.recording is not None:
            r = self.recording
            self.sb_items["board"].setText("回放 · " + Path(r.path).name)
            self.sb_items["proto"].setText("记录 " + str(r.manifest.get("app_version", "")))
            self.sb_items["mode"].setText((r.manifest.get("session") or {}).get("direction", "—"))
            self.sb_items["request"].setText("—")
            self.sb_items["rate"].setText("—")
            self.sb_items["recv"].setText("帧 " + str(self.replay_index))
            self.sb_items["gap"].setText("—")
            self.sb_items["record"].setText("历史回放")
            self.sb_state.setText(f"回放 {self.replay_t:.3f} s")
        elif b is None:
            self.sb_items["board"].setText("无设备")
            for k in ("proto", "mode", "request", "rate", "recv", "gap", "record"):
                self.sb_items[k].setText("—")
            self.sb_state.setText("就绪 · 离线")
        else:
            info = b.info
            self.sb_items["board"].setText(self.engine.board_display(b))
            self.sb_items["proto"].setText(f"协议 1.{info.minor if info else 0}")
            s = b.session
            if s is not None and s.active:
                self.sb_items["mode"].setText(f"{P.MODE_NAMES.get(s.mode, '—')} · "
                                              f"{'单次' if s.single else str(round(s.mhz_ack / 1000, 1)) + ' Hz'}")
                self.sb_items["request"].setText("请求 " + ("单次" if s.single else f"{s.mhz_req / 1000:g} Hz"))
                self.sb_items["rate"].setText("ACK 确认 " + ("单次" if s.single else f"{s.mhz_ack / 1000:g} Hz"))
            else:
                # Follow the current selection for the idle hint (never hard-code P2).
                md = self.mode_combo.currentData()
                self.sb_items["mode"].setText((P.MODE_NAMES.get(md, str(md)) if md is not None
                                                else "—") + " · 待采集")
                req_hz = int(self.rate_combo.currentData() or 0)
                self.sb_items["request"].setText("请求 " + ("单次" if self.single_check.isChecked()
                                                         else f"{req_hz / 1000:g} Hz"))
                self.sb_items["rate"].setText("ACK 确认 —")
            self.sb_items["recv"].setText(f"有效收帧 {len(b.rate_times)} 帧/s")
            self.sb_items["draw"].setText(f"界面绘制 {self._draw_rate():.1f} Hz")
            self.sb_items["gap"].setText(f"缺帧 {b.gaps_total}")
            self.sb_items["record"].setText(("记录中 " + str(b.recorder.n)) if b.recorder is not None
                                            else ("未记录" if b.session is None or not b.session.active else "可记录"))
            if b.session is not None and b.state in ("capturing", "waiting_first", "idle") and b.latest_codes is not None:
                age = time.monotonic() - b.latest_host
                self.sb_state.setText((STATE_CN.get(b.state, b.state) + f" · 数据 {fmt_age(age)}"))
            else:
                self.sb_state.setText(STATE_CN.get(b.state, b.state))
        # temp short entry (never use online temperature while replaying)
        text = "温度 —"
        if self.recording is not None:
            for s0 in self._replay_temp_sources():
                if s0.get("status") == 0 and s0.get("value_centi") is not None:
                    text = (f"{TEMP_KIND_NAME.get(s0.get('kind'), '温度')} "
                            f"{s0['value_centi'] / 100:.1f} °C（回放）")
                    break
            if text == "温度 —":
                text = "温度（回放）—"
        elif self.demo is not None:
            text = "温度 —（演示无温度）"
        elif b is not None:
            now = time.monotonic()
            srcs = b.info.temp_sources if b.info else ()
            offline = b.state in ("lost", "disconnected") or not b.ports
            if offline:
                text = "温度 离线"
            elif not srcs:
                text = "温度 不支持"
            else:
                for d in srcs:
                    st = b.temps.get(d.source_id)
                    if st is not None and st.effective_status(now) == 0 and st.value_centi is not None:
                        text = f"{TEMP_KIND_NAME.get(d.kind, '温度')} {st.value_centi / 100:.1f} °C"
                        break
                if text == "温度 —":
                    for d in srcs:
                        st = b.temps.get(d.source_id)
                        if st is not None and st.ever_valid and st.last_valid_value_centi is not None:
                            la = st.last_valid_age_us(now) or 0
                            text = (f"{TEMP_KIND_NAME.get(d.kind, '温度')} 已过期 · 上次 "
                                    f"{st.last_valid_value_centi / 100:.1f} °C · {la / 1e6:.1f} 秒前")
                            break
                if text == "温度 —":
                    for d in srcs:
                        st = b.temps.get(d.source_id)
                        if st is not None and st.status != -1:
                            text = f"{TEMP_KIND_NAME.get(d.kind, '温度')} {TEMP_STATUS_CN.get(st.status, st.status)}"
                            break
        self.sb_temp.setText(text)
        self.sb_temp.setToolTip(text + " · 点击打开设备健康")
        self.sb_state.setText(self.sb_state.text())

    def _draw_rate(self):
        now = time.monotonic()
        while self._draw_times and now - self._draw_times[0] > 1.0:
            self._draw_times.popleft()
        self._draw_times.append(now)
        return float(len(self._draw_times))

    # ------------------------------------------------------------------ heatmap
    def _replay_view(self):
        if self.demo is not None:
            s = self.demo.sessions[self.demo_session_i]
            return {"kind": "demo", "codes": s.codes, "rows": self.demo.rows, "cols": self.demo.cols,
                    "direction": s.direction, "sid": s.sid, "label": "演示 · 离线合成",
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
                    "label": "历史回放", "info": None, "index": i}
        return None

    def _refresh_heat(self, b):
        view = self._replay_view()
        if view is not None:
            codes, rows, cols = view["codes"], view["rows"], view["cols"]
            self.hm_mode_label.setVisible(True)
            self.hm_exit_btn.setVisible(True)
            if view["kind"] == "demo":
                s = self.demo.sessions[self.demo_session_i]
                self.hm_mode_label.setText(f"演示 · 离线合成 · 会话 {self.demo_session_i + 1}/{len(self.demo.sessions)} "
                                           f"· {s.direction_name} · sid {s.sid}")
                other = self.demo.sessions[(self.demo_session_i + 1) % len(self.demo.sessions)]
                self.hm_dir_btn.setVisible(len(self.demo.sessions) > 1)
                self.hm_dir_btn.setText(f"切换方向 → {other.direction_name} · sid {other.sid}")
            else:
                self.hm_mode_label.setText(f"历史回放 · {Path(self.recording.path).name} · frame {self.replay_index}")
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
            self.hm_stats.setText("尚无数据 · 等待开始采集或打开演示")
            self.hm_coord.setText("R— / C—")
            self.hm_value.setText("—")
            self.hm_meta.setText("原码 — · 质量 —")
            self.hm_ports.setText("—")
            self.hm_time.setText("—")
            self.hm_pressure.setText("压力：未绑定曲线")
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
        self.hm_meta.setText(f"原码 {code} · 质量 {r16.QUALITY_LABEL[q]}")
        self.hm_time.setText(self._heat_time_text(b, view))
        self.hm_pressure.setText(self._current_pressure(code, ohm))
        # port role from wiring information (never guessed from COM names)
        info = view["info"] if view is not None else (b.info if b is not None else None)
        self.hm_ports.setText(self._port_text(info, r, c, view["direction"] if view else (b.session.direction if b and b.session else 1)))
        qc = self._qcounts
        self._refresh_heat_stats(b, view, codes, rows, cols, qc)
        # marker when invalid
        self.hm_caption.setText(f"{rows}×{cols} · 逻辑行优先 · "
                                f"{'模拟' if (view is None and b is not None and b.source == 'sim') or (view and view['kind']=='demo') else ('实测' if view is None else '历史')}")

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
        self.hm_stats.setText(f"有效点 {valid}/{total} · 峰值 {r16.format_ohm(peak)} · 实收 {fps:.1f} 帧/s · 缺帧 {gaps}")
        self.hm_range.setText(f"最小 {r16.format_ohm(lo)}\n最大 {r16.format_ohm(peak)}\n平均 {r16.format_ohm(avg)}")
        labels = ("有效", "保留码", "饱和", "超量程", "无效")
        self.hm_quality.setText(" · ".join(f"{labels[i]} {qc[i]}" for i in range(5) if i < len(labels)))

    def _heat_time_text(self, b, view):
        if view is not None:
            if view["kind"] == "demo":
                s = self.demo.sessions[self.demo_session_i]
                return f"演示样例 · t_us {s.t_us} · 单次快照（合成）"
            idx = self.recording.index[self.replay_index]
            return (f"回放 {self.replay_t:.3f} s / {self.recording.duration_s():.3f} s · "
                    f"seq {idx['seq']} · t_us {idx['us']}")
        if b is not None and b.latest_codes is not None:
            return (f"seq {b.latest_seq} · t_us {b.latest_us} · 主机 {fmt_age(time.monotonic() - b.latest_host)}")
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
                    return f"REV · 驱动 P{cp} → 接收 P{rp}（逻辑坐标不转置）"
                return f"FWD · 驱动 P{rp} → 接收 P{cp}"
            except Exception:
                return "双向映射"
        if getattr(info, "model", None) == 1:
            return "L1 固定行列 · R16 · 占位端口 P?" if False else "L1 固定行发列收 · R16"
        return "由设备与档案决定"

    # ------------------------------------------------------------------ trend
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
            nm = TEMP_KIND_NAME.get(st.kind if st else 0, f"源 {sid}")
            out.append((f"{nm} #{sid}", xs, ys, None))
        return out

    def _refresh_trend(self, b):
        r, c = self.heat.sel_r, self.heat.sel_c
        if self.heat.codes is None:
            self.tr_sel_label.setText("选中测点：—")
            self.tr_plot.set_series([], "选点趋势", "Ω")
            self.tr_info.setText("尚无数据。回到热图开始采集或打开演示。")
            self.tr_temp_plot.set_series([], "温度趋势", "°C")
            return
        self.tr_sel_label.setText(f"选中测点：R{r + 1:02} / C{c + 1:02} · {self.hm_value.text()}")
        view = self._replay_view()
        if view is not None and view["kind"] == "demo":
            self.tr_plot.set_series([], "演示样例为单帧快照，无连续时间序列", "Ω")
            self.tr_info.setText("演示提供两个方向的单次矩阵；没有时间轴，因此不绘制伪造趋势。")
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
                                    f"回放选点 · 最近 {len(xs)} 帧", "Ω")
            self.tr_info.setText(f"回放时间轴：{self.replay_t:.3f} s / {rec.duration_s():.3f} s · "
                                 f"录制时固件 v{(rec.manifest.get('board') or {}).get('app_version', '?')}")
        else:
            hist = list(b.recent) if b is not None else []
            if not hist:
                self.tr_plot.set_series([], "选点趋势", "Ω")
                self.tr_info.setText("尚无连续帧。开始采集后显示最近缓冲（约 600 帧）。")
            else:
                idx = r * b.cols + c
                first = hist[0][0]
                xs = [((u - first) & 0xFFFFFFFF) / 1e6 for u, _, _ in hist]
                ys = []
                for _, _, codes in hist:
                    code = int(codes[idx])
                    ys.append(float(r16.R16_LUT[code]) if code <= r16.MAX_CODE else None)
                self.tr_plot.set_series([(f"R{r + 1}C{c + 1}", xs, ys, None)],
                                        f"选点趋势 · 最近 {len(xs)} 帧（板端时间）", "Ω")
                self.tr_info.setText(f"最近 {len(xs)} 帧 · 跨度 {xs[-1] - xs[0]:.2f} s · "
                                     f"最新 {self.hm_value.text()} · 缺帧 {b.gaps_total} · 仅显示缓冲窗口")
        if b is not None:
            self.tr_temp_plot.set_series(self._temp_series(b), "本板温度趋势（独立采样时刻）", "°C")
        else:
            self.tr_temp_plot.set_series([], "温度趋势", "°C")

    # ------------------------------------------------------------------ health
    def _replay_temp_sources(self):
        """Temperature entries for the current replay time from the recording only."""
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
            nm = TEMP_KIND_NAME.get(kinds.get(sid), f"源 {sid}")
            out.append((f"{nm} #{sid}", xs, ys, None))
        return out

    def _refresh_health_history(self):
        rec = self.recording
        srcs = self._replay_temp_sources()
        self.health_title.setText("设备健康 · 历史回放（录制时间轴）")
        lines = [f"回放 {self.replay_t:.3f} / {rec.duration_s():.3f} s · "
                 f"以下为录制时温度，不是在线设备读数"]
        if not srcs:
            lines.append("该记录没有温度事件。")
        for s0 in srcs:
            nm = TEMP_KIND_NAME.get(s0.get("kind"), f"源 {s0.get('source_id')}")
            st = s0.get("status", -1)
            if st == 0 and s0.get("value_centi") is not None:
                lines.append(f"{nm}    {s0['value_centi'] / 100:.1f} °C    "
                             f"样本 {(s0.get('age_us') or 0) / 1e6:.1f} s 前 · 有效")
            elif st == 6:
                lines.append(f"{nm}    已过期（录制时样本年龄超出限值）")
            elif st == -1:
                lines.append(f"{nm}    该回放时刻尚无温度样本")
            else:
                lines.append(f"{nm}    {TEMP_STATUS_CN.get(st, str(st))}")
        if not any(s0.get("kind") == 2 for s0 in srcs):
            lines.append("传感器温度    未配备")
        lines.append("")
        lines.append("历史回放温度取自录制 temp 事件流，按录制时间轴查找；不回退到在线设备温度。")
        self.health_body.setText("\n".join(lines))
        self.health_plot.set_series(self._replay_temp_series(), "回放温度趋势（录制时间轴）", "°C")
        self.hw_alert_label.setText("历史回放：仅展示录制值，不进行在线阈值判断。")
        self.health_extra.setText(f"来源 历史回放 · 记录 {Path(rec.path).name} · "
                                   f"顶部显示时间为回放时间轴")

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
            self.health_title.setText("设备健康")
            self.health_body.setText("尚未选择设备。")
            self.health_plot.set_series([], "温度趋势", "°C")
            return
        info = b.info
        self.health_title.setText(f"设备健康 · {self.engine.board_display(b)} · {info.rows}×{info.cols}")
        rows = []
        offline = b.state in ("lost", "disconnected") or not b.ports
        if offline:
            rows.append(("设备离线：温度读数已停止更新；下述“上次”仅为失联前的末次有效值，不是当前读数。", True))
        if not info.temp_sources:
            rows.append(("温度遥测：该固件未声明温度源（旧固件不支持，不发送 GET_TEMP）。", False))
        else:
            for d in info.temp_sources:
                nm = TEMP_KIND_NAME.get(d.kind, f"源 {d.source_id}")
                st = b.temps.get(d.source_id)
                if offline:
                    if st is not None and st.ever_valid and st.last_valid_value_centi is not None:
                        la = st.last_valid_age_us(now) or 0
                        rows.append((f"{nm} 离线 · 上次 {st.last_valid_value_centi / 100:.1f} °C · "
                                     f"{la / 1e6:.1f} 秒前", True))
                    else:
                        rows.append((f"{nm} 离线（无历史有效值）", True))
                    continue
                if st is None or st.status == -1:
                    rows.append((f"{nm}   等待读数（尚未收到 TEMP）", False))
                    continue
                eff = st.effective_status(now)
                if eff == 0:
                    rows.append((f"{nm}    {st.value_centi / 100:.1f} °C    "
                                 f"样本 {(st.age_us(now) or 0) / 1e6:.1f} s 前 · 有效", False))
                elif eff == 6:
                    if st.ever_valid and st.last_valid_value_centi is not None:
                        la = st.last_valid_age_us(now) or 0
                        rows.append((f"{nm}已过期 · 上次 {st.last_valid_value_centi / 100:.1f} °C · "
                                     f"{la / 1e6:.1f} 秒前", True))
                    else:
                        rows.append((f"{nm}已过期（无历史有效值）", True))
                else:
                    rows.append((f"{nm}    {TEMP_STATUS_CN.get(eff, str(eff))}", False))
            if not any(d.kind == 2 for d in info.temp_sources):
                rows.append(("传感器温度    未配备", False))
        rows.append(("", False))
        rows.append(("MCU 结温不是传感器本体温度；温度不改变采集状态，不参与自动压力补偿。", False))
        self.health_body.setText(self._health_html(rows))
        self.health_plot.set_series(self._temp_series(b), "温度趋势（采样时刻，非矩阵时间）", "°C")
        # simple threshold hint with duration and hysteresis (advisory only)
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
                            alert = f"温度提示：{TEMP_KIND_NAME.get(d.kind, '温度')} {v:.1f} °C ≥ {th:.1f} °C 已持续 {dur} s（仅提示，不停机）"
                    elif v < th - hyst:
                        self._alert_since.pop(key, None)
        self.hw_alert_label.setText(alert or ("提示阈值已开启：仅本地文字提示，不自动停机，不自动补偿。" if self.hw_alert_enable.isChecked()
                                               else "默认只记录；不开自动停机，不用结温自动做压力补偿。"))
        self.health_extra.setText(f"温度查询：1 Hz · 端口 {'当前 owner' if b.session and b.session.active else '空闲优先 USB1'} · "
                                   f"来源 {('模拟' if b.source == 'sim' else '串口')} · 周期取自 INFO 0x20 温度声明")

    # ------------------------------------------------------------------ diagnostics
    def _diagnose_text(self, b):
        lines = [f"ArrayReader {APP_VERSION}  ·  协议 V{PROTOCOL_VERSION}  ·  只读诊断（已脱敏）"]
        if b is None:
            lines.append("没有设备。")
            return "\n".join(lines)
        info = b.info
        lines.append(f"设备 {self.engine.board_display(b)}  ·  UID …{b.uid_hex[-4:]}  ·  来源 {b.source}  ·  model {b.model}")
        if info:
            lines.append(f"固件 {info.app_version or '未知'}  ·  硬件修订 {info.hw_revision or '未知'}  ·  "
                         f"minor {info.minor}  ·  {info.rows}×{info.cols}  ·  map_id {info.map_id}  ·  "
                         f"fmt {info.fmt}  ·  caps 0x{info.caps:X}")
            lines.append(f"max_acq {info.max_acq} mHz  ·  max_port {info.max_port} mHz  ·  "
                         f"温度源 {[(d.source_id, d.kind, d.period_ms) for d in info.temp_sources]}")
            if info.version_problem:
                lines.append("版本字段问题：" + info.version_problem)
            if info.temp_problem:
                lines.append("温度声明问题：" + info.temp_problem)
            if info.bidir_problem:
                lines.append("双向扩展问题：" + info.bidir_problem)
        if b.conflict:
            lines.append("冲突：" + b.conflict)
        if b.readonly_reason:
            lines.append("只读：" + b.readonly_reason)
        lines.append(f"状态 {b.state}  ·  最近停止原因 {b.last_stop_reason or '—'}  ·  错误 {b.last_error or '—'}")
        s = b.session
        if s is not None:
            lines.append(f"会话 sid {s.sid} · boot {s.boot} · mode {s.mode} · "
                         f"请求 {s.mhz_req} mHz · ACK {s.mhz_ack} mHz · 方向 {s.direction} · "
                         f"frames {s.frames} · gaps {s.gaps} · dup {s.duplicates} · old {s.old}")
        lines.append(f"累计：frames {b.frames_total} · gaps {b.gaps_total} · dup {b.duplicates_total} · "
                     f"old {b.old_total} · bad_crc {sum(p.parser.bad_crc for p in self.engine.ports.values() if p.board_key == b.key)}")
        lines.append(f"温度查询错误：{b.temp_error or '—'}")
        if b.status:
            lines.append("STATUS: " + json_dumps_simple(b.status))
        lines.append("")
        lines.append("端口：")
        for pid, p in self.engine.ports.items():
            if p.board_key == b.key:
                lines.append(f"  {pid} · role {p.role} · {p.label} · tx {p.tx_frames} · rx {p.rx_frames} · "
                             f"crc {p.parser.bad_crc} · tx_bytes {p.tx_bytes} · rx_bytes {p.rx_bytes} · "
                             f"pending {(p.pending.req.tag if p.pending else '—')} · queue {len(p.queue)}")
        lines.append("")
        lines.append("本报告不含完整 UID、本地路径、密钥或实验数据。")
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
        self._log("INFO", "诊断", "已复制脱敏诊断文本（不含完整 UID / 本地路径 / 密钥）")

    # ------------------------------------------------------------------ firmware center view
    def _wiring_guidance(self, b):
        parts = []
        if b is None:
            parts.append("没有设备：可以查看和下载固件（浏览签名的版本目录、缓存包）。要安装，请用数据线连接目标板，先确认板号。")
            parts.append("板上亮灯但电脑未识别：检查供电、启动状态、数据线和系统驱动。充电线可能没有数据连接。")
            parts.append("仅有 CH340 或 COM、无有效回复：电脑识别到了串口，尚未确认读出板。请核对串口、应用是否启动及端口占用。")
        else:
            roles = set(b.ports.keys())
            info = b.info
            has_caps = False
            if roles == {1}:
                parts.append("只连接了 USB1：若该板已验证的更新口是 USB1，保持这根线即可，无需再插串口。"
                             "读取版本与查看目录不需要 START。")
            elif roles == {2}:
                parts.append("只连接了 USB2 串口：若该板已验证串口更新能力，可用当前数据线更新；"
                             "请关闭占用该串口的其他程序并保持供电。")
                parts.append("当前是 USB2 调试串口；若本板只支持 USB1 更新：请先结束采集并保存记录，"
                             "待软件显示“可以换线”后改接 USB1，再重新选板确认。已下载的包会保留。")
                parts.append("串口应用参数默认 115200/8N1，不代表 ROM 下载参数。")
            elif roles == {1, 2}:
                parts.append("同一板两口都在：已合并为一块设备。将只通过已核验的更新口操作，另一口暂时只读。保持现有线缆。")
            if b.conflict:
                parts.append("⚠ " + b.conflict + "：只读，不得写入或启动。")
            if info is not None and info.model == 1:
                parts.append("L1 / V1-mini：当前版本仅开放查看与下载。尚未验证板型身份、Bootloader 与断电恢复，真实写入关闭。")
                parts.append("USB1 是原生 USB，USB2 是 CH340X；USB2 的应用串口设置不代表 ROM 下载参数。")
            parts.append("接口角色由握手 INFO 的 role 决定，不能按 COM 号数量或名称推断。")
            if b.state in ("capturing", "waiting_first", "stopping", "stop_unconfirmed"):
                parts.append("当前正在采集或停止未确认：只有先停止并确认空闲，才可能进入需要换线的步骤。")
        parts.append("更新操作按钮只有在兼容性判定通过且用户主动确认后才可能出现；接入、重连与检查更新不会弹窗、不会抢焦点。")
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
            self.fw_device_label.setText("固件中心 · 未选择设备（仍可浏览、缓存签名版本）")
        else:
            self.fw_device_label.setText(
                f"固件中心 · {self.engine.board_display(b)}  ·  实读固件 {b.app_version or '未知'}  ·  "
                f"硬件修订 {b.hw_revision or '未知'}  ·  {b.rows}×{b.cols}")
        if not self.fw.source_url:
            status = "未配置更新源：没有正式发布源。仅按本次 INFO 显示当前固件，不推断推荐版。"
        elif ctx.get("checking"):
            status = "正在后台检查签名目录…（不阻塞采集与心跳）"
        elif ctx.get("error"):
            status = f"检查失败：{ctx.get('error')} · {ctx.get('error_detail', '')}（保留上次已验证目录）"
        elif cat is not None:
            status = (f"签名目录：source {cat.get('source_id')} · generation {cat.get('generation')} · "
                      f"到期 {cat.get('expires_utc')} · {'本地缓存（未联网）' if ctx.get('cached') else '刚检查'}"
                      + (" · 已过期" if ctx.get("expired") else ""))
        else:
            status = "有更新源但尚无已验证目录：等待检查；断网时不会发请求。"
        self.fw_status.setText(status)
        # The table is populated even without a connected device: browsing and
        # caching signed packages is allowed; installation stays disabled.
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
                    comp = "需连接目标板后判定"
                elif ch["compatible"]:
                    comp = "兼容" + ("（当前）" if t.get("version") == b.app_version else "")
                else:
                    comp = "不兼容：" + "；".join(ch["reasons"])
                self.fw_table.setItem(i, 2, QTableWidgetItem(comp))
                st = []
                dl = self.fw.download_state.get(str(t.get("version")), {})
                dstate = dl.get("state")
                if ch["revoked"]:
                    st.append("已撤回")
                if b is not None and t.get("version") == b.app_version:
                    st.append("当前")
                elif t.get("recommended"):
                    st.append("推荐版")
                if ch["may_write"]:
                    st.append("可模拟更新")
                elif ch["compatible"]:
                    st.append("仅下载")
                if dstate == "downloading":
                    st.append("下载中…")
                elif dl.get("ok"):
                    st.append("已缓存 · 已校验")
                elif dstate == "failed":
                    st.append("下载失败")
                self.fw_table.setItem(i, 3, QTableWidgetItem(" · ".join(st)))
                btn = QPushButton("已缓存 ✓" if dl.get("ok") else
                                  ("下载中…" if dstate == "downloading" else "下载并校验"))
                # Browse/cache works without a connected device; installation stays disabled.
                btn.setEnabled(bool(t.get("asset")) and not ch["revoked"]
                               and dstate != "downloading" and not dl.get("ok"))
                btn.clicked.connect(lambda checked=False, dd=dict(dev), tt=dict(t): self._fw_download(dd, tt))
                self.fw_table.setCellWidget(i, 4, btn)
        self.fw_notes.setHtml(self._wiring_guidance(b))

    # ------------------------------------------------------------------ playback / records
    def _open_record_dialog(self):
        p = QFileDialog.getExistingDirectory(self, "打开记录目录", str(Path.home()))
        if p:
            self._load_recording(p)

    def _load_recording(self, path):
        try:
            rec = recmod.Recording(path)
            if rec.schema != recmod.SCHEMA:
                self.rec_msg.setText("未知记录格式版本：只读提示，不自动升级。")
                self._log("WARN", "记录", "未知记录格式版本：" + str(rec.schema))
                return False
            if rec.n == 0 or rec.rows == 0:
                raise ValueError("记录为空或缺少矩阵信息")
        except Exception as exc:
            self.rec_msg.setText("无法打开记录：" + str(exc))
            self._log("ERROR", "记录", "无法打开记录：" + str(exc))
            return False
        self.demo = None
        self.recording = rec
        self.replay_t = 0.0
        self.replay_index = 0
        self.replay_playing = False
        self.rec_play_btn.setText("播放")
        self.rec_play_btn.setEnabled(rec.duration_s() > 0)
        self.rec_slider.setEnabled(True)
        self.rec_slider.blockSignals(True)
        self.rec_slider.setRange(0, max(1, int(rec.duration_s() * 1000)))
        self.rec_slider.setValue(0)
        self.rec_slider.blockSignals(False)
        self.rec_info.setText(
            f"{Path(rec.path).name} · {rec.rows}×{rec.cols} · {rec.n} 帧 · {rec.duration_s():.3f} s · "
            f"结束原因 {rec.manifest.get('end_reason') or '—'} · "
            f"录制时固件 v{(rec.manifest.get('board') or {}).get('app_version', '未知')} · "
            f"来源 {'模拟' if (rec.manifest.get('board') or {}).get('source') == 'sim' else '记录'}")
        if getattr(rec, "incomplete", False):
            self.rec_msg.setText("⚠ 该记录未正常收尾（status=recording）：可能只有可恢复前缀，读取时逐帧校验 CRC；"
                                 "播放/拖动时间轴按录制时间轴回放。")
        else:
            self.rec_msg.setText("已载入记录（离线）。播放/拖动时间轴可随机定位；温度随回放时间同步。")
        self._heat_key = None
        self._set_page(PAGE_HEAT)
        self._log("INFO", "记录", f"已打开记录 {rec.path}（{rec.n} 帧）")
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
        self.rec_play_btn.setText("暂停" if self.replay_playing else "播放")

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
            it = QListWidgetItem("（尚无记录；可在采集中点“记录”或从演示文件开始）")
            it.setFlags(it.flags() & ~Qt.ItemIsSelectable)
            self.rec_list.addItem(it)

    def _recent_record_activated(self, item):
        p = item.data(Qt.UserRole)
        if p:
            self._load_recording(p)

    def _export_guard(self):
        if self.recording is None:
            self.rec_msg.setText("请先打开一个记录，再导出。")
            return False
        return True

    def _export_point_dialog(self):
        if not self._export_guard():
            return
        r, c = self.heat.sel_r, self.heat.sel_c
        p, _ = QFileDialog.getSaveFileName(self, "导出选中点 CSV",
                                           str(Path.home() / f"point_R{r + 1}C{c + 1}.csv"), "CSV (*.csv)")
        if p:
            recmod.export_point_csv(self.recording, r, c, p)
            self.rec_msg.setText(f"已导出选中点 CSV：{p}")
            self.recording = recmod.Recording(self.recording.path)

    def _export_matrix_dialog(self):
        if not self._export_guard():
            return
        p, _ = QFileDialog.getSaveFileName(self, "导出当前帧矩阵 CSV",
                                           str(Path.home() / f"matrix_frame{self.replay_index}.csv"), "CSV (*.csv)")
        if p:
            recmod.export_matrix_csv(self.recording, self.replay_index, p)
            self.rec_msg.setText(f"已导出当前帧矩阵 CSV：{p}")
            self.recording = recmod.Recording(self.recording.path)

    def _export_temp_dialog(self):
        if not self._export_guard():
            return
        p, _ = QFileDialog.getSaveFileName(self, "导出温度事件 CSV",
                                           str(Path.home() / "temperatures.csv"), "CSV (*.csv)")
        if p:
            recmod.export_temp_csv(self.recording, p)
            self.rec_msg.setText(f"已导出温度 CSV：{p}")

    # ------------------------------------------------------------------ help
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
        self._help_entries = []
        for e in entries:
            fp = man / e.get("file", "")
            if not fp.exists():
                continue
            e = dict(e)
            e["_path"] = str(fp)
            self._help_entries.append(e)
        self.help_list.clear()
        for e in self._help_entries:
            it = QListWidgetItem(e.get("title", Path(e["file"]).stem))
            it.setData(Qt.UserRole, e["_path"])
            it.setToolTip(e.get("summary", ""))
            self.help_list.addItem(it)
        if self._help_entries and self.help_list.currentRow() < 0:
            self.help_list.setCurrentRow(0)

    def _help_selected(self, cur, prev=None):
        if cur is None:
            return
        p = Path(cur.data(Qt.UserRole))
        try:
            text = p.read_text(encoding="utf-8-sig")
        except Exception as exc:
            self.help_view.setPlainText("无法读取帮助：" + str(exc))
            return
        self.help_view.setMarkdown(text)
        self._help_current = p

    def _filter_help(self, text):
        t = text.strip().lower()
        for i in range(self.help_list.count()):
            it = self.help_list.item(i)
            hay = it.text().lower()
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
        self._log("INFO", "帮助", "F1：已打开当前页离线帮助")

    # ------------------------------------------------------------------ close
    def _open_current_fw_center(self):
        b = self._current_board()
        if b is not None:
            self._fw_for_board(b)

    def eventFilter(self, obj, ev):
        """Single click on the lower (version) line of a device row opens its firmware center."""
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
        """After valid INFO: if online is allowed and a source is configured, start one
        merged background catalog check.  Never blocks UI, never auto-starts downloads."""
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

    # ------------------------------------------------------------------ serial device dialog
    def _open_device_dialog(self):
        dlg = DeviceDialog(self)
        dlg.exec()
        if dlg.result() == QDialog.Accepted:
            dev = dlg.chosen()
            baud = int(dlg.baud.currentData() or 115200)
            if dev:
                ok, info = self.engine.connect_serial(dev, baud)
                if ok:
                    self._log("INFO", "串口", f"已打开用户选择的 {dev} @ {baud}，发送只读 GET_INFO")
                else:
                    self._log("ERROR", "串口", f"无法连接 {dev}: {info}")
            else:
                self._log("WARN", "串口", "未选择端口")
        dlg.deleteLater()


def json_dumps_simple(d):
    try:
        return json.dumps(d, ensure_ascii=False, default=str)
    except Exception:
        return str(d)


# ---------------------------------------------------------------------------
# Dialogs: theme picker (live preview), command palette, serial port chooser
# ---------------------------------------------------------------------------
class ThemePicker(QDialog):
    def __init__(self, win, current):
        super().__init__(win, Qt.Dialog | Qt.FramelessWindowHint)
        self.win = win
        self.current = current
        self.choice = None
        self.setWindowTitle("颜色主题")
        self.setModal(True)
        names = theme_names(win.themes)
        order = [k for k in ("system", "graphite", "paper", "lavender", "ocean",
                             "contrast", "contrast-light") if k in names]
        self.names = {k: names[k] for k in order}
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("选择颜色主题 · ↑ ↓ 实时预览，Enter 确定，Esc 取消")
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
        self.setWindowTitle("命令面板")
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("输入命令名称或关键字（视图、主题、设备、演示、帮助…）")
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
            cmds.append((f"视图 · {n}", lambda i=i: w._set_page(i)))
        cmds += [
            ("首选项 · 颜色主题  Ctrl+K Ctrl+T", w._open_theme_picker),
            ("视图 · 切换侧栏  Ctrl+B", w._toggle_side),
            ("视图 · 切换输出面板  Ctrl+J", w._toggle_log),
            ("视图 · 恢复默认布局", lambda: (setattr(w, "_side_override", None),
                                         setattr(w, "_log_override", None), w._arrange())),
            ("离线 · 离线体验（添加模拟设备）", w._experience_offline),
            ("模拟 · 添加 L1（仅 USB1）", lambda: w._add_sim_preset("l1_usb1")),
            ("模拟 · 添加 L1（仅 USB2）", lambda: w._add_sim_preset("l1_usb2")),
            ("模拟 · 添加 L1（双口）", lambda: w._add_sim_preset("l1_dual")),
            ("模拟 · 添加 L1 第二块 v1.3.0", lambda: w._add_sim_preset("l1_b")),
            ("模拟 · 添加 L1 旧固件（无版本/温度）", lambda: w._add_sim_preset("l1_old")),
            ("模拟 · 添加 SIM 2×3 双向", lambda: w._add_sim_preset("sim23")),
            ("模拟 · 添加 SIM 24×40 双向", lambda: w._add_sim_preset("sim24")),
            ("模拟 · 添加 SIM 32×32 交错", lambda: w._add_sim_preset("sim32")),
            ("模拟 · 添加 SIM 100×100", lambda: w._add_sim_preset("sim100")),
            ("演示 · V1 对话 12×12", lambda: w.open_demo_named("dialogue.bin")),
            ("演示 · 2×3 双向", lambda: w.open_demo_named("sim_2x3_both.bin")),
            ("演示 · 24×40 双向", lambda: w.open_demo_named("sim_24x40_both.bin")),
            ("连接设备 · 手动选择串口…", w._open_device_dialog),
            ("记录 · 打开记录目录…", w._open_record_dialog),
            ("固件 · 进入固件中心", lambda: w._set_page(PAGE_FW)),
            ("固件 · 保存并检查更新源", w._fw_save_and_check),
            ("固件 · 导入离线签名目录…", w._fw_import_catalog),
            ("诊断 · 读取当前板状态", w._request_status),
            ("诊断 · 重新读取 INFO", w._request_info),
            ("诊断 · 复制脱敏诊断信息", w._copy_diagnostics),
            ("帮助 · 打开当前页帮助  F1", w._context_help),
            ("帮助 · 搜索错误码", lambda: (w._set_page(PAGE_HELP), w.help_search.setText("错误"))),
            ("帮助 · 固件与更新", lambda: w.open_help_context(page=PAGE_FW)),
            ("帮助 · 温度与设备健康", lambda: w.open_help_context(page=PAGE_HEALTH)),
            ("帮助 · 压力标定", lambda: w.open_help_context(page=PAGE_CAL)),
            ("板卡 · 当前设备使用卡", lambda: w.open_help_context(device=w._current_board())),
        ]
        for b in list(w.engine.boards.values()):
            cmds.append((f"设备 · 选择 {w.engine.board_display(b)}", lambda k=b.key: w._select_board(k)))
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
    """Manual serial port picker.  Only the chosen port is opened."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.setWindowTitle("连接设备 · 选择串口")
        self.resize(560, 360)
        lay = QVBoxLayout(self)
        info = QLabel("只打开你在下面选中的端口；不会枚举探测所有 COM，不会改变 BOOT / NRST / RTS / DTR。\n"
                      "通用 CH340 串口首次使用需由用户确认。")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("波特率"))
        self.baud = QComboBox()
        for v in (115200, 230400, 460800, 921600):
            self.baud.addItem(str(v), v)
        row.addWidget(self.baud)
        row.addWidget(QLabel("或手动输入"))
        self.manual = QLineEdit()
        self.manual.setPlaceholderText("例如 COM7")
        row.addWidget(self.manual)
        b_refresh = QPushButton("刷新列表")
        b_refresh.clicked.connect(self.refresh)
        row.addWidget(b_refresh)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addStretch(1)
        b_cancel = QPushButton("取消")
        b_cancel.clicked.connect(self.reject)
        row2.addWidget(b_cancel)
        b_ok = QPushButton("连接所选串口")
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
            it = QListWidgetItem("没有发现串口。可能未接入或缺少 CH340X 驱动；"
                                 "无驱动时仍可使用离线体验与回放。")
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
