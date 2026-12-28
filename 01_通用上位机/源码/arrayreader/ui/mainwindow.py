"ZH: ArrayReader 主工作台窗口。\n\n所有板配置文件的一个通用窗口。  这里没有硬件写入：真实\n会话仅发送协议读取命令；从未提供固件安装\n对于没有经过验证的更新功能的主板。\n\nEN: ArrayReader main workbench window.\n\nOne generic window for all board profiles.  No hardware writes here: real\nsessions send protocol read commands only; firmware install is never offered\nfor a board without verified update capability."
from __future__ import annotations
from ..i18n import tr as _tr
from .. import i18n as _i18n

import hashlib
import html
import json
import math
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from PySide6.QtCore import (Qt, QTimer, QSettings, QPointF, QRectF, QSize, QUrl,
                            QStandardPaths, QEvent, QLocale)
from PySide6.QtGui import (QAction, QColor, QFont, QKeySequence, QShortcut, QPainter,
                           QPixmap, QImage, QGuiApplication, QDesktopServices, QIcon, QBrush)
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
from ..software_update import SoftwareUpdateService, download_verified_asset, _os_norm, _arch_norm, _range_tuple, _utc
from ..components import (ComponentManager, ComponentError, fetch_component_catalog, ComponentCatalogCache,
                          component_catalog_effective_items, package_matches_catalog_item, validate_component_archive_bytes,
                          component_catalog_item_state, _range_contains, catalog_digest, _geometry_pair,
                          firmware_version_bounds)
from .theme import (load_all as load_themes, theme_names, resolve, icon,
                    stylesheet as theme_qss)
from .widgets import HeatmapWidget, LinePlot
from ..version import APP_NAME, APP_VERSION, PROTOCOL_VERSION, ORGANIZATION
from ..brand_contract import BRAND_SYMBOL, wordmark_for_background
from .branding import BrandImageCache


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

PAGE_WELCOME, PAGE_HEAT, PAGE_TREND, PAGE_CAL, PAGE_REC, PAGE_HEALTH, PAGE_DIAG, PAGE_FW, PAGE_HELP, PAGE_EXTENSIONS = range(10)
PAGE_NAMES = [_tr("msg.79cc871ca992"), _tr("msg.bc43f84d3913"), _tr("msg.376df657e6c7"), _tr("msg.a2ae3ee8e5d2"), _tr("msg.9058a1c2c59e"), _tr("msg.28ff5ffe95bb"), _tr("msg.e0b478941707"), _tr("msg.77cbfc012be0"), _tr("msg.adf465ebf0e6"), _tr("ui.extensions.title")]
PAGE_TITLES = [_tr("msg.79cc871ca992"), _tr("msg.66606228cf51"), _tr("msg.d261a2c42b5c"), _tr("msg.992ad26bdbfa"), _tr("msg.014a69a35799"), _tr("msg.de62d2da5d06"),
               _tr("msg.e0b478941707"), _tr("msg.7cd8dfb23fa9"), _tr("msg.adf465ebf0e6"), _tr("ui.extensions.title")]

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
                 firmware_service: FirmwareService | None = None, language: str | None = None,
                 software_service: SoftwareUpdateService | None = None, components_manager: ComponentManager | None = None):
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
        self._cache_root = cache_root
        # ZH: 软件更新只读软件专用公钥资源；固件/组件继续使用各自的信任范围。
        # EN: Software updates read only the software-only public-key resource; firmware/components keep their own trust scopes.
        self.software = software_service or SoftwareUpdateService(self.settings, cache_root / "software_updates")
        self.components = components_manager or ComponentManager(cache_root / "components", trust=self.fw.trust)
        self._match_cache = {}
        self._locked_boards = {}
        self._ext_entries = []
        self._ext_catalog_items = []
        self._ext_catalog_doc = None
        self._ext_catalog_loading = False
        self._ext_catalog_error = ""
        self._ext_install_state = {}
        self._disc_sig = None
        self._software_auto_checked = False
        self._software_dialog = None
        self._software_chip_sig = None
        self._component_transfer = None
        self._ext_catalog_generation = 0
        self._ext_install_generation = 0
        self._ext_catalog_source_used = ""
        self._ext_source_committed = ""
        self._ext_catalog_request_source = ""
        self._ext_catalog_auto_sig = None
        self._ext_ui_sig = None
        self._component_state_sig = None
        self._ext_catalog_cache = ComponentCatalogCache(cache_root / "component_catalog", trust=self.components.trust)
        # ZH: 离线首启先从仍有效的磁盘目录缓存吸收撤回知识，确保未打开扩展页也不会遗漏。 EN: Absorb revocations from still-valid on-disk catalog caches at startup so offline use cannot miss them before opening Extensions.
        self._absorb_cached_catalog_revocations()
        self.engine.component_resolver = self._engine_component_decision
        self.engine.component_snapshot_provider = self._component_snapshot_for_board
        self.engine.component_display_provider = self._engine_component_display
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
        self._brand_cache = BrandImageCache()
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
        self._bind_page_title(PAGE_TITLES[self.page])
        QTimer.singleShot(0, self._software_auto_check)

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
            b.setIconSize(QSize(16, 16))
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

    def _welcome_mark_width(self) -> int:
        # ZH: 宽窗初始 120 逻辑像素，窄一些缩小到 100，再窄则隐藏，避免挤压标题。
        # EN: Wide window 120 logical px, medium shrink to 100, narrower hide to avoid crowding the title.
        w = int(self.width())
        if w >= 1080:
            return 120
        if w >= 760:
            return 100
        return 0

    def _refresh_brand_art(self) -> None:
        # ZH: 只在主题/DPR/尺寸变化时调用；不进入 33 ms refresh。缓存按 (资源,宽,高,主题,DPR)。
        # EN: Called only on theme/DPR/size change, never from the 33 ms refresh; cached by asset/size/theme/DPR.
        if not hasattr(self, "logo_btn") or not hasattr(self, "welcome_wordmark"):
            return
        cache = getattr(self, "_brand_cache", None)
        if cache is None:
            return
        try:
            dpr = float(self.devicePixelRatioF()) or 1.0
        except Exception:
            dpr = 1.0
        bg = str((getattr(self, "colors", None) or {}).get("bg", "#ffffff"))
        theme_key = str(getattr(self, "theme_id", "")) + "|" + bg
        try:
            sym = cache.pixmap(BRAND_SYMBOL, height=22, dpr=dpr, theme_key=theme_key)
            if sym is not None:
                self.logo_btn.setIcon(QIcon(sym))
                self.logo_btn.setIconSize(QSize(max(1, round(sym.width() / dpr)), max(1, round(sym.height() / dpr))))
                self.logo_btn.setProperty("brand_icon", "loaded")
            else:
                self.logo_btn.setIcon(QIcon())
                self.logo_btn.setProperty("brand_icon", "missing")
            width = self._welcome_mark_width()
            if width > 0:
                asset = wordmark_for_background(bg)
                pm = cache.pixmap(asset, width=width, dpr=dpr, theme_key=theme_key)
            else:
                asset = ""
                pm = None
            if pm is not None:
                self.welcome_wordmark.setPixmap(pm)
                self.welcome_wordmark.setFixedSize(QSize(max(1, round(pm.width() / dpr)), max(1, round(pm.height() / dpr))))
                self.welcome_wordmark.setProperty("brand_asset", asset)
                self.welcome_wordmark.setVisible(True)
            else:
                self.welcome_wordmark.clear()
                self.welcome_wordmark.setProperty("brand_asset", asset)
                self.welcome_wordmark.setVisible(False)
        except Exception:
            pass

    def _report_brand_failures(self) -> None:
        # ZH: 材质缺失/损坏只记一条日志并保留 ArrayReader 文字按钮与可用窗口。
        # EN: Missing/corrupt artwork logs once only; keep the ArrayReader text button and usable window.
        try:
            fails = list(getattr(getattr(self, "_brand_cache", None), "failures", []) or [])
            old = getattr(self, "_brand_failure_count", 0)
            if len(fails) > old:
                self._brand_failure_count = len(fails)
                self._log("WARN", _tr("ui.brand.category"), _tr("ui.brand.unavailable", _0=", ".join(fails)))
        except Exception:
            pass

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
        self.logo_btn.setObjectName("logoButton")
        self.logo_btn.setFlat(True)
        self.logo_btn.setToolTip(_tr("msg.7b4e49131017"))
        self.logo_btn.setAccessibleName(_tr("msg.7b4e49131017"))
        self.logo_btn.setProperty("brand_symbol", "top")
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
            b.setProperty("icon_name", ic)
            b.setIcon(icon(ic, self.colors.get("text", "#222222")))
            b.setIconSize(QSize(21, 21))
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.clicked.connect(lambda checked=False, page=i: self._set_page(page))
            rl.addWidget(b)
            self.rail_buttons.append(b)
        self.rail_extensions = QPushButton()
        self.rail_extensions.setObjectName("railButton")
        self.rail_extensions.setCheckable(True)
        self.rail_extensions.setFixedSize(44, 42)
        self.rail_extensions.setProperty("icon_name", "extensions")
        self.rail_extensions.setIcon(icon("extensions", self.colors.get("text", "#222222")))
        self.rail_extensions.setIconSize(QSize(21, 21))
        self.rail_extensions.setToolTip(_tr("ui.extensions.title"))
        self.rail_extensions.setAccessibleName(_tr("ui.extensions.title"))
        self.rail_extensions.clicked.connect(lambda checked=False: self._set_page(PAGE_EXTENSIONS))
        rl.addWidget(self.rail_extensions)
        rl.addStretch(1)
        self.rail_settings = QPushButton()
        self.rail_settings.setObjectName("railButton")
        self.rail_settings.setFixedSize(44, 42)
        self.rail_settings.setProperty("icon_name", "settings")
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
        self.ext_discovery = QPushButton("")
        self.ext_discovery.setObjectName("link")
        self.ext_discovery.clicked.connect(self._open_extensions_from_discovery)
        self.ext_discovery.setVisible(False)
        sl.addWidget(self.ext_discovery)
        self.ext_discovery_note = self._label("", "tiny")
        self.ext_discovery_note.setWordWrap(True)
        self.ext_discovery_note.setVisible(False)
        sl.addWidget(self.ext_discovery_note)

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
        self.sb_update = QPushButton("")
        self.sb_update.setFlat(True)
        self.sb_update.setObjectName("sb_update")
        self.sb_update.clicked.connect(self._open_software_updates)
        self.sb_update.setVisible(True)
        self.sb_update.setCursor(Qt.PointingHandCursor)
        sb.addWidget(self.sb_update)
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
        self.stack.addWidget(self._build_extensions_page())

    def _build_welcome(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(32, 22, 32, 22)
        lay.addStretch(1)
        self.welcome_header = QHBoxLayout()
        self.welcome_header.setSpacing(12)
        self.welcome_heading = QVBoxLayout()
        self.welcome_heading.setSpacing(2)
        self.welcome_title = self._label("ArrayReader", "heading")
        self.welcome_title.setStyleSheet("font-size:22pt;font-weight:600;background:transparent;")
        self.welcome_title.setWordWrap(False)
        self.welcome_heading.addWidget(self.welcome_title)
        self.welcome_subtitle = self._label(_tr("msg.785b9a42802c"), "small")
        self.welcome_heading.addWidget(self.welcome_subtitle)
        self.welcome_header.addLayout(self.welcome_heading, 1)
        self.welcome_wordmark = QLabel()
        self.welcome_wordmark.setObjectName("welcomeBrand")
        self.welcome_wordmark.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.welcome_wordmark.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.welcome_wordmark.setProperty("brandRole", "welcome")
        self.welcome_header.addWidget(self.welcome_wordmark, 0, Qt.AlignRight | Qt.AlignVCenter)
        lay.addLayout(self.welcome_header)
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
        self._refresh_brand_art()
        self._report_brand_failures()
        self._tree_sig = None
        self.update()

    def _open_theme_picker(self):
        old = self.theme_id
        dlg = ThemePicker(self, self.theme_id)
        dlg.exec()
        requested_updates = bool(getattr(dlg, "update_requested", False))
        if dlg.choice:
            self._apply_theme(dlg.choice)
        else:
            self._apply_theme(old, persist=False)
        dlg.deleteLater()
        if requested_updates:
            # ZH: 从设置/主题类对话框进入同一个软件更新流程；先关闭临时预览，不复制第二套对话框。
            # EN: Enter the same software-update flow from the settings/theme-style dialog after closing the temporary preview; never duplicate the dialog logic.
            self._open_software_updates()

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
        try:
            self._retranslate_extensions_static()
        except Exception:
            pass
        self.refresh()

    def _retranslate_extensions_static(self):
        # ZH: 扩展页的下拉/占位/表头不来自绑定构造器，语言切换时显式重设。 EN: Extensions page combo/placeholder/header text is not constructor-bound; reset it explicitly on language change.
        if not hasattr(self, "ext_filter"):
            return
        self.ext_search.setPlaceholderText(_tr("ui.extensions.search"))
        labels = [( _tr("ui.extensions.filter.all"), "all"), (_tr("ui.extensions.filter.installed"), "installed"),
                  (_tr("ui.extensions.filter.available"), "available"), (_tr("ui.extensions.filter.updatable"), "updatable"),
                  (_tr("ui.extensions.filter.compatible"), "compatible"), (_tr("ui.extensions.filter.incompatible"), "incompatible")]
        for i, (label, key) in enumerate(labels):
            if i < self.ext_filter.count():
                self.ext_filter.setItemText(i, label)
        self.ext_tree.setHeaderLabels([_tr("ui.extensions.col.extension"), _tr("ui.extensions.col.board"), _tr("ui.extensions.col.version")])
        self.ext_source_edit.setPlaceholderText(_tr("ui.update.source.placeholder"))
        self._update_ext_source_note()
        self.ext_allow_test.setText(_tr("ui.extensions.allow_test"))
        if hasattr(self, "ext_allow_network"):
            self.ext_allow_network.setText(_tr("ui.extensions.network_allow"))
        self.ext_check_btn.setText(_tr("ui.extensions.check_catalog"))
        self.ext_import_btn.setText(_tr("ui.extensions.import"))
        self.rail_extensions.setToolTip(_tr("ui.extensions.title"))
        self.rail_extensions.setAccessibleName(_tr("ui.extensions.title"))
        self._refresh_extensions(True, force=True)

    def _switch_language_dialog(self) -> None:
        """ZH: 设置对话框里的语言入口。 EN: Language entry in the settings dialog."""
        dlg = LanguageDialog(self)
        dlg.exec()
        dlg.deleteLater()

    def _open_palette(self):
        # ZH: 面板关闭后才执行所选项一次；Esc/取消/无匹配时 choice 为 None，不执行任何动作。
        # EN: Execute the chosen command exactly once after the panel closes; Esc/cancel/no match leaves choice None and does nothing.
        dlg = CommandPalette(self)
        choice = None
        try:
            dlg.exec()
            choice = dlg.choice if callable(dlg.choice) else None
        finally:
            dlg.deleteLater()
        if choice is not None:
            try:
                choice()
            except Exception as exc:
                self._log("ERROR", _tr("ui.palette.command_error"), "%s: %s" % (type(exc).__name__, exc))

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
        try:
            self._refresh_brand_art()
        except Exception:
            pass

    def showEvent(self, e):
        super().showEvent(e)
        try:
            self._refresh_brand_art()
            wh = self.windowHandle()
            if wh is not None and not getattr(self, "_brand_screen_hooked", False):
                wh.screenChanged.connect(lambda *_: self._refresh_brand_art())
                self._brand_screen_hooked = True
        except Exception:
            pass

    def event(self, e):
        res = super().event(e)
        if e.type() == QEvent.Type.DevicePixelRatioChange:
            try:
                self._refresh_brand_art()
            except Exception:
                pass
        return res

    def _set_page(self, i: int):
        # ZH: 页面号只接受整数（绝不把 clicked(bool) 当页码）；点击当前页也保持唯一选中态。
        # EN: Only an integer page index is accepted (never treated as clicked(bool)); clicking the current page keeps one unique highlight.
        if isinstance(i, bool) or not isinstance(i, int):
            return
        if not (0 <= i < self.stack.count()):
            return
        self.page = i
        self.stack.setCurrentIndex(i)
        self.page_title.setText(PAGE_TITLES[i])
        self._bind_page_title(PAGE_TITLES[i])
        for k, b in enumerate(self.rail_buttons):
            b.setChecked(k == i)
        if hasattr(self, "rail_extensions"):
            self.rail_extensions.setChecked(i == PAGE_EXTENSIONS)
        if i == PAGE_HELP:
            self._load_help_index()
        if i == PAGE_FW:
            self._force_fw_refresh = True
        if i == PAGE_REC:
            self._refresh_recent_records()
        if i == PAGE_EXTENSIONS:
            try:
                self._restore_component_catalog_from_cache()
                self._refresh_extensions(True)
            except Exception:
                pass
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
        # ZH: 只从内置清单解析，不再按目录遍历顺序覆盖；外部组件由 components 管理器统一解析。
        # EN: Resolve only from the built-in manifest, never by directory traversal order; external components go through the components manager.
        try:
            from ..builtin_catalog import load_builtin
            return load_builtin().board_profiles()
        except Exception:
            return {}

    def _device_dict(self, b: BoardRecord):
        info = b.info
        if info is None:
            return {}
        res = self._resolve_device(b) or {}
        board = res.get("board") or {}
        profile = res.get("profile") or {}
        schemes = list(board.get("schemes") or [])
        scheme = profile.get("scheme_id") if profile else (schemes[0] if len(schemes) == 1 else None)
        return {
            "model": b.model, "board_id": res.get("board_id") if res.get("ok") else None,
            "hw_revision": info.hw_revision, "rows": info.rows, "cols": info.cols,
            "map_id": info.map_id, "protocol_major": 1, "host_version": APP_VERSION,
            "boot": info.boot, "app_version": info.app_version,
            "version_state": info.version_state, "version_problem": info.version_problem,
            "conflict": b.conflict or "", "source": b.source, "update_ready": False,
            "update_channels": [], "calibration_schema": None,
            # ZH: 来自同一个已解析组件（外部启用验证通过优先，否则内置）；未匹配时只读。 EN: From the same resolved component (verified enabled external first, else built-in); unmatched is read-only.
            "processor": board.get("processor"), "scheme": scheme,
            "schemes": schemes, "directions": board.get("directions"),
            "bootloader_version": board.get("bootloader_version"),
            "layout_id": board.get("layout_id"),
            "component_source": res.get("source"), "component_version": res.get("version"),
            "component_id": res.get("component_id"), "component_status": board.get("status"),
            "read_only": not bool(res.get("ok")), "component_reason": res.get("reason") if not res.get("ok") else "",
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
        res = self._resolve_device(b)
        if not res or not res.get("ok"):
            self._log("WARN", _tr("ui.update.title"), _tr("ui.update.readonly", _0=self._component_reason_text(self._component_reason_code(res))))
            return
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
            res = self._resolve_device(b)
            if not res or not res.get("ok"):
                self._log("WARN", _tr("msg.9058a1c2c59e"), _tr("ui.update.readonly", _0=self._component_reason_text(self._component_reason_code(res))))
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
            self._sync_component_state()
            self._refresh_tree(boards)
            self._refresh_top(b)
            self._maybe_auto_fw_check()
            self._sync_component_locks()
            if self.page == PAGE_EXTENSIONS:
                # ZH: 扩展页可见时按真实锁/生命周期状态增量同步，不打断搜索、过滤、选中、滚动和焦点。 EN: While Extensions is visible, incrementally sync real lock/lifecycle state without disturbing search, filter, selection, scroll or focus.
                self._refresh_extensions()
            self._refresh_software_chip()
            self._refresh_discovery_link()
            self._maybe_auto_component_catalog()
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
    def _tree_info_child(self, parent, text):
        # ZH: 设备树纯信息子项不可选择并弱化显示；点击不会改变当前板卡，避免误导为操作入口。
        # EN: Pure-information device-tree children are unselectable and visually subdued; clicks never change the current board, so they are not mistaken for actions.
        it = QTreeWidgetItem([str(text)])
        it.setFlags(it.flags() & ~Qt.ItemIsSelectable)
        it.setData(0, Qt.UserRole, None)
        it.setToolTip(0, _tr("ui.tree.info_only"))
        try:
            it.setForeground(0, QBrush(QColor(self.colors.get("weak", "#888888"))))
        except Exception:
            pass
        parent.addChild(it)
        return it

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
                self._tree_info_child(it, f"{P.ROLE_NAMES.get(role, role)} · {p.label if p else '—'} · role {role}")
            if b.conflict:
                self._tree_info_child(it, "⚠ " + b.conflict)
            if b.readonly_reason:
                self._tree_info_child(it, _tr("msg.081853a4d8c8") + b.readonly_reason)
            if info is not None and info.bidir is not None:
                self._tree_info_child(it, _tr("msg.63607d53274d", _0=info.bidir.profile_id, _1=info.bidir.profile_rev))
            cs = self.engine.calibrations.get(b.key)
            if cs:
                self._tree_info_child(it, _tr("msg.318511b8b9d3", _0=cs.get('sensor_id'), _1=cs.get('version'), _2=cs.get('method', 'pchip'), _3=cs.get('direction', '')))
            else:
                self._tree_info_child(it, _tr("msg.cfdb59fe2544"))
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
        busy = b is not None and b.state in ("capturing", "waiting_first", "starting", "stopping", "stop_unconfirmed")
        replay = self.demo is not None or self.recording is not None
        board_ready = (b is not None and b.info is not None and bool(getattr(b, "controllable", False))
                       and not b.readonly_reason and not b.conflict)
        main_enabled = False
        if replay:
            if busy:
                # ZH: 回放期间的后台采集仍始终提供有目标的停止入口。 EN: A background capture during replay still always offers a target-labelled stop.
                self.main_btn.setText(_tr("msg.a6754bde283e") + short + _tr("msg.b81b85b75d1e"))
                self._set_object(self.main_btn, "danger")
                self._set_btn_icon(self.main_btn, "stop", True)
                main_enabled = True; mtip = _tr("msg.3d1d2d6aefc5")
            else:
                self.main_btn.setText(_tr("msg.05258cb0c6b4") + (_tr("msg.b7518ad52fb7") if self.demo is not None else _tr("msg.747545e4a7a0")))
                self._set_object(self.main_btn, "mainAction")
                self._set_btn_icon(self.main_btn, "play", True)
                mtip = _tr("ui.controls.start.disabled.replay")
        elif active:
            self.main_btn.setText(_tr("msg.a6754bde283e") + short)
            self._set_object(self.main_btn, "danger")
            self._set_btn_icon(self.main_btn, "stop", True)
            main_enabled = True; mtip = _tr("msg.3d1d2d6aefc5")
        elif b is not None and b.state in ("stopping", "stop_unconfirmed"):
            self.main_btn.setText(_tr("msg.09d830c13177") + short)
            self._set_object(self.main_btn, "danger")
            self._set_btn_icon(self.main_btn, "stop", True)
            main_enabled = True; mtip = _tr("msg.3d1d2d6aefc5")
        else:
            self.main_btn.setText(_tr("msg.d4b764ec9e33") + short if b is not None else _tr("msg.79cc871ca992"))
            self._set_object(self.main_btn, "mainAction")
            self._set_btn_icon(self.main_btn, "play", True)
            if b is None:
                mtip = _tr("ui.controls.start.disabled.no_board")
            elif b.info is None:
                mtip = _tr("ui.controls.start.disabled.await_info")
            elif not board_ready:
                why = b.readonly_reason or b.conflict or self._component_reason_text(self._component_reason_code(self._resolve_device(b)))
                mtip = _tr("ui.controls.start.disabled.readonly", _0=why)
            else:
                main_enabled = True; mtip = _tr("msg.3d1d2d6aefc5")
        self.main_btn.setEnabled(main_enabled)
        self.main_btn.setToolTip(mtip)
        self.main_btn.setAccessibleName(mtip or self.main_btn.text())
        rec_on = b is not None and b.recorder is not None
        self.record_btn.setText(_tr("msg.9aa72a2a599b") if rec_on else _tr("msg.9058a1c2c59e"))
        record_enabled = (not replay) and b is not None and (rec_on or (b.session is not None and b.session.active))
        self.record_btn.setEnabled(record_enabled)
        if replay:
            rtip = _tr("ui.controls.record.disabled.replay")
        elif b is None:
            rtip = _tr("ui.controls.record.disabled.no_board")
        elif not record_enabled:
            rtip = _tr("ui.controls.record.disabled.no_session")
        else:
            rtip = _tr("msg.02b32285aa34")
        self.record_btn.setToolTip(rtip)
        self.record_btn.setAccessibleName(rtip)
        # direction combo only editable for simulated bidirectional board | ZH: 方向组合仅可编辑模拟双向板
        bi = b.info.bidir is not None if b is not None and b.info is not None else False
        dir_enabled = (not replay) and (not busy) and bool(bi) and b is not None and b.source == "sim"
        self.dir_combo.setEnabled(dir_enabled)
        if dir_enabled:
            dtip = _tr("msg.c92dadaea3a4")
        elif replay:
            dtip = _tr("ui.controls.dir.disabled.replay")
        elif busy:
            dtip = _tr("ui.controls.dir.disabled.capturing")
        elif b is None:
            dtip = _tr("ui.controls.dir.disabled.no_board")
        elif b.info is None:
            dtip = _tr("ui.controls.dir.disabled.await_info")
        elif not bi:
            dtip = _tr("ui.controls.dir.disabled.unidirectional")
        else:
            dtip = _tr("ui.controls.dir.disabled.serial")
        self.dir_combo.setToolTip(dtip)
        self.dir_combo.setAccessibleName(dtip)
        settings_enabled = (not replay) and (not busy) and board_ready
        self.single_check.setEnabled(settings_enabled)
        self.mode_combo.setEnabled(settings_enabled)
        self.rate_combo.setEnabled(settings_enabled)
        if replay:
            stip = _tr("ui.controls.rate.disabled.replay")
        elif busy:
            stip = _tr("ui.controls.settings.disabled.capturing")
        elif b is None:
            stip = _tr("ui.controls.settings.disabled.no_board")
        elif b.info is None:
            stip = _tr("ui.controls.settings.disabled.await_info")
        elif not board_ready:
            why = b.readonly_reason or b.conflict or self._component_reason_text(self._component_reason_code(self._resolve_device(b)))
            stip = _tr("ui.controls.settings.disabled.readonly", _0=why)
        else:
            stip = ""
        self._refresh_mode_options(b)
        for w in (self.single_check, self.mode_combo, self.rate_combo):
            w.setToolTip(stip)
            w.setAccessibleName(stip or w.currentText() if hasattr(w, "currentText") else stip or w.text())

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
            # ZH: 纯说明子项不可选中，点击时吞掉按下事件以保持当前板卡选中行。 EN: Pure-info children are not selectable; swallow presses so the current board row keeps selection.
            if obj is self.tree.viewport() and ev.type() == QEvent.MouseButtonPress and ev.button() == Qt.LeftButton:
                pos = ev.position().toPoint() if hasattr(ev, "position") else ev.pos()
                item = self.tree.itemAt(pos)
                if (item is not None and item.parent() is not None and not (item.flags() & Qt.ItemIsSelectable)
                        and item.data(0, Qt.UserRole) is None):
                    return True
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

    # ------------------------------------------------------------------ components / software updates | ZH: ------------------------------------------------------------------ 组件与软件更新
    def _engine_component_decision(self, info, source):
        # ZH: 引擎只在既有内置规则未放行时调用；返回外部组件是否唯一验证通过。
        # EN: The engine calls this only when built-in rules did not accept the board; returns whether one external component verifies.
        return self.components.engine_controllable(info.model, getattr(info, "hw_revision", None), info, source)

    def _engine_component_display(self, b):
        # ZH: 按已验证外部组件显示板型、修订、短号和模拟标识；用户别名由 engine.board_display 更早返回并保留。
        # EN: Show verified external board type, revision, short id and simulated marker; user aliases are returned earlier by engine.board_display and preserved.
        if not getattr(b, "component_external", False) or getattr(b, "info", None) is None:
            return ""
        res = self._resolve_device(b) or {}
        if not res.get("ok") or res.get("source") != "external":
            return ""
        board = res.get("board") or {}
        bid = str(res.get("board_id") or board.get("board_id") or "?")
        rev = str(res.get("revision") or board.get("revision") or getattr(b.info, "hw_revision", "") or "?")
        short = str(getattr(b, "uid_hex", ""))[-4:] or "----"
        text = "%s %s #%s" % (bid, rev, short)
        support = str(res.get("support") or board.get("status") or "").lower()
        capabilities = board.get("capabilities") if isinstance(board.get("capabilities"), dict) else {}
        if getattr(b, "source", "") == "sim" or support == "simulation" or capabilities.get("sim_only"):
            text += " · " + _tr("msg.b63d8b5e42b9")
        return text

    def _bind_page_title(self, title):
        # ZH: 只更新页面标题的显式消息-ID 绑定；若页面标题已被调用方换成普通文本则绝不覆盖。
        # EN: Update only the explicit message-ID binding for the page title; a plain-text replacement made by a caller is never overwritten.
        recs = getattr(self, "_text_bindings", None)
        if not recs or not hasattr(self, "page_title"):
            return
        key = getattr(title, "msg_key", None)
        for rec in recs:
            if rec.get("obj") is self.page_title and rec.get("kind") == "text" and rec.get("index") is None:
                if self.page_title.text() != str(title):
                    return
                if key is not None:
                    rec["value"] = str(title)
                    rec["parts"] = [(key, dict(getattr(title, "msg_params", {}) or {}))]
                return

    def _resolve_device(self, b):
        info = b.info
        if info is None:
            return None
        serial = getattr(b, "info_serial", 0)
        try:
            comp_sig = self.components.active_signature()
        except Exception:
            comp_sig = ()
        key = (b.key, serial, info.hw_revision, info.rows, info.cols, info.map_id, b.source, comp_sig)
        cached = self._match_cache.get(key)
        if cached is not None:
            return cached
        try:
            res = self.components.resolve_board(info.model, info.hw_revision, source=b.source, map_id=info.map_id,
                                                 rows=info.rows, cols=info.cols, protocol_minor=info.minor,
                                                 app_version=info.app_version)
        except Exception as exc:
            res = {"ok": False, "read_only": True, "reason": "resolver_error", "detail": str(exc),
                   "board": None, "profile": None, "scheme": None, "source": None, "board_id": None,
                   "revision": info.hw_revision, "version": "", "package_id": "", "support": "unknown",
                   "component_id": None, "profile_id": None, "scheme_id": None, "component_version": ""}
        if len(self._match_cache) > 512:
            self._match_cache.clear()
        self._match_cache[key] = res
        return res

    def _component_reason_code(self, res):
        return (res or {}).get("reason") or "unknown_board"

    def _component_reason_text(self, code):
        known_update = ("unknown_board", "ambiguous_identity", "map_mismatch", "geometry_mismatch",
                        "protocol_incompatible", "firmware_incompatible", "simulation_only",
                        "scheme_unavailable", "hardware_writes_forbidden", "no_network")
        if code in known_update:
            return _tr("ui.update.reason." + code)
        known_ext = ("host_incompatible", "map_mismatch", "scheme_mismatch", "board_mismatch", "revision_mismatch",
                     "channel_not_allowed", "test_channel", "revoked", "catalog_expired", "metadata_missing",
                     "no_platform_asset", "asset_revoked", "bad_channel", "catalog_mismatch", "package_id", "version",
                     "model", "board_id", "scheme", "firmware_range", "host_min", "host_max", "protocol_range",
                     "bad_input", "incompatible", "installed_current", "installed_newer", "no_board_info", "no_device_info",
                     "revision", "map_ids", "bad_channel", "protocol_range", "capability_incompatible")
        if code in known_ext:
            return _tr("ui.extensions.reason." + code)
        return str(code or "")

    def _component_snapshot_for_board(self, b):
        res = self._resolve_device(b)
        info = b.info
        if not res or not res.get("ok"):
            return {"available": False, "reason": self._component_reason_code(res),
                    "board_id": (res or {}).get("board_id"), "revision": info.hw_revision if info else None}
        board = res.get("board") or {}
        profile = res.get("profile") or {}
        scheme = res.get("scheme") or {}

        def digest(obj):
            return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()[:16] if obj else None
        return {"available": True, "source": res.get("source"), "board_id": res.get("board_id"),
                "revision": res.get("revision"), "identity": res.get("identity") or res.get("component_id"),
                "package_id": res.get("package_id") or None,
                "component_version": res.get("version") or None, "component_id": res.get("component_id"),
                "status": board.get("status"), "support": res.get("support"),
                "scheme_id": profile.get("scheme_id"), "scheme_version": profile.get("scheme_version"),
                "scheme_label": scheme.get("label"), "profile_id": profile.get("id"),
                "profile_rev": profile.get("profile_rev"), "map_id": profile.get("map_id"),
                "wiring": profile.get("wiring"), "board_digest": digest(board),
                "scheme_digest": digest(scheme), "profile_digest": digest(profile),
                "host_app_version": APP_VERSION}

    def _sync_component_locks(self):
        # ZH: 采集中/录盘/回放时锁定对应组件身份；会话结束后释放，暂存版本等待用户确认。
        # EN: Lock the component identity during capture/recording/replay; release after the session, leaving staged versions awaiting user confirmation.
        wanted = {}
        try:
            with self.engine.lock:
                boards = list(self.engine.boards.values())
            for b in boards:
                if (b.session is not None and b.session.active) or b.recorder is not None:
                    res = self._resolve_device(b)
                    if res and res.get("ok") and res.get("component_id"):
                        wanted[b.key] = res["component_id"]
            if self.recording is not None:
                comp = ((self.recording.manifest or {}).get("components") or {})
                if comp.get("available") and comp.get("board_id"):
                    ident = comp.get("identity") or ("%s@%s" % (comp.get("board_id"), comp.get("revision") or ""))
                    wanted["replay"] = ident
            released = False
            for key, cid in list(self._locked_boards.items()):
                if key not in wanted:
                    self.components.release_lock(cid, key)
                    del self._locked_boards[key]
                    released = True
            for key, cid in wanted.items():
                if key not in self._locked_boards:
                    self.components.acquire_lock(cid, key)
                    self._locked_boards[key] = cid
            if released:
                # ZH: 会话/回放结束后按最新组件状态重算空闲板权限，不自动重启采集或改映射。
                # EN: After a session/replay ends, recompute idle-board permissions from the latest components without auto-restarting capture or changing mapping.
                try:
                    self.engine.recheck_component_permissions()
                except Exception:
                    pass
                self._tree_sig = None
        except Exception:
            pass

    @staticmethod
    def _software_network_cache_blocked(dec):
        "ZH: 远程源有已验证缓存但未授权联网时，缓存可查看但必须提示未联网并禁用下载。\n\nEN: A verified cache from a remote source stays viewable without consent, but network-off is shown and download stays disabled."
        return bool(str(dec.get("source") or "").lower().startswith("https://") and not dec.get("allow_network", False)
                    and dec.get("state") in ("update_available", "up_to_date", "skipped", "waiting_for_stable", "expired_catalog", "invalid_catalog"))

    def _software_chip_text(self, dec):
        "ZH: 把真实服务状态压缩为底栏短文案；无源、未授权、未检查、最新、新版、失败和信任问题互不混淆。\n\nEN: Compress the real service state into a compact bottom-bar label; no-source, no-consent, not-checked, latest, update, failure and trust problems stay distinct."
        state = dec.get("state")
        target = dec.get("target") or {}
        if self._software_network_cache_blocked(dec):
            return _tr("ui.update.chip.network_disabled")
        if state == "update_available" and target.get("version"):
            return _tr("ui.update.chip", _0=target.get("version"))
        if state == "network_disabled":
            return _tr("ui.update.chip.network_disabled")
        if state == "no_source":
            return _tr("ui.update.chip.no_source")
        if state == "error":
            reason = dec.get("reason") or ""
            if reason == "no_trust":
                return _tr("ui.update.chip.no_trust")
            if reason == "no_network":
                return _tr("ui.update.chip.network_disabled")
            return _tr("ui.update.chip.error")
        if state == "not_checked":
            return _tr("ui.update.chip.not_checked")
        if state == "checking":
            return _tr("ui.update.chip.checking")
        if state == "up_to_date":
            if dec.get("asset_state") == "no_platform_asset" or dec.get("reason") == "no_platform_asset":
                return _tr("ui.update.chip.no_platform_asset")
            return _tr("ui.update.chip.up_to_date")
        if state == "skipped":
            return _tr("ui.update.chip.skipped", _0=str(dec.get("reason") or ""))
        if state == "waiting_for_stable":
            return _tr("ui.update.chip.waiting_for_stable")
        if state == "expired_catalog":
            return _tr("ui.update.chip.expired_catalog")
        if state == "invalid_catalog":
            return _tr("ui.update.chip.invalid_catalog")
        if state == "invalid_current_version":
            return _tr("ui.update.chip.invalid_current_version")
        if state == "no_catalog":
            return _tr("ui.update.chip.no_catalog")
        return str(state or _tr("ui.update.chip.no_catalog"))

    def _refresh_software_chip(self):
        if not hasattr(self, "sb_update"):
            return
        try:
            dec = self.software.decision(self.components.installed_versions())
            text = self._software_chip_text(dec)
            detail = SoftwareUpdatesDialog._state_text(None, dec)
            if self._software_network_cache_blocked(dec):
                detail = _tr("ui.update.state.no_network") + "\n" + _tr("ui.update.cached") + " · " + detail
            tip = detail + "\n" + _tr("ui.update.chip.tip")
        except Exception:
            dec = {"state": "error", "reason": "decision_error"}
            text = _tr("ui.update.chip.error")
            tip = text + "\n" + _tr("ui.update.chip.tip")
        sig = (text, tip)
        if sig != self._software_chip_sig:
            self._software_chip_sig = sig
            self.sb_update.setText(text)
            self.sb_update.setToolTip(tip)
            self.sb_update.setAccessibleName(text)
            self.sb_update.setAccessibleDescription(tip)
        if self.sb_update.isHidden():
            self.sb_update.setVisible(True)

    def _software_auto_check(self):
        if self._closed or self._software_auto_checked:
            return
        self._software_auto_checked = True
        try:
            self.software.check_async(manual=False)
        except Exception:
            pass

    def _open_software_updates(self):
        "ZH: 唯一的软件更新入口流程；对话已打开时复用并激活，不创建第二个窗口。\n\nEN: The single software-update entry flow; reuse and raise the open dialog instead of creating a second window."
        current = getattr(self, "_software_dialog", None)
        if current is not None:
            try:
                if current.isVisible():
                    current.raise_()
                    current.activateWindow()
                    return current
            except RuntimeError:
                self._software_dialog = None
        dlg = SoftwareUpdatesDialog(self)
        self._software_dialog = dlg
        try:
            dlg.exec()
        finally:
            self._software_dialog = None
            dlg.deleteLater()
        self._refresh_software_chip()
        self._disc_sig = None
        try:
            self._refresh_extensions()
        except Exception:
            pass
        self.refresh()
        return dlg

    def _absorb_cached_catalog_revocations(self):
        # ZH: 只从当前管理器中仍能验签/校验/未过期的目录缓存吸收撤回，不把损坏缓存当可信信息。
        # EN: Absorb revocations only from catalog caches that still verify/validate/unexpired under the current trust; corrupt caches are never trusted.
        try:
            for rec in self._ext_catalog_cache.valid_entries():
                self.components.absorb_component_catalog(rec["source"], rec["envelope"])
        except Exception:
            pass

    def _catalog_source(self):
        if str(self.settings.value("extensions/catalog_source_cleared", "0")).lower() in ("1", "true", "yes"):
            # ZH: 用户已明确确认清空时不再从软件源推导旧/默认目录地址。 EN: After an explicit clear, never derive a default catalog address from the software source.
            return ""
        explicit = str(self.settings.value("extensions/catalog_source", "") or "")
        if explicit.strip():
            return explicit.strip()
        # ZH: 只从用户自定义的软件源兼容推导旧组件目录；内置官方软件源绝不自动变成组件源。
        # EN: Only a user-configured custom software source may derive a legacy component catalog; the built-in official software source never becomes a component source.
        src = str(getattr(self.software, "custom_source", "") or "") if getattr(self.software, "source_mode", "custom") == "custom" else ""
        low = src.replace("\\", "/")
        if low.endswith("/software/stable.json"):
            return src[:len(src) - len("/software/stable.json")] + "/boards/catalog.json"
        if low.endswith("/software/beta.json"):
            return src[:len(src) - len("/software/beta.json")] + "/boards/catalog.json"
        return ""

    def _ext_allow_test(self):
        return str(self.settings.value("extensions/allow_test", "0")).lower() in ("1", "true", "yes")

    def _select_catalog_asset(self, item):
        # ZH: 只选择未撤回且与当前 OS/架构/安装形态/最小系统匹配的 .arboard 资产；缺少平台字段视为通用资产。
        # EN: Pick only a non-revoked .arboard asset matching current OS/arch/install form/min OS; missing platform fields mean a platform-neutral asset.
        pinfo = self.software.platform_info
        for a in item.get("assets", []) or []:
            if not isinstance(a, dict) or a.get("revoked") is True:
                continue
            if a.get("format") not in (None, "arboard"):
                continue
            if a.get("os") and _os_norm(a.get("os")) != _os_norm(pinfo.get("os")):
                continue
            if a.get("arch") and _arch_norm(a.get("arch")) != _arch_norm(pinfo.get("arch")):
                continue
            if a.get("install_form") and str(a.get("install_form")).casefold() != str(pinfo.get("install_form", "")).casefold():
                continue
            if a.get("min_os") and pinfo.get("os_version") and _range_tuple(pinfo.get("os_version")) < _range_tuple(a.get("min_os")):
                continue
            return a
        return None

    def _component_compatible_with_host(self, item, device=None):
        # ZH: 目录项统一兼容规则（列表/发现/安装选择共用）；检查通道、撤回/过期、平台资产、主机/协议/固件范围、板卡/修订/映射/方案元数据，并可对具体设备核对 INFO。
        # EN: Single compatibility rule for catalog rows/discovery/install selection: channel, revocation/expiry, platform asset, host/protocol/firmware ranges, board/revision/map/scheme metadata and optional device INFO.
        try:
            channel = item.get("channel")
            if channel not in ("stable", "beta", "test"):
                return False, "bad_channel"
            if channel in ("beta", "test") and not self._ext_allow_test():
                return False, "channel_not_allowed"
            doc = self._ext_catalog_doc
            if isinstance(doc, dict) and doc.get("expires_at"):
                try:
                    if _utc(doc.get("expires_at")) <= datetime.now(timezone.utc):
                        return False, "catalog_expired"
                except Exception:
                    return False, "catalog_expired"
                state = component_catalog_item_state(doc, item)
                if state != "published":
                    return False, state or "revoked"
            if item.get("status") not in (None, "published"):
                return False, str(item.get("status") or "revoked")
            host_min, host_max = item.get("host_min"), item.get("host_max")
            if not isinstance(host_min, str) or parse_semver(host_min) is None:
                return False, "metadata_missing"
            if host_max is not None and (not isinstance(host_max, str) or parse_semver(host_max) is None):
                return False, "metadata_missing"
            if host_max is not None and parse_semver(host_min) > parse_semver(host_max):
                return False, "metadata_missing"
            hv = parse_semver(self.software.host_version)
            if hv is None or hv < parse_semver(host_min) or (host_max is not None and hv > parse_semver(host_max)):
                return False, "host_incompatible"
            if item.get("protocol_range") is None:
                return False, "metadata_missing"
            if not _range_contains(item.get("protocol_range"), self.software.protocol):
                return False, "protocol_incompatible"
            # ZH: 目录条目的固件下限必填，上限缺省或 null 表示无上限；共用闭区间解析拒绝非法值与倒置顺序。
            # EN: Catalog items require a firmware lower bound while an absent/null upper bound means no limit; the shared inclusive parser rejects invalid values and reversed order.
            fmin, fmax, fw_ok = firmware_version_bounds(item)
            if not fw_ok or fmin is None:
                return False, "metadata_missing"
            maps = item.get("map_ids")
            if not isinstance(maps, list) or not maps or any(type(m) is not int for m in maps):
                return False, "metadata_missing"
            if not isinstance(item.get("scheme_id"), str) or not item.get("scheme_id") or type(item.get("scheme_version")) is not int:
                return False, "metadata_missing"
            if not isinstance(item.get("board_id"), str) or not item.get("board_id") or not isinstance(item.get("board_revision"), str) or not item.get("board_revision"):
                return False, "metadata_missing"
            if type(item.get("board_model")) is not int:
                return False, "metadata_missing"
            if self._select_catalog_asset(item) is None:
                return False, "no_platform_asset"
            if device is not None:
                level, why = self._catalog_device_fit(item, device)
                return level != "incompatible", why
            return True, ""
        except Exception:
            return False, "incompatible"

    def _catalog_device_fit(self, item, device, res=None):
        # ZH: 对具体连接板给出 confirmed/candidate/incompatible：已知不兼容给具体原因；仅有目录而缺几何/仿真证据时只标候选；不把其他板的包判成当前板不兼容。
        # EN: Classify an item for a connected device as confirmed/candidate/incompatible: known mismatches get a concrete reason; catalog-only items lacking geometry/simulation evidence stay candidates; packages for other boards are not marked incompatible with the current board.
        try:
            ok, why = self._component_compatible_with_host(item)
            if not ok:
                return "incompatible", why
            info = getattr(device, "info", None)
            if info is None:
                return "incompatible", "no_board_info"
            if int(item.get("board_model", -1)) != int(getattr(device, "model", -1)):
                return "incompatible", "board_mismatch"
            if not getattr(info, "hw_revision", None) or item.get("board_revision") != info.hw_revision:
                return "incompatible", "revision_mismatch"
            maps = item.get("map_ids") or []
            if getattr(info, "map_id", None) is not None and info.map_id not in maps:
                return "incompatible", "map_mismatch"
            # ZH: 设备固件已知时按闭区间核对；上限缺省/null 只查下限，未知设备固件版本仍拒绝。
            # EN: With known device firmware, check inclusive bounds; an absent/null upper bound checks only the lower bound, and unknown device firmware is still rejected.
            fmin, fmax, fw_ok = firmware_version_bounds(item)
            fv = parse_semver(getattr(info, "app_version", None)) if getattr(info, "app_version", None) else None
            if (fv is None or not fw_ok or fmin is None or fv < parse_semver(fmin)
                    or (fmax is not None and fv > parse_semver(fmax))):
                return "incompatible", "firmware_incompatible"
            req_caps = item.get("capabilities_required")
            if type(req_caps) is int and (int(getattr(info, "caps", 0)) & req_caps) != req_caps:
                return "incompatible", "capability_incompatible"
            ctx = self.components.installed_context_for_item(item)
            if ctx is not None:
                board = ctx.get("board") or {}
                caps = board.get("capabilities") if isinstance(board.get("capabilities"), dict) else {}
                status = str(board.get("status") or "").lower()
                sim_only = status == "simulation" or bool(caps.get("sim_only")) or str(ctx.get("support") or "").lower() == "simulation"
                if sim_only and getattr(device, "source", "") != "sim":
                    return "incompatible", "simulation_only"
                geom = _geometry_pair(board.get("geometry"))
                if geom is None:
                    geoms = {(p.get("rows"), p.get("cols")) for p in ctx.get("profiles") or [] if p.get("rows") and p.get("cols")}
                    if geoms and (getattr(info, "rows", None), getattr(info, "cols", None)) not in geoms:
                        return "incompatible", "geometry_mismatch"
                elif (getattr(info, "rows", None), getattr(info, "cols", None)) != geom:
                    return "incompatible", "geometry_mismatch"
                if item.get("scheme_id") not in (board.get("schemes") or []):
                    return "incompatible", "scheme_mismatch"
                if not any(p.get("scheme_id") == item.get("scheme_id") and p.get("scheme_version") == item.get("scheme_version")
                           and p.get("map_id") in maps for p in ctx.get("profiles") or []):
                    return "incompatible", "scheme_mismatch"
                return "confirmed", ""
            geom = None
            if item.get("board_rows") is not None and item.get("board_cols") is not None:
                geom = (int(item["board_rows"]), int(item["board_cols"]))
            elif item.get("geometry") is not None:
                geom = _geometry_pair(item.get("geometry"))
            if geom is not None and (getattr(info, "rows", None), getattr(info, "cols", None)) != geom:
                return "incompatible", "geometry_mismatch"
            sim_known = None
            if type(item.get("simulation_only")) is bool:
                sim_known = bool(item["simulation_only"])
            elif str(item.get("board_status") or "").lower() == "simulation" or str(item.get("support") or "").lower() == "simulation":
                sim_known = True
            elif item.get("board_status") or item.get("support"):
                sim_known = False
            if sim_known is True and getattr(device, "source", "") != "sim":
                return "incompatible", "simulation_only"
            if geom is not None and sim_known is not None:
                return "confirmed", ""
            return "candidate", ""
        except Exception:
            return "incompatible", "incompatible"

    def _device_catalog_status(self):
        # ZH: 逐个有效 INFO 设备区分 confirmed（discovered）、证据不足的 candidate、已知不兼容和未识别；设备发现只针对当前连接板。
        # EN: Per valid-INFO device distinguish confirmed discovered matches, evidence-limited candidates, known incompatibilities and unknown boards; discovery concerns only currently connected boards.
        out = []
        try:
            items = list(self._ext_catalog_items or [])
        except Exception:
            items = []

        def _sv(it):
            try:
                return parse_semver(it.get("version", ""))
            except Exception:
                return None
        items = [it for it in items if _sv(it) is not None]
        items.sort(key=lambda it: _sv(it), reverse=True)
        allow_test = self._ext_allow_test()
        with self.engine.lock:
            boards = list(self.engine.boards.values())
        for b in boards:
            info = b.info
            if info is None:
                continue
            res = self._resolve_device(b) or {}
            confirmed, candidates, reasons = [], [], []
            identity_candidates = False
            for item in items:
                if int(item.get("board_model", -1)) != int(b.model):
                    continue
                if getattr(info, "hw_revision", None) and item.get("board_revision") == info.hw_revision:
                    identity_candidates = True
                if item.get("channel") in ("beta", "test") and not allow_test:
                    continue
                level, why = self._catalog_device_fit(item, b, res)
                if level == "incompatible":
                    if (identity_candidates and why and why not in reasons
                            and item.get("board_revision") == getattr(info, "hw_revision", None)):
                        reasons.append(why)
                    continue
                better = True
                if res.get("ok") and res.get("source") == "external":
                    current = res.get("version") or ""
                    try:
                        cv = parse_semver(current)
                        iv = parse_semver(item.get("version", ""))
                        if cv is None or iv is None:
                            better = False
                        elif item.get("id") == res.get("package_id"):
                            better = iv > cv
                        else:
                            better = iv >= cv
                    except Exception:
                        better = False
                if not better:
                    continue
                if level == "confirmed":
                    confirmed.append(item)
                else:
                    candidates.append(item)
            if confirmed:
                out.append({"board": b, "state": "discovered", "matches": confirmed, "candidates": candidates,
                            "reasons": reasons, "resolution": res})
            elif candidates:
                out.append({"board": b, "state": "candidate", "matches": [], "candidates": candidates,
                            "reasons": reasons, "resolution": res})
            elif res.get("ok"):
                out.append({"board": b, "state": "resolved", "matches": [], "candidates": [],
                            "reasons": reasons, "resolution": res})
            elif identity_candidates and items:
                out.append({"board": b, "state": "incompatible", "matches": [], "candidates": [],
                            "reasons": reasons or ["incompatible"], "resolution": res})
            else:
                out.append({"board": b, "state": "unknown", "matches": [], "candidates": [],
                            "reasons": reasons, "resolution": res})
        return out

    def _device_catalog_offers(self):
        # ZH: 返回全部确认/候选目录建议（含类别）；只有确认项计入严格的匹配，候选需安装后核对。
        # EN: Return every confirmed/candidate catalog offer with its class; only confirmed entries count as strict matches and candidates require package verification after install.
        out = []
        for st in self._device_catalog_status():
            for item in st.get("matches") or []:
                out.append((st["board"], item, "confirmed"))
            for item in st.get("candidates") or []:
                out.append((st["board"], item, "candidate"))
        return out

    def _device_catalog_match(self):
        # ZH: 仅返回已确认且兼容的（设备, 目录项）对；候选或已知不兼容项不得冒充匹配。
        # EN: Return only confirmed compatible (device, item) pairs; candidates or known-incompatible entries are never presented as matches.
        out = []
        for st in self._device_catalog_status():
            if st.get("state") == "discovered" and st.get("matches"):
                out.append((st["board"], st["matches"][0]))
        return out

    def _refresh_discovery_link(self):
        if not hasattr(self, "ext_discovery"):
            return
        try:
            states = self._device_catalog_status()
            offers = self._device_catalog_offers()
            sig = tuple((s["board"].key, s.get("state"),
                         tuple((it.get("id"), it.get("version")) for it in s.get("matches") or []),
                         tuple((it.get("id"), it.get("version")) for it in s.get("candidates") or []),
                         tuple(s.get("reasons") or [])) for s in states)
            if sig == self._disc_sig:
                return
            self._disc_sig = sig
            self.ext_discovery.setVisible(bool(offers))
            has_confirmed = any(kind == "confirmed" for _b, _it, kind in offers)
            if offers:
                self.ext_discovery.setText(_tr("ui.extensions.discovery") if has_confirmed else _tr("ui.extensions.discovery.candidate"))
            notes = []
            for st in states:
                try:
                    label = self.engine.board_display(st["board"])
                except Exception:
                    label = _tr("msg.edb69df0dd88", _0=getattr(st["board"], "model", "?"),
                                _1=str(getattr(st["board"], "uid_hex", ""))[-4:] or "----")
                if st.get("state") == "incompatible":
                    detail = "; ".join(dict.fromkeys(self._component_reason_text(x) for x in st.get("reasons") or [] if x))
                    if not detail:
                        detail = _tr("ui.extensions.tip.incompatible")
                    notes.append(_tr("ui.extensions.discovery.incompatible_reason", _0=label, _1=detail))
                elif st.get("state") == "unknown":
                    notes.append(_tr("ui.extensions.discovery.no_compatible") if self._ext_catalog_items else _tr("ui.extensions.discovery.unknown"))
                if st.get("candidates"):
                    notes.append(_tr("ui.extensions.discovery.candidate_note", _0=label))
            note = "\n".join(dict.fromkeys(notes))
            if hasattr(self, "ext_discovery_note"):
                self.ext_discovery_note.setText(note)
                self.ext_discovery_note.setVisible(bool(note))
        except Exception:
            pass

    def _open_extensions_from_discovery(self):
        self._set_page(PAGE_EXTENSIONS)
        offers = self._device_catalog_offers()
        pick = next((item for _b, item, kind in offers if kind == "confirmed"), None)
        if pick is None and offers:
            pick = offers[0][1]
        if pick is not None:
            self._ext_select_catalog_item(pick)

    def _ext_set_status(self, text, preserve_staged=False):
        if hasattr(self, "ext_status_label"):
            self.ext_status_label.setText(str(text))
        # ZH: 普通状态替换暂存提示时清除跟踪；只有暂存状态自身的刷新可保留归属。 EN: A regular status clears staged-notice ownership; only the staged status's own refresh may preserve it.
        if not preserve_staged:
            self._ext_staged_status = None

    def _ext_staged_phase(self, entry):
        """ZH: 暂存提示统一判定：撤回优先，其次锁定等待，最后才是可确认启用。 EN: Single staged-notice decision: revoked first, then locked waiting, otherwise ready to enable."""
        if not isinstance(entry, dict) or not entry.get("pending_version"):
            return ""
        if entry.get("pending_revoked"):
            return "revoked"
        if entry.get("locked"):
            return "locked"
        return "ready"

    def _ext_staged_row_text(self, entry):
        """ZH: 列表/详情共用的暂存状态文案，暂存版本撤回时明确指向暂存版本。 EN: Staged row/detail wording shared by list and detail, naming the staged version when it was revoked."""
        phase = self._ext_staged_phase(entry)
        if phase == "revoked":
            return _tr("ui.extensions.status.pending_revoked")
        if phase == "locked":
            return _tr("ui.extensions.status.staged")
        if phase == "ready":
            return _tr("ui.extensions.status.staged_ready")
        return ""

    def _ext_staged_status_text(self, phase, version):
        """ZH: 状态栏暂存文案与同一 phase 判定保持同步，撤回/等待/可确认互斥。 EN: Status-bar staged wording follows the same phase decision; revoked, waiting and ready are mutually exclusive."""
        if phase == "revoked":
            return _tr("ui.extensions.status.pending_revoked")
        if phase == "locked":
            return _tr("ui.extensions.staged_result", _0=version)
        return _tr("ui.extensions.status.staged_ready")

    def _ext_set_staged_status(self, res):
        """ZH: 显示暂存进度并记录身份/版本归属；后续由同一判定随撤回、锁定或解锁更新。 EN: Show staging progress with identity/version ownership; later refreshes update it from the same phase decision for revocation, lock or unlock."""
        version = res.get("pending_version") or res.get("version") or ""
        phase = "locked" if bool(res.get("locked", res.get("staged", False))) else "ready"
        self._ext_set_status(self._ext_staged_status_text(phase, version), preserve_staged=True)
        self._ext_staged_status = {"identity": res.get("identity") or "", "version": version, "phase": phase}

    def _import_component_dialog(self):
        path, _flt = QFileDialog.getOpenFileName(self, _tr("ui.extensions.import"), "", "ArrayReader board (*.arboard);;*")
        if path:
            self._import_component_path(path)
        return path

    def _import_component_path(self, path):
        ok = False
        try:
            res = self.components.install_archive(path, allow_beta=self._ext_allow_test(),
                                                  allow_test=self._ext_allow_test(), source="offline")
            ok = True
            self._refresh_component_permissions()
            if res.get("staged"):
                self._ext_set_staged_status(res)
            else:
                self._ext_set_status(_tr("ui.extensions.import_ok", _0=res.get("board_id"), _1=res.get("active_version")))
        except Exception as exc:
            code = getattr(exc, "code", "") or type(exc).__name__
            if code == "component_locked":
                msg = _tr("ui.extensions.locked_error")
            elif code == "revoked":
                msg = _tr("ui.extensions.revoked_error")
            else:
                msg = _tr("ui.extensions.import_failed", _0=str(exc))
            self._ext_set_status(msg)
            self._log("WARN", _tr("ui.extensions.title"), msg)
        self._refresh_extensions()
        return ok

    def _previous_component_catalog(self, src):
        # ZH: 先读磁盘缓存；同源内存目录亦可作为已接受基线，用于拒绝旧序号或同号异内容。
        # EN: Prefer the on-disk cache; an in-memory catalog for the same source is also an accepted baseline for rollback/conflict checks.
        prev = self._ext_catalog_cache.load(src)
        try:
            baseline = self.components.trusted_catalog_baseline(src)
            if baseline.get("state") == "valid" and (prev.get("state") != "valid" or int(baseline.get("sequence", 0)) > int(prev.get("sequence", 0))):
                return baseline
        except Exception:
            pass
        if prev.get("state") == "valid":
            return prev
        if isinstance(self._ext_catalog_doc, dict) and self._ext_catalog_source_used == src:
            return {"state": "valid", "catalog": self._ext_catalog_doc,
                    "sequence": int(self._ext_catalog_doc.get("sequence", 0) or 0),
                    "digest": catalog_digest(self._ext_catalog_doc)}
        return prev

    def _ext_committed_source(self):
        # ZH: 仅返回用户确认/启动时解析的已提交来源；编辑框草稿绝不参与自动请求。 EN: Return only the user-committed/startup-resolved source; editor drafts never drive automatic requests.
        return str(getattr(self, "_ext_source_committed", "") or "")

    def _ext_source_dirty(self):
        # ZH: 编辑框当前文本与已提交来源不同即视为未提交草稿（包括清空）。 EN: Any editor text differing from the committed source is an uncommitted draft, including an empty field.
        return self._ext_catalog_source_edit() != self._ext_committed_source()

    def _update_ext_source_note(self):
        # ZH: 明确显示草稿/已提交来源的区别，避免编辑中误以为已生效。 EN: Clearly show draft versus committed source so edits are never mistaken for an active request.
        if not hasattr(self, "ext_source_note"):
            return
        try:
            committed = self._ext_committed_source()
            draft = self._ext_catalog_source_edit()
            if draft != committed:
                text = (_tr("ui.extensions.catalog.source_dirty", _0=committed or _tr("ui.extensions.catalog.source_none"))
                        if draft else _tr("ui.extensions.catalog.source_empty_draft"))
            else:
                text = (_tr("ui.extensions.catalog.source_committed", _0=committed) if committed
                        else _tr("ui.extensions.catalog.source_none"))
            self.ext_source_note.setText(text)
            self.ext_source_note.setVisible(bool(text))
        except Exception:
            pass

    def _commit_ext_catalog_source(self, draft):
        # ZH: 只有回车/检查目录触发的显式提交才更新已提交来源；清空会写明确的清空标记，绝不静默回退旧地址。
        # EN: An explicit Enter/Check is the only path that changes the committed source; an empty commit writes an explicit cleared marker and never silently falls back to the old address.
        value = str(draft or "").strip()
        if value == self._ext_committed_source():
            return False
        self._invalidate_ext_catalog_request()
        self._ext_source_committed = value
        self.settings.setValue("extensions/catalog_source", value)
        self.settings.setValue("extensions/catalog_source_cleared", "0" if value else "1")
        self.settings.sync()
        self._ext_catalog_items = []
        self._ext_catalog_doc = None
        self._ext_catalog_error = ""
        self._ext_catalog_source_used = ""
        self._ext_catalog_request_source = ""
        self._ext_catalog_auto_sig = None
        self._disc_sig = None
        self._update_ext_source_note()
        self._refresh_extensions()
        self._refresh_discovery_link()
        return True

    def _restore_component_catalog_from_cache(self):
        # ZH: 打开扩展页时只从已提交来源的磁盘缓存恢复已验证目录；草稿未提交时不恢复旧源，损坏显示 cache_invalid。
        # EN: On opening Extensions restore a verified catalog only for the committed source; uncommitted drafts never restore an old source, and corruption shows cache_invalid.
        if self._ext_catalog_items or self._ext_catalog_loading or self._ext_source_dirty():
            return
        src = self._ext_committed_source()
        if not src:
            return
        res = self._ext_catalog_cache.load(src)
        if res.get("state") == "valid":
            self._ext_catalog_source_used = src
            self._ext_catalog_doc = res["catalog"]
            self._ext_catalog_items = component_catalog_effective_items(res["catalog"])
            self._ext_catalog_error = ""
            try:
                self.components.absorb_component_catalog(src, res["envelope"])
            except Exception:
                pass
        elif res.get("state") == "error":
            self._ext_catalog_source_used = src
            self._ext_catalog_error = "cache_invalid"
            self._ext_set_status(_tr("ui.extensions.catalog.error", _0="cache_invalid"))

    def _check_component_catalog(self, *args):
        # ZH: 回车/检查目录先提交草稿；同一已提交来源的在途请求合并，不重复发出；切换来源后旧请求按代际丢弃。
        # EN: Enter/Check first commits the draft; repeated checks for the same committed source coalesce, while a source switch discards old in-flight results by generation.
        draft = self._ext_catalog_source_edit()
        if draft != self._ext_committed_source() and draft.lower().startswith("http://"):
            # ZH: 明文 HTTP 不是有效新源，拒绝提交并保留原已提交来源与目录。 EN: Plain HTTP is not a valid new source; reject it without replacing the committed source or current catalog.
            self._ext_catalog_error = "insecure_source"
            self._ext_set_status(_tr("ui.extensions.catalog.error", _0="plain HTTP is not allowed"))
            self._update_ext_source_note()
            return False
        if draft != self._ext_committed_source():
            self._commit_ext_catalog_source(draft)
        src = self._ext_committed_source()
        if not src:
            self._ext_catalog_items = []
            self._ext_catalog_doc = None
            self._ext_catalog_error = "no_source"
            self._ext_catalog_source_used = ""
            self._disc_sig = None
            self._ext_set_status(_tr("ui.extensions.catalog.source_empty"))
            self._update_ext_source_note()
            self._refresh_extensions()
            return False
        if self._ext_catalog_loading and self._ext_catalog_request_source == src:
            # ZH: 相同请求身份（已提交来源+当前授权代际）只保留一个后台查询。 EN: Keep a single background query per request identity (committed source plus current authorisation generation).
            return False
        if self._ext_catalog_loading:
            self._invalidate_ext_catalog_request()
        low = src.lower()
        if low.startswith("http://"):
            self._ext_catalog_items = []
            self._ext_catalog_doc = None
            self._ext_catalog_error = "insecure_source"
            self._ext_set_status(_tr("ui.extensions.catalog.error", _0="plain HTTP is not allowed"))
            self._refresh_extensions()
            return False
        if str(self.settings.value("extensions/catalog_source", "") or "") != src:
            # ZH: 首次显式检查/确认旧默认值时才落盘；输入过程不会写设置。 EN: Persist only on explicit check/first use, never while typing.
            self.settings.setValue("extensions/catalog_source", src)
            self.settings.setValue("extensions/catalog_source_cleared", "0")
            self.settings.sync()
        if src != self._ext_catalog_source_used:
            self._ext_catalog_items = []
            self._ext_catalog_doc = None
            self._ext_catalog_error = ""
            self._ext_catalog_source_used = src
            self._disc_sig = None
        allow = bool(self._ext_allow_network())
        if low.startswith("https://") and not allow:
            prev = self._ext_catalog_cache.load(src)
            if prev.get("state") == "valid":
                self._ext_catalog_doc = prev["catalog"]
                self._ext_catalog_items = component_catalog_effective_items(prev["catalog"])
                try:
                    self.components.absorb_component_catalog(src, prev["envelope"])
                except Exception:
                    pass
            self._ext_catalog_error = "no_network"
            self._ext_set_status(_tr("ui.extensions.catalog.error", _0=_tr("ui.update.reason.no_network")))
            self._disc_sig = None
            self._refresh_extensions()
            self._refresh_discovery_link()
            return False
        prev = self._previous_component_catalog(src)
        prev_seq = int(prev.get("sequence", 0)) if prev.get("state") == "valid" else None
        prev_digest = prev.get("digest", "") if prev.get("state") == "valid" else None
        self._ext_catalog_source_used = src
        self._ext_catalog_request_source = src
        self._ext_catalog_generation += 1
        gen = self._ext_catalog_generation
        self._ext_catalog_loading = True
        self._ext_catalog_error = ""
        self._ext_set_status(_tr("ui.extensions.catalog.loading"))
        trust = self.components.trust
        cache = self._ext_catalog_cache
        holder = self

        def still_current():
            # ZH: 请求身份由代际、已提交来源、正在加载来源和请求来源共同确定。 EN: Request identity combines generation, committed source, loading source and request source.
            return (gen == holder._ext_catalog_generation and holder._ext_catalog_source_used == src
                    and holder._ext_catalog_request_source == src and holder._ext_committed_source() == src)

        def work():
            try:
                doc, env = fetch_component_catalog(src, trust=trust, allow_network=allow, timeout=self.software.timeout,
                                                  previous_sequence=prev_seq, previous_digest=prev_digest, return_envelope=True)
                if not still_current():
                    return
                if src.lower().startswith("https://") and not holder._ext_allow_network():
                    return
                try:
                    holder.components.absorb_component_catalog(src, env)
                except Exception as exc:
                    holder.recovered_revocation_error = type(exc).__name__
                holder._ext_catalog_doc = doc
                holder._ext_catalog_items = component_catalog_effective_items(doc)
                holder._ext_catalog_error = ""
                try:
                    cache.save(src, env)
                except Exception as exc:
                    holder._ext_catalog_error = getattr(exc, "code", "") or "cache_save_failed"
            except Exception as exc:
                if not still_current():
                    return
                if isinstance(prev, dict) and prev.get("state") == "valid":
                    holder._ext_catalog_doc = prev["catalog"]
                    holder._ext_catalog_items = component_catalog_effective_items(prev["catalog"])
                    if prev.get("envelope"):
                        try:
                            holder.components.absorb_component_catalog(src, prev["envelope"])
                        except Exception:
                            pass
                holder._ext_catalog_error = getattr(exc, "code", "") or str(exc)
            finally:
                if still_current():
                    holder._ext_catalog_request_source = ""
                    holder._ext_catalog_loading = False
        threading.Thread(target=work, name="ComponentCatalogCheck", daemon=True).start()
        QTimer.singleShot(150, self._poll_component_catalog)
        return True

    def _ext_catalog_source_edit(self):
        # ZH: 仅返回编辑框草稿文本，不回退已提交来源；内部请求只使用已提交来源。 EN: Return only the editor draft, never falling back to a committed source; internal requests use the committed source exclusively.
        try:
            return self.ext_source_edit.text().strip()
        except Exception:
            return ""

    def _poll_component_catalog(self):
        if self._ext_catalog_loading:
            QTimer.singleShot(150, self._poll_component_catalog)
            return
        if self._ext_catalog_error:
            self._ext_set_status(_tr("ui.extensions.catalog.error", _0=self._ext_catalog_error))
        else:
            msg = self._ext_catalog_status_text()
            if self._ext_catalog_items and not self._device_catalog_offers():
                msg += " " + _tr("ui.extensions.catalog.no_match")
            self._ext_set_status(msg)
        self._disc_sig = None
        self._refresh_extensions(True)
        self.refresh()

    def _maybe_auto_component_catalog(self):
        # ZH: 只有编辑框没有未提交草稿时，才按已提交来源自动合并一次查询；输入中/清空草稿绝不发出请求。
        # EN: Only when the editor has no uncommitted draft may one coalesced automatic query use the committed source; typing or a cleared draft never causes a request.
        try:
            if self._ext_catalog_loading or self._ext_source_dirty():
                return
            src = self._ext_committed_source()
            if not src:
                return
            with self.engine.lock:
                boards = [b for b in self.engine.boards.values() if b.info is not None]
            if not boards:
                return
            low = src.lower()
            if low.startswith("http://"):
                return
            if low.startswith("https://") and not self._ext_allow_network():
                return
            if self._ext_catalog_items and self._ext_catalog_source_used == src:
                return
            if self._ext_catalog_source_used == src and self._ext_catalog_error in ("no_source", "no_network"):
                return
            sig = (src, tuple(sorted((b.key, b.info_serial) for b in boards)))
            if sig == self._ext_catalog_auto_sig:
                return
            self._ext_catalog_auto_sig = sig
            self._check_component_catalog()
        except Exception:
            pass

    def _refresh_component_permissions(self):
        # ZH: 组件生命周期变化后立即重算空闲板权限并清理解析缓存；不触碰活动会话/端口/映射。
        # EN: Recompute idle-board permissions and drop resolution caches immediately after component lifecycle changes; active sessions/ports/mapping are untouched.
        try:
            self._match_cache.clear()
        except Exception:
            pass
        try:
            self.engine.recheck_component_permissions()
        except Exception:
            pass
        try:
            self._component_state_sig = self.components.active_signature()
        except Exception:
            self._component_state_sig = None
        self._disc_sig = None
        self._tree_sig = None
        self._ext_ui_sig = None

    def _sync_component_state(self):
        # ZH: 即使外部直接改注册表，刷新时也检测启用身份/版本签名变化并同步 UI/引擎权限。 EN: Even direct registry changes are detected on refresh by the enabled identity/version signature and synchronised to UI/engine permissions.
        try:
            sig = self.components.active_signature()
        except Exception:
            sig = None
        if sig != getattr(self, "_component_state_sig", None):
            self._component_state_sig = sig
            self._refresh_component_permissions()

    def _install_component_catalog_item(self, item):
        if self._ext_install_state.get("running"):
            return False
        compat, why = self._component_compatible_with_host(item)
        if not compat:
            self._ext_set_status(self._component_reason_text(why))
            return False
        asset = self._select_catalog_asset(item)
        if asset is None:
            self._ext_set_status(_tr("ui.extensions.catalog_no_platform_asset"))
            return False
        src = self._ext_catalog_source_used or self._ext_committed_source()
        if not src:
            self._ext_catalog_error = "no_source"
            self._ext_set_status(_tr("ui.extensions.catalog.no_source"))
            return False
        low = src.lower()
        if low.startswith("http://"):
            self._ext_set_status(_tr("ui.extensions.catalog.error", _0="plain HTTP is not allowed"))
            return False
        allow_net = bool(self._ext_allow_network())
        if low.startswith("https://") and not allow_net:
            self._ext_set_status(_tr("ui.update.reason.no_network"))
            return False
        if src and not str(self.settings.value("extensions/catalog_source", "") or ""):
            self.settings.setValue("extensions/catalog_source", src)
            self.settings.sync()
        cancel = threading.Event()
        self._ext_install_state = {"running": True, "item": item, "path": None, "error": "", "error_code": "", "result": None,
                                   "cancel": cancel, "source": src, "generation": self._ext_catalog_generation}
        holder = self
        dest = self._cache_root / "components_downloads" / "packages"
        trust, hv, hp = self.components.trust, self.components.host_version, self.components.host_protocol
        schemes = self.components._builtin_schemes
        timeout = self.software.timeout
        igen = self._ext_install_generation

        def work():
            try:
                path = download_verified_asset(asset, dest, source=src, fetcher=None, allow_network=allow_net,
                                               timeout=timeout, cancel=cancel)
                if cancel.is_set() or igen != holder._ext_install_generation:
                    try:
                        Path(path).unlink(missing_ok=True)
                    except OSError:
                        pass
                    raise ComponentError("download cancelled", "cancelled")
                blob = Path(path).read_bytes()
                allowed = holder._ext_allow_test()
                ctx = validate_component_archive_bytes(blob, trust=trust, host_version=hv, host_protocol=hp,
                                                       allow_beta=allowed, allow_test=allowed, builtin_schemes=schemes)
                matched, reasons = package_matches_catalog_item(ctx, item)
                if not matched:
                    raise ComponentError("downloaded package does not match catalog item: " + ",".join(reasons), "catalog_mismatch")
                if cancel.is_set() or igen != holder._ext_install_generation:
                    raise ComponentError("download cancelled", "cancelled")
                res = holder.components.install_archive(path, allow_beta=allowed, allow_test=allowed, source="catalog")
                holder._ext_install_state.update({"running": False, "result": res, "path": str(path)})
            except Exception as exc:
                holder._ext_install_state.update({"running": False, "error": str(exc), "error_code": getattr(exc, "code", "") or type(exc).__name__})
        self._ext_set_status(_tr("ui.update.downloading", _0="0"))
        threading.Thread(target=work, name="ComponentInstall", daemon=True).start()
        QTimer.singleShot(150, self._poll_component_install)
        return True

    def _poll_component_install(self):
        if self._ext_install_state.get("running"):
            QTimer.singleShot(150, self._poll_component_install)
            return
        st = self._ext_install_state
        err = st.get("error")
        if err:
            code = st.get("error_code") or ""
            msg = _tr("ui.extensions.import_failed", _0=self._component_reason_text(code) if code else err)
            self._ext_set_status(msg)
        else:
            res = st.get("result") or {}
            self._refresh_component_permissions()
            if res.get("staged"):
                self._ext_set_staged_status(res)
            else:
                self._ext_set_status(_tr("ui.extensions.import_ok", _0=res.get("board_id"), _1=res.get("active_version")))
        self._ext_install_state["running"] = False
        self._refresh_extensions()
        self.refresh()

    def _build_extensions_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(12, 8, 12, 8)
        v.setSpacing(6)
        top = QHBoxLayout()
        self.ext_search = QLineEdit()
        self.ext_search.setPlaceholderText(_tr("ui.extensions.search"))
        self.ext_search.textChanged.connect(lambda *_: self._refresh_extensions())
        top.addWidget(self.ext_search, 1)
        self.ext_filter = QComboBox()
        for label, key in ((_tr("ui.extensions.filter.all"), "all"), (_tr("ui.extensions.filter.installed"), "installed"),
                           (_tr("ui.extensions.filter.available"), "available"), (_tr("ui.extensions.filter.updatable"), "updatable"),
                           (_tr("ui.extensions.filter.compatible"), "compatible"), (_tr("ui.extensions.filter.incompatible"), "incompatible")):
            self.ext_filter.addItem(label, key)
        self.ext_filter.currentIndexChanged.connect(lambda *_: self._refresh_extensions())
        top.addWidget(self.ext_filter)
        self.ext_allow_test = QCheckBox(_tr("ui.extensions.allow_test"))
        self.ext_allow_test.setChecked(self._ext_allow_test())
        self.ext_allow_test.toggled.connect(self._save_ext_allow_test)
        top.addWidget(self.ext_allow_test)
        self.ext_allow_network = QCheckBox(_tr("ui.extensions.network_allow"))
        self.ext_allow_network.setChecked(self._ext_allow_network())
        self.ext_allow_network.toggled.connect(self._save_ext_allow_network)
        top.addWidget(self.ext_allow_network)
        self.ext_check_btn = QPushButton(_tr("ui.extensions.check_catalog"))
        self.ext_check_btn.clicked.connect(self._check_component_catalog)
        top.addWidget(self.ext_check_btn)
        self.ext_import_btn = QPushButton(_tr("ui.extensions.import"))
        self.ext_import_btn.clicked.connect(self._import_component_dialog)
        top.addWidget(self.ext_import_btn)
        v.addLayout(top)
        srcrow = QHBoxLayout()
        srcrow.addWidget(QLabel(_tr("ui.extensions.catalog_source")))
        self.ext_source_edit = QLineEdit()
        self._ext_source_committed = self._catalog_source()
        self.ext_source_edit.setText(self._ext_source_committed)
        self.ext_source_edit.setPlaceholderText(_tr("ui.update.source.placeholder"))
        self.ext_source_edit.textChanged.connect(self._on_ext_catalog_source_changed)
        self.ext_source_edit.returnPressed.connect(self._check_component_catalog)
        srcrow.addWidget(self.ext_source_edit, 1)
        v.addLayout(srcrow)
        self.ext_source_note = QLabel("")
        self.ext_source_note.setWordWrap(True)
        self.ext_source_note.setObjectName("small")
        v.addWidget(self.ext_source_note)
        self._update_ext_source_note()
        split = QSplitter(Qt.Horizontal)
        self.ext_tree = QTreeWidget()
        self.ext_tree.setHeaderLabels([_tr("ui.extensions.col.extension"), _tr("ui.extensions.col.board"), _tr("ui.extensions.col.version")])
        self.ext_tree.setRootIsDecorated(False)
        self.ext_tree.setAlternatingRowColors(True)
        self.ext_tree.setColumnWidth(0, 160)
        self.ext_tree.setColumnWidth(1, 230)
        self.ext_tree.setColumnWidth(2, 200)
        self.ext_tree.currentItemChanged.connect(self._ext_selected)
        split.addWidget(self.ext_tree)
        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(8, 4, 4, 4)
        self.ext_detail_title = QLabel(_tr("ui.extensions.detail.no_selection"))
        self.ext_detail_title.setWordWrap(True)
        self.ext_detail_title.setStyleSheet("font-weight:600;")
        dl.addWidget(self.ext_detail_title)
        self.ext_detail_meta = QLabel("")
        self.ext_detail_meta.setWordWrap(True)
        self.ext_detail_meta.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dl.addWidget(self.ext_detail_meta)
        self.ext_detail_notes = QTextBrowser()
        self.ext_detail_notes.setOpenLinks(False)
        self.ext_detail_notes.setOpenExternalLinks(False)
        self.ext_detail_notes.setMaximumHeight(120)
        dl.addWidget(self.ext_detail_notes)
        self.ext_detail_manual = QTextBrowser()
        self.ext_detail_manual.setOpenLinks(False)
        self.ext_detail_manual.setOpenExternalLinks(False)
        dl.addWidget(self.ext_detail_manual, 1)
        note = QLabel(_tr("ui.extensions.manual_note"))
        note.setWordWrap(True)
        note.setObjectName("tiny")
        dl.addWidget(note)
        buttons = QGridLayout()
        self.ext_action_install = QPushButton(_tr("ui.extensions.action.install"))
        self.ext_action_install.clicked.connect(self._ext_action_install)
        self.ext_action_restore = QPushButton(_tr("ui.extensions.action.restore"))
        self.ext_action_restore.clicked.connect(lambda: self._ext_action_simple("restore"))
        self.ext_action_toggle = QPushButton(_tr("ui.extensions.action.disable"))
        self.ext_action_toggle.clicked.connect(lambda: self._ext_action_simple("toggle"))
        self.ext_action_uninstall = QPushButton(_tr("ui.extensions.action.uninstall"))
        self.ext_action_uninstall.clicked.connect(lambda: self._ext_action_simple("uninstall"))
        self.ext_action_rollback = QPushButton(_tr("ui.extensions.action.rollback"))
        self.ext_action_rollback.clicked.connect(lambda: self._ext_action_simple("rollback"))
        self.ext_action_commit = QPushButton(_tr("ui.extensions.action.commit"))
        self.ext_action_commit.clicked.connect(lambda: self._ext_action_simple("commit"))
        for i, w in enumerate((self.ext_action_install, self.ext_action_restore, self.ext_action_toggle,
                               self.ext_action_uninstall, self.ext_action_rollback, self.ext_action_commit)):
            buttons.addWidget(w, i // 3, i % 3)
        dl.addLayout(buttons)
        split.addWidget(detail)
        split.setSizes([680, 420])
        v.addWidget(split, 1)
        self.ext_status_label = QLabel("")
        self.ext_status_label.setWordWrap(True)
        self.ext_status_label.setObjectName("small")
        v.addWidget(self.ext_status_label)
        for w in (self.ext_action_install, self.ext_action_restore, self.ext_action_toggle,
                  self.ext_action_uninstall, self.ext_action_rollback, self.ext_action_commit):
            w.setEnabled(False)
        self._ext_current = None
        return page

    def _save_ext_allow_test(self, checked=False):
        self.settings.setValue("extensions/allow_test", "1" if self.ext_allow_test.isChecked() else "0")
        self.settings.sync()
        self._invalidate_ext_catalog_request()
        self._ext_catalog_auto_sig = None
        self._disc_sig = None
        self._refresh_extensions()

    def _ext_allow_network(self):
        # ZH: 组件目录与下载使用独立的联网授权，不读取或写入 software_updates/allow_network。
        # EN: Component catalogs and downloads use their own network consent and never read or write software_updates/allow_network.
        return str(self.settings.value("extensions/allow_network", "0")).lower() in ("1", "true", "yes")

    def _invalidate_ext_catalog_request(self):
        # ZH: 撤权/换源/换通道后递增组件目录代际，迟到的旧结果不得覆盖状态；同时取消在途组件安装。
        # EN: Revoking consent or changing source/channel increments the component-catalog generation so late results cannot overwrite state; an in-flight component install is cancelled too.
        self._ext_catalog_generation += 1
        self._ext_install_generation = getattr(self, "_ext_install_generation", 0) + 1
        self._ext_catalog_loading = False
        self._ext_catalog_request_source = ""
        st = getattr(self, "_ext_install_state", {}) or {}
        if st.get("running") and st.get("cancel") is not None:
            try:
                st["cancel"].set()
            except Exception:
                pass

    def _save_ext_allow_network(self, checked=False):
        self.settings.setValue("extensions/allow_network", "1" if self.ext_allow_network.isChecked() else "0")
        self.settings.sync()
        self._invalidate_ext_catalog_request()
        self._ext_catalog_auto_sig = None
        if not self._ext_allow_network():
            self._ext_catalog_error = "no_network"
            self._ext_set_status(_tr("ui.extensions.catalog.error", _0=_tr("ui.update.reason.no_network")))
        self._disc_sig = None
        self._refresh_discovery_link()

    def _on_ext_catalog_source_changed(self, *a):
        # ZH: 输入/粘贴/清空只更新草稿提示，不落盘、不取消已提交来源的请求、不触发自动查询；回车或检查目录才提交。
        # EN: Typing/pasting/clearing only updates the draft note: no persistence, no cancellation of committed-source work and no automatic request; Enter or Check commits.
        self._update_ext_source_note()

    def _ext_format_geometry(self, geom):
        if isinstance(geom, (list, tuple)) and len(geom) == 2 and all(isinstance(x, int) for x in geom):
            return "%d×%d" % (geom[0], geom[1])
        if isinstance(geom, (list, tuple)) and geom and isinstance(geom[0], (list, tuple)):
            return self._ext_format_geometry(geom[0])
        return "—"

    def _ext_catalog_status_text(self):
        if self._ext_catalog_loading:
            return _tr("ui.extensions.catalog.loading")
        if self._ext_catalog_error:
            return _tr("ui.extensions.catalog.error", _0=self._ext_catalog_error)
        if isinstance(self._ext_catalog_doc, dict):
            if self._ext_catalog_items:
                return _tr("ui.extensions.catalog.loaded", _0=len(self._ext_catalog_items))
            return _tr("ui.extensions.catalog.loaded_empty")
        return _tr("ui.extensions.catalog.none")

    def _ext_rows(self):
        rows = []
        try:
            comps = self.components.list_components()
        except Exception:
            comps = []
        builtin_ids = set()
        for c in comps:
            if c.get("source") == "builtin":
                builtin_ids.add((c.get("board_id"), c.get("revision")))
        for c in comps:
            builtin = c.get("source") == "builtin"
            status_bits = []
            if builtin:
                status_bits.append(_tr("ui.extensions.status.builtin"))
            else:
                status_bits.append(_tr("ui.extensions.status.disabled") if c.get("enabled") is False else _tr("ui.extensions.status.installed"))
                if c.get("locked"):
                    status_bits.append(_tr("ui.extensions.status.locked"))
                if c.get("pending_version"):
                    # ZH: 暂存状态统一经同一判定：撤回优先，其次锁定等待，最后可确认；仅是文案，不自动升级。 EN: Staged status uses the shared decision: revoked first, then locked waiting, otherwise ready; wording only, never auto-promotion.
                    status_bits.append(self._ext_staged_row_text(c))
                if c.get("revoked"):
                    status_bits.append(_tr("ui.extensions.status.revoked"))
            rows.append({"kind": "builtin" if builtin else "external", "board_id": c.get("board_id"), "revision": c.get("revision"),
                         "identity": c.get("identity") or self.components._identity(c.get("board_id"), c.get("revision")),
                         "version": c.get("version") or "", "package_id": c.get("package_id") or "",
                         "source": _tr("ui.extensions.source.builtin") if builtin else _tr("ui.extensions.source.external"),
                         "status": " · ".join(status_bits), "state": "installed",
                         "compatible": True if builtin or c.get("enabled") is not False else False,
                         "notes": c.get("notes") or {}, "manuals": c.get("manuals") or {}, "component": c,
                         "geometry": c.get("geometry"), "directions": c.get("directions") or [], "status_raw": c.get("status", ""),
                         "model": c.get("model"), "enabled": c.get("enabled", True), "locked": c.get("locked", False),
                         "builtin_override": c.get("builtin_override", False), "pending_version": c.get("pending_version"),
                         "previous_version": c.get("previous_version"),
                         "revoked": bool(c.get("revoked", False)), "pending_revoked": bool(c.get("pending_revoked", False)),
                         "previous_revoked": bool(c.get("previous_revoked", False)),
                         "builtin_exists": (c.get("board_id"), c.get("revision")) in builtin_ids})
        for item in self._ext_catalog_items:
            compat, why = self._component_compatible_with_host(item)
            installed = [r for r in rows if r["kind"] == "external" and r["board_id"] == item.get("board_id")
                         and r["revision"] == item.get("board_revision")]
            same_pkg = [r for r in installed if (r.get("package_id") or "") == (item.get("id") or "")]
            installed_current = False
            installed_newer = False
            update = False
            installed_version = same_pkg[0]["version"] if same_pkg else ""
            if same_pkg:
                try:
                    iv = parse_semver(item.get("version", ""))
                    cv = parse_semver(installed_version)
                    update = bool(iv is not None and cv is not None and iv > cv)
                    installed_newer = bool(iv is not None and cv is not None and iv < cv)
                    installed_current = bool(iv is not None and cv is not None and iv == cv)
                except Exception:
                    update = installed_newer = installed_current = False
            install_allowed = bool(compat and not installed_current and not installed_newer)
            if not compat:
                status = _tr("ui.extensions.filter.incompatible") + (" · " + self._component_reason_text(why) if why else "")
            elif update:
                status = _tr("ui.extensions.status.update_available")
            elif installed_current or installed_newer:
                status = _tr("ui.extensions.status.installed")
            else:
                status = _tr("ui.extensions.status.available")
            rows.append({"kind": "catalog", "item": item, "board_id": item.get("board_id"), "revision": item.get("board_revision"),
                         "version": item.get("version"), "package_id": item.get("id"), "source": _tr("ui.extensions.source.catalog"),
                         "status": status, "state": "available", "compatible": compat, "compat_reason": why,
                         "update": update, "installed_current": installed_current, "installed_newer": installed_newer,
                         "installed_version": installed_version, "install_allowed": install_allowed,
                         "notes": item.get("notes") or {}, "manuals": {}, "component": item,
                         "geometry": [item.get("board_rows"), item.get("board_cols")] if item.get("board_rows") and item.get("board_cols") else None,
                         "directions": item.get("board_directions") or [], "model": item.get("board_model"),
                         "enabled": True, "locked": False, "board_channels": item.get("channel"), "status_raw": item.get("status", "")})
        return rows

    def _ext_ui_key(self, r):
        if not isinstance(r, dict):
            return None
        # ZH: 选中记录按身份而非版本保持；同一组件版本切换（如暂存确认/回退）后仍停在原行。 EN: Selection is kept by identity rather than version, so a version switch such as commit/rollback keeps the same row selected.
        if r.get("identity"):
            return (r.get("kind"), r.get("identity"))
        return (r.get("kind"), r.get("board_id"), r.get("revision"), r.get("package_id"))

    def _ext_ui_signature(self, rows):
        # ZH: 扩展页面是否需要重绘只看会改变列表/按钮/说明的状态，锁定变化也会触发；定时刷新不重建无关控件。
        # EN: Whether the Extensions page must repaint depends only on state that changes rows/buttons/descriptions, including locks; periodic refresh never churns unrelated widgets.
        return tuple((self._ext_ui_key(r), r.get("status"), bool(r.get("compatible")), r.get("compat_reason"),
                      bool(r.get("locked")), bool(r.get("enabled")), r.get("pending_version"), r.get("previous_version"),
                      bool(r.get("update")), bool(r.get("installed_current")), bool(r.get("installed_newer")),
                      bool(r.get("install_allowed")), bool(r.get("revoked")), bool(r.get("pending_revoked")),
                      bool(r.get("previous_revoked")), bool(r.get("builtin_override"))) for r in rows)

    def _ext_sync_staged_status(self, rows):
        # ZH: 仅更新仍属于同一组件身份与暂存版本的提示；撤回、重新加锁、解锁均由同一判定驱动，不覆盖独立状态或改版本。 EN: Update only the notice still owned by the same component identity and staged version; revocation, re-lock and unlock share one decision without overwriting independent status or changing versions.
        st = getattr(self, "_ext_staged_status", None)
        if not isinstance(st, dict):
            return
        identity, version = st.get("identity"), st.get("version")
        row = next((r for r in rows if r.get("kind") == "external" and r.get("identity") == identity), None)
        if row is None:
            return
        pending = row.get("pending_version")
        if not pending or pending != version:
            # ZH: 原暂存版本已被确认/替换/卸载，停止跟踪但保留当前状态栏消息。 EN: The tracked staged version was committed, replaced or uninstalled; stop tracking while leaving the current status message untouched.
            self._ext_staged_status = None
            return
        phase = self._ext_staged_phase(row)
        if not phase:
            self._ext_staged_status = None
            return
        if phase != st.get("phase"):
            self._ext_set_status(self._ext_staged_status_text(phase, version), preserve_staged=True)
            self._ext_staged_status = {"identity": identity, "version": version, "phase": phase}

    def _refresh_extensions(self, update_status=False, force=False):
        if not hasattr(self, "ext_tree"):
            return
        rows = self._ext_rows()
        self._ext_sync_staged_status(rows)
        query = self.ext_search.text().strip().casefold()
        key = self.ext_filter.currentData() or "all"
        shown = []
        for r in rows:
            if r["kind"] == "catalog" and not self._ext_allow_test() and r.get("board_channels") in ("test", "beta"):
                continue
            text = " ".join(str(x) for x in (r.get("board_id"), r.get("revision"), r.get("version"), r.get("package_id"),
                                              r.get("source"), r.get("status"), (r.get("notes") or {}).get("zh-CN", ""),
                                              (r.get("notes") or {}).get("en-US", ""), self._ext_format_geometry(r.get("geometry")),
                                              " ".join(r.get("directions") or []), r.get("status_raw", ""))).casefold()
            if query and query not in text:
                continue
            if key == "installed" and r["kind"] == "catalog":
                continue
            if key == "available" and r["kind"] != "catalog":
                continue
            if key == "updatable" and not r.get("update"):
                continue
            if key == "compatible" and not r.get("compatible"):
                continue
            if key == "incompatible" and r.get("compatible"):
                continue
            shown.append(r)
        shown.sort(key=lambda r: (0 if r["kind"] == "builtin" else (1 if r["kind"] == "external" else 2),
                                  str(r.get("board_id")), str(r.get("revision")), str(r.get("version"))))
        self._ext_entries = shown
        sig = self._ext_ui_signature(shown)
        if not force and sig == getattr(self, "_ext_ui_sig", None):
            if update_status:
                self._ext_set_status(self._ext_catalog_status_text())
            return
        prev_key = self._ext_ui_key(self._ext_current)
        prev_scroll = self.ext_tree.verticalScrollBar().value()
        tree_had_focus = self.ext_tree.hasFocus()
        self.ext_tree.blockSignals(True)
        self.ext_tree.clear()
        select_idx = None
        for i, r in enumerate(shown):
            name = "%s · %s" % (r.get("board_id"), r.get("package_id") or _tr("ui.extensions.title"))
            board_txt = "%s · %s · %s" % (r.get("revision") or "—", self._ext_format_geometry(r.get("geometry")),
                                           ", ".join(r.get("directions") or []) or "—")
            ver_txt = "%s · %s · %s" % (r.get("version") or "—", r.get("source"), r.get("status"))
            it = QTreeWidgetItem([name, board_txt, ver_txt])
            it.setData(0, Qt.UserRole, i)
            it.setToolTip(0, name)
            it.setToolTip(1, board_txt)
            it.setToolTip(2, ver_txt)
            self.ext_tree.addTopLevelItem(it)
            if prev_key is not None and self._ext_ui_key(r) == prev_key:
                select_idx = i
        matched_previous = select_idx is not None
        if select_idx is None:
            select_idx = 0
        if shown:
            self.ext_tree.setCurrentItem(self.ext_tree.topLevelItem(select_idx))
        self.ext_tree.blockSignals(False)
        if shown:
            self._ext_show_entry(shown[select_idx])
            self.ext_tree.doItemsLayout()
            if matched_previous:
                self.ext_tree.verticalScrollBar().setValue(prev_scroll)
            else:
                self.ext_tree.verticalScrollBar().setValue(0)
            if tree_had_focus and self.ext_tree.isVisible():
                self.ext_tree.setFocus(Qt.OtherFocusReason)
        else:
            self._ext_current = None
            self._ext_show_entry(None)
        self._ext_ui_sig = sig
        if update_status:
            self._ext_set_status(self._ext_catalog_status_text())

    def _ext_selected(self, item, prev=None):
        if item is None:
            self._ext_show_entry(None)
            return
        idx = item.data(0, Qt.UserRole)
        if idx is None or idx < 0 or idx >= len(self._ext_entries):
            self._ext_show_entry(None)
            return
        self._ext_show_entry(self._ext_entries[idx])

    def _ext_set_action(self, btn, enabled, visible, tip=""):
        # ZH: 只禁用确实不满足条件的按钮，并给出原因提示；不适用按钮直接隐藏。 EN: Disable only genuinely unavailable actions with a reason tooltip; inapplicable buttons are hidden.
        btn.setEnabled(bool(enabled))
        btn.setVisible(bool(visible))
        btn.setToolTip(str(tip or ""))
        btn.setAccessibleName(str(tip or btn.text()))

    def _ext_show_entry(self, row):
        self._ext_current = row
        for w in (self.ext_action_install, self.ext_action_restore, self.ext_action_toggle,
                  self.ext_action_uninstall, self.ext_action_rollback, self.ext_action_commit):
            self._ext_set_action(w, False, False, "")
        if row is None:
            self.ext_detail_title.setText(_tr("ui.extensions.detail.no_selection"))
            self.ext_detail_meta.setText("")
            self.ext_detail_notes.setPlainText("")
            self.ext_detail_manual.setPlainText("")
            return
        kind = row.get("kind")
        if kind == "builtin":
            title = "%s · %s · %s" % (row.get("board_id"), row.get("revision"), _tr("ui.extensions.builtin"))
        else:
            title = "%s · %s %s · %s" % (row.get("board_id"), row.get("package_id"), row.get("version"), row.get("source"))
        self.ext_detail_title.setText(title)
        status_txt = row.get("status", "")
        compat_txt = _tr("ui.extensions.filter.incompatible") if not row.get("compatible") else _tr("ui.extensions.filter.compatible")
        if row.get("compat_reason"):
            compat_txt += " · " + self._component_reason_text(row.get("compat_reason"))
        meta = "%s: %s\n%s: %s\n%s: %s\n%s: %s" % (
            _tr("ui.update.channel"), status_txt, _tr("ui.extensions.detail.compat"), compat_txt,
            _tr("ui.extensions.col.board"), "%s %s · %s · %s" % (row.get("board_id"), row.get("revision"),
                                                                 self._ext_format_geometry(row.get("geometry")), ", ".join(row.get("directions") or []) or "—"),
            _tr("ui.update.current"), row.get("version") or ("—" if kind == "builtin" else "?"))
        if kind == "catalog" and row.get("installed_version"):
            meta += "\n" + _tr("ui.extensions.status.installed") + ": " + str(row.get("installed_version"))
        self.ext_detail_meta.setText(meta)
        notes = row.get("notes") or {}
        self.ext_detail_notes.setPlainText(_tr("ui.extensions.notes_zh") + "\n" + str(notes.get("zh-CN", "")) + "\n\n" +
                                           _tr("ui.extensions.notes_en") + "\n" + str(notes.get("en-US", "")))
        manuals = row.get("manuals") or {}
        if manuals.get("zh-CN") or manuals.get("en-US"):
            text = (_tr("ui.extensions.manual_zh") + "\n" + str(manuals.get("zh-CN", "")) + "\n\n" +
                    _tr("ui.extensions.manual_en") + "\n" + str(manuals.get("en-US", "")))
        else:
            text = _tr("ui.extensions.no_manual")
        self.ext_detail_manual.setPlainText(text)
        if kind == "catalog":
            if row.get("installed_current"):
                self._ext_set_action(self.ext_action_install, False, True, _tr("ui.extensions.tip.installed_current"))
                self.ext_action_install.setText(_tr("ui.extensions.action.installed"))
            elif row.get("installed_newer"):
                self._ext_set_action(self.ext_action_install, False, True, _tr("ui.extensions.tip.installed_newer"))
                self.ext_action_install.setText(_tr("ui.extensions.action.installed"))
            elif not row.get("compatible"):
                tip = self._component_reason_text(row.get("compat_reason")) if row.get("compat_reason") else _tr("ui.extensions.tip.incompatible")
                self._ext_set_action(self.ext_action_install, False, True, tip)
                self.ext_action_install.setText(_tr("ui.extensions.action.install"))
            else:
                label = _tr("ui.extensions.action.update") if row.get("update") else _tr("ui.extensions.action.install")
                self._ext_set_action(self.ext_action_install, True, True, label)
                self.ext_action_install.setText(label)
        elif kind == "external":
            for w in (self.ext_action_restore, self.ext_action_toggle, self.ext_action_uninstall,
                      self.ext_action_rollback, self.ext_action_commit):
                w.setVisible(True)
            locked = bool(row.get("locked"))
            revoked = bool(row.get("revoked"))
            pending_revoked = bool(row.get("pending_revoked"))
            previous_revoked = bool(row.get("previous_revoked"))
            locked_tip = _tr("ui.extensions.tip.locked")
            # ZH: 使用中的组件只禁用具体破坏性动作；下载暂存仍由目录安装入口提供。 EN: Only destructive actions are disabled while in use; catalog download/staging stays available through the catalog install entry.
            can_restore = bool(row.get("builtin_override")) and not locked
            self._ext_set_action(self.ext_action_restore, can_restore, True,
                                 locked_tip if locked else ("" if row.get("builtin_override") else _tr("ui.extensions.tip.restore_unavailable")))
            toggle_allowed = not locked and (row.get("enabled", True) or not revoked)
            toggle_tip = locked_tip if locked else (_tr("ui.extensions.tip.revoked") if (not row.get("enabled", True) and revoked) else "")
            self._ext_set_action(self.ext_action_toggle, toggle_allowed, True, toggle_tip)
            self.ext_action_toggle.setText(_tr("ui.extensions.action.disable") if row.get("enabled", True) else _tr("ui.extensions.action.enable"))
            self._ext_set_action(self.ext_action_uninstall, not locked, True, locked_tip if locked else "")
            has_previous = bool(row.get("previous_version"))
            can_rollback = has_previous and not locked and not previous_revoked
            rollback_tip = (locked_tip if locked else (_tr("ui.extensions.tip.previous_revoked") if previous_revoked else
                            ("" if has_previous else _tr("ui.extensions.tip.no_previous"))))
            self._ext_set_action(self.ext_action_rollback, can_rollback, True, rollback_tip)
            if row.get("pending_version"):
                can_commit = not locked and not pending_revoked
                # ZH: 撤回提示优先于锁定等待与可确认提示，并明确指向暂存版本。 EN: Revocation outranks locked-waiting and ready hints and explicitly names the staged version.
                if pending_revoked:
                    commit_tip = _tr("ui.extensions.tip.pending_revoked")
                elif locked:
                    commit_tip = locked_tip
                else:
                    commit_tip = _tr("ui.extensions.action.commit_pending", _0=row.get("pending_version"))
                self._ext_set_action(self.ext_action_commit, can_commit, True, commit_tip)
                self.ext_action_commit.setText(_tr("ui.extensions.action.commit_pending", _0=row.get("pending_version")))
            else:
                self._ext_set_action(self.ext_action_commit, False, True, _tr("ui.extensions.tip.no_pending"))
                self.ext_action_commit.setText(_tr("ui.extensions.action.commit"))

    def _ext_action_install(self):
        row = self._ext_current
        if row is None or row.get("kind") != "catalog":
            self._ext_set_status(_tr("ui.extensions.catalog_select"))
            return
        if not row.get("install_allowed", False) or not row.get("compatible"):
            why = row.get("compat_reason") or ("installed_current" if row.get("installed_current") else "installed_newer")
            self._ext_set_status(self._component_reason_text(why))
            return
        self._install_component_catalog_item(row.get("item"))

    def _ext_select_catalog_item(self, item):
        want = (item.get("id"), item.get("version"), item.get("board_id"), item.get("board_revision"))
        for i, r in enumerate(getattr(self, "_ext_entries", [])):
            it = r.get("item") if isinstance(r.get("item"), dict) else {}
            if r.get("kind") == "catalog" and (it is item or (it.get("id"), it.get("version"), it.get("board_id"), it.get("board_revision")) == want):
                self.ext_tree.setCurrentItem(self.ext_tree.topLevelItem(i))
                return True
        return False

    def _ext_action_simple(self, action):
        row = self._ext_current
        if row is None or row.get("kind") != "external":
            return False
        bid = row.get("board_id")
        rev = row.get("revision")
        identity = row.get("identity") or self.components._identity(bid, rev)
        ok = False
        try:
            if action == "restore":
                self.components.restore_builtin(bid, rev)
            elif action == "toggle":
                if row.get("enabled", True):
                    self.components.disable(bid, rev)
                else:
                    self.components.enable(bid, rev)
            elif action == "uninstall":
                self.components.uninstall(bid, rev)
            elif action == "rollback":
                self.components.rollback(bid, rev)
            elif action == "commit":
                self.components.commit_pending(bid, rev)
            ok = True
            versions = self.components.installed_versions()
            version = versions.get(identity, versions.get(bid, ""))
            self._ext_set_status(_tr("ui.extensions.import_ok", _0="%s %s" % (bid, rev), _1=version))
        except Exception as exc:
            code = getattr(exc, "code", "") or type(exc).__name__
            if code == "component_locked":
                msg = _tr("ui.extensions.locked_error")
            elif code == "revoked":
                msg = _tr("ui.extensions.revoked_error")
            else:
                msg = _tr("ui.extensions.import_failed", _0=str(exc))
            self._ext_set_status(msg)
            self._log("WARN", _tr("ui.extensions.title"), msg)
        self._refresh_component_permissions()
        self._refresh_extensions()
        self.refresh()
        return ok

    def closeEvent(self, e):
        try:
            self.timer.stop()
        except Exception:
            pass
        self._closed = True
        try:
            for key, cid in list(self._locked_boards.items()):
                self.components.release_lock(cid, key)
            self._locked_boards.clear()
        except Exception:
            pass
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
        self.update_requested = False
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
        # ZH: 设置/主题类对话框中常驻可见的软件更新入口；离线首启、无设备或尚无更新时也可点击。
        # EN: Permanent software-update entry in the settings/theme-style dialog; clickable offline on first run, without devices or before any update exists.
        self.update_btn = QPushButton(_tr("ui.update.settings_entry"))
        self.update_btn.setObjectName("paletteButton")
        self.update_btn.setAutoDefault(False)
        self.update_btn.setToolTip(_tr("ui.update.chip.tip"))
        self.update_btn.setAccessibleName(_tr("ui.update.settings_entry"))
        self.update_btn.setAccessibleDescription(_tr("ui.update.trust.tip"))
        self.update_btn.clicked.connect(self._request_updates)
        lay.addWidget(self.update_btn)
        self.resize(min(510, max(320, win.width() - 24)), min(344, max(200, win.height() - 68)))
        self.edit.textChanged.connect(self.filter)
        self.edit.returnPressed.connect(self.confirm)
        self.items.currentItemChanged.connect(self.preview)
        self.items.itemClicked.connect(self.confirm)
        self.items.itemActivated.connect(self.confirm)
        self.filter("")
        self.edit.setFocus()

    def _request_updates(self):
        # ZH: 关闭主题选择器并回到未保存的预览主题；主窗口随后打开唯一的软件更新对话框。
        # EN: Close the theme picker and restore the unsaved preview theme; the main window then opens the one software-update dialog.
        self.update_requested = True
        self.choice = None
        self.accept()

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
        self._chosen = False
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
            (_tr("ui.update.settings_entry"), w._open_software_updates),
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
        # ZH: 同一面板只确认一次；无匹配/无选中项不执行也不关闭。 EN: Confirm a panel at most once; no match/selection neither executes nor closes it.
        if getattr(self, "_chosen", False):
            return
        it = self.items.currentItem()
        if it is not None:
            self._chosen = True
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


class SoftwareUpdatesDialog(QDialog):
    """ZH: 软件更新设置与详情：当前版本、Stable/Beta、联网授权、官方/自定义更新源、上次检查、立即检查、恢复跳过、下载核验与打开目录。
    EN: Software update settings and details: current version, Stable/Beta, network consent, official/custom sources, last check, manual check, restore-skipped, verified download and open folder."""

    @staticmethod
    def _network_cache_blocked(dec):
        "ZH: 远程源的已验证缓存但未授权联网时，显示未联网并禁用下载。\n\nEN: Verified remote cache without network consent shows network-off and disables download."
        return bool(str(dec.get("source") or "").lower().startswith("https://") and not dec.get("allow_network", False)
                    and dec.get("state") in ("update_available", "up_to_date", "skipped", "waiting_for_stable", "expired_catalog", "invalid_catalog"))

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.svc = win.software
        self.setWindowTitle(_tr("ui.update.title"))
        # ZH: 对话框高度不超过主窗口，保证 800×480 下设置、真实状态与操作按钮可见；详情区可滚动。
        # EN: Keep the dialog within the main window height so settings, honest status and actions fit at 800x480; the detail area scrolls.
        self.resize(max(480, min(720, int(win.width()) - 32)), max(360, min(640, int(win.height()) - 16)))
        self.setMinimumSize(460, 340)
        self._updating = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(5)
        form = QGridLayout()
        form.setSpacing(4)
        top = QHBoxLayout()
        self.lbl_current = QLabel(_tr("ui.update.current") + ": " + str(self.svc.host_version))
        top.addWidget(self.lbl_current)
        top.addStretch(1)
        top.addWidget(QLabel(_tr("ui.update.channel")))
        self.channel = QComboBox()
        self.channel.addItem(_tr("ui.update.channel.stable"), "stable")
        self.channel.addItem(_tr("ui.update.channel.beta"), "beta")
        self.channel.setCurrentIndex(0 if self.svc.channel == "stable" else 1)
        self.channel.setToolTip(_tr("ui.update.channel"))
        self.channel.setAccessibleName(_tr("ui.update.channel"))
        top.addWidget(self.channel)
        self.allow_net = QCheckBox(_tr("ui.update.allow_network"))
        self.allow_net.setChecked(bool(self.svc.allow_network))
        self.allow_net.setToolTip(_tr("ui.update.settings_autosave_hint"))
        self.allow_net.setAccessibleName(_tr("ui.update.allow_network"))
        self.allow_net.setAccessibleDescription(_tr("ui.update.settings_autosave_hint"))
        top.addWidget(self.allow_net)
        form.addLayout(top, 0, 0, 1, 3)
        self.lbl_autosave = QLabel(_tr("ui.update.settings_autosave_hint"))
        self.lbl_autosave.setWordWrap(True)
        self.lbl_autosave.setToolTip(_tr("ui.update.settings_autosave_hint"))
        self.lbl_autosave.setAccessibleName(_tr("ui.update.settings_autosave_hint"))
        form.addWidget(self.lbl_autosave, 1, 0, 1, 3)
        form.addWidget(QLabel(_tr("ui.update.source")), 2, 0)
        self.source = QLineEdit(self.svc.source)
        self.source.setPlaceholderText(_tr("ui.update.source.placeholder"))
        self.source.setToolTip(_tr("ui.update.source.tooltip"))
        self.source.setAccessibleName(_tr("ui.update.source"))
        self.source.setAccessibleDescription(_tr("ui.update.source.hint"))
        form.addWidget(self.source, 2, 1)
        self.btn_official = QPushButton(_tr("ui.update.restore_official"))
        self.btn_official.setToolTip(_tr("ui.update.source.tooltip"))
        self.btn_official.setAccessibleName(_tr("ui.update.restore_official"))
        self.btn_official.setAutoDefault(False)
        form.addWidget(self.btn_official, 2, 2)
        self.lbl_source_mode = QLabel("")
        form.addWidget(self.lbl_source_mode, 3, 0, 1, 3)
        self.lbl_source_hint = QLabel("")
        self.lbl_source_hint.setWordWrap(True)
        self.lbl_source_hint.setToolTip(_tr("ui.update.trust.tip"))
        self.lbl_source_hint.setAccessibleName(_tr("ui.update.trust.tip"))
        self.lbl_trust = self.lbl_source_hint
        form.addWidget(self.lbl_source_hint, 4, 0, 1, 3)
        self.lbl_last = QLabel("")
        self.lbl_last.setWordWrap(True)
        form.addWidget(self.lbl_last, 5, 0, 1, 3)
        lay.addLayout(form)
        row = QHBoxLayout()
        self.btn_check = QPushButton(_tr("ui.update.check_now"))
        self.btn_check.setToolTip(_tr("ui.update.check_now"))
        self.btn_check.setAccessibleName(_tr("ui.update.check_now"))
        self.btn_check.clicked.connect(self._check_now)
        row.addWidget(self.btn_check)
        self.btn_restore = QPushButton(_tr("ui.update.restore_skipped"))
        self.btn_restore.setAccessibleName(_tr("ui.update.restore_skipped"))
        self.btn_restore.clicked.connect(self._restore_skipped)
        row.addWidget(self.btn_restore)
        row.addStretch(1)
        self.btn_close = QPushButton(_tr("ui.update.close"))
        self.btn_close.setAutoDefault(False)
        self.btn_close.clicked.connect(self.accept)
        row.addWidget(self.btn_close)
        lay.addLayout(row)
        # ZH: 详情/中英说明放入可滚动区，主导航、真实状态与下载/打开按钮始终固定在可见区域。
        # EN: Details/bilingual notes live in a scroll area while main state and download/open actions remain fixed and visible.
        self._detail_scroll = QScrollArea()
        self._detail_scroll.setWidgetResizable(True)
        self._detail_scroll.setFrameShape(QFrame.NoFrame)
        self._detail_scroll.setMinimumHeight(56)
        self._detail_content = QWidget()
        dl = QVBoxLayout(self._detail_content)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(3)
        self.detail = QLabel("")
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        dl.addWidget(self.detail)
        self.badge = QLabel("")
        self.badge.setStyleSheet("font-weight:600;")
        self.badge.setVisible(False)
        dl.addWidget(self.badge)
        self.notes = QTextBrowser()
        self.notes.setOpenLinks(False)
        self.notes.setOpenExternalLinks(False)
        self.notes.setMinimumHeight(60)
        dl.addWidget(self.notes)
        self.warnings = QLabel("")
        self.warnings.setWordWrap(True)
        dl.addWidget(self.warnings)
        dl.addStretch(1)
        self._detail_scroll.setWidget(self._detail_content)
        lay.addWidget(self._detail_scroll, 1)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        lay.addWidget(self.status)
        act = QHBoxLayout()
        self.btn_skip = QPushButton(_tr("ui.update.skip"))
        self.btn_skip.setAccessibleName(_tr("ui.update.skip"))
        self.btn_skip.clicked.connect(self._skip)
        act.addWidget(self.btn_skip)
        self.btn_download = QPushButton(_tr("ui.update.download"))
        self.btn_download.setAccessibleName(_tr("ui.update.download"))
        self.btn_download.clicked.connect(self._start_download)
        act.addWidget(self.btn_download)
        self.btn_cancel = QPushButton(_tr("ui.update.cancel"))
        self.btn_cancel.setAccessibleName(_tr("ui.update.cancel"))
        self.btn_cancel.clicked.connect(self._cancel_download)
        self.btn_cancel.setEnabled(False)
        act.addWidget(self.btn_cancel)
        self.btn_open = QPushButton(_tr("ui.update.open_folder"))
        self.btn_open.setToolTip(_tr("ui.update.instructions"))
        self.btn_open.setAccessibleName(_tr("ui.update.open_folder"))
        self.btn_open.clicked.connect(self._open_folder)
        self.btn_open.setEnabled(False)
        act.addWidget(self.btn_open)
        act.addStretch(1)
        lay.addLayout(act)
        self.instructions = QLabel(_tr("ui.update.instructions"))
        self.instructions.setWordWrap(True)
        self.instructions.setToolTip(_tr("ui.update.instructions"))
        lay.addWidget(self.instructions)
        self._dec = {}
        self._downloaded_path = None
        self._download = {"running": False, "cancel": threading.Event(), "progress": 0, "result": None, "message": "", "identity": None}
        self._display_text_cache = {}
        self.channel.currentIndexChanged.connect(self._settings_changed)
        self.allow_net.toggled.connect(self._settings_changed)
        self.source.editingFinished.connect(self._source_edited)
        self.btn_official.clicked.connect(self._restore_official)
        self._current_source_channel = self.svc.channel
        self._sync_form()
        self._update_source_caption()
        self._update_trust_label()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._refresh_state)
        self.timer.start(200)
        self._refresh_state()

    def _channel_name(self, channel):
        "ZH: 通道显示名。\n\nEN: Display name of a channel."
        return _tr("ui.update.channel." + str(channel))

    def _update_source_caption(self):
        "ZH: 显示当前来源模式（官方/自定义）与通道；未开通官方源明确标注。\n\nEN: Show the current source mode (official/custom) and channel; mark an unopened official source explicitly."
        if self.svc.source_mode == "official":
            if self.svc.source and self.svc.source_launched:
                text = _tr("ui.update.source.mode_official_channel", _0=self._channel_name(self.svc.channel))
            elif self.svc.source:
                text = _tr("ui.update.source.mode_official_not_launched", _0=self._channel_name(self.svc.channel))
            else:
                text = _tr("ui.update.source.mode_official") + " · " + _tr("ui.update.source.official_unavailable")
        else:
            text = _tr("ui.update.source.mode_custom")
        self.lbl_source_mode.setText(text)

    def _update_trust_label(self):
        "ZH: 同时说明更新源必须是受信任签名目录，并如实报告软件专用公钥状态。\n\nEN: Explain that sources must be trusted signed catalogs and report software-only public-key status honestly."
        if self.svc.trust_error:
            trust_txt = _tr("ui.update.trust.error", _0=self.svc.trust_error)
        elif not self.svc.trust.get("keys"):
            trust_txt = _tr("ui.update.trust.none")
        elif self.svc.trust.get("environment") == "test":
            trust_txt = _tr("ui.update.trust.test", _0=str(len(self.svc.trust.get("keys") or {})))
        else:
            trust_txt = _tr("ui.update.trust.production", _0=str(len(self.svc.trust.get("keys") or {})))
        if (self.svc.source_mode == "official" and not self.svc.source_launched
                and (self.svc.source or self.svc.official_source_for().get("planned_url") or self.svc.official_source_for().get("url"))):
            trust_txt += "\n" + _tr("ui.update.source.official_not_launched_hint")
        self.lbl_source_hint.setText(_tr("ui.update.source.hint") + "\n" + trust_txt)

    def _sync_form(self):
        "ZH: 只同步可见控件，不发起网络请求；程序化写入不触发自定义源判定。\n\nEN: Synchronise visible controls without any network request; programmatic writes do not switch to custom mode."
        self._updating = True
        try:
            self.channel.blockSignals(True)
            self.channel.setCurrentIndex(0 if self.svc.channel == "stable" else 1)
            self.channel.blockSignals(False)
            self.allow_net.blockSignals(True)
            self.allow_net.setChecked(bool(self.svc.allow_network))
            self.allow_net.blockSignals(False)
            self.source.setText(self.svc.source or (self.svc.custom_source if self.svc.source_mode == "custom" else ""))
            self.source.setCursorPosition(0)
            if self.svc.source_mode == "official" and not self.svc.official_source_for().get("url"):
                self.source.setPlaceholderText(_tr("ui.update.source.placeholder_official_unavailable"))
            else:
                self.source.setPlaceholderText(_tr("ui.update.source.placeholder"))
        finally:
            self._updating = False

    def _swap_source_for_channel(self, src, channel):
        "ZH: 仅标准目录布局下的自定义源随 Stable/Beta 切换文件名；其他自定义地址保持原样。\n\nEN: Swap stable.json/beta.json only for custom sources in the standard layout; other custom addresses stay unchanged."
        low = str(src).replace("\\", "/")
        if channel == "beta" and low.endswith("/software/stable.json"):
            return str(src)[:-len("/software/stable.json")] + "/software/beta.json"
        if channel == "stable" and low.endswith("/software/beta.json"):
            return str(src)[:-len("/software/beta.json")] + "/software/stable.json"
        return src

    def _source_edited(self, *a):
        "ZH: 用户编辑源地址后显式进入自定义模式；恢复官方源后再次编辑才会回到自定义。\n\nEN: A user-edited source enters custom mode explicitly; restoring official source keeps it until the next edit."
        if self._updating:
            return
        text = self.source.text().strip()
        if self.svc.source_mode == "official" and text == self.svc.source:
            return
        if self.svc.source_mode == "custom" and text == self.svc.custom_source:
            return
        self.svc.configure(channel=self.channel.currentData(), allow_network=self.allow_net.isChecked(), source=text)
        self._sync_form()
        self._update_source_caption()
        self._update_trust_label()
        self._refresh_state()

    def _settings_changed(self, *a):
        "ZH: 通道或联网授权变化只更新设置，不自动请求；保持原有自定义源，并在官方模式下切换到对应通道地址。\n\nEN: Channel/consent changes only update settings, never fetch automatically; keep custom sources and switch to the matching official channel address in official mode."
        if self._updating:
            return
        channel = self.channel.currentData()
        allow = self.allow_net.isChecked()
        if self.svc.source_mode == "custom":
            src = self._swap_source_for_channel(self.source.text().strip(), channel)
            self.svc.configure(channel=channel, allow_network=allow, source=src)
        else:
            self.svc.configure(channel=channel, allow_network=allow)
        self._sync_form()
        self._update_source_caption()
        self._update_trust_label()
        self._refresh_state()

    def _restore_official(self):
        "ZH: 恢复官方源只选择当前通道的官方配置，不改变联网授权、不清除跳过记录，也不自动请求。\n\nEN: Restoring the official source only selects the current channel official config; consent, skipped versions and network requests stay untouched."
        self.svc.configure(channel=self.channel.currentData(), allow_network=self.allow_net.isChecked(), source_mode="official")
        self._sync_form()
        self._update_source_caption()
        self._update_trust_label()
        self._refresh_state()

    def _check_now(self):
        "ZH: 立即检查前先提交当前表单；只有用户已授权联网且源与信任可用时，服务才允许后台请求。\n\nEN: Commit the current form before the manual check; the service permits a background request only with consent, a source and usable trust."
        self._source_edited()
        self._settings_changed()
        self.svc.check_async(manual=True)
        self._refresh_state()

    def _restore_skipped(self):
        self.svc.restore_skipped()
        self._refresh_state()

    def _skip(self):
        self.svc.skip_current()
        self._refresh_state()

    def _state_text(self, dec):
        "ZH: 把服务状态映射为诚实的中英双语文案；缓存只在确实有缓存且可验证时出现。\n\nEN: Map service state to honest bilingual copy; cache text appears only for a real verified cache."
        state = dec.get("state")
        target = dec.get("target") or {}
        if state == "update_available":
            return _tr("ui.update.state.update_available", _0=target.get("version", ""))
        if state == "no_source":
            reason = dec.get("reason") or dec.get("source_reason") or ""
            if reason == "custom_source_empty":
                return _tr("ui.update.state.no_source.custom")
            if reason in ("official_channel_not_launched", "official_not_configured"):
                return _tr("ui.update.state.no_source.channel")
            return _tr("ui.update.state.no_source")
        if state == "network_disabled":
            return _tr("ui.update.state.no_network")
        if state == "not_checked":
            return _tr("ui.update.state.not_checked")
        if state == "checking":
            return _tr("ui.update.state.checking")
        if state == "error":
            reason = dec.get("reason") or ""
            if reason == "no_trust":
                if dec.get("trust_error") or (dec.get("detail") and dec.get("detail") != "missing trusted software signing key"):
                    return _tr("ui.update.state.no_trust_detail", _0=str(dec.get("trust_error") or dec.get("detail") or ""))
                return _tr("ui.update.state.no_trust")
            if reason == "no_network":
                return _tr("ui.update.state.no_network")
            return _tr("ui.update.state.error", _0=reason, _1=dec.get("detail") or "")
        if state == "up_to_date":
            if dec.get("asset_state") == "no_platform_asset" or dec.get("reason") == "no_platform_asset":
                return _tr("ui.update.state.no_platform_asset")
            return _tr("ui.update.state.up_to_date")
        if state == "skipped":
            return _tr("ui.update.state.skipped", _0=dec.get("reason", ""))
        if state == "waiting_for_stable":
            return _tr("ui.update.state.waiting_for_stable")
        if state == "expired_catalog":
            return _tr("ui.update.state.expired_catalog")
        if state == "invalid_catalog":
            return _tr("ui.update.state.invalid_catalog", _0=dec.get("reason", ""))
        if state == "invalid_current_version":
            return _tr("ui.update.state.invalid_current_version", _0=dec.get("reason", ""))
        return str(state or "")

    def _set_display_text(self, key, text, setter):
        "ZH: 仅当展示文本真正变化时写入控件，保留未变化详情/说明/警告的选区、焦点与滚动位置；目标或通道变化时文本不同会正常替换。\n\nEN: Write to a widget only when its display text really changes, preserving selection, focus and scroll position for unchanged details/notes/warnings; target or channel changes produce different text and replace normally."
        if self._display_text_cache.get(key) != text:
            setter(text)
            self._display_text_cache[key] = text

    def _refresh_state(self):
        try:
            usable = self.svc.decision(self.win.components.installed_versions())
        except Exception as exc:
            usable = {"state": "error", "reason": type(exc).__name__, "detail": str(exc)}
        self._dec = usable
        if self._download.get("identity") is not None and self._download.get("identity") != self._download_context():
            self._reset_download_state()
        state = usable.get("state")
        cd = usable.get("cached_decision")
        effective = usable
        if state != "update_available" and isinstance(cd, dict) and cd.get("state") == "update_available":
            effective = cd
        target = effective.get("target")
        blocked_cached = self._network_cache_blocked(usable)
        text = self._state_text(usable)
        if blocked_cached:
            text = _tr("ui.update.state.no_network") + "\n" + _tr("ui.update.cached")
            if target:
                text += " · " + _tr("ui.update.state.update_available", _0=target.get("version", ""))
        if effective is not usable and not blocked_cached:
            text += "\n" + _tr("ui.update.cached")
        if self._download.get("running"):
            self._set_display_text("status", _tr("ui.update.downloading", _0=str(self._download.get("progress", 0))), self.status.setText)
        else:
            msg = self._download.get("message") or ""
            self._set_display_text("status", text + (("\n" + msg) if msg else ""), self.status.setText)
        last = usable.get("last_success") or 0.0
        last_txt = datetime.fromtimestamp(float(last)).strftime("%Y-%m-%d %H:%M:%S") if last else _tr("ui.update.never")
        cache_txt = _tr("ui.update.cached") if (usable.get("cached") or (isinstance(cd, dict) and cd.get("cached"))) else _tr("ui.update.not_cached")
        if usable.get("expired") or (isinstance(cd, dict) and cd.get("expired")):
            cache_txt += " · " + _tr("ui.update.state.expired_catalog")
        self.lbl_last.setText(_tr("ui.update.last_success") + ": " + last_txt + " · " + cache_txt)
        primary = state == "update_available" and not blocked_cached
        self._detail_scroll.setVisible(bool(target))
        if target:
            asset = target.get("_asset") or {}
            ver = target.get("version", "")
            chan = target.get("channel", "")
            pre = False
            try:
                sv = parse_semver(ver)
                pre = bool(sv and sv.is_prerelease)
            except Exception:
                pre = False
            show_badge = chan == "beta" or pre
            self.badge.setVisible(show_badge)
            self.badge.setText(_tr("ui.update.prerelease_badge") + (" · " + ver if show_badge else ""))
            size = asset.get("bytes")
            size_txt = ("%.1f MB" % (size / (1024 * 1024))) if isinstance(size, int) and size >= 1024 * 1024 else (
                ("%.1f KB" % (size / 1024)) if isinstance(size, int) else "—")
            lines = [_tr("ui.update.current") + ": " + str(self.svc.host_version),
                     _tr("ui.update.target") + ": " + ver,
                     _tr("ui.update.channel") + ": " + (self._channel_name(chan) if chan in ("stable", "beta") else str(chan)),
                     _tr("ui.update.platform") + ": " + "%s / %s / %s" % (asset.get("os", "—"), asset.get("arch", "—"), asset.get("install_form", "—")),
                     _tr("ui.update.size") + ": " + size_txt,
                     _tr("ui.update.asset") + ": " + str(asset.get("filename", "—")),
                     _tr("ui.update.sha256") + ": " + str(asset.get("sha256", "—")),
                     _tr("ui.update.compatible")]
            if chan == "beta":
                lines.append(_tr("ui.update.beta_note"))
            self._set_display_text("detail", "\n".join(lines), self.detail.setText)
            notes = target.get("notes") or {}
            notes_text = (_tr("ui.update.notes.zh") + "\n" + str(notes.get("zh-CN", "")) + "\n\n" +
                          _tr("ui.update.notes.en") + "\n" + str(notes.get("en-US", "")))
            self._set_display_text("notes", notes_text, self.notes.setPlainText)
            warns = target.get("_warnings") or target.get("warnings") or []
            if warns:
                warns_text = _tr("ui.update.warnings", _0=", ".join(
                    "%s (%s)" % (w.get("id"), w.get("need") or w.get("installed") or "") for w in warns if isinstance(w, dict)))
            else:
                warns_text = ""
            self._set_display_text("warnings", warns_text, self.warnings.setText)
            self.btn_skip.setEnabled(primary)
            self.btn_download.setEnabled(primary and not self._download.get("running"))
        else:
            self.badge.setVisible(False)
            self._set_display_text("detail", "", self.detail.setText)
            self._set_display_text("notes", "", self.notes.setPlainText)
            self._set_display_text("warnings", "", self.warnings.setText)
            self.btn_skip.setEnabled(False)
            self.btn_download.setEnabled(False)
        if self._download.get("running"):
            self._set_display_text("status", _tr("ui.update.downloading", _0=str(self._download.get("progress", 0))), self.status.setText)
            self.btn_cancel.setEnabled(True)
        else:
            self.btn_cancel.setEnabled(False)
            res = self._download.get("result")
            if isinstance(res, dict):
                self._download["result"] = None
                if res.get("path"):
                    self._downloaded_path = res["path"]
                    self._download["message"] = _tr("ui.update.downloaded", _0=res["path"])
                    self.btn_open.setEnabled(True)
                else:
                    self._download["message"] = _tr("ui.update.download_failed", _0=res.get("error", ""))
                    self.btn_open.setEnabled(False)
                self._set_display_text("status", self._state_text(self._dec) + "\n" + self._download["message"], self.status.setText)
                self.btn_download.setEnabled(primary)

    def _start_download(self):
        dec = self._dec or {}
        if dec.get("state") != "update_available" or not dec.get("target"):
            return
        if self._network_cache_blocked(dec):
            return
        asset = dec["target"].get("_asset")
        if not asset or self._download.get("running"):
            return
        cancel = threading.Event()
        dl = {"running": True, "cancel": cancel, "progress": 0, "result": None, "message": "",
              "identity": self._download_context()}
        self._download = dl
        dest = self.win._cache_root / "software_downloads"
        self.btn_download.setEnabled(False)
        self.btn_cancel.setEnabled(True)
        self.btn_open.setEnabled(False)
        self._set_display_text("status", _tr("ui.update.downloading", _0="0"), self.status.setText)

        def progress(done, total):
            dl["progress"] = int(done * 100 / max(1, total))

        def work():
            try:
                path = self.svc.download_asset(asset, dest, progress=progress, cancel=cancel)
                dl.update({"running": False, "result": {"path": str(path)}})
            except Exception as exc:
                dl.update({"running": False, "result": {"error": str(exc)}})
        threading.Thread(target=work, name="SoftwareDownload", daemon=True).start()

    def _download_context(self):
        "ZH: 当前下载结果归属：源、通道、授权、目标版本与资产。任何变化都会让旧结果失效，但不会删除已下载文件。\n\nEN: Ownership of the current download result: source, channel, consent, target version and asset. Any change invalidates old results without deleting downloaded files."
        dec = self._dec or {}
        target = dec.get("target") or {}
        asset = target.get("_asset") or {}
        return (str(self.svc.source or ""), str(self.svc.channel or ""), bool(self.svc.allow_network),
                str(self.svc.source_mode or ""), str(target.get("version") or ""),
                str(asset.get("filename") or ""), str(asset.get("sha256") or ""))

    def _reset_download_state(self):
        "ZH: 取消并丢弃旧异步归属、清空当前消息/打开目录按钮；已下载文件保留在磁盘上。\n\nEN: Cancel/discard the old async ownership and clear the current message/open button; downloaded files stay on disk."
        old = self._download
        try:
            old.get("cancel").set()
        except Exception:
            pass
        self._download = {"running": False, "cancel": threading.Event(), "progress": 0, "result": None,
                          "message": "", "identity": None}
        self._downloaded_path = None
        if hasattr(self, "btn_open"):
            self.btn_open.setEnabled(False)
        if hasattr(self, "btn_cancel"):
            self.btn_cancel.setEnabled(False)

    def _cancel_download(self):
        try:
            self._download.get("cancel").set()
        except Exception:
            pass

    def _open_folder(self):
        if not self._downloaded_path:
            return
        try:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self._downloaded_path).parent)))
        except Exception:
            pass
